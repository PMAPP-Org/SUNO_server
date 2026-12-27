# C4 nivel 2: contenedores

Todo el servidor corre en **un VPS con Docker Compose** (ADR-0010). Los archivos están en [`infra/`](../../infra/README.md) y se combinan con `COMPOSE_FILE` en `infra/.env`:

| Archivo | Uso |
|---|---|
| `docker-compose.yml` | Base: `db`, `caddy`, `api`, `worker`, `backup`. |
| `docker-compose.override.dev.yml` | Desarrollo: puertos al host, SeaweedFS como S3 local (+ `createbuckets`) y Mailpit. |
| `docker-compose.prod.yml` | Producción: `api` y `worker` usan la imagen de GHCR fijada por digest (`SUNO_API_IMAGE`). |
| `docker-compose.monitoring.yml` | Monitoreo opcional (ADR-0014), con sus redes `monitoring` y `monitoring-ui` (ADR-0050). |

```mermaid
flowchart LR
    subgraph movil["Teléfono"]
        app["App SUNO<br/>Flutter + SQLite cifrado (Drift + SQLCipher)"]
    end
    nav["Navegador<br/>(plataforma web y Admin)"]

    subgraph vps["VPS — Docker Compose"]
        caddy["caddy<br/>Caddy 2: TLS ACME, HSTS, cabeceras,<br/>/admin solo desde IP permitidas"]
        api["api<br/>Django 5.2 + Ninja sobre gunicorn/uvicorn<br/>/v1, /plataforma, /admin"]
        worker["worker<br/>manage.py run_worker<br/>cola en Postgres (SKIP LOCKED + lease)"]
        db[("db<br/>PostgreSQL 16<br/>datos, cola de jobs, log de sync,<br/>auditoría, rate limit")]
        backup["backup<br/>pg_dump + age + rclone"]
        subgraph mon["monitoreo (opcional)"]
            prom["Prometheus"]
            am["Alertmanager"]
            graf["Grafana"]
            exp["node-, postgres-,<br/>blackbox-exporter"]
        end
    end

    s3[("S3-compatible (R2)<br/>blobs/, basemaps/, capas, soportes")]
    bak[("Bucket de backups")]
    ghcr["GHCR<br/>imagen suno-api por SHA"]

    app -- "HTTPS /v1" --> caddy
    nav -- "HTTPS /plataforma, /admin" --> caddy
    caddy --> api
    api --> db
    worker --> db
    api -- "presign, HEAD, put" --> s3
    worker -- "GC de subidas sin confirmar" --> s3
    app -- "PUT/GET prefirmado" --> s3
    backup --> db
    backup -- "dump cifrado + copia de blobs" --> bak
    exp --> prom --> am
    prom --> graf
    exp -- "sondas HTTPS /v1/healthz y /v1/readyz" --> caddy
    ghcr -. "deploy.sh: compose up --wait" .-> api
```

## Contenedores

| Contenedor | Tecnología | Responsabilidad | Notas |
|---|---|---|---|
| `caddy` | Caddy 2 (alpine, por digest) | Borde: TLS automático, HTTP/3, HSTS, cabeceras de seguridad, sobrescribe `X-Forwarded-*` (RD-15). `/admin` responde 404 fuera de `CADDY_ADMIN_ALLOWED_IPS`. | `infra/Caddyfile`. |
| `api` | Imagen `server/Dockerfile` (Python 3.12, usuario no root, código de solo lectura) | API v1 (Ninja), plataforma web, Django Admin con MFA, estáticos con whitenoise. `entrypoint.sh` espera la BD, migra y recolecta estáticos. | `gunicorn config.asgi:application` con 3 workers `uvicorn_worker.UvicornWorker`. |
| `worker` | Misma imagen | Bucle de la cola (`suno/jobs`): toma jobs con `SKIP LOCKED`, lease y heartbeat, reaper; periódicos `queue.reap`, `sync.purge_tombstones`, `attachments.gc_unconfirmed_uploads`, `security.purge_logs`, `correspondence.sync_mail`. | Sin Celery ni Redis (ADR-0006). Abre conexiones salientes IMAP (993/143) a los servidores de correo de las cuentas vinculadas (C2) y HTTPS a Microsoft (C3). |
| `db` | PostgreSQL 16 (sin PostGIS, ADR-0005) | Datos de negocio, cola `job`, `sync_op_log`, `audit_event`, buckets de rate limit. | Volumen `pgdata`. Sin puerto público. |
| `backup` | `postgres:16` + `age` + `rclone` | `pg_dump` periódico cifrado con llave pública, retención, copia de blobs, métrica para Prometheus. | `infra/backup/`; simulacro de restauración en CI (`backup.yml`). |
| Monitoreo | Prometheus, Alertmanager, Grafana, node-, postgres- y blackbox-exporter | Alertas probadas (`promtool test rules`); interfaces solo en `127.0.0.1` (túnel SSH). Raspa además `api:8000/metrics` (latencia de `/v1/sync/push`, ADR-0041) por la red interna `monitoring`. | ADR-0014, ADR-0041, `infra/monitoring/`. |
| Desarrollo | SeaweedFS (`s3`), Mailpit | S3 local y correo simulado. | Fijados por digest. SeaweedFS sustituye a MinIO, que dejó de publicar imágenes (issue #21). |

## Fuera del VPS

| Contenedor | Tecnología | Responsabilidad |
|---|---|---|
| App móvil | Flutter (repo SUNO_client) | Captura sin conexión, outbox, sincronización, cola de adjuntos, mapas base offline. Ver su `docs/arquitectura/`. |
| Plataforma web | Plantillas Django servidas por `api` | No es un contenedor aparte: HTML del servidor con formularios sin JavaScript ([ADR-0020](../adr/0020-plataforma-web-con-vistas-django.md)). |
| Almacenamiento de objetos | S3-compatible (Cloudflare R2) | Blobs inmutables por `sha256` (`blobs/aa/bb/<sha256>`), mapas base (`basemaps/<sha256>.mbtiles`), capas y soportes de costos. Adaptadores `S3BlobStore` y `LocalFsBlobStore` (ADR-0007). |
| GitHub Actions + GHCR | CI y entrega | Construye `suno-api:master-<SHA>` con procedencia, la despliega por SSH ([ADR-0017](../adr/0017-despliegue-continuo-de-master.md)); `uptime.yml` vigila desde fuera cada 15 min. |

## Puertos y redes

Solo `caddy` publica puertos (80, 443 TCP/UDP). Postgres, la API y el monitoreo no se exponen. El monitoreo escucha en `127.0.0.1` del host.

**Redes segregadas** ([ADR-0050](../adr/0050-redes-segregadas-en-compose.md), ISO 27001 A.8.22). Ningún servicio usa la red `default` de Compose. Las redes `internal` no tienen ruta a Internet:

```mermaid
flowchart LR
    inet(("Internet"))

    subgraph frontend["frontend (con salida)"]
        caddy["caddy"]
    end
    subgraph backend["backend (internal: sin salida)"]
        db[("db")]
    end
    subgraph egress["egress (con salida)"]
        worker["worker"]
        backup["backup"]
    end
    api["api<br/>frontend + backend<br/>(+ monitoring)"]

    subgraph monitoring["monitoring (internal)"]
        nodeexp["node-exporter"]
        pgexp["postgres-exporter<br/>+ backend"]
        bb["blackbox<br/>+ frontend"]
    end
    subgraph monui["monitoring-ui (con salida, puertos en 127.0.0.1)"]
        prom["prometheus"]
        am["alertmanager"]
        graf["grafana"]
    end

    inet -- "80/443" --> caddy
    caddy -- "api:8000" --> api
    api --> db
    worker -- "también en backend" --> db
    backup -- "también en backend" --> db
    pgexp --> db
    bb -- "https://${CADDY_DOMAIN}" --> caddy
    prom -- "api:8000/metrics" --> api
    prom --> nodeexp & pgexp & bb & am
    graf --> prom
    caddy -. "ACME" .-> inet
    api -. "Graph, IMAP de prueba, R2, correo" .-> inet
    worker -. "IMAP 993, Graph, R2" .-> inet
    backup -. "R2" .-> inet
    am -. "SMTP" .-> inet
```

| Red | `internal` | Miembros |
|---|---|---|
| `frontend` | no | `caddy`, `api`; con monitoreo, `blackbox` (y Caddy lleva el alias `${CADDY_DOMAIN}` en ella) |
| `backend` | **sí** | `db`, `api`, `worker`, `backup`; con monitoreo, `postgres-exporter` |
| `egress` | no | `worker`, `backup` |
| `monitoring` | **sí** | `prometheus`, `alertmanager`, `grafana`, `blackbox`, `node-exporter`, `postgres-exporter`, `api` |
| `monitoring-ui` | no | `prometheus`, `alertmanager`, `grafana` (publicar en `127.0.0.1` exige una red no interna; Alertmanager envía correo) |
| `dev` (solo desarrollo) | no | `db` (para publicar 5432), `api`, `worker`, `backup`, SeaweedFS (`s3`), `createbuckets`, Mailpit |

Consecuencias que verifica la CI (`infra/scripts/check_network_segregation.sh` en `dast.yml` y `monitoring.yml`): Caddy no resuelve ni alcanza `db`, `worker` ni `backup`; `db`, `node-exporter` y `postgres-exporter` no tienen ruta por defecto; Prometheus y blackbox no alcanzan `db`.

**Salida a Internet.** `api` sale por `frontend` y `worker` por `egress` (redes no `internal`), y el firewall del VPS deja salir todo (`ufw default allow outgoing`, `infra/provision/provision.sh`). Desde C2 el `worker` (lectura de correo) y la `api` ("Probar conexión") abren conexiones a los servidores IMAP de las cuentas vinculadas, por 993 (TLS) o 143 (STARTTLS), **solo a direcciones públicas** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)). Si el proveedor del VPS filtrara esos puertos, las cuentas quedarían en error de red; se comprueba con el comando de `docs/operacion/incidentes.md`, "Comprobar la salida IMAP". Desde C3 los dos salen también por 443, y solo a dos servidores fijos: `login.microsoftonline.com` (tokens) y `graph.microsoft.com` (correo). La `api` cambia el código de autorización y comprueba el buzón al conectar una cuenta; el `worker` renueva el token y lee ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). No hay entradas nuevas: Microsoft devuelve a la persona por el navegador.
