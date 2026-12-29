"""Catálogo de materiales con el selector global de proyecto (ADR-0056): es de la
organización y no se filtra; con un proyecto, enlaza a los materiales de esa obra."""

from __future__ import annotations

import unittest

from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import Material, Project, Role
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

URL = "/plataforma/materiales/"


@skip_without_db
class MaterialCatalogSelectorTests(TestCase):
    def setUp(self) -> None:
        org = make_org("Materiales selector")
        self.user = make_user(org, username="mat-selector", role=Role.ADMIN)
        self.alpha, self.beta = (
            Project.objects.create(org=org, name=name, created_by=self.user)
            for name in ("Obra Alfa", "Obra Beta")
        )
        Material.objects.create(org=org, code="MAT-UNICO-77", name="Cemento gris", unit="bulto")
        self.client.force_login(self.user)

    def test_the_catalog_is_the_same_with_any_choice(self) -> None:
        everything = self.client.get(URL)
        chosen = self.client.get(URL, {"proyecto": str(self.alpha.pk)})
        for response in (everything, chosen):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "MAT-UNICO-77")

    def test_a_chosen_project_links_to_its_materials(self) -> None:
        self.assertNotContains(self.client.get(URL), "data-project-materials")
        chosen = self.client.get(URL, {"proyecto": str(self.beta.pk)})
        self.assertContains(chosen, f'href="/plataforma/proyectos/{self.beta.pk}/materiales/"')
        self.assertNotContains(chosen, f"/plataforma/proyectos/{self.alpha.pk}/materiales/")

    def test_no_link_without_costs_in_the_project(self) -> None:
        viewer = make_user(self.user.org, username="mat-consulta", role=Role.VIEWER)
        self.client.force_login(viewer)
        response = self.client.get(URL, {"proyecto": str(self.alpha.pk)})
        # Sin la sección Costos el catálogo no se abre (404); con ella y sin el proyecto, sin
        # enlace. En ningún caso un enlace que daría 404.
        self.assertNotContains(response, "data-project-materials", status_code=response.status_code)
