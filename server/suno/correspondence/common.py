"""Piezas compartidas de los servicios de correspondencia."""

from __future__ import annotations

from collections.abc import Sequence

from .deadlines import DAY_KINDS, MAX_TERM_DAYS

__all__ = ["MIN_REASON", "CorrespondenceRejected", "clean_reason", "term_errors"]

#: Motivo mínimo del cierre sin respuesta (spec 1.3) y de la anulación (⚑D14).
MIN_REASON = 10
MAX_REASON = 500


class CorrespondenceRejected(Exception):
    """La operación no se hace; `errors` son mensajes para el usuario."""

    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


def clean_reason(text: str, what: str) -> str:
    reason = " ".join(text.split())
    if len(reason) < MIN_REASON:
        raise CorrespondenceRejected([f"Escribe el motivo {what} (al menos {MIN_REASON} letras)."])
    if len(reason) > MAX_REASON:
        raise CorrespondenceRejected([f"El motivo {what} pasa de {MAX_REASON} caracteres."])
    return reason


def term_errors(days: int | None, kind: str | None, what: str) -> list[str]:
    """Un plazo opcional: sin días no hay nada que revisar (la clase se descarta)."""
    if days is None:
        return []
    if not 1 <= days <= MAX_TERM_DAYS:
        return [f"{what}: los días van de 1 a {MAX_TERM_DAYS}."]
    if kind not in DAY_KINDS:
        return [f"{what}: elige días hábiles o calendario."]
    return []
