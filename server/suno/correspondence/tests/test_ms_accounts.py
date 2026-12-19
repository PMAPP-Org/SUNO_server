"""Correspondencia C3, spec 1.1 y 2.4: las cuentas de Microsoft en los servicios de C2."""

from __future__ import annotations

import unittest
from datetime import timedelta
from typing import Any

from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, MailAccount, MailFolderCursor
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_accounts import (
    AccountData,
    account_data,
    create_account,
    disable_account,
    pause_account,
    request_sync,
    resume_account,
    set_password,
    stored_password,
    update_account,
)

from .factories import TODAY
from .mail_factories import PASSWORD, make_account
from .ms_factories import microsoft_world, with_microsoft_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def data(**values: Any) -> AccountData:
    fields: dict[str, Any] = {
        "address": "Correspondencia@Empresa.com",
        "provider": "microsoft",
        # Lo que el formulario pudo traer de otro proveedor no cuenta.
        "host": "imap.gmail.com",
        "security": "ssl",
        "username": "x",
        "mode": "dedicated",
        "since": TODAY - timedelta(days=30),
    }
    fields.update(values)
    return AccountData(**fields)


@skip_without_db
class MicrosoftAccountTests(TestCase):
    def setUp(self) -> None:
        with_microsoft_settings(self)
        self.w = microsoft_world()
        self.ctx = self.w.corr.ctx()
        for role in ("inbox", "sent"):
            MailFolderCursor.objects.create(
                org=self.w.corr.org, account=self.w.account, role=role, name=role, delta_link="x"
            )

    def test_create_stays_pending_without_a_credential(self) -> None:
        account = create_account(self.ctx, data(is_shared=True), "se-ignora")
        self.assertEqual(
            (account.address, account.status, account.is_shared),
            ("correspondencia@empresa.com", "pending", True),
        )
        self.assertEqual(
            (account.host, account.port, account.security, account.username), ("", None, "", "")
        )
        self.assertEqual(bytes(account.secret), b"")
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CREATED)
        self.assertTrue(event.metadata["shared"])
        for function in (pause_account, resume_account, request_sync):
            with (
                self.subTest(function=function.__name__),
                self.assertRaises(CorrespondenceRejected),
            ):
                function(self.ctx, account.pk)

    def test_without_configuration_it_cannot_be_created(self) -> None:
        with override_settings(SUNO_MS_CLIENT_ID=""):
            with self.assertRaisesMessage(CorrespondenceRejected, "no está configurado"):
                create_account(self.ctx, data(), "")
            with self.assertRaises(CorrespondenceRejected):
                request_sync(self.ctx, self.w.account.pk)
            # Lo demás de C2 sigue igual.
            create_account(self.ctx, data(provider="gmail", host="imap.gmail.com"), PASSWORD)

    def test_another_mode_keeps_the_connection(self) -> None:
        values = account_data(self.w.account)
        changed = AccountData(**{**values.__dict__, "mode": "personal"})
        account = update_account(self.ctx, self.w.account.pk, changed)
        self.assertEqual((account.mode, account.status), ("personal", "active"))
        self.assertTrue(bytes(account.secret))
        self.assertEqual(MailFolderCursor.objects.count(), 2)

    def test_another_mailbox_forgets_the_connection(self) -> None:
        for change in ({"address": "otra@empresa.com"}, {"is_shared": True}):
            with self.subTest(change=change):
                world = microsoft_world(f"Org {next(iter(change))}")
                MailFolderCursor.objects.create(
                    org=world.corr.org, account=world.account, role="inbox", name="inbox"
                )
                values = {**account_data(world.account).__dict__, **change}
                account = update_account(world.corr.ctx(), world.account.pk, AccountData(**values))
                self.assertEqual((account.status, bytes(account.secret)), ("pending", b""))
                self.assertEqual(
                    (account.ms_user_id, account.connected_at, account.connected_by_id),
                    ("", None, None),
                )
                self.assertFalse(MailFolderCursor.objects.filter(account=account).exists())

    def test_from_imap_to_microsoft_and_back(self) -> None:
        imap = make_account(self.w.corr, address="vieja@empresa.com", status="paused")
        cursor = MailFolderCursor.objects.create(
            org=self.w.corr.org, account=imap, role="inbox", name="INBOX", last_uid=9
        )
        account = update_account(self.ctx, imap.pk, data(address=imap.address))
        self.assertEqual((account.status, account.host), ("pending", ""))
        self.assertFalse(MailFolderCursor.objects.filter(pk=cursor.pk).exists())
        back = data(address=imap.address, provider="gmail", username="vieja@empresa.com")
        with self.assertRaises(CorrespondenceRejected):
            update_account(self.ctx, imap.pk, back)
        account = update_account(self.ctx, imap.pk, back, PASSWORD)
        self.assertEqual((account.status, account.host), ("active", "imap.gmail.com"))
        self.assertTrue(bytes(account.secret))

    def test_disable_deletes_the_token_and_resuming_asks_to_connect(self) -> None:
        account = disable_account(self.ctx, self.w.account.pk)
        self.assertEqual((account.status, bytes(account.secret)), ("disabled", b""))
        with self.assertRaisesMessage(CorrespondenceRejected, "Conecta la cuenta"):
            resume_account(self.ctx, account.pk)

    def test_pause_and_resume_keep_the_token(self) -> None:
        pause_account(self.ctx, self.w.account.pk)
        account = resume_account(self.ctx, self.w.account.pk)
        self.assertEqual(account.status, "active")

    def test_there_is_no_password(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            set_password(self.ctx, self.w.account.pk, PASSWORD)
        with self.assertRaises(CorrespondenceRejected):
            # Ni siquiera apuntando la cuenta a un servidor IMAP sale el token.
            stored_password(self.ctx, self.w.account, data(provider="other", host="imap.x.com"))
        self.assertTrue(MailAccount.objects.get(pk=self.w.account.pk).secret)
