"""⚙ Configuración en dos niveles (navegación por proyecto, entrega 2, ADR-0057).

Qué pestañas ve cada persona. Cada pestaña es la página de siempre en su ruta nueva, y aquí se
repite **la misma cadena de comprobaciones de su vista**, con las mismas funciones de
`core/policies.py`. Una pestaña se pinta solo si la persona puede **cambiar algo** en ella (⚑9,
decisión del usuario del 2026-12-29): quien solo lee los Tipos de comunicación o el factor
prestacional no ve la pestaña ni, si no tiene otra, la entrada «⚙ Configuración»; la URL directa
le sigue abriendo la página en solo lectura, como siempre. Si no se pinta y la persona tampoco
lee, la URL directa da el mismo 403/404 de antes. Esta capa nunca amplía ni quita un acceso:
solo decide qué enlaces se pintan.

- Del proyecto: General (`matrix.views.levels`) y Correspondencia
  (`correspondence.views.settings_page`).
- De la organización: General (`core.organization_views.settings_page`), Usuarios y accesos
  (enlace a `access_control:matrix`, ⚑5), Mano de obra (`labor.registry_views.factor_list`) y
  Correspondencia (tipos, cuentas, reglas y seguimiento de `correspondence_org`).
"""

from __future__ import annotations

from dataclasses import dataclass

from django.urls import reverse

from suno.core.access import AccessScope, Capability, Section, role_has_capability
from suno.core.context import RequestContext
from suno.core.models import Project
from suno.core.policies import (
    can_manage_budgets,
    can_manage_correspondence_directory,
    can_manage_correspondence_followup,
    can_manage_correspondence_terms,
    can_manage_labor_registry,
    can_manage_mail_ingest,
    can_manage_organization,
    can_read_correspondence,
    can_read_correspondence_directory,
    can_read_labor_registry,
    can_view_budgets,
)
from suno.core.scoping import is_superuser
from suno.projects.access import visible_projects

PROJECT = "project"
ORGANIZATION = "org"


@dataclass(frozen=True, slots=True)
class Tab:
    key: str
    label: str
    url: str
    #: Una línea para la portada: qué se cambia ahí.
    hint: str = ""


# --- Del proyecto ---------------------------------------------------------------------------


def _project_pages(ctx: RequestContext) -> bool:
    """`projects.views._ctx`: toda página bajo un proyecto pide ser miembro con Proyectos."""
    return ctx.is_member and ctx.has_section_access(Section.PROJECTS)


def can_open_levels(ctx: RequestContext, project: Project) -> bool:
    """`matrix.views.levels` sobre un proyecto que la persona ya ve: `_ctx`,
    `get_matrix_project` (Presupuestos) y `require_manage`."""
    return (
        project.org_id == ctx.org_id
        and _project_pages(ctx)
        and ctx.has_section_access(Section.BUDGETS)
        and can_view_budgets(ctx, ctx.org_id)
        and can_manage_budgets(ctx, ctx.org_id)
    )


def can_open_project_correspondence(ctx: RequestContext, project: Project) -> bool:
    """`correspondence.views.settings_page` sobre un proyecto que la persona ya ve: `_ctx`,
    `get_correspondence_project` y `can_manage_correspondence_terms`."""
    return (
        project.org_id == ctx.org_id
        and _project_pages(ctx)
        and ctx.has_section_access(Section.CORRESPONDENCE)
        and can_read_correspondence(ctx, project)
        and can_manage_correspondence_terms(ctx, project)
    )


def _project_tabs(ctx: RequestContext, project: Project) -> list[Tab]:
    tabs = []
    if can_open_levels(ctx, project):
        tabs.append(
            Tab(
                "general",
                "General",
                reverse("matrix:levels", args=[project.pk]),
                "Datos de la obra y niveles de ubicación de la matriz.",
            )
        )
    if can_open_project_correspondence(ctx, project):
        tabs.append(
            Tab(
                "correspondence",
                "Correspondencia",
                reverse("correspondence:settings", args=[project.pk]),
                "Prefijo del radicado, responsable por defecto y plazos de la obra.",
            )
        )
    return tabs


def project_tabs(ctx: RequestContext, project: Project) -> list[Tab]:
    """Las pestañas del proyecto. Comprueba que la persona lo vea (`get_visible_project`): un
    proyecto ajeno o de otra organización no tiene ninguna."""
    if not _project_pages(ctx) or not visible_projects(ctx).filter(pk=project.pk).exists():
        return []
    return _project_tabs(ctx, project)


def _may_open_levels(ctx: RequestContext) -> bool:
    """`can_open_levels` sin el proyecto: todo lo que mira es de la organización."""
    return (
        _project_pages(ctx)
        and ctx.has_section_access(Section.BUDGETS)
        and can_view_budgets(ctx, ctx.org_id)
        and can_manage_budgets(ctx, ctx.org_id)
    )


def _may_open_project_correspondence(ctx: RequestContext) -> bool:
    """¿Puede `can_open_project_correspondence` ser cierta en **algún** proyecto? Con roles por
    proyecto (ADR-0047) se miran todos los roles que ejerce (`effective_roles`), no solo el de la
    sección: basta uno que lea y fije plazos."""
    access = ctx.access_for(Section.CORRESPONDENCE)
    return (
        _project_pages(ctx)
        and access is not None
        and any(
            role_has_capability(access.section, role, Capability.READ)
            and role_has_capability(access.section, role, Capability.SCHEDULE)
            for role in access.effective_roles
        )
    )


def project_denial(ctx: RequestContext, project: Project) -> int:
    """El código de la entrada de un proyecto visible sin pestañas (⚑4): 404 si las dos
    pestañas darían 404 (sin la sección Presupuestos para ver, ni Correspondencia que lea ese
    proyecto); si no, 403, como la pestaña que sí se abre hasta el permiso."""
    levels_found = ctx.has_section_access(Section.BUDGETS) and can_view_budgets(ctx, ctx.org_id)
    correspondence_found = ctx.has_section_access(
        Section.CORRESPONDENCE
    ) and can_read_correspondence(ctx, project)
    return 403 if levels_found or correspondence_found else 404


def settings_projects(ctx: RequestContext) -> tuple[Project, ...]:
    """Los proyectos donde la persona tiene alguna pestaña, por nombre (para elegir uno).
    Sin consultas si ninguna pestaña de proyecto es posible; memorizado en el contexto (que la
    web memoriza por request)."""
    if not _may_open_levels(ctx) and not _may_open_project_correspondence(ctx):
        return ()

    def load() -> tuple[Project, ...]:
        found = visible_projects(ctx).only("id", "org", "name").order_by("name")
        return tuple(project for project in found if _project_tabs(ctx, project))

    return ctx.resolve_entity("settings_projects", load)


# --- De la organización ---------------------------------------------------------------------


def can_open_access_page(ctx: RequestContext) -> bool:
    """La entrada «Usuarios y accesos» del menú: quien administra algún proyecto. Un acceso
    sin proyectos no abre nada."""
    access = ctx.access_for(Section.USERS_ACCESS)
    return (
        access is not None
        and ctx.is_member
        and (access.scope == AccessScope.ORGANIZATION or bool(access.project_ids))
    ) or is_superuser(ctx)


def correspondence_tabs(ctx: RequestContext) -> list[Tab]:
    """Subpestañas de Correspondencia: todas pasan por `org_views._ctx` (404 sin un rol de la
    sección) y después por la política de cada página. Tipos se lee con cualquier rol, pero solo
    se pinta para quien los gestiona (`_type_form`, ⚑9)."""
    if not can_read_correspondence_directory(ctx, ctx.org_id):
        return []
    tabs = []
    if can_manage_correspondence_directory(ctx, ctx.org_id):
        tabs.append(Tab("types", "Tipos de comunicación", reverse("correspondence_org:types")))
    if can_manage_mail_ingest(ctx, ctx.org_id):
        tabs.append(Tab("accounts", "Cuentas de correo", reverse("correspondence_org:accounts")))
        tabs.append(Tab("rules", "Reglas", reverse("correspondence_org:rules")))
    if can_manage_correspondence_followup(ctx, ctx.org_id):
        tabs.append(Tab("followup", "Seguimiento", reverse("correspondence_org:followup_settings")))
    return tabs


def org_tabs(ctx: RequestContext, *, access_page: bool | None = None) -> list[Tab]:
    """Las pestañas de la organización. Sin consultas salvo la del superusuario (como el
    menú); `access_page` la ahorra si quien llama ya la tiene."""
    tabs = []
    if can_manage_organization(ctx, ctx.org_id):
        tabs.append(Tab("general", "General", reverse("organization:settings"), "Días de pago."))
    if can_open_access_page(ctx) if access_page is None else access_page:
        tabs.append(
            Tab(
                "access",
                "Usuarios y accesos",
                reverse("access_control:matrix"),
                "Quién entra y qué puede hacer en cada sección y proyecto.",
            )
        )
    # `registry_ctx` para ver y `registry_manager` para registrar o corregir el factor (⚑9).
    if can_read_labor_registry(ctx, ctx.org_id) and can_manage_labor_registry(ctx, ctx.org_id):
        tabs.append(
            Tab(
                "labor",
                "Mano de obra",
                reverse("labor_registry:factors"),
                "Factor prestacional sobre el jornal.",
            )
        )
    correspondence = correspondence_tabs(ctx)
    if correspondence:
        tabs.append(
            Tab(
                "correspondence",
                "Correspondencia",
                correspondence[0].url,
                ", ".join(tab.label for tab in correspondence) + ".",
            )
        )
    return tabs


def has_settings(ctx: RequestContext, *, access_page: bool | None = None) -> bool:
    """¿Va la entrada «⚙ Configuración» en el menú? Primero la organización (sin consultas);
    solo si no hay nada, si existe algún proyecto con pestaña."""
    if not ctx.is_member:
        return False
    return bool(org_tabs(ctx, access_page=access_page)) or bool(settings_projects(ctx))
