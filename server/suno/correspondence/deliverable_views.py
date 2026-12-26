"""Pestaña "Entregables" de la obra (correspondencia C4b, spec 3).

Acceso: `get_correspondence_project` (404 sin la sección o sin alcance, RD-11); cada acción pide
su política (403) y cada objeto de la URL se busca en la obra (404, IDOR). Formularios sin
JavaScript (ADR-0020). Caminos cortos (condición del usuario): la lista abre en "Abiertos" por
fecha, "Nuevo entregable" pide tres campos y lo demás va en "Más opciones".
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import (
    CorrespondenceEntity,
    Deliverable,
    DeliverableDirection,
    DeliverableOrigin,
    Project,
)
from suno.core.policies import (
    can_create_deliverable,
    can_export_correspondence,
    can_manage_deliverables,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _render

from .access import get_correspondence_project
from .assignees import assignable_users
from .deliverable_calendar import month_calendar, month_of
from .deliverable_queries import (
    LIST_STATES,
    DeliverableFilters,
    deliverable_rows,
    series_of_project,
)
from .deliverable_rules import STATE_LABELS
from .export import MAX_EXPORT_ROWS, deliverables_workbook
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, followup_signal
from .queries import PAGE_SIZE
from .views import XLSX_TYPE, _context


def _page(
    request: HttpRequest, ctx: RequestContext, project: Project, template: str, **extra: Any
) -> HttpResponse:
    """Lo común de las páginas de entregables: la pestaña de Correspondencia de la obra."""
    return _render(
        request,
        ctx,
        template,
        {
            **_context(ctx, project),
            "sub": "deliverables",
            "can_create_deliverable": can_create_deliverable(ctx, project),
            "can_manage_deliverables": can_manage_deliverables(ctx, project),
            **extra,
        },
    )


def _line(row: Deliverable, today: date, settings: FollowupSettings) -> tuple[Any, ...]:
    """Fila de la lista: entregable, estado, semáforo, responsable efectivo y corrimiento."""
    state = str(getattr(row, "state", ""))
    return (
        row,
        STATE_LABELS[state],
        followup_signal(state, row.due_on, today, settings, masculine=True),
        row.assignee if getattr(row, "fu_assignee", None) else None,
        (row.due_on - row.baseline_due_on).days,
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = DeliverableFilters.from_query(request.GET)
    page = Paginator(deliverable_rows(ctx, project, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverables.html",
        view="list",
        filters=filters,
        page=page,
        rows=[_line(row, today, settings) for row in page.object_list],
        states=LIST_STATES,
        directions=DeliverableDirection.choices,
        origins=DeliverableOrigin.choices,
        people=[(str(user.pk), str(user)) for user in assignable_users(ctx, project)],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        series=series_of_project(ctx, project),
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """El Excel de la lista (spec 3.1, ⚑D30): Gestor y Consulta. Queda en la auditoría."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_export_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    filters = DeliverableFilters.from_query(request.GET)
    rows = deliverable_rows(ctx, project, filters, today)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} entregables: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence:deliverables", args=[project.pk])
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = deliverables_workbook(list(rows))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.DELIVERABLE_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"rows": count, "filters": filters.query},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"entregables-{project.code or project.name}-{today:%Y-%m-%d}",
        ".xlsx",
        fallback="entregables",
    )
    return response


@login_required(login_url="platform_login")
@require_GET
def deliverable_calendar(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """El mes de la obra (spec 3.2, ⚑D25): `?mes=AAAA-MM`; sin valor o ilegible, el de hoy."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    first = month_of(request.GET.get("mes"), today)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_calendar.html",
        view="calendar",
        month=month_calendar(ctx, project, first, today, load_settings(ctx)),
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Provisional: la Task 12 la reemplaza."""
    return redirect("correspondence:deliverables", project_id)


@login_required(login_url="platform_login")
@require_GET
def series_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Provisional: la Task 13 la reemplaza."""
    return redirect("correspondence:deliverables", project_id)


@login_required(login_url="platform_login")
@require_GET
def deliverable_detail(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID
) -> HttpResponse:
    """Provisional: la Task 12 la reemplaza."""
    return redirect("correspondence:deliverables", project_id)
