"""Flujo de caja proyectado (costos, pieza 7b, spec 2 y 4). Puro: sin BD. Hoy es 15/05/2026 y
"Días de pago" 30."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from typing import Any

from django.test import SimpleTestCase

from suno.cashflow.calc import (
    NO_PROGRESS,
    NO_SCHEDULE,
    Cashflow,
    CashflowInput,
    Caused,
    ContractTerms,
    MonthRow,
    compute_cashflow,
    deviation,
    estimate_to_complete,
    shift_by_days,
    to_snapshot,
)

TODAY = date(2026, 5, 15)
MARCH, APRIL, MAY = date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)
JUNE, JULY, AUGUST, SEPTEMBER = (date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1),
                                 date(2026, 9, 1))  # fmt: skip
#: Valor planeado restante por mes (fechas actuales).
SHAPE = [(MAY, D("100")), (JUNE, D("200")), (JULY, D("100"))]
#: CPI 1,25: EAC 800,00, ETC 600,00.
PROGRESS: dict[str, Any] = {"bac": D("1000.00"), "ev": D("250.00"), "ac": D("200.00")}
TERMS = ContractTerms(
    approved_on=date(2026, 3, 2),
    advance=D("300.00"),
    amortized=D("100.00"),
    retained=D("50.00"),
    returned=D("0.00"),
    ends_on=date(2026, 8, 31),
)


def flow(payment_days: int = 30, **fields: Any) -> Cashflow:
    return compute_cashflow(CashflowInput(today=TODAY, payment_days=payment_days, **fields))


def row(result: Cashflow, month: date) -> MonthRow:
    return next(found for found in result.rows if found.month == month)


class CausedTests(SimpleTestCase):
    def test_payroll_and_labor_are_paid_the_same_day(self) -> None:
        result = flow(caused=[Caused(date(2026, 5, 10), D("100.00"), same_day=True)])
        self.assertEqual([(r.month, r.caused) for r in result.rows], [(MAY, D("100.00"))])
        self.assertEqual(result.indicators.payable, D("0.00"))

    def test_an_invoice_is_paid_payment_days_later(self) -> None:
        result = flow(caused=[Caused(date(2026, 5, 10), D("200.00"))])  # 09/06
        self.assertEqual([(r.month, r.caused) for r in result.rows], [(JUNE, D("200.00"))])
        self.assertEqual(result.indicators.payable, D("200.00"))

    def test_zero_payment_days(self) -> None:
        result = flow(payment_days=0, caused=[Caused(date(2026, 5, 10), D("200.00"))])
        self.assertEqual([r.month for r in result.rows], [MAY])

    def test_a_reversal_subtracts_on_its_own_date(self) -> None:
        result = flow(
            caused=[Caused(date(2026, 4, 10), D("200.00")), Caused(date(2026, 5, 12), D("-200.00"))]
        )
        self.assertEqual(
            [(r.month, r.caused) for r in result.rows], [(MAY, D("200.00")), (JUNE, D("-200.00"))]
        )

    def test_payable_is_never_negative_and_keeps_the_reversals(self) -> None:
        """M4: una reversa por pagar mayor que lo pendiente no deja "Por pagar" negativo; el
        valor de las reversas queda aparte para la nota de la tarjeta."""
        result = flow(
            caused=[Caused(date(2026, 4, 10), D("200.00")), Caused(date(2026, 5, 12), D("-200.00")),
                    Caused(date(2026, 5, 13), D("50.00"))]
        )  # fmt: skip
        self.assertEqual(
            (result.indicators.payable, result.indicators.payable_reversals),
            (D("0.00"), D("200.00")),
        )
        self.assertEqual(to_snapshot(result)["indicators"]["payable"], "0.00")

    def test_a_payment_dated_today_is_already_made(self) -> None:
        result = flow(
            caused=[Caused(date(2026, 4, 15), D("100.00")), Caused(date(2026, 4, 16), D("40.00"))]
        )  # 15/05 (hoy: hecho) y 16/05
        self.assertEqual(result.indicators.payable, D("40.00"))
        self.assertEqual(result.indicators.rest_of_month, D("40.00"))


class ContractTests(SimpleTestCase):
    def test_advance_on_approval_and_retention_after_the_end(self) -> None:
        result = flow(contracts=[TERMS])
        self.assertEqual(row(result, MARCH).advances, D("300.00"))
        self.assertEqual(row(result, SEPTEMBER).retentions, D("50.00"))  # 31/08 + 30 = 30/09
        found = result.indicators
        self.assertEqual(
            (found.advance_pending, found.advance_contracts,
             found.retention_pending, found.retention_contracts),
            (D("200.00"), 1, D("50.00"), 1),
        )  # fmt: skip

    def test_the_retention_of_an_ended_contract_is_due_from_today(self) -> None:
        result = flow(contracts=[replace(TERMS, ends_on=date(2026, 4, 30))])
        self.assertEqual(row(result, JUNE).retentions, D("50.00"))  # 15/05 + 30 = 14/06

    def test_a_voided_contract_gives_back_its_advance_on_the_voiding_date(self) -> None:
        """M1: el anticipo cuenta al aprobar y se resta al anular (sin días); nada pendiente."""
        result = flow(contracts=[replace(TERMS, amortized=D("0.00"), retained=D("0.00"),
                                         voided_on=date(2026, 4, 10))])  # fmt: skip
        self.assertEqual(
            [(r.month, r.advances) for r in result.rows],
            [(MARCH, D("300.00")), (APRIL, D("-300.00"))],
        )
        self.assertEqual(
            (result.indicators.advance_pending, result.indicators.advance_contracts), (D("0"), 0)
        )

    def test_with_zero_payment_days_a_due_retention_is_still_pending_this_month(self) -> None:
        """M3: con D = 0 la retención de un contrato terminado vence hoy; sigue por devolver, así
        que cuenta en "resto de este mes" (no se da por pagada)."""
        result = flow(payment_days=0, contracts=[replace(TERMS, ends_on=date(2026, 4, 30))])
        self.assertEqual(row(result, MAY).retentions, D("50.00"))
        self.assertEqual(result.indicators.rest_of_month, D("50.00"))
        self.assertEqual(result.indicators.retention_pending, D("50.00"))

    def test_a_settled_contract_has_nothing_pending(self) -> None:
        result = flow(contracts=[replace(TERMS, amortized=D("300.00"), returned=D("50.00"))])
        self.assertEqual(sum((r.retentions for r in result.rows), D(0)), D("0.00"))
        self.assertEqual(
            (result.indicators.retention_contracts, result.indicators.advance_contracts), (0, 0)
        )


class EstimateTests(SimpleTestCase):
    def test_estimate_to_complete(self) -> None:
        self.assertEqual(estimate_to_complete(D("1000"), D("250"), D("200")), D("600.00"))
        # Sin CPI (sin AC): presupuesto restante.
        self.assertEqual(estimate_to_complete(D("1000"), D("250"), D("0")), D("750.00"))
        # EAC por debajo del AC (EV > BAC): 0.
        self.assertEqual(estimate_to_complete(D("1000"), D("1100"), D("500")), D("0.00"))
        self.assertIsNone(estimate_to_complete(D("1000"), D("0"), D("200")))  # sin EV
        self.assertIsNone(estimate_to_complete(D("0"), D("250"), D("200")))  # sin presupuesto

    def test_spread_with_the_remaining_schedule_plus_payment_days(self) -> None:
        """Decisión del usuario del 2026-12-09: el valor de cada mes se causa parejo y cada día
        se paga en su fecha + D. 150 / 300 / 150 por valor planeado; mayo (en curso) solo del
        16 al 31 → 15/06–30/06; junio → 01/07–30/07; julio: el 01/07 → 31/07 y el resto en
        agosto (1/31 y 30/31)."""
        result = flow(remaining_pv=SHAPE, **PROGRESS)
        self.assertEqual(
            [(r.month, r.future) for r in result.rows],
            [(JUNE, D("150.00")), (JULY, D("304.83")), (AUGUST, D("145.17"))],
        )
        self.assertEqual((result.etc, result.notices), (D("600.00"), ()))

    def test_rounding_leaves_the_remainder_in_the_month_with_the_most_weight(self) -> None:
        """M5: el residuo va al mes de mayor peso (el primero en un empate), nunca negativo."""
        found = flow(
            payment_days=0,
            remaining_pv=[(MAY, D("1")), (JUNE, D("1")), (JULY, D("1"))],
            bac=D("1000.00"), ev=D("300.00"), ac=D("0.00"),
        )  # fmt: skip
        self.assertEqual([r.future for r in found.rows], [D("233.34"), D("233.33"), D("233.33")])
        tiny = flow(
            payment_days=0,
            remaining_pv=[(MAY, D("1")), (JUNE, D("1")), (JULY, D("1"))],
            bac=D("1000.00"), ev=D("999.99"), ac=D("0.00"),
        )  # fmt: skip
        self.assertEqual([r.future for r in tiny.rows], [D("0.01"), D("0.00"), D("0.00")])

    def test_the_part_of_the_estimate_paid_this_month_is_rest_of_month(self) -> None:
        """M6: con D = 15, lo que falta de mayo (16 al 31) se paga del 31/05 al 15/06: 1 de 16
        días cae en mayo y cuenta en "resto de este mes"."""
        result = flow(payment_days=15, remaining_pv=[(MAY, D("100"))], **PROGRESS)
        self.assertEqual(
            [(r.month, r.future) for r in result.rows], [(MAY, D("37.50")), (JUNE, D("562.50"))]
        )
        self.assertEqual(result.indicators.rest_of_month, D("37.50"))

    def test_the_current_month_is_spread_only_after_today(self) -> None:
        """Con D = 0 lo que falta de mayo cae después de hoy: es "resto de este mes"."""
        result = flow(payment_days=0, remaining_pv=[(MAY, D("100"))], **PROGRESS)
        self.assertEqual([(r.month, r.future) for r in result.rows], [(MAY, D("600.00"))])
        self.assertEqual(result.indicators.rest_of_month, D("600.00"))

    def test_without_pending_work_everything_falls_next_month(self) -> None:
        result = flow(**PROGRESS)
        self.assertEqual([(r.month, r.future) for r in result.rows], [(JUNE, D("600.00"))])
        self.assertEqual(result.notices, (NO_SCHEDULE,))

    def test_without_progress_there_is_no_estimate(self) -> None:
        result = flow(
            remaining_pv=SHAPE,
            bac=D("1000.00"), ev=D("0.00"), ac=D("200.00"),
            caused=[Caused(date(2026, 5, 10), D("200.00"))],
        )  # fmt: skip
        self.assertIsNone(result.etc)
        self.assertEqual(sum((r.future for r in result.rows), D(0)), D("0.00"))
        self.assertEqual(result.notices, (NO_PROGRESS,))

    def test_the_unamortized_advance_is_not_paid_again(self) -> None:
        result = flow(remaining_pv=SHAPE, contracts=[TERMS], **PROGRESS)  # 600 − 200
        self.assertEqual(sum((r.future for r in result.rows), D(0)), D("400.00"))

    def test_an_advance_larger_than_the_estimate_floors_at_zero(self) -> None:
        big = replace(TERMS, advance=D("1000.00"), amortized=D("0.00"))
        result = flow(remaining_pv=SHAPE, contracts=[big], **PROGRESS)
        self.assertEqual(sum((r.future for r in result.rows), D(0)), D("0.00"))
        self.assertEqual(result.notices, ())


class SeriesTests(SimpleTestCase):
    def test_months_from_first_to_last_with_gaps_and_cumulative(self) -> None:
        result = flow(
            caused=[Caused(date(2026, 2, 10), D("100.00")), Caused(date(2026, 5, 20), D("50.00"))]
        )  # 12/03 y 19/06
        self.assertEqual(
            [(r.month, r.total, r.cumulative) for r in result.rows],
            [(MARCH, D("100.00"), D("100.00")), (APRIL, D("0.00"), D("100.00")),
             (MAY, D("0.00"), D("100.00")), (JUNE, D("50.00"), D("150.00"))],
        )  # fmt: skip
        self.assertEqual(
            [(r.past, r.current) for r in result.rows],
            [(True, False), (True, False), (False, True), (False, False)],
        )

    def test_empty(self) -> None:
        result = flow()
        self.assertEqual(result.rows, ())
        self.assertIsNone(result.indicators.peak_month)
        self.assertEqual(result.indicators.next_total, D("0.00"))


class IndicatorTests(SimpleTestCase):
    def test_next_three_months_and_the_rest_of_this_month(self) -> None:
        result = flow(
            caused=[
                Caused(date(2026, 4, 20), D("10.00")),  # 20/05: resto de este mes
                Caused(date(2026, 5, 10), D("20.00")),  # junio
                Caused(date(2026, 6, 10), D("30.00")),  # julio
                Caused(date(2026, 7, 10), D("40.00")),  # agosto
                Caused(date(2026, 8, 10), D("50.00")),  # septiembre: fuera de los 3 meses
            ]
        )
        found = result.indicators
        self.assertEqual(
            found.next_months, ((JUNE, D("20.00")), (JULY, D("30.00")), (AUGUST, D("40.00")))
        )
        self.assertEqual(
            (found.next_total, found.rest_of_month, found.payable),
            (D("90.00"), D("10.00"), D("150.00")),
        )

    def test_the_peak_is_the_first_of_a_tie_and_only_in_the_future(self) -> None:
        result = flow(
            caused=[
                Caused(date(2026, 4, 20), D("900.00")),  # mayo, el mes en curso: no cuenta
                Caused(date(2026, 5, 10), D("300.00")),  # junio
                Caused(date(2026, 6, 10), D("300.00")),  # julio
            ]
        )
        self.assertEqual(
            (result.indicators.peak_month, result.indicators.peak_total), (JUNE, D("300.00"))
        )


class DeviationTests(SimpleTestCase):
    def test_compares_the_three_months_after_the_last_close(self) -> None:
        stored = {
            "months": [
                {"month": "2026-05-01", "total": "100.00"},
                {"month": "2026-06-01", "total": "200.00"},
                {"month": "2026-07-01", "total": "100.00"},
                {"month": "2026-08-01", "total": "999.00"},  # fuera de la ventana
            ]
        }
        result = flow(
            caused=[Caused(date(2026, 4, 10), D("150.00")), Caused(date(2026, 5, 10), D("300.00"))]
        )  # mayo 150, junio 300
        found: Any = deviation(result, APRIL, stored)
        self.assertEqual(found.months, (MAY, JUNE, JULY))
        self.assertEqual(
            (found.projected, found.now, found.diff, found.pct),
            (D("400.00"), D("450.00"), D("50.00"), D("12.5")),
        )

    def test_empty_without_a_close_or_without_the_key(self) -> None:
        result = flow()
        self.assertIsNone(deviation(result, None, None))
        self.assertIsNone(deviation(result, APRIL, None))  # foto anterior a la 7b

    def test_the_snapshot_of_a_close_against_today(self) -> None:
        """M6: la foto del cierre de marzo (corte 31/03) contra el flujo de hoy, en abril, mayo y
        junio, con valores conocidos."""
        march_cut = date(2026, 3, 31)
        closed = compute_cashflow(
            CashflowInput(today=march_cut, payment_days=30,
                          caused=[Caused(date(2026, 3, 10), D("100.00"))])
        )  # fmt: skip
        stored = to_snapshot(closed)
        self.assertEqual((stored["payment_days"], stored["cut"]), (30, "2026-03-31"))
        self.assertEqual(
            [(row["month"], row["total"]) for row in stored["months"]], [("2026-04-01", "100.00")]
        )
        today = flow(
            caused=[
                Caused(date(2026, 3, 10), D("100.00")),  # 09/04
                Caused(date(2026, 4, 20), D("40.00")),  # 20/05
                Caused(date(2026, 5, 10), D("70.00")),  # 09/06
                Caused(date(2026, 6, 10), D("999.00")),  # 10/07: fuera de la ventana
            ]
        )
        found: Any = deviation(today, MARCH, stored)
        self.assertEqual(found.months, (APRIL, MAY, JUNE))
        self.assertEqual(
            (found.projected, found.now, found.diff, found.pct),
            (D("100.00"), D("210.00"), D("110.00"), D("110.0")),
        )


class ShiftByDaysTests(SimpleTestCase):
    """Decisión del usuario del 2026-12-09, "Pago repartido en el mes": cada día del mes se paga
    en su fecha + D y el valor se reparte entre los meses de destino por días."""

    def test_payment_days_0_15_30_and_45(self) -> None:
        cases = {
            0: [(JUNE, D("300.00"))],
            15: [(JUNE, D("150.00")), (JULY, D("150.00"))],
            30: [(JULY, D("300.00"))],
            45: [(JULY, D("160.00")), (AUGUST, D("140.00"))],  # 16 y 14 de 30 días
        }
        for days, expected in cases.items():
            with self.subTest(days=days):
                self.assertEqual(shift_by_days(JUNE, D("300.00"), days), expected)

    def test_months_of_28_and_31_days_leave_no_gaps(self) -> None:
        january, february, march = date(2027, 1, 1), date(2027, 2, 1), date(2027, 3, 1)
        self.assertEqual(shift_by_days(february, D("280.00"), 30), [(march, D("280.00"))])
        # 01/01 → 31/01; 02/01–29/01 → febrero (28 días); 30 y 31/01 → 01 y 02/03.
        self.assertEqual(
            shift_by_days(january, D("310.00"), 30),
            [(january, D("10.00")), (february, D("280.00")), (march, D("20.00"))],
        )

    def test_the_sum_is_kept_exactly_and_no_part_is_negative(self) -> None:
        self.assertEqual(
            shift_by_days(JUNE, D("100.00"), 45), [(JULY, D("53.34")), (AUGUST, D("46.66"))]
        )
        for amount in ("0.01", "0.02", "1.00", "99.99", "1234567.89"):
            for days in (0, 1, 15, 29, 30, 31, 45, 90, 180):
                with self.subTest(amount=amount, days=days):
                    parts = shift_by_days(date(2027, 1, 1), D(amount), days)
                    self.assertEqual(sum((part for _, part in parts), D(0)), D(amount))
                    self.assertTrue(all(part >= 0 for _, part in parts))

    def test_after_a_day_only_the_rest_of_the_month(self) -> None:
        # 16/05–31/05 → 15/06–30/06.
        self.assertEqual(shift_by_days(MAY, D("160.00"), 30, after=TODAY), [(JUNE, D("160.00"))])
