"""⚙ Configuración en dos niveles (navegación por proyecto, entrega 2, ADR-0057).

Cada pestaña se ve solo con el permiso de siempre y la URL directa da el mismo código de siempre;
las rutas viejas redirigen (GET 301 con la query, POST 308) y guardar sigue auditando igual.
"""

from __future__ import annotations

import re
import unittest
import uuid
from typing import Any

from django.test import Client, RequestFactory, SimpleTestCase, TestCase
from django.urls import URLPattern, URLResolver, get_resolver, resolve, reverse

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_project_roles, set_section_grant
from suno.core.audit import AuditAction
from suno.core.legacy import moved, moved_target
from suno.core.models import AuditEvent, Organization, Project, Role
from suno.core.project_scope import SESSION_KEY
from suno.core.settings_nav import (
    correspondence_tabs,
    has_settings,
    org_tabs,
    project_tabs,
    settings_projects,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.ms_config import ADMIN_PATH, CALLBACK_PATH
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


#: Las rutas nuevas de verdad (no tenían página antes): no llevan ruta vieja.
NEW_ROUTES = {"settings:home", "settings:project", "settings:correspondence"}
CONVERTER = re.compile(r"<(?:\w+:)?(\w+)>")


def _walk(patterns: Any, prefix: str, namespace: str | None) -> Any:
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            yield from _walk(
                pattern.url_patterns, prefix + str(pattern.pattern), pattern.namespace or namespace
            )
        elif isinstance(pattern, URLPattern):
            name = pattern.name and (f"{namespace}:{pattern.name}" if namespace else pattern.name)
            yield prefix + str(pattern.pattern), name, pattern.callback


def platform_routes() -> list[tuple[str, str | None, Any]]:
    """(ruta, nombre con espacio de nombres, vista) de todo lo que cuelga de `plataforma/`."""
    return [
        row
        for row in _walk(get_resolver().url_patterns, "", None)
        if row[0].startswith("plataforma/")
    ]


def concrete(route: str, value: uuid.UUID) -> tuple[str, dict[str, Any]]:
    """La ruta con cada convertidor sustituido por `value`, y sus argumentos."""
    kwargs: dict[str, Any] = {}

    def fill(match: re.Match[str]) -> str:
        kwargs[match[1]] = value
        return str(value)

    return "/" + CONVERTER.sub(fill, route), kwargs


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
        """Las parejas salen de las mismas rutas que redirigen (`moved` en cada `urls.py`)."""
        found = []
        for route, _name, callback in platform_routes():
            target = moved_target(callback)
            if target is not None:
                old, kwargs = concrete(route, self.any_id)
                found.append((old, reverse(target, kwargs=kwargs)))
        return found

    def test_the_moved_routes_are_the_documented_ones(self) -> None:
        """Las 18 del mapa de redirecciones del plan, todas hacia `configuracion/`."""
        pairs = self.pairs()
        self.assertEqual(len(pairs), 18)
        for old, new in pairs:
            with self.subTest(old=old):
                self.assertIn("/configuracion/", new)
                self.assertNotEqual(old, new)

    def test_every_new_settings_route_has_its_old_route(self) -> None:
        """Toda ruta con nombre bajo `configuracion/` tiene su ruta vieja que resuelve a `moved`,
        salvo las entradas nuevas de `settings:` (no existían)."""
        targets = {moved_target(callback) for _r, _n, callback in platform_routes()} - {None}
        for route, name, callback in platform_routes():
            if "configuracion/" not in route or name is None or moved_target(callback):
                continue
            if name in NEW_ROUTES:
                continue
            with self.subTest(name=name):
                self.assertIn(name, targets)
                old = next(r for r, _n, cb in platform_routes() if moved_target(cb) == name)
                url, _kwargs = concrete(old, self.any_id)
                self.assertEqual(moved_target(resolve(url).func), name)
        self.assertEqual(
            {name for _r, name, _c in platform_routes() if name and name.startswith("settings:")},
            NEW_ROUTES,
        )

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

    def test_a_post_to_an_old_route_checks_csrf(self) -> None:
        """La redirección no está exenta de CSRF: sin token, 403; con token, 308."""
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.w.admin)
        old = "/plataforma/organizacion/"
        self.assertEqual(client.post(old, {"payment_days": "45"}).status_code, 403)
        client.get(ORG_GENERAL)
        token = client.cookies["csrftoken"].value
        response = client.post(old, {"payment_days": "45", "csrfmiddlewaretoken": token})
        self.assertEqual(response.status_code, 308)
        self.assertEqual(response["Location"], ORG_GENERAL)

    def test_microsoft_routes_stay(self) -> None:
        """⚑6: registradas en Microsoft Entra."""
        for path in (CALLBACK_PATH, ADMIN_PATH, "/plataforma/correspondencia/microsoft/resultado/"):
            with self.subTest(path=path):
                self.assertIsNone(moved_target(resolve(path).func))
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

    def test_settings_are_reached_only_from_configuracion(self) -> None:
        """Decisión del usuario (2026-12-29): a la configuración solo se entra por ⚙
        Configuración. Las páginas de los módulos no la enlazan (la URL sigue abriendo)."""
        project = self.w.project
        pages = {
            project_root(project) + "matriz/": levels(project),
            project_root(project) + "matriz/importar/": levels(project),
            "/plataforma/trabajadores/": FACTORS,
            "/plataforma/correspondencia/": CORR,
            project_root(project) + "correspondencia/": project_corr(project),
        }
        for url, settings_url in pages.items():
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assertNotContains(page, f'href="{settings_url}"')
                self.assertNotContains(page, "/configuracion/correspondencia/")
                self.assertNotContains(page, ">Configuración</a>")
        for gone in (">Tipos de comunicación</a>", ">Cuentas de correo</a>", ">Reglas</a>"):
            self.assertNotContains(page, gone)
        self.assertEqual(self.client.get(levels(project)).status_code, 200)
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

    def test_a_project_without_budgets_nor_correspondence_is_a_404(self) -> None:
        """⚑4: si las dos pestañas darían 404, la entrada del proyecto también."""
        user = make_user(self.w.org, username="solo-proyectos", role=Role.FIELD_AGENT)
        set_section_grant(
            self.w.ctx(),
            user_id=user.pk,
            section=Section.PROJECTS,
            role=SectionRole.VIEWER,
            scope=AccessScope.ORGANIZATION,
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get(project_root(self.w.project)).status_code, 200)
        for url in (
            f"/plataforma/proyectos/{self.w.project.pk}/configuracion/",
            levels(self.w.project),
            project_corr(self.w.project),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)

    def test_no_queries_without_any_possible_tab(self) -> None:
        """La entrada del menú no consulta nada si ninguna pestaña es posible."""
        for user in (self.w.supervisor, self.w.agent):
            ctx = self.w.ctx(user)
            with self.subTest(user=user.username), self.assertNumQueries(0):
                self.assertFalse(has_settings(ctx, access_page=False))

    def test_the_projects_with_tabs_are_memoized_in_the_context(self) -> None:
        ctx = self.w.ctx()
        with self.assertNumQueries(1):
            self.assertEqual(settings_projects(ctx), settings_projects(ctx))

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
        """⚑9 (decisión del usuario, 2026-12-29): leer no es configurar. Sin pestaña ni entrada,
        pero los Tipos se siguen leyendo por su URL (y la de la entrada de Correspondencia)."""
        user = self.w.contributor
        ctx = self.w.ctx(user)
        self.assertEqual(org_tabs(ctx), [])
        self.assertEqual(correspondence_tabs(ctx), [])
        self.assertEqual(project_tabs(ctx, self.w.project), [])
        self.assertFalse(has_settings(ctx))
        self.client.force_login(user)
        self.assertNotContains(self.client.get("/plataforma/"), f'href="{HOME}"')
        page = self.client.get(TYPES)
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Tipos de comunicación")
        self.assertNotContains(page, 'aria-label="Nivel de la configuración"')
        self.assertNotContains(page, f'href="{ACCOUNTS}"')
        self.assertNotContains(page, f'href="{ORG_GENERAL}"')
        self.assertNotContains(page, "Nuevo tipo")
        self.assertRedirects(self.client.get(CORR), TYPES, fetch_redirect_response=False)
        # La subnavegación de Correspondencia ya no le ofrece «Configuración».
        page = self.client.get("/plataforma/correspondencia/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, f'href="{CORR}"')
        for url, code in (
            (ACCOUNTS, 403),
            (RULES, 403),
            (FOLLOWUP, 403),
            (TYPES + "nuevo/", 403),
            (ORG_GENERAL, 403),
            (project_corr(self.w.project), 403),
            (f"/plataforma/proyectos/{self.w.project.pk}/configuracion/", 403),
            (HOME, 403),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, code)

    def test_a_project_manager_sees_only_that_project(self) -> None:
        user = self.w.viewer
        grant_correspondence(
            self.w, user, SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=[self.w.project]
        )
        ctx = self.w.ctx(user)
        self.assertEqual(keys(project_tabs(ctx, self.w.project)), ["correspondence"])
        self.assertEqual(project_tabs(ctx, self.w.other_project), [])
        # Tipos, cuentas y seguimiento piden el Gestor de toda la organización (⚑9).
        self.assertEqual(correspondence_tabs(ctx), [])
        self.assertEqual(org_tabs(ctx), [])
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


@skip_without_db
class DriftInvariantTests(TestCase):
    """Sin deriva en los dos sentidos: una pestaña se muestra **si y solo si** la persona puede
    cambiar algo en ella (⚑9, decisión del usuario del 2026-12-29). Casi todas las páginas solo
    abren para quien las cambia, y ahí la prueba es abrirla (200); en las que también se leen
    (Tipos y el factor prestacional) es la acción de escribir (`PROBES`). Aparte, la lectura de
    siempre sigue abriendo. Falla si alguien endurece o abre una vista sin tocar `settings_nav`,
    o al revés."""

    def setUp(self) -> None:
        self.w = w = corr_world()
        self.foreign = corr_world("Ajena").project
        org = w.org

        def user(name: str, role: Any) -> Any:
            return make_user(org, username=name, role=role)

        supervisor = user("supervision", Role.SUPERVISOR)
        agent = user("agente", Role.FIELD_AGENT)
        reader = user("lector", Role.VIEWER)
        corr_project = user("gestor-obra", Role.VIEWER)
        grant_correspondence(
            w, corr_project, SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=[w.project]
        )
        budgets = user("presupuestos", Role.SUPERVISOR)
        set_section_grant(
            w.ctx(), user_id=budgets.pk, section=Section.BUDGETS, role=SectionRole.MANAGER,
            scope=AccessScope.ORGANIZATION,
        )  # fmt: skip
        one_project = user("una-obra", Role.FIELD_AGENT)
        set_project_roles(
            w.ctx(),
            user_id=one_project.pk,
            project_id=w.project.pk,
            roles={
                str(Section.PROJECTS): str(SectionRole.VIEWER),
                str(Section.CORRESPONDENCE): str(SectionRole.MANAGER),
            },
        )
        labor_reader = user("lector-mano-de-obra", Role.FIELD_AGENT)
        set_section_grant(
            w.ctx(), user_id=labor_reader.pk, section=Section.LABOR, role=SectionRole.VIEWER,
            scope=AccessScope.ORGANIZATION,
        )  # fmt: skip
        self.users = {
            "admin": w.admin,
            "supervision": supervisor,
            "agente": agent,
            "colaborador": w.contributor,
            "consulta-correspondencia": w.viewer,
            "gestor-por-obra": corr_project,
            "gestor-presupuestos": budgets,
            "lector": reader,
            "una-obra": one_project,
            "lector-mano-de-obra": labor_reader,
        }

    #: Las páginas que también se leen: (método, URL) de lo que solo hace quien las cambia. Un
    #: POST vacío al factor no guarda nada (formulario inválido) y pasa por `registry_manager`.
    PROBES = {TYPES: ("get", TYPES + "nuevo/"), FACTORS: ("post", FACTORS)}

    def can_change(self, url: str) -> bool:
        method, target = self.PROBES.get(url, ("get", url))
        return getattr(self.client, method)(target).status_code == 200

    def universe(self) -> list[str]:
        urls = [ORG_GENERAL, ACCESS, FACTORS, TYPES, ACCOUNTS, RULES, FOLLOWUP]
        for project in (self.w.project, self.w.other_project, self.foreign):
            urls += [levels(project), project_corr(project)]
        return urls

    def shown(self, user: Any) -> set[str]:
        ctx = self.w.ctx(user)
        urls = {tab.url for tab in org_tabs(ctx)} | {tab.url for tab in correspondence_tabs(ctx)}
        for project in (self.w.project, self.w.other_project, self.foreign):
            urls |= {tab.url for tab in project_tabs(ctx, project)}
        return urls

    def test_shown_if_and_only_if_it_can_change_something(self) -> None:
        universe = self.universe()
        for label, user in self.users.items():
            shown = self.shown(user)
            self.assertLessEqual(shown, set(universe), label)
            self.client.force_login(user)
            for url in universe:
                with self.subTest(user=label, url=url):
                    self.assertEqual(url in shown, self.can_change(url))
                    if url in shown:
                        self.assertEqual(self.client.get(url).status_code, 200)

    def test_reading_still_opens_without_a_tab(self) -> None:
        """Quitar la pestaña no quita la lectura: Tipos para todo rol de Correspondencia y el
        factor para quien lee Mano de obra de la organización, sin entrada ⚙ si no hay más."""
        readers = {
            TYPES: ("colaborador", "consulta-correspondencia", "gestor-por-obra", "una-obra"),
            FACTORS: ("lector-mano-de-obra",),
        }
        for url, labels in readers.items():
            for label in labels:
                user = self.users[label]
                self.client.force_login(user)
                with self.subTest(user=label, url=url):
                    self.assertNotIn(url, self.shown(user))
                    self.assertEqual(self.client.get(url).status_code, 200)
                    self.assertFalse(self.can_change(url))
        for label in ("colaborador", "consulta-correspondencia", "lector-mano-de-obra"):
            with self.subTest(user=label):
                self.assertFalse(has_settings(self.w.ctx(self.users[label])))

    def test_the_set_of_users_covers_both_outcomes(self) -> None:
        """Que la prueba anterior no pase en vacío: alguien ve cada URL propia y alguien no."""
        everything = set().union(*(self.shown(user) for user in self.users.values()))
        own = set(self.universe()) - {levels(self.foreign), project_corr(self.foreign)}
        self.assertEqual(everything, own)
        self.assertEqual(self.shown(self.users["agente"]), set())
        self.assertEqual(
            self.shown(self.users["una-obra"])
            & {levels(self.w.other_project), project_corr(self.w.other_project)},
            set(),
        )
