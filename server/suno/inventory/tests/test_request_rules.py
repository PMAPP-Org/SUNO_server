"""Reglas de la solicitud de insumos en el servicio (revisión del PR #246).

El servicio es la puerta de la web y de la futura API móvil: cada regla del formulario
se repite aquí, y cada error es de validación (nunca un 500).
"""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    InventoryCategory,
    InventoryItem,
    InventoryMaterialRequest,
    InventoryMovement,
    InventoryRequestStatus,
    InventorySite,
    InventoryUnit,
    Project,
    Role,
    Task,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.inventory.services import (
    REJECTION_REASON_MAX,
    approve_material_request,
    dispatch_material_request,
    get_material_request,
    reject_material_request,
    submit_material_request,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def ctx_of(user):
    return resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))


@skip_without_db
class MaterialRequestRuleTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Reglas de inventario")
        self.manager = make_user(self.org, username="gestor-reglas", role=Role.ADMIN)
        self.ctx = ctx_of(self.manager)
        self.project = Project.objects.create(org=self.org, name="Obra", created_by=self.manager)
        self.whole = InventoryUnit.objects.create(
            org=self.org, code="UND", name="Unidad", symbol="und", decimal_places=0
        )
        self.kilo = InventoryUnit.objects.create(
            org=self.org, code="KG", name="Kilogramo", symbol="kg", decimal_places=2
        )
        category = InventoryCategory.objects.create(
            org=self.org, name="Materiales", code_prefix="MAT"
        )
        self.cement = InventoryItem.objects.create(
            org=self.org, sku="MAT-0001", name="Cemento", category=category, base_unit=self.kilo
        )
        self.cone = InventoryItem.objects.create(
            org=self.org, sku="MAT-0002", name="Cono", category=category, base_unit=self.whole
        )
        # Serial con una unidad que sí admite decimales: la regla del serial manda.
        self.drill = InventoryItem.objects.create(
            org=self.org,
            sku="MAT-0003",
            name="Taladro",
            category=category,
            base_unit=self.kilo,
            tracking_mode="serial",
        )
        self.source = InventorySite.objects.create(
            org=self.org, code="BOD", name="Bodega", site_type="warehouse", project=self.project
        )
        self.front = InventorySite.objects.create(
            org=self.org,
            code="FRE",
            name="Frente",
            site_type="work_front",
            project=self.project,
            holds_stock=False,
        )

    def submit(self, ctx=None, **overrides) -> InventoryMaterialRequest:
        fields = {
            "project_id": self.project.pk,
            "source_site_id": self.source.pk,
            "destination_site_id": self.front.pk,
            "item_id": self.cement.pk,
            "quantity": Decimal("10"),
            "needed_by": date(2026, 12, 30),
            "purpose": "Vaciado de placa",
        }
        fields.update(overrides)
        return submit_material_request(ctx or self.ctx, **fields)

    # --- Cantidades -------------------------------------------------------------------------

    def test_quantity_respects_the_unit_decimals(self) -> None:
        self.assertEqual(
            self.submit(quantity=Decimal("2.50")).lines.get().requested_quantity, Decimal("2.5")
        )
        for item, quantity, message in (
            (self.cement, Decimal("0.001"), "admite como máximo 2 decimales"),
            (self.cone, Decimal("0.000001"), "no admite decimales"),
            (self.cone, Decimal("1.5"), "no admite decimales"),
        ):
            with self.subTest(item=item.sku, quantity=quantity):
                with self.assertRaisesMessage(ValidationError, message):
                    self.submit(item_id=item.pk, quantity=quantity)

    def test_trailing_zeros_are_not_decimals(self) -> None:
        line = self.submit(item_id=self.cone.pk, quantity=Decimal("3.000")).lines.get()
        self.assertEqual(line.requested_quantity, Decimal("3"))

    def test_serial_items_need_whole_quantities(self) -> None:
        with self.assertRaisesMessage(ValidationError, "unidades enteras"):
            self.submit(item_id=self.drill.pk, quantity=Decimal("2.5"))
        self.assertEqual(
            self.submit(item_id=self.drill.pk, quantity=Decimal("2")).status, "submitted"
        )

    def test_non_positive_quantity_is_a_validation_error(self) -> None:
        for quantity in (Decimal("0"), Decimal("-1"), Decimal("NaN")):
            with self.subTest(quantity=quantity):
                with self.assertRaisesMessage(ValidationError, "mayor que cero"):
                    self.submit(quantity=quantity)

    def test_dispatch_revalidates_the_quantity_against_the_unit(self) -> None:
        material_request = self.submit(quantity=Decimal("2.5"))
        approve_material_request(self.ctx, material_request.pk)
        InventoryUnit.objects.filter(pk=self.kilo.pk).update(decimal_places=0)
        with self.assertRaisesMessage(ValidationError, "no admite decimales"):
            dispatch_material_request(self.ctx, material_request.pk)
        self.assertFalse(InventoryMovement.objects.exists())

    # --- Igual que el formulario ------------------------------------------------------------

    def test_source_must_hold_stock(self) -> None:
        with self.assertRaisesMessage(ValidationError, "no mantiene existencias"):
            self.submit(source_site_id=self.front.pk, destination_site_id=self.source.pk)

    def test_summary_tasks_are_not_accepted(self) -> None:
        def task(uid: int, *, summary: bool) -> Task:
            return Task.objects.create(
                org=self.org,
                project=self.project,
                uid=uid,
                outline_number=str(uid),
                outline_level=1,
                sort_order=uid,
                name=f"Tarea {uid}",
                is_summary=summary,
            )

        with self.assertRaisesMessage(ValidationError, "actividad resumen"):
            self.submit(task_id=task(1, summary=True).pk)
        leaf = task(2, summary=False)
        self.assertEqual(self.submit(task_id=leaf.pk).task, leaf)

    def test_approve_and_dispatch_require_active_sites_and_items(self) -> None:
        for model, pk, field in (
            (InventorySite, self.source.pk, "active"),
            (InventorySite, self.front.pk, "active"),
            (InventorySite, self.source.pk, "holds_stock"),
            (InventoryItem, self.cement.pk, "active"),
        ):
            with self.subTest(model=model.__name__, field=field):
                pending = self.submit()
                approved = self.submit()
                approve_material_request(self.ctx, approved.pk)
                model.objects.filter(pk=pk).update(**{field: False})
                try:
                    with self.assertRaises(ValidationError):
                        approve_material_request(self.ctx, pending.pk)
                    with self.assertRaises(ValidationError):
                        dispatch_material_request(self.ctx, approved.pk)
                finally:
                    model.objects.filter(pk=pk).update(**{field: True})
                pending.refresh_from_db()
                approved.refresh_from_db()
                self.assertEqual(pending.status, InventoryRequestStatus.SUBMITTED)
                self.assertEqual(approved.status, InventoryRequestStatus.APPROVED)
        self.assertFalse(InventoryMovement.objects.exists())

    # --- Rechazo ----------------------------------------------------------------------------

    def test_rejection_records_reason_and_actor(self) -> None:
        material_request = self.submit()
        rejected = reject_material_request(self.ctx, material_request.pk, reason="  Sin cupo  ")
        self.assertEqual(rejected.status, InventoryRequestStatus.REJECTED)
        self.assertEqual(rejected.rejection_reason, "Sin cupo")
        self.assertEqual(rejected.rejected_by, self.manager)
        with self.assertRaisesMessage(ValidationError, "pendiente puede aprobarse"):
            approve_material_request(self.ctx, material_request.pk)

    def test_rejection_needs_a_reason_within_the_column_length(self) -> None:
        self.assertEqual(
            REJECTION_REASON_MAX,
            InventoryMaterialRequest._meta.get_field("rejection_reason").max_length,
        )
        material_request = self.submit()
        with self.assertRaisesMessage(ValidationError, "motivo del rechazo"):
            reject_material_request(self.ctx, material_request.pk, reason="   ")
        with self.assertRaisesMessage(ValidationError, "como máximo 300"):
            reject_material_request(self.ctx, material_request.pk, reason="x" * 301)
        material_request.refresh_from_db()
        self.assertEqual(material_request.status, InventoryRequestStatus.SUBMITTED)

    # --- Aislamiento ------------------------------------------------------------------------

    def test_missing_or_foreign_request_does_not_exist(self) -> None:
        other_org = make_org("Otra constructora")
        other_admin = make_user(other_org, username="otro-gestor", role=Role.ADMIN)
        material_request = self.submit()
        for action in (
            lambda ctx, pk: get_material_request(ctx, pk),
            lambda ctx, pk: approve_material_request(ctx, pk),
            lambda ctx, pk: dispatch_material_request(ctx, pk),
            lambda ctx, pk: reject_material_request(ctx, pk, reason="No"),
        ):
            with self.assertRaises(InventoryMaterialRequest.DoesNotExist):
                action(ctx_of(other_admin), material_request.pk)
        with self.assertRaises(InventoryMaterialRequest.DoesNotExist):
            get_material_request(self.ctx, uuid4())

    def test_other_project_role_cannot_act_on_the_request(self) -> None:
        elsewhere = Project.objects.create(org=self.org, name="Otra obra", created_by=self.manager)
        keeper = make_user(self.org, username="almacenista-ajeno", role=Role.FIELD_AGENT)
        set_section_grant(
            self.ctx,
            user_id=keeper.pk,
            section=Section.INVENTORY,
            role=SectionRole.INVENTORY_MANAGER,
            scope=AccessScope.PROJECTS,
            project_ids=[elsewhere.pk],
        )
        material_request = self.submit()
        for action in (
            lambda ctx: get_material_request(ctx, material_request.pk),
            lambda ctx: approve_material_request(ctx, material_request.pk),
            lambda ctx: reject_material_request(ctx, material_request.pk, reason="No"),
        ):
            with self.assertRaises(PermissionDenied):
                action(ctx_of(keeper))
        approve_material_request(self.ctx, material_request.pk)
        with self.assertRaises(PermissionDenied):
            dispatch_material_request(ctx_of(keeper), material_request.pk)
        material_request.refresh_from_db()
        self.assertEqual(material_request.status, InventoryRequestStatus.APPROVED)
