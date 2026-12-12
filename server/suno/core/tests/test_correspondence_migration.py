"""La migración de correspondencia siembra los tipos y da la sección a la administración."""

from __future__ import annotations

import unittest
from importlib import import_module

from django.apps import apps
from django.db import connection
from django.test import SimpleTestCase, TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.models import CommunicationType, Role, SectionGrant
from suno.core.organization_services import DEFAULT_COMMUNICATION_TYPES
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

MIGRATION = import_module("suno.core.migrations.0035_correspondence")

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class CorrespondenceMigrationMappingTests(SimpleTestCase):
    def test_only_owner_and_admin_receive_the_section(self) -> None:
        expected = (Section.CORRESPONDENCE, SectionRole.MANAGER, AccessScope.ORGANIZATION)
        self.assertEqual(
            MIGRATION.CORRESPONDENCE_GRANTS, {Role.OWNER: expected, Role.ADMIN: expected}
        )

    def test_the_frozen_types_match_the_seed(self) -> None:
        self.assertEqual(MIGRATION.DEFAULT_TYPES, DEFAULT_COMMUNICATION_TYPES)


@skip_without_db
class CorrespondenceBackfillTests(TestCase):
    def test_backfill_is_idempotent(self) -> None:
        org = make_org("Previa")
        admin = make_user(org, username="admin-previa", role=Role.ADMIN)
        supervisor = make_user(org, username="super-previa", role=Role.SUPERVISOR)
        # Una organización y una membresía anteriores a la migración no tenían nada.
        SectionGrant.objects.filter(section=Section.CORRESPONDENCE).delete()
        CommunicationType.objects.filter(org=org).delete()
        MIGRATION.forwards_correspondence(apps, None)
        MIGRATION.forwards_correspondence(apps, None)
        self.assertEqual(CommunicationType.objects.filter(org=org).count(), 7)
        grants = SectionGrant.objects.filter(section=Section.CORRESPONDENCE, org=org)
        self.assertEqual(
            list(grants.values_list("user_id", "role", "scope")),
            [(admin.pk, SectionRole.MANAGER, AccessScope.ORGANIZATION)],
        )
        self.assertFalse(grants.filter(user=supervisor).exists())
        with connection.schema_editor() as editor:
            MIGRATION.reverse_correspondence(apps, editor)
        self.assertFalse(SectionGrant.objects.filter(section=Section.CORRESPONDENCE).exists())
