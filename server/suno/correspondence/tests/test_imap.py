"""Correspondencia C2, spec 2: el cliente IMAP contra el servidor falso (sin red)."""

from __future__ import annotations

import time
from datetime import date
from typing import Any
from unittest import mock

from django.test import SimpleTestCase

from suno.correspondence import imap
from suno.correspondence.imap import ImapError, ImapSession, imap_date, parse_fetch, parse_list
from suno.correspondence.mail_net import Target

from .imap_fake import FakeMailbox, FakeNetwork
from .mail_samples import eml

TLS = Target(host="imap.example.com", port=993, security="ssl", ip="93.184.216.34")
STARTTLS = Target(host="imap.example.com", port=143, security="starttls", ip="93.184.216.34")


def session(mailbox: FakeMailbox, target: Target = TLS) -> tuple[ImapSession, FakeNetwork]:
    network = FakeNetwork(mailbox)
    opened = ImapSession.open(
        target, mailbox.username, mailbox.password, timeout=5, connector=network.connector
    )
    return opened, network


class ConnectTests(SimpleTestCase):
    def test_tls_wraps_the_socket_to_the_validated_ip_with_the_original_name(self) -> None:
        opened, network = session(FakeMailbox())
        opened.close()
        self.assertEqual(network.connections, [("93.184.216.34", 993)])
        self.assertEqual(network.tls.server_hostnames, ["imap.example.com"])

    def test_starttls_is_required(self) -> None:
        mailbox = FakeMailbox(capabilities=("IMAP4rev1", "AUTH=PLAIN"))
        with self.assertRaises(ImapError) as caught:
            session(mailbox, STARTTLS)
        self.assertEqual(caught.exception.kind, imap.TLS)
        mailbox = FakeMailbox(capabilities=("IMAP4rev1", "STARTTLS", "AUTH=PLAIN"))
        opened, network = session(mailbox, STARTTLS)
        opened.close()
        self.assertIn("STARTTLS", mailbox.commands)
        self.assertEqual(network.tls.server_hostnames, ["imap.example.com"])
        # STARTTLS va antes del inicio de sesión.
        self.assertLess(
            mailbox.commands.index("STARTTLS"), mailbox.commands.index("AUTHENTICATE PLAIN")
        )

    def test_plain_auth_accepts_non_ascii_passwords(self) -> None:
        mailbox = FakeMailbox(password="contraseña-ñ")
        opened, _ = session(mailbox)
        opened.close()
        self.assertIn("AUTHENTICATE PLAIN", mailbox.commands)

    def test_login_without_auth_plain(self) -> None:
        mailbox = FakeMailbox(capabilities=("IMAP4rev1",))
        opened, _ = session(mailbox)
        opened.close()
        self.assertTrue(any(c.startswith("LOGIN") for c in mailbox.commands))
        mailbox = FakeMailbox(capabilities=("IMAP4rev1",), password="contraseña")
        with self.assertRaises(ImapError) as caught:
            session(mailbox)
        self.assertEqual(caught.exception.message, imap.NON_ASCII)

    def test_bad_password_is_an_auth_error_without_the_server_text(self) -> None:
        mailbox = FakeMailbox()
        network = FakeNetwork(mailbox)
        with self.assertRaises(ImapError) as caught:
            ImapSession.open(TLS, mailbox.username, "mala", timeout=5, connector=network.connector)
        self.assertEqual(caught.exception.kind, imap.AUTH)
        self.assertNotIn("Invalid credentials", caught.exception.message)
        self.assertNotIn("mala", caught.exception.message)

    def test_unavailable_is_temporary(self) -> None:
        mailbox = FakeMailbox(login_error="[UNAVAILABLE] Try later")
        network = FakeNetwork(mailbox)
        with self.assertRaises(ImapError) as caught:
            ImapSession.open(TLS, mailbox.username, "x", timeout=5, connector=network.connector)
        self.assertEqual(caught.exception.kind, imap.NETWORK)

    def test_a_network_failure(self) -> None:
        def refused(ip: str, port: int, timeout: float) -> object:
            raise ConnectionRefusedError

        with self.assertRaises(ImapError) as caught:
            ImapSession.open(
                TLS,
                "u",
                "p",
                timeout=5,
                connector=lambda target, timeout: imap.default_connector(
                    target,
                    timeout,
                    socket_factory=refused,  # type: ignore[arg-type]
                ),
            )
        self.assertEqual(caught.exception.kind, imap.NETWORK)


class FallbackAddressTests(SimpleTestCase):
    def test_the_next_validated_ip_is_tried_when_one_fails(self) -> None:
        """Regresión (revisión de C2): solo se probaba la primera IP validada."""
        mailbox = FakeMailbox()
        network = FakeNetwork(mailbox)
        tried: list[str] = []

        def factory(ip: str, port: int, timeout: float) -> Any:
            tried.append(ip)
            if ip == "93.184.216.34":
                raise ConnectionRefusedError
            return network.socket_factory(ip, port, timeout)

        target = Target(
            host="imap.example.com", port=993, security="ssl", ip="93.184.216.34",
            ips=("93.184.216.34", "93.184.216.35"),
        )  # fmt: skip
        conn = imap.default_connector(target, 5, socket_factory=factory, context=network.tls)  # type: ignore[arg-type]
        ImapSession(conn).close()
        self.assertEqual(tried, ["93.184.216.34", "93.184.216.35"])


class ReadTests(SimpleTestCase):
    def setUp(self) -> None:
        self.mailbox = FakeMailbox()
        inbox = self.mailbox.folders["INBOX"]
        inbox.uidvalidity = 77
        inbox.add(3, eml(message_id="<a@x>"), date(2026, 2, 1))
        inbox.add(5, eml(message_id="<b@x>"), date(2026, 3, 10))
        inbox.add(9, eml(message_id="<c@x>", subject="Último"), date(2026, 3, 12))
        self.mailbox.folder("[Gmail]/Enviados", flags=("\\HasNoChildren", "\\Sent"))
        self.session, _ = session(self.mailbox)
        self.addCleanup(self.session.close)

    def test_folders_with_special_use(self) -> None:
        folders = {f.name: f.flags for f in self.session.folders()}
        self.assertIn("\\sent", folders["[Gmail]/Enviados"])
        self.assertIn("INBOX", folders)

    def test_examine_is_read_only_and_gives_uidvalidity(self) -> None:
        status = self.session.examine("INBOX")
        self.assertEqual((status.uidvalidity, status.uidnext, status.exists), (77, 10, 3))
        self.assertIn('EXAMINE "INBOX"', self.mailbox.commands)
        self.assertFalse(any(c.startswith("SELECT") for c in self.mailbox.commands))

    def test_search_filters_since_and_the_star_gotcha(self) -> None:
        self.session.examine("INBOX")
        self.assertEqual(self.session.search(0, date(2026, 3, 1)), [5, 9])
        # `10:*` devuelve el 9 en IMAP (el último); el cliente lo descarta.
        self.assertEqual(self.session.search(9, date(2026, 3, 1)), [])
        self.assertIn("UID SEARCH UID 10:* SINCE 1-Mar-2026", self.mailbox.commands)

    def test_headers_and_body_with_peek_never_mark_as_read(self) -> None:
        self.session.examine("INBOX")
        heads = self.session.fetch_headers([5, 9])
        self.assertEqual([h.uid for h in heads], [5, 9])
        self.assertIn(b"Message-ID: <c@x>", heads[1].header)
        self.assertNotIn(b"Solicitamos", heads[1].header)
        raw = self.session.fetch_message(9)
        self.assertEqual(raw, self.mailbox.folders["INBOX"].messages[9].data)
        self.assertTrue(all(not m.flags for m in self.mailbox.folders["INBOX"].messages.values()))
        self.assertTrue(all("PEEK" in c for c in self.mailbox.commands if "FETCH" in c))
        for verb in ("STORE", "COPY", "MOVE", "EXPUNGE", "SELECT"):
            self.assertFalse(any(c.startswith(verb) for c in self.mailbox.commands), verb)

    def test_a_vanished_message(self) -> None:
        self.session.examine("INBOX")
        self.assertIsNone(self.session.fetch_message(4))


class ParseTests(SimpleTestCase):
    def test_uid_after_the_literal_and_unsolicited_responses(self) -> None:
        mailbox = FakeMailbox(uid_after_literal=True, unsolicited=True)
        mailbox.folders["INBOX"].add(7, eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        self.assertEqual([h.uid for h in opened.fetch_headers([7])], [7])
        self.assertIsNotNone(opened.fetch_message(7))

    def test_list_parsing(self) -> None:
        folders = parse_list(
            [
                b'(\\HasNoChildren \\Sent) "/" "Sent Items"',
                b'(\\Noselect) "/" Archivo',
                (b'(\\HasNoChildren) "." {9}', b'Raro "x"'),
                b"basura",
            ]
        )
        self.assertEqual([f.name for f in folders], ["Sent Items", "Archivo", 'Raro "x"'])
        self.assertIn("\\noselect", folders[1].flags)

    def test_fetch_parsing(self) -> None:
        items = parse_fetch(
            [(b"1 (UID 4 RFC822.SIZE 10 BODY[HEADER] {3}", b"abc"), b")", b"2 (UID 5 FLAGS ())"]
        )
        self.assertEqual(
            items,
            [
                (b"1 (UID 4 RFC822.SIZE 10 BODY[HEADER] {3} )", b"abc"),
                (b"2 (UID 5 FLAGS ())", None),
            ],
        )

    def test_imap_dates_do_not_depend_on_the_locale(self) -> None:
        self.assertEqual(imap_date(date(2026, 12, 1)), "1-Dec-2026")


class LiteralLimitTests(SimpleTestCase):
    def test_a_server_that_sends_a_huge_literal_is_cut(self) -> None:
        mailbox = FakeMailbox()
        mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        with mock.patch.object(imap, "MAX_LITERAL", 100), self.assertRaises(ImapError) as caught:
            opened.fetch_message(1)
        self.assertEqual(caught.exception.message, imap.TOO_BIG)


def huge_header_eml(lines: int = 5000) -> bytes:
    """Un correo con ~1 MB de cabeceras (después de `Message-ID`)."""
    head, body = eml(message_id="<grande@x>").split(b"\r\n\r\n", 1)
    padding = b"".join(b"X-Relleno: " + b"a" * 200 + b"\r\n" for _ in range(lines))
    return head + b"\r\n" + padding + b"\r\n" + body


class HostileServerTests(SimpleTestCase):
    """Regresiones de la revisión de C2: un servidor hostil no agota la memoria ni el tiempo."""

    def test_huge_headers_are_read_partially(self) -> None:
        mailbox = FakeMailbox()
        mailbox.folders["INBOX"].add(1, huge_header_eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        [head] = opened.fetch_headers([1])
        self.assertLessEqual(len(head.header), imap.MAX_HEADER)
        self.assertIn(b"Message-ID: <grande@x>", head.header)
        self.assertTrue(any(f"HEADER]<0.{imap.MAX_HEADER}>" in c for c in mailbox.commands))

    def test_a_server_that_ignores_the_partial_fetch_is_cut(self) -> None:
        mailbox = FakeMailbox(ignore_partial=True)
        mailbox.folders["INBOX"].add(1, huge_header_eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        with self.assertRaises(ImapError) as caught:
            opened.fetch_headers([1])
        self.assertEqual(caught.exception.message, imap.TOO_BIG)

    def test_a_response_cap(self) -> None:
        mailbox = FakeMailbox()
        mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        with mock.patch.object(imap, "MAX_RESPONSE", 500), self.assertRaises(ImapError) as caught:
            opened.fetch_message(1)
        self.assertEqual(caught.exception.message, imap.TOO_BIG)

    def test_a_session_byte_cap(self) -> None:
        mailbox = FakeMailbox()
        mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 10))
        network = FakeNetwork(mailbox)
        opened = ImapSession.open(
            TLS, mailbox.username, mailbox.password, timeout=5, connector=network.connector,
            max_bytes=600,
        )  # fmt: skip
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        with self.assertRaises(ImapError):
            opened.fetch_message(1)
        self.assertGreater(opened.bytes_read, 0)

    def test_a_dripping_server_is_cut_at_the_deadline(self) -> None:
        mailbox = FakeMailbox(drip=0.05)  # ~1 KB de cabeceras: más de 50 s sin el plazo
        mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 10))
        network = FakeNetwork(mailbox)
        opened = ImapSession.open(
            TLS, mailbox.username, mailbox.password, timeout=5, connector=network.connector,
            deadline=time.monotonic() + 1.0,
        )  # fmt: skip
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        started = time.monotonic()
        with self.assertRaises(ImapError) as caught:
            opened.fetch_headers([1])
        self.assertLess(time.monotonic() - started, 8)
        self.assertEqual(
            (caught.exception.kind, caught.exception.message), (imap.NETWORK, imap.TOO_SLOW)
        )

    def test_unsolicited_responses_do_not_pile_up(self) -> None:
        mailbox = FakeMailbox(unsolicited=True)
        mailbox.folders["INBOX"].add(7, eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        opened.fetch_headers([7])
        opened.search(0, date(2026, 3, 1))
        self.assertNotIn("FETCH", opened.conn.untagged_responses)
