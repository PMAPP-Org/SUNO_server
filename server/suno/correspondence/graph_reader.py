"""Lector de Microsoft 365 y Outlook (correspondencia C3, spec 3.2).

Dos fases por carpeta (⚑D6):

1. **Lo anterior:** `messages` desde `since`, del más viejo al más nuevo, hasta llegar al
   presente. No se empieza con `messages/delta` porque con `$filter` entrega **como mucho 5000
   correos** y un buzón con más perdería el resto en silencio. El avance es la fecha del último
   correo leído (`MailFolderCursor.read_from`).
2. **Lo nuevo:** `messages/delta` desde un día antes, con `changeType=created`. El avance es la
   dirección que devuelve Microsoft (`delta_link`).

Si Microsoft rechaza el `delta_link` (`410`, `syncStateNotFound`, o `403` al seguirlo en un buzón
compartido), se vuelve a la fase 1 desde un día antes de la última ronda **completa**. Nada se
pierde y la deduplicación evita repetir. Si el buzón compartido no admite `delta`, la cuenta se
queda en la fase 1: más lecturas, el mismo resultado.

El avance se guarda al terminar cada página. Si la corrida se corta a la mitad, la página se
repite: los correos ya guardados se saltan por su id.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Generator, Iterator
from datetime import datetime, timedelta
from datetime import time as clock_time
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import MailAccount, MailFolderCursor, MailFolderRole, MailMessage
from suno.core.scoping import scoped_qs

from .eml import MAX_MESSAGE_ID, MAX_REFERENCES, MAX_SUBJECT, Address, HeaderInfo, message_ids
from .mail_reader import PROTOCOL, Item, LeaseLost, ReaderError, SyncReport
from .mail_secrets import decrypt_secret
from .ms_config import MicrosoftConfig
from .ms_graph import AccessDenied, GraphClient, Page, SyncReset
from .ms_http import UNEXPECTED, MicrosoftHttp, Transport
from .ms_identity import refresh_tokens

__all__ = ["MAILBOX", "MAILBOX_LOST", "GraphReader", "metadata_headers", "open_graph_reader"]

logger = logging.getLogger(__name__)

#: Falla propia: el token sirve, pero el buzón ya no se puede leer. Pausa la cuenta y conserva el
#: token: «Reanudar» sirve cuando vuelve el acceso.
MAILBOX = "mailbox"
MAILBOX_LOST = "La persona que conectó la cuenta ya no tiene acceso a este buzón."
#: Revisión de C3: un 403 de Graph en el buzón propio no dice que el token haya muerto (lo dice el
#: servidor de tokens); puede ser una política del buzón o del administrador.
MAILBOX_DENIED = (
    "Microsoft negó el acceso a este buzón. Revisa el permiso en Microsoft y reanuda la cuenta, "
    "o vuelve a conectarla."
)
NO_MAILBOX = "Microsoft no encontró el buzón de esta cuenta."
#: Nombres fijos de Graph (no dependen del idioma del buzón).
FOLDERS = ((str(MailFolderRole.INBOX), "inbox"), (str(MailFolderRole.SENT), "sentitems"))
#: Cuánto se repite al pasar de una fase a otra: relojes distintos y entregas tardías.
MARGIN = timedelta(days=1)
#: Cuánto se repite entre dos corridas de la primera fase.
OVERLAP = timedelta(minutes=10)
MAX_EXTERNAL_ID = 1024
MAX_CONVERSATION_ID = 512
#: Con estas fallas seguidas, un correo que Microsoft no entrega se da por dañado.
GIVE_UP_AFTER = 3


def _addresses(value: Any) -> tuple[Address, ...]:
    found: list[Address] = []
    for item in value if isinstance(value, list) else [value]:
        data = item.get("emailAddress") if isinstance(item, dict) else None
        if not isinstance(data, dict):
            continue
        email = str(data.get("address") or "").strip().lower()
        if "@" in email and email.rsplit("@", 1)[-1]:
            found.append(Address(name=str(data.get("name") or "").strip(), email=email))
    return tuple(found)


def _moment(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def metadata_headers(row: dict[str, Any]) -> HeaderInfo:
    """Los metadatos de Graph como las cabeceras de C2. `In-Reply-To` y `References` solo vienen
    en `internetMessageHeaders`, que en un enviado puede faltar."""
    raw = row.get("internetMessageHeaders")
    named: dict[str, str] = {}
    for header in raw if isinstance(raw, list) else []:
        if isinstance(header, dict):
            named.setdefault(str(header.get("name")).lower(), str(header.get("value") or ""))
    senders = _addresses(row.get("from"))
    in_reply_to = message_ids(named.get("in-reply-to", ""), 1)
    return HeaderInfo(
        sender=senders[0] if senders else None,
        to=_addresses(row.get("toRecipients")),
        cc=_addresses(row.get("ccRecipients")),
        bcc=_addresses(row.get("bccRecipients")),
        subject=" ".join(str(row.get("subject") or "").split())[:MAX_SUBJECT],
        message_id=str(row.get("internetMessageId") or "").strip()[:MAX_MESSAGE_ID],
        in_reply_to=in_reply_to[0] if in_reply_to else "",
        references=message_ids(named.get("references", ""), MAX_REFERENCES),
        sent_at=_moment(row.get("sentDateTime")),
    )


class _Budget:
    """Los correos nuevos de una carpeta en esta corrida (`MAIL_SYNC_BATCH`)."""

    def __init__(self) -> None:
        self.seen = 0

    @property
    def spent(self) -> bool:
        return self.seen >= int(settings.MAIL_SYNC_BATCH)


class GraphReader:
    def __init__(
        self, ctx: RequestContext, account: MailAccount, client: GraphClient, started: datetime
    ) -> None:
        self.ctx = ctx
        self.account = account
        self.client = client
        #: Antes de la primera petición: lo recibido antes de esta hora ya está en Microsoft.
        self.started = started

    @property
    def bytes_read(self) -> int:
        return self.client.http.bytes_read

    def cursors(self) -> list[MailFolderCursor]:
        return [
            scoped_qs(self.ctx, MailFolderCursor).get_or_create(
                account=self.account,
                role=role,
                defaults={"org_id": self.ctx.org_id, "name": name},
            )[0]
            for role, name in FOLDERS
        ]

    def close(self) -> None:
        """Cada petición cierra su conexión: no queda nada abierto."""

    # --- Lectura ------------------------------------------------------------------------

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        budget = _Budget()
        if cursor.delta_link:
            try:
                yield from self._delta(cursor, cursor.delta_link, report, expired, budget)
            except (SyncReset, AccessDenied) as exc:
                logger.warning(
                    "Cuenta %s: Microsoft rechazó la marca de %s (%s); se lee por fecha.",
                    self.account.pk, cursor.role, type(exc).__name__,
                )  # fmt: skip
                back = cursor.read_from - MARGIN if cursor.read_from is not None else None
                self._save(cursor, delta_link="", read_from=back)
            else:
                return
        try:
            finished = yield from self._previous(cursor, report, expired, budget)
        except AccessDenied as exc:
            if self.account.is_shared and cursor.role == MailFolderRole.SENT:
                # Pueden haber compartido solo Recibidos: se sigue sin Enviados, como C2 cuando
                # no encuentra la carpeta (⚑D9).
                logger.warning("Cuenta %s: sin acceso a los enviados.", self.account.pk)
                return
            raise self._denied(exc) from exc
        except SyncReset as exc:
            raise ReaderError(PROTOCOL, UNEXPECTED) from exc
        if not finished:
            report.partial = True
            return
        url = self.client.delta_url(cursor.name, max(self._since(), self.started - MARGIN))
        try:
            yield from self._delta(cursor, url, report, expired, budget)
        except AccessDenied:
            # La carpeta se acaba de leer: lo que no se admite es `delta` (⚑D7).
            logger.warning("Cuenta %s: sin `delta` en %s.", self.account.pk, cursor.role)
        except SyncReset as exc:
            raise ReaderError(PROTOCOL, UNEXPECTED) from exc

    def _since(self) -> datetime:
        tz = ZoneInfo(settings.TIME_ZONE)
        return datetime.combine(self.account.since, clock_time.min, tzinfo=tz)

    def _previous(
        self,
        cursor: MailFolderCursor,
        report: SyncReport,
        expired: Callable[[], bool],
        budget: _Budget,
    ) -> Generator[Item, None, bool]:
        """Fase 1. Devuelve si llegó al presente."""
        before = cursor.read_from
        start = self._since() if before is None else max(self._since(), before - OVERLAP)
        url = self.client.messages_url(cursor.name, start)
        while url:
            page = self.client.page(url)
            yield from self._page(page, budget)
            received = [m for m in (_moment(r.get("receivedDateTime")) for r in page.rows) if m]
            latest = max([*received, *([cursor.read_from] if cursor.read_from else [])],
                         default=None)  # fmt: skip
            self._save(cursor, delta_link="", read_from=latest)
            # Solo se para si se avanzó: si no, la próxima corrida empezaría en el mismo sitio.
            moved = latest is not None and (before is None or latest > before)
            if page.next_link and (expired() or (budget.spent and moved)):
                return False
            url = page.next_link
        return True

    def _delta(
        self,
        cursor: MailFolderCursor,
        url: str,
        report: SyncReport,
        expired: Callable[[], bool],
        budget: _Budget,
    ) -> Iterator[Item]:
        """Fase 2. `read_from` solo avanza al completar la ronda."""
        while True:
            page = self.client.page(url)
            yield from self._page(page, budget)
            if page.delta_link:
                self._save(cursor, delta_link=page.delta_link, read_from=self.started)
                return
            if not page.next_link or page.next_link == url:
                raise ReaderError(PROTOCOL, UNEXPECTED)
            url = page.next_link
            self._save(cursor, delta_link=url, read_from=cursor.read_from)
            if expired() or budget.spent:
                report.partial = True
                return

    def _page(self, page: Page, budget: _Budget) -> Iterator[Item]:
        """Los correos de la página que no se conocen, del más viejo al más nuevo: `delta` no
        garantiza el orden y un hilo se arma desde su primer correo."""
        rows = [row for row in page.rows if "@removed" not in row and not row.get("isDraft")]
        ids = [self._id(row) for row in rows]
        known = set(
            scoped_qs(self.ctx, MailMessage)
            .filter(account=self.account, external_id__in=ids)
            .values_list("external_id", flat=True)
        )
        rows.sort(key=lambda row: str(row.get("receivedDateTime") or ""))
        for row in rows:
            external_id = self._id(row)
            if external_id in known:
                continue
            known.add(external_id)
            budget.seen += 1
            conversation = str(row.get("conversationId") or "")
            yield Item(
                headers=metadata_headers(row),
                size=0,
                fetch=self._fetcher(external_id),
                external_id=external_id,
                conversation_id=conversation if len(conversation) <= MAX_CONVERSATION_ID else "",
                complete=False,
                # Si la lista viene, aunque sin `In-Reply-To` ni `References`, Microsoft entregó
                # las cabeceras: el correo no responde a nada.
                thread_headers=isinstance(row.get("internetMessageHeaders"), list),
            )

    @staticmethod
    def _id(row: dict[str, Any]) -> str:
        value = row.get("id")
        if not isinstance(value, str) or not 0 < len(value) <= MAX_EXTERNAL_ID:
            raise ReaderError(PROTOCOL, UNEXPECTED)
        return value

    def _fetcher(self, external_id: str) -> Callable[[], bytes | None]:
        patient = self.account.failure_count < GIVE_UP_AFTER

        def fetch() -> bytes | None:
            return self.client.mime(external_id, patient=patient)

        return fetch

    def _save(
        self, cursor: MailFolderCursor, *, delta_link: str, read_from: datetime | None
    ) -> None:
        """Por consulta y no con `save()`: si el gestor cambió la cuenta, la fila ya no está."""
        cursor.delta_link, cursor.read_from = delta_link, read_from
        scoped_qs(self.ctx, MailFolderCursor).filter(pk=cursor.pk).update(
            delta_link=delta_link, read_from=read_from
        )

    def _denied(self, exc: AccessDenied) -> ReaderError:
        if self.account.is_shared:
            return ReaderError(MAILBOX, MAILBOX_LOST)
        if exc.status == 403:
            return ReaderError(MAILBOX, MAILBOX_DENIED)
        return ReaderError(PROTOCOL, NO_MAILBOX)


def open_graph_reader(
    ctx: RequestContext,
    account: MailAccount,
    config: MicrosoftConfig,
    *,
    save_token: Callable[[str], bool],
    started: datetime | None = None,
    transport: Transport | None = None,
) -> GraphReader:
    """Cambia el token de renovación por uno de acceso. El de renovación nuevo se guarda **antes**
    de leer: si el proceso muere después, la cuenta sigue funcionando."""
    http = MicrosoftHttp(
        timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
        # Plazo absoluto real, como en IMAP (no el reloj de las pruebas).
        deadline=time.monotonic() + float(settings.MAIL_SYNC_HARD_LIMIT_SECONDS),
        transport=transport,
    )
    current = decrypt_secret(account.pk, account.secret)
    tokens = refresh_tokens(http, config, refresh=current, shared=account.is_shared)
    if tokens.refresh and tokens.refresh != current and not save_token(tokens.refresh):
        raise LeaseLost
    client = GraphClient(http, tokens.access, account.address if account.is_shared else "")
    return GraphReader(ctx, account, client, started or timezone.now())
