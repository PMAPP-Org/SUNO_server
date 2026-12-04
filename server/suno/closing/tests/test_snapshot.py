"""Contenido de la foto (spec 2.1) con el cálculo real del control."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from typing import Any

from django.test import SimpleTestCase, TestCase

from suno.closing import snapshot
from suno.closing.eac import MonthFlow
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH
from suno.core.models import CostScope, CostStatus
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry

from .factories import APRIL, FEBRUARY, MARCH, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

D = Decimal


class CanonicalTests(SimpleTestCase):
    def test_the_fingerprint_ignores_key_order(self) -> None:
        self.assertEqual(
            snapshot.fingerprint({"b": "1", "a": ["x", {"d": None, "c": "2"}]}),
            snapshot.fingerprint({"a": ["x", {"c": "2", "d": None}], "b": "1"}),
        )
        self.assertEqual(len(snapshot.fingerprint({})), 64)

    def test_flow_of_reads_the_month_values(self) -> None:
        data = {"project": {"ev_month": "100.00", "ac_direct_month": "50.00"}}
        self.assertEqual(snapshot.flow_of(MARCH, data), MonthFlow(MARCH, D("100.00"), D("50.00")))
        self.assertEqual(snapshot.flow_of(MARCH, {}), MonthFlow(MARCH, D("0"), D("0")))


@skip_without_db
class SnapshotDataTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        entry(self.cw.world, amount="100000.00", day=date(2026, 3, 20),
              status=CostStatus.APPROVED, scope=CostScope.INDIRECT)  # fmt: skip

    def data(self, month: date, previous: dict[str, Any] | None = None,
             flows: tuple[MonthFlow, ...] = ()) -> dict[str, Any]:  # fmt: skip
        cut = snapshot.month_end(month)
        result = compute(
            load_control_input(self.cw.ctx(), self.cw.project, cut=cut, kind=MONTH, costs=True)
        )
        return snapshot.snapshot_data(
            result, month=month, previous=previous, flows=flows, budget_versions=["v1"]
        )

    def test_project_values_indices_and_eac(self) -> None:
        data = self.data(MARCH)
        project = data["project"]
        self.assertEqual(
            {key: project[key] for key in ("bac", "ev", "ac_direct", "ac_indirect", "ac_total",
                                            "ev_month", "ac_direct_month", "cpi", "progress")},
            {"bac": "3600000.00", "ev": "900000.00", "ac_direct": "600000.00",
             "ac_indirect": "100000.00", "ac_total": "700000.00", "ev_month": "900000.00",
             "ac_direct_month": "600000.00", "cpi": "1.50", "progress": "25.0"},
        )  # fmt: skip
        by_method = {row["method"]: row for row in project["eac"]}
        self.assertEqual(by_method["cpi"]["eac"], "2400000.00")
        self.assertEqual(by_method["remaining"]["eac"], "3300000.00")
        self.assertIsNone(by_method["trend"]["eac"])  # menos de 3 meses cerrados
        self.assertFalse(project["indicative"])
        self.assertEqual(
            data["meta"],
            {"month": "2026-03-01", "cut": "2026-03-31", "calc_version": "7a.1",
             "budget_versions": ["v1"]},
        )  # fmt: skip

    def test_chapters_and_items(self) -> None:
        data = self.data(MARCH)
        chapter = next(row for row in data["chapters"] if row["label"] == "2 Estructura")
        self.assertEqual((chapter["ac"], chapter["ev"], chapter["cpi"], chapter["eac"]),
                         ("600000.00", "900000.00", "1.50", "2400000.00"))  # fmt: skip
        concrete = next(row for row in data["items"] if row["id"] == str(self.cw.concrete.pk))
        self.assertEqual((concrete["label"], concrete["ac"], concrete["group"], concrete["eac"]),
                         ("2.1 Concreto zapatas", "600000.00", "", "2400000.00"))  # fmt: skip

    def test_month_values_subtract_the_previous_current_snapshot(self) -> None:
        march = self.data(MARCH)
        self.cw.cost("300000.00", date(2026, 4, 5))
        april = self.data(APRIL, previous=march)
        self.assertEqual(
            (april["project"]["ac_direct"], april["project"]["ac_direct_month"],
             april["project"]["ev_month"]),
            ("900000.00", "300000.00", "0.00"),
        )  # fmt: skip
        chapter = next(row for row in april["chapters"] if row["label"] == "2 Estructura")
        self.assertEqual(chapter["ac_month"], "300000.00")

    def test_the_trend_uses_this_month_and_the_two_before(self) -> None:
        flows = (MonthFlow(date(2026, 1, 1), D("100"), D("50")),
                 MonthFlow(FEBRUARY, D("100"), D("200")))  # fmt: skip
        project = self.data(MARCH, flows=flows)["project"]
        trend = next(row for row in project["eac"] if row["method"] == "trend")
        # ΣEV = 100 + 100 + 900.000; ΣAC = 50 + 200 + 600.000 (marzo es el que se cierra).
        self.assertIsNotNone(trend["eac"])
        self.assertEqual(project["trend_cpi"], "1.50")

    def test_same_data_same_fingerprint(self) -> None:
        self.assertEqual(snapshot.fingerprint(self.data(MARCH)),
                         snapshot.fingerprint(self.data(MARCH)))  # fmt: skip
