"""Regresiones de la revisión de código de C4a (una clase por hallazgo)."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.core.models import AppUser, Communication
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.followup import assign, extend

from .factories import TODAY, corr_world, data, register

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
