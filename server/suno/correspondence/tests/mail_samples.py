"""Correos de prueba de la ingesta (C2), con CRLF como los entrega un servidor IMAP."""

from __future__ import annotations

from email.message import EmailMessage
from email.policy import SMTP


def eml(
    *,
    sender: str = "Ana Pérez <ana@interventoria.com>",
    to: str = "Obra <obra@constructora.com>",
    subject: str = "Solicitud de información",
    message_id: str = "<m1@interventoria.com>",
    in_reply_to: str = "",
    references: str = "",
    date_header: str = "Tue, 17 Mar 2026 10:00:00 -0500",
    body: str = "Solicitamos el informe de avance.",
    attachment: bytes | None = b"%PDF-1.4\n%%EOF\n",
) -> bytes:
    """Un correo de la interventoría con un PDF adjunto; cada cabecera se puede cambiar."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    if date_header:
        msg["Date"] = date_header
    if message_id:
        msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    if attachment is not None:
        msg.add_attachment(attachment, maintype="application", subtype="pdf", filename="oficio.pdf")
    return msg.as_bytes(policy=SMTP)
