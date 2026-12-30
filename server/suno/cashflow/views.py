"""Pestaña "Flujo de caja" de la obra (costos, pieza 7b, spec 3).

Acceso: el de Costos (`get_costs_project`, 404 por RD-11); exportar pide `can_export_costs`
(403, ⚑D18). Se calcula al abrir, con corte hoy, como el Control.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET

from suno.closing.months import label
from suno.control.periods import PeriodRangeError, range_message
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import Project
from suno.core.policies import can_export_costs
from suno.costs.access import get_costs_project
from suno.projects.views import _ctx, _project_context, _render

from .calc import Cashflow, Deviation, deviation
from .chart import build_chart
from .export import workbook
from .loader import last_closed_cashflow, load_cashflow
from .summary import cashflow_cards, cashflow_notices

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TEMPLATE = "suno/cashflow/dashboard.html"


def _deviation(ctx: RequestContext, project: Project, flow: Cashflow) -> Deviation | None:
    found = last_closed_cashflow(ctx, project)
    return None if found is None else deviation(flow, *found)


@login_required(login_url="platform_login")
@require_GET
def dashboard(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    today = timezone.localdate()
    context: dict[str, Any] = {
        **_project_context(ctx, project),
        "tab": "cashflow",
        "header_cut": today,
        "can_export": can_export_costs(ctx, project),
    }
    try:
        flow = load_cashflow(ctx, project, today=today)
    except PeriodRangeError as exc:
        return _render(request, ctx, TEMPLATE, {**context, "range_error": range_message(exc)})
    found = _deviation(ctx, project, flow)
    ind = flow.indicators
    return _render(
        request,
        ctx,
        TEMPLATE,
        {
            **context,
            "flow": flow,
            "rows": [(label(row.month), row) for row in flow.rows],
            "next_months": [(label(month), total) for month, total in ind.next_months],
            "peak_label": label(ind.peak_month) if ind.peak_month else "",
            "deviation": found,
            "closed_label": label(found.closed_month) if found else "",
            "deviation_months": (
                f"{label(found.months[0])} a {label(found.months[-1])}" if found else ""
            ),
            "chart": build_chart(flow.rows),
            # D3 y D4 (ADR-0061): tarjetas arriba y la franja de avisos.
            "cards": cashflow_cards(flow),
            "notices": cashflow_notices(flow),
        },
    )


@login_required(login_url="platform_login")
@require_GET
def export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    if not can_export_costs(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    try:
        flow = load_cashflow(ctx, project, today=today)
    except PeriodRangeError:
        return redirect("cashflow:dashboard", project_id=project.pk)
    content = workbook(flow, _deviation(ctx, project, flow))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CASHFLOW_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"cut": today.isoformat(), "payment_days": flow.payment_days},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"flujo-{project.code or project.name}-{today:%Y-%m-%d}", ".xlsx", fallback="flujo"
    )
    return response
