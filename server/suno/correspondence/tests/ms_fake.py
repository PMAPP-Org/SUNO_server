"""Microsoft simulado dentro del proceso, sin red (correspondencia C3, spec 7).

`FakeMicrosoft.transport` reemplaza a `ms_http.default_transport` y contesta lo que contestarían
`login.microsoftonline.com` (tokens y llaves) y `graph.microsoft.com` (`/me`, carpetas,
`messages`, `messages/delta` y `$value`). Firma los `id_token` con una llave RSA de prueba, rota
los tokens de renovación y anota cada petición en `requests`.

Los valores de prueba se arman en el momento para que gitleaks no los confunda con secretos.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit
from zoneinfo import ZoneInfo

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from suno.correspondence.eml import parse_headers
from suno.correspondence.mail_reader import MessageTooLarge
from suno.correspondence.ms_http import GRAPH_HOST, HttpResponse

from .test_ms_config import APP_ID, APP_KEY

TENANT = "-".join(("a" * 8, "b" * 4, "c" * 4, "d" * 4, "e" * 12))
OID = "-".join(("6" * 8, "7" * 4, "8" * 4, "9" * 4, "0" * 12))
CONSUMERS = "9188040d-6c67-4c5b-b112-36a304b66dad"
KID, CONSUMER_KID = "llave-empresa", "llave-personal"


@cache
def signing_key(name: str) -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class GraphMessage:
    id: str
    raw: bytes
    received: datetime
    conversation: str = "conv-1"
    draft: bool = False
    #: Graph no siempre devuelve las cabeceras de un enviado.
    with_headers: bool = True
    #: Estado de `$value` (p. ej. 403 en un correo protegido, 500 en uno dañado).
    mime_status: int = 200
    extra: dict[str, Any] = field(default_factory=dict)

    def metadata(self) -> dict[str, Any]:
        head = parse_headers(self.raw, tz=ZoneInfo("America/Bogota"))

        def people(found: Any) -> list[dict[str, Any]]:
            return [{"emailAddress": {"name": a.name, "address": a.email}} for a in found]

        data: dict[str, Any] = {
            "id": self.id,
            "conversationId": self.conversation,
            "internetMessageId": head.message_id,
            "subject": head.subject,
            "from": people([head.sender])[0] if head.sender else None,
            "toRecipients": people(head.to),
            "ccRecipients": people(head.cc),
            "bccRecipients": people(head.bcc),
            "receivedDateTime": self.received.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sentDateTime": (head.sent_at or self.received).isoformat(),
            "isDraft": self.draft,
        }
        if self.with_headers:
            data["internetMessageHeaders"] = [
                {"name": name, "value": value}
                for name, value in (
                    ("In-Reply-To", head.in_reply_to),
                    ("References", " ".join(head.references)),
                )
                if value
            ]
        return {**data, **self.extra}


def reply(status: int, data: Any, headers: dict[str, str] | None = None) -> HttpResponse:
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return HttpResponse(status=status, headers=headers or {}, body=body)


def error(status: int, code: str, headers: dict[str, str] | None = None) -> HttpResponse:
    return reply(status, {"error": {"code": code, "message": "texto de Microsoft"}}, headers)


@dataclass
class FakeMicrosoft:
    tenant: str = TENANT
    oid: str = OID
    mail: str = "obra@constructora.com"
    upn: str = "obra@constructora.com"
    aliases: tuple[str, ...] = ()
    #: Buzones compartidos a los que quien inició sesión tiene acceso.
    shared: set[str] = field(default_factory=set)
    #: `(buzón, carpeta)` → correos. El propio es `me`.
    folders: dict[tuple[str, str], list[GraphMessage]] = field(default_factory=dict)
    page_size: int = 50
    #: Tokens de renovación vigentes.
    valid_refresh: set[str] = field(default_factory=set)
    rotate: bool = True
    #: Cambios sobre las afirmaciones del `id_token`.
    claims: dict[str, Any] = field(default_factory=dict)
    nonce: str = ""
    kid: str = ""
    sign_with: str = ""
    #: Respuestas forzadas: `(parte de la dirección, respuesta)`; se gastan en orden.
    forced: list[tuple[str, HttpResponse]] = field(default_factory=list)
    requests: list[tuple[str, str, dict[str, str], dict[str, str]]] = field(default_factory=list)
    issued: int = 0
    access: set[str] = field(default_factory=set)
    #: Cambios que `delta` devuelve además de los correos nuevos (leído, borrado…).
    noise: list[dict[str, Any]] = field(default_factory=list)
    #: Qué correos se habían entregado al dar cada `deltaLink`.
    marks: dict[str, set[str]] = field(default_factory=dict)

    # --- Para las pruebas ---------------------------------------------------------------

    def add(self, message: GraphMessage, folder: str = "inbox", mailbox: str = "me") -> None:
        self.folders.setdefault((mailbox, folder), []).append(message)

    def force(self, part: str, response: HttpResponse, times: int = 1) -> None:
        self.forced += [(part, response)] * times

    def fail(
        self,
        part: str,
        status: int,
        code: str = "ErrorDePrueba",
        *,
        times: int = 1,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.force(part, error(status, code, headers), times)

    def fail_token(self, code: str, status: int = 400, numbers: tuple[int, ...] = ()) -> None:
        data: dict[str, Any] = {"error": code, "error_description": "AADSTS0: texto"}
        if numbers:
            data["error_codes"] = list(numbers)
        self.force("/token", reply(status, data))

    def urls(self, part: str = "") -> list[str]:
        return [unquote(url) for _m, url, _h, _b in self.requests if part in unquote(url)]

    def grant(self) -> str:
        """Un token de renovación vigente, como si la cuenta ya se hubiera conectado."""
        self.issued += 1
        found = f"renueva-{self.issued}"
        self.valid_refresh.add(found)
        return found

    # --- Servidor -----------------------------------------------------------------------

    def transport(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        body: bytes | None,
        limit: int,
        timeout: float,
        deadline: float,
    ) -> HttpResponse:
        form = {k: v[0] for k, v in parse_qs((body or b"").decode()).items()}
        self.requests.append((method, url, dict(headers), form))
        response = self._answer(url, headers, form)
        if len(response.body) > limit:
            raise MessageTooLarge(len(response.body))
        return response

    def _answer(self, url: str, headers: dict[str, str], form: dict[str, str]) -> HttpResponse:
        for index, (part, response) in enumerate(self.forced):
            if part in unquote(url):
                del self.forced[index]
                return response
        parts = urlsplit(url)
        if parts.hostname == GRAPH_HOST:
            return self._graph(parts.path, parts.query, headers)
        if parts.path.endswith("/token"):
            return self._token(form)
        if parts.path.endswith("/keys"):
            return reply(200, self.keys())
        return error(404, "NotFound")

    def keys(self) -> dict[str, Any]:
        found = []
        for kid, tenant in ((KID, "{tenantid}"), (CONSUMER_KID, CONSUMERS)):
            key = json.loads(RSAAlgorithm.to_jwk(signing_key(kid).public_key()))
            issuer = f"https://login.microsoftonline.com/{tenant}/v2.0"
            found.append(
                {"kty": "RSA", "use": "sig", "kid": kid, "n": key["n"], "e": key["e"],
                 "issuer": issuer}
            )  # fmt: skip
        return {"keys": found}

    def id_token(self) -> str:
        now = int(time.time())
        kid = self.kid or (CONSUMER_KID if self.tenant == CONSUMERS else KID)
        claims = {
            "aud": APP_ID, "iss": f"https://login.microsoftonline.com/{self.tenant}/v2.0",
            "iat": now, "nbf": now, "exp": now + 3600, "tid": self.tenant, "oid": self.oid,
            "sub": "sujeto", "nonce": self.nonce, "preferred_username": self.upn, "ver": "2.0",
            **self.claims,
        }  # fmt: skip
        return jwt.encode(
            claims, signing_key(self.sign_with or kid), algorithm="RS256", headers={"kid": kid}
        )

    def _token(self, form: dict[str, str]) -> HttpResponse:
        if form.get("client_id") != APP_ID or form.get("client_secret") != APP_KEY:
            return reply(401, {"error": "invalid_client", "error_codes": [7000215]})
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in self.valid_refresh:
                return reply(400, {"error": "invalid_grant", "error_codes": [700082]})
        elif form.get("code") != "codigo-bueno" or not form.get("code_verifier"):
            return reply(400, {"error": "invalid_grant", "error_codes": [54005]})
        access = f"acceso-{self.issued + 1}"
        self.access.add(access)
        data = {"access_token": access, "expires_in": 3599, "token_type": "Bearer"}
        if self.rotate:
            data["refresh_token"] = self.grant()
        if form["grant_type"] == "authorization_code":
            data["id_token"] = self.id_token()
        return reply(200, data)

    def _graph(self, path: str, query: str, headers: dict[str, str]) -> HttpResponse:
        if headers.get("Authorization", "").removeprefix("Bearer ") not in self.access:
            return error(401, "InvalidAuthenticationToken")
        params = {k: v[0] for k, v in parse_qs(query).items()}
        rest = path.removeprefix("/v1.0/")
        if rest == "me":
            if params.get("$select") == "proxyAddresses":
                return reply(200, {"proxyAddresses": [f"smtp:{a}" for a in self.aliases]})
            return reply(200, {"mail": self.mail, "userPrincipalName": self.upn})
        mailbox = "me"
        if rest.startswith("users/"):
            _users, owner, rest = rest.split("/", 2)
            mailbox = unquote(owner)
            if mailbox not in self.shared:
                return error(403, "ErrorAccessDenied")
        else:
            rest = rest.removeprefix("me/")
        pieces = rest.split("/")
        if pieces[0] == "messages":
            return self._mime(mailbox, unquote(pieces[1]))
        folder = pieces[1]
        if len(pieces) == 2:
            return reply(200, {"id": folder})
        base = f"https://{GRAPH_HOST}{path}"
        found = self.folders.get((mailbox, folder), [])
        if pieces[-1] == "delta":
            return self._delta(base, found, params)
        return self._list(base, found, params)

    def _mime(self, mailbox: str, message_id: str) -> HttpResponse:
        for (box, _folder), messages in self.folders.items():
            for message in messages:
                if box == mailbox and message.id == message_id:
                    if message.mime_status != 200:
                        return error(message.mime_status, "ErrorMime")
                    return reply(200, message.raw)
        return error(404, "ErrorItemNotFound")

    @staticmethod
    def _since(params: dict[str, str]) -> datetime:
        return datetime.fromisoformat(params["$filter"].removeprefix("receivedDateTime ge "))

    def _page(
        self, base: str, rows: list[dict[str, Any]], start: int, last: dict[str, str], tail: str
    ) -> HttpResponse:
        end = start + self.page_size
        data: dict[str, Any] = {"value": rows[start:end]}
        if end < len(rows):
            data["@odata.nextLink"] = f"{base}?$skiptoken={end}.{quote(tail)}"
        else:
            data.update(last)
        return reply(200, data)

    def _list(self, base: str, found: list[GraphMessage], params: dict[str, str]) -> HttpResponse:
        start, since = 0, None
        if "$skiptoken" in params:
            raw_start, raw = params["$skiptoken"].split(".", 1)
            start, since = int(raw_start), datetime.fromisoformat(raw)
        since = since or self._since(params)
        rows = [m.metadata() for m in sorted(found, key=lambda m: m.received)
                if m.received >= since]  # fmt: skip
        return self._page(base, rows, start, {}, since.isoformat())

    def _delta(self, base: str, found: list[GraphMessage], params: dict[str, str]) -> HttpResponse:
        """El `tail` de un `skiptoken` es la marca de donde partió la ronda, o su fecha."""
        start, tail = 0, ""
        if "$skiptoken" in params:
            raw_start, tail = params["$skiptoken"].split(".", 1)
            start = int(raw_start)
        elif "$deltatoken" in params:
            tail = params["$deltatoken"]
        else:
            tail = self._since(params).isoformat()
        if tail in self.marks:
            rows = [m.metadata() for m in found if m.id not in self.marks[tail]] + self.noise
        else:
            since = datetime.fromisoformat(tail)
            rows = [m.metadata() for m in found if m.received >= since]
        mark = f"marca{len(self.marks) + 1}"
        self.marks[mark] = {m.id for m in found}
        last = {"@odata.deltaLink": f"{base}?$deltatoken={mark}"}
        return self._page(base, rows, start, last, tail)
