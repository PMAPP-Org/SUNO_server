"""Correspondencia C4b, spec 1.2 y 4.3 y 4.4: ligar y desligar el radicado que cumple un
entregable, con su sentido; una entrega anulada reabre el entregable."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Communication, Deliverable, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverables import current_state, link_submission, unlink_submission
from suno.correspondence.services import void_communication

from .deliverable_factories import item, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

DUE = date(2026, 3, 18)
REASON = "Se ligó el radicado equivocado."


@skip_without_db
class SubmissionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def link(self, found: Deliverable, sent: Communication | str, user: Any = None) -> Any:
        number = sent if isinstance(sent, str) else sent.filing_number
        return link_submission(self.w.ctx(user), self.w.project, found.pk, number)

    def rejected(self, found: Deliverable, sent: Communication | str) -> list[str]:
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.link(found, sent)
        return caught.exception.errors

    def state(self, found: Deliverable) -> str:
        found.refresh_from_db()
        return current_state(self.w.ctx(), found, TODAY)

    def test_an_outbound_letter_delivers_what_we_owe(self) -> None:
        found, sent = item(self.w, DUE), letter(self.w, DUE)
        self.link(found, f"  {sent.filing_number.lower()} ")
        self.assertEqual(self.state(found), "delivered_on_time")
        event = AuditEvent.objects.get(action="deliverable.submitted")
        self.assertEqual(
            (event.metadata["communication"], event.metadata["filing_number"]),
            (str(sent.pk), sent.filing_number),
        )

    def test_late(self) -> None:
        found = item(self.w, DUE)
        self.link(found, letter(self.w, date(2026, 3, 19)))
        self.assertEqual(self.state(found), "delivered_late")

    def test_the_direction_must_match(self) -> None:
        received = letter(self.w, DUE, direction="IN", sender_entity=self.w.supervisor)
        self.assertEqual(
            self.rejected(item(self.w, DUE), received),
            [
                "Lo que entregamos se cumple con una saliente y lo que nos entregan, "
                "con una entrante."
            ],
        )
        theirs = item(self.w, DUE, direction="IN")
        self.link(theirs, received)
        self.assertEqual(self.state(theirs), "delivered_on_time")

    def test_what_is_rejected(self) -> None:
        w = self.w
        found = item(w, DUE)
        elsewhere = letter(w, DUE, project=w.other_project)
        self.assertEqual(
            self.rejected(found, elsewhere),
            [f"No hay en la obra una comunicación con radicado {elsewhere.filing_number}."],
        )
        voided = letter(w, DUE, voided_at=timezone.now(), voided_by=w.admin,
                        void_reason="Radicada dos veces.")  # fmt: skip
        self.assertEqual(self.rejected(found, voided),
                         ["Una comunicación anulada no cumple ningún entregable."])  # fmt: skip
        self.assertEqual(self.rejected(found, " "), ["Escribe el radicado de la entrega."])
        sent = letter(w, DUE)
        self.link(found, sent)
        self.assertIn("ya está ligada", self.rejected(found, sent)[0])
        closed = item(w, DUE, waived_at=timezone.now(), waived_by=w.admin,
                      waived_reason="Ya no se pide.")  # fmt: skip
        self.assertEqual(
            self.rejected(closed, letter(w, DUE)),
            ["Un entregable anulado o cerrado sin entrega no recibe entregas."],
        )

    def test_a_partial_and_then_the_complete_one(self) -> None:
        """La primera entrega por fecha decide, aunque se ligue después (spec 1.4)."""
        found = item(self.w, DUE)
        self.link(found, letter(self.w, date(2026, 3, 19)))
        self.assertEqual(self.state(found), "delivered_late")
        self.link(found, letter(self.w, date(2026, 3, 17)))
        self.assertEqual(self.state(found), "delivered_on_time")
        self.assertEqual(found.submissions.count(), 2)

    def test_voiding_the_letter_reopens_it(self) -> None:
        found, sent = item(self.w, DUE), letter(self.w, DUE)
        self.link(found, sent)
        void_communication(self.w.ctx(), self.w.project, sent.pk, "Radicada dos veces.")
        self.assertEqual(self.state(found), "overdue")

    def test_unlink(self) -> None:
        w = self.w
        found, sent = item(w, DUE), letter(w, DUE)
        link = self.link(found, sent)
        with self.assertRaises(PermissionDenied):
            unlink_submission(w.ctx(w.contributor), w.project, found.pk, link.pk, REASON)
        with self.assertRaises(CorrespondenceRejected):
            unlink_submission(w.ctx(), w.project, found.pk, link.pk, "corto")
        unlink_submission(w.ctx(), w.project, found.pk, link.pk, REASON)
        self.assertEqual(self.state(found), "overdue")
        event = AuditEvent.objects.get(action="deliverable.unlinked")
        self.assertEqual((event.metadata["reason"], event.metadata["filing_number"]),
                         (REASON, sent.filing_number))  # fmt: skip

    def test_who_can_link(self) -> None:
        w = self.w
        found = item(w, DUE)
        with self.assertRaises(PermissionDenied):
            self.link(found, letter(w, DUE), user=w.viewer)
        self.link(found, letter(w, DUE), user=w.contributor)
        self.assertEqual(self.state(found), "delivered_on_time")

    def test_a_series_occurrence_is_marked(self) -> None:
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.project, title="Informe", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=18, start_on=DUE,
            count=1, created_by=w.admin,
        )  # fmt: skip
        found = item(w, DUE, series=series)
        self.link(found, letter(w, DUE))
        found.refresh_from_db()
        self.assertTrue(found.detached)
