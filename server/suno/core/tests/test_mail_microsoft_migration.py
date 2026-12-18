"""La migración 0037 (correspondencia C3) se deshace y se vuelve a aplicar **con filas de
Microsoft**: los correos quedan, la cuenta queda desactivada y sin token."""

from __future__ import annotations

import unittest

from django.db import connection
from django.utils import timezone

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, columns, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0036_mail_ingest")]
AFTER = [("core", "0037_mail_microsoft")]


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class MailMicrosoftMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0037"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_up_down_and_up_again_with_microsoft_rows(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        user = old.get_model("core", "AppUser").objects.create(
            username="admin", password="x", org=org
        )
        now = timezone.now()
        imap = old.get_model("core", "MailAccount").objects.create(
            org=org, address="obra@constructora.com", provider="gmail", host="imap.gmail.com",
            username="obra@constructora.com", mode="dedicated", since="2026-03-01", secret=b"x",
            created_by=user,
        )  # fmt: skip
        values = {"folder_role": "inbox", "outcome": "inbox", "reason": "none", "received_at": now}
        old.get_model("core", "MailMessage").objects.create(
            org=org, account=imap, uid=7, uidvalidity=3, folder_name="INBOX", **values
        )

        new = migrate_to(AFTER)
        self.assertIn("mail_oauth_flow", tables())
        accounts = new.get_model("core", "MailAccount").objects
        microsoft = accounts.create(
            org_id=org.pk, address="correo@empresa.com", provider="microsoft", port=None,
            security="", mode="dedicated", since="2026-03-01", secret=b"token", is_shared=True,
            ms_tenant_id="t", ms_user_id="u", ms_username="ana@empresa.com", connected_at=now,
            connected_by_id=user.pk, created_by_id=user.pk,
        )  # fmt: skip
        pending = accounts.create(
            org_id=org.pk, address="nueva@empresa.com", provider="microsoft", port=None,
            security="", mode="dedicated", since="2026-03-01", status="pending",
            created_by_id=user.pk,
        )  # fmt: skip
        for number in (1, 2):
            new.get_model("core", "MailMessage").objects.create(
                org_id=org.pk, account_id=microsoft.pk, external_id=f"AAk{number}",
                conversation_id="c", folder_name="inbox", message_id=f"<{number}@x>", **values,
            )  # fmt: skip
        new.get_model("core", "MailFolderCursor").objects.create(
            org_id=org.pk, account_id=microsoft.pk, role="inbox", name="inbox", delta_link="x"
        )

        back = migrate_to(BEFORE)
        self.assertNotIn("mail_oauth_flow", tables())
        self.assertNotIn("external_id", columns("mail_message"))
        for pk in (microsoft.pk, pending.pk):
            account = back.get_model("core", "MailAccount").objects.get(pk=pk)
            self.assertEqual(
                (account.provider, account.status, bytes(account.secret), account.username),
                ("other", "disabled", b"", account.address),
            )
        messages = back.get_model("core", "MailMessage").objects
        self.assertEqual(
            sorted(messages.filter(account_id=microsoft.pk).values_list("uid", flat=True)), [1, 2]
        )
        kept = messages.get(account_id=imap.pk)
        self.assertEqual((kept.uid, kept.uidvalidity, kept.folder_name), (7, 3, "INBOX"))
        self.assertFalse(
            back.get_model("core", "MailFolderCursor")
            .objects.filter(account_id=microsoft.pk)
            .exists()
        )
        untouched = back.get_model("core", "MailAccount").objects.get(pk=imap.pk)
        self.assertEqual((untouched.status, bytes(untouched.secret)), ("active", b"x"))

        again = migrate_to(AFTER)
        self.assertEqual(again.get_model("core", "MailMessage").objects.count(), 3)
        # La versión anterior inserta sin conocer las columnas nuevas (despliegue y rollback).
        old_message = back.get_model("core", "MailMessage")
        old_message.objects.create(
            org_id=org.pk, account_id=imap.pk, uid=8, uidvalidity=3, folder_name="INBOX", **values
        )
        old_account = back.get_model("core", "MailAccount")
        old_account.objects.create(
            org_id=org.pk, address="tercera@constructora.com", provider="gmail",
            host="imap.gmail.com", username="tercera@constructora.com", mode="dedicated",
            since="2026-03-01", created_by_id=user.pk,
        )  # fmt: skip
