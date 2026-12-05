"""Guardia de fechas del libro de costos (costos, pieza 7a, spec 2.3).

Todo camino que crea o aprueba un movimiento **aprobado** del libro llama a `effective_date` o
a `stamp_entries` dentro de su `transaction.atomic`. La guardia misma bloquea la fila del proyecto
(`materials.common.lock_project`) antes de leer los meses cerrados: así un cierre y una aprobación
se serializan y lo aprobado después de un cierre nunca cae en un mes cerrado, sin depender de que
cada camino lo haya hecho. El bloqueo es idempotente: un segundo `SELECT ... FOR NO KEY UPDATE` de
la misma fila en la misma transacción no espera. Los caminos igual bloquean el proyecto al empezar,
antes que sus documentos, para respetar el orden de ADR-0035 (proyecto -> documento).

Cuenta como cerrado todo mes en o antes del último mes cerrado de la obra (spec 2.3). Un borrador
conserva su fecha: se corre al aprobarse.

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

from .months import add_months, label, month_start, shift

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


def _lock(ctx: RequestContext, project: Project) -> None:
    # Import local: `materials.common` importa este módulo (ciclo de importación).
    from suno.materials.common import lock_project

    lock_project(ctx, project)


def last_closed_month(ctx: RequestContext, project: Project) -> date | None:
    """El último mes cerrado de la obra; `None` si no hay. La guardia solo necesita este: todo
    mes en o antes de él cuenta como cerrado."""
    return (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED)
        .order_by("-month")
        .values_list("month", flat=True)
        .first()
    )


def effective_date(ctx: RequestContext, project: Project, day: date) -> tuple[date, date | None]:
    """`(incurred_on, document_date)` para un movimiento con fecha `day` (⚑D4)."""
    _require_transaction()
    _lock(ctx, project)
    return shift(day, last_closed_month(ctx, project))


def stamp_entries(ctx: RequestContext, project: Project, entries: Sequence[CostEntry]) -> int:
    """Corre en su sitio `incurred_on` y llena `document_date` de movimientos sin guardar o por
    aprobar, con una sola consulta (más la del bloqueo). Idempotente: parte de la fecha original
    si ya la tiene. Devuelve cuántos quedaron tardíos."""
    _require_transaction()
    if not entries:
        return 0
    _lock(ctx, project)
    last_closed = last_closed_month(ctx, project)
    late = 0
    for entry in entries:
        day = entry.document_date or entry.incurred_on
        entry.incurred_on, entry.document_date = shift(day, last_closed)
        late += entry.document_date is not None
    return late


def late_notice(ctx: RequestContext, project: Project, day: date | None) -> str:
    """El aviso de la spec 3.3, para mostrar antes de aprobar; vacío si el mes está abierto.
    Solo lectura: no exige transacción (lo que vale es la guardia al aprobar)."""
    if day is None:
        return ""
    applied, original = shift(day, last_closed_month(ctx, project))
    if original is None:
        return ""
    return (
        f"El mes {label(month_start(original))} está cerrado; este movimiento quedará con "
        f"fecha {applied:%d/%m/%Y}."
    )


def closed_notice(ctx: RequestContext, project: Project) -> str:
    """La nota del formulario del libro (⚑D18); vacía si la obra no ha cerrado meses."""
    last = last_closed_month(ctx, project)
    if last is None:
        return ""
    return (
        f"Meses cerrados hasta {label(last)}. Al aprobar, un gasto con fecha de {label(last)} o "
        f"anterior queda con fecha {add_months(last, 1):%d/%m/%Y}."
    )
