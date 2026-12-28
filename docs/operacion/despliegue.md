# Runbook: despliegue y rollback

Cómo poner una versión en producción y cómo volver a la anterior. Producción es **un VPS con Docker Compose** (ADR-010), con el código en `/opt/suno` y el `.env` en `/opt/suno/infra/.env` (permisos `600`, dueño `deploy`).

En producción `api` y `worker` **no se construyen en el servidor**. Corren la imagen que publicó GitHub Actions en GHCR para el SHA exacto de `master`, fijada por digest y con su atestación de procedencia verificada (`infra/docker-compose.prod.yml`).

## Reglas

- Cada commit que entra a **`master`** se despliega automáticamente por su SHA exacto. Los tags `vX.Y.Z` quedan disponibles para releases y rollback manual.
- Antes de cada despliegue hay un **backup**: `deploy.sh` lo hace solo si los backups están configurados y, si el backup falla, no despliega.
- Cada despliegue queda registrado en el run de GitHub Actions (quién, qué versión, qué imagen). Si se hace a mano, se anota en el issue de la release.

## Cómo funciona el despliegue automático

1. Cada push a `master` activa `deploy-master.yml`, que construye y publica una imagen inmutable `master-<SHA>` con procedencia firmada.
2. Después llama a `deploy.yml`, que:
   - resuelve la imagen por digest y **verifica su atestación** (`gh attestation verify`), así que una imagen que no construyó este repositorio no se despliega;
   - entra por SSH como `deploy`, obtiene el `deploy.sh` del SHA del workflow y ejecuta `deploy.sh <SHA> <imagen@sha256:…>`;
   - comprueba `PRODUCTION_URL/v1/readyz` desde fuera.
3. En el servidor, `deploy.sh` comprueba que el SHA pertenece a `origin/master`, hace checkout, toma el backup previo, ejecuta `docker compose up --wait` con la imagen nueva y comprueba `/v1/readyz` a través de Caddy. **Si algo falla, vuelve solo a la versión anterior** (guardada en `.deploy-state`) y el workflow falla con el motivo.
4. `release.yml` sigue generando tags, CHANGELOG, SBOM e imágenes semánticas, pero no bloquea ni duplica el despliegue continuo de `master`.

Durante la transición desde v0.13, el workflow busca primero el clon en
`/opt/suno` y, si todavía no existe, usa la ruta heredada del VPS. Esto permite
desplegar y hacer rollback antes de migrar físicamente el directorio.

> **El VPS de producción actual sigue en la ruta heredada.** El código está en
> `/opt/visitacampo` y su `.env` fija `COMPOSE_PROJECT_NAME=visitacampo`. En los
> comandos de este runbook, cambia `/opt/suno` por `/opt/visitacampo`; las redes,
> los volúmenes y los contenedores llevan ese nombre de proyecto como prefijo en
> vez de `infra`. `docker compose ls` muestra el proyecto y sus archivos.

| Código de `deploy.sh` | Significado | Qué hacer |
|---|---|---|
| 0 | desplegado | hacer las comprobaciones manuales de abajo |
| 2 | falló y volvió a la versión anterior; el servicio sigue en pie | revisar los logs del run, abrir un issue y corregir con otra release |
| 3 | falló y el rollback también | tratarlo como incidente: [`incidentes.md`](incidentes.md) y [`restauracion.md`](restauracion.md) |
| 1 | error de uso o de precondición; no tocó nada | corregir el `.env` o los argumentos |

Los dos scripts se prueban de verdad en CI (`.github/workflows/infra.yml`):

- `provision.sh` se ejecuta dos veces sobre una VM Ubuntu 24.04;
- `deploy.sh` despliega una versión buena, después una rota, y el CI exige que haga el rollback.

Para volver a una versión anterior a propósito: **Actions → Deploy → Run workflow** con el tag.

## Configuración en GitHub (una vez, la hace un admin)

En Settings → Environments, crear `production`, restringido a la rama `master`. No debe tener revisores requeridos: una aprobación manual impediría que producción siguiera automáticamente a `master`.

| Nombre | Tipo | Valor |
|---|---|---|
| `DEPLOY_HOST` | secreto | IP o nombre del VPS |
| `DEPLOY_SSH_KEY` | secreto | llave **privada** ed25519 dedicada solo a esto (su pública es la `DEPLOY_SSH_PUBKEY` del aprovisionamiento) |
| `DEPLOY_KNOWN_HOSTS` | secreto | salida de `ssh-keyscan -t ed25519 <host>`, **comparada a mano** con `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` en la consola del proveedor |
| `PRODUCTION_URL` | variable | `https://<dominio>` |
| `CADDY_ADMIN_ALLOWED_IPS` | variable | CIDR autorizados para `/admin/`, separados por espacio; incluir `127.0.0.1/32` para el túnel SSH |

Si falta cualquiera de estos valores, `deploy.yml` falla: producción nunca puede aparecer en verde sin haber desplegado y verificado la URL externa.

La llave la genera quien administra el servidor, en su propio equipo: `ssh-keygen -t ed25519 -f suno-deploy -C github-deploy`. La privada solo se pega en el secreto; nunca se envía por chat ni por correo.

## Primer despliegue (servidor nuevo)

1. **Aprovisionar** el VPS (Ubuntu 24.04 o Debian 12) como root, desde la consola del proveedor o la primera sesión SSH:
   ```bash
   curl -fsSLO https://raw.githubusercontent.com/PMAPP-Org/SUNO_server/vX.Y.Z/infra/provision/provision.sh
   less provision.sh   # léelo antes de ejecutarlo como root
   DEPLOY_SSH_PUBKEY="ssh-ed25519 AAAA… github-deploy" bash provision.sh
   ```
   El script deja configurado:
   - el usuario `deploy`, que entra solo con llave y está en el grupo docker;
   - SSH sin contraseña y sin login de root;
   - firewall con 22, 80 y 443 abiertos;
   - fail2ban, NTP y actualizaciones de seguridad automáticas;
   - Docker con rotación de logs.

   **Antes de cerrar la sesión de root**, comprueba en otra terminal que `ssh deploy@<host>` entra con la llave. Para dar acceso a un operador, vuelve a ejecutar el script con su llave (las llaves se acumulan) o añádela a `~deploy/.ssh/authorized_keys`.
2. Apuntar el DNS del dominio a la IP del VPS.
3. Clonar el código, como `deploy`:
   ```bash
   git clone https://github.com/PMAPP-Org/SUNO_server.git /opt/suno
   ```
   Si el repositorio es privado, clonar con una *deploy key* de solo lectura.
4. Dar acceso a la imagen. Si el paquete `suno-api` de GHCR es privado, ejecutar `docker login ghcr.io` como `deploy` con un token *fine-grained* que solo tenga `read:packages`. Si el paquete es público, no hace falta.
5. Crear el `.env` de producción a partir de `infra/.env.example`, con secretos **nuevos** (nunca los de la plantilla):
   ```bash
   cd /opt/suno
   cp infra/.env.example infra/.env && chmod 600 infra/.env
   # DJANGO_SECRET_KEY:     python3 -c 'import secrets; print(secrets.token_urlsafe(64))'
   # JWT (Ed25519, base64): openssl genpkey -algorithm ed25519 | base64 -w0
   # DJANGO_SETTINGS_MODULE=config.settings.prod   DJANGO_DEBUG=false
   # COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml:docker-compose.monitoring.yml
   bash infra/scripts/check_envvars.sh infra/.env infra/.env.example
   ```
   No debe quedar ningún `CAMBIAR_EN_PRODUCCION`: `grep CAMBIAR infra/.env` no debe devolver nada.
6. Arrancar. La forma normal es hacer push a `master`; para un despliegue inicial o rollback manual puede lanzarse **Actions → Deploy** con un tag. A mano, se usa el digest que aparece en la release:
   ```bash
   bash infra/scripts/deploy.sh vX.Y.Z ghcr.io/<owner>/suno-api@sha256:<digest>
   ```
   Si lo haces a mano, verifica antes la procedencia desde tu equipo: `gh attestation verify oci://ghcr.io/<owner>/suno-api@sha256:<digest> --repo PMAPP-Org/SUNO_server`.
7. Crear la organización y el primer usuario: `cd infra && docker compose exec api python manage.py bootstrap_demo --org-name "<cliente>" --username "<usuario>"`. La contraseña generada se muestra una sola vez.
8. Crear el **usuario del back-office con MFA**. El Admin exige segundo factor, sin excepciones.
   ```bash
   docker compose exec api python manage.py createsuperuser
   docker compose exec api python manage.py enroll_admin_totp <usuario>
   ```
   El segundo comando muestra **una sola vez** la URI para la app de autenticación y 10 códigos de respaldo. Guárdalos en el gestor de contraseñas. Si se pierde el teléfono, vuelve a ejecutarlo con `--replace`.
9. Hacer las comprobaciones de la sección siguiente.
10. (Opcional) Cargar la demo de portafolio para recorrer la plataforma con cada rol: [`demo.md`](demo.md).

## Comprobaciones tras desplegar

- [ ] `docker compose ps`: todo `running`, con `api` en `healthy`.
- [ ] `curl -s -o /dev/null -w '%{http_code}' https://<dominio>/v1/readyz` devuelve `200`.
- [ ] `curl -sI https://<dominio>/v1/healthz` incluye una sola cabecera `strict-transport-security`.
- [ ] Un login de prueba desde la app funciona.
- [ ] `/admin/` responde 404 desde fuera de `CADDY_ADMIN_ALLOWED_IPS` y, por túnel SSH, pide usuario y contraseña y, en un segundo paso, el **código** de la app de autenticación (django-otp ≥ 1.8).
- [ ] En Grafana todo está en verde y en Alertmanager no hay alertas críticas.

## Rollback

`deploy.sh` ya vuelve solo a la versión anterior si la nueva no arranca o no responde. Esto es para volver atrás después de un despliegue que salió bien, cuando el error aparece más tarde:

1. **Si la versión fallida no trae migraciones nuevas** (míralo en el CHANGELOG o con `git diff vANTERIOR vNUEVA -- server/suno/*/migrations`): lanza **Actions → Deploy** con `vANTERIOR`, o a mano `bash infra/scripts/deploy.sh vANTERIOR <su imagen@sha256:…>`.
2. **Si trae migraciones nuevas**, el código anterior puede no funcionar sobre el esquema nuevo. Restaura el backup tomado justo antes del despliegue ([`restauracion.md`](restauracion.md)) y luego despliega `vANTERIOR`. Lo que cambió en el servidor después del backup se pierde, pero los teléfonos lo reenvían si aún no lo habían sincronizado.
3. Anota el rollback y abre un issue con la causa. La versión fallida no se vuelve a desplegar hasta que haya una corrección con su propia release.

### Release del renombre a "registro" (migración `core.0027_rename_visit_to_record`)

Esta release renombra tablas, columnas, constraints, permisos y `sync_op_log`. **El rollback automático de `deploy.sh` no la deshace**: vuelve a levantar la imagen anterior sobre el esquema ya renombrado, y `/v1/readyz` sigue respondiendo `200` aunque el código viejo no encuentre sus tablas. Además lleva el contrato de sync al esquema 2: las apps sin actualizar dejan de sincronizar, así que se fusiona coordinada con la app.

Antes de fusionar, en producción:

- [ ] Mide el volumen que reescribe la migración, dentro de la misma transacción que el renombre:

  ```sql
  SELECT count(*) FROM sync_op_log WHERE entity IN ('visit', 'visit_attachment');
  ```

  Con 200 000 filas, `migrate` tardó unos 19 s hacia delante y 22 s hacia atrás en un PostgreSQL 16 local. La migración fija `lock_timeout = 10s`: si otra sesión retiene una de las tablas, falla en vez de quedarse esperando, y basta con reintentar.
- [ ] Confirma que el backup previo está activo (`BACKUP_AGE_RECIPIENT` en `infra/.env`): es la otra vía de vuelta.

Para volver atrás, **antes** de levantar la imagen anterior, haz una de estas dos cosas:

1. Deshaz la migración con la imagen **nueva**, la única que la conoce. Se usa `--entrypoint python` porque el entrypoint de `api` aplica `migrate` antes de arrancar:

   ```bash
   cd /opt/suno/infra
   docker compose stop api worker
   SUNO_API_IMAGE=<imagen nueva@sha256:…> docker compose run --rm --entrypoint python api \
     manage.py migrate core 0026
   ```

   Después despliega `vANTERIOR` como en el paso 1 de arriba. Se conservan todos los datos, también los escritos con la versión nueva. La traza de auditoría no cambia en ningún sentido.
2. O restaura el backup tomado justo antes del despliegue ([`restauracion.md`](restauracion.md)) y despliega `vANTERIOR` (paso 2 de arriba).

Si `deploy.sh` ya volvió solo a la versión anterior (código de salida `2`), la base sigue renombrada y la versión anterior no funciona aunque `/v1/readyz` diga lo contrario: aplica igualmente la opción 1 o la 2.

### Release de Microsoft 365 y Outlook (migración `core.0037_mail_microsoft`, correspondencia C3)

Las columnas nuevas tienen valor por defecto en la base (ADR-0025): la versión anterior arranca sobre el esquema nuevo y `/v1/readyz` responde `200`. Pero el C2 de antes no conoce el proveedor `microsoft`: ve esas cuentas como IMAP sin servidor, sin puerto y con el token de renovación como si fuera la contraseña. No se conecta a ninguna parte, porque `resolve_target` rechaza el servidor vacío antes de resolver nada (lo comprueba `OldVersionTests` en `suno/correspondence/tests/test_ms_models.py`), pero las cuentas pasarían a error y a las 24 h a pausa, con un mensaje que no explica nada.

Para volver a una versión anterior a la 0037, **antes** de levantar la imagen anterior, haz una de estas dos cosas:

1. **Deshaz la migración** con la imagen **nueva**, como en la release del renombre:

   ```bash
   cd /opt/suno/infra
   docker compose stop api worker
   SUNO_API_IMAGE=<imagen nueva@sha256:…> docker compose run --rm --entrypoint python api \
     manage.py migrate core 0036
   ```

   Las cuentas de Microsoft quedan como «Otro servidor IMAP», **desactivadas y sin token**; sus correos y lo radicado se conservan (⚑D15 del plan de C3). Al volver a la versión nueva hay que pasarlas otra vez a Microsoft y conectarlas.
2. O **pausa antes las cuentas de Microsoft** y deja la migración puesta. Desde la web («Pausar» en cada cuenta) o, con la imagen nueva todavía arriba:

   ```bash
   docker compose exec -T db psql -U suno -d suno -c \
     "UPDATE mail_account SET status = 'paused' WHERE provider = 'microsoft' AND status IN ('active', 'error');"
   ```

   La versión anterior no lee las cuentas en pausa. Al volver a la nueva, se reanudan con «Reanudar». Las cuentas «Sin conectar» no tienen token y la versión anterior tampoco las lee.

Si `deploy.sh` ya volvió solo a la versión anterior (código de salida `2`) con cuentas de Microsoft activas, aplica la opción 1 o pausa las cuentas en cuanto puedas: hasta entonces, cada corrida las marca con error.

### Release de las redes segregadas (ADR-0050, ISO 27001 A.8.22)

No trae migraciones. Cambia las redes de Compose, así que **el primer despliegue recrea todos los contenedores**, también `db` y `caddy`. `deploy.sh` lo hace sin pasos manuales:

1. El backup previo (`docker compose run --rm backup backup.sh`) ya recrea `db` en la red nueva `backend` y toma el backup.
2. `up -d --remove-orphans --wait` recrea el resto en las redes nuevas.

Entre los dos pasos `api` y `worker` siguen en la red vieja y no ven `db`: `/v1/readyz` falla durante el backup y unos segundos más (en local, 14 s de `up`). Conviene desplegarla fuera del horario de campo; los teléfonos reintentan solos. Postgres se detiene limpio y los volúmenes no cambian.

El rollback (automático o a mano) recrea los contenedores en la red `default` y funciona igual. Tras desplegar:

- [ ] `docker network ls` muestra `<proyecto>_frontend`, `<proyecto>_backend`, `<proyecto>_egress` (y `<proyecto>_monitoring`, `<proyecto>_monitoring-ui` con el monitoreo). `<proyecto>` es el `COMPOSE_PROJECT_NAME` del `.env` en el VPS actual e `infra` en un servidor nuevo, porque Compose corre desde `infra/`.
- [ ] La frontera se cumple en el servidor:

  ```bash
  cd /opt/visitacampo/infra    # /opt/suno/infra en un servidor nuevo
  COMPOSE="docker compose" bash scripts/check_network_segregation.sh --monitoring
  ```

- [ ] Cuando ya no haga falta volver a una versión anterior a la de las redes segregadas, borra la red vieja. En el VPS actual ya se hizo (2026-12-28).
  1. Comprueba que está vacía; el comando no debe escribir ningún contenedor:

     ```bash
     docker network inspect -f '{{range .Containers}}{{println .Name}}{{end}}' <proyecto>_default
     ```

  2. Si aparece alguno, un archivo de `COMPOSE_FILE` propio del servidor lo mantiene en `default`. Guarda una copia de ese archivo, quita la línea `default: {}` del servicio y recréalo con `docker compose up -d --no-deps <servicio>` (corte de unos segundos si es `caddy`).
  3. `docker network rm <proyecto>_default`.

  Si más adelante hay que volver a una versión anterior a las redes segregadas, restaura **antes** la copia de ese archivo: sin `default`, Caddy no alcanzaría a `api`. La red la vuelve a crear Compose.
