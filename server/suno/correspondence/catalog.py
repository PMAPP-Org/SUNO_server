"""Tipos de comunicación, plazos de la obra, prefijo del radicado y plazo que aplica
(correspondencia C1, spec 1.2, 1.3 y 2.3).

- Tipos: los gestiona el Gestor de toda la organización (`can_manage_correspondence_directory`),
  con la organización bloqueada (⚑D16). No se borran: se desactivan.
- Plazos de la obra y prefijo: `can_manage_correspondence_terms`, con el proyecto bloqueado.
  Cambiar un plazo no toca las fechas límite ya guardadas (spec 2.3).
- El prefijo vacío es el derivado del código (⚑D5); se fija en el primer radicado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Project,
    ProjectCommunicationTerm,
)
from suno.core.policies import (
    can_manage_correspondence_directory,
    can_manage_correspondence_terms,
)
from suno.core.scoping import lock_organization, scoped_qs
from suno.materials.common import lock_project

from .common import CorrespondenceRejected, term_errors
from .deadlines import DAY_KINDS, Level, ResolvedTerm, pick_term

__all__ = [
    "DEFAULT_PREFIX",
    "TypeData",
    "clear_project_term",
    "create_type",
    "default_prefix",
    "effective_prefix",
    "level_errors",
    "resolve_term",
    "set_prefix",
    "set_project_term",
    "update_type",
]

DEFAULT_PREFIX = "PRY"
MAX_PREFIX = 20
#: Sin guion al principio ni al final (regresión de la revisión de C1).
PREFIX_PATTERN = re.compile(r"^[A-Z0-9](?:[A-Z0-9-]{0,18}[A-Z0-9])?$")
BAD_PREFIX = (
    "El prefijo lleva de 1 a 20 letras sin tilde, números o guiones, y empieza y termina en letra"
    " o número."
)
PREFIX_FIXED = (
    "La obra ya tiene comunicaciones: el prefijo quedó fijo para que los radicados no cambien."
)
MAX_TYPE_NAME = 80


@dataclass(frozen=True)
class TypeData:
    name: str
    requires_response: bool
    response_days: int | None
    response_day_kind: str = "business"
    is_active: bool = True
    statutory_petition: bool = False


def level_errors(requires_response: bool, days: int | None, kind: str) -> list[str]:
    errors: list[str] = []
    if kind not in DAY_KINDS:
        errors.append("Elige días hábiles o calendario.")
    if not requires_response and days is not None:
        errors.append("Lo que no requiere respuesta no lleva plazo.")
    return errors + term_errors(days, kind, "Plazo")


def _type_errors(data: TypeData) -> list[str]:
    errors: list[str] = []
    name = data.name.strip()
    if not name:
        errors.append("Escribe el nombre del tipo.")
    elif len(name) > MAX_TYPE_NAME:
        errors.append(f"El nombre pasa de {MAX_TYPE_NAME} caracteres.")
    return errors + level_errors(data.requires_response, data.response_days, data.response_day_kind)


def _type_metadata(kind: CommunicationType) -> dict[str, Any]:
    return {
        "name": kind.name,
        "requires_response": kind.requires_response,
        "days": kind.response_days,
        "kind": kind.response_day_kind,
        "active": kind.is_active,
        "statutory": kind.statutory_petition,
    }


def _type_taken(ctx: RequestContext, name: str, exclude: UUID | None = None) -> bool:
    found = scoped_qs(ctx, CommunicationType).filter(name__iexact=name.strip())
    if exclude is not None:
        found = found.exclude(pk=exclude)
    return found.exists()


def create_type(ctx: RequestContext, data: TypeData) -> CommunicationType:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = _type_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        if _type_taken(ctx, data.name):
            raise CorrespondenceRejected([f"Ya hay un tipo llamado {data.name.strip()}."])
        kind = scoped_qs(ctx, CommunicationType).create(
            org_id=ctx.org_id,
            name=data.name.strip(),
            requires_response=data.requires_response,
            response_days=data.response_days,
            response_day_kind=data.response_day_kind,
            is_active=data.is_active,
            statutory_petition=data.statutory_petition,
        )
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_TYPE_CREATED,
            target=f"communication_type:{kind.pk}",
            metadata=_type_metadata(kind),
        )
    return kind


def update_type(ctx: RequestContext, type_id: UUID, data: TypeData) -> CommunicationType:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = _type_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        kind = scoped_qs(ctx, CommunicationType).select_for_update().filter(pk=type_id).first()
        if kind is None:
            raise Http404
        if _type_taken(ctx, data.name, exclude=kind.pk):
            raise CorrespondenceRejected([f"Ya hay un tipo llamado {data.name.strip()}."])
        before = _type_metadata(kind)
        kind.name = data.name.strip()
        kind.requires_response = data.requires_response
        kind.response_days = data.response_days
        kind.response_day_kind = data.response_day_kind
        kind.is_active = data.is_active
        kind.statutory_petition = data.statutory_petition
        kind.save()
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_TYPE_UPDATED,
            target=f"communication_type:{kind.pk}",
            metadata={"before": before, "after": _type_metadata(kind)},
        )
    return kind


def default_prefix(code: str) -> str:
    """El código en mayúsculas, con lo que no sea `[A-Z0-9-]` cambiado por guiones, sin guiones
    repetidos ni en los extremos y a 20 caracteres; si no queda nada, `PRY` (⚑D5)."""
    text = re.sub(r"[^A-Z0-9-]+", "-", code.upper())
    text = re.sub(r"-{2,}", "-", text).strip("-")[:MAX_PREFIX].strip("-")
    return text or DEFAULT_PREFIX


def effective_prefix(project: Project) -> str:
    return project.correspondence_prefix or default_prefix(project.code)


def set_prefix(ctx: RequestContext, project: Project, prefix: str) -> Project:
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    value = prefix.strip().upper()
    if not PREFIX_PATTERN.match(value):
        raise CorrespondenceRejected([BAD_PREFIX])
    with transaction.atomic():
        lock_project(ctx, project)
        if scoped_qs(ctx, Communication).filter(project=project).exists():
            raise CorrespondenceRejected([PREFIX_FIXED])
        rows = scoped_qs(ctx, Project).filter(pk=project.pk)
        stored = rows.values_list("correspondence_prefix", flat=True).get()
        rows.update(correspondence_prefix=value)
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_PREFIX_CHANGED,
            target=f"project:{project.pk}",
            metadata={"before": stored or default_prefix(project.code), "after": value},
        )
    project.correspondence_prefix = value
    return project


def _level(term: ProjectCommunicationTerm | None) -> list[Any] | None:
    if term is None:
        return None
    return [term.requires_response, term.response_days, term.response_day_kind]


def _project_type(ctx: RequestContext, type_id: UUID) -> CommunicationType:
    kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
    if kind is None:
        raise Http404
    return kind


def set_project_term(
    ctx: RequestContext,
    project: Project,
    type_id: UUID,
    *,
    requires_response: bool,
    days: int | None,
    kind: str,
) -> ProjectCommunicationTerm:
    """Crea o cambia el plazo del tipo en la obra. Las fechas ya guardadas no cambian."""
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    errors = level_errors(requires_response, days, kind)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_project(ctx, project)
        communication_type = _project_type(ctx, type_id)
        if not communication_type.is_active:
            raise CorrespondenceRejected(
                ["El tipo está inactivo: actívalo antes de fijar su plazo."]
            )
        term = (
            scoped_qs(ctx, ProjectCommunicationTerm)
            .select_for_update()
            .filter(project=project, type=communication_type)
            .first()
        )
        before = _level(term)
        if term is None:
            term = ProjectCommunicationTerm(
                org_id=ctx.org_id, project=project, type=communication_type
            )
        term.requires_response = requires_response
        term.response_days = days
        term.response_day_kind = kind
        term.updated_by_id = ctx.user_id
        term.save()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_TERM_CHANGED,
            target=f"project:{project.pk}",
            metadata={"type": communication_type.name, "before": before, "after": _level(term)},
        )
    return term


def clear_project_term(ctx: RequestContext, project: Project, type_id: UUID) -> None:
    """ "Usar el de la organización": quita el plazo de la obra para ese tipo."""
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        communication_type = _project_type(ctx, type_id)
        term = (
            scoped_qs(ctx, ProjectCommunicationTerm)
            .select_for_update()
            .filter(project=project, type=communication_type)
            .first()
        )
        if term is None:
            return
        before = _level(term)
        scoped_qs(ctx, ProjectCommunicationTerm).filter(pk=term.pk).delete()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_TERM_CHANGED,
            target=f"project:{project.pk}",
            metadata={"type": communication_type.name, "before": before, "after": None},
        )


def resolve_term(
    ctx: RequestContext,
    project: Project,
    communication_type: CommunicationType,
    direction: str,
    entity: CorrespondenceEntity | None,
) -> ResolvedTerm:
    """Spec 2.3. `entity`: en una entrante, la remitente; en una saliente, el destinatario
    principal. Se aplica su plazo `inbound` o `outbound` según el sentido."""
    row = (
        scoped_qs(ctx, ProjectCommunicationTerm)
        .filter(project=project, type=communication_type)
        .first()
    )
    organization = Level(
        communication_type.requires_response,
        communication_type.response_days,
        communication_type.response_day_kind,
    )
    project_level = (
        None
        if row is None
        else Level(row.requires_response, row.response_days, row.response_day_kind)
    )
    entity_level: Level | None = None
    if entity is not None:
        if direction == "IN":
            days, day_kind = entity.inbound_response_days, entity.inbound_day_kind
        else:
            days, day_kind = entity.outbound_response_days, entity.outbound_day_kind
        if days is not None and day_kind is not None:
            entity_level = Level(True, days, day_kind)
    return pick_term(
        organization=organization,
        project=project_level,
        entity=entity_level,
        entity_name=entity.name if entity is not None else "",
    )
