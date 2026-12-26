"""Correspondencia C4b con los roles por proyecto de #222 (ADR-0047): Gestor en A y
Colaborador en B. Lo que depende del rol sigue al rol de cada obra, también para los
entregables, en "Mis pendientes" y en el contador."""

from __future__ import annotations

import itertools
import unittest
from datetime import date

from suno.core import policies
from suno.core.models import DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.followup_queries import followup_summary, urgent_count
from suno.correspondence.followup_rules import ESCALATED, OWED, UNASSIGNED, FollowupSettings

from .deliverable_factories import item
from .factories import TODAY
from .test_deliverable_followup import DeliverableRuleCase, label
from .test_followup_project_roles import MixedCase, mixed
from .test_followup_queries import DATES

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LATE = date(2026, 3, 16)  # 4 días hábiles de atraso: escala


@skip_without_db
class DeliverablePolicyTests(MixedCase):
    def test_the_role_of_each_project(self) -> None:
        ctx, a, b = self.ctx, self.a, self.b
        self.assertTrue(policies.can_manage_deliverables(ctx, a))
        self.assertFalse(policies.can_manage_deliverables(ctx, b))
        for site in (a, b):
            self.assertTrue(policies.can_create_deliverable(ctx, site))
            self.assertTrue(policies.can_update_deliverable(ctx, site))


@skip_without_db
class DeliverableSectionTests(MixedCase):
    def test_escalated_and_unassigned_follow_the_project_role(self) -> None:
        w = self.w
        item(w, LATE, assignee=w.viewer, title="escala en A")
        item(w, LATE, assignee=w.viewer, title="no escala en B", project=self.b)
        item(w, TODAY, title="libre en A")
        item(w, TODAY, title="libre en B", project=self.b)
        item(w, LATE, direction="IN", title="nos deben en A")
        item(w, LATE, direction="IN", title="nos deben en B", project=self.b)
        found = {
            s.code: [label(row) for row in s.rows]
            for s in followup_summary(self.ctx, TODAY).sections
        }
        self.assertEqual(found[ESCALATED], ["escala en A"])
        self.assertEqual(found[UNASSIGNED], ["libre en A", "libre en B"])
        self.assertEqual(found[OWED], ["nos deben en A"])
        self.assertEqual(urgent_count(self.ctx, TODAY), 1)


@skip_without_db
class DeliverableSameRuleMixedTests(DeliverableRuleCase):
    """La regla en SQL sigue igual a la pura cuando el rol cambia de una obra a otra."""

    def test_sql_matches_with_mixed_roles(self) -> None:
        mixed(self.w)
        w = self.w
        for project, direction, assignee, due in itertools.product(
            (w.project, w.other_project), ("OUT", "IN"), (None, w.admin, w.contributor, w.viewer),
            DATES,
        ):  # fmt: skip
            item(w, due, direction=direction, assignee=assignee, project=project)
        self.check(FollowupSettings())


@skip_without_db
class DeliverableActionTests(MixedCase):
    def test_reschedule_only_where_manager(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        for site, expected in ((self.a, 302), (self.b, 403)):
            with self.subTest(project=site.name):
                found = item(w, date(2026, 4, 6), project=site)
                root = f"/plataforma/proyectos/{site.pk}/correspondencia/entregables/{found.pk}/"
                response = self.client.post(root + "reprogramar/", {
                    "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
                    "shown_due": "2026-04-06",
                })  # fmt: skip
                self.assertEqual(response.status_code, expected)
                self.assertEqual(
                    "Reprogramar</button>" in self.client.get(root).content.decode(),
                    expected == 302,
                )

    def test_series_only_where_manager(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        for site, expected in ((self.a, 200), (self.b, 403)):
            series = DeliverableSeries.objects.create(
                org=w.org, project=site, title="Informe", direction="OUT",
                counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
                start_on=date(2026, 4, 6), count=1, created_by=w.admin,
            )  # fmt: skip
            root = f"/plataforma/proyectos/{site.pk}/correspondencia/entregables/"
            url = f"{root}series/{series.pk}/editar/"
            with self.subTest(project=site.name):
                self.assertEqual(self.client.get(url).status_code, expected)

    def test_reschedule_the_own_one_where_contributor(self) -> None:
        """Decisión del usuario del 2026-12-26: en B es Colaborador; si es el responsable del
        entregable, lo reprograma, pero no lo cierra ni lo anula. El Gestor de A no gana nada
        en B por serlo en A."""
        w = self.w
        self.client.force_login(w.contributor)
        found = item(w, date(2026, 4, 6), project=self.b, assignee=w.contributor)
        root = f"/plataforma/proyectos/{self.b.pk}/correspondencia/entregables/{found.pk}/"
        page = self.client.get(root).content.decode()
        self.assertIn("Reprogramar</button>", page)
        self.assertNotIn("Cerrar sin entrega</button>", page)
        response = self.client.post(root + "reprogramar/", {
            "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
            "shown_due": "2026-04-06",
        })  # fmt: skip
        self.assertEqual(response.status_code, 302)
        found.refresh_from_db()
        self.assertEqual(found.due_on, date(2026, 4, 10))
        self.assertEqual(
            self.client.post(
                root + "cerrar/", {"cierre-reason": "Ya no lo piden más."}
            ).status_code,
            403,
        )
