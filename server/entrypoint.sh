#!/bin/sh
# SUNO — entrypoint del contenedor `api`. Adaptado del patrón de
# `qfieldcloud/docker-app/entrypoint.sh` ("espera a servicios, luego exec"),
# con las dos tareas adicionales que qfieldcloud reparte en su CI/imagen y
# que aquí hacen falta en el propio arranque: migrar y recolectar estáticos.
set -eu

python wait_for_db.py

python manage.py migrate --noinput
python manage.py collectstatic --noinput

# Métricas de Prometheus de los workers de gunicorn (suno/health/metrics.py,
# ADR-0041): cada worker escribe en este directorio y `/metrics` los suma. Se
# vacía en cada arranque: los archivos de procesos de un arranque anterior
# sumarían peticiones viejas.
PROMETHEUS_MULTIPROC_DIR="${PROMETHEUS_MULTIPROC_DIR:-/tmp/suno-prometheus}"
export PROMETHEUS_MULTIPROC_DIR
rm -rf "$PROMETHEUS_MULTIPROC_DIR"
mkdir -p "$PROMETHEUS_MULTIPROC_DIR"

exec "$@"
