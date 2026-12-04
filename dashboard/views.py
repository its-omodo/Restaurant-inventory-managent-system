from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from datetime import datetime, time, timedelta
from decimal import Decimal
import calendar
from django.shortcuts import get_object_or_404, redirect, render
from accounts.models import Role
from branches.models import Branch, Section
from inventory.models import (
    OpeningStockCount,
    OpeningStockCountLine,
    Product,
    StockTransaction,
)
from inventory.services import adjust_stock, issue_stock, receive_stock, stock_balance, transfer_stock
from staff.models import Attendance, Employee, Shift
from purchasing.models import PurchaseRequest, PurchaseRequestItem
from audit.models import AuditLog
from audit.services import log_action
from sales.models import SaleTransaction, SalesBudget
from .forms import (
    AdjustmentForm,
    ApprovalForm,
    EmployeeForm,
    PhysicalCountForm,
    PurchaseRequestForm,
    SaleTransactionForm,
    SalesBudgetForm,
    StaffClockInForm,
    StaffHoursReportForm,
    StockMovementForm,
    TransferForm,
)
from .report_exports import excel_download, pdf_download


def business_day_date(local_now):
    if local_now.time() < time(4):
        return local_now.date() - timedelta(days=1)
    return local_now.date()


def business_day_window(day):
    start = timezone.make_aware(datetime.combine(day, time(8)))
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time(4)))
    return start, end


def next_business_day_start(now):
    local_now = timezone.localtime(now)
    next_start = timezone.make_aware(datetime.combine(local_now.date(), time(8)))
    if local_now >= next_start:
        next_start += timedelta(days=1)
    return next_start


def shift_window(shift):
    start = timezone.make_aware(datetime.combine(shift.date, shift.start_time))
    end_date = shift.date
    if shift.end_time <= shift.start_time:
        end_date += timedelta(days=1)
    end = timezone.make_aware(datetime.combine(end_date, shift.end_time))
    return start, end


def duration_in_hours(start, end):
    duration = end - start
    seconds = Decimal(
        duration.days * 86400 + duration.seconds
    ) + Decimal(duration.microseconds) / Decimal(1_000_000)
    return seconds / Decimal(3600)


def current_shift_roster(sections, now):
    today = now.date()
    yesterday = today - timedelta(days=1)
    branches = Branch.objects.filter(sections__in=sections).distinct()
    employees = Employee.objects.filter(
        Q(section__in=sections) | Q(additional_section__in=sections),
        branch__in=branches,
        active=True,
    )
    shifts = Shift.objects.filter(
        section__in=sections,
        employee__in=employees,
        employee__active=True,
        date__in=(yesterday, today),
    ).select_related(
        "employee",
        "section",
        "section__branch",
    ).order_by("date", "start_time", "employee__last_name", "employee__first_name")

    shift_rows = []
    for shift in shifts:
        start, end = shift_window(shift)
        if shift.date == yesterday and (
            shift.end_time > shift.start_time or now >= end
        ):
            continue
        shift_status = "Upcoming" if now < start else "On shift" if now < end else "Ended"
        shift_rows.append((shift, start, end, shift_status))

    employee_ids = {shift.employee_id for shift, _, _, _ in shift_rows}
    shift_dates = {shift.date for shift, _, _, _ in shift_rows}
    attendance_by_employee_date = {}
    attendance_records = Attendance.objects.filter(
        Q(employee_id__in=employee_ids, date__in=shift_dates)
        | Q(employee__in=employees, date__in=(today, yesterday)),
        clock_in__isnull=False,
    ).filter(
        Q(branch__in=branches)
        | Q(branch__isnull=True, employee__branch__in=branches)
    ).select_related("employee", "employee__branch", "employee__section", "branch").order_by("clock_in")
    for attendance in attendance_records:
        key = (attendance.employee_id, attendance.date)
        attendance_by_employee_date[key] = attendance

    roster = []
    used_attendance_ids = set()
    for shift, start, end, shift_status in shift_rows:
        attendance = attendance_by_employee_date.get((shift.employee_id, shift.date))
        if attendance:
            used_attendance_ids.add(attendance.pk)
        if attendance is None:
            clock_in_status = "Not clocked in"
        elif attendance.clock_out is None:
            clock_in_status = "Clocked in"
        else:
            clock_in_status = "Clocked out"
        clock_out = attendance.clock_out if attendance else None
        worked_until = clock_out or now
        hours_worked = (
            duration_in_hours(attendance.clock_in, worked_until).quantize(
                Decimal("0.01")
            )
            if attendance and attendance.clock_in
            else None
        )
        roster.append({
            "shift": shift,
            "employee": shift.employee,
            "branch": attendance.branch if attendance and attendance.branch else shift.section.branch,
            "attendance_date": shift.date,
            "start": start,
            "end": end,
            "shift_label": (
                attendance.get_shift_type_display()
                if attendance and attendance.shift_type
                else f"{shift.start_time:%H:%M}–{shift.end_time:%H:%M}"
            ),
            "section_label": (
                attendance.get_operational_section_display()
                if attendance and attendance.operational_section
                else shift.section.get_name_display()
            ),
            "station": attendance.station if attendance and attendance.station else shift.station,
            "shift_status": shift_status,
            "clock_in_status": clock_in_status,
            "clock_in": attendance.clock_in if attendance else None,
            "clock_out": clock_out,
            "hours_worked": hours_worked,
        })

    current_business_day = business_day_date(now)
    for attendance in attendance_records:
        if attendance.pk in used_attendance_ids:
            continue
        if attendance.date != current_business_day and attendance.clock_out is not None:
            continue
        clock_in = attendance.clock_in
        clock_out = attendance.clock_out
        hours_worked = duration_in_hours(
            clock_in,
            clock_out or now,
        ).quantize(Decimal("0.01"))
        roster.append({
            "shift": None,
            "employee": attendance.employee,
            "branch": attendance.branch or attendance.employee.branch,
            "attendance_date": attendance.date,
            "start": clock_in,
            "end": clock_out,
            "shift_label": attendance.get_shift_type_display() or "Not assigned",
            "section_label": (
                attendance.get_operational_section_display()
                or attendance.employee.section.get_name_display()
            ),
            "station": attendance.station,
            "shift_status": "Clocked out" if clock_out else "On shift",
            "clock_in_status": "Clocked out" if clock_out else "Clocked in",
            "clock_in": clock_in,
            "clock_out": clock_out,
            "hours_worked": hours_worked,
        })

    roster.sort(
        key=lambda row: (
            row["clock_in"] is None,
            row["clock_in"] or row["start"],
            row["employee"].last_name.casefold(),
            row["employee"].first_name.casefold(),
        )
    )
    return roster


def sales_by_business_day(sales, start_day, end_day):
    aggregates = {}
    day_aliases = {}
    day = start_day
    while day < end_day:
        alias = f"day_{len(day_aliases)}"
        start, end = business_day_window(day)
        aggregates[alias] = Sum(
            "amount",
            filter=Q(transaction_time__gte=start, transaction_time__lt=end),
        )
        day_aliases[day] = alias
        day += timedelta(days=1)

    if not aggregates:
        return {}

    totals = sales.aggregate(**aggregates)
    return {
        day: totals[alias] or Decimal("0")
        for day, alias in day_aliases.items()
    }


def scoped_sections(user):
    if user.has_global_access():
        return Section.objects.select_related("branch").all()
    if user.role in {Role.RGM, Role.SS}:
        return Section.objects.filter(branch__in=user.branches.all()).select_related("branch")
    return user.sections.all().select_related("branch")


def scoped_branches(user):
    if user.has_global_access():
        return Branch.objects.all()
    if user.role in {Role.RGM, Role.SS}:
        return user.branches.all()
    return Branch.objects.filter(
        sections__in=scoped_sections(user),
    ).distinct()


def can_manage_staff(user):
    return user.has_global_access() or user.role == Role.RGM

def can_approve_purchase(user):
    return user.has_global_access() or user.role == Role.RGM

def render_form(request, form, title, description=""):
    return render(request, "forms/form.html", {"page_title": title, "form": form, "description": description})

@login_required
def dashboard(request):
    sections = scoped_sections(request.user)
    branches = scoped_branches(request.user).order_by("name")
    products = Product.objects.filter(section__in=sections, active=True).select_related("section", "section__branch")

    # Business days run from 08:00 until 04:00 the following day in local time.
    now = timezone.localtime()
    today = now.date()
    current_business_day = business_day_date(now)
    month_start = current_business_day.replace(day=1)

    accessible_sales = SaleTransaction.objects.filter(
        section__in=sections,
        branch__in=branches,
    )
    business_day_start, business_day_end = business_day_window(current_business_day)
    today_sales_qs = accessible_sales.filter(
        transaction_time__gte=business_day_start,
        transaction_time__lt=business_day_end,
    )
    current_transaction_count = today_sales_qs.count()
    current_transactions = today_sales_qs.select_related("branch", "section")[:12]
    current_sales = today_sales_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    daily_actuals = sales_by_business_day(
        accessible_sales,
        month_start,
        current_business_day,
    )
    mtd_sales = sum(daily_actuals.values(), Decimal("0"))

    # Stock health: critical <= minimum; healthy > minimum and <= maximum; above stockhold > maximum.
    stock_counts = {"critical": 0, "healthy": 0, "above": 0}
    for product in products:
        balance = stock_balance(product)
        if balance <= product.minimum_stock:
            stock_counts["critical"] += 1
        elif product.maximum_stock is not None and balance > product.maximum_stock:
            stock_counts["above"] += 1
        else:
            stock_counts["healthy"] += 1
    stock_total = sum(stock_counts.values()) or 1
    stock_gauges = {
        "critical": {"count": stock_counts["critical"], "pct": round(stock_counts["critical"] * 100 / stock_total, 1)},
        "healthy": {"count": stock_counts["healthy"], "pct": round(stock_counts["healthy"] * 100 / stock_total, 1)},
        "above": {"count": stock_counts["above"], "pct": round(stock_counts["above"] * 100 / stock_total, 1)},
    }

    # Budget and actuals are cumulative through the last completed business day.
    budget_total = SalesBudget.objects.filter(branch__in=branches, month=month_start).aggregate(total=Sum("amount"))["total"] or Decimal("0")

    days_in_month = calendar.monthrange(current_business_day.year, current_business_day.month)[1]
    graph_points = []
    cumulative_actual = Decimal("0")
    max_value = max(float(budget_total), float(mtd_sales), 1.0)
    # Use a straight-line budget pace unless branch-specific daily budget allocation is later introduced.
    day = month_start
    while day < current_business_day:
        day_number = (day - month_start).days + 1
        cumulative_actual += daily_actuals.get(day, Decimal("0"))
        budget_cumulative = (budget_total * Decimal(day_number) / Decimal(days_in_month)) if budget_total else Decimal("0")
        max_value = max(max_value, float(cumulative_actual), float(budget_cumulative))
        graph_points.append({"label": day.strftime("%d %b"), "actual": cumulative_actual, "budget": budget_cumulative})
        day += timedelta(days=1)
    graph_w, graph_h, graph_left, graph_right, graph_top, graph_bottom = 900, 300, 55, 880, 25, 255
    usable_w, usable_h = graph_right - graph_left, graph_bottom - graph_top
    for i, point in enumerate(graph_points):
        x = graph_left if len(graph_points) == 1 else graph_left + usable_w * i / (len(graph_points) - 1)
        actual_y = graph_bottom - usable_h * float(point["actual"]) / max_value
        budget_y = graph_bottom - usable_h * float(point["budget"]) / max_value
        point["x"], point["actual_y"], point["budget_y"] = round(x, 1), round(actual_y, 1), round(budget_y, 1)
    actual_polyline = " ".join(f'{p["x"]},{p["actual_y"]}' for p in graph_points)
    budget_polyline = " ".join(f'{p["x"]},{p["budget_y"]}' for p in graph_points)

    current_shift_staff = current_shift_roster(sections, now)
    present = [
        row for row in current_shift_staff
        if row["shift_status"] == "On shift"
        and row["clock_in_status"] == "Clocked in"
    ]

    context = {
        "branches": branches, "sections": sections, "products_count": products.count(),
        "employees_count": Employee.objects.filter(
            Q(section__in=sections) | Q(additional_section__in=sections),
            branch__in=branches,
            active=True,
        ).distinct().count(),
        "transactions_count": StockTransaction.objects.filter(
            section__in=sections,
            branch__in=branches,
        ).count(),
        "purchase_requests_count": PurchaseRequest.objects.filter(
            section__in=sections,
            branch__in=branches,
        ).count(),
        "low_stock_count": stock_counts["critical"], "current_sales": current_sales,
        "current_transactions": current_transactions, "current_transaction_count": current_transaction_count, "mtd_sales": mtd_sales,
        "budget_total": budget_total, "stock_gauges": stock_gauges, "stock_total": sum(stock_counts.values()),
        "present_staff": present, "current_shift_staff": current_shift_staff,
        "graph_points": graph_points, "actual_polyline": actual_polyline,
        "budget_polyline": budget_polyline, "graph_max": max_value, "month_label": month_start.strftime("%B %Y"),
        "business_day_label": current_business_day.strftime("%A, %d %b"),
        "calendar_month_label": today.strftime("%B %Y"),
        "page_title": "Dashboard",
    }
    return render(request, "dashboard/index.html", context)

@login_required
def record_sale(request):
    sections = scoped_sections(request.user)
    form = SaleTransactionForm(request.POST or None, sections=sections)
    if request.method == "POST" and form.is_valid():
        sale = SaleTransaction.objects.create(
            branch=form.cleaned_data["branch"], section=form.cleaned_data["section"],
            transaction_ref=form.cleaned_data["transaction_ref"], amount=form.cleaned_data["amount"],
            transaction_time=form.cleaned_data["transaction_time"], recorded_by=request.user,
        )
        log_action(request, "RECORD_SALE", "SaleTransaction", sale.pk, f"Recorded sale {sale.transaction_ref} for {sale.amount}.")
        messages.success(request, "Sale transaction recorded successfully.")
        return redirect("dashboard")
    return render_form(request, form, "Record Sale", "Record a sales transaction so it appears on the current-sales dashboard.")

@login_required
def set_sales_budget(request):
    if not (request.user.has_global_access() or request.user.role == Role.RGM):
        messages.error(request, "You do not have permission to set sales budgets.")
        return redirect("dashboard")
    allowed_branches = scoped_branches(request.user)
    form = SalesBudgetForm(request.POST or None, branches=allowed_branches)
    if request.method == "POST" and form.is_valid():
        budget, _ = SalesBudget.objects.update_or_create(
            branch=form.cleaned_data["branch"], month=form.cleaned_data["month"],
            defaults={"amount": form.cleaned_data["amount"]},
        )
        log_action(request, "SET_SALES_BUDGET", "SalesBudget", budget.pk, f"Set {budget.branch} budget for {budget.month:%B %Y} to {budget.amount}.")
        messages.success(request, "Sales budget saved successfully.")
        return redirect("dashboard")
    return render_form(request, form, "Set Sales Budget", "Set the monthly sales budget used by the dashboard line graph.")

@login_required
def inventory(request):
    sections = scoped_sections(request.user)
    products = Product.objects.filter(section__in=sections, active=True).select_related("section", "category")
    as_of = timezone.now()
    rows = [(product, stock_balance(product, as_of=as_of)) for product in products]
    return render(request, "dashboard/inventory.html", {"page_title":"Inventory", "products":products, "rows":rows, "sections":sections})


@login_required
def physical_stock_count(request):
    sections = scoped_sections(request.user)
    products = list(
        Product.objects.filter(section__in=sections, active=True)
        .select_related("section", "section__branch")
        .order_by("section__branch__name", "section__name", "name")
    )
    form = PhysicalCountForm(products, request.POST or None)
    as_of = timezone.now()
    rows = [
        {
            "product": product,
            "expected": stock_balance(product, as_of=as_of),
            "count_field": form[f"actual_{product.pk}"],
        }
        for product in products
    ]

    if request.method == "POST" and form.is_valid():
        submitted_at = timezone.now()
        effective_at = next_business_day_start(submitted_at)
        with transaction.atomic():
            OpeningStockCountLine.objects.filter(
                product__in=products,
                opening_stock_count__effective_at=effective_at,
                superseded=False,
            ).update(superseded=True)
            opening_stock = OpeningStockCount.objects.create(
                submitted_by=request.user,
                effective_at=effective_at,
            )
            for product in products:
                expected = stock_balance(product, as_of=submitted_at)
                actual = form.cleaned_data[f"actual_{product.pk}"]
                variance = actual - expected
                count_line = OpeningStockCountLine.objects.create(
                    opening_stock_count=opening_stock,
                    product=product,
                    expected_quantity=expected,
                    actual_quantity=actual,
                    variance=variance,
                )
                if variance:
                    adjustment = StockTransaction(
                        product=product,
                        branch=product.section.branch,
                        section=product.section,
                        transaction_type=StockTransaction.Type.ADJUSTMENT,
                        quantity=variance,
                        reason=f"Opening stock count #{opening_stock.pk}",
                        effective_at=effective_at,
                        created_by=request.user,
                        opening_stock_line=count_line,
                    )
                    adjustment.full_clean()
                    adjustment.save()
            log_action(
                request,
                "SUBMIT_OPENING_STOCK",
                "OpeningStockCount",
                opening_stock.pk,
                f"Scheduled stock count for {timezone.localtime(effective_at):%Y-%m-%d %H:%M}",
            )
        messages.success(
            request,
            "Physical count submitted. Its variance will be reflected from "
            f"{timezone.localtime(effective_at):%A, %d %B %Y at %H:%M}.",
        )
        return redirect("opening_stock_reports")

    return render(request, "dashboard/physical_stock_count.html", {
        "page_title": "Capture Physical Stock",
        "form": form,
        "rows": rows,
        "next_business_day_start": next_business_day_start(as_of),
    })


@login_required
def stock_at_hand_pdf(request):
    return _stock_at_hand_export(request, spreadsheet=False)


@login_required
def stock_at_hand_excel(request):
    return _stock_at_hand_export(request, spreadsheet=True)


def _stock_at_hand_export(request, *, spreadsheet):
    sections = scoped_sections(request.user)
    products = Product.objects.filter(
        section__in=sections,
        active=True,
    ).select_related("section", "section__branch").order_by(
        "section__branch__name",
        "section__name",
        "name",
    )
    as_of = timezone.now()
    rows = [
        (
            f"{product.sku} - {product.name}",
            product.section.branch.name,
            product.section.get_name_display(),
            stock_balance(product, as_of=as_of),
            product.get_unit_display(),
        )
        for product in products
    ]
    summary = f"Generated {timezone.localtime(as_of):%Y-%m-%d %H:%M:%S}"
    if spreadsheet:
        return excel_download(
            filename="stock_at_hand.xlsx",
            title="Stock at Hand",
            headers=["Item", "Branch", "Section", "Stock on Hand", "UoM"],
            rows=rows,
            summary=summary,
        )
    return pdf_download(
        filename="stock_at_hand.pdf",
        title="Stock at Hand",
        headers=["Item", "Branch", "Section", "Stock on Hand", "UoM"],
        rows=rows,
        summary=summary,
    )


@login_required
def opening_stock_reports(request):
    sections = scoped_sections(request.user)
    opening_stocks = OpeningStockCount.objects.filter(
        lines__product__section__in=sections,
    ).select_related("submitted_by").annotate(
        superseded_lines=Count(
            "lines",
            filter=Q(
                lines__superseded=True,
                lines__product__section__in=sections,
            ),
        ),
        active_lines=Count(
            "lines",
            filter=Q(
                lines__superseded=False,
                lines__product__section__in=sections,
            ),
        ),
    ).distinct()
    return render(request, "dashboard/opening_stock_reports.html", {
        "page_title": "Opening Stock",
        "opening_stocks": opening_stocks,
        "now": timezone.now(),
    })


def _opening_stock_export(request, opening_stock_id, *, spreadsheet):
    sections = scoped_sections(request.user)
    opening_stock = get_object_or_404(
        OpeningStockCount.objects.filter(
            lines__product__section__in=sections,
        ).distinct(),
        pk=opening_stock_id,
    )
    lines = opening_stock.lines.filter(
        product__section__in=sections,
    ).select_related(
        "product",
        "product__section",
        "product__section__branch",
    ).order_by(
        "product__section__branch__name",
        "product__section__name",
        "product__name",
    )
    export_time = timezone.now()
    rows = [
        (
            f"{line.product.sku} - {line.product.name}",
            line.product.section.branch.name,
            line.product.section.get_name_display(),
            line.expected_quantity,
            line.actual_quantity,
            line.variance,
            line.product.get_unit_display(),
            (
                "Superseded"
                if line.superseded
                else (
                    "Scheduled"
                    if opening_stock.effective_at > export_time
                    else "Effective"
                )
            ),
        )
        for line in lines
    ]
    summary = (
        f"Submitted {timezone.localtime(opening_stock.submitted_at):%Y-%m-%d %H:%M}; "
        f"effective {timezone.localtime(opening_stock.effective_at):%Y-%m-%d %H:%M}"
    )
    if spreadsheet:
        return excel_download(
            filename="opening_stock.xlsx",
            title="Opening Stock",
            headers=[
                "Item",
                "Branch",
                "Section",
                "Expected",
                "Actual Count",
                "Variance",
                "UoM",
                "Status",
            ],
            rows=rows,
            summary=summary,
        )
    return pdf_download(
        filename="opening_stock.pdf",
        title="Opening Stock",
        headers=[
            "Item",
            "Branch",
            "Section",
            "Expected",
            "Actual Count",
            "Variance",
            "UoM",
            "Status",
        ],
        rows=rows,
        summary=summary,
    )


@login_required
def opening_stock_pdf(request, opening_stock_id):
    return _opening_stock_export(request, opening_stock_id, spreadsheet=False)


@login_required
def opening_stock_excel(request, opening_stock_id):
    return _opening_stock_export(request, opening_stock_id, spreadsheet=True)


@login_required
def physical_count_sheet_pdf(request):
    sections = scoped_sections(request.user)
    products = Product.objects.filter(
        section__in=sections,
        active=True,
    ).select_related("section").order_by(
        "section__branch__name",
        "section__name",
        "name",
    )
    rows = [
        (
            f"{product.sku} - {product.name}",
            product.get_unit_display(),
            "-",
        )
        for product in products
    ]
    return pdf_download(
        filename="physical_count_sheet.pdf",
        title="Physical Inventory Count",
        headers=["Item", "UoM", "Actual Count"],
        rows=rows,
    )


@login_required
def receive(request):
    sections = scoped_sections(request.user)
    form = StockMovementForm(request.POST or None, sections=sections, movement="in")
    if request.method == "POST" and form.is_valid():
        try:
            receive_stock(product=form.cleaned_data["product"], quantity=form.cleaned_data["quantity"], user=request.user, reason=form.cleaned_data["reason"], request=request)
            messages.success(request, "Stock received successfully.")
            return redirect("inventory")
        except ValidationError as e: form.add_error(None, e.messages)
    return render_form(request, form, "Receive Stock", "Record stock received into a Chicken or Pizza section.")

@login_required
def issue(request):
    sections = scoped_sections(request.user)
    form = StockMovementForm(request.POST or None, sections=sections, movement="out")
    if request.method == "POST" and form.is_valid():
        try:
            issue_stock(product=form.cleaned_data["product"], quantity=form.cleaned_data["quantity"], user=request.user, reason=form.cleaned_data["reason"], request=request)
            messages.success(request, "Stock issued successfully.")
            return redirect("inventory")
        except ValidationError as e: form.add_error(None, e.messages)
    return render_form(request, form, "Issue Stock", "Issue stock for production, sales, or other approved use.")

@login_required
def adjust(request):
    sections = scoped_sections(request.user)
    form = AdjustmentForm(request.POST or None, sections=sections)
    if request.method == "POST" and form.is_valid():
        try:
            adjust_stock(product=form.cleaned_data["product"], delta=form.cleaned_data["delta"], user=request.user, reason=form.cleaned_data["reason"], request=request)
            messages.success(request, "Stock adjusted successfully.")
            return redirect("inventory")
        except ValidationError as e: form.add_error(None, e.messages)
    return render_form(request, form, "Adjust Stock", "Use a positive number to increase stock or a negative number to decrease it.")

@login_required
def transfer(request):
    sections = scoped_sections(request.user)
    form = TransferForm(request.POST or None, sections=sections)
    if request.method == "POST" and form.is_valid():
        try:
            transfer_stock(product=form.cleaned_data["product"], destination_section=form.cleaned_data["destination_section"], quantity=form.cleaned_data["quantity"], user=request.user, reason=form.cleaned_data["reason"], request=request)
            messages.success(request, "Stock transferred successfully.")
            return redirect("inventory")
        except ValidationError as e: form.add_error(None, e.messages)
    return render_form(request, form, "Stock Transfer", "Transfer stock between accessible Chicken/Pizza sections that share the same SKU.")

@login_required
def staff(request):
    sections = scoped_sections(request.user)
    branches = scoped_branches(request.user)
    employees = Employee.objects.filter(
        Q(section__in=sections) | Q(additional_section__in=sections),
        branch__in=branches,
        active=True,
    ).select_related("branch", "section", "additional_section").distinct()
    return render(request, "dashboard/staff.html", {"page_title":"Staff", "employees":employees, "sections":sections, "can_manage_staff":can_manage_staff(request.user)})


@login_required
def staff_clock(request):
    sections = scoped_sections(request.user)
    branches = scoped_branches(request.user).filter(active=True).order_by("name")
    employees = Employee.objects.filter(
        Q(section__in=sections) | Q(additional_section__in=sections),
        branch__in=branches,
        active=True,
    )
    auto_branch = branches.first() if branches.count() == 1 else None
    form = StaffClockInForm(
        request.POST if request.method == "POST" and request.POST.get("action") == "clock_in" else None,
        branches=branches,
        employees=employees,
        auto_branch=auto_branch,
    )

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "clock_in":
            if form.is_valid():
                employee = form.cleaned_data["employee"]
                branch = form.cleaned_data["branch"]
                with transaction.atomic():
                    employee = Employee.objects.select_for_update().get(
                        pk=employee.pk,
                        active=True,
                    )
                    already_clocked_in = Attendance.objects.filter(
                        employee=employee,
                        clock_in__isnull=False,
                        clock_out__isnull=True,
                    ).exists()
                    if already_clocked_in:
                        form.add_error(
                            "employee",
                            "This employee is already clocked in.",
                        )
                    else:
                        clock_in = timezone.now()
                        attendance = Attendance.objects.create(
                            employee=employee,
                            date=business_day_date(timezone.localtime(clock_in)),
                            clock_in=clock_in,
                            branch=branch,
                            shift_type=form.cleaned_data["shift_type"],
                            operational_section=form.cleaned_data[
                                "operational_section"
                            ],
                            station=form.cleaned_data["station"],
                        )
                        log_action(
                            request,
                            "CREATE",
                            "Attendance",
                            attendance.pk,
                            f"Clocked in {employee} at {branch.name}",
                        )
                        messages.success(
                            request,
                            f"{employee.first_name} {employee.last_name} clocked in.",
                        )
                        return redirect("staff_clock")
        elif action == "clock_out":
            attendance = get_object_or_404(
                Attendance.objects.filter(
                    employee__in=employees,
                    clock_in__isnull=False,
                    clock_out__isnull=True,
                ).filter(
                    Q(branch__in=branches)
                    | Q(branch__isnull=True, employee__branch__in=branches)
                ).select_related("employee"),
                pk=request.POST.get("attendance_id"),
            )
            with transaction.atomic():
                attendance = Attendance.objects.select_for_update().get(
                    pk=attendance.pk,
                )
                if attendance.clock_out is not None:
                    messages.error(request, "This attendance record is already clocked out.")
                    return redirect("staff_clock")
                clock_out = timezone.now()
                if clock_out < attendance.clock_in:
                    messages.error(
                        request,
                        "Clock-out time cannot be earlier than clock-in time.",
                    )
                    return redirect("staff_clock")
                attendance.clock_out = clock_out
                attendance.save(update_fields=["clock_out"])
                log_action(
                    request,
                    "UPDATE",
                    "Attendance",
                    attendance.pk,
                    f"Clocked out {attendance.employee}",
                )
            messages.success(
                request,
                f"{attendance.employee.first_name} {attendance.employee.last_name} clocked out.",
            )
            return redirect("staff_clock")
        else:
            messages.error(request, "Choose a valid clock-in or clock-out action.")
            return redirect("staff_clock")

    active_attendance = Attendance.objects.filter(
        employee__in=employees,
        clock_in__isnull=False,
        clock_out__isnull=True,
    ).filter(
        Q(branch__in=branches)
        | Q(branch__isnull=True, employee__branch__in=branches)
    ).select_related("employee", "employee__branch", "branch").order_by(
        "clock_in",
        "employee__last_name",
        "employee__first_name",
    )
    current_time = timezone.localtime()
    return render(request, "dashboard/staff_clock.html", {
        "page_title": "Staff Clock In/Out",
        "form": form,
        "active_attendance": active_attendance,
        "current_time": current_time,
        "current_time_epoch_ms": int(current_time.timestamp() * 1000),
        "clock_timezone": timezone.get_current_timezone_name(),
        "auto_branch": auto_branch,
    })


@login_required
def create_employee(request):
    sections = scoped_sections(request.user)
    if not can_manage_staff(request.user):
        messages.error(request, "You do not have permission to create employees.")
        return redirect("staff")
    form = EmployeeForm(request.POST or None, sections=sections)
    if request.method == "POST" and form.is_valid():
        employee = form.save()
        log_action(request, "CREATE", "Employee", employee.pk, f"Created {employee}")
        messages.success(request, "Employee created successfully.")
        return redirect("staff")
    return render_form(request, form, "Create Employee", "Add a staff member to an accessible branch and section.")

@login_required
def purchasing(request):
    sections = scoped_sections(request.user)
    requests = PurchaseRequest.objects.filter(
        section__in=sections,
        branch__in=scoped_branches(request.user),
    ).select_related("branch", "section", "requested_by").prefetch_related("items__product").order_by("-created_at")
    return render(request, "dashboard/purchasing.html", {"page_title":"Purchasing", "requests":requests, "can_approve":can_approve_purchase(request.user)})

@login_required
@transaction.atomic
def create_purchase_request(request):
    sections = scoped_sections(request.user)
    form = PurchaseRequestForm(request.POST or None, sections=sections)
    if request.method == "POST" and form.is_valid():
        pr = PurchaseRequest.objects.create(branch=form.cleaned_data["branch"], section=form.cleaned_data["section"], requested_by=request.user, status=PurchaseRequest.Status.SUBMITTED, notes=form.cleaned_data["notes"])
        PurchaseRequestItem.objects.create(request=pr, product=form.cleaned_data["product"], quantity=form.cleaned_data["quantity"])
        log_action(request, "CREATE_PURCHASE_REQUEST", "PurchaseRequest", pr.pk, f"Submitted purchase request for {form.cleaned_data['quantity']} {form.cleaned_data['product'].unit} of {form.cleaned_data['product']}")
        messages.success(request, "Purchase request submitted.")
        return redirect("purchasing")
    return render_form(request, form, "Create Purchase Request", "Submit a purchase request for an accessible section.")

@login_required
@transaction.atomic
def approve_purchase(request, request_id):
    sections = scoped_sections(request.user)
    purchase = get_object_or_404(
        PurchaseRequest.objects.select_related("section").filter(
            branch__in=scoped_branches(request.user),
        ),
        pk=request_id,
        section__in=sections,
    )
    if not can_approve_purchase(request.user):
        messages.error(request, "You do not have permission to approve purchase requests.")
        return redirect("purchasing")
    if purchase.status != PurchaseRequest.Status.SUBMITTED:
        messages.warning(request, "Only submitted requests can be approved or rejected.")
        return redirect("purchasing")
    form = ApprovalForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        decision = form.cleaned_data["decision"]
        purchase.status = decision
        purchase.save(update_fields=["status"])
        log_action(request, f"PURCHASE_{decision}", "PurchaseRequest", purchase.pk, form.cleaned_data["notes"])
        messages.success(request, f"Purchase request {decision.lower()}.")
        return redirect("purchasing")
    return render_form(request, form, f"Review Purchase Request #{purchase.pk}", f"Requested by {purchase.requested_by}. Current status: {purchase.get_status_display()}.")

@login_required
def reports(request):
    sections = scoped_sections(request.user)
    return render(request, "dashboard/reports.html", {"page_title":"Reports", "sections":sections,
        "products_count":Product.objects.filter(section__in=sections, active=True).count(),
        "employees_count":Employee.objects.filter(
            Q(section__in=sections) | Q(additional_section__in=sections),
            branch__in=scoped_branches(request.user),
            active=True,
        ).distinct().count(),
        "transactions_count":StockTransaction.objects.filter(
            section__in=sections,
            branch__in=scoped_branches(request.user),
        ).count(),
        "can_view_audit":request.user.has_admin_access(),
        "audit_count":AuditLog.objects.filter(entity__in=["StockTransaction","StockTransfer","Employee","PurchaseRequest"]).count()
        if request.user.has_admin_access() else 0})


@login_required
def staff_hours_report(request):
    today = timezone.localtime().date()
    now = timezone.localtime()
    current_month = today.replace(day=1)
    form = StaffHoursReportForm(
        request.GET or None,
        initial={"month": current_month},
    )
    month_start = current_month
    if request.GET and form.is_valid():
        month_start = form.cleaned_data["month"]
    month_end = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    days_in_month = (month_end - month_start).days
    expected_hours = (
        Decimal(days_in_month) * Decimal("8") * Decimal("6") / Decimal("7")
    ).quantize(Decimal("0.01"))

    sections = scoped_sections(request.user)
    branches = scoped_branches(request.user)
    employees = Employee.objects.filter(
        Q(section__in=sections) | Q(additional_section__in=sections),
        branch__in=branches,
    ).select_related("branch").distinct().order_by(
        "branch__name",
        "last_name",
        "first_name",
    )
    employee_ids = list(employees.values_list("pk", flat=True))
    totals = {
        employee_id: {
            "scheduled_dates": set(),
            "worked_dates": set(),
            "worked_hours": Decimal("0"),
            "incomplete_clock_ins": 0,
        }
        for employee_id in employee_ids
    }

    scheduled_shifts = Shift.objects.filter(
        employee_id__in=employee_ids,
        section__in=sections,
        date__gte=month_start,
        date__lt=month_end,
    ).only("employee_id", "date")
    for shift in scheduled_shifts:
        employee_totals = totals[shift.employee_id]
        employee_totals["scheduled_dates"].add(shift.date)

    active_clock_ins = {
        (row["employee"].pk, row["attendance_date"])
        for row in current_shift_roster(sections, now)
        if row["shift_status"] == "On shift"
        and row["clock_in_status"] == "Clocked in"
    }
    incomplete_clock_ins = 0
    attendance_records = Attendance.objects.filter(
        employee_id__in=employee_ids,
        date__gte=month_start,
        date__lt=month_end,
        clock_in__isnull=False,
    ).filter(
        Q(branch__in=branches)
        | Q(branch__isnull=True, employee__branch__in=branches)
    ).order_by("date", "clock_in")
    for attendance in attendance_records:
        employee_totals = totals[attendance.employee_id]
        employee_totals["worked_dates"].add(attendance.date)
        if attendance.clock_out is not None:
            clock_out = attendance.clock_out
        elif (
            attendance.clock_in <= now
            and (
                attendance.date == today
                or (attendance.employee_id, attendance.date) in active_clock_ins
            )
        ):
            clock_out = now
        else:
            employee_totals["incomplete_clock_ins"] += 1
            incomplete_clock_ins += 1
            continue

        if clock_out < attendance.clock_in:
            employee_totals["incomplete_clock_ins"] += 1
            incomplete_clock_ins += 1
            continue
        employee_totals["worked_hours"] += duration_in_hours(
            attendance.clock_in,
            clock_out,
        )

    report_rows = []
    for employee in employees:
        employee_totals = totals[employee.pk]
        worked_hours = employee_totals["worked_hours"].quantize(Decimal("0.01"))
        report_rows.append({
            "employee": employee,
            "scheduled_days": len(employee_totals["scheduled_dates"]),
            "expected_hours": expected_hours,
            "worked_days": len(employee_totals["worked_dates"]),
            "worked_hours": worked_hours,
            "variance": worked_hours - expected_hours,
            "incomplete_clock_ins": employee_totals["incomplete_clock_ins"],
        })

    return render(request, "dashboard/staff_hours.html", {
        "page_title": "Employee Hours",
        "form": form,
        "month_start": month_start,
        "month_label": month_start.strftime("%B %Y"),
        "report_rows": report_rows,
        "incomplete_clock_ins": incomplete_clock_ins,
    })


@login_required
def audit_logs(request):
    if not request.user.has_admin_access():
        messages.error(request, "Only administrators can view the audit log.")
        return redirect("dashboard")
    logs = AuditLog.objects.select_related("user")[:250]
    return render(request, "dashboard/audit.html", {"page_title":"Audit Log", "logs":logs})

@login_required
def section_detail(request, section_id):
    section = get_object_or_404(scoped_sections(request.user), pk=section_id)
    products = Product.objects.filter(section=section, active=True).select_related("category")
    employees = Employee.objects.filter(
        Q(section=section) | Q(additional_section=section),
        active=True,
    ).select_related("section", "additional_section")
    transactions = StockTransaction.objects.filter(section=section).select_related("product", "created_by").order_by("-created_at")[:20]
    return render(request, "dashboard/section.html", {"page_title":section.get_name_display(), "section":section, "products":products, "employees":employees, "transactions":transactions, "balances": {p.pk:stock_balance(p) for p in products}})
