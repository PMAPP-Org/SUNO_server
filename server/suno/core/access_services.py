"""Servicios de escritura para accesos funcionales por sección.

Las vistas, el Admin y futuros endpoints deben pasar por este módulo. Así
las invariantes de alcance, la protección del administrador de accesos y la
auditoría no dependen de cada interfaz.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from suno.core import audit
from suno.core.access import (
    PROJECT_ROLE_SECTIONS,
    PROJECT_SCOPED_SECTIONS,
    AccessScope,
    Capability,
    ProjectScopeSource,
    Section,
    SectionRole,
    allowed_roles,
)
from suno.core.audit import AuditAction
from suno.core.context import RequestContext, system_context
from suno.core.models import (
    AppUser,
    Membership,
    Project,
    Role,
    SectionGrant,
    SectionProjectScope,
)
from suno.core.scoping import is_superuser, organization_users, scoped_qs

__all__ = [
    "JOINABLE_ROLES",
    "GrantResult",
    "add_member",
    "manages_access",
    "provision_legacy_section_grants",
    "revoke_section_grant",
    "set_project_roles",
    "set_section_grant",
]


# Compatibilidad para membresías creadas después de ejecutar la migración
# 0014. La migración conserva su propia copia congelada de esta tabla.
LEGACY_GRANTS: dict[str, tuple[tuple[Any, Any, Any], ...]] = {
    "OWNER": (
        (Section.FIELD_RECORDS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.PROJECTS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.BUDGETS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.COSTS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.LABOR, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.CORRESPONDENCE, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.FORMS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.EQUIPMENT, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.INVENTORY, SectionRole.INVENTORY_MANAGER, AccessScope.ORGANIZATION),
        (Section.GIS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.REPORTS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.USERS_ACCESS, SectionRole.ACCESS_ADMIN, AccessScope.ORGANIZATION),
        (Section.OPERATIONS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
    ),
    "ADMIN": (
        (Section.FIELD_RECORDS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.PROJECTS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.BUDGETS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.COSTS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.LABOR, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.CORRESPONDENCE, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.FORMS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.EQUIPMENT, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.INVENTORY, SectionRole.INVENTORY_MANAGER, AccessScope.ORGANIZATION),
        (Section.GIS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.REPORTS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
        (Section.USERS_ACCESS, SectionRole.ACCESS_ADMIN, AccessScope.ORGANIZATION),
        (Section.OPERATIONS, SectionRole.MANAGER, AccessScope.ORGANIZATION),
    ),
    "SUPERVISOR": (
        (Section.FIELD_RECORDS, SectionRole.REVIEWER, AccessScope.ORGANIZATION),
        (Section.PROJECTS, SectionRole.REVIEWER, AccessScope.ORGANIZATION),
        (Section.BUDGETS, SectionRole.REVIEWER, AccessScope.ORGANIZATION),
        (Section.GIS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
        (Section.REPORTS, SectionRole.REVIEWER, AccessScope.ORGANIZATION),
    ),
    "FIELD_AGENT": (
        (Section.FIELD_RECORDS, SectionRole.CONTRIBUTOR, AccessScope.ORGANIZATION),
        (Section.PROJECTS, SectionRole.CONTRIBUTOR, AccessScope.PROJECTS),
        (Section.GIS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
    ),
    "VIEWER": (
        (Section.FIELD_RECORDS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
        (Section.PROJECTS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
        (Section.BUDGETS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
        (Section.GIS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
        (Section.REPORTS, SectionRole.VIEWER, AccessScope.ORGANIZATION),
    ),
}


@dataclass(frozen=True, slots=True)
class GrantResult:
    grant: SectionGrant
    created: bool


def provision_legacy_section_grants(membership: Membership) -> None:
    """Crea el perfil inicial de una membresía nueva sin pisar decisiones.

    Solo usa ``get_or_create``: si la matriz ya configuró una sección, un
    cambio posterior del rol organizacional nunca la sobrescribe.
    """

    ctx = system_context(membership.org_id)
    for section, role, scope in LEGACY_GRANTS.get(membership.role, ()):
        scoped_qs(ctx, SectionGrant).get_or_create(
            org_id=membership.org_id,
            user_id=membership.user_id,
            section=section,
            defaults={"role": role, "scope": scope},
        )


def manages_access(ctx: RequestContext, project_id: UUID | None = None) -> bool:
    """¿Administra los accesos de ese proyecto o, sin proyecto, de toda la organización?

    El superusuario siempre, dentro de su organización."""
    return ctx.has_capability(
        Section.USERS_ACCESS, Capability.MANAGE_ACCESS, project_id
    ) or is_superuser(ctx)


def _require_access_admin(ctx: RequestContext, project_id: UUID | None = None) -> None:
    if not manages_access(ctx, project_id):
        raise PermissionDenied("No tienes permiso para administrar accesos.")


def _target_member(ctx: RequestContext, user_id: UUID) -> AppUser:
    if user_id == ctx.user_id and not is_superuser(ctx):
        raise ValidationError("No puedes modificar tus propios accesos.")
    try:
        membership = scoped_qs(ctx, Membership).select_related("user").get(user_id=user_id)
    except Membership.DoesNotExist as exc:
        # No revela si el identificador pertenece a otra organización.
        raise ValidationError("El usuario no pertenece a la organización.") from exc
    return membership.user


def _validated_projects(ctx: RequestContext, project_ids: Collection[UUID]) -> list[Project]:
    unique_ids = set(project_ids)
    projects = list(scoped_qs(ctx, Project).filter(pk__in=unique_ids).order_by("name"))
    if len(projects) != len(unique_ids):
        raise ValidationError("Uno o más proyectos no pertenecen a la organización.")
    return projects


def _snapshot(grant: SectionGrant | None) -> dict[str, Any] | None:
    if grant is None:
        return None
    return {
        "section": grant.section,
        "role": grant.role,
        "scope": grant.scope,
        "active": grant.active,
        "projects": sorted(
            str(value) for value in grant.project_scopes.values_list("project_id", flat=True)
        ),
        "project_roles": {
            str(project_id): role
            for project_id, role in grant.project_scopes.exclude(role="").values_list(
                "project_id", "role"
            )
        },
    }


@transaction.atomic
def set_section_grant(
    ctx: RequestContext,
    *,
    user_id: UUID,
    section: str,
    role: str,
    scope: str,
    project_ids: Collection[UUID] = (),
) -> GrantResult:
    """Crea o reemplaza el rol de una celda de la matriz."""

    _require_access_admin(ctx)
    target = _target_member(ctx, user_id)
    if section not in Section.values:
        raise ValidationError("La sección no es válida.")
    if role not in allowed_roles(section):
        raise ValidationError("El rol no está permitido en esta sección.")
    if scope not in AccessScope.values:
        raise ValidationError("El alcance no es válido.")

    projects = _validated_projects(ctx, project_ids) if scope == AccessScope.PROJECTS else []
    if scope == AccessScope.PROJECTS and not projects:
        raise ValidationError("Selecciona al menos un proyecto para el alcance limitado.")

    current = (
        scoped_qs(ctx, SectionGrant)
        .select_for_update()
        .filter(user_id=target.pk, section=section)
        .first()
    )
    if current is not None and current.active and scope != AccessScope.ORGANIZATION:
        _keep_one_access_admin(ctx, current)
    before = _snapshot(current)
    created = current is None
    if current is None:
        current = SectionGrant(
            org_id=ctx.org_id,
            user=target,
            section=section,
            granted_by_id=ctx.user_id,
        )
    # Con el mismo rol, guardar la ficha no borra lo que cada proyecto tenga de propio; un rol
    # nuevo vale para todos los seleccionados.
    kept_roles = (
        dict(current.project_scopes.values_list("project_id", "role"))
        if not created and current.active and current.role == role
        else {}
    )
    current.role = role
    current.scope = scope
    current.active = True
    current.revoked_at = None
    current.updated_by_id = ctx.user_id
    current.full_clean()
    current.save()

    current.project_scopes.all().delete()
    scoped_qs(ctx, SectionProjectScope).bulk_create(
        [
            SectionProjectScope(
                org_id=ctx.org_id,
                grant=current,
                project=project,
                granted_by_id=ctx.user_id,
                source=ProjectScopeSource.MANUAL,
                role=kept_roles.get(project.pk, ""),
            )
            for project in projects
        ]
    )
    audit.record(
        ctx,
        action=(
            AuditAction.ACCESS_GRANTED
            if created or before is None or not before["active"]
            else AuditAction.ACCESS_CHANGED
        ),
        target=f"section-grant:{current.pk}",
        metadata={"user": str(target.pk), "before": before, "after": _snapshot(current)},
    )
    return GrantResult(grant=current, created=created)


def _keep_one_access_admin(ctx: RequestContext, grant: SectionGrant) -> None:
    """Impide que la organización se quede sin quien administre todos sus accesos. Quien solo
    administra algunos proyectos no cuenta."""
    if grant.section != Section.USERS_ACCESS or grant.scope != AccessScope.ORGANIZATION:
        return
    remaining = (
        scoped_qs(ctx, SectionGrant)
        .select_for_update()
        .filter(
            section=Section.USERS_ACCESS,
            role=SectionRole.ACCESS_ADMIN,
            scope=AccessScope.ORGANIZATION,
            active=True,
        )
        .exclude(pk=grant.pk)
        .exists()
    )
    if not remaining:
        raise ValidationError("Debe permanecer al menos un administrador de accesos activo.")


@transaction.atomic
def revoke_section_grant(ctx: RequestContext, *, user_id: UUID, section: str) -> SectionGrant:
    """Revoca una celda conservando la fila y su trazabilidad."""

    _require_access_admin(ctx)
    target = _target_member(ctx, user_id)
    try:
        grant = (
            scoped_qs(ctx, SectionGrant)
            .select_for_update()
            .get(user_id=target.pk, section=section, active=True)
        )
    except SectionGrant.DoesNotExist as exc:
        raise ValidationError("El usuario no tiene un acceso activo en esa sección.") from exc

    _keep_one_access_admin(ctx, grant)

    before = _snapshot(grant)
    grant.active = False
    grant.revoked_at = timezone.now()
    grant.updated_by_id = ctx.user_id
    grant.full_clean()
    grant.save(update_fields=["active", "revoked_at", "updated_by", "updated_at"])
    audit.record(
        ctx,
        action=AuditAction.ACCESS_REVOKED,
        target=f"section-grant:{grant.pk}",
        metadata={"user": str(target.pk), "before": before},
    )
    return grant


#: Perfiles con los que se incorpora una cuenta. "Propietario" no se concede desde aquí.
JOINABLE_ROLES: tuple[Any, ...] = (Role.FIELD_AGENT, Role.VIEWER, Role.SUPERVISOR, Role.ADMIN)

#: Secciones cuyas páginas se abren desde el proyecto: sin verlo, su rol no sirve de nada.
_NEEDS_VISIBLE_PROJECT = (
    Section.COSTS,
    Section.LABOR,
    Section.CORRESPONDENCE,
    Section.USERS_ACCESS,
)


@transaction.atomic
def add_member(ctx: RequestContext, *, user_id: UUID, role: str) -> Membership:
    """Incorpora a la organización una cuenta suya que se creó sin membresía.

    Sin ella no puede iniciar sesión ni recibir accesos. Los accesos iniciales del perfil los
    crea la señal de `Membership`."""

    _require_access_admin(ctx)
    if role not in JOINABLE_ROLES:
        raise ValidationError("El perfil no es válido.")
    user = organization_users(ctx).filter(pk=user_id, is_active=True).first()
    if user is None:
        raise ValidationError("La cuenta no existe o está inactiva.")
    membership, created = scoped_qs(ctx, Membership).get_or_create(
        org_id=ctx.org_id, user=user, defaults={"role": role}
    )
    if not created:
        raise ValidationError("La cuenta ya pertenece a la organización.")
    audit.record(
        ctx,
        action=AuditAction.MEMBER_ADDED,
        target=f"membership:{membership.pk}",
        metadata={"user": str(user.pk), "role": role},
    )
    return membership


@transaction.atomic
def set_project_roles(
    ctx: RequestContext, *, user_id: UUID, project_id: UUID, roles: Mapping[str, str]
) -> bool:
    """Fija los roles de una persona en **un** proyecto, sin tocar los demás.

    `roles` va por sección; vacío quita el acceso y una sección ausente no cambia. Devuelve
    `True` si hubo que darle también "Consulta" en Proyectos para que pueda abrirlo.

    Basta con administrar ese proyecto, salvo para nombrar o quitar a sus administradores."""

    _require_access_admin(ctx, project_id)
    if Section.USERS_ACCESS in roles:
        _require_access_admin(ctx)
    target = _target_member(ctx, user_id)
    project = _validated_projects(ctx, [project_id])[0]
    if any(section not in PROJECT_SCOPED_SECTIONS for section in roles):
        raise ValidationError("La sección no se puede asignar por proyecto.")
    for section, role in roles.items():
        _set_project_role(ctx, target, project, section, role)

    if not any(roles.get(str(section)) for section in _NEEDS_VISIBLE_PROJECT):
        return False
    grant = scoped_qs(ctx, SectionGrant).filter(
        user_id=target.pk, section=Section.PROJECTS, active=True
    )
    visible = (
        grant.filter(scope=AccessScope.ORGANIZATION).exists()
        or grant.filter(project_scopes__project=project).exists()
    )
    if not visible:
        _set_project_role(ctx, target, project, Section.PROJECTS, SectionRole.VIEWER)
    return not visible


def _set_project_role(
    ctx: RequestContext, target: AppUser, project: Project, section: Any, role: Any
) -> None:
    label = Section(section).label
    if role and role not in allowed_roles(section):
        raise ValidationError(f"El rol no está permitido en {label}.")
    grant = (
        scoped_qs(ctx, SectionGrant)
        .select_for_update()
        .filter(user_id=target.pk, section=section)
        .first()
    )
    active = grant is not None and grant.active
    if active and grant is not None and grant.scope == AccessScope.ORGANIZATION:
        raise ValidationError(
            f"En {label} ya tiene acceso a toda la organización: cámbialo en su ficha."
        )
    scopes = (
        {scope.project_id: scope for scope in grant.project_scopes.all()}
        if active and grant is not None
        else {}
    )
    scope = scopes.pop(project.pk, None)
    before = _snapshot(grant)

    if not role:
        if grant is None or scope is None:
            return
        scope.delete()
        # En Proyectos el acceso queda activo y vacío: es el estado inicial del agente de campo
        # y lo que permite que asignarle una tarea le abra el proyecto.
        if not scopes and section != Section.PROJECTS:
            grant.active = False
            grant.revoked_at = timezone.now()
        grant.updated_by_id = ctx.user_id
        grant.full_clean()
        grant.save()
        audit.record(
            ctx,
            action=AuditAction.ACCESS_CHANGED if grant.active else AuditAction.ACCESS_REVOKED,
            target=f"section-grant:{grant.pk}",
            metadata={"user": str(target.pk), "before": before, "after": _snapshot(grant)},
        )
        return

    if grant is not None and scope is not None and (scope.role or grant.role) == role:
        return
    if grant is None:
        grant = SectionGrant(
            org_id=ctx.org_id, user=target, section=section, granted_by_id=ctx.user_id
        )
    elif not active:
        # Los proyectos de un acceso revocado no vuelven al reactivarlo.
        grant.project_scopes.all().delete()
    if not scopes:
        grant.role = role
    elif section not in PROJECT_ROLE_SECTIONS and grant.role != role:
        raise ValidationError(
            f"En {label} el rol es el mismo en todos sus proyectos: cámbialo en su ficha."
        )
    grant.scope = AccessScope.PROJECTS
    grant.active = True
    grant.revoked_at = None
    grant.updated_by_id = ctx.user_id
    grant.full_clean()
    grant.save()
    if scope is None:
        scope = SectionProjectScope(org_id=ctx.org_id, grant=grant, project=project)
    scope.grant = grant
    scope.role = "" if role == grant.role else role
    scope.source = ProjectScopeSource.MANUAL
    scope.granted_by_id = ctx.user_id
    scope.full_clean()
    scope.save()
    audit.record(
        ctx,
        action=AuditAction.ACCESS_CHANGED if active else AuditAction.ACCESS_GRANTED,
        target=f"section-grant:{grant.pk}",
        metadata={"user": str(target.pk), "before": before, "after": _snapshot(grant)},
    )
