"""Catálogos base del inventario especializado para obra.

Este módulo contiene únicamente datos maestros. Los saldos nunca vivirán en
estas tablas: la siguiente fase los derivará de un libro mayor inmutable. Así
se puede corregir un catálogo sin convertirlo accidentalmente en la fuente de
verdad de las existencias.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F
from django.db.models.functions import Lower

from .base import (
    LAT_MAX,
    LAT_MIN,
    LON_MAX,
    LON_MIN,
    OrgScopedModel,
    finite_q,
    lat_validators,
    lon_validators,
)

catalog_code = RegexValidator(
    regex=r"^[A-Z0-9][A-Z0-9._-]*$",
    message="Use letras mayúsculas, números, punto, guion o guion bajo.",
)
category_prefix = RegexValidator(
    regex=r"^[A-Z0-9]{2,6}$",
    message="Use entre 2 y 6 letras mayúsculas o números.",
)

#: Tope de niveles que se recorren al buscar ciclos en una jerarquía.
MAX_HIERARCHY_DEPTH = 64


def creates_cycle(instance: models.Model) -> bool:
    """¿Colgar ``instance`` de su ``parent`` cierra un ciclo (A→B→A, A→B→C→A…)?

    Sube por los superiores ya guardados desde el nuevo padre. Si en el camino aparece
    la propia fila, el cambio dejaría la jerarquía sin raíz. Una cadena más larga que
    ``MAX_HIERARCHY_DEPTH`` también se rechaza: no hay obra con tantos niveles.
    """
    parent_id = getattr(instance, "parent_id", None)
    if parent_id is None:
        return False
    manager = type(instance)._base_manager
    seen: set = set()
    current = parent_id
    for _ in range(MAX_HIERARCHY_DEPTH):
        if current is None:
            return False
        if current == instance.pk or current in seen:
            return True
        seen.add(current)
        current = manager.filter(pk=current).values_list("parent_id", flat=True).first()
    return True


class ImmutableMovementError(Exception):
    """Un asiento del libro de inventario no se modifica ni se borra: se reversa."""


class InventoryTrackingMode(models.TextChoices):
    QUANTITY = "quantity", "Por cantidad"
    LOT = "lot", "Por lote"
    SERIAL = "serial", "Por serial"


class InventoryAliasKind(models.TextChoices):
    BARCODE = "barcode", "Código de barras"
    MANUFACTURER = "manufacturer", "Código del fabricante"
    SUPPLIER = "supplier", "Código del proveedor"


class InventorySupplierStatus(models.TextChoices):
    DRAFT = "draft", "Por revisar"
    APPROVED = "approved", "Habilitado"
    SUSPENDED = "suspended", "Suspendido"


class InventorySiteType(models.TextChoices):
    WAREHOUSE = "warehouse", "Bodega"
    STOCKPILE = "stockpile", "Acopio"
    WORK_FRONT = "work_front", "Frente de obra"
    INSTALLATION = "installation", "Punto de instalación"
    MOBILE = "mobile", "Ubicación móvil"
    QUARANTINE = "quarantine", "Cuarentena"
    INTERNAL = "internal", "Zona interna"


class InventoryAssetStatus(models.TextChoices):
    ACTIVE = "active", "Disponible"
    IN_USE = "in_use", "En uso"
    DAMAGED = "damaged", "Dañado"
    LOST = "lost", "Perdido"
    REPAIR = "repair", "En reparación"
    RETIRED = "retired", "Retirado"


class InventoryRequestStatus(models.TextChoices):
    SUBMITTED = "submitted", "Solicitada"
    APPROVED = "approved", "Aprobada"
    REJECTED = "rejected", "Rechazada"
    DISPATCHED = "dispatched", "Despachada"
    RECEIVED = "received", "Recibida en frente"
    CANCELLED = "cancelled", "Cancelada"


class InventoryMovementType(models.TextChoices):
    RECEIPT = "receipt", "Ingreso"
    TRANSFER = "transfer", "Traslado"
    ISSUE = "issue", "Salida a consumo"
    RETURN = "return", "Devolución"
    ADJUSTMENT = "adjustment", "Ajuste"


class InventoryCategory(OrgScopedModel):
    """Familia jerárquica de artículos y prefijo de su código visible."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
        verbose_name="categoría superior",
    )
    name = models.CharField(max_length=120, verbose_name="nombre")
    code_prefix = models.CharField(
        max_length=6,
        validators=[category_prefix],
        verbose_name="prefijo de código",
    )
    active = models.BooleanField(default=True, verbose_name="activa")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_category"
        ordering = ["name"]
        verbose_name = "categoría de inventario"
        verbose_name_plural = "categorías de inventario"
        constraints = [
            models.UniqueConstraint(
                Lower("code_prefix"),
                "org",
                name="inventory_category_org_prefix_uq",
            ),
            models.UniqueConstraint(
                Lower("name"),
                "org",
                "parent",
                name="inventory_category_sibling_name_uq",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=~models.Q(parent=F("id")),
                name="inventory_category_not_self_parent",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.code_prefix = self.code_prefix.strip().upper()
        errors: dict[str, str] = {}
        if self.parent_id:
            if self.parent_id == self.pk:
                errors["parent"] = "Una categoría no puede contenerse a sí misma."
            elif self.org_id and self.parent.org_id != self.org_id:
                errors["parent"] = "La categoría superior debe pertenecer a la organización."
            elif creates_cycle(self):
                errors["parent"] = "La categoría superior no puede ser una de sus subcategorías."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.code_prefix} · {self.name}"


class InventoryUnit(OrgScopedModel):
    """Unidad de medida reutilizable por los artículos de una organización."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=12, validators=[catalog_code], verbose_name="código")
    name = models.CharField(max_length=60, verbose_name="nombre")
    symbol = models.CharField(max_length=12, verbose_name="símbolo")
    decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MaxValueValidator(6)],
        verbose_name="decimales",
    )
    active = models.BooleanField(default=True, verbose_name="activa")

    class Meta:
        db_table = "inventory_unit"
        ordering = ["name"]
        verbose_name = "unidad de inventario"
        verbose_name_plural = "unidades de inventario"
        constraints = [
            models.UniqueConstraint(
                Lower("code"),
                "org",
                name="inventory_unit_org_code_uq",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.code = self.code.strip().upper()
        self.symbol = self.symbol.strip()

    def __str__(self) -> str:
        return self.symbol


class InventoryItem(OrgScopedModel):
    """Referencia controlada por cantidad, lote o unidad serializada."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sku = models.CharField(max_length=40, validators=[catalog_code], verbose_name="código")
    name = models.CharField(max_length=180, verbose_name="nombre")
    description = models.TextField(blank=True, verbose_name="descripción")
    category = models.ForeignKey(
        InventoryCategory,
        on_delete=models.PROTECT,
        related_name="items",
        verbose_name="categoría",
    )
    base_unit = models.ForeignKey(
        InventoryUnit,
        on_delete=models.PROTECT,
        related_name="base_items",
        verbose_name="unidad base",
    )
    tracking_mode = models.CharField(
        max_length=12,
        choices=InventoryTrackingMode.choices,
        default=InventoryTrackingMode.QUANTITY,
        verbose_name="control",
    )
    is_returnable = models.BooleanField(default=False, verbose_name="retornable")
    requires_expiry = models.BooleanField(default=False, verbose_name="controla vencimiento")
    photo_sha256 = models.CharField(max_length=64, blank=True, verbose_name="foto")
    active = models.BooleanField(default=True, verbose_name="activo")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_item"
        ordering = ["sku"]
        verbose_name = "artículo de inventario"
        verbose_name_plural = "artículos de inventario"
        constraints = [
            models.UniqueConstraint(
                Lower("sku"),
                "org",
                name="inventory_item_org_sku_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(requires_expiry=False)
                | models.Q(tracking_mode=InventoryTrackingMode.LOT),
                name="inventory_item_expiry_needs_lot",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.sku = self.sku.strip().upper()
        errors: dict[str, str] = {}
        if self.category_id and self.org_id and self.category.org_id != self.org_id:
            errors["category"] = "La categoría debe pertenecer a la organización."
        if self.base_unit_id and self.org_id and self.base_unit.org_id != self.org_id:
            errors["base_unit"] = "La unidad debe pertenecer a la organización."
        if self.requires_expiry and self.tracking_mode != InventoryTrackingMode.LOT:
            errors["requires_expiry"] = "El vencimiento requiere control por lote."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.sku} · {self.name}"


class InventoryItemUnit(OrgScopedModel):
    """Presentación alternativa y su factor exacto hacia la unidad base."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="alternate_units",
        verbose_name="artículo",
    )
    unit = models.ForeignKey(
        InventoryUnit,
        on_delete=models.PROTECT,
        related_name="item_conversions",
        verbose_name="unidad",
    )
    factor_to_base = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        verbose_name="factor a unidad base",
    )

    class Meta:
        db_table = "inventory_item_unit"
        ordering = ["item__sku", "unit__code"]
        verbose_name = "presentación de artículo"
        verbose_name_plural = "presentaciones de artículos"
        constraints = [
            models.UniqueConstraint(
                fields=["item", "unit"],
                name="inventory_item_unit_pair_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(factor_to_base__gt=0),
                name="inventory_item_unit_factor_positive",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.item_id and self.org_id and self.item.org_id != self.org_id:
            errors["item"] = "El artículo debe pertenecer a la organización."
        if self.unit_id and self.org_id and self.unit.org_id != self.org_id:
            errors["unit"] = "La unidad debe pertenecer a la organización."
        if self.item_id and self.unit_id and self.unit_id == self.item.base_unit_id:
            errors["unit"] = "La unidad base no necesita una conversión alternativa."
        if self.factor_to_base is not None and self.factor_to_base <= Decimal("0"):
            errors["factor_to_base"] = "El factor debe ser mayor que cero."
        if errors:
            raise ValidationError(errors)


class InventorySupplier(OrgScopedModel):
    """Proveedor general de materiales, herramientas o señalización."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=180, verbose_name="proveedor")
    tax_id = models.CharField(max_length=40, blank=True, verbose_name="NIT o documento")
    contact_name = models.CharField(max_length=120, blank=True, verbose_name="contacto")
    email = models.EmailField(blank=True, verbose_name="correo")
    phone = models.CharField(max_length=40, blank=True, verbose_name="teléfono")
    status = models.CharField(
        max_length=12,
        choices=InventorySupplierStatus.choices,
        default=InventorySupplierStatus.DRAFT,
        verbose_name="estado",
    )
    active = models.BooleanField(default=True, verbose_name="activo")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_supplier"
        ordering = ["name"]
        verbose_name = "proveedor de inventario"
        verbose_name_plural = "proveedores de inventario"
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "org",
                name="inventory_supplier_org_name_uq",
            ),
            models.UniqueConstraint(
                fields=["org", "tax_id"],
                condition=~models.Q(tax_id=""),
                name="inventory_supplier_org_tax_id_uq",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.tax_id = self.tax_id.strip().upper()

    def __str__(self) -> str:
        return self.name


class InventorySupplierItem(OrgScopedModel):
    """Presentación que un proveedor ofrece para una referencia."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    supplier = models.ForeignKey(
        InventorySupplier,
        on_delete=models.PROTECT,
        related_name="supplied_items",
        verbose_name="proveedor",
    )
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="supplier_offers",
        verbose_name="artículo",
    )
    supplier_sku = models.CharField(max_length=80, blank=True, verbose_name="código externo")
    pack_quantity = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        default=Decimal("1"),
        verbose_name="cantidad por presentación",
    )
    lead_time_days = models.PositiveIntegerField(default=0, verbose_name="plazo en días")
    reference_unit_cost = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0"))],
        verbose_name="costo de referencia",
    )
    active = models.BooleanField(default=True, verbose_name="activo")

    class Meta:
        db_table = "inventory_supplier_item"
        ordering = ["supplier__name", "item__sku"]
        verbose_name = "artículo de proveedor"
        verbose_name_plural = "artículos de proveedores"
        constraints = [
            models.UniqueConstraint(
                fields=["supplier", "item"],
                name="inventory_supplier_item_pair_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(pack_quantity__gt=0),
                name="inventory_supplier_item_pack_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(reference_unit_cost__isnull=True)
                | models.Q(reference_unit_cost__gte=0),
                name="inventory_supplier_item_cost_nonnegative",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.supplier_id and self.org_id and self.supplier.org_id != self.org_id:
            errors["supplier"] = "El proveedor debe pertenecer a la organización."
        if self.item_id and self.org_id and self.item.org_id != self.org_id:
            errors["item"] = "El artículo debe pertenecer a la organización."
        if self.pack_quantity is not None and self.pack_quantity <= Decimal("0"):
            errors["pack_quantity"] = "La presentación debe contener una cantidad positiva."
        if errors:
            raise ValidationError(errors)


class InventoryItemAlias(OrgScopedModel):
    """Código escaneable externo sin convertirlo en identidad del artículo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="aliases",
        verbose_name="artículo",
    )
    kind = models.CharField(max_length=16, choices=InventoryAliasKind.choices, verbose_name="tipo")
    value = models.CharField(max_length=120, verbose_name="código")
    supplier = models.ForeignKey(
        InventorySupplier,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="item_aliases",
        verbose_name="proveedor",
    )

    class Meta:
        db_table = "inventory_item_alias"
        ordering = ["value"]
        verbose_name = "código alterno de artículo"
        verbose_name_plural = "códigos alternos de artículos"
        constraints = [
            models.UniqueConstraint(
                Lower("value"),
                "org",
                "supplier",
                name="inventory_alias_source_value_uq",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(kind=InventoryAliasKind.SUPPLIER, supplier__isnull=False)
                    | (
                        ~models.Q(kind=InventoryAliasKind.SUPPLIER)
                        & models.Q(supplier__isnull=True)
                    )
                ),
                name="inventory_alias_supplier_pair",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.item_id and self.org_id and self.item.org_id != self.org_id:
            errors["item"] = "El artículo debe pertenecer a la organización."
        if self.supplier_id and self.org_id and self.supplier.org_id != self.org_id:
            errors["supplier"] = "El proveedor debe pertenecer a la organización."
        if self.kind == InventoryAliasKind.SUPPLIER and not self.supplier_id:
            errors["supplier"] = "Un código de proveedor debe indicar el proveedor."
        if self.kind != InventoryAliasKind.SUPPLIER and self.supplier_id:
            errors["supplier"] = "Solo los códigos de proveedor llevan proveedor."
        if errors:
            raise ValidationError(errors)


class InventorySite(OrgScopedModel):
    """Bodega, acopio, frente o sububicación usados como origen/destino."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40, validators=[catalog_code], verbose_name="código")
    name = models.CharField(max_length=160, verbose_name="nombre")
    site_type = models.CharField(
        max_length=16,
        choices=InventorySiteType.choices,
        verbose_name="tipo",
    )
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
        verbose_name="lugar superior",
    )
    project = models.ForeignKey(
        "core.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_sites",
        verbose_name="proyecto",
    )
    location_node = models.ForeignKey(
        "core.LocationNode",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_sites",
        verbose_name="ubicación del proyecto",
    )
    responsible = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_sites_responsible",
        verbose_name="responsable",
    )
    lat = models.FloatField(null=True, blank=True, validators=lat_validators())
    lon = models.FloatField(null=True, blank=True, validators=lon_validators())
    accuracy_m = models.FloatField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
        verbose_name="precisión GPS (m)",
    )
    holds_stock = models.BooleanField(default=True, verbose_name="mantiene existencias")
    active = models.BooleanField(default=True, verbose_name="activo")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_site"
        ordering = ["code"]
        verbose_name = "lugar de inventario"
        verbose_name_plural = "lugares de inventario"
        constraints = [
            models.UniqueConstraint(
                Lower("code"),
                "org",
                name="inventory_site_org_code_uq",
            ),
            models.CheckConstraint(
                condition=~models.Q(parent=F("id")),
                name="inventory_site_not_self_parent",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(lat__isnull=True, lon__isnull=True)
                    | models.Q(
                        lat__isnull=False,
                        lon__isnull=False,
                        lat__gte=LAT_MIN,
                        lat__lte=LAT_MAX,
                        lon__gte=LON_MIN,
                        lon__lte=LON_MAX,
                    )
                ),
                name="inventory_site_coordinates_pair_range",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(accuracy_m__isnull=True)
                    | (models.Q(accuracy_m__gte=0) & finite_q("accuracy_m"))
                ),
                name="inventory_site_accuracy_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "project", "active"], name="inventory_site_project_idx"),
        ]

    def clean(self) -> None:
        super().clean()
        self.code = self.code.strip().upper()
        errors: dict[str, str] = {}
        if (self.lat is None) != (self.lon is None):
            errors["lat"] = "Latitud y longitud deben registrarse juntas."
        if self.parent_id:
            if self.parent_id == self.pk:
                errors["parent"] = "Un lugar no puede contenerse a sí mismo."
            elif self.org_id and self.parent.org_id != self.org_id:
                errors["parent"] = "El lugar superior debe pertenecer a la organización."
            elif self.parent.project_id != self.project_id:
                errors["parent"] = "El lugar superior debe pertenecer al mismo proyecto."
            elif creates_cycle(self):
                errors["parent"] = "El lugar superior no puede ser uno de sus sublugares."
        # `self.org_id` puede faltar al validar: el admin la asigna después, en `save_model`.
        if self.project_id and self.org_id and self.project.org_id != self.org_id:
            errors["project"] = "El proyecto debe pertenecer a la organización."
        if self.location_node_id:
            if self.org_id and self.location_node.org_id != self.org_id:
                errors["location_node"] = "La ubicación debe pertenecer a la organización."
            elif self.location_node.project_id != self.project_id:
                errors["location_node"] = "La ubicación debe pertenecer al mismo proyecto."
        if self.responsible_id and self.org_id and self.responsible.org_id != self.org_id:
            errors["responsible"] = "El responsable debe pertenecer a la organización."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.code} · {self.name}"


class InventoryAsset(OrgScopedModel):
    """Unidad individual de un artículo controlado por serial/QR."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="assets",
        verbose_name="artículo",
    )
    serial = models.CharField(max_length=120, verbose_name="serial")
    status = models.CharField(
        max_length=12,
        choices=InventoryAssetStatus.choices,
        default=InventoryAssetStatus.ACTIVE,
        verbose_name="estado",
    )
    notes = models.CharField(max_length=300, blank=True, verbose_name="observaciones")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "inventory_asset"
        ordering = ["item__sku", "serial"]
        verbose_name = "unidad serializada"
        verbose_name_plural = "unidades serializadas"
        constraints = [
            models.UniqueConstraint(
                Lower("serial"),
                "item",
                "org",
                name="inventory_asset_item_serial_uq",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.item_id:
            if self.org_id and self.item.org_id != self.org_id:
                errors["item"] = "El artículo debe pertenecer a la organización."
            if self.item.tracking_mode != InventoryTrackingMode.SERIAL:
                errors["item"] = "Solo un artículo controlado por serial admite unidades."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.item.sku} · {self.serial}"


class InventoryMaterialRequest(OrgScopedModel):
    """Solicitud trazable desde una bodega o acopio hacia un frente de obra."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=32, validators=[catalog_code], verbose_name="número")
    project = models.ForeignKey(
        "core.Project",
        on_delete=models.PROTECT,
        related_name="inventory_requests",
        verbose_name="proyecto",
    )
    task = models.ForeignKey(
        "core.Task",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_requests",
        verbose_name="actividad / EDT",
    )
    source_site = models.ForeignKey(
        InventorySite,
        on_delete=models.PROTECT,
        related_name="outgoing_requests",
        verbose_name="origen",
    )
    destination_site = models.ForeignKey(
        InventorySite,
        on_delete=models.PROTECT,
        related_name="incoming_requests",
        verbose_name="destino",
    )
    requester = models.ForeignKey(
        "core.AppUser",
        on_delete=models.PROTECT,
        related_name="inventory_requests",
        verbose_name="solicitante",
    )
    purpose = models.CharField(max_length=240, verbose_name="uso previsto")
    needed_by = models.DateField(verbose_name="fecha requerida")
    notes = models.TextField(blank=True, verbose_name="observaciones")
    status = models.CharField(
        max_length=16,
        choices=InventoryRequestStatus.choices,
        default=InventoryRequestStatus.SUBMITTED,
        verbose_name="estado",
    )
    approved_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_requests_approved",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_requests_rejected",
    )
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    dispatched_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_requests_dispatched",
    )
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="inventory_requests_received",
    )
    received_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "inventory_material_request"
        ordering = ["-created_at"]
        verbose_name = "solicitud de insumos"
        verbose_name_plural = "solicitudes de insumos"
        constraints = [
            models.UniqueConstraint(
                Lower("reference"),
                "org",
                name="inventory_request_org_reference_uq",
            ),
            models.CheckConstraint(
                condition=~models.Q(source_site=F("destination_site")),
                name="inventory_request_sites_differ",
            ),
        ]
        indexes = [
            models.Index(
                fields=["org", "status", "created_at"],
                name="inventory_request_status_idx",
            ),
            models.Index(
                fields=["org", "project", "needed_by"],
                name="inventory_request_project_idx",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        self.reference = self.reference.strip().upper()
        errors: dict[str, str] = {}
        if self.project_id and self.project.org_id != self.org_id:
            errors["project"] = "El proyecto debe pertenecer a la organización."
        if self.task_id and (
            self.task.org_id != self.org_id or self.task.project_id != self.project_id
        ):
            errors["task"] = "La actividad debe pertenecer al proyecto seleccionado."
        for field in ("source_site", "destination_site"):
            site = getattr(self, field, None)
            if site and (
                site.org_id != self.org_id
                or (site.project_id is not None and site.project_id != self.project_id)
            ):
                errors[field] = "El lugar debe pertenecer al proyecto o ser organizacional."
        if self.source_site_id and self.source_site_id == self.destination_site_id:
            errors["destination_site"] = "El destino debe ser diferente del origen."
        if self.requester_id and self.requester.org_id != self.org_id:
            errors["requester"] = "El solicitante debe pertenecer a la organización."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        return f"{self.reference} · {self.project.name}"


class InventoryRequestLine(OrgScopedModel):
    """Cantidad solicitada y aprobada de un artículo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    material_request = models.ForeignKey(
        InventoryMaterialRequest,
        on_delete=models.PROTECT,
        related_name="lines",
        verbose_name="solicitud",
    )
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="request_lines",
        verbose_name="artículo",
    )
    requested_quantity = models.DecimalField(max_digits=18, decimal_places=6)
    approved_quantity = models.DecimalField(
        max_digits=18,
        decimal_places=6,
        null=True,
        blank=True,
    )

    class Meta:
        db_table = "inventory_request_line"
        ordering = ["item__sku"]
        verbose_name = "línea de solicitud"
        verbose_name_plural = "líneas de solicitud"
        constraints = [
            models.UniqueConstraint(
                fields=["material_request", "item"],
                name="inventory_request_line_item_uq",
            ),
            models.CheckConstraint(
                condition=models.Q(requested_quantity__gt=0),
                name="inventory_request_qty_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(approved_quantity__isnull=True)
                | models.Q(approved_quantity__gt=0),
                name="inventory_request_approved_qty_positive",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.material_request_id and self.material_request.org_id != self.org_id:
            errors["material_request"] = "La solicitud debe pertenecer a la organización."
        if self.item_id and self.item.org_id != self.org_id:
            errors["item"] = "El artículo debe pertenecer a la organización."
        if self.requested_quantity is not None and self.requested_quantity <= 0:
            errors["requested_quantity"] = "La cantidad debe ser mayor que cero."
        if self.approved_quantity is not None and self.approved_quantity <= 0:
            errors["approved_quantity"] = "La cantidad aprobada debe ser mayor que cero."
        if errors:
            raise ValidationError(errors)


class InventoryMovement(OrgScopedModel):
    """Asiento inmutable del libro de inventario; los saldos se derivan de aquí."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    movement_type = models.CharField(max_length=16, choices=InventoryMovementType.choices)
    item = models.ForeignKey(
        InventoryItem,
        on_delete=models.PROTECT,
        related_name="movements",
        verbose_name="artículo",
    )
    quantity = models.DecimalField(max_digits=18, decimal_places=6)
    from_site = models.ForeignKey(
        InventorySite,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_outflows",
        verbose_name="origen",
    )
    to_site = models.ForeignKey(
        InventorySite,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="stock_inflows",
        verbose_name="destino",
    )
    request_line = models.OneToOneField(
        InventoryRequestLine,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="dispatch_movement",
        verbose_name="línea de solicitud",
    )
    recorded_by = models.ForeignKey(
        "core.AppUser",
        on_delete=models.PROTECT,
        related_name="inventory_movements_recorded",
    )
    occurred_at = models.DateTimeField(auto_now_add=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        db_table = "inventory_movement"
        ordering = ["-occurred_at"]
        verbose_name = "movimiento de inventario"
        verbose_name_plural = "movimientos de inventario"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="inventory_movement_qty_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(from_site__isnull=False) | models.Q(to_site__isnull=False),
                name="inventory_movement_has_site",
            ),
            models.CheckConstraint(
                condition=models.Q(from_site__isnull=True)
                | models.Q(to_site__isnull=True)
                | ~models.Q(from_site=F("to_site")),
                name="inventory_movement_sites_differ",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "item", "occurred_at"], name="inventory_movement_item_idx"),
            models.Index(
                fields=["org", "from_site", "occurred_at"],
                name="inventory_movement_from_idx",
            ),
            models.Index(
                fields=["org", "to_site", "occurred_at"],
                name="inventory_movement_to_idx",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if self.item_id and self.item.org_id != self.org_id:
            errors["item"] = "El artículo debe pertenecer a la organización."
        for field in ("from_site", "to_site"):
            site = getattr(self, field, None)
            if site and site.org_id != self.org_id:
                errors[field] = "El lugar debe pertenecer a la organización."
        if self.from_site_id and self.from_site_id == self.to_site_id:
            errors["to_site"] = "El destino debe ser diferente del origen."
        if self.request_line_id and self.request_line.org_id != self.org_id:
            errors["request_line"] = "La línea debe pertenecer a la organización."
        if self.recorded_by_id and self.recorded_by.org_id != self.org_id:
            errors["recorded_by"] = "El responsable debe pertenecer a la organización."
        if self.quantity is not None and self.quantity <= 0:
            errors["quantity"] = "La cantidad debe ser mayor que cero."
        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs) -> None:
        # Solo se inserta. Corregir un asiento es grabar su reversa (ADR-0054). Las operaciones
        # de QuerySet (`update`, `delete`) no pasan por aquí: ningún código del módulo las usa.
        if not self._state.adding:
            raise ImmutableMovementError("Un movimiento de inventario no se modifica.")
        kwargs["force_insert"] = True
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableMovementError("Un movimiento de inventario no se borra.")
