"""Lecturas del cierre (spec 3.1, 3.2 y 3.3 "Control")."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.closing import queries
from suno.closing.eac import TREND
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH
from suno.core.access import AccessScope, SectionRole
from suno.core.models import CostEntry, CostStatus, Project
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry, grant_costs

from .factories import APRIL, FEBRUARY, MARCH, TODAY, closing_world, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

D = Decimal
JANUARY = date(2026, 1, 1)


@skip_without_db
class ProjectMonthTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.ctx = self.cw.ctx()

    def test_months_from_the_first_one_to_the_last_finished_newest_first(self) -> None:
        eac = [
            {"method": "cpi", "eac": "2400000.00", "lowest": True},
            {"method": "remaining", "eac": "3300000.00", "highest": True},
        ]
        stored_snapshot(self.cw, MARCH, project_flow("900000.00", "600000.00", cpi="1.50", eac=eac))
        rows = queries.project_months(self.ctx, self.cw.project)
        self.assertEqual([row.month for row in rows], [APRIL, MARCH])  # mayo es el mes en curso
        march = rows[1]
        self.assertEqual((march.closed, march.version, march.cpi, march.eac_cpi, march.low,
                          march.high), (True, 1, D("1.50"), D("2400000.00"), D("2400000.00"),
                                        D("3300000.00")))  # fmt: skip
        self.assertFalse(rows[0].closed)

    def test_no_activity_no_months(self) -> None:
        other = Project.objects.create(org=self.cw.world.org, name="Vacía",
                                       created_by=self.cw.world.admin)  # fmt: skip
        self.assertEqual(queries.project_months(self.ctx, other), [])


@skip_without_db
class LiveRangeTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.ctx = self.cw.ctx()
        self.cw.cost("600000.00", date(2026, 3, 12))
        for month, ev, ac in ((JANUARY, "100", "50"), (FEBRUARY, "100", "200"),
                              (MARCH, "100", "100")):  # fmt: skip
            stored_snapshot(self.cw, month, project_flow(ev, ac))

    def live(self, cut: date) -> object:
        result = compute(load_control_input(self.ctx, self.cw.project, cut=cut, kind=MONTH,
                                            costs=True))  # fmt: skip
        return queries.live_range(self.ctx, self.cw.project, result)

    def test_the_trend_uses_the_three_closed_months_before_the_cut(self) -> None:
        found = self.live(date(2026, 4, 20))
        self.assertIsNotNone(found.get(TREND).eac)  # type: ignore[attr-defined]
        self.assertEqual(found.trend_cpi, D("0.86"))  # type: ignore[attr-defined]

    def test_a_cut_inside_march_only_sees_up_to_february(self) -> None:
        self.assertIsNone(self.live(date(2026, 3, 20)).get(TREND).eac)  # type: ignore[attr-defined]

    def test_a_cut_on_the_last_day_of_march_includes_march(self) -> None:
        # ⚑D11: el último mes cerrado con fin ≤ corte; el 31/03 marzo ya terminó (enero-marzo).
        found = self.live(date(2026, 3, 31))
        self.assertIsNotNone(found.get(TREND).eac)  # type: ignore[attr-defined]
        self.assertEqual(found.trend_cpi, D("0.86"))  # type: ignore[attr-defined]

    def test_a_cut_one_day_before_the_end_of_march_has_no_trend(self) -> None:
        # El 30/03 el último mes terminado es febrero: diciembre a febrero no tiene tres fotos.
        found = self.live(date(2026, 3, 30))
        self.assertIsNone(found.get(TREND).eac)  # type: ignore[attr-defined]
        self.assertIsNone(found.trend_cpi)  # type: ignore[attr-defined]

    def test_the_official_snapshot_link(self) -> None:
        url = f"/plataforma/proyectos/{self.cw.project.pk}/cierres/2026-03/"
        self.assertEqual(
            queries.official_link(self.ctx, self.cw.project, date(2026, 3, 20)),
            ("Mar-2026", url),
        )
        self.assertIsNone(queries.official_link(self.ctx, self.cw.project, date(2026, 4, 20)))


@skip_without_db
class OrgMatrixTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.second = Project.objects.create(org=self.cw.world.org, name="Obra 2",
                                             created_by=self.cw.world.admin)  # fmt: skip
        entry(self.cw.world, day=date(2026, 4, 3), description="Pendiente")  # borrador en abril
        # La obra 2 empieza en abril (⚑D9: sin actividad no cierra ningún mes).
        started = entry(self.cw.world, day=date(2026, 4, 8), status=CostStatus.APPROVED)
        CostEntry.objects.filter(pk=started.pk).update(project=self.second)
        stored_snapshot(self.cw, MARCH, project_flow("1", "1"))
        self.foreign = closing_world("Otra")

    def test_cells_blockers_and_what_each_user_can_do(self) -> None:
        matrix = queries.org_matrix(self.cw.ctx(), until=APRIL, month=APRIL)
        self.assertNotIn(self.foreign.project, [row.project for row in matrix.rows])
        self.assertEqual(len(matrix.months), 12)
        first = next(row for row in matrix.rows if row.project == self.cw.project)
        self.assertEqual(dict(first.cells)[MARCH], "closed")
        self.assertEqual(dict(first.cells)[APRIL], "open")
        self.assertTrue(first.blocked)
        self.assertTrue(first.can_close)
        second = next(row for row in matrix.rows if row.project == self.second)
        self.assertFalse(second.blocked)
        idle = Project.objects.create(org=self.cw.world.org, name="Obra 3",
                                      created_by=self.cw.world.admin)  # fmt: skip
        matrix = queries.org_matrix(self.cw.ctx(), until=APRIL, month=APRIL)
        self.assertTrue(next(row for row in matrix.rows if row.project == idle).blocked)

    def test_a_user_limited_to_one_project_sees_only_that_one(self) -> None:
        grant_costs(self.cw.world, self.cw.viewer, SectionRole.VIEWER,
                    scope=AccessScope.PROJECTS, projects=[self.second])  # fmt: skip
        matrix = queries.org_matrix(self.cw.ctx(self.cw.viewer), until=APRIL, month=APRIL)
        self.assertEqual([row.project for row in matrix.rows], [self.second])
        self.assertFalse(matrix.rows[0].can_close)

    def test_the_number_of_queries_does_not_grow_with_the_projects(self) -> None:
        # M1: las validaciones se agrupan por obra (antes ~13 consultas por obra visible).
        def count() -> int:
            with CaptureQueriesContext(connection) as queries_run:
                queries.org_matrix(self.cw.ctx(), until=APRIL, month=APRIL)
            return len(queries_run)

        before = count()
        for number in range(3):
            extra = Project.objects.create(org=self.cw.world.org, name=f"Extra {number}",
                                           created_by=self.cw.world.admin)  # fmt: skip
            for status, day in ((CostStatus.APPROVED, date(2026, 3, 9)),
                                (CostStatus.DRAFT, date(2026, 4, 9))):  # fmt: skip
                row = entry(self.cw.world, day=day, status=status, description="Extra")
                CostEntry.objects.filter(pk=row.pk).update(project=extra)
        self.assertEqual(count(), before)
