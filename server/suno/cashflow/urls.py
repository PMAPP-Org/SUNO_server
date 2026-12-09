"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/flujo/` (config/urls.py, ⚑D17)."""

from django.urls import path

from . import views

app_name = "cashflow"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("flujo.xlsx", views.export, name="xlsx"),
]
