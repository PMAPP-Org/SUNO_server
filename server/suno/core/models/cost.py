"""Libro de costos del proyecto (costos, pieza 6a).

Diseño: plans/2026-11-12-costos-pieza6a-costo-real-design.md, sección 1.

- `CostEntry`: un movimiento del libro. Nace en borrador; se aprueba o se rechaza (con
  motivo). Solo cuenta lo aprobado. Lo aprobado no se edita ni se borra: se reversa con otro
  movimiento, aprobado y de signo contrario, en la fecha del reverso.
- `CostEntryItem`: los ítems de un movimiento `item` (uno) o `selection` (dos o más del mismo
  capítulo), por su identidad estable (`BudgetItem`), no por versión.

El acta (6b) y la compra, el corte o el ajuste (6c) que lo generaron se guardan como origen;
la planilla de tareo (6d) también.

El valor lleva IVA incluido, como los precios del presupuesto.
"""

from __future__ import annotations

import uuid
from itertools import combinations

from django.db import models

from .base import OrgScopedModel


class CostKind(models.TextChoices):
    MATERIALS = "materials", "Materiales"
    LABOR = "labor", "Mano de obra"
    PAYROLL = "payroll", "Nómina"
    SUBCONTRACT = "subcontract", "Subcontrato"
    RENTED_EQUIPMENT = "rented_equipment", "Equipo alquilado"
    OTHER = "other", "Otros gastos"


class CostDocumentType(models.TextChoices):
    INVOICE = "invoice", "Factura"
    COLLECTION_ACCOUNT = "collection_account", "Cuenta de cobro"
    PAYROLL = "payroll", "Nómina"
    RECEIPT = "receipt", "Recibo"
    CERTIFICATE = "certificate", "Acta de avance"
    CONSUMPTION_CUT = "consumption_cut", "Corte de consumos"
    INVENTORY_COUNT = "inventory_count", "Inventario físico"
    TIMESHEET = "timesheet", "Planilla de tareo"
    OTHER = "other", "Otro"


class CostScope(models.TextChoices):
    INDIRECT = "indirect", "Indirecto (proyecto)"
    ITEM = "item", "Un ítem"
    CHAPTER = "chapter", "Un capítulo completo"
    SELECTION = "selection", "Ítems de un capítulo"


class CostStatus(models.TextChoices):
    DRAFT = "draft", "Borrador"
    APPROVED = "approved", "Aprobado"
    REJECTED = "rejected", "Rechazado"


#: Los documentos que escriben movimientos del libro (6b, 6c y 6d). Un movimiento con uno de
#: ellos no se edita ni se reversa desde el libro: se anula el documento.
ORIGIN_FIELDS = (
    "certificate",
    "material_purchase",
    "consumption_cut",
    "inventory_adjustment",
    "timesheet",
)


def _at_most_one_origin() -> models.Q:
    condition = models.Q()
    for first, second in combinations(ORIGIN_FIELDS, 2):
        condition &= models.Q(**{f"{first}__isnull": True}) | models.Q(
            **{f"{second}__isnull": True}
        )
    return condition


class CostEntry(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project",
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="proyecto",
    )
    #: Fecha de causación: define el periodo del control.
    incurred_on = models.DateField(verbose_name="fecha de causación")
    #: Costos, pieza 7a: la fecha original cuando el movimiento se corrió a un mes abierto
    #: porque el suyo estaba cerrado ("tardío"). Nula cuando coincide con `incurred_on`.
    document_date = models.DateField(null=True, blank=True, verbose_name="fecha del documento")
    kind = models.CharField(max_length=24, choices=CostKind.choices, verbose_name="tipo")
    description = models.CharField(max_length=300, verbose_name="descripción")
    #: Con IVA incluido. Negativo solo en un reverso.
    amount = models.DecimalField(max_digits=18, decimal_places=2, verbose_name="valor")
    third_party = models.CharField(max_length=200, blank=True, verbose_name="tercero")
    document_type = models.CharField(
        max_length=24, choices=CostDocumentType.choices, verbose_name="tipo de documento"
    )
    document_number = models.CharField(max_length=80, blank=True, verbose_name="número")
    scope = models.CharField(max_length=12, choices=CostScope.choices, verbose_name="asignación")
    #: `chapter`/`selection`: el capítulo asignado. `item`: el capítulo padre del ítem en la
    #: versión vigente al registrarlo (su capítulo de origen). `indirect`: nulo.
    chapter = models.ForeignKey(
        "core.BudgetItem",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="capítulo",
    )
    items = models.ManyToManyField(
        "core.BudgetItem",
        through="CostEntryItem",
        related_name="cost_entries",
        verbose_name="ítems",
    )
    task = models.ForeignKey(
        "core.Task",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="tarea",
    )
    status = models.CharField(
        max_length=10,
        choices=CostStatus.choices,
        default=CostStatus.DRAFT,
        verbose_name="estado",
    )
    created_by = models.ForeignKey(
        "core.AppUser", on_delete=models.PROTECT, related_name="+", verbose_name="registró"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = models.ForeignKey(
        "core.AppUser", on_delete=models.PROTECT, related_name="+", verbose_name="modificó"
    )
    updated_at = models.DateTimeField(auto_now=True)
    decided_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="aprobó o rechazó",
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    #: Motivo del rechazo o del reverso.
    decision_note = models.CharField(max_length=500, blank=True, verbose_name="motivo")
    #: El movimiento que este anula. Uno a uno: un movimiento se reversa una sola vez.
    reverses = models.OneToOneField(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="reversal",
        verbose_name="reverso de",
    )
    #: Soporte (módulo de adjuntos). Obligatorio para aprobar; un reverso no lleva.
    attachment = models.ForeignKey(
        "core.Blob",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="soporte",
    )
    attachment_name = models.CharField(max_length=200, blank=True, verbose_name="archivo")
    #: El acta de contrato que lo generó (pieza 6b). No se edita ni se reversa desde el libro:
    #: se anula el acta.
    certificate = models.ForeignKey(
        "core.ContractCertificate",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="acta",
    )
    #: Pieza 6c: la compra directa, el corte de consumos o el ajuste de inventario que lo
    #: generó. Tampoco se reversan desde el libro: se anula el documento.
    material_purchase = models.ForeignKey(
        "core.MaterialPurchase",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="compra",
    )
    consumption_cut = models.ForeignKey(
        "core.ConsumptionCut",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="corte",
    )
    inventory_adjustment = models.ForeignKey(
        "core.InventoryAdjustment",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="ajuste",
    )

    #: Pieza 6d: la planilla de tareo aprobada que lo generó (un movimiento por destino). Se
    #: anula la planilla, no el movimiento.
    timesheet = models.ForeignKey(
        "core.Timesheet",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cost_entries",
        verbose_name="planilla de tareo",
    )

    class Meta:
        db_table = "cost_entry"
        ordering = ["-incurred_on", "-created_at"]
        verbose_name = "movimiento de costo"
        verbose_name_plural = "movimientos de costo"
        indexes = [
            models.Index(fields=["org", "project", "incurred_on"], name="cost_entry_day_idx"),
            models.Index(fields=["org", "project", "status"], name="cost_entry_status_idx"),
            models.Index(
                fields=["project", "document_date"],
                condition=models.Q(document_date__isnull=False),
                name="cost_entry_late_idx",
            ),
        ]
        constraints = [
            # Pieza 6c: un corte escribe el neto de un destino, que puede ser negativo (se
            # devolvió en el periodo material que salió en un corte anterior).
            models.CheckConstraint(
                condition=models.Q(reverses__isnull=True, amount__gt=0)
                | models.Q(reverses__isnull=False, amount__lt=0)
                | (models.Q(consumption_cut__isnull=False) & ~models.Q(amount=0)),
                name="cost_entry_amount_sign",
            ),
            models.CheckConstraint(
                condition=models.Q(status="draft", decided_by__isnull=True, decided_at__isnull=True)
                | models.Q(
                    status__in=["approved", "rejected"],
                    decided_by__isnull=False,
                    decided_at__isnull=False,
                ),
                name="cost_entry_decision_pair",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="approved")
                | models.Q(reverses__isnull=False)
                | (
                    models.Q(attachment__isnull=False)
                    & ~models.Q(decided_by=models.F("created_by"))
                    & ~models.Q(decided_by=models.F("updated_by"))
                ),
                name="cost_entry_approval_ok",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="rejected") | ~models.Q(decision_note=""),
                name="cost_entry_rejection_note",
            ),
            models.CheckConstraint(
                condition=models.Q(reverses__isnull=True) | models.Q(status="approved"),
                name="cost_entry_reversal_approved",
            ),
            models.CheckConstraint(
                condition=models.Q(scope="indirect", chapter__isnull=True, task__isnull=True)
                | models.Q(scope="item")
                | models.Q(scope__in=["chapter", "selection"], chapter__isnull=False),
                name="cost_entry_scope_fields",
            ),
            models.CheckConstraint(
                condition=_at_most_one_origin(), name="cost_entry_single_origin"
            ),
            models.CheckConstraint(
                condition=models.Q(document_date__isnull=True)
                | models.Q(document_date__lt=models.F("incurred_on")),
                name="cost_entry_document_date_before",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.incurred_on}:{self.description}"

    @property
    def from_document(self) -> bool:
        """Viene de un acta, una compra, un corte, un ajuste o una planilla de tareo."""
        return any(getattr(self, f"{field}_id") is not None for field in ORIGIN_FIELDS)

    @property
    def is_late(self) -> bool:
        """Se corrió al primer día abierto porque su mes estaba cerrado (pieza 7a)."""
        return self.document_date is not None


class CostEntryItem(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entry = models.ForeignKey(CostEntry, on_delete=models.CASCADE, related_name="item_links")
    item = models.ForeignKey("core.BudgetItem", on_delete=models.PROTECT, related_name="cost_links")

    class Meta:
        db_table = "cost_entry_item"
        constraints = [
            models.UniqueConstraint(fields=["entry", "item"], name="cost_entry_item_uq"),
        ]


class CostImportToken(OrgScopedModel):
    """Una vista previa de importación ya cargada. Su `nonce` va firmado en la vista previa y es
    único: cargar la misma vista previa otra vez (doble clic, volver atrás) no duplica nada."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nonce = models.CharField(max_length=64, unique=True)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    applied_by = models.ForeignKey("core.AppUser", on_delete=models.PROTECT, related_name="+")
    applied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "cost_import_token"
        verbose_name = "importación de costos aplicada"
        verbose_name_plural = "importaciones de costos aplicadas"
