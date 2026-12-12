"""Correspondencia C2: los servicios de C1 que usa la ingesta (`file_from_mail`,
`attach_mail_original`) y el token del formulario que trae un correo de la bandeja."""

from __future__ import annotations

import unittest

from django.db import transaction
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import AuditEvent, Communication, CommunicationFile
from suno.core.scoping import mail_ingest_user
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.files import stage_email
from suno.correspondence.services import (
    attach_mail_original,
    file_from_mail,
    register_communication,
)

from .factories import data, outbound, register
from .mail_factories import inbox_message, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

EXTRA = {"source": "mail", "reason": "rule"}


@skip_without_db
class MailServiceTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        user = mail_ingest_user(self.c.org.pk)
        self.ctx = RequestContext(user_id=user.pk, org_id=self.c.org.pk, roles=frozenset())
        self.staged = stage_email(eml(), None)

    def test_file_from_mail_without_policy_with_the_mail_in_the_audit(self) -> None:
        # El contexto de la ingesta no tiene roles: `register_communication` lo rechazaría.
        self.assertFalse(self.ctx.roles)
        communication = file_from_mail(
            self.ctx, self.c.project, data(self.c), self.staged, message_id="<m@x>", extra=EXTRA
        )
        self.assertEqual(
            (communication.filing_number, communication.message_id), ("OB-1-E-2026-0001", "<m@x>")
        )
        self.assertEqual(communication.registered_by_id, self.ctx.user_id)
        self.assertTrue(
            CommunicationFile.objects.filter(communication=communication, role="original").exists()
        )
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual((event.metadata["source"], event.actor_id), ("mail", self.ctx.user_id))

    def test_a_rejection_leaves_nothing(self) -> None:
        with transaction.atomic(), self.assertRaises(CorrespondenceRejected):
            file_from_mail(
                self.ctx, self.c.project, data(self.c, sender_entity_id=None), self.staged,
                message_id="", extra=EXTRA,
            )  # fmt: skip
        self.assertFalse(Communication.objects.exists())

    def test_attach_mail_original_only_to_an_outbound_without_one(self) -> None:
        reserved = register(self.c, outbound(self.c))
        attach_mail_original(self.ctx, self.c.project, reserved.pk, self.staged, extra=EXTRA)
        self.assertTrue(
            CommunicationFile.objects.filter(communication=reserved, role="original").exists()
        )
        with self.assertRaises(CorrespondenceRejected):
            attach_mail_original(self.ctx, self.c.project, reserved.pk, self.staged, extra=EXTRA)
        inbound = register(self.c, data(self.c))
        with self.assertRaises(CorrespondenceRejected):
            attach_mail_original(self.ctx, self.c.project, inbound.pk, self.staged, extra=EXTRA)

    def test_the_form_token_carries_the_inbox_message(self) -> None:
        message = inbox_message(self.c, self.w.account)
        admin = self.c.ctx()
        token = files.sign_upload(admin, self.c.project, self.staged, mail_message=str(message.pk))
        self.assertEqual(
            files.load_upload(admin, self.c.project, token).mail_message, str(message.pk)
        )
        communication = register_communication(admin, self.c.project, data(self.c), token)
        message.refresh_from_db()
        self.assertEqual((message.outcome, message.communication_id), ("filed", communication.pk))
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.metadata["mail_message"], str(message.pk))
        # Un token sin correo sigue siendo el de C1.
        plain = files.sign_upload(admin, self.c.project)
        self.assertEqual(files.load_upload(admin, self.c.project, plain).mail_message, "")
