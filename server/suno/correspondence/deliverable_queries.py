"""Consultas de los entregables (correspondencia C4b, spec 1.4 y 3).

- `with_deliverable_state` calcula en SQL el mismo estado que `deliverable_rules.derive_state`
  (lo comprueba `test_deliverable_queries`).
- `open_deliverables` es lo que todavía espera una entrega, escrito sobre columnas para usar
  `deliverable_open_due_idx`.
- Este módulo no importa servicios ni `followup_queries`: lo usa `followup_queries`, que carga
  `core.navigation` en cada página.
"""

from __future__ import annotations

from datetime import date

from django.db.models import (
    Case,
    CharField,
    DateField,
    Exists,
    F,
    OuterRef,
    QuerySet,
    Subquery,
    Value,
    When,
)

from suno.core.context import RequestContext
from suno.core.models import Deliverable, DeliverableSubmission, Project
from suno.core.scoping import scoped_qs

from .deliverable_rules import DELIVERED_LATE, DELIVERED_ON_TIME, VOID, WAIVED
from .states import OVERDUE, PENDING

__all__ = ["open_deliverables", "with_deliverable_state"]


def _active_submissions(ctx: RequestContext) -> QuerySet[DeliverableSubmission]:
    """Las entregas de la fila de fuera cuya comunicación no está anulada (⚑D10)."""
    return scoped_qs(ctx, DeliverableSubmission).filter(
        deliverable=OuterRef("pk"), communication__voided_at__isnull=True
    )


def with_deliverable_state(
    ctx: RequestContext, rows: QuerySet[Deliverable], today: date
) -> QuerySet[Deliverable]:
    """Anota `first_submitted_on` (la primera entrega vigente, por fecha) y `state`."""
    first = (
        _active_submissions(ctx)
        .order_by("communication__received_on")
        .values("communication__received_on")[:1]
    )
    return rows.annotate(first_submitted_on=Subquery(first, output_field=DateField())).annotate(
        state=Case(
            When(voided_at__isnull=False, then=Value(VOID)),
            When(waived_at__isnull=False, then=Value(WAIVED)),
            When(
                first_submitted_on__isnull=False,
                first_submitted_on__lte=F("due_on"),
                then=Value(DELIVERED_ON_TIME),
            ),
            When(first_submitted_on__isnull=False, then=Value(DELIVERED_LATE)),
            When(due_on__lt=today, then=Value(OVERDUE)),
            default=Value(PENDING),
            output_field=CharField(),
        )
    )


def open_deliverables(ctx: RequestContext, projects: QuerySet[Project]) -> QuerySet[Deliverable]:
    """Pendientes y vencidos de `projects`: sin anular, sin cerrar y sin una entrega vigente. Es
    `state in OPEN_STATES` escrito sobre columnas, como `followup_queries.open_rows`."""
    return (
        scoped_qs(ctx, Deliverable)
        .filter(project__in=projects, voided_at__isnull=True, waived_at__isnull=True)
        .filter(~Exists(_active_submissions(ctx)))
    )
