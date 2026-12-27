"""Guardia de fechas (spec 2.3): con BD, dentro de la transacción."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from suno.closing import dates
from suno.core.models import (
    CostDocumentType,
    CostEntry,
    CostKind,
    CostScope,
    CostStatus,
    PeriodClose,
    PeriodStatus,
    Project,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.materials import common

from .factories import APRIL, FEBRUARY, MARCH, TODAY, closing_world, mark_closed

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class GuardTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.ctx = self.cw.ctx()

    def unsaved(self, day: date) -> CostEntry:
        return CostEntry(
            org_id=self.cw.world.org.pk,
            project=self.cw.project,
            incurred_on=day,
            kind=CostKind.OTHER,
            description="x",
            amount=Decimal("1.00"),
            document_type=CostDocumentType.OTHER,
            scope=CostScope.INDIRECT,
            status=CostStatus.APPROVED,
        )

    def effective(self, day: date) -> tuple[date, date | None]:
        with transaction.atomic():
            return dates.effective_date(self.ctx, self.cw.project, day)

    def test_open_month_keeps_the_date(self) -> None:
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))

    def test_closed_months_move_to_the_first_open_day(self) -> None:
        mark_closed(self.cw.world, MARCH)
        mark_closed(self.cw.world, APRIL)
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 5, 1), date(2026, 3, 20)))

    def test_a_date_before_the_first_close_moves_after_the_last_closed_month(self) -> None:
        """Movimiento fechado antes del primer cierre que se aprueba después de cerrar: el mes no
        tiene fila, pero cambiaría el acumulado de la foto de marzo."""
        mark_closed(self.cw.world, MARCH)
        self.assertEqual(self.effective(date(2026, 2, 10)), (APRIL, date(2026, 2, 10)))
        self.assertEqual(self.effective(date(2025, 7, 1)), (APRIL, date(2025, 7, 1)))

    def test_a_gap_between_closed_months_counts_as_closed(self) -> None:
        """Hueco (febrero y abril cerrados, marzo sin cerrar): marzo va después de abril, no a
        un mes detrás de uno cerrado."""
        mark_closed(self.cw.world, FEBRUARY)
        mark_closed(self.cw.world, APRIL)
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 5, 1), date(2026, 3, 20)))
        self.assertEqual(self.effective(date(2026, 2, 5)), (date(2026, 5, 1), date(2026, 2, 5)))
        self.assertEqual(self.effective(date(2026, 5, 2)), (date(2026, 5, 2), None))

    def test_a_reopened_month_is_open(self) -> None:
        mark_closed(self.cw.world, FEBRUARY)
        mark_closed(self.cw.world, MARCH)
        PeriodClose.objects.filter(month=MARCH).update(
            status=PeriodStatus.OPEN,
            reopened_at=timezone.now(),
            reopened_by=self.cw.world.admin,
            reopen_reason="Faltaba una factura",
        )
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))
        self.assertEqual(self.effective(date(2026, 2, 20)), (MARCH, date(2026, 2, 20)))

    def test_another_project_closing_does_not_count(self) -> None:
        mark_closed(closing_world("Otra").world, MARCH)
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))

    def test_another_project_of_the_same_org_does_not_count(self) -> None:
        """El filtro es por obra, no solo por organización."""
        world = self.cw.world
        other = Project.objects.create(org=world.org, name="Obra 2", created_by=world.admin)
        PeriodClose.objects.create(
            org=world.org,
            project=other,
            month=MARCH,
            status=PeriodStatus.CLOSED,
            closed_at=timezone.now(),
            closed_by=world.admin,
            version=1,
        )
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))
        with transaction.atomic():
            moved = dates.effective_date(self.ctx, other, date(2026, 3, 20))
        self.assertEqual(moved, (APRIL, date(2026, 3, 20)))

    def test_stamp_entries_moves_in_place_and_counts_the_late_ones(self) -> None:
        mark_closed(self.cw.world, MARCH)
        rows = [
            self.unsaved(date(2026, 3, 31)),
            self.unsaved(date(2026, 4, 2)),
            self.unsaved(date(2026, 1, 15)),  # antes del primer cierre: también tardío
        ]
        with transaction.atomic():
            self.assertEqual(dates.stamp_entries(self.ctx, self.cw.project, rows), 2)
        self.assertEqual((rows[0].incurred_on, rows[0].document_date), (APRIL, date(2026, 3, 31)))
        self.assertEqual((rows[1].incurred_on, rows[1].document_date), (date(2026, 4, 2), None))
        self.assertEqual((rows[2].incurred_on, rows[2].document_date), (APRIL, date(2026, 1, 15)))

    def test_stamping_twice_keeps_the_original_date(self) -> None:
        mark_closed(self.cw.world, MARCH)
        row = self.unsaved(date(2026, 3, 31))
        with transaction.atomic():
            dates.stamp_entries(self.ctx, self.cw.project, [row])
            dates.stamp_entries(self.ctx, self.cw.project, [row])
        self.assertEqual((row.incurred_on, row.document_date), (APRIL, date(2026, 3, 31)))

    def test_the_guard_locks_the_project_itself(self) -> None:
        """La guardia toma ella misma el bloqueo del proyecto (idempotente si el camino ya lo
        tomó): el registro de caminos no depende de revisar a mano que cada uno bloquee."""
        with mock.patch.object(common, "lock_project", wraps=common.lock_project) as lock:
            with transaction.atomic():
                common.lock_project(self.ctx, self.cw.project)  # el camino ya lo tenía
                dates.effective_date(self.ctx, self.cw.project, date(2026, 3, 20))
                dates.stamp_entries(self.ctx, self.cw.project, [self.unsaved(date(2026, 3, 1))])
                dates.stamp_entries(self.ctx, self.cw.project, [])  # nada que escribir
        self.assertEqual(lock.call_count, 3)
        for call in lock.call_args_list:
            self.assertEqual(call.args, (self.ctx, self.cw.project))

    def test_outside_a_transaction_is_a_programming_error(self) -> None:
        # `TestCase` envuelve cada prueba en una transacción: se simula que no la hay.
        with mock.patch.object(dates, "_in_transaction", return_value=False):
            with self.assertRaises(RuntimeError):
                dates.effective_date(self.ctx, self.cw.project, date(2026, 3, 20))
            with self.assertRaises(RuntimeError):
                dates.stamp_entries(self.ctx, self.cw.project, [self.unsaved(date(2026, 3, 1))])
            # También con la lista vacía: el error de programación no depende de los datos.
            with self.assertRaises(RuntimeError):
                dates.stamp_entries(self.ctx, self.cw.project, [])

    def test_notice_and_closed_notice(self) -> None:
        self.assertEqual(dates.late_notice(self.ctx, self.cw.project, date(2026, 3, 20)), "")
        self.assertEqual(dates.closed_notice(self.ctx, self.cw.project), "")
        mark_closed(self.cw.world, MARCH)
        self.assertEqual(
            dates.late_notice(self.ctx, self.cw.project, date(2026, 3, 20)),
            "El mes Mar-2026 está cerrado; este movimiento quedará con fecha 01/04/2026.",
        )
        # Antes del primer cierre también cuenta como cerrado.
        self.assertEqual(
            dates.late_notice(self.ctx, self.cw.project, date(2026, 2, 20)),
            "El mes Feb-2026 está cerrado; este movimiento quedará con fecha 01/04/2026.",
        )
        self.assertEqual(
            dates.closed_notice(self.ctx, self.cw.project),
            "Meses cerrados hasta Mar-2026. Al aprobar, un gasto con fecha de Mar-2026 o "
            "anterior queda con fecha 01/04/2026.",
        )
