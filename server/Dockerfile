##########################
# BUILD                  #
##########################
# Instala las dependencias en un stage aparte para no arrastrar caché de pip
# ni artefactos de compilación a la imagen final.
#
# La imagen base va fijada por digest (ISO 27001 A.8.9): el tag solo es
# legible para humanos; Dependabot (ecosistema docker) propone el digest nuevo.
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build

WORKDIR /usr/src/app

COPY requirements.lock ./
# psycopg[binary]==3.3.4 (server/requirements.txt) ya empaqueta libpq: no se
# instala libpq-dev/gcc/python3-dev aquí (diferencia deliberada con
# qfieldcloud/docker-app/Dockerfile, que no fija el extra [binary]).
#
# Se instala el lockfile (requirements.txt + requirements-runtime.txt
# resueltos con hashes) y no las fuentes: con `--require-hashes` el build es
# reproducible y pip rechaza cualquier paquete cuyo contenido no coincida.
RUN pip install --no-cache-dir --require-hashes --prefix=/install -r requirements.lock

##########################
# WEBSERVER RUNTIME      #
##########################
FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS webserver_runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# tzdata: SUNO fija TIME_ZONE="America/Bogota" (config/settings/base.py)
# y necesita la base de datos de zonas horarias del sistema para resolverla.
# --only-upgrade: aplica los parches de seguridad de Debian que la imagen
# base todavía no trae (libpam CVE-2025-6020 y CVE-2024-22365, libzstd,
# zlib CVE-2026-85091 #127, glibc CVE-2026-136270 #157, util-linux
# CVE-2026-53613 y CVE-2026-53615 #167, shadow CVE-2026-150246 #193), sin
# instalar paquetes nuevos. grype los vuelve a comprobar en el CI.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && apt-get install -y --no-install-recommends --only-upgrade \
        libpam0g libpam-modules libpam-modules-bin libpam-runtime libzstd1 zlib1g \
        libc6 libc-bin \
        util-linux util-linux-extra mount bsdutils libblkid1 libmount1 libsmartcols1 libuuid1 \
        login passwd \
    && rm -rf /var/lib/apt/lists/*

# UID/GID numéricos: un orquestador puede verificar `runAsNonRoot` sin
# resolver nombres (hadolint DL3066).
RUN addgroup --system --gid 10001 app && adduser --system --uid 10001 --ingroup app app

WORKDIR /usr/src/app

COPY --from=build /install /usr/local

# El código queda propiedad de root y de solo lectura para el proceso: si
# alguien lograra ejecutar código en el contenedor, no podría reescribir la
# aplicación (OWASP A02/A08). El usuario de runtime solo escribe donde hace
# falta: `staticfiles/` (collectstatic en entrypoint.sh) y `.blobstore/`
# (adaptador LocalFsBlobStore, ADR-007).
COPY . .
RUN mkdir -p staticfiles .blobstore \
    && chmod +x entrypoint.sh \
    && chown -R 10001:10001 staticfiles .blobstore

USER 10001:10001

EXPOSE 8000

ENTRYPOINT ["./entrypoint.sh"]
# uvicorn_worker.UvicornWorker (paquete uvicorn-worker) en vez de la clase
# uvicorn.workers.UvicornWorker empaquetada dentro de uvicorn (deprecada/
# retirada en versiones recientes de uvicorn).
# --keep-alive 75: uvicorn-worker lo pasa como `timeout_keep_alive`. Tiene que
# ser mayor que el `keepalive` del reverse_proxy de Caddy (60 s, infra/Caddyfile);
# con el valor por defecto de gunicorn (2 s) uvicorn cerraba conexiones que
# Caddy seguía reutilizando y salían 502 esporádicos (#113).
CMD ["gunicorn", "config.asgi:application", "--bind", "0.0.0.0:8000", "--worker-class", "uvicorn_worker.UvicornWorker", "--workers", "3", "--keep-alive", "75"]
