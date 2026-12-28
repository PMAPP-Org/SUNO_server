# Imagen del servicio `backup` (ISO 27001 A.8.13). Ver infra/backup/README.md.
#
# Misma imagen base que el servicio `db` (mismo digest): `pg_dump` y
# `pg_restore` tienen que ser de la misma versión mayor que el servidor.
# Encima: `age` (cifrado con llave pública) y `rclone` (subida S3/R2).
#
# rclone sale de su imagen oficial y no de Debian: el 1.60.1 de Debian falla con
# R2 (501 al comprobar cada subida con `versionId`). El binario es estático.
FROM rclone/rclone:1.76.1@sha256:62dae32d3bf7a5d665b6bdb184ae8a154f94a4ef3481de0172d9f25768166134 AS rclone

FROM postgres:16@sha256:ce81150802644ddfac1db4da9e63be6f2a3818aa6ee98a7a28838aeea65dc37a

RUN apt-get update \
    && apt-get install -y --no-install-recommends age ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=rclone /usr/local/bin/rclone /usr/local/bin/rclone
COPY --chmod=0755 backup.sh restore.sh loop.sh /usr/local/bin/

# El volumen de métricas hereda en su primer montaje el dueño de este
# directorio, así el usuario sin privilegios puede escribir en él.
RUN mkdir /metrics && chown 999:999 /metrics

# Usuario sin privilegios de la propia imagen de postgres (UID 999). El
# contenedor no necesita ser root: solo habla con la BD por red, escribe en
# /tmp (tmpfs en compose) y en el volumen de métricas.
USER 999:999
WORKDIR /tmp

ENTRYPOINT []
CMD ["loop.sh"]
