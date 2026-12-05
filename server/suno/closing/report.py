"""Informe de excepciones de un mes cerrado (costos, pieza 7a, spec 2.7).

1. Tardíos: movimientos del libro con fecha del documento en el mes y aplicados después (en el
   primer mes cerrado, también los de meses anteriores: la guardia los trata como cerrados y los
   corre igual, spec 2.3); y los
   costos automáticos del mes (equipos propios, transporte) registrados o cambiados después del
   primer cierre, que no se corren (⚑D6). Los usos se detectan por `updated_at` (creados o
   modificados) y los viajes solo por `created_at`, porque `Trip` no tiene `updated_at`. Límite
   conocido: un viaje sin tarifa al cerrar que se valora después (`recalculate_trip_prices`)
   cambia el AC vivo del mes sin aparecer aquí (ver el issue de ⚑D6). En los usos recalculados
   "quién" es quien registró el uso, porque `recalculate_usage_costs` no cambia `updated_by`.
2. Cambios durante una reapertura: lo aprobado con fecha del mes entre la reapertura y el cierre
   siguiente, y la diferencia por indicador entre las dos versiones (⚑D15).
3. EV validado tarde: el EV acumulado al corte de la foto frente al recalculado hoy con el mismo
   corte, total y por ítem con diferencia (⚑D14).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Max, Min, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from suno.budgets.totals import money
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH, PeriodRangeError
from suno.core.context import RequestContext
from suno.core.models import (
    CostEntry,
    CostStatus,
    EquipmentOwnership,
    EquipmentUsage,
    PeriodClose,
    PeriodSnapshot,
    PeriodStatus,
    Project,
    Trip,
)
from suno.core.scoping import scoped_qs

from .checks import COUNTED_USAGE
from .months import add_months, month_end
from .snapshot import dec

ZERO = Decimal(0)
INDICATORS = (
    ("bac", "BAC"),
    ("pv", "PV"),
    ("ev", "EV"),
    ("ac_direct", "AC directo"),
    ("ac_indirect", "AC administración"),
    ("ac_total", "AC total"),
    ("cpi", "CPI"),
    ("spi", "SPI"),
)


@dataclass(frozen=True)
class LateEntry:
    description: str
    kind: str
    amount: Decimal
    document_date: date
    incurred_on: date
    decided_by: str
    entry_id: UUID | None = None
    automatic: bool = False


@dataclass(frozen=True)
class Change:
    label: str
    before: Decimal | None
    after: Decimal | None

    @property
    def delta(self) -> Decimal | None:
        if self.before is None or self.after is None:
            return None
        return self.after - self.before


@dataclass(frozen=True)
class ReopenWindow:
    version: int
    reason: str
    reopened_at: datetime
    reclosed_at: datetime | None
    entries: tuple[LateEntry, ...]
    differences: tuple[Change, ...]


@dataclass(frozen=True)
class ItemDifference:
    label: str
    snapshot: Decimal
    now: Decimal

    @property
    def delta(self) -> Decimal:
        return self.now - self.snapshot


@dataclass(frozen=True)
class EvDifference:
    snapshot: Decimal
    now: Decimal
    items: tuple[ItemDifference, ...]

    @property
    def delta(self) -> Decimal:
        return money(self.now - self.snapshot)


def _who(user: Any) -> str:
    return (user.display_name or user.username) if user is not None else ""


def _row(entry: CostEntry) -> LateEntry:
    return LateEntry(
        description=entry.description,
        kind=entry.get_kind_display(),
        amount=entry.amount,
        document_date=entry.document_date or entry.incurred_on,
        incurred_on=entry.incurred_on,
        decided_by=_who(entry.decided_by),
        entry_id=entry.pk,
    )


def late_entries(ctx: RequestContext, project: Project, month: date) -> list[LateEntry]:
    end = month_end(month)
    # Los meses sin cierre antes de este (anteriores al primer cierre) también le tocan a él.
    previous = (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED, month__lt=month)
        .aggregate(last=Max("month"))["last"]
    )
    dated = Q(document_date__lte=end)
    if previous is not None:
        dated &= Q(document_date__gte=add_months(previous, 1))
    found = [
        _row(entry)
        for entry in scoped_qs(ctx, CostEntry)
        .filter(dated, project=project, incurred_on__gt=end)
        .select_related("decided_by")
        .order_by("document_date", "created_at")
    ]
    first_close = (
        scoped_qs(ctx, PeriodSnapshot)
        .filter(period__project=project, period__month=month)
        .aggregate(first=Min("taken_at"))["first"]
    )
    if first_close is None:
        return found
    for usage in (
        scoped_qs(ctx, EquipmentUsage)
        .filter(
            project=project,
            usage_date__range=(month, end),
            status__in=COUNTED_USAGE,
            equipment__ownership=EquipmentOwnership.OWN,
            cost__isnull=False,
        )
        .filter(Q(created_at__gt=first_close) | Q(updated_at__gt=first_close))
        .select_related("equipment", "updated_by")
        .order_by("usage_date")
    ):
        found.append(
            LateEntry(
                description=f"{usage.equipment.code} · {usage.activity}",
                kind="Equipos propios",
                amount=usage.cost or ZERO,
                document_date=usage.usage_date,
                incurred_on=usage.usage_date,
                decided_by=_who(usage.updated_by),
                automatic=True,
            )
        )
    for trip in (
        scoped_qs(ctx, Trip)
        .annotate(day=TruncDate("recorded_at"))
        .filter(
            project=project,
            vehicle__isnull=False,
            day__range=(month, end),
            created_at__gt=first_close,
            amount__isnull=False,
        )
        .select_related("material", "created_by")
        .order_by("recorded_at")
    ):
        day = timezone.localtime(trip.recorded_at).date()
        found.append(
            LateEntry(
                description=f"Viaje {trip.number} · {trip.material.name}",
                kind="Transporte de terceros",
                amount=trip.amount or ZERO,
                document_date=day,
                incurred_on=day,
                decided_by=_who(trip.created_by),
                automatic=True,
            )
        )
    return found


def _changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[Change, ...]:
    rows = [Change(name, dec(before.get(key)), dec(after.get(key))) for key, name in INDICATORS]
    eac = [
        Change(
            "EAC por CPI",
            dec(next((r.get("eac") for r in before.get("eac", []) if r["method"] == "cpi"), None)),
            dec(next((r.get("eac") for r in after.get("eac", []) if r["method"] == "cpi"), None)),
        )
    ]
    return tuple(change for change in rows + eac if change.before != change.after)


def reopen_windows(ctx: RequestContext, project: Project, month: date) -> list[ReopenWindow]:
    versions = list(
        scoped_qs(ctx, PeriodSnapshot)
        .filter(period__project=project, period__month=month)
        .order_by("version")
        .values("version", "taken_at", "superseded_at", "reopen_reason", "data__project")
    )
    windows: list[ReopenWindow] = []
    for index, version in enumerate(versions):
        reopened_at = version["superseded_at"]
        if reopened_at is None:
            continue
        following = versions[index + 1] if index + 1 < len(versions) else None
        reclosed_at = following["taken_at"] if following else None
        entries = scoped_qs(ctx, CostEntry).filter(
            project=project,
            status=CostStatus.APPROVED,
            incurred_on__range=(month, month_end(month)),
            decided_at__gt=reopened_at,
        )
        if reclosed_at is not None:
            entries = entries.filter(decided_at__lte=reclosed_at)
        windows.append(
            ReopenWindow(
                version=version["version"],
                reason=version["reopen_reason"],
                reopened_at=reopened_at,
                reclosed_at=reclosed_at,
                entries=tuple(
                    _row(e) for e in entries.select_related("decided_by").order_by("decided_at")
                ),
                differences=_changes(
                    version["data__project"] or {},
                    (following["data__project"] or {}) if following else {},
                )
                if following
                else (),
            )
        )
    return windows


def ev_differences(
    ctx: RequestContext, project: Project, month: date, data: Mapping[str, Any]
) -> EvDifference | None:
    """Recalcula el EV al mismo corte (sin costos). `None` si el cronograma ya no se puede medir."""
    try:
        result = compute(
            load_control_input(ctx, project, cut=month_end(month), kind=MONTH, costs=False)
        )
    except PeriodRangeError:
        return None
    stored = {row["id"]: row for row in data.get("items", []) if "id" in row}
    now = {str(row.item_id): row for row in result.by_item if row.item_id is not None}
    items = []
    for item_id in set(stored) | set(now):
        before = dec(stored.get(item_id, {}).get("ev")) or ZERO
        after = now[item_id].measure.ev if item_id in now else ZERO
        if before != after:
            label = now[item_id].label if item_id in now else stored[item_id].get("label", "")
            items.append(ItemDifference(label, before, after))
    items.sort(key=lambda row: (-abs(row.delta), row.label))
    return EvDifference(
        snapshot=dec(data.get("project", {}).get("ev")) or ZERO,
        now=result.indicators.at_cut.ev,
        items=tuple(items),
    )
