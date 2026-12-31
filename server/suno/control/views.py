"""Página "Control" del proyecto (costos, pieza 5): valor planeado, valor ganado y curva S.

Mismo acceso que la Matriz (`get_matrix_project`: quien ve presupuestos; el agente de campo
recibe 404). Exportar pide además `can_export_budgets` y queda en la auditoría
(`control.exported`).

Costos, pieza 6a: la fila de costo, la serie AC, sus columnas y el orden por CPI solo para quien
lee costos del proyecto (`can_read_costs`); quien no, ve el control de cronograma como antes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from suno.closing.queries import live_range, official_link
from suno.contracts.queries import committed_by_item
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.download import content_disposition
from suno.core.policies import can_export_budgets, can_read_costs
from suno.materials.queries import stock_value
from suno.matrix.access import get_matrix_project
from suno.projects.views import _ctx, _parse_date, _project_context, _render

from .chart import build_s_curve
from .detail import control_detail
from .earned_value import BreakdownRow, ControlResult, compute, worst_cost_first
from .export import control_workbook
from .loader import load_control_input
from .periods import DEFAULT_KIND, PERIOD_KINDS, PeriodRangeError, range_message
from .summary import control_cards, control_notices

BREAKDOWN_TABS = {
    "capitulo": "Por capítulo",
    "item": "Por ítem",
    "tarea": "Por tarea",
    "ubicacion": "Por ubicación",
}
DEFAULT_TAB = "capitulo"
ORDERS = {"spi": "cronograma (SPI)", "cpi": "costo (CPI)"}
DEFAULT_ORDER = "spi"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass(frozen=True)
class Options:
    cut: date
    kind: str
    tab: str
    order: str = DEFAULT_ORDER

    @property
    def query(self) -> str:
        """Corte y periodo, para la exportación."""
        return urlencode({"corte": self.cut.isoformat(), "periodo": self.kind})

    @property
    def listing(self) -> str:
        """Corte, periodo y orden (si no es el de por defecto), para las pestañas del desglose."""
        values = {"corte": self.cut.isoformat(), "periodo": self.kind}
        if self.order != DEFAULT_ORDER:
            values["orden"] = self.order
        return urlencode(values)


def _options(request: HttpRequest, *, costs: bool) -> Options:
    kind = request.GET.get("periodo", "")
    tab = request.GET.get("desglose", "")
    order = request.GET.get("orden", "")
    return Options(
        cut=_parse_date(request.GET.get("corte")) or timezone.localdate(),
        kind=kind if kind in PERIOD_KINDS else DEFAULT_KIND,
        tab=tab if tab in BREAKDOWN_TABS else DEFAULT_TAB,
        order=order if costs and order in ORDERS else DEFAULT_ORDER,
    )


def _breakdown(result: ControlResult, tab: str, order: str) -> tuple[BreakdownRow, ...]:
    rows = {
        "tarea": result.by_task,
        "ubicacion": result.by_location,
        "item": result.by_item,
    }.get(tab, result.by_chapter)
    return worst_cost_first(rows) if order == "cpi" else rows


@login_required(login_url="platform_login")
@require_http_methods(["GET"])
def dashboard(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_matrix_project(ctx, project_id)
    costs = can_read_costs(ctx, project)
    options = _options(request, costs=costs)
    result: ControlResult | None = None
    error = ""
    try:
        result = compute(
            load_control_input(ctx, project, cut=options.cut, kind=options.kind, costs=costs)
        )
    except PeriodRangeError as exc:
        error = range_message(exc)
    rows = _breakdown(result, options.tab, options.order) if result else ()
    committed = (
        committed_by_item(ctx, project) if costs and options.tab == "item" and result else {}
    )
    stock = stock_value(ctx, project) if costs and options.tab == "item" and result else None
    over_budget = [
        row.label
        for row in rows
        if row.item_id is not None and committed.get(row.item_id, Decimal(0)) > row.bac
    ]
    # Pieza 7a: los cuatro EAC con su rango y, si el corte cae en un mes cerrado, la foto
    # oficial (lo de esta página es el cálculo vivo; ⚑D11). Sin costo al corte no hay rango:
    # la tarjeta no lo anuncia y la tabla no se pinta.
    estimates = (
        live_range(ctx, project, result)
        if costs and result and result.cost and not result.cost.empty
        else None
    )
    # El aviso de borradores enlaza al libro solo para quien lo puede abrir (lee costos).
    drafts = f"{reverse('costs:list', args=[project.pk])}?estado=draft" if costs else ""
    return _render(
        request,
        ctx,
        "suno/control/dashboard.html",
        {
            **_project_context(ctx, project),
            "header_cut": options.cut,
            "options": options,
            "period_kinds": PERIOD_KINDS,
            "tabs": BREAKDOWN_TABS,
            "orders": ORDERS,
            "result": result,
            "rows": [(row, committed.get(row.item_id) if row.item_id else None) for row in rows],
            "show_committed": bool(costs and options.tab == "item"),
            "committed_over_budget": over_budget,
            "stock_value": stock,
            "curve": build_s_curve(result.periods, result.indicators.bac) if result else None,
            "can_export_control": can_export_budgets(ctx, ctx.org_id),
            "error": error,
            "estimates": estimates,
            # D3 y D4 (ADR-0061): las tarjetas de arriba y la franja de avisos bajo las pestañas.
            "cards": control_cards(result, estimates),
            # E3c: «Ver detalle» en bloques por pregunta.
            "detail": control_detail(result, estimates),
            "notices": control_notices(
                result, committed_over_budget=over_budget, drafts_url=drafts
            ),
            "official": official_link(ctx, project, options.cut) if costs else None,
        },
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET"])
def export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Periodos y desglose del corte, en Excel (auditado, como la comparación del presupuesto)."""
    ctx = _ctx(request)
    project = get_matrix_project(ctx, project_id)
    costs = can_read_costs(ctx, project)
    if not can_export_budgets(ctx, ctx.org_id):
        raise PermissionDenied
    options = _options(request, costs=costs)
    try:
        result = compute(
            load_control_input(ctx, project, cut=options.cut, kind=options.kind, costs=costs)
        )
    except PeriodRangeError as exc:
        return HttpResponse(
            range_message(exc), status=400, content_type="text/plain; charset=utf-8"
        )
    content = control_workbook(result)
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CONTROL_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"cut": options.cut.isoformat(), "period": options.kind},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"control-{project.code or project.name}-{options.cut.isoformat()}",
        ".xlsx",
        fallback="control",
    )
    return response
