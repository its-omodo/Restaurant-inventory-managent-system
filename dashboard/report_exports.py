from decimal import Decimal
from io import BytesIO
from xml.sax.saxutils import escape

from django.http import HttpResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def _export_value(value):
    if isinstance(value, Decimal):
        return float(value)
    return value


def excel_download(*, filename, title, headers, rows, summary=""):
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = title[:31]
    worksheet.append([title])
    worksheet.merge_cells(
        start_row=1,
        start_column=1,
        end_row=1,
        end_column=len(headers),
    )
    worksheet["A1"].font = Font(size=16, bold=True)
    header_row = 3 if summary else 2
    if summary:
        worksheet.cell(row=2, column=1, value=summary)
        worksheet.merge_cells(
            start_row=2,
            start_column=1,
            end_row=2,
            end_column=len(headers),
        )
    for column, heading in enumerate(headers, start=1):
        cell = worksheet.cell(row=header_row, column=column, value=heading)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2D1B4A")
    for row in rows:
        worksheet.append([_export_value(value) for value in row])

    worksheet.freeze_panes = f"A{header_row + 1}"
    worksheet.auto_filter.ref = (
        f"A{header_row}:{worksheet.cell(row=header_row, column=len(headers)).coordinate}"
    )
    for column_index, column in enumerate(worksheet.columns, start=1):
        column_letter = get_column_letter(column_index)
        width = max(
            (len(str(cell.value or "")) for cell in column),
            default=10,
        )
        worksheet.column_dimensions[column_letter].width = min(width + 2, 45)

    output = BytesIO()
    workbook.save(output)
    response = HttpResponse(
        output.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def pdf_download(*, filename, title, headers, rows, summary=""):
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(letter),
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )
    styles = getSampleStyleSheet()
    content = [Paragraph(escape(title), styles["Title"])]
    if summary:
        content.extend([
            Spacer(1, 4 * mm),
            Paragraph(escape(summary), styles["BodyText"]),
        ])
    content.append(Spacer(1, 6 * mm))
    table_data = [
        [Paragraph(escape(str(value)), styles["BodyText"]) for value in headers]
    ]
    for row in rows:
        table_data.append([
            Paragraph(escape(str(value)), styles["BodyText"])
            for value in row
        ])
    table = Table(table_data, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2D1B4A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D9CAAD")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
            colors.white,
            colors.HexColor("#F5EFE7"),
        ]),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    content.append(table)
    document.build(content)
    response = HttpResponse(output.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
