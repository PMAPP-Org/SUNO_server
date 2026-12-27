"""Correspondencia C4b, spec 3.5: desde una comunicación se crea el entregable que pide y se
marca el que cumple (recorridos R2 y R3)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date

from django.test import TestCase
from django.utils import timezone

from suno.core.models import DeliverableSubmission
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import item, letter
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CommunicationSectionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.base = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.admin)

    def test_create_from_the_oficio(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), subject="Remitir el cronograma ajustado")
        page = self.client.get(self.base + f"{oficio.pk}/")
        self.assertContains(page, f"entregables/nuevo/?desde={oficio.pk}")
        self.assertContains(page, "Crear entregable</a>")
        asked = item(w, date(2026, 3, 27), title="Cronograma ajustado", origin="request",
                     source_communication=oficio)  # fmt: skip
        page = self.client.get(self.base + f"{oficio.pk}/")
        self.assertContains(page, "Pedidos en esta comunicación")
        self.assertContains(page, asked.code)

    def test_mark_the_letter_as_the_delivery(self) -> None:
        w = self.w
        ours = item(w, date(2026, 4, 6), title="Informe de marzo")
        theirs = item(w, date(2026, 4, 6), title="Plan de calidad", direction="IN")
        sent = letter(w, TODAY)
        page = self.client.get(self.base + f"{sent.pk}/")
        self.assertContains(page, "Es la entrega de")
        self.assertContains(page, "Informe de marzo")
        self.assertNotContains(page, "Plan de calidad")  # nos lo entregan: no con una saliente
        response = self.client.post(self.base + f"{sent.pk}/cumple/", {"entregable": str(ours.pk)})
        self.assertRedirects(response, self.base + f"{sent.pk}/", fetch_redirect_response=False)
        self.assertTrue(
            DeliverableSubmission.objects.filter(deliverable=ours, communication=sent).exists()
        )
        page = self.client.get(self.base + f"{sent.pk}/")
        self.assertContains(page, "Entregables que cumple")
        self.assertContains(page, ours.code)
        self.assertContains(page, "Entrega de un entregable")  # historial de la comunicación
        bad = self.client.post(self.base + f"{sent.pk}/cumple/", {"entregable": str(theirs.pk)},
                               follow=True)  # fmt: skip
        self.assertContains(bad, "Elige el entregable que cumple esta comunicación.")

    def test_who_sees_the_actions(self) -> None:
        w = self.w
        item(w, date(2026, 4, 6))
        sent = letter(w, TODAY)
        self.client.force_login(w.viewer)
        page = self.client.get(self.base + f"{sent.pk}/")
        self.assertContains(page, "Entregables que cumple")
        self.assertNotContains(page, "Crear entregable")
        self.assertNotContains(page, "Marcar como entregado")
        self.client.force_login(w.admin)
        voided = letter(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
                        void_reason="Radicada dos veces.")  # fmt: skip
        page = self.client.get(self.base + f"{voided.pk}/")
        self.assertNotContains(page, "Crear entregable")
        self.assertNotContains(page, "Marcar como entregado")
