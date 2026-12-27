# Problemas conocidos (SUNO_server)

Problemas abiertos al 2026-11-17 (KI-02, KI-04, KI-07 y KI-10 resueltos el 2026-11-24), verificados contra el código, la CI y GitHub. Cada uno debe convertirse en un issue con la etiqueta `known-issue` (y su severidad); a partir de ahí **el issue es la fuente de verdad** y esta lista solo sirve de punto de partida. Severidades como en [`CONTRIBUTING.md`](../../CONTRIBUTING.md#bugs-y-parches): S1 crítica, S2 alta, S3 media, S4 baja.

## KI-01. ~~La prueba de carga semanal del push falla desde el 2026-10-19~~ — resuelto
- **Issue:** [#85](https://github.com/PMAPP-Org/SUNO_server/issues/85)

- **Título propuesto:** `Prueba de carga: p95 de /v1/sync/push 2,33 s, por encima del objetivo de 1,5 s`
- **Severidad:** S3. Sin impacto visible con los usuarios actuales, pero es el riesgo S-05 de doc 08 (ráfaga de fin de jornada) y ADR-0010 fija 2 s como disparador de migración.
- **Descripción:** `load.yml` (lunes 07:35 UTC) simulaba 50 dispositivos de una organización enviando a la vez lotes de 100 operaciones contra el stack de producción. No se perdió ninguna operación, pero el p95 no cumplía: las 6 corridas programadas fallaron, entre 2,33 s (2026-11-16) y 4,26 s (2026-11-23). El diagnóstico de #85 mostró que el lock por organización (ADR-0003, ADR-0035) serializa por completo la ráfaga y que, dentro del lock, el tiempo se iba en un `INSERT` por alta.
- **Resolución (PR #119, `70ccd30`):** [ADR-0041](../adr/0041-ingesta-por-grupos-y-carga-abierta.md).
  - Las altas consecutivas se escriben en un `INSERT` multi-fila, con el mismo lock.
  - La prueba bloquea con un modelo abierto (Poisson, 1 push/s durante 10 min, p95 < 1,5 s y p99 < 3 s) y la ráfaga pasa a ser un reporte de capacidad.
  - La alerta `SyncPushSlow` vigila el disparador de ADR-0010 en producción.
  - Primera corrida verde de `load.yml` tras integrar: run 46215369110 (2026-11-29), fase abierta p95 0,073 s / p99 0,109 s; ráfaga (solo reporte) p95 2,00 s, antes 4,26 s.
- **Evidencia:** `gh run list --workflow load.yml` (runs 39273297855 … 45248985897); log de 45248985897: `FALLO: p95 4.255 s ≥ 1.5 s (riesgo S-05)`; `infra/load/push_load.py`.
- **Relacionado:** [#113](https://github.com/PMAPP-Org/SUNO_server/issues/113) (502 esporádico en la ráfaga del 2026-11-02, posible carrera de keep-alive entre Caddy y uvicorn).

## KI-02. ~~Cuatro pruebas de `test_load_script.py` fallan al correr la suite en local~~ — resuelto

- **Issue:** [#86](https://github.com/PMAPP-Org/SUNO_server/issues/86); cerrado por el PR #114.
- `infra/scripts/test_docker.sh` monta `infra/load/` de solo lectura en `/infra/load` (`835a63a`); el script de carga no cambia. La suite local queda sin fallas. Ver el [historial](historial.md), entrada 42.

## KI-03. ~~El job de pruebas del backend supera los 75 minutos~~ — resuelto

- **Issue:** [#87](https://github.com/PMAPP-Org/SUNO_server/issues/87), cerrado.
- Resuelto en el PR #94 (BD de test migrada una vez por sesión y clonada por módulo); ver el [historial](historial.md), entrada 38.

## KI-04. ~~La descripción de los movimientos generados usa el nombre vivo del ítem o material~~ — resuelto

- **Issue:** [#88](https://github.com/PMAPP-Org/SUNO_server/issues/88); se cierra con el PR de la rama `fix/deuda-menor`.
- El libro copia la etiqueta guardada en el documento: `CertificateLine.label` y `MaterialPurchaseLine.material_label` (migración 0032), y la clave de cada destino en el resumen impreso de cortes y planillas de tareo (`ee0d239`). Los documentos anteriores usan el nombre vigente, como antes. Sigue abierta la otra limitación de 6b: el PDF de un acta vieja muestra el contratado vigente de hoy. Ver el [historial](historial.md), entrada 43.

## KI-05. ~~MinIO de desarrollo sin imagen fijada (issue #21)~~ — resuelto
- **Issue:** [#21](https://github.com/PMAPP-Org/SUNO_server/issues/21); se cierra con el PR de la rama `fix/dev-s3-sustituto`.
- Resolución (2026-12-26): el override de desarrollo usa SeaweedFS 4.59 fijado por digest (servicio `s3`) y crea el bucket con su `weed shell`, sin `minio/mc`. Se probaron SeaweedFS, Garage y RustFS contra lo que exige `S3BlobStore` (PUT prefirmado con `x-amz-checksum-sha256`, rechazo del PUT alterado, `HEAD` con `ChecksumSHA256`); los tres cumplen y se eligió el primero. El job `s3-e2e` de `backend.yml` ejecuta `server/suno/attachments/tests/test_s3_e2e.py` contra esa imagen. Ver el [historial](historial.md), entrada 66.

## KI-06. Configuración pendiente de un Admin de la organización (issue #7)
- **Issue:** [#7](https://github.com/PMAPP-Org/SUNO_server/issues/7)

- **Título propuesto:** ya existe: [#7 «Pendiente (requiere Admin): protección de rama, dependency graph y releases»](https://github.com/PMAPP-Org/SUNO_server/issues/7). Añadirle `known-issue`.
- **Severidad:** S3. Sin protección de rama y con auto-integración temporal (EXC-002), un commit puede llegar a `master` (y a producción) sin revisión; Scorecard marca `BranchProtection` y `CodeReview` como altos.
- **Evidencia:** issue #7; `.github/CODEOWNERS`; `docs/seguridad/excepciones.md` (EXC-002); alertas de Scorecard abiertas en code scanning.

## KI-07. ~~Code scanning: alertas de Semgrep sobre CSRF que son falsos positivos~~ — resuelto

- **Issue:** [#89](https://github.com/PMAPP-Org/SUNO_server/issues/89); se cierra con el PR de la rama `fix/deuda-menor`.
- Causa: la regla `django-no-csrf-token` es de modo genérico y su `...` entre el token y `</form>` abarca como mucho 10 líneas; en la misma línea del `<form>` tampoco lo reconoce. En los 17 formularios largos el token pasa a justo antes de `</form>` y se quitan todas las supresiones `nosemgrep` de esa regla (`c243f95`). `server/suno/core/tests/test_templates_csrf.py` lo vigila. Las alertas abiertas de CSRF se cierran solas con el próximo análisis de `master`; en GitHub no se descartó nada. Quedan abiertas otras alertas (las `var-in-href` suprimidas con `nosemgrep`, que code scanning muestra igual, y las de Actions, `urllib` y CodeQL): ver el reporte del PR. Ver el [historial](historial.md), entrada 44.

## KI-08. ~~Hallazgos de revisión de C5/C6 sin verificar~~ — resuelto

- **Issue:** [#90](https://github.com/PMAPP-Org/SUNO_server/issues/90).
- Verificado el 2026-11-23: los cuatro hallazgos ya estaban corregidos en `181759b`, dentro del PR #37 (squash `ae782ad`). Quedan pruebas de regresión `test_regression_90_*`; ver el [historial](historial.md), entrada 41.

## KI-09. Sentry previsto pero no integrado
- **Issue:** [#91](https://github.com/PMAPP-Org/SUNO_server/issues/91)

- **Título propuesto:** `Errores de aplicación: Sentry (ADR-0010) no está integrado`
- **Severidad:** S4.
- **Descripción:** ADR-0010 y ADR-0014 cuentan con Sentry para errores de aplicación; no aparece en `requirements*` ni en `settings`. Hoy un 500 solo queda en los logs del contenedor.
- **Evidencia:** búsqueda de `sentry` en `server/` e `infra/` sin resultados.

## KI-10. ~~La reversa de la migración 0014 no tiene prueba automática~~ — resuelto

- **Issue:** [#92](https://github.com/PMAPP-Org/SUNO_server/issues/92); se cierra con el PR de la rama `fix/deuda-menor`.
- `server/suno/core/tests/test_quantity_matrix_migration.py` (`5dcfae1`) siembra registros con los modelos históricos de 0014, migra a 0013 y vuelve. Deshacer desde las hojas del grafo tardaba ~5 min; la prueba usa una base aparte y vacía migrada solo hasta 0014 (~11 s) y no toca la plantilla de `dbsupport`.
