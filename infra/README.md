# infra/ — Docker Compose de SUNO

Este directorio contiene el entorno de contenedores del backend, siguiendo
**ADR-010** (`docs/08-arquitectura-propuesta-suno.md`): cuatro
servicios fijos (`caddy`, `api`, `worker`, `db`) definidos en un
`docker-compose.yml` **base**, más overrides por entorno seleccionados con la
variable de entorno `COMPOSE_FILE` (patrón C-16, heredado de
[docs/05 §6.1–6.2](../docs/05-infraestructura-despliegue.md#6-patrón-a-replicar-en-suno)).

No se usan flags `-f` manuales: se combina todo mediante `COMPOSE_FILE` en
`infra/.env`.

## Arranque rápido (desarrollo)

```bash
cd infra
cp .env.example .env
# Editar .env: como mínimo revisar POSTGRES_PASSWORD, DJANGO_SECRET_KEY,
# JWT_SIGNING_KEY, STORAGE_S3_ACCESS_KEY_ID/SECRET_ACCESS_KEY (pueden quedar
# como placeholders de desarrollo, pero deben existir).

bash scripts/check_envvars.sh   # falla si falta alguna variable en .env

docker compose config           # valida el YAML resultante (base + override.dev)
docker compose up db caddy      # arranca Postgres y Caddy (api/worker son
                                 # placeholders hasta los Pasos 4 y 19)
```

`docker compose` se ejecuta **desde `infra/`** para que recoja `infra/.env`
automáticamente (incluida la variable especial `COMPOSE_FILE`, que Docker
Compose lee de ese `.env` antes de resolver qué archivos combinar). Si
prefieres ejecutarlo desde la raíz del repo, usa
`docker compose --project-directory infra ...` o exporta `COMPOSE_FILE` tú
mismo en el shell.

## Selección de entorno vía `COMPOSE_FILE`

| Override | Archivo | Estado | Contenido |
|---|---|---|---|
| Desarrollo | `docker-compose.override.dev.yml` | **Creado en este paso** | Puertos publicados al host, hot-reload placeholder de `api`, SeaweedFS (servicio `s3`, API S3 en `http://localhost:8333`) + `createbuckets`, que crea `STORAGE_S3_BUCKET_NAME` al arrancar, como S3 local (ADR-007/Paso 17), Mailpit para correo saliente simulado (sustituye a MailHog). SeaweedFS sustituye a MinIO, que dejó de publicar imágenes (issue #21); el job `s3-e2e` de `backend.yml` prueba el adaptador S3 contra esa misma imagen. |
| Self-hosted (todo en Docker, un único VPS) | `docker-compose.override.selfhosted.yml` | **Fuera de alcance de este paso** — se crea en un paso posterior de infraestructura de producción (ver Paso 24/25 del plan si aplica despliegue real). Incluirá `db` con volumen persistente en el propio VPS, tal como describe ADR-010. | — |
| Managed (Postgres gestionado externo) | `docker-compose.override.managed.yml` | **Fuera de alcance de este paso**, misma razón. Sustituirá el servicio `db` local por variables de conexión a un Postgres gestionado (ruta de evolución documentada en ADR-010). | — |

La variable se define en `infra/.env` (ver `.env.example`):

```
COMPOSE_FILE=docker-compose.yml:docker-compose.override.dev.yml
```

En Windows nativo (no Git Bash/WSL) el separador de `COMPOSE_FILE` es `;` en
vez de `:`; con Git Bash usa `:` como en Linux/macOS.

## Redes (ADR-0050, ISO 27001 A.8.22)

Ningún servicio usa la red `default` de Compose. Diagrama y tabla completa en
[`docs/arquitectura/contenedores.md`](../docs/arquitectura/contenedores.md#puertos-y-redes).

| Red | `internal` | Miembros | Dónde |
|---|---|---|---|
| `frontend` | no | `caddy`, `api` (+ `blackbox`) | base |
| `backend` | **sí** | `db`, `api`, `worker`, `backup` (+ `postgres-exporter`) | base |
| `egress` | no | `worker`, `backup` | base |
| `monitoring` | **sí** | Prometheus, Alertmanager, Grafana, exporters, `api` | `docker-compose.monitoring.yml` |
| `monitoring-ui` | no | Prometheus, Alertmanager, Grafana | `docker-compose.monitoring.yml` |
| `dev` | no | `db`, `api`, `worker`, `backup`, SeaweedFS (`s3`), `createbuckets`, Mailpit | `docker-compose.override.dev.yml` |

Reglas al tocar los compose:

- **Un servicio nuevo declara sus `networks:`.** Si no, Compose lo pone en
  `default` y no ve a nadie.
- Una red `internal: true` no tiene salida a Internet ni DNS externo, y
  **Docker no publica los puertos** de un contenedor que solo está en redes
  internas: quien publica un puerto necesita también una red no interna (por
  eso existen `monitoring-ui` y `dev`).
- `db` no entra en `frontend`, `egress` ni `monitoring` en producción.
- Comprobación con el stack levantado (la hace la CI en `dast.yml` y
  `monitoring.yml`):

  ```bash
  COMPOSE="docker compose --project-directory infra --env-file infra/.env -f infra/docker-compose.yml" \
    bash infra/scripts/check_network_segregation.sh            # --monitoring con el monitoreo
  ```

Cambiar las redes recrea los contenedores afectados en el siguiente
`docker compose up -d`. Nota del primer despliegue con redes segregadas en
[`docs/operacion/despliegue.md`](../docs/operacion/despliegue.md#release-de-las-redes-segregadas-adr-0050-iso-27001-a822).

## `api` y `worker`: placeholders hasta que exista código

`server/` todavía no tiene código Django (se crea en el **Paso 4**; la cola
de trabajos del **Paso 19**). Por eso, en `docker-compose.yml` base, `api` y
`worker` son placeholders funcionales: imagen `python:3.12-slim` +
`sleep infinity`, para que la topología de servicios/red ya exista y
`docker compose up` no falle, sin escribir código de aplicación en este paso.

Cada servicio tiene, en `docker-compose.yml`, un comentario con las
instrucciones exactas de activación (sustituir `image:` por `build:` contra
`server/`, y `command:` por el proceso real). El override de desarrollo ya
deja preparado el montaje de código fuente (`../server:/app`) para hot-reload
en cuanto exista `manage.py`.

## Caddy y TLS (ADR-010, RD-15)

Un único `Caddyfile` sirve para desarrollo y producción; lo que cambia es el
valor de `CADDY_DOMAIN`:

- **Producción**: `CADDY_DOMAIN=<dominio real>` → Caddy emite y renueva
  automáticamente un certificado Let's Encrypt (ACME). Requiere que el
  dominio resuelva públicamente al VPS y que los puertos 80/443 estén
  abiertos.
- **Desarrollo local**: `CADDY_DOMAIN=localhost` (valor por defecto de
  `.env.example`) → al no ser un nombre DNS público, Caddy usa
  automáticamente su CA interna y sirve HTTPS con un certificado
  autofirmado (aviso de "no confiable" esperado en el navegador la primera
  vez). Alternativa sin TLS en absoluto para pruebas rápidas:
  `CADDY_DOMAIN=:80`.

**RD-15** (hallazgo de seguridad MEDIUM, `docs/07-hallazgos-revision-codigo.md`):
el `Caddyfile` sobrescribe **incondicionalmente** `X-Forwarded-Proto` (junto
con `X-Forwarded-Host`/`X-Forwarded-For`/`Host`) con el valor real de la
conexión que llega a Caddy, para que un cliente en HTTP plano no pueda
spoofear `X-Forwarded-Proto: https` y engañar a
`SECURE_PROXY_SSL_HEADER` de Django. Ver comentarios inline en
`infra/Caddyfile`. La verificación funcional de que Django efectivamente
confía solo en este proxy se hace en el **Paso 25**.

## Variables de entorno (`.env.example` / patrón C-16)

`infra/.env.example` documenta, línea por línea, todas las variables que usan
los servicios de este directorio (Postgres, Django/JWT, storage S3-compatible,
correo, Caddy). `infra/.env` (real, nunca versionado — ver `.gitignore`) debe
contener como mínimo las mismas claves.

`infra/scripts/check_envvars.sh` valida justamente eso: compara las claves de
`.env` contra `.env.example` y falla con un mensaje explícito si falta
alguna. Se ejecuta en CI **desde el Paso 3** como job de
[`backend.yml`](../.github/workflows/backend.yml) (auto-chequeo contra
`infra/.env.example`, ya que en CI no hay `.env` real con secretos) además de
localmente:

```bash
bash infra/scripts/check_envvars.sh                        # infra/.env vs infra/.env.example
bash infra/scripts/check_envvars.sh <env> <env.example>     # rutas explícitas (tests)
```

Solo valida que la **clave** exista (no el valor) — la validación de valores
concretos (secretos no triviales, `DEBUG=false` en producción, etc.) es
responsabilidad de `manage.py check --deploy` y otras validaciones
específicas de Django que se añaden a partir del Paso 4.

## Volúmenes y estado

Los archivos de compose son declarativos. El único estado persistente en
desarrollo es el volumen `pgdata` (Postgres) y, en el override de dev,
`s3_data` (SeaweedFS). Ambos son descartables:

```bash
docker compose down -v   # limpia también los volúmenes (¡destruye datos locales!)
```

## Pruebas del servidor en Docker (`test_docker.sh`)

`infra/scripts/test_docker.sh` corre pytest sin Python local: un Postgres
desechable y `python:3.12-slim` con `requirements-dev.lock`. La suite corre en
paralelo ([ADR-0051](../docs/adr/0051-suite-de-pruebas-en-paralelo.md)):

```bash
infra/scripts/test_docker.sh                         # suite completa, en paralelo
infra/scripts/test_docker.sh suno/cashflow suno/sync # solo esas rutas
SUNO_TEST_WORKERS=4 infra/scripts/test_docker.sh     # 4 workers en vez de uno por CPU
SUNO_TEST_WORKERS=0 infra/scripts/test_docker.sh     # en serie, una sola pasada
infra/scripts/test_docker.sh --cmd "ruff check ."    # otro comando dentro de server/
infra/scripts/test_docker.sh --down                  # borra el Postgres y la red
```

Son dos pasadas con los mismos argumentos: primero, en paralelo, todo lo que
no está marcado `serial`; después, en serie, las pruebas de rendimiento
(`-m serial`), que miden tiempo de pared y fallan si otros workers les quitan
la CPU. Cada worker tiene su BD de test y todas se copian de una plantilla
migrada una sola vez. En una máquina de 16 CPU la suite tarda ~11 min en vez
de 35 min 29 s en serie. En CI la reparten tres jobs `pytest` (ver
`backend.yml`). Una prueba nueva que compare tiempo de pared con un límite
lleva `pytestmark = pytest.mark.serial`.

## S3 local (SeaweedFS) y su prueba de punta a punta

`s3` es SeaweedFS 4.59 fijado por digest; con `AWS_ACCESS_KEY_ID` y
`AWS_SECRET_ACCESS_KEY` (los `STORAGE_S3_*` de `.env`) crea su única identidad
y exige firma SigV4. `createbuckets` crea `STORAGE_S3_BUCKET_NAME` con
`weed shell` y termina; si el bucket ya existe no hace nada. Se eligió tras
probar SeaweedFS, Garage y RustFS contra lo que necesita
`server/suno/attachments/s3.py` (issue #21).

`server/suno/attachments/tests/test_s3_e2e.py` prueba el adaptador contra un
S3 real: presign → `PUT` con `x-amz-checksum-sha256` → `HEAD` con
`ChecksumSHA256` → commit, y el `PUT` con bytes que no coinciden con el
checksum firmado, rechazado. Sin `SUNO_S3_E2E_ENDPOINT` se salta (así corre en
`infra/scripts/test_docker.sh` y en los jobs `pytest`); el job `s3-e2e`
de `backend.yml` la ejecuta con `SUNO_REQUIRE_S3=1`. En local, con un
SeaweedFS en la red de `test_docker.sh`:

```bash
docker network create suno-test 2>/dev/null || true
docker run -d --name suno-s3-e2e --network suno-test \
  -e AWS_ACCESS_KEY_ID=e2e-access-key -e AWS_SECRET_ACCESS_KEY=e2e-secret-key \
  "$(grep -m1 -oE 'chrislusf/seaweedfs:[^[:space:]]+' infra/docker-compose.override.dev.yml)" \
  server -dir=/data -s3
until docker exec suno-s3-e2e wget -q -O /dev/null http://127.0.0.1:8333/healthz; do sleep 1; done
MSYS_NO_PATHCONV=1 bash infra/scripts/test_docker.sh --cmd "SUNO_REQUIRE_S3=1 \
  SUNO_S3_E2E_ENDPOINT=http://suno-s3-e2e:8333 SUNO_S3_E2E_ACCESS_KEY_ID=e2e-access-key \
  SUNO_S3_E2E_SECRET_ACCESS_KEY=e2e-secret-key pytest -q suno/attachments/tests/test_s3_e2e.py"
docker rm -f suno-s3-e2e
```

## CI (Paso 3): `ci_local.sh` y el lint RD-01

Desde el **Paso 3** existe un gate de CI (`.github/workflows/backend.yml` +
más los de seguridad) que cubre `server/`,
`check_envvars.sh` y el lint anti-TLS-bypass RD-01/ADR-009. Sin remoto de
GitHub configurado en este entorno, el equivalente ejecutable localmente es:

```bash
bash infra/scripts/ci_local.sh
```

Ver [`CONTRIBUTING.md`](../CONTRIBUTING.md) para el detalle completo (qué
checks corren de verdad vs. se omiten cuando falta el toolchain o el código
todavía no existe, y la regla RD-01). Regla general del repo: **ningún paso
posterior del plan se considera completo si su propio job de CI no pasa.**

## Comandos de verificación de este paso

| Qué verifica | Comando |
|---|---|
| YAML válido, interpolación de variables correcta | `docker compose -f infra/docker-compose.yml -f infra/docker-compose.override.dev.yml config` (ejecutar desde la raíz del repo, o `docker compose config` desde `infra/` con `.env` presente) |
| Postgres arranca y acepta conexiones | `docker compose up db` → `docker compose exec db pg_isready -U $POSTGRES_USER` |
| `.env.example` completo / detecta variables faltantes | `bash infra/scripts/check_envvars.sh` (ver sección anterior) |
| Pipeline de CI completo (Paso 3) contra el estado actual del repo | `bash infra/scripts/ci_local.sh` |
