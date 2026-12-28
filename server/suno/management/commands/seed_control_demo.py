"""`python manage.py seed_control_demo` — un proyecto de ejemplo para la página "Control".

Solo para desarrollo y la revisión visual de la pieza 5 de costos: en una organización
**existente** (`--org-name`) y con su administrador, crea un proyecto con cronograma (línea
base de unos diez meses alrededor de hoy), frentes de obra como ubicación, un presupuesto
aplicado (que queda como contractual), la matriz y registros de avance validados semana a
semana. Incluye los casos de los avisos: una tarea sin línea base, una tarea medida por %,
sobreejecución, un ajuste negativo, una cantidad fuera del plan y un registro sin revisar
(que no cuenta). Desde la pieza 6a también siembra el libro de costos: cargos AIU (Administración
del 8 %), un residente que registra y el administrador que aprueba, movimientos de todos los
tipos y asignaciones, un borrador, un rechazado, un reverso, un equipo propio con y sin ítem y
viajes de un transportador. Desde la pieza 6b también siembra contratos: un subcontrato con un
otrosí y actas (una anulada y una en borrador firmada), un destajo, un subcontrato liquidado y un
borrador por aprobar. Desde la pieza 6c también siembra materiales: catálogo, dos bodegas, compras a
bodega y directa, salidas, una devolución, un traslado, un ajuste y un corte aprobados, una salida
sin cortar y una compra en borrador. Desde la pieza 6d también siembra tareo: cuatro trabajadores
con jornal, factor prestacional, asignaciones, una planilla aprobada (en el libro como Mano de
obra) y otra en borrador, y la nómina del mes importada.

Escribe sin pasar por las importaciones (como `bootstrap_demo`): lo que interesa es el estado
final. Es aprovisionamiento offline y por eso figura en `ALLOWED` de `test_architecture.py`.
Determinista respecto de la fecha de hoy. Si el proyecto ya existe, se detiene.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, NamedTuple

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from suno.attachments.web import store_upload
from suno.backoffice.export import to_xlsx_book
from suno.budgets.totals import BASE_DIRECT, ChargeSpec, compute_charges, line_base, money
from suno.contracts import certificates as contract_certificates
from suno.contracts import services as contract_services
from suno.contracts.certificates import CertificateData, CertificateLineData
from suno.contracts.services import AmendmentData, ContractData, IncreaseData, LineData
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AppUser,
    BenefitFactor,
    Budget,
    BudgetCharge,
    BudgetItem,
    BudgetItemVersion,
    BudgetRowKind,
    BudgetVersion,
    BudgetVersionStatus,
    ContractKind,
    ContractLine,
    CostDocumentType,
    CostEntry,
    CostEntryItem,
    CostKind,
    CostScope,
    CostStatus,
    Device,
    Equipment,
    EquipmentOwnership,
    EquipmentType,
    EquipmentUsage,
    EquipmentUsageStatus,
    FormTemplate,
    FormTemplateVersion,
    Material,
    MaterialIssueLine,
    Membership,
    Organization,
    Project,
    PurchaseKind,
    QuantityPlan,
    Record,
    RecordReview,
    RecordReviewStatus,
    Role,
    StockBalance,
    Task,
    TimesheetLine,
    TransportContractor,
    TransportMaterial,
    TransportRoute,
    TransportVehicle,
    Trip,
    Worker,
)
from suno.equipment.costing import usage_cost, usage_hours
from suno.labor import approval as labor_approval
from suno.labor import assignments as labor_assignments
from suno.labor import payroll as labor_payroll
from suno.labor import registry as labor_registry
from suno.labor import timesheets as labor_timesheets
from suno.labor.assignments import AssignmentData
from suno.labor.registry import WorkerData
from suno.labor.timesheets import LineData as TareoLineData
from suno.management.commands.bootstrap_demo import DEMO_FORM_DEFINITION
from suno.materials import adjustments as material_adjustments
from suno.materials import cuts as material_cuts
from suno.materials import movements as material_movements
from suno.materials import purchases as material_purchases
from suno.materials.adjustments import AdjustmentData, AdjustmentLineData
from suno.materials.destination import INDIRECT, DestinationData
from suno.materials.movements import (
    IssueData,
    IssueLineData,
    ReturnData,
    ReturnLineData,
    TransferData,
)
from suno.materials.purchases import PurchaseData, PurchaseLineData
from suno.materials.warehouses import create_warehouse
from suno.matrix.locations import LevelSpec, load_tree, project_levels, save_levels
from suno.sync.changeseq import acquire_org_lock, highest_change_seq

PROJECT_NAME = "Obra de ejemplo: control"
BUDGET_NAME = "Presupuesto de ejemplo (control)"
FORM_NAME = "Avance de obra (ejemplo del control)"
QUANTITY = Decimal("0.0001")

#: (código, descripción, [(código, descripción, unidad, cantidad, precio unitario)])
CHAPTERS: list[tuple[str, str, list[tuple[str, str, str, str, str]]]] = [
    ("1", "Preliminares", [
        ("1.1", "Localización y replanteo", "m2", "4000", "3200"),
        ("1.2", "Descapote y limpieza", "m2", "4000", "5400"),
    ]),
    ("2", "Movimiento de tierras", [
        ("2.1", "Excavación mecánica", "m3", "2600", "28000"),
        ("2.2", "Relleno compactado", "m3", "1800", "46000"),
    ]),
    ("3", "Estructura", [
        ("3.1", "Concreto de zapatas", "m3", "240", "690000"),
        ("3.2", "Acero de refuerzo", "kg", "21000", "5200"),
    ]),
    ("4", "Redes", [
        ("4.1", "Tubería PVC de 6 pulgadas", "ml", "900", "84000"),
        ("4.2", "Cámaras de inspección", "un", "18", "2450000"),
    ]),
]  # fmt: skip

STAGES = ["Preliminares", "Movimiento de tierras", "Estructura", "Redes"]


class Leaf(NamedTuple):
    stage: int
    name: str
    front: str
    #: Días desde el inicio del proyecto y duración en días calendario.
    offset: int
    duration: int
    #: (código del ítem, cantidad planeada); vacío: tarea medida por %.
    plan: tuple[tuple[str, str], ...]
    #: Parte de lo planeado que se ejecuta (1,10 = sobreejecución).
    performance: Decimal = Decimal(1)
    baseline: bool = True
    #: % validado de una tarea sin plan.
    pct: str | None = None


NORTH, SOUTH = "Frente norte", "Frente sur"
LEAVES = [
    Leaf(0, "Localización y replanteo", NORTH, 0, 20, (("1.1", "4000"),)),
    Leaf(0, "Descapote", NORTH, 14, 28, (("1.2", "4000"),), Decimal("0.95")),
    Leaf(0, "Trámites y permisos", NORTH, 0, 30, (), pct="60"),
    Leaf(1, "Excavación frente norte", NORTH, 35, 50, (("2.1", "1400"),), Decimal("0.90")),
    Leaf(1, "Excavación frente sur", SOUTH, 49, 50, (("2.1", "1200"),), Decimal("1.10")),
    Leaf(1, "Rellenos", SOUTH, 84, 60, (("2.2", "1800"),), Decimal("0.75")),
    Leaf(2, "Zapatas eje A", NORTH, 98, 45, (("3.1", "130"), ("3.2", "11000")), Decimal("0.85")),
    Leaf(2, "Zapatas eje B", SOUTH, 126, 45, (("3.1", "110"), ("3.2", "10000")), Decimal("0.70")),
    Leaf(3, "Tubería principal", NORTH, 154, 60, (("4.1", "900"),), Decimal("0.80")),
    Leaf(3, "Cámaras de inspección", SOUTH, 196, 60, (("4.2", "18"),), baseline=False),
]
CHARGES = [
    ChargeSpec(1, "Administración", Decimal("8"), BASE_DIRECT),
    ChargeSpec(2, "Imprevistos", Decimal("3"), BASE_DIRECT),
    ChargeSpec(3, "Utilidad", Decimal("5"), BASE_DIRECT),
    ChargeSpec(4, "IVA sobre utilidad", Decimal("19"), line_base(3)),
]
#: Un PDF mínimo como soporte de ejemplo (se sube de verdad al almacén configurado).
DEMO_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
EQUIPMENT_RATE = Decimal("180000")
TRIP_PRICE = Decimal("85000")


class Cost(NamedTuple):
    #: Días desde el inicio del proyecto.
    offset: int
    kind: Any
    scope: Any
    #: Códigos de los ítems (`item`, `selection`).
    codes: tuple[str, ...]
    #: Código del capítulo (`chapter`, `selection`).
    chapter: str
    amount: str
    description: str
    third_party: str
    document_type: Any
    #: Nombre de la tarea (opcional).
    task: str = ""


K, S, DOC = CostKind, CostScope, CostDocumentType
COSTS = [
    Cost(10, K.MATERIALS, S.ITEM, ("1.1",), "", "11800000", "Estacas, pintura y mojones",
         "Topografía del Norte SAS", DOC.INVOICE, "Localización y replanteo"),
    Cost(70, K.RENTED_EQUIPMENT, S.ITEM, ("2.1",), "", "18500000",
         "Retroexcavadora alquilada (contratista)", "Alquileres del Valle", DOC.INVOICE,
         "Excavación frente sur"),
    Cost(105, K.MATERIALS, S.ITEM, ("3.1",), "", "86000000", "Concreto premezclado 3000 psi",
         "Concretos SA", DOC.INVOICE, "Zapatas eje A"),
    Cost(110, K.MATERIALS, S.ITEM, ("3.2",), "", "61000000", "Acero de refuerzo 60000 psi",
         "Aceros de Colombia", DOC.INVOICE, "Zapatas eje A"),
    Cost(130, K.LABOR, S.SELECTION, ("3.1", "3.2"), "3", "27000000",
         "Cuadrilla de estructura (quincenas)", "Cuadrilla Pérez", DOC.COLLECTION_ACCOUNT),
    Cost(160, K.MATERIALS, S.ITEM, ("4.1",), "", "54000000", "Tubería PVC de 6 pulgadas",
         "Tuberías y Accesorios SAS", DOC.INVOICE, "Tubería principal"),
    Cost(165, K.OTHER, S.CHAPTER, (), "1", "3500000", "Pólizas y trámites",
         "Seguros del Sur", DOC.RECEIPT),
]  # fmt: skip

#: (código, nombre, unidad, categoría) del catálogo de ejemplo (de la organización).
#: (documento, nombre, cargo, jornal) de los trabajadores de ejemplo (pieza 6d).
WORKERS = (
    ("1012345678", "Pedro Pérez (ejemplo)", "Oficial", "85000.00"),
    ("52123456", "María Gómez (ejemplo)", "Ayudante", "65000.00"),
    ("80111222", "Luis Torres (ejemplo)", "Oficial", "85000.00"),
    ("79333444", "Ana Rojas (ejemplo)", "Ayudante", "65000.00"),
)


MATERIALS = [
    ("CEM-01", "Cemento gris 50 kg", "und", "Cementos"),
    ("ARE-01", "Arena de río", "m3", "Agregados"),
    ("ACE-12", "Varilla de 1/2 pulgada", "kg", "Aceros"),
    ("TUB-06", "Tubería PVC de 6 pulgadas", "ml", "Redes"),
]


class ContractSpec(NamedTuple):
    """Objeto, contratista y precios unitarios (en el orden de sus líneas) de un contrato."""

    purpose: str
    contractor: str
    prices: tuple[str, ...]


@dataclass(frozen=True)
class ControlProfile:
    """Lo que cambia de una obra de ejemplo a otra (demo de portafolio, ⚑7 del plan).

    Los valores por defecto son los de este comando. Las diez hojas del cronograma se usan por
    **posición** (la 0 es el replanteo, la 3 y la 4 las del ítem 2.1, la 6 y la 7 las del
    capítulo 3, la 8 la del 4.1 y la 9 la del 4.2, sin línea base), igual que los códigos de los
    ítems (`1.1` … `4.2`): un perfil cambia nombres, unidades y cifras, no la forma."""

    project_code: str = "CTL"
    budget_name: str = BUDGET_NAME
    level: str = "Frente"
    chapters: list[tuple[str, str, list[tuple[str, str, str, str, str]]]] = field(
        default_factory=lambda: CHAPTERS
    )
    stages: list[str] = field(default_factory=lambda: STAGES)
    leaves: list[Leaf] = field(default_factory=lambda: LEAVES)
    costs: list[Cost] = field(default_factory=lambda: COSTS)
    payroll: Cost = Cost(0, K.PAYROLL, S.INDIRECT, (), "", "9200000",
                         "Nómina de dirección de obra", "Nómina interna", DOC.PAYROLL)  # fmt: skip
    duplicate: Cost = Cost(90, K.MATERIALS, S.ITEM, ("2.2",), "", "7200000",
                           "Material de relleno (factura duplicada)", "Agregados del Río",
                           DOC.INVOICE)  # fmt: skip
    draft: Cost = Cost(0, K.MATERIALS, S.ITEM, ("4.1",), "", "6400000", "Accesorios de tubería",
                       "Tuberías y Accesorios SAS", DOC.INVOICE, "Tubería principal")  # fmt: skip
    rejected: Cost = Cost(0, K.OTHER, S.INDIRECT, (), "", "850000",
                          "Viáticos de la inspección técnica", "", DOC.RECEIPT)  # fmt: skip
    materials: list[tuple[str, str, str, str]] = field(default_factory=lambda: MATERIALS)
    supplier: tuple[str, str] = ("Ferretería El Constructor", "900123456")
    warehouses: tuple[str, str] = ("Almacén principal", "Frente norte")
    workers: tuple[tuple[str, str, str, str], ...] = WORKERS
    #: Semanas de tareo aprobadas (la siguiente queda en borrador).
    timesheet_weeks: int = 1
    #: (código del tipo, nombre del tipo, código, nombre, actividad) del equipo propio.
    equipment: tuple[str, str, str, str, str] = (
        "RET-DEMO", "Retroexcavadora (ejemplo)", "RE-DEMO-01", "Retroexcavadora de ejemplo",
        "Excavación mecánica",
    )  # fmt: skip
    #: (material, origen, destino, transportador, placa) de los viajes de terceros.
    trip: tuple[str, str, str, str, str] = (
        "Gravas (ejemplo)", "Cantera La Esperanza", "Obra de ejemplo", "Transportes de ejemplo",
        "DEMO01",
    )  # fmt: skip
    earthworks: ContractSpec = ContractSpec(
        "Movimiento de tierras: excavación y rellenos", "Excavaciones Andinas SAS",
        ("26000", "42000"),
    )  # fmt: skip
    amendment: str = "Mayor volumen de excavación en el frente sur"
    piecework: ContractSpec = ContractSpec(
        "Armado de acero de zapatas", "Cuadrilla Pérez", ("1200",)
    )
    networks: ContractSpec = ContractSpec(
        "Tubería principal", "Tuberías y Accesorios SAS", ("70000",)
    )
    pending: ContractSpec = ContractSpec(
        "Cámaras de inspección", "Redes del Valle SAS", ("2300000",)
    )

    @property
    def names(self) -> list[str]:
        return [leaf.name for leaf in self.leaves]

    def quantity(self, code: str) -> str:
        return next(q for _, _, rows in self.chapters for c, _, _, q, _ in rows if c == code)


DEFAULT_PROFILE = ControlProfile()


def _row(item: BudgetItem, quantity: Decimal, note: str = "") -> dict[str, Any]:
    return {
        "item_id": str(item.pk),
        "location_id": None,
        "quantity": str(quantity.quantize(QUANTITY)),
        "note": note,
    }


class ControlSeeder:
    def __init__(
        self,
        org: Organization,
        admin: AppUser,
        today: date,
        profile: ControlProfile = DEFAULT_PROFILE,
        *,
        resident: AppUser | None = None,
        operator: AppUser | None = None,
    ) -> None:
        self.org = org
        self.admin = admin
        self.today = today
        self.profile = profile
        self.names = profile.names
        #: Quien registra (no aprueba lo suyo); sin él, `_resident` crea uno de ejemplo.
        self.resident_user = resident
        #: Quien captura los registros de avance (por defecto, el administrador).
        self.operator = operator or admin
        self.ctx = resolve_request_context(Principal(user_id=admin.pk, org_id=org.pk))
        self.seq = highest_change_seq(self.ctx)
        self.uid = 0
        self.records = 0
        self.costs = 0
        self.chapters: dict[str, BudgetItem] = {}

    def _next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def run(self, name: str) -> Project:
        start = self.today - timedelta(days=182)
        start -= timedelta(days=start.weekday())
        project = Project.objects.create(
            org=self.org,
            name=name,
            code=self.profile.project_code,
            created_by=self.admin,
            status_date=self.today,
        )
        save_levels(self.ctx, project, [LevelSpec(self.profile.level)])
        items = self._budget(project)
        template, _ = FormTemplate.objects.get_or_create(org=self.org, name=FORM_NAME)
        self.version, _ = FormTemplateVersion.objects.get_or_create(
            org=self.org,
            template=template,
            version_number=1,
            defaults={
                "name": FORM_NAME,
                "definition": DEMO_FORM_DEFINITION,
                "change_seq": self._next_seq(),
                "published_at": timezone.now(),
            },
        )
        self.device = Device.objects.create(
            id=uuid.uuid4(),
            org=self.org,
            owner=self.operator,
            platform="android",
            app_version="0.16.0",
        )
        tasks = self._schedule(project, start, items)
        # Los casos de los avisos.
        self._approved(
            tasks[self.names[5]],
            start + timedelta(days=100),
            [_row(items["2.2"], Decimal("-15"), "Ajuste por recálculo de topografía")],
        )
        self._approved(
            tasks[self.names[3]],
            start + timedelta(days=44),
            [_row(items["2.2"], Decimal("40"), "Relleno puntual no planeado")],
        )
        self._record(tasks[self.names[6]], self.today, [_row(items["3.1"], Decimal("5"))])
        self._costs(project, start, items, tasks)
        self._contracts(project, start, items, tasks)
        self._materials(project, start, items, tasks)
        self._labor(project, start, items, tasks)
        # Para quien siembra encima (la demo de portafolio).
        self.start, self.items, self.tasks = start, items, tasks
        return project

    def _budget(self, project: Project) -> dict[str, BudgetItem]:
        budget = Budget.objects.create(
            org=self.org,
            project=project,
            name=self.profile.budget_name,
            code=self.profile.project_code,
            created_by=self.admin,
        )
        direct = sum(
            (
                Decimal(q) * Decimal(p)
                for _, _, rows in self.profile.chapters
                for _, _, _, q, p in rows
            ),
            Decimal(0),
        )
        charges = compute_charges(money(direct), CHARGES)
        version = BudgetVersion.objects.create(
            org=self.org,
            budget=budget,
            number=1,
            status=BudgetVersionStatus.APPLIED,
            label="Contractual",
            file_name="ejemplo-control.xlsx",
            source_file=b"",
            uploaded_by=self.admin,
            applied_at=timezone.now(),
            direct_cost=money(direct),
            total=charges.total,
        )
        BudgetCharge.objects.bulk_create(
            [
                BudgetCharge(
                    org=self.org,
                    version=version,
                    order=line.order,
                    name=line.name,
                    pct=line.pct,
                    base=line.base,
                    amount=line.amount,
                )
                for line in charges.lines
            ]
        )
        budget.contractual_version = version
        budget.save(update_fields=["contractual_version"])
        items: dict[str, BudgetItem] = {}
        values: list[BudgetItemVersion] = []
        for code, description, rows in self.profile.chapters:
            chapter = BudgetItem.objects.create(org=self.org, budget=budget, code=code)
            self.chapters[code] = chapter
            values.append(
                BudgetItemVersion(
                    org=self.org,
                    version=version,
                    item=chapter,
                    kind=BudgetRowKind.CHAPTER,
                    sort_order=len(values),
                    description=description,
                    total=money(sum((Decimal(q) * Decimal(p) for *_, q, p in rows), Decimal(0))),
                )
            )
            for item_code, item_description, unit, quantity, price in rows:
                item = BudgetItem.objects.create(org=self.org, budget=budget, code=item_code)
                items[item_code] = item
                values.append(
                    BudgetItemVersion(
                        org=self.org,
                        version=version,
                        item=item,
                        kind=BudgetRowKind.ITEM,
                        sort_order=len(values),
                        description=item_description,
                        unit=unit,
                        quantity=Decimal(quantity),
                        unit_price=Decimal(price),
                        total=money(Decimal(quantity) * Decimal(price)),
                        parent=chapter,
                    )
                )
        BudgetItemVersion.objects.bulk_create(values)
        return items

    def _task(
        self,
        project: Project,
        outline: str,
        name: str,
        *,
        start: date,
        finish: date,
        parent: Task | None = None,
        summary: bool = False,
        milestone: bool = False,
        baseline: bool = True,
        location: Any = None,
    ) -> Task:
        self.uid += 1
        task = Task.objects.create(
            org=self.org,
            project=project,
            uid=self.uid,
            sort_order=self.uid,
            wbs=outline,
            outline_number=outline,
            outline_level=outline.count(".") + 1,
            parent=parent,
            stage=parent,
            name=name,
            is_summary=summary,
            is_milestone=milestone,
            start=start,
            finish=finish,
            baseline_start=start if baseline else None,
            baseline_finish=finish if baseline else None,
            location=location,
        )
        if parent is None:
            task.stage = task
            task.save(update_fields=["stage"])
        return task

    def _schedule(
        self, project: Project, start: date, items: dict[str, BudgetItem]
    ) -> dict[str, Task]:
        levels = project_levels(self.ctx, project)
        tasks: dict[str, Task] = {}
        end = start
        for index, stage_name in enumerate(self.profile.stages):
            own = [leaf for leaf in self.profile.leaves if leaf.stage == index]
            stage = self._task(
                project,
                str(index + 1),
                stage_name,
                start=start + timedelta(days=min(leaf.offset for leaf in own)),
                finish=start + timedelta(days=max(leaf.offset + leaf.duration for leaf in own)),
                summary=True,
            )
            for number, leaf in enumerate(own, start=1):
                begin = start + timedelta(days=leaf.offset)
                finish = begin + timedelta(days=leaf.duration)
                end = max(end, finish)
                node, _ = load_tree(self.ctx, project).ensure(self.ctx, levels, (leaf.front,))
                task = self._task(
                    project,
                    f"{index + 1}.{number}",
                    leaf.name,
                    start=begin,
                    finish=finish,
                    parent=stage,
                    baseline=leaf.baseline,
                    location=node,
                )
                for code, quantity in leaf.plan:
                    QuantityPlan.objects.create(
                        org=self.org,
                        project=project,
                        task=task,
                        item=items[code],
                        planned_quantity=Decimal(quantity),
                        updated_by=self.admin,
                    )
                self._progress(task, leaf, items, begin, finish)
                tasks[leaf.name] = task
        self._task(
            project,
            str(len(self.profile.stages) + 1),
            "Entrega de obra",
            start=end,
            finish=end,
            milestone=True,
        )
        return tasks

    def _progress(
        self, task: Task, leaf: Leaf, items: dict[str, BudgetItem], begin: date, end: date
    ) -> None:
        """Avance validado cada semana, al ritmo de la línea base por el rendimiento."""
        if leaf.pct is not None:
            if begin <= self.today:
                self._approved(
                    task, min(self.today, begin + timedelta(days=10)), [], Decimal(leaf.pct)
                )
            return
        targets = {code: Decimal(quantity) * leaf.performance for code, quantity in leaf.plan}
        weeks = max(1, (end - begin).days // 7)
        done = dict.fromkeys(targets, Decimal(0))
        day = begin + timedelta(days=2)
        while day <= self.today and any(done[code] < targets[code] for code in targets):
            rows = []
            for code, target in targets.items():
                step = min(target / weeks, target - done[code]).quantize(QUANTITY)
                if step > 0:
                    done[code] += step
                    rows.append(_row(items[code], step))
            if rows:
                self._approved(task, day, rows)
            day += timedelta(days=7)

    def _record(
        self, task: Task, day: date, rows: list[dict[str, Any]], pct: Decimal | None = None
    ) -> Record:
        self.records += 1
        return Record.objects.create(
            id=uuid.uuid4(),
            org=self.org,
            change_seq=self._next_seq(),
            template_version=self.version,
            answers={},
            captured_at=timezone.make_aware(datetime.combine(day, time(10))),
            device=self.device,
            created_by=self.operator,
            task=task,
            progress_pct=pct,
            quantities=rows,
        )

    def _approved(
        self, task: Task, day: date, rows: list[dict[str, Any]], pct: Decimal | None = None
    ) -> None:
        RecordReview.objects.create(
            org=self.org,
            record=self._record(task, day, rows, pct),
            status=RecordReviewStatus.APPROVED,
            reviewer=self.admin,
        )

    def _resident(self) -> AppUser:
        """Quien registra los costos de ejemplo: nadie aprueba lo suyo."""
        if self.resident_user is not None:
            return self.resident_user
        username = f"residente-{self.org.pk.hex[:8]}"
        user = AppUser.objects.filter(username=username).first()
        if user is None:
            user = AppUser.objects.create_user(
                username=username,
                email=f"{username}@example.com",
                password=None,
                org=self.org,
                display_name="Residente de obra (ejemplo)",
            )
            Membership.objects.create(org=self.org, user=user, role=Role.SUPERVISOR)
        return user

    def _cost(
        self,
        project: Project,
        items: dict[str, BudgetItem],
        tasks: dict[str, Task],
        cost: Cost,
        day: date,
        *,
        author: AppUser,
        status: Any = CostStatus.APPROVED,
        support: Any = None,
        note: str = "",
    ) -> CostEntry:
        self.costs += 1
        decided = status != CostStatus.DRAFT
        chapter = self.chapters[cost.chapter] if cost.chapter else None
        if cost.scope == CostScope.ITEM:
            chapter = self.chapters[cost.codes[0].split(".")[0]]
        entry = CostEntry.objects.create(
            org=self.org,
            project=project,
            incurred_on=day,
            kind=cost.kind,
            description=cost.description,
            amount=Decimal(cost.amount),
            third_party=cost.third_party,
            document_type=cost.document_type,
            document_number=f"D-{self.costs:04d}",
            scope=cost.scope,
            chapter=chapter,
            task=tasks.get(cost.task) if cost.task else None,
            status=status,
            created_by=author,
            updated_by=author,
            decided_by=self.admin if decided else None,
            decided_at=timezone.now() if decided else None,
            decision_note=note,
            attachment=support,
            attachment_name="factura-ejemplo.pdf" if support is not None else "",
        )
        for code in cost.codes:
            CostEntryItem.objects.create(org=self.org, entry=entry, item=items[code])
        return entry

    def _costs(
        self,
        project: Project,
        start: date,
        items: dict[str, BudgetItem],
        tasks: dict[str, Task],
    ) -> None:
        resident = self._resident()
        support = store_upload(
            SimpleUploadedFile("factura-ejemplo.pdf", DEMO_PDF, content_type="application/pdf")
        )
        for cost in self.profile.costs:
            self._cost(
                project, items, tasks, cost, start + timedelta(days=cost.offset),
                author=resident, support=support,
            )  # fmt: skip
        payroll = self.profile.payroll
        day = start + timedelta(days=27)
        while day <= self.today:
            self._cost(project, items, tasks, payroll, day, author=resident, support=support)
            day += timedelta(days=30)
        # Un reverso: factura registrada dos veces.
        twice = self.profile.duplicate
        duplicate = self._cost(
            project, items, tasks, twice, start + timedelta(days=twice.offset), author=resident,
            support=support,
        )  # fmt: skip
        reversal = CostEntry.objects.create(
            org=self.org,
            project=project,
            incurred_on=self.today - timedelta(days=10),
            kind=duplicate.kind,
            description=f"Reverso: {duplicate.description}",
            amount=-duplicate.amount,
            third_party=duplicate.third_party,
            document_type=duplicate.document_type,
            document_number=duplicate.document_number,
            scope=duplicate.scope,
            chapter=duplicate.chapter,
            status=CostStatus.APPROVED,
            created_by=self.admin,
            updated_by=self.admin,
            decided_by=self.admin,
            decided_at=timezone.now(),
            decision_note="Factura registrada dos veces",
            reverses=duplicate,
        )
        for code in twice.codes:
            CostEntryItem.objects.create(org=self.org, entry=reversal, item=items[code])
        # Uno por aprobar (sin soporte) y uno rechazado.
        self._cost(
            project, items, tasks, self.profile.draft, self.today - timedelta(days=3),
            author=resident, status=CostStatus.DRAFT,
        )  # fmt: skip
        self._cost(
            project, items, tasks, self.profile.rejected, self.today - timedelta(days=5),
            author=resident, status=CostStatus.REJECTED, note="Falta la factura",
        )  # fmt: skip
        self._equipment(project, start, items)
        self._trips(project, start, resident)

    def _equipment(self, project: Project, start: date, items: dict[str, BudgetItem]) -> None:
        """Una retroexcavadora propia: 8 h por semana en la excavación; una de cada tres
        jornadas sin ítem (va a "sin asignar")."""
        type_code, type_name, code, name, activity = self.profile.equipment
        kind, _ = EquipmentType.objects.get_or_create(
            org=self.org, code=type_code, defaults={"name": type_name}
        )
        machine, _ = Equipment.objects.get_or_create(
            org=self.org,
            code=code,
            defaults={
                "name": name,
                "equipment_type": kind,
                "ownership": EquipmentOwnership.OWN,
                "created_by": self.admin,
                "updated_by": self.admin,
            },
        )
        begin, end = time(7), time(15)
        hours = usage_hours(begin, end)
        for week in range(16):
            day = start + timedelta(days=37 + 7 * week)
            if day > self.today:
                break
            EquipmentUsage.objects.create(
                org=self.org,
                equipment=machine,
                project=project,
                operator=self.admin,
                usage_date=day,
                start_time=begin,
                end_time=end,
                activity=activity,
                status=EquipmentUsageStatus.COMPLETED,
                budget_item=None if week % 3 == 2 else items["2.1"],
                billable_hours=hours,
                hourly_rate=EQUIPMENT_RATE,
                cost=usage_cost(hours, EQUIPMENT_RATE),
                created_by=self.admin,
                updated_by=self.admin,
            )

    def _trips(self, project: Project, start: date, resident: AppUser) -> None:
        """Tres viajes de gravas de un transportador (transporte de terceros)."""
        name, origin, destination, carrier, plate = self.profile.trip
        material, _ = TransportMaterial.objects.get_or_create(org=self.org, name=name)
        route, _ = TransportRoute.objects.get_or_create(
            org=self.org,
            origin=origin,
            destination=destination,
            defaults={"distance_km": Decimal("12.5")},
        )
        contractor, _ = TransportContractor.objects.get_or_create(org=self.org, name=carrier)
        vehicle, _ = TransportVehicle.objects.get_or_create(
            org=self.org, plate=plate, defaults={"contractor": contractor}
        )
        volume = Decimal("14")
        for offset in (40, 55, 70):
            number = (
                Trip.objects.filter(org=self.org).aggregate(top=Max("number"))["top"] or 0
            ) + 1
            Trip.objects.create(
                id=uuid.uuid4(),
                org=self.org,
                number=number,
                recorded_at=timezone.make_aware(
                    datetime.combine(start + timedelta(days=offset), time(9))
                ),
                vehicle=vehicle,
                project=project,
                route=route,
                distance_km=route.distance_km,
                material=material,
                volume_m3=volume,
                unit_price=TRIP_PRICE,
                amount=money(volume * TRIP_PRICE),
                requested_by=self.admin,
                dispatched_by=resident,
                received_by=self.admin,
                created_by=self.admin,
            )

    def _upload(self) -> Any:
        return SimpleUploadedFile("acta-firmada.pdf", DEMO_PDF, content_type="application/pdf")

    def _certificate(
        self,
        project: Project,
        contract_id: Any,
        start: date,
        end: date,
        *,
        author: Any,
        approver: Any | None,
        lines: tuple[CertificateLineData, ...] = (),
        settlement: bool = False,
    ) -> Any:
        """Prepara un acta (con el firmado subido) y, si hay `approver`, la aprueba."""
        certificate = contract_certificates.create_certificate(
            author, project, contract_id, CertificateData(start, end, lines), settlement=settlement
        )
        contract_certificates.attach_signed(
            author, project, contract_id, certificate.pk, self._upload(), "acta-firmada.pdf"
        )
        if approver is None:
            return certificate
        return contract_certificates.approve_certificate(
            approver, project, contract_id, certificate.pk
        )

    def _contracts(
        self,
        project: Project,
        start: date,
        items: dict[str, BudgetItem],
        tasks: dict[str, Task],
    ) -> None:
        """Contratos por los servicios: el residente (Revisor de Costos) prepara y el
        administrador aprueba; en la liquidación, al revés."""
        resident = self._resident()
        set_section_grant(
            self.ctx,
            user_id=resident.pk,
            section=Section.COSTS,
            role=SectionRole.REVIEWER,
            scope=AccessScope.ORGANIZATION,
        )
        office = resolve_request_context(Principal(user_id=resident.pk, org_id=self.org.pk))
        admin = self.ctx
        aiu = tuple(CHARGES)
        withholdings = (
            ChargeSpec(1, "Retención en la fuente", Decimal("2"), BASE_DIRECT),
            ChargeSpec(2, "ReteICA", Decimal("0.966"), BASE_DIRECT),
            ChargeSpec(3, "ReteIVA", Decimal("15"), line_base(4)),
        )

        def line(code: str, quantity: str, price: str, *names: str) -> LineData:
            return LineData(
                items[code].pk, tuple(tasks[name].pk for name in names), "", Decimal(quantity),
                Decimal(price),
            )  # fmt: skip

        def contract(data: ContractData, *, approve: bool = True) -> Any:
            created = contract_services.create_contract(office, project, data)
            if approve:
                contract_services.approve_contract(admin, project, created.pk)
            return created

        def day(offset: int) -> date:
            return start + timedelta(days=offset)

        p, n = self.profile, self.names
        # SC-001: movimiento de tierras, con un otrosí y tres actas (la tercera, anulada).
        earthworks = contract(
            ContractData(
                kind=str(ContractKind.SUBCONTRACT), number="SC-001",
                purpose=p.earthworks.purpose,
                contractor=p.earthworks.contractor, starts_on=day(30), ends_on=day(150),
                advance_pct=Decimal("20"), retention_pct=Decimal("5"),
                lines=(
                    line("2.1", p.quantity("2.1"), p.earthworks.prices[0], n[3], n[4]),
                    line("2.2", p.quantity("2.2"), p.earthworks.prices[1], n[5]),
                ),
                charges=aiu, deductions=withholdings,
            )
        )  # fmt: skip
        excavation = contract_services.active_lines(
            ContractLine.objects.filter(contract=earthworks)
        ).get(item=items["2.1"])
        amendment = contract_services.create_amendment(
            office, project, earthworks.pk,
            AmendmentData(day(80), p.amendment, day(200),
                          (IncreaseData(excavation.pk, Decimal("200")),)),
        )  # fmt: skip
        contract_services.approve_amendment(admin, project, earthworks.pk, amendment.pk)
        self._certificate(project, earthworks.pk, day(30), day(90), author=office, approver=admin)
        self._certificate(project, earthworks.pk, day(91), day(150), author=office, approver=admin)
        closing = (CertificateLineData(excavation.pk, Decimal("20"), "Medición de cierre"),)
        wrong = self._certificate(project, earthworks.pk, day(151), day(170), author=office,
                                  approver=admin, lines=closing)  # fmt: skip
        contract_certificates.void_certificate(
            admin, project, earthworks.pk, wrong.pk, "Error en la medición de cierre"
        )
        self._certificate(project, earthworks.pk, day(151), self.today - timedelta(days=3),
                          author=office, approver=None, lines=closing)  # fmt: skip
        # DT-001: destajo de armado de acero (va al libro como mano de obra); vencido.
        steel = contract(
            ContractData(
                kind=str(ContractKind.PIECEWORK), number="DT-001",
                purpose=p.piecework.purpose,
                contractor=p.piecework.contractor, starts_on=day(98), ends_on=day(170),
                advance_pct=Decimal("0"), retention_pct=Decimal("0"),
                lines=(line("3.2", p.quantity("3.2"), p.piecework.prices[0], n[6], n[7]),),
            )
        )  # fmt: skip
        self._certificate(project, steel.pk, day(98), day(160), author=office, approver=admin)
        # SC-002: redes, con un acta y la liquidación (la prepara el Gestor y aprueba otro).
        networks = contract(
            ContractData(
                kind=str(ContractKind.SUBCONTRACT), number="SC-002", purpose=p.networks.purpose,
                contractor=p.networks.contractor, starts_on=day(150), ends_on=day(260),
                advance_pct=Decimal("0"), retention_pct=Decimal("5"),
                lines=(line("4.1", p.quantity("4.1"), p.networks.prices[0], n[8]),),
                charges=(ChargeSpec(1, "IVA", Decimal("19"), BASE_DIRECT),),
            )
        )  # fmt: skip
        self._certificate(project, networks.pk, day(150), self.today - timedelta(days=10),
                          author=office, approver=admin)  # fmt: skip
        self._certificate(project, networks.pk, self.today - timedelta(days=9),
                          self.today - timedelta(days=1), author=admin, approver=office,
                          settlement=True)  # fmt: skip
        # SC-003: borrador por aprobar (en la bandeja del administrador).
        contract(
            ContractData(
                kind=str(ContractKind.SUBCONTRACT), number="SC-003",
                purpose=p.pending.purpose,
                contractor=p.pending.contractor, starts_on=day(196), ends_on=day(256),
                advance_pct=Decimal("10"), retention_pct=Decimal("5"),
                lines=(line("4.2", p.quantity("4.2"), p.pending.prices[0], n[9]),),
                charges=(ChargeSpec(1, "IVA", Decimal("19"), BASE_DIRECT),),
            ),
            approve=False,
        )  # fmt: skip

    def _materials(
        self,
        project: Project,
        start: date,
        items: dict[str, BudgetItem],
        tasks: dict[str, Task],
    ) -> None:
        """Materiales por los servicios: el residente (Revisor de Costos desde `_contracts`)
        registra y el administrador aprueba. El catálogo es de la organización: se reutiliza
        si ya existe."""
        office = resolve_request_context(Principal(user_id=self._resident().pk, org_id=self.org.pk))
        admin = self.ctx
        stock = {
            code: Material.objects.get_or_create(
                org=self.org, code=code, defaults={"name": name, "unit": unit, "category": cat}
            )[0]
            for code, name, unit, cat in self.profile.materials
        }
        main = create_warehouse(office, project, self.profile.warehouses[0])
        cement, sand, steel = (code for code, *_ in self.profile.materials[:3])
        first, second = self.names[6], self.names[7]
        north = create_warehouse(office, project, self.profile.warehouses[1])

        def day(offset: int) -> date:
            return start + timedelta(days=offset)

        def line(code: str, amount: str, price: str, dest: Any = None) -> PurchaseLineData:
            return PurchaseLineData(stock[code].pk, Decimal(amount), Decimal(price), dest)

        def purchase(kind: Any, warehouse: Any, number: str, offset: int, *lines: Any,
                     approve: bool = True) -> Any:  # fmt: skip
            data = PurchaseData(str(kind), warehouse.pk if warehouse else None,
                                *self.profile.supplier, "invoice", number,
                                day(offset) if offset >= 0 else self.today + timedelta(offset),
                                tuple(lines))  # fmt: skip
            created = material_purchases.create_purchase(
                office, project, data, upload=self._upload(), name="factura-ejemplo.pdf"
            )
            if approve:
                material_purchases.approve_purchase(admin, project, created.pk)
            return created

        def to_item(code: str, task: str) -> DestinationData:
            return DestinationData(str(CostScope.ITEM), (items[code].pk,), task_id=tasks[task].pk)

        def issue(warehouse: Any, when: date, dest: DestinationData, code: str, amount: str) -> Any:
            return material_movements.create_issue(office, project, IssueData(
                warehouse.pk, when, dest, (IssueLineData(stock[code].pk, Decimal(amount)),),
                received_by="Maestro de obra",
            ))  # fmt: skip

        W, DIRECT = PurchaseKind.WAREHOUSE, PurchaseKind.DIRECT
        purchase(W, main, "FE-2001", 95, line(cement, "400", "32000"),
                 line(steel, "12000", "4100"))  # fmt: skip
        purchase(W, main, "FE-2002", 120, line(cement, "300", "33500"))
        purchase(DIRECT, None, "FA-0077", 100,
                 line(sand, "30", "95000", to_item("3.1", first)))  # fmt: skip
        footing = issue(main, day(100), to_item("3.1", first), cement, "120")
        issue(main, day(105), to_item("3.2", first), steel, "4000")
        issue(main, day(130), to_item("3.1", second), cement, "150")
        returned = MaterialIssueLine.objects.get(issue=footing)
        material_movements.create_return(office, project, footing.pk, ReturnData(
            day(110), (ReturnLineData(returned.pk, Decimal("10")),)))  # fmt: skip
        moved = (IssueLineData(stock[cement].pk, Decimal("40")),)
        material_movements.create_transfer(
            office, project, TransferData(main.pk, north.pk, day(112), moved)
        )
        expected = StockBalance.objects.get(warehouse=main, material=stock[cement]).quantity
        adjustment = material_adjustments.create_adjustment(office, project, AdjustmentData(
            main.pk, day(140), INDIRECT,
            (AdjustmentLineData(stock[cement].pk, expected - Decimal("2")),)))  # fmt: skip
        material_adjustments.attach_count(office, project, adjustment.pk, self._upload(),
                                          "acta-de-conteo.pdf")  # fmt: skip
        material_adjustments.approve_adjustment(admin, project, adjustment.pk)
        cut = material_cuts.create_cut(office, project, day(140))
        material_cuts.attach_signed_report(office, project, cut.pk, self._upload(),
                                           "reporte-firmado.pdf")  # fmt: skip
        material_cuts.approve_cut(admin, project, cut.pk)
        # Después del corte: una salida sin cortar vieja (aviso) y una compra por aprobar.
        issue(north, self.today - timedelta(days=35), INDIRECT, cement, "5")
        purchase(W, main, "FE-2003", -2, line(steel, "2000", "4200"), approve=False)

    def _labor(
        self,
        project: Project,
        start: date,
        items: dict[str, BudgetItem],
        tasks: dict[str, Task],
    ) -> None:
        """Tareo por los servicios: el administrador lleva el registro; el residente (Revisor de
        Mano de obra) asigna, llena y firma; el administrador aprueba. El registro es de la
        organización: se reutiliza si ya existe."""
        resident = self._resident()
        set_section_grant(
            self.ctx, user_id=resident.pk, section=Section.LABOR, role=SectionRole.REVIEWER,
            scope=AccessScope.ORGANIZATION,
        )  # fmt: skip
        office = resolve_request_context(Principal(user_id=resident.pk, org_id=self.org.pk))
        admin = self.ctx
        hired = start - timedelta(days=14)
        if not BenefitFactor.objects.filter(org=self.org).exists():
            labor_registry.add_factor(
                admin,
                hired,
                Decimal("1.5200"),
                "Prestaciones, seguridad social, parafiscales y dotación",
            )
        crew = []
        for number, name, position, wage in self.profile.workers:
            worker = Worker.objects.filter(org=self.org, document_type="CC",
                                           document_number=number).first()  # fmt: skip
            if worker is None:
                worker = labor_registry.create_worker(
                    admin, WorkerData("CC", number, name, position, hired), Decimal(wage)
                )
            labor_assignments.create_assignment(office, project,
                                                AssignmentData(worker.pk, hired, None))  # fmt: skip
            crew.append(worker)
        if TimesheetLine.objects.filter(org=self.org, worker__in=crew).exists():
            # Otro proyecto de ejemplo con la misma cuadrilla: el registro ya tiene tareo esos
            # días y el tope de 1,5 jornales (entre obras) rechazaría una planilla igual.
            return
        monday = start + timedelta(days=98)
        footing = DestinationData(str(CostScope.ITEM), (items["3.1"].pk,),
                                  task_id=tasks[self.names[6]].pk)  # fmt: skip
        for week in range(self.profile.timesheet_weeks):
            begin = monday + timedelta(days=7 * week)
            approved = labor_timesheets.create_timesheet(
                office, project, begin, begin + timedelta(days=6)
            )
            days = [begin + timedelta(days=n) for n in range(6)]  # lunes a sábado
            lines = [
                TareoLineData(worker.pk, day, footing if n % 2 == 0 else INDIRECT,
                         Decimal("1") if day.weekday() < 5 else Decimal("0.5"))
                for n, worker in enumerate(crew)
                for day in days
            ]  # fmt: skip
            labor_timesheets.save_lines(office, project, approved.pk, lines, days)
            labor_timesheets.attach_signed(office, project, approved.pk, self._upload(),
                                           "planilla-firmada.pdf")  # fmt: skip
            labor_approval.approve_timesheet(admin, project, approved.pk)
        # La semana siguiente, en borrador (sin firmar).
        following = monday + timedelta(days=7 * self.profile.timesheet_weeks)
        draft = labor_timesheets.create_timesheet(
            office, project, following, following + timedelta(days=6)
        )
        labor_timesheets.save_lines(
            office, project, draft.pk,
            [TareoLineData(crew[0].pk, following, INDIRECT, Decimal("1"))], [following],
        )  # fmt: skip
        # La nómina del mes de la planilla aprobada (pagado un poco más que lo tareado).
        month_start = monday.replace(day=1)
        month_end = (month_start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        book = to_xlsx_book([("Nómina", ["Tipo de documento", "Número de documento",
                                         "Total pagado"],
                              [["CC", number, "800000"]
                               for number, *_ in self.profile.workers])])  # fmt: skip
        preview = labor_payroll.preview(admin, book, month_start, month_end, "nomina-ejemplo.xlsx")
        labor_payroll.apply(admin, preview.token)


class Command(BaseCommand):
    help = (
        "Siembra un proyecto de ejemplo para la página Control (costos, pieza 5) en una "
        "organización existente. Solo desarrollo y demos."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--org-name", default="SUNO Demo", help="Organización existente.")
        parser.add_argument(
            "--project-name", default=PROJECT_NAME, help="Nombre del proyecto a crear."
        )
        parser.add_argument(
            "--allow-production",
            action="store_true",
            help="Permite correrlo con DEBUG=False.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG and not options["allow_production"]:
            raise CommandError(
                "Solo para desarrollo (DEBUG=False). Usa --allow-production si lo quieres."
            )
        org = Organization.objects.filter(name=options["org_name"]).first()
        if org is None:
            raise CommandError(f"No existe la organización «{options['org_name']}».")
        admin = (
            AppUser.objects.filter(org=org, memberships__role__in=[Role.OWNER, Role.ADMIN])
            .order_by("date_joined")
            .first()
        )
        if admin is None:
            raise CommandError("La organización no tiene un administrador.")
        name = options["project_name"]
        if Project.objects.filter(org=org, name__iexact=name).exists():
            raise CommandError(f"Ya existe el proyecto «{name}». Usa --project-name.")
        with transaction.atomic():
            acquire_org_lock(org.pk)
            seeder = ControlSeeder(org, admin, timezone.localdate())
            project = seeder.run(name)
        self.stdout.write(
            self.style.SUCCESS(
                f"Proyecto de ejemplo listo: «{project.name}» ({seeder.records} registros, "
                f"{seeder.costs} costos). "
                f"Página: /plataforma/proyectos/{project.pk}/control/"
            )
        )
