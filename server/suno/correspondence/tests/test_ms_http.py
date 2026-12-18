"""Correspondencia C3, spec 4: destinos fijos, sin redirecciones, con tope de bytes y plazo
absoluto. La petición es la de producción contra un servidor HTTP en un hilo (sin TLS: la
conexión se cambia; que la de producción sea TLS verificado se comprueba aparte)."""

from __future__ import annotations

import http.client
import ssl
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast
from unittest import mock

from suno.correspondence import ms_http
from suno.correspondence.mail_reader import NETWORK, PROTOCOL, MessageTooLarge, ReaderError
from suno.correspondence.ms_http import MicrosoftHttp, default_transport, split_url
from suno.correspondence.ms_throttle import retry_after

URL = "https://graph.microsoft.com/v1.0/me"


class _Server(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.seen: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def do_GET(self) -> None:
        cast(_Server, self.server).seen.append(self.path)
        if self.path.startswith("/v1.0/redirige"):
            self.send_response(302)
            self.send_header("Location", "/v1.0/otro")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        if self.path.startswith("/v1.0/gotea"):
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                return
            return
        body = b"a" * 1000
        if not self.path.startswith("/v1.0/sin-tamano"):
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _Server()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path: str, *, limit: int = 5000, seconds: float = 5) -> ms_http.HttpResponse:
        port = self.server.server_address[1]
        return default_transport(
            "GET",
            f"https://graph.microsoft.com{path}",
            headers={},
            body=None,
            limit=limit,
            timeout=5,
            deadline=time.monotonic() + seconds,
            connection=lambda _host, t: http.client.HTTPConnection("127.0.0.1", port, timeout=t),
        )

    def test_reads_the_response(self) -> None:
        response = self.ask("/v1.0/me?$top=1")
        self.assertEqual((response.status, len(response.body)), (200, 1000))
        self.assertEqual(self.server.seen, ["/v1.0/me?$top=1"])
        self.assertNotIn("aaaa", repr(response))

    def test_a_redirect_is_not_followed(self) -> None:
        self.assertEqual(self.ask("/v1.0/redirige").status, 302)
        self.assertEqual(len(self.server.seen), 1)

    def test_the_size_limit_with_and_without_content_length(self) -> None:
        for path in ("/v1.0/me", "/v1.0/sin-tamano"):
            with self.subTest(path=path), self.assertRaises(MessageTooLarge):
                self.ask(path, limit=999)

    def test_a_slow_drip_does_not_pass_the_deadline(self) -> None:
        started = time.monotonic()
        with self.assertRaises(ReaderError) as caught:
            self.ask("/v1.0/gotea", seconds=0.5)
        self.assertEqual(caught.exception.kind, NETWORK)
        self.assertLess(time.monotonic() - started, 3)

    def test_past_the_deadline_nothing_is_sent(self) -> None:
        with self.assertRaises(ReaderError):
            self.ask("/v1.0/me", seconds=-1)
        self.assertEqual(self.server.seen, [])


class TargetTests(unittest.TestCase):
    def test_only_microsoft_over_https(self) -> None:
        self.assertEqual(split_url(URL + "?a=1"), ("graph.microsoft.com", "/v1.0/me?a=1"))
        for url in (
            "http://graph.microsoft.com/v1.0/me",
            "https://graph.microsoft.com.atacante.com/v1.0/me",
            "https://atacante.com/v1.0/me",
            "https://graph.microsoft.com:8443/v1.0/me",
            "https://u:p@graph.microsoft.com/v1.0/me",
            "https://graph.microsoft.com@atacante.com/v1.0/me",
            "https://graph.microsoft.com/v1.0/me\r\nX: 1",
            "https://graph.microsoft.com/v1.0/me#x",
            "https://graph.microsoft.com/" + "a" * 40000,
            "https://graph.microsoft.com:puerto/",
            "file:///etc/passwd",
            "",
        ):
            with self.subTest(url=url[:60]), self.assertRaises(ReaderError) as caught:
                split_url(url)
            self.assertEqual(caught.exception.kind, PROTOCOL)

    def test_the_connection_verifies_the_certificate_and_the_name(self) -> None:
        conn: Any = ms_http._connection("graph.microsoft.com", 5)  # noqa: SLF001
        self.assertIsInstance(conn, http.client.HTTPSConnection)
        context = conn._context  # noqa: SLF001
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_the_client_checks_the_target_before_the_transport(self) -> None:
        transport = mock.Mock()
        client = MicrosoftHttp(timeout=1, deadline=time.monotonic() + 1, transport=transport)
        with self.assertRaises(ReaderError):
            client.request("GET", "https://atacante.com/")
        transport.assert_not_called()


class RetryAfterTests(unittest.TestCase):
    def test_seconds_date_and_garbage(self) -> None:
        self.assertEqual(retry_after({"retry-after": "120"}), timedelta(seconds=120))
        soon = datetime.now(UTC) + timedelta(minutes=5)
        found = retry_after({"retry-after": soon.strftime("%a, %d %b %Y %H:%M:%S GMT")})
        self.assertGreater(found or timedelta(0), timedelta(minutes=4))
        past = {"retry-after": "Wed, 21 Oct 2015 07:28:00 GMT"}
        self.assertEqual(retry_after(past), timedelta(0))
        for value in ("", "mañana", "-5"):
            self.assertIsNone(retry_after({"retry-after": value}))
        self.assertIsNone(retry_after({}))
