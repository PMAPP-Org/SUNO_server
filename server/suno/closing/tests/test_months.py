"""Meses del cierre y corrimiento de fechas (spec 2.3). Puro."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from suno.closing import months

JAN, FEB, MAR, APR = (date(2026, m, 1) for m in (1, 2, 3, 4))


class MonthTests(SimpleTestCase):
    def test_start_end_and_add(self) -> None:
        self.assertEqual(months.month_start(date(2026, 2, 17)), FEB)
        self.assertEqual(months.month_end(FEB), date(2026, 2, 28))
        self.assertEqual(months.month_end(date(2024, 2, 10)), date(2024, 2, 29))
        self.assertEqual(months.add_months(date(2025, 12, 1), 1), JAN)
        self.assertEqual(months.add_months(JAN, -1), date(2025, 12, 1))

    def test_between_includes_both_ends(self) -> None:
        self.assertEqual(
            months.months_between(date(2026, 1, 20), date(2026, 3, 2)), [JAN, FEB, MAR]
        )
        self.assertEqual(months.months_between(MAR, JAN), [])

    def test_slug_round_trip(self) -> None:
        self.assertEqual(months.slug(MAR), "2026-03")
        self.assertEqual(months.parse_slug("2026-03"), MAR)
        # "\n" al final: `$` lo aceptaría; dígitos Unicode: `\d` sin ASCII los aceptaría.
        unicode_digits = "٢٠٢٦-٠٣"  # 2026-03 en arábigo-índicos
        for bad in (
            "2026-3",
            "2026-13",
            "abcd-ef",
            "",
            "2026-03-01",
            "0000-01",
            "2026-03\n",
            unicode_digits,
            "２０２６-０３",  # 2026-03 con dígitos de ancho completo
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(months.parse_slug(bad))

    def test_label_is_the_one_of_the_control(self) -> None:
        self.assertEqual(months.label(MAR), "Mar-2026")


class ShiftTests(SimpleTestCase):
    def test_an_open_month_keeps_the_date(self) -> None:
        self.assertEqual(months.shift(date(2026, 3, 20), {FEB}), (date(2026, 3, 20), None))

    def test_a_closed_month_moves_to_the_first_day_of_the_first_open_month_after(self) -> None:
        day = date(2026, 1, 20)
        self.assertEqual(months.shift(day, {JAN}), (FEB, day))
        self.assertEqual(months.shift(day, {JAN, FEB, MAR}), (APR, day))

    def test_only_later_months_are_searched(self) -> None:
        self.assertEqual(months.shift(date(2026, 2, 3), {FEB}), (MAR, date(2026, 2, 3)))
