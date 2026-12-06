"""Montadas bajo `plataforma/organizacion/` (config/urls.py, ⚑D17)."""

from django.urls import path

from suno.core.organization_views import settings_page

app_name = "organization"

urlpatterns = [path("", settings_page, name="settings")]
