from django.db import models
from django.core.exceptions import ValidationError

class Employee(models.Model):
    POSITION_CHOICES = (
        ("Team Member", "Team Member"),
        ("Shift Supervisor", "Shift Supervisor"),
        ("Restaurant General Manager", "Restaurant General Manager"),
        ("Marketing", "Marketing"),
    )
    BOTH_SECTION_POSITIONS = {
        "shift supervisor",
        "restaurant general manager",
    }

    employee_number = models.CharField(max_length=30, unique=True)
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    id_number = models.CharField(
        max_length=30,
        blank=True,
        verbose_name="National ID Number",
    )
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    position = models.CharField(max_length=100, choices=POSITION_CHOICES)
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT, related_name="employees")
    section = models.ForeignKey("branches.Section", on_delete=models.PROTECT, related_name="employees")
    additional_section = models.ForeignKey(
        "branches.Section",
        on_delete=models.PROTECT,
        related_name="additional_employees",
        null=True,
        blank=True,
    )
    active = models.BooleanField(default=True)

    @classmethod
    def allows_both_sections(cls, position):
        return (position or "").strip().casefold() in cls.BOTH_SECTION_POSITIONS

    def clean(self):
        super().clean()
        errors = {}
        if self.branch_id and self.section_id and self.section.branch_id != self.branch_id:
            errors["section"] = "Section must belong to the selected branch."

        if self.additional_section_id:
            if not self.allows_both_sections(self.position):
                errors["additional_section"] = (
                    "Only a Shift Supervisor or Restaurant General Manager can be "
                    "assigned to both sections."
                )
            if not self.section_id:
                errors["additional_section"] = "A primary section is required."
            elif self.additional_section_id == self.section_id:
                errors["additional_section"] = "The two sections must be different."
            elif (
                self.additional_section.branch_id != self.branch_id
                or {self.section.name, self.additional_section.name}
                != {"CHICKEN", "PIZZA"}
            ):
                errors["additional_section"] = (
                    "Both sections must be Chicken and Pizza in the selected branch."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.employee_number} - {self.first_name} {self.last_name}"

class Attendance(models.Model):
    class ShiftType(models.TextChoices):
        AM = "AM", "AM"
        SWING = "SWING", "Swing"
        PM = "PM", "PM"

    class WorkSection(models.TextChoices):
        PIZZA = "PIZZA", "Pizza"
        MARKETING = "MARKETING", "Marketing"
        CHICKEN = "CHICKEN", "Chicken"
        MANAGEMENT = "MANAGEMENT", "Management"

    class Station(models.TextChoices):
        CASHIER = "Cashier", "Cashier"
        DIGITAL_CASHIER = "Digital Cashier", "Digital Cashier"
        BARISTA = "barista", "barista"
        SHAWARMA = "Shawarma", "Shawarma"
        ROUNDER = "Rounder", "Rounder"
        COOKING = "Cooking", "Cooking"
        SHIFT_SUPERVISION = "Shift supervision", "Shift supervision"
        RGM = "RGM", "RGM"
        ABOVE_STORE_OPERATIONS = "Above Store operations", "Above Store operations"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="attendance")
    date = models.DateField()
    clock_in = models.DateTimeField(null=True, blank=True)
    clock_out = models.DateTimeField(null=True, blank=True)
    branch = models.ForeignKey(
        "branches.Branch",
        on_delete=models.PROTECT,
        related_name="attendance_records",
        null=True,
        blank=True,
    )
    shift_type = models.CharField(max_length=10, choices=ShiftType.choices, blank=True)
    operational_section = models.CharField(
        max_length=20,
        choices=WorkSection.choices,
        blank=True,
    )
    station = models.CharField(max_length=40, choices=Station.choices, blank=True)

class Shift(models.Model):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="shifts")
    date = models.DateField()
    start_time = models.TimeField()
    end_time = models.TimeField()
    section = models.ForeignKey("branches.Section", on_delete=models.PROTECT)
    station = models.CharField(max_length=100, blank=True)
