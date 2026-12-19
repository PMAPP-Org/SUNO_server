"""Formularios de la correspondencia (spec 5). Sin JavaScript (ADR-0020): "Recalcular plazo" es
un envío del formulario (⚑D11) y las partes se eligen en listas del directorio."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django import forms

from suno.core.models import (
    AppUser,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    DayKind,
    Direction,
    EntityRole,
)

from .catalog import TypeData
from .directory import ContactData, EntityData, parse_domains
from .files import ACCEPT_ORIGINAL
from .followup_rules import ESCALATE_RANGE, LEAD_RANGE, STALE_RANGE, FollowupSettings
from .services import CommunicationData

_SPLIT = re.compile(r"[,;\s]+")
EMPTY = [("", "—")]
NO_ASSIGNEE = [("", "Sin responsable")]


def _people(users: Iterable[AppUser]) -> list[tuple[str, str]]:
    return NO_ASSIGNEE + [(str(user.pk), str(user)) for user in users]


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _one(value: str | None) -> UUID | None:
    return UUID(value) if value else None


def _many(values: Iterable[str] | None) -> tuple[UUID, ...]:
    return tuple(UUID(value) for value in values or ())


def _multiple(label: str) -> forms.MultipleChoiceField:
    return forms.MultipleChoiceField(
        label=label, required=False, widget=forms.SelectMultiple(attrs={"size": 4})
    )


class UploadForm(forms.Form):
    archivo = forms.FileField(
        label="Original (.eml, .msg o PDF, hasta 25 MB)",
        widget=forms.FileInput(attrs={"accept": ACCEPT_ORIGINAL}),
    )


class CommunicationForm(forms.Form):
    token = forms.CharField(widget=forms.HiddenInput)
    #: Lo último que propuso SUNO (⚑D11): "1", "0" o vacío si aún no hubo propuesta.
    proposed_requires = forms.CharField(required=False, widget=forms.HiddenInput)
    proposed_due = forms.DateField(required=False, widget=forms.HiddenInput)
    direction = forms.ChoiceField(
        label="Sentido", choices=Direction.choices, widget=forms.RadioSelect
    )
    type = forms.ChoiceField(label="Tipo")
    subject = forms.CharField(label="Asunto", max_length=300)
    summary = forms.CharField(
        label="Resumen", required=False, max_length=5000, widget=forms.Textarea(attrs={"rows": 5})
    )
    document_date = forms.DateField(label="Fecha del documento", widget=_date())
    received_on = forms.DateField(
        label="Fecha de recibo (entrante) o de envío (saliente)", widget=_date()
    )
    sender_entity = forms.ChoiceField(label="Entidad remitente (entrante)", required=False)
    sender_contact = forms.ChoiceField(label="Contacto remitente", required=False)
    primary_recipient = forms.ChoiceField(label="Destinatario principal (saliente)", required=False)
    to_entities = _multiple("Otras entidades destinatarias")
    cc_entities = _multiple("Entidades con copia")
    to_contacts = _multiple("Contactos destinatarios")
    cc_contacts = _multiple("Contactos con copia")
    external_reference = forms.CharField(
        label="Referencia externa (radicado de la otra parte)", max_length=80, required=False
    )
    source_url = forms.CharField(
        label="Enlace al correo en el webmail (https)", max_length=2000, required=False
    )
    requires_response = forms.BooleanField(label="Requiere respuesta", required=False)
    response_due_on = forms.DateField(
        label="Fecha límite de respuesta", required=False, widget=_date()
    )
    responds_to = forms.CharField(
        label="Responde a (radicados de la obra, separados por comas)",
        max_length=600,
        required=False,
    )
    assignee = forms.ChoiceField(label="Responsable", required=False)
    #: Al editar: la fecha límite y el responsable que vio el usuario (revisión de C4a, I1). Solo
    #: sirven para detectar que cambiaron mientras editaba; nunca dan permisos.
    shown_due = forms.CharField(required=False, widget=forms.HiddenInput)
    shown_assignee = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(
        self,
        *args: Any,
        types: Iterable[CommunicationType],
        entities: Iterable[CorrespondenceEntity],
        contacts: Iterable[CorrespondenceContact],
        assignees: Iterable[AppUser] = (),
        assignee_locked: bool = False,
        editing: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        entity_choices = [(str(e.pk), e.name) for e in entities]
        contact_choices = [(str(c.pk), f"{c.name} ({c.entity.name})") for c in contacts]
        fields: Any = self.fields
        fields["type"].choices = EMPTY + [(str(t.pk), t.name) for t in types]
        fields["sender_entity"].choices = EMPTY + entity_choices
        fields["primary_recipient"].choices = EMPTY + entity_choices
        fields["sender_contact"].choices = EMPTY + contact_choices
        for name in ("to_entities", "cc_entities"):
            fields[name].choices = entity_choices
        for name in ("to_contacts", "cc_contacts"):
            fields[name].choices = contact_choices
        fields["assignee"].choices = _people(assignees)
        fields["assignee"].disabled = assignee_locked
        if editing:
            for name in ("token", "proposed_requires", "proposed_due", "direction", "responds_to"):
                del self.fields[name]
        else:
            del self.fields["shown_due"], self.fields["shown_assignee"]

    def to_data(self, direction: str | None = None) -> CommunicationData:
        values = self.cleaned_data
        return CommunicationData(
            direction=direction or values["direction"],
            type_id=UUID(values["type"]),
            subject=values["subject"],
            document_date=values["document_date"],
            received_on=values["received_on"],
            requires_response=bool(values.get("requires_response")),
            response_due_on=values.get("response_due_on"),
            summary=values.get("summary") or "",
            sender_entity_id=_one(values.get("sender_entity")),
            sender_contact_id=_one(values.get("sender_contact")),
            primary_recipient_id=_one(values.get("primary_recipient")),
            to_entity_ids=_many(values.get("to_entities")),
            cc_entity_ids=_many(values.get("cc_entities")),
            to_contact_ids=_many(values.get("to_contacts")),
            cc_contact_ids=_many(values.get("cc_contacts")),
            external_reference=values.get("external_reference") or "",
            source_url=values.get("source_url") or "",
            responds_to=tuple(n for n in _SPLIT.split(values.get("responds_to") or "") if n),
            assignee_id=_one(values.get("assignee")),
        )


class ReasonForm(forms.Form):
    reason = forms.CharField(
        label="Motivo (al menos 10 letras)",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class LinkForm(forms.Form):
    filing_number = forms.CharField(label="Radicado de la respuesta", max_length=40)


class AssigneeForm(forms.Form):
    """Responsable de una comunicación o por defecto de la obra (C4a)."""

    responsable = forms.ChoiceField(label="Responsable", required=False)

    def __init__(self, *args: Any, users: Iterable[AppUser], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["responsable"].choices = _people(users)

    def user_id(self) -> UUID | None:
        return _one(self.cleaned_data["responsable"])


class ExtendForm(forms.Form):
    """Prórroga de lo que debemos (C4a, spec 1.4)."""

    new_due_on = forms.DateField(label="Nueva fecha límite", widget=_date())
    reason = forms.CharField(
        label="Motivo (al menos 10 letras)",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    notice = forms.CharField(
        label="Radicado de la saliente con que se informó", max_length=40, required=False
    )


class PrefixForm(forms.Form):
    prefix = forms.CharField(label="Prefijo del radicado", max_length=20)


class TermForm(forms.Form):
    type_id = forms.UUIDField(widget=forms.HiddenInput)
    requires_response = forms.BooleanField(label="Requiere respuesta", required=False)
    days = forms.IntegerField(label="Días", required=False, min_value=1, max_value=120)
    kind = forms.ChoiceField(label="Clase", choices=DayKind.choices)


TERM_FIELDS = ("inbound_days", "inbound_kind", "outbound_days", "outbound_kind")


class EntityForm(forms.Form):
    name = forms.CharField(label="Nombre", max_length=200)
    role = forms.ChoiceField(label="Tipo", choices=EntityRole.choices)
    tax_id = forms.CharField(label="NIT", max_length=40, required=False)
    email_domains = forms.CharField(
        label="Dominios de correo (separados por comas)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    inbound_days = forms.IntegerField(
        label="Plazo para responderle (días)", required=False, min_value=1, max_value=120
    )
    inbound_kind = forms.ChoiceField(label="Clase", choices=DayKind.choices, required=False)
    outbound_days = forms.IntegerField(
        label="Plazo en que nos responde (días)", required=False, min_value=1, max_value=120
    )
    outbound_kind = forms.ChoiceField(label="Clase", choices=DayKind.choices, required=False)
    is_active = forms.BooleanField(label="Activa", required=False)

    def __init__(self, *args: Any, can_set_terms: bool, editing: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not can_set_terms:
            for name in TERM_FIELDS:
                del self.fields[name]
        if not editing:
            del self.fields["is_active"]

    def to_data(self) -> EntityData:
        values = self.cleaned_data
        return EntityData(
            name=values["name"],
            role=values["role"],
            tax_id=values.get("tax_id") or "",
            email_domains=parse_domains(values.get("email_domains") or ""),
            inbound_days=values.get("inbound_days"),
            inbound_kind=values.get("inbound_kind") or None,
            outbound_days=values.get("outbound_days"),
            outbound_kind=values.get("outbound_kind") or None,
            is_active=bool(values["is_active"]) if "is_active" in self.fields else True,
        )


class ContactForm(forms.Form):
    entity = forms.ChoiceField(label="Entidad")
    name = forms.CharField(label="Nombre", max_length=160)
    position = forms.CharField(label="Cargo", max_length=120, required=False)
    email = forms.CharField(label="Correo", max_length=254, required=False)
    phone = forms.CharField(label="Teléfono", max_length=40, required=False)
    is_active = forms.BooleanField(label="Activo", required=False)

    def __init__(
        self, *args: Any, entities: Iterable[CorrespondenceEntity], editing: bool, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["entity"].choices = [(str(e.pk), e.name) for e in entities]
        if not editing:
            del self.fields["is_active"]

    def to_data(self) -> ContactData:
        values = self.cleaned_data
        return ContactData(
            entity_id=UUID(values["entity"]),
            name=values["name"],
            position=values.get("position") or "",
            email=values.get("email") or "",
            phone=values.get("phone") or "",
            is_active=bool(values["is_active"]) if "is_active" in self.fields else True,
        )


class TypeForm(forms.Form):
    name = forms.CharField(label="Nombre", max_length=80)
    requires_response = forms.BooleanField(label="Requiere respuesta", required=False)
    response_days = forms.IntegerField(label="Días", required=False, min_value=1, max_value=120)
    response_day_kind = forms.ChoiceField(label="Clase", choices=DayKind.choices)
    statutory_petition = forms.BooleanField(
        label="Sujeto a los términos de la Ley 1755", required=False
    )
    is_active = forms.BooleanField(label="Activo", required=False)

    def __init__(self, *args: Any, editing: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not editing:
            del self.fields["is_active"]

    def to_data(self) -> TypeData:
        values = self.cleaned_data
        requires = bool(values.get("requires_response"))
        return TypeData(
            name=values["name"],
            requires_response=requires,
            response_days=values.get("response_days") if requires else None,
            response_day_kind=values["response_day_kind"],
            statutory_petition=bool(values.get("statutory_petition")),
            is_active=bool(values["is_active"]) if "is_active" in self.fields else True,
        )


def _days_field(label: str, bounds: tuple[int, int]) -> forms.IntegerField:
    return forms.IntegerField(label=label, min_value=bounds[0], max_value=bounds[1])


class FollowupSettingsForm(forms.Form):
    """Seguimiento de la organización (C4a, spec 1.3)."""

    lead_business_days = _days_field("Vence pronto: días hábiles antes (1 a 15)", LEAD_RANGE)
    escalate_after_business_days = _days_field(
        "Escalar a los Gestores: días hábiles de atraso (1 a 30)", ESCALATE_RANGE
    )
    stale_after_business_days = _days_field(
        "Sacar de las secciones: días hábiles de atraso (10 a 120)", STALE_RANGE
    )

    def to_settings(self) -> FollowupSettings:
        return FollowupSettings(**self.cleaned_data)
