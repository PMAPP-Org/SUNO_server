"""Arranque de la base de datos de test, compartido por los módulos que la necesitan.

El proyecto no usa `pytest-django` (ver `server/conftest.py`), así que cada
módulo de test que toque PostgreSQL tiene que crear y destruir la BD de test a
mano. `test_models.py` (Paso 5) lo hacía en línea y documenta el patrón entero;
este módulo lo extrae para que los demás archivos no lo repitan, y desde la
suite en paralelo también `test_models.py` lo usa (migraba por su cuenta).

Contrato de uso, en un módulo de test::

    from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database

    setUpModule = setup_test_database
    tearDownModule = teardown_test_database

    @unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
    class MisTests(TestCase): ...

**`SUNO_REQUIRE_DB=1`** (lo que fija CI, ver
`.github/workflows/backend.yml`): si no hay PostgreSQL alcanzable, importar
este módulo falla en tiempo de colección en vez de dejar que los tests se
salten en silencio. Un skip masivo y un verde real no pueden parecerse.

**Migrar una vez por sesión.** Migrar desde cero en cada módulo costaba ~70 s
por módulo en CI con 30 migraciones (la suite pasó de las 2 h). El primer
módulo crea y migra `test_<NAME>` y lo copia a una plantilla
(`test_<NAME>_plantilla`); los siguientes recrean `test_<NAME>` con
`CREATE DATABASE … TEMPLATE`, que copia los archivos en ~1 s. Cada módulo
sigue empezando con una BD recién migrada y vacía, como antes.

**Plantilla compartida (`SUNO_TEST_TEMPLATE`, suite en paralelo).** Con
pytest-xdist cada worker es un proceso con su propia BD (`test_suno_gw0`…,
`server/conftest.py`); si cada uno migrara la suya, N migraciones a la vez
se pisarían la CPU (con 16 workers la primera tardaba ~290 s en vez de ~95).
Con `SUNO_TEST_TEMPLATE=<nombre>` (que el proceso coordinador de xdist fija
solo) hay una única plantilla para todos los procesos: el primero que la
necesita la crea bajo un `pg_advisory_lock` y los demás esperan y copian. El
coordinador la borra al terminar; si la variable la fija quien llama (CI la
reutiliza entre la pasada en paralelo y la de pruebas de rendimiento en
serie), nadie la borra: solo vale para un mismo árbol de migraciones.
"""

from __future__ import annotations

import atexit
import contextlib
import os

from django.conf import settings
from django.db import connection
from django.test.utils import setup_test_environment, teardown_test_environment

REQUIRE_DB_ENV = "SUNO_REQUIRE_DB"


def _probe_database() -> str | None:
    """`None` si hay BD utilizable, o el motivo del skip si no la hay."""
    try:
        connection.ensure_connection()
    except Exception as exc:  # noqa: BLE001 — cualquier fallo de conexión sirve
        return f"PostgreSQL no alcanzable ({type(exc).__name__}: {exc})"
    return None


#: `None` cuando hay base de datos; si no, el motivo legible del skip.
SKIP_REASON: str | None = _probe_database()

if SKIP_REASON is not None and os.environ.get(REQUIRE_DB_ENV) == "1":
    raise RuntimeError(
        f"{REQUIRE_DB_ENV}=1 exige PostgreSQL alcanzable y no lo está: {SKIP_REASON}. "
        "Revisa el servicio `postgres:16` y las variables POSTGRES_* de los jobs "
        "`pytest` en .github/workflows/backend.yml (o, en local, deja "
        f"{REQUIRE_DB_ENV} sin fijar para volver al modo con skip)."
    )

_STATE: dict[str, object] = {}


def setup_test_database() -> None:
    """Crea y migra la BD de test (`test_<NAME>`) una vez por módulo.

    `create_test_db()` devuelve el nombre de la BD de test **nueva** (p.ej.
    `test_suno`), no el original — hay que capturar
    `connection.settings_dict["NAME"]` **antes** de llamarlo. Guardar el
    valor de retorno como si fuera "el nombre a restaurar" (como hacía este
    módulo antes de esta corrección) hace que `teardown_test_database()`
    "restaure" el nombre ya prefijado con `test_`, y el siguiente módulo que
    llame a `create_test_db()` le añade otro prefijo encima — con varios
    módulos de test en una sola sesión de pytest, el nombre acumula un
    `test_` por módulo hasta superar el límite de 63 caracteres de
    PostgreSQL.
    """
    if SKIP_REASON is not None:
        return
    setup_test_environment()
    _STATE["old_name"] = connection.settings_dict["NAME"]
    if "template" in _SESSION:
        _create_from_template()
    elif os.environ.get(SHARED_TEMPLATE_ENV):
        _use_shared_template(os.environ[SHARED_TEMPLATE_ENV])
    else:
        connection.creation.create_test_db(verbosity=0, autoclobber=True)
        _save_template()


#: Nombre de la plantilla común a varios procesos de pytest (ver arriba).
SHARED_TEMPLATE_ENV = "SUNO_TEST_TEMPLATE"

#: Clave del `pg_advisory_lock` que serializa la creación de esa plantilla.
#: Los bloqueos consultivos son por base de datos: todos los procesos lo toman
#: desde la misma, la de mantenimiento (`_nodb_cursor`, `postgres`).
_SHARED_TEMPLATE_LOCK = 0x53554E4F  # "SUNO"


def _use_shared_template(template: str) -> None:
    """Copia la plantilla común; si aún no existe, la crea este proceso.

    El bloqueo se sostiene mientras se migra: los demás procesos esperan en
    `pg_advisory_lock` (~1,5 min, lo que dura migrar una vez) en vez de migrar
    cada uno la suya a la vez. Se suelta solo al cerrar su conexión, también
    si migrar falla: el siguiente proceso lo vuelve a intentar.
    """
    quote = connection.ops.quote_name
    with connection.creation._nodb_cursor() as lock:
        lock.execute("SELECT pg_advisory_lock(%s)", [_SHARED_TEMPLATE_LOCK])
        try:
            lock.execute("SELECT 1 FROM pg_database WHERE datname = %s", [template])
            exists = lock.fetchone() is not None
            if not exists:
                connection.creation.create_test_db(verbosity=0, autoclobber=True)
                test_name = connection.settings_dict["NAME"]
                _execute_without_db(
                    f"CREATE DATABASE {quote(template)} TEMPLATE {quote(test_name)}"
                )
        finally:
            lock.execute("SELECT pg_advisory_unlock(%s)", [_SHARED_TEMPLATE_LOCK])
    _SESSION["template"] = template
    if exists:
        _create_from_template()


#: Nombre de la plantilla migrada de esta sesión (un proceso de pytest).
_SESSION: dict[str, str] = {}

_TEMPLATE_SUFFIX = "plantilla"


def _execute_without_db(*statements: str) -> None:
    """Ejecuta SQL de administración (CREATE/DROP DATABASE) fuera de la BD de test.

    Postgres no copia ni borra una base con conexiones abiertas: se cierra la
    de este hilo antes de ejecutar.
    """
    connection.close()
    with connection.creation._nodb_cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def _save_template() -> None:
    """Copia la BD recién migrada a la plantilla de la sesión."""
    quote = connection.ops.quote_name
    test_name = connection.settings_dict["NAME"]
    template = connection.creation.get_test_db_clone_settings(_TEMPLATE_SUFFIX)["NAME"]
    _execute_without_db(
        f"DROP DATABASE IF EXISTS {quote(template)}",
        f"CREATE DATABASE {quote(template)} TEMPLATE {quote(test_name)}",
    )
    _SESSION["template"] = template
    atexit.register(_drop_template)


def _create_from_template() -> None:
    """Recrea `test_<NAME>` desde la plantilla, como haría `create_test_db()`."""
    quote = connection.ops.quote_name
    test_name = connection.creation._get_test_db_name()
    _execute_without_db(
        f"DROP DATABASE IF EXISTS {quote(test_name)}",
        f"CREATE DATABASE {quote(test_name)} TEMPLATE {quote(_SESSION['template'])}",
    )
    settings.DATABASES[connection.alias]["NAME"] = test_name
    connection.settings_dict["NAME"] = test_name
    connection.ensure_connection()


def _drop_template() -> None:
    """Borra la plantilla al salir del proceso; si falla, la próxima sesión la pisa."""
    template = connection.ops.quote_name(_SESSION["template"])
    with contextlib.suppress(Exception):  # al salir no hay a quién avisar
        _execute_without_db(f"DROP DATABASE IF EXISTS {template}")


def teardown_test_database() -> None:
    """Destruye la BD de test. No deja residuo entre módulos."""
    if SKIP_REASON is not None:
        return
    connection.creation.destroy_test_db(_STATE["old_name"], verbosity=0)
    teardown_test_environment()
