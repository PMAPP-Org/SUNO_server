"""Correspondencia C4b, spec 4.2: cuatro creaciones a la vez no repiten código. Requiere
`TransactionTestCase`, como `test_concurrency.py` de C1."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from unittest import mock, skipUnless

from django.db import connections, transaction
from django.test import TransactionTestCase

from suno.core.models import Deliverable, DeliverableCounter, DeliverableSubmission
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverable_series import SeriesData, create_series
from suno.correspondence.deliverables import DeliverableData, create_deliverable, link_submission

from .deliverable_factories import letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CodeRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def race(self, *actions: Callable[[], object]) -> list[str]:
        barrier = threading.Barrier(len(actions))

        def run(action: Callable[[], object]) -> str:
            try:
                barrier.wait(timeout=10)
                action()
                return "ok"
            except CorrespondenceRejected:
                return "rejected"
            except RuntimeError:
                return "error"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return [f.result() for f in [pool.submit(run, a) for a in actions]]

    def test_four_at_once_take_four_codes(self) -> None:
        data = DeliverableData(
            title="Informe", direction="OUT", counterpart_entity_id=self.w.supervisor.pk,
            due_on=TODAY,
        )  # fmt: skip

        def create() -> object:
            return create_deliverable(self.w.ctx(), self.w.project, data)

        self.assertEqual(self.race(create, create, create, create), ["ok"] * 4)
        codes = sorted(Deliverable.objects.values_list("code", flat=True))
        self.assertEqual(codes, [f"ENT-000{n}" for n in range(1, 5)])
        self.assertEqual(DeliverableCounter.objects.get().last_number, 4)

    def data(self) -> DeliverableData:
        return DeliverableData(
            title="Informe", direction="OUT", counterpart_entity_id=self.w.supervisor.pk,
            due_on=TODAY,
        )  # fmt: skip

    def test_a_rollback_at_the_same_time_leaves_no_gap(self) -> None:
        """Revisión de C4b, M9: una creación que se deshace mientras otras corren no deja hueco
        en los códigos."""

        def create() -> object:
            return create_deliverable(self.w.ctx(), self.w.project, self.data())

        def fails() -> object:
            with transaction.atomic():
                create()
                raise RuntimeError("se deshace")

        self.assertEqual(sorted(self.race(fails, create, create)), ["error", "ok", "ok"])
        create()
        codes = sorted(Deliverable.objects.values_list("code", flat=True))
        self.assertEqual(codes, ["ENT-0001", "ENT-0002", "ENT-0003"])
        self.assertEqual(DeliverableCounter.objects.get().last_number, 3)

    def test_the_same_delivery_twice_at_once(self) -> None:
        """M9: dos personas ligan el mismo radicado al mismo entregable a la vez: una gana y la
        otra recibe «ya está ligada» (spec 1.2, una entrega por comunicación y entregable)."""
        found = create_deliverable(self.w.ctx(), self.w.project, self.data())
        sent = letter(self.w, TODAY)

        def link() -> object:
            return link_submission(self.w.ctx(), self.w.project, found.pk, sent.filing_number)

        self.assertEqual(sorted(self.race(link, link)), ["ok", "rejected"])
        self.assertEqual(DeliverableSubmission.objects.filter(deliverable=found).count(), 1)

    def test_a_series_and_a_single_one_at_once(self) -> None:
        """M9: una serie y un entregable suelto a la vez toman códigos seguidos y distintos."""
        series_data = SeriesData(
            title="Informe mensual", direction="OUT", counterpart_entity_id=self.w.supervisor.pk,
            frequency="monthly", interval=1, start_on=date(2026, 4, 6), count=6,
        )  # fmt: skip

        def series() -> object:
            return create_series(self.w.ctx(), self.w.project, series_data)

        def single() -> object:
            return create_deliverable(self.w.ctx(), self.w.project, self.data())

        self.assertEqual(self.race(series, single), ["ok", "ok"])
        codes = sorted(Deliverable.objects.values_list("code", flat=True))
        self.assertEqual(codes, [f"ENT-000{n}" for n in range(1, 8)])
        self.assertEqual(DeliverableCounter.objects.get().last_number, 7)
