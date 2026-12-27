"""Servicios de catálogo: permiso explícito, scoping y auditoría."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AuditEvent,
    InventoryMovement,
    InventoryRequestStatus,
    Project,
    Role,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.inventory.services import (
    approve_material_request,
    create_asset,
    create_category,
    create_item,
    create_site,
    create_supplier,
    create_unit,
    dispatch_material_request,
    receive_material_request,
    submit_material_request,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def ctx_of(user, org):
    return resolve_request_context(Principal(user_id=user.pk, org_id=org.pk))


@skip_without_db
class InventoryCatalogServiceTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Inventario servicios")
        self.manager = make_user(self.org, username="gestor-inv", role=Role.ADMIN)
        self.keeper = make_user(self.org, username="almacenista", role=Role.FIELD_AGENT)
        self.ctx = ctx_of(self.manager, self.org)
        self.project = Project.objects.create(
            org=self.org,
            name="Obra piloto",
            created_by=self.manager,
        )
        set_section_grant(
            self.ctx,
            user_id=self.keeper.pk,
            section=Section.INVENTORY,
            role=SectionRole.STOCK_KEEPER,
            scope=AccessScope.PROJECTS,
            project_ids=[self.project.pk],
        )
        self.keeper_ctx = ctx_of(self.keeper, self.org)

    def test_manager_creates_audited_catalog_and_map_site(self) -> None:
        unit = create_unit(self.ctx, code="un", name="Unidad", symbol="un", decimal_places=0)
        category = create_category(self.ctx, name="Herramientas", code_prefix="her")
        item = create_item(
            self.ctx,
            sku="her-000001",
            name="Taladro",
            category_id=category.pk,
            base_unit_id=unit.pk,
            tracking_mode="serial",
            is_returnable=True,
        )
        asset = create_asset(self.ctx, item_id=item.pk, serial="TL-0001")
        supplier = create_supplier(self.ctx, name="Ferretería", tax_id="900123")
        site = create_site(
            self.ctx,
            code="pil-aco-001",
            name="Acopio principal",
            site_type="stockpile",
            project_id=self.project.pk,
            responsible_id=self.keeper.pk,
            lat=4.61,
            lon=-74.08,
            accuracy_m=3,
        )

        self.assertEqual((unit.code, category.code_prefix, item.sku), ("UN", "HER", "HER-000001"))
        self.assertEqual(asset.item, item)
        self.assertEqual(supplier.tax_id, "900123")
        self.assertEqual(site.project, self.project)
        self.assertEqual(
            AuditEvent.objects.filter(action="inventory.catalog_changed").count(),
            6,
        )

    def test_stock_keeper_cannot_change_global_catalog(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_unit(self.keeper_ctx, code="UN", name="Unidad", symbol="un")

    def test_scoping_does_not_reveal_foreign_catalog_ids(self) -> None:
        other_org = make_org("Inventario ajeno")
        other_manager = make_user(other_org, username="otro-inv", role=Role.ADMIN)
        other_ctx = ctx_of(other_manager, other_org)
        foreign_unit = create_unit(other_ctx, code="UN", name="Unidad", symbol="un")
        category = create_category(self.ctx, name="Materiales", code_prefix="MAT")

        with self.assertRaisesMessage(ValidationError, "categoría o la unidad no existe"):
            create_item(
                self.ctx,
                sku="MAT-000001",
                name="Cemento",
                category_id=category.pk,
                base_unit_id=foreign_unit.pk,
            )

    def test_request_moves_from_submission_to_front_receipt_with_audited_ledger(self) -> None:
        unit = create_unit(self.ctx, code="UND", name="Unidad", symbol="und", decimal_places=0)
        category = create_category(self.ctx, name="Señalización", code_prefix="SIG")
        item = create_item(
            self.ctx,
            sku="SIG-0001",
            name="Cono vial",
            category_id=category.pk,
            base_unit_id=unit.pk,
        )
        source = create_site(
            self.ctx,
            code="BOD-01",
            name="Bodega principal",
            site_type="warehouse",
            project_id=self.project.pk,
        )
        destination = create_site(
            self.ctx,
            code="FRE-01",
            name="Frente norte",
            site_type="work_front",
            project_id=self.project.pk,
        )

        material_request = submit_material_request(
            self.ctx,
            project_id=self.project.pk,
            source_site_id=source.pk,
            destination_site_id=destination.pk,
            item_id=item.pk,
            quantity=Decimal("12"),
            needed_by=date(2026, 11, 14),
            purpose="Señalización temporal del cierre de carril",
        )
        approve_material_request(self.ctx, material_request.pk)
        dispatch_material_request(self.ctx, material_request.pk)
        received = receive_material_request(self.ctx, material_request.pk)

        self.assertEqual(received.status, InventoryRequestStatus.RECEIVED)
        line = received.lines.get()
        self.assertEqual(line.approved_quantity, Decimal("12"))
        movement = InventoryMovement.objects.get(request_line=line)
        self.assertEqual((movement.from_site, movement.to_site), (source, destination))
        self.assertEqual(
            AuditEvent.objects.filter(target=f"inventory_request:{received.pk}").count(),
            4,
        )

    def test_stock_keeper_cannot_submit_a_request(self) -> None:
        unit = create_unit(self.ctx, code="KG", name="Kilogramo", symbol="kg")
        category = create_category(self.ctx, name="Materiales", code_prefix="MAT")
        item = create_item(
            self.ctx,
            sku="MAT-0001",
            name="Cemento",
            category_id=category.pk,
            base_unit_id=unit.pk,
        )
        source = create_site(
            self.ctx,
            code="BOD-02",
            name="Bodega dos",
            site_type="warehouse",
            project_id=self.project.pk,
        )
        destination = create_site(
            self.ctx,
            code="FRE-02",
            name="Frente sur",
            site_type="work_front",
            project_id=self.project.pk,
        )

        with self.assertRaises(PermissionDenied):
            submit_material_request(
                self.keeper_ctx,
                project_id=self.project.pk,
                source_site_id=source.pk,
                destination_site_id=destination.pk,
                item_id=item.pk,
                quantity=Decimal("1"),
                needed_by=date(2026, 11, 14),
                purpose="Prueba sin permiso",
            )
