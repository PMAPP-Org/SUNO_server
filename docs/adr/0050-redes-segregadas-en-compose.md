# ADR-0050: Redes de Compose segregadas, con la base de datos en una red interna

- **Estado:** Aceptada (amplía [ADR-0010](0010-hosting-vps-docker-compose-caddy.md) y [ADR-0014](0014-monitoreo-prometheus-grafana.md))
- **Fecha:** 2026-12-27

## Contexto

Todos los contenedores del VPS compartían la red `default` de Compose. Nada se publicaba salvo Caddy (80/443) y los paneles en `127.0.0.1`, pero dentro de esa red cualquiera alcanzaba a cualquiera: Caddy, el único proceso expuesto a Internet, podía abrir `db:5432`, y la base de datos tenía salida a Internet. La Declaración de Aplicabilidad dejaba ISO 27001 A.8.22 (segregación de redes) en parcial por eso.

Quién necesita hablar con quién:

| Desde | Hacia | Para qué |
|---|---|---|
| `caddy` | `api:8000` | proxy inverso |
| `caddy` | Internet | ACME (Let's Encrypt) |
| `api`, `worker`, `backup` | `db:5432` | datos |
| `api` | Internet | Microsoft Graph (tokens), "Probar conexión" IMAP, R2 (presign, HEAD), correo saliente |
| `worker` | Internet | IMAP 993/143, Microsoft Graph, R2 (GC de adjuntos) |
| `backup` | Internet | bucket de backups y de adjuntos en R2 |
| `prometheus` | `api:8000/metrics`, exporters, `alertmanager` | raspado y alertas |
| `blackbox` | `caddy:443` con el alias `${CADDY_DOMAIN}` | sondas `healthz` y `readyz` |
| `postgres-exporter` | `db:5432` | métricas de Postgres |
| `alertmanager` | Internet | correo SMTP de las alertas |
| `grafana` | `prometheus` | consultas |
| `db`, `node-exporter`, `postgres-exporter` | Internet | **nada** |

Dos hechos de Docker que condicionan el diseño (comprobados en local con Docker 29):

- Una red `internal: true` no tiene ruta por defecto ni reenvía DNS externo: el contenedor que solo está en ella no sale a Internet.
- Docker **no publica puertos** de un contenedor que solo está en redes internas. Por eso lo que publica un puerto (Caddy, los paneles del monitoreo, `db` en desarrollo) necesita además una red no interna.

## Decisión

**1. Ningún servicio usa la red `default`.** La base (`docker-compose.yml`) declara tres redes:

| Red | `internal` | Miembros |
|---|---|---|
| `frontend` | no | `caddy`, `api` |
| `backend` | **sí** | `db`, `api`, `worker`, `backup` |
| `egress` | no | `worker`, `backup` |

`db` está **solo** en `backend`: no tiene ruta por defecto, y Caddy no la resuelve ni la alcanza. `api` sale a Internet por `frontend` (la red que ya necesita Caddy para ACME); `worker` y `backup`, por `egress`. `worker` y `backup` no están en `frontend`, así que Caddy tampoco los ve.

**2. El monitoreo añade dos redes** (`docker-compose.monitoring.yml`), y cada contenedor queda solo en lo que usa:

| Red | `internal` | Miembros |
|---|---|---|
| `monitoring` | **sí** | `prometheus`, `alertmanager`, `grafana`, `blackbox`, `node-exporter`, `postgres-exporter`, `api` |
| `monitoring-ui` | no | `prometheus`, `alertmanager`, `grafana` |

Además `blackbox` entra en `frontend` (sondea por Caddy) y `postgres-exporter` en `backend` (lee `db`). El alias `${CADDY_DOMAIN}` de Caddy pasa de `default` a `frontend`. `monitoring-ui` existe porque publicar los paneles en `127.0.0.1` exige una red no interna, y Alertmanager envía correo. `node-exporter` y `postgres-exporter` quedan sin salida a Internet; Prometheus no alcanza `db`.

**3. Desarrollo.** `docker-compose.override.dev.yml` añade una red `dev` (no interna) con `db`, `api`, `worker`, `backup`, SeaweedFS (`s3`), `createbuckets` y Mailpit: sin ella no se publicaría 5432 (ver arriba) y la API no llegaría a SeaweedFS ni a Mailpit. Producción no carga ese archivo.

**4. Se verifica en CI**, no solo en el YAML. `infra/scripts/check_network_segregation.sh` corre en `dast.yml` (stack base, en cada PR) y en `monitoring.yml` (con `--monitoring`). Falla si Caddy alcanza `db:5432` o resuelve `db`, `worker` o `backup`; si `db`, `node-exporter` o `postgres-exporter` tienen ruta por defecto (leída de `/proc/net/route`, sin depender de que el runner tenga Internet), o si Prometheus o blackbox alcanzan `db`. Lleva controles positivos (Caddy → `api:8000`, worker con ruta, Prometheus → `api:8000`, blackbox → `caddy:443`) para que una herramienta ausente no pase por "sin conexión". Contra la topología anterior falla con 4 fronteras rotas.

### Alternativas descartadas

- **Solo `frontend` y `backend`, ambas con salida.** Cumple "Caddy no alcanza `db`", pero deja a la base de datos con salida a Internet: la exfiltración desde un Postgres comprometido (p. ej. `COPY … TO PROGRAM`) seguiría teniendo camino. La red interna cuesta una red más y nada de funcionalidad.
- **`backend` interna y `api`/`worker`/`backup` en una sola red de salida compartida con Caddy.** Caddy vería a `worker` y `backup` sin necesitarlo.
- **Una red de salida por servicio** (`egress-worker`, `egress-backup`). `worker` y `backup` no escuchan ningún puerto, así que separarlos no corta ningún camino real; solo añade redes.
- **Todo el monitoreo en una red interna.** No se podrían publicar los paneles en `127.0.0.1` ni enviar el correo de las alertas.
- **Prometheus en `backend`** para raspar la API. Le daría alcance a `db`; en su lugar `api` entra en `monitoring`.

## Consecuencias

- Se cumple A.8.22 con evidencia en CI: la Declaración de Aplicabilidad lo pasa a ✅.
- **El primer despliegue con este cambio recrea todos los contenedores**, `db` y `caddy` incluidos (normalmente solo cambian `api` y `worker`). `deploy.sh` lo hace sin pasos manuales: el `docker compose run --rm backup backup.sh` previo ya recrea `db` en `backend` (Compose detecta la configuración distinta) y el backup se toma; luego `up -d --remove-orphans --wait` recrea el resto. Entre los dos pasos `api` y `worker` siguen en la red vieja y no ven `db`, así que el corte dura lo que tarde el backup más la recreación (en local, 14 s de `up`; el `worker` reintenta solo). Postgres se detiene limpio (SIGTERM) y los volúmenes no cambian.
- **Rollback:** volver a una versión anterior recrea los contenedores en la red `default`, que Compose vuelve a crear. Probado en local: `readyz` responde y los datos siguen.
- La red `<proyecto>_default` queda huérfana y vacía tras el primer despliegue. No molesta; se puede borrar cuando ya no haga falta volver atrás, con los pasos de [`despliegue.md`](../operacion/despliegue.md) (`<proyecto>` es `infra`, porque `deploy.sh` ejecuta Compose desde `infra/`, salvo que `COMPOSE_PROJECT_NAME` diga otra cosa).
- Un servicio nuevo tiene que declarar sus redes: si no, Compose lo pone en `default` y no verá a nadie. Es el comportamiento buscado (por defecto, aislado).
- `api` está en tres redes (`frontend`, `backend`, `monitoring`). Es el único puente entre el borde y los datos, como ya lo era a nivel de aplicación.
