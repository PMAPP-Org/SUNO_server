"""Correspondencia C4b, spec 3.6 a 3.8 y 4.8: los entregables en "Mis pendientes", el contador y
la lista de todas las obras, con la misma regla que las comunicaciones (⚑D18). Cada fila en una
sola sección; las consultas no crecen con los datos."""

from __future__ import annotations

import itertools
import unittest
from datetime import date, timedelta
from typing import Any

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from suno.core.models import AppUser, Communication, CorrespondenceSettings, Deliverable
from suno.core.navigation import platform_navigation
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.access import readable_projects
from suno.correspondence.assignees import effective_assignee_id
from suno.correspondence.deliverable_queries import open_deliverables
from suno.correspondence.deliverable_rules import as_followup_direction
from suno.correspondence.deliverables import current_state
from suno.correspondence.followup_queries import (
    FollowupFilters,
    audience_for,
    deliverable_section_filters,
    followup_summary,
    pending_page,
    urgent_count,
)
from suno.correspondence.followup_rules import (
    ESCALATED,
    OVERDUE_MINE,
    OWED,
    TODAY_MINE,
    UNASSIGNED,
    URGENT,
    FollowupSettings,
    cutoffs,
    is_stale,
    section_of,
)

from .deliverable_factories import deliver, item, letter
from .factories import TODAY
from .followup_factories import comm
from .test_followup_queries import DATES, FollowupQueryCase

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def label(row: Communication | Deliverable) -> str:
    return row.subject if isinstance(row, Communication) else row.title


class DeliverableRuleCase(FollowupQueryCase):
    def check(self, settings: FollowupSettings, today: date = TODAY) -> None:
        """Cada entregable, para cada rol: la sección en SQL es la de `section_of`, una sola, y
        el contador suma los urgentes (aquí no hay comunicaciones)."""
        cut = cutoffs(today, settings)
        for user in (self.w.admin, self.w.contributor, self.w.viewer):
            ctx = self.w.ctx(user)
            audience = audience_for(ctx)
            expected: dict[Any, str | None] = {}
            urgent = 0
            for row in Deliverable.objects.all():
                state = current_state(ctx, row, today)
                section = section_of(
                    direction=as_followup_direction(row.direction), state=state, due=row.due_on,
                    assignee_id=effective_assignee_id(ctx, row), audience=audience, cut=cut,
                    project_id=row.project_id,
                )  # fmt: skip
                expected[row.pk] = section
                urgent += section in URGENT and not is_stale(state, row.due_on, cut)
            found: dict[Any, str | None] = dict.fromkeys(expected)
            rows = open_deliverables(ctx, readable_projects(ctx))
            for code, condition in deliverable_section_filters(ctx, audience, cut).items():
                for pk in rows.filter(condition).values_list("pk", flat=True):
                    self.assertIsNone(found[pk], "un entregable en dos secciones")
                    found[pk] = code
            with self.subTest(user=user.username, settings=settings, today=today):
                self.assertEqual(found, expected)
                self.assertEqual(urgent_count(ctx, today), urgent)


@skip_without_db
class DeliverableSameRuleTests(DeliverableRuleCase):
    def test_sql_matches_the_pure_rule(self) -> None:
        w = self.w
        gone = AppUser.objects.create_user(username="retirado", password="x", org=w.org)
        people = (None, w.admin, w.contributor, w.viewer, gone)
        for direction, assignee, due in itertools.product(("OUT", "IN"), people, DATES):
            item(w, due, direction=direction, assignee=assignee)
        # Cerrado, anulado y entregado no tienen sección; una entrega anulada lo reabre.
        item(w, TODAY, waived_at=timezone.now(), waived_by=w.admin,
             waived_reason="Ya no se pide.")  # fmt: skip
        item(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
             void_reason="Creado dos veces.")  # fmt: skip
        done = item(w, date(2026, 3, 19), assignee=w.admin)
        deliver(w, done, letter(w, date(2026, 3, 18)))
        reopened = item(w, date(2026, 3, 19), assignee=w.admin)
        voided = letter(w, date(2026, 3, 18), voided_at=timezone.now(), voided_by=w.admin,
                        void_reason="Radicada dos veces.")  # fmt: skip
        deliver(w, reopened, voided)
        self.check(FollowupSettings())
        CorrespondenceSettings.objects.create(
            org=w.org, lead_business_days=1, escalate_after_business_days=1,
            stale_after_business_days=10, updated_by=w.admin,
        )  # fmt: skip
        self.check(FollowupSettings(1, 1, 10))

    def test_on_days_without_work(self) -> None:
        w = self.w
        for direction, assignee, due in itertools.product(
            ("OUT", "IN"), (None, w.admin, w.contributor), DATES
        ):
            item(w, due, direction=direction, assignee=assignee)
        for today in (date(2026, 3, 21), date(2026, 3, 22), date(2026, 3, 23)):
            self.check(FollowupSettings(), today)


@skip_without_db
class MixedSummaryTests(FollowupQueryCase):
    def sections(self, user: AppUser | None = None) -> dict[str, list[str]]:
        found = followup_summary(self.w.ctx(user), TODAY)
        return {s.code: [label(row) for row in s.rows] for s in found.sections}

    def test_both_classes_in_the_same_sections(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin, subject="respuesta vencida")
        item(w, date(2026, 3, 18), assignee=w.admin, title="entregable vencido")
        item(w, TODAY, assignee=w.admin, title="entregable hoy")
        item(w, date(2026, 3, 24), title="entregable libre")
        item(w, date(2026, 3, 17), assignee=w.contributor, title="entregable escalado")
        item(w, date(2026, 3, 19), direction="IN", assignee=w.admin, title="nos deben entregar")
        item(w, date(2026, 2, 8), assignee=w.admin, title="entregable antiguo")
        self.assertEqual(
            self.sections(),
            {
                OVERDUE_MINE: ["entregable vencido", "respuesta vencida"],  # por fecha: 18 y 19
                TODAY_MINE: ["entregable hoy"],
                UNASSIGNED: ["entregable libre"],
                ESCALATED: ["entregable escalado"],
                OWED: ["nos deben entregar"],
            },
        )
        self.assertEqual(followup_summary(w.ctx(), TODAY).stale, 1)
        self.assertEqual(self.sections(w.viewer), {})
        self.assertEqual(
            self.sections(w.contributor),
            {OVERDUE_MINE: ["entregable escalado"], UNASSIGNED: ["entregable libre"]},
        )

    def test_fifty_rows_across_both_classes(self) -> None:
        for _ in range(30):
            comm(self.w, TODAY)
            item(self.w, TODAY)
        section = followup_summary(self.w.ctx(), TODAY).sections[0]
        self.assertEqual((section.code, len(section.rows), section.total), (UNASSIGNED, 50, 60))

    def test_the_same_queries_with_few_or_many(self) -> None:
        w = self.w
        ctx = w.ctx()

        def queries() -> int:
            with CaptureQueriesContext(connection) as captured:
                followup_summary(ctx, TODAY)
            return len(captured)

        for due in (date(2026, 3, 19), TODAY, date(2026, 3, 17)):
            comm(w, due, assignee=w.admin)
            item(w, due, assignee=w.admin)
            comm(w, due)
            item(w, due)
        few = queries()
        for due in (date(2026, 3, 19), TODAY, date(2026, 3, 17)):
            for _ in range(20):
                comm(w, due, assignee=w.admin)
                item(w, due, assignee=w.admin)
        self.assertEqual(queries(), few)
        self.assertLessEqual(few, 15)


@skip_without_db
class CounterTests(FollowupQueryCase):
    def test_one_query_with_both_classes(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin)  # suma
        item(w, TODAY, assignee=w.admin)  # suma
        item(w, date(2026, 3, 17), assignee=w.contributor)  # escalado: suma al Gestor
        item(w, date(2026, 3, 24), assignee=w.admin)  # pronto: no suma
        item(w, date(2026, 3, 19), direction="IN", assignee=w.admin)  # nos deben: no suma
        item(w, date(2026, 2, 8), assignee=w.admin)  # antiguo: no suma
        ctx = w.ctx()
        with CaptureQueriesContext(connection) as captured:
            found = platform_navigation(ctx)["CORRESPONDENCE_URGENT"]
        sql = [
            q["sql"]
            for q in captured.captured_queries
            if "SAVEPOINT" not in q["sql"]
            and ('"communication"' in q["sql"] or '"deliverable"' in q["sql"])
        ]
        self.assertEqual((found, len(sql)), (3, 1))
        self.assertIn('"deliverable"', sql[0])
        self.assertEqual(urgent_count(w.ctx(w.contributor), TODAY), 1)

    def test_only_deliverables(self) -> None:
        item(self.w, TODAY, assignee=self.w.admin)
        self.assertEqual(urgent_count(self.w.ctx(), TODAY), 1)


@skip_without_db
class MixedListTests(FollowupQueryCase):
    def rows(self, user: AppUser | None = None, **query: str) -> list[str]:
        _page, rows = pending_page(self.w.ctx(user), FollowupFilters.from_query(query), TODAY, None)
        return [label(row) for row in rows]

    def test_mixed_by_date_and_the_class_filter(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), subject="respuesta")
        item(w, date(2026, 3, 18), title="entregable")
        item(w, date(2026, 4, 8), direction="IN", title="nos deben", counterpart_entity=w.supplier)
        item(w, TODAY, title="otra obra", project=w.other_project)
        self.assertEqual(self.rows(), ["entregable", "respuesta", "otra obra", "nos deben"])
        self.assertEqual(self.rows(clase="respuestas"), ["respuesta"])
        self.assertEqual(self.rows(clase="entregables"), ["entregable", "otra obra", "nos deben"])
        # "Sentido" habla de la obligación (⚑D22): IN es lo que debemos.
        self.assertEqual(self.rows(sentido="IN"), ["entregable", "respuesta", "otra obra"])
        self.assertEqual(self.rows(sentido="OUT"), ["nos deben"])
        self.assertEqual(self.rows(entidad=str(w.supplier.pk)), ["nos deben"])
        self.assertEqual(self.rows(obra=str(w.project.pk), estado="vencida"),
                         ["entregable", "respuesta"])  # fmt: skip
        self.assertEqual(self.rows(seccion=UNASSIGNED), ["entregable", "respuesta", "otra obra"])
        self.assertEqual(self.rows(desde="2026-04-01"), ["nos deben"])
        self.assertEqual(self.rows(clase="otra"), self.rows())

    def test_pagination_across_both(self) -> None:
        w = self.w
        for n in range(30):
            comm(w, TODAY + timedelta(days=n), subject=f"r{n:02d}")
            item(w, TODAY + timedelta(days=n), title=f"e{n:02d}")
        page, rows = pending_page(w.ctx(), FollowupFilters(), TODAY, "2")
        self.assertEqual((page.paginator.count, len(rows)), (60, 10))
        # El mismo día, por número: "ENT-…" va antes que "T-E-…".
        self.assertEqual([label(row) for row in rows][:4], ["e25", "r25", "e26", "r26"])

    def test_the_query_round_trips_with_the_class(self) -> None:
        filters = FollowupFilters.from_query({"clase": "entregables", "sentido": "IN"})
        self.assertEqual(filters.query, "sentido=IN&clase=entregables")
