"""Inventario: permisos y catálogos base aislados por organización."""

from __future__ import annotations

import unittest
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import (
    InventoryAliasKind,
    InventoryAsset,
    InventoryCategory,
    InventoryItem,
    InventoryItemAlias,
    InventoryItemUnit,
    InventoryMovement,
    InventoryMovementType,
    InventorySite,
    InventorySiteType,
    InventorySupplier,
    InventorySupplierItem,
    InventoryTrackingMode,
    InventoryUnit,
    Project,
    Role,
)
from suno.core.models.inventory import ImmutableMovementError
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class InventoryCatalogModelTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Inventario")
        self.user = make_user(self.org, username="gestor-inventario", role=Role.ADMIN)
        self.project = Project.objects.create(
            org=self.org,
            name="Obra Norte",
            created_by=self.user,
        )
        self.unit = InventoryUnit.objects.create(
            org=self.org,
            code="UN",
            name="Unidad",
            symbol="un",
            decimal_places=0,
        )
        self.category = InventoryCategory.objects.create(
            org=self.org,
            name="Herramientas",
            code_prefix="HER",
        )

    def item(self, **overrides) -> InventoryItem:
        values = {
            "org": self.org,
            "sku": "HER-000001",
            "name": "Taladro percutor",
            "category": self.category,
            "base_unit": self.unit,
            "tracking_mode": InventoryTrackingMode.SERIAL,
            "is_returnable": True,
        }
        values.update(overrides)
        item = InventoryItem(**values)
        item.full_clean()
        item.save()
        return item

    def test_item_supports_exact_alternate_units_and_serial_assets(self) -> None:
        item = self.item()
        box = InventoryUnit.objects.create(
            org=self.org,
            code="CJ",
            name="Caja",
            symbol="caja",
            decimal_places=0,
        )
        conversion = InventoryItemUnit(
            org=self.org,
            item=item,
            unit=box,
            factor_to_base=Decimal("4"),
        )
        conversion.full_clean()
        conversion.save()

        asset = InventoryAsset(org=self.org, item=item, serial="TL-2026-0042")
        asset.full_clean()
        asset.save()

        self.assertEqual(conversion.factor_to_base, Decimal("4"))
        self.assertEqual(asset.item, item)

    def test_expiry_requires_lot_tracking(self) -> None:
        item = InventoryItem(
            org=self.org,
            sku="PIN-000001",
            name="Pintura",
            category=self.category,
            base_unit=self.unit,
            tracking_mode=InventoryTrackingMode.QUANTITY,
            requires_expiry=True,
        )

        with self.assertRaisesMessage(ValidationError, "vencimiento requiere control por lote"):
            item.full_clean()

    def test_serial_asset_rejects_quantity_item(self) -> None:
        item = self.item(
            sku="MAT-000001",
            tracking_mode=InventoryTrackingMode.QUANTITY,
            is_returnable=False,
        )

        with self.assertRaisesMessage(ValidationError, "controlado por serial"):
            InventoryAsset(org=self.org, item=item, serial="NO-APLICA").full_clean()

    def test_catalog_rejects_cross_organization_links(self) -> None:
        other_org = make_org("Otra organización")
        other_unit = InventoryUnit.objects.create(
            org=other_org,
            code="UN",
            name="Unidad",
            symbol="un",
        )
        item = InventoryItem(
            org=self.org,
            sku="MAT-000002",
            name="Material cruzado",
            category=self.category,
            base_unit=other_unit,
        )

        with self.assertRaisesMessage(ValidationError, "unidad debe pertenecer"):
            item.full_clean()

    def test_site_requires_coordinate_pair_and_same_project_scope(self) -> None:
        incomplete = InventorySite(
            org=self.org,
            code="NORTE-ACO-001",
            name="Acopio norte",
            site_type=InventorySiteType.STOCKPILE,
            project=self.project,
            lat=4.61,
        )
        with self.assertRaisesMessage(ValidationError, "deben registrarse juntas"):
            incomplete.full_clean()

        site = InventorySite(
            org=self.org,
            code="NORTE-ACO-001",
            name="Acopio norte",
            site_type=InventorySiteType.STOCKPILE,
            project=self.project,
            responsible=self.user,
            lat=4.61,
            lon=-74.08,
            accuracy_m=3.5,
        )
        site.full_clean()
        site.save()
        self.assertTrue(site.holds_stock)

        other_org = make_org("Proyecto ajeno")
        other_user = make_user(other_org, username="otro-gestor", role=Role.ADMIN)
        other_project = Project.objects.create(
            org=other_org,
            name="Otra obra",
            created_by=other_user,
        )
        crossed = InventorySite(
            org=self.org,
            code="OTRO-ACO-001",
            name="Acopio cruzado",
            site_type=InventorySiteType.STOCKPILE,
            project=other_project,
        )
        with self.assertRaisesMessage(ValidationError, "proyecto debe pertenecer"):
            crossed.full_clean()

    def test_supplier_alias_requires_its_supplier_and_same_organization(self) -> None:
        item = self.item()
        supplier = InventorySupplier.objects.create(
            org=self.org,
            name="Ferretería Central",
            tax_id="900123456",
        )
        offer = InventorySupplierItem(
            org=self.org,
            supplier=supplier,
            item=item,
            supplier_sku="TAL-42",
            pack_quantity=Decimal("1"),
        )
        offer.full_clean()
        offer.save()

        alias = InventoryItemAlias(
            org=self.org,
            item=item,
            kind=InventoryAliasKind.SUPPLIER,
            value="TAL-42",
        )
        with self.assertRaisesMessage(ValidationError, "debe indicar el proveedor"):
            alias.full_clean()

        alias.supplier = supplier
        alias.full_clean()
        alias.save()
        self.assertEqual(alias.supplier, supplier)

    def test_category_hierarchy_rejects_cycles(self) -> None:
        child = InventoryCategory.objects.create(
            org=self.org, name="Eléctricas", code_prefix="ELE", parent=self.category
        )
        grandchild = InventoryCategory.objects.create(
            org=self.org, name="Taladros", code_prefix="TAL", parent=child
        )
        for parent in (child, grandchild):
            with self.subTest(parent=parent.code_prefix):
                self.category.parent = parent
                with self.assertRaisesMessage(ValidationError, "una de sus subcategorías"):
                    self.category.full_clean()
        self.category.parent = None
        grandchild.parent = self.category  # Subir de nivel no cierra ningún ciclo.
        grandchild.full_clean()

    def test_site_hierarchy_rejects_cycles(self) -> None:
        def site(code: str, parent: InventorySite | None = None) -> InventorySite:
            return InventorySite.objects.create(
                org=self.org,
                code=code,
                name=code,
                site_type=InventorySiteType.WAREHOUSE,
                project=self.project,
                parent=parent,
            )

        top = site("A")
        middle = site("B", top)
        bottom = site("C", middle)
        for parent in (middle, bottom):
            with self.subTest(parent=parent.code):
                top.parent = parent
                with self.assertRaisesMessage(ValidationError, "uno de sus sublugares"):
                    top.full_clean()

    def test_site_validates_before_the_admin_assigns_the_organization(self) -> None:
        # El admin asigna `org` en `save_model`, después de `full_clean`: sin organización
        # todavía, el responsable no puede compararse con ella y no es un error.
        site = InventorySite(
            code="ACO-01",
            name="Acopio",
            site_type=InventorySiteType.STOCKPILE,
            responsible=self.user,
        )
        site.full_clean(exclude=["org"])


@skip_without_db
class InventoryMovementImmutabilityTests(TestCase):
    def setUp(self) -> None:
        org = make_org("Libro inmutable")
        user = make_user(org, username="almacen-libro", role=Role.ADMIN)
        unit = InventoryUnit.objects.create(org=org, code="UN", name="Unidad", symbol="un")
        category = InventoryCategory.objects.create(org=org, name="Varios", code_prefix="VAR")
        item = InventoryItem.objects.create(
            org=org, sku="VAR-01", name="Cono", category=category, base_unit=unit
        )
        site = InventorySite.objects.create(
            org=org, code="BOD", name="Bodega", site_type="warehouse"
        )
        self.movement = InventoryMovement.objects.create(
            org=org,
            movement_type=InventoryMovementType.ISSUE,
            item=item,
            quantity=Decimal("2"),
            from_site=site,
            recorded_by=user,
        )

    def test_a_recorded_movement_cannot_be_changed_or_deleted(self) -> None:
        self.movement.quantity = Decimal("20")
        with self.assertRaises(ImmutableMovementError):
            self.movement.save()
        with self.assertRaises(ImmutableMovementError):
            self.movement.delete()
        stored = InventoryMovement.objects.get(pk=self.movement.pk)
        self.assertEqual(stored.quantity, Decimal("2"))
