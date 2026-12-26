"""Correspondencia C4b, spec 1.4 y 4.3: el estado en SQL es el de Python, también un fin de
semana y un festivo, y los abiertos son los pendientes y vencidos."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from suno.core.models import Deliverable, Project
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverable_queries import open_deliverables, with_deliverable_state
from suno.correspondence.deliverable_rules import OPEN_STATES
from suno.correspondence.deliverables import current_state

from .deliverable_factories import deliver, item, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: Jueves, hoy (viernes), sábado, lunes festivo (San José) y martes.
DATES = (date(2026, 3, 19), TODAY, date(2026, 3, 21), date(2026, 3, 23), date(2026, 3, 24))


@skip_without_db
class SameStateTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def test_sql_matches_python(self) -> None:
        w = self.w
        for due in DATES:
            item(w, due)
            deliver(w, item(w, due), letter(w, due))
            deliver(w, item(w, due), letter(w, due + timedelta(days=1)))
        both = item(w, date(2026, 3, 19))
        deliver(w, both, letter(w, date(2026, 3, 25)))
        deliver(w, both, letter(w, date(2026, 3, 18)))
        reopened = item(w, date(2026, 3, 19))
        voided = letter(w, date(2026, 3, 18), voided_at=timezone.now(), voided_by=w.admin,
                        void_reason="Radicada dos veces.")  # fmt: skip
        deliver(w, reopened, voided)
        item(w, TODAY, waived_at=timezone.now(), waived_by=w.admin,
             waived_reason="Ya no se pide.")  # fmt: skip
        item(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
             void_reason="Creado dos veces.")  # fmt: skip
        ctx = w.ctx()
        for today in (TODAY, date(2026, 3, 21), date(2026, 3, 23)):
            python = {row.pk: current_state(ctx, row, today) for row in Deliverable.objects.all()}
            sql = dict(
                with_deliverable_state(ctx, Deliverable.objects.all(), today).values_list(
                    "pk", "state"
                )
            )
            with self.subTest(today=today):
                self.assertEqual(sql, python)
        python = {row.pk: current_state(ctx, row, TODAY) for row in Deliverable.objects.all()}
        self.assertEqual((python[both.pk], python[reopened.pk]), ("delivered_on_time", "overdue"))
        self.assertEqual(
            set(open_deliverables(ctx, Project.objects.all()).values_list("pk", flat=True)),
            {pk for pk, state in python.items() if state in OPEN_STATES},
        )
        self.assertEqual(
            set(python.values()),
            {"pending", "overdue", "delivered_on_time", "delivered_late", "waived", "void"},
        )

    def test_another_organization_is_not_open(self) -> None:
        other = corr_world("Ajena")
        item(other, TODAY)
        self.assertFalse(open_deliverables(self.w.ctx(), Project.objects.all()).exists())
