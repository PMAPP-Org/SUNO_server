"""Lecturas del cierre (costos, pieza 7a): fotos vigentes, meses de la obra, matriz de la
organización, rango vivo del control y enlace a la foto oficial."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import QuerySet
from django.urls import reverse
from django.utils import timezone

from suno.control.earned_value import ControlResult
from suno.core.context import RequestContext
from suno.core.models import AppUser, PeriodClose, PeriodSnapshot, PeriodStatus, Project
from suno.core.policies import can_close_period, can_read_closing
from suno.core.scoping import scoped_qs
from suno.projects.access import visible_projects

from .checks import CloseCheck, check_close_many, first_activity_month, first_activity_months
from .eac import EacRange, MonthFlow, estimate_range, trend_window
from .months import add_months, label, month_end, month_start, months_between, slug
from .snapshot import dec


def _current(ctx: RequestContext, project: Project) -> QuerySet[PeriodSnapshot]:
    return scoped_qs(ctx, PeriodSnapshot).filter(
        period__project=project, superseded_at__isnull=True
    )


def current_data(ctx: RequestContext, project: Project, month: date) -> dict[str, Any] | None:
    """`data` de la foto vigente del mes, o `None` si el mes no está cerrado."""
    found: dict[str, Any] | None = (
        _current(ctx, project).filter(period__month=month).values_list("data", flat=True).first()
    )
    return found


def current_flows(ctx: RequestContext, project: Project, months: Sequence[date]) -> list[MonthFlow]:
    """Lo del mes (EV y AC directo) de las fotos vigentes de `months`, sin traer capítulos ni
    ítems (⚑D22)."""
    zero = Decimal(0)
    return [
        MonthFlow(month, dec(ev) or zero, dec(ac) or zero)
        for month, ev, ac in _current(ctx, project)
        .filter(period__month__in=list(months))
        .order_by("period__month")
        .values_list("period__month", "data__project__ev_month", "data__project__ac_direct_month")
    ]


def _who(user: AppUser | None) -> str:
    if user is None:
        return ""
    return user.display_name or user.username


def _marked(project_data: dict[str, Any], flag: str) -> Decimal | None:
    for row in project_data.get("eac", []):
        if row.get(flag):
            return dec(row.get("eac"))
    return None


def _eac_of(project_data: dict[str, Any], method: str) -> Decimal | None:
    for row in project_data.get("eac", []):
        if row.get("method") == method:
            return dec(row.get("eac"))
    return None


@dataclass(frozen=True)
class MonthRow:
    month: date
    status: str
    version: int
    closed_by: str
    closed_at: datetime | None
    reopened_at: datetime | None
    bac: Decimal | None
    cpi: Decimal | None
    spi: Decimal | None
    eac_cpi: Decimal | None
    low: Decimal | None
    high: Decimal | None
    indicative: bool

    @property
    def closed(self) -> bool:
        return self.status == PeriodStatus.CLOSED

    @property
    def slug(self) -> str:
        return slug(self.month)

    @property
    def label(self) -> str:
        return label(self.month)


def _listed_months(
    first: date | None, periods: Mapping[date, Any], today: date | None
) -> list[date]:
    """Los meses de la lista de cierres: del primer mes con actividad (o del primer cierre) al
    último mes terminado, del más antiguo al más reciente."""
    last = add_months(month_start(today or timezone.localdate()), -1)
    starts = [m for m in (first, min(periods, default=None)) if m]
    return months_between(min(starts), last) if starts else []


def last_month_open_by_project(
    ctx: RequestContext, projects: Sequence[Project], *, today: date | None = None
) -> dict[UUID, int]:
    """1 por obra cuyo último mes terminado está en su lista de cierres (`project_months`: hay
    actividad hasta entonces) y sigue sin cerrar («Abierto» o «Reabierto»); los meses
    anteriores no cuentan. El contador «Cierres pendientes» de Por atender (ADR-0063).
    Consultas fijas para todas las obras: las de `first_activity_months` y una de los
    cierres."""
    if not projects:
        return {}
    firsts = first_activity_months(ctx, projects)
    statuses: dict[UUID, dict[date, str]] = {project.pk: {} for project in projects}
    for project_id, month, status in (
        scoped_qs(ctx, PeriodClose)
        .filter(project__in=list(projects))
        .values_list("project_id", "month", "status")
    ):
        statuses[project_id][month] = status
    counts: dict[UUID, int] = {}
    for project in projects:
        found = statuses[project.pk]
        listed = _listed_months(firsts.get(project.pk), found, today)
        # La lista termina en el último mes terminado; vacía, la obra no tiene nada que cerrar.
        if listed and found.get(listed[-1]) != PeriodStatus.CLOSED:
            counts[project.pk] = 1
    return counts


def project_months(
    ctx: RequestContext, project: Project, *, today: date | None = None
) -> list[MonthRow]:
    """Del primer mes de la obra (o del primer cierre) al último mes terminado, el más
    reciente primero (⚑D22). Lee de cada foto vigente solo `data.project`."""
    periods = {
        period.month: period
        for period in scoped_qs(ctx, PeriodClose)
        .filter(project=project)
        .select_related("closed_by")
    }
    shown = _listed_months(first_activity_month(ctx, project), periods, today)
    if not shown:
        return []
    values = dict(_current(ctx, project).values_list("period__month", "data__project"))
    rows: list[MonthRow] = []
    for month in reversed(shown):
        period = periods.get(month)
        data = values.get(month) or {}
        rows.append(
            MonthRow(
                month=month,
                status=str(period.status) if period else str(PeriodStatus.OPEN),
                version=period.version if period else 0,
                closed_by=_who(period.closed_by) if period else "",
                closed_at=period.closed_at if period else None,
                reopened_at=period.reopened_at if period else None,
                bac=dec(data.get("bac")),
                cpi=dec(data.get("cpi")),
                spi=dec(data.get("spi")),
                eac_cpi=_eac_of(data, "cpi"),
                low=_marked(data, "lowest"),
                high=_marked(data, "highest"),
                indicative=bool(data.get("indicative")),
            )
        )
    return rows


def _last_measured_month(cut: date) -> date:
    """El último mes que termina en la fecha de corte o antes."""
    month = month_start(cut)
    return month if cut == month_end(month) else add_months(month, -1)


def live_range(ctx: RequestContext, project: Project, result: ControlResult) -> EacRange | None:
    """Los cuatro EAC del control vivo; la tendencia con las fotos vigentes de los tres últimos
    meses cerrados que terminan en el corte o antes (spec 2.2, ⚑D11)."""
    cost = result.cost
    if cost is None:
        return None
    last = (
        scoped_qs(ctx, PeriodClose)
        .filter(
            project=project,
            status=PeriodStatus.CLOSED,
            month__lte=_last_measured_month(result.cut),
        )
        .order_by("-month")
        .values_list("month", flat=True)
        .first()
    )
    window = None
    if last is not None:
        flows = current_flows(ctx, project, [add_months(last, -2), add_months(last, -1), last])
        window = trend_window(flows, last)
    return estimate_range(
        bac=cost.bac,
        ev=cost.ev,
        ac=cost.ac_direct,
        pv=result.indicators.at_cut.pv,
        trend=window,
    )


def official_link(ctx: RequestContext, project: Project, cut: date) -> tuple[str, str] | None:
    """`(mes, url)` de la foto oficial si la fecha de corte cae en un mes cerrado."""
    month = month_start(cut)
    closed = (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, month=month, status=PeriodStatus.CLOSED)
        .exists()
    )
    if not closed:
        return None
    return label(month), reverse("closing:detail", args=[project.pk, slug(month)])


MATRIX_MONTHS = 12


@dataclass(frozen=True)
class MatrixRow:
    project: Project
    #: (mes, estado) del más antiguo al más reciente.
    cells: tuple[tuple[date, str], ...]
    can_close: bool
    check: CloseCheck

    @property
    def blocked(self) -> bool:
        return not self.check.can_close

    @property
    def month_closed(self) -> bool:
        """El mes elegido ya está cerrado: no se cierra otra vez. Sale de la validación, no de
        `cells`, porque el mes elegido puede quedar fuera de los 12 meses de la tabla."""
        return any(p.kind == "closed" for p in self.check.items)


@dataclass(frozen=True)
class OrgMatrix:
    months: tuple[date, ...]
    month: date
    rows: tuple[MatrixRow, ...]


def org_matrix(
    ctx: RequestContext, *, until: date, month: date, only: UUID | None = None
) -> OrgMatrix:
    """Obras que el usuario lee × los 12 meses hasta `until`; los bloqueantes de cada obra para
    `month`, el mes que se quiere cerrar (⚑D23). Con `only` (el selector global, ADR-0056), solo
    esa obra si la lee."""
    months = tuple(add_months(until, -back) for back in reversed(range(MATRIX_MONTHS)))
    candidates = visible_projects(ctx).order_by("name")
    if only is not None:
        candidates = candidates.filter(pk=only)
    projects = [project for project in candidates if can_read_closing(ctx, project)]
    statuses = {
        (project_id, period_month): status
        for project_id, period_month, status in scoped_qs(ctx, PeriodClose)
        .filter(project__in=projects, month__in=months)
        .values_list("project_id", "month", "status")
    }
    # Las validaciones de todas las obras de una vez: consultas fijas, no por obra (M1).
    checks = check_close_many(ctx, projects, month)
    rows = tuple(
        MatrixRow(
            project=project,
            cells=tuple((m, statuses.get((project.pk, m), str(PeriodStatus.OPEN))) for m in months),
            can_close=can_close_period(ctx, project),
            check=checks[project.pk],
        )
        for project in projects
    )
    return OrgMatrix(months=months, month=month, rows=rows)


def series(
    ctx: RequestContext, project: Project
) -> list[tuple[date, int, str, Any, dict[str, Any]]]:
    """Cada mes cerrado con su foto vigente: (mes, versión, cerró, cerrado el, `data.project`),
    para la gráfica y el Excel de la serie."""
    return [
        (month, version, _who_name(name, username), taken_at, data or {})
        for month, version, name, username, taken_at, data in _current(ctx, project)
        .order_by("period__month")
        .values_list(
            "period__month",
            "version",
            "taken_by__display_name",
            "taken_by__username",
            "taken_at",
            "data__project",
        )
    ]


def _who_name(display_name: str | None, username: str) -> str:
    return display_name or username
