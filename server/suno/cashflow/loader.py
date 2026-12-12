"""Lo que el flujo de caja necesita de la BD (costos, pieza 7b, spec 2).

Reutiliza el control: `load_control_input` con costos y `compute` sin desgloses (BAC, EV, AC
directo y los costos automáticos) y, con las fechas actuales, solo el valor planeado por
periodo (`planned_by_period`, no un segundo `compute` entero: issue #170) para el restante
(⚑D6). Del libro, una consulta agregada por día y tipo (sin las actas, los cortes de consumo
ni los ajustes de inventario); de las actas, una con sus fechas en el libro (⚑D9); de las
compras a bodega, una (⚑D12); de los contratos, una. Todo hasta `today`, que en la foto del
cierre es el último día del mes (⚑D10).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Min, Q, Sum
from django.utils import timezone

from suno.closing.months import month_start
from suno.control.actual_cost import EQUIPMENT, TRANSPORT
from suno.control.earned_value import ControlInput, ControlResult, compute, planned_by_period
from suno.control.loader import load_control_input
from suno.control.periods import MONTH, PeriodRangeError
from suno.core.context import RequestContext
from suno.core.models import (
    CertificateStatus,
    Contract,
    ContractCertificate,
    ContractStatus,
    CostEntry,
    CostKind,
    CostStatus,
    MaterialPurchase,
    MaterialStatus,
    PeriodSnapshot,
    PeriodStatus,
    Project,
    PurchaseKind,
)
from suno.core.scoping import get_organization, scoped_qs

from .calc import Cashflow, CashflowInput, Caused, ContractTerms, compute_cashflow

ZERO = Decimal("0.00")
#: Nómina y tareo: se pagan el mismo día (spec 2.1). Un acta de destajo no (⚑D8).
SAME_DAY_KINDS = frozenset({str(CostKind.PAYROLL), str(CostKind.LABOR)})
AUTOMATIC = frozenset({EQUIPMENT, TRANSPORT})


def current_schedule(data: ControlInput) -> ControlInput:
    """El mismo control con las fechas **actuales** de las tareas y sin costos: la forma del
    trabajo pendiente (spec 2.3, ⚑D6)."""
    tasks = {
        pk: replace(
            task, start=task.current_start, finish=task.current_finish, from_baseline=False
        )  # fmt: skip
        for pk, task in data.tasks.items()
    }
    return replace(data, tasks=tasks, costs=None)


def remaining_pv(data: ControlInput) -> list[tuple[date, Decimal]]:
    """Valor planeado posterior al corte, por mes. Un rango imposible cuenta como sin
    cronograma (⚑D7)."""
    try:
        periods = planned_by_period(current_schedule(data))
    except PeriodRangeError:
        return []
    return [
        (month_start(period.start), pv) for period, pv in periods if not period.measured and pv > 0
    ]


def _ledger(ctx: RequestContext, project: Project, today: date) -> list[Caused]:
    """Movimientos aprobados sin acta (incluidas las reversas, con su signo). Sin los de cortes
    de consumo ni ajustes de inventario: la bodega se paga al comprar (⚑D12)."""
    return [
        Caused(day, total, same_day=kind in SAME_DAY_KINDS)
        for day, kind, total in scoped_qs(ctx, CostEntry)
        .filter(
            project=project,
            status=CostStatus.APPROVED,
            certificate__isnull=True,
            consumption_cut__isnull=True,
            inventory_adjustment__isnull=True,
            incurred_on__lte=today,
        )
        .order_by()
        .values("incurred_on", "kind")
        .annotate(total=Sum("amount"))
        .values_list("incurred_on", "kind", "total")
        if total
    ]


def _certificates(
    ctx: RequestContext, project: Project, today: date
) -> tuple[list[Caused], dict[UUID, list[Decimal]]]:
    """El pago de cada acta una vez (y su reversa) y, por contrato, amortización, retención y
    devolución de las actas vigentes al corte (⚑D9). El pago es neto + descuentos (= bruto −
    amortización − retención de garantía + devolución): las retenciones de impuestos se dan por
    pagadas con el neto (decisión del usuario del 2026-12-09)."""
    caused: list[Caused] = []
    balances: dict[UUID, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for (
        contract_id, status, net, deductions, amortization, retention, returned, period_end,
        voided_at, posted_on, reversed_on,
    ) in (
        scoped_qs(ctx, ContractCertificate)
        .filter(
            project=project,
            status__in=[str(CertificateStatus.APPROVED), str(CertificateStatus.VOIDED)],
        )
        .annotate(
            posted_on=Min(
                "cost_entries__incurred_on", filter=Q(cost_entries__reverses__isnull=True)
            ),
            reversed_on=Min(
                "cost_entries__incurred_on", filter=Q(cost_entries__reverses__isnull=False)
            ),
        )
        .order_by()
        .values_list(
            "contract_id", "status", "net", "deductions", "amortization", "retention",
            "retention_returned", "period_end", "voided_at", "posted_on", "reversed_on",
        )
    ):  # fmt: skip
        posted = posted_on or period_end
        if posted > today:
            continue
        paid = net + deductions
        if paid:
            caused.append(Caused(posted, paid))
        undone = reversed_on or (timezone.localtime(voided_at).date() if voided_at else None)
        if status == str(CertificateStatus.VOIDED) and undone is not None and undone <= today:
            if paid:
                caused.append(Caused(undone, -paid))
            continue
        found = balances[contract_id]
        found[0] += amortization
        found[1] += retention
        found[2] += returned
    return caused, balances


def _warehouse_purchases(ctx: RequestContext, project: Project, today: date) -> list[Caused]:
    """Compras a bodega aprobadas o anuladas (⚑D12, decisión del usuario del 2026-12-06): el
    total en la fecha de la compra y, si se anuló, el mismo total con signo menos en la fecha
    de anulación. Ambas a `+D` (`Caused` sin `same_day`)."""
    caused: list[Caused] = []
    for purchased_on, total, status, voided_at in (
        scoped_qs(ctx, MaterialPurchase)
        .filter(
            project=project,
            kind=str(PurchaseKind.WAREHOUSE),
            status__in=[str(MaterialStatus.APPROVED), str(MaterialStatus.VOIDED)],
            purchased_on__lte=today,
        )
        .order_by()
        .values_list("purchased_on", "total", "status", "voided_at")
    ):
        if not total:
            continue
        caused.append(Caused(purchased_on, total))
        if status == str(MaterialStatus.VOIDED) and voided_at is not None:
            undone = timezone.localtime(voided_at).date()
            if undone <= today:
                caused.append(Caused(undone, -total))
    return caused


def _contracts(
    ctx: RequestContext, project: Project, today: date, balances: dict[UUID, list[Decimal]]
) -> list[ContractTerms]:
    """Contratos aprobados, liquidados y anulados que se aprobaron hasta el corte. Un anulado
    hasta el corte devuelve su anticipo en la fecha local de la anulación (`closed_at`, M1); uno
    anulado después del corte cuenta como aprobado."""
    terms: list[ContractTerms] = []
    for pk, status, approved_at, closed_at, advance, ends_on in (
        scoped_qs(ctx, Contract)
        .filter(
            project=project,
            status__in=[
                str(ContractStatus.APPROVED),
                str(ContractStatus.SETTLED),
                str(ContractStatus.VOIDED),
            ],
            approved_at__isnull=False,
        )
        .order_by()
        .values_list("pk", "status", "approved_at", "closed_at", "advance_amount", "ends_on")
    ):
        approved_on = timezone.localtime(approved_at).date()
        if approved_on > today:
            continue
        voided_on = None
        if status == str(ContractStatus.VOIDED) and closed_at is not None:
            found = timezone.localtime(closed_at).date()
            voided_on = found if found <= today else None
        amortized, retained, returned = balances.get(pk, [ZERO, ZERO, ZERO])
        terms.append(
            ContractTerms(
                approved_on, advance, amortized, retained, returned, ends_on, voided_on=voided_on
            )
        )
    return terms


def load_cashflow(
    ctx: RequestContext,
    project: Project,
    *,
    today: date,
    control: ControlInput | None = None,
    result: ControlResult | None = None,
) -> Cashflow:
    """El flujo de la obra con corte `today`. El cierre pasa el `ControlInput` (con costos) y el
    resultado que ya calculó (⚑D16); la página los carga aquí, sin los desgloses del control que
    no usa (issue #170). `compute` puede lanzar `PeriodRangeError` (la vista muestra el mensaje
    del control, ⚑D7)."""
    if control is None:
        control = load_control_input(ctx, project, cut=today, kind=MONTH, costs=True)
    if result is None:
        result = compute(control, breakdowns=False)
    cost = result.cost
    certificates, balances = _certificates(ctx, project, today)
    automatic = [
        Caused(line.day, line.amount, same_day=True)
        for line in (control.costs.lines if control.costs is not None else ())
        if line.origin in AUTOMATIC
    ]
    return compute_cashflow(
        CashflowInput(
            today=today,
            payment_days=get_organization(ctx).payment_days,
            caused=[
                *_ledger(ctx, project, today),
                *certificates,
                *_warehouse_purchases(ctx, project, today),
                *automatic,
            ],
            contracts=_contracts(ctx, project, today, balances),
            bac=cost.bac if cost is not None else ZERO,
            ev=cost.ev if cost is not None else ZERO,
            ac=cost.ac_direct if cost is not None else ZERO,
            remaining_pv=remaining_pv(control),
        )
    )


def last_closed_cashflow(
    ctx: RequestContext, project: Project
) -> tuple[date, dict[str, Any] | None] | None:
    """`(último mes cerrado, clave cashflow de su foto vigente)`; la clave es `None` en una foto
    anterior a la 7b. Lee solo esa clave, no capítulos ni ítems."""
    found: tuple[date, dict[str, Any] | None] | None = (
        scoped_qs(ctx, PeriodSnapshot)
        .filter(
            period__project=project,
            period__status=PeriodStatus.CLOSED,
            superseded_at__isnull=True,
        )
        .order_by("-period__month")
        .values_list("period__month", "data__cashflow")
        .first()
    )
    return found
