"""Mundo de prueba de Microsoft (C3): el de C1 con una cuenta de Microsoft 365 ya conectada y un
`FakeMicrosoft` con su buzón."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from unittest import TestCase

from django.test import override_settings
from django.utils import timezone

from suno.core.models import MailAccount, MailFolderCursor
from suno.correspondence.mail_reader import SyncReport
from suno.correspondence.mail_secrets import encrypt_secret
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import CorrWorld, corr_world
from .mail_factories import make_account, with_mail_settings
from .mail_samples import eml
from .ms_fake import OID, TENANT, FakeMicrosoft, GraphMessage
from .test_ms_config import APP_ID, APP_KEY, ORIGIN

#: Ahora, en las pruebas: el mismo viernes que `TODAY`.
NOW = datetime(2026, 3, 20, 15, 0, tzinfo=UTC)
MARCH = datetime(2026, 3, 17, 15, 0, tzinfo=UTC)


@dataclass
class MicrosoftWorld:
    corr: CorrWorld
    account: MailAccount
    ms: FakeMicrosoft

    def sync(self, **options: Any) -> SyncReport:
        values: dict[str, Any] = {
            "force": True, "now": NOW, "transport": self.ms.transport, **options,
        }  # fmt: skip
        return sync_account(ingest_context(self.corr.org.pk), self.account.pk, **values)

    def reload(self) -> MailAccount:
        return MailAccount.objects.get(pk=self.account.pk)

    def cursor(self, role: str = "inbox") -> MailFolderCursor:
        return MailFolderCursor.objects.get(account=self.account, role=role)


def with_microsoft_settings(case: TestCase, **extra: Any) -> None:
    with_mail_settings(case)
    overrides = override_settings(
        SUNO_MS_CLIENT_ID=APP_ID,
        SUNO_MS_CLIENT_SECRET=APP_KEY,
        SUNO_MS_CLIENT_SECRET_FILE="",
        SUNO_PUBLIC_ORIGIN=ORIGIN,
        **extra,
    )
    overrides.enable()
    case.addCleanup(overrides.disable)


def make_microsoft(
    world: CorrWorld, ms: FakeMicrosoft, *, connected: bool = True, **values: Any
) -> MailAccount:
    fields: dict[str, Any] = {
        "provider": "microsoft", "host": "", "port": None, "security": "", "username": "",
        "password": "", "status": "pending",
    }  # fmt: skip
    if connected:
        fields |= {
            "status": "active", "ms_tenant_id": TENANT, "ms_user_id": OID, "ms_username": ms.upn,
            "connected_at": timezone.now(), "connected_by": world.admin,
        }  # fmt: skip
    account = make_account(world, **{**fields, **values})
    if connected:
        account.secret = encrypt_secret(account.pk, ms.grant())
        account.save(update_fields=["secret"])
    return account


def microsoft_world(name: str = "Constructora", **account: Any) -> MicrosoftWorld:
    corr = corr_world(name)
    ms = FakeMicrosoft()
    if account.get("is_shared"):
        ms.shared.add("obra@constructora.com")
    return MicrosoftWorld(corr=corr, account=make_microsoft(corr, ms, **account), ms=ms)


def message(number: int, received: datetime = MARCH, **values: Any) -> GraphMessage:
    """Un correo de la interventoría con `Message-ID` e id de Graph propios."""
    own = {
        name: values.pop(name)
        for name in ("conversation", "draft", "with_headers", "mime_status", "extra")
        if name in values
    }
    values.setdefault("message_id", f"<{number}@x>")
    values.setdefault("subject", f"Correo {number}")
    own.setdefault("conversation", f"conv-{number}")
    return GraphMessage(id=f"AAk{number}=", raw=eml(**values), received=received, **own)
