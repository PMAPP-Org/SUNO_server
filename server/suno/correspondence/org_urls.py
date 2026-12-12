"""Montadas bajo `plataforma/correspondencia/` (config/urls.py, ⚑D19)."""

from django.urls import path

from . import org_views

app_name = "correspondence_org"

urlpatterns = [
    path("", org_views.directory, name="directory"),
    path("entidades/nueva/", org_views.entity_new, name="entity_new"),
    path("entidades/<uuid:entity_id>/", org_views.entity, name="entity"),
    path("entidades/<uuid:entity_id>/editar/", org_views.entity_edit, name="entity_edit"),
    path("entidades/<uuid:entity_id>/contactos/nuevo/", org_views.contact_new, name="contact_new"),
    path("contactos/<uuid:contact_id>/editar/", org_views.contact_edit, name="contact_edit"),
    path("tipos/", org_views.types, name="types"),
    path("tipos/nuevo/", org_views.type_new, name="type_new"),
    path("tipos/<uuid:type_id>/editar/", org_views.type_edit, name="type_edit"),
]
