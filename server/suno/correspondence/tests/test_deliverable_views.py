"""Correspondencia C4b, spec 3 y 4.7 y 4.10: las páginas de entregables de la obra, sus
permisos y su IDOR."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile
from datetime import date
from typing import Any

from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Deliverable, Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.followup import set_project_settings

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


@skip_without_db
class NewPageTests(PagesCase):
    def send(self, path: str = "nuevo/", **values: str) -> Any:
        data = {"title": "Informe de marzo", "counterpart": str(self.w.supervisor.pk),
                "due_on": "2026-04-06", "direction": "OUT", "assignee": ""}  # fmt: skip
        data.update(values)
        return self.client.post(self.root + path, data)

    def test_three_fields_and_the_defaults(self) -> None:
        w = self.w
        set_project_settings(w.ctx(), w.project, w.contributor.pk)
        item(w, date(2026, 4, 6), counterpart_entity=w.supplier)
        page = self.get("nuevo/")
        initial = page.context["form"].initial
        self.assertEqual(
            (initial["direction"], initial["assignee"], initial["counterpart"]),
            ("OUT", str(w.contributor.pk), str(w.supplier.pk)),
        )
        self.assertContains(page, "<summary>Más opciones</summary>")
        self.assertNotContains(page, '<details class="co-more" open>')
        response = self.send(nonce=initial["nonce"])
        found = Deliverable.objects.get(title="Informe de marzo")
        self.assertRedirects(response, self.root + f"{found.pk}/", fetch_redirect_response=False)
        self.assertContains(self.send(nonce=initial["nonce"]), "ya se creó")
        self.assertEqual(Deliverable.objects.filter(title="Informe de marzo").count(), 1)

    def test_from_an_oficio(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), subject="Remitir el cronograma ajustado",
                      assignee=w.admin)  # fmt: skip
        page = self.get("nuevo/", desde=str(oficio.pk))
        initial = page.context["form"].initial
        self.assertEqual(
            (initial["title"], initial["due_on"], initial["direction"], initial["assignee"]),
            ("Remitir el cronograma ajustado", date(2026, 3, 27), "OUT", str(w.admin.pk)),
        )
        self.assertContains(page, f'Pedido en <a href="/plataforma/proyectos/{w.project.pk}/')
        self.send(f"nuevo/?desde={oficio.pk}", title="Remitir el cronograma ajustado")
        found = Deliverable.objects.get()
        self.assertEqual((found.origin, found.source_communication_id), ("request", oficio.pk))

    def test_the_contributor_gets_a_responsible_it_can_choose(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), assignee=w.viewer)
        self.client.force_login(w.contributor)
        initial = self.get("nuevo/", desde=str(oficio.pk)).context["form"].initial
        self.assertEqual(initial["assignee"], "")  # Consulta no es elegible para él

    def test_bad_sources_and_the_viewer(self) -> None:
        w = self.w
        foreign = comm(w, TODAY, project=w.other_project)
        self.assertEqual(self.get("nuevo/", desde=str(foreign.pk)).status_code, 404)
        self.assertEqual(self.get("nuevo/", desde="no-es-un-id").status_code, 404)
        voided = comm(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
                      void_reason="Radicada dos veces.")  # fmt: skip
        response = self.get("nuevo/", desde=str(voided.pk))
        self.assertEqual(response.status_code, 302)
        self.client.force_login(w.viewer)
        self.assertEqual(self.get("nuevo/").status_code, 403)


@skip_without_db
class DetailPageTests(PagesCase):
    def task(self, **values: Any) -> Task:
        fields: dict[str, Any] = {
            "org": self.w.org, "project": self.w.project, "uid": 1, "outline_number": "1",
            "outline_level": 1, "sort_order": 1, "name": "Cimentación",
            "finish": date(2026, 4, 1), "baseline_finish": date(2026, 3, 25),
        }  # fmt: skip
        fields.update(values)
        return Task.objects.create(**fields)

    def test_what_it_shows_by_role(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6), baseline_due_on=date(2026, 4, 1), task=self.task(),
                     contract_reference="Cláusula 7.3")  # fmt: skip
        sent = letter(w, TODAY)
        url = f"{found.pk}/"
        page = self.get(url)
        for text in (found.code, "Cláusula 7.3", "Interventoría XYZ",
                     "+5 días desde la fecha inicial",
                     "Vence después del fin de la tarea (01/04/2026)",
                     "fin de línea base 25/03/2026",
                     "Ligar entrega</button>", f'<option value="{sent.filing_number}">',
                     "Reprogramar</button>", "Cerrar sin entrega</button>", "Anular</button>",
                     "Asignar</button>"):  # fmt: skip
            self.assertContains(page, text)
        self.client.force_login(w.contributor)
        page = self.get(url)
        self.assertContains(page, "Ligar entrega</button>")
        self.assertContains(page, "Tomarlo</button>")
        self.assertNotContains(page, "Reprogramar</button>")
        self.client.force_login(w.viewer)
        page = self.get(url)
        for text in ("Ligar entrega", "Tomarlo", "Reprogramar", "Editar</a>"):
            self.assertNotContains(page, text)

    def test_link_reschedule_take_and_close(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6))
        sent = letter(w, TODAY)
        self.client.post(self.root + f"{found.pk}/entregar/", {"filing_number": sent.filing_number})
        page = self.get(f"{found.pk}/")
        self.assertContains(page, "Entregado a tiempo")
        self.assertContains(page, "Entrega ligada")
        other = item(w, date(2026, 4, 6))
        self.client.post(self.root + f"{other.pk}/reprogramar/", {
            "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
            "shown_due": "2026-04-06",
        })  # fmt: skip
        other.refresh_from_db()
        self.assertEqual(other.due_on, date(2026, 4, 10))
        self.assertContains(self.get(f"{other.pk}/"), "del 06/04/2026 al 10/04/2026")
        self.client.post(self.root + f"{other.pk}/cerrar/",
                         {"cierre-reason": "La interventoría ya no lo pide."})  # fmt: skip
        self.assertContains(self.get(f"{other.pk}/"), "Cerrado sin entrega")
        self.client.force_login(w.contributor)
        third = item(w, date(2026, 4, 6))
        self.client.post(self.root + f"{third.pk}/responsable/", {"accion": "tomar"})
        third.refresh_from_db()
        self.assertEqual(third.assignee, w.contributor)
        response = self.client.post(self.root + f"{third.pk}/anular/",
                                    {"anulacion-reason": "Se creó dos veces."})  # fmt: skip
        self.assertEqual(response.status_code, 403)

    def test_a_stale_reschedule_says_so(self) -> None:
        found = item(self.w, date(2026, 4, 6))
        response = self.client.post(self.root + f"{found.pk}/reprogramar/", {
            "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
            "shown_due": "2026-04-01",
        }, follow=True)  # fmt: skip
        self.assertContains(response, "La fecha cambió mientras tanto")

    def test_idor(self) -> None:
        w = self.w
        elsewhere = item(w, date(2026, 4, 6), project=w.other_project)
        self.assertEqual(self.get(f"{elsewhere.pk}/").status_code, 404)
        self.assertEqual(
            self.client.post(self.root + f"{elsewhere.pk}/entregar/",
                             {"filing_number": letter(w, TODAY).filing_number}).status_code,
            404,
        )  # fmt: skip
        other = corr_world("Ajena")
        foreign = item(other, date(2026, 4, 6))
        self.assertEqual(self.get(f"{foreign.pk}/").status_code, 404)


@skip_without_db
class EditPageTests(PagesCase):
    def test_an_old_form_keeps_what_was_typed(self) -> None:
        found = item(self.w, date(2026, 4, 6))
        url = self.root + f"{found.pk}/editar/"
        initial = self.client.get(url).context["form"].initial
        Deliverable.objects.filter(pk=found.pk).update(title="Cambio de otra persona")
        response = self.client.post(url, {**initial, "contract_reference": "Cláusula 9"})
        self.assertContains(response, "alguien cambió qué hay que entregar")
        form = response.context["form"]
        self.assertEqual(form["title"].value(), "Cambio de otra persona")
        self.assertEqual(form["contract_reference"].value(), "Cláusula 9")
        self.assertEqual(self.client.post(url, form.data.dict()).status_code, 302)
        found.refresh_from_db()
        self.assertEqual((found.title, found.contract_reference),
                         ("Cambio de otra persona", "Cláusula 9"))  # fmt: skip


@skip_without_db
class ResponsibleReschedulesTests(PagesCase):
    """Decisión del usuario del 2026-12-26: el Colaborador responsable reprograma los suyos;
    los demás, no. Cerrar y anular siguen siendo del Gestor."""

    def move(self, found: Deliverable) -> Any:
        return self.client.post(self.root + f"{found.pk}/reprogramar/", {
            "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
            "shown_due": found.due_on.isoformat(),
        })  # fmt: skip

    def test_the_contributor_responsible(self) -> None:
        w = self.w
        mine = item(w, date(2026, 4, 6), assignee=w.contributor)
        theirs = item(w, date(2026, 4, 6), assignee=w.admin)
        self.client.force_login(w.contributor)
        page = self.get(f"{mine.pk}/")
        self.assertContains(page, "Reprogramar</button>")
        self.assertNotContains(page, "Cerrar sin entrega</button>")
        self.assertNotContains(page, "Anular</button>")
        self.assertEqual(self.move(mine).status_code, 302)
        mine.refresh_from_db()
        self.assertEqual((mine.due_on, mine.baseline_due_on), (date(2026, 4, 10), date(2026, 4, 6)))
        self.assertNotContains(self.get(f"{theirs.pk}/"), "Reprogramar</button>")
        self.assertEqual(self.move(theirs).status_code, 403)
        theirs.refresh_from_db()
        self.assertEqual(theirs.due_on, date(2026, 4, 6))

    def test_the_viewer_never(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6), assignee=w.viewer)
        self.client.force_login(w.viewer)
        self.assertNotContains(self.get(f"{found.pk}/"), "Reprogramar</button>")
        self.assertEqual(self.move(found).status_code, 403)
