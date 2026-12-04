"""Lecturas del cierre (costos, pieza 7a): fotos vigentes, meses de la obra, matriz de la
organización, rango vivo del control y enlace a la foto oficial."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from django.db.models import QuerySet

from suno.core.context import RequestContext
from suno.core.models import PeriodSnapshot, Project
from suno.core.scoping import scoped_qs

from .eac import MonthFlow
from .snapshot import dec


def _current(ctx: RequestContext, project: Project) -> QuerySet[PeriodSnapshot]:
    return scoped_qs(ctx, PeriodSnapshot).filter(
        period__project=project, superseded_at__isnull=True
    )


def current_data(ctx: RequestContext, project: Project, month: date) -> dict[str, Any] | None:
    """`data` de la foto vigente del mes, o `None` si el mes no está cerrado."""
    found: dict[str, Any] | None = (
        _current(ctx, project).filter(period__month=month).values_list("data", flat=True).first()
    )
    return found


def current_flows(ctx: RequestContext, project: Project, months: Sequence[date]) -> list[MonthFlow]:
    """Lo del mes (EV y AC directo) de las fotos vigentes de `months`, sin traer capítulos ni
    ítems (⚑D22)."""
    zero = Decimal(0)
    return [
        MonthFlow(month, dec(ev) or zero, dec(ac) or zero)
        for month, ev, ac in _current(ctx, project)
        .filter(period__month__in=list(months))
        .order_by("period__month")
        .values_list("period__month", "data__project__ev_month", "data__project__ac_direct_month")
    ]
