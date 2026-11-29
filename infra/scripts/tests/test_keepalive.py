"""Regresión de #113: el keep-alive del upstream dura más que el de Caddy.

Caddy (`reverse_proxy`) reutiliza conexiones ociosas hacia `api:8000`. Si
uvicorn las cierra antes, Caddy puede escribir una petición en un socket que
el otro lado ya cerró y contesta 502 (`connection reset by peer`). La regla:
el tiempo ocioso de Caddy hacia el upstream debe ser menor que el keep-alive
de gunicorn/uvicorn (`--keep-alive`, que uvicorn-worker pasa como
`timeout_keep_alive`).
"""

import json
import pathlib
import re
import unittest

_ROOT = pathlib.Path(__file__).resolve().parents[3]
_UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


def _seconds(text: str) -> float:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)(ms|s|m|h)", text)
    if match is None:
        raise ValueError(f"duración de Caddy no reconocida: {text!r}")
    return float(match.group(1)) * _UNITS[match.group(2)]


def caddy_upstream_keepalive(caddyfile: str) -> float:
    """`keepalive` del transporte http del `reverse_proxy api:8000`."""
    block = re.search(r"reverse_proxy api:8000 \{(.*?)\n\t\}", caddyfile, re.S)
    if block is None:
        raise AssertionError("no se encontró `reverse_proxy api:8000 { … }`")
    keepalive = re.search(r"^\s*keepalive\s+(\S+)\s*$", block.group(1), re.M)
    if keepalive is None:
        raise AssertionError(
            "el reverse_proxy hacia api no fija `transport http { keepalive … }`: "
            "Caddy usaría su valor por defecto (2 min), mayor que el de uvicorn"
        )
    return _seconds(keepalive.group(1))


def gunicorn_keepalive(dockerfile: str) -> float:
    """`--keep-alive` del CMD de gunicorn (por defecto de gunicorn: 2 s)."""
    cmd = next(line for line in dockerfile.splitlines() if line.startswith("CMD "))
    args = json.loads(cmd[len("CMD ") :])
    if "--keep-alive" not in args:
        return 2.0
    return float(args[args.index("--keep-alive") + 1])


class KeepAliveOrderTests(unittest.TestCase):
    def test_caddy_drops_idle_upstream_connections_before_uvicorn(self) -> None:
        caddy = caddy_upstream_keepalive((_ROOT / "infra" / "Caddyfile").read_text("utf-8"))
        upstream = gunicorn_keepalive((_ROOT / "server" / "Dockerfile").read_text("utf-8"))
        self.assertLess(caddy, upstream, f"Caddy {caddy} s debe ser < uvicorn {upstream} s")

    def test_parsers(self) -> None:
        self.assertEqual(_seconds("60s"), 60)
        self.assertEqual(_seconds("2m"), 120)
        self.assertEqual(gunicorn_keepalive('CMD ["gunicorn", "app"]'), 2.0)
        self.assertEqual(gunicorn_keepalive('CMD ["gunicorn", "--keep-alive", "75"]'), 75.0)
        with self.assertRaises(AssertionError):
            caddy_upstream_keepalive("x {\n\treverse_proxy api:8000 {\n\t\theader_up A b\n\t}\n}")


if __name__ == "__main__":
    unittest.main()
