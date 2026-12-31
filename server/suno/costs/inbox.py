"""El contador de Costos ▸ «Por aprobar» (la bandeja, `views.inbox`): borradores de otras
personas en el libro, en contratos, en materiales y, para quien aprueba tareo, las planillas
firmadas. Lo usan la pestaña (`views._context`) y Por atender (ADR-0063), con la misma regla."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from uuid import UUID

from django.db.models import Q, QuerySet

from suno.contracts.queries import inbox_count, inbox_count_by_project
from suno.core.context import RequestContext
from suno.core.counting import add_counts, count_by_project
from suno.core.models import CostEntry, CostStatus, Project
from suno.core.scoping import scoped_qs
from suno.labor.queries import inbox_timesheet_count, inbox_timesheet_count_by_project
from suno.materials.queries import inbox_count as material_inbox_count
from suno.materials.queries import inbox_count_by_project as material_count_by_project


def others_drafts(ctx: RequestContext, where: Q) -> QuerySet[CostEntry]:
    """Borradores del libro que no registró ni modificó quien mira: nadie aprueba lo suyo."""
    return (
        scoped_qs(ctx, CostEntry)
        .filter(where, status=CostStatus.DRAFT)
        .exclude(created_by_id=ctx.user_id)
        .exclude(updated_by_id=ctx.user_id)
    )


def pending_count(ctx: RequestContext, project: Project) -> int:
    """Lo que espera decisión en la obra. Quien llama comprueba `can_approve_costs`."""
    return (
        others_drafts(ctx, Q(project=project)).count()
        + inbox_count(ctx, project)
        + material_inbox_count(ctx, project)
        + inbox_timesheet_count(ctx, project)
    )


def pending_by_project(ctx: RequestContext, projects: Sequence[Project]) -> Counter[UUID]:
    """`pending_count` de varias obras a la vez, con consultas fijas (ocho como mucho). Quien
    llama pasa solo las obras donde la bandeja abre (`core.menu.COST_INBOX`)."""
    ids = [project.pk for project in projects]
    if not ids:
        return Counter()
    return add_counts(
        (
            count_by_project(others_drafts(ctx, Q(project_id__in=ids))),
            inbox_count_by_project(ctx, ids),
            material_count_by_project(ctx, ids),
            inbox_timesheet_count_by_project(ctx, projects),
        )
    )
