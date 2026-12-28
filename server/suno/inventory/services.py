"""Servicios transaccionales del catálogo de inventario.

Las interfaces web y la futura API móvil deben escribir por aquí para aplicar
permisos, aislamiento por organización, validación y auditoría de la misma
forma. Esta fase solo graba el despacho; entradas, conteos, reversas y saldos
llegan en una fase posterior (ADR-0054).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from suno.core import audit
from suno.core.access import AccessScope, Capability, Section
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    InventoryAsset,
    InventoryCategory,
    InventoryItem,
    InventoryMaterialRequest,
    InventoryMovement,
    InventoryMovementType,
    InventoryRequestLine,
    InventoryRequestStatus,
    InventorySite,
    InventorySupplier,
    InventoryTrackingMode,
    InventoryUnit,
    LocationNode,
    Membership,
    Project,
    Task,
)
from suno.core.scoping import get_app_user, scoped_qs

#: Largo máximo del motivo de rechazo: el de la columna ``rejection_reason``.
REJECTION_REASON_MAX = 300

__all__ = [
    "create_asset",
    "create_category",
    "create_item",
    "create_site",
    "create_supplier",
    "create_unit",
    "approve_material_request",
    "dispatch_material_request",
    "get_material_request",
    "receive_material_request",
    "reject_material_request",
    "submit_material_request",
    "validate_quantity",
    "visible_sites",
]


def _require_catalog(ctx: RequestContext, project_id: UUID | None = None) -> None:
    if not ctx.has_capability(Section.INVENTORY, Capability.CREATE, project_id):
        raise PermissionDenied("No tienes permiso para administrar el catálogo de inventario.")


def _catalog_audit(ctx: RequestContext, obj, *, kind: str) -> None:
    audit.record(
        ctx,
        action=AuditAction.INVENTORY_CATALOG_CHANGED,
        target=f"{obj._meta.model_name}:{obj.pk}",
        metadata={"operation": "created", "kind": kind},
    )


@transaction.atomic
def create_unit(
    ctx: RequestContext,
    *,
    code: str,
    name: str,
    symbol: str,
    decimal_places: int = 2,
) -> InventoryUnit:
    _require_catalog(ctx)
    unit = InventoryUnit(
        org_id=ctx.org_id,
        code=code.strip().upper(),
        name=name.strip(),
        symbol=symbol.strip(),
        decimal_places=decimal_places,
    )
    unit.full_clean()
    unit.save()
    _catalog_audit(ctx, unit, kind="unit")
    return unit


@transaction.atomic
def create_category(
    ctx: RequestContext,
    *,
    name: str,
    code_prefix: str,
    parent_id: UUID | None = None,
) -> InventoryCategory:
    _require_catalog(ctx)
    parent = None
    if parent_id is not None:
        try:
            parent = scoped_qs(ctx, InventoryCategory).get(pk=parent_id, active=True)
        except InventoryCategory.DoesNotExist as exc:
            raise ValidationError("La categoría superior no existe o está inactiva.") from exc
    category = InventoryCategory(
        org_id=ctx.org_id,
        parent=parent,
        name=name.strip(),
        code_prefix=code_prefix.strip().upper(),
    )
    category.full_clean()
    category.save()
    _catalog_audit(ctx, category, kind="category")
    return category


@transaction.atomic
def create_item(
    ctx: RequestContext,
    *,
    sku: str,
    name: str,
    category_id: UUID,
    base_unit_id: UUID,
    tracking_mode: str = "quantity",
    description: str = "",
    is_returnable: bool = False,
    requires_expiry: bool = False,
) -> InventoryItem:
    _require_catalog(ctx)
    try:
        category = scoped_qs(ctx, InventoryCategory).get(pk=category_id, active=True)
        base_unit = scoped_qs(ctx, InventoryUnit).get(pk=base_unit_id, active=True)
    except (InventoryCategory.DoesNotExist, InventoryUnit.DoesNotExist) as exc:
        raise ValidationError("La categoría o la unidad no existe o está inactiva.") from exc
    item = InventoryItem(
        org_id=ctx.org_id,
        sku=sku.strip().upper(),
        name=name.strip(),
        description=description.strip(),
        category=category,
        base_unit=base_unit,
        tracking_mode=tracking_mode,
        is_returnable=is_returnable,
        requires_expiry=requires_expiry,
    )
    item.full_clean()
    item.save()
    _catalog_audit(ctx, item, kind="item")
    return item


@transaction.atomic
def create_supplier(
    ctx: RequestContext,
    *,
    name: str,
    tax_id: str = "",
    contact_name: str = "",
    email: str = "",
    phone: str = "",
) -> InventorySupplier:
    _require_catalog(ctx)
    supplier = InventorySupplier(
        org_id=ctx.org_id,
        name=name.strip(),
        tax_id=tax_id.strip(),
        contact_name=contact_name.strip(),
        email=email.strip(),
        phone=phone.strip(),
    )
    supplier.full_clean()
    supplier.save()
    _catalog_audit(ctx, supplier, kind="supplier")
    return supplier


@transaction.atomic
def create_site(
    ctx: RequestContext,
    *,
    code: str,
    name: str,
    site_type: str,
    project_id: UUID | None = None,
    parent_id: UUID | None = None,
    location_node_id: UUID | None = None,
    responsible_id: UUID | None = None,
    lat: float | None = None,
    lon: float | None = None,
    accuracy_m: float | None = None,
    holds_stock: bool = True,
) -> InventorySite:
    _require_catalog(ctx, project_id)
    try:
        project = scoped_qs(ctx, Project).get(pk=project_id) if project_id is not None else None
        parent = (
            scoped_qs(ctx, InventorySite).get(pk=parent_id, active=True)
            if parent_id is not None
            else None
        )
        location_node = (
            scoped_qs(ctx, LocationNode).get(pk=location_node_id)
            if location_node_id is not None
            else None
        )
        responsible = (
            scoped_qs(ctx, Membership).select_related("user").get(user_id=responsible_id).user
            if responsible_id is not None
            else None
        )
    except (Project.DoesNotExist, InventorySite.DoesNotExist, LocationNode.DoesNotExist) as exc:
        raise ValidationError("El proyecto, lugar superior o ubicación no existe.") from exc
    except Membership.DoesNotExist as exc:
        raise ValidationError("El responsable no pertenece a la organización.") from exc
    site = InventorySite(
        org_id=ctx.org_id,
        code=code.strip().upper(),
        name=name.strip(),
        site_type=site_type,
        project=project,
        parent=parent,
        location_node=location_node,
        responsible=responsible,
        lat=lat,
        lon=lon,
        accuracy_m=accuracy_m,
        holds_stock=holds_stock,
    )
    site.full_clean()
    site.save()
    _catalog_audit(ctx, site, kind="site")
    return site


@transaction.atomic
def create_asset(
    ctx: RequestContext,
    *,
    item_id: UUID,
    serial: str,
    notes: str = "",
) -> InventoryAsset:
    _require_catalog(ctx)
    try:
        item = scoped_qs(ctx, InventoryItem).get(pk=item_id, active=True)
    except InventoryItem.DoesNotExist as exc:
        raise ValidationError("El artículo no existe o está inactivo.") from exc
    asset = InventoryAsset(
        org_id=ctx.org_id,
        item=item,
        serial=serial.strip(),
        notes=notes.strip(),
    )
    asset.full_clean()
    asset.save()
    _catalog_audit(ctx, asset, kind="asset")
    return asset


def visible_sites(ctx: RequestContext) -> QuerySet[InventorySite]:
    """Lugares que puede ver: los comunes de la organización y los de sus proyectos."""
    sites = scoped_qs(ctx, InventorySite)
    access = ctx.access_for(Section.INVENTORY)
    if access is None:
        return sites.none()
    if access.scope == AccessScope.ORGANIZATION:
        return sites
    return sites.filter(Q(project__isnull=True) | Q(project_id__in=access.project_ids))


def _require_request_capability(
    ctx: RequestContext,
    capability: Capability,
    project_id: UUID,
) -> None:
    if not ctx.has_capability(Section.INVENTORY, capability, project_id):
        raise PermissionDenied("No tienes permiso para ejecutar esta acción de inventario.")


def get_material_request(
    ctx: RequestContext,
    request_id: UUID,
    *,
    for_update: bool = False,
) -> InventoryMaterialRequest:
    queryset = (
        scoped_qs(ctx, InventoryMaterialRequest)
        .select_related(
            "project",
            "task",
            "source_site",
            "destination_site",
            "requester",
            "approved_by",
            "rejected_by",
            "dispatched_by",
            "received_by",
        )
        .prefetch_related("lines__item__base_unit")
    )
    if for_update:
        queryset = queryset.select_for_update(of=("self",))
    # Inexistente o de otra organización: `DoesNotExist`, que la web traduce a 404.
    material_request = queryset.get(pk=request_id)
    _require_request_capability(ctx, Capability.READ, material_request.project_id)
    return material_request


def _request_audit(
    ctx: RequestContext,
    material_request: InventoryMaterialRequest,
    *,
    action: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    audit.record(
        ctx,
        action=action,
        target=f"inventory_request:{material_request.pk}",
        metadata={
            "reference": material_request.reference,
            "project_id": str(material_request.project_id),
            **(metadata or {}),
        },
    )


def validate_quantity(item: InventoryItem, quantity: Decimal, *, field: str = "quantity") -> None:
    """La cantidad respeta los decimales de la unidad base y es entera si el control es por serial.

    Se valida aquí, y no solo en el formulario, porque el servicio es la puerta de la web y de la
    futura API móvil.
    """
    if not isinstance(quantity, Decimal):
        quantity = Decimal(str(quantity))
    if not quantity.is_finite() or quantity <= 0:
        raise ValidationError({field: "La cantidad debe ser mayor que cero."})
    exponent = quantity.normalize().as_tuple().exponent
    decimals = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    if item.tracking_mode == InventoryTrackingMode.SERIAL and decimals:
        raise ValidationError(
            {field: "Un artículo controlado por serial se pide en unidades enteras."}
        )
    allowed = item.base_unit.decimal_places
    if decimals > allowed:
        unit = item.base_unit.symbol
        raise ValidationError(
            {
                field: (
                    f"La unidad {unit} admite como máximo {allowed} decimales."
                    if allowed
                    else f"La unidad {unit} no admite decimales."
                )
            }
        )


def _require_active_references(material_request: InventoryMaterialRequest) -> None:
    """Al aprobar o despachar, los lugares y los artículos deben seguir activos."""
    source = material_request.source_site
    destination = material_request.destination_site
    if not source.active or not destination.active:
        raise ValidationError("El origen o el destino de la solicitud ya no está activo.")
    if not source.holds_stock:
        raise ValidationError("El origen de la solicitud ya no mantiene existencias.")
    if any(not line.item.active for line in material_request.lines.all()):
        raise ValidationError("Un artículo de la solicitud ya no está activo.")


@transaction.atomic
def submit_material_request(
    ctx: RequestContext,
    *,
    project_id: UUID,
    source_site_id: UUID,
    destination_site_id: UUID,
    item_id: UUID,
    quantity: Decimal,
    needed_by: date,
    purpose: str,
    task_id: UUID | None = None,
    notes: str = "",
) -> InventoryMaterialRequest:
    _require_request_capability(ctx, Capability.REQUEST, project_id)
    try:
        project = scoped_qs(ctx, Project).get(pk=project_id)
        source_site = scoped_qs(ctx, InventorySite).get(
            pk=source_site_id,
            active=True,
            holds_stock=True,
        )
        destination_site = scoped_qs(ctx, InventorySite).get(
            pk=destination_site_id,
            active=True,
        )
        item = (
            scoped_qs(ctx, InventoryItem).select_related("base_unit").get(pk=item_id, active=True)
        )
        task = (
            scoped_qs(ctx, Task).get(
                pk=task_id,
                project_id=project_id,
                retired_in__isnull=True,
                is_summary=False,
            )
            if task_id is not None
            else None
        )
    except (Project.DoesNotExist, InventorySite.DoesNotExist, InventoryItem.DoesNotExist) as exc:
        raise ValidationError(
            "El proyecto, el lugar o el artículo no existe o está inactivo, "
            "o el origen no mantiene existencias."
        ) from exc
    except Task.DoesNotExist as exc:
        raise ValidationError(
            "La actividad no pertenece al proyecto seleccionado o es una actividad resumen."
        ) from exc
    validate_quantity(item, quantity)

    request_id = uuid4()
    material_request = InventoryMaterialRequest(
        id=request_id,
        org_id=ctx.org_id,
        reference=f"SOL-{timezone.localdate():%Y%m%d}-{str(request_id)[:6].upper()}",
        project=project,
        task=task,
        source_site=source_site,
        destination_site=destination_site,
        requester=get_app_user(ctx),
        purpose=purpose.strip(),
        needed_by=needed_by,
        notes=notes.strip(),
    )
    material_request.full_clean()
    material_request.save()
    line = InventoryRequestLine(
        org_id=ctx.org_id,
        material_request=material_request,
        item=item,
        requested_quantity=quantity,
    )
    line.full_clean()
    line.save()
    _request_audit(
        ctx,
        material_request,
        action=AuditAction.INVENTORY_REQUEST_SUBMITTED,
        metadata={
            "source_site_id": str(source_site.pk),
            "destination_site_id": str(destination_site.pk),
            "item_id": str(item.pk),
            "quantity": str(quantity),
        },
    )
    return material_request


@transaction.atomic
def approve_material_request(
    ctx: RequestContext,
    request_id: UUID,
) -> InventoryMaterialRequest:
    material_request = get_material_request(ctx, request_id, for_update=True)
    _require_request_capability(ctx, Capability.APPROVE, material_request.project_id)
    if material_request.status != InventoryRequestStatus.SUBMITTED:
        raise ValidationError("Solo una solicitud pendiente puede aprobarse.")
    _require_active_references(material_request)
    now = timezone.now()
    material_request.status = InventoryRequestStatus.APPROVED
    material_request.approved_by = get_app_user(ctx)
    material_request.approved_at = now
    material_request.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    for line in material_request.lines.all():
        line.approved_quantity = line.requested_quantity
        line.full_clean()
        line.save(update_fields=["approved_quantity"])
    _request_audit(
        ctx,
        material_request,
        action=AuditAction.INVENTORY_REQUEST_APPROVED,
    )
    return material_request


@transaction.atomic
def reject_material_request(
    ctx: RequestContext,
    request_id: UUID,
    *,
    reason: str,
) -> InventoryMaterialRequest:
    material_request = get_material_request(ctx, request_id, for_update=True)
    _require_request_capability(ctx, Capability.REJECT, material_request.project_id)
    if material_request.status != InventoryRequestStatus.SUBMITTED:
        raise ValidationError("Solo una solicitud pendiente puede rechazarse.")
    clean_reason = reason.strip()
    if not clean_reason:
        raise ValidationError("Indica el motivo del rechazo.")
    if len(clean_reason) > REJECTION_REASON_MAX:
        raise ValidationError(
            f"El motivo del rechazo admite como máximo {REJECTION_REASON_MAX} caracteres."
        )
    material_request.status = InventoryRequestStatus.REJECTED
    material_request.rejected_by = get_app_user(ctx)
    material_request.rejected_at = timezone.now()
    material_request.rejection_reason = clean_reason
    material_request.save(
        update_fields=[
            "status",
            "rejected_by",
            "rejected_at",
            "rejection_reason",
            "updated_at",
        ]
    )
    _request_audit(
        ctx,
        material_request,
        action=AuditAction.INVENTORY_REQUEST_REJECTED,
        metadata={"reason": clean_reason},
    )
    return material_request


@transaction.atomic
def dispatch_material_request(
    ctx: RequestContext,
    request_id: UUID,
) -> InventoryMaterialRequest:
    material_request = get_material_request(ctx, request_id, for_update=True)
    _require_request_capability(ctx, Capability.DISPATCH, material_request.project_id)
    if material_request.status != InventoryRequestStatus.APPROVED:
        raise ValidationError("Solo una solicitud aprobada puede despacharse.")
    _require_active_references(material_request)
    # Sin validar existencias: aún no hay entradas en el libro (ADR-0054).
    actor = get_app_user(ctx)
    movement_type = (
        InventoryMovementType.TRANSFER
        if material_request.destination_site.holds_stock
        else InventoryMovementType.ISSUE
    )
    for line in material_request.lines.select_related("item__base_unit"):
        quantity = line.approved_quantity or line.requested_quantity
        validate_quantity(line.item, quantity)
        movement = InventoryMovement(
            org_id=ctx.org_id,
            movement_type=movement_type,
            item=line.item,
            quantity=quantity,
            from_site=material_request.source_site,
            to_site=material_request.destination_site,
            request_line=line,
            recorded_by=actor,
            notes=f"Despacho {material_request.reference}",
        )
        movement.full_clean()
        movement.save()
    material_request.status = InventoryRequestStatus.DISPATCHED
    material_request.dispatched_by = actor
    material_request.dispatched_at = timezone.now()
    material_request.save(update_fields=["status", "dispatched_by", "dispatched_at", "updated_at"])
    _request_audit(
        ctx,
        material_request,
        action=AuditAction.INVENTORY_REQUEST_DISPATCHED,
    )
    return material_request


@transaction.atomic
def receive_material_request(
    ctx: RequestContext,
    request_id: UUID,
) -> InventoryMaterialRequest:
    material_request = get_material_request(ctx, request_id, for_update=True)
    _require_request_capability(ctx, Capability.RECEIVE, material_request.project_id)
    if material_request.status != InventoryRequestStatus.DISPATCHED:
        raise ValidationError("Solo un despacho en tránsito puede recibirse.")
    material_request.status = InventoryRequestStatus.RECEIVED
    material_request.received_by = get_app_user(ctx)
    material_request.received_at = timezone.now()
    material_request.save(update_fields=["status", "received_by", "received_at", "updated_at"])
    _request_audit(
        ctx,
        material_request,
        action=AuditAction.INVENTORY_REQUEST_RECEIVED,
    )
    return material_request
