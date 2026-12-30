"""Selector global de proyecto (navegación por proyecto, entrega 1, ADR-0056)."""

from __future__ import annotations

import copy
import unittest
import uuid

from django.conf import settings
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_project_roles, set_section_grant
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser, Project, Role
from suno.core.policies import selectable_project_ids
from suno.core.project_scope import SESSION_KEY
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

HOME = "/plataforma/"
SELECT = "/plataforma/elegir-proyecto/"
PICKER = 'id="project-picker"'


def ctx_of(user: AppUser) -> RequestContext:
    return resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))


def option(project: Project, *, selected: bool = False) -> str:
    return f'<option value="{project.pk}"{" selected" if selected else ""}>{project.name}</option>'


@skip_without_db
class ProjectSelectorTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Selector")
        self.admin = make_user(self.org, username="selector-admin", role=Role.ADMIN)
        self.alpha, self.beta, self.gamma = (
            Project.objects.create(org=self.org, name=name, created_by=self.admin)
            for name in ("Obra Alfa", "Obra Beta", "Obra Gamma")
        )
        other_org = make_org("Ajena")
        other_admin = make_user(other_org, username="ajena-admin", role=Role.ADMIN)
        self.foreign = Project.objects.create(
            org=other_org, name="Obra Foránea", created_by=other_admin
        )

    def chosen(self) -> str | None:
        return self.client.session.get(SESSION_KEY)

    def store(self, project_id: object) -> None:
        session = self.client.session
        session[SESSION_KEY] = str(project_id)
        session.save()

    def test_lists_all_projects_with_all_selected_by_default(self) -> None:
        self.client.force_login(self.admin)
        page = self.client.get(HOME)
        self.assertContains(page, PICKER)
        self.assertContains(page, '<option value="todos" selected>Todos los proyectos</option>')
        for project in (self.alpha, self.beta, self.gamma):
            self.assertContains(page, option(project))
        self.assertNotContains(page, "Obra Foránea")
        self.assertIsNone(self.chosen())

    def test_query_parameter_changes_the_choice_and_session_keeps_it(self) -> None:
        self.client.force_login(self.admin)
        page = self.client.get(HOME, {"proyecto": str(self.beta.pk)})
        self.assertContains(page, option(self.beta, selected=True))
        self.assertEqual(self.chosen(), str(self.beta.pk))
        # La elección se mantiene al navegar.
        inventory = self.client.get("/plataforma/inventario/")
        self.assertContains(inventory, option(self.beta, selected=True))
        # «Todos» la borra.
        page = self.client.get(HOME, {"proyecto": "todos"})
        self.assertContains(page, '<option value="todos" selected>Todos los proyectos</option>')
        self.assertIsNone(self.chosen())

    def test_foreign_unknown_or_garbage_values_fall_back_to_all(self) -> None:
        self.client.force_login(self.admin)
        for value in (str(self.foreign.pk), str(uuid.uuid4()), "no-es-uuid", "<script>"):
            with self.subTest(value=value):
                self.store(self.alpha.pk)
                page = self.client.get(HOME, {"proyecto": value})
                self.assertEqual(page.status_code, 200)
                self.assertContains(
                    page, '<option value="todos" selected>Todos los proyectos</option>'
                )
                self.assertNotContains(page, "Obra Foránea")
                self.assertIsNone(self.chosen())

    def test_a_stored_project_the_user_can_no_longer_see_is_dropped(self) -> None:
        agent = make_user(self.org, username="selector-agente", role=Role.FIELD_AGENT)
        for project in (self.alpha, self.beta):
            set_project_roles(
                ctx_of(self.admin),
                user_id=agent.pk,
                project_id=project.pk,
                roles={"INVENTORY": "INVENTORY_REQUESTER"},
            )
        self.client.force_login(agent)
        self.client.get(HOME, {"proyecto": str(self.beta.pk)})
        self.assertEqual(self.chosen(), str(self.beta.pk))
        # Pierde Beta en todas las secciones.
        set_project_roles(
            ctx_of(self.admin),
            user_id=agent.pk,
            project_id=self.beta.pk,
            roles={"INVENTORY": "", "PROJECTS": ""},
        )
        page = self.client.get(HOME)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Obra Beta")
        self.assertIsNone(self.chosen())
        # Un proyecto de otra organización metido en la sesión tampoco pasa.
        self.store(self.foreign.pk)
        self.assertNotContains(self.client.get(HOME), "Obra Foránea")
        self.assertIsNone(self.chosen())

    def test_project_role_user_only_sees_their_projects(self) -> None:
        """ADR-0047: el selector de quien tiene roles por proyecto lista solo esos proyectos,
        aunque tenga Registros y Mapas en toda la organización."""
        agent = make_user(self.org, username="selector-residente", role=Role.FIELD_AGENT)
        for project in (self.alpha, self.beta):
            set_project_roles(
                ctx_of(self.admin),
                user_id=agent.pk,
                project_id=project.pk,
                roles={"INVENTORY": "INVENTORY_REQUESTER"},
            )
        self.assertEqual(
            selectable_project_ids(ctx_of(agent)), frozenset({self.alpha.pk, self.beta.pk})
        )
        self.client.force_login(agent)
        page = self.client.get(HOME)
        self.assertContains(page, option(self.alpha))
        self.assertContains(page, option(self.beta))
        self.assertNotContains(page, "Obra Gamma")
        # Pedir Gamma (de su organización pero sin acceso) también vuelve a «Todos».
        page = self.client.get(HOME, {"proyecto": str(self.gamma.pk)})
        self.assertNotContains(page, "Obra Gamma")
        self.assertIsNone(self.chosen())

    def test_a_single_project_is_shown_as_text(self) -> None:
        agent = make_user(self.org, username="selector-uno", role=Role.FIELD_AGENT)
        set_section_grant(
            ctx_of(self.admin),
            user_id=agent.pk,
            section=Section.PROJECTS,
            role=SectionRole.CONTRIBUTOR,
            scope=AccessScope.PROJECTS,
            project_ids=[self.alpha.pk],
        )
        self.client.force_login(agent)
        page = self.client.get(HOME)
        self.assertNotContains(page, PICKER)
        self.assertContains(page, "<strong data-project-current>Obra Alfa</strong>", html=False)

    def test_no_selectable_projects_without_membership(self) -> None:
        outsider = make_user(self.org, username="selector-fuera", with_membership=False)
        self.assertEqual(selectable_project_ids(ctx_of(outsider)), frozenset())

    def test_project_pages_pin_the_choice(self) -> None:
        self.client.force_login(self.admin)
        page = self.client.get(f"/plataforma/proyectos/{self.gamma.pk}/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, option(self.gamma, selected=True))
        self.assertEqual(self.chosen(), str(self.gamma.pk))
        # El proyecto de la página manda sobre `?proyecto=`.
        self.client.get(f"/plataforma/proyectos/{self.gamma.pk}/", {"proyecto": "todos"})
        self.assertEqual(self.chosen(), str(self.gamma.pk))
        # La lista de proyectos no fija nada.
        self.client.get("/plataforma/proyectos/", {"proyecto": "todos"})
        self.assertIsNone(self.chosen())

    def test_selector_route_stores_the_choice_and_goes_back(self) -> None:
        self.client.force_login(self.admin)
        response = self.client.get(
            SELECT, {"proyecto": str(self.alpha.pk), "volver": "/plataforma/inventario/"}
        )
        self.assertRedirects(response, "/plataforma/inventario/", fetch_redirect_response=False)
        self.assertEqual(self.chosen(), str(self.alpha.pk))

    def test_selector_route_only_goes_back_inside_the_platform(self) -> None:
        self.client.force_login(self.admin)
        for back in ("https://evil.example/", "//evil.example/plataforma/", "/admin/", ""):
            with self.subTest(back=back):
                response = self.client.get(SELECT, {"proyecto": "todos", "volver": back})
                self.assertRedirects(response, HOME, fetch_redirect_response=False)

    def test_selector_route_from_a_project_page_opens_the_chosen_project(self) -> None:
        self.client.force_login(self.admin)
        back = f"/plataforma/proyectos/{self.alpha.pk}/tareas/{uuid.uuid4()}/"
        response = self.client.get(SELECT, {"proyecto": str(self.beta.pk), "volver": back})
        self.assertRedirects(
            response, f"/plataforma/proyectos/{self.beta.pk}/", fetch_redirect_response=False
        )
        # Con «Todos», el aviso de elegir en la barra (cronograma, ADR-0059); desde la ficha,
        # que no es una herramienta, la lista de proyectos.
        response = self.client.get(SELECT, {"proyecto": "todos", "volver": back})
        self.assertRedirects(
            response, "/plataforma/elegir-obra/cronograma/?elegir=1", fetch_redirect_response=False
        )
        self.assertIsNone(self.chosen())
        back = f"/plataforma/proyectos/{self.alpha.pk}/ficha/"
        response = self.client.get(SELECT, {"proyecto": "todos", "volver": back})
        self.assertRedirects(response, "/plataforma/proyectos/", fetch_redirect_response=False)

    def test_selector_route_from_project_settings_stays_in_settings(self) -> None:
        """⚙ Configuración (ADR-0057): del proyecto elegido, o la portada con «Todos»."""
        self.client.force_login(self.admin)
        for back in (
            f"/plataforma/proyectos/{self.alpha.pk}/configuracion/general/",
            f"/plataforma/proyectos/{self.alpha.pk}/configuracion/",
        ):
            with self.subTest(back=back):
                response = self.client.get(SELECT, {"proyecto": str(self.beta.pk), "volver": back})
                self.assertRedirects(
                    response,
                    f"/plataforma/proyectos/{self.beta.pk}/configuracion/",
                    fetch_redirect_response=False,
                )
                response = self.client.get(SELECT, {"proyecto": "todos", "volver": back})
                self.assertRedirects(
                    response, "/plataforma/configuracion/", fetch_redirect_response=False
                )

    def test_selector_route_requires_a_session(self) -> None:
        response = self.client.get(SELECT, {"proyecto": "todos", "volver": HOME})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/plataforma/ingresar/", response["Location"])

    def test_access_page_opens_the_chosen_project(self) -> None:
        """«Usuarios y accesos» ya usaba `?proyecto=` para su proyecto: sin él, abre el elegido
        en la barra; con «todos», el primero, como antes, y nunca un 404."""
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/plataforma/accesos/").context["selected"], self.alpha)
        self.client.get(HOME, {"proyecto": str(self.gamma.pk)})
        self.assertEqual(self.client.get("/plataforma/accesos/").context["selected"], self.gamma)
        page = self.client.get("/plataforma/accesos/", {"proyecto": "todos"})
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["selected"], self.alpha)

    def test_every_topbar_has_the_selector(self) -> None:
        self.client.force_login(self.admin)
        for url in (
            HOME,
            "/plataforma/inventario/",
            "/plataforma/inventario/articulos/nuevo/",
            "/plataforma/equipos/",
            "/plataforma/accesos/",
            "/plataforma/proyectos/",
            "/plataforma/mapa/",
            "/plataforma/cierres/",
            "/plataforma/correspondencia/pendientes/",
            "/plataforma/materiales/",
        ):
            with self.subTest(url=url):
                page = self.client.get(url)
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, PICKER)
                self.assertContains(page, 'action="/plataforma/elegir-proyecto/"')
                self.assertContains(page, f'name="volver" value="{url}"')

    def test_selector_route_rejects_tricky_back_urls(self) -> None:
        """Regresiones de la revisión: barra invertida, sin barra final y saltos de línea."""
        self.client.force_login(self.admin)
        for back in (
            "/\\evil.example",
            "/plataforma/\\evil.example",
            "/plataforma",
            "/plataforma/\nLocation: https://evil.example/",
            "/plataforma/inventario/\r\n",
            "/plataforma/ inventario/",
        ):
            with self.subTest(back=back):
                response = self.client.get(SELECT, {"proyecto": "todos", "volver": back})
                self.assertRedirects(response, HOME, fetch_redirect_response=False)

    def test_a_single_project_is_never_stored(self) -> None:
        agent = make_user(self.org, username="selector-solo", role=Role.FIELD_AGENT)
        set_section_grant(
            ctx_of(self.admin),
            user_id=agent.pk,
            section=Section.PROJECTS,
            role=SectionRole.CONTRIBUTOR,
            scope=AccessScope.PROJECTS,
            project_ids=[self.alpha.pk],
        )
        self.client.force_login(agent)
        self.client.get(HOME, {"proyecto": str(self.alpha.pk)})
        self.assertIsNone(self.chosen())
        self.client.get(f"/plataforma/proyectos/{self.alpha.pk}/")
        self.assertIsNone(self.chosen())

    def test_org_wide_access_in_a_project_section_lists_every_project(self) -> None:
        """Un acceso de toda la organización en una sección por proyecto (Inventario) deja
        elegir todos; los de Registros de campo y Mapas del agente de campo, no."""
        agent = make_user(self.org, username="selector-bodega", role=Role.FIELD_AGENT)
        self.assertEqual(selectable_project_ids(ctx_of(agent)), frozenset())
        set_section_grant(
            ctx_of(self.admin),
            user_id=agent.pk,
            section=Section.INVENTORY,
            role=SectionRole.STOCK_KEEPER,
            scope=AccessScope.ORGANIZATION,
        )
        self.assertIsNone(selectable_project_ids(ctx_of(agent)))

    def test_the_bar_costs_one_query_on_a_project_page(self) -> None:
        """La barra y el menú reutilizan el contexto que la vista ya resolvió: entre los dos solo
        suman la consulta de los proyectos elegibles (la elección ya está guardada) y la de la
        insignia de Correspondencia del menú (ADR-0058)."""
        self.client.force_login(self.admin)
        url = f"/plataforma/proyectos/{self.alpha.pk}/"
        self.client.get(url)  # guarda la elección y calienta las cachés de Django

        def count() -> int:
            with CaptureQueriesContext(connection) as queries:
                self.assertEqual(self.client.get(url).status_code, 200)
            # Sin los puntos de guardado de la insignia (en producción no hay transacción).
            return len([q for q in queries if "SAVEPOINT" not in q["sql"]])

        with_bar = count()
        templates = copy.deepcopy(settings.TEMPLATES)
        processors = templates[0]["OPTIONS"]["context_processors"]
        processors.remove("suno.core.context_processors.project_selector")
        processors.remove("suno.core.context_processors.sidebar_menu")
        with override_settings(TEMPLATES=templates):
            without_bar = count()
        self.assertEqual(with_bar - without_bar, 2)
