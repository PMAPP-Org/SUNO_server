"""Context processors de la plataforma web."""

from __future__ import annotations

from django.http import HttpRequest
from django.utils.functional import SimpleLazyObject

from suno.core.menu import sidebar_menu_for
from suno.core.project_scope import current_choice


def project_selector(request: HttpRequest) -> dict[str, object]:
    """`project_selector` para la barra superior (ADR-0056). Perezoso: solo consulta si la
    plantilla lo pinta, y reutiliza la elección que el módulo ya resolvió en esta request."""
    return {"project_selector": SimpleLazyObject(lambda: current_choice(request))}


def sidebar_menu(request: HttpRequest) -> dict[str, object]:
    """`sidebar_menu` para el menú lateral por áreas (ADR-0058). Perezoso como la barra: solo
    se calcula si la plantilla pinta el menú, con la elección y el contexto ya memorizados."""
    return {"sidebar_menu": SimpleLazyObject(lambda: sidebar_menu_for(request))}
