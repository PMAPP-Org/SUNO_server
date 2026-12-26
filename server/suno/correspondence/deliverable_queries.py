"""Consultas de los entregables (correspondencia C4b, spec 1.4 y 3).

- `with_deliverable_state` calcula en SQL el mismo estado que `deliverable_rules.derive_state`
  (lo comprueba `test_deliverable_queries`).
- `open_deliverables` es lo que todavía espera una entrega, escrito sobre columnas para usar
  `deliverable_open_due_idx`.
- Este módulo no importa servicios ni `followup_queries`: lo usa `followup_queries`, que carga
  `core.navigation` en cada página.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode
from uuid import UUID

from django.db.models import (
    Case,
    CharField,
    DateField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)
from django.http import Http404

from suno.core.context import RequestContext
from suno.core.models import (
    AuditEvent,
    Communication,
    Deliverable,
    DeliverableOrigin,
    DeliverableSeries,
    DeliverableSubmission,
    Project,
    Task,
)
from suno.core.scoping import scoped_qs

from .assignees import MINE, NOBODY, filter_by_assignee, with_assignee
from .deliverable_rules import (
    DELIVERED_LATE,
    DELIVERED_ON_TIME,
    OPEN_STATES,
    STATE_LABELS,
    VOID,
    WAIVED,
)
from .states import INBOUND, OUTBOUND, OVERDUE, PENDING

__all__ = [
    "ALL",
    "LIST_STATES",
    "OPEN",
    "DeliverableFilters",
    "deliverable_history",
    "deliverable_rows",
    "deliverables_of",
    "filing_suggestions",
    "fulfilment_options",
    "get_deliverable",
    "get_series",
    "last_counterpart_id",
    "open_deliverables",
    "series_of_project",
    "submissions_of",
    "task_choices",
    "task_warnings",
    "with_deliverable_state",
]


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


#: Estados del filtro de la lista. Por defecto, los abiertos: la lista responde "qué vence"
#: sin tocar nada (recorrido R4).
OPEN = "abiertos"
ALL = "todos"
LIST_STATES = {OPEN: "Abiertos (pendientes y vencidos)", **STATE_LABELS, ALL: "Todos"}
HISTORY_LIMIT = 200
#: Radicados que sugiere "Radicado de la entrega" (⚑D7).
SUGGESTIONS = 30
#: Entregables que ofrece "Es la entrega de" en una comunicación (⚑D7).
OPTIONS_LIMIT = 100


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


@dataclass(frozen=True)
class DeliverableFilters:
    """Filtros de la lista de la obra (spec 3.1); un valor desconocido se ignora."""

    state: str = OPEN
    direction: str = ""
    assignee: str = ""
    entity_id: UUID | None = None
    origin: str = ""
    series_id: UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    text: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> DeliverableFilters:
        state = query.get("estado") or OPEN
        direction = query.get("sentido", "")
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        origin = query.get("origen", "")
        return cls(
            state=state if state in LIST_STATES else OPEN,
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            assignee=assignee,
            entity_id=_uuid(query.get("entidad")),
            origin=origin if origin in DeliverableOrigin.values else "",
            series_id=_uuid(query.get("serie")),
            due_from=_date(query.get("desde")),
            due_to=_date(query.get("hasta")),
            text=(query.get("texto") or "").strip()[:100],
        )

    @property
    def query(self) -> str:
        values = {
            "estado": self.state if self.state != OPEN else "",
            "sentido": self.direction,
            "responsable": self.assignee,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "origen": self.origin,
            "serie": str(self.series_id) if self.series_id else "",
            "desde": self.due_from.isoformat() if self.due_from else "",
            "hasta": self.due_to.isoformat() if self.due_to else "",
            "texto": self.text,
        }
        return urlencode({key: value for key, value in values.items() if value})

    @property
    def advanced(self) -> bool:
        """Algún filtro de "Más filtros" está puesto: se abre plegado ya abierto."""
        return bool(self.direction or self.entity_id or self.origin or self.series_id)


def deliverable_rows(
    ctx: RequestContext, project: Project, filters: DeliverableFilters, today: date
) -> QuerySet[Deliverable]:
    """La lista de la obra, por fecha de entrega, con `state`, `first_submitted_on` y
    `fu_assignee`."""
    rows = with_assignee(
        ctx,
        with_deliverable_state(
            ctx,
            scoped_qs(ctx, Deliverable)
            .filter(project=project)
            .select_related(
                "counterpart_entity", "assignee", "series", "task", "source_communication",
                "expected_type",
            ),
            today,
        ),
    )  # fmt: skip
    rows = filter_by_assignee(rows, filters.assignee, ctx.user_id)
    if filters.state == OPEN:
        rows = rows.filter(state__in=sorted(OPEN_STATES))
    elif filters.state != ALL:
        rows = rows.filter(state=filters.state)
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.entity_id:
        rows = rows.filter(counterpart_entity_id=filters.entity_id)
    if filters.origin:
        rows = rows.filter(origin=filters.origin)
    if filters.series_id:
        rows = rows.filter(series_id=filters.series_id)
    if filters.due_from:
        rows = rows.filter(due_on__gte=filters.due_from)
    if filters.due_to:
        rows = rows.filter(due_on__lte=filters.due_to)
    if filters.text:
        rows = rows.filter(
            Q(code__icontains=filters.text)
            | Q(title__icontains=filters.text)
            | Q(contract_reference__icontains=filters.text)
        )
    return rows.order_by("due_on", "code")


def get_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    """404 si es de otra obra u organización (IDOR por id, spec 4.7)."""
    found = (
        scoped_qs(ctx, Deliverable)
        .select_related(
            "counterpart_entity", "assignee", "series", "task", "source_communication",
            "expected_type", "created_by", "waived_by", "voided_by",
        )
        .filter(pk=deliverable_id, project=project)
        .first()
    )  # fmt: skip
    if found is None:
        raise Http404
    return found


def get_series(ctx: RequestContext, project: Project, series_id: UUID) -> DeliverableSeries:
    found = (
        scoped_qs(ctx, DeliverableSeries)
        .select_related("counterpart_entity", "assignee", "task", "expected_type", "cancelled_by")
        .filter(pk=series_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


def series_of_project(ctx: RequestContext, project: Project) -> QuerySet[DeliverableSeries]:
    return scoped_qs(ctx, DeliverableSeries).filter(project=project).order_by("title", "start_on")


def submissions_of(ctx: RequestContext, deliverable: Deliverable) -> list[DeliverableSubmission]:
    return list(
        scoped_qs(ctx, DeliverableSubmission)
        .filter(deliverable=deliverable)
        .select_related("communication", "linked_by")
        .order_by("communication__received_on", "communication__filing_number")
    )


def deliverable_history(ctx: RequestContext, deliverable: Deliverable) -> list[AuditEvent]:
    """Los eventos del entregable y los de su serie."""
    targets = [f"deliverable:{deliverable.pk}"]
    if deliverable.series_id is not None:
        targets.append(f"deliverable_series:{deliverable.series_id}")
    return list(
        scoped_qs(ctx, AuditEvent)
        .filter(target__in=targets)
        .select_related("actor")
        .order_by("-created_at")[:HISTORY_LIMIT]
    )


def filing_suggestions(
    ctx: RequestContext, project: Project, deliverable: Deliverable
) -> list[tuple[str, str]]:
    """⚑D7: las últimas comunicaciones de la obra del sentido que cumple el entregable, sin
    anular ni ligar ya a él, para el `<datalist>` de "Radicado de la entrega"."""
    return list(
        scoped_qs(ctx, Communication)
        .filter(project=project, direction=deliverable.direction, voided_at__isnull=True)
        .exclude(deliverable_links__deliverable=deliverable)
        .order_by("-registered_at", "-sequence")
        .values_list("filing_number", "subject")[:SUGGESTIONS]
    )


def fulfilment_options(
    ctx: RequestContext, project: Project, communication: Communication
) -> list[Deliverable]:
    """⚑D7: los entregables abiertos de la obra que esta comunicación puede cumplir, primero el
    que vence antes."""
    if communication.voided_at is not None:
        return []
    projects = scoped_qs(ctx, Project).filter(pk=project.pk)
    return list(
        open_deliverables(ctx, projects)
        .filter(direction=communication.direction)
        .order_by("due_on", "code")[:OPTIONS_LIMIT]
    )


def deliverables_of(
    ctx: RequestContext, communication: Communication
) -> tuple[list[Deliverable], list[DeliverableSubmission]]:
    """(Los que pide la comunicación, las entregas que es) para su detalle (⚑D29)."""
    requested = list(
        scoped_qs(ctx, Deliverable)
        .filter(source_communication=communication)
        .order_by("due_on", "code")
    )
    fulfilled = list(
        scoped_qs(ctx, DeliverableSubmission)
        .filter(communication=communication)
        .select_related("deliverable")
        .order_by("deliverable__code")
    )
    return requested, fulfilled


def last_counterpart_id(ctx: RequestContext, project: Project) -> UUID | None:
    """⚑D5: la contraparte del último entregable de la obra, si sigue activa."""
    found: UUID | None = (
        scoped_qs(ctx, Deliverable)
        .filter(project=project, counterpart_entity__is_active=True)
        .order_by("-created_at")
        .values_list("counterpart_entity_id", flat=True)
        .first()
    )
    return found


def task_choices(ctx: RequestContext, project: Project, keep_id: UUID | None = None) -> list[Task]:
    """⚑D27: tareas vigentes que no son resumen, en el orden del Project, más la que ya tiene."""
    return list(
        scoped_qs(ctx, Task)
        .filter(project=project)
        .filter(Q(retired_in__isnull=True, is_summary=False) | Q(pk=keep_id))
        .order_by("sort_order")
    )


def task_warnings(deliverable: Deliverable) -> list[str]:
    """Spec decisión 4: solo avisa; nunca mueve la fecha (⚑D27)."""
    task = deliverable.task
    if task is None:
        return []
    if task.retired_in_id is not None:
        return ["La tarea ya no está en el cronograma vigente de la obra."]
    if task.finish is not None and deliverable.due_on > task.finish:
        return [f"Vence después del fin de la tarea ({task.finish:%d/%m/%Y})."]
    return []
