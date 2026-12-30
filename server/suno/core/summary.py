"""Tarjetas de resumen de una página de módulo (D3, ADR-0061). Puro.

Arriba de cada página van de 3 a 5 tarjetas con lo esencial; el detalle sigue abajo, en la
tabla o en «Ver detalle». Las pinta `suno/_summary_cards.html`, siempre igual:

- un importe va abreviado y sin centavos (`money_short`), con el valor completo (`money`) en el
  `title`, que también está en las tablas o en el detalle de la página;
- un índice (SPI, CPI) lleva su semáforo (`tone`, el color de `control.indices.status_of`) y, en
  rojo, la marca «⚠» con el detalle (D4, nivel 1).

Cada vista arma su lista con lo que ya calcula: estas funciones solo dan formato.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from django.template.defaultfilters import floatformat

from suno.core.templatetags.money_tags import money, money_short

DASH = "—"
RED = "red"


@dataclass(frozen=True)
class Card:
    label: str
    #: Lo que se ve: abreviado si es un importe.
    value: str
    #: El valor completo (el importe con centavos), en el `title`.
    title: str = ""
    note: str = ""
    #: Semáforo (`green`, `amber`, `red`, `none`) y su texto, si la cifra lo tiene.
    tone: str = ""
    tone_label: str = ""
    #: El detalle de la marca «⚠» de la cifra (vacío: sin marca).
    flag: str = ""


def money_card(
    label: str, amount: Decimal | None, *, note: str = "", flag: str = "", tone: str = ""
) -> Card:
    """Un importe: `$5,8 M` con `$5.812.345,67` en el `title`; «—» sin valor."""
    if amount is None:
        return Card(label, DASH, note=note, flag=flag, tone=tone)
    return Card(label, money_short(amount), money(amount), note=note, flag=flag, tone=tone)


def number_text(value: Decimal | None, places: int) -> str:
    """`0,92` (con `places` decimales); «—» sin valor."""
    return DASH if value is None else str(floatformat(value, places))


def pct_text(value: Decimal | None) -> str:
    """`45,2 %` (un decimal, espacio de no separación); «—» sin valor."""
    return DASH if value is None else f"{floatformat(value, 1)}\u00a0%"


def index_card(
    label: str, index: Decimal | None, status: str, status_label: str, *, flag: str
) -> Card:
    """Un índice con su semáforo; en rojo lleva «⚠» con `flag` como detalle."""
    return Card(
        label,
        number_text(index, 2),
        tone=status,
        tone_label=status_label,
        flag=flag if status == RED else "",
    )
