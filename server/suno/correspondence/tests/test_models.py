"""Correspondencia C1, spec 1: siembra, accesos y restricciones de la BD."""

from __future__ import annotations

import hashlib
import unittest
from datetime import date
from typing import Any

from django.db import IntegrityError, models, transaction
from django.test import TestCase
from django.utils import timezone

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.context import system_context
from suno.core.models import (
    OCTET_STREAM,
    Blob,
    Communication,
    CommunicationFile,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Project,
    ProjectCommunicationTerm,
    Role,
    SectionGrant,
)
from suno.core.organization_services import seed_communication_types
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
class SeedAndAccessTests(TestCase):
    def test_a_new_organization_gets_the_default_types(self) -> None:
        org = make_org("Nueva")
        rows = list(
            CommunicationType.objects.filter(org=org)
            .order_by("name")
            .values_list("name", "requires_response", "response_days", "response_day_kind")
        )
        self.assertEqual(
            rows,
            [
                ("Acta", False, None, "business"),
                ("Consulta", True, 30, "business"),
                ("Derecho de petición", True, 15, "business"),
                ("Informe", False, None, "business"),
                ("Notificación", False, None, "business"),
                ("Oficio", True, 10, "business"),
                ("Otro", False, None, "business"),
                ("Petición de documentos e información", True, 10, "business"),
                ("Solicitud", True, 10, "business"),
            ],
        )

    def test_the_seed_is_idempotent_and_keeps_edits(self) -> None:
        world = corr_world()
        CommunicationType.objects.filter(org=world.org, name="Oficio").update(response_days=5)
        seed_communication_types(system_context(world.org.pk))
        self.assertEqual(CommunicationType.objects.filter(org=world.org).count(), 9)
        self.assertEqual(
            CommunicationType.objects.get(org=world.org, name="Oficio").response_days, 5
        )

    def test_only_the_administration_receives_the_section(self) -> None:
        world = corr_world()
        grant = SectionGrant.objects.get(user=world.admin, section=Section.CORRESPONDENCE)
        self.assertEqual((grant.role, grant.scope), (SectionRole.MANAGER, AccessScope.ORGANIZATION))
        supervisor = make_user(world.org, username="super-x", role=Role.SUPERVISOR)
        self.assertFalse(
            SectionGrant.objects.filter(user=supervisor, section=Section.CORRESPONDENCE).exists()
        )

    def test_octet_stream_is_a_blob_choice_but_not_a_phone_mime(self) -> None:
        from suno.attachments.validation import allowed_mime_types

        self.assertIn(OCTET_STREAM, dict(Blob._meta.get_field("mime").choices or []))
        self.assertNotIn(OCTET_STREAM, allowed_mime_types())


@skip_without_db
class ConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def rejected(self, model: type[models.Model], **values: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            model._default_manager.create(**values)

    def communication(self, **overrides: Any) -> Communication:
        w = self.w
        values: dict[str, Any] = {
            "org": w.org,
            "project": w.project,
            "direction": "IN",
            "year": 2026,
            "sequence": 1,
            "filing_number": "OB-1-E-2026-0001",
            "type": w.oficio,
            "subject": "Solicitud de información",
            "document_date": TODAY,
            "received_on": TODAY,
            "sender_entity": w.supervisor,
            "requires_response": True,
            "response_due_on": date(2026, 4, 8),
            "registered_by": w.admin,
        }
        values.update(overrides)
        return Communication.objects.create(**values)

    def test_entity_terms_come_in_pairs_and_in_range(self) -> None:
        w = self.w
        for days, kind in ((5, None), (None, "business"), (0, "business"), (121, "calendar")):
            with self.subTest(days=days, kind=kind):
                self.rejected(
                    CorrespondenceEntity, org=w.org, name=f"E {days} {kind}", created_by=w.admin,
                    inbound_response_days=days, inbound_day_kind=kind,
                )  # fmt: skip
        CorrespondenceEntity.objects.create(
            org=w.org, name="Con plazo", created_by=w.admin, outbound_response_days=120,
            outbound_day_kind="calendar",
        )  # fmt: skip

    def test_entity_names_are_unique_ignoring_case(self) -> None:
        self.rejected(
            CorrespondenceEntity, org=self.w.org, name="interventoría xyz", created_by=self.w.admin
        )

    def test_contact_emails(self) -> None:
        w = self.w
        base = {"org": w.org, "entity": w.supervisor, "created_by": w.admin}
        self.rejected(CorrespondenceContact, name="Mayúsculas", email="Ana2@x.com", **base)
        self.rejected(CorrespondenceContact, name="Repetido", email="ana@interventoria.com", **base)
        CorrespondenceContact.objects.create(
            name="Inactivo", email="ana@interventoria.com", is_active=False, **base
        )
        CorrespondenceContact.objects.create(name="Sin correo 1", **base)
        CorrespondenceContact.objects.create(name="Sin correo 2", **base)

    def test_type_and_project_terms(self) -> None:
        w = self.w
        self.rejected(
            CommunicationType, org=w.org, name="A", requires_response=False, response_days=5
        )
        self.rejected(
            CommunicationType, org=w.org, name="B", requires_response=True, response_days=0
        )
        self.rejected(CommunicationType, org=w.org, name="C", response_day_kind="weeks")
        ProjectCommunicationTerm.objects.create(
            org=w.org, project=w.project, type=w.oficio, requires_response=True, response_days=5,
            response_day_kind="calendar", updated_by=w.admin,
        )  # fmt: skip
        self.rejected(
            ProjectCommunicationTerm, org=w.org, project=w.project, type=w.oficio,
            requires_response=False, updated_by=w.admin,
        )  # fmt: skip

    def test_communication_rules(self) -> None:
        w = self.w
        self.communication()
        cases: dict[str, dict[str, Any]] = {
            "sequence repeated": {"filing_number": "OB-1-E-2026-9999"},
            "filing repeated": {"sequence": 2},
            "due without response": {
                "sequence": 3, "filing_number": "x3", "requires_response": False,
            },
            "response without due": {"sequence": 4, "filing_number": "x4", "response_due_on": None},
            "inbound without sender": {"sequence": 5, "filing_number": "x5", "sender_entity": None},
            "outbound with sender": {"sequence": 6, "filing_number": "x6", "direction": "OUT"},
            "http link": {"sequence": 7, "filing_number": "x7", "source_url": "http://mail.x/1"},
            "close without reason": {
                "sequence": 8, "filing_number": "x8", "closed_without_response_at": timezone.now(),
                "closed_without_response_by": w.admin,
            },
            "void without who": {
                "sequence": 9, "filing_number": "x9", "voided_at": timezone.now(),
                "void_reason": "Duplicada.",
            },
        }  # fmt: skip
        for label, overrides in cases.items():
            with self.subTest(label), self.assertRaises(IntegrityError), transaction.atomic():
                self.communication(**overrides)

    def test_recipients_responses_and_files(self) -> None:
        w = self.w
        request = self.communication()
        answer = self.communication(
            direction="OUT", sequence=1, filing_number="OB-1-S-2026-0001", sender_entity=None,
            requires_response=False, response_due_on=None,
        )  # fmt: skip
        link = {"org": w.org, "communication": answer}
        CommunicationRecipientEntity.objects.create(
            entity=w.supervisor, role="to", is_primary=True, **link
        )
        self.rejected(
            CommunicationRecipientEntity, entity=w.supplier, role="to", is_primary=True, **link
        )
        self.rejected(
            CommunicationRecipientEntity, entity=w.supplier, role="cc", is_primary=True, **link
        )
        self.rejected(CommunicationRecipientEntity, entity=w.supervisor, role="cc", **link)
        self.rejected(
            CommunicationResponse, org=w.org, request=request, response=request, created_by=w.admin
        )
        digest = hashlib.sha256(b"x").hexdigest()
        blob = Blob.objects.create(
            sha256=digest,
            size=1,
            mime=OCTET_STREAM,
            bucket_key=f"blobs/{digest[:2]}/{digest[2:4]}/{digest}",
        )
        files = {"org": w.org, "communication": request, "blob": blob, "created_by": w.admin}
        CommunicationFile.objects.create(role="original", file_name="a.eml", size=1, **files)
        self.rejected(CommunicationFile, role="original", file_name="b.eml", size=1, **files)
        self.rejected(CommunicationFile, role="attachment", file_name="c.pdf", size=0, **files)

    def test_the_prefix_only_takes_upper_letters_digits_and_dashes(self) -> None:
        Project.objects.filter(pk=self.w.project.pk).update(correspondence_prefix="OB-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.filter(pk=self.w.project.pk).update(correspondence_prefix="ob 1")
