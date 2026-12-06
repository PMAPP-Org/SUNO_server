"""Gráfica del flujo de caja (costos, pieza 7b, spec 3, ⚑D19). Puro."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from django.test import SimpleTestCase

from suno.cashflow.calc import MonthRow
from suno.cashflow.chart import COORD, build_chart
from suno.equipment.charts import money_axis

ZERO = D("0.00")


def month(number: int, total: str, cumulative: str, *, current: bool = False) -> MonthRow:
    value = D(total)
    return MonthRow(date(2026, number, 1), value, ZERO, ZERO, ZERO, value, D(cumulative),
                    past=False, current=current)  # fmt: skip


class ChartTests(SimpleTestCase):
    def test_nothing_to_draw(self) -> None:
        self.assertIsNone(build_chart([]))

    def test_bars_on_their_axis_and_the_cumulative_on_its_own(self) -> None:
        rows = [month(5, "100.00", "100.00"), month(6, "300.00", "400.00", current=True),
                month(7, "-50.00", "350.00"), month(8, "0.00", "350.00")]  # fmt: skip
        chart = build_chart(rows)
        assert chart is not None  # noqa: S101 (prueba)
        bars_top = money_axis(D("300.00")).maximum
        line_top = money_axis(D("400.00")).maximum
        self.assertEqual(chart.bars[1].y, (100 - D("300.00") / bars_top * 100).quantize(COORD))
        self.assertEqual(chart.bars[2].height, D("0.00"))  # un mes negativo, en el piso
        self.assertEqual((chart.bars[0].x, chart.bars[0].width), (D("3.75"), D("17.50")))
        first = (100 - D("100.00") / line_top * 100).quantize(COORD)
        self.assertTrue(chart.line.startswith(f"12.50,{first} "))
        self.assertEqual(chart.current_x, D("37.50"))
        self.assertEqual([text for _, text in chart.x_labels][0], "May-2026")
        self.assertFalse(chart.dot)

    def test_one_month_is_a_dot(self) -> None:
        chart = build_chart([month(5, "100.00", "100.00")])
        assert chart is not None  # noqa: S101 (prueba)
        self.assertTrue(chart.dot)
        self.assertEqual(chart.line.split(" ")[0], chart.line.split(" ")[1])
