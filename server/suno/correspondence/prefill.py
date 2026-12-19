"""Prellenado del formulario desde un `.eml` (spec 3.4). Todo es sugerencia: el usuario
confirma antes de radicar."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from django.db.models import QuerySet

from suno.core.context import RequestContext
from suno.core.models import Project

from .directory import Match, match_addresses
from .eml import Address
from .files import Staged
from .queries import duplicate_message, shared_message_ids
from .states import INBOUND

__all__ = ["prefill"]


def _parties(
    matches: Mapping[str, Match], addresses: Iterable[Address], skip: str | None
) -> tuple[list[str], list[str]]:
    entities: list[str] = []
    contacts: list[str] = []
    for address in addresses:
        match = matches.get(address.email)
        if match is None or match.entity is None:
            continue
        entity = str(match.entity.pk)
        if entity != skip and entity not in entities:
            entities.append(entity)
        if match.contact is not None and str(match.contact.pk) not in contacts:
            contacts.append(str(match.contact.pk))
    return entities, contacts


def prefill(
    ctx: RequestContext, staged: Staged, projects: QuerySet[Project]
) -> tuple[dict[str, Any], list[str]]:
    """(valores iniciales del formulario, avisos). Si el remitente es del directorio, la
    comunicación es entrante; si no, se pregunta (spec 3.4)."""
    parsed = staged.parsed
    if parsed is None:
        return {}, []
    matches = match_addresses(
        ctx, [parsed.sender.email, *(a.email for a in parsed.to), *(a.email for a in parsed.cc)]
    )
    initial: dict[str, Any] = {
        "subject": parsed.subject,
        "summary": parsed.body,
        "document_date": parsed.sent_on,
        "received_on": parsed.sent_on,
    }
    notes: list[str] = []
    sender = matches.get(parsed.sender.email)
    sender_entity: str | None = None
    if sender is not None and sender.entity is not None:
        sender_entity = str(sender.entity.pk)
        initial["direction"] = INBOUND
        initial["sender_entity"] = sender_entity
        if sender.contact is not None:
            initial["sender_contact"] = str(sender.contact.pk)
    else:
        notes.append(
            f"El remitente {parsed.sender.email} no está en el directorio: elige el sentido y "
            "las partes."
        )
    to_entities, to_contacts = _parties(matches, parsed.to, sender_entity)
    cc_entities, cc_contacts = _parties(matches, parsed.cc, sender_entity)
    if sender_entity is None and to_entities:
        initial["primary_recipient"] = to_entities.pop(0)
    initial["to_entities"] = to_entities
    initial["cc_entities"] = [e for e in cc_entities if e not in to_entities]
    initial["to_contacts"] = to_contacts
    initial["cc_contacts"] = [c for c in cc_contacts if c not in to_contacts]
    duplicate = duplicate_message(ctx, parsed.message_id, projects)
    if duplicate is not None and shared_message_ids(ctx, [parsed.message_id]):
        # El identificador lo traen varios correos (#182): puede ser otro.
        notes.append(
            f"{duplicate.filing_number} tiene el mismo identificador de correo: comprueba si es "
            "este mismo correo u otro."
        )
    elif duplicate is not None:
        notes.append(f"Este correo ya está radicado como {duplicate.filing_number}.")
    return initial, notes
