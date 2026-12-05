"""Modelos del cierre (spec 1): restricciones de la BD y la foto inmutable."""

from __future__ import annotations

import unittest
from datetime import date

from django.db import IntegrityError, ProgrammingError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.core.models import (
    BudgetVersion,
    CostEntry,
    PeriodClose,
    PeriodSnapshot,
    PeriodSnapshotBudgetVersion,
    PeriodStatus,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import MARCH, closing_world, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class PeriodCloseConstraintTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()

    def make(self, **fields: object) -> PeriodClose:
        values: dict[str, object] = {
            "org": self.cw.world.org,
            "project": self.cw.project,
            "month": MARCH,
        }
        values.update(fields)
        return PeriodClose.objects.create(**values)

    def test_a_new_row_starts_open_without_version(self) -> None:
        period = self.make()
        self.assertEqual((period.status, period.version), (PeriodStatus.OPEN, 0))

    def test_month_is_the_first_day(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(month=date(2026, 3, 2))

    def test_one_row_per_project_and_month(self) -> None:
        self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make()

    def test_closed_needs_who_when_and_a_version(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(status=PeriodStatus.CLOSED, version=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(
                status=PeriodStatus.CLOSED,
                closed_at=timezone.now(),
                closed_by=self.cw.world.admin,
            )

    def test_reopened_needs_who_and_a_reason(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(reopened_at=timezone.now(), reopened_by=self.cw.world.admin)


@skip_without_db
class PeriodSnapshotTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()
        self.snapshot = stored_snapshot(self.cw, MARCH, project_flow("100", "50"))

    def test_one_current_version_per_month(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            PeriodSnapshot.objects.create(
                org=self.cw.world.org,
                period=self.snapshot.period,
                version=2,
                taken_at=timezone.now(),
                taken_by=self.cw.world.admin,
                calc_version="7a.1",
                data={},
                fingerprint="0" * 64,
            )

    def test_the_database_refuses_to_change_or_delete_a_snapshot(self) -> None:
        with (
            self.assertRaisesMessage(ProgrammingError, "solo se marca como reemplazada"),
            transaction.atomic(),
        ):
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(data={"otra": "cosa"})
        with (
            self.assertRaisesMessage(ProgrammingError, "period_snapshot es inmutable: no se borra"),
            transaction.atomic(),
        ):
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).delete()

    def test_superseding_once_is_the_only_allowed_change(self) -> None:
        PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(
            superseded_at=timezone.now(), reopen_reason="Faltaba una factura"
        )
        with (
            self.assertRaisesMessage(ProgrammingError, "period_snapshot ya está reemplazada"),
            transaction.atomic(),
        ):
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(reopen_reason="Otro motivo")

    def test_superseded_needs_its_reason(self) -> None:
        # El disparador (BEFORE) lo rechaza antes que el CHECK. Su `RAISE EXCEPTION` (SQLSTATE
        # P0001) llega con psycopg 3 como ProgrammingError, no como IntegrityError.
        with (
            self.assertRaisesMessage(ProgrammingError, "period_snapshot reemplazada sin motivo"),
            transaction.atomic(),
        ):
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(superseded_at=timezone.now())


@skip_without_db
class SnapshotBudgetVersionTests(TestCase):
    """Las versiones de presupuesto de la foto (⚑D3): tabla intermedia con organización,
    inmutable como la foto."""

    def setUp(self) -> None:
        self.cw = closing_world()
        self.snapshot = stored_snapshot(self.cw, MARCH, project_flow("100", "50"))
        self.version = BudgetVersion.objects.filter(budget=self.cw.budget).first()
        self.link = PeriodSnapshotBudgetVersion.objects.create(
            org=self.cw.world.org, snapshot=self.snapshot, budget_version=self.version
        )

    def test_the_snapshot_lists_its_budget_versions(self) -> None:
        self.assertEqual(list(self.snapshot.budget_versions.all()), [self.version])
        self.assertEqual(self.link.org_id, self.cw.world.org.pk)

    def test_one_row_per_snapshot_and_version(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            PeriodSnapshotBudgetVersion.objects.create(
                org=self.cw.world.org, snapshot=self.snapshot, budget_version=self.version
            )

    def test_the_database_refuses_to_change_or_delete_a_link(self) -> None:
        message = "period_snapshot_budget_version es inmutable"
        with self.assertRaisesMessage(ProgrammingError, message), transaction.atomic():
            PeriodSnapshotBudgetVersion.objects.filter(pk=self.link.pk).update(
                budget_version=self.version
            )
        with self.assertRaisesMessage(ProgrammingError, message), transaction.atomic():
            PeriodSnapshotBudgetVersion.objects.filter(pk=self.link.pk).delete()


@skip_without_db
class DocumentDateTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()

    def test_document_date_is_before_the_applied_date(self) -> None:
        late = self.cw.cost("100.00", date(2026, 4, 1), document_date=date(2026, 3, 20))
        self.assertTrue(late.is_late)
        self.assertFalse(self.cw.cost("100.00", date(2026, 4, 2)).is_late)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CostEntry.objects.filter(pk=late.pk).update(document_date=date(2026, 4, 1))
