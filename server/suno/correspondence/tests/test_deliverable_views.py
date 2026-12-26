"""Correspondencia C4b, spec 3 y 4.7 y 4.10: las páginas de entregables de la obra, sus
permisos y su IDOR."""

from __future__ import annotations

import io
import unittest
import zipfile
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.core.models import AuditEvent
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import deliver, item, letter
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class PagesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/entregables/"
        self.client.force_login(self.w.admin)

    def get(self, path: str = "", **query: Any) -> Any:
        return self.client.get(self.root + path, query)


@skip_without_db
class ListPageTests(PagesCase):
    def test_what_is_due_by_default(self) -> None:
        w = self.w
        item(w, date(2026, 3, 19), title="Informe de febrero")
        item(w, date(2026, 4, 6), title="Plan de calidad", direction="IN")
        done = item(w, date(2026, 3, 18), title="Entregado")
        deliver(w, done, letter(w, date(2026, 3, 18)))
        page = self.get()
        self.assertEqual([row[0].title for row in page.context["rows"]],
                         ["Informe de febrero", "Plan de calidad"])  # fmt: skip
        for text in ("Vencido hace 1 día hábil", "Nos lo entregan", "Lo entregamos nosotros",
                     "Interventoría XYZ", "Nuevo entregable", "Nueva serie", "Calendario",
                     'aria-current="page">Entregables</a>'):  # fmt: skip
            self.assertContains(page, text)
        self.assertNotContains(page, "Entregado</td>")
        self.assertContains(self.get(estado="todos"), "Entregado a tiempo")

    def test_empty_and_the_viewer(self) -> None:
        self.assertContains(self.get(), "No hay entregables abiertos.")
        self.client.force_login(self.w.viewer)
        page = self.get()
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Nuevo entregable")
        self.assertContains(page, "entregables.xlsx")

    def test_more_filters_open_when_used(self) -> None:
        self.assertNotContains(self.get(), '<details class="co-more" open>')
        self.assertContains(self.get(origen="request"), '<details class="co-more" open>')

    def test_another_organization_or_no_section_is_404(self) -> None:
        other = corr_world("Ajena")
        self.client.force_login(other.admin)
        self.assertEqual(self.get().status_code, 404)


@skip_without_db
class ExportTests(PagesCase):
    def test_the_manager_and_the_viewer_export(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6), title="=HYPERLINK(1)", baseline_due_on=date(2026, 4, 1))
        response = self.get("entregables.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertIn("entregables-OB-1-2026-03-20.xlsx", response["Content-Disposition"])
        sheet = zipfile.ZipFile(io.BytesIO(response.content)).read("xl/worksheets/sheet1.xml")
        text = sheet.decode()
        for value in (found.code, "corrimiento_dias", "Lo entregamos nosotros", "Contractual"):
            self.assertIn(value, text)
        self.assertNotIn("<t>=HYPERLINK", text)
        event = AuditEvent.objects.get(action="deliverable.exported")
        self.assertEqual((event.target, event.metadata["rows"]), (f"project:{w.project.pk}", 1))
        self.client.force_login(w.contributor)
        self.assertEqual(self.get("entregables.xlsx").status_code, 403)


@skip_without_db
class CalendarPageTests(PagesCase):
    def test_the_month(self) -> None:
        w = self.w
        found = item(w, date(2026, 3, 19), title="Informe de febrero")
        for n in range(5):
            comm(w, date(2026, 3, 26), subject=f"respuesta {n}")
        page = self.get("calendario/")
        for text in ("Marzo de 2026", "?mes=2026-02", "?mes=2026-04", "Informe de febrero",
                     "Vencido hace 1 día hábil", "+1 más", f"obra={w.project.pk}",
                     "desde=2026-03-26", "Respuesta"):  # fmt: skip
            self.assertContains(page, text)
        self.assertContains(page, f"/entregables/{found.pk}/")
        self.assertContains(self.get("calendario/", mes="2026-04"), "Abril de 2026")
        self.assertContains(self.get("calendario/", mes="9999-99"), "Marzo de 2026")
