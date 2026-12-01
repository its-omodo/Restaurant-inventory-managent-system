from django.contrib import admin

from dashboard.admin_forms import BranchSectionAdminForm
from .models import Category, Product, StockTransaction


class StockTransactionAdminForm(BranchSectionAdminForm):
    class Meta:
        model = StockTransaction
        fields = "__all__"


admin.site.register(Category)
admin.site.register(Product)


@admin.register(StockTransaction)
class StockTransactionAdmin(admin.ModelAdmin):
    form = StockTransactionAdminForm
