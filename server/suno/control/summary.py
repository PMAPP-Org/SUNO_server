"""Resumen y avisos de la página Valor ganado (D3 y D4, ADR-0061). Puro: solo da formato a lo
que ya calculó `earned_value.compute` (y `closing.queries.live_range`).

Tarjetas: BAC · % ganado · SPI · CPI · EAC. El EAC de la tarjeta es el **por CPI**
(`CostIndicators.eac`, el de la pieza 6a), porque el control no marca un método recomendado:
la tabla de los cuatro métodos solo marca el mínimo y el máximo, y el por CPI es el que la página
mostraba cuando no hay rango. El rango y los cuatro métodos siguen en «Ver detalle».
"""

from __future__ import annotations

from collections.abc import Sequence

from suno.closing.eac import EacRange
from suno.core.notices import IMPORTANT, INFO, WARNING, Notice, ordered
from suno.core.summary import Card, index_card, money_card, pct_text
from suno.core.templatetags.money_tags import money, money_short

from .earned_value import ControlResult
from .indices import AMBER_FROM

DETAIL = "suno/control/_notice_detail.html"
_THRESHOLD = str(AMBER_FROM).replace(".", ",")


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def control_cards(result: ControlResult | None, estimates: EacRange | None = None) -> list[Card]:
    """Las tarjetas de arriba; vacío si la página no tiene curva (sin periodos)."""
    if result is None or not result.periods:
        return []
    ind = result.indicators
    m = ind.at_cut
    cards = [
        money_card("BAC vigente", ind.bac),
        Card(
            "% ganado",
            pct_text(ind.ev_share),
            note=f"EV {money_short(m.ev)} de PV {money_short(m.pv)}",
        ),
        index_card(
            "SPI (cronograma)",
            m.spi,
            m.status,
            m.status_label,
            flag=f"SPI por debajo de {_THRESHOLD}: el avance ganado va atrás de lo planeado.",
        ),
    ]
    c = result.cost
    if c is None:
        return cards
    if c.empty:
        cards.append(Card("CPI (costo)", "—", note="Sin costos aprobados al corte"))
        cards.append(Card("EAC por CPI", "—"))
        return cards
    cards.append(
        index_card(
            "CPI (costo)",
            c.cpi,
            c.status,
            c.status_label,
            flag=f"CPI por debajo de {_THRESHOLD}: el costo real supera el valor ganado.",
        )
    )
    low = estimates.low if estimates else None
    high = estimates.high if estimates else None
    note = (
        f"Rango de 4 métodos: {money_short(low)} – {money_short(high)}"
        if low is not None and high is not None
        else (f"VAC {money_short(c.vac)}" if c.vac is not None else "")
    )
    cards.append(
        money_card(
            "EAC por CPI",
            c.eac,
            note=note,
            flag="El estimado al terminar supera el BAC." if c.over_budget else "",
        )
    )
    return cards


def control_notices(
    result: ControlResult | None,
    *,
    committed_over_budget: Sequence[str] = (),
    drafts_url: str = "",
) -> list[Notice]:
    """La franja de avisos: los de `Warnings` y `CostWarnings` (los que antes iban al final) y
    lo contratado sobre el presupuesto del desglose por ítem."""
    if result is None or not result.has_budget or not result.has_plan:
        return []
    notices: list[Notice] = []
    if committed_over_budget:
        notices.append(
            Notice(
                f"En {', '.join(committed_over_budget)} lo contratado supera el presupuesto "
                "vigente.",
                IMPORTANT,
                key="committed_over_budget",
            )
        )
    w = result.warnings
    if w.undated:
        notices.append(
            Notice(
                f"Tareas sin fechas ({len(w.undated)}): no suman al control",
                IMPORTANT,
                items=w.undated,
                key="undated",
            )
        )
    if w.unpriced:
        notices.append(
            Notice(
                f"Ítems sin precio vigente ({len(w.unpriced)}): no suman al control",
                IMPORTANT,
                items=w.unpriced,
                template=DETAIL,
                key="unpriced",
            )
        )
    if w.overrun:
        notices.append(
            Notice(
                f"Sobreejecución ({len(w.overrun)}): el exceso sobre lo planeado no entra al "
                "valor ganado",
                WARNING,
                items=w.overrun,
                template=DETAIL,
                key="overrun",
            )
        )
    if w.outside_plan:
        notices.append(
            Notice(
                f"Ejecutado fuera del plan ({len(w.outside_plan)}): ítems sin cantidad planeada "
                "en su tarea",
                WARNING,
                items=w.outside_plan,
                template=DETAIL,
                key="outside_plan",
            )
        )
    if w.no_baseline:
        notices.append(
            Notice(
                f"Tareas sin línea base ({len(w.no_baseline)}): su valor planeado usa las fechas "
                "actuales",
                WARNING,
                items=w.no_baseline,
                key="no_baseline",
            )
        )
    if w.percent_tasks:
        notices.append(
            Notice(
                f"Tareas medidas por % ({len(w.percent_tasks)}): sin plan en la matriz, no "
                "tienen valor planeado ni ganado",
                INFO,
                items=w.percent_tasks,
                template=DETAIL,
                key="percent_tasks",
            )
        )
    notices += _cost_notices(result, drafts_url)
    return ordered(notices)


def _cost_notices(result: ControlResult, drafts_url: str) -> list[Notice]:
    cw = result.cost_warnings
    if not cw:
        return []
    notices: list[Notice] = []
    if cw.exhausted:
        notices.append(
            Notice(
                "Presupuesto agotado: el costo real directo ya alcanzó el BAC y el TCPI no "
                "tiene valor",
                IMPORTANT,
                key="exhausted",
            )
        )
    if cw.unpriced_usages or cw.unpriced_trips:
        notices.append(
            Notice(
                f"Costos automáticos sin valor: {_plural(cw.unpriced_usages, 'uso')} de equipo "
                f"sin tarifa y {_plural(cw.unpriced_trips, 'viaje')} sin precio; no suman",
                IMPORTANT,
                key="unpriced_auto",
            )
        )
    if cw.unassigned:
        notices.append(
            Notice(
                f"Costo directo sin asignar ({money(cw.unassigned_total)}): entra en el AC "
                "directo, no en el desglose por capítulo ni por ítem",
                WARNING,
                items=tuple(f"{u.origin}: {money(u.amount)}" for u in cw.unassigned),
                key="unassigned",
            )
        )
    if cw.retired:
        notices.append(
            Notice(
                f"Costos de ítems o capítulos que ya no están en la versión vigente "
                f"({len(cw.retired)}): cuentan en su capítulo de origen",
                WARNING,
                items=cw.retired,
                template=DETAIL,
                key="retired",
            )
        )
    if cw.retired_tasks:
        notices.append(
            Notice(
                f"Costos de tareas que ya no están en el cronograma vigente "
                f"({money(cw.retired_tasks)}): cuentan en el AC directo, no en el desglose por "
                "tarea",
                WARNING,
                key="retired_tasks",
            )
        )
    if cw.pending_count:
        notices.append(
            Notice(
                f"Borradores por aprobar hasta el corte ({cw.pending_count}, "
                f"{money(cw.pending_amount)}): no cuentan",
                INFO,
                url=drafts_url,
                key="pending",
            )
        )
    if cw.no_admin:
        notices.append(
            Notice(
                f"Presupuestos sin línea de Administración ({len(cw.no_admin)}): no aportan "
                "administración ganada",
                INFO,
                items=cw.no_admin,
                key="no_admin",
            )
        )
    return notices
