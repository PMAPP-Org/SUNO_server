"""Prueba de carga de `POST /v1/sync/push` (Paso 25; riesgo S-05; criterio de ADR-0041).

Dos fases, contra dispositivos de la **misma organización** (el peor caso del
`pg_advisory_xact_lock(org_id)`, que serializa los pushes de una organización):

1. **`open` — la que bloquea.** Modelo **abierto**: los pushes llegan según un
   proceso de Poisson de tasa `--rate` (por defecto 1 push/s) durante
   `--duration` segundos (por defecto 600), cada uno de un dispositivo al azar y
   con `--ops` operaciones. Las llegadas no dependen de lo que tarde el
   servidor: si se atrasa, la cola crece y se ve. La latencia se mide **desde la
   hora programada** de la llegada, no desde que un hilo queda libre para
   enviarla; así no hay *coordinated omission* (Gil Tene). Falla si el p95 llega
   a `--p95-max` (1,5 s), si el p99 llega a `--p99-max` (3 s), o si hay algún
   error HTTP o de red o alguna operación sin aplicar.

2. **`burst` — solo se reporta.** La ráfaga histórica: `--devices` dispositivos
   esperan en una barrera y envían a la vez, `--rounds` rondas. Es una medida de
   **capacidad** (tiempo de drenaje, ops/s), no un SLO: su p95 no hace fallar la
   prueba. Sí la hace fallar un 5xx, un error de red o una operación sin
   aplicar, porque eso es un bug y no un problema de rendimiento. Si se le pasa
   `--history` con informes anteriores, avisa (sin fallar) cuando el throughput
   cae más de un 25 % frente a la mediana de los 4 últimos.

Comprueba también que el trabajo fue real: cada respuesta es 200 y todas las
operaciones quedan `applied`. Una latencia buena con operaciones rechazadas no
cuenta.

Uso (contra el stack de `infra/docker-compose.yml`, como en `.github/workflows/load.yml`):

    LOAD_PASSWORD=… python infra/load/push_load.py \
        --base-url https://api.suno.localhost --cafile caddy-root.crt \
        --username carga --devices 50 --ops 100 --report load-report.json

Los agentes los crea `manage.py bootstrap_demo --username carga --extra-agents 49`
(`carga`, `carga-01` … `carga-49`). La contraseña va por variable de entorno, no
por argumento (no aparece en la lista de procesos). El script inicia las
sesiones al empezar y las renueva antes de la siguiente fase si van a caducar
(el access token dura 15 min y la fase abierta, 10).

Solo biblioteca estándar: nada que instalar en el runner ni en el servidor.
TLS siempre verificado: con la CA interna de Caddy se pasa `--cafile`; no hay
opción para desactivar la verificación.
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import os
import random
import ssl
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

#: Debe coincidir con `suno/serverinfo/capabilities.py::SCHEMA_VERSION`.
SCHEMA_VERSION = 2

#: Caída de throughput de la ráfaga, frente a la mediana reciente, que merece aviso.
THROUGHPUT_DROP = 0.25
#: Cuántos informes anteriores entran en esa mediana.
HISTORY_WINDOW = 4
#: Edad máxima de las sesiones que una fase reutiliza de la anterior. El access
#: token dura 15 min (ADR-008); por encima de esto se inicia sesión de nuevo.
SESSION_REUSE_S = 13 * 60


@dataclass
class Device:
    username: str
    device_id: str
    token: str


class Caller(Protocol):
    def call(
        self, method: str, path: str, body: Any = None, token: str | None = None
    ) -> tuple[int, Any]: ...


class Api:
    def __init__(self, base_url: str, cafile: str | None, timeout: float) -> None:
        # Solo https: `urlopen` aceptaría también `file:` u otros esquemas.
        if not base_url.startswith("https://"):
            raise ValueError("la URL base tiene que ser https://")
        self.base_url = base_url.rstrip("/")
        self.context = ssl.create_default_context(cafile=cafile)
        self.timeout = timeout

    def call(
        self, method: str, path: str, body: Any = None, token: str | None = None
    ) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base_url + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            # El esquema es siempre https (validado en __init__) y TLS se verifica.
            with urllib.request.urlopen(  # nosec B310  # nosemgrep: dynamic-urllib-use-detected
                request, context=self.context, timeout=self.timeout
            ) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode(errors="replace")[:500]


def username_for(prefix: str, index: int) -> str:
    return prefix if index == 0 else f"{prefix}-{index:02d}"


def log_in(api: Caller, username: str, password: str) -> Device:
    device_id = str(uuid.uuid4())
    status, body = api.call(
        "POST",
        "/v1/auth/login",
        {
            "username": username,
            "password": password,
            "device_info": {
                "device_id": device_id,
                "platform": "android",
                "app_version": "load-test",
            },
        },
    )
    if status != 200:
        raise SystemExit(f"login de {username} falló: {status} {body}")
    return Device(username=username, device_id=device_id, token=body["tokens"]["access_token"])


def batch(device: Device, template_version_id: str, ops: int) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {
        "schema_version": SCHEMA_VERSION,
        "device_id": device.device_id,
        "batch_uuid": str(uuid.uuid4()),
        "ops": [
            {
                "op_uuid": str(uuid.uuid4()),
                "entity": "record",
                "op_type": "create",
                "base_version": None,
                "payload": {
                    "id": str(uuid.uuid4()),
                    "template_version_id": template_version_id,
                    "answers": {"altura_cm": n, "notas": "prueba de carga"},
                    "captured_at": now,
                    "device_id": device.device_id,
                    "lat": 4.6,
                    "lon": -74.08,
                },
            }
            for n in range(ops)
        ],
    }


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    rank = max(0, math.ceil(pct / 100 * len(ordered)) - 1)
    return ordered[rank]


def poisson_schedule(rate: float, duration: float, rng: random.Random) -> list[float]:
    """Instantes de llegada (s desde el inicio) de un proceso de Poisson de tasa `rate`.

    Intervalos entre llegadas exponenciales de media `1/rate`: el modelo de
    llegadas independientes que describe S-05 mejor que una barrera.
    """
    if rate <= 0 or duration <= 0:
        raise ValueError("rate y duration tienen que ser positivos")
    arrivals: list[float] = []
    t = rng.expovariate(rate)
    while t < duration:
        arrivals.append(t)
        t += rng.expovariate(rate)
    return arrivals


def push_failure(device: Device, ops: int, status: int, response: Any) -> str | None:
    """`None` si el push fue un éxito real (200 y todo `applied`); si no, el motivo."""
    if status != 200:
        return f"{device.username}: HTTP {status} {str(response)[:200]}"
    results = response.get("results", []) if isinstance(response, dict) else []
    not_applied = [r for r in results if r.get("status") != "applied"]
    if len(results) != ops or not_applied:
        return f"{device.username}: {len(not_applied)} operaciones sin aplicar"
    return None


def _timed_push(
    api: Caller, device: Device, payload: dict[str, Any], ops: int
) -> tuple[float, str | None]:
    """Envía un lote; devuelve el instante de fin y el fallo, si lo hubo."""
    try:
        status, response = api.call("POST", "/v1/sync/push", payload, token=device.token)
    except (OSError, urllib.error.URLError, http.client.HTTPException) as error:
        # Conexión rechazada, reseteada, cortada a mitad (`IncompleteRead`) o
        # timeout: un fallo, no un hilo muerto.
        return time.perf_counter(), f"{device.username}: error de red {error!r}"
    except ValueError as error:
        # `json.JSONDecodeError`: el servidor contestó algo que no es JSON.
        return time.perf_counter(), f"{device.username}: respuesta ilegible {error!r}"
    except Exception as error:  # noqa: BLE001 — un push que revienta se cuenta, no se pierde
        return time.perf_counter(), f"{device.username}: excepción {error!r}"
    return time.perf_counter(), push_failure(device, ops, status, response)


def _summary(latencies: list[float], failures: list[str], ops: int, wall: float) -> dict[str, Any]:
    if not latencies:
        return {"pushes": 0, "failures": failures}
    return {
        "pushes": len(latencies),
        "operations": len(latencies) * ops,
        "p50_s": round(statistics.median(latencies), 3),
        "p95_s": round(percentile(latencies, 95), 3),
        "p99_s": round(percentile(latencies, 99), 3),
        "max_s": round(max(latencies), 3),
        "wall_s": round(wall, 3),
        "throughput_ops_s": round(len(latencies) * ops / wall, 1) if wall > 0 else None,
        "failures": failures,
    }


def run_open(
    api: Caller,
    devices: Sequence[Device],
    template_version_id: str,
    *,
    ops: int,
    schedule: Sequence[float],
    max_in_flight: int,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Fase abierta: un push por llegada programada, latencia desde la hora programada.

    El hilo principal despacha cada llegada a su hora a un pool de
    `max_in_flight` hilos. Si el pool está lleno, la llegada espera en la cola
    del pool, y esa espera **cuenta** como latencia: es la que vería un
    dispositivo real, que no deja de existir porque el generador vaya lento.
    """
    rng = rng or random.Random()  # nosec B311 — elegir dispositivo, no criptografía
    latencies: list[float] = []
    failures: list[str] = []
    late: list[float] = []
    lock = threading.Lock()

    def one(device: Device, payload: dict[str, Any], scheduled: float) -> None:
        finished, failure = _timed_push(api, device, payload, ops)
        with lock:
            latencies.append(finished - scheduled)
            if failure:
                failures.append(failure)

    started = time.perf_counter()
    futures = []
    with ThreadPoolExecutor(max_workers=max_in_flight) as pool:
        for offset in schedule:
            device = rng.choice(list(devices))
            # El lote se construye antes de su hora: no es trabajo del servidor.
            payload = batch(device, template_version_id, ops)
            scheduled = started + offset
            delay = scheduled - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                late.append(-delay)
            futures.append(pool.submit(one, device, payload, scheduled))
    wall = time.perf_counter() - started
    for future in futures:
        # `one` no debería lanzar nada (`_timed_push` lo convierte en fallo); si
        # aun así algo escapa, aparece aquí y no como un push que nunca existió.
        try:
            future.result()
        except Exception as error:  # noqa: BLE001
            failures.append(f"excepción en el generador: {error!r}")
    result = _summary(latencies, failures, ops, wall)
    result["scheduled"] = len(schedule)
    # Si el generador mismo se atrasa, el resultado no es fiable: se reporta.
    result["dispatch_late_max_s"] = round(max(late), 3) if late else 0.0
    return result


def run_burst(
    api: Caller,
    devices: Sequence[Device],
    template_version_id: str,
    *,
    ops: int,
    rounds: int,
) -> dict[str, Any]:
    """Fase de ráfaga: todos los dispositivos a la vez, tras una barrera, `rounds` veces."""
    latencies: list[float] = []
    failures: list[str] = []
    lock = threading.Lock()

    def push(device: Device, barrier: threading.Barrier) -> None:
        payload = batch(device, template_version_id, ops)
        barrier.wait()
        sent = time.perf_counter()
        finished, failure = _timed_push(api, device, payload, ops)
        with lock:
            latencies.append(finished - sent)
            if failure:
                failures.append(failure)

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=len(devices)) as pool:
        for round_number in range(1, rounds + 1):
            barrier = threading.Barrier(len(devices))
            list(pool.map(lambda d, b=barrier: push(d, b), devices))
            print(f"ráfaga {round_number}/{rounds}: {len(latencies)} pushes", flush=True)
    return _summary(latencies, failures, ops, time.perf_counter() - started)


def open_verdict(result: dict[str, Any], *, p95_max: float, p99_max: float) -> list[str]:
    """Motivos por los que la fase abierta (la que bloquea) falla; vacío si pasa."""
    reasons = [f"error: {failure}" for failure in result.get("failures", [])]
    if result.get("pushes", 0) == 0:
        reasons.append("ningún push medido")
        return reasons
    scheduled = result.get("scheduled", result["pushes"])
    if result["pushes"] != scheduled:
        reasons.append(f"{result['pushes']} pushes medidos de {scheduled} programados")
    if result["p95_s"] >= p95_max:
        reasons.append(f"p95 {result['p95_s']:.3f} s ≥ {p95_max} s (riesgo S-05)")
    if result["p99_s"] >= p99_max:
        reasons.append(f"p99 {result['p99_s']:.3f} s ≥ {p99_max} s")
    return reasons


def burst_verdict(result: dict[str, Any]) -> list[str]:
    """La ráfaga solo falla por errores: su latencia se reporta, no se exige."""
    return [f"error: {failure}" for failure in result.get("failures", [])]


def history_throughputs(
    paths: Sequence[str], *, devices: int, ops: int, rounds: int
) -> list[float]:
    """Throughput de la ráfaga en informes anteriores, en el orden dado.

    Acepta el formato anterior (`throughput_ops_s` en la raíz, informes de
    antes de ADR-0041) y el actual (`burst.throughput_ops_s`). Solo cuentan los
    informes con los mismos `devices`, `ops_per_push` y rondas: una corrida
    manual con otros parámetros no es una referencia. Un archivo ilegible se
    ignora: el aviso es orientativo y no puede tumbar la prueba.
    """
    values: list[float] = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as handle:
                report = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(report, dict):
            continue
        section = report.get("burst", report)
        if not isinstance(section, dict):
            continue
        same = (
            report.get("devices") == devices
            and report.get("ops_per_push") == ops
            and section.get("rounds", report.get("rounds")) == rounds
        )
        if not same:
            continue
        value = section.get("throughput_ops_s")
        if isinstance(value, int | float):
            values.append(float(value))
    return values


def throughput_warning(current: float, history: Sequence[float]) -> str | None:
    """Aviso si `current` cae más de `THROUGHPUT_DROP` frente a la mediana de los
    `HISTORY_WINDOW` informes más recientes (`history`, el más antiguo primero)."""
    recent = list(history)[-HISTORY_WINDOW:]
    if not recent:
        return None
    reference = statistics.median(recent)
    if current < reference * (1 - THROUGHPUT_DROP):
        return (
            f"throughput de la ráfaga {current:.0f} ops/s, más de un "
            f"{THROUGHPUT_DROP:.0%} por debajo de la mediana reciente ({reference:.0f} ops/s)"
        )
    return None


def guarded_phase(name: str, run: Callable[[], dict[str, Any]]) -> tuple[dict[str, Any], list[str]]:
    """Corre una fase; si revienta, su error queda en el informe como un fallo."""
    try:
        return run(), []
    except Exception as error:  # noqa: BLE001 — el informe se escribe pase lo que pase
        return {"error": repr(error), "pushes": 0, "failures": []}, [f"{name}: excepción {error!r}"]


def _devices(api: Caller, username: str, password: str, count: int) -> list[Device]:
    return [log_in(api, username_for(username, i), password) for i in range(count)]


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--cafile", help="CA en la que confiar (p. ej. la raíz interna de Caddy)")
    parser.add_argument("--username", default="carga")
    parser.add_argument("--devices", type=int, default=50)
    parser.add_argument("--ops", type=int, default=100)
    parser.add_argument(
        "--phases", default="open,burst", help="fases a correr, en orden: open, burst"
    )
    parser.add_argument("--rate", type=float, default=1.0, help="open: pushes/s (Poisson)")
    parser.add_argument("--duration", type=float, default=600.0, help="open: segundos")
    parser.add_argument("--seed", type=int, help="open: semilla del calendario de llegadas")
    parser.add_argument("--max-in-flight", type=int, default=200, help="open: hilos del pool")
    parser.add_argument("--p95-max", type=float, default=1.5, help="open: segundos")
    parser.add_argument("--p99-max", type=float, default=3.0, help="open: segundos")
    parser.add_argument("--rounds", type=int, default=3, help="burst: rondas")
    parser.add_argument(
        "--history",
        nargs="*",
        default=[],
        help="burst: informes anteriores, el más antiguo primero",
    )
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--report", help="archivo JSON con el resultado")
    args = parser.parse_args()
    if not args.base_url.startswith("https://"):
        parser.error("--base-url tiene que ser https://")
    password = os.environ.get("LOAD_PASSWORD")
    if not password:
        parser.error("falta LOAD_PASSWORD en el entorno")
    phases = [phase.strip() for phase in args.phases.split(",") if phase.strip()]
    if not phases or set(phases) - {"open", "burst"}:
        parser.error("--phases admite open y burst")

    api = Api(args.base_url, args.cafile, args.timeout)
    report: dict[str, Any] = {
        "devices": args.devices,
        "ops_per_push": args.ops,
        "warnings": [],
    }
    reasons: list[str] = []
    devices: list[Device] = []
    logged_in_at = 0.0
    template_version_id = ""

    def open_phase() -> dict[str, Any]:
        rng = random.Random(args.seed)  # nosec B311 — calendario de carga, no criptografía
        schedule = poisson_schedule(args.rate, args.duration, rng)
        print(f"abierta: {len(schedule)} llegadas en {args.duration:.0f} s", flush=True)
        result = run_open(
            api,
            devices,
            template_version_id,
            ops=args.ops,
            schedule=schedule,
            max_in_flight=args.max_in_flight,
            rng=rng,
        )
        result.update(
            rate_per_s=args.rate,
            duration_s=args.duration,
            p95_max_s=args.p95_max,
            p99_max_s=args.p99_max,
        )
        return result

    def burst_phase() -> dict[str, Any]:
        result = run_burst(api, devices, template_version_id, ops=args.ops, rounds=args.rounds)
        result["rounds"] = args.rounds
        return result

    try:
        for phase in phases:
            # Sesiones nuevas solo si las anteriores están cerca de caducar: así
            # una fase abierta corta no dispara el límite de logins por IP (60/min).
            if not devices or time.monotonic() - logged_in_at > SESSION_REUSE_S:
                devices = _devices(api, args.username, password, args.devices)
                logged_in_at = time.monotonic()
                status, body = api.call("GET", "/v1/sync/bootstrap", token=devices[0].token)
                if status != 200 or not body["form_template_versions"]:
                    raise SystemExit(f"bootstrap sin plantilla publicada: {status} {body}")
                template_version_id = body["form_template_versions"][0]["id"]

            if phase == "open":
                result, errors = guarded_phase("abierta", open_phase)
                reasons += errors
                if not errors:
                    reasons += [
                        f"abierta: {r}"
                        for r in open_verdict(result, p95_max=args.p95_max, p99_max=args.p99_max)
                    ]
            else:
                result, errors = guarded_phase("ráfaga", burst_phase)
                reasons += errors + [f"ráfaga: {r}" for r in burst_verdict(result)]
                throughput = result.get("throughput_ops_s")
                if throughput is not None:
                    history = history_throughputs(
                        args.history, devices=args.devices, ops=args.ops, rounds=args.rounds
                    )
                    warning = throughput_warning(throughput, history)
                    if warning:
                        report["warnings"].append(warning)
            report[phase] = result
    except SystemExit as error:
        # Login o bootstrap imposibles: también queda en el informe.
        reasons.append(str(error))
    finally:
        report["passed"] = not reasons
        report["failures"] = reasons
        if args.report:
            with open(args.report, "w", encoding="utf-8") as handle:
                json.dump(report, handle, indent=2, ensure_ascii=False)

    print(json.dumps(report, indent=2, ensure_ascii=False))
    for warning in report["warnings"]:
        # Anotación de GitHub Actions: se ve en el resumen sin fallar el job.
        print(f"::warning title=Prueba de carga::{warning}")
    for reason in reasons:
        print(f"FALLO: {reason}", file=sys.stderr)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
