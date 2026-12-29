"""Correspondencia C4a, spec 5.1 a 5.4 y 6.9: responsable, semáforo y prórroga en las pantallas
de la obra."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationType,
    ProjectCorrespondenceSettings,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files

from .factories import TODAY, corr_world, data, outbound, register
from .followup_factories import comm, revoke

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ProjectPagesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.admin)

    def post(self, path: str, **values: Any) -> Any:
        return self.client.post(self.root + path, values)


@skip_without_db
class DetailTests(ProjectPagesCase):
    def setUp(self) -> None:
        super().setUp()
        self.item = register(self.w)
        self.base = f"{self.item.pk}/"

    def page(self) -> Any:
        return self.client.get(self.root + self.base)

    def test_the_manager_assigns_and_sees_the_signal(self) -> None:
        w = self.w
        page = self.page()
        self.assertContains(page, "Sin responsable")
        self.assertContains(page, '<span class="co-state co-signal-ok">Vence el 08/04/2026</span>')
        response = self.post(self.base + "responsable/", responsable=str(w.contributor.pk))
        self.assertRedirects(response, self.root + self.base)
        page = self.page()
        self.assertContains(page, f'value="{w.contributor.pk}" selected')
        self.assertContains(page, f"De nadie a {w.contributor}")
        self.post(self.base + "responsable/", responsable="")
        self.item.refresh_from_db()
        self.assertIsNone(self.item.assignee_id)

    def test_someone_from_another_organization_is_refused(self) -> None:
        other = corr_world("Otra")
        response = self.client.post(
            self.root + self.base + "responsable/", {"responsable": str(other.admin.pk)},
            follow=True,
        )  # fmt: skip
        self.assertContains(response, "Elige a alguien activo")
        self.item.refresh_from_db()
        self.assertIsNone(self.item.assignee_id)

    def test_the_contributor_takes_and_releases(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        self.assertContains(self.page(), "Tomarla")
        self.assertNotContains(self.page(), "Prorrogar")
        self.post(self.base + "responsable/", responsable=str(w.contributor.pk))
        self.assertContains(self.page(), "Soltarla")
        self.assertNotContains(self.page(), "Tomarla")
        Communication.objects.filter(pk=self.item.pk).update(assignee=w.viewer)
        page = self.page()
        self.assertNotContains(page, "Tomarla")
        self.assertNotContains(page, "Soltarla")
        for path, values in (
            ("responsable/", {"responsable": str(w.contributor.pk)}),
            ("prorrogar/", {"new_due_on": "2026-04-20", "reason": "Un motivo suficiente."}),
        ):
            self.assertEqual(self.post(self.base + path, **values).status_code, 403)

    def test_the_viewer_only_reads(self) -> None:
        w = self.w
        Communication.objects.filter(pk=self.item.pk).update(assignee=w.contributor)
        self.client.force_login(w.viewer)
        page = self.page()
        self.assertContains(page, str(w.contributor))
        self.assertNotContains(page, "Seguimiento</h2>")
        response = self.post(self.base + "responsable/", responsable=str(w.viewer.pk))
        self.assertEqual(response.status_code, 403)

    def test_losing_access_reads_as_unassigned(self) -> None:
        Communication.objects.filter(pk=self.item.pk).update(assignee=self.w.contributor)
        revoke(self.w.contributor)
        self.assertContains(self.page(), "<dt>Responsable</dt><dd>Sin responsable</dd>", html=False)

    def test_other_projects_and_organizations_are_404(self) -> None:
        w, other = self.w, corr_world("Otra")
        foreign = register(other)
        elsewhere = register(w, project=w.other_project)
        for path in ("responsable/", "prorrogar/"):
            for item in (foreign, elsewhere):
                self.assertEqual(self.post(f"{item.pk}/{path}").status_code, 404)
            url = f"/plataforma/proyectos/{other.project.pk}/correspondencia/{foreign.pk}/{path}"
            self.assertEqual(self.client.post(url).status_code, 404)

    def test_extend_with_the_cap_in_sight(self) -> None:
        w = self.w
        petition = CommunicationType.objects.get(org=w.org, name="Derecho de petición")
        item = register(w, data(w, type_id=petition.pk, response_due_on=date(2026, 4, 15)))
        notice = register(w, outbound(w))
        page = self.client.get(f"{self.root}{item.pk}/")
        self.assertContains(page, "puede ir hasta el 07/05/2026")
        values = {"new_due_on": "2026-05-08", "reason": "Falta el concepto del diseñador."}
        response = self.client.post(f"{self.root}{item.pk}/prorrogar/", values, follow=True)
        self.assertContains(response, "La Ley 1755 permite prorrogar")
        values.update(new_due_on="2026-05-07", notice=notice.filing_number)
        page = self.client.post(f"{self.root}{item.pk}/prorrogar/", values, follow=True)
        self.assertContains(page, "Antes vencía el 15/04/2026")
        self.assertContains(page, "Falta el concepto del diseñador.")
        self.assertContains(page, f"/{notice.pk}/")
        self.assertContains(page, "Nueva fecha límite: 07/05/2026")
        # En el tope ya no se ofrece el formulario: el servicio lo rechazaría siempre.
        self.assertContains(page, "Ya no se puede prorrogar más")
        self.assertNotContains(page, "Prorrogar</button>")
        response = self.client.post(
            f"{self.root}{item.pk}/prorrogar/", {"new_due_on": "", "reason": ""}, follow=True
        )
        self.assertContains(response, "Escribe la nueva fecha límite y el motivo")

    def test_what_we_are_owed_is_not_extended(self) -> None:
        w = self.w
        owed = register(w, outbound(w, type_id=w.oficio.pk, requires_response=True,
                                    response_due_on=date(2026, 4, 8)))  # fmt: skip
        self.assertNotContains(self.client.get(f"{self.root}{owed.pk}/"), "Prorrogar")


@skip_without_db
class RegisterTests(ProjectPagesCase):
    def test_column_signal_and_filter(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 16), subject="la mía", assignee=w.admin)
        comm(w, TODAY, subject="la otra", assignee=w.contributor)
        comm(w, TODAY, subject="la libre")
        page = self.client.get(self.root)
        self.assertContains(page, "Vencida hace 4 días hábiles")
        self.assertContains(page, "Vence hoy")
        self.assertContains(page, '<th scope="col">Responsable</th>')
        for value, expected in (("yo", "la mía"), (w.contributor.pk, "la otra"),
                                ("sin", "la libre")):  # fmt: skip
            found = self.client.get(self.root, {"responsable": str(value)}).context["rows"]
            self.assertEqual([row[0].subject for row in found], [expected])
        self.assertEqual(
            len(self.client.get(self.root, {"responsable": "raro"}).context["rows"]), 3
        )


@skip_without_db
class FormTests(ProjectPagesCase):
    def default_is(self, user: Any) -> None:
        ProjectCorrespondenceSettings.objects.create(
            org=self.w.org, project=self.w.project, default_assignee=user, updated_by=self.w.admin
        )

    def values(self, **extra: Any) -> dict[str, Any]:
        w = self.w
        return {
            "type": str(w.oficio.pk), "subject": "Solicitud de información",
            "document_date": TODAY.isoformat(), "received_on": TODAY.isoformat(),
            "sender_entity": str(w.supervisor.pk), "requires_response": "on",
            "response_due_on": "2026-04-08", "shown_due": "2026-04-08", **extra,
        }  # fmt: skip

    def new(self, user: Any, **extra: Any) -> Any:
        token = files.sign_upload(self.w.ctx(user), self.w.project)
        self.client.force_login(user)
        return self.post(
            "nueva/",
            **self.values(accion="radicar", direction="IN", token=token, proposed_requires="1",
                          proposed_due="2026-04-08", **extra),
        )  # fmt: skip

    def test_the_default_assignee_is_proposed(self) -> None:
        w = self.w
        self.default_is(w.viewer)
        selected = f'value="{w.viewer.pk}" selected'
        self.assertContains(self.client.get(self.root + "nueva/?blanco=1"), selected)
        self.client.force_login(w.contributor)
        page = self.client.get(self.root + "nueva/?blanco=1")
        self.assertContains(page, selected)
        # El Colaborador ve el propuesto y a sí mismo, no al resto.
        self.assertContains(page, f'value="{w.contributor.pk}"')
        self.assertNotContains(page, f'value="{w.admin.pk}"')

    def test_register_with_and_without_an_assignee(self) -> None:
        w = self.w
        self.assertEqual(self.new(w.admin, assignee=str(w.contributor.pk)).status_code, 302)
        self.assertEqual(Communication.objects.get().assignee_id, w.contributor.pk)
        self.assertEqual(self.new(w.admin, assignee="").status_code, 302)
        self.assertEqual(Communication.objects.filter(assignee=None).count(), 1)
        # Fuera de su lista: el formulario vuelve con el error y no radica.
        self.assertEqual(self.new(w.contributor, assignee=str(w.viewer.pk)).status_code, 200)
        self.assertEqual(Communication.objects.count(), 2)

    def test_editing(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        path = f"{item.pk}/editar/"
        self.post(
            path, **self.values(assignee=str(w.contributor.pk), shown_assignee=str(w.viewer.pk))
        )
        item.refresh_from_db()
        self.assertEqual(item.assignee_id, w.contributor.pk)
        # De otra persona, al Colaborador le sale fijo y editar lo demás no lo toca.
        Communication.objects.filter(pk=item.pk).update(assignee=w.viewer)
        self.client.force_login(w.contributor)
        page = self.client.get(self.root + path)
        self.assertTrue(page.context["form"].fields["assignee"].disabled)
        self.post(
            path,
            **self.values(
                subject="Otro", assignee=str(w.contributor.pk), shown_assignee=str(w.viewer.pk)
            ),
        )
        item.refresh_from_db()
        self.assertEqual((item.subject, item.assignee_id), ("Otro", w.viewer.pk))

    def test_editing_does_not_clear_who_lost_access(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        revoke(w.viewer)
        self.post(f"{item.pk}/editar/", **self.values(subject="Otro", assignee=""))
        item.refresh_from_db()
        self.assertEqual((item.subject, item.assignee_id), ("Otro", w.viewer.pk))
        self.assertFalse(AuditEvent.objects.filter(action="communication.assigned").exists())


@skip_without_db
class ConfigurationTests(ProjectPagesCase):
    def test_default_assignee_of_the_project(self) -> None:
        w = self.w
        # ⚙ Configuración ▸ Del proyecto ▸ Correspondencia (ADR-0057).
        url = f"/plataforma/proyectos/{w.project.pk}/configuracion/correspondencia/"
        response = self.client.post(url, {"accion": "responsable",
                                          "responsable": str(w.contributor.pk)})  # fmt: skip
        self.assertRedirects(response, url)
        found = ProjectCorrespondenceSettings.objects.get()
        self.assertEqual(found.default_assignee_id, w.contributor.pk)
        page = self.client.get(url)
        self.assertContains(page, f'value="{w.contributor.pk}" selected')
        self.client.post(url, {"accion": "responsable", "responsable": "no-es-nadie"})
        found.refresh_from_db()
        self.assertEqual(found.default_assignee_id, w.contributor.pk)
        self.client.force_login(w.contributor)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_statutory_types(self) -> None:
        w = self.w
        base = "/plataforma/configuracion/correspondencia/tipos/"
        self.assertContains(self.client.get(base), "Ley 1755")
        self.client.post(
            base + "nuevo/",
            {"name": "Tutela", "requires_response": "on", "response_days": "10",
             "response_day_kind": "business", "statutory_petition": "on"},
        )  # fmt: skip
        found = CommunicationType.objects.get(org=w.org, name="Tutela")
        self.assertTrue(found.statutory_petition)
        self.assertContains(self.client.get(f"{base}{found.pk}/editar/"), "checked")
        self.client.post(
            f"{base}{found.pk}/editar/",
            {"name": "Tutela", "requires_response": "on", "response_days": "10",
             "response_day_kind": "business", "is_active": "on"},
        )  # fmt: skip
        found.refresh_from_db()
        self.assertFalse(found.statutory_petition)
        event = AuditEvent.objects.get(action="communication_type.updated")
        self.assertEqual(
            (event.metadata["before"]["statutory"], event.metadata["after"]["statutory"]),
            (True, False),
        )
