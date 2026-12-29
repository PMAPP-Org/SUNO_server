"""Cierres con el selector global de proyecto (ADR-0056): la matriz muestra solo la obra
elegida; con «Todos», la de toda la organización."""

from __future__ import annotations

import unittest

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import Project, Role
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.core.tests.project_selector_support import SelectorContract, make_narrow_user

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class ClosingMatrixSelectorTests(SelectorContract, TestCase):
    url = "/plataforma/cierres/"

    def setUp(self) -> None:
        org = make_org("Cierres selector")
        self.user = make_user(org, username="cierres-selector", role=Role.ADMIN)
        self.alpha, self.beta = (
            Project.objects.create(org=org, name=name, created_by=self.user)
            for name in ("Obra Alfa", "Obra Beta")
        )
        other = make_org("Cierres ajena")
        self.foreign = Project.objects.create(
            org=other,
            name="Obra Foránea",
            created_by=make_user(other, username="cierres-ajeno", role=Role.ADMIN),
        )
        # El enlace de cada fila (el nombre también sale en el selector).
        self.alpha_marks = (f'href="/plataforma/proyectos/{self.alpha.pk}/cierres/"',)
        self.beta_marks = (f'href="/plataforma/proyectos/{self.beta.pk}/cierres/"',)
        self.narrow_user = make_narrow_user(
            self.user, self.alpha, self.beta,
            module={"COSTS": "VIEWER"}, other={"INVENTORY": "INVENTORY_REQUESTER"},
        )  # fmt: skip

    def test_rows_follow_the_project(self) -> None:
        rows = self.page(proyecto=str(self.beta.pk)).context["matrix"].rows
        self.assertEqual([row.project.pk for row in rows], [self.beta.pk])
        self.assertEqual(len(self.page(proyecto="todos").context["matrix"].rows), 2)
