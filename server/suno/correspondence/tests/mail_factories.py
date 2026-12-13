"""Mundo de prueba de la ingesta de correo (C2). Las pruebas sí pueden usar `Model.objects`."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import date
from typing import Any
from unittest import TestCase, mock

from cryptography.fernet import Fernet
from django.test import override_settings

from suno.core.models import MailAccount, MailMessage
from suno.correspondence.mail_secrets import encrypt_secret

from .factories import TODAY, CorrWorld, corr_world
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver

#: Dos llaves fijas: la primera cifra (como `SUNO_MAIL_SECRET_KEYS="nueva,vieja"`).
KEY = Fernet.generate_key().decode()
OLD_KEY = Fernet.generate_key().decode()
PASSWORD = "clave-de-aplicacion"
SINCE = date(2026, 3, 1)


@dataclass
class MailWorld:
    corr: CorrWorld
    account: MailAccount
    mailbox: FakeMailbox
    network: FakeNetwork

    def ctx(self, user: Any = None) -> Any:
        return self.corr.ctx(user)

    def run_kwargs(self) -> dict[str, Any]:
        return {"connector": self.network.connector, "resolver": public_resolver()}


def with_mail_settings(case: TestCase, **extra: Any) -> None:
    """Llave, almacén local en un directorio temporal y `hoy` fijo para una prueba."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    overrides = override_settings(
        SUNO_MAIL_SECRET_KEYS=KEY,
        SUNO_MAIL_SECRET_KEYS_FILE="",
        SUNO_MAIL_HOST_ALLOWLIST="",
        STORAGE_BACKEND="localfs",
        STORAGE_LOCAL_ROOT=folder.name,
        **extra,
    )
    overrides.enable()
    case.addCleanup(overrides.disable)
    patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
    patcher.start()
    case.addCleanup(patcher.stop)


def make_account(world: CorrWorld, **values: Any) -> MailAccount:
    fields: dict[str, Any] = {
        "org": world.org,
        "address": "obra@constructora.com",
        "provider": "hostinger",
        "host": "imap.hostinger.com",
        "port": 993,
        "security": "ssl",
        "username": "obra@constructora.com",
        "mode": "dedicated",
        "since": SINCE,
        "created_by": world.admin,
    }
    fields.update(values)
    password = fields.pop("password", PASSWORD)
    account = MailAccount.objects.create(**fields)
    if password:
        account.secret = encrypt_secret(account.pk, password)
        account.save(update_fields=["secret"])
    return account


def mail_world(name: str = "Constructora", **account: Any) -> MailWorld:
    corr = corr_world(name)
    created = make_account(corr, **account)
    mailbox = FakeMailbox(username=created.username)
    return MailWorld(corr=corr, account=created, mailbox=mailbox, network=FakeNetwork(mailbox))


def inbox_message(world: CorrWorld, account: MailAccount, **values: Any) -> MailMessage:
    """Un correo en la bandeja (sin bytes: para pruebas de vistas, permisos y reglas)."""
    from django.utils import timezone

    fields: dict[str, Any] = {
        "org": world.org,
        "account": account,
        "folder_role": "inbox",
        "uid": MailMessage.objects.filter(account=account).count() + 1,
        "uidvalidity": 1,
        "from_address": "ana@interventoria.com",
        "subject": "Solicitud de información",
        "outcome": "inbox",
        "reason": "none",
        "received_at": timezone.now(),
    }
    fields.update(values)
    return MailMessage.objects.create(**fields)


__all__ = [
    "KEY",
    "OLD_KEY",
    "PASSWORD",
    "SINCE",
    "TODAY",
    "MailWorld",
    "inbox_message",
    "mail_world",
    "make_account",
    "with_mail_settings",
]
