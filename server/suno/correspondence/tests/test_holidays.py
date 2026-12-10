"""Correspondencia C1, spec 2.1: festivos contra los calendarios oficiales de 2025 a 2027."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from suno.correspondence.holidays import colombian_holidays, easter_sunday, next_monday

#: Calendarios oficiales (mes-día). En 2025 el Sagrado Corazón y San Pedro y San Pablo caen
#: el mismo lunes 30 de junio: 17 fechas (⚑D23).
OFFICIAL = {
    2025: [
        "01-01", "01-06", "03-24", "04-17", "04-18", "05-01", "06-02", "06-23", "06-30",
        "07-20", "08-07", "08-18", "10-13", "11-03", "11-17", "12-08", "12-25",
    ],
    2026: [
        "01-01", "01-12", "03-23", "04-02", "04-03", "05-01", "05-18", "06-08", "06-15",
        "06-29", "07-20", "08-07", "08-17", "10-12", "11-02", "11-16", "12-08", "12-25",
    ],
    2027: [
        "01-01", "01-11", "03-22", "03-25", "03-26", "05-01", "05-10", "05-31", "06-07",
        "07-05", "07-20", "08-07", "08-16", "10-18", "11-01", "11-15", "12-08", "12-25",
    ],
}  # fmt: skip


class HolidayTests(SimpleTestCase):
    def test_official_calendars(self) -> None:
        for year, expected in OFFICIAL.items():
            with self.subTest(year=year):
                found = [day.strftime("%m-%d") for day in colombian_holidays(year)]
                self.assertEqual(found, expected)

    def test_easter(self) -> None:
        self.assertEqual(easter_sunday(2025), date(2025, 4, 20))
        self.assertEqual(easter_sunday(2026), date(2026, 4, 5))
        self.assertEqual(easter_sunday(2027), date(2027, 3, 28))

    def test_two_holidays_on_the_same_monday_keep_both_names(self) -> None:
        name = colombian_holidays(2025)[date(2025, 6, 30)]
        self.assertIn("Sagrado Corazón", name)
        self.assertIn("San Pedro y San Pablo", name)

    def test_a_fixed_holiday_on_a_weekend_is_not_moved(self) -> None:
        holidays = colombian_holidays(2027)
        self.assertIn(date(2027, 5, 1), holidays)  # sábado
        self.assertNotIn(date(2027, 5, 3), holidays)

    def test_next_monday(self) -> None:
        self.assertEqual(next_monday(date(2026, 3, 19)), date(2026, 3, 23))
        self.assertEqual(next_monday(date(2026, 6, 29)), date(2026, 6, 29))  # ya es lunes
