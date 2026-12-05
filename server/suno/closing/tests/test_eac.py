"""EAC por método (spec 2.2). Puro."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from suno.closing import eac
from suno.closing.eac import CPI, CPI_SPI, REMAINING, TREND, MonthFlow

D = Decimal
JAN, FEB, MAR = (date(2026, m, 1) for m in (1, 2, 3))
FLOWS = (MonthFlow(JAN, D("100"), D("50")), MonthFlow(FEB, D("100"), D("200")),
         MonthFlow(MAR, D("100"), D("100")))  # fmt: skip
BASE = {"bac": D("3600000.00"), "ev": D("900000.00"), "ac": D("600000.00"), "pv": D("1200000.00")}


def values(found: eac.EacRange) -> dict[str, Decimal | None]:
    return {estimate.method: estimate.eac for estimate in found.estimates}


class EstimateTests(SimpleTestCase):
    def test_the_four_methods(self) -> None:
        found = eac.estimate_range(**BASE, trend=FLOWS)
        self.assertEqual(
            values(found),
            {CPI: D("2400000.00"), CPI_SPI: D("3000000.00"), REMAINING: D("3300000.00"),
             TREND: D("3750000.00")},
        )  # fmt: skip
        self.assertEqual(found.get(CPI).vac, D("1200000.00"))
        self.assertEqual(found.trend_cpi, D("0.86"))

    def test_the_trend_is_a_ratio_of_sums_not_an_average_of_indices(self) -> None:
        # CPI de cada mes: 0,5; 3; 1. Promedio 1,5 -> EAC 600.000 + 2.700.000 / 1,5 = 2.400.000.
        # Cociente de sumas: 600 / 500 = 1,2 -> EAC 600.000 + 2.700.000 / 1,2 = 2.850.000.
        flows = (MonthFlow(JAN, D("100"), D("200")), MonthFlow(FEB, D("300"), D("100")),
                 MonthFlow(MAR, D("200"), D("200")))  # fmt: skip
        found = eac.estimate_range(**BASE, trend=flows)
        self.assertEqual(found.get(TREND).eac, D("2850000.00"))
        self.assertEqual(found.trend_cpi, D("1.20"))

    def test_lowest_highest_and_over_budget(self) -> None:
        found = eac.estimate_range(**BASE, trend=FLOWS)
        self.assertTrue(found.get(CPI).lowest)
        self.assertTrue(found.get(TREND).highest)
        self.assertEqual(
            [e.method for e in found.estimates if e.over_budget], [TREND]
        )  # 3.750.000 > BAC
        self.assertEqual((found.low, found.high), (D("2400000.00"), D("3750000.00")))

    def test_without_cpi_only_the_remaining_budget_is_left(self) -> None:
        found = eac.estimate_range(**{**BASE, "ac": D("0")}, trend=None)
        self.assertEqual(
            values(found),
            {CPI: None, CPI_SPI: None, REMAINING: D("2700000.00"), TREND: None},
        )
        # Un solo valor: no hay mínimo ni máximo que marcar (⚑D12).
        self.assertFalse(any(e.lowest or e.highest for e in found.estimates))

    def test_without_ev_there_is_no_cpi(self) -> None:
        found = eac.estimate_range(**{**BASE, "ev": D("0")}, trend=None)
        self.assertIsNone(found.get(CPI).eac)
        self.assertIsNone(found.get(CPI_SPI).eac)

    def test_without_spi(self) -> None:
        found = eac.estimate_range(**{**BASE, "pv": D("0")}, trend=None)
        self.assertEqual(found.get(CPI).eac, D("2400000.00"))
        self.assertIsNone(found.get(CPI_SPI).eac)

    def test_trend_is_empty_when_the_months_add_no_cost(self) -> None:
        zero = tuple(MonthFlow(f.month, f.ev, D("0")) for f in FLOWS)
        self.assertIsNone(eac.estimate_range(**BASE, trend=zero).get(TREND).eac)
        no_ev = tuple(MonthFlow(f.month, D("0"), f.ac) for f in FLOWS)
        self.assertIsNone(eac.estimate_range(**BASE, trend=no_ev).get(TREND).eac)

    def test_indicative_below_twenty_percent(self) -> None:
        self.assertFalse(eac.estimate_range(**BASE, trend=None).indicative)  # 25 %
        self.assertTrue(eac.estimate_range(**{**BASE, "ev": D("500000.00")}, trend=None).indicative)
        self.assertTrue(eac.estimate_range(**{**BASE, "bac": D("0")}, trend=None).indicative)

    def test_equal_values_are_not_marked(self) -> None:
        # AC = EV: CPI 1, el EAC por CPI es el presupuesto restante; sin SPI ni tendencia
        # queda un solo valor distinto y no hay mínimo ni máximo (⚑D12).
        even = {**BASE, "ac": D("900000.00"), "pv": D("0")}
        found = eac.estimate_range(**even, trend=None)
        self.assertEqual(found.get(CPI).eac, D("3600000.00"))
        self.assertEqual(found.get(REMAINING).eac, D("3600000.00"))
        self.assertFalse(any(e.lowest or e.highest for e in found.estimates))
        self.assertEqual((found.low, found.high), (None, None))
        # Con SPI 1 (PV = EV) los tres coinciden: tampoco se marca.
        same = eac.estimate_range(**{**even, "pv": D("900000.00")}, trend=None)
        self.assertEqual(len({e.eac for e in same.estimates if e.eac is not None}), 1)
        self.assertFalse(any(e.lowest or e.highest for e in same.estimates))

    def test_a_tie_in_the_lowest_marks_both(self) -> None:
        # AC = EV y SPI 0,5 (PV = 2·EV): CPI y restante empatan abajo; CPI × SPI arriba.
        found = eac.estimate_range(
            **{**BASE, "ac": D("900000.00"), "pv": D("1800000.00")}, trend=None
        )
        self.assertEqual([e.method for e in found.estimates if e.lowest], [CPI, REMAINING])
        self.assertEqual([e.method for e in found.estimates if e.highest], [CPI_SPI])
        self.assertEqual((found.low, found.high), (D("3600000.00"), D("6300000.00")))

    def test_exactly_twenty_percent_is_not_indicative(self) -> None:
        self.assertFalse(
            eac.estimate_range(**{**BASE, "ev": D("720000.00")}, trend=None).indicative
        )
        self.assertTrue(eac.estimate_range(**{**BASE, "ev": D("719999.99")}, trend=None).indicative)

    def test_eac_by_cpi_alone(self) -> None:
        self.assertEqual(eac.eac_by_cpi(D("3600000"), D("900000"), D("600000")), D("2400000.00"))
        self.assertIsNone(eac.eac_by_cpi(D("3600000"), D("0"), D("600000")))
        self.assertIsNone(eac.eac_by_cpi(D("0"), D("10"), D("10")))


class TrendWindowTests(SimpleTestCase):
    def test_three_consecutive_months_ending_in_the_last(self) -> None:
        self.assertEqual(eac.trend_window(FLOWS, MAR), FLOWS)

    def test_fewer_than_three_or_a_gap_gives_nothing(self) -> None:
        self.assertIsNone(eac.trend_window(FLOWS[1:], MAR))
        self.assertIsNone(eac.trend_window((FLOWS[0], FLOWS[2]), MAR))
        self.assertIsNone(eac.trend_window(FLOWS, None))

    def test_only_the_last_three(self) -> None:
        older = MonthFlow(date(2025, 12, 1), D("999"), D("1"))
        self.assertEqual(eac.trend_window((older, *FLOWS), MAR), FLOWS)
