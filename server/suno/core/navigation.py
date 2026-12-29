"""Estado de navegación derivado del mismo RequestContext que autoriza."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from suno.core.access import Section
from suno.core.context import RequestContext
from suno.core.policies import can_read_labor_registry
from suno.core.settings_nav import can_open_access_page, has_settings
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
    found[str(Section.USERS_ACCESS)] = can_open_access_page(ctx)
    # "Trabajadores" (costos, pieza 6d): solo con Mano de obra en toda la organización.
    found["LABOR_REGISTRY"] = can_read_labor_registry(ctx, ctx.org_id)
    # "⚙ Configuración" (ADR-0057): si la persona ve al menos una pestaña. "Organización"
    # (costos, pieza 7b) es ahora su pestaña General.
    found["SETTINGS"] = has_settings(ctx, access_page=found[str(Section.USERS_ACCESS)])
    # Una consulta, y solo con la sección.
    found["CORRESPONDENCE_URGENT"] = (
        _correspondence_urgent(ctx) if found[str(Section.CORRESPONDENCE)] else None
    )
    return found
