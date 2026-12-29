"""⚙ Configuración en dos niveles (navegación por proyecto, entrega 2, ADR-0057).

Cada pestaña se ve solo con el permiso de siempre y la URL directa da el mismo código de siempre;
las rutas viejas redirigen (GET 301 con la query, POST 308) y guardar sigue auditando igual.
"""

from __future__ import annotations

import unittest
import uuid
from typing import Any

from django.test import RequestFactory, SimpleTestCase, TestCase

from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.audit import AuditAction
from suno.core.legacy import moved
from suno.core.models import AuditEvent, Organization, Project
from suno.core.project_scope import SESSION_KEY
from suno.core.settings_nav import correspondence_tabs, has_settings, org_tabs, project_tabs
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.tests.factories import corr_world, grant_correspondence
from suno.projects.tests.factories import make_field_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

HOME = "/plataforma/configuracion/"
ORG_GENERAL = "/plataforma/configuracion/general/"
FACTORS = "/plataforma/configuracion/mano-de-obra/"
CORR = "/plataforma/configuracion/correspondencia/"
TYPES = CORR + "tipos/"
ACCOUNTS = CORR + "cuentas/"
RULES = CORR + "reglas/"
FOLLOWUP = CORR + "seguimiento/"
ACCESS = "/plataforma/accesos/"


def project_root(project: Project) -> str:
    return f"/plataforma/proyectos/{project.pk}/"


def levels(project: Project) -> str:
    return project_root(project) + "configuracion/general/"


def project_corr(project: Project) -> str:
    return project_root(project) + "configuracion/correspondencia/"


def keys(tabs: list[Any]) -> list[str]:
    return [tab.key for tab in tabs]


class MovedViewTests(SimpleTestCase):
    """`core.legacy.moved` sin base de datos."""

    def setUp(self) -> None:
        self.factory = RequestFactory()

    def test_get_is_301_and_keeps_the_query(self) -> None:
        response = moved("organization:settings")(self.factory.get("/x/", {"a": "1", "b": "ñ"}))
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response["Location"], ORG_GENERAL + "?a=1&b=%C3%B1")

    def test_head_is_301(self) -> None:
        self.assertEqual(moved("organization:settings")(self.factory.head("/x/")).status_code, 301)

    def test_post_is_308_and_keeps_the_route_arguments(self) -> None:
        project_id = uuid.uuid4()
        response = moved("matrix:levels")(self.factory.post("/x/?p=2"), project_id=project_id)
        self.assertEqual(response.status_code, 308)
        self.assertEqual(
            response["Location"],
            f"/plataforma/proyectos/{project_id}/configuracion/general/?p=2",
        )

    def test_without_query_there_is_no_question_mark(self) -> None:
        response = moved("labor_registry:factors")(self.factory.get("/x/"))
        self.assertEqual(response["Location"], FACTORS)

    def test_control_characters_are_reencoded(self) -> None:
        response = moved("organization:settings")(self.factory.get("/x/", {"v": "a\r\nb"}))
        self.assertEqual(response["Location"], ORG_GENERAL + "?v=a%0D%0Ab")


@skip_without_db
class OldRoutesRedirectTests(TestCase):
    """Cada ruta vieja: GET 301 con su query y POST 308, sin mirar permisos ni existencia."""

    def setUp(self) -> None:
        self.w = corr_world()
        self.project = self.w.project
        self.any_id = uuid.uuid4()

    def pairs(self) -> list[tuple[str, str]]:
        p = project_root(self.project)
        i = self.any_id
        old = "/plataforma/correspondencia/"
        return [
            ("/plataforma/organizacion/", ORG_GENERAL),
            ("/plataforma/trabajadores/factor/", FACTORS),
            (f"/plataforma/trabajadores/factor/{i}/", f"{FACTORS}{i}/"),
            (old + "tipos/", TYPES),
            (old + "tipos/nuevo/", TYPES + "nuevo/"),
            (f"{old}tipos/{i}/editar/", f"{TYPES}{i}/editar/"),
            (old + "cuentas/", ACCOUNTS),
            (old + "cuentas/nueva/", ACCOUNTS + "nueva/"),
            (f"{old}cuentas/{i}/", f"{ACCOUNTS}{i}/"),
            (f"{old}cuentas/{i}/accion/", f"{ACCOUNTS}{i}/accion/"),
            (f"{old}cuentas/{i}/conectar/", f"{ACCOUNTS}{i}/conectar/"),
            (old + "reglas/", RULES),
            (old + "reglas/nueva/", RULES + "nueva/"),
            (f"{old}reglas/{i}/editar/", f"{RULES}{i}/editar/"),
            (f"{old}reglas/{i}/mover/", f"{RULES}{i}/mover/"),
            (old + "seguimiento/", FOLLOWUP),
            (p + "matriz/niveles/", levels(self.project)),
            (p + "correspondencia/configuracion/", project_corr(self.project)),
        ]

    def test_get_with_query_and_post(self) -> None:
        for anonymous in (True, False):
            if not anonymous:
                self.client.force_login(self.w.viewer)
            for old, new in self.pairs():
                with self.subTest(old=old, anonymous=anonymous):
                    response = self.client.get(old, {"pagina": "2", "q": "a b"})
                    self.assertEqual(response.status_code, 301)
                    self.assertEqual(response["Location"], new + "?pagina=2&q=a+b")
                    response = self.client.post(old, {"x": "1"})
                    self.assertEqual(response.status_code, 308)
                    self.assertEqual(response["Location"], new)

    def test_microsoft_routes_stay(self) -> None:
        """⚑6: registradas en Microsoft Entra."""
        self.client.force_login(self.w.admin)
        response = self.client.get("/plataforma/correspondencia/microsoft/resultado/")
        self.assertNotIn(response.status_code, (301, 308, 404))

    def test_a_post_to_the_old_route_saves_and_audits(self) -> None:
        self.client.force_login(self.w.admin)
        response = self.client.post(
            "/plataforma/organizacion/", {"payment_days": "45"}, follow=True
        )
        self.assertEqual(response.redirect_chain[0], (ORG_GENERAL, 308))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Organization.objects.get(pk=self.w.org.pk).payment_days, 45)
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.ORG_PAYMENT_DAYS_CHANGED).exists()
        )

    def test_a_post_to_the_old_route_keeps_the_same_denial(self) -> None:
        self.client.force_login(self.w.viewer)
        response = self.client.post(
            "/plataforma/organizacion/", {"payment_days": "45"}, follow=True
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Organization.objects.get(pk=self.w.org.pk).payment_days, 30)


@skip_without_db
class AdministrationTests(TestCase):
    """La administración: todas las pestañas de los dos niveles."""

    def setUp(self) -> None:
        self.w = make_field_world()
        self.other = Project.objects.create(org=self.w.org, name="Obra B", created_by=self.w.admin)
        self.client.force_login(self.w.admin)

    def test_tabs(self) -> None:
        ctx = self.w.ctx()
        self.assertEqual(keys(org_tabs(ctx)), ["general", "access", "labor", "correspondence"])
        self.assertEqual(keys(correspondence_tabs(ctx)), ["types", "accounts", "rules", "followup"])
        self.assertEqual(keys(project_tabs(ctx, self.w.project)), ["general", "correspondence"])
        self.assertTrue(has_settings(ctx))

    def test_every_tab_opens(self) -> None:
        urls = [ORG_GENERAL, ACCESS, FACTORS, TYPES, ACCOUNTS, RULES, FOLLOWUP]
        urls += [levels(self.w.project), project_corr(self.w.project)]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_the_tab_pages_carry_the_common_heading(self) -> None:
        page = self.client.get(TYPES)
        self.assertContains(page, 'aria-label="Nivel de la configuración"')
        self.assertContains(page, f'href="{ACCOUNTS}"')
        self.assertContains(page, f'href="{FOLLOWUP}"')
        self.assertContains(page, f'href="{ORG_GENERAL}"')
        self.assertContains(page, 'class="active" href="/plataforma/configuracion/"')
        page = self.client.get(levels(self.w.project))
        self.assertContains(page, f'href="{project_corr(self.w.project)}"')
        self.assertContains(page, "Del proyecto · Obra Constructora")
        self.assertContains(page, "Niveles de ubicación")

    def test_home_with_all_projects_asks_to_choose(self) -> None:
        page = self.client.get(HOME, {"proyecto": "todos"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Elige un proyecto")
        for project in (self.w.project, self.other):
            self.assertContains(page, f'href="/plataforma/proyectos/{project.pk}/configuracion/"')
        self.assertContains(page, f'href="{ORG_GENERAL}"')

    def test_home_with_a_project_shows_its_tabs(self) -> None:
        page = self.client.get(HOME, {"proyecto": str(self.other.pk)})
        self.assertContains(page, "Del proyecto · Obra B")
        self.assertContains(page, f'href="{levels(self.other)}"')
        self.assertNotContains(page, levels(self.w.project))
        # La sesión lo recuerda, y la cabecera de la organización enlaza a ese proyecto.
        page = self.client.get(ORG_GENERAL)
        self.assertContains(page, f'href="/plataforma/proyectos/{self.other.pk}/configuracion/"')

    def test_project_entry_goes_to_its_first_tab_and_pins_the_selector(self) -> None:
        response = self.client.get(
            f"/plataforma/proyectos/{self.other.pk}/configuracion/", follow=True
        )
        self.assertEqual(response.redirect_chain, [(levels(self.other), 302)])
        self.assertEqual(self.client.session[SESSION_KEY], str(self.other.pk))

    def test_a_foreign_project_leaks_nothing(self) -> None:
        foreign = make_field_world("Ajena").project
        self.assertEqual(
            self.client.get(f"/plataforma/proyectos/{foreign.pk}/configuracion/").status_code, 404
        )
        self.assertEqual(self.client.get(levels(foreign)).status_code, 404)
        self.assertEqual(self.client.get(project_corr(foreign)).status_code, 404)
        page = self.client.get(HOME, {"proyecto": str(foreign.pk)})
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, foreign.name)
        self.assertNotContains(page, str(foreign.pk))
        self.assertContains(page, "Elige un proyecto")
        self.assertEqual(project_tabs(self.w.ctx(), foreign), [])

    def test_sidebar_has_the_entry_and_no_longer_organization(self) -> None:
        page = self.client.get("/plataforma/")
        self.assertContains(page, f'href="{HOME}"')
        self.assertNotContains(page, "/plataforma/organizacion/")
        self.assertNotContains(page, "> Organización</a>")

    def test_module_headings_link_to_the_new_tabs(self) -> None:
        page = self.client.get(project_root(self.w.project) + "matriz/")
        self.assertContains(page, f'href="{levels(self.w.project)}">Configuración</a>')
        self.assertNotContains(page, ">Niveles de ubicación</a>")
        page = self.client.get("/plataforma/trabajadores/")
        self.assertContains(page, f'href="{FACTORS}">Configuración</a>')
        self.assertNotContains(page, ">Factor prestacional</a>")
        page = self.client.get("/plataforma/correspondencia/")
        self.assertContains(page, f'href="{CORR}">Configuración</a>')
        for gone in (">Tipos de comunicación</a>", ">Cuentas de correo</a>", ">Reglas</a>"):
            self.assertNotContains(page, gone)
        self.assertRedirects(self.client.get(CORR), TYPES, fetch_redirect_response=False)

    def test_saving_levels_still_works(self) -> None:
        response = self.client.post(levels(self.w.project), {"name_1": "Tramo", "field_1": ""})
        self.assertRedirects(response, levels(self.w.project), fetch_redirect_response=False)
        self.assertContains(self.client.get(levels(self.w.project)), 'value="Tramo"')


@skip_without_db
class NoSettingsTests(TestCase):
    """La supervisión no configura nada: sin entrada, sin pestañas, y los códigos de siempre."""

    def setUp(self) -> None:
        self.w = make_field_world()
        self.client.force_login(self.w.supervisor)

    def test_nothing_is_shown(self) -> None:
        ctx = self.w.ctx(self.w.supervisor)
        self.assertEqual(org_tabs(ctx), [])
        self.assertEqual(project_tabs(ctx, self.w.project), [])
        self.assertFalse(has_settings(ctx))
        self.assertNotContains(self.client.get("/plataforma/"), f'href="{HOME}"')

    def test_the_same_codes_as_always(self) -> None:
        expected = {
            HOME: 403,
            f"/plataforma/proyectos/{self.w.project.pk}/configuracion/": 403,
            ORG_GENERAL: 403,  # can_manage_organization
            FACTORS: 404,  # registry_ctx
            TYPES: 404,  # org_views._ctx
            ACCOUNTS: 404,
            FOLLOWUP: 404,
            CORR: 404,
            levels(self.w.project): 403,  # ve presupuestos, no los gestiona
            project_corr(self.w.project): 404,  # get_correspondence_project
        }
        for url, code in expected.items():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, code)

    def test_the_field_agent_neither(self) -> None:
        self.client.force_login(self.w.agent)
        self.assertFalse(has_settings(self.w.ctx(self.w.agent)))
        self.assertEqual(self.client.get(HOME).status_code, 403)
        self.assertEqual(self.client.get(levels(self.w.project)).status_code, 404)

    def test_anonymous_goes_to_login(self) -> None:
        self.client.logout()
        for url in (HOME, f"/plataforma/proyectos/{self.w.project.pk}/configuracion/", CORR):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 302)
                self.assertIn("/plataforma/ingresar/", self.client.get(url)["Location"])


@skip_without_db
class CorrespondenceRoleTests(TestCase):
    """Roles de Correspondencia (organización y por proyecto, ADR-0047)."""

    def setUp(self) -> None:
        self.w = corr_world()

    def test_the_contributor_only_reads_the_types(self) -> None:
        user = self.w.contributor
        ctx = self.w.ctx(user)
        self.assertEqual(keys(org_tabs(ctx)), ["correspondence"])
        self.assertEqual(keys(correspondence_tabs(ctx)), ["types"])
        self.assertEqual(project_tabs(ctx, self.w.project), [])
        self.client.force_login(user)
        page = self.client.get(TYPES)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, f'href="{ACCOUNTS}"')
        self.assertNotContains(page, f'href="{ORG_GENERAL}"')
        self.assertNotContains(page, "Nuevo tipo")
        for url, code in (
            (ACCOUNTS, 403),
            (RULES, 403),
            (FOLLOWUP, 403),
            (TYPES + "nuevo/", 403),
            (ORG_GENERAL, 403),
            (project_corr(self.w.project), 403),
            (f"/plataforma/proyectos/{self.w.project.pk}/configuracion/", 403),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, code)
        page = self.client.get(HOME)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "No tienes configuración de ningún proyecto.")

    def test_a_project_manager_sees_only_that_project(self) -> None:
        user = self.w.viewer
        grant_correspondence(
            self.w, user, SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=[self.w.project]
        )
        ctx = self.w.ctx(user)
        self.assertEqual(keys(project_tabs(ctx, self.w.project)), ["correspondence"])
        self.assertEqual(project_tabs(ctx, self.w.other_project), [])
        # Las cuentas y el seguimiento piden el Gestor de toda la organización.
        self.assertEqual(keys(correspondence_tabs(ctx)), ["types"])
        self.client.force_login(user)
        self.assertEqual(self.client.get(project_corr(self.w.project)).status_code, 200)
        self.assertEqual(self.client.get(project_corr(self.w.other_project)).status_code, 404)
        other_entry = f"/plataforma/proyectos/{self.w.other_project.pk}/configuracion/"
        self.assertEqual(self.client.get(other_entry).status_code, 403)
        page = self.client.get(HOME, {"proyecto": "todos"})
        self.assertContains(page, f"/plataforma/proyectos/{self.w.project.pk}/configuracion/")
        self.assertNotContains(page, other_entry)

    def test_saving_the_project_settings_still_audits(self) -> None:
        self.client.force_login(self.w.admin)
        before = AuditEvent.objects.count()
        response = self.client.post(
            project_corr(self.w.project), {"accion": "prefijo", "prefix": "int-7"}
        )
        self.assertRedirects(response, project_corr(self.w.project), fetch_redirect_response=False)
        self.assertEqual(Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "INT-7")
        self.assertGreater(AuditEvent.objects.count(), before)


@skip_without_db
class ProjectBudgetManagerTests(TestCase):
    """Quien solo gestiona presupuestos: solo la pestaña General de la obra."""

    def setUp(self) -> None:
        self.w = make_field_world()
        user = self.w.supervisor
        set_section_grant(
            self.w.ctx(),
            user_id=user.pk,
            section=Section.BUDGETS,
            role=SectionRole.MANAGER,
            scope=AccessScope.ORGANIZATION,
        )
        self.user = user

    def test_only_the_project_general_tab(self) -> None:
        ctx = self.w.ctx(self.user)
        self.assertEqual(org_tabs(ctx), [])
        self.assertEqual(keys(project_tabs(ctx, self.w.project)), ["general"])
        self.assertTrue(has_settings(ctx))
        self.client.force_login(self.user)
        self.assertContains(self.client.get("/plataforma/"), f'href="{HOME}"')
        page = self.client.get(levels(self.w.project))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "De la organización")
        page = self.client.get(HOME)
        self.assertContains(page, f'href="{levels(self.w.project)}"')
        self.assertContains(page, "No tienes configuración de la organización.")
