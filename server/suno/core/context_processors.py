"""Context processors de la plataforma web."""

from __future__ import annotations

from django.http import HttpRequest
from django.utils.functional import SimpleLazyObject

from suno.core.project_scope import current_choice


def project_selector(request: HttpRequest) -> dict[str, object]:
    """`project_selector` para la barra superior (ADR-0056). Perezoso: solo consulta si la
    plantilla lo pinta, y reutiliza la elección que el módulo ya resolvió en esta request."""
    return {"project_selector": SimpleLazyObject(lambda: current_choice(request))}
