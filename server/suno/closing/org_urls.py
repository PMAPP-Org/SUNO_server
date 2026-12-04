"""Montadas bajo `plataforma/cierres/` (config/urls.py, ⚑D16)."""

from django.urls import path

from . import org_views

app_name = "closing_org"

urlpatterns = [
    path("", org_views.matrix, name="matrix"),
    path("cerrar/", org_views.close_selected, name="close"),
]
