"""Consultas del seguimiento (correspondencia C4a, spec 1.3, 3 y 4; C4b, spec 3.6 a 3.8).

- `section_filters` expresa en SQL la misma regla que `followup_rules.section_of`
  (`test_followup_queries` comprueba que coinciden). Son condiciones sobre columnas y
  excluyentes: entre las abiertas, vencida es `fecha < hoy` (⚑D7 de C4a). Lo propio se compara
  con `assignee_id` sin revisar el acceso: quien mira una obra legible lo tiene.
- C4b (⚑D18): los entregables entran con la misma regla. `_Kind` dice cuál es la columna de la
  fecha y qué sentido es "lo que debemos": un entregable `OUT` se sigue como una entrante.
  `test_deliverable_followup` comprueba la de los entregables.
- `followup_summary` hace un número constante de consultas (⚑D10 de C4a, ⚑D19 de C4b).
- `urgent_count` es una sola consulta (⚑D8 de C4a, ⚑D20 de C4b): corre en cada página, dentro
  del menú. Este módulo no importa los servicios porque lo carga `core.navigation`.
- `pending_page` pagina las dos clases juntas con un `UNION ALL` de llaves (⚑D21).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import lru_cache, reduce
from operator import or_
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.core.paginator import Page, Paginator
from django.db.models import (
    Count,
    DateField,
    Exists,
    F,
    Func,
    IntegerField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.counting import add_counts, count_by_project
from suno.core.models import (
    Communication,
    CommunicationResponse,
    CorrespondenceSettings,
    Deliverable,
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
from .deliverable_queries import open_deliverables, with_deliverable_state
from .deliverable_rules import as_followup_direction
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
from .queries import PAGE_SIZE, involves, with_state
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALL",
    "CLASSES",
    "CLASS_DELIVERABLES",
    "CLASS_RESPONSES",
    "LIST_STATES",
    "SECTION_LIMIT",
    "FollowupFilters",
    "FollowupSection",
    "FollowupSummary",
    "SubqueryCount",
    "audience_for",
    "deliverable_followup_rows",
    "deliverable_section_filters",
    "escalated_reach",
    "followup_rows",
    "followup_summary",
    "load_settings",
    "open_rows",
    "pending_key",
    "pending_page",
    "pending_querysets",
    "section_filters",
    "unassigned_reach",
    "urgent_count",
]

SECTION_LIMIT = 50
#: Estados de la lista (spec 3.3 de C4a); "todas" incluye las cerradas y entregadas (⚑D13).
ALL = "todas"
LIST_STATES = {
    "pendiente": "Pendiente",
    "pronto": "Vence pronto",
    "vencida": "Vencida",
    STALE: "Vencida antigua",
    ALL: "Todas (también cerradas y entregadas)",
}
#: Filtro "Clase" de la lista (C4b, spec 3.8, ⚑D21); vacío, las dos.
CLASS_RESPONSES = "respuestas"
CLASS_DELIVERABLES = "entregables"
CLASSES = {CLASS_RESPONSES: "Respuestas", CLASS_DELIVERABLES: "Entregables"}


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


@dataclass(frozen=True)
class _Kind:
    """Una clase de pendiente (C4b, ⚑D18): la columna de la fecha y el sentido de lo que debemos
    y de lo que nos deben. Las dos tablas tienen `direction`, `assignee_id` y `project_id`."""

    due: str
    owe: str
    owed: str

    def due_q(self, lookup: str, value: Any) -> Q:
        return Q(**{f"{self.due}{lookup}": value})


_RESPONSES = _Kind(due="response_due_on", owe=INBOUND, owed=OUTBOUND)
_DELIVERABLES = _Kind(due="due_on", owe=OUTBOUND, owed=INBOUND)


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


def _escalated(ctx: RequestContext, until: Any, kind: _Kind = _RESPONSES) -> Q:
    """Lo que debemos, de otro responsable con acceso, vencido hasta `until` (una fecha o su
    expresión en SQL)."""
    return (
        Q(direction=kind.owe, assignee__isnull=False)
        & kind.due_q("__lte", until)
        & ~Q(assignee_id=ctx.user_id)
        & assignable_q(ctx)
    )


def _section_filters(
    ctx: RequestContext, audience: Audience, cut: Cutoffs, kind: _Kind
) -> dict[str, Q]:
    mine = Q(assignee_id=audience.user_id)
    nobody = Q(assignee__isnull=True) | ~assignable_q(ctx)
    owe = Q(direction=kind.owe)
    found = {
        OVERDUE_MINE: owe & mine & kind.due_q("__lt", cut.today),
        TODAY_MINE: owe & mine & kind.due_q("", cut.today),
        SOON_MINE: owe & mine & kind.due_q("__gt", cut.today) & kind.due_q("__lte", cut.soon_until),
    }
    owed = mine
    if audience.unassigned.anywhere:
        found[UNASSIGNED] = (
            owe & kind.due_q("__lte", cut.soon_until) & nobody & _within(audience.unassigned)
        )
    if audience.escalated.anywhere:
        found[ESCALATED] = _escalated(ctx, cut.escalate_until, kind) & _within(audience.escalated)
        owed = mine | (nobody & _within(audience.escalated))
    found[OWED] = Q(direction=kind.owed) & kind.due_q("__lt", cut.today) & owed
    return found


def section_filters(ctx: RequestContext, audience: Audience, cut: Cutoffs) -> dict[str, Q]:
    """La condición de cada sección que este usuario puede ver, sobre filas de `open_rows`."""
    return _section_filters(ctx, audience, cut, _RESPONSES)


def deliverable_section_filters(
    ctx: RequestContext, audience: Audience, cut: Cutoffs
) -> dict[str, Q]:
    """Lo mismo sobre filas de `deliverable_queries.open_deliverables` (C4b, ⚑D18)."""
    return _section_filters(ctx, audience, cut, _DELIVERABLES)


@dataclass(frozen=True)
class FollowupSection:
    code: str
    #: Comunicaciones y entregables mezclados por fecha (`pending_key`).
    rows: list[Communication | Deliverable]
    total: int

    @property
    def label(self) -> str:
        return SECTION_LABELS[self.code]

    @property
    def shows_assignee(self) -> bool:
        return self.code in SHOWS_ASSIGNEE

    @property
    def can_take(self) -> bool:
        """Quien ve "Sin responsable" puede tomar sus filas (spec 3.2 de C4a)."""
        return self.code == UNASSIGNED


@dataclass(frozen=True)
class FollowupSummary:
    sections: list[FollowupSection]
    #: Antiguas que caerían en alguna de estas secciones (⚑D11 de C4a), de las dos clases.
    stale: int
    settings: FollowupSettings


def _shown(ctx: RequestContext, rows: QuerySet[Communication], today: date) -> Any:
    """Lo que pinta una fila: estado, contraparte, responsable efectivo y relaciones."""
    return with_assignee(ctx, with_state(ctx, rows, today)).select_related(
        "project", "type", "sender_entity", "assignee"
    )


def _shown_deliverables(ctx: RequestContext, rows: QuerySet[Deliverable], today: date) -> Any:
    return with_assignee(ctx, with_deliverable_state(ctx, rows, today)).select_related(
        "project", "counterpart_entity", "assignee"
    )


def pending_key(row: Communication | Deliverable) -> tuple[date, str]:
    """El orden de las dos clases mezcladas (spec 3.6): por fecha límite y número."""
    if isinstance(row, Deliverable):
        return row.due_on, row.code
    return row.response_due_on or date.max, row.filing_number


def _counts(rows: QuerySet[Any], filters: dict[str, Q], fresh: Q) -> dict[str, int]:
    """El total de cada sección y de las antiguas, en una consulta."""
    found: dict[str, int] = rows.aggregate(
        stale=Count("pk", filter=~fresh & reduce(or_, filters.values())),
        **{code: Count("pk", filter=fresh & condition) for code, condition in filters.items()},
    )
    return found


def followup_summary(
    ctx: RequestContext, today: date, project_id: UUID | None = None
) -> FollowupSummary:
    """Las secciones con las dos clases (⚑D19): la configuración, una agregada por clase y, por
    sección no vacía, una consulta por clase con filas. Con `project_id` (el selector global,
    ADR-0056), solo esa obra si la persona la lee; si no, nada."""
    settings = load_settings(ctx)
    cut = cutoffs(today, settings)
    projects = readable_projects(ctx)
    if project_id is not None:
        projects = projects.filter(pk=project_id)
    audience = audience_for(ctx)
    responses = open_rows(ctx, projects)
    deliverables = open_deliverables(ctx, projects)
    response_filters = section_filters(ctx, audience, cut)
    deliverable_filters = deliverable_section_filters(ctx, audience, cut)
    response_fresh = Q(response_due_on__gt=cut.stale_until)
    deliverable_fresh = Q(due_on__gt=cut.stale_until)
    response_counts = _counts(responses, response_filters, response_fresh)
    deliverable_counts = _counts(deliverables, deliverable_filters, deliverable_fresh)
    sections = []
    for code in SECTIONS:
        total = response_counts.get(code, 0) + deliverable_counts.get(code, 0)
        if not total:
            continue
        rows: list[Communication | Deliverable] = []
        if response_counts.get(code):
            rows.extend(
                _shown(
                    ctx, responses.filter(response_fresh & response_filters[code]), today
                ).order_by("response_due_on", "filing_number")[:SECTION_LIMIT]
            )
        if deliverable_counts.get(code):
            rows.extend(
                _shown_deliverables(
                    ctx, deliverables.filter(deliverable_fresh & deliverable_filters[code]), today
                ).order_by("due_on", "code")[:SECTION_LIMIT]
            )
        rows.sort(key=pending_key)
        sections.append(FollowupSection(code=code, rows=rows[:SECTION_LIMIT], total=total))
    return FollowupSummary(
        sections=sections,
        stale=response_counts["stale"] + deliverable_counts["stale"],
        settings=settings,
    )


@lru_cache(maxsize=4)
def _cut_dates(today: date) -> tuple[date, ...]:
    """El corte de 1, 2, … 120 días hábiles de atraso (posición 1 en SQL)."""
    highest = max(ESCALATE_RANGE[1], STALE_RANGE[1])
    return tuple(business_days_back(today, days) for days in range(1, highest + 1))


def _cut(ctx: RequestContext, field: str, default: int, today: date) -> Func:
    """La fecha de corte que corresponde a la configuración de la organización, dentro de la
    misma consulta (⚑D8 de C4a): `(ARRAY[fechas])[(SELECT campo …)]`."""
    days = Coalesce(
        Subquery(scoped_qs(ctx, CorrespondenceSettings).values(field)[:1]), Value(default)
    )
    dates = Value(list(_cut_dates(today)), output_field=ArrayField(DateField()))
    return Func(
        dates, days, template="(%(expressions)s]", arg_joiner=")[", output_field=DateField()
    )


def SubqueryCount(rows: QuerySet[Any]) -> Func:  # noqa: N802 (se lee como una expresión)
    """`(SELECT COUNT(*) FROM (…))`: cuántas filas trae otra consulta, dentro de esta (C4b,
    ⚑D20). Es un `Func` con una plantilla fija, como `_cut`, y no una subclase de `Subquery`:
    semgrep (`extends-custom-expression`) bloquea extender expresiones. La consulta de adentro
    la compila Django con sus parámetros; aquí no entra texto del usuario."""
    return Func(
        Subquery(rows),
        template="(SELECT COUNT(*) FROM %(expressions)s _count)",
        output_field=IntegerField(),
    )


def _urgent(
    ctx: RequestContext, rows: QuerySet[Any], kind: _Kind, today: date, escalated: Reach
) -> QuerySet[Any]:
    """Lo que debemos, vencido o que vence hoy, a mi cargo o escalado; sin las antiguas."""
    defaults = FollowupSettings()
    stale = _cut(ctx, "stale_after_business_days", defaults.stale_after_business_days, today)
    urgent = Q(assignee_id=ctx.user_id)
    if escalated.anywhere:
        until = _cut(
            ctx, "escalate_after_business_days", defaults.escalate_after_business_days, today
        )
        urgent |= _within(escalated) & _escalated(ctx, until, kind)
    return rows.filter(
        Q(direction=kind.owe) & kind.due_q("__lte", today) & kind.due_q("__gt", stale)
    ).filter(urgent)


def urgent_count(ctx: RequestContext, today: date, *, project_id: UUID | None = None) -> int:
    """Contador del menú (spec 4 de C4a y 3.7 de C4b): vencidas y que vencen hoy a mi cargo y,
    para el Gestor, las escaladas, de las dos clases; sin las antiguas. Una consulta: la de las
    comunicaciones, con los entregables como subconsulta (⚑D20). Con `project_id` (la obra
    elegida en la barra, ADR-0058), solo esa obra si la persona la lee; si no, cero."""
    projects = readable_projects(ctx)
    if project_id is not None:
        projects = projects.filter(pk=project_id)
    responses, deliverables = _urgent_rows(ctx, projects, today)
    found = responses.aggregate(
        total=Count("pk") + Coalesce(SubqueryCount(deliverables.order_by().values("pk")), Value(0))
    )
    return int(found["total"])


def _urgent_rows(
    ctx: RequestContext, projects: QuerySet[Project], today: date
) -> tuple[QuerySet[Communication], QuerySet[Deliverable]]:
    escalated = escalated_reach(ctx)
    return (
        _urgent(ctx, open_rows(ctx, projects), _RESPONSES, today, escalated),
        _urgent(ctx, open_deliverables(ctx, projects), _DELIVERABLES, today, escalated),
    )


def urgent_count_by_project(
    ctx: RequestContext, today: date, project_ids: Sequence[UUID]
) -> Counter[UUID]:
    """`urgent_count` por obra, solo de las obras de `project_ids` que la persona lee (Por
    atender, ADR-0063). Dos consultas, sin importar cuántas obras sean."""
    if not project_ids:
        return Counter()
    projects = readable_projects(ctx).filter(pk__in=list(project_ids))
    responses, deliverables = _urgent_rows(ctx, projects, today)
    return add_counts((count_by_project(responses), count_by_project(deliverables)))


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
    """Filtros de la lista de la organización (spec 3.3 de C4a; "Clase", C4b); un valor
    desconocido se ignora. `direction` habla de la obligación (⚑D22): `IN` es lo que debemos
    (una entrante o un entregable nuestro) y `OUT`, lo que nos deben."""

    project_id: UUID | None = None
    assignee: str = ""
    direction: str = ""
    state: str = ""
    entity_id: UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    section: str = ""
    kind: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> FollowupFilters:
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        direction = query.get("sentido", "")
        state = query.get("estado", "")
        section = query.get("seccion", "")
        kind = query.get("clase", "")
        return cls(
            project_id=_uuid(query.get("obra")),
            assignee=assignee,
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            state=state if state in LIST_STATES else "",
            entity_id=_uuid(query.get("entidad")),
            due_from=_date(query.get("desde")),
            due_to=_date(query.get("hasta")),
            section=section if section in (*SECTIONS, STALE) else "",
            kind=kind if kind in CLASSES else "",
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
            "clase": self.kind,
        }
        return urlencode({key: value for key, value in values.items() if value})


def _projects(ctx: RequestContext, filters: FollowupFilters) -> QuerySet[Project]:
    """Las obras visibles; una obra ajena o sin acceso da una lista vacía."""
    projects = readable_projects(ctx)
    return projects.filter(pk=filters.project_id) if filters.project_id else projects


def _narrow(
    rows: QuerySet[Any],
    kind: _Kind,
    filters: FollowupFilters,
    cut: Cutoffs,
    conditions: dict[str, Q],
) -> QuerySet[Any]:
    """Estado, sección y fechas: lo mismo en las dos clases."""
    if filters.state == "pendiente":
        rows = rows.filter(kind.due_q("__gt", cut.soon_until))
    elif filters.state == "pronto":
        rows = rows.filter(kind.due_q("__gte", cut.today) & kind.due_q("__lte", cut.soon_until))
    elif filters.state == "vencida":
        rows = rows.filter(kind.due_q("__lt", cut.today) & kind.due_q("__gt", cut.stale_until))
    elif filters.state == STALE:
        rows = rows.filter(kind.due_q("__lte", cut.stale_until))
    if filters.section == STALE:
        rows = rows.filter(reduce(or_, conditions.values())).filter(
            kind.due_q("__lte", cut.stale_until)
        )
    elif filters.section in conditions:
        rows = rows.filter(conditions[filters.section]).filter(kind.due_q("__gt", cut.stale_until))
    elif filters.section:
        rows = rows.none()
    if filters.due_from:
        rows = rows.filter(kind.due_q("__gte", filters.due_from))
    if filters.due_to:
        rows = rows.filter(kind.due_q("__lte", filters.due_to))
    return rows


def followup_rows(
    ctx: RequestContext,
    filters: FollowupFilters,
    today: date,
    *,
    settings: FollowupSettings | None = None,
) -> Any:
    """Las comunicaciones de la lista de las obras visibles."""
    cut = cutoffs(today, settings or load_settings(ctx))
    projects = _projects(ctx, filters)
    if filters.state == ALL and not filters.section:
        rows: QuerySet[Communication] = scoped_qs(ctx, Communication).filter(project__in=projects)
    else:
        rows = open_rows(ctx, projects)
    conditions = section_filters(ctx, audience_for(ctx), cut) if filters.section else {}
    rows = _narrow(rows, _RESPONSES, filters, cut, conditions)
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.entity_id:
        rows = rows.filter(involves(ctx, filters.entity_id))
    found = filter_by_assignee(_shown(ctx, rows, today), filters.assignee, ctx.user_id)
    return found.order_by(F("response_due_on").asc(nulls_last=True), "filing_number")


def deliverable_followup_rows(
    ctx: RequestContext,
    filters: FollowupFilters,
    today: date,
    *,
    settings: FollowupSettings | None = None,
) -> Any:
    """Los entregables de la lista de las obras visibles (C4b, spec 3.8), con los mismos
    filtros. `sentido` se invierte (⚑D22)."""
    cut = cutoffs(today, settings or load_settings(ctx))
    projects = _projects(ctx, filters)
    if filters.state == ALL and not filters.section:
        rows: QuerySet[Deliverable] = scoped_qs(ctx, Deliverable).filter(project__in=projects)
    else:
        rows = open_deliverables(ctx, projects)
    conditions = deliverable_section_filters(ctx, audience_for(ctx), cut) if filters.section else {}
    rows = _narrow(rows, _DELIVERABLES, filters, cut, conditions)
    if filters.direction:
        rows = rows.filter(direction=as_followup_direction(filters.direction))
    if filters.entity_id:
        rows = rows.filter(counterpart_entity_id=filters.entity_id)
    found = filter_by_assignee(_shown_deliverables(ctx, rows, today), filters.assignee, ctx.user_id)
    return found.order_by("due_on", "code")


def pending_querysets(
    ctx: RequestContext, filters: FollowupFilters, today: date, settings: FollowupSettings
) -> tuple[Any, Any]:
    """(Comunicaciones, entregables) de la lista; `None` la clase que el filtro "Clase" quita."""
    responses = (
        followup_rows(ctx, filters, today, settings=settings)
        if filters.kind != CLASS_DELIVERABLES
        else None
    )
    deliverables = (
        deliverable_followup_rows(ctx, filters, today, settings=settings)
        if filters.kind != CLASS_RESPONSES
        else None
    )
    return responses, deliverables


def pending_page(
    ctx: RequestContext, filters: FollowupFilters, today: date, number: str | None
) -> tuple[Page[Any], list[Communication | Deliverable]]:
    """La lista mezclada (⚑D21): un `UNION ALL` de llaves (clase, id, fecha, número) paginado
    por fecha y número; después, una consulta por clase con las filas de la página."""
    responses, deliverables = pending_querysets(ctx, filters, today, load_settings(ctx))
    keys: list[QuerySet[Any]] = []
    if responses is not None:
        keys.append(
            responses.annotate(
                fu_kind=Value(CLASS_RESPONSES),
                fu_due=Coalesce("response_due_on", Value(date.max)),
                fu_number=F("filing_number"),
            )
            .values_list("fu_kind", "pk", "fu_due", "fu_number")
            .order_by()
        )
    if deliverables is not None:
        keys.append(
            deliverables.annotate(
                fu_kind=Value(CLASS_DELIVERABLES), fu_due=F("due_on"), fu_number=F("code")
            )
            .values_list("fu_kind", "pk", "fu_due", "fu_number")
            .order_by()
        )
    combined = keys[0] if len(keys) == 1 else keys[0].union(keys[1], all=True)
    page = Paginator(combined.order_by("fu_due", "fu_number"), PAGE_SIZE).get_page(number)
    wanted = list(page.object_list)
    found: dict[tuple[str, UUID], Communication | Deliverable] = {}
    for kind, rows in ((CLASS_RESPONSES, responses), (CLASS_DELIVERABLES, deliverables)):
        ids = [pk for name, pk, _due, _number in wanted if name == kind]
        if rows is not None and ids:
            found.update({(kind, row.pk): row for row in rows.filter(pk__in=ids)})
    return page, [found[(kind, pk)] for kind, pk, _due, _number in wanted]
