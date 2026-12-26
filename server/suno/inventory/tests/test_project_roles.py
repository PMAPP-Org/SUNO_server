"""Inventario con un rol propio en cada proyecto (ADR-0047)."""

from __future__ import annotations

import unittest

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import Capability, Section
from suno.core.access_services import set_project_roles
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser, InventorySite, Project, Role
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.inventory.forms import InventoryMaterialRequestForm

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

DASHBOARD = "/plataforma/inventario/"


@skip_without_db
class InventoryProjectRoleTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Inventario por proyecto")
        self.admin = make_user(self.org, username="admin-inv", role=Role.ADMIN)
        self.agent = make_user(self.org, username="residente", role=Role.FIELD_AGENT)
        self.north, self.south, self.other = (
            Project.objects.create(org=self.org, name=name, created_by=self.admin)
            for name in ("Norte", "Sur", "Ajeno")
        )
        for code, name, project in (
            ("GEN", "Bodega central", None),
            ("NOR", "Bodega norte", self.north),
            ("SUR", "Bodega sur", self.south),
            ("AJE", "Bodega ajena", self.other),
        ):
            InventorySite.objects.create(
                org=self.org, code=code, name=name, site_type="warehouse", project=project
            )
        self.assign(self.north, "INVENTORY_REQUESTER")
        self.assign(self.south, "STOCK_KEEPER")

    def ctx(self, user: AppUser) -> RequestContext:
        return resolve_request_context(Principal(user_id=user.pk, org_id=self.org.pk))

    def assign(self, project: Project, role: str) -> None:
        set_project_roles(
            self.ctx(self.admin),
            user_id=self.agent.pk,
            project_id=project.pk,
            roles={"INVENTORY": role},
        )

    def test_each_project_keeps_its_own_role(self) -> None:
        ctx = self.ctx(self.agent)
        for capability, project, expected in (
            (Capability.REQUEST, self.north, True),
            (Capability.REQUEST, self.south, False),
            (Capability.DISPATCH, self.north, False),
            (Capability.DISPATCH, self.south, True),
            (Capability.READ, self.other, False),
        ):
            with self.subTest(capability=capability, project=project.name):
                self.assertEqual(
                    ctx.has_capability(Section.INVENTORY, capability, project.pk), expected
                )

    def test_request_form_offers_only_projects_where_it_can_request(self) -> None:
        form = InventoryMaterialRequestForm(self.ctx(self.agent))
        self.assertEqual(list(form.fields["project"].queryset), [self.north])
        sites = set(form.fields["source_site"].queryset.values_list("code", flat=True))
        self.assertEqual(sites, {"GEN", "NOR", "SUR"})

    def test_dashboard_hides_sites_of_other_projects(self) -> None:
        self.client.force_login(self.agent)
        response = self.client.get(DASHBOARD)
        self.assertContains(response, "Bodega central")
        self.assertContains(response, "Bodega norte")
        self.assertNotContains(response, "Bodega ajena")
        self.assertEqual(response.context["site_count"], 3)

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(DASHBOARD), "Bodega ajena")

    def test_access_page_offers_inventory_roles_with_their_permissions(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.get(f"/plataforma/accesos/?proyecto={self.south.pk}")
        self.assertContains(
            response, '<option value="STOCK_KEEPER" selected>Almacenista</option>', html=True
        )
        self.assertContains(response, "recibir, despachar, contar existencias")
