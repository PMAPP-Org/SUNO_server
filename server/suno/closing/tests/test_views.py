"""Pestaña "Cierres" del proyecto (spec 3.1, 3.4 y 3.5)."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile
from datetime import date

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, PeriodClose, PeriodSnapshot, PeriodStatus, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry

from .factories import TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class ClosingPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.base = f"/plataforma/proyectos/{self.cw.project.pk}/cierres/"
        self.client.force_login(self.cw.world.supervisor)  # REVIEWER: cierra, no reabre

    def close_march(self) -> None:
        response = self.client.post(f"{self.base}2026-03/cerrar/")
        self.assertRedirects(response, f"{self.base}2026-03/", fetch_redirect_response=False)

    def test_month_table_and_tab(self) -> None:
        response = self.client.get(self.base)
        self.assertContains(response, 'aria-current="page">Cierres</a>', html=False)
        self.assertContains(response, "Abr-2026")
        self.assertContains(response, "Mar-2026")
        self.assertNotContains(response, "May-2026")  # mes en curso

    def test_the_tab_is_on_other_project_pages_only_for_costs_readers(self) -> None:
        tab = f'href="{self.base}"'
        # La herramienta va en la ficha de la obra y en el menú (ADR-0058).
        overview = f"/plataforma/proyectos/{self.cw.project.pk}/ficha/"
        self.assertContains(self.client.get(overview), tab)
        reader = make_user(self.cw.world.org, username="sin-costos", role=Role.VIEWER)
        self.client.force_login(reader)  # ve el proyecto, no Costos
        response = self.client.get(overview)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, tab)
        self.assertEqual(self.client.get(self.base).status_code, 404)

    def test_close_page_lists_blockers_and_the_button_only_without_them(self) -> None:
        entry(self.cw.world, day=date(2026, 3, 20), description="Factura pendiente")
        response = self.client.get(f"{self.base}2026-03/cerrar/")
        self.assertContains(response, "Factura pendiente")
        self.assertNotContains(response, ">Cerrar Mar-2026</button>")
        response = self.client.post(f"{self.base}2026-03/cerrar/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Factura pendiente")
        self.assertFalse(PeriodClose.objects.filter(status=PeriodStatus.CLOSED).exists())

    def test_close_then_detail_with_four_estimates(self) -> None:
        self.assertContains(
            self.client.get(f"{self.base}2026-03/cerrar/"), ">Cerrar Mar-2026</button>"
        )
        self.close_march()
        response = self.client.get(f"{self.base}2026-03/")
        self.assertContains(response, "Versión 1")
        # Los rótulos de `eac.METHOD_LABELS`.
        for name in ("Por CPI", "Por CPI × SPI", "Presupuesto restante", "Tendencia 3 meses"):
            self.assertContains(response, name)
        self.assertContains(response, '<td class="num">2,4</td>')  # EAC por CPI, en millones (E3b)
        self.assertContains(response, "falta historia")  # tendencia sin 3 meses
        self.assertContains(response, "31/03/2026")  # fecha de corte de la cabecera
        # E3c: cifras abreviadas con el valor exacto en el title y la sigla junto al nombre.
        self.assertContains(response, '<abbr title="Presupuesto a la terminación">BAC</abbr>')
        self.assertContains(response, '<strong title="$')
        self.assertContains(response, "\u00a0M</strong>")

    def test_closing_a_closed_month_again_goes_to_its_detail(self) -> None:
        self.close_march()
        response = self.client.get(f"{self.base}2026-03/cerrar/")
        self.assertRedirects(response, f"{self.base}2026-03/", fetch_redirect_response=False)
        self.assertEqual(PeriodSnapshot.objects.count(), 1)

    def test_reopen_needs_reverse_permission(self) -> None:
        self.close_march()
        self.assertEqual(self.client.get(f"{self.base}2026-03/reabrir/").status_code, 403)
        self.assertEqual(
            self.client.post(f"{self.base}2026-03/reabrir/", {"reason": "x"}).status_code, 403
        )
        self.assertNotContains(self.client.get(f"{self.base}2026-03/"), "Reabrir…")
        self.client.force_login(self.cw.world.admin)  # MANAGER de Costos
        self.assertContains(self.client.get(f"{self.base}2026-03/"), "Reabrir…")
        response = self.client.post(f"{self.base}2026-03/reabrir/", {"reason": ""})
        self.assertContains(response, "Escribe el motivo")
        response = self.client.post(f"{self.base}2026-03/reabrir/", {"reason": "Factura"})
        self.assertRedirects(response, f"{self.base}2026-03/", fetch_redirect_response=False)
        period = PeriodClose.objects.get()
        self.assertEqual(period.status, PeriodStatus.OPEN)
        self.assertIsNotNone(period.reopened_at)
        # Abierto otra vez: la tabla lo marca y el cierre toma la versión 2.
        self.assertContains(self.client.get(self.base), "Reabierto")
        response = self.client.get(f"{self.base}2026-03/cerrar/")
        self.assertContains(response, "versión 2")
        self.close_march()
        response = self.client.get(f"{self.base}2026-03/")
        self.assertContains(response, "Versión 2")
        self.assertContains(response, "Factura")  # historial de versiones con el motivo

    def test_a_reason_that_ends_in_a_period_is_not_followed_by_another(self) -> None:
        self.close_march()
        self.client.force_login(self.cw.world.admin)
        reason = "Faltó un acta dentro del mes."
        self.client.post(f"{self.base}2026-03/reabrir/", {"reason": reason})
        response = self.client.get(f"{self.base}2026-03/cerrar/")
        self.assertContains(response, reason)
        self.assertNotContains(response, "mes..")
        self.assertNotContains(response, "mes.).")

    def test_only_the_last_closed_month_offers_reopen(self) -> None:
        self.close_march()
        self.client.post(f"{self.base}2026-04/cerrar/")
        self.client.force_login(self.cw.world.admin)
        self.assertNotContains(self.client.get(f"{self.base}2026-03/"), "Reabrir…")
        self.assertContains(self.client.get(f"{self.base}2026-04/"), "Reabrir…")
        response = self.client.post(f"{self.base}2026-03/reabrir/", {"reason": "Factura"})
        self.assertContains(response, "Solo se reabre el último mes cerrado")

    def test_reopen_of_an_open_month_404(self) -> None:
        self.client.force_login(self.cw.world.admin)
        self.assertEqual(self.client.get(f"{self.base}2026-03/reabrir/").status_code, 404)

    def test_items_and_exceptions_pages(self) -> None:
        self.close_march()
        self.assertContains(self.client.get(f"{self.base}2026-03/items/"), "2.1")
        response = self.client.get(f"{self.base}2026-03/excepciones/")
        self.assertContains(response, "Movimientos tardíos")
        self.assertContains(response, "EV validado tarde")

    def test_exceptions_when_the_schedule_no_longer_measures_the_cut(self) -> None:
        self.close_march()
        with mock.patch("suno.closing.views.report.ev_differences", return_value=None):
            response = self.client.get(f"{self.base}2026-03/excepciones/")
        self.assertContains(response, "El cronograma ya no permite medir este corte.")

    def test_items_and_exceptions_of_an_open_month_404(self) -> None:
        for page in ("items/", "excepciones/", "cierre-2026-03.xlsx"):
            self.assertEqual(self.client.get(f"{self.base}2026-03/{page}").status_code, 404)

    def test_exports_are_audited(self) -> None:
        self.close_march()
        for url in (f"{self.base}2026-03/cierre-2026-03.xlsx", f"{self.base}serie.xlsx"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertIn(".xlsx", response["Content-Disposition"])
            zipfile.ZipFile(io.BytesIO(response.content)).testzip()
        events = AuditEvent.objects.filter(action=AuditAction.CLOSING_EXPORTED).order_by(
            "created_at"
        )
        self.assertEqual(
            [event.metadata for event in events],
            [{"kind": "snapshot", "month": "2026-03-01", "version": 1}, {"kind": "series"}],
        )

    def test_snapshot_export_with_another_month_in_the_name_404(self) -> None:
        self.close_march()
        response = self.client.get(f"{self.base}2026-03/cierre-2026-04.xlsx")
        self.assertEqual(response.status_code, 404)

    def test_viewer_reads_and_exports_but_cannot_close(self) -> None:
        # Consulta de Costos tiene `export` en la matriz (core/access.py): exporta, no cierra.
        self.close_march()
        self.client.force_login(self.cw.viewer)
        response = self.client.get(f"{self.base}2026-03/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "cierre-2026-03.xlsx")
        self.assertNotContains(self.client.get(self.base), "Cerrar…")
        self.assertEqual(self.client.get(f"{self.base}2026-04/cerrar/").status_code, 403)
        self.assertEqual(self.client.post(f"{self.base}2026-04/cerrar/").status_code, 403)
        self.assertEqual(self.client.get(f"{self.base}serie.xlsx").status_code, 200)

    def test_exports_without_the_export_permission_403(self) -> None:
        self.close_march()
        with mock.patch("suno.closing.views.can_export_closing", return_value=False):
            self.assertNotContains(self.client.get(f"{self.base}2026-03/"), "cierre-2026-03.xlsx")
            self.assertNotContains(self.client.get(self.base), "serie.xlsx")
            self.assertEqual(self.client.get(f"{self.base}serie.xlsx").status_code, 403)
            self.assertEqual(
                self.client.get(f"{self.base}2026-03/cierre-2026-03.xlsx").status_code, 403
            )
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.CLOSING_EXPORTED).exists())

    def test_without_costs_or_from_another_org_404(self) -> None:
        self.close_march()
        urls = [
            self.base,
            f"{self.base}2026-03/",
            f"{self.base}2026-03/items/",
            f"{self.base}2026-03/excepciones/",
            f"{self.base}2026-03/cerrar/",
            f"{self.base}2026-03/reabrir/",
            f"{self.base}2026-03/cierre-2026-03.xlsx",
            f"{self.base}serie.xlsx",
        ]
        self.client.force_login(self.cw.world.agent)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        other = closing_world("Otra")
        self.client.force_login(other.world.admin)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.post(f"{self.base}2026-04/cerrar/").status_code, 404)
        self.assertEqual(
            self.client.post(f"{self.base}2026-03/reabrir/", {"reason": "x"}).status_code, 404
        )
        self.assertEqual(PeriodClose.objects.get(project=self.cw.project).version, 1)
        self.assertEqual(PeriodClose.objects.filter(status=PeriodStatus.CLOSED).count(), 1)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.CLOSING_EXPORTED).exists())

    def test_bad_or_future_month_404(self) -> None:
        for slug in ("2026-13", "marzo", "2026-05", "2026-06"):
            self.assertEqual(self.client.get(f"{self.base}{slug}/cerrar/").status_code, 404)
            self.assertEqual(self.client.get(f"{self.base}{slug}/").status_code, 404)

    def test_open_month_detail_redirects_to_the_close_page(self) -> None:
        response = self.client.get(f"{self.base}2026-04/")
        self.assertRedirects(response, f"{self.base}2026-04/cerrar/", fetch_redirect_response=False)

    def test_open_month_detail_without_close_permission_goes_to_the_list(self) -> None:
        self.client.force_login(self.cw.viewer)
        response = self.client.get(f"{self.base}2026-04/")
        self.assertRedirects(response, self.base, fetch_redirect_response=False)

    def test_months_before_the_first_year_404_without_creating_anything(self) -> None:
        self.close_march()
        for slug in ("0001-01", "1999-12"):
            for suffix in ("", "items/", "excepciones/", "cerrar/", "reabrir/"):
                self.assertEqual(self.client.get(f"{self.base}{slug}/{suffix}").status_code, 404)
            self.assertEqual(self.client.post(f"{self.base}{slug}/cerrar/").status_code, 404)
            self.assertEqual(
                self.client.post(f"{self.base}{slug}/reabrir/", {"reason": "x"}).status_code, 404
            )
            self.assertEqual(
                self.client.get(f"{self.base}{slug}/cierre-{slug}.xlsx").status_code, 404
            )
        self.assertEqual(PeriodClose.objects.count(), 1)

    def test_a_snapshot_is_never_recomputed_on_read(self) -> None:
        self.close_march()
        before = PeriodSnapshot.objects.get().data
        self.cw.cost("1.00", date(2026, 4, 2))
        self.client.get(f"{self.base}2026-03/")
        self.client.get(self.base)
        self.assertEqual(PeriodSnapshot.objects.get().data, before)

    def test_the_month_list_shows_the_closed_month_and_the_evolution(self) -> None:
        self.close_march()
        response = self.client.get(self.base)
        self.assertContains(response, "Cerrado")
        self.assertContains(response, "v1")
        self.assertContains(response, "CPI y SPI")
        self.assertContains(response, "<polyline", html=False)
        self.assertContains(response, "serie.xlsx")
