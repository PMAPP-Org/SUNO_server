"""OAuth y OpenID Connect con Microsoft (correspondencia C3, spec 2.2 y 2.3).

- Código de autorización con PKCE (S256), `state` y `nonce`, contra `…/common` (empresa y
  cuentas personales).
- Permisos delegados y **solo de lectura**. `Mail.Read.Shared` se pide únicamente en un buzón
  compartido.
- El `id_token` se valida como pide Microsoft para una app multitenant con los metadatos de
  `common`: firma RS256 con una llave publicada, destinatario, vencimiento, `nonce`, `tid` que es
  un GUID, emisor `https://login.microsoftonline.com/{tid}/v2.0` exacto, y **emisor de la llave**:
  la de las cuentas personales no puede firmar por una empresa.
- Los errores se deciden por el campo `error` de la respuesta, nunca por su texto (Microsoft lo
  pide). El texto no se guarda ni se muestra.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import jwt

from .mail_reader import NETWORK, PROTOCOL, ReaderError
from .mail_secrets import Secret
from .ms_config import MicrosoftConfig
from .ms_http import LOGIN_HOST, UNEXPECTED, HttpResponse, MicrosoftHttp, json_object
from .ms_throttle import DOWN, THROTTLED, TRY_LATER, retry_after

__all__ = [
    "APP",
    "APP_UNAVAILABLE",
    "CONSUMERS",
    "PERMISSION",
    "PERMISSION_LOST",
    "REFUSED",
    "Claims",
    "Tokens",
    "admin_consent_url",
    "authorize_url",
    "exchange_code",
    "new_verifier",
    "refresh_tokens",
    "scopes",
    "validate_id_token",
]

logger = logging.getLogger(__name__)

#: Tipos de falla propios de Microsoft (se suman a los de `mail_reader`).
#: El token de renovación ya no sirve: la cuenta se pausa y el token se borra.
PERMISSION = "permission"
#: Microsoft se niega, pero el token puede volver a servir: la cuenta se pausa y lo conserva.
REFUSED = "refused"
#: La app de SUNO no sirve (secreto, id, app borrada o desactivada): no es culpa de la cuenta.
APP = "app"
PERMISSION_LOST = "Microsoft retiró el permiso: vuelve a conectar la cuenta."
APP_UNAVAILABLE = "La conexión con Microsoft no está disponible."

AUTHORITY = f"https://{LOGIN_HOST}"
TOKEN_URL = f"{AUTHORITY}/common/oauth2/v2.0/token"
AUTHORIZE_URL = f"{AUTHORITY}/common/oauth2/v2.0/authorize"
KEYS_URL = f"{AUTHORITY}/common/discovery/v2.0/keys"
#: Organización (`tid`) de todas las cuentas personales de Microsoft.
CONSUMERS = "9188040d-6c67-4c5b-b112-36a304b66dad"

BASE_SCOPES = ("openid", "profile", "email", "offline_access", "User.Read", "Mail.Read")
SHARED_SCOPE = "Mail.Read.Shared"
#: Errores con los que el servidor de tokens dice que el token de renovación ya no sirve: se borra
#: (revisión de C3: solo estos tres).
_TOKEN_GONE = frozenset({"consent_required", "interaction_required", "invalid_grant"})
#: Microsoft se niega, pero no dice que el token haya muerto: se pausa sin borrarlo.
_REFUSED = frozenset({"access_denied", "login_required", "unauthorized_client"})
#: `unauthorized_client` con estos números AADSTS es de la app de SUNO, no de la cuenta: id
#: equivocado o app que no está en la organización (70001, 700016) o desactivada (7000112).
#: Pausar cuentas por eso las dejaría todas paradas por un error de configuración.
_APP_GONE = frozenset({70001, 700016, 7000112})
_TEMPORARY = frozenset({"temporarily_unavailable", "server_error"})
_GUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
_CODE = re.compile(r"^[A-Za-z0-9_.]{1,64}$")
LEEWAY = timedelta(seconds=60)


@dataclass(frozen=True)
class Tokens:
    access: Secret
    #: Vacío si Microsoft no entregó uno nuevo.
    refresh: Secret
    id_token: Secret = field(default=Secret(""))


@dataclass(frozen=True)
class Claims:
    tenant_id: str
    user_id: str


def scopes(shared: bool) -> str:
    return " ".join((*BASE_SCOPES, SHARED_SCOPE) if shared else BASE_SCOPES)


def new_verifier() -> Secret:
    """`code_verifier` de PKCE: 86 caracteres aleatorios (RFC 7636 admite de 43 a 128)."""
    return Secret(secrets.token_urlsafe(64))


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def authorize_url(
    config: MicrosoftConfig, *, shared: bool, state: str, nonce: str, verifier: str
) -> str:
    query = {
        "client_id": config.client_id,
        "response_type": "code",
        "redirect_uri": config.redirect_uri,
        # Por la consulta y no con `form_post`: un `POST` desde otro sitio no trae la cookie de
        # sesión (`SameSite=Lax`) y sin ella no se puede comprobar la sesión.
        "response_mode": "query",
        "scope": scopes(shared),
        "state": state,
        "nonce": nonce,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def admin_consent_url(config: MicrosoftConfig, *, shared: bool, tenant_id: str = "") -> str:
    """El enlace para el administrador de Microsoft 365. Sin organización conocida se usa
    `organizations` (Microsoft no admite `common` aquí)."""
    tenant = tenant_id if _GUID.match(tenant_id) and tenant_id != CONSUMERS else "organizations"
    query = {
        "client_id": config.client_id,
        "scope": scopes(shared),
        "redirect_uri": config.admin_redirect_uri,
    }
    return f"{AUTHORITY}/{tenant}/v2.0/adminconsent?{urlencode(query)}"


def _token_error(response: HttpResponse) -> ReaderError:
    data = json_object(response)
    raw = str(data.get("error") or "")
    code = raw if _CODE.match(raw) else ""
    numbers = [n for n in data.get("error_codes") or () if isinstance(n, int)][:5]
    # Solo el código y los números de Microsoft: ni el texto ni lo que se envió.
    logger.warning(
        "Microsoft rechazó la petición de acceso: %s %s %s", response.status, code, numbers
    )
    if response.status == 429:
        return ReaderError(
            THROTTLED, TRY_LATER, retry_after=retry_after(response.headers), code=code
        )
    if code == "invalid_client" or (code == "unauthorized_client" and _APP_GONE & set(numbers)):
        return ReaderError(APP, APP_UNAVAILABLE, code=code)
    if code in _TOKEN_GONE:
        return ReaderError(PERMISSION, PERMISSION_LOST, code=code)
    if code in _REFUSED:
        return ReaderError(REFUSED, PERMISSION_LOST, code=code)
    if code in _TEMPORARY or response.status >= 500:
        return ReaderError(NETWORK, DOWN, retry_after=retry_after(response.headers), code=code)
    return ReaderError(PROTOCOL, UNEXPECTED, code=code)


def _ask(http: MicrosoftHttp, config: MicrosoftConfig, values: dict[str, str]) -> Tokens:
    response = http.post_form(
        TOKEN_URL,
        {"client_id": config.client_id, "client_secret": str(config.client_secret), **values},
    )
    if response.status != 200:
        raise _token_error(response)
    data = json_object(response)
    access, refresh = data.get("access_token"), data.get("refresh_token") or ""
    id_token = data.get("id_token") or ""
    if not isinstance(access, str) or not access or not isinstance(refresh, str):
        raise ReaderError(PROTOCOL, UNEXPECTED)
    return Tokens(Secret(access), Secret(refresh), Secret(str(id_token)))


def exchange_code(
    http: MicrosoftHttp, config: MicrosoftConfig, *, code: str, verifier: str, shared: bool
) -> Tokens:
    return _ask(
        http,
        config,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.redirect_uri,
            "code_verifier": verifier,
            "scope": scopes(shared),
        },
    )


def refresh_tokens(
    http: MicrosoftHttp, config: MicrosoftConfig, *, refresh: str, shared: bool
) -> Tokens:
    return _ask(
        http,
        config,
        {"grant_type": "refresh_token", "refresh_token": refresh, "scope": scopes(shared)},
    )


def _signing_key(http: MicrosoftHttp, kid: str) -> dict[str, Any]:
    """Las llaves se piden en cada conexión: son pocas al año y así una rotación no estorba."""
    response = http.request("GET", KEYS_URL, headers={"Accept": "application/json"})
    if response.status != 200:
        raise ReaderError(NETWORK, DOWN)
    keys = json_object(response).get("keys")
    for key in keys if isinstance(keys, list) else []:
        if isinstance(key, dict) and key.get("kid") == kid and key.get("kty") == "RSA":
            return key
    raise ReaderError(PROTOCOL, UNEXPECTED, code="id_token")


def validate_id_token(
    http: MicrosoftHttp, config: MicrosoftConfig, *, id_token: str, nonce: str
) -> Claims:
    rejected = ReaderError(PROTOCOL, UNEXPECTED, code="id_token")
    try:
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str):
            raise rejected
        key = _signing_key(http, kid)
        claims = jwt.decode(
            id_token,
            key=jwt.PyJWK(key, algorithm="RS256").key,
            algorithms=["RS256"],
            audience=config.client_id,
            leeway=LEEWAY,
            options={"require": ["aud", "exp", "iat", "iss", "nonce", "oid", "tid"]},
        )
    except jwt.PyJWTError as exc:
        raise rejected from exc
    tenant, user = str(claims["tid"]).lower(), str(claims["oid"]).lower()
    issuer = f"{AUTHORITY}/{tenant}/v2.0"
    key_issuer = str(key.get("issuer") or "").replace("{tenantid}", tenant)
    valid = (
        _GUID.match(tenant)
        and _GUID.match(user)
        and claims["iss"] == issuer
        and key_issuer == issuer
        and hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode())
    )
    if not valid:
        raise rejected
    return Claims(tenant_id=tenant, user_id=user)
