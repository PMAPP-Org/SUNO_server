"""Correspondencia, pieza C1 (spec 1): directorio y tipos de la organización; comunicaciones,
contador del radicado, partes, respuestas y soportes de cada obra.

- El estado de una comunicación no se guarda: se deriva (`correspondence.states`).
- El radicado (`filing_number`) se calcula al crear y no se modifica nunca.
- Un soporte no se borra ni se reemplaza; mientras falte el original se puede subir uno.
- Las tablas de partes llevan organización (ADR-011) y se escriben directo: no hay
  `ManyToManyField` (⚑D7).
- La regla "un dominio en una sola entidad activa" la impone el servicio bajo el bloqueo de la
  organización (⚑D16): la BD no la puede expresar sobre un arreglo sin extensiones.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import MD5, Length, Lower
from django.db.models.lookups import GreaterThanOrEqual

from .base import OrgScopedModel

#: Tope de cualquier plazo (spec 1.1 y 1.2).
MAX_TERM_DAYS = 120
#: Motivo mínimo de una prórroga (C4a, spec 1.4; el mismo de C1 para cerrar y anular).
MIN_EXTENSION_REASON = 10
#: C4b (spec 1.1): motivo mínimo de cerrar sin entrega, anular y cancelar una serie.
MIN_DELIVERABLE_REASON = 10
#: C4b (⚑D12): 10 años desde la primera fecha, con los bisiestos. El servicio usa `latest_due`.
MAX_DELIVERABLE_SHIFT = timedelta(days=3653)
_KINDS = ["business", "calendar"]


class DayKind(models.TextChoices):
    BUSINESS = "business", "Días hábiles"
    CALENDAR = "calendar", "Días calendario"


class EntityRole(models.TextChoices):
    CLIENT = "client", "Cliente"
    SUPERVISOR = "supervisor", "Interventoría"
    SUBCONTRACTOR = "subcontractor", "Subcontratista"
    SUPPLIER = "supplier", "Proveedor"
    AUTHORITY = "authority", "Entidad pública"
    OTHER = "other", "Otro"


class Direction(models.TextChoices):
    IN = "IN", "Entrante"
    OUT = "OUT", "Saliente"


class RecipientRole(models.TextChoices):
    TO = "to", "Para"
    CC = "cc", "Con copia"


class FileRole(models.TextChoices):
    ORIGINAL = "original", "Original"
    ATTACHMENT = "attachment", "Anexo"


def _pair_ok(days: str, kind: str) -> Q:
    """Spec 1.1: los dos nulos, o días entre 1 y 120 con su clase. Los `isnull=False` del segundo
    caso no sobran: en SQL, `NULL >= 1` es `NULL` y un `CHECK` lo deja pasar."""
    both = Q(**{f"{days}__isnull": False, f"{kind}__isnull": False})
    return Q(**{f"{days}__isnull": True, f"{kind}__isnull": True}) | (
        both & Q(**{f"{days}__gte": 1, f"{days}__lte": MAX_TERM_DAYS, f"{kind}__in": _KINDS})
    )


def _term_checks(prefix: str) -> list[models.BaseConstraint]:
    """Spec 1.2: días nulos o entre 1 y 120; sin respuesta, sin días; clase conocida."""
    return [
        models.CheckConstraint(
            condition=Q(response_days__isnull=True)
            | Q(response_days__gte=1, response_days__lte=MAX_TERM_DAYS),
            name=f"{prefix}_days_range",
        ),
        models.CheckConstraint(
            condition=Q(requires_response=True) | Q(response_days__isnull=True),
            name=f"{prefix}_days_need_response",
        ),
        models.CheckConstraint(
            condition=Q(response_day_kind__in=_KINDS), name=f"{prefix}_day_kind"
        ),
    ]


def _author(verbose: str, *, null: bool = False) -> models.ForeignKey:
    return models.ForeignKey(
        "core.AppUser",
        null=null,
        blank=null,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=verbose,
    )


class CorrespondenceEntity(OrgScopedModel):
    """Entidad del directorio (spec 1.1): cliente, interventoría, proveedor… Compartida entre
    proyectos; no se borra si tiene comunicaciones: se desactiva."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, verbose_name="nombre")
    tax_id = models.CharField(max_length=40, blank=True, verbose_name="NIT")
    role = models.CharField(
        max_length=16, choices=EntityRole.choices, default=EntityRole.OTHER, verbose_name="tipo"
    )
    #: En minúscula y sin `@`; sin dominios de correo públicos (⚑D16).
    email_domains = ArrayField(
        models.CharField(max_length=253), default=list, blank=True, verbose_name="dominios"
    )
    #: Plazo para responder lo que esta entidad nos manda (lo que debemos).
    inbound_response_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="plazo para responderle"
    )
    inbound_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, null=True, blank=True, verbose_name="clase"
    )
    #: Plazo en que esta entidad debe respondernos (lo que nos deben).
    outbound_response_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="plazo en que nos responde"
    )
    outbound_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, null=True, blank=True, verbose_name="clase"
    )
    is_active = models.BooleanField(default=True, verbose_name="activa")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "correspondence_entity"
        ordering = ["name"]
        verbose_name = "entidad de correspondencia"
        verbose_name_plural = "entidades de correspondencia"
        constraints = [
            models.UniqueConstraint(Lower("name"), "org", name="corr_entity_org_name_ci_uq"),
            models.CheckConstraint(
                condition=_pair_ok("inbound_response_days", "inbound_day_kind"),
                name="corr_entity_inbound_term",
            ),
            models.CheckConstraint(
                condition=_pair_ok("outbound_response_days", "outbound_day_kind"),
                name="corr_entity_outbound_term",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class CorrespondenceContact(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey(
        CorrespondenceEntity,
        on_delete=models.PROTECT,
        related_name="contacts",
        verbose_name="entidad",
    )
    name = models.CharField(max_length=160, verbose_name="nombre")
    position = models.CharField(max_length=120, blank=True, verbose_name="cargo")
    email = models.EmailField(blank=True, verbose_name="correo")
    phone = models.CharField(max_length=40, blank=True, verbose_name="teléfono")
    is_active = models.BooleanField(default=True, verbose_name="activo")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "correspondence_contact"
        ordering = ["name"]
        verbose_name = "contacto de correspondencia"
        verbose_name_plural = "contactos de correspondencia"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "email"],
                condition=Q(is_active=True) & ~Q(email=""),
                name="corr_contact_active_email_uq",
            ),
            models.CheckConstraint(
                condition=Q(email=Lower("email")), name="corr_contact_email_lower"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class CommunicationType(OrgScopedModel):
    """Tipo de comunicación de la organización (spec 1.2), con su plazo por defecto."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80, verbose_name="nombre")
    requires_response = models.BooleanField(default=False, verbose_name="requiere respuesta")
    response_days = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="días")
    response_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, default=DayKind.BUSINESS, verbose_name="clase"
    )
    is_active = models.BooleanField(default=True, verbose_name="activo")
    #: C4a (spec 1.5): la prórroga tiene el tope del doble del plazo (art. 14).
    statutory_petition = models.BooleanField(
        default=False, db_default=False, verbose_name="sujeto a los términos de la Ley 1755"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "communication_type"
        ordering = ["name"]
        verbose_name = "tipo de comunicación"
        verbose_name_plural = "tipos de comunicación"
        constraints = [
            models.UniqueConstraint(Lower("name"), "org", name="communication_type_org_name_ci_uq"),
            *_term_checks("communication_type"),
        ]

    def __str__(self) -> str:
        return self.name


class ProjectCommunicationTerm(OrgScopedModel):
    """Plazo de un tipo en una obra (spec 1.2). Sin fila, la obra usa el de la organización."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project", on_delete=models.CASCADE, related_name="communication_terms"
    )
    type = models.ForeignKey(CommunicationType, on_delete=models.PROTECT, related_name="+")
    requires_response = models.BooleanField(verbose_name="requiere respuesta")
    response_days = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="días")
    response_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, default=DayKind.BUSINESS, verbose_name="clase"
    )
    updated_by = _author("editó")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_communication_term"
        verbose_name = "plazo de la obra"
        verbose_name_plural = "plazos de la obra"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "type"], name="project_communication_term_uq"
            ),
            *_term_checks("project_communication_term"),
        ]


class CorrespondenceCounter(OrgScopedModel):
    """Consecutivo del radicado por obra, sentido y año (spec 1.3). Se toma con
    `select_for_update` dentro de la transacción del registro."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    direction = models.CharField(max_length=3, choices=Direction.choices)
    year = models.PositiveSmallIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "correspondence_counter"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "direction", "year"], name="corr_counter_uq"
            ),
        ]


class Communication(OrgScopedModel):
    """Una comunicación radicada (spec 1.3)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project", on_delete=models.PROTECT, related_name="communications"
    )
    direction = models.CharField(max_length=3, choices=Direction.choices, verbose_name="sentido")
    year = models.PositiveSmallIntegerField(verbose_name="año")
    sequence = models.PositiveIntegerField(verbose_name="consecutivo")
    #: `PREFIJO-E|S-AAAA-NNNN`. No se modifica nunca.
    filing_number = models.CharField(max_length=40, verbose_name="radicado")
    type = models.ForeignKey(
        CommunicationType, on_delete=models.PROTECT, related_name="communications"
    )
    subject = models.CharField(max_length=300, verbose_name="asunto")
    summary = models.TextField(blank=True, verbose_name="resumen")
    document_date = models.DateField(verbose_name="fecha del documento")
    #: Entrante: cuándo se recibió. Saliente: cuándo se envió. Desde aquí corre el plazo.
    received_on = models.DateField(verbose_name="fecha de recibo o envío")
    sender_entity = models.ForeignKey(
        CorrespondenceEntity,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sent_communications",
    )
    sender_contact = models.ForeignKey(
        CorrespondenceContact,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sent_communications",
    )
    external_reference = models.CharField(
        max_length=80, blank=True, verbose_name="referencia externa"
    )
    #: `Message-ID` del correo (spec 3). Para la deduplicación de C2.
    message_id = models.CharField(max_length=998, blank=True, verbose_name="Message-ID")
    source_url = models.URLField(max_length=2000, blank=True, verbose_name="enlace al webmail")
    requires_response = models.BooleanField(verbose_name="requiere respuesta")
    response_due_on = models.DateField(null=True, blank=True, verbose_name="fecha límite")
    closed_without_response_at = models.DateTimeField(null=True, blank=True)
    closed_without_response_by = _author("cerró sin respuesta", null=True)
    closed_without_response_reason = models.CharField(max_length=500, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = _author("anuló", null=True)
    void_reason = models.CharField(max_length=500, blank=True)
    #: C4a (spec 1.1): responde por la comunicación. Si pierde el acceso, las vistas la tratan
    #: como sin responsable (`correspondence.assignees`); el campo no se borra.
    assignee = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="responsable",
    )
    assigned_at = models.DateTimeField(null=True, blank=True, verbose_name="asignada el")
    #: C4a (spec 1.4): prórroga de lo que debemos. `original_due_on` es la fecha límite antes de
    #: la primera prórroga y no se sobrescribe.
    original_due_on = models.DateField(null=True, blank=True, verbose_name="fecha límite original")
    extended_at = models.DateTimeField(null=True, blank=True, verbose_name="prorrogada el")
    extended_by = _author("prorrogó", null=True)
    extension_reason = models.CharField(
        max_length=500, blank=True, default="", db_default="", verbose_name="motivo de la prórroga"
    )
    extension_notice = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="aviso de la prórroga",
    )
    registered_by = _author("radicó")
    registered_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "communication"
        ordering = ["-registered_at", "-sequence"]
        verbose_name = "comunicación"
        verbose_name_plural = "comunicaciones"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "direction", "year", "sequence"],
                name="communication_sequence_uq",
            ),
            models.UniqueConstraint(
                fields=["project", "filing_number"], name="communication_filing_uq"
            ),
            models.CheckConstraint(
                condition=Q(sequence__gte=1), name="communication_sequence_positive"
            ),
            models.CheckConstraint(
                condition=Q(requires_response=True, response_due_on__isnull=False)
                | Q(requires_response=False, response_due_on__isnull=True),
                name="communication_due_coherent",
            ),
            models.CheckConstraint(
                condition=Q(direction="IN", sender_entity__isnull=False)
                | Q(direction="OUT", sender_entity__isnull=True, sender_contact__isnull=True),
                name="communication_sender_by_direction",
            ),
            models.CheckConstraint(
                condition=Q(source_url="") | Q(source_url__startswith="https://"),
                name="communication_source_https",
            ),
            models.CheckConstraint(
                condition=Q(
                    closed_without_response_at__isnull=True,
                    closed_without_response_by__isnull=True,
                    closed_without_response_reason="",
                )
                | (
                    Q(
                        closed_without_response_at__isnull=False,
                        closed_without_response_by__isnull=False,
                    )
                    & ~Q(closed_without_response_reason="")
                ),
                name="communication_closed_ok",
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, voided_by__isnull=True, void_reason="")
                | (Q(voided_at__isnull=False, voided_by__isnull=False) & ~Q(void_reason="")),
                name="communication_void_ok",
            ),
            # C4a (spec 1.4, ⚑D16).
            models.CheckConstraint(
                condition=Q(extended_at__isnull=True)
                | (
                    Q(original_due_on__isnull=False, extended_by__isnull=False)
                    & Q(GreaterThanOrEqual(Length("extension_reason"), MIN_EXTENSION_REASON))
                ),
                name="communication_extension_ok",
            ),
            models.CheckConstraint(
                condition=Q(original_due_on__isnull=True) | Q(requires_response=True),
                name="communication_original_due_needs_response",
            ),
        ]
        indexes = [
            models.Index(fields=["project", "received_on"], name="communication_received_idx"),
            # Sobre el MD5 (#185), como `mail_message`: un `Message-ID` de hasta 998 caracteres no
            # ASCII pasa el límite de una fila de índice btree (2704 bytes). Se busca con
            # `correspondence.common.with_message_ids`, que usa la misma expresión.
            models.Index(
                F("org"),
                MD5("message_id"),
                condition=~Q(message_id=""),
                name="communication_msgid_md5_idx",
            ),
            # C4a (⚑D25): "Mis pendientes" y el contador del menú.
            models.Index(
                fields=["project", "response_due_on"],
                condition=Q(
                    requires_response=True,
                    voided_at__isnull=True,
                    closed_without_response_at__isnull=True,
                ),
                name="communication_open_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.filing_number


class CommunicationRecipientEntity(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="recipient_entity_links"
    )
    entity = models.ForeignKey(
        CorrespondenceEntity, on_delete=models.PROTECT, related_name="received_links"
    )
    role = models.CharField(max_length=2, choices=RecipientRole.choices)
    #: Destinatario principal de una saliente: de él sale el plazo de la entidad (⚑D7).
    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = "communication_recipient_entity"
        constraints = [
            models.UniqueConstraint(
                fields=["communication", "entity"], name="comm_recipient_entity_uq"
            ),
            models.UniqueConstraint(
                fields=["communication"],
                condition=Q(is_primary=True),
                name="comm_recipient_one_primary",
            ),
            models.CheckConstraint(
                condition=Q(is_primary=False) | Q(role="to"), name="comm_recipient_primary_is_to"
            ),
        ]


class CommunicationRecipientContact(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="recipient_contact_links"
    )
    contact = models.ForeignKey(
        CorrespondenceContact, on_delete=models.PROTECT, related_name="received_links"
    )
    role = models.CharField(max_length=2, choices=RecipientRole.choices)

    class Meta:
        db_table = "communication_recipient_contact"
        constraints = [
            models.UniqueConstraint(
                fields=["communication", "contact"], name="comm_recipient_contact_uq"
            ),
        ]


class CommunicationResponse(OrgScopedModel):
    """`response` responde a `request` (spec 1.3). Las reglas de proyecto, sentido y respuesta
    requerida las comprueba el servicio."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="response_links"
    )
    response = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="request_links"
    )
    created_by = _author("ligó")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communication_response"
        constraints = [
            models.UniqueConstraint(
                fields=["request", "response"], name="communication_response_uq"
            ),
            models.CheckConstraint(
                condition=~Q(request=F("response")), name="communication_response_not_self"
            ),
        ]


class CommunicationFile(OrgScopedModel):
    """Soporte inmutable de una comunicación (spec 1.3): el original y sus anexos."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    communication = models.ForeignKey(Communication, on_delete=models.PROTECT, related_name="files")
    blob = models.ForeignKey("core.Blob", on_delete=models.PROTECT, related_name="+")
    role = models.CharField(max_length=10, choices=FileRole.choices)
    #: El nombre que traía (solo para mostrarlo; la descarga usa uno generado, ⚑D9).
    file_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120, blank=True)
    size = models.PositiveBigIntegerField()
    created_by = _author("subió")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communication_file"
        ordering = ["created_at", "file_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["communication"],
                condition=Q(role="original"),
                name="communication_one_original",
            ),
            models.CheckConstraint(condition=Q(size__gte=1), name="communication_file_size"),
        ]


class CommunicationFormToken(OrgScopedModel):
    """El `nonce` de un formulario de radicación ya usado (⚑D8, como `CostImportToken`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nonce = models.CharField(max_length=64, unique=True)
    used_by = _author("radicó")
    used_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communication_form_token"


class CorrespondenceSettings(OrgScopedModel):
    """Seguimiento de la organización (C4a, spec 1.3). Se crea la primera vez que se guarda;
    sin fila valen los valores por defecto (`followup_rules.FollowupSettings`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead_business_days = models.PositiveSmallIntegerField(
        default=3, verbose_name="anticipación (días hábiles)"
    )
    escalate_after_business_days = models.PositiveSmallIntegerField(
        default=3, verbose_name="escalar a los Gestores tras (días hábiles de atraso)"
    )
    stale_after_business_days = models.PositiveSmallIntegerField(
        default=30, verbose_name="sacar de las secciones tras (días hábiles de atraso)"
    )
    updated_by = _author("editó")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "correspondence_settings"
        verbose_name = "seguimiento de correspondencia"
        verbose_name_plural = "seguimiento de correspondencia"
        constraints = [
            models.UniqueConstraint(fields=["org"], name="correspondence_settings_org_uq"),
            models.CheckConstraint(
                condition=Q(lead_business_days__gte=1, lead_business_days__lte=15),
                name="correspondence_settings_lead_range",
            ),
            models.CheckConstraint(
                condition=Q(
                    escalate_after_business_days__gte=1, escalate_after_business_days__lte=30
                ),
                name="correspondence_settings_escalate_range",
            ),
            models.CheckConstraint(
                condition=Q(stale_after_business_days__gte=10, stale_after_business_days__lte=120),
                name="correspondence_settings_stale_range",
            ),
            models.CheckConstraint(
                condition=Q(stale_after_business_days__gt=F("escalate_after_business_days")),
                name="correspondence_settings_stale_after_escalate",
            ),
        ]


class ProjectCorrespondenceSettings(OrgScopedModel):
    """Configuración de correspondencia de una obra (C4a, spec 1.2). Aparte de `Project` para
    no tocar un modelo de todos los módulos; C4b suma aquí la de entregables."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.OneToOneField("core.Project", on_delete=models.PROTECT, related_name="+")
    default_assignee = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="responsable por defecto",
    )
    updated_by = _author("editó")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_correspondence_settings"
        verbose_name = "configuración de correspondencia de la obra"
        verbose_name_plural = "configuración de correspondencia de las obras"


class DeliverableOrigin(models.TextChoices):
    """C4b (⚑D4): no se elige; sale de dónde se creó."""

    CONTRACT = "contract", "Contractual"
    REQUEST = "request", "Pedido en una comunicación"


class DeliverableDirection(models.TextChoices):
    """C4b (⚑D3): los valores de la spec con palabras de obra."""

    OUT = "OUT", "Lo entregamos nosotros"
    IN = "IN", "Nos lo entregan"


class SeriesFrequency(models.TextChoices):
    WEEKLY = "weekly", "Semanal"
    MONTHLY = "monthly", "Mensual"
    EVERY_N_DAYS = "every_n_days", "Cada N días"


class BusinessDayAdjust(models.TextChoices):
    NEXT = "next", "Al día hábil siguiente"
    PREVIOUS = "previous", "Al día hábil anterior"
    NONE = "none", "Dejarla en ese día"


def _closing_ok(at: str, by: str, reason: str, name: str) -> models.CheckConstraint:
    """Las tres nulas o vacías, o las tres con un motivo de 10 caracteres o más (C4b)."""
    return models.CheckConstraint(
        condition=Q(**{f"{at}__isnull": True, f"{by}__isnull": True, reason: ""})
        | (
            Q(**{f"{at}__isnull": False, f"{by}__isnull": False})
            & Q(GreaterThanOrEqual(Length(reason), MIN_DELIVERABLE_REASON))
        ),
        name=name,
    )


def _choice(field: str, choices: type[models.TextChoices], name: str) -> models.CheckConstraint:
    return models.CheckConstraint(condition=Q(**{f"{field}__in": choices.values}), name=name)


class DeliverableCounter(OrgScopedModel):
    """Consecutivo `ENT-NNNN` de la obra (C4b, ⚑D9). Se toma con `select_for_update` después
    del bloqueo del proyecto."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    last_number = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        db_table = "deliverable_counter"
        constraints = [
            models.UniqueConstraint(fields=["project"], name="deliverable_counter_uq"),
        ]


class DeliverableSeries(OrgScopedModel):
    """Plantilla de entregables que se repiten (C4b, spec 1.3). Sus ocurrencias se crean de una
    vez (`deliverable_series.create_series`). Siempre contractual (⚑D13)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=300, verbose_name="qué hay que entregar")
    description = models.TextField(blank=True, default="", db_default="")
    direction = models.CharField(
        max_length=3, choices=DeliverableDirection.choices, verbose_name="quién entrega"
    )
    counterpart_entity = models.ForeignKey(
        CorrespondenceEntity, on_delete=models.PROTECT, related_name="+"
    )
    expected_type = models.ForeignKey(
        CommunicationType, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    contract_reference = models.CharField(max_length=200, blank=True, default="", db_default="")
    assignee = models.ForeignKey(
        "core.AppUser", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    task = models.ForeignKey(
        "core.Task", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    frequency = models.CharField(max_length=14, choices=SeriesFrequency.choices)
    interval = models.PositiveSmallIntegerField(default=1, db_default=1)
    #: La mensual: 1 a 31 o 0 (el último). Nulo en las demás.
    day_of_month = models.PositiveSmallIntegerField(null=True, blank=True)
    #: La semanal: 0 (lunes) a 6. Nulo en las demás.
    weekday = models.PositiveSmallIntegerField(null=True, blank=True)
    start_on = models.DateField(verbose_name="primera entrega")
    end_on = models.DateField(null=True, blank=True, verbose_name="hasta")
    count = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="entregas")
    business_day_adjust = models.CharField(
        max_length=10,
        choices=BusinessDayAdjust.choices,
        default=BusinessDayAdjust.NEXT,
        db_default=BusinessDayAdjust.NEXT,
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = _author("canceló", null=True)
    cancel_reason = models.CharField(max_length=500, blank=True, default="", db_default="")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "deliverable_series"
        verbose_name = "serie de entregables"
        verbose_name_plural = "series de entregables"
        constraints = [
            _choice("direction", DeliverableDirection, "deliverable_series_direction"),
            _choice("frequency", SeriesFrequency, "deliverable_series_frequency"),
            _choice("business_day_adjust", BusinessDayAdjust, "deliverable_series_adjust"),
            models.CheckConstraint(
                condition=Q(end_on__isnull=False, count__isnull=True)
                | Q(end_on__isnull=True, count__isnull=False),
                name="deliverable_series_end_or_count",
            ),
            models.CheckConstraint(
                condition=Q(end_on__isnull=True) | Q(end_on__gte=F("start_on")),
                name="deliverable_series_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(count__isnull=True) | Q(count__gte=1, count__lte=60),
                name="deliverable_series_count_range",
            ),
            models.CheckConstraint(
                condition=Q(frequency__in=["weekly", "monthly"], interval__gte=1, interval__lte=12)
                | Q(frequency="every_n_days", interval__gte=1, interval__lte=365),
                name="deliverable_series_interval_range",
            ),
            # Los `isnull=False` no sobran: en SQL, `NULL >= 0` es `NULL` y el `CHECK` lo deja
            # pasar (la misma trampa que `_pair_ok` de C1).
            models.CheckConstraint(
                condition=Q(
                    frequency="monthly",
                    day_of_month__isnull=False,
                    day_of_month__gte=0,
                    day_of_month__lte=31,
                )
                | (~Q(frequency="monthly") & Q(day_of_month__isnull=True)),
                name="deliverable_series_day_of_month",
            ),
            models.CheckConstraint(
                condition=Q(
                    frequency="weekly", weekday__isnull=False, weekday__gte=0, weekday__lte=6
                )
                | (~Q(frequency="weekly") & Q(weekday__isnull=True)),
                name="deliverable_series_weekday",
            ),
            _closing_ok(
                "cancelled_at", "cancelled_by", "cancel_reason", "deliverable_series_cancel_ok"
            ),
        ]

    def __str__(self) -> str:
        return self.title


class Deliverable(OrgScopedModel):
    """Algo que hay que entregar en una fecha (C4b, spec 1.1). El estado no se guarda: se deriva
    de las entregas (`deliverable_rules.derive_state`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project", on_delete=models.PROTECT, related_name="deliverables"
    )
    #: `ENT-NNNN`, por obra. No se modifica nunca.
    code = models.CharField(max_length=20, verbose_name="código")
    title = models.CharField(max_length=300, verbose_name="qué hay que entregar")
    description = models.TextField(blank=True, default="", db_default="")
    origin = models.CharField(max_length=10, choices=DeliverableOrigin.choices)
    source_communication = models.ForeignKey(
        Communication,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="requested_deliverables",
    )
    direction = models.CharField(
        max_length=3, choices=DeliverableDirection.choices, verbose_name="quién entrega"
    )
    counterpart_entity = models.ForeignKey(
        CorrespondenceEntity, on_delete=models.PROTECT, related_name="+"
    )
    #: Solo orienta: el radicado que lo cumple puede ser de otro tipo (spec 1.1).
    expected_type = models.ForeignKey(
        CommunicationType, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    contract_reference = models.CharField(max_length=200, blank=True, default="", db_default="")
    assignee = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="responsable",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    due_on = models.DateField(verbose_name="fecha de entrega")
    #: La primera fecha; no cambia al reprogramar (spec 1.1).
    baseline_due_on = models.DateField(verbose_name="fecha inicial")
    task = models.ForeignKey(
        "core.Task", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    series = models.ForeignKey(
        DeliverableSeries,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="occurrences",
    )
    #: El lugar de la ocurrencia en la regla de su serie (1, 2, …): editar la serie empareja
    #: cada lugar con su fecha nueva (revisión de C4b, I1). Nulo en un entregable suelto.
    series_index = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    #: La ocurrencia se cambió a mano: editar la serie ya no la toca (spec 1.3, ⚑D17).
    detached = models.BooleanField(default=False, db_default=False, editable=False)
    waived_at = models.DateTimeField(null=True, blank=True)
    waived_by = _author("cerró sin entrega", null=True)
    waived_reason = models.CharField(max_length=500, blank=True, default="", db_default="")
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = _author("anuló", null=True)
    void_reason = models.CharField(max_length=500, blank=True, default="", db_default="")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "deliverable"
        ordering = ["due_on", "code"]
        verbose_name = "entregable"
        verbose_name_plural = "entregables"
        constraints = [
            models.UniqueConstraint(fields=["project", "code"], name="deliverable_code_uq"),
            _choice("origin", DeliverableOrigin, "deliverable_origin"),
            _choice("direction", DeliverableDirection, "deliverable_direction"),
            models.CheckConstraint(
                condition=Q(origin="contract", source_communication__isnull=True)
                | Q(origin="request", source_communication__isnull=False),
                name="deliverable_origin_source",
            ),
            models.CheckConstraint(
                condition=Q(due_on__lte=F("baseline_due_on") + MAX_DELIVERABLE_SHIFT),
                name="deliverable_due_within_ten_years",
            ),
            models.CheckConstraint(
                condition=Q(waived_at__isnull=True) | Q(voided_at__isnull=True),
                name="deliverable_waived_or_voided",
            ),
            _closing_ok("waived_at", "waived_by", "waived_reason", "deliverable_waive_ok"),
            _closing_ok("voided_at", "voided_by", "void_reason", "deliverable_void_ok"),
            models.UniqueConstraint(
                fields=["series", "series_index"], name="deliverable_series_index_uq"
            ),
            models.CheckConstraint(
                condition=Q(series__isnull=True, series_index__isnull=True)
                | Q(series__isnull=False, series_index__isnull=False, series_index__gte=1),
                name="deliverable_series_index_ok",
            ),
        ]
        indexes = [
            # "Mis pendientes", el contador y el calendario (⚑D19).
            models.Index(
                fields=["project", "due_on"],
                condition=Q(voided_at__isnull=True, waived_at__isnull=True),
                name="deliverable_open_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.title}"


class DeliverableSubmission(OrgScopedModel):
    """El radicado con que se cumple un entregable (C4b, spec 1.2). Puede haber varias (una
    parcial y la completa); una comunicación puede cumplir varios. Desligar la borra y queda en
    la auditoría."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deliverable = models.ForeignKey(
        Deliverable, on_delete=models.PROTECT, related_name="submissions"
    )
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="deliverable_links"
    )
    linked_by = _author("ligó")
    linked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "deliverable_submission"
        constraints = [
            models.UniqueConstraint(
                fields=["deliverable", "communication"], name="deliverable_submission_uq"
            ),
        ]
