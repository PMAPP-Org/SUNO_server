"""Destino de la conexión IMAP (correspondencia C2, spec 4.2): defensa contra SSRF y TLS.

El servidor lo escribe un usuario, así que antes de cada conexión (al probar y en cada corrida):

- el nombre se normaliza (IDNA, minúscula, sin punto final) y se rechazan las IP escritas a mano:
  TLS verifica un **nombre** (⚑D9);
- si hay lista de permitidos (`SUNO_MAIL_HOST_ALLOWLIST`), el nombre debe estar en ella;
- solo el puerto 993 con TLS implícito o el 143 con STARTTLS obligatorio;
- se resuelve el nombre y se rechaza si **alguna** dirección no es pública (privada, loopback,
  link-local, site-local `fec0::/10`, multicast, reservada, CGNAT, sin especificar; también una
  IPv4 privada metida en IPv6: mapeada o 6to4). Toda dirección NAT64 (`64:ff9b::/96`,
  `64:ff9b:1::/48`) se rechaza: la IPv4 de destino la decide un traductor de la red (revisión de
  C2; limitación conocida);
- se conecta a las IP ya validadas, en orden, hasta que una responda;
- se conecta a la IP ya validada (`Target.ip`) con SNI y verificación del nombre original: un DNS
  que cambie entre la validación y la conexión (rebinding) no lleva a otra parte.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from django.conf import settings

__all__ = [
    "PORTS",
    "MailTargetRejected",
    "Resolver",
    "Target",
    "clean_host",
    "host_allowed",
    "is_public_address",
    "resolve_target",
    "tls_context",
]

#: Puerto de cada modo de seguridad (spec 1.1). No hay modo en claro.
PORTS = {"ssl": 993, "starttls": 143}
_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
_HOST = re.compile(rf"^(?=.{{1,253}}$){_LABEL}(?:\.{_LABEL})+$")
_NAT64 = (ipaddress.ip_network("64:ff9b::/96"), ipaddress.ip_network("64:ff9b:1::/48"))

BAD_HOST = "Escribe el nombre del servidor IMAP (por ejemplo imap.gmail.com), no una IP."
NOT_ALLOWED = "Ese servidor no está en la lista de servidores de correo permitidos."
BAD_PORT = "Usa el puerto 993 con TLS o el 143 con STARTTLS."
NOT_FOUND = "No se encontró el servidor IMAP: revisa el nombre."
INTERNAL = "El servidor apunta a una dirección interna: SUNO no se conecta a ella."

Resolver = Callable[..., Sequence[Any]]


class MailTargetRejected(Exception):
    """El destino no se acepta; el mensaje es para el usuario."""


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    security: str
    #: La IP pública ya validada a la que se conecta el socket (la primera).
    ip: str
    #: Todas las validadas, en el orden del resolvedor; se prueban en orden (revisión de C2).
    ips: tuple[str, ...] = ()

    @property
    def candidates(self) -> tuple[str, ...]:
        return self.ips or (self.ip,)


def clean_host(value: str) -> str:
    host = value.strip().rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise MailTargetRejected(BAD_HOST) from exc
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise MailTargetRejected(BAD_HOST)
    if not _HOST.match(host):
        raise MailTargetRejected(BAD_HOST)
    return host


def _allowlist() -> list[str]:
    raw = str(getattr(settings, "SUNO_MAIL_HOST_ALLOWLIST", "") or "")
    return [item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()]


def host_allowed(host: str, allowlist: Sequence[str] | None = None) -> bool:
    """Vacía: cualquiera. `*.dominio` admite los subdominios (no el dominio solo)."""
    entries = list(allowlist) if allowlist is not None else _allowlist()
    if not entries:
        return True
    for entry in entries:
        if entry.startswith("*."):
            if host.endswith(entry[1:]):
                return True
        elif host == entry:
            return True
    return False


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    return None


def is_public_address(value: str) -> bool:
    try:
        address: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(
            value.split("%", 1)[0]
        )
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.is_site_local or any(address in network for network in _NAT64):
            return False
        inner = _embedded_ipv4(address)
        if inner is not None and not is_public_address(str(inner)):
            return False
    return bool(
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


def resolve_target(
    host: str, port: int, security: str, *, resolver: Resolver | None = None
) -> Target:
    """Valida y resuelve. Lanza `MailTargetRejected` con un mensaje para el usuario."""
    name = clean_host(host)
    if not host_allowed(name):
        raise MailTargetRejected(NOT_ALLOWED)
    if PORTS.get(security) != port:
        raise MailTargetRejected(BAD_PORT)
    lookup = resolver or socket.getaddrinfo
    try:
        infos = lookup(name, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise MailTargetRejected(NOT_FOUND) from exc
    addresses: list[str] = []
    for info in infos:
        ip = str(info[4][0])
        if ip not in addresses:
            addresses.append(ip)
    if not addresses:
        raise MailTargetRejected(NOT_FOUND)
    if not all(is_public_address(ip) for ip in addresses):
        raise MailTargetRejected(INTERNAL)
    return Target(host=name, port=port, security=security, ip=addresses[0], ips=tuple(addresses))


def tls_context() -> ssl.SSLContext:
    """Certificado y nombre verificados (los valores por defecto de `create_default_context`),
    y TLS 1.2 como mínimo."""
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context
