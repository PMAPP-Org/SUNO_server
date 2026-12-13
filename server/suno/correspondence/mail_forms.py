"""Formularios de la ingesta de correo (correspondencia C2, spec 6). Sin JavaScript (ADR-0020):
"Usar los datos del proveedor" y "Probar" son envíos del formulario."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django import forms

from suno.core.models import (
    CommunicationType,
    CorrespondenceEntity,
    MailAccount,
    MailMode,
    MailProvider,
    MailSecurity,
    Project,
    RuleAction,
    RuleFolder,
)

from .mail_accounts import PROVIDERS, AccountData
from .mail_rules import RuleData

__all__ = ["AccountForm", "DiscardForm", "RuleForm"]

EMPTY = [("", "—")]
_TERMS = re.compile(r"[,;\n]+")
REQUIRES = [("", "Según el plazo del tipo"), ("1", "Sí"), ("0", "No")]


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class AccountForm(forms.Form):
    provider = forms.ChoiceField(label="Proveedor", choices=MailProvider.choices)
    address = forms.EmailField(label="Correo", max_length=254)
    host = forms.CharField(label="Servidor IMAP", max_length=253, required=False)
    security = forms.ChoiceField(
        label="Seguridad", choices=MailSecurity.choices, initial=MailSecurity.SSL
    )
    username = forms.CharField(
        label="Usuario (casi siempre, el mismo correo)", max_length=254, required=False
    )
    password = forms.CharField(
        label="Contraseña (o contraseña de aplicación)",
        max_length=512,
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}, render_value=False),
    )
    mode = forms.ChoiceField(label="Modo", choices=MailMode.choices, widget=forms.RadioSelect)
    default_project = forms.ChoiceField(label="Obra por defecto (opcional)", required=False)
    since = forms.DateField(label="Leer desde", widget=_date())
    sent_folder = forms.CharField(
        label="Carpeta de enviados (solo si no se detecta)", max_length=300, required=False
    )

    def __init__(self, *args: Any, projects: Iterable[Project], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["default_project"].choices = EMPTY + [(str(p.pk), p.name) for p in projects]

    def to_data(self) -> AccountData:
        values = self.cleaned_data
        project = values.get("default_project")
        address = values["address"].strip().lower()
        return AccountData(
            address=address,
            provider=values["provider"],
            host=values.get("host") or PROVIDERS[values["provider"]].host,
            security=values["security"],
            username=(values.get("username") or "").strip() or address,
            mode=values["mode"],
            since=values["since"],
            default_project_id=UUID(project) if project else None,
            sent_folder=values.get("sent_folder") or "",
        )

    @staticmethod
    def initial_for(account: MailAccount) -> dict[str, Any]:
        return {
            "provider": account.provider,
            "address": account.address,
            "host": account.host,
            "security": account.security,
            "username": account.username,
            "mode": account.mode,
            "default_project": str(account.default_project_id)
            if account.default_project_id
            else "",
            "since": account.since,
            "sent_folder": account.sent_folder,
        }


class RuleForm(forms.Form):
    name = forms.CharField(label="Nombre", max_length=120)
    is_active = forms.BooleanField(label="Activa", required=False, initial=True)
    account = forms.ChoiceField(label="Cuenta", required=False)
    folder = forms.ChoiceField(label="Carpeta", choices=RuleFolder.choices, initial="any")
    party_email = forms.EmailField(label="Correo exacto de la parte", required=False)
    party_domain = forms.CharField(label="Dominio de la parte", max_length=253, required=False)
    party_entity = forms.ChoiceField(label="Entidad del directorio", required=False)
    subject_terms = forms.CharField(
        label="El asunto contiene alguno de (separados por comas)",
        max_length=2500,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    project = forms.ChoiceField(label="Obra")
    type = forms.ChoiceField(label="Tipo")
    requires_response = forms.ChoiceField(
        label="Requiere respuesta", choices=REQUIRES, required=False
    )
    action = forms.ChoiceField(
        label="Qué hace", choices=RuleAction.choices, widget=forms.RadioSelect
    )

    def __init__(
        self,
        *args: Any,
        accounts: Iterable[MailAccount],
        entities: Iterable[CorrespondenceEntity],
        projects: Iterable[Project],
        types: Iterable[CommunicationType],
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["account"].choices = [("", "Todas las cuentas")] + [
            (str(a.pk), a.address) for a in accounts
        ]
        fields["party_entity"].choices = EMPTY + [(str(e.pk), e.name) for e in entities]
        fields["project"].choices = EMPTY + [(str(p.pk), p.name) for p in projects]
        fields["type"].choices = EMPTY + [(str(t.pk), t.name) for t in types]

    def to_data(self) -> RuleData:
        values = self.cleaned_data
        requires = values.get("requires_response") or ""
        account = values.get("account")
        entity = values.get("party_entity")
        return RuleData(
            name=values["name"],
            is_active=bool(values.get("is_active")),
            account_id=UUID(account) if account else None,
            folder=values["folder"],
            party_email=values.get("party_email") or "",
            party_domain=values.get("party_domain") or "",
            party_entity_id=UUID(entity) if entity else None,
            subject_terms=tuple(
                term.strip() for term in _TERMS.split(values.get("subject_terms") or "")
            ),
            project_id=UUID(values["project"]),
            type_id=UUID(values["type"]),
            requires_response=None if requires == "" else requires == "1",
            action=values["action"],
        )


class DiscardForm(forms.Form):
    reason = forms.CharField(
        label="Motivo del descarte (al menos 5 letras)",
        max_length=500,
        widget=forms.TextInput(),
    )
