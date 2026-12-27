"""Entregables de prueba (C4b), creados directo en la BD: las secciones y la carga necesitan
muchos, con fechas exactas. El código sale de un contador propio del módulo, no de
`DeliverableCounter` (eso lo prueban los servicios)."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

from django.utils import timezone

from suno.core.models import (
    AppUser,
    Communication,
    Deliverable,
    DeliverableSubmission,
    Project,
)

from .factories import CorrWorld
from .followup_factories import comm

_numbers = itertools.count(1)


def item(
    world: CorrWorld,
    due: date,
    *,
    direction: str = "OUT",
    assignee: AppUser | None = None,
    project: Project | None = None,
    title: str = "Informe mensual",
    save: bool = True,
    **values: Any,
) -> Deliverable:
    """Un entregable contractual abierto, con la interventoría, que vence en `due`."""
    number = next(_numbers)
    fields: dict[str, Any] = {
        "org": world.org,
        "project": project or world.project,
        "code": f"ENT-{number:05d}",
        "title": title,
        "origin": "contract",
        "direction": direction,
        "counterpart_entity": world.supervisor,
        "due_on": due,
        "baseline_due_on": due,
        "assignee": assignee,
        "assigned_at": timezone.now() if assignee else None,
        "created_by": world.admin,
    }
    fields.update(values)
    if fields.get("series") is not None and "series_index" not in fields:
        # El siguiente lugar libre de la serie (revisión de C4b, I1).
        fields["series_index"] = Deliverable.objects.filter(series=fields["series"]).count() + 1
    found = Deliverable(**fields)
    if save:
        found.save()
    return found


def letter(
    world: CorrWorld,
    received_on: date,
    *,
    direction: str = "OUT",
    project: Project | None = None,
    subject: str = "Entrega",
    **values: Any,
) -> Communication:
    """Una comunicación informativa (no requiere respuesta) recibida o enviada en
    `received_on`: la entrega de un entregable."""
    return comm(
        world,
        received_on,
        direction=direction,
        project=project,
        subject=subject,
        requires_response=False,
        response_due_on=None,
        received_on=received_on,
        document_date=received_on,
        **values,
    )


def deliver(world: CorrWorld, deliverable: Deliverable, communication: Communication) -> None:
    """Liga una entrega sin pasar por el servicio."""
    DeliverableSubmission.objects.create(
        org=world.org, deliverable=deliverable, communication=communication, linked_by=world.admin
    )
