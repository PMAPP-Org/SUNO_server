"""Campo y mapa de la demo: formularios, asignaciones, registros con fotos y revisiones, y la capa
GeoJSON de cada obra.

- Dos plantillas `suno/form@1` (las que llena el celular) y una `suno/form@2` con listas del
  proyecto y un cálculo (solo web, ADR-0053). Las que tienen un campo `location` son capas del
  mapa (ADR-0052).
- Los registros los "captura" el agente de campo en su teléfono de demo; se escriben como los
  escribe el push (con `change_seq` bajo el candado de la organización) porque no hay un servicio
  de servidor para crearlos. Las fotos son PNG generados (`photos.py`) que se suben por el
  `BlobStore` configurado. Las revisiones van por `backoffice.services.review_record`.
"""

from __future__ import annotations

import json
import random
import tempfile
import uuid
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone

from suno.attachments.web import store_upload
from suno.backoffice.services import create_assignment, review_record
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    AttachmentRole,
    Device,
    FormTemplate,
    FormTemplateVersion,
    Project,
    Record,
    RecordAttachment,
    RecordReviewStatus,
)
from suno.demo.photos import demo_png
from suno.demo.profiles import PortfolioProfile
from suno.forms.definition import DSL_VERSION, DSL_VERSION_2
from suno.forms.services import publish_version
from suno.layers.services import import_layer
from suno.sync.changeseq import acquire_org_lock, highest_change_seq

QUALITY = "Inspección de calidad (demo)"
DAILY = "Reporte diario de obra (demo)"
COST = "Costo de un ítem (demo, solo web)"


def _es(text: str) -> dict[str, str]:
    return {"es": text}


def _choices(*pairs: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"value": value, "label": _es(label)} for value, label in pairs]


QUALITY_FORM: dict[str, Any] = {
    "dsl": DSL_VERSION,
    "title": _es(QUALITY),
    "fields": [
        {"key": "elemento", "type": "text", "label": _es("Elemento inspeccionado"),
         "required": True},
        {"key": "resultado", "type": "single_choice", "label": _es("Resultado"), "required": True,
         "options": _choices(("cumple", "Cumple"), ("no_cumple", "No cumple"),
                             ("observacion", "Cumple con observación"))},
        {"key": "medida", "type": "number", "label": _es("Medida tomada"), "min": 0},
        {"key": "ubicacion", "type": "location", "label": _es("Ubicación"), "required": True},
        {"key": "foto", "type": "photo", "label": _es("Foto")},
        {"key": "observaciones", "type": "text", "label": _es("Observaciones"), "multiline": True},
    ],
}  # fmt: skip

DAILY_FORM: dict[str, Any] = {
    "dsl": DSL_VERSION,
    "title": _es(DAILY),
    "fields": [
        {"key": "clima", "type": "single_choice", "label": _es("Clima"), "required": True,
         "options": _choices(("seco", "Seco"), ("lluvia", "Lluvia"), ("lluvia_fuerte",
                                                                      "Lluvia fuerte"))},
        {"key": "personal", "type": "integer", "label": _es("Personal en obra"), "min": 0},
        {"key": "actividades", "type": "text", "label": _es("Actividades del día"),
         "multiline": True},
        {"key": "foto", "type": "photo", "label": _es("Foto general")},
    ],
}  # fmt: skip

COST_FORM: dict[str, Any] = {
    "dsl": DSL_VERSION_2,
    "title": _es(COST),
    "fields": [
        {"key": "punto", "type": "location", "label": _es("Dónde")},
        {"key": "proyecto", "type": "lookup", "label": _es("Proyecto"), "source": "project"},
        {"key": "capitulo", "type": "lookup", "label": _es("Capítulo"),
         "source": "budget_chapter", "parent": "proyecto"},
        {"key": "item", "type": "lookup", "label": _es("Ítem"), "source": "budget_item",
         "parent": "capitulo"},
        {"key": "unidad", "type": "reference", "label": _es("Unidad"), "field": "item",
         "property": "unit"},
        {"key": "cantidad", "type": "number", "label": _es("Cantidad"), "min": 0},
        {"key": "costo", "type": "calculated", "label": _es("Costo estimado"), "format": "money",
         "decimals": 0, "formula": {"op": "mul", "args": [
             {"op": "field", "field": "cantidad"},
             {"op": "field", "field": "item", "property": "unit_price"},
         ]}},
    ],
}  # fmt: skip


def publish_templates(ctx: RequestContext) -> dict[str, FormTemplateVersion]:
    """Las tres plantillas de la organización, publicadas por el propietario."""
    published = {}
    for name, definition in ((QUALITY, QUALITY_FORM), (DAILY, DAILY_FORM), (COST, COST_FORM)):
        template = FormTemplate.objects.create(org_id=ctx.org_id, name=name)
        published[name] = publish_version(
            ctx, template_id=template.pk, definition=definition, name=name
        )
    return published


def field_device(ctx: RequestContext, field: AppUser) -> Device:
    return Device.objects.create(
        id=uuid.uuid4(), org_id=ctx.org_id, owner=field, platform="android",
        app_version="0.31.0", display_name="Celular de obra (demo)",
    )  # fmt: skip


class FieldSeeder:
    """Registros de una obra: inspecciones con foto (validadas, rechazadas y pendientes) y
    reportes diarios, ligados a asignaciones del agente de campo."""

    def __init__(
        self,
        owner: RequestContext,
        supervisor: RequestContext,
        field: AppUser,
        device: Device,
        templates: dict[str, FormTemplateVersion],
        rng: random.Random,
    ) -> None:
        self.owner, self.supervisor = owner, supervisor
        self.field, self.device, self.templates, self.rng = field, device, templates, rng
        self.photos = 0

    def _seq(self) -> int:
        acquire_org_lock(self.owner.org_id)
        return highest_change_seq(self.owner) + 1

    def _photo(self, profile: PortfolioProfile, record: Record, at: datetime) -> RecordAttachment:
        self.photos += 1
        content = demo_png(profile.color, self.photos)
        blob = store_upload(
            SimpleUploadedFile(f"foto-{self.photos}.png", content, content_type="image/png")
        )
        return RecordAttachment.objects.create(
            id=uuid.uuid4(), org_id=self.owner.org_id, change_seq=self._seq(), record=record,
            blob=blob, role=AttachmentRole.FOTO, caption="Foto de demostración (generada)",
            captured_at=at,
        )  # fmt: skip

    def _record(self, version: FormTemplateVersion, at: datetime, lat: float, lon: float,
                answers: dict[str, Any], assignment: Any) -> Record:  # fmt: skip
        return Record.objects.create(
            id=uuid.uuid4(), org_id=self.owner.org_id, change_seq=self._seq(),
            template_version=version, answers=answers, lat=lat, lon=lon, accuracy_m=4.5,
            captured_at=at, device=self.device, created_by=self.field,
            assignment=assignment,
        )  # fmt: skip

    def seed(self, project: Project, profile: PortfolioProfile) -> list[Record]:
        today = timezone.localdate()
        quality = self.templates[QUALITY]
        daily = self.templates[DAILY]
        lat0, lon0 = profile.center
        assignments = [
            create_assignment(
                self.supervisor, template_version=quality, assigned_to=self.field,
                title=f"{name} – {profile.control.project_code}",
                scheduled_for=timezone.make_aware(
                    datetime.combine(today + timedelta(days=offset), time(8))
                ),
                lat=lat0, lon=lon0,
            )
            for offset, name in ((-6, "Inspecciones de la semana"), (2, "Inspección programada"))
        ]  # fmt: skip
        created: list[Record] = []
        # Doce inspecciones en las últimas seis semanas: nueve validadas, dos rechazadas y las
        # más recientes sin revisar.
        decisions = ["approved"] * 7 + ["rejected", "approved", "rejected", "pending", "pending"]
        for number, decision in enumerate(decisions):
            day = today - timedelta(days=42 - 3 * number)
            at = timezone.make_aware(datetime.combine(day, time(9 + number % 6, 15)))
            lat = lat0 + self.rng.uniform(-0.004, 0.004)
            lon = lon0 + self.rng.uniform(-0.004, 0.004)
            answers: dict[str, Any] = {
                "elemento": profile.inspections[number % len(profile.inspections)],
                "resultado": "no_cumple" if decision == "rejected" else "cumple",
                "medida": round(self.rng.uniform(1, 100), 2),
                "ubicacion": {"lat": round(lat, 6), "lon": round(lon, 6)},
                "observaciones": "Registro de demostración.",
            }
            # Sin tarea: con tarea, el registro tendría que reportar avance.
            record = self._record(quality, at, lat, lon, answers,
                                  assignments[0] if number >= 8 else None)  # fmt: skip
            photo = self._photo(profile, record, at)
            record.answers = {**answers, "foto": str(photo.pk)}
            record.save(update_fields=["answers"])
            if decision == "approved":
                review_record(self.supervisor, record, status=str(RecordReviewStatus.APPROVED))
            elif decision == "rejected":
                review_record(
                    self.supervisor, record, status=str(RecordReviewStatus.REJECTED),
                    comment="La foto no muestra la medida; repetir la toma.",
                )  # fmt: skip
            created.append(record)
        # Tres reportes diarios (con foto), sin revisar.
        for number in range(3):
            day = today - timedelta(days=3 - number)
            at = timezone.make_aware(datetime.combine(day, time(17)))
            record = self._record(daily, at, lat0, lon0, {
                "clima": ("seco", "lluvia", "seco")[number], "personal": 18 + 3 * number,
                "actividades": "Avance según programa (demostración).",
            }, None)  # fmt: skip
            photo = self._photo(profile, record, at)
            record.answers = {**record.answers, "foto": str(photo.pk)}
            record.save(update_fields=["answers"])
            created.append(record)
        return created


def import_project_layer(ctx: RequestContext, profile: PortfolioProfile) -> Any:
    """La capa GeoJSON del trazado o de los lotes, importada por el servicio de capas."""
    collection = {"type": "FeatureCollection", "features": profile.layer}
    with tempfile.TemporaryDirectory(prefix="suno-demo-") as folder:
        path = Path(folder) / f"{profile.key}.geojson"
        path.write_text(json.dumps(collection, ensure_ascii=False, sort_keys=True), "utf-8")
        return import_layer(ctx, path=path, name=profile.layer_name)
