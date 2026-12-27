"""Formularios de los entregables (correspondencia C4b, spec 3). Sin JavaScript (ADR-0020):
"Más opciones" es un `<details>` de la plantilla y la vista previa de una serie es otro envío
del formulario. Textos en lenguaje de obra (condición del usuario)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any
from uuid import UUID

from django import forms

from suno.core.models import (
    AppUser,
    CommunicationType,
    CorrespondenceEntity,
    Deliverable,
    DeliverableDirection,
    Task,
)

from .deliverable_rules import ADJUST_LABELS, FREQUENCY_LABELS, MAX_OCCURRENCES, MONTHLY, NEXT
from .deliverable_series import SeriesData
from .deliverables import DeliverableData, DeliverableEdit
from .forms import EMPTY, NO_ASSIGNEE

__all__ = [
    "ADVANCED",
    "SHOWN",
    "DeliverableEditForm",
    "DeliverableForm",
    "FulfilForm",
    "RescheduleForm",
    "SeriesForm",
    "SubmitForm",
]

#: Lo que va plegado en "Más opciones" (⚑D5).
ADVANCED = ("description", "contract_reference", "expected_type", "task")
#: Lo que "Editar" recuerda haber mostrado (⚑D26), con el nombre del campo del formulario.
SHOWN = ("title", "counterpart", "description", "contract_reference", "expected_type", "task")
SERIES_ADVANCED = ("count", "last_day", "adjust", *ADVANCED)


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _uuid(value: str | None) -> UUID | None:
    """Un id del formulario; vacío o ilegible es "ninguno" (los ocultos vienen del navegador)."""
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _people(users: Iterable[AppUser]) -> list[tuple[str, str]]:
    return NO_ASSIGNEE + [(str(user.pk), str(user)) for user in users]


def _title() -> forms.CharField:
    return forms.CharField(
        label="Qué hay que entregar",
        max_length=300,
        widget=forms.TextInput(attrs={"placeholder": "Informe mensual de avance de marzo"}),
    )


def _counterpart() -> forms.ChoiceField:
    return forms.ChoiceField(label="Contraparte")


def _direction() -> forms.ChoiceField:
    return forms.ChoiceField(
        label="Quién entrega",
        choices=DeliverableDirection.choices,
        initial=str(DeliverableDirection.OUT),
        widget=forms.RadioSelect,
    )


def _advanced_fields() -> dict[str, forms.Field]:
    return {
        "description": forms.CharField(
            label="Descripción",
            required=False,
            max_length=5000,
            widget=forms.Textarea(attrs={"rows": 3}),
        ),
        "contract_reference": forms.CharField(
            label="Referencia del contrato (p. ej. «Cláusula 7.3»)", max_length=200, required=False
        ),
        "expected_type": forms.ChoiceField(
            label="Se suele entregar como",
            required=False,
            help_text="Solo orienta: la entrega puede llegar en otro tipo de comunicación.",
        ),
        "task": forms.ChoiceField(
            label="Tarea del cronograma",
            required=False,
            help_text="Solo para ver la fecha de fin de la tarea; no mueve la fecha de entrega.",
        ),
    }


def _fill_choices(
    form: forms.Form,
    entities: Iterable[CorrespondenceEntity],
    types: Iterable[CommunicationType],
    tasks: Iterable[Task],
) -> None:
    fields: Any = form.fields
    fields["counterpart"].choices = EMPTY + [(str(e.pk), e.name) for e in entities]
    fields["expected_type"].choices = EMPTY + [(str(t.pk), t.name) for t in types]
    fields["task"].choices = EMPTY + [(str(t.pk), str(t)) for t in tasks]


def _opens(form: forms.Form, names: Iterable[str]) -> bool:
    """ "Más opciones" se abre si algo de adentro tiene un error o un valor (nada escondido)."""
    for name in names:
        if name not in form.fields:
            continue
        field = form[name]
        value = field.value()
        if field.errors or (value not in (None, "", False) and str(value) != str(field.initial)):
            return True
    return False


class DeliverableForm(forms.Form):
    """Nuevo entregable (⚑D5): tres campos obligatorios; lo demás, con valor por defecto o en
    "Más opciones"."""

    nonce = forms.CharField(required=False, widget=forms.HiddenInput)
    title = _title()
    counterpart = _counterpart()
    due_on = forms.DateField(label="Fecha de entrega", widget=_date())
    direction = _direction()
    assignee = forms.ChoiceField(label="Responsable", required=False)

    def __init__(
        self,
        *args: Any,
        entities: Iterable[CorrespondenceEntity],
        types: Iterable[CommunicationType],
        tasks: Iterable[Task],
        assignees: Iterable[AppUser],
        assignee_locked: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields.update(_advanced_fields())
        _fill_choices(self, entities, types, tasks)
        fields: Any = self.fields
        fields["assignee"].choices = _people(assignees)
        fields["assignee"].disabled = assignee_locked

    def opens_more(self) -> bool:
        return _opens(self, ADVANCED)

    def to_data(self) -> DeliverableData:
        values = self.cleaned_data
        return DeliverableData(
            title=values["title"],
            direction=values["direction"],
            counterpart_entity_id=_uuid(values.get("counterpart")),
            due_on=values.get("due_on"),
            assignee_id=_uuid(values.get("assignee")),
            description=values.get("description") or "",
            contract_reference=values.get("contract_reference") or "",
            expected_type_id=_uuid(values.get("expected_type")),
            task_id=_uuid(values.get("task")),
        )


class DeliverableEditForm(forms.Form):
    """Editar (spec 2 y ⚑D28). La fecha se reprograma y el responsable se asigna aparte; los
    ocultos `shown_*` son lo que mostró al abrirse (⚑D26)."""

    title = _title()
    counterpart = _counterpart()

    def __init__(
        self,
        *args: Any,
        entities: Iterable[CorrespondenceEntity],
        types: Iterable[CommunicationType],
        tasks: Iterable[Task],
        **kwargs: Any,
    ) -> None:
        kwargs.pop("assignees", None)
        kwargs.pop("assignee_locked", None)
        super().__init__(*args, **kwargs)
        self.fields.update(_advanced_fields())
        for name in SHOWN:
            self.fields[f"shown_{name}"] = forms.CharField(
                required=False, strip=False, widget=forms.HiddenInput
            )
        _fill_choices(self, entities, types, tasks)

    @staticmethod
    def initial_for(deliverable: Deliverable) -> dict[str, Any]:
        values = {
            "title": deliverable.title,
            "counterpart": str(deliverable.counterpart_entity_id),
            "description": deliverable.description,
            "contract_reference": deliverable.contract_reference,
            "expected_type": str(deliverable.expected_type_id or ""),
            "task": str(deliverable.task_id or ""),
        }
        return {**values, **{f"shown_{name}": value for name, value in values.items()}}

    def opens_more(self) -> bool:
        return _opens(self, ADVANCED)

    def to_edit(self) -> DeliverableEdit:
        values = self.cleaned_data
        return DeliverableEdit(
            title=values["title"],
            counterpart_entity_id=_uuid(values.get("counterpart")),
            description=values.get("description") or "",
            contract_reference=values.get("contract_reference") or "",
            expected_type_id=_uuid(values.get("expected_type")),
            task_id=_uuid(values.get("task")),
        )

    def shown(self) -> DeliverableEdit:
        values = self.cleaned_data
        return DeliverableEdit(
            title=values.get("shown_title") or "",
            counterpart_entity_id=_uuid(values.get("shown_counterpart")),
            description=values.get("shown_description") or "",
            contract_reference=values.get("shown_contract_reference") or "",
            expected_type_id=_uuid(values.get("shown_expected_type")),
            task_id=_uuid(values.get("shown_task")),
        )


class RescheduleForm(forms.Form):
    """Reprogramar (⚑D11): la nueva fecha, el motivo y la fecha que se vio."""

    new_due_on = forms.DateField(label="Nueva fecha de entrega", widget=_date())
    reason = forms.CharField(
        label="Motivo (al menos 10 letras)",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    shown_due = forms.DateField(widget=forms.HiddenInput)


class SubmitForm(forms.Form):
    """Ligar la entrega por radicado (⚑D7). El `<datalist>` de la plantilla sugiere radicados."""

    filing_number = forms.CharField(
        label="Radicado de la entrega",
        max_length=40,
        widget=forms.TextInput(attrs={"list": "radicados", "autocomplete": "off"}),
    )


class FulfilForm(forms.Form):
    """ "Es la entrega de" en el detalle de una comunicación (⚑D7)."""

    entregable = forms.ChoiceField(label="Es la entrega de")

    def __init__(self, *args: Any, options: Iterable[Deliverable], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["entregable"].choices = EMPTY + [
            (str(d.pk), f"{d.code} · {d.title[:60]} · vence el {d.due_on:%d/%m/%Y}")
            for d in options
        ]


class SeriesForm(forms.Form):
    """Nueva serie (⚑D13): qué, contraparte, "Cada 1 mes", primera entrega y hasta. Lo demás va
    en "Más opciones". `previewed` es la huella de la vista previa; `shown_version`, la versión
    de la serie que se editaba (⚑D26)."""

    nonce = forms.CharField(required=False, widget=forms.HiddenInput)
    previewed = forms.CharField(required=False, widget=forms.HiddenInput)
    shown_version = forms.CharField(required=False, widget=forms.HiddenInput)
    title = _title()
    counterpart = _counterpart()
    direction = _direction()
    interval = forms.IntegerField(
        label="Cada", min_value=1, max_value=365, initial=1,
        widget=forms.NumberInput(attrs={"class": "co-number"}),
    )  # fmt: skip
    frequency = forms.ChoiceField(
        label="Cada cuánto", choices=list(FREQUENCY_LABELS.items()), initial=MONTHLY
    )
    start_on = forms.DateField(label="Primera entrega", widget=_date())
    end_on = forms.DateField(label="Hasta", required=False, widget=_date())
    assignee = forms.ChoiceField(label="Responsable", required=False)
    count = forms.IntegerField(
        label="O un número de entregas (en vez de «Hasta»)",
        required=False,
        min_value=1,
        max_value=MAX_OCCURRENCES,
    )
    last_day = forms.BooleanField(label="El último día de cada mes", required=False)
    adjust = forms.ChoiceField(
        label="Si cae en un día no hábil", choices=list(ADJUST_LABELS.items()), initial=NEXT
    )

    def __init__(
        self,
        *args: Any,
        entities: Iterable[CorrespondenceEntity],
        types: Iterable[CommunicationType],
        tasks: Iterable[Task],
        assignees: Iterable[AppUser],
        assignee_locked: bool = False,
        editing: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields.update(_advanced_fields())
        _fill_choices(self, entities, types, tasks)
        fields: Any = self.fields
        fields["assignee"].choices = _people(assignees)
        fields["assignee"].disabled = assignee_locked
        if editing:
            del self.fields["nonce"], self.fields["previewed"]
        else:
            del self.fields["shown_version"]

    def opens_more(self) -> bool:
        return _opens(self, SERIES_ADVANCED)

    def to_data(self) -> SeriesData:
        values = self.cleaned_data
        start: date | None = values.get("start_on")
        return SeriesData(
            title=values["title"],
            direction=values["direction"],
            counterpart_entity_id=_uuid(values.get("counterpart")),
            frequency=values["frequency"],
            interval=values["interval"],
            start_on=start,
            end_on=values.get("end_on"),
            count=values.get("count"),
            last_day=bool(values.get("last_day")),
            adjust=values.get("adjust") or NEXT,
            assignee_id=_uuid(values.get("assignee")),
            description=values.get("description") or "",
            contract_reference=values.get("contract_reference") or "",
            expected_type_id=_uuid(values.get("expected_type")),
            task_id=_uuid(values.get("task")),
        )
