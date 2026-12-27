"""Correspondencia C1, spec 1.3, 2.3 y 4: radicar."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from datetime import date

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.attachments.storage import get_blob_store
from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Blob,
    Communication,
    CommunicationFile,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    Project,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.catalog import set_project_term
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.services import filing_number, update_communication

from .factories import DUE, TODAY, corr_world, data, outbound, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class FilingNumberTests(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(filing_number("OB-1", "IN", 2026, 7), "OB-1-E-2026-0007")
        self.assertEqual(filing_number("OB-1", "OUT", 2026, 12345), "OB-1-S-2026-12345")


@skip_without_db
class RegisterTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def test_an_inbound_one(self) -> None:
        found = register(self.w)
        self.assertEqual(found.filing_number, "OB-1-E-2026-0001")
        self.assertEqual((found.year, found.sequence, found.response_due_on), (2026, 1, DUE))
        self.assertEqual(found.registered_by_id, self.w.admin.pk)
        self.assertEqual(
            Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "OB-1"
        )  # el prefijo quedó fijo
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.target, f"communication:{found.pk}")
        self.assertEqual(event.metadata["filing_number"], "OB-1-E-2026-0001")

    def test_the_sequence_is_per_direction_and_project(self) -> None:
        numbers = [
            register(self.w).filing_number,
            register(self.w).filing_number,
            register(self.w, outbound(self.w)).filing_number,
            register(self.w, project=self.w.other_project).filing_number,
        ]
        self.assertEqual(
            numbers,
            ["OB-1-E-2026-0001", "OB-1-E-2026-0002", "OB-1-S-2026-0001", "PRY-E-2026-0001"],
        )

    def test_a_new_year_restarts_the_sequence(self) -> None:
        register(self.w)
        with mock.patch("django.utils.timezone.localdate", return_value=date(2027, 1, 4)):
            found = register(self.w, data(self.w, received_on=date(2027, 1, 4),
                                          response_due_on=date(2027, 1, 20)))  # fmt: skip
        self.assertEqual(found.filing_number, "OB-1-E-2027-0001")

    def test_the_stored_prefix_survives_a_new_code(self) -> None:
        register(self.w)
        Project.objects.filter(pk=self.w.project.pk).update(code="ZZ")
        self.assertEqual(register(self.w).filing_number, "OB-1-E-2026-0002")

    def test_the_filing_number_never_changes_on_edit(self) -> None:
        found = register(self.w)
        update_communication(self.w.ctx(), self.w.project, found.pk,
                             data(self.w, subject="Otro asunto"))  # fmt: skip
        found.refresh_from_db()
        self.assertEqual((found.subject, found.filing_number), ("Otro asunto", "OB-1-E-2026-0001"))

    def test_validation(self) -> None:
        w = self.w
        CommunicationType.objects.filter(pk=w.informe.pk).update(is_active=False)
        cases = {
            "fecha futura": data(w, received_on=date(2026, 3, 21)),
            "entrante sin remitente": data(w, sender_entity_id=None, sender_contact_id=None),
            "saliente sin destinatario": outbound(w, primary_recipient_id=None),
            "contacto de otra entidad": data(w, sender_entity_id=w.supplier.pk),
            "tipo inactivo": data(w, type_id=w.informe.pk, requires_response=False,
                                  response_due_on=None),
            "sin fecha límite": data(w, response_due_on=None),
            "límite antes del recibo": data(w, response_due_on=date(2026, 3, 19)),
            "enlace http": data(w, source_url="http://mail.x/1"),
            "sin asunto": data(w, subject="  "),
        }  # fmt: skip
        for label, payload in cases.items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                register(w, payload)
        self.assertFalse(Communication.objects.exists())

    def test_a_double_submit_files_once(self) -> None:
        ctx = self.w.ctx()
        token = files.sign_upload(ctx, self.w.project)
        register(self.w, token=token)
        with self.assertRaises(CorrespondenceRejected) as caught:
            register(self.w, token=token)
        self.assertIn("ya se radicó", caught.exception.errors[0])
        self.assertEqual(Communication.objects.count(), 1)

    def test_a_rejected_registration_does_not_spend_the_token(self) -> None:
        token = files.sign_upload(self.w.ctx(), self.w.project)
        with self.assertRaises(CorrespondenceRejected):
            register(self.w, data(self.w, sender_entity_id=self.w.supplier.pk), token=token)
        self.assertEqual(register(self.w, token=token).sequence, 1)

    def test_recipients(self) -> None:
        w = self.w
        found = register(w, outbound(w, cc_entity_ids=(w.supplier.pk,), to_contact_ids=(w.ana.pk,)))
        links = set(
            CommunicationRecipientEntity.objects.filter(communication=found).values_list(
                "entity_id", "role", "is_primary"
            )
        )
        self.assertEqual(links, {(w.supervisor.pk, "to", True), (w.supplier.pk, "cc", False)})
        self.assertEqual(
            list(CommunicationRecipientContact.objects.filter(communication=found).values_list(
                "contact_id", "role")),
            [(w.ana.pk, "to")],
        )  # fmt: skip
        self.assertIsNone(found.sender_entity_id)

    def test_a_cc_contact_brings_its_entity(self) -> None:
        w = self.w
        found = register(w, data(w, cc_contact_ids=(w.ana.pk,)))
        self.assertEqual(
            list(CommunicationRecipientEntity.objects.filter(communication=found).values_list(
                "entity_id", "role", "is_primary")),
            [(w.supervisor.pk, "cc", False)],
        )  # fmt: skip

    def test_responds_to(self) -> None:
        w = self.w
        request = register(w)
        answer = register(w, outbound(w, responds_to=(request.filing_number.lower(),)))
        self.assertTrue(
            CommunicationResponse.objects.filter(request=request, response=answer).exists()
        )
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditAction.COMMUNICATION_RESPONSE_LINKED,
                target=f"communication:{request.pk}",
            ).exists()
        )
        for label, payload in {
            "mismo sentido": data(w, responds_to=(request.filing_number,)),
            "no existe": outbound(w, responds_to=("OB-1-E-2026-0099",)),
            "no requiere respuesta": outbound(w, responds_to=(answer.filing_number,)),
        }.items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                register(w, payload)

    def test_changing_a_term_does_not_touch_stored_dates(self) -> None:
        found = register(self.w)
        set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk, requires_response=True,
                         days=2, kind="calendar")  # fmt: skip
        found.refresh_from_db()
        self.assertEqual(found.response_due_on, DUE)

    def test_only_who_can_create(self) -> None:
        with self.assertRaises(PermissionDenied):
            register(self.w, user=self.w.viewer)
        self.assertEqual(register(self.w, user=self.w.contributor).sequence, 1)


@skip_without_db
class RegisterWithFilesTests(TestCase):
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

    def staged_token(self) -> tuple[str, files.Staged]:
        staged = files.stage_original(SimpleUploadedFile("c.eml", sample_eml()), "c.eml")
        ctx = self.w.ctx()
        message_id = staged.parsed.message_id if staged.parsed else ""
        return files.sign_upload(ctx, self.w.project, staged.files, message_id=message_id), staged

    def test_files_and_message_id(self) -> None:
        token, staged = self.staged_token()
        found = register(self.w, token=token)
        self.assertEqual(found.message_id, "<abc123@interventoria.com>")
        rows = list(
            CommunicationFile.objects.filter(communication=found).values_list("role", "file_name")
        )
        self.assertEqual(rows, [("original", "c.eml"), ("attachment", "oficio.pdf")])
        self.assertEqual(Blob.objects.filter(pk__in=[f.sha256 for f in staged.files]).count(), 2)

    def test_an_expired_upload_files_nothing(self) -> None:
        token, staged = self.staged_token()
        get_blob_store().delete(staged.files[0].sha256)
        with self.assertRaises(CorrespondenceRejected):
            register(self.w, token=token)
        self.assertFalse(Communication.objects.exists())
