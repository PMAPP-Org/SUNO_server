"""Gráficas de evolución (spec 3.1, ⚑D20). Puro."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from suno.closing import chart

D = Decimal


def point(month: int, cpi: str | None, spi: str | None, eac: str | None) -> chart.MonthPoint:
    return chart.MonthPoint(
        month=date(2026, month, 1),
        cpi=D(cpi) if cpi else None,
        spi=D(spi) if spi else None,
        bac=D("1000"),
        eac_cpi=D(eac) if eac else None,
        low=D(eac) if eac else None,
        high=D("1200") if eac else None,
    )


class EvolutionTests(SimpleTestCase):
    def test_no_points_no_chart(self) -> None:
        self.assertIsNone(chart.build_evolution([]))

    def test_positions_and_skipped_values(self) -> None:
        found = chart.build_evolution(
            [
                point(1, "1.00", "0.50", "900"),
                point(2, None, "1.00", None),
                point(3, "1.50", "1.50", "1100"),
            ]  # fmt: skip
        )
        assert found is not None  # noqa: S101 (solo en pruebas)
        indices = {line.name: line for line in found.indices.lines}
        self.assertEqual(indices["CPI"].points, "0.00,33.33 100.00,0.00")  # sin febrero
        self.assertEqual(indices["SPI"].points, "0.00,66.67 50.00,33.33 100.00,0.00")
        self.assertEqual(found.indices.reference, D("33.33"))  # 1,00 con tope 1,50
        self.assertEqual([label for _, label in found.indices.x_labels],
                         ["Ene-2026", "Feb-2026", "Mar-2026"])  # fmt: skip
        estimates = {line.name: line for line in found.estimates.lines}
        self.assertIn("EAC por CPI", estimates)
        self.assertIsNotNone(found.estimates.reference)  # el BAC

    def test_a_single_month_is_centered(self) -> None:
        found = chart.build_evolution([point(3, "1.00", "1.00", "900")])
        assert found is not None  # noqa: S101
        self.assertTrue(found.indices.lines[0].points.startswith("50.00,"))
