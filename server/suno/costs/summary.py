"""Resumen del libro de Costo real (D3, ADR-0061). Puro: da formato a `LedgerPage`.

Tarjetas: Total real (aprobado, con los filtros) · Sin asignar · Movimientos. El diseño pedía
también «% del BAC», pero el BAC es el del control (costo directo de los pares de la matriz con
precio y fechas, `earned_value.compute`), que el libro no calcula: sumar los presupuestos daría
otra base (con AIU) y una cifra que no cuadra con Valor ganado. Esa tarjeta queda en Valor ganado
(«Costo real directo (AC)», con su % del BAC, en «Ver detalle»).
"""

from __future__ import annotations

from suno.core.summary import DASH, Card, money_card

from .ledger import LedgerPage


def ledger_cards(page: LedgerPage) -> list[Card]:
    total = (
        money_card("Total real", page.total, note="Aprobado y automático, con estos filtros")
        if page.totals
        else Card("Total real", DASH, note="Sin aprobados con estos filtros")
    )
    n = page.count
    return [
        total,
        money_card(
            "Sin asignar",
            page.unassigned,
            note="Automático sin ítem: no entra al desglose del control",
        ),
        Card("Movimientos", str(n), note=f"línea{'' if n == 1 else 's'} con estos filtros"),
    ]
