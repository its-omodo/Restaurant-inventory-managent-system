from django.urls import path
from .views import *

urlpatterns = [
    path("", dashboard, name="dashboard"),
    path("sales/record/", record_sale, name="record_sale"),
    path("sales/budget/", set_sales_budget, name="set_sales_budget"),
    path("inventory/", inventory, name="inventory"),
    path("inventory/count/", physical_stock_count, name="physical_stock_count"),
    path("inventory/stock-at-hand.pdf", stock_at_hand_pdf, name="stock_at_hand_pdf"),
    path("inventory/stock-at-hand.xlsx", stock_at_hand_excel, name="stock_at_hand_excel"),
    path("inventory/receive/", receive, name="receive_stock"),
    path("inventory/issue/", issue, name="issue_stock"),
    path("inventory/adjust/", adjust, name="adjust_stock"),
    path("inventory/transfer/", transfer, name="transfer_stock"),
    path("staff/", staff, name="staff"),
    path("staff/clock/", staff_clock, name="staff_clock"),
    path("staff/create/", create_employee, name="create_employee"),
    path("purchasing/", purchasing, name="purchasing"),
    path("purchasing/create/", create_purchase_request, name="create_purchase_request"),
    path("purchasing/<int:request_id>/review/", approve_purchase, name="approve_purchase"),
    path("reports/", reports, name="reports"),
    path("reports/opening-stock/", opening_stock_reports, name="opening_stock_reports"),
    path(
        "reports/opening-stock/<int:opening_stock_id>/pdf/",
        opening_stock_pdf,
        name="opening_stock_pdf",
    ),
    path(
        "reports/opening-stock/<int:opening_stock_id>/xlsx/",
        opening_stock_excel,
        name="opening_stock_excel",
    ),
    path(
        "reports/physical-count-sheet.pdf",
        physical_count_sheet_pdf,
        name="physical_count_sheet_pdf",
    ),
    path("reports/staff-hours/", staff_hours_report, name="staff_hours_report"),
    path("audit/", audit_logs, name="audit_logs"),
    path("section/<int:section_id>/", section_detail, name="section_detail"),
]
