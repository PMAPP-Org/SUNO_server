"""Montadas bajo `plataforma/correspondencia/` (config/urls.py, ⚑D19)."""

from django.urls import path

from . import followup_views, mail_views, ms_views, org_views

app_name = "correspondence_org"

urlpatterns = [
    path("", org_views.directory, name="directory"),
    # C4a: seguimiento.
    path("pendientes/", followup_views.followup, name="followup"),
    path("pendientes/todas/", followup_views.followup_list, name="followup_list"),
    path("pendientes/todas.xlsx", followup_views.followup_export, name="followup_export"),
    path("seguimiento/", followup_views.followup_settings, name="followup_settings"),
    path("entidades/nueva/", org_views.entity_new, name="entity_new"),
    path("entidades/<uuid:entity_id>/", org_views.entity, name="entity"),
    path("entidades/<uuid:entity_id>/editar/", org_views.entity_edit, name="entity_edit"),
    path("entidades/<uuid:entity_id>/contactos/nuevo/", org_views.contact_new, name="contact_new"),
    path("contactos/<uuid:contact_id>/editar/", org_views.contact_edit, name="contact_edit"),
    path("tipos/", org_views.types, name="types"),
    path("tipos/nuevo/", org_views.type_new, name="type_new"),
    path("tipos/<uuid:type_id>/editar/", org_views.type_edit, name="type_edit"),
    # C2: ingesta de correo.
    path("por-clasificar/", mail_views.inbox, name="inbox"),
    path("por-clasificar/<uuid:message_id>/radicar/", mail_views.inbox_file, name="inbox_file"),
    path(
        "por-clasificar/<uuid:message_id>/descartar/",
        mail_views.inbox_discard,
        name="inbox_discard",
    ),
    path("cuentas/", mail_views.accounts, name="accounts"),
    path("cuentas/nueva/", mail_views.account_new, name="account_new"),
    path("cuentas/<uuid:account_id>/", mail_views.account_edit, name="account_edit"),
    path("cuentas/<uuid:account_id>/accion/", mail_views.account_action, name="account_action"),
    # C3: Microsoft. `retorno/` y `aprobacion/` están registradas en Microsoft Entra
    # (`ms_config.CALLBACK_PATH` y `ADMIN_PATH`).
    path("cuentas/<uuid:account_id>/conectar/", ms_views.connect, name="account_connect"),
    path("microsoft/retorno/", ms_views.callback, name="ms_callback"),
    path("microsoft/aprobacion/", ms_views.admin_done, name="ms_admin_done"),
    path("microsoft/resultado/", ms_views.expired, name="ms_expired"),
    path("microsoft/resultado/<uuid:flow_id>/", ms_views.result, name="ms_result"),
    path("reglas/", mail_views.rules, name="rules"),
    path("reglas/nueva/", mail_views.rule_new, name="rule_new"),
    path("reglas/<uuid:rule_id>/editar/", mail_views.rule_edit, name="rule_edit"),
    path("reglas/<uuid:rule_id>/mover/", mail_views.rule_move, name="rule_move"),
]
