"""Correspondencia C4b, spec 1.3 y 4.5: crear, editar y cancelar una serie sin tocar lo que ya
pasó, lo entregado, lo cerrado ni lo cambiado a mano."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Deliverable, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverable_series import (
    ALREADY_CREATED,
    CHANGED,
    SeriesChange,
    SeriesData,
    cancel_series,
    create_series,
    data_of,
    fingerprint,
    preview_series,
    update_series,
)
from suno.correspondence.services import EditConflict

from .deliverable_factories import deliver, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

FIRST = [date(2026, 2, 6), date(2026, 3, 6), date(2026, 4, 6), date(2026, 5, 6),
         date(2026, 6, 9), date(2026, 7, 6), date(2026, 8, 6), date(2026, 9, 7)]  # fmt: skip


class SeriesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def data(self, **values: Any) -> SeriesData:
        found: dict[str, Any] = {
            "title": "Informe mensual de avance", "direction": "OUT",
            "counterpart_entity_id": self.w.supervisor.pk, "frequency": "monthly",
            "interval": 1, "start_on": date(2026, 2, 6), "count": 8,
        }  # fmt: skip
        found.update(values)
        return SeriesData(**found)

    def create(self, user: Any = None, **values: Any) -> DeliverableSeries:
        series, _planned = create_series(self.w.ctx(user), self.w.project, self.data(**values))
        return series

    def occurrences(self, series: DeliverableSeries) -> list[tuple[str, date, str]]:
        return [
            (row.code, row.due_on, row.title)
            for row in Deliverable.objects.filter(series=series, voided_at__isnull=True)
        ]


@skip_without_db
class CreateTests(SeriesCase):
    def test_creates_every_date_at_once(self) -> None:
        series = self.create()
        self.assertEqual(
            [(code, due) for code, due, _title in self.occurrences(series)],
            [(f"ENT-000{n}", day) for n, day in enumerate(FIRST, start=1)],
        )
        self.assertEqual((series.day_of_month, series.weekday, series.business_day_adjust),
                         (6, None, "next"))  # fmt: skip
        first = Deliverable.objects.get(code="ENT-0001")
        self.assertEqual((first.origin, first.baseline_due_on, first.detached),
                         ("contract", FIRST[0], False))  # fmt: skip
        event = AuditEvent.objects.get(target=f"deliverable_series:{series.pk}")
        self.assertEqual((event.action, event.metadata["occurrences"]),
                         ("deliverable_series.created", 8))  # fmt: skip

    def test_the_cap_is_announced(self) -> None:
        planned = preview_series(
            self.data(frequency="weekly", start_on=date(2026, 4, 6), count=None,
                      end_on=date(2028, 12, 31)),
            TODAY,
        )  # fmt: skip
        self.assertEqual((len(planned.dates), planned.capped), (60, True))

    def test_the_last_day_of_each_month(self) -> None:
        series = self.create(start_on=date(2026, 4, 1), count=3, last_day=True, adjust="none")
        self.assertEqual(series.day_of_month, 0)
        self.assertEqual([due for _c, due, _t in self.occurrences(series)],
                         [date(2026, 4, 30), date(2026, 5, 31), date(2026, 6, 30)])  # fmt: skip

    def test_rules(self) -> None:
        w = self.w
        with self.assertRaises(PermissionDenied):
            self.create(user=w.viewer)
        self.assertEqual(self.create(user=w.contributor).created_by, w.contributor)
        with self.assertRaises(CorrespondenceRejected) as caught:
            preview_series(self.data(start_on=date(2026, 4, 1), count=None,
                                     end_on=date(2026, 4, 20), last_day=True), TODAY)  # fmt: skip
        self.assertEqual(caught.exception.errors, ["Con estas reglas no sale ninguna fecha."])
        with self.assertRaises(CorrespondenceRejected):
            preview_series(self.data(frequency="weekly", last_day=True), TODAY)
        ctx = w.ctx()
        create_series(ctx, w.project, self.data(), nonce="serie-1")
        with self.assertRaises(CorrespondenceRejected) as caught:
            create_series(ctx, w.project, self.data(), nonce="serie-1")
        self.assertEqual(caught.exception.errors, [ALREADY_CREATED])

    def test_the_fingerprint_changes_with_any_field(self) -> None:
        self.assertEqual(fingerprint(self.data()), fingerprint(self.data()))
        self.assertNotEqual(fingerprint(self.data()), fingerprint(self.data(count=7)))


@skip_without_db
class UpdateTests(SeriesCase):
    def prepare(self) -> DeliverableSeries:
        """Futuras: ENT-0004 cambiada a mano, ENT-0005 entregada y ENT-0006 cerrada."""
        w = self.w
        series = self.create()
        Deliverable.objects.filter(code="ENT-0004").update(detached=True)
        deliver(w, Deliverable.objects.get(code="ENT-0005"), letter(w, date(2026, 3, 19)))
        Deliverable.objects.filter(code="ENT-0006").update(
            waived_at=timezone.now(), waived_by=w.admin, waived_reason="Ya no se pide."
        )
        series.refresh_from_db()
        return series

    def update(self, series: DeliverableSeries, user: Any = None, **values: Any) -> SeriesChange:
        series.refresh_from_db()
        return update_series(self.w.ctx(user), self.w.project, series.pk, self.data(**values),
                             shown_version=series.updated_at.isoformat())  # fmt: skip

    def test_only_the_free_future_ones_move(self) -> None:
        series = self.prepare()
        change = self.update(series, title="Informe de avance", start_on=date(2026, 2, 10),
                             count=6)  # fmt: skip
        self.assertEqual(change, SeriesChange(moved=3, added=1, voided=0, kept=3))
        found = {code: (due, title) for code, due, title in self.occurrences(series)}
        # Las pasadas no se tocan.
        self.assertEqual(found["ENT-0001"], (date(2026, 2, 6), "Informe mensual de avance"))
        self.assertEqual(found["ENT-0002"], (date(2026, 3, 6), "Informe mensual de avance"))
        # Las libres toman las nuevas fechas futuras, en orden, con su código.
        self.assertEqual(found["ENT-0003"], (date(2026, 4, 10), "Informe de avance"))
        self.assertEqual(found["ENT-0007"], (date(2026, 5, 11), "Informe de avance"))
        self.assertEqual(found["ENT-0008"], (date(2026, 6, 10), "Informe de avance"))
        self.assertEqual(found["ENT-0009"], (date(2026, 7, 10), "Informe de avance"))
        # Cambiada a mano, entregada y cerrada: igual que antes.
        self.assertEqual(found["ENT-0004"], (date(2026, 5, 6), "Informe mensual de avance"))
        self.assertEqual(found["ENT-0005"][0], date(2026, 6, 9))
        self.assertEqual(found["ENT-0006"][0], date(2026, 7, 6))
        moved = Deliverable.objects.get(code="ENT-0003")
        self.assertEqual(moved.baseline_due_on, date(2026, 4, 10))
        # Con menos fechas, las libres que sobran se anulan con motivo.
        change = self.update(series, start_on=date(2026, 2, 10), count=3)
        self.assertEqual(change, SeriesChange(moved=1, added=0, voided=3, kept=3))
        voided = Deliverable.objects.filter(series=series, voided_at__isnull=False)
        self.assertEqual(sorted(voided.values_list("code", flat=True)),
                         ["ENT-0007", "ENT-0008", "ENT-0009"])  # fmt: skip
        self.assertEqual({row.void_reason for row in voided}, {CHANGED})

    def test_an_old_form_and_permissions(self) -> None:
        w = self.w
        series = self.prepare()
        with self.assertRaises(EditConflict):
            update_series(w.ctx(), w.project, series.pk, self.data(count=4),
                          shown_version="2026-01-01T00:00:00+00:00")  # fmt: skip
        with self.assertRaises(PermissionDenied):
            self.update(series, user=w.contributor, count=4)

    def test_the_form_comes_from_the_series(self) -> None:
        series = self.create(last_day=True, start_on=date(2026, 4, 1), count=2, adjust="none")
        self.assertEqual(data_of(series), self.data(last_day=True, start_on=date(2026, 4, 1),
                                                    count=2, adjust="none"))  # fmt: skip


@skip_without_db
class CancelTests(SeriesCase):
    def test_voids_only_the_future_open_ones(self) -> None:
        w = self.w
        series = self.create()
        Deliverable.objects.filter(code="ENT-0004").update(detached=True)
        deliver(w, Deliverable.objects.get(code="ENT-0005"), letter(w, date(2026, 3, 19)))
        Deliverable.objects.filter(code="ENT-0006").update(
            waived_at=timezone.now(), waived_by=w.admin, waived_reason="Ya no se pide."
        )
        with self.assertRaises(PermissionDenied):
            cancel_series(w.ctx(w.contributor), w.project, series.pk, "Terminó el contrato.")
        self.assertEqual(cancel_series(w.ctx(), w.project, series.pk, "Terminó el contrato."), 4)
        voided = Deliverable.objects.filter(series=series, voided_at__isnull=False)
        self.assertEqual(sorted(voided.values_list("code", flat=True)),
                         ["ENT-0003", "ENT-0004", "ENT-0007", "ENT-0008"])  # fmt: skip
        series.refresh_from_db()
        self.assertEqual(series.cancel_reason, "Terminó el contrato.")
        with self.assertRaises(CorrespondenceRejected):
            cancel_series(w.ctx(), w.project, series.pk, "Terminó el contrato.")
        with self.assertRaises(CorrespondenceRejected):
            self.update_cancelled(series)

    def update_cancelled(self, series: DeliverableSeries) -> None:
        series.refresh_from_db()
        update_series(self.w.ctx(), self.w.project, series.pk, self.data(count=4),
                      shown_version=series.updated_at.isoformat())  # fmt: skip
