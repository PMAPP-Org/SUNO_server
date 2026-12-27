"""Correspondencia C4a, spec 1.3, 3.2 y 3.4: configuración, cortes, secciones y semáforo
(puro)."""

from __future__ import annotations

import uuid
from datetime import date

from django.test import SimpleTestCase

from suno.correspondence.followup_rules import (
    ESCALATED,
    EVERYWHERE,
    NOWHERE,
    OVERDUE_MINE,
    OWED,
    SOON_MINE,
    TODAY_MINE,
    UNASSIGNED,
    Audience,
    FollowupSettings,
    Reach,
    cutoffs,
    followup_signal,
    is_stale,
    section_of,
    settings_errors,
)
from suno.correspondence.states import ANSWERED_ON_TIME, OVERDUE, PENDING

TODAY = date(2026, 3, 20)
ME = uuid.uuid4()
OTHER = uuid.uuid4()
CUT = cutoffs(TODAY, FollowupSettings())
MANAGER = Audience(user_id=ME, unassigned=EVERYWHERE, escalated=EVERYWHERE)
CONTRIBUTOR = Audience(user_id=ME, unassigned=EVERYWHERE, escalated=NOWHERE)
VIEWER = Audience(user_id=ME, unassigned=NOWHERE, escalated=NOWHERE)


def state_for(due: date) -> str:
    return OVERDUE if due < TODAY else PENDING


def section(due: date, *, assignee: uuid.UUID | None, audience: Audience = MANAGER,
            direction: str = "IN") -> str | None:  # fmt: skip
    return section_of(
        direction=direction, state=state_for(due), due=due, assignee_id=assignee,
        audience=audience, cut=CUT,
    )  # fmt: skip


class SettingsTests(SimpleTestCase):
    def test_defaults_are_valid(self) -> None:
        self.assertEqual(settings_errors(FollowupSettings()), [])
        self.assertEqual(
            (FollowupSettings().lead_business_days, FollowupSettings().escalate_after_business_days,
             FollowupSettings().stale_after_business_days),
            (3, 3, 30),
        )  # fmt: skip

    def test_ranges(self) -> None:
        self.assertTrue(settings_errors(FollowupSettings(lead_business_days=0)))
        self.assertTrue(settings_errors(FollowupSettings(lead_business_days=16)))
        self.assertTrue(settings_errors(FollowupSettings(escalate_after_business_days=31)))
        self.assertTrue(settings_errors(FollowupSettings(stale_after_business_days=9)))
        self.assertTrue(settings_errors(FollowupSettings(stale_after_business_days=121)))
        self.assertTrue(
            settings_errors(FollowupSettings(escalate_after_business_days=20,
                                             stale_after_business_days=20))
        )  # fmt: skip


class CutoffTests(SimpleTestCase):
    def test_default_cutoffs(self) -> None:
        self.assertEqual(CUT.soon_until, date(2026, 3, 26))
        self.assertEqual(CUT.escalate_until, date(2026, 3, 17))
        self.assertEqual(CUT.stale_until, date(2026, 2, 8))


class SectionTests(SimpleTestCase):
    def test_mine(self) -> None:
        self.assertEqual(section(date(2026, 3, 19), assignee=ME), OVERDUE_MINE)
        self.assertEqual(section(TODAY, assignee=ME), TODAY_MINE)
        self.assertEqual(section(date(2026, 3, 24), assignee=ME), SOON_MINE)
        self.assertEqual(section(date(2026, 3, 26), assignee=ME), SOON_MINE)  # último día
        self.assertIsNone(section(date(2026, 3, 27), assignee=ME))

    def test_unassigned(self) -> None:
        self.assertEqual(section(date(2026, 3, 2), assignee=None), UNASSIGNED)
        self.assertEqual(section(date(2026, 3, 26), assignee=None), UNASSIGNED)
        self.assertIsNone(section(date(2026, 3, 27), assignee=None))
        self.assertEqual(section(TODAY, assignee=None, audience=CONTRIBUTOR), UNASSIGNED)
        self.assertIsNone(section(TODAY, assignee=None, audience=VIEWER))

    def test_escalated_from_the_exact_day(self) -> None:
        self.assertEqual(section(date(2026, 3, 17), assignee=OTHER), ESCALATED)
        self.assertIsNone(section(date(2026, 3, 18), assignee=OTHER))
        self.assertIsNone(section(date(2026, 3, 17), assignee=OTHER, audience=CONTRIBUTOR))

    def test_owed(self) -> None:
        self.assertEqual(section(date(2026, 3, 19), assignee=ME, direction="OUT"), OWED)
        self.assertIsNone(section(TODAY, assignee=ME, direction="OUT"))  # aún no vence
        self.assertEqual(section(date(2026, 3, 19), assignee=None, direction="OUT"), OWED)
        self.assertIsNone(
            section(date(2026, 3, 19), assignee=None, direction="OUT", audience=CONTRIBUTOR)
        )
        self.assertIsNone(section(date(2026, 3, 19), assignee=OTHER, direction="OUT"))

    def test_closed_states_have_no_section(self) -> None:
        self.assertIsNone(
            section_of(direction="IN", state=ANSWERED_ON_TIME, due=TODAY, assignee_id=ME,
                       audience=MANAGER, cut=CUT)
        )  # fmt: skip

    def test_stale_from_the_exact_day(self) -> None:
        self.assertTrue(is_stale(OVERDUE, date(2026, 2, 8), CUT))
        self.assertFalse(is_stale(OVERDUE, date(2026, 2, 9), CUT))
        self.assertFalse(is_stale(PENDING, date(2026, 2, 8), CUT))


class ProjectRoleTests(SimpleTestCase):
    """⚑D29 (#222): Gestor en la obra A y Colaborador en la B."""

    A, B = uuid.uuid4(), uuid.uuid4()
    MIXED = Audience(user_id=ME, unassigned=Reach(projects=frozenset({A, B})),
                     escalated=Reach(projects=frozenset({A})))  # fmt: skip

    def place(self, project: uuid.UUID, due: date, assignee: uuid.UUID | None,
              direction: str = "IN") -> str | None:  # fmt: skip
        return section_of(
            direction=direction, state=state_for(due), due=due, assignee_id=assignee,
            audience=self.MIXED, cut=CUT, project_id=project,
        )  # fmt: skip

    def test_escalated_and_owed_only_where_manager(self) -> None:
        late = date(2026, 3, 16)
        self.assertEqual(self.place(self.A, late, OTHER), ESCALATED)
        self.assertIsNone(self.place(self.B, late, OTHER))
        self.assertEqual(self.place(self.A, late, None, "OUT"), OWED)
        self.assertIsNone(self.place(self.B, late, None, "OUT"))
        self.assertEqual(self.place(self.B, late, ME, "OUT"), OWED)

    def test_unassigned_where_it_can_take(self) -> None:
        self.assertEqual(self.place(self.B, TODAY, None), UNASSIGNED)
        self.assertIsNone(self.place(uuid.uuid4(), TODAY, None))


class SignalTests(SimpleTestCase):
    def test_table(self) -> None:
        settings = FollowupSettings()
        cases = [
            (OVERDUE, date(2026, 3, 16), TODAY, "overdue", "Vencida hace 4 días hábiles"),
            (OVERDUE, date(2026, 3, 19), TODAY, "overdue", "Vencida hace 1 día hábil"),
            (PENDING, TODAY, TODAY, "today", "Vence hoy"),
            (PENDING, date(2026, 3, 24), TODAY, "soon", "Vence en 1 día hábil"),  # 23 festivo
            (PENDING, date(2026, 3, 26), TODAY, "soon", "Vence en 3 días hábiles"),
            (PENDING, date(2026, 3, 27), TODAY, "ok", "Vence el 27/03/2026"),
            # ⚑D19: sábado y domingo.
            (OVERDUE, date(2026, 3, 21), date(2026, 3, 22), "overdue", "Venció el 21/03/2026"),
            (PENDING, date(2026, 3, 22), date(2026, 3, 21), "soon", "Vence el 22/03/2026"),
            # Un año mal escrito (0026) no tumba la página: no se cuentan los días hábiles.
            (OVERDUE, date(1990, 3, 20), TODAY, "overdue", "Venció el 20/03/1990"),
        ]
        for state, due, today, code, text in cases:
            with self.subTest(due=due, today=today):
                found = followup_signal(state, due, today, settings)
                assert found is not None
                self.assertEqual((found.code, found.text), (code, text))

    def test_a_year_typed_wrong_does_not_break_the_page(self) -> None:
        found = followup_signal(OVERDUE, date(26, 3, 20), TODAY, FollowupSettings())
        assert found is not None
        self.assertEqual(found.code, "overdue")
        self.assertIn("Venció el 20/03/", found.text)

    def test_no_signal_when_closed_or_without_date(self) -> None:
        self.assertIsNone(followup_signal(ANSWERED_ON_TIME, TODAY, TODAY, FollowupSettings()))
        self.assertIsNone(followup_signal(PENDING, None, TODAY, FollowupSettings()))


class MasculineSignalTests(SimpleTestCase):
    """C4b, ⚑D24: un entregable está "vencido"; el resto del texto no cambia."""

    def text(self, state: str, due: date, *, masculine: bool) -> str:
        found = followup_signal(state, due, TODAY, FollowupSettings(), masculine=masculine)
        return found.text if found else ""

    def test_overdue_in_masculine(self) -> None:
        late = date(2026, 3, 19)
        self.assertEqual(self.text(OVERDUE, late, masculine=True), "Vencido hace 1 día hábil")
        self.assertEqual(self.text(OVERDUE, late, masculine=False), "Vencida hace 1 día hábil")
        self.assertEqual(self.text(PENDING, TODAY, masculine=True), "Vence hoy")
