"""Correspondencia de ejemplo para la revisión visual (correspondencia C1, ⚑D25).

Siembra offline, como `seed_control_demo`: busca la organización y su administración sin un
contexto (por eso está en las exenciones de `core/tests/test_architecture.py`) y escribe todo con
los servicios de la pieza, con el contexto de esa administración. En la primera obra de la
organización deja una docena de comunicaciones en todos los estados.

Con `--correo` (C2) agrega dos cuentas de correo (una con error), dos reglas y cinco correos en
"Por clasificar", para revisar las páginas de la ingesta sin un servidor IMAP.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any, NamedTuple

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import (
    AppUser,
    Communication,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    MailAccount,
    MailMessage,
    Organization,
    Project,
    Role,
)
from suno.core.scoping import scoped_qs
from suno.correspondence import files, services
from suno.correspondence.directory import ContactData, EntityData, create_contact, create_entity
from suno.correspondence.mail_rules import RuleData, create_rule
from suno.correspondence.services import CommunicationData

DEMO_ENTITY = "Interventoría Demo"


class EntitySpec(NamedTuple):
    name: str
    domain: str


@dataclass(frozen=True)
class DirectorySpec:
    """Las tres entidades y el contacto de la interventoría (la demo de portafolio usa los suyos,
    con dominios `.invalid`)."""

    supervisor: EntitySpec = EntitySpec(DEMO_ENTITY, "interventoria-demo.co")
    client: EntitySpec = EntitySpec("Instituto de Desarrollo Demo", "idu-demo.gov.co")
    supplier: EntitySpec = EntitySpec("Concretos Demo SAS", "concretos-demo.co")
    #: (nombre, cargo, correo) del contacto de la interventoría.
    contact: tuple[str, str, str] = (
        "Ana Interventora", "Directora de interventoría", "ana@interventoria-demo.co",
    )  # fmt: skip


@dataclass(frozen=True)
class Directory:
    supervisor: CorrespondenceEntity
    client: CorrespondenceEntity
    supplier: CorrespondenceEntity
    contact: CorrespondenceContact


def create_directory(ctx: RequestContext, spec: DirectorySpec = DirectorySpec()) -> Directory:
    """El directorio de la organización: interventoría (con un contacto), cliente y proveedor."""
    supervisor = create_entity(ctx, EntityData(
        name=spec.supervisor.name, role="supervisor", email_domains=(spec.supervisor.domain,),
        inbound_days=5, inbound_kind="calendar",
    ))  # fmt: skip
    client = create_entity(ctx, EntityData(
        name=spec.client.name, role="client", email_domains=(spec.client.domain,),
    ))  # fmt: skip
    supplier = create_entity(ctx, EntityData(
        name=spec.supplier.name, role="supplier", email_domains=(spec.supplier.domain,),
    ))  # fmt: skip
    name, position, email = spec.contact
    contact = create_contact(ctx, ContactData(
        entity_id=supervisor.pk, name=name, position=position, email=email,
    ))  # fmt: skip
    return Directory(supervisor, client, supplier, contact)


def file_samples(
    ctx: RequestContext, project: Project, directory: Directory
) -> list[Communication]:
    """Una docena de comunicaciones de la obra, una por cada estado (recibidas, enviadas,
    respondidas, vencidas, por vencer, cerrada sin respuesta y anulada)."""
    today = timezone.localdate()
    kinds = {kind.name: kind.pk for kind in scoped_qs(ctx, CommunicationType)}
    supervisor, client, supplier = directory.supervisor, directory.client, directory.supplier
    filed: list[Communication] = []

    def ago(days: int) -> Any:
        return today - timedelta(days=days)

    def file(**values: Any) -> Communication:
        base: dict[str, Any] = {
            "direction": "IN",
            "type_id": kinds["Oficio"],
            "document_date": values.get("received_on", today),
            "received_on": today,
            "requires_response": True,
            "response_due_on": None,
        }
        base.update(values)
        if base["direction"] == "OUT":
            base.setdefault("primary_recipient_id", client.pk)
        payload = CommunicationData(**base)
        created = services.register_communication(
            ctx, project, payload, files.sign_upload(ctx, project)
        )
        filed.append(created)
        return created

    file(
        subject="Solicitud de cronograma ajustado",
        sender_entity_id=supervisor.pk,
        sender_contact_id=directory.contact.pk,
        received_on=ago(1),
        response_due_on=today + timedelta(days=4),
    )
    file(
        subject="Requerimiento de ensayos de concreto",
        sender_entity_id=supervisor.pk,
        type_id=kinds["Solicitud"],
        received_on=ago(30),
        response_due_on=ago(10),
    )
    petition = file(
        subject="Derecho de petición de un vecino",
        sender_entity_id=client.pk,
        type_id=kinds["Derecho de petición"],
        received_on=ago(20),
        response_due_on=ago(2),
    )
    file(
        direction="OUT",
        subject="Respuesta al derecho de petición",
        type_id=kinds["Oficio"],
        requires_response=False,
        received_on=ago(7),
        responds_to=(petition.filing_number,),
    )
    late = file(
        subject="Solicitud de plan de manejo de tráfico",
        sender_entity_id=client.pk,
        type_id=kinds["Solicitud"],
        received_on=ago(40),
        response_due_on=ago(25),
    )
    file(
        direction="OUT",
        subject="Plan de manejo de tráfico",
        type_id=kinds["Informe"],
        requires_response=False,
        received_on=ago(20),
        responds_to=(late.filing_number,),
    )
    file(
        subject="Cotización de concreto",
        sender_entity_id=supplier.pk,
        received_on=ago(2),
        response_due_on=today + timedelta(days=3),
    )
    file(
        subject="Informe semanal de interventoría",
        sender_entity_id=supervisor.pk,
        type_id=kinds["Informe"],
        requires_response=False,
        received_on=ago(3),
    )
    file(
        direction="OUT",
        subject="Solicitud de aprobación de diseño de mezcla",
        requires_response=True,
        received_on=ago(1),
        response_due_on=today + timedelta(days=5),
    )
    file(
        direction="OUT",
        subject="Solicitud de entrega de materiales",
        type_id=kinds["Solicitud"],
        primary_recipient_id=supplier.pk,
        received_on=ago(15),
        response_due_on=ago(3),
    )
    closed = file(
        subject="Solicitud retirada por la interventoría",
        sender_entity_id=supervisor.pk,
        received_on=ago(5),
        response_due_on=today + timedelta(days=5),
    )
    services.close_without_response(
        ctx, project, closed.pk, "La interventoría la retiró por oficio."
    )
    voided = file(
        subject="Oficio radicado dos veces",
        sender_entity_id=supplier.pk,
        received_on=ago(4),
        response_due_on=today + timedelta(days=6),
    )
    services.void_communication(ctx, project, voided.pk, "Duplicado del oficio anterior.")
    return filed


class Command(BaseCommand):
    help = "Siembra correspondencia de ejemplo en la primera obra de una organización."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--org-name", required=True)
        parser.add_argument("--correo", action="store_true", help="También la ingesta (C2).")

    def handle(self, *args: Any, **options: Any) -> None:
        org = Organization.objects.filter(name=options["org_name"]).first()
        if org is None:
            raise CommandError(f"No existe la organización «{options['org_name']}».")
        admin = (
            AppUser.objects.filter(org=org, memberships__role__in=[Role.OWNER, Role.ADMIN])
            .order_by("date_joined")
            .first()
        )
        project = Project.objects.filter(org=org).order_by("created_at").first()
        if admin is None or project is None:
            raise CommandError("La organización necesita un administrador y una obra.")
        if CorrespondenceEntity.objects.filter(org=org, name=DEMO_ENTITY).exists():
            raise CommandError("La organización ya tiene la correspondencia de ejemplo.")
        ctx = resolve_request_context(Principal(user_id=admin.pk, org_id=org.pk))
        directory = create_directory(ctx)
        file_samples(ctx, project, directory)
        if options.get("correo"):
            kinds = {kind.name: kind.pk for kind in CommunicationType.objects.filter(org=org)}
            self._mail(ctx, project, directory.supervisor.pk, kinds)
        count = Communication.objects.filter(project=project).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Correspondencia de ejemplo: {count} comunicaciones en «{project.name}». "
                f"Página: /plataforma/proyectos/{project.pk}/correspondencia/"
            )
        )

    def _mail(self, ctx: Any, project: Project, entity_id: Any, kinds: dict[str, Any]) -> None:
        """C2: cuentas, reglas y bandeja de ejemplo (sin contraseña: no se conectan)."""
        now = timezone.now()
        today = timezone.localdate()
        accounts = scoped_qs(ctx, MailAccount)
        common = {"org_id": ctx.org_id, "created_by_id": ctx.user_id, "since": today}
        office = accounts.create(
            address="obra@constructora-demo.co", provider="hostinger",
            host="imap.hostinger.com", username="obra@constructora-demo.co", mode="dedicated",
            default_project=project, last_sync_at=now - timedelta(minutes=4), **common,
        )  # fmt: skip
        accounts.create(
            address="gerencia.demo@gmail.com", provider="gmail", host="imap.gmail.com",
            username="gerencia.demo@gmail.com", mode="personal", status="error",
            last_error="El servidor rechazó el usuario o la contraseña.",
            last_error_at=now - timedelta(hours=2), error_since=now - timedelta(hours=3),
            failure_count=2, auth_failure_count=2, **common,
        )  # fmt: skip
        create_rule(ctx, RuleData(
            name="Oficios de la interventoría", project_id=project.pk, type_id=kinds["Oficio"],
            action="file", party_entity_id=entity_id, subject_terms=("oficio",),
        ))  # fmt: skip
        create_rule(ctx, RuleData(
            name="Cotizaciones a la bandeja", project_id=project.pk,
            type_id=kinds["Solicitud"], action="inbox", party_domain="concretos-demo.co",
        ))  # fmt: skip
        samples = [
            ("inbox", "ana@interventoria-demo.co", [], "Observaciones al informe semanal",
             "default_project", project, ""),
            ("inbox", "ventas@concretos-demo.co", [], "Cotización de acero de refuerzo",
             "rule", project, ""),
            ("inbox", "vecino@gmail.com", [], "Queja por ruido en la noche", "none", None, ""),
            ("sent", "obra@constructora-demo.co", ["compras@proveedor-demo.co"],
             "Pedido de cemento", "none", None, ""),
            ("inbox", "desconocido@empresa-demo.co", [], "Planos actualizados (adjuntos grandes)",
             "none", None, "too_large"),
        ]  # fmt: skip
        body = "Buenos días: les escribimos en relación con la obra."
        for number, (folder, sender, to, subject, reason, proposed, outcome) in enumerate(samples):
            sent_at = now - timedelta(hours=number * 5)
            stored: dict[str, Any] = {}
            if not outcome:
                # El `.eml` de verdad en el almacén, para probar "Radicar" desde la bandeja.
                staged = files.stage_email(_demo_eml(sender, to, subject, body, sent_at), None)
                blobs = files.register_staged(staged)
                stored = {
                    "files": [item.as_list() for item in staged],
                    "blob": blobs[staged[0].sha256],
                    "sha256": staged[0].sha256,
                }
            scoped_qs(ctx, MailMessage).create(
                org_id=ctx.org_id, account=office, folder_role=folder, uid=number + 1,
                uidvalidity=1, from_address=sender, to_addresses=to, subject=subject,
                body=body, sent_at=sent_at, outcome=outcome or "inbox", reason=reason,
                proposed_project=proposed,
                proposed_type_id=kinds["Solicitud"] if proposed else None,
                received_at=sent_at, **stored,
            )  # fmt: skip


def _demo_eml(sender: str, to: list[str], subject: str, body: str, sent_at: Any) -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = ", ".join(to) or "obra@constructora-demo.co"
    message["Subject"] = subject
    message["Date"] = format_datetime(sent_at)
    message.set_content(body)
    return message.as_bytes()
