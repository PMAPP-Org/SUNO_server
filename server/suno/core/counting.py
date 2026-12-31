"""Conteos por obra en una sola consulta (Por atender, ADR-0063)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.db.models import Count


def count_by_project(rows: Any, field: str = "project_id") -> Counter[UUID]:
    """Cuántas filas de `rows` (un queryset ya acotado con `scoped_qs`) hay por obra: una
    consulta `GROUP BY`, sin importar cuántas obras sean."""
    return Counter(
        dict(rows.order_by().values(field).annotate(n=Count("pk")).values_list(field, "n"))
    )


def add_counts(counts: Iterable[Counter[UUID]]) -> Counter[UUID]:
    total: Counter[UUID] = Counter()
    for found in counts:
        total.update(found)
    return total
