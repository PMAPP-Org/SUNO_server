"""Correspondencia C4a sobre los roles por proyecto de #222 (ADR-0047, ⚑D29): Gestor en una obra
y Colaborador en otra. Lo que dependa del rol sigue al rol de cada obra, como `has_capability`."""

from __future__ import annotations

import io
import unittest
import unittest.mock as mock
import zipfile
from datetime import date
from typing import Any

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core import policies
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_project_roles
from suno.core.models import Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.access import readable_projects
from suno.correspondence.assignees import Assignable, assignable_users, correspondence_people
from suno.correspondence.followup_queries import (
    escalated_reach,
    followup_summary,
    unassigned_reach,
    urgent_count,
)
from suno.correspondence.followup_rules import ESCALATED, OWED, UNASSIGNED

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm
from .test_followup_queries import SameRuleTests

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LATE = date(2026, 3, 16)  # 4 días hábiles de atraso: escala


def mixed(world: Any) -> None:
    """El Colaborador pasa a Gestor en `project` y sigue de Colaborador en `other_project`."""
    grant_correspondence(world, world.contributor, SectionRole.CONTRIBUTOR,
                         scope=AccessScope.PROJECTS,
                         projects=[world.project, world.other_project])  # fmt: skip
    set_project_roles(
        world.ctx(),
        user_id=world.contributor.pk,
        project_id=world.project.pk,
        roles={str(Section.CORRESPONDENCE): str(SectionRole.MANAGER)},
    )


class MixedCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        mixed(self.w)
        self.ctx = self.w.ctx(self.w.contributor)
        self.a, self.b = self.w.project, self.w.other_project


@skip_without_db
class PolicyTests(MixedCase):
    def test_the_role_of_each_project(self) -> None:
        ctx, a, b = self.ctx, self.a, self.b
        self.assertTrue(policies.can_reassign_correspondence(ctx, a))
        self.assertFalse(policies.can_reassign_correspondence(ctx, b))
        self.assertTrue(policies.can_extend_correspondence(ctx, a))
        self.assertFalse(policies.can_extend_correspondence(ctx, b))
        for site in (a, b):
            self.assertTrue(
                policies.can_take_correspondence(ctx, Assignable(site.org_id, site.pk, None))
            )
        # La configuración de la organización pide serlo en toda la organización.
        self.assertFalse(policies.can_manage_correspondence_followup(ctx, ctx.org_id))
        # "En alguna obra": las filas se limitan después a cada obra.
        self.assertTrue(policies.can_see_escalated_correspondence(ctx, ctx.org_id))
        self.assertEqual(escalated_reach(ctx).projects, frozenset({a.pk}))
        self.assertEqual(unassigned_reach(ctx).projects, frozenset({a.pk, b.pk}))

    def test_contributor_here_and_viewer_there(self) -> None:
        w = self.w
        set_project_roles(w.ctx(), user_id=w.contributor.pk, project_id=self.a.pk,
                          roles={str(Section.CORRESPONDENCE): str(SectionRole.VIEWER)})  # fmt: skip
        ctx = w.ctx(w.contributor)
        self.assertFalse(policies.can_see_escalated_correspondence(ctx, ctx.org_id))
        self.assertEqual(unassigned_reach(ctx).projects, frozenset({self.b.pk}))
        self.assertFalse(
            policies.can_take_correspondence(ctx, Assignable(w.org.pk, self.a.pk, None))
        )


@skip_without_db
class SectionTests(MixedCase):
    def sections(self) -> dict[str, list[str]]:
        found = followup_summary(self.ctx, TODAY)
        return {s.code: [row.subject for row in s.rows] for s in found.sections}

    def test_escalated_and_unassigned_follow_the_project_role(self) -> None:
        w = self.w
        comm(w, LATE, assignee=w.viewer, subject="escala en A")
        comm(w, LATE, assignee=w.viewer, subject="no escala en B", project=self.b)
        comm(w, TODAY, subject="libre en A")
        comm(w, TODAY, subject="libre en B", project=self.b)
        comm(w, LATE, direction="OUT", subject="nos deben en A")
        comm(w, LATE, direction="OUT", subject="nos deben en B", project=self.b)
        found = self.sections()
        self.assertEqual(found[ESCALATED], ["escala en A"])
        self.assertEqual(found[UNASSIGNED], ["libre en A", "libre en B"])
        self.assertEqual(found[OWED], ["nos deben en A"])
        self.assertEqual(urgent_count(self.ctx, TODAY), 1)

    def test_the_list_by_section(self) -> None:
        w = self.w
        comm(w, LATE, assignee=w.viewer, subject="escala en A")
        comm(w, LATE, assignee=w.viewer, subject="no escala en B", project=self.b)
        self.client.force_login(w.contributor)
        page = self.client.get("/plataforma/correspondencia/pendientes/todas/",
                               {"seccion": ESCALATED})  # fmt: skip
        self.assertEqual([row[0].subject for row in page.context["rows"]], ["escala en A"])


@skip_without_db
class SameRuleMixedTests(SameRuleTests):
    """La regla en SQL sigue igual a la pura cuando el rol cambia de una obra a otra."""

    def test_sql_matches_the_pure_rule(self) -> None:
        mixed(self.w)
        super().test_sql_matches_the_pure_rule()

    def test_on_days_without_work(self) -> None:
        mixed(self.w)
        super().test_on_days_without_work()


@skip_without_db
class ActionTests(MixedCase):
    def test_reassign_and_extend_only_where_manager(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        for site, expected in ((self.a, 302), (self.b, 403)):
            with self.subTest(project=site.name):
                item = comm(w, TODAY, assignee=w.admin, project=site)
                root = f"/plataforma/proyectos/{site.pk}/correspondencia/{item.pk}/"
                response = self.client.post(
                    root + "responsable/", {"responsable": str(w.viewer.pk)}
                )
                self.assertEqual(response.status_code, expected)
                self.assertEqual(
                    "Prorrogar</button>" in self.client.get(root).content.decode(),
                    expected == 302,
                )

    def test_export_only_where_it_exports(self) -> None:
        w = self.w
        comm(w, TODAY, subject="en A")
        comm(w, TODAY, subject="en B", project=self.b)
        self.client.force_login(w.contributor)
        response = self.client.get("/plataforma/correspondencia/pendientes/todas.xlsx")
        self.assertEqual(response.status_code, 200)
        sheet = zipfile.ZipFile(io.BytesIO(response.content)).read("xl/worksheets/sheet1.xml")
        self.assertIn(b"en A", sheet)
        self.assertNotIn(b"en B", sheet)


@skip_without_db
class AssigneeTests(MixedCase):
    def test_who_can_be_responsible_does_not_depend_on_the_role(self) -> None:
        w = self.w
        only_b = make_user(w.org, username="solo-b", role=Role.VIEWER)
        grant_correspondence(w, only_b, SectionRole.VIEWER,
                             scope=AccessScope.PROJECTS, projects=[self.b])  # fmt: skip
        ctx = w.ctx()
        self.assertIn(w.contributor, assignable_users(ctx, self.a))
        self.assertIn(w.contributor, assignable_users(ctx, self.b))
        self.assertNotIn(only_b, assignable_users(ctx, self.a))
        self.assertIn(only_b, correspondence_people(self.ctx, readable_projects(self.ctx)))
