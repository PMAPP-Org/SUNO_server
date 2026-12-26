"""Configuración de la organización: "Días de pago" (costos, pieza 7b) y catálogos por defecto
(correspondencia C1)."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import CommunicationType, Organization
from suno.core.models.tenancy import MAX_PAYMENT_DAYS
from suno.core.policies import can_manage_organization
from suno.core.scoping import lock_organization, scoped_qs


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


#: Tipos de comunicación de toda organización nueva (correspondencia C1, spec 1.2): nombre,
#: requiere respuesta y días hábiles. La migración 0035 guarda una copia congelada.
DEFAULT_COMMUNICATION_TYPES: tuple[tuple[str, bool, int | None], ...] = (
    ("Oficio", True, 10),
    ("Solicitud", True, 10),
    ("Derecho de petición", True, 15),
    ("Notificación", False, None),
    ("Acta", False, None),
    ("Informe", False, None),
    ("Otro", False, None),
)
#: Correspondencia C4a (spec 1.5): tipos con los términos de la Ley 1755 (art. 14), además de
#: "Derecho de petición". La migración 0041 guarda una copia congelada (⚑D27).
STATUTORY_COMMUNICATION_TYPES: tuple[tuple[str, bool, int | None], ...] = (
    ("Petición de documentos e información", True, 10),
    ("Consulta", True, 30),
)
STATUTORY_TYPE_NAMES = frozenset(
    {"Derecho de petición", *(name for name, _, _ in STATUTORY_COMMUNICATION_TYPES)}
)


def seed_communication_types(ctx: RequestContext) -> None:
    """Crea los tipos por defecto que falten en la organización del contexto (⚑D15 de C1). Un
    tipo con el mismo nombre (sin distinguir mayúsculas) ya existente se deja como está."""
    scoped_qs(ctx, CommunicationType).bulk_create(
        [
            CommunicationType(
                org_id=ctx.org_id,
                name=name,
                requires_response=requires,
                response_days=days,
                response_day_kind="business",
                statutory_petition=name in STATUTORY_TYPE_NAMES,
            )
            for name, requires, days in (
                *DEFAULT_COMMUNICATION_TYPES,
                *STATUTORY_COMMUNICATION_TYPES,
            )
        ],
        ignore_conflicts=True,
    )
