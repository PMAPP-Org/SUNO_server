"""Configuración de la organización (costos, pieza 7b, spec 3): "Días de pago"."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import Organization
from suno.core.models.tenancy import MAX_PAYMENT_DAYS
from suno.core.policies import can_manage_organization
from suno.core.scoping import lock_organization


def set_payment_days(ctx: RequestContext, days: int) -> Organization:
    """Cambia "Días de pago" de la organización del contexto, con la fila bloqueada (⚑D4) para
    auditar el valor anterior exacto. Sin cambio no escribe ni audita."""
    if not can_manage_organization(ctx, ctx.org_id):
        raise PermissionDenied
    if not 0 <= days <= MAX_PAYMENT_DAYS:
        raise ValidationError(f"Los días de pago van de 0 a {MAX_PAYMENT_DAYS}.")
    with transaction.atomic():
        organization = lock_organization(ctx)
        before = organization.payment_days
        if before == days:
            return organization
        organization.payment_days = days
        organization.save(update_fields=["payment_days"])
        audit.record(
            ctx,
            action=AuditAction.ORG_PAYMENT_DAYS_CHANGED,
            target=f"organization:{organization.pk}",
            metadata={"before": before, "after": days},
        )
    return organization
