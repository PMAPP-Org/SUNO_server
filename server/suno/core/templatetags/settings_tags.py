"""Cabecera común de ⚙ Configuración (ADR-0057): nivel, pestañas y subpestañas.

`{% settings_nav "project" "general" %}` o `{% settings_nav "org" "correspondence" "types" %}`.
Solo pinta enlaces, calculados con `core/settings_nav.py` (las mismas políticas que las vistas):
no abre nada. En el nivel del proyecto usa `project` del contexto de la página (que su vista ya
validó); en el de la organización, el proyecto que nombra la barra, para el enlace «Del proyecto».
"""

from __future__ import annotations

from typing import Any

from django import template
from django.urls import reverse

from suno.core.context import web_request_context
from suno.core.project_scope import current_choice
from suno.core.settings_nav import (
    ORGANIZATION,
    PROJECT,
    correspondence_tabs,
    org_tabs,
    project_tabs,
    settings_projects,
)

register = template.Library()


@register.inclusion_tag("suno/settings/_nav.html", takes_context=True)
def settings_nav(context: Any, level: str, tab: str = "", sub: str = "") -> dict[str, Any]:
    request = context["request"]
    ctx = web_request_context(request)
    project = context.get("project") if level == PROJECT else current_choice(request).shown
    tabs_of_project = project_tabs(ctx, project) if project is not None else []
    if tabs_of_project and project is not None:
        project_url = reverse("settings:project", args=[project.pk])
    elif level != PROJECT and settings_projects(ctx):
        # Con «Todos» (o un proyecto sin pestañas), la portada pide elegir uno.
        project, project_url = None, reverse("settings:home")
    else:
        project, project_url = None, ""
    tabs_of_org = org_tabs(ctx)
    return {
        # Quien abre una página en solo lectura sin ninguna pestaña (⚑9) no ve la cabecera: su
        # «Configuración» le daría 403.
        "shown": bool(project_url or tabs_of_org),
        "level": level,
        "tab": tab,
        "sub": sub,
        "project": project,
        "project_url": project_url,
        "org_url": tabs_of_org[0].url if tabs_of_org else "",
        "tabs": tabs_of_project if level == PROJECT else tabs_of_org,
        "subtabs": (
            correspondence_tabs(ctx) if level == ORGANIZATION and tab == "correspondence" else []
        ),
    }


@register.simple_tag(takes_context=True)
def correspondence_settings(context: Any) -> bool:
    """¿Lleva la subnavegación de Correspondencia el enlace «Configuración»? Solo si hay alguna
    subpestaña que cambie algo (⚑9); quien solo lee no lo ve."""
    return bool(correspondence_tabs(web_request_context(context["request"])))
