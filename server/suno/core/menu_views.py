"""Entrada de una herramienta de obra con la barra en «Todos» (ADR-0058, ADR-0059).

`/plataforma/elegir-obra/<herramienta>/` abre la herramienta, en este orden:

1. en la obra elegida en la barra, si abre ahí;
2. en la **última obra** elegida, si abre ahí (como Procore o ACC), salvo con `?elegir=1`,
   que pide quien acaba de pasar a «Todos» desde una obra;
3. en la única obra donde abre, si hay una sola.

Si no, la página pide elegir la obra **en la barra superior** (resaltada) y nombra, como texto,
las obras donde la herramienta abre: un solo selector, el de la barra. Las comprobaciones son las
de la vista (`core/menu.py`). Sin ninguna obra posible, 404 (como la herramienta).
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET

from suno.core.context import web_request_context
from suno.core.menu import BY_SLUG, PICK_ASK, projects_for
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
    last = choice.last
    if last is not None and request.GET.get(PICK_ASK) != "1" and tool.opens_in(ctx, last):
        return redirect(tool.project_url(last))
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
            "choices": found,
            "highlight_selector": True,
        },
    )
