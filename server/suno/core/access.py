"""Catálogo cerrado de autorización funcional por sección (ACC-01).

La pertenencia a la organización sigue viviendo en ``Membership``. Este
módulo responde una pregunta distinta: dentro de qué sección puede actuar la
persona y con qué capacidades. La matriz es código versionado, no datos
editables, para que una combinación nueva pase por revisión y pruebas.

Los helpers niegan valores desconocidos. Esto importa durante despliegues con
servidor y cliente en versiones distintas: una sección o rol futuro nunca se
interpreta como acceso amplio por accidente.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from django.db import models

__all__ = [
    "CAPABILITY_MATRIX",
    "PROJECT_ROLE_SECTIONS",
    "PROJECT_SCOPED_SECTIONS",
    "AccessScope",
    "Capability",
    "Section",
    "SectionRole",
    "ProjectScopeSource",
    "allowed_roles",
    "capabilities_for",
    "role_has_capability",
]


class Section(models.TextChoices):
    FIELD_RECORDS = "FIELD_RECORDS", "Registros de campo"
    PROJECTS = "PROJECTS", "Proyectos"
    BUDGETS = "BUDGETS", "Presupuestos"
    COSTS = "COSTS", "Costos"
    LABOR = "LABOR", "Mano de obra"
    CORRESPONDENCE = "CORRESPONDENCE", "Correspondencia"
    FORMS = "FORMS", "Formularios"
    EQUIPMENT = "EQUIPMENT", "Equipos"
    INVENTORY = "INVENTORY", "Inventario"
    GIS = "GIS", "Mapas y capas GIS"
    REPORTS = "REPORTS", "Reportes"
    USERS_ACCESS = "USERS_ACCESS", "Usuarios y accesos"
    OPERATIONS = "OPERATIONS", "Operación técnica"


class SectionRole(models.TextChoices):
    MANAGER = "MANAGER", "Gestor"
    REVIEWER = "REVIEWER", "Revisor"
    CONTRIBUTOR = "CONTRIBUTOR", "Colaborador"
    VIEWER = "VIEWER", "Consulta"
    EQUIPMENT_OPERATOR = "EQUIPMENT_OPERATOR", "Operador de equipo"
    SST_AUDITOR = "SST_AUDITOR", "Auditor SST"
    INVENTORY_MANAGER = "INVENTORY_MANAGER", "Gestor de inventario"
    STOCK_KEEPER = "STOCK_KEEPER", "Almacenista"
    INVENTORY_REQUESTER = "INVENTORY_REQUESTER", "Solicitante de inventario"
    INVENTORY_APPROVER = "INVENTORY_APPROVER", "Aprobador de inventario"
    INVENTORY_AUDITOR = "INVENTORY_AUDITOR", "Auditor de inventario"
    ACCESS_ADMIN = "ACCESS_ADMIN", "Administrador de accesos"


class AccessScope(models.TextChoices):
    ORGANIZATION = "organization", "Toda la organización"
    PROJECTS = "projects", "Proyectos seleccionados"


class ProjectScopeSource(models.TextChoices):
    MANUAL = "manual", "Asignación manual"
    TASK_ASSIGNMENT = "task_assignment", "Responsabilidad de tarea"


class Capability(StrEnum):
    CREATE = "create"
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"
    REVIEW = "review"
    APPROVE = "approve"
    REJECT = "reject"
    #: Anular un movimiento aprobado del libro de costos con otro de signo contrario.
    REVERSE = "reverse"
    ASSIGN = "assign"
    IMPORT = "import"
    PUBLISH = "publish"
    EXPORT = "export"
    SCHEDULE = "schedule"
    REQUEST = "request"
    RECEIVE = "receive"
    DISPATCH = "dispatch"
    COUNT = "count"
    MANAGE_ACCESS = "manage_access"


def _caps(*values: Capability) -> frozenset[Capability]:
    return frozenset(values)


# Cada par sección/rol está declarado de forma explícita. Aunque dos roles
# compartan capacidades hoy, no se reutiliza una matriz global: una futura
# ampliación de Presupuestos no debe ampliar Equipos por accidente.
# ``TextChoices`` se comporta como ``str`` en ejecución, pero los stubs de
# Django exponen sus atributos como las tuplas declarativas del cuerpo de la
# clase. ``Any`` evita falsos positivos de mypy sin cambiar la frontera
# pública, cuyos helpers normalizan siempre con ``str``.
CAPABILITY_MATRIX: dict[Any, dict[Any, frozenset[Capability]]] = {
    Section.FIELD_RECORDS: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.REVIEW,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.ASSIGN,
            Capability.EXPORT,
        ),
        SectionRole.REVIEWER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.REVIEW,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.ASSIGN,
            Capability.EXPORT,
        ),
        SectionRole.CONTRIBUTOR: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
        ),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    Section.PROJECTS: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.ASSIGN,
            Capability.IMPORT,
            Capability.EXPORT,
            Capability.SCHEDULE,
        ),
        SectionRole.REVIEWER: _caps(
            Capability.READ,
            Capability.ASSIGN,
            Capability.EXPORT,
            Capability.SCHEDULE,
        ),
        SectionRole.CONTRIBUTOR: _caps(Capability.READ),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    Section.BUDGETS: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.IMPORT,
            Capability.EXPORT,
        ),
        SectionRole.REVIEWER: _caps(Capability.READ, Capability.EXPORT),
        SectionRole.VIEWER: _caps(Capability.READ, Capability.EXPORT),
    },
    # Libro de costos (costos, pieza 6a, spec sección 5). "Solo propios" del Colaborador al
    # actualizar o borrar lo decide `policies.can_update_cost`/`can_delete_cost`.
    Section.COSTS: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.IMPORT,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.REVERSE,
            Capability.EXPORT,
        ),
        SectionRole.REVIEWER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.EXPORT,
        ),
        SectionRole.CONTRIBUTOR: _caps(
            Capability.CREATE,
            Capability.IMPORT,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.EXPORT,
        ),
        SectionRole.VIEWER: _caps(Capability.READ, Capability.EXPORT),
    },
    # Mano de obra por jornal (costos, pieza 6d, spec 3.5): tareo nominal, separado de Costos
    # porque lleva nombres y salarios. Consulta no exporta (decisión 2 del plan). "Solo
    # propios" del Colaborador lo decide `policies.can_update_labor`/`can_delete_labor`.
    Section.LABOR: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.REVERSE,
            Capability.EXPORT,
        ),
        SectionRole.REVIEWER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.EXPORT,
        ),
        SectionRole.CONTRIBUTOR: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.EXPORT,
        ),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    # Correspondencia (pieza C1, spec 4, ⚑D2). `review` = cerrar sin respuesta; `assign` = ligar
    # respuestas; `reverse` = anular o quitar un vínculo; `schedule` = plazos de la obra y
    # prefijo; `delete` (con `update` y alcance de organización) = gestionar directorio y tipos.
    Section.CORRESPONDENCE: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.REVIEW,
            Capability.ASSIGN,
            Capability.REVERSE,
            Capability.EXPORT,
            Capability.SCHEDULE,
        ),
        SectionRole.CONTRIBUTOR: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.ASSIGN,
        ),
        SectionRole.VIEWER: _caps(Capability.READ, Capability.EXPORT),
    },
    Section.FORMS: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.IMPORT,
            Capability.PUBLISH,
        ),
        SectionRole.CONTRIBUTOR: _caps(Capability.READ, Capability.UPDATE),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    Section.EQUIPMENT: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.ASSIGN,
            Capability.IMPORT,
            Capability.EXPORT,
            Capability.SCHEDULE,
        ),
        SectionRole.REVIEWER: _caps(
            Capability.READ,
            Capability.REVIEW,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.EXPORT,
        ),
        SectionRole.EQUIPMENT_OPERATOR: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
        ),
        SectionRole.SST_AUDITOR: _caps(Capability.READ, Capability.EXPORT),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    Section.INVENTORY: {
        SectionRole.INVENTORY_MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.REVIEW,
            Capability.APPROVE,
            Capability.REJECT,
            Capability.IMPORT,
            Capability.EXPORT,
            Capability.REQUEST,
            Capability.RECEIVE,
            Capability.DISPATCH,
            Capability.COUNT,
            Capability.REVERSE,
        ),
        SectionRole.STOCK_KEEPER: _caps(
            Capability.READ,
            Capability.RECEIVE,
            Capability.DISPATCH,
            Capability.COUNT,
        ),
        SectionRole.INVENTORY_REQUESTER: _caps(
            Capability.READ,
            Capability.REQUEST,
        ),
        SectionRole.INVENTORY_APPROVER: _caps(
            Capability.READ,
            Capability.REVIEW,
            Capability.APPROVE,
            Capability.REJECT,
        ),
        SectionRole.INVENTORY_AUDITOR: _caps(
            Capability.READ,
            Capability.EXPORT,
        ),
    },
    Section.GIS: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.IMPORT,
        ),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    Section.REPORTS: {
        SectionRole.MANAGER: _caps(Capability.READ, Capability.EXPORT),
        SectionRole.REVIEWER: _caps(Capability.READ, Capability.EXPORT),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
    Section.USERS_ACCESS: {
        SectionRole.ACCESS_ADMIN: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.MANAGE_ACCESS,
        ),
    },
    Section.OPERATIONS: {
        SectionRole.MANAGER: _caps(
            Capability.READ,
            Capability.UPDATE,
            Capability.EXPORT,
        ),
        SectionRole.VIEWER: _caps(Capability.READ),
    },
}


#: Secciones cuyas políticas preguntan por el proyecto. En las demás, un acceso limitado a
#: proyectos no concede ninguna operación: solo tienen sentido para toda la organización.
PROJECT_SCOPED_SECTIONS: tuple[Any, ...] = (
    Section.PROJECTS,
    Section.COSTS,
    Section.LABOR,
    Section.CORRESPONDENCE,
    Section.EQUIPMENT,
    Section.INVENTORY,
    Section.USERS_ACCESS,
)

#: Secciones que admiten un rol distinto en cada proyecto. Equipos queda fuera: "el operador
#: solo ve lo suyo" se decide con un único rol, y mezclarlos mostraría registros ajenos.
PROJECT_ROLE_SECTIONS: frozenset[Any] = frozenset(
    {
        Section.PROJECTS,
        Section.COSTS,
        Section.LABOR,
        Section.CORRESPONDENCE,
        Section.INVENTORY,
    }
)


def capabilities_for(section: Any, role: Any) -> frozenset[Capability]:
    """Capacidades del par conocido, o vacío para cualquier valor desconocido."""
    try:
        return CAPABILITY_MATRIX[str(section)][str(role)]
    except (KeyError, TypeError, ValueError):
        return frozenset()


def allowed_roles(section: Any) -> set[str]:
    """Roles válidos de una sección; nunca concede un comodín."""
    try:
        return set(CAPABILITY_MATRIX[str(section)])
    except (KeyError, TypeError, ValueError):
        return set()


def role_has_capability(section: Any, role: Any, capability: Any) -> bool:
    """Decisión pura y fail-closed para una capacidad funcional."""
    try:
        wanted = Capability(str(capability))
    except (TypeError, ValueError):
        return False
    return wanted in capabilities_for(section, role)
