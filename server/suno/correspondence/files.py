"""Soportes de la correspondencia (spec 1.3 y 3, ⚑D8–⚑D10 y ⚑D22).

Carga en dos pasos **sin método nuevo en el puerto `BlobStore`**:

1. **Subir:** se leen los bytes de la petición (máx. 25 MB), se reconoce el original (`.eml`,
   `.msg` o PDF), se analiza el `.eml` y se sube cada archivo con `put_blob` **sin** crear la fila
   `Blob`. Sus huellas viajan firmadas en el formulario (`sign_upload`: 1 h, `nonce` de un uso).
2. **Radicar:** `verify_staged` comprueba con `head` que cada objeto sigue en el almacén (fuera de
   la transacción: es I/O) y `register_staged` crea las filas `Blob` dentro de ella.

Lo subido y nunca radicado no tiene fila `Blob`: lo borra el GC de siempre
(`attachments.services.collect_unconfirmed_uploads`, 24 h). **No autoriza**: quien llama ya
comprobó la política.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.http import Http404

from suno.attachments import validation
from suno.attachments.blobstore import BlobStore, ObjectNotFound, normalize_sha256
from suno.attachments.services import register_server_upload
from suno.attachments.storage import get_blob_store
from suno.attachments.web import Upload, sniff_mime
from suno.core.context import RequestContext
from suno.core.models import (
    OCTET_STREAM,
    Blob,
    Communication,
    CommunicationFile,
    CommunicationFormToken,
    FileRole,
    Project,
)
from suno.core.policies import can_read_correspondence
from suno.core.scoping import blob_registry, scoped_qs

from .common import CorrespondenceRejected
from .eml import MAX_EML_BYTES, EmlRejected, ParsedEmail, clean_file_name, parse_eml

__all__ = [
    "ACCEPT_ORIGINAL",
    "Staged",
    "StagedFile",
    "UploadToken",
    "download_name",
    "download_url",
    "load_upload",
    "original_kind",
    "register_staged",
    "sign_upload",
    "stage_email",
    "stage_original",
    "verify_staged",
]

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
KIND_EML = "eml"
KIND_MSG = "msg"
KIND_PDF = "pdf"
ORIGINAL_CONTENT_TYPES = {
    KIND_EML: "message/rfc822",
    KIND_MSG: "application/vnd.ms-outlook",
    KIND_PDF: "application/pdf",
}
#: Para el `accept` del `<input type="file">`.
ACCEPT_ORIGINAL = ".eml,.msg,.pdf,message/rfc822,application/vnd.ms-outlook,application/pdf"
TOKEN_SALT = "suno.correspondence.upload"  # nosec B105: sal de `signing`, no es una contraseña
#: Una hora, como las vistas previas de importación (ADR-0036); muy por debajo de las 24 h del GC.
TOKEN_MAX_AGE = 3600
MAX_CONTENT_TYPE = 120
EXPIRED = "La carga del archivo venció: vuelve a subirlo."
BAD_TOKEN = "El formulario no es válido: vuelve a empezar."  # nosec B105: mensaje para el usuario
_EXTENSION = re.compile(r"^[a-z0-9]{1,8}$")


@dataclass(frozen=True)
class StagedFile:
    role: str
    sha256: str
    size: int
    #: El de la fila `Blob`: de la lista blanca si los bytes casan; si no, `OCTET_STREAM`.
    mime: str
    name: str
    content_type: str

    def as_list(self) -> list[Any]:
        return [self.role, self.sha256, self.size, self.mime, self.name, self.content_type]

    @classmethod
    def from_list(cls, row: Sequence[Any]) -> StagedFile:
        role, sha256, size, mime, name, content_type = row
        if role not in FileRole.values or int(size) < 1:
            raise ValueError("Fila de archivo inválida.")
        if mime != OCTET_STREAM and not validation.is_allowed_mime(mime):
            raise ValueError("MIME inválido.")
        return cls(
            role=str(role),
            sha256=normalize_sha256(str(sha256)),
            size=int(size),
            mime=str(mime),
            name=clean_file_name(str(name), "archivo"),
            content_type=str(content_type)[:MAX_CONTENT_TYPE],
        )


@dataclass(frozen=True)
class Staged:
    kind: str
    files: tuple[StagedFile, ...]
    parsed: ParsedEmail | None


@dataclass(frozen=True)
class UploadToken:
    nonce: str
    files: tuple[StagedFile, ...]
    message_id: str
    #: C2: el `MailMessage` de la bandeja que se está radicando ("" si no viene de ella).
    mail_message: str = ""


def _read(upload: Upload, limit: int) -> bytes:
    size = upload.size or 0
    too_big = f"El archivo pesa más de {limit // (1024 * 1024)} MB."
    if size <= 0:
        raise CorrespondenceRejected(["El archivo está vacío."])
    if size > limit:
        raise CorrespondenceRejected([too_big])
    data = b"".join(upload.chunks())
    if len(data) > limit:
        raise CorrespondenceRejected([too_big])
    return data


def original_kind(name: str, data: bytes) -> str:
    """⚑D10: PDF por sus bytes; `.msg` por extensión y firma OLE; `.eml` por extensión (y luego
    porque se analiza)."""
    extension = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if data.startswith(b"%PDF-"):
        return KIND_PDF
    if extension == "msg" and data.startswith(OLE_MAGIC):
        return KIND_MSG
    if extension == "eml":
        return KIND_EML
    raise CorrespondenceRejected(["El original debe ser un correo (.eml o .msg) o un PDF."])


def _stage(data: bytes, *, role: str, name: str, content_type: str, store: BlobStore) -> StagedFile:
    sha256 = hashlib.sha256(data).hexdigest()
    mime = sniff_mime(data[: validation.SNIFF_LENGTH]) or OCTET_STREAM
    if not blob_registry().filter(pk=sha256).exists():
        handle, path = tempfile.mkstemp(prefix="suno-correspondencia-")
        try:
            with os.fdopen(handle, "wb") as target:
                target.write(data)
            store.put_blob(sha256=sha256, path=path, size=len(data), mime=mime)
        finally:
            os.unlink(path)
    return StagedFile(
        role=role,
        sha256=sha256,
        size=len(data),
        mime=mime,
        name=name,
        content_type=content_type[:MAX_CONTENT_TYPE],
    )


def stage_email(
    data: bytes, parsed: ParsedEmail | None, *, store: BlobStore | None = None
) -> tuple[StagedFile, ...]:
    """C2: el `.eml` leído por IMAP (y, si se pudo analizar, sus anexos) al almacén, sin fila
    `Blob` todavía: la ingesta la crea dentro de la transacción del correo."""
    blob_store = store or get_blob_store()
    staged = [
        _stage(
            data,
            role=str(FileRole.ORIGINAL),
            name="correo.eml",
            content_type=ORIGINAL_CONTENT_TYPES[KIND_EML],
            store=blob_store,
        )
    ]
    for attachment in parsed.attachments if parsed is not None else ():
        staged.append(
            _stage(
                attachment.data,
                role=str(FileRole.ATTACHMENT),
                name=attachment.name,
                content_type=attachment.content_type,
                store=blob_store,
            )
        )
    return tuple(staged)


def stage_original(upload: Upload, name: str, *, store: BlobStore | None = None) -> Staged:
    """Paso 1: el original (y, si es un `.eml`, sus anexos) queda en el almacén sin `Blob`."""
    data = _read(upload, MAX_EML_BYTES)
    kind = original_kind(name, data)
    parsed: ParsedEmail | None = None
    if kind == KIND_EML:
        try:
            parsed = parse_eml(data, tz=ZoneInfo(settings.TIME_ZONE))
        except EmlRejected as exc:
            raise CorrespondenceRejected([str(exc)]) from exc
    blob_store = store or get_blob_store()
    staged = [
        _stage(
            data,
            role=str(FileRole.ORIGINAL),
            name=clean_file_name(name, f"original.{kind}"),
            content_type=ORIGINAL_CONTENT_TYPES[kind],
            store=blob_store,
        )
    ]
    for attachment in parsed.attachments if parsed is not None else ():
        staged.append(
            _stage(
                attachment.data,
                role=str(FileRole.ATTACHMENT),
                name=attachment.name,
                content_type=attachment.content_type,
                store=blob_store,
            )
        )
    return Staged(kind=kind, files=tuple(staged), parsed=parsed)


def sign_upload(
    ctx: RequestContext,
    project: Project,
    staged: Sequence[StagedFile] = (),
    *,
    message_id: str = "",
    mail_message: str = "",
) -> str:
    """El token del formulario de radicación, también al empezar en blanco (⚑D8). Desde la
    bandeja de C2 lleva además el `MailMessage` que se radica."""
    payload = {
        "org": str(ctx.org_id),
        "user": str(ctx.user_id),
        "project": str(project.pk),
        "nonce": secrets.token_urlsafe(24),
        "files": [item.as_list() for item in staged],
        "message_id": message_id,
        "mail": mail_message,
    }
    return signing.dumps(payload, salt=TOKEN_SALT, compress=True)


def load_upload(ctx: RequestContext, project: Project, token: str) -> UploadToken:
    try:
        payload = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.SignatureExpired as exc:
        raise CorrespondenceRejected([EXPIRED]) from exc
    except signing.BadSignature as exc:
        raise CorrespondenceRejected([BAD_TOKEN]) from exc
    expected = (str(ctx.org_id), str(ctx.user_id), str(project.pk))
    found = (payload.get("org"), payload.get("user"), payload.get("project"))
    nonce = payload.get("nonce")
    if found != expected or not isinstance(nonce, str) or not nonce:
        raise CorrespondenceRejected([BAD_TOKEN])
    try:
        rows = tuple(StagedFile.from_list(row) for row in payload.get("files", []))
    except (TypeError, ValueError) as exc:
        raise CorrespondenceRejected([BAD_TOKEN]) from exc
    return UploadToken(
        nonce=nonce,
        files=rows,
        message_id=str(payload.get("message_id", ""))[:998],
        mail_message=str(payload.get("mail", ""))[:36],
    )


def verify_staged(staged: Sequence[StagedFile], *, store: BlobStore | None = None) -> None:
    """Fuera de la transacción: cada archivo sin fila `Blob` debe seguir en el almacén."""
    registered = set(
        blob_registry().filter(pk__in=[item.sha256 for item in staged]).values_list("pk", flat=True)
    )
    blob_store = store or get_blob_store()
    for item in staged:
        if item.sha256 in registered:
            continue
        try:
            head = blob_store.head(item.sha256)
        except ObjectNotFound as exc:
            raise CorrespondenceRejected([EXPIRED]) from exc
        if head.size != item.size:
            raise CorrespondenceRejected([EXPIRED])


def register_staged(staged: Sequence[StagedFile]) -> dict[str, Blob]:
    """Dentro de la transacción del registro: las filas `Blob` (`ON CONFLICT DO NOTHING`)."""
    return {
        item.sha256: register_server_upload(item.sha256, size=item.size, mime=item.mime).blob
        for item in staged
    }


def download_name(communication: Communication, file: CommunicationFile, number: int) -> str:
    """⚑D9: `<radicado>-original.<ext>` o `<radicado>-anexo-NN.<ext>`; la extensión del nombre
    original solo si es `[a-z0-9]{1,8}` (si no, `bin`)."""
    extension = file.file_name.lower().rsplit(".", 1)[-1] if "." in file.file_name else ""
    if not _EXTENSION.match(extension):
        extension = "bin"
    suffix = "original" if file.role == FileRole.ORIGINAL else f"anexo-{number:02d}"
    return f"{communication.filing_number}-{suffix}.{extension}"


def download_url(
    ctx: RequestContext,
    project: Project,
    communication: Communication,
    file: CommunicationFile,
    number: int,
) -> str:
    """URL prefirmada, **después** de comprobar que se lee la correspondencia de la obra (el
    `Blob` no tiene organización), como `costs.services.support_url`."""
    if (
        not can_read_correspondence(ctx, project)
        or communication.project_id != project.pk
        or file.communication_id != communication.pk
    ):
        raise Http404
    blob = blob_registry().filter(pk=file.blob_id).first()
    if blob is None:
        raise Http404
    mime = blob.mime if validation.is_allowed_mime(blob.mime) else OCTET_STREAM
    return get_blob_store().presign_download(
        sha256=blob.sha256,
        expires_in=int(settings.ATTACHMENT_DOWNLOAD_URL_TTL_SECONDS),
        mime=mime,
        filename=download_name(communication, file, number),
    )


def purge_spent_tokens(ctx: RequestContext, *, older_than: datetime) -> int:
    """Borra los `nonce` gastados de la organización del contexto anteriores a `older_than`.
    El token firmado vence a la hora (`TOKEN_MAX_AGE`), así que pasado ese plazo el `nonce` ya
    no protege de nada; lo llama `security.purge_logs` con un día de margen."""
    deleted, _ = scoped_qs(ctx, CommunicationFormToken).filter(used_at__lt=older_than).delete()
    return deleted
