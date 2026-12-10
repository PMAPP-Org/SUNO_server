"""Pestaña "Correspondencia" de la obra (correspondencia C1, spec 5).

Acceso: `get_correspondence_project` (404 sin la sección o sin alcance, RD-11); cada acción pide
su política (403). Formularios sin JavaScript (ADR-0020, ⚑D11).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import CommunicationType, CorrespondenceEntity, Direction, Project
from suno.core.policies import (
    can_create_correspondence,
    can_export_correspondence,
    can_manage_correspondence_terms,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _project_context, _render

from .access import get_correspondence_project
from .export import MAX_EXPORT_ROWS, register_workbook
from .queries import PAGE_SIZE, RegisterFilters, counterpart, dashboard, register_rows
from .states import STATE_LABELS

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _context(ctx: RequestContext, project: Project) -> dict[str, Any]:
    """Lo común de las páginas de la pestaña. Claves propias: `_project_context` ya usa
    `can_export` y `can_manage` para el cronograma."""
    return {
        **_project_context(ctx, project),
        "tab": "correspondence",
        "header_cut": timezone.localdate(),
        "can_create_correspondence": can_create_correspondence(ctx, project),
        "can_export_correspondence": can_export_correspondence(ctx, project),
        "can_manage_terms": can_manage_correspondence_terms(ctx, project),
    }


@login_required(login_url="platform_login")
@require_GET
def register_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    filters = RegisterFilters.from_query(request.GET)
    page = Paginator(register_rows(ctx, project, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    rows = []
    for row in page.object_list:
        state = str(getattr(row, "state", ""))
        rows.append((row, counterpart(row), state, STATE_LABELS[state]))
    return _render(
        request,
        ctx,
        "suno/correspondence/list.html",
        {
            **_context(ctx, project),
            "sub": "list",
            "board": dashboard(ctx, project, today),
            "filters": filters,
            "page": page,
            "rows": rows,
            "state_labels": STATE_LABELS,
            "types": scoped_qs(ctx, CommunicationType).order_by("name"),
            "entities": scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
            "directions": Direction.choices,
        },
    )


@login_required(login_url="platform_login")
@require_GET
def export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_export_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    filters = RegisterFilters.from_query(request.GET)
    rows = register_rows(ctx, project, filters, today)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} comunicaciones: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = f"/plataforma/proyectos/{project.pk}/correspondencia/"
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = register_workbook(list(rows))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"rows": count, "filters": filters.query},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"correspondencia-{project.code or project.name}-{today:%Y-%m-%d}",
        ".xlsx",
        fallback="correspondencia",
    )
    return response
