"""Resumen de la lista de presupuestos (D3, ADR-0061). Puro: da formato a lo que
`comparison.budget_summaries` ya trae (las mismas 2 consultas).

Tarjetas: Total vigente · Total contractual (con la diferencia) · Versión vigente y fecha.
"""

from __future__ import annotations

from collections.abc import Sequence

from django.utils import timezone

from suno.core.summary import DASH, Card, money_card, pct_text
from suno.core.templatetags.money_tags import money_short

from .comparison import BudgetSummary, ProjectBudgetTotals


def _day(summary: BudgetSummary) -> str:
    applied = summary.current_applied_at
    return f"{timezone.localtime(applied):%d/%m/%Y}" if applied else ""


def budget_cards(summaries: Sequence[BudgetSummary], totals: ProjectBudgetTotals) -> list[Card]:
    if not summaries:
        return []
    current = [s for s in summaries if s.current_number is not None]
    n = len(summaries)
    if len(summaries) == 1:
        only = summaries[0]
        day = _day(only)
        version = (
            Card(
                "Versión vigente",
                f"v{only.current_number}",
                note=f"Aplicada el {day}" if day else "",
            )
            if only.current_number is not None
            else Card("Versión vigente", DASH, note="Sin versión aplicada")
        )
    else:
        dated = [(s.current_applied_at, s) for s in current if s.current_applied_at]
        latest = max(dated, key=lambda pair: pair[0])[1] if dated else None
        version = Card(
            "Versiones vigentes",
            f"{len(current)} de {n}",
            note=(
                f"Última: {latest.budget.name} v{latest.current_number}, el {_day(latest)}"
                if latest
                else "Sin versión aplicada"
            ),
        )
    diff_note = (
        f"Diferencia {money_short(totals.diff)} ({pct_text(totals.diff_pct)})"
        if totals.diff_pct is not None
        else ""
    )
    return [
        money_card(
            "Total vigente",
            totals.current,
            note=f"{n} presupuesto{'' if n == 1 else 's'} del proyecto",
        ),
        money_card("Total contractual", totals.contractual, note=diff_note),
        version,
    ]
