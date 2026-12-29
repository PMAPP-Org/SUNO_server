"""Páginas del seguimiento de la organización (correspondencia C4a, spec 3 y 5.5): "Mis
pendientes", la lista completa con su Excel y la pestaña "Seguimiento".

Las abre cualquier rol de la sección (`org_views._ctx`: si no, 404). Cada fila respeta el alcance
por proyecto (`readable_projects`, en `followup_queries`). SUNO no envía correos: esta página es
el resumen diario (decisiones 1 y 2 de la spec).
"""

from __future__ import annotations

from dataclasses import asdict, replace
from datetime import date
from typing import NamedTuple

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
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
from suno.core.models import AppUser, Communication, CorrespondenceEntity, Deliverable
from suno.core.policies import can_export_correspondence, can_manage_correspondence_followup
from suno.core.project_scope import page_project_filter, selected_project
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .assignees import correspondence_people
from .common import CorrespondenceRejected
from .deliverable_rules import OBLIGATION_LABELS as DELIVERABLE_OBLIGATIONS
from .deliverable_rules import STATE_LABELS as DELIVERABLE_STATES
from .export import MAX_EXPORT_ROWS, followup_workbook
from .followup import set_org_settings
from .followup_queries import (
    CLASSES,
    LIST_STATES,
    FollowupFilters,
    followup_summary,
    load_settings,
    pending_key,
    pending_page,
    pending_querysets,
)
from .followup_rules import STALE, FollowupSettings, Signal, followup_signal
from .forms import FollowupSettingsForm
from .org_views import _ctx, _page
from .queries import counterpart
from .states import INBOUND, OBLIGATION_LABELS, OUTBOUND, STATE_LABELS, obligation
from .views import XLSX_TYPE


class PendingLine(NamedTuple):
    """Una fila de "Mis pendientes" o de la lista (C4b): una comunicación o un entregable. El
    índice 0 es el objeto, como en C4a."""

    item: Communication | Deliverable
    party: str
    obligation: str
    signal: Signal | None
    state_label: str
    assignee: AppUser | None
    is_deliverable: bool
    number: str
    subject: str
    due: date | None
    kind_label: str


def pending_line(
    row: Communication | Deliverable, today: date, settings: FollowupSettings
) -> PendingLine:
    state = str(getattr(row, "state", ""))
    assignee = row.assignee if getattr(row, "fu_assignee", None) else None
    if isinstance(row, Deliverable):
        return PendingLine(
            item=row,
            party=row.counterpart_entity.name,
            obligation=DELIVERABLE_OBLIGATIONS[row.direction],
            signal=followup_signal(state, row.due_on, today, settings, masculine=True),
            state_label=DELIVERABLE_STATES[state],
            assignee=assignee,
            is_deliverable=True,
            number=row.code,
            subject=row.title,
            due=row.due_on,
            kind_label="Entregable",
        )
    return PendingLine(
        item=row,
        party=counterpart(row),
        obligation=OBLIGATION_LABELS[obligation(row.direction)]
        if row.requires_response
        else "Informativa",
        signal=followup_signal(state, row.response_due_on, today, settings),
        state_label=STATE_LABELS[state],
        assignee=assignee,
        is_deliverable=False,
        number=row.filing_number,
        subject=row.subject,
        due=row.response_due_on,
        kind_label="Respuesta",
    )


def _filters(request: HttpRequest, ctx: RequestContext, *, follow: bool = True) -> FollowupFilters:
    """Los filtros de la URL. Si no traen `obra`, la del selector global (ADR-0056): así la
    lista, su filtro y el enlace al Excel muestran el proyecto elegido. Si la traen, mueve la
    barra, y una obra ilegible o que no se puede elegir se ignora (la de la barra, ADR-0058 ⚑9).
    La exportación no mueve la barra (`follow=False`)."""
    filters = FollowupFilters.from_query(request.GET)
    if "obra" in request.GET:
        project = page_project_filter(request, ctx, request.GET.get("obra", ""), follow=follow)
    else:
        project = selected_project(request, ctx)
    return replace(filters, project_id=project.pk if project is not None else None)


#: El filtro "Sentido" habla de la obligación (⚑D22); en la URL siguen IN y OUT.
DIRECTIONS = [(INBOUND, "Debemos"), (OUTBOUND, "Nos deben")]


@login_required(login_url="platform_login")
@require_GET
def followup(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    today = timezone.localdate()
    project = selected_project(request, ctx)
    summary = followup_summary(ctx, today, project.pk if project is not None else None)
    return _page(
        request,
        ctx,
        "suno/correspondence/followup.html",
        today=today,
        summary=summary,
        sections=[
            (section, [pending_line(row, today, summary.settings) for row in section.rows])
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
    filters = _filters(request, ctx)
    projects = list(readable_projects(ctx).order_by("name"))
    page, items = pending_page(ctx, filters, today, request.GET.get("pagina"))
    return _page(
        request,
        ctx,
        "suno/correspondence/followup_list.html",
        filters=filters,
        page=page,
        rows=[pending_line(row, today, settings) for row in items],
        projects=projects,
        people=[
            (str(user.pk), str(user)) for user in correspondence_people(ctx, readable_projects(ctx))
        ],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        directions=DIRECTIONS,
        classes=CLASSES,
        states=_list_states(settings),
        can_export=any(can_export_correspondence(ctx, project) for project in projects),
    )


@login_required(login_url="platform_login")
@require_GET
def followup_export(request: HttpRequest) -> HttpResponse:
    """La lista en Excel, con las dos clases, solo de las obras donde el usuario exporta (⚑D12
    de C4a, ⚑D23). Queda en la auditoría."""
    ctx: RequestContext = _ctx(request)
    allowed = [p.pk for p in readable_projects(ctx) if can_export_correspondence(ctx, p)]
    if not allowed:
        raise PermissionDenied
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = _filters(request, ctx, follow=False)
    parts = [
        rows.filter(project__in=allowed)
        for rows in pending_querysets(ctx, filters, today, settings)
        if rows is not None
    ]
    count = sum(part.count() for part in parts)
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} pendientes: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence_org:followup_list")
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    rows = sorted((row for part in parts for row in part), key=pending_key)
    content = followup_workbook(rows, today, settings)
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
        request,
        ctx,
        "suno/correspondence/followup_settings.html",
        form=form,
        errors=errors,
        sidebar_active="settings",
    )
