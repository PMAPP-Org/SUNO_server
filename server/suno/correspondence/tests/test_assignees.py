"""Correspondencia C4a, spec 1.1, 1.2 y 6.3: quién puede ser responsable, responsable efectivo
y por defecto, y lo que ofrece el formulario a cada rol."""

from __future__ import annotations

import unittest
import uuid

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.context import RequestContext
from suno.core.models import AppUser, Communication, ProjectCorrespondenceSettings, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.access import readable_projects
from suno.correspondence.assignees import (
    assignable_users,
    assignee_options,
    correspondence_people,
    default_assignee_id,
    effective_assignee_id,
    filter_by_assignee,
    is_assignable,
    with_assignee,
)

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm, revoke

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class AssigneeTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_who_can_be_assigned(self) -> None:
        w = self.w
        make_user(w.org, username="sin-seccion", role=Role.VIEWER)
        inactive = make_user(w.org, username="inactivo", role=Role.VIEWER)
        grant_correspondence(w, inactive, SectionRole.CONTRIBUTOR)
        AppUser.objects.filter(pk=inactive.pk).update(is_active=False)
        elsewhere = make_user(w.org, username="otra-obra", role=Role.VIEWER)
        grant_correspondence(w, elsewhere, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        corr_world("Otra")
        found = assignable_users(w.ctx(), w.project)
        self.assertEqual({u.pk for u in found}, {w.admin.pk, w.contributor.pk, w.viewer.pk})
        self.assertEqual([str(u) for u in found], sorted(str(u) for u in found))
        self.assertTrue(is_assignable(w.ctx(), w.other_project.pk, elsewhere.pk))
        self.assertFalse(is_assignable(w.ctx(), w.project.pk, elsewhere.pk))
        # Sin Proyectos no podría abrir la comunicación (⚑D3).
        revoke(w.viewer, Section.PROJECTS)
        self.assertFalse(is_assignable(w.ctx(), w.project.pk, w.viewer.pk))
        self.assertIn(elsewhere, correspondence_people(w.ctx(), readable_projects(w.ctx())))

    def test_losing_access_reads_as_unassigned_and_keeps_the_field(self) -> None:
        w = self.w
        found = comm(w, TODAY, assignee=w.contributor)
        rows = with_assignee(w.ctx(), Communication.objects.filter(pk=found.pk))
        self.assertEqual(effective_assignee_id(w.ctx(), found), w.contributor.pk)
        self.assertEqual(rows.get().fu_assignee, w.contributor.pk)
        revoke(w.contributor)
        self.assertIsNone(effective_assignee_id(w.ctx(), found))
        self.assertIsNone(rows.get().fu_assignee)
        self.assertEqual(rows.get().assignee_id, w.contributor.pk)

    def test_filter(self) -> None:
        w = self.w
        mine = comm(w, TODAY, assignee=w.admin)
        other = comm(w, TODAY, assignee=w.contributor)
        free = comm(w, TODAY)
        rows = with_assignee(w.ctx(), Communication.objects.all())

        def found(value: str) -> set[object]:
            return set(filter_by_assignee(rows, value, w.admin.pk).values_list("pk", flat=True))

        self.assertEqual(found("yo"), {mine.pk})
        self.assertEqual(found("sin"), {free.pk})
        self.assertEqual(found(str(w.contributor.pk)), {other.pk})
        self.assertEqual(found(""), {mine.pk, other.pk, free.pk})

    def test_default_assignee(self) -> None:
        w = self.w
        self.assertIsNone(default_assignee_id(w.ctx(), w.project))
        ProjectCorrespondenceSettings.objects.create(
            org=w.org, project=w.project, default_assignee=w.viewer, updated_by=w.admin
        )
        self.assertEqual(default_assignee_id(w.ctx(), w.project), w.viewer.pk)
        self.assertIsNone(default_assignee_id(w.ctx(), w.other_project))
        revoke(w.viewer)
        self.assertIsNone(default_assignee_id(w.ctx(), w.project))

    def test_form_options(self) -> None:
        w = self.w
        everyone = {w.admin.pk, w.contributor.pk, w.viewer.pk}
        ctx = w.ctx(w.contributor)

        def options(
            who: RequestContext, current: uuid.UUID | None = None, creating: bool = False
        ) -> tuple[set[uuid.UUID], bool]:
            users, editable = assignee_options(
                who,
                w.project,
                current_id=current,
                creating=creating,
            )
            return {u.pk for u in users}, editable

        self.assertEqual(options(w.ctx(), w.viewer.pk), (everyone, True))
        self.assertEqual(options(ctx), ({w.contributor.pk}, True))
        # De otra persona: sale fijo (⚑D22).
        self.assertEqual(options(ctx, w.viewer.pk), ({w.viewer.pk}, False))
        ProjectCorrespondenceSettings.objects.create(
            org=w.org, project=w.project, default_assignee=w.viewer, updated_by=w.admin
        )
        self.assertEqual(options(ctx, creating=True), ({w.contributor.pk, w.viewer.pk}, True))
