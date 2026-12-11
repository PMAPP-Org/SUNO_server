"""Spec 7 "Radicado": dos registros simultáneos no repiten consecutivo.

Requiere `TransactionTestCase`: con la transacción envolvente de `TestCase` los hilos no verían
los datos ni habría concurrencia real (como `closing/tests/test_concurrency.py`)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase

from suno.core.models import Communication, CorrespondenceCounter
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class FilingRaceTests(TransactionTestCase):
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

    def test_four_at_once_take_four_numbers(self) -> None:
        def file() -> object:
            return register(self.w)

        self.assertEqual(self.race(file, file, file, file), ["ok"] * 4)
        numbers = sorted(Communication.objects.values_list("filing_number", flat=True))
        self.assertEqual(numbers, [f"OB-1-E-2026-000{n}" for n in range(1, 5)])
        self.assertEqual(CorrespondenceCounter.objects.get().last_number, 4)

    def test_the_same_token_twice_at_once_files_once(self) -> None:
        """Revisión de C1: un doble envío simultáneo del mismo formulario radica una sola vez."""
        from suno.correspondence import files
        from suno.correspondence.common import CorrespondenceRejected
        from suno.correspondence.services import ALREADY_FILED

        token = files.sign_upload(self.w.ctx(), self.w.project)
        rejected: list[list[str]] = []

        def file() -> object:
            try:
                return register(self.w, token=token)
            except CorrespondenceRejected as exc:
                rejected.append(exc.errors)
                return None

        self.assertEqual(self.race(file, file), ["ok", "ok"])
        self.assertEqual(Communication.objects.count(), 1)
        self.assertEqual(rejected, [[ALREADY_FILED]])
