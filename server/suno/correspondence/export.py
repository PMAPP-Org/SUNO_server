"""Excel del registro de correspondencia (spec 5.1, ⚑D20). Asuntos, referencias y nombres los
escribe un usuario o vienen de un correo: todo pasa por `safe_cell`. Fechas en ISO."""

from __future__ import annotations

from collections.abc import Sequence

from suno.backoffice.export import safe_cell, to_xlsx
from suno.core.models import Communication

from .queries import counterpart
from .states import STATE_LABELS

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
