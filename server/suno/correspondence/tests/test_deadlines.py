"""Correspondencia C1, spec 2.2 y 2.3: fecha límite en días hábiles y calendario, y qué plazo
aplica (entidad, obra, tipo)."""

from __future__ import annotations

from datetime import date, timedelta

from django.test import SimpleTestCase

from suno.correspondence.deadlines import (
    BUSINESS,
    CALENDAR,
    Level,
    business_days_back,
    business_days_between,
    doubled_due_date,
    due_date,
    pick_term,
    term_text,
)

FRIDAY = date(2026, 3, 20)  # el lunes 23 es San José; el 2 y el 3 de abril, Semana Santa


class DueDateTests(SimpleTestCase):
    def test_business_days_skip_weekends_and_holy_week(self) -> None:
        self.assertEqual(due_date(FRIDAY, 10, BUSINESS), date(2026, 4, 8))
        self.assertEqual(due_date(FRIDAY, 15, BUSINESS), date(2026, 4, 15))
        self.assertEqual(due_date(FRIDAY, 1, BUSINESS), date(2026, 3, 24))  # el 23 es festivo

    def test_business_days_across_the_new_year(self) -> None:
        # 31/12/2026 jueves = 1; 01/01/2027 festivo; 04/01 = 2; 05/01 = 3.
        self.assertEqual(due_date(date(2026, 12, 30), 3, BUSINESS), date(2027, 1, 5))

    def test_calendar_days_on_a_working_day(self) -> None:
        self.assertEqual(due_date(FRIDAY, 5, CALENDAR), date(2026, 3, 25))

    def test_calendar_days_on_a_holiday_move_to_the_next_working_day(self) -> None:
        """Art. 62 de la Ley 4 de 1913: el 02/04 es Jueves Santo; 03/04, festivo; fin de
        semana; vence el lunes 06/04."""
        self.assertEqual(due_date(date(2026, 3, 23), 10, CALENDAR), date(2026, 4, 6))

    def test_calendar_days_on_a_weekend_and_a_holiday_monday(self) -> None:
        self.assertEqual(due_date(FRIDAY, 1, CALENDAR), date(2026, 3, 24))

    def test_limits(self) -> None:
        for days in (0, 121):
            with self.subTest(days=days), self.assertRaises(ValueError):
                due_date(FRIDAY, days, BUSINESS)
        with self.assertRaises(ValueError):
            due_date(FRIDAY, 5, "weeks")

    def test_business_days_between(self) -> None:
        self.assertEqual(business_days_between(FRIDAY, date(2026, 4, 8)), 10)
        self.assertEqual(business_days_between(FRIDAY, FRIDAY), 0)
        self.assertEqual(business_days_between(date(2026, 4, 8), FRIDAY), -10)


ORG = Level(requires_response=True, days=10, kind=BUSINESS)
INFORMATIVE = Level(requires_response=False, days=None, kind=BUSINESS)


class PickTermTests(SimpleTestCase):
    def test_the_type_when_nothing_else(self) -> None:
        term = pick_term(organization=ORG, project=None, entity=None)
        self.assertEqual((term.requires_response, term.days, term.kind), (True, 10, BUSINESS))
        self.assertEqual(term.label, "10 días hábiles — plazo de la organización")

    def test_the_project_wins_over_the_type(self) -> None:
        project = Level(requires_response=True, days=7, kind=CALENDAR)
        term = pick_term(organization=ORG, project=project, entity=None)
        self.assertEqual((term.days, term.kind, term.source), (7, CALENDAR, "plazo de la obra"))

    def test_the_entity_wins_over_the_project(self) -> None:
        term = pick_term(
            organization=ORG,
            project=Level(True, 7, CALENDAR),
            entity=Level(True, 5, CALENDAR),
            entity_name="Interventoría XYZ",
        )
        self.assertEqual(term.label, "5 días calendario — plazo de la entidad Interventoría XYZ")

    def test_the_project_can_turn_off_the_response(self) -> None:
        term = pick_term(organization=ORG, project=INFORMATIVE, entity=Level(True, 5, CALENDAR))
        self.assertFalse(term.requires_response)
        self.assertIsNone(term.due(FRIDAY))

    def test_an_entity_term_never_turns_on_the_response(self) -> None:
        term = pick_term(organization=INFORMATIVE, project=None, entity=Level(True, 5, CALENDAR))
        self.assertFalse(term.requires_response)

    def test_requires_response_without_days_leaves_the_date_empty(self) -> None:
        term = pick_term(organization=Level(True, None, BUSINESS), project=None, entity=None)
        self.assertTrue(term.requires_response)
        self.assertIsNone(term.days)
        self.assertIsNone(term.due(FRIDAY))
        self.assertIn("escribe la fecha límite", term.label)

    def test_project_without_days_falls_back_to_the_type(self) -> None:
        term = pick_term(organization=ORG, project=Level(True, None, BUSINESS), entity=None)
        self.assertEqual((term.days, term.source), (10, "plazo de la organización"))

    def test_due(self) -> None:
        term = pick_term(organization=ORG, project=None, entity=None)
        self.assertEqual(term.due(FRIDAY), date(2026, 4, 8))


class TermTextTests(SimpleTestCase):
    def test_words(self) -> None:
        self.assertEqual(term_text(True, 10, BUSINESS), "10 días hábiles")
        self.assertEqual(term_text(True, 1, CALENDAR), "1 día calendario")
        self.assertEqual(term_text(True, None, BUSINESS), "Sin plazo")
        self.assertEqual(term_text(False, None, None), "No requiere respuesta")


class FollowupCutoffTests(SimpleTestCase):
    """C4a, ⚑D7: "N o más días hábiles de atraso" equivale a "fecha límite <= corte"."""

    def test_known_cutoffs(self) -> None:
        today = date(2026, 3, 20)  # viernes; el 23/03 es festivo
        self.assertEqual(business_days_back(today, 1), date(2026, 3, 19))
        self.assertEqual(business_days_back(today, 3), date(2026, 3, 17))
        self.assertEqual(business_days_back(today, 30), date(2026, 2, 8))
        # Un lunes: el viernes anterior lleva 1 día hábil de atraso.
        self.assertEqual(business_days_back(date(2026, 3, 30), 1), date(2026, 3, 29))

    def test_matches_business_days_between_for_every_date(self) -> None:
        for today in (date(2026, 3, 20), date(2026, 3, 22), date(2026, 1, 5)):
            for days in (1, 3, 10, 30, 120):
                cut = business_days_back(today, days)
                for back in range(0, 260):
                    due = today - timedelta(days=back)
                    with self.subTest(today=today, days=days, due=due):
                        late = business_days_between(due, today)
                        self.assertEqual(late >= days, due <= cut)

    def test_rejects_out_of_range(self) -> None:
        with self.assertRaises(ValueError):
            business_days_back(date(2026, 3, 20), 0)


class DoubledDueDateTests(SimpleTestCase):
    """C4a, ⚑D15: el doble del plazo, con el mismo tipo de día, también por encima de 120."""

    def test_same_as_due_date_when_it_fits(self) -> None:
        start = date(2026, 3, 20)
        self.assertEqual(doubled_due_date(start, 15, "business"), due_date(start, 30, "business"))
        self.assertEqual(doubled_due_date(start, 10, "calendar"), due_date(start, 20, "calendar"))

    def test_beyond_120_days(self) -> None:
        start = date(2026, 3, 20)
        found = doubled_due_date(start, 90, "business")
        self.assertEqual(business_days_between(start, found), 180)
        found = doubled_due_date(start, 120, "calendar")
        self.assertGreaterEqual(found, start + timedelta(days=240))

    def test_calendar_moves_to_a_working_day(self) -> None:
        # 14/03 + 20 días = 03/04, Viernes Santo: pasa al lunes 06/04.
        self.assertEqual(doubled_due_date(date(2026, 3, 14), 10, "calendar"), date(2026, 4, 6))
