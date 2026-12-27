"""Montadas bajo `plataforma/mapa/` (config/urls.py)."""

from django.urls import path

from suno.maps import views

app_name = "maps"

urlpatterns = [
    path("", views.home, name="home"),
    path("capas/", views.upload_layer, name="upload_layer"),
    path("capas/<uuid:layer_id>/datos/", views.layer_data, name="layer_data"),
    path("capas/<uuid:layer_id>/retirar/", views.retire_layer, name="retire_layer"),
    path("formularios/nuevo/", views.form_editor, name="new_form"),
    path("formularios/datos-del-proyecto/", views.project_data, name="project_data"),
    path("formularios/<uuid:template_id>/", views.form_editor, name="edit_form"),
    path("formularios/<uuid:template_id>/datos/", views.form_data, name="form_data"),
]
