"""Guardia de fechas del libro de costos (costos, pieza 7a, spec 2.3).

Todo camino que crea o aprueba un movimiento **aprobado** del libro llama a `effective_date` o
a `stamp_entries` dentro de su `transaction.atomic`, con la fila del proyecto ya bloqueada
(`materials.common.lock_project`): así un cierre y una aprobación se serializan y lo aprobado
después de un cierre nunca cae en el mes cerrado. Un borrador conserva su fecha: se corre al
aprobarse.

`LEDGER_WRITERS` y `DRAFT_WRITERS` son el registro de caminos que escriben en el libro; la prueba
`closing/tests/test_writer_registry.py` recorre el código y falla si aparece uno nuevo sin
registrar (⚑D32).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from django.db import transaction

from suno.core.context import RequestContext
from suno.core.models import CostEntry, PeriodClose, PeriodStatus, Project
from suno.core.scoping import scoped_qs

from .months import label, month_start, shift

#: Funciones que escriben movimientos aprobados: todas llaman a la guardia.
LEDGER_WRITERS = frozenset(
    {
        "suno.costs.services.approve",
        "suno.costs.services.reverse",
        "suno.contracts.certificates.post_to_ledger",
        "suno.contracts.certificates.void_certificate",
        "suno.materials.common.reverse_entries",
        "suno.materials.purchases._post_direct",
        "suno.materials.cuts._post",
        "suno.materials.adjustments._post_shortage",
        "suno.labor.approval._post",
    }
)
#: Funciones que solo escriben borradores: la guardia actúa cuando se aprueban.
DRAFT_WRITERS = frozenset({"suno.costs.services.create_draft", "suno.costs.importer.apply"})
#: Los nombres que cuentan como "llama a la guardia" en la prueba del registro.
GUARD_CALLS = frozenset({"effective_date", "stamp_entries"})


def _in_transaction() -> bool:
    return transaction.get_connection().in_atomic_block


def _require_transaction() -> None:
    if not _in_transaction():
        raise RuntimeError(
            "La guardia de fechas va dentro de transaction.atomic, con el proyecto bloqueado."
        )


def closed_months(ctx: RequestContext, project: Project, *, since: date) -> frozenset[date]:
    """Los meses cerrados de la obra desde el mes de `since` (los anteriores no importan)."""
    return frozenset(
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED, month__gte=month_start(since))
        .values_list("month", flat=True)
    )


def effective_date(ctx: RequestContext, project: Project, day: date) -> tuple[date, date | None]:
    """`(incurred_on, document_date)` para un movimiento con fecha `day` (⚑D4)."""
    _require_transaction()
    return shift(day, closed_months(ctx, project, since=day))


def stamp_entries(ctx: RequestContext, project: Project, entries: Sequence[CostEntry]) -> int:
    """Corre en su sitio `incurred_on` y llena `document_date` de movimientos sin guardar o por
    aprobar, con una sola consulta. Idempotente: parte de la fecha original si ya la tiene.
    Devuelve cuántos quedaron tardíos."""
    if not entries:
        return 0
    _require_transaction()
    originals = [entry.document_date or entry.incurred_on for entry in entries]
    closed = closed_months(ctx, project, since=min(originals))
    late = 0
    for entry, day in zip(entries, originals, strict=True):
        entry.incurred_on, entry.document_date = shift(day, closed)
        late += entry.document_date is not None
    return late


def late_notice(ctx: RequestContext, project: Project, day: date | None) -> str:
    """El aviso de la spec 3.3, para mostrar antes de aprobar; vacío si el mes está abierto.
    Solo lectura: no exige transacción (lo que vale es la guardia al aprobar)."""
    if day is None:
        return ""
    applied, original = shift(day, closed_months(ctx, project, since=day))
    if original is None:
        return ""
    return (
        f"El mes {label(month_start(original))} está cerrado; este movimiento quedará con "
        f"fecha {applied:%d/%m/%Y}."
    )


def closed_labels(ctx: RequestContext, project: Project) -> list[str]:
    """Los meses cerrados de la obra (`Mar-2026`), para el formulario del libro (⚑D18)."""
    return [
        label(month)
        for month in scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED)
        .order_by("month")
        .values_list("month", flat=True)
    ]
