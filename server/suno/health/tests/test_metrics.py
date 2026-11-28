"""Histograma de latencia de `POST /v1/sync/push` y `/metrics` (#85, ADR-0041).

Sin base de datos: un push sin token se contesta 401 antes de tocarla, y eso
basta para ver que el middleware observa la petición.
"""

from __future__ import annotations

import os
import tempfile
from unittest import mock

from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase
from prometheus_client import REGISTRY

from suno.health import metrics

METRIC = "suno_sync_push_duration_seconds"


def observed(status: str) -> float:
    return REGISTRY.get_sample_value(f"{METRIC}_count", {"status": status}) or 0.0


class SyncPushLatencyTests(SimpleTestCase):
    def test_a_push_is_observed_with_its_status_class(self) -> None:
        before = observed("4xx")
        response = Client().post("/v1/sync/push", data="{}", content_type="application/json")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(observed("4xx"), before + 1)

    def test_other_paths_are_not_observed(self) -> None:
        before = {status: observed(status) for status in ("2xx", "4xx", "5xx")}
        Client().get("/v1/healthz")
        Client().get("/v1/sync/push")  # GET: no es un push
        self.assertEqual({status: observed(status) for status in before}, before)

    def test_an_unhandled_exception_counts_as_5xx(self) -> None:
        def boom(request):
            raise RuntimeError("fallo")

        middleware = metrics.SyncPushLatencyMiddleware(boom)
        before = observed("5xx")
        with self.assertRaises(RuntimeError):
            middleware(RequestFactory().post(metrics.SYNC_PUSH_PATH))
        self.assertEqual(observed("5xx"), before + 1)

    def test_the_middleware_also_runs_async(self) -> None:
        """Bajo ASGI, con una cadena async, no fuerza un salto a un hilo."""
        import asyncio

        from asgiref.sync import iscoroutinefunction

        async def view(request):
            return HttpResponse(status=201)

        middleware = metrics.SyncPushLatencyMiddleware(view)
        self.assertTrue(metrics.SyncPushLatencyMiddleware.async_capable)
        self.assertTrue(metrics.SyncPushLatencyMiddleware.sync_capable)
        self.assertTrue(iscoroutinefunction(middleware))
        before = observed("2xx")
        response = asyncio.run(middleware(RequestFactory().post(metrics.SYNC_PUSH_PATH)))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(observed("2xx"), before + 1)

    def test_the_async_branch_counts_an_exception_as_5xx(self) -> None:
        import asyncio

        async def boom(request):
            raise RuntimeError("fallo")

        middleware = metrics.SyncPushLatencyMiddleware(boom)
        before = observed("5xx")
        with self.assertRaises(RuntimeError):
            asyncio.run(middleware(RequestFactory().post(metrics.SYNC_PUSH_PATH)))
        self.assertEqual(observed("5xx"), before + 1)

    def test_the_buckets_have_edges_at_the_thresholds(self) -> None:
        """1,5 s (criterio de carga) y 2 s (disparador de ADR-0010)."""
        middleware = metrics.SyncPushLatencyMiddleware(lambda request: HttpResponse(status=200))
        middleware(RequestFactory().post(metrics.SYNC_PUSH_PATH))
        for edge in ("1.5", "2.0"):
            with self.subTest(edge=edge):
                self.assertIsNotNone(
                    REGISTRY.get_sample_value(f"{METRIC}_bucket", {"status": "2xx", "le": edge})
                )


class MetricsEndpointTests(SimpleTestCase):
    def test_metrics_are_served_in_prometheus_format(self) -> None:
        Client().post("/v1/sync/push", data="{}", content_type="application/json")
        response = Client().get("/metrics")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/plain"))
        self.assertIn(f"{METRIC}_bucket", response.content.decode())

    def test_a_request_through_the_proxy_does_not_see_the_metrics(self) -> None:
        response = Client().get("/metrics", HTTP_X_FORWARDED_FOR="203.0.113.7")
        self.assertEqual(response.status_code, 404)

    def test_only_get(self) -> None:
        self.assertEqual(Client().post("/metrics").status_code, 404)

    def test_multiprocess_mode_reads_the_shared_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(os.environ, {"PROMETHEUS_MULTIPROC_DIR": directory}):
                registry = metrics._registry()
        self.assertIsNot(registry, REGISTRY)
