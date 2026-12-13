"""Cliente IMAP de la ingesta (correspondencia C2, spec 2), sobre `imaplib` de la biblioteca
estándar.

- El socket se abre a la IP ya validada (`mail_net.Target.ip`) y TLS verifica el nombre
  original (SNI). `security = starttls` exige la capacidad `STARTTLS`; sin ella no se sigue.
- Solo lectura: las carpetas se abren con `EXAMINE` y los correos se leen con `BODY.PEEK`, que
  no los marca como leídos. Nunca se manda `STORE`, `COPY`, `MOVE` ni `EXPUNGE`.
- `AUTHENTICATE PLAIN` (UTF-8) si el servidor lo ofrece; si no, `LOGIN`, que solo admite ASCII
  (⚑D13).
- Ningún literal del servidor pasa de `MAX_LITERAL` (25 MB y un margen): un servidor que mienta
  sobre el tamaño no agota la memoria del worker (⚑D8).
- Servidor hostil (revisión de C2): las cabeceras se piden con una lectura parcial
  (`BODY.PEEK[HEADER]<0.256K>`) y su literal no pasa de `MAX_HEADER`; cada respuesta no pasa de
  `MAX_RESPONSE` bytes y la sesión lleva la cuenta de lo leído (`bytes_read`), con un tope
  duro. Con `deadline`, un temporizador cierra el socket al vencer el plazo absoluto: un
  servidor que manda un byte cada 25 s no retiene el worker más allá de ese plazo.
- Los errores salen como `ImapError` con un **tipo** (`auth`, `network`, `tls`, `protocol`) y un
  mensaje fijo y seguro: nunca la respuesta cruda del servidor ni la contraseña.
"""

from __future__ import annotations

import imaplib
import re
import socket
import ssl
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from .eml import MAX_EML_BYTES
from .mail_net import Target, tls_context

__all__ = [
    "AUTH",
    "MAX_HEADER",
    "MAX_LITERAL",
    "MAX_RESPONSE",
    "NETWORK",
    "PROTOCOL",
    "TLS",
    "Connector",
    "Folder",
    "FolderStatus",
    "HeaderFetch",
    "ImapError",
    "ImapSession",
    "default_connector",
    "imap_date",
    "quote_mailbox",
]

AUTH = "auth"
NETWORK = "network"
TLS = "tls"
PROTOCOL = "protocol"
MAX_LITERAL = MAX_EML_BYTES + 256 * 1024
#: Lo que se lee de las cabeceras de un correo (lectura parcial de IMAP).
MAX_HEADER = 256 * 1024
#: Bytes de una respuesta (todas las líneas y literales de un comando).
MAX_RESPONSE = 32 * 1024 * 1024
FETCH_CHUNK = 50
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LIST = re.compile(
    rb'^\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.*)$', re.IGNORECASE
)
_LITERAL_END = re.compile(rb"\{\d+\}$")
_UID = re.compile(rb"\bUID (\d+)")
_SIZE = re.compile(rb"\bRFC822\.SIZE (\d+)")
_NEW_RESPONSE = re.compile(rb"^\d+ \(")

MESSAGES = {
    AUTH: "El servidor rechazó el usuario o la contraseña.",
    NETWORK: "No se pudo conectar con el servidor IMAP (red o tiempo de espera).",
    TLS: "No se pudo establecer una conexión cifrada y verificada con el servidor.",
    PROTOCOL: "El servidor IMAP respondió algo que SUNO no esperaba.",
}
NON_ASCII = "El servidor solo acepta contraseñas sin tildes ni eñes (no ofrece AUTHENTICATE PLAIN)."
NO_STARTTLS = "El servidor no ofrece STARTTLS: SUNO no se conecta sin cifrado."
LOGIN_DISABLED = "El servidor no permite iniciar sesión."
NO_FOLDER = "No se pudo abrir la carpeta en el servidor."
TOO_BIG = "El servidor mandó una respuesta demasiado grande."
TOO_SLOW = "El servidor tardó más que el tiempo máximo de una lectura: se cortó la conexión."


class ImapError(Exception):
    """Falla de IMAP. `kind` decide la espera; `message` es seguro para mostrarlo."""

    def __init__(self, kind: str, message: str | None = None) -> None:
        self.kind = kind
        self.message = message or MESSAGES[kind]
        super().__init__(self.message)


class _LiteralTooLarge(Exception):
    pass


class _DeadlineExceeded(Exception):
    pass


@dataclass(frozen=True)
class Folder:
    name: str
    #: En minúscula, con la barra (`\sent`, `\noselect`…).
    flags: frozenset[str]


@dataclass(frozen=True)
class FolderStatus:
    uidvalidity: int
    uidnext: int | None
    exists: int


@dataclass(frozen=True)
class HeaderFetch:
    uid: int
    size: int
    header: bytes


SocketFactory = Callable[[str, int, float], socket.socket]
#: `(target, timeout, deadline=None)`; `deadline` es un instante de `time.monotonic()`.
Connector = Callable[..., imaplib.IMAP4]


def _open_socket(ip: str, port: int, timeout: float) -> socket.socket:
    return socket.create_connection((ip, port), timeout)


class _Guarded(imaplib.IMAP4):
    """Socket a la IP validada, topes de tamaño (literal, respuesta y sesión) y plazo absoluto."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        ip: str,
        timeout: float,
        socket_factory: SocketFactory,
        deadline: float | None = None,
        max_bytes: int | None = None,
        ips: Sequence[str] = (),
    ) -> None:
        self._suno_ips = tuple(ips) if ips else (ip,)
        self._suno_socket_factory = socket_factory
        self._suno_deadline = deadline
        self._suno_expired = False
        self._suno_timer: threading.Timer | None = None
        self._suno_literal_cap = MAX_LITERAL
        self._suno_response = 0
        self._suno_total = 0
        self._suno_max_total = max_bytes
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout: float | None) -> socket.socket:
        sock = self._suno_connect(timeout or 30.0)
        if self._suno_deadline is not None:
            remaining = max(self._suno_deadline - time.monotonic(), 0.0)
            self._suno_timer = threading.Timer(remaining, self._suno_expire, args=(sock,))
            self._suno_timer.daemon = True
            self._suno_timer.start()
        return sock

    def _suno_connect(self, timeout: float) -> socket.socket:
        """Las IP validadas, en orden, hasta que una conecte (revisión de C2)."""
        failure: OSError | None = None
        for ip in self._suno_ips:
            try:
                return self._suno_socket_factory(ip, self.port, timeout)
            except OSError as exc:
                failure = exc
        raise failure or OSError("sin direcciones")

    def _suno_expire(self, sock: socket.socket) -> None:
        self._suno_expired = True
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            # El socket ya estaba cerrado: el plazo igual queda marcado como vencido.
            pass

    def suno_cancel_deadline(self) -> None:
        if self._suno_timer is not None:
            self._suno_timer.cancel()

    def suno_begin(self, literal_cap: int | None = None) -> None:
        """Antes de cada comando: el tope del literal y la cuenta de la respuesta."""
        self._suno_literal_cap = MAX_LITERAL if literal_cap is None else literal_cap
        self._suno_response = 0
        # Las respuestas sin pedir (EXISTS, FLAGS…) no se acumulan de un comando a otro.
        self.untagged_responses.clear()

    def _suno_check(self, received: int) -> None:
        if self._suno_expired or (
            self._suno_deadline is not None and time.monotonic() > self._suno_deadline
        ):
            raise _DeadlineExceeded
        self._suno_response += received
        self._suno_total += received
        if self._suno_response > MAX_RESPONSE or (
            self._suno_max_total is not None and self._suno_total > self._suno_max_total
        ):
            raise _LiteralTooLarge(self._suno_response)

    def read(self, size: int) -> bytes:
        if size > min(self._suno_literal_cap, MAX_LITERAL):
            raise _LiteralTooLarge(size)
        self._suno_check(0)
        data = super().read(size)
        self._suno_check(len(data))
        return data

    def readline(self) -> bytes:
        self._suno_check(0)
        line = super().readline()
        self._suno_check(len(line))
        return line


class _TlsIMAP4(_Guarded):
    """TLS implícito (993): el socket se envuelve antes del saludo, con el nombre original."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        ip: str,
        timeout: float,
        socket_factory: SocketFactory,
        context: ssl.SSLContext,
        deadline: float | None = None,
        max_bytes: int | None = None,
        ips: Sequence[str] = (),
    ) -> None:
        self._suno_context = context
        super().__init__(
            host, port, ip=ip, timeout=timeout, socket_factory=socket_factory,
            deadline=deadline, max_bytes=max_bytes, ips=ips,
        )  # fmt: skip

    def _create_socket(self, timeout: float | None) -> socket.socket:
        sock = super()._create_socket(timeout)
        return self._suno_context.wrap_socket(sock, server_hostname=self.host)


def default_connector(
    target: Target,
    timeout: float,
    *,
    socket_factory: SocketFactory = _open_socket,
    context: ssl.SSLContext | None = None,
    deadline: float | None = None,
    max_bytes: int | None = None,
) -> imaplib.IMAP4:
    """Conexión cifrada y verificada; con `starttls`, el `STARTTLS` antes de cualquier otra
    cosa."""
    tls = context or tls_context()
    if target.security == "ssl":
        return _TlsIMAP4(
            target.host,
            target.port,
            ip=target.ip,
            timeout=timeout,
            socket_factory=socket_factory,
            context=tls,
            deadline=deadline,
            max_bytes=max_bytes,
            ips=target.candidates,
        )
    conn = _Guarded(
        target.host, target.port, ip=target.ip, timeout=timeout, socket_factory=socket_factory,
        deadline=deadline, max_bytes=max_bytes, ips=target.candidates,
    )  # fmt: skip
    if "STARTTLS" not in conn.capabilities:
        _quiet_close(conn)
        raise ImapError(TLS, NO_STARTTLS)
    conn.starttls(ssl_context=tls)
    return conn


def _quiet_close(conn: imaplib.IMAP4) -> None:
    try:
        conn.shutdown()
    except (OSError, imaplib.IMAP4.error):
        # Cierre de cortesía: si la conexión ya se cayó no hay nada más que hacer.
        pass


def imap_date(day: date) -> str:
    """Fecha IMAP (`1-Dec-2026`), sin depender del idioma del sistema."""
    return f"{day.day}-{_MONTHS[day.month - 1]}-{day.year}"


def quote_mailbox(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(raw: bytes) -> bytes:
    if raw.startswith(b'"') and raw.endswith(b'"') and len(raw) >= 2:
        return raw[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
    return raw


def parse_list(data: Iterable[Any]) -> list[Folder]:
    """Respuestas de `LIST`: `(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"`. El nombre
    puede venir como literal (tupla de imaplib)."""
    folders: list[Folder] = []
    for item in data:
        literal: bytes | None = None
        if isinstance(item, tuple):
            line, literal = bytes(item[0]), bytes(item[1])
            line = _LITERAL_END.sub(b"", line).rstrip() + b" X"
        elif isinstance(item, bytes):
            line = item
        else:
            continue
        found = _LIST.match(line.strip())
        if found is None:
            continue
        raw = literal if literal is not None else _unquote(found.group("name").strip())
        flags = frozenset(
            flag.decode("ascii", "replace").lower() for flag in found["flags"].split()
        )
        folders.append(Folder(name=raw.decode("utf-8", "replace"), flags=flags))
    return folders


def parse_fetch(data: Iterable[Any]) -> list[tuple[bytes, bytes | None]]:
    """De lo que devuelve `imaplib` para `FETCH` a `(metadatos, literal)` por respuesta. Lo que
    va después de un literal (`UID 5)`) se suma a los metadatos de esa respuesta."""
    found: list[list[Any]] = []
    for item in data:
        if isinstance(item, tuple):
            found.append([bytes(item[0]), bytes(item[1])])
        elif isinstance(item, bytes):
            if _NEW_RESPONSE.match(item) or not found:
                found.append([item, None])
            else:
                found[-1][0] = found[-1][0] + b" " + item
    return [(meta, literal) for meta, literal in found]


def _guarded(kind: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Traduce las excepciones de red, TLS e IMAP a `ImapError`."""

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return function(*args, **kwargs)
            except ImapError:
                raise
            except _LiteralTooLarge as exc:
                raise ImapError(PROTOCOL, TOO_BIG) from exc
            except _DeadlineExceeded as exc:
                raise ImapError(NETWORK, TOO_SLOW) from exc
            except ssl.SSLError as exc:
                raise ImapError(TLS) from exc
            except (OSError, EOFError, imaplib.IMAP4.abort) as exc:
                raise ImapError(NETWORK) from exc
            except imaplib.IMAP4.error as exc:
                raise ImapError(kind) from exc
            except (UnicodeError, ValueError) as exc:
                # Una respuesta que no se entiende (bytes inválidos, un número que no lo es):
                # falla de protocolo, no un error inesperado (revisión de C2).
                raise ImapError(PROTOCOL) from exc

        return wrapper

    return decorate


class ImapSession:
    """Una sesión de solo lectura."""

    def __init__(self, conn: imaplib.IMAP4) -> None:
        self.conn = conn

    @classmethod
    @_guarded(NETWORK)
    def open(
        cls,
        target: Target,
        username: str,
        password: str,
        *,
        timeout: float,
        connector: Connector | None = None,
        deadline: float | None = None,
        max_bytes: int | None = None,
    ) -> ImapSession:
        """`deadline` (de `time.monotonic()`) corta la conexión al vencer; `max_bytes` es el
        tope duro de lo leído en la sesión."""
        extra: dict[str, Any] = {}
        if deadline is not None:
            extra["deadline"] = deadline
        if max_bytes is not None:
            extra["max_bytes"] = max_bytes
        connect = default_connector if connector is None else connector
        conn = connect(target, timeout, **extra)
        # `ImapSession(...)` y no `cls(...)`: con el decorador `_guarded`, CodeQL no ve la clase.
        session = ImapSession(conn)
        try:
            session._login(username, password)
        except BaseException:
            session.close()
            raise
        return session

    @_guarded(AUTH)
    def _login(self, username: str, password: str) -> None:
        capabilities = set(self.conn.capabilities)
        if "AUTH=PLAIN" in capabilities:
            try:
                # Sin una variable local con la contraseña en claro (revisión de C2).
                self.conn.authenticate(
                    "PLAIN", lambda _challenge: f"\0{username}\0{password}".encode()
                )
            except imaplib.IMAP4.error as exc:
                raise ImapError(_auth_kind(exc)) from exc
            return
        if "LOGINDISABLED" in capabilities:
            raise ImapError(AUTH, LOGIN_DISABLED)
        if not (username + password).isascii():
            raise ImapError(AUTH, NON_ASCII)
        try:
            self.conn.login(username, password)
        except imaplib.IMAP4.error as exc:
            raise ImapError(_auth_kind(exc)) from exc

    @_guarded(PROTOCOL)
    def folders(self) -> list[Folder]:
        self._begin()
        typ, data = self.conn.list()
        if typ != "OK":
            raise ImapError(PROTOCOL)
        return parse_list(data)

    @_guarded(PROTOCOL)
    def examine(self, name: str) -> FolderStatus:
        self._begin()
        typ, data = self.conn.select(quote_mailbox(name), readonly=True)
        if typ != "OK":
            raise ImapError(PROTOCOL, NO_FOLDER)
        validity = _number(self.conn.response("UIDVALIDITY")[1])
        if validity is None:
            raise ImapError(PROTOCOL)
        exists = _number(data) or 0
        return FolderStatus(
            uidvalidity=validity, uidnext=_number(self.conn.response("UIDNEXT")[1]), exists=exists
        )

    @_guarded(PROTOCOL)
    def search(self, after_uid: int, since: date) -> list[int]:
        """UIDs mayores que `after_uid` desde `since`. El filtro `> after_uid` se repite aquí:
        en IMAP `n:*` incluye siempre el último correo aunque su UID sea menor que `n`."""
        self._begin()
        typ, data = self.conn.uid("SEARCH", "UID", f"{after_uid + 1}:*", "SINCE", imap_date(since))
        if typ != "OK":
            raise ImapError(PROTOCOL)
        uids: set[int] = set()
        for chunk in data:
            if isinstance(chunk, bytes):
                uids.update(int(token) for token in chunk.split() if token.isdigit())
        return sorted(uid for uid in uids if uid > after_uid)

    @_guarded(PROTOCOL)
    def fetch_headers(self, uids: Sequence[int]) -> list[HeaderFetch]:
        found: dict[int, HeaderFetch] = {}
        for start in range(0, len(uids), FETCH_CHUNK):
            chunk = uids[start : start + FETCH_CHUNK]
            # Lectura parcial: un servidor no manda más de MAX_HEADER de cabeceras por correo; si
            # ignora el límite, el literal se rechaza (`_LiteralTooLarge`).
            self._begin(MAX_HEADER + 1024)
            typ, data = self.conn.uid(
                "FETCH",
                ",".join(str(uid) for uid in chunk),
                f"(UID RFC822.SIZE BODY.PEEK[HEADER]<0.{MAX_HEADER}>)",
            )
            if typ != "OK":
                raise ImapError(PROTOCOL)
            for meta, literal in parse_fetch(data):
                uid_match, size_match = _UID.search(meta), _SIZE.search(meta)
                if literal is None or uid_match is None:
                    continue
                uid = int(uid_match.group(1))
                size = int(size_match.group(1)) if size_match else len(literal)
                found[uid] = HeaderFetch(uid=uid, size=size, header=literal)
        return [found[uid] for uid in uids if uid in found]

    @_guarded(PROTOCOL)
    def fetch_message(self, uid: int) -> bytes | None:
        """El `.eml` completo, sin marcarlo como leído. `None` si ya no está."""
        self._begin()
        typ, data = self.conn.uid("FETCH", str(uid), "(UID BODY.PEEK[])")
        if typ != "OK":
            raise ImapError(PROTOCOL)
        for meta, literal in parse_fetch(data):
            found = _UID.search(meta)
            if literal is not None and found is not None and int(found.group(1)) == uid:
                return literal
        return None

    @property
    def bytes_read(self) -> int:
        return int(getattr(self.conn, "_suno_total", 0))

    def _begin(self, literal_cap: int | None = None) -> None:
        if isinstance(self.conn, _Guarded):
            self.conn.suno_begin(literal_cap)

    def close(self) -> None:
        try:
            self.conn.logout()
        except (OSError, EOFError, imaplib.IMAP4.error, _LiteralTooLarge, _DeadlineExceeded):
            _quiet_close(self.conn)
        finally:
            if isinstance(self.conn, _Guarded):
                self.conn.suno_cancel_deadline()


def _auth_kind(exc: Exception) -> str:
    """`[UNAVAILABLE]` (RFC 5530) es temporal: se trata como falla de red."""
    text = str(exc).upper()
    return NETWORK if "UNAVAILABLE" in text else AUTH


def _number(data: Any) -> int | None:
    for item in data or ():
        if isinstance(item, bytes) and item.strip().isdigit():
            return int(item.strip())
    return None
