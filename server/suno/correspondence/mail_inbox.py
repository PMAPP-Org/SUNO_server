"""La bandeja "Por clasificar" (correspondencia C2, spec 1.3, 5 y 6.3).

- **Ver** (spec 5): un correo con obra propuesta lo ve quien lee la correspondencia de esa obra
  (`readable_projects`); uno sin obra, solo quien tiene la sección con alcance de toda la
  organización (`can_read_unassigned_mail`). Lo que no se ve es un 404 (RD-11).
- **Radicar** es el formulario de C1 (`views.new` con `?correo=`), prellenado con lo que ya se
  guardó al leer el correo y con su `.eml` y anexos ya registrados (⚑D16): no se vuelve a leer
  el almacén.
- **Descartar** pide un motivo (≥ 5 letras), con el correo bloqueado y auditoría. Nada se borra.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    MailMessage,
    MailOutcome,
    Project,
)
from suno.core.policies import (
    can_discard_mail,
    can_discard_unassigned_mail,
    can_read_unassigned_mail,
)
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .common import CorrespondenceRejected
from .eml import Address, ParsedEmail
from .files import Staged, StagedFile

__all__ = [
    "MIN_DISCARD",
    "PENDING",
    "account_counters",
    "can_discard",
    "discard_message",
    "get_message",
    "inbox_count",
    "inbox_rows",
    "mail_origin",
    "staged_from_message",
    "visible_messages",
]

MIN_DISCARD = 5
MAX_DISCARD = 500
#: Lo que espera a alguien: por clasificar y demasiado grande.
PENDING = (MailOutcome.INBOX, MailOutcome.TOO_LARGE)
REASON_TEXT = {
    "thread": "hilo",
    "reserved_number": "radicado reservado",
    "rule": "regla",
    "default_project": "obra por defecto",
    "none": "sin coincidencia",
    "unreadable": "no se pudo leer",
}


def visible_messages(ctx: RequestContext) -> QuerySet[MailMessage]:
    projects = readable_projects(ctx)
    visible = Q(proposed_project__in=projects)
    if can_read_unassigned_mail(ctx, ctx.org_id):
        visible |= Q(proposed_project__isnull=True)
    return scoped_qs(ctx, MailMessage).filter(visible)


def inbox_rows(ctx: RequestContext, project: Project | None = None) -> QuerySet[MailMessage]:
    rows = visible_messages(ctx).filter(outcome__in=PENDING)
    if project is not None:
        rows = rows.filter(proposed_project=project)
    return rows.select_related(
        "account",
        "rule",
        "proposed_project",
        "proposed_type",
        "proposed_entity",
        "proposed_response_to",
    ).order_by("-received_at")


def inbox_count(ctx: RequestContext, project: Project) -> int:
    return scoped_qs(ctx, MailMessage).filter(outcome__in=PENDING, proposed_project=project).count()


def get_message(ctx: RequestContext, message_id: UUID) -> MailMessage:
    found = (
        visible_messages(ctx)
        .select_related(
            "account", "rule", "proposed_project", "proposed_type", "proposed_response_to"
        )
        .filter(pk=message_id)
        .first()
    )
    if found is None:
        raise Http404
    return found


def can_discard(ctx: RequestContext, message: MailMessage) -> bool:
    if message.proposed_project is not None:
        return can_discard_mail(ctx, message.proposed_project)
    return can_discard_unassigned_mail(ctx, ctx.org_id)


def discard_message(ctx: RequestContext, message_id: UUID, reason: str) -> MailMessage:
    text = " ".join(reason.split())
    if len(text) < MIN_DISCARD:
        raise CorrespondenceRejected([f"Escribe el motivo (al menos {MIN_DISCARD} letras)."])
    if len(text) > MAX_DISCARD:
        raise CorrespondenceRejected([f"El motivo pasa de {MAX_DISCARD} caracteres."])
    get_message(ctx, message_id)
    with transaction.atomic():
        message = (
            scoped_qs(ctx, MailMessage)
            .select_for_update(of=("self",))
            .select_related("proposed_project")
            .get(pk=message_id)
        )
        if not can_discard(ctx, message):
            raise PermissionDenied
        if message.outcome not in PENDING:
            raise CorrespondenceRejected(["Este correo ya se radicó o se descartó."])
        message.outcome = str(MailOutcome.DISCARDED)
        message.discarded_by_id = ctx.user_id
        message.discarded_at = timezone.now()
        message.discard_reason = text
        message.save(update_fields=["outcome", "discarded_by", "discarded_at", "discard_reason"])
        audit.record(
            ctx,
            action=AuditAction.MAIL_MESSAGE_DISCARDED,
            target=f"mail_message:{message.pk}",
            metadata={
                "account": str(message.account_id),
                "project": str(message.proposed_project_id)
                if message.proposed_project_id
                else None,
                "reason": text,
            },
        )
    return message


def staged_from_message(message: MailMessage) -> Staged:
    """El `Staged` de C1 armado con lo que guardó la ingesta (⚑D16)."""
    if message.outcome != MailOutcome.INBOX or not message.files:
        raise CorrespondenceRejected(
            ["Este correo no se descargó completo: radícalo a mano desde el webmail."]
        )
    try:
        files = tuple(StagedFile.from_list(row) for row in message.files)
    except (TypeError, ValueError) as exc:
        raise CorrespondenceRejected(["Los archivos del correo no son válidos."]) from exc
    sender = Address(message.from_name, message.from_address) if message.from_address else None
    parsed = None
    if sender is not None:
        parsed = ParsedEmail(
            sender=sender,
            to=tuple(Address("", email) for email in message.to_addresses),
            cc=tuple(Address("", email) for email in message.cc_addresses),
            subject=message.subject,
            sent_on=timezone.localtime(message.sent_at or message.received_at).date(),
            message_id=message.message_id,
            body=message.body,
            attachments=(),
        )
    return Staged(kind="eml", files=files, parsed=parsed)


def account_counters(ctx: RequestContext) -> dict[Any, dict[str, int]]:
    """Por cuenta, lo de los últimos 7 días: radicados, en bandeja y descartados (spec 6.1)."""
    since = timezone.now() - timedelta(days=7)
    rows = (
        scoped_qs(ctx, MailMessage)
        .filter(received_at__gte=since)
        .values("account_id")
        .annotate(
            filed=Count("pk", filter=Q(outcome=MailOutcome.FILED)),
            inbox=Count("pk", filter=Q(outcome__in=PENDING)),
            discarded=Count("pk", filter=Q(outcome=MailOutcome.DISCARDED)),
        )
    )
    return {
        row["account_id"]: {
            "filed": row["filed"],
            "inbox": row["inbox"],
            "discarded": row["discarded"],
        }
        for row in rows
    }


def mail_origin(ctx: RequestContext, communication: Communication) -> str:
    """Spec 6.5: "Llegó por correo: cuenta, carpeta, regla o hilo"."""
    message = (
        scoped_qs(ctx, MailMessage)
        .select_related("account", "rule", "filed_by")
        .filter(communication=communication)
        .order_by("received_at")
        .first()
    )
    if message is None:
        return ""
    folder = "Recibidos" if message.folder_role == "inbox" else "Enviados"
    if message.filed_by is not None:
        how = f"radicado desde la bandeja por {message.filed_by}"
    elif message.rule is not None:
        how = f"regla «{message.rule.name}»"
    else:
        how = REASON_TEXT.get(message.reason, message.reason)
    return f"{message.account.address} · {folder} · {how}"
