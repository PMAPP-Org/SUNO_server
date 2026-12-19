"""Lector de IMAP (correspondencia C2, spec 2; separado de `mail_sync` en C3).

Carpetas `INBOX` y la de enviados (`\\Sent` de `LIST`, la que eligió el gestor o un nombre
conocido, ⚑D17 de C2). `UIDVALIDITY` distinto: se vuelve a leer desde `since`. Hasta
`MAIL_SYNC_BATCH` UIDs por carpeta; lo demás, en la siguiente corrida.

El último UID lo avanza `mail_ingest` en la transacción de cada correo, no este módulo.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from zoneinfo import ZoneInfo

from django.conf import settings

from suno.core.context import RequestContext
from suno.core.models import MailAccount, MailFolderCursor, MailFolderRole
from suno.core.scoping import scoped_qs

from .eml import parse_headers
from .imap import MAX_LITERAL, Connector, Folder, ImapSession
from .mail_net import Resolver, resolve_target
from .mail_reader import Item, SyncReport
from .mail_secrets import decrypt_secret

__all__ = ["SENT_NAMES", "ImapReader", "open_imap_reader", "pick_sent_folder"]

#: Nombres de enviados que se prueban si el servidor no marca `\Sent` (⚑D17).
SENT_NAMES = (
    "sent",
    "sent items",
    "sent messages",
    "sent mail",
    "inbox.sent",
    "enviados",
    "elementos enviados",
    "[gmail]/sent mail",
    "[gmail]/enviados",
)


def pick_sent_folder(folders: list[Folder], chosen: str) -> str | None:
    """`\\Sent` (RFC 6154), luego la que eligió el gestor, luego un nombre conocido."""
    for folder in folders:
        if "\\sent" in folder.flags and "\\noselect" not in folder.flags:
            return folder.name
    names = {folder.name: folder for folder in folders if "\\noselect" not in folder.flags}
    if chosen and chosen in names:
        return chosen
    lowered = {name.lower(): name for name in names}
    for candidate in SENT_NAMES:
        if candidate in lowered:
            return lowered[candidate]
    return None


def _cursor(ctx: RequestContext, account: MailAccount, role: str, name: str) -> MailFolderCursor:
    cursor, created = scoped_qs(ctx, MailFolderCursor).get_or_create(
        account=account, role=role, defaults={"org_id": ctx.org_id, "name": name}
    )
    if not created and cursor.name != name:
        # Otra carpeta: se vuelve a leer desde `since` (la deduplicación evita repetir). No basta
        # con esperar otro UIDVALIDITY: dos carpetas pueden tenerlo igual (revisión de C2).
        cursor.name = name
        cursor.uidvalidity = None
        cursor.last_uid = 0
        cursor.save(update_fields=["name", "uidvalidity", "last_uid"])
    return cursor


class ImapReader:
    def __init__(self, ctx: RequestContext, account: MailAccount, session: ImapSession) -> None:
        self.ctx = ctx
        self.account = account
        self.session = session

    @property
    def bytes_read(self) -> int:
        return self.session.bytes_read

    def cursors(self) -> list[MailFolderCursor]:
        found = [_cursor(self.ctx, self.account, str(MailFolderRole.INBOX), "INBOX")]
        sent = pick_sent_folder(self.session.folders(), self.account.sent_folder)
        if sent is not None:
            found.append(_cursor(self.ctx, self.account, str(MailFolderRole.SENT), sent))
        return found

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        status = self.session.examine(cursor.name)
        if cursor.uidvalidity != status.uidvalidity:
            cursor.uidvalidity = status.uidvalidity
            cursor.last_uid = 0
            cursor.save(update_fields=["uidvalidity", "last_uid"])
        if status.exists == 0:
            return
        if status.uidnext is not None and status.uidnext <= cursor.last_uid + 1:
            return
        uids = self.session.search(cursor.last_uid, self.account.since)
        if len(uids) > int(settings.MAIL_SYNC_BATCH):
            uids, report.partial = uids[: int(settings.MAIL_SYNC_BATCH)], True
        tz = ZoneInfo(settings.TIME_ZONE)
        for head in self.session.fetch_headers(uids):
            yield Item(
                headers=parse_headers(head.header, tz=tz),
                size=head.size,
                fetch=self._fetcher(head.uid),
                uidvalidity=status.uidvalidity,
                uid=head.uid,
            )

    def _fetcher(self, uid: int) -> Callable[[], bytes | None]:
        def fetch() -> bytes | None:
            return self.session.fetch_message(uid)

        return fetch

    def close(self) -> None:
        self.session.close()


def open_imap_reader(
    ctx: RequestContext,
    account: MailAccount,
    *,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
) -> ImapReader:
    """Destino validado (SSRF), conexión cifrada y sesión de solo lectura."""
    password = decrypt_secret(account.pk, account.secret)
    target = resolve_target(account.host, account.port, account.security, resolver=resolver)
    session = ImapSession.open(
        target,
        account.username,
        password,
        timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
        connector=connector,
        # Plazo absoluto real (no el reloj de las pruebas): un servidor que gotea no
        # retiene el worker (revisión de C2).
        deadline=time.monotonic() + float(settings.MAIL_SYNC_HARD_LIMIT_SECONDS),
        max_bytes=int(settings.MAIL_SYNC_MAX_BYTES) + MAX_LITERAL,
    )
    return ImapReader(ctx, account, session)
