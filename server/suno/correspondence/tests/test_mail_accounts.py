"""Correspondencia C2, spec 1.1, 4.1 y 6.1: servicios de cuentas de correo."""

from __future__ import annotations

import json
import unittest
from datetime import timedelta
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Job, MailAccount
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_accounts import (
    MAIL_SYNC_ACCOUNT,
    AccountData,
    create_account,
    disable_account,
    pause_account,
    probe_connection,
    request_sync,
    resume_account,
    set_password,
    stored_password,
    update_account,
)
from suno.correspondence.mail_secrets import decrypt_secret

from .factories import TODAY, corr_world
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

SECRET = "Clave-Secreta-123"  # gitleaks:allow (fixture; ver .gitleaksignore)


def account_data(**values: Any) -> AccountData:
    fields: dict[str, Any] = {
        "address": "Obra@Constructora.com",
        "provider": "hostinger",
        "host": "IMAP.hostinger.com",
        "security": "ssl",
        "username": "obra@constructora.com",
        "mode": "dedicated",
        "since": TODAY - timedelta(days=30),
    }
    fields.update(values)
    return AccountData(**fields)


@skip_without_db
class AccountServiceTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.c = corr_world()
        self.ctx = self.c.ctx()

    def test_create_encrypts_and_never_audits_the_password(self) -> None:
        account = create_account(
            self.ctx, account_data(default_project_id=self.c.project.pk), SECRET
        )
        self.assertEqual(
            (account.address, account.host, account.port),
            ("obra@constructora.com", "imap.hostinger.com", 993),
        )
        self.assertNotIn(SECRET.encode(), bytes(account.secret))
        self.assertEqual(decrypt_secret(account.pk, account.secret), SECRET)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CREATED)
        dumped = json.dumps(event.metadata)
        self.assertNotIn(SECRET, dumped)
        self.assertNotIn("username", event.metadata)
        with self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(), SECRET)  # ya vinculada

    def test_validation(self) -> None:
        cases = [
            account_data(host="10.0.0.1"),
            account_data(since=TODAY + timedelta(days=1)),
            account_data(since=TODAY - timedelta(days=366)),
            account_data(security="none"),
            account_data(mode="otro"),
            account_data(address="no-es-correo"),
        ]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(CorrespondenceRejected):
                create_account(self.ctx, data, SECRET)
        with self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(), "")
        with self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(default_project_id=self.c.org.pk), SECRET)

    def test_control_characters_in_user_or_server_are_rejected(self) -> None:
        """Regresión (revisión de C2): un CR/LF o NUL en el usuario o el servidor."""
        from suno.correspondence.mail_accounts import account_errors

        for change in (
            {"username": "obra@constructora.com\r\nA1 LOGOUT"},
            {"username": "obra\x00"},
            {"host": "imap.hostinger.com\r\n"},
        ):
            with self.subTest(change=change):
                self.assertTrue(account_errors(account_data(**change), TODAY))
                with self.assertRaises(CorrespondenceRejected):
                    create_account(self.ctx, account_data(**change), SECRET)

    def test_only_the_organization_manager(self) -> None:
        for user in (self.c.contributor, self.c.viewer):
            with self.subTest(user=user.username), self.assertRaises(PermissionDenied):
                create_account(self.c.ctx(user), account_data(), SECRET)

    def test_without_a_key(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS=""), self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(), SECRET)

    def test_update_without_connection_changes_keeps_the_password(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        updated = update_account(self.ctx, account.pk, account_data(mode="personal"))
        self.assertEqual(updated.mode, "personal")
        self.assertEqual(decrypt_secret(account.pk, updated.secret), SECRET)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_UPDATED)
        self.assertEqual(event.metadata["changed"], ["mode"])

    def test_a_new_connection_needs_a_new_password(self) -> None:
        """Regresión (revisión de C2, crítico): cambiar el servidor o el usuario sin escribir la
        contraseña dejaba la guardada lista para salir hacia el servidor nuevo."""
        account = create_account(self.ctx, account_data(), SECRET)
        MailAccount.objects.filter(pk=account.pk).update(
            status="error", last_error="x", failure_count=3
        )
        for change in (
            {"host": "mail.atacante.com"},
            {"username": "otro@constructora.com"},
            {"security": "starttls"},
        ):
            with self.subTest(change=change), self.assertRaises(CorrespondenceRejected):
                update_account(self.ctx, account.pk, account_data(**change))
        unchanged = MailAccount.objects.get(pk=account.pk)
        self.assertEqual((unchanged.host, unchanged.status), ("imap.hostinger.com", "error"))
        updated = update_account(
            self.ctx, account.pk, account_data(host="mail.constructora.com"), "Otra-Clave"
        )
        self.assertEqual(
            (updated.host, updated.status, updated.failure_count),
            ("mail.constructora.com", "active", 0),
        )
        self.assertEqual(decrypt_secret(account.pk, updated.secret), "Otra-Clave")
        self.assertEqual(
            AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_CREDENTIAL_CHANGED).count(),
            1,
        )

    def test_the_stored_password_only_for_the_stored_connection(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        self.assertEqual(stored_password(self.ctx, account, account_data()), SECRET)
        with self.assertRaises(CorrespondenceRejected):
            stored_password(self.ctx, account, account_data(host="mail.atacante.com"))
        with self.assertRaises(CorrespondenceRejected):
            stored_password(self.ctx, account, account_data(username="otro"))

    def test_change_password_reactivates_a_paused_account(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        MailAccount.objects.filter(pk=account.pk).update(status="paused", auth_failure_count=3)
        changed = set_password(self.ctx, account.pk, "Nueva-Clave")
        self.assertEqual((changed.status, changed.auth_failure_count), ("active", 0))
        self.assertEqual(decrypt_secret(account.pk, changed.secret), "Nueva-Clave")
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CREDENTIAL_CHANGED)
        self.assertNotIn("Nueva-Clave", json.dumps(event.metadata))

    def test_pause_resume_disable(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        self.assertEqual(pause_account(self.ctx, account.pk).status, "paused")
        with self.assertRaises(CorrespondenceRejected):
            pause_account(self.ctx, account.pk)
        self.assertEqual(resume_account(self.ctx, account.pk).status, "active")
        disabled = disable_account(self.ctx, account.pk)
        self.assertEqual((disabled.status, bytes(disabled.secret)), ("disabled", b""))
        with self.assertRaises(CorrespondenceRejected):
            resume_account(self.ctx, account.pk)  # sin contraseña
        set_password(self.ctx, account.pk, SECRET)
        self.assertEqual(resume_account(self.ctx, account.pk).status, "active")
        actions = list(
            AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED)
            .order_by("created_at")
            .values_list("metadata__after", flat=True)
        )
        self.assertEqual(actions, ["paused", "active", "disabled", "active"])

    def test_sync_now_enqueues_one_job(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        self.assertTrue(request_sync(self.ctx, account.pk))
        self.assertFalse(request_sync(self.ctx, account.pk))
        job = Job.objects.get(type=MAIL_SYNC_ACCOUNT)
        self.assertEqual((job.org_id, job.payload), (self.c.org.pk, {"account": str(account.pk)}))
        pause_account(self.ctx, account.pk)
        with self.assertRaises(CorrespondenceRejected):
            request_sync(self.ctx, account.pk)

    def test_probe_lists_the_folders_without_saving(self) -> None:
        mailbox = FakeMailbox(username="obra@constructora.com", password=SECRET)
        mailbox.folder("Elementos enviados", flags=("\\Sent",))
        network = FakeNetwork(mailbox)
        found = probe_connection(
            self.ctx,
            account_data(),
            SECRET,
            connector=network.connector,
            resolver=public_resolver(),
        )
        self.assertTrue(found.ok)
        self.assertEqual(
            (found.folders, found.sent_folder),
            (("Elementos enviados", "INBOX"), "Elementos enviados"),
        )
        bad = probe_connection(
            self.ctx,
            account_data(),
            "mala",
            connector=network.connector,
            resolver=public_resolver(),
        )
        self.assertFalse(bad.ok)
        self.assertNotIn("mala", bad.error)
        self.assertFalse(MailAccount.objects.exists())
        private = probe_connection(
            self.ctx, account_data(), SECRET, connector=network.connector,
            resolver=lambda host, port, **_: [(2, 1, 6, "", ("192.168.0.10", port))],
        )  # fmt: skip
        self.assertIn("dirección interna", private.error)

    @override_settings(RATE_LIMITS={"mail_probe:user": (2, 300)})
    def test_probe_has_a_limit_per_user(self) -> None:
        """#180: "Probar conexión" tenía frecuencia libre. Solo cuentan los intentos que
        conectan, y el límite es de cada usuario."""
        network = FakeNetwork(FakeMailbox(username="obra@constructora.com", password=SECRET))

        def probe(ctx: Any, password: str = SECRET) -> Any:
            return probe_connection(
                ctx, account_data(), password, connector=network.connector,
                resolver=public_resolver(),
            )  # fmt: skip

        for _ in range(3):
            self.assertFalse(probe(self.ctx, password="").ok)  # sin contraseña: no conecta
        self.assertTrue(probe(self.ctx).ok)
        self.assertFalse(probe(self.ctx, password="mala").ok)
        with self.assertRaises(CorrespondenceRejected) as caught:
            probe(self.ctx)
        self.assertIn("Espera", caught.exception.errors[0])
        self.assertTrue(probe(corr_world("Otra").ctx()).ok)

    def test_another_organization_is_a_404(self) -> None:
        from django.http import Http404

        account = create_account(self.ctx, account_data(), SECRET)
        stranger = corr_world("Ajena").ctx()
        for function in (pause_account, resume_account, disable_account, request_sync):
            with self.subTest(function=function.__name__), self.assertRaises(Http404):
                function(stranger, account.pk)
        with self.assertRaises(Http404):
            update_account(stranger, account.pk, account_data())
        with self.assertRaises(Http404):
            set_password(stranger, account.pk, "x")
