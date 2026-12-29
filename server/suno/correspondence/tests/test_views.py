"""Pestaña "Correspondencia" de la obra: tablero, registro, filtros y Excel (spec 5.1)."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class RegisterPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.request = register(self.w)
        self.base = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.viewer)  # Consulta: lee y exporta

    def test_board_and_register(self) -> None:
        response = self.client.get(self.base)
        # La entrada del menú, activa, abre la correspondencia de la obra (ADR-0058).
        self.assertContains(response, f'class="active" href="{self.base}"', html=False)
        for text in (
            "Debemos responder",
            "Nos deben",
            "Vencen en 7 días",
            "Respondidas a tiempo (90 días)",
            "OB-1-E-2026-0001",
            "Solicitud de información",
            "Interventoría XYZ",
            "Pendiente",
            "08/04/2026",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)
        self.assertNotContains(response, "Nueva comunicación")  # Consulta no radica

    def test_filters_and_search(self) -> None:
        register(self.w, outbound(self.w, subject="Salida a la interventoría"))
        response = self.client.get(self.base + "?sentido=OUT")
        self.assertContains(response, "Salida a la interventoría")
        self.assertNotContains(response, "Solicitud de información")
        response = self.client.get(self.base + "?texto=e-2026-0001&estado=pending")
        self.assertContains(response, "OB-1-E-2026-0001")

    def test_the_tab_and_the_page_only_for_readers(self) -> None:
        tab = f'href="{self.base}"'
        self.assertContains(self.client.get(f"/plataforma/proyectos/{self.w.project.pk}/"), tab)
        outsider = make_user(self.w.org, username="sin-correspondencia", role=Role.VIEWER)
        self.client.force_login(outsider)
        self.assertNotContains(self.client.get(f"/plataforma/proyectos/{self.w.project.pk}/"), tab)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(self.base + "correspondencia.xlsx").status_code, 404)

    def test_another_organization_gets_404(self) -> None:
        other = corr_world("Otra")
        self.client.force_login(other.admin)
        self.assertEqual(self.client.get(self.base).status_code, 404)

    def test_export_is_audited(self) -> None:
        response = self.client.get(self.base + "correspondencia.xlsx?sentido=IN")
        self.assertEqual(response.status_code, 200)
        self.assertIn(
            'filename="correspondencia-OB-1-2026-03-20.xlsx"', response["Content-Disposition"]
        )
        book = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertIn('name="Correspondencia"', book.read("xl/workbook.xml").decode())
        self.assertIn("OB-1-E-2026-0001", book.read("xl/worksheets/sheet1.xml").decode())
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_EXPORTED)
        self.assertEqual(event.metadata, {"rows": 1, "filters": "sentido=IN"})

    def test_the_contributor_does_not_export(self) -> None:
        self.client.force_login(self.w.contributor)
        page = self.client.get(self.base)
        self.assertNotContains(page, "correspondencia.xlsx")
        self.assertEqual(self.client.get(self.base + "correspondencia.xlsx").status_code, 403)
        self.assertFalse(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_EXPORTED).exists()
        )

    def test_too_many_rows(self) -> None:
        with mock.patch("suno.correspondence.views.MAX_EXPORT_ROWS", 0):
            response = self.client.get(self.base + "correspondencia.xlsx?estado=pending")
        self.assertRedirects(response, self.base + "?estado=pending", fetch_redirect_response=False)
