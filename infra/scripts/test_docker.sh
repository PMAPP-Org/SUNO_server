#!/usr/bin/env bash
# Corre pytest (u otro comando) del servidor en Docker, sin Python local:
# un PostgreSQL desechable y python:3.12-slim con requirements-dev.lock
# instalado en un volumen reutilizable (se reinstala si el lock cambia).
#
#   infra/scripts/test_docker.sh [args de pytest]       por defecto: toda la suite
#   SUNO_TEST_WORKERS=0 infra/scripts/test_docker.sh …  en serie (sin pytest-xdist)
#   infra/scripts/test_docker.sh --cmd "ruff check ."    otro comando dentro de server/
#   infra/scripts/test_docker.sh --down                  borra el Postgres y la red
#
# SUNO_TEST_DB / SUNO_TEST_NET / SUNO_TEST_VENV cambian los nombres del
# Postgres, la red y el volumen: dos worktrees pueden correr a la vez sin
# pisarse la base de test. Con SUNO_TEST_DB y sin SUNO_TEST_VENV, el venv es
# "<SUNO_TEST_DB>-venv": tampoco comparten el volumen (que se reinstala si el
# lock cambia, y lo reinstalaría bajo los pies del otro worktree).
#
# pytest corre en paralelo (pytest-xdist) en dos pasadas, como en CI:
#   1. `-n $SUNO_TEST_WORKERS` workers (por defecto `auto`, uno por CPU de
#      Docker), `--dist loadfile` y `-m "not serial"`: cada worker con su BD
#      de test, copiada de una plantilla migrada una sola vez
#      (server/conftest.py, suno/core/tests/dbsupport.py);
#   2. en serie, `-m serial`: las pruebas de rendimiento, que miden tiempo de
#      pared y fallan si otros workers les quitan la CPU.
# Las dos reciben los mismos argumentos (rutas incluidas); una pasada sin
# pruebas que correr (salida 5 de pytest) no cuenta como fallo. Comparten la
# plantilla (`SUNO_TEST_TEMPLATE`), que se borra al terminar. Con
# SUNO_TEST_WORKERS=0 es una sola pasada en serie, como antes de xdist. Para
# medir cobertura de la suite completa, el comando de backend.yml (dos
# pasadas con `--cov-append`) vía --cmd.
set -euo pipefail
export MSYS_NO_PATHCONV=1

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SERVER_DIR="$(cd "$ROOT/server" && { pwd -W 2>/dev/null || pwd; })"
# suno/sync/tests/test_load_script.py importa el script de carga desde la raíz
# del repo (`/infra/load/push_load.py` visto desde /app); en CI está el
# repositorio entero, aquí se monta solo esa carpeta y de solo lectura.
LOAD_DIR="$(cd "$ROOT/infra/load" && { pwd -W 2>/dev/null || pwd; })"
NET="${SUNO_TEST_NET:-suno-test}"
DB="${SUNO_TEST_DB:-suno-test-db}"
VENV="${SUNO_TEST_VENV:-${SUNO_TEST_DB:+${SUNO_TEST_DB}-venv}}"
VENV="${VENV:-suno-test-venv}"

if [ "${1:-}" = "--down" ]; then
	docker rm -f "$DB" >/dev/null 2>&1 || true
	docker network rm "$NET" >/dev/null 2>&1 || true
	exit 0
fi

docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null
if [ -z "$(docker ps -q -f "name=^${DB}$")" ]; then
	docker rm -f "$DB" >/dev/null 2>&1 || true
	docker run -d --name "$DB" --network "$NET" \
		-e POSTGRES_DB=suno -e POSTGRES_USER=suno -e POSTGRES_PASSWORD=test \
		postgres:16-alpine >/dev/null
	# El entrypoint reinicia Postgres una vez tras inicializar: esperar a que
	# responda dos veces seguidas evita conectar justo antes del reinicio.
	until docker exec "$DB" pg_isready -U suno -q && sleep 2 &&
		docker exec "$DB" pg_isready -U suno -q; do sleep 1; done
fi

if [ "${1:-}" = "--cmd" ]; then
	CMD="${2:?falta el comando para --cmd}"
else
	WORKERS="${SUNO_TEST_WORKERS:-auto}"
	if [ "$WORKERS" = 0 ]; then
		CMD="pytest -q -p no:cacheprovider $*"
	else
		# Nombre único por ejecución: dos ejecuciones contra el mismo Postgres
		# no comparten plantilla, y una interrumpida no deja una a medio migrar
		# que otra fuera a reusar.
		TEMPLATE="test_suno_docker_$(date +%s)_$$"
		trap 'docker exec "$DB" psql -q -U suno -d postgres -c "DROP DATABASE IF EXISTS $TEMPLATE" >/dev/null 2>&1 || true' EXIT
		CMD="export SUNO_TEST_TEMPLATE=$TEMPLATE
			pytest -q -p no:cacheprovider -n $WORKERS --dist loadfile -m 'not serial' $*
			a=\$?
			pytest -q -p no:cacheprovider -m serial $*
			b=\$?
			# 5 = sin pruebas que correr: solo es la salida si lo es en las dos.
			[ \$a -eq 5 ] && [ \$b -eq 5 ] && exit 5
			[ \$a -eq 5 ] && a=0
			[ \$b -eq 5 ] && b=0
			[ \$a -eq 0 ] && [ \$b -eq 0 ]"
	fi
fi

docker run --rm --network "$NET" -v "$SERVER_DIR:/app" -v "$LOAD_DIR:/infra/load:ro" -v "$VENV:/venv" -w /app \
	-e POSTGRES_HOST="$DB" -e POSTGRES_PASSWORD=test -e SUNO_REQUIRE_DB=1 \
	-e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" \
	python:3.12-slim sh -c '
		if ! cmp -s requirements-dev.lock /venv/.lock; then
			python -m venv /venv &&
			pip install -q --require-hashes -r requirements-dev.lock &&
			cp requirements-dev.lock /venv/.lock
		fi
		'"$CMD"
