"""Cargador del flujo de caja (costos, pieza 7b, spec 2 y 4): qué entra y el cuadre."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import UTC, date, datetime
from decimal import Decimal as D
from typing import Any

from django.test import TestCase

from suno.cashflow.calc import NO_PROGRESS, NO_SCHEDULE, Cashflow, MonthRow
from suno.cashflow.loader import last_closed_cashflow, load_cashflow
from suno.closing import services
from suno.closing.tests.factories import (
    TODAY,
    ClosingWorld,
    closing_world,
    project_flow,
    stored_snapshot,
)
from suno.contracts.tests.factories import make_certificate, make_contract
from suno.core.models import (
    CertificateStatus,
    ConsumptionCut,
    Contract,
    ContractCertificate,
    ContractStatus,
    CostEntry,
    CostKind,
    InventoryAdjustment,
    MaterialPurchase,
    Organization,
    Task,
    Warehouse,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import cost_world, equipment, support_blob, trip, usage
from suno.materials.tests.factories import make_warehouse
from suno.matrix.tests.factories import quantity_record, quantity_row

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH, APRIL, MAY = date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)
JUNE, JULY, AUGUST, SEPTEMBER = (date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1),
                                 date(2026, 9, 1))  # fmt: skip


def month_of(result: Cashflow, month: date) -> MonthRow:
    return next(row for row in result.rows if row.month == month)


@skip_without_db
class CashflowLoaderTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw: ClosingWorld = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))  # pago esperado 11/04

    def load(self, today: date = TODAY) -> Cashflow:
        return load_cashflow(self.cw.ctx(), self.cw.project, today=today)

    def contract(self, **fields: Any) -> Contract:
        """Un subcontrato (con las retenciones de impuestos de la fábrica), aprobado el
        02/03/2026."""
        found = make_contract(self.cw, **fields)  # type: ignore[arg-type]
        Contract.objects.filter(pk=found.pk).update(
            approved_at=datetime(2026, 3, 2, 15, tzinfo=UTC)
        )
        found.refresh_from_db()
        return found

    def certificate(
        self, contract: Contract, gross: str, net: str, *, day: date = date(2026, 3, 31),
        **totals: str,
    ) -> ContractCertificate:  # fmt: skip
        """Un acta aprobada con un movimiento de `gross` en el libro (2.1, subcontrato)."""
        found = make_certificate(
            self.cw,  # type: ignore[arg-type]
            contract,
            end=day,
            totals={"gross": gross, "net": net, **totals},
        )
        posted = self.cw.cost(gross, day, kind=CostKind.SUBCONTRACT)
        CostEntry.objects.filter(pk=posted.pk).update(certificate=found)
        return found

    def test_invoice_and_estimate_without_pending_work(self) -> None:
        result = self.load()
        self.assertEqual(month_of(result, APRIL).caused, D("600000.00"))
        self.assertEqual(month_of(result, JUNE).future, D("1800000.00"))
        self.assertEqual(result.notices, (NO_SCHEDULE,))

    def test_the_payment_days_of_the_organization(self) -> None:
        Organization.objects.filter(pk=self.cw.world.org.pk).update(payment_days=0)
        result = self.load()
        self.assertEqual((result.payment_days, month_of(result, MARCH).caused),
                         (0, D("600000.00")))  # fmt: skip

    def test_payroll_and_labor_the_same_day(self) -> None:
        self.cw.cost("100000.00", date(2026, 5, 10), kind=CostKind.PAYROLL)
        self.cw.cost("50000.00", date(2026, 5, 11), kind=CostKind.LABOR)
        self.assertEqual(month_of(self.load(), MAY).caused, D("150000.00"))

    def test_a_reversal_subtracts_on_its_date(self) -> None:
        original = self.cw.cost("50000.00", date(2026, 4, 1))  # 01/05
        self.cw.cost("-50000.00", date(2026, 5, 5), reverses=original)  # 04/06
        result = self.load()
        self.assertEqual(month_of(result, MAY).caused, D("50000.00"))
        self.assertEqual(month_of(result, JUNE).caused, D("-50000.00"))

    def test_automatic_costs_are_paid_on_the_day(self) -> None:
        """Spec 2.1: uso de equipos propios y transporte, sin días (issue: un equipo propio no
        es una salida de caja)."""
        usage(self.cw.world, equipment(self.cw.world), date(2026, 5, 10), "80000.00",
              budget_item=self.cw.concrete)  # fmt: skip
        trip(self.cw.world, date(2026, 5, 11), "20000.00")
        self.assertEqual(month_of(self.load(), MAY).caused, D("100000.00"))

    def test_a_certificate_counts_once_by_its_net_and_its_voiding_subtracts_it(self) -> None:
        """Decisión del usuario del 2026-12-09: el acta paga neto + descuentos (bruto −
        amortización − retención de garantía); las retenciones de impuestos se pagan con el
        neto. 650.000 + 50.000 = 700.000, y lo mismo resta su anulación."""
        contract = self.contract()
        found = self.certificate(contract, "1000000.00", "650000.00", deductions="50000.00")
        second = self.cw.cost("1.00", date(2026, 3, 31), kind=CostKind.SUBCONTRACT)
        CostEntry.objects.filter(pk=second.pk).update(certificate=found)  # dos movimientos
        result = self.load()
        self.assertEqual(month_of(result, APRIL).caused, D("1300000.00"))  # 600.000 + 700.000
        # Anulación el 05/05: reversos de sus movimientos y el acta anulada.
        for original in CostEntry.objects.filter(certificate=found):
            reversal = self.cw.cost(f"-{original.amount}", date(2026, 5, 5), reverses=original)
            CostEntry.objects.filter(pk=reversal.pk).update(certificate=found)
        ContractCertificate.objects.filter(pk=found.pk).update(
            status=CertificateStatus.VOIDED,
            voided_by=self.cw.world.admin,
            voided_at=datetime(2026, 5, 5, 15, tzinfo=UTC),
            void_note="Anulada en la prueba",
        )
        result = self.load()
        self.assertEqual(month_of(result, JUNE).caused, D("-700000.00"))  # 05/05 + 30
        self.assertEqual(result.indicators.retention_contracts, 0)

    def test_advance_retention_and_settlement(self) -> None:
        contract = self.contract()
        self.certificate(contract, "1000000.00", "700000.00",
                         amortization="250000.00", retention="50000.00")  # fmt: skip
        result = self.load()
        self.assertEqual(month_of(result, MARCH).advances, contract.advance_amount)
        self.assertEqual(month_of(result, SEPTEMBER).retentions, D("50000.00"))  # 31/08 + 30
        self.assertEqual(
            (result.indicators.advance_pending, result.indicators.retention_pending),
            (contract.advance_amount - D("250000.00"), D("50000.00")),
        )
        # La liquidación, sin cantidades: su neto es la devolución (⚑D9).
        make_certificate(self.cw, contract, number=2, start=date(2026, 4, 1),  # type: ignore[arg-type]
                         end=date(2026, 4, 30), settlement=True,
                         totals={"retention_returned": "50000.00", "net": "50000.00"})  # fmt: skip
        result = self.load()
        self.assertEqual(month_of(result, MAY).caused, D("50000.00"))  # 30/04 + 30
        self.assertEqual(result.indicators.retention_pending, D("0.00"))

    def test_the_remaining_schedule_uses_current_dates(self) -> None:
        Task.objects.filter(project=self.cw.project, uid=5).update(
            start=date(2026, 6, 1), finish=date(2026, 7, 31)
        )  # la línea base sigue en marzo
        result = self.load()
        future = {row.month: row.future for row in result.rows if row.future}
        self.assertEqual(set(future), {JULY, AUGUST})  # fin de junio + 30, fin de julio + 30
        self.assertEqual(sum(future.values(), D(0)), D("1800000.00"))
        self.assertEqual(result.notices, ())

    def test_without_progress(self) -> None:
        world, _ = cost_world("Sin avance")
        result = load_cashflow(world.ctx(), world.project, today=TODAY)
        self.assertEqual((result.etc, result.notices), (None, (NO_PROGRESS,)))

    def test_a_cut_in_the_past_ignores_what_came_later(self) -> None:
        """⚑D10: la foto de marzo no ve lo de abril."""
        self.cw.cost("70000.00", date(2026, 4, 5))
        result = self.load(today=date(2026, 3, 31))
        self.assertEqual(sum((row.caused for row in result.rows), D(0)), D("600000.00"))

    def purchase(
        self,
        total: str,
        day: date,
        *,
        kind: str = "warehouse",
        number: int = 1,
        status: str = "approved",
        voided_on: date | None = None,
    ) -> MaterialPurchase:
        """Una compra de materiales escrita en la BD (sin líneas): solo cuentan su tipo, estado,
        fecha, total y anulación (⚑D12)."""
        world = self.cw.world
        voided = (
            datetime(voided_on.year, voided_on.month, voided_on.day, 15, tzinfo=UTC)
            if voided_on
            else None
        )
        return MaterialPurchase.objects.create(
            org=world.org, project=self.cw.project, number=number, kind=kind,
            warehouse=self.warehouse() if kind == "warehouse" else None,
            supplier="Ferretería", document_type="invoice", purchased_on=day,
            total=D(total), status=status, created_by=world.admin, updated_by=world.admin,
            decided_by=world.supervisor if status != "draft" else None,
            decided_at=datetime(2026, 3, 2, 15, tzinfo=UTC) if status != "draft" else None,
            voided_by=world.admin if voided else None, voided_at=voided,
            void_note="Anulada en la prueba" if voided else "",
            attachment=support_blob("factura de materiales") if status != "draft" else None,
            attachment_name="factura.pdf" if status != "draft" else "",
            decision_note="Sin soporte" if status == "rejected" else "",
        )  # fmt: skip

    def warehouse(self) -> Warehouse:
        found = Warehouse.objects.filter(project=self.cw.project).first()
        return found or make_warehouse(self.cw.world, "Almacén")

    def test_warehouse_purchases_are_paid_when_bought(self) -> None:
        """⚑D12 (decisión del usuario del 2026-12-06): la compra a bodega en su fecha + D; la
        anulada resta en su fecha de anulación + D; borradores y rechazadas no cuentan."""
        self.purchase("300000.00", date(2026, 4, 20))  # 20/05
        self.purchase("80000.00", date(2026, 4, 2), number=2,
                      status="voided", voided_on=date(2026, 5, 4))  # +02/05, −03/06  # fmt: skip
        self.purchase("999.00", date(2026, 4, 2), number=3, status="draft")
        self.purchase("999.00", date(2026, 4, 2), number=4, status="rejected")
        result = self.load()
        self.assertEqual(month_of(result, MAY).caused, D("380000.00"))
        self.assertEqual(month_of(result, JUNE).caused, D("-80000.00"))
        self.assertEqual(result.indicators.payable, D("220000.00"))  # 300.000 − 80.000

    def test_consumption_cuts_and_inventory_adjustments_are_not_paid(self) -> None:
        """⚑D12: el material sale de la bodega, ya pagada; tampoco sus reversas."""
        world = self.cw.world
        cut = ConsumptionCut.objects.create(
            org=world.org, project=self.cw.project, number=1, period_start=date(2026, 4, 1),
            period_end=date(2026, 4, 30), created_by=world.admin, updated_by=world.admin,
        )  # fmt: skip
        adjustment = InventoryAdjustment.objects.create(
            org=world.org, project=self.cw.project, number=1, warehouse=self.warehouse(),
            counted_on=date(2026, 4, 30), scope="indirect",
            created_by=world.admin, updated_by=world.admin,
        )  # fmt: skip
        consumed = self.cw.cost("250000.00", date(2026, 4, 30), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=consumed.pk).update(consumption_cut=cut)
        undone = self.cw.cost("-250000.00", date(2026, 5, 5), kind=CostKind.MATERIALS,
                              reverses=consumed)  # fmt: skip
        CostEntry.objects.filter(pk=undone.pk).update(consumption_cut=cut)
        shortage = self.cw.cost("40000.00", date(2026, 4, 30), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=shortage.pk).update(inventory_adjustment=adjustment)
        result = self.load()
        self.assertEqual(sum((row.caused for row in result.rows), D(0)), D("600000.00"))

    def test_a_direct_purchase_is_paid_once_through_the_ledger(self) -> None:
        found = self.purchase("120000.00", date(2026, 4, 20), kind="direct")
        posted = self.cw.cost("120000.00", date(2026, 4, 20), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=posted.pk).update(material_purchase=found)
        self.assertEqual(month_of(self.load(), MAY).caused, D("120000.00"))

    def test_a_cut_in_the_past_ignores_later_purchases_and_voidings(self) -> None:
        """⚑D10 con ⚑D12: al 31/03, la compra de marzo cuenta y su anulación de abril no."""
        self.purchase("80000.00", date(2026, 3, 20), status="voided", voided_on=date(2026, 4, 4))
        self.purchase("50000.00", date(2026, 4, 2), number=2)
        result = self.load(today=date(2026, 3, 31))
        self.assertEqual(month_of(result, APRIL).caused, D("680000.00"))  # 600.000 + 80.000
        self.assertNotIn(MAY, {row.month for row in result.rows})

    def test_a_cut_before_a_certificate_ignores_it_and_its_balances(self) -> None:
        """I2, ⚑D10: al 30/03 el acta del 31/03 no existe (ni su pago ni su retención)."""
        contract = self.contract()
        self.certificate(contract, "1000000.00", "700000.00", retention="50000.00")
        result = self.load(today=date(2026, 3, 30))
        self.assertEqual(sum((row.caused for row in result.rows), D(0)), D("600000.00"))
        self.assertEqual(
            (result.indicators.retention_pending, result.indicators.retention_contracts),
            (D("0.00"), 0),
        )
        self.assertEqual(result.indicators.advance_contracts, 1)  # aprobado el 02/03

    def test_a_certificate_voided_after_the_cut_still_counts(self) -> None:
        """I2, ⚑D10: anulada el 05/05; al 30/04 su pago y sus saldos siguen."""
        contract = self.contract()
        found = self.certificate(contract, "1000000.00", "700000.00", retention="50000.00")
        for original in CostEntry.objects.filter(certificate=found):
            reversal = self.cw.cost(f"-{original.amount}", date(2026, 5, 5), reverses=original)
            CostEntry.objects.filter(pk=reversal.pk).update(certificate=found)
        ContractCertificate.objects.filter(pk=found.pk).update(
            status=CertificateStatus.VOIDED,
            voided_by=self.cw.world.admin,
            voided_at=datetime(2026, 5, 5, 15, tzinfo=UTC),
            void_note="Anulada en la prueba",
        )
        result = self.load(today=date(2026, 4, 30))
        self.assertEqual(month_of(result, APRIL).caused, D("1300000.00"))  # 600.000 + 700.000
        self.assertNotIn(JUNE, {row.month for row in result.rows if row.caused})
        self.assertEqual(
            (result.indicators.retention_pending, result.indicators.retention_contracts),
            (D("50000.00"), 1),
        )

    def test_a_contract_approved_after_the_cut_is_ignored(self) -> None:
        """I2, ⚑D10: aprobado el 10/04; al 31/03 no hay anticipo."""
        contract = self.contract()
        Contract.objects.filter(pk=contract.pk).update(
            approved_at=datetime(2026, 4, 10, 15, tzinfo=UTC)
        )
        result = self.load(today=date(2026, 3, 31))
        self.assertEqual(sum((row.advances for row in result.rows), D(0)), D("0.00"))
        self.assertEqual(
            (result.indicators.advance_pending, result.indicators.advance_contracts),
            (D("0.00"), 0),
        )

    def test_a_voided_contract_does_not_erase_its_advance_backwards(self) -> None:
        """M1: anulado el 10/04, el anticipo pagado el 02/03 sigue en marzo y se resta en abril;
        al 31/03 el contrato cuenta como aprobado."""
        contract = self.contract()
        Contract.objects.filter(pk=contract.pk).update(
            status=ContractStatus.VOIDED,
            closed_by=self.cw.world.admin,
            closed_at=datetime(2026, 4, 10, 15, tzinfo=UTC),
            close_note="Anulado en la prueba",
        )
        advance = contract.advance_amount
        result = self.load()
        self.assertEqual(
            (month_of(result, MARCH).advances, month_of(result, APRIL).advances),
            (advance, -advance),
        )
        self.assertEqual(
            (result.indicators.advance_pending, result.indicators.advance_contracts),
            (D("0.00"), 0),
        )
        before = self.load(today=date(2026, 3, 31))
        self.assertEqual(sum((row.advances for row in before.rows), D(0)), advance)
        self.assertEqual(
            (before.indicators.advance_pending, before.indicators.advance_contracts), (advance, 1)
        )

    def test_local_dates_at_the_edge_of_the_day(self) -> None:
        """I2: 2026-05-01T03:00Z es el 30/04 a las 22:00 en Bogotá. Con corte el 30/04 cuentan
        la anulación de una compra a bodega, la de un acta sin movimientos (fecha = fin de su
        periodo) y la aprobación de un contrato."""
        edge = datetime(2026, 5, 1, 3, tzinfo=UTC)
        cut = date(2026, 4, 30)
        self.purchase("80000.00", date(2026, 4, 1), status="voided", voided_on=cut)
        MaterialPurchase.objects.filter(project=self.cw.project).update(voided_at=edge)
        contract = self.contract()
        Contract.objects.filter(pk=contract.pk).update(approved_at=edge)
        bare = make_certificate(self.cw, contract, end=date(2026, 3, 31),  # type: ignore[arg-type]
                                totals={"gross": "100000.00", "net": "90000.00"})  # fmt: skip
        ContractCertificate.objects.filter(pk=bare.pk).update(
            status=CertificateStatus.VOIDED,
            voided_by=self.cw.world.admin,
            voided_at=edge,
            void_note="Anulada en la prueba",
        )
        result = self.load(today=cut)
        self.assertEqual(month_of(result, APRIL).advances, contract.advance_amount)  # 30/04
        # Compra: +80.000 el 01/05 y −80.000 el 30/05; acta: +90.000 el 30/04 y −90.000 el 30/05.
        self.assertEqual(month_of(result, APRIL).caused, D("690000.00"))  # 600.000 + 90.000
        self.assertEqual(month_of(result, MAY).caused, D("-90000.00"))  # 80.000 − 80.000 − 90.000
        # Con corte el 29/04 no cuentan ni la aprobación ni las anulaciones (sí la compra y el
        # acta, de fechas anteriores).
        earlier = self.load(today=date(2026, 4, 29))
        self.assertEqual(sum((row.advances for row in earlier.rows), D(0)), D("0.00"))
        self.assertEqual(sum((row.caused for row in earlier.rows), D(0)), D("770000.00"))

    def test_a_finished_project_pays_its_estimate(self) -> None:
        """Spec 4, cuadre: EV = BAC y el anticipo amortizado; Σ de todos los pagos (también la
        retención por devolver) = EAC − consumos de bodega + compras a bodega, con EAC = AC
        directo; la diferencia es el inventario (⚑D12). Con retenciones de impuestos: el acta
        paga neto + descuentos (decisión del usuario del 2026-12-09)."""
        world = self.cw.world
        world.approve(quantity_record(world, 5, quantity_row(self.cw.concrete, "6"), hours=24))
        self.cw.cost("100000.00", date(2026, 3, 20), kind=CostKind.PAYROLL)
        contract = self.contract()
        advance = contract.advance_amount
        net = D("4000000.00") - advance - D("200000.00") - D("150000.00")
        self.certificate(contract, "4000000.00", str(net), amortization=str(advance),
                         retention="200000.00", deductions="150000.00")  # fmt: skip
        self.purchase("500000.00", date(2026, 3, 5))  # a bodega: 500.000
        cut = ConsumptionCut.objects.create(
            org=world.org, project=self.cw.project, number=1, period_start=date(2026, 3, 1),
            period_end=date(2026, 3, 31), created_by=world.admin, updated_by=world.admin,
        )  # fmt: skip
        consumed = self.cw.cost("300000.00", date(2026, 3, 31), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=consumed.pk).update(consumption_cut=cut)  # consumo: 300.000
        result = self.load()
        self.assertEqual(result.etc, D("0.00"))
        # EAC = 600.000 + 100.000 + 4.000.000 + 300.000 = 5.000.000; − 300.000 + 500.000.
        self.assertEqual(sum((row.total for row in result.rows), D(0)), D("5200000.00"))


@skip_without_db
class LastClosedCashflowTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))

    def test_the_last_closed_month_with_its_cash_flow_and_none_after_reopening(self) -> None:
        reviewer = self.cw.ctx(self.cw.world.supervisor)
        self.assertIsNone(last_closed_cashflow(reviewer, self.cw.project))
        services.close_period(reviewer, self.cw.project, MARCH)
        month, stored = last_closed_cashflow(reviewer, self.cw.project)  # type: ignore[misc]
        self.assertEqual((month, stored["cut"]), (MARCH, "2026-03-31"))  # type: ignore[index]
        services.reopen_period(self.cw.ctx(), self.cw.project, MARCH, "Faltaba una factura")
        self.assertIsNone(last_closed_cashflow(reviewer, self.cw.project))

    def test_a_snapshot_before_7b_has_no_cash_flow(self) -> None:
        stored_snapshot(self.cw, APRIL, project_flow("0", "0"))
        self.assertEqual(last_closed_cashflow(self.cw.ctx(), self.cw.project), (APRIL, None))
