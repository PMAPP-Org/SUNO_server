"""Lectura de un `.eml` (correspondencia C1, spec 3). Puro: recibe bytes y devuelve datos.

- `email` de la biblioteca estándar con `policy.default` (cabeceras RFC 2047 ya decodificadas).
- El cuerpo es el **texto plano**; si solo hay HTML, se pasa a texto quitando las etiquetas con
  `html.parser` (nunca `xml.etree`): el HTML del correo no se pinta nunca.
- Adjuntos: las subpartes que no son el cuerpo (`iter_attachments`). Un correo reenviado como
  adjunto (`message/rfc822`) se guarda como `.eml`.
- Límites: el `.eml` y cada adjunto, 25 MB; máximo 50 adjuntos. Se rechaza lo que no tenga
  `From` con una dirección y `Date` legible (la ingesta de C2 pasa `fallback_date`: sin `Date`
  válida usa la fecha de llegada).
- C2: `parse_headers` lee solo las cabeceras (lo que trae `BODY.PEEK[HEADER]`), con
  `In-Reply-To`, `References` y `Bcc`, para decidir antes de descargar el cuerpo.
- C3: Microsoft da esos datos como metadatos; `merge_headers` los completa con el `.eml`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from email import message_from_bytes, policy
from email.errors import MessageError
from email.message import EmailMessage, Message
from email.parser import BytesHeaderParser
from html.parser import HTMLParser
from typing import Any, cast

__all__ = [
    "MAX_ATTACHMENTS",
    "MAX_ATTACHMENT_BYTES",
    "MAX_BODY",
    "MAX_EML_BYTES",
    "Address",
    "EmailAttachment",
    "EmlRejected",
    "HeaderInfo",
    "ParsedEmail",
    "clean_file_name",
    "html_to_text",
    "merge_headers",
    "message_ids",
    "parse_eml",
    "parse_headers",
]

MAX_EML_BYTES = 25 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MAX_ATTACHMENTS = 50
#: El cuerpo va al resumen cuando el usuario no escribió uno (spec 3.2).
MAX_BODY = 5000
MAX_SUBJECT = 300
MAX_MESSAGE_ID = 998
MAX_FILE_NAME = 255
MAX_CONTENT_TYPE = 120
#: Cuántos `Message-ID` de `References` se miran como mucho (un hilo largo trae decenas).
MAX_REFERENCES = 50
_MESSAGE_IDS = re.compile(r"<[^<>\s]{1,996}>")
NOT_AN_EMAIL = "El archivo no es un correo: le falta el remitente (From) o la fecha (Date)."
#: `RecursionError`: un correo con miles de partes anidadas (regresión de la revisión de C1).
_PARSE_ERRORS = (
    MessageError,
    ValueError,
    TypeError,
    IndexError,
    LookupError,
    AttributeError,
    RecursionError,
)
_BLOCKS = frozenset(
    {"p", "div", "br", "li", "tr", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
     "blockquote", "pre", "hr", "section", "article", "header", "footer"}
)  # fmt: skip
_HIDDEN = frozenset({"script", "style", "head", "title", "template", "noscript"})
_SPACES = re.compile(r"\s+")


class EmlRejected(ValueError):
    """El archivo no se acepta; el mensaje es para el usuario."""


@dataclass(frozen=True)
class Address:
    name: str
    #: En minúscula.
    email: str

    @property
    def domain(self) -> str:
        return self.email.rsplit("@", 1)[-1]


@dataclass(frozen=True)
class EmailAttachment:
    name: str
    content_type: str
    data: bytes


@dataclass(frozen=True)
class ParsedEmail:
    sender: Address
    to: tuple[Address, ...]
    cc: tuple[Address, ...]
    subject: str
    #: `Date` en la fecha local de la organización.
    sent_on: date
    message_id: str
    body: str
    attachments: tuple[EmailAttachment, ...]
    #: C2: hilo y copia oculta (en Enviados).
    in_reply_to: str = ""
    references: tuple[str, ...] = ()
    bcc: tuple[Address, ...] = ()


@dataclass(frozen=True)
class HeaderInfo:
    """Las cabeceras ya analizadas, sin cuerpo (C2)."""

    sender: Address | None
    to: tuple[Address, ...]
    cc: tuple[Address, ...]
    bcc: tuple[Address, ...]
    subject: str
    message_id: str
    in_reply_to: str
    references: tuple[str, ...]
    #: `Date`, con zona; `None` si falta o no se entiende.
    sent_at: datetime | None

    @property
    def thread_ids(self) -> tuple[str, ...]:
        """`In-Reply-To` primero y luego `References` del más reciente al más viejo."""
        found: list[str] = []
        for value in (self.in_reply_to, *reversed(self.references)):
            if value and value not in found:
                found.append(value)
        return tuple(found)


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HIDDEN:
            self._hidden += 1
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            # En HTML un salto de línea es un espacio: las líneas salen de los bloques.
            self.parts.append(_SPACES.sub(" ", data))


def _tidy(text: str) -> str:
    """Espacios colapsados por línea; como mucho una línea en blanco seguida."""
    lines = [" ".join(line.replace("\xa0", " ").split()) for line in text.splitlines()]
    kept: list[str] = []
    for line in lines:
        if line or (kept and kept[-1]):
            kept.append(line)
    return "\n".join(kept).strip()


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    text = _tidy("".join(parser.parts))
    # Las líneas en blanco que dejan los bloques anidados no son párrafos del autor.
    return "\n".join(line for line in text.splitlines() if line)


def clean_file_name(name: str, fallback: str) -> str:
    """Sin ruta ni caracteres de control, a 255 caracteres."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip()
    return (base or fallback)[:MAX_FILE_NAME]


def _addresses(message: EmailMessage, header: str) -> tuple[Address, ...]:
    value = message.get(header)
    if value is None:
        return ()
    found: list[Address] = []
    for item in getattr(value, "addresses", ()):
        email = str(item.addr_spec or "").strip().lower()
        if "@" in email and email.rsplit("@", 1)[-1]:
            found.append(Address(name=str(item.display_name or "").strip(), email=email))
    return tuple(found)


def _moment(message: Message, tz: tzinfo) -> datetime | None:
    try:
        value = message.get("Date")
        moment = getattr(value, "datetime", None) if value is not None else None
    except _PARSE_ERRORS:
        return None
    if not isinstance(moment, datetime):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return moment


def _sent_on(message: EmailMessage, tz: tzinfo, fallback: date | None = None) -> date:
    moment = _moment(message, tz)
    if moment is None:
        if fallback is not None:
            return fallback
        raise EmlRejected(NOT_AN_EMAIL)
    return moment.astimezone(tz).date()


def message_ids(value: str, limit: int) -> tuple[str, ...]:
    """Los `<id@dominio>` de una cabecera `In-Reply-To` o `References`."""
    return tuple(_MESSAGE_IDS.findall(value)[:limit])


def _ids(message: Message, header: str, limit: int) -> tuple[str, ...]:
    try:
        value = str(message.get(header) or "")
    except _PARSE_ERRORS:
        return ()
    return message_ids(value, limit)


def merge_headers(message: HeaderInfo, metadata: HeaderInfo) -> HeaderInfo:
    """C3: las cabeceras del `.eml`, completadas con los metadatos del proveedor. Un enviado de
    Outlook no siempre trae `Bcc` en su MIME, y un borrador enviado puede no traer `Date`."""
    return HeaderInfo(
        sender=message.sender or metadata.sender,
        to=message.to or metadata.to,
        cc=message.cc or metadata.cc,
        bcc=message.bcc or metadata.bcc,
        subject=message.subject or metadata.subject,
        message_id=message.message_id or metadata.message_id,
        in_reply_to=message.in_reply_to or metadata.in_reply_to,
        references=message.references or metadata.references,
        sent_at=message.sent_at or metadata.sent_at,
    )


def parse_headers(data: bytes, *, tz: tzinfo) -> HeaderInfo:
    """Las cabeceras de un correo (o del `.eml` completo: el cuerpo se ignora). No rechaza: lo
    que no se entiende queda vacío."""
    try:
        message = cast(Message, BytesHeaderParser(policy=policy.default).parsebytes(data))
        senders = _addresses(cast(EmailMessage, message), "From")
        to = _addresses(cast(EmailMessage, message), "To")
        cc = _addresses(cast(EmailMessage, message), "Cc")
        bcc = _addresses(cast(EmailMessage, message), "Bcc")
        subject = " ".join(str(message.get("Subject") or "").split())[:MAX_SUBJECT]
        message_id = str(message.get("Message-ID") or "").strip()[:MAX_MESSAGE_ID]
    except _PARSE_ERRORS:
        return HeaderInfo(None, (), (), (), "", "", "", (), None)
    in_reply_to = _ids(message, "In-Reply-To", 1)
    return HeaderInfo(
        sender=senders[0] if senders else None,
        to=to,
        cc=cc,
        bcc=bcc,
        subject=subject,
        message_id=message_id,
        in_reply_to=in_reply_to[0] if in_reply_to else "",
        references=_ids(message, "References", MAX_REFERENCES),
        sent_at=_moment(message, tz),
    )


def _body(message: EmailMessage) -> tuple[str, Message | None]:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return "", None
    try:
        content = cast(EmailMessage, part).get_content()
    except _PARSE_ERRORS:
        return "", part
    text = str(content)
    body = html_to_text(text) if part.get_content_type() == "text/html" else _tidy(text)
    return body[:MAX_BODY], part


def _attachment(part: Message, number: int) -> EmailAttachment | None:
    content_type = part.get_content_type()[:MAX_CONTENT_TYPE]
    if part.get_content_maintype() == "message":
        inner: Any = part.get_payload(0)
        data = inner.as_bytes() if isinstance(inner, Message) else b""
        fallback = f"adjunto-{number:02d}.eml"
    else:
        raw = part.get_payload(decode=True)
        data = raw if isinstance(raw, bytes) else b""
        fallback = f"adjunto-{number:02d}"
    if not data:
        return None
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise EmlRejected(f"Un adjunto pesa más de {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.")
    name = clean_file_name(part.get_filename() or "", fallback)
    if content_type == "message/rfc822" and not name.lower().endswith(".eml"):
        name = f"{name[: MAX_FILE_NAME - 4]}.eml"
    return EmailAttachment(name=name, content_type=content_type, data=data)


def parse_eml(data: bytes, *, tz: tzinfo, fallback_date: date | None = None) -> ParsedEmail:
    if not data:
        raise EmlRejected("El archivo está vacío.")
    if len(data) > MAX_EML_BYTES:
        raise EmlRejected(f"El correo pesa más de {MAX_EML_BYTES // (1024 * 1024)} MB.")
    try:
        message = message_from_bytes(data, policy=policy.default)
        senders = _addresses(message, "From")
        if not senders:
            raise EmlRejected(NOT_AN_EMAIL)
        sent_on = _sent_on(message, tz, fallback_date)
        subject = " ".join(str(message.get("Subject") or "").split())[:MAX_SUBJECT]
        message_id = str(message.get("Message-ID") or "").strip()[:MAX_MESSAGE_ID]
        body, body_part = _body(message)
        attachments: list[EmailAttachment] = []
        for part in message.iter_attachments():
            if part is body_part:
                continue
            found = _attachment(part, len(attachments) + 1)
            if found is None:
                continue
            if len(attachments) == MAX_ATTACHMENTS:
                raise EmlRejected(f"El correo trae más de {MAX_ATTACHMENTS} adjuntos.")
            attachments.append(found)
        return ParsedEmail(
            sender=senders[0],
            to=_addresses(message, "To"),
            cc=_addresses(message, "Cc"),
            subject=subject,
            sent_on=sent_on,
            message_id=message_id,
            body=body,
            attachments=tuple(attachments),
            in_reply_to=next(iter(_ids(message, "In-Reply-To", 1)), ""),
            references=_ids(message, "References", MAX_REFERENCES),
            bcc=_addresses(message, "Bcc"),
        )
    except EmlRejected:
        raise
    except _PARSE_ERRORS as exc:
        raise EmlRejected(NOT_AN_EMAIL) from exc
