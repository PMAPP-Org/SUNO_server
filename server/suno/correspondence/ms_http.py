"""Cliente HTTPS mínimo para Microsoft (correspondencia C3, spec 4, "Destinos fijos").

Sobre `http.client` de la biblioteca estándar (⚑D3):

- solo `https` y solo hacia `login.microsoftonline.com` y `graph.microsoft.com`, en el puerto
  443: estas peticiones llevan el secreto de la app o un token de acceso;
- **no sigue redirecciones** (`http.client` no lo hace) ni usa los proxys del entorno;
- tope de bytes por respuesta, también si el servidor no dice el tamaño;
- plazo **absoluto** por cliente: un temporizador cierra el socket al vencer, así una respuesta
  que gotea no retiene el worker ni la petición web (igual que `imap._Guarded`);
- los errores salen como `ReaderError` con un mensaje fijo, sin la dirección ni la respuesta.
"""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit

from .mail_net import tls_context
from .mail_reader import NETWORK, PROTOCOL, TLS, MessageTooLarge, ReaderError

__all__ = [
    "GRAPH_HOST",
    "JSON_LIMIT",
    "LOGIN_HOST",
    "HttpResponse",
    "MicrosoftHttp",
    "Transport",
    "default_transport",
    "json_object",
    "split_url",
]

LOGIN_HOST = "login.microsoftonline.com"
GRAPH_HOST = "graph.microsoft.com"
HOSTS = frozenset({LOGIN_HOST, GRAPH_HOST})
#: Una página de 50 correos con sus cabeceras pesa 1 o 2 MB.
JSON_LIMIT = 16 * 1024 * 1024
CHUNK = 64 * 1024
MAX_URL = 32 * 1024

UNREACHABLE = "No se pudo conectar con Microsoft (red o tiempo de espera)."
NOT_VERIFIED = "No se pudo establecer una conexión cifrada y verificada con Microsoft."
UNEXPECTED = "Microsoft respondió algo que SUNO no esperaba."


@dataclass(frozen=True)
class HttpResponse:
    status: int
    #: Nombres en minúscula.
    headers: Mapping[str, str]
    #: Fuera del `repr`: puede traer tokens.
    body: bytes = field(repr=False)


#: `(method, url, headers, body, limit, timeout, deadline) -> HttpResponse`. Las pruebas pasan
#: otro que contesta dentro del proceso.
Transport = Callable[..., HttpResponse]


def split_url(url: str) -> tuple[str, str]:
    """`(host, ruta con consulta)` de una dirección permitida; si no lo es, `ReaderError`."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ReaderError(PROTOCOL, UNEXPECTED) from exc
    allowed = (
        len(url) <= MAX_URL
        and url.isascii()
        and url.isprintable()
        and " " not in url
        and parts.scheme == "https"
        and parts.hostname in HOSTS
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and not parts.fragment
        and parts.path.startswith("/")
    )
    if not allowed:
        raise ReaderError(PROTOCOL, UNEXPECTED)
    return str(parts.hostname), parts.path + (f"?{parts.query}" if parts.query else "")


def _connection(host: str, timeout: float) -> http.client.HTTPConnection:
    # Contexto explícito: certificado y nombre verificados y TLS >= 1.2 (`mail_net.tls_context`).
    # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected
    return http.client.HTTPSConnection(host, 443, timeout=timeout, context=tls_context())


def _expire(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        # Ya estaba cerrado: no hay nada que cortar.
        return


def default_transport(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str],
    body: bytes | None,
    limit: int,
    timeout: float,
    deadline: float,
    connection: Callable[[str, float], http.client.HTTPConnection] = _connection,
) -> HttpResponse:
    """Una petición, una conexión. `deadline` es un instante de `time.monotonic()`."""
    host, path = split_url(url)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ReaderError(NETWORK, UNREACHABLE)
    conn = connection(host, min(timeout, remaining))
    timer: threading.Timer | None = None
    try:
        conn.connect()
        timer = threading.Timer(max(deadline - time.monotonic(), 0.0), _expire, args=(conn.sock,))
        timer.daemon = True
        timer.start()
        conn.request(method, path, body=body, headers=dict(headers))
        response = conn.getresponse()
        declared = response.getheader("Content-Length") or ""
        if declared.isdigit() and int(declared) > limit:
            raise MessageTooLarge(int(declared))
        parts: list[bytes] = []
        size = 0
        while chunk := response.read(CHUNK):
            size += len(chunk)
            if size > limit:
                raise MessageTooLarge(size)
            parts.append(chunk)
        if time.monotonic() > deadline:
            raise ReaderError(NETWORK, UNREACHABLE)
        found = {name.lower(): value for name, value in response.getheaders()}
        return HttpResponse(status=response.status, headers=found, body=b"".join(parts))
    except ssl.SSLError as exc:
        raise ReaderError(TLS, NOT_VERIFIED) from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise ReaderError(NETWORK, UNREACHABLE) from exc
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()


class MicrosoftHttp:
    """Las peticiones de una corrida o de una conexión: comparten el plazo y la cuenta de bytes."""

    def __init__(
        self, *, timeout: float, deadline: float, transport: Transport | None = None
    ) -> None:
        self.timeout = timeout
        self.deadline = deadline
        self.transport = transport or default_transport
        self.bytes_read = 0

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        limit: int = JSON_LIMIT,
    ) -> HttpResponse:
        split_url(url)
        try:
            response = self.transport(
                method,
                url,
                headers={"User-Agent": "SUNO", **(headers or {})},
                body=body,
                limit=limit,
                timeout=self.timeout,
                deadline=self.deadline,
            )
        except MessageTooLarge as exc:
            # Lo que se alcanzó a leer antes de cortar también gasta el tope de la corrida.
            self.bytes_read += min(exc.size, limit)
            raise
        self.bytes_read += len(response.body)
        return response

    def post_form(self, url: str, values: Mapping[str, str]) -> HttpResponse:
        return self.request(
            "POST",
            url,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            body=urlencode(values).encode("ascii"),
        )


def json_object(response: HttpResponse) -> dict[str, Any]:
    """El cuerpo como objeto JSON; vacío si no lo es."""
    try:
        data = json.loads(response.body)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}
