"""Cierre mensual de la demo (⚑12 del plan): cada obra cierra en orden sus meses pasados, desde el
primero con actividad, hasta el primero que una validación bloquee (el tareo en borrador queda en un
mes reciente, y el mes en curso no ha terminado). Cada cierre guarda su foto con el EAC y el flujo
de caja; el flujo proyectado se calcula siempre de lo sembrado.

Va al final: un mes cerrado rechaza escrituras fechadas en él.
"""

from __future__ import annotations

from datetime import date

from django.utils import timezone

from suno.closing.checks import first_activity_month
from suno.closing.months import add_months, month_start
from suno.closing.services import ClosingRejected, close_period
from suno.core.context import RequestContext
from suno.core.models import Project


def close_past_months(ctx: RequestContext, project: Project) -> list[date]:
    today = timezone.localdate()
    first = first_activity_month(ctx, project)
    closed: list[date] = []
    if first is None:
        return closed
    month = first
    while month < month_start(today):
        try:
            close_period(ctx, project, month, today=today)
        except ClosingRejected:
            break
        closed.append(month)
        month = add_months(month, 1)
    return closed
