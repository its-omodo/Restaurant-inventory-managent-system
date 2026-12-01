from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from branches.models import Branch, Section
from dashboard.forms import (
    EmployeeForm,
    PurchaseRequestForm,
    SaleTransactionForm,
    SalesBudgetForm,
)
from inventory.admin import StockTransactionAdminForm
from purchasing.admin import PurchaseRequestAdminForm
from sales.admin import SaleTransactionAdminForm
from staff.admin import EmployeeAdminForm
from staff.models import Employee


class BranchChoiceFormTests(TestCase):
    def setUp(self):
        self.branch = Branch.objects.create(code="NORTH", name="North")
        self.other_branch = Branch.objects.create(code="SOUTH", name="South")
        self.inactive_branch = Branch.objects.create(
            code="CLOSED",
            name="Closed",
            active=False,
        )
        self.section = Section.objects.create(
            branch=self.branch,
            name=Section.Type.CHICKEN,
        )
        self.pizza_section = Section.objects.create(
            branch=self.branch,
            name=Section.Type.PIZZA,
        )
        self.other_section = Section.objects.create(
            branch=self.other_branch,
            name=Section.Type.PIZZA,
        )
        self.allowed_sections = Section.objects.filter(pk=self.section.pk)
        self.allowed_branches = Branch.objects.filter(pk=self.branch.pk)

    def employee_data(self, position, section_assignment, branch=None):
        return {
            "first_name": "Test",
            "last_name": "Employee",
            "phone": "",
            "position": position,
            "branch": (branch or self.branch).pk,
            "section_assignment": section_assignment,
            "active": "on",
        }

    def test_branch_fields_list_every_branch(self):
        forms = (
            EmployeeForm(sections=self.allowed_sections),
            PurchaseRequestForm(sections=self.allowed_sections),
            SaleTransactionForm(sections=self.allowed_sections),
            SalesBudgetForm(branches=self.allowed_branches),
        )
        expected_branch_ids = {
            self.branch.pk,
            self.other_branch.pk,
            self.inactive_branch.pk,
        }

        for form in forms:
            with self.subTest(form=form.__class__.__name__):
                branch_ids = set(form.fields["branch"].queryset.values_list("pk", flat=True))
                self.assertEqual(branch_ids, expected_branch_ids)

    def test_new_employee_position_is_a_dropdown_with_three_roles(self):
        form = EmployeeForm(sections=self.allowed_sections)

        self.assertIsInstance(form.fields["position"].widget, forms.Select)
        self.assertNotIn("employee_number", form.fields)
        self.assertNotIn("email", form.fields)
        self.assertEqual(
            list(form.fields["position"].choices),
            list(Employee.POSITION_CHOICES),
        )

    def test_branch_sections_remain_scoped(self):
        form = PurchaseRequestForm(
            data={"branch": self.branch.pk, "section": self.section.pk},
            sections=self.allowed_sections,
        )

        section_ids = set(form.fields["section"].queryset.values_list("pk", flat=True))

        self.assertEqual(section_ids, {self.section.pk})

    def test_branch_section_fields_are_disabled_until_branch_is_selected(self):
        for form_class in (PurchaseRequestForm, SaleTransactionForm):
            with self.subTest(form=form_class.__name__):
                form = form_class(sections=Section.objects.all())

                self.assertTrue(form.fields["section"].widget.attrs["disabled"])
                self.assertFalse(form.fields["section"].queryset.exists())

    def test_branch_section_fields_filter_choices_and_reject_other_branches(self):
        for form_class in (PurchaseRequestForm, SaleTransactionForm):
            with self.subTest(form=form_class.__name__):
                form = form_class(
                    data={
                        "branch": self.other_branch.pk,
                        "section": self.other_section.pk,
                    },
                    sections=Section.objects.all(),
                )
                section_ids = set(
                    form.fields["section"].queryset.values_list("pk", flat=True)
                )

                self.assertEqual(section_ids, {self.other_section.pk})
                self.assertNotIn("disabled", form.fields["section"].widget.attrs)
                self.assertIn("data-sections-by-branch", form.fields["section"].widget.attrs)

                invalid_form = form_class(
                    data={
                        "branch": self.other_branch.pk,
                        "section": self.section.pk,
                    },
                    sections=Section.objects.all(),
                )
                self.assertIn("section", invalid_form.errors)

    def test_admin_branch_section_fields_are_filtered_and_disabled_initially(self):
        admin_forms = (
            EmployeeAdminForm,
            StockTransactionAdminForm,
            PurchaseRequestAdminForm,
            SaleTransactionAdminForm,
        )
        for form_class in admin_forms:
            with self.subTest(form=form_class.__name__):
                form = form_class()
                section_widget = form.fields["section"].widget
                while hasattr(section_widget, "widget"):
                    section_widget = section_widget.widget

                self.assertTrue(section_widget.attrs["disabled"])
                self.assertFalse(form.fields["section"].queryset.exists())

                form = form_class(
                    data={
                        "branch": self.other_branch.pk,
                        "section": self.other_section.pk,
                    }
                )
                section_widget = form.fields["section"].widget
                while hasattr(section_widget, "widget"):
                    section_widget = section_widget.widget
                section_ids = set(
                    form.fields["section"].queryset.values_list("pk", flat=True)
                )
                self.assertEqual(section_ids, {self.other_section.pk})
                self.assertNotIn("disabled", section_widget.attrs)
                self.assertIn("data-sections-by-branch", section_widget.attrs)

                invalid_form = form_class(
                    data={
                        "branch": self.other_branch.pk,
                        "section": self.section.pk,
                    }
                )
                self.assertIn("section", invalid_form.errors)

        employee_form = EmployeeAdminForm(
            data={
                "branch": self.other_branch.pk,
                "section": self.other_section.pk,
                "additional_section": self.other_section.pk,
            }
        )
        self.assertEqual(
            set(
                employee_form.fields["additional_section"].queryset.values_list(
                    "pk", flat=True
                )
            ),
            {self.other_section.pk},
        )

    def test_employee_section_is_disabled_until_branch_is_selected(self):
        form = EmployeeForm(sections=Section.objects.all())

        self.assertTrue(form.fields["section_assignment"].widget.attrs["disabled"])
        self.assertEqual(
            list(form.fields["section_assignment"].choices),
            [("", "Select a branch first")],
        )

    def test_employee_section_choices_are_limited_to_selected_branch(self):
        form = EmployeeForm(
            data=self.employee_data(
                "Team Member",
                Section.Type.PIZZA,
                branch=self.other_branch,
            ),
            sections=Section.objects.all(),
        )

        self.assertEqual(
            list(form.fields["section_assignment"].choices),
            [("", "Select a section"), (Section.Type.PIZZA, "Pizza")],
        )
        self.assertTrue(form.is_valid(), form.errors)

        wrong_section_form = EmployeeForm(
            data=self.employee_data(
                "Team Member",
                Section.Type.CHICKEN,
                branch=self.other_branch,
            ),
            sections=Section.objects.all(),
        )
        self.assertFalse(wrong_section_form.is_valid())
        self.assertIn("section_assignment", wrong_section_form.errors)

    def test_sales_budget_rejects_branch_outside_allowed_scope(self):
        form = SalesBudgetForm(
            data={
                "branch": self.other_branch.pk,
                "month": "2026-12",
                "amount": "500",
            },
            branches=self.allowed_branches,
        )

        self.assertFalse(form.is_valid())
        self.assertIn("branch", form.errors)

    def test_sales_budget_accepts_allowed_branch(self):
        form = SalesBudgetForm(
            data={
                "branch": self.branch.pk,
                "month": "2026-12",
                "amount": "500",
            },
            branches=self.allowed_branches,
        )

        self.assertTrue(form.is_valid(), form.errors)

    def test_both_sections_allowed_for_exact_eligible_positions(self):
        for position in (
            "Shift Supervisor",
            "Restaurant General Manager",
        ):
            with self.subTest(position=position):
                form = EmployeeForm(
                    data=self.employee_data(position, "BOTH"),
                    sections=Section.objects.filter(branch=self.branch),
                )

                self.assertIn(
                    ("BOTH", "Both (Chicken and Pizza)"),
                    form.fields["section_assignment"].choices,
                )
                self.assertTrue(form.is_valid(), form.errors)
                employee = form.save()
                self.assertEqual(employee.section, self.section)
                self.assertEqual(employee.additional_section, self.pizza_section)

    def test_both_sections_rejected_for_other_positions(self):
        form = EmployeeForm(
            data=self.employee_data("Team Member", "BOTH"),
            sections=Section.objects.filter(branch=self.branch),
        )

        self.assertNotIn(
            ("BOTH", "Both (Chicken and Pizza)"),
            form.fields["section_assignment"].choices,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("section_assignment", form.errors)

    def test_other_positions_can_be_assigned_to_one_section(self):
        form = EmployeeForm(
            data=self.employee_data("Team Member", Section.Type.PIZZA),
            sections=Section.objects.filter(branch=self.branch),
        )

        self.assertTrue(form.is_valid(), form.errors)
        employee = form.save()
        self.assertTrue(employee.employee_number.startswith("EMP-"))
        self.assertLessEqual(len(employee.employee_number), 30)
        self.assertEqual(employee.email, "")
        self.assertEqual(employee.section, self.pizza_section)
        self.assertIsNone(employee.additional_section)

    def test_model_rejects_both_sections_for_other_positions(self):
        employee = Employee(
            employee_number="TEAM-MEMBER-3",
            first_name="Test",
            last_name="Employee",
            position="Team Member",
            branch=self.branch,
            section=self.section,
            additional_section=self.pizza_section,
        )

        with self.assertRaises(ValidationError):
            employee.full_clean()

    def test_staff_list_includes_employees_assigned_to_additional_section(self):
        dual_section_employee = Employee.objects.create(
            employee_number="SUPERVISOR-2",
            first_name="Dual",
            last_name="Section",
            position="Shift Supervisor",
            branch=self.branch,
            section=self.section,
            additional_section=self.pizza_section,
        )
        chicken_only_employee = Employee.objects.create(
            employee_number="CHICKEN-ONLY",
            first_name="Chicken",
            last_name="Only",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        user = get_user_model().objects.create_user(
            username="pizza-supervisor",
            password="test-password",
            role=Role.PIZZA_SUPERVISOR,
        )
        user.sections.add(self.pizza_section)
        self.client.force_login(user)

        response = self.client.get(reverse("staff"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, dual_section_employee.employee_number)
        self.assertContains(response, "Chicken and Pizza")
        self.assertNotContains(response, chicken_only_employee.employee_number)
