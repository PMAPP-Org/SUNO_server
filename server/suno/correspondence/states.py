"""Estado derivado de una comunicación (correspondencia C1, spec 1.4). Puro.

`queries.with_state` calcula lo mismo en SQL para filtrar y contar; `test_queries` comprueba que
ambos coinciden. El orden de las reglas importa: anulada, informativa, respondida (a tiempo o
tarde), cerrada sin respuesta, vencida y pendiente.
"""

from __future__ import annotations

from datetime import date

__all__ = [
    "ANSWERED_LATE",
    "ANSWERED_ON_TIME",
    "CLOSED",
    "INBOUND",
    "NO_RESPONSE_NEEDED",
    "OBLIGATION_LABELS",
    "OPEN_STATES",
    "OUTBOUND",
    "OVERDUE",
    "OWE",
    "OWED",
    "PENDING",
    "STATES",
    "STATE_LABELS",
    "VOID",
    "derive_state",
    "obligation",
]

VOID = "void"
NO_RESPONSE_NEEDED = "no_response_needed"
ANSWERED_ON_TIME = "answered_on_time"
ANSWERED_LATE = "answered_late"
CLOSED = "closed"
OVERDUE = "overdue"
PENDING = "pending"

STATE_LABELS = {
    PENDING: "Pendiente",
    OVERDUE: "Vencida",
    ANSWERED_ON_TIME: "Respondida a tiempo",
    ANSWERED_LATE: "Respondida tarde",
    CLOSED: "Cerrada sin respuesta",
    NO_RESPONSE_NEEDED: "Informativa",
    VOID: "Anulada",
}
STATES = tuple(STATE_LABELS)
#: Las que todavía esperan respuesta: cuentan en el tablero y se pueden cerrar a mano.
OPEN_STATES = frozenset({PENDING, OVERDUE})

INBOUND = "IN"
OUTBOUND = "OUT"
#: Sentido de la obligación: una entrante que requiere respuesta es algo que debemos; una
#: saliente, algo que nos deben.
OWE = "owe"
OWED = "owed"
OBLIGATION_LABELS = {OWE: "Debemos responder", OWED: "Nos deben"}


def derive_state(
    *,
    voided: bool,
    requires_response: bool,
    due: date | None,
    first_response_on: date | None,
    closed: bool,
    today: date,
) -> str:
    """`first_response_on`: `received_on` de la primera respuesta **no anulada**."""
    if voided:
        return VOID
    if not requires_response:
        return NO_RESPONSE_NEEDED
    if first_response_on is not None:
        on_time = due is not None and first_response_on <= due
        return ANSWERED_ON_TIME if on_time else ANSWERED_LATE
    if closed:
        return CLOSED
    if due is not None and today > due:
        return OVERDUE
    return PENDING


def obligation(direction: str) -> str:
    return OWE if direction == INBOUND else OWED
