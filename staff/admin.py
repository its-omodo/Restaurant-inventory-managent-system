from django.contrib import admin

from dashboard.admin_forms import BranchSectionAdminForm
from .models import Employee, Attendance, Shift


class EmployeeAdminForm(BranchSectionAdminForm):
    class Meta:
        model = Employee
        fields = "__all__"


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    form = EmployeeAdminForm


admin.site.register(Attendance)
admin.site.register(Shift)
