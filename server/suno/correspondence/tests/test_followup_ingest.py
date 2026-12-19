"""Correspondencia C4a, spec 5.7 y 6.8: la ingesta de C2 (IMAP) y C3 (Microsoft) radica con el
responsable por defecto de la obra, si puede verla."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Communication,
    MailRule,
    ProjectCorrespondenceSettings,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import CorrWorld
from .followup_factories import revoke
from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml
from .ms_factories import message, microsoft_world, with_microsoft_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def prepare(world: CorrWorld) -> None:
    """Una regla que radica lo de la interventoría y el Colaborador como responsable por
    defecto."""
    MailRule.objects.create(
        org=world.org, name="R", priority=1, party_domain="interventoria.com",
        project=world.project, type=world.oficio, action="file", created_by=world.admin,
    )  # fmt: skip
    ProjectCorrespondenceSettings.objects.create(
        org=world.org, project=world.project, default_assignee=world.contributor,
        updated_by=world.admin,
    )  # fmt: skip


class IngestCase(TestCase):
    def check(self, world: CorrWorld, expected: Any) -> None:
        found = Communication.objects.get()
        self.assertEqual(found.assignee_id, expected)
        self.assertEqual(found.assigned_at is not None, expected is not None)
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.metadata["assignee"], str(expected) if expected else None)
        self.assertEqual(event.metadata["source"], "mail")


@skip_without_db
class ImapTests(IngestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        prepare(self.w.corr)
        self.w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))

    def sync(self) -> None:
        ctx = ingest_context(self.w.corr.org.pk)
        report = sync_account(ctx, self.w.account.pk, force=True, **self.w.run_kwargs())
        self.assertEqual(report.counts, {"filed": 1})

    def test_the_default_assignee(self) -> None:
        self.sync()
        self.check(self.w.corr, self.w.corr.contributor.pk)

    def test_without_access_it_stays_unassigned(self) -> None:
        revoke(self.w.corr.contributor)
        self.sync()
        self.check(self.w.corr, None)


@skip_without_db
class MicrosoftTests(IngestCase):
    def setUp(self) -> None:
        with_microsoft_settings(self)
        self.w = microsoft_world()
        prepare(self.w.corr)
        self.w.ms.add(message(1))

    def test_the_default_assignee(self) -> None:
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        self.check(self.w.corr, self.w.corr.contributor.pk)

    def test_without_access_it_stays_unassigned(self) -> None:
        revoke(self.w.corr.contributor)
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        self.check(self.w.corr, None)
