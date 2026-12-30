"""Resumen, avisos y marcas de la lista de contratos (D3 y D4, ADR-0061). Puro: usa las filas
(`contract_rows`) y los avisos (`tab_alerts`) que la vista ya carga.

Tarjetas: Valor contratado · Ejecutado · Por ejecutar · Vencidos sin liquidar, de los contratos
aprobados y liquidados de la lista (con sus filtros). El diseño pedía «Por pagar», pero SUNO no
registra pagos de contratos en pesos (el aviso «validado sin pagar» es en cantidades), así que
esa tarjeta es «Por ejecutar» (valor vigente menos lo ejecutado en actas aprobadas).
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from collections.abc import Callable, Sequence
from decimal import Decimal
from uuid import UUID

from suno.core.models import ContractStatus
from suno.core.notices import IMPORTANT, INFO, WARNING, Notice, ordered
from suno.core.summary import Card, money_card

from .queries import Alert, ContractRow

#: Nivel y orden de cada tipo de aviso de `tab_alerts` (de más grave a menos grave).
ALERT_LEVELS = {
    "overdue": IMPORTANT,
    "unpaid": WARNING,
    "overlap": WARNING,
    "advance": WARNING,
    "stale": INFO,
}
_KIND_ORDER = tuple(ALERT_LEVELS)
_COUNTED = (ContractStatus.APPROVED, ContractStatus.SETTLED)


def contract_notices(alerts: Sequence[Alert], url_of: Callable[[UUID], str]) -> list[Notice]:
    """Los avisos de la pestaña, cada uno con el enlace a su contrato."""
    by_kind = sorted(alerts, key=lambda alert: _KIND_ORDER.index(alert.kind))
    return ordered(
        Notice(
            alert.text,
            ALERT_LEVELS[alert.kind],
            url=url_of(alert.contract_id) if alert.contract_id else "",
            key=alert.kind,
        )
        for alert in by_kind
    )


def flag_rows(rows: Sequence[ContractRow], alerts: Sequence[Alert]) -> list[ContractRow]:
    """Las filas con el texto de sus avisos (la marca «⚠» de la fila, D4 nivel 1)."""
    texts: dict[UUID, list[str]] = defaultdict(list)
    for alert in sorted(alerts, key=lambda alert: _KIND_ORDER.index(alert.kind)):
        if alert.contract_id:
            texts[alert.contract_id].append(alert.text)
    return [
        dataclasses.replace(row, flag=" · ".join(texts[row.contract.pk]))
        if row.contract.pk in texts
        else row
        for row in rows
    ]


def contract_cards(rows: Sequence[ContractRow], alerts: Sequence[Alert]) -> list[Card]:
    counted = [row for row in rows if row.contract.status in _COUNTED]
    contracted = sum((row.contract.current_value for row in counted), Decimal(0))
    executed = sum((row.progress.executed for row in counted), Decimal(0))
    pending = sum(
        (max(row.contract.current_value - row.progress.executed, Decimal(0)) for row in counted),
        Decimal(0),
    )
    overdue = sum(1 for alert in alerts if alert.kind == "overdue")
    n = len(counted)
    return [
        money_card(
            "Valor contratado",
            contracted,
            note=f"{n} contrato{'' if n == 1 else 's'} aprobado{'' if n == 1 else 's'} o "
            "liquidado" + ("" if n == 1 else "s"),
        ),
        money_card("Ejecutado", executed, note="Actas aprobadas"),
        money_card("Por ejecutar", pending, note="Valor vigente menos lo ejecutado"),
        Card(
            "Vencidos sin liquidar",
            str(overdue),
            note="Aprobados con fecha de fin pasada",
            tone="red" if overdue else "",
            flag="Hay contratos vencidos sin liquidar: ver los avisos." if overdue else "",
        ),
    ]
