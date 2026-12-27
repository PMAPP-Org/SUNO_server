"""Correspondencia C2: el periódico `correspondence.sync_mail`, "Sincronizar ahora" por la cola,
la rotación de llaves y los datos de demo."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import uuid
from datetime import date, timedelta
from typing import Any

from django.core.management import call_command
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Job, MailAccount, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.imap import ImapSession
from suno.correspondence.mail_accounts import MAIL_SYNC_ACCOUNT, request_sync
from suno.correspondence.mail_secrets import decrypt_secret
from suno.jobs import periodic
from suno.jobs.queue import JobRecord
from suno.jobs.registry import handler_for

from .imap_fake import public_resolver
from .mail_factories import KEY, OLD_KEY, PASSWORD, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class RegistryTests(unittest.TestCase):
    def test_the_periodic_and_the_one_off_are_registered(self) -> None:
        self.assertIn(periodic.MAIL_SYNC, {p.type for p in periodic.PERIODIC_JOBS})
        self.assertEqual(periodic.ONE_OFF_JOBS, (MAIL_SYNC_ACCOUNT,))
        self.assertIsNone(periodic.periodic_for(MAIL_SYNC_ACCOUNT))
        self.assertIsNotNone(handler_for(periodic.MAIL_SYNC))
        self.assertIsNotNone(handler_for(MAIL_SYNC_ACCOUNT))


@skip_without_db
class HandlerTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))
        # El handler usa la red de producción: el resolvedor y la conexión se cambian por los
        # falsos (la sesión es la real, sobre el servidor en memoria).
        real = ImapSession.open
        network = self.w.network

        def open_fake(target: Any, username: str, password: str, **_: Any) -> ImapSession:
            return real(target, username, password, timeout=5, connector=network.connector)

        for patcher in (
            mock.patch.object(ImapSession, "open", side_effect=open_fake),
            mock.patch("suno.correspondence.mail_net.socket.getaddrinfo", public_resolver()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, job_type: str, payload: dict[str, str] | None = None) -> JobRecord:
        return JobRecord(
            id=uuid.uuid4(), org_id=self.w.corr.org.pk, type=job_type, payload=payload or {},
            attempts=1, max_attempts=1,
        )  # fmt: skip

    def test_the_periodic_reads_the_organization(self) -> None:
        handler = handler_for(periodic.MAIL_SYNC)
        assert handler is not None
        output = handler(self.record(periodic.MAIL_SYNC))
        self.assertEqual(dict(output or {}), {"accounts": 1, "ok": 1, "inbox": 1})
        self.assertEqual(MailMessage.objects.count(), 1)

    def test_sync_now_reads_one_account_even_if_it_is_waiting(self) -> None:
        later = self.w.account.created_at + timedelta(days=1)
        MailAccount.objects.filter(pk=self.w.account.pk).update(next_sync_at=later)
        request_sync(self.w.ctx(), self.w.account.pk)
        job = Job.objects.get(type=MAIL_SYNC_ACCOUNT)
        handler = handler_for(MAIL_SYNC_ACCOUNT)
        assert handler is not None
        output = handler(self.record(MAIL_SYNC_ACCOUNT, job.payload))
        self.assertEqual(dict(output or {}), {"status": "ok", "inbox": 1, "partial": False})

    def test_an_account_of_another_organization_is_not_found(self) -> None:
        other = mail_world("Ajena")
        handler = handler_for(MAIL_SYNC_ACCOUNT)
        assert handler is not None
        output = handler(self.record(MAIL_SYNC_ACCOUNT, {"account": str(other.account.pk)}))
        self.assertEqual(dict(output or {}), {"status": "not_found"})
        self.assertEqual(
            dict(handler(self.record(MAIL_SYNC_ACCOUNT, {"account": "x"})) or {}),
            {"status": "not_found"},
        )


@skip_without_db
class RotateTests(TestCase):
    def test_rotate_re_encrypts_with_the_first_key(self) -> None:
        with_mail_settings(self)
        with override_settings(SUNO_MAIL_SECRET_KEYS=OLD_KEY):
            world = mail_world()
            old = bytes(MailAccount.objects.get(pk=world.account.pk).secret)
        with override_settings(SUNO_MAIL_SECRET_KEYS=f"{KEY},{OLD_KEY}"):
            out = io.StringIO()
            call_command("rotate_mail_secrets", stdout=out)
            self.assertIn("cifradas de nuevo: 1", out.getvalue())
        account = MailAccount.objects.get(pk=world.account.pk)
        self.assertNotEqual(bytes(account.secret), old)
        with override_settings(SUNO_MAIL_SECRET_KEYS=KEY):
            self.assertEqual(decrypt_secret(account.pk, account.secret), PASSWORD)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_KEYS_ROTATED)
        self.assertEqual(event.metadata, {"rotated": 1, "undecryptable": 0})

    def test_a_secret_no_key_decrypts_is_counted_and_left(self) -> None:
        with_mail_settings(self)
        world = mail_world()
        MailAccount.objects.filter(pk=world.account.pk).update(secret=b"basura")
        out = io.StringIO()
        call_command("rotate_mail_secrets", stdout=out)
        self.assertIn("Sin descifrar: 1", out.getvalue())
        self.assertEqual(bytes(MailAccount.objects.get(pk=world.account.pk).secret), b"basura")
