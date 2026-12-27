"""Correspondencia C4b, spec 3.6 a 3.8: los entregables en "Mis pendientes", en la lista de todas
las obras y en su Excel, con la columna "Clase"."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile
from datetime import date

from django.test import TestCase

from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import item
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PENDING = "/plataforma/correspondencia/pendientes/"
LIST = PENDING + "todas/"
EXPORT = PENDING + "todas.xlsx"


@skip_without_db
class MixedPagesTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.client.force_login(self.w.admin)

    def test_my_pending_with_both_classes(self) -> None:
        w = self.w
        found = item(w, date(2026, 3, 19), assignee=w.admin, title="Informe de febrero")
        comm(w, date(2026, 3, 18), assignee=w.admin, subject="Solicitud vencida")
        free = item(w, TODAY, title="Plan de calidad")
        page = self.client.get(PENDING)
        for text in ("Clase</th>", "Entregable", "Respuesta", "Debemos entregar",
                     "Vencido hace 1 día hábil", "Vencida hace 2 días hábiles",
                     f"/entregables/{found.pk}/", "Tomarlo</button>"):  # fmt: skip
            self.assertContains(page, text)
        overdue = next(rows for section, rows in page.context["sections"]
                       if section.code == "overdue_mine")  # fmt: skip
        self.assertEqual([line.number for line in overdue][1], found.code)  # 18 y 19
        response = self.client.post(
            f"/plataforma/proyectos/{w.project.pk}/correspondencia/entregables/{free.pk}/responsable/",
            {"accion": "tomar", "volver": "pendientes"},
        )
        self.assertRedirects(response, PENDING, fetch_redirect_response=False)
        free.refresh_from_db()
        self.assertEqual(free.assignee, w.admin)

    def test_the_list_filters_by_class(self) -> None:
        w = self.w
        item(w, TODAY, title="Plan de calidad")
        comm(w, TODAY, subject="Solicitud")
        page = self.client.get(LIST)
        self.assertContains(page, "Página 1 de 1 · 2 pendientes")
        self.assertContains(page, '<option value="entregables"')
        self.assertContains(page, ">Debemos</option>")
        only = self.client.get(LIST, {"clase": "entregables"})
        self.assertEqual([line.subject for line in only.context["rows"]], ["Plan de calidad"])

    def test_the_export_has_both(self) -> None:
        w = self.w
        found = item(w, TODAY, title="Plan de calidad", baseline_due_on=date(2026, 3, 16))
        comm(w, TODAY, subject="Solicitud")
        response = self.client.get(EXPORT)
        sheet = zipfile.ZipFile(io.BytesIO(response.content)).read("xl/worksheets/sheet1.xml")
        text = sheet.decode()
        for value in ("clase", "radicado", "Entregable", "Respuesta", found.code, "Plan de calidad",
                      "Debemos entregar", "2026-03-16"):  # fmt: skip
            self.assertIn(value, text)
