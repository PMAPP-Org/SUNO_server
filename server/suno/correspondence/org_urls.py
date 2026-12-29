"""Montadas bajo `plataforma/` (config/urls.py): la correspondencia de la organización en
`correspondencia/` (⚑D19) y sus parámetros (tipos, cuentas, reglas y seguimiento) en
`configuracion/correspondencia/` (⚙ Configuración ▸ De la organización ▸ Correspondencia,
ADR-0057). Las rutas viejas redirigen con `moved`. Las de Microsoft se quedan: están registradas
en Microsoft Entra (`ms_config.CALLBACK_PATH` y `ADMIN_PATH`)."""

from django.urls import path

from suno.core.legacy import moved

from . import followup_views, mail_views, ms_views, org_views

app_name = "correspondence_org"

R = "correspondencia/"
K = "configuracion/correspondencia/"

#: Rutas que se movieron a ⚙ Configuración: (ruta bajo `R` y `K`, vista, nombre).
SETTINGS = [
    ("seguimiento/", followup_views.followup_settings, "followup_settings"),
    ("tipos/", org_views.types, "types"),
    ("tipos/nuevo/", org_views.type_new, "type_new"),
    ("tipos/<uuid:type_id>/editar/", org_views.type_edit, "type_edit"),
    ("cuentas/", mail_views.accounts, "accounts"),
    ("cuentas/nueva/", mail_views.account_new, "account_new"),
    ("cuentas/<uuid:account_id>/", mail_views.account_edit, "account_edit"),
    ("cuentas/<uuid:account_id>/accion/", mail_views.account_action, "account_action"),
    ("cuentas/<uuid:account_id>/conectar/", ms_views.connect, "account_connect"),
    ("reglas/", mail_views.rules, "rules"),
    ("reglas/nueva/", mail_views.rule_new, "rule_new"),
    ("reglas/<uuid:rule_id>/editar/", mail_views.rule_edit, "rule_edit"),
    ("reglas/<uuid:rule_id>/mover/", mail_views.rule_move, "rule_move"),
]

urlpatterns = [
    *(path(K + route, view, name=name) for route, view, name in SETTINGS),
    *(path(R + route, moved(f"correspondence_org:{name}")) for route, _view, name in SETTINGS),
    path(R, org_views.directory, name="directory"),
    # C4a: seguimiento.
    path(R + "pendientes/", followup_views.followup, name="followup"),
    path(R + "pendientes/todas/", followup_views.followup_list, name="followup_list"),
    path(R + "pendientes/todas.xlsx", followup_views.followup_export, name="followup_export"),
    path(R + "entidades/nueva/", org_views.entity_new, name="entity_new"),
    path(R + "entidades/<uuid:entity_id>/", org_views.entity, name="entity"),
    path(R + "entidades/<uuid:entity_id>/editar/", org_views.entity_edit, name="entity_edit"),
    path(
        R + "entidades/<uuid:entity_id>/contactos/nuevo/", org_views.contact_new, name="contact_new"
    ),
    path(R + "contactos/<uuid:contact_id>/editar/", org_views.contact_edit, name="contact_edit"),
    # C2: ingesta de correo.
    path(R + "por-clasificar/", mail_views.inbox, name="inbox"),
    path(R + "por-clasificar/<uuid:message_id>/radicar/", mail_views.inbox_file, name="inbox_file"),
    path(
        R + "por-clasificar/<uuid:message_id>/descartar/",
        mail_views.inbox_discard,
        name="inbox_discard",
    ),
    # C3: Microsoft. `retorno/` y `aprobacion/` están registradas en Microsoft Entra
    # (`ms_config.CALLBACK_PATH` y `ADMIN_PATH`).
    path(R + "microsoft/retorno/", ms_views.callback, name="ms_callback"),
    path(R + "microsoft/aprobacion/", ms_views.admin_done, name="ms_admin_done"),
    path(R + "microsoft/resultado/", ms_views.expired, name="ms_expired"),
    path(R + "microsoft/resultado/<uuid:flow_id>/", ms_views.result, name="ms_result"),
]
