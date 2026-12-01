from django.contrib import admin

from dashboard.admin_forms import BranchSectionAdminForm
from .models import SaleTransaction, SalesBudget


class SaleTransactionAdminForm(BranchSectionAdminForm):
    class Meta:
        model = SaleTransaction
        fields = "__all__"


@admin.register(SaleTransaction)
class SaleTransactionAdmin(admin.ModelAdmin):
    list_display = ("transaction_ref", "branch", "section", "amount", "transaction_time")
    list_filter = ("branch", "section")
    search_fields = ("transaction_ref",)
    form = SaleTransactionAdminForm


@admin.register(SalesBudget)
class SalesBudgetAdmin(admin.ModelAdmin):
    list_display = ("branch", "month", "amount")
    list_filter = ("branch",)
