"""Carga del flujo de caja (costos, pieza 7b, spec 4, ⚑D21): la página de una obra de 5000 ítems
y 24 meses en menos de 1 s (2 s con `CI=true`); la mejor de 3 tras una de calentamiento, como
`control/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import unittest
import unittest.mock as mock
from datetime import date, timedelta

import pytest
from django.db import connection
from django.db.models import F
from django.test import TestCase

from suno.closing.tests.test_performance import plan_every_item
from suno.control.tests.test_performance import add_cost_entries, build_large_project
from suno.core.models import Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.projects.tests.factories import FieldWorld, make_field_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
# Mide tiempo de pared: en serie, sin otros workers compitiendo por la CPU
# (server/conftest.py).
pytestmark = pytest.mark.serial
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LIMIT_SECONDS = 2.0 if os.environ.get("CI") == "true" else 1.0
MEASUREMENTS = 3
TODAY = date(2026, 1, 30)


@skip_without_db
class CashflowLoadTests(TestCase):
    world: FieldWorld

    @classmethod
    def setUpTestData(cls) -> None:
        cls.world = make_field_world("Carga del flujo")
        build_large_project(cls.world, chapters=50, items_per_chapter=100)
        plan_every_item(cls.world)
        add_cost_entries(cls.world)
        # Pagos desde febrero de 2025; las fechas actuales se corren 180 días (la línea base
        # no): trabajo pendiente hasta fin de 2026 y 24 meses en la tabla.
        Task.objects.filter(project=cls.world.project, uid__gte=1000).update(
            finish=F("finish") + timedelta(days=180)
        )
        # Lo cargado en la transacción de la prueba no tiene estadísticas (en producción las pone
        # el autovacuum), como en contratos, materiales y tareo: sin ellas el planificador estima
        # un movimiento por obra y cruza cada vínculo de ítem con el índice de la organización
        # (0,3-0,46 s solo esa consulta, issue #170).
        with connection.cursor() as cursor:
            for table in ("budget", "budget_version", "budget_item", "budget_item_version",
                          "project_task", "quantity_plan", "record", "record_review",
                          "cost_entry", "cost_entry_item"):  # fmt: skip
                cursor.execute(f"ANALYZE {table}")

    def test_page_with_5000_items_and_24_months_under_a_second(self) -> None:
        self.client.force_login(self.world.admin)
        url = f"/plataforma/proyectos/{self.world.project.pk}/flujo/"
        with mock.patch("django.utils.timezone.localdate", return_value=TODAY):
            first = self.client.get(url)  # calienta
            self.assertEqual(first.status_code, 200)
            self.assertGreaterEqual(len(first.context["rows"]), 24)
            timings = []
            for _ in range(MEASUREMENTS):
                started = time.perf_counter()
                response = self.client.get(url)
                timings.append(time.perf_counter() - started)
                self.assertEqual(response.status_code, 200)
        best = min(timings)
        print(
            f"\npágina Flujo de caja, 5000 ítems: {best:.3f} s"
            f" (mejor de {[round(t, 3) for t in timings]})"
        )
        self.assertLess(best, LIMIT_SECONDS, f"la página tardó {best:.3f} s (mejor de {timings})")
