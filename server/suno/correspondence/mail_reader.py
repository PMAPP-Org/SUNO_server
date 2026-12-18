"""Lo que comparten los dos lectores de correo (correspondencia C3, spec 3.1).

Un **lector** sabe hablar con un proveedor: abre la sesión, dice qué carpetas lee (`cursors`) y
entrega los correos nuevos de una carpeta, de a uno y en orden (`items`). Lo demás es común y
vive en `mail_sync`: arriendo, presupuesto de tiempo y de bytes, deduplicación, clasificación,
radicación, cuarentena, espera creciente y pausa.

`items` es un generador y el avance depende de eso: cuando `mail_sync` pide el siguiente, el
anterior ya quedó guardado. Si la corrida se corta, el generador se cierra donde iba y no guarda
un avance que no ocurrió.

- `imap_reader.ImapReader`: C2, sin cambio de comportamiento.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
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

    def __init__(self, kind: str, message: str) -> None:
        self.kind = kind
        self.message = message
        super().__init__(message)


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
    size: int
    #: El `.eml` completo; `None` si ya no está.
    fetch: Callable[[], bytes | None]
    uidvalidity: int
    uid: int


class Reader(Protocol):
    @property
    def bytes_read(self) -> int: ...

    def cursors(self) -> list[MailFolderCursor]:
        """Las carpetas que se leen, en orden."""

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        """Los correos nuevos de la carpeta. `expired()` dice si se acabó el tiempo."""

    def close(self) -> None: ...
