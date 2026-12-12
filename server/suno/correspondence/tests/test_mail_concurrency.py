"""Spec 7 "Sincronización": dos workers no leen la misma cuenta, y el mismo correo en dos
cuentas leídas a la vez entra una sola vez (⚑D4, ⚑D5).

`TransactionTestCase`: con la transacción envolvente de `TestCase` los hilos no verían los
datos (como `test_concurrency.py` de C1)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase

from suno.core.models import MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import mail_sync
from suno.correspondence.mail_sync import ingest_context, sync_account

from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import mail_world, make_account, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)


def race(*actions: Callable[[], Any]) -> list[Any]:
    def run(action: Callable[[], Any]) -> Any:
        try:
            return action()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        return [f.result() for f in [pool.submit(run, a) for a in actions]]


@skip_without_db
class MailRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        for uid in range(1, 6):
            self.w.mailbox.folders["INBOX"].add(uid, eml(message_id=f"<{uid}@x>"), MARCH)

    def test_two_workers_do_not_read_the_same_account(self) -> None:
        barrier = threading.Barrier(2)
        real = mail_sync._acquire  # noqa: SLF001

        def acquire(*args: Any) -> bool:
            taken = real(*args)
            barrier.wait(timeout=10)
            return taken

        ctx = ingest_context(self.w.corr.org.pk)

        def read() -> str:
            return sync_account(ctx, self.w.account.pk, force=True, **self.w.run_kwargs()).status

        with mock.patch.object(mail_sync, "_acquire", side_effect=acquire):
            statuses = race(read, read)
        self.assertEqual(sorted(statuses), ["locked", "ok"])
        self.assertEqual(MailMessage.objects.count(), 5)
        self.assertEqual(sorted(MailMessage.objects.values_list("uid", flat=True)), [1, 2, 3, 4, 5])

    def test_the_same_mail_in_two_accounts_at_once_enters_once(self) -> None:
        other = make_account(self.w.corr, address="gerencia@constructora.com",
                             username="gerencia@constructora.com")  # fmt: skip
        second = FakeMailbox(username=other.username)
        second.folders["INBOX"].add(1, eml(message_id="<1@x>"), MARCH)
        self.w.mailbox.folders["INBOX"].messages = {1: self.w.mailbox.folders["INBOX"].messages[1]}
        barrier = threading.Barrier(2)
        real = mail_sync.classify_headers

        def classify(*args: Any, **kwargs: Any) -> Any:
            barrier.wait(timeout=10)
            return real(*args, **kwargs)

        ctx = ingest_context(self.w.corr.org.pk)

        def read(account: Any, network: FakeNetwork) -> Callable[[], Any]:
            return lambda: sync_account(
                ctx, account.pk, force=True, connector=network.connector,
                resolver=public_resolver(),
            ).counts  # fmt: skip

        with mock.patch.object(mail_sync, "classify_headers", side_effect=classify):
            counts = race(read(self.w.account, self.w.network), read(other, FakeNetwork(second)))
        self.assertEqual(sorted(c.get("inbox", 0) for c in counts), [0, 1])
        self.assertEqual(sorted(c.get("duplicate", 0) for c in counts), [0, 1])
        self.assertEqual(MailMessage.objects.count(), 1)
