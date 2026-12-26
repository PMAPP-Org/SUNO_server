"""Quién puede ser responsable de una comunicación (correspondencia C4a, spec 1.1, 1.2 y 2).

Es asignable en una obra quien está activo, es miembro de la organización y tiene concesiones
activas de Correspondencia **y** de Proyectos que cubren la obra: lo mismo que necesita para
abrirla (`access.readable_projects`, ⚑D3). Un responsable que pierde el acceso se lee como "sin
responsable" (responsable efectivo) sin borrar el campo, así que el historial no cambia.

`apply_assignment` corre dentro de la transacción de quien llama, con el proyecto y la
comunicación ya bloqueados. Este módulo no importa `services` (que lo usa al radicar y editar).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Case, Exists, F, Model, OuterRef, Q, QuerySet, UUIDField, When
from django.utils import timezone

from suno.core import audit
from suno.core.access import AccessScope, Section
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    Communication,
    Deliverable,
    Membership,
    Project,
    ProjectCorrespondenceSettings,
    SectionGrant,
)
from suno.core.policies import can_reassign_correspondence, can_take_correspondence
from suno.core.scoping import scoped_qs

from .common import CorrespondenceRejected

__all__ = [
    "MINE",
    "NOBODY",
    "NOT_ASSIGNABLE",
    "Assignable",
    "apply_assignment",
    "assignable_q",
    "assignable_users",
    "assignee_options",
    "check_assignee",
    "correspondence_people",
    "default_assignee_id",
    "effective_assignee_id",
    "filter_by_assignee",
    "is_assignable",
    "may_assign",
    "with_assignee",
]

NOT_ASSIGNABLE = "Elige a alguien activo que pueda ver la correspondencia de esta obra."
#: Valores del filtro "Responsable" en la URL; cualquier otro es el id de una persona.
MINE = "yo"
NOBODY = "sin"


@dataclass
class Assignable:
    """`policies.AssignableResource`: una comunicación con su responsable efectivo."""

    org_id: UUID
    project_id: UUID
    assignee_id: UUID | None


def _covers(ctx: RequestContext, section: str, user: Any, project: Any) -> Q:
    """Concesión activa de `section` para `user` que cubre `project` (valores u `OuterRef`)."""
    grants = scoped_qs(ctx, SectionGrant).filter(user_id=user, section=section, active=True)
    return Q(Exists(grants.filter(scope=str(AccessScope.ORGANIZATION)))) | Q(
        Exists(grants.filter(scope=str(AccessScope.PROJECTS), project_scopes__project_id=project))
    )


def assignable_q(ctx: RequestContext) -> Q:
    """Para filas `Communication` o `Deliverable`: el responsable guardado conserva el acceso.
    Falso si no hay responsable."""
    user, project = OuterRef("assignee_id"), OuterRef("project_id")
    member = scoped_qs(ctx, Membership).filter(user_id=user, user__is_active=True)
    return (
        Q(Exists(member))
        & _covers(ctx, str(Section.CORRESPONDENCE), user, project)
        & _covers(ctx, str(Section.PROJECTS), user, project)
    )


def with_assignee[M: Model](ctx: RequestContext, rows: QuerySet[M]) -> QuerySet[M]:
    """Anota `fu_assignee`: el responsable efectivo, o `NULL`. Sirve para comunicaciones y
    entregables (C4b): los dos tienen `assignee_id` y `project_id`."""
    return rows.annotate(
        fu_assignee=Case(
            When(assignable_q(ctx), then=F("assignee_id")),
            default=None,
            output_field=UUIDField(),
        )
    )


def filter_by_assignee[M: Model](rows: QuerySet[M], value: str, user_id: UUID) -> QuerySet[M]:
    """`rows` viene de `with_assignee`; `value` ya está validado (`MINE`, `NOBODY` o un id)."""
    if not value:
        return rows
    if value == NOBODY:
        return rows.filter(fu_assignee__isnull=True)
    return rows.filter(fu_assignee=user_id if value == MINE else UUID(value))


def _members(ctx: RequestContext, project_id: UUID) -> QuerySet[Membership]:
    user = OuterRef("user_id")
    return (
        scoped_qs(ctx, Membership)
        .filter(user__is_active=True)
        .filter(
            _covers(ctx, str(Section.CORRESPONDENCE), user, project_id)
            & _covers(ctx, str(Section.PROJECTS), user, project_id)
        )
        .select_related("user")
    )


def _by_name(members: QuerySet[Membership]) -> list[AppUser]:
    return sorted((m.user for m in members), key=lambda u: (str(u).lower(), u.username))


def assignable_users(ctx: RequestContext, project: Project) -> list[AppUser]:
    """Quienes pueden ser responsables en la obra, por nombre."""
    return _by_name(_members(ctx, project.pk))


def correspondence_people(ctx: RequestContext, projects: QuerySet[Project]) -> list[AppUser]:
    """Quienes pueden ser responsables en alguna de `projects` (las obras que ve el usuario): el
    filtro "Responsable" de la lista de la organización. No nombra a quien solo está en otras
    (revisión de C4a, M1). Cubre a todo responsable efectivo de una comunicación visible."""
    user, project = OuterRef(OuterRef("user_id")), OuterRef("pk")
    shared = projects.filter(
        _covers(ctx, str(Section.CORRESPONDENCE), user, project)
        & _covers(ctx, str(Section.PROJECTS), user, project)
    )
    members = scoped_qs(ctx, Membership).filter(user__is_active=True).filter(Exists(shared))
    return _by_name(members.select_related("user"))


def is_assignable(ctx: RequestContext, project_id: UUID, user_id: UUID) -> bool:
    return _members(ctx, project_id).filter(user_id=user_id).exists()


def effective_assignee_id(
    ctx: RequestContext, communication: Communication | Deliverable
) -> UUID | None:
    found: UUID | None = communication.assignee_id
    if found is None or not is_assignable(ctx, communication.project_id, found):
        return None
    return found


def default_assignee_id(ctx: RequestContext, project: Project) -> UUID | None:
    """Spec 1.2: el responsable por defecto de la obra, si hoy cumple las reglas."""
    found: UUID | None = (
        scoped_qs(ctx, ProjectCorrespondenceSettings)
        .filter(project=project)
        .values_list("default_assignee_id", flat=True)
        .first()
    )
    if found is None or not is_assignable(ctx, project.pk, found):
        return None
    return found


def check_assignee(ctx: RequestContext, project: Project, user_id: UUID | None) -> AppUser | None:
    """El usuario elegido, o un mensaje si no puede responder por la obra."""
    if user_id is None:
        return None
    member = _members(ctx, project.pk).filter(user_id=user_id).first()
    if member is None:
        raise CorrespondenceRejected([NOT_ASSIGNABLE])
    return member.user


def may_assign(
    ctx: RequestContext,
    project: Project,
    effective: UUID | None,
    target: UUID | None,
) -> bool:
    """Spec 2 de C4a (⚑D2): el Gestor, a cualquiera; el Colaborador toma lo que no tiene
    responsable o suelta lo suyo. También para los entregables (C4b)."""
    if can_reassign_correspondence(ctx, project):
        return True
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, effective)):
        return False
    return target == ctx.user_id or (target is None and effective == ctx.user_id)


def apply_assignment(
    ctx: RequestContext, project: Project, communication: Communication, user_id: UUID | None
) -> bool:
    """Asigna o quita el responsable y lo audita. Sin cambio no hace nada (`False`)."""
    if communication.assignee_id == user_id:
        return False
    if communication.voided_at is not None:
        raise CorrespondenceRejected(["Una comunicación anulada no se asigna."])
    if not may_assign(ctx, project, effective_assignee_id(ctx, communication), user_id):
        raise PermissionDenied
    user = check_assignee(ctx, project, user_id)
    before = communication.assignee
    communication.assignee = user
    communication.assigned_at = timezone.now() if user is not None else None
    communication.save(update_fields=["assignee", "assigned_at"])
    audit.record(
        ctx,
        action=AuditAction.COMMUNICATION_ASSIGNED,
        target=f"communication:{communication.pk}",
        metadata={
            "project": str(project.pk),
            "filing_number": communication.filing_number,
            "from": str(before.pk) if before is not None else None,
            "from_name": str(before) if before is not None else None,
            "to": str(user.pk) if user is not None else None,
            "to_name": str(user) if user is not None else None,
        },
    )
    return True


def assignee_options(
    ctx: RequestContext, project: Project, *, current_id: UUID | None, creating: bool
) -> tuple[list[AppUser], bool]:
    """La lista del campo "Responsable" y si se puede cambiar (spec 2 y 5.1, ⚑D22). El Gestor
    elige entre todos; el Colaborador, entre él mismo y, al radicar, el responsable por defecto
    de la obra. Si la comunicación es de otra persona, al Colaborador le sale fijo."""
    users = assignable_users(ctx, project)
    if can_reassign_correspondence(ctx, project):
        return users, True
    current = current_id if any(u.pk == current_id for u in users) else None
    if current is not None and current != ctx.user_id:
        return [u for u in users if u.pk == current], False
    allowed = {ctx.user_id}
    default = default_assignee_id(ctx, project) if creating else None
    if default is not None:
        allowed.add(default)
    return [u for u in users if u.pk in allowed], True
