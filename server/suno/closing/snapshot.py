"""Contenido y huella de la foto del cierre (costos, pieza 7a, spec 2.1). Puro: sin BD.

`snapshot_data` toma el resultado del control con costos al último día del mes y guarda la obra,
cada capítulo y cada ítem: acumulados, "del mes" (lo de esta foto menos lo de la foto vigente
del mes anterior, ⚑D10), índices y EAC. La página la muestra tal como se guardó: no se recalcula.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from suno.control.earned_value import BreakdownRow, ControlResult

from .eac import MonthFlow, eac_by_cpi, estimate_range, trend_window
from .months import month_end

__all__ = ["CALC_VERSION", "canonical", "dec", "fingerprint", "flow_of", "month_end",
           "snapshot_data"]  # fmt: skip

#: 7b.1: la foto trae la clave "cashflow" (costos, pieza 7b, spec 2.6).
CALC_VERSION = "7b.1"
ZERO = Decimal(0)
PROJECT_KEYS = ("pv", "ev", "ac_direct", "ac_indirect", "ac_total")
ROW_KEYS = ("pv", "ev", "ac")


def canonical(data: Mapping[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(data: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(data).encode("utf-8")).hexdigest()


def dec(value: object) -> Decimal | None:
    """Un valor de la foto como `Decimal`; `None` si está vacío."""
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def flow_of(month: date, data: Mapping[str, Any]) -> MonthFlow:
    project = data.get("project", {})
    return MonthFlow(
        month,
        dec(project.get("ev_month")) or ZERO,
        dec(project.get("ac_direct_month")) or ZERO,
    )


def _minus(now: Decimal, before: Mapping[str, Any], key: str) -> Decimal:
    return now - (dec(before.get(key)) or ZERO)


def _row(row: BreakdownRow, before: Mapping[str, Any]) -> dict[str, Any]:
    cost = row.cost
    ac = cost.ac if cost is not None else ZERO
    grouped = bool(cost is not None and cost.group)
    now = {"pv": row.measure.pv, "ev": row.measure.ev, "ac": ac}
    found: dict[str, Any] = {
        "label": row.label,
        "bac": _text(row.bac),
        **{key: _text(value) for key, value in now.items()},
        **{f"{key}_month": _text(_minus(now[key], before, key)) for key in ROW_KEYS},
        "cpi": _text(cost.cpi if cost is not None else None),
        # ⚑D13: un ítem de grupo comparte índice con el grupo; su EAC propio no tiene sentido.
        "eac": None if grouped else _text(eac_by_cpi(row.bac, row.measure.ev, ac)),
    }
    if row.item_id is not None:
        found["id"] = str(row.item_id)
        found["group"] = cost.group if cost is not None else ""
    return found


def snapshot_data(
    result: ControlResult,
    *,
    month: date,
    previous: Mapping[str, Any] | None,
    flows: Sequence[MonthFlow],
    budget_versions: Sequence[str],
    cashflow: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """`flows`: lo del mes de las fotos vigentes de los meses anteriores (para la tendencia)."""
    cost = result.cost
    if cost is None:
        raise ValueError("La foto necesita el control con costos (costs=True).")
    before = previous or {}
    before_project = before.get("project", {})
    indicators, at_cut = result.indicators, result.indicators.at_cut
    now = {
        "pv": at_cut.pv,
        "ev": at_cut.ev,
        "ac_direct": cost.ac_direct,
        "ac_indirect": cost.ac_indirect,
        "ac_total": cost.ac_direct + cost.ac_indirect,
    }
    in_month = {key: _minus(now[key], before_project, key) for key in PROJECT_KEYS}
    this_month = MonthFlow(month, in_month["ev"], in_month["ac_direct"])
    estimates = estimate_range(
        bac=indicators.bac,
        ev=at_cut.ev,
        ac=cost.ac_direct,
        pv=at_cut.pv,
        trend=trend_window([*flows, this_month], month),
    )
    project = {
        "bac": _text(indicators.bac),
        **{key: _text(value) for key, value in now.items()},
        **{f"{key}_month": _text(value) for key, value in in_month.items()},
        "cpi": _text(cost.cpi),
        "spi": _text(at_cut.spi),
        "progress": _text(indicators.ev_share),
        "tcpi": _text(cost.tcpi),
        "indicative": estimates.indicative,
        "trend_cpi": _text(estimates.trend_cpi),
        "eac": [
            {
                "method": e.method,
                "eac": _text(e.eac),
                "vac": _text(e.vac),
                "lowest": e.lowest,
                "highest": e.highest,
                "over_budget": e.over_budget,
            }
            for e in estimates.estimates
        ],
    }
    before_chapters = {row["label"]: row for row in before.get("chapters", [])}
    before_items = {row["id"]: row for row in before.get("items", [])}
    data: dict[str, Any] = {
        "meta": {
            "month": month.isoformat(),
            "cut": month_end(month).isoformat(),
            "calc_version": CALC_VERSION,
            "budget_versions": sorted(budget_versions),
        },
        "project": project,
        "chapters": [
            _row(row, before_chapters.get(row.label, {}))
            for row in sorted(result.by_chapter, key=lambda r: r.label)
        ],
        "items": [
            _row(row, before_items.get(str(row.item_id), {}))
            # Con el id de desempate: dos ítems de igual rótulo no cambian de orden (ni la huella).
            for row in sorted(result.by_item, key=lambda r: (r.label, str(r.item_id)))
        ],
    }
    if cashflow is not None:
        # Costos, pieza 7b (spec 2.6): el flujo proyectado al último día del mes.
        data["cashflow"] = dict(cashflow)
    return data
