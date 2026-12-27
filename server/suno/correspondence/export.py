"""Excel del registro de correspondencia (spec 5.1, ⚑D20). Asuntos, referencias y nombres los
escribe un usuario o vienen de un correo: todo pasa por `safe_cell`. Fechas en ISO."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from django.utils import timezone

from suno.backoffice.export import safe_cell, to_xlsx
from suno.core.models import Communication, Deliverable, DeliverableDirection, DeliverableOrigin

from .deliverable_rules import OBLIGATION_LABELS as DELIVERABLE_OBLIGATIONS
from .deliverable_rules import STATE_LABELS as DELIVERABLE_STATE_LABELS
from .followup_rules import FollowupSettings, followup_signal
from .queries import counterpart
from .states import OBLIGATION_LABELS, STATE_LABELS, obligation

SHEET = "Correspondencia"
#: Más filas no se exportan: se pide filtrar (⚑D20).
MAX_EXPORT_ROWS = 10_000
HEADER = [
    "radicado", "sentido", "tipo", "fecha_documento", "fecha_recibo_envio", "asunto", "entidad",
    "contacto_remitente", "referencia_externa", "requiere_respuesta", "fecha_limite", "estado",
    "primera_respuesta", "radico", "enlace_webmail",
]  # fmt: skip


def register_workbook(rows: Sequence[Communication]) -> bytes:
    """`rows` viene de `queries.register_rows` (con `state` y `first_response_on`)."""
    body = []
    for row in rows:
        first = getattr(row, "first_response_on", None)
        due = row.response_due_on
        body.append(
            [
                safe_cell(value)
                for value in (
                    row.filing_number,
                    "Entrante" if row.direction == "IN" else "Saliente",
                    row.type.name,
                    row.document_date.isoformat(),
                    row.received_on.isoformat(),
                    row.subject,
                    counterpart(row),
                    row.sender_contact.name if row.sender_contact else None,
                    row.external_reference or None,
                    "sí" if row.requires_response else "no",
                    due.isoformat() if due else None,
                    STATE_LABELS[str(getattr(row, "state", ""))],
                    first.isoformat() if first else None,
                    str(row.registered_by),
                    row.source_url or None,
                )
            ]
        )
    return to_xlsx(HEADER, body, sheet_name=SHEET)


FOLLOWUP_SHEET = "Pendientes"
FOLLOWUP_HEADER = [
    "radicado", "obra", "sentido", "obligacion", "tipo", "asunto", "contraparte",
    "fecha_recibo_envio", "fecha_limite", "estado", "semaforo", "responsable",
    "fecha_limite_original", "prorrogada_el", "motivo_prorroga", "clase",
]  # fmt: skip


def _followup_row(
    row: Communication | Deliverable, today: date, settings: FollowupSettings
) -> list[object]:
    state = str(getattr(row, "state", ""))
    responsible = str(row.assignee) if getattr(row, "fu_assignee", None) else None
    if isinstance(row, Deliverable):
        signal = followup_signal(state, row.due_on, today, settings, masculine=True)
        moved = row.baseline_due_on if row.baseline_due_on != row.due_on else None
        return [
            row.code, row.project.name, DeliverableDirection(row.direction).label,
            DELIVERABLE_OBLIGATIONS[row.direction], None, row.title, row.counterpart_entity.name,
            None, row.due_on.isoformat(), DELIVERABLE_STATE_LABELS[state],
            signal.text if signal else None, responsible,
            moved.isoformat() if moved else None, None, None, "Entregable",
        ]  # fmt: skip
    due, original = row.response_due_on, row.original_due_on
    signal = followup_signal(state, due, today, settings)
    extended = timezone.localtime(row.extended_at).date() if row.extended_at else None
    return [
        row.filing_number, row.project.name,
        "Entrante" if row.direction == "IN" else "Saliente",
        OBLIGATION_LABELS[obligation(row.direction)] if row.requires_response else None,
        row.type.name, row.subject, counterpart(row), row.received_on.isoformat(),
        due.isoformat() if due else None, STATE_LABELS[state], signal.text if signal else None,
        responsible, original.isoformat() if original else None,
        extended.isoformat() if extended else None, row.extension_reason or None, "Respuesta",
    ]  # fmt: skip


def followup_workbook(
    rows: Sequence[Communication | Deliverable], today: date, settings: FollowupSettings
) -> bytes:
    """La lista de la organización (spec 3.3 de C4a), con las dos clases (C4b, ⚑D23). `rows`
    viene de `followup_queries.pending_querysets`, ya mezclada por `pending_key`."""
    body = [[safe_cell(value) for value in _followup_row(row, today, settings)] for row in rows]
    return to_xlsx(FOLLOWUP_HEADER, body, sheet_name=FOLLOWUP_SHEET)


DELIVERABLE_SHEET = "Entregables"
DELIVERABLE_HEADER = [
    "codigo", "que_hay_que_entregar", "quien_entrega", "origen", "pedido_en", "contraparte",
    "tipo_esperado", "referencia_contrato", "responsable", "fecha_entrega", "fecha_inicial",
    "corrimiento_dias", "estado", "primera_entrega", "serie", "tarea", "fin_tarea",
]  # fmt: skip


def deliverables_workbook(rows: Sequence[Deliverable]) -> bytes:
    """La lista de entregables de la obra (spec 3.1): la convención de C1 más la serie, la
    tarea, la primera entrega y el corrimiento (`due_on − baseline_due_on`, en días). `rows`
    viene de `deliverable_queries.deliverable_rows`."""
    body = []
    for row in rows:
        first = getattr(row, "first_submitted_on", None)
        task = row.task
        body.append(
            [
                safe_cell(value)
                for value in (
                    row.code,
                    row.title,
                    DeliverableDirection(row.direction).label,
                    DeliverableOrigin(row.origin).label,
                    row.source_communication.filing_number if row.source_communication else None,
                    row.counterpart_entity.name,
                    row.expected_type.name if row.expected_type else None,
                    row.contract_reference or None,
                    str(row.assignee) if getattr(row, "fu_assignee", None) else None,
                    row.due_on.isoformat(),
                    row.baseline_due_on.isoformat(),
                    (row.due_on - row.baseline_due_on).days,
                    DELIVERABLE_STATE_LABELS[str(getattr(row, "state", ""))],
                    first.isoformat() if first else None,
                    row.series.title if row.series else None,
                    str(task) if task else None,
                    task.finish.isoformat() if task and task.finish else None,
                )
            ]
        )
    return to_xlsx(DELIVERABLE_HEADER, body, sheet_name=DELIVERABLE_SHEET)
