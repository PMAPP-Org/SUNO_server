"""Elegidor de obra del menú lateral (ADR-0058).

`/plataforma/elegir-obra/<herramienta>/`: la entrada de una herramienta que solo existe por obra
cuando la barra está en «Todos». Lista **solo** las obras de la barra donde esa herramienta abre
(las mismas comprobaciones de su vista, `core/menu.py`); elegir una abre la herramienta, y la
página de la obra fija la elección de la barra (ADR-0056 ⚑6). Con una obra elegida que la abre,
o con una sola obra posible, redirige directo. Sin ninguna, 404 (como la herramienta).
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from suno.core.context import web_request_context
from suno.core.menu import BY_SLUG, projects_for
from suno.core.navigation import platform_navigation
from suno.core.project_scope import project_choice
from suno.core.scoping import get_organization


@login_required(login_url="platform_login")
@require_GET
def pick_project(request: HttpRequest, slug: str) -> HttpResponse:
    ctx = web_request_context(request)
    if not ctx.is_member:
        raise PermissionDenied
    tool = BY_SLUG.get(slug)
    if tool is None:
        raise Http404
    choice = project_choice(request, ctx)
    if choice.selected is not None and tool.opens_in(ctx, choice.selected):
        return redirect(tool.project_url(choice.selected))
    found = projects_for(ctx, choice, tool)
    if not found:
        raise Http404
    if len(found) == 1:
        return redirect(tool.project_url(found[0]))
    return render(
        request,
        "suno/projects/pick.html",
        {
            "organization": get_organization(ctx),
            "navigation": platform_navigation(ctx),
            "tool": tool,
            "choices": [(project, tool.project_url(project)) for project in found],
        },
    )
