"""Resumen del Cronograma (Actividades) (D3, ADR-0061). Puro: da formato al total que
`schedule.build_schedule` ya calcula (el mismo de la Ficha de la obra).

Tarjetas: % programado · % SUNO · % Project · Atraso en días hábiles (SUNO / Project). Son las
que la página ya tenía; ahora salen del parcial común. El atraso en rojo lleva «⚠».

Curva de avance (D6, ADR-0062): % programado · % real · diferencia, y sus avisos.
"""

from __future__ import annotations

from django.template.defaultfilters import floatformat

from suno.core.notices import IMPORTANT, INFO, WARNING, Notice, ordered
from suno.core.summary import DASH, Card

from .progress import TaskIndicators
from .progress_curve import BEHIND_THRESHOLD_PP, SOURCE_LABELS, Curve, Plan


def _days(value: int | None) -> str:
    return DASH if value is None else str(value)


def schedule_cards(total: TaskIndicators | None) -> list[Card]:
    if total is None:
        return []
    late = (total.suno.delay_days or 0) > 0
    return [
        Card(
            "% programado",
            str(floatformat(total.planned_pct, 1)),
            note="Según línea base a la fecha de corte",
        ),
        Card("% SUNO", str(floatformat(total.suno.actual_pct, 1)), note="Avance de campo validado"),
        Card(
            "% Project",
            str(floatformat(total.project.actual_pct, 1)),
            note="Avance del archivo de Project",
        ),
        Card(
            "Atraso en días hábiles",
            f"{_days(total.suno.delay_days)} / {_days(total.project.delay_days)}",
            note="SUNO / Project",
            tone="red" if late else "",
            flag=(
                f"El avance de campo va {total.suno.delay_days} días hábiles atrás de la línea "
                "base."
                if late
                else ""
            ),
        ),
    ]


# --- Curva de avance (D6, ADR-0062) ---------------------------------------------------------


def _pct(value: float | None) -> str:
    return DASH if value is None else f"{floatformat(value, 1)}\u00a0%"


def _pp(value: float | None) -> str:
    """`+2,5 pp` o `−6,0 pp` (signo menos tipográfico); «—» sin valor."""
    if value is None:
        return DASH
    rounded = round(value, 1)
    sign = "+" if rounded > 0 else "\u2212" if rounded < 0 else ""
    return f"{sign}{floatformat(abs(rounded), 1)}\u00a0pp"


def curve_cards(curve: Curve, plan: Plan, source: str) -> list[Card]:
    """% programado a la fecha de corte · % real · diferencia (⚠ si va atrás más del umbral)."""
    cut = curve.cut.strftime("%d/%m/%Y")
    basis = "según línea base" if plan.baseline else "según fechas actuales (sin línea base)"
    gap = curve.gap
    return [
        Card("% programado", _pct(curve.planned_at_cut), note=f"Al {cut}, {basis}"),
        Card("% real", _pct(curve.real_at_cut), note=SOURCE_LABELS[source]),
        Card(
            "Diferencia",
            _pp(gap),
            note="Real menos programado, en puntos",
            tone="red" if curve.behind else "",
            flag=(
                f"El avance real va {floatformat(abs(gap), 1)}\u00a0pp atrás del programado "
                f"(más de {floatformat(BEHIND_THRESHOLD_PP, 0)}\u00a0pp)."
                if curve.behind and gap is not None
                else ""
            ),
        ),
    ]


def curve_notices(plan: Plan, *, missing_versions: int) -> list[Notice]:
    """Lo que la curva deja por fuera o calcula distinto: sin línea base, hojas sin fechas o sin
    línea base, nada que pese y versiones viejas sin su avance guardado."""
    notices: list[Notice] = []
    if plan.items and plan.total_weight == 0:
        notices.append(
            Notice(
                "Las tareas no tienen días hábiles entre su inicio y su fin: no hay curva.",
                IMPORTANT,
                key="zero_weight",
            )
        )
    if plan.undated:
        notices.append(
            Notice(
                f"Tareas sin fechas ({len(plan.undated)}): no suman a la curva",
                IMPORTANT,
                items=plan.undated,
                key="undated",
            )
        )
    if not plan.baseline and plan.items:
        notices.append(
            Notice(
                "El cronograma no tiene línea base: el programado usa las fechas actuales.",
                WARNING,
                key="no_baseline",
            )
        )
    if plan.without_baseline:
        notices.append(
            Notice(
                f"Tareas sin línea base ({len(plan.without_baseline)}): usan sus fechas actuales",
                WARNING,
                items=plan.without_baseline,
                key="without_baseline",
            )
        )
    if missing_versions:
        notices.append(
            Notice(
                f"{missing_versions} versión(es) del cronograma no tienen su avance guardado (se "
                "importaron antes de la curva): no están en la curva real.",
                INFO,
                key="missing_versions",
            )
        )
    return ordered(notices)
