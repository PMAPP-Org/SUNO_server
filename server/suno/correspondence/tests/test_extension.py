"""Correspondencia C4a, spec 1.4 y 6.4: la prórroga y el tope del doble de la Ley 1755."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date, timedelta
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Communication, CommunicationType
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deadlines import due_date
from suno.correspondence.followup import extend, extension_cap
from suno.correspondence.services import current_state, update_communication, void_communication

from .factories import TODAY, corr_world, data, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

REASON = "La interventoría pidió más información."
ONE_DAY = timedelta(days=1)


@skip_without_db
class ExtensionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.petition = CommunicationType.objects.get(org=self.w.org, name="Derecho de petición")

    def file_petition(self, **values: Any) -> Communication:
        fields = {
            "type_id": self.petition.pk,
            "response_due_on": due_date(TODAY, 15, "business"),
            **values,
        }
        return register(self.w, data(self.w, **fields))

    def extend(self, item: Communication, due: date, **values: Any) -> Communication:
        ctx = self.w.ctx(values.pop("by", None))
        return extend(ctx, self.w.project, item.pk, due, values.pop("reason", REASON), **values)

    def rejects(self, text: str, item: Communication, due: date, **values: Any) -> None:
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.extend(item, due, **values)
        self.assertIn(text, " ".join(caught.exception.errors))

    def test_up_to_the_double_in_business_days(self) -> None:
        item = self.file_petition()
        first = item.response_due_on
        cap = due_date(TODAY, 30, "business")
        self.assertEqual(cap, date(2026, 5, 7))  # con Semana Santa y el 1 de mayo
        self.assertEqual(extension_cap(self.w.ctx(), self.w.project, item), cap)
        self.rejects("Ley 1755", item, cap + ONE_DAY)
        found = self.extend(item, cap)
        self.assertEqual((found.response_due_on, found.original_due_on), (cap, first))
        self.assertEqual((found.extended_by_id, found.extension_reason), (self.w.admin.pk, REASON))
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_EXTENDED)
        self.assertEqual(
            (event.metadata["before"], event.metadata["after"], event.metadata["original"]),
            (first.isoformat(), "2026-05-07", first.isoformat()),
        )

    def test_up_to_the_double_in_calendar_days(self) -> None:
        kind = CommunicationType.objects.create(
            org=self.w.org, name="Tutela", requires_response=True, response_days=10,
            response_day_kind="calendar", statutory_petition=True,
        )  # fmt: skip
        received = date(2026, 3, 14)
        item = self.file_petition(type_id=kind.pk, received_on=received, document_date=received,
                                  response_due_on=date(2026, 3, 24))  # fmt: skip
        # 14/03 + 20 días = Viernes Santo: corre al lunes 06/04.
        self.rejects("06/04/2026", item, date(2026, 4, 7))
        self.assertEqual(self.extend(item, date(2026, 4, 6)).response_due_on, date(2026, 4, 6))

    def test_successive_extensions_keep_the_first_original_and_the_same_cap(self) -> None:
        item = self.file_petition()
        first = item.response_due_on
        self.extend(item, date(2026, 4, 24))
        found = self.extend(item, date(2026, 5, 7), reason="Segundo motivo de la prórroga.")
        self.assertEqual(found.original_due_on, first)
        self.assertEqual(found.extension_reason, "Segundo motivo de la prórroga.")
        self.rejects("Ley 1755", item, date(2026, 5, 8))
        self.assertEqual(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_EXTENDED).count(), 2
        )

    def test_the_cap_ignores_a_manual_edit_of_the_date(self) -> None:
        item = self.file_petition()
        edited = date(2026, 4, 20)
        update_communication(
            self.w.ctx(), self.w.project, item.pk,
            data(self.w, type_id=self.petition.pk, response_due_on=edited),
        )  # fmt: skip
        self.rejects("07/05/2026", item, date(2026, 5, 8))
        self.assertEqual(self.extend(item, date(2026, 5, 7)).original_due_on, edited)

    def test_a_type_without_days_falls_back_to_the_calendar_gap(self) -> None:
        item = self.file_petition(response_due_on=date(2026, 3, 30))
        CommunicationType.objects.filter(pk=self.petition.pk).update(response_days=None)
        self.assertEqual(
            extension_cap(self.w.ctx(), self.w.project, item), date(2026, 4, 9)
        )  # 20/03 + 2 × 10

    def test_other_types_are_free_but_need_a_reason(self) -> None:
        item = register(self.w)
        self.assertIsNone(extension_cap(self.w.ctx(), self.w.project, item))
        self.rejects("motivo", item, date(2026, 12, 1), reason="Corto")
        self.assertEqual(self.extend(item, date(2026, 12, 1)).response_due_on, date(2026, 12, 1))

    def test_what_cannot_be_extended(self) -> None:
        w = self.w
        owed = register(w, outbound(w, type_id=w.oficio.pk, requires_response=True,
                                    response_due_on=date(2026, 4, 8)))  # fmt: skip
        self.rejects("debemos", owed, date(2026, 4, 20))
        informative = register(w, data(w, requires_response=False, response_due_on=None))
        self.rejects("debemos", informative, date(2026, 4, 20))
        voided = register(w)
        void_communication(w.ctx(), w.project, voided.pk, "Radicada dos veces.")
        self.rejects("pendiente o vencida", voided, date(2026, 4, 20))
        answered = register(w)
        register(w, outbound(w, responds_to=(answered.filing_number,)))
        self.rejects("pendiente o vencida", answered, date(2026, 4, 20))
        with self.assertRaises(PermissionDenied):
            self.extend(register(w), date(2026, 4, 20), by=w.contributor)

    def test_the_new_date_moves_forward(self) -> None:
        item = register(self.w)
        self.rejects("posterior", item, date(2026, 4, 8))
        late = register(self.w, data(self.w, received_on=date(2026, 3, 2),
                                     response_due_on=date(2026, 3, 16)))  # fmt: skip
        self.rejects("hoy", late, date(2026, 3, 18))

    def test_the_notice_is_an_outbound_of_the_project(self) -> None:
        w = self.w
        item = register(w)
        inbound = register(w)
        elsewhere = register(w, outbound(w), project=w.other_project)
        notice = register(w, outbound(w))
        due = date(2026, 4, 20)
        self.rejects("saliente", item, due, notice_number=inbound.filing_number)
        self.rejects("No hay en la obra", item, due, notice_number=elsewhere.filing_number)
        found = self.extend(item, due, notice_number=f" {notice.filing_number.lower()} ")
        self.assertEqual(found.extension_notice_id, notice.pk)
        void_communication(w.ctx(), w.project, notice.pk, "Radicada dos veces.")
        self.rejects("saliente", item, date(2026, 4, 21), notice_number=notice.filing_number)

    def test_an_answer_within_the_new_date_is_on_time(self) -> None:
        w = self.w
        item = register(w, data(w, received_on=date(2026, 3, 2),
                                response_due_on=date(2026, 3, 16)))  # fmt: skip
        self.assertEqual(current_state(w.ctx(), item, TODAY), "overdue")
        self.extend(item, date(2026, 3, 27))
        register(w, outbound(w, responds_to=(item.filing_number,)))
        item.refresh_from_db()
        self.assertEqual(current_state(w.ctx(), item, TODAY), "answered_on_time")

    def test_an_extended_one_keeps_requiring_a_response(self) -> None:
        item = register(self.w)
        self.extend(item, date(2026, 4, 20))
        with self.assertRaises(CorrespondenceRejected):
            update_communication(
                self.w.ctx(), self.w.project, item.pk,
                data(self.w, requires_response=False, response_due_on=None),
            )  # fmt: skip
