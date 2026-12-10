"""Directorio de la organización (correspondencia C1, spec 1.1): entidades y contactos.

- Leer: cualquier rol de la sección. Crear: Gestor y Colaborador (este, sin plazos). Editar,
  desactivar y fijar plazos: el Gestor con alcance de organización (⚑D4).
- Toda escritura bloquea antes la organización (`lock_organization`, ⚑D16): así se serializan
  los nombres, los correos de contacto y la regla "un dominio, una entidad activa".
- Nada se borra: se desactiva.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import CorrespondenceContact, CorrespondenceEntity, EntityRole
from suno.core.policies import (
    can_add_correspondence_contacts,
    can_manage_correspondence_directory,
)
from suno.core.scoping import lock_organization, scoped_qs

from .common import CorrespondenceRejected, term_errors

__all__ = [
    "PUBLIC_DOMAINS",
    "ContactData",
    "EntityData",
    "Match",
    "create_contact",
    "create_entity",
    "match_addresses",
    "parse_domains",
    "update_contact",
    "update_entity",
]

#: No identifican una entidad (spec 1.1).
PUBLIC_DOMAINS = frozenset({"gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com"})
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_EMAIL = re.compile(r"^[^@\s]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")
_SPLIT = re.compile(r"[,;\s]+")
MAX_ENTITY_NAME = 200
MAX_TAX_ID = 40
MAX_DOMAINS = 20
MAX_DOMAIN = 253
MAX_CONTACT_NAME = 160
MAX_POSITION = 120
MAX_EMAIL = 254
MAX_PHONE = 40
TERMS_ONLY_MANAGER = "Solo el Gestor de toda la organización fija plazos de una entidad."


@dataclass(frozen=True)
class EntityData:
    name: str
    role: str = "other"
    tax_id: str = ""
    email_domains: tuple[str, ...] = ()
    inbound_days: int | None = None
    inbound_kind: str | None = None
    outbound_days: int | None = None
    outbound_kind: str | None = None
    is_active: bool = True

    @property
    def has_terms(self) -> bool:
        return self.inbound_days is not None or self.outbound_days is not None


@dataclass(frozen=True)
class ContactData:
    entity_id: UUID
    name: str
    position: str = ""
    email: str = ""
    phone: str = ""
    is_active: bool = True


@dataclass(frozen=True)
class Match:
    """Lo que el directorio sabe de una dirección: contacto exacto o, si no, entidad por
    dominio (spec 3.4)."""

    email: str
    entity: CorrespondenceEntity | None = None
    contact: CorrespondenceContact | None = None


def parse_domains(text: str) -> tuple[str, ...]:
    """Separados por comas, punto y coma o espacios; en minúscula, sin `@` y sin repetir."""
    found: list[str] = []
    for raw in _SPLIT.split(text):
        domain = raw.strip().lower().lstrip("@")
        if domain and domain not in found:
            found.append(domain)
    return tuple(found)


def _length(value: str, limit: int, what: str) -> list[str]:
    return [f"{what} pasa de {limit} caracteres."] if len(value.strip()) > limit else []


def entity_errors(data: EntityData) -> list[str]:
    errors: list[str] = []
    if not data.name.strip():
        errors.append("Escribe el nombre de la entidad.")
    errors += _length(data.name, MAX_ENTITY_NAME, "El nombre")
    errors += _length(data.tax_id, MAX_TAX_ID, "El NIT")
    if data.role not in EntityRole.values:
        errors.append("Elige el tipo de entidad.")
    if len(data.email_domains) > MAX_DOMAINS:
        errors.append(f"Una entidad lleva como mucho {MAX_DOMAINS} dominios.")
    for domain in data.email_domains:
        if domain in PUBLIC_DOMAINS:
            errors.append(f"{domain} es un correo público: no identifica una entidad.")
        elif len(domain) > MAX_DOMAIN or not _DOMAIN.match(domain):
            errors.append(f"{domain} no es un dominio válido.")
    errors += term_errors(data.inbound_days, data.inbound_kind, "Plazo para responderle")
    errors += term_errors(data.outbound_days, data.outbound_kind, "Plazo en que nos responde")
    return errors


def _entity_fields(data: EntityData) -> dict[str, Any]:
    return {
        "name": data.name.strip(),
        "tax_id": data.tax_id.strip(),
        "role": data.role,
        "email_domains": list(data.email_domains),
        "inbound_response_days": data.inbound_days,
        "inbound_day_kind": data.inbound_kind if data.inbound_days is not None else None,
        "outbound_response_days": data.outbound_days,
        "outbound_day_kind": data.outbound_kind if data.outbound_days is not None else None,
        "is_active": data.is_active,
    }


def _entity_metadata(entity: CorrespondenceEntity) -> dict[str, Any]:
    return {
        "name": entity.name,
        "role": entity.role,
        "domains": list(entity.email_domains),
        "active": entity.is_active,
        "inbound": [entity.inbound_response_days, entity.inbound_day_kind],
        "outbound": [entity.outbound_response_days, entity.outbound_day_kind],
    }


def _entity_clashes(
    ctx: RequestContext, data: EntityData, exclude: UUID | None = None
) -> list[str]:
    """Con la organización bloqueada: nombre repetido y dominios de otra entidad activa."""
    errors: list[str] = []
    named = scoped_qs(ctx, CorrespondenceEntity).filter(name__iexact=data.name.strip())
    if exclude is not None:
        named = named.exclude(pk=exclude)
    if named.exists():
        errors.append(f"Ya hay una entidad llamada {data.name.strip()}.")
    if data.is_active and data.email_domains:
        others = scoped_qs(ctx, CorrespondenceEntity).filter(
            is_active=True, email_domains__overlap=list(data.email_domains)
        )
        if exclude is not None:
            others = others.exclude(pk=exclude)
        for other in others.order_by("name"):
            shared = ", ".join(sorted(set(other.email_domains) & set(data.email_domains)))
            errors.append(f"El dominio {shared} ya es de {other.name}.")
    return errors


def create_entity(ctx: RequestContext, data: EntityData) -> CorrespondenceEntity:
    if not can_add_correspondence_contacts(ctx, ctx.org_id):
        raise PermissionDenied
    if data.has_terms and not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise CorrespondenceRejected([TERMS_ONLY_MANAGER])
    errors = entity_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        errors = _entity_clashes(ctx, data)
        if errors:
            raise CorrespondenceRejected(errors)
        entity = scoped_qs(ctx, CorrespondenceEntity).create(
            org_id=ctx.org_id, created_by_id=ctx.user_id, **_entity_fields(data)
        )
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_ENTITY_CREATED,
            target=f"correspondence_entity:{entity.pk}",
            metadata=_entity_metadata(entity),
        )
    return entity


def update_entity(ctx: RequestContext, entity_id: UUID, data: EntityData) -> CorrespondenceEntity:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = entity_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        entity = (
            scoped_qs(ctx, CorrespondenceEntity).select_for_update().filter(pk=entity_id).first()
        )
        if entity is None:
            raise Http404
        errors = _entity_clashes(ctx, data, exclude=entity.pk)
        if errors:
            raise CorrespondenceRejected(errors)
        before = _entity_metadata(entity)
        for field, value in _entity_fields(data).items():
            setattr(entity, field, value)
        entity.updated_by_id = ctx.user_id
        entity.save()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_ENTITY_UPDATED,
            target=f"correspondence_entity:{entity.pk}",
            metadata={"before": before, "after": _entity_metadata(entity)},
        )
    return entity


def contact_errors(data: ContactData) -> list[str]:
    errors: list[str] = []
    if not data.name.strip():
        errors.append("Escribe el nombre del contacto.")
    errors += _length(data.name, MAX_CONTACT_NAME, "El nombre")
    errors += _length(data.position, MAX_POSITION, "El cargo")
    errors += _length(data.phone, MAX_PHONE, "El teléfono")
    email = data.email.strip().lower()
    if email and (len(email) > MAX_EMAIL or not _EMAIL.match(email)):
        errors.append(f"{email} no es un correo válido.")
    return errors


def _contact_fields(data: ContactData) -> dict[str, Any]:
    return {
        "entity_id": data.entity_id,
        "name": data.name.strip(),
        "position": data.position.strip(),
        "email": data.email.strip().lower(),
        "phone": data.phone.strip(),
        "is_active": data.is_active,
    }


def _contact_metadata(contact: CorrespondenceContact) -> dict[str, Any]:
    return {
        "entity": str(contact.entity_id),
        "name": contact.name,
        "email": contact.email,
        "active": contact.is_active,
    }


def _active_entity(ctx: RequestContext, entity_id: UUID) -> CorrespondenceEntity:
    entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id, is_active=True).first()
    if entity is None:
        raise CorrespondenceRejected(["Elige una entidad activa del directorio."])
    return entity


def _contact_clashes(
    ctx: RequestContext, data: ContactData, exclude: UUID | None = None
) -> list[str]:
    email = data.email.strip().lower()
    if not (data.is_active and email):
        return []
    found = scoped_qs(ctx, CorrespondenceContact).select_related("entity")
    found = found.filter(is_active=True, email=email)
    if exclude is not None:
        found = found.exclude(pk=exclude)
    other = found.first()
    if other is None:
        return []
    return [f"El correo {email} ya es de {other.name} ({other.entity.name})."]


def create_contact(ctx: RequestContext, data: ContactData) -> CorrespondenceContact:
    if not can_add_correspondence_contacts(ctx, ctx.org_id):
        raise PermissionDenied
    errors = contact_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        _active_entity(ctx, data.entity_id)
        errors = _contact_clashes(ctx, data)
        if errors:
            raise CorrespondenceRejected(errors)
        contact = scoped_qs(ctx, CorrespondenceContact).create(
            org_id=ctx.org_id, created_by_id=ctx.user_id, **_contact_fields(data)
        )
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_CONTACT_CREATED,
            target=f"correspondence_contact:{contact.pk}",
            metadata=_contact_metadata(contact),
        )
    return contact


def update_contact(
    ctx: RequestContext, contact_id: UUID, data: ContactData
) -> CorrespondenceContact:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = contact_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        contact = (
            scoped_qs(ctx, CorrespondenceContact).select_for_update().filter(pk=contact_id).first()
        )
        if contact is None:
            raise Http404
        if data.entity_id != contact.entity_id:
            _active_entity(ctx, data.entity_id)
        errors = _contact_clashes(ctx, data, exclude=contact.pk)
        if errors:
            raise CorrespondenceRejected(errors)
        before = _contact_metadata(contact)
        for field, value in _contact_fields(data).items():
            setattr(contact, field, value)
        contact.updated_by_id = ctx.user_id
        contact.save()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_CONTACT_UPDATED,
            target=f"correspondence_contact:{contact.pk}",
            metadata={"before": before, "after": _contact_metadata(contact)},
        )
    return contact


def match_addresses(ctx: RequestContext, emails: Iterable[str]) -> dict[str, Match]:
    """Por dirección (en minúscula): el contacto activo con ese correo exacto y su entidad; si
    no hay, la entidad activa con ese dominio. Dos consultas, sin importar cuántas sean."""
    wanted = sorted({email.strip().lower() for email in emails if "@" in email})
    if not wanted:
        return {}
    contacts = {
        contact.email: contact
        for contact in scoped_qs(ctx, CorrespondenceContact)
        .select_related("entity")
        .filter(is_active=True, entity__is_active=True, email__in=wanted)
    }
    domains = sorted({email.rsplit("@", 1)[1] for email in wanted})
    by_domain: dict[str, CorrespondenceEntity] = {}
    for entity in (
        scoped_qs(ctx, CorrespondenceEntity)
        .filter(is_active=True, email_domains__overlap=domains)
        .order_by("name")
    ):
        for domain in entity.email_domains:
            by_domain.setdefault(domain, entity)
    found: dict[str, Match] = {}
    for email in wanted:
        contact = contacts.get(email)
        if contact is not None:
            found[email] = Match(email=email, entity=contact.entity, contact=contact)
        else:
            found[email] = Match(email=email, entity=by_domain.get(email.rsplit("@", 1)[1]))
    return found
