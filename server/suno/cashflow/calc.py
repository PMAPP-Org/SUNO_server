"""Flujo de caja proyectado por obra (costos, pieza 7b, spec 2). Puro: sin BD.

SUNO no registra pagos: el flujo es de pagos **esperados**. `D` = "Días de pago".

- Lo causado (`Caused`): en su fecha si es nómina, tareo o un costo automático; si no, `+D`.
- Contratos (`ContractTerms`): el anticipo en la fecha de aprobación; la retención por devolver en
  `max(fin del contrato, hoy) + D`.
- Costo por ejecutar: `ETC = max(0, EAC − AC)` (EAC por CPI de la 7a o, sin CPI, presupuesto
  restante), menos el anticipo por amortizar, repartido con la forma del valor planeado restante
  (fechas actuales, ⚑D13). "Pago repartido en el mes" (decisión del usuario del 2026-12-09): el
  valor de cada mes se causa parejo durante el mes (el mes en curso, desde mañana) y cada día se
  paga en su fecha `+D`, así que se reparte entre los meses de destino por días.

Los pagos con fecha hasta hoy se dan por hechos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_DOWN, Decimal, localcontext
from typing import Any

from suno.budgets.totals import WIDE_PRECISION, money
from suno.closing.eac import eac_by_cpi
from suno.closing.months import add_months, month_end, month_start, months_between
from suno.closing.snapshot import dec
from suno.control.indices import share_of

ZERO = Decimal("0.00")
CENT = Decimal("0.01")
ONE_DAY = timedelta(days=1)
#: Meses del indicador 1 y de la desviación (spec 2.5).
HORIZON = 3
NO_SCHEDULE = (
    "El cronograma no tiene trabajo pendiente: el costo por ejecutar se muestra en un solo mes."
)
NO_PROGRESS = "Sin avance medido no se proyecta el costo por ejecutar."


@dataclass(frozen=True)
class Caused:
    """Un pago de lo causado: un movimiento del libro, el neto de un acta (o su reversa, con
    signo menos) o un costo automático."""

    day: date
    amount: Decimal
    #: Nómina, tareo y costos automáticos: se pagan el mismo día (sin `D`).
    same_day: bool = False


@dataclass(frozen=True)
class ContractTerms:
    """Un contrato aprobado, liquidado o anulado (aprobado antes), con los saldos de sus actas
    vigentes."""

    approved_on: date
    advance: Decimal
    amortized: Decimal
    retained: Decimal
    returned: Decimal
    ends_on: date
    #: Anulado hasta el corte (M1): el anticipo se devuelve ese día y no queda nada pendiente.
    voided_on: date | None = None

    @property
    def advance_pending(self) -> Decimal:
        return ZERO if self.voided_on else self.advance - self.amortized

    @property
    def retention_pending(self) -> Decimal:
        return ZERO if self.voided_on else self.retained - self.returned


@dataclass(frozen=True)
class CashflowInput:
    today: date
    payment_days: int
    caused: Sequence[Caused] = ()
    contracts: Sequence[ContractTerms] = ()
    bac: Decimal = ZERO
    ev: Decimal = ZERO
    #: AC directo (⚑D11).
    ac: Decimal = ZERO
    #: Valor planeado posterior a hoy por mes (primer día del mes), con las fechas actuales.
    remaining_pv: Sequence[tuple[date, Decimal]] = ()


@dataclass(frozen=True)
class MonthRow:
    month: date
    caused: Decimal
    advances: Decimal
    retentions: Decimal
    future: Decimal
    total: Decimal
    cumulative: Decimal
    #: Terminó antes de hoy.
    past: bool
    current: bool


@dataclass(frozen=True)
class Indicators:
    next_months: tuple[tuple[date, Decimal], ...]
    next_total: Decimal
    rest_of_month: Decimal
    #: Nunca negativo (M4).
    payable: Decimal
    #: Reversas por pagar (valor positivo) que "Por pagar" ya descuenta, para la nota.
    payable_reversals: Decimal
    peak_month: date | None
    peak_total: Decimal | None
    retention_pending: Decimal
    retention_contracts: int
    advance_pending: Decimal
    advance_contracts: int


@dataclass(frozen=True)
class Cashflow:
    today: date
    payment_days: int
    rows: tuple[MonthRow, ...]
    indicators: Indicators
    #: `None` sin presupuesto o sin avance medido.
    etc: Decimal | None
    notices: tuple[str, ...]


@dataclass(frozen=True)
class Deviation:
    """Indicador 5 (⚑D15): los meses siguientes al último cierre, en su foto y hoy."""

    closed_month: date
    months: tuple[date, ...]
    projected: Decimal
    now: Decimal

    @property
    def diff(self) -> Decimal:
        return self.now - self.projected

    @property
    def pct(self) -> Decimal | None:
        return share_of(self.diff, self.projected)


def estimate_to_complete(bac: Decimal, ev: Decimal, ac: Decimal) -> Decimal | None:
    """`max(0, EAC − AC)` con el EAC por CPI (7a) o, sin CPI, el de presupuesto restante.
    `None` sin presupuesto o sin avance medido (spec 2.3)."""
    if bac <= 0 or ev <= 0:
        return None
    eac = eac_by_cpi(bac, ev, ac)
    if eac is None:
        eac = money(ac + bac - ev)
    return max(ZERO, eac - ac)


def _apportion(
    amount: Decimal, weights: Sequence[tuple[date, Decimal]]
) -> list[tuple[date, Decimal]]:
    """`amount` en proporción a los pesos, a centavos y en el mismo orden. Cada parte se trunca
    hacia cero y el residuo va a la de mayor peso (la primera en un empate): la suma se conserva
    exacta y ninguna parte cambia de signo (M5)."""
    total = sum((weight for _, weight in weights), Decimal(0))
    if not weights or total <= 0:
        return []
    heavy = max(range(len(weights)), key=lambda index: weights[index][1])
    parts: list[tuple[date, Decimal]] = []
    for index, (key, weight) in enumerate(weights):
        if index == heavy:
            parts.append((key, ZERO))
            continue
        with localcontext() as context:
            context.prec = WIDE_PRECISION
            parts.append((key, (amount * weight / total).quantize(CENT, rounding=ROUND_DOWN)))
    given = sum((part for _, part in parts), ZERO)
    parts[heavy] = (parts[heavy][0], amount - given)
    return parts


def _spread(
    amount: Decimal, shape: Sequence[tuple[date, Decimal]], current: date
) -> list[tuple[date, Decimal]]:
    """`amount` por mes en proporción al valor planeado restante desde el mes en curso. Vacío sin
    valor planeado (⚑D13)."""
    return _apportion(amount, [(month, pv) for month, pv in shape if month >= current and pv > 0])


def shift_by_days(
    month: date, amount: Decimal, payment_days: int, *, after: date | None = None
) -> list[tuple[date, Decimal]]:
    """ "Pago repartido en el mes" (decisión del usuario del 2026-12-09): `amount` se causa parejo
    en los días del mes (con `after`, solo en los posteriores a ese día) y cada día se paga en
    su fecha + `payment_days`. Devuelve `(mes de pago, parte)` en orden, repartido por días."""
    first, last = month, month_end(month)
    if after is not None and after >= first:
        # El mes en curso: lo que falta desde mañana (si hoy es el último día, mañana).
        first = after + ONE_DAY
        last = max(last, first)
    lag = timedelta(days=payment_days)
    days: defaultdict[date, int] = defaultdict(int)
    day = first
    while day <= last:
        days[month_start(day + lag)] += 1
        day += ONE_DAY
    return _apportion(amount, [(paid, Decimal(count)) for paid, count in days.items()])


def compute_cashflow(data: CashflowInput) -> Cashflow:
    lag = timedelta(days=data.payment_days)
    today, current = data.today, month_start(data.today)
    caused: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    advances: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    retentions: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    future: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    rest = payable = reversals = ZERO

    def book(
        bucket: defaultdict[date, Decimal], day: date, amount: Decimal, *, pending: bool = False
    ) -> None:
        """`pending`: sigue por pagar aunque su fecha sea hoy (M3, la retención por devolver)."""
        nonlocal rest
        bucket[month_start(day)] += amount
        if (day > today or pending) and month_start(day) == current:
            rest += amount

    for cost in data.caused:
        day = cost.day if cost.same_day else cost.day + lag
        book(caused, day, cost.amount)
        if day > today:
            payable += cost.amount
            if cost.amount < 0:
                reversals -= cost.amount
    for terms in data.contracts:
        if terms.advance:
            book(advances, terms.approved_on, terms.advance)
            if terms.voided_on:
                # M1: anular no borra el anticipo hacia atrás; se resta el día de la anulación.
                book(advances, terms.voided_on, -terms.advance)
        if terms.retention_pending:
            # Por devolver hasta que se apruebe la liquidación: con D = 0 y el contrato terminado
            # vence hoy y cuenta en "resto de este mes" (M3).
            book(
                retentions,
                max(terms.ends_on, today) + lag,
                terms.retention_pending,
                pending=True,
            )

    advance_pending = sum((terms.advance_pending for terms in data.contracts), ZERO)
    notices: list[str] = []
    etc = estimate_to_complete(data.bac, data.ev, data.ac)
    if etc is None:
        notices.append(NO_PROGRESS)
    else:
        pending = max(ZERO, etc - advance_pending)
        parts = _spread(pending, data.remaining_pv, current) if pending > 0 else []
        if pending > 0 and not parts:
            notices.append(NO_SCHEDULE)
            shifted = [(add_months(current, 1), pending)]
        else:
            shifted = [
                found
                for month, part in parts
                for found in shift_by_days(
                    month, part, data.payment_days, after=today if month == current else None
                )
            ]
        for month, part in shifted:
            future[month] += part
            if month == current:
                rest += part

    months = set(caused) | set(advances) | set(retentions) | set(future)
    rows: list[MonthRow] = []
    cumulative = ZERO
    if months:
        for month in months_between(min(months), max(months)):
            parts_of_month = (caused[month], advances[month], retentions[month], future[month])
            total = sum(parts_of_month, ZERO)
            cumulative += total
            rows.append(
                MonthRow(
                    month=month,
                    caused=parts_of_month[0],
                    advances=parts_of_month[1],
                    retentions=parts_of_month[2],
                    future=parts_of_month[3],
                    total=total,
                    cumulative=cumulative,
                    past=month_end(month) < today,
                    current=month == current,
                )
            )

    by_month = {row.month: row for row in rows}
    following = tuple(add_months(current, count) for count in range(1, HORIZON + 1))
    next_months = tuple(
        (month, by_month[month].total if month in by_month else ZERO) for month in following
    )
    upcoming = [row for row in rows if row.month > current and row.total > 0]
    # `max` devuelve el primero de un empate (⚑D14).
    peak = max(upcoming, key=lambda row: row.total, default=None)
    indicators = Indicators(
        next_months=next_months,
        next_total=sum((total for _, total in next_months), ZERO),
        rest_of_month=rest,
        # M4: las reversas pueden superar lo pendiente; la tarjeta no muestra deuda negativa.
        payable=max(ZERO, payable),
        payable_reversals=reversals,
        peak_month=peak.month if peak is not None else None,
        peak_total=peak.total if peak is not None else None,
        retention_pending=sum((terms.retention_pending for terms in data.contracts), ZERO),
        retention_contracts=sum(1 for terms in data.contracts if terms.retention_pending),
        advance_pending=advance_pending,
        advance_contracts=sum(1 for terms in data.contracts if terms.advance_pending),
    )
    return Cashflow(
        today=today,
        payment_days=data.payment_days,
        rows=tuple(rows),
        indicators=indicators,
        etc=etc,
        notices=tuple(notices),
    )


def deviation(
    flow: Cashflow, closed_month: date | None, stored: Mapping[str, Any] | None
) -> Deviation | None:
    """Indicador 5 (spec 2.5, ⚑D15). `None` sin cierre o si su foto no trae flujo (anterior a
    la 7b)."""
    if closed_month is None or not stored:
        return None
    months = tuple(add_months(closed_month, count) for count in range(1, HORIZON + 1))
    then = {
        date.fromisoformat(row["month"]): dec(row.get("total")) or ZERO
        for row in stored.get("months", [])
    }
    now = {row.month: row.total for row in flow.rows}
    return Deviation(
        closed_month=closed_month,
        months=months,
        projected=sum((then.get(month, ZERO) for month in months), ZERO),
        now=sum((now.get(month, ZERO) for month in months), ZERO),
    )


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def to_snapshot(flow: Cashflow) -> dict[str, Any]:
    """La clave `cashflow` de la foto del cierre (spec 2.6, ⚑D16): decimales como texto."""
    found = flow.indicators
    return {
        "payment_days": flow.payment_days,
        "cut": flow.today.isoformat(),
        "etc": _text(flow.etc),
        "months": [
            {
                "month": row.month.isoformat(),
                "caused": str(row.caused),
                "advances": str(row.advances),
                "retentions": str(row.retentions),
                "future": str(row.future),
                "total": str(row.total),
            }
            for row in flow.rows
        ],
        "indicators": {
            "next_total": str(found.next_total),
            "rest_of_month": str(found.rest_of_month),
            "payable": str(found.payable),
            "peak_month": found.peak_month.isoformat() if found.peak_month else None,
            "peak_total": _text(found.peak_total),
            "retention_pending": str(found.retention_pending),
            "retention_contracts": found.retention_contracts,
            "advance_pending": str(found.advance_pending),
            "advance_contracts": found.advance_contracts,
        },
    }
