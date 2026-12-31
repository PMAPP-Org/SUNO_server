"""«Por atender» (D4, nivel 3, ADR-0063): un contador por módulo, por obra.

La Ficha de la obra lo muestra para esa obra; la campana de la barra superior lleva a
`/plataforma/por-atender/`, con lo de todas las obras de la persona, agrupado por obra.

Cada contador **reutiliza la regla de su módulo** (nada nuevo de negocio):

| Contador | Regla | Enlace |
|---|---|---|
| Contratos vencidos | el aviso `overdue` de `contracts.queries.tab_alerts` | Contratos |
| Validado sin pagar | el aviso `unpaid` de `tab_alerts` (uno por línea) | Contratos |
| Costos por aprobar | el número de la pestaña «Por aprobar» (`costs.inbox`) | Por aprobar |
| Cierres pendientes | el último mes terminado, si sigue sin cerrar (`project_months`) | Cierres |
| Correspondencia urgente | la insignia del menú (`urgent_count`) | Correspondencia |

**El acceso manda.** Cada contador se calcula solo en las obras donde abre la página a la que
enlaza, con la misma cadena de comprobaciones de `core/menu.py` (`Tool.opens_in`), y cada
consulta va por `scoped_qs`. Si la persona no puede abrir la página, no ve el número.

**Consultas fijas.** Cada contador cuenta todas las obras a la vez (`GROUP BY` obra): el número de
consultas no depende de cuántas obras sean. Aun así no es barato (lo validado sin pagar recorre
los registros de campo), así que no se calcula en cada página: solo en la Ficha (una obra) y en
la página de la campana.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from django.utils import timezone

from suno.closing.queries import last_month_open_by_project
from suno.contracts.queries import overdue_by_project, unpaid_by_project
from suno.core.context import RequestContext
from suno.core.menu import BY_KEY, COST_INBOX, Tool
from suno.core.models import Project
from suno.core.notices import IMPORTANT, INFO, LEVEL_LABELS, WARNING
from suno.correspondence.followup_queries import urgent_count_by_project
from suno.costs.inbox import pending_by_project

Count = Callable[[RequestContext, Sequence[Project], date], Mapping[UUID, int]]


def _overdue(ctx: RequestContext, projects: Sequence[Project], today: date) -> Mapping[UUID, int]:
    return overdue_by_project(ctx, [project.pk for project in projects], today=today)


def _unpaid(ctx: RequestContext, projects: Sequence[Project], today: date) -> Mapping[UUID, int]:
    return unpaid_by_project(ctx, [project.pk for project in projects], today=today)


def _costs(ctx: RequestContext, projects: Sequence[Project], today: date) -> Mapping[UUID, int]:
    return pending_by_project(ctx, projects)


def _closing(ctx: RequestContext, projects: Sequence[Project], today: date) -> Mapping[UUID, int]:
    return last_month_open_by_project(ctx, projects, today=today)


def _mail(ctx: RequestContext, projects: Sequence[Project], today: date) -> Mapping[UUID, int]:
    return urgent_count_by_project(ctx, today, [project.pk for project in projects])


@dataclass(frozen=True, slots=True)
class Counter:
    key: str
    label: str
    level: str
    #: La página a la que enlaza: su comprobación decide en qué obras se cuenta.
    tool: Tool
    count: Count


#: En el orden en que se muestran (de más grave a menos grave, con los niveles de ADR-0061).
COUNTERS: tuple[Counter, ...] = (
    Counter("overdue", "Contratos vencidos", IMPORTANT, BY_KEY["contracts"], _overdue),
    Counter("urgent_mail", "Correspondencia urgente", IMPORTANT, BY_KEY["correspondence"], _mail),
    Counter("unpaid", "Validado sin pagar", WARNING, BY_KEY["contracts"], _unpaid),
    Counter("closing", "Cierres pendientes", WARNING, BY_KEY["closing"], _closing),
    Counter("cost_inbox", "Costos por aprobar", INFO, COST_INBOX, _costs),
)


@dataclass(frozen=True, slots=True)
class Item:
    key: str
    label: str
    count: int
    #: La página de la obra (`reverse()`), nunca un dato.
    url: str
    level: str

    @property
    def level_label(self) -> str:
        return LEVEL_LABELS[self.level]


@dataclass(frozen=True, slots=True)
class ProjectAttention:
    project: Project
    items: tuple[Item, ...]

    @property
    def total(self) -> int:
        return sum(item.count for item in self.items)


def applies(ctx: RequestContext, project: Project) -> bool:
    """¿Algún contador se cuenta en la obra para la persona? (Sin consultas.)"""
    return any(counter.tool.opens_in(ctx, project) for counter in COUNTERS)


def attention(
    ctx: RequestContext, projects: Sequence[Project], *, today: date | None = None
) -> list[ProjectAttention]:
    """Lo que hay por atender en cada obra, en el orden dado; solo las obras con algo y solo los
    contadores mayores que cero. Consultas fijas, sin importar cuántas obras sean."""
    today = today or timezone.localdate()
    counts: dict[str, Mapping[UUID, int]] = {}
    allowed: dict[str, set[UUID]] = {}
    for counter in COUNTERS:
        where = [project for project in projects if counter.tool.opens_in(ctx, project)]
        allowed[counter.key] = {project.pk for project in where}
        counts[counter.key] = counter.count(ctx, where, today) if where else {}
    found = []
    for project in projects:
        items = tuple(
            Item(counter.key, counter.label, n, counter.tool.project_url(project), counter.level)
            for counter in COUNTERS
            if project.pk in allowed[counter.key]
            and (n := counts[counter.key].get(project.pk, 0)) > 0
        )
        if items:
            found.append(ProjectAttention(project, items))
    return found


def total(found: Sequence[ProjectAttention]) -> int:
    return sum(group.total for group in found)
