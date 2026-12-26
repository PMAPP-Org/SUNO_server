"""Web access contract for the inventory workspace."""

from __future__ import annotations

import unittest

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import (
    InventoryCategory,
    InventoryItem,
    InventoryMaterialRequest,
    InventoryMovement,
    InventorySite,
    InventoryUnit,
    Project,
    Role,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class InventoryWebTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Inventario Web")
        self.manager = make_user(self.org, username="inventory-manager", role=Role.ADMIN)
        self.viewer = make_user(self.org, username="inventory-viewer", role=Role.VIEWER)
        self.unit = InventoryUnit.objects.create(
            org=self.org,
            code="UND",
            name="Unidad",
            symbol="und",
            decimal_places=0,
        )
        self.category = InventoryCategory.objects.create(
            org=self.org,
            name="Herramientas",
            code_prefix="HER",
        )
        InventoryItem.objects.create(
            org=self.org,
            sku="HER-0001",
            name="Taladro percutor",
            category=self.category,
            base_unit=self.unit,
            tracking_mode="serial",
            is_returnable=True,
        )
        self.project = Project.objects.create(
            org=self.org,
            name="Corredor vial piloto",
            created_by=self.manager,
        )
        self.source = InventorySite.objects.create(
            org=self.org,
            code="BOD-01",
            name="Bodega principal",
            site_type="warehouse",
            project=self.project,
        )
        self.destination = InventorySite.objects.create(
            org=self.org,
            code="FRE-01",
            name="Frente norte",
            site_type="work_front",
            project=self.project,
        )

    def test_manager_sees_navigation_and_inventory_dashboard(self) -> None:
        self.client.force_login(self.manager)

        home = self.client.get("/plataforma/")
        dashboard = self.client.get("/plataforma/inventario/")

        self.assertContains(home, 'href="/plataforma/inventario/"')
        self.assertEqual(dashboard.status_code, 200)
        self.assertContains(dashboard, "Inventario de obra")
        self.assertContains(dashboard, "HER-0001")
        self.assertContains(dashboard, "Taladro percutor")

    def test_manager_registers_item_from_platform_form(self) -> None:
        self.client.force_login(self.manager)

        form_page = self.client.get("/plataforma/inventario/articulos/nuevo/")
        response = self.client.post(
            "/plataforma/inventario/articulos/nuevo/",
            {
                "category": str(self.category.pk),
                "sku": "SIG-0002",
                "name": "Delineador tubular",
                "base_unit": str(self.unit.pk),
                "tracking_mode": "quantity",
                "is_returnable": "on",
                "description": "Señalización temporal de obra.",
            },
        )

        self.assertEqual(form_page.status_code, 200)
        self.assertContains(form_page, 'class="eq-form inv-item-form"')
        self.assertRedirects(response, "/plataforma/inventario/articulos/nuevo/")
        self.assertTrue(
            InventoryItem.objects.filter(org=self.org, sku="SIG-0002").exists()
        )

    def test_user_without_inventory_grant_cannot_open_module(self) -> None:
        self.client.force_login(self.viewer)

        home = self.client.get("/plataforma/")
        dashboard = self.client.get("/plataforma/inventario/")

        self.assertNotContains(home, 'href="/plataforma/inventario/"')
        self.assertEqual(dashboard.status_code, 403)
        self.assertEqual(
            self.client.get("/plataforma/inventario/articulos/nuevo/").status_code,
            403,
        )

    def test_manager_completes_request_approval_dispatch_and_receipt(self) -> None:
        self.client.force_login(self.manager)
        item = InventoryItem.objects.get(org=self.org, sku="HER-0001")

        create_response = self.client.post(
            "/plataforma/inventario/solicitudes/nueva/",
            {
                "project": str(self.project.pk),
                "task": "",
                "source_site": str(self.source.pk),
                "destination_site": str(self.destination.pk),
                "item": str(item.pk),
                "quantity": "3",
                "needed_by": "2026-11-14",
                "purpose": "Perforación para instalación de defensas",
                "notes": "Entregar antes de iniciar el turno.",
            },
        )

        material_request = InventoryMaterialRequest.objects.get(org=self.org)
        detail_url = f"/plataforma/inventario/solicitudes/{material_request.pk}/"
        self.assertRedirects(create_response, detail_url)
        self.assertContains(self.client.get(detail_url), material_request.reference)

        for action in ("aprobar", "despachar", "recibir"):
            response = self.client.post(f"{detail_url}{action}/")
            self.assertRedirects(response, detail_url)

        material_request.refresh_from_db()
        self.assertEqual(material_request.status, "received")
        self.assertEqual(InventoryMovement.objects.filter(org=self.org).count(), 1)
        dashboard = self.client.get("/plataforma/inventario/")
        self.assertContains(dashboard, material_request.reference)
        self.assertContains(dashboard, "Recibida en frente")
