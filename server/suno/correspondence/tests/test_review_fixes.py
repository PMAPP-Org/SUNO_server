"""Correspondencia C1: regresiones de la revisión de código (una clase por hallazgo)."""

from __future__ import annotations

import tempfile
import unittest
from typing import Any
from unittest import mock

from django.test import TestCase, override_settings

from suno.core.models import Communication
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import services
from suno.correspondence.common import CorrespondenceRejected

from .factories import TODAY, corr_world, data, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class _World(TestCase):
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
        self.ctx = self.w.ctx()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"

    def edit(self, communication: Communication, **overrides: Any) -> Communication:
        return services.update_communication(
            self.ctx, self.w.project, communication.pk, data(self.w, **overrides)
        )


@skip_without_db
class UppercaseSchemeTests(_World):
    """Hallazgo 1: `HTTPS://` pasaba `URLValidator` y violaba el CHECK (500)."""

    def test_register_and_edit_lowercase_the_scheme(self) -> None:
        found = register(self.w, data(self.w, source_url="HTTPS://mail.example.com/m/1"))
        found.refresh_from_db()
        self.assertEqual(found.source_url, "https://mail.example.com/m/1")
        self.edit(found, source_url="  Https://mail.example.com/m/2 ")
        found.refresh_from_db()
        self.assertEqual(found.source_url, "https://mail.example.com/m/2")

    def test_other_schemes_are_still_rejected(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            register(self.w, data(self.w, source_url="HTTP://mail.example.com/m/1"))
