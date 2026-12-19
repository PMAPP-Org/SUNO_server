"""Piezas compartidas de los servicios de correspondencia."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence

from django.db.models import Model, Q, QuerySet
from django.db.models.functions import MD5

from .deadlines import DAY_KINDS, MAX_TERM_DAYS

__all__ = [
    "MIN_REASON",
    "REPEATED_ID",
    "CorrespondenceRejected",
    "clean_reason",
    "message_md5",
    "term_errors",
    "with_message_ids",
]


#: Motivo mínimo del cierre sin respuesta (spec 1.3) y de la anulación (⚑D14).
MIN_REASON = 10
MAX_REASON = 500
#: Nota de un correo con el `Message-ID` de otro distinto (#182).
REPEATED_ID = (
    "Trae el mismo identificador que otro correo ya recibido; revisa si hay que radicarlo."
)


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


def message_md5(message_id: str) -> str:
    """El MD5 de un `Message-ID`, igual que `MD5(message_id)` de PostgreSQL (UTF-8)."""
    return hashlib.md5(message_id.encode(), usedforsecurity=False).hexdigest()


def with_message_ids[M: Model](queryset: QuerySet[M], message_ids: Iterable[str]) -> QuerySet[M]:
    """Las filas con alguno de esos `Message-ID` (nunca el vacío), buscadas por su MD5: es lo
    que indexan `communication` y `mail_message` (#185). Luego el valor exacto, por si dos
    identificadores compartieran MD5."""
    wanted = sorted({value for value in message_ids if value})
    return (
        queryset.alias(message_md5=MD5("message_id"))
        .filter(~Q(message_id=""), message_md5__in=[message_md5(v) for v in wanted])
        .filter(message_id__in=wanted)
    )
