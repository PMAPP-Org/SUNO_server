"""Web access contract for the inventory workspace."""

from __future__ import annotations

import unittest
import uuid
from datetime import date
from decimal import Decimal
from unittest import mock

from django.db import IntegrityError
from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    InventoryCategory,
    InventoryItem,
    InventoryMaterialRequest,
    InventoryMovement,
    InventoryRequestStatus,
    InventorySite,
    InventoryUnit,
    Project,
    Role,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.inventory.services import submit_material_request

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def ctx_of(user):
    return resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))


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

    def test_dashboard_map_uses_the_gis_map(self) -> None:
        """#257: el mapa de acopios usa el marcado que lee `web.js` y carga `gis-map.js`."""
        self.source.lat = 4.6097
        self.source.lon = -74.0817
        self.source.save()
        self.client.force_login(self.manager)

        dashboard = self.client.get("/plataforma/inventario/")

        self.assertContains(dashboard, "data-platform-map")
        self.assertContains(dashboard, "suno/js/gis-map.js")
        self.assertContains(dashboard, "suno/css/maps.css")
        self.assertNotContains(dashboard, "data-map-markers")
        self.assertContains(dashboard, 'id="platform-map-data"')
        self.assertContains(dashboard, "Bodega principal")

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
        self.assertTrue(InventoryItem.objects.filter(org=self.org, sku="SIG-0002").exists())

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


@skip_without_db
class InventoryWebErrorTests(TestCase):
    """Lo que la revisión del PR #246 encontró como 500: ahora 404, 403 o un mensaje."""

    def setUp(self) -> None:
        self.org = make_org("Inventario errores")
        self.manager = make_user(self.org, username="gestor-errores", role=Role.ADMIN)
        unit = InventoryUnit.objects.create(
            org=self.org, code="UND", name="Unidad", symbol="und", decimal_places=0
        )
        category = InventoryCategory.objects.create(
            org=self.org, name="Señalización", code_prefix="SIG"
        )
        self.item = InventoryItem.objects.create(
            org=self.org, sku="SIG-0001", name="Cono", category=category, base_unit=unit
        )
        self.project = Project.objects.create(org=self.org, name="Obra", created_by=self.manager)
        self.source = InventorySite.objects.create(
            org=self.org, code="BOD", name="Bodega", site_type="warehouse", project=self.project
        )
        self.destination = InventorySite.objects.create(
            org=self.org, code="FRE", name="Frente", site_type="work_front", project=self.project
        )
        self.material_request = submit_material_request(
            ctx_of(self.manager),
            project_id=self.project.pk,
            source_site_id=self.source.pk,
            destination_site_id=self.destination.pk,
            item_id=self.item.pk,
            quantity=Decimal("4"),
            needed_by=date(2026, 12, 30),
            purpose="Cierre de carril",
        )
        self.detail_url = f"/plataforma/inventario/solicitudes/{self.material_request.pk}/"

    def post_request(self, **overrides: str):
        data = {
            "project": str(self.project.pk),
            "task": "",
            "source_site": str(self.source.pk),
            "destination_site": str(self.destination.pk),
            "item": str(self.item.pk),
            "quantity": "2",
            "needed_by": "2026-12-30",
            "purpose": "Cierre de carril",
            "notes": "",
        }
        data.update(overrides)
        return self.client.post("/plataforma/inventario/solicitudes/nueva/", data)

    def test_missing_request_is_404_on_detail_and_actions(self) -> None:
        self.client.force_login(self.manager)
        missing = f"/plataforma/inventario/solicitudes/{uuid.uuid4()}/"
        self.assertEqual(self.client.get(missing).status_code, 404)
        for action in ("aprobar", "rechazar", "despachar", "recibir"):
            with self.subTest(action=action):
                response = self.client.post(f"{missing}{action}/", {"reason": "No"})
                self.assertEqual(response.status_code, 404, "sin redirigir a un detalle roto")

    def test_request_of_another_organization_is_404(self) -> None:
        other_org = make_org("Otra constructora web")
        outsider = make_user(other_org, username="gestor-ajeno", role=Role.ADMIN)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(self.detail_url).status_code, 404)
        for action in ("aprobar", "rechazar", "despachar"):
            with self.subTest(action=action):
                response = self.client.post(f"{self.detail_url}{action}/", {"reason": "No"})
                self.assertEqual(response.status_code, 404)
        self.material_request.refresh_from_db()
        self.assertEqual(self.material_request.status, InventoryRequestStatus.SUBMITTED)

    def test_request_of_a_foreign_project_is_403(self) -> None:
        elsewhere = Project.objects.create(org=self.org, name="Otra", created_by=self.manager)
        agent = make_user(self.org, username="residente-ajeno", role=Role.FIELD_AGENT)
        set_section_grant(
            ctx_of(self.manager),
            user_id=agent.pk,
            section=Section.INVENTORY,
            role=SectionRole.INVENTORY_MANAGER,
            scope=AccessScope.PROJECTS,
            project_ids=[elsewhere.pk],
        )
        self.client.force_login(agent)
        self.assertEqual(self.client.get(self.detail_url).status_code, 403)
        for action in ("aprobar", "rechazar", "despachar"):
            with self.subTest(action=action):
                response = self.client.post(f"{self.detail_url}{action}/", {"reason": "No"})
                self.assertEqual(response.status_code, 403)
        self.material_request.refresh_from_db()
        self.assertEqual(self.material_request.status, InventoryRequestStatus.SUBMITTED)

    def test_invalid_category_filter_is_ignored(self) -> None:
        self.client.force_login(self.manager)
        response = self.client.get("/plataforma/inventario/", {"category": "abc"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SIG-0001")

    def test_rejection_from_the_web_with_a_reason(self) -> None:
        self.client.force_login(self.manager)
        response = self.client.post(f"{self.detail_url}rechazar/", {"reason": "Sin cupo"})
        self.assertRedirects(response, self.detail_url)
        self.material_request.refresh_from_db()
        self.assertEqual(self.material_request.status, InventoryRequestStatus.REJECTED)
        self.assertContains(self.client.get(self.detail_url), "Sin cupo")

    def test_too_long_rejection_reason_is_a_message_not_a_500(self) -> None:
        self.client.force_login(self.manager)
        response = self.client.post(
            f"{self.detail_url}rechazar/", {"reason": "x" * 301}, follow=True
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "300")
        self.material_request.refresh_from_db()
        self.assertEqual(self.material_request.status, InventoryRequestStatus.SUBMITTED)
        self.assertEqual(self.material_request.rejection_reason, "")

    def test_quantity_with_too_many_decimals_is_a_form_error(self) -> None:
        self.client.force_login(self.manager)
        response = self.post_request(quantity="1.5")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "no admite decimales")
        self.assertEqual(InventoryMaterialRequest.objects.filter(org=self.org).count(), 1)

    def test_integrity_error_shows_a_generic_message(self) -> None:
        self.client.force_login(self.manager)
        detail = 'duplicate key value violates unique constraint "inventory_secret_uq"'
        with mock.patch(
            "suno.inventory.views.submit_material_request",
            side_effect=IntegrityError(detail),
        ):
            response = self.post_request()
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No fue posible registrar la solicitud")
        self.assertNotContains(response, "inventory_secret_uq")
