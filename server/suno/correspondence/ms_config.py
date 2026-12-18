"""Configuración del conector de Microsoft (correspondencia C3, spec 2.1).

Una sola app de SUNO, registrada en Microsoft Entra, sirve a todas las organizaciones. Con
`SUNO_MS_CLIENT_ID`, `SUNO_MS_CLIENT_SECRET` (o `…_FILE`) y `SUNO_PUBLIC_ORIGIN` válidos, y la
llave de C2, el proveedor está disponible. Si falta algo, la web lo muestra como "No configurado"
y C2 sigue igual.

Las direcciones de retorno se arman con `SUNO_PUBLIC_ORIGIN`, **nunca** con la cabecera `Host`:
Microsoft exige que coincidan con las registradas, y un `Host` manipulado no debe decidir a dónde
va un código de autorización.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from .mail_secrets import Secret, ingest_configured

__all__ = [
    "ADMIN_PATH",
    "CALLBACK_PATH",
    "MicrosoftConfig",
    "load_config",
    "microsoft_configured",
    "public_origin",
]

#: Rutas registradas en Microsoft Entra: cambiarlas aquí exige cambiarlas allá. Una prueba
#: comprueba que son las de `org_urls`.
CALLBACK_PATH = "/plataforma/correspondencia/microsoft/retorno/"
ADMIN_PATH = "/plataforma/correspondencia/microsoft/aprobacion/"

_GUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
#: Microsoft solo acepta `http` en el equipo local (pruebas de desarrollo).
_LOCAL = frozenset({"localhost", "127.0.0.1"})


@dataclass(frozen=True)
class MicrosoftConfig:
    client_id: str
    #: `Secret`: su `repr` no lo muestra.
    client_secret: Secret
    origin: str

    @property
    def redirect_uri(self) -> str:
        return self.origin + CALLBACK_PATH

    @property
    def admin_redirect_uri(self) -> str:
        return self.origin + ADMIN_PATH


def public_origin(value: str) -> str:
    """`https://host[:puerto]` normalizado, o vacío si no sirve como origen público."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return ""
    if parts.path not in ("", "/"):
        return ""
    if parts.scheme != "https" and not (parts.scheme == "http" and host in _LOCAL):
        return ""
    # El puerto por defecto no se escribe: Microsoft compara la dirección de regreso como texto y
    # la registrada en Entra no lo lleva (revisión de C3).
    default = {"https": 443, "http": 80}[parts.scheme]
    return f"{parts.scheme}://{host}" + (f":{port}" if port and port != default else "")


def _client_secret() -> Secret:
    path = str(settings.SUNO_MS_CLIENT_SECRET_FILE or "")
    if not path:
        return Secret(str(settings.SUNO_MS_CLIENT_SECRET or "").strip())
    try:
        return Secret(Path(path).read_text(encoding="utf-8").strip())
    except OSError:
        # El archivo montado no está: el proveedor queda "No configurado".
        return Secret("")


def load_config() -> MicrosoftConfig | None:
    client_id = str(settings.SUNO_MS_CLIENT_ID or "").strip().lower()
    origin = public_origin(str(settings.SUNO_PUBLIC_ORIGIN or ""))
    client_secret = _client_secret()
    if not _GUID.match(client_id) or not client_secret or not origin:
        return None
    return MicrosoftConfig(client_id=client_id, client_secret=client_secret, origin=origin)


def microsoft_configured() -> bool:
    return ingest_configured() and load_config() is not None
