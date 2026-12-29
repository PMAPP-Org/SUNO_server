"""Correspondencia C4a, spec 3, 5.5 y 6.9: "Mis pendientes", la lista, el Excel y la pestaña
"Seguimiento"."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile
from datetime import date
from typing import Any

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import AuditEvent, CorrespondenceSettings, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.core.tests.project_selector_support import without_topbar

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

BASE = "/plataforma/correspondencia/"
PENDING = BASE + "pendientes/"
LIST = PENDING + "todas/"
EXPORT = PENDING + "todas.xlsx"
SETTINGS = "/plataforma/configuracion/correspondencia/seguimiento/"  # ADR-0057


class OrgPagesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.client.force_login(self.w.admin)


@skip_without_db
class PendingPageTests(OrgPagesCase):
    def test_empty(self) -> None:
        page = self.client.get(PENDING)
        self.assertContains(page, "No tienes pendientes de correspondencia")
        self.assertContains(page, "20/03/2026")

    def test_sections_for_the_manager(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin, subject="A" * 130)
        comm(w, TODAY, subject="libre", project=w.other_project)
        comm(w, date(2026, 3, 17), assignee=w.contributor, subject="escalada")
        comm(w, date(2026, 2, 8), subject="antigua")
        page = self.client.get(PENDING)
        for text in ("Vencidas a tu cargo (1)", "Sin responsable (1)", "Escaladas (1)",
                     "Vencida hace 1 día hábil", "Vence hoy", "Debemos responder",
                     "Interventoría XYZ", w.other_project.name, str(w.contributor),
                     "1 vencida hace 30 o más días hábiles", "?seccion=antiguas"):  # fmt: skip
            self.assertContains(page, text)
        self.assertNotContains(page, "A" * 121)
        self.assertNotContains(page, "Vencen hoy a tu cargo")
        self.assertNotContains(page, "antigua</td>")

    def test_the_menu_opens_it(self) -> None:
        page = self.client.get(PENDING)
        self.assertContains(page, f'class="active" href="{PENDING}"')
        # «Seguimiento» vive en ⚙ Configuración (ADR-0057): el encabezado enlaza allí.
        self.assertContains(
            page, 'href="/plataforma/configuracion/correspondencia/">Configuración</a>'
        )

    def test_the_contributor_takes_one_and_comes_back(self) -> None:
        w = self.w
        item = comm(w, TODAY, subject="libre")
        self.client.force_login(w.contributor)
        self.assertContains(self.client.get(PENDING), "Tomarla")
        url = f"/plataforma/proyectos/{w.project.pk}/correspondencia/{item.pk}/responsable/"
        values = {"responsable": str(w.contributor.pk), "volver": "pendientes"}
        self.assertRedirects(self.client.post(url, values), PENDING)
        item.refresh_from_db()
        self.assertEqual(item.assignee_id, w.contributor.pk)
        page = self.client.get(PENDING)
        self.assertContains(page, "Vencen hoy a tu cargo (1)")
        self.assertNotContains(page, "Tomarla")
        # Solo se acepta ese destino (⚑D26).
        values["volver"] = "https://malo.example/"
        response = self.client.post(url, values)
        self.assertEqual(response["Location"], url.removesuffix("responsable/"))

    def test_the_viewer_has_no_actions(self) -> None:
        w = self.w
        comm(w, TODAY, subject="libre")
        comm(w, date(2026, 3, 17), assignee=w.contributor, subject="de otro")
        self.client.force_login(w.viewer)
        page = self.client.get(PENDING)
        self.assertContains(page, "No tienes pendientes")
        self.assertNotContains(page, "Seguimiento</a>")

    def test_without_the_section_is_404(self) -> None:
        self.client.force_login(make_user(self.w.org, username="sin", role=Role.VIEWER))
        for url in (PENDING, LIST, EXPORT, SETTINGS):
            self.assertEqual(self.client.get(url).status_code, 404)


@skip_without_db
class ListPageTests(OrgPagesCase):
    def test_filters_and_pages(self) -> None:
        w = self.w
        for number in range(51):
            comm(w, date(2026, 4, 8), subject=f"n{number}")
        mine = comm(w, TODAY, subject="la mía", assignee=w.admin, project=w.other_project)
        page = self.client.get(LIST)
        self.assertContains(page, "Página 1 de 2 · 52 pendientes")
        self.assertContains(page, "Vencida hace 30 o más días hábiles")
        page = self.client.get(LIST, {"responsable": "yo", "obra": str(w.other_project.pk)})
        self.assertEqual([row[0] for row in page.context["rows"]], [mine])
        self.assertContains(page, f"todas.xlsx?obra={w.other_project.pk}&amp;responsable=yo")

    def test_the_scope_hides_projects(self) -> None:
        w = self.w
        comm(w, TODAY, subject="oculta")
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        self.client.force_login(w.contributor)
        page = self.client.get(LIST, {"obra": str(w.project.pk), "estado": "todas"})
        self.assertNotContains(page, "oculta")
        # El selector de la barra sí la nombra (Proyectos en toda la organización, ADR-0056).
        self.assertNotIn(w.project.name, without_topbar(page))

    def sheet(self, **query: str) -> str:
        response = self.client.get(EXPORT, query)
        self.assertEqual(response.status_code, 200)
        self.assertIn("pendientes-correspondencia-2026-03-20.xlsx", response["Content-Disposition"])
        book = zipfile.ZipFile(io.BytesIO(response.content))
        return book.read("xl/worksheets/sheet1.xml").decode()

    def test_export(self) -> None:
        w = self.w
        comm(w, date(2026, 4, 20), subject="prorrogada", assignee=w.contributor,
             original_due_on=date(2026, 4, 8), extended_at="2026-03-18T15:00Z",
             extended_by=w.admin, extension_reason="Falta un concepto técnico.")  # fmt: skip
        comm(w, TODAY, subject="=HYPERLINK(1)")
        content = self.sheet(responsable=str(w.contributor.pk))
        for text in ("prorrogada", "2026-04-08", "2026-03-18", "Falta un concepto técnico.",
                     str(w.contributor), "responsable"):  # fmt: skip
            self.assertIn(text, content)
        self.assertNotIn("HYPERLINK", content)
        event = AuditEvent.objects.get(action="communication.exported")
        self.assertEqual(event.target, f"organization:{w.org.pk}")
        self.assertEqual((event.metadata["rows"], event.metadata["view"]), (1, "pendientes"))
        self.assertIn("&apos;=HYPERLINK(1)", self.sheet().replace("'", "&apos;"))

    def test_who_exports(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        self.assertNotContains(self.client.get(LIST), "todas.xlsx")
        self.assertEqual(self.client.get(EXPORT).status_code, 403)
        self.client.force_login(w.viewer)
        self.assertContains(self.client.get(LIST), "todas.xlsx")
        self.sheet()

    def test_too_many_rows(self) -> None:
        comm(self.w, TODAY)
        with mock.patch("suno.correspondence.followup_views.MAX_EXPORT_ROWS", 0):
            response = self.client.get(EXPORT, {"sentido": "IN"})
        self.assertRedirects(response, LIST + "?sentido=IN")


@skip_without_db
class SettingsPageTests(OrgPagesCase):
    def send(self, *values: int, **extra: Any) -> Any:
        names = ("lead_business_days", "escalate_after_business_days", "stale_after_business_days")
        return self.client.post(SETTINGS, dict(zip(names, values, strict=True)), **extra)

    def test_the_manager_changes_it(self) -> None:
        self.assertContains(self.client.get(SETTINGS), 'value="30"')
        self.assertRedirects(self.send(5, 10, 60), SETTINGS)
        found = CorrespondenceSettings.objects.get()
        self.assertEqual((found.lead_business_days, found.stale_after_business_days), (5, 60))
        self.assertContains(self.send(5, 30, 30), "debe ser mayor que el escalamiento")
        self.assertEqual(self.send(99, 3, 30).status_code, 200)
        found.refresh_from_db()
        self.assertEqual(found.stale_after_business_days, 60)

    def test_only_the_manager_of_the_whole_organization(self) -> None:
        w = self.w
        grant_correspondence(w, w.contributor, SectionRole.MANAGER,
                             scope=AccessScope.PROJECTS, projects=[w.project])  # fmt: skip
        for user in (w.contributor, w.viewer):
            self.client.force_login(user)
            self.assertEqual(self.client.get(SETTINGS).status_code, 403)
            self.assertEqual(self.send(5, 10, 60).status_code, 403)
            self.assertNotContains(self.client.get(PENDING), "Seguimiento</a>")
