"""Menú lateral por áreas (ADR-0058) con cinco módulos de obra (ADR-0060).

Cada entrada se ve **si y solo si** su destino abre (200) para esa persona y esa elección de la
barra, y la de un módulo lleva a la primera de sus pestañas que abre; el elegidor de obra solo
nombra obras donde la herramienta abre; la insignia de Correspondencia sigue a la obra elegida;
la entrada activa sigue a la ruta; y el menú no hace consultas por entrada ni por obra.
"""

from __future__ import annotations

import re
import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.contrib.sessions.backends.db import SessionStore
from django.db import connection
from django.test import RequestFactory, TestCase
from django.test.utils import CaptureQueriesContext

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_project_roles, set_section_grant
from suno.core.context import web_request_context
from suno.core.menu import (
    BY_KEY,
    MENU,
    Module,
    Tool,
    pick_url,
    sidebar_menu_for,
    tool_for_route,
)
from suno.core.models import Project, Role
from suno.core.project_scope import LAST_KEY, SESSION_KEY, project_choice
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.tests.factories import TODAY, corr_world, grant_correspondence
from suno.correspondence.tests.followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

HOME = "/plataforma/"
SIDEBAR = re.compile(r'<nav class="sidebar-nav">(.*?)</nav>', re.S)
HREF = re.compile(r'href="([^"]+)"')


def sidebar(page: str) -> str:
    found = SIDEBAR.search(page)
    return found.group(1) if found else ""


def links(page: str) -> set[str]:
    """Los enlaces del menú (sin los iconos `…/icons.svg#x`)."""
    return {href for href in HREF.findall(sidebar(page)) if "icons.svg" not in href}


def path_of(url: str) -> str:
    return url.split("#")[0]


def entry_href(menu: str, label: str) -> str:
    """El enlace de la entrada del menú con ese nombre ("" si no está)."""
    found = re.search(
        rf'<a (?:class="active" )?href="([^"]+)"><svg[^>]*><use[^>]*></use></svg> {label}<', menu
    )
    return found.group(1) if found else ""


def active_label(page: str) -> str:
    found = re.search(
        r'<a class="active" href="[^"]+"><svg[^>]*><use[^>]*></use></svg> ([^<]+)<', sidebar(page)
    )
    return found.group(1) if found else ""


class World:
    """Una organización con dos obras (A y B), otra organización con una obra ajena, los siete
    perfiles del plan y dos de una sola obra elegible."""

    def __init__(self) -> None:
        self.w = w = corr_world()
        self.a, self.b = w.project, w.other_project
        self.foreign = corr_world("Ajena").project
        org = w.org

        def user(name: str, role: Any) -> Any:
            return make_user(org, username=name, role=role)

        supervisor = user("supervision", Role.SUPERVISOR)
        agent = user("agente", Role.FIELD_AGENT)
        reader = user("lector", Role.VIEWER)
        corr_project = user("gestor-obra", Role.VIEWER)
        grant_correspondence(
            w, corr_project, SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=[self.a]
        )
        budgets = user("presupuestos", Role.SUPERVISOR)
        set_section_grant(
            w.ctx(), user_id=budgets.pk, section=Section.BUDGETS, role=SectionRole.MANAGER,
            scope=AccessScope.ORGANIZATION,
        )  # fmt: skip
        costs = user("costos-obra", Role.VIEWER)
        for section in (Section.COSTS, Section.LABOR):
            set_section_grant(
                w.ctx(), user_id=costs.pk, section=section, role=SectionRole.CONTRIBUTOR,
                scope=AccessScope.PROJECTS, project_ids=[self.a.pk],
            )  # fmt: skip
        one_project = user("una-obra", Role.FIELD_AGENT)
        set_project_roles(
            w.ctx(),
            user_id=one_project.pk,
            project_id=self.a.pk,
            roles={
                str(Section.PROJECTS): str(SectionRole.VIEWER),
                str(Section.CORRESPONDENCE): str(SectionRole.MANAGER),
            },
        )
        # Una sola obra elegible con Costos: Cierres y Materiales tienen vista de organización.
        one_project_costs = user("una-obra-costos", Role.FIELD_AGENT)
        set_project_roles(
            w.ctx(),
            user_id=one_project_costs.pk,
            project_id=self.a.pk,
            roles={
                str(Section.PROJECTS): str(SectionRole.VIEWER),
                str(Section.COSTS): str(SectionRole.CONTRIBUTOR),
            },
        )
        self.users = {
            "admin": w.admin,
            "supervision": supervisor,
            "agente": agent,
            "gestor-correspondencia-por-obra": corr_project,
            "gestor-presupuestos": budgets,
            "costos-por-obra": costs,
            "lector": reader,
            "una-obra": one_project,
            "una-obra-costos": one_project_costs,
        }


@skip_without_db
class DriftInvariantTests(TestCase):
    """Sin deriva en los dos sentidos, como la de ADR-0057: una entrada se pinta **si y solo si**
    su destino abre (200) con esa elección; si no se pinta, ninguno de sus destinos posibles
    abre (ninguna pestaña del módulo en ninguna obra, ni su elegidor, ni la vista de la
    organización de una pestaña). Con una obra elegida, la entrada de un módulo lleva a la primera
    pestaña que abre (ADR-0060). Falla si alguien endurece o abre una vista sin tocar
    `core/menu.py`, o al revés."""

    def setUp(self) -> None:
        self.world = World()

    def choose(self, value: str) -> str:
        """Elige en la barra y devuelve el menú de Inicio."""
        return self.client.get(HOME, {"proyecto": value}).content.decode()

    def selected(self) -> Project | None:
        raw = self.client.session.get(SESSION_KEY)
        return Project.objects.get(pk=raw) if raw else None

    def opens(self, url: str) -> bool:
        """El destino abre: 200, también tras la redirección del elegidor (a la obra elegida o a
        la última usada, que abrir otras páginas de obra en esta misma prueba puede fijar)."""
        return self.client.get(path_of(url), follow=True).status_code == 200

    def candidates(self, item: Tool | Module, selected: Project | None) -> list[str]:
        """Todos los destinos posibles de la entrada con esa elección (los de un módulo, en el
        orden de sus pestañas)."""
        world = self.world
        if isinstance(item, Module):
            if selected is not None:
                return [tab.project_url(selected) for tab in item.tabs]
            found = [pick_url(item)]
            for project in (world.a, world.b):
                found += [tab.project_url(project) for tab in item.tabs]
            return found + [tab.org_url() for tab in item.tabs if tab.org_route]
        if selected is not None and item.project_route:
            return [item.project_url(selected)]
        found = [item.org_url()] if item.org_route else []
        if item.project_route:
            found += [pick_url(item), item.project_url(world.a), item.project_url(world.b)]
        return found

    def check(self, label: str, value: str) -> set[str]:
        page = self.choose(value)
        shown = links(page)
        selected = self.selected()
        menu_urls = {}
        for href in shown:
            for item in MENU:
                if href in self.candidates(item, selected) or (
                    isinstance(item, Tool) and item.org_route and href == item.org_url()
                ):
                    menu_urls[item.key] = href
        keys = set()
        for item in MENU:
            with self.subTest(user=label, choice=value, entry=item.key):
                if item.key in menu_urls:
                    keys.add(item.key)
                    self.assertTrue(self.opens(menu_urls[item.key]), menu_urls[item.key])
                    if isinstance(item, Module) and selected is not None:
                        first = next(u for u in self.candidates(item, selected) if self.opens(u))
                        self.assertEqual(menu_urls[item.key], first)
                else:
                    for url in self.candidates(item, selected):
                        self.assertFalse(self.opens(url), url)
        # Sin fugas: el menú no nombra obras de otra organización ni de las que no se ven.
        self.assertNotIn(str(self.world.foreign.pk), sidebar(page))
        self.assertNotIn(self.world.foreign.name, sidebar(page))
        return keys

    def test_shown_if_and_only_if_it_opens(self) -> None:
        world = self.world
        seen: dict[str, set[str]] = {}
        for label, user in world.users.items():
            self.client.force_login(user)
            for value in ("todos", str(world.a.pk), str(world.b.pk)):
                seen[f"{label}/{value}"] = self.check(label, value)
            self.client.logout()
        # Que no pase en vacío: cada entrada se ve para alguien y falta para alguien.
        everything = set().union(*seen.values())
        self.assertEqual(everything, {item.key for item in MENU})
        for item in MENU:
            # Inicio, Proyectos, Mapa y Registros los tiene todo miembro (`LEGACY_GRANTS`).
            if item.key not in ("home", "projects", "map", "records"):
                self.assertTrue(any(item.key not in keys for keys in seen.values()), item.key)

    def test_one_project_profile_never_names_the_other(self) -> None:
        world = self.world
        for label in ("una-obra", "una-obra-costos"):
            self.client.force_login(world.users[label])
            for value in ("todos", str(world.a.pk), str(world.b.pk)):
                with self.subTest(user=label, choice=value):
                    menu = sidebar(self.choose(value))
                    self.assertNotIn(str(world.b.pk), menu)
                    # Con una sola obra posible, las herramientas de obra van directo a ella.
                    self.assertIn(f'href="/plataforma/proyectos/{world.a.pk}/"', menu)
                    self.assertNotIn("/plataforma/elegir-obra/", menu)


@skip_without_db
class MenuShapeTests(TestCase):
    def setUp(self) -> None:
        self.world = World()

    def page(self, user_key: str, value: str = "todos") -> str:
        self.client.force_login(self.world.users[user_key])
        return sidebar(self.client.get(HOME, {"proyecto": value}).content.decode())

    def test_areas_in_order_and_empty_ones_are_not_painted(self) -> None:
        menu = self.page("admin")
        labels = re.findall(r"<p>([^<]+)</p>", menu)
        self.assertEqual(labels, ["General", "Planificación", "Costos", "Operación"])
        entries = re.findall(r"</svg> ([^<]+)<", menu)
        self.assertEqual(
            entries[entries.index("Cronograma") : entries.index("Registros")],
            ["Cronograma", "Presupuesto", "Control de costos", "Flujo de caja", "Contratos"],
        )
        # Salen del menú (quedan como pestañas o botones de su módulo, ADR-0060).
        for gone in ("Gantt", "Historial", "Importar XML", "Matriz de homologación", "Costos",
                     "Cierres", "Presupuestos", "Control (valor ganado)"):  # fmt: skip
            self.assertNotIn(gone, entries)
        self.assertIn("Configuración", menu)
        self.assertNotIn("Usuarios y accesos", menu)  # ⚑10: va dentro de Configuración
        agent = self.page("agente")
        self.assertNotIn("<p>Costos</p>", agent)

    def test_todos_opens_org_views_or_the_picker(self) -> None:
        menu = self.page("admin")
        self.assertIn('href="/plataforma/elegir-obra/presupuestos/"', menu)
        self.assertIn('href="/plataforma/elegir-obra/cronograma/"', menu)
        # Control de costos sigue ADR-0059 (última obra o aviso), no la matriz de cierres.
        self.assertIn('href="/plataforma/elegir-obra/control-de-costos/"', menu)
        self.assertNotIn('href="/plataforma/cierres/"', menu)
        self.assertIn('href="/plataforma/correspondencia/pendientes/"', menu)
        self.assertIn('href="/plataforma/materiales/"', menu)
        # Tareo solo existe por obra: elegidor, aunque lea Trabajadores (revisión de ADR-0058).
        self.assertIn('href="/plataforma/elegir-obra/tareo/"', menu)

    def test_chosen_project_opens_its_tools(self) -> None:
        a = self.world.a
        menu = self.page("admin", str(a.pk))
        for key in ("budgets", "control", "cashflow", "contracts", "correspondence", "labor",
                    "materials", "schedule"):  # fmt: skip
            self.assertIn(f'href="{BY_KEY[key].project_url(a)}"', menu, key)
        self.assertEqual(entry_href(menu, "Control de costos"), BY_KEY["control"].project_url(a))
        for key in ("gantt", "progress_curve", "history", "import", "matrix", "costs", "closing"):
            self.assertNotIn(f'href="{BY_KEY[key].project_url(a)}"', menu, key)
        self.assertNotIn("/plataforma/elegir-obra/", menu)

    def test_per_project_role_hides_the_tool_in_the_other_project(self) -> None:
        world = self.world
        menu = self.page("gestor-correspondencia-por-obra", str(world.b.pk))
        self.assertNotIn("Correspondencia", menu)
        menu = self.page("gestor-correspondencia-por-obra", str(world.a.pk))
        self.assertIn(f'href="/plataforma/proyectos/{world.a.pk}/correspondencia/"', menu)
        menu = self.page("costos-por-obra")
        # Con «Todos», la única obra donde lee Costos va directo, sin elegidor.
        self.assertEqual(entry_href(menu, "Contratos"), BY_KEY["contracts"].project_url(world.a))
        self.assertEqual(entry_href(menu, "Flujo de caja"), BY_KEY["cashflow"].project_url(world.a))
        # Valor ganado abre en las dos (lee Presupuestos en toda la organización): elegidor.
        self.assertEqual(
            entry_href(menu, "Control de costos"), "/plataforma/elegir-obra/control-de-costos/"
        )


@skip_without_db
class OneProjectOpensItsToolsTests(TestCase):
    """Decisión del usuario del 2026-12-29: con una sola obra elegible (la barra la nombra sin
    filtrar, ⚑4 de ADR-0056), las herramientas con vista de la organización abren la de su obra
    si abren ahí. Los listados de la organización siguen abriendo por su URL, sin filtrar."""

    def setUp(self) -> None:
        self.world = World()

    def menu(self, label: str) -> str:
        self.client.force_login(self.world.users[label])
        return sidebar(self.client.get(HOME).content.decode())

    def test_correspondence_closing_and_materials_open_the_project(self) -> None:
        a = self.world.a
        menu = self.menu("una-obra-costos")
        for key in ("costs", "cashflow", "contracts", "materials"):
            self.assertIn(f'href="{BY_KEY[key].project_url(a)}"', menu, key)
        # Sin Presupuestos, Control de costos abre su primera pestaña que abre: Costo real.
        self.assertEqual(entry_href(menu, "Control de costos"), BY_KEY["costs"].project_url(a))
        self.assertNotIn('href="/plataforma/cierres/"', menu)
        self.assertNotIn('href="/plataforma/materiales/"', menu)
        # La vista de la organización no se cierra: solo deja de ser el destino del menú.
        for url in ("/plataforma/cierres/", "/plataforma/materiales/"):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        menu = self.menu("una-obra")
        self.assertIn(f'href="{BY_KEY["correspondence"].project_url(a)}"', menu)
        self.assertNotIn('href="/plataforma/correspondencia/pendientes/"', menu)
        self.assertEqual(
            self.client.get("/plataforma/correspondencia/pendientes/").status_code, 200
        )

    def test_with_two_projects_the_org_view_stays(self) -> None:
        menu = self.menu("costos-por-obra")
        self.assertIn('href="/plataforma/materiales/"', menu)
        # Control de costos no usa la matriz de cierres: sigue ADR-0059 (ADR-0060).
        self.assertNotIn('href="/plataforma/cierres/"', menu)
        self.assertEqual(
            entry_href(menu, "Control de costos"), "/plataforma/elegir-obra/control-de-costos/"
        )
        menu = self.menu("gestor-correspondencia-por-obra")
        self.assertIn('href="/plataforma/correspondencia/pendientes/"', menu)

    def test_tools_without_the_project_keep_the_org_view(self) -> None:
        """Si la herramienta no abre en su única obra, lo de siempre: la vista de la
        organización (o nada)."""
        world = self.world
        user = world.users["una-obra"]
        set_section_grant(
            world.w.ctx(), user_id=user.pk, section=Section.COSTS, role=SectionRole.VIEWER,
            scope=AccessScope.PROJECTS, project_ids=[world.b.pk],
        )  # fmt: skip
        menu = self.menu("una-obra")
        # Solo la matriz de cierres de la organización abre: Control de costos lleva a ella, para
        # que la entrada se pinte si y solo si alguno de sus destinos abre (ADR-0060).
        self.assertEqual(entry_href(menu, "Control de costos"), "/plataforma/cierres/")
        self.assertIn('href="/plataforma/materiales/"', menu)
        self.assertNotIn(f'href="{BY_KEY["costs"].project_url(world.a)}"', menu)
        page = self.client.get("/plataforma/cierres/")
        self.assertEqual(active_label(page.content.decode()), "Control de costos")

    def test_the_selector_keeps_the_same_rule(self) -> None:
        a = self.world.a
        self.client.force_login(self.world.users["una-obra-costos"])
        back = f"/plataforma/proyectos/{a.pk}/cierres/"
        response = self.client.get(
            "/plataforma/elegir-proyecto/", {"proyecto": "todos", "volver": back}
        )
        self.assertEqual(response["Location"], back)


@skip_without_db
class PickerTests(TestCase):
    def setUp(self) -> None:
        self.world = World()

    def test_without_a_last_project_it_asks_in_the_bar(self) -> None:
        """ADR-0059: un solo selector, el de la barra (resaltado); la página solo nombra obras."""
        world = self.world
        self.client.force_login(world.w.admin)
        page = self.client.get("/plataforma/elegir-obra/presupuestos/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Elige una obra en la barra superior")
        self.assertContains(page, 'class="project-selector is-needed"')
        self.assertContains(page, "autofocus")
        notice = page.content.decode().split("data-pick-notice", 1)[1].split("</section>")[0]
        self.assertIn(world.a.name, notice)
        self.assertIn(world.b.name, notice)
        self.assertNotIn("href=", notice)
        self.assertNotContains(page, world.foreign.name)
        self.assertContains(page, 'class="active" href="/plataforma/elegir-obra/presupuestos/"')

    def test_with_todos_it_opens_the_last_project(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        self.client.get(f"/plataforma/proyectos/{world.b.pk}/presupuestos/")
        self.client.get(HOME, {"proyecto": "todos"})
        self.assertIsNone(self.client.session.get(SESSION_KEY))
        response = self.client.get("/plataforma/elegir-obra/cronograma/")
        self.assertRedirects(
            response, BY_KEY["schedule"].project_url(world.b), fetch_redirect_response=False
        )
        # Pasar a «Todos» desde la obra pide el aviso: no la vuelve a abrir.
        page = self.client.get("/plataforma/elegir-obra/cronograma/", {"elegir": "1"})
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "Elige una obra en la barra superior")

    def test_a_last_project_that_is_no_longer_eligible_is_ignored(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        session = self.client.session
        session[LAST_KEY] = str(world.foreign.pk)
        session.save()
        page = self.client.get("/plataforma/elegir-obra/presupuestos/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, world.foreign.name)

    def test_choosing_fixes_the_bar(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        self.client.get(HOME, {"proyecto": "todos"})
        self.client.get(f"/plataforma/proyectos/{world.b.pk}/presupuestos/")
        self.assertEqual(self.client.session.get(SESSION_KEY), str(world.b.pk))
        # Con la obra elegida, el elegidor va directo.
        response = self.client.get("/plataforma/elegir-obra/presupuestos/")
        self.assertRedirects(
            response, f"/plataforma/proyectos/{world.b.pk}/presupuestos/",
            fetch_redirect_response=False,
        )  # fmt: skip

    def test_one_possible_project_goes_straight_there(self) -> None:
        world = self.world
        self.client.force_login(world.users["gestor-correspondencia-por-obra"])
        response = self.client.get("/plataforma/elegir-obra/correspondencia/")
        self.assertRedirects(
            response, f"/plataforma/proyectos/{world.a.pk}/correspondencia/",
            fetch_redirect_response=False,
        )  # fmt: skip

    def test_without_the_tool_or_unknown_is_404_without_leaks(self) -> None:
        world = self.world
        self.client.force_login(world.users["agente"])
        for slug in ("presupuestos", "costos", "no-existe"):
            response = self.client.get(f"/plataforma/elegir-obra/{slug}/")
            self.assertEqual(response.status_code, 404, slug)
            self.assertNotContains(response, world.a.name, status_code=404)
        self.client.force_login(world.users["costos-por-obra"])
        # Elegir una obra ajena en la barra no la abre ni la nombra.
        self.client.get(HOME, {"proyecto": str(world.foreign.pk)})
        response = self.client.get("/plataforma/elegir-obra/costos/")
        self.assertRedirects(
            response, f"/plataforma/proyectos/{world.a.pk}/costos/", fetch_redirect_response=False
        )

    def test_post_is_not_allowed(self) -> None:
        self.client.force_login(self.world.w.admin)
        self.assertEqual(self.client.post("/plataforma/elegir-obra/costos/").status_code, 405)


@skip_without_db
class BadgeTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.world = World()
        w = self.world.w
        comm(w, date(2026, 3, 19), assignee=w.admin)
        comm(w, TODAY, assignee=w.admin, project=self.world.b)
        comm(w, TODAY, assignee=w.admin, project=self.world.b)

    def badge(self, value: str) -> str:
        page = sidebar(self.client.get(HOME, {"proyecto": value}).content.decode())
        found = re.search(r'<span class="nav-count" aria-hidden="true">([^<]+)</span>', page)
        return found.group(1) if found else ""

    def test_follows_the_chosen_project(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        self.assertEqual(self.badge("todos"), "3")
        self.assertEqual(self.badge(str(world.a.pk)), "1")
        self.assertEqual(self.badge(str(world.b.pk)), "2")

    def test_only_what_the_person_reads(self) -> None:
        world = self.world
        manager = world.users["gestor-correspondencia-por-obra"]
        w = world.w
        comm(w, TODAY, assignee=manager)
        comm(w, TODAY, assignee=manager, project=world.b)  # no la lee: no suma
        self.client.force_login(manager)
        self.assertEqual(self.badge("todos"), "1")


@skip_without_db
class ActiveEntryTests(TestCase):
    def setUp(self) -> None:
        self.world = World()

    def test_project_pages_mark_their_module(self) -> None:
        a = self.world.a
        self.client.force_login(self.world.w.admin)
        cases = {
            "schedule": "Cronograma", "gantt": "Cronograma", "progress_curve": "Cronograma",
            "history": "Cronograma", "import": "Cronograma", "budgets": "Presupuesto",
            "matrix": "Presupuesto",
            "control": "Control de costos", "costs": "Control de costos",
            "closing": "Control de costos", "cashflow": "Flujo de caja",
            "contracts": "Contratos", "correspondence": "Correspondencia", "labor": "Tareo",
        }  # fmt: skip
        for key, label in cases.items():
            url = BY_KEY[key].project_url(a)
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, key)
            self.assertEqual(active_label(page.content.decode()), label, key)
        for url, label in (
            (f"/plataforma/proyectos/{a.pk}/costos/por-aprobar/", "Control de costos"),
            ("/plataforma/cierres/", "Control de costos"),
            ("/plataforma/elegir-obra/gantt/?elegir=1", "Cronograma"),
            ("/plataforma/elegir-obra/matriz/?elegir=1", "Presupuesto"),
            ("/plataforma/elegir-obra/cierres/?elegir=1", "Control de costos"),
        ):
            # Con «Todos» y `?elegir=1`, el elegidor pinta su aviso (no redirige).
            self.client.get(HOME, {"proyecto": "todos"})
            page = self.client.get(url)
            self.assertEqual(page.status_code, 200, url)
            self.assertEqual(active_label(page.content.decode()), label, url)
        page = self.client.get(f"/plataforma/proyectos/{a.pk}/ficha/").content.decode()
        self.assertIn('class="active" href="/plataforma/proyectos/"', sidebar(page))

    def test_access_pages_mark_configuration(self) -> None:
        self.client.force_login(self.world.w.admin)
        page = self.client.get("/plataforma/accesos/").content.decode()
        self.assertIn('class="active" href="/plataforma/configuracion/"', sidebar(page))
        # ⚑10: la cabecera de Configuración, con su pestaña marcada.
        self.assertIn('aria-current="page">Usuarios y accesos</a>', page)


@skip_without_db
class QueryCountTests(TestCase):
    """El menú corre en cada página. Con el contexto y la elección de la barra ya resueltos, y
    **sin** precalentar `platform_navigation` (incluye `has_settings`), cuesta lo mismo con dos
    obras que con veinte, para un perfil de organización y uno por obra, con «Todos» y con una
    obra elegida: sin consultas por entrada ni por obra."""

    def setUp(self) -> None:
        self.world = World()

    def count(self, user: Any, value: str) -> int:
        request = RequestFactory().get(HOME, {"proyecto": value})
        request.user = user
        request.session = SessionStore()
        ctx = web_request_context(request)
        project_choice(request, ctx)
        with CaptureQueriesContext(connection) as captured:
            menu = sidebar_menu_for(request)
        self.assertTrue(menu.groups)
        return len([q for q in captured.captured_queries if "SAVEPOINT" not in q["sql"]])

    def test_bounded(self) -> None:
        world = self.world
        cases = [
            (label, value)
            for label in ("admin", "costos-por-obra", "gestor-correspondencia-por-obra", "una-obra")
            for value in ("todos", str(world.a.pk))
        ]
        before = {case: self.count(world.users[case[0]], case[1]) for case in cases}
        for n in range(18):
            Project.objects.create(org=world.w.org, name=f"Más {n}", created_by=world.w.admin)
        for case in cases:
            with self.subTest(case=case):
                # El superusuario, `settings_projects` y la insignia, como mucho.
                self.assertLessEqual(before[case], 3)
                self.assertEqual(self.count(world.users[case[0]], case[1]), before[case])


@skip_without_db
class PageFilterFollowsTheBarTests(TestCase):
    """Hallazgo 9 de la entrega 1 (⚑9): el filtro propio de la página mueve la barra."""

    def setUp(self) -> None:
        self.world = World()
        self.client.force_login(self.world.w.admin)

    def chosen(self) -> str | None:
        return self.client.session.get(SESSION_KEY)

    def test_equipment_and_pending_lists(self) -> None:
        world = self.world
        for url, param in (
            ("/plataforma/equipos/", "project"),
            ("/plataforma/equipos/usos/", "project"),
            ("/plataforma/correspondencia/pendientes/todas/", "obra"),
        ):
            with self.subTest(url=url):
                self.client.get(HOME, {"proyecto": str(world.a.pk)})
                page = self.client.get(url, {param: str(world.b.pk)})
                self.assertEqual(page.status_code, 200)
                self.assertEqual(self.chosen(), str(world.b.pk))
                # La barra de esa misma página ya nombra la obra del filtro.
                bar = page.content.decode().split('id="project-picker"', 1)[1].split("</select>")[0]
                self.assertIn(f'<option value="{world.b.pk}" selected>', bar)
                self.client.get(url, {param: ""})
                self.assertIsNone(self.chosen())
                self.client.get(HOME, {"proyecto": str(world.a.pk)})
                for raw in (str(world.foreign.pk), "no-es-uuid"):
                    self.client.get(url, {param: raw})
                    self.assertEqual(self.chosen(), str(world.a.pk), raw)


@skip_without_db
class SwitchProjectKeepsTheToolTests(TestCase):
    """⚑7: cambiar de obra en la barra desde una herramienta de obra se queda en la herramienta."""

    SELECT = "/plataforma/elegir-proyecto/"

    def setUp(self) -> None:
        self.world = World()

    def go(self, value: str, back: str) -> str:
        response = self.client.get(self.SELECT, {"proyecto": value, "volver": back})
        self.assertEqual(response.status_code, 302)
        return response["Location"]

    def test_same_tool_in_the_new_project_or_its_org_view(self) -> None:
        world = self.world
        a, b = world.a, world.b
        self.client.force_login(world.w.admin)
        back = f"/plataforma/proyectos/{a.pk}/presupuestos/"
        self.assertEqual(self.go(str(b.pk), back), f"/plataforma/proyectos/{b.pk}/presupuestos/")
        # Sin vista de organización: su elegidor (abre en A y en B).
        self.assertEqual(self.go("todos", back), "/plataforma/elegir-obra/presupuestos/?elegir=1")
        back = f"/plataforma/proyectos/{a.pk}/ficha/"
        self.assertEqual(self.go("todos", back), "/plataforma/proyectos/")
        back = f"/plataforma/proyectos/{a.pk}/cierres/"
        self.assertEqual(self.go("todos", back), "/plataforma/cierres/")
        back = f"/plataforma/proyectos/{a.pk}/correspondencia/"
        self.assertEqual(self.go("todos", back), "/plataforma/correspondencia/pendientes/")

    def test_tool_closed_in_the_new_project_goes_to_its_overview(self) -> None:
        world = self.world
        self.client.force_login(world.users["gestor-correspondencia-por-obra"])
        back = f"/plataforma/proyectos/{world.a.pk}/correspondencia/"
        self.assertEqual(
            self.go(str(world.b.pk), back), f"/plataforma/proyectos/{world.b.pk}/ficha/"
        )


@skip_without_db
class ProjectPageTests(TestCase):
    """ADR-0060: el encabezado de la obra ya no lleva pestañas (las pone cada módulo, en una
    sola fila); la ficha conserva los accesos a todas las herramientas que abren (⚑6)."""

    def setUp(self) -> None:
        self.world = World()

    def test_header_has_no_area_row(self) -> None:
        a = self.world.a
        self.client.force_login(self.world.w.admin)
        page = self.client.get(f"/plataforma/proyectos/{a.pk}/presupuestos/").content.decode()
        heading = page.split('<section class="workspace-heading">', 1)[1].split("</section>")[0]
        self.assertNotIn("<nav", heading)
        self.assertIn(f'href="/plataforma/proyectos/{a.pk}/ficha/"', heading)
        self.assertIn('href="/plataforma/proyectos/"', heading)
        self.assertIn("Fecha de corte", page)

    def test_overview_keeps_every_tool(self) -> None:
        a = self.world.a
        self.client.force_login(self.world.w.admin)
        page = self.client.get(f"/plataforma/proyectos/{a.pk}/ficha/")
        for key in ("schedule", "gantt", "progress_curve", "history", "import", "budgets",
                    "matrix", "control", "costs", "closing", "cashflow", "contracts"):  # fmt: skip
            self.assertContains(page, f'href="{BY_KEY[key].project_url(a)}"')

    def test_overview_links_only_what_opens(self) -> None:
        world = self.world
        self.client.force_login(world.users["gestor-correspondencia-por-obra"])
        page = self.client.get(f"/plataforma/proyectos/{world.a.pk}/ficha/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, f'href="/plataforma/proyectos/{world.a.pk}/correspondencia/"')
        self.assertNotContains(page, f'href="/plataforma/proyectos/{world.a.pk}/importar/"')
        page = self.client.get(f"/plataforma/proyectos/{world.b.pk}/ficha/")
        self.assertNotContains(page, f'href="/plataforma/proyectos/{world.b.pk}/correspondencia/"')
        self.assertEqual(
            self.client.get(f"/plataforma/proyectos/{world.foreign.pk}/ficha/").status_code, 404
        )

    def test_the_list_links_to_the_overview(self) -> None:
        a = self.world.a
        self.client.force_login(self.world.w.admin)
        self.assertContains(
            self.client.get("/plataforma/proyectos/"), f'href="/plataforma/proyectos/{a.pk}/ficha/"'
        )


@skip_without_db
class ReviewFixesTests(TestCase):
    """Hallazgos de la revisión de código de la entrega 3."""

    def setUp(self) -> None:
        self.world = World()

    def test_closing_links_the_whole_organization(self) -> None:
        a = self.world.a
        url = f"/plataforma/proyectos/{a.pk}/cierres/"
        link = 'href="/plataforma/cierres/">Todas las obras</a>'
        self.client.force_login(self.world.w.admin)
        self.client.get(HOME, {"proyecto": str(a.pk)})
        self.assertContains(self.client.get(url), link)

    def test_closing_link_follows_the_org_rule(self) -> None:
        from suno.core.menu import closing_org

        world = self.world
        for label, user in world.users.items():
            ctx = world.w.ctx(user)
            self.client.force_login(user)
            opens = self.client.get("/plataforma/cierres/").status_code == 200
            with self.subTest(user=label):
                self.assertEqual(closing_org(ctx), opens)

    def test_equipment_options_and_ignored_value(self) -> None:
        world = self.world
        user = make_user(world.w.org, username="equipos-obra", role=Role.VIEWER)
        set_section_grant(
            world.w.ctx(), user_id=user.pk, section=Section.EQUIPMENT, role=SectionRole.VIEWER,
            scope=AccessScope.PROJECTS, project_ids=[world.a.pk],
        )  # fmt: skip
        self.client.force_login(user)
        self.client.get(HOME, {"proyecto": str(world.a.pk)})
        for url in ("/plataforma/equipos/", "/plataforma/equipos/usos/"):
            with self.subTest(url=url):
                page = self.client.get(url, {"project": str(world.foreign.pk)})
                self.assertEqual(page.status_code, 200)
                self.assertEqual([p.pk for p in page.context["projects"]], [world.a.pk])
                # El valor ajeno se ignora: la página usa la obra de la barra, que no cambia.
                self.assertEqual(page.context["selected_project"], str(world.a.pk))
                self.assertEqual(self.client.session.get(SESSION_KEY), str(world.a.pk))
                self.assertNotContains(page, world.foreign.name)

    def test_pending_export_does_not_move_the_bar(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        self.client.get(HOME, {"proyecto": str(world.a.pk)})
        response = self.client.get(
            "/plataforma/correspondencia/pendientes/todas.xlsx", {"obra": str(world.b.pk)}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.session.get(SESSION_KEY), str(world.a.pk))

    def test_unreadable_obra_uses_the_bar(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        self.client.get(HOME, {"proyecto": str(world.a.pk)})
        page = self.client.get("/plataforma/correspondencia/pendientes/todas/", {"obra": "x"})
        self.assertEqual(page.context["filters"].project_id, world.a.pk)

    def test_history_download_marks_history(self) -> None:
        tool = tool_for_route("projects", "import_xml")
        self.assertIsNotNone(tool)
        self.assertEqual(tool.key if tool else "", "history")

    def test_task_page_shows_planning(self) -> None:
        from suno.core.models import Task

        a = self.world.a
        task = Task.objects.create(
            org=a.org,
            project=a,
            uid=1,
            outline_number="1",
            outline_level=1,
            sort_order=0,
            name="Excavación",
            finish=date(2026, 3, 31),
        )
        self.client.force_login(self.world.w.admin)
        page = self.client.get(f"/plataforma/proyectos/{a.pk}/tareas/{task.pk}/")
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, '<nav class="pj-tabs" aria-label="Cronograma">')
        self.assertContains(page, 'aria-current="page">Actividades</a>')
