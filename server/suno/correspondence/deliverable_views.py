"""Pestaña "Entregables" de la obra (correspondencia C4b, spec 3).

Acceso: `get_correspondence_project` (404 sin la sección o sin alcance, RD-11); cada acción pide
su política (403) y cada objeto de la URL se busca en la obra (404, IDOR). Formularios sin
JavaScript (ADR-0020). Caminos cortos (condición del usuario): la lista abre en "Abiertos" por
fecha, "Nuevo entregable" pide tres campos y lo demás va en "Más opciones".
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Deliverable,
    DeliverableDirection,
    DeliverableOrigin,
    DeliverableSeries,
    Project,
)
from suno.core.policies import (
    can_create_deliverable,
    can_export_correspondence,
    can_manage_deliverables,
    can_reassign_correspondence,
    can_reschedule_deliverable,
    can_take_correspondence,
    can_update_deliverable,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _render

from .access import get_communication, get_correspondence_project
from .assignees import (
    NOT_ASSIGNABLE,
    Assignable,
    assignable_users,
    assignee_options,
    default_assignee_id,
    effective_assignee_id,
)
from .common import CorrespondenceRejected
from .deliverable_calendar import month_calendar, month_of
from .deliverable_forms import (
    SHOWN,
    DeliverableEditForm,
    DeliverableForm,
    FulfilForm,
    RescheduleForm,
    SeriesForm,
    SubmitForm,
)
from .deliverable_queries import (
    LIST_STATES,
    DeliverableFilters,
    deliverable_history,
    deliverable_rows,
    filing_suggestions,
    fulfilment_options,
    get_deliverable,
    get_series,
    last_counterpart_id,
    series_of_project,
    submissions_of,
    task_choices,
    task_warnings,
    with_deliverable_state,
)
from .deliverable_rules import FREQUENCY_LABELS, MAX_OCCURRENCES, NEXT, OPEN_STATES, STATE_LABELS
from .deliverable_series import (
    SeriesChange,
    cancel_series,
    create_series,
    data_of,
    fingerprint,
    preview_series,
    update_series,
)
from .deliverables import (
    EDIT_LABELS,
    assign_deliverable,
    clean_text,
    create_deliverable,
    current_state,
    link_submission,
    release_deliverable,
    request_proposal,
    reschedule,
    take_deliverable,
    unlink_submission,
    update_deliverable,
    void_deliverable,
    waive_deliverable,
)
from .export import MAX_EXPORT_ROWS, deliverables_workbook
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, followup_signal
from .forms import AssigneeForm, ReasonForm
from .queries import PAGE_SIZE
from .services import EditConflict
from .states import OUTBOUND
from .views import XLSX_TYPE, _context


def _page(
    request: HttpRequest, ctx: RequestContext, project: Project, template: str, **extra: Any
) -> HttpResponse:
    """Lo común de las páginas de entregables: la pestaña de Correspondencia de la obra."""
    return _render(
        request,
        ctx,
        template,
        {
            **_context(ctx, project),
            "sub": "deliverables",
            "can_create_deliverable": can_create_deliverable(ctx, project),
            "can_manage_deliverables": can_manage_deliverables(ctx, project),
            **extra,
        },
    )


def _line(row: Deliverable, today: date, settings: FollowupSettings) -> tuple[Any, ...]:
    """Fila de la lista: entregable, estado, semáforo, responsable efectivo y corrimiento."""
    state = str(getattr(row, "state", ""))
    return (
        row,
        STATE_LABELS[state],
        followup_signal(state, row.due_on, today, settings, masculine=True),
        row.assignee if getattr(row, "fu_assignee", None) else None,
        (row.due_on - row.baseline_due_on).days,
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = DeliverableFilters.from_query(request.GET)
    page = Paginator(deliverable_rows(ctx, project, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverables.html",
        view="list",
        filters=filters,
        page=page,
        rows=[_line(row, today, settings) for row in page.object_list],
        states=LIST_STATES,
        directions=DeliverableDirection.choices,
        origins=DeliverableOrigin.choices,
        people=[(str(user.pk), str(user)) for user in assignable_users(ctx, project)],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        series=series_of_project(ctx, project),
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """El Excel de la lista (spec 3.1, ⚑D30): Gestor y Consulta. Queda en la auditoría."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_export_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    filters = DeliverableFilters.from_query(request.GET)
    rows = deliverable_rows(ctx, project, filters, today)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} entregables: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence:deliverables", args=[project.pk])
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = deliverables_workbook(list(rows))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.DELIVERABLE_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"rows": count, "filters": filters.query},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"entregables-{project.code or project.name}-{today:%Y-%m-%d}",
        ".xlsx",
        fallback="entregables",
    )
    return response


@login_required(login_url="platform_login")
@require_GET
def deliverable_calendar(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """El mes de la obra (spec 3.2, ⚑D25): `?mes=AAAA-MM`; sin valor o ilegible, el de hoy."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    first = month_of(request.GET.get("mes"), today)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_calendar.html",
        view="calendar",
        month=month_calendar(ctx, project, first, today, load_settings(ctx)),
    )


ACTION_LABELS = {
    AuditAction.DELIVERABLE_CREATED: "Creado",
    AuditAction.DELIVERABLE_UPDATED: "Editado",
    AuditAction.DELIVERABLE_RESCHEDULED: "Reprogramado",
    AuditAction.DELIVERABLE_ASSIGNED: "Responsable",
    AuditAction.DELIVERABLE_SUBMITTED: "Entrega ligada",
    AuditAction.DELIVERABLE_UNLINKED: "Entrega desligada",
    AuditAction.DELIVERABLE_WAIVED: "Cerrado sin entrega",
    AuditAction.DELIVERABLE_VOIDED: "Anulado",
    AuditAction.DELIVERABLE_SERIES_CREATED: "Serie creada",
    AuditAction.DELIVERABLE_SERIES_UPDATED: "Serie editada",
    AuditAction.DELIVERABLE_SERIES_CANCELLED: "Serie cancelada",
}


def _event_detail(event: AuditEvent) -> str:
    data = event.metadata or {}
    parts: list[str] = []
    if data.get("filing_number"):
        parts.append(str(data["filing_number"]))
    if data.get("changed"):
        parts.append("Cambió " + ", ".join(EDIT_LABELS.get(n, n) for n in data["changed"]))
    if event.action == AuditAction.DELIVERABLE_ASSIGNED:
        parts.append(f"De {data.get('from_name') or 'nadie'} a {data.get('to_name') or 'nadie'}")
    if event.action == AuditAction.DELIVERABLE_RESCHEDULED:
        before, after = date.fromisoformat(data["before"]), date.fromisoformat(data["after"])
        parts.append(f"Del {before:%d/%m/%Y} al {after:%d/%m/%Y}")
    if data.get("reason"):
        parts.append(str(data["reason"]))
    return " · ".join(parts)


def _choices(
    ctx: RequestContext,
    project: Project,
    *,
    keep: Deliverable | DeliverableSeries | None = None,
    creating: bool = True,
) -> dict[str, Any]:
    """Listas de los formularios: lo activo, más lo que ya usa `keep`, y quién puede ser
    responsable (reglas de C4a)."""
    users, editable = assignee_options(
        ctx, project, current_id=keep.assignee_id if keep else None, creating=creating
    )
    entity_ids = {keep.counterpart_entity_id} if keep is not None else set()
    type_ids = {keep.expected_type_id} if keep is not None and keep.expected_type_id else set()
    return {
        "entities": scoped_qs(ctx, CorrespondenceEntity)
        .filter(Q(is_active=True) | Q(pk__in=entity_ids))
        .order_by("name"),
        "types": scoped_qs(ctx, CommunicationType)
        .filter(Q(is_active=True) | Q(pk__in=type_ids))
        .order_by("name"),
        "tasks": task_choices(ctx, project, keep.task_id if keep is not None else None),
        "assignees": users,
        "assignee_locked": not editable,
    }


def _allowed(choices: dict[str, Any], wanted: str) -> str:
    """El responsable propuesto, si quien crea puede elegirlo (⚑D6); si no, vacío."""
    return wanted if wanted and any(str(u.pk) == wanted for u in choices["assignees"]) else ""


def _new_initial(
    ctx: RequestContext, project: Project, choices: dict[str, Any], source: Communication | None
) -> dict[str, Any]:
    """Los valores por defecto (⚑D5) y, desde un oficio, lo que trae (⚑D6)."""
    default = str(default_assignee_id(ctx, project) or "")
    initial: dict[str, Any] = {
        "nonce": secrets.token_urlsafe(24),
        "direction": OUTBOUND,
        "assignee": default,
        "counterpart": str(last_counterpart_id(ctx, project) or ""),
    }
    if source is not None:
        initial.update(request_proposal(ctx, project, source))
    initial["assignee"] = _allowed(choices, initial["assignee"]) or _allowed(choices, default)
    return initial


def _source(ctx: RequestContext, project: Project, raw: str | None) -> Communication | None:
    """La comunicación de `?desde=`: de la obra (si no, 404)."""
    if not raw:
        return None
    try:
        wanted = UUID(raw)
    except ValueError as exc:
        raise Http404 from exc
    return get_communication(ctx, project, wanted)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def deliverable_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Nuevo entregable (recorrido R1) o desde una comunicación con `?desde=` (R2)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    source = _source(ctx, project, request.GET.get("desde"))
    if source is not None and source.voided_at is not None:
        messages.error(request, "La comunicación está anulada: no pide nada.")
        return redirect("correspondence:detail", project.pk, source.pk)
    choices = _choices(ctx, project)
    errors: list[str] = []
    if request.method == "POST":
        form = DeliverableForm(request.POST, **choices)
        if form.is_valid():
            try:
                found = create_deliverable(
                    ctx,
                    project,
                    form.to_data(),
                    nonce=form.cleaned_data["nonce"],
                    source_communication_id=source.pk if source is not None else None,
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, f"Entregable {found.code} creado.")
                return redirect("correspondence:deliverable", project.pk, found.pk)
    else:
        form = DeliverableForm(initial=_new_initial(ctx, project, choices, source), **choices)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_form.html",
        form=form,
        errors=errors,
        source=source,
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_detail(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    deliverable = get_deliverable(ctx, project, deliverable_id)
    today = timezone.localdate()
    state = current_state(ctx, deliverable, today)
    is_open = state in OPEN_STATES
    voided = deliverable.voided_at is not None
    closed = deliverable.waived_at is not None
    effective = effective_assignee_id(ctx, deliverable)
    can_reassign = can_reassign_correspondence(ctx, project) and not voided
    can_take = (
        not voided
        and not can_reassign
        and can_take_correspondence(ctx, Assignable(project.org_id, project.pk, effective))
    )
    can_link = can_create_deliverable(ctx, project) and not voided and not closed
    can_manage = can_manage_deliverables(ctx, project)
    history = deliverable_history(ctx, deliverable)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_detail.html",
        deliverable=deliverable,
        state=state,
        state_label=STATE_LABELS[state],
        signal=followup_signal(
            state, deliverable.due_on, today, load_settings(ctx), masculine=True
        ),
        shift=(deliverable.due_on - deliverable.baseline_due_on).days,
        task_warnings=task_warnings(deliverable),
        # Un formulario por entrega con su propio prefijo de `id` (revisión de C4b, M8); el
        # nombre del campo sigue siendo `desligar-reason`.
        submissions=[
            (link, ReasonForm(prefix="desligar", auto_id=f"id_desligar_{link.pk}_%s"))
            for link in submissions_of(ctx, deliverable)
        ],
        suggestions=filing_suggestions(ctx, project, deliverable) if can_link else [],
        assignee=deliverable.assignee if effective is not None else None,
        can_edit=can_update_deliverable(ctx, project) and not voided,
        can_link=can_link,
        can_unlink=can_manage,
        can_reschedule=is_open
        and can_reschedule_deliverable(ctx, Assignable(project.org_id, project.pk, effective)),
        can_waive=can_manage and is_open,
        can_void=can_manage and not voided and not closed,
        can_reassign=can_reassign,
        can_take=can_take and effective is None,
        can_release=can_take and effective is not None,
        assign_form=AssigneeForm(
            users=assignable_users(ctx, project), initial={"responsable": str(effective or "")}
        )
        if can_reassign
        else None,
        submit_form=SubmitForm(),
        reschedule_form=RescheduleForm(initial={"shown_due": deliverable.due_on}),
        waive_form=ReasonForm(prefix="cierre"),
        void_form=ReasonForm(prefix="anulacion"),
        reschedules=[
            (
                event,
                date.fromisoformat(event.metadata["before"]),
                date.fromisoformat(event.metadata["after"]),
            )
            for event in history
            if event.action == AuditAction.DELIVERABLE_RESCHEDULED
        ],  # fmt: skip
        history=[
            (event, ACTION_LABELS.get(event.action, event.action), _event_detail(event))
            for event in history
        ],
    )


def _refreshed(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    sent: QueryDict,
    choices: dict[str, Any],
) -> DeliverableEditForm:
    """Tras un `EditConflict` (⚑D26): conserva lo que el usuario escribió, pone lo actual en lo
    que no tocó y la nueva referencia, para poder volver a guardar (patrón del I1 de C4a)."""
    current = DeliverableEditForm.initial_for(get_deliverable(ctx, project, deliverable_id))
    values = sent.copy()
    for name in SHOWN:
        if clean_text(sent.get(name, "")) == clean_text(sent.get(f"shown_{name}", "")):
            values[name] = current[name]
        values[f"shown_{name}"] = current[name]
    form = DeliverableEditForm(values, **choices)
    form.is_valid()
    return form


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def deliverable_edit(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    deliverable = get_deliverable(ctx, project, deliverable_id)
    if not can_update_deliverable(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, project, keep=deliverable, creating=False)
    errors: list[str] = []
    if request.method == "POST":
        sent = request.POST.copy()
        form = DeliverableEditForm(sent, **choices)
        if form.is_valid():
            try:
                update_deliverable(ctx, project, deliverable.pk, form.to_edit(), shown=form.shown())
            except EditConflict as exc:
                errors = exc.errors
                form = _refreshed(ctx, project, deliverable.pk, sent, choices)
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Entregable guardado.")
                return redirect("correspondence:deliverable", project.pk, deliverable.pk)
    else:
        form = DeliverableEditForm(initial=DeliverableEditForm.initial_for(deliverable), **choices)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_edit.html",
        deliverable=deliverable,
        form=form,
        errors=errors,
    )


def _act(
    request: HttpRequest,
    project: Project,
    deliverable_id: UUID,
    action: Callable[[], object],
    success: str,
    *,
    to_pending: bool = False,
) -> HttpResponse:
    """Una acción del detalle: su mensaje y de vuelta. Un 403 o un 404 del servicio no se
    atrapan."""
    try:
        action()
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, success)
    if to_pending:
        return redirect("correspondence_org:followup")
    return redirect("correspondence:deliverable", project.pk, deliverable_id)


@login_required(login_url="platform_login")
@require_POST
def deliverable_submit(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID
) -> HttpResponse:
    """Ligar la entrega por radicado (recorrido R3, camino B)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    number = request.POST.get("filing_number", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: link_submission(ctx, project, deliverable_id, number),
        "Entrega ligada.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_unlink(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID, submission_id: UUID
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    reason = request.POST.get("desligar-reason", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: unlink_submission(ctx, project, deliverable_id, submission_id, reason),
        "Entrega desligada.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_reschedule(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID
) -> HttpResponse:
    """Reprogramar (⚑D11), con la fecha que vio (⚑D26): el Gestor o el responsable efectivo
    que es Colaborador en la obra (decisión del usuario del 2026-12-26)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    deliverable = get_deliverable(ctx, project, deliverable_id)
    if not can_reschedule_deliverable(
        ctx, Assignable(project.org_id, project.pk, effective_assignee_id(ctx, deliverable))
    ):
        raise PermissionDenied
    form = RescheduleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe la nueva fecha de entrega y el motivo.")
        return redirect("correspondence:deliverable", project.pk, deliverable_id)
    values = form.cleaned_data
    return _act(
        request,
        project,
        deliverable_id,
        lambda: reschedule(
            ctx,
            project,
            deliverable_id,
            values["new_due_on"],
            values["reason"],
            shown_due=values["shown_due"],
        ),
        "Entregable reprogramado.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_assign(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID
) -> HttpResponse:
    """Asignar (Gestor), o tomar y soltar, con las reglas de C4a. El servicio decide quién."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    to_pending = request.POST.get("volver") == "pendientes"
    action = request.POST.get("accion")
    if action in ("tomar", "soltar"):
        taking = action == "tomar"
        service = take_deliverable if taking else release_deliverable
        return _act(
            request,
            project,
            deliverable_id,
            lambda: service(ctx, project, deliverable_id),
            "El entregable quedó a tu cargo." if taking else "El entregable quedó sin responsable.",
            to_pending=to_pending,
        )
    form = AssigneeForm(request.POST, users=assignable_users(ctx, project))
    if not form.is_valid():
        messages.error(request, NOT_ASSIGNABLE)
        return redirect("correspondence:deliverable", project.pk, deliverable_id)
    user_id = form.user_id()
    return _act(
        request,
        project,
        deliverable_id,
        lambda: assign_deliverable(ctx, project, deliverable_id, user_id),
        "Responsable asignado." if user_id else "El entregable quedó sin responsable.",
        to_pending=to_pending,
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_waive(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    reason = request.POST.get("cierre-reason", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: waive_deliverable(ctx, project, deliverable_id, reason),
        "Entregable cerrado sin entrega.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_void(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    reason = request.POST.get("anulacion-reason", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: void_deliverable(ctx, project, deliverable_id, reason),
        "Entregable anulado.",
    )


CAPPED = (
    "La serie llega hasta el {last:%d/%m/%Y}: SUNO crea como mucho {limit} entregas y 24 meses "
    "de una vez. Para las siguientes, crea otra serie más adelante."
)


def _series_initial(series: DeliverableSeries) -> dict[str, Any]:
    data = data_of(series)
    return {
        "title": data.title,
        "counterpart": str(data.counterpart_entity_id),
        "direction": data.direction,
        "interval": data.interval,
        "frequency": data.frequency,
        "start_on": data.start_on,
        "end_on": data.end_on,
        "count": data.count,
        "last_day": data.last_day,
        "adjust": data.adjust,
        "assignee": str(data.assignee_id or ""),
        "description": data.description,
        "contract_reference": data.contract_reference,
        "expected_type": str(data.expected_type_id or ""),
        "task": str(data.task_id or ""),
        "shown_version": series.updated_at.isoformat(),
    }


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def series_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Nueva serie (recorrido R5): "Ver fechas" y después "Crear las N entregas" (spec 3.4)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, project)
    today = timezone.localdate()
    errors: list[str] = []
    notice = ""
    preview = None
    if request.method == "POST":
        sent = request.POST.copy()
        action = sent.get("accion", "")
        form = SeriesForm(sent, **choices)
        if form.is_valid():
            data = form.to_data()
            try:
                preview = preview_series(data, today)
                if action == "crear" and form.cleaned_data["previewed"] == fingerprint(data):
                    series, planned = create_series(
                        ctx, project, data, nonce=form.cleaned_data["nonce"]
                    )
                    messages.success(
                        request,
                        f"Serie creada: {len(planned.dates)} entregas, del "
                        f"{planned.dates[0]:%d/%m/%Y} al {planned.dates[-1]:%d/%m/%Y}.",
                    )
                    if planned.capped:
                        messages.warning(
                            request, CAPPED.format(last=planned.dates[-1], limit=MAX_OCCURRENCES)
                        )
                    return redirect("correspondence:series", project.pk, series.pk)
                if action == "crear":
                    notice = "Cambiaste algo después de ver las fechas: revísalas y vuelve a crear."
                sent["previewed"] = fingerprint(data)
                form = SeriesForm(sent, **choices)
                form.is_valid()
            except CorrespondenceRejected as exc:
                errors = exc.errors
                preview = None
    else:
        form = SeriesForm(
            initial={
                "nonce": secrets.token_urlsafe(24),
                "direction": OUTBOUND,
                "interval": 1,
                "adjust": NEXT,
                "assignee": _allowed(choices, str(default_assignee_id(ctx, project) or "")),
                "counterpart": str(last_counterpart_id(ctx, project) or ""),
            },
            **choices,
        )
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/series_form.html",
        form=form,
        errors=errors,
        notice=notice,
        preview=preview,
        capped=CAPPED.format(last=preview.dates[-1], limit=MAX_OCCURRENCES)
        if preview is not None and preview.capped
        else "",
        editing=False,
    )


@login_required(login_url="platform_login")
@require_GET
def series_detail(request: HttpRequest, project_id: UUID, series_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    series = get_series(ctx, project, series_id)
    today = timezone.localdate()
    settings = load_settings(ctx)
    rows = with_deliverable_state(
        ctx, scoped_qs(ctx, Deliverable).filter(series=series), today
    ).order_by("due_on", "code")
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/series_detail.html",
        series=series,
        rows=[
            (
                row,
                STATE_LABELS[str(getattr(row, "state", ""))],
                followup_signal(
                    str(getattr(row, "state", "")), row.due_on, today, settings, masculine=True
                ),
            )
            for row in rows
        ],  # fmt: skip
        frequency=dict(FREQUENCY_LABELS)[series.frequency],
        can_change=can_manage_deliverables(ctx, project) and series.cancelled_at is None,
        cancel_form=ReasonForm(prefix="cancelar"),
    )


def _change_text(change: SeriesChange) -> str:
    text = (
        f"Serie guardada: {change.moved} entrega(s) con la nueva fecha, {change.added} nueva(s) y "
        f"{change.voided} anulada(s)."
    )
    if change.kept:
        text += (
            f" {change.kept} no se tocaron porque se cambiaron a mano, ya tienen entrega o están "
            "cerradas: revísalas."
        )
    return text


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def series_edit(request: HttpRequest, project_id: UUID, series_id: UUID) -> HttpResponse:
    """Editar la serie (spec 1.3, ⚑D15): el Gestor. Solo cambian las entregas libres."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    series = get_series(ctx, project, series_id)
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    if series.cancelled_at is not None:
        messages.error(request, "La serie está cancelada: no se edita.")
        return redirect("correspondence:series", project.pk, series.pk)
    choices = _choices(ctx, project, keep=series, creating=False)
    errors: list[str] = []
    if request.method == "POST":
        sent = request.POST.copy()
        form = SeriesForm(sent, editing=True, **choices)
        if form.is_valid():
            try:
                change = update_series(
                    ctx,
                    project,
                    series.pk,
                    form.to_data(),
                    shown_version=form.cleaned_data["shown_version"],
                )
            except EditConflict as exc:
                errors = exc.errors
                sent["shown_version"] = get_series(ctx, project, series.pk).updated_at.isoformat()
                form = SeriesForm(sent, editing=True, **choices)
                form.is_valid()
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, _change_text(change))
                return redirect("correspondence:series", project.pk, series.pk)
    else:
        form = SeriesForm(initial=_series_initial(series), editing=True, **choices)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/series_form.html",
        form=form,
        errors=errors,
        notice="",
        preview=None,
        capped="",
        editing=True,
        series=series,
    )


@login_required(login_url="platform_login")
@require_POST
def series_cancel(request: HttpRequest, project_id: UUID, series_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    series = get_series(ctx, project, series_id)
    reason = request.POST.get("cancelar-reason", "")
    try:
        voided = cancel_series(ctx, project, series.pk, reason)
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, f"Serie cancelada: {voided} entrega(s) futura(s) anulada(s).")
    return redirect("correspondence:series", project.pk, series.pk)


@login_required(login_url="platform_login")
@require_POST
def fulfil(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    """ "Es la entrega de" (recorrido R3, camino A, ⚑D7): la comunicación cumple el entregable
    elegido. Solo se aceptan los que la página ofrecía."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    form = FulfilForm(request.POST, options=fulfilment_options(ctx, project, communication))
    if not form.is_valid():
        messages.error(request, "Elige el entregable que cumple esta comunicación.")
        return redirect("correspondence:detail", project.pk, communication.pk)
    deliverable_id = UUID(form.cleaned_data["entregable"])
    try:
        link_submission(ctx, project, deliverable_id, communication.filing_number)
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, "Marcado como entregado.")
    return redirect("correspondence:detail", project.pk, communication.pk)
