"""Informe de excepciones del mes (spec 2.7)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date, timedelta
from decimal import Decimal

from django.test import TestCase

from suno.closing import report, services
from suno.core.models import CostScope, EquipmentUsage, PeriodSnapshot, Trip
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs import services as cost_services
from suno.costs.tests.factories import entry, equipment, item, support_blob, trip, usage
from suno.matrix.tests.factories import quantity_record, quantity_row

from .factories import MARCH, TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

D = Decimal


@skip_without_db
class ExceptionsReportTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.reviewer = self.cw.ctx(self.cw.world.supervisor)
        services.close_period(self.reviewer, self.project, MARCH)

    def approve_march_draft(
        self, amount: str = "80000.00", day: date = date(2026, 3, 20)
    ) -> object:
        # Directo en 2.1 (como `ClosingWorld.cost`): mueve el "AC directo" de la obra.
        draft = entry(self.cw.world, amount=amount, day=day,
                      scope=CostScope.ITEM, items=(self.cw.concrete,),
                      chapter=item(self.cw.budget, "2"),
                      attachment=support_blob(), created_by=self.cw.contributor,
                      description="Factura tardía")  # fmt: skip
        return cost_services.approve(self.reviewer, self.project, draft.pk)

    def test_late_entries(self) -> None:
        self.approve_march_draft()
        found = report.late_entries(self.cw.ctx(), self.project, MARCH)
        self.assertEqual(
            [(row.description, row.amount, row.document_date, row.incurred_on, row.decided_by,
              row.automatic) for row in found],
            [("Factura tardía", D("80000.00"), date(2026, 3, 20), date(2026, 4, 1),
              self.cw.world.supervisor.username, False)],
        )  # fmt: skip

    def test_a_late_entry_dated_before_the_first_close_is_in_that_close(self) -> None:
        """Febrero no tiene cierre: lo tardío con fecha de febrero sale en el informe de marzo,
        el primer mes cerrado (la guardia lo trata como cerrado, spec 2.3)."""
        self.approve_march_draft(day=date(2026, 2, 10))
        found = report.late_entries(self.cw.ctx(), self.project, MARCH)
        self.assertEqual(
            [(row.document_date, row.incurred_on) for row in found],
            [(date(2026, 2, 10), date(2026, 4, 1))],
        )

    def test_automatic_costs_registered_after_the_close_are_listed(self) -> None:
        """⚑D6: no se corren; se informan."""
        usage(self.cw.world, equipment(self.cw.world), date(2026, 3, 25), "200000.00")
        found = report.late_entries(self.cw.ctx(), self.project, MARCH)
        self.assertEqual([(row.automatic, row.amount, row.incurred_on) for row in found],
                         [(True, D("200000.00"), date(2026, 3, 25))])  # fmt: skip

    def test_trip_created_after_the_close_is_listed(self) -> None:
        """⚑D6: los viajes se detectan por fecha de creación."""
        made = trip(self.cw.world, date(2026, 3, 25), "300000.00")
        found = report.late_entries(self.cw.ctx(), self.project, MARCH)
        self.assertEqual(
            [(row.automatic, row.kind, row.amount, row.incurred_on, row.description)
             for row in found],
            [(True, "Transporte de terceros", D("300000.00"), date(2026, 3, 25),
              f"Viaje {made.number} · Gravas")],
        )  # fmt: skip

    def test_automatic_costs_created_before_the_close_are_not_listed(self) -> None:
        first_close = PeriodSnapshot.objects.get().taken_at
        before = first_close - timedelta(days=1)
        old_usage = usage(self.cw.world, equipment(self.cw.world), date(2026, 3, 25), "200000.00")
        old_trip = trip(self.cw.world, date(2026, 3, 26), "300000.00")
        EquipmentUsage.objects.filter(pk=old_usage.pk).update(created_at=before, updated_at=before)
        Trip.objects.filter(pk=old_trip.pk).update(created_at=before)
        self.assertEqual(report.late_entries(self.cw.ctx(), self.project, MARCH), [])

    def test_changes_during_a_reopening(self) -> None:
        services.reopen_period(self.cw.ctx(), self.project, MARCH, "Faltaba una factura")
        self.approve_march_draft("50000.00")  # entra con su fecha: el mes está abierto
        services.close_period(self.reviewer, self.project, MARCH)
        windows = report.reopen_windows(self.cw.ctx(), self.project, MARCH)
        self.assertEqual(len(windows), 1)
        window = windows[0]
        self.assertEqual((window.version, window.reason), (1, "Faltaba una factura"))
        self.assertEqual([row.amount for row in window.entries], [D("50000.00")])
        changes = {change.label: change for change in window.differences}
        self.assertEqual((changes["AC directo"].before, changes["AC directo"].after,
                          changes["AC directo"].delta),
                         (D("600000.00"), D("650000.00"), D("50000.00")))  # fmt: skip
        self.assertNotIn("BAC", changes)  # sin cambio: no se lista

    def test_ev_validated_late(self) -> None:
        # Un registro de marzo (mismo calendario que `closing_world`) validado después del cierre.
        self.cw.world.approve(
            quantity_record(self.cw.world, 5, quantity_row(self.cw.concrete, "1"))
        )
        current = PeriodSnapshot.objects.get(superseded_at__isnull=True)
        found = report.ev_differences(self.cw.ctx(), self.project, MARCH, current.data)
        assert found is not None
        self.assertEqual((found.snapshot, found.now, found.delta),
                         (D("900000.00"), D("1350000.00"), D("450000.00")))  # fmt: skip
        self.assertEqual([row.delta for row in found.items], [D("450000.00")])

    def test_no_late_ev_no_items(self) -> None:
        current = PeriodSnapshot.objects.get(superseded_at__isnull=True)
        found = report.ev_differences(self.cw.ctx(), self.project, MARCH, current.data)
        assert found is not None
        self.assertEqual((found.delta, found.items), (D("0.00"), ()))
