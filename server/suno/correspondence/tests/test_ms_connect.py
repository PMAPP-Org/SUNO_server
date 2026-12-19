"""Correspondencia C3, spec 2.2 a 2.4: conectar, con todo lo que puede salir mal."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any
from unittest import mock, skipUnless
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.utils import timezone

from suno.core.access import SectionRole
from suno.core.audit import AuditAction
from suno.core.context import system_context
from suno.core.models import (
    AuditEvent,
    MailAccount,
    MailFolderCursor,
    MailMessage,
    MailOAuthFlow,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_accounts import disable_account
from suno.correspondence.mail_secrets import decrypt_secret
from suno.correspondence.ms_connect import (
    admin_link,
    complete_connection,
    probe_microsoft,
    purge_flows,
    start_connection,
)

from .factories import corr_world, grant_correspondence
from .ms_factories import make_microsoft, message, with_microsoft_settings
from .ms_fake import CONSUMERS, FakeMicrosoft
from .test_ms_config import APP_KEY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")

SESSION = "sesion-del-gestor"


@skip_without_db
class ConnectTestCase(TestCase):
    def setUp(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("suno.correspondence").setLevel, logging.NOTSET)
        with_microsoft_settings(self)
        self.c = corr_world()
        self.ms = FakeMicrosoft()
        self.account = make_microsoft(self.c, self.ms, connected=False)
        self.ctx = self.c.ctx()

    def start(self, account: MailAccount | None = None) -> dict[str, str]:
        url = start_connection(self.ctx, (account or self.account).pk, SESSION)
        sent = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        self.ms.nonce = sent["nonce"]
        return sent

    def finish(self, sent: dict[str, str], **params: str) -> str | None:
        values = {"code": "codigo-bueno", "state": sent["state"], **params}
        flow = complete_connection(self.ctx, values, SESSION, transport=self.ms.transport)
        return flow.result if flow is not None else None

    def reload(self) -> MailAccount:
        return MailAccount.objects.get(pk=self.account.pk)

    def untouched(self) -> None:
        account = self.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("pending", b""))


class HappyPathTests(ConnectTestCase):
    def test_connect_own_account(self) -> None:
        self.assertEqual(self.finish(self.start()), "connected")
        account = self.reload()
        self.assertEqual((account.status, account.ms_username), ("active", self.ms.upn))
        self.assertEqual((account.ms_tenant_id, account.ms_user_id), (self.ms.tenant, self.ms.oid))
        self.assertEqual(account.connected_by, self.c.admin)
        self.assertIn(str(decrypt_secret(account.pk, account.secret)), self.ms.valid_refresh)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CONNECTED)
        self.assertEqual(
            event.metadata,
            {
                "address": account.address, "shared": False, "before": "pending",
                "after": "active", "reconnected": False,
            },
        )  # fmt: skip

    def test_personal_account(self) -> None:
        self.ms.tenant = CONSUMERS
        self.assertEqual(self.finish(self.start()), "connected")

    def test_an_alias_of_a_company_account(self) -> None:
        self.ms.mail = self.ms.upn = "ana@constructora.com"
        self.ms.aliases = ("obra@constructora.com",)
        self.assertEqual(self.finish(self.start()), "connected")

    def test_shared_mailbox(self) -> None:
        shared = make_microsoft(
            self.c, self.ms, connected=False, address="correo@empresa.com", is_shared=True
        )
        self.assertNotIn("Mail.Read.Shared", self.start()["scope"])
        sent = self.start(shared)
        self.assertIn("Mail.Read.Shared", sent["scope"])
        self.ms.upn = self.ms.mail = "ana@empresa.com"
        self.assertEqual(self.finish(sent), "no_mailbox")
        self.ms.shared.add("correo@empresa.com")
        self.assertEqual(self.finish(self.start(shared)), "connected")
        shared.refresh_from_db()
        self.assertEqual((shared.status, shared.ms_username), ("active", "ana@empresa.com"))

    def test_reconnecting_goes_on_where_it_was(self) -> None:
        self.finish(self.start())
        MailFolderCursor.objects.create(
            org=self.c.org, account=self.account, role="inbox", name="inbox", delta_link="x"
        )
        MailAccount.objects.filter(pk=self.account.pk).update(
            status="paused", secret=b"", last_error="x", failure_count=4
        )
        self.assertEqual(self.finish(self.start()), "connected")
        account = self.reload()
        self.assertEqual((account.status, account.last_error), ("active", ""))
        self.assertEqual(MailFolderCursor.objects.get().delta_link, "x")
        last = AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_CONNECTED).order_by(
            "-created_at"
        )[0]
        self.assertTrue(last.metadata["reconnected"])

    def test_the_same_address_for_another_person_starts_again(self) -> None:
        self.finish(self.start())
        MailFolderCursor.objects.create(
            org=self.c.org, account=self.account, role="inbox", name="inbox", delta_link="x"
        )
        self.ms.oid = self.ms.oid.replace("6", "5")
        self.assertEqual(self.finish(self.start()), "connected")
        self.assertFalse(MailFolderCursor.objects.exists())

    def test_a_disabled_account_comes_back(self) -> None:
        self.finish(self.start())
        disable_account(self.ctx, self.account.pk)
        self.assertEqual(self.finish(self.start()), "connected")
        self.assertEqual(self.reload().status, "active")


class DisableTests(ConnectTestCase):
    """Revisión de C3: desactivar gana a una conexión en curso."""

    def test_disabling_spends_the_flows_in_progress(self) -> None:
        sent = self.start()
        disable_account(self.ctx, self.account.pk)
        flow = MailOAuthFlow.objects.get()
        self.assertIsNotNone(flow.used_at)
        self.assertEqual(bytes(flow.code_verifier), b"")
        self.assertIsNone(self.finish(sent))
        self.assertEqual(self.ms.requests, [])
        account = self.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("disabled", b""))

    def test_a_disable_while_microsoft_answers_is_not_undone(self) -> None:
        sent = self.start()
        real = self.ms.transport

        def transport(method: str, url: str, **kwargs: Any) -> Any:
            MailAccount.objects.filter(pk=self.account.pk).update(status="disabled")
            return real(method, url, **kwargs)

        with mock.patch.object(self.ms, "transport", transport):
            self.assertEqual(self.finish(sent), "changed")
        account = self.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("disabled", b""))


class StateTests(ConnectTestCase):
    def test_missing_unknown_expired_and_reused(self) -> None:
        self.assertIsNone(self.finish({"state": ""}))
        self.assertIsNone(self.finish({"state": "inventado"}))
        sent = self.start()
        MailOAuthFlow.objects.update(expires_at=timezone.now(), created_at=timezone.now()
                                     - timedelta(minutes=11))  # fmt: skip
        self.assertIsNone(self.finish(sent))
        sent = self.start()
        self.assertEqual(self.finish(sent), "connected")
        requests = len(self.ms.requests)
        self.assertIsNone(self.finish(sent))
        self.assertEqual(len(self.ms.requests), requests)

    def test_another_user_or_another_session(self) -> None:
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER)
        sent = self.start()
        values = {"code": "codigo-bueno", "state": sent["state"]}
        for ctx, session in (
            (self.c.ctx(self.c.contributor), SESSION),
            (self.ctx, "otra-sesion"),
            (corr_world("Ajena").ctx(), SESSION),
        ):
            with self.subTest(user=ctx.user_id, session=session):
                self.assertIsNone(
                    complete_connection(ctx, values, session, transport=self.ms.transport)
                )
        self.assertEqual(self.ms.requests, [])
        self.untouched()
        # Un tercero no gasta la conexión del gestor.
        self.assertEqual(self.finish(sent), "connected")

    def test_what_is_stored(self) -> None:
        sent = self.start()
        flow = MailOAuthFlow.objects.get()
        self.assertEqual(flow.expires_at - flow.created_at, timedelta(minutes=10))
        for value in (flow.state_hash, flow.session_hash, bytes(flow.code_verifier).decode()):
            self.assertNotIn(sent["state"], value)
            self.assertNotIn(SESSION, value)
        self.finish(sent)
        flow.refresh_from_db()
        self.assertEqual((bytes(flow.code_verifier), flow.result), (b"", "connected"))

    def test_a_manager_who_lost_the_role(self) -> None:
        sent = self.start()
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER)
        with mock.patch(
            "suno.correspondence.ms_connect.can_manage_mail_ingest", return_value=False
        ):
            self.assertEqual(self.finish(sent), "forbidden")
        self.assertEqual(self.ms.requests, [])
        self.untouched()

    def test_only_the_manager_starts(self) -> None:
        with self.assertRaises(PermissionDenied):
            start_connection(self.c.ctx(self.c.contributor), self.account.pk, SESSION)
        with self.assertRaises(CorrespondenceRejected):
            start_connection(corr_world("Ajena").ctx(), self.account.pk, SESSION)
        with override_settings(SUNO_MS_CLIENT_ID=""), self.assertRaises(CorrespondenceRejected):
            start_connection(self.ctx, self.account.pk, SESSION)
        self.assertFalse(MailOAuthFlow.objects.exists())

    def test_purge(self) -> None:
        self.start()
        ctx = system_context(self.c.org.pk)
        self.assertEqual(purge_flows(ctx, older_than=timezone.now() - timedelta(days=1)), 0)
        MailOAuthFlow.objects.update(created_at=timezone.now() - timedelta(days=2))
        other = system_context(corr_world("Ajena").org.pk)
        limit = timezone.now() - timedelta(days=1)
        self.assertEqual(purge_flows(other, older_than=limit), 0)
        self.assertEqual(purge_flows(ctx, older_than=limit), 1)


class RejectedTests(ConnectTestCase):
    def test_what_microsoft_returns(self) -> None:
        cases = {
            "access_denied": "cancelled",
            "consent_required": "admin",
            "interaction_required": "admin",
            "server_error": "unavailable",
            "invalid_request": "failed",
            "<script>": "failed",
        }
        for error, expected in cases.items():
            with self.subTest(error=error):
                found = self.finish(
                    self.start(), error=error, error_description="AADSTS90094: texto"
                )
                self.assertEqual(found, expected)
        self.assertEqual(self.ms.requests, [])
        self.untouched()
        events = AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_CONNECTION_REJECTED)
        self.assertEqual(events.count(), len(cases))
        dumped = json.dumps([event.metadata for event in events])
        self.assertNotIn("AADSTS", dumped)
        self.assertNotIn("script", dumped)

    def test_another_account(self) -> None:
        self.ms.mail = self.ms.upn = "personal@otra.com"
        self.assertEqual(self.finish(self.start()), "wrong_account")
        self.untouched()

    def test_another_personal_account_does_not_ask_for_aliases(self) -> None:
        self.ms.tenant = CONSUMERS
        self.ms.upn = self.ms.mail = "otra@outlook.com"
        self.assertEqual(self.finish(self.start()), "wrong_account")
        self.assertFalse(self.ms.urls("proxyAddresses"))

    def test_bad_id_token(self) -> None:
        for change in ({"nonce": "otro"}, {"aud": "otra"}, {"iss": "https://x.co"}):
            with self.subTest(change=change):
                self.ms.claims = change
                self.assertEqual(self.finish(self.start()), "failed")
        self.ms.claims = {}
        self.ms.sign_with = "otra"
        self.assertEqual(self.finish(self.start()), "failed")
        self.untouched()

    def test_bad_code_and_app_credential(self) -> None:
        self.assertEqual(self.finish(self.start(), code="malo"), "failed")
        self.assertEqual(self.finish(self.start(), code=""), "failed")
        sent = self.start()
        with override_settings(SUNO_MS_CLIENT_SECRET="vencida"):
            self.assertEqual(self.finish(sent), "unavailable")
        self.untouched()

    def test_without_a_mailbox_or_a_refresh_token(self) -> None:
        self.ms.fail("mailFolders/inbox", 404, "MailboxNotEnabledForRESTAPI")
        self.assertEqual(self.finish(self.start()), "no_mailbox")
        self.ms.rotate = False
        self.assertEqual(self.finish(self.start()), "failed")
        self.untouched()

    def test_the_account_changed_meanwhile(self) -> None:
        sent = self.start()
        real = self.ms.transport

        def transport(method: str, url: str, **kwargs: Any) -> Any:
            MailAccount.objects.filter(pk=self.account.pk).update(address="nueva@constructora.com")
            return real(method, url, **kwargs)

        with mock.patch.object(self.ms, "transport", transport):
            self.assertEqual(self.finish(sent), "changed")
        self.untouched()

    def test_a_failure_leaves_a_connected_account_as_it_was(self) -> None:
        self.finish(self.start())
        before = bytes(self.reload().secret)
        self.assertEqual(self.finish(self.start(), error="access_denied"), "cancelled")
        account = self.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("active", before))

    def test_an_unexpected_failure_is_not_a_500(self) -> None:
        with mock.patch(
            "suno.correspondence.ms_connect.exchange_code", side_effect=RuntimeError("x")
        ):
            self.assertEqual(self.finish(self.start()), "failed")

    def test_nothing_secret_in_audit_or_logs(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.DEBUG)
        with self.assertLogs("suno", logging.DEBUG) as logs:
            sent = self.start()
            self.finish(sent)
            bad = self.start()
            self.finish(bad, code="codigo-malo")
        text = "\n".join(logs.output) + json.dumps(
            list(AuditEvent.objects.values_list("metadata", flat=True))
        )
        for value in (
            sent["state"], bad["state"], "codigo-", "renueva-", "acceso-", APP_KEY, SESSION,
        ):  # fmt: skip
            self.assertNotIn(value, text)


class ProbeAndLinkTests(ConnectTestCase):
    def probe(self, account: MailAccount | None = None) -> Any:
        return probe_microsoft(self.ctx, account or self.reload(), transport=self.ms.transport)

    def test_probe(self) -> None:
        self.assertIn("Conecta la cuenta", self.probe().error)
        self.finish(self.start())
        self.ms.add(message(1))
        before = bytes(self.reload().secret)
        found = self.probe()
        self.assertEqual((found.ok, found.folders), (True, ("Recibidos", "Enviados")))
        self.assertNotEqual(bytes(self.reload().secret), before)
        self.assertFalse(MailMessage.objects.exists())
        self.ms.fail("sentitems", 403)
        self.assertEqual(self.probe().folders, ("Recibidos",))
        self.ms.fail_token("invalid_grant")
        self.assertIn("vuelve a conectar", self.probe().error)
        self.assertEqual(self.reload().status, "active")

    def test_probe_has_the_same_limit_as_imap(self) -> None:
        """#180: también la prueba de Microsoft cuenta contra el límite del usuario."""
        self.finish(self.start())
        with (
            override_settings(RATE_LIMITS={"mail_probe:user": (0, 300)}),
            self.assertRaises(CorrespondenceRejected),
        ):
            self.probe()

    def test_a_network_failure_in_the_sent_folder_is_not_hidden(self) -> None:
        # Revisión de C3: solo «sin acceso» a Enviados se tolera; la red o el ritmo, no.
        self.finish(self.start())
        for status, text in ((503, "no respondió bien"), (429, "pidió esperar")):
            with self.subTest(status=status):
                self.ms.fail("sentitems", status)
                found = self.probe()
                self.assertFalse(found.ok)
                self.assertIn(text, found.error)

    def test_admin_link(self) -> None:
        self.assertIn("/organizations/v2.0/adminconsent?", admin_link(self.account))
        self.finish(self.start())
        self.assertIn(f"/{self.ms.tenant}/", admin_link(self.reload()))
        with override_settings(SUNO_PUBLIC_ORIGIN=""):
            self.assertEqual(admin_link(self.account), "")
