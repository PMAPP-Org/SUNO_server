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
    # Reversa destructiva (ADR-0054): borra **todos** los accesos de Inventario, también los
    # concedidos a mano después de migrar; la 0043 no admite la sección al deshacerse.
    # Primero los proyectos de cada acceso: la clave hacia el acceso es PROTECT.
    SectionGrant = apps.get_model("core", "SectionGrant")
    SectionProjectScope = apps.get_model("core", "SectionProjectScope")
    SectionProjectScope.objects.filter(grant__section="INVENTORY").delete()
    SectionGrant.objects.filter(section="INVENTORY").delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0043_inventory"),
    ]

    operations = [
        migrations.RunPython(provision_inventory_access, remove_inventory_access),
    ]
