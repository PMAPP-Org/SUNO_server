"""Inventario con el selector global de proyecto (ADR-0056)."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    InventoryCategory,
    InventoryItem,
    InventorySite,
    InventoryUnit,
    Project,
    Role,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.core.tests.project_selector_support import SelectorContract, make_narrow_user
from suno.inventory.services import submit_material_request

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class InventorySelectorTests(SelectorContract, TestCase):
    url = "/plataforma/inventario/"

    def setUp(self) -> None:
        org = make_org("Inventario selector")
        self.user = make_user(org, username="inv-selector", role=Role.ADMIN)
        ctx = resolve_request_context(Principal(user_id=self.user.pk, org_id=org.pk))
        unit = InventoryUnit.objects.create(
            org=org, code="UND", name="Unidad", symbol="und", decimal_places=0
        )
        category = InventoryCategory.objects.create(org=org, name="Señales", code_prefix="SEN")
        item = InventoryItem.objects.create(
            org=org, sku="SEN-0001", name="Cono reflectivo", category=category, base_unit=unit
        )
        self.alpha, self.beta = (
            Project.objects.create(org=org, name=name, created_by=self.user)
            for name in ("Obra Alfa", "Obra Beta")
        )
        other = make_org("Inventario ajeno")
        self.foreign = Project.objects.create(
            org=other,
            name="Obra Foránea",
            created_by=make_user(other, username="inv-ajeno", role=Role.ADMIN),
        )
        InventorySite.objects.create(
            org=org, code="GEN", name="Bodega Generalísima", site_type="warehouse",
            lat=4.6, lon=-74.1,
        )  # fmt: skip
        marks: dict[str, tuple[str, ...]] = {}
        for project, code, name in (
            (self.alpha, "ALF", "Acopio Alfazeta"),
            (self.beta, "BET", "Acopio Betaomega"),
        ):
            site = InventorySite.objects.create(
                org=org, code=code, name=name, site_type="warehouse", project=project,
                lat=4.7, lon=-74.0,
            )  # fmt: skip
            front = InventorySite.objects.create(
                org=org, code=f"{code}-F", name=f"Frente {code}", site_type="work_front",
                project=project,
            )  # fmt: skip
            material_request = submit_material_request(
                ctx,
                project_id=project.pk,
                source_site_id=site.pk,
                destination_site_id=front.pk,
                item_id=item.pk,
                quantity=Decimal("2"),
                needed_by=date(2026, 12, 30),
                purpose="Señalizar",
            )
            marks[code] = (name, material_request.reference)
        self.alpha_marks = marks["ALF"]
        self.beta_marks = marks["BET"]
        # Bodega sin proyecto, catálogo y proveedores: de la organización, siempre.
        self.org_marks = ("Bodega Generalísima", "SEN-0001")
        self.narrow_user = make_narrow_user(
            self.user, self.alpha, self.beta,
            module={"INVENTORY": "INVENTORY_REQUESTER"}, other={"CORRESPONDENCE": "VIEWER"},
        )  # fmt: skip

    def test_metrics_follow_the_project(self) -> None:
        everything = self.page()
        chosen = self.page(proyecto=str(self.alpha.pk))
        self.assertEqual(everything.context["site_count"], 5)
        self.assertEqual(chosen.context["site_count"], 3)
        self.assertEqual(sum(everything.context["request_counts"].values()), 2)
        self.assertEqual(sum(chosen.context["request_counts"].values()), 1)
        titles = {point["title"] for point in chosen.context["map_points"]}
        self.assertEqual(titles, {"Bodega Generalísima", "Acopio Alfazeta"})

    def test_request_form_proposes_the_chosen_project(self) -> None:
        self.page(proyecto=str(self.beta.pk))
        form = self.client.get("/plataforma/inventario/solicitudes/nueva/").context["form"]
        self.assertEqual(form.initial["project"], self.beta.pk)
