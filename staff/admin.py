from django.contrib import admin

from dashboard.admin_forms import BranchSectionAdminForm
from .models import Employee, Attendance, Shift


class EmployeeAdminForm(BranchSectionAdminForm):
    class Meta:
        model = Employee
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "id_number" in self.fields:
            self.fields["id_number"].required = not bool(self.instance.pk)


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    form = EmployeeAdminForm


admin.site.register(Attendance)
admin.site.register(Shift)
