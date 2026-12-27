"""Formularios como capas del mapa.

Un formulario cuya definición tiene un campo de geometría (`location`, `line` o
`polygon`) es una **capa que se llena en campo**: cada registro es una entidad.
No hay tablas nuevas ni protocolo nuevo: el formulario llega al teléfono por el
pull y lo marcado vuelve como registros (ADR-0052).

En el editor los campos se nombran entre sí por un `id`: la clave, si ya está
publicado, o uno provisional si es nuevo. `_build` los cambia por las claves
definitivas de arriba abajo, así que un campo solo puede usar los anteriores.

Lo que el editor no sabe cambiar (condiciones compuestas, grupos, firmas…) lo
**conserva** de la versión anterior, así que abrir aquí un formulario hecho con
XLSForm no le quita nada.
"""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, TypeGuard

from django.db import transaction

from suno.core.audit import AuditAction, record
from suno.core.context import RequestContext
from suno.core.models import FormTemplate, FormTemplateVersion
from suno.core.policies import check_publish_form_template
from suno.core.scoping import scoped_qs
from suno.forms.definition import (
    DSL_VERSION,
    DSL_VERSION_2,
    V2_TYPES,
    TemplateDefinitionError,
)
from suno.forms.formula import MAX_FORMULA_DEPTH
from suno.forms.services import TemplateNotFound, publish_version
from suno.sync.changeseq import acquire_org_lock

#: Tipo de campo de geometría → cómo se le llama en pantalla.
GEOMETRY_LABELS = {"location": "Puntos", "line": "Líneas", "polygon": "Polígonos"}
_GEOMETRY_QUESTION = {
    "location": "Punto en el mapa",
    "line": "Línea en el mapa",
    "polygon": "Polígono en el mapa",
}

#: Tipos que se pueden agregar desde el editor.
EDITABLE_TYPES = {
    "text": "Texto",
    "number": "Número",
    "integer": "Número entero",
    "boolean": "Sí / No",
    "date": "Fecha",
    "single_choice": "Lista: una opción",
    "multi_choice": "Lista: varias opciones",
    "photo": "Foto",
    "lookup": "Lista del proyecto",
    "reference": "Dato de otro campo",
    "calculated": "Cálculo",
}
#: Los demás se muestran con su nombre y solo cambian de etiqueta y obligatoriedad.
TYPE_LABELS = {
    **EDITABLE_TYPES,
    "datetime": "Fecha y hora",
    "signature": "Firma",
    "qr": "Código QR",
    "repeat": "Grupo repetido",
    "location": "Punto",
    "line": "Línea",
    "polygon": "Polígono",
}
_CHOICES = ("single_choice", "multi_choice")
_NUMBERS = ("number", "integer")
#: Lo que se puede configurar de un campo además de su texto y sus opciones. Lo que
#: el editor no envía se conserva de la versión anterior.
_SETTINGS = (
    "help",
    "min",
    "max",
    "condition",
    "source",
    "parent",
    "from",
    "property",
    "formula",
    "decimals",
    "format",
)
_COMPARISONS = ("eq", "ne", "gt", "gte", "lt", "lte")
_PRESENCES = ("is_empty", "is_not_empty")
MAX_EDITOR_FIELDS = 100


class InvalidForm(ValueError):
    """El formulario no se puede publicar. El mensaje es para quien lo edita."""


#: Lo que ve quien publica un formulario que ya se llena en campo y que, con listas o
#: cálculos, pasa a `suno/form@2`: la app móvil aún solo entiende `suno/form@1`.
MOBILE_INCOMPATIBLE_WARNING = (
    "La app móvil todavía no puede llenar formularios con listas o cálculos. Si publicas "
    "esta versión, este formulario dejará de estar disponible en los celulares hasta que "
    "se actualice la app."
)


class MobileIncompatible(InvalidForm):
    """Falta confirmar que el formulario deja de llenarse en los celulares."""

    def __init__(self) -> None:
        super().__init__(MOBILE_INCOMPATIBLE_WARNING)


@dataclass(frozen=True, slots=True)
class EditorField:
    label: str
    type: str
    required: bool = False
    key: str = ""
    options: list[str] = field(default_factory=list)
    id: str = ""
    settings: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "type": self.type,
            "type_label": TYPE_LABELS.get(self.type, self.type),
            "label": self.label,
            "required": self.required,
            "options": self.options,
            "id": self.id or self.key,
            **self.settings,
        }


def geometry_field(definition: Any) -> dict[str, Any] | None:
    """El primer campo de geometría del nivel principal: el que dibuja la capa."""
    fields = definition.get("fields") if isinstance(definition, dict) else None
    for item in fields if isinstance(fields, list) else []:
        if isinstance(item, dict) and item.get("type") in GEOMETRY_LABELS:
            return item
    return None


def latest_versions(ctx: RequestContext) -> list[FormTemplateVersion]:
    """La versión vigente de cada formulario, por nombre."""
    latest: dict[uuid.UUID, FormTemplateVersion] = {}
    versions = (
        scoped_qs(ctx, FormTemplateVersion)
        .filter(published_at__isnull=False, deleted_at__isnull=True)
        .select_related("template")
        .order_by("template_id", "-version_number")
    )
    for version in versions:
        latest.setdefault(version.template_id, version)
    return sorted(latest.values(), key=lambda v: display_name(v).casefold())


def latest_version(ctx: RequestContext, template_id: uuid.UUID) -> FormTemplateVersion:
    version = (
        scoped_qs(ctx, FormTemplateVersion)
        .filter(template_id=template_id, published_at__isnull=False, deleted_at__isnull=True)
        .select_related("template")
        .order_by("-version_number")
        .first()
    )
    if version is None:
        raise TemplateNotFound
    return version


def display_name(version: FormTemplateVersion) -> str:
    return version.name or version.template.name


def text_of(label: Any) -> str:
    """El texto de una etiqueta i18n: español, o el primer idioma que tenga."""
    if not isinstance(label, dict) or not label:
        return ""
    return str(label.get("es") or next(iter(label.values())))


def editor_fields(definition: dict[str, Any]) -> list[EditorField]:
    """Los campos para el editor, sin el que dibuja la capa."""
    drawn = geometry_field(definition)
    return [
        EditorField(
            key=item["key"],
            type=item["type"],
            label=text_of(item.get("label")),
            required=bool(item.get("required")),
            options=[text_of(option.get("label")) for option in item.get("options", [])],
            settings=_settings_of(item, definition),
        )
        for item in definition.get("fields", [])
        if item is not drawn
    ]


def _settings_of(item: dict[str, Any], definition: dict[str, Any]) -> dict[str, Any]:
    settings = {
        key: item[key]
        for key in ("min", "max", "source", "parent", "property", "formula", "decimals", "format")
        if item.get(key) is not None
    }
    if item.get("help"):
        settings["help"] = text_of(item["help"])
    if item["type"] == "reference":
        settings["from"] = item["field"]
    condition = item.get("visible_if")
    if condition:
        if condition["op"] in _COMPARISONS + _PRESENCES:
            source = next(f for f in definition["fields"] if f["key"] == condition["field"])
            settings["condition"] = dict(condition)
            # Las opciones se nombran por su texto: las nuevas aún no tienen valor.
            for option in source.get("options", []):
                if option["value"] == condition.get("value"):
                    settings["condition"]["value"] = text_of(option["label"])
        else:
            settings["condition_locked"] = True
    return settings


def parse_fields(raw: str) -> list[EditorField]:
    """Lo que envía el editor. No se confía en nada: ni forma, ni tipos, ni tamaños."""
    try:
        items = json.loads(raw or "[]")
    except (ValueError, RecursionError) as exc:
        raise InvalidForm("No se pudieron leer los campos. Recarga la página.") from exc
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise InvalidForm("No se pudieron leer los campos. Recarga la página.")
    if len(items) > MAX_EDITOR_FIELDS:
        raise InvalidForm(f"Un formulario admite hasta {MAX_EDITOR_FIELDS} campos.")
    fields = []
    for item in items:
        options = item.get("options")
        fields.append(
            EditorField(
                key=str(item.get("key") or ""),
                type=str(item.get("type") or ""),
                label=str(item.get("label") or "").strip(),
                required=item.get("required") is True,
                options=[str(o).strip() for o in options if str(o).strip()]
                if isinstance(options, list)
                else [],
                id=str(item.get("id") or ""),
                settings={
                    key: item[key] for key in (*_SETTINGS, "condition_locked") if key in item
                },
            )
        )
    return fields


def save_form_layer(
    ctx: RequestContext,
    *,
    name: str,
    geometry: str,
    fields: list[EditorField],
    template_id: uuid.UUID | None = None,
    base_version: int | None = None,
    ip: str | None = None,
    confirm_mobile_incompatible: bool = False,
) -> tuple[FormTemplateVersion, bool]:
    """Crea la capa o publica otra versión. Devuelve la vigente y si se publicó algo.

    Pasar de `suno/form@1` a `@2` (listas o cálculos) exige
    `confirm_mobile_incompatible`: si no, `MobileIncompatible`."""
    check_publish_form_template(ctx, _Org(ctx.org_id))
    name = name.strip()
    if not name:
        raise InvalidForm("Escribe el nombre de la capa.")
    if len(name) > 256:
        raise InvalidForm("El nombre admite hasta 256 caracteres.")
    with transaction.atomic():
        # Antes de leer la versión vigente: dos ediciones a la vez no se pisan.
        acquire_org_lock(ctx.org_id)
        previous: FormTemplateVersion | None = None
        if template_id is None:
            definition = _build(name, geometry, fields, {})
            template = scoped_qs(ctx, FormTemplate).create(org_id=ctx.org_id, name=name)
        else:
            previous = latest_version(ctx, template_id)
            if previous.version_number != base_version:
                raise InvalidForm(
                    "Otra persona cambió este formulario mientras lo editabas. "
                    "Vuelve a abrirlo para ver la versión nueva."
                )
            template = previous.template
            renamed = name != display_name(previous)
            definition = _build(name, geometry, fields, previous.definition, renamed=renamed)
            if definition == previous.definition and not renamed:
                return previous, False
            if (
                definition.get("dsl") == DSL_VERSION_2
                and previous.definition.get("dsl") != DSL_VERSION_2
                and not confirm_mobile_incompatible
            ):
                raise MobileIncompatible
            if template.name != name:
                template.name = name
                template.save(update_fields=["name"])
        try:
            version = publish_version(
                ctx, template_id=template.pk, definition=definition, name=name
            )
        except TemplateDefinitionError as exc:
            raise InvalidForm(
                "No se puede publicar: un campo depende de otro que quitaste, cambiaste "
                "de lugar o al que le quitaste una opción."
                if previous is not None
                else "No se puede publicar: revisa las listas, los cálculos y las condiciones, "
                "y que ninguna opción pase de 256 caracteres."
            ) from exc
        record(
            ctx,
            action=AuditAction.TEMPLATE_PUBLISHED,
            target=f"form_template_version:{version.pk}",
            metadata={"version_number": version.version_number, "source": "map"},
            ip=ip,
        )
    return version, True


@dataclass(slots=True)
class _Org:
    org_id: uuid.UUID


def _build(
    name: str,
    geometry: str,
    fields: list[EditorField],
    previous: dict[str, Any],
    *,
    renamed: bool = True,
) -> dict[str, Any]:
    old = {item["key"]: item for item in previous.get("fields", [])}
    drawn = geometry_field(previous)
    used = set(old)
    built: list[dict[str, Any]] = []
    if drawn is None and (geometry or not previous):
        if geometry not in GEOMETRY_LABELS:
            raise InvalidForm("Elige si la capa es de puntos, líneas o polígonos.")
        drawn = {
            "key": _new_key("geometria", used),
            "type": geometry,
            "label": {"es": _GEOMETRY_QUESTION[geometry]},
            "required": True,
        }
        built.append(drawn)
    seen: set[str] = set()
    # Los campos a los que ya se puede hacer referencia, por su `id` en el editor.
    earlier: dict[str, dict[str, Any]] = {}
    if drawn is not None:
        earlier[drawn["key"]] = drawn
    for item in fields:
        if not item.label:
            raise InvalidForm("Todos los campos necesitan un nombre.")
        if len(item.label) > 256:
            raise InvalidForm("El nombre de un campo admite hasta 256 caracteres.")
        kept = old.get(item.key)
        if kept is not None and (item.key in seen or kept is drawn):
            raise InvalidForm("Hay un campo repetido. Recarga la página.")
        if kept is None:
            if item.type not in EDITABLE_TYPES:
                raise InvalidForm(f"«{item.label}»: elige el tipo de respuesta.")
            question: dict[str, Any] = {
                "key": _new_key(item.label, used),
                "type": item.type,
                "label": {"es": item.label},
            }
        else:
            question = dict(kept)
            if item.label != text_of(kept.get("label")):
                question["label"] = {**kept["label"], "es": item.label}
            seen.add(item.key)
        question["required"] = item.required
        if question["type"] in _CHOICES:
            question["options"] = _options(item, kept)
        _apply_settings(question, item, earlier)
        built.append(question)
        earlier[item.id or question["key"]] = question
    # El campo que dibuja la capa conserva su lugar: otros pueden depender de él.
    if drawn is not None and drawn["key"] in old:
        built.insert(min(list(old).index(drawn["key"]), len(built)), drawn)
    result = {**previous, "fields": built}
    if _uses_v2(built):
        result["dsl"] = DSL_VERSION_2
    elif result.get("dsl") == DSL_VERSION_2:
        result["dsl"] = DSL_VERSION
    if renamed:
        result["title"] = {**(previous.get("title") or {}), "es": name}
    return result


def _uses_v2(fields: list[dict[str, Any]]) -> bool:
    return any(f["type"] in V2_TYPES or _uses_v2(f.get("fields", [])) for f in fields)


def _apply_settings(
    question: dict[str, Any], item: EditorField, earlier: dict[str, dict[str, Any]]
) -> None:
    """Pasa a la definición lo configurado. Solo se comprueba aquí lo que merece un mensaje
    propio; el resto (tipos, rangos, qué se puede usar en qué) lo decide el meta-schema."""
    given = item.settings
    kind = question["type"]

    def key_of(reference: Any) -> str:
        found = earlier.get(reference) if isinstance(reference, str) else None
        if found is None:
            raise InvalidForm(
                f"«{item.label}» usa un campo que quitaste o que está más abajo. "
                "Elige otro o súbelo."
            )
        return str(found["key"])

    def put(key: str, value: Any) -> None:
        if value is None or value == "":
            question.pop(key, None)
        else:
            question[key] = value

    if "help" in given:
        text = str(given["help"] or "").strip()
        if len(text) > 256:
            raise InvalidForm(f"«{item.label}»: la ayuda admite hasta 256 caracteres.")
        if text != text_of(question.get("help")):
            put("help", {**(question.get("help") or {}), "es": text} if text else None)
    if kind in _NUMBERS:
        for key in ("min", "max"):
            if key in given:
                put(key, given[key])
        low, high = question.get("min"), question.get("max")
        if _is_number(low) and _is_number(high) and low > high:
            raise InvalidForm(f"«{item.label}»: el mínimo es mayor que el máximo.")
    if kind == "lookup":
        if "source" not in question:
            question["source"] = given.get("source")
        if "parent" in given:
            put("parent", key_of(given["parent"]) if given["parent"] else None)
    elif kind == "reference":
        if "from" in given or "field" not in question:
            question["field"] = key_of(given.get("from"))
            put("property", given.get("property"))
    elif kind == "calculated":
        if "formula" in given or "formula" not in question:
            question["formula"] = _formula(given.get("formula"), key_of, item.label)
        for key, default in (("decimals", 2), ("format", "number")):
            question[key] = given.get(key, question.get(key, default))
    if kind in V2_TYPES and kind != "lookup":
        question["required"] = False
    if "condition" in given:
        put("visible_if", _condition(given["condition"], key_of, earlier, item.label))


def _is_number(value: Any) -> TypeGuard[float]:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _formula(node: Any, key_of: Callable[[Any], str], label: str, depth: int = 1) -> Any:
    """El árbol con las claves definitivas. La forma la valida el meta-schema."""
    if not isinstance(node, dict) or depth > MAX_FORMULA_DEPTH:
        raise InvalidForm(
            f"«{label}»: escribe la operación."
            if depth == 1
            else f"«{label}»: la operación es demasiado larga. Divídela en dos cálculos."
        )
    result = {key: value for key, value in node.items() if value is not None}
    if node.get("op") == "field":
        result["field"] = key_of(node.get("field"))
    elif isinstance(node.get("args"), list):
        result["args"] = [_formula(arg, key_of, label, depth + 1) for arg in node["args"]]
    return result


def _condition(
    raw: Any, key_of: Callable[[Any], str], earlier: dict[str, dict[str, Any]], label: str
) -> dict[str, Any] | None:
    if not raw:
        return None
    if not isinstance(raw, dict) or raw.get("op") not in _COMPARISONS + _PRESENCES:
        raise InvalidForm(f"«{label}»: completa la condición.")
    condition = {"op": raw["op"], "field": key_of(raw.get("field"))}
    if raw["op"] in _COMPARISONS:
        value = raw.get("value")
        source = earlier[raw["field"]]
        if source["type"] == "single_choice":
            value = next(
                (o["value"] for o in source["options"] if text_of(o["label"]) == value), None
            )
        if value is None or value == "":
            raise InvalidForm(f"«{label}»: completa la condición.")
        condition["value"] = value
    return condition


def _options(item: EditorField, kept: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not item.options:
        raise InvalidForm(f"«{item.label}»: escribe al menos una opción.")
    if len(set(item.options)) != len(item.options):
        raise InvalidForm(f"«{item.label}»: hay opciones repetidas.")
    if len(item.options) > 200:
        raise InvalidForm(f"«{item.label}»: admite hasta 200 opciones.")
    old = {text_of(o["label"]): o for o in (kept or {}).get("options", [])}
    # Un valor ya usado no se recicla para otra opción: los registros lo guardan.
    used = {o["value"] for o in old.values()}
    return [
        old.get(text) or {"value": _new_key(text, used, digits=True), "label": {"es": text}}
        for text in item.options
    ]


def _new_key(text: str, used: set[str], *, digits: bool = False) -> str:
    """Un identificador estable a partir del texto, distinto de los de `used`."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    base = re.sub(r"[^a-z0-9]+", "_", plain).strip("_")[:50]
    if not base or not (digits or base[0].isalpha()):
        base = f"campo_{base}".rstrip("_")
    key, number = base, 2
    while key in used:
        key, number = f"{base}_{number}", number + 1
    used.add(key)
    return key


def form_layers(versions: Iterable[FormTemplateVersion]) -> list[tuple[FormTemplateVersion, str]]:
    """Cada formulario con el tipo de geometría que dibuja (vacío si ninguno)."""
    return [(v, (geometry_field(v.definition) or {}).get("type", "")) for v in versions]
