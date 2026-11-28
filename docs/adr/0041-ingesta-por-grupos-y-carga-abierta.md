# ADR-0041: Ingesta del push por grupos de altas y criterio de carga abierto

- **Estado:** Aceptada (amplía [ADR-0003](0003-protocolo-de-sync-outbox-cas.md); hace medible el disparador de [ADR-0010](0010-hosting-vps-docker-compose-caddy.md))
- **Fecha:** 2026-11-24

## Contexto

La prueba de carga semanal (`load.yml`) falló las 6 veces entre el 2026-10-19 y el 2026-11-23: p95 de `POST /v1/sync/push` entre 2,33 y 4,26 s contra un objetivo de 1,5 s ([#85](https://github.com/PMAPP-Org/SUNO_server/issues/85), KI-01). El diagnóstico (local, Docker, 4 y 2 CPU) mostró:

- **El lock por organización serializa por completo** los 50 pushes de la ráfaga: el p95 sale casi exacto de 47,5 × el tiempo dentro del lock, y la espera del lock es el 91 % de la latencia.
- **Dentro del lock, el tiempo se va en idas y vueltas:** 100 `INSERT` de una fila por lote. Postgres ejecutaba cada uno en 0,13 ms, pero el cliente veía 0,75 ms. A eso se suma `sql.column()`, que resolvía `_meta` 18 veces por alta.
- **Quitar el lock no basta:** sin lock, en 2 vCPU el p95 de la ráfaga apenas mejora (3,98 → 3,72 s) porque la máquina se satura de CPU. Además, el lock protege invariantes que no tienen otro mecanismo (RD-14): el orden de `change_seq` frente al de COMMIT, la idempotencia por `op_uuid` y el acoplamiento con `review_record` (ADR-0035, ADR-0038).
- **El criterio no modelaba S-05:** la prueba manda 50 pushes en el mismo milisegundo, tras una barrera y con un modelo cerrado. S-05 son "decenas de dispositivos drenando outbox en ~1 h". Con llegadas repartidas en 60 s, el código de entonces ya daba p95 0,29 s en 2 CPU.

En la industria:

- **Replicache** documenta la misma elección. Con *global version*, "all pushes server-wide are serialized" y el techo es 1 / (duración del push). Con *per-space version*, se serializa por espacio, como SUNO por organización ([global version](https://doc.replicache.dev/strategies/global-version), [per space version](https://doc.replicache.dev/strategies/per-space-version)).
- **Los que eliminan el lock** (PowerSync, ElectricSQL, Debezium) ordenan por el LSN de la replicación lógica, que es infraestructura que ADR-0010 no quiere operar ([PowerSync](https://docs.powersync.com/handling-writes/custom-write-checkpoints), [ElectricSQL](https://electric-sql.com/docs/api/http)).
- **La alternativa en Postgres puro**, `xid8` más `pg_snapshot_xmin`, cambia el pull y retrasa a los lectores ante transacciones largas ([Dudycz](https://event-driven.io/en/ordering_in_postgres_outbox/)).
- **En carga:** el modelo abierto frente al cerrado da resultados distintos ([Schroeder et al., NSDI'06](https://www.usenix.org/conference/nsdi-06/open-versus-closed-cautionary-tale)); medir desde que el hilo queda libre esconde la cola (*coordinated omission*, [Gil Tene](https://videog.infoq.com/downloads/pdfdownloads/presentations/QConSF2015-GilTene-HowNOTtomeasureLatency.pdf)); k6 y Gatling separan las tasas de llegada de los usuarios concurrentes ([k6](https://grafana.com/docs/k6/latest/using-k6/scenarios/concepts/open-vs-closed/), [Gatling](https://docs.gatling.io/reference/script/core/injection)); y el SRE book pide no fijar objetivos a partir del rendimiento actual y dejar margen ([cap. 4](https://sre.google/sre-book/service-level-objectives/)).

## Decisión

**1. Ingesta por grupos dentro del mismo lock** (`sync/services.py`, `sync/sql.py`).

- Las altas de `record` **consecutivas** se escriben en un solo `INSERT … SELECT * FROM unnest(…) ON CONFLICT (id) DO NOTHING RETURNING id, version, change_seq`. Cada fila lleva su propio `change_seq`, en el orden de las operaciones.
- El grupo se **vacía antes de cualquier otra operación** (update, delete o adjunto). Así esas operaciones ven las altas que las preceden, como antes.
- Un **`id` repetido** dentro del grupo no entra: se vacía el grupo y esa alta va sola, de modo que el CAS la contesta `conflict`.
- Un **`op_uuid` repetido** recibe el resultado de su primera aparición al vaciarse el grupo. Los resultados se rellenan en dos fases.
- El `RETURNING` se mapea **por `id`**, porque Postgres no garantiza el orden. Las filas que no vuelven se leen en **una** consulta y se contestan `conflict` (con `server_row`) o `not_found` (si son de otra organización; RD-11).
- `unnest` (un array por columna) y no `VALUES (…), (…)`: medido en el stack local, 4,1 frente a 7,0 ms de mediana con 100 filas, y 19 frente a 33 ms con 500. Además son 18 parámetros, sea cual sea el lote. Los tipos de los arrays salen del modelo.
- El aislamiento de errores **no cambia**: un error de la base de datos ya tumbaba el lote entero. El resultado por operación sale de validar antes de escribir (`payloads.py`, `_References`, `_AnswersGate`), no de savepoints.
- **Antes del lock, solo trabajo puro:** parsear el lote, leer las versiones de plantilla que nombra (inmutables, ADR-012, FK `PROTECT`) y validar `answers` contra ellas.
- **Bajo el lock sigue todo lo mutable:** idempotencia, registros validados (`select_for_update`, ADR-0038), tareas (el importador las cambia sin el lock de organización), asignaciones, dispositivos, registros vivos de los adjuntos y `change_seq`.
- `sql.column()` y `sql.table()` se cachean.

El lock por organización, su alcance y su orden **no cambian**: RD-14, ADR-0003 y ADR-0035 siguen tal cual.

**2. Criterio de la prueba de carga** (`infra/load/push_load.py`, `load.yml`).

- **Fase abierta, que bloquea:**
  - llegadas Poisson de **1 push/s durante 10 min**, de 50 dispositivos, con lotes de 100 operaciones;
  - la latencia se mide **desde la hora programada**;
  - falla si **p95 ≥ 1,5 s**, si **p99 ≥ 3 s**, o si hay **cualquier error HTTP o de red, u operación sin aplicar**.
  - Por qué 1/s: S-01 prevé hasta 200 usuarios; con 5 lotes por hora cada uno, el pico serían unos 0,28 pushes/s, así que 1/s deja un margen de 3–4×.
- **Ráfaga, que solo se reporta:** 50 pushes a la vez, 3 rondas.
  - Se reporta p50, p95, tiempo de drenaje y ops/s.
  - **Falla solo por errores.**
  - **Avisa** (`::warning::`) si el throughput cae más de un 25 % frente a la mediana de los 4 informes anteriores, que el workflow descarga de las corridas previas.

**3. Métrica en producción.**

- Histograma `suno_sync_push_duration_seconds{status}` (`suno/health/metrics.py`, `prometheus-client` en modo multiproceso), medido por el primer middleware.
- Prometheus lo raspa en `api:8000/metrics` por la red interna. Caddy contesta 404 a `/metrics` desde fuera, y la vista rechaza cualquier petición con `X-Forwarded-For`.
- Alerta **`SyncPushSlow`**: p95 > 2 s durante 30 min, con al menos 20 pushes en 15 min, **sin contar los 4xx** (se contestan en milisegundos y esconderían la lentitud; los 5xx sí cuentan). Es el disparador de ADR-0010. `ApiDown` la inhibe, junto con el `TargetDown` del job `api`.
- Paneles de latencia (p50, p95, p99) y de pushes por minuto en el dashboard `suno-salud`.

## Consecuencias

- **Dentro del lock** (lote de 100 altas): de unos 140 a unos 65 ms, medido con un prototipo instrumentado. Un lote de altas cuesta las mismas queries sea de 1 o de 500 (`test_query_budget.py`, `test_push_grouped.py`).
- **Medición local** (2026-11-28). Docker Desktop, misma sesión y misma semilla; `--cpuset-cpus` de 4 CPU (como el runner) y 2 CPU (como el VPS); sin Caddy; 50 dispositivos y lotes de 100.

  | Fase | CPU | Antes | Después |
  |---|---|---|---|
  | Abierta, 1 push/s × 10 min (616 pushes): p95 / p99 | 4 | 0,130 / 0,251 s | 0,103 / 0,164 s |
  | Abierta: p95 / p99 | 2 | 0,125 / 0,288 s | 0,090 / 0,182 s |
  | Ráfaga 50 × 3 rondas: p95 | 4 | 3,12–3,28 s | 1,94–2,44 s |
  | Ráfaga: ops/s | 4 | 1 378–1 444 | 1 772–2 232 |
  | Ráfaga: p95 | 2 | 3,05–3,08 s | 1,84–2,24 s |
  | Ráfaga: ops/s | 2 | 1 500–1 518 | 2 038–2 483 |

  "Después" se midió con `VALUES`. Con `unnest`, la versión final, las cifras quedan dentro del mismo rango: ráfaga p95 1,94–2,11 s con 4 CPU y 2,10–2,17 s con 2 CPU; abierta con 2 CPU, p95 0,084 s y p99 0,240 s. Ninguna corrida tuvo errores ni operaciones sin aplicar. En local, la fase abierta ya pasaba antes con holgura: el criterio nuevo pasa con el código de antes y con el de ahora. La ráfaga baja alrededor de un 35 % y su throughput sube un 45–55 %, pero sigue por encima de 1,5 s, y es lo esperado de una cola serializada de 50.
- **La ráfaga sigue serializada:** su p95 crece linealmente con el número de dispositivos simultáneos (≈ 0,95 × N × tiempo dentro del lock). Por eso se reporta como capacidad y no bloquea.
- **Si algún día el pico real de una organización se acerca al techo** (1 / tiempo dentro del lock, unos 15–30 pushes/s), la salida documentada sigue siendo el cursor por snapshot de doc 08 §4.4, no quitar el lock.
- **Una dependencia nueva de runtime** (`prometheus-client`) y una ruta interna (`/metrics`) que Caddy no expone. El monitoreo raspa un target más (8).
- **Más complejidad en el bucle del push:** grupo, vaciado y resultados en dos fases. Las pruebas de `test_push_grouped.py` fijan la semántica por operación.

## Referencias

- [#85](https://github.com/PMAPP-Org/SUNO_server/issues/85); [`../bugs/problemas-conocidos.md`](../bugs/problemas-conocidos.md) (KI-01).
- `server/suno/sync/services.py` (`_BatchWriter`, `_precheck`), `server/suno/sync/sql.py` (`build_insert_many`), `server/suno/sync/tests/test_push_grouped.py`, `server/suno/sync/tests/test_query_budget.py`.
- `infra/load/push_load.py`, `.github/workflows/load.yml`, `server/suno/sync/tests/test_load_script.py`.
- `server/suno/health/metrics.py`, `infra/monitoring/prometheus/alerts.yml` (`SyncPushSlow`), `infra/monitoring/grafana/dashboards/suno-salud.json`.
- [Postgres 16, INSERT … ON CONFLICT / RETURNING](https://www.postgresql.org/docs/16/sql-insert.html); [psycopg 3, pipeline mode](https://psycopg.org/psycopg3/docs/advanced/pipeline.html).
