"""Gráfica del flujo de caja (costos, pieza 7b, spec 3, ⚑D19). Puro: coordenadas ya calculadas.

SVG con `viewBox` 0-100 y `preserveAspectRatio="none"`, como la evolución de los cierres: una
barra por mes con el total (eje izquierdo), la línea del acumulado con su propia escala (rótulo
a la derecha) y una línea vertical en el mes en curso. Un mes con total negativo (reversas) se
pinta en el piso: la tabla lleva el valor.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from suno.closing.months import label
from suno.equipment.charts import money_axis

from .calc import MonthRow

HUNDRED = Decimal(100)
COORD = Decimal("0.01")
ONE = Decimal(1)
ZERO = Decimal(0)
#: Parte del ancho del mes que ocupa la barra.
BAR_SHARE = Decimal("0.7")


@dataclass(frozen=True)
class Bar:
    x: Decimal
    width: Decimal
    y: Decimal
    height: Decimal
    past: bool
    label: str
    total: Decimal


@dataclass(frozen=True)
class CashChart:
    bars: tuple[Bar, ...]
    line: str
    #: Un solo mes: `line` repite la coordenada y se pinta como punto (`cf-dot`).
    dot: bool
    bars_top: str
    line_top: str
    x_labels: tuple[tuple[Decimal, str], ...]
    current_x: Decimal | None


def _axis(raw: Decimal) -> tuple[Decimal, str]:
    axis = money_axis(max(raw, ONE))
    text = f"{axis.ticks[-1][1]} {axis.unit}".strip() if axis.ticks else ""
    return axis.maximum, text


def _y(value: Decimal, top: Decimal) -> Decimal:
    return min(HUNDRED, max(ZERO, HUNDRED - value / top * HUNDRED)).quantize(COORD)


def build_chart(rows: Sequence[MonthRow]) -> CashChart | None:
    if not rows:
        return None
    slot = HUNDRED / len(rows)
    bars_max, bars_top = _axis(max(row.total for row in rows))
    line_max, line_top = _axis(max(row.cumulative for row in rows))
    bars: list[Bar] = []
    coords: list[str] = []
    labels: list[tuple[Decimal, str]] = []
    current_x: Decimal | None = None
    for index, row in enumerate(rows):
        left = slot * index
        center = (left + slot / 2).quantize(COORD)
        y = _y(row.total, bars_max)
        bars.append(
            Bar(
                x=(left + slot * (ONE - BAR_SHARE) / 2).quantize(COORD),
                width=(slot * BAR_SHARE).quantize(COORD),
                y=y,
                height=(HUNDRED - y).quantize(COORD),
                past=row.past,
                label=label(row.month),
                total=row.total,
            )
        )
        coords.append(f"{center},{_y(row.cumulative, line_max)}")
        labels.append((center, label(row.month)))
        if row.current:
            current_x = center
    dot = len(coords) == 1
    return CashChart(
        bars=tuple(bars),
        line=f"{coords[0]} {coords[0]}" if dot else " ".join(coords),
        dot=dot,
        bars_top=bars_top,
        line_top=line_top,
        x_labels=tuple(labels),
        current_x=current_x,
    )
