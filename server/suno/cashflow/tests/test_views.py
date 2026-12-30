"""Pestaña "Flujo de caja" de la obra y su Excel (costos, pieza 7b, spec 3)."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile
from datetime import date
from decimal import Decimal

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.closing.tests.factories import TODAY, closing_world, stored_snapshot
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, CostEntry, Organization, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CashflowPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.base = f"/plataforma/proyectos/{self.cw.project.pk}/flujo/"
        self.client.force_login(self.cw.viewer)  # Consulta de Costos: ve y exporta

    def test_the_page_with_cards_chart_table_notice_and_note(self) -> None:
        response = self.client.get(self.base)
        # Una sola vista: sin fila de pestañas; el menú marca Flujo de caja (ADR-0060).
        self.assertContains(response, f'class="active" href="{self.base}"', html=False)
        self.assertNotContains(response, 'class="module-tabs"', html=False)
        for text in (
            "Pagos de los próximos 3 meses",
            "Por pagar estimado",
            "Mes pico",
            "Retenciones por devolver",
            "Desviación frente al último cierre",
            "Abr-2026",
            "Jun-2026",
            "1.800.000",
            "El cronograma no tiene trabajo pendiente",
            "Pagos esperados según Días de pago (30 días). SUNO no registra pagos.",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)  # fmt: skip
        self.assertContains(response, 'class="cf-chart"', html=False)
        self.assertContains(response, "15/05/2026")  # fecha de corte de la cabecera

    def test_summary_cards_notices_and_detail(self) -> None:
        # D3 y D4 (ADR-0061): tres tarjetas arriba, la nota del cálculo en la franja de avisos
        # y el resto de las cifras en «Ver detalle».
        html = self.client.get(self.base).content.decode()
        strip = html.index('<details class="notices">')
        self.assertLess(strip, html.index("summary-cards"))
        self.assertIn("⚠</span> 1 aviso · Ver", html)
        self.assertIn("El cronograma no tiene trabajo pendiente", html[strip:])
        self.assertNotIn('class="cl-warn"', html)
        top = html[html.index("summary-cards") : html.index('id="cf-title"')]
        for label in ("Por pagar estimado", "Pagos de los próximos 3 meses", "Mes pico"):
            with self.subTest(label=label):
                self.assertIn(f"<span>{label}</span>", top)
        self.assertIn('title="$1.800.000,00">$1,8\u00a0M', top)
        detail = html[html.index('<details class="cf-detail-block">') :]
        self.assertIn("Retenciones por devolver", detail)
        self.assertIn("Desviación frente al último cierre", detail)

    def test_payable_does_not_go_negative_and_explains_the_reversals(self) -> None:
        """M4: la reversa del 10/05 (pago esperado el 09/06) supera lo pendiente."""
        original = CostEntry.objects.get(project=self.cw.project, amount=Decimal("600000.00"))
        self.cw.cost("-600000.00", date(2026, 5, 10), reverses=original)
        response = self.client.get(self.base)
        self.assertEqual(response.context["flow"].indicators.payable, Decimal("0.00"))
        self.assertContains(response, "Descuenta reversas por")
        self.assertNotContains(self.client.get(self.base), "Descuenta reversas por -")

    def test_without_reversals_there_is_no_note(self) -> None:
        self.assertNotContains(self.client.get(self.base), "Descuenta reversas por")

    def test_the_deviation_against_the_last_close(self) -> None:
        stored_snapshot(self.cw, date(2026, 4, 1), {"cashflow": {"months": [
            {"month": "2026-05-01", "total": "0.00"},
            {"month": "2026-06-01", "total": "1500000.00"},
        ]}})  # fmt: skip
        response = self.client.get(self.base)
        self.assertContains(response, "Abr-2026")
        self.assertContains(response, "300.000")  # 1.800.000 hoy − 1.500.000 proyectado
        self.assertContains(response, "(20,0&nbsp;%)")  # sin partir antes del %

    def test_the_tab_and_the_page_only_for_costs_readers(self) -> None:
        tab = f'href="{self.base}"'
        self.assertContains(self.client.get(f"/plataforma/proyectos/{self.cw.project.pk}/"), tab)
        reader = make_user(self.cw.world.org, username="sin-costos", role=Role.VIEWER)
        self.client.force_login(reader)
        self.assertNotContains(self.client.get(f"/plataforma/proyectos/{self.cw.project.pk}/"), tab)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(f"{self.base}flujo.xlsx").status_code, 404)

    def test_another_organization_gets_404(self) -> None:
        other = closing_world("Otra")
        self.client.force_login(other.world.admin)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(f"{self.base}flujo.xlsx").status_code, 404)

    def test_the_payment_days_come_from_the_organization(self) -> None:
        Organization.objects.filter(pk=self.cw.world.org.pk).update(payment_days=0)
        self.assertContains(self.client.get(self.base), "(0 días)")

    def test_a_costs_reader_without_export_gets_403(self) -> None:
        """M6: en la matriz todos los roles de Costos exportan; la rama se prueba con la política
        en falso, como en `closing` y `materials`."""
        with mock.patch("suno.cashflow.views.can_export_costs", return_value=False):
            page = self.client.get(self.base)
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "flujo.xlsx")
            self.assertEqual(self.client.get(f"{self.base}flujo.xlsx").status_code, 403)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.CASHFLOW_EXPORTED).exists())

    def test_export_two_sheets_audited(self) -> None:
        response = self.client.get(f"{self.base}flujo.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertIn('filename="flujo-', response["Content-Disposition"])
        self.assertIn('-2026-05-15.xlsx"', response["Content-Disposition"])
        book = zipfile.ZipFile(io.BytesIO(response.content))
        workbook = book.read("xl/workbook.xml").decode()
        self.assertIn('name="Flujo"', workbook)
        self.assertIn('name="Indicadores"', workbook)
        self.assertIn("2026-06", book.read("xl/worksheets/sheet1.xml").decode())
        event = AuditEvent.objects.get(action=AuditAction.CASHFLOW_EXPORTED)
        self.assertEqual(
            (event.target, event.metadata),
            (f"project:{self.cw.project.pk}", {"cut": "2026-05-15", "payment_days": 30}),
        )
