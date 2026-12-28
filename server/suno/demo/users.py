"""Usuarios de la demo: uno por rol (⚑6 del plan), con contraseñas aleatorias.

La membresía da el perfil inicial de accesos (la señal de `Membership`); lo propio de cada rol se
fija después con los servicios de accesos y el contexto del propietario (ADR-0047). Nadie es staff
ni superusuario de Django.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import dataclass
from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_project_roles, set_section_grant
from suno.core.context import RequestContext
from suno.core.models import AppUser, Membership, Organization, Project, Role

__all__ = [
    "DEFAULT_PREFIX",
    "DEMO_DOMAIN",
    "USERS",
    "DemoUser",
    "create_users",
    "generate_password",
    "grant_roles",
    "usernames",
]

#: Dominio reservado (RFC 2606): ningún correo de la demo puede llegar a nadie.
DEMO_DOMAIN = "demo.suno.invalid"


@dataclass(frozen=True)
class DemoUser:
    key: str
    username: str
    display_name: str
    role: Any
    label: str

    def name_with(self, prefix: str) -> str:
        """El usuario con otro prefijo (`demo-gestor` → `<prefijo>-gestor`)."""
        return f"{prefix}-{self.username.split('-', 1)[1]}"


#: Prefijo de los usuarios de la demo; las pruebas siembran otra copia con otro.
DEFAULT_PREFIX = "demo"


def usernames(prefix: str = DEFAULT_PREFIX) -> list[str]:
    return [spec.name_with(prefix) for spec in USERS]


USERS = (
    DemoUser("owner", "demo-propietario", "Valeria Duarte (demo)", Role.OWNER,
             "Propietario: ve y administra todo"),
    DemoUser("manager", "demo-gestor", "Tomás Arenas (demo)", Role.SUPERVISOR,
             "Gestor de proyecto (vial y edificación)"),
    DemoUser("resident", "demo-residente", "Julián Ocampo (demo)", Role.SUPERVISOR,
             "Residente: registra costos, contratos, materiales y tareo"),
    DemoUser("supervisor", "demo-supervisor", "Marcela Ríos (demo)", Role.SUPERVISOR,
             "Supervisor: revisa registros y preoperacionales"),
    DemoUser("field", "demo-campo", "Andrés Quintero (demo)", Role.FIELD_AGENT,
             "Agente de campo: captura en el celular y opera equipos"),
    DemoUser("storekeeper", "demo-almacenista", "Sofía Beltrán (demo)", Role.FIELD_AGENT,
             "Almacenista: despacha y recibe inventario"),
    DemoUser("viewer", "demo-lector", "Camilo Rengifo (demo)", Role.VIEWER,
             "Lector: solo consulta"),
)  # fmt: skip

_ALPHABET = string.ascii_letters + string.digits


def generate_password(user: AppUser | None = None, length: int = 20) -> str:
    """Aleatoria (`secrets`) y aceptada por los validadores de contraseñas del proyecto."""
    while True:
        candidate = "".join(secrets.choice(_ALPHABET) for _ in range(length))
        try:
            validate_password(candidate, user)
        except ValidationError:
            continue
        return candidate


def create_users(
    org: Organization, prefix: str = DEFAULT_PREFIX
) -> tuple[dict[str, AppUser], dict[str, str]]:
    """Crea los usuarios y sus membresías. Devuelve los usuarios por clave y las contraseñas por
    usuario (solo en memoria: el comando las imprime una vez)."""
    users: dict[str, AppUser] = {}
    passwords: dict[str, str] = {}
    for spec in USERS:
        user = AppUser.objects.create_user(
            username=spec.name_with(prefix),
            email=f"{spec.name_with(prefix)}@{DEMO_DOMAIN}",
            password=None,
            org=org,
            display_name=spec.display_name,
            is_staff=False,
            is_superuser=False,
        )
        password = generate_password(user)
        # Ya validada en `generate_password`; se repite aquí, junto a `set_password`, porque
        # es donde la busca la regla `unvalidated-password` de Semgrep (y no cuesta nada).
        validate_password(password, user)
        user.set_password(password)
        user.save(update_fields=["password"])
        Membership.objects.create(org=org, user=user, role=spec.role)
        users[spec.key] = user
        passwords[spec.name_with(prefix)] = password
    return users, passwords


def grant_roles(ctx: RequestContext, users: dict[str, AppUser], projects: list[Project]) -> None:
    """Lo propio de cada rol, con el contexto del propietario. `projects` va en orden: vial,
    edificación, urbanismo; el gestor lleva solo los dos primeros (rol por proyecto)."""
    ids = [project.pk for project in projects]
    organization = str(AccessScope.ORGANIZATION)

    def grant(key: str, section: Any, role: Any, scope: Any = organization,
              project_ids: list[Any] | None = None) -> None:  # fmt: skip
        set_section_grant(
            ctx, user_id=users[key].pk, section=str(section), role=str(role), scope=str(scope),
            project_ids=project_ids or [],
        )  # fmt: skip

    # Gestor: Proyectos limitado a sus obras (reemplaza la consulta de toda la organización) y,
    # en cada una, Gestor de costos, tareo, correspondencia e inventario.
    managed = ids[:2]
    grant("manager", Section.PROJECTS, SectionRole.MANAGER, AccessScope.PROJECTS, managed)
    for project_id in managed:
        set_project_roles(
            ctx,
            user_id=users["manager"].pk,
            project_id=project_id,
            roles={
                str(Section.COSTS): str(SectionRole.MANAGER),
                str(Section.LABOR): str(SectionRole.MANAGER),
                str(Section.CORRESPONDENCE): str(SectionRole.MANAGER),
                str(Section.INVENTORY): str(SectionRole.INVENTORY_MANAGER),
            },
        )
    grant("manager", Section.EQUIPMENT, SectionRole.MANAGER)
    # Residente: Revisor de costos y de tareo (los da también el sembrador del control) y
    # colaborador de correspondencia y solicitante de inventario.
    grant("resident", Section.COSTS, SectionRole.REVIEWER)
    grant("resident", Section.LABOR, SectionRole.REVIEWER)
    grant("resident", Section.CORRESPONDENCE, SectionRole.CONTRIBUTOR)
    grant("resident", Section.INVENTORY, SectionRole.INVENTORY_REQUESTER)
    # Supervisor: además de revisar registros (su perfil), preoperacionales y solicitudes.
    grant("supervisor", Section.EQUIPMENT, SectionRole.REVIEWER)
    grant("supervisor", Section.INVENTORY, SectionRole.INVENTORY_APPROVER)
    grant("supervisor", Section.CORRESPONDENCE, SectionRole.VIEWER)
    # Agente de campo: operador de equipos y solicitante de inventario en las tres obras.
    grant("field", Section.EQUIPMENT, SectionRole.EQUIPMENT_OPERATOR, AccessScope.PROJECTS, ids)
    grant("field", Section.INVENTORY, SectionRole.INVENTORY_REQUESTER, AccessScope.PROJECTS, ids)
    # Almacenista.
    grant("storekeeper", Section.INVENTORY, SectionRole.STOCK_KEEPER)
    grant("storekeeper", Section.PROJECTS, SectionRole.VIEWER)
    # Lector: también consulta costos, equipos y correspondencia.
    grant("viewer", Section.COSTS, SectionRole.VIEWER)
    grant("viewer", Section.EQUIPMENT, SectionRole.VIEWER)
    grant("viewer", Section.CORRESPONDENCE, SectionRole.VIEWER)
