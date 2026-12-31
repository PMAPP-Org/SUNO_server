"""Menú lateral por áreas (ADR-0058) con cinco módulos de obra (ADR-0060).

General · Planificación · Costos · Operación · ⚙ Configuración. Planificación y Costos pintan
**módulos** (Cronograma; Presupuesto · Control de costos · Flujo de caja · Contratos): cada uno
agrupa herramientas (`Tool`) que son sus **pestañas**. La entrada de un módulo se pinta si alguna
de sus pestañas abre y lleva a la primera que abra. General y Operación pintan herramientas
sueltas, como antes: con un proyecto elegido en la barra (ADR-0056) abren la herramienta de ese
proyecto; con «Todos», su vista de la organización si existe o el **elegidor de obra**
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
    can_approve_costs,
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
    """Cronograma, Gantt, Curva de avance e Historial: `_ctx` y `get_visible_project`."""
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


def _cost_inbox(ctx: RequestContext, project: Project) -> bool:
    """Costos ▸ Por aprobar: lo anterior y `can_approve_costs` (`costs.views.inbox`)."""
    return _costs(ctx, project) and can_approve_costs(ctx, project)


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
    #: Clave de la entrada activa (`sidebar_active`) o de la pestaña de su módulo.
    key: str
    #: Nombre en el menú, la ficha y el elegidor.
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
    #: Nombre de la pestaña, si no es `label` (Cronograma ▸ Actividades).
    tab: str = ""

    @property
    def tab_label(self) -> str:
        return self.tab or self.label

    def project_url(self, project: Project) -> str:
        return reverse(self.project_route, args=[project.pk])

    def url_in(self, ctx: RequestContext, project: Project) -> str | None:
        """La URL en la obra si abre ahí (la misma firma que `Module.url_in`)."""
        return self.project_url(project) if self.opens_in(ctx, project) else None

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
         slug="cronograma", tab="Actividades"),
    Tool("gantt", "Gantt", "layers", PLANNING, "projects:gantt", _schedule, slug="gantt"),
    Tool("progress_curve", "Curva de avance", "activity", PLANNING, "projects:progress_curve",
         _schedule, slug="curva-de-avance"),
    Tool("history", "Historial", "record", PLANNING, "projects:history", _schedule,
         slug="historial"),
    Tool("import", "Importar XML", "folder", PLANNING, "projects:import", _import,
         slug="importar-xml"),
    Tool("budgets", "Presupuestos", "report", COSTS, "budgets:list", _budgets,
         slug="presupuestos"),
    Tool("matrix", "Matriz de homologación", "layers", COSTS, "matrix:items", _budgets,
         slug="matriz"),
    Tool("control", "Valor ganado", "activity", COSTS, "control:dashboard", _budgets,
         slug="control"),
    Tool("costs", "Costo real", "report", COSTS, "costs:list", _costs, slug="costos"),
    Tool("closing", "Cierres", "report", COSTS, "closing:list", _costs,
         org_route="closing_org:matrix", org_check=closing_org, slug="cierres"),
    Tool("cashflow", "Flujo de caja", "activity", COSTS, "cashflow:dashboard", _costs,
         slug="flujo-de-caja"),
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

#: Costos ▸ Por aprobar como pestaña de Contratos (ADR-0060, decisión 5). No es una entrada del
#: menú ni de la ficha: su página es una subvista de Costo real (Control de costos).
COST_INBOX = Tool("cost_inbox", "Por aprobar", "form", COSTS, "costs:inbox", _cost_inbox)


# --- Los módulos (ADR-0060) -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Module:
    """Una entrada de Planificación o Costos: herramientas que son pestañas de una sola fila."""

    key: str
    label: str
    icon: str
    area: str
    #: Segmento del elegidor de obra; si coincide con el de su primera pestaña, la reemplaza
    #: (la primera pestaña que abre es esa, porque las demás piden lo mismo o más).
    slug: str
    tabs: tuple[Tool, ...]
    #: Páginas del módulo que se abren con un botón, no con una pestaña (Importar XML).
    actions: tuple[Tool, ...] = ()

    def first_tab(self, ctx: RequestContext, project: Project) -> Tool | None:
        return next((tab for tab in self.tabs if tab.opens_in(ctx, project)), None)

    def opens_in(self, ctx: RequestContext, project: Project) -> bool:
        return self.first_tab(ctx, project) is not None

    def url_in(self, ctx: RequestContext, project: Project) -> str | None:
        """La primera pestaña que abre en la obra, o `None` si no abre ninguna."""
        tab = self.first_tab(ctx, project)
        return tab.project_url(project) if tab is not None else None

    def org_tab(self, ctx: RequestContext) -> Tool | None:
        """La primera pestaña con vista de la organización que abre (Cierres)."""
        return next((tab for tab in self.tabs if tab.opens_in_org(ctx)), None)


MODULES: tuple[Module, ...] = (
    Module("schedule", "Cronograma", "activity", PLANNING, "cronograma",
           (BY_KEY["schedule"], BY_KEY["gantt"], BY_KEY["progress_curve"], BY_KEY["history"]),
           actions=(BY_KEY["import"],)),
    Module("budgets", "Presupuesto", "report", COSTS, "presupuestos",
           (BY_KEY["budgets"], BY_KEY["matrix"])),
    Module("cost_control", "Control de costos", "activity", COSTS, "control-de-costos",
           (BY_KEY["control"], BY_KEY["costs"], BY_KEY["closing"])),
    Module("cashflow", "Flujo de caja", "activity", COSTS, "flujo-de-caja",
           (BY_KEY["cashflow"],)),
    Module("contracts", "Contratos", "form", COSTS, "contratos",
           (BY_KEY["contracts"], COST_INBOX)),
)  # fmt: skip

MODULES_BY_KEY: dict[str, Module] = {module.key: module for module in MODULES}
#: La herramienta → su módulo (la entrada activa de sus páginas). Por aprobar es de Costo real.
MODULE_OF: dict[str, Module] = {
    tool.key: module
    for module in MODULES
    for tool in (*module.tabs, *module.actions)
    if tool is not COST_INBOX
}
#: Lo que pinta el menú: los módulos en Planificación y Costos, las herramientas en el resto.
MENU: tuple[Tool | Module, ...] = (
    *(tool for tool in TOOLS if tool.key not in MODULE_OF),
    *MODULES,
)
#: El elegidor: las herramientas (los enlaces viejos siguen abriendo la suya) y los módulos.
BY_SLUG: dict[str, Tool | Module] = {
    **{tool.slug: tool for tool in TOOLS if tool.slug},
    **{module.slug: module for module in MODULES},
}


def menu_key(key: str) -> str:
    """La entrada del menú de una herramienta: su módulo si tiene, si no ella misma."""
    module = MODULE_OF.get(key)
    return module.key if module is not None else key


#: Parámetro del elegidor que pide el aviso aunque haya una última obra (ADR-0059).
PICK_ASK = "elegir"


def pick_url(target: Tool | Module, *, ask: bool = False) -> str:
    url = reverse("platform_pick_project", args=[target.slug])
    return f"{url}?{PICK_ASK}=1" if ask else url


def projects_for(
    ctx: RequestContext, choice: ProjectChoice, target: Tool | Module
) -> list[Project]:
    """Las obras de la barra donde la herramienta o el módulo abre (las que el elegidor
    nombra)."""
    return [project for project in choice.projects if target.opens_in(ctx, project)]


def only_project(choice: ProjectChoice) -> Project | None:
    """La obra elegible cuando es la única (⚑4: la barra la nombra pero `selected` es `None`)."""
    return choice.shown if choice.selected is None else None


def module_destination(ctx: RequestContext, choice: ProjectChoice, module: Module) -> str | None:
    """A dónde lleva la entrada de un módulo, o `None` si no se pinta (ADR-0060).

    - Con una obra elegida: la primera pestaña que abre en ella.
    - Si no: con una sola obra donde abre, su primera pestaña ahí; con varias, el elegidor del
      módulo (la obra elegida, la última usada o el aviso, ADR-0059).
    - Si no abre en ninguna obra: la vista de la organización de una pestaña, si abre (la
      matriz de Cierres para quien solo tiene esa). Así la entrada se pinta si y solo si alguno
      de sus destinos abre."""
    if choice.selected is not None:
        return module.url_in(ctx, choice.selected)
    found = projects_for(ctx, choice, module)
    if found:
        return module.url_in(ctx, found[0]) if len(found) == 1 else pick_url(module)
    org = module.org_tab(ctx)
    return org.org_url() if org is not None else None


def destination(ctx: RequestContext, choice: ProjectChoice, tool: Tool | Module) -> str | None:
    """A dónde lleva la entrada, o `None` si no se pinta (⚑3 del plan).

    Un módulo sigue `module_destination`. Una herramienta:

    - Con una obra elegida: la herramienta de esa obra si abre ahí; las de organización pura, su
      página de siempre (ya filtrada por la barra).
    - Con una sola obra elegible (la barra no filtra, ⚑4 de ADR-0056): la herramienta de esa
      obra si abre ahí, antes que su vista de la organización (Correspondencia, Cierres,
      Materiales); si no, lo de «Todos».
    - Con «Todos»: la vista de la organización si abre; si no, la única obra posible o el
      elegidor."""
    if isinstance(tool, Module):
        return module_destination(ctx, choice, tool)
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


#: Ruta resuelta → herramienta (la pestaña activa; `menu_key` da la entrada del menú). Por
#: espacio de nombres; los nombres sueltos, aparte.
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
    "progress_curve": "progress_curve",
    "history": "history",
    "import": "import",
    "import_xml": "history",
    "import_preview": "import",
}


def active_tool_key(request: HttpRequest) -> str:
    """La herramienta que se está viendo, por la ruta (⚑11): la pestaña activa de su módulo."""
    match = getattr(request, "resolver_match", None)
    if match is None:
        return ""
    namespace, name = match.namespace, match.url_name or ""
    if namespace == "projects":
        return _ACTIVE_IN_PROJECTS.get(name, "schedule")
    if not namespace and name == "platform_pick_project":
        target = BY_SLUG.get(str(match.kwargs.get("slug", "")))
        return target.key if target is not None else ""
    if not namespace and name == "platform_home":
        return "home"
    return _ACTIVE_BY_NAMESPACE.get(namespace, "")


def active_key(request: HttpRequest) -> str:
    """La entrada del menú que se está viendo: la de su módulo (la Matriz activa Presupuesto;
    Costos, Cierres y su matriz de la organización activan Control de costos)."""
    return menu_key(active_tool_key(request))


def build_menu(
    ctx: RequestContext, choice: ProjectChoice, navigation: dict[str, Any], *, route_active: str
) -> Menu:
    groups = []
    for area, label in AREAS:
        entries = []
        for tool in MENU:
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


# --- Las pestañas de cada módulo (ADR-0060) y la ficha (⚑6) ---------------------------------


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


def module_tabs(ctx: RequestContext, project: Project, module: Module) -> tuple[ProjectTab, ...]:
    """Las pestañas del módulo que abren en la obra para la persona, en orden (sin consultas)."""
    return tuple(
        ProjectTab(tab.key, tab.tab_label, tab.project_url(project))
        for tab in module.tabs
        if tab.opens_in(ctx, project)
    )


def project_areas(ctx: RequestContext, project: Project) -> tuple[ProjectArea, ...]:
    """Las herramientas de la obra que abren para la persona, por área (sin consultas): los
    accesos de la ficha."""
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
