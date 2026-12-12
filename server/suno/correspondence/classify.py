"""Clasificación de un correo de la ingesta (correspondencia C2, spec 3). Puro: recibe las
cabeceras ya analizadas, la cuenta, la carpeta y un índice en memoria, y devuelve una decisión.

Orden (gana el primero que aplica):

1. **Hilo** por `In-Reply-To` y `References` contra `Communication.message_id`.
2. **Radicado reservado** (solo en Enviados): el asunto trae el radicado de una saliente sin
   original. Va **antes** del hilo por radicado en el asunto: si no, ese mismo radicado lo
   tomaría el paso 3 como seguimiento y el paso 2 no ocurriría nunca (⚑D15).
3. **Hilo** por radicado en el asunto contra `filing_number`.
4. **Reglas** activas por prioridad.
5. En modo personal, lo que no viene de una parte del directorio se **ignora**.
6. **Obra por defecto** de la cuenta, a la bandeja.
7. **Ninguna**: a la bandeja sin propuesta.

Un hilo que apunta a comunicaciones de **dos obras** es ambiguo y no decide (⚑D14).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from .eml import Address, HeaderInfo

__all__ = [
    "ATTACH",
    "FILE",
    "IGNORE",
    "INBOX",
    "Decision",
    "Index",
    "MailContext",
    "Party",
    "ReservedRef",
    "RuleSpec",
    "ThreadRef",
    "classify",
    "filing_candidates",
    "normalize",
    "parties",
    "rule_matches",
]

FILE = "file"
INBOX = "inbox"
ATTACH = "attach"
IGNORE = "ignore"
#: Radicado de C1 (`PREFIJO-E|S-AAAA-NNNN`), buscado en el asunto en mayúsculas.
_NUMBER = re.compile(r"[A-Z0-9][A-Z0-9-]*-[ES]-\d{4}-\d{4,}")
AMBIGUOUS = "El hilo apunta a comunicaciones de varias obras: elige la obra a mano."


@dataclass(frozen=True)
class Party:
    """Lo que el directorio sabe de una dirección."""

    entity_id: UUID | None
    contact_id: UUID | None = None


@dataclass(frozen=True)
class ThreadRef:
    communication_id: UUID
    project_id: UUID
    filing_number: str
    direction: str
    requires_response: bool
    type_id: UUID
    #: La contraparte: en una entrante, la remitente; en una saliente, el destinatario principal.
    counterpart_id: UUID | None


@dataclass(frozen=True)
class ReservedRef:
    communication_id: UUID
    project_id: UUID
    filing_number: str


@dataclass(frozen=True)
class RuleSpec:
    id: UUID
    priority: int
    account_id: UUID | None
    folder: str
    party_email: str
    party_domain: str
    #: Si la regla trae entidad: sus correos de contacto activos y sus dominios.
    entity_id: UUID | None
    entity_emails: frozenset[str]
    entity_domains: frozenset[str]
    #: Normalizados (`normalize`).
    terms: tuple[str, ...]
    project_id: UUID
    type_id: UUID
    requires_response: bool | None
    action: str


@dataclass(frozen=True)
class MailContext:
    account_id: UUID
    #: `dedicated` o `personal`.
    mode: str
    #: `inbox` o `sent`.
    folder: str
    default_project_id: UUID | None = None


@dataclass(frozen=True)
class Index:
    rules: Sequence[RuleSpec] = ()
    #: Por dirección en minúscula: solo las que el directorio conoce.
    parties: Mapping[str, Party] = field(default_factory=dict)
    #: Por `Message-ID` y por radicado, las comunicaciones no anuladas de la organización, de la
    #: más reciente a la más vieja.
    threads: Mapping[str, Sequence[ThreadRef]] = field(default_factory=dict)
    numbers: Mapping[str, Sequence[ThreadRef]] = field(default_factory=dict)
    #: Por radicado: salientes no anuladas y sin original.
    reserved: Mapping[str, Sequence[ReservedRef]] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    project_id: UUID | None = None
    type_id: UUID | None = None
    #: Entidad propuesta (la parte del directorio, o la de la regla o del hilo).
    entity_id: UUID | None = None
    rule_id: UUID | None = None
    requires_response: bool | None = None
    thread: ThreadRef | None = None
    #: El correo responde a `thread` (se liga como respuesta).
    responds: bool = False
    reserved: ReservedRef | None = None
    note: str = ""


def normalize(text: str) -> str:
    """Sin tildes ni mayúsculas, con los espacios colapsados."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.split())


def filing_candidates(subject: str) -> tuple[str, ...]:
    """Radicados posibles en el asunto. `REF-OB-1-E-2026-0001` da también `OB-1-E-2026-0001`
    y `1-E-2026-0001`: la expresión no sabe dónde empieza el prefijo; la BD sí."""
    found: list[str] = []
    for match in _NUMBER.findall(subject.upper()):
        parts = match.split("-")
        # Los cuatro últimos trozos son `X-E-AAAA-NNNN` con X el final del prefijo.
        for start in range(0, len(parts) - 3):
            candidate = "-".join(parts[start:])
            if candidate not in found:
                found.append(candidate)
    return tuple(found)


def parties(headers: HeaderInfo, folder: str) -> tuple[Address, ...]:
    """En Recibidos, el remitente; en Enviados, todos los destinatarios (con la copia oculta)."""
    if folder == "inbox":
        return (headers.sender,) if headers.sender is not None else ()
    return (*headers.to, *headers.cc, *headers.bcc)


def _main_party(headers: HeaderInfo, folder: str, index: Index) -> Party | None:
    for address in parties(headers, folder):
        found = index.parties.get(address.email)
        if found is not None and found.entity_id is not None:
            return found
    return None


def rule_matches(rule: RuleSpec, context: MailContext, headers: HeaderInfo) -> bool:
    if rule.account_id is not None and rule.account_id != context.account_id:
        return False
    if rule.folder not in ("any", context.folder):
        return False
    emails = [address.email for address in parties(headers, context.folder)]
    domains = [email.rsplit("@", 1)[-1] for email in emails]
    if rule.party_email and rule.party_email not in emails:
        return False
    if rule.party_domain and rule.party_domain not in domains:
        return False
    if rule.entity_id is not None and not any(
        email in rule.entity_emails or domain in rule.entity_domains
        for email, domain in zip(emails, domains, strict=True)
    ):
        return False
    if rule.terms:
        subject = normalize(headers.subject)
        if not any(term in subject for term in rule.terms):
            return False
    return True


def _one_project(refs: Iterable[ThreadRef]) -> tuple[ThreadRef | None, bool]:
    """La más reciente, si todas son de la misma obra; si no, ambiguo."""
    found = list(refs)
    if not found:
        return None, False
    if len({ref.project_id for ref in found}) > 1:
        return None, True
    return found[0], False


def _thread_decision(ref: ThreadRef, context: MailContext, main: Party | None) -> Decision:
    direction = "IN" if context.folder == "inbox" else "OUT"
    return Decision(
        action=FILE,
        reason="thread",
        project_id=ref.project_id,
        type_id=ref.type_id,
        entity_id=main.entity_id if main is not None else ref.counterpart_id,
        thread=ref,
        responds=ref.requires_response and ref.direction != direction,
    )


def classify(headers: HeaderInfo, context: MailContext, index: Index) -> Decision:
    main = _main_party(headers, context.folder, index)
    note = ""
    # 1. Hilo por Message-ID.
    for message_id in headers.thread_ids:
        ref, ambiguous = _one_project(index.threads.get(message_id, ()))
        if ref is not None:
            return _thread_decision(ref, context, main)
        if ambiguous:
            note = AMBIGUOUS
            break
    numbers = filing_candidates(headers.subject)
    # 2. Radicado reservado (Enviados).
    if context.folder == "sent":
        for number in numbers:
            reserved = list(index.reserved.get(number, ()))
            if len(reserved) == 1:
                return Decision(
                    action=ATTACH,
                    reason="reserved_number",
                    project_id=reserved[0].project_id,
                    reserved=reserved[0],
                    entity_id=main.entity_id if main is not None else None,
                )
    # 3. Hilo por radicado en el asunto.
    if not note:
        for number in numbers:
            ref, ambiguous = _one_project(index.numbers.get(number, ()))
            if ref is not None:
                return _thread_decision(ref, context, main)
            if ambiguous:
                note = AMBIGUOUS
                break
    # 4. Reglas.
    for rule in sorted(index.rules, key=lambda item: item.priority):
        if not rule_matches(rule, context, headers):
            continue
        return Decision(
            action=FILE if rule.action == "file" else INBOX,
            reason="rule",
            project_id=rule.project_id,
            type_id=rule.type_id,
            entity_id=main.entity_id if main is not None else rule.entity_id,
            rule_id=rule.id,
            requires_response=rule.requires_response,
            note=note,
        )
    # 5. Modo personal: solo lo del directorio.
    if context.mode == "personal" and main is None and not note:
        return Decision(action=IGNORE, reason="none")
    entity = main.entity_id if main is not None else None
    # 6. Obra por defecto.
    if context.default_project_id is not None:
        return Decision(
            action=INBOX,
            reason="default_project",
            project_id=context.default_project_id,
            entity_id=entity,
            note=note,
        )
    # 7. Ninguna.
    return Decision(action=INBOX, reason="none", entity_id=entity, note=note)
