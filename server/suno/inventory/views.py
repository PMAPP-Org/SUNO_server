from __future__ import annotations

from typing import cast

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from suno.core.access import AccessScope, Capability, Section, SectionRole
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AppUser,
    InventoryAsset,
    InventoryCategory,
    InventoryItem,
    InventoryMaterialRequest,
    InventoryRequestStatus,
    InventorySite,
    InventorySupplier,
)
from suno.core.navigation import platform_navigation
from suno.core.scoping import get_organization, scoped_qs
from suno.inventory.forms import InventoryItemForm, InventoryMaterialRequestForm
from suno.inventory.services import (
    approve_material_request,
    create_item,
    dispatch_material_request,
    get_material_request,
    receive_material_request,
    reject_material_request,
    submit_material_request,
)


def _inventory_context(request: HttpRequest):
    user = cast(AppUser, request.user)
    ctx = resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))
    if not ctx.has_section_access(Section.INVENTORY):
        raise PermissionDenied
    return ctx


def _can_any_project(ctx, capability: Capability) -> bool:
    access = ctx.access_for(Section.INVENTORY)
    if access is None:
        return False
    if access.scope == AccessScope.ORGANIZATION:
        return ctx.has_capability(Section.INVENTORY, capability)
    return any(
        ctx.has_capability(Section.INVENTORY, capability, project_id)
        for project_id in access.project_ids
    )


def _visible_requests(ctx):
    requests = scoped_qs(ctx, InventoryMaterialRequest)
    access = ctx.access_for(Section.INVENTORY)
    if access is not None and access.scope == AccessScope.PROJECTS:
        requests = requests.filter(project_id__in=access.project_ids)
    return requests


@login_required(login_url="platform_login")
def inventory_dashboard(request: HttpRequest) -> HttpResponse:
    """Operational inventory overview for organization members."""

    ctx = _inventory_context(request)

    query = request.GET.get("q", "").strip()
    selected_category = request.GET.get("category", "").strip()
    items = scoped_qs(ctx, InventoryItem).select_related("category", "base_unit")
    if query:
        items = items.filter(
            Q(sku__icontains=query)
            | Q(name__icontains=query)
            | Q(description__icontains=query)
        )
    if selected_category:
        items = items.filter(category_id=selected_category)

    sites = list(
        scoped_qs(ctx, InventorySite)
        .select_related("project", "responsible")
        .order_by("code")
    )
    map_points = [
        {
            "id": str(site.pk),
            "lat": site.lat,
            "lon": site.lon,
            "title": site.name,
            "author": (
                site.responsible.display_name or site.responsible.username
                if site.responsible
                else "Sin responsable"
            ),
            "captured_at": site.created_at.isoformat(),
        }
        for site in sites
        if site.lat is not None and site.lon is not None
    ]
    suppliers = list(scoped_qs(ctx, InventorySupplier).order_by("name")[:8])
    material_requests = list(
        _visible_requests(ctx)
        .select_related(
            "project",
            "source_site",
            "destination_site",
            "requester",
        )
        .prefetch_related("lines__item__base_unit")
        .order_by("-created_at")[:12]
    )
    request_counts = {
        status: _visible_requests(ctx).filter(status=status).count()
        for status in (
            InventoryRequestStatus.SUBMITTED,
            InventoryRequestStatus.APPROVED,
            InventoryRequestStatus.DISPATCHED,
            InventoryRequestStatus.RECEIVED,
        )
    }

    section_role = ctx.section_role(Section.INVENTORY)
    context = {
        "organization": get_organization(ctx),
        "navigation": platform_navigation(ctx),
        "section_role": dict(SectionRole.choices).get(str(section_role), str(section_role)),
        "can_create": ctx.has_capability(Section.INVENTORY, Capability.CREATE),
        "can_request": _can_any_project(ctx, Capability.REQUEST),
        "query": query,
        "selected_category": selected_category,
        "categories": scoped_qs(ctx, InventoryCategory).filter(active=True).order_by("name"),
        "items": list(items.order_by("sku")[:100]),
        "item_count": scoped_qs(ctx, InventoryItem).filter(active=True).count(),
        "supplier_count": scoped_qs(ctx, InventorySupplier).filter(active=True).count(),
        "site_count": scoped_qs(ctx, InventorySite).filter(active=True).count(),
        "asset_count": scoped_qs(ctx, InventoryAsset).count(),
        "sites": sites[:8],
        "suppliers": suppliers,
        "map_points": map_points,
        "material_requests": material_requests,
        "request_counts": request_counts,
    }
    return render(request, "suno/inventory/dashboard.html", context)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def inventory_item_create(request: HttpRequest) -> HttpResponse:
    ctx = _inventory_context(request)
    if not ctx.has_capability(Section.INVENTORY, Capability.CREATE):
        raise PermissionDenied

    form = InventoryItemForm(ctx, request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        category = data.pop("category")
        base_unit = data.pop("base_unit")
        try:
            item = create_item(
                ctx,
                category_id=category.pk,
                base_unit_id=base_unit.pk,
                **data,
            )
        except (ValidationError, IntegrityError):
            form.add_error(
                None,
                "No fue posible registrar el artículo. Verifica el código y las reglas de control.",
            )
        else:
            messages.success(request, f"Artículo {item.sku} registrado correctamente.")
            return redirect("inventory:item_create")

    return render(
        request,
        "suno/inventory/form.html",
        {
            "organization": get_organization(ctx),
            "navigation": platform_navigation(ctx),
            "form": form,
            "title": "Registrar artículo",
        },
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def inventory_request_create(request: HttpRequest) -> HttpResponse:
    ctx = _inventory_context(request)
    if not _can_any_project(ctx, Capability.REQUEST):
        raise PermissionDenied

    form = InventoryMaterialRequestForm(ctx, request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data.copy()
        project = data.pop("project")
        task = data.pop("task")
        source_site = data.pop("source_site")
        destination_site = data.pop("destination_site")
        item = data.pop("item")
        try:
            material_request = submit_material_request(
                ctx,
                project_id=project.pk,
                task_id=task.pk if task else None,
                source_site_id=source_site.pk,
                destination_site_id=destination_site.pk,
                item_id=item.pk,
                **data,
            )
        except (ValidationError, IntegrityError) as exc:
            form.add_error(None, "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc))
        else:
            messages.success(
                request,
                f"Solicitud {material_request.reference} registrada correctamente.",
            )
            return redirect("inventory:request_detail", material_request.pk)

    return render(
        request,
        "suno/inventory/request_form.html",
        {
            "organization": get_organization(ctx),
            "navigation": platform_navigation(ctx),
            "form": form,
            "title": "Solicitar insumos",
        },
    )


@login_required(login_url="platform_login")
def inventory_request_detail(request: HttpRequest, request_id) -> HttpResponse:
    ctx = _inventory_context(request)
    material_request = get_material_request(ctx, request_id)
    project_id = material_request.project_id
    return render(
        request,
        "suno/inventory/request_detail.html",
        {
            "organization": get_organization(ctx),
            "navigation": platform_navigation(ctx),
            "material_request": material_request,
            "can_approve": ctx.has_capability(
                Section.INVENTORY,
                Capability.APPROVE,
                project_id,
            ),
            "can_reject": ctx.has_capability(
                Section.INVENTORY,
                Capability.REJECT,
                project_id,
            ),
            "can_dispatch": ctx.has_capability(
                Section.INVENTORY,
                Capability.DISPATCH,
                project_id,
            ),
            "can_receive": ctx.has_capability(
                Section.INVENTORY,
                Capability.RECEIVE,
                project_id,
            ),
            "status_submitted": InventoryRequestStatus.SUBMITTED,
            "status_approved": InventoryRequestStatus.APPROVED,
            "status_dispatched": InventoryRequestStatus.DISPATCHED,
        },
    )


@login_required(login_url="platform_login")
@require_http_methods(["POST"])
def inventory_request_action(request: HttpRequest, request_id, action: str) -> HttpResponse:
    ctx = _inventory_context(request)
    actions = {
        "aprobar": lambda: approve_material_request(ctx, request_id),
        "rechazar": lambda: reject_material_request(
            ctx,
            request_id,
            reason=request.POST.get("reason", ""),
        ),
        "despachar": lambda: dispatch_material_request(ctx, request_id),
        "recibir": lambda: receive_material_request(ctx, request_id),
    }
    handler = actions.get(action)
    if handler is None:
        raise PermissionDenied
    try:
        material_request = handler()
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
    else:
        messages.success(
            request,
            f"Solicitud {material_request.reference}: {material_request.get_status_display()}.",
        )
    return redirect("inventory:request_detail", request_id)
