from django.test import TestCase

from branches.models import Branch, Section
from dashboard.forms import (
    EmployeeForm,
    PurchaseRequestForm,
    SaleTransactionForm,
    SalesBudgetForm,
)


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
        self.other_section = Section.objects.create(
            branch=self.other_branch,
            name=Section.Type.PIZZA,
        )
        self.allowed_sections = Section.objects.filter(pk=self.section.pk)
        self.allowed_branches = Branch.objects.filter(pk=self.branch.pk)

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

    def test_branch_sections_remain_scoped(self):
        form = PurchaseRequestForm(sections=self.allowed_sections)

        section_ids = set(form.fields["section"].queryset.values_list("pk", flat=True))

        self.assertEqual(section_ids, {self.section.pk})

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
