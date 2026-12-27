"""Carga del cierre (costos, pieza 7a, spec 4, ⚑D33): la foto de una obra de 5000 ítems en
menos de 3 s y la página "Cierres" con 24 meses en menos de 1 s (6 s y 2 s con `CI=true`, el
runner compartido de GitHub Actions); la mejor de 3 mediciones tras una de calentamiento, como
`control/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import unittest
import unittest.mock as mock
from datetime import date
from decimal import Decimal

import pytest
from django.db import transaction
from django.test import TestCase

from suno.closing import services
from suno.closing.months import add_months
from suno.control.tests.test_performance import build_large_project
from suno.core.access import SectionRole
from suno.core.models import BudgetItem, PeriodSnapshot, QuantityPlan, Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import grant_costs
from suno.projects.tests.factories import FieldWorld, make_field_world

from .factories import ClosingWorld, closing_world, mark_closed, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
# Mide tiempo de pared: en serie, sin otros workers compitiendo por la CPU
# (server/conftest.py).
pytestmark = pytest.mark.serial
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

CI = os.environ.get("CI") == "true"
SNAPSHOT_LIMIT = 6.0 if CI else 3.0
PAGE_LIMIT = 2.0 if CI else 1.0
#: Mediciones tras la de calentamiento; cuenta la más rápida.
MEASUREMENTS = 3
CLOSED_MONTH = date(2025, 12, 1)


def plan_every_item(world: FieldWorld) -> None:
    """`build_large_project` planea los ítems de 10 en 10 con paso 7 por tarea (cubre 3503 de
    5000); los demás se reparten entre las tareas para que la foto lleve los 5000."""
    tasks = list(Task.objects.filter(project=world.project).order_by("sort_order"))
    planned = set(
        QuantityPlan.objects.filter(project=world.project).values_list("item_id", flat=True)
    )
    missing = (
        BudgetItem.objects.filter(budget__project=world.project, code__contains=".")
        .exclude(pk__in=planned)
        .order_by("code")
    )
    QuantityPlan.objects.bulk_create(
        QuantityPlan(
            org=world.org,
            project=world.project,
            task=tasks[n % len(tasks)],
            item=budget_item,
            planned_quantity=Decimal(100),
            updated_by=world.admin,
        )
        for n, budget_item in enumerate(missing)
    )


@skip_without_db
class SnapshotLoadTests(TestCase):
    world: FieldWorld

    @classmethod
    def setUpTestData(cls) -> None:
        cls.world = make_field_world("Carga del cierre")
        build_large_project(cls.world, chapters=50, items_per_chapter=100)
        plan_every_item(cls.world)
        grant_costs(cls.world, cls.world.supervisor, SectionRole.REVIEWER)
        # Los meses se cierran en orden: la obra tiene registros desde enero de 2025.
        month = date(2025, 1, 1)
        while month < CLOSED_MONTH:
            mark_closed(cls.world, month)
            month = add_months(month, 1)

    def _close(self) -> tuple[float, PeriodSnapshot]:
        """Un cierre completo de diciembre, deshecho al terminar para poder repetirlo."""
        ctx = self.world.ctx(self.world.supervisor)
        with transaction.atomic():
            started = time.perf_counter()
            snapshot = services.close_period(ctx, self.world.project, CLOSED_MONTH)
            took = time.perf_counter() - started
            transaction.set_rollback(True)
        return took, snapshot

    def test_closing_a_month_of_a_5000_item_project(self) -> None:
        self.assertEqual(
            BudgetItem.objects.filter(budget__project=self.world.project).count(), 50 + 5000
        )
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 1, 15)):
            self._close()  # calienta
            timings = []
            for _ in range(MEASUREMENTS):
                took, snapshot = self._close()
                timings.append(took)
                self.assertEqual(snapshot.version, 1)
                self.assertEqual(len(snapshot.data["items"]), 5000)
        self.assertFalse(PeriodSnapshot.objects.filter(period__project=self.world.project).exists())
        best = min(timings)
        print(f"\nfoto de 5000 ítems: {best:.3f} s (mejor de {[round(t, 3) for t in timings]})")
        self.assertLess(best, SNAPSHOT_LIMIT, f"la foto tardó {best:.3f} s (mejor de {timings})")


@skip_without_db
class MonthPageLoadTests(TestCase):
    cw: ClosingWorld

    @classmethod
    def setUpTestData(cls) -> None:
        cls.cw = closing_world()
        first = date(2024, 5, 1)
        for n in range(24):
            stored_snapshot(cls.cw, add_months(first, n), project_flow("100.00", "90.00"))

    def test_the_closings_page_with_24_months(self) -> None:
        self.client.force_login(self.cw.world.supervisor)
        url = f"/plataforma/proyectos/{self.cw.project.pk}/cierres/"
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 5, 15)):
            self.assertEqual(self.client.get(url).status_code, 200)  # calienta
            timings = []
            for _ in range(MEASUREMENTS):
                started = time.perf_counter()
                response = self.client.get(url)
                timings.append(time.perf_counter() - started)
                self.assertContains(response, "Abr-2026")
                self.assertContains(response, "May-2024")
        best = min(timings)
        print(
            f"\npágina Cierres, 24 meses: {best:.3f} s (mejor de {[round(t, 3) for t in timings]})"
        )
        self.assertLess(best, PAGE_LIMIT, f"la página tardó {best:.3f} s (mejor de {timings})")
