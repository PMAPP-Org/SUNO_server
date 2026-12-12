"""Reglas de clasificación (correspondencia C2, spec 1.4 y 6.2).

- Las gestiona el Gestor de toda la organización, con la organización bloqueada (así la prioridad
  nueva, `max + 1`, no se repite). No se borran: se desactivan.
- Subir o bajar intercambia la prioridad con la vecina; la unicidad `(org, priority)` es diferida
  y se comprueba al final de la transacción (⚑D19).
- "Probar regla" evalúa la regla del formulario, sin guardarla, contra los últimos 50 correos de
  la bandeja con la misma función que la ingesta (`classify.rule_matches`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Max
from django.http import Http404

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    CommunicationType,
    CorrespondenceEntity,
    MailAccount,
    MailMessage,
    MailOutcome,
    MailRule,
    Project,
    RuleAction,
    RuleFolder,
)
from suno.core.policies import can_manage_mail_ingest
from suno.core.scoping import lock_organization, scoped_qs

from .classify import MailContext, normalize, rule_matches
from .common import CorrespondenceRejected
from .eml import Address, HeaderInfo
from .mail_ingest import entity_parties, rule_spec

__all__ = [
    "SAMPLE_SIZE",
    "RuleData",
    "create_rule",
    "move_rule",
    "rule_errors",
    "rule_from_message",
    "sample_matches",
    "update_rule",
]

SAMPLE_SIZE = 50
MAX_NAME = 120
MAX_TERMS = 20
MAX_TERM = 120
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_REPLY_PREFIX = re.compile(r"^\s*((re|rv|fw|fwd|reenviar|respuesta)\s*:\s*)+", re.IGNORECASE)


@dataclass(frozen=True)
class RuleData:
    name: str
    project_id: UUID
    type_id: UUID
    action: str
    folder: str = "any"
    account_id: UUID | None = None
    party_email: str = ""
    party_domain: str = ""
    party_entity_id: UUID | None = None
    subject_terms: tuple[str, ...] = ()
    requires_response: bool | None = None
    is_active: bool = True

    def cleaned_terms(self) -> list[str]:
        terms: list[str] = []
        for term in self.subject_terms:
            value = " ".join(term.split())
            if value and value not in terms:
                terms.append(value)
        return terms


def rule_errors(data: RuleData) -> list[str]:
    errors: list[str] = []
    if not data.name.strip():
        errors.append("Escribe el nombre de la regla.")
    elif len(data.name.strip()) > MAX_NAME:
        errors.append(f"El nombre pasa de {MAX_NAME} caracteres.")
    if data.action not in RuleAction.values:
        errors.append("Elige qué hace la regla.")
    if data.folder not in RuleFolder.values:
        errors.append("Elige la carpeta.")
    email = data.party_email.strip().lower()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            errors.append("El correo de la parte no es válido.")
    domain = data.party_domain.strip().lower().lstrip("@")
    if domain and (len(domain) > 253 or not _DOMAIN.match(domain)):
        errors.append("El dominio no es válido (por ejemplo interventoria.com).")
    terms = data.cleaned_terms()
    if len(terms) > MAX_TERMS:
        errors.append(f"Una regla lleva como mucho {MAX_TERMS} términos.")
    if any(len(term) > MAX_TERM for term in terms):
        errors.append(f"Un término pasa de {MAX_TERM} caracteres.")
    if any(not normalize(term) for term in terms):
        # Sin tildes ni mayúsculas quedaría vacío y la regla no tendría esa condición: coincidiría
        # con todo (revisión de C2).
        errors.append("Un término del asunto queda vacío sin tildes: escribe letras o números.")
    if not (email or domain or data.party_entity_id or terms):
        errors.append(
            "Una regla necesita al menos una condición: correo, dominio, entidad o términos."
        )
    return errors


def _fields(ctx: RequestContext, data: RuleData, keep: MailRule | None) -> dict[str, Any]:
    errors: list[str] = []
    if not scoped_qs(ctx, Project).filter(pk=data.project_id).exists():
        errors.append("Elige una obra de la organización.")
    kind = scoped_qs(ctx, CommunicationType).filter(pk=data.type_id).first()
    if kind is None or (not kind.is_active and (keep is None or keep.type_id != kind.pk)):
        errors.append("Elige un tipo de comunicación activo.")
    if data.party_entity_id is not None:
        entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=data.party_entity_id).first()
        if entity is None or (
            not entity.is_active and (keep is None or keep.party_entity_id != entity.pk)
        ):
            errors.append("Elige una entidad activa del directorio.")
    if (
        data.account_id is not None
        and not scoped_qs(ctx, MailAccount).filter(pk=data.account_id).exists()
    ):
        errors.append("Elige una cuenta de la organización.")
    if errors:
        raise CorrespondenceRejected(errors)
    return {
        "name": data.name.strip(),
        "is_active": data.is_active,
        "account_id": data.account_id,
        "folder": data.folder,
        "party_email": data.party_email.strip().lower(),
        "party_domain": data.party_domain.strip().lower().lstrip("@"),
        "party_entity_id": data.party_entity_id,
        "subject_terms": data.cleaned_terms(),
        "project_id": data.project_id,
        "type_id": data.type_id,
        "requires_response": data.requires_response,
        "action": data.action,
    }


def _metadata(rule: MailRule) -> dict[str, Any]:
    return {
        "name": rule.name,
        "priority": rule.priority,
        "is_active": rule.is_active,
        "action": rule.action,
        "project": str(rule.project_id),
        "type": str(rule.type_id),
    }


def _check(ctx: RequestContext) -> None:
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied


def create_rule(ctx: RequestContext, data: RuleData) -> MailRule:
    _check(ctx)
    errors = rule_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        values = _fields(ctx, data, None)
        top = scoped_qs(ctx, MailRule).aggregate(top=Max("priority"))["top"] or 0
        rule = scoped_qs(ctx, MailRule).create(
            org_id=ctx.org_id, priority=top + 1, created_by_id=ctx.user_id, **values
        )
        audit.record(
            ctx,
            action=AuditAction.MAIL_RULE_CREATED,
            target=f"mail_rule:{rule.pk}",
            metadata=_metadata(rule),
        )
    return rule


def _locked(ctx: RequestContext, rule_id: UUID) -> MailRule:
    found = scoped_qs(ctx, MailRule).select_for_update().filter(pk=rule_id).first()
    if found is None:
        raise Http404
    return found


def update_rule(ctx: RequestContext, rule_id: UUID, data: RuleData) -> MailRule:
    _check(ctx)
    errors = rule_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        rule = _locked(ctx, rule_id)
        values = _fields(ctx, data, rule)
        changed = [name for name, value in values.items() if getattr(rule, name) != value]
        for name, value in values.items():
            setattr(rule, name, value)
        rule.updated_by_id = ctx.user_id
        rule.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_RULE_UPDATED,
            target=f"mail_rule:{rule.pk}",
            metadata={**_metadata(rule), "changed": changed},
        )
    return rule


def move_rule(ctx: RequestContext, rule_id: UUID, up: bool) -> MailRule:
    """Intercambia la prioridad con la regla de arriba (`up`) o la de abajo."""
    _check(ctx)
    with transaction.atomic():
        lock_organization(ctx)
        rule = _locked(ctx, rule_id)
        rows = scoped_qs(ctx, MailRule).select_for_update()
        neighbor = (
            rows.filter(priority__lt=rule.priority).order_by("-priority").first()
            if up
            else rows.filter(priority__gt=rule.priority).order_by("priority").first()
        )
        if neighbor is None:
            return rule
        before = rule.priority
        rule.priority, neighbor.priority = neighbor.priority, rule.priority
        rule.save(update_fields=["priority"])
        neighbor.save(update_fields=["priority"])
        audit.record(
            ctx,
            action=AuditAction.MAIL_RULE_MOVED,
            target=f"mail_rule:{rule.pk}",
            metadata={"name": rule.name, "before": before, "after": rule.priority},
        )
    return rule


def _headers(message: MailMessage) -> HeaderInfo:
    return HeaderInfo(
        sender=Address(message.from_name, message.from_address) if message.from_address else None,
        to=tuple(Address("", email) for email in message.to_addresses),
        cc=tuple(Address("", email) for email in message.cc_addresses),
        bcc=(),
        subject=message.subject,
        message_id=message.message_id,
        in_reply_to="",
        references=(),
        sent_at=message.sent_at,
    )


def sample_matches(ctx: RequestContext, data: RuleData) -> list[MailMessage]:
    """Los correos de la bandeja (los 50 más recientes) que la regla tomaría."""
    _check(ctx)
    errors = rule_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    draft = MailRule(
        id=uuid4(),
        org_id=ctx.org_id,
        priority=1,
        **{**_fields(ctx, data, None), "is_active": True},
    )
    emails, domains = entity_parties(ctx, [data.party_entity_id])
    spec = rule_spec(
        draft, emails.get(data.party_entity_id, ()), domains.get(data.party_entity_id, ())
    )
    sample = (
        scoped_qs(ctx, MailMessage)
        .select_related("account")
        .filter(outcome=MailOutcome.INBOX)
        .order_by("-received_at")[:SAMPLE_SIZE]
    )
    return [
        message
        for message in sample
        if rule_matches(
            spec,
            MailContext(
                account_id=message.account_id,
                mode=message.account.mode,
                folder=message.folder_role,
            ),
            _headers(message),
        )
    ]


def rule_from_message(message: MailMessage) -> dict[str, Any]:
    """Valores iniciales de "Crear regla a partir de este correo": la parte y el asunto sin
    `RE:`/`RV:`."""
    party = message.from_address if message.folder_role == "inbox" else ""
    if message.folder_role == "sent" and message.to_addresses:
        party = message.to_addresses[0]
    subject = _REPLY_PREFIX.sub("", message.subject).strip()[:MAX_TERM]
    return {
        "name": (subject or party)[:MAX_NAME],
        "account": str(message.account_id),
        "folder": message.folder_role,
        "party_email": party,
        "subject_terms": subject,
        "project": str(message.proposed_project_id) if message.proposed_project_id else "",
        "type": str(message.proposed_type_id) if message.proposed_type_id else "",
        "action": "inbox",
    }
