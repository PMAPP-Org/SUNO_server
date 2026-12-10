"""⚑D25: el comando de demo siembra una docena de comunicaciones en todos los estados."""

from __future__ import annotations

import io
import unittest
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from suno.core.models import Communication
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import states
from suno.correspondence.queries import RegisterFilters, register_rows

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SeedDemoTests(TestCase):
    def test_every_state_once_and_only_once(self) -> None:
        with mock.patch("django.utils.timezone.localdate", return_value=TODAY):
            world = corr_world("SUNO Demo")
            out = io.StringIO()
            call_command("seed_correspondence_demo", "--org-name", "SUNO Demo", stdout=out)
            self.assertIn("12 comunicaciones", out.getvalue())
            found = {
                str(row.state)
                for row in register_rows(world.ctx(), world.project, RegisterFilters(), TODAY)
            }
            self.assertEqual(found, set(states.STATES))
            self.assertEqual(Communication.objects.filter(project=world.project).count(), 12)
            with self.assertRaises(CommandError):
                call_command("seed_correspondence_demo", "--org-name", "SUNO Demo")
