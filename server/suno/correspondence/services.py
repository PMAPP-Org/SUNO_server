"""Comunicaciones de una obra (correspondencia C1, spec 1.3, 2 y 4).

- Todo se escribe en `transaction.atomic`, con `scoped_qs` y la auditoría en la misma
  transacción. Orden de bloqueos (⚑D24): proyecto → `nonce` → contador → comunicaciones (por
  `pk`). Los `head` del almacén van **antes** de la transacción.
- El radicado se calcula al crear y no cambia nunca; el consecutivo es por obra, sentido y año
  de la radicación (⚑D6), sin huecos ni repetidos (el contador se toma bajo el bloqueo).
- Nunca se editan el radicado, el sentido ni el proyecto.
- C2: la ingesta de correo radica con `file_from_mail` y completa un original reservado con
  `attach_mail_original`, con el usuario de servicio "Ingesta de correo" y **sin política**: la
  autoriza la configuración que hizo el Gestor (cuenta y reglas, ⚑D3). Radicar desde la bandeja
  es `register_communication` con el `MailMessage` en el token, que se marca radicado en la misma
  transacción (proyecto → `nonce` → contador → comunicaciones → correo).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationFile,
    CommunicationFormToken,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceCounter,
    CorrespondenceEntity,
    MailMessage,
    MailOutcome,
    Project,
)
from suno.core.policies import (
    can_close_correspondence,
    can_create_correspondence,
    can_link_correspondence,
    can_reassign_correspondence,
    can_update_correspondence,
    can_void_correspondence,
)
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project

from .assignees import (
    apply_assignment,
    check_assignee,
    default_assignee_id,
    effective_assignee_id,
)
from .catalog import default_prefix
from .common import CorrespondenceRejected, clean_reason
from .deadlines import latest_due
from .files import StagedFile, load_upload, register_staged, verify_staged
from .states import INBOUND, OPEN_STATES, OUTBOUND, derive_state

__all__ = [
    "attach_mail_original",
    "attach_original",
    "file_from_mail",
    "close_without_response",
    "link_response",
    "locked_communication",
    "unlink_response",
    "void_communication",
    "CommunicationData",
    "EditConflict",
    "Shown",
    "current_state",
    "data_errors",
    "due_too_far",
    "filing_number",
    "first_response_on",
    "link_errors",
    "register_communication",
    "update_communication",
    "check_assignee_choice",
    "spend_nonce",
]

MAX_SUBJECT = 300
MAX_SUMMARY = 5000
MAX_REFERENCE = 80
MAX_URL = 2000
MAX_RESPONDS_TO = 20
ALREADY_FILED = "Esta comunicación ya se radicó: el formulario se envió dos veces."
MAIL_TAKEN = "Este correo ya se radicó o se descartó desde la bandeja."
_https = URLValidator(schemes=["https"])
_SCHEME = re.compile(r"^\s*([A-Za-z][A-Za-z0-9+.-]*):")


def clean_source_url(url: str) -> str:
    """Sin espacios y con el esquema en minúscula: `URLValidator` acepta `HTTPS://`, pero el
    CHECK de la BD pide `https://` (regresión de la revisión de C1)."""
    value = url.strip()
    found = _SCHEME.match(value)
    if found:
        value = found.group(1).lower() + value[found.end(1) :]
    return value


@dataclass(frozen=True)
class CommunicationData:
    direction: str
    type_id: UUID
    subject: str
    document_date: date
    received_on: date
    requires_response: bool
    response_due_on: date | None
    summary: str = ""
    sender_entity_id: UUID | None = None
    sender_contact_id: UUID | None = None
    #: Destinatario principal de una saliente (⚑D7). Se ignora en una entrante.
    primary_recipient_id: UUID | None = None
    to_entity_ids: tuple[UUID, ...] = ()
    cc_entity_ids: tuple[UUID, ...] = ()
    to_contact_ids: tuple[UUID, ...] = ()
    cc_contact_ids: tuple[UUID, ...] = ()
    external_reference: str = ""
    source_url: str = ""
    #: Radicados de la obra a los que responde (solo al radicar, ⚑D13).
    responds_to: tuple[str, ...] = ()
    #: C4a: responde por la comunicación. Al editar solo cuenta con `assign=True`.
    assignee_id: UUID | None = None


@dataclass
class _Parties:
    entities: dict[UUID, CorrespondenceEntity] = field(default_factory=dict)
    contacts: dict[UUID, CorrespondenceContact] = field(default_factory=dict)


def filing_number(prefix: str, direction: str, year: int, sequence: int) -> str:
    """`PREFIJO-E|S-AAAA-NNNN`; con más de 9999 crece a 5 dígitos (spec 1.3)."""
    return f"{prefix}-{'E' if direction == INBOUND else 'S'}-{year}-{sequence:04d}"


def due_too_far(received: date) -> str:
    return (
        f"La fecha límite no puede pasar del {latest_due(received):%d/%m/%Y}, 10 años después del "
        "recibo o envío: revisa el año."
    )


def data_errors(data: CommunicationData, today: date) -> list[str]:
    """Lo que se revisa sin la BD."""
    errors: list[str] = []
    if data.direction not in (INBOUND, OUTBOUND):
        errors.append("Elige si la comunicación es entrante o saliente.")
    subject = data.subject.strip()
    if not subject:
        errors.append("Escribe el asunto.")
    elif len(subject) > MAX_SUBJECT:
        errors.append(f"El asunto pasa de {MAX_SUBJECT} caracteres.")
    if len(data.summary) > MAX_SUMMARY:
        errors.append(f"El resumen pasa de {MAX_SUMMARY} caracteres.")
    if data.document_date > today:
        errors.append("La fecha del documento no puede ser futura.")
    if data.received_on > today:
        errors.append("La fecha de recibo o envío no puede ser futura.")
    if data.direction == INBOUND and data.sender_entity_id is None:
        errors.append("Elige la entidad remitente.")
    if data.direction == OUTBOUND and data.primary_recipient_id is None:
        errors.append("Elige el destinatario principal.")
    if data.requires_response and data.response_due_on is None:
        errors.append("Escribe la fecha límite de respuesta.")
    if data.response_due_on is not None and data.response_due_on < data.received_on:
        errors.append("La fecha límite no puede ser anterior a la de recibo o envío.")
    if data.response_due_on is not None and data.response_due_on > latest_due(data.received_on):
        errors.append(due_too_far(data.received_on))
    if len(data.external_reference.strip()) > MAX_REFERENCE:
        errors.append(f"La referencia externa pasa de {MAX_REFERENCE} caracteres.")
    url = clean_source_url(data.source_url)
    if url:
        try:
            _https(url)
        except ValidationError:
            errors.append("El enlace al webmail debe ser una dirección https.")
        if len(url) > MAX_URL:
            errors.append(f"El enlace pasa de {MAX_URL} caracteres.")
    if len(data.responds_to) > MAX_RESPONDS_TO:
        errors.append(f"Una comunicación responde a {MAX_RESPONDS_TO} como mucho.")
    return errors


def link_errors(request: Communication, response: Communication) -> list[str]:
    """Spec 1.3: misma obra, sentidos opuestos, la solicitud requiere respuesta, ninguna
    anulada y no a sí misma."""
    if request.pk == response.pk:
        return ["Una comunicación no se responde a sí misma."]
    if request.project_id != response.project_id:
        return ["La respuesta debe ser de la misma obra."]
    if request.direction == response.direction:
        return [
            "Una respuesta va en el sentido contrario: una saliente responde a una entrante y al "
            "revés."
        ]
    if not request.requires_response:
        return [f"{request.filing_number} no requiere respuesta."]
    if request.voided_at is not None or response.voided_at is not None:
        return ["Una comunicación anulada no responde ni se responde."]
    return []


def first_response_on(ctx: RequestContext, communication: Communication) -> date | None:
    """`received_on` de la primera respuesta no anulada."""
    found: date | None = (
        scoped_qs(ctx, CommunicationResponse)
        .filter(request=communication, response__voided_at__isnull=True)
        .order_by("response__received_on")
        .values_list("response__received_on", flat=True)
        .first()
    )
    return found


def current_state(ctx: RequestContext, communication: Communication, today: date) -> str:
    return derive_state(
        voided=communication.voided_at is not None,
        requires_response=communication.requires_response,
        due=communication.response_due_on,
        first_response_on=first_response_on(ctx, communication),
        closed=communication.closed_without_response_at is not None,
        today=today,
    )


def _metadata(communication: Communication) -> dict[str, Any]:
    due = communication.response_due_on
    return {
        "project": str(communication.project_id),
        "filing_number": communication.filing_number,
        "direction": communication.direction,
        "type": str(communication.type_id),
        "requires_response": communication.requires_response,
        "due": due.isoformat() if due else None,
    }


def _linked_ids(ctx: RequestContext, keep: Communication | None) -> tuple[set[UUID], set[UUID]]:
    """Entidades y contactos que la comunicación ya usa: se aceptan aunque estén inactivos."""
    if keep is None:
        return set(), set()
    entities = set(
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=keep)
        .values_list("entity_id", flat=True)
    )
    contacts = set(
        scoped_qs(ctx, CommunicationRecipientContact)
        .filter(communication=keep)
        .values_list("contact_id", flat=True)
    )
    if keep.sender_entity_id:
        entities.add(keep.sender_entity_id)
    if keep.sender_contact_id:
        contacts.add(keep.sender_contact_id)
    return entities, contacts


def _checked(
    ctx: RequestContext, data: CommunicationData, keep: Communication | None
) -> tuple[CommunicationType, _Parties]:
    """Tipo, entidades y contactos de la organización y activos (o ya usados por `keep`)."""
    errors: list[str] = []
    kind = scoped_qs(ctx, CommunicationType).filter(pk=data.type_id).first()
    if kind is None or (not kind.is_active and (keep is None or keep.type_id != kind.pk)):
        errors.append("Elige un tipo de comunicación activo.")
    entity_ids = {
        pk
        for pk in (data.sender_entity_id, data.primary_recipient_id, *data.to_entity_ids,
                   *data.cc_entity_ids)
        if pk is not None
    }  # fmt: skip
    contact_ids = {
        pk
        for pk in (data.sender_contact_id, *data.to_contact_ids, *data.cc_contact_ids)
        if pk is not None
    }
    linked_entities, linked_contacts = _linked_ids(ctx, keep)
    parties = _Parties(
        entities={e.pk: e for e in scoped_qs(ctx, CorrespondenceEntity).filter(pk__in=entity_ids)},
        contacts={
            c.pk: c for c in scoped_qs(ctx, CorrespondenceContact).filter(pk__in=contact_ids)
        },
    )
    if any(
        pk not in parties.entities
        or (not parties.entities[pk].is_active and pk not in linked_entities)
        for pk in entity_ids
    ):
        errors.append("Elige entidades activas del directorio.")
    if any(
        pk not in parties.contacts
        or (not parties.contacts[pk].is_active and pk not in linked_contacts)
        for pk in contact_ids
    ):
        errors.append("Elige contactos activos del directorio.")
    sender = parties.contacts.get(data.sender_contact_id) if data.sender_contact_id else None
    if sender is not None and sender.entity_id != data.sender_entity_id:
        errors.append("El contacto remitente debe ser de la entidad remitente.")
    if errors:
        raise CorrespondenceRejected(errors)
    if kind is None:  # ya rechazado arriba; aquí solo para el tipo
        raise CorrespondenceRejected(["Elige un tipo de comunicación activo."])
    return kind, parties


def _recipient_sets(ctx: RequestContext, communication: Communication) -> tuple[Any, Any]:
    """Las partes destinatarias, para saber si una edición las cambió (auditoría)."""
    entities = frozenset(
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=communication)
        .values_list("entity_id", "role", "is_primary")
    )
    contacts = frozenset(
        scoped_qs(ctx, CommunicationRecipientContact)
        .filter(communication=communication)
        .values_list("contact_id", "role")
    )
    return entities, contacts


def _write_recipients(
    ctx: RequestContext, communication: Communication, data: CommunicationData, parties: _Parties
) -> None:
    """Reemplaza las partes destinatarias (⚑D7): un contacto agrega su entidad; `to` gana."""
    scoped_qs(ctx, CommunicationRecipientEntity).filter(communication=communication).delete()
    scoped_qs(ctx, CommunicationRecipientContact).filter(communication=communication).delete()
    primary = data.primary_recipient_id if data.direction == OUTBOUND else None
    entity_roles: dict[UUID, str] = {}
    contact_roles: dict[UUID, str] = {}
    if primary is not None:
        entity_roles[primary] = "to"
    for pk in data.to_contact_ids:
        contact_roles[pk] = "to"
        entity_roles[parties.contacts[pk].entity_id] = "to"
    for pk in data.cc_contact_ids:
        contact_roles.setdefault(pk, "cc")
        entity_roles.setdefault(parties.contacts[pk].entity_id, "cc")
    for pk in data.to_entity_ids:
        entity_roles[pk] = "to"
    for pk in data.cc_entity_ids:
        entity_roles.setdefault(pk, "cc")
    scoped_qs(ctx, CommunicationRecipientEntity).bulk_create(
        [
            CommunicationRecipientEntity(
                org_id=ctx.org_id,
                communication=communication,
                entity_id=pk,
                role=role,
                is_primary=pk == primary,
            )
            for pk, role in entity_roles.items()
        ]
    )
    scoped_qs(ctx, CommunicationRecipientContact).bulk_create(
        [
            CommunicationRecipientContact(
                org_id=ctx.org_id, communication=communication, contact_id=pk, role=role
            )
            for pk, role in contact_roles.items()
        ]
    )


def _write_files(
    ctx: RequestContext, communication: Communication, staged: Sequence[StagedFile]
) -> None:
    if not staged:
        return
    blobs = register_staged(staged)
    scoped_qs(ctx, CommunicationFile).bulk_create(
        [
            CommunicationFile(
                org_id=ctx.org_id,
                communication=communication,
                blob=blobs[item.sha256],
                role=item.role,
                file_name=item.name,
                content_type=item.content_type,
                size=item.size,
                created_by_id=ctx.user_id,
            )
            for item in staged
        ]
    )


def _fixed_prefix(ctx: RequestContext, project: Project) -> str:
    """Con el proyecto bloqueado: el prefijo guardado o, la primera vez, el derivado (⚑D5)."""
    rows = scoped_qs(ctx, Project).filter(pk=project.pk)
    stored, code = rows.values_list("correspondence_prefix", "code").get()
    if stored:
        return str(stored)
    value = default_prefix(str(code))
    rows.update(correspondence_prefix=value)
    return value


def spend_nonce(ctx: RequestContext, nonce: str, message: str = ALREADY_FILED) -> None:
    """Gasta un `nonce` de formulario (⚑D8 de C1): el segundo envío del mismo formulario se
    rechaza con `message`. También lo usan "Nuevo entregable" y "Nueva serie" (C4b, ⚑D8)."""
    try:
        with transaction.atomic():
            scoped_qs(ctx, CommunicationFormToken).create(
                org_id=ctx.org_id, nonce=nonce, used_by_id=ctx.user_id
            )
    except IntegrityError as exc:
        raise CorrespondenceRejected([message]) from exc


def _next_sequence(ctx: RequestContext, project: Project, direction: str, year: int) -> int:
    counter, _ = (
        scoped_qs(ctx, CorrespondenceCounter)
        .select_for_update()
        .get_or_create(
            org_id=ctx.org_id,
            project=project,
            direction=direction,
            year=year,
            defaults={"last_number": 0},
        )
    )
    counter.last_number += 1
    counter.save(update_fields=["last_number"])
    return counter.last_number


def _locked_by_number(
    ctx: RequestContext, project: Project, numbers: Iterable[str]
) -> list[Communication]:
    wanted = sorted({number.strip().upper() for number in numbers if number.strip()})
    if not wanted:
        return []
    found = list(
        scoped_qs(ctx, Communication)
        .select_for_update()
        .filter(project=project, filing_number__in=wanted)
        .order_by("pk")
    )
    missing = sorted(set(wanted) - {c.filing_number for c in found})
    if missing:
        raise CorrespondenceRejected(
            [f"No hay en la obra una comunicación con radicado {', '.join(missing)}."]
        )
    return found


def _link(ctx: RequestContext, request: Communication, response: Communication) -> None:
    errors = link_errors(request, response)
    if errors:
        raise CorrespondenceRejected(errors)
    links = scoped_qs(ctx, CommunicationResponse)
    if links.filter(request=request, response=response).exists():
        raise CorrespondenceRejected(["Ese vínculo ya existe."])
    links.create(org_id=ctx.org_id, request=request, response=response, created_by_id=ctx.user_id)
    audit.record(
        ctx,
        action=AuditAction.COMMUNICATION_RESPONSE_LINKED,
        target=f"communication:{request.pk}",
        metadata={
            "communication": str(response.pk),
            "request": request.filing_number,
            "response": response.filing_number,
        },
    )


def check_assignee_choice(ctx: RequestContext, project: Project, user_id: UUID | None) -> None:
    """C4a, spec 2 (⚑D2): al radicar, el Colaborador se pone a sí mismo o acepta el responsable
    por defecto de la obra; asignar a otra persona es del Gestor."""
    if user_id is None or user_id == ctx.user_id or can_reassign_correspondence(ctx, project):
        return
    if user_id != default_assignee_id(ctx, project):
        raise PermissionDenied


def _create(
    ctx: RequestContext,
    project: Project,
    data: CommunicationData,
    *,
    files: Sequence[StagedFile],
    message_id: str,
    nonce: str | None,
    extra: dict[str, Any] | None = None,
    optional_assignee: bool = False,
) -> Communication:
    """El registro, dentro de la transacción de quien llama: proyecto → `nonce` → contador →
    comunicaciones citadas (⚑D24). Con `optional_assignee` (la ingesta), un responsable que ya no
    es válido se omite en vez de rechazar (revisión de C4a, M3)."""
    today = timezone.localdate()
    lock_project(ctx, project)
    if nonce is not None:
        spend_nonce(ctx, nonce)
    kind, parties = _checked(ctx, data, None)
    try:
        assignee = check_assignee(ctx, project, data.assignee_id)
    except CorrespondenceRejected:
        if not optional_assignee:
            raise
        assignee = None
    prefix = _fixed_prefix(ctx, project)
    year = today.year
    sequence = _next_sequence(ctx, project, data.direction, year)
    requests = _locked_by_number(ctx, project, data.responds_to)
    inbound = data.direction == INBOUND
    communication = scoped_qs(ctx, Communication).create(
        org_id=ctx.org_id,
        project=project,
        direction=data.direction,
        year=year,
        sequence=sequence,
        filing_number=filing_number(prefix, data.direction, year, sequence),
        type=kind,
        subject=data.subject.strip(),
        summary=data.summary.strip(),
        document_date=data.document_date,
        received_on=data.received_on,
        sender_entity_id=data.sender_entity_id if inbound else None,
        sender_contact_id=data.sender_contact_id if inbound else None,
        external_reference=data.external_reference.strip(),
        message_id=message_id,
        source_url=clean_source_url(data.source_url),
        requires_response=data.requires_response,
        response_due_on=data.response_due_on if data.requires_response else None,
        registered_by_id=ctx.user_id,
        assignee=assignee,
        assigned_at=timezone.now() if assignee is not None else None,
    )
    _write_recipients(ctx, communication, data, parties)
    _write_files(ctx, communication, files)
    for request in requests:
        _link(ctx, request, communication)
    audit.record(
        ctx,
        action=AuditAction.COMMUNICATION_REGISTERED,
        target=f"communication:{communication.pk}",
        metadata={
            **_metadata(communication),
            "files": len(files),
            "assignee": str(assignee.pk) if assignee is not None else None,
            **(extra or {}),
        },
    )
    return communication


def _claim_mail(ctx: RequestContext, mail_message_id: str, communication: Communication) -> None:
    """C2: el correo de la bandeja queda radicado con esta comunicación (lo último que se
    bloquea)."""
    try:
        pk = UUID(mail_message_id)
    except ValueError as exc:
        raise CorrespondenceRejected([MAIL_TAKEN]) from exc
    message = scoped_qs(ctx, MailMessage).select_for_update().filter(pk=pk).first()
    if message is None or message.outcome != MailOutcome.INBOX:
        raise CorrespondenceRejected([MAIL_TAKEN])
    message.outcome = str(MailOutcome.FILED)
    message.communication = communication
    message.filed_by_id = ctx.user_id
    message.filed_at = timezone.now()
    message.save(update_fields=["outcome", "communication", "filed_by", "filed_at"])
    audit.record(
        ctx,
        action=AuditAction.MAIL_MESSAGE_FILED,
        target=f"mail_message:{message.pk}",
        metadata={
            "communication": str(communication.pk),
            "filing_number": communication.filing_number,
            "project": str(communication.project_id),
        },
    )


def register_communication(
    ctx: RequestContext, project: Project, data: CommunicationData, token: str
) -> Communication:
    """Radica: asigna el consecutivo, guarda partes y soportes y liga "Responde a"."""
    if not can_create_correspondence(ctx, project):
        raise PermissionDenied
    errors = data_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    check_assignee_choice(ctx, project, data.assignee_id)
    upload = load_upload(ctx, project, token)
    verify_staged(upload.files)
    with transaction.atomic():
        communication = _create(
            ctx,
            project,
            data,
            files=upload.files,
            message_id=upload.message_id,
            nonce=upload.nonce,
            extra={"source": "mail", "mail_message": upload.mail_message}
            if upload.mail_message
            else None,
        )
        if upload.mail_message:
            _claim_mail(ctx, upload.mail_message, communication)
    return communication


def file_from_mail(
    ctx: RequestContext,
    project: Project,
    data: CommunicationData,
    files: Sequence[StagedFile],
    *,
    message_id: str,
    extra: dict[str, Any],
) -> Communication:
    """C2: radicación automática de la ingesta. Sin política (⚑D3) y sin `nonce`; las filas
    `Blob` las registra `_write_files`. Corre en un punto de guardado de la transacción del
    correo: si se rechaza, no queda nada de la comunicación."""
    errors = data_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        return _create(
            ctx,
            project,
            data,
            files=files,
            message_id=message_id,
            nonce=None,
            extra=extra,
            optional_assignee=True,
        )


def locked_communication(
    ctx: RequestContext, project: Project, communication_id: UUID
) -> Communication:
    found = (
        scoped_qs(ctx, Communication)
        .select_for_update()
        .filter(pk=communication_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


EDITABLE = (
    "type_id", "subject", "summary", "document_date", "received_on", "sender_entity_id",
    "sender_contact_id", "external_reference", "source_url", "requires_response",
    "response_due_on",
)  # fmt: skip


@dataclass(frozen=True)
class Shown:
    """Lo que mostraba el formulario de edición al abrirse (revisión de C4a, I1)."""

    due: date | None
    assignee_id: UUID | None


class EditConflict(CorrespondenceRejected):
    """La fecha límite o el responsable cambiaron mientras alguien editaba."""


def _check_shown(ctx: RequestContext, communication: Communication, shown: Shown) -> None:
    """Con la fila bloqueada. El responsable que cuenta es el efectivo, el que se muestra."""
    errors: list[str] = []
    due = communication.response_due_on
    if due != shown.due:
        now = f"Ahora es el {due:%d/%m/%Y}." if due else "Ahora no tiene fecha límite."
        errors.append(f"La fecha límite cambió mientras editabas: revísala. {now}")
    if effective_assignee_id(ctx, communication) != shown.assignee_id:
        name = communication.assignee if effective_assignee_id(ctx, communication) else None
        now = f"Ahora es {name}." if name else "Ahora no tiene responsable."
        errors.append(f"El responsable cambió mientras editabas: revísalo. {now}")
    if errors:
        raise EditConflict(errors)


def update_communication(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    data: CommunicationData,
    *,
    assign: bool = False,
    shown: Shown | None = None,
) -> Communication:
    """Spec 4: asunto, resumen, tipo, fechas, partes, referencia, enlace y respuesta requerida
    con su fecha límite. El radicado, el sentido y el proyecto no se tocan; una anulada no se
    edita (⚑D14). `assign`: aplica también `data.assignee_id`, con las reglas de C4a (⚑D22).
    `shown`: lo que vio quien edita; si ya no es lo actual, `EditConflict` y no se guarda nada."""
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    errors = data_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if communication.voided_at is not None:
            raise CorrespondenceRejected(["Una comunicación anulada no se edita."])
        if data.direction != communication.direction:
            raise CorrespondenceRejected(["El sentido de una comunicación no se cambia."])
        if shown is not None:
            _check_shown(ctx, communication, shown)
        if communication.requires_response and not data.requires_response:
            # Sin esto, los vínculos y el cierre quedan huérfanos y vuelven a contar si se marca
            # de nuevo (regresión de la revisión de C1).
            if first_response_on(ctx, communication) is not None:
                raise CorrespondenceRejected(["Quita primero las respuestas ligadas."])
            if communication.closed_without_response_at is not None:
                raise CorrespondenceRejected(["La comunicación está cerrada sin respuesta."])
        if communication.original_due_on is not None and not data.requires_response:
            # C4a (⚑D17): el CHECK `communication_original_due_needs_response` daría un 500.
            raise CorrespondenceRejected(
                ["La comunicación está prorrogada: no se le quita la respuesta requerida."]
            )
        _kind, parties = _checked(ctx, data, communication)
        inbound = communication.direction == INBOUND
        values: dict[str, Any] = {
            "type_id": data.type_id,
            "subject": data.subject.strip(),
            "summary": data.summary.strip(),
            "document_date": data.document_date,
            "received_on": data.received_on,
            "sender_entity_id": data.sender_entity_id if inbound else None,
            "sender_contact_id": data.sender_contact_id if inbound else None,
            "external_reference": data.external_reference.strip(),
            "source_url": clean_source_url(data.source_url),
            "requires_response": data.requires_response,
            "response_due_on": data.response_due_on if data.requires_response else None,
        }
        changed = [name for name in EDITABLE if getattr(communication, name) != values[name]]
        for name, value in values.items():
            setattr(communication, name, value)
        communication.updated_by_id = ctx.user_id
        communication.save()
        before = _recipient_sets(ctx, communication)
        _write_recipients(ctx, communication, data, parties)
        if _recipient_sets(ctx, communication) != before:
            changed.append("recipients")
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_UPDATED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "changed": changed},
        )
        if assign:
            apply_assignment(ctx, project, communication, data.assignee_id)
    return communication


def _locked_pair(ctx: RequestContext, first: UUID, second: UUID) -> dict[UUID, Communication]:
    """Bloquea dos comunicaciones en orden de `pk` (⚑D24)."""
    rows = (
        scoped_qs(ctx, Communication)
        .select_for_update()
        .filter(pk__in=sorted({first, second}))
        .order_by("pk")
    )
    return {row.pk: row for row in rows}


def link_response(
    ctx: RequestContext, project: Project, request_id: UUID, response_number: str
) -> CommunicationResponse:
    """Liga como respuesta de `request_id` la comunicación de la obra con ese radicado."""
    if not can_link_correspondence(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        request = scoped_qs(ctx, Communication).filter(pk=request_id, project=project).first()
        if request is None:
            raise Http404
        number = response_number.strip().upper()
        response = (
            scoped_qs(ctx, Communication).filter(project=project, filing_number=number).first()
        )
        if response is None:
            raise CorrespondenceRejected(
                [f"No hay en la obra una comunicación con radicado {number}."]
            )
        locked = _locked_pair(ctx, request.pk, response.pk)
        _link(ctx, locked[request.pk], locked[response.pk])
        link = scoped_qs(ctx, CommunicationResponse).get(request=request, response=response)
    return link


def unlink_response(ctx: RequestContext, project: Project, link_id: UUID) -> None:
    """Quita un vínculo equivocado (⚑D13): solo el Gestor, con auditoría."""
    if not can_void_correspondence(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        link = (
            scoped_qs(ctx, CommunicationResponse)
            .select_related("request", "response")
            .filter(pk=link_id, request__project=project)
            .first()
        )
        if link is None:
            raise Http404
        _locked_pair(ctx, link.request_id, link.response_id)
        scoped_qs(ctx, CommunicationResponse).filter(pk=link.pk).delete()
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_RESPONSE_UNLINKED,
            target=f"communication:{link.request_id}",
            metadata={
                "communication": str(link.response_id),
                "request": link.request.filing_number,
                "response": link.response.filing_number,
            },
        )


def close_without_response(
    ctx: RequestContext, project: Project, communication_id: UUID, reason: str
) -> Communication:
    """Cierre manual con motivo (spec 1.3): solo una pendiente o vencida (⚑D14)."""
    if not can_close_correspondence(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "del cierre")
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if current_state(ctx, communication, timezone.localdate()) not in OPEN_STATES:
            raise CorrespondenceRejected(["Solo se cierra una comunicación pendiente o vencida."])
        communication.closed_without_response_at = timezone.now()
        communication.closed_without_response_by_id = ctx.user_id
        communication.closed_without_response_reason = text
        communication.save(
            update_fields=[
                "closed_without_response_at",
                "closed_without_response_by",
                "closed_without_response_reason",
            ]
        )
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_CLOSED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "reason": text},
        )
    return communication


def void_communication(
    ctx: RequestContext, project: Project, communication_id: UUID, reason: str
) -> Communication:
    """Anula: el radicado queda ocupado; no cuenta en el tablero ni responde (spec 1.3)."""
    if not can_void_correspondence(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la anulación")
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if communication.voided_at is not None:
            raise CorrespondenceRejected(["La comunicación ya está anulada."])
        communication.voided_at = timezone.now()
        communication.voided_by_id = ctx.user_id
        communication.void_reason = text
        communication.save(update_fields=["voided_at", "voided_by", "void_reason"])
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_VOIDED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "reason": text},
        )
    return communication


def _attach(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    staged: Sequence[StagedFile],
    extra: dict[str, Any] | None = None,
) -> Communication:
    lock_project(ctx, project)
    communication = locked_communication(ctx, project, communication_id)
    if communication.voided_at is not None:
        raise CorrespondenceRejected(["Una comunicación anulada no recibe soportes."])
    if extra is not None and communication.direction != OUTBOUND:
        raise CorrespondenceRejected(["Solo una saliente recibe el correo enviado."])
    has_original = (
        scoped_qs(ctx, CommunicationFile)
        .filter(communication=communication, role="original")
        .exists()
    )
    if has_original:
        raise CorrespondenceRejected(
            ["La comunicación ya tiene original: un soporte no se reemplaza."]
        )
    _write_files(ctx, communication, staged)
    audit.record(
        ctx,
        action=AuditAction.COMMUNICATION_ORIGINAL_ADDED,
        target=f"communication:{communication.pk}",
        metadata={**_metadata(communication), "files": len(staged), **(extra or {})},
    )
    return communication


def attach_original(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    staged: Sequence[StagedFile],
) -> Communication:
    """Sube el original que falta (spec 1.3, ⚑D22). `staged` ya está en el almacén (lo subió
    `files.stage_original` en esta misma petición); los datos de la comunicación no cambian."""
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        return _attach(ctx, project, communication_id, staged)


def attach_mail_original(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    staged: Sequence[StagedFile],
    *,
    extra: dict[str, Any],
) -> Communication:
    """C2, radicado reservado (spec 3, paso 2): el correo enviado pasa a ser el original de una
    saliente que no lo tenía. Sin política (⚑D3); en un punto de guardado."""
    with transaction.atomic():
        return _attach(ctx, project, communication_id, staged, extra)
