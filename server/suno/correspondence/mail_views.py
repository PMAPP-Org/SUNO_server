"""Páginas de la ingesta de correo (correspondencia C2, spec 6): cuentas, reglas y la bandeja
"Por clasificar" de la organización y de cada obra.

Acceso: las páginas de la organización piden la sección (`org_views._ctx`, 404 si no); cuentas y
reglas, además, `can_manage_mail_ingest` (403). La bandeja filtra por lo que el usuario ve
(`mail_inbox.visible_messages`). Sin JavaScript (ADR-0020).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.core.context import RequestContext
from suno.core.models import (
    CommunicationType,
    CorrespondenceEntity,
    MailAccount,
    MailRule,
    Project,
)
from suno.core.policies import can_create_correspondence, can_manage_mail_ingest
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx as _project_ctx
from suno.projects.views import _render

from .access import get_correspondence_project, readable_projects
from .common import CorrespondenceRejected
from .mail_accounts import (
    PROVIDERS,
    ConnectionResult,
    create_account,
    default_since,
    disable_account,
    pause_account,
    probe_connection,
    request_sync,
    resume_account,
    stored_password,
    update_account,
)
from .mail_forms import AccountForm, DiscardForm, RuleForm
from .mail_inbox import (
    REASON_TEXT,
    account_counters,
    can_discard,
    discard_message,
    get_message,
    inbox_rows,
)
from .mail_rules import create_rule, move_rule, rule_from_message, sample_matches, update_rule
from .mail_secrets import Secret, ingest_configured
from .ms_config import microsoft_configured
from .ms_connect import probe_microsoft
from .ms_identity import APP_UNAVAILABLE
from .org_views import _ctx, _page
from .views import _context

PAGE = 50
ACTIONS = {
    "pausar": (pause_account, "Cuenta en pausa."),
    "reanudar": (resume_account, "Cuenta reanudada."),
    "desactivar": (disable_account, "Cuenta desactivada: se borró la contraseña guardada."),
}
DISABLED_MICROSOFT = (
    "Cuenta desactivada: se borró el permiso guardado. También puedes retirarlo en Microsoft, en "
    "las aplicaciones de tu cuenta."
)
CREATED_MICROSOFT = "Cuenta guardada. Pulsa «Conectar con Microsoft» para autorizar la lectura."
NEW_MICROSOFT = "Guarda la cuenta y conéctala con Microsoft: después se puede probar."


def _manager(request: HttpRequest) -> RequestContext:
    ctx = _ctx(request)
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied
    return ctx


def _account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    found = scoped_qs(ctx, MailAccount).select_related("default_project").filter(pk=account_id)
    account = found.first()
    if account is None:
        raise Http404
    return account


# --- Cuentas -------------------------------------------------------------------------------


def _connect_label(account: MailAccount, microsoft: bool) -> str:
    """El botón de la cuenta: vacío si no es de Microsoft, si ya funciona o si falta configurar."""
    if not account.is_microsoft or not microsoft or account.status == "active":
        return ""
    return "Volver a conectar" if account.connected_at else "Conectar con Microsoft"


@login_required(login_url="platform_login")
@require_GET
def accounts(request: HttpRequest) -> HttpResponse:
    ctx = _manager(request)
    counters = account_counters(ctx)
    microsoft = microsoft_configured()
    rows = [
        {
            "account": account,
            "counts": counters.get(account.pk, {"filed": 0, "inbox": 0, "discarded": 0}),
            "connect": _connect_label(account, microsoft),
            # Microsoft sin permiso guardado: no se reanuda, se vuelve a conectar.
            "can_resume": account.status in ("paused", "disabled")
            and (bool(account.secret) or not account.is_microsoft),
        }
        for account in scoped_qs(ctx, MailAccount)
        .select_related("default_project")
        .order_by("address")
    ]
    return _page(
        request, ctx, "suno/correspondence/mail_accounts.html", rows=rows,
        configured=ingest_configured(), sidebar_active="settings",
        microsoft_missing=not microsoft and any(row["account"].is_microsoft for row in rows),
        microsoft_down=any(row["account"].last_error == APP_UNAVAILABLE for row in rows),
    )  # fmt: skip


def _account_form(
    request: HttpRequest, ctx: RequestContext, account: MailAccount | None
) -> HttpResponse:
    projects = scoped_qs(ctx, Project).order_by("name")
    microsoft = microsoft_configured()
    errors: list[str] = []
    result: ConnectionResult | None = None
    if request.method == "POST":
        form = AccountForm(request.POST, projects=projects, microsoft=microsoft)
        action = request.POST.get("accion", "guardar")
        if action == "precargar":
            data = request.POST.copy()
            preset = PROVIDERS.get(data.get("provider", ""), PROVIDERS["other"])
            data["host"] = preset.host
            data["security"] = preset.security
            form = AccountForm(data, projects=projects, microsoft=microsoft)
            form.is_valid()
        elif form.is_valid():
            data_obj = form.to_data()
            password: str = Secret(form.cleaned_data.get("password") or "")
            try:
                if action == "probar" and data_obj.is_microsoft:
                    if account is None or not account.is_microsoft:
                        raise CorrespondenceRejected([NEW_MICROSOFT])
                    result = probe_microsoft(ctx, account)
                elif action == "probar":
                    if not password and account is not None:
                        password = stored_password(ctx, account, data_obj)
                    result = probe_connection(ctx, data_obj, password)
                elif account is None:
                    create_account(ctx, data_obj, password)
                    messages.success(
                        request,
                        CREATED_MICROSOFT
                        if data_obj.is_microsoft
                        else "Cuenta vinculada: se leerá en la próxima corrida.",
                    )
                    return redirect("correspondence_org:accounts")
                else:
                    update_account(ctx, account.pk, data_obj, password)
                    messages.success(request, "Cuenta guardada.")
                    return redirect("correspondence_org:accounts")
            except CorrespondenceRejected as exc:
                errors = exc.errors
    else:
        initial = (
            AccountForm.initial_for(account)
            if account is not None
            else {
                "provider": "hostinger",
                "host": PROVIDERS["hostinger"].host,
                "security": "ssl",
                "mode": "dedicated",
                "since": default_since(timezone.localdate()),
            }
        )
        form = AccountForm(initial=initial, projects=projects, microsoft=microsoft)
    provider = str(form["provider"].value() or "other")
    return _page(
        request, ctx, "suno/correspondence/mail_account_form.html", form=form, account=account,
        sidebar_active="settings",
        errors=errors, result=result, help=PROVIDERS.get(provider, PROVIDERS["other"]).help,
        configured=ingest_configured(), is_microsoft=provider == "microsoft",
        microsoft_configured=microsoft,
        connect=_connect_label(account, microsoft) if account is not None else "",
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def account_new(request: HttpRequest) -> HttpResponse:
    return _account_form(request, _manager(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def account_edit(request: HttpRequest, account_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    return _account_form(request, ctx, _account(ctx, account_id))


@login_required(login_url="platform_login")
@require_POST
def account_action(request: HttpRequest, account_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    account = _account(ctx, account_id)
    action = request.POST.get("accion", "")
    try:
        if action == "sincronizar":
            queued = request_sync(ctx, account.pk)
            messages.success(
                request,
                "Lectura encolada: en unos segundos aparece lo nuevo."
                if queued
                else "Ya hay una lectura pendiente de esta cuenta.",
            )
        elif action in ACTIONS:
            function, done = ACTIONS[action]
            function(ctx, account.pk)
            if action == "desactivar" and account.is_microsoft:
                done = DISABLED_MICROSOFT
            messages.success(request, done)
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    return redirect("correspondence_org:accounts")


# --- Reglas --------------------------------------------------------------------------------


def _rule_choices(ctx: RequestContext, keep: MailRule | None = None) -> dict[str, Any]:
    type_id = keep.type_id if keep is not None else None
    entity_id = keep.party_entity_id if keep is not None else None
    return {
        "accounts": scoped_qs(ctx, MailAccount).order_by("address"),
        "entities": scoped_qs(ctx, CorrespondenceEntity)
        .filter(Q(is_active=True) | Q(pk=entity_id))
        .order_by("name"),
        "projects": scoped_qs(ctx, Project).order_by("name"),
        "types": scoped_qs(ctx, CommunicationType)
        .filter(Q(is_active=True) | Q(pk=type_id))
        .order_by("name"),
    }


@login_required(login_url="platform_login")
@require_GET
def rules(request: HttpRequest) -> HttpResponse:
    ctx = _manager(request)
    rows = scoped_qs(ctx, MailRule).select_related("account", "project", "type", "party_entity")
    return _page(
        request,
        ctx,
        "suno/correspondence/mail_rules.html",
        rows=list(rows.order_by("priority")),
        sidebar_active="settings",
    )


def _rule_initial(rule: MailRule) -> dict[str, Any]:
    return {
        "name": rule.name,
        "is_active": rule.is_active,
        "account": str(rule.account_id) if rule.account_id else "",
        "folder": rule.folder,
        "party_email": rule.party_email,
        "party_domain": rule.party_domain,
        "party_entity": str(rule.party_entity_id) if rule.party_entity_id else "",
        "subject_terms": ", ".join(rule.subject_terms),
        "project": str(rule.project_id),
        "type": str(rule.type_id),
        "requires_response": ""
        if rule.requires_response is None
        else ("1" if rule.requires_response else "0"),
        "action": rule.action,
    }


def _rule_form(request: HttpRequest, ctx: RequestContext, rule: MailRule | None) -> HttpResponse:
    choices = _rule_choices(ctx, rule)
    errors: list[str] = []
    matches: list[Any] | None = None
    if request.method == "POST":
        action = request.POST.get("accion")
        form = RuleForm(request.POST, **choices)
        if form.is_valid():
            try:
                if action == "probar":
                    matches = sample_matches(ctx, form.to_data())
                else:
                    if rule is None:
                        create_rule(ctx, form.to_data())
                    else:
                        update_rule(ctx, rule.pk, form.to_data())
                    messages.success(request, "Regla guardada.")
                    return redirect("correspondence_org:rules")
            except CorrespondenceRejected as exc:
                errors = exc.errors
    elif rule is not None:
        form = RuleForm(initial=_rule_initial(rule), **choices)
    else:
        initial: dict[str, Any] = {"folder": "any", "action": "inbox", "is_active": True}
        source = request.GET.get("correo")
        if source:
            try:
                initial.update(rule_from_message(get_message(ctx, UUID(source))))
            except ValueError as exc:
                raise Http404 from exc
        form = RuleForm(initial=initial, **choices)
    return _page(
        request, ctx, "suno/correspondence/mail_rule_form.html", form=form, rule=rule,
        errors=errors, matches=matches, sidebar_active="settings",
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def rule_new(request: HttpRequest) -> HttpResponse:
    return _rule_form(request, _manager(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def rule_edit(request: HttpRequest, rule_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    rule = scoped_qs(ctx, MailRule).filter(pk=rule_id).first()
    if rule is None:
        raise Http404
    return _rule_form(request, ctx, rule)


@login_required(login_url="platform_login")
@require_POST
def rule_move(request: HttpRequest, rule_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    move_rule(ctx, rule_id, up=request.POST.get("hacia") == "arriba")
    return redirect("correspondence_org:rules")


# --- Bandeja -------------------------------------------------------------------------------


def _inbox_rows(ctx: RequestContext, page: Any) -> list[dict[str, Any]]:
    # "Radicar" solo si el usuario puede radicar en alguna obra (revisión de C2).
    can_file_somewhere = any(
        can_create_correspondence(ctx, project) for project in readable_projects(ctx)
    )
    rows = []
    for message in page.object_list:
        rows.append(
            {
                "message": message,
                "reason": REASON_TEXT.get(message.reason, message.reason),
                "parties": message.from_address
                if message.folder_role == "inbox"
                else ", ".join(message.to_addresses[:3]),
                "can_discard": can_discard(ctx, message),
                "can_file": can_file_somewhere
                and message.outcome == "inbox"
                and bool(message.files),
            }
        )
    return rows


@login_required(login_url="platform_login")
@require_GET
def inbox(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    projects = list(readable_projects(ctx).order_by("name"))
    wanted = request.GET.get("obra") or ""
    project = next((p for p in projects if str(p.pk) == wanted), None)
    page = Paginator(inbox_rows(ctx, project), PAGE).get_page(request.GET.get("pagina"))
    return _page(
        request, ctx, "suno/correspondence/mail_inbox.html", page=page,
        rows=_inbox_rows(ctx, page), projects=projects, project=project,
        query=urlencode({"obra": wanted}) if project else "", discard_form=DiscardForm(),
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_POST
def inbox_discard(request: HttpRequest, message_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    form = DiscardForm(request.POST)
    try:
        if not form.is_valid():
            raise CorrespondenceRejected(["Escribe el motivo (al menos 5 letras)."])
        discard_message(ctx, message_id, form.cleaned_data["reason"])
        messages.success(request, "Correo descartado.")
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    back = request.POST.get("volver", "")
    if back:
        try:
            project = get_correspondence_project(ctx, UUID(back))
        except ValueError as exc:
            raise Http404 from exc
        return redirect("correspondence:inbox", project.pk)
    return redirect("correspondence_org:inbox")


@login_required(login_url="platform_login")
@require_GET
def inbox_file(request: HttpRequest, message_id: UUID) -> HttpResponse:
    """Elige la obra (la propuesta, o la que diga `?obra=`) y abre el formulario de C1."""
    ctx = _ctx(request)
    message = get_message(ctx, message_id)
    wanted = request.GET.get("obra") or (
        str(message.proposed_project_id) if message.proposed_project_id else ""
    )
    options = [
        p for p in readable_projects(ctx).order_by("name") if can_create_correspondence(ctx, p)
    ]
    project = next((p for p in options if str(p.pk) == wanted), None)
    if project is None:
        return _page(
            request, ctx, "suno/correspondence/mail_inbox_file.html", message=message,
            projects=options,
        )  # fmt: skip
    url = reverse("correspondence:new", args=[project.pk])
    return redirect(f"{url}?{urlencode({'correo': str(message.pk)})}")


@login_required(login_url="platform_login")
@require_GET
def project_inbox(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _project_ctx(request)
    project = get_correspondence_project(ctx, project_id)
    page = Paginator(inbox_rows(ctx, project), PAGE).get_page(request.GET.get("pagina"))
    return _render(
        request,
        ctx,
        "suno/correspondence/project_inbox.html",
        {
            **_context(ctx, project),
            "sub": "inbox",
            "page": page,
            "rows": _inbox_rows(ctx, page),
            "discard_form": DiscardForm(),
            "can_manage_mail": can_manage_mail_ingest(ctx, ctx.org_id),
        },
    )
