"""Montadas bajo `plataforma/` (config/urls.py): el registro de trabajadores y la conciliación en
`trabajadores/`, y el factor prestacional en `configuracion/mano-de-obra/` (⚙ Configuración ▸
Mano de obra, ADR-0057), con su ruta vieja `trabajadores/factor/…` redirigida."""

from django.urls import path

from suno.core.legacy import moved

from . import reconciliation_views, registry_views

app_name = "labor_registry"

T = "trabajadores/"
W = T + "<uuid:worker_id>/"
F = "configuracion/mano-de-obra/"

urlpatterns = [
    path(T, registry_views.worker_list, name="list"),
    path(T + "nuevo/", registry_views.worker_new, name="new"),
    path(W, registry_views.worker_detail, name="worker"),
    path(W + "editar/", registry_views.worker_edit, name="edit"),
    path(W + "jornal/", registry_views.worker_wage, name="wage"),
    path(W + "jornal/<uuid:wage_id>/", registry_views.wage_update, name="wage_update"),
    path(W + "retirar/", registry_views.worker_retire, name="retire"),
    path(W + "borrar/", registry_views.worker_delete, name="delete"),
    path(T + "importar/", registry_views.import_upload, name="import"),
    path(T + "importar/aplicar/", registry_views.import_apply, name="import_apply"),
    path(T + "plantilla.xlsx", registry_views.import_template, name="template"),
    path(F, registry_views.factor_list, name="factors"),
    path(F + "<uuid:factor_id>/", registry_views.factor_update, name="factor_update"),
    path(T + "factor/", moved("labor_registry:factors")),
    path(T + "factor/<uuid:factor_id>/", moved("labor_registry:factor_update")),
    path(T + "conciliacion/", reconciliation_views.payroll_list, name="payrolls"),
    path(T + "conciliacion/importar/", reconciliation_views.payroll_upload, name="payroll_upload"),
    path(
        T + "conciliacion/importar/aplicar/",
        reconciliation_views.payroll_apply,
        name="payroll_apply",
    ),
    path(
        T + "conciliacion/plantilla.xlsx",
        reconciliation_views.payroll_template,
        name="payroll_template",
    ),
    path(
        T + "conciliacion/<uuid:payroll_id>/",
        reconciliation_views.reconciliation,
        name="reconciliation",
    ),
    path(
        T + "conciliacion/<uuid:payroll_id>/borrar/",
        reconciliation_views.payroll_delete,
        name="payroll_delete",
    ),
    path(
        T + "conciliacion/<uuid:payroll_id>/conciliacion.xlsx",
        reconciliation_views.reconciliation_sheet,
        name="reconciliation_xlsx",
    ),
]
