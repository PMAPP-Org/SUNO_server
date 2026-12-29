"""Correspondencia C4a, spec 4 y 6.7: el contador del menú lateral."""

from __future__ import annotations

import logging
import unittest
import unittest.mock as mock
from datetime import date

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.authn.tests.factories import make_user
from suno.core.context import RequestContext
from suno.core.menu import build_menu
from suno.core.models import Role
from suno.core.navigation import platform_navigation
from suno.core.project_scope import ProjectChoice
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PAGE = "/plataforma/configuracion/correspondencia/tipos/"  # ADR-0057


def urgent(ctx: RequestContext) -> int | None:
    """La insignia de la entrada Correspondencia del menú (ADR-0058), con «Todos»; `None` si la
    entrada no se pinta."""
    menu = build_menu(ctx, ProjectChoice(), platform_navigation(ctx), route_active="")
    entries = [entry for group in menu.groups for entry in group.entries]
    return next((entry.count for entry in entries if entry.key == "correspondence"), None)


@skip_without_db
class CounterTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def queries(self, ctx: RequestContext) -> tuple[object, list[str]]:
        """El contador y sus consultas, sin los puntos de guardado (en la prueba ya hay una
        transacción; en producción no)."""
        with CaptureQueriesContext(connection) as captured:
            found = urgent(ctx)
        sql = [q["sql"] for q in captured.captured_queries]
        # Solo las del contador: el menú hace otras (p. ej. la de superusuario de #222).
        return found, [s for s in sql if "SAVEPOINT" not in s and '"communication"' in s]

    def test_counts_what_is_urgent_in_one_query(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin)
        comm(w, TODAY, assignee=w.admin)
        comm(w, date(2026, 3, 24), assignee=w.admin)  # pronto: no suma
        comm(w, TODAY)  # sin responsable: no suma
        comm(w, date(2026, 2, 8), assignee=w.admin)  # antigua: no suma
        comm(w, date(2026, 3, 19), direction="OUT", assignee=w.admin)  # nos deben: no suma
        comm(w, date(2026, 3, 17), assignee=w.contributor)  # escalada
        found, sql = self.queries(w.ctx())
        self.assertEqual((found, len(sql)), (3, 1))
        found, sql = self.queries(w.ctx(w.contributor))
        self.assertEqual((found, len(sql)), (1, 1))
        self.assertEqual(self.queries(w.ctx(w.viewer))[0], 0)

    def test_no_query_without_the_section(self) -> None:
        outsider = make_user(self.w.org, username="sin-seccion", role=Role.VIEWER)
        self.assertEqual(self.queries(self.w.ctx(outsider)), (None, []))

    def page(self, count: int) -> str:
        self.client.force_login(self.w.admin)
        with mock.patch("suno.core.menu.urgent_count", return_value=count):
            return self.client.get(PAGE).content.decode()

    def test_the_badge(self) -> None:
        self.assertNotIn("nav-count", self.page(0))
        page = self.page(1)
        self.assertIn('<span class="nav-count" aria-hidden="true">1</span>', page)
        self.assertIn(", 1 pendiente urgente</span>", page)
        self.assertIn(", 3 pendientes urgentes</span>", self.page(3))
        self.assertIn('aria-hidden="true">99</span>', self.page(99))
        self.assertIn('aria-hidden="true">99+</span>', self.page(100))

    def test_a_failure_does_not_break_the_page(self) -> None:
        """La falla es de la BD: el punto de guardado deja usable la conexión (⚑D9)."""

        def broken(*_args: object) -> int:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 / 0")
            return 0

        self.client.force_login(self.w.admin)
        with (
            mock.patch("suno.core.menu.urgent_count", side_effect=broken),
            self.assertLogs("suno.core.menu", logging.ERROR),
        ):
            page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "nav-count")
