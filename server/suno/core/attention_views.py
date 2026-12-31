"""`/plataforma/por-atender/`: la página de la campana (ADR-0063). Lo de todas las obras que la
persona puede elegir en la barra, agrupado por obra, solo con lo que esa persona puede abrir."""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from suno.core.attention import attention, total
from suno.core.context import web_request_context
from suno.core.navigation import platform_navigation
from suno.core.project_scope import project_choice
from suno.core.scoping import get_organization


@login_required(login_url="platform_login")
@require_GET
def attention_page(request: HttpRequest) -> HttpResponse:
    ctx = web_request_context(request)
    if not ctx.is_member:
        raise PermissionDenied
    groups = attention(ctx, project_choice(request, ctx).projects)
    return render(
        request,
        "suno/attention.html",
        {
            "organization": get_organization(ctx),
            "navigation": platform_navigation(ctx),
            "sidebar_active": "attention",
            "groups": groups,
            "attention_total": total(groups),
        },
    )
