"""Entregables de una obra (correspondencia C4b, spec 1 y 2).

- Todo en `transaction.atomic`, con `scoped_qs` y la auditoría en la misma transacción. Orden de
  bloqueos (ADR-0035): proyecto → `nonce` → contador → entregable → comunicación. Las políticas
  se revisan antes de bloquear.
- El código `ENT-NNNN` sale de `DeliverableCounter` bajo el bloqueo (⚑D9): sin repetidos, y un
  `rollback` devuelve el número.
- Un entregable se cumple siempre con un radicado de la misma obra (spec 1.2). SUNO no envía
  correos: lo que vence se ve en "Mis pendientes".
- `detached` (⚑D17): una ocurrencia de una serie que alguien cambió a mano. Editar la serie ya
  no la toca.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from datetime import date
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationRecipientEntity,
    CommunicationType,
    CorrespondenceEntity,
    Deliverable,
    DeliverableCounter,
    DeliverableOrigin,
    DeliverableSeries,
    DeliverableSubmission,
    Project,
    Task,
)
from suno.core.policies import (
    can_create_deliverable,
    can_manage_deliverables,
    can_reschedule_deliverable,
    can_take_correspondence,
    can_update_deliverable,
)
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project

from .assignees import (
    Assignable,
    check_assignee,
    default_assignee_id,
    effective_assignee_id,
    may_assign,
)
from .common import CorrespondenceRejected, clean_reason
from .deadlines import latest_due
from .deliverable_rules import OPEN_STATES, derive_state
from .services import EditConflict, check_assignee_choice, locked_communication, spend_nonce
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALREADY_CREATED",
    "EDIT_LABELS",
    "DeliverableData",
    "DeliverableEdit",
    "apply_deliverable_assignment",
    "assign_deliverable",
    "check_references",
    "clean_text",
    "create_deliverable",
    "current_state",
    "data_errors",
    "deliverable_code",
    "edit_of",
    "first_submitted_on",
    "link_submission",
    "lock_counter",
    "locked_deliverable",
    "next_codes",
    "release_deliverable",
    "request_proposal",
    "reschedule",
    "submission_errors",
    "take_codes",
    "take_deliverable",
    "text_errors",
    "unlink_submission",
    "update_deliverable",
    "void_deliverable",
    "waive_deliverable",
]

MAX_TITLE = 300
MAX_DESCRIPTION = 5000
MAX_REFERENCE = 200
#: La fecha más antigua de un entregable (revisión de C4b, I2), como el calendario del mes.
OLDEST_DUE = date(2000, 1, 1)
CODE_PREFIX = "ENT"
ALREADY_CREATED = "Este entregable ya se creó: el formulario se envió dos veces."
#: Lo que dice "Editar" de cada campo que cambió mientras alguien editaba (⚑D26).
EDIT_LABELS = {
    "title": "qué hay que entregar",
    "counterpart_entity_id": "la contraparte",
    "description": "la descripción",
    "contract_reference": "la referencia del contrato",
    "expected_type_id": "el tipo de comunicación",
    "task_id": "la tarea",
}


def clean_text(text: str) -> str:
    """Sin espacios en los extremos y con los saltos de línea del navegador (`\\r\\n`) como
    `\\n`: así se guarda y así se compara lo que mostró un formulario (⚑D26)."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


@dataclass(frozen=True)
class DeliverableData:
    """Lo que se escribe al crear (spec 1.1, ⚑D5). El origen sale de dónde se crea (⚑D4)."""

    title: str
    direction: str
    counterpart_entity_id: UUID | None
    due_on: date | None
    assignee_id: UUID | None = None
    description: str = ""
    contract_reference: str = ""
    expected_type_id: UUID | None = None
    task_id: UUID | None = None


@dataclass(frozen=True)
class DeliverableEdit:
    """Lo que se edita (spec 2 y ⚑D28). También es lo que "mostró" un formulario (⚑D26)."""

    title: str
    counterpart_entity_id: UUID | None
    description: str = ""
    contract_reference: str = ""
    expected_type_id: UUID | None = None
    task_id: UUID | None = None

    def cleaned(self) -> DeliverableEdit:
        return replace(
            self,
            title=clean_text(self.title),
            description=clean_text(self.description),
            contract_reference=clean_text(self.contract_reference),
        )


def edit_of(deliverable: Deliverable) -> DeliverableEdit:
    return DeliverableEdit(
        title=deliverable.title,
        counterpart_entity_id=deliverable.counterpart_entity_id,
        description=deliverable.description,
        contract_reference=deliverable.contract_reference,
        expected_type_id=deliverable.expected_type_id,
        task_id=deliverable.task_id,
    )


def deliverable_code(number: int) -> str:
    """`ENT-0001`; pasados 9999 crece a 5 dígitos, como el radicado (⚑D9)."""
    return f"{CODE_PREFIX}-{number:04d}"


def text_errors(title: str, description: str, reference: str) -> list[str]:
    errors: list[str] = []
    text = clean_text(title)
    if not text:
        errors.append("Escribe qué hay que entregar.")
    elif len(text) > MAX_TITLE:
        errors.append(f"«Qué hay que entregar» pasa de {MAX_TITLE} caracteres.")
    if len(clean_text(description)) > MAX_DESCRIPTION:
        errors.append(f"La descripción pasa de {MAX_DESCRIPTION} caracteres.")
    if len(clean_text(reference)) > MAX_REFERENCE:
        errors.append(f"La referencia del contrato pasa de {MAX_REFERENCE} caracteres.")
    return errors


def data_errors(data: DeliverableData, today: date) -> list[str]:
    """Lo que se revisa sin la BD."""
    errors = text_errors(data.title, data.description, data.contract_reference)
    if data.direction not in (INBOUND, OUTBOUND):
        errors.append("Elige quién entrega: nosotros o la contraparte.")
    if data.counterpart_entity_id is None:
        errors.append("Elige la contraparte.")
    if data.due_on is None:
        errors.append("Elige la fecha de entrega.")
    elif data.due_on < OLDEST_DUE:
        # Revisión de C4b, I2: un año sin sentido (el 1) no llega al calendario de festivos.
        errors.append(
            f"La fecha de entrega no puede ser anterior al {OLDEST_DUE:%d/%m/%Y}: revisa el año."
        )
    elif data.due_on > latest_due(today):
        errors.append(
            f"La fecha de entrega no puede pasar del {latest_due(today):%d/%m/%Y}: revisa el año."
        )
    return errors


def check_references(
    ctx: RequestContext,
    project: Project,
    *,
    entity_id: UUID | None,
    type_id: UUID | None,
    task_id: UUID | None,
    keep: Deliverable | DeliverableSeries | None = None,
) -> None:
    """Contraparte activa del directorio, tipo activo y tarea vigente del cronograma de esta obra
    (⚑D27). Al editar se aceptan los que `keep` ya usa aunque ya no estén activos o la tarea se
    haya retirado."""
    errors: list[str] = []
    if entity_id is not None:
        entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id).first()
        kept = keep is not None and keep.counterpart_entity_id == entity_id
        if entity is None or (not entity.is_active and not kept):
            errors.append("Elige una contraparte activa del directorio.")
    if type_id is not None:
        kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
        kept = keep is not None and keep.expected_type_id == type_id
        if kind is None or (not kind.is_active and not kept):
            errors.append("Elige un tipo de comunicación activo.")
    if task_id is not None:
        task = scoped_qs(ctx, Task).filter(pk=task_id, project=project).first()
        kept = keep is not None and keep.task_id == task_id
        if task is None:
            errors.append("La tarea debe ser del cronograma de esta obra.")
        elif task.retired_in_id is not None and not kept:
            errors.append("Esa tarea ya no está en el cronograma vigente de la obra.")
        elif task.is_summary and not kept:
            # Revisión de C4b, M4: la lista solo ofrece tareas que no son resumen.
            errors.append("Elige una tarea del cronograma que no sea un resumen.")
    if errors:
        raise CorrespondenceRejected(errors)


def lock_counter(ctx: RequestContext, project: Project) -> DeliverableCounter:
    """El contador de la obra, bloqueado; con el proyecto ya bloqueado, crearlo no compite
    (⚑D9). Va antes de bloquear entregables (orden de bloqueos)."""
    counter, _ = (
        scoped_qs(ctx, DeliverableCounter)
        .select_for_update()
        .get_or_create(org_id=ctx.org_id, project=project, defaults={"last_number": 0})
    )
    return counter


def take_codes(counter: DeliverableCounter, count: int) -> list[str]:
    """`count` códigos seguidos de un contador ya bloqueado."""
    first = counter.last_number + 1
    counter.last_number += count
    counter.save(update_fields=["last_number"])
    return [deliverable_code(number) for number in range(first, first + count)]


def next_codes(ctx: RequestContext, project: Project, count: int) -> list[str]:
    """`count` códigos seguidos de la obra, con el proyecto ya bloqueado (⚑D9)."""
    return take_codes(lock_counter(ctx, project), count)


def locked_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    found = (
        scoped_qs(ctx, Deliverable)
        .select_for_update()
        .filter(pk=deliverable_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


def first_submitted_on(ctx: RequestContext, deliverable: Deliverable) -> date | None:
    """`received_on` de la primera entrega cuya comunicación no está anulada (⚑D10)."""
    found: date | None = (
        scoped_qs(ctx, DeliverableSubmission)
        .filter(deliverable=deliverable, communication__voided_at__isnull=True)
        .order_by("communication__received_on")
        .values_list("communication__received_on", flat=True)
        .first()
    )
    return found


def current_state(ctx: RequestContext, deliverable: Deliverable, today: date) -> str:
    return derive_state(
        voided=deliverable.voided_at is not None,
        waived=deliverable.waived_at is not None,
        due=deliverable.due_on,
        first_submitted_on=first_submitted_on(ctx, deliverable),
        today=today,
    )


def _record(ctx: RequestContext, action: str, deliverable: Deliverable, **extra: Any) -> None:
    audit.record(
        ctx,
        action=action,
        target=f"deliverable:{deliverable.pk}",
        metadata={"project": str(deliverable.project_id), "code": deliverable.code, **extra},
    )


def _touch(deliverable: Deliverable) -> list[str]:
    """Marca como cambiada a mano una ocurrencia de una serie (⚑D17). Devuelve el campo que
    hay que sumar a `update_fields`. Solo la marcan los cambios de fecha o de contenido
    (editar, reprogramar) y ligar una entrega; el responsable no (revisión de C4b, I1): quien
    toma una ocurrencia la sigue teniendo cuando se edita la serie."""
    if deliverable.series_id is None or deliverable.detached:
        return []
    deliverable.detached = True
    return ["detached"]


def _source(ctx: RequestContext, project: Project, communication_id: UUID) -> Communication:
    """La comunicación que pide el entregable: de la obra y sin anular. No se bloquea: anularla
    también bloquea el proyecto, que ya tenemos."""
    found = scoped_qs(ctx, Communication).filter(pk=communication_id, project=project).first()
    if found is None:
        raise Http404
    if found.voided_at is not None:
        raise CorrespondenceRejected(["La comunicación está anulada: no pide nada."])
    return found


def create_deliverable(
    ctx: RequestContext,
    project: Project,
    data: DeliverableData,
    *,
    nonce: str = "",
    source_communication_id: UUID | None = None,
) -> Deliverable:
    """Spec 2, `create_deliverable` y `create_from_communication`. Con
    `source_communication_id` es un entregable pedido en esa comunicación (⚑D4)."""
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    errors = data_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    check_assignee_choice(ctx, project, data.assignee_id)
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
        source = (
            _source(ctx, project, source_communication_id)
            if source_communication_id is not None
            else None
        )
        (code,) = next_codes(ctx, project, 1)
        origin = DeliverableOrigin.REQUEST if source is not None else DeliverableOrigin.CONTRACT
        deliverable = scoped_qs(ctx, Deliverable).create(
            org_id=ctx.org_id,
            project=project,
            code=code,
            title=clean_text(data.title),
            description=clean_text(data.description),
            origin=str(origin),
            source_communication=source,
            direction=data.direction,
            counterpart_entity_id=data.counterpart_entity_id,
            expected_type_id=data.expected_type_id,
            contract_reference=clean_text(data.contract_reference),
            assignee=assignee,
            assigned_at=timezone.now() if assignee is not None else None,
            due_on=data.due_on,
            baseline_due_on=data.due_on,
            task_id=data.task_id,
            created_by_id=ctx.user_id,
        )
        extra: dict[str, Any] = (
            {"communication": str(source.pk), "filing_number": source.filing_number}
            if source is not None
            else {}
        )
        _record(
            ctx,
            AuditAction.DELIVERABLE_CREATED,
            deliverable,
            due=str(data.due_on),
            assignee=str(assignee.pk) if assignee is not None else None,
            **extra,
        )
    return deliverable


def request_proposal(
    ctx: RequestContext, project: Project, communication: Communication
) -> dict[str, Any]:
    """⚑D6: lo que se precarga al crear un entregable desde una comunicación. Lo que nos piden
    en una entrante lo entregamos nosotros, y al revés. La vista comprueba que quien crea pueda
    elegir ese responsable."""
    if communication.direction == INBOUND:
        direction, entity = OUTBOUND, communication.sender_entity_id
    else:
        direction = INBOUND
        entity = (
            scoped_qs(ctx, CommunicationRecipientEntity)
            .filter(communication=communication, is_primary=True)
            .values_list("entity_id", flat=True)
            .first()
        )
    assignee = effective_assignee_id(ctx, communication) or default_assignee_id(ctx, project)
    return {
        "title": communication.subject[:MAX_TITLE],
        "direction": direction,
        "counterpart": str(entity or ""),
        "due_on": communication.response_due_on,
        "assignee": str(assignee or ""),
    }


def update_deliverable(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    data: DeliverableEdit,
    *,
    shown: DeliverableEdit | None = None,
) -> Deliverable:
    """Spec 2 y ⚑D28: qué, contraparte, descripción, referencia, tipo y tarea. `shown`: lo que
    mostró el formulario; si ya no es lo actual, `EditConflict` y no se guarda nada (⚑D26)."""
    if not can_update_deliverable(ctx, project):
        raise PermissionDenied
    errors = text_errors(data.title, data.description, data.contract_reference)
    if data.counterpart_entity_id is None:
        errors.append("Elige la contraparte.")
    if errors:
        raise CorrespondenceRejected(errors)
    values = data.cleaned()
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if deliverable.voided_at is not None:
            raise CorrespondenceRejected(["Un entregable anulado no se edita."])
        current = edit_of(deliverable)
        if shown is not None:
            seen = shown.cleaned()
            moved = [
                EDIT_LABELS[f.name]
                for f in fields(current)
                if getattr(current, f.name) != getattr(seen, f.name)
            ]
            if moved:
                raise EditConflict(
                    [f"Mientras editabas, alguien cambió {', '.join(moved)}: revisa y guarda."]
                )
        check_references(
            ctx,
            project,
            entity_id=values.counterpart_entity_id,
            type_id=values.expected_type_id,
            task_id=values.task_id,
            keep=deliverable,
        )
        changed = [
            f.name for f in fields(values) if getattr(values, f.name) != getattr(current, f.name)
        ]
        if not changed:
            return deliverable
        for name in changed:
            setattr(deliverable, name, getattr(values, name))
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(update_fields=[*changed, *_touch(deliverable), "updated_by", "updated_at"])
        _record(ctx, AuditAction.DELIVERABLE_UPDATED, deliverable, changed=changed)
    return deliverable


def _may_reschedule(ctx: RequestContext, project: Project, deliverable: Deliverable) -> bool:
    return can_reschedule_deliverable(
        ctx, Assignable(project.org_id, project.pk, effective_assignee_id(ctx, deliverable))
    )


def reschedule(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    new_due_on: date,
    reason: str,
    *,
    shown_due: date,
) -> Deliverable:
    """Spec 2 y ⚑D11: cambia la fecha de un entregable abierto, con motivo. La fecha inicial no
    cambia: el corrimiento es la diferencia. Lo hace el Gestor de la obra o el responsable
    efectivo del entregable si es Colaborador en esa obra (decisión del usuario del 2026-12-26,
    `can_reschedule_deliverable`)."""
    found = scoped_qs(ctx, Deliverable).filter(pk=deliverable_id, project=project).first()
    if found is None:
        raise Http404
    if not _may_reschedule(ctx, project, found):
        raise PermissionDenied
    text = clean_reason(reason, "de la reprogramación")
    today = timezone.localdate()
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        # El responsable pudo cambiar entre la lectura y el bloqueo.
        if not _may_reschedule(ctx, project, deliverable):
            raise PermissionDenied
        if current_state(ctx, deliverable, today) not in OPEN_STATES:
            raise CorrespondenceRejected(["Solo se reprograma un entregable pendiente o vencido."])
        before = deliverable.due_on
        if shown_due != before:
            raise EditConflict(
                [f"La fecha cambió mientras tanto: ahora es el {before:%d/%m/%Y}. Revísala."]
            )
        if new_due_on == before:
            raise CorrespondenceRejected([f"El entregable ya vence el {before:%d/%m/%Y}."])
        if new_due_on < today:
            raise CorrespondenceRejected(["La nueva fecha no puede ser anterior a hoy."])
        limit = latest_due(deliverable.baseline_due_on)
        if new_due_on > limit:
            raise CorrespondenceRejected(
                [
                    f"La nueva fecha no puede pasar del {limit:%d/%m/%Y}, 10 años después de la "
                    "fecha inicial: revisa el año."
                ]
            )
        deliverable.due_on = new_due_on
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(update_fields=["due_on", *_touch(deliverable), "updated_by", "updated_at"])
        _record(
            ctx,
            AuditAction.DELIVERABLE_RESCHEDULED,
            deliverable,
            before=before.isoformat(),
            after=new_due_on.isoformat(),
            reason=text,
        )
    return deliverable


def apply_deliverable_assignment(
    ctx: RequestContext, project: Project, deliverable: Deliverable, user_id: UUID | None
) -> bool:
    """Las reglas de C4a (`assignees.may_assign`) con el entregable ya bloqueado. Sin cambio no
    hace nada (`False`)."""
    if deliverable.assignee_id == user_id:
        return False
    if deliverable.voided_at is not None:
        raise CorrespondenceRejected(["Un entregable anulado no se asigna."])
    if not may_assign(ctx, project, effective_assignee_id(ctx, deliverable), user_id):
        raise PermissionDenied
    user = check_assignee(ctx, project, user_id)
    before = deliverable.assignee
    deliverable.assignee = user
    deliverable.assigned_at = timezone.now() if user is not None else None
    deliverable.updated_by_id = ctx.user_id
    deliverable.save(update_fields=["assignee", "assigned_at", "updated_by", "updated_at"])
    _record(
        ctx,
        AuditAction.DELIVERABLE_ASSIGNED,
        deliverable,
        **{
            "from": str(before.pk) if before is not None else None,
            "from_name": str(before) if before is not None else None,
            "to": str(user.pk) if user is not None else None,
            "to_name": str(user) if user is not None else None,
        },
    )
    return True


def _may_touch(ctx: RequestContext, project: Project) -> None:
    """Quien no puede ni tomar uno libre no cambia ningún responsable (como C4a)."""
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, None)):
        raise PermissionDenied


def assign_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID, user_id: UUID | None
) -> Deliverable:
    """Asignar, reasignar o quitar el responsable (`None`): el Gestor, a cualquiera."""
    _may_touch(ctx, project)
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        apply_deliverable_assignment(ctx, project, deliverable, user_id)
    return deliverable


def _take_or_release(
    ctx: RequestContext, project: Project, deliverable_id: UUID, *, taking: bool
) -> Deliverable:
    _may_touch(ctx, project)
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        effective = effective_assignee_id(ctx, deliverable)
        if effective is not None and effective != ctx.user_id:
            name = deliverable.assignee
            raise CorrespondenceRejected(
                [f"Ya lo tomó {name}." if taking else f"Ahora lo tiene {name}: no se soltó."]
            )
        if effective is None and not taking:
            raise CorrespondenceRejected(["Ya estaba sin responsable."])
        apply_deliverable_assignment(ctx, project, deliverable, ctx.user_id if taking else None)
    return deliverable


def take_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    """«Tomarlo»: solo si no tiene responsable o ya es de quien lo toma (como C4a)."""
    return _take_or_release(ctx, project, deliverable_id, taking=True)


def release_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    """«Soltarlo»: solo el propio."""
    return _take_or_release(ctx, project, deliverable_id, taking=False)


def waive_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID, reason: str
) -> Deliverable:
    """Cerrar sin entrega (spec 2): el Gestor, un entregable pendiente o vencido (⚑D10)."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "del cierre")
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if current_state(ctx, deliverable, timezone.localdate()) not in OPEN_STATES:
            raise CorrespondenceRejected(
                ["Solo se cierra sin entrega un entregable pendiente o vencido."]
            )
        deliverable.waived_at = timezone.now()
        deliverable.waived_by_id = ctx.user_id
        deliverable.waived_reason = text
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(
            update_fields=["waived_at", "waived_by", "waived_reason", "updated_by", "updated_at"]
        )
        _record(ctx, AuditAction.DELIVERABLE_WAIVED, deliverable, reason=text)
    return deliverable


def void_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID, reason: str
) -> Deliverable:
    """Anular (spec 2): el Gestor. El código queda ocupado; no cuenta en "Mis pendientes"."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la anulación")
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if deliverable.voided_at is not None:
            raise CorrespondenceRejected(["El entregable ya está anulado."])
        if deliverable.waived_at is not None:
            # El CHECK `deliverable_waived_or_voided` daría un 500.
            raise CorrespondenceRejected(["Un entregable cerrado sin entrega no se anula."])
        deliverable.voided_at = timezone.now()
        deliverable.voided_by_id = ctx.user_id
        deliverable.void_reason = text
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(
            update_fields=["voided_at", "voided_by", "void_reason", "updated_by", "updated_at"]
        )
        _record(ctx, AuditAction.DELIVERABLE_VOIDED, deliverable, reason=text)
    return deliverable


def submission_errors(deliverable: Deliverable, communication: Communication) -> list[str]:
    """Spec 1.2: la misma obra, sin anular, y en el sentido que lo cumple: una saliente cumple
    lo que entregamos y una entrante, lo que nos entregan. No a uno cerrado ni anulado (⚑D10)."""
    if communication.project_id != deliverable.project_id:
        return ["La entrega debe ser una comunicación de la misma obra."]
    if communication.voided_at is not None:
        return ["Una comunicación anulada no cumple ningún entregable."]
    if deliverable.voided_at is not None or deliverable.waived_at is not None:
        return ["Un entregable anulado o cerrado sin entrega no recibe entregas."]
    if communication.direction != deliverable.direction:
        return [
            "Lo que entregamos se cumple con una saliente y lo que nos entregan, con una entrante."
        ]
    return []


def link_submission(
    ctx: RequestContext, project: Project, deliverable_id: UUID, filing_number: str
) -> DeliverableSubmission:
    """Liga, por su radicado, la comunicación que cumple el entregable (spec 1.2, ⚑D7). Un
    entregable ya entregado puede recibir otra (la completa tras una parcial)."""
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    wanted = filing_number.strip().upper()
    if not wanted:
        raise CorrespondenceRejected(["Escribe el radicado de la entrega."])
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        found = (
            scoped_qs(ctx, Communication)
            .filter(project=project, filing_number=wanted)
            .values_list("pk", flat=True)
            .first()
        )
        if found is None:
            raise CorrespondenceRejected(
                [f"No hay en la obra una comunicación con radicado {wanted}."]
            )
        communication = locked_communication(ctx, project, found)
        errors = submission_errors(deliverable, communication)
        if errors:
            raise CorrespondenceRejected(errors)
        links = scoped_qs(ctx, DeliverableSubmission)
        if links.filter(deliverable=deliverable, communication=communication).exists():
            raise CorrespondenceRejected([f"{wanted} ya está ligada a {deliverable.code}."])
        link = links.create(
            org_id=ctx.org_id,
            deliverable=deliverable,
            communication=communication,
            linked_by_id=ctx.user_id,
        )
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(update_fields=[*_touch(deliverable), "updated_by", "updated_at"])
        _record(
            ctx,
            AuditAction.DELIVERABLE_SUBMITTED,
            deliverable,
            communication=str(communication.pk),
            filing_number=communication.filing_number,
        )
    return link


def unlink_submission(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    submission_id: UUID,
    reason: str,
) -> Deliverable:
    """Quita una entrega equivocada: el Gestor, con motivo (spec 1.2). Si era la única, el
    entregable vuelve a pendiente o vencido. La entrega tiene que ser del entregable de la URL
    (revisión de C4b, M3): si no, 404."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "para desligar la entrega")
    with transaction.atomic():
        lock_project(ctx, project)
        link = (
            scoped_qs(ctx, DeliverableSubmission)
            .select_related("communication")
            .filter(pk=submission_id, deliverable_id=deliverable_id, deliverable__project=project)
            .first()
        )
        if link is None:
            raise Http404
        deliverable = locked_deliverable(ctx, project, link.deliverable_id)
        locked_communication(ctx, project, link.communication_id)
        scoped_qs(ctx, DeliverableSubmission).filter(pk=link.pk).delete()
        _record(
            ctx,
            AuditAction.DELIVERABLE_UNLINKED,
            deliverable,
            communication=str(link.communication_id),
            filing_number=link.communication.filing_number,
            reason=text,
        )
    return deliverable
