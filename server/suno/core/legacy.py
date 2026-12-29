"""Rutas viejas que se movieron (configuración en dos niveles, ADR-0057).

`moved("<nombre de ruta>")` es una vista que redirige a esa ruta con los mismos argumentos de la
URL y la misma query string. `GET`/`HEAD` → 301 (el traslado es definitivo); cualquier otro
método → 308, que conserva método y cuerpo: un formulario abierto antes del despliegue se
repite en la ruta nueva en vez de perderse.

La redirección no consulta nada ni mira permisos: no revela si un proyecto o una fila existe.
Quien decide el acceso es la ruta nueva (con su `login_required`, su CSRF y sus políticas), igual
que antes. No está exenta de CSRF: un formulario viejo ya trae su token (el navegador lo repite
con el 308) y la ruta nueva lo vuelve a comprobar.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from django.http import HttpRequest, HttpResponse, HttpResponsePermanentRedirect
from django.http.response import HttpResponseRedirectBase
from django.urls import reverse

SAFE_METHODS = frozenset({"GET", "HEAD"})
#: Atributo de la vista con el nombre de la ruta nueva (lo leen las pruebas de rutas).
MOVED_TO = "moved_to"


class HttpResponsePermanentRedirectKeepMethod(HttpResponseRedirectBase):
    """308: como 301, pero el navegador repite el mismo método con el mismo cuerpo."""

    status_code = 308


def target(name: str, request: HttpRequest, kwargs: dict[str, Any]) -> str:
    """La ruta nueva con la query string de la vieja (re-codificada, nunca la cruda)."""
    url = reverse(name, kwargs=kwargs)
    query = request.GET.urlencode()
    return f"{url}?{query}" if query else url


def moved(name: str) -> Callable[..., HttpResponse]:
    """Vista para la ruta vieja de `name`."""

    def view(request: HttpRequest, **kwargs: Any) -> HttpResponse:
        url = target(name, request, kwargs)
        if request.method in SAFE_METHODS:
            return HttpResponsePermanentRedirect(url)
        return HttpResponsePermanentRedirectKeepMethod(url)

    setattr(view, MOVED_TO, name)
    view.__name__ = f"moved_{name.replace(':', '_')}"
    view.__doc__ = f"Ruta vieja: redirige a `{name}` (ADR-0057)."
    return view


def moved_target(view: object) -> str | None:
    """El nombre de la ruta nueva si `view` es una redirección de `moved`; si no, `None`."""
    target_name = getattr(view, MOVED_TO, None)
    return target_name if isinstance(target_name, str) else None
