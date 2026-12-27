"""Consultas de la correspondencia (spec 1.4, 5 y 6).

`with_state` calcula en SQL el mismo estado que `states.derive_state` (lo comprueba
`test_queries`), para filtrar y contar sin traer filas. "Hoy" lo pasa quien llama.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.db.models import (
    Case,
    CharField,
    Count,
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

from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CorrespondenceEntity,
    MailMessage,
    Project,
)
from suno.core.scoping import scoped_qs

from .assignees import MINE, NOBODY, filter_by_assignee, with_assignee
from .common import with_message_ids
from .deadlines import business_days_between
from .states import (
    ANSWERED_LATE,
    ANSWERED_ON_TIME,
    CLOSED,
    INBOUND,
    NO_RESPONSE_NEEDED,
    OUTBOUND,
    OVERDUE,
    PENDING,
    STATES,
    VOID,
)

__all__ = [
    "ACTION_LABELS",
    "PAGE_SIZE",
    "Dashboard",
    "EntitySummary",
    "RegisterFilters",
    "average_response_days",
    "counterpart",
    "dashboard",
    "duplicate_message",
    "entity_summary",
    "history",
    "links_of",
    "involves",
    "recipients_of",
    "register_rows",
    "with_state",
    "shared_message_ids",
]

#: ⚑D21.
PAGE_SIZE = 50
HISTORY_LIMIT = 200
#: Filas del directorio por entidad (⚑D18).
ENTITY_LIMIT = 200
ON_TIME_WINDOW = timedelta(days=90)
DUE_SOON = timedelta(days=7)
ONE_DECIMAL = Decimal("0.1")
ACTION_LABELS = {
    AuditAction.COMMUNICATION_REGISTERED: "Radicada",
    AuditAction.COMMUNICATION_UPDATED: "Editada",
    AuditAction.COMMUNICATION_ORIGINAL_ADDED: "Original subido",
    AuditAction.COMMUNICATION_RESPONSE_LINKED: "Respuesta ligada",
    AuditAction.COMMUNICATION_RESPONSE_UNLINKED: "Vínculo quitado",
    AuditAction.COMMUNICATION_CLOSED: "Cerrada sin respuesta",
    AuditAction.COMMUNICATION_VOIDED: "Anulada",
    AuditAction.COMMUNICATION_ASSIGNED: "Responsable",
    AuditAction.COMMUNICATION_EXTENDED: "Prorrogada",
    # C4b: lo que se hizo con un entregable desde esta comunicación (metadata `communication`).
    AuditAction.DELIVERABLE_CREATED: "Entregable creado",
    AuditAction.DELIVERABLE_SUBMITTED: "Entrega de un entregable",
    AuditAction.DELIVERABLE_UNLINKED: "Entrega desligada",
}


def with_state(
    ctx: RequestContext, rows: QuerySet[Communication], today: date
) -> QuerySet[Communication]:
    """Anota `first_response_on`, `primary_recipient_name` y `state`."""
    first = (
        scoped_qs(ctx, CommunicationResponse)
        .filter(request=OuterRef("pk"), response__voided_at__isnull=True)
        .order_by("response__received_on")
        .values("response__received_on")[:1]
    )
    primary = (
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=OuterRef("pk"), is_primary=True)
        .values("entity__name")[:1]
    )
    return rows.annotate(
        first_response_on=Subquery(first, output_field=DateField()),
        primary_recipient_name=Subquery(primary, output_field=CharField()),
    ).annotate(
        state=Case(
            When(voided_at__isnull=False, then=Value(VOID)),
            When(requires_response=False, then=Value(NO_RESPONSE_NEEDED)),
            When(
                first_response_on__isnull=False,
                first_response_on__lte=F("response_due_on"),
                then=Value(ANSWERED_ON_TIME),
            ),
            When(first_response_on__isnull=False, then=Value(ANSWERED_LATE)),
            When(closed_without_response_at__isnull=False, then=Value(CLOSED)),
            When(response_due_on__lt=today, then=Value(OVERDUE)),
            default=Value(PENDING),
            output_field=CharField(),
        )
    )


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
class RegisterFilters:
    """Filtros del registro (⚑D21); un valor desconocido de la URL se ignora."""

    direction: str = ""
    type_id: UUID | None = None
    state: str = ""
    entity_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    text: str = ""
    assignee: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> RegisterFilters:
        direction = query.get("sentido", "")
        state = query.get("estado", "")
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        return cls(
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            type_id=_uuid(query.get("tipo")),
            state=state if state in STATES else "",
            entity_id=_uuid(query.get("entidad")),
            date_from=_date(query.get("desde")),
            date_to=_date(query.get("hasta")),
            text=(query.get("texto") or "").strip()[:100],
            assignee=assignee,
        )

    @property
    def query(self) -> str:
        values = {
            "sentido": self.direction,
            "tipo": str(self.type_id) if self.type_id else "",
            "estado": self.state,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "desde": self.date_from.isoformat() if self.date_from else "",
            "hasta": self.date_to.isoformat() if self.date_to else "",
            "texto": self.text,
            "responsable": self.assignee,
        }
        return urlencode({key: value for key, value in values.items() if value})


def involves(ctx: RequestContext, entity_id: UUID) -> Q:
    """La entidad es la remitente o una destinataria."""
    recipient = scoped_qs(ctx, CommunicationRecipientEntity).filter(
        communication=OuterRef("pk"), entity_id=entity_id
    )
    return Q(sender_entity_id=entity_id) | Q(Exists(recipient))


def register_rows(
    ctx: RequestContext, project: Project, filters: RegisterFilters, today: date
) -> QuerySet[Communication]:
    rows = with_assignee(
        ctx,
        with_state(
            ctx,
            scoped_qs(ctx, Communication)
            .filter(project=project)
            .select_related("type", "sender_entity", "sender_contact", "registered_by", "assignee"),
            today,
        ),
    )
    rows = filter_by_assignee(rows, filters.assignee, ctx.user_id)
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.type_id:
        rows = rows.filter(type_id=filters.type_id)
    if filters.state:
        rows = rows.filter(state=filters.state)
    if filters.entity_id:
        rows = rows.filter(involves(ctx, filters.entity_id))
    if filters.date_from:
        rows = rows.filter(received_on__gte=filters.date_from)
    if filters.date_to:
        rows = rows.filter(received_on__lte=filters.date_to)
    if filters.text:
        rows = rows.filter(
            Q(filing_number__icontains=filters.text)
            | Q(subject__icontains=filters.text)
            | Q(external_reference__icontains=filters.text)
        )
    return rows.order_by("-registered_at", "-sequence")


def counterpart(row: Communication) -> str:
    """La otra parte: la remitente de una entrante o el destinatario principal de una saliente."""
    if row.direction == INBOUND:
        return row.sender_entity.name if row.sender_entity else ""
    return str(getattr(row, "primary_recipient_name", "") or "")


def average_response_days(rows: QuerySet[Communication]) -> dict[str, Decimal | None]:
    """⚑D17: días hábiles de `received_on` de la solicitud al de su primera respuesta, por
    sentido, con piso 0 y un decimal. `rows` viene de `with_state`."""
    found: dict[str, list[int]] = {INBOUND: [], OUTBOUND: []}
    for direction, start, end in rows.filter(
        requires_response=True, voided_at__isnull=True, first_response_on__isnull=False
    ).values_list("direction", "received_on", "first_response_on"):
        found[direction].append(max(0, business_days_between(start, end)))
    return {
        direction: (Decimal(sum(days)) / len(days)).quantize(ONE_DECIMAL) if days else None
        for direction, days in found.items()
    }


@dataclass(frozen=True)
class Dashboard:
    owe_pending: int
    owe_overdue: int
    owed_pending: int
    owed_overdue: int
    due_soon: int
    on_time_pct: Decimal | None
    owe_avg_days: Decimal | None
    owed_avg_days: Decimal | None


def _counts(rows: QuerySet[Communication], today: date) -> dict[str, Any]:
    window = Q(response_due_on__gte=today - ON_TIME_WINDOW, response_due_on__lte=today)
    measured = [ANSWERED_ON_TIME, ANSWERED_LATE, OVERDUE]
    return rows.aggregate(
        total=Count("pk"),
        owe_pending=Count("pk", filter=Q(direction=INBOUND, state=PENDING)),
        owe_overdue=Count("pk", filter=Q(direction=INBOUND, state=OVERDUE)),
        owed_pending=Count("pk", filter=Q(direction=OUTBOUND, state=PENDING)),
        owed_overdue=Count("pk", filter=Q(direction=OUTBOUND, state=OVERDUE)),
        due_soon=Count("pk", filter=Q(state=PENDING, response_due_on__lte=today + DUE_SOON)),
        on_time=Count("pk", filter=window & Q(state=ANSWERED_ON_TIME)),
        measured=Count("pk", filter=window & Q(state__in=measured)),
    )


def dashboard(ctx: RequestContext, project: Project, today: date) -> Dashboard:
    """Spec 6. Las anuladas no cuentan (su estado es `void`)."""
    rows = with_state(ctx, scoped_qs(ctx, Communication).filter(project=project), today)
    found = _counts(rows, today)
    pct = (
        (Decimal(found["on_time"] * 100) / Decimal(found["measured"])).quantize(ONE_DECIMAL)
        if found["measured"]
        else None
    )
    averages = average_response_days(rows)
    return Dashboard(
        owe_pending=found["owe_pending"],
        owe_overdue=found["owe_overdue"],
        owed_pending=found["owed_pending"],
        owed_overdue=found["owed_overdue"],
        due_soon=found["due_soon"],
        on_time_pct=pct,
        owe_avg_days=averages[INBOUND],
        owed_avg_days=averages[OUTBOUND],
    )


@dataclass(frozen=True)
class EntitySummary:
    rows: list[Communication]
    total: int
    owe_pending: int
    owe_overdue: int
    owed_pending: int
    owed_overdue: int
    owe_avg_days: Decimal | None
    owed_avg_days: Decimal | None


def entity_summary(
    ctx: RequestContext, entity: CorrespondenceEntity, projects: QuerySet[Project], today: date
) -> EntitySummary:
    """Spec 5.4: las comunicaciones de la entidad en las obras legibles (⚑D18)."""
    rows = with_state(
        ctx,
        scoped_qs(ctx, Communication)
        .filter(project__in=projects)
        .filter(involves(ctx, entity.pk))
        .select_related("project", "type", "sender_entity"),
        today,
    )
    found = _counts(rows, today)
    averages = average_response_days(rows)
    return EntitySummary(
        rows=list(rows.order_by("-registered_at", "-sequence")[:ENTITY_LIMIT]),
        total=found["total"],
        owe_pending=found["owe_pending"],
        owe_overdue=found["owe_overdue"],
        owed_pending=found["owed_pending"],
        owed_overdue=found["owed_overdue"],
        owe_avg_days=averages[INBOUND],
        owed_avg_days=averages[OUTBOUND],
    )


def history(ctx: RequestContext, communication: Communication) -> list[AuditEvent]:
    """Los eventos de la comunicación y los vínculos en que es la respuesta."""
    return list(
        scoped_qs(ctx, AuditEvent)
        .filter(
            Q(target=f"communication:{communication.pk}")
            | Q(metadata__communication=str(communication.pk))
        )
        .select_related("actor")
        .order_by("-created_at")[:HISTORY_LIMIT]
    )


def links_of(
    ctx: RequestContext, communication: Communication
) -> tuple[list[CommunicationResponse], list[CommunicationResponse]]:
    """("Responde a", "Respondida por")."""
    links = scoped_qs(ctx, CommunicationResponse).select_related("request", "response")
    answers_to = list(links.filter(response=communication).order_by("request__filing_number"))
    answered_by = list(
        links.filter(request=communication).order_by("response__received_on", "response__sequence")
    )
    return answers_to, answered_by


def recipients_of(
    ctx: RequestContext, communication: Communication
) -> tuple[list[CommunicationRecipientEntity], list[CommunicationRecipientContact]]:
    entities = list(
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=communication)
        .select_related("entity")
        .order_by("-is_primary", "role", "entity__name")
    )
    contacts = list(
        scoped_qs(ctx, CommunicationRecipientContact)
        .filter(communication=communication)
        .select_related("contact", "contact__entity")
        .order_by("role", "contact__name")
    )
    return entities, contacts


def shared_message_ids(ctx: RequestContext, message_ids: Iterable[str]) -> frozenset[str]:
    """Los `Message-ID` que en la ingesta traen varios correos distintos (#182): no dicen de
    cuál se habla."""
    return frozenset(
        with_message_ids(scoped_qs(ctx, MailMessage), message_ids)
        .filter(repeat_number__gt=0)
        .values_list("message_id", flat=True)
    )


def duplicate_message(
    ctx: RequestContext, message_id: str, projects: QuerySet[Project]
) -> Communication | None:
    """⚑D12: una comunicación no anulada de una obra legible con el mismo `Message-ID`."""
    if not message_id:
        return None
    return (
        with_message_ids(scoped_qs(ctx, Communication), [message_id])
        .filter(voided_at__isnull=True, project__in=projects)
        .order_by("registered_at")
        .first()
    )
