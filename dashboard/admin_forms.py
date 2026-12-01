from django import forms

from branches.models import Section
from dashboard.forms import _configure_branch_section_fields


class BranchSectionAdminForm(forms.ModelForm):
    class Media:
        js = ("dashboard/branch_section.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "branch" not in self.fields:
            return

        for field_name in ("section", "additional_section"):
            if field_name in self.fields:
                _configure_branch_section_fields(
                    self,
                    Section.objects.all(),
                    section_field_name=field_name,
                )
