"""Pestaña "Cierres" del proyecto (costos, pieza 7a, spec 3.1).

Acceso: el de Costos (`get_costs_project`, 404 por RD-11). Cerrar pide `can_close_period` (APPROVE),
reabrir `can_reopen_period` (REVERSE, solo MANAGER) y exportar `can_export_closing`; sin el permiso,
403. Lo que se muestra de un mes cerrado sale de la foto vigente: nunca se recalcula al leer.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.menu import closing_org
from suno.core.models import PeriodClose, PeriodSnapshot, PeriodStatus, Project
from suno.core.policies import can_close_period, can_export_closing, can_reopen_period
from suno.core.scoping import scoped_qs
from suno.costs.access import get_costs_project
from suno.projects.views import _ctx, _project_context, _render

from . import queries, report
from .chart import MonthPoint, build_evolution
from .checks import check_close
from .eac import METHOD_LABELS
from .export import series_workbook, snapshot_workbook
from .months import add_months, label, month_end, month_start, parse_slug, slug
from .services import ClosingRejected, close_period, reopen_period
from .snapshot import dec

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ITEMS_PER_PAGE = 200  # ⚑D21
FIRST_YEAR = 2000  # piso de entrada: un mes de la URL anterior a este año es un 404


def _month(text: str) -> date:
    """El mes de la URL; 404 si no es `AAAA-MM`, es anterior a `FIRST_YEAR` o no ha terminado
    (⚑D16)."""
    found = parse_slug(text)
    if (
        found is None
        or found.year < FIRST_YEAR
        or found > add_months(month_start(timezone.localdate()), -1)
    ):
        raise Http404
    return found


def _context(ctx: RequestContext, project: Project, **more: Any) -> dict[str, Any]:
    return {
        **_project_context(ctx, project),
        "tab": "closing",
        "can_close": can_close_period(ctx, project),
        "can_reopen": can_reopen_period(ctx, project),
        "can_export": can_export_closing(ctx, project),
        # «Todas las obras» (ADR-0058): con una obra elegida el menú abre los cierres de esa
        # obra; la matriz de la organización se enlaza aquí, con la regla de su entrada.
        "can_open_org_closing": closing_org(ctx),
        **more,
    }


def _month_context(month: date) -> dict[str, Any]:
    """El mes de la página; la cabecera muestra su último día como fecha de corte."""
    return {
        "month": month,
        "month_label": label(month),
        "month_slug": slug(month),
        "header_cut": month_end(month),
    }


def _period(ctx: RequestContext, project: Project, month: date) -> PeriodClose | None:
    return (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, month=month)
        .select_related("closed_by", "reopened_by")
        .first()
    )


def _last_closed(ctx: RequestContext, project: Project) -> date | None:
    """El único mes que se puede reabrir (spec 2.5)."""
    found: date | None = (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED)
        .order_by("-month")
        .values_list("month", flat=True)
        .first()
    )
    return found


def _versions(ctx: RequestContext, period: PeriodClose) -> list[dict[str, Any]]:
    """Historial de versiones de la foto con el motivo de cada reapertura (spec 3.1), sin traer
    el contenido de las fotos."""
    return [
        {
            "version": version,
            "taken_at": taken_at,
            "taken_by": display_name or username,
            "superseded_at": superseded_at,
            "reopen_reason": reason,
        }
        for version, taken_at, display_name, username, superseded_at, reason in scoped_qs(
            ctx, PeriodSnapshot
        )
        .filter(period=period)
        .order_by("version")
        .values_list(
            "version",
            "taken_at",
            "taken_by__display_name",
            "taken_by__username",
            "superseded_at",
            "reopen_reason",
        )
    ]


def _estimates(project_data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for row in project_data.get("eac", []):
        rows.append(
            {
                **row,
                "name": METHOD_LABELS.get(row.get("method", ""), row.get("method", "")),
                "eac": dec(row.get("eac")),
                "vac": dec(row.get("vac")),
            }
        )
    return rows


@login_required(login_url="platform_login")
@require_GET
def month_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    rows = queries.project_months(ctx, project)
    points = [
        MonthPoint(
            month=row.month,
            cpi=row.cpi,
            spi=row.spi,
            bac=row.bac,
            eac_cpi=row.eac_cpi,
            low=row.low,
            high=row.high,
        )  # fmt: skip
        for row in reversed(rows)
        if row.closed
    ]
    evolution = build_evolution(points)
    panels = (
        [(evolution.indices, "CPI y SPI"), (evolution.estimates, "EAC y rango")]
        if evolution
        else []
    )
    return _render(
        request,
        ctx,
        "suno/closing/list.html",
        _context(ctx, project, rows=rows, evolution_panels=panels),
    )


@login_required(login_url="platform_login")
@require_GET
def detail(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    data = queries.current_data(ctx, project, found)
    period = _period(ctx, project, found)
    if data is None or period is None:
        # Sin foto vigente no hay detalle: quien puede cerrar va a "Cerrar"; el resto, a la lista.
        if can_close_period(ctx, project):
            return redirect("closing:close", project.pk, slug(found))
        return redirect("closing:list", project.pk)
    totals = data.get("project", {})
    return _render(
        request,
        ctx,
        "suno/closing/detail.html",
        _context(
            ctx,
            project,
            **_month_context(found),
            period=period,
            is_last_closed=_last_closed(ctx, project) == found,
            versions=_versions(ctx, period),
            totals=totals,
            estimates=_estimates(totals),
            indicative=bool(totals.get("indicative", False)),
            chapters=data.get("chapters", []),
        ),
    )


@login_required(login_url="platform_login")
@require_GET
def items(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    data = queries.current_data(ctx, project, found)
    if data is None:
        raise Http404
    page = Paginator(data.get("items", []), ITEMS_PER_PAGE).get_page(request.GET.get("pagina"))
    return _render(
        request,
        ctx,
        "suno/closing/items.html",
        _context(ctx, project, **_month_context(found), page=page),
    )


@login_required(login_url="platform_login")
@require_GET
def exceptions(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    data = queries.current_data(ctx, project, found)
    if data is None:
        raise Http404
    return _render(
        request,
        ctx,
        "suno/closing/exceptions.html",
        _context(
            ctx,
            project,
            **_month_context(found),
            late=report.late_entries(ctx, project, found),
            windows=report.reopen_windows(ctx, project, found),
            # `None` si el cronograma ya no permite medir el corte: la plantilla lo dice.
            ev=report.ev_differences(ctx, project, found, data),
        ),
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def close(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    if not can_close_period(ctx, project):
        raise PermissionDenied
    period = _period(ctx, project, found)
    if period is not None and period.status == PeriodStatus.CLOSED:
        return redirect("closing:detail", project.pk, slug(found))
    errors: list[str] = []
    if request.method == "POST":
        try:
            close_period(ctx, project, found)
        except ClosingRejected as exc:
            errors = exc.errors
        else:
            return redirect("closing:detail", project.pk, slug(found))
    return _render(
        request,
        ctx,
        "suno/closing/close.html",
        _context(
            ctx,
            project,
            **_month_context(found),
            period=period,
            check=check_close(ctx, project, found),
            errors=errors,
        ),
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def reopen(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    if not can_reopen_period(ctx, project):
        raise PermissionDenied
    period = _period(ctx, project, found)
    if period is None or period.status != PeriodStatus.CLOSED:
        raise Http404
    errors: list[str] = []
    reason = request.POST.get("reason", "").strip() if request.method == "POST" else ""
    if request.method == "POST":
        try:
            reopen_period(ctx, project, found, reason)
        except ClosingRejected as exc:
            errors = exc.errors
        else:
            return redirect("closing:detail", project.pk, slug(found))
    return _render(
        request,
        ctx,
        "suno/closing/reopen.html",
        _context(
            ctx, project, **_month_context(found), period=period, reason=reason, errors=errors
        ),
    )


def _xlsx(content: bytes, stem: str) -> HttpResponse:
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(stem, ".xlsx", fallback="cierre")
    return response


@login_required(login_url="platform_login")
@require_GET
def snapshot_export(
    request: HttpRequest, project_id: UUID, month: str, file_month: str
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    if file_month != slug(found):
        raise Http404
    if not can_export_closing(ctx, project):
        raise PermissionDenied
    data = queries.current_data(ctx, project, found)
    period = _period(ctx, project, found)
    if data is None or period is None:
        raise Http404
    content = snapshot_workbook(data)
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CLOSING_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"kind": "snapshot", "month": found.isoformat(), "version": period.version},
        )
    return _xlsx(content, f"cierre-{project.code or project.name}-{slug(found)}-v{period.version}")


@login_required(login_url="platform_login")
@require_GET
def series_export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    if not can_export_closing(ctx, project):
        raise PermissionDenied
    content = series_workbook(queries.series(ctx, project))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CLOSING_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"kind": "series"},
        )
    return _xlsx(content, f"cierres-{project.code or project.name}")
