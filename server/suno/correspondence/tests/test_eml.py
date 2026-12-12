"""Correspondencia C1, spec 3: datos, cuerpo y adjuntos de un `.eml`."""

from __future__ import annotations

from datetime import date
from email.message import EmailMessage
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from suno.correspondence import eml
from suno.correspondence.eml import EmlRejected, html_to_text, parse_eml

BOGOTA = ZoneInfo("America/Bogota")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def message(**overrides: Any) -> EmailMessage:
    values: dict[str, Any] = {
        "From": "=?utf-8?q?Ana_P=C3=A9rez?= <Ana@Interventoria.com>",
        "To": "Obra <obra@constructora.com>, otro@gmail.com",
        "Cc": "copia@interventoria.com",
        "Subject": "=?utf-8?b?U29saWNpdHVkIGRlIGluZm9ybWFjacOzbg==?=",
        "Date": "Wed, 11 Mar 2026 03:30:00 +0000",  # 10/03 a las 22:30 en Bogotá
        "Message-ID": "<abc123@interventoria.com>",
    }
    values.update(overrides)
    msg = EmailMessage()
    for name, value in values.items():
        if value is not None:
            msg[name] = value
    return msg


class ParseEmlTests(SimpleTestCase):
    def test_text_with_attachments(self) -> None:
        msg = message()
        msg.set_content("Buenos días:\n\nSolicitamos el informe.\n")
        msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="oficio.pdf")
        msg.add_attachment(b"a;b\n1;2\n", maintype="text", subtype="csv", filename="datos.csv")
        parsed = parse_eml(msg.as_bytes(), tz=BOGOTA)
        self.assertEqual(parsed.sender.email, "ana@interventoria.com")
        self.assertEqual(parsed.sender.name, "Ana Pérez")
        self.assertEqual(parsed.sender.domain, "interventoria.com")
        self.assertEqual([a.email for a in parsed.to], ["obra@constructora.com", "otro@gmail.com"])
        self.assertEqual([a.email for a in parsed.cc], ["copia@interventoria.com"])
        self.assertEqual(parsed.subject, "Solicitud de información")  # RFC 2047
        self.assertEqual(parsed.sent_on, date(2026, 3, 10))  # fecha local
        self.assertEqual(parsed.message_id, "<abc123@interventoria.com>")
        self.assertEqual(parsed.body, "Buenos días:\n\nSolicitamos el informe.")
        self.assertEqual([a.name for a in parsed.attachments], ["oficio.pdf", "datos.csv"])
        self.assertEqual(parsed.attachments[0].data, PDF)
        self.assertEqual(parsed.attachments[0].content_type, "application/pdf")
        self.assertEqual(parsed.attachments[1].data, b"a;b\n1;2\n")

    def test_html_only_keeps_no_tag(self) -> None:
        msg = message()
        msg.set_content(
            "<html><head><style>p{color:red}</style><title>t</title></head><body>"
            "<p>Hola <b>mundo</b></p><script>alert(1)</script><div>Fin&nbsp;&amp; listo</div>"
            "</body></html>",
            subtype="html",
        )
        parsed = parse_eml(msg.as_bytes(), tz=BOGOTA)
        self.assertEqual(parsed.body, "Hola mundo\nFin & listo")
        self.assertNotIn("<", parsed.body)
        self.assertNotIn("alert", parsed.body)

    def test_the_plain_part_wins_over_the_html_one(self) -> None:
        msg = message()
        msg.set_content("Texto plano")
        msg.add_alternative("<p>HTML</p>", subtype="html")
        self.assertEqual(parse_eml(msg.as_bytes(), tz=BOGOTA).body, "Texto plano")

    def test_a_naive_date_is_local(self) -> None:
        msg = message(Date="Tue, 10 Mar 2026 23:30:00 -0000")
        msg.set_content("x")
        # "-0000" es "zona desconocida" (RFC 5322): Python la lee sin zona y se toma la local.
        self.assertEqual(parse_eml(msg.as_bytes(), tz=BOGOTA).sent_on, date(2026, 3, 10))

    def test_the_body_is_truncated(self) -> None:
        msg = message()
        msg.set_content("a" * (eml.MAX_BODY + 50))
        self.assertEqual(len(parse_eml(msg.as_bytes(), tz=BOGOTA).body), eml.MAX_BODY)

    def test_a_forwarded_email_is_an_attachment(self) -> None:
        inner = message(Subject="Original")
        inner.set_content("adentro")
        msg = message()
        msg.set_content("reenvío")
        msg.add_attachment(inner)
        parsed = parse_eml(msg.as_bytes(), tz=BOGOTA)
        self.assertEqual(len(parsed.attachments), 1)
        self.assertEqual(parsed.attachments[0].content_type, "message/rfc822")
        self.assertTrue(parsed.attachments[0].name.endswith(".eml"))
        self.assertIn(b"adentro", parsed.attachments[0].data)

    def test_attachment_names_lose_their_path(self) -> None:
        msg = message()
        msg.set_content("x")
        msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="C:\\x\\..\\a.pdf")
        self.assertEqual(parse_eml(msg.as_bytes(), tz=BOGOTA).attachments[0].name, "a.pdf")

    def test_not_an_email(self) -> None:
        for data in (b"esto no es un correo", b"\x89PNG\r\n\x1a\n\x00\x00", b""):
            with self.subTest(data=data[:8]), self.assertRaises(EmlRejected):
                parse_eml(data, tz=BOGOTA)

    def test_without_from_or_with_a_bad_date(self) -> None:
        for overrides in ({"From": None}, {"Date": None}, {"Date": "no es fecha"}, {"From": "x"}):
            msg = message(**overrides)
            msg.set_content("x")
            with self.subTest(overrides=overrides), self.assertRaises(EmlRejected):
                parse_eml(msg.as_bytes(), tz=BOGOTA)

    def test_limits(self) -> None:
        msg = message()
        msg.set_content("x")
        with mock.patch.object(eml, "MAX_EML_BYTES", 10), self.assertRaises(EmlRejected):
            parse_eml(msg.as_bytes(), tz=BOGOTA)
        many = message()
        many.set_content("x")
        for n in range(3):
            many.add_attachment(PDF, maintype="application", subtype="pdf", filename=f"{n}.pdf")
        with mock.patch.object(eml, "MAX_ATTACHMENTS", 2), self.assertRaises(EmlRejected):
            parse_eml(many.as_bytes(), tz=BOGOTA)
        with mock.patch.object(eml, "MAX_ATTACHMENT_BYTES", 5), self.assertRaises(EmlRejected):
            parse_eml(many.as_bytes(), tz=BOGOTA)


class HtmlToTextTests(SimpleTestCase):
    def test_blocks_become_lines_and_spaces_collapse(self) -> None:
        self.assertEqual(
            html_to_text("<p>Uno\n   dos</p><br><ul><li>a</li><li>b</li></ul>"), "Uno dos\na\nb"
        )
