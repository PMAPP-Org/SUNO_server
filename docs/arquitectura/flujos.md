# Sincronización y flujo de datos entre la app y el servidor

La app trabaja sin conexión y sincroniza cuando hay red. El servidor es la autoridad: aplica cada cambio en la misma request y devuelve su fila si hay conflicto (ADR-0003). El contrato es [`server/openapi/v1.yaml`](../../server/openapi/v1.yaml) (OpenAPI 3.1, `info.version` 2.0.0); la app usa una copia fijada en su `contract/`.

## Carriles

| Carril | Endpoints | Qué viaja | Idempotencia |
|---|---|---|---|
| Sesión | `POST /v1/auth/login`, `/refresh`, `/logout`, `GET /v1/auth/access`, `GET /v1/server/info` | Tokens, perfil de acceso, versión de esquema y capacidades (`server_time`, límites). | Refresh rotado con detección de reuso. |
| Datos | `POST /v1/sync/push`, `GET /v1/sync/pull`, `GET /v1/sync/bootstrap` | Entidades `record`, `record_attachment` (push y pull), `assignment` y `form_template_version` (solo pull). | `op_uuid` (UUIDv7 del dispositivo) en `SyncOpLog`. |
| Adjuntos | `POST /v1/attachments/presign`, `POST /v1/attachments/{sha256}/commit`, `GET /v1/attachments/{sha256}/url` | Bytes directo al almacenamiento S3 con URL prefirmada; el API solo firma y verifica. | El `sha256` es la clave: subir dos veces el mismo archivo no duplica nada. |
| Cronograma y cantidades | `GET /v1/projects/tasks` | Tareas del agente, ítems planeados, ubicaciones, catálogo de ítems del proyecto y proyectos visibles, con `version` (`changed: false` si no cambió). | Lista completa versionada ([ADR-0037](../adr/0037-tareas-de-campo-en-endpoint-propio.md)). |
| Equipos | `GET /v1/equipment`, `POST /v1/equipment/{id}/meter-readings`, `/inspections`, `/fuel-fills`, `/usage-reports`, `GET …/life-sheet`, `GET /v1/fuel/catalog`, `GET /v1/transport/catalog`, `POST /v1/transport/trips` | Lecturas, preoperacionales, combustible, viajes e informes. | Cada envío lleva un id del cliente; la app los guarda en outboxes propias por tipo. |
| Mapas y capas | `GET /v1/basemaps`, `/basemaps/{id}/download`, `GET /v1/layers`, `/layers/{id}/download` | Mapas base MBTiles y capas GeoJSON por organización (URL prefirmada; la app reanuda con `Range` y verifica el `sha256`). | — |
| Privacidad | `POST /v1/consents` | Prueba de la autorización del titular (Ley 1581). | — |
| Jobs | `GET /v1/jobs/{id}` | Estado de un job; salida redactada y solo para administradores. | — |

Límites (`serverinfo/capabilities.py`): push de hasta 500 operaciones o 5 MiB; pull de hasta 1000 filas (500 por defecto); adjunto de hasta 25 MiB y 200 MiB por registro. `SCHEMA_VERSION = 2` y `MIN_SUPPORTED_SCHEMA_VERSION = 2`: la app anterior al renombre del concepto (esquema 1) ya no sincroniza ([ADR-0025](../adr/0025-solo-migraciones-aditivas-con-produccion.md)).

## Ciclo de sincronización

La app dispara el ciclo al abrir la pantalla de inicio, al volver al primer plano, cada 5 minutos con la app abierta y al guardar un registro; un ciclo a la vez (`SyncCoordinator` del cliente). Con la app cerrada no sincroniza todavía.

```mermaid
sequenceDiagram
    autonumber
    participant APP as App (Drift + outbox)
    participant API as api (Ninja)
    participant PG as PostgreSQL
    participant S3 as Almacenamiento S3

    Note over APP: Sin red: guardar = una transacción local<br/>(fila + operación de outbox + adjunto pendiente)

    APP->>API: POST /v1/sync/push {device_id, batch_uuid, schema_version, ops[]}
    Note over API: sin lock: parsea el lote y valida answers<br/>contra su versión de plantilla (inmutable)
    API->>PG: BEGIN + pg_advisory_xact_lock(org)
    API->>PG: ¿op_uuid en sync_op_log? (una consulta) → resultados guardados
    API->>PG: referencias, registros validados, change_seq = MAX + 1 (bajo el lock)
    loop por grupo de altas consecutivas / por update, delete o adjunto
        API->>PG: altas: INSERT multi-fila ON CONFLICT DO NOTHING RETURNING id
        API->>PG: update/delete: UPDATE con CAS (version = base_version)
    end
    API->>PG: INSERT sync_op_log + COMMIT
    API-->>APP: [{op_uuid, status: applied | conflict | rejected, server_row?, reason?}]
    Note over APP: conflict o rejected → cuarentena visible<br/>("Para revisar"); nunca se descarta en silencio

    APP->>API: POST /v1/attachments/presign {sha256, size, mime}
    API-->>APP: already_present o URL prefirmada (con checksum)
    APP->>S3: PUT (bytes)
    APP->>API: POST /v1/attachments/{sha256}/commit
    API->>S3: HEAD (tamaño y checksum certificado por el almacenamiento)
    API->>PG: Blob ON CONFLICT DO NOTHING

    APP->>API: GET /v1/sync/pull?cursor=c1:…&limit=500
    API->>PG: filas con change_seq > cursor (orden estricto) + tombstones
    API-->>APP: {rows[], next_cursor, has_more}
    Note over APP,API: cursor anterior a la purga de tombstones → 409 cursor_expired → bootstrap

    APP->>API: GET /v1/projects/tasks (si el agente tiene tareas)
    API-->>APP: lista completa + version (o changed: false)
```

## Reglas que conviene saber

- **Sin merge de tres vías.** En conflicto gana el servidor; la versión del agente queda en cuarentena para que decida (enviar su versión sobre la del servidor, o quedarse con la del servidor). Cada reintento usa un `op_uuid` nuevo, porque el servidor responde a un `op_uuid` conocido con el resultado guardado.
- **Estados de una operación**: el contrato tiene `applied`, `conflict` y `rejected`. El estado `duplicate` de doc 08 §4.2 no existe: un `op_uuid` repetido devuelve su resultado original.
- **Registro validado.** Cuando la última revisión de un registro es `approved`, el push ya no puede cambiar su tarea, su % ni sus cantidades (`record_validated`) ni borrarlo ([ADR-0038](../adr/0038-registro-validado-inmutable-desde-el-push.md)). La revisión (`review_record`) toma el mismo candado de organización que el push.
- **Cantidades (4a/4b).** Viajan dentro del registro (`Record.quantities`). El servidor solo rechaza problemas estructurales (`quantities_without_task`, `item_not_in_project`, `location_outside_task`, `duplicate_client_id`); lo demás se acepta y se resalta en la revisión.
- **Adjuntos independientes.** Un registro se acepta aunque sus fotos no hayan subido; el adjunto queda pendiente y se sube en su propio carril con backoff.
- **Orden del cursor.** `change_seq` se asigna bajo `pg_advisory_xact_lock(org)` y es único entre las cuatro entidades sincronizadas, para que un pull nunca salte una fila que commitea tarde (`sync/changeseq.py`).

## Del campo a los costos

```mermaid
flowchart LR
    reg["Registro sincronizado<br/>(avance % o cantidades)"] --> rev["Revisión en la web<br/>(validar / rechazar)"]
    rev -- "validado" --> ev["Control: EV<br/>(cantidades validadas × precio vigente)"]
    rev -- "validado" --> prop["Acta de contrato:<br/>cantidad propuesta = validado − pagado"]
    prop --> acta["Acta firmada y aprobada"] --> libro["Libro de costos (AC)"]
    compra["Compra / corte / ajuste<br/>de materiales (6c)"] --> libro
    manual["Costo manual o importado<br/>(aprobado por otra persona)"] --> libro
    auto["Automáticos: equipos propios<br/>(horas × tarifa) y transporte"] --> ac["Control: AC, CPI, EAC"]
    libro --> ac
```

Nada de lo que la app envía llega al dinero sin una validación humana en la web: el EV usa solo registros validados y el libro solo cuenta movimientos aprobados.

## Cierre mensual de costos (7a)

Cada obra cierra sus meses en orden; un mes cerrado no recibe movimientos del libro ([ADR-0042](../adr/0042-cierre-mensual-por-obra.md)). Cerrar y aprobar toman el mismo bloqueo de la fila del proyecto (`lock_project`, [ADR-0035](../adr/0035-orden-de-bloqueos.md)), así que una aprobación queda antes del cierre (y entra en la foto) o después (y se corre al mes abierto).

### Cerrar un mes

```mermaid
sequenceDiagram
    autonumber
    participant U as Gestor o Revisor (web)
    participant V as closing.views
    participant S as closing.services.close_period
    participant PG as PostgreSQL

    U->>V: POST …/cierres/2026-03/cerrar/
    V->>S: close_period(ctx, obra, mes)
    Note over S: can_close_period (approve de Costos en la obra)
    S->>PG: BEGIN + SELECT … FOR NO KEY UPDATE de la obra (lock_project)
    Note over S: permiso otra vez, ya con el bloqueo
    S->>PG: validaciones (checks.check_close): mes terminado, mes anterior cerrado,<br/>borradores del libro, compras, cortes, ajustes y tareo del mes; actas en curso (aviso)
    alt hay bloqueantes
        S-->>V: ClosingRejected(motivos) + ROLLBACK
        V-->>U: la página de cerrar con la lista de pendientes
    else sin bloqueantes
        S->>PG: PeriodClose del mes (get_or_create + FOR UPDATE)
        S->>PG: cargadores del control con corte al último día del mes
        S->>PG: flujo de caja al último día del mes con el mismo control (7b): libro, actas, compras a bodega, contratos
        Note over S: foto = obra, capítulos e ítems; "del mes" = acumulado − foto vigente del mes anterior;<br/>cuatro EAC; clave cashflow (7b); calc_version y huella SHA-256
        S->>PG: INSERT period_snapshot (versión n+1) + period_snapshot_budget_version
        S->>PG: UPDATE period_close: closed, closed_at, closed_by, version
        S->>PG: INSERT audit_event period.closed (mes, versión, huella) + COMMIT
        V-->>U: redirige al detalle del mes
    end
```

Reabrir (`reopen_period`) sigue el mismo camino: permiso `reverse` de Costos con alcance de organización y motivo, bloqueo de la obra, solo el último mes cerrado; la foto vigente se marca reemplazada (`superseded_at`, motivo; el disparador no deja cambiar nada más), el mes vuelve a `open` y se audita `period.reopened`. "Cerrar seleccionadas" (`close_many`) llama a `close_period` por obra, cada una en su transacción; una obra rechazada (pendientes, permiso retirado o una obra que ya no se encuentra) queda con su motivo y el lote sigue.

### Aprobar con fecha de un mes cerrado

```mermaid
sequenceDiagram
    autonumber
    participant U as Quien aprueba (web)
    participant W as Camino que escribe en el libro<br/>(libro, acta, compra, corte, ajuste, tareo)
    participant G as closing.dates (guardia)
    participant PG as PostgreSQL

    U->>W: Aprobar (el documento tiene fecha 20/03/2026)
    W->>PG: BEGIN + bloqueo de la obra (lock_project) → documento (FOR UPDATE)
    W->>G: effective_date / stamp_entries(ctx, obra, …)
    G->>PG: meses cerrados de la obra desde marzo
    alt marzo está cerrado (y abril abierto)
        G-->>W: incurred_on = 01/04/2026, document_date = 20/03/2026
    else marzo está abierto
        G-->>W: incurred_on = 20/03/2026, document_date = NULL
    end
    W->>PG: INSERT/UPDATE cost_entry aprobado + auditoría + COMMIT
    Note over U,PG: el libro marca el movimiento "tardío"; la foto de marzo no cambia<br/>y el informe de excepciones de marzo lo lista
```

La guardia exige estar dentro de `transaction.atomic` (si no, `RuntimeError`). Las fichas de cada documento muestran antes de "Aprobar" la fecha con que quedará (`late_notice`). Los costos automáticos (equipos propios y transporte) no pasan por aquí: se calculan al momento y el informe de excepciones los lista si cambian después del cierre.

## Flujo de caja proyectado (7b)

Pagos **esperados** de la obra, calculados al abrir la pestaña "Flujo de caja", como el Control ([ADR-0043](../adr/0043-flujo-de-caja-proyectado.md)). SUNO no registra pagos.

### Ver el flujo de caja

```mermaid
sequenceDiagram
    autonumber
    participant U as Quien lee Costos (web)
    participant V as cashflow.views
    participant L as cashflow.loader
    participant C as cashflow.calc (puro)
    participant PG as PostgreSQL

    U->>V: GET …/proyectos/<id>/flujo/
    V->>PG: get_costs_project (404 sin Costos u otra organización)
    V->>L: load_cashflow(ctx, obra, today=hoy)
    L->>PG: load_control_input con costos (corte hoy) → compute: BAC, EV, AC directo, costos automáticos
    Note over L: segundo compute con las fechas actuales de las tareas y sin costos:<br/>valor planeado restante por mes
    L->>PG: libro aprobado agregado por día y tipo (sin actas, cortes ni ajustes)
    L->>PG: actas aprobadas y anuladas con sus fechas en el libro (neto, amortización, retención)
    L->>PG: compras a bodega aprobadas y anuladas (total, fecha, anulación)
    L->>PG: contratos aprobados o liquidados (anticipo, aprobación, fin) y Días de pago
    L->>C: compute_cashflow: pagos +D, anticipos, retenciones, ETC repartido
    C-->>V: serie mensual, indicadores 1 a 4, avisos
    V->>PG: foto vigente del último mes cerrado (solo data.cashflow)
    Note over V: desviación = 3 meses siguientes al cierre: hoy − foto
    V-->>U: tarjetas, gráfica SVG, tabla y nota "Días de pago (N días)"
```

Exportar (`…/flujo/flujo.xlsx`) hace el mismo cálculo, pide `can_export_costs` y audita `cashflow.exported`. "Días de pago" se cambia en ⚙ Configuración ▸ De la organización ▸ General (`plataforma/configuracion/general/`; la ruta vieja `plataforma/organizacion/` redirige, ADR-0057): permiso de administrar accesos, fila de la organización bloqueada (`lock_organization`) y auditoría `org.payment_days_changed` con el valor anterior y el nuevo.

## Correspondencia (C1)

Registro de la correspondencia de cada obra ([ADR-0044](../adr/0044-registro-de-correspondencia.md)). Sin JavaScript: cada paso es un formulario.

### Radicar desde un `.eml`

```mermaid
sequenceDiagram
    autonumber
    participant U as Gestor o Colaborador (web)
    participant V as correspondence.views
    participant F as correspondence.files / eml / prefill
    participant S as correspondence.services
    participant B as BlobStore (S3 o disco)
    participant PG as PostgreSQL

    U->>V: POST …/correspondencia/nueva/ (archivo)
    V->>F: stage_original: firma del archivo (.eml, .msg o PDF), parse_eml (texto, nunca HTML)
    F->>B: put_blob del original y de cada anexo (sin fila Blob)
    F-->>V: token firmado (1 h): org, usuario, obra, nonce, huellas, Message-ID
    V->>PG: prefill: sugerencias del directorio (correo exacto, dominio), Message-ID repetido
    V-->>U: formulario prellenado con el plazo propuesto y su origen
    U->>V: "Recalcular plazo" (opcional): resolve_term(obra, tipo, sentido, entidad)
    U->>V: "Radicar"
    V->>S: register_communication(ctx, obra, datos, token)
    S->>B: head de cada archivo (fuera de la transacción)
    S->>PG: BEGIN; lock_project; gastar nonce; contador FOR UPDATE (+1)
    S->>PG: comunicación con radicado, partes, Blob y soportes, "Responde a" (FOR UPDATE por pk)
    S->>PG: audit communication.registered; COMMIT
    V-->>U: redirección al detalle con el radicado
```

Lo subido y nunca radicado no tiene fila `Blob`: lo borra el GC de subidas sin confirmar a las 24 h ([ADR-0007](../adr/0007-adjuntos-s3-por-contenido.md)).

### Estado de una comunicación

```mermaid
flowchart LR
    datos["voided_at, requires_response,<br/>response_due_on, closed_without_response_at,<br/>primera respuesta no anulada (received_on)"]
    py["states.derive_state<br/>(detalle, pruebas)"]
    sql["queries.with_state<br/>(CASE en SQL: registro, filtros, tablero)"]
    estado["anulada · informativa · a tiempo · tarde ·<br/>cerrada · vencida · pendiente"]
    datos --> py --> estado
    datos --> sql --> estado
```

"Hoy" es la fecha local de la organización. Una prueba comprueba que el estado en Python y en SQL coincide para cada caso.

## Ingesta de correo (C2)

Lectura periódica de las cuentas vinculadas ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)). Todo es de solo lectura en el buzón.

```mermaid
sequenceDiagram
    autonumber
    participant W as worker (correspondence.sync_mail)
    participant Y as mail_sync
    participant N as mail_net / imap
    participant M as Servidor IMAP
    participant I as mail_ingest + classify
    participant S as services (C1)
    participant B as BlobStore
    participant PG as PostgreSQL

    W->>Y: sync_organization(org): cuentas activas o con error que ya toca leer
    Y->>PG: arriendo de la cuenta (UPDATE condicionado)
    Y->>N: resolve_target: nombre → IP pública validada
    N->>M: TLS (o STARTTLS) a la IP, con SNI; AUTHENTICATE PLAIN
    Y->>M: LIST (\Sent), EXAMINE INBOX / Enviados → UIDVALIDITY, UIDNEXT
    Y->>M: UID SEARCH UID n:* SINCE (máx. 200) y BODY.PEEK[HEADER]
    Y->>I: ¿repetido? (Message-ID, remitente, asunto y fecha) → clasificar con las cabeceras
    alt ignorado (modo personal) o repetido
        Y->>PG: avanza el cursor
    else entra
        Y->>M: BODY.PEEK[] (≤ 25 MB)
        I->>B: put_blob del .eml y sus anexos (sin fila Blob)
        I->>PG: BEGIN; cursor FOR UPDATE; Blob; hilo/regla → S.file_from_mail (proyecto → contador → solicitud) o bandeja; MailMessage; cursor = UID; COMMIT
    end
    Y->>PG: estado de la cuenta (activa, o error con espera / pausa); suelta el arriendo
```

Otro correo distinto con un `Message-ID` ya recibido (un remitente mal configurado, #182) va siempre a "Por clasificar" con una nota, aunque una regla o un hilo lo radicaría.

Un correo que no se puede radicar solo (falta el remitente en el directorio, una regla apunta a un tipo inactivo, no hay plazo) queda en "Por clasificar" con el motivo; desde allí se radica con el formulario de C1, que reutiliza los blobs guardados y marca el correo como radicado en la misma transacción.

## Microsoft 365 y Outlook (C3)

Conectar una cuenta y leerla por Microsoft Graph ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). Desde "clasificar" en adelante es el flujo de C2.

```mermaid
sequenceDiagram
    autonumber
    actor G as Gestor (navegador)
    participant A as api (ms_views + ms_connect)
    participant PG as PostgreSQL
    participant L as login.microsoftonline.com
    participant M as graph.microsoft.com
    participant W as worker (mail_sync + graph_reader)

    G->>A: POST conectar (CSRF)
    A->>PG: MailOAuthFlow: huella del state y de la sesión, code_verifier cifrado (10 min)
    A-->>G: 302 a Microsoft (PKCE, state, nonce, solo lectura)
    G->>L: inicia sesión y aprueba
    L-->>G: 302 a /microsoft/retorno/?code&state
    G->>A: GET retorno (cookie SameSite=Lax)
    A->>PG: gasta el flujo: mismo usuario, misma sesión, vigente y sin usar
    A->>L: code + code_verifier + secreto de la app → tokens
    A->>L: llaves públicas → valida el id_token
    A->>M: /me y Recibidos: ¿es la cuenta escrita?, ¿se puede leer?
    A->>PG: cursores → organización → cuenta: token cifrado, cuenta activa, auditoría
    A-->>G: 302 a la página de resultado, sin el código

    W->>PG: arriendo de la cuenta
    W->>L: token de renovación → token de acceso (y uno de renovación nuevo)
    W->>PG: guarda el nuevo antes de leer
    loop Recibidos y Enviados
        W->>M: primero por fecha; después messages/delta (solo metadatos)
        W->>M: $value del correo que entra (≤ 25 MB)
        W->>PG: un correo, una transacción (C2)
        W->>PG: avance, al terminar cada página
    end
```

## Seguimiento de la correspondencia (C4a)

```mermaid
flowchart LR
    R[Radicar a mano] --> A{Responsable}
    I[Ingesta IMAP o Graph] -->|por defecto de la obra| A
    A --> P[Mis pendientes]
    A --> N[Contador del menú]
    P -->|sin responsable| T[Tomarla]
    T --> A
    P -->|atraso ≥ 3 días hábiles| E[Escaladas a los Gestores]
    P -->|atraso ≥ 30 días hábiles| S[Renglón de antiguas]
    D[Detalle] -->|Gestor| X[Prorrogar: hasta el doble si aplica la Ley 1755]
    X --> P
```

Todo se calcula al abrir la página, con la fecha local de `America/Bogota`: no hay tarea periódica ni correo.

## Entregables (C4b)

```mermaid
flowchart LR
    C[Contrato] -->|Nuevo entregable o serie| E[Entregable abierto]
    O[Oficio radicado] -->|Crear entregable| E
    E --> P[Mis pendientes y contador]
    E --> K[Calendario de la obra]
    R[Radicar la entrega] -->|Es la entrega de| D[Entregado a tiempo o tarde]
    E -->|Radicado de la entrega| D
    D -->|se anula la comunicación| E
    E -->|Gestor o su responsable| Y[Reprogramar con motivo]
    E -->|Gestor| X[Cerrar sin entrega o anular]
    T[Tarea del cronograma] -.->|solo avisa| E
```

Todo se calcula al abrir la página, con la fecha local de `America/Bogota`. No hay tarea periódica ni correo.
