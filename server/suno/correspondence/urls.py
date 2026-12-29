"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/` (config/urls.py): la correspondencia
de la obra en `correspondencia/` (⚑D19) y su configuración en `configuracion/correspondencia/`
(⚙ Configuración ▸ Del proyecto ▸ Correspondencia, ADR-0057), con la ruta vieja
`correspondencia/configuracion/` redirigida."""

from django.urls import path

from suno.core.legacy import moved

from . import deliverable_views, mail_views, views

app_name = "correspondence"

R = "correspondencia/"
C = R + "<uuid:communication_id>/"
D = R + "entregables/<uuid:deliverable_id>/"
S = R + "entregables/series/<uuid:series_id>/"

urlpatterns = [
    path(R, views.register_list, name="list"),
    path(R + "correspondencia.xlsx", views.export, name="export"),
    path(C, views.detail, name="detail"),
    path(C + "editar/", views.edit, name="edit"),
    path(C + "ligar/", views.link, name="link"),
    path(C + "desligar/<uuid:link_id>/", views.unlink, name="unlink"),
    path(C + "cerrar/", views.close, name="close"),
    path(C + "anular/", views.void, name="void"),
    path(C + "responsable/", views.assign_view, name="assign"),
    path(C + "prorrogar/", views.extend_view, name="extend"),
    path(C + "original/", views.original, name="original"),
    path(C + "soportes/<uuid:file_id>/", views.file, name="file"),
    path(C + "cumple/", deliverable_views.fulfil, name="fulfil"),
    path(R + "nueva/", views.new, name="new"),
    path("configuracion/correspondencia/", views.settings_page, name="settings"),
    path(R + "configuracion/", moved("correspondence:settings")),
    path(R + "por-clasificar/", mail_views.project_inbox, name="inbox"),
    # C4b: entregables.
    path(R + "entregables/", deliverable_views.deliverable_list, name="deliverables"),
    path(
        R + "entregables/entregables.xlsx",
        deliverable_views.deliverable_export,
        name="deliverables_export",
    ),
    path(
        R + "entregables/calendario/",
        deliverable_views.deliverable_calendar,
        name="deliverables_calendar",
    ),
    path(R + "entregables/nuevo/", deliverable_views.deliverable_new, name="deliverable_new"),
    path(R + "entregables/series/nueva/", deliverable_views.series_new, name="series_new"),
    path(D, deliverable_views.deliverable_detail, name="deliverable"),
    path(D + "editar/", deliverable_views.deliverable_edit, name="deliverable_edit"),
    path(D + "entregar/", deliverable_views.deliverable_submit, name="deliverable_submit"),
    path(
        D + "desligar/<uuid:submission_id>/",
        deliverable_views.deliverable_unlink,
        name="deliverable_unlink",
    ),
    path(
        D + "reprogramar/", deliverable_views.deliverable_reschedule, name="deliverable_reschedule"
    ),
    path(D + "responsable/", deliverable_views.deliverable_assign, name="deliverable_assign"),
    path(D + "cerrar/", deliverable_views.deliverable_waive, name="deliverable_waive"),
    path(D + "anular/", deliverable_views.deliverable_void, name="deliverable_void"),
    path(S, deliverable_views.series_detail, name="series"),
    path(S + "editar/", deliverable_views.series_edit, name="series_edit"),
    path(S + "cancelar/", deliverable_views.series_cancel, name="series_cancel"),
]
