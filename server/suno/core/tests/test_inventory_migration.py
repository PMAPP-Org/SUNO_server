"""Las migraciones 0043 (tablas de inventario) y 0044 (accesos de Inventario) se aplican, se
deshacen y se vuelven a aplicar con datos, y la versión anterior sigue escribiendo con ellas
aplicadas (ADR-0025, ADR-0054)."""

from __future__ import annotations

import unittest
from datetime import date

from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0042_correspondence_deliverables")]
AFTER = [("core", "0044_provision_inventory_access")]
NEW_TABLES = {
    "inventory_asset",
    "inventory_category",
    "inventory_item",
    "inventory_item_alias",
    "inventory_item_unit",
    "inventory_material_request",
    "inventory_movement",
    "inventory_request_line",
    "inventory_site",
    "inventory_supplier",
    "inventory_supplier_item",
    "inventory_unit",
}


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class InventoryMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0044"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_up_down_and_up_again(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        owner = old.get_model("core", "AppUser").objects.create(
            username="duena", password="x", org=org
        )
        agent = old.get_model("core", "AppUser").objects.create(
            username="residente", password="x", org=org
        )
        old.get_model("core", "Membership").objects.create(org=org, user=owner, role="OWNER")
        old.get_model("core", "Membership").objects.create(org=org, user=agent, role="FIELD_AGENT")
        project = old.get_model("core", "Project").objects.create(
            org=org, name="Obra", created_by=owner
        )

        new = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        grants = new.get_model("core", "SectionGrant").objects.filter(section="INVENTORY")
        # 0044: el dueño recibe la gestión de Inventario; el agente de campo, nada.
        self.assertEqual(
            list(grants.values_list("user_id", "role", "scope")),
            [(owner.pk, "INVENTORY_MANAGER", "organization")],
        )
        # Un acceso por proyecto concedido después, con su rol en el proyecto (ADR-0047):
        # su fila de alcance tiene una clave PROTECT hacia el acceso.
        manual = new.get_model("core", "SectionGrant").objects.create(
            org_id=org.pk, user_id=agent.pk, section="INVENTORY", role="INVENTORY_REQUESTER",
            scope="projects",
        )  # fmt: skip
        new.get_model("core", "SectionProjectScope").objects.create(
            org_id=org.pk, grant_id=manual.pk, project_id=project.pk, role="STOCK_KEEPER"
        )
        unit = new.get_model("core", "InventoryUnit").objects.create(
            org_id=org.pk, code="UND", name="Unidad", symbol="und"
        )
        category = new.get_model("core", "InventoryCategory").objects.create(
            org_id=org.pk, name="Señalización", code_prefix="SIG"
        )
        item = new.get_model("core", "InventoryItem").objects.create(
            org_id=org.pk, sku="SIG-0001", name="Cono", category_id=category.pk,
            base_unit_id=unit.pk,
        )  # fmt: skip
        site = new.get_model("core", "InventorySite")
        source = site.objects.create(
            org_id=org.pk, code="BOD", name="Bodega", site_type="warehouse"
        )
        front = site.objects.create(
            org_id=org.pk, code="FRE", name="Frente", site_type="work_front", holds_stock=False
        )
        request = new.get_model("core", "InventoryMaterialRequest").objects.create(
            org_id=org.pk, reference="SOL-1", project_id=project.pk, source_site_id=source.pk,
            destination_site_id=front.pk, requester_id=agent.pk, purpose="Cierre",
            needed_by=date(2026, 12, 30),
        )  # fmt: skip
        line = new.get_model("core", "InventoryRequestLine").objects.create(
            org_id=org.pk, material_request_id=request.pk, item_id=item.pk, requested_quantity=2
        )
        new.get_model("core", "InventoryMovement").objects.create(
            org_id=org.pk, movement_type="issue", item_id=item.pk, quantity=2,
            from_site_id=source.pk, to_site_id=front.pk, request_line_id=line.pk,
            recorded_by_id=owner.pk,
        )  # fmt: skip
        # La versión anterior, con 0043/0044 aplicadas (despliegue): sigue dando accesos.
        previous = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        previous.get_model("core", "SectionGrant").objects.create(
            org_id=org.pk, user_id=agent.pk, section="PROJECTS", role="CONTRIBUTOR",
            scope="organization",
        )  # fmt: skip

        back = migrate_to(BEFORE)
        self.assertFalse(NEW_TABLES & tables())
        remaining = back.get_model("core", "SectionGrant").objects
        self.assertFalse(remaining.filter(section="INVENTORY").exists())
        self.assertTrue(remaining.filter(section="PROJECTS", user_id=agent.pk).exists())
        self.assertFalse(
            back.get_model("core", "SectionProjectScope")
            .objects.filter(grant__section="INVENTORY")
            .exists()
        )

        again = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        self.assertEqual(again.get_model("core", "InventoryItem").objects.count(), 0)
        self.assertEqual(
            again.get_model("core", "SectionGrant").objects.filter(section="INVENTORY").count(),
            1,
        )
