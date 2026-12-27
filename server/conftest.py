"""Bootstrap de Django para `pytest server/` sin el plugin `pytest-django`.

`.github/workflows/backend.yml` (Paso 3) solo instala `pytest` a secas en
CI, no `pytest-django`. Este conftest hace a mano lo mínimo que ese plugin
haría automáticamente: fijar `DJANGO_SETTINGS_MODULE` y llamar a
`django.setup()` antes de que pytest importe cualquier módulo de test.

**Suite en paralelo (`pytest -n auto --dist loadfile`, pytest-xdist).**

- Cada worker es un proceso con su propia BD de test, `test_<NAME>_<worker>`
  (p. ej. `test_suno_gw0`). Sin esto todos llamarían a la suya `test_suno` y
  se la borrarían unos a otros.
- Todos copian una única plantilla migrada (`SUNO_TEST_TEMPLATE`, ver
  `suno/core/tests/dbsupport.py`): el coordinador le pone nombre antes de
  arrancar los workers y la borra al terminar.
- `--dist loadfile` manda cada archivo entero a un solo worker:
  `setUpModule`/`tearDownModule` (crear y destruir la BD del módulo) corren
  una vez por módulo, como en serie. Los `pg_advisory_xact_lock` y los
  `select_for_update` de las pruebas de concurrencia son por base de datos,
  así que no se cruzan entre workers.
- Las pruebas marcadas `serial` (las de rendimiento, que miden tiempo de
  pared contra un límite) no deben correr junto a otros workers: con todos
  los núcleos ocupados tardan el doble y fallan sin que el código haya
  cambiado. CI y `infra/scripts/test_docker.sh` las corren aparte, en serie
  (`-m serial`), después de la pasada en paralelo (`-m "not serial"`).

**Partes (`SUNO_TEST_SHARD=K/N`, matriz de backend.yml).** Con la variable,
esta sesión corre solo la parte K (de 1 a N) de los archivos de prueba: el
archivo i de la lista ordenada va a la parte `i % N + 1`. Cada archivo cae en
exactamente una parte, también los nuevos, sin lista que mantener a mano; con
`SUNO_TEST_SHARD_LIST=<ruta>` se escribe además la lista de archivos de la
parte, que el job agregador compara con la colección completa.
"""

import contextlib
import os
import uuid

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
django.setup()

from django.db import connections  # noqa: E402 — necesita django.setup()

_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
if _XDIST_WORKER:
    for _alias in connections:
        _db = connections[_alias].settings_dict
        _db["TEST"]["NAME"] = f"test_{_db['NAME']}_{_XDIST_WORKER}"

_TEMPLATE_ENV = "SUNO_TEST_TEMPLATE"
#: Plantilla que este proceso (coordinador de xdist) nombró y debe borrar.
_OWN_TEMPLATE: list[str] = []


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers",
        "serial: mide tiempo de pared contra un límite; correr en serie (`-m serial`)",
    )
    is_controller = not hasattr(config, "workerinput")
    with_workers = bool(getattr(config.option, "numprocesses", None))
    if is_controller and with_workers and not os.environ.get(_TEMPLATE_ENV):
        name = connections["default"].settings_dict["NAME"]
        template = f"test_{name}_xdist_{uuid.uuid4().hex[:12]}"
        os.environ[_TEMPLATE_ENV] = template  # los workers heredan el entorno
        _OWN_TEMPLATE.append(template)


_SHARD_ENV = "SUNO_TEST_SHARD"
_SHARD_LIST_ENV = "SUNO_TEST_SHARD_LIST"


def _shard() -> tuple[int, int] | None:
    """`(K, N)` de `SUNO_TEST_SHARD=K/N`, o `None` sin la variable."""
    raw = os.environ.get(_SHARD_ENV)
    if not raw:
        return None
    index, _, total = raw.partition("/")
    k, n = int(index), int(total)
    if not 1 <= k <= n:
        raise ValueError(f"{_SHARD_ENV}={raw!r}: se espera K/N con 1 <= K <= N")
    return k, n


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items) -> None:
    """Deja solo los archivos de la parte K/N (ver arriba).

    `tryfirst`: el reparto se hace sobre la colección entera, antes de que
    `-m` quite nada, así que un archivo cae en la misma parte en las dos
    pasadas (paralela y `-m serial`). Corre igual en cada worker de xdist,
    que colecciona lo mismo y por tanto reparte igual.
    """
    shard = _shard()
    if shard is None:
        return
    k, n = shard
    root = config.rootpath
    files = sorted({item.path.relative_to(root).as_posix() for item in items})
    mine = {path for i, path in enumerate(files) if i % n == k - 1}
    keep = [item for item in items if item.path.relative_to(root).as_posix() in mine]
    drop = [item for item in items if item.path.relative_to(root).as_posix() not in mine]
    if drop:
        config.hook.pytest_deselected(items=drop)
    items[:] = keep
    listing = os.environ.get(_SHARD_LIST_ENV)
    # Con xdist colecciona cada worker (el coordinador no): escribe solo uno.
    writer = getattr(config, "workerinput", {}).get("workerid", "gw0") == "gw0"
    if listing and writer:
        with open(listing, "w", encoding="utf-8") as out:
            out.writelines(f"{path}\n" for path in sorted(mine))


def pytest_unconfigure(config) -> None:
    if not _OWN_TEMPLATE:
        return
    connection = connections["default"]
    quoted = connection.ops.quote_name(_OWN_TEMPLATE.pop())
    # Sin BD (modo con skip) no hay nada que borrar; si falla, es una base
    # de test desechable con nombre único, que ninguna otra ejecución reusa.
    with contextlib.suppress(Exception), connection.creation._nodb_cursor() as cursor:
        cursor.execute(f"DROP DATABASE IF EXISTS {quoted}")
