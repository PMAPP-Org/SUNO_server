"""Página "Mapa": una sola pantalla para el mapa y las capas GIS.

Permisos, los de siempre: ver, `can_read_basemaps`; subir o retirar capas,
`can_manage_basemaps`; crear y editar formularios, `can_publish_form_template`;
ver lo marcado en campo, además, leer registros.
"""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any, cast

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.attachments.blobstore import BlobStoreError
from suno.attachments.storage import get_blob_store
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser, BudgetVersion, BudgetVersionStatus
from suno.core.navigation import platform_navigation
from suno.core.policies import (
    PolicyDenied,
    can_manage_basemaps,
    can_publish_form_template,
    can_read_basemaps,
    can_read_record,
)
from suno.core.project_scope import selected_project
from suno.core.scoping import scoped_qs
from suno.forms.definition import DSL_VERSION_2
from suno.layers import services as layers
from suno.maps import form_layers
from suno.maps.features import record_features
from suno.projects import field_tasks

#: La página pide teselas a OpenStreetMap, que exige saber desde qué sitio se usan:
#: se envía solo el origen (`https://pmapp.online`), nunca la dirección completa.
REFERRER_POLICY = "strict-origin-when-cross-origin"


class _Org:
    def __init__(self, org_id: uuid.UUID) -> None:
        self.org_id = org_id


def _map_view(view: Callable[..., HttpResponse]) -> Any:
    """Sesión iniciada y lectura de mapas; lo ajeno o inexistente es un 404 (RD-11)."""

    @wraps(view)
    def wrapped(request: HttpRequest, **kwargs: Any) -> HttpResponse:
        user = cast(AppUser, request.user)
        ctx = resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))
        if not can_read_basemaps(ctx, ctx.org_id):
            raise PermissionDenied
        try:
            response = view(request, ctx, **kwargs)
        except PolicyDenied as exc:
            if exc.status_code == 404:
                raise Http404 from exc
            raise PermissionDenied from exc
        response["Referrer-Policy"] = REFERRER_POLICY
        return response

    return login_required(login_url="platform_login")(wrapped)


def _can_read_records(ctx: RequestContext) -> bool:
    return can_read_record(ctx, _Org(ctx.org_id))


def _can_edit_forms(ctx: RequestContext) -> bool:
    return can_publish_form_template(ctx, _Org(ctx.org_id))


def _page(request: HttpRequest, ctx: RequestContext, **extra: Any) -> dict[str, Any]:
    return {
        "organization": cast(AppUser, request.user).org,
        "navigation": platform_navigation(ctx),
        "sidebar_active": "map",
        **extra,
    }


class LayerUploadForm(forms.Form):
    name = forms.CharField(
        label="Nombre", max_length=128, required=False, help_text="Vacío: el del archivo."
    )
    file = forms.FileField(
        label="Archivo GeoJSON",
        widget=forms.ClearableFileInput(attrs={"accept": ".geojson,.json,application/geo+json"}),
    )

    def clean_file(self) -> Any:
        upload = self.cleaned_data["file"]
        suffix = Path(upload.name).suffix.lower()
        if suffix not in {".geojson", ".json"}:
            raise forms.ValidationError(
                "El archivo tiene que ser GeoJSON. Desde QGIS: Exportar → Guardar objetos "
                "como… → GeoJSON, con SRC EPSG:4326."
            )
        if upload.size > settings.LAYER_MAX_BYTES:
            limit = settings.LAYER_MAX_BYTES // 1024**2
            raise forms.ValidationError(f"El archivo supera {limit} MB. Simplifícalo en QGIS.")
        return upload


def _render_home(
    request: HttpRequest, ctx: RequestContext, upload_form: LayerUploadForm, status: int = 200
) -> HttpResponse:
    rows = (
        form_layers.form_layers(form_layers.latest_versions(ctx)) if _can_read_records(ctx) else []
    )
    drawn: list[dict[str, Any]] = []
    others: list[dict[str, Any]] = []
    for version, geometry in rows:
        item = {
            "id": f"form-{version.template_id}",
            "name": form_layers.display_name(version),
            "url": reverse("maps:form_data", kwargs={"template_id": version.template_id}),
            "edit_url": reverse("maps:edit_form", kwargs={"template_id": version.template_id}),
            "kind": "form",
            "icon": {"line": "line", "polygon": "polygon"}.get(geometry, "point"),
        }
        (drawn if geometry else others).append(item)
    references = [
        {
            "id": f"layer-{layer.pk}",
            "name": layer.name,
            "url": reverse("maps:layer_data", kwargs={"layer_id": layer.pk}),
            "retire_url": reverse("maps:retire_layer", kwargs={"layer_id": layer.pk}),
            "kind": "reference",
            "icon": "layers",
        }
        for layer in layers.live_layers(ctx)
    ]
    every = [*drawn, *references, *others]
    for index, item in enumerate(every):
        item["color"] = index % 6
    return render(
        request,
        "suno/maps/home.html",
        _page(
            request,
            ctx,
            drawn=drawn,
            references=references,
            others=others,
            map_layers=[
                {key: item[key] for key in ("id", "name", "url", "kind", "color")} for item in every
            ],
            can_manage_layers=can_manage_basemaps(ctx, ctx.org_id),
            can_edit_forms=_can_edit_forms(ctx),
            upload_form=upload_form,
            max_megabytes=settings.LAYER_MAX_BYTES // 1024**2,
        ),
        status=status,
    )


@require_GET
@_map_view
def home(request: HttpRequest, ctx: RequestContext) -> HttpResponse:
    return _render_home(request, ctx, LayerUploadForm())


@require_POST
@_map_view
def upload_layer(request: HttpRequest, ctx: RequestContext) -> HttpResponse:
    if not can_manage_basemaps(ctx, ctx.org_id):
        raise PermissionDenied
    form = LayerUploadForm(request.POST, request.FILES)
    if form.is_valid():
        upload = form.cleaned_data["file"]
        name = form.cleaned_data["name"].strip() or Path(upload.name).stem
        with tempfile.TemporaryDirectory(prefix="suno-layer-") as directory:
            path = Path(directory) / "capa.geojson"
            with path.open("wb") as target:
                for chunk in upload.chunks():
                    target.write(chunk)
            try:
                layer = layers.import_layer(
                    ctx, path=path, name=name, ip=request.META.get("REMOTE_ADDR")
                )
            except layers.InvalidLayer as exc:
                form.add_error("file", f"No se pudo cargar la capa: {exc}")
            except BlobStoreError:
                form.add_error("file", "No se pudo guardar el archivo. Inténtalo de nuevo.")
            else:
                messages.success(
                    request,
                    f"Capa «{layer.name}» cargada ({layer.feature_count} entidades). "
                    "Los teléfonos la reciben al sincronizar.",
                )
                return redirect("maps:home")
    return _render_home(request, ctx, form, status=422)


@require_POST
@_map_view
def retire_layer(request: HttpRequest, ctx: RequestContext, layer_id: uuid.UUID) -> HttpResponse:
    layers.retire(ctx, layer_id, ip=request.META.get("REMOTE_ADDR"))
    messages.success(request, "Capa retirada. Los teléfonos dejan de mostrarla al sincronizar.")
    return redirect("maps:home")


@require_GET
@_map_view
def layer_data(request: HttpRequest, ctx: RequestContext, layer_id: uuid.UUID) -> HttpResponse:
    layer = layers.live_layers(ctx).filter(pk=layer_id).first()
    if layer is None:
        raise Http404
    etag = f'"{layer.sha256}"'
    if request.headers.get("If-None-Match") == etag:
        response = HttpResponse(status=304)
    else:
        try:
            data = get_blob_store().read_layer(layer.sha256)
        except BlobStoreError:
            return JsonResponse({"error": "La capa no está disponible."}, status=503)
        response = HttpResponse(data, content_type="application/geo+json")
    response["ETag"] = etag
    response["Cache-Control"] = "private, no-cache"
    return response


@require_GET
@_map_view
def form_data(request: HttpRequest, ctx: RequestContext, template_id: uuid.UUID) -> HttpResponse:
    if not _can_read_records(ctx):
        raise PermissionDenied
    form_layers.latest_version(ctx, template_id)
    # Selector global (ADR-0056): las entidades de las tareas del proyecto elegido.
    project = selected_project(request, ctx)
    response = JsonResponse(
        record_features(ctx, template_id, project.pk if project is not None else None)
    )
    response["Cache-Control"] = "private, no-store"
    return response


@require_GET
@_map_view
def project_data(request: HttpRequest, ctx: RequestContext) -> HttpResponse:
    """Datos reales para la vista previa del editor: los mismos que bajan al celular."""
    if not _can_edit_forms(ctx):
        raise PermissionDenied
    projects = field_tasks.field_projects(ctx)
    data: dict[str, Any]
    if wanted := request.GET.get("project"):
        project = next((p for p in projects if p["id"] == wanted), None)
        if project is None:
            raise Http404
        data = field_tasks.project_items(ctx, [uuid.UUID(project["id"])])[0]
    else:
        tasks = [
            {"id": t["id"], "project_id": t["project_id"], "code": t["wbs"], "name": t["name"]}
            for t in field_tasks.field_tasks(ctx)
        ]
        budgeted = {
            str(pk)
            for pk in scoped_qs(ctx, BudgetVersion)
            .filter(status=BudgetVersionStatus.APPLIED)
            .values_list("budget__project_id", flat=True)
        }
        data = {
            "projects": [{**p, "has_budget": p["id"] in budgeted} for p in projects],
            "tasks": tasks,
        }
    response = JsonResponse(data)
    response["Cache-Control"] = "private, no-store"
    return response


@require_http_methods(["GET", "POST"])
@_map_view
def form_editor(
    request: HttpRequest, ctx: RequestContext, template_id: uuid.UUID | None = None
) -> HttpResponse:
    if not _can_edit_forms(ctx):
        raise PermissionDenied
    current = form_layers.latest_version(ctx, template_id) if template_id else None
    drawn = form_layers.geometry_field(current.definition) if current else None
    name = form_layers.display_name(current) if current else ""
    fields = form_layers.editor_fields(current.definition) if current else []
    # Los botones del mapa abren el editor con el tipo de dibujo ya elegido.
    geometry = drawn["type"] if drawn else request.GET.get("geometry", "")
    base_version = current.version_number if current else None
    error = ""
    if request.method == "POST":
        name = request.POST.get("name", "")
        geometry = drawn["type"] if drawn else request.POST.get("geometry", "")
        posted = request.POST.get("base_version", "")
        # La versión con la que se abrió el editor, no la vigente: si no, no se
        # notaría que otra persona publicó entre medias.
        base_version = int(posted) if posted.isdecimal() and len(posted) < 9 else None
        try:
            fields = form_layers.parse_fields(request.POST.get("fields", ""))
            version, published = form_layers.save_form_layer(
                ctx,
                name=name,
                geometry=geometry,
                fields=fields,
                template_id=template_id,
                base_version=base_version,
                ip=request.META.get("REMOTE_ADDR"),
                confirm_mobile_incompatible=request.POST.get("confirm_mobile_incompatible") == "1",
            )
        except form_layers.InvalidForm as exc:
            error = str(exc)
        else:
            messages.success(
                request,
                f"«{form_layers.display_name(version)}» publicada. Los teléfonos la reciben "
                "al sincronizar."
                if published
                else "No había cambios que publicar.",
            )
            return redirect("maps:home")
    return render(
        request,
        "suno/maps/form_editor.html",
        _page(
            request,
            ctx,
            current=current,
            geometry=geometry,
            geometry_locked=drawn is not None,
            geometries=form_layers.GEOMETRY_LABELS.items(),
            name=name,
            base_version=base_version,
            error=error,
            editor={
                "fields": [f.as_json() for f in fields],
                "types": form_layers.EDITABLE_TYPES,
                "data_url": reverse("maps:project_data"),
                # Un formulario que ya se llena en campo y pasaría a `suno/form@2`.
                "warn_mobile": current is not None
                and current.definition.get("dsl") != DSL_VERSION_2,
                "mobile_warning": form_layers.MOBILE_INCOMPATIBLE_WARNING,
            },
        ),
        status=422 if error else 200,
    )


__all__ = [
    "form_data",
    "form_editor",
    "home",
    "layer_data",
    "project_data",
    "retire_layer",
    "upload_layer",
]
