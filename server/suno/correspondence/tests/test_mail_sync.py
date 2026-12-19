"""Correspondencia C2, spec 2 y 7 "Sincronización": cursor, UIDVALIDITY, lote, deduplicación,
PEEK, correos grandes, errores con espera creciente y pausa, carpeta de enviados, arriendo."""

from __future__ import annotations

import logging
import random
import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from suno.core.models import (
    Blob,
    Communication,
    MailAccount,
    MailFolderCursor,
    MailMessage,
    Project,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.mail_ingest import already_seen
from suno.correspondence.mail_sync import (
    SyncReport,
    ingest_context,
    pick_sent_folder,
    sync_account,
    sync_organization,
)
from suno.correspondence.queries import duplicate_message

from .factories import data, register
from .mail_factories import PASSWORD, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)


class SentFolderTests(unittest.TestCase):
    def test_special_use_then_chosen_then_known_names(self) -> None:
        from suno.correspondence.imap import Folder

        sent = Folder("Elementos enviados", frozenset({"\\sent"}))
        mine = Folder("Mis enviados", frozenset())
        known = Folder("Sent", frozenset())
        hidden = Folder("[Gmail]", frozenset({"\\noselect", "\\sent"}))
        self.assertEqual(
            pick_sent_folder([mine, sent, known], "Mis enviados"), "Elementos enviados"
        )
        self.assertEqual(pick_sent_folder([mine, known], "Mis enviados"), "Mis enviados")
        self.assertEqual(pick_sent_folder([mine, known], ""), "Sent")
        self.assertIsNone(pick_sent_folder([mine, hidden], "No existe"))


@skip_without_db
class SyncTestCase(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.inbox = self.w.mailbox.folders["INBOX"]
        self.inbox.uidvalidity = 10

    def run_sync(self, **kwargs: Any) -> SyncReport:
        ctx = ingest_context(self.w.corr.org.pk)
        options = {"force": True, **self.w.run_kwargs(), **kwargs}
        return sync_account(ctx, self.w.account.pk, **options)

    def cursor(self, role: str = "inbox") -> MailFolderCursor:
        return MailFolderCursor.objects.get(account=self.w.account, role=role)

    def account(self) -> MailAccount:
        return MailAccount.objects.get(pk=self.w.account.pk)


class CursorTests(SyncTestCase):
    def test_reads_new_mail_once_and_advances_the_cursor(self) -> None:
        self.inbox.add(1, eml(message_id="<viejo@x>"), date(2026, 2, 1))  # antes de `since`
        self.inbox.add(2, eml(message_id="<a@x>"), MARCH)
        self.inbox.add(3, eml(message_id="<b@x>", subject="Otra"), MARCH)
        report = self.run_sync()
        self.assertEqual((report.status, report.counts), ("ok", {"inbox": 2}))
        self.assertEqual((self.cursor().uidvalidity, self.cursor().last_uid), (10, 3))
        message = MailMessage.objects.get(message_id="<a@x>")
        self.assertEqual(
            (message.outcome, message.reason, message.folder_role), ("inbox", "none", "inbox")
        )
        self.assertEqual([row[0] for row in message.files], ["original", "attachment"])
        self.assertTrue(Blob.objects.filter(pk=message.blob_id).exists())
        self.assertIn("Solicitamos", message.body)
        account = self.account()
        self.assertEqual(account.status, "active")
        self.assertIsNotNone(account.last_sync_at)
        commands = len(self.w.mailbox.commands)
        self.assertEqual(self.run_sync().counts, {})
        # Sin correo nuevo (UIDNEXT) ni siquiera se busca.
        self.assertFalse(any("SEARCH" in c for c in self.w.mailbox.commands[commands:]))
        self.assertEqual(MailMessage.objects.count(), 2)

    def test_uidvalidity_change_rereads_from_since_without_repeating(self) -> None:
        raw = eml(message_id="<a@x>")
        self.inbox.add(1, raw, MARCH)
        self.run_sync()
        self.inbox.uidvalidity = 11
        self.inbox.messages.clear()
        self.inbox.add(1, raw, MARCH)
        self.inbox.add(2, eml(message_id="<nuevo@x>"), MARCH)
        report = self.run_sync()
        self.assertEqual(report.counts, {"duplicate": 1, "inbox": 1})
        self.assertEqual((self.cursor().uidvalidity, self.cursor().last_uid), (11, 2))
        self.assertEqual(MailMessage.objects.count(), 2)

    @override_settings(MAIL_SYNC_BATCH=2)
    def test_at_most_a_batch_per_folder_and_run(self) -> None:
        for uid in (1, 2, 3):
            self.inbox.add(uid, eml(message_id=f"<{uid}@x>"), MARCH)
        first = self.run_sync()
        self.assertTrue(first.partial)
        self.assertEqual((first.counts, self.cursor().last_uid), ({"inbox": 2}, 2))
        second = self.run_sync()
        self.assertEqual(
            (second.counts, second.partial, self.cursor().last_uid), ({"inbox": 1}, False, 3)
        )

    def test_a_time_budget_leaves_the_rest_for_the_next_run(self) -> None:
        for uid in (1, 2):
            self.inbox.add(uid, eml(message_id=f"<{uid}@x>"), MARCH)
        ticks = iter([0.0, 0.0, 10_000.0, 10_000.0])
        report = self.run_sync(clock=lambda: next(ticks))
        self.assertTrue(report.partial)
        self.assertEqual(self.cursor().last_uid, 1)

    def test_never_marks_as_read(self) -> None:
        self.inbox.add(1, eml(), MARCH)
        self.run_sync()
        self.assertEqual(self.inbox.messages[1].flags, set())
        fetches = [c for c in self.w.mailbox.commands if "FETCH" in c]
        self.assertTrue(fetches and all("PEEK" in c for c in fetches))
        self.assertTrue(any(c.startswith("EXAMINE") for c in self.w.mailbox.commands))


class DedupTests(SyncTestCase):
    def test_same_message_id_in_two_folders_is_read_once(self) -> None:
        self.inbox.add(1, eml(message_id="<a@x>"), MARCH)
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(1, eml(message_id="<a@x>"), MARCH)
        report = self.run_sync()
        self.assertEqual(report.counts, {"inbox": 1, "duplicate": 1})
        self.assertEqual((self.cursor("sent").name, self.cursor("sent").last_uid), ("Enviados", 1))

    def test_same_bytes_without_message_id(self) -> None:
        raw = eml(message_id="")
        self.inbox.add(1, raw, MARCH)
        self.inbox.add(2, raw, MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1, "duplicate": 1})

    def test_already_filed_by_hand_in_c1(self) -> None:
        ctx = self.w.ctx()
        token = files.sign_upload(ctx, self.w.corr.project, message_id="<a@x>")
        register(self.w.corr, data(self.w.corr), token=token)
        self.inbox.add(1, eml(message_id="<a@x>"), MARCH)
        report = self.run_sync()
        self.assertEqual(report.counts, {"duplicate": 1})
        self.assertFalse(MailMessage.objects.exists())
        self.assertEqual(self.cursor().last_uid, 1)
        # No se descargó el cuerpo: se decidió con las cabeceras.
        self.assertFalse(any("BODY.PEEK[]" in c for c in self.w.mailbox.commands))

    def test_a_reused_message_id_is_counted_and_logged(self) -> None:
        """#182: un remitente mal configurado repite el `Message-ID` en otro correo. No se guarda
        (la deduplicación por `Message-ID` sigue, ADR-0045), pero ya no pasa por repetido: se
        cuenta aparte y queda en el registro, sin el contenido."""
        self.inbox.add(1, eml(message_id="<fijo@x>"), MARCH)
        self.inbox.add(
            2,
            eml(
                message_id="<fijo@x>", subject="Acta de vecindad",
                date_header="Wed, 18 Mar 2026 09:00:00 -0500",
            ),
            MARCH,
        )  # fmt: skip
        with self.assertLogs("suno.correspondence.mail_ingest", "WARNING") as logs:
            report = self.run_sync()
        self.assertEqual(report.counts, {"inbox": 1, "reused_id": 1})
        self.assertEqual(MailMessage.objects.get().subject, "Solicitud de información")
        self.assertEqual(self.cursor().last_uid, 2)
        self.assertIn("repite el Message-ID", logs.output[0])
        self.assertNotIn("Acta", logs.output[0])

    def test_the_same_mail_with_other_transport_headers_is_a_duplicate(self) -> None:
        """#182: la copia del mismo correo (otra cuenta, otra ruta) cambia de bytes pero no de
        remitente, asunto ni fecha: sigue siendo un repetido, sin aviso."""
        raw = eml(message_id="<a@x>")
        self.inbox.add(1, raw, MARCH)
        self.inbox.add(2, b"Received: from mx2.constructora.com\r\n" + raw, MARCH)
        with self.assertNoLogs("suno.correspondence.mail_ingest", "WARNING"):
            report = self.run_sync()
        self.assertEqual(report.counts, {"inbox": 1, "duplicate": 1})

    def test_a_long_non_ascii_message_id_filed_by_hand(self) -> None:
        """#185: un `Message-ID` de 998 caracteres no ASCII que no se comprimen pasaba el
        límite de una fila del índice de `communication` (2704 bytes) y radicarlo fallaba. Ahora
        se radica, se reconoce como repetido y se encuentra por su MD5."""
        rng = random.Random(185)  # noqa: S311 — datos de prueba, no secretos
        long_id = "<" + "".join(chr(rng.randrange(0x20000, 0x2A6DF)) for _ in range(990)) + "@x>"
        self.assertGreater(len(long_id.encode()), 2704)
        ctx = self.w.ctx()
        token = files.sign_upload(ctx, self.w.corr.project, message_id=long_id)
        communication = register(self.w.corr, data(self.w.corr), token=token)
        self.assertEqual(Communication.objects.get(pk=communication.pk).message_id, long_id)
        found = duplicate_message(ctx, long_id, Project.objects.filter(pk=self.w.corr.project.pk))
        self.assertEqual(found, communication)
        self.assertTrue(already_seen(ctx, self.w.account, long_id, ""))
        self.assertFalse(already_seen(ctx, self.w.account, long_id[:-3] + "@y>", ""))


class SizeAndContentTests(SyncTestCase):
    def test_too_large_keeps_only_the_headers(self) -> None:
        self.inbox.add(1, eml(), MARCH, size=26 * 1024 * 1024)
        self.assertEqual(self.run_sync().counts, {"too_large": 1})
        message = MailMessage.objects.get()
        self.assertEqual(
            (message.outcome, message.sha256, message.blob_id), ("too_large", "", None)
        )
        self.assertEqual(message.subject, "Solicitud de información")
        self.assertFalse(any("BODY.PEEK[]" in c for c in self.w.mailbox.commands))

    def test_unreadable_goes_to_the_inbox_and_keeps_the_eml(self) -> None:
        self.inbox.add(1, b"Subject: sin remitente\r\nMessage-ID: <r@x>\r\n\r\nhola\r\n", MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual((message.reason, message.outcome), ("unreadable", "inbox"))
        self.assertIn("No se pudo leer", message.note)
        self.assertIsNotNone(message.blob_id)

    def test_an_unexpected_error_quarantines_the_message_and_the_account_goes_on(self) -> None:
        self.inbox.add(1, eml(message_id="<a@x>"), MARCH)
        self.inbox.add(2, eml(message_id="<b@x>"), MARCH)
        real = __import__(
            "suno.correspondence.mail_sync", fromlist=["ingest_message"]
        ).ingest_message
        calls: list[int] = []

        def flaky(*args: Any, **kwargs: Any) -> Any:
            calls.append(args[5])
            if args[5] == 1:
                raise RuntimeError("fallo inesperado")
            return real(*args, **kwargs)

        with mock.patch("suno.correspondence.mail_sync.ingest_message", side_effect=flaky):
            report = self.run_sync()
        self.assertEqual(report.counts, {"unreadable": 1, "inbox": 1})
        quarantined = MailMessage.objects.get(uid=1)
        self.assertEqual((quarantined.reason, quarantined.blob_id), ("unreadable", None))
        self.assertEqual((self.cursor().last_uid, self.account().status), (2, "active"))


class PersonalModeTests(SyncTestCase):
    def test_strangers_are_not_downloaded(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.inbox.add(1, eml(sender="x@desconocido.co", message_id="<x@x>"), MARCH)
        self.inbox.add(2, eml(message_id="<ana@x>"), MARCH)
        self.assertEqual(self.run_sync().counts, {"ignored": 1, "inbox": 1})
        self.assertEqual(
            list(MailMessage.objects.values_list("message_id", flat=True)), ["<ana@x>"]
        )
        bodies = [c for c in self.w.mailbox.commands if "BODY.PEEK[]" in c]
        self.assertEqual(bodies, ["UID FETCH 2 (UID BODY.PEEK[])"])
        self.assertEqual(self.cursor().last_uid, 2)


class ErrorTests(SyncTestCase):
    def test_backoff_doubles_up_to_an_hour_and_pauses_after_24_hours(self) -> None:
        self.w.mailbox.password = "otra"  # el servidor ya no acepta la guardada
        self.w.mailbox.login_error = "[UNAVAILABLE] Temporal"  # temporal: no cuenta como auth
        start = timezone.now()
        waits = []
        for hours in (0, 1, 2, 3, 4, 5, 6):
            moment = start + timedelta(hours=hours)
            report = self.run_sync(now=moment)
            account = self.account()
            waits.append(int((account.next_sync_at - moment).total_seconds()))
            self.assertEqual(report.status, "error")
        self.assertEqual(waits, [300, 600, 1200, 2400, 3600, 3600, 3600])
        self.assertEqual(self.account().error_since, start)
        self.assertNotIn("otra", self.account().last_error)
        report = self.run_sync(now=start + timedelta(hours=24))
        self.assertEqual((report.status, self.account().status), ("paused", "paused"))
        self.assertIn("24 horas", self.account().last_error)
        self.assertEqual(self.run_sync(now=start + timedelta(hours=25)).status, "skipped")

    def test_three_authentication_failures_pause_the_account(self) -> None:
        self.w.mailbox.password = "otra"
        statuses = [self.run_sync().status for _ in range(3)]
        self.assertEqual(statuses, ["error", "error", "paused"])
        self.assertIn("tres veces", self.account().last_error)

    def test_a_good_run_clears_the_error(self) -> None:
        self.w.mailbox.password = "otra"
        self.run_sync()
        self.w.mailbox.password = "clave-de-aplicacion"
        self.assertEqual(self.run_sync().status, "ok")
        account = self.account()
        self.assertEqual(
            (account.status, account.last_error, account.failure_count, account.next_sync_at),
            ("active", "", 0, None),
        )

    def test_a_private_address_is_an_error_and_nothing_connects(self) -> None:
        report = self.run_sync(resolver=lambda host, port, **_: [(2, 1, 6, "", ("10.0.0.1", port))])
        self.assertEqual(report.status, "error")
        self.assertEqual(self.w.network.connections, [])
        self.assertIn("dirección interna", self.account().last_error)

    def test_without_a_key_nothing_happens(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS=""):
            self.assertEqual(self.run_sync().status, "not_configured")
            self.assertEqual(sync_organization(self.w.corr.org.pk), {"configured": False})
        self.assertEqual(self.w.network.connections, [])

    def test_the_password_never_reaches_the_logs(self) -> None:
        records: list[logging.LogRecord] = []

        class Keep(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record)

        handler = Keep(level=logging.DEBUG)
        # "suno" no propaga a la raíz (config/settings/base.py): se escucha en los dos.
        for logger in (logging.getLogger(), logging.getLogger("suno")):
            logger.addHandler(handler)
            self.addCleanup(logger.removeHandler, handler)
        self.w.mailbox.password = "otra"
        self.run_sync()
        self.w.mailbox.password = PASSWORD
        self.inbox.add(1, eml(), MARCH)
        with mock.patch(
            "suno.correspondence.mail_sync.ingest_message", side_effect=RuntimeError("fallo")
        ):
            self.run_sync()
        self.assertTrue(records)  # la cuarentena sí deja rastro
        for record in records:
            self.assertNotIn(PASSWORD, record.getMessage())
            self.assertNotIn(PASSWORD, str(record.exc_info))

    def test_a_secret_that_cannot_be_decrypted(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(secret=b"basura")
        self.assertEqual(self.run_sync().status, "error")
        self.assertIn("escríbela de nuevo", self.account().last_error)


class LeaseAndScheduleTests(SyncTestCase):
    def test_a_leased_account_is_not_read_twice(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            sync_lease_owner="otro", sync_lease_until=timezone.now() + timedelta(minutes=5)
        )
        self.assertEqual(self.run_sync().status, "locked")
        self.assertEqual(self.w.network.connections, [])

    def test_an_expired_lease_is_taken_and_released(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            sync_lease_owner="muerto", sync_lease_until=timezone.now() - timedelta(minutes=1)
        )
        self.assertEqual(self.run_sync().status, "ok")
        self.assertEqual(
            (self.account().sync_lease_owner, self.account().sync_lease_until), ("", None)
        )

    def test_the_periodic_reads_only_due_accounts(self) -> None:
        later = timezone.now() + timedelta(minutes=30)
        MailAccount.objects.filter(pk=self.w.account.pk).update(next_sync_at=later)
        result = sync_organization(self.w.corr.org.pk, **self.w.run_kwargs())
        self.assertEqual(result, {"accounts": 0})
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            next_sync_at=None, status="disabled"
        )
        self.assertEqual(
            sync_organization(self.w.corr.org.pk, **self.w.run_kwargs()), {"accounts": 0}
        )
        MailAccount.objects.filter(pk=self.w.account.pk).update(status="active")
        self.inbox.add(1, eml(), MARCH)
        result = sync_organization(self.w.corr.org.pk, **self.w.run_kwargs())
        self.assertEqual(result, {"accounts": 1, "ok": 1, "inbox": 1})


class HostileServerSyncTests(SyncTestCase):
    """Regresiones de la revisión de C2: plazo absoluto y tope de bytes por corrida."""

    @override_settings(MAIL_SYNC_HARD_LIMIT_SECONDS=1)
    def test_a_dripping_server_does_not_hold_the_worker(self) -> None:
        import time

        self.w.mailbox.drip = 0.05
        self.inbox.add(1, eml(), MARCH)
        started = time.monotonic()
        report = self.run_sync()
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(report.status, "error")
        self.assertIn("tiempo máximo", self.account().last_error)
        self.assertEqual(self.cursor().last_uid, 0)

    def test_a_byte_cap_per_run_leaves_the_rest_for_the_next(self) -> None:
        for uid in (1, 2, 3):
            self.inbox.add(uid, eml(message_id=f"<{uid}@x>"), MARCH)
        size = len(eml(message_id="<1@x>"))
        with override_settings(MAIL_SYNC_MAX_BYTES=size * 2):
            first = self.run_sync()
        self.assertTrue(first.partial)
        self.assertLess(self.cursor().last_uid, 3)
        self.assertEqual(self.run_sync().status, "ok")
        self.assertEqual(self.cursor().last_uid, 3)

    def test_huge_headers_still_come_in(self) -> None:
        from .test_imap import huge_header_eml

        self.inbox.add(1, huge_header_eml(), MARCH)
        report = self.run_sync()
        self.assertEqual(report.status, "ok")
        self.assertEqual(MailMessage.objects.get().message_id, "<grande@x>")


class StatusDuringTheRunTests(SyncTestCase):
    def test_a_run_does_not_revive_an_account_paused_or_disabled_meanwhile(self) -> None:
        """Regresión (revisión de C2): `_mark_success` volvía a `active` una cuenta que el gestor
        pausó o desactivó mientras se leía."""
        self.inbox.add(1, eml(), MARCH)
        connect = self.w.network.connector
        for status in ("paused", "disabled"):
            with self.subTest(status=status):
                MailAccount.objects.filter(pk=self.w.account.pk).update(status="active")

                def connector(target: Any, timeout: float, _s: str = status, **extra: Any) -> Any:
                    MailAccount.objects.filter(pk=self.w.account.pk).update(status=_s)
                    return connect(target, timeout, **extra)

                self.run_sync(connector=connector)
                self.assertEqual(self.account().status, status)


class LeaseClockTests(SyncTestCase):
    """Regresiones de la revisión de C2: el arriendo usa la hora real de cada paso y se renueva."""

    def test_several_slow_accounts_use_the_real_time(self) -> None:
        from suno.correspondence import mail_sync

        from .mail_factories import make_account

        # Una segunda cuenta con el arriendo de un worker muerto que vence 10 min después del
        # inicio del periódico; la primera tarda 20 min.
        start = timezone.now()
        second = make_account(self.w.corr, address="otra@constructora.com")
        MailAccount.objects.filter(pk=second.pk).update(
            sync_lease_owner="muerto",
            sync_lease_until=start + timedelta(minutes=10),
            # Se lee después de la primera (que nunca se leyó).
            last_sync_at=start - timedelta(days=1),
        )
        calls = iter([start] + [start + timedelta(minutes=20)] * 1000)
        with mock.patch.object(mail_sync, "_clock_now", side_effect=lambda: next(calls)):
            result = sync_organization(self.w.corr.org.pk, **self.w.run_kwargs())
        self.assertEqual(result["accounts"], 2)
        self.assertNotIn("locked", result)
        self.assertEqual(result["ok"], 2)

    def test_the_lease_is_renewed_while_reading(self) -> None:
        from suno.correspondence import mail_sync

        for uid in range(1, 46):
            self.inbox.add(uid, eml(message_id=f"<{uid}@x>"), MARCH)
        with mock.patch.object(mail_sync, "_renew", wraps=mail_sync._renew) as spy:  # noqa: SLF001
            self.assertEqual(self.run_sync(now=None).status, "ok")
        # Al empezar Recibidos y cada 20 correos (20 y 40).
        self.assertGreaterEqual(spy.call_count, 3)

    def test_a_lost_lease_stops_the_run(self) -> None:
        self.inbox.add(1, eml(), MARCH)
        connect = self.w.network.connector

        def steal(target: Any, timeout: float, **extra: Any) -> Any:
            MailAccount.objects.filter(pk=self.w.account.pk).update(sync_lease_owner="otro")
            return connect(target, timeout, **extra)

        report = self.run_sync(connector=steal)
        self.assertEqual((report.status, report.partial), ("lease_lost", True))
        self.assertFalse(MailMessage.objects.exists())


class SentFolderChangeTests(SyncTestCase):
    def test_another_sent_folder_with_the_same_uidvalidity_is_read_from_the_start(self) -> None:
        """Regresión (revisión de C2): al cambiar la carpeta de enviados se conservaba
        `last_uid` y, con el mismo UIDVALIDITY, se saltaban los correos de la carpeta nueva."""
        old = self.w.mailbox.folder("Enviados", flags=("\\Sent",), uidvalidity=5)
        for uid in range(1, 6):
            old.add(uid, eml(message_id=f"<viejo{uid}@x>", sender="obra@constructora.com"), MARCH)
        self.run_sync()
        self.assertEqual(self.cursor("sent").last_uid, 5)
        del self.w.mailbox.folders["Enviados"]
        new = self.w.mailbox.folder("Sent Items", flags=("\\Sent",), uidvalidity=5)
        new.add(2, eml(message_id="<nuevo@x>", sender="obra@constructora.com"), MARCH)
        self.run_sync()
        cursor = self.cursor("sent")
        self.assertEqual((cursor.name, cursor.last_uid), ("Sent Items", 2))
        self.assertTrue(MailMessage.objects.filter(message_id="<nuevo@x>").exists())


class UnexpectedFailureTests(SyncTestCase):
    def test_an_unexpected_error_is_a_protocol_failure_with_backoff_and_pause(self) -> None:
        """Regresión (revisión de C2): una excepción inesperada fuera de un correo hacía fallar
        el job sin dejar error, sin espera y sin pausa."""
        from suno.correspondence import mail_sync

        start = timezone.now()
        with (
            mock.patch.object(mail_sync, "load_rules", side_effect=RuntimeError("x")),
            self.assertLogs("suno.correspondence.mail_sync", logging.ERROR),
        ):
            report = self.run_sync(now=start)
            self.assertEqual(report.status, "error")
            account = self.account()
            self.assertEqual(account.last_error, mail_sync.UNEXPECTED)
            self.assertEqual(account.failure_count, 1)
            self.assertIsNotNone(account.next_sync_at)
            later = self.run_sync(now=start + timedelta(hours=24))
        self.assertEqual(later.status, "paused")


class GuardedTests(unittest.TestCase):
    def test_unicode_and_value_errors_are_protocol_errors(self) -> None:
        from suno.correspondence import imap

        for error in (ValueError("x"), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "x")):
            with self.subTest(error=type(error).__name__):

                def boom(_e: Exception = error) -> None:
                    raise _e

                with self.assertRaises(imap.ImapError) as caught:
                    imap._guarded(imap.PROTOCOL)(boom)()  # noqa: SLF001
                self.assertEqual(caught.exception.kind, imap.PROTOCOL)


class LongMessageIdTests(SyncTestCase):
    def test_a_long_non_ascii_message_id_still_deduplicates(self) -> None:
        """Regresión (revisión de C2): un `Message-ID` largo y no ASCII pasaba el límite de una
        fila de índice btree (2704 bytes) y la deduplicación se perdía."""
        # ~2950 bytes en UTF-8 que no se comprimen (TOAST comprimiría una repetición).
        message_id = "<" + "".join(chr(0x4E00 + (n * 7919) % 20000) for n in range(980)) + "@x.co>"

        def utf8(**values: Any) -> bytes:  # cabecera UTF-8 (RFC 6532)
            raw = eml(message_id="<LARGO@x.co>", **values)
            return raw.replace(b"<LARGO@x.co>", message_id.encode())

        self.inbox.add(1, utf8(), MARCH)
        self.inbox.add(2, utf8(body="Otra copia"), MARCH)  # otros bytes, el mismo correo (#182)
        report = self.run_sync()
        self.assertEqual(report.status, "ok")
        self.assertEqual(report.counts, {"inbox": 1, "duplicate": 1})
        self.assertEqual(MailMessage.objects.get().message_id, message_id)
