"""«Ver detalle» de la página Valor ganado en bloques por pregunta (E3c, ADR-0061). Puro: solo
da formato a lo que ya calculó `earned_value.compute` (y `closing.queries.live_range`).

Cada bloque es un `<details>` con un título corto y la respuesta a su pregunta en el
`<summary>`, que se lee sin abrirlo: «Cronograma» (¿a tiempo?), «Costo» (¿cómo va el gasto?),
«Estimado al terminar» (¿cuánto costará?) y «Avance por periodo»; la administración va en una
línea al final. Dentro, a lo más tres cifras por fila (`Stat`), abreviadas con `money_short` y
el valor exacto (`money`) en el `title`, con el nombre en castellano y la sigla en gris al lado.
Lo que ya dicen las tarjetas de arriba (BAC, rango del EAC) no se repite como tarjeta.

Las plantillas solo pintan: la redacción se decide aquí, en tono impersonal y con la cifra
primero («$1.097 M atrasado respecto a lo planeado · SPI 0,80»).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from suno.closing.eac import EacRange
from suno.core.templatetags.money_tags import index2, money, money_m, money_short, pct

from .actual_cost import CostIndicators
from .earned_value import ControlResult
from .indices import AMBER_FROM

DASH = "—"
ONE = Decimal(1)
_THRESHOLD = str(AMBER_FROM).replace(".", ",")
#: Tono de una respuesta o de una cifra, a partir del semáforo del índice.
_TONES = {"green": "good", "amber": "warn", "red": "bad", "none": ""}
SPI_FLAG = f"SPI por debajo de {_THRESHOLD}: el avance ganado va atrás de lo planeado."
CPI_FLAG = f"CPI por debajo de {_THRESHOLD}: el costo real supera el valor ganado."


@dataclass(frozen=True)
class Phrase:
    """Una frase con una parte destacada: `lead` + `strong` (con su valor exacto en el `title`)
    + `tail`. `tone` es `good`, `warn`, `bad` o vacío."""

    lead: str
    strong: str = ""
    tail: str = ""
    tone: str = ""
    title: str = ""

    @property
    def text(self) -> str:
        return f"{self.lead}{self.strong}{self.tail}"


@dataclass(frozen=True)
class Stat:
    """Una cifra del bloque: nombre en castellano, sigla (`abbr`, con su nombre en `abbr_title`),
    valor abreviado y exacto, nota y, si es un índice, su etiqueta de semáforo (`chip`)."""

    label: str
    abbr: str
    abbr_title: str
    value: str
    title: str = ""
    note: str = ""
    tone: str = ""
    chip: str = ""
    chip_tone: str = ""
    #: El detalle de la marca «⚠» (vacío: sin marca).
    flag: str = ""


@dataclass(frozen=True)
class Block:
    title: str
    answer: Phrase
    stats: tuple[Stat, ...] = ()
    sentence: Phrase | None = None
    #: Sin costos aprobados al corte: el cuerpo es el mensaje de siempre.
    empty: bool = False


@dataclass(frozen=True)
class Amount:
    short: str
    exact: str


@dataclass(frozen=True)
class AdminLine:
    """«Administración: CPI adm. 2,33 · indirectos $150 M de $351 M ganados · CPI total 1,39».
    Sin línea de Administración en el presupuesto, `admin_cpi` va vacío."""

    total_cpi: str
    total_status: str
    admin_cpi: str = ""
    admin_status: str = ""
    indirect: Amount | None = None
    earned: Amount | None = None

    @property
    def has_admin(self) -> bool:
        return self.earned is not None

    @property
    def text(self) -> str:
        if self.earned is None or self.indirect is None:
            return f"Administración: sin línea de Administración · CPI total {self.total_cpi}"
        return (
            f"Administración: CPI adm. {self.admin_cpi} · indirectos {self.indirect.short} de "
            f"{self.earned.short} ganados · CPI total {self.total_cpi}"
        )


@dataclass(frozen=True)
class Detail:
    schedule: Block
    cost: Block | None
    estimate: Block | None
    #: «el presupuesto (BAC) es 5.775,4»: la nota de la escala de la tabla de los 4 métodos.
    scale_note: str
    periods: Phrase
    admin: AdminLine | None


def _amount(value: Decimal) -> Amount:
    return Amount(money_short(value), money(value))


def _signed_short(value: Decimal) -> str:
    """`+$1.119 M` o `−$1.097 M`; sin signo si redondea a cero."""
    text = money_short(value)
    return f"+{text}" if value > 0 and text != "$0" else text


def _index_text(value: Decimal | None) -> str:
    return DASH if value is None else index2(value)


def _share_note(share: Decimal | None) -> str:
    return "" if share is None else f"{pct(share)} del presupuesto"


def _rounds_to_zero(value: Decimal) -> bool:
    return money_short(abs(value)) == "$0"


# ---------------------------------------------------------------------------
# ¿Vamos a tiempo?
# ---------------------------------------------------------------------------


def schedule_answer(pv: Decimal, ev: Decimal, spi: Decimal | None, status: str) -> Phrase:
    """«$1.097 M atrasado respecto a lo planeado · SPI 0,80», «$X adelantado…» o «Según lo
    planeado · SPI 1,00»."""
    if spi is None:
        return Phrase("Sin valor planeado al corte")
    sv = ev - pv
    tone = _TONES[status]
    tail = f" · SPI {index2(spi)}"
    if _rounds_to_zero(sv):
        return Phrase("", "Según lo planeado", tail, tone)
    word = "atrasado" if sv < 0 else "adelantado"
    return Phrase(
        "", f"{money_short(abs(sv))} {word}", f" respecto a lo planeado{tail}", tone, money(sv)
    )


def schedule_sentence(spi: Decimal | None, status: str) -> Phrase | None:
    if spi is None:
        return None
    return Phrase(f"Ejecutado ${index2(spi)} por cada $1 planeado.", tone=_TONES[status])


def schedule_block(result: ControlResult) -> Block:
    ind = result.indicators
    m = ind.at_cut
    stats = (
        Stat(
            "Planeado al corte",
            "PV",
            "Valor planeado",
            money_short(m.pv),
            money(m.pv),
            note=_share_note(ind.pv_share),
        ),
        Stat(
            "Ganado al corte",
            "EV",
            "Valor ganado",
            money_short(m.ev),
            money(m.ev),
            note=_share_note(ind.ev_share),
        ),
        Stat(
            "Diferencia",
            "SV",
            "Variación del cronograma",
            _signed_short(m.sv),
            money(m.sv),
            tone=_TONES[m.status],
            chip=f"SPI {_index_text(m.spi)} · {m.status_label}",
            chip_tone=m.status,
            flag=SPI_FLAG if m.status == "red" else "",
        ),
    )
    return Block(
        "Cronograma",
        schedule_answer(m.pv, m.ev, m.spi, m.status),
        stats,
        schedule_sentence(m.spi, m.status),
    )


# ---------------------------------------------------------------------------
# ¿Cómo va el gasto?
# ---------------------------------------------------------------------------


def cost_answer(c: CostIndicators) -> Phrase:
    """«$1.119 M por debajo del valor ganado · CPI 1,34» o «$X por encima del valor ganado ·
    CPI 0,90»."""
    if c.empty:
        return Phrase("Sin costos aprobados al corte")
    if c.cpi is None:
        return Phrase("Sin costo real directo al corte")
    cv = c.cv
    tone = _TONES[c.status]
    tail = f" · CPI {index2(c.cpi)}"
    if _rounds_to_zero(cv):
        return Phrase("", "Igual al valor ganado", tail, tone)
    word = "por debajo" if cv > 0 else "por encima"
    return Phrase("", f"{money_short(abs(cv))} {word}", f" del valor ganado{tail}", tone, money(cv))


def cost_sentence(c: CostIndicators) -> Phrase | None:
    if c.empty or c.cpi is None:
        return None
    return Phrase(
        f"Ejecutado ${index2(c.cpi)} de obra por cada $1 de costo.", tone=_TONES[c.status]
    )


def cost_block(c: CostIndicators | None) -> Block | None:
    """`None` sin el módulo de costos (sin permiso); vacío sin costos aprobados al corte."""
    if c is None:
        return None
    title = "Costo"
    if c.empty:
        return Block(title, cost_answer(c), empty=True)
    spent_note = _share_note(c.ac_share)
    if c.ac_unassigned:
        unassigned = f"{money_short(c.ac_unassigned)} sin asignar"
        spent_note = f"{spent_note} · {unassigned}" if spent_note else unassigned
    stats = (
        Stat(
            "Costo real",
            "AC",
            "Costo real directo",
            money_short(c.ac_direct),
            money(c.ac_direct),
            note=spent_note,
        ),
        Stat(
            "Valor ganado",
            "EV",
            "Valor ganado",
            money_short(c.ev),
            money(c.ev),
            note="el mismo del cronograma",
        ),
        Stat(
            "Diferencia",
            "CV",
            "Variación del costo",
            _signed_short(c.cv),
            money(c.cv),
            tone=_TONES[c.status],
            chip=f"CPI {_index_text(c.cpi)} · {c.status_label}",
            chip_tone=c.status,
            flag=CPI_FLAG if c.status == "red" else "",
        ),
    )
    return Block(title, cost_answer(c), stats, cost_sentence(c))


# ---------------------------------------------------------------------------
# ¿Cuánto costará al final?
# ---------------------------------------------------------------------------


def estimate_bounds(
    c: CostIndicators, estimates: EacRange | None
) -> tuple[Decimal, Decimal] | None:
    """(mínimo, máximo) de los cuatro métodos; si todos coinciden o solo hay uno, el mismo
    valor dos veces; sin rango, el EAC por CPI; `None` sin ningún estimado."""
    if estimates is not None:
        if estimates.low is not None and estimates.high is not None:
            return estimates.low, estimates.high
        found = {e.eac for e in estimates.estimates if e.eac is not None}
        if found:
            value = next(iter(found))
            return value, value
    if c.eac is not None:
        return c.eac, c.eac
    return None


def estimate_answer(
    bac: Decimal, bounds: tuple[Decimal, Decimal] | None, *, indicative: bool = False
) -> Phrase:
    """«Entre $4.304 M y $4.668 M · por debajo del presupuesto de $5.775 M»; un solo valor si
    no hay rango."""
    if bounds is None:
        return Phrase("Sin estimado: falta valor ganado o costo real directo al corte")
    low, high = bounds
    budget = money_short(bac)
    single = money_short(low) == money_short(high)
    if single:
        lead, strong, exact = "", money_short(low), money(low)
    else:
        lead = "Entre "
        strong = f"{money_short(low)} y {money_short(high)}"
        exact = f"{money(low)} – {money(high)}"
    if high <= bac:
        where, tone = f" · por debajo del presupuesto de {budget}", "good"
        if low == bac:
            where = f" · igual al presupuesto de {budget}"
    elif low > bac:
        where, tone = f" · por encima del presupuesto de {budget}", "bad"
    else:
        where, tone = f" · el presupuesto de {budget} queda dentro del rango", "warn"
    tail = f"{where}{' (indicativo)' if indicative else ''}"
    return Phrase(lead, strong, tail, tone, exact)


def tcpi_sentence(c: CostIndicators) -> Phrase:
    """«TCPI requerido para terminar en presupuesto: 0,55 (con margen).»; por encima de 1,
    «(exige mejorar el rendimiento)»; sin valor si el presupuesto se agotó."""
    tcpi = c.tcpi
    if tcpi is None:
        if c.exhausted:
            return Phrase(
                "Presupuesto agotado: el costo real directo alcanzó el presupuesto; el TCPI no "
                "tiene valor.",
                tone="bad",
            )
        return Phrase("TCPI sin valor.")
    lead = "TCPI requerido para terminar en presupuesto: "
    if tcpi < ONE:
        return Phrase(lead, index2(tcpi), " (con margen).", "good")
    if tcpi == ONE:
        return Phrase(lead, index2(tcpi), " (sin margen).", "warn")
    return Phrase(lead, index2(tcpi), " (exige mejorar el rendimiento).", "bad")


def estimate_block(c: CostIndicators | None, estimates: EacRange | None) -> Block | None:
    """Sin costos (o sin costos al corte) no hay estimado, como antes."""
    if c is None or c.empty:
        return None
    indicative = estimates.indicative if estimates is not None else False
    return Block(
        "Estimado al terminar",
        estimate_answer(c.bac, estimate_bounds(c, estimates), indicative=indicative),
        sentence=tcpi_sentence(c),
    )


# ---------------------------------------------------------------------------
# Avance por periodo y administración
# ---------------------------------------------------------------------------


def periods_answer(result: ControlResult) -> Phrase:
    n = len(result.periods)
    series = "valor planeado, ganado y costo real" if result.cost else "valor planeado y ganado"
    return Phrase(f"{n} periodo{'' if n == 1 else 's'} · {series} por periodo")


def admin_line(c: CostIndicators | None) -> AdminLine | None:
    """Solo con costos al corte (como la tarjeta de antes)."""
    if c is None or c.empty:
        return None
    total = AdminLine(_index_text(c.total_cpi), c.total_status)
    if c.admin_earned is None:
        return total
    return AdminLine(
        total.total_cpi,
        total.total_status,
        admin_cpi=_index_text(c.admin_cpi),
        admin_status=c.admin_status,
        indirect=_amount(c.ac_indirect),
        earned=_amount(c.admin_earned),
    )


def control_detail(result: ControlResult | None, estimates: EacRange | None) -> Detail | None:
    """El detalle de la página; `None` si no hay curva (sin periodos)."""
    if result is None or not result.periods:
        return None
    return Detail(
        schedule=schedule_block(result),
        cost=cost_block(result.cost),
        estimate=estimate_block(result.cost, estimates),
        scale_note=f"el presupuesto (BAC) es {money_m(result.indicators.bac)}",
        periods=periods_answer(result),
        admin=admin_line(result.cost),
    )
