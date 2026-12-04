"""Vista de la organización "Cierres" (costos, pieza 7a, spec 3.2).

La ve quien tiene la sección Costos (si no, 404); las filas son las obras cuyos costos lee. Los
bloqueantes se calculan solo para el mes elegido (`?mes=`, por defecto el último terminado, ⚑D23).
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from suno.core.access import Section
from suno.core.context import RequestContext
from suno.core.policies import can_read_closing
from suno.projects.access import visible_projects
from suno.projects.views import _ctx, _render

from .months import add_months, label, month_start, parse_slug
from .queries import org_matrix
from .services import CloseOutcome, close_many
from .views import FIRST_YEAR


def _org_ctx(request: HttpRequest) -> RequestContext:
    ctx = _ctx(request)
    if not ctx.has_section_access(Section.COSTS):
        raise Http404
    return ctx


def _last_finished() -> date:
    return add_months(month_start(timezone.localdate()), -1)


def _chosen(text: str | None) -> date:
    """El mes pedido si es válido, de `FIRST_YEAR` en adelante y ya terminado; si no, el último
    terminado."""
    found = parse_slug(text or "")
    last = _last_finished()
    if found is None or found.year < FIRST_YEAR or found > last:
        return last
    return found


def _uuids(values: list[str]) -> list[UUID]:
    found = []
    for value in values:
        try:
            found.append(UUID(value))
        except ValueError:
            continue
    return found


def _page(
    request: HttpRequest,
    ctx: RequestContext,
    month: date,
    outcomes: list[CloseOutcome] | None = None,
) -> HttpResponse:
    until = _chosen(request.GET.get("hasta")) if request.GET.get("hasta") else _last_finished()
    matrix = org_matrix(ctx, until=max(until, month), month=month)
    return _render(
        request,
        ctx,
        "suno/closing/org.html",
        {
            "sidebar_active": "closing",
            "matrix": matrix,
            "month": month,
            "month_label": label(month),
            "month_labels": [label(m) for m in matrix.months],
            "month_options": [(m, label(m)) for m in reversed(matrix.months)],
            "outcomes": outcomes or [],
        },
    )


@login_required(login_url="platform_login")
@require_GET
def matrix(request: HttpRequest) -> HttpResponse:
    ctx = _org_ctx(request)
    return _page(request, ctx, _chosen(request.GET.get("mes")))


@login_required(login_url="platform_login")
@require_POST
def close_selected(request: HttpRequest) -> HttpResponse:
    """Cada obra en su propia transacción (⚑D31); el resultado se muestra en la misma página. Los
    identificadores que no son obras visibles con costos legibles se ignoran (IDOR); las que lee
    pero no puede aprobar quedan rechazadas con su motivo (`close_many`)."""
    ctx = _org_ctx(request)
    month = _chosen(request.POST.get("mes"))
    wanted = _uuids(request.POST.getlist("obras"))
    projects = [
        project
        for project in visible_projects(ctx).filter(pk__in=wanted).order_by("name")
        if can_read_closing(ctx, project)
    ]
    outcomes = close_many(ctx, projects, month)
    return _page(request, ctx, month, outcomes)
