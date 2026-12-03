from django.conf import settings
from django.db import models
from django.core.exceptions import ValidationError
from django.utils import timezone

class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    def __str__(self): return self.name

class Product(models.Model):
    class Unit(models.TextChoices):
        KG = "KG", "Kilogram"
        LITRE = "L", "Litre"
        PIECE = "PCS", "Piece"
        BOX = "BOX", "Box"
        PACK = "PACK", "Pack"

    name = models.CharField(max_length=150)
    sku = models.CharField(max_length=50, unique=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    section = models.ForeignKey("branches.Section", on_delete=models.PROTECT, related_name="products")
    unit = models.CharField(max_length=10, choices=Unit.choices)
    minimum_stock = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    maximum_stock = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    cost_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    active = models.BooleanField(default=True)

    def __str__(self): return f"{self.sku} - {self.name}"

class StockTransaction(models.Model):
    class Type(models.TextChoices):
        IN = "IN", "Stock In"
        OUT = "OUT", "Stock Out"
        ADJUSTMENT = "ADJUSTMENT", "Adjustment"
        WASTE = "WASTE", "Waste"
        TRANSFER = "TRANSFER", "Transfer"

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="transactions")
    branch = models.ForeignKey("branches.Branch", on_delete=models.PROTECT)
    section = models.ForeignKey("branches.Section", on_delete=models.PROTECT)
    transaction_type = models.CharField(max_length=20, choices=Type.choices)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField(blank=True)
    effective_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    opening_stock_line = models.ForeignKey(
        "OpeningStockCountLine",
        on_delete=models.SET_NULL,
        related_name="stock_transactions",
        null=True,
        blank=True,
    )

    def clean(self):
        if (
            self.section_id
            and self.branch_id
            and self.section.branch_id != self.branch_id
        ):
            raise ValidationError("Section must belong to the selected branch.")
        if (
            self.product_id
            and self.section_id
            and self.product.section_id != self.section_id
        ):
            raise ValidationError("Product must belong to the selected section.")
        if (
            self.quantity is not None
            and self.transaction_type != self.Type.ADJUSTMENT
            and self.quantity <= 0
        ):
            raise ValidationError("Quantity must be greater than zero.")
        if self.quantity == 0 and self.transaction_type == self.Type.ADJUSTMENT:
            raise ValidationError("Adjustment cannot be zero.")


class OpeningStockCount(models.Model):
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="opening_stock_counts",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    effective_at = models.DateTimeField()

    class Meta:
        ordering = ["-submitted_at"]

    def __str__(self):
        return f"Opening stock submitted {self.submitted_at:%Y-%m-%d %H:%M}"


class OpeningStockCountLine(models.Model):
    opening_stock_count = models.ForeignKey(
        OpeningStockCount,
        on_delete=models.CASCADE,
        related_name="lines",
    )
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="opening_stock_counts")
    expected_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    actual_quantity = models.DecimalField(max_digits=12, decimal_places=2)
    variance = models.DecimalField(max_digits=12, decimal_places=2)
    superseded = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["opening_stock_count", "product"],
                name="unique_product_per_opening_stock_count",
            )
        ]

    def __str__(self):
        return f"{self.product} opening count: {self.actual_quantity}"
