"""Lo que comparten los dos lectores de correo (correspondencia C3, spec 3.1).

Un **lector** sabe hablar con un proveedor: abre la sesión, dice qué carpetas lee (`cursors`) y
entrega los correos nuevos de una carpeta, de a uno y en orden (`items`). Lo demás es común y
vive en `mail_sync`: arriendo, presupuesto de tiempo y de bytes, deduplicación, clasificación,
radicación, cuarentena, espera creciente y pausa.

`items` es un generador y el avance depende de eso: cuando `mail_sync` pide el siguiente, el
anterior ya quedó guardado. Si la corrida se corta, el generador se cierra donde iba y no guarda
un avance que no ocurrió.

- `imap_reader.ImapReader`: C2, sin cambio de comportamiento.
- `graph_reader.GraphReader`: Microsoft Graph (C3).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Protocol

from suno.core.models import MailFolderCursor

from .eml import HeaderInfo

__all__ = [
    "AUTH",
    "NETWORK",
    "PROTOCOL",
    "TLS",
    "Item",
    "LeaseLost",
    "MessageTooLarge",
    "Reader",
    "ReaderError",
    "SyncReport",
]

#: Tipos de falla. Deciden la espera y la pausa (`mail_sync._mark_failure`).
AUTH = "auth"
NETWORK = "network"
TLS = "tls"
PROTOCOL = "protocol"


class ReaderError(Exception):
    """Falla del proveedor. `kind` decide la espera; `message` es seguro para mostrarlo: nunca
    lleva la respuesta cruda ni una credencial."""

    def __init__(
        self, kind: str, message: str, *, retry_after: timedelta | None = None, code: str = ""
    ) -> None:
        self.kind = kind
        self.message = message
        #: Lo que el proveedor pidió esperar (`Retry-After`), si lo dijo.
        self.retry_after = retry_after
        #: Código del proveedor (`invalid_grant`…), para decidir; no se muestra.
        self.code = code
        super().__init__(message)


class MessageTooLarge(Exception):
    """El correo pasa del tope: se supo al descargarlo (Graph no dice el tamaño antes)."""

    def __init__(self, size: int) -> None:
        self.size = size
        super().__init__(size)


class LeaseLost(Exception):
    """Otro proceso tomó la cuenta (el arriendo venció): esta corrida se detiene."""


@dataclass
class SyncReport:
    status: str = "ok"
    counts: dict[str, int] = field(default_factory=dict)
    partial: bool = False

    def add(self, kind: str) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1


@dataclass(frozen=True)
class Item:
    """Un correo por leer: lo que hace falta para decidir antes de descargarlo."""

    headers: HeaderInfo
    #: Bytes del correo; 0 si el proveedor no lo dice.
    size: int
    #: El `.eml` completo; `None` si ya no está. Puede lanzar `MessageTooLarge`.
    fetch: Callable[[], bytes | None]
    #: Identidad en IMAP…
    uidvalidity: int | None = None
    uid: int | None = None
    #: … o en Microsoft Graph (id inmutable). Exactamente una de las dos.
    external_id: str = ""
    conversation_id: str = ""
    #: `False`: `headers` sale de los metadatos del proveedor y se completa con el `.eml`.
    complete: bool = True
    #: `False`: los metadatos no traían las cabeceras del hilo (`In-Reply-To`, `References`).
    #: Microsoft puede omitirlas en Enviados; ignorar ese correo sin descargarlo sería decidir a
    #: ciegas (revisión de C3).
    thread_headers: bool = True


class Reader(Protocol):
    @property
    def bytes_read(self) -> int: ...

    def cursors(self) -> list[MailFolderCursor]:
        """Las carpetas que se leen, en orden."""
        ...

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        """Los correos nuevos de la carpeta. `expired()` dice si se acabó el tiempo."""
        ...

    def close(self) -> None: ...
