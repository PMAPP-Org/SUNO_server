"""Correspondencia C2: cabeceras sin cuerpo, hilo (`In-Reply-To`, `References`) y fecha de
respaldo."""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from suno.correspondence.eml import EmlRejected, parse_eml, parse_headers

from .mail_samples import eml

BOGOTA = ZoneInfo("America/Bogota")


class HeaderTests(SimpleTestCase):
    def test_headers_only(self) -> None:
        raw = eml(
            in_reply_to="<s1@constructora.com>",
            references="<s0@constructora.com> <s1@constructora.com>",
        )
        head = raw.split(b"\r\n\r\n", 1)[0]
        found = parse_headers(head, tz=BOGOTA)
        self.assertEqual(found.sender.email if found.sender else "", "ana@interventoria.com")
        self.assertEqual([a.email for a in found.to], ["obra@constructora.com"])
        self.assertEqual(found.subject, "Solicitud de información")
        self.assertEqual(found.message_id, "<m1@interventoria.com>")
        self.assertEqual(found.in_reply_to, "<s1@constructora.com>")
        self.assertEqual(found.references, ("<s0@constructora.com>", "<s1@constructora.com>"))
        # `In-Reply-To` primero; luego `References` del más reciente al más viejo, sin repetir.
        self.assertEqual(found.thread_ids, ("<s1@constructora.com>", "<s0@constructora.com>"))
        self.assertEqual(found.sent_at.date() if found.sent_at else None, date(2026, 3, 17))

    def test_garbage_does_not_raise(self) -> None:
        found = parse_headers(b"\x00\xff no es un correo", tz=BOGOTA)
        self.assertIsNone(found.sender)
        self.assertEqual(found.thread_ids, ())

    def test_references_are_capped(self) -> None:
        many = " ".join(f"<r{n}@x.co>" for n in range(80))
        found = parse_headers(eml(references=many), tz=BOGOTA)
        self.assertEqual(len(found.references), 50)

    def test_parse_eml_keeps_the_thread_and_uses_the_fallback_date(self) -> None:
        parsed = parse_eml(eml(in_reply_to="<s1@x.co>", date_header=""), tz=BOGOTA,
                           fallback_date=date(2026, 3, 19))  # fmt: skip
        self.assertEqual(parsed.sent_on, date(2026, 3, 19))
        self.assertEqual(parsed.in_reply_to, "<s1@x.co>")
        with self.assertRaises(EmlRejected):
            parse_eml(eml(date_header=""), tz=BOGOTA)
