"""Reglas puras de los entregables (correspondencia C4b, spec 1.3 y 1.4). Sin BD.

- `derive_state` es el estado de un entregable; `deliverable_queries.with_deliverable_state`
  hace lo mismo en SQL y `test_deliverable_queries` comprueba que coinciden. Solo cuentan las
  entregas cuya comunicación no está anulada.
- `as_followup_direction`: "Mis pendientes" sigue un entregable con la regla de C4a; lo que
  debemos entregar va como una entrante (⚑D18).
- `series_dates` arma las fechas de una serie: como mucho `MAX_OCCURRENCES` y antes de
  `MAX_MONTHS` meses desde la primera; un día que no existe en el mes (29 a 31) pasa al último
  del mes; luego se corre al día hábil siguiente o anterior con los festivos de C1 (⚑D14).
"""

from __future__ import annotations

import calendar
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from suno.projects.workdays import WorkCalendar

from .deadlines import holiday_calendar
from .states import INBOUND, OUTBOUND, OVERDUE, PENDING

__all__ = [
    "ADJUST_LABELS",
    "DELIVERED_LATE",
    "DELIVERED_ON_TIME",
    "EVERY_N_DAYS",
    "FREQUENCY_LABELS",
    "INTERVAL_RANGES",
    "LAST_DAY",
    "MAX_MONTHS",
    "MAX_OCCURRENCES",
    "MONTHLY",
    "NEXT",
    "NO_ADJUST",
    "OBLIGATION_LABELS",
    "OPEN_STATES",
    "PREVIOUS",
    "STATES",
    "STATE_LABELS",
    "VOID",
    "WAIVED",
    "WEEKLY",
    "SeriesDates",
    "SeriesRule",
    "add_months",
    "as_followup_direction",
    "derive_state",
    "rule_errors",
    "series_dates",
]

VOID = "void"
WAIVED = "waived"
DELIVERED_ON_TIME = "delivered_on_time"
DELIVERED_LATE = "delivered_late"
STATE_LABELS = {
    PENDING: "Pendiente",
    OVERDUE: "Vencido",
    DELIVERED_ON_TIME: "Entregado a tiempo",
    DELIVERED_LATE: "Entregado tarde",
    WAIVED: "Cerrado sin entrega",
    VOID: "Anulado",
}
STATES = tuple(STATE_LABELS)
#: Los que todavía esperan una entrega: van en "Mis pendientes" y se pueden cerrar o reprogramar.
OPEN_STATES = frozenset({PENDING, OVERDUE})
#: La columna "Sentido" de "Mis pendientes" y del Excel (⚑D22): qué obligación es.
OBLIGATION_LABELS = {OUTBOUND: "Debemos entregar", INBOUND: "Nos deben entregar"}

WEEKLY = "weekly"
MONTHLY = "monthly"
EVERY_N_DAYS = "every_n_days"
#: Lo que sigue a "Cada N" en el formulario.
FREQUENCY_LABELS = {MONTHLY: "mes(es)", WEEKLY: "semana(s)", EVERY_N_DAYS: "día(s)"}
INTERVAL_RANGES = {WEEKLY: (1, 12), MONTHLY: (1, 12), EVERY_N_DAYS: (1, 365)}
NEXT = "next"
PREVIOUS = "previous"
NO_ADJUST = "none"
ADJUST_LABELS = {
    NEXT: "Al día hábil siguiente",
    PREVIOUS: "Al día hábil anterior",
    NO_ADJUST: "Dejarla en ese día",
}
#: `day_of_month` 0: el último día de cada mes.
LAST_DAY = 0
MAX_OCCURRENCES = 60
MAX_MONTHS = 24
ONE_DAY = timedelta(days=1)


def derive_state(
    *, voided: bool, waived: bool, due: date, first_submitted_on: date | None, today: date
) -> str:
    """Spec 1.4: gana el primero que aplica. `first_submitted_on` es el `received_on` de la
    primera entrega cuya comunicación no está anulada."""
    if voided:
        return VOID
    if waived:
        return WAIVED
    if first_submitted_on is not None:
        return DELIVERED_ON_TIME if first_submitted_on <= due else DELIVERED_LATE
    return OVERDUE if due < today else PENDING


def as_followup_direction(direction: str) -> str:
    """El sentido con que "Mis pendientes" sigue un entregable: lo que debemos entregar (`OUT`)
    va como una entrante (algo que debemos) y lo que nos deben (`IN`), como una saliente. Es su
    propia inversa: también traduce el filtro "Sentido" de la lista (⚑D22)."""
    return INBOUND if direction == OUTBOUND else OUTBOUND


def add_months(day: date, months: int, day_of_month: int | None = None) -> date:
    """`months` meses después de `day`, en el día `day_of_month` (por defecto el de `day`; 0 es
    el último). Si el mes no tiene ese día (29 a 31), su último día."""
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    wanted = day.day if day_of_month is None else day_of_month
    return date(year, month, last if wanted == LAST_DAY else min(wanted, last))


@dataclass(frozen=True)
class SeriesRule:
    frequency: str
    interval: int
    start_on: date
    end_on: date | None = None
    count: int | None = None
    #: Solo la mensual: 1 a 31 o `LAST_DAY`. Sin valor, el día de `start_on`.
    day_of_month: int | None = None
    #: Solo la semanal: 0 (lunes) a 6. Sin valor, el de `start_on`.
    weekday: int | None = None
    adjust: str = NEXT


def rule_errors(rule: SeriesRule) -> list[str]:
    """Lo que se revisa antes de calcular; los mismos límites que los `CHECK` de la serie."""
    errors: list[str] = []
    bounds = INTERVAL_RANGES.get(rule.frequency)
    if bounds is None:
        return ["Elige cada cuánto se repite: semanas, meses o días."]
    if not bounds[0] <= rule.interval <= bounds[1]:
        errors.append(f"«Cada» va de {bounds[0]} a {bounds[1]}.")
    if (rule.end_on is None) == (rule.count is None):
        errors.append("Escribe hasta qué fecha se repite o cuántas entregas son, no las dos.")
    if rule.end_on is not None and rule.end_on < rule.start_on:
        errors.append("La fecha final no puede ser anterior a la primera.")
    if rule.count is not None and not 1 <= rule.count <= MAX_OCCURRENCES:
        errors.append(f"Las entregas van de 1 a {MAX_OCCURRENCES}.")
    if rule.day_of_month is not None and (
        rule.frequency != MONTHLY or not LAST_DAY <= rule.day_of_month <= 31
    ):
        errors.append("El día del mes va de 1 a 31, y solo en una serie mensual.")
    if rule.weekday is not None and (rule.frequency != WEEKLY or not 0 <= rule.weekday <= 6):
        errors.append("El día de la semana solo aplica a una serie semanal.")
    if rule.adjust not in ADJUST_LABELS:
        errors.append("Elige qué pasa si la fecha cae en un día no hábil.")
    return errors


def _raw(rule: SeriesRule) -> Iterator[date]:
    """Las fechas de la regla, sin tope ni ajuste, desde `start_on`."""
    start = rule.start_on
    if rule.frequency == MONTHLY:
        day = start.day if rule.day_of_month is None else rule.day_of_month
        first = start.replace(day=1)
        months = 0
        while True:
            found = add_months(first, months, day)
            if found >= start:
                yield found
            months += rule.interval
    elif rule.frequency == WEEKLY:
        weekday = start.weekday() if rule.weekday is None else rule.weekday
        found = start + timedelta(days=(weekday - start.weekday()) % 7)
        while True:
            yield found
            found += timedelta(weeks=rule.interval)
    else:
        found = start
        while True:
            yield found
            found += timedelta(days=rule.interval)


@dataclass(frozen=True)
class SeriesDates:
    dates: tuple[date, ...]
    #: El tope (60 entregas o 24 meses) cortó la serie antes del fin pedido.
    capped: bool
    #: 24 meses después de la primera fecha: ninguna fecha llega a este día.
    horizon: date
    #: Fechas de la regla que ya pasaron y no se crean (revisión de C4b, M1).
    past: int = 0


def _shift(day: date, step: timedelta, working: WorkCalendar) -> date:
    while not working.is_working(day):
        day += step
    return day


def series_dates(rule: SeriesRule) -> SeriesDates:
    """Spec 1.3. `rule` ya pasó `rule_errors`. Una fecha corrida al día hábil no sale del rango
    pedido (revisión de C4b, M1): si al anterior queda antes de la primera entrega o al
    siguiente pasa de «Hasta», se corre al otro lado; si tampoco cabe, no se crea."""
    horizon = add_months(rule.start_on, MAX_MONTHS)
    found: list[date] = []
    capped = False
    for day in _raw(rule):
        if rule.end_on is not None and day > rule.end_on:
            break
        if rule.count is not None and len(found) >= rule.count:
            break
        if day >= horizon or len(found) >= MAX_OCCURRENCES:
            capped = True
            break
        found.append(day)
    step = {NEXT: ONE_DAY, PREVIOUS: -ONE_DAY}.get(rule.adjust)
    if step is not None:
        # Un año antes y uno después por el ajuste de un 1 de enero o un 31 de diciembre.
        working = holiday_calendar(rule.start_on.year - 1, horizon.year + 1)
        last = rule.end_on or date.max
        moved = []
        for day in found:
            shifted = _shift(day, step, working)
            if not rule.start_on <= shifted <= last:
                shifted = _shift(day, -step, working)
            if rule.start_on <= shifted <= last:
                moved.append(shifted)
        # Dos fechas que caen en el mismo día hábil (cada día, un fin de semana) son una sola.
        found = sorted(set(moved))
    return SeriesDates(dates=tuple(found), capped=capped, horizon=horizon)
