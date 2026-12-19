"""Correspondencia C3, spec 3: la lectura por Microsoft Graph con el flujo de C2."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from unittest import mock, skipUnless
from urllib.parse import urlsplit

from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, MailAccount, MailFolderCursor, MailMessage, MailRule
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import mail_sync, ms_graph
from suno.correspondence.mail_secrets import decrypt_secret, encrypt_secret
from suno.correspondence.mail_sync import sync_organization
from suno.correspondence.ms_graph import is_messages_link

from .mail_factories import inbox_message, make_account
from .ms_factories import MARCH, NOW, message, microsoft_world, with_microsoft_settings
from .ms_fake import reply
from .test_ms_config import APP_KEY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class MicrosoftTestCase(TestCase):
    account: dict[str, Any] = {}

    def setUp(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("suno.correspondence").setLevel, logging.NOTSET)
        with_microsoft_settings(self)
        self.w = microsoft_world(**self.account)
        self.ms = self.w.ms

    def ids(self) -> list[str]:
        return sorted(MailMessage.objects.values_list("external_id", flat=True))


class ReadingTests(MicrosoftTestCase):
    def test_first_load_then_only_the_new(self) -> None:
        self.ms.add(message(1, MARCH - timedelta(days=60)))  # antes de `since`
        self.ms.add(message(2))
        self.ms.add(message(3, sender="Obra <obra@constructora.com>"), "sentitems")
        report = self.w.sync()
        self.assertEqual((report.status, report.counts), ("ok", {"inbox": 2}))
        self.assertEqual(self.ids(), ["AAk2=", "AAk3="])
        found = MailMessage.objects.get(external_id="AAk2=")
        self.assertEqual(
            (found.folder_role, found.folder_name, found.uid, found.conversation_id),
            ("inbox", "inbox", None, "conv-2"),
        )
        self.assertEqual([row[0] for row in found.files], ["original", "attachment"])
        self.assertIn("Solicitamos", found.body)
        self.assertIn("$deltatoken", self.w.cursor().delta_link)
        self.assertEqual(self.w.cursor().read_from, NOW)
        before = len(self.ms.requests)
        self.assertEqual(self.w.sync().counts, {})
        # Sin nada nuevo: el token y un `delta` por carpeta.
        self.assertEqual(len(self.ms.requests) - before, 3)
        self.ms.add(message(4, NOW))
        self.assertEqual(self.w.sync().counts, {"inbox": 1})

    def test_what_is_asked(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        listing = self.ms.urls("/me/mailFolders/inbox/messages?")[0]
        self.assertIn("$filter=receivedDateTime ge 2026-03-01T05:00:00Z", listing)
        self.assertIn("$orderby=receivedDateTime asc", listing)
        delta = self.ms.urls("/me/mailFolders/inbox/messages/delta?")[0]
        self.assertIn("changeType=created", delta)
        self.assertIn("internetMessageHeaders", delta)
        for method, url, headers, _form in self.ms.requests:
            if urlsplit(url).hostname == "graph.microsoft.com":
                self.assertEqual(method, "GET")
                self.assertIn('IdType="ImmutableId"', headers["Prefer"])

    def test_pages_and_the_batch_limit_continue_in_the_next_run(self) -> None:
        self.ms.page_size = 2
        for number in range(1, 8):
            self.ms.add(message(number, MARCH + timedelta(minutes=number * 30)))
        with override_settings(MAIL_SYNC_BATCH=3):
            first = self.w.sync()
            self.assertEqual((first.partial, first.counts), (True, {"inbox": 4}))
            self.assertEqual(self.w.cursor().delta_link, "")
            second = self.w.sync()
        self.assertEqual((second.partial, second.counts), (False, {"inbox": 3}))
        self.assertIn("$deltatoken", self.w.cursor().delta_link)

    def test_more_than_the_batch_in_the_same_second_does_not_get_stuck(self) -> None:
        self.ms.page_size = 2
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        for number in range(1, 10):
            self.ms.add(message(number, sender="x@desconocido.co"))
        with override_settings(MAIL_SYNC_BATCH=2):
            for _ in range(3):
                self.w.sync()
        self.assertIn("$deltatoken", self.w.cursor().delta_link)

    def test_delta_pages_keep_their_place(self) -> None:
        self.w.sync()
        self.ms.page_size = 2
        for number in range(1, 6):
            self.ms.add(message(number, NOW))
        with override_settings(MAIL_SYNC_BATCH=2):
            first = self.w.sync()
            self.assertEqual((first.partial, first.counts), (True, {"inbox": 2}))
            self.assertIn("$skiptoken", self.w.cursor().delta_link)
        self.assertEqual(self.w.sync().counts, {"inbox": 3})
        self.assertEqual(len(self.ids()), 5)

    def test_removed_read_changes_and_drafts_are_skipped(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        self.ms.noise = [
            {"id": "AAk1=", "@removed": {"reason": "deleted"}},
            self.ms.folders[("me", "inbox")][0].metadata(),  # lo marcaron como leído
        ]
        self.ms.add(message(2, NOW, draft=True))
        downloads = len(self.ms.urls("$value"))
        self.assertEqual(self.w.sync().counts, {})
        self.assertEqual(len(self.ms.urls("$value")), downloads)

    def test_a_cut_in_the_middle_of_a_page_repeats_it_without_duplicates(self) -> None:
        for number in (1, 2, 3):
            self.ms.add(message(number, MARCH + timedelta(minutes=number)))
        ticks = iter([0.0, 0.0, 0.0] + [1e9] * 50)
        report = self.w.sync(clock=lambda: next(ticks))
        self.assertTrue(report.partial)
        self.assertEqual(self.ids(), ["AAk1=", "AAk2="])
        self.assertIsNone(self.w.cursor().read_from)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(MailMessage.objects.count(), 3)

    def test_an_expired_link_reads_again_by_date(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        for status, code in ((410, "SyncStateNotFound"), (400, "syncStateNotFound")):
            with self.subTest(status=status):
                self.ms.add(message(status, NOW, message_id=f"<{status}@x>"))
                self.ms.fail("$deltatoken", status, code, times=1)
                report = self.w.sync()
                self.assertEqual((report.status, report.counts), ("ok", {"inbox": 1}))
                # Desde un día antes de la última ronda completa, no desde `since`.
                self.assertIn("2026-03-19T14:50:00Z", self.ms.urls("inbox/messages?")[-1])
                self.assertIn("$deltatoken", self.w.cursor().delta_link)

    def test_deduplicates_against_imap_and_by_message_id(self) -> None:
        other = make_account(self.w.corr, address="otra@constructora.com")
        inbox_message(self.w.corr, other, message_id="<1@x>", subject="Correo 1")
        self.ms.add(message(1))
        self.ms.add(message(2))
        self.ms.add(message(3, message_id="<2@x>", subject="Correo 2"))  # copia del 2 (#182)
        self.assertEqual(self.w.sync().counts, {"duplicate": 2, "inbox": 1})
        # El repetido ni se descargó.
        self.assertEqual(len(self.ms.urls("$value")), 1)

    def test_personal_mode_decides_before_downloading(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.ms.add(message(1, sender="x@desconocido.co"))
        self.ms.add(message(2))
        self.assertEqual(self.w.sync().counts, {"ignored": 1, "inbox": 1})
        self.assertEqual(len(self.ms.urls("$value")), 1)

    def test_a_large_mail_keeps_only_its_headers(self) -> None:
        self.ms.add(message(1))
        with mock.patch.object(ms_graph, "MAX_EML_BYTES", 100):
            self.assertEqual(self.w.sync().counts, {"too_large": 1})
        found = MailMessage.objects.get()
        self.assertEqual(
            (found.outcome, found.blob, found.subject), ("too_large", None, "Correo 1")
        )
        self.assertGreater(found.size, 100)

    def test_the_byte_limit_stops_the_run(self) -> None:
        for number in (1, 2, 3):
            self.ms.add(message(number, MARCH + timedelta(minutes=number)))
        with override_settings(MAIL_SYNC_MAX_BYTES=1):
            self.assertTrue(self.w.sync().partial)
        self.assertEqual(self.w.sync().counts, {"inbox": 3})

    def test_a_mail_microsoft_does_not_deliver_waits_in_the_inbox(self) -> None:
        self.ms.add(message(1, mime_status=403))
        self.ms.add(message(2))
        self.assertEqual(self.w.sync().counts, {"unreadable": 1, "inbox": 1})
        self.assertEqual(MailMessage.objects.get(external_id="AAk1=").reason, "unreadable")
        self.assertEqual(self.w.reload().status, "active")

    def test_a_broken_mail_does_not_block_the_account_for_ever(self) -> None:
        self.ms.add(message(1, mime_status=500))
        self.ms.add(message(2, MARCH + timedelta(minutes=1)))
        for _ in range(3):
            self.assertEqual(self.w.sync().status, "error")
        self.assertEqual(self.w.sync().counts, {"unreadable": 1, "inbox": 1})
        self.assertEqual(self.w.reload().status, "active")

    def test_the_lease(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            sync_lease_owner="otro", sync_lease_until=NOW + timedelta(minutes=5)
        )
        self.assertEqual(self.w.sync().status, "locked")
        self.assertEqual(self.ms.requests, [])

    def test_the_periodic_reads_it_and_skips_the_pending(self) -> None:
        self.ms.add(message(1))
        totals = sync_organization(self.w.corr.org.pk, transport=self.ms.transport)
        self.assertEqual((totals["accounts"], totals["inbox"]), (1, 1))
        MailAccount.objects.filter(pk=self.w.account.pk).update(status="pending", secret=b"")
        self.assertEqual(sync_organization(self.w.corr.org.pk), {"accounts": 0})

    def test_without_configuration_the_account_waits(self) -> None:
        with override_settings(SUNO_MS_CLIENT_ID=""):
            self.assertEqual(self.w.sync().status, "not_configured")
        account = self.w.reload()
        self.assertEqual((account.status, account.last_error), ("active", ""))
        self.assertEqual(account.sync_lease_owner, "")


class SharedTests(MicrosoftTestCase):
    account = {"is_shared": True}
    box = "obra@constructora.com"

    def test_reads_the_shared_mailbox(self) -> None:
        self.ms.add(message(1), mailbox=self.box)
        self.ms.add(message(2))  # en el buzón de quien conectó: no se lee
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(self.ids(), ["AAk1="])
        self.assertIn("Mail.Read.Shared", self.ms.requests[0][3]["scope"])
        self.assertFalse(self.ms.urls("/me/"))

    def test_losing_access_pauses_at_once_and_keeps_the_token(self) -> None:
        self.ms.shared.clear()
        self.assertEqual(self.w.sync().status, "paused")
        account = self.w.reload()
        self.assertIn("ya no tiene acceso", account.last_error)
        self.assertTrue(bytes(account.secret))

    def test_a_delta_link_that_is_denied_falls_back_to_dates(self) -> None:
        """Hay informes de `403` al seguir un `deltaLink` en un buzón compartido."""
        self.ms.add(message(1), mailbox=self.box)
        self.w.sync()
        self.ms.add(message(2, NOW), mailbox=self.box)
        self.ms.fail("$deltatoken", 403, "ErrorAccessDenied", times=2)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(self.w.reload().status, "active")

    def test_without_delta_at_all_it_reads_by_date(self) -> None:
        self.ms.add(message(1), mailbox=self.box)
        self.ms.fail("/delta", 403, "ErrorAccessDenied", times=4)
        self.assertEqual(self.w.sync().status, "ok")
        self.ms.add(message(2, NOW), mailbox=self.box)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})

    def test_only_the_inbox_is_shared(self) -> None:
        self.ms.add(message(1), mailbox=self.box)
        self.ms.fail("sentitems", 403, "ErrorAccessDenied", times=1)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(self.w.reload().status, "active")


class ThreadTests(MicrosoftTestCase):
    def rule(self) -> None:
        MailRule.objects.create(
            org=self.w.corr.org, name="R", priority=1, party_domain="interventoria.com",
            project=self.w.corr.project, type=self.w.corr.oficio, action="file",
            created_by=self.w.corr.admin,
        )  # fmt: skip

    def sent(self, number: int, to: str = "Ana <ana@interventoria.com>", **extra: Any) -> None:
        self.ms.add(
            message(
                number, NOW, sender="Obra <obra@constructora.com>", to=to,
                **{"conversation": "hilo", **extra},
            ),
            "sentitems",
        )  # fmt: skip

    def first(self) -> MailMessage:
        self.rule()
        self.ms.add(message(1, conversation="hilo"))
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        MailRule.objects.update(is_active=False)
        return MailMessage.objects.get()

    def test_by_headers(self) -> None:
        first = self.first()
        self.sent(2, in_reply_to="<1@x>")
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        second = MailMessage.objects.get(external_id="AAk2=")
        self.assertEqual(second.reason, "thread")
        assert second.communication is not None and first.communication is not None
        self.assertEqual(second.communication.direction, "OUT")
        self.assertEqual(second.communication.project_id, first.communication.project_id)

    def test_headers_missing_in_the_metadata_come_from_the_mail(self) -> None:
        self.first()
        self.sent(2, in_reply_to="<1@x>", with_headers=False)
        self.assertEqual(self.w.sync().counts, {"filed": 1})

    def test_by_conversation(self) -> None:
        self.first()
        self.sent(2)
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        self.assertEqual(MailMessage.objects.get(external_id="AAk2=").reason, "thread")

    def test_by_conversation_in_personal_mode(self) -> None:
        self.first()
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.sent(2, to="Otro <otro@desconocido.co>")
        self.assertEqual(self.w.sync().counts, {"inbox": 1})

    def test_personal_mode_a_sent_mail_without_thread_headers_is_downloaded(self) -> None:
        # Revisión de C3: sin `internetMessageHeaders`, ignorar un enviado con los metadatos es
        # provisional; se decide con las cabeceras del `.eml`.
        self.first()
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        unknown = "Otro <otro@desconocido.co>"
        self.sent(2, to=unknown, in_reply_to="<1@x>", with_headers=False, conversation="otra")
        self.sent(3, to=unknown, with_headers=False, conversation="otra-mas")
        self.sent(4, to=unknown, conversation="y-otra")
        self.assertEqual(self.w.sync().counts, {"inbox": 1, "ignored": 2})
        self.assertEqual(MailMessage.objects.get(external_id="AAk2=").reason, "thread")
        # El 3 se descargó para decidir; el 4 traía las cabeceras y no hizo falta.
        self.assertEqual(len(self.ms.urls("AAk3=/$value")), 1)
        self.assertEqual(len(self.ms.urls("AAk4=/$value")), 0)
        self.assertFalse(MailMessage.objects.filter(external_id__in=["AAk3=", "AAk4="]).exists())

    def test_an_unverified_party_waits(self) -> None:
        self.first()
        self.sent(2, to="Otro <otro@desconocido.co>")
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        found = MailMessage.objects.get(external_id="AAk2=")
        self.assertEqual((found.reason, found.proposed_project), ("thread", self.w.corr.project))

    def test_the_conversation_of_another_account_does_not_count(self) -> None:
        first = self.first()
        other = make_account(self.w.corr, address="otra@constructora.com")
        MailMessage.objects.filter(pk=first.pk).update(account=other)
        self.sent(2)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertNotEqual(MailMessage.objects.get(external_id="AAk2=").reason, "thread")


class TokenTests(MicrosoftTestCase):
    def stored(self) -> str:
        account = self.w.reload()
        return str(decrypt_secret(account.pk, account.secret))

    def test_the_new_token_is_saved_before_reading(self) -> None:
        before = self.stored()
        self.ms.fail("/messages", 500, times=1)
        self.assertEqual(self.w.sync().status, "error")
        self.assertNotEqual(self.stored(), before)

    def test_if_the_process_dies_after_saving_the_account_still_works(self) -> None:
        with (
            mock.patch.object(mail_sync, "load_rules", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.w.sync()
        # Microsoft puede retirar el anterior en cuanto entrega el nuevo.
        self.ms.valid_refresh = {self.stored()}
        self.assertEqual(self.w.sync().status, "ok")

    def test_without_a_new_token_the_old_one_stays(self) -> None:
        before = self.stored()
        self.ms.rotate = False
        self.assertEqual(self.w.sync().status, "ok")
        self.assertEqual(self.stored(), before)

    def test_a_reconnection_during_the_run_is_not_overwritten(self) -> None:
        account = self.w.account
        fresh = encrypt_secret(account.pk, "recien-conectada")
        real = self.ms.transport

        def transport(method: str, url: str, **kwargs: Any) -> Any:
            answer = real(method, url, **kwargs)
            if "/token" in url:
                MailAccount.objects.filter(pk=account.pk).update(secret=fresh)
            return answer

        self.assertEqual(self.w.sync(transport=transport).status, "lease_lost")
        self.assertEqual(self.stored(), "recien-conectada")

    def test_nothing_secret_in_the_logs(self) -> None:
        before = self.stored()
        logging.getLogger("suno.correspondence").setLevel(logging.DEBUG)
        self.ms.add(message(1, mime_status=403))
        with self.assertLogs("suno", logging.DEBUG) as logs:
            self.w.sync()
            self.ms.fail_token("invalid_grant")
            self.w.sync()
        text = "\n".join(logs.output)
        for value in (before, "renueva-", "acceso-", APP_KEY, "$deltatoken", "AADSTS"):
            self.assertNotIn(value, text)


class ErrorTests(MicrosoftTestCase):
    """Cada fila de la tabla 3.4 de la spec."""

    def test_permission_lost_pauses_at_once_and_deletes_the_token(self) -> None:
        for code in ("invalid_grant", "interaction_required", "consent_required"):
            with self.subTest(code=code):
                MailAccount.objects.filter(pk=self.w.account.pk).update(
                    status="active", secret=encrypt_secret(self.w.account.pk, self.ms.grant())
                )
                self.ms.fail_token(code)
                self.assertEqual(self.w.sync().status, "paused")
                account = self.w.reload()
                self.assertIn("vuelve a conectar la cuenta", account.last_error)
                self.assertEqual(bytes(account.secret), b"")
        event = AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED).first()
        assert event is not None
        self.assertEqual(event.metadata, {"before": "active", "after": "paused", "automatic": True})

    def test_other_refusals_pause_and_keep_the_token(self) -> None:
        # Revisión de C3: solo el servidor de tokens dice que el token ya no sirve
        # (`invalid_grant`, `interaction_required`, `consent_required`); lo demás pausa sin
        # borrarlo, y «Reanudar» sirve cuando se arregla.
        for code in ("unauthorized_client", "access_denied", "login_required"):
            with self.subTest(code=code):
                secret = encrypt_secret(self.w.account.pk, self.ms.grant())
                MailAccount.objects.filter(pk=self.w.account.pk).update(
                    status="active", secret=secret
                )
                self.ms.fail_token(code)
                self.assertEqual(self.w.sync().status, "paused")
                account = self.w.reload()
                self.assertEqual(bytes(account.secret), secret)
                self.assertIn("vuelve a conectar la cuenta", account.last_error)

    def test_an_app_missing_in_entra_never_pauses_nor_deletes_tokens(self) -> None:
        # Revisión de C3: AADSTS700016 (id equivocado, app borrada o quitada) es de SUNO.
        secret = bytes(self.w.reload().secret)
        with self.assertLogs("suno.correspondence.mail_sync", logging.ERROR):
            logging.getLogger("suno.correspondence").setLevel(logging.ERROR)
            for _ in range(3):
                self.ms.fail_token("unauthorized_client", numbers=(700016,))
                self.assertEqual(self.w.sync().status, "app_unavailable")
        account = self.w.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("active", secret))
        self.assertIn("no está disponible", account.last_error)

    def test_a_denied_own_mailbox_pauses_and_keeps_the_token(self) -> None:
        # Revisión de C3: un 403 de Graph no dice que el token ya no sirva.
        self.ms.fail("/messages", 403, "ErrorAccessDenied", times=5)
        self.assertEqual(self.w.sync().status, "paused")
        account = self.w.reload()
        self.assertIn(str(decrypt_secret(account.pk, account.secret)), self.ms.valid_refresh)
        self.assertIn("negó el acceso a este buzón", account.last_error)

    def test_a_denied_stored_delta_link_on_the_own_mailbox(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        # Solo la marca: se vuelve a leer por fecha y la cuenta sigue (⚑D7).
        self.ms.fail("/delta", 403, "ErrorAccessDenied", times=2)
        self.assertEqual(self.w.sync().status, "ok")
        # La marca y el buzón: pausa, con el token guardado.
        self.w.sync()
        self.ms.fail("/messages", 403, "ErrorAccessDenied", times=10)
        self.assertEqual(self.w.sync().status, "paused")
        account = self.w.reload()
        self.assertIn(str(decrypt_secret(account.pk, account.secret)), self.ms.valid_refresh)

    def test_401_with_a_fresh_token_counts_as_authentication(self) -> None:
        for expected in ("error", "error", "paused"):
            self.ms.fail("/messages", 401, "InvalidAuthenticationToken")
            self.assertEqual(self.w.sync().status, expected)
        self.assertIn("Vuelve a conectarla", self.w.reload().last_error)

    def test_throttling_waits_what_microsoft_says_up_to_an_hour(self) -> None:
        for status, wait, expected in ((429, "120", 120), (503, "90", 90), (429, "86400", 3600)):
            with self.subTest(status=status, wait=wait):
                self.ms.fail("/messages", status, "x", headers={"retry-after": wait})
                self.assertEqual(self.w.sync().status, "error")
                account = self.w.reload()
                assert account.next_sync_at is not None
                self.assertEqual((account.next_sync_at - NOW).total_seconds(), expected)
        self.assertEqual(self.w.sync().status, "ok")
        self.assertIsNone(self.w.reload().error_since)
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            error_since=NOW - timedelta(hours=25)
        )
        self.ms.fail("/messages", 429)
        self.assertEqual(self.w.sync().status, "paused")

    def test_the_app_credential_never_pauses_an_account(self) -> None:
        with override_settings(SUNO_MS_CLIENT_SECRET="vencida"):
            MailAccount.objects.filter(pk=self.w.account.pk).update(
                error_since=NOW - timedelta(hours=48)
            )
            with self.assertLogs("suno.correspondence.mail_sync", logging.ERROR):
                logging.getLogger("suno.correspondence").setLevel(logging.ERROR)
                for _ in range(4):
                    self.assertEqual(self.w.sync().status, "app_unavailable")
        account = self.w.reload()
        self.assertEqual((account.status, account.failure_count), ("active", 0))
        self.assertIn("no está disponible", account.last_error)
        self.assertEqual(self.w.sync().status, "ok")
        self.assertEqual(self.w.reload().last_error, "")

    def test_server_errors_wait_longer_each_time_and_pause_after_a_day(self) -> None:
        for status in (500, 502, 503):
            self.ms.fail("/messages", status)
            self.assertEqual(self.w.sync().status, "error")
        self.assertEqual(self.w.reload().failure_count, 3)
        self.ms.fail("/messages", 500)
        self.assertEqual(self.w.sync(now=NOW + timedelta(hours=25)).status, "paused")

    def test_a_token_that_cannot_be_decrypted(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(secret=b"basura")
        self.assertEqual(self.w.sync().status, "error")
        self.assertIn("vuelve a conectar", self.w.reload().last_error)


class LinkTests(MicrosoftTestCase):
    def test_accepted_and_rejected(self) -> None:
        root = "https://graph.microsoft.com/v1.0"
        shared = "obra@constructora.com"
        for url, mailbox in (
            (f"{root}/me/mailFolders/inbox/messages/delta?$deltatoken=x", ""),
            (f"{root}/me/mailfolders('AQMk-_=')/messages/delta?$skiptoken=x", ""),
            (f"{root}/users/obra%40constructora.com/mailFolders/inbox/messages?$skip=50", shared),
            (
                f"{root}/users('OBRA%40Constructora.com')/mailFolders('inbox')/messages/delta()?$x=1",
                shared,
            ),
            (f"{root}/me/mailFolders/inbox/messages/microsoft.graph.delta?$deltatoken=x", ""),
        ):
            with self.subTest(url=url):
                self.assertTrue(is_messages_link(url, mailbox))
        # Revisión de C3: el mismo servidor, otro buzón (el token sirve para los dos).
        for url, mailbox in (
            (f"{root}/users/otra%40constructora.com/mailFolders/inbox/messages", shared),
            (f"{root}/users('otra@constructora.com')/mailFolders/inbox/messages", shared),
            (f"{root}/me/mailFolders/inbox/messages", shared),
            (f"{root}/users/obra%40constructora.com/mailFolders/inbox/messages", ""),
        ):
            with self.subTest(url=url, mailbox=mailbox):
                self.assertFalse(is_messages_link(url, mailbox))
        for url in (
            "https://atacante.com/v1.0/me/mailFolders/inbox/messages/delta",
            "http://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta",
            "https://graph.microsoft.com:444/v1.0/me/mailFolders/inbox/messages/delta",
            "https://graph.microsoft.com@atacante.com/v1.0/me/mailFolders/inbox/messages",
            f"{root}/me/sendMail",
            f"{root}/me/mailFolders/inbox/messages/AAk1/$value",
            f"{root}/me/mailFolders/../messages",
            f"{root}/users/x/y/mailFolders/inbox/messages",
        ):
            with self.subTest(url=url):
                self.assertFalse(is_messages_link(url))

    def test_a_link_to_another_server_stops_the_run_without_sending_the_token(self) -> None:
        for name in ("@odata.nextLink", "@odata.deltaLink"):
            with self.subTest(name=name):
                bad = "https://atacante.com/v1.0/me/mailFolders/inbox/messages/delta?x=1"
                self.ms.force("/delta", reply(200, {"value": [], name: bad}))
                self.assertEqual(self.w.sync().status, "error")
                self.assertFalse(self.ms.urls("atacante.com"))
                self.assertEqual(self.w.cursor().delta_link, "")

    def test_a_link_to_another_mailbox_of_the_same_server_is_not_followed(self) -> None:
        other = (
            "https://graph.microsoft.com/v1.0/users/gerencia%40constructora.com"
            "/mailFolders/inbox/messages/delta?x=1"
        )
        self.ms.force("/delta", reply(200, {"value": [], "@odata.nextLink": other}))
        self.assertEqual(self.w.sync().status, "error")
        self.assertFalse(self.ms.urls("gerencia@constructora.com"))
        self.assertEqual(self.w.cursor().delta_link, "")

    def test_a_tampered_stored_link_is_not_followed(self) -> None:
        self.w.sync()
        MailFolderCursor.objects.filter(account=self.w.account).update(
            delta_link="https://atacante.com/x"
        )
        self.assertEqual(self.w.sync().status, "error")
        self.assertFalse(self.ms.urls("atacante.com"))

    def test_an_unexpected_answer_is_a_protocol_failure(self) -> None:
        answers: tuple[Any, ...] = (
            b"<html>",
            {"value": "x"},
            {"value": [{"subject": "sin id"}]},
            {"value": []},
        )
        for data in answers:
            with self.subTest(data=data):
                self.ms.force("/delta", reply(200, data))
                self.assertEqual(self.w.sync().status, "error")
