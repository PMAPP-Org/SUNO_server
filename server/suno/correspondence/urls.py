"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/correspondencia/` (config/urls.py,
⚑D19)."""

from django.urls import path

from . import mail_views, views

app_name = "correspondence"

C = "<uuid:communication_id>/"

urlpatterns = [
    path("", views.register_list, name="list"),
    path("correspondencia.xlsx", views.export, name="export"),
    path(C, views.detail, name="detail"),
    path(C + "editar/", views.edit, name="edit"),
    path(C + "ligar/", views.link, name="link"),
    path(C + "desligar/<uuid:link_id>/", views.unlink, name="unlink"),
    path(C + "cerrar/", views.close, name="close"),
    path(C + "anular/", views.void, name="void"),
    path(C + "responsable/", views.assign_view, name="assign"),
    path(C + "prorrogar/", views.extend_view, name="extend"),
    path(C + "original/", views.original, name="original"),
    path(C + "soportes/<uuid:file_id>/", views.file, name="file"),
    path("nueva/", views.new, name="new"),
    path("configuracion/", views.settings_page, name="settings"),
    path("por-clasificar/", mail_views.project_inbox, name="inbox"),
]
