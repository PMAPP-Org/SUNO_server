# ADR-0050: Suite del servidor en paralelo: tres partes por runner y pytest-xdist en cada una

- **Estado:** Aceptada
- **Fecha:** 2026-12-27

## Contexto

El job `lint-and-test` de `backend.yml` corría la suite entera en serie: 3591 pruebas y 7757 subpruebas contra PostgreSQL real. En diciembre de 2026 tardaba unos 28 minutos (la del 2026-12-27 en `master`: 27 min 37 s), con un `timeout-minutes` de 45, y crecía con cada pieza. En local, con `infra/scripts/test_docker.sh`, tardaba 35 min 29 s.

Las mediciones (`--durations`) mostraron dónde se va el tiempo:

- Seis pruebas de migración (ir y volver por el grafo con `MigrationExecutor`) suman unos 700 s de los ~1650 s de CI. La más lenta, `test_rename_visit_migration`, tarda unos 180 s.
- Migrar la BD de test cuesta ~95 s. Se hacía dos veces, porque `test_models.py` migraba por su cuenta en vez de usar la plantilla de `dbsupport`.
- Siete archivos de rendimiento comparan el tiempo de pared con un límite de 1 s (2 s con `CI=true`).

La rama de `master` exige el check «ruff + mypy + pytest + manage.py checks» (ruleset): ese nombre tiene que seguir existiendo y no puede quedar en «skipped» cuando algo falla.

## Decisión

**1. pytest-xdist con `--dist loadfile` y una BD por worker.** `server/conftest.py` llama `test_<NAME>_<worker>` a la BD de cada worker. `loadfile` manda cada archivo entero a un solo worker, así que `setUpModule`/`tearDownModule` siguen corriendo una vez por módulo. Los bloqueos de las pruebas de concurrencia (`pg_advisory_xact_lock`, `select_for_update`) son por base de datos: no se cruzan entre workers.

**2. Una plantilla migrada compartida (`SUNO_TEST_TEMPLATE`).** Si cada worker migrara la suya, las migraciones se pisarían la CPU: con 16 workers, la primera tardaba 290 s en vez de 95. Ahora el primer proceso que necesita la plantilla la crea bajo un `pg_advisory_lock`, y los demás esperan y la copian con `CREATE DATABASE … TEMPLATE`. `test_models.py` pasa a usar `dbsupport`.

**3. Las pruebas de rendimiento van en serie (`pytestmark = pytest.mark.serial`).** En paralelo fallaron 7 de 9, con tiempos de 1,08 s a 2,5 s frente al límite de 1 s, porque los demás workers les quitan la CPU. Se corren después, en una segunda pasada `-m serial` que reutiliza la plantilla. No se relajan sus límites.

**4. Tres partes en la matriz y un agregador con el nombre requerido.** Un runner `ubuntu-latest` de 4 vCPU solo da ~2× con xdist. En la emulación local con `--cpuset-cpus=0-3` para Postgres y pytest, la suite completa tardó 21 min 41 s contra 35 min 29 s en serie. Por eso la suite se reparte entre tres jobs `pytest` (`SUNO_TEST_SHARD=K/N`): el archivo i de la lista ordenada va a la parte `i % N + 1`. Cada archivo cae en exactamente una parte, sin lista que mantener a mano. El job `lint-and-test` conserva el nombre del check. Corre con `if: !cancelled()` y falla si `lint` o alguna parte no terminó en `success`. También comprueba que la unión de las partes es la colección completa, sin repetidos, y combina la cobertura de las tres para aplicar `fail_under` sobre el total. Lint, mypy y los checks de `manage.py` van en su propio job, en paralelo con las partes.

## Consecuencias

- Mismas pruebas que en serie: 3591 passed, 8 skipped y 7757 subtests, sumando las dos pasadas o las tres partes. La cobertura combinada es igual a la de una pasada (93,68 %; 1795 líneas sin cubrir en los dos casos).
- En local (16 CPU, `test_docker.sh`), dos corridas seguidas tardaron 685 s y 672 s, frente a 2129 s en serie: unas 3,1 veces menos.
- El tiempo de CI está estimado, no medido en GitHub (ver el PR). Partiendo de los 1650 s en serie, cada parte tarda ~8 min y el agregador ~1,5 min: ~10 min en total, frente a 28.
- Cada parte migra una vez (~95 s). Es el precio fijo de cada runner.
- Una prueba nueva que mida tiempo de pared necesita `pytestmark = pytest.mark.serial`. Si no lo lleva, puede fallar en paralelo sin que el código haya cambiado.
- `test_docker.sh` hace lo mismo en local: dos pasadas, con `SUNO_TEST_WORKERS` (por defecto `auto`; `0` corre en serie como antes).
- Cambiar el número de partes es editar la lista `matrix.shard`.

## Alternativas descartadas

- **Solo xdist, en un único job:** ~2× en un runner de 4 vCPU, porque las pruebas de migración y la CPU compartida con Postgres lo limitan. Quedaría en ~16 min.
- **Partes por grupos de apps:** cada app nueva habría que añadirla a mano a un grupo, y una que faltara dejaría pruebas sin correr en silencio. El reparto por índice no necesita lista.
- **`--dist load` o `worksteal` (por prueba):** reparten las pruebas de un módulo entre varios workers, y cada uno repite `setUpModule`, es decir, recrea la BD.
- **Relajar los límites de las pruebas de rendimiento en paralelo:** dejarían de medir lo que prometen.
- **`fsync=off` en el Postgres de test:** con 16 workers bajó la pasada de 844 s a 710 s en local. En CI habría que tocar el servicio con `ALTER SYSTEM`, y la ganancia no justifica la pieza extra. Queda como mejora posible.
- **`--nomigrations` / `--reuse-db` de pytest-django:** el proyecto no usa pytest-django, y las pruebas de migración necesitan el grafo real.

## Referencias

- `server/conftest.py`, `server/suno/core/tests/dbsupport.py`, `.github/workflows/backend.yml`, `infra/scripts/test_docker.sh`.
