"""Pestaña "Correspondencia" de la obra (correspondencia C1, spec 5).

Acceso: `get_correspondence_project` (404 sin la sección o sin alcance, RD-11); cada acción pide
su política (403). Formularios sin JavaScript (ADR-0020, ⚑D11).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationFile,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Direction,
    Project,
    ProjectCommunicationTerm,
)
from suno.core.policies import (
    can_close_correspondence,
    can_create_correspondence,
    can_create_deliverable,
    can_export_correspondence,
    can_extend_correspondence,
    can_link_correspondence,
    can_manage_correspondence_terms,
    can_reassign_correspondence,
    can_take_correspondence,
    can_update_correspondence,
    can_void_correspondence,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _project_context, _render

from .access import get_communication, get_correspondence_project, readable_projects
from .assignees import (
    NOT_ASSIGNABLE,
    Assignable,
    assignable_users,
    assignee_options,
    default_assignee_id,
    effective_assignee_id,
)
from .catalog import (
    clear_project_term,
    effective_prefix,
    resolve_term,
    set_prefix,
    set_project_term,
)
from .common import REPEATED_ID, CorrespondenceRejected
from .deadlines import ResolvedTerm, term_text
from .deliverable_forms import FulfilForm
from .deliverable_queries import deliverables_of, fulfilment_options
from .export import MAX_EXPORT_ROWS, register_workbook
from .files import download_url, load_upload, sign_upload, stage_original
from .followup import (
    assign,
    exceeded_cap,
    extend,
    extension_cap,
    release,
    set_project_settings,
    take,
)
from .followup_queries import load_settings
from .followup_rules import followup_signal
from .forms import (
    AssigneeForm,
    CommunicationForm,
    ExtendForm,
    LinkForm,
    PrefixForm,
    ReasonForm,
    TermForm,
    UploadForm,
)
from .mail_inbox import get_message, inbox_count, mail_origin, staged_from_message
from .prefill import prefill
from .queries import (
    ACTION_LABELS,
    PAGE_SIZE,
    RegisterFilters,
    counterpart,
    dashboard,
    history,
    links_of,
    recipients_of,
    register_rows,
)
from .services import (
    EditConflict,
    Shown,
    attach_original,
    close_without_response,
    current_state,
    link_response,
    register_communication,
    unlink_response,
    update_communication,
    void_communication,
)
from .states import INBOUND, OBLIGATION_LABELS, OPEN_STATES, OUTBOUND, STATE_LABELS, obligation

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _context(ctx: RequestContext, project: Project) -> dict[str, Any]:
    """Lo común de las páginas de la pestaña. Claves propias: `_project_context` ya usa
    `can_export` y `can_manage` para el cronograma."""
    return {
        **_project_context(ctx, project),
        "tab": "correspondence",
        "header_cut": timezone.localdate(),
        "can_create_correspondence": can_create_correspondence(ctx, project),
        "can_export_correspondence": can_export_correspondence(ctx, project),
        "can_manage_terms": can_manage_correspondence_terms(ctx, project),
        "inbox_count": inbox_count(ctx, project),
    }


@login_required(login_url="platform_login")
@require_GET
def register_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    filters = RegisterFilters.from_query(request.GET)
    page = Paginator(register_rows(ctx, project, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    followup_settings = load_settings(ctx)
    rows = []
    for row in page.object_list:
        state = str(getattr(row, "state", ""))
        signal = followup_signal(state, row.response_due_on, today, followup_settings)
        assignee = row.assignee if getattr(row, "fu_assignee", None) else None
        rows.append((row, counterpart(row), state, STATE_LABELS[state], signal, assignee))
    return _render(
        request,
        ctx,
        "suno/correspondence/list.html",
        {
            **_context(ctx, project),
            "sub": "list",
            "board": dashboard(ctx, project, today),
            "filters": filters,
            "page": page,
            "rows": rows,
            "state_labels": STATE_LABELS,
            "types": scoped_qs(ctx, CommunicationType).order_by("name"),
            "entities": scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
            "directions": Direction.choices,
            "people": [(str(user.pk), str(user)) for user in assignable_users(ctx, project)],
        },
    )


@login_required(login_url="platform_login")
@require_GET
def export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_export_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    filters = RegisterFilters.from_query(request.GET)
    rows = register_rows(ctx, project, filters, today)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} comunicaciones: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = f"/plataforma/proyectos/{project.pk}/correspondencia/"
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = register_workbook(list(rows))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"rows": count, "filters": filters.query},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"correspondencia-{project.code or project.name}-{today:%Y-%m-%d}",
        ".xlsx",
        fallback="correspondencia",
    )
    return response


FIELD_LABELS = {
    "type_id": "tipo",
    "subject": "asunto",
    "summary": "resumen",
    "document_date": "fecha del documento",
    "received_on": "fecha de recibo o envío",
    "sender_entity_id": "remitente",
    "sender_contact_id": "contacto remitente",
    "external_reference": "referencia externa",
    "source_url": "enlace",
    "requires_response": "respuesta requerida",
    "response_due_on": "fecha límite",
}


def _choices(
    ctx: RequestContext, project: Project, keep: Communication | None = None
) -> dict[str, Any]:
    """Listas del formulario: lo activo, más lo que la comunicación ya usa (al editar), y quién
    puede ser responsable (C4a)."""
    users, editable = assignee_options(
        ctx,
        project,
        current_id=keep.assignee_id if keep is not None else None,
        creating=keep is None,
    )
    type_id = keep.type_id if keep is not None else None
    entity_ids: set[Any] = set()
    contact_ids: set[Any] = set()
    if keep is not None:
        entities, contacts = recipients_of(ctx, keep)
        entity_ids = {link.entity_id for link in entities} | {keep.sender_entity_id}
        contact_ids = {link.contact_id for link in contacts} | {keep.sender_contact_id}
    return {
        "assignees": users,
        "assignee_locked": not editable,
        "types": scoped_qs(ctx, CommunicationType)
        .filter(Q(is_active=True) | Q(pk=type_id))
        .order_by("name"),
        "entities": scoped_qs(ctx, CorrespondenceEntity)
        .filter(Q(is_active=True) | Q(pk__in=entity_ids - {None}))
        .order_by("name"),
        "contacts": scoped_qs(ctx, CorrespondenceContact)
        .select_related("entity")
        .filter(Q(is_active=True, entity__is_active=True) | Q(pk__in=contact_ids - {None}))
        .order_by("entity__name", "name"),
    }


def _numbered(
    ctx: RequestContext, communication: Communication
) -> list[tuple[int, CommunicationFile]]:
    """Original primero (número 0) y los anexos numerados desde 1 (para el nombre de descarga)."""
    rows = sorted(
        scoped_qs(ctx, CommunicationFile).filter(communication=communication),
        key=lambda f: (f.role != "original", f.created_at, f.file_name),
    )
    numbered: list[tuple[int, CommunicationFile]] = []
    count = 0
    for item in rows:
        if item.role == "original":
            numbered.append((0, item))
        else:
            count += 1
            numbered.append((count, item))
    return numbered


def _event_detail(event: AuditEvent) -> str:
    data = event.metadata or {}
    parts: list[str] = []
    if data.get("code"):
        parts.append(str(data["code"]))
    if data.get("response"):
        parts.append(f"{data.get('request')} respondida por {data['response']}")
    if data.get("changed"):
        parts.append("Cambió " + ", ".join(FIELD_LABELS.get(n, n) for n in data["changed"]))
    if event.action == AuditAction.COMMUNICATION_ASSIGNED:
        parts.append(f"De {data.get('from_name') or 'nadie'} a {data.get('to_name') or 'nadie'}")
    if event.action == AuditAction.COMMUNICATION_EXTENDED and data.get("after"):
        parts.append(f"Nueva fecha límite: {date.fromisoformat(data['after']):%d/%m/%Y}")
    if data.get("reason"):
        parts.append(str(data["reason"]))
    if data.get("files"):
        parts.append(f"{data['files']} soporte(s)")
    return " · ".join(parts)


@login_required(login_url="platform_login")
@require_GET
def detail(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    today = timezone.localdate()
    state = current_state(ctx, communication, today)
    answers_to, answered_by = links_of(ctx, communication)
    entities, contacts = recipients_of(ctx, communication)
    numbered = _numbered(ctx, communication)
    voided = communication.voided_at is not None
    has_original = any(item.role == "original" for _, item in numbered)
    effective = effective_assignee_id(ctx, communication)
    can_reassign = can_reassign_correspondence(ctx, project) and not voided
    can_take = (
        not voided
        and not can_reassign
        and can_take_correspondence(ctx, Assignable(project.org_id, project.pk, effective))
    )
    can_extend = (
        can_extend_correspondence(ctx, project)
        and communication.direction == INBOUND
        and state in OPEN_STATES
    )
    requested, fulfilled = deliverables_of(ctx, communication)
    can_add_deliverable = can_create_deliverable(ctx, project) and not voided
    linked = {link.deliverable_id for link in fulfilled}
    options = (
        [d for d in fulfilment_options(ctx, project, communication) if d.pk not in linked]
        if can_add_deliverable
        else []
    )
    return _render(
        request,
        ctx,
        "suno/correspondence/detail.html",
        {
            **_context(ctx, project),
            "sub": "",
            "communication": communication,
            "state": state,
            "state_label": STATE_LABELS[state],
            "obligation": (
                OBLIGATION_LABELS[obligation(communication.direction)]
                if communication.requires_response
                else ""
            ),
            "entities": entities,
            "contacts": contacts,
            "files": numbered,
            "answers_to": answers_to,
            "answered_by": answered_by,
            # C4b (⚑D7, ⚑D29): lo que pide y lo que cumple esta comunicación.
            "deliverables_requested": requested,
            "deliverables_fulfilled": fulfilled,
            "can_add_deliverable": can_add_deliverable,
            "fulfil_form": FulfilForm(options=options) if options else None,
            "history": [
                (event, ACTION_LABELS.get(event.action, event.action), _event_detail(event))
                for event in history(ctx, communication)
            ],
            "mail_origin": mail_origin(ctx, communication),
            "can_edit": can_update_correspondence(ctx, project) and not voided,
            "can_link": (
                can_link_correspondence(ctx, project)
                and communication.requires_response
                and not voided
            ),
            "can_unlink": can_void_correspondence(ctx, project),
            "can_close": can_close_correspondence(ctx, project) and state in OPEN_STATES,
            "can_void": can_void_correspondence(ctx, project) and not voided,
            "can_add_original": (
                can_update_correspondence(ctx, project) and not voided and not has_original
            ),
            "link_form": LinkForm(),
            "close_form": ReasonForm(prefix="cierre"),
            "void_form": ReasonForm(prefix="anulacion"),
            "upload_form": UploadForm(),
            "signal": followup_signal(
                state, communication.response_due_on, today, load_settings(ctx)
            ),
            "assignee": communication.assignee if effective is not None else None,
            "can_reassign": can_reassign,
            "can_take": can_take and effective is None,
            "can_release": can_take and effective is not None,
            "assign_form": AssigneeForm(
                users=assignable_users(ctx, project), initial={"responsable": str(effective or "")}
            )
            if can_reassign
            else None,
            "can_extend": can_extend,
            "extension_cap": extension_cap(ctx, project, communication) if can_extend else None,
            "extend_form": ExtendForm(),
        },
    )


def _initial(ctx: RequestContext, communication: Communication) -> dict[str, Any]:
    entities, contacts = recipients_of(ctx, communication)
    assignee = str(effective_assignee_id(ctx, communication) or "")
    return {
        "type": str(communication.type_id),
        "subject": communication.subject,
        "summary": communication.summary,
        "document_date": communication.document_date,
        "received_on": communication.received_on,
        "sender_entity": str(communication.sender_entity_id or ""),
        "sender_contact": str(communication.sender_contact_id or ""),
        "primary_recipient": next((str(e.entity_id) for e in entities if e.is_primary), ""),
        "to_entities": [str(e.entity_id) for e in entities if e.role == "to" and not e.is_primary],
        "cc_entities": [str(e.entity_id) for e in entities if e.role == "cc"],
        "to_contacts": [str(c.contact_id) for c in contacts if c.role == "to"],
        "cc_contacts": [str(c.contact_id) for c in contacts if c.role == "cc"],
        "external_reference": communication.external_reference,
        "source_url": communication.source_url,
        "requires_response": communication.requires_response,
        "response_due_on": communication.response_due_on,
        "assignee": assignee,
        "shown_due": communication.response_due_on.isoformat()
        if communication.response_due_on
        else "",
        "shown_assignee": assignee,
    }


def _shown(sent: Mapping[str, str]) -> Shown:
    """Los ocultos del formulario. Si faltan o no se entienden cuentan como "nada": si la
    comunicación tiene fecha o responsable, se avisa en vez de pisarlos."""
    try:
        due = date.fromisoformat(sent.get("shown_due", ""))
    except ValueError:
        due = None
    try:
        assignee = UUID(sent.get("shown_assignee", ""))
    except ValueError:
        assignee = None
    return Shown(due=due, assignee_id=assignee)


def _refreshed(
    ctx: RequestContext, project: Project, communication_id: UUID, sent: QueryDict
) -> CommunicationForm:
    """El formulario tras un `EditConflict`: conserva lo escrito, pone los valores actuales en lo
    que el usuario no había tocado y la nueva referencia, para poder volver a guardar."""
    current = get_communication(ctx, project, communication_id)
    initial = _initial(ctx, current)
    values = sent.copy()
    if sent.get("response_due_on", "") == sent.get("shown_due", ""):
        values["response_due_on"] = initial["shown_due"]
    if sent.get("assignee", "") == sent.get("shown_assignee", ""):
        values["assignee"] = initial["assignee"]
    values["shown_due"] = initial["shown_due"]
    values["shown_assignee"] = initial["shown_assignee"]
    form = CommunicationForm(
        values, initial=initial, editing=True, **_choices(ctx, project, keep=current)
    )
    form.is_valid()
    return form


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def edit(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, project, keep=communication)
    errors: list[str] = []
    initial = _initial(ctx, communication)
    if request.method == "POST":
        sent = request.POST.copy()
        shown = _shown(sent)
        # Un campo fijo no viaja: sin él, el usuario no tocó el responsable (⚑D22).
        assign = sent.get("assignee", sent.get("shown_assignee", "")) != sent.get(
            "shown_assignee", ""
        )
        if not assign:
            # Lo que vio puede ya no estar en la lista (perdió el acceso): no es error suyo.
            sent["assignee"] = initial["assignee"]
        form = CommunicationForm(sent, initial=initial, editing=True, **choices)
        if form.is_valid():
            try:
                saved = update_communication(
                    ctx,
                    project,
                    communication.pk,
                    form.to_data(direction=communication.direction),
                    assign=assign,
                    shown=shown,
                )
            except EditConflict as exc:
                errors = exc.errors
                form = _refreshed(ctx, project, communication.pk, sent)
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Comunicación guardada.")
                cap = exceeded_cap(ctx, project, saved)
                if cap is not None:
                    messages.warning(
                        request, f"La fecha límite pasa del tope de la Ley 1755 ({cap:%d/%m/%Y})."
                    )
                return redirect("correspondence:detail", project.pk, saved.pk)
    else:
        form = CommunicationForm(initial=initial, editing=True, **choices)
    return _render(
        request,
        ctx,
        "suno/correspondence/edit.html",
        {**_context(ctx, project), "sub": "", "communication": communication, "form": form,
         "errors": errors},
    )  # fmt: skip


def _act(
    request: HttpRequest,
    project: Project,
    communication_id: UUID,
    action: Callable[[], object],
    success: str,
    *,
    to_pending: bool = False,
) -> HttpResponse:
    """Una acción del detalle: su mensaje y de vuelta al detalle. Un 403 o un 404 del servicio
    no se atrapan."""
    try:
        action()
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, success)
    if to_pending:
        return redirect("correspondence_org:followup")
    return redirect("correspondence:detail", project.pk, communication_id)


@login_required(login_url="platform_login")
@require_POST
def link(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    number = request.POST.get("filing_number", "")
    return _act(
        request,
        project,
        communication_id,
        lambda: link_response(ctx, project, communication_id, number),
        "Respuesta ligada.",
    )


@login_required(login_url="platform_login")
@require_POST
def unlink(
    request: HttpRequest, project_id: UUID, communication_id: UUID, link_id: UUID
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    return _act(
        request,
        project,
        communication_id,
        lambda: unlink_response(ctx, project, link_id),
        "Vínculo quitado.",
    )


@login_required(login_url="platform_login")
@require_POST
def close(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    reason = request.POST.get("cierre-reason", "")
    return _act(
        request,
        project,
        communication_id,
        lambda: close_without_response(ctx, project, communication_id, reason),
        "Comunicación cerrada sin respuesta.",
    )


@login_required(login_url="platform_login")
@require_POST
def void(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    reason = request.POST.get("anulacion-reason", "")
    return _act(
        request,
        project,
        communication_id,
        lambda: void_communication(ctx, project, communication_id, reason),
        "Comunicación anulada.",
    )


@login_required(login_url="platform_login")
@require_POST
def assign_view(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    """Asignar (Gestor), o tomar y soltar (C4a, spec 2). El servicio decide quién puede."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    to_pending = request.POST.get("volver") == "pendientes"
    action = request.POST.get("accion")
    if action in ("tomar", "soltar"):
        taking = action == "tomar"
        service = take if taking else release
        return _act(
            request,
            project,
            communication.pk,
            lambda: service(ctx, project, communication.pk),
            "La comunicación quedó a tu cargo."
            if taking
            else "La comunicación quedó sin responsable.",
            to_pending=to_pending,
        )
    form = AssigneeForm(request.POST, users=assignable_users(ctx, project))
    if not form.is_valid():
        messages.error(request, NOT_ASSIGNABLE)
        return redirect("correspondence:detail", project.pk, communication.pk)
    user_id = form.user_id()
    return _act(
        request,
        project,
        communication.pk,
        lambda: assign(ctx, project, communication.pk, user_id),
        "Responsable asignado." if user_id else "La comunicación quedó sin responsable.",
        to_pending=to_pending,
    )


@login_required(login_url="platform_login")
@require_POST
def extend_view(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    """Prórroga de la Ley 1755 (C4a, spec 1.4): solo el Gestor."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    if not can_extend_correspondence(ctx, project):
        raise PermissionDenied
    form = ExtendForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe la nueva fecha límite y el motivo de la prórroga.")
        return redirect("correspondence:detail", project.pk, communication.pk)
    values = form.cleaned_data
    return _act(
        request,
        project,
        communication.pk,
        lambda: extend(
            ctx,
            project,
            communication.pk,
            values["new_due_on"],
            values["reason"],
            values.get("notice") or "",
        ),
        "Comunicación prorrogada. Informa a la contraparte el motivo y la nueva fecha.",
    )


@login_required(login_url="platform_login")
@require_POST
def original(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_communication(ctx, project, communication_id)
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    form = UploadForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Elige el archivo original.")
        return redirect("correspondence:detail", project.pk, communication_id)
    upload = form.cleaned_data["archivo"]

    def store() -> object:
        staged = stage_original(upload, upload.name or "original")
        return attach_original(ctx, project, communication_id, staged.files)

    return _act(request, project, communication_id, store, "Original guardado.")


@login_required(login_url="platform_login")
@require_GET
def file(
    request: HttpRequest, project_id: UUID, communication_id: UUID, file_id: UUID
) -> HttpResponse:
    """URL prefirmada (como el soporte del libro de la 6a); `local://` se arma a mano."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    found = next(((n, f) for n, f in _numbered(ctx, communication) if f.pk == file_id), None)
    if found is None:
        raise Http404
    url = download_url(ctx, project, communication, found[1], found[0])
    scheme = urlsplit(url).scheme
    if scheme == "local":
        response = HttpResponse(status=302)
        response["Location"] = url
        return response
    if scheme == "https" or (scheme == "http" and settings.DEBUG):
        return redirect(url)
    raise Http404


NEW_TEMPLATE = "suno/correspondence/new.html"
RECALCULATED = "Revisa la fecha límite recalculada y radica de nuevo."


def _proposal(
    ctx: RequestContext, project: Project, values: Mapping[str, Any]
) -> ResolvedTerm | None:
    """El plazo que aplica a lo que trae el formulario, si ya hay sentido, tipo y fecha."""
    direction = values.get("direction")
    type_id = values.get("type")
    received = values.get("received_on")
    if direction not in (INBOUND, OUTBOUND) or not type_id or received is None:
        return None
    kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
    if kind is None:
        return None
    entity_id = (
        values.get("sender_entity") if direction == INBOUND else values.get("primary_recipient")
    )
    entity = (
        scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id).first() if entity_id else None
    )
    return resolve_term(ctx, project, kind, str(direction), entity)


def _proposed_due(term: ResolvedTerm, received: date | None) -> date | None:
    """La fecha límite propuesta; ninguna si la fecha de recibo es futura o tan lejana que el
    calendario no alcanza (`9999-12-31` daba 500; regresión de la revisión de C1)."""
    if received is None or received > timezone.localdate():
        return None
    try:
        return term.due(received)
    except (ValueError, OverflowError):
        return None


def _recalculated(
    form: CommunicationForm, term: ResolvedTerm | None
) -> tuple[dict[str, Any], bool]:
    """⚑D11: valores para volver a pintar el formulario. Lo no editado a mano (igual a la
    última propuesta) toma la propuesta nueva. Devuelve también si algo cambió."""
    values = form.cleaned_data
    initial = {name: values[name] for name in form.fields if name in values}
    if term is None:
        return initial, False
    received = values.get("received_on")
    # Sin propuesta previa, la referencia es la casilla tal como se pintó (sin marcar): marcarla
    # es una decisión del usuario y se respeta (regresión de la revisión de C1).
    proposed = values.get("proposed_requires") or "0"
    requires_now = bool(values.get("requires_response"))
    requires_edited = requires_now != (proposed == "1")
    new_requires = requires_now if requires_edited else term.requires_response
    proposal_due = _proposed_due(term, received)
    new_due = proposal_due if new_requires else None
    due_edited = values.get("response_due_on") != values.get("proposed_due")
    changed = False
    if not requires_edited and requires_now != new_requires:
        initial["requires_response"] = new_requires
        changed = True
    if not due_edited and values.get("response_due_on") != new_due:
        initial["response_due_on"] = new_due
        changed = True
    initial["proposed_requires"] = "1" if term.requires_response else "0"
    initial["proposed_due"] = proposal_due
    return initial, changed


def _staged_names(ctx: RequestContext, project: Project, token: str | None) -> list[str]:
    if not token:
        return []
    try:
        return [item.name for item in load_upload(ctx, project, token).files]
    except CorrespondenceRejected:
        return []


def _new_form(
    request: HttpRequest,
    ctx: RequestContext,
    project: Project,
    form: CommunicationForm,
    **extra: Any,
) -> HttpResponse:
    token = form["token"].value() if "token" in form.fields else None
    return _render(
        request,
        ctx,
        NEW_TEMPLATE,
        {
            **_context(ctx, project),
            "sub": "new",
            "form": form,
            "staged": extra.pop("staged", None) or _staged_names(ctx, project, token),
            **extra,
        },
    )


def _default_assignee(ctx: RequestContext, project: Project) -> str:
    """El responsable por defecto de la obra, para el valor inicial (C4a, spec 1.2)."""
    return str(default_assignee_id(ctx, project) or "")


def _uploaded(
    request: HttpRequest, ctx: RequestContext, project: Project, choices: dict[str, Any]
) -> HttpResponse:
    upload_form = UploadForm(request.POST, request.FILES)
    page = {**_context(ctx, project), "sub": "new", "upload_form": upload_form}
    if not upload_form.is_valid():
        return _render(request, ctx, NEW_TEMPLATE, page)
    upload = upload_form.cleaned_data["archivo"]
    try:
        staged = stage_original(upload, upload.name or "original")
    except CorrespondenceRejected as exc:
        return _render(request, ctx, NEW_TEMPLATE, {**page, "errors": exc.errors})
    initial, notes = prefill(ctx, staged, readable_projects(ctx))
    today = timezone.localdate()
    initial.setdefault("document_date", today)
    initial.setdefault("received_on", today)
    message_id = staged.parsed.message_id if staged.parsed is not None else ""
    initial["assignee"] = _default_assignee(ctx, project)
    initial["token"] = sign_upload(ctx, project, staged.files, message_id=message_id)
    form = CommunicationForm(initial=initial, **choices)
    return _new_form(
        request, ctx, project, form, notes=notes, staged=[item.name for item in staged.files]
    )


def _from_mail(
    request: HttpRequest,
    ctx: RequestContext,
    project: Project,
    choices: dict[str, Any],
    message_id: str,
) -> HttpResponse:
    """C2: "Radicar" desde la bandeja. El formulario de C1 prellenado con lo que guardó la
    ingesta, el sentido de la carpeta, la propuesta y el `.eml` ya ligado (⚑D16)."""
    try:
        message = get_message(ctx, UUID(message_id))
    except ValueError as exc:
        raise Http404 from exc
    page = {**_context(ctx, project), "sub": "new", "upload_form": UploadForm()}
    try:
        staged = staged_from_message(message)
    except CorrespondenceRejected as exc:
        return _render(request, ctx, NEW_TEMPLATE, {**page, "errors": exc.errors})
    initial, notes = prefill(ctx, staged, readable_projects(ctx))
    today = timezone.localdate()
    initial.setdefault("document_date", today)
    initial.setdefault("received_on", today)
    initial["direction"] = INBOUND if message.folder_role == "inbox" else OUTBOUND
    if message.proposed_type_id:
        initial["type"] = str(message.proposed_type_id)
    if message.proposed_response_to_id:
        # El hilo que no se radicó solo (remitente sin verificar): la respuesta queda ligada al
        # radicarlo (revisión de C2).
        answered = message.proposed_response_to
        if answered is not None and answered.project_id == project.pk:
            initial["responds_to"] = answered.filing_number
            notes.insert(0, f"Responde a {answered.filing_number}: revisa el remitente.")
    if message.folder_role == "sent":
        # El remitente de un enviado es la propia empresa: no es una parte del directorio.
        initial.pop("sender_entity", None)
        initial.pop("sender_contact", None)
        notes = [note for note in notes if not note.startswith("El remitente")]
    initial["assignee"] = _default_assignee(ctx, project)
    initial["token"] = sign_upload(
        ctx, project, staged.files, message_id=message.message_id, mail_message=str(message.pk)
    )
    if message.repeat_number:
        notes.insert(0, REPEATED_ID)
    folder = "Recibidos" if message.folder_role == "inbox" else "Enviados"
    notes.insert(0, f"Viene de la bandeja: {message.account.address} · {folder}.")
    form = CommunicationForm(initial=initial, **choices)
    return _new_form(
        request, ctx, project, form, notes=notes, staged=[item.name for item in staged.files]
    )


def _shown_baseline(form: CommunicationForm, choices: Mapping[str, Any]) -> CommunicationForm:
    """Un formulario con errores se vuelve a pintar con lo que mandó el usuario. Si todavía no
    había propuesta, lo que ve pasa a ser la referencia: cambiar la casilla o la fecha después es
    una decisión suya y el siguiente "Radicar" no la sobrescribe (regresión de la revisión de
    C1)."""
    if form.data.get("proposed_requires"):
        return form
    data = form.data.copy()
    data["proposed_requires"] = "1" if form.data.get("requires_response") else "0"
    data["proposed_due"] = form.data.get("response_due_on", "")
    again = CommunicationForm(data, **choices)
    again.is_valid()
    return again


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_create_correspondence(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, project)
    if request.method == "GET":
        if request.GET.get("correo"):
            return _from_mail(request, ctx, project, choices, request.GET["correo"])
        if request.GET.get("blanco") != "1":
            return _render(
                request,
                ctx,
                NEW_TEMPLATE,
                {**_context(ctx, project), "sub": "new", "upload_form": UploadForm()},
            )
        today = timezone.localdate()
        initial = {
            "token": sign_upload(ctx, project),
            "document_date": today,
            "received_on": today,
            "assignee": _default_assignee(ctx, project),
        }
        return _new_form(request, ctx, project, CommunicationForm(initial=initial, **choices))
    action = request.POST.get("accion", "")
    if action == "subir":
        return _uploaded(request, ctx, project, choices)
    form = CommunicationForm(request.POST, **choices)
    valid = form.is_valid()
    term = _proposal(ctx, project, form.cleaned_data)
    initial, changed = _recalculated(form, term)
    if action == "recalcular" or (valid and changed):
        again = CommunicationForm(initial=initial, **choices)
        notice = "" if action == "recalcular" else RECALCULATED
        return _new_form(request, ctx, project, again, term=term, notice=notice)
    if not valid:
        return _new_form(request, ctx, project, _shown_baseline(form, choices), term=term)
    try:
        communication = register_communication(
            ctx, project, form.to_data(), form.cleaned_data["token"]
        )
    except CorrespondenceRejected as exc:
        return _new_form(request, ctx, project, form, term=term, errors=exc.errors)
    messages.success(request, f"Comunicación radicada con el número {communication.filing_number}.")
    return redirect("correspondence:detail", project.pk, communication.pk)


def _save_settings(request: HttpRequest, ctx: RequestContext, project: Project) -> None:
    action = request.POST.get("accion", "")
    try:
        if action == "prefijo":
            set_prefix(ctx, project, request.POST.get("prefix", ""))
            messages.success(request, "Prefijo guardado.")
            return
        if action == "responsable":
            assignee_form = AssigneeForm(request.POST, users=assignable_users(ctx, project))
            if not assignee_form.is_valid():
                messages.error(request, NOT_ASSIGNABLE)
                return
            set_project_settings(ctx, project, assignee_form.user_id())
            messages.success(request, "Responsable por defecto guardado.")
            return
        if action not in ("plazo", "quitar"):
            return
        form = TermForm(request.POST, prefix=request.POST.get("fila", ""))
        if not form.is_valid():
            messages.error(request, "Revisa el plazo: los días van de 1 a 120.")
            return
        values = form.cleaned_data
        if action == "quitar":
            clear_project_term(ctx, project, values["type_id"])
            messages.success(request, "La obra usa el plazo de la organización.")
            return
        requires = bool(values["requires_response"])
        set_project_term(
            ctx,
            project,
            values["type_id"],
            requires_response=requires,
            days=values["days"] if requires else None,
            kind=values["kind"],
        )
        messages.success(request, "Plazo de la obra guardado.")
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def settings_page(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    if request.method == "POST":
        _save_settings(request, ctx, project)
        return redirect("correspondence:settings", project.pk)
    project.refresh_from_db(fields=["correspondence_prefix"])
    terms = {
        term.type_id: term
        for term in scoped_qs(ctx, ProjectCommunicationTerm).filter(project=project)
    }
    rows = []
    for kind in scoped_qs(ctx, CommunicationType).filter(is_active=True).order_by("name"):
        term = terms.get(kind.pk)
        source: Any = term if term is not None else kind
        rows.append(
            {
                "type": kind,
                "organization": term_text(
                    kind.requires_response, kind.response_days, kind.response_day_kind
                ),
                "project": (
                    term_text(term.requires_response, term.response_days, term.response_day_kind)
                    if term is not None
                    else ""
                ),
                "custom": term is not None,
                "form": TermForm(
                    prefix=str(kind.pk),
                    initial={
                        "type_id": kind.pk,
                        "requires_response": source.requires_response,
                        "days": source.response_days,
                        "kind": source.response_day_kind,
                    },
                ),
            }
        )
    prefix = effective_prefix(project)
    return _render(
        request,
        ctx,
        "suno/correspondence/settings.html",
        {
            **_context(ctx, project),
            "sidebar_active": "settings",
            "sub": "settings",
            "rows": rows,
            "prefix": prefix,
            "prefix_fixed": scoped_qs(ctx, Communication).filter(project=project).exists(),
            "prefix_form": PrefixForm(initial={"prefix": prefix}),
            "assignee_form": AssigneeForm(
                users=assignable_users(ctx, project),
                initial={"responsable": _default_assignee(ctx, project)},
            ),
        },
    )
