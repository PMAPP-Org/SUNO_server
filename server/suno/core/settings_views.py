"""Entradas de ⚙ Configuración (ADR-0057): la portada de los dos niveles y las entradas del
proyecto y de Correspondencia, que llevan a la primera pestaña visible. Las pestañas son las
páginas de siempre (`core/settings_nav.py`); estas vistas no abren nada que ellas no abran."""

from __future__ import annotations

from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from suno.core.context import web_request_context
from suno.core.navigation import platform_navigation
from suno.core.policies import can_read_correspondence_directory
from suno.core.project_scope import project_choice
from suno.core.scoping import get_organization
from suno.core.settings_nav import (
    correspondence_tabs,
    org_tabs,
    project_denial,
    project_tabs,
    settings_projects,
)
from suno.projects.access import get_visible_project
from suno.projects.views import _ctx as projects_ctx


@login_required(login_url="platform_login")
@require_GET
def home(request: HttpRequest) -> HttpResponse:
    """La portada. Del proyecto: el elegido en la barra (o el único); con «Todos», la lista de
    proyectos con alguna pestaña para elegir uno. Sin ninguna pestaña: 403, como «Organización»."""
    ctx = web_request_context(request)
    if not ctx.is_member:
        raise PermissionDenied
    organization_tabs = org_tabs(ctx)
    chosen = project_choice(request, ctx).shown
    tabs = project_tabs(ctx, chosen) if chosen is not None else []
    choices = () if tabs else settings_projects(ctx)
    if not organization_tabs and not tabs and not choices:
        raise PermissionDenied
    return render(
        request,
        "suno/settings/home.html",
        {
            "organization": get_organization(ctx),
            "navigation": platform_navigation(ctx),
            "sidebar_active": "settings",
            "project": chosen if tabs else None,
            "project_tabs": tabs,
            "projects": choices,
            "org_tabs": organization_tabs,
        },
    )


@login_required(login_url="platform_login")
@require_GET
def project(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Entrada del proyecto: su primera pestaña. Los códigos son los de sus páginas (⚑4): 403
    sin Proyectos (`projects._ctx`), 404 si el proyecto es de otra organización o no lo ve, y si
    lo ve pero no tiene pestañas, 404 cuando las dos pestañas darían 404 y si no 403
    (`project_denial`)."""
    ctx = projects_ctx(request)
    found = get_visible_project(ctx, project_id)
    tabs = project_tabs(ctx, found)
    if not tabs:
        if project_denial(ctx, found) == 404:
            raise Http404
        raise PermissionDenied
    return redirect(tabs[0].url)


@login_required(login_url="platform_login")
@require_GET
def correspondence(request: HttpRequest) -> HttpResponse:
    """Entrada de Correspondencia de la organización: su primera subpestaña (404 sin un rol de la
    sección, como `org_views._ctx`). Quien solo lee (sin subpestañas, ⚑9) sigue llegando a los
    Tipos de comunicación en solo lectura, como antes: un enlace guardado no se rompe."""
    ctx = web_request_context(request)
    tabs = correspondence_tabs(ctx)
    if tabs:
        return redirect(tabs[0].url)
    if can_read_correspondence_directory(ctx, ctx.org_id):
        return redirect("correspondence_org:types")
    raise Http404
