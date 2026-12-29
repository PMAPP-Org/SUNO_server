"""Subnavegación del área en el encabezado del proyecto (ADR-0058 ⚑5).

`{% project_area_nav tab %}` pinta las herramientas de la obra del área de la página (p. ej.
dentro de Costos: Presupuestos · Matriz · Control · …), con las mismas comprobaciones del menú
(`core/menu.py`). Usa el `project` del contexto, que la vista ya validó. Solo pinta enlaces.
"""

from __future__ import annotations

from typing import Any

from django import template

from suno.core.context import web_request_context
from suno.core.menu import project_areas

register = template.Library()


@register.inclusion_tag("suno/projects/_area_nav.html", takes_context=True)
def project_area_nav(context: Any, tab: str = "") -> dict[str, Any]:
    project = context.get("project")
    area = None
    if project is not None and tab:
        ctx = web_request_context(context["request"])
        area = next((found for found in project_areas(ctx, project) if tab in found.keys), None)
    return {"area": area if area is not None and len(area.tabs) > 1 else None, "tab": tab}
