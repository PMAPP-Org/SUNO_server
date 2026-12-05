"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/cierres/` (config/urls.py, ⚑D16)."""

from django.urls import path

from . import views

app_name = "closing"

urlpatterns = [
    path("", views.month_list, name="list"),
    path("serie.xlsx", views.series_export, name="series_xlsx"),
    path("<str:month>/", views.detail, name="detail"),
    path("<str:month>/items/", views.items, name="items"),
    path("<str:month>/excepciones/", views.exceptions, name="exceptions"),
    path("<str:month>/cerrar/", views.close, name="close"),
    path("<str:month>/reabrir/", views.reopen, name="reopen"),
    path("<str:month>/cierre-<str:file_month>.xlsx", views.snapshot_export, name="snapshot_xlsx"),
]
