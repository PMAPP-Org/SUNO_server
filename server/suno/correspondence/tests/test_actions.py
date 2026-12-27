"""Correspondencia C1, spec 1.3, 1.4 y 4: respuestas, estados, cierre, anulación y original."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from datetime import date

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Communication, CommunicationFile, CommunicationResponse
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files, services, states
from suno.correspondence.common import CorrespondenceRejected

from .factories import PDF, TODAY, corr_world, data, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class ActionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.ctx = self.w.ctx()
        self.request = register(self.w)  # vence el 08/04/2026

    def state(self, today: date = TODAY) -> str:
        self.request.refresh_from_db()
        return services.current_state(self.ctx, self.request, today)

    def answer(self, received_on: date = TODAY) -> Communication:
        found: Communication = register(self.w, outbound(self.w, received_on=received_on))
        return found

    def link(self, response: Communication) -> CommunicationResponse:
        return services.link_response(
            self.ctx, self.w.project, self.request.pk, response.filing_number
        )

    def test_pending_then_overdue(self) -> None:
        self.assertEqual(self.state(), states.PENDING)
        self.assertEqual(self.state(date(2026, 4, 9)), states.OVERDUE)

    def test_answered_on_time_and_late(self) -> None:
        self.link(self.answer())
        self.assertEqual(self.state(date(2026, 5, 1)), states.ANSWERED_ON_TIME)
        late = Communication.objects.get(direction="OUT")
        Communication.objects.filter(pk=late.pk).update(received_on=date(2026, 4, 9))
        self.assertEqual(self.state(date(2026, 5, 1)), states.ANSWERED_LATE)

    def test_voiding_the_answer_reopens_the_request(self) -> None:
        response = self.answer()
        self.link(response)
        services.void_communication(self.ctx, self.w.project, response.pk, "Se radicó dos veces.")
        self.assertEqual(self.state(), states.PENDING)
        self.assertEqual(self.state(date(2026, 4, 9)), states.OVERDUE)

    def test_close_then_an_answer(self) -> None:
        services.close_without_response(
            self.ctx, self.w.project, self.request.pk, "La interventoría retiró la solicitud."
        )
        self.assertEqual(self.state(date(2026, 4, 9)), states.CLOSED)
        self.link(self.answer())
        self.assertEqual(self.state(), states.ANSWERED_ON_TIME)
        self.request.refresh_from_db()
        self.assertIsNotNone(self.request.closed_without_response_at)  # queda en el historial

    def test_close_rules(self) -> None:
        for reason in ("corto", ""):
            with self.subTest(reason=reason), self.assertRaises(CorrespondenceRejected):
                services.close_without_response(self.ctx, self.w.project, self.request.pk, reason)
        with self.assertRaises(PermissionDenied):
            services.close_without_response(
                self.w.ctx(self.w.contributor), self.w.project, self.request.pk, "x" * 12
            )
        self.link(self.answer())
        with self.assertRaises(CorrespondenceRejected):
            services.close_without_response(self.ctx, self.w.project, self.request.pk, "x" * 12)
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_RESPONSE_LINKED).exists()
        )

    def test_link_rejections(self) -> None:
        w = self.w
        same = register(w)
        informative = self.answer()
        voided = self.answer()
        services.void_communication(self.ctx, w.project, voided.pk, "Error de digitación.")
        elsewhere = register(w, outbound(w), project=w.other_project)
        cases = {
            "a sí misma": (self.request.pk, self.request.filing_number),
            "mismo sentido": (self.request.pk, same.filing_number),
            "no requiere respuesta": (informative.pk, self.request.filing_number),
            "anulada": (self.request.pk, voided.filing_number),
            "otra obra": (self.request.pk, elsewhere.filing_number),
        }
        for label, (request_id, number) in cases.items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                services.link_response(self.ctx, w.project, request_id, number)
        self.link(informative)
        with self.assertRaises(CorrespondenceRejected):
            self.link(informative)  # repetido

    def test_the_contributor_links_but_does_not_unlink(self) -> None:
        response = self.answer()
        link = services.link_response(
            self.w.ctx(self.w.contributor), self.w.project, self.request.pk, response.filing_number
        )
        with self.assertRaises(PermissionDenied):
            services.unlink_response(self.w.ctx(self.w.contributor), self.w.project, link.pk)
        services.unlink_response(self.ctx, self.w.project, link.pk)
        self.assertFalse(CommunicationResponse.objects.exists())
        self.assertEqual(self.state(), states.PENDING)
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_RESPONSE_UNLINKED)
        self.assertEqual(event.metadata["communication"], str(response.pk))

    def test_void_rules(self) -> None:
        with self.assertRaises(PermissionDenied):
            services.void_communication(
                self.w.ctx(self.w.contributor), self.w.project, self.request.pk, "x" * 12
            )
        services.void_communication(
            self.ctx, self.w.project, self.request.pk, "Radicada por error."
        )
        self.assertEqual(self.state(), states.VOID)
        for action in (
            lambda: services.void_communication(
                self.ctx, self.w.project, self.request.pk, "x" * 12
            ),
            lambda: services.update_communication(self.ctx, self.w.project, self.request.pk,
                                                  data(self.w)),
            lambda: services.close_without_response(self.ctx, self.w.project, self.request.pk,
                                                    "x" * 12),
        ):  # fmt: skip
            with self.assertRaises(CorrespondenceRejected):
                action()
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditAction.COMMUNICATION_VOIDED, metadata__reason="Radicada por error."
            ).exists()
        )

    def test_edit(self) -> None:
        services.update_communication(
            self.w.ctx(self.w.contributor), self.w.project, self.request.pk,
            data(self.w, subject="Nuevo asunto", response_due_on=date(2026, 4, 10)),
        )  # fmt: skip
        self.request.refresh_from_db()
        self.assertEqual(self.request.response_due_on, date(2026, 4, 10))
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_UPDATED)
        self.assertEqual(event.metadata["changed"], ["subject", "response_due_on"])
        with self.assertRaises(CorrespondenceRejected):
            services.update_communication(
                self.ctx, self.w.project, self.request.pk, outbound(self.w)
            )
        with self.assertRaises(PermissionDenied):
            services.update_communication(
                self.w.ctx(self.w.viewer), self.w.project, self.request.pk, data(self.w)
            )


@skip_without_db
class OriginalTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()

    def test_only_while_it_has_none(self) -> None:
        found = register(self.w, outbound(self.w))  # una saliente radicada antes de enviarse
        staged = files.stage_original(SimpleUploadedFile("oficio.pdf", PDF), "oficio.pdf")
        services.attach_original(
            self.w.ctx(self.w.contributor), self.w.project, found.pk, staged.files
        )
        self.assertEqual(CommunicationFile.objects.get(communication=found).role, "original")
        with self.assertRaises(CorrespondenceRejected):
            services.attach_original(self.w.ctx(), self.w.project, found.pk, staged.files)
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_ORIGINAL_ADDED).exists()
        )
