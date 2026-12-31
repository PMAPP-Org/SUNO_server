"""Curva de avance físico del cronograma (páginas de obra D6, ADR-0062). Puro: sin BD.

- **Peso**: cada tarea hoja (no resumen) pesa sus días hábiles entre su inicio y su fin, en el
  calendario del Project: la misma ponderación por duración de `progress._leaf` (y de MS Project
  para el % de las resumen). Un hito o un rango sin días hábiles pesa 0.
- **Fechas**: las de la línea base si el cronograma tiene línea base (alguna hoja la trae); una
  hoja sin línea base usa entonces sus fechas actuales y se avisa. Sin ninguna línea base, todas
  usan las fechas actuales. Una hoja sin fechas no suma (se avisa).
- **Programado** a una fecha: cada hoja avanza lineal en días hábiles entre su inicio y su fin
  (0 antes, 1 desde su fin); el total es el promedio ponderado.
- **Real**: el promedio ponderado (con los mismos pesos) del % del Project de las hojas. Si alguna
  hoja trae % físico mayor que 0, se usa el % físico (`PhysicalPercentComplete`; la hoja que no
  lo trae usa su % completado); si no, el % completado (`PercentComplete`): MS Project exporta el
  físico en 0 cuando no se usa.

Las retiradas no llegan aquí: la vista solo pasa las tareas vigentes.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from suno.control.periods import Period, build_periods

from .mspdi import ParsedSchedule
from .workdays import WorkCalendar

PHYSICAL = "physical"
PERCENT = "percent"
SOURCE_LABELS = {PHYSICAL: "% físico del Project", PERCENT: "% completado del Project"}
#: Por debajo de esto (en puntos porcentuales) el real va atrás del programado: marca «⚠».
BEHIND_THRESHOLD_PP = 5.0
#: Proyectos de hasta estos días se ven por semanas; los más largos, por meses.
WEEKLY_MAX_DAYS = 120
HUNDRED = 100.0


@dataclass(frozen=True)
class CurveTask:
    key: str
    #: Para los avisos: «1.2 Descapote».
    label: str
    is_summary: bool
    is_milestone: bool
    start: date | None
    finish: date | None
    baseline_start: date | None
    baseline_finish: date | None
    project_pct: float | None
    project_physical_pct: float | None


@dataclass(frozen=True)
class WeightedTask:
    task: CurveTask
    start: date
    finish: date
    #: Días hábiles de [start, finish]; 0 en un hito.
    weight: int
    #: Días hábiles de [start, finish] (el denominador del avance lineal).
    span: int


@dataclass(frozen=True)
class Plan:
    items: tuple[WeightedTask, ...]
    total_weight: int
    #: El cronograma tiene línea base (alguna hoja la trae).
    baseline: bool
    #: Hojas sin línea base en un cronograma que sí la tiene: usan sus fechas actuales.
    without_baseline: tuple[str, ...]
    #: Hojas sin fechas usables: no suman.
    undated: tuple[str, ...]

    @property
    def first(self) -> date | None:
        return min((i.start for i in self.items), default=None)

    @property
    def last(self) -> date | None:
        return max((i.finish for i in self.items), default=None)


def _pct(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def leaves(tasks: Iterable[CurveTask]) -> list[CurveTask]:
    return [t for t in tasks if not t.is_summary]


def weigh(tasks: Sequence[CurveTask], calendar: WorkCalendar) -> Plan:
    leaf_tasks = leaves(tasks)
    baseline = any(t.baseline_start and t.baseline_finish for t in leaf_tasks)
    items: list[WeightedTask] = []
    without_baseline: list[str] = []
    undated: list[str] = []
    for t in leaf_tasks:
        start: date | None
        finish: date | None
        if baseline and t.baseline_start and t.baseline_finish:
            start, finish = t.baseline_start, t.baseline_finish
        else:
            start, finish = t.start, t.finish
            if baseline and start and finish:
                without_baseline.append(t.label)
        if start is None or finish is None or finish < start:
            undated.append(t.label)
            continue
        span = calendar.count_inclusive(start, finish)
        weight = 0 if t.is_milestone else span
        items.append(WeightedTask(t, start, finish, weight, span))
    return Plan(
        items=tuple(items),
        total_weight=sum(i.weight for i in items),
        baseline=baseline,
        without_baseline=tuple(without_baseline),
        undated=tuple(undated),
    )


def planned_fraction(item: WeightedTask, day: date, calendar: WorkCalendar) -> float:
    """Lo programado de la hoja a `day` (inclusive), de 0 a 1."""
    if day >= item.finish:
        return 1.0
    if day < item.start or item.span == 0:
        return 0.0
    return min(1.0, calendar.count_inclusive(item.start, day) / item.span)


def planned_pct(plan: Plan, day: date, calendar: WorkCalendar) -> float | None:
    """% programado acumulado a `day`; None si nada pesa."""
    if plan.total_weight == 0:
        return None
    done = sum(i.weight * planned_fraction(i, day, calendar) for i in plan.items if i.weight)
    return HUNDRED * done / plan.total_weight


def actual_source(tasks: Iterable[CurveTask]) -> str:
    """`PHYSICAL` si alguna hoja trae % físico mayor que 0; si no, `PERCENT`."""
    physical = any((t.project_physical_pct or 0) > 0 for t in leaves(tasks))
    return PHYSICAL if physical else PERCENT


def _task_actual(task: CurveTask, source: str) -> float:
    value = task.project_physical_pct if source == PHYSICAL else None
    if value is None:
        value = task.project_pct
    return min(HUNDRED, max(0.0, value or 0.0))


def actual_pct(plan: Plan, source: str) -> float | None:
    """% real ponderado con los pesos de `plan`; None si nada pesa."""
    if plan.total_weight == 0:
        return None
    done = sum(i.weight * _task_actual(i.task, source) for i in plan.items if i.weight)
    return done / plan.total_weight


def snapshot(tasks: Sequence[CurveTask], calendar: WorkCalendar) -> dict[str, Any]:
    """El avance de una importación, para guardarlo en `ScheduleImport.summary["progress"]`."""
    source = actual_source(tasks)
    pct = actual_pct(weigh(tasks, calendar), source)
    return {"pct": None if pct is None else round(pct, 2), "source": source}


def from_parsed(parsed: ParsedSchedule) -> list[CurveTask]:
    return [
        CurveTask(
            key=str(t.uid),
            label=f"{t.outline_number} {t.name}",
            is_summary=t.is_summary,
            is_milestone=t.is_milestone,
            start=t.start,
            finish=t.finish,
            baseline_start=t.baseline_start,
            baseline_finish=t.baseline_finish,
            project_pct=_pct(t.project_pct),
            project_physical_pct=_pct(t.project_physical_pct),
        )
        for t in parsed.tasks
    ]


def parsed_snapshot(parsed: ParsedSchedule) -> dict[str, Any]:
    return snapshot(from_parsed(parsed), parsed.calendar)


# --- La curva ------------------------------------------------------------------------------


@dataclass(frozen=True)
class RealPoint:
    day: date
    pct: float
    #: Versión de la importación (None: el cronograma vigente sin versión).
    number: int | None
    planned: float | None = None

    @property
    def gap(self) -> float | None:
        return None if self.planned is None else self.pct - self.planned


@dataclass(frozen=True)
class CurveRow:
    period: Period
    planned: float | None
    #: El último punto real del periodo, si cae en él.
    real: RealPoint | None


@dataclass(frozen=True)
class Curve:
    rows: tuple[CurveRow, ...]
    points: tuple[RealPoint, ...]
    cut: date
    planned_at_cut: float | None
    real_at_cut: float | None

    @property
    def gap(self) -> float | None:
        if self.planned_at_cut is None or self.real_at_cut is None:
            return None
        return self.real_at_cut - self.planned_at_cut

    @property
    def behind(self) -> bool:
        gap = self.gap
        return gap is not None and gap < -BEHIND_THRESHOLD_PP


def default_kind(first: date, last: date) -> str:
    return "semana" if (last - first).days <= WEEKLY_MAX_DAYS else "mes"


def build_curve(
    plan: Plan,
    calendar: WorkCalendar,
    *,
    cut: date,
    real: Sequence[RealPoint],
    real_at_cut: float | None,
    kind: str,
) -> Curve | None:
    """La serie por periodos, de `min(primer inicio, puntos, corte)` a `max(último fin, …)`.

    `real`: los puntos de las importaciones (fecha, %), sin orden; dos en la misma fecha se
    quedan con el de versión mayor. None si nada pesa (sin hojas con fechas). Puede lanzar
    `control.periods.PeriodRangeError` con fechas absurdas.
    """
    if plan.total_weight == 0:
        return None
    by_day: dict[date, RealPoint] = {}
    for point in sorted(real, key=lambda p: (p.day, p.number or 0)):
        by_day[point.day] = RealPoint(
            point.day, point.pct, point.number, planned_pct(plan, point.day, calendar)
        )
    points = tuple(by_day[d] for d in sorted(by_day))
    first = min([d for d in (plan.first,) if d] + [p.day for p in points] + [cut])
    last = max([d for d in (plan.last,) if d] + [p.day for p in points] + [cut])
    periods = build_periods(first, last, cut, kind)
    rows = []
    for period in periods:
        inside = [p for p in points if period.start <= p.day <= period.end]
        rows.append(
            CurveRow(
                period, planned_pct(plan, period.end, calendar), inside[-1] if inside else None
            )
        )
    return Curve(
        rows=tuple(rows),
        points=points,
        cut=cut,
        planned_at_cut=planned_pct(plan, cut, calendar),
        real_at_cut=real_at_cut,
    )


# --- El dibujo (como `control.chart`: viewBox 0-100, marcas en HTML) ----------------------

TICKS = tuple((pos, f"{pos} %") for pos in (0, 25, 50, 75, 100))
MAX_X_LABELS = 8


@dataclass(frozen=True)
class Drawing:
    planned_points: str
    real_points: str
    #: (left %, bottom %) de cada punto real: marcas en HTML, porque el SVG se estira.
    dots: tuple[tuple[str, str], ...]
    cut_x: str
    x_labels: tuple[tuple[str, str], ...]
    ticks: tuple[tuple[int, str], ...] = TICKS


def _coord(value: float) -> str:
    return f"{value:.2f}"


def draw(curve: Curve) -> Drawing:
    """Coordenadas del SVG. Los valores son números calculados, nunca texto del usuario."""
    origin = curve.rows[0].period.start
    span = (curve.rows[-1].period.end - origin).days + 1

    def x(day: date) -> float:
        return min(100.0, max(0.0, ((day - origin).days + 1) / span * HUNDRED))

    def y(pct: float) -> float:
        return HUNDRED - min(HUNDRED, max(0.0, pct))

    planned = ["0,100"] + [
        f"{_coord(x(r.period.end))},{_coord(y(r.planned))}"
        for r in curve.rows
        if r.planned is not None
    ]
    real = ["0,100"] + [f"{_coord(x(p.day))},{_coord(y(p.pct))}" for p in curve.points]
    dots = tuple((_coord(x(p.day)), _coord(HUNDRED - y(p.pct))) for p in curve.points)
    step = -(-len(curve.rows) // MAX_X_LABELS)
    labels = []
    for index in range(0, len(curve.rows), step):
        period = curve.rows[index].period
        middle = ((period.start - origin).days + ((period.end - period.start).days + 1) / 2) / span
        labels.append((_coord(middle * HUNDRED), period.label))
    return Drawing(
        planned_points=" ".join(planned),
        real_points=" ".join(real) if curve.points else "",
        dots=dots,
        cut_x=_coord(x(curve.cut)),
        x_labels=tuple(labels),
    )
