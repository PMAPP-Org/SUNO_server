"""Vista de la organización: obras × meses y "Cerrar seleccionadas" (spec 3.2)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from dataclasses import replace
from datetime import date

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import PeriodClose, PeriodStatus, Project, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.core.tests.project_selector_support import without_topbar
from suno.costs.tests.factories import entry, grant_costs

from ..services import close_period
from .factories import MARCH, TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

URL = "/plataforma/cierres/"
APRIL = date(2026, 4, 1)


@skip_without_db
class OrgClosingTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        # Marzo es el primer mes de la obra: se cierra antes para que abril se pueda cerrar.
        close_period(self.cw.ctx(self.cw.world.supervisor), self.cw.project, MARCH)
        self.blocked = Project.objects.create(org=self.cw.world.org, name="Obra bloqueada",
                                              created_by=self.cw.world.admin)  # fmt: skip
        entry(replace(self.cw.world, project=self.blocked), day=date(2026, 4, 3),
              description="Pendiente")  # fmt: skip
        self.client.force_login(self.cw.world.supervisor)

    def _april(self, project: Project) -> PeriodClose | None:
        return PeriodClose.objects.filter(project=project, month=APRIL).first()

    def test_matrix_and_sidebar_link(self) -> None:
        response = self.client.get(URL + "?mes=2026-04")
        # La matriz de la organización activa Control de costos (ADR-0060).
        self.assertRegex(
            response.content.decode(),
            r'<a class="active" href="[^"]+"><svg[^>]*><use[^>]*></use></svg> Control de costos<',
        )
        self.assertNotContains(response, " Cierres</a>", html=False)
        self.assertContains(response, self.cw.project.name)
        self.assertContains(response, "Obra bloqueada")
        self.assertContains(response, "Pendiente")  # el bloqueante del mes elegido
        self.assertContains(response, "May-2025")  # 12 meses hasta abril
        self.assertContains(response, "Abr-2026")
        self.assertNotContains(response, "Jun-2026")
        # Solo la obra que pasa las validaciones lleva la casilla.
        self.assertContains(response, f'name="obras" value="{self.cw.project.pk}"')
        self.assertNotContains(response, f'name="obras" value="{self.blocked.pk}"')

    def test_month_in_the_future_falls_back_to_the_last_finished(self) -> None:
        response = self.client.get(URL + "?mes=2026-05")
        self.assertEqual(response.context["month"], APRIL)
        response = self.client.get(URL + "?mes=basura")
        self.assertEqual(response.context["month"], APRIL)
        response = self.client.get(URL + "?mes=2026-03")
        self.assertEqual(response.context["month"], MARCH)
        self.assertNotContains(response, "Mar-2026 ya está cerrado.")
        self.assertNotContains(response, f'name="obras" value="{self.cw.project.pk}"')

    def test_month_before_the_first_year_is_invalid(self) -> None:
        for bad in ("0001-01", "1999-12"):
            response = self.client.get(URL + f"?mes={bad}&hasta={bad}")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context["month"], APRIL)
            self.assertEqual(response.context["matrix"].months[-1], APRIL)

    def test_close_selected_closes_what_passes_and_explains_the_rest(self) -> None:
        response = self.client.post(
            URL + "cerrar/",
            {"mes": "2026-04", "obras": [str(self.cw.project.pk), str(self.blocked.pk)]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Resultado del cierre de Abr-2026")
        self.assertContains(response, "Cerrada (versión 1)")
        self.assertContains(response, "Borrador del libro: Pendiente")
        period = self._april(self.cw.project)
        self.assertIsNotNone(period)
        assert period is not None
        self.assertEqual(period.status, PeriodStatus.CLOSED)
        self.assertFalse(
            PeriodClose.objects.filter(project=self.blocked, status=PeriodStatus.CLOSED).exists()
        )
        # La obra recién cerrada ya no ofrece la casilla en la misma página.
        self.assertNotContains(response, f'name="obras" value="{self.cw.project.pk}"')

    def test_a_foreign_project_id_is_ignored(self) -> None:
        other = closing_world("Otra")
        response = self.client.post(
            URL + "cerrar/", {"mes": "2026-04", "obras": [str(other.project.pk), "no-uuid"]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._april(other.project))
        self.assertNotContains(response, "Resultado del cierre")

    def test_projects_scoped_user_sees_and_closes_only_its_projects(self) -> None:
        scoped = make_user(self.cw.world.org, username="revisora-obra", role=Role.VIEWER)
        grant_costs(
            self.cw.world,
            scoped,
            SectionRole.REVIEWER,
            scope=AccessScope.PROJECTS,
            projects=[self.blocked],
        )
        self.client.force_login(scoped)
        response = self.client.get(URL)
        self.assertContains(response, "Obra bloqueada")
        self.assertNotIn(self.cw.project.name, without_topbar(response))
        # IDOR: la obra de la misma organización que no lee se ignora al cerrar.
        response = self.client.post(
            URL + "cerrar/", {"mes": "2026-04", "obras": [str(self.cw.project.pk)]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self._april(self.cw.project))
        self.assertNotIn(self.cw.project.name, without_topbar(response))

    def test_without_costs_404_and_viewer_cannot_post(self) -> None:
        self.client.force_login(self.cw.world.agent)
        self.assertEqual(self.client.get(URL).status_code, 404)
        self.assertEqual(self.client.post(URL + "cerrar/", {"mes": "2026-04"}).status_code, 404)
        self.client.force_login(self.cw.viewer)
        response = self.client.get(URL)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.cw.project.name)
        self.assertNotContains(response, 'name="obras"')  # lee, pero no aprueba
        response = self.client.post(
            URL + "cerrar/", {"mes": "2026-04", "obras": [str(self.cw.project.pk)]}
        )
        self.assertContains(response, "No puedes cerrar esta obra.")
        self.assertIsNone(self._april(self.cw.project))

    def test_get_only_and_post_only(self) -> None:
        self.assertEqual(self.client.post(URL).status_code, 405)
        self.assertEqual(self.client.get(URL + "cerrar/").status_code, 405)


@skip_without_db
class OrgClosingInputTests(TestCase):
    """Ajustes de revisión: un mes inválido en "Cerrar seleccionadas" no cierra nada, y el
    selector del mes conserva `hasta`."""

    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        # Marzo cerrado: abril, el último mes terminado, pasa las validaciones.
        close_period(self.cw.ctx(self.cw.world.supervisor), self.cw.project, MARCH)
        self.client.force_login(self.cw.world.supervisor)

    def test_close_selected_rejects_an_invalid_month_without_closing(self) -> None:
        # Antes del ajuste, cualquiera de estos caía en silencio en abril y lo cerraba.
        for bad in ("basura", "", "2026-13", "2026-05", "2026-07", "1999-12", "0001-01"):
            with self.subTest(mes=bad):
                response = self.client.post(
                    URL + "cerrar/", {"mes": bad, "obras": [str(self.cw.project.pk)]}
                )
                self.assertEqual(response.status_code, 400)
                self.assertContains(response, "El mes no es válido.", status_code=400)
                self.assertNotContains(response, "Resultado del cierre", status_code=400)
        self.assertFalse(
            PeriodClose.objects.filter(project=self.cw.project).exclude(month=MARCH).exists()
        )
        response = self.client.post(
            URL + "cerrar/", {"mes": "2026-04", "obras": [str(self.cw.project.pk)]}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Cerrada (versión 1)")

    def test_the_month_selector_keeps_hasta_and_the_chosen_month(self) -> None:
        response = self.client.get(URL + "?mes=2025-01&hasta=2026-04")
        self.assertContains(response, '<input type="hidden" name="hasta" value="2026-04">')
        # "Cerrar seleccionadas" también vuelve a la misma tabla.
        self.assertContains(response, 'action="/plataforma/cierres/cerrar/?hasta=2026-04"')
        # Enero de 2025 queda fuera de los 12 meses hasta abril: igual se ofrece y se marca.
        self.assertNotIn(date(2025, 1, 1), response.context["matrix"].months)
        self.assertContains(response, '<option value="2025-01" selected>Ene-2025</option>')
        self.assertContains(response, '<option value="2026-04">Abr-2026</option>')
        # Sin `hasta` no hay campo oculto: la tabla sigue al último mes terminado.
        response = self.client.get(URL + "?mes=2025-01")
        self.assertNotContains(response, 'name="hasta"')
        self.assertContains(response, '<option value="2025-01" selected>Ene-2025</option>')
