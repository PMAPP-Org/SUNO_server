"""Lectura de las cuentas de correo (correspondencia C2, spec 2).

Lo llama el periódico `correspondence.sync_mail` (una vez por organización) y el job puntual
"Sincronizar ahora" de una cuenta. Por cuenta:

1. **Arriendo** (⚑D4): un `UPDATE` condicionado toma la cuenta por `MAIL_SYNC_LEASE_SECONDS`;
   otro proceso que llegue a la vez no la lee. Se suelta al terminar (y vence solo si el proceso
   muere).
2. Un **lector** según el proveedor (`mail_reader.Reader`, C3): abre la sesión, dice qué carpetas
   se leen y entrega los correos nuevos de cada una. El de IMAP es `imap_reader`; el de
   Microsoft, `graph_reader`.
3. Hasta `MAIL_SYNC_BATCH` correos por carpeta y `MAIL_SYNC_BUDGET_SECONDS` por cuenta (⚑D7): lo
   demás queda para la siguiente corrida.
4. Por correo: decisión con las cabeceras, y el cuerpo solo si entra. Un correo que revienta por
   un error inesperado queda en la bandeja como "no se pudo leer" y la cuenta sigue (⚑D18): un
   correo envenenado no la bloquea para siempre.

Errores de conexión o de autenticación: la cuenta pasa a `error`, espera el doble cada vez
(hasta 1 h) y a las 24 h de racha pasa a `paused`. Tres fallas **de autenticación** seguidas la
pausan antes (⚑D10): reintentar una contraseña mala bloquea el buzón en algunos proveedores.

Microsoft (C3, spec 3.4): un permiso retirado o un buzón sin acceso pausan **de inmediato**
(reintentar no sirve). Solo se borra el token cuando el servidor de tokens dice que ya no sirve
(`invalid_grant`, `interaction_required`, `consent_required`); con lo demás se conserva y
«Reanudar» sirve cuando se arregla. `Retry-After` manda sobre la espera creciente, con el mismo
tope de 1 h. Una falla de la app de SUNO (secreto, id, app borrada o desactivada en Entra) no es
culpa de la cuenta: no cuenta como falla ni la pausa.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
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
    MailMode,
)
from suno.core.scoping import mail_ingest_user, scoped_qs

from .classify import IGNORE
from .eml import MAX_EML_BYTES, merge_headers, parse_headers
from .graph_reader import MAILBOX, open_graph_reader
from .imap import Connector
from .imap_reader import SENT_NAMES, open_imap_reader, pick_sent_folder
from .mail_ingest import (
    DUPLICATE,
    IGNORED,
    Outcome,
    advance,
    already_seen,
    classify_headers,
    ingest_message,
    load_rules,
    locked_cursor,
    record_too_large,
    seen_outcome,
)
from .mail_net import MailTargetRejected, Resolver
from .mail_reader import (
    AUTH,
    NETWORK,
    PROTOCOL,
    Item,
    LeaseLost,
    MessageTooLarge,
    Reader,
    ReaderError,
    SyncReport,
)
from .mail_secrets import MailSecretError, encrypt_secret, ingest_configured
from .ms_config import load_config
from .ms_http import Transport
from .ms_identity import APP, PERMISSION, REFUSED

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

QUARANTINED = "No se pudo procesar este correo: ábrelo en el webmail."
PAUSED_24H = "Lleva 24 horas fallando: la cuenta quedó en pausa. Revisa y reanúdala."
PAUSED_AUTH = "El servidor rechazó la contraseña tres veces: la cuenta quedó en pausa."
PAUSED_MICROSOFT = "Pasó tres veces seguidas: la cuenta quedó en pausa. Vuelve a conectarla."
RECONNECT = "El permiso guardado no se puede descifrar: vuelve a conectar la cuenta."
#: Espera si falla la credencial de la app de SUNO: las cuentas vuelven solas al corregirla.
APP_RETRY = timedelta(minutes=15)
UNEXPECTED = "La lectura falló por un error inesperado; se reintentará."


def ingest_context(org_id: uuid.UUID) -> RequestContext:
    """El contexto de la ingesta: la organización y el usuario "Ingesta de correo", sin roles
    (ninguna política le concede nada; ⚑D3)."""
    user = mail_ingest_user(org_id)
    return RequestContext(user_id=user.pk, org_id=org_id, roles=frozenset())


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


def _store_token(
    ctx: RequestContext, account: MailAccount, owner: str, refresh: str, now: datetime
) -> bool:
    """Guarda el token de renovación nuevo si la cuenta sigue siendo de esta corrida y nadie
    cambió la credencial entretanto (el gestor la volvió a conectar o la desactivó)."""
    new = encrypt_secret(account.pk, refresh)
    stored = (
        scoped_qs(ctx, MailAccount)
        .filter(pk=account.pk, sync_lease_owner=owner, secret=bytes(account.secret))
        .update(secret=new, updated_at=now)
    )
    if stored == 1:
        account.secret = new
    return stored == 1


def _mark_app_failure(
    ctx: RequestContext, account: MailAccount, message: str, now: datetime
) -> str:
    """La credencial de la app de SUNO no sirve: se avisa y se espera, sin contarla como falla de
    la cuenta."""
    logger.error(
        "Microsoft rechazó la app de SUNO: revisa SUNO_MS_CLIENT_ID, SUNO_MS_CLIENT_SECRET y que "
        "la app siga activa en Microsoft Entra."
    )
    scoped_qs(ctx, MailAccount).filter(pk=account.pk).update(
        last_error=message[:300], last_error_at=now, next_sync_at=now + APP_RETRY
    )
    return "app_unavailable"


def _mark_failure(
    ctx: RequestContext,
    account: MailAccount,
    kind: str,
    message: str,
    now: datetime,
    retry_after: timedelta | None = None,
) -> str:
    """Espera creciente (el intervalo, el doble, … hasta 1 h) y pausa a las 24 h o a la tercera
    falla de autenticación. Devuelve el estado nuevo."""
    if kind == APP:
        return _mark_app_failure(ctx, account, message, now)
    with transaction.atomic():
        row = scoped_qs(ctx, MailAccount).select_for_update().get(pk=account.pk)
        if row.is_microsoft and bytes(row.secret) != bytes(account.secret):
            # La volvieron a conectar durante la corrida: la falla es del token anterior.
            return row.status
        failures = row.failure_count + 1
        auth_failures = row.auth_failure_count + 1 if kind == AUTH else 0
        since = row.error_since or now
        delay = min(_interval() * (2 ** min(failures - 1, 12)), MAX_BACKOFF)
        if retry_after is not None:
            delay = min(retry_after, MAX_BACKOFF)
        status = str(MailAccountStatus.ERROR)
        text = message[:300]
        if kind in (PERMISSION, REFUSED, MAILBOX):
            status = str(MailAccountStatus.PAUSED)
        elif now - since >= PAUSE_AFTER:
            status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_24H}"[:300]
        elif auth_failures >= AUTH_FAILURES_TO_PAUSE:
            why = PAUSED_MICROSOFT if row.is_microsoft else PAUSED_AUTH
            status, text = str(MailAccountStatus.PAUSED), f"{message} {why}"[:300]
        if kind == PERMISSION:
            # El token ya no sirve: no se guarda (mismo criterio que al desactivar, ⚑D12 de C2).
            row.secret = b""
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
                "auth_failure_count", "next_sync_at", "secret",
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


def _quarantine(
    ctx: RequestContext,
    account: MailAccount,
    cursor: MailFolderCursor,
    item: Item,
) -> None:
    headers = item.headers
    with transaction.atomic():
        locked = locked_cursor(ctx, cursor.pk, item.uidvalidity, item.uid, item.external_id)
        if locked is None:
            return
        scoped_qs(ctx, MailMessage).create(
            org_id=ctx.org_id,
            account=account,
            folder_role=cursor.role,
            folder_name=locked.name,
            uid=item.uid,
            uidvalidity=item.uidvalidity,
            external_id=item.external_id,
            conversation_id=item.conversation_id,
            size=item.size,
            message_id="",
            from_address=headers.sender.email[:254] if headers.sender else "",
            subject=headers.subject[:300],
            sent_at=headers.sent_at,
            outcome="inbox",
            reason="unreadable",
            note=QUARANTINED,
            received_at=timezone.now(),
        )
        if item.uid is not None:
            locked.last_uid = item.uid
            locked.save(update_fields=["last_uid"])


def _sync_folder(
    ctx: RequestContext,
    reader: Reader,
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
        raise LeaseLost
    items = reader.items(cursor, report, lambda: clock() > deadline)
    for number, item in enumerate(items, start=1):
        if number % LEASE_RENEW_EVERY == 0 and not renew():
            raise LeaseLost
        if clock() > deadline:
            report.partial = True
            return
        if reader.bytes_read + min(item.size, MAX_EML_BYTES) > int(settings.MAIL_SYNC_MAX_BYTES):
            # Tope de bytes por corrida (revisión de C2): lo demás, en la siguiente.
            report.partial = True
            return
        try:
            outcome = _one(ctx, account, cursor, item, rules, store)
        except ReaderError:
            raise
        except Exception:  # noqa: BLE001 — ⚑D18: el correo va a la bandeja y la cuenta sigue
            which = item.uid if item.uid is not None else item.external_id
            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", which, account.pk)
            _quarantine(ctx, account, cursor, item)
            outcome = Outcome("unreadable")
        report.add(outcome.kind)


def _blind_sent(account: MailAccount, folder: str, item: Item) -> bool:
    """Revisión de C3: en modo personal, un enviado de Microsoft sin `internetMessageHeaders` se
    ignoraría sin saber si responde a un hilo ya radicado. Se descarga y se decide con las
    cabeceras del `.eml`, como en IMAP. Es lo más simple y seguro: no depende de que la
    conversación de Outlook sea la misma en otros buzones, y solo cuesta descargar esos enviados.
    Los Recibidos no lo necesitan: el remitente y las reglas se ven en los metadatos."""
    return (
        account.mode == MailMode.PERSONAL
        and folder == MailFolderRole.SENT
        and not item.complete
        and not item.thread_headers
    )


def _one(
    ctx: RequestContext,
    account: MailAccount,
    cursor: MailFolderCursor,
    item: Item,
    rules: Any,
    store: BlobStore | None,
) -> Outcome:
    folder, headers = cursor.role, item.headers
    uidvalidity, uid = item.uidvalidity, item.uid
    identity = {"external_id": item.external_id, "conversation_id": item.conversation_id}
    if already_seen(ctx, account, headers.message_id, ""):
        # Spec 2, paso 5, antes de descargar: ya se leyó en otra carpeta o cuenta, o ya está
        # radicado a mano. Si es otro correo con el mismo `Message-ID`, se avisa (#182).
        advance(ctx, cursor.pk, uidvalidity, uid)
        which = uid if uid is not None else item.external_id
        return Outcome(seen_outcome(ctx, account, headers, which))
    decision, index = classify_headers(
        ctx, account, folder, headers, rules, conversation_id=item.conversation_id
    )

    def skip(outcome: str = IGNORED) -> Outcome:
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(outcome)

    provisional = decision.action == IGNORE
    if provisional and not _blind_sent(account, folder, item):
        return skip()

    def too_large(size: int) -> Outcome:
        if provisional:
            return skip()
        return record_too_large(
            ctx, account, cursor.pk, folder, uidvalidity, uid, size, headers, decision, **identity
        )

    if item.size > MAX_EML_BYTES:
        return too_large(item.size)
    try:
        raw = item.fetch()
    except MessageTooLarge as exc:
        return too_large(exc.size)
    if raw is None:
        return skip(IGNORED if provisional else DUPLICATE)
    if len(raw) > MAX_EML_BYTES:
        return too_large(len(raw))
    if not item.complete:
        # Microsoft: se decidió con los metadatos. El `.eml` trae las cabeceras completas (el hilo
        # de un enviado, por ejemplo), así que la decisión final es la misma que en IMAP.
        headers = merge_headers(parse_headers(raw, tz=ZoneInfo(settings.TIME_ZONE)), headers)
        again, full_index = classify_headers(
            ctx, account, folder, headers, rules, conversation_id=item.conversation_id
        )
        if again.action != IGNORE:
            decision, index = again, full_index
        elif provisional:
            return skip()
    return ingest_message(
        ctx, account, cursor.pk, folder, uidvalidity, uid, raw, headers, decision, index,
        store=store, **identity,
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
    transport: Transport | None = None,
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
        config = load_config() if account.is_microsoft else None
        if account.is_microsoft and config is None:
            report.status = "not_configured"
            return report
        reader: Reader | None = None
        try:
            if config is not None:
                reader = open_graph_reader(
                    ctx,
                    account,
                    config,
                    save_token=lambda new: _store_token(ctx, account, owner, new, current()),
                    started=current(),
                    transport=transport,
                )
            else:
                reader = open_imap_reader(ctx, account, connector=connector, resolver=resolver)
            deadline = clock() + float(settings.MAIL_SYNC_BUDGET_SECONDS)
            rules = load_rules(ctx, account)
            for cursor in reader.cursors():
                _sync_folder(
                    ctx, reader, account, cursor, rules, report, deadline, store, clock, renew
                )
        except LeaseLost:
            report.status, report.partial = "lease_lost", True
            return report
        except MailSecretError as exc:
            text = RECONNECT if account.is_microsoft else str(exc)
            report.status = _mark_failure(ctx, account, AUTH, text, current())
            return report
        except MailTargetRejected as exc:
            report.status = _mark_failure(ctx, account, NETWORK, str(exc), current())
            return report
        except ReaderError as exc:
            report.status = _mark_failure(
                ctx, account, exc.kind, exc.message, current(), exc.retry_after
            )
            return report
        except Exception:  # noqa: BLE001 — revisión de C2: una falla inesperada no revienta el job
            # Cuenta como falla de protocolo: espera creciente, error visible y pausa a las 24 h.
            logger.exception("La lectura de la cuenta %s falló sin esperarlo.", account.pk)
            report.status = _mark_failure(ctx, account, PROTOCOL, UNEXPECTED, current())
            return report
        finally:
            if reader is not None:
                reader.close()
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
    transport: Transport | None = None,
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
            ctx, account_id, now=now, connector=connector, resolver=resolver, store=store,
            transport=transport,
        )  # fmt: skip
        totals[report.status] = totals.get(report.status, 0) + 1
        for kind, count in report.counts.items():
            totals[kind] = totals.get(kind, 0) + count
    return totals
