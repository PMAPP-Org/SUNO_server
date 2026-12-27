"""Regresiones de la revisión de código de C4a (una clase por hallazgo)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date, timedelta
from typing import Any

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import AppUser, Communication, CommunicationType, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deadlines import latest_due
from suno.correspondence.followup import assign, extend, extension_cap
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import TODAY, corr_world, data, grant_correspondence, register
from .followup_factories import comm, revoke
from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml
from .test_followup_ingest import prepare

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PENDING = "/plataforma/correspondencia/pendientes/"
REASON = "Falta el concepto del diseñador."


class ReviewCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.admin)

    def opened(self, item: Communication) -> dict[str, Any]:
        """Lo que manda el navegador si se guarda el formulario de edición tal como se abrió."""
        form = self.client.get(f"{self.root}{item.pk}/editar/").context["form"]
        values: dict[str, Any] = {}
        for bound in form:
            value = bound.value()
            if bound.field.disabled or value in (None, "", False, []):
                continue
            values[bound.html_name] = value.isoformat() if isinstance(value, date) else value
        return values

    def edit(self, item: Communication, values: dict[str, Any], **extra: Any) -> Any:
        response = self.client.post(
            f"{self.root}{item.pk}/editar/", {"assignee": "", **values, **extra}
        )
        item.refresh_from_db()
        return response


@skip_without_db
class StaleEditTests(ReviewCase):
    """I1: un formulario viejo no deshace una prórroga ni cambia el responsable sin avisar."""

    def test_an_old_form_does_not_undo_an_extension(self) -> None:
        w, item = self.w, register(self.w)
        old = self.opened(item)
        extend(w.ctx(), w.project, item.pk, date(2026, 4, 30), REASON)
        page = self.edit(item, old, subject="Asunto corregido")
        self.assertContains(page, "La fecha límite cambió mientras editabas: revísala.")
        self.assertContains(page, "30/04/2026")
        self.assertEqual((item.subject, item.response_due_on),
                         ("Solicitud de información", date(2026, 4, 30)))  # fmt: skip
        # No pierde lo escrito, muestra la fecha actual y volver a guardar funciona.
        form = page.context["form"]
        self.assertEqual(form["subject"].value(), "Asunto corregido")
        self.assertEqual(str(form["response_due_on"].value()), "2026-04-30")
        again = {b.html_name: b.value() for b in form if b.value() not in (None, "", False, [])}
        self.assertEqual(self.edit(item, again).status_code, 302)
        self.assertEqual((item.subject, item.response_due_on),
                         ("Asunto corregido", date(2026, 4, 30)))  # fmt: skip

    def test_the_date_the_user_typed_is_kept(self) -> None:
        w, item = self.w, register(self.w)
        old = self.opened(item)
        extend(w.ctx(), w.project, item.pk, date(2026, 4, 30), REASON)
        page = self.edit(item, old, response_due_on="2026-04-10")
        self.assertContains(page, "Ahora es el 30/04/2026.")
        self.assertEqual(str(page.context["form"]["response_due_on"].value()), "2026-04-10")
        self.assertEqual(item.response_due_on, date(2026, 4, 30))

    def test_an_old_form_does_not_change_the_assignee(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        old = self.opened(item)
        assign(w.ctx(), w.project, item.pk, w.contributor.pk)
        page = self.edit(item, old, subject="Otro")
        self.assertContains(page, "El responsable cambió mientras editabas: revísalo.")
        self.assertContains(page, f"Ahora es {w.contributor}.")
        self.assertEqual(page.context["form"]["assignee"].value(), str(w.contributor.pk))
        self.assertEqual((item.subject, item.assignee_id),
                         ("Solicitud de información", w.contributor.pk))  # fmt: skip

    def test_someone_took_it_while_the_contributor_assigned_it_to_himself(self) -> None:
        w, item = self.w, register(self.w)
        self.client.force_login(w.contributor)
        old = self.opened(item)
        assign(w.ctx(), w.project, item.pk, w.viewer.pk)
        page = self.edit(item, old, assignee=str(w.contributor.pk))
        self.assertContains(page, f"Ahora es {w.viewer}.")
        self.assertEqual(item.assignee_id, w.viewer.pk)

    def test_losing_the_assignee_access_is_not_a_form_error(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        old = self.opened(item)
        AppUser.objects.filter(pk=w.viewer.pk).update(is_active=False)
        page = self.edit(item, old, subject="Otro")
        self.assertContains(page, "Ahora no tiene responsable.")
        self.assertEqual(page.context["form"].errors, {})
        self.assertEqual(item.assignee_id, w.viewer.pk)

    def test_the_hidden_values_give_no_permission(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        self.client.force_login(w.contributor)
        forged = self.opened(item)
        forged["shown_assignee"] = str(w.viewer.pk)
        self.edit(item, forged, assignee=str(w.contributor.pk))
        self.assertEqual(item.assignee_id, w.viewer.pk)
        self.edit(item, forged, shown_assignee="no-es-un-id", shown_due="ayer")
        self.assertEqual(item.assignee_id, w.viewer.pk)


@skip_without_db
class FarDueDateTests(ReviewCase):
    """I2: una fecha límite lejana no da 500, y hay un máximo de 10 años tras el recibo."""

    def far(self, year: int) -> Communication:
        petition = CommunicationType.objects.get(org=self.w.org, name="Derecho de petición")
        CommunicationType.objects.filter(pk=petition.pk).update(response_days=None)
        return comm(self.w, date(year, 1, 1), type=petition, received_on=TODAY, document_date=TODAY)

    def test_a_stored_far_date_opens_and_can_be_corrected(self) -> None:
        w = self.w
        for year in (6100, 9999):
            with self.subTest(year=year):
                item = self.far(year)
                self.assertEqual(extension_cap(w.ctx(), w.project, item), date.max)
                self.assertEqual(self.client.get(f"{self.root}{item.pk}/").status_code, 200)
                response = self.client.post(
                    f"{self.root}{item.pk}/prorrogar/",
                    {"new_due_on": "9999-12-30", "reason": REASON},
                )
                self.assertEqual(response.status_code, 302)
                values = self.opened(item)
                page = self.edit(item, values, response_due_on=f"{year}-02-01")
                self.assertContains(page, "no puede pasar del 20/03/2036")
                self.edit(item, values, response_due_on="2026-04-30")
                self.assertEqual(item.response_due_on, date(2026, 4, 30))

    def test_the_limit_when_filing_editing_and_extending(self) -> None:
        w = self.w
        limit = date(2036, 3, 20)
        self.assertEqual(register(w, data(w, response_due_on=limit)).response_due_on, limit)
        over = limit + timedelta(days=1)
        with self.assertRaisesRegex(CorrespondenceRejected, "no puede pasar del 20/03/2036"):
            register(w, data(w, response_due_on=over))
        item = register(w)
        with self.assertRaisesRegex(CorrespondenceRejected, "no puede pasar del 20/03/2036"):
            extend(w.ctx(), w.project, item.pk, over, REASON)
        self.assertEqual(extend(w.ctx(), w.project, item.pk, limit, REASON).response_due_on, limit)

    def test_a_leap_day(self) -> None:
        self.assertEqual(latest_due(date(2024, 2, 29)), date(2034, 2, 28))
        self.assertEqual(latest_due(date(9995, 1, 1)), date.max)


@skip_without_db
class TakeTests(ReviewCase):
    """I3: tomar no es reasignar. El segundo en pulsar ve quién la tomó, y nadie se la quita."""

    def setUp(self) -> None:
        super().setUp()
        self.second = make_user(self.w.org, username="colab-2", role=Role.VIEWER)
        grant_correspondence(self.w, self.second, SectionRole.CONTRIBUTOR)
        self.item = comm(self.w, TODAY)

    def press(self, user: AppUser, action: str, **extra: str) -> Any:
        self.client.force_login(user)
        response = self.client.post(
            f"{self.root}{self.item.pk}/responsable/", {"accion": action, **extra}, follow=True
        )
        self.item.refresh_from_db()
        return response

    def test_the_second_one_sees_who_took_it(self) -> None:
        w = self.w
        self.press(w.contributor, "tomar", volver="pendientes")
        self.assertEqual(self.item.assignee_id, w.contributor.pk)
        # Otro Colaborador y un Gestor, los dos con la página vieja.
        for user in (self.second, w.admin):
            with self.subTest(user=user.username):
                page = self.press(user, "tomar", volver="pendientes")
                self.assertContains(page, f"Ya la tomó {w.contributor}.")
                self.assertEqual(page.redirect_chain[-1][0], PENDING)
                self.assertEqual(self.item.assignee_id, w.contributor.pk)
        page = self.press(self.second, "tomar")
        self.assertEqual(page.redirect_chain[-1][0], f"{self.root}{self.item.pk}/")
        # La propia, otra vez: no es un error.
        self.assertNotContains(self.press(w.contributor, "tomar"), "Ya la tomó")

    def test_releasing_one_that_is_now_of_another(self) -> None:
        w = self.w
        self.press(w.contributor, "tomar")
        assign(w.ctx(), w.project, self.item.pk, self.second.pk)
        for user in (w.contributor, w.admin):
            page = self.press(user, "soltar")
            self.assertContains(page, f"Ahora la tiene {self.second}: no se soltó.")
            self.assertEqual(self.item.assignee_id, self.second.pk)
        assign(w.ctx(), w.project, self.item.pk, None)
        self.assertContains(self.press(w.contributor, "soltar"), "Ya estaba sin responsable.")

    def test_taking_one_whose_assignee_lost_access(self) -> None:
        w = self.w
        assign(w.ctx(), w.project, self.item.pk, self.second.pk)
        AppUser.objects.filter(pk=self.second.pk).update(is_active=False)
        self.press(w.contributor, "tomar")
        self.assertEqual(self.item.assignee_id, w.contributor.pk)

    def test_without_permission_it_is_still_403(self) -> None:
        w = self.w
        self.assertEqual(self.press(w.viewer, "tomar").status_code, 403)
        self.assertEqual(self.press(w.viewer, "soltar").status_code, 403)
        assign(w.ctx(), w.project, self.item.pk, self.second.pk)
        direct = self.press(w.contributor, "", responsable=str(w.contributor.pk))
        self.assertEqual(direct.status_code, 403)

    def test_the_buttons_send_the_action(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        detail = f"{self.root}{self.item.pk}/"
        for url in (PENDING, detail):
            self.assertContains(self.client.get(url), 'name="accion" value="tomar"')
        self.press(w.contributor, "tomar")
        self.assertContains(self.client.get(detail), 'name="accion" value="soltar"')


@skip_without_db
class PeopleFilterTests(ReviewCase):
    """M1: el filtro «Responsable» no nombra a quien solo está en obras que el usuario no ve."""

    def names(self, user: AppUser) -> set[str]:
        self.client.force_login(user)
        return {label for _, label in self.client.get(PENDING + "todas/").context["people"]}

    def test_only_people_of_the_visible_projects(self) -> None:
        w = self.w
        elsewhere = make_user(w.org, username="solo-otra-obra", role=Role.VIEWER)
        grant_correspondence(w, elsewhere, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        here = make_user(w.org, username="en-esta-obra", role=Role.VIEWER)
        grant_correspondence(w, here, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.project])  # fmt: skip
        everyone = {str(w.admin), str(w.contributor), str(w.viewer)}
        for role in (SectionRole.CONTRIBUTOR, SectionRole.VIEWER):
            grant_correspondence(w, w.contributor, role,
                                 scope=AccessScope.PROJECTS, projects=[w.project])  # fmt: skip
            self.assertEqual(self.names(w.contributor), everyone | {str(here)})
        self.assertEqual(self.names(w.admin), everyone | {str(here), str(elsewhere)})


@skip_without_db
class IngestAssigneeTests(TestCase):
    """M3: en la ingesta el responsable es opcional; si deja de ser válido, se radica sin él."""

    def test_losing_access_before_filing(self) -> None:
        with_mail_settings(self)
        w = mail_world()
        prepare(w.corr)
        w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))
        revoke(w.corr.contributor)
        ctx = ingest_context(w.corr.org.pk)
        # `filing_data` lo leyó cuando aún tenía acceso.
        with mock.patch(
            "suno.correspondence.mail_ingest.default_assignee_id",
            return_value=w.corr.contributor.pk,
        ):
            report = sync_account(ctx, w.account.pk, force=True, **w.run_kwargs())
        self.assertEqual(report.counts, {"filed": 1})
        self.assertIsNone(Communication.objects.get().assignee_id)


@skip_without_db
class NavigationTests(ReviewCase):
    """M4: la lista de todas las obras es parte de «Mis pendientes»."""

    def test_the_list_marks_its_tab(self) -> None:
        self.assertContains(
            self.client.get(PENDING + "todas/"),
            f'<a href="{PENDING}" aria-current="page">Mis pendientes</a>',
            html=True,
        )


@skip_without_db
class ManualCapTests(ReviewCase):
    """Mejora A: editar la fecha a mano puede pasar del tope de la Ley 1755, pero se avisa."""

    WARNING = "La fecha límite pasa del tope de la Ley 1755 (07/05/2026)."

    def test_a_warning_and_not_a_block(self) -> None:
        w = self.w
        petition = CommunicationType.objects.get(org=w.org, name="Derecho de petición")
        item = register(w, data(w, type_id=petition.pk, response_due_on=date(2026, 4, 15)))
        self.client.force_login(w.contributor)
        for due, warned in (("2026-05-07", False), ("2026-05-08", True)):
            with self.subTest(due=due):
                self.edit(item, self.opened(item), response_due_on=due)
                self.assertEqual(item.response_due_on, date.fromisoformat(due))
                page = self.client.get(f"{self.root}{item.pk}/").content.decode()
                self.assertEqual(self.WARNING in page, warned)
                self.assertEqual("pj-message-warning" in page, warned)

    def test_other_types_do_not_warn(self) -> None:
        item = register(self.w)
        self.edit(item, self.opened(item), response_due_on="2026-12-01")
        self.assertNotContains(self.client.get(f"{self.root}{item.pk}/"), "Ley 1755 (")


@skip_without_db
class RegisterStateTests(ReviewCase):
    """Mejora B: en el registro de la obra, lo que no está por vencer dice «Pendiente»."""

    def test_pending_does_not_repeat_the_date(self) -> None:
        item = comm(self.w, date(2026, 4, 8))
        comm(self.w, date(2026, 3, 24))
        page = self.client.get(self.root)
        self.assertContains(page, '<span class="co-state co-signal-ok">Pendiente</span>')
        self.assertNotContains(page, "Vence el 08/04/2026")
        self.assertContains(page, "Vence en 1 día hábil")
        self.assertContains(self.client.get(f"{self.root}{item.pk}/"), "Vence el 08/04/2026")
        self.assertContains(self.client.get(PENDING + "todas/"), "Vence el 08/04/2026")
