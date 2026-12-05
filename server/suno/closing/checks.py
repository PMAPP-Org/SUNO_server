"""Validaciones antes de cerrar un mes (costos, pieza 7a, spec 2.6).

Bloquean: el mes ya cerrado, un mes anterior al último cerrado (la guardia lo trata como cerrado,
spec 2.3), el mes que no ha terminado, un mes anterior al primer mes con actividad de la obra o
cualquiera si la obra no tiene actividad (⚑D9, "rechazar meses previos"), el mes anterior abierto
(salvo en el primer mes de la obra) y los borradores con fecha del mes: del libro, compras,
cortes, ajustes (⚑D7) y planillas de tareo que lo tocan. Avisan: las actas en curso. "Sin aprobar"
es `draft` (⚑D8). La planilla se muestra como "Tareo TA-00x" y solo lleva enlace para quien lee
Mano de obra (ADR-0040).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.db.models import Count, F, Max, Min, QuerySet, Window
from django.db.models.functions import RowNumber
from django.urls import reverse
from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import (
    ConsumptionCut,
    ContractCertificate,
    CostEntry,
    CostStatus,
    EquipmentOwnership,
    EquipmentUsage,
    EquipmentUsageStatus,
    InventoryAdjustment,
    MaterialPurchase,
    PeriodClose,
    PeriodStatus,
    Project,
    Record,
    Timesheet,
    Trip,
)
from suno.core.models.contract import OPEN_STATES
from suno.core.policies import can_read_labor
from suno.core.scoping import scoped_qs
from suno.projects.field_progress import approved

from .months import add_months, label, month_end, month_start

BLOCK = "block"
WARN = "warn"
#: Pendientes listados por tipo (⚑D19); el resto, en una línea "y N más".
MAX_LISTED = 50
COUNTED_USAGE = (EquipmentUsageStatus.COMPLETED, EquipmentUsageStatus.IN_PROGRESS)


@dataclass(frozen=True)
class Pending:
    level: str
    kind: str
    label: str
    url: str = ""


@dataclass(frozen=True)
class CloseCheck:
    month: date
    items: tuple[Pending, ...]

    @property
    def blocking(self) -> tuple[Pending, ...]:
        return tuple(p for p in self.items if p.level == BLOCK)

    @property
    def warnings(self) -> tuple[Pending, ...]:
        return tuple(p for p in self.items if p.level == WARN)

    @property
    def can_close(self) -> bool:
        return not self.blocking


def _local_day(value: Any) -> date | None:
    return None if value is None else timezone.localtime(value).date()


def first_activity_months(ctx: RequestContext, projects: Sequence[Project]) -> dict[UUID, date]:
    """El mes más antiguo de cada obra con movimientos aprobados del libro (también por su fecha
    de documento), costos automáticos o cantidades validadas (⚑D9); sin actividad, la obra no
    aparece. Una consulta por fuente para todas las obras (la matriz de la organización, M1).

    Los rechazados no cuentan: uno con la fecha mal tecleada bloquearía la obra. Los borradores
    tampoco: no son costo todavía, y si se aprueban después de cerrar la guardia los corre al mes
    siguiente al último cerrado (spec 2.3), así que no tocan los meses anteriores."""
    ids = [project.pk for project in projects]
    found: dict[UUID, list[date]] = {}

    def add(rows: Iterable[tuple[UUID, Any]], local: bool = False) -> None:
        for project_id, value in rows:
            day = _local_day(value) if local else value
            if day is not None:
                found.setdefault(project_id, []).append(day)

    ledger = (
        scoped_qs(ctx, CostEntry)
        .filter(project_id__in=ids, status=CostStatus.APPROVED)
        .values("project_id")
        .annotate(first=Min("incurred_on"), late=Min("document_date"))
        .values_list("project_id", "first", "late")
    )
    for project_id, first, late in ledger:
        add([(project_id, first), (project_id, late)])
    add(
        scoped_qs(ctx, EquipmentUsage)
        .filter(
            project_id__in=ids,
            status__in=COUNTED_USAGE,
            equipment__ownership=EquipmentOwnership.OWN,
        )
        .values("project_id")
        .annotate(first=Min("usage_date"))
        .values_list("project_id", "first")
    )
    add(
        scoped_qs(ctx, Trip)
        .filter(project_id__in=ids, vehicle__isnull=False)
        .values("project_id")
        .annotate(first=Min("recorded_at"))
        .values_list("project_id", "first"),
        local=True,
    )
    add(
        approved(scoped_qs(ctx, Record).filter(task__project_id__in=ids, deleted_at__isnull=True))
        .exclude(quantities=[])
        .values("task__project_id")
        .annotate(first=Min("captured_at"))
        .values_list("task__project_id", "first"),
        local=True,
    )
    return {project_id: month_start(min(days)) for project_id, days in found.items()}


def first_activity_month(ctx: RequestContext, project: Project) -> date | None:
    """El primer mes con actividad de una obra (`first_activity_months`); `None` sin actividad."""
    return first_activity_months(ctx, [project]).get(project.pk)


def _listed(
    items: dict[UUID, list[Pending]],
    rows: QuerySet[Any],
    order: Sequence[str],
    level: str,
    kind: str,
    # `Any`: sin el plugin de Django, mypy no liga el tipo de la fila a las lambdas.
    text: Callable[[Any], str],
    url: Callable[[Any], str],
) -> None:
    """Hasta `MAX_LISTED` pendientes de cada obra y "y N más", en una sola consulta para todas
    las obras: el número de fila y el total por obra salen de funciones de ventana."""
    by_project = F("project_id")
    found = (
        rows.annotate(
            position=Window(RowNumber(), partition_by=by_project, order_by=list(order)),
            pending_total=Window(Count("pk"), partition_by=by_project),
        )
        .filter(position__lte=MAX_LISTED + 1)
        .order_by("project_id", *order)
    )
    for row in found:
        target = items[row.project_id]
        if row.position <= MAX_LISTED:
            target.append(Pending(level, kind, text(row), url(row)))
        else:
            target.append(Pending(level, kind, f"y {row.pending_total - MAX_LISTED} más"))


def check_close(
    ctx: RequestContext, project: Project, month: date, *, today: date | None = None
) -> CloseCheck:
    """Las validaciones de un mes de una obra (`check_close_many` con una sola obra)."""
    return check_close_many(ctx, [project], month, today=today)[project.pk]


def check_close_many(
    ctx: RequestContext, projects: Sequence[Project], month: date, *, today: date | None = None
) -> dict[UUID, CloseCheck]:
    """Las validaciones de `month` para varias obras con un número fijo de consultas, sin
    importar cuántas sean (la matriz de la organización valida cada obra visible, M1)."""
    today = today or timezone.localdate()
    end = month_end(month)
    previous = add_months(month, -1)
    ids = [project.pk for project in projects]
    statuses = {
        (project_id, period_month): status
        for project_id, period_month, status in scoped_qs(ctx, PeriodClose)
        .filter(project_id__in=ids, month__in=[month, previous])
        .values_list("project_id", "month", "status")
    }
    last_closed = dict(
        scoped_qs(ctx, PeriodClose)
        .filter(project_id__in=ids, status=PeriodStatus.CLOSED)
        .values("project_id")
        .annotate(last=Max("month"))
        .values_list("project_id", "last")
    )
    firsts = first_activity_months(ctx, projects)
    items: dict[UUID, list[Pending]] = {}
    for project in projects:
        items[project.pk] = _month_items(
            month,
            today,
            current=statuses.get((project.pk, month)),
            before=statuses.get((project.pk, previous)),
            last_closed=last_closed.get(project.pk),
            first=firsts.get(project.pk),
        )
    _listed(
        items,
        scoped_qs(ctx, CostEntry)
        .filter(project_id__in=ids, status=CostStatus.DRAFT, incurred_on__range=(month, end)),
        ("incurred_on", "created_at"),
        BLOCK, "ledger",
        lambda e: f"Borrador del libro: {e.description} ({e.incurred_on:%d/%m/%Y})",
        lambda e: reverse("costs:detail", args=[e.project_id, e.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, MaterialPurchase)
        .filter(project_id__in=ids, status="draft", purchased_on__range=(month, end)),
        ("number",),
        BLOCK, "purchase",
        lambda p: f"Compra {p.code} sin aprobar ({p.purchased_on:%d/%m/%Y})",
        lambda p: reverse("materials:purchase", args=[p.project_id, p.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, ConsumptionCut)
        .filter(project_id__in=ids, status="draft", period_end__range=(month, end)),
        ("number",),
        BLOCK, "cut",
        lambda c: f"{c.code} de consumos sin aprobar (hasta {c.period_end:%d/%m/%Y})",
        lambda c: reverse("materials:cut", args=[c.project_id, c.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, InventoryAdjustment)
        .filter(project_id__in=ids, status="draft", counted_on__range=(month, end)),
        ("number",),
        BLOCK, "adjustment",
        lambda a: f"Ajuste {a.code} sin aprobar ({a.counted_on:%d/%m/%Y})",
        lambda a: reverse("materials:adjustment", args=[a.project_id, a.pk]),
    )  # fmt: skip
    # Sin datos de los trabajadores; el enlace, solo para quien lee Mano de obra (ADR-0040).
    labor = {project.pk for project in projects if can_read_labor(ctx, project)}
    _listed(
        items,
        scoped_qs(ctx, Timesheet)
        .filter(project_id__in=ids, status="draft", starts_on__lte=end, ends_on__gte=month),
        ("number",),
        BLOCK, "timesheet",
        lambda t: f"Tareo {t.code}",
        lambda t: (
            reverse("labor:timesheet", args=[t.project_id, t.pk]) if t.project_id in labor else ""
        ),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, ContractCertificate)
        .filter(project_id__in=ids, status__in=OPEN_STATES, period_end__range=(month, end))
        .select_related("contract"),
        ("contract__number", "number"),
        WARN, "certificate",
        lambda c: f"Acta {c.number} del contrato {c.contract.number} en curso "
        f"(hasta {c.period_end:%d/%m/%Y})",
        lambda c: reverse("contracts:certificate", args=[c.project_id, c.contract_id, c.pk]),
    )  # fmt: skip
    return {
        project_id: CloseCheck(month=month, items=tuple(found))
        for project_id, found in items.items()
    }


def _month_items(
    month: date,
    today: date,
    *,
    current: str | None,
    before: str | None,
    last_closed: date | None,
    first: date | None,
) -> list[Pending]:
    """Lo que bloquea por el calendario: el mes ya cerrado o anterior al último cerrado, el mes
    sin terminar, la obra sin actividad o el mes anterior al primero, y el anterior abierto."""
    end = month_end(month)
    previous = add_months(month, -1)
    items: list[Pending] = []
    if current == PeriodStatus.CLOSED:
        items.append(Pending(BLOCK, "closed", f"{label(month)} ya está cerrado."))
    elif last_closed is not None and month < last_closed:
        items.append(
            Pending(
                BLOCK,
                "before_last_closed",
                f"No se puede cerrar {label(month)}: {label(last_closed)} ya está cerrado y los "
                "meses se cierran en orden.",
            )
        )
    if end >= today:
        items.append(
            Pending(
                BLOCK,
                "not_over",
                f"{label(month)} no ha terminado: se puede cerrar desde el "
                f"{end + timedelta(days=1):%d/%m/%Y}.",
            )
        )
    if first is None:
        items.append(
            Pending(
                BLOCK,
                "no_activity",
                "La obra no tiene actividad (movimientos aprobados del libro, costos automáticos "
                "ni cantidades validadas): no hay meses que cerrar.",
            )
        )
    elif month < first:
        items.append(
            Pending(
                BLOCK,
                "before_first",
                f"No se puede cerrar {label(month)}: el primer mes con actividad de la obra es "
                f"{label(first)}.",
            )
        )
    elif previous >= first and before != PeriodStatus.CLOSED:
        items.append(
            Pending(
                BLOCK,
                "previous_open",
                f"Cierra primero {label(previous)}: los meses se cierran en orden.",
            )
        )
    return items
