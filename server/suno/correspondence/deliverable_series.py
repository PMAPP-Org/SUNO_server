"""Series de entregables (correspondencia C4b, spec 1.3, ⚑D13 a ⚑D16).

- `preview_series` calcula las fechas sin tocar la BD; `create_series` crea la serie y todas sus
  ocurrencias de una vez, con códigos seguidos (⚑D9).
- `update_series` cambia la regla y la plantilla, y recicla solo las ocurrencias **libres**:
  futuras, sin cambios a mano, sin entregas y sin cerrar ni anular (⚑D15).
- `cancel_series` anula las futuras abiertas (⚑D16).
- Orden de bloqueos: proyecto → `nonce` → serie → contador → ocurrencias (por fecha y código).
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    Deliverable,
    DeliverableOrigin,
    DeliverableSeries,
    DeliverableSubmission,
    Project,
)
from suno.core.policies import can_create_deliverable, can_manage_deliverables
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project

from .assignees import check_assignee
from .common import CorrespondenceRejected, clean_reason
from .deadlines import latest_due
from .deliverable_rules import (
    LAST_DAY,
    MONTHLY,
    NEXT,
    WEEKLY,
    SeriesDates,
    SeriesRule,
    rule_errors,
    series_dates,
)
from .deliverables import check_references, clean_text, lock_counter, take_codes, text_errors
from .services import EditConflict, check_assignee_choice, spend_nonce
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALREADY_CREATED",
    "CHANGED",
    "SeriesChange",
    "SeriesData",
    "cancel_series",
    "create_series",
    "data_of",
    "fingerprint",
    "locked_series",
    "preview_series",
    "series_errors",
    "update_series",
]

ALREADY_CREATED = "Esta serie ya se creó: el formulario se envió dos veces."
#: Motivo con que se anula una ocurrencia libre que la serie editada ya no tiene (⚑D15).
CHANGED = "La serie cambió: esta fecha ya no está en la serie."


@dataclass(frozen=True)
class SeriesData:
    """Lo que se escribe en "Nueva serie" (⚑D13). El día del mes o de la semana sale de
    `start_on`; `last_day` es "el último día de cada mes"."""

    title: str
    direction: str
    counterpart_entity_id: UUID | None
    frequency: str
    interval: int
    start_on: date | None
    end_on: date | None = None
    count: int | None = None
    last_day: bool = False
    adjust: str = NEXT
    assignee_id: UUID | None = None
    description: str = ""
    contract_reference: str = ""
    expected_type_id: UUID | None = None
    task_id: UUID | None = None

    def rule(self) -> SeriesRule:
        """La regla con el día efectivo. `start_on` ya pasó `series_errors`."""
        start = self.start_on or date.min
        day = (LAST_DAY if self.last_day else start.day) if self.frequency == MONTHLY else None
        return SeriesRule(
            frequency=self.frequency,
            interval=self.interval,
            start_on=start,
            end_on=self.end_on,
            count=self.count,
            day_of_month=day,
            weekday=start.weekday() if self.frequency == WEEKLY else None,
            adjust=self.adjust,
        )


def fingerprint(data: SeriesData) -> str:
    """La huella de lo que se vio en la vista previa (⚑D26): si algo cambia, "Crear" vuelve a
    mostrar las fechas. No es un control de seguridad."""
    text = repr(sorted(asdict(data).items()))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def data_of(series: DeliverableSeries) -> SeriesData:
    """La serie guardada, como datos del formulario de "Editar"."""
    return SeriesData(
        title=series.title,
        direction=series.direction,
        counterpart_entity_id=series.counterpart_entity_id,
        frequency=series.frequency,
        interval=series.interval,
        start_on=series.start_on,
        end_on=series.end_on,
        count=series.count,
        last_day=series.day_of_month == LAST_DAY,
        adjust=series.business_day_adjust,
        assignee_id=series.assignee_id,
        description=series.description,
        contract_reference=series.contract_reference,
        expected_type_id=series.expected_type_id,
        task_id=series.task_id,
    )


def series_errors(data: SeriesData, today: date) -> list[str]:
    """Lo que se revisa sin la BD."""
    errors = text_errors(data.title, data.description, data.contract_reference)
    if data.direction not in (INBOUND, OUTBOUND):
        errors.append("Elige quién entrega: nosotros o la contraparte.")
    if data.counterpart_entity_id is None:
        errors.append("Elige la contraparte.")
    if data.start_on is None:
        return [*errors, "Elige la fecha de la primera entrega."]
    if data.last_day and data.frequency != MONTHLY:
        errors.append("«El último día de cada mes» solo aplica a una serie mensual.")
    limit = latest_due(today)
    if data.start_on > limit or (data.end_on is not None and data.end_on > limit):
        errors.append(f"Las fechas no pueden pasar del {limit:%d/%m/%Y}: revisa el año.")
    return errors + rule_errors(data.rule())


def preview_series(data: SeriesData, today: date) -> SeriesDates:
    """Las fechas que se van a crear (spec 3.4: vista previa antes de confirmar)."""
    errors = series_errors(data, today)
    if errors:
        raise CorrespondenceRejected(errors)
    found = series_dates(data.rule())
    if not found.dates:
        raise CorrespondenceRejected(["Con estas reglas no sale ninguna fecha."])
    return found


def _template(data: SeriesData) -> dict[str, Any]:
    """Lo que la serie copia a cada ocurrencia (spec 1.3)."""
    return {
        "title": clean_text(data.title),
        "description": clean_text(data.description),
        "direction": data.direction,
        "counterpart_entity_id": data.counterpart_entity_id,
        "expected_type_id": data.expected_type_id,
        "contract_reference": clean_text(data.contract_reference),
        "task_id": data.task_id,
    }


def _rule_fields(rule: SeriesRule) -> dict[str, Any]:
    return {
        "frequency": rule.frequency,
        "interval": rule.interval,
        "day_of_month": rule.day_of_month,
        "weekday": rule.weekday,
        "start_on": rule.start_on,
        "end_on": rule.end_on,
        "count": rule.count,
        "business_day_adjust": rule.adjust,
    }


def _occurrences(
    ctx: RequestContext,
    project: Project,
    series: DeliverableSeries,
    template: dict[str, Any],
    codes: list[str],
    days: list[date],
    assignee: AppUser | None,
) -> list[Deliverable]:
    now = timezone.now()
    return [
        Deliverable(
            org_id=ctx.org_id,
            project=project,
            code=code,
            origin=str(DeliverableOrigin.CONTRACT),
            series=series,
            assignee=assignee,
            assigned_at=now if assignee is not None else None,
            due_on=day,
            baseline_due_on=day,
            created_by_id=ctx.user_id,
            **template,
        )
        for code, day in zip(codes, days, strict=True)
    ]


def _record(ctx: RequestContext, action: str, series: DeliverableSeries, **extra: Any) -> None:
    audit.record(
        ctx,
        action=action,
        target=f"deliverable_series:{series.pk}",
        metadata={"project": str(series.project_id), "title": series.title, **extra},
    )


def create_series(
    ctx: RequestContext, project: Project, data: SeriesData, *, nonce: str = ""
) -> tuple[DeliverableSeries, SeriesDates]:
    """Crea la serie y sus ocurrencias (spec 1.3): Gestor y Colaborador, como un entregable."""
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    planned = preview_series(data, timezone.localdate())
    check_assignee_choice(ctx, project, data.assignee_id)
    template = _template(data)
    with transaction.atomic():
        lock_project(ctx, project)
        if nonce:
            spend_nonce(ctx, nonce, ALREADY_CREATED)
        check_references(
            ctx,
            project,
            entity_id=data.counterpart_entity_id,
            type_id=data.expected_type_id,
            task_id=data.task_id,
        )
        assignee = check_assignee(ctx, project, data.assignee_id)
        series = scoped_qs(ctx, DeliverableSeries).create(
            org_id=ctx.org_id,
            project=project,
            assignee=assignee,
            created_by_id=ctx.user_id,
            **template,
            **_rule_fields(data.rule()),
        )
        days = list(planned.dates)
        codes = take_codes(lock_counter(ctx, project), len(days))
        scoped_qs(ctx, Deliverable).bulk_create(
            _occurrences(ctx, project, series, template, codes, days, assignee)
        )
        _record(
            ctx,
            AuditAction.DELIVERABLE_SERIES_CREATED,
            series,
            occurrences=len(codes),
            first=codes[0],
            last=codes[-1],
            capped=planned.capped,
        )
    return series, planned


def locked_series(ctx: RequestContext, project: Project, series_id: UUID) -> DeliverableSeries:
    found = (
        scoped_qs(ctx, DeliverableSeries)
        .select_for_update()
        .filter(pk=series_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


@dataclass(frozen=True)
class SeriesChange:
    """Lo que hizo `update_series`, para el mensaje (⚑D15)."""

    #: Libres que tomaron una fecha nueva (conservan su código).
    moved: int
    #: Ocurrencias nuevas, con códigos nuevos.
    added: int
    #: Libres que la regla nueva ya no tiene: anuladas con `CHANGED`.
    voided: int
    #: Futuras que no se tocaron: cambiadas a mano, entregadas o cerradas.
    kept: int


def update_series(
    ctx: RequestContext,
    project: Project,
    series_id: UUID,
    data: SeriesData,
    *,
    shown_version: str,
) -> SeriesChange:
    """Edita la serie (spec 1.3): el Gestor. Solo las ocurrencias libres cambian; las pasadas,
    las cambiadas a mano, las entregadas y las cerradas quedan como están. `shown_version`: el
    `updated_at` que vio el formulario (⚑D26)."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    errors = series_errors(data, today)
    if errors:
        raise CorrespondenceRejected(errors)
    rule = data.rule()
    planned = [day for day in series_dates(rule).dates if day >= today]
    template = _template(data)
    with transaction.atomic():
        lock_project(ctx, project)
        series = locked_series(ctx, project, series_id)
        if series.cancelled_at is not None:
            raise CorrespondenceRejected(["La serie está cancelada: no se edita."])
        if shown_version != series.updated_at.isoformat():
            raise EditConflict(
                ["Alguien cambió la serie mientras la editabas: revisa y guarda de nuevo."]
            )
        check_references(
            ctx,
            project,
            entity_id=data.counterpart_entity_id,
            type_id=data.expected_type_id,
            task_id=data.task_id,
            keep=series,
        )
        assignee = check_assignee(ctx, project, data.assignee_id)
        for name, value in {**template, **_rule_fields(rule)}.items():
            setattr(series, name, value)
        series.assignee = assignee
        series.updated_by_id = ctx.user_id
        series.save()
        counter = lock_counter(ctx, project)
        delivered = scoped_qs(ctx, DeliverableSubmission).filter(deliverable=OuterRef("pk"))
        future = list(
            scoped_qs(ctx, Deliverable)
            .select_for_update()
            .filter(series=series, due_on__gte=today, voided_at__isnull=True)
            .annotate(has_submissions=Exists(delivered))
            .order_by("due_on", "code")
        )
        free = [
            row
            for row in future
            if not row.detached
            and row.waived_at is None
            and not getattr(row, "has_submissions", False)
        ]
        now = timezone.now()
        moved = free[: len(planned)]
        for row, day in zip(moved, planned, strict=False):
            for name, value in template.items():
                setattr(row, name, value)
            if row.assignee_id != (assignee.pk if assignee is not None else None):
                row.assignee = assignee
                row.assigned_at = now if assignee is not None else None
            row.due_on = row.baseline_due_on = day
            row.updated_by_id = ctx.user_id
            row.updated_at = now
        scoped_qs(ctx, Deliverable).bulk_update(
            moved,
            [*template, "assignee", "assigned_at", "due_on", "baseline_due_on", "updated_by",
             "updated_at"],
        )  # fmt: skip
        extra = planned[len(moved) :]
        if extra:
            codes = take_codes(counter, len(extra))
            scoped_qs(ctx, Deliverable).bulk_create(
                _occurrences(ctx, project, series, template, codes, extra, assignee)
            )
        leftover = [row.pk for row in free[len(planned) :]]
        if leftover:
            scoped_qs(ctx, Deliverable).filter(pk__in=leftover).update(
                voided_at=now, voided_by_id=ctx.user_id, void_reason=CHANGED
            )
        change = SeriesChange(
            moved=len(moved), added=len(extra), voided=len(leftover), kept=len(future) - len(free)
        )
        _record(ctx, AuditAction.DELIVERABLE_SERIES_UPDATED, series, **asdict(change))
    return change


def cancel_series(ctx: RequestContext, project: Project, series_id: UUID, reason: str) -> int:
    """Cancela la serie (spec 1.3, ⚑D16): el Gestor, con motivo. Anula las ocurrencias futuras
    abiertas y devuelve cuántas; lo pasado, entregado o cerrado queda."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la cancelación")
    today = timezone.localdate()
    with transaction.atomic():
        lock_project(ctx, project)
        series = locked_series(ctx, project, series_id)
        if series.cancelled_at is not None:
            raise CorrespondenceRejected(["La serie ya está cancelada."])
        active = scoped_qs(ctx, DeliverableSubmission).filter(
            deliverable=OuterRef("pk"), communication__voided_at__isnull=True
        )
        rows = list(
            scoped_qs(ctx, Deliverable)
            .select_for_update()
            .filter(series=series, due_on__gte=today, voided_at__isnull=True)
            .filter(waived_at__isnull=True)
            .filter(~Exists(active))
            .order_by("due_on", "code")
        )
        now = timezone.now()
        scoped_qs(ctx, Deliverable).filter(pk__in=[row.pk for row in rows]).update(
            voided_at=now, voided_by_id=ctx.user_id, void_reason=f"Serie cancelada: {text}"[:500]
        )
        series.cancelled_at = now
        series.cancelled_by_id = ctx.user_id
        series.cancel_reason = text
        series.updated_by_id = ctx.user_id
        series.save(
            update_fields=[
                "cancelled_at",
                "cancelled_by",
                "cancel_reason",
                "updated_by",
                "updated_at",
            ]
        )
        _record(
            ctx, AuditAction.DELIVERABLE_SERIES_CANCELLED, series, voided=len(rows), reason=text
        )
    return len(rows)
