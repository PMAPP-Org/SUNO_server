"""Correspondencia C4a, spec 2, 6.2 y 6.9: asignar, tomar y soltar, radicar y editar con
responsable, y la configuración de la obra y de la organización."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.audit import AuditAction
from suno.core.models import (
    AppUser,
    AuditEvent,
    Communication,
    CorrespondenceSettings,
    ProjectCorrespondenceSettings,
    Role,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.followup import assign, set_org_settings, set_project_settings
from suno.correspondence.followup_queries import load_settings
from suno.correspondence.followup_rules import FollowupSettings
from suno.correspondence.services import update_communication, void_communication

from .factories import TODAY, corr_world, data, grant_correspondence, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class FollowupServiceCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.request = register(self.w)

    def events(self, action: str) -> list[dict[str, Any]]:
        return [e.metadata for e in AuditEvent.objects.filter(action=action).order_by("created_at")]

    def assign(self, user: AppUser | None, *, by: AppUser | None = None) -> Communication:
        return assign(self.w.ctx(by), self.w.project, self.request.pk, user.pk if user else None)


@skip_without_db
class AssignTests(FollowupServiceCase):
    def test_the_manager_assigns_and_only_changes_are_audited(self) -> None:
        w = self.w
        found = self.assign(w.contributor)
        self.assertEqual(found.assignee_id, w.contributor.pk)
        self.assertIsNotNone(found.assigned_at)
        self.assign(w.contributor)
        self.assign(w.viewer)
        self.assertIsNone(self.assign(None).assigned_at)
        events = self.events(AuditAction.COMMUNICATION_ASSIGNED)
        self.assertEqual(
            [(e["from"], e["to"]) for e in events],
            [
                (None, str(w.contributor.pk)),
                (str(w.contributor.pk), str(w.viewer.pk)),
                (str(w.viewer.pk), None),
            ],
        )
        self.assertEqual(events[0]["to_name"], str(w.contributor))

    def test_rejects_who_cannot_read_the_project(self) -> None:
        w = self.w
        inactive = make_user(w.org, username="inactivo", role=Role.VIEWER)
        grant_correspondence(w, inactive, SectionRole.CONTRIBUTOR)
        AppUser.objects.filter(pk=inactive.pk).update(is_active=False)
        elsewhere = make_user(w.org, username="otra-obra", role=Role.VIEWER)
        grant_correspondence(w, elsewhere, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        outsider = make_user(w.org, username="sin-seccion", role=Role.VIEWER)
        for user in (inactive, elsewhere, outsider, corr_world("Otra").admin):
            with self.subTest(user.username), self.assertRaises(CorrespondenceRejected):
                self.assign(user)
        self.assertEqual(self.events(AuditAction.COMMUNICATION_ASSIGNED), [])

    def test_the_contributor_takes_and_releases_but_never_takes_from_others(self) -> None:
        w = self.w
        self.assertEqual(self.assign(w.contributor, by=w.contributor).assignee_id, w.contributor.pk)
        with self.assertRaises(PermissionDenied):
            self.assign(w.viewer, by=w.contributor)
        self.assertIsNone(self.assign(None, by=w.contributor).assignee_id)
        with self.assertRaises(PermissionDenied):
            self.assign(w.viewer, by=w.contributor)
        self.assign(w.viewer)
        for target in (w.contributor, None):
            with self.assertRaises(PermissionDenied):
                self.assign(target, by=w.contributor)
        # El responsable perdió el acceso: se lee como sin responsable y la puede tomar.
        AppUser.objects.filter(pk=w.viewer.pk).update(is_active=False)
        self.assertEqual(self.assign(w.contributor, by=w.contributor).assignee_id, w.contributor.pk)

    def test_the_viewer_does_not_assign(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.assign(self.w.viewer, by=self.w.viewer)

    def test_another_project_is_404(self) -> None:
        w = self.w
        with self.assertRaises(Http404):
            assign(w.ctx(), w.other_project, self.request.pk, w.contributor.pk)

    def test_voiding_keeps_the_assignee_and_blocks_changes(self) -> None:
        w = self.w
        self.assign(w.contributor)
        void_communication(w.ctx(), w.project, self.request.pk, "Radicada dos veces.")
        self.assertEqual(
            Communication.objects.get(pk=self.request.pk).assignee_id, w.contributor.pk
        )
        with self.assertRaises(CorrespondenceRejected):
            self.assign(w.viewer)


@skip_without_db
class RegisterAndEditTests(FollowupServiceCase):
    def test_register_with_an_assignee(self) -> None:
        w = self.w
        found = register(w, data(w, assignee_id=w.viewer.pk))
        self.assertEqual(found.assignee_id, w.viewer.pk)
        self.assertIsNotNone(found.assigned_at)
        events = self.events(AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual([e["assignee"] for e in events], [None, str(w.viewer.pk)])
        with self.assertRaises(CorrespondenceRejected):
            register(w, data(w, assignee_id=corr_world("Otra").admin.pk))

    def test_the_contributor_registers_for_himself_or_the_default(self) -> None:
        w = self.w
        own = register(w, data(w, assignee_id=w.contributor.pk), user=w.contributor)
        self.assertEqual(own.assignee_id, w.contributor.pk)
        with self.assertRaises(PermissionDenied):
            register(w, data(w, assignee_id=w.viewer.pk), user=w.contributor)
        set_project_settings(w.ctx(), w.project, w.viewer.pk)
        found = register(w, data(w, assignee_id=w.viewer.pk), user=w.contributor)
        self.assertEqual(found.assignee_id, w.viewer.pk)

    def test_editing_only_touches_the_assignee_when_asked(self) -> None:
        w = self.w
        self.assign(w.viewer)
        update_communication(w.ctx(), w.project, self.request.pk, data(w, subject="Otro"))
        self.request.refresh_from_db()
        self.assertEqual((self.request.subject, self.request.assignee_id), ("Otro", w.viewer.pk))
        update_communication(
            w.ctx(), w.project, self.request.pk, data(w, assignee_id=w.contributor.pk), assign=True
        )
        self.request.refresh_from_db()
        self.assertEqual(self.request.assignee_id, w.contributor.pk)
        self.assertEqual(len(self.events(AuditAction.COMMUNICATION_ASSIGNED)), 2)
        self.assign(w.viewer)
        with self.assertRaises(PermissionDenied):
            update_communication(
                w.ctx(w.contributor), w.project, self.request.pk,
                data(w, subject="No pasa", assignee_id=w.contributor.pk), assign=True,
            )  # fmt: skip


@skip_without_db
class SettingsTests(FollowupServiceCase):
    def test_project_settings(self) -> None:
        w = self.w
        set_project_settings(w.ctx(), w.project, w.contributor.pk)
        set_project_settings(w.ctx(), w.project, w.contributor.pk)
        set_project_settings(w.ctx(), w.project, None)
        self.assertEqual(
            [
                (e["before"], e["after"])
                for e in self.events(AuditAction.CORRESPONDENCE_PROJECT_SETTINGS_CHANGED)
            ],
            [(None, str(w.contributor.pk)), (str(w.contributor.pk), None)],
        )
        self.assertEqual(ProjectCorrespondenceSettings.objects.count(), 1)
        with self.assertRaises(PermissionDenied):
            set_project_settings(w.ctx(w.contributor), w.project, w.contributor.pk)
        with self.assertRaises(CorrespondenceRejected):
            set_project_settings(w.ctx(), w.project, corr_world("Otra").admin.pk)

    def test_org_settings(self) -> None:
        w = self.w
        self.assertEqual(load_settings(w.ctx()), FollowupSettings())
        set_org_settings(w.ctx(), FollowupSettings())
        self.assertFalse(CorrespondenceSettings.objects.exists())
        wanted = FollowupSettings(5, 10, 60)
        set_org_settings(w.ctx(), wanted)
        set_org_settings(w.ctx(), wanted)
        self.assertEqual(load_settings(w.ctx()), wanted)
        self.assertEqual(load_settings(corr_world("Otra").ctx()), FollowupSettings())
        events = self.events(AuditAction.CORRESPONDENCE_SETTINGS_CHANGED)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["after"]["stale_after_business_days"], 60)
        with self.assertRaises(CorrespondenceRejected):
            set_org_settings(w.ctx(), FollowupSettings(3, 30, 30))

    def test_org_settings_need_the_whole_organization(self) -> None:
        w = self.w
        grant_correspondence(w, w.contributor, SectionRole.MANAGER,
                             scope=AccessScope.PROJECTS, projects=[w.project])  # fmt: skip
        with self.assertRaises(PermissionDenied):
            set_org_settings(w.ctx(w.contributor), FollowupSettings(5, 10, 60))
        # En su obra sí es Gestor.
        set_project_settings(w.ctx(w.contributor), w.project, w.contributor.pk)
        with self.assertRaises(PermissionDenied):
            set_project_settings(w.ctx(w.contributor), w.other_project, w.contributor.pk)
