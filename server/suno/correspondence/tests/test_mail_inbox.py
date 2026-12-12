"""Correspondencia C2, spec 5 y 6.3: visibilidad de la bandeja por obra, descarte y radicación
desde la bandeja con el `.eml` ya ligado."""

from __future__ import annotations

import unittest
from datetime import date

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase

from suno.core.access import AccessScope, SectionRole
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, CommunicationFile, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_inbox import (
    discard_message,
    get_message,
    inbox_count,
    inbox_rows,
    mail_origin,
    staged_from_message,
)
from suno.correspondence.mail_sync import ingest_context, sync_account
from suno.correspondence.services import MAIL_TAKEN, register_communication

from .factories import data, grant_correspondence
from .mail_factories import inbox_message, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class VisibilityTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.mine = inbox_message(self.c, self.w.account, proposed_project=self.c.project)
        self.other = inbox_message(self.c, self.w.account, proposed_project=self.c.other_project)
        self.loose = inbox_message(self.c, self.w.account)
        inbox_message(self.c, self.w.account, outcome="too_large")
        # Solo la obra principal, como Colaborador.
        grant_correspondence(self.c, self.c.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[self.c.project])  # fmt: skip

    def test_organization_scope_sees_everything_pending(self) -> None:
        self.assertEqual(inbox_rows(self.c.ctx()).count(), 4)
        self.assertEqual(list(inbox_rows(self.c.ctx(), self.c.project)), [self.mine])
        self.assertEqual(inbox_count(self.c.ctx(), self.c.project), 1)

    def test_project_scope_sees_only_its_projects(self) -> None:
        ctx = self.c.ctx(self.c.contributor)
        self.assertEqual(list(inbox_rows(ctx)), [self.mine])
        for hidden in (self.other, self.loose):
            with self.subTest(message=hidden.pk), self.assertRaises(Http404):
                get_message(ctx, hidden.pk)

    def test_another_organization_sees_nothing(self) -> None:
        stranger = mail_world("Ajena").corr.ctx()
        self.assertEqual(inbox_rows(stranger).count(), 0)
        with self.assertRaises(Http404):
            get_message(stranger, self.mine.pk)


@skip_without_db
class DiscardTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr

    def test_discard_needs_a_reason_and_a_manager(self) -> None:
        message = inbox_message(self.c, self.w.account, proposed_project=self.c.project)
        with self.assertRaises(CorrespondenceRejected):
            discard_message(self.c.ctx(), message.pk, "no")
        with self.assertRaises(PermissionDenied):
            discard_message(self.c.ctx(self.c.contributor), message.pk, "Publicidad")
        done = discard_message(self.c.ctx(), message.pk, "  Publicidad   del proveedor ")
        self.assertEqual(
            (done.outcome, done.discard_reason, done.discarded_by),
            ("discarded", "Publicidad del proveedor", self.c.admin),
        )
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.MAIL_MESSAGE_DISCARDED).exists()
        )
        with self.assertRaises(CorrespondenceRejected):
            discard_message(self.c.ctx(), message.pk, "Otra vez")

    def test_a_project_manager_discards_only_in_his_projects(self) -> None:
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER,
                             scope=AccessScope.PROJECTS, projects=[self.c.project])  # fmt: skip
        ctx = self.c.ctx(self.c.contributor)
        mine = inbox_message(self.c, self.w.account, proposed_project=self.c.project)
        discard_message(ctx, mine.pk, "No es de la obra")
        loose = inbox_message(self.c, self.w.account)
        with self.assertRaises(Http404):
            discard_message(ctx, loose.pk, "No es de la obra")


@skip_without_db
class FileFromInboxTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.w.mailbox.folders["INBOX"].add(1, eml(message_id="<q@x>"), date(2026, 3, 17))
        sync_account(
            ingest_context(self.c.org.pk), self.w.account.pk, force=True, **self.w.run_kwargs()
        )
        self.message = MailMessage.objects.get()

    def test_the_staged_files_are_the_ones_already_registered(self) -> None:
        staged = staged_from_message(self.message)
        self.assertEqual([f.role for f in staged.files], ["original", "attachment"])
        self.assertEqual(
            staged.parsed.sender.email if staged.parsed else "", "ana@interventoria.com"
        )

    def test_filing_marks_the_message_and_reuses_the_blobs(self) -> None:
        ctx = self.c.ctx()
        staged = staged_from_message(self.message)
        token = files.sign_upload(ctx, self.c.project, staged.files, message_id="<q@x>",
                                  mail_message=str(self.message.pk))  # fmt: skip
        communication = register_communication(ctx, self.c.project, data(self.c), token)
        self.message.refresh_from_db()
        self.assertEqual(
            (self.message.outcome, self.message.communication), ("filed", communication)
        )
        self.assertEqual(self.message.filed_by, self.c.admin)
        blobs = set(
            CommunicationFile.objects.filter(communication=communication).values_list(
                "blob_id", flat=True
            )
        )
        self.assertIn(self.message.blob_id, blobs)
        self.assertEqual(communication.message_id, "<q@x>")
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.MAIL_MESSAGE_FILED).exists())
        self.assertIn("radicado desde la bandeja", mail_origin(ctx, communication))
        # Un segundo intento con otro formulario no lo radica dos veces.
        token = files.sign_upload(
            ctx, self.c.project, staged.files, mail_message=str(self.message.pk)
        )
        with self.assertRaises(CorrespondenceRejected) as caught:
            register_communication(ctx, self.c.project, data(self.c), token)
        self.assertEqual(caught.exception.errors, [MAIL_TAKEN])

    def test_a_too_large_message_cannot_be_filed_from_the_inbox(self) -> None:
        big = inbox_message(self.c, self.w.account, outcome="too_large")
        with self.assertRaises(CorrespondenceRejected):
            staged_from_message(big)
