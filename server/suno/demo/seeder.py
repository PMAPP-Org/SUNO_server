"""Orquesta la demo de portafolio: organización marcada, usuarios, tres obras y cada módulo.

Todo va en **una** transacción (⚑11 del plan): si algo falla no queda una demo a medias (los bytes
ya subidos al almacén y sin fila en `blob` los recoge el GC de adjuntos). Los usuarios que actúan en
cada paso son los de su rol, con su propio `RequestContext`.
"""

from __future__ import annotations

import random
import time as clock
from dataclasses import dataclass, field
from typing import Any

from django.db import transaction
from django.utils import timezone

from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import (
    AppUser,
    Assignment,
    AuditEvent,
    Budget,
    BudgetVersion,
    Communication,
    Contract,
    ContractCertificate,
    CostEntry,
    Deliverable,
    DeliverableSeries,
    Equipment,
    EquipmentInspection,
    EquipmentUsage,
    FormTemplateVersion,
    FuelFill,
    InventoryItem,
    InventoryMaterialRequest,
    InventorySite,
    MaterialIssue,
    MaterialPurchase,
    Organization,
    PeriodSnapshot,
    Project,
    Record,
    RecordAttachment,
    RecordReview,
    ReferenceLayer,
    Task,
    TaskDependency,
    Timesheet,
    Trip,
    Worker,
    WorkOrder,
)
from suno.demo import closing, correspondence, equipment, fieldwork, inventory, schedule
from suno.demo.profiles import PROFILES, PortfolioProfile
from suno.demo.users import DEFAULT_PREFIX, create_users, grant_roles, usernames
from suno.management.commands.seed_control_demo import ControlSeeder
from suno.sync.changeseq import acquire_org_lock

__all__ = [
    "DEMO_NAME",
    "SEED",
    "DemoResult",
    "NameTaken",
    "check_free",
    "count_by_module",
    "create_demo",
]

DEMO_NAME = "SUNO Demo"
#: Semilla fija: la demo sale igual cada vez (salvo contraseñas e identificadores).
SEED = 20261228


@dataclass
class DemoResult:
    org: Organization
    passwords: dict[str, str]
    projects: list[Project]
    seconds: float = 0.0
    counts: dict[str, int] = field(default_factory=dict)


class NameTaken(Exception):
    """El nombre o algún usuario `demo-*` ya existen fuera de la demo (⚑2 del plan)."""


def check_free(
    name: str, *, prefix: str = DEFAULT_PREFIX, exclude: Organization | None = None
) -> None:
    """Antes de escribir nada: ni una organización con ese nombre (con o sin marca) ni los
    usuarios de la demo en otra parte. `exclude`: la demo que se va a regenerar (`--reset` lo
    comprueba antes de borrarla, para no quedarse sin demo por un nombre ocupado)."""
    others = Organization.objects.filter(name=name)
    users = AppUser.objects.filter(username__in=usernames(prefix))
    if exclude is not None:
        others = others.exclude(pk=exclude.pk)
        users = users.exclude(org=exclude)
    if others.exists():
        raise NameTaken(
            f"Ya existe una organización «{name}» que no es la demo. No se crea otra con el "
            "mismo nombre: usa --org-name."
        )
    taken = sorted(users.values_list("username", flat=True))
    if taken:
        raise NameTaken(
            f"Ya existen los usuarios {', '.join(taken)} fuera de la demo; no se tocan."
        )


def _ctx(user: AppUser) -> RequestContext:
    return resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))


def count_by_module(org: Organization) -> dict[str, int]:
    """Filas clave por módulo (lo imprime el comando y lo comprueban las pruebas)."""
    models: dict[str, Any] = {
        "proyectos": Project,
        "tareas": Task,
        "dependencias": TaskDependency,
        "presupuestos": Budget,
        "versiones de presupuesto": BudgetVersion,
        "costos (libro)": CostEntry,
        "contratos": Contract,
        "actas": ContractCertificate,
        "compras de materiales": MaterialPurchase,
        "salidas de materiales": MaterialIssue,
        "trabajadores": Worker,
        "planillas de tareo": Timesheet,
        "equipos": Equipment,
        "usos de equipos": EquipmentUsage,
        "preoperacionales": EquipmentInspection,
        "órdenes de mantenimiento": WorkOrder,
        "tanqueos": FuelFill,
        "viajes": Trip,
        "artículos de inventario": InventoryItem,
        "lugares de inventario": InventorySite,
        "solicitudes de inventario": InventoryMaterialRequest,
        "versiones de formularios": FormTemplateVersion,
        "asignaciones": Assignment,
        "registros de campo": Record,
        "fotos": RecordAttachment,
        "revisiones": RecordReview,
        "capas": ReferenceLayer,
        "comunicaciones": Communication,
        "entregables": Deliverable,
        "series de entregables": DeliverableSeries,
        "meses cerrados": PeriodSnapshot,
        "auditoría": AuditEvent,
    }
    return {label: model.objects.filter(org=org).count() for label, model in models.items()}


def _leaves(seeder: ControlSeeder) -> list[Task]:
    return [task for task in seeder.tasks.values() if not task.is_summary]


def create_demo(
    name: str = DEMO_NAME, *, prefix: str = DEFAULT_PREFIX, is_demo: bool = True
) -> DemoResult:
    """Crea la demo completa. Quien llama ya comprobó que no exista (ni con ni sin marca).

    `prefix` e `is_demo=False` solo los usan las pruebas: una copia completa *sin marca* que el
    borrado nunca debe tocar."""
    started = clock.monotonic()
    rng = random.Random(SEED)  # nosec B311 - datos de muestra, no secretos
    with transaction.atomic():
        org = Organization.objects.create(name=name, is_demo=is_demo)
        users, passwords = create_users(org, prefix)
        acquire_org_lock(org.pk)
        owner = users["owner"]
        seeders: list[tuple[PortfolioProfile, ControlSeeder, Project]] = []
        today = timezone.localdate()
        for profile in PROFILES:
            seeder = ControlSeeder(
                org, owner, today, profile.control, resident=users["resident"],
                operator=users["field"],
            )  # fmt: skip
            project = seeder.run(profile.name)
            project.description = profile.description
            project.save(update_fields=["description"])
            seeders.append((profile, seeder, project))
        projects = [project for _, _, project in seeders]
        owner_ctx = _ctx(owner)
        grant_roles(owner_ctx, users, projects)
        # Los contextos, después de los accesos.
        owner_ctx = _ctx(owner)
        ctx = {key: _ctx(user) for key, user in users.items()}
        templates = fieldwork.publish_templates(owner_ctx)
        device = fieldwork.field_device(owner_ctx, users["field"])
        field_seeder = fieldwork.FieldSeeder(
            owner_ctx, ctx["supervisor"], users["field"], device, templates, rng
        )
        catalog = inventory.seed_catalog(owner_ctx)
        machines = equipment.EquipmentSeeder(
            owner=owner_ctx, manager=ctx["manager"], supervisor=ctx["supervisor"],
            operator=ctx["field"], rng=rng,
        )  # fmt: skip
        for profile, seeder, project in seeders:
            schedule.link_tasks(project)
            schedule.assign_responsible(project, users["field"], owner)
            schedule.current_version(project, owner)
            leaves = _leaves(seeder)
            field_seeder.seed(project, profile)
            fieldwork.import_project_layer(owner_ctx, profile)
            inventory.seed_project(
                owner=owner_ctx, requester=_ctx(users["field"]), approver=ctx["supervisor"],
                storekeeper=ctx["storekeeper"], project=project, profile=profile,
                catalog=catalog, tasks=leaves, responsible=users["storekeeper"],
            )  # fmt: skip
            machines.seed(project, profile, users["field"])
            correspondence.seed_project(owner_ctx, project, profile, users["resident"])
        for project in projects:
            closing.close_past_months(owner_ctx, project)
        counts = count_by_module(org)
    return DemoResult(
        org=org,
        passwords=passwords,
        projects=projects,
        seconds=clock.monotonic() - started,
        counts=counts,
    )
