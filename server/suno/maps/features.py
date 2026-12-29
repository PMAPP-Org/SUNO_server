"""Los registros de un formulario como entidades GeoJSON para el mapa web."""

from __future__ import annotations

import uuid
from typing import Any

from django.db.models import OuterRef, Q, Subquery

from suno.core.context import RequestContext
from suno.core.models import Record, RecordReview, RecordReviewStatus
from suno.core.scoping import scoped_qs
from suno.forms.definition import (
    FormDefinition,
    TemplateDefinitionError,
    has_declared_schema,
    lookup_text,
    validate_definition,
)
from suno.maps.form_layers import GEOMETRY_LABELS, text_of

#: Los más recientes. Más entidades no se leen en un mapa.
MAX_RECORDS = 5000

_NOT_SHOWN = {*GEOMETRY_LABELS, "repeat"}


def record_features(
    ctx: RequestContext, template_id: uuid.UUID, project_id: uuid.UUID | None = None
) -> dict[str, Any]:
    """Los registros vivos del formulario, sin los que supervisión rechazó: la decisión
    vigente es la revisión más reciente (`RecordReview`), y validar después de rechazar
    lo vuelve a mostrar. Con `project_id` (el selector global, ADR-0056), solo los de las
    tareas de ese proyecto."""
    review = (
        scoped_qs(ctx, RecordReview)
        .filter(record=OuterRef("pk"))
        .order_by("-created_at")
        .values("status")[:1]
    )
    rows = scoped_qs(ctx, Record).filter(
        template_version__template_id=template_id, deleted_at__isnull=True
    )
    if project_id is not None:
        rows = rows.filter(task__project_id=project_id)
    records = list(
        rows.annotate(review_status=Subquery(review))
        .filter(Q(review_status__isnull=True) | ~Q(review_status=RecordReviewStatus.REJECTED))
        .select_related("template_version", "created_by")
        .order_by("-captured_at")[: MAX_RECORDS + 1]
    )
    definitions: dict[uuid.UUID, FormDefinition | None] = {}
    features = []
    for record in records[:MAX_RECORDS]:
        version = record.template_version
        if version.pk not in definitions:
            definitions[version.pk] = _definition(version.definition)
        definition = definitions[version.pk]
        answers = record.answers if isinstance(record.answers, dict) else {}
        for geometry in _geometries(record, definition, answers):
            features.append(
                {
                    "type": "Feature",
                    "geometry": geometry,
                    "properties": {
                        "record_id": str(record.pk),
                        "title": _title(definition, answers),
                        "author": record.created_by.display_name or record.created_by.username,
                        "captured_at": record.captured_at.isoformat(),
                        "values": _values(definition, answers),
                    },
                }
            )
    return {
        "type": "FeatureCollection",
        "features": features,
        "truncated": len(records) > MAX_RECORDS,
    }


def _definition(raw: Any) -> FormDefinition | None:
    if not has_declared_schema(raw):
        return None
    try:
        return validate_definition(raw)
    except TemplateDefinitionError:
        return None  # Una versión histórica sin esquema: se dibuja por su ubicación.


def _geometries(
    record: Record, definition: FormDefinition | None, answers: dict[str, Any]
) -> list[dict[str, Any]]:
    """Lo marcado en el formulario; si no hay nada, dónde se tomó el registro."""
    found: list[dict[str, Any]] = []
    for field in definition.fields if definition else []:
        value = answers.get(field.key)
        if field.type not in GEOMETRY_LABELS or value is None or field.check_answer(value):
            continue
        found.append(
            {"type": "Point", "coordinates": [value["lon"], value["lat"]]}
            if field.type == "location"
            else value
        )
    if not found and record.lat is not None and record.lon is not None:
        found.append({"type": "Point", "coordinates": [record.lon, record.lat]})
    return found


def _title(definition: FormDefinition | None, answers: dict[str, Any]) -> str:
    """Con qué se reconoce en la lista: lo primero escrito a mano (un código, un nombre)."""
    for field in definition.fields if definition else []:
        value = answers.get(field.key)
        if field.type in {"text", "qr"} and isinstance(value, str) and value.strip():
            return value.strip()[:80]
    return ""


def _amount(value: float, decimals: int, *, money: bool = False) -> str:
    """`1.234,50`, con `$` delante si es dinero."""
    text = f"{abs(value):,.{decimals}f}".translate(str.maketrans(",.", ".,"))
    return ("-" if value < 0 else "") + ("$ " if money else "") + text


def _values(definition: FormDefinition | None, answers: dict[str, Any]) -> list[list[str]]:
    """`[campo, respuesta]` en texto, con las etiquetas y no los códigos."""
    values = []
    for field in definition.fields if definition else []:
        value = answers.get(field.key)
        if field.type in _NOT_SHOWN or value is None:
            continue
        if field.type in {"single_choice", "multi_choice"}:
            labels = {o.value: text_of(o.label) for o in field.options}
            chosen = value if isinstance(value, list) else [value]
            text = ", ".join(labels.get(str(item), str(item)) for item in chosen)
        elif field.type == "boolean":
            text = "Sí" if value is True else "No"
        elif field.type in {"photo", "signature"}:
            text = "Adjunta"
        elif field.type == "lookup" and isinstance(value, dict):
            text = lookup_text(value)
        elif field.type == "calculated" and field.check_answer(value) is None:
            text = _amount(value, field.decimals, money=field.format == "money")
        elif isinstance(value, float):
            text = _amount(value, 6).rstrip("0").rstrip(",")
        else:
            text = str(value)
        values.append([text_of(field.label), text])
    return values
