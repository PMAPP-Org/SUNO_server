"""Seguimiento de la correspondencia (C4a, spec 1.3, 3.2 y 3.4). Puro: sin BD.

- `cutoffs` convierte la configuración en fechas (⚑D7): "vence pronto" hasta hoy + N días
  hábiles; escalada o antigua si la fecha límite es igual o anterior a su corte.
- `section_of` decide la sección de "Mis pendientes" de una comunicación abierta. Las secciones
  1 a 5 son de lo que debemos (entrantes) y la 6 de lo que nos deben (⚑D6). Cada comunicación
  va en una sola, la primera que le aplique. `followup_queries.section_filters` hace lo mismo
  en SQL y `test_followup_queries` comprueba que coinciden.
- `followup_signal` es el semáforo: el texto lleva siempre el número de días, así que el color
  nunca es la única señal. Los días hábiles se cuentan con los festivos de C1 aunque el plazo
  sea en días calendario.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from .deadlines import BUSINESS, business_days_back, business_days_between, due_date
from .states import INBOUND, OVERDUE, PENDING

__all__ = [
    "ESCALATED",
    "ESCALATE_RANGE",
    "LEAD_RANGE",
    "OVERDUE_MINE",
    "OWED",
    "SECTIONS",
    "SECTION_LABELS",
    "SHOWS_ASSIGNEE",
    "SOON_MINE",
    "STALE",
    "STALE_RANGE",
    "TODAY_MINE",
    "UNASSIGNED",
    "URGENT",
    "EVERYWHERE",
    "NOWHERE",
    "Audience",
    "Reach",
    "Cutoffs",
    "FollowupSettings",
    "Signal",
    "cutoffs",
    "followup_signal",
    "is_stale",
    "section_of",
    "settings_errors",
]

OVERDUE_MINE = "overdue_mine"
TODAY_MINE = "today_mine"
SOON_MINE = "soon_mine"
UNASSIGNED = "unassigned"
ESCALATED = "escalated"
OWED = "owed"
#: No es una sección: lo que lleva N o más días hábiles de atraso sale de todas (⚑D11).
STALE = "antiguas"
SECTIONS = (OVERDUE_MINE, TODAY_MINE, SOON_MINE, UNASSIGNED, ESCALATED, OWED)
SECTION_LABELS = {
    OVERDUE_MINE: "Vencidas a tu cargo",
    TODAY_MINE: "Vencen hoy a tu cargo",
    SOON_MINE: "Vencen pronto a tu cargo",
    UNASSIGNED: "Sin responsable",
    ESCALATED: "Escaladas",
    OWED: "Nos deben y está vencido, a tu cargo",
}
#: Secciones con la columna "Responsable" (spec 3.2).
SHOWS_ASSIGNEE = frozenset({UNASSIGNED, ESCALATED, OWED})
#: Lo que suma el contador del menú (spec 4): las secciones 1 y 2, y las escaladas del Gestor.
URGENT = (OVERDUE_MINE, TODAY_MINE, ESCALATED)

LEAD_RANGE = (1, 15)
ESCALATE_RANGE = (1, 30)
STALE_RANGE = (10, 120)
#: Más atrás no se cuentan los días hábiles: el calendario no alcanza para un año mal escrito
#: (`0026-03-20`) y una sola fila dejaría con error toda la lista.
COUNTED_YEARS = 10


@dataclass(frozen=True)
class FollowupSettings:
    """La configuración de la organización (spec 1.3); sin fila, estos valores."""

    lead_business_days: int = 3
    escalate_after_business_days: int = 3
    stale_after_business_days: int = 30


def _outside(value: int, bounds: tuple[int, int]) -> bool:
    return not bounds[0] <= value <= bounds[1]


def settings_errors(value: FollowupSettings) -> list[str]:
    errors: list[str] = []
    if _outside(value.lead_business_days, LEAD_RANGE):
        errors.append("La anticipación va de 1 a 15 días hábiles.")
    if _outside(value.escalate_after_business_days, ESCALATE_RANGE):
        errors.append("El escalamiento va de 1 a 30 días hábiles de atraso.")
    if _outside(value.stale_after_business_days, STALE_RANGE):
        errors.append("El tope de las antiguas va de 10 a 120 días hábiles de atraso.")
    if value.stale_after_business_days <= value.escalate_after_business_days:
        errors.append("El tope de las antiguas debe ser mayor que el escalamiento.")
    return errors


@dataclass(frozen=True)
class Cutoffs:
    today: date
    #: "Vence pronto": la fecha límite cae después de hoy y hasta este día.
    soon_until: date
    #: Escalada: vencida con fecha límite igual o anterior.
    escalate_until: date
    #: Antigua: vencida con fecha límite igual o anterior; sale de las secciones.
    stale_until: date


def cutoffs(today: date, settings: FollowupSettings) -> Cutoffs:
    return Cutoffs(
        today=today,
        soon_until=due_date(today, settings.lead_business_days, BUSINESS),
        escalate_until=business_days_back(today, settings.escalate_after_business_days),
        stale_until=business_days_back(today, settings.stale_after_business_days),
    )


@dataclass(frozen=True)
class Reach:
    """En qué obras aplica algo que depende del rol. Con #222 el rol puede ser distinto en cada
    obra (ADR-0047); `everywhere` es un acceso de toda la organización (⚑D29)."""

    everywhere: bool = False
    projects: frozenset[UUID] = frozenset()

    def covers(self, project_id: UUID | None) -> bool:
        return self.everywhere or (project_id is not None and project_id in self.projects)

    @property
    def anywhere(self) -> bool:
        return self.everywhere or bool(self.projects)


EVERYWHERE = Reach(everywhere=True)
NOWHERE = Reach()


@dataclass(frozen=True)
class Audience:
    """Quién mira "Mis pendientes" y en qué obras su rol le deja ver qué (⚑D5, ⚑D29)."""

    user_id: UUID
    #: Obras donde es Gestor o Colaborador (`ASSIGN`).
    unassigned: Reach
    #: Obras donde es Gestor (`ASSIGN` y `REVIEW`).
    escalated: Reach


def section_of(
    *,
    direction: str,
    state: str,
    due: date | None,
    assignee_id: UUID | None,
    audience: Audience,
    cut: Cutoffs,
    project_id: UUID | None = None,
) -> str | None:
    """`assignee_id` es el responsable **efectivo**: `None` si no tiene o si perdió el
    acceso. `project_id`: la obra, para el rol que el usuario tiene en ella (⚑D29)."""
    if state not in (PENDING, OVERDUE) or due is None:
        return None
    mine = assignee_id is not None and assignee_id == audience.user_id
    if direction == INBOUND:
        if mine:
            if state == OVERDUE:
                return OVERDUE_MINE
            if due == cut.today:
                return TODAY_MINE
            return SOON_MINE if due <= cut.soon_until else None
        if assignee_id is None:
            urgent = state == OVERDUE or due <= cut.soon_until
            return UNASSIGNED if audience.unassigned.covers(project_id) and urgent else None
        escalated = (
            audience.escalated.covers(project_id) and state == OVERDUE and due <= cut.escalate_until
        )
        return ESCALATED if escalated else None
    if state == OVERDUE and (
        mine or (assignee_id is None and audience.escalated.covers(project_id))
    ):
        return OWED
    return None


def is_stale(state: str, due: date | None, cut: Cutoffs) -> bool:
    return state == OVERDUE and due is not None and due <= cut.stale_until


@dataclass(frozen=True)
class Signal:
    #: `overdue`, `today`, `soon` u `ok` (clase CSS `co-signal-<code>`).
    code: str
    text: str


def _days(count: int) -> str:
    return "1 día hábil" if count == 1 else f"{count} días hábiles"


def followup_signal(
    state: str,
    due: date | None,
    today: date,
    settings: FollowupSettings,
    *,
    masculine: bool = False,
) -> Signal | None:
    """Spec 3.4. `None` si no está abierta o no tiene fecha límite. `masculine`: un entregable
    está "vencido" (C4b, ⚑D24)."""
    if state not in (PENDING, OVERDUE) or due is None:
        return None
    if state == OVERDUE:
        recent = today.year - due.year <= COUNTED_YEARS
        late = business_days_between(due, today) if recent else 0
        word = "Vencido" if masculine else "Vencida"
        text = f"{word} hace {_days(late)}" if late >= 1 else f"Venció el {due:%d/%m/%Y}"
        return Signal("overdue", text)
    if due == today:
        return Signal("today", "Vence hoy")
    if due <= due_date(today, settings.lead_business_days, BUSINESS):
        left = business_days_between(today, due)
        text = f"Vence en {_days(left)}" if left >= 1 else f"Vence el {due:%d/%m/%Y}"
        return Signal("soon", text)
    return Signal("ok", f"Vence el {due:%d/%m/%Y}")
