from __future__ import annotations

from typing import Any

from django import forms

from suno.core.access import AccessScope, Capability, Section
from suno.core.context import RequestContext
from suno.core.models import (
    InventoryCategory,
    InventoryItem,
    InventoryTrackingMode,
    InventoryUnit,
    Project,
    Task,
)
from suno.core.scoping import scoped_qs
from suno.inventory.services import REJECTION_REASON_MAX, visible_sites


class InventoryItemForm(forms.Form):
    sku = forms.CharField(
        max_length=40,
        label="Código del artículo",
        help_text="Usa el prefijo de la categoría, por ejemplo HER-0002.",
    )
    name = forms.CharField(max_length=180, label="Nombre")
    tracking_mode = forms.ChoiceField(
        choices=InventoryTrackingMode.choices,
        label="Tipo de control",
        help_text=(
            "Cantidad para consumibles, lote para materiales trazables o serial para herramientas."
        ),
    )
    is_returnable = forms.BooleanField(
        required=False,
        label="Es retornable",
        help_text="Actívalo para herramientas, señalización y elementos que deben devolverse.",
    )
    requires_expiry = forms.BooleanField(
        required=False,
        label="Controla vencimiento",
        help_text="Solo aplica cuando el tipo de control es por lote.",
    )
    description = forms.CharField(
        required=False,
        label="Descripción",
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    def __init__(self, ctx: RequestContext, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["category"] = forms.ModelChoiceField(
            queryset=scoped_qs(ctx, InventoryCategory).filter(active=True).order_by("name"),
            label="Categoría",
        )
        self.fields["base_unit"] = forms.ModelChoiceField(
            queryset=scoped_qs(ctx, InventoryUnit).filter(active=True).order_by("name"),
            label="Unidad base",
        )
        self.order_fields(
            [
                "category",
                "sku",
                "name",
                "base_unit",
                "tracking_mode",
                "is_returnable",
                "requires_expiry",
                "description",
            ]
        )

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if data.get("requires_expiry") and data.get("tracking_mode") != InventoryTrackingMode.LOT:
            self.add_error(
                "requires_expiry",
                "El control de vencimiento requiere seleccionar control por lote.",
            )
        return data


class InventoryMaterialRequestForm(forms.Form):
    quantity = forms.DecimalField(
        min_value=0.000001,
        max_digits=18,
        decimal_places=6,
        label="Cantidad requerida",
    )
    needed_by = forms.DateField(
        label="Fecha requerida",
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    purpose = forms.CharField(
        max_length=240,
        label="Uso previsto",
        help_text="Describe el trabajo que utilizará el insumo.",
    )
    notes = forms.CharField(
        required=False,
        label="Observaciones",
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def __init__(self, ctx: RequestContext, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        projects = scoped_qs(ctx, Project).order_by("name")
        access = ctx.access_for(Section.INVENTORY)
        if access is not None and access.scope == AccessScope.PROJECTS:
            # El rol puede cambiar de un proyecto a otro (ADR-0047): solo donde puede solicitar.
            projects = projects.filter(
                pk__in=[
                    project_id
                    for project_id in access.project_ids
                    if ctx.has_capability(Section.INVENTORY, Capability.REQUEST, project_id)
                ]
            )
        project_ids = projects.values_list("pk", flat=True)
        sites = visible_sites(ctx).filter(active=True).order_by("name")
        self.fields["project"] = forms.ModelChoiceField(
            queryset=projects,
            label="Proyecto",
        )
        self.fields["task"] = forms.ModelChoiceField(
            queryset=(
                scoped_qs(ctx, Task)
                .filter(
                    project_id__in=project_ids,
                    retired_in__isnull=True,
                    is_summary=False,
                )
                .select_related("project")
                .order_by("project__name", "sort_order")
            ),
            required=False,
            label="Actividad / EDT",
            help_text="Relaciona el consumo con el cronograma cuando esté disponible.",
        )
        self.fields["source_site"] = forms.ModelChoiceField(
            queryset=sites.filter(holds_stock=True),
            label="Origen",
            help_text="Bodega o acopio que preparará el despacho.",
        )
        self.fields["destination_site"] = forms.ModelChoiceField(
            queryset=sites,
            label="Destino",
            help_text="Frente, punto de instalación o acopio receptor.",
        )
        self.fields["item"] = forms.ModelChoiceField(
            queryset=(
                scoped_qs(ctx, InventoryItem)
                .filter(active=True)
                .select_related("base_unit")
                .order_by("sku")
            ),
            label="Artículo",
        )
        self.order_fields(
            [
                "project",
                "task",
                "source_site",
                "destination_site",
                "item",
                "quantity",
                "needed_by",
                "purpose",
                "notes",
            ]
        )

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        project = data.get("project")
        task = data.get("task")
        source = data.get("source_site")
        destination = data.get("destination_site")
        if source and destination and source.pk == destination.pk:
            self.add_error("destination_site", "El destino debe ser diferente del origen.")
        if task and project and task.project_id != project.pk:
            self.add_error("task", "La actividad no pertenece al proyecto seleccionado.")
        for field_name, site in (("source_site", source), ("destination_site", destination)):
            if site and project and site.project_id not in (None, project.pk):
                self.add_error(field_name, "El lugar no pertenece al proyecto seleccionado.")
        return data


class InventoryRequestRejectionForm(forms.Form):
    reason = forms.CharField(
        max_length=REJECTION_REASON_MAX,
        label="Motivo del rechazo",
        error_messages={
            "required": "Indica el motivo del rechazo.",
            "max_length": "El motivo del rechazo admite como máximo %(limit_value)d caracteres.",
        },
        widget=forms.Textarea(attrs={"rows": 3}),
    )
