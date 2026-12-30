"""Selector global de proyecto (navegación por proyecto, entrega 1, ADR-0056).

La barra superior de la plataforma ofrece «Todos los proyectos» o uno de los que la persona
puede elegir (`policies.selectable_project_ids`). La elección vive en la **sesión** y
`?proyecto=<uuid>` la cambia desde cualquier página, para que un enlace compartido abra el
proyecto correcto. Las páginas que viven dentro de un proyecto (`/plataforma/proyectos/<id>/…`)
la fijan a ese proyecto.

Reglas que no se negocian:

- La elección solo **reduce** lo que cada módulo ya ve con su propia regla de acceso; nunca
  amplía nada. Todas las consultas van por `scoped_qs`.
- Un valor que no es UUID, de otra organización o de un proyecto que la persona no puede
  elegir vuelve en silencio a «Todos» (sin 4xx, sin fugas). Lo mismo con un proyecto guardado
  en la sesión que la persona ya no puede ver.
- Con un solo proyecto elegible la barra lo muestra como texto, pero `selected` es `None`: los
  módulos quedan como hoy (⚑4 del plan). Solo el menú lo usa para abrir la herramienta de esa
  obra (ADR-0058, decisión 9).

`project_choice(request, ctx)` es el único camino: se resuelve una vez por request y lo
comparten el módulo que filtra y la barra que lo pinta (`context_processors.project_selector`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve, reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET

from suno.core.context import RequestContext, web_request_context
from suno.core.models import Project
from suno.core.policies import selectable_project_ids
from suno.core.scoping import scoped_qs

#: Clave de la sesión con el UUID del proyecto elegido. Sin clave = «Todos».
SESSION_KEY = "suno_project"
#: Clave de la sesión con la última obra elegida; sobrevive a «Todos» (ADR-0059).
LAST_KEY = "suno_last_project"
#: Parámetro de la URL que cambia la elección.
PARAM = "proyecto"
#: Valor del parámetro para volver a «Todos».
ALL = "todos"
#: Las páginas de un proyecto fijan la elección a ese proyecto (⚑6).
PROJECT_PATH = re.compile(r"^/plataforma/proyectos/(?P<project_id>[0-9a-fA-F-]{36})/")
#: Lo que sigue a `PROJECT_PATH` en las páginas de ⚙ Configuración del proyecto (ADR-0057).
SETTINGS_SEGMENT = "configuracion/"
#: Atributo de la request donde se memoriza la elección resuelta.
_REQUEST_ATTR = "_suno_project_choice"


@dataclass(frozen=True, slots=True)
class ProjectChoice:
    """Lo que la barra muestra y por qué filtran los módulos."""

    #: Los proyectos elegibles, por nombre.
    projects: tuple[Project, ...] = ()
    #: El que filtra los módulos; `None` = «Todos».
    selected: Project | None = None
    #: Con «Todos», la última obra elegida que sigue siendo elegible (ADR-0059): la que abre una
    #: herramienta que solo existe por obra. `None` con una obra elegida o con menos de dos.
    last: Project | None = None

    @property
    def many(self) -> bool:
        """¿Hay de dónde elegir? Con uno solo, la barra lo muestra como texto."""
        return len(self.projects) > 1

    @property
    def shown(self) -> Project | None:
        """El proyecto que la barra nombra: el elegido o, si hay uno solo, ese."""
        if self.selected is not None:
            return self.selected
        return self.projects[0] if len(self.projects) == 1 else None

    @property
    def selected_id(self) -> UUID | None:
        return self.selected.pk if self.selected is not None else None


EMPTY = ProjectChoice()


def _uuid(value: Any) -> UUID | None:
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _wanted(request: HttpRequest, eligible: dict[UUID, Project]) -> tuple[bool, UUID | None]:
    """(¿la request pide algo?, qué pide). La página de un proyecto elegible manda; después,
    `?proyecto=`. Un valor ilegible es una petición de «Todos»."""
    match = PROJECT_PATH.match(request.path_info or "")
    if match is not None:
        pinned = _uuid(match["project_id"])
        if pinned in eligible:
            return True, pinned
    if PARAM in request.GET:
        raw = request.GET.get(PARAM, "")
        return True, None if raw in ("", ALL) else _uuid(raw)
    return False, None


def _remember(request: HttpRequest, project: Project | None) -> None:
    session = getattr(request, "session", None)
    if session is None:
        return
    if project is None:
        if SESSION_KEY in session:
            del session[SESSION_KEY]
    else:
        if session.get(SESSION_KEY) != str(project.pk):
            session[SESSION_KEY] = str(project.pk)
        if session.get(LAST_KEY) != str(project.pk):
            session[LAST_KEY] = str(project.pk)


def _resolve(request: HttpRequest, ctx: RequestContext) -> ProjectChoice:
    ids = selectable_project_ids(ctx)
    if ids is not None and not ids:
        _remember(request, None)
        return EMPTY
    # Solo lo que la barra y los filtros usan: el calendario de la obra puede ser grande.
    projects = scoped_qs(ctx, Project).only("id", "org", "name").order_by("name")
    if ids is not None:
        projects = projects.filter(pk__in=ids)
    found = tuple(projects)
    eligible = {project.pk: project for project in found}
    asked, wanted = _wanted(request, eligible)
    if not asked:
        session = getattr(request, "session", None)
        wanted = _uuid(session.get(SESSION_KEY)) if session is not None else None
    if len(found) < 2:
        # ⚑4: con un solo proyecto no se filtra ni se guarda nada (la barra lo nombra igual).
        _remember(request, None)
        return ProjectChoice(projects=found)
    project = eligible.get(wanted) if wanted is not None else None
    _remember(request, project)
    last = None
    if project is None:
        session = getattr(request, "session", None)
        last = eligible.get(_uuid(session.get(LAST_KEY))) if session is not None else None
    return ProjectChoice(projects=found, selected=project, last=last)


def project_choice(request: HttpRequest, ctx: RequestContext) -> ProjectChoice:
    """La elección de esta request (una sola resolución por request)."""
    cached = getattr(request, _REQUEST_ATTR, None)
    if isinstance(cached, ProjectChoice):
        return cached
    choice = _resolve(request, ctx)
    setattr(request, _REQUEST_ATTR, choice)
    return choice


def selected_project(request: HttpRequest, ctx: RequestContext) -> Project | None:
    """El proyecto por el que filtra el módulo, o `None` para «Todos»."""
    return project_choice(request, ctx).selected


def page_project_filter(
    request: HttpRequest, ctx: RequestContext, raw: str, *, follow: bool = True
) -> Project | None:
    """Hallazgo 9 de la entrega 1 (ADR-0058 ⚑9): el filtro de proyecto propio de una página
    (`?project=` de Equipos, `?obra=` de los pendientes) y la barra nunca se contradicen.

    Devuelve la obra por la que filtra la página. Vacío (o «todos») es «Todos»; una obra que
    se puede elegir en la barra, esa obra; y con `follow` las dos **mueven la barra**. Un valor
    ilegible, de otra organización o que no se puede elegir **se ignora**: la página filtra por
    la obra de la barra, que no cambia. `follow=False` (p. ej. una exportación) no toca la
    barra. Con una sola obra la barra no filtra ni guarda nada (⚑4)."""
    choice = project_choice(request, ctx)
    if raw in ("", ALL):
        project = None
    else:
        wanted = _uuid(raw)
        project = next((found for found in choice.projects if found.pk == wanted), None)
        if project is None:
            return choice.selected
    if follow and choice.many:
        _remember(request, project)
        setattr(request, _REQUEST_ATTR, replace(choice, selected=project, last=None))
    return project


def current_choice(request: HttpRequest) -> ProjectChoice:
    """La elección para quien no tiene a mano el contexto (la barra, la ruta del selector)."""
    cached = getattr(request, _REQUEST_ATTR, None)
    if isinstance(cached, ProjectChoice):
        return cached
    user = getattr(request, "user", None)
    org_id = getattr(user, "org_id", None)
    if user is None or not user.is_authenticated or org_id is None:
        return EMPTY
    ctx = web_request_context(request)
    return project_choice(request, ctx)


def _back(request: HttpRequest, choice: ProjectChoice) -> str:
    """A dónde volver: solo rutas locales de la plataforma. Desde la página de un proyecto se va
    al cronograma del elegido (sus subrutas son de la obra anterior) o a la lista con «Todos»."""
    back = request.GET.get("volver", "")
    safe = (
        url_has_allowed_host_and_scheme(
            back, allowed_hosts={request.get_host()}, require_https=request.is_secure()
        )
        # Ni barras invertidas (los navegadores las leen como `/`) ni caracteres de control o
        # espacios: un salto de línea en la cabecera `Location` sería un 500.
        and "\\" not in back
        and not any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in back)
    )
    if not safe or not back.startswith("/plataforma/"):
        return reverse("platform_home")
    matched = PROJECT_PATH.match(back)
    if matched:
        # ⚙ Configuración (ADR-0057): se queda en la configuración, del elegido o la portada.
        if back[matched.end() :].startswith(SETTINGS_SEGMENT):
            if choice.selected is not None:
                return reverse("settings:project", args=[choice.selected.pk])
            return reverse("settings:home")
        return _same_tool(request, back, choice)
    return back


def _same_tool(request: HttpRequest, back: str, choice: ProjectChoice) -> str:
    """Desde una página de obra (ADR-0058 ⚑7): la misma herramienta en la obra elegida si abre
    ahí; si no, su ficha (o Inicio si la obra no se ve en Proyectos). Con una sola obra
    elegible, la herramienta de esa obra si abre ahí, como el menú. Con «Todos», la vista de la
    organización de la herramienta si abre; si no, su aviso de elegir obra en la barra (sin saltar
    a la última obra, ADR-0059) si abre en alguna, y si no, la lista de proyectos."""
    # Import diferido: `core.menu` usa `ProjectChoice` de este módulo.
    from suno.core.menu import only_project, pick_url, projects_for, tool_for_route, visible

    try:
        match = resolve(urlsplit(back).path)
    except Resolver404:
        match = None
    tool = tool_for_route(match.namespace, match.url_name or "") if match is not None else None
    ctx = web_request_context(request)
    selected = choice.selected
    if selected is not None:
        if tool is not None and tool.opens_in(ctx, selected):
            return tool.project_url(selected)
        if visible(ctx, selected):
            return reverse("projects:overview", args=[selected.pk])
        return reverse("platform_home")
    only = only_project(choice)
    if tool is not None and only is not None and tool.opens_in(ctx, only):
        return tool.project_url(only)
    if tool is not None and tool.opens_in_org(ctx):
        return tool.org_url()
    if tool is not None and projects_for(ctx, choice, tool):
        # Quien pasa a «Todos» desde la obra no vuelve a ella: el aviso de elegir en la barra.
        return pick_url(tool, ask=True)
    return reverse("projects:list")


@login_required(login_url="platform_login")
@require_GET
def select_project(request: HttpRequest) -> HttpResponse:
    """Destino del formulario del selector (`GET`, funciona sin JS)."""
    return redirect(_back(request, current_choice(request)))
