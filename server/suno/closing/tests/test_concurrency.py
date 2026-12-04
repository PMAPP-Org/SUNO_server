"""Cierre contra aprobación y dos cierres a la vez (spec 4 "Concurrencia").

Requiere `TransactionTestCase`: con la transacción envolvente de `TestCase` los hilos no verían
los datos ni habría concurrencia real (como `labor/tests/test_concurrency.py`). La aprobación es
la de un acta: los borradores del libro bloquean el cierre, pero un acta en curso solo avisa, así
que es la carrera real."""

from __future__ import annotations

import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase, override_settings

from suno.closing import services
from suno.closing.services import ClosingRejected
from suno.contracts import certificates
from suno.contracts.certificates import CertificateData
from suno.contracts.services import ContractRejected
from suno.contracts.tests.factories import contract_world, field_quantity, make_contract
from suno.control.loader import load_control_input
from suno.core.models import CostEntry, PeriodClose, PeriodSnapshot
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import pdf_upload

from .factories import MARCH, TODAY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH_END = date(2026, 3, 31)


@skip_without_db
class CloseRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.cw = contract_world()
        self.world = self.cw.world
        self.project = self.world.project
        self.contract = make_contract(self.cw)
        field_quantity(self.cw, 5, "2.1", "4", date(2026, 3, 10))
        ctx = self.world.ctx(self.cw.contributor)
        draft = certificates.create_certificate(
            ctx, self.project, self.contract.pk, CertificateData(MARCH, MARCH_END, ())
        )
        self.certificate = certificates.attach_signed(
            ctx, self.project, self.contract.pk, draft.pk, pdf_upload("acta.pdf"), "acta.pdf"
        )

    def race(self, *actions: Callable[[], object]) -> list[str]:
        barrier = threading.Barrier(len(actions))

        def run(action: Callable[[], object]) -> str:
            try:
                barrier.wait(timeout=10)
                action()
                return "ok"
            except (ClosingRejected, ContractRejected) as exc:
                return exc.errors[0]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return [f.result() for f in [pool.submit(run, a) for a in actions]]

    def close(self) -> object:
        return services.close_period(self.world.ctx(self.world.supervisor), self.project, MARCH)

    def approve(self) -> object:
        return certificates.approve_certificate(
            self.world.ctx(self.world.supervisor), self.project, self.contract.pk,
            self.certificate.pk,
        )  # fmt: skip

    def test_an_approval_lands_before_the_close_or_moves_after_it(self) -> None:
        self.assertEqual(self.race(self.close, self.approve), ["ok", "ok"])
        entries = CostEntry.objects.filter(certificate=self.certificate)
        self.assertTrue(entries.exists())
        total = sum((e.amount for e in entries), Decimal(0))
        taken = PeriodSnapshot.objects.get()
        in_snapshot = Decimal(taken.data["project"]["ac_direct"])
        days = set(entries.values_list("incurred_on", "document_date"))
        if days == {(MARCH_END, None)}:  # la aprobación entró primero: está en la foto
            self.assertEqual(in_snapshot, total)
        else:  # el cierre entró primero: la aprobación se corrió a abril
            self.assertEqual(days, {(date(2026, 4, 1), MARCH_END)})
            self.assertEqual(in_snapshot, Decimal(0))

    def test_an_approval_that_arrives_while_the_close_computes_moves_after_it(self) -> None:
        """Versión determinista de la carrera: el cierre se demora después de cargar los datos
        (con el proyecto bloqueado) y la aprobación llega en ese intervalo. Con el bloqueo del
        proyecto en `approve_certificate` (⚑D5) la aprobación espera al cierre y se corre a
        abril; sin él entraría en marzo y la foto ya no la vería."""
        loaded = threading.Event()

        def slow_load(*args: object, **kwargs: object) -> object:
            result = load_control_input(*args, **kwargs)  # type: ignore[arg-type]
            loaded.set()
            time.sleep(1.5)
            return result

        def approve_once_loaded() -> object:
            if not loaded.wait(timeout=30):
                raise TimeoutError("el cierre no llegó a cargar los datos")
            return self.approve()

        with mock.patch("suno.closing.services.load_control_input", side_effect=slow_load):
            self.assertEqual(self.race(self.close, approve_once_loaded), ["ok", "ok"])
        entries = CostEntry.objects.filter(certificate=self.certificate)
        self.assertTrue(entries.exists())
        days = set(entries.values_list("incurred_on", "document_date"))
        self.assertEqual(days, {(date(2026, 4, 1), MARCH_END)})
        taken = PeriodSnapshot.objects.get()
        self.assertEqual(Decimal(taken.data["project"]["ac_direct"]), Decimal(0))

    def test_two_closes_of_the_same_month_end_with_one_snapshot(self) -> None:
        results = sorted(self.race(self.close, self.close))
        self.assertEqual(results[1], "ok")
        self.assertEqual(results[0], "Mar-2026 ya está cerrado.")
        self.assertEqual(PeriodSnapshot.objects.count(), 1)
        self.assertEqual(PeriodClose.objects.get().version, 1)
