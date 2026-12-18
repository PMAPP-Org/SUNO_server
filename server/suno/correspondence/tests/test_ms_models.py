"""Correspondencia C3, spec 1: las restricciones de la BD para Microsoft."""

from __future__ import annotations

import unittest
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.core.models import MailMessage, MailOAuthFlow
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.mail_net import MailTargetRejected, resolve_target

from .mail_factories import inbox_message, mail_world, make_account, with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MICROSOFT: dict[str, Any] = {
    "provider": "microsoft",
    "host": "",
    "port": None,
    "security": "",
    "username": "",
    "password": "",
}


@skip_without_db
class MicrosoftConstraintTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()

    def rejects(self, function: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            function()

    def test_the_server_is_for_imap_only(self) -> None:
        corr = self.w.corr
        make_account(corr, address="a@empresa.com", **MICROSOFT)
        extra: tuple[dict[str, Any], ...] = (
            {"host": "x.co"}, {"port": 993}, {"security": "ssl"}, {"username": "x"},
        )  # fmt: skip
        for change in extra:
            values = {**MICROSOFT, **change}
            with self.subTest(change=change):
                self.rejects(lambda v=values: make_account(corr, address="b@empresa.com", **v))
        missing: tuple[dict[str, Any], ...] = (
            {"host": ""}, {"port": None}, {"security": ""}, {"username": ""},
        )  # fmt: skip
        for change in missing:
            with self.subTest(imap=change):
                self.rejects(lambda c=change: make_account(corr, address="c@empresa.com", **c))

    def test_microsoft_fields_stay_empty_in_imap(self) -> None:
        for change in (
            {"is_shared": True},
            {"ms_user_id": "x"},
            {"ms_username": "x@x.co"},
            {"connected_at": timezone.now()},
            {"status": "pending", "password": ""},
        ):
            with self.subTest(change=change):
                self.rejects(
                    lambda c=change: make_account(self.w.corr, address="d@empresa.com", **c)
                )

    def test_pending_has_no_token(self) -> None:
        values = {**MICROSOFT, "status": "pending"}
        make_account(self.w.corr, address="e@empresa.com", **values)
        self.rejects(
            lambda: make_account(
                self.w.corr, address="f@empresa.com", **{**values, "secret": b"token"}
            )
        )

    def test_exactly_one_identity_per_message(self) -> None:
        corr, account = self.w.corr, self.w.account
        graph = {"uid": None, "uidvalidity": None, "external_id": "AAk1"}
        inbox_message(corr, account, **graph)
        self.rejects(lambda: inbox_message(corr, account, **graph))  # el mismo id
        inbox_message(corr, account, **{**graph, "external_id": "aak1"})  # distingue mayúsculas
        self.rejects(lambda: inbox_message(corr, account, external_id="AAk2"))  # las dos
        self.rejects(lambda: inbox_message(corr, account, uid=None, uidvalidity=None))  # ninguna
        self.rejects(lambda: inbox_message(corr, account, uid=None))
        self.assertEqual(MailMessage.objects.count(), 2)

    def test_the_flow(self) -> None:
        now = timezone.now()
        values: dict[str, Any] = {
            "org": self.w.corr.org, "account": self.w.account, "user": self.w.corr.admin,
            "state_hash": "a" * 64, "session_hash": "b" * 64, "code_verifier": b"x", "nonce": "n",
            "created_at": now, "expires_at": now + timedelta(minutes=10),
        }  # fmt: skip
        MailOAuthFlow.objects.create(**values)
        self.rejects(lambda: MailOAuthFlow.objects.create(**values))  # el mismo `state`
        for change in (
            {"expires_at": now},
            {"result": "otro"},
            {"used_at": now},  # usado y con el `code_verifier` guardado
        ):
            with self.subTest(change=change):
                self.rejects(
                    lambda c=change: MailOAuthFlow.objects.create(
                        **{**values, "state_hash": "c" * 64, **c}
                    )
                )


class OldVersionTests(unittest.TestCase):
    """Revisión de C3: si se vuelve a una versión anterior a la 0037 sin revertirla, el C2 de
    antes ve las cuentas de Microsoft como IMAP sin servidor. No debe conectarse a ninguna parte:
    `resolve_target` (el mismo de C2) rechaza el servidor vacío antes de resolver nada."""

    def test_an_empty_host_is_rejected_before_any_lookup(self) -> None:
        def resolver(*_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("no debía resolver")

        for port, security in ((993, "ssl"), (None, ""), (143, "starttls")):
            with self.subTest(port=port), self.assertRaises(MailTargetRejected):
                resolve_target("", port, security, resolver=resolver)  # type: ignore[arg-type]
