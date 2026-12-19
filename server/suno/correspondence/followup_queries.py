"""Consultas del seguimiento (correspondencia C4a, spec 1.3, 3 y 4)."""

from __future__ import annotations

from suno.core.context import RequestContext
from suno.core.models import CorrespondenceSettings
from suno.core.scoping import scoped_qs

from .followup_rules import FollowupSettings

__all__ = ["load_settings"]


def load_settings(ctx: RequestContext) -> FollowupSettings:
    """La configuración de la organización; sin fila, los valores por defecto (spec 1.3)."""
    row = (
        scoped_qs(ctx, CorrespondenceSettings)
        .values_list(
            "lead_business_days", "escalate_after_business_days", "stale_after_business_days"
        )
        .first()
    )
    return FollowupSettings(*row) if row is not None else FollowupSettings()
