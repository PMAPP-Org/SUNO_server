"""Importes con signo para las plantillas (costos, pieza 5).

`floatformat` deja el menos entre el símbolo y el número (`$-3.150.000,00`); aquí el signo va
antes del símbolo y es el signo menos tipográfico (U+2212): `−$3.150.000,00`.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from django import template
from django.template.defaultfilters import floatformat

register = template.Library()

MINUS = "−"
CENT = Decimal("0.01")


def _parts(value: Any) -> tuple[str, str] | None:
    if value is None or value == "":
        return None
    amount = Decimal(value).quantize(CENT)
    return (MINUS if amount < 0 else "", floatformat(abs(amount), "2g"))


@register.filter
def money(value: Any) -> str:
    """`$1.234,50` o `−$1.234,50`; vacío si no hay valor."""
    parts = _parts(value)
    return "" if parts is None else f"{parts[0]}${parts[1]}"


@register.filter
def signed(value: Any) -> str:
    """El importe sin símbolo, con el signo menos tipográfico: `−1.234,50`."""
    parts = _parts(value)
    return "" if parts is None else f"{parts[0]}{parts[1]}"


# Escalas de `money_short`, de mayor a menor: (desde, divisor, decimales, sufijo). Todo lo
# grande va en millones, como se lee en obra («$5.775 M»), con un decimal por debajo de 100 M.
# El espacio antes del sufijo es de no separación, para que «$5.775 M» no se parta.
NBSP = "\u00a0"
_SHORT_SCALES: tuple[tuple[Decimal, Decimal, int, str], ...] = (
    (Decimal(10) ** 8, Decimal(10) ** 6, 0, f"{NBSP}M"),
    (Decimal(10) ** 6, Decimal(10) ** 6, 1, f"{NBSP}M"),
    (Decimal(10) ** 3, Decimal(10) ** 3, 0, f"{NBSP}mil"),
    (Decimal(0), Decimal(1), 0, ""),
)
_THOUSAND = Decimal(1000)


def _scale(amount: Decimal, divisor: Decimal, places: int) -> Decimal:
    return (amount / divisor).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def _short(amount: Decimal) -> str:
    """El valor absoluto abreviado y redondeado (mitad hacia arriba), sin signo ni símbolo."""
    for index, (start, divisor, places, suffix) in enumerate(_SHORT_SCALES):
        if amount < start:
            continue
        scaled = _scale(amount, divisor, places)
        if index > 0 and scaled >= _THOUSAND:
            # 999.600 redondea a «1.000 mil»: se escribe en la escala de arriba, «1 M».
            _, divisor, places, suffix = _SHORT_SCALES[index - 1]
            scaled = _scale(amount, divisor, places)
        if scaled == scaled.to_integral_value():
            places = 0
        return f"{floatformat(scaled, f'{places}g')}{suffix}"
    raise AssertionError("la última escala empieza en cero")  # pragma: no cover


@register.filter
def money_short(value: Any) -> str:
    """Pesos abreviados y sin centavos, para las tarjetas de resumen (D3): `$950`, `$950 mil`,
    `$5,8 M`, `$5.775 M` y `−$1.085 M`; vacío si no hay valor. El valor completo va aparte
    (en el `title` y en las tablas) con `money`."""
    if value is None or value == "":
        return ""
    amount = Decimal(value)
    text = _short(abs(amount))
    sign = MINUS if amount < 0 and text != "0" else ""
    return f"{sign}${text}"


# Reglas de cifras de las tablas (E3b, ADR-0061 § «Reglas de cifras»). Solo presentación: el
# cálculo, las exportaciones a Excel, los PDF y las actas conservan el valor exacto con centavos
# (`money`). Sin dato, la celda queda vacía (`None` o ""); un cero real se escribe («$0», «0,0»).
_UNIT = Decimal(1)
_TENTH = Decimal("0.1")
_HUNDREDTH = Decimal("0.01")
MILLION = Decimal(10) ** 6


def _decimal(value: Any) -> Decimal | None:
    """`None` sin dato. Un `float` pasa por `str` para no arrastrar el error binario."""
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value) if isinstance(value, float) else value)
    except (InvalidOperation, TypeError, ValueError):
        return None


def _rounded(amount: Decimal, step: Decimal, places: int) -> tuple[str, str]:
    """(signo, valor absoluto redondeado mitad hacia arriba con punto de miles y coma decimal).
    Lo que redondea a cero no lleva signo: `-0,04` → «0,0»."""
    rounded = amount.quantize(step, rounding=ROUND_HALF_UP)
    sign = MINUS if rounded < 0 else ""
    return sign, str(floatformat(abs(rounded), f"{places}g"))


@register.filter
def money_whole(value: Any) -> str:
    """Pesos completos sin centavos, para las tablas de detalle: `$45.320` o `−$45.320`
    (mitad hacia arriba: `$45.320,50` → `$45.321`); vacío si no hay valor."""
    amount = _decimal(value)
    if amount is None:
        return ""
    sign, text = _rounded(amount, _UNIT, 0)
    return f"{sign}${text}"


@register.filter
def signed_whole(value: Any) -> str:
    """Como `money_whole`, sin el símbolo (columnas de diferencias): `−45.320`."""
    amount = _decimal(value)
    if amount is None:
        return ""
    sign, text = _rounded(amount, _UNIT, 0)
    return f"{sign}{text}"


@register.filter
def money_m(value: Any) -> str:
    """El importe en millones con un decimal y sin símbolo, para las tablas de totales que
    declaran «Cifras en millones de $» (`suno/_table_scale.html`): `5775380000` → `5.775,4`,
    `950000` → `1,0`, `−1.085,2`; vacío si no hay valor."""
    amount = _decimal(value)
    if amount is None:
        return ""
    sign, text = _rounded(amount / MILLION, _TENTH, 1)
    return f"{sign}{text}"


@register.filter
def pct(value: Any) -> str:
    """Un porcentaje (ya en %) con un decimal: `76` → `76,0 %` (espacio de no separación),
    `−3,5 %`; vacío si no hay valor."""
    amount = _decimal(value)
    if amount is None:
        return ""
    sign, text = _rounded(amount, _TENTH, 1)
    return f"{sign}{text}{NBSP}%"


@register.filter
def index2(value: Any) -> str:
    """Un índice (SPI, CPI, TCPI) con dos decimales: `0,80`; vacío si no hay valor."""
    amount = _decimal(value)
    if amount is None:
        return ""
    sign, text = _rounded(amount, _HUNDREDTH, 2)
    return f"{sign}{text}"


@register.filter
def qty(value: Any) -> str:
    """Una cantidad sin ceros de sobra, con punto de miles y coma decimal: `1234.5000` →
    `1.234,5`; vacío si no hay valor (costos, pieza 6b)."""
    if value is None or value == "":
        return ""
    amount = Decimal(value).normalize()
    exponent = amount.as_tuple().exponent
    places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    return floatformat(amount, f"{places}g")
