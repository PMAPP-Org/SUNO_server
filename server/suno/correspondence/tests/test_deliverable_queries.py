"""Correspondencia C4b, spec 1.4 y 4.3: el estado en SQL es el de Python, también un fin de
semana y un festivo, y los abiertos son los pendientes y vencidos."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date, timedelta
from typing import Any

from django.test import TestCase
from django.utils import timezone

from suno.core.models import Deliverable, DeliverableSeries, Project, ScheduleImport, Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverable_calendar import PER_DAY, month_calendar, month_of
from suno.correspondence.deliverable_queries import (
    DeliverableFilters,
    deliverable_rows,
    filing_suggestions,
    fulfilment_options,
    last_counterpart_id,
    open_deliverables,
    task_choices,
    task_warnings,
    with_deliverable_state,
)
from suno.correspondence.deliverable_rules import OPEN_STATES
from suno.correspondence.deliverables import current_state
from suno.correspondence.followup_rules import FollowupSettings

from .deliverable_factories import deliver, item, letter
from .factories import TODAY, corr_world
from .followup_factories import comm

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


@skip_without_db
class RegisterTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def codes(self, **query: str) -> list[str]:
        filters = DeliverableFilters.from_query(query)
        return [r.title for r in deliverable_rows(self.w.ctx(), self.w.project, filters, TODAY)]

    def test_filters(self) -> None:
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.project, title="Serie", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
            start_on=date(2026, 4, 6), count=1, created_by=w.admin,
        )  # fmt: skip
        oficio = comm(w, TODAY)
        item(w, date(2026, 3, 18), title="vencido", assignee=w.admin)
        item(w, date(2026, 4, 6), title="de la serie", series=series)
        item(w, date(2026, 4, 8), title="nos deben", direction="IN", counterpart_entity=w.supplier)
        item(w, date(2026, 4, 9), title="pedido", origin="request", source_communication=oficio,
             contract_reference="Cláusula 7.3")  # fmt: skip
        done = item(w, date(2026, 3, 18), title="entregado")
        deliver(w, done, letter(w, date(2026, 3, 17)))
        item(w, TODAY, title="anulado", voided_at=timezone.now(), voided_by=w.admin,
             void_reason="Creado dos veces.")  # fmt: skip
        item(w, TODAY, title="otra obra", project=w.other_project)
        # Por defecto, los abiertos por fecha: lo que "vence" (recorrido R4).
        self.assertEqual(self.codes(), ["vencido", "de la serie", "nos deben", "pedido"])
        self.assertEqual(self.codes(estado="todos")[-1], "pedido")
        self.assertEqual(len(self.codes(estado="todos")), 6)
        self.assertEqual(self.codes(estado="delivered_on_time"), ["entregado"])
        self.assertEqual(self.codes(estado="void"), ["anulado"])
        self.assertEqual(self.codes(estado="overdue"), ["vencido"])
        self.assertEqual(self.codes(sentido="IN"), ["nos deben"])
        self.assertEqual(self.codes(responsable="yo"), ["vencido"])
        self.assertEqual(self.codes(entidad=str(w.supplier.pk)), ["nos deben"])
        self.assertEqual(self.codes(origen="request"), ["pedido"])
        self.assertEqual(self.codes(serie=str(series.pk)), ["de la serie"])
        self.assertEqual(
            self.codes(desde="2026-04-07", hasta="2026-04-30"), ["nos deben", "pedido"]
        )
        self.assertEqual(self.codes(texto="7.3"), ["pedido"])
        self.assertEqual(self.codes(estado="raro", sentido="X", origen="?"), self.codes())

    def test_the_query_round_trips_and_opens_more_filters(self) -> None:
        filters = DeliverableFilters.from_query({"estado": "todos", "origen": "request"})
        self.assertEqual(filters.query, "estado=todos&origen=request")
        self.assertTrue(filters.advanced)
        self.assertEqual(DeliverableFilters.from_query({}).query, "")
        self.assertFalse(DeliverableFilters.from_query({"responsable": "yo"}).advanced)


@skip_without_db
class DetailReadTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def task(self, **values: Any) -> Task:
        fields: dict[str, Any] = {
            "org": self.w.org, "project": self.w.project, "uid": Task.objects.count() + 1,
            "outline_number": "1", "outline_level": 1, "sort_order": Task.objects.count(),
            "name": "Cimentación", "finish": date(2026, 3, 31),
        }  # fmt: skip
        fields.update(values)
        return Task.objects.create(**fields)

    def test_task_choices_and_warnings(self) -> None:
        current = self.task(name="Vigente")
        self.task(name="Resumen", is_summary=True)
        load = ScheduleImport.objects.create(
            org=self.w.org, project=self.w.project, file_name="v2.xml", source_xml=b"",
            uploaded_by=self.w.admin,
        )  # fmt: skip
        retired = self.task(name="Retirada", retired_in=load)
        ctx = self.w.ctx()
        self.assertEqual([t.name for t in task_choices(ctx, self.w.project)], ["Vigente"])
        self.assertEqual(
            [t.name for t in task_choices(ctx, self.w.project, keep_id=retired.pk)],
            ["Vigente", "Retirada"],
        )
        late = item(self.w, date(2026, 4, 6), task=current)
        self.assertEqual(task_warnings(late), ["Vence después del fin de la tarea (31/03/2026)."])
        self.assertEqual(task_warnings(item(self.w, date(2026, 3, 30), task=current)), [])
        gone = item(self.w, date(2026, 3, 30), task=retired)
        self.assertEqual(task_warnings(gone),
                         ["La tarea ya no está en el cronograma vigente de la obra."])  # fmt: skip
        # Una importación nueva no mueve la fecha (spec 4.6): due_on solo cambia al reprogramar.
        Task.objects.filter(pk=current.pk).update(finish=date(2026, 5, 30))
        late.refresh_from_db()
        self.assertEqual(late.due_on, date(2026, 4, 6))

    def test_suggestions_options_and_default_counterpart(self) -> None:
        w = self.w
        ctx = w.ctx()
        self.assertIsNone(last_counterpart_id(ctx, w.project))
        mine = item(w, date(2026, 4, 6))
        item(w, date(2026, 4, 6), direction="IN", counterpart_entity=w.supplier)
        self.assertEqual(last_counterpart_id(ctx, w.project), w.supplier.pk)
        sent, received = letter(w, TODAY), letter(w, TODAY, direction="IN")
        letter(
            w, TODAY, voided_at=timezone.now(), voided_by=w.admin, void_reason="Radicada dos veces."
        )
        self.assertEqual([number for number, _ in filing_suggestions(ctx, w.project, mine)],
                         [sent.filing_number])  # fmt: skip
        self.assertEqual([d.pk for d in fulfilment_options(ctx, w.project, sent)], [mine.pk])
        self.assertEqual(len(fulfilment_options(ctx, w.project, received)), 1)


@skip_without_db
class CalendarTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_the_month(self) -> None:
        w = self.w
        item(w, date(2026, 3, 19), title="vencido")
        for n in range(3):
            item(w, date(2026, 3, 26), title=f"entregable {n}")
        comm(w, date(2026, 3, 26), subject="respuesta 1")
        comm(w, date(2026, 3, 26), subject="respuesta 2")
        done = item(w, date(2026, 3, 24), title="entregado")
        deliver(w, done, letter(w, date(2026, 3, 24)))
        comm(w, date(2026, 3, 26), subject="de otra obra", project=w.other_project)
        found = month_calendar(w.ctx(), w.project, date(2026, 3, 1), TODAY, FollowupSettings())
        self.assertEqual(found.title, "marzo de 2026")
        self.assertEqual((found.previous, found.next), ("2026-02", "2026-04"))
        days = [day for week in found.weeks for day in week]
        self.assertEqual((days[0].day, days[-1].day, len(found.weeks)),
                         (date(2026, 2, 23), date(2026, 4, 5), 6))  # fmt: skip
        by_day = {day.day: day for day in days}
        thursday = by_day[date(2026, 3, 19)]
        self.assertEqual([e.signal.text for e in thursday.entries if e.signal],
                         ["Vencido hace 1 día hábil"])  # fmt: skip
        busy = by_day[date(2026, 3, 26)]
        self.assertEqual(len(busy.entries), PER_DAY)
        self.assertEqual(busy.more, 1)
        self.assertEqual([e.is_deliverable for e in busy.entries], [True, True, True, False])
        self.assertEqual(by_day[date(2026, 3, 24)].entries, ())
        self.assertTrue(by_day[TODAY].is_today)
        self.assertFalse(by_day[date(2026, 2, 23)].in_month)
        self.assertEqual([d.day for d in found.busy_days], [date(2026, 3, 19), date(2026, 3, 26)])

    def test_month_of(self) -> None:
        self.assertEqual(month_of("2026-02", TODAY), date(2026, 2, 1))
        for raw in ("", "2026-13", "abc", "1999-01", "2026-2-1", None):
            with self.subTest(raw=raw):
                self.assertEqual(month_of(raw, TODAY), date(2026, 3, 1))
