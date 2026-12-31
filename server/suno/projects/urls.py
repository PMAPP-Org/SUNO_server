from django.urls import path

from . import views

app_name = "projects"

urlpatterns = [
    path("", views.project_list, name="list"),
    path("<uuid:project_id>/", views.schedule, name="schedule"),
    # Ficha de la obra (ADR-0058 ⚑6): datos, avance y accesos a sus herramientas.
    path("<uuid:project_id>/ficha/", views.overview, name="overview"),
    path("<uuid:project_id>/gantt/", views.gantt, name="gantt"),
    # Curva de avance físico (páginas de obra D6, ADR-0062).
    path("<uuid:project_id>/curva-de-avance/", views.progress_curve, name="progress_curve"),
    path("<uuid:project_id>/historial/", views.history, name="history"),
    path(
        "<uuid:project_id>/historial/<uuid:import_id>/xml",
        views.import_xml,
        name="import_xml",
    ),
    path("<uuid:project_id>/importar/", views.import_upload, name="import"),
    path(
        "<uuid:project_id>/importar/<uuid:import_id>/",
        views.import_preview,
        name="import_preview",
    ),
    path("<uuid:project_id>/tareas/<uuid:task_id>/", views.task_detail, name="task"),
    path("<uuid:project_id>/exportar.xlsx", views.export_schedule, name="export"),
]
