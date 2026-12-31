"""Importación de un XML de MS Project a un proyecto, en dos pasos.

1. `stage_import`: lee el XML, calcula el resumen de cambios contra las
   tareas actuales y guarda un `ScheduleImport` pendiente (vista previa).
2. `apply_import`: en una transacción, con el proyecto bloqueado, aplica el
   XML guardado. `discard_import` lo descarta.

Las tareas se identifican por `UniqueID` y nunca se borran: las que no
vienen en el XML quedan `retired_in`; si vuelven, se reactivan.
"""

from __future__ import annotations

import gzip
from collections.abc import Collection, Mapping
from typing import Any
from uuid import UUID

from django.db import DatabaseError, transaction
from django.db.models import Max
from django.http import Http404
from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import (
    LocationLevel,
    Project,
    QuantityPlan,
    Record,
    Resource,
    ScheduleImport,
    ScheduleImportStatus,
    Task,
    TaskDependency,
    TaskResource,
    TaskResponsible,
)
from suno.core.scoping import scoped_qs
from suno.matrix.locations import (
    MAX_NAME,
    PathValues,
    from_project,
    load_tree,
    path_values,
    project_levels,
)

from .mspdi import MspdiError, ParsedSchedule, parse_mspdi
from .progress_curve import parsed_snapshot

#: Campos de `Task` que vienen del XML (mismo nombre en `ParsedTask`).
TASK_FIELDS = (
    "wbs",
    "outline_number",
    "outline_level",
    "sort_order",
    "name",
    "is_summary",
    "is_milestone",
    "start",
    "finish",
    "actual_finish",
    "duration_days",
    "baseline_start",
    "baseline_finish",
    "baseline_duration_days",
    "project_pct",
    "project_physical_pct",
    "total_slack_days",
    "free_slack_days",
    "is_critical",
)
BASELINE_FIELDS = ("baseline_start", "baseline_finish")
MAX_EXAMPLES = 20


class ImportRejected(Exception):
    """La importación no se puede hacer; el mensaje es para el usuario."""


def _label(outline: str, name: str) -> str:
    return f"{outline} {name}"


def summarize_changes(
    existing: Mapping[int, dict[str, Any]],
    parsed: ParsedSchedule,
    responsible_uids: set[int],
    progress_uids: Collection[int] = frozenset(),
    plan_uids: Collection[int] = frozenset(),
) -> dict[str, Any]:
    """Qué cambiaría al aplicar `parsed`.

    `existing` son las tareas del proyecto por `uid`: los `TASK_FIELDS` más
    `retired` (bool). `responsible_uids`: uids de tareas con responsables.
    `progress_uids`: uids de tareas con registros vinculados (avance de campo).
    """
    examples: dict[str, list[str]] = {"added": [], "retired": [], "reactivated": [], "modified": []}
    counts = dict.fromkeys(examples, 0)
    baseline_changed = False

    def note(group: str, label: str) -> None:
        counts[group] += 1
        if len(examples[group]) < MAX_EXAMPLES:
            examples[group].append(label)

    parsed_uids = set()
    for task in parsed.tasks:
        parsed_uids.add(task.uid)
        label = _label(task.outline_number, task.name)
        current = existing.get(task.uid)
        if current is None:
            note("added", label)
            continue
        if current["retired"]:
            note("reactivated", label)
        if any(current[f] != getattr(task, f) for f in TASK_FIELDS):
            note("modified", label)
        if any(current[f] != getattr(task, f) for f in BASELINE_FIELDS):
            baseline_changed = True

    retired_with_responsibles: list[str] = []
    retired_with_progress: list[str] = []
    retired_with_plan: list[str] = []
    for uid, current in existing.items():
        if uid in parsed_uids or current["retired"]:
            continue
        label = _label(current["outline_number"], current["name"])
        note("retired", label)
        if uid in responsible_uids:
            retired_with_responsibles.append(label)
        if uid in progress_uids:
            retired_with_progress.append(label)
        if uid in plan_uids:
            retired_with_plan.append(label)

    warnings: list[str] = list(parsed.warnings)
    if parsed.tasks and not any(t.baseline_finish for t in parsed.tasks):
        warnings.append("Sin línea base: no se calcularán atrasos.")
    undated = sum(1 for t in parsed.tasks if t.start is None or t.finish is None)
    if undated:
        warnings.append(f"{undated} tarea(s) sin fechas de inicio o fin.")
    if retired_with_responsibles:
        warnings.append(
            f"{len(retired_with_responsibles)} tarea(s) retirada(s) con responsables: "
            + ", ".join(retired_with_responsibles[:MAX_EXAMPLES])
            + "."
        )
    if retired_with_progress:
        warnings.append(
            f"{len(retired_with_progress)} tarea(s) retirada(s) con avance de campo: "
            + ", ".join(retired_with_progress[:MAX_EXAMPLES])
            + "."
        )
    if retired_with_plan:
        warnings.append(
            f"{len(retired_with_plan)} tarea(s) retirada(s) con cantidades planeadas: "
            + ", ".join(retired_with_plan[:MAX_EXAMPLES])
            + "."
        )
    return {
        "task_count": len(parsed.tasks),
        **counts,
        "baseline_changed": baseline_changed,
        "examples": examples,
        "warnings": warnings,
    }


def _leaf_paths(parsed: ParsedSchedule, levels: list[LocationLevel]) -> dict[int, PathValues]:
    """Ruta de cada tarea hoja según los campos de Project de cada nivel."""
    return {
        task.uid: path_values([dict(task.custom_values).get(lvl.source_field) for lvl in levels])
        for task in parsed.tasks
        if not task.is_summary
    }


def _missing_fields(parsed: ParsedSchedule, levels: list[LocationLevel]) -> list[str]:
    defined = {f.field_id for f in parsed.custom_fields}
    used = {fid for task in parsed.tasks for fid, _ in task.custom_values}
    return [lvl.name for lvl in levels if lvl.source_field not in defined | used]


def location_warnings(ctx: RequestContext, project: Project, parsed: ParsedSchedule) -> list[str]:
    """Avisos de ubicación para la vista previa (solo si la ubicación sale de Project)."""
    levels = project_levels(ctx, project)
    if not from_project(levels):
        return []
    missing = _missing_fields(parsed, levels)
    if missing:
        return [
            f"El archivo no trae los campos de ubicación {', '.join(missing)}: "
            "se conserva la ubicación actual de las tareas."
        ]
    tree = load_tree(ctx, project)
    current = dict(scoped_qs(ctx, Task).filter(project=project).values_list("uid", "location_id"))
    names = {t.uid: _label(t.outline_number, t.name) for t in parsed.tasks}
    changes: list[str] = []
    incomplete = truncated = 0
    for uid, path in _leaf_paths(parsed, levels).items():
        incomplete += path.incomplete
        truncated += path.truncated
        before = tree.label(current.get(uid))
        after = " / ".join(path.names)
        target = tree.find(path.names) if path.names else None
        if target != current.get(uid) or (path.names and target is None):
            was, now = before or "sin ubicación", after or "sin ubicación"
            changes.append(f"{names[uid]}: {was} → {now}")
    warnings: list[str] = []
    if changes:
        warnings.append(
            f"{len(changes)} tarea(s) cambian de ubicación: "
            + "; ".join(changes[:MAX_EXAMPLES])
            + "."
        )
    if incomplete:
        warnings.append(
            f"{incomplete} tarea(s) con la ubicación incompleta (un nivel vacío antes de otro "
            "con valor): quedan en el último nivel con valor."
        )
    if truncated:
        warnings.append(
            f"{truncated} nombre(s) de ubicación pasan de {MAX_NAME} caracteres y se recortan."
        )
    return warnings


def _apply_locations(ctx: RequestContext, project: Project, parsed: ParsedSchedule) -> None:
    levels = project_levels(ctx, project)
    if not from_project(levels) or _missing_fields(parsed, levels):
        return
    tree = load_tree(ctx, project)
    by_uid = {t.uid: t for t in scoped_qs(ctx, Task).filter(project=project)}
    changed: list[Task] = []
    for p in parsed.tasks:
        task = by_uid[p.uid]
        if p.is_summary and task.location_id is not None:
            task.location_id = None  # solo las hojas tienen ubicación
            changed.append(task)
    for uid, path in _leaf_paths(parsed, levels).items():
        node_id = tree.ensure(ctx, levels, path.names)[0].pk if path.names else None
        task = by_uid[uid]
        if task.location_id != node_id:
            task.location_id = node_id
            changed.append(task)
    scoped_qs(ctx, Task).bulk_update(changed, ["location"], batch_size=500)


def _existing(ctx: RequestContext, project: Project) -> dict[int, dict[str, Any]]:
    rows = scoped_qs(ctx, Task).filter(project=project).values("uid", "retired_in_id", *TASK_FIELDS)
    return {row["uid"]: {**row, "retired": row["retired_in_id"] is not None} for row in rows}


def _parse(data: bytes) -> ParsedSchedule:
    try:
        return parse_mspdi(data)
    except MspdiError as exc:
        raise ImportRejected(str(exc)) from exc


def _check_parent_outlines(parsed: ParsedSchedule) -> None:
    """Cada tarea con padre ("1.2.3" → "1.2") debe traerlo en el archivo.

    La jerarquía (`parent`) y la responsabilidad por rama (`access.covers`,
    por prefijo del número de esquema) se derivan del mismo número: si faltara
    un ancestro podrían discrepar. Un proyecto ya importado con un hueco así no se
    puede volver a importar: la siguiente importación se rechaza hasta que el
    archivo traiga el ancestro faltante.
    """
    outlines = {t.outline_number for t in parsed.tasks}
    for task in parsed.tasks:
        if "." not in task.outline_number:
            continue
        parent = task.outline_number.rsplit(".", 1)[0]
        if parent not in outlines:
            raise ImportRejected(
                f"La tarea {task.outline_number} {task.name} no tiene su tarea superior "
                f"{parent} en el archivo."
            )


def stage_import(
    ctx: RequestContext, project: Project, *, file_name: str, data: bytes
) -> ScheduleImport:
    if project.org_id != ctx.org_id:
        raise Http404("Proyecto no encontrado.")
    parsed = _parse(data)
    if not parsed.tasks:
        raise ImportRejected("El archivo no contiene tareas.")
    _check_parent_outlines(parsed)
    responsible_uids = set(
        scoped_qs(ctx, TaskResponsible)
        .filter(task__project=project)
        .values_list("task__uid", flat=True)
    )
    progress_uids = set(
        scoped_qs(ctx, Record)
        .filter(task__project=project, deleted_at__isnull=True)
        .values_list("task__uid", flat=True)
    )
    plan_uids = set(
        scoped_qs(ctx, QuantityPlan)
        .filter(task__project=project)
        .values_list("task__uid", flat=True)
    )
    summary = summarize_changes(
        _existing(ctx, project), parsed, responsible_uids, progress_uids, plan_uids
    )
    summary["warnings"].extend(location_warnings(ctx, project, parsed))
    summary["custom_fields"] = [
        {"field_id": f.field_id, "label": f.label} for f in parsed.custom_fields
    ]
    # Versión sobre la que se calculó la vista previa; si cambia, hay que re-subir.
    summary["base_number"] = _current_number(ctx, project)
    return scoped_qs(ctx, ScheduleImport).create(
        org_id=ctx.org_id,
        project=project,
        file_name=file_name[:255],
        source_xml=gzip.compress(data),
        uploaded_by_id=ctx.user_id,
        status_date=parsed.status_date,
        summary=summary,
    )


def _current_number(ctx: RequestContext, project: Project) -> int | None:
    """Número de la última importación aplicada del proyecto (None si no hay)."""
    applied = scoped_qs(ctx, ScheduleImport).filter(
        project=project, status=ScheduleImportStatus.APPLIED
    )
    number: int | None = applied.aggregate(n=Max("number"))["n"]
    return number


def _locked_pending(ctx: RequestContext, import_id: UUID) -> tuple[ScheduleImport, Project]:
    try:
        imp = scoped_qs(ctx, ScheduleImport).get(pk=import_id)
    except ScheduleImport.DoesNotExist as exc:
        raise ImportRejected("La importación no existe.") from exc
    try:
        project = scoped_qs(ctx, Project).select_for_update(nowait=True).get(pk=imp.project_id)
    except DatabaseError as exc:
        raise ImportRejected(
            "Otra importación de este proyecto está en curso; intenta de nuevo en unos segundos."
        ) from exc
    imp = scoped_qs(ctx, ScheduleImport).select_for_update().get(pk=import_id)
    if imp.status != ScheduleImportStatus.PENDING:
        raise ImportRejected("Esta importación ya fue aplicada o descartada.")
    return imp, project


def apply_import(ctx: RequestContext, import_id: UUID) -> ScheduleImport:
    with transaction.atomic():
        imp, project = _locked_pending(ctx, import_id)
        imports = scoped_qs(ctx, ScheduleImport).filter(project=project)
        if _current_number(ctx, project) != imp.summary.get("base_number"):
            raise ImportRejected(
                "Se aplicó otra versión después de subir esta. "
                "Vuelve a subir el archivo para ver los cambios actualizados."
            )
        parsed = _parse(gzip.decompress(bytes(imp.source_xml)))
        _apply_tasks(ctx, project, imp, parsed)
        _apply_links(ctx, project, parsed)
        _apply_locations(ctx, project, parsed)

        imp.number = (imports.aggregate(n=Max("number"))["n"] or 0) + 1
        imp.status = ScheduleImportStatus.APPLIED
        imp.applied_at = timezone.now()
        # El avance de esta versión, para la curva real del Cronograma (ADR-0062): las tareas
        # se actualizan en sitio, así que es lo único que queda de su % por corte.
        imp.summary = {**imp.summary, "progress": parsed_snapshot(parsed)}
        imp.save(update_fields=["number", "status", "applied_at", "summary"])
        project.calendar = parsed.calendar.to_json()
        project.status_date = parsed.status_date
        project.save(update_fields=["calendar", "status_date"])
        return imp


def discard_import(ctx: RequestContext, import_id: UUID) -> ScheduleImport:
    with transaction.atomic():
        imp, _ = _locked_pending(ctx, import_id)
        imp.status = ScheduleImportStatus.DISCARDED
        imp.save(update_fields=["status"])
        return imp


def _apply_tasks(
    ctx: RequestContext, project: Project, imp: ScheduleImport, parsed: ParsedSchedule
) -> None:
    tasks = scoped_qs(ctx, Task).filter(project=project)
    by_uid = {t.uid: t for t in tasks}
    new: list[Task] = []
    changed: list[Task] = []
    for p in parsed.tasks:
        values = {f: getattr(p, f) for f in TASK_FIELDS}
        task = by_uid.get(p.uid)
        if task is None:
            task = Task(org_id=ctx.org_id, project=project, uid=p.uid, **values)
            new.append(task)
            by_uid[p.uid] = task
        else:
            for field, value in values.items():
                setattr(task, field, value)
            task.retired_in = None
            changed.append(task)
    tasks.bulk_create(new)
    tasks.bulk_update(changed, [*TASK_FIELDS, "retired_in"], batch_size=500)

    parsed_uids = {p.uid for p in parsed.tasks}
    tasks.filter(retired_in__isnull=True).exclude(uid__in=parsed_uids).update(retired_in=imp)

    by_outline = {p.outline_number: by_uid[p.uid] for p in parsed.tasks}
    hierarchy: list[Task] = []
    for p in parsed.tasks:
        task = by_uid[p.uid]
        parent_outline = p.outline_number.rsplit(".", 1)[0] if "." in p.outline_number else None
        task.parent = by_outline.get(parent_outline) if parent_outline else None
        task.stage = by_outline.get(p.outline_number.split(".", 1)[0])
        hierarchy.append(task)
    tasks.bulk_update(hierarchy, ["parent", "stage"], batch_size=500)


def _apply_links(ctx: RequestContext, project: Project, parsed: ParsedSchedule) -> None:
    task_ids = dict(
        scoped_qs(ctx, Task)
        .filter(project=project, retired_in__isnull=True)
        .values_list("uid", "id")
    )
    deps = scoped_qs(ctx, TaskDependency)
    deps.filter(project=project).delete()
    seen_pairs: set[tuple[int, int]] = set()
    new_deps = []
    for d in parsed.dependencies:
        pair = (d.predecessor_uid, d.successor_uid)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        new_deps.append(
            TaskDependency(
                org_id=ctx.org_id,
                project=project,
                predecessor_id=task_ids[d.predecessor_uid],
                successor_id=task_ids[d.successor_uid],
                type=d.type,
                lag_days=d.lag_days,
            )
        )
    deps.bulk_create(new_deps)

    scoped_qs(ctx, TaskResource).filter(task__project=project).delete()
    resources = scoped_qs(ctx, Resource).filter(project=project)
    existing = {r.uid: r for r in resources}
    for parsed_resource in parsed.resources:
        current = existing.get(parsed_resource.uid)
        if current is None:
            existing[parsed_resource.uid] = resources.create(
                org_id=ctx.org_id,
                project=project,
                uid=parsed_resource.uid,
                name=parsed_resource.name,
            )
        elif current.name != parsed_resource.name:
            current.name = parsed_resource.name
            current.save(update_fields=["name"])
    resources.exclude(uid__in=[r.uid for r in parsed.resources]).delete()
    scoped_qs(ctx, TaskResource).bulk_create(
        [
            TaskResource(
                org_id=ctx.org_id,
                task_id=task_ids[task_uid],
                resource_id=existing[resource_uid].pk,
            )
            for task_uid, resource_uid in parsed.assignments
        ]
    )
