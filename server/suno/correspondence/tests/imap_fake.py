"""Un servidor IMAP4rev1 mínimo, en memoria y sin red, para las pruebas de la ingesta (C2).

Habla el protocolo de verdad sobre un `socket.socketpair()` desde un hilo, así que el cliente es
el `imaplib` real con las clases de producción (`imap._Guarded`, `imap._TlsIMAP4`): se prueban
el análisis de las respuestas, los literales y el tope de tamaño, no un doble de `imaplib`.

Lo que entiende: `CAPABILITY`, `NOOP`, `LOGIN`, `AUTHENTICATE PLAIN`, `STARTTLS` (responde `OK`
y sigue en claro: la prueba pasa un contexto TLS falso), `LIST`, `SELECT`/`EXAMINE`,
`UID SEARCH UID n:* SINCE d`, `UID FETCH` (`UID`, `RFC822.SIZE`, `BODY.PEEK[HEADER]`,
`BODY.PEEK[]`, y `BODY[]`/`RFC822`, que marcan `\\Seen` para detectar una lectura que no es
PEEK) y `LOGOUT`. Anota cada comando en `commands`.
"""

from __future__ import annotations

import base64
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from suno.correspondence import imap
from suno.correspondence.mail_net import Target

MONTHS = {m: i for i, m in enumerate(imap._MONTHS, start=1)}  # noqa: SLF001


@dataclass
class FakeMessage:
    data: bytes
    internal: date
    flags: set[str] = field(default_factory=set)
    #: Para simular un servidor que miente sobre el tamaño.
    size: int | None = None


@dataclass
class FakeFolder:
    uidvalidity: int = 1
    flags: tuple[str, ...] = ("\\HasNoChildren",)
    messages: dict[int, FakeMessage] = field(default_factory=dict)

    def add(self, uid: int, data: bytes, internal: date, **extra: Any) -> None:
        self.messages[uid] = FakeMessage(data=data, internal=internal, **extra)


@dataclass
class FakeMailbox:
    username: str = "obra@constructora.com"
    password: str = "clave-de-aplicacion"
    capabilities: tuple[str, ...] = ("IMAP4rev1", "AUTH=PLAIN")
    folders: dict[str, FakeFolder] = field(default_factory=lambda: {"INBOX": FakeFolder()})
    #: Texto del `NO` de un inicio de sesión fallido (RFC 5530).
    login_error: str = "[AUTHENTICATIONFAILED] Invalid credentials"
    #: Pone `UID n` después del literal (como hacen algunos servidores).
    uid_after_literal: bool = False
    #: Manda un `FETCH (FLAGS …)` sin pedirlo antes de cada respuesta de `UID FETCH`.
    unsolicited: bool = False
    #: Servidor hostil: segundos entre byte y byte de cada respuesta de `UID FETCH`.
    drip: float = 0.0
    #: Servidor hostil: ignora la lectura parcial `BODY.PEEK[HEADER]<0.N>` y manda todo.
    ignore_partial: bool = False
    commands: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def folder(self, name: str, **values: Any) -> FakeFolder:
        found = FakeFolder(**values)
        self.folders[name] = found
        return found


_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')


def _args(text: str) -> list[str]:
    return [
        q.replace('\\"', '"').replace("\\\\", "\\") if q or a == "" else a
        for q, a in _TOKEN.findall(text)
    ]


def _uid_set(text: str, existing: list[int]) -> list[int]:
    top = max(existing) if existing else 0
    found: set[int] = set()
    for part in text.split(","):
        if ":" in part:
            low_text, high_text = part.split(":", 1)
            low = top if low_text == "*" else int(low_text)
            high = top if high_text == "*" else int(high_text)
            low, high = min(low, high), max(low, high)
            found.update(uid for uid in existing if low <= uid <= high)
        else:
            uid = top if part == "*" else int(part)
            if uid in existing:
                found.add(uid)
    return sorted(found)


def _imap_date(text: str) -> date:
    day, month, year = text.split("-")
    return date(int(year), MONTHS[month], int(day))


class FakeImapServer(threading.Thread):
    def __init__(self, mailbox: FakeMailbox, sock: socket.socket) -> None:
        super().__init__(daemon=True)
        self.mailbox = mailbox
        self.sock = sock
        self.selected: FakeFolder | None = None
        self.readonly = False

    def send(self, data: bytes) -> None:
        self.sock.sendall(data)

    def send_fetch(self, data: bytes) -> None:
        if not self.mailbox.drip:
            self.send(data)
            return
        for index in range(len(data)):
            self.sock.sendall(data[index : index + 1])
            time.sleep(self.mailbox.drip)

    def line(self, text: str) -> None:
        self.send(text.encode() + b"\r\n")

    def run(self) -> None:
        reader = self.sock.makefile("rb")
        try:
            self.line("* OK Fake IMAP lista")
            while True:
                raw = reader.readline()
                if not raw:
                    return
                text = raw.decode("utf-8", "replace").rstrip("\r\n")
                tag, _, rest = text.partition(" ")
                command, _, tail = rest.partition(" ")
                with self.mailbox.lock:
                    self.mailbox.commands.append(rest)
                if not self.handle(tag, command.upper(), tail, reader):
                    return
        except OSError:
            return
        finally:
            reader.close()
            self.sock.close()

    def handle(self, tag: str, command: str, tail: str, reader: Any) -> bool:
        box = self.mailbox
        if command == "CAPABILITY":
            self.line("* CAPABILITY " + " ".join(box.capabilities))
            self.line(f"{tag} OK CAPABILITY listo")
        elif command == "NOOP":
            self.line(f"{tag} OK NOOP")
        elif command == "STARTTLS":
            self.line(f"{tag} OK Empieza TLS")
        elif command == "LOGIN":
            user, password = _args(tail)[:2]
            self._auth(tag, user, password)
        elif command == "AUTHENTICATE":
            self.send(b"+ \r\n")
            answer = reader.readline().strip()
            parts = base64.b64decode(answer).decode("utf-8").split("\0")
            self._auth(tag, parts[1], parts[2])
        elif command == "LIST":
            for name, item in box.folders.items():
                flags = " ".join(item.flags)
                quoted = name.replace("\\", "\\\\").replace('"', '\\"')
                self.line(f'* LIST ({flags}) "/" "{quoted}"')
            self.line(f"{tag} OK LIST listo")
        elif command in ("SELECT", "EXAMINE"):
            name = _args(tail)[0]
            folder = box.folders.get(name)
            if folder is None:
                self.line(f"{tag} NO No existe")
                return True
            self.selected, self.readonly = folder, command == "EXAMINE"
            uids = sorted(folder.messages)
            self.line(f"* {len(uids)} EXISTS")
            self.line("* 0 RECENT")
            self.line(f"* OK [UIDVALIDITY {folder.uidvalidity}] UIDs válidos")
            self.line(f"* OK [UIDNEXT {(uids[-1] if uids else 0) + 1}] Siguiente")
            mode = "READ-ONLY" if self.readonly else "READ-WRITE"
            self.line(f"{tag} OK [{mode}] {command} listo")
        elif command == "UID":
            self._uid(tag, tail)
        elif command == "LOGOUT":
            self.line("* BYE Hasta luego")
            self.line(f"{tag} OK LOGOUT listo")
            return False
        else:
            self.line(f"{tag} BAD Comando desconocido")
        return True

    def _auth(self, tag: str, user: str, password: str) -> None:
        box = self.mailbox
        if user == box.username and password == box.password:
            self.line(f"{tag} OK Bienvenido")
        else:
            self.line(f"{tag} NO {box.login_error}")

    def _uid(self, tag: str, tail: str) -> None:
        folder = self.selected
        if folder is None:
            self.line(f"{tag} BAD Sin carpeta")
            return
        sub, _, rest = tail.partition(" ")
        existing = sorted(folder.messages)
        if sub.upper() == "SEARCH":
            words = rest.split()
            uids = _uid_set(words[words.index("UID") + 1], existing)
            if "SINCE" in words:
                since = _imap_date(words[words.index("SINCE") + 1])
                uids = [uid for uid in uids if folder.messages[uid].internal >= since]
            self.line("* SEARCH " + " ".join(str(uid) for uid in uids))
            self.line(f"{tag} OK SEARCH listo")
            return
        uid_text, _, items = rest.partition(" ")
        items = items.upper()
        for number, uid in enumerate(existing, start=1):
            if uid not in _uid_set(uid_text, existing):
                continue
            message = folder.messages[uid]
            if self.mailbox.unsolicited:
                self.line(f"* {number} FETCH (FLAGS ())")
            if "BODY[]" in items.replace("BODY.PEEK[]", "") or "RFC822)" in items:
                message.flags.add("\\Seen")
            parts: list[bytes] = []
            if "RFC822.SIZE" in items:
                parts.append(f"RFC822.SIZE {message.size or len(message.data)}".encode())
            literal: tuple[bytes, bytes] | None
            partial = re.search(r"BODY\.PEEK\[HEADER\]<0\.(\d+)>", items)
            if "BODY.PEEK[HEADER]" in items:
                header = message.data.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                if partial is not None and not self.mailbox.ignore_partial:
                    literal = (b"BODY[HEADER]<0>", header[: int(partial.group(1))])
                else:
                    literal = (b"BODY[HEADER]", header)
            elif "BODY.PEEK[]" in items or "BODY[]" in items:
                literal = (b"BODY[]", message.data)
            else:
                literal = None
            uid_part = f"UID {uid}".encode()
            first: list[bytes] = [] if self.mailbox.uid_after_literal else [uid_part]
            head = b" ".join(first + parts)
            if literal is None:
                self.send_fetch(f"* {number} FETCH (".encode() + head + b")\r\n")
                continue
            prefix = (head + b" " if head else b"") + literal[0]
            self.send_fetch(
                f"* {number} FETCH (".encode()
                + prefix
                + b" {"
                + str(len(literal[1])).encode()
                + b"}\r\n"
                + literal[1]
            )
            tail_part = b" " + uid_part if self.mailbox.uid_after_literal else b""
            self.send_fetch(tail_part + b")\r\n")
        self.line(f"{tag} OK FETCH listo")


class FakeTls:
    """Un "contexto TLS" que no cifra: anota con qué nombre se envolvió el socket."""

    def __init__(self) -> None:
        self.server_hostnames: list[str | None] = []

    def wrap_socket(self, sock: socket.socket, server_hostname: str | None = None) -> Any:
        self.server_hostnames.append(server_hostname)
        return sock


class FakeNetwork:
    """Conecta el cliente de producción con un `FakeImapServer` por cada conexión."""

    def __init__(self, mailbox: FakeMailbox) -> None:
        self.mailbox = mailbox
        self.tls = FakeTls()
        self.connections: list[tuple[str, int]] = []

    def socket_factory(self, ip: str, port: int, timeout: float) -> socket.socket:
        self.connections.append((ip, port))
        client, server = socket.socketpair()
        client.settimeout(timeout)
        FakeImapServer(self.mailbox, server).start()
        return client

    def connector(self, target: Target, timeout: float, **extra: Any) -> Any:
        return imap.default_connector(
            target,
            timeout,
            socket_factory=self.socket_factory,
            context=self.tls,  # type: ignore[arg-type]
            **extra,
        )


def public_resolver(ip: str = "93.184.216.34") -> Any:
    """`getaddrinfo` falso que siempre resuelve a una IP pública."""

    def resolve(host: str, port: int, **_: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    return resolve
