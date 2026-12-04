from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from accounts.models import Role
from branches.models import Branch, Section
from dashboard.forms import (
    EmployeeForm,
    PurchaseRequestForm,
    SaleTransactionForm,
    SalesBudgetForm,
    StaffClockInForm,
)
from dashboard.views import (
    business_day_date,
    business_day_window,
    next_business_day_start,
    scoped_sections,
)
from inventory.admin import StockTransactionAdminForm
from inventory.models import (
    Category,
    OpeningStockCount,
    OpeningStockCountLine,
    Product,
    StockTransaction,
)
from inventory.services import stock_balance
from purchasing.admin import PurchaseRequestAdminForm
from sales.models import SaleTransaction
from sales.admin import SaleTransactionAdminForm
from staff.admin import EmployeeAdminForm
from staff.models import Attendance, Employee, Shift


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
            "id_number": "123456789",
            "phone": "",
            "position": position,
            "branch": (branch or self.branch).pk,
            "section_assignment": section_assignment,
            "active": "on",
        }

    def test_branch_fields_only_list_accessible_branches(self):
        forms = (
            EmployeeForm(sections=self.allowed_sections),
            PurchaseRequestForm(sections=self.allowed_sections),
            SaleTransactionForm(sections=self.allowed_sections),
            SalesBudgetForm(branches=self.allowed_branches),
        )
        expected_branch_ids = {self.branch.pk}

        for form in forms:
            with self.subTest(form=form.__class__.__name__):
                branch_ids = set(form.fields["branch"].queryset.values_list("pk", flat=True))
                self.assertEqual(branch_ids, expected_branch_ids)

    def test_new_employee_position_is_a_dropdown_with_marketing(self):
        form = EmployeeForm(sections=self.allowed_sections)

        self.assertIsInstance(form.fields["position"].widget, forms.Select)
        self.assertNotIn("employee_number", form.fields)
        self.assertNotIn("email", form.fields)
        self.assertIn("id_number", form.fields)
        self.assertTrue(form.fields["id_number"].required)
        self.assertEqual(form.fields["id_number"].label, "National ID Number")
        self.assertEqual(
            list(form.fields["position"].choices),
            list(Employee.POSITION_CHOICES),
        )
        self.assertIn(("Marketing", "Marketing"), form.fields["position"].choices)

    def test_staff_clock_form_automatically_uses_single_accessible_branch(self):
        employee = Employee.objects.create(
            employee_number="CLOCK-FORM",
            first_name="Clock",
            last_name="Employee",
            position="Marketing",
            branch=self.branch,
            section=self.section,
        )
        Employee.objects.create(
            employee_number="CLOCK-FORM-OTHER-SECTION",
            first_name="Other",
            last_name="Section",
            position="Team Member",
            branch=self.branch,
            section=self.pizza_section,
        )
        form = StaffClockInForm(
            branches=Branch.objects.filter(pk=self.branch.pk),
            employees=Employee.objects.filter(section__in=self.allowed_sections),
            auto_branch=self.branch,
        )

        self.assertTrue(form.fields["branch"].disabled)
        self.assertEqual(form["branch"].value(), self.branch.pk)
        self.assertEqual(
            list(form.fields["employee"].queryset),
            [employee],
        )
        self.assertEqual(
            list(form.fields["shift_type"].choices),
            [("", "Select a shift"), *Attendance.ShiftType.choices],
        )
        self.assertEqual(
            list(form.fields["operational_section"].choices),
            [("", "Select a section"), *Attendance.WorkSection.choices],
        )
        self.assertEqual(
            list(form.fields["station"].choices),
            [("", "Select a station"), *Attendance.Station.choices],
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

    def test_employee_can_be_assigned_to_marketing_section(self):
        marketing_section = Section.objects.create(
            branch=self.branch,
            name=Section.Type.MARKETING,
        )
        form = EmployeeForm(
            data=self.employee_data("Marketing", Section.Type.MARKETING),
            sections=Section.objects.filter(
                branch=self.branch,
            ),
        )

        self.assertIn(
            (Section.Type.MARKETING, "Marketing"),
            form.fields["section_assignment"].choices,
        )
        self.assertTrue(form.is_valid(), form.errors)
        employee = form.save()
        self.assertEqual(employee.section, marketing_section)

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
        self.assertEqual(employee.id_number, "123456789")
        self.assertEqual(employee.email, "")
        self.assertEqual(employee.section, self.pizza_section)
        self.assertIsNone(employee.additional_section)

    def test_new_employee_requires_national_id_number(self):
        data = self.employee_data("Team Member", Section.Type.CHICKEN)
        data.pop("id_number")
        form = EmployeeForm(
            data=data,
            sections=Section.objects.filter(branch=self.branch),
        )

        self.assertFalse(form.is_valid())
        self.assertIn("id_number", form.errors)

    def test_legacy_employee_can_be_edited_without_national_id_number(self):
        employee = Employee.objects.create(
            employee_number="LEGACY-EMP",
            first_name="Legacy",
            last_name="Employee",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )

        form = EmployeeForm(
            instance=employee,
            sections=Section.objects.filter(branch=self.branch),
        )

        self.assertFalse(form.fields["id_number"].required)

    def test_admin_requires_id_for_new_staff_but_not_legacy_records(self):
        admin_form = EmployeeAdminForm()
        self.assertTrue(admin_form.fields["id_number"].required)

        employee = Employee.objects.create(
            employee_number="ADMIN-LEGACY",
            first_name="Admin",
            last_name="Legacy",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        admin_form = EmployeeAdminForm(instance=employee)
        self.assertFalse(admin_form.fields["id_number"].required)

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
            id_number="123456789",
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
        self.assertContains(response, "National ID Number")
        self.assertContains(response, dual_section_employee.id_number)
        self.assertContains(response, "Chicken and Pizza")
        self.assertNotContains(response, chicken_only_employee.employee_number)

    def test_rgm_and_ss_are_scoped_to_assigned_branches(self):
        for role in (Role.RGM, Role.SS):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(
                    username=f"branch-user-{role.lower()}",
                    password="test-password",
                    role=role,
                )
                user.branches.add(self.branch)

                self.assertEqual(
                    set(scoped_sections(user).values_list("pk", flat=True)),
                    {self.section.pk, self.pizza_section.pk},
                )

    def test_dashboard_sections_only_show_branches_assigned_to_rgm_and_ss(self):
        for role in (Role.RGM, Role.SS):
            with self.subTest(role=role):
                user = get_user_model().objects.create_user(
                    username=f"sections-{role.lower()}",
                    password="test-password",
                    role=role,
                )
                user.branches.add(self.branch)
                self.client.force_login(user)

                response = self.client.get(reverse("dashboard"))

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    set(response.context["branches"].values_list("pk", flat=True)),
                    {self.branch.pk},
                )
                self.assertContains(response, self.branch.name)
                self.assertNotContains(response, self.other_branch.name)

    def test_above_store_has_all_branch_sections(self):
        user = get_user_model().objects.create_user(
            username="above-store-user",
            password="test-password",
            role=Role.ABOVE_STORE,
        )

        self.assertEqual(
            set(scoped_sections(user).values_list("pk", flat=True)),
            {self.section.pk, self.pizza_section.pk, self.other_section.pk},
        )

    def test_business_day_stays_open_until_four_am(self):
        before_close = timezone.make_aware(datetime(2026, 12, 2, 3, 59))
        at_close = timezone.make_aware(datetime(2026, 12, 2, 4, 0))

        self.assertEqual(business_day_date(before_close), date(2026, 12, 1))
        self.assertEqual(business_day_date(at_close), date(2026, 12, 2))
        self.assertEqual(
            business_day_window(date(2026, 12, 1)),
            (
                timezone.make_aware(datetime(2026, 12, 1, 8, 0)),
                timezone.make_aware(datetime(2026, 12, 2, 4, 0)),
            ),
        )

    def test_next_business_day_stock_opening_is_eight_am(self):
        before_open = timezone.make_aware(datetime(2026, 12, 2, 7, 0))
        after_open = timezone.make_aware(datetime(2026, 12, 2, 9, 0))

        self.assertEqual(
            next_business_day_start(before_open),
            timezone.make_aware(datetime(2026, 12, 2, 8, 0)),
        )
        self.assertEqual(
            next_business_day_start(after_open),
            timezone.make_aware(datetime(2026, 12, 3, 8, 0)),
        )

    def test_physical_count_schedules_variance_and_exports_opening_stock(self):
        category = Category.objects.create(name="Counted Food")
        product = Product.objects.create(
            name="Flour",
            sku="COUNT-FLOUR",
            category=category,
            section=self.section,
            unit=Product.Unit.KG,
        )
        user = get_user_model().objects.create_user(
            username="count-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)

        submitted_at = timezone.make_aware(datetime(2026, 12, 2, 10))
        effective_at = timezone.make_aware(datetime(2026, 12, 3, 8))
        StockTransaction.objects.create(
            product=product,
            branch=self.branch,
            section=self.section,
            transaction_type=StockTransaction.Type.IN,
            quantity=Decimal("10.00"),
            effective_at=submitted_at - timedelta(hours=1),
            created_by=user,
        )
        with patch("dashboard.views.timezone.now", return_value=submitted_at):
            response = self.client.post(
                reverse("physical_stock_count"),
                {f"actual_{product.pk}": "7.50"},
            )

        self.assertRedirects(response, reverse("opening_stock_reports"))
        opening_stock = OpeningStockCount.objects.get()
        self.assertEqual(opening_stock.effective_at, effective_at)
        line = OpeningStockCountLine.objects.get(
            opening_stock_count=opening_stock,
            product=product,
        )
        self.assertEqual(line.expected_quantity, Decimal("10.00"))
        self.assertEqual(line.actual_quantity, Decimal("7.50"))
        self.assertEqual(line.variance, Decimal("-2.50"))
        self.assertEqual(
            stock_balance(product, as_of=effective_at - timedelta(seconds=1)),
            Decimal("10.00"),
        )
        self.assertEqual(
            stock_balance(product, as_of=effective_at),
            Decimal("7.50"),
        )

        response = self.client.get(reverse("opening_stock_reports"))
        self.assertContains(response, "Opening Stock")
        self.assertContains(
            response,
            reverse("opening_stock_excel", args=[opening_stock.pk]),
        )
        excel_response = self.client.get(
            reverse("opening_stock_excel", args=[opening_stock.pk])
        )
        self.assertEqual(
            excel_response["Content-Disposition"],
            'attachment; filename="opening_stock.xlsx"',
        )
        workbook = load_workbook(
            BytesIO(excel_response.content),
            read_only=True,
            data_only=True,
        )
        excel_rows = list(workbook.active.values)
        workbook.close()
        self.assertEqual(excel_rows[0][0], "Opening Stock")
        self.assertEqual(excel_rows[2][4], "Actual Count")
        self.assertEqual(excel_rows[3][4], 7.5)

        pdf_response = self.client.get(
            reverse("opening_stock_pdf", args=[opening_stock.pk])
        )
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))
        self.assertEqual(
            pdf_response["Content-Disposition"],
            'attachment; filename="opening_stock.pdf"',
        )

        with patch("dashboard.views.timezone.now", return_value=submitted_at):
            replacement_response = self.client.post(
                reverse("physical_stock_count"),
                {f"actual_{product.pk}": "6.00"},
            )
        self.assertRedirects(
            replacement_response,
            reverse("opening_stock_reports"),
        )
        line.refresh_from_db()
        self.assertTrue(line.superseded)
        replacement_line = OpeningStockCountLine.objects.get(
            opening_stock_count__effective_at=effective_at,
            product=product,
            superseded=False,
        )
        self.assertEqual(replacement_line.actual_quantity, Decimal("6.00"))
        self.assertEqual(
            stock_balance(product, as_of=effective_at),
            Decimal("6.00"),
        )
        self.assertContains(
            self.client.get(reverse("opening_stock_reports")),
            "Superseded",
        )

    def test_opening_stock_reports_and_downloads_only_include_assigned_branches(self):
        category = Category.objects.create(name="Branch Count Food")
        local_product = Product.objects.create(
            name="Local Flour",
            sku="LOCAL-FLOUR",
            category=category,
            section=self.section,
            unit=Product.Unit.KG,
        )
        other_product = Product.objects.create(
            name="Other Flour",
            sku="OTHER-FLOUR",
            category=category,
            section=self.other_section,
            unit=Product.Unit.KG,
        )
        user = get_user_model().objects.create_user(
            username="branch-count-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        opening_stock = OpeningStockCount.objects.create(
            submitted_by=user,
            effective_at=timezone.now(),
        )
        OpeningStockCountLine.objects.create(
            opening_stock_count=opening_stock,
            product=local_product,
            expected_quantity=Decimal("10"),
            actual_quantity=Decimal("9"),
            variance=Decimal("-1"),
        )
        OpeningStockCountLine.objects.create(
            opening_stock_count=opening_stock,
            product=other_product,
            expected_quantity=Decimal("20"),
            actual_quantity=Decimal("18"),
            variance=Decimal("-2"),
            superseded=True,
        )
        other_only_count = OpeningStockCount.objects.create(
            submitted_by=user,
            effective_at=timezone.now(),
        )
        OpeningStockCountLine.objects.create(
            opening_stock_count=other_only_count,
            product=other_product,
            expected_quantity=Decimal("20"),
            actual_quantity=Decimal("18"),
            variance=Decimal("-2"),
        )
        self.client.force_login(user)

        response = self.client.get(reverse("opening_stock_reports"))

        self.assertEqual(
            [row.pk for row in response.context["opening_stocks"]],
            [opening_stock.pk],
        )
        visible_count = response.context["opening_stocks"][0]
        self.assertEqual(visible_count.active_lines, 1)
        self.assertEqual(visible_count.superseded_lines, 0)
        excel_response = self.client.get(
            reverse("opening_stock_excel", args=[opening_stock.pk])
        )
        workbook = load_workbook(
            BytesIO(excel_response.content),
            read_only=True,
            data_only=True,
        )
        export_rows = list(workbook.active.values)
        workbook.close()
        self.assertIn("LOCAL-FLOUR", str(export_rows))
        self.assertNotIn("OTHER-FLOUR", str(export_rows))
        self.assertEqual(
            self.client.get(
                reverse("opening_stock_pdf", args=[other_only_count.pk])
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                reverse("opening_stock_excel", args=[other_only_count.pk])
            ).status_code,
            404,
        )

    def test_stock_at_hand_and_physical_count_sheet_downloads(self):
        category = Category.objects.create(name="Exported Food")
        Product.objects.create(
            name="Rice",
            sku="EXPORT-RICE",
            category=category,
            section=self.section,
            unit=Product.Unit.KG,
        )
        Product.objects.create(
            name="Other Rice",
            sku="OTHER-RICE",
            category=category,
            section=self.other_section,
            unit=Product.Unit.KG,
        )
        user = get_user_model().objects.create_user(
            username="export-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)

        self.assertEqual(
            self.client.get(
                reverse("section_detail", args=[self.other_section.pk])
            ).status_code,
            404,
        )

        excel_response = self.client.get(reverse("stock_at_hand_excel"))
        self.assertEqual(
            excel_response["Content-Disposition"],
            'attachment; filename="stock_at_hand.xlsx"',
        )
        workbook = load_workbook(
            BytesIO(excel_response.content),
            read_only=True,
            data_only=True,
        )
        self.assertEqual(workbook.active["A1"].value, "Stock at Hand")
        workbook_rows = list(workbook.active.values)
        self.assertIn("EXPORT-RICE", str(workbook_rows))
        self.assertNotIn("OTHER-RICE", str(workbook_rows))
        workbook.close()

        pdf_response = self.client.get(reverse("stock_at_hand_pdf"))
        self.assertEqual(pdf_response["Content-Type"], "application/pdf")
        self.assertTrue(pdf_response.content.startswith(b"%PDF"))

        count_sheet_response = self.client.get(
            reverse("physical_count_sheet_pdf")
        )
        self.assertEqual(count_sheet_response["Content-Type"], "application/pdf")
        self.assertTrue(count_sheet_response.content.startswith(b"%PDF"))
        self.assertEqual(
            count_sheet_response["Content-Disposition"],
            'attachment; filename="physical_count_sheet.pdf"',
        )
        with patch(
            "dashboard.views.pdf_download",
            return_value=HttpResponse(status=200),
        ) as pdf_download:
            self.client.get(reverse("physical_count_sheet_pdf"))
        count_sheet_rows = pdf_download.call_args.kwargs["rows"]
        self.assertEqual(len(count_sheet_rows), 1)
        self.assertIn("EXPORT-RICE", count_sheet_rows[0][0])
        self.assertNotIn("OTHER-RICE", str(count_sheet_rows))

    def test_dashboard_sales_use_business_day_windows(self):
        user = get_user_model().objects.create_user(
            username="sales-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)

        sales = (
            ("before-open", datetime(2026, 12, 1, 7, 59), "100"),
            ("tuesday-open", datetime(2026, 12, 1, 8, 0), "10"),
            ("before-close", datetime(2026, 12, 2, 3, 59), "20"),
            ("at-close", datetime(2026, 12, 2, 4, 0), "30"),
            ("before-next-open", datetime(2026, 12, 2, 7, 59), "40"),
            ("wednesday-open", datetime(2026, 12, 2, 8, 0), "50"),
        )
        for reference, transaction_time, amount in sales:
            SaleTransaction.objects.create(
                branch=self.branch,
                section=self.section,
                transaction_ref=reference,
                amount=Decimal(amount),
                transaction_time=timezone.make_aware(transaction_time),
                recorded_by=user,
            )

        self.client.force_login(user)
        dashboard_time = timezone.make_aware(datetime(2026, 12, 2, 10, 0))
        with patch("dashboard.views.timezone.localtime", return_value=dashboard_time):
            response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["current_sales"], Decimal("50"))
        self.assertEqual(response.context["current_transaction_count"], 1)
        self.assertEqual(response.context["mtd_sales"], Decimal("30"))
        self.assertEqual(
            response.context["current_transactions"][0].transaction_ref,
            "wednesday-open",
        )
        self.assertEqual(response.context["graph_points"][0]["actual"], Decimal("30"))

    def test_staff_can_clock_in_and_out_and_dashboard_shows_worked_hours(self):
        employee = Employee.objects.create(
            employee_number="CLOCK-1",
            first_name="Clock",
            last_name="Worker",
            position="Marketing",
            branch=self.branch,
            section=self.section,
        )
        user = get_user_model().objects.create_user(
            username="clock-staff-user",
            password="test-password",
            role=Role.SS,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)

        clock_in = timezone.make_aware(datetime(2026, 12, 2, 9))
        with patch("dashboard.views.timezone.now", return_value=clock_in):
            response = self.client.post(
                reverse("staff_clock"),
                {
                    "action": "clock_in",
                    "employee": employee.pk,
                    "shift_type": Attendance.ShiftType.AM,
                    "operational_section": Attendance.WorkSection.MANAGEMENT,
                    "station": Attendance.Station.DIGITAL_CASHIER,
                },
            )

        self.assertRedirects(response, reverse("staff_clock"))
        attendance = Attendance.objects.get(employee=employee)
        self.assertEqual(attendance.branch, self.branch)
        self.assertEqual(attendance.date, date(2026, 12, 2))
        self.assertEqual(attendance.clock_in, clock_in)
        self.assertEqual(attendance.shift_type, Attendance.ShiftType.AM)
        self.assertEqual(
            attendance.operational_section,
            Attendance.WorkSection.MANAGEMENT,
        )
        self.assertEqual(attendance.station, Attendance.Station.DIGITAL_CASHIER)

        with patch(
            "dashboard.views.timezone.now",
            return_value=clock_in + timedelta(hours=1),
        ):
            duplicate_response = self.client.post(
                reverse("staff_clock"),
                {
                    "action": "clock_in",
                    "employee": employee.pk,
                    "shift_type": Attendance.ShiftType.AM,
                    "operational_section": Attendance.WorkSection.MANAGEMENT,
                    "station": Attendance.Station.DIGITAL_CASHIER,
                },
            )

        self.assertEqual(duplicate_response.status_code, 200)
        self.assertContains(duplicate_response, "already clocked in")
        self.assertEqual(Attendance.objects.filter(employee=employee).count(), 1)

        clock_out = clock_in + timedelta(hours=8)
        with patch("dashboard.views.timezone.now", return_value=clock_out):
            response = self.client.post(
                reverse("staff_clock"),
                {
                    "action": "clock_out",
                    "attendance_id": attendance.pk,
                },
            )

        self.assertRedirects(response, reverse("staff_clock"))
        attendance.refresh_from_db()
        self.assertEqual(attendance.clock_out, clock_out)

        with patch("dashboard.views.timezone.localtime", return_value=clock_out):
            response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        roster_row = response.context["current_shift_staff"][0]
        self.assertEqual(roster_row["employee"], employee)
        self.assertEqual(roster_row["clock_in"], clock_in)
        self.assertEqual(roster_row["clock_out"], clock_out)
        self.assertEqual(roster_row["hours_worked"], Decimal("8.00"))
        self.assertContains(response, "Clock Out")
        self.assertContains(response, "8.00")

    def test_staff_clock_in_cannot_select_an_employee_from_another_branch(self):
        employee = Employee.objects.create(
            employee_number="OTHER-CLOCK",
            first_name="Other",
            last_name="Branch",
            position="Team Member",
            branch=self.other_branch,
            section=self.other_section,
        )
        user = get_user_model().objects.create_user(
            username="branch-clock-user",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)

        response = self.client.post(
            reverse("staff_clock"),
            {
                "action": "clock_in",
                "employee": employee.pk,
                "shift_type": Attendance.ShiftType.PM,
                "operational_section": Attendance.WorkSection.PIZZA,
                "station": Attendance.Station.CASHIER,
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Attendance.objects.filter(employee=employee).exists())
        self.assertContains(response, "Select a valid choice")

    def test_dashboard_shows_shift_roster_and_clock_in_status(self):
        clocked_in_employee = Employee.objects.create(
            employee_number="ON-SHIFT",
            first_name="Clocked",
            last_name="In",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        not_clocked_in_employee = Employee.objects.create(
            employee_number="NOT-CLOCKED",
            first_name="Not",
            last_name="Clocked",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        shift_date = date(2026, 12, 2)
        for employee in (clocked_in_employee, not_clocked_in_employee):
            Shift.objects.create(
                employee=employee,
                date=shift_date,
                start_time=time(8),
                end_time=time(16),
                section=self.section,
                station="Front",
            )
        Attendance.objects.create(
            employee=clocked_in_employee,
            date=shift_date,
            clock_in=timezone.make_aware(datetime(2026, 12, 2, 9)),
        )

        user = get_user_model().objects.create_user(
            username="roster-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)
        now = timezone.make_aware(datetime(2026, 12, 2, 10))
        with patch("dashboard.views.timezone.localtime", return_value=now):
            response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        rows = {
            row["shift"].employee_id: row
            for row in response.context["current_shift_staff"]
        }
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            rows[clocked_in_employee.pk]["clock_in_status"],
            "Clocked in",
        )
        self.assertEqual(
            rows[not_clocked_in_employee.pk]["clock_in_status"],
            "Not clocked in",
        )
        self.assertEqual(rows[clocked_in_employee.pk]["shift_status"], "On shift")

    def test_dashboard_includes_active_overnight_shift_from_previous_date(self):
        employee = Employee.objects.create(
            employee_number="OVERNIGHT",
            first_name="Night",
            last_name="Worker",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        Shift.objects.create(
            employee=employee,
            date=date(2026, 12, 1),
            start_time=time(20),
            end_time=time(4),
            section=self.section,
        )
        Attendance.objects.create(
            employee=employee,
            date=date(2026, 12, 1),
            clock_in=timezone.make_aware(datetime(2026, 12, 1, 20)),
        )
        user = get_user_model().objects.create_user(
            username="overnight-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)
        now = timezone.make_aware(datetime(2026, 12, 2, 2))
        with patch("dashboard.views.timezone.localtime", return_value=now):
            response = self.client.get(reverse("dashboard"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context["current_shift_staff"]), 1)
        row = response.context["current_shift_staff"][0]
        self.assertEqual(row["shift_status"], "On shift")
        self.assertEqual(row["clock_in_status"], "Clocked in")

    def test_employee_hours_report_compares_attendance_with_scheduled_shifts(self):
        employee = Employee.objects.create(
            employee_number="HOURS-1",
            first_name="Worked",
            last_name="Employee",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        underworked_employee = Employee.objects.create(
            employee_number="HOURS-2",
            first_name="Scheduled",
            last_name="Employee",
            position="Team Member",
            branch=self.branch,
            section=self.section,
        )
        outside_employee = Employee.objects.create(
            employee_number="HOURS-3",
            first_name="Outside",
            last_name="Branch",
            position="Team Member",
            branch=self.other_branch,
            section=self.other_section,
        )
        Shift.objects.create(
            employee=employee,
            date=date(2026, 12, 1),
            start_time=time(8),
            end_time=time(16),
            section=self.section,
        )
        Shift.objects.create(
            employee=employee,
            date=date(2026, 12, 2),
            start_time=time(20),
            end_time=time(2),
            section=self.section,
        )
        Shift.objects.create(
            employee=employee,
            date=date(2026, 12, 4),
            start_time=time(8),
            end_time=time(16),
            section=self.other_section,
        )
        Shift.objects.create(
            employee=underworked_employee,
            date=date(2026, 12, 1),
            start_time=time(8),
            end_time=time(16),
            section=self.section,
        )
        Shift.objects.create(
            employee=outside_employee,
            date=date(2026, 12, 1),
            start_time=time(8),
            end_time=time(16),
            section=self.other_section,
        )
        Attendance.objects.create(
            employee=employee,
            date=date(2026, 12, 1),
            clock_in=timezone.make_aware(datetime(2026, 12, 1, 8, 15)),
            clock_out=timezone.make_aware(datetime(2026, 12, 1, 16, 15)),
        )
        Attendance.objects.create(
            employee=employee,
            date=date(2026, 12, 2),
            clock_in=timezone.make_aware(datetime(2026, 12, 2, 20)),
            clock_out=timezone.make_aware(datetime(2026, 12, 3, 3)),
        )
        Attendance.objects.create(
            employee=employee,
            date=date(2026, 12, 3),
            clock_in=timezone.make_aware(datetime(2026, 12, 3, 9)),
        )
        Attendance.objects.create(
            employee=underworked_employee,
            date=date(2026, 12, 1),
            clock_in=timezone.make_aware(datetime(2026, 12, 1, 8)),
        )
        Attendance.objects.create(
            employee=outside_employee,
            date=date(2026, 12, 1),
            clock_in=timezone.make_aware(datetime(2026, 12, 1, 8)),
            clock_out=timezone.make_aware(datetime(2026, 12, 1, 16)),
        )

        user = get_user_model().objects.create_user(
            username="hours-rgm",
            password="test-password",
            role=Role.RGM,
        )
        user.branches.add(self.branch)
        self.client.force_login(user)
        now = timezone.make_aware(datetime(2026, 12, 3, 10))
        with patch("dashboard.views.timezone.localtime", return_value=now):
            response = self.client.get(
                reverse("staff_hours_report"),
                {"month": "2026-12"},
            )

        self.assertEqual(response.status_code, 200)
        rows = {
            row["employee"].pk: row
            for row in response.context["report_rows"]
        }
        self.assertEqual(
            rows[employee.pk]["expected_hours"],
            Decimal("212.57"),
        )
        self.assertEqual(rows[employee.pk]["scheduled_days"], 2)
        self.assertEqual(rows[employee.pk]["worked_hours"], Decimal("16.00"))
        self.assertEqual(rows[employee.pk]["worked_days"], 3)
        self.assertEqual(rows[employee.pk]["variance"], Decimal("-196.57"))
        self.assertEqual(rows[underworked_employee.pk]["worked_days"], 1)
        self.assertEqual(
            rows[underworked_employee.pk]["variance"],
            Decimal("-212.57"),
        )
        self.assertEqual(
            rows[underworked_employee.pk]["incomplete_clock_ins"],
            1,
        )
        self.assertEqual(response.context["incomplete_clock_ins"], 1)
        self.assertNotIn(outside_employee.pk, rows)

        february_response = self.client.get(
            reverse("staff_hours_report"),
            {"month": "2026-02"},
        )
        february_rows = february_response.context["report_rows"]
        self.assertEqual(
            february_rows[0]["expected_hours"],
            Decimal("192.00"),
        )

    def test_audit_and_system_administration_navigation_is_admin_only(self):
        branch_user = get_user_model().objects.create_user(
            username="branch-user",
            password="test-password",
            role=Role.SS,
        )
        self.client.force_login(branch_user)

        response = self.client.get(reverse("dashboard"))

        self.assertNotContains(response, "Audit Log")
        self.assertNotContains(response, "System Administration")
        self.assertEqual(self.client.get(reverse("audit_logs")).status_code, 302)

        admin_user = get_user_model().objects.create_user(
            username="admin-user",
            password="test-password",
            role=Role.ADMIN,
            is_staff=True,
        )
        self.client.force_login(admin_user)

        response = self.client.get(reverse("dashboard"))

        self.assertContains(response, "Audit Log")
        self.assertContains(response, "System Administration")
        self.assertEqual(self.client.get(reverse("audit_logs")).status_code, 200)
