"""El script de carga (`infra/load/push_load.py`, Paso 25) habla el contrato real.

La prueba de carga solo corre en su workflow manual (`load.yml`). Si el lote
que construye dejara de ser válido (un campo nuevo obligatorio, un cambio en la
plantilla de `bootstrap_demo`), se descubriría allí, tarde y con 50 hilos. Aquí
se comprueba en cada PR: el lote de `batch()` se aplica entero, operación por
operación, contra una organización sembrada con el mismo `bootstrap_demo`.
"""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path

from django.core.management import call_command
from django.test import Client, TestCase

from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

SCRIPT = Path(__file__).resolve().parents[4] / "infra" / "load" / "push_load.py"
PASSWORD = "una-contraseña-de-carga-larga-42"


def _load_script():
    spec = importlib.util.spec_from_file_location("push_load", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # `dataclass` resuelve las anotaciones buscando el módulo en sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@skip_without_db
class LoadScriptContractTests(TestCase):
    def setUp(self) -> None:
        self.script = _load_script()
        call_command(
            "bootstrap_demo",
            "--org-name=Org carga contrato",
            "--username=carga-contrato",
            f"--password={PASSWORD}",
            "--extra-agents=1",
            stdout=io.StringIO(),
        )
        self.client = Client()

    def _post(self, path: str, body: object, token: str | None = None):
        extra = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token else {}
        return self.client.post(
            path, data=json.dumps(body), content_type="application/json", **extra
        )

    def test_the_schema_version_matches_the_server(self) -> None:
        from suno.serverinfo.capabilities import SCHEMA_VERSION

        self.assertEqual(self.script.SCHEMA_VERSION, SCHEMA_VERSION)

    def test_the_usernames_match_bootstrap_demo(self) -> None:
        self.assertEqual(self.script.username_for("carga", 0), "carga")
        self.assertEqual(self.script.username_for("carga", 1), "carga-01")

    def test_a_batch_of_100_is_applied_entirely(self) -> None:
        username = self.script.username_for("carga-contrato", 1)
        device_id = "6f1d5a7e-0b3c-4d2e-9f80-1a2b3c4d5e6f"
        login = self._post(
            "/v1/auth/login",
            {
                "username": username,
                "password": PASSWORD,
                "device_info": {
                    "device_id": device_id,
                    "platform": "android",
                    "app_version": "load-test",
                },
            },
        )
        self.assertEqual(login.status_code, 200, login.content)
        token = login.json()["tokens"]["access_token"]
        bootstrap = self.client.get(
            "/v1/sync/bootstrap", HTTP_AUTHORIZATION=f"Bearer {token}"
        ).json()
        template_version_id = bootstrap["form_template_versions"][0]["id"]

        device = self.script.Device(username=username, device_id=device_id, token=token)
        response = self._post(
            "/v1/sync/push", self.script.batch(device, template_version_id, 100), token
        )

        self.assertEqual(response.status_code, 200, response.content)
        statuses = {result["status"] for result in response.json()["results"]}
        self.assertEqual(len(response.json()["results"]), 100)
        self.assertEqual(statuses, {"applied"}, response.content[:500])

    def test_percentile_is_nearest_rank(self) -> None:
        values = [float(n) for n in range(1, 101)]
        self.assertEqual(self.script.percentile(values, 95), 95.0)
        self.assertEqual(self.script.percentile([0.4], 95), 0.4)


class _FakeApi:
    """`Api` de mentira: cada push tarda `delay` y contesta `status`/`results`."""

    def __init__(self, delay: float = 0.0, status: int = 200, applied: bool = True) -> None:
        import threading

        self.delay = delay
        self.status = status
        self.applied = applied
        self._gate = threading.Lock()

    def call(self, method, path, body=None, token=None):
        import time

        # Un servidor de un solo hilo: las llamadas se atienden de una en una.
        with self._gate:
            time.sleep(self.delay)
        if self.status != 200:
            return self.status, "boom"
        status = "applied" if self.applied else "rejected"
        return 200, {"results": [{"status": status} for _ in body["ops"]]}


class OpenModelPlannerTests(unittest.TestCase):
    """El planificador abierto (#85): llegadas Poisson y latencia desde la hora programada.

    Sin base de datos: es la lógica del script, no el contrato.
    """

    def setUp(self) -> None:
        self.script = _load_script()
        self.devices = [
            self.script.Device(
                username=f"d{n}", device_id=f"00000000-0000-0000-0000-{n:012d}", token="t"
            )
            for n in range(3)
        ]

    def test_the_schedule_is_poisson_with_the_requested_rate(self) -> None:
        import random

        schedule = self.script.poisson_schedule(rate=1.0, duration=20_000.0, rng=random.Random(7))
        self.assertEqual(schedule, sorted(schedule))
        self.assertTrue(all(0 <= t < 20_000.0 for t in schedule))
        # Media de llegadas = λ·T con una tolerancia de unas 4 desviaciones (√20000 ≈ 141).
        self.assertLess(abs(len(schedule) - 20_000), 600)
        gaps = [b - a for a, b in zip(schedule, schedule[1:], strict=False)]
        # Exponencial: la desviación típica es igual a la media.
        mean = sum(gaps) / len(gaps)
        std = (sum((g - mean) ** 2 for g in gaps) / len(gaps)) ** 0.5
        self.assertAlmostEqual(mean, 1.0, delta=0.05)
        self.assertAlmostEqual(std, 1.0, delta=0.05)

    def test_the_schedule_is_reproducible_with_a_seed(self) -> None:
        import random

        first = self.script.poisson_schedule(2.0, 60.0, random.Random(42))
        second = self.script.poisson_schedule(2.0, 60.0, random.Random(42))
        self.assertEqual(first, second)

    def test_latency_counts_from_the_scheduled_time_not_from_the_send(self) -> None:
        """Coordinated omission: cuatro llegadas a la vez contra un servidor que
        atiende de una en una. Medido desde el envío, las cuatro tardarían lo
        mismo; medido desde la hora programada, la última espera a las otras tres.
        """
        result = self.script.run_open(
            _FakeApi(delay=0.05),
            self.devices,
            "tv",
            ops=2,
            schedule=[0.0, 0.0, 0.0, 0.0],
            max_in_flight=4,
        )
        self.assertEqual(result["pushes"], 4)
        self.assertEqual(result["failures"], [])
        self.assertGreaterEqual(result["max_s"], 0.19)
        self.assertLess(result["p50_s"], result["max_s"])

    def test_a_saturated_generator_still_counts_the_wait(self) -> None:
        """Con un solo hilo, la segunda llegada sale tarde: esa demora es latencia."""
        result = self.script.run_open(
            _FakeApi(delay=0.05), self.devices, "tv", ops=1, schedule=[0.0, 0.0], max_in_flight=1
        )
        self.assertGreaterEqual(result["max_s"], 0.095)

    def test_a_5xx_is_a_failure(self) -> None:
        result = self.script.run_open(
            _FakeApi(status=502), self.devices, "tv", ops=1, schedule=[0.0], max_in_flight=1
        )
        self.assertEqual(len(result["failures"]), 1)
        self.assertIn("HTTP 502", result["failures"][0])

    def test_an_operation_not_applied_is_a_failure(self) -> None:
        result = self.script.run_open(
            _FakeApi(applied=False), self.devices, "tv", ops=3, schedule=[0.0], max_in_flight=1
        )
        self.assertEqual(len(result["failures"]), 1)

    def test_a_network_error_is_a_failure_not_a_crash(self) -> None:
        class Broken(_FakeApi):
            def call(self, method, path, body=None, token=None):
                raise ConnectionResetError("reset by peer")

        result = self.script.run_open(
            Broken(), self.devices, "tv", ops=1, schedule=[0.0], max_in_flight=1
        )
        self.assertEqual(len(result["failures"]), 1)
        self.assertIn("error de red", result["failures"][0])

    def test_open_verdict_blocks_on_p95_p99_and_failures(self) -> None:
        verdict = self.script.open_verdict
        ok = {"pushes": 600, "p95_s": 1.0, "p99_s": 2.0, "failures": []}
        self.assertEqual(verdict(ok, p95_max=1.5, p99_max=3.0), [])
        self.assertTrue(verdict({**ok, "p95_s": 1.5}, p95_max=1.5, p99_max=3.0))
        self.assertTrue(verdict({**ok, "p99_s": 3.2}, p95_max=1.5, p99_max=3.0))
        self.assertTrue(verdict({**ok, "failures": ["x"]}, p95_max=1.5, p99_max=3.0))

    def test_the_burst_only_fails_on_errors_never_on_latency(self) -> None:
        verdict = self.script.burst_verdict
        self.assertEqual(verdict({"p95_s": 9.0, "failures": []}), [])
        self.assertTrue(verdict({"p95_s": 0.1, "failures": ["HTTP 500"]}))

    def test_throughput_warning_uses_the_median_of_the_last_four(self) -> None:
        warn = self.script.throughput_warning
        history = [1000.0, 2000.0, 1100.0, 1200.0, 900.0]  # la más antigua primero
        # Mediana de las 4 últimas (2000, 1100, 1200, 900) = 1150; −25 % = 862,5.
        self.assertIsNone(warn(900.0, history))
        self.assertIsNotNone(warn(850.0, history))
        self.assertIsNone(warn(850.0, []), "sin historial no se avisa")

    def test_history_reads_old_and_new_report_formats(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            old = Path(tmp) / "a" / "load-report.json"
            new = Path(tmp) / "b" / "load-report.json"
            old.parent.mkdir()
            new.parent.mkdir()
            old.write_text(
                json.dumps(
                    {"devices": 50, "ops_per_push": 100, "rounds": 3, "throughput_ops_s": 1200.5}
                ),
                encoding="utf-8",
            )
            new.write_text(
                json.dumps(
                    {
                        "devices": 50,
                        "ops_per_push": 100,
                        "burst": {"rounds": 3, "throughput_ops_s": 2000.0},
                    }
                ),
                encoding="utf-8",
            )
            values = self.script.history_throughputs(
                [str(old), str(new)], devices=50, ops=100, rounds=3
            )
            self.assertEqual(sorted(values), [1200.5, 2000.0])

    def test_history_ignores_reports_with_other_parameters(self) -> None:
        """Una corrida manual con 10 dispositivos no es la referencia de una de 50."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, devices, ops, rounds in (
                ("igual", 50, 100, 3),
                ("menos-dispositivos", 10, 100, 3),
                ("otro-lote", 50, 20, 3),
                ("otras-rondas", 50, 100, 1),
            ):
                path = Path(tmp) / f"{name}.json"
                path.write_text(
                    json.dumps(
                        {
                            "devices": devices,
                            "ops_per_push": ops,
                            "burst": {"rounds": rounds, "throughput_ops_s": 1000.0 + devices},
                        }
                    ),
                    encoding="utf-8",
                )
                paths.append(str(path))
            self.assertEqual(
                self.script.history_throughputs(paths, devices=50, ops=100, rounds=3), [1050.0]
            )

    def test_an_open_phase_without_pushes_does_not_pass(self) -> None:
        self.assertTrue(
            self.script.open_verdict({"pushes": 0, "failures": []}, p95_max=1.5, p99_max=3.0)
        )

    def test_an_incomplete_read_is_a_failure_not_a_lost_push(self) -> None:
        """I-1: `http.client.IncompleteRead` (y cualquier respuesta ilegible) se
        cuenta como fallo; ningún push programado desaparece del recuento."""
        import http.client

        class Truncated(_FakeApi):
            def call(self, method, path, body=None, token=None):
                raise http.client.IncompleteRead(b"{", 100)

        class NotJson(_FakeApi):
            def call(self, method, path, body=None, token=None):
                raise json.JSONDecodeError("Expecting value", "", 0)

        for api in (Truncated(), NotJson()):
            with self.subTest(api=type(api).__name__):
                result = self.script.run_open(
                    api, self.devices, "tv", ops=1, schedule=[0.0, 0.0], max_in_flight=2
                )
                self.assertEqual(result["scheduled"], 2)
                self.assertEqual(result["pushes"], 2)
                self.assertEqual(len(result["failures"]), 2)

    def test_open_verdict_fails_when_a_scheduled_push_is_missing(self) -> None:
        verdict = self.script.open_verdict
        ok = {"pushes": 600, "scheduled": 600, "p95_s": 1.0, "p99_s": 2.0, "failures": []}
        self.assertEqual(verdict(ok, p95_max=1.5, p99_max=3.0), [])
        self.assertTrue(verdict({**ok, "pushes": 599}, p95_max=1.5, p99_max=3.0))

    def test_a_phase_that_raises_is_reported_not_lost(self) -> None:
        """La ráfaga (o cualquier fase) que revienta deja su motivo en el informe."""

        def boom() -> dict:
            raise RuntimeError("se cayó el generador")

        result, reasons = self.script.guarded_phase("ráfaga", boom)
        self.assertIn("se cayó el generador", result["error"])
        self.assertEqual(len(reasons), 1)
        self.assertIn("ráfaga", reasons[0])

    def test_the_burst_counts_an_incomplete_read_as_a_failure(self) -> None:
        import http.client

        class Truncated(_FakeApi):
            def call(self, method, path, body=None, token=None):
                raise http.client.IncompleteRead(b"", 10)

        result = self.script.run_burst(Truncated(), self.devices, "tv", ops=1, rounds=1)
        self.assertEqual(result["pushes"], 3)
        self.assertEqual(len(result["failures"]), 3)
        self.assertTrue(self.script.burst_verdict(result))
