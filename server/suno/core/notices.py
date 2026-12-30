"""Avisos de una página de módulo (D4, nivel 2, ADR-0061). Puro.

Cada página de módulo pinta **una sola franja** de avisos, `suno/_notices.html`, justo debajo de
su fila de pestañas: plegada, con «⚠ N avisos · Ver», y los avisos de más grave a menos grave.
Cada vista arma sus avisos con lo que ya calcula (no hay consultas nuevas aquí).

El sistema no modela una gravedad propia de cada aviso, así que hay tres niveles fijos:

1. `IMPORTANT`: algo que deja cifras por fuera o vencido (no suma al control, contrato vencido,
   presupuesto agotado, lo contratado supera el presupuesto);
2. `WARNING`: algo que hay que revisar pero el cálculo lo tiene en cuenta;
3. `INFO`: una nota sobre cómo se calcula.

Dentro de un nivel se conserva el orden en que la vista los dio.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

IMPORTANT = "important"
WARNING = "warning"
INFO = "info"
LEVELS = (IMPORTANT, WARNING, INFO)
LEVEL_LABELS = {IMPORTANT: "Importante", WARNING: "Revisar", INFO: "Nota"}


@dataclass(frozen=True)
class Notice:
    text: str
    level: str = WARNING
    #: Su fila o su detalle (una ruta de la app, hecha con `reverse()`); vacío si no hay.
    url: str = ""
    #: El detalle plegado: una lista de textos, o filas que pinta `template`.
    items: tuple[Any, ...] = ()
    #: Plantilla del detalle (ruta fija del código, nunca un dato), con `n` en el contexto.
    template: str = ""
    #: Qué aviso es, para la plantilla del detalle y las pruebas.
    key: str = ""

    def __post_init__(self) -> None:
        if self.level not in LEVELS:
            raise ValueError(f"Nivel de aviso desconocido: {self.level!r}")

    @property
    def level_label(self) -> str:
        return LEVEL_LABELS[self.level]

    @property
    def has_detail(self) -> bool:
        return bool(self.items or self.template)


def ordered(notices: Iterable[Notice]) -> list[Notice]:
    """De más grave a menos grave; en un mismo nivel, en el orden dado (orden estable)."""
    return sorted(notices, key=lambda notice: LEVELS.index(notice.level))
