"""Plazos de respuesta (correspondencia C1, spec 2.2 y 2.3). Puro.

- **Hábiles:** lunes a viernes menos los festivos de Colombia, contando desde el día siguiente
  al inicio. Reutiliza `projects.workdays.WorkCalendar`, con los festivos como excepciones no
  laborables de los años del rango.
- **Calendario:** inicio + días; si esa fecha no es hábil, el plazo se corre al siguiente día
  hábil (art. 62 de la Ley 4 de 1913).
- **Qué plazo aplica:** primero, si requiere respuesta (la obra, si tiene fila; si no, el tipo);
  luego los días: la entidad, la obra y el tipo, en ese orden.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

from suno.projects.workdays import CalendarException, WorkCalendar

from .holidays import colombian_holidays

__all__ = [
    "term_text",
    "BUSINESS",
    "CALENDAR",
    "DAY_KINDS",
    "KIND_LABELS",
    "MAX_TERM_DAYS",
    "Level",
    "ResolvedTerm",
    "business_days_back",
    "business_days_between",
    "doubled_due_date",
    "due_date",
    "holiday_calendar",
    "latest_due",
    "pick_term",
]

BUSINESS = "business"
CALENDAR = "calendar"
DAY_KINDS = (BUSINESS, CALENDAR)
KIND_LABELS = {BUSINESS: "hábiles", CALENDAR: "calendario"}
#: Tope de cualquier plazo (spec 1.1 y 1.2: `CHECK` entre 1 y 120).
MAX_TERM_DAYS = 120
ONE_DAY = timedelta(days=1)
#: Más allá es una fecha mal escrita (revisión de C4a, I2).
MAX_DUE_YEARS = 10


@lru_cache(maxsize=16)
def holiday_calendar(first_year: int, last_year: int) -> WorkCalendar:
    """Lunes a viernes sin los festivos de `first_year` a `last_year`. No se modifica nunca:
    se puede compartir entre llamadas."""
    return WorkCalendar(
        exceptions=[
            CalendarException(start=day, end=day, working=False)
            for year in range(first_year, last_year + 1)
            for day in colombian_holidays(year)
        ]
    )


def _advance(start: date, days: int, kind: str, last_year: int) -> date:
    calendar = holiday_calendar(start.year, last_year)
    if kind == CALENDAR:
        day = start + timedelta(days=days)
        while not calendar.is_working(day):
            day += ONE_DAY
        return day
    if kind == BUSINESS:
        day, left = start, days
        while left:
            day += ONE_DAY
            if calendar.is_working(day):
                left -= 1
        return day
    raise ValueError(f"Tipo de plazo desconocido: {kind!r}.")


def due_date(start: date, days: int, kind: str) -> date:
    """Fecha límite de un plazo de `days` días (`business` o `calendar`) que corre desde
    `start`."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"El plazo debe estar entre 1 y {MAX_TERM_DAYS} días.")
    # 120 días hábiles o calendario caben en menos de un año: bastan este año y el siguiente.
    return _advance(start, days, kind, start.year + 1)


def doubled_due_date(start: date, days: int, kind: str) -> date:
    """Tope de una prórroga de la Ley 1755 (C4a, spec 1.4, ⚑D15): el doble de un plazo de
    `days` días, desde el mismo inicio y con el mismo tipo de día. Hasta 240 días."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"El plazo debe estar entre 1 y {MAX_TERM_DAYS} días.")
    return _advance(start, 2 * days, kind, start.year + 2)


def latest_due(received: date) -> date:
    """La fecha límite más lejana que se acepta: 10 años después del recibo o envío."""
    year = received.year + MAX_DUE_YEARS
    if year > date.max.year:
        return date.max
    try:
        return received.replace(year=year)
    except ValueError:  # 29 de febrero
        return received.replace(year=year, day=28)


def business_days_back(end: date, days: int) -> date:
    """La fecha más reciente `d` con al menos `days` días hábiles en `(d, end]` (C4a, ⚑D7): una
    comunicación con fecha límite `<= d` lleva `days` o más días hábiles de atraso en `end`."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"Los días deben estar entre 1 y {MAX_TERM_DAYS}.")
    # 120 días hábiles hacia atrás caben en menos de un año.
    calendar = holiday_calendar(end.year - 1, end.year)
    day, left = end, days
    while left:
        if calendar.is_working(day):
            left -= 1
        day -= ONE_DAY
    return day


def business_days_between(start: date, end: date) -> int:
    """Días hábiles de `start` a `end`, contados en `(start, end]` (de un viernes al lunes
    siguiente hay 1); negativo si `end` es anterior."""
    calendar = holiday_calendar(min(start, end).year, max(start, end).year)
    return calendar.signed_gap(start, end)


@dataclass(frozen=True)
class Level:
    """Un nivel de plazo: el tipo (organización), el tipo en la obra o la entidad."""

    requires_response: bool
    days: int | None
    kind: str


@dataclass(frozen=True)
class ResolvedTerm:
    requires_response: bool
    days: int | None
    kind: str
    #: De dónde sale, para el formulario ("plazo de la entidad Interventoría XYZ").
    source: str

    @property
    def label(self) -> str:
        if not self.requires_response:
            return f"No requiere respuesta — {self.source}"
        if self.days is None:
            return f"Sin plazo — {self.source}"
        unit = "día" if self.days == 1 else "días"
        return f"{self.days} {unit} {KIND_LABELS[self.kind]} — {self.source}"

    def due(self, start: date) -> date | None:
        if not self.requires_response or self.days is None:
            return None
        return due_date(start, self.days, self.kind)


def pick_term(
    *,
    organization: Level,
    project: Level | None,
    entity: Level | None,
    entity_name: str = "",
) -> ResolvedTerm:
    """Spec 2.3. El plazo de la entidad nunca decide si se requiere respuesta, solo los días."""
    decides = project if project is not None else organization
    if not decides.requires_response:
        where = "la obra" if project is not None else "el tipo"
        return ResolvedTerm(False, None, BUSINESS, f"según {where}")
    levels = (
        (entity, f"plazo de la entidad {entity_name}"),
        (project, "plazo de la obra"),
        (organization, "plazo de la organización"),
    )
    for level, source in levels:
        if level is not None and level.days is not None:
            return ResolvedTerm(True, level.days, level.kind, source)
    return ResolvedTerm(True, None, BUSINESS, "ningún nivel trae días: escribe la fecha límite")


def term_text(requires_response: bool, days: int | None, kind: str | None) -> str:
    """Un plazo en palabras: "10 días hábiles", "No requiere respuesta" o "Sin plazo"."""
    if not requires_response:
        return "No requiere respuesta"
    if days is None or kind not in KIND_LABELS:
        return "Sin plazo"
    return f"{days} {'día' if days == 1 else 'días'} {KIND_LABELS[str(kind)]}"
