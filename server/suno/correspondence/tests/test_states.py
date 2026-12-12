"""Correspondencia C1, spec 1.4: el estado se deriva, no se guarda."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.test import SimpleTestCase

from suno.correspondence import states
from suno.correspondence.states import derive_state, obligation

TODAY = date(2026, 3, 20)
DUE = date(2026, 3, 18)


def state(**overrides: Any) -> str:
    values: dict[str, Any] = {
        "voided": False,
        "requires_response": True,
        "due": DUE,
        "first_response_on": None,
        "closed": False,
        "today": TODAY,
    }
    values.update(overrides)
    return derive_state(**values)


class DeriveStateTests(SimpleTestCase):
    def test_each_state(self) -> None:
        cases: dict[str, dict[str, Any]] = {
            states.VOID: {"voided": True, "first_response_on": DUE},
            states.NO_RESPONSE_NEEDED: {"requires_response": False, "due": None},
            states.ANSWERED_ON_TIME: {"first_response_on": DUE},
            states.ANSWERED_LATE: {"first_response_on": date(2026, 3, 19)},
            states.CLOSED: {"closed": True},
            states.OVERDUE: {},
            states.PENDING: {"due": TODAY},  # vence hoy: todavía no está vencida
        }
        for expected, overrides in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(state(**overrides), expected)

    def test_an_answer_after_a_manual_close_wins(self) -> None:
        """La respuesta que llega a una cerrada a mano: queda respondida (el cierre sigue en el
        historial)."""
        self.assertEqual(
            state(closed=True, first_response_on=date(2026, 3, 19)), states.ANSWERED_LATE
        )

    def test_closed_is_not_overdue(self) -> None:
        self.assertEqual(state(closed=True, due=date(2026, 1, 1)), states.CLOSED)

    def test_labels_cover_every_state(self) -> None:
        self.assertEqual(set(states.STATE_LABELS), set(states.STATES))
        self.assertEqual(states.STATE_LABELS[states.NO_RESPONSE_NEEDED], "Informativa")

    def test_obligation(self) -> None:
        self.assertEqual(obligation("IN"), states.OWE)  # lo que debemos
        self.assertEqual(obligation("OUT"), states.OWED)  # lo que nos deben
