"""La transacción del push: lock → idempotencia → CAS → log (ADR-003, doc 08 §4.2).

**El orden exacto, y por qué es ese** (doc 08 §4.2, diagrama de secuencia;
ingesta por grupos de ADR-0041):

```
  parse_op + answers contra su plantilla        ← 0. solo trabajo puro, sin lock
  SELECT ... FROM form_template_version          ←    (versiones inmutables, ADR-012)
BEGIN
  SELECT pg_advisory_xact_lock(org_id)          ← 1. antes de tocar nada mutable
  SELECT ... FROM sync_op_log WHERE op_uuid IN  ← 2. idempotencia, ya bajo el lock
  SELECT ... referencias del lote               ← 3. tareas, asignaciones, validados…
  SELECT MAX(change_seq) ...                    ← 4. de dónde sigue el cursor
  por grupo de altas consecutivas:              ← 5. cero queries de permisos
      INSERT ... SELECT FROM unnest(…)          ←    una sentencia, change_seq por fila
        ON CONFLICT DO NOTHING RETURNING id, ...
  por update / delete / adjunto:
      UPDATE ... WHERE version = base_version   ←    una sentencia, con change_seq dentro
  INSERT INTO sync_op_log ...                   ← 6. el resultado de cada operación
COMMIT                                          ← 7. suelta el lock
```

Los tres puntos donde el orden **no** es intercambiable:

1. **El lock va primero y cubre el lote entero.** Si se tomara por operación,
   entre una y la siguiente se colaría otra transacción de la misma
   organización y el orden de asignación de `change_seq` dejaría de coincidir
   con el orden de `COMMIT` (doc 08 §4.4: la fila perdida para siempre).

2. **La comprobación de idempotencia va *después* de tomar el lock, no antes.**
   Es lo que cierra la carrera "misma `op_uuid` dos veces a la vez". Sin el
   lock habría una ventana entre "no está en `sync_op_log`" y "la escribo" en
   la que las dos requests leerían "no está" y aplicarían las dos. Con el lock
   tomado antes de la lectura, la segunda request **no llega a leer** hasta
   que la primera ha commiteado; entonces lee (`READ COMMITTED` toma snapshot
   nuevo por sentencia), encuentra la fila y devuelve el resultado guardado.
   El lock no es solo del `change_seq`: es el mecanismo **único** de invariante
   de concurrencia del push (RD-14, corrige H-13). No hay un segundo candado,
   ni un `SELECT FOR UPDATE`, ni una constraint que haga de red.

3. **`change_seq` se asigna dentro del lock y se escribe en la misma sentencia
   que aplica el cambio.** Ver `changeseq.py` para el argumento completo. En
   un grupo de altas cada fila lleva su propio número, en el orden de las
   operaciones.

**Qué puede ir antes del lock, y qué no** (ADR-0041). Solo lo que no puede
cambiar entre la lectura y el `COMMIT`: parsear el lote, leer las versiones de
plantilla que nombra (inmutables una vez publicadas, FK `PROTECT`) y validar
`answers` contra ellas. Todo lo demás se lee bajo el lock: el log de
idempotencia, los registros validados (`select_for_update`, ADR-0038), las
tareas (el importador de cronograma las cambia sin el lock de organización),
las asignaciones, los dispositivos, los registros vivos de los adjuntos y el
`change_seq`.

**Grupos de altas** (ADR-0041). Las altas de `record` consecutivas se escriben
en un solo `INSERT` multi-fila (`_BatchWriter`), que es donde se iba el tiempo
dentro del lock: una ida y vuelta por alta. La semántica por operación no
cambia: el grupo se vacía antes de cualquier otra operación (un update del
mismo `id` ve el alta), un `id` repetido va solo tras vaciar el grupo, y el
`RETURNING id` dice qué filas entraron; las que no, se leen en una consulta y
se contestan `conflict` o `not_found`. Un error de la base de datos tumba el
lote entero, igual que antes: el aislamiento por operación nunca vino de la
base de datos sino de validar antes de escribir (`payloads.py`, `_References`,
`_AnswersGate`).


**Autorización: resuelta antes del bucle, cero queries dentro** (RD-07 /
H-07 / ADR-013). El bucle no llama a ninguna `can_*`: para `record`, la
política depende solo del `org_id` del recurso, y el `org_id` de toda fila que
este endpoint escribe es `ctx.org_id` por construcción (el contrato no admite
`org_id` en `RecordPayload`; lo pone el servidor en `sql.build_insert`). Siendo
el mismo predicado para las 500 operaciones, evaluarlo 500 veces sería ruido:
se evalúa **una** vez, arriba, con `check_write_record`. Si una entidad futura
tuviera una política que dependiera de la fila, la llamada baja al bucle y
sigue costando cero queries — que es la garantía que RD-07 pide y la que mide
`tests/test_query_budget.py`.

**Qué se añadió después** (y dónde vive lo que no está aquí): la validación de
`answers` contra la definición de su `template_version` la incorporó el Paso 20
—`_AnswersGate`, más abajo; las reglas viven en `suno.forms`—; el pull y
su cursor son el Paso 9; los adjuntos, el Paso 10.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.db import connection, transaction
from django.db.models import OuterRef, Subquery
from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import (
    Assignment,
    BudgetItem,
    BudgetItemVersion,
    BudgetRowKind,
    BudgetVersionStatus,
    Device,
    FormTemplateVersion,
    LocationNode,
    QuantityPlan,
    Record,
    RecordAttachment,
    SyncOpLog,
    Task,
)
from suno.core.policies import (
    CODE_FORBIDDEN,
    PolicyDenied,
    can_modify_record,
    check_write_record,
)
from suno.core.scoping import scoped_qs
from suno.forms.answers import validate_answers, violation_details
from suno.forms.definition import (
    FormDefinition,
    TemplateDefinitionError,
    has_declared_schema,
    validate_definition,
)
from suno.projects.access import covers, responsible_outlines
from suno.projects.field_progress import approved
from suno.sync import sql
from suno.sync.changeseq import ChangeSeqAllocator, acquire_org_lock
from suno.sync.payloads import (
    CODE_NOT_FOUND,
    CODE_VALIDATION_ERROR,
    AttachmentWrite,
    RecordWrite,
    Rejection,
    parse_op,
)
from suno.sync.records import record_attachment_row, record_row
from suno.sync.schemas import RawSyncOp

__all__ = ["apply_push"]

logger = logging.getLogger(__name__)

#: `code` del contrato para un resultado `conflict` ("Presente en `rejected`
#: (y en `conflict` con `code: conflict`)").
CODE_CONFLICT = "conflict"

STATUS_APPLIED = "applied"
STATUS_CONFLICT = "conflict"
STATUS_REJECTED = "rejected"


@dataclass(slots=True)
class _OrgResource:
    """Recurso mínimo que una política necesita: a qué organización pertenece.

    Cumple el `Protocol` `OrgScopedResource` de `core/policies.py`. Existe para
    poder preguntar "¿puede este actor escribir registros *de esta organización*?"
    sin fabricar una instancia de `Record` a medio construir.

    No es `frozen`: un `Protocol` con un atributo declarado (`org_id: UUID`)
    exige que sea asignable, y una dataclass congelada no lo es. Es una
    instancia de un solo uso, local a una llamada, así que la inmutabilidad
    aquí no compra nada.
    """

    org_id: uuid.UUID


@dataclass(slots=True)
class _AuthoredRecord:
    """Lo que `can_modify_record` necesita de un registro existente, ya leído."""

    org_id: uuid.UUID
    created_by_id: uuid.UUID


class DeviceMismatch(PolicyDenied):
    """403: el `device_id` del lote no es el del token que lo envía.

    ADR-008 ata la outbox y el refresh token al dispositivo, y
    `refresh_session` ya rechaza un refresh presentado desde otro `device_id`.
    Aceptar aquí un lote que dice venir de otro dispositivo permitiría
    atribuir trabajo de campo a un teléfono que nunca lo capturó, y dejaría en
    `sync_op_log` —que es traza de auditoría— un `device_id` falso. Es un
    problema de identidad, no de formato: por eso `403` y no `422`.
    """

    def __init__(self) -> None:
        super().__init__(403, "forbidden", "The batch device_id does not match the caller.")


def _rejected_result(op: RawSyncOp, rejection: Rejection) -> dict[str, Any]:
    return {
        "op_uuid": str(op.op_uuid),
        "entity": op.entity,
        "entity_id": None if rejection.entity_id is None else str(rejection.entity_id),
        "status": STATUS_REJECTED,
        "server_version": None,
        "server_row": None,
        "error": {
            "code": rejection.code,
            "message": rejection.message,
            "details": rejection.details,
        },
    }


def _applied_result(op: RawSyncOp, entity_id: uuid.UUID, version: int) -> dict[str, Any]:
    return {
        "op_uuid": str(op.op_uuid),
        "entity": op.entity,
        "entity_id": str(entity_id),
        "status": STATUS_APPLIED,
        "server_version": version,
        "server_row": None,
        "error": None,
    }


def _conflict_result(op: RawSyncOp, row: Record | RecordAttachment) -> dict[str, Any]:
    """Conflicto **con la fila autoritativa completa** adjunta (contrato).

    Sin `server_row` el cliente tendría que re-descargar el proyecto entero
    para reconciliar, que es exactamente el comportamiento de QFieldCloud que
    ADR-003 rechaza.
    """
    record = record_row(row) if isinstance(row, Record) else record_attachment_row(row)
    return {
        "op_uuid": str(op.op_uuid),
        "entity": op.entity,
        "entity_id": str(row.pk),
        "status": STATUS_CONFLICT,
        "server_version": row.version,
        "server_row": record,
        "error": {
            "code": CODE_CONFLICT,
            "message": "The row changed on the server since base_version.",
            "details": {"field": "base_version", "reason": "stale"},
        },
    }


def _saved_results(ctx: RequestContext, op_uuids: list[uuid.UUID]) -> dict[str, dict[str, Any]]:
    """Resultados ya registrados, en **una** query para todo el lote.

    Una consulta por operación sería el N+1 que este paso existe para no
    tener. Va por `scoped_qs`: el log de otra organización no es visible, así
    que una `op_uuid` ajena no puede devolver el resultado de nadie más.
    """
    if not op_uuids:
        return {}
    rows = scoped_qs(ctx, SyncOpLog).filter(op_uuid__in=op_uuids).values_list("op_uuid", "result")
    return {str(op_uuid): result for op_uuid, result in rows}


def _existing_ids(ctx: RequestContext, model: Any, ids: set[uuid.UUID]) -> set[uuid.UUID]:
    if not ids:
        return set()
    return set(scoped_qs(ctx, model).filter(pk__in=ids).values_list("pk", flat=True))


@dataclass(frozen=True, slots=True)
class _TaskRef:
    """Lo que el push necesita saber de una tarea referenciada (costos, etapa 1)."""

    retired: bool
    is_summary: bool
    #: Quien envía el lote es responsable efectivo (directo o por la rama).
    covered: bool
    project_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class _References:
    """Qué referencias del lote existen **en esta organización**.

    Se resuelven en bloque, antes del bucle: cuatro queries como mucho, sean 1
    o 500 operaciones. No es una optimización, es corrección en dos frentes:

    - **RD-11**: las FK del esquema son globales, así que sin esta
      comprobación una organización podría crear un registro apuntando a la
      `form_template_version` de otra. `scoped_qs` hace que una referencia
      ajena sencillamente no exista.
    - **Nunca un 500**: una FK inexistente reventaría el `INSERT` con
      `IntegrityError` y, dentro de una transacción, dejaría el resto del lote
      inservible. Comprobado antes, es un `rejected` con detalle.

    `template_versions` es un **mapa** `id → definition` y no un conjunto
    (Paso 20): la misma query que comprueba que la versión de plantilla existe
    trae su definición, que es lo que hace falta para validar `answers`. Una
    segunda query para lo mismo sería el N+1 que este archivo evita.
    `record_template_versions` cubre el caso del `update` que cambia `answers`
    **sin** repetir `template_version_id` en el payload: se resuelve de la fila
    existente, también en bloque.
    """

    template_versions: dict[uuid.UUID, Any]
    assignments: set[uuid.UUID]
    devices: set[uuid.UUID]
    record_template_versions: dict[uuid.UUID, uuid.UUID]
    tasks: dict[uuid.UUID, _TaskRef]
    #: `record_id → (task_id, progress_pct, quantities, version)` de los registros validados
    #: que el lote cambia de tarea, % o cantidades, o borra (ver `_validated_progress`).
    validated: dict[uuid.UUID, tuple[uuid.UUID | None, Decimal | None, list[Any], int]]
    #: Costos, pieza 4: ítem → (proyecto de su presupuesto, si es un capítulo).
    items: dict[uuid.UUID, tuple[uuid.UUID, bool]]
    #: Nodo de ubicación → su proyecto.
    nodes: dict[uuid.UUID, uuid.UUID]
    #: Pares (tarea, ítem) que están en la matriz.
    planned: set[tuple[uuid.UUID, uuid.UUID]]

    def missing(self, fields: dict[str, Any]) -> str | None:
        """Nombre del primer campo con una referencia inexistente, o `None`."""
        for field, known in (
            ("template_version_id", self.template_versions),
            ("assignment_id", self.assignments),
            ("device_id", self.devices),
            ("task_id", self.tasks),
        ):
            value = fields.get(field)
            if value is not None and value not in known:
                return field
        return None

    def task_rejection(self, parsed: RecordWrite) -> Rejection | None:
        """La tarea existe (lo comprobó `missing`); ¿se le puede reportar avance?

        Solo cuando se **pone** una tarea: desvincular (`null`) no exige ser
        responsable, basta con poder modificar el registro (ya comprobado).
        """
        task_id = parsed.fields.get("task_id")
        if task_id is None:
            return None
        ref = self.tasks[task_id]
        if ref.retired:
            return Rejection(
                code=CODE_VALIDATION_ERROR,
                message="The task was retired from the schedule.",
                details={"field": "task_id", "reason": "task_retired"},
                entity_id=parsed.entity_id,
            )
        if ref.is_summary:
            return Rejection(
                code=CODE_VALIDATION_ERROR,
                message="Progress is reported on detail tasks, not on summaries.",
                details={"field": "task_id", "reason": "task_is_summary"},
                entity_id=parsed.entity_id,
            )
        if not ref.covered:
            return Rejection(
                code=CODE_FORBIDDEN,
                message="Only a responsible of the task can report its progress.",
                details={"field": "task_id", "reason": "not_responsible"},
                entity_id=parsed.entity_id,
            )
        return None

    def quantities_rejection(self, parsed: RecordWrite) -> Rejection | None:
        """Solo los errores estructurales: cada cantidad nombra un ítem que mide en un
        presupuesto del proyecto de la tarea, y una ubicación de ese proyecto.
        `payloads` ya garantizó que hay tarea si hay cantidades, y `missing` que la
        tarea existe.

        Lo demás se acepta y se resalta en la revisión (`RecordAdmin.quantities_pretty`):
        entre la captura sin conexión y la sincronización la oficina pudo quitar el ítem
        del plan o mover la tarea, y lo registrado nunca se pierde. La nota de un ítem
        no planeado o de un ajuste negativo la exige la app al capturar (pieza 4b)."""
        rows = parsed.fields.get("quantities") or []
        task_id = parsed.fields.get("task_id")
        if not rows or task_id is None:
            return None
        ref = self.tasks[task_id]

        def reject(message: str, reason: str) -> Rejection:
            return Rejection(
                code=CODE_VALIDATION_ERROR,
                message=message,
                details={"field": "quantities", "reason": reason},
                entity_id=parsed.entity_id,
            )

        for row in rows:
            item_id = uuid.UUID(row["item_id"])
            planned = (task_id, item_id) in self.planned
            project_id, chapter = self.items.get(item_id, (None, False))
            # Un capítulo no recibe cantidades, salvo si está en el plan de la tarea: era un
            # ítem cuando se le ofreció al campo y una reimportación lo volvió capítulo. Lo
            # registrado sin conexión se acepta y se resalta; nunca se pierde.
            if project_id != ref.project_id or (chapter and not planned):
                return reject(
                    "The item is not a measurable item of a budget of the task's project.",
                    "item_not_in_project",
                )
            # Un nodo retirado, o fuera de la ubicación actual de la tarea (la movieron o se
            # la quitaron después de la captura), se acepta a propósito: "se acepta y se
            # resalta; nunca se pierde".
            if row["location_id"] is not None:
                if self.nodes.get(uuid.UUID(row["location_id"])) != ref.project_id:
                    return reject(
                        "The location is not a location of the task's project.",
                        "location_outside_task",
                    )
        return None

    def validated_rejection(self, parsed: RecordWrite) -> Rejection | None:
        """Un registro validado no cambia su tarea, su % ni sus cantidades sin una
        nueva revisión, y no se borra.

        Una operación con `base_version` distinto al guardado no se rechaza aquí:
        la deja pasar para que el CAS conteste `conflict` con la fila del servidor.
        """
        current = self.validated.get(parsed.entity_id)
        if current is None or parsed.op_type == "create":
            return None
        task_id, pct, quantities, version = current
        if parsed.base_version != version:
            return None
        if parsed.op_type == "delete":
            return Rejection(
                code=CODE_VALIDATION_ERROR,
                message="The record was validated: it cannot be deleted.",
                details={"field": "id", "reason": "record_validated"},
                entity_id=parsed.entity_id,
            )
        # `quantities` ya viene en la forma guardada (`payloads.stored_quantities`).
        for field, stored in (
            ("task_id", task_id),
            ("progress_pct", pct),
            ("quantities", quantities),
        ):
            if field in parsed.fields and parsed.fields[field] != stored:
                return Rejection(
                    code=CODE_VALIDATION_ERROR,
                    message=(
                        "The record was validated: its task, progress and quantities cannot change."
                    ),
                    details={"field": field, "reason": "record_validated"},
                    entity_id=parsed.entity_id,
                )
        return None


def _validated_progress(
    ctx: RequestContext, writes: list[RecordWrite]
) -> dict[uuid.UUID, tuple[uuid.UUID | None, Decimal | None, list[Any], int]]:
    """Registros validados que el lote podría cambiar de tarea, % o cantidades, o borrar.

    Una query para todo el lote, y ninguna si ninguna operación lo intenta.
    Las filas se **bloquean** (`select_for_update`, dentro de la transacción del
    push): una revisión creada a la vez (el Admin usa `select_for_update` sobre
    el registro al revisar) no puede colarse entre esta comprobación y el
    `UPDATE`. Devuelve también `version` para que una operación obsoleta acabe
    en `conflict` y no en un rechazo.
    """
    ids = {
        w.entity_id
        for w in writes
        if w.op_type == "delete"
        or (
            w.op_type == "update"
            and ("task_id" in w.fields or "progress_pct" in w.fields or "quantities" in w.fields)
        )
    }
    if not ids:
        return {}
    rows = (
        approved(scoped_qs(ctx, Record).filter(pk__in=ids))
        .select_for_update()
        .values_list("pk", "task_id", "progress_pct", "quantities", "version")
    )
    return {
        pk: (task_id, pct, quantities, version) for pk, task_id, pct, quantities, version in rows
    }


def _record_template_versions(
    ctx: RequestContext, writes: list[RecordWrite]
) -> dict[uuid.UUID, uuid.UUID]:
    """`record_id → template_version_id` de los `update` que reescriben `answers`.

    Solo para las operaciones que cambian `answers` sin decir contra qué
    plantilla: sin este dato no habría con qué validarlas, y dejarlas pasar
    sería un agujero por el que el cliente podría escribir cualquier cosa en
    `answers` con solo omitir un campo (RD-03: el cliente no es la autoridad).

    Una query para todo el lote, y **cero** si ningún `update` toca `answers`
    (el caso de un lote de altas, que es el que mide `test_query_budget.py`).
    """
    ids = {
        write.entity_id
        for write in writes
        if write.op_type == "update"
        and "answers" in write.fields
        and write.fields.get("template_version_id") is None
    }
    if not ids:
        return {}
    rows = scoped_qs(ctx, Record).filter(pk__in=ids).values_list("pk", "template_version_id")
    return dict(rows)


def _task_refs(ctx: RequestContext, writes: list[RecordWrite]) -> dict[uuid.UUID, _TaskRef]:
    """Tareas que el lote vincula: dos queries para todo el lote, cero si ninguna."""
    ids = {w.fields["task_id"] for w in writes if w.fields.get("task_id") is not None}
    if not ids:
        return {}
    rows = list(
        scoped_qs(ctx, Task)
        .filter(pk__in=ids)
        .values_list("pk", "project_id", "outline_number", "retired_in_id", "is_summary")
    )
    outlines = responsible_outlines(
        ctx, user_id=ctx.user_id, project_ids={project_id for _, project_id, *_ in rows}
    )
    return {
        pk: _TaskRef(
            retired=retired_in is not None,
            is_summary=is_summary,
            covered=covers(outlines.get(project_id, ()), outline),
            project_id=project_id,
        )
        for pk, project_id, outline, retired_in, is_summary in rows
    }


def _quantity_refs(
    ctx: RequestContext, writes: list[RecordWrite]
) -> tuple[
    dict[uuid.UUID, tuple[uuid.UUID, bool]],
    dict[uuid.UUID, uuid.UUID],
    set[tuple[uuid.UUID, uuid.UUID]],
]:
    """Ítems, nodos y pares del plan que nombran las cantidades del lote (costos,
    pieza 4). Tres queries como mucho para todo el lote; ninguna sin cantidades."""
    wanted = [(w.fields.get("task_id"), w.fields.get("quantities") or []) for w in writes]
    item_ids = {uuid.UUID(row["item_id"]) for _, rows in wanted for row in rows}
    if not item_ids:
        return {}, {}, set()
    # El tipo del ítem en la última versión aplicada que lo contiene (la vigente si sigue
    # en ella): un capítulo solo recibe cantidades si está en el plan de la tarea (ver
    # `quantities_rejection`). Subconsulta: la misma query de antes.
    kind = Subquery(
        scoped_qs(ctx, BudgetItemVersion)
        .filter(item=OuterRef("pk"), version__status=BudgetVersionStatus.APPLIED)
        .order_by("-version__number")
        .values("kind")[:1]
    )
    items = {
        pk: (project_id, item_kind == BudgetRowKind.CHAPTER)
        for pk, project_id, item_kind in scoped_qs(ctx, BudgetItem)
        .filter(pk__in=item_ids)
        .annotate(current_kind=kind)
        .values_list("pk", "budget__project_id", "current_kind")
    }
    node_ids = {
        uuid.UUID(row["location_id"])
        for _, rows in wanted
        for row in rows
        if row["location_id"] is not None
    }
    nodes: dict[uuid.UUID, uuid.UUID] = {}
    if node_ids:
        nodes = dict(
            scoped_qs(ctx, LocationNode).filter(pk__in=node_ids).values_list("pk", "project_id")
        )
    task_ids = {task_id for task_id, rows in wanted if task_id is not None and rows}
    planned = set(
        scoped_qs(ctx, QuantityPlan)
        .filter(task_id__in=task_ids, item_id__in=item_ids)
        .values_list("task_id", "item_id")
    )
    return items, nodes, planned


def _template_definitions(ctx: RequestContext, ids: set[uuid.UUID]) -> dict[uuid.UUID, Any]:
    """`id → definition` de las versiones de plantilla **de esta organización**.

    Se puede leer antes del lock (ADR-0041): una versión publicada es inmutable
    (ADR-012: `forms.services.publish_version` crea siempre una versión nueva y
    `FormTemplateVersion.clean()` rechaza editar una publicada desde el Admin) y
    su FK es `PROTECT`, así que lo que
    se lee no cambia entre esta consulta y el `COMMIT`. Una versión que no
    aparece aquí se vuelve a buscar bajo el lock (`_resolve_references`).
    """
    if not ids:
        return {}
    return dict(
        scoped_qs(ctx, FormTemplateVersion).filter(pk__in=ids).values_list("pk", "definition")
    )


def _template_version_ids(writes: list[RecordWrite]) -> set[uuid.UUID]:
    return {
        value for write in writes if (value := write.fields.get("template_version_id")) is not None
    }


def _resolve_references(
    ctx: RequestContext,
    writes: list[RecordWrite],
    known_definitions: dict[uuid.UUID, Any],
) -> _References:
    """Referencias del lote, **bajo el lock**. `known_definitions` llega leído de
    antes del lock; aquí solo se consultan las versiones que no estaban en él."""
    wanted: dict[str, set[uuid.UUID]] = {
        "template_version_id": set(),
        "assignment_id": set(),
        "device_id": set(),
    }
    for write in writes:
        for field, bucket in wanted.items():
            value = write.fields.get(field)
            if value is not None:
                bucket.add(value)

    record_template_versions = _record_template_versions(ctx, writes)
    known = wanted["template_version_id"] | set(record_template_versions.values())
    definitions = {pk: known_definitions[pk] for pk in known if pk in known_definitions}
    definitions.update(_template_definitions(ctx, known - definitions.keys()))

    items, nodes, planned = _quantity_refs(ctx, writes)
    return _References(
        template_versions=definitions,
        assignments=_existing_ids(ctx, Assignment, wanted["assignment_id"]),
        devices=_existing_ids(ctx, Device, wanted["device_id"]),
        record_template_versions=record_template_versions,
        tasks=_task_refs(ctx, writes),
        validated=_validated_progress(ctx, writes),
        items=items,
        nodes=nodes,
        planned=planned,
    )


class _BrokenTemplate:
    """Centinela: la definición guardada no cumple el meta-schema.

    Hace falta un centinela propio porque `None` ya significa otra cosa
    ("esta versión no declara esquema", ver `has_declared_schema`), y las dos
    situaciones se resuelven de forma opuesta: sin esquema se acepta, rota se
    rechaza.
    """


_BROKEN = _BrokenTemplate()


class _AnswersGate:
    """Valida `answers` contra la definición de su versión de plantilla (Paso 20).

    **El servidor es la autoridad** (RD-03/ADR-012): el cliente valida en el
    dispositivo para dar UX inmediata, pero la escritura solo ocurre si esta
    puerta la deja pasar.

    Compila cada definición **una vez por lote** y la cachea: un lote de 500
    registros de la misma plantilla compila una plantilla, no quinientas. Cero
    queries — las definiciones llegan ya resueltas en `_References`, como el
    resto de referencias (RD-07).

    **Retrocompatibilidad histórica**: se valida contra la definición de la
    versión que la operación referencia, nunca contra "la última". Publicar una
    versión nueva no puede por tanto invalidar un registro antiguo ni obliga a
    migrar nada (ADR-012, estrategia de rollback del Paso 20).
    """

    __slots__ = ("_compiled", "_raw")

    def __init__(self, definitions: dict[uuid.UUID, Any]) -> None:
        self._raw = dict(definitions)
        self._compiled: dict[uuid.UUID, FormDefinition | None | _BrokenTemplate] = {}

    def add_definitions(self, definitions: dict[uuid.UUID, Any]) -> None:
        """Suma las definiciones leídas bajo el lock a las leídas antes."""
        for pk, definition in definitions.items():
            self._raw.setdefault(pk, definition)

    def can_check_early(self, parsed: RecordWrite) -> bool:
        """¿Se puede validar `answers` antes del lock? (ADR-0041)

        Solo si la operación nombra su versión de plantilla y esa versión ya se
        leyó: una versión publicada es inmutable (ADR-012), así que el
        veredicto no cambia hasta el `COMMIT`. El `update` que omite la
        plantilla depende de la fila actual y se valida bajo el lock.
        """
        if "answers" not in parsed.fields:
            return False
        template_version_id = parsed.fields.get("template_version_id")
        return template_version_id is not None and template_version_id in self._raw

    def _template(self, template_version_id: uuid.UUID) -> FormDefinition | None | _BrokenTemplate:
        if template_version_id not in self._compiled:
            raw = self._raw.get(template_version_id)
            compiled: FormDefinition | None | _BrokenTemplate
            if not has_declared_schema(raw):
                compiled = None
            else:
                try:
                    compiled = validate_definition(raw)
                except TemplateDefinitionError:
                    # Defecto del **servidor** (una definición que se publicó
                    # sin pasar por el meta-schema), no del cliente: se registra
                    # con traza. Se rechaza la operación en vez de aceptarla sin
                    # validar — "no puedo comprobarlo" nunca puede significar
                    # "adelante" en la puerta que hace de autoridad.
                    logger.exception(
                        "form_template_version %s tiene una definición que no cumple "
                        "el meta-schema; las respuestas contra ella se rechazan.",
                        template_version_id,
                    )
                    compiled = _BROKEN
            self._compiled[template_version_id] = compiled
        return self._compiled[template_version_id]

    def check(self, parsed: RecordWrite, references: _References) -> Rejection | None:
        """`None` si `answers` es aceptable; el `Rejection` del contrato si no."""
        if "answers" not in parsed.fields:
            return None
        template_version_id = parsed.fields.get("template_version_id")
        if template_version_id is None:
            # `update` que reescribe `answers` sin repetir la plantilla: es la
            # de la fila existente. Si la fila no existe, no hay nada que
            # validar y el CAS contestará `not_found` unas líneas más abajo.
            template_version_id = references.record_template_versions.get(parsed.entity_id)
        if template_version_id is None:
            return None
        return self.check_against(parsed, template_version_id)

    def check_against(
        self, parsed: RecordWrite, template_version_id: uuid.UUID
    ) -> Rejection | None:
        """`answers` de `parsed` contra la versión `template_version_id`."""
        template = self._template(template_version_id)
        if template is None:
            return None
        if isinstance(template, _BrokenTemplate):
            return Rejection(
                code=CODE_VALIDATION_ERROR,
                message="The referenced form template version has an invalid definition.",
                details={"field": "template_version_id", "reason": "invalid_template"},
                entity_id=parsed.entity_id,
            )

        violations = validate_answers(template, parsed.fields["answers"])
        if not violations:
            return None
        return Rejection(
            # **Decisión de código de error** (el plan admitía `schema_unsupported`
            # "o similar del contrato de Paso 1"): `validation_error`, no
            # `schema_unsupported`. Motivo: en este contrato
            # `schema_unsupported` es el código de **negociación de versión del
            # protocolo** — lo emite `api.py` cuando el `schema_version` del
            # envelope no está entre los soportados, y el cliente lo negocia
            # contra `GET /v1/server/info`. Su acción de recuperación es "este
            # servidor no habla mi versión: deja de sincronizar y actualiza la
            # app". Reutilizarlo aquí le diría eso a un cliente perfectamente
            # al día cuya única falta es un campo fuera de rango, y pararía la
            # sincronización entera por una respuesta mal rellenada. Lo que
            # esto es —un payload que no cumple su esquema— es literalmente
            # `validation_error`, y el propio contrato usa este caso como
            # ejemplo de `Error.details`:
            # `{"field": "answers.altura_cm", "reason": "out_of_range"}`.
            code=CODE_VALIDATION_ERROR,
            message="Answers do not match the form template version schema.",
            details=violation_details(violations),
            entity_id=parsed.entity_id,
        )


def _execute(cursor: Any, statement: sql.Statement) -> tuple[int, ...] | None:
    """Ejecuta la sentencia CAS. `None` ⇒ la guarda no coincidió ⇒ conflicto."""
    cursor.execute(statement.sql, list(statement.params))
    row = cursor.fetchone()
    return None if row is None else tuple(row)


def _log_row(
    ctx: RequestContext,
    *,
    op_uuid: uuid.UUID,
    device_id: uuid.UUID,
    batch_uuid: uuid.UUID,
    entity: str,
    entity_id: uuid.UUID,
    result: dict[str, Any],
) -> SyncOpLog:
    return SyncOpLog(
        op_uuid=op_uuid,
        org_id=ctx.org_id,
        device_id=device_id,
        batch_uuid=batch_uuid,
        entity=entity,
        entity_id=entity_id,
        result=result,
    )


def apply_push(
    ctx: RequestContext,
    *,
    device_id: uuid.UUID,
    batch_uuid: uuid.UUID,
    ops: list[RawSyncOp],
) -> list[dict[str, Any]]:
    """Aplica el lote entero en **una** transacción y devuelve un resultado por operación.

    El orden de `results` es el de `ops` (contrato: "un resultado por operación
    enviada, en el mismo orden"), incluidas las operaciones repetidas dentro
    del propio lote, que reciben todas el resultado de la primera.
    """
    if ctx.device_id is None or ctx.device_id != device_id:
        raise DeviceMismatch
    # Autorización: una vez, antes del bucle (ADR-013, RD-07). Cero queries:
    # los roles ya vienen resueltos en el contexto.
    check_write_record(ctx, _OrgResource(ctx.org_id))

    # Antes del lock, solo trabajo puro (ADR-0041): parsear, leer las
    # definiciones de plantilla (inmutables) y validar `answers` contra ellas.
    # Nada de esto depende de lo que otra transacción pueda cambiar.
    parsed: dict[str, RecordWrite | AttachmentWrite | Rejection] = {}
    for op in ops:
        key = str(op.op_uuid)
        if key not in parsed:
            parsed[key] = parse_op(op.entity, op.op_type, op.base_version, op.payload)
    writes = [item for item in parsed.values() if isinstance(item, RecordWrite)]
    definitions = _template_definitions(ctx, _template_version_ids(writes))
    answers_gate = _AnswersGate(definitions)
    early_answers = {
        key: answers_gate.check_against(item, item.fields["template_version_id"])
        for key, item in parsed.items()
        if isinstance(item, RecordWrite) and answers_gate.can_check_early(item)
    }

    with transaction.atomic():
        acquire_org_lock(ctx.org_id)

        saved = _saved_results(ctx, [op.op_uuid for op in ops])
        # Lo ya registrado no se vuelve a resolver: solo lo nuevo.
        pending = {key: item for key, item in parsed.items() if key not in saved}

        references = _resolve_references(
            ctx,
            [item for item in pending.values() if isinstance(item, RecordWrite)],
            definitions,
        )
        answers_gate.add_definitions(references.template_versions)
        # Registros vivos a los que apuntan los adjuntos del lote: una query, y
        # ninguna si el lote no trae adjuntos. Los que se crean dentro de este
        # mismo lote se añaden al aplicarlos (el cliente envía el registro antes
        # que sus adjuntos).
        live_records = _live_record_ids(
            ctx, [item for item in pending.values() if isinstance(item, AttachmentWrite)]
        )
        # Autores de los registros que el lote edita o borra: una query, y
        # ninguna si el lote solo trae altas. Un registro creado en este mismo
        # lote lo añade `_BatchWriter.settle` (su autor es quien lo envía).
        authors = _authors_of_modifications(
            ctx, [item for item in pending.values() if isinstance(item, RecordWrite)]
        )
        allocator = ChangeSeqAllocator.for_org(ctx)
        now = timezone.now()
        checks = _Checks(references=references, answers_gate=answers_gate, early=early_answers)

        with connection.cursor() as cursor:
            writer = _BatchWriter(
                ctx,
                cursor=cursor,
                ops=ops,
                device_id=device_id,
                batch_uuid=batch_uuid,
                saved=saved,
                live_records=live_records,
                authors=authors,
                record_templates=checks.record_templates,
            )
            for index, op in enumerate(ops):
                key = str(op.op_uuid)
                if key in writer.saved:
                    # Idempotencia: el resultado guardado, sin re-aplicar nada.
                    writer.results[index] = writer.saved[key]
                    continue
                if writer.is_pending(key):
                    # El mismo `op_uuid` repetido mientras su primera aparición
                    # espera en el grupo: recibe ese resultado al vaciarse.
                    writer.repeat_later(index, key)
                    continue

                item = parsed[key]
                if isinstance(item, Rejection):
                    # Un payload que no parsea no toca la base de datos ni
                    # depende de ella: no hace falta vaciar el grupo por él.
                    writer.settle(index, op, _rejected_result(op, item))
                    continue
                if isinstance(item, RecordWrite) and item.op_type == "create":
                    if writer.has_pending_id(item.entity_id):
                        # Dos altas del mismo `id`: la segunda va sola, después
                        # de escribir la primera, y el CAS la contesta `conflict`.
                        writer.flush()
                    else:
                        rejection = _precheck(ctx, key, item, checks, authors)
                        if rejection is not None:
                            writer.settle(index, op, _rejected_result(op, rejection))
                        else:
                            # `take()` en orden de operación: el número viaja en
                            # su fila del `INSERT` multi-fila.
                            writer.defer_create(index, op, item, allocator.take())
                        continue

                # Cualquier otra operación vacía antes el grupo: un update, un
                # delete o un adjunto pueden depender de un alta pendiente.
                writer.flush()
                outcome = _process(
                    ctx,
                    cursor=cursor,
                    op=op,
                    parsed=item,
                    checks=checks,
                    live_records=live_records,
                    authors=authors,
                    allocator=allocator,
                    now=now,
                )
                writer.settle(index, op, outcome, item)
            writer.flush()
            results = writer.finish()

        log_rows = writer.log_rows
        if log_rows:
            # `ignore_conflicts=True`: `op_uuid` es PK **global**, así que una
            # `op_uuid` que ya exista en OTRA organización (colisión o intento
            # deliberado) haría saltar un `IntegrityError` que tumbaría el
            # lote entero con un 500. Ignorado, el peor caso es que esta
            # operación no quede registrada: su reenvío se resolverá por CAS
            # como `conflict` con la fila autoritativa, que es una respuesta
            # correcta y sin pérdida de datos.
            #
            # El `scoped_qs` es la puerta que exige el test de arquitectura;
            # en una inserción su `WHERE` no interviene, y el aislamiento lo
            # da el `org_id = ctx.org_id` que `_log_row` escribe en cada fila.
            scoped_qs(ctx, SyncOpLog).bulk_create(log_rows, ignore_conflicts=True)

    return results


@dataclass(frozen=True, slots=True)
class _Checks:
    """Lo que las comprobaciones de una operación necesitan, ya resuelto."""

    references: _References
    answers_gate: _AnswersGate
    #: `op_uuid → veredicto de answers` calculado antes del lock (ADR-0041).
    early: dict[str, Rejection | None]

    def answers(self, key: str, parsed: RecordWrite) -> Rejection | None:
        if key in self.early:
            return self.early[key]
        return self.answers_gate.check(parsed, self.references)

    @property
    def record_templates(self) -> dict[uuid.UUID, uuid.UUID]:
        """`record_id → template_version_id` que usa `answers` cuando un `update` no
        nombra plantilla. **Mutable**: empieza con las filas que ya existían y el
        bucle le suma las altas y cambios de plantilla que va aplicando, para que
        un `update` de un registro creado en el mismo lote también se valide
        (#118, RD-03)."""
        return self.references.record_template_versions


@dataclass(slots=True)
class _PendingCreate:
    index: int
    op: RawSyncOp
    parsed: RecordWrite
    change_seq: int


class _BatchWriter:
    """Resultados del lote y el grupo de altas pendientes (ADR-0041).

    Las altas de `record` que llegan seguidas se acumulan y se escriben juntas
    en un solo `INSERT` multi-fila (`flush`). El grupo se vacía antes de
    cualquier otra operación, así que un update, un delete o un adjunto ven
    siempre las altas que los preceden, igual que cuando cada alta era su
    propia sentencia. Los resultados se rellenan en dos fases: las altas del
    grupo, y los `op_uuid` que las repiten, reciben el suyo al vaciarse.
    """

    def __init__(
        self,
        ctx: RequestContext,
        *,
        cursor: Any,
        ops: list[RawSyncOp],
        device_id: uuid.UUID,
        batch_uuid: uuid.UUID,
        saved: dict[str, dict[str, Any]],
        live_records: set[uuid.UUID],
        authors: dict[uuid.UUID, uuid.UUID],
        record_templates: dict[uuid.UUID, uuid.UUID],
    ) -> None:
        self.ctx = ctx
        self.record_templates = record_templates
        self.cursor = cursor
        self.device_id = device_id
        self.batch_uuid = batch_uuid
        self.saved = saved
        self.live_records = live_records
        self.authors = authors
        self.results: list[dict[str, Any] | None] = [None] * len(ops)
        self._log: list[tuple[int, SyncOpLog]] = []
        self._pending: list[_PendingCreate] = []
        self._pending_ids: set[uuid.UUID] = set()
        self._pending_keys: set[str] = set()
        self._repeats: list[tuple[int, str]] = []

    def is_pending(self, key: str) -> bool:
        return key in self._pending_keys

    def has_pending_id(self, record_id: uuid.UUID) -> bool:
        return record_id in self._pending_ids

    def repeat_later(self, index: int, key: str) -> None:
        self._repeats.append((index, key))

    def defer_create(self, index: int, op: RawSyncOp, parsed: RecordWrite, change_seq: int) -> None:
        self._pending.append(_PendingCreate(index, op, parsed, change_seq))
        self._pending_ids.add(parsed.entity_id)
        self._pending_keys.add(str(op.op_uuid))

    def settle(
        self,
        index: int,
        op: RawSyncOp,
        outcome: dict[str, Any],
        parsed: RecordWrite | AttachmentWrite | Rejection | None = None,
    ) -> None:
        """Fija el resultado de una operación y lo que depende de él."""
        self.results[index] = outcome
        applied = outcome["status"] == STATUS_APPLIED
        if op.entity == "record" and op.op_type == "create" and applied:
            self.authors[uuid.UUID(outcome["entity_id"])] = self.ctx.user_id
        if applied and isinstance(parsed, RecordWrite):
            template_version_id = parsed.fields.get("template_version_id")
            if template_version_id is not None:
                # La plantilla con la que la fila queda: la que validará un
                # `update` posterior del mismo lote que no la nombre (#118).
                self.record_templates[parsed.entity_id] = template_version_id
        self.saved[str(op.op_uuid)] = outcome  # un `op_uuid` repetido en el mismo lote
        _track_record(self.live_records, op, outcome)
        entity_id = outcome["entity_id"]
        if entity_id is not None:
            self._log.append(
                (
                    index,
                    _log_row(
                        self.ctx,
                        op_uuid=op.op_uuid,
                        device_id=self.device_id,
                        batch_uuid=self.batch_uuid,
                        entity=op.entity,
                        entity_id=uuid.UUID(entity_id),
                        result=outcome,
                    ),
                )
            )

    def flush(self) -> None:
        """Escribe el grupo pendiente en una sentencia y resuelve cada alta.

        Un `id` que no vuelve en el `RETURNING` chocó con una fila existente:
        `conflict` si es de esta organización, `not_found` si no (RD-11, sin
        oráculo de existencia). Todas las filas en conflicto se leen en **una**
        consulta.
        """
        if not self._pending:
            return
        group, self._pending = self._pending, []
        self._pending_ids.clear()
        self._pending_keys.clear()

        statement = sql.build_insert_many(
            org_id=self.ctx.org_id,
            created_by=self.ctx.user_id,
            rows=[(p.parsed.entity_id, p.change_seq, p.parsed.fields) for p in group],
        )
        self.cursor.execute(statement.sql, list(statement.params))
        applied = {row[0]: row[1] for row in self.cursor.fetchall()}
        clashes = [p.parsed.entity_id for p in group if p.parsed.entity_id not in applied]
        server_rows: dict[uuid.UUID, Record] = {}
        if clashes:
            server_rows = {
                row.pk: row for row in scoped_qs(self.ctx, Record).filter(pk__in=clashes)
            }
        for p in group:
            record_id = p.parsed.entity_id
            outcome: dict[str, Any]
            if record_id in applied:
                outcome = _applied_result(p.op, record_id, version=applied[record_id])
            elif record_id in server_rows:
                outcome = _conflict_result(p.op, server_rows[record_id])
            else:
                outcome = _rejected_result(p.op, _unknown_row(record_id))
            self.settle(p.index, p.op, outcome, p.parsed)

    def finish(self) -> list[dict[str, Any]]:
        """Los resultados en el orden de `ops`, con las repeticiones rellenadas."""
        for index, key in self._repeats:
            self.results[index] = self.saved[key]
        complete = [result for result in self.results if result is not None]
        if len(complete) != len(self.results):  # pragma: no cover — defecto de este bucle
            raise RuntimeError("una operación del lote quedó sin resultado")
        return complete

    @property
    def log_rows(self) -> list[SyncOpLog]:
        """Las filas del log, en el orden de las operaciones."""
        return [row for _, row in sorted(self._log, key=lambda pair: pair[0])]


def _unknown_row(record_id: uuid.UUID) -> Rejection:
    """El CAS falló y la fila no existe **en esta organización**.

    O el `update` apunta a un registro que nunca existió, o el `create` chocó
    con un `id` que pertenece a otra organización. Los dos casos se contestan
    igual y sin distinguirlos (RD-11: confirmar la existencia de una fila ajena
    sería el oráculo de enumeración de H-16), y como `rejected` y no como
    `conflict`: el contrato exige `server_row` en todo conflicto, y aquí no hay
    fila autoritativa que adjuntar.
    """
    return Rejection(
        code=CODE_NOT_FOUND,
        message="Target row does not exist in this organization.",
        details={"field": "payload.id", "reason": "unknown_row"},
        entity_id=record_id,
    )


def _authors_of_modifications(
    ctx: RequestContext, writes: list[RecordWrite]
) -> dict[uuid.UUID, uuid.UUID]:
    """`record_id → created_by_id` de los registros que el lote edita o borra."""
    ids = {write.entity_id for write in writes if write.op_type != "create"}
    if not ids:
        return {}
    return dict(scoped_qs(ctx, Record).filter(pk__in=ids).values_list("pk", "created_by_id"))


def _live_record_ids(ctx: RequestContext, writes: list[AttachmentWrite]) -> set[uuid.UUID]:
    """Registros **vivos de esta organización** a los que apuntan los adjuntos."""
    ids = {write.fields["record_id"] for write in writes}
    if not ids:
        return set()
    return set(
        scoped_qs(ctx, Record)
        .filter(pk__in=ids, deleted_at__isnull=True)
        .values_list("pk", flat=True)
    )


def _track_record(live_records: set[uuid.UUID], op: RawSyncOp, outcome: dict[str, Any]) -> None:
    """Mantiene `live_records` al día con lo que el propio lote acaba de aplicar."""
    if op.entity != "record" or outcome["status"] != STATUS_APPLIED:
        return
    record_id = uuid.UUID(outcome["entity_id"])
    if op.op_type == "create":
        live_records.add(record_id)
    elif op.op_type == "delete":
        live_records.discard(record_id)


def _process_attachment(
    ctx: RequestContext,
    *,
    cursor: Any,
    op: RawSyncOp,
    parsed: AttachmentWrite,
    live_records: set[uuid.UUID],
    allocator: ChangeSeqAllocator,
) -> dict[str, Any]:
    """Alta de `record_attachment` (Paso 22). Misma forma que la de `record`.

    El registro tiene que existir y estar vivo **en esta organización**, o
    haberse creado antes en este mismo lote. Si no, `rejected` con
    `not_found`: dejarlo al `INSERT` sería un `IntegrityError` de la FK
    compuesta, que dentro de la transacción tumbaría el lote entero.
    """
    if parsed.fields["record_id"] not in live_records:
        return _rejected_result(
            op,
            Rejection(
                code=CODE_NOT_FOUND,
                message="Referenced record_id does not exist in this organization.",
                details={"field": "record_id", "reason": "unknown_reference"},
                entity_id=parsed.entity_id,
            ),
        )

    statement = sql.build_attachment_insert(
        org_id=ctx.org_id,
        attachment_id=parsed.entity_id,
        change_seq=allocator.take(),
        fields=parsed.fields,
    )
    applied = _execute(cursor, statement)
    if applied is not None:
        return _applied_result(op, parsed.entity_id, version=applied[0])

    server_row = scoped_qs(ctx, RecordAttachment).filter(pk=parsed.entity_id).first()
    if server_row is None:
        # El `id` pertenece a otra organización: mismo trato que en `record`
        # (RD-11, sin oráculo de existencia).
        return _rejected_result(
            op,
            Rejection(
                code=CODE_NOT_FOUND,
                message="Target row does not exist in this organization.",
                details={"field": "payload.id", "reason": "unknown_row"},
                entity_id=parsed.entity_id,
            ),
        )
    return _conflict_result(op, server_row)


def _precheck(
    ctx: RequestContext,
    key: str,
    parsed: RecordWrite,
    checks: _Checks,
    authors: dict[uuid.UUID, uuid.UUID],
) -> Rejection | None:
    """Todo lo que puede rechazar una operación de `record` antes de escribirla.

    Cero queries: autor, referencias, tarea, cantidades y `answers` llegan ya
    resueltos. El orden es el de siempre y decide qué motivo se contesta cuando
    hay varios. Va antes de tomar `change_seq`: una operación que no se aplica
    no gasta número.
    """
    # Editar o borrar un registro ajeno: solo supervisión (`can_modify_record`).
    # El autor ya se leyó en lote. Un registro que no existe sigue su camino y
    # acaba en `not_found` por el CAS.
    author = authors.get(parsed.entity_id) if parsed.op_type != "create" else None
    if author is not None and not can_modify_record(ctx, _AuthoredRecord(ctx.org_id, author)):
        return Rejection(
            code=CODE_FORBIDDEN,
            message="Only the record's author or a supervisor can modify it.",
            details={"field": "created_by", "reason": "not_author"},
            entity_id=parsed.entity_id,
        )

    references = checks.references
    missing = references.missing(parsed.fields)
    if missing is not None:
        return Rejection(
            code=CODE_NOT_FOUND,
            message=f"Referenced {missing} does not exist in this organization.",
            details={"field": missing, "reason": "unknown_reference"},
            entity_id=parsed.entity_id,
        )

    validated_problem = references.validated_rejection(parsed)
    if validated_problem is not None:
        return validated_problem

    # Costos, etapa 1: tarea vigente, de detalle y de la que quien envía es
    # responsable.
    task_problem = references.task_rejection(parsed)
    if task_problem is not None:
        return task_problem

    # Costos, pieza 4: cantidades coherentes con la tarea, su ubicación y su plan.
    quantity_problem = references.quantities_rejection(parsed)
    if quantity_problem is not None:
        return quantity_problem

    # `answers` contra el esquema de **su** versión de plantilla (Paso 20). Va
    # después de resolver referencias —hace falta saber que la plantilla existe
    # en esta organización antes de validar contra ella—. Si la operación nombra
    # su plantilla, el veredicto se calculó antes del lock (ADR-0041).
    return checks.answers(key, parsed)


def _process(
    ctx: RequestContext,
    *,
    cursor: Any,
    op: RawSyncOp,
    parsed: RecordWrite | AttachmentWrite | Rejection,
    checks: _Checks,
    live_records: set[uuid.UUID],
    authors: dict[uuid.UUID, uuid.UUID],
    allocator: ChangeSeqAllocator,
    now: datetime,
) -> dict[str, Any]:
    """Resuelve **una** operación, en su propia sentencia. Cero queries de permisos.

    Las altas de `record` normalmente no pasan por aquí sino por el grupo de
    `_BatchWriter`; llegan solo las que repiten un `id` ya pendiente.
    """
    if isinstance(parsed, Rejection):
        return _rejected_result(op, parsed)
    if isinstance(parsed, AttachmentWrite):
        return _process_attachment(
            ctx, cursor=cursor, op=op, parsed=parsed, live_records=live_records, allocator=allocator
        )

    rejection = _precheck(ctx, str(op.op_uuid), parsed, checks, authors)
    if rejection is not None:
        return _rejected_result(op, rejection)

    # `take()` antes de saber si el CAS va a coincidir: el número tiene que
    # viajar dentro de la propia sentencia. Un conflicto deja por tanto un
    # hueco en la secuencia, y es inofensivo: el cursor de pull avanza con
    # `change_seq > cursor`, así que le afectan los duplicados y el desorden,
    # nunca los huecos.
    change_seq = allocator.take()
    if parsed.op_type == "create":
        statement = sql.build_insert(
            org_id=ctx.org_id,
            record_id=parsed.entity_id,
            change_seq=change_seq,
            created_by=ctx.user_id,
            fields=parsed.fields,
        )
    elif parsed.base_version is None:
        # Inalcanzable: `parse_op` ya exige `base_version` en `update`/`delete`.
        # Se contesta como rechazo y **no** con un `assert`: un `assert`
        # desaparece con `python -O` y dejaría en su lugar un `TypeError` —la
        # forma servidor del hallazgo H-02/H-03 (validación que en release no
        # valida)— convertido en el 500 que este archivo no puede producir.
        return _rejected_result(
            op,
            Rejection(
                code=CODE_VALIDATION_ERROR,
                message="update and delete require base_version.",
                details={"field": "base_version", "reason": "missing"},
                entity_id=parsed.entity_id,
            ),
        )
    else:
        statement = sql.build_update(
            org_id=ctx.org_id,
            record_id=parsed.entity_id,
            base_version=parsed.base_version,
            change_seq=change_seq,
            fields=parsed.fields,
            deleted_at=now if parsed.op_type == "delete" else None,
        )

    applied = _execute(cursor, statement)
    if applied is not None:
        return _applied_result(op, parsed.entity_id, version=applied[0])

    server_row = scoped_qs(ctx, Record).filter(pk=parsed.entity_id).first()
    if server_row is None:
        return _rejected_result(op, _unknown_row(parsed.entity_id))
    return _conflict_result(op, server_row)
