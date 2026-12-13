"""Contraseñas de las cuentas de correo, cifradas (correspondencia C2, spec 4.1).

- `MultiFernet` con las llaves de `SUNO_MAIL_SECRET_KEYS` (o del archivo de
  `SUNO_MAIL_SECRET_KEYS_FILE`): la primera cifra y todas descifran, así se rota sin cortar la
  ingesta; `rotate_mail_secrets` vuelve a cifrar todo con la primera para poder retirar la vieja.
- El texto cifrado lleva delante el `id` de la cuenta (⚑D11): una contraseña copiada a otra fila
  no se descifra (Fernet no tiene datos asociados).
- La llave es distinta de `SECRET_KEY`: si se filtra una, la otra sigue a salvo.
- Ningún mensaje de error lleva la contraseña ni la llave.
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

__all__ = [
    "MailSecretError",
    "Secret",
    "decrypt_secret",
    "encrypt_secret",
    "ingest_configured",
    "rotate_secret",
]

NOT_CONFIGURED = "Ingesta no configurada: falta la llave SUNO_MAIL_SECRET_KEYS."
BAD_KEY = "Una llave de SUNO_MAIL_SECRET_KEYS no es válida."
CANNOT_DECRYPT = "La contraseña guardada no se puede descifrar: escríbela de nuevo."
NO_SECRET = "La cuenta no tiene contraseña guardada: escríbela de nuevo."  # nosec B105: mensaje


class MailSecretError(Exception):
    """No hay llave, una llave es inválida o un texto no se descifra. El mensaje es seguro."""


def _keys() -> list[str]:
    path = str(getattr(settings, "SUNO_MAIL_SECRET_KEYS_FILE", "") or "")
    if path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise MailSecretError(NOT_CONFIGURED) from exc
    else:
        raw = str(getattr(settings, "SUNO_MAIL_SECRET_KEYS", "") or "")
    return [key.strip() for key in raw.replace("\n", ",").split(",") if key.strip()]


def _fernet() -> MultiFernet:
    keys = _keys()
    if not keys:
        raise MailSecretError(NOT_CONFIGURED)
    try:
        return MultiFernet([Fernet(key) for key in keys])
    except (ValueError, TypeError) as exc:
        raise MailSecretError(BAD_KEY) from exc


def ingest_configured() -> bool:
    """Hay al menos una llave y todas son válidas."""
    try:
        _fernet()
    except MailSecretError:
        return False
    return True


def encrypt_secret(account_id: UUID, password: str) -> bytes:
    return _fernet().encrypt(f"{account_id}:{password}".encode())


class Secret(str):
    """Una contraseña: se usa como `str`, pero su `repr` no la muestra. Así no viaja en los
    volcados de variables de un error (Sentry, `traceback` con `capture_locals`; revisión
    de C2)."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "Secret(***)"


def decrypt_secret(account_id: UUID, token: bytes | memoryview) -> Secret:
    data = bytes(token)
    if not data:
        raise MailSecretError(NO_SECRET)
    try:
        plain = Secret(_fernet().decrypt(data).decode())
    except (InvalidToken, UnicodeDecodeError) as exc:
        raise MailSecretError(CANNOT_DECRYPT) from exc
    prefix = f"{account_id}:"
    if not plain.startswith(prefix):
        raise MailSecretError(CANNOT_DECRYPT)
    return Secret(plain[len(prefix) :])


def rotate_secret(token: bytes | memoryview) -> bytes:
    """Lo mismo, cifrado con la primera llave (para retirar las demás)."""
    try:
        return _fernet().rotate(bytes(token))
    except InvalidToken as exc:
        raise MailSecretError(CANNOT_DECRYPT) from exc
