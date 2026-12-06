"""Costos, pieza 7b: "Días de pago" de la organización (spec 1 y 3)."""

from __future__ import annotations

import unittest

from django.db import IntegrityError, transaction
from django.test import TestCase

from suno.core.admin import OrganizationAdmin
from suno.core.models import Organization
from suno.core.scoping import lock_organization
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.projects.tests.factories import make_field_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class PaymentDaysModelTests(TestCase):
    def test_thirty_by_default_and_at_most_180(self) -> None:
        world = make_field_world()
        self.assertEqual(world.org.payment_days, 30)
        Organization.objects.filter(pk=world.org.pk).update(payment_days=180)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Organization.objects.filter(pk=world.org.pk).update(payment_days=181)

    def test_lock_reads_only_the_organization_of_the_context(self) -> None:
        mine = make_field_world("Mía")
        make_field_world("Otra")
        with transaction.atomic():
            self.assertEqual(lock_organization(mine.ctx()).pk, mine.org.pk)

    def test_the_admin_does_not_edit_it(self) -> None:
        """⚑D4: solo cambia por la página "Organización", que deja auditoría."""
        self.assertIn("payment_days", OrganizationAdmin.readonly_fields)
