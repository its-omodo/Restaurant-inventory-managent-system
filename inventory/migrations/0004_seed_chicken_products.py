from decimal import Decimal

from django.db import migrations


PRODUCTS = (
    ("COB", 135, 300, 200),
    ("Strips", 120, 300, 50),
    ("Fillets", 100, 200, 120),
    ("Wings", 100, 300, 30),
)


def add_chicken_products(apps, schema_editor):
    database = schema_editor.connection.alias
    Branch = apps.get_model("branches", "Branch")
    Section = apps.get_model("branches", "Section")
    Category = apps.get_model("inventory", "Category")
    Product = apps.get_model("inventory", "Product")

    branches = list(Branch.objects.using(database).all())
    if not branches:
        return

    prefixes = {}
    for branch in branches:
        prefix = branch.name[:3]
        if prefix in prefixes:
            raise RuntimeError(
                f"Branch names {prefixes[prefix]!r} and {branch.name!r} "
                f"produce the same product SKU prefix {prefix!r}."
            )
        prefixes[prefix] = branch.name

    category = Category.objects.using(database).filter(
        name__iexact="Chicken Products"
    ).first()
    if category is None:
        category = Category.objects.using(database).create(name="Chicken Products")

    for branch in branches:
        section, _ = Section.objects.using(database).get_or_create(
            branch_id=branch.pk,
            name="CHICKEN",
        )
        sku_prefix = branch.name[:3]

        for name, minimum, maximum, cost in PRODUCTS:
            sku = f"{sku_prefix}{name}"
            Product.objects.using(database).get_or_create(
                sku=sku,
                defaults={
                    "name": name,
                    "category_id": category.pk,
                    "section_id": section.pk,
                    "unit": "PCS",
                    "minimum_stock": Decimal(minimum),
                    "maximum_stock": Decimal(maximum),
                    "cost_price": Decimal(cost),
                },
            )


class Migration(migrations.Migration):

    dependencies = [
        ("branches", "0002_alter_section_name"),
        ("inventory", "0003_openingstockcountline_superseded_and_more"),
    ]

    operations = [
        migrations.RunPython(
            add_chicken_products,
            migrations.RunPython.noop,
        ),
    ]
