"""Excel del flujo de caja (costos, pieza 7b, spec 3, ⚑D20). Montos como número, como
`closing.export`; todo pasa por `safe_cell`. La vista registra `cashflow.exported`."""

from __future__ import annotations

from suno.backoffice.export import safe_cell, to_xlsx_book
from suno.closing.months import label

from .calc import Cashflow, Deviation, MonthRow

FLOW_HEADER = [
    "mes", "pagos_causado", "anticipos", "devolucion_retenciones", "pagos_futuros", "total",
    "acumulado", "estado",
]  # fmt: skip


def _state(row: MonthRow) -> str:
    if row.current:
        return "en curso"
    return "pasado" if row.past else "futuro"


def workbook(flow: Cashflow, found: Deviation | None) -> bytes:
    rows = [
        [
            safe_cell(value)
            for value in (
                f"{row.month:%Y-%m}",
                float(row.caused),
                float(row.advances),
                float(row.retentions),
                float(row.future),
                float(row.total),
                float(row.cumulative),
                _state(row),
            )
        ]  # fmt: skip
        for row in flow.rows
    ]
    ind = flow.indicators
    indicators: list[tuple[str, object]] = [
        ("Corte", flow.today.isoformat()),
        ("Días de pago", flow.payment_days),
        *((f"Pagos de {label(month)}", float(total)) for month, total in ind.next_months),
        ("Pagos de los próximos 3 meses", float(ind.next_total)),
        ("Resto de este mes", float(ind.rest_of_month)),
        ("Por pagar estimado", float(ind.payable)),
        ("Mes pico", label(ind.peak_month) if ind.peak_month else ""),
        ("Valor del mes pico", float(ind.peak_total) if ind.peak_total is not None else None),
        ("Retenciones por devolver", float(ind.retention_pending)),
        ("Contratos con retención por devolver", ind.retention_contracts),
        ("Anticipos por amortizar", float(ind.advance_pending)),
        ("Contratos con anticipo por amortizar", ind.advance_contracts),
        ("Costo por ejecutar (ETC)", float(flow.etc) if flow.etc is not None else None),
    ]
    if found is not None:
        indicators += [
            ("Último mes cerrado", label(found.closed_month)),
            ("Proyectado en el cierre", float(found.projected)),
            ("Proyectado hoy", float(found.now)),
            ("Desviación", float(found.diff)),
            ("Desviación %", float(found.pct) if found.pct is not None else None),
        ]
    return to_xlsx_book(
        [
            ("Flujo", FLOW_HEADER, rows),
            (
                "Indicadores",
                ["indicador", "valor"],
                [[safe_cell(name), safe_cell(value)] for name, value in indicators],
            ),
        ]  # fmt: skip
    )
