"""Correspondencia C3, spec 3.3: el hilo por conversación de Outlook, y un correo identificado por
`external_id` en lugar de UID."""

from __future__ import annotations

import unittest
from typing import Any

from django.test import SimpleTestCase, TestCase

from suno.core.models import MailFolderCursor, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.classify import FILE, INBOX, Index, Party, classify
from suno.correspondence.eml import parse_headers
from suno.correspondence.mail_ingest import (
    classify_headers,
    ingest_message,
    locked_cursor,
    record_too_large,
)
from suno.correspondence.mail_sync import ingest_context

from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml
from .test_classify import KNOWN, OTHER_PROJECT, SUPPLIER, context, headers, ref, rule

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ConversationTests(SimpleTestCase):
    def test_a_verified_party_files_in_the_thread(self) -> None:
        request = ref()
        found = classify(headers(), context(), Index(parties=KNOWN, conversation=[request]))
        self.assertEqual((found.action, found.reason), (FILE, "thread"))
        self.assertIs(found.thread, request)
        self.assertTrue(found.responds)

    def test_an_unverified_party_waits_in_the_inbox(self) -> None:
        for parties in ({}, {"ana@interventoria.com": Party(SUPPLIER, None)}):
            with self.subTest(parties=parties):
                found = classify(headers(), context(), Index(parties=parties, conversation=[ref()]))
                self.assertEqual((found.action, found.reason), (INBOX, "thread"))

    def test_two_projects_do_not_decide(self) -> None:
        index = Index(
            parties=KNOWN, conversation=[ref(), ref(project=OTHER_PROJECT)], rules=[rule()]
        )
        found = classify(headers(), context(), index)
        self.assertEqual(found.reason, "rule")
        self.assertIn("varias obras", found.note)

    def test_the_headers_win_over_the_conversation(self) -> None:
        mine, other = ref(), ref(project=OTHER_PROJECT)
        index = Index(parties=KNOWN, threads={"<s1@c.co>": [mine]}, conversation=[other])
        self.assertIs(classify(headers(in_reply_to="<s1@c.co>"), context(), index).thread, mine)
        # Con cabeceras que no llevan a nada, la conversación tampoco se usa.
        found = classify(headers(in_reply_to="<otro@c.co>"), context(), index)
        self.assertEqual(found.reason, "none")


@skip_without_db
class ExternalIdTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.ctx = ingest_context(self.w.corr.org.pk)
        self.cursor = MailFolderCursor.objects.create(
            org=self.w.corr.org, account=self.w.account, role="inbox", name="inbox"
        )

    def ingest(self, external_id: str, **values: Any) -> str:
        raw = eml(**values)
        from zoneinfo import ZoneInfo

        head = parse_headers(raw, tz=ZoneInfo("America/Bogota"))
        decision, index = classify_headers(
            self.ctx, self.w.account, "inbox", head, (), conversation_id="conv"
        )
        return ingest_message(
            self.ctx, self.w.account, self.cursor.pk, "inbox", None, None, raw, head, decision,
            index, external_id=external_id, conversation_id="conv",
        ).kind  # fmt: skip

    def test_the_same_id_enters_once_and_the_cursor_does_not_move(self) -> None:
        self.assertEqual(self.ingest("AAk1", message_id="<1@x>"), "inbox")
        self.assertEqual(self.ingest("AAk1", message_id="<2@x>", subject="Otro"), "duplicate")
        self.assertEqual(self.ingest("AAk2", message_id="<1@x>"), "duplicate")
        message = MailMessage.objects.get()
        self.assertEqual(
            (message.external_id, message.conversation_id, message.uid, message.folder_name),
            ("AAk1", "conv", None, "inbox"),
        )
        self.cursor.refresh_from_db()
        self.assertEqual((self.cursor.last_uid, self.cursor.uidvalidity), (0, None))

    def test_too_large(self) -> None:
        head = headers()
        decision, _index = classify_headers(self.ctx, self.w.account, "inbox", head, ())
        kind = record_too_large(
            self.ctx, self.w.account, self.cursor.pk, "inbox", None, None, 30_000_000, head,
            decision, external_id="AAk9",
        ).kind  # fmt: skip
        self.assertEqual(kind, "too_large")
        self.assertEqual(MailMessage.objects.get().external_id, "AAk9")

    def test_a_folder_that_is_no_longer_read_takes_nothing(self) -> None:
        pk = self.cursor.pk
        self.cursor.delete()
        self.assertIsNone(locked_cursor(self.ctx, pk, None, None, "AAk1"))
