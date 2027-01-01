"""Páginas /plataforma/proyectos/: acceso por rol y contenido."""

from __future__ import annotations

import unittest
from io import StringIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.authn.tests.factories import make_org, make_user
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AppUser,
    AuditEvent,
    Membership,
    Project,
    Role,
    ScheduleImport,
    Task,
    TaskResponsible,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.projects.importer import apply_import, stage_import

from .samples import project_xml, task_xml, v1, v2

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

BASE = "/plataforma/proyectos/"


class ViewTestCase(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Constructora")
        self.admin = make_user(self.org, username="admin", role=Role.ADMIN)
        self.supervisor = make_user(self.org, username="super", role=Role.SUPERVISOR)
        self.agent = make_user(self.org, username="agente", role=Role.FIELD_AGENT)
        self.viewer = make_user(self.org, username="obs", role=Role.VIEWER)
        self.project = Project.objects.create(
            org=self.org, name="Obra Norte", created_by=self.admin
        )

    def as_user(self, user: AppUser) -> None:
        self.client.force_login(user)

    def import_v1(self) -> None:
        ctx = resolve_request_context(Principal(user_id=self.admin.pk, org_id=self.org.pk))
        apply_import(ctx, stage_import(ctx, self.project, file_name="v1.xml", data=v1()).pk)
        self.project.refresh_from_db()


@skip_without_db
class ProjectListTests(ViewTestCase):
    def test_requires_login(self) -> None:
        response = self.client.get(BASE)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/plataforma/ingresar/", response["Location"])

    def test_admin_sees_projects_and_create_form(self) -> None:
        self.as_user(self.admin)
        response = self.client.get(BASE)
        self.assertContains(response, "Obra Norte")
        self.assertContains(response, 'name="name"')

    def test_viewer_sees_projects_without_create_form(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(BASE)
        self.assertContains(response, "Obra Norte")
        self.assertNotContains(response, 'name="name"')

    def test_agent_without_tasks_sees_empty_list(self) -> None:
        self.as_user(self.agent)
        self.assertNotContains(self.client.get(BASE), "Obra Norte")

    def test_admin_creates_project(self) -> None:
        self.as_user(self.admin)
        response = self.client.post(BASE, {"name": "Obra Sur", "code": "OS-1", "description": ""})
        project = Project.objects.get(name="Obra Sur")
        self.assertRedirects(response, f"{BASE}{project.pk}/")
        self.assertEqual(project.org_id, self.org.pk)

    def test_duplicate_name_shows_error(self) -> None:
        self.as_user(self.admin)
        response = self.client.post(BASE, {"name": "Obra Norte", "code": "", "description": ""})
        self.assertContains(response, "Ya existe un proyecto con ese nombre")

    def test_supervisor_cannot_create(self) -> None:
        self.as_user(self.supervisor)
        response = self.client.post(BASE, {"name": "X", "code": "", "description": ""})
        self.assertEqual(response.status_code, 403)

    def test_list_shows_progress_once_imported(self) -> None:
        self.import_v1()
        self.as_user(self.admin)
        response = self.client.get(BASE)
        self.assertContains(response, "83,3")  # % programado del proyecto


@skip_without_db
class SchedulePageTests(ViewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.import_v1()
        self.url = f"{BASE}{self.project.pk}/"

    def test_summary_rows_have_toggle_and_parent_links(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertContains(response, "data-toggle", count=2)  # etapas 1 y 2
        self.assertContains(response, "data-parent=", count=4)
        self.assertContains(response, 'aria-label="hito"')

    def test_wide_table_scrolls_in_its_box_with_frozen_columns(self) -> None:
        # ADR-0064: scroll propio (.pj-scroll) y EDT + Tarea fijas (pj-freeze-2).
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertContains(response, '<div class="pj-scroll">')
        self.assertContains(response, 'class="pj-table pj-schedule pj-freeze-2"')

    def test_filter_ids_are_normalised(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(self.url, {"etapa": "no-es-uuid"})
        self.assertEqual(response.context["filters"]["etapa"], "")

    def test_shows_wbs_with_both_progress_columns(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertContains(response, "Descapote")
        self.assertContains(response, "% SUNO")
        self.assertContains(response, "% Project")
        self.assertContains(response, "Cuadrilla A")
        self.assertContains(response, 'class="pj-badge"', count=3)  # 3 tareas críticas

    def test_filters_by_critical(self) -> None:
        self.as_user(self.admin)
        response = self.client.get(self.url, {"criticas": "1"})
        self.assertNotContains(response, "Localización")
        self.assertContains(response, "Descapote")

    def test_cut_date_parameter(self) -> None:
        self.as_user(self.admin)
        response = self.client.get(self.url, {"corte": "2026-03-06"})
        self.assertContains(response, 'value="2026-03-06"')

    def test_bad_cut_date_falls_back_to_status_date(self) -> None:
        self.as_user(self.admin)
        response = self.client.get(self.url, {"corte": "ayer"})
        self.assertContains(response, 'value="2026-03-20"')

    def test_foreign_or_invisible_project_is_404(self) -> None:
        self.as_user(self.agent)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        other = make_org("Otra")
        outsider = make_user(other, username="otro", role=Role.ADMIN)
        self.as_user(outsider)
        self.assertEqual(self.client.get(self.url).status_code, 404)


@skip_without_db
class TaskPageTests(ViewTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.import_v1()
        self.task = self.project.tasks.get(uid=3)
        self.url = f"{BASE}{self.project.pk}/tareas/{self.task.pk}/"

    def test_shows_task_data(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertContains(response, "Descapote")
        self.assertContains(response, "Cuadrilla A")
        self.assertNotContains(response, 'name="user"')  # el observador no asigna

    def test_supervisor_assigns_and_removes_responsible(self) -> None:
        self.as_user(self.supervisor)
        response = self.client.post(self.url, {"action": "add", "user": str(self.agent.pk)})
        self.assertRedirects(response, self.url)
        self.assertTrue(TaskResponsible.objects.filter(task=self.task, user=self.agent).exists())
        self.assertTrue(AuditEvent.objects.filter(action="projects.responsible_assigned").exists())
        self.client.post(self.url, {"action": "remove", "user": str(self.agent.pk)})
        self.assertFalse(TaskResponsible.objects.filter(task=self.task).exists())

    def test_cannot_assign_user_from_another_org(self) -> None:
        other = make_org("Otra")
        outsider = make_user(other, username="otro")
        self.as_user(self.admin)
        response = self.client.post(self.url, {"action": "add", "user": str(outsider.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(TaskResponsible.objects.exists())

    def test_viewer_cannot_assign(self) -> None:
        self.as_user(self.viewer)
        response = self.client.post(self.url, {"action": "add", "user": str(self.agent.pk)})
        self.assertEqual(response.status_code, 403)

    def test_can_remove_responsible_whose_membership_was_deleted(self) -> None:
        TaskResponsible.objects.create(
            org=self.org, task=self.task, user=self.agent, assigned_by=self.admin
        )
        Membership.objects.filter(user=self.agent).delete()
        self.as_user(self.supervisor)
        self.client.post(self.url, {"action": "remove", "user": str(self.agent.pk)})
        self.assertFalse(TaskResponsible.objects.filter(task=self.task).exists())

    def test_retired_task_is_read_only(self) -> None:
        stale = ScheduleImport.objects.get(project=self.project, number=1)
        self.task.retired_in = stale
        self.task.save()
        TaskResponsible.objects.create(
            org=self.org, task=self.task, user=self.viewer, assigned_by=self.admin
        )
        self.as_user(self.supervisor)
        page = self.client.get(self.url)
        self.assertContains(page, "Tarea retirada en la versión v1")
        self.assertNotContains(page, 'value="add"')
        response = self.client.post(self.url, {"action": "add", "user": str(self.agent.pk)})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "La tarea está retirada")
        self.assertFalse(TaskResponsible.objects.filter(user=self.agent).exists())
        self.client.post(self.url, {"action": "remove", "user": str(self.viewer.pk)})
        self.assertFalse(TaskResponsible.objects.filter(task=self.task).exists())

    def test_task_of_other_project_is_404(self) -> None:
        other = Project.objects.create(org=self.org, name="Otra obra", created_by=self.admin)
        self.as_user(self.admin)
        url = f"{BASE}{other.pk}/tareas/{self.task.pk}/"
        self.assertEqual(self.client.get(url).status_code, 404)


@skip_without_db
class ImportPagesTests(ViewTestCase):
    def upload(self, data: bytes, name: str = "obra.xml"):
        return self.client.post(
            f"{BASE}{self.project.pk}/importar/",
            {"file": SimpleUploadedFile(name, data, content_type="text/xml")},
        )

    def test_upload_shows_preview_then_confirm_applies(self) -> None:
        self.as_user(self.admin)
        response = self.upload(v1())
        staged = ScheduleImport.objects.get(project=self.project)
        preview_url = f"{BASE}{self.project.pk}/importar/{staged.pk}/"
        self.assertRedirects(response, preview_url)
        preview = self.client.get(preview_url)
        self.assertContains(preview, "6 nuevas")
        response = self.client.post(preview_url, {"action": "confirm"})
        self.assertRedirects(response, f"{BASE}{self.project.pk}/")
        self.assertEqual(self.project.tasks.count(), 6)
        self.assertTrue(AuditEvent.objects.filter(action="projects.schedule_imported").exists())

    def test_discard(self) -> None:
        self.as_user(self.admin)
        self.upload(v1())
        staged = ScheduleImport.objects.get(project=self.project)
        self.client.post(f"{BASE}{self.project.pk}/importar/{staged.pk}/", {"action": "discard"})
        staged.refresh_from_db()
        self.assertEqual(staged.status, "discarded")
        self.assertEqual(self.project.tasks.count(), 0)

    def test_invalid_file_shows_error(self) -> None:
        self.as_user(self.admin)
        response = self.upload(b"<html/>")
        self.assertContains(response, "MSPDI")
        self.assertFalse(ScheduleImport.objects.exists())

    def test_supervisor_cannot_import(self) -> None:
        self.as_user(self.supervisor)
        self.assertEqual(self.client.get(f"{BASE}{self.project.pk}/importar/").status_code, 403)
        self.assertEqual(self.upload(v1()).status_code, 403)

    def test_history_lists_applied_imports_and_supervisor_downloads_xml(self) -> None:
        self.import_v1()
        self.as_user(self.supervisor)
        response = self.client.get(f"{BASE}{self.project.pk}/historial/")
        self.assertContains(response, "v1.xml")
        self.assertContains(response, "/xml")
        imp = ScheduleImport.objects.get(project=self.project)
        download = self.client.get(f"{BASE}{self.project.pk}/historial/{imp.pk}/xml")
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, v1())
        self.assertIn("attachment", download["Content-Disposition"])
        event = AuditEvent.objects.get(action="projects.schedule_source_downloaded")
        self.assertEqual(event.metadata, {"version": 1})

    def test_viewer_sees_history_but_cannot_download_xml(self) -> None:
        self.import_v1()
        self.as_user(self.viewer)
        response = self.client.get(f"{BASE}{self.project.pk}/historial/")
        self.assertContains(response, "v1.xml")
        self.assertNotContains(response, "/xml")
        imp = ScheduleImport.objects.get(project=self.project)
        download = self.client.get(f"{BASE}{self.project.pk}/historial/{imp.pk}/xml")
        self.assertEqual(download.status_code, 403)
        self.assertFalse(AuditEvent.objects.filter(action="projects.schedule_source_downloaded"))


@skip_without_db
class GanttPageTests(ViewTestCase):
    def test_embeds_rows_links_and_cut(self) -> None:
        self.import_v1()
        self.as_user(self.viewer)
        response = self.client.get(f"{BASE}{self.project.pk}/gantt/")
        self.assertContains(response, 'id="gantt-data"')
        payload = response.context["gantt_data"]
        self.assertEqual(payload["cut"], "2026-03-20")
        self.assertEqual(len(payload["rows"]), 6)
        columns = next(r for r in payload["rows"] if r["name"] == "Columnas")
        self.assertEqual(
            (columns["start"], columns["finish"], columns["bstart"], columns["bfinish"]),
            ("2026-03-18", "2026-03-30", "2026-03-16", "2026-03-26"),
        )
        self.assertTrue(columns["critical"])
        self.assertEqual(len(payload["links"]), 3)

    def test_two_panes_and_button_to_the_cut(self) -> None:
        # ADR-0064: nombres en HTML a la izquierda, diagrama a la derecha, botón al corte.
        self.import_v1()
        self.as_user(self.viewer)
        response = self.client.get(f"{BASE}{self.project.pk}/gantt/")
        self.assertContains(response, "Ir a la fecha de corte")
        self.assertContains(response, 'class="button secondary" type="button" data-gantt-cut')
        self.assertContains(response, 'class="pj-gantt-names" data-gantt-names')
        self.assertContains(response, 'class="pj-gantt-chart" data-gantt-chart')
        self.assertContains(response, 'role="separator" aria-orientation="vertical"')
        self.assertContains(response, "suno/js/gantt.js?v=20261231-tablas")

    def test_without_schedule_there_is_a_message_instead_of_the_chart(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(f"{BASE}{self.project.pk}/gantt/")
        self.assertContains(response, "Todavía no hay cronograma importado.")
        self.assertNotContains(response, "data-gantt-names")
        self.assertNotContains(response, "Ir a la fecha de corte")

    def test_gantt_script_is_served(self) -> None:
        from django.contrib.staticfiles import finders

        path = finders.find("suno/js/gantt.js")
        self.assertIsNotNone(path)
        with open(str(path), encoding="utf-8") as handle:
            script = handle.read()
        for needle in ("data-gantt-names", "data-gantt-cut", "aria-valuenow", "ArrowRight"):
            with self.subTest(needle=needle):
                self.assertIn(needle, script)

    def test_scale_is_restored_from_querystring(self) -> None:
        self.import_v1()
        self.as_user(self.viewer)
        url = f"{BASE}{self.project.pk}/gantt/"
        self.assertContains(self.client.get(url + "?escala=36"), 'value="36" selected')
        self.assertContains(self.client.get(url + "?escala=999"), 'value="18" selected')
        self.assertContains(self.client.get(url), 'name="escala"')

    def test_header_shows_schedule_cut(self) -> None:
        self.import_v1()
        self.as_user(self.viewer)
        response = self.client.get(f"{BASE}{self.project.pk}/gantt/?corte=2026-04-01")
        self.assertContains(response, "01/04/2026")

    def test_payload_escapes_markup(self) -> None:
        self.import_v1()
        task = Task.objects.filter(project=self.project).first()
        assert task is not None
        task.name = "</script><b>&"
        task.save()
        self.as_user(self.viewer)
        response = self.client.get(f"{BASE}{self.project.pk}/gantt/")
        self.assertNotContains(response, "</script><b>")


@skip_without_db
class ExportTests(ViewTestCase):
    def test_supervisor_exports_xlsx_and_it_is_audited(self) -> None:
        import io
        import zipfile

        self.import_v1()
        self.as_user(self.supervisor)
        response = self.client.get(f"{BASE}{self.project.pk}/exportar.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertIn("spreadsheetml", response["Content-Type"])
        with zipfile.ZipFile(io.BytesIO(response.content)) as book:
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("Descapote", sheet)
        self.assertIn("pct_suno", sheet)
        self.assertIn("2026-03-18", sheet)
        self.assertTrue(AuditEvent.objects.filter(action="projects.schedule_exported").exists())
        self.assertEqual(
            response["Content-Disposition"],
            'attachment; filename="proyecto-cronograma-2026-03-20.xlsx"',
        )

    def test_viewer_cannot_export(self) -> None:
        self.import_v1()
        self.as_user(self.viewer)
        self.assertEqual(self.client.get(f"{BASE}{self.project.pk}/exportar.xlsx").status_code, 403)
        self.assertNotContains(self.client.get(f"{BASE}{self.project.pk}/"), "Exportar cronograma")

    def test_export_is_a_button_of_the_tab_row_with_the_cut(self) -> None:
        # ADR-0060 lo dejó para la entrega 3: sale del formulario de filtros (ADR-0061).
        self.import_v1()
        self.as_user(self.supervisor)
        url = f"{BASE}{self.project.pk}/"
        html = self.client.get(url + "?corte=2026-03-10").content.decode()
        actions = html[html.index('class="module-actions"') :]
        self.assertIn(
            f'<a class="button secondary" href="{url}exportar.xlsx?corte=2026-03-10">'
            "Exportar cronograma completo (Excel)</a>",
            actions[: actions.index("</div>")],
        )
        form = html[html.index('class="pj-filters"') : html.index("</form>")]
        self.assertNotIn("Exportar", form)
        # Las tarjetas de avance salen del parcial común (D3).
        self.assertIn("<span>% programado</span>", html)
        self.assertIn('aria-label="Avance del proyecto"', html)
        # Gantt e Historial no pintan el botón: es de la tabla de actividades.
        self.assertNotContains(self.client.get(url + "gantt/"), "Exportar cronograma")


@skip_without_db
class ProgressCurvePageTests(ViewTestCase):
    """Curva de avance (D6, ADR-0062): el mismo acceso que el cronograma, sus tarjetas, la curva
    y su tabla, un punto real por versión y los avisos de datos."""

    def setUp(self) -> None:
        super().setUp()
        self.url = f"{BASE}{self.project.pk}/curva-de-avance/"
        self.ctx = resolve_request_context(Principal(user_id=self.admin.pk, org_id=self.org.pk))

    def apply(self, data: bytes, name: str = "v.xml") -> ScheduleImport:
        imp = apply_import(
            self.ctx, stage_import(self.ctx, self.project, file_name=name, data=data).pk
        )
        self.project.refresh_from_db()
        return imp

    def test_applying_saves_the_progress_of_the_version(self) -> None:
        imp = self.apply(v1())
        imp.refresh_from_db()
        self.assertEqual(imp.summary["progress"], {"pct": 41.67, "source": "physical"})

    def test_cards_curve_and_table(self) -> None:
        self.apply(v1())
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        page = response.content.decode()
        self.assertIn('aria-current="page">Curva de avance</a>', page)
        self.assertIn("summary-cards", page)
        self.assertIn("83,3\u00a0%", page)  # programado al 20/03, como Actividades
        self.assertIn("41,7\u00a0%", page)  # físico ponderado: (5·100 + 5·50 + 8·0) / 18
        self.assertIn("\u221241,7\u00a0pp", page)
        self.assertIn("atrás del programado", page)  # la marca ⚠ de la diferencia
        self.assertIn('<polyline class="ctl-pv"', page)
        self.assertIn('<polyline class="ctl-ev"', page)
        self.assertIn('class="pc-dot"', page)
        self.assertIn('<details class="ctl-table">', page)
        self.assertIn("% físico del Project", page)
        self.assertIn("<td>v1</td>", page)
        self.assertEqual(response.context["kind"], "semana")  # obra de un mes: por semanas

    def test_one_real_point_per_version(self) -> None:
        self.apply(v1())
        self.apply(v2())
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        points = response.context["curve"].points
        self.assertEqual(
            [(p.number, p.day.isoformat(), round(p.pct, 2)) for p in points],
            [(1, "2026-03-20", 41.67), (2, "2026-03-27", round(1090 / 19, 2))],
        )
        self.assertNotContains(response, "no tienen su avance guardado")

    def test_versions_without_saved_progress_are_noticed(self) -> None:
        old = self.apply(v1())
        old.summary.pop("progress")
        old.save(update_fields=["summary"])
        self.apply(v2())
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertEqual([p.number for p in response.context["curve"].points], [2])
        self.assertContains(response, "1 versión(es) del cronograma no tienen su avance guardado")

    def test_without_baseline_uses_current_dates_and_says_so(self) -> None:
        self.apply(
            project_xml(
                [
                    task_xml(1, "Única", "1", start="2026-03-02", finish="2026-03-13", pct=50),
                ]
            )
        )
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertContains(response, "El cronograma no tiene línea base")
        self.assertContains(response, "según fechas actuales (sin línea base)")
        self.assertContains(response, "Programado (fechas actuales)")
        self.assertContains(response, "% completado del Project")

    def test_undated_tasks_are_noticed(self) -> None:
        self.apply(
            project_xml(
                [
                    task_xml(1, "Con fechas", "1", baseline=("2026-03-02", "2026-03-06", 40)),
                    task_xml(2, "Sin fechas", "2"),
                ]
            )
        )
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertContains(response, "Tareas sin fechas (1): no suman a la curva")
        self.assertContains(response, "2 Sin fechas")

    def test_period_choice(self) -> None:
        self.apply(v1())
        self.as_user(self.viewer)
        response = self.client.get(self.url, {"periodo": "mes"})
        self.assertEqual(response.context["kind"], "mes")
        self.assertContains(response, '<option value="mes" selected>')
        response = self.client.get(self.url, {"periodo": "año"})
        self.assertEqual(response.context["kind"], "semana")

    def test_project_without_schedule(self) -> None:
        self.as_user(self.viewer)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "El proyecto no tiene cronograma")
        self.assertNotContains(response, "<polyline")

    def test_same_access_as_the_schedule(self) -> None:
        self.apply(v1())
        self.as_user(self.agent)  # sin tareas a cargo: no ve la obra
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.get(f"{BASE}{self.project.pk}/").status_code, 404)
        other = make_org("Otra")
        outsider = make_user(other, username="otro", role=Role.ADMIN)
        self.as_user(outsider)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("Obra Norte", response.content.decode())
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)

    def test_queries_do_not_grow_with_versions(self) -> None:
        self.apply(v1())
        self.as_user(self.viewer)
        self.client.get(self.url)  # calienta la sesión
        with CaptureQueriesContext(connection) as one:
            self.client.get(self.url)
        self.apply(v2())
        with CaptureQueriesContext(connection) as two:
            self.client.get(self.url)
        self.assertEqual(len(one), len(two))

    def test_backfill_command_saves_old_versions_from_their_xml(self) -> None:
        old = self.apply(v1())
        old.summary.pop("progress")
        old.save(update_fields=["summary"])
        out = StringIO()
        call_command("backfill_schedule_progress", stdout=out)
        old.refresh_from_db()
        self.assertEqual(old.summary["progress"], {"pct": 41.67, "source": "physical"})
        self.assertIn("Versiones con avance guardado: 1", out.getvalue())
        call_command("backfill_schedule_progress", stdout=out)  # idempotente
        self.assertIn("Versiones con avance guardado: 0", out.getvalue())
