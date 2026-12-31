"""«Por atender» y la campana (ADR-0063, D4 nivel 3).

Cada contador cuenta lo mismo que su módulo, se oculta en cero y se calcula solo donde abre la
página a la que enlaza (otra organización nunca suma; sin acceso al módulo o a la obra, ni número
ni enlace). La Ficha muestra los de su obra, la campana lleva a la página de todas las obras, y el
número de consultas no depende de cuántas obras sean.
"""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from suno.authn.tests.factories import make_user
from suno.closing.queries import project_months
from suno.closing.tests.factories import mark_closed
from suno.contracts.queries import tab_alerts
from suno.contracts.tests.factories import (
    ContractWorld,
    contract_world,
    field_quantity,
    make_contract,
)
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.attention import COUNTERS, attention, total
from suno.core.models import Contract, ContractStatus, CostStatus, Project, Role
from suno.core.notices import LEVELS
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.correspondence.tests.factories import TODAY, corr_world, grant_correspondence
from suno.correspondence.tests.followup_factories import comm
from suno.costs.catalog import load_catalog
from suno.costs.inbox import pending_count
from suno.costs.tests.factories import entry, grant_costs

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PAGE = "/plataforma/por-atender/"
#: Hoy es el viernes 20/03/2026: el último mes terminado es febrero.
PAST = date(2026, 3, 19)


def keys(found: Any, project: Project) -> dict[str, int]:
    """Los contadores de la obra: {clave: número} (vacío si la obra no tiene nada)."""
    for group in found:
        if group.project.pk == project.pk:
            return {item.key: item.count for item in group.items}
    return {}


def contract_in(cw: ContractWorld, project: Project, number: str, **values: Any) -> Contract:
    """Un contrato (con sus líneas) en otra obra de la organización."""
    contract = make_contract(cw, number=number, **values)
    Contract.objects.filter(pk=contract.pk).update(project=project)
    contract.refresh_from_db()
    return contract


class Today(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)


class OrderTests(SimpleTestCase):
    def test_counters_go_from_most_to_least_serious(self) -> None:
        levels = [counter.level for counter in COUNTERS]
        self.assertEqual(levels, sorted(levels, key=LEVELS.index))


@skip_without_db
class CostCounterTests(Today):
    """Contratos vencidos, validado sin pagar, costos por aprobar y cierres pendientes."""

    def setUp(self) -> None:
        super().setUp()
        self.cw = cw = contract_world()
        self.world = world = cw.world
        self.a = world.project
        self.b = Project.objects.create(org=world.org, name="Obra Beta", created_by=world.admin)
        # A: uno vencido, uno vigente, uno vencido pero liquidado (no cuenta).
        make_contract(cw, number="SC-001", ends_on=PAST)
        make_contract(cw, number="SC-002")
        make_contract(cw, number="SC-003", ends_on=PAST, status=ContractStatus.SETTLED)
        # B: dos vencidos.
        contract_in(cw, self.b, "SC-101", ends_on=PAST)
        contract_in(cw, self.b, "SC-102", ends_on=PAST)
        # Validado sin pagar en A: 3 m3 de 2.1 (tarea uid 5) sin acta; lo cubren las líneas 2.1
        # de SC-001 y SC-002 (los dos aprobados): dos avisos, como en la pestaña.
        field_quantity(cw, 5, "2.1", "3", date(2026, 3, 10))
        # Por aprobar en A: un borrador de la supervisión (la administración lo decide).
        entry(world, created_by=world.supervisor)
        # Cierres: actividad aprobada desde enero; febrero (el último mes terminado) sigue abierto.
        entry(world, status=CostStatus.APPROVED, day=date(2026, 1, 10))

    def projects(self) -> list[Project]:
        return [self.a, self.b]

    def test_each_counter_counts_what_its_module_shows(self) -> None:
        world, a = self.world, self.a
        ctx = world.ctx()
        found = attention(ctx, self.projects())
        alerts = tab_alerts(ctx, a, load_catalog(ctx, a))
        last_month = project_months(ctx, a)[0]  # el más reciente primero: febrero
        self.assertEqual(
            keys(found, a),
            {
                "overdue": sum(1 for alert in alerts if alert.kind == "overdue"),
                "unpaid": sum(1 for alert in alerts if alert.kind == "unpaid"),
                "closing": 0 if last_month.closed else 1,
                "cost_inbox": pending_count(ctx, a),
            },
        )
        self.assertEqual(keys(found, a), {"overdue": 1, "unpaid": 2, "closing": 1, "cost_inbox": 1})
        # B: solo los dos vencidos (lo validado de A no cruza a la obra B).
        self.assertEqual(keys(found, self.b), {"overdue": 2})
        self.assertEqual(total(found), 7)

    def closing(self) -> int | None:
        return keys(attention(self.world.ctx(), self.projects()), self.a).get("closing")

    def test_closing_counts_only_the_last_finished_month(self) -> None:
        # Varios meses viejos abiertos (desde octubre de 2025): cuenta 1, no 5.
        entry(self.world, status=CostStatus.APPROVED, day=date(2025, 10, 10))
        self.assertEqual(self.closing(), 1)
        # Cerrar un mes viejo no cambia nada: febrero sigue abierto.
        mark_closed(self.world, date(2026, 1, 1))
        self.assertEqual(self.closing(), 1)

    def test_last_month_closed_with_older_open_is_nothing_pending(self) -> None:
        entry(self.world, status=CostStatus.APPROVED, day=date(2025, 10, 10))
        mark_closed(self.world, date(2026, 2, 1))
        self.assertIsNone(self.closing())

    def test_without_activity_until_last_month_nothing_pending(self) -> None:
        # B no tiene actividad: aunque su último mes no esté cerrado, no hay nada que cerrar.
        found = attention(self.world.ctx(), self.projects())
        self.assertNotIn("closing", keys(found, self.b))

    def test_nobody_decides_their_own_drafts(self) -> None:
        found = attention(self.world.ctx(self.world.supervisor), self.projects())
        self.assertNotIn("cost_inbox", keys(found, self.a))

    def test_reading_costs_without_approving_hides_only_the_inbox(self) -> None:
        found = attention(self.world.ctx(self.cw.contributor), self.projects())
        self.assertEqual(set(keys(found, self.a)), {"overdue", "unpaid", "closing"})

    def test_costs_limited_to_one_project(self) -> None:
        world = self.world
        narrow = make_user(world.org, username="costos-a", role=Role.VIEWER)
        grant_costs(
            world, narrow, SectionRole.REVIEWER, scope=AccessScope.PROJECTS, projects=[self.a]
        )
        found = attention(world.ctx(narrow), self.projects())
        self.assertIn("overdue", keys(found, self.a))
        self.assertEqual(keys(found, self.b), {})

    def test_without_costs_nothing(self) -> None:
        viewer = make_user(self.world.org, username="solo-proyectos", role=Role.VIEWER)
        self.assertEqual(attention(self.world.ctx(viewer), self.projects()), [])

    def test_another_organization_never_counts(self) -> None:
        other = contract_world("Ajena")
        make_contract(other, number="SC-900", ends_on=PAST)
        # Aunque alguien pase una obra ajena, `scoped_qs` no la cuenta.
        found = attention(self.world.ctx(), [*self.projects(), other.project])
        self.assertEqual(keys(found, other.project), {})
        self.assertEqual(total(found), 7)

    def test_fixed_query_count_whatever_the_number_of_projects(self) -> None:
        ctx = self.world.ctx()
        with CaptureQueriesContext(connection) as one:
            attention(ctx, [self.a])
        more = [self.a, self.b]
        for n in range(3):
            project = Project.objects.create(
                org=self.world.org, name=f"Obra {n}", created_by=self.world.admin
            )
            contract_in(self.cw, project, f"SC-2{n}", ends_on=PAST)
            more.append(project)
        with CaptureQueriesContext(connection) as many:
            found = attention(ctx, more)
        self.assertEqual(len(found), 5)
        self.assertEqual(len(one.captured_queries), len(many.captured_queries))
        # Con todos los permisos: 1 vencidos + 2 urgentes + 4 sin pagar + 5 cierres + 8 por
        # aprobar (ADR-0063).
        self.assertEqual(len(many.captured_queries), 20)


@skip_without_db
class CostPagesTests(Today):
    """La Ficha y la página de la campana, con enlaces solo a lo que abre."""

    def setUp(self) -> None:
        super().setUp()
        self.cw = cw = contract_world()
        self.world = world = cw.world
        self.a = world.project
        self.b = Project.objects.create(org=world.org, name="Obra Beta", created_by=world.admin)
        make_contract(cw, number="SC-001", ends_on=PAST)
        contract_in(cw, self.b, "SC-101", ends_on=PAST)
        entry(world, created_by=world.supervisor)

    def test_ficha_shows_the_project_counters_with_links(self) -> None:
        self.client.force_login(self.world.admin)
        page = self.client.get(reverse("projects:overview", args=[self.a.pk])).content.decode()
        self.assertIn('<h2 id="pj-attention">Por atender</h2>', page)
        contracts = reverse("contracts:list", args=[self.a.pk])
        inbox = reverse("costs:inbox", args=[self.a.pk])
        self.assertIn(f'href="{contracts}">Contratos vencidos</a> <strong>1</strong>', page)
        self.assertIn(f'href="{inbox}">Costos por aprobar</a> <strong>1</strong>', page)
        # Arriba: antes del avance.
        self.assertLess(page.index("pj-attention"), page.index("pj-progress"))

    def test_ficha_says_nothing_pending(self) -> None:
        self.client.force_login(self.world.admin)
        quiet = Project.objects.create(
            org=self.world.org, name="Obra Quieta", created_by=self.world.admin
        )
        page = self.client.get(reverse("projects:overview", args=[quiet.pk])).content.decode()
        self.assertIn("Nada pendiente.", page)
        self.assertNotIn("data-attention=", page)

    def test_ficha_hides_the_section_without_any_counter(self) -> None:
        viewer = make_user(self.world.org, username="solo-proyectos", role=Role.VIEWER)
        self.client.force_login(viewer)
        response = self.client.get(reverse("projects:overview", args=[self.a.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "data-attention-panel")

    def test_page_groups_by_project(self) -> None:
        self.client.force_login(self.world.admin)
        page = self.client.get(PAGE).content.decode()
        self.assertIn("3 pendientes en tus obras.", page)
        beta = page.index(f'id="pa-{self.b.pk}">Obra Beta</h2>')
        alpha = page.index(f'id="pa-{self.a.pk}">{self.a.name}</h2>')
        # Por nombre, como la barra: «Obra Beta» antes de «Obra Constructora».
        self.assertLess(beta, alpha)
        self.assertIn(reverse("contracts:list", args=[self.b.pk]), page[beta:alpha])
        self.assertNotIn(reverse("costs:inbox", args=[self.b.pk]), page)

    def test_page_only_what_the_person_opens(self) -> None:
        world = self.world
        narrow = make_user(world.org, username="costos-a", role=Role.VIEWER)
        grant_costs(
            world, narrow, SectionRole.VIEWER, scope=AccessScope.PROJECTS, projects=[self.a]
        )
        self.client.force_login(narrow)
        page = self.client.get(PAGE).content.decode()
        self.assertIn(reverse("contracts:list", args=[self.a.pk]), page)
        self.assertNotIn(reverse("costs:inbox", args=[self.a.pk]), page)
        self.assertNotIn(f'id="pa-{self.b.pk}"', page)
        self.assertNotIn(str(self.b.pk), page.split("<main", 1)[1].split("</main>")[0])

    def test_page_empty(self) -> None:
        viewer = make_user(self.world.org, username="solo-proyectos", role=Role.VIEWER)
        self.client.force_login(viewer)
        response = self.client.get(PAGE)
        self.assertContains(response, "Nada pendiente.")

    def test_page_same_queries_with_more_projects(self) -> None:
        self.client.force_login(self.world.admin)
        self.client.get(PAGE)
        with CaptureQueriesContext(connection) as before:
            self.client.get(PAGE)
        for n in range(3):
            project = Project.objects.create(
                org=self.world.org, name=f"Obra {n}", created_by=self.world.admin
            )
            contract_in(self.cw, project, f"SC-2{n}", ends_on=PAST)
        with CaptureQueriesContext(connection) as after:
            self.client.get(PAGE)
        self.assertEqual(len(before.captured_queries), len(after.captured_queries))

    def test_bell_in_every_topbar_links_to_the_page(self) -> None:
        self.client.force_login(self.world.admin)
        bell = f'<a class="topbar-bell" href="{PAGE}" aria-label="Por atender" title="Por atender">'
        for url in (
            "/plataforma/",
            reverse("projects:overview", args=[self.a.pk]),
            reverse("contracts:list", args=[self.a.pk]),
            reverse("equipment:list"),
            reverse("settings:home"),
        ):
            with self.subTest(url=url):
                self.assertContains(self.client.get(url), bell)
        self.assertNotContains(self.client.get("/plataforma/"), 'aria-label="Notificaciones"')
        current = self.client.get(PAGE).content.decode()
        self.assertRegex(current, r'class="topbar-bell"[^>]*aria-current="page"')

    def test_page_needs_a_member(self) -> None:
        self.assertEqual(self.client.get(PAGE).status_code, 302)
        self.client.force_login(self.world.admin)
        self.assertEqual(self.client.post(PAGE).status_code, 405)


@skip_without_db
class CorrespondenceCounterTests(Today):
    def setUp(self) -> None:
        super().setUp()
        self.w = w = corr_world()
        self.a, self.b = w.project, w.other_project
        comm(w, PAST, assignee=w.admin)
        comm(w, TODAY, assignee=w.admin, project=self.b)
        comm(w, TODAY, assignee=w.admin, project=self.b)

    def test_counts_the_menu_badge_by_project(self) -> None:
        found = attention(self.w.ctx(), [self.a, self.b])
        self.assertEqual(keys(found, self.a), {"urgent_mail": 1})
        self.assertEqual(keys(found, self.b), {"urgent_mail": 2})

    def test_only_correspondence_means_only_that_counter(self) -> None:
        w = self.w
        manager = make_user(w.org, username="gestor-a", role=Role.VIEWER)
        grant_correspondence(
            w, manager, SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=[self.a]
        )
        comm(w, TODAY, assignee=manager)
        comm(w, TODAY, assignee=manager, project=self.b)  # no la lee: no suma
        found = attention(w.ctx(manager), [self.a, self.b])
        self.assertEqual(keys(found, self.a), {"urgent_mail": 1})
        self.assertEqual(keys(found, self.b), {})
        self.client.force_login(manager)
        page = self.client.get(PAGE).content.decode()
        self.assertIn(reverse("correspondence:list", args=[self.a.pk]), page)
        self.assertNotIn("contratos/", page.split("<main", 1)[1])

    def test_without_the_section_nothing(self) -> None:
        w = self.w
        reader = make_user(w.org, username="sin-correspondencia", role=Role.VIEWER)
        set_section_grant(
            w.ctx(), user_id=reader.pk, section=Section.PROJECTS, role=SectionRole.VIEWER,
            scope=AccessScope.ORGANIZATION,
        )  # fmt: skip
        self.assertEqual(attention(w.ctx(reader), [self.a, self.b]), [])

    def test_ficha_shows_urgent_mail(self) -> None:
        self.client.force_login(self.w.admin)
        page = self.client.get(reverse("projects:overview", args=[self.b.pk])).content.decode()
        link = reverse("correspondence:list", args=[self.b.pk])
        self.assertIn(
            f'data-attention="urgent_mail"><a href="{link}">Correspondencia urgente</a> '
            "<strong>2</strong>",
            page,
        )
