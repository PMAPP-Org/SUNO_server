"""Contenido de la foto (spec 2.1) con el cálculo real del control."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.test import SimpleTestCase, TestCase

from suno.closing import snapshot
from suno.closing.eac import MonthFlow
from suno.control.actual_cost import CostIndicators, CostMeasure
from suno.control.earned_value import (
    BreakdownRow,
    ControlResult,
    Indicators,
    Measure,
    Warnings,
    compute,
)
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


ITEM_A = UUID("00000000-0000-0000-0000-00000000000a")
ITEM_B = UUID("00000000-0000-0000-0000-00000000000b")
ITEM_C = UUID("00000000-0000-0000-0000-00000000000c")


def _result(*items: BreakdownRow) -> ControlResult:
    """Un resultado del control armado a mano, solo con lo que lee la foto."""
    cost = CostIndicators(
        bac=D("1000.00"), ev=D("300.00"), ac_assigned=D("200.00"), ac_unassigned=D("0"),
        ac_indirect=D("0"), admin_earned=None,
    )  # fmt: skip
    return ControlResult(
        cut=date(2026, 3, 31), kind=MONTH, has_budget=True, has_plan=True,
        indicators=Indicators(bac=D("1000.00"), at_cut=Measure(D("300.00"), D("300.00"))),
        periods=(), by_chapter=(), by_task=(), by_location=(), warnings=Warnings(),
        by_item=items, cost=cost,
    )  # fmt: skip


def _item(item_id: UUID, label: str, cost: CostMeasure) -> BreakdownRow:
    return BreakdownRow(label, D("500.00"), Measure(D("150.00"), cost.ev), cost=cost,
                        item_id=item_id)  # fmt: skip


def _items(*rows: BreakdownRow) -> list[dict[str, Any]]:
    data = snapshot.snapshot_data(
        _result(*rows), month=MARCH, previous=None, flows=(), budget_versions=[]
    )
    return list(data["items"])


class ItemRowsTests(SimpleTestCase):
    def test_items_with_the_same_label_keep_a_stable_order(self) -> None:
        cost = CostMeasure(ac=D("100.00"), ev=D("150.00"))
        rows = [_item(ITEM_B, "1.1 Igual", cost), _item(ITEM_A, "1.1 Igual", cost),
                _item(ITEM_C, "0.9 Antes", cost)]  # fmt: skip
        expected = [str(ITEM_C), str(ITEM_A), str(ITEM_B)]
        self.assertEqual([row["id"] for row in _items(*rows)], expected)
        self.assertEqual([row["id"] for row in _items(*reversed(rows))], expected)
        self.assertEqual(
            snapshot.fingerprint({"items": _items(*rows)}),
            snapshot.fingerprint({"items": _items(*reversed(rows))}),
        )

    def test_a_grouped_item_has_no_eac_and_carries_the_group_cpi(self) -> None:
        # ⚑D13: el ítem de grupo lleva el CPI del grupo (300 / 200) y no su propio EAC.
        grouped = CostMeasure(ac=D("100.00"), ev=D("120.00"), group="X",
                              group_ev=D("300.00"), group_ac=D("200.00"))  # fmt: skip
        alone = CostMeasure(ac=D("100.00"), ev=D("150.00"))
        rows = {row["id"]: row for row in _items(_item(ITEM_A, "1.1 Grupo", grouped),
                                                  _item(ITEM_B, "1.2 Solo", alone))}  # fmt: skip
        in_group, single = rows[str(ITEM_A)], rows[str(ITEM_B)]
        # 1,50 es el del grupo; el propio del ítem sería 1,20.
        self.assertEqual((in_group["group"], in_group["eac"], in_group["cpi"]),
                         ("X", None, "1.50"))  # fmt: skip
        # Sin grupo: EAC = 100 + (500 − 150) · 100 / 150.
        self.assertEqual((single["group"], single["cpi"], single["eac"]),
                         ("", "1.50", "333.33"))  # fmt: skip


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
            {"month": "2026-03-01", "cut": "2026-03-31", "calc_version": "7b.1",
             "budget_versions": ["v1"]},
        )  # fmt: skip

    def test_the_cash_flow_goes_inside_when_given(self) -> None:
        """Spec 2.6, ⚑D16: dentro de `data`, así entra en la huella."""
        self.assertNotIn("cashflow", self.data(MARCH))
        stored = {"payment_days": 30, "cut": "2026-03-31", "months": []}
        result = compute(load_control_input(self.cw.ctx(), self.cw.project, cut=date(2026, 3, 31),
                                            kind=MONTH, costs=True))  # fmt: skip
        data = snapshot.snapshot_data(result, month=MARCH, previous=None, flows=[],
                                      budget_versions=["v1"], cashflow=stored)  # fmt: skip
        self.assertEqual(data["cashflow"], stored)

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
