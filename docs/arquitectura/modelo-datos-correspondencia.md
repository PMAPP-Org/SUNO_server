# Modelo de datos de correspondencia (piezas C1 a C4b)

Las tablas viven en `server/suno/core/models/correspondence.py` y se crean en la migración `0035_correspondence`, que también siembra los tipos por defecto de cada organización y da la sección `CORRESPONDENCE` a la administración existente. Todas heredan de `OrgScopedModel` (llevan `org_id NOT NULL` y se leen con `scoped_qs`). Decisiones en [ADR-0044](../adr/0044-registro-de-correspondencia.md); spec en `plans/2026-12-09-correspondencia-c1-registro-design.md`.

```mermaid
erDiagram
    ORGANIZATION ||--o{ CORRESPONDENCE_ENTITY : "directorio"
    ORGANIZATION ||--o{ COMMUNICATION_TYPE : "catálogo"
    ORGANIZATION ||--o{ PROJECT : ""
    CORRESPONDENCE_ENTITY ||--o{ CORRESPONDENCE_CONTACT : "contactos"
    PROJECT ||--o{ PROJECT_COMMUNICATION_TERM : "plazos de la obra"
    COMMUNICATION_TYPE ||--o{ PROJECT_COMMUNICATION_TERM : ""
    PROJECT ||--o{ CORRESPONDENCE_COUNTER : "consecutivo por sentido y año"
    PROJECT ||--o{ COMMUNICATION : "registro"
    COMMUNICATION_TYPE ||--o{ COMMUNICATION : ""
    CORRESPONDENCE_ENTITY |o--o{ COMMUNICATION : "remitente (entrante)"
    CORRESPONDENCE_CONTACT |o--o{ COMMUNICATION : "contacto remitente"
    COMMUNICATION ||--o{ COMMUNICATION_RECIPIENT_ENTITY : "destinatarios"
    CORRESPONDENCE_ENTITY ||--o{ COMMUNICATION_RECIPIENT_ENTITY : ""
    COMMUNICATION ||--o{ COMMUNICATION_RECIPIENT_CONTACT : "destinatarios"
    CORRESPONDENCE_CONTACT ||--o{ COMMUNICATION_RECIPIENT_CONTACT : ""
    COMMUNICATION ||--o{ COMMUNICATION_RESPONSE : "solicitud (request)"
    COMMUNICATION ||--o{ COMMUNICATION_RESPONSE : "respuesta (response)"
    COMMUNICATION ||--o{ COMMUNICATION_FILE : "soportes"
    BLOB ||--o{ COMMUNICATION_FILE : "contenido"

    PROJECT {
        char code
        char correspondence_prefix "vacío = derivado del code; fijo con el primer radicado"
    }
    CORRESPONDENCE_ENTITY {
        char name "único por organización sin mayúsculas"
        char tax_id
        char role "client, supervisor, subcontractor, supplier, authority, other"
        array email_domains
        smallint inbound_response_days "plazo para responderle"
        char inbound_day_kind
        smallint outbound_response_days "plazo en que nos responde"
        char outbound_day_kind
        bool is_active
    }
    CORRESPONDENCE_CONTACT {
        char name
        char position
        char email "minúscula; único entre activos"
        char phone
        bool is_active
    }
    COMMUNICATION_TYPE {
        char name "único por organización sin mayúsculas"
        bool requires_response
        smallint response_days "1 a 120"
        char response_day_kind "business o calendar"
        bool is_active
    }
    PROJECT_COMMUNICATION_TERM {
        bool requires_response
        smallint response_days
        char response_day_kind
    }
    CORRESPONDENCE_COUNTER {
        char direction "IN u OUT"
        smallint year
        int last_number
    }
    COMMUNICATION {
        char direction "IN u OUT"
        smallint year
        int sequence
        char filing_number "PREFIJO-E|S-AAAA-NNNN, inmutable"
        char subject
        text summary
        date document_date
        date received_on "recibo o envío; corre el plazo"
        char external_reference
        char message_id
        url source_url "solo https"
        bool requires_response
        date response_due_on
        timestamp closed_without_response_at
        timestamp voided_at
    }
    COMMUNICATION_RECIPIENT_ENTITY {
        char role "to o cc"
        bool is_primary "destinatario principal de una saliente"
    }
    COMMUNICATION_RECIPIENT_CONTACT {
        char role "to o cc"
    }
    COMMUNICATION_FILE {
        char role "original o attachment"
        char file_name
        char content_type
        bigint size
    }
    BLOB {
        char sha256 PK
        char mime "lista blanca o application/octet-stream"
    }
    COMMUNICATION_FORM_TOKEN {
        char nonce "único: un formulario radica una sola vez"
    }
```

## Estado derivado (no se guarda)

Se calcula igual en `correspondence/states.py` (Python) y en `correspondence/queries.py` (SQL, para filtrar y contar). Las reglas se aplican en este orden:

| Estado | Condición |
|---|---|
| `void` — Anulada | `voided_at` no nulo. |
| `no_response_needed` — Informativa | `requires_response = false`. |
| `answered_on_time` — Respondida a tiempo | La primera respuesta no anulada llegó (`received_on`) a más tardar en `response_due_on`. |
| `answered_late` — Respondida tarde | La primera respuesta no anulada llegó después. |
| `closed` — Cerrada sin respuesta | `closed_without_response_at` no nulo (una respuesta posterior gana). |
| `overdue` — Vencida | Hoy (fecha local, `America/Bogota`) > `response_due_on`. |
| `pending` — Pendiente | Lo demás. |

Una entrante que requiere respuesta es algo que **debemos**; una saliente, algo que **nos deben**.

## Invariantes de la base de datos

- `project.correspondence_prefix` solo con `[A-Z0-9-]` (`project_correspondence_prefix_chars`).
- Entidad: nombre único por organización sin distinguir mayúsculas; cada par de plazo (`inbound_*`, `outbound_*`) es nulo entero o tiene días entre 1 y 120 y clase válida.
- Contacto: correo en minúscula; único por organización entre los activos (índice único parcial).
- Tipo y plazo de la obra: días entre 1 y 120, nulos si no requiere respuesta; clase `business` o `calendar`; `UNIQUE (project, type)` en el plazo de la obra.
- Contador: `UNIQUE (project, direction, year)`.
- Comunicación: `UNIQUE (project, direction, year, sequence)` y `UNIQUE (project, filing_number)`; `sequence ≥ 1`; fecha límite si y solo si requiere respuesta; una entrante tiene entidad remitente y una saliente no tiene remitente; `source_url` vacío o `https://`; el cierre sin respuesta y la anulación llevan fecha, autor y motivo, o nada.
- Destinatarios: una entidad y un contacto una sola vez por comunicación; un solo destinatario principal, y solo con papel `to`.
- Respuestas: `UNIQUE (request, response)` y `request <> response`.
- Soportes: un solo `original` por comunicación (índice único parcial); `size ≥ 1`.
- `communication_form_token.nonce` único.

## Invariantes del servicio

- Un dominio de correo pertenece a una sola entidad activa de la organización, y los dominios públicos (`gmail.com`, `outlook.com`, `hotmail.com`, `yahoo.com`, `icloud.com`) se rechazan. Toda escritura del directorio y de los tipos bloquea antes la organización, para serializar esta regla.
- Las partes de una comunicación nueva o editada están activas; el contacto remitente es de la entidad remitente; elegir un contacto destinatario agrega su entidad.
- Una respuesta es del mismo proyecto y del sentido opuesto, la solicitud requiere respuesta y ninguna de las dos está anulada.
- Cerrar sin respuesta solo en estado pendiente o vencida; los motivos de cierre y anulación tienen al menos 10 caracteres; una anulada no se edita, no se cierra, no liga ni recibe soportes.
- El prefijo solo cambia mientras la obra no tenga comunicaciones; el radicado, el sentido y el proyecto no se editan nunca.
- Los soportes no se borran ni se reemplazan; el original se puede subir después solo si falta.

## Pieza C2: ingesta de correo

Tablas en `server/suno/core/models/mail.py`, migración `0036_mail_ingest` ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)).

```mermaid
erDiagram
    ORGANIZATION ||--o{ MAIL_ACCOUNT : "cuentas"
    PROJECT |o--o{ MAIL_ACCOUNT : "obra por defecto"
    MAIL_ACCOUNT ||--o{ MAIL_FOLDER_CURSOR : "inbox y sent"
    MAIL_ACCOUNT ||--o{ MAIL_MESSAGE : "leídos"
    MAIL_ACCOUNT |o--o{ MAIL_RULE : "solo esa cuenta"
    MAIL_RULE |o--o{ MAIL_MESSAGE : "coincidió"
    PROJECT ||--o{ MAIL_RULE : "destino"
    COMMUNICATION_TYPE ||--o{ MAIL_RULE : "destino"
    CORRESPONDENCE_ENTITY |o--o{ MAIL_RULE : "parte"
    COMMUNICATION |o--o{ MAIL_MESSAGE : "radicado"
    BLOB |o--o{ MAIL_MESSAGE : ".eml"

    MAIL_ACCOUNT {
        email address "único por organización, minúscula"
        char security "ssl (993) o starttls (143)"
        bytes secret "Fernet; vacío si está desactivada"
        char mode "dedicated o personal"
        char status "active, error, paused, disabled"
        datetime next_sync_at "espera tras un fallo"
        datetime sync_lease_until "arriendo de la lectura"
    }
    MAIL_FOLDER_CURSOR {
        char role "inbox o sent"
        char name "nombre real en el servidor"
        bigint uidvalidity
        bigint last_uid
    }
    MAIL_MESSAGE {
        bigint uid
        char message_id "único por organización si no está vacío"
        char sha256 "único por cuenta si no está vacío"
        json files "original y anexos ya registrados"
        char outcome "filed, inbox, discarded, too_large"
        char reason "thread, reserved_number, rule, default_project, none, unreadable"
    }
    MAIL_RULE {
        smallint priority "única por organización, diferida"
        char action "file o inbox"
    }
```

Invariantes de la base de datos: `mail_account` con correo en minúscula, puerto atado al modo y valores conocidos; un cursor por cuenta y carpeta, `last_uid ≥ 0`; `mail_rule` con al menos una condición (correo, dominio, entidad o términos), parte en minúscula y prioridad ≥ 1; `mail_message` con `UNIQUE (account, folder_role, uidvalidity, uid)`, radicado si y solo si tiene comunicación, descarte con fecha, autor y motivo de 5 o más letras (o nada), sin blob ni huella si es demasiado grande, y huella hexadecimal.

Invariantes del servicio: la contraseña solo entra cifrada y no sale; el cursor solo avanza; un correo se radica o se descarta una vez; lo ignorado en modo personal no crea fila.

### Pieza C3: Microsoft 365 y Outlook

Migración `0037_mail_microsoft` ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). Una tabla nueva y columnas en las de C2.

```mermaid
erDiagram
    MAIL_ACCOUNT ||--o{ MAIL_OAUTH_FLOW : "conexiones en curso"
    APP_USER ||--o{ MAIL_OAUTH_FLOW : "la inició"

    MAIL_ACCOUNT {
        char provider "microsoft: sin servidor, puerto ni usuario"
        bytes secret "token de renovación cifrado"
        char status "además, pending: sin conectar"
        bool is_shared "buzón compartido"
        char ms_tenant_id "tid de quien autorizó"
        char ms_user_id "oid de quien autorizó"
        char ms_username "su correo, para mostrarlo"
        datetime connected_at
    }
    MAIL_FOLDER_CURSOR {
        datetime read_from "lo recibido antes ya se leyó"
        text delta_link "por dónde sigue messages/delta"
    }
    MAIL_MESSAGE {
        char external_id "id inmutable de Graph; único por cuenta"
        char conversation_id "conversación de Outlook"
    }
    MAIL_OAUTH_FLOW {
        char state_hash "SHA-256, único"
        char session_hash "HMAC de la sesión"
        bytes code_verifier "cifrado; se borra al usarlo"
        datetime expires_at "10 minutos"
        datetime used_at "un solo uso"
        char result "en qué terminó"
    }
```

Invariantes de la base de datos: una cuenta IMAP tiene servidor, puerto y usuario, y una de Microsoft no tiene ninguno; los datos de Microsoft están vacíos en las demás; una cuenta sin conectar no guarda token; un correo tiene UID de IMAP o id de Microsoft, nunca los dos; una conexión usada no conserva el `code_verifier`.

Al revertir la 0037, las cuentas de Microsoft quedan como "Otro servidor IMAP", desactivadas y sin token, y sus correos reciben un UID propio: no se borra nada.

## Pieza C4a: responsables y seguimiento

| Tabla | Campos nuevos |
|---|---|
| `communication` | `assignee_id`, `assigned_at`; `original_due_on`, `extended_at`, `extended_by_id`, `extension_reason`, `extension_notice_id` |
| `communication_type` | `statutory_petition` (Ley 1755) |
| `project_correspondence_settings` (nueva, una por obra) | `default_assignee_id` |
| `correspondence_settings` (nueva, una por organización) | `lead_business_days` (3), `escalate_after_business_days` (3), `stale_after_business_days` (30) |

Invariantes en la BD: una prórroga tiene fecha original, autor y un motivo de 10 caracteres o más (`communication_extension_ok`); una prorrogada requiere respuesta (`communication_original_due_needs_response`); los rangos de la configuración y que el tope de las antiguas sea mayor que el escalamiento. Invariantes del servicio: el responsable puede ver la obra al asignarlo; el tope del doble. Índice parcial `communication_open_due_idx` para lo abierto por obra y fecha límite. Migración `0041_correspondence_followup`; al revertirla se pierden responsables, prórrogas y configuración, y los dos tipos sembrados quedan como tipos normales.

## Pieza C4b: entregables

| Tabla | Campos |
|---|---|
| `deliverable` | `project_id`, `code` (`ENT-NNNN`), `title`, `description`, `origin` (`contract`/`request`), `source_communication_id`, `direction` (`OUT` debemos / `IN` nos deben), `counterpart_entity_id`, `expected_type_id`, `contract_reference`, `assignee_id`, `assigned_at`, `due_on`, `baseline_due_on`, `task_id`, `series_id`, `series_index` (lugar en la regla de la serie), `detached`, `waived_*`, `voided_*`, autoría |
| `deliverable_submission` | `deliverable_id`, `communication_id`, `linked_by_id`, `linked_at` |
| `deliverable_series` | La plantilla (como el entregable), `frequency`, `interval`, `day_of_month`, `weekday`, `start_on`, `end_on` o `count`, `business_day_adjust`, `cancelled_*`, autoría |
| `deliverable_counter` | `project_id` (único), `last_number` |

**Invariantes en la BD:**
- `UNIQUE (project, code)`, `UNIQUE (deliverable, communication)` y `UNIQUE (series, series_index)`;
- `series_index` va si y solo si hay serie, y empieza en 1;
- el origen `request` va si y solo si hay comunicación de origen;
- `due_on <= baseline_due_on + 3653 días`;
- un entregable no está a la vez cerrado sin entrega y anulado;
- motivos de 10 o más caracteres;
- en la serie: fin o número de entregas (uno de los dos), rangos de `interval`, el día del mes solo en la mensual y el de la semana solo en la semanal.

**Invariantes del servicio:**
- la entrega es de la misma obra, sin anular y del sentido que cumple;
- el responsable puede ver la obra;
- la tarea es de la obra.

**Estado derivado:** anulado, cerrado sin entrega, entregado a tiempo o tarde (primera entrega no anulada, por `received_on`), vencido o pendiente.

Índice parcial `deliverable_open_due_idx (project, due_on)` sobre los abiertos. Migración `0042_correspondence_deliverables`; al revertirla se borran las cuatro tablas.
