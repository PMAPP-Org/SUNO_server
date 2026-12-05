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

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.db.models import Min, QuerySet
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

from .dates import last_closed_month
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


def first_activity_month(ctx: RequestContext, project: Project) -> date | None:
    """El mes más antiguo con movimientos aprobados del libro (también por su fecha de documento),
    costos automáticos o cantidades validadas (⚑D9); `None` sin actividad.

    Los rechazados no cuentan: uno con la fecha mal tecleada bloquearía la obra. Los borradores
    tampoco: no son costo todavía, y si se aprueban después de cerrar la guardia los corre al mes
    siguiente al último cerrado (spec 2.3), así que no tocan los meses anteriores."""
    ledger = (
        scoped_qs(ctx, CostEntry)
        .filter(project=project, status=CostStatus.APPROVED)
        .aggregate(first=Min("incurred_on"), late=Min("document_date"))
    )
    days = [
        ledger["first"],
        ledger["late"],
        scoped_qs(ctx, EquipmentUsage)
        .filter(
            project=project, status__in=COUNTED_USAGE, equipment__ownership=EquipmentOwnership.OWN
        )
        .aggregate(first=Min("usage_date"))["first"],
        _local_day(
            scoped_qs(ctx, Trip)
            .filter(project=project, vehicle__isnull=False)
            .aggregate(first=Min("recorded_at"))["first"]
        ),
        _local_day(
            approved(scoped_qs(ctx, Record).filter(task__project=project, deleted_at__isnull=True))
            .exclude(quantities=[])
            .aggregate(first=Min("captured_at"))["first"]
        ),
    ]
    found = [day for day in days if day is not None]
    return month_start(min(found)) if found else None


def _listed(
    items: list[Pending],
    rows: QuerySet[Any],
    level: str,
    kind: str,
    # `Any`: sin el plugin de Django, mypy no liga el tipo de la fila a las lambdas.
    text: Callable[[Any], str],
    url: Callable[[Any], str],
) -> None:
    found = list(rows[: MAX_LISTED + 1])
    for row in found[:MAX_LISTED]:
        items.append(Pending(level, kind, text(row), url(row)))
    if len(found) > MAX_LISTED:
        items.append(Pending(level, kind, f"y {rows.count() - MAX_LISTED} más"))


def check_close(
    ctx: RequestContext, project: Project, month: date, *, today: date | None = None
) -> CloseCheck:
    today = today or timezone.localdate()
    end = month_end(month)
    previous = add_months(month, -1)
    items: list[Pending] = []
    statuses = dict(
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, month__in=[month, previous])
        .values_list("month", "status")
    )
    last_closed = last_closed_month(ctx, project)
    if statuses.get(month) == PeriodStatus.CLOSED:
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
    first = first_activity_month(ctx, project)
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
    elif previous >= first and statuses.get(previous) != PeriodStatus.CLOSED:
        items.append(
            Pending(
                BLOCK,
                "previous_open",
                f"Cierra primero {label(previous)}: los meses se cierran en orden.",
            )
        )
    pk = project.pk
    _listed(
        items,
        scoped_qs(ctx, CostEntry)
        .filter(project=project, status=CostStatus.DRAFT, incurred_on__range=(month, end))
        .order_by("incurred_on", "created_at"),
        BLOCK, "ledger",
        lambda e: f"Borrador del libro: {e.description} ({e.incurred_on:%d/%m/%Y})",
        lambda e: reverse("costs:detail", args=[pk, e.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, MaterialPurchase)
        .filter(project=project, status="draft", purchased_on__range=(month, end))
        .order_by("number"),
        BLOCK, "purchase",
        lambda p: f"Compra {p.code} sin aprobar ({p.purchased_on:%d/%m/%Y})",
        lambda p: reverse("materials:purchase", args=[pk, p.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, ConsumptionCut)
        .filter(project=project, status="draft", period_end__range=(month, end))
        .order_by("number"),
        BLOCK, "cut",
        lambda c: f"{c.code} de consumos sin aprobar (hasta {c.period_end:%d/%m/%Y})",
        lambda c: reverse("materials:cut", args=[pk, c.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, InventoryAdjustment)
        .filter(project=project, status="draft", counted_on__range=(month, end))
        .order_by("number"),
        BLOCK, "adjustment",
        lambda a: f"Ajuste {a.code} sin aprobar ({a.counted_on:%d/%m/%Y})",
        lambda a: reverse("materials:adjustment", args=[pk, a.pk]),
    )  # fmt: skip
    labor = can_read_labor(ctx, project)
    _listed(
        items,
        scoped_qs(ctx, Timesheet)
        .filter(project=project, status="draft", starts_on__lte=end, ends_on__gte=month)
        .order_by("number"),
        BLOCK, "timesheet",
        lambda t: f"Tareo {t.code}",
        lambda t: reverse("labor:timesheet", args=[pk, t.pk]) if labor else "",
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, ContractCertificate)
        .filter(project=project, status__in=OPEN_STATES, period_end__range=(month, end))
        .select_related("contract")
        .order_by("contract__number", "number"),
        WARN, "certificate",
        lambda c: f"Acta {c.number} del contrato {c.contract.number} en curso "
        f"(hasta {c.period_end:%d/%m/%Y})",
        lambda c: reverse("contracts:certificate", args=[pk, c.contract_id, c.pk]),
    )  # fmt: skip
    return CloseCheck(month=month, items=tuple(items))
