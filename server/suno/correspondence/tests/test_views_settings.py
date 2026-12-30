"""Configuración de correspondencia de la obra (spec 1.3 y 5.6): prefijo y plazos."""

from __future__ import annotations

import unittest
import unittest.mock as mock

from django.test import TestCase

from suno.core.models import Project, ProjectCommunicationTerm
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SettingsPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        # ⚙ Configuración ▸ Del proyecto ▸ Correspondencia (ADR-0057).
        self.url = f"/plataforma/proyectos/{self.w.project.pk}/configuracion/correspondencia/"
        self.client.force_login(self.w.admin)

    def row(self, action: str, **values: object) -> dict[str, object]:
        prefix = str(self.w.oficio.pk)
        data: dict[str, object] = {"accion": action, "fila": prefix, f"{prefix}-type_id": prefix}
        data.update({f"{prefix}-{key}": value for key, value in values.items()})
        return data

    def test_the_page(self) -> None:
        page = self.client.get(self.url)
        for text in ("Prefijo del radicado", 'value="OB-1"', "Plazos de la obra", "Oficio",
                     "10 días hábiles", "No requiere respuesta"):  # fmt: skip
            with self.subTest(text=text):
                self.assertContains(page, text, html=False)
        # Solo se entra por ⚙ Configuración (decisión del usuario, 2026-12-29).
        self.assertNotContains(self.client.get(self.root), 'href="' + self.url + '"', html=False)

    def test_prefix(self) -> None:
        self.client.post(self.url, {"accion": "prefijo", "prefix": "int-7"})
        self.assertEqual(Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "INT-7")
        register(self.w)
        page = self.client.post(self.url, {"accion": "prefijo", "prefix": "ZZ"}, follow=True)
        self.assertContains(page, "quedó fijo")
        self.assertEqual(Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "INT-7")

    def test_set_and_clear_a_term(self) -> None:
        page = self.client.post(
            self.url,
            self.row("plazo", requires_response="on", days="5", kind="calendar"),
            follow=True,
        )
        self.assertContains(page, "5 días calendario")
        self.assertTrue(ProjectCommunicationTerm.objects.filter(project=self.w.project).exists())
        self.client.post(
            self.url, self.row("plazo", days="5", kind="calendar"), follow=True
        )  # sin "requiere respuesta": los días se descartan
        term = ProjectCommunicationTerm.objects.get(project=self.w.project)
        self.assertEqual((term.requires_response, term.response_days), (False, None))
        self.client.post(self.url, self.row("quitar", kind="business"))
        self.assertFalse(ProjectCommunicationTerm.objects.exists())

    def test_only_the_manager(self) -> None:
        self.client.force_login(self.w.contributor)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertNotContains(self.client.get(self.root), 'href="' + self.url + '"')
