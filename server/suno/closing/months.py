"""Meses naturales del cierre (costos, pieza 7a). Puro: sin BD.

Un mes se representa por su primer día. `shift` es el corrimiento de la spec 2.3: lo que llega
con fecha de un mes cerrado entra el primer día del primer mes abierto posterior y conserva su
fecha original como fecha del documento.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from datetime import date, timedelta

from suno.equipment.charts import month_label

ONE_DAY = timedelta(days=1)
#: Solo dígitos ASCII y la cadena entera (`fullmatch`: `$` aceptaría un "\n" al final).
_SLUG = re.compile(r"(\d{4})-(\d{2})", re.ASCII)


def month_start(day: date) -> date:
    return day.replace(day=1)


def add_months(month: date, count: int) -> date:
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def month_end(month: date) -> date:
    return add_months(month_start(month), 1) - ONE_DAY


def months_between(first: date, last: date) -> list[date]:
    """Los meses de `first` a `last`, ambos incluidos; vacío si `last` es anterior."""
    found: list[date] = []
    current, stop = month_start(first), month_start(last)
    while current <= stop:
        found.append(current)
        current = add_months(current, 1)
    return found


def slug(month: date) -> str:
    """`2026-03`, para la URL (⚑D16)."""
    return f"{month.year:04d}-{month.month:02d}"


def parse_slug(text: str) -> date | None:
    """El mes de un `2026-03`; `None` si no es un mes válido (la vista responde 404)."""
    found = _SLUG.fullmatch(text or "")
    if found is None:
        return None
    year, month = int(found.group(1)), int(found.group(2))
    if year < 1 or not 1 <= month <= 12:
        return None
    return date(year, month, 1)


def label(month: date) -> str:
    """`Mar-2026`, como los periodos mensuales del control."""
    return month_label(month)


def shift(day: date, closed: Collection[date]) -> tuple[date, date | None]:
    """`(fecha aplicada, fecha del documento)`. Si el mes de `day` está en `closed`, el primer
    día del primer mes abierto posterior y `day`; si no, `(day, None)`."""
    month = month_start(day)
    if month not in closed:
        return day, None
    following = add_months(month, 1)
    while following in closed:
        following = add_months(following, 1)
    return following, day
