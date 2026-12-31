"""URLConf raíz. La API versionada vive bajo `/v1/` (Ninja, `config/api.py`);
`/admin/` es el back-office de fase 1 decidido en ADR-004 (se personaliza a
partir de los pasos que añaden modelos de dominio)."""

from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from config.api import api
from suno.core.attention_views import attention_page
from suno.core.menu_views import pick_project
from suno.core.project_scope import select_project
from suno.core.views import platform_home, platform_login, platform_logout
from suno.health.metrics import metrics_view

urlpatterns = [
    # Prometheus, solo por la red interna (suno/health/metrics.py, ADR-0041).
    path("metrics", metrics_view, name="metrics"),
    path("", TemplateView.as_view(template_name="suno/home.html"), name="home"),
    path("plataforma/", platform_home, name="platform_home"),
    path("plataforma/ingresar/", platform_login, name="platform_login"),
    path("plataforma/salir/", platform_logout, name="platform_logout"),
    path("plataforma/elegir-proyecto/", select_project, name="platform_select_project"),
    # Menú lateral por áreas (ADR-0058): herramienta de obra con «Todos».
    path("plataforma/elegir-obra/<slug:slug>/", pick_project, name="platform_pick_project"),
    # La campana (ADR-0063): lo que hay por atender en todas las obras de la persona.
    path("plataforma/por-atender/", attention_page, name="platform_attention"),
    path("plataforma/accesos/", include("suno.core.access_urls")),
    # ⚙ Configuración (ADR-0057): cada módulo monta un nivel más arriba y cada patrón lleva su
    # ruta completa, para que sus páginas de parámetros vivan bajo `configuracion/` sin cambiar
    # de nombre. Las rutas viejas redirigen (`core.legacy.moved`).
    path("plataforma/", include("suno.core.settings_urls")),
    path("plataforma/", include("suno.core.organization_urls")),
    path("plataforma/mapa/", include("suno.maps.urls")),
    path("plataforma/equipos/", include("suno.equipment.urls")),
    path("plataforma/materiales/", include("suno.materials.catalog_urls")),
    path("plataforma/cierres/", include("suno.closing.org_urls")),
    path("plataforma/", include("suno.labor.registry_urls")),
    path("plataforma/", include("suno.correspondence.org_urls")),
    path("plataforma/inventario/", include("suno.inventory.urls")),
    path("plataforma/proyectos/", include("suno.projects.urls")),
    path(
        "plataforma/proyectos/<uuid:project_id>/presupuestos/",
        include("suno.budgets.urls"),
    ),
    path("plataforma/proyectos/<uuid:project_id>/", include("suno.matrix.urls")),
    path(
        "plataforma/proyectos/<uuid:project_id>/control/",
        include("suno.control.urls"),
    ),
    path(
        "plataforma/proyectos/<uuid:project_id>/cierres/",
        include("suno.closing.urls"),
    ),
    path(
        "plataforma/proyectos/<uuid:project_id>/flujo/",
        include("suno.cashflow.urls"),
    ),
    path(
        "plataforma/proyectos/<uuid:project_id>/costos/",
        include("suno.costs.urls"),
    ),
    path(
        "plataforma/proyectos/<uuid:project_id>/contratos/",
        include("suno.contracts.urls"),
    ),
    path(
        "plataforma/proyectos/<uuid:project_id>/materiales/",
        include("suno.materials.urls"),
    ),
    path(
        "plataforma/proyectos/<uuid:project_id>/tareo/",
        include("suno.labor.urls"),
    ),
    path("plataforma/proyectos/<uuid:project_id>/", include("suno.correspondence.urls")),
    path("admin/", admin.site.urls),
    path("v1/", api.urls),
]
