"""Excel de la foto de un mes y de la serie de cierres (costos, pieza 7a, ⚑D28).

Las etiquetas de capítulos e ítems las escribe un usuario: todo pasa por `safe_cell`. Montos como
número (`float`) y fechas en ISO, como `control.export`. Este módulo solo arma los bytes; la vista
que los entrega registra `closing.exported` en la auditoría (⚑D24).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from suno.backoffice.export import safe_cell, to_xlsx_book

from .eac import METHOD_LABELS
from .snapshot import dec

PROJECT_ROWS = (
    ("bac", "BAC"), ("pv", "PV acumulado"), ("ev", "EV acumulado"),
    ("ac_direct", "AC directo acumulado"), ("ac_indirect", "AC administración acumulado"),
    ("ac_total", "AC total acumulado"), ("pv_month", "PV del mes"), ("ev_month", "EV del mes"),
    ("ac_direct_month", "AC directo del mes"), ("ac_indirect_month", "AC administración del mes"),
    ("ac_total_month", "AC total del mes"), ("cpi", "CPI"), ("spi", "SPI"),
    ("progress", "% de avance"), ("tcpi", "TCPI"), ("trend_cpi", "CPI de la tendencia"),
)  # fmt: skip
ROW_HEADER = ["bac", "pv", "ev", "ac", "pv_mes", "ev_mes", "ac_mes", "cpi", "eac_por_cpi"]
ROW_KEYS = ["bac", "pv", "ev", "ac", "pv_month", "ev_month", "ac_month", "cpi", "eac"]
SERIES_HEADER = [
    "mes", "version", "cerro", "cerrado_el", "bac", "pv", "ev", "ac_directo", "ac_total",
    "pv_mes", "ev_mes", "ac_directo_mes", "cpi", "spi", "eac_por_cpi", "eac_minimo",
    "eac_maximo",
]  # fmt: skip


def _num(value: object) -> float | None:
    found = dec(value)
    return None if found is None else float(found)


def _eac(project: Mapping[str, Any], *, method: str = "", flag: str = "") -> float | None:
    for row in project.get("eac", []):
        if (method and row.get("method") == method) or (flag and row.get(flag)):
            return _num(row.get("eac"))
    return None


def snapshot_workbook(data: Mapping[str, Any]) -> bytes:
    project = data.get("project", {})
    obra = [[safe_cell(name), safe_cell(_num(project.get(key)))] for key, name in PROJECT_ROWS]
    obra.append([safe_cell("Rango indicativo (avance < 20 %)"),
                 safe_cell(bool(project.get("indicative")))])  # fmt: skip
    estimates = [
        [
            safe_cell(value)
            for value in (
                METHOD_LABELS.get(row.get("method", ""), row.get("method", "")),
                _num(row.get("eac")),
                _num(row.get("vac")),
                bool(row.get("lowest")),
                bool(row.get("highest")),
                bool(row.get("over_budget")),
            )
        ]  # fmt: skip
        for row in project.get("eac", [])
    ]
    chapters = [
        [safe_cell(row.get("label", "")), *(safe_cell(_num(row.get(k))) for k in ROW_KEYS)]
        for row in data.get("chapters", [])
    ]
    items = [
        [
            safe_cell(row.get("label", "")),
            safe_cell(row.get("group", "")),
            *(safe_cell(_num(row.get(k))) for k in ROW_KEYS),
        ]  # fmt: skip
        for row in data.get("items", [])
    ]
    return to_xlsx_book(
        [
            ("Obra", ["indicador", "valor"], obra),
            ("EAC", ["metodo", "eac", "vac", "minimo", "maximo", "sobre_bac"], estimates),
            ("Capítulos", ["capitulo", *ROW_HEADER], chapters),
            ("Ítems", ["item", "grupo", *ROW_HEADER], items),
        ]
    )


def series_workbook(
    rows: Sequence[tuple[date, int, str, datetime | None, Mapping[str, Any]]],
) -> bytes:
    lines = []
    for month, version, who, taken_at, project in rows:
        lines.append(
            [
                safe_cell(value)
                for value in (
                    f"{month:%Y-%m}",
                    version,
                    who,
                    taken_at.isoformat() if taken_at else "",
                    _num(project.get("bac")),
                    _num(project.get("pv")),
                    _num(project.get("ev")),
                    _num(project.get("ac_direct")),
                    _num(project.get("ac_total")),
                    _num(project.get("pv_month")),
                    _num(project.get("ev_month")),
                    _num(project.get("ac_direct_month")),
                    _num(project.get("cpi")),
                    _num(project.get("spi")),
                    _eac(project, method="cpi"),
                    _eac(project, flag="lowest"),
                    _eac(project, flag="highest"),
                )
            ]  # fmt: skip
        )
    return to_xlsx_book([("Serie", SERIES_HEADER, lines)])
