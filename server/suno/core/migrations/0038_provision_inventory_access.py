from django.db import migrations


def provision_inventory_access(apps, schema_editor):
    Membership = apps.get_model("core", "Membership")
    SectionGrant = apps.get_model("core", "SectionGrant")
    for membership in Membership.objects.filter(role__in=("OWNER", "ADMIN")).iterator():
        SectionGrant.objects.get_or_create(
            org_id=membership.org_id,
            user_id=membership.user_id,
            section="INVENTORY",
            defaults={
                "role": "INVENTORY_MANAGER",
                "scope": "organization",
            },
        )


def remove_inventory_access(apps, schema_editor):
    SectionGrant = apps.get_model("core", "SectionGrant")
    SectionGrant.objects.filter(section="INVENTORY").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0037_inventoryasset_inventorycategory_inventoryitem_and_more"),
    ]

    operations = [
        migrations.RunPython(provision_inventory_access, remove_inventory_access),
    ]
