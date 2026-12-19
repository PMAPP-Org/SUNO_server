"""Regresiones de la revisión de código de C4a (una clase por hallazgo)."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.core.models import AppUser, Communication, CommunicationType
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deadlines import latest_due
from suno.correspondence.followup import assign, extend, extension_cap

from .factories import TODAY, corr_world, data, register
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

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
