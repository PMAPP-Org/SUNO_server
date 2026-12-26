"""Comunicaciones de prueba del seguimiento (C4a), creadas directo en la BD: las secciones
necesitan muchas, con fechas límite exactas."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

from django.utils import timezone

from suno.core.access import Section
from suno.core.models import AppUser, Communication, Project, SectionGrant

from .factories import CorrWorld

_numbers = itertools.count(1)


def comm(
    world: CorrWorld,
    due: date,
    *,
    direction: str = "IN",
    assignee: AppUser | None = None,
    project: Project | None = None,
    subject: str = "Solicitud",
    save: bool = True,
    **values: Any,
) -> Communication:
    """Una comunicación abierta que vence en `due` (entrante de la interventoría o saliente)."""
    number = next(_numbers)
    fields: dict[str, Any] = {
        "org": world.org,
        "project": project or world.project,
        "direction": direction,
        "year": 2026,
        "sequence": number,
        "filing_number": f"T-{'E' if direction == 'IN' else 'S'}-2026-{number:05d}",
        "type": world.oficio,
        "subject": subject,
        "document_date": date(2026, 1, 2),
        "received_on": date(2026, 1, 2),
        "sender_entity": world.supervisor if direction == "IN" else None,
        "requires_response": True,
        "response_due_on": due,
        "assignee": assignee,
        "assigned_at": timezone.now() if assignee else None,
        "registered_by": world.admin,
    }
    fields.update(values)
    found = Communication(**fields)
    if save:
        found.save()
    return found


def revoke(user: AppUser, section: Any = Section.CORRESPONDENCE) -> None:
    """Le quita a `user` el acceso a una sección, como "Usuarios y accesos"."""
    SectionGrant.objects.filter(user=user, section=section).update(
        active=False, revoked_at=timezone.now()
    )
