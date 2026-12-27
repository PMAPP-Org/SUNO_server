"""Correspondencia C4b, spec 1 y 4.1: restricciones de entregables, entregas, series y
contador."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.core.models import Deliverable, DeliverableCounter, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import deliver, item
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class DeliverableConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def rejects(self, **values: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            item(self.w, TODAY, **values)

    def test_a_valid_one(self) -> None:
        found = item(self.w, TODAY)
        self.assertEqual((found.detached, found.description, found.contract_reference),
                         (False, "", ""))  # fmt: skip

    def test_the_code_is_unique_per_project(self) -> None:
        item(self.w, TODAY, code="ENT-0001")
        item(self.w, TODAY, code="ENT-0001", project=self.w.other_project)
        self.rejects(code="ENT-0001")

    def test_the_origin_and_its_communication_go_together(self) -> None:
        oficio = comm(self.w, TODAY)
        item(self.w, TODAY, origin="request", source_communication=oficio)
        self.rejects(origin="request")
        self.rejects(origin="contract", source_communication=oficio)
        self.rejects(origin="otro")

    def test_ten_years_from_the_first_date(self) -> None:
        item(self.w, TODAY + timedelta(days=3653), baseline_due_on=TODAY)
        self.rejects(due_on=TODAY + timedelta(days=3654), baseline_due_on=TODAY)

    def test_waived_and_voided_need_author_and_a_reason_of_ten(self) -> None:
        now = timezone.now()
        a = self.w.admin
        item(self.w, TODAY, waived_at=now, waived_by=a, waived_reason="Ya no se pide.")
        self.rejects(waived_at=now, waived_reason="Ya no se pide.")
        self.rejects(waived_at=now, waived_by=a, waived_reason="Corto 9ch")
        self.rejects(waived_reason="Sin fecha de cierre.")
        self.rejects(voided_at=now, voided_by=a, void_reason="Corto 9ch")
        self.rejects(waived_at=now, waived_by=a, waived_reason="Ya no se pide.",
                     voided_at=now, voided_by=a, void_reason="Creado dos veces.")  # fmt: skip

    def test_one_submission_per_communication(self) -> None:
        found = item(self.w, TODAY)
        report = comm(self.w, TODAY, direction="OUT", requires_response=False,
                      response_due_on=None)  # fmt: skip
        deliver(self.w, found, report)
        with self.assertRaises(IntegrityError), transaction.atomic():
            deliver(self.w, found, report)

    def test_one_counter_per_project(self) -> None:
        DeliverableCounter.objects.create(org=self.w.org, project=self.w.project)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DeliverableCounter.objects.create(org=self.w.org, project=self.w.project)


@skip_without_db
class SeriesConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def series(self, **values: object) -> DeliverableSeries:
        fields: dict[str, object] = {
            "org": self.w.org, "project": self.w.project, "title": "Informe mensual",
            "direction": "OUT", "counterpart_entity": self.w.supervisor, "frequency": "monthly",
            "interval": 1, "day_of_month": 5, "start_on": date(2027, 1, 5),
            "end_on": date(2027, 12, 31), "created_by": self.w.admin,
        }  # fmt: skip
        fields.update(values)
        return DeliverableSeries.objects.create(**fields)

    def rejects(self, **values: object) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.series(**values)

    def test_valid(self) -> None:
        found = self.series()
        self.assertEqual((found.business_day_adjust, found.cancel_reason), ("next", ""))
        self.series(frequency="weekly", day_of_month=None, weekday=0, interval=12)
        self.series(frequency="every_n_days", day_of_month=None, interval=365,
                    end_on=None, count=60)  # fmt: skip
        self.series(day_of_month=0)

    def test_rejects(self) -> None:
        for values in (
            {"end_on": None},  # ni fin ni número
            {"count": 3},  # las dos
            {"end_on": None, "count": 61},
            {"end_on": date(2026, 12, 31)},
            {"interval": 13},
            {"frequency": "every_n_days", "day_of_month": None, "interval": 366},
            {"day_of_month": 32},
            {"day_of_month": None},  # la mensual guarda su día
            {"frequency": "weekly", "day_of_month": 5, "weekday": 0},
            {"frequency": "weekly", "day_of_month": None, "weekday": None},
            {"frequency": "weekly", "day_of_month": None, "weekday": 7},
            {"frequency": "yearly"},
            {"business_day_adjust": "raro"},
            {"cancelled_at": timezone.now(), "cancelled_by": self.w.admin, "cancel_reason": "x"},
        ):
            with self.subTest(values):
                self.rejects(**values)

    def test_an_occurrence_points_to_its_series(self) -> None:
        series = self.series()
        found = item(self.w, date(2027, 1, 5), series=series)
        self.assertEqual(list(series.occurrences.all()), [found])
        self.assertIsInstance(found, Deliverable)
