"""Correspondencia C1, spec 1.2, 1.3 y 2.3: tipos, plazos de la obra, prefijo y plazo."""

from __future__ import annotations

import unittest

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, TestCase

from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Project,
    ProjectCommunicationTerm,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.catalog import (
    TypeData,
    clear_project_term,
    create_type,
    default_prefix,
    effective_prefix,
    resolve_term,
    set_prefix,
    set_project_term,
    update_type,
)
from suno.correspondence.common import CorrespondenceRejected

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class PrefixTests(SimpleTestCase):
    def test_default_prefix(self) -> None:
        cases = {"OB-1": "OB-1", "ob 1": "OB-1", "": "PRY", "--": "PRY", "Vía Ñandú 2": "V-A-AND-2",
                 "X" * 30: "X" * 20}  # fmt: skip
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertEqual(default_prefix(code), expected)

    def test_effective_prefix(self) -> None:
        self.assertEqual(effective_prefix(Project(code="ob-1")), "OB-1")
        self.assertEqual(effective_prefix(Project(code="ob-1", correspondence_prefix="INT")), "INT")


@skip_without_db
class TypeTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_create_and_update(self) -> None:
        ctx = self.w.ctx()
        kind = create_type(ctx, TypeData("Circular", True, 5, "calendar"))
        self.assertEqual((kind.response_days, kind.response_day_kind), (5, "calendar"))
        update_type(ctx, kind.pk, TypeData("Circular", False, None, "business", is_active=False))
        kind.refresh_from_db()
        self.assertEqual((kind.requires_response, kind.is_active), (False, False))
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        self.assertLessEqual(
            {AuditAction.COMMUNICATION_TYPE_CREATED, AuditAction.COMMUNICATION_TYPE_UPDATED},
            actions,
        )

    def test_rules(self) -> None:
        ctx = self.w.ctx()
        for data in (
            TypeData("oficio", True, 10),  # nombre repetido
            TypeData("Aviso", False, 5),  # informativo con plazo
            TypeData("Aviso", True, 121),
            TypeData("", True, 5),
        ):
            with self.subTest(data=data), self.assertRaises(CorrespondenceRejected):
                create_type(ctx, data)

    def test_only_the_manager(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_type(self.w.ctx(self.w.contributor), TypeData("Aviso", False, None))


@skip_without_db
class ProjectTermTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_set_and_clear(self) -> None:
        ctx = self.w.ctx()
        set_project_term(ctx, self.w.project, self.w.oficio.pk, requires_response=True, days=5,
                         kind="calendar")  # fmt: skip
        term = ProjectCommunicationTerm.objects.get(project=self.w.project, type=self.w.oficio)
        self.assertEqual((term.response_days, term.response_day_kind), (5, "calendar"))
        set_project_term(ctx, self.w.project, self.w.oficio.pk, requires_response=False,
                         days=None, kind="business")  # fmt: skip
        clear_project_term(ctx, self.w.project, self.w.oficio.pk)
        self.assertFalse(ProjectCommunicationTerm.objects.exists())
        events = AuditEvent.objects.filter(action=AuditAction.CORRESPONDENCE_TERM_CHANGED)
        self.assertEqual(events.count(), 3)
        self.assertIsNone(events.order_by("created_at").last().metadata["after"])

    def test_only_the_manager(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_project_term(self.w.ctx(self.w.contributor), self.w.project, self.w.oficio.pk,
                             requires_response=True, days=5, kind="business")  # fmt: skip

    def test_an_informative_term_has_no_days(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk,
                             requires_response=False, days=5, kind="business")  # fmt: skip


@skip_without_db
class ResolveTermTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()
        CorrespondenceEntity.objects.filter(pk=self.w.supervisor.pk).update(
            inbound_response_days=5, inbound_day_kind="calendar",
            outbound_response_days=3, outbound_day_kind="business",
        )  # fmt: skip
        self.w.supervisor.refresh_from_db()

    def test_inbound_uses_the_inbound_term_of_the_sender(self) -> None:
        term = resolve_term(self.w.ctx(), self.w.project, self.w.oficio, "IN", self.w.supervisor)
        self.assertEqual(term.label, "5 días calendario — plazo de la entidad Interventoría XYZ")

    def test_outbound_uses_the_outbound_term_of_the_recipient(self) -> None:
        term = resolve_term(self.w.ctx(), self.w.project, self.w.oficio, "OUT", self.w.supervisor)
        self.assertEqual((term.days, term.kind), (3, "business"))

    def test_the_project_over_the_type_and_the_entity_over_both(self) -> None:
        set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk, requires_response=True,
                         days=7, kind="calendar")  # fmt: skip
        ctx = self.w.ctx()
        self.assertEqual(resolve_term(ctx, self.w.project, self.w.oficio, "IN", None).days, 7)
        self.assertEqual(
            resolve_term(ctx, self.w.other_project, self.w.oficio, "IN", None).days, 10
        )
        term = resolve_term(ctx, self.w.project, self.w.oficio, "IN", self.w.supervisor)
        self.assertEqual(term.days, 5)

    def test_the_project_turns_off_the_response(self) -> None:
        set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk, requires_response=False,
                         days=None, kind="business")  # fmt: skip
        term = resolve_term(self.w.ctx(), self.w.project, self.w.oficio, "IN", self.w.supervisor)
        self.assertFalse(term.requires_response)

    def test_an_informative_type_stays_informative(self) -> None:
        term = resolve_term(self.w.ctx(), self.w.project, self.w.informe, "IN", self.w.supervisor)
        self.assertFalse(term.requires_response)


@skip_without_db
class SetPrefixTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_set_while_there_are_no_communications(self) -> None:
        set_prefix(self.w.ctx(), self.w.project, " int-01 ")
        self.w.project.refresh_from_db()
        self.assertEqual(self.w.project.correspondence_prefix, "INT-01")
        event = AuditEvent.objects.get(action=AuditAction.CORRESPONDENCE_PREFIX_CHANGED)
        self.assertEqual(event.metadata, {"before": "OB-1", "after": "INT-01"})

    def test_bad_prefixes(self) -> None:
        for prefix in ("", "-AB", "AB CD", "Ñ", "A" * 21):
            with self.subTest(prefix=prefix), self.assertRaises(CorrespondenceRejected):
                set_prefix(self.w.ctx(), self.w.project, prefix)

    def test_fixed_once_there_are_communications(self) -> None:
        Communication.objects.create(
            org=self.w.org, project=self.w.project, direction="IN", year=2026, sequence=1,
            filing_number="OB-1-E-2026-0001", type=self.w.informe, subject="x",
            document_date=TODAY, received_on=TODAY, sender_entity=self.w.supervisor,
            requires_response=False, registered_by=self.w.admin,
        )  # fmt: skip
        with self.assertRaises(CorrespondenceRejected) as caught:
            set_prefix(self.w.ctx(), self.w.project, "INT")
        self.assertIn("quedó fijo", caught.exception.errors[0])

    def test_only_the_manager(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_prefix(self.w.ctx(self.w.contributor), self.w.project, "INT")
        self.assertEqual(CommunicationType.objects.filter(org=self.w.org).count(), 9)
