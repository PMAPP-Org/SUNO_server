"""Funciones de política **puras** sobre un `RequestContext` (ADR-013).

Este es el único módulo del backend donde se decide "quién puede hacer qué".
Toda función es pura: recibe el contexto y el recurso, **no hace I/O** y
devuelve `bool` (`can_*`) o lanza el error HTTP correspondiente (`check_*`).
El estilo se conserva de `permissions_utils.py` de QFieldCloud —reconocido
como patrón sólido en doc 07 (C-12)—; lo que se corrige es cómo se invoca y
qué comprueba:

- **H-07 / RD-07** — allí cada `can_*` consultaba la BD, y llamarlas dentro
  del loop de deltas producía N+1. Aquí no hay ninguna consulta: los roles
  llegan ya resueltos en `ctx` (`suno.core.context`), así que autorizar
  200 operaciones cuesta exactamente lo mismo que autorizar una.
- **H-16 / RD-11** — allí `can_read_members` hacía `return True` sin
  comprobar membresía, y cualquier usuario autenticado podía enumerar los
  miembros de cualquier organización. Aquí **todas** las políticas pasan por
  `user_has_organization_roles`, que exige coincidencia de organización *y*
  un rol explícito. No existe ninguna ruta que devuelva `True` sin ambas
  comprobaciones, y el test `NoRoleGrantsNothingTests` lo verifica sobre el
  módulo entero, no política a política.

**Regla de mantenimiento (ADR-013)**: cualquier PR que toque este archivo
requiere revisión explícita, y las políticas se **extienden**, nunca se
puentean. Si una política necesitara un dato que no está ni en `ctx` ni en el
recurso, el sitio de resolverlo es la construcción del contexto (una query,
antes del bucle — RD-07/RD-16), nunca el cuerpo de la función.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Protocol
from uuid import UUID

from ninja.errors import HttpError

from suno.core.access import (
    PROJECT_SCOPED_SECTIONS,
    AccessScope,
    Capability,
    Section,
    role_has_capability,
)
from suno.core.context import RequestContext, RoleValue
from suno.core.models import Role

__all__ = [
    "ADMIN_ROLES",
    "BUDGET_READ_ROLES",
    "DEVICE_OWNER_ROLES",
    "MEMBER_ROLES",
    "PROJECT_READ_ALL_ROLES",
    "SUPERVISION_ROLES",
    "WRITE_RECORD_ROLES",
    "AssignableResource",
    "PolicyDenied",
    "can_approve_costs",
    "can_approve_labor",
    "can_create_labor",
    "can_delete_labor",
    "can_export_labor",
    "can_export_labor_registry",
    "can_add_correspondence_contacts",
    "can_close_correspondence",
    "can_create_correspondence",
    "can_export_correspondence",
    "can_link_correspondence",
    "can_manage_correspondence_directory",
    "can_manage_correspondence_terms",
    "can_read_correspondence",
    "can_read_correspondence_directory",
    "can_discard_mail",
    "can_discard_unassigned_mail",
    "can_manage_mail_ingest",
    "can_read_unassigned_mail",
    "can_update_correspondence",
    "can_void_correspondence",
    "can_extend_correspondence",
    "can_manage_correspondence_followup",
    "can_reassign_correspondence",
    "can_see_escalated_correspondence",
    "can_see_unassigned_correspondence",
    "can_take_correspondence",
    "can_create_deliverable",
    "can_manage_deliverables",
    "can_reschedule_deliverable",
    "can_update_deliverable",
    "check_add_correspondence_contacts",
    "check_close_correspondence",
    "check_create_correspondence",
    "check_export_correspondence",
    "check_link_correspondence",
    "check_manage_correspondence_directory",
    "check_manage_correspondence_terms",
    "check_read_correspondence",
    "check_read_correspondence_directory",
    "check_discard_mail",
    "check_discard_unassigned_mail",
    "check_manage_mail_ingest",
    "check_read_unassigned_mail",
    "check_update_correspondence",
    "check_void_correspondence",
    "check_extend_correspondence",
    "check_manage_correspondence_followup",
    "check_reassign_correspondence",
    "check_see_escalated_correspondence",
    "check_see_unassigned_correspondence",
    "check_take_correspondence",
    "check_create_deliverable",
    "check_manage_deliverables",
    "check_reschedule_deliverable",
    "check_update_deliverable",
    "selectable_project_ids",
    "can_manage_labor_registry",
    "can_read_labor",
    "can_read_labor_registry",
    "can_reject_labor",
    "can_reverse_labor",
    "can_update_labor",
    "can_assign_task_responsibles",
    "can_assign_work",
    "can_close_period",
    "can_create_costs",
    "can_delete_cost",
    "can_export_budgets",
    "can_export_closing",
    "can_export_costs",
    "can_export_schedule",
    "can_export_records",
    "can_import_costs",
    "can_manage_basemaps",
    "can_manage_budgets",
    "can_manage_material_catalog",
    "can_manage_organization",
    "can_manage_device",
    "can_manage_personal_data",
    "can_manage_projects",
    "can_modify_record",
    "can_publish_form_template",
    "can_read_basemaps",
    "can_read_closing",
    "can_read_costs",
    "can_read_material_catalog",
    "can_read_field_tasks",
    "can_read_job_output",
    "can_read_members",
    "can_read_record",
    "can_record_consent",
    "can_reject_costs",
    "can_reopen_period",
    "can_reverse_costs",
    "can_review_record",
    "can_update_cost",
    "can_upload_attachment",
    "can_view_budgets",
    "can_write_record",
    "check_approve_costs",
    "check_approve_labor",
    "check_create_labor",
    "check_delete_labor",
    "check_export_labor",
    "check_export_labor_registry",
    "check_manage_labor_registry",
    "check_read_labor",
    "check_read_labor_registry",
    "check_reject_labor",
    "check_reverse_labor",
    "check_update_labor",
    "check_assign_task_responsibles",
    "check_assign_work",
    "check_close_period",
    "check_create_costs",
    "check_delete_cost",
    "check_export_budgets",
    "check_export_closing",
    "check_export_costs",
    "check_export_schedule",
    "check_export_records",
    "check_import_costs",
    "check_manage_basemaps",
    "check_manage_budgets",
    "check_manage_material_catalog",
    "check_manage_organization",
    "check_manage_device",
    "check_manage_personal_data",
    "check_manage_projects",
    "check_modify_record",
    "check_publish_form_template",
    "check_read_basemaps",
    "check_read_closing",
    "check_read_costs",
    "check_read_material_catalog",
    "check_read_field_tasks",
    "check_read_job_output",
    "check_read_members",
    "check_read_record",
    "check_record_consent",
    "check_reject_costs",
    "check_reopen_period",
    "check_reverse_costs",
    "check_review_record",
    "check_update_cost",
    "check_upload_attachment",
    "check_view_budgets",
    "check_write_record",
    "user_has_organization_roles",
    "user_has_section_capability",
]

# --- Conjuntos de roles -----------------------------------------------------
# Listas explícitas y nombradas, no comparaciones sueltas repartidas por el
# código: es lo que hace auditable de un vistazo "quién puede qué" (C-12).

#: Cualquier membresía. Ser miembro ya es una comprobación (nunca `True` a secas).
MEMBER_ROLES: frozenset[RoleValue] = frozenset(Role.values)

#: Administración de la organización.
ADMIN_ROLES: frozenset[RoleValue] = frozenset({Role.OWNER, Role.ADMIN})

#: Quien captura o corrige trabajo de campo. `VIEWER` queda fuera por definición.
WRITE_RECORD_ROLES: frozenset[RoleValue] = frozenset(
    {Role.OWNER, Role.ADMIN, Role.SUPERVISOR, Role.FIELD_AGENT}
)

#: Quien puede tener un dispositivo propio que administrar.
DEVICE_OWNER_ROLES: frozenset[RoleValue] = WRITE_RECORD_ROLES

#: Back-office (Paso 24): quien supervisa el trabajo de campo — lo valida o
#: rechaza y lo exporta. `FIELD_AGENT` y `VIEWER` quedan fuera.
SUPERVISION_ROLES: frozenset[RoleValue] = frozenset({Role.OWNER, Role.ADMIN, Role.SUPERVISOR})

#: Cronograma de proyectos (costos, etapa 1): quién ve **todos** los proyectos
#: de la organización. Un `FIELD_AGENT` solo ve aquellos donde es responsable
#: de alguna tarea (`projects.access.visible_projects`).
PROJECT_READ_ALL_ROLES: frozenset[RoleValue] = frozenset(
    {Role.OWNER, Role.ADMIN, Role.SUPERVISOR, Role.VIEWER}
)

#: Presupuestos (costos, pieza 3): quién los ve y exporta. El `FIELD_AGENT` no:
#: los valores del contrato no son información de campo.
BUDGET_READ_ROLES: frozenset[RoleValue] = frozenset(
    {Role.OWNER, Role.ADMIN, Role.SUPERVISOR, Role.VIEWER}
)

# --- Códigos de error del contrato (`components.schemas.ErrorCode`) ---------
CODE_FORBIDDEN = "forbidden"
CODE_NOT_FOUND = "not_found"


class OrgScopedResource(Protocol):
    """Lo mínimo que una política necesita de un recurso: a qué org pertenece.

    Tipar así (y no como `Record`) mantiene la pureza visible: una política no
    puede navegar relaciones —lo que dispararía una query perezosa dentro de
    un bucle, que es justo el bug H-07— porque no declara tener acceso a ellas.
    """

    org_id: UUID


class DeviceLike(OrgScopedResource, Protocol):
    owner_id: UUID


class AuthoredResource(OrgScopedResource, Protocol):
    """Un recurso con autor (`created_by_id`), ya resuelto: sin navegar relaciones."""

    created_by_id: UUID


class ProjectResource(OrgScopedResource, Protocol):
    """Un proyecto ya resuelto: su `id` decide el alcance por proyectos."""

    id: UUID


class CostEntryResource(OrgScopedResource, Protocol):
    """Un movimiento del libro de costos ya resuelto (sin navegar relaciones)."""

    project_id: UUID
    created_by_id: UUID


class PayrollResource(OrgScopedResource, Protocol):
    """Una nómina importada ya resuelta: quién la importó."""

    imported_by_id: UUID


class AssignableResource(OrgScopedResource, Protocol):
    """Una comunicación con su responsable **efectivo** ya resuelto (correspondencia C4a):
    `None` si no tiene o si el que tiene perdió el acceso."""

    project_id: UUID
    assignee_id: UUID | None


class PolicyDenied(HttpError):
    """Denegación de política, con el `code` estable del contrato.

    `HttpError` es la excepción que Django Ninja traduce a respuesta; `code`
    es el campo `code` del cuerpo de error uniforme (doc 08 §6). El manejador
    que renderiza ese cuerpo se instala con la capa de API (Paso 7): aquí solo
    se transporta el dato para que no haya que reconstruirlo después.
    """

    def __init__(self, status_code: int, code: str, message: str) -> None:
        self.code = code
        super().__init__(status_code, message)


# --- Primitiva --------------------------------------------------------------


def user_has_organization_roles(
    ctx: RequestContext,
    org_id: UUID,
    roles: Iterable[RoleValue],
) -> bool:
    """`True` si el usuario del contexto es miembro de `org_id` con algún rol de `roles`.

    Es la primitiva que doc 07 recomienda para cerrar H-16
    ("`return user_has_organization_roles(user, org, [...])`"), y la única
    puerta por la que pasan todas las políticas de este módulo. Comprueba las
    dos cosas que hay que comprobar: **la organización** (aislamiento entre
    tenants, RD-11) y **el rol** (autorización).
    """
    return ctx.org_id == org_id and ctx.has_any_role(roles)


def user_has_section_capability(
    ctx: RequestContext,
    org_id: UUID,
    section: Any,
    capability: Capability,
    *,
    project_id: UUID | None = None,
) -> bool:
    """Primitiva RBAC: organización, sección, capacidad y alcance."""

    return ctx.org_id == org_id and ctx.has_capability(section, capability, project_id)


def _denial(ctx: RequestContext, resource_org_id: UUID) -> PolicyDenied:
    """Elige entre `404` y `403` (RD-11).

    Si el recurso es de otra organización —o el solicitante ni siquiera es
    miembro de la suya— se responde **404**: un `403` confirmaría que el
    recurso existe, que es la fuga de información que el propio hallazgo H-16
    describe (enumeración de estructura ajena). El `403` se reserva para el
    caso en que no hay nada que ocultar: miembro de la organización correcta
    al que le falta el rol.
    """
    if resource_org_id != ctx.org_id or not ctx.is_member:
        return PolicyDenied(404, CODE_NOT_FOUND, "Resource not found.")
    return PolicyDenied(403, CODE_FORBIDDEN, "Insufficient role for this operation.")


# --- Políticas --------------------------------------------------------------


def can_read_record(ctx: RequestContext, record: OrgScopedResource) -> bool:
    """Leer un registro: cualquier miembro de su organización.

    En fase 1 no se estrecha a "solo los registros propios": el pull de sync
    entrega a cada dispositivo el conjunto de datos de su organización
    (ADR-003) y `VIEWER` existe precisamente para consultar. Si un cliente
    exigiera visibilidad por equipo, se **extiende** esta función con el dato
    correspondiente ya resuelto en el `ctx` (ADR-013: extender, nunca
    puentear), no se añade un filtro suelto en la vista.
    """
    return user_has_section_capability(ctx, record.org_id, Section.FIELD_RECORDS, Capability.READ)


def can_write_record(ctx: RequestContext, record: OrgScopedResource) -> bool:
    """Crear o modificar un registro: todo rol salvo `VIEWER`.

    **Alcance deliberado**: esto responde solo "¿este actor está autorizado?".
    No responde "¿esta escritura es válida?" — el CAS optimista
    (`version`/`base_version`), los tombstones y la idempotencia por `op_uuid`
    son del protocolo de sync (ADR-003, Paso 8) y se comprueban en la
    transacción de escritura. Mezclar ambas cosas aquí rompería la pureza de
    la función (necesitaría leer la fila actual) y devolvería `403` donde el
    contrato exige `409 conflict`.

    Sirve igual para un alta: basta con pasar la instancia candidata sin
    guardar, porque lo único que se lee es su `org_id`.
    """
    return user_has_section_capability(ctx, record.org_id, Section.FIELD_RECORDS, Capability.CREATE)


def can_modify_record(ctx: RequestContext, record: AuthoredResource) -> bool:
    """Editar o borrar un registro **ya existente**: su autor o supervisión.

    `can_write_record` responde "¿puede escribir registros en esta organización?";
    esto, además, "¿esta en concreto?". Un agente de campo no cambia ni borra
    el trabajo de otro agente, ni siquiera por la API (ISO 27001 A.5.15,
    mínimo privilegio; antes la app lo impedía solo en pantalla). Supervisión
    y administración sí, porque corregir es parte de revisar.
    """
    if user_has_section_capability(ctx, record.org_id, Section.FIELD_RECORDS, Capability.REVIEW):
        return True
    return record.created_by_id == ctx.user_id and user_has_section_capability(
        ctx, record.org_id, Section.FIELD_RECORDS, Capability.UPDATE
    )


def can_read_members(ctx: RequestContext, org_id: UUID) -> bool:
    """Listar los miembros de una organización. **Corrección directa de H-16.**

    El original (`permissions_utils.py:668–675`) era::

        def can_read_members(user, organization) -> bool:
            if not organization.is_organization:
                return False
            return True  # ← sin verificar si user es miembro

    Aquí se exige membresía explícita: un usuario sin membresías, o miembro de
    otra organización, obtiene `False`. Cualquier rol vale —conocer a los
    compañeros de la propia organización es parte de operar en ella—, pero
    **ser miembro no se presupone: se comprueba**.
    """
    return user_has_organization_roles(ctx, org_id, MEMBER_ROLES)


def can_publish_form_template(ctx: RequestContext, template: OrgScopedResource) -> bool:
    """Publicar una versión de plantilla de formulario (Paso 20, ADR-012).

    Solo administración (`OWNER`/`ADMIN`), y no `SUPERVISOR`: una plantilla
    define **qué datos se capturan y con qué validaciones** para toda la
    organización, y una versión publicada es inmutable y llega a todos los
    dispositivos por el pull. Es una decisión de configuración del tenant, no
    de operación de campo, así que se agrupa con el resto de la administración.

    No existe `can_edit_form_template`: una versión publicada **no se edita**,
    se publica otra (`forms/services.py`). Una política para editar sería una
    política para algo que el diseño no permite hacer.
    """
    return user_has_section_capability(ctx, template.org_id, Section.FORMS, Capability.PUBLISH)


def can_upload_attachment(ctx: RequestContext, org_id: UUID) -> bool:
    """Pedir una URL prefirmada de subida (Paso 17, ADR-007).

    Mismos roles que escribir un registro —un adjunto **es** trabajo de campo—,
    así que un `VIEWER` no obtiene URL de subida: no captura, no sube.

    Existe como política propia en vez de reutilizar `can_write_record` porque
    el contrato hace `record_id` **opcional** en `PresignRequest`: el dispositivo
    puede pedir la firma de una foto antes de decidir a qué registro la adjunta.
    Sin `record_id` no hay recurso que pasar a `can_write_record`, y forzar uno
    ficticio para poder llamarla sería justo el tipo de puenteo que ADR-013
    prohíbe. Cuando **sí** viene `record_id`, el servicio llama además a
    `check_write_record` sobre el registro real: esta política es el suelo, no el
    techo.

    Lo que **no** hace, y es deliberado: no mira el `sha256`. Autorizar por
    contenido no tendría sentido (el hash aún no existe en el servidor) y
    tampoco haría falta — el aislamiento real de los adjuntos vive en
    `record_attachment`, que sí lleva `org_id`.
    """
    return user_has_section_capability(ctx, org_id, Section.FIELD_RECORDS, Capability.CREATE)


def can_read_job_output(ctx: RequestContext, job: OrgScopedResource) -> bool:
    """Leer el estado y la **salida** de un job asíncrono (Paso 19, RD-12).

    Solo administración (`OWNER`/`ADMIN`), que es lo que ADR-006 exige
    literalmente ("`job.output` … solo es legible por ADMIN") como segunda
    mitad de la mitigación de **H-17**: la primera es que la salida se
    persiste ya redactada (`core/scrub.py`), y esta es que ni siquiera la
    salida redactada se enseña a quien no administra el tenant.

    **Por qué esta política gobierna el endpoint entero** y no solo el campo:
    el contrato declara `Job` con `output` entre sus propiedades `required`
    (`GET /v1/jobs/{id}`), así que no existe una vista "job sin output" que
    ofrecer a un `SUPERVISOR`. Inventar aquí una segunda política más laxa
    para el resto de los campos sería exactamente el double-bookkeeping que
    RD-14 prohíbe en la puerta de al lado: dos reglas para un mismo recurso
    que un día divergen. Un miembro sin rol de administración recibe `403`
    (hay recurso, le falta rol) y uno de otra organización `404` (RD-11) — los
    dos códigos que el contrato declara para este endpoint.
    """
    return user_has_section_capability(ctx, job.org_id, Section.OPERATIONS, Capability.READ)


def can_manage_device(ctx: RequestContext, device: DeviceLike) -> bool:
    """Administrar un dispositivo (renombrar, revocar su sesión, darlo de baja).

    Dos vías, y ninguna de ellas concede nada sin rol:

    - los administradores de la organización, sobre cualquier dispositivo de
      ella (necesario para revocar un teléfono perdido, ADR-008);
    - su propietario, si tiene un rol que pueda operar en campo — un `VIEWER`
      no sincroniza desde un dispositivo, así que tampoco lo administra.
    """
    if ctx.org_id != device.org_id:
        return False
    if ctx.has_any_role(ADMIN_ROLES):
        return True
    return device.owner_id == ctx.user_id and ctx.has_any_role(DEVICE_OWNER_ROLES)


# --- Variantes `check_*` ----------------------------------------------------
# Misma decisión, expresada como excepción HTTP. Existen para que una vista no
# tenga que acordarse de traducir `False` al código correcto (y no acabe
# devolviendo un 403 donde RD-11 exige un 404).


def can_review_record(ctx: RequestContext, record: OrgScopedResource) -> bool:
    """Validar o rechazar un registro desde el back-office (Paso 24).

    Supervisión de la organización del registro. Un agente no valida su propio
    trabajo ni el de otros (segregación de funciones, ISO 27001 A.5.3).
    """
    return user_has_section_capability(ctx, record.org_id, Section.FIELD_RECORDS, Capability.REVIEW)


def can_assign_work(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear asignaciones de trabajo para los agentes (Paso 24): supervisión."""
    return user_has_section_capability(ctx, org_id, Section.FIELD_RECORDS, Capability.ASSIGN)


def can_export_records(ctx: RequestContext, org_id: UUID) -> bool:
    """Exportar registros a CSV/Excel (Paso 24).

    Un archivo exportado sale del control de la aplicación (ubicaciones,
    respuestas): solo supervisión, y cada exportación queda en la auditoría.
    """
    return user_has_section_capability(ctx, org_id, Section.FIELD_RECORDS, Capability.EXPORT)


def can_manage_projects(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear proyectos e importar cronogramas: administración de la organización."""
    return user_has_section_capability(ctx, org_id, Section.PROJECTS, Capability.CREATE)


def can_assign_task_responsibles(ctx: RequestContext, org_id: UUID) -> bool:
    """Asignar o quitar responsables de tareas: supervisión."""
    return user_has_section_capability(ctx, org_id, Section.PROJECTS, Capability.ASSIGN)


def can_export_schedule(ctx: RequestContext, org_id: UUID) -> bool:
    """Exportar el cronograma a Excel: el archivo sale del control de la app."""
    return user_has_section_capability(ctx, org_id, Section.PROJECTS, Capability.EXPORT)


def can_read_field_tasks(ctx: RequestContext, org_id: UUID) -> bool:
    """Pedir las tareas del cronograma propias (avance de campo, costos etapa 1).

    Cualquier miembro: la lista ya se limita a las tareas de las que quien
    llama es responsable, y el push vuelve a comprobarlo al vincular.
    """
    return ctx.org_id == org_id and ctx.has_section_access(Section.PROJECTS)


def can_view_budgets(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver los presupuestos de los proyectos: todos los roles menos el agente de campo."""
    return user_has_section_capability(ctx, org_id, Section.BUDGETS, Capability.READ)


def can_manage_budgets(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear presupuestos, importar versiones, editar cargos y marcar la contractual."""
    return user_has_section_capability(ctx, org_id, Section.BUDGETS, Capability.CREATE)


def can_export_budgets(ctx: RequestContext, org_id: UUID) -> bool:
    """Exportar la comparación y descargar el Excel original (queda en la auditoría).

    A diferencia del cronograma, el Observador sí exporta: la spec de la pieza 3
    da a Supervisor y Observador "ver y exportar".
    """
    return user_has_section_capability(ctx, org_id, Section.BUDGETS, Capability.EXPORT)


def can_read_basemaps(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver y descargar los mapas base y las capas de referencia (Fase B/C).

    Cualquier miembro: el mapa es la herramienta de trabajo de campo.
    """
    return user_has_section_capability(ctx, org_id, Section.GIS, Capability.READ)


def can_manage_basemaps(ctx: RequestContext, org_id: UUID) -> bool:
    """Importar o retirar mapas base y capas: administración de la organización."""
    return user_has_section_capability(ctx, org_id, Section.GIS, Capability.IMPORT)


def can_record_consent(ctx: RequestContext, org_id: UUID) -> bool:
    """Registrar la propia autorización de datos personales (Ley 1581, art. 9).

    Cualquier miembro, para sí mismo: la autorización es del titular. Que el
    dispositivo sea suyo lo comprueba el servicio (`privacy/services.py`).
    """
    return user_has_organization_roles(ctx, org_id, MEMBER_ROLES)


def can_manage_personal_data(ctx: RequestContext, org_id: UUID) -> bool:
    """Atender derechos del titular: consulta y supresión (Ley 1581, Paso 24).

    Solo administración: suprimir es irreversible, y exportar entrega todos los
    datos de una persona.
    """
    return user_has_section_capability(ctx, org_id, Section.USERS_ACCESS, Capability.MANAGE_ACCESS)


def can_manage_organization(ctx: RequestContext, org_id: UUID) -> bool:
    """Configuración de la organización ("Días de pago" del flujo de caja, costos, pieza 7b,
    ⚑D3): quien administra los accesos (Usuarios y accesos con `manage_access`; el propietario y
    la administración lo reciben por `LEGACY_GRANTS`). La matriz no cambia."""
    return user_has_section_capability(ctx, org_id, Section.USERS_ACCESS, Capability.MANAGE_ACCESS)


def _costs(ctx: RequestContext, org_id: UUID, project_id: UUID, capability: Capability) -> bool:
    """Libro de costos (costos, pieza 6a): capacidad de la sección Costos **en ese proyecto**,
    para que un acceso limitado a algunos proyectos solo valga en ellos."""
    return user_has_section_capability(
        ctx, org_id, Section.COSTS, capability, project_id=project_id
    )


def can_read_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ver el libro de costos y el control de costo del proyecto: todos los roles de Costos."""
    return _costs(ctx, project.org_id, project.id, Capability.READ)


def can_create_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Registrar un costo en borrador: Gestor, Revisor y Colaborador."""
    return _costs(ctx, project.org_id, project.id, Capability.CREATE)


def can_import_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Importar costos desde Excel (en borrador): Gestor y Colaborador."""
    return _costs(ctx, project.org_id, project.id, Capability.IMPORT)


def can_export_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Exportar el libro a Excel (queda en la auditoría): todos los roles de Costos."""
    return _costs(ctx, project.org_id, project.id, Capability.EXPORT)


def can_approve_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Aprobar borradores: Gestor y Revisor. Que nadie apruebe lo suyo lo exige el servicio
    (y la base): esta política responde solo por el rol."""
    return _costs(ctx, project.org_id, project.id, Capability.APPROVE)


def can_reject_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Rechazar borradores, con motivo: Gestor y Revisor."""
    return _costs(ctx, project.org_id, project.id, Capability.REJECT)


def can_reverse_costs(ctx: RequestContext, project: ProjectResource) -> bool:
    """Reversar un costo aprobado: solo el Gestor."""
    return _costs(ctx, project.org_id, project.id, Capability.REVERSE)


# Costos, pieza 7a: cierre mensual de costos por obra (spec 3.4). Sin sección nueva: Costos.


def can_read_closing(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ver los cierres, las fotos y el informe de excepciones: todos los roles de Costos."""
    return _costs(ctx, project.org_id, project.id, Capability.READ)


def can_close_period(ctx: RequestContext, project: ProjectResource) -> bool:
    """Cerrar un mes de la obra: quien aprueba costos en ella (Gestor y Revisor)."""
    return _costs(ctx, project.org_id, project.id, Capability.APPROVE)


def can_reopen_period(ctx: RequestContext, project: ProjectResource) -> bool:
    """Reabrir el último mes cerrado: `reverse` de Costos con alcance de **toda la
    organización** (sin `project_id`, `user_has_section_capability` solo lo concede a ese
    alcance): el Gestor de toda la organización, la administración y el propietario."""
    return user_has_section_capability(ctx, project.org_id, Section.COSTS, Capability.REVERSE)


def can_export_closing(ctx: RequestContext, project: ProjectResource) -> bool:
    """Exportar la foto o la serie (queda en la auditoría): todos los roles de Costos."""
    return _costs(ctx, project.org_id, project.id, Capability.EXPORT)


def _own_or_any_cost(ctx: RequestContext, entry: CostEntryResource, capability: Capability) -> bool:
    if not _costs(ctx, entry.org_id, entry.project_id, capability):
        return False
    return entry.created_by_id == ctx.user_id or _costs(
        ctx, entry.org_id, entry.project_id, Capability.APPROVE
    )


def can_update_cost(ctx: RequestContext, entry: CostEntryResource) -> bool:
    """Actualizar un borrador: Gestor y Revisor, el de cualquiera; Colaborador, solo los suyos.

    Lo aprobado nunca se actualiza: eso lo comprueba el servicio, que conoce el estado."""
    return _own_or_any_cost(ctx, entry, Capability.UPDATE)


def can_delete_cost(ctx: RequestContext, entry: CostEntryResource) -> bool:
    """Borrar un borrador: Gestor y Revisor, el de cualquiera; Colaborador, solo los suyos."""
    return _own_or_any_cost(ctx, entry, Capability.DELETE)


def can_read_material_catalog(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver el catálogo de materiales de la organización (costos, pieza 6c): cualquier rol de la
    sección Costos, con cualquier alcance (los formularios de cada proyecto lo usan)."""
    access = ctx.access_for(Section.COSTS)
    return (
        ctx.org_id == org_id
        and ctx.is_member
        and access is not None
        and any(
            role_has_capability(access.section, role, Capability.READ)
            for role in access.effective_roles
        )
    )


def can_manage_material_catalog(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear, editar, desactivar e importar materiales: `create` y `update` de Costos con
    alcance de toda la organización. El catálogo es de todos los proyectos: un acceso limitado
    a algunos no basta (sin `project_id`, `has_capability` solo lo concede a ese alcance)."""
    return user_has_section_capability(
        ctx, org_id, Section.COSTS, Capability.CREATE
    ) and user_has_section_capability(ctx, org_id, Section.COSTS, Capability.UPDATE)


def _labor(ctx: RequestContext, org_id: UUID, project_id: UUID, capability: Capability) -> bool:
    """Mano de obra (costos, pieza 6d): capacidad de la sección **en ese proyecto**."""
    return user_has_section_capability(
        ctx, org_id, Section.LABOR, capability, project_id=project_id
    )


def can_read_labor(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ver la pestaña Tareo (asignaciones y planillas): todos los roles de Mano de obra."""
    return _labor(ctx, project.org_id, project.id, Capability.READ)


def can_create_labor(ctx: RequestContext, project: ProjectResource) -> bool:
    """Asignar trabajadores y crear planillas: Gestor, Revisor y Colaborador."""
    return _labor(ctx, project.org_id, project.id, Capability.CREATE)


def can_approve_labor(ctx: RequestContext, project: ProjectResource) -> bool:
    """Aprobar planillas: Gestor y Revisor. Que nadie apruebe lo suyo lo exige el servicio (y
    la base): esta política responde solo por el rol."""
    return _labor(ctx, project.org_id, project.id, Capability.APPROVE)


def can_reject_labor(ctx: RequestContext, project: ProjectResource) -> bool:
    """Rechazar planillas, con motivo: Gestor y Revisor."""
    return _labor(ctx, project.org_id, project.id, Capability.REJECT)


def can_reverse_labor(ctx: RequestContext, project: ProjectResource) -> bool:
    """Anular una planilla aprobada: solo el Gestor."""
    return _labor(ctx, project.org_id, project.id, Capability.REVERSE)


def can_export_labor(ctx: RequestContext, project: ProjectResource) -> bool:
    """PDF y Excel de una planilla (nombres y jornales): todos menos Consulta."""
    return _labor(ctx, project.org_id, project.id, Capability.EXPORT)


def _own_or_any_labor(
    ctx: RequestContext, resource: CostEntryResource, capability: Capability
) -> bool:
    if not _labor(ctx, resource.org_id, resource.project_id, capability):
        return False
    return resource.created_by_id == ctx.user_id or _labor(
        ctx, resource.org_id, resource.project_id, Capability.APPROVE
    )


def can_update_labor(ctx: RequestContext, resource: CostEntryResource) -> bool:
    """Editar una planilla o una asignación: Gestor y Revisor, la de cualquiera; Colaborador,
    solo las suyas. Lo aprobado nunca se edita: eso lo comprueba el servicio."""
    return _own_or_any_labor(ctx, resource, Capability.UPDATE)


def can_delete_labor(ctx: RequestContext, resource: CostEntryResource) -> bool:
    """Borrar una planilla en borrador o una asignación: como editar."""
    return _own_or_any_labor(ctx, resource, Capability.DELETE)


def can_read_labor_registry(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver el registro de trabajadores (documento completo y jornales), el factor y la
    conciliación: `read` de Mano de obra con alcance de **toda la organización** (sin
    `project_id`, `has_capability` solo lo concede a ese alcance)."""
    return user_has_section_capability(ctx, org_id, Section.LABOR, Capability.READ)


def can_manage_labor_registry(ctx: RequestContext, org_id: UUID) -> bool:
    """Altas, jornales, factor, retiros, borrado e importaciones de trabajadores, e importar la
    nómina: `create` y `update` de Mano de obra con alcance de toda la organización (spec 3.5).
    Borrar una nómina importada lo decide `can_delete_payroll`."""
    return user_has_section_capability(
        ctx, org_id, Section.LABOR, Capability.CREATE
    ) and user_has_section_capability(ctx, org_id, Section.LABOR, Capability.UPDATE)


def can_delete_payroll(ctx: RequestContext, payroll: PayrollResource) -> bool:
    """Borrar una nómina importada (con sus líneas), para corregirla e importarla otra vez
    (#103). Decisión del usuario del 2026-11-28, la misma regla de las planillas: `delete` de
    Mano de obra con alcance de toda la organización y, además, haberla importado o tener
    `approve` (Gestor y Revisor; la administración es Gestora). Su conciliación es solo un
    reporte: se va con ella y no toca el libro."""
    org_id = payroll.org_id
    if not user_has_section_capability(ctx, org_id, Section.LABOR, Capability.DELETE):
        return False
    return payroll.imported_by_id == ctx.user_id or user_has_section_capability(
        ctx, org_id, Section.LABOR, Capability.APPROVE
    )


def can_export_labor_registry(ctx: RequestContext, org_id: UUID) -> bool:
    """Excel de la conciliación: `export` de Mano de obra con alcance de toda la organización."""
    return user_has_section_capability(ctx, org_id, Section.LABOR, Capability.EXPORT)


# Correspondencia (pieza C1, spec 4). Las comunicaciones siguen el alcance por proyecto de la
# sección; el directorio y los tipos son de la organización (⚑D2, ⚑D4).


def _correspondence(
    ctx: RequestContext, org_id: UUID, project_id: UUID, capability: Capability
) -> bool:
    return user_has_section_capability(
        ctx, org_id, Section.CORRESPONDENCE, capability, project_id=project_id
    )


def can_read_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ver el tablero, el registro y el detalle: todos los roles de Correspondencia."""
    return _correspondence(ctx, project.org_id, project.id, Capability.READ)


def can_create_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Radicar: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.CREATE)


def can_update_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Editar una comunicación y subir su original si falta: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.UPDATE)


def can_link_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ligar una respuesta: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.ASSIGN)


def can_close_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Cerrar sin respuesta, con motivo: solo el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.REVIEW)


def can_void_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Anular una comunicación o quitar un vínculo de respuesta (⚑D13): solo el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.REVERSE)


def can_export_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Exportar el registro a Excel (queda en la auditoría): Gestor y Consulta."""
    return _correspondence(ctx, project.org_id, project.id, Capability.EXPORT)


def can_manage_correspondence_terms(ctx: RequestContext, project: ProjectResource) -> bool:
    """Plazos de la obra y prefijo del radicado: solo el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.SCHEDULE)


def _correspondence_any_scope(ctx: RequestContext, org_id: UUID, capability: Capability) -> bool:
    access = ctx.access_for(Section.CORRESPONDENCE)
    return (
        ctx.org_id == org_id
        and ctx.is_member
        and access is not None
        and any(
            role_has_capability(access.section, role, capability) for role in access.effective_roles
        )
    )


def can_read_correspondence_directory(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver el directorio y los tipos: cualquier rol de la sección, con cualquier alcance (los
    formularios de cada obra los usan)."""
    return _correspondence_any_scope(ctx, org_id, Capability.READ)


def can_add_correspondence_contacts(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear entidades y contactos (sin plazos): Gestor y Colaborador, con cualquier alcance."""
    return _correspondence_any_scope(ctx, org_id, Capability.CREATE)


def can_manage_correspondence_directory(ctx: RequestContext, org_id: UUID) -> bool:
    """Editar y desactivar entidades y contactos, fijar sus plazos y gestionar los tipos:
    `update` y `delete` con alcance de toda la organización (solo el Gestor)."""
    return user_has_section_capability(
        ctx, org_id, Section.CORRESPONDENCE, Capability.UPDATE
    ) and user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.DELETE)


# Correspondencia C2 (spec 5): cuentas de correo, reglas y la bandeja "Por clasificar". Un correo
# con obra propuesta lo ve quien lee la correspondencia de esa obra (`can_read_correspondence`) y
# lo radica quien radica en la obra elegida (`can_create_correspondence`).


def can_manage_mail_ingest(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear, editar, probar, pausar, reanudar y desactivar cuentas, cambiar su contraseña y
    gestionar las reglas: el Gestor de toda la organización (igual que el directorio)."""
    return can_manage_correspondence_directory(ctx, org_id)


def can_read_unassigned_mail(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver un correo de la bandeja sin obra propuesta: `read` con alcance de toda la
    organización."""
    return user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.READ)


def can_discard_mail(ctx: RequestContext, project: ProjectResource) -> bool:
    """Descartar un correo que propone esa obra: el Gestor en la obra (`reverse`, como anular)."""
    return _correspondence(ctx, project.org_id, project.id, Capability.REVERSE)


def can_discard_unassigned_mail(ctx: RequestContext, org_id: UUID) -> bool:
    """Descartar un correo sin obra propuesta: el Gestor de toda la organización."""
    return user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.REVERSE)


# Correspondencia C4a (spec 2, ⚑D2, ⚑D5). El Colaborador ya tiene `assign` (C1: ligar
# respuestas); reasignar a otra persona pide además `review` (actuar sobre el trabajo de otro,
# como `can_modify_record`), que solo tiene el Gestor. La matriz no cambia.


def can_reassign_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Asignar, reasignar o quitar el responsable de cualquier comunicación: el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.ASSIGN) and _correspondence(
        ctx, project.org_id, project.id, Capability.REVIEW
    )


def can_take_correspondence(ctx: RequestContext, item: AssignableResource) -> bool:
    """Tomar una comunicación sin responsable o soltar la propia: quien liga respuestas
    (Gestor y Colaborador). Nunca quitársela a otro."""
    return item.assignee_id in (None, ctx.user_id) and _correspondence(
        ctx, item.org_id, item.project_id, Capability.ASSIGN
    )


def can_extend_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Prorrogar lo que debemos (Ley 1755): el Gestor (`schedule`, como los plazos)."""
    return _correspondence(ctx, project.org_id, project.id, Capability.SCHEDULE)


def can_manage_correspondence_followup(ctx: RequestContext, org_id: UUID) -> bool:
    """Configuración del seguimiento de la organización: el Gestor de toda la organización."""
    return user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.SCHEDULE)


def can_see_unassigned_correspondence(ctx: RequestContext, org_id: UUID) -> bool:
    """Sección "Sin responsable" de "Mis pendientes": quien puede tomarlas **en alguna obra**.
    Las filas son solo las de las obras donde puede (`can_take_correspondence`, ⚑D29)."""
    return _correspondence_any_scope(ctx, org_id, Capability.ASSIGN)


def can_see_escalated_correspondence(ctx: RequestContext, org_id: UUID) -> bool:
    """Sección "Escaladas": quien es Gestor **en alguna obra**, con las dos capacidades en el mismo
    rol (desde #222 un rol puede tener `assign` en una obra y `review` en ninguna). Las filas
    son solo las de las obras donde reasigna (`can_reassign_correspondence`, ⚑D29)."""
    access = ctx.access_for(Section.CORRESPONDENCE)
    return (
        ctx.org_id == org_id
        and ctx.is_member
        and access is not None
        and any(
            role_has_capability(access.section, role, Capability.ASSIGN)
            and role_has_capability(access.section, role, Capability.REVIEW)
            for role in access.effective_roles
        )
    )


# Correspondencia C4b (spec 2, ⚑D2): entregables. Siguen el rol de cada obra (#222) y la matriz
# no cambia: el Gestor es el único con `schedule`. Ver y exportar son los de C1; tomar y
# reasignar, los de C4a.


def can_create_deliverable(ctx: RequestContext, project: ProjectResource) -> bool:
    """Crear entregables y series y ligar el radicado que los cumple: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.CREATE)


def can_update_deliverable(ctx: RequestContext, project: ProjectResource) -> bool:
    """Editar qué hay que entregar, la contraparte, la referencia, el tipo y la tarea: Gestor y
    Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.UPDATE)


def can_manage_deliverables(ctx: RequestContext, project: ProjectResource) -> bool:
    """Cerrar sin entrega, anular, desligar una entrega y editar o cancelar una serie: el Gestor
    (`schedule`, como los plazos de la obra)."""
    return _correspondence(ctx, project.org_id, project.id, Capability.SCHEDULE)


def can_reschedule_deliverable(ctx: RequestContext, item: AssignableResource) -> bool:
    """Reprogramar un entregable: el Gestor de la obra (`schedule`) o su responsable **efectivo**
    cuando puede editar en esa obra (`update`, el Colaborador), solo en los suyos. Decisión del
    usuario del 2026-12-26 sobre el plan de C4b. `item.assignee_id` ya viene resuelto
    (`assignees.effective_assignee_id`): quien perdió el acceso no cuenta."""
    if _correspondence(ctx, item.org_id, item.project_id, Capability.SCHEDULE):
        return True
    return (
        item.assignee_id is not None
        and item.assignee_id == ctx.user_id
        and _correspondence(ctx, item.org_id, item.project_id, Capability.UPDATE)
    )


def check_read_record(ctx: RequestContext, record: OrgScopedResource) -> None:
    if not can_read_record(ctx, record):
        raise _denial(ctx, record.org_id)


def check_write_record(ctx: RequestContext, record: OrgScopedResource) -> None:
    if not can_write_record(ctx, record):
        raise _denial(ctx, record.org_id)


def check_modify_record(ctx: RequestContext, record: AuthoredResource) -> None:
    if not can_modify_record(ctx, record):
        raise _denial(ctx, record.org_id)


def check_read_members(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_members(ctx, org_id):
        raise _denial(ctx, org_id)


def check_publish_form_template(ctx: RequestContext, template: OrgScopedResource) -> None:
    if not can_publish_form_template(ctx, template):
        raise _denial(ctx, template.org_id)


def check_upload_attachment(ctx: RequestContext, org_id: UUID) -> None:
    if not can_upload_attachment(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_job_output(ctx: RequestContext, job: OrgScopedResource) -> None:
    if not can_read_job_output(ctx, job):
        raise _denial(ctx, job.org_id)


def check_manage_device(ctx: RequestContext, device: DeviceLike) -> None:
    if not can_manage_device(ctx, device):
        raise _denial(ctx, device.org_id)


def check_review_record(ctx: RequestContext, record: OrgScopedResource) -> None:
    if not can_review_record(ctx, record):
        raise _denial(ctx, record.org_id)


def check_assign_work(ctx: RequestContext, org_id: UUID) -> None:
    if not can_assign_work(ctx, org_id):
        raise _denial(ctx, org_id)


def check_export_records(ctx: RequestContext, org_id: UUID) -> None:
    if not can_export_records(ctx, org_id):
        raise _denial(ctx, org_id)


def check_record_consent(ctx: RequestContext, org_id: UUID) -> None:
    if not can_record_consent(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_basemaps(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_basemaps(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_basemaps(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_basemaps(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_personal_data(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_personal_data(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_organization(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_organization(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_projects(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_projects(ctx, org_id):
        raise _denial(ctx, org_id)


def check_assign_task_responsibles(ctx: RequestContext, org_id: UUID) -> None:
    if not can_assign_task_responsibles(ctx, org_id):
        raise _denial(ctx, org_id)


def check_export_schedule(ctx: RequestContext, org_id: UUID) -> None:
    if not can_export_schedule(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_field_tasks(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_field_tasks(ctx, org_id):
        raise _denial(ctx, org_id)


def check_view_budgets(ctx: RequestContext, org_id: UUID) -> None:
    if not can_view_budgets(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_budgets(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_budgets(ctx, org_id):
        raise _denial(ctx, org_id)


def check_export_budgets(ctx: RequestContext, org_id: UUID) -> None:
    if not can_export_budgets(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_read_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_create_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_create_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_import_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_import_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_export_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_export_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_approve_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_approve_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reject_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reject_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reverse_costs(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reverse_costs(ctx, project):
        raise _denial(ctx, project.org_id)


def check_read_closing(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_read_closing(ctx, project):
        raise _denial(ctx, project.org_id)


def check_close_period(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_close_period(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reopen_period(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reopen_period(ctx, project):
        raise _denial(ctx, project.org_id)


def check_export_closing(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_export_closing(ctx, project):
        raise _denial(ctx, project.org_id)


def check_update_cost(ctx: RequestContext, entry: CostEntryResource) -> None:
    if not can_update_cost(ctx, entry):
        raise _denial(ctx, entry.org_id)


def check_delete_cost(ctx: RequestContext, entry: CostEntryResource) -> None:
    if not can_delete_cost(ctx, entry):
        raise _denial(ctx, entry.org_id)


def check_read_material_catalog(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_material_catalog(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_material_catalog(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_material_catalog(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_labor(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_read_labor(ctx, project):
        raise _denial(ctx, project.org_id)


def check_create_labor(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_create_labor(ctx, project):
        raise _denial(ctx, project.org_id)


def check_approve_labor(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_approve_labor(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reject_labor(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reject_labor(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reverse_labor(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reverse_labor(ctx, project):
        raise _denial(ctx, project.org_id)


def check_export_labor(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_export_labor(ctx, project):
        raise _denial(ctx, project.org_id)


def check_update_labor(ctx: RequestContext, resource: CostEntryResource) -> None:
    if not can_update_labor(ctx, resource):
        raise _denial(ctx, resource.org_id)


def check_delete_labor(ctx: RequestContext, resource: CostEntryResource) -> None:
    if not can_delete_labor(ctx, resource):
        raise _denial(ctx, resource.org_id)


def check_read_labor_registry(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_labor_registry(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_labor_registry(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_labor_registry(ctx, org_id):
        raise _denial(ctx, org_id)


def check_export_labor_registry(ctx: RequestContext, org_id: UUID) -> None:
    if not can_export_labor_registry(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_read_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_create_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_create_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_update_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_update_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_link_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_link_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_close_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_close_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_void_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_void_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_export_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_export_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_manage_correspondence_terms(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_manage_correspondence_terms(ctx, project):
        raise _denial(ctx, project.org_id)


def check_read_correspondence_directory(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_correspondence_directory(ctx, org_id):
        raise _denial(ctx, org_id)


def check_add_correspondence_contacts(ctx: RequestContext, org_id: UUID) -> None:
    if not can_add_correspondence_contacts(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_correspondence_directory(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_correspondence_directory(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_mail_ingest(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_mail_ingest(ctx, org_id):
        raise _denial(ctx, org_id)


def check_read_unassigned_mail(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_unassigned_mail(ctx, org_id):
        raise _denial(ctx, org_id)


def check_discard_mail(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_discard_mail(ctx, project):
        raise _denial(ctx, project.org_id)


def check_discard_unassigned_mail(ctx: RequestContext, org_id: UUID) -> None:
    if not can_discard_unassigned_mail(ctx, org_id):
        raise _denial(ctx, org_id)


def check_reassign_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reassign_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_take_correspondence(ctx: RequestContext, item: AssignableResource) -> None:
    if not can_take_correspondence(ctx, item):
        raise _denial(ctx, item.org_id)


def check_extend_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_extend_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_manage_correspondence_followup(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_correspondence_followup(ctx, org_id):
        raise _denial(ctx, org_id)


def check_see_unassigned_correspondence(ctx: RequestContext, org_id: UUID) -> None:
    if not can_see_unassigned_correspondence(ctx, org_id):
        raise _denial(ctx, org_id)


def check_see_escalated_correspondence(ctx: RequestContext, org_id: UUID) -> None:
    if not can_see_escalated_correspondence(ctx, org_id):
        raise _denial(ctx, org_id)


def check_create_deliverable(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_create_deliverable(ctx, project):
        raise _denial(ctx, project.org_id)


def check_update_deliverable(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_update_deliverable(ctx, project):
        raise _denial(ctx, project.org_id)


def check_manage_deliverables(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_manage_deliverables(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reschedule_deliverable(ctx: RequestContext, item: AssignableResource) -> None:
    if not can_reschedule_deliverable(ctx, item):
        raise _denial(ctx, item.org_id)


# ---------------------------------------------------------------------------
# Selector global de proyecto (navegación por proyecto, entrega 1, ADR-0056)
# ---------------------------------------------------------------------------


#: Secciones cuyo trabajo es por proyecto: un acceso de toda la organización en cualquiera de
#: ellas deja elegir cualquier proyecto en el selector (ADR-0056). Quedan fuera las que no
#: dicen nada de proyectos (Registros de campo, Formularios, Mapas, Reportes, Operación), que
#: `LEGACY_GRANTS` da en toda la organización incluso al agente de campo.
SELECTOR_PROJECT_SECTIONS: frozenset[str] = frozenset(
    str(section) for section in (*PROJECT_SCOPED_SECTIONS, Section.BUDGETS)
)


def selectable_project_ids(ctx: RequestContext) -> frozenset[UUID] | None:
    """Proyectos que la persona puede elegir en el selector de la barra superior.

    `None` significa "todos los de la organización": tiene un acceso de toda la organización
    en alguna sección que trabaja por proyecto (`SELECTOR_PROJECT_SECTIONS`). Si no, la unión
    de los proyectos de sus accesos **por proyecto** (ADR-0047) en cualquier sección. Sin
    membresía, ninguno.

    Elegir un proyecto solo **reduce** lo que cada módulo ya muestra: cada uno sigue aplicando
    su propia regla de acceso, así que esta lista no concede nada.
    """
    if not ctx.is_member:
        return frozenset()
    found: set[UUID] = set()
    for access in ctx.section_access:
        if access.scope == AccessScope.ORGANIZATION:
            if str(access.section) in SELECTOR_PROJECT_SECTIONS:
                return None
        else:
            found |= access.project_ids
    return frozenset(found)
