"""Resumen del Cronograma (Actividades) (D3, ADR-0061). Puro: da formato al total que
`schedule.build_schedule` ya calcula (el mismo de la Ficha de la obra).

Tarjetas: % programado · % SUNO · % Project · Atraso en días hábiles (SUNO / Project). Son las
que la página ya tenía; ahora salen del parcial común. El atraso en rojo lleva «⚠».
"""

from __future__ import annotations

from django.template.defaultfilters import floatformat

from suno.core.summary import DASH, Card

from .progress import TaskIndicators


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
