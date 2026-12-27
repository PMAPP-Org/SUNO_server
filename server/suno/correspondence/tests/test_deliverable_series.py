"""Correspondencia C4b, spec 1.3 y 4.5: crear, editar y cancelar una serie sin tocar lo que ya
pasó, lo entregado, lo cerrado ni lo cambiado a mano.

Revisión de código de C4b: cada ocurrencia guarda su lugar en la regla (`series_index`) y editar
la serie empareja cada lugar con su fecha nueva (I1); las fechas tienen piso (I2); las fechas
corridas fuera del rango o ya pasadas no se crean (M1); una entrega anulada no cuenta (M5)."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from collections import Counter
from datetime import date, timedelta
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db.models import F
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
from suno.correspondence.deliverables import reschedule, take_deliverable
from suno.correspondence.services import EditConflict

from .deliverable_factories import deliver, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: La mensual "día 6" desde el 06/02/2026, con el ajuste al día hábil siguiente.
FIRST = [date(2026, 2, 6), date(2026, 3, 6), date(2026, 4, 6), date(2026, 5, 6),
         date(2026, 6, 9), date(2026, 7, 6), date(2026, 8, 6), date(2026, 9, 7)]  # fmt: skip
EARLIER = date(2026, 2, 1)


class SeriesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        self.today = patcher.start()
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

    def create_earlier(self, **values: Any) -> DeliverableSeries:
        """La serie creada el 01/02/2026: hoy (20/03) ya tiene dos ocurrencias pasadas."""
        self.today.return_value = EARLIER
        try:
            return self.create(**values)
        finally:
            self.today.return_value = TODAY

    def occurrences(self, series: DeliverableSeries) -> list[tuple[str, date, str]]:
        return [
            (row.code, row.due_on, row.title)
            for row in Deliverable.objects.filter(series=series, voided_at__isnull=True)
        ]

    def open_days(self, series: DeliverableSeries) -> Counter[date]:
        return Counter(
            Deliverable.objects.filter(series=series, voided_at__isnull=True).values_list(
                "due_on", flat=True
            )
        )


@skip_without_db
class CreateTests(SeriesCase):
    def test_creates_every_date_at_once(self) -> None:
        series = self.create_earlier()
        self.assertEqual(
            [(code, due) for code, due, _title in self.occurrences(series)],
            [(f"ENT-000{n}", day) for n, day in enumerate(FIRST, start=1)],
        )
        self.assertEqual(
            list(Deliverable.objects.filter(series=series).values_list("series_index", flat=True)),
            list(range(1, 9)),
        )
        self.assertEqual((series.day_of_month, series.weekday, series.business_day_adjust),
                         (6, None, "next"))  # fmt: skip
        first = Deliverable.objects.get(code="ENT-0001")
        self.assertEqual((first.origin, first.baseline_due_on, first.detached),
                         ("contract", FIRST[0], False))  # fmt: skip
        event = AuditEvent.objects.get(target=f"deliverable_series:{series.pk}")
        self.assertEqual((event.action, event.metadata["occurrences"]),
                         ("deliverable_series.created", 8))  # fmt: skip

    def test_past_dates_are_not_created_and_the_preview_says_so(self) -> None:
        """M1: hoy es 20/03; el 06/02 y el 06/03 ya pasaron."""
        planned = preview_series(self.data(), TODAY)
        self.assertEqual((list(planned.dates), planned.past), (FIRST[2:], 2))
        series = self.create()
        self.assertEqual([due for _c, due, _t in self.occurrences(series)], FIRST[2:])
        self.assertEqual(
            list(Deliverable.objects.filter(series=series).values_list("series_index", flat=True)),
            list(range(3, 9)),
        )
        with self.assertRaises(CorrespondenceRejected) as caught:
            preview_series(self.data(count=2), TODAY)
        self.assertEqual(caught.exception.errors, ["Todas las fechas de la serie ya pasaron."])

    def test_the_adjusted_date_stays_inside_the_range(self) -> None:
        """M1: corrida al día hábil, ninguna fecha queda antes de la primera ni después de
        «Hasta»; si no cabe, se corre al otro lado."""
        # 23/03/2026 es festivo (San José); al anterior saldría el 20/03, antes de la primera.
        before = preview_series(
            self.data(start_on=date(2026, 3, 23), count=1, adjust="previous"), TODAY
        )
        self.assertEqual(list(before.dates), [date(2026, 3, 24)])
        # 30/04 y 31/05 (domingo): al siguiente, el 01/06 pasaría de «Hasta».
        after = preview_series(
            self.data(start_on=date(2026, 4, 30), count=None, end_on=date(2026, 5, 31),
                      last_day=True),
            TODAY,
        )  # fmt: skip
        self.assertEqual(list(after.dates), [date(2026, 4, 30), date(2026, 5, 29)])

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

    def test_a_first_date_in_the_year_1_is_rejected_not_a_500(self) -> None:
        """I2: el año 1 llegaba a `holiday_calendar(0)`. Piso: un año antes de hoy."""
        for start in (date(1, 1, 1), TODAY - timedelta(days=367)):
            with self.subTest(start=start), self.assertRaises(CorrespondenceRejected) as caught:
                preview_series(self.data(start_on=start, adjust="previous"), TODAY)
            self.assertIn("un año", caught.exception.errors[0])
        # Justo en el piso, con «día hábil anterior» sobre un festivo, calcula sin error.
        floor = date(2025, 3, 24)  # San José de 2025, lunes; es hoy menos 361 días
        planned = preview_series(
            self.data(start_on=floor, count=None, end_on=date(2026, 4, 30), adjust="previous"),
            TODAY,
        )
        self.assertEqual(planned.dates[0], date(2026, 3, 24))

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
        """ENT-0001 a ENT-0008 (lugares 1 a 8). Futuras: ENT-0004 reprogramada al 12/05,
        ENT-0005 entregada y ENT-0006 cerrada. ENT-0001 y ENT-0002 ya pasaron."""
        w = self.w
        series = self.create_earlier()
        moved = Deliverable.objects.get(code="ENT-0004")
        reschedule(w.ctx(), w.project, moved.pk, date(2026, 5, 12),
                   "La interventoría pidió otra fecha.", shown_due=moved.due_on)  # fmt: skip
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

    def by_code(self, series: DeliverableSeries) -> dict[str, tuple[date, str]]:
        return {code: (due, title) for code, due, title in self.occurrences(series)}

    def test_a_title_change_moves_no_date(self) -> None:
        """I1: cambiar solo el título no crea, no mueve y no anula nada, y ningún día queda con
        dos ocurrencias de la serie (antes, mayo quedaba con dos y junio y julio volvían)."""
        series = self.prepare()
        before = self.by_code(series)
        change = self.update(series, title="Informe de avance")
        self.assertEqual(change, SeriesChange(moved=0, added=0, voided=0, kept=3))
        found = self.by_code(series)
        self.assertEqual({code: due for code, (due, _t) in found.items()},
                         {code: due for code, (due, _t) in before.items()})  # fmt: skip
        self.assertEqual(max(self.open_days(series).values()), 1)
        # Las libres futuras toman el título; las pasadas y las conservadas no.
        self.assertEqual({code for code, (_d, title) in found.items()
                          if title == "Informe de avance"},
                         {"ENT-0003", "ENT-0007", "ENT-0008"})  # fmt: skip

    def test_a_new_day_moves_only_the_free_ones_to_their_own_place(self) -> None:
        series = self.prepare()
        change = self.update(series, start_on=date(2026, 2, 10))
        self.assertEqual(change, SeriesChange(moved=3, added=0, voided=0, kept=3))
        found = self.by_code(series)
        # Las pasadas no se tocan.
        self.assertEqual(found["ENT-0001"][0], date(2026, 2, 6))
        self.assertEqual(found["ENT-0002"][0], date(2026, 3, 6))
        # Cada libre va a la fecha de su lugar (3, 7 y 8).
        self.assertEqual(found["ENT-0003"][0], date(2026, 4, 10))
        self.assertEqual(found["ENT-0007"][0], date(2026, 8, 10))
        self.assertEqual(found["ENT-0008"][0], date(2026, 9, 10))
        # Reprogramada, entregada y cerrada: igual que antes.
        self.assertEqual(found["ENT-0004"][0], date(2026, 5, 12))
        self.assertEqual(found["ENT-0005"][0], date(2026, 6, 9))
        self.assertEqual(found["ENT-0006"][0], date(2026, 7, 6))
        self.assertEqual(Deliverable.objects.get(code="ENT-0003").baseline_due_on,
                         date(2026, 4, 10))  # fmt: skip
        self.assertEqual(max(self.open_days(series).values()), 1)

    def test_fewer_places_void_only_free_ones_and_more_places_add(self) -> None:
        series = self.prepare()
        change = self.update(series, start_on=date(2026, 2, 10), count=6)
        self.assertEqual(change, SeriesChange(moved=1, added=0, voided=2, kept=3))
        voided = Deliverable.objects.filter(series=series, voided_at__isnull=False)
        self.assertEqual(sorted(voided.values_list("code", flat=True)), ["ENT-0007", "ENT-0008"])
        self.assertEqual({row.void_reason for row in voided}, {CHANGED})
        # Con más lugares, solo los nuevos (9 y 10) reciben ocurrencias; los anulados no vuelven.
        change = self.update(series, start_on=date(2026, 2, 10), count=10)
        self.assertEqual((change.added, change.voided), (2, 0))
        self.assertEqual(
            sorted(Deliverable.objects.filter(series=series, voided_at__isnull=True)
                   .values_list("series_index", flat=True)),
            [1, 2, 3, 4, 5, 6, 9, 10],
        )  # fmt: skip
        self.assertEqual(max(self.open_days(series).values()), 1)

    def test_a_voided_delivery_does_not_keep_the_occurrence(self) -> None:
        """M5: como en cancelar, una entrega cuya comunicación se anuló no cuenta."""
        w = self.w
        series = self.create_earlier()
        voided_letter = letter(w, date(2026, 3, 19), voided_at=timezone.now(), voided_by=w.admin,
                               void_reason="Radicada dos veces.")  # fmt: skip
        deliver(w, Deliverable.objects.get(code="ENT-0007"), voided_letter)
        change = self.update(series, start_on=date(2026, 2, 10))
        self.assertEqual((change.moved, change.kept), (6, 0))
        self.assertEqual(Deliverable.objects.get(code="ENT-0007").due_on, date(2026, 8, 10))

    def test_taking_an_occurrence_does_not_detach_it(self) -> None:
        """Revisión de C4b: el responsable no es un cambio a mano; la ocurrencia sigue la serie
        y conserva a quien la tomó."""
        w = self.w
        series = self.create_earlier()
        taken = Deliverable.objects.get(code="ENT-0003")
        take_deliverable(w.ctx(w.contributor), w.project, taken.pk)
        taken.refresh_from_db()
        self.assertFalse(taken.detached)
        self.update(series, title="Informe de avance", assignee_id=w.admin.pk)
        taken.refresh_from_db()
        self.assertEqual((taken.title, taken.assignee_id), ("Informe de avance", w.contributor.pk))
        # Las que seguían al responsable de la serie (ninguno) pasan al nuevo.
        self.assertEqual(Deliverable.objects.get(code="ENT-0007").assignee_id, w.admin.pk)

    def test_an_old_series_can_still_be_edited(self) -> None:
        """I2: el piso de un año no impide editar una serie que ya empezó antes."""
        series = self.create_earlier()
        # Como si se hubiera creado en enero de 2025: el 06/02/2026 es su lugar 14.
        DeliverableSeries.objects.filter(pk=series.pk).update(start_on=date(2025, 1, 6), count=21)
        Deliverable.objects.filter(series=series).update(series_index=F("series_index") + 13)
        change = self.update(series, start_on=date(2025, 1, 6), count=21, title="Otro título")
        self.assertEqual(change, SeriesChange(moved=0, added=0, voided=0, kept=0))
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.update(series, start_on=date(2025, 1, 5), count=21)
        self.assertIn("un año", caught.exception.errors[0])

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
        series = self.create_earlier()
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
        # M7: la anulación masiva deja quién y cuándo.
        self.assertEqual({row.updated_by_id for row in voided}, {w.admin.pk})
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
