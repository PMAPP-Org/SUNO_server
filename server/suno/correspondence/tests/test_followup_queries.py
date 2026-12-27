"""Correspondencia C4a, spec 3, 4, 6.3 y 6.5: las secciones en SQL iguales a las puras, el
resumen, el contador y la lista de la organización."""

from __future__ import annotations

import itertools
import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.access import AccessScope, SectionRole
from suno.core.models import AppUser, Communication, CommunicationResponse, CorrespondenceSettings
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.access import readable_projects
from suno.correspondence.assignees import effective_assignee_id
from suno.correspondence.followup_queries import (
    FollowupFilters,
    audience_for,
    followup_rows,
    followup_summary,
    open_rows,
    section_filters,
    urgent_count,
)
from suno.correspondence.followup_rules import (
    ESCALATED,
    OVERDUE_MINE,
    OWED,
    SECTIONS,
    SOON_MINE,
    TODAY_MINE,
    UNASSIGNED,
    URGENT,
    FollowupSettings,
    cutoffs,
    is_stale,
    section_of,
)
from suno.correspondence.services import current_state

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm, revoke

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: Alrededor de cada corte: 30 días hábiles (08/02), escalamiento (17/03), hoy (20/03), fin de
#: semana y festivo (21 a 23/03) y último día de "pronto" (26/03).
DATES = [
    date(2026, 1, 15), date(2026, 2, 8), date(2026, 2, 9), date(2026, 3, 16), date(2026, 3, 17),
    date(2026, 3, 18), date(2026, 3, 19), TODAY, date(2026, 3, 21), date(2026, 3, 23),
    date(2026, 3, 24), date(2026, 3, 26), date(2026, 3, 27), date(2026, 4, 8),
]  # fmt: skip


class FollowupQueryCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def sections(self, user: AppUser | None = None) -> dict[str, list[str]]:
        found = followup_summary(self.w.ctx(user), TODAY)
        return {s.code: [row.subject for row in s.rows] for s in found.sections}


@skip_without_db
class SameRuleTests(FollowupQueryCase):
    def check(self, settings: FollowupSettings, today: date = TODAY) -> None:
        """Todas las filas, para cada rol: la sección en SQL es la de `section_of`, una sola, y el
        contador es la suma de las urgentes."""
        cut = cutoffs(today, settings)
        for user in (self.w.admin, self.w.contributor, self.w.viewer):
            ctx = self.w.ctx(user)
            audience = audience_for(ctx)
            expected: dict[Any, str | None] = {}
            urgent = 0
            for row in Communication.objects.all():
                state = current_state(ctx, row, today)
                section = section_of(
                    direction=row.direction, state=state, due=row.response_due_on,
                    assignee_id=effective_assignee_id(ctx, row), audience=audience, cut=cut,
                    project_id=row.project_id,
                )  # fmt: skip
                expected[row.pk] = section
                stale = is_stale(state, row.response_due_on, cut)
                urgent += section in URGENT and not stale
            found: dict[Any, str | None] = dict.fromkeys(expected)
            rows = open_rows(ctx, readable_projects(ctx))
            for code, condition in section_filters(ctx, audience, cut).items():
                for pk in rows.filter(condition).values_list("pk", flat=True):
                    self.assertIsNone(found[pk], "una comunicación en dos secciones")
                    found[pk] = code
            with self.subTest(user=user.username, settings=settings, today=today):
                self.assertEqual(found, expected)
                self.assertEqual(urgent_count(ctx, today), urgent)

    def test_sql_matches_the_pure_rule(self) -> None:
        w = self.w
        gone = AppUser.objects.create_user(username="retirado", password="x", org=w.org)
        people = (None, w.admin, w.contributor, w.viewer, gone)
        for direction, assignee, due in itertools.product(("IN", "OUT"), people, DATES):
            comm(w, due, direction=direction, assignee=assignee)
        # Las cerradas, anuladas, informativas y respondidas no tienen sección.
        comm(w, TODAY, closed_without_response_at="2026-03-01T00:00Z",
             closed_without_response_by=w.admin,
             closed_without_response_reason="Ya no aplica.")  # fmt: skip
        comm(w, TODAY, voided_at="2026-03-01T00:00Z", voided_by=w.admin,
             void_reason="Radicada dos veces.")  # fmt: skip
        comm(w, TODAY, requires_response=False, response_due_on=None)
        answered = comm(w, date(2026, 3, 19), assignee=w.admin)
        reply = comm(w, TODAY, direction="OUT", requires_response=False, response_due_on=None)
        CommunicationResponse.objects.create(
            org=w.org, request=answered, response=reply, created_by=w.admin
        )
        # Una respuesta anulada no responde: sigue vencida.
        reopened = comm(w, date(2026, 3, 19), assignee=w.admin)
        void = comm(w, TODAY, direction="OUT", requires_response=False, response_due_on=None,
                    voided_at="2026-03-01T00:00Z", voided_by=w.admin,
                    void_reason="Radicada dos veces.")  # fmt: skip
        CommunicationResponse.objects.create(
            org=w.org, request=reopened, response=void, created_by=w.admin
        )
        self.check(FollowupSettings())
        CorrespondenceSettings.objects.create(
            org=w.org, lead_business_days=1, escalate_after_business_days=1,
            stale_after_business_days=10, updated_by=w.admin,
        )  # fmt: skip
        self.check(FollowupSettings(1, 1, 10))

    def test_on_days_without_work(self) -> None:
        """Sábado, domingo y festivo (San José): los cortes caen en días no hábiles."""
        w = self.w
        for direction, assignee, due in itertools.product(
            ("IN", "OUT"), (None, w.admin, w.contributor), DATES
        ):
            comm(w, due, direction=direction, assignee=assignee)
        for today in (date(2026, 3, 21), date(2026, 3, 22), date(2026, 3, 23)):
            self.check(FollowupSettings(), today)


@skip_without_db
class SummaryTests(FollowupQueryCase):
    def test_one_in_each_section(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin, subject="vencida")
        comm(w, TODAY, assignee=w.admin, subject="hoy")
        comm(w, date(2026, 3, 26), assignee=w.admin, subject="pronto")
        comm(w, date(2026, 3, 24), subject="libre pronto")
        comm(w, date(2026, 3, 2), subject="libre vencida")
        comm(w, date(2026, 3, 17), assignee=w.contributor, subject="escalada")
        comm(w, date(2026, 3, 18), assignee=w.contributor, subject="aún no escala")
        comm(w, date(2026, 3, 19), direction="OUT", assignee=w.admin, subject="nos deben")
        comm(w, date(2026, 3, 18), direction="OUT", subject="nos deben, libre")
        comm(w, date(2026, 2, 8), assignee=w.admin, subject="antigua")
        comm(w, date(2026, 2, 8), direction="OUT", assignee=w.viewer, subject="antigua ajena")
        self.assertEqual(
            self.sections(),
            {
                OVERDUE_MINE: ["vencida"],
                TODAY_MINE: ["hoy"],
                SOON_MINE: ["pronto"],
                UNASSIGNED: ["libre vencida", "libre pronto"],
                ESCALATED: ["escalada"],
                OWED: ["nos deben, libre", "nos deben"],
            },
        )
        self.assertEqual(tuple(self.sections()), SECTIONS)
        self.assertEqual(followup_summary(w.ctx(), TODAY).stale, 1)
        self.assertEqual(
            self.sections(w.contributor),
            {
                OVERDUE_MINE: ["escalada", "aún no escala"],  # suyas
                UNASSIGNED: ["libre vencida", "libre pronto"],
            },
        )
        self.assertEqual(self.sections(w.viewer), {})

    def test_losing_access_moves_it_to_unassigned(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.contributor, subject="x")
        self.assertEqual(self.sections(), {})  # un día de atraso: todavía no escala
        self.assertEqual(urgent_count(w.ctx(w.contributor), TODAY), 1)
        revoke(w.contributor)
        self.assertEqual(self.sections(), {UNASSIGNED: ["x"]})
        self.assertEqual(urgent_count(w.ctx(), TODAY), 0)  # lo sin responsable no suma

    def test_project_scope(self) -> None:
        w = self.w
        comm(w, TODAY, subject="obra")
        comm(w, TODAY, subject="otra", project=w.other_project)
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        self.assertEqual(self.sections(w.contributor), {UNASSIGNED: ["otra"]})
        self.assertEqual(self.sections(), {UNASSIGNED: ["obra", "otra"]})
        comm(corr_world("Ajena"), TODAY)
        self.assertEqual(self.sections(), {UNASSIGNED: ["obra", "otra"]})

    def test_fifty_rows_per_section(self) -> None:
        for _ in range(52):
            comm(self.w, TODAY)
        section = followup_summary(self.w.ctx(), TODAY).sections[0]
        self.assertEqual((len(section.rows), section.total), (50, 52))


@skip_without_db
class ListTests(FollowupQueryCase):
    def rows(self, user: AppUser | None = None, **query: str) -> list[str]:
        filters = FollowupFilters.from_query(query)
        return [r.subject for r in followup_rows(self.w.ctx(user), filters, TODAY)]

    def test_filters(self) -> None:
        w = self.w
        comm(w, date(2026, 2, 8), subject="antigua", assignee=w.admin)
        comm(w, date(2026, 3, 18), subject="vencida", assignee=w.contributor)
        comm(w, TODAY, subject="pronto", project=w.other_project)
        comm(w, date(2026, 4, 8), subject="pendiente", direction="OUT", sender_entity=None)
        comm(w, TODAY, subject="informativa", requires_response=False, response_due_on=None)
        self.assertEqual(self.rows(), ["antigua", "vencida", "pronto", "pendiente"])
        self.assertEqual(self.rows(estado="pendiente"), ["pendiente"])
        self.assertEqual(self.rows(estado="pronto"), ["pronto"])
        self.assertEqual(self.rows(estado="vencida"), ["vencida"])
        self.assertEqual(self.rows(estado="antiguas"), ["antigua"])
        self.assertEqual(self.rows(estado="todas")[-1], "informativa")
        self.assertEqual(self.rows(responsable="yo"), ["antigua"])
        self.assertEqual(self.rows(responsable="sin"), ["pronto", "pendiente"])
        self.assertEqual(self.rows(responsable=str(w.contributor.pk)), ["vencida"])
        self.assertEqual(self.rows(sentido="OUT"), ["pendiente"])
        self.assertEqual(self.rows(obra=str(w.other_project.pk)), ["pronto"])
        self.assertEqual(self.rows(entidad=str(w.supplier.pk)), [])
        self.assertEqual(self.rows(desde="2026-03-19", hasta="2026-03-31"), ["pronto"])
        self.assertEqual(self.rows(seccion=UNASSIGNED), ["pronto"])
        self.assertEqual(self.rows(seccion="antiguas"), ["antigua"])
        self.assertEqual(self.rows(estado="raro", responsable="nadie", seccion="x"), self.rows())

    def test_another_organization_or_project_is_empty(self) -> None:
        w, other = self.w, corr_world("Ajena")
        comm(other, TODAY, subject="ajena")
        comm(w, TODAY, subject="propia")
        self.assertEqual(self.rows(obra=str(other.project.pk)), [])
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        self.assertEqual(self.rows(w.contributor, obra=str(w.project.pk), estado="todas"), [])

    def test_the_query_round_trips(self) -> None:
        query = {"seccion": UNASSIGNED, "responsable": "sin", "estado": "pronto", "sentido": "IN"}
        filters = FollowupFilters.from_query(query)
        self.assertEqual(
            filters.query, "responsable=sin&sentido=IN&estado=pronto&seccion=unassigned"
        )
