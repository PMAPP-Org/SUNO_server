"""El cierre en las pantallas que ya existían (spec 3.3)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from decimal import Decimal
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from suno.core.models import CostKind, CostScope
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs import importer
from suno.costs import services as cost_services
from suno.costs.services import EntryData
from suno.costs.tests.factories import entry, support_blob

from .factories import MARCH, TODAY, closing_world, mark_closed, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

NOTICE = "El mes Mar-2026 está cerrado; este movimiento quedará con fecha 01/04/2026."
LATE_TAG = '<span class="cl-tag">tardío</span>'


@skip_without_db
class ExistingScreensTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.costs = f"/plataforma/proyectos/{self.project.pk}/costos/"
        mark_closed(self.cw.world, MARCH)
        self.client.force_login(self.cw.world.supervisor)

    def late_draft(self, day: date = date(2026, 3, 20)) -> Any:
        return entry(self.cw.world, amount="80000.00", day=day,
                     attachment=support_blob(), created_by=self.cw.contributor,
                     description="Factura tardía")  # fmt: skip

    def test_cost_detail_warns_before_approving(self) -> None:
        draft = self.late_draft()
        self.assertContains(self.client.get(f"{self.costs}{draft.pk}/"), NOTICE)

    def test_no_notice_for_an_open_month_or_for_who_cannot_approve(self) -> None:
        on_time = self.late_draft(date(2026, 4, 20))
        self.assertNotContains(self.client.get(f"{self.costs}{on_time.pk}/"), "está cerrado")
        draft = self.late_draft()
        self.client.force_login(self.cw.viewer)  # lee pero no aprueba
        self.assertNotContains(self.client.get(f"{self.costs}{draft.pk}/"), "está cerrado")

    def test_ledger_shows_the_document_date_and_filters_late_ones(self) -> None:
        draft = self.late_draft()
        cost_services.approve(self.cw.ctx(self.cw.world.supervisor), self.project, draft.pk)
        self.cw.cost("1000.00", date(2026, 4, 10), description="A tiempo")
        response = self.client.get(self.costs)
        self.assertContains(response, "Fecha documento")
        self.assertContains(response, "20/03/2026")
        self.assertContains(response, LATE_TAG, count=1)
        response = self.client.get(self.costs + "?tardios=1")
        self.assertContains(response, "Factura tardía")
        self.assertNotContains(response, "A tiempo")
        self.assertContains(response, 'name="tardios" value="1" checked')

    def test_the_form_lists_the_closed_months(self) -> None:
        response = self.client.get(self.costs + "nuevo/")
        self.assertContains(response, "Meses cerrados hasta Mar-2026")

    def test_the_form_says_nothing_without_closed_months(self) -> None:
        other = closing_world("Otra constructora")
        self.client.force_login(other.world.supervisor)
        response = self.client.get(f"/plataforma/proyectos/{other.project.pk}/costos/nuevo/")
        self.assertNotContains(response, "Meses cerrados")

    def test_the_import_preview_marks_rows_in_a_closed_month(self) -> None:
        self.client.force_login(self.cw.world.admin)
        result = importer.ImportPreview(
            # La fila de febrero (antes del primer cierre) también queda corrida.
            rows=(
                _row(2, date(2026, 3, 20)),
                _row(3, date(2026, 4, 20)),
                _row(4, date(2026, 2, 3)),
            ),
            token="t",
        )
        with mock.patch.object(importer, "preview", return_value=result):
            response = self.client.post(self.costs + "importar/", {"file": _xlsx_upload()})
        self.assertContains(response, '<span class="cl-tag">mes cerrado</span>', count=2)

    def test_control_shows_the_range_and_the_official_link(self) -> None:
        stored_snapshot(self.cw, MARCH, project_flow("900000.00", "600000.00"))
        self.cw.cost("600000.00", date(2026, 3, 12))
        url = f"/plataforma/proyectos/{self.project.pk}/control/?corte=2026-03-31"
        response = self.client.get(url)
        self.assertContains(response, "Por CPI × SPI")
        self.assertContains(response, "Foto oficial de Mar-2026")
        self.assertContains(response, f"/plataforma/proyectos/{self.project.pk}/cierres/2026-03/")
        response = self.client.get(url.replace("2026-03-31", "2026-04-20"))
        self.assertNotContains(response, "Foto oficial")


def _xlsx_upload() -> SimpleUploadedFile:
    return SimpleUploadedFile("costos.xlsx", b"PK\x03\x04", content_type="application/zip")


def _row(line: int, day: date) -> importer.PreviewRow:
    data = EntryData(
        incurred_on=day, kind=str(CostKind.MATERIALS), description=f"Fila {line}",
        amount=Decimal("1000.00"), third_party="", document_type="", document_number="",
        scope=str(CostScope.INDIRECT),
    )  # fmt: skip
    return importer.PreviewRow(line=line, data=data, assignment="Indirecto", task="")
