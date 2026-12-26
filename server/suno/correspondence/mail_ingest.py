"""Un correo de la ingesta, de las cabeceras al registro (correspondencia C2, spec 2 y 3).

- `load_rules` y `thread_index` arman el índice en memoria de `classify` (dos o tres consultas
  por correo, sin importar cuántas reglas o comunicaciones haya).
- `ingest_message` corre **una transacción por correo** con el cursor de la carpeta bloqueado
  (orden: cursor → proyecto → `nonce` → contador → comunicaciones, ⚑D6), y el cursor avanza en
  ella. Los bytes van al almacén **antes** (como en C1): si la transacción se deshace, quedan sin
  fila `Blob` y los borra el GC de subidas sin confirmar.
- Lo que no se puede radicar solo (falta el remitente, una regla apunta a un tipo inactivo, no
  hay plazo…) va a la bandeja con el motivo: no se pierde.
- Un correo ya visto en la organización (mismo `Message-ID`, remitente, asunto y fecha) se salta.
  Si el `Message-ID` lo trae **otro** correo (un remitente mal configurado, #182), se guarda con
  el siguiente `repeat_number` y va **siempre** a la bandeja con una nota: no se radica solo.
- La unicidad de la BD sobre `Message-ID` y `repeat_number` cierra la carrera entre dos cuentas
  (⚑D5): la que pierde compara otra vez, ya con la fila de la otra (`_store_once`).
- Un correo se identifica por `uidvalidity` y `uid` (IMAP) o por `external_id` (Microsoft, C3).
  Con `external_id` el cursor también se bloquea, pero no avanza aquí: el lector de Microsoft
  guarda el avance por página (`graph_reader`).
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from suno.attachments.blobstore import BlobStore
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationFile,
    CommunicationRecipientEntity,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    MailAccount,
    MailFolderCursor,
    MailMessage,
    MailRule,
    Project,
)
from suno.core.models.mail import MESSAGE_ID_UNIQUE
from suno.core.scoping import scoped_qs

from .assignees import default_assignee_id
from .catalog import resolve_term
from .classify import (
    ATTACH,
    FILE,
    Decision,
    Index,
    MailContext,
    Party,
    ReservedRef,
    RuleSpec,
    ThreadRef,
    classify,
    filing_candidates,
    normalize,
)
from .common import REPEATED_ID, CorrespondenceRejected, with_message_ids
from .directory import match_addresses
from .eml import Address, EmlRejected, HeaderInfo, ParsedEmail, parse_eml
from .files import StagedFile, register_staged, stage_email
from .queries import shared_message_ids
from .services import CommunicationData, attach_mail_original, file_from_mail
from .states import INBOUND, OUTBOUND

__all__ = [
    "DUPLICATE",
    "IGNORED",
    "Outcome",
    "build_index",
    "classify_headers",
    "ingest_message",
    "load_rules",
    "locked_cursor",
    "record_too_large",
    "repeat_number",
    "rule_spec",
]

DUPLICATE = "duplicate"
IGNORED = "ignored"
SAME_DATE_MARGIN = timedelta(minutes=1)
#: Intentos de guardar cuando otra cuenta toma antes el mismo número (cada uno ve una fila más).
STORE_TRIES = 10
NO_SUBJECT = "(sin asunto)"
MAX_NOTE = 300
UNREADABLE = "No se pudo leer el correo"
WITHOUT_TERM = "Requiere respuesta y ningún plazo trae días: escribe la fecha límite a mano."


@dataclass(frozen=True)
class Outcome:
    #: `filed`, `inbox`, `too_large`, `duplicate` o `ignored`.
    kind: str
    message: MailMessage | None = None


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.TIME_ZONE)


def rule_spec(rule: MailRule, emails: Iterable[str] = (), domains: Iterable[str] = ()) -> RuleSpec:
    return RuleSpec(
        id=rule.pk,
        priority=rule.priority,
        account_id=rule.account_id,
        folder=rule.folder,
        party_email=rule.party_email,
        party_domain=rule.party_domain,
        entity_id=rule.party_entity_id,
        entity_emails=frozenset(emails),
        entity_domains=frozenset(domains),
        terms=tuple(normalize(term) for term in rule.subject_terms if normalize(term)),
        project_id=rule.project_id,
        type_id=rule.type_id,
        requires_response=rule.requires_response,
        action=rule.action,
    )


def entity_parties(
    ctx: RequestContext, entity_ids: Iterable[Any]
) -> tuple[dict[Any, set[str]], dict[Any, set[str]]]:
    """Correos de contacto activos y dominios de cada entidad (para las reglas con entidad)."""
    wanted = {pk for pk in entity_ids if pk is not None}
    emails: dict[Any, set[str]] = {pk: set() for pk in wanted}
    domains: dict[Any, set[str]] = {pk: set() for pk in wanted}
    if not wanted:
        return emails, domains
    for entity_id, email in (
        scoped_qs(ctx, CorrespondenceContact)
        .filter(entity_id__in=wanted, is_active=True)
        .exclude(email="")
        .values_list("entity_id", "email")
    ):
        emails[entity_id].add(email)
    for entity_id, entity_domains in (
        scoped_qs(ctx, CorrespondenceEntity)
        .filter(pk__in=wanted)
        .values_list("pk", "email_domains")
    ):
        domains[entity_id].update(entity_domains)
    return emails, domains


def load_rules(ctx: RequestContext, account: MailAccount) -> tuple[RuleSpec, ...]:
    """Las reglas activas que aplican a la cuenta, por prioridad (una vez por corrida)."""
    rules = list(
        scoped_qs(ctx, MailRule)
        .filter(is_active=True)
        .filter(Q(account__isnull=True) | Q(account=account))
        .order_by("priority")
    )
    emails, domains = entity_parties(ctx, (rule.party_entity_id for rule in rules))
    return tuple(
        rule_spec(rule, emails.get(rule.party_entity_id, ()), domains.get(rule.party_entity_id, ()))
        for rule in rules
    )


def _conversation_ids(ctx: RequestContext, account: MailAccount, conversation_id: str) -> set[Any]:
    """Las comunicaciones a las que quedó ligado otro correo de esa conversación de la cuenta."""
    if not conversation_id:
        return set()
    return set(
        scoped_qs(ctx, MailMessage)
        .filter(account=account, conversation_id=conversation_id, communication__isnull=False)
        .values_list("communication_id", flat=True)
    )


def build_index(
    ctx: RequestContext,
    headers: HeaderInfo,
    folder: str,
    rules: Sequence[RuleSpec],
    conversation_ids: Iterable[Any] = (),
) -> Index:
    """El índice de un correo: partes del directorio, hilos y radicados que cita."""
    emails = [a.email for a in (headers.sender, *headers.to, *headers.cc, *headers.bcc) if a]
    known = {
        email: Party(
            entity_id=match.entity.pk if match.entity is not None else None,
            contact_id=match.contact.pk if match.contact is not None else None,
        )
        for email, match in match_addresses(ctx, emails).items()
        if match.entity is not None
    }
    numbers = list(filing_candidates(headers.subject))
    ids = list(headers.thread_ids)
    same_conversation = set(conversation_ids)
    conversation: list[ThreadRef] = []
    threads: dict[str, list[ThreadRef]] = {}
    by_number: dict[str, list[ThreadRef]] = {}
    reserved: dict[str, list[ReservedRef]] = {}
    if ids or numbers or same_conversation:
        # Los hilos, por el MD5 del `Message-ID` (#185).
        by_thread = with_message_ids(scoped_qs(ctx, Communication), ids).values("pk")
        rows = list(
            scoped_qs(ctx, Communication)
            .filter(voided_at__isnull=True)
            .filter(
                Q(pk__in=by_thread) | Q(filing_number__in=numbers) | Q(pk__in=same_conversation)
            )
            .order_by("-registered_at", "-sequence")
        )
        primaries = dict(
            scoped_qs(ctx, CommunicationRecipientEntity)
            .filter(communication__in=rows, is_primary=True)
            .values_list("communication_id", "entity_id")
        )
        with_original = set(
            scoped_qs(ctx, CommunicationFile)
            .filter(communication__in=rows, role="original")
            .values_list("communication_id", flat=True)
        )
        for row in rows:
            ref = ThreadRef(
                communication_id=row.pk,
                project_id=row.project_id,
                filing_number=row.filing_number,
                direction=row.direction,
                requires_response=row.requires_response,
                type_id=row.type_id,
                counterpart_id=row.sender_entity_id
                if row.direction == INBOUND
                else primaries.get(row.pk),
            )
            if row.pk in same_conversation:
                conversation.append(ref)
            if row.message_id in ids:
                threads.setdefault(row.message_id, []).append(ref)
            if row.filing_number in numbers:
                by_number.setdefault(row.filing_number, []).append(ref)
                if row.direction == OUTBOUND and row.pk not in with_original and folder == "sent":
                    reserved.setdefault(row.filing_number, []).append(
                        ReservedRef(row.pk, row.project_id, row.filing_number)
                    )
    return Index(
        rules=rules, parties=known, threads=threads, numbers=by_number, reserved=reserved,
        conversation=conversation,
        shared_ids=shared_message_ids(ctx, threads),
    )  # fmt: skip


def classify_headers(
    ctx: RequestContext,
    account: MailAccount,
    folder: str,
    headers: HeaderInfo,
    rules: Sequence[RuleSpec],
    conversation_id: str = "",
) -> tuple[Decision, Index]:
    context = MailContext(
        account_id=account.pk,
        mode=account.mode,
        folder=folder,
        default_project_id=account.default_project_id,
    )
    same = _conversation_ids(ctx, account, "" if headers.thread_ids else conversation_id)
    index = build_index(ctx, headers, folder, rules, same)
    return classify(headers, context, index), index


def _same_mail(row: MailMessage, headers: HeaderInfo) -> bool:
    """¿Es el mismo correo? Remitente, asunto y fecha (con un minuto de margen, por si un
    proveedor redondea): una copia en otra carpeta o cuenta los trae iguales aunque sus bytes
    difieran (`Received`, `Delivered-To`). Sin fecha en alguno de los dos, no se compara."""
    fields = _header_fields(headers)
    if row.from_address.lower() != fields["from_address"].lower():
        return False
    if row.subject.strip() != fields["subject"].strip():
        return False
    if row.sent_at is None or headers.sent_at is None:
        return True
    return abs(row.sent_at - headers.sent_at) <= SAME_DATE_MARGIN


def repeat_number(
    ctx: RequestContext, account: MailAccount, headers: HeaderInfo, sha256: str = ""
) -> int | None:
    """Spec 2, paso 5. `None`: ya se leyó (la misma huella en la cuenta, o el mismo correo con
    ese `Message-ID` en la organización) o se cargó a mano en C1. Si no, el número con el que se
    guarda: 0, o el siguiente si el `Message-ID` ya lo traen otros correos distintos (#182).

    Se compara con **todas** las filas de ese `Message-ID`: también es repetida la copia del
    segundo correo. Con lo cargado a mano en C1 no hay remitente ni fecha del correo con qué
    comparar: si solo está ahí, cuenta como repetido."""
    if sha256 and scoped_qs(ctx, MailMessage).filter(account=account, sha256=sha256).exists():
        return None
    if not headers.message_id:
        return 0
    rows = list(
        with_message_ids(scoped_qs(ctx, MailMessage), [headers.message_id]).only(
            "pk", "from_address", "subject", "sent_at", "repeat_number"
        )
    )
    if any(_same_mail(row, headers) for row in rows):
        return None
    if rows:
        return max(row.repeat_number for row in rows) + 1
    if with_message_ids(scoped_qs(ctx, Communication), [headers.message_id]).exists():
        return None
    return 0


def _local_date(moment: datetime | None, arrival: datetime) -> date:
    """La fecha local de `Date`, o la de llegada; nunca futura (un reloj adelantado)."""
    today = timezone.localdate()
    value = (moment or arrival).astimezone(_tz()).date()
    return min(value, today)


def _parties_data(
    known: Mapping[str, Party], addresses: Iterable[Address], skip: Any
) -> tuple[list[Any], list[Any]]:
    entities: list[Any] = []
    contacts: list[Any] = []
    for address in addresses:
        party = known.get(address.email)
        if party is None or party.entity_id is None:
            continue
        if party.entity_id != skip and party.entity_id not in entities:
            entities.append(party.entity_id)
        if party.contact_id is not None and party.contact_id not in contacts:
            contacts.append(party.contact_id)
    return entities, contacts


def filing_data(
    ctx: RequestContext,
    project: Project,
    decision: Decision,
    headers: HeaderInfo,
    parsed: ParsedEmail,
    index: Index,
    folder: str,
    arrival: datetime,
) -> CommunicationData:
    """Lo que la radicación automática manda al servicio de C1 (spec 3, "Al radicar")."""
    direction = INBOUND if folder == "inbox" else OUTBOUND
    received = _local_date(headers.sent_at, arrival)
    kind = scoped_qs(ctx, CommunicationType).filter(pk=decision.type_id).first()
    if kind is None:
        raise CorrespondenceRejected(["La regla apunta a un tipo que ya no existe."])
    known = index.parties
    sender = known.get(headers.sender.email) if headers.sender is not None else None
    if direction == INBOUND:
        sender_entity = sender.entity_id if sender is not None else decision.entity_id
        sender_contact = (
            sender.contact_id if sender is not None and sender.entity_id == sender_entity else None
        )
        primary = None
        counterpart = sender_entity
        to_entities, to_contacts = _parties_data(known, headers.to, sender_entity)
        cc_entities, cc_contacts = _parties_data(known, headers.cc, sender_entity)
    else:
        sender_entity = sender_contact = None
        to_entities, to_contacts = _parties_data(known, headers.to, None)
        cc_entities, cc_contacts = _parties_data(known, (*headers.cc, *headers.bcc), None)
        if to_entities:
            primary = to_entities.pop(0)
        elif cc_entities:
            primary = cc_entities.pop(0)
        else:
            primary = decision.entity_id
        counterpart = primary
    entity = (
        scoped_qs(ctx, CorrespondenceEntity).filter(pk=counterpart).first()
        if counterpart is not None
        else None
    )
    term = resolve_term(ctx, project, kind, direction, entity)
    requires = (
        decision.requires_response
        if decision.requires_response is not None
        else term.requires_response
    )
    due = None
    if requires:
        due = term.due(received) if term.requires_response and term.days is not None else None
        if due is None:
            raise CorrespondenceRejected([WITHOUT_TERM])
    return CommunicationData(
        direction=direction,
        type_id=kind.pk,
        subject=(parsed.subject or headers.subject or NO_SUBJECT).strip() or NO_SUBJECT,
        document_date=received,
        received_on=received,
        requires_response=bool(requires),
        response_due_on=due,
        summary=parsed.body,
        sender_entity_id=sender_entity,
        sender_contact_id=sender_contact,
        primary_recipient_id=primary,
        to_entity_ids=tuple(to_entities),
        cc_entity_ids=tuple(e for e in cc_entities if e not in to_entities),
        to_contact_ids=tuple(to_contacts),
        cc_contact_ids=tuple(c for c in cc_contacts if c not in to_contacts),
        responds_to=(decision.thread.filing_number,)
        if decision.responds and decision.thread is not None
        else (),
        # C4a (spec 5.7, ⚑D28): el de la obra, si hoy puede verla; si no, sin responsable.
        assignee_id=default_assignee_id(ctx, project),
    )


def _header_fields(headers: HeaderInfo) -> dict[str, Any]:
    sender = headers.sender
    return {
        "message_id": headers.message_id,
        "from_address": sender.email[:254] if sender is not None else "",
        "from_name": sender.name[:200] if sender is not None else "",
        "to_addresses": [a.email[:254] for a in headers.to][:100],
        "cc_addresses": [a.email[:254] for a in headers.cc][:100],
        "subject": headers.subject[:300],
        "sent_at": headers.sent_at,
    }


def _proposal(decision: Decision) -> dict[str, Any]:
    return {
        "reason": decision.reason,
        "rule_id": decision.rule_id,
        "proposed_project_id": decision.project_id,
        "proposed_type_id": decision.type_id,
        "proposed_entity_id": decision.entity_id,
        "proposed_response_to_id": (
            decision.thread.communication_id
            if decision.thread is not None and decision.responds
            else None
        ),
        "note": decision.note[:MAX_NOTE],
    }


class _Duplicate(Exception):
    """La BD encontró otro `MailMessage` con la misma huella o el mismo UID (carrera)."""


class _NumberTaken(Exception):
    """Otra cuenta guardó antes un correo con ese `Message-ID` y ese número (carrera)."""


def locked_cursor(
    ctx: RequestContext,
    cursor_id: Any,
    uidvalidity: int | None,
    uid: int | None,
    external_id: str = "",
) -> MailFolderCursor | None:
    """El cursor bloqueado, o `None` si ese correo ya se guardó o la carpeta dejó de leerse."""
    cursor = scoped_qs(ctx, MailFolderCursor).select_for_update().filter(pk=cursor_id).first()
    if cursor is None:
        return None
    if uid is None:
        known = scoped_qs(ctx, MailMessage).filter(
            account_id=cursor.account_id, external_id=external_id
        )
        return None if known.exists() else cursor
    if cursor.uidvalidity != uidvalidity or cursor.last_uid >= uid:
        return None
    return cursor


def _move(cursor: MailFolderCursor, uid: int | None) -> None:
    if uid is not None:
        cursor.last_uid = uid
        cursor.save(update_fields=["last_uid"])


def advance(ctx: RequestContext, cursor_id: Any, uidvalidity: int | None, uid: int | None) -> None:
    """Avanza el cursor sin más (correo ignorado, repetido o que desapareció)."""
    if uid is None:
        return
    scoped_qs(ctx, MailFolderCursor).filter(
        pk=cursor_id, uidvalidity=uidvalidity, last_uid__lt=uid
    ).update(last_uid=uid)


def _create_message(ctx: RequestContext, **values: Any) -> MailMessage:
    try:
        with transaction.atomic():
            return scoped_qs(ctx, MailMessage).create(org_id=ctx.org_id, **values)
    except IntegrityError as exc:
        diagnostic = getattr(exc.__cause__, "diag", None)
        if getattr(diagnostic, "constraint_name", None) == MESSAGE_ID_UNIQUE:
            raise _NumberTaken from exc
        raise _Duplicate from exc


def _store_once(
    ctx: RequestContext,
    account: MailAccount,
    headers: HeaderInfo,
    sha256: str,
    store: Callable[[int], Outcome],
) -> Outcome:
    """Guarda el correo con su número (`repeat_number`), o dice que es repetido. Si otra cuenta
    toma el número a la vez, `store` se deshace y se compara de nuevo: la fila de la otra ya se ve.
    Si era el mismo correo, es repetido; si era otro, toca el número siguiente."""
    for _ in range(STORE_TRIES):
        number = repeat_number(ctx, account, headers, sha256)
        if number is None:
            return Outcome(DUPLICATE)
        try:
            return store(number)
        except _NumberTaken:
            continue
        except _Duplicate:
            return Outcome(DUPLICATE)
    # No se pierde: quien llama lo deja en la bandeja como "no se pudo leer" (⚑D18).
    raise RuntimeError("Demasiadas cuentas guardan a la vez correos con el mismo Message-ID.")


def _repeated_note(number: int, note: str) -> str:
    return f"{REPEATED_ID} {note}".strip() if number else note


def record_too_large(
    ctx: RequestContext,
    account: MailAccount,
    cursor_id: Any,
    folder: str,
    uidvalidity: int | None,
    uid: int | None,
    size: int,
    headers: HeaderInfo,
    decision: Decision,
    *,
    external_id: str = "",
    conversation_id: str = "",
) -> Outcome:
    """Spec 2, paso 4: más de 25 MB. Solo las cabeceras, sin descargar el cuerpo."""

    def store(number: int) -> Outcome:
        with transaction.atomic():
            cursor = locked_cursor(ctx, cursor_id, uidvalidity, uid, external_id)
            if cursor is None:
                return Outcome(DUPLICATE)
            proposal = _proposal(decision)
            message = _create_message(
                ctx,
                account=account,
                folder_role=folder,
                folder_name=cursor.name,
                uid=uid,
                uidvalidity=uidvalidity,
                external_id=external_id,
                conversation_id=conversation_id,
                size=size,
                outcome="too_large",
                repeat_number=number,
                received_at=timezone.now(),
                **_header_fields(headers),
                **{**proposal, "note": _repeated_note(number, proposal["note"])[:MAX_NOTE]},
            )
            _move(cursor, uid)
        return Outcome("too_large", message)

    outcome = _store_once(ctx, account, headers, "", store)
    if outcome.kind == DUPLICATE:
        advance(ctx, cursor_id, uidvalidity, uid)
    return outcome


def _file(
    ctx: RequestContext,
    account: MailAccount,
    folder: str,
    decision: Decision,
    headers: HeaderInfo,
    parsed: ParsedEmail,
    index: Index,
    staged: Sequence[StagedFile],
    arrival: datetime,
    message_pk: Any = None,
) -> tuple[Communication | None, str]:
    """Radica solo (o completa el original reservado). Devuelve la comunicación o el motivo por
    el que no se pudo, para la bandeja."""
    project = scoped_qs(ctx, Project).filter(pk=decision.project_id).first()
    if project is None:
        return None, "La obra de la regla ya no existe."
    extra = {
        "source": "mail",
        "account": str(account.pk),
        "folder": folder,
        "reason": decision.reason,
        "rule": str(decision.rule_id) if decision.rule_id else None,
        # El correo de la ingesta que se radicó (revisión de C2).
        "mail_message": str(message_pk) if message_pk is not None else None,
    }
    try:
        if decision.action == ATTACH and decision.reserved is not None:
            communication = attach_mail_original(
                ctx, project, decision.reserved.communication_id, staged, extra=extra
            )
        else:
            data = filing_data(ctx, project, decision, headers, parsed, index, folder, arrival)
            communication = file_from_mail(
                ctx, project, data, staged, message_id=headers.message_id, extra=extra
            )
    except CorrespondenceRejected as exc:
        return None, "; ".join(exc.errors)[:MAX_NOTE]
    return communication, ""


def ingest_message(
    ctx: RequestContext,
    account: MailAccount,
    cursor_id: Any,
    folder: str,
    uidvalidity: int | None,
    uid: int | None,
    raw: bytes,
    headers: HeaderInfo,
    decision: Decision,
    index: Index,
    *,
    store: BlobStore | None = None,
    external_id: str = "",
    conversation_id: str = "",
) -> Outcome:
    """Analiza, guarda los bytes, clasifica y radica o manda a la bandeja. Spec 2, pasos 4-6."""
    arrival = timezone.now()
    sha256 = hashlib.sha256(raw).hexdigest()
    if repeat_number(ctx, account, headers, sha256) is None:
        # Antes de escribir nada en el almacén.
        advance(ctx, cursor_id, uidvalidity, uid)
        return Outcome(DUPLICATE)
    parsed: ParsedEmail | None
    note = ""
    try:
        parsed = parse_eml(raw, tz=_tz(), fallback_date=_local_date(None, arrival))
    except EmlRejected as exc:
        parsed, note = None, f"{UNREADABLE}: {exc}"[:MAX_NOTE]
    staged = stage_email(raw, parsed, store=store)

    def store_message(number: int) -> Outcome:
        with transaction.atomic():
            cursor = locked_cursor(ctx, cursor_id, uidvalidity, uid, external_id)
            if cursor is None:
                return Outcome(DUPLICATE)
            outcome = _apply(
                ctx, account, folder, uidvalidity, uid, sha256, len(raw), headers, parsed,
                note, decision, index, staged, arrival, folder_name=cursor.name,
                external_id=external_id, conversation_id=conversation_id, number=number,
            )  # fmt: skip
            _move(cursor, uid)
        return outcome

    outcome = _store_once(ctx, account, headers, sha256, store_message)
    if outcome.kind == DUPLICATE:
        advance(ctx, cursor_id, uidvalidity, uid)
    return outcome


def _apply(
    ctx: RequestContext,
    account: MailAccount,
    folder: str,
    uidvalidity: int | None,
    uid: int | None,
    sha256: str,
    size: int,
    headers: HeaderInfo,
    parsed: ParsedEmail | None,
    note: str,
    decision: Decision,
    index: Index,
    staged: Sequence[StagedFile],
    arrival: datetime,
    *,
    folder_name: str = "",
    external_id: str = "",
    conversation_id: str = "",
    number: int = 0,
) -> Outcome:
    """Una transacción. Con `number` (otro correo trae el mismo `Message-ID`, #182) nunca se
    radica solo, aunque lo diga una regla, un hilo o un radicado reservado."""
    message_pk = uuid.uuid4()
    with transaction.atomic():
        blobs = register_staged(staged)
        communication: Communication | None = None
        reason = decision.reason
        if parsed is None:
            reason = "unreadable"
        elif number == 0 and decision.action in (FILE, ATTACH):
            communication, problem = _file(
                ctx, account, folder, decision, headers, parsed, index, staged, arrival,
                message_pk,
            )  # fmt: skip
            note = problem or decision.note
        else:
            note = decision.note
        message = _create_message(
            ctx,
            id=message_pk,
            account=account,
            folder_role=folder,
            folder_name=folder_name,
            uid=uid,
            uidvalidity=uidvalidity,
            external_id=external_id,
            conversation_id=conversation_id,
            sha256=sha256,
            repeat_number=number,
            size=size,
            blob=blobs[staged[0].sha256],
            files=[item.as_list() for item in staged],
            body=parsed.body if parsed is not None else "",
            outcome="filed" if communication is not None else "inbox",
            communication=communication,
            received_at=arrival,
            **_header_fields(headers),
            **{
                **_proposal(decision),
                "reason": reason,
                "note": _repeated_note(number, note)[:MAX_NOTE],
            },
        )
    return Outcome(message.outcome, message)
