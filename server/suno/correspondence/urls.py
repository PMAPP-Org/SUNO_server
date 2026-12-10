"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/correspondencia/` (config/urls.py,
⚑D19)."""

from django.urls import path

from . import views

app_name = "correspondence"

C = "<uuid:communication_id>/"

urlpatterns = [
    path("", views.register_list, name="list"),
    path("correspondencia.xlsx", views.export, name="export"),
]
