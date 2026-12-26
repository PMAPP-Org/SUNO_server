"""Correspondencia C4b, spec 4.2: cuatro creaciones a la vez no repiten código. Requiere
`TransactionTestCase`, como `test_concurrency.py` de C1."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase

from suno.core.models import Deliverable, DeliverableCounter
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverables import DeliverableData, create_deliverable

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
