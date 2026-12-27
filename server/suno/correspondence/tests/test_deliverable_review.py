"""Correspondencia C4b: pruebas de regresión de la revisión de código de la pieza (fila 65 de
`docs/bugs/historial.md`). Las de las series (I1, I2, M1, M5) están en `test_deliverable_series`;
las de concurrencia (M9), en `test_deliverable_concurrency`."""

from __future__ import annotations

import io
import re
import unittest
import unittest.mock as mock
import zipfile
from datetime import date
from typing import Any

from django.http import Http404
from django.test import TestCase

from suno.core.models import Deliverable, DeliverableSeries, Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverables import (
    DeliverableData,
    assign_deliverable,
    create_deliverable,
    link_submission,
    take_deliverable,
    unlink_submission,
)

from .deliverable_factories import item, letter
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ReviewCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def data(self, **values: Any) -> DeliverableData:
        found: dict[str, Any] = {
            "title": "Informe mensual", "direction": "OUT",
            "counterpart_entity_id": self.w.supervisor.pk, "due_on": date(2026, 4, 6),
        }  # fmt: skip
        found.update(values)
        return DeliverableData(**found)

    def rejected(self, **values: Any) -> list[str]:
        with self.assertRaises(CorrespondenceRejected) as caught:
            create_deliverable(self.w.ctx(), self.w.project, self.data(**values))
        return caught.exception.errors


@skip_without_db
class OldDateTests(ReviewCase):
    def test_a_due_date_in_the_year_1_is_rejected(self) -> None:
        """I2: el mismo piso razonable que el calendario (año 2000)."""
        self.assertIn("anterior al 01/01/2000", self.rejected(due_on=date(1, 1, 1))[0])
        self.assertIn("anterior al 01/01/2000", self.rejected(due_on=date(1999, 12, 31))[0])
        found = create_deliverable(self.w.ctx(), self.w.project, self.data(due_on=date(2000, 1, 1)))
        self.assertEqual(found.due_on, date(2000, 1, 1))


@skip_without_db
class SummaryTaskTests(ReviewCase):
    def test_a_summary_task_is_rejected_unless_already_linked(self) -> None:
        """M4: la lista no ofrece tareas resumen; el servicio tampoco las acepta."""
        w = self.w
        summary = Task.objects.create(
            org=w.org, project=w.project, uid=1, outline_number="1", outline_level=1,
            sort_order=1, name="Etapa 1", is_summary=True,
        )  # fmt: skip
        self.assertEqual(
            self.rejected(task_id=summary.pk),
            ["Elige una tarea del cronograma que no sea un resumen."],
        )


@skip_without_db
class UnlinkUrlTests(ReviewCase):
    def test_the_submission_must_belong_to_the_deliverable_of_the_url(self) -> None:
        """M3: desligar con el id de otra entrega de la misma obra da 404."""
        w = self.w
        mine, other = item(w, date(2026, 4, 6)), item(w, date(2026, 4, 6))
        sent = letter(w, TODAY)
        link = link_submission(w.ctx(), w.project, other.pk, sent.filing_number)
        with self.assertRaises(Http404):
            unlink_submission(w.ctx(), w.project, mine.pk, link.pk, "Se ligó a otro entregable.")
        self.assertTrue(other.submissions.filter(pk=link.pk).exists())
        url = (f"/plataforma/proyectos/{w.project.pk}/correspondencia/entregables/{mine.pk}/"
               f"desligar/{link.pk}/")  # fmt: skip
        self.client.force_login(w.admin)
        response = self.client.post(url, {"desligar-reason": "Se ligó a otro entregable."})
        self.assertEqual(response.status_code, 404)


@skip_without_db
class AuthorshipTests(ReviewCase):
    def test_assigning_records_who_and_does_not_detach(self) -> None:
        """M7 e I1: cambiar el responsable deja quién y cuándo, y no marca la ocurrencia como
        cambiada a mano."""
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.project, title="Informe", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
            start_on=date(2026, 4, 6), count=1, created_by=w.admin,
        )  # fmt: skip
        found = item(w, date(2026, 4, 6), series=series)
        before = found.updated_at
        assign_deliverable(w.ctx(), w.project, found.pk, w.contributor.pk)
        found.refresh_from_db()
        self.assertEqual((found.updated_by_id, found.detached), (w.admin.pk, False))
        self.assertGreater(found.updated_at, before)
        free = item(w, date(2026, 4, 6), series=series)
        take_deliverable(w.ctx(w.contributor), w.project, free.pk)
        free.refresh_from_db()
        self.assertEqual((free.updated_by_id, free.detached), (w.contributor.pk, False))


@skip_without_db
class FollowupExcelTests(ReviewCase):
    def test_the_header_keeps_radicado_and_adds_clase_at_the_end(self) -> None:
        """M6: el encabezado de C4a no cambia; «clase» va al final."""
        w = self.w
        found = item(w, TODAY, title="Plan de calidad")
        sent = comm(w, TODAY, subject="Solicitud")
        self.client.force_login(w.admin)
        response = self.client.get("/plataforma/correspondencia/pendientes/todas.xlsx")
        book = zipfile.ZipFile(io.BytesIO(response.content))
        strings = book.read("xl/sharedStrings.xml").decode() if "xl/sharedStrings.xml" in \
            book.namelist() else ""  # fmt: skip
        sheet = book.read("xl/worksheets/sheet1.xml").decode() + strings
        self.assertLess(sheet.index("radicado"), sheet.index("obra"))
        self.assertLess(sheet.index("motivo_prorroga"), sheet.index("clase"))
        self.assertNotIn(">numero<", sheet)
        for value in (found.code, sent.filing_number, "Entregable", "Respuesta"):
            self.assertIn(value, sheet)
        self.assertEqual(Deliverable.objects.count(), 1)


@skip_without_db
class DetailIdsTests(ReviewCase):
    def test_each_unlink_form_has_its_own_ids(self) -> None:
        """M8: dos entregas ligadas no repiten el `id` del campo del motivo."""
        w = self.w
        found = item(w, date(2026, 4, 6))
        for when in (date(2026, 3, 18), TODAY):
            link_submission(w.ctx(), w.project, found.pk, letter(w, when).filing_number)
        self.client.force_login(w.admin)
        page = self.client.get(
            f"/plataforma/proyectos/{w.project.pk}/correspondencia/entregables/{found.pk}/"
        ).content.decode()
        ids = re.findall(r'id="(id_desligar[^"]*)"', page)
        self.assertEqual(len(ids), 2)
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(page.count('name="desligar-reason"'), 2)


@skip_without_db
class SeriesPreviewPageTests(ReviewCase):
    def test_the_preview_says_how_many_dates_already_passed(self) -> None:
        """M1: hoy es 20/03/2026; el 06/02 y el 06/03 no se crean y la vista previa lo dice."""
        w = self.w
        self.client.force_login(w.admin)
        page = self.client.post(
            f"/plataforma/proyectos/{w.project.pk}/correspondencia/entregables/series/nueva/",
            {"title": "Informe mensual", "counterpart": str(w.supervisor.pk), "direction": "OUT",
             "interval": "1", "frequency": "monthly", "start_on": "2026-02-06",
             "end_on": "2026-09-30", "adjust": "next", "assignee": "", "nonce": "n-1"},
        )  # fmt: skip
        self.assertContains(page, "2 fechas de la regla ya pasaron y no se crean.")
        self.assertContains(page, "Crear las 6 entregas")
