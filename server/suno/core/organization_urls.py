"""Montadas bajo `plataforma/` (config/urls.py). La configuración de la organización vive en
⚙ Configuración ▸ De la organización ▸ General (ADR-0057); `organizacion/` (costos, pieza 7b,
⚑D17) redirige."""

from django.urls import path

from suno.core.legacy import moved
from suno.core.organization_views import settings_page

app_name = "organization"

urlpatterns = [
    path("configuracion/general/", settings_page, name="settings"),
    path("organizacion/", moved("organization:settings")),
]
