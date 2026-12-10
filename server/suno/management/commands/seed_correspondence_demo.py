"""Correspondencia de ejemplo para la revisión visual (correspondencia C1, ⚑D25).

Siembra offline, como `seed_control_demo`: busca la organización y su administración sin un
contexto (por eso está en las exenciones de `core/tests/test_architecture.py`) y escribe todo con
los servicios de la pieza, con el contexto de esa administración. En la primera obra de la
organización deja una docena de comunicaciones en todos los estados.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AppUser,
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Organization,
    Project,
    Role,
)
from suno.correspondence import files, services
from suno.correspondence.directory import ContactData, EntityData, create_contact, create_entity
from suno.correspondence.services import CommunicationData

DEMO_ENTITY = "Interventoría Demo"


class Command(BaseCommand):
    help = "Siembra correspondencia de ejemplo en la primera obra de una organización."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--org-name", required=True)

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
        today = timezone.localdate()

        def ago(days: int) -> Any:
            return today - timedelta(days=days)

        supervisor = create_entity(ctx, EntityData(
            name=DEMO_ENTITY, role="supervisor", email_domains=("interventoria-demo.co",),
            inbound_days=5, inbound_kind="calendar",
        ))  # fmt: skip
        client = create_entity(ctx, EntityData(
            name="Instituto de Desarrollo Demo", role="client", email_domains=("idu-demo.gov.co",),
        ))  # fmt: skip
        supplier = create_entity(ctx, EntityData(
            name="Concretos Demo SAS", role="supplier", email_domains=("concretos-demo.co",),
        ))  # fmt: skip
        ana = create_contact(ctx, ContactData(
            entity_id=supervisor.pk, name="Ana Interventora", position="Directora de interventoría",
            email="ana@interventoria-demo.co",
        ))  # fmt: skip
        kinds = {kind.name: kind.pk for kind in CommunicationType.objects.filter(org=org)}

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
            return services.register_communication(
                ctx, project, payload, files.sign_upload(ctx, project)
            )

        file(
            subject="Solicitud de cronograma ajustado",
            sender_entity_id=supervisor.pk,
            sender_contact_id=ana.pk,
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
        count = Communication.objects.filter(project=project).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Correspondencia de ejemplo: {count} comunicaciones en «{project.name}». "
                f"Página: /plataforma/proyectos/{project.pk}/correspondencia/"
            )
        )
