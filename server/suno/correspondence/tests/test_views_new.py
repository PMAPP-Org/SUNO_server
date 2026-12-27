"""Nueva comunicación (spec 3 y 5.2, ⚑D8, ⚑D11, ⚑D12): subir, prellenar, recalcular y radicar."""

from __future__ import annotations

import re
import tempfile
import unittest
import unittest.mock as mock
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.models import Communication, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import PDF, TODAY, corr_world, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

TOKEN = re.compile(r'name="token" value="([^"]+)"')


@skip_without_db
class NewCommunicationTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()
        self.url = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/nueva/"
        self.client.force_login(self.w.contributor)

    def blank_token(self) -> str:
        found = TOKEN.search(self.client.get(self.url + "?blanco=1").content.decode())
        self.assertIsNotNone(found)
        return found.group(1) if found else ""

    def post(self, action: str, **overrides: Any) -> Any:
        values: dict[str, Any] = {
            "accion": action,
            "token": self.blank_token(),
            "direction": "IN",
            "type": str(self.w.oficio.pk),
            "subject": "Solicitud de información",
            "document_date": "2026-03-20",
            "received_on": "2026-03-20",
            "sender_entity": str(self.w.supervisor.pk),
            "sender_contact": str(self.w.ana.pk),
        }
        values.update(overrides)
        return self.client.post(self.url, {k: v for k, v in values.items() if v is not None})

    def test_the_start_page(self) -> None:
        page = self.client.get(self.url)
        self.assertContains(page, 'name="archivo"', html=False)
        self.assertContains(page, "Empezar en blanco")
        blank = self.client.get(self.url + "?blanco=1")
        self.assertContains(blank, 'value="2026-03-20"', html=False)
        listing = self.client.get(f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/")
        self.assertContains(listing, "Nueva comunicación")
        self.client.force_login(self.w.viewer)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_radicar_without_a_proposal_shows_the_date_first(self) -> None:
        """⚑D11: la fecha límite no se había calculado; no se radica sin que el usuario la vea."""
        page = self.post("radicar")
        self.assertEqual(Communication.objects.count(), 0)
        self.assertContains(page, "Revisa la fecha límite recalculada")
        self.assertContains(page, 'name="response_due_on" value="2026-04-08"', html=False)
        self.assertContains(page, "10 días hábiles — plazo de la organización")

    def test_recalculate_then_file(self) -> None:
        page = self.post("recalcular")
        self.assertContains(page, "10 días hábiles — plazo de la organización")
        token = TOKEN.search(page.content.decode())
        response = self.post(
            "radicar",
            token=token.group(1) if token else "",
            requires_response="on",
            response_due_on="2026-04-08",
            proposed_requires="1",
            proposed_due="2026-04-08",
        )
        found = Communication.objects.get()
        self.assertRedirects(
            response,
            f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/{found.pk}/",
            fetch_redirect_response=False,
        )
        self.assertEqual(found.filing_number, "OB-1-E-2026-0001")
        self.assertIn("OB-1-E-2026-0001", self.client.get(response["Location"]).content.decode())

    def test_an_edited_date_survives_a_recalculation(self) -> None:
        page = self.post("recalcular", requires_response="on", response_due_on="2026-04-30",
                         proposed_requires="1", proposed_due="2026-04-08")  # fmt: skip
        self.assertContains(page, 'name="response_due_on" value="2026-04-30"', html=False)

    def test_errors_keep_the_form(self) -> None:
        page = self.post("radicar", subject="", requires_response="on",
                         response_due_on="2026-04-08", proposed_requires="1",
                         proposed_due="2026-04-08")  # fmt: skip
        self.assertEqual(page.status_code, 200)
        self.assertFalse(Communication.objects.exists())

    def test_upload_an_eml_prefills_the_form(self) -> None:
        register(self.w, token=None)  # ocupa el 0001 con otro correo
        Communication.objects.update(message_id="<abc123@interventoria.com>")
        upload = SimpleUploadedFile("correo.eml", sample_eml())
        page = self.client.post(self.url, {"accion": "subir", "archivo": upload})
        body = page.content.decode()
        self.assertIn('value="Solicitud de información"', body)
        self.assertIn(f'<option value="{self.w.supervisor.pk}" selected>', body)
        self.assertIn(f'<option value="{self.w.ana.pk}" selected>', body)
        self.assertIn('value="2026-03-17"', body)  # la fecha del correo
        self.assertIn("Este correo ya está radicado como OB-1-E-2026-0001", body)
        self.assertIn("correo.eml, oficio.pdf", body)

    def test_upload_and_file_keeps_the_original_and_attachments(self) -> None:
        upload = SimpleUploadedFile("correo.eml", sample_eml())
        page = self.client.post(self.url, {"accion": "subir", "archivo": upload})
        token = TOKEN.search(page.content.decode())
        self.post(
            "radicar",
            token=token.group(1) if token else "",
            document_date="2026-03-17",
            received_on="2026-03-17",
            requires_response="on",
            response_due_on="2026-04-01",
            proposed_requires="1",
            proposed_due="2026-04-01",
        )
        found = Communication.objects.get()
        self.assertEqual(
            found.response_due_on.isoformat() if found.response_due_on else "", "2026-04-01"
        )
        self.assertEqual(CommunicationFile.objects.filter(communication=found).count(), 2)

    def test_a_bad_file_is_explained(self) -> None:
        upload = SimpleUploadedFile("foto.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
        page = self.client.post(self.url, {"accion": "subir", "archivo": upload})
        self.assertContains(page, "El original debe ser un correo (.eml o .msg) o un PDF.")
        pdf = SimpleUploadedFile("oficio.pdf", PDF)
        self.assertContains(
            self.client.post(self.url, {"accion": "subir", "archivo": pdf}), "oficio.pdf"
        )

    def test_a_double_submit_is_rejected(self) -> None:
        token = self.blank_token()
        values = {"token": token, "requires_response": "on", "response_due_on": "2026-04-08",
                  "proposed_requires": "1", "proposed_due": "2026-04-08"}  # fmt: skip
        self.post("radicar", **values)
        page = self.post("radicar", **values)
        self.assertContains(page, "ya se radicó")
        self.assertEqual(Communication.objects.count(), 1)
