"""Detalle de una comunicación (spec 5.3): datos, soportes, respuestas, acciones e historial."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.models import Communication, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files

from .factories import PDF, TODAY, corr_world, data, outbound, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class DetailTests(TestCase):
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
        ctx = self.w.ctx()
        staged = files.stage_original(SimpleUploadedFile("c.eml", sample_eml()), "c.eml")
        token = files.sign_upload(ctx, self.w.project, staged.files)
        self.request = register(self.w, token=token)
        self.answer = register(self.w, outbound(self.w, responds_to=(self.request.filing_number,)))
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.base = f"{self.root}{self.request.pk}/"
        self.client.force_login(self.w.admin)

    def test_the_page(self) -> None:
        page = self.client.get(self.base)
        for text in (
            "OB-1-E-2026-0001",
            "Respondida a tiempo",
            "Debemos responder",
            "Interventoría XYZ",
            "Ana Pérez",
            "c.eml",
            "oficio.pdf",
            "OB-1-S-2026-0001",
            "Radicada",
            "Respuesta ligada",
            "Editar",
            "Anular",
        ):
            with self.subTest(text=text):
                self.assertContains(page, text)
        self.assertNotContains(page, "Cerrar sin respuesta")  # ya está respondida
        self.assertContains(self.client.get(self.root), f'href="{self.base}"')

    def test_the_viewer_sees_no_actions(self) -> None:
        self.client.force_login(self.w.viewer)
        page = self.client.get(self.base)
        for text in ("Editar", "Anular", "Ligar respuesta", "Quitar vínculo"):
            with self.subTest(text=text):
                self.assertNotContains(page, text)
        self.assertEqual(
            self.client.post(self.base + "anular/", {"anulacion-reason": "x" * 12}).status_code, 403
        )

    def test_download_uses_a_generated_name(self) -> None:
        original = CommunicationFile.objects.get(communication=self.request, role="original")
        response = self.client.get(f"{self.base}soportes/{original.pk}/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("OB-1-E-2026-0001-original.eml", response["Location"])
        annex = CommunicationFile.objects.get(communication=self.request, role="attachment")
        self.assertIn(
            "OB-1-E-2026-0001-anexo-01.pdf",
            self.client.get(f"{self.base}soportes/{annex.pk}/")["Location"],
        )

    def test_a_file_of_another_communication_is_404(self) -> None:
        original = CommunicationFile.objects.get(communication=self.request, role="original")
        url = f"{self.root}{self.answer.pk}/soportes/{original.pk}/"
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_edit(self) -> None:
        self.assertContains(
            self.client.get(self.base + "editar/"), 'value="Solicitud de información"', html=False
        )
        response = self.client.post(
            self.base + "editar/",
            {
                # El oculto con la fecha que mostró el formulario (C4a).
                "shown_due": self.request.response_due_on.isoformat(),
                "type": str(self.w.oficio.pk),
                "subject": "Asunto corregido",
                "document_date": "2026-03-20",
                "received_on": "2026-03-20",
                "sender_entity": str(self.w.supervisor.pk),
                "sender_contact": str(self.w.ana.pk),
                "requires_response": "on",
                "response_due_on": "2026-04-08",
            },
        )
        self.assertRedirects(response, self.base, fetch_redirect_response=False)
        self.assertEqual(Communication.objects.get(pk=self.request.pk).subject, "Asunto corregido")
        self.client.force_login(self.w.viewer)
        self.assertEqual(self.client.get(self.base + "editar/").status_code, 403)

    def test_link_close_and_void(self) -> None:
        second = register(self.w, data(self.w, subject="Otra solicitud"))
        url = f"{self.root}{second.pk}/"
        page = self.client.post(url + "ligar/", {"filing_number": "OB-1-E-2026-0001"}, follow=True)
        self.assertContains(page, "sentido contrario")
        page = self.client.post(url + "cerrar/", {"cierre-reason": "corto"}, follow=True)
        self.assertContains(page, "al menos 10 letras")
        page = self.client.post(
            url + "cerrar/", {"cierre-reason": "La interventoría la retiró."}, follow=True
        )
        self.assertContains(page, "Cerrada sin respuesta")
        page = self.client.post(
            url + "anular/", {"anulacion-reason": "Radicada por error."}, follow=True
        )
        self.assertContains(page, "Anulada")
        self.assertNotContains(page, ">Editar<", html=False)

    def test_unlink_only_for_the_manager(self) -> None:
        link = self.request.response_links.get()
        url = f"{self.base}desligar/{link.pk}/"
        self.client.force_login(self.w.contributor)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.w.admin)
        page = self.client.post(url, follow=True)
        self.assertContains(page, "Vínculo quitado")
        self.assertContains(page, "Pendiente")

    def test_upload_the_missing_original(self) -> None:
        url = f"{self.root}{self.answer.pk}/"
        page = self.client.post(
            url + "original/", {"archivo": SimpleUploadedFile("oficio.pdf", PDF)}, follow=True
        )
        self.assertContains(page, "Original guardado")
        self.assertEqual(
            CommunicationFile.objects.get(communication=self.answer).file_name, "oficio.pdf"
        )
        self.assertNotContains(self.client.get(url), "Subir original")

    def test_another_organization_gets_404(self) -> None:
        other = corr_world("Otra")
        self.client.force_login(other.admin)
        for path in ("", "editar/"):
            with self.subTest(path):
                self.assertEqual(self.client.get(self.base + path).status_code, 404)
        self.assertEqual(
            self.client.post(self.base + "anular/", {"anulacion-reason": "x" * 12}).status_code, 404
        )
