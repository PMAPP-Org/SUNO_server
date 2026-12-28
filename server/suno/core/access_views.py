"""Usuarios y accesos: por proyecto (página inicial) y por usuario (`?vista=usuarios`)."""

from __future__ import annotations

from typing import Any, cast
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import QuerySet
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from suno.core.access import (
    CAPABILITY_MATRIX,
    PROJECT_ROLE_SECTIONS,
    PROJECT_SCOPED_SECTIONS,
    AccessScope,
    Capability,
    Section,
    SectionRole,
    capabilities_for,
)
from suno.core.access_services import (
    JOINABLE_ROLES,
    add_member,
    manages_access,
    revoke_section_grant,
    set_project_roles,
    set_section_grant,
)
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser, Membership, Project, SectionGrant
from suno.core.navigation import platform_navigation
from suno.core.project_scope import ALL as PROJECT_ALL
from suno.core.project_scope import selected_project
from suno.core.scoping import get_organization, is_superuser, organization_users, scoped_qs

ACCESS_URL = "/plataforma/accesos/"

CAPABILITY_LABELS = {
    Capability.CREATE: "crear",
    Capability.READ: "ver",
    Capability.UPDATE: "editar",
    Capability.DELETE: "borrar",
    Capability.REVIEW: "revisar",
    Capability.APPROVE: "aprobar",
    Capability.REJECT: "rechazar",
    Capability.REVERSE: "anular",
    Capability.ASSIGN: "asignar",
    Capability.IMPORT: "importar",
    Capability.PUBLISH: "publicar",
    Capability.EXPORT: "exportar",
    Capability.SCHEDULE: "programar",
    Capability.REQUEST: "solicitar",
    Capability.RECEIVE: "recibir",
    Capability.DISPATCH: "despachar",
    Capability.COUNT: "contar existencias",
    Capability.MANAGE_ACCESS: "administrar accesos",
}

#: Qué significa cada perfil al incorporar una cuenta (`access_services.LEGACY_GRANTS`).
JOIN_HINTS = {
    "FIELD_AGENT": "solo los proyectos que le asignes",
    "VIEWER": "consulta todos los proyectos",
    "SUPERVISOR": "revisa todos los proyectos",
    "ADMIN": "gestiona toda la organización",
}


def _ctx(request: HttpRequest) -> RequestContext:
    """Contexto de quien administra accesos: de toda la organización o de algún proyecto."""
    user = cast(AppUser, request.user)
    ctx = resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))
    if not manages_access(ctx) and not _managed_projects(ctx).exists():
        raise PermissionDenied
    return ctx


def _managed_projects(ctx: RequestContext) -> QuerySet[Project]:
    """Proyectos cuyos accesos administra: todos, o solo los que tiene asignados."""
    projects = scoped_qs(ctx, Project).order_by("name")
    if manages_access(ctx):
        return projects
    access = ctx.access_for(Section.USERS_ACCESS)
    managed = [
        project_id
        for project_id in (access.project_ids if access else ())
        if manages_access(ctx, project_id)
    ]
    return projects.filter(pk__in=managed)


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _error_text(exc: ValidationError) -> str:
    return " ".join(exc.messages)


def _role_options(section: Any) -> list[Any]:
    """Roles que se ofrecen por proyecto. En Proyectos, gestionar, importar y asignar exigen
    toda la organización: ofrecer "Gestor" para uno solo no concedería nada más que verlo."""
    if section == Section.PROJECTS:
        return [SectionRole.CONTRIBUTOR, SectionRole.VIEWER]
    return list(CAPABILITY_MATRIX[section])


def _common_context(ctx: RequestContext) -> dict[str, Any]:
    """Lo que comparten las dos páginas, con las cuentas creadas sin incorporar."""
    members = scoped_qs(ctx, Membership).values("user_id")
    return {
        "organization": get_organization(ctx),
        "navigation": platform_navigation(ctx),
        "pending_users": list(
            organization_users(ctx)
            .filter(is_active=True)
            .exclude(pk__in=members)
            .order_by("username")
        ),
        "join_roles": [
            {"value": role, "label": role.label, "hint": JOIN_HINTS[role]}
            for role in JOINABLE_ROLES
        ],
    }


def _post_member(request: HttpRequest, ctx: RequestContext, user_id: UUID) -> HttpResponse:
    if not organization_users(ctx).filter(pk=user_id).exists():
        raise Http404
    try:
        membership = add_member(ctx, user_id=user_id, role=request.POST.get("role", ""))
    except ValidationError as exc:
        messages.error(request, _error_text(exc))
        return redirect(ACCESS_URL)
    messages.success(request, f"{membership.user} ya pertenece a la organización.")
    return redirect(ACCESS_URL)


def _post_project_roles(request: HttpRequest, ctx: RequestContext, user_id: UUID) -> HttpResponse:
    project_id = _uuid(request.POST.get("project_id"))
    if project_id is None or not _managed_projects(ctx).filter(pk=project_id).exists():
        raise Http404
    # Una sección que no viaja (la fila no la deja editar) no se toca.
    roles = {
        section: request.POST[f"role_{section}"]
        for section in PROJECT_SCOPED_SECTIONS
        if f"role_{section}" in request.POST
    }
    try:
        opened = set_project_roles(ctx, user_id=user_id, project_id=project_id, roles=roles)
    except ValidationError as exc:
        messages.error(request, f"No se guardó: {_error_text(exc)}")
    else:
        messages.success(request, "Accesos del proyecto guardados.")
        if opened:
            messages.info(
                request, "También se le dio Consulta en Proyectos para que pueda abrirlo."
            )
    return redirect(f"{ACCESS_URL}?proyecto={project_id}")


def _project_cell(section: Any, grant: SectionGrant | None, project_id: UUID) -> dict[str, Any]:
    cell: dict[str, Any] = {"section": section, "label": Section(section).label, "note": ""}
    if grant is not None and grant.scope == AccessScope.ORGANIZATION:
        return {**cell, "organization": True, "role_label": grant.get_role_display()}
    scopes = {scope.project_id: scope for scope in grant.project_scopes.all()} if grant else {}
    scope = scopes.pop(project_id, None)
    current = (scope.role or grant.role) if grant and scope else ""
    roles = _role_options(section)
    if grant and scopes and section not in PROJECT_ROLE_SECTIONS:
        roles = [SectionRole(grant.role)]
        cell["note"] = "Mismo rol en todos sus proyectos"
    if current and current not in roles:
        roles = [SectionRole(current), *roles]
    return {
        **cell,
        "organization": False,
        "current": current,
        "roles": [{"value": role, "label": role.label} for role in roles],
    }


def _projects_page(request: HttpRequest, ctx: RequestContext) -> HttpResponse:
    projects = list(_managed_projects(ctx))
    manages_all = manages_access(ctx)
    superuser = is_superuser(ctx)
    # Nombrar administradores de un proyecto es de quien administra toda la organización.
    sections = [section for section in PROJECT_SCOPED_SECTIONS if section != Section.USERS_ACCESS]
    if manages_all:
        sections.insert(0, Section.USERS_ACCESS)
    selected: Project | None = projects[0] if projects else None
    # `?proyecto=` es el mismo parámetro del selector global (ADR-0056): sin él (o con
    # «todos»), la página abre el proyecto elegido en la barra si lo administra.
    asked = request.GET.get("proyecto", "")
    if asked and asked != PROJECT_ALL:
        wanted = _uuid(asked)
        selected = next((project for project in projects if project.pk == wanted), None)
        if selected is None:
            raise Http404
    else:
        chosen = selected_project(request, ctx)
        if chosen is not None:
            selected = next((p for p in projects if p.pk == chosen.pk), selected)

    memberships = list(
        scoped_qs(ctx, Membership)
        .filter(user__is_active=True)
        .select_related("user")
        .order_by("user__username")
    )
    active_ids = {membership.user_id for membership in memberships}
    grants: dict[tuple[UUID, str], SectionGrant] = {}
    everywhere: set[UUID] = set()
    people: dict[UUID, set[UUID]] = {project.pk: set() for project in projects}
    for grant in (
        scoped_qs(ctx, SectionGrant)
        .filter(active=True, section__in=sections, user_id__in=active_ids)
        .prefetch_related("project_scopes")
    ):
        grants[(grant.user_id, grant.section)] = grant
        if grant.scope == AccessScope.ORGANIZATION:
            everywhere.add(grant.user_id)
        else:
            for scope in grant.project_scopes.all():
                if scope.project_id in people:
                    people[scope.project_id].add(grant.user_id)

    rows = []
    if selected is not None:
        assigned = people[selected.pk] | everywhere
        rows = [
            {
                "membership": membership,
                "is_self": membership.user_id == ctx.user_id,
                "locked": membership.user_id == ctx.user_id and not superuser,
                "assigned": membership.user_id in assigned,
                "cells": [
                    _project_cell(section, grants.get((membership.user_id, section)), selected.pk)
                    for section in sections
                ],
            }
            for membership in memberships
        ]
        rows.sort(key=lambda row: not row["assigned"])
        for row in rows:
            row["editable"] = not row["locked"] and any(
                not cell["organization"] for cell in row["cells"]
            )

    return render(
        request,
        "suno/access/projects.html",
        {
            **_common_context(ctx),
            "manages_all": manages_all,
            "projects": [
                {"project": project, "people": len(people[project.pk] | everywhere)}
                for project in projects
            ],
            "selected": selected,
            "sections": [
                "Administra el proyecto" if section == Section.USERS_ACCESS else section.label
                for section in sections
            ],
            "rows": rows,
            "role_guide": [
                {
                    "section": Section(section).label,
                    "roles": [
                        {
                            "label": role.label,
                            "capabilities": ", ".join(
                                label
                                for capability, label in CAPABILITY_LABELS.items()
                                if capability in capabilities_for(section, role)
                            ),
                        }
                        for role in _role_options(section)
                    ],
                }
                for section in sections
            ],
        },
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def access_matrix(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    selected_id = _uuid(request.POST.get("user_id") or request.GET.get("usuario"))

    by_project = request.method == "POST" and request.POST.get("action") == "project_roles"
    wants_users = selected_id is not None or request.GET.get("vista") == "usuarios"
    # Las fichas por usuario y las altas abarcan toda la organización.
    if wants_users and not by_project and not manages_access(ctx):
        raise PermissionDenied

    if request.method == "POST":
        if selected_id is None:
            raise Http404
        if request.POST.get("action") == "add_member":
            return _post_member(request, ctx, selected_id)
        if not scoped_qs(ctx, Membership).filter(user_id=selected_id).exists():
            # Un UUID de otro tenant se comporta como un recurso inexistente.
            raise Http404
        if by_project:
            return _post_project_roles(request, ctx, selected_id)
        section = request.POST.get("section", "")
        try:
            if request.POST.get("action") == "revoke":
                revoke_section_grant(ctx, user_id=selected_id, section=section)
                messages.success(request, "Acceso revocado.")
            else:
                project_ids = [
                    value
                    for raw in request.POST.getlist("projects")
                    if (value := _uuid(raw)) is not None
                ]
                result = set_section_grant(
                    ctx,
                    user_id=selected_id,
                    section=section,
                    role=request.POST.get("role", ""),
                    scope=request.POST.get("scope", ""),
                    project_ids=project_ids,
                )
                messages.success(
                    request,
                    "Acceso asignado." if result.created else "Acceso actualizado.",
                )
        except ValidationError as exc:
            messages.error(request, _error_text(exc))
        return redirect(f"{ACCESS_URL}?usuario={selected_id}")

    if not wants_users:
        return _projects_page(request, ctx)

    memberships = list(scoped_qs(ctx, Membership).select_related("user").order_by("user__username"))
    member_ids = {membership.user_id for membership in memberships}
    if selected_id is None and memberships:
        # Mejor otra persona: los accesos propios son de solo lectura.
        selected_id = next(
            (m.user_id for m in memberships if m.user_id != ctx.user_id), memberships[0].user_id
        )
    if selected_id is not None and selected_id not in member_ids:
        raise Http404

    grants = list(
        scoped_qs(ctx, SectionGrant)
        .filter(active=True)
        .select_related("user")
        .prefetch_related("project_scopes__project")
        .order_by("user__username", "section")
    )
    grants_by_cell = {(grant.user_id, grant.section): grant for grant in grants}
    section_rows = [
        {
            "value": section,
            "label": Section(section).label,
            "by_project": section in PROJECT_SCOPED_SECTIONS,
            "roles": [{"value": role, "label": role.label} for role in CAPABILITY_MATRIX[section]],
        }
        for section in Section.values
    ]
    matrix = [
        {
            "membership": membership,
            "cells": [
                grants_by_cell.get((membership.user_id, section)) for section in Section.values
            ],
        }
        for membership in memberships
    ]
    selected_membership = next(
        (membership for membership in memberships if membership.user_id == selected_id), None
    )
    selected_grants = {
        section: grants_by_cell.get((selected_id, section)) for section in Section.values
    }
    capability_rows = []
    for section in Section.values:
        grant = selected_grants[section]
        capability_rows.append(
            {
                "section": Section(section).label,
                "grant": grant,
                "capabilities": set(capabilities_for(section, grant.role)) if grant else set(),
            }
        )

    context = {
        **_common_context(ctx),
        "read_only": selected_id == ctx.user_id and not is_superuser(ctx),
        "memberships": memberships,
        "matrix": matrix,
        "sections": section_rows,
        "section_values": Section.values,
        "capability_values": list(CAPABILITY_LABELS.items()),
        "capability_rows": capability_rows,
        "selected_membership": selected_membership,
        "selected_grants": selected_grants,
        "scopes": AccessScope.choices,
        "projects": list(scoped_qs(ctx, Project).order_by("name")),
    }
    return render(request, "suno/access/matrix.html", context)
