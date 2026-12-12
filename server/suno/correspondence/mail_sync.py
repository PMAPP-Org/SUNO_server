"""Lectura de las cuentas de correo (correspondencia C2, spec 2).

Lo llama el periódico `correspondence.sync_mail` (una vez por organización) y el job puntual
"Sincronizar ahora" de una cuenta. Por cuenta:

1. **Arriendo** (⚑D4): un `UPDATE` condicionado toma la cuenta por `MAIL_SYNC_LEASE_SECONDS`;
   otro proceso que llegue a la vez no la lee. Se suelta al terminar (y vence solo si el proceso
   muere).
2. Destino validado (SSRF), conexión cifrada, sesión de solo lectura.
3. Carpetas: `INBOX` y la de enviados (`\\Sent` de `LIST`, la que eligió el gestor o un nombre
   conocido, ⚑D17). `UIDVALIDITY` distinto: se vuelve a leer desde `since`.
4. Hasta `MAIL_SYNC_BATCH` UIDs por carpeta y `MAIL_SYNC_BUDGET_SECONDS` por cuenta (⚑D7): lo
   demás queda para la siguiente corrida.
5. Por correo: cabeceras con `BODY.PEEK[HEADER]`, decisión, y el cuerpo con `BODY.PEEK[]` solo
   si entra. Un correo que revienta por un error inesperado queda en la bandeja como "no se pudo
   leer" y la cuenta sigue (⚑D18): un correo envenenado no la bloquea para siempre.

Errores de conexión o de autenticación: la cuenta pasa a `error`, espera el doble cada vez
(hasta 1 h) y a las 24 h de racha pasa a `paused`. Tres fallas **de autenticación** seguidas la
pausan antes (⚑D10): reintentar una contraseña mala bloquea el buzón en algunos proveedores.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from suno.attachments.blobstore import BlobStore
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext, system_context
from suno.core.models import (
    MailAccount,
    MailAccountStatus,
    MailFolderCursor,
    MailFolderRole,
    MailMessage,
)
from suno.core.scoping import mail_ingest_user, scoped_qs

from .classify import IGNORE
from .eml import MAX_EML_BYTES, HeaderInfo, parse_headers
from .imap import AUTH, MAX_LITERAL, PROTOCOL, Connector, Folder, ImapError, ImapSession
from .mail_ingest import (
    DUPLICATE,
    IGNORED,
    Outcome,
    advance,
    already_seen,
    classify_headers,
    ingest_message,
    load_rules,
    record_too_large,
)
from .mail_net import MailTargetRejected, Resolver, resolve_target
from .mail_secrets import MailSecretError, decrypt_secret, ingest_configured

__all__ = [
    "AUTH_FAILURES_TO_PAUSE",
    "MAX_BACKOFF",
    "PAUSE_AFTER",
    "SENT_NAMES",
    "SyncReport",
    "ingest_context",
    "pick_sent_folder",
    "sync_account",
    "sync_organization",
]

logger = logging.getLogger(__name__)

MAX_BACKOFF = timedelta(hours=1)
PAUSE_AFTER = timedelta(hours=24)
AUTH_FAILURES_TO_PAUSE = 3
#: Nombres de enviados que se prueban si el servidor no marca `\Sent` (⚑D17).
SENT_NAMES = (
    "sent",
    "sent items",
    "sent messages",
    "sent mail",
    "inbox.sent",
    "enviados",
    "elementos enviados",
    "[gmail]/sent mail",
    "[gmail]/enviados",
)
QUARANTINED = "No se pudo procesar este correo: ábrelo en el webmail."
PAUSED_24H = "Lleva 24 horas fallando: la cuenta quedó en pausa. Revisa y reanúdala."
PAUSED_AUTH = "El servidor rechazó la contraseña tres veces: la cuenta quedó en pausa."
UNEXPECTED = "La lectura falló por un error inesperado; se reintentará."


@dataclass
class SyncReport:
    status: str = "ok"
    counts: dict[str, int] = field(default_factory=dict)
    partial: bool = False

    def add(self, kind: str) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1


def ingest_context(org_id: uuid.UUID) -> RequestContext:
    """El contexto de la ingesta: la organización y el usuario "Ingesta de correo", sin roles
    (ninguna política le concede nada; ⚑D3)."""
    user = mail_ingest_user(org_id)
    return RequestContext(user_id=user.pk, org_id=org_id, roles=frozenset())


def pick_sent_folder(folders: list[Folder], chosen: str) -> str | None:
    """`\\Sent` (RFC 6154), luego la que eligió el gestor, luego un nombre conocido."""
    for folder in folders:
        if "\\sent" in folder.flags and "\\noselect" not in folder.flags:
            return folder.name
    names = {folder.name: folder for folder in folders if "\\noselect" not in folder.flags}
    if chosen and chosen in names:
        return chosen
    lowered = {name.lower(): name for name in names}
    for candidate in SENT_NAMES:
        if candidate in lowered:
            return lowered[candidate]
    return None


def _acquire(ctx: RequestContext, account_id: Any, owner: str, now: datetime) -> bool:
    until = now + timedelta(seconds=int(settings.MAIL_SYNC_LEASE_SECONDS))
    taken = (
        scoped_qs(ctx, MailAccount)
        .filter(pk=account_id)
        .filter(Q(sync_lease_until__isnull=True) | Q(sync_lease_until__lt=now))
        .update(sync_lease_owner=owner, sync_lease_until=until)
    )
    return taken == 1


#: Cada cuántos correos se renueva el arriendo (además de al empezar cada carpeta).
LEASE_RENEW_EVERY = 20


class _LeaseLost(Exception):
    """Otro proceso tomó la cuenta (el arriendo venció): esta corrida se detiene."""


def _clock_now() -> datetime:
    """La hora real de cada paso (revisión de C2): no la del inicio del periódico."""
    return timezone.now()


def _renew(ctx: RequestContext, account_id: Any, owner: str, now: datetime) -> bool:
    until = now + timedelta(seconds=int(settings.MAIL_SYNC_LEASE_SECONDS))
    renewed = (
        scoped_qs(ctx, MailAccount)
        .filter(pk=account_id, sync_lease_owner=owner)
        .update(sync_lease_until=until)
    )
    return renewed == 1


def _release(ctx: RequestContext, account_id: Any, owner: str) -> None:
    scoped_qs(ctx, MailAccount).filter(pk=account_id, sync_lease_owner=owner).update(
        sync_lease_owner="", sync_lease_until=None
    )


def _interval() -> timedelta:
    return timedelta(seconds=int(settings.JOB_MAIL_SYNC_INTERVAL_SECONDS))


def _mark_success(ctx: RequestContext, account: MailAccount, now: datetime) -> None:
    # Solo una cuenta que sigue activa o con error: si el gestor la pausó o la desactivó durante
    # la corrida, se queda así (revisión de C2).
    scoped_qs(ctx, MailAccount).filter(
        pk=account.pk, status__in=[MailAccountStatus.ACTIVE, MailAccountStatus.ERROR]
    ).update(
        status=MailAccountStatus.ACTIVE,
        last_error="",
        last_error_at=None,
        error_since=None,
        failure_count=0,
        auth_failure_count=0,
        next_sync_at=None,
        last_sync_at=now,
    )


def _mark_failure(
    ctx: RequestContext, account: MailAccount, kind: str, message: str, now: datetime
) -> str:
    """Espera creciente (el intervalo, el doble, … hasta 1 h) y pausa a las 24 h o a la tercera
    falla de autenticación. Devuelve el estado nuevo."""
    with transaction.atomic():
        row = scoped_qs(ctx, MailAccount).select_for_update().get(pk=account.pk)
        failures = row.failure_count + 1
        auth_failures = row.auth_failure_count + 1 if kind == AUTH else 0
        since = row.error_since or now
        delay = min(_interval() * (2 ** min(failures - 1, 12)), MAX_BACKOFF)
        status = str(MailAccountStatus.ERROR)
        text = message[:300]
        if now - since >= PAUSE_AFTER:
            status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_24H}"[:300]
        elif auth_failures >= AUTH_FAILURES_TO_PAUSE:
            status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_AUTH}"[:300]
        before = row.status
        if row.status in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR):
            row.status = status
        row.last_error = text
        row.last_error_at = now
        row.error_since = since
        row.failure_count = min(failures, 32000)
        row.auth_failure_count = min(auth_failures, 32000)
        row.next_sync_at = now + delay
        row.save(
            update_fields=[
                "status", "last_error", "last_error_at", "error_since", "failure_count",
                "auth_failure_count", "next_sync_at",
            ]
        )  # fmt: skip
        if row.status == MailAccountStatus.PAUSED and before != MailAccountStatus.PAUSED:
            audit.record(
                ctx,
                action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED,
                target=f"mail_account:{row.pk}",
                metadata={"before": before, "after": row.status, "automatic": True},
            )
    return row.status


def _cursor(ctx: RequestContext, account: MailAccount, role: str, name: str) -> MailFolderCursor:
    cursor, created = scoped_qs(ctx, MailFolderCursor).get_or_create(
        account=account, role=role, defaults={"org_id": ctx.org_id, "name": name}
    )
    if not created and cursor.name != name:
        # Otra carpeta: se vuelve a leer desde `since` (la deduplicación evita repetir). No basta
        # con esperar otro UIDVALIDITY: dos carpetas pueden tenerlo igual (revisión de C2).
        cursor.name = name
        cursor.uidvalidity = None
        cursor.last_uid = 0
        cursor.save(update_fields=["name", "uidvalidity", "last_uid"])
    return cursor


def _quarantine(
    ctx: RequestContext,
    account: MailAccount,
    cursor: MailFolderCursor,
    folder: str,
    uidvalidity: int,
    uid: int,
    size: int,
    headers: HeaderInfo,
) -> None:
    with transaction.atomic():
        locked = scoped_qs(ctx, MailFolderCursor).select_for_update().get(pk=cursor.pk)
        if locked.last_uid >= uid:
            return
        scoped_qs(ctx, MailMessage).create(
            org_id=ctx.org_id,
            account=account,
            folder_role=folder,
            folder_name=locked.name,
            uid=uid,
            uidvalidity=uidvalidity,
            size=size,
            message_id="",
            from_address=headers.sender.email[:254] if headers.sender else "",
            subject=headers.subject[:300],
            sent_at=headers.sent_at,
            outcome="inbox",
            reason="unreadable",
            note=QUARANTINED,
            received_at=timezone.now(),
        )
        locked.last_uid = uid
        locked.save(update_fields=["last_uid"])


def _sync_folder(
    ctx: RequestContext,
    session: ImapSession,
    account: MailAccount,
    cursor: MailFolderCursor,
    rules: Any,
    report: SyncReport,
    deadline: float,
    store: BlobStore | None,
    clock: Callable[[], float],
    renew: Callable[[], bool],
) -> None:
    if not renew():
        raise _LeaseLost
    status = session.examine(cursor.name)
    if cursor.uidvalidity != status.uidvalidity:
        cursor.uidvalidity = status.uidvalidity
        cursor.last_uid = 0
        cursor.save(update_fields=["uidvalidity", "last_uid"])
    if status.exists == 0:
        return
    if status.uidnext is not None and status.uidnext <= cursor.last_uid + 1:
        return
    uids = session.search(cursor.last_uid, account.since)
    if len(uids) > int(settings.MAIL_SYNC_BATCH):
        uids, report.partial = uids[: int(settings.MAIL_SYNC_BATCH)], True
    tz = ZoneInfo(settings.TIME_ZONE)
    folder = cursor.role
    for number, head in enumerate(session.fetch_headers(uids), start=1):
        if number % LEASE_RENEW_EVERY == 0 and not renew():
            raise _LeaseLost
        if clock() > deadline:
            report.partial = True
            return
        if session.bytes_read + min(head.size, MAX_EML_BYTES) > int(settings.MAIL_SYNC_MAX_BYTES):
            # Tope de bytes por corrida (revisión de C2): lo demás, en la siguiente.
            report.partial = True
            return
        headers = parse_headers(head.header, tz=tz)
        try:
            outcome = _one(
                ctx, session, account, cursor, folder, status.uidvalidity, head.uid, head.size,
                headers, rules, store,
            )  # fmt: skip
        except ImapError:
            raise
        except Exception:  # noqa: BLE001 — ⚑D18: el correo va a la bandeja y la cuenta sigue
            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", head.uid, account.pk)
            _quarantine(
                ctx, account, cursor, folder, status.uidvalidity, head.uid, head.size, headers
            )
            outcome = Outcome("unreadable")
        report.add(outcome.kind)


def _one(
    ctx: RequestContext,
    session: ImapSession,
    account: MailAccount,
    cursor: MailFolderCursor,
    folder: str,
    uidvalidity: int,
    uid: int,
    size: int,
    headers: HeaderInfo,
    rules: Any,
    store: BlobStore | None,
) -> Outcome:
    if already_seen(ctx, account, headers.message_id, ""):
        # Spec 2, paso 5, antes de descargar: ya se leyó en otra carpeta o cuenta, o ya está
        # radicado a mano.
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(DUPLICATE)
    decision, index = classify_headers(ctx, account, folder, headers, rules)
    if decision.action == IGNORE:
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(IGNORED)
    if size > MAX_EML_BYTES:
        return record_too_large(
            ctx, account, cursor.pk, folder, uidvalidity, uid, size, headers, decision
        )
    raw = session.fetch_message(uid)
    if raw is None:
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(DUPLICATE)
    if len(raw) > MAX_EML_BYTES:
        return record_too_large(
            ctx, account, cursor.pk, folder, uidvalidity, uid, len(raw), headers, decision
        )
    return ingest_message(
        ctx, account, cursor.pk, folder, uidvalidity, uid, raw, headers, decision, index,
        store=store,
    )  # fmt: skip


def sync_account(
    ctx: RequestContext,
    account_id: Any,
    *,
    force: bool = False,
    now: datetime | None = None,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
    store: BlobStore | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> SyncReport:
    """Lee una cuenta. `force` (Sincronizar ahora) no espera a `next_sync_at`. `now` fija la
    hora (pruebas); si no, cada paso usa la hora real (revisión de C2: el arriendo y los estados
    no se calculan con la hora del inicio del periódico)."""

    def current() -> datetime:
        return now if now is not None else _clock_now()

    report = SyncReport()
    if not ingest_configured():
        report.status = "not_configured"
        return report
    owner = uuid.uuid4().hex
    if not _acquire(ctx, account_id, owner, current()):
        report.status = "locked"
        return report

    def renew() -> bool:
        return _renew(ctx, account_id, owner, current())

    try:
        account = scoped_qs(ctx, MailAccount).select_related("default_project").get(pk=account_id)
        due = account.next_sync_at is None or account.next_sync_at <= current()
        if account.status not in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR) or (
            not force and not due
        ):
            report.status = "skipped"
            return report
        session: ImapSession | None = None
        try:
            password = decrypt_secret(account.pk, account.secret)
            target = resolve_target(account.host, account.port, account.security, resolver=resolver)
            session = ImapSession.open(
                target,
                account.username,
                password,
                timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
                connector=connector,
                # Plazo absoluto real (no el reloj de las pruebas): un servidor que gotea no
                # retiene el worker (revisión de C2).
                deadline=time.monotonic() + float(settings.MAIL_SYNC_HARD_LIMIT_SECONDS),
                max_bytes=int(settings.MAIL_SYNC_MAX_BYTES) + MAX_LITERAL,
            )
            deadline = clock() + float(settings.MAIL_SYNC_BUDGET_SECONDS)
            rules = load_rules(ctx, account)
            cursors = [_cursor(ctx, account, str(MailFolderRole.INBOX), "INBOX")]
            sent = pick_sent_folder(session.folders(), account.sent_folder)
            if sent is not None:
                cursors.append(_cursor(ctx, account, str(MailFolderRole.SENT), sent))
            for cursor in cursors:
                _sync_folder(
                    ctx, session, account, cursor, rules, report, deadline, store, clock, renew
                )
        except _LeaseLost:
            report.status, report.partial = "lease_lost", True
            return report
        except MailSecretError as exc:
            report.status = _mark_failure(ctx, account, AUTH, str(exc), current())
            return report
        except MailTargetRejected as exc:
            report.status = _mark_failure(ctx, account, "network", str(exc), current())
            return report
        except ImapError as exc:
            report.status = _mark_failure(ctx, account, exc.kind, exc.message, current())
            return report
        except Exception:  # noqa: BLE001 — revisión de C2: una falla inesperada no revienta el job
            # Cuenta como falla de protocolo: espera creciente, error visible y pausa a las 24 h.
            logger.exception("La lectura de la cuenta %s falló sin esperarlo.", account.pk)
            report.status = _mark_failure(ctx, account, PROTOCOL, UNEXPECTED, current())
            return report
        finally:
            if session is not None:
                session.close()
        _mark_success(ctx, account, current())
        return report
    finally:
        _release(ctx, account_id, owner)


def sync_organization(
    org_id: uuid.UUID,
    *,
    now: datetime | None = None,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
    store: BlobStore | None = None,
) -> dict[str, Any]:
    """El periódico: las cuentas activas o con error que ya toca leer, la menos reciente
    primero."""
    if not ingest_configured():
        return {"configured": False}
    moment = now or timezone.now()
    due = list(
        scoped_qs(system_context(org_id), MailAccount)
        .filter(status__in=[MailAccountStatus.ACTIVE, MailAccountStatus.ERROR])
        .filter(Q(next_sync_at__isnull=True) | Q(next_sync_at__lte=moment))
        .order_by(F("last_sync_at").asc(nulls_first=True), "pk")
        .values_list("pk", flat=True)
    )
    totals: dict[str, Any] = {"accounts": len(due)}
    if not due:
        # Sin cuentas que leer no se crea el usuario de servicio.
        return totals
    ctx = ingest_context(org_id)
    for account_id in due:
        # Sin `now=moment`: cada cuenta usa la hora real al tomarla (revisión de C2).
        report = sync_account(
            ctx, account_id, now=now, connector=connector, resolver=resolver, store=store
        )
        totals[report.status] = totals.get(report.status, 0) + 1
        for kind, count in report.counts.items():
            totals[kind] = totals.get(kind, 0) + count
    return totals
