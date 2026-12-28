"""Correspondencia de la demo (⚑8 del plan): el directorio y las doce comunicaciones del sembrador
de correspondencia, más seguimiento (responsables), entregables sueltos y una serie.

**Sin cuentas de correo**: no se siembra ninguna (ni desactivada), así que no hay secretos que
cifrar y no se exige `SUNO_MAIL_SECRET_KEYS`. La correspondencia nunca envía correo (ADR-0048).
"""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import AppUser, Communication, Project
from suno.correspondence import deliverable_series, deliverables, followup
from suno.correspondence.deliverable_rules import MONTHLY, NEXT
from suno.correspondence.deliverable_series import SeriesData
from suno.correspondence.deliverables import DeliverableData
from suno.correspondence.states import INBOUND, OUTBOUND
from suno.demo.profiles import PortfolioProfile
from suno.management.commands.seed_correspondence_demo import create_directory, file_samples


def seed_project(
    ctx: RequestContext, project: Project, profile: PortfolioProfile, assignee: AppUser
) -> dict[str, int]:
    today = timezone.localdate()
    directory = create_directory(ctx, profile.directory)
    filed = file_samples(ctx, project, directory)
    # Seguimiento: las que piden respuesta, la mitad a cargo del residente.
    assigned = 0
    for communication in filed:
        if communication.requires_response and communication.voided_at is None and assigned < 4:
            followup.assign(ctx, project, communication.pk, assignee.pk)
            assigned += 1
    # Entregables sueltos: uno nuestro ya entregado (con la saliente que lo cumple), uno que nos
    # deben y uno vencido.
    sent = next(c for c in filed if c.direction == OUTBOUND and c.voided_at is None)
    done = deliverables.create_deliverable(ctx, project, DeliverableData(
        title="Programa de obra actualizado", direction=OUTBOUND,
        counterpart_entity_id=directory.client.pk, due_on=today - timedelta(days=5),
        assignee_id=assignee.pk, contract_reference="Cláusula 8 (demo)",
    ))  # fmt: skip
    deliverables.link_submission(ctx, project, done.pk, sent.filing_number)
    deliverables.create_deliverable(ctx, project, DeliverableData(
        title="Certificados de calidad de materiales", direction=INBOUND,
        counterpart_entity_id=directory.supplier.pk, due_on=today + timedelta(days=12),
    ))  # fmt: skip
    deliverables.create_deliverable(ctx, project, DeliverableData(
        title="Plan de manejo ambiental ajustado", direction=OUTBOUND,
        counterpart_entity_id=directory.supervisor.pk, due_on=today - timedelta(days=2),
        assignee_id=assignee.pk,
    ))  # fmt: skip
    # Una serie: el informe mensual de avance a la interventoría.
    deliverable_series.create_series(ctx, project, SeriesData(
        title="Informe mensual de avance", direction=OUTBOUND,
        counterpart_entity_id=directory.supervisor.pk, frequency=MONTHLY, interval=1,
        start_on=today.replace(day=1) + timedelta(days=31), count=6, last_day=True,
        adjust=NEXT, assignee_id=assignee.pk, contract_reference="Anexo técnico (demo)",
    ))  # fmt: skip
    return {
        "communications": Communication.objects.filter(project=project).count(),
        "deliverables": 3,
        "series": 1,
    }


__all__ = ["seed_project"]
