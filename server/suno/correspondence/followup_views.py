"""Páginas del seguimiento de la organización (correspondencia C4a, spec 3 y 5.5): "Mis
pendientes", la lista completa con su Excel y la pestaña "Seguimiento".

Las abre cualquier rol de la sección (`org_views._ctx`: si no, 404). Cada fila respeta el alcance
por proyecto (`readable_projects`, en `followup_queries`). SUNO no envía correos: esta página es
el resumen diario (decisiones 1 y 2 de la spec).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import Communication, CorrespondenceEntity, Direction
from suno.core.policies import can_export_correspondence, can_manage_correspondence_followup
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .assignees import correspondence_people
from .common import CorrespondenceRejected
from .export import MAX_EXPORT_ROWS, followup_workbook
from .followup import set_org_settings
from .followup_queries import (
    LIST_STATES,
    FollowupFilters,
    followup_rows,
    followup_summary,
    load_settings,
)
from .followup_rules import STALE, FollowupSettings, followup_signal
from .forms import FollowupSettingsForm
from .org_views import _ctx, _page
from .queries import PAGE_SIZE, counterpart
from .states import OBLIGATION_LABELS, STATE_LABELS, obligation
from .views import XLSX_TYPE


def _row(row: Communication, today: date, settings: FollowupSettings) -> tuple[Any, ...]:
    """Fila de la tabla: comunicación, contraparte, sentido de la obligación, semáforo, estado
    y responsable efectivo."""
    state = str(getattr(row, "state", ""))
    return (
        row,
        counterpart(row),
        OBLIGATION_LABELS[obligation(row.direction)] if row.requires_response else "Informativa",
        followup_signal(state, row.response_due_on, today, settings),
        STATE_LABELS[state],
        row.assignee if getattr(row, "fu_assignee", None) else None,
    )


@login_required(login_url="platform_login")
@require_GET
def followup(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    today = timezone.localdate()
    summary = followup_summary(ctx, today)
    return _page(
        request,
        ctx,
        "suno/correspondence/followup.html",
        today=today,
        summary=summary,
        sections=[
            (section, [_row(row, today, summary.settings) for row in section.rows])
            for section in summary.sections
        ],
    )


def _list_states(settings: FollowupSettings) -> dict[str, str]:
    days = settings.stale_after_business_days
    return {**LIST_STATES, STALE: f"Vencida hace {days} o más días hábiles"}


@login_required(login_url="platform_login")
@require_GET
def followup_list(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = FollowupFilters.from_query(request.GET)
    projects = list(readable_projects(ctx).order_by("name"))
    page = Paginator(followup_rows(ctx, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    return _page(
        request,
        ctx,
        "suno/correspondence/followup_list.html",
        filters=filters,
        page=page,
        rows=[_row(row, today, settings) for row in page.object_list],
        projects=projects,
        people=[
            (str(user.pk), str(user)) for user in correspondence_people(ctx, readable_projects(ctx))
        ],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        directions=Direction.choices,
        states=_list_states(settings),
        can_export=any(can_export_correspondence(ctx, project) for project in projects),
    )


@login_required(login_url="platform_login")
@require_GET
def followup_export(request: HttpRequest) -> HttpResponse:
    """La lista en Excel, solo de las obras donde el usuario exporta (⚑D12). Queda en la
    auditoría."""
    ctx: RequestContext = _ctx(request)
    allowed = [p.pk for p in readable_projects(ctx) if can_export_correspondence(ctx, p)]
    if not allowed:
        raise PermissionDenied
    today = timezone.localdate()
    filters = FollowupFilters.from_query(request.GET)
    rows = followup_rows(ctx, filters, today).filter(project__in=allowed)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} comunicaciones: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence_org:followup_list")
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = followup_workbook(list(rows), today, load_settings(ctx))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXPORTED,
            target=f"organization:{ctx.org_id}",
            metadata={"rows": count, "filters": filters.query, "view": "pendientes"},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"pendientes-correspondencia-{today:%Y-%m-%d}", ".xlsx", fallback="pendientes"
    )
    return response


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def followup_settings(request: HttpRequest) -> HttpResponse:
    """Pestaña "Seguimiento" (⚑D21): el Gestor de toda la organización."""
    ctx = _ctx(request)
    if not can_manage_correspondence_followup(ctx, ctx.org_id):
        raise PermissionDenied
    errors: list[str] = []
    if request.method == "POST":
        form = FollowupSettingsForm(request.POST)
        if form.is_valid():
            try:
                set_org_settings(ctx, form.to_settings())
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Seguimiento guardado.")
                return redirect("correspondence_org:followup_settings")
    else:
        form = FollowupSettingsForm(initial=asdict(load_settings(ctx)))
    return _page(
        request, ctx, "suno/correspondence/followup_settings.html", form=form, errors=errors
    )
