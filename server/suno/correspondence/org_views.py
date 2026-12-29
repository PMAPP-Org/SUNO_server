"""Directorio y tipos de comunicación de la organización (correspondencia C1, spec 5.4, 5.5 y
5.7).

Lo ve cualquier rol de la sección (`can_read_correspondence_directory`; si no, 404). Crear
entidades y contactos: Gestor y Colaborador (sin plazos). Editar, desactivar, plazos y tipos: el
Gestor de toda la organización (403).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from suno.core.context import (
    RequestContext,
    web_request_context,
)
from suno.core.models import (
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    EntityRole,
)
from suno.core.policies import (
    can_add_correspondence_contacts,
    can_manage_correspondence_directory,
    can_manage_correspondence_followup,
    can_manage_mail_ingest,
    can_read_correspondence_directory,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _render

from .access import readable_projects
from .catalog import create_type, update_type
from .common import CorrespondenceRejected
from .deadlines import term_text
from .directory import create_contact, create_entity, update_contact, update_entity
from .forms import ContactForm, EntityForm, TypeForm
from .queries import counterpart, entity_summary
from .states import STATE_LABELS

STATES = {"activas": "Activas", "inactivas": "Inactivas", "todas": "Todas"}
PAGE = 100


def _ctx(request: HttpRequest) -> RequestContext:
    ctx = web_request_context(request)
    if not can_read_correspondence_directory(ctx, ctx.org_id):
        raise Http404
    return ctx


def _page(request: HttpRequest, ctx: RequestContext, template: str, **context: Any) -> HttpResponse:
    return _render(
        request,
        ctx,
        template,
        {
            "sidebar_active": "correspondence",
            "can_add": can_add_correspondence_contacts(ctx, ctx.org_id),
            "can_manage_directory": can_manage_correspondence_directory(ctx, ctx.org_id),
            "can_manage_mail": can_manage_mail_ingest(ctx, ctx.org_id),
            "can_manage_followup": can_manage_correspondence_followup(ctx, ctx.org_id),
            **context,
        },
    )


def _entity(ctx: RequestContext, entity_id: UUID) -> CorrespondenceEntity:
    found = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id).first()
    if found is None:
        raise Http404
    return found


@login_required(login_url="platform_login")
@require_GET
def directory(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    text = (request.GET.get("texto") or "").strip()[:100]
    role = request.GET.get("tipo") or ""
    role = role if role in EntityRole.values else ""
    state = request.GET.get("estado") or "activas"
    state = state if state in STATES else "activas"
    rows = scoped_qs(ctx, CorrespondenceEntity).annotate(
        contact_count=Count("contacts", filter=Q(contacts__is_active=True))
    )
    if text:
        rows = rows.filter(Q(name__icontains=text) | Q(tax_id__icontains=text))
    if role:
        rows = rows.filter(role=role)
    if state != "todas":
        rows = rows.filter(is_active=state == "activas")
    page = Paginator(rows.order_by("name"), PAGE).get_page(request.GET.get("pagina"))
    query = urlencode({k: v for k, v in (("texto", text), ("tipo", role), ("estado", state)) if v})
    return _page(
        request, ctx, "suno/correspondence/directory.html", page=page, text=text, role=role,
        state=state, states=STATES, roles=EntityRole.choices, query=query,
    )  # fmt: skip


def _entity_initial(entity: CorrespondenceEntity) -> dict[str, Any]:
    return {
        "name": entity.name,
        "role": entity.role,
        "tax_id": entity.tax_id,
        "email_domains": ", ".join(entity.email_domains),
        "inbound_days": entity.inbound_response_days,
        "inbound_kind": entity.inbound_day_kind or "business",
        "outbound_days": entity.outbound_response_days,
        "outbound_kind": entity.outbound_day_kind or "business",
        "is_active": entity.is_active,
    }


def _entity_form(
    request: HttpRequest, ctx: RequestContext, entity: CorrespondenceEntity | None
) -> HttpResponse:
    manager = can_manage_correspondence_directory(ctx, ctx.org_id)
    editing = entity is not None
    if (editing and not manager) or not can_add_correspondence_contacts(ctx, ctx.org_id):
        raise PermissionDenied
    errors: list[str] = []
    if request.method == "POST":
        form = EntityForm(request.POST, can_set_terms=manager, editing=editing)
        if form.is_valid():
            try:
                saved = (
                    update_entity(ctx, entity.pk, form.to_data())
                    if entity is not None
                    else create_entity(ctx, form.to_data())
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Entidad guardada.")
                return redirect("correspondence_org:entity", saved.pk)
    else:
        initial = _entity_initial(entity) if entity is not None else {"role": "other"}
        form = EntityForm(initial=initial, can_set_terms=manager, editing=editing)
    return _page(
        request, ctx, "suno/correspondence/entity_form.html", form=form, entity=entity,
        errors=errors,
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def entity_new(request: HttpRequest) -> HttpResponse:
    return _entity_form(request, _ctx(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def entity_edit(request: HttpRequest, entity_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    return _entity_form(request, ctx, _entity(ctx, entity_id))


@login_required(login_url="platform_login")
@require_GET
def entity(request: HttpRequest, entity_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    found = _entity(ctx, entity_id)
    summary = entity_summary(ctx, found, readable_projects(ctx), timezone.localdate())
    rows = []
    for row in summary.rows:
        state = str(getattr(row, "state", ""))
        rows.append((row, counterpart(row), state, STATE_LABELS[state]))
    return _page(
        request,
        ctx,
        "suno/correspondence/entity.html",
        entity=found,
        contacts=scoped_qs(ctx, CorrespondenceContact)
        .filter(entity=found)
        .order_by("-is_active", "name"),
        summary=summary,
        rows=rows,
        inbound=term_text(True, found.inbound_response_days, found.inbound_day_kind)
        if found.inbound_response_days
        else "",
        outbound=term_text(True, found.outbound_response_days, found.outbound_day_kind)
        if found.outbound_response_days
        else "",
    )


def _contact_form(
    request: HttpRequest,
    ctx: RequestContext,
    contact: CorrespondenceContact | None,
    entity: CorrespondenceEntity | None,
) -> HttpResponse:
    editing = contact is not None
    allowed = (
        can_manage_correspondence_directory(ctx, ctx.org_id)
        if editing
        else can_add_correspondence_contacts(ctx, ctx.org_id)
    )
    if not allowed:
        raise PermissionDenied
    keep = contact.entity_id if contact is not None else None
    entities = scoped_qs(ctx, CorrespondenceEntity).filter(Q(is_active=True) | Q(pk=keep))
    errors: list[str] = []
    if request.method == "POST":
        form = ContactForm(request.POST, entities=entities.order_by("name"), editing=editing)
        if form.is_valid():
            try:
                saved = (
                    update_contact(ctx, contact.pk, form.to_data())
                    if contact is not None
                    else create_contact(ctx, form.to_data())
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Contacto guardado.")
                return redirect("correspondence_org:entity", saved.entity_id)
    elif contact is not None:
        form = ContactForm(
            initial={
                "entity": str(contact.entity_id),
                "name": contact.name,
                "position": contact.position,
                "email": contact.email,
                "phone": contact.phone,
                "is_active": contact.is_active,
            },
            entities=entities.order_by("name"),
            editing=True,
        )
    else:
        form = ContactForm(
            initial={"entity": str(entity.pk) if entity else ""},
            entities=entities.order_by("name"),
            editing=False,
        )
    return _page(
        request, ctx, "suno/correspondence/contact_form.html", form=form, contact=contact,
        entity=entity, errors=errors,
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def contact_new(request: HttpRequest, entity_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    return _contact_form(request, ctx, None, _entity(ctx, entity_id))


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def contact_edit(request: HttpRequest, contact_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    contact = (
        scoped_qs(ctx, CorrespondenceContact).select_related("entity").filter(pk=contact_id).first()
    )
    if contact is None:
        raise Http404
    return _contact_form(request, ctx, contact, contact.entity)


@login_required(login_url="platform_login")
@require_GET
def types(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    rows = [
        (kind, term_text(kind.requires_response, kind.response_days, kind.response_day_kind))
        for kind in scoped_qs(ctx, CommunicationType).order_by("-is_active", "name")
    ]
    return _page(
        request, ctx, "suno/correspondence/types.html", rows=rows, sidebar_active="settings"
    )


def _type_form(
    request: HttpRequest, ctx: RequestContext, kind: CommunicationType | None
) -> HttpResponse:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    editing = kind is not None
    errors: list[str] = []
    if request.method == "POST":
        form = TypeForm(request.POST, editing=editing)
        if form.is_valid():
            try:
                if kind is not None:
                    update_type(ctx, kind.pk, form.to_data())
                else:
                    create_type(ctx, form.to_data())
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Tipo guardado.")
                return redirect("correspondence_org:types")
    elif kind is not None:
        form = TypeForm(
            initial={
                "name": kind.name,
                "requires_response": kind.requires_response,
                "response_days": kind.response_days,
                "response_day_kind": kind.response_day_kind,
                "is_active": kind.is_active,
                "statutory_petition": kind.statutory_petition,
            },
            editing=True,
        )
    else:
        form = TypeForm(initial={"response_day_kind": "business"}, editing=False)
    return _page(
        request,
        ctx,
        "suno/correspondence/type_form.html",
        form=form,
        kind=kind,
        errors=errors,
        sidebar_active="settings",
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def type_new(request: HttpRequest) -> HttpResponse:
    return _type_form(request, _ctx(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def type_edit(request: HttpRequest, type_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
    if kind is None:
        raise Http404
    return _type_form(request, ctx, kind)
