"""Resumen y avisos del Flujo de caja (D3 y D4, ADR-0061). Puro: da formato a lo que
`calc.Cashflow` ya trae.

Tarjetas: Por pagar estimado · Pagos de los próximos 3 meses · Mes pico. El detalle de los
meses, las retenciones, los anticipos y la desviación frente al último cierre siguen en «Ver
detalle»; el gráfico y la tabla de meses, abajo, como antes.
"""

from __future__ import annotations

from suno.closing.months import label
from suno.core.notices import WARNING, Notice
from suno.core.summary import DASH, Card, money_card

from .calc import Cashflow


def cashflow_cards(flow: Cashflow) -> list[Card]:
    ind = flow.indicators
    peak = (
        money_card("Mes pico", ind.peak_total, note=label(ind.peak_month))
        if ind.peak_month and ind.peak_total is not None
        else Card("Mes pico", DASH)
    )
    return [
        money_card("Por pagar estimado", ind.payable, note="Con pago después de hoy"),
        money_card(
            "Pagos de los próximos 3 meses",
            ind.next_total,
            note=" · ".join(label(month) for month, _ in ind.next_months),
        ),
        peak,
    ]


def cashflow_notices(flow: Cashflow) -> list[Notice]:
    """Las notas del cálculo (sin cronograma pendiente, sin avance medido): sin enlace."""
    return [Notice(text, WARNING, key="cashflow") for text in flow.notices]
