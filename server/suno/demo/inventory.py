"""Inventario de la demo (ADR-0054): catálogo de la organización y, por obra, lugares con
coordenadas (se ven en el mapa) y solicitudes en cada estado que el modelo tiene (⚑10 del plan).

Todo por `suno.inventory.services`, con el usuario que hace cada paso: el agente de campo
solicita, el supervisor aprueba o rechaza, el almacenista despacha y recibe.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import InventoryItem, InventorySite, Project
from suno.demo.profiles import PortfolioProfile
from suno.demo.users import DEMO_DOMAIN
from suno.inventory import services

UNITS = [("UND", "Unidad", "und", 0), ("M3", "Metro cúbico", "m³", 2), ("KG", "Kilogramo", "kg", 2),
         ("GL", "Galón", "gal", 2), ("ML", "Metro lineal", "ml", 2)]  # fmt: skip
CATEGORIES = [("Agregados", "AGR"), ("Cementantes", "CEM"), ("Aceros", "ACE"),
              ("Herramienta", "HER"), ("Elementos de protección", "EPP")]  # fmt: skip
#: (sku, nombre, categoría, unidad, control, retornable)
ITEMS = [
    ("AGR-001", "Arena lavada", "AGR", "M3", "quantity", False),
    ("AGR-002", "Grava de 3/4", "AGR", "M3", "quantity", False),
    ("CEM-001", "Cemento gris 50 kg", "CEM", "UND", "quantity", False),
    ("ACE-001", "Alambre negro calibre 18", "ACE", "KG", "quantity", False),
    ("ACE-002", "Varilla corrugada 1/2", "ACE", "KG", "quantity", False),
    ("HER-001", "Taladro percutor", "HER", "UND", "serial", True),
    ("HER-002", "Carretilla buggy", "HER", "UND", "quantity", True),
    ("EPP-001", "Casco de seguridad", "EPP", "UND", "quantity", False),
    ("EPP-002", "Guantes de carnaza", "EPP", "UND", "quantity", False),
    ("EPP-003", "Chaleco reflectivo", "EPP", "UND", "quantity", False),
]
SUPPLIERS = [
    ("Ferretería La Obra (demo)", "999000401", "Rodrigo Pinzón (demo)"),
    ("Agregados y Cementos Demo SAS", "999000402", "Lucía Ferro (demo)"),
    ("Seguridad Industrial Demo", "999000403", "Mario Lemus (demo)"),
]


@dataclass
class Catalog:
    items: dict[str, InventoryItem]


def seed_catalog(ctx: RequestContext) -> Catalog:
    units = {
        code: services.create_unit(ctx, code=code, name=name, symbol=symbol, decimal_places=places)
        for code, name, symbol, places in UNITS
    }
    categories = {
        prefix: services.create_category(ctx, name=name, code_prefix=prefix)
        for name, prefix in CATEGORIES
    }
    items = {
        sku: services.create_item(
            ctx, sku=sku, name=name, category_id=categories[category].pk,
            base_unit_id=units[unit].pk, tracking_mode=mode, is_returnable=returnable,
        )
        for sku, name, category, unit, mode, returnable in ITEMS
    }  # fmt: skip
    for name, tax_id, contact in SUPPLIERS:
        slug = tax_id[-3:]
        services.create_supplier(
            ctx, name=name, tax_id=tax_id, contact_name=contact,
            email=f"ventas{slug}@{DEMO_DOMAIN}", phone="601 555 0100",
        )  # fmt: skip
    for serial in ("TAL-DEMO-0001", "TAL-DEMO-0002"):
        services.create_asset(ctx, item_id=items["HER-001"].pk, serial=serial)
    return Catalog(items)


def seed_project(
    *,
    owner: RequestContext,
    requester: RequestContext,
    approver: RequestContext,
    storekeeper: RequestContext,
    project: Project,
    profile: PortfolioProfile,
    catalog: Catalog,
    tasks: list[Any],
    responsible: Any,
) -> list[Any]:
    """Lugares de la obra y seis solicitudes: pendiente, aprobada, rechazada, despachada (dos) y
    recibida."""
    lat0, lon0 = profile.center
    sites: dict[str, InventorySite] = {}
    for code, name, kind, dlat, dlon in profile.sites:
        sites[code] = services.create_site(
            owner, code=code, name=name, site_type=kind, project_id=project.pk,
            responsible_id=responsible.pk, lat=round(lat0 + dlat, 6), lon=round(lon0 + dlon, 6),
            accuracy_m=5.0, holds_stock=kind != "work_front",
        )  # fmt: skip
    warehouse, first, second, front = (sites[code] for code, *_ in profile.sites)
    items = catalog.items
    today = timezone.localdate()
    task = tasks[0].pk if tasks else None

    def submit(source: InventorySite, destination: InventorySite, sku: str, amount: str,
               purpose: str, days: int) -> Any:  # fmt: skip
        return services.submit_material_request(
            requester, project_id=project.pk, source_site_id=source.pk,
            destination_site_id=destination.pk, item_id=items[sku].pk, quantity=Decimal(amount),
            needed_by=today + timedelta(days=days), purpose=purpose, task_id=task,
        )  # fmt: skip

    pending = submit(warehouse, front, "EPP-001", "12", "Dotación de personal nuevo", 3)
    approved = submit(first, front, "AGR-001", "6", "Mortero para cunetas", 2)
    services.approve_material_request(approver, approved.pk)
    rejected = submit(warehouse, front, "HER-002", "8", "Carretillas adicionales", 5)
    services.reject_material_request(
        approver, rejected.pk, reason="Ya hay carretillas disponibles en el frente."
    )
    moved = submit(warehouse, second, "CEM-001", "40", "Traslado al acopio", 1)
    services.approve_material_request(approver, moved.pk)
    services.dispatch_material_request(storekeeper, moved.pk)
    used = submit(first, front, "AGR-002", "4.5", "Concreto de solados", 1)
    services.approve_material_request(approver, used.pk)
    services.dispatch_material_request(storekeeper, used.pk)
    received = submit(warehouse, front, "EPP-002", "30", "Guantes para la cuadrilla", 1)
    services.approve_material_request(approver, received.pk)
    services.dispatch_material_request(storekeeper, received.pk)
    services.receive_material_request(storekeeper, received.pk)
    return [pending, approved, rejected, moved, used, received]
