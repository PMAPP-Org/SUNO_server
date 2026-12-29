"""Montadas bajo `plataforma/` (config/urls.py): las entradas de ⚙ Configuración (ADR-0057). Las
pestañas viven en las rutas de cada módulo (`organization`, `labor_registry`,
`correspondence_org`, `matrix`, `correspondence`)."""

from django.urls import path

from suno.core import settings_views

app_name = "settings"

urlpatterns = [
    path("configuracion/", settings_views.home, name="home"),
    path("configuracion/correspondencia/", settings_views.correspondence, name="correspondence"),
    path("proyectos/<uuid:project_id>/configuracion/", settings_views.project, name="project"),
]
