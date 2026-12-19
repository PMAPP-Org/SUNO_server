"""Responsables y configuración del seguimiento (correspondencia C4a, spec 1.2, 1.3 y 2).

Todo en `transaction.atomic`, con la auditoría en la misma transacción. Orden de bloqueos, como
C1: proyecto → comunicación. Las políticas se revisan antes de bloquear. SUNO no envía correos
(decisión 1 de la spec): la asignación se ve en "Mis pendientes".
"""

from __future__ import annotations

from dataclasses import asdict
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CorrespondenceSettings,
    Project,
    ProjectCorrespondenceSettings,
)
from suno.core.policies import (
    can_manage_correspondence_followup,
    can_manage_correspondence_terms,
    can_take_correspondence,
)
from suno.core.scoping import lock_organization, scoped_qs
from suno.materials.common import lock_project

from .assignees import Assignable, apply_assignment, check_assignee
from .common import CorrespondenceRejected
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, settings_errors
from .services import locked_communication

__all__ = ["assign", "set_org_settings", "set_project_settings"]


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
