from django.contrib import admin

from dashboard.admin_forms import BranchSectionAdminForm
from .models import Supplier, PurchaseRequest, PurchaseRequestItem


class PurchaseRequestAdminForm(BranchSectionAdminForm):
    class Meta:
        model = PurchaseRequest
        fields = "__all__"


admin.site.register(Supplier)


@admin.register(PurchaseRequest)
class PurchaseRequestAdmin(admin.ModelAdmin):
    form = PurchaseRequestAdminForm


admin.site.register(PurchaseRequestItem)
