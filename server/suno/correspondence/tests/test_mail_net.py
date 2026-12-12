"""Correspondencia C2, spec 4.2: destino de la conexión (SSRF), puertos y TLS."""

from __future__ import annotations

import socket
import ssl
from typing import Any

from django.test import SimpleTestCase, override_settings

from suno.correspondence.mail_net import (
    MailTargetRejected,
    clean_host,
    host_allowed,
    is_public_address,
    resolve_target,
    tls_context,
)


def resolver(*ips: str) -> Any:
    def resolve(host: str, port: int, **_: Any) -> list[Any]:
        family = socket.AF_INET6 if ":" in ips[0] else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    return resolve


def failing(host: str, port: int, **_: Any) -> list[Any]:
    raise socket.gaierror("no existe")


@override_settings(SUNO_MAIL_HOST_ALLOWLIST="")
class TargetTests(SimpleTestCase):
    def test_a_public_name_resolves_to_its_validated_ip(self) -> None:
        target = resolve_target("IMAP.Gmail.com.", 993, "ssl", resolver=resolver("142.250.1.108"))
        self.assertEqual(
            (target.host, target.port, target.ip), ("imap.gmail.com", 993, "142.250.1.108")
        )

    def test_internal_addresses_are_rejected(self) -> None:
        for ip in (
            "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254",
            "100.64.0.1", "0.0.0.0", "224.0.0.1", "240.0.0.1", "::1", "fe80::1", "fc00::1",
            "::ffff:127.0.0.1", "64:ff9b::a00:1", "2002:a00:1::",
        ):  # fmt: skip
            with self.subTest(ip=ip), self.assertRaises(MailTargetRejected):
                resolve_target("imap.example.com", 993, "ssl", resolver=resolver(ip))

    def test_a_name_with_one_private_address_among_public_ones_is_rejected(self) -> None:
        """DNS que resuelve a una pública y a una privada: basta una para rechazar."""
        with self.assertRaises(MailTargetRejected):
            resolve_target(
                "imap.example.com", 993, "ssl", resolver=resolver("93.184.216.34", "10.1.1.1")
            )

    def test_ip_literals_and_bad_names_are_rejected(self) -> None:
        for host in (
            "127.0.0.1",
            "[::1]",
            "93.184.216.34",
            "localhost",
            "-mal.com",
            "a..b.com",
            "",
        ):
            with self.subTest(host=host), self.assertRaises(MailTargetRejected):
                clean_host(host)

    def test_only_993_with_tls_or_143_with_starttls(self) -> None:
        ok = resolver("93.184.216.34")
        resolve_target("imap.example.com", 143, "starttls", resolver=ok)
        for port, security in ((143, "ssl"), (993, "starttls"), (25, "ssl"), (143, "plain")):
            with self.subTest(port=port, security=security), self.assertRaises(MailTargetRejected):
                resolve_target("imap.example.com", port, security, resolver=ok)

    def test_a_name_that_does_not_resolve(self) -> None:
        with self.assertRaises(MailTargetRejected):
            resolve_target("imap.example.com", 993, "ssl", resolver=failing)

    def test_allowlist(self) -> None:
        self.assertTrue(host_allowed("imap.gmail.com", []))
        entries = ["imap.gmail.com", "*.hostinger.com"]
        self.assertTrue(host_allowed("imap.gmail.com", entries))
        self.assertTrue(host_allowed("imap.hostinger.com", entries))
        self.assertFalse(host_allowed("hostinger.com", entries))
        self.assertFalse(host_allowed("imap.gmail.com.evil.co", entries))
        with override_settings(SUNO_MAIL_HOST_ALLOWLIST="imap.gmail.com"):
            with self.assertRaises(MailTargetRejected):
                resolve_target("imap.otro.com", 993, "ssl", resolver=resolver("93.184.216.34"))
            # La lista no salta la revisión de la IP.
            with self.assertRaises(MailTargetRejected):
                resolve_target("imap.gmail.com", 993, "ssl", resolver=resolver("10.0.0.1"))

    def test_site_local_and_every_nat64_address_are_rejected(self) -> None:
        """Regresión (revisión de C2): `fec0::/10` pasaba, y una NAT64 con IPv4 pública también."""
        for ip in ("fec0::1", "feff::1", "64:ff9b::808:808", "64:ff9b:1::1"):
            with self.subTest(ip=ip):
                self.assertFalse(is_public_address(ip))

    def test_every_validated_address_is_kept_in_order(self) -> None:
        target = resolve_target(
            "imap.example.com", 993, "ssl", resolver=resolver("93.184.216.34", "93.184.216.35")
        )
        self.assertEqual(target.candidates, ("93.184.216.34", "93.184.216.35"))

    def test_public_addresses(self) -> None:
        self.assertTrue(is_public_address("8.8.8.8"))
        self.assertTrue(is_public_address("2607:f8b0:4004:c1b::6c"))
        self.assertFalse(is_public_address("no-es-ip"))


class TlsContextTests(SimpleTestCase):
    def test_certificate_and_name_are_verified_with_tls_12_or_newer(self) -> None:
        context = tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
