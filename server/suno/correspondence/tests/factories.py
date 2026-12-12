"""Mundo de prueba de correspondencia. Las pruebas sí pueden usar `Model.objects`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from email.message import EmailMessage
from typing import Any

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import (
    AppUser,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Organization,
    Project,
    Role,
)

#: "Hoy" de las pruebas: viernes. El lunes 23/03/2026 es festivo (San José).
TODAY = date(2026, 3, 20)
#: Un PDF mínimo: lo que se revisa son sus primeros bytes (`%PDF-`).
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@dataclass
class CorrWorld:
    org: Organization
    admin: AppUser
    contributor: AppUser
    viewer: AppUser
    project: Project
    other_project: Project
    oficio: CommunicationType
    informe: CommunicationType
    supervisor: CorrespondenceEntity
    ana: CorrespondenceContact
    supplier: CorrespondenceEntity

    def ctx(self, user: AppUser | None = None) -> RequestContext:
        who = user or self.admin
        return resolve_request_context(Principal(user_id=who.pk, org_id=who.org_id))


def grant_correspondence(
    world: CorrWorld,
    user: AppUser,
    role: Any,
    *,
    scope: Any = AccessScope.ORGANIZATION,
    projects: Sequence[Project] = (),
) -> None:
    set_section_grant(
        world.ctx(),
        user_id=user.pk,
        section=Section.CORRESPONDENCE,
        role=role,
        scope=scope,
        project_ids=[p.pk for p in projects],
    )


def corr_world(name: str = "Constructora") -> CorrWorld:
    """La Administración es Gestora de Correspondencia (`LEGACY_GRANTS`); el Colaborador y la
    Consulta tienen membresía de Observador (que da Proyectos) y su grant de la sección."""
    org = make_org(name)
    slug = name.lower().replace(" ", "-")
    admin = make_user(org, username=f"admin-{slug}", role=Role.ADMIN)
    contributor = make_user(org, username=f"colab-{slug}", role=Role.VIEWER)
    viewer = make_user(org, username=f"consulta-{slug}", role=Role.VIEWER)
    project = Project.objects.create(org=org, name=f"Obra {name}", code="OB-1", created_by=admin)
    other = Project.objects.create(org=org, name=f"Otra obra {name}", created_by=admin)
    supervisor = CorrespondenceEntity.objects.create(
        org=org,
        name="Interventoría XYZ",
        role="supervisor",
        email_domains=["interventoria.com"],
        created_by=admin,
    )
    ana = CorrespondenceContact.objects.create(
        org=org,
        entity=supervisor,
        name="Ana Pérez",
        position="Directora de interventoría",
        email="ana@interventoria.com",
        created_by=admin,
    )
    supplier = CorrespondenceEntity.objects.create(
        org=org, name="Concretos SA", role="supplier", email_domains=["concretos.co"],
        created_by=admin,
    )  # fmt: skip
    world = CorrWorld(
        org=org,
        admin=admin,
        contributor=contributor,
        viewer=viewer,
        project=project,
        other_project=other,
        oficio=CommunicationType.objects.get(org=org, name="Oficio"),
        informe=CommunicationType.objects.get(org=org, name="Informe"),
        supervisor=supervisor,
        ana=ana,
        supplier=supplier,
    )
    grant_correspondence(world, contributor, SectionRole.CONTRIBUTOR)
    grant_correspondence(world, viewer, SectionRole.VIEWER)
    return world


def sample_eml(
    *,
    sender: str = "Ana Pérez <ana@interventoria.com>",
    to: str = "Obra <obra@constructora.com>",
    cc: str = "",
    subject: str = "Solicitud de información",
    date_header: str = "Tue, 17 Mar 2026 10:00:00 -0500",
    message_id: str = "<abc123@interventoria.com>",
    body: str = "Solicitamos el informe de avance.",
    html: bool = False,
    attachments: Sequence[tuple[str, bytes]] = (("oficio.pdf", PDF),),
) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Date"] = date_header
    msg["Message-ID"] = message_id
    msg.set_content(body, subtype="html" if html else "plain")
    for name, data in attachments:
        main, sub = (
            ("application", "pdf") if data.startswith(b"%PDF-") else ("application", "octet-stream")
        )
        msg.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return msg.as_bytes()


DUE = date(2026, 4, 8)  # 10 días hábiles desde TODAY


def data(world: CorrWorld, **overrides: Any) -> Any:
    """Una entrante de la interventoría (con Ana), tipo Oficio, recibida hoy, con respuesta."""
    from suno.correspondence.services import CommunicationData

    values: dict[str, Any] = {
        "direction": "IN",
        "type_id": world.oficio.pk,
        "subject": "Solicitud de información",
        "document_date": TODAY,
        "received_on": TODAY,
        "requires_response": True,
        "response_due_on": DUE,
        "sender_entity_id": world.supervisor.pk,
        "sender_contact_id": world.ana.pk,
    }
    values.update(overrides)
    return CommunicationData(**values)


def outbound(world: CorrWorld, **overrides: Any) -> Any:
    """Una saliente informativa a la interventoría."""
    values: dict[str, Any] = {
        "direction": "OUT",
        "type_id": world.informe.pk,
        "subject": "Respuesta",
        "requires_response": False,
        "response_due_on": None,
        "sender_entity_id": None,
        "sender_contact_id": None,
        "primary_recipient_id": world.supervisor.pk,
    }
    values.update(overrides)
    return data(world, **values)


def register(
    world: CorrWorld,
    payload: Any = None,
    *,
    user: AppUser | None = None,
    project: Project | None = None,
    token: str | None = None,
) -> Any:
    from suno.correspondence import files, services

    ctx = world.ctx(user)
    site = project or world.project
    return services.register_communication(
        ctx, site, payload or data(world), token or files.sign_upload(ctx, site)
    )
