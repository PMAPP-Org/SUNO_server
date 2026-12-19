"""Conectar una cuenta con Microsoft (correspondencia C3, spec 2.2 a 2.4).

1. `start_connection`: crea un `MailOAuthFlow` (10 minutos, un solo uso) y da la dirección de
   Microsoft. Del `state` y de la sesión se guarda solo la huella.
2. `complete_connection`: el regreso. El `state` tiene que existir, estar vigente y sin usar, y ser
   **del mismo usuario y de la misma sesión** que lo creó: así nadie hace que un gestor conecte el
   buzón de otro. Se gasta **antes** de hablar con Microsoft. Después: código por tokens,
   `id_token`, buzón comprobado y, en una transacción, el token cifrado y la cuenta activa.

La dirección escrita se compara con las de quien inició sesión (`mail`, `userPrincipalName` y, en
una cuenta de empresa, sus alias). Es una ayuda contra equivocarse de cuenta, **no** una
autorización: esos datos los puede cambiar el administrador de la otra organización. La identidad
que se guarda es `tid` + `oid`, y lo que se puede leer lo decide el token.

Cualquier falla deja la cuenta como estaba. El motivo sale como un código (`MailOAuthResult`); el
texto de Microsoft no se muestra ni se guarda.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    MailAccount,
    MailAccountStatus,
    MailFolderCursor,
    MailOAuthFlow,
    MailOAuthResult,
)
from suno.core.policies import can_manage_mail_ingest
from suno.core.scoping import lock_organization, scoped_qs

from .common import CorrespondenceRejected
from .graph_reader import MAILBOX_LOST
from .mail_accounts import (
    MICROSOFT_CONNECT,
    MICROSOFT_NOT_CONFIGURED,
    ConnectionResult,
    limit_probe,
    lock_cursors,
)
from .mail_reader import NETWORK, TLS, ReaderError
from .mail_secrets import (
    NOT_CONFIGURED,
    MailSecretError,
    Secret,
    decrypt_secret,
    encrypt_secret,
    ingest_configured,
)
from .ms_config import MicrosoftConfig, load_config
from .ms_graph import AccessDenied, GraphClient, SyncReset
from .ms_http import MicrosoftHttp, Transport
from .ms_identity import (
    APP,
    CONSUMERS,
    Claims,
    admin_consent_url,
    authorize_url,
    exchange_code,
    new_verifier,
    refresh_tokens,
    validate_id_token,
)
from .ms_throttle import THROTTLED

__all__ = [
    "FLOW_TTL",
    "admin_link",
    "complete_connection",
    "probe_microsoft",
    "purge_flows",
    "start_connection",
]

logger = logging.getLogger(__name__)

FLOW_TTL = timedelta(minutes=10)
_SESSION_SALT = "suno.correspondence.ms_connect"
#: Errores del regreso con los que Microsoft dice que falta el administrador. `access_denied` es
#: "el usuario no aceptó", pero también lo que llega al volver desde la página "Se necesita la
#: aprobación del administrador": la página de "cancelada" ofrece el mismo enlace.
_ADMIN = frozenset({"consent_required", "interaction_required", "unauthorized_client"})
_CANCELLED = frozenset({"access_denied"})
_TEMPORARY = frozenset({"server_error", "temporarily_unavailable"})
NOT_MICROSOFT = "La cuenta no es de Microsoft."


class _Stopped(Exception):
    """La conexión no sigue; `result` dice por qué."""

    def __init__(self, result: Any) -> None:
        self.result = str(result)
        super().__init__(self.result)


@dataclass(frozen=True)
class _Person:
    claims: Claims
    username: str


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _session_hash(session_key: str) -> str:
    """La clave de sesión es una credencial: se guarda su HMAC."""
    return salted_hmac(_SESSION_SALT, session_key, algorithm="sha256").hexdigest()


def _http(transport: Transport | None) -> MicrosoftHttp:
    return MicrosoftHttp(
        timeout=float(settings.MAIL_TEST_TIMEOUT_SECONDS),
        deadline=time.monotonic() + float(settings.MS_CONNECT_TIMEOUT_SECONDS),
        transport=transport,
    )


def _config() -> MicrosoftConfig:
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    config = load_config()
    if config is None:
        raise CorrespondenceRejected([MICROSOFT_NOT_CONFIGURED])
    return config


def start_connection(ctx: RequestContext, account_id: UUID, session_key: str) -> str:
    """La dirección de Microsoft a la que se manda al gestor."""
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied
    config = _config()
    account = scoped_qs(ctx, MailAccount).filter(pk=account_id).first()
    if account is None or not account.is_microsoft or not session_key:
        raise CorrespondenceRejected([NOT_MICROSOFT])
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), new_verifier()
    now = timezone.now()
    flow = MailOAuthFlow(
        org_id=ctx.org_id,
        account=account,
        user_id=ctx.user_id,
        state_hash=_hash(state),
        session_hash=_session_hash(session_key),
        nonce=nonce,
        created_at=now,
        expires_at=now + FLOW_TTL,
    )
    flow.code_verifier = encrypt_secret(flow.pk, verifier)
    flow.save(force_insert=True)
    return authorize_url(
        config, shared=account.is_shared, state=state, nonce=nonce, verifier=verifier
    )


def _consume(
    ctx: RequestContext, state: str, session_key: str, now: datetime
) -> tuple[MailOAuthFlow, bytes] | None:
    """Gasta la conexión en curso. `None` si no existe, venció, ya se usó o es de otro usuario u
    otra sesión (en esos casos no se toca: un tercero no puede gastar la de otro)."""
    with transaction.atomic():
        flow = (
            scoped_qs(ctx, MailOAuthFlow)
            .select_for_update()
            .filter(
                state_hash=_hash(state),
                session_hash=_session_hash(session_key),
                user_id=ctx.user_id,
                used_at__isnull=True,
                expires_at__gt=now,
            )
            .first()
        )
        if flow is None:
            return None
        verifier = bytes(flow.code_verifier)
        flow.used_at, flow.code_verifier = now, b""
        flow.save(update_fields=["used_at", "code_verifier"])
    return flow, verifier


def complete_connection(
    ctx: RequestContext,
    params: Mapping[str, str],
    session_key: str,
    *,
    transport: Transport | None = None,
) -> MailOAuthFlow | None:
    """El regreso de Microsoft. Devuelve la conexión con su `result`, o `None` si el `state` no
    vale (la página lo explica sin decir por qué)."""
    found = _consume(ctx, params.get("state", ""), session_key, timezone.now())
    if found is None:
        logger.warning("Regreso de Microsoft con un estado que no vale.")
        return None
    flow, verifier = found
    account = scoped_qs(ctx, MailAccount).get(pk=flow.account_id)
    try:
        if not can_manage_mail_ingest(ctx, ctx.org_id):
            raise _Stopped(MailOAuthResult.FORBIDDEN)
        _connect(ctx, flow, account, verifier, params, _http(transport))
        result = str(MailOAuthResult.CONNECTED)
    except _Stopped as exc:
        result = exc.result
    except ReaderError as exc:
        result = _result_of(exc)
    except Exception:  # noqa: BLE001 — ver el comentario
        # Sin esto, una falla inesperada dejaría un 500 con el código en la dirección.
        logger.exception("La conexión %s con Microsoft falló sin esperarlo.", flow.pk)
        result = str(MailOAuthResult.FAILED)
    with transaction.atomic():
        flow.result = result
        flow.save(update_fields=["result"])
        if result != MailOAuthResult.CONNECTED:
            audit.record(
                ctx,
                action=AuditAction.MAIL_ACCOUNT_CONNECTION_REJECTED,
                target=f"mail_account:{account.pk}",
                metadata={"address": account.address, "reason": result},
            )
    return flow


def _result_of(exc: ReaderError) -> str:
    if exc.code == "consent_required":
        return str(MailOAuthResult.ADMIN)
    if exc.kind == APP:
        logger.error(
            "Microsoft rechazó la app de SUNO: revisa SUNO_MS_CLIENT_ID, SUNO_MS_CLIENT_SECRET y "
            "que la app siga activa en Microsoft Entra."
        )
        return str(MailOAuthResult.UNAVAILABLE)
    if exc.kind in (NETWORK, TLS, THROTTLED):
        return str(MailOAuthResult.UNAVAILABLE)
    return str(MailOAuthResult.FAILED)


def _returned_error(params: Mapping[str, str]) -> str:
    error = params.get("error", "")
    if error in _ADMIN:
        return str(MailOAuthResult.ADMIN)
    if error in _CANCELLED:
        return str(MailOAuthResult.CANCELLED)
    if error in _TEMPORARY:
        return str(MailOAuthResult.UNAVAILABLE)
    return str(MailOAuthResult.FAILED)


def _connect(
    ctx: RequestContext,
    flow: MailOAuthFlow,
    account: MailAccount,
    verifier: bytes,
    params: Mapping[str, str],
    http: MicrosoftHttp,
) -> None:
    if "error" in params or not params.get("code"):
        raise _Stopped(_returned_error(params))
    config = load_config()
    if config is None:
        raise _Stopped(MailOAuthResult.UNAVAILABLE)
    tokens = exchange_code(
        http,
        config,
        code=params["code"],
        verifier=decrypt_secret(flow.pk, verifier),
        shared=account.is_shared,
    )
    claims = validate_id_token(http, config, id_token=tokens.id_token, nonce=flow.nonce)
    if not tokens.refresh:
        raise _Stopped(MailOAuthResult.FAILED)
    username = _check_mailbox(http, tokens.access, account, claims)
    _save(ctx, account, _Person(claims, username), tokens.refresh)


def _check_mailbox(
    http: MicrosoftHttp, access: Secret, account: MailAccount, claims: Claims
) -> str:
    """Que sea la cuenta escrita y que su Recibidos se pueda leer. Devuelve el correo de quien
    inició sesión, para mostrarlo."""
    client = GraphClient(http, access, account.address if account.is_shared else "")
    try:
        profile = client.profile()
        names = [str(profile.get(key) or "").lower() for key in ("userPrincipalName", "mail")]
        known = {name for name in names if name}
        if not account.is_shared and account.address not in known:
            # Los alias solo existen en las cuentas de empresa.
            aliases = client.aliases() if claims.tenant_id != CONSUMERS else ()
            if account.address not in aliases:
                raise _Stopped(MailOAuthResult.WRONG_ACCOUNT)
    except (AccessDenied, SyncReset) as exc:
        raise _Stopped(MailOAuthResult.FAILED) from exc
    try:
        client.check_folder("inbox")
    except (AccessDenied, SyncReset) as exc:
        raise _Stopped(MailOAuthResult.NO_MAILBOX) from exc
    return next((name for name in names if "@" in name), "")[:254]


def _save(ctx: RequestContext, seen: MailAccount, person: _Person, refresh: Secret) -> None:
    """Guarda el token y activa la cuenta, si sigue siendo la que se comprobó."""
    with transaction.atomic():
        lock_cursors(ctx, seen.pk)
        lock_organization(ctx)
        account = scoped_qs(ctx, MailAccount).select_for_update().get(pk=seen.pk)
        same = (account.provider, account.address, account.is_shared) == (
            seen.provider, seen.address, seen.is_shared,
        )  # fmt: skip
        # Revisión de C3: la desactivaron mientras Microsoft contestaba. Desactivar gana: una
        # cuenta que ya estaba desactivada sí se puede volver a conectar.
        disabled_meanwhile = (
            account.status == MailAccountStatus.DISABLED
            and seen.status != MailAccountStatus.DISABLED
        )
        if not same or disabled_meanwhile:
            raise _Stopped(MailOAuthResult.CHANGED)
        before = account.status
        identity = (person.claims.tenant_id, person.claims.user_id)
        previous = (account.ms_tenant_id, account.ms_user_id)
        if not account.is_shared and any(previous) and previous != identity:
            # La misma dirección, otro buzón (se la dieron a otra persona): se lee desde `since`.
            scoped_qs(ctx, MailFolderCursor).filter(account=account).delete()
        account.secret = encrypt_secret(account.pk, refresh)
        account.ms_tenant_id, account.ms_user_id = identity
        account.ms_username = person.username
        account.connected_at = timezone.now()
        account.connected_by_id = ctx.user_id
        account.status = str(MailAccountStatus.ACTIVE)
        account.last_error = ""
        account.last_error_at = account.error_since = account.next_sync_at = None
        account.failure_count = account.auth_failure_count = 0
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_CONNECTED,
            target=f"mail_account:{account.pk}",
            metadata={
                "address": account.address,
                "shared": account.is_shared,
                "before": before,
                "after": account.status,
                "reconnected": any(previous),
            },
        )


def admin_link(account: MailAccount) -> str:
    """El enlace de aprobación para el administrador de Microsoft 365, o vacío si no está
    configurado."""
    config = load_config()
    if config is None:
        return ""
    return admin_consent_url(config, shared=account.is_shared, tenant_id=account.ms_tenant_id)


def probe_microsoft(
    ctx: RequestContext, account: MailAccount, *, transport: Transport | None = None
) -> ConnectionResult:
    """ "Probar conexión": renueva el token y lee las dos carpetas (sin correos)."""
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied
    config = _config()
    if not bytes(account.secret):
        return ConnectionResult(ok=False, error=MICROSOFT_CONNECT)
    limit_probe(ctx)
    http = _http(transport)
    try:
        current = decrypt_secret(account.pk, account.secret)
        tokens = refresh_tokens(http, config, refresh=current, shared=account.is_shared)
        if tokens.refresh and tokens.refresh != current:
            # Solo si nadie lo cambió entretanto (una lectura en curso también lo renueva). El
            # anterior sigue sirviendo: Microsoft no lo retira al usarlo.
            scoped_qs(ctx, MailAccount).filter(pk=account.pk, secret=bytes(account.secret)).update(
                secret=encrypt_secret(account.pk, tokens.refresh)
            )
        client = GraphClient(http, tokens.access, account.address if account.is_shared else "")
        client.check_folder("inbox")
    except (AccessDenied, SyncReset):
        return ConnectionResult(
            ok=False, error=MAILBOX_LOST if account.is_shared else MICROSOFT_CONNECT
        )
    except (ReaderError, MailSecretError) as exc:
        return ConnectionResult(ok=False, error=str(exc))
    try:
        client.check_folder("sentitems")
    except (AccessDenied, SyncReset):
        # Solo compartieron Recibidos: la cuenta funciona sin Enviados.
        return ConnectionResult(ok=True, folders=("Recibidos",))
    except ReaderError as exc:
        # La red o el ritmo de Microsoft no son «sin Enviados» (revisión de C3).
        return ConnectionResult(ok=False, error=str(exc))
    return ConnectionResult(ok=True, folders=("Recibidos", "Enviados"), sent_folder="Enviados")


def purge_flows(ctx: RequestContext, *, older_than: datetime) -> int:
    """Borra las conexiones de la organización anteriores a `older_than`. Vencen a los 10 minutos;
    lo llama `security.purge_logs` con un día de margen."""
    deleted, _ = scoped_qs(ctx, MailOAuthFlow).filter(created_at__lt=older_than).delete()
    return deleted
