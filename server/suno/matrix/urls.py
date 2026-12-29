"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/` (config/urls.py): la matriz en
`matriz/`, y los niveles de ubicación en `configuracion/general/` (⚙ Configuración ▸ Del proyecto
▸ General, ADR-0057), con su ruta vieja `matriz/niveles/` redirigida."""

from django.urls import path

from suno.core.legacy import moved

from . import views

app_name = "matrix"

M = "matriz/"

urlpatterns = [
    path(M, views.items, name="items"),
    path(M + "ubicacion/", views.locations, name="locations"),
    path("configuracion/general/", views.levels, name="levels"),
    path(M + "niveles/", moved("matrix:levels")),
    path(M + "plantilla.xlsx", views.template_download, name="template"),
    path(M + "importar/", views.import_upload, name="import"),
    path(M + "importar/<uuid:import_id>/", views.import_preview, name="import_preview"),
    path(M + "historial/", views.history, name="history"),
]
