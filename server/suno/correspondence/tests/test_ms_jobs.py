"""Correspondencia C3: la limpieza diaria de las conexiones y la rotación de llaves con tokens de
Microsoft."""

from __future__ import annotations

import io
import unittest
import uuid
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from suno.core.models import MailOAuthFlow
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.ms_connect import start_connection
from suno.jobs import periodic
from suno.jobs.queue import JobRecord
from suno.jobs.registry import handler_for

from .mail_factories import KEY, OLD_KEY
from .ms_factories import microsoft_world, with_microsoft_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class MicrosoftJobTests(TestCase):
    def test_the_daily_purge_deletes_old_flows(self) -> None:
        with_microsoft_settings(self)
        world = microsoft_world()
        for _ in range(2):
            start_connection(world.corr.ctx(), world.account.pk, "sesion")
        old = MailOAuthFlow.objects.all()[0]
        MailOAuthFlow.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        handler = handler_for(periodic.PURGE_SECURITY_LOGS)
        assert handler is not None
        output = handler(
            JobRecord(
                id=uuid.uuid4(), org_id=world.corr.org.pk, type=periodic.PURGE_SECURITY_LOGS,
                payload={}, attempts=1, max_attempts=1,
            )
        )  # fmt: skip
        self.assertEqual((output or {})["mail_oauth_flows"], 1)
        self.assertEqual(MailOAuthFlow.objects.count(), 1)

    def test_rotated_tokens_still_work(self) -> None:
        with_microsoft_settings(self)
        with override_settings(SUNO_MAIL_SECRET_KEYS=OLD_KEY):
            world = microsoft_world()
        with override_settings(SUNO_MAIL_SECRET_KEYS=f"{KEY},{OLD_KEY}"):
            call_command("rotate_mail_secrets", stdout=io.StringIO())
        with override_settings(SUNO_MAIL_SECRET_KEYS=KEY):
            self.assertEqual(world.sync().status, "ok")
