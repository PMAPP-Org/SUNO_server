"""Microsoft Graph, solo lectura (correspondencia C3, spec 3.2 y 3.4).

- Todas las peticiones son `GET` a `graph.microsoft.com` con el token de acceso en la cabecera y
  `Prefer: IdType="ImmutableId"` (el id no cambia al mover el correo de carpeta).
- `@odata.nextLink` y `@odata.deltaLink` se siguen con ese mismo token, así que se comprueban
  antes: servidor, esquema y que apunten a los correos de una carpeta de ese buzón.
- Los errores salen con un tipo y un mensaje fijo. Al log van el estado y el código de Microsoft,
  nunca el texto ni la dirección (lleva el correo del buzón y las marcas de lectura).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, unquote, urlencode, urlsplit

from .eml import MAX_EML_BYTES
from .mail_reader import AUTH, NETWORK, PROTOCOL, ReaderError
from .mail_secrets import Secret
from .ms_http import GRAPH_HOST, UNEXPECTED, HttpResponse, MicrosoftHttp, json_object
from .ms_throttle import DOWN, THROTTLED, TRY_LATER, retry_after

__all__ = [
    "PAGE_SIZE",
    "AccessDenied",
    "GraphClient",
    "MessageUnavailable",
    "Page",
    "SyncReset",
    "graph_time",
    "is_messages_link",
]

logger = logging.getLogger(__name__)

ROOT = f"https://{GRAPH_HOST}/v1.0"
PAGE_SIZE = 50
#: Lo que hace falta para decidir sin descargar el correo.
SELECT = ",".join(
    (
        "id", "conversationId", "internetMessageId", "subject", "from", "toRecipients",
        "ccRecipients", "bccRecipients", "receivedDateTime", "sentDateTime", "isDraft",
        "internetMessageHeaders",
    )
)  # fmt: skip
REJECTED = "Microsoft rechazó el acceso al buzón."
#: Códigos con los que Graph dice que la marca de lectura ya no sirve (además de `410`).
_RESET = frozenset({"syncstatenotfound", "syncstateinvalid", "resyncrequired"})
_CODE = re.compile(r"^[A-Za-z0-9_.]{1,80}$")
#: `/v1.0/me/mailFolders/inbox/messages/delta`, o con paréntesis: `users('x')/mailFolders('y')`.
#: Los grupos son el buzón: `me`, `users/x` o `users('x')`.
_LINK = re.compile(
    r"/v1\.0/(?:(me)|users(?:/([^/'()]+)|\('([^/'()]+)'\)))"
    r"/mailfolders(?:/[^/'()]+|\('[^/'()]+'\))"
    r"/messages(?:/(?:microsoft\.graph\.)?delta(?:\(\))?)?",
    re.IGNORECASE,
)


class SyncReset(Exception):
    """Microsoft ya no reconoce el `deltaLink`: hay que volver a leer desde una fecha."""


class AccessDenied(Exception):
    """`403` o `404` del buzón o de la carpeta."""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(status)


class MessageUnavailable(Exception):
    """Microsoft no entrega **ese** correo (protegido o dañado): no es una falla de la cuenta."""


@dataclass(frozen=True)
class Page:
    rows: tuple[dict[str, Any], ...]
    #: La página siguiente, o vacío.
    next_link: str
    #: Solo en `delta` y en la última página: por dónde seguir la próxima vez.
    delta_link: str


def is_messages_link(url: str, mailbox: str = "") -> bool:
    """¿Es una página de correos de una carpeta **de este buzón** en Microsoft Graph?

    `mailbox` vacío: el de quien autorizó (`/me`). Si no, el buzón compartido: `users/<correo>` o
    `users('<correo>')`, sin distinguir mayúsculas y comparado ya decodificado (`%40` es `@`). El
    token de acceso sirve para todos los buzones que esa persona puede abrir, así que un enlace
    hacia otro buzón del mismo servidor tampoco se sigue (revisión de C3)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = unquote(parts.path)
    if parts.scheme != "https" or parts.netloc.lower() != GRAPH_HOST or ".." in path:
        return False
    found = _LINK.fullmatch(path)
    if found is None:
        return False
    me, plain, quoted = found.groups()
    if not mailbox:
        return me is not None
    return (plain or quoted or "").lower() == mailbox.lower()


def graph_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class GraphClient:
    """`mailbox` vacío: el buzón de quien autorizó (`/me`). Si no, un buzón compartido."""

    def __init__(self, http: MicrosoftHttp, access: Secret, mailbox: str = "") -> None:
        self.http = http
        self._access = access
        self.mailbox = mailbox
        self.base = f"{ROOT}/users/{quote(mailbox, safe='')}" if mailbox else f"{ROOT}/me"

    # --- Peticiones ---------------------------------------------------------------------

    def _get(self, url: str, *, limit: int | None = None) -> HttpResponse:
        headers = {
            "Authorization": f"Bearer {self._access}",
            "Prefer": f'IdType="ImmutableId", odata.maxpagesize={PAGE_SIZE}',
        }
        if limit is None:
            return self.http.request("GET", url, headers={**headers, "Accept": "application/json"})
        return self.http.request("GET", url, headers=headers, limit=limit)

    def _failure(self, response: HttpResponse) -> Exception:
        error = json_object(response).get("error")
        raw = str(error.get("code") or "") if isinstance(error, dict) else ""
        code = raw if _CODE.match(raw) else ""
        logger.warning("Microsoft Graph respondió %s %s.", response.status, code)
        wait = retry_after(response.headers)
        if response.status == 429 or (response.status == 503 and wait is not None):
            return ReaderError(THROTTLED, TRY_LATER, retry_after=wait, code=code)
        if response.status == 410 or code.lower() in _RESET:
            return SyncReset()
        if response.status == 401:
            return ReaderError(AUTH, REJECTED, code=code)
        if response.status in (403, 404):
            return AccessDenied(response.status)
        if response.status >= 500:
            return ReaderError(NETWORK, DOWN, retry_after=wait, code=code)
        return ReaderError(PROTOCOL, UNEXPECTED, code=code)

    def get_json(self, url: str) -> dict[str, Any]:
        response = self._get(url)
        if response.status != 200:
            raise self._failure(response)
        return json_object(response)

    # --- Correos ------------------------------------------------------------------------

    def messages_url(self, folder: str, since: datetime) -> str:
        """Los correos de una carpeta desde una fecha, del más viejo al más nuevo. Sin el tope de
        5000 que `$filter` tiene en `delta`."""
        return self._url(
            folder, "messages", since, {"$orderby": "receivedDateTime asc", "$top": str(PAGE_SIZE)}
        )

    def delta_url(self, folder: str, since: datetime) -> str:
        """El comienzo del seguimiento: después, solo los correos creados."""
        return self._url(folder, "messages/delta", since, {"changeType": "created"})

    def _url(self, folder: str, what: str, since: datetime, extra: dict[str, str]) -> str:
        query = {
            "$filter": f"receivedDateTime ge {graph_time(since)}",
            "$select": SELECT,
            **extra,
        }
        return f"{self.base}/mailFolders/{folder}/{what}?{urlencode(query, quote_via=quote)}"

    def page(self, url: str) -> Page:
        if not is_messages_link(url, self.mailbox):
            # También la marca guardada: se sigue con el token, así que se comprueba antes.
            raise ReaderError(PROTOCOL, UNEXPECTED)
        data = self.get_json(url)
        rows = data.get("value")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ReaderError(PROTOCOL, UNEXPECTED)
        return Page(
            rows=tuple(rows),
            next_link=self._link(data.get("@odata.nextLink")),
            delta_link=self._link(data.get("@odata.deltaLink")),
        )

    def _link(self, value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str) or not is_messages_link(value, self.mailbox):
            raise ReaderError(PROTOCOL, UNEXPECTED)
        return value

    def mime(self, message_id: str, *, patient: bool = True) -> bytes | None:
        """El `.eml` (`$value`), o `None` si ya no está. Un correo que Microsoft no entrega lanza
        `MessageUnavailable`; si la falla es del servidor, solo cuando `patient` es `False` (ya se
        intentó en varias corridas)."""
        url = f"{self.base}/messages/{quote(message_id, safe='')}/$value"
        response = self._get(url, limit=MAX_EML_BYTES)
        if response.status == 200:
            return response.body
        if response.status in (404, 410):
            return None
        failure = self._failure(response)
        if isinstance(failure, AccessDenied | SyncReset):
            raise MessageUnavailable
        if isinstance(failure, ReaderError):
            client_error = failure.kind == PROTOCOL
            if client_error or (failure.kind == NETWORK and not patient):
                raise MessageUnavailable
        raise failure

    def check_folder(self, folder: str) -> None:
        """Lee la carpeta (sin correos): comprueba el acceso al buzón."""
        self.get_json(f"{self.base}/mailFolders/{folder}?$select=id")

    def profile(self) -> dict[str, Any]:
        return self.get_json(f"{ROOT}/me?$select=mail,userPrincipalName")

    def aliases(self) -> tuple[str, ...]:
        """Las demás direcciones de una cuenta de empresa (`proxyAddresses`)."""
        found = self.get_json(f"{ROOT}/me?$select=proxyAddresses").get("proxyAddresses")
        rows = found if isinstance(found, list) else []
        return tuple(str(row)[5:].lower() for row in rows if str(row).lower().startswith("smtp:"))
