"""Correspondencia C1, spec 1.4, 5 y 6: estado en SQL igual al puro, filtros, tablero,
promedios, resumen por entidad e historial."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from decimal import Decimal

from django.http import Http404
from django.test import TestCase

from suno.core.access import AccessScope, SectionRole
from suno.core.models import Communication, CorrespondenceEntity
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import services, states
from suno.correspondence.access import get_correspondence_project, readable_projects
from suno.correspondence.queries import (
    RegisterFilters,
    dashboard,
    entity_summary,
    history,
    register_rows,
)

from .factories import TODAY, corr_world, data, grant_correspondence, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class QueryTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        w, ctx = self.w, self.w.ctx()
        # Una por estado. Hoy es 20/03/2026.
        self.pending = register(w, data(w, subject="Pendiente"))  # vence 08/04
        self.overdue = register(w, data(w, subject="Vencida", received_on=date(2026, 3, 2),
                                        response_due_on=date(2026, 3, 16)))  # fmt: skip
        self.on_time = register(w, data(w, subject="A tiempo", received_on=date(2026, 3, 2),
                                        response_due_on=date(2026, 3, 16)))  # fmt: skip
        answer = register(w, outbound(w, subject="Respuesta", received_on=date(2026, 3, 10),
                                      responds_to=(self.on_time.filing_number,)))  # fmt: skip
        self.late = register(w, data(w, subject="Tarde", received_on=date(2026, 3, 2),
                                     response_due_on=date(2026, 3, 5)))  # fmt: skip
        services.link_response(ctx, w.project, self.late.pk, answer.filing_number)
        self.closed = register(w, data(w, subject="Cerrada"))
        services.close_without_response(
            ctx, w.project, self.closed.pk, "Ya no aplica la solicitud."
        )
        self.voided = register(w, data(w, subject="Anulada"))
        services.void_communication(ctx, w.project, self.voided.pk, "Radicada dos veces.")
        self.owed = register(w, outbound(w, subject="Nos deben", type_id=w.oficio.pk,
                                         requires_response=True,
                                         response_due_on=date(2026, 3, 25)))  # fmt: skip
        self.answer = answer

    def rows(self, **filters: object) -> list[str]:
        found = register_rows(self.w.ctx(), self.w.project, RegisterFilters(**filters), TODAY)  # type: ignore[arg-type]
        return [row.subject for row in found]

    def test_the_sql_state_matches_the_pure_one(self) -> None:
        ctx = self.w.ctx()
        for row in register_rows(ctx, self.w.project, RegisterFilters(), TODAY):
            with self.subTest(row.subject):
                expected = services.current_state(ctx, Communication.objects.get(pk=row.pk), TODAY)
                self.assertEqual(row.state, expected)
        found = {
            r.subject: r.state for r in register_rows(ctx, self.w.project, RegisterFilters(), TODAY)
        }
        self.assertEqual(found["Pendiente"], states.PENDING)
        self.assertEqual(found["Vencida"], states.OVERDUE)
        self.assertEqual(found["A tiempo"], states.ANSWERED_ON_TIME)
        self.assertEqual(found["Tarde"], states.ANSWERED_LATE)
        self.assertEqual(found["Cerrada"], states.CLOSED)
        self.assertEqual(found["Anulada"], states.VOID)
        self.assertEqual(found["Respuesta"], states.NO_RESPONSE_NEEDED)

    def test_filters(self) -> None:
        self.assertEqual(self.rows(state=states.OVERDUE), ["Vencida"])
        self.assertEqual(set(self.rows(direction="OUT")), {"Respuesta", "Nos deben"})
        self.assertEqual(set(self.rows(type_id=self.w.informe.pk)), {"Respuesta"})
        self.assertEqual(self.rows(text="tarde"), ["Tarde"])
        self.assertEqual(self.rows(text=self.closed.filing_number.lower()), ["Cerrada"])
        self.assertEqual(set(self.rows(date_from=date(2026, 3, 2), date_to=date(2026, 3, 9))),
                         {"Vencida", "A tiempo", "Tarde"})  # fmt: skip
        self.assertEqual(self.rows(entity_id=self.w.supplier.pk), [])
        self.assertEqual(
            len(self.rows(entity_id=self.w.supervisor.pk)), 8
        )  # remitente o destinataria

    def test_filters_from_the_query_ignore_unknown_values(self) -> None:
        filters = RegisterFilters.from_query(
            {"sentido": "X", "estado": "raro", "tipo": "no-uuid", "desde": "ayer", "texto": " ab "}
        )
        self.assertEqual(filters, RegisterFilters(text="ab"))
        self.assertEqual(filters.query, "texto=ab")

    def test_dashboard(self) -> None:
        board = dashboard(self.w.ctx(), self.w.project, TODAY)
        self.assertEqual((board.owe_pending, board.owe_overdue), (1, 1))
        self.assertEqual((board.owed_pending, board.owed_overdue), (1, 0))
        self.assertEqual(board.due_soon, 1)  # la de "Nos deben", que vence el 25/03
        # Con límite en los últimos 90 días: a tiempo 1, tarde 1, vencida 1 → 33,3 %.
        self.assertEqual(board.on_time_pct, Decimal("33.3"))
        # Entrantes respondidas: del 02/03 al 10/03 = 6 días hábiles, dos veces.
        self.assertEqual(board.owe_avg_days, Decimal("6.0"))
        self.assertIsNone(board.owed_avg_days)

    def test_dashboard_without_measured_requests(self) -> None:
        board = dashboard(self.w.ctx(), self.w.other_project, TODAY)
        self.assertIsNone(board.on_time_pct)
        self.assertEqual(board.owe_pending, 0)

    def test_history_shows_links_on_both_sides(self) -> None:
        actions = [e.action for e in history(self.w.ctx(), self.answer)]
        self.assertIn("communication.registered", actions)
        self.assertIn("communication.response_linked", actions)

    def test_entity_summary_only_counts_readable_projects(self) -> None:
        w = self.w
        register(w, data(w, subject="En la otra obra"), project=w.other_project)
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        ctx = w.ctx(w.contributor)
        summary = entity_summary(ctx, w.supervisor, readable_projects(ctx), TODAY)
        self.assertEqual([row.subject for row in summary.rows], ["En la otra obra"])
        self.assertEqual((summary.owe_pending, summary.total), (1, 1))
        full = entity_summary(w.ctx(), w.supervisor, readable_projects(w.ctx()), TODAY)
        self.assertEqual(full.total, 9)
        self.assertEqual(full.owe_avg_days, Decimal("6.0"))
        self.assertEqual(
            entity_summary(w.ctx(), w.supplier, readable_projects(w.ctx()), TODAY).total, 0
        )

    def test_project_access(self) -> None:
        w = self.w
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        with self.assertRaises(Http404):
            get_correspondence_project(w.ctx(w.contributor), w.project.pk)
        self.assertEqual(get_correspondence_project(w.ctx(w.contributor), w.other_project.pk),
                         w.other_project)  # fmt: skip
        other = corr_world("Otra")
        with self.assertRaises(Http404):
            get_correspondence_project(other.ctx(), w.project.pk)
        CorrespondenceEntity.objects.all()  # el directorio no depende del alcance de la obra
