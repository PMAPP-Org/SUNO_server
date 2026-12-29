"""Carga de "Mis pendientes" (correspondencia C4a, spec 6.11; C4b, spec 4.9): 5000
comunicaciones y 5000 entregables abiertos en 20 obras, en menos de 1 s (2 s con `CI=true`), y
el contador del menú en menos de 0,1 s (0,2 s), con las mismas consultas que con unas pocas; la
mejor de 3 tras una de calentamiento, como `cashflow/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import unittest
import unittest.mock as mock
from datetime import timedelta

import pytest
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.core.menu import correspondence_urgent
from suno.core.models import Communication, Deliverable, Project
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import item
from .factories import TODAY, CorrWorld, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
# Mide tiempo de pared: en serie, sin otros workers compitiendo por la CPU
# (server/conftest.py).
pytestmark = pytest.mark.serial
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LIMIT_SECONDS = 2.0 if os.environ.get("CI") == "true" else 1.0
COUNTER_LIMIT_SECONDS = 0.2 if os.environ.get("CI") == "true" else 0.1
MEASUREMENTS = 3
TOTAL = 5000
PAGE = "/plataforma/correspondencia/pendientes/"
TABLES = (
    "communication", "communication_response", "deliverable", "deliverable_submission",
    "section_grant", "section_project_scope", "membership", "app_user", "project",
)  # fmt: skip


@skip_without_db
class FollowupLoadTests(TestCase):
    world: CorrWorld

    @classmethod
    def setUpTestData(cls) -> None:
        w = cls.world = corr_world("Carga del seguimiento")
        projects = [
            Project.objects.create(org=w.org, name=f"Obra {n}", created_by=w.admin)
            for n in range(20)
        ]
        people = (w.admin, w.contributor, w.viewer, None)
        # Fechas desde 60 días antes hasta 39 después de hoy; una de cada cinco, en el otro
        # sentido. El ciclo de personas (4) y el de sentidos (5) son primos entre sí, y el bloque
        # de 20 recorre las obras: todas las secciones salen con filas de las dos clases.
        Communication.objects.bulk_create(
            [
                comm(
                    w,
                    TODAY + timedelta(days=(n // 20) % 100 - 60),
                    direction="OUT" if n % 5 == 0 else "IN",
                    assignee=people[n % 4],
                    project=projects[(n // 4) % 20],
                    save=False,
                )
                for n in range(TOTAL)
            ],
            batch_size=1000,
        )
        Deliverable.objects.bulk_create(
            [
                item(
                    w,
                    TODAY + timedelta(days=(n // 20) % 100 - 60),
                    direction="IN" if n % 5 == 0 else "OUT",
                    assignee=people[n % 4],
                    project=projects[(n // 4) % 20],
                    save=False,
                )
                for n in range(TOTAL)
            ],
            batch_size=1000,
        )
        # Lo cargado en la transacción de la prueba no tiene estadísticas (issue #170).
        with connection.cursor() as cursor:
            for table in TABLES:
                cursor.execute(f"ANALYZE {table}")

    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.world.admin)

    def best(self, action: object) -> float:
        action()  # type: ignore[operator]  # calienta
        timings = []
        for _ in range(MEASUREMENTS):
            started = time.perf_counter()
            action()  # type: ignore[operator]
            timings.append(time.perf_counter() - started)
        return min(timings)

    def test_page_and_counter_with_5000_and_5000(self) -> None:
        with CaptureQueriesContext(connection) as many:
            page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.context["sections"]), 6)
        kinds = {
            line.is_deliverable for _section, rows in page.context["sections"] for line in rows
        }
        self.assertEqual(kinds, {True, False})
        best = self.best(lambda: self.client.get(PAGE))
        ctx = self.world.ctx()
        counter = self.best(lambda: correspondence_urgent(ctx, None))
        print(
            f"\nMis pendientes, {TOTAL} + {TOTAL}: {best:.3f} s; contador del menú: {counter:.3f} s"
        )
        self.assertLess(best, LIMIT_SECONDS)
        self.assertLess(counter, COUNTER_LIMIT_SECONDS)
        # Con unas pocas de cada clase en las mismas seis secciones, las mismas consultas.
        kept_comms, kept_items = set(), set()
        for _section, rows in page.context["sections"]:
            for line in [r for r in rows if not r.is_deliverable][:2]:
                kept_comms.add(line.item.pk)
            for line in [r for r in rows if r.is_deliverable][:2]:
                kept_items.add(line.item.pk)
        Communication.objects.exclude(pk__in=kept_comms).delete()
        Deliverable.objects.exclude(pk__in=kept_items).delete()
        with CaptureQueriesContext(connection) as few:
            page = self.client.get(PAGE)
        self.assertEqual(len(page.context["sections"]), 6)
        self.assertEqual(len(many), len(few))
