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
from suno.core.project_scope import selected_project
from suno.projects.access import visible_projects
from suno.projects.views import _ctx, _render

from .months import add_months, label, month_start, parse_slug, slug
from .queries import org_matrix
from .services import CloseOutcome, close_many
from .views import FIRST_YEAR

INVALID_MONTH = "El mes no es válido."


def _org_ctx(request: HttpRequest) -> RequestContext:
    ctx = _ctx(request)
    if not ctx.has_section_access(Section.COSTS):
        raise Http404
    return ctx


def _last_finished() -> date:
    return add_months(month_start(timezone.localdate()), -1)


def _valid(text: str | None) -> date | None:
    """El mes pedido si es `AAAA-MM`, de `FIRST_YEAR` en adelante y ya terminado; si no, `None`."""
    found = parse_slug(text or "")
    if found is None or found.year < FIRST_YEAR or found > _last_finished():
        return None
    return found


def _chosen(text: str | None) -> date:
    """Para mirar (GET): el mes pedido si es válido; si no, el último terminado."""
    return _valid(text) or _last_finished()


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
    *,
    error: str = "",
) -> HttpResponse:
    asked = request.GET.get("hasta")
    until = _chosen(asked) if asked else _last_finished()
    # Selector global (ADR-0056): con un proyecto, solo su fila.
    chosen = selected_project(request, ctx)
    matrix = org_matrix(
        ctx, until=max(until, month), month=month, only=chosen.pk if chosen is not None else None
    )
    # El mes elegido puede quedar fuera de los 12 de la tabla: igual se ofrece (y se marca).
    options = sorted({*matrix.months, month}, reverse=True)
    response = _render(
        request,
        ctx,
        "suno/closing/org.html",
        {
            "sidebar_active": "cost_control",
            "matrix": matrix,
            "month": month,
            "month_label": label(month),
            "month_labels": [label(m) for m in matrix.months],
            "month_options": [(m, label(m)) for m in options],
            # `hasta` se conserva al cambiar de mes solo si vino en la URL.
            "until_slug": slug(until) if asked else "",
            "outcomes": outcomes or [],
            "error": error,
        },
    )
    if error:
        response.status_code = 400
    return response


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
    month = _valid(request.POST.get("mes"))
    if month is None:
        # Un mes inválido, en curso, futuro o anterior a FIRST_YEAR no cae en otro mes: el lote
        # se rechaza entero, sin cerrar nada.
        return _page(request, ctx, _last_finished(), error=INVALID_MONTH)
    wanted = _uuids(request.POST.getlist("obras"))
    projects = [
        project
        for project in visible_projects(ctx).filter(pk__in=wanted).order_by("name")
        if can_read_closing(ctx, project)
    ]
    outcomes = close_many(ctx, projects, month)
    return _page(request, ctx, month, outcomes)
