"""Estado de navegación derivado del mismo RequestContext que autoriza.

`platform_navigation` son las banderas por sección que usan las páginas (Inicio, Mapa, Mano de
obra) y el menú (`core/menu.py`, ADR-0058). Se memoriza en el contexto, que la web memoriza por
request: el menú y la vista no repiten la consulta del superusuario ni la de `settings_projects`.
La insignia de Correspondencia ya no va aquí: la calcula el menú, filtrada por la obra elegida.
"""

from __future__ import annotations

from typing import Any

from suno.core.access import Section
from suno.core.context import RequestContext
from suno.core.policies import can_read_labor_registry
from suno.core.settings_nav import can_open_access_page, has_settings


def _flags(ctx: RequestContext) -> dict[str, Any]:
    found: dict[str, Any] = {section: ctx.has_section_access(section) for section in Section.values}
    # "Usuarios y accesos": quien administra algún proyecto. Un acceso sin proyectos no abre nada.
    found[str(Section.USERS_ACCESS)] = can_open_access_page(ctx)
    # "Trabajadores" (costos, pieza 6d): solo con Mano de obra en toda la organización.
    found["LABOR_REGISTRY"] = can_read_labor_registry(ctx, ctx.org_id)
    # "⚙ Configuración" (ADR-0057): si la persona ve al menos una pestaña. "Organización"
    # (costos, pieza 7b) es ahora su pestaña General.
    found["SETTINGS"] = has_settings(ctx, access_page=found[str(Section.USERS_ACCESS)])
    return found


def platform_navigation(ctx: RequestContext) -> dict[str, Any]:
    return dict(ctx.resolve_entity("platform_navigation", lambda: _flags(ctx)))
