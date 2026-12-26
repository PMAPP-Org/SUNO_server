"""Consultas del seguimiento (correspondencia C4a, spec 1.3, 3 y 4).

- `section_filters` expresa en SQL la misma regla que `followup_rules.section_of`
  (`test_followup_queries` comprueba que coinciden). Son condiciones sobre columnas y
  excluyentes: entre las abiertas, vencida es `response_due_on < hoy` (⚑D7). Lo propio se
  compara con `assignee_id` sin revisar el acceso: quien mira una obra legible lo tiene.
- `followup_summary` hace un número constante de consultas (⚑D10).
- `urgent_count` es una sola consulta (⚑D8): corre en cada página, dentro del menú. Este módulo
  no importa los servicios porque lo carga `core.navigation`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache, reduce
from operator import or_
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db.models import (
    Count,
    DateField,
    Exists,
    F,
    Func,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationResponse,
    CorrespondenceSettings,
    Project,
)
from suno.core.policies import (
    can_reassign_correspondence,
    can_see_escalated_correspondence,
    can_see_unassigned_correspondence,
    can_take_correspondence,
)
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .assignees import MINE, NOBODY, Assignable, assignable_q, filter_by_assignee, with_assignee
from .deadlines import business_days_back
from .followup_rules import (
    ESCALATE_RANGE,
    ESCALATED,
    EVERYWHERE,
    NOWHERE,
    OVERDUE_MINE,
    OWED,
    SECTION_LABELS,
    SECTIONS,
    SHOWS_ASSIGNEE,
    SOON_MINE,
    STALE,
    STALE_RANGE,
    TODAY_MINE,
    UNASSIGNED,
    Audience,
    Cutoffs,
    FollowupSettings,
    Reach,
    cutoffs,
)
from .queries import involves, with_state
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALL",
    "LIST_STATES",
    "SECTION_LIMIT",
    "FollowupFilters",
    "FollowupSection",
    "FollowupSummary",
    "audience_for",
    "followup_rows",
    "followup_summary",
    "load_settings",
    "open_rows",
    "escalated_reach",
    "unassigned_reach",
    "section_filters",
    "urgent_count",
]

SECTION_LIMIT = 50
#: Estados de la lista (spec 3.3); "todas" incluye las cerradas (⚑D13).
ALL = "todas"
LIST_STATES = {
    "pendiente": "Pendiente",
    "pronto": "Vence pronto",
    "vencida": "Vencida",
    STALE: "Vencida antigua",
    ALL: "Todas (también cerradas)",
}


def load_settings(ctx: RequestContext) -> FollowupSettings:
    """La configuración de la organización; sin fila, los valores por defecto (spec 1.3)."""
    row = (
        scoped_qs(ctx, CorrespondenceSettings)
        .values_list(
            "lead_business_days", "escalate_after_business_days", "stale_after_business_days"
        )
        .first()
    )
    return FollowupSettings(*row) if row is not None else FollowupSettings()


@dataclass
class _Site:
    """Una obra para las políticas (`ProjectResource`), sin cargarla."""

    org_id: UUID
    id: UUID


def _reach(ctx: RequestContext, anywhere: bool, allowed: Callable[[UUID], bool]) -> Reach:
    """Las obras donde `allowed`. Con un acceso de toda la organización el rol es el mismo en
    todas; si no, se pregunta por cada obra del alcance con su rol (#222). Sin consultas."""
    access = ctx.access_for(Section.CORRESPONDENCE)
    if access is None or not anywhere:
        return NOWHERE
    if access.scope == AccessScope.ORGANIZATION:
        return EVERYWHERE
    return Reach(projects=frozenset(p for p in access.project_ids if allowed(p)))


def unassigned_reach(ctx: RequestContext) -> Reach:
    """Obras de "Sin responsable": donde puede tomarlas (⚑D29)."""
    return _reach(
        ctx,
        can_see_unassigned_correspondence(ctx, ctx.org_id),
        lambda p: can_take_correspondence(ctx, Assignable(ctx.org_id, p, None)),
    )


def escalated_reach(ctx: RequestContext) -> Reach:
    """Obras de "Escaladas" y de lo que nos deben sin responsable: donde es Gestor (⚑D29)."""
    return _reach(
        ctx,
        can_see_escalated_correspondence(ctx, ctx.org_id),
        lambda p: can_reassign_correspondence(ctx, _Site(ctx.org_id, p)),
    )


def audience_for(ctx: RequestContext) -> Audience:
    return Audience(
        user_id=ctx.user_id,
        unassigned=unassigned_reach(ctx),
        escalated=escalated_reach(ctx),
    )


def _within(found: Reach) -> Q:
    return Q() if found.everywhere else Q(project_id__in=sorted(found.projects))


def open_rows(ctx: RequestContext, projects: QuerySet[Project]) -> QuerySet[Communication]:
    """Lo **pendiente** de C4a (spec 3.1): requiere respuesta, sin anular, sin cerrar y sin una
    respuesta vigente. Es `state in (pending, overdue)` de C1 escrito sobre columnas, para usar
    el índice `communication_open_due_idx`."""
    answered = scoped_qs(ctx, CommunicationResponse).filter(
        request=OuterRef("pk"), response__voided_at__isnull=True
    )
    return (
        scoped_qs(ctx, Communication)
        .filter(
            project__in=projects,
            requires_response=True,
            voided_at__isnull=True,
            closed_without_response_at__isnull=True,
        )
        .filter(~Exists(answered))
    )


def _escalated(ctx: RequestContext, until: Any) -> Q:
    """Entrante de otro responsable con acceso, vencida hasta `until` (una fecha o su expresión
    en SQL)."""
    return (
        Q(direction=INBOUND, assignee__isnull=False, response_due_on__lte=until)
        & ~Q(assignee_id=ctx.user_id)
        & assignable_q(ctx)
    )


def section_filters(ctx: RequestContext, audience: Audience, cut: Cutoffs) -> dict[str, Q]:
    """La condición de cada sección que este usuario puede ver, sobre filas de `open_rows`."""
    mine = Q(assignee_id=audience.user_id)
    nobody = Q(assignee__isnull=True) | ~assignable_q(ctx)
    inbound = Q(direction=INBOUND)
    found = {
        OVERDUE_MINE: inbound & mine & Q(response_due_on__lt=cut.today),
        TODAY_MINE: inbound & mine & Q(response_due_on=cut.today),
        SOON_MINE: inbound
        & mine
        & Q(response_due_on__gt=cut.today, response_due_on__lte=cut.soon_until),
    }
    owed = mine
    if audience.unassigned.anywhere:
        found[UNASSIGNED] = (
            inbound & Q(response_due_on__lte=cut.soon_until) & nobody & _within(audience.unassigned)
        )
    if audience.escalated.anywhere:
        found[ESCALATED] = _escalated(ctx, cut.escalate_until) & _within(audience.escalated)
        owed = mine | (nobody & _within(audience.escalated))
    found[OWED] = Q(direction=OUTBOUND, response_due_on__lt=cut.today) & owed
    return found


@dataclass(frozen=True)
class FollowupSection:
    code: str
    rows: list[Communication]
    total: int

    @property
    def label(self) -> str:
        return SECTION_LABELS[self.code]

    @property
    def shows_assignee(self) -> bool:
        return self.code in SHOWS_ASSIGNEE

    @property
    def can_take(self) -> bool:
        """Quien ve "Sin responsable" puede tomar sus comunicaciones (spec 3.2)."""
        return self.code == UNASSIGNED


@dataclass(frozen=True)
class FollowupSummary:
    sections: list[FollowupSection]
    #: Antiguas que caerían en alguna de estas secciones (⚑D11).
    stale: int
    settings: FollowupSettings


def _shown(ctx: RequestContext, rows: QuerySet[Communication], today: date) -> Any:
    """Lo que pinta una fila: estado, contraparte, responsable efectivo y relaciones."""
    return with_assignee(ctx, with_state(ctx, rows, today)).select_related(
        "project", "type", "sender_entity", "assignee"
    )


def followup_summary(ctx: RequestContext, today: date) -> FollowupSummary:
    settings = load_settings(ctx)
    cut = cutoffs(today, settings)
    rows = open_rows(ctx, readable_projects(ctx))
    filters = section_filters(ctx, audience_for(ctx), cut)
    fresh = Q(response_due_on__gt=cut.stale_until)
    counts = rows.aggregate(
        stale=Count("pk", filter=~fresh & reduce(or_, filters.values())),
        **{code: Count("pk", filter=fresh & condition) for code, condition in filters.items()},
    )
    sections = [
        FollowupSection(
            code=code,
            rows=list(
                _shown(ctx, rows.filter(fresh & filters[code]), today).order_by(
                    "response_due_on", "filing_number"
                )[:SECTION_LIMIT]
            ),
            total=counts[code],
        )
        for code in SECTIONS
        if counts.get(code)
    ]
    return FollowupSummary(sections=sections, stale=counts["stale"], settings=settings)


@lru_cache(maxsize=4)
def _cut_dates(today: date) -> tuple[date, ...]:
    """El corte de 1, 2, … 120 días hábiles de atraso (posición 1 en SQL)."""
    highest = max(ESCALATE_RANGE[1], STALE_RANGE[1])
    return tuple(business_days_back(today, days) for days in range(1, highest + 1))


def _cut(ctx: RequestContext, field: str, default: int, today: date) -> Func:
    """La fecha de corte que corresponde a la configuración de la organización, dentro de la
    misma consulta (⚑D8): `(ARRAY[fechas])[(SELECT campo …)]`."""
    days = Coalesce(
        Subquery(scoped_qs(ctx, CorrespondenceSettings).values(field)[:1]), Value(default)
    )
    dates = Value(list(_cut_dates(today)), output_field=ArrayField(DateField()))
    return Func(
        dates, days, template="(%(expressions)s]", arg_joiner=")[", output_field=DateField()
    )


def urgent_count(ctx: RequestContext, today: date) -> int:
    """Contador del menú (spec 4): vencidas y que vencen hoy a mi cargo y, para el Gestor, las
    escaladas; sin las antiguas. Una consulta."""
    defaults = FollowupSettings()
    stale = _cut(ctx, "stale_after_business_days", defaults.stale_after_business_days, today)
    urgent = Q(assignee_id=ctx.user_id)
    escalated = escalated_reach(ctx)
    if escalated.anywhere:
        urgent |= _within(escalated) & _escalated(
            ctx,
            _cut(
                ctx,
                "escalate_after_business_days",
                defaults.escalate_after_business_days,
                today,
            ),
        )
    return (
        open_rows(ctx, readable_projects(ctx))
        .filter(direction=INBOUND, response_due_on__lte=today, response_due_on__gt=stale)
        .filter(urgent)
        .count()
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
class FollowupFilters:
    """Filtros de la lista de la organización (spec 3.3); un valor desconocido se ignora."""

    project_id: UUID | None = None
    assignee: str = ""
    direction: str = ""
    state: str = ""
    entity_id: UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    section: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> FollowupFilters:
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        direction = query.get("sentido", "")
        state = query.get("estado", "")
        section = query.get("seccion", "")
        return cls(
            project_id=_uuid(query.get("obra")),
            assignee=assignee,
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            state=state if state in LIST_STATES else "",
            entity_id=_uuid(query.get("entidad")),
            due_from=_date(query.get("desde")),
            due_to=_date(query.get("hasta")),
            section=section if section in (*SECTIONS, STALE) else "",
        )

    @property
    def query(self) -> str:
        values = {
            "obra": str(self.project_id) if self.project_id else "",
            "responsable": self.assignee,
            "sentido": self.direction,
            "estado": self.state,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "desde": self.due_from.isoformat() if self.due_from else "",
            "hasta": self.due_to.isoformat() if self.due_to else "",
            "seccion": self.section,
        }
        return urlencode({key: value for key, value in values.items() if value})


def followup_rows(ctx: RequestContext, filters: FollowupFilters, today: date) -> Any:
    """La lista completa de las obras visibles. Una obra ajena o sin acceso da una lista vacía."""
    cut = cutoffs(today, load_settings(ctx))
    projects = readable_projects(ctx)
    if filters.project_id:
        projects = projects.filter(pk=filters.project_id)
    if filters.state == ALL and not filters.section:
        rows = scoped_qs(ctx, Communication).filter(project__in=projects)
    else:
        rows = open_rows(ctx, projects)
    if filters.state == "pendiente":
        rows = rows.filter(response_due_on__gt=cut.soon_until)
    elif filters.state == "pronto":
        rows = rows.filter(response_due_on__gte=today, response_due_on__lte=cut.soon_until)
    elif filters.state == "vencida":
        rows = rows.filter(response_due_on__lt=today, response_due_on__gt=cut.stale_until)
    elif filters.state == STALE:
        rows = rows.filter(response_due_on__lte=cut.stale_until)
    if filters.section:
        conditions = section_filters(ctx, audience_for(ctx), cut)
        if filters.section == STALE:
            rows = rows.filter(reduce(or_, conditions.values())).filter(
                response_due_on__lte=cut.stale_until
            )
        elif filters.section in conditions:
            rows = rows.filter(conditions[filters.section]).filter(
                response_due_on__gt=cut.stale_until
            )
        else:
            rows = rows.none()
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.entity_id:
        rows = rows.filter(involves(ctx, filters.entity_id))
    if filters.due_from:
        rows = rows.filter(response_due_on__gte=filters.due_from)
    if filters.due_to:
        rows = rows.filter(response_due_on__lte=filters.due_to)
    found = filter_by_assignee(_shown(ctx, rows, today), filters.assignee, ctx.user_id)
    return found.order_by(F("response_due_on").asc(nulls_last=True), "filing_number")
