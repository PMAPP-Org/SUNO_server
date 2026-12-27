"""Validaciones antes de cerrar (spec 2.6) y el primer mes de la obra (⚑D9)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.test import TestCase

from suno.closing import checks
from suno.closing.checks import BLOCK, WARN
from suno.contracts.tests.factories import make_certificate, make_contract
from suno.core.models import CertificateStatus, CostStatus, InventoryAdjustment
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry
from suno.labor.tests.factories import bare_timesheet, labor_world
from suno.materials.tests.factories import (
    MaterialWorld,
    bare_cut,
    draft_purchase,
    make_material,
    make_warehouse,
)

from .factories import APRIL, FEBRUARY, MARCH, TODAY, mark_closed

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CloseCheckTests(TestCase):
    """Un mundo con libro, contratos, materiales y tareo (`labor_world` envuelve
    `contract_world`; la bodega y los materiales se le agregan)."""

    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lw = labor_world()
        self.world = self.lw.world
        self.project = self.lw.project
        self.mw = MaterialWorld(
            cw=self.lw.cw,
            warehouse=make_warehouse(self.world, "Almacén principal"),
            cement=make_material(self.world.org, "CEM-01", "Cemento gris 50 kg", "und"),
            sand=make_material(self.world.org, "ARE-01", "Arena de río", "m3"),
            steel=make_material(self.world.org, "ACE-12", "Varilla de 1/2 pulgada", "kg"),
        )
        entry(self.world, status=CostStatus.APPROVED, day=date(2026, 3, 2))  # primer mes: marzo

    def check(self, month: date = MARCH, user: Any = None) -> checks.CloseCheck:
        return checks.check_close(self.lw.ctx(user), self.project, month)

    def kinds(self, found: checks.CloseCheck, level: str) -> list[str]:
        return [p.kind for p in found.items if p.level == level]

    def test_a_clean_finished_month_can_close(self) -> None:
        found = self.check()
        self.assertTrue(found.can_close)
        self.assertEqual(found.items, ())

    def test_each_blocking_document(self) -> None:
        entry(self.world, day=date(2026, 3, 10), description="Arena sin factura")  # borrador
        entry(self.world, day=date(2026, 3, 11), status=CostStatus.REJECTED)  # decidido: no
        draft_purchase(self.mw, purchased_on=date(2026, 3, 5))
        bare_cut(self.mw)  # 1 al 31 de marzo, borrador
        InventoryAdjustment.objects.create(
            org=self.world.org, project=self.project, number=1, warehouse=self.mw.warehouse,
            counted_on=date(2026, 3, 31), scope="indirect",
            created_by=self.world.admin, updated_by=self.world.admin,
        )  # fmt: skip
        bare_timesheet(self.lw, start=date(2026, 2, 27), end=date(2026, 3, 5))  # toca marzo
        found = self.check()
        self.assertFalse(found.can_close)
        self.assertEqual(
            self.kinds(found, BLOCK), ["ledger", "purchase", "cut", "adjustment", "timesheet"]
        )
        ledger = found.items[0]
        self.assertEqual(ledger.label, "Borrador del libro: Arena sin factura (10/03/2026)")
        self.assertTrue(ledger.url.endswith("/"))

    def test_documents_of_another_month_do_not_count(self) -> None:
        entry(self.world, day=date(2026, 4, 2))
        draft_purchase(self.mw, purchased_on=date(2026, 4, 5))
        bare_timesheet(self.lw, start=date(2026, 4, 1), end=date(2026, 4, 7))
        self.assertTrue(self.check().can_close)

    def test_open_certificates_only_warn(self) -> None:
        contract = make_contract(self.lw.cw)
        make_certificate(self.lw.cw, contract, status=CertificateStatus.DRAFT)  # hasta 31/03
        found = self.check()
        self.assertTrue(found.can_close)
        self.assertEqual(self.kinds(found, WARN), ["certificate"])

    def test_the_current_month_and_a_closed_one_do_not_close(self) -> None:
        self.assertIn("not_over", self.kinds(self.check(date(2026, 5, 1)), BLOCK))
        mark_closed(self.world, MARCH)
        self.assertIn("closed", self.kinds(self.check(MARCH), BLOCK))

    def test_months_close_in_order_from_the_first_month_of_the_project(self) -> None:
        self.assertIn("previous_open", self.kinds(self.check(APRIL), BLOCK))
        self.assertNotIn("previous_open", self.kinds(self.check(MARCH), BLOCK))  # febrero: antes
        mark_closed(self.world, MARCH)
        self.assertNotIn("previous_open", self.kinds(self.check(APRIL), BLOCK))

    def test_a_month_before_the_last_closed_one_does_not_close(self) -> None:
        """Abril cerrado (sin marzo): cerrar marzo después cambiaría el acumulado de la foto de
        abril, y la guardia ya corre a mayo todo lo de marzo."""
        mark_closed(self.world, APRIL)
        found = self.check(MARCH)
        self.assertFalse(found.can_close)
        self.assertEqual(self.kinds(found, BLOCK), ["before_last_closed"])
        self.assertEqual(
            found.blocking[0].label,
            "No se puede cerrar Mar-2026: Abr-2026 ya está cerrado y los meses se cierran en "
            "orden.",
        )
        # El mismo mes cerrado solo dice que ya está cerrado.
        self.assertNotIn("before_last_closed", self.kinds(self.check(APRIL), BLOCK))

    def test_a_month_before_the_first_activity_does_not_close(self) -> None:
        """⚑D9 "Rechazar meses previos": la obra empieza en marzo; febrero no se cierra."""
        found = self.check(FEBRUARY)
        self.assertEqual(self.kinds(found, BLOCK), ["before_first"])
        self.assertEqual(
            found.blocking[0].label,
            "No se puede cerrar Feb-2026: el primer mes con actividad de la obra es Mar-2026.",
        )

    def test_a_project_without_activity_closes_no_month(self) -> None:
        other = labor_world("Sin actividad")
        found = checks.check_close(other.ctx(), other.project, MARCH)
        self.assertEqual(self.kinds(found, BLOCK), ["no_activity"])
        self.assertEqual(
            found.blocking[0].label,
            "La obra no tiene actividad (movimientos aprobados del libro, costos automáticos ni "
            "cantidades validadas): no hay meses que cerrar.",
        )

    def test_first_activity_month(self) -> None:
        self.assertEqual(checks.first_activity_month(self.lw.ctx(), self.project), MARCH)
        entry(self.world, day=date(2026, 4, 1), document_date=date(2026, 2, 10),
              status=CostStatus.APPROVED)  # fmt: skip
        self.assertEqual(checks.first_activity_month(self.lw.ctx(), self.project), FEBRUARY)

    def test_rejected_and_draft_entries_are_not_activity(self) -> None:
        """Un rechazado con la fecha mal tecleada (2001) no adelanta el primer mes ni bloquea la
        obra; un borrador tampoco: si se aprueba después de cerrar, la guardia lo corre."""
        entry(self.world, day=date(2001, 3, 2), status=CostStatus.REJECTED)
        entry(self.world, day=date(2001, 4, 2))  # borrador
        self.assertEqual(checks.first_activity_month(self.lw.ctx(), self.project), MARCH)
        self.assertNotIn("previous_open", self.kinds(self.check(MARCH), BLOCK))

    def test_the_timesheet_has_no_link_without_labor(self) -> None:
        bare_timesheet(self.lw, start=date(2026, 3, 2), end=date(2026, 3, 8))
        with_labor = self.check().blocking[0]
        without = self.check(user=self.lw.accountant).blocking[0]
        self.assertEqual((with_labor.label, without.label), ("Tareo TA-001", "Tareo TA-001"))
        self.assertTrue(with_labor.url)
        self.assertEqual(without.url, "")

    def test_long_lists_are_cut(self) -> None:
        for day in range(1, 29):
            for _ in range(2):
                entry(self.world, day=date(2026, 3, day))
        ledger = [p for p in self.check().blocking if p.kind == "ledger"]
        self.assertEqual(len(ledger), checks.MAX_LISTED + 1)
        self.assertEqual(ledger[-1].label, "y 6 más")
