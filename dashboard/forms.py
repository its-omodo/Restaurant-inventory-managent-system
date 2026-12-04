import json
from uuid import uuid4

from django import forms
from django.core.exceptions import ValidationError
from branches.models import Branch, Section
from inventory.models import Product
from staff.models import Attendance, Employee
from purchasing.models import PurchaseRequest, PurchaseRequestItem
from inventory.services import stock_balance

class StyledFormMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "input")

class StockMovementForm(StyledFormMixin, forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none(), label="Product")
    quantity = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12)
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=True)

    def __init__(self, *args, sections=None, movement="in", **kwargs):
        super().__init__(*args, **kwargs)
        self.sections = sections
        self.movement = movement
        self.fields["product"].queryset = Product.objects.filter(section__in=sections, active=True).select_related("section")

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        qty = cleaned.get("quantity")
        if product and qty and self.movement in ("out", "transfer") and qty > stock_balance(product):
            raise ValidationError(f"Only {stock_balance(product)} {product.unit} is available for {product.name}.")
        return cleaned

class AdjustmentForm(StyledFormMixin, forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none())
    delta = forms.DecimalField(max_digits=12, decimal_places=2, required=True, label="Adjustment (+/-)")
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.filter(section__in=sections, active=True)

    def clean_delta(self):
        value = self.cleaned_data["delta"]
        if value == 0:
            raise ValidationError("Adjustment cannot be zero.")
        return value


class PhysicalCountForm(StyledFormMixin, forms.Form):
    def __init__(self, products, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.products = list(products)
        for product in self.products:
            self.fields[f"actual_{product.pk}"] = forms.DecimalField(
                min_value=0,
                max_digits=12,
                decimal_places=2,
                label="",
                widget=forms.NumberInput(
                    attrs={
                        "class": "input",
                        "min": "0",
                        "step": "0.01",
                        "aria-label": f"Actual count for {product.name}",
                    }
                ),
            )

    def clean(self):
        cleaned = super().clean()
        if not self.products:
            raise ValidationError("There are no active products available to count.")
        return cleaned


class TransferForm(StyledFormMixin, forms.Form):
    product = forms.ModelChoiceField(queryset=Product.objects.none())
    destination_section = forms.ModelChoiceField(queryset=Section.objects.none(), label="Destination section")
    quantity = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12)
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.sections = sections
        self.fields["product"].queryset = Product.objects.filter(section__in=sections, active=True).select_related("section")
        self.fields["destination_section"].queryset = sections

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get("product")
        dest = cleaned.get("destination_section")
        qty = cleaned.get("quantity")
        if product and dest and product.section_id == dest.pk:
            raise ValidationError("Destination must be different from the source section.")
        if product and qty and qty > stock_balance(product):
            raise ValidationError(f"Only {stock_balance(product)} {product.unit} is available.")
        if product and dest and not Product.objects.filter(sku=product.sku, section=dest, active=True).exists():
            raise ValidationError("Destination section must have the same active SKU before a transfer.")
        return cleaned


def _configure_branch_section_fields(form, sections, section_field_name="section"):
    section_field = form.fields[section_field_name]
    available_sections = sections if sections is not None else Section.objects.none()
    form.fields["branch"].queryset = Branch.objects.filter(
        sections__in=available_sections,
    ).distinct().order_by("name")
    branch_value = (
        form.data.get(form.add_prefix("branch"), "")
        if form.is_bound
        else form.initial.get(
            "branch",
            getattr(getattr(form, "instance", None), "branch_id", ""),
        )
    )
    branch_value = str(getattr(branch_value, "pk", branch_value) or "")

    section_field.queryset = (
        available_sections.filter(branch_id=branch_value)
        if branch_value
        else available_sections.none()
    )

    sections_by_branch = {}
    for section in available_sections.select_related("branch").order_by("branch_id", "name"):
        sections_by_branch.setdefault(str(section.branch_id), []).append(
            (str(section.pk), section.get_name_display())
        )

    if not branch_value:
        section_field.empty_label = "Select a branch first"
    elif sections_by_branch.get(branch_value):
        section_field.empty_label = "Select a section"
    else:
        section_field.empty_label = "No sections available for this branch"

    section_widget = section_field.widget
    while hasattr(section_widget, "widget"):
        section_widget = section_widget.widget

    section_widget.attrs["data-sections-by-branch"] = json.dumps(sections_by_branch)
    section_widget.attrs["data-branch-field"] = form.add_prefix("branch")
    section_widget.attrs["data-select-branch-label"] = "Select a branch first"
    section_widget.attrs["data-select-section-label"] = "Select a section"
    section_widget.attrs["data-no-sections-label"] = "No sections available for this branch"

    if not branch_value or not sections_by_branch.get(branch_value):
        section_widget.attrs["disabled"] = True
    else:
        section_widget.attrs.pop("disabled", None)


class EmployeeForm(StyledFormMixin, forms.ModelForm):
    position = forms.ChoiceField(choices=Employee.POSITION_CHOICES)
    id_number = forms.CharField(
        max_length=30,
        label="National ID Number",
        required=True,
    )
    section_assignment = forms.ChoiceField(
        choices=[("", "Select a branch first")],
        help_text="Both sections are available only to a Shift Supervisor or Restaurant General Manager.",
    )

    class Media:
        js = ("dashboard/employee_form.js",)

    class Meta:
        model = Employee
        fields = ["first_name", "last_name", "id_number", "phone", "position", "branch", "active"]

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["id_number"].required = False
        self.sections = sections if sections is not None else Section.objects.none()
        self.fields["branch"].queryset = Branch.objects.filter(
            sections__in=self.sections,
        ).distinct().order_by("name")

        sections_by_branch = {}
        for section in self.sections.select_related("branch").order_by("branch_id", "name"):
            sections_by_branch.setdefault(str(section.branch_id), []).append(
                (section.name, section.get_name_display())
            )

        if self.instance.pk:
            assignment = (
                "BOTH"
                if self.instance.additional_section_id
                else self.instance.section.name
            )
            self.initial.setdefault("section_assignment", assignment)

        position = (
            self.data.get(self.add_prefix("position"), "")
            if self.is_bound
            else self.initial.get("position", self.instance.position or "")
        )
        branch_value = (
            self.data.get(self.add_prefix("branch"), "")
            if self.is_bound
            else self.initial.get("branch", self.instance.branch_id or "")
        )
        branch_value = str(getattr(branch_value, "pk", branch_value) or "")
        branch_sections = sections_by_branch.get(branch_value, [])
        choices = [("", "Select a branch first")]
        if branch_value:
            choices = [("", "Select a section"), *branch_sections]
        section_names = {name for name, _ in branch_sections}
        if (
            Employee.allows_both_sections(position)
            and {Section.Type.CHICKEN, Section.Type.PIZZA}.issubset(section_names)
        ):
            choices.append(("BOTH", "Both (Chicken and Pizza)"))
        self.fields["section_assignment"].choices = choices
        section_widget = self.fields["section_assignment"].widget
        section_widget.attrs.update({
            "data-sections-by-branch": json.dumps(sections_by_branch),
            "data-eligible-positions": "|".join(sorted(Employee.BOTH_SECTION_POSITIONS)),
            "data-both-option-label": "Both (Chicken and Pizza)",
            "data-select-branch-label": "Select a branch first",
            "data-select-section-label": "Select a section",
            "data-no-sections-label": "No sections available for this branch",
        })
        if not branch_value or not branch_sections:
            section_widget.attrs["disabled"] = True
        else:
            section_widget.attrs.pop("disabled", None)
        self.order_fields([
            "first_name",
            "last_name",
            "id_number",
            "phone",
            "position",
            "branch",
            "section_assignment",
            "active",
        ])
        self._selected_sections = None

    def clean(self):
        cleaned = super().clean()
        branch = cleaned.get("branch")
        assignment = cleaned.get("section_assignment")
        if not branch or not assignment:
            return cleaned

        sections = {
            section.name: section
            for section in self.sections.filter(branch=branch)
        }
        if assignment == "BOTH":
            chicken = sections.get(Section.Type.CHICKEN)
            pizza = sections.get(Section.Type.PIZZA)
            if not chicken or not pizza:
                self.add_error(
                    "section_assignment",
                    "Both Chicken and Pizza sections must be available in the selected branch.",
                )
            else:
                self._selected_sections = (chicken, pizza)
        else:
            section = sections.get(assignment)
            if not section:
                self.add_error(
                    "section_assignment",
                    "The selected section is not available in the selected branch.",
                )
            else:
                self._selected_sections = (section, None)
        return cleaned

    def save(self, commit=True):
        employee = super().save(commit=False)
        if not employee.employee_number:
            employee.employee_number = f"EMP-{uuid4().hex[:26].upper()}"
        employee.section, employee.additional_section = self._selected_sections
        if commit:
            employee.save()
            self.save_m2m()
        return employee


class StaffClockInForm(StyledFormMixin, forms.Form):
    branch = forms.ModelChoiceField(
        queryset=Branch.objects.none(),
        label="Branch",
    )
    employee = forms.ModelChoiceField(
        queryset=Employee.objects.none(),
        label="Employee name",
        empty_label="Select an employee",
    )
    shift_type = forms.ChoiceField(
        choices=[("", "Select a shift"), *Attendance.ShiftType.choices],
        label="Shift",
    )
    operational_section = forms.ChoiceField(
        choices=[("", "Select a section"), *Attendance.WorkSection.choices],
        label="Section",
    )
    station = forms.ChoiceField(
        choices=[("", "Select a station"), *Attendance.Station.choices],
        label="Station",
    )

    def __init__(
        self,
        *args,
        branches=None,
        employees=None,
        auto_branch=None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.branches = branches if branches is not None else Branch.objects.none()
        self.fields["branch"].queryset = self.branches
        if auto_branch is not None:
            self.initial["branch"] = auto_branch.pk
            self.fields["branch"].disabled = True

        self.fields["employee"].queryset = (
            employees
            if employees is not None
            else Employee.objects.none()
        ).filter(active=True).select_related(
            "branch"
        ).order_by(
            "last_name",
            "first_name",
        )
        self.fields["employee"].label_from_instance = (
            lambda employee: (
                f"{employee.first_name} {employee.last_name} "
                f"({employee.branch.name})"
            )
        )

    def clean(self):
        cleaned = super().clean()
        branch = cleaned.get("branch")
        employee = cleaned.get("employee")
        if branch and employee and employee.branch_id != branch.pk:
            self.add_error(
                "employee",
                "Select an employee assigned to the selected branch.",
            )
        return cleaned


class PurchaseRequestForm(StyledFormMixin, forms.Form):
    branch = forms.ModelChoiceField(queryset=Branch.objects.none())
    section = forms.ModelChoiceField(queryset=Section.objects.none())
    product = forms.ModelChoiceField(queryset=Product.objects.none())
    quantity = forms.DecimalField(min_value=0.01, decimal_places=2, max_digits=12)
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)

    class Media:
        js = ("dashboard/branch_section.js",)

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Branch.objects.order_by("name")
        _configure_branch_section_fields(self, sections)
        self.fields["product"].queryset = Product.objects.filter(section__in=sections, active=True)

    def clean(self):
        cleaned = super().clean()
        branch, section, product = cleaned.get("branch"), cleaned.get("section"), cleaned.get("product")
        if branch and section and section.branch_id != branch.pk:
            raise ValidationError("Section must belong to the selected branch.")
        if section and product and product.section_id != section.pk:
            raise ValidationError("Product must belong to the selected section.")
        return cleaned

class ApprovalForm(StyledFormMixin, forms.Form):
    decision = forms.ChoiceField(choices=[("APPROVED", "Approve"), ("REJECTED", "Reject")])
    notes = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False)

class SaleTransactionForm(StyledFormMixin, forms.Form):
    branch = forms.ModelChoiceField(queryset=Branch.objects.none())
    section = forms.ModelChoiceField(queryset=Section.objects.none())
    transaction_ref = forms.CharField(max_length=80)
    amount = forms.DecimalField(min_value=0.01, max_digits=14, decimal_places=2)
    transaction_time = forms.DateTimeField(widget=forms.DateTimeInput(attrs={"type": "datetime-local"}))

    class Media:
        js = ("dashboard/branch_section.js",)

    def __init__(self, *args, sections=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["branch"].queryset = Branch.objects.order_by("name")
        _configure_branch_section_fields(self, sections)

    def clean(self):
        cleaned = super().clean()
        branch, section = cleaned.get("branch"), cleaned.get("section")
        if branch and section and section.branch_id != branch.pk:
            raise ValidationError("Section must belong to the selected branch.")
        return cleaned

class SalesBudgetForm(StyledFormMixin, forms.Form):
    branch = forms.ModelChoiceField(queryset=Branch.objects.none())
    month = forms.DateField(widget=forms.DateInput(attrs={"type": "month"}), input_formats=["%Y-%m"])
    amount = forms.DecimalField(min_value=0, max_digits=14, decimal_places=2)

    def __init__(self, *args, branches=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.allowed_branches = branches if branches is not None else Branch.objects.none()
        self.fields["branch"].queryset = self.allowed_branches.order_by("name")

    def clean_branch(self):
        branch = self.cleaned_data["branch"]
        if not self.allowed_branches.filter(pk=branch.pk).exists():
            raise ValidationError("You do not have permission to set a sales budget for this branch.")
        return branch

    def clean_month(self):
        value = self.cleaned_data["month"]
        return value.replace(day=1)


class StaffHoursReportForm(StyledFormMixin, forms.Form):
    month = forms.DateField(
        widget=forms.DateInput(attrs={"type": "month"}, format="%Y-%m"),
        input_formats=["%Y-%m"],
        label="Month",
    )

    def clean_month(self):
        return self.cleaned_data["month"].replace(day=1)
