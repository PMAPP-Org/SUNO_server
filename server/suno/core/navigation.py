"""Estado de navegación derivado del mismo RequestContext que autoriza."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.policies import can_manage_organization, can_read_labor_registry
from suno.core.scoping import is_superuser
from suno.correspondence.followup_queries import urgent_count

logger = logging.getLogger(__name__)


def _correspondence_urgent(ctx: RequestContext) -> int | None:
    """Pendientes urgentes de correspondencia (pieza C4a, spec 4). Si falla, el menú sale sin
    número. El punto de guardado evita que un error de la BD deje abortada la transacción de
    quien pinta la página (⚑D9)."""
    try:
        with transaction.atomic():
            return urgent_count(ctx, timezone.localdate())
    except Exception:
        logger.exception("No se pudo contar lo urgente de correspondencia para el menú.")
        return None


def platform_navigation(ctx: RequestContext) -> dict[str, Any]:
    found: dict[str, Any] = {section: ctx.has_section_access(section) for section in Section.values}
    # "Usuarios y accesos": quien administra algún proyecto. Un acceso sin proyectos no abre nada.
    access = ctx.access_for(Section.USERS_ACCESS)
    found[str(Section.USERS_ACCESS)] = (
        access is not None
        and ctx.is_member
        and (access.scope == AccessScope.ORGANIZATION or bool(access.project_ids))
    ) or is_superuser(ctx)
    # "Trabajadores" (costos, pieza 6d): solo con Mano de obra en toda la organización.
    found["LABOR_REGISTRY"] = can_read_labor_registry(ctx, ctx.org_id)
    # "Organización" (costos, pieza 7b, ⚑D2): solo quien administra la organización.
    found["ORGANIZATION"] = can_manage_organization(ctx, ctx.org_id)
    # Una consulta, y solo con la sección.
    found["CORRESPONDENCE_URGENT"] = (
        _correspondence_urgent(ctx) if found[str(Section.CORRESPONDENCE)] else None
    )
    return found
