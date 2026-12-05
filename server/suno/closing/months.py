"""Meses naturales del cierre (costos, pieza 7a). Puro: sin BD.

Un mes se representa por su primer día. `shift` es el corrimiento de la spec 2.3: lo que llega
con fecha del último mes cerrado o de uno anterior entra el primer día del mes siguiente al último
cerrado y conserva su fecha original como fecha del documento.
"""

from __future__ import annotations

import re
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


def shift(day: date, last_closed: date | None) -> tuple[date, date | None]:
    """`(fecha aplicada, fecha del documento)`. Todo mes en o antes del último mes cerrado
    cuenta como cerrado (también los anteriores al primer cierre y los huecos): cualquier
    movimiento ahí cambiaría el acumulado de una foto. Entonces, el primer día del mes siguiente
    a `last_closed` y `day`; si no, `(day, None)`."""
    if last_closed is None or month_start(day) > last_closed:
        return day, None
    return add_months(last_closed, 1), day
