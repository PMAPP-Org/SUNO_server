"""Cuentas de correo de la organización (correspondencia C2, spec 1.1, 4 y 6.1).

- Todo lo gestiona el Gestor de toda la organización (`can_manage_mail_ingest`), con la
  organización y luego la cuenta bloqueadas, y con auditoría. La contraseña entra por
  `create_account` y `set_password`, se cifra al momento y **no sale nunca**: ni en la
  auditoría (solo `credential_changed`), ni en las vistas, ni en el Admin.
- Desactivar borra la contraseña guardada (⚑D12): una cuenta que no se usa no debe guardar una
  credencial; para volver hay que escribirla otra vez.
- "Probar conexión" no cambia la cuenta: conecta, inicia sesión y lista las carpetas, con una
  espera corta (⚑D20) y un límite de intentos por usuario (`limit_probe`, #180).
- "Sincronizar ahora" encola un job de esa cuenta (`correspondence.sync_mail_account`); una
  segunda petición mientras hay uno pendiente no encola otro (clave de idempotencia).
- Microsoft (C3): la cuenta se crea sin credencial, en `pending`, y se autoriza en `ms_connect`.
  Cambiar de dirección, de buzón compartido a propio, o de IMAP a Microsoft (y al revés) cambia
  **qué buzón se lee**: se borran la credencial y los puntos de lectura.
"""

from __future__ import annotations

import time
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from suno.core import audit, ratelimit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    MailAccount,
    MailAccountStatus,
    MailFolderCursor,
    MailMode,
    MailOAuthFlow,
    MailProvider,
    Project,
)
from suno.core.policies import can_manage_mail_ingest
from suno.core.scoping import lock_organization, scoped_qs
from suno.jobs import queue

from .common import CorrespondenceRejected
from .imap import Connector, ImapError, ImapSession
from .mail_net import PORTS, MailTargetRejected, Resolver, clean_host, resolve_target
from .mail_secrets import (
    NOT_CONFIGURED,
    MailSecretError,
    Secret,
    decrypt_secret,
    encrypt_secret,
    ingest_configured,
)
from .mail_sync import pick_sent_folder
from .ms_config import load_config

__all__ = [
    "MAIL_SYNC_ACCOUNT",
    "PROVIDERS",
    "AccountData",
    "ConnectionResult",
    "MICROSOFT_NOT_CONFIGURED",
    "ProviderPreset",
    "account_data",
    "account_errors",
    "connection_changed",
    "create_account",
    "default_since",
    "disable_account",
    "limit_probe",
    "lock_cursors",
    "pause_account",
    "request_sync",
    "resume_account",
    "set_password",
    "stored_password",
    "probe_connection",
    "update_account",
]

MAIL_SYNC_ACCOUNT = "correspondence.sync_mail_account"
MAX_SINCE_DAYS = 365
DEFAULT_SINCE_DAYS = 30
MAX_PASSWORD = 512
PROBE_SCOPE = "mail_probe:user"
PROBE_LIMITED = "Probaste la conexión muchas veces seguidas. Espera {seconds} s y vuelve a probar."


@dataclass(frozen=True)
class ProviderPreset:
    host: str
    security: str
    help: str


PROVIDERS: dict[str, ProviderPreset] = {
    "hostinger": ProviderPreset(
        "imap.hostinger.com",
        "ssl",
        "Hostinger: usa la dirección completa como usuario y la contraseña del buzón.",
    ),
    "gmail": ProviderPreset(
        "imap.gmail.com",
        "ssl",
        "Gmail: activa la verificación en 2 pasos y crea una contraseña de aplicación en "
        "myaccount.google.com/apppasswords. La contraseña normal no sirve.",
    ),
    "workspace": ProviderPreset(
        "imap.gmail.com",
        "ssl",
        "Google Workspace: igual que Gmail, con contraseña de aplicación. Si no aparece la "
        "opción, el administrador de Workspace la bloqueó.",
    ),
    "other": ProviderPreset(
        "",
        "ssl",
        "Otro servidor: pide a tu proveedor el servidor IMAP. Solo se aceptan TLS (993) o "
        "STARTTLS (143).",
    ),
    "microsoft": ProviderPreset(
        "",
        "",
        "Microsoft 365 y Outlook: no se escribe la contraseña. Guarda la cuenta y pulsa "
        "«Conectar con Microsoft»: allí inicias sesión y apruebas el acceso de solo lectura.",
    ),
}
MICROSOFT_NOT_CONFIGURED = (
    "Microsoft no está configurado en este servidor. Pídelo a quien opera SUNO."
)
MICROSOFT_CONNECT = "Conecta la cuenta con Microsoft antes de reanudarla."


@dataclass(frozen=True)
class AccountData:
    address: str
    provider: str
    host: str
    security: str
    username: str
    mode: str
    since: date
    default_project_id: UUID | None = None
    sent_folder: str = ""
    is_shared: bool = False

    @property
    def is_microsoft(self) -> bool:
        return self.provider == MailProvider.MICROSOFT


@dataclass(frozen=True)
class ConnectionResult:
    ok: bool
    folders: tuple[str, ...] = ()
    sent_folder: str | None = None
    error: str = ""


def default_since(today: date) -> date:
    return today - timedelta(days=DEFAULT_SINCE_DAYS)


def account_errors(data: AccountData, today: date) -> list[str]:
    errors: list[str] = []
    try:
        validate_email(data.address)
    except ValidationError:
        errors.append("Escribe un correo válido.")
    if data.provider not in MailProvider.values:
        errors.append("Elige el proveedor.")
    if not data.is_microsoft:
        errors += _server_errors(data)
    if data.mode not in MailMode.values:
        errors.append("Elige el modo de la cuenta.")
    if data.since > today:
        errors.append("La fecha desde la que se lee no puede ser futura.")
    if data.since < today - timedelta(days=MAX_SINCE_DAYS):
        errors.append(f"Se lee como mucho desde hace {MAX_SINCE_DAYS} días.")
    if len(data.sent_folder) > 300:
        errors.append("El nombre de la carpeta de enviados pasa de 300 caracteres.")
    return errors


def _server_errors(data: AccountData) -> list[str]:
    """Lo que solo tiene una cuenta IMAP."""
    errors: list[str] = []
    if data.security not in PORTS:
        errors.append("Elige TLS (993) o STARTTLS (143).")
    try:
        clean_host(data.host)
    except MailTargetRejected as exc:
        errors.append(str(exc))
    if not data.username.strip() or len(data.username) > 254:
        errors.append("Escribe el usuario (hasta 254 caracteres).")
    if _has_control(data.username) or _has_control(data.host):
        # Un CR, LF o NUL podría inyectar comandos IMAP (revisión de C2).
        errors.append("El usuario y el servidor no pueden llevar caracteres de control.")
    return errors


def _has_control(text: str) -> bool:
    return any(unicodedata.category(char).startswith("C") for char in text)


def _password_errors(password: str) -> list[str]:
    if not password:
        return ["Escribe la contraseña."]
    if len(password) > MAX_PASSWORD:
        return [f"La contraseña pasa de {MAX_PASSWORD} caracteres."]
    return []


def _metadata(account: MailAccount) -> dict[str, Any]:
    """Sin usuario ni contraseña."""
    return {
        "address": account.address,
        "provider": account.provider,
        "host": account.host,
        "mode": account.mode,
        "default_project": str(account.default_project_id) if account.default_project_id else None,
        "since": account.since.isoformat(),
        "status": account.status,
        **({"shared": account.is_shared} if account.is_microsoft else {}),
    }


def _check(ctx: RequestContext) -> None:
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied


def limit_probe(ctx: RequestContext) -> None:
    """Cuenta un intento de "Probar conexión" del usuario (#180), con el limitador de la API
    (`core/ratelimit.py`, ámbito `mail_probe:user`): cada prueba abre una conexión saliente a un
    servidor que eligió quien prueba. Solo cuentan los intentos que conectan."""
    try:
        ratelimit.hit(PROBE_SCOPE, str(ctx.user_id))
    except ratelimit.RateLimited as exc:
        raise CorrespondenceRejected([PROBE_LIMITED.format(seconds=exc.retry_after)]) from exc


def _fields(ctx: RequestContext, data: AccountData) -> dict[str, Any]:
    project_id = data.default_project_id
    if project_id is not None and not scoped_qs(ctx, Project).filter(pk=project_id).exists():
        raise CorrespondenceRejected(["Elige una obra de la organización."])
    common = {
        "address": data.address.strip().lower(),
        "provider": data.provider,
        "mode": data.mode,
        "since": data.since,
        "default_project_id": project_id,
    }
    if data.is_microsoft:
        # Aunque el formulario traiga datos de servidor, aquí no aplican.
        return {
            **common, "host": "", "port": None, "security": "", "username": "", "sent_folder": "",
            "is_shared": data.is_shared,
        }  # fmt: skip
    return {
        **common,
        "host": clean_host(data.host),
        "port": PORTS[data.security],
        "security": data.security,
        "username": data.username.strip(),
        "sent_folder": data.sent_folder.strip(),
        "is_shared": False,
    }


def _validate(ctx: RequestContext, data: AccountData, exclude: UUID | None = None) -> None:
    errors = account_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    taken = scoped_qs(ctx, MailAccount).filter(address=data.address.strip().lower())
    if exclude is not None:
        taken = taken.exclude(pk=exclude)
    if taken.exists():
        raise CorrespondenceRejected(["Esa cuenta ya está vinculada."])


def create_account(ctx: RequestContext, data: AccountData, password: str) -> MailAccount:
    _check(ctx)
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    if data.is_microsoft:
        _require_microsoft()
    else:
        errors = _password_errors(password)
        if errors:
            raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        _validate(ctx, data)
        pk = uuid.uuid4()
        status = MailAccountStatus.PENDING if data.is_microsoft else MailAccountStatus.ACTIVE
        account = scoped_qs(ctx, MailAccount).create(
            id=pk,
            org_id=ctx.org_id,
            secret=b"" if data.is_microsoft else encrypt_secret(pk, password),
            status=str(status),
            created_by_id=ctx.user_id,
            **_fields(ctx, data),
        )
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_CREATED,
            target=f"mail_account:{account.pk}",
            metadata=_metadata(account),
        )
    return account


def _require_microsoft() -> None:
    if load_config() is None:
        raise CorrespondenceRejected([MICROSOFT_NOT_CONFIGURED])


def _locked(ctx: RequestContext, account_id: UUID) -> MailAccount:
    found = scoped_qs(ctx, MailAccount).select_for_update().filter(pk=account_id).first()
    if found is None:
        raise Http404
    return found


UPDATABLE = (
    "address", "provider", "host", "port", "security", "username", "mode", "since",
    "default_project_id", "sent_folder", "is_shared",
)  # fmt: skip
CONNECTION = ("host", "port", "security", "username")
#: Revisión de C2: la contraseña guardada solo vale para el servidor y el usuario con los que
#: se guardó. Si no, un Gestor podría apuntar la cuenta a un servidor suyo y recibirla.
PASSWORD_FOR_NEW_CONNECTION = (  # nosec B105: es un mensaje para el usuario
    "Escribe la contraseña: cambiaste el servidor, la seguridad o el usuario, y la guardada "  # nosec B105
    "solo sirve para los de antes."
)


def connection_changed(account: MailAccount, data: AccountData) -> bool:
    """¿El servidor, el puerto, la seguridad o el usuario de `data` difieren de los guardados?"""
    if account.is_microsoft:
        return True  # sin contraseña de IMAP que reutilizar
    try:
        host = clean_host(data.host)
    except MailTargetRejected:
        return True
    wanted = (host, PORTS.get(data.security), data.security, data.username.strip())
    return wanted != tuple(getattr(account, name) for name in CONNECTION)


def update_account(  # nosec B107: vacía = sin contraseña nueva
    ctx: RequestContext, account_id: UUID, data: AccountData, password: str = ""
) -> MailAccount:
    """Cambiar servidor, seguridad o usuario exige una contraseña nueva (revisión de C2) y limpia
    el error. Los datos y la contraseña cambian en la misma transacción. En Microsoft, cambiar la
    dirección o el tipo de buzón deja la cuenta sin conectar (C3, spec 2.4)."""
    _check(ctx)
    if data.is_microsoft:
        password = ""  # nosec B105: en Microsoft no hay contraseña
    if password:
        if not ingest_configured():
            raise CorrespondenceRejected([NOT_CONFIGURED])
        errors = _password_errors(password)
        if errors:
            raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_cursors(ctx, account_id)
        lock_organization(ctx)
        account = _locked(ctx, account_id)
        _validate(ctx, data, exclude=account.pk)
        values = _fields(ctx, data)
        changed = [name for name in UPDATABLE if getattr(account, name) != values[name]]
        was_microsoft = account.is_microsoft
        new_kind = was_microsoft != data.is_microsoft
        if data.is_microsoft and new_kind:
            _require_microsoft()
        if not data.is_microsoft and any(name in changed for name in CONNECTION) and not password:
            raise CorrespondenceRejected([PASSWORD_FOR_NEW_CONNECTION])
        for name, value in values.items():
            setattr(account, name, value)
        if new_kind or (was_microsoft and {"address", "is_shared"} & set(changed)):
            _forget_connection(ctx, account)
        elif any(name in changed for name in CONNECTION):
            _clear_errors(account)
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_UPDATED,
            target=f"mail_account:{account.pk}",
            metadata={**_metadata(account), "changed": changed},
        )
        if password:
            _apply_password(ctx, account, password)
    return account


def lock_cursors(ctx: RequestContext, account_id: UUID) -> None:
    """Los puntos de lectura, **antes** que la organización y la cuenta: es el orden de la ingesta
    (cursor y luego lo demás, ⚑D6 de C2). Al revés, guardar la cuenta mientras se lee un correo
    sería un interbloqueo."""
    rows = scoped_qs(ctx, MailFolderCursor).filter(account_id=account_id).order_by("pk")
    list(rows.select_for_update().values_list("pk", flat=True))


def _forget_connection(ctx: RequestContext, account: MailAccount) -> None:
    """Otro buzón: ni la credencial ni los puntos de lectura sirven. Microsoft queda sin
    conectar; IMAP, con la contraseña que se guarda en la misma transacción."""
    scoped_qs(ctx, MailFolderCursor).filter(account=account).delete()
    account.secret = b""
    account.ms_tenant_id = account.ms_user_id = account.ms_username = ""
    account.connected_at = None
    account.connected_by_id = None
    _clear_errors(account)
    if account.is_microsoft:
        account.status = str(MailAccountStatus.PENDING)
    elif account.status == MailAccountStatus.PENDING:
        account.status = str(MailAccountStatus.ACTIVE)


def _clear_errors(account: MailAccount) -> None:
    account.last_error = ""
    account.last_error_at = None
    account.error_since = None
    account.failure_count = 0
    account.auth_failure_count = 0
    account.next_sync_at = None
    if account.status == MailAccountStatus.ERROR:
        account.status = str(MailAccountStatus.ACTIVE)


def set_password(ctx: RequestContext, account_id: UUID, password: str) -> MailAccount:
    """Cambia la contraseña. Una cuenta en error o en pausa vuelve a `active` (la nueva
    contraseña es la corrección que se esperaba); una desactivada sigue desactivada."""
    _check(ctx)
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    errors = _password_errors(password)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        account = _locked(ctx, account_id)
        if account.is_microsoft:
            raise CorrespondenceRejected([MICROSOFT_CONNECT])
        _apply_password(ctx, account, password)
    return account


def _apply_password(ctx: RequestContext, account: MailAccount, password: str) -> None:
    """Con la cuenta ya bloqueada, dentro de la transacción de quien llama."""
    before = account.status
    account.secret = encrypt_secret(account.pk, password)
    _clear_errors(account)
    if account.status == MailAccountStatus.PAUSED:
        account.status = str(MailAccountStatus.ACTIVE)
    account.updated_by_id = ctx.user_id
    account.save()
    audit.record(
        ctx,
        action=AuditAction.MAIL_ACCOUNT_CREDENTIAL_CHANGED,
        target=f"mail_account:{account.pk}",
        metadata={"address": account.address, "before": before, "after": account.status},
    )


def _transition(
    ctx: RequestContext, account_id: UUID, allowed: tuple[str, ...], after: str, error: str
) -> MailAccount:
    _check(ctx)
    with transaction.atomic():
        account = _locked(ctx, account_id)
        before = account.status
        if before not in allowed:
            raise CorrespondenceRejected([error])
        if after == MailAccountStatus.ACTIVE and not bytes(account.secret):
            raise CorrespondenceRejected(
                [
                    MICROSOFT_CONNECT
                    if account.is_microsoft
                    else "Escribe la contraseña antes de reanudar la cuenta."
                ]
            )
        account.status = after
        if after == MailAccountStatus.ACTIVE:
            _clear_errors(account)
        if after == MailAccountStatus.DISABLED:
            account.secret = b""
            # Revisión de C3: una conexión con Microsoft que estaba en curso ya no puede
            # reactivarla al volver. Se gasta como si se hubiera usado.
            scoped_qs(ctx, MailOAuthFlow).filter(account=account, used_at__isnull=True).update(
                used_at=timezone.now(), code_verifier=b""
            )
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED,
            target=f"mail_account:{account.pk}",
            metadata={"address": account.address, "before": before, "after": after},
        )
    return account


def pause_account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    return _transition(
        ctx, account_id, ("active", "error"), "paused", "Solo se pausa una cuenta activa."
    )


def resume_account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    return _transition(
        ctx,
        account_id,
        ("paused", "disabled"),
        "active",
        "Solo se reanuda una cuenta en pausa o desactivada.",
    )


def disable_account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    return _transition(
        ctx,
        account_id,
        ("pending", "active", "error", "paused"),
        "disabled",
        "La cuenta ya está desactivada.",
    )


def request_sync(ctx: RequestContext, account_id: UUID) -> bool:
    """Encola la lectura de la cuenta. `False` si ya había una pendiente."""
    _check(ctx)
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    with transaction.atomic():
        account = _locked(ctx, account_id)
        if account.status not in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR):
            raise CorrespondenceRejected(["Reanuda la cuenta antes de sincronizarla."])
        if account.is_microsoft:
            _require_microsoft()
        job_id = queue.enqueue(
            org_id=ctx.org_id,
            job_type=MAIL_SYNC_ACCOUNT,
            payload={"account": str(account.pk)},
            idempotency_key=f"mail-sync:{account.pk}",
            max_attempts=1,
        )
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_SYNC_REQUESTED,
            target=f"mail_account:{account.pk}",
            metadata={"address": account.address, "queued": job_id is not None},
        )
    return job_id is not None


def probe_connection(
    ctx: RequestContext,
    data: AccountData,
    password: str,
    *,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
) -> ConnectionResult:
    """Conecta, inicia sesión y lista las carpetas. No guarda nada (salvo el contador del
    limitador, #180)."""
    _check(ctx)
    errors = account_errors(data, timezone.localdate()) + _password_errors(password)
    if errors:
        return ConnectionResult(ok=False, error=" ".join(errors))
    limit_probe(ctx)
    try:
        target = resolve_target(data.host, PORTS[data.security], data.security, resolver=resolver)
        session = ImapSession.open(
            target,
            data.username.strip(),
            password,
            timeout=float(settings.MAIL_TEST_TIMEOUT_SECONDS),
            connector=connector,
            deadline=time.monotonic() + 3 * float(settings.MAIL_TEST_TIMEOUT_SECONDS),
        )
    except (MailTargetRejected, ImapError) as exc:
        return ConnectionResult(ok=False, error=str(exc))
    try:
        folders = session.folders()
    except ImapError as exc:
        return ConnectionResult(ok=False, error=exc.message)
    finally:
        session.close()
    return ConnectionResult(
        ok=True,
        folders=tuple(sorted(folder.name for folder in folders)),
        sent_folder=pick_sent_folder(folders, data.sent_folder.strip()),
    )


def stored_password(ctx: RequestContext, account: MailAccount, data: AccountData) -> Secret:
    """Para "Probar conexión" de una cuenta guardada. Solo lo usa el servidor, y solo con el
    servidor, la seguridad y el usuario guardados (revisión de C2): con otros, la contraseña
    guardada iría a un servidor que eligió quien prueba."""
    _check(ctx)
    if connection_changed(account, data):
        raise CorrespondenceRejected([PASSWORD_FOR_NEW_CONNECTION])
    try:
        return decrypt_secret(account.pk, account.secret)
    except MailSecretError as exc:
        raise CorrespondenceRejected([str(exc)]) from exc


def account_data(account: MailAccount) -> AccountData:
    return AccountData(
        address=account.address,
        provider=account.provider,
        host=account.host,
        security=account.security,
        username=account.username,
        mode=account.mode,
        since=account.since,
        default_project_id=account.default_project_id,
        sent_folder=account.sent_folder,
        is_shared=account.is_shared,
    )
