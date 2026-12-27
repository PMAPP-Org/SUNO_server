"""Correspondencia C4a, spec 1 y 6.1: constraints del responsable, la prórroga y la
configuración, y la siembra de los tipos de la Ley 1755."""

from __future__ import annotations

import unittest
from datetime import date

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.authn.tests.factories import make_org
from suno.core.models import (
    Communication,
    CommunicationType,
    CorrespondenceSettings,
    ProjectCorrespondenceSettings,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class FollowupConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def communication(self, **values: object) -> Communication:
        fields: dict[str, object] = {
            "org": self.w.org, "project": self.w.project, "direction": "IN", "year": 2026,
            "sequence": 1, "filing_number": "OB-1-E-2026-0001", "type": self.w.oficio,
            "subject": "x", "document_date": TODAY, "received_on": TODAY,
            "sender_entity": self.w.supervisor, "requires_response": True,
            "response_due_on": date(2026, 4, 8), "registered_by": self.w.admin,
        }  # fmt: skip
        fields.update(values)
        return Communication.objects.create(**fields)

    def rejects(self, **values: object) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.communication(**values)

    def test_a_valid_extension(self) -> None:
        found = self.communication(
            assignee=self.w.contributor, assigned_at=timezone.now(),
            original_due_on=date(2026, 4, 8), response_due_on=date(2026, 4, 20),
            extended_at=timezone.now(), extended_by=self.w.admin,
            extension_reason="La interventoría pidió más información.",
        )  # fmt: skip
        self.assertEqual(found.original_due_on, date(2026, 4, 8))

    def test_extension_needs_original_author_and_a_reason_of_ten(self) -> None:
        now = timezone.now()
        self.rejects(extended_at=now, extended_by=self.w.admin, extension_reason="Motivo largo.")
        self.rejects(original_due_on=date(2026, 4, 8), extended_at=now,
                     extension_reason="Motivo largo.")  # fmt: skip
        self.rejects(original_due_on=date(2026, 4, 8), extended_at=now, extended_by=self.w.admin,
                     extension_reason="Corto 9ch")  # fmt: skip

    def test_original_due_needs_a_response(self) -> None:
        self.rejects(requires_response=False, response_due_on=None, original_due_on=TODAY)

    def test_org_settings_ranges(self) -> None:
        for values in (
            {"lead_business_days": 0},
            {"lead_business_days": 16},
            {"escalate_after_business_days": 31},
            {"stale_after_business_days": 9},
            {"stale_after_business_days": 121},
            {"escalate_after_business_days": 20, "stale_after_business_days": 20},
        ):
            with self.subTest(values), self.assertRaises(IntegrityError), transaction.atomic():
                CorrespondenceSettings.objects.create(
                    org=self.w.org, updated_by=self.w.admin, **values
                )
        CorrespondenceSettings.objects.create(org=self.w.org, updated_by=self.w.admin)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CorrespondenceSettings.objects.create(org=self.w.org, updated_by=self.w.admin)

    def test_one_project_settings_per_project(self) -> None:
        ProjectCorrespondenceSettings.objects.create(
            org=self.w.org, project=self.w.project, updated_by=self.w.admin
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectCorrespondenceSettings.objects.create(
                org=self.w.org, project=self.w.project, updated_by=self.w.admin
            )


@skip_without_db
class StatutorySeedTests(TestCase):
    def test_a_new_organization_gets_the_statutory_types(self) -> None:
        org = make_org("Nueva")
        rows = dict(
            CommunicationType.objects.filter(org=org, statutory_petition=True).values_list(
                "name", "response_days"
            )
        )
        self.assertEqual(
            rows,
            {"Derecho de petición": 15, "Petición de documentos e información": 10, "Consulta": 30},
        )
        self.assertEqual(CommunicationType.objects.filter(org=org).count(), 9)
