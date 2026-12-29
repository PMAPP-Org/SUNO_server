"""Correspondencia con el selector global de proyecto (ADR-0056): «Mis pendientes» y la lista
de la organización muestran solo la obra elegida."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import AppUser, Project, Role
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.core.tests.project_selector_support import SelectorContract, make_narrow_user

from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PENDING = "/plataforma/correspondencia/pendientes/"


class CorrespondenceWorld:
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)  # type: ignore[attr-defined]
        self.w = corr_world("Selector")
        self.user = self.w.admin
        self.alpha, self.beta = self.w.project, self.w.other_project
        comm(self.w, date(2026, 3, 19), subject="Asunto Alfazeta", project=self.alpha)
        comm(self.w, date(2026, 3, 19), subject="Asunto Betaomega", project=self.beta)
        other = make_org("Correspondencia ajena")
        self.foreign = Project.objects.create(
            org=other,
            name="Obra Foránea",
            created_by=make_user(other, username="corr-ajeno", role=Role.ADMIN),
        )
        self.alpha_marks: tuple[str, ...] = ("Asunto Alfazeta",)
        self.beta_marks: tuple[str, ...] = ("Asunto Betaomega",)
        self.narrow_user: AppUser | None = make_narrow_user(
            self.user, self.alpha, self.beta,
            module={"CORRESPONDENCE": "VIEWER"}, other={"INVENTORY": "INVENTORY_REQUESTER"},
        )  # fmt: skip


@skip_without_db
class PendingSelectorTests(CorrespondenceWorld, SelectorContract, TestCase):
    url = PENDING


@skip_without_db
class PendingListSelectorTests(CorrespondenceWorld, SelectorContract, TestCase):
    url = PENDING + "todas/"

    def test_the_list_filter_shows_the_chosen_project_and_the_url_wins(self) -> None:
        response = self.page(proyecto=str(self.alpha.pk))
        self.assertEqual(response.context["filters"].project_id, self.alpha.pk)
        self.assertContains(response, f"obra={self.alpha.pk}")
        # Un `?obra=` explícito manda sobre el selector; vacío es «todas».
        self.assert_marks(self.page(obra=str(self.beta.pk)), self.beta_marks, self.alpha_marks)
        self.assert_marks(self.page(obra=""), self.alpha_marks + self.beta_marks, ())
