"""Cerrar y reabrir (spec 2.4, 2.5 y 4 "Versiones" y "Permisos")."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.closing import services, snapshot
from suno.closing.services import ClosingRejected
from suno.core.access import AccessScope, SectionRole
from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    CostEntry,
    CostStatus,
    Organization,
    PeriodClose,
    PeriodSnapshot,
    PeriodSnapshotBudgetVersion,
    PeriodStatus,
    Project,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs import services as cost_services
from suno.costs.tests.factories import entry, grant_costs, support_blob
from suno.matrix.importer import current_versions

from .factories import APRIL, FEBRUARY, MARCH, TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CloseTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.reviewer = self.cw.ctx(self.cw.world.supervisor)
        self.manager = self.cw.ctx()

    def close(self, month: date = MARCH, ctx: Any = None) -> PeriodSnapshot:
        return services.close_period(ctx or self.reviewer, self.project, month)

    def test_budget_versions_are_read_before_the_control_is_loaded(self) -> None:
        # M2: la foto se calcula con las versiones que guarda en budget_versions; leerlas antes
        # del cargador evita que una versión aplicada entre las dos lecturas las descuadre.
        calls: list[str] = []
        real_versions, real_load = services.current_versions, services.load_control_input

        def versions(*args: Any, **kwargs: Any) -> Any:
            calls.append("versions")
            return real_versions(*args, **kwargs)

        def load(*args: Any, **kwargs: Any) -> Any:
            calls.append("load")
            return real_load(*args, **kwargs)

        with (
            mock.patch.object(services, "current_versions", side_effect=versions),
            mock.patch.object(services, "load_control_input", side_effect=load),
        ):
            self.close()
        self.assertEqual(calls, ["versions", "load"])

    def test_the_snapshot_keeps_the_cash_flow_at_the_end_of_the_month(self) -> None:
        """Spec 2.6: calculado al 31/03 (no hoy). Sin trabajo pendiente: el ETC en abril."""
        cashflow = self.close().data["cashflow"]
        self.assertEqual((cashflow["payment_days"], cashflow["cut"], cashflow["etc"]),
                         (30, "2026-03-31", "1800000.00"))  # fmt: skip
        self.assertEqual(
            cashflow["months"],
            [{"month": "2026-04-01", "caused": "600000.00", "advances": "0.00",
              "retentions": "0.00", "future": "1800000.00", "total": "2400000.00"}],
        )  # fmt: skip

    def test_the_snapshot_uses_the_payment_days_of_the_organization(self) -> None:
        Organization.objects.filter(pk=self.cw.world.org.pk).update(payment_days=0)
        months = self.close().data["cashflow"]["months"]
        self.assertEqual(months[0]["month"], "2026-03-01")

    def test_closing_takes_version_one_and_records_it(self) -> None:
        taken = self.close()
        period = PeriodClose.objects.get(project=self.project, month=MARCH)
        self.assertEqual((period.status, period.version, period.closed_by),
                         (PeriodStatus.CLOSED, 1, self.cw.world.supervisor))  # fmt: skip
        self.assertEqual((taken.version, taken.calc_version), (1, "7b.1"))
        self.assertEqual(taken.fingerprint, snapshot.fingerprint(taken.data))
        self.assertEqual(taken.data["project"]["ac_direct"], "600000.00")
        versions = set(current_versions(self.cw.ctx(), self.project))
        self.assertTrue(versions)
        self.assertEqual(set(taken.budget_versions.all()), versions)
        self.assertEqual(
            sorted(taken.data["meta"]["budget_versions"]), sorted(str(v.pk) for v in versions)
        )
        links = PeriodSnapshotBudgetVersion.objects.filter(snapshot=taken)
        self.assertEqual({link.org_id for link in links}, {self.cw.world.org.pk})
        event = AuditEvent.objects.get(action=AuditAction.PERIOD_CLOSED)
        self.assertEqual(
            (event.target, event.metadata["month"], event.metadata["version"],
             event.metadata["fingerprint"]),
            (f"period:{period.pk}", "2026-03-01", 1, taken.fingerprint),
        )  # fmt: skip

    def test_the_month_values_follow_the_previous_snapshot(self) -> None:
        self.close()
        self.cw.cost("300000.00", date(2026, 4, 5))
        april = self.close(APRIL)
        self.assertEqual(
            (april.data["project"]["ac_direct"], april.data["project"]["ac_direct_month"]),
            ("900000.00", "300000.00"),
        )

    def test_blockers_refuse_to_close(self) -> None:
        entry(self.cw.world, day=date(2026, 3, 20), description="Arena sin factura")
        with self.assertRaises(ClosingRejected) as raised:
            self.close()
        self.assertIn("Borrador del libro: Arena sin factura (20/03/2026)", raised.exception.errors)
        self.assertFalse(PeriodSnapshot.objects.exists())
        self.assertFalse(PeriodClose.objects.exists())

    def test_order_current_month_and_already_closed(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.close(APRIL)  # marzo abierto
        with self.assertRaises(ClosingRejected):
            self.close(date(2026, 5, 1))  # mes en curso
        self.close()
        with self.assertRaises(ClosingRejected) as raised:
            self.close()
        self.assertEqual(raised.exception.errors, ["Mar-2026 ya está cerrado."])
        self.assertEqual(PeriodSnapshot.objects.count(), 1)

    def test_a_month_before_the_first_activity_is_refused(self) -> None:
        """⚑D9 "Rechazar meses previos": sin foto en cero de febrero."""
        with self.assertRaises(ClosingRejected) as raised:
            self.close(FEBRUARY)
        self.assertEqual(
            raised.exception.errors,
            ["No se puede cerrar Feb-2026: el primer mes con actividad de la obra es Mar-2026."],
        )
        self.assertFalse(PeriodClose.objects.exists())

    def test_a_day_that_is_not_the_first_is_refused(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.close(date(2026, 3, 2))

    def test_who_closes(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.close(ctx=self.cw.ctx(self.cw.contributor))
        with self.assertRaises(PermissionDenied):
            self.close(ctx=self.cw.ctx(self.cw.viewer))
        self.assertEqual(self.close(ctx=self.manager).version, 1)

    def test_permission_is_checked_again_under_the_lock(self) -> None:
        # Concedido antes del bloqueo y retirado al mirarlo otra vez: no se cierra nada.
        with (
            mock.patch.object(services, "can_close_period", side_effect=[True, False]),
            self.assertRaises(PermissionDenied),
        ):
            self.close()
        self.assertFalse(PeriodClose.objects.exists())


@skip_without_db
class ReopenTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.reviewer = self.cw.ctx(self.cw.world.supervisor)
        self.manager = self.cw.ctx()
        self.first = services.close_period(self.reviewer, self.project, MARCH)

    def reopen(self, month: date = MARCH, reason: str = "Faltaba una factura",
               ctx: Any = None) -> PeriodClose:  # fmt: skip
        return services.reopen_period(ctx or self.manager, self.project, month, reason)

    def test_reopen_and_close_again_makes_version_two_and_keeps_one(self) -> None:
        data, fingerprint = self.first.data, self.first.fingerprint
        period = self.reopen()
        self.assertEqual((period.status, period.reopen_reason),
                         (PeriodStatus.OPEN, "Faltaba una factura"))  # fmt: skip
        self.cw.cost("50000.00", date(2026, 3, 25))  # entra con su fecha: marzo está abierto
        second = services.close_period(self.reviewer, self.project, MARCH)
        first = PeriodSnapshot.objects.get(pk=self.first.pk)
        self.assertEqual((first.data, first.fingerprint), (data, fingerprint))
        self.assertEqual(first.reopen_reason, "Faltaba una factura")
        self.assertIsNotNone(first.superseded_at)
        self.assertEqual((second.version, second.data["project"]["ac_direct"]),
                         (2, "650000.00"))  # fmt: skip
        self.assertEqual(PeriodClose.objects.get(month=MARCH).version, 2)
        self.assertEqual(set(second.budget_versions.all()), set(first.budget_versions.all()))
        event = AuditEvent.objects.get(action=AuditAction.PERIOD_REOPENED)
        self.assertEqual((event.metadata["version"], event.metadata["reason"]),
                         (1, "Faltaba una factura"))  # fmt: skip

    def test_while_reopened_an_approval_keeps_its_date(self) -> None:
        self.reopen()
        draft = entry(self.cw.world, day=date(2026, 3, 20), attachment=support_blob(),
                      created_by=self.cw.contributor)  # fmt: skip
        cost_services.approve(self.reviewer, self.project, draft.pk)
        draft.refresh_from_db()
        self.assertEqual((draft.incurred_on, draft.document_date), (date(2026, 3, 20), None))

    def test_only_the_last_closed_month_reopens(self) -> None:
        services.close_period(self.reviewer, self.project, APRIL)
        with self.assertRaises(ClosingRejected) as raised:
            self.reopen(MARCH)
        self.assertIn("Abr-2026", raised.exception.errors[0])
        self.assertEqual(self.reopen(APRIL).status, PeriodStatus.OPEN)

    def test_an_open_month_does_not_reopen(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.reopen(APRIL)

    def test_reason_is_required_and_short(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.reopen(reason="   ")
        with self.assertRaises(ClosingRejected):
            self.reopen(reason="x" * 501)

    def test_who_reopens(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.reopen(ctx=self.reviewer)  # Revisora: approve sin reverse
        limited = self.cw.contributor
        grant_costs(self.cw.world, limited, SectionRole.MANAGER, scope=AccessScope.PROJECTS,
                    projects=[self.project])  # fmt: skip
        with self.assertRaises(PermissionDenied):
            self.reopen(ctx=self.cw.ctx(limited))  # Gestor de algunos proyectos
        self.assertEqual(self.reopen().status, PeriodStatus.OPEN)  # administración


@skip_without_db
class CloseManyTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.second = Project.objects.create(
            org=self.cw.world.org, name="Obra 2", created_by=self.cw.world.admin
        )

    def test_each_project_closes_on_its_own(self) -> None:
        CostEntry.objects.create(
            org=self.cw.world.org, project=self.second, incurred_on=date(2026, 3, 3),
            kind="other", description="Borrador", amount="10.00", document_type="other",
            scope="indirect", status=CostStatus.DRAFT,
            created_by=self.cw.world.admin, updated_by=self.cw.world.admin,
        )  # fmt: skip
        # Un aprobado de marzo: sin actividad, la obra 2 no cerraría ningún mes (⚑D9).
        started = entry(self.cw.world, day=date(2026, 3, 2), status=CostStatus.APPROVED)
        CostEntry.objects.filter(pk=started.pk).update(project=self.second)
        outcomes = services.close_many(self.cw.ctx(), [self.cw.project, self.second], MARCH)
        self.assertEqual([o.closed for o in outcomes], [True, False])
        self.assertIn("Borrador del libro", outcomes[1].errors[0])
        self.assertTrue(
            PeriodClose.objects.filter(project=self.cw.project, status="closed").exists()
        )
        self.assertFalse(PeriodClose.objects.filter(project=self.second).exists())

    def test_a_project_the_user_cannot_close_is_refused_with_its_reason(self) -> None:
        outcomes = services.close_many(self.cw.ctx(self.cw.contributor), [self.cw.project], MARCH)
        self.assertEqual(
            [(o.closed, o.errors) for o in outcomes], [(False, ("No puedes cerrar esta obra.",))]
        )
        self.assertFalse(PeriodClose.objects.exists())

    def test_a_project_that_stops_being_closable_does_not_cut_the_batch(self) -> None:
        """La segunda revisión del permiso, bajo el bloqueo, falla en la primera obra: las demás
        se cierran y la afectada sale rechazada con su motivo (⚑D31)."""
        # Tres llamadas por obra: close_many, close_period antes del bloqueo y bajo el bloqueo.
        allowed = [True, True, False, True, True, True]
        with mock.patch.object(services, "can_close_period", side_effect=allowed):
            outcomes = services.close_many(self.cw.ctx(), [self.second, self.cw.project], MARCH)
        self.assertEqual(
            [(o.project, o.closed, o.errors) for o in outcomes],
            [(self.second, False, ("No puedes cerrar esta obra.",)), (self.cw.project, True, ())],
        )
        self.assertFalse(PeriodClose.objects.filter(project=self.second).exists())
        self.assertTrue(
            PeriodClose.objects.filter(project=self.cw.project, status="closed").exists()
        )

    def test_a_project_that_is_gone_does_not_cut_the_batch(self) -> None:
        """`lock_project` no la encuentra (borrada o de otra organización): Http404 por obra."""
        gone = closing_world("Otra").project
        with mock.patch.object(services, "can_close_period", return_value=True):
            outcomes = services.close_many(self.cw.ctx(), [gone, self.cw.project], MARCH)
        self.assertEqual(
            [(o.closed, o.errors) for o in outcomes],
            [(False, ("No encontramos esta obra.",)), (True, ())],
        )
        self.assertFalse(PeriodClose.objects.filter(project=gone).exists())
