# Modelo de datos de correspondencia (pieza C1)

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
