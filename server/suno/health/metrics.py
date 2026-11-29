"""Métricas de la aplicación para el Prometheus de ADR-014 (#85, ADR-0041).

Una sola, a propósito: el histograma de latencia de `POST /v1/sync/push`, que
es el disparador de migración de ADR-0010 ("p95 de `/sync/push` por encima de
2 s de forma sostenida"). Hasta ahora ese disparador no se podía medir en
producción: el monitoreo solo veía las sondas del blackbox a `healthz`/`readyz`.

**Quién lo mide.** `SyncPushLatencyMiddleware`, el primero de la cadena: cubre
la autenticación, el parseo del lote, la espera del lock por organización, la
transacción y la serialización de la respuesta, es decir, todo el tiempo del
servidor salvo Caddy.

**Varios procesos.** gunicorn corre tres workers; cada uno lleva su propio
contador. Con `PROMETHEUS_MULTIPROC_DIR` definida (lo hace `entrypoint.sh` del
contenedor `api`), `prometheus_client` escribe los valores en archivos de ese
directorio y `metrics_view` los suma al servirlos. Sin la variable (tests,
`runserver`) se usa el registro del propio proceso.

**Quién lo puede leer.** Solo Prometheus, por la red interna de compose
(`api:8000/metrics`). Caddy contesta 404 a `/metrics` desde fuera
(`infra/Caddyfile`), y por si acaso la vista también: toda petición que llega a
través de Caddy trae `X-Forwarded-For`, y una así no ve las métricas. Las
métricas no llevan datos de usuarios, pero revelan volumen de uso.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.http import Http404, HttpRequest, HttpResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    REGISTRY,
    CollectorRegistry,
    Histogram,
    generate_latest,
)
from prometheus_client.multiprocess import MultiProcessCollector

__all__ = ["SYNC_PUSH_PATH", "SYNC_PUSH_SECONDS", "SyncPushLatencyMiddleware", "metrics_view"]

SYNC_PUSH_PATH = "/v1/sync/push"

#: Cubos alrededor de los umbrales que importan: 1,5 s (criterio de carga de
#: ADR-0041) y 2 s (disparador de ADR-0010). `histogram_quantile` interpola
#: dentro del cubo, así que hace falta un borde en cada umbral.
SYNC_PUSH_SECONDS = Histogram(
    "suno_sync_push_duration_seconds",
    "Latencia de POST /v1/sync/push en el servidor (sin Caddy), por clase de estado.",
    labelnames=("status",),
    buckets=(0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0, 30.0),
)


def _status_class(code: int) -> str:
    return f"{code // 100}xx"


class SyncPushLatencyMiddleware:
    """Observa la duración de cada `POST /v1/sync/push`. El resto pasa de largo.

    Síncrono y asíncrono (`sync_capable`/`async_capable`): bajo ASGI con una
    cadena async no obliga a Django a saltar a un hilo solo por él.
    """

    sync_capable = True
    async_capable = True

    def __init__(self, get_response: Callable[[HttpRequest], Any]) -> None:
        self.get_response = get_response
        self._is_async = iscoroutinefunction(get_response)
        if self._is_async:
            markcoroutinefunction(self)

    def __call__(self, request: HttpRequest) -> Any:
        if self._is_async:
            return self.__acall__(request)
        if not _observed(request):
            return self.get_response(request)
        started = time.perf_counter()
        status = 500
        try:
            response = self.get_response(request)
            status = response.status_code
            return response
        finally:
            _observe(status, started)

    async def __acall__(self, request: HttpRequest) -> HttpResponse:
        if not _observed(request):
            return await self.get_response(request)
        started = time.perf_counter()
        status = 500
        try:
            response = await self.get_response(request)
            status = response.status_code
            return response
        finally:
            _observe(status, started)


def _observed(request: HttpRequest) -> bool:
    return request.path == SYNC_PUSH_PATH and request.method == "POST"


def _observe(status: int, started: float) -> None:
    # Una excepción sin manejar también es una petición, y lenta o no cuenta
    # como 5xx: si no se observara, el p95 mejoraría justo cuando el servidor
    # falla.
    SYNC_PUSH_SECONDS.labels(status=_status_class(status)).observe(time.perf_counter() - started)


def _registry() -> CollectorRegistry:
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        MultiProcessCollector(registry)
        return registry
    return REGISTRY


def metrics_view(request: HttpRequest) -> HttpResponse:
    """`GET /metrics` en formato de exposición de Prometheus, solo desde la red interna."""
    if request.method != "GET" or "HTTP_X_FORWARDED_FOR" in request.META:
        raise Http404
    return HttpResponse(generate_latest(_registry()), content_type=CONTENT_TYPE_LATEST)
