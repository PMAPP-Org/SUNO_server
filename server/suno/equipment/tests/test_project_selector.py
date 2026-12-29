"""Equipos con el selector global de proyecto (ADR-0056): lista, usos, preoperacionales,
tanqueos y viajes del proyecto elegido."""

from __future__ import annotations

import unittest
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    EquipmentInspection,
    EquipmentUsage,
    FuelFill,
    FuelStore,
    Project,
    Role,
    TransportMaterial,
    TransportRoute,
    Trip,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.core.tests.project_selector_support import SelectorContract
from suno.equipment.services import create_equipment, create_equipment_type, link_project

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

NOW = datetime.now(UTC) - timedelta(hours=2)


class EquipmentWorld:
    """Un equipo en cada proyecto, con un uso, un preoperacional, un tanqueo y un viaje."""

    def setUp(self) -> None:
        org = make_org("Equipos selector")
        self.user = make_user(org, username="eq-selector", role=Role.ADMIN)
        receiver = make_user(org, username="eq-recibe", role=Role.ADMIN)
        ctx = resolve_request_context(Principal(user_id=self.user.pk, org_id=org.pk))
        self.alpha, self.beta = (
            Project.objects.create(org=org, name=name, created_by=self.user)
            for name in ("Obra Alfa", "Obra Beta")
        )
        other = make_org("Equipos ajena")
        self.foreign = Project.objects.create(
            org=other,
            name="Obra Foránea",
            created_by=make_user(other, username="eq-ajeno", role=Role.ADMIN),
        )
        etype = create_equipment_type(ctx, code="VOL", name="Volqueta")
        material = TransportMaterial.objects.create(org=org, name="Recebo")
        route = TransportRoute.objects.create(
            org=org, origin="Cantera", destination="Frente", distance_km=Decimal("4")
        )
        FuelStore.objects.create(org=org, name="Tanque Generalísimo")
        # Un equipo que estuvo en A y hoy está en B: su vínculo con A ya terminó.
        moved = create_equipment(
            ctx, equipment_type_id=etype.pk, code="EQ-MUD", name="Volqueta Trashumante",
            primary_meter_unit="hours",
        )  # fmt: skip
        link_project(
            ctx, equipment_id=moved.pk, project_id=self.alpha.pk,
            started_on=date.today() - timedelta(days=60),
            ended_on=date.today() - timedelta(days=10),
        )  # fmt: skip
        link_project(
            ctx, equipment_id=moved.pk, project_id=self.beta.pk,
            started_on=date.today() - timedelta(days=9),
        )  # fmt: skip
        self.marks: dict[str, dict[str, str]] = {}
        for number, (project, tag) in enumerate(
            ((self.alpha, "Alfazeta"), (self.beta, "Betaomega")), start=1
        ):
            equipment = create_equipment(
                ctx, equipment_type_id=etype.pk, code=f"EQ-{tag[:3].upper()}",
                name=f"Volqueta {tag}", primary_meter_unit="hours",
            )  # fmt: skip
            link_project(
                ctx, equipment_id=equipment.pk, project_id=project.pk,
                started_on=date.today() - timedelta(days=30),
            )  # fmt: skip
            EquipmentUsage.objects.create(
                org=org, equipment=equipment, project=project, operator=self.user,
                usage_date=date.today(), start_time=time(7), end_time=time(9),
                activity=f"Excavación {tag}", created_by=self.user, updated_by=self.user,
            )  # fmt: skip
            EquipmentInspection.objects.create(
                id=uuid.uuid4(), org=org, equipment=equipment, operator=self.user,
                project=project, captured_at=NOW,
            )  # fmt: skip
            store = FuelStore.objects.create(org=org, name=f"Tanque {tag}", project=project)
            FuelFill.objects.create(
                id=uuid.uuid4(), org=org, equipment=equipment, project=project, source="store",
                store=store, voucher_number=f"VALE-{tag}", filled_at=NOW,
                gallons=Decimal("10"), created_by=self.user,
            )  # fmt: skip
            Trip.objects.create(
                id=uuid.uuid4(), org=org, number=number, recorded_at=NOW, equipment=equipment,
                project=project, driver_name=f"Conductor {tag}", route=route,
                distance_km=Decimal("4"), material=material, volume_m3=Decimal("6"),
                requested_by=self.user, dispatched_by=self.user, received_by=receiver,
                created_by=self.user,
            )  # fmt: skip
            self.marks[tag] = {
                "equipment": f"Volqueta {tag}",
                "usage": f"Excavación {tag}",
                "fill": f"VALE-{tag}",
                "store": f"Tanque {tag}",
                "trip": f"Conductor {tag}",
            }


@skip_without_db
class EquipmentListSelectorTests(EquipmentWorld, SelectorContract, TestCase):
    url = "/plataforma/equipos/"

    def setUp(self) -> None:
        super().setUp()
        self.alpha_marks = (self.marks["Alfazeta"]["equipment"],)
        self.beta_marks = (self.marks["Betaomega"]["equipment"],)

    def test_an_explicit_project_filter_wins(self) -> None:
        response = self.page(proyecto=str(self.alpha.pk))
        self.assertEqual(response.context["selected_project"], str(self.alpha.pk))
        response = self.page(project=str(self.beta.pk))
        self.assert_marks(response, self.beta_marks, self.alpha_marks)
        response = self.page(project="")
        self.assert_marks(response, self.alpha_marks + self.beta_marks, ())
        # Un valor que no es UUID se ignora (antes era un 500).
        self.assert_marks(self.page(project="basura"), self.alpha_marks + self.beta_marks, ())

    def test_only_current_assignments_count(self) -> None:
        """Un equipo que pasó de A a B sale con B, no con A; igual con el filtro de la página."""
        moved = "Volqueta Trashumante"
        self.assertContains(self.page(), moved)
        self.assertNotContains(self.page(proyecto=str(self.alpha.pk)), moved)
        self.assertContains(self.page(proyecto=str(self.beta.pk)), moved)
        self.assertNotContains(self.page(project=str(self.alpha.pk)), moved)
        self.assertContains(self.page(project=str(self.beta.pk)), moved)


@skip_without_db
class EquipmentUsageSelectorTests(EquipmentWorld, SelectorContract, TestCase):
    url = "/plataforma/equipos/usos/"

    def setUp(self) -> None:
        super().setUp()
        self.alpha_marks = (self.marks["Alfazeta"]["usage"],)
        self.beta_marks = (self.marks["Betaomega"]["usage"],)


@skip_without_db
class EquipmentInspectionSelectorTests(EquipmentWorld, SelectorContract, TestCase):
    url = "/plataforma/equipos/inspecciones/"

    def setUp(self) -> None:
        super().setUp()
        self.alpha_marks = (self.marks["Alfazeta"]["equipment"],)
        self.beta_marks = (self.marks["Betaomega"]["equipment"],)


@skip_without_db
class EquipmentFuelSelectorTests(EquipmentWorld, SelectorContract, TestCase):
    url = "/plataforma/equipos/combustible/"
    org_marks = ("Tanque Generalísimo",)

    def setUp(self) -> None:
        super().setUp()
        self.alpha_marks = (self.marks["Alfazeta"]["fill"], self.marks["Alfazeta"]["store"])
        self.beta_marks = (self.marks["Betaomega"]["fill"], self.marks["Betaomega"]["store"])

    def test_month_total_follows_the_project(self) -> None:
        self.assertEqual(self.page().context["month_gallons"], Decimal("20"))
        chosen = self.page(proyecto=str(self.alpha.pk))
        self.assertEqual(chosen.context["month_gallons"], Decimal("10"))


@skip_without_db
class EquipmentTransportSelectorTests(EquipmentWorld, SelectorContract, TestCase):
    url = "/plataforma/equipos/transporte/"

    def setUp(self) -> None:
        super().setUp()
        self.alpha_marks = (self.marks["Alfazeta"]["trip"],)
        self.beta_marks = (self.marks["Betaomega"]["trip"],)

    def test_totals_follow_the_project(self) -> None:
        self.assertEqual(self.page().context["report"].count, 2)
        self.assertEqual(self.page(proyecto=str(self.beta.pk)).context["report"].count, 1)
