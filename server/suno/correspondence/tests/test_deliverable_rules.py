"""Correspondencia C4b, spec 1.3, 1.4 y 4.3 y 4.5: estado de un entregable y fechas de una
serie (puro). Las fechas de 2027 usan los festivos de C1: 1 y 11 de enero, 22 de marzo, 25 y 26
de marzo (Semana Santa) y 1 de mayo (sábado)."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.test import SimpleTestCase

from suno.correspondence.deliverable_rules import (
    DELIVERED_LATE,
    DELIVERED_ON_TIME,
    EVERY_N_DAYS,
    LAST_DAY,
    MONTHLY,
    NEXT,
    NO_ADJUST,
    PREVIOUS,
    VOID,
    WAIVED,
    WEEKLY,
    SeriesRule,
    add_months,
    as_followup_direction,
    derive_state,
    rule_errors,
    series_dates,
)
from suno.correspondence.states import INBOUND, OUTBOUND, OVERDUE, PENDING

TODAY = date(2026, 3, 20)
DUE = date(2026, 3, 19)


def dates(**values: Any) -> list[date]:
    values.setdefault("interval", 1)
    values.setdefault("adjust", NO_ADJUST)
    return list(series_dates(SeriesRule(**values)).dates)


class StateTests(SimpleTestCase):
    def state(self, **values: Any) -> str:
        found: dict[str, Any] = {
            "voided": False, "waived": False, "due": DUE, "first_submitted_on": None,
            "today": TODAY,
        }  # fmt: skip
        found.update(values)
        return derive_state(**found)

    def test_the_first_rule_that_applies_wins(self) -> None:
        self.assertEqual(self.state(), OVERDUE)
        self.assertEqual(self.state(due=TODAY), PENDING)
        self.assertEqual(self.state(first_submitted_on=DUE), DELIVERED_ON_TIME)
        self.assertEqual(self.state(first_submitted_on=TODAY), DELIVERED_LATE)
        self.assertEqual(self.state(waived=True, first_submitted_on=DUE), WAIVED)
        self.assertEqual(self.state(voided=True, waived=True), VOID)

    def test_the_followup_direction(self) -> None:
        """Lo que entregamos se sigue como lo que debemos (una entrante) y al revés (⚑D18)."""
        self.assertEqual(as_followup_direction(OUTBOUND), INBOUND)
        self.assertEqual(as_followup_direction(INBOUND), OUTBOUND)


class MonthTests(SimpleTestCase):
    def test_add_months(self) -> None:
        self.assertEqual(add_months(date(2027, 1, 31), 1), date(2027, 2, 28))
        self.assertEqual(add_months(date(2027, 11, 15), 3, LAST_DAY), date(2028, 2, 29))
        self.assertEqual(add_months(date(2027, 1, 5), 24), date(2029, 1, 5))

    def test_days_29_to_31_and_the_leap_year(self) -> None:
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 1, 31), count=4),
            [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)],
        )
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 11, 1), count=4, day_of_month=LAST_DAY),
            [date(2027, 11, 30), date(2027, 12, 31), date(2028, 1, 31), date(2028, 2, 29)],
        )
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2026, 12, 29), count=3),
            [date(2026, 12, 29), date(2027, 1, 29), date(2027, 2, 28)],
        )
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 12, 30), count=3),
            [date(2027, 12, 30), date(2028, 1, 30), date(2028, 2, 29)],
        )

    def test_a_day_before_the_start_goes_to_the_next_month(self) -> None:
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 1, 20), count=2, day_of_month=5),
            [date(2027, 2, 5), date(2027, 3, 5)],
        )


class BusinessDayTests(SimpleTestCase):
    ONE = {"frequency": MONTHLY, "count": 1}

    def test_next_and_previous_working_day(self) -> None:
        # Para «anterior», la primera entrega es el día 1 y la regla cae en el festivo: así la
        # fecha corrida no queda antes de la primera (revisión de C4b, M1).
        for start, day, adjust, expected in (
            (date(2027, 3, 22), None, NEXT, date(2027, 3, 23)),  # San José, lunes
            (date(2027, 3, 1), 22, PREVIOUS, date(2027, 3, 19)),
            (date(2027, 5, 1), None, NEXT, date(2027, 5, 3)),  # sábado y festivo
            (date(2027, 4, 1), 1, PREVIOUS, date(2027, 4, 30)),  # el 1 de mayo
            (date(2026, 12, 1), 1, PREVIOUS, date(2026, 12, 31)),  # cruza el año
            (date(2027, 3, 25), None, NEXT, date(2027, 3, 29)),  # Jueves Santo a lunes
        ):
            with self.subTest(start=start, adjust=adjust):
                found = dates(start_on=start, day_of_month=day, adjust=adjust, frequency=MONTHLY,
                              count=2 if day == 1 else 1)  # fmt: skip
                self.assertEqual(found[-1], expected)

    def test_the_adjusted_date_stays_in_the_range(self) -> None:
        """Revisión de C4b, M1: al anterior quedaría antes de la primera entrega, o al siguiente
        pasaría de «Hasta»: se corre al otro lado."""
        # El 1/1/2027 es festivo: al anterior sería el 31/12/2026; queda el lunes 4.
        self.assertEqual(dates(frequency=MONTHLY, start_on=date(2027, 1, 1), count=1,
                               adjust=PREVIOUS), [date(2027, 1, 4)])  # fmt: skip
        # El 1/5/2027 es sábado y festivo y «Hasta» es ese día: al siguiente pasaría; queda el 30/4.
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 4, 1), day_of_month=1,
                  end_on=date(2027, 5, 1), adjust=NEXT),
            [date(2027, 4, 1), date(2027, 4, 30)],
        )  # fmt: skip

    def test_two_dates_on_the_same_working_day_are_one(self) -> None:
        # Del 9 al 11 de enero de 2027: sábado, domingo y Reyes (lunes).
        self.assertEqual(
            dates(frequency=EVERY_N_DAYS, start_on=date(2027, 1, 4), count=7, adjust=NEXT),
            [date(2027, 1, d) for d in (4, 5, 6, 7, 8, 12)],
        )

    def test_weekly_on_a_weekday(self) -> None:
        self.assertEqual(
            dates(frequency=WEEKLY, start_on=date(2027, 1, 6), weekday=0, count=2),
            [date(2027, 1, 11), date(2027, 1, 18)],
        )
        self.assertEqual(
            dates(frequency=WEEKLY, start_on=date(2027, 1, 6), weekday=0, count=2, adjust=NEXT),
            [date(2027, 1, 12), date(2027, 1, 18)],
        )


class CapTests(SimpleTestCase):
    def test_sixty_occurrences(self) -> None:
        found = series_dates(
            SeriesRule(WEEKLY, 1, date(2027, 1, 4), end_on=date(2030, 1, 1), adjust=NO_ADJUST)
        )
        self.assertEqual((len(found.dates), found.capped, found.dates[-1]),
                         (60, True, date(2028, 2, 21)))  # fmt: skip
        exact = series_dates(SeriesRule(WEEKLY, 1, date(2027, 1, 4), count=60, adjust=NO_ADJUST))
        self.assertEqual((len(exact.dates), exact.capped), (60, False))

    def test_twenty_four_months(self) -> None:
        found = series_dates(
            SeriesRule(MONTHLY, 1, date(2027, 1, 5), end_on=date(2030, 12, 31), adjust=NO_ADJUST)
        )
        self.assertEqual(
            (len(found.dates), found.capped, found.dates[-1], found.horizon),
            (24, True, date(2028, 12, 5), date(2029, 1, 5)),
        )
        every = series_dates(
            SeriesRule(EVERY_N_DAYS, 30, date(2027, 1, 1), end_on=date(2029, 6, 30),
                       adjust=NO_ADJUST)
        )  # fmt: skip
        self.assertEqual((len(every.dates), every.capped), (25, True))
        exact = series_dates(
            SeriesRule(MONTHLY, 1, date(2027, 1, 5), end_on=date(2028, 12, 5), adjust=NO_ADJUST)
        )
        self.assertEqual((len(exact.dates), exact.capped), (24, False))


class RuleErrorTests(SimpleTestCase):
    def test_rejects(self) -> None:
        start = date(2027, 1, 1)
        for rule in (
            SeriesRule(MONTHLY, 1, start),  # ni fin ni número
            SeriesRule(MONTHLY, 1, start, end_on=date(2027, 2, 1), count=2),  # las dos
            SeriesRule(MONTHLY, 13, start, count=2),
            SeriesRule(EVERY_N_DAYS, 366, start, count=2),
            SeriesRule(WEEKLY, 1, start, count=2, day_of_month=3),
            SeriesRule(MONTHLY, 1, start, count=2, weekday=1),
            SeriesRule(MONTHLY, 1, start, count=61),
            SeriesRule(MONTHLY, 1, start, end_on=date(2026, 12, 1)),
            SeriesRule("yearly", 1, start, count=2),
            SeriesRule(MONTHLY, 1, start, count=2, adjust="raro"),
        ):
            with self.subTest(rule=rule):
                self.assertTrue(rule_errors(rule))

    def test_accepts(self) -> None:
        self.assertEqual(rule_errors(SeriesRule(EVERY_N_DAYS, 365, date(2027, 1, 1), count=2)), [])
        self.assertEqual(
            rule_errors(SeriesRule(MONTHLY, 12, date(2027, 1, 1), count=2, day_of_month=LAST_DAY)),
            [],
        )
