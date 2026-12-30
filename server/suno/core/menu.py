"""Menú lateral por áreas (navegación por proyecto, entrega 3, ADR-0058).

General · Planificación · Costos · Operación · ⚙ Configuración. Las herramientas de obra son
entradas de primer nivel: con un proyecto elegido en la barra (ADR-0056) abren la herramienta de
ese proyecto; con «Todos», su vista de la organización si existe o el **elegidor de obra**
(`/plataforma/elegir-obra/<herramienta>/`), y directo a la obra si hay una sola posible. Con una
sola obra elegible (la barra la nombra sin filtrar, ⚑4 de ADR-0056) la herramienta abre la de esa
obra aunque tenga vista de la organización (decisión del usuario del 2026-12-29).

Como `core/settings_nav.py` (ADR-0057), cada herramienta repite **la misma cadena de
comprobaciones de la vista que abre**, con las funciones de `core/policies.py` y la visibilidad
de proyectos de `projects.access.visible_projects` (ADR-0047). Si la entrada se ve, la vista deja
entrar; si no, la URL directa da el mismo 403/404 de siempre. Esta capa nunca amplía un acceso.

Todo es puro sobre el contexto: las obras salen de la elección de la barra (`project_choice`,
memorizada en la request), que contiene a todas las que la persona ve en Proyectos
(`selectable_project_ids` incluye esa sección). El menú no consulta nada más que la insignia de
Correspondencia.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.db import transaction
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext, web_request_context
from suno.core.models import Project
from suno.core.navigation import platform_navigation
from suno.core.policies import (
    can_manage_projects,
    can_read_basemaps,
    can_read_correspondence,
    can_read_correspondence_directory,
    can_read_costs,
    can_read_labor,
    can_read_material_catalog,
    can_view_budgets,
)
from suno.core.project_scope import ProjectChoice, project_choice
from suno.correspondence.followup_queries import urgent_count

logger = logging.getLogger(__name__)

GENERAL = "general"
PLANNING = "planning"
COSTS = "costs"
OPERATION = "operation"

#: Las áreas, en el orden del menú.
AREAS: tuple[tuple[str, str], ...] = (
    (GENERAL, "General"),
    (PLANNING, "Planificación"),
    (COSTS, "Costos"),
    (OPERATION, "Operación"),
)

ProjectCheck = Callable[[RequestContext, Project], bool]
OrgCheck = Callable[[RequestContext], bool]


# --- Las comprobaciones de cada vista -------------------------------------------------------


def project_pages(ctx: RequestContext) -> bool:
    """`projects.views._ctx`: toda página bajo `/plataforma/proyectos/` pide ser miembro con la
    sección Proyectos."""
    return ctx.is_member and ctx.has_section_access(Section.PROJECTS)


def visible(ctx: RequestContext, project: Project) -> bool:
    """`projects.access.get_visible_project` sin consulta: de la organización y cubierto por el
    acceso a Proyectos."""
    access = ctx.access_for(Section.PROJECTS)
    return (
        project.org_id == ctx.org_id
        and access is not None
        and (access.scope == AccessScope.ORGANIZATION or project.pk in access.project_ids)
    )


def _schedule(ctx: RequestContext, project: Project) -> bool:
    """Cronograma, Gantt e Historial: `_ctx` y `get_visible_project`."""
    return project_pages(ctx) and visible(ctx, project)


def _import(ctx: RequestContext, project: Project) -> bool:
    """Importar XML: lo anterior y `_require_manage` (`can_manage_projects`)."""
    return _schedule(ctx, project) and can_manage_projects(ctx, ctx.org_id)


def _budgets(ctx: RequestContext, project: Project) -> bool:
    """Presupuestos, Matriz y Control: `_ctx` y `get_budget_project` (sección Presupuestos y
    `can_view_budgets` antes de mirar el proyecto)."""
    return (
        project_pages(ctx)
        and ctx.has_section_access(Section.BUDGETS)
        and can_view_budgets(ctx, ctx.org_id)
        and visible(ctx, project)
    )


def _costs(ctx: RequestContext, project: Project) -> bool:
    """Costos, Flujo de caja, Cierres, Contratos y Materiales: `_ctx` y `get_costs_project`."""
    return (
        project_pages(ctx)
        and ctx.has_section_access(Section.COSTS)
        and visible(ctx, project)
        and can_read_costs(ctx, project)
    )


def _labor(ctx: RequestContext, project: Project) -> bool:
    """Tareo: `_ctx` y `get_labor_project`."""
    return (
        project_pages(ctx)
        and ctx.has_section_access(Section.LABOR)
        and visible(ctx, project)
        and can_read_labor(ctx, project)
    )


def _correspondence(ctx: RequestContext, project: Project) -> bool:
    """Correspondencia de la obra: `_ctx` y `get_correspondence_project`."""
    return (
        project_pages(ctx)
        and ctx.has_section_access(Section.CORRESPONDENCE)
        and visible(ctx, project)
        and can_read_correspondence(ctx, project)
    )


def closing_org(ctx: RequestContext) -> bool:
    """`closing.org_views._org_ctx`: `_ctx` y la sección Costos."""
    return project_pages(ctx) and ctx.has_section_access(Section.COSTS)


def _section(section: Any) -> OrgCheck:
    def check(ctx: RequestContext) -> bool:
        return ctx.has_section_access(section)

    return check


def _org(policy: Callable[[RequestContext, Any], bool]) -> OrgCheck:
    def check(ctx: RequestContext) -> bool:
        return policy(ctx, ctx.org_id)

    return check


def _member(ctx: RequestContext) -> bool:
    return ctx.is_member


# --- El inventario --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tool:
    #: Clave de la entrada activa (`sidebar_active`) y de la pestaña del encabezado del proyecto.
    key: str
    label: str
    icon: str
    area: str
    #: Nombre de la ruta de la obra (recibe el id del proyecto), si la herramienta es de obra.
    project_route: str = ""
    project_check: ProjectCheck | None = None
    #: Nombre de la ruta de la organización (sin argumentos), si existe.
    org_route: str = ""
    org_check: OrgCheck | None = None
    #: Lo que sigue a la ruta de la organización (un ancla).
    org_suffix: str = ""
    #: Segmento del elegidor de obra (`/plataforma/elegir-obra/<slug>/`).
    slug: str = ""

    def project_url(self, project: Project) -> str:
        return reverse(self.project_route, args=[project.pk])

    def org_url(self) -> str:
        return reverse(self.org_route) + self.org_suffix

    def opens_in(self, ctx: RequestContext, project: Project) -> bool:
        return self.project_check is not None and self.project_check(ctx, project)

    def opens_in_org(self, ctx: RequestContext) -> bool:
        return self.org_check is not None and self.org_check(ctx)


TOOLS: tuple[Tool, ...] = (
    Tool("home", "Inicio", "home", GENERAL, org_route="platform_home", org_check=_member),
    Tool("projects", "Proyectos", "folder", GENERAL, org_route="projects:list",
         org_check=project_pages),
    Tool("map", "Mapa y capas", "map", GENERAL, org_route="maps:home",
         org_check=_org(can_read_basemaps)),
    Tool("schedule", "Cronograma", "activity", PLANNING, "projects:schedule", _schedule,
         slug="cronograma"),
    Tool("gantt", "Gantt", "layers", PLANNING, "projects:gantt", _schedule, slug="gantt"),
    Tool("history", "Historial", "record", PLANNING, "projects:history", _schedule,
         slug="historial"),
    Tool("import", "Importar XML", "folder", PLANNING, "projects:import", _import,
         slug="importar-xml"),
    Tool("budgets", "Presupuestos", "report", COSTS, "budgets:list", _budgets,
         slug="presupuestos"),
    Tool("matrix", "Matriz de homologación", "layers", COSTS, "matrix:items", _budgets,
         slug="matriz"),
    Tool("control", "Control (valor ganado)", "activity", COSTS, "control:dashboard", _budgets,
         slug="control"),
    Tool("costs", "Costos", "report", COSTS, "costs:list", _costs, slug="costos"),
    Tool("cashflow", "Flujo de caja", "activity", COSTS, "cashflow:dashboard", _costs,
         slug="flujo-de-caja"),
    Tool("closing", "Cierres", "report", COSTS, "closing:list", _costs,
         org_route="closing_org:matrix", org_check=closing_org, slug="cierres"),
    Tool("contracts", "Contratos", "form", COSTS, "contracts:list", _costs, slug="contratos"),
    Tool("records", "Registros", "record", OPERATION, org_route="platform_home",
         org_check=_section(Section.FIELD_RECORDS), org_suffix="#actividad"),
    Tool("correspondence", "Correspondencia", "mail", OPERATION, "correspondence:list",
         _correspondence, org_route="correspondence_org:followup",
         org_check=_org(can_read_correspondence_directory), slug="correspondencia"),
    # Con «Todos», el elegidor como las demás de obra (ADR-0058, revisión): Trabajadores se
    # enlaza desde la subnavegación de Mano de obra (`labor/_nav.html`).
    Tool("labor", "Tareo", "team", OPERATION, "labor:timesheets", _labor, slug="tareo"),
    Tool("equipment", "Equipos", "equipment", OPERATION, org_route="equipment:list",
         org_check=_section(Section.EQUIPMENT)),
    Tool("inventory", "Inventario", "inventory", OPERATION, org_route="inventory:dashboard",
         org_check=_section(Section.INVENTORY)),
    Tool("materials", "Materiales", "layers", OPERATION, "materials:inventory", _costs,
         org_route="materials_catalog:list", org_check=_org(can_read_material_catalog),
         slug="materiales"),
)  # fmt: skip

BY_KEY: dict[str, Tool] = {tool.key: tool for tool in TOOLS}
BY_SLUG: dict[str, Tool] = {tool.slug: tool for tool in TOOLS if tool.slug}


#: Parámetro del elegidor que pide el aviso aunque haya una última obra (ADR-0059).
PICK_ASK = "elegir"


def pick_url(tool: Tool, *, ask: bool = False) -> str:
    url = reverse("platform_pick_project", args=[tool.slug])
    return f"{url}?{PICK_ASK}=1" if ask else url


def projects_for(ctx: RequestContext, choice: ProjectChoice, tool: Tool) -> list[Project]:
    """Las obras de la barra donde la herramienta abre (las únicas que el elegidor nombra)."""
    if tool.project_check is None:
        return []
    return [project for project in choice.projects if tool.opens_in(ctx, project)]


def only_project(choice: ProjectChoice) -> Project | None:
    """La obra elegible cuando es la única (⚑4: la barra la nombra pero `selected` es `None`)."""
    return choice.shown if choice.selected is None else None


def destination(ctx: RequestContext, choice: ProjectChoice, tool: Tool) -> str | None:
    """A dónde lleva la entrada, o `None` si no se pinta (⚑3 del plan).

    - Con una obra elegida: la herramienta de esa obra si abre ahí; las de organización pura, su
      página de siempre (ya filtrada por la barra).
    - Con una sola obra elegible (la barra no filtra, ⚑4 de ADR-0056): la herramienta de esa
      obra si abre ahí, antes que su vista de la organización (Correspondencia, Cierres,
      Materiales); si no, lo de «Todos».
    - Con «Todos»: la vista de la organización si abre; si no, la única obra posible o el
      elegidor."""
    selected = choice.selected
    if selected is not None and tool.project_check is not None:
        return tool.project_url(selected) if tool.opens_in(ctx, selected) else None
    only = only_project(choice)
    if only is not None and tool.opens_in(ctx, only):
        return tool.project_url(only)
    if tool.opens_in_org(ctx):
        return tool.org_url()
    if tool.project_check is None:
        return None
    found = projects_for(ctx, choice, tool)
    if not found:
        return None
    return tool.project_url(found[0]) if len(found) == 1 else pick_url(tool)


# --- La insignia de Correspondencia ---------------------------------------------------------


def correspondence_urgent(ctx: RequestContext, project: Project | None) -> int | None:
    """Pendientes urgentes de correspondencia (C4a, spec 4), de la obra elegida o de todas las
    que la persona lee (⚑8). Si falla, el menú sale sin número; el punto de guardado evita que
    un error de la BD deje abortada la transacción de quien pinta la página (⚑D9)."""
    try:
        with transaction.atomic():
            return urgent_count(
                ctx, timezone.localdate(), project_id=project.pk if project is not None else None
            )
    except Exception:
        logger.exception("No se pudo contar lo urgente de correspondencia para el menú.")
        return None


# --- El menú --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Entry:
    key: str
    label: str
    icon: str
    url: str
    #: Pendientes urgentes (solo Correspondencia).
    count: int | None = None


@dataclass(frozen=True, slots=True)
class Group:
    key: str
    label: str
    entries: tuple[Entry, ...]


@dataclass(frozen=True, slots=True)
class Menu:
    groups: tuple[Group, ...]
    #: ⚙ Configuración (ADR-0057).
    settings: bool
    #: Entradas deshabilitadas de siempre (Reportes, Formularios).
    reports: bool
    forms: bool
    #: Clave activa según la ruta resuelta (⚑11); `sidebar_active` explícito manda.
    route_active: str


#: Ruta resuelta → entrada activa. Por espacio de nombres; los nombres sueltos, aparte.
_ACTIVE_BY_NAMESPACE = {
    "budgets": "budgets",
    "matrix": "matrix",
    "control": "control",
    "costs": "costs",
    "cashflow": "cashflow",
    "closing": "closing",
    "closing_org": "closing",
    "contracts": "contracts",
    "materials": "materials",
    "materials_catalog": "materials",
    "labor": "labor",
    "labor_registry": "labor",
    "correspondence": "correspondence",
    "correspondence_org": "correspondence",
    "equipment": "equipment",
    "inventory": "inventory",
    "maps": "map",
}
_ACTIVE_IN_PROJECTS = {
    "list": "projects",
    "overview": "projects",
    "gantt": "gantt",
    "history": "history",
    "import": "import",
    "import_xml": "history",
    "import_preview": "import",
}


def active_key(request: HttpRequest) -> str:
    """La entrada del módulo que se está viendo, por la ruta (⚑11)."""
    match = getattr(request, "resolver_match", None)
    if match is None:
        return ""
    namespace, name = match.namespace, match.url_name or ""
    if namespace == "projects":
        return _ACTIVE_IN_PROJECTS.get(name, "schedule")
    if not namespace and name == "platform_pick_project":
        tool = BY_SLUG.get(str(match.kwargs.get("slug", "")))
        return tool.key if tool is not None else ""
    if not namespace and name == "platform_home":
        return "home"
    return _ACTIVE_BY_NAMESPACE.get(namespace, "")


def build_menu(
    ctx: RequestContext, choice: ProjectChoice, navigation: dict[str, Any], *, route_active: str
) -> Menu:
    groups = []
    for area, label in AREAS:
        entries = []
        for tool in TOOLS:
            if tool.area != area:
                continue
            url = destination(ctx, choice, tool)
            if url is None:
                continue
            count = (
                correspondence_urgent(ctx, choice.selected)
                if tool.key == "correspondence"
                else None
            )
            entries.append(Entry(tool.key, tool.label, tool.icon, url, count))
        if entries:
            groups.append(Group(area, label, tuple(entries)))
    return Menu(
        groups=tuple(groups),
        settings=bool(navigation.get("SETTINGS")),
        reports=bool(navigation.get(str(Section.REPORTS))),
        forms=bool(navigation.get(str(Section.FORMS))),
        route_active=route_active,
    )


# --- La subnavegación del proyecto (⚑5) y la ficha (⚑6) -------------------------------------


@dataclass(frozen=True, slots=True)
class ProjectTab:
    key: str
    label: str
    url: str


@dataclass(frozen=True, slots=True)
class ProjectArea:
    key: str
    label: str
    tabs: tuple[ProjectTab, ...]

    @property
    def keys(self) -> tuple[str, ...]:
        return tuple(tab.key for tab in self.tabs)


def project_areas(ctx: RequestContext, project: Project) -> tuple[ProjectArea, ...]:
    """Las herramientas de la obra que abren para la persona, por área (sin consultas)."""
    found = []
    for area, label in AREAS:
        tabs = tuple(
            ProjectTab(tool.key, tool.label, tool.project_url(project))
            for tool in TOOLS
            if tool.area == area and tool.opens_in(ctx, project)
        )
        if tabs:
            found.append(ProjectArea(area, label, tabs))
    return tuple(found)


def tool_for_route(namespace: str, url_name: str) -> Tool | None:
    """La herramienta de obra de una ruta resuelta bajo `/plataforma/proyectos/<id>/` (⚑7)."""
    if namespace == "projects":
        key = _ACTIVE_IN_PROJECTS.get(url_name, "schedule")
    else:
        key = _ACTIVE_BY_NAMESPACE.get(namespace, "")
    tool = BY_KEY.get(key)
    return tool if tool is not None and tool.project_check is not None else None


EMPTY_MENU = Menu(groups=(), settings=False, reports=False, forms=False, route_active="")


def sidebar_menu_for(request: HttpRequest) -> Menu:
    """El menú de esta request (el context processor `sidebar_menu`): la elección de la barra y
    el contexto ya memorizados, y las banderas de `platform_navigation` (también memorizadas)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or getattr(user, "org_id", None) is None:
        return EMPTY_MENU
    ctx = web_request_context(request)
    if not ctx.is_member:
        return EMPTY_MENU
    choice = project_choice(request, ctx)
    return build_menu(ctx, choice, platform_navigation(ctx), route_active=active_key(request))
