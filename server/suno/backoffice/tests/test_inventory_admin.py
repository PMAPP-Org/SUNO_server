"""Alta de lugares de inventario por el Admin con personal de la organización (PR #246).

`OrgScopedAdmin` asigna la organización en `save_model`, después de validar. Con un usuario
que no es operador, `InventorySite.clean` comparaba el responsable con una organización
vacía y el alta siempre fallaba.
"""

from __future__ import annotations

import unittest

from django.test import TestCase

from suno.core.models import AuditEvent, InventorySite, Project
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database

from .factories import admin_client, make_tenant

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class InventorySiteAdminTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A inventario")
        self.b = make_tenant("Org B inventario")
        self.project = Project.objects.create(
            org=self.a.org, name="Obra A", created_by=self.a.staff
        )

    def post_site(self, **overrides: str):
        data = {
            "code": "ACO-01",
            "name": "Acopio norte",
            "site_type": "stockpile",
            "project": str(self.project.pk),
            "responsible": str(self.a.agent.pk),
            "holds_stock": "on",
            "active": "on",
        }
        data.update(overrides)
        return admin_client(self.a.staff).post("/admin/core/inventorysite/add/", data)

    def test_staff_creates_a_site_with_a_responsible(self) -> None:
        self.assertFalse(self.a.staff.is_superuser)
        response = self.post_site()
        self.assertEqual(response.status_code, 302, response.content.decode()[:2000])
        site = InventorySite.objects.get(code="ACO-01")
        self.assertEqual(site.org_id, self.a.org.pk)
        self.assertEqual(site.responsible, self.a.agent)
        self.assertTrue(
            AuditEvent.objects.filter(
                action="inventory.catalog_changed", target=f"inventorysite:{site.pk}"
            ).exists()
        )

    def test_responsible_of_another_organization_is_not_offered(self) -> None:
        response = self.post_site(responsible=str(self.b.agent.pk))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(InventorySite.objects.filter(code="ACO-01").exists())
