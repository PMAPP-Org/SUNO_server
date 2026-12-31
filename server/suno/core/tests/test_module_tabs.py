"""Una sola fila de pestañas por módulo, con las acciones como botones (ADR-0060).

Cada módulo pinta sus vistas como pestañas (solo las que abren para la persona, con las mismas
comprobaciones del menú) y sus acciones como botones a la derecha; una subvista puede tener una
segunda fila, más pequeña, y nunca hay más de dos. Los segmentos viejos del elegidor siguen
abriendo su herramienta.
"""

from __future__ import annotations

import re
import unittest

from django.test import TestCase

from suno.core.menu import BY_KEY
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.core.tests.test_menu_by_areas import HOME, World

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROW = re.compile(r'<div class="module-tabs">(.*?)\n</div>', re.S)
TABS = re.compile(r'<nav class="pj-tabs" aria-label="[^"]*">(.*?)</nav>', re.S)
ACTIONS = re.compile(r'<div class="module-actions">(.*?)</div>', re.S)
ACTION_WORDS = ("Nuevo", "Importar", "Exportar", "Descargar")
SCHEDULE_TABS = ["Actividades", "Gantt", "Curva de avance", "Historial"]


def row(page: str) -> str:
    found = ROW.search(page)
    return found.group(1) if found else ""


def tab_labels(page: str) -> list[str]:
    found = TABS.search(row(page))
    return re.findall(r">([^<]+)</a>", found.group(1)) if found else []


def current_tab(page: str) -> str:
    found = TABS.search(row(page))
    current = re.search(r'aria-current="page">([^<]+)</a>', found.group(1)) if found else None
    return current.group(1) if current else ""


def actions(page: str) -> str:
    found = ACTIONS.search(row(page))
    return found.group(1) if found else ""


@skip_without_db
class ModuleTabsTests(TestCase):
    def setUp(self) -> None:
        self.world = World()
        self.a = self.world.a

    def get(self, user_key: str, url: str) -> str:
        self.client.force_login(self.world.users[user_key])
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        return response.content.decode()

    def url(self, key: str) -> str:
        return BY_KEY[key].project_url(self.a)

    def assert_one_row(self, page: str) -> None:
        """Una fila de pestañas y, como mucho, una segunda de subvistas."""
        self.assertLessEqual(page.count('class="pj-tabs"'), 1)
        self.assertLessEqual(page.count('class="pj-segments'), 1)
        for label in tab_labels(page):
            self.assertFalse(label.startswith(ACTION_WORDS), label)

    def test_schedule(self) -> None:
        page = self.get("admin", self.url("schedule"))
        self.assertEqual(tab_labels(page), SCHEDULE_TABS)
        self.assertEqual(current_tab(page), "Actividades")
        self.assertIn(f'<a class="button secondary" href="{self.url("import")}">Importar XML</a>',
                      actions(page))  # fmt: skip
        self.assert_one_row(page)
        self.assertEqual(current_tab(self.get("admin", self.url("gantt"))), "Gantt")
        page = self.get("admin", self.url("progress_curve"))
        self.assertEqual(current_tab(page), "Curva de avance")
        self.assert_one_row(page)
        self.assertEqual(current_tab(self.get("admin", self.url("history"))), "Historial")
        page = self.get("admin", self.url("import"))
        self.assertEqual(current_tab(page), "")
        self.assertIn('aria-current="page">Importar XML</a>', actions(page))
        # Importar XML pide administrar proyectos, como su vista.
        page = self.get("lector", self.url("schedule"))
        self.assertEqual(tab_labels(page), SCHEDULE_TABS)
        self.assertNotIn("Importar XML", page)
        self.assertEqual(self.client.get(self.url("import")).status_code, 403)

    def test_budget_and_matrix(self) -> None:
        page = self.get("admin", self.url("budgets"))
        self.assertEqual(tab_labels(page), ["Presupuestos", "Matriz de homologación"])
        self.assertEqual(current_tab(page), "Presupuestos")
        self.assertIn('<a class="button" href="#nuevo-presupuesto">Nuevo presupuesto</a>',
                      actions(page))  # fmt: skip
        page = self.get("admin", self.url("matrix"))
        self.assertEqual(current_tab(page), "Matriz de homologación")
        self.assertIn(">Descargar plantilla</a>", actions(page))
        self.assertIn(">Importar Excel</a>", actions(page))
        self.assertEqual(actions(page).count('class="button secondary"'), 2)
        segments = page.split('class="pj-segments', 1)[1].split("</nav>")[0]
        for label in ("Por ítem", "Por ubicación", "Historial"):
            self.assertIn(f">{label}</a>", segments)
        self.assertNotIn("Descargar plantilla", segments)
        self.assert_one_row(page)

    def test_cost_control_tabs_follow_each_view(self) -> None:
        page = self.get("admin", self.url("costs"))
        self.assertEqual(tab_labels(page), ["Valor ganado", "Costo real", "Cierres"])
        self.assertEqual(current_tab(page), "Costo real")
        new = f"/plataforma/proyectos/{self.a.pk}/costos/nuevo/"
        self.assertIn(f'<a class="button" href="{new}">Nuevo costo</a>', actions(page))
        self.assertIn(">Exportar a Excel</a>", actions(page))
        self.assert_one_row(page)
        self.assertEqual(current_tab(self.get("admin", self.url("control"))), "Valor ganado")
        self.assertEqual(current_tab(self.get("admin", self.url("closing"))), "Cierres")
        # Sin Presupuestos, Valor ganado no abre: tampoco es pestaña.
        page = self.get("una-obra-costos", self.url("costs"))
        self.assertEqual(tab_labels(page), ["Costo real", "Cierres"])
        self.assertEqual(self.client.get(self.url("control")).status_code, 404)

    def test_contracts_and_its_pending_tab(self) -> None:
        page = self.get("admin", self.url("contracts"))
        self.assertEqual(tab_labels(page), ["Contratos", "Por aprobar"])
        inbox = f"/plataforma/proyectos/{self.a.pk}/costos/por-aprobar/"
        self.assertIn(f'href="{inbox}">Por aprobar</a>', row(page))
        self.assertIn(">Nuevo contrato</a>", actions(page))
        self.assertIn('<a class="button" href="', actions(page))
        self.assertIn('class="button secondary"', actions(page))
        self.assert_one_row(page)
        # Quien no aprueba costos no ve «Por aprobar» (su página le da 403).
        page = self.get("costos-por-obra", self.url("contracts"))
        self.assertEqual(tab_labels(page), ["Contratos"])
        self.assertEqual(self.client.get(inbox).status_code, 403)

    def test_cashflow_is_a_single_view(self) -> None:
        page = self.get("admin", self.url("cashflow"))
        self.assertNotIn('class="module-tabs"', page)
        self.assertNotIn('class="pj-tabs"', page)


@skip_without_db
class PickerSlugTests(TestCase):
    """Las URL no cambian: los segmentos del elegidor de las herramientas que salieron del menú
    siguen abriendo la suya; el del módulo nuevo abre su primera pestaña que abre."""

    def setUp(self) -> None:
        self.world = World()

    def test_old_slugs_open_their_tool(self) -> None:
        world = self.world
        self.client.force_login(world.w.admin)
        self.client.get(HOME, {"proyecto": str(world.a.pk)})
        for slug, key in (
            ("cronograma", "schedule"), ("gantt", "gantt"), ("historial", "history"),
            ("curva-de-avance", "progress_curve"),
            ("importar-xml", "import"), ("presupuestos", "budgets"), ("matriz", "matrix"),
            ("control", "control"), ("costos", "costs"), ("cierres", "closing"),
            ("flujo-de-caja", "cashflow"), ("contratos", "contracts"),
        ):  # fmt: skip
            with self.subTest(slug=slug):
                response = self.client.get(f"/plataforma/elegir-obra/{slug}/")
                self.assertRedirects(
                    response, BY_KEY[key].project_url(world.a), fetch_redirect_response=False
                )

    def test_module_slug_opens_the_first_tab_that_opens(self) -> None:
        world = self.world
        url = "/plataforma/elegir-obra/control-de-costos/"
        self.client.force_login(world.w.admin)
        self.client.get(BY_KEY["budgets"].project_url(world.b))
        self.client.get(HOME, {"proyecto": "todos"})
        # Con «Todos», la última obra (ADR-0059), en su primera pestaña: Valor ganado.
        self.assertRedirects(
            self.client.get(url), BY_KEY["control"].project_url(world.b),
            fetch_redirect_response=False,
        )  # fmt: skip
        page = self.client.get(url, {"elegir": "1"})
        self.assertContains(page, "Elige una obra en la barra superior")
        self.assertContains(page, "Control de costos")
        # Sin Presupuestos, Costo real.
        self.client.force_login(world.users["una-obra-costos"])
        self.assertRedirects(
            self.client.get(url), BY_KEY["costs"].project_url(world.a),
            fetch_redirect_response=False,
        )  # fmt: skip
        self.client.force_login(world.users["agente"])
        self.assertEqual(self.client.get(url).status_code, 404)
