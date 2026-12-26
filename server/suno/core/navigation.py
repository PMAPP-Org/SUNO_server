"""Estado de navegación derivado del mismo RequestContext que autoriza."""

from __future__ import annotations

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.policies import can_manage_organization, can_read_labor_registry
from suno.core.scoping import is_superuser


def platform_navigation(ctx: RequestContext) -> dict[str, bool]:
    found = {section: ctx.has_section_access(section) for section in Section.values}
    # "Usuarios y accesos": quien administra algún proyecto. Un acceso sin proyectos no abre nada.
    access = ctx.access_for(Section.USERS_ACCESS)
    found[Section.USERS_ACCESS] = (
        access is not None
        and ctx.is_member
        and (access.scope == AccessScope.ORGANIZATION or bool(access.project_ids))
    ) or is_superuser(ctx)
    # "Trabajadores" (costos, pieza 6d): solo con Mano de obra en toda la organización.
    found["LABOR_REGISTRY"] = can_read_labor_registry(ctx, ctx.org_id)
    # "Organización" (costos, pieza 7b, ⚑D2): solo quien administra la organización.
    found["ORGANIZATION"] = can_manage_organization(ctx, ctx.org_id)
    return found
