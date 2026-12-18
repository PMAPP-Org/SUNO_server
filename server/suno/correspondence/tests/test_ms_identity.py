"""Correspondencia C3, spec 2.2: permisos pedidos, PKCE, cambio del código y validación del
`id_token` (firma, emisor, emisor de la llave, destinatario, vencimiento y `nonce`)."""

from __future__ import annotations

import base64
import hashlib
import time
import unittest
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt

from suno.correspondence.mail_reader import NETWORK, PROTOCOL, ReaderError
from suno.correspondence.mail_secrets import Secret
from suno.correspondence.ms_config import MicrosoftConfig
from suno.correspondence.ms_http import MicrosoftHttp
from suno.correspondence.ms_identity import (
    APP,
    PERMISSION,
    REFUSED,
    admin_consent_url,
    authorize_url,
    exchange_code,
    new_verifier,
    refresh_tokens,
    validate_id_token,
)
from suno.correspondence.ms_throttle import THROTTLED

from .ms_fake import (
    CONSUMER_KID,
    CONSUMERS,
    KID,
    OID,
    TENANT,
    FakeMicrosoft,
    reply,
    signing_key,
)
from .test_ms_config import APP_ID, APP_KEY, ORIGIN

CONFIG = MicrosoftConfig(client_id=APP_ID, client_secret=Secret(APP_KEY), origin=ORIGIN)
NONCE = "nonce-de-prueba"
VERIFIER = "v" * 43


def query(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


class AuthorizeTests(unittest.TestCase):
    def test_the_request(self) -> None:
        verifier = new_verifier()
        url = authorize_url(CONFIG, shared=False, state="s", nonce="n", verifier=verifier)
        self.assertTrue(
            url.startswith("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?")
        )
        sent = query(url)
        digest = hashlib.sha256(verifier.encode()).digest()
        self.assertEqual(
            sent["code_challenge"], base64.urlsafe_b64encode(digest).decode().rstrip("=")
        )
        self.assertEqual(
            (sent["code_challenge_method"], sent["prompt"], sent["response_mode"]),
            ("S256", "select_account", "query"),
        )
        self.assertEqual(
            sent["redirect_uri"], f"{ORIGIN}/plataforma/correspondencia/microsoft/retorno/"
        )
        self.assertNotIn(verifier, url)
        self.assertTrue(43 <= len(verifier) <= 128)

    def test_only_read_scopes_and_shared_only_when_needed(self) -> None:
        own = query(authorize_url(CONFIG, shared=False, state="s", nonce="n", verifier=VERIFIER))
        shared = query(authorize_url(CONFIG, shared=True, state="s", nonce="n", verifier=VERIFIER))
        self.assertEqual(
            own["scope"].split(),
            ["openid", "profile", "email", "offline_access", "User.Read", "Mail.Read"],
        )
        self.assertEqual(
            set(shared["scope"].split()) - set(own["scope"].split()), {"Mail.Read.Shared"}
        )
        for scope in (own["scope"], shared["scope"]):
            self.assertNotIn("Write", scope)
            self.assertNotIn("Send", scope)

    def test_admin_link(self) -> None:
        url = admin_consent_url(CONFIG, shared=True)
        self.assertTrue(
            url.startswith("https://login.microsoftonline.com/organizations/v2.0/adminconsent?")
        )
        self.assertIn("Mail.Read.Shared", query(url)["scope"])
        self.assertIn(f"/{TENANT}/", admin_consent_url(CONFIG, shared=False, tenant_id=TENANT))
        for bad in (CONSUMERS, "../x", ""):
            self.assertIn("/organizations/", admin_consent_url(CONFIG, shared=False, tenant_id=bad))


class IdentityTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.ms = FakeMicrosoft(nonce=NONCE)
        self.http = MicrosoftHttp(
            timeout=1, deadline=time.monotonic() + 60, transport=self.ms.transport
        )


class TokenTests(IdentityTestCase):
    def refresh(self, value: str = "el-token") -> Any:
        return refresh_tokens(self.http, CONFIG, refresh=value, shared=False)

    def test_exchange_and_refresh(self) -> None:
        tokens = exchange_code(
            self.http, CONFIG, code="codigo-bueno", verifier=VERIFIER, shared=False
        )
        sent = self.ms.requests[0][3]
        self.assertEqual(sent["redirect_uri"], CONFIG.redirect_uri)
        self.assertEqual(sent["code_verifier"], VERIFIER)
        self.assertNotIn(str(tokens.refresh), repr(tokens))
        self.assertNotEqual(self.refresh(tokens.refresh).refresh, tokens.refresh)

    def test_errors_by_code(self) -> None:
        cases = {
            "invalid_grant": PERMISSION,
            "interaction_required": PERMISSION,
            "consent_required": PERMISSION,
            "unauthorized_client": REFUSED,
            "access_denied": REFUSED,
            "login_required": REFUSED,
            "invalid_client": APP,
            "temporarily_unavailable": NETWORK,
            "invalid_scope": PROTOCOL,
        }
        for code, kind in cases.items():
            self.ms.fail_token(code)
            with (
                self.subTest(code=code),
                self.assertLogs("suno.correspondence.ms_identity") as logs,
                self.assertRaises(ReaderError) as caught,
            ):
                self.refresh()
            self.assertEqual((caught.exception.kind, caught.exception.code), (kind, code))
            self.assertNotIn("AADSTS", caught.exception.message)
            self.assertNotIn("el-token", "".join(logs.output))
            self.assertNotIn(APP_KEY, "".join(logs.output))

    def test_an_app_missing_or_disabled_is_a_failure_of_suno(self) -> None:
        # Revisión de C3: AADSTS700016 y compañía son de la app de SUNO (id equivocado, borrada o
        # desactivada en Entra), no de la cuenta: no pausan ni borran el token.
        for number in (70001, 700016, 7000112):
            self.ms.fail_token("unauthorized_client", numbers=(number,))
            with (
                self.subTest(number=number),
                self.assertLogs("suno.correspondence.ms_identity"),
                self.assertRaises(ReaderError) as caught,
            ):
                self.refresh()
            self.assertEqual(caught.exception.kind, APP)
        self.ms.fail_token("unauthorized_client", numbers=(50000,))
        with self.assertLogs("suno"), self.assertRaises(ReaderError) as caught:
            self.refresh()
        self.assertEqual(caught.exception.kind, REFUSED)

    def test_throttled_and_down(self) -> None:
        self.ms.force("/token", reply(429, {}, {"retry-after": "90"}))
        with self.assertLogs("suno"), self.assertRaises(ReaderError) as caught:
            self.refresh()
        self.assertEqual(caught.exception.kind, THROTTLED)
        self.assertEqual(getattr(caught.exception.retry_after, "seconds", 0), 90)
        self.ms.force("/token", reply(502, b"<html>"))
        with self.assertLogs("suno"), self.assertRaises(ReaderError) as caught:
            self.refresh()
        self.assertEqual(caught.exception.kind, NETWORK)


class IdTokenTests(IdentityTestCase):
    def check(self, raw: str | None = None) -> Any:
        token = self.ms.id_token() if raw is None else raw
        return validate_id_token(self.http, CONFIG, id_token=token, nonce=NONCE)

    def rejects(self, raw: str | None = None) -> None:
        with self.assertRaises(ReaderError) as caught:
            self.check(raw)
        self.assertEqual(caught.exception.code, "id_token")

    def test_company_and_personal_accounts(self) -> None:
        found = self.check()
        self.assertEqual((found.tenant_id, found.user_id), (TENANT, OID))
        self.ms.tenant = CONSUMERS
        self.assertEqual(self.check().tenant_id, CONSUMERS)

    def test_wrong_claims(self) -> None:
        login = "https://login.microsoftonline.com"
        cases: dict[str, dict[str, Any]] = {
            "nonce": {"nonce": "otro"},
            "destinatario": {"aud": "otra-app"},
            "vencido": {"exp": int(time.time()) - 600},
            "emisor de otro sitio": {"iss": "https://atacante.com/v2.0"},
            "emisor de otra organización": {"iss": f"{login}/{CONSUMERS}/v2.0"},
            "tid que no es un GUID": {"tid": "x/../y", "iss": f"{login}/x/../y/v2.0"},
            "oid que no es un GUID": {"oid": "admin"},
        }
        for name, claims in cases.items():
            with self.subTest(name=name):
                self.ms.claims = claims
                self.rejects()

    def test_missing_claims(self) -> None:
        for name in ("nonce", "tid", "oid", "exp"):
            claims = jwt.decode(self.ms.id_token(), options={"verify_signature": False})
            del claims[name]
            raw = jwt.encode(claims, signing_key(KID), algorithm="RS256", headers={"kid": KID})
            with self.subTest(name=name):
                self.rejects(raw)

    def test_a_wrong_signature(self) -> None:
        self.ms.sign_with = "otra"
        self.rejects()

    def test_the_personal_key_cannot_sign_for_a_company(self) -> None:
        """El emisor de la llave: la de las cuentas personales solo vale para ellas."""
        self.ms.kid = CONSUMER_KID
        self.rejects()

    def test_unknown_key_other_algorithm_and_garbage(self) -> None:
        self.ms.kid = "desconocida"
        self.rejects()
        symmetric = jwt.encode({"nonce": NONCE}, "k" * 32, algorithm="HS256", headers={"kid": KID})
        unsigned = jwt.encode({"nonce": NONCE}, "", algorithm="none", headers={"kid": KID})
        for raw in (symmetric, unsigned, "basura", ""):
            with self.subTest(raw=raw[:10]):
                self.rejects(raw)
