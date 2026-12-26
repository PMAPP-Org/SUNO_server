"""Carga de "Mis pendientes" (correspondencia C4a, spec 6.11): 5000 comunicaciones abiertas en
20 obras, en menos de 1 s (2 s con `CI=true`), con las mismas consultas que con unas pocas; la
mejor de 3 tras una de calentamiento, como `cashflow/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import unittest
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.core.models import Communication, Project
from suno.core.navigation import platform_navigation
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, CorrWorld, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LIMIT_SECONDS = 2.0 if os.environ.get("CI") == "true" else 1.0
COUNTER_LIMIT_SECONDS = 0.2 if os.environ.get("CI") == "true" else 0.1
MEASUREMENTS = 3
TOTAL = 5000
PAGE = "/plataforma/correspondencia/pendientes/"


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
        # Fechas límite desde 60 días antes hasta 39 después de hoy; una de cada cinco, saliente.
        # El ciclo de personas (4) y el de sentidos (5) son primos entre sí, y el bloque de 20
        # recorre las obras: todas las secciones salen con filas.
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
        # Lo cargado en la transacción de la prueba no tiene estadísticas (issue #170).
        with connection.cursor() as cursor:
            for table in ("communication", "communication_response", "section_grant",
                          "section_project_scope", "membership", "app_user",
                          "project"):  # fmt: skip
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

    def test_page_and_counter_with_5000(self) -> None:
        with CaptureQueriesContext(connection) as many:
            page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.context["sections"]), 6)
        best = self.best(lambda: self.client.get(PAGE))
        ctx = self.world.ctx()
        counter = self.best(lambda: platform_navigation(ctx))
        print(f"\nMis pendientes, {TOTAL}: {best:.3f} s; contador del menú: {counter:.3f} s")
        self.assertLess(best, LIMIT_SECONDS)
        self.assertLess(counter, COUNTER_LIMIT_SECONDS)
        # Con unas pocas en las mismas seis secciones, las mismas consultas.
        kept = [row[0].pk for _section, rows in page.context["sections"] for row in rows[:2]]
        Communication.objects.exclude(pk__in=kept).delete()
        with CaptureQueriesContext(connection) as few:
            page = self.client.get(PAGE)
        self.assertEqual(len(page.context["sections"]), 6)
        self.assertEqual(len(many), len(few))
