"""Responsables, prórroga y configuración del seguimiento (correspondencia C4a, spec 1 y 2).

Todo en `transaction.atomic`, con la auditoría en la misma transacción. Orden de bloqueos, como
C1: proyecto → comunicación. Las políticas se revisan antes de bloquear. SUNO no envía correos
(decisión 1 de la spec): la asignación se ve en "Mis pendientes".
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    CorrespondenceSettings,
    Project,
    ProjectCorrespondenceSettings,
)
from suno.core.policies import (
    can_extend_correspondence,
    can_manage_correspondence_followup,
    can_manage_correspondence_terms,
    can_take_correspondence,
)
from suno.core.scoping import lock_organization, scoped_qs
from suno.materials.common import lock_project

from .assignees import Assignable, apply_assignment, check_assignee, effective_assignee_id
from .catalog import resolve_term
from .common import CorrespondenceRejected, clean_reason
from .deadlines import doubled_due_date, latest_due
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, settings_errors
from .services import current_state, due_too_far, locked_communication
from .states import INBOUND, OPEN_STATES, OUTBOUND

__all__ = [
    "assign",
    "exceeded_cap",
    "extend",
    "extension_cap",
    "release",
    "set_org_settings",
    "set_project_settings",
    "take",
]


def assign(
    ctx: RequestContext, project: Project, communication_id: UUID, user_id: UUID | None
) -> Communication:
    """Asigna, reasigna o quita el responsable (`None`). Sin cambio no audita."""
    # Quien no puede ni tomar una libre no asigna nada (el Gestor también tiene `assign`).
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, None)):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        apply_assignment(ctx, project, communication, user_id)
    return communication


def _take_or_release(
    ctx: RequestContext, project: Project, communication_id: UUID, *, taking: bool
) -> Communication:
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, None)):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        effective = effective_assignee_id(ctx, communication)
        if effective is not None and effective != ctx.user_id:
            name = communication.assignee
            raise CorrespondenceRejected(
                [f"Ya la tomó {name}." if taking else f"Ahora la tiene {name}: no se soltó."]
            )
        if effective is None and not taking:
            raise CorrespondenceRejected(["Ya estaba sin responsable."])
        apply_assignment(ctx, project, communication, ctx.user_id if taking else None)
    return communication


def take(ctx: RequestContext, project: Project, communication_id: UUID) -> Communication:
    """«Tomarla»: solo si no tiene responsable o ya es de quien la toma, también para el Gestor
    (revisión de C4a, I3). Con una página vieja, un mensaje dice quién la tiene; reasignarla a
    propósito es `assign`."""
    return _take_or_release(ctx, project, communication_id, taking=True)


def release(ctx: RequestContext, project: Project, communication_id: UUID) -> Communication:
    """«Soltarla»: solo la propia."""
    return _take_or_release(ctx, project, communication_id, taking=False)


def set_project_settings(
    ctx: RequestContext, project: Project, default_assignee_id: UUID | None
) -> None:
    """Responsable por defecto de la obra (spec 1.2): el Gestor de la obra."""
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        rows = scoped_qs(ctx, ProjectCorrespondenceSettings)
        row = rows.select_for_update().filter(project=project).first()
        before = row.default_assignee_id if row is not None else None
        if before == default_assignee_id:
            return
        user = check_assignee(ctx, project, default_assignee_id)
        if row is None:
            rows.create(
                org_id=ctx.org_id,
                project=project,
                default_assignee=user,
                updated_by_id=ctx.user_id,
            )
        else:
            row.default_assignee = user
            row.updated_by_id = ctx.user_id
            row.save(update_fields=["default_assignee", "updated_by", "updated_at"])
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_PROJECT_SETTINGS_CHANGED,
            target=f"project:{project.pk}",
            metadata={
                "before": str(before) if before else None,
                "after": str(default_assignee_id) if default_assignee_id else None,
            },
        )


def set_org_settings(ctx: RequestContext, value: FollowupSettings) -> None:
    """Configuración del seguimiento (spec 1.3): el Gestor de toda la organización. Bloquea la
    organización, que es lo que serializa la primera vez (aún sin fila)."""
    if not can_manage_correspondence_followup(ctx, ctx.org_id):
        raise PermissionDenied
    errors = settings_errors(value)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        before = load_settings(ctx)
        if before == value:
            return
        scoped_qs(ctx, CorrespondenceSettings).update_or_create(
            org_id=ctx.org_id, defaults={**asdict(value), "updated_by_id": ctx.user_id}
        )
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_SETTINGS_CHANGED,
            target=f"organization:{ctx.org_id}",
            metadata={"before": asdict(before), "after": asdict(value)},
        )


def extension_cap(
    ctx: RequestContext, project: Project, communication: Communication
) -> date | None:
    """Tope del doble (spec 1.4, art. 14 de la Ley 1755), o `None` si el tipo no está sujeto.

    Se cuenta desde el recibo con el plazo que resuelve hoy `resolve_term`, aunque alguien haya
    editado la fecha límite a mano. Si ese plazo ya no trae días, el doble de la distancia en
    días calendario hasta la fecha límite original (⚑D15)."""
    kind = scoped_qs(ctx, CommunicationType).get(pk=communication.type_id)
    if not kind.statutory_petition:
        return None
    entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=communication.sender_entity_id).first()
    term = resolve_term(ctx, project, kind, communication.direction, entity)
    if term.requires_response and term.days is not None:
        return doubled_due_date(communication.received_on, term.days, term.kind)
    original = communication.original_due_on or communication.response_due_on
    if original is None:
        return None
    try:
        return communication.received_on + 2 * (original - communication.received_on)
    except OverflowError:
        # Una fecha límite mal escrita (hacia el año 6000) no deja con error el detalle. Con
        # `None` parecería que el tipo no tiene tope.
        return date.max


def exceeded_cap(
    ctx: RequestContext, project: Project, communication: Communication
) -> date | None:
    """El tope de la Ley 1755 si la fecha límite de una entrante lo pasa. Editar la fecha a mano no
    se bloquea (spec 1.4), solo se avisa; el tope estricto es el de la prórroga (ADR-0048)."""
    due = communication.response_due_on
    if communication.direction != INBOUND or due is None:
        return None
    cap = extension_cap(ctx, project, communication)
    return cap if cap is not None and due > cap else None


def _notice(ctx: RequestContext, project: Project, number: str) -> Communication | None:
    """La saliente con que se informó la prórroga, por su radicado (⚑D14). No se modifica: no
    se bloquea."""
    wanted = number.strip().upper()
    if not wanted:
        return None
    found = scoped_qs(ctx, Communication).filter(project=project, filing_number=wanted).first()
    if found is None:
        raise CorrespondenceRejected([f"No hay en la obra una comunicación con radicado {wanted}."])
    if found.direction != OUTBOUND or found.voided_at is not None:
        raise CorrespondenceRejected(
            ["El aviso de la prórroga debe ser una saliente de la obra, sin anular."]
        )
    return found


def extend(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    new_due_on: date,
    reason: str,
    notice_number: str = "",
) -> Communication:
    """Prorroga lo que debemos (spec 1.4): solo una entrante abierta que requiere respuesta, con
    motivo, hacia adelante y dentro del tope si aplica la Ley 1755. El estado derivado no
    cambia: la fecha que vale es `response_due_on`."""
    if not can_extend_correspondence(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la prórroga")
    today = timezone.localdate()
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        before = communication.response_due_on
        if communication.direction != INBOUND or before is None:
            raise CorrespondenceRejected(
                ["Solo se prorroga lo que debemos: una entrante que requiere respuesta."]
            )
        if current_state(ctx, communication, today) not in OPEN_STATES:
            raise CorrespondenceRejected(["Solo se prorroga una comunicación pendiente o vencida."])
        if new_due_on <= before:
            raise CorrespondenceRejected(
                [f"La nueva fecha límite debe ser posterior a la actual ({before:%d/%m/%Y})."]
            )
        if new_due_on < today:
            raise CorrespondenceRejected(["La nueva fecha límite no puede ser anterior a hoy."])
        if new_due_on > latest_due(communication.received_on):
            raise CorrespondenceRejected([due_too_far(communication.received_on)])
        cap = extension_cap(ctx, project, communication)
        if cap is not None and new_due_on > cap:
            raise CorrespondenceRejected(
                [
                    "La Ley 1755 permite prorrogar hasta el doble del plazo inicial: a más "
                    f"tardar el {cap:%d/%m/%Y}."
                ]
            )
        notice = _notice(ctx, project, notice_number)
        original = communication.original_due_on or before
        communication.original_due_on = original
        communication.response_due_on = new_due_on
        communication.extended_at = timezone.now()
        communication.extended_by_id = ctx.user_id
        communication.extension_reason = text
        communication.extension_notice = notice
        communication.save(
            update_fields=[
                "original_due_on",
                "response_due_on",
                "extended_at",
                "extended_by",
                "extension_reason",
                "extension_notice",
            ]
        )
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXTENDED,
            target=f"communication:{communication.pk}",
            metadata={
                "project": str(project.pk),
                "filing_number": communication.filing_number,
                "before": before.isoformat(),
                "after": new_due_on.isoformat(),
                "original": original.isoformat(),
                "reason": text,
                "notice": notice.filing_number if notice is not None else None,
            },
        )
    return communication
