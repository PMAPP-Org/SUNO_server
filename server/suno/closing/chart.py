"""Evolución de los cierres (costos, pieza 7a, spec 3.1). Puro: coordenadas ya calculadas.

Dos gráficas apiladas (⚑D20), con el estilo de la curva S del control (`control.chart`): SVG con
`viewBox` 0-100 y `preserveAspectRatio="none"`. Una lleva CPI y SPI con la referencia en 1,00;
la otra el EAC por CPI y el mínimo y el máximo del rango con la referencia en el BAC. Los meses
sin valor se saltan en su línea.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

from suno.equipment.charts import money_axis

from .months import label

HUNDRED = Decimal(100)
COORD = Decimal("0.01")
HALF_STEP = Decimal("0.5")
MIN_INDEX_TOP = Decimal("1.5")
ONE = Decimal(1)


@dataclass(frozen=True)
class MonthPoint:
    month: date
    cpi: Decimal | None
    spi: Decimal | None
    bac: Decimal | None
    eac_cpi: Decimal | None
    low: Decimal | None
    high: Decimal | None


@dataclass(frozen=True)
class Line:
    name: str
    css: str
    points: str
    #: Un solo valor: `points` repite la coordenada y se pinta como un punto.
    dot: bool = False


@dataclass(frozen=True)
class Panel:
    top_label: str
    lines: tuple[Line, ...]
    #: Altura (0-100, hacia abajo) de la línea de referencia: 1,00 o el BAC.
    reference: Decimal | None
    x_labels: tuple[tuple[Decimal, str], ...]


@dataclass(frozen=True)
class Evolution:
    indices: Panel
    estimates: Panel


def _x(index: int, count: int) -> Decimal:
    if count == 1:
        return Decimal(50).quantize(COORD)
    return (Decimal(index) * HUNDRED / Decimal(count - 1)).quantize(COORD)


def _line(
    name: str,
    css: str,
    points: Sequence[MonthPoint],
    value: Callable[[MonthPoint], Decimal | None],
    top: Decimal,
) -> Line:
    coords = []
    for index, point in enumerate(points):
        found = value(point)
        if found is None:
            continue
        # Un valor negativo (un CPI o un EAC bajo cero) se pinta en el piso, no fuera del área.
        y = min(HUNDRED, HUNDRED - found / top * HUNDRED).quantize(COORD)
        coords.append(f"{_x(index, len(points))},{y}")
    if len(coords) == 1:
        # Un `<polyline>` de una sola coordenada no pinta nada: se repite el punto (trazo de
        # largo cero) y la plantilla le pone `cl-dot`, que lo dibuja con extremo redondo.
        return Line(name, css, f"{coords[0]} {coords[0]}", dot=True)
    return Line(name, css, " ".join(coords))


def build_evolution(points: Sequence[MonthPoint]) -> Evolution | None:
    if not points:
        return None
    labels = tuple((_x(i, len(points)), label(p.month)) for i, p in enumerate(points))
    indices = [v for p in points for v in (p.cpi, p.spi) if v is not None]
    index_top = max([MIN_INDEX_TOP, *indices])
    index_top = (index_top / HALF_STEP).to_integral_value(ROUND_CEILING) * HALF_STEP
    money = [v for p in points for v in (p.bac, p.eac_cpi, p.low, p.high) if v is not None]
    axis = money_axis(max(money) if money else ONE)
    bac = next((p.bac for p in reversed(points) if p.bac is not None), None)
    top_money = f"{axis.ticks[-1][1]} {axis.unit}".strip() if axis.ticks else ""
    return Evolution(
        indices=Panel(
            top_label=f"{index_top:.2f}".replace(".", ","),
            lines=(
                _line("CPI", "cl-cpi", points, lambda p: p.cpi, index_top),
                _line("SPI", "cl-spi", points, lambda p: p.spi, index_top),
            ),
            reference=(HUNDRED - ONE / index_top * HUNDRED).quantize(COORD),
            x_labels=labels,
        ),
        estimates=Panel(
            top_label=top_money,
            lines=(
                _line("EAC por CPI", "cl-eac", points, lambda p: p.eac_cpi, axis.maximum),
                _line("Mínimo", "cl-low", points, lambda p: p.low, axis.maximum),
                _line("Máximo", "cl-high", points, lambda p: p.high, axis.maximum),
            ),
            reference=None
            if bac is None
            else (HUNDRED - bac / axis.maximum * HUNDRED).quantize(COORD),
            x_labels=labels,
        ),
    )
