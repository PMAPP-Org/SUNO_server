"""Estimado al terminar (EAC) por método (costos, pieza 7a, spec 2.2). Puro: sin BD.

Todos usan el AC **directo**, como el EAC de 6a (la administración se controla contra la línea
del AIU). Los cocientes van sin redondear y el resultado a centavos (⚑D12):

- por CPI: `AC + (BAC − EV) / CPI`, con `CPI = EV / AC`;
- por CPI × SPI: `AC + (BAC − EV) / (CPI × SPI)` = `AC + (BAC − EV) · AC · PV / EV²`;
- presupuesto restante: `AC + (BAC − EV)`;
- tendencia 3 meses: `AC + (BAC − EV) / CPI₃ₘ`, con `CPI₃ₘ = Σ EV del mes ÷ Σ AC del mes` de los
  tres últimos meses cerrados (un cociente de sumas, no un promedio de índices).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from suno.budgets.totals import WIDE_PRECISION, money
from suno.control.indices import ratio_of

from .months import add_months

ZERO = Decimal(0)
CPI = "cpi"
CPI_SPI = "cpi_spi"
REMAINING = "remaining"
TREND = "trend"
METHODS = (CPI, CPI_SPI, REMAINING, TREND)
METHOD_LABELS = {
    CPI: "Por CPI",
    CPI_SPI: "Por CPI × SPI",
    REMAINING: "Presupuesto restante",
    TREND: "Tendencia 3 meses",
}
#: Con menos avance (EV / BAC) el rango es "indicativo" (spec 2.2).
INDICATIVE_BELOW = Decimal("0.20")
TREND_MONTHS = 3


@dataclass(frozen=True)
class MonthFlow:
    """Lo del mes de una foto vigente: EV y AC directo del mes."""

    month: date
    ev: Decimal
    ac: Decimal


@dataclass(frozen=True)
class Estimate:
    method: str
    eac: Decimal | None
    vac: Decimal | None
    lowest: bool = False
    highest: bool = False
    over_budget: bool = False

    @property
    def label(self) -> str:
        return METHOD_LABELS[self.method]

    @property
    def name(self) -> str:
        """Lo que pinta `_range.html` (las filas de la foto traen `name`)."""
        return self.label


@dataclass(frozen=True)
class EacRange:
    estimates: tuple[Estimate, ...]
    indicative: bool
    #: CPI de la tendencia (Σ EV ÷ Σ AC) a dos decimales; `None` sin tendencia.
    trend_cpi: Decimal | None = None

    def get(self, method: str) -> Estimate:
        return next(estimate for estimate in self.estimates if estimate.method == method)

    @property
    def low(self) -> Decimal | None:
        found = [e.eac for e in self.estimates if e.lowest]
        return found[0] if found else None

    @property
    def high(self) -> Decimal | None:
        found = [e.eac for e in self.estimates if e.highest]
        return found[0] if found else None


def eac_by_cpi(bac: Decimal, ev: Decimal, ac: Decimal) -> Decimal | None:
    """El EAC de 6a (`CostIndicators.eac`): vacío sin BAC, sin AC o sin EV."""
    if bac <= 0 or ac <= 0 or ev <= 0:
        return None
    with localcontext() as context:
        context.prec = WIDE_PRECISION
        return money(ac + (bac - ev) * ac / ev)


def trend_window(flows: Sequence[MonthFlow], last: date | None) -> tuple[MonthFlow, ...] | None:
    """Los tres meses consecutivos que terminan en `last`, todos con foto; si falta alguno,
    `None` (⚑D11)."""
    if last is None:
        return None
    by_month = {flow.month: flow for flow in flows}
    wanted = [add_months(last, -back) for back in reversed(range(TREND_MONTHS))]
    if any(month not in by_month for month in wanted):
        return None
    return tuple(by_month[month] for month in wanted)


def _estimate(
    method: str, value: Decimal | None, bac: Decimal, low: Decimal | None, high: Decimal | None
) -> Estimate:
    if value is None:
        return Estimate(method=method, eac=None, vac=None)
    return Estimate(
        method=method,
        eac=value,
        vac=bac - value,
        lowest=value == low,
        highest=value == high,
        over_budget=value > bac,
    )


def estimate_range(
    *,
    bac: Decimal,
    ev: Decimal,
    ac: Decimal,
    pv: Decimal,
    trend: Sequence[MonthFlow] | None,
) -> EacRange:
    raw: dict[str, Decimal | None] = {CPI: eac_by_cpi(bac, ev, ac)}
    trend_cpi: Decimal | None = None
    with localcontext() as context:
        context.prec = WIDE_PRECISION
        raw[CPI_SPI] = (
            money(ac + (bac - ev) * ac * pv / (ev * ev))
            if raw[CPI] is not None and pv > 0
            else None
        )
        raw[REMAINING] = money(ac + (bac - ev))
        raw[TREND] = None
        if trend:
            sum_ev = sum((flow.ev for flow in trend), ZERO)
            sum_ac = sum((flow.ac for flow in trend), ZERO)
            if sum_ac > 0 and sum_ev > 0:
                raw[TREND] = money(ac + (bac - ev) * sum_ac / sum_ev)
                trend_cpi = ratio_of(sum_ev, sum_ac)
    found = [value for value in raw.values() if value is not None]
    # Mínimo y máximo solo con dos o más valores distintos (⚑D12).
    marked = len(set(found)) >= 2
    low = min(found) if marked else None
    high = max(found) if marked else None
    estimates = tuple(_estimate(method, raw[method], bac, low, high) for method in METHODS)
    indicative = bac <= 0 or ev / bac < INDICATIVE_BELOW
    return EacRange(estimates=estimates, indicative=indicative, trend_cpi=trend_cpi)
