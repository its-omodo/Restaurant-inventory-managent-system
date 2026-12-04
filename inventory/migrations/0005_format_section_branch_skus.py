import re

from django.db import migrations


SECTION_BRANCH = re.compile(r"^section\s*(\d+)\b", re.IGNORECASE)
PRODUCT_NAMES = ("COB", "Strips", "Fillets", "Wings")


def format_section_branch_skus(apps, schema_editor):
    database = schema_editor.connection.alias
    Branch = apps.get_model("branches", "Branch")
    Product = apps.get_model("inventory", "Product")

    for branch in Branch.objects.using(database).all():
        match = SECTION_BRANCH.match(branch.name)
        if match is None:
            continue

        number = match.group(1)
        products = Product.objects.using(database).filter(
            section__branch_id=branch.pk,
            category__name__iexact="Chicken Products",
            name__in=PRODUCT_NAMES,
        )
        for product in products:
            sku = f"Sec{number}{product.name}"
            conflict = Product.objects.using(database).filter(sku=sku).exclude(
                pk=product.pk
            )
            if conflict.exists():
                raise RuntimeError(
                    f"Cannot rename {product.sku!r} to {sku!r}; "
                    "that SKU is already in use."
                )
            if product.sku != sku:
                Product.objects.using(database).filter(pk=product.pk).update(sku=sku)


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0004_seed_chicken_products"),
    ]

    operations = [
        migrations.RunPython(
            format_section_branch_skus,
            migrations.RunPython.noop,
        ),
    ]
