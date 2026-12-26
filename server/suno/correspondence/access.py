"""Quién ve la correspondencia de una obra y cómo se resuelven los objetos de la URL (spec 4).

404 (RD-11): sin la sección, **antes** de mirar el proyecto; si el proyecto es de otra
organización o no se ve (sección Proyectos); o si el alcance de Correspondencia no lo incluye.
"""

from __future__ import annotations

from uuid import UUID

from django.db.models import QuerySet
from django.http import Http404

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.models import Communication, Project
from suno.core.policies import can_read_correspondence
from suno.core.scoping import scoped_qs
from suno.projects.access import get_visible_project, visible_projects

__all__ = ["get_communication", "get_correspondence_project", "readable_projects"]


def get_correspondence_project(ctx: RequestContext, project_id: UUID) -> Project:
    if not ctx.has_section_access(Section.CORRESPONDENCE):
        raise Http404
    project = get_visible_project(ctx, project_id)
    if not can_read_correspondence(ctx, project):
        raise Http404
    return project


def get_communication(
    ctx: RequestContext, project: Project, communication_id: UUID
) -> Communication:
    found = (
        scoped_qs(ctx, Communication)
        .select_related(
            "type",
            "sender_entity",
            "sender_contact",
            "registered_by",
            "updated_by",
            "closed_without_response_by",
            "voided_by",
            "assignee",
            "extended_by",
            "extension_notice",
        )
        .filter(pk=communication_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


def readable_projects(ctx: RequestContext) -> QuerySet[Project]:
    """Las obras que el usuario ve (Proyectos) **y** que su alcance de Correspondencia cubre
    (⚑D18)."""
    access = ctx.access_for(Section.CORRESPONDENCE)
    if access is None:
        return scoped_qs(ctx, Project).none()
    projects = visible_projects(ctx)
    if access.scope == AccessScope.ORGANIZATION:
        return projects
    return projects.filter(pk__in=access.project_ids)
