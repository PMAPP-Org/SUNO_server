"""Directorio y tipos de la organización (spec 5.4, 5.5 y 5.7)."""

from __future__ import annotations

import unittest
import unittest.mock as mock

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import CommunicationType, CorrespondenceContact, CorrespondenceEntity, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, data, grant_correspondence, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROOT = "/plataforma/correspondencia/"
#: Tipos de comunicación: ⚙ Configuración ▸ De la organización ▸ Correspondencia (ADR-0057).
TYPES = "/plataforma/configuracion/correspondencia/tipos/"


@skip_without_db
class DirectoryTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.client.force_login(self.w.contributor)

    def test_list_and_sidebar(self) -> None:
        page = self.client.get(ROOT)
        self.assertContains(page, f'href="{ROOT}"')  # enlace de la barra lateral
        self.assertContains(page, "Interventoría XYZ")
        self.assertContains(page, "interventoria.com")
        self.assertNotContains(self.client.get(ROOT + "?texto=concretos"), "Interventoría XYZ")
        outsider = make_user(self.w.org, username="sin-seccion", role=Role.VIEWER)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(ROOT).status_code, 404)
        self.assertNotContains(self.client.get("/plataforma/proyectos/"), f'href="{ROOT}"')

    def test_the_contributor_creates_an_entity_without_terms(self) -> None:
        page = self.client.get(ROOT + "entidades/nueva/")
        self.assertNotContains(page, "Plazo para responderle")
        response = self.client.post(
            ROOT + "entidades/nueva/",
            {"name": "Alcaldía", "role": "authority", "email_domains": "alcaldia.gov.co"},
        )
        entity = CorrespondenceEntity.objects.get(name="Alcaldía")
        self.assertRedirects(
            response, f"{ROOT}entidades/{entity.pk}/", fetch_redirect_response=False
        )
        self.assertEqual(entity.email_domains, ["alcaldia.gov.co"])
        self.assertEqual(self.client.get(f"{ROOT}entidades/{entity.pk}/editar/").status_code, 403)

    def test_errors_are_shown(self) -> None:
        page = self.client.post(
            ROOT + "entidades/nueva/", {"name": "X", "role": "other", "email_domains": "gmail.com"}
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "es un correo público")

    def test_the_manager_sets_entity_terms(self) -> None:
        self.client.force_login(self.w.admin)
        url = f"{ROOT}entidades/{self.w.supervisor.pk}/editar/"
        self.assertContains(self.client.get(url), "Plazo para responderle")
        self.client.post(url, {
            "name": "Interventoría XYZ", "role": "supervisor", "email_domains": "interventoria.com",
            "inbound_days": "5", "inbound_kind": "calendar", "outbound_kind": "business",
            "is_active": "on",
        })  # fmt: skip
        entity = CorrespondenceEntity.objects.get(pk=self.w.supervisor.pk)
        self.assertEqual((entity.inbound_response_days, entity.inbound_day_kind), (5, "calendar"))
        self.assertIsNone(entity.outbound_response_days)

    def test_entity_page_with_its_communications(self) -> None:
        register(self.w, data(self.w, subject="En la obra"))
        register(self.w, data(self.w, subject="En la otra obra"), project=self.w.other_project)
        grant_correspondence(self.w, self.w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[self.w.project])  # fmt: skip
        page = self.client.get(f"{ROOT}entidades/{self.w.supervisor.pk}/")
        self.assertContains(page, "Ana Pérez")
        self.assertContains(page, "En la obra")
        self.assertNotContains(page, "En la otra obra")
        self.assertContains(page, "OB-1-E-2026-0001")

    def test_contacts(self) -> None:
        url = f"{ROOT}entidades/{self.w.supplier.pk}/contactos/nuevo/"
        self.client.post(
            url, {"entity": str(self.w.supplier.pk), "name": "Luis", "email": "LUIS@concretos.co"}
        )
        self.assertEqual(CorrespondenceContact.objects.get(name="Luis").email, "luis@concretos.co")
        edit = f"{ROOT}contactos/{self.w.ana.pk}/editar/"
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.client.force_login(self.w.admin)
        self.client.post(edit, {"entity": str(self.w.supervisor.pk), "name": "Ana Pérez",
                                "email": "ana@interventoria.com"})  # fmt: skip
        self.assertFalse(CorrespondenceContact.objects.get(pk=self.w.ana.pk).is_active)


@skip_without_db
class TypeTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_list_and_manage(self) -> None:
        self.client.force_login(self.w.contributor)
        page = self.client.get(TYPES)
        self.assertContains(page, "Derecho de petición")
        self.assertContains(page, "15 días hábiles")
        self.assertNotContains(page, "Nuevo tipo")
        self.assertEqual(self.client.get(TYPES + "nuevo/").status_code, 403)
        self.client.force_login(self.w.admin)
        self.client.post(TYPES + "nuevo/", {"name": "Circular", "requires_response": "on",
                                                 "response_days": "3",
                                                 "response_day_kind": "calendar"})  # fmt: skip
        kind = CommunicationType.objects.get(org=self.w.org, name="Circular")
        self.assertEqual((kind.response_days, kind.response_day_kind), (3, "calendar"))
        self.client.post(
            f"{TYPES}{kind.pk}/editar/", {"name": "Circular", "response_day_kind": "business"}
        )
        kind.refresh_from_db()
        self.assertEqual((kind.requires_response, kind.response_days, kind.is_active),
                         (False, None, False))  # fmt: skip
