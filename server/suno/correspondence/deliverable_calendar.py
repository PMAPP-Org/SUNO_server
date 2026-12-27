"""Calendario mensual de una obra (correspondencia C4b, spec 3.2, ⚑D25).

Una tabla de lunes a domingo armada en el servidor, con los entregables abiertos y las fechas
límite de respuesta de las comunicaciones abiertas. Dos consultas por mes. Lo entregado o
cerrado no sale: el calendario responde "qué vence".
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from suno.core.context import RequestContext
from suno.core.models import Project
from suno.core.scoping import scoped_qs

from .deliverable_queries import open_deliverables
from .deliverable_rules import add_months
from .followup_queries import open_rows
from .followup_rules import FollowupSettings, Signal, followup_signal
from .states import OVERDUE, PENDING

__all__ = ["PER_DAY", "CalendarDay", "CalendarEntry", "CalendarMonth", "month_calendar", "month_of"]

#: Más de estas en un día: "+N más" lleva a la lista filtrada (spec 3.2).
PER_DAY = 4
FIRST_YEAR = 2000
LAST_YEAR = 2100
MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
)  # fmt: skip


@dataclass(frozen=True)
class CalendarEntry:
    is_deliverable: bool
    pk: UUID
    #: `ENT-0003` o el radicado.
    number: str
    label: str
    signal: Signal | None


@dataclass(frozen=True)
class CalendarDay:
    day: date
    in_month: bool
    is_today: bool
    entries: tuple[CalendarEntry, ...]
    more: int


@dataclass(frozen=True)
class CalendarMonth:
    first: date
    title: str
    weeks: tuple[tuple[CalendarDay, ...], ...]
    #: `AAAA-MM` del mes anterior y del siguiente, para los enlaces.
    previous: str
    next: str

    @property
    def busy_days(self) -> list[CalendarDay]:
        """Los días del mes con algo: la lista que se ve en el teléfono."""
        return [d for week in self.weeks for d in week if d.in_month and (d.entries or d.more)]


def month_of(value: str | None, today: date) -> date:
    """El primer día del mes `AAAA-MM`; cualquier otra cosa da el mes de hoy."""
    parts = (value or "").split("-")
    if len(parts) == 2 and len(parts[0]) == 4 and all(p.isdigit() for p in parts):
        year, month = int(parts[0]), int(parts[1])
        if FIRST_YEAR <= year <= LAST_YEAR and 1 <= month <= 12:
            return date(year, month, 1)
    return today.replace(day=1)


def _weeks(first: date) -> list[list[date]]:
    start = first - timedelta(days=first.weekday())
    last = add_months(first, 1) - timedelta(days=1)
    end = last + timedelta(days=6 - last.weekday())
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return [days[n : n + 7] for n in range(0, len(days), 7)]


def month_calendar(
    ctx: RequestContext,
    project: Project,
    first: date,
    today: date,
    settings: FollowupSettings,
) -> CalendarMonth:
    weeks = _weeks(first)
    start, end = weeks[0][0], weeks[-1][-1]
    projects = scoped_qs(ctx, Project).filter(pk=project.pk)
    found: dict[date, list[CalendarEntry]] = defaultdict(list)
    deliverables = (
        open_deliverables(ctx, projects)
        .filter(due_on__range=(start, end))
        .order_by("due_on", "code")
        .values_list("pk", "code", "title", "due_on")
    )
    for pk, code, title, due in deliverables:
        state = OVERDUE if due < today else PENDING
        signal = followup_signal(state, due, today, settings, masculine=True)
        found[due].append(CalendarEntry(True, pk, code, title, signal))
    responses = (
        open_rows(ctx, projects)
        .filter(response_due_on__range=(start, end))
        .order_by("response_due_on", "filing_number")
        .values_list("pk", "filing_number", "subject", "response_due_on")
    )
    for pk, number, subject, due in responses:
        state = OVERDUE if due < today else PENDING
        found[due].append(
            CalendarEntry(False, pk, number, subject, followup_signal(state, due, today, settings))
        )
    return CalendarMonth(
        first=first,
        title=f"{MONTHS[first.month - 1]} de {first.year}",
        weeks=tuple(
            tuple(
                CalendarDay(
                    day=day,
                    in_month=day.month == first.month,
                    is_today=day == today,
                    entries=tuple(found[day][:PER_DAY]),
                    more=max(0, len(found[day]) - PER_DAY),
                )
                for day in week
            )
            for week in weeks
        ),
        previous=f"{add_months(first, -1):%Y-%m}",
        next=f"{add_months(first, 1):%Y-%m}",
    )
