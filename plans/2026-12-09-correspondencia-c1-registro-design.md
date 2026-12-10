# Correspondencia, pieza C1: registro de comunicaciones y directorio

Fecha: 2026-12-09. Repo: `SUNO_server` (una PR, web). La app no cambia.

## Contexto

El usuario quiere un módulo nuevo de **Correspondencia** con estas capacidades:

- vincular cuentas de Gmail, Outlook o Hostinger y recibir los correos;
- clasificar los correos por la cuenta de origen y por el asunto;
- llevar historial y trazabilidad de la correspondencia;
- controlar qué solicitudes se respondieron y cuáles no se atendieron;
- llevar el cronograma de entregables;
- guardar enlaces a los correos registrados;
- mantener un directorio de correspondencia.

### Lo que hace la industria

Investigado el 2026-12-09. Fuentes al final.

- **Un registro único por proyecto.** Cada comunicación tiene número consecutivo (radicado), tipo configurable, remitente, destinatarios, hilo de respuestas y adjuntos. Así lo hacen Aconex (Mail), Procore (Correspondence), Newforma (Project Email) y la radicación de comunicaciones oficiales en Colombia.
- **Las comunicaciones que requieren respuesta son el centro del control.** Llevan fecha límite y estados (pendiente, vencida, respondida) en tablero. En las entidades públicas, lo entregado sin radicar no tiene validez (ANI, IDU). Por eso la trazabilidad de quién, cuándo y qué número es el valor central.
- **Archivar correos por proyecto.** Se usa una dirección del proyecto, o se sugiere el proyecto por remitente, palabras clave o hilo. Esto es C2 y C3.
- **El cronograma de entregables** es un registro con fecha requerida, cuya entrega se liga a una comunicación. Es C4.
- **Integración con proveedores de correo:**
  - Gmail por API con OAuth exige una auditoría de seguridad anual (CASA) para leer correo. Por IMAP funciona con una contraseña de aplicación.
  - Microsoft eliminó la contraseña básica en IMAP; se entra con OAuth por Microsoft Graph.
  - Hostinger funciona por IMAP simple.

## Piezas del módulo

Decisión del usuario del 2026-12-09.

| Pieza | Alcance |
|---|---|
| **C1** (esta) | Registro de comunicaciones con radicado, directorio, catálogo de tipos, control de respuestas y tablero. Carga manual o desde `.eml`. |
| C2 | Ingesta automática por IMAP (Hostinger, Gmail, Google Workspace): cuentas con credencial cifrada, sincronización incremental, hilos, reglas de clasificación y bandeja "Por clasificar". |
| C3 | Conector Microsoft 365 / Outlook por OAuth (Graph) sobre el mismo flujo de C2. |
| C4 | Cronograma de entregables y avisos por correo. |

Los usuarios usan los cuatro proveedores. Por eso Outlook (C3) va antes que los entregables.

## Decisiones tomadas

Aprobadas por el usuario el 2026-12-09.

| # | Tema | Decisión |
|---|---|---|
| 1 | Orden | C1 → C2 → C3 → C4. |
| 2 | Alcance | Cada comunicación pertenece a un **proyecto**, con los permisos del proyecto. Lo general de la empresa va a un proyecto administrativo. |
| 3 | Radicado | `PREFIJO-E\|S-AAAA-NNNN`. El consecutivo es independiente por proyecto, sentido y año. |
| 4 | Respuestas | Se controlan en **ambos sentidos**: lo que debemos y lo que nos deben. Una solicitud se cierra al ligar la comunicación que la responde, o a mano "sin respuesta" con motivo. |
| 5 | Directorio | Entidades y contactos de la **organización**, compartidos entre proyectos. No toca contratos ni compras. |
| 6 | Soporte | Archivo original inmutable (`.eml`, `.msg` o PDF) con anexos y huella SHA-256, más un enlace opcional al webmail. Del `.eml` se llenan los datos solos. |
| 7 | Plazos | Cada plazo dice si cuenta en **días hábiles** (con los festivos de Colombia) o **calendario**. La fecha límite siempre se puede editar. |
| 9 | Plazos personalizables | Hay tres niveles de plazo, de menor a mayor prioridad: el **tipo** (organización), el **tipo en la obra** y la **entidad**. Gana el más específico. Decisión del usuario del 2026-12-09. |
| 8 | Modelo | La obligación de responder vive en la comunicación y el estado se deriva; no hay una entidad "solicitud" aparte (enfoque A). |

## 1. Modelo de datos

Hay tablas nuevas en `core`, en la siguiente migración libre (0035). Todas heredan de `OrgScopedModel`. La base de datos impone los `CHECK` y los `UNIQUE` indicados.

### 1.1 Directorio (de la organización)

**`CorrespondenceEntity`** — "Entidad"

| Campo | Tipo | Nota |
|---|---|---|
| `name` | char 200 | Único por organización, sin distinguir mayúsculas. |
| `tax_id` | char 40, opcional | NIT. |
| `role` | choices | `client` (cliente), `supervisor` (interventoría), `subcontractor` (subcontratista), `supplier` (proveedor), `authority` (entidad pública), `other` (otro). |
| `email_domains` | `ArrayField(char 253)` | Por ejemplo `interventoria.com`. Se guardan en minúscula y sin `@`. Un dominio no puede estar en dos entidades activas de la misma organización (se valida en el servicio). Los dominios de correo públicos (`gmail.com`, `outlook.com`, `hotmail.com`, `yahoo.com`, `icloud.com`) se rechazan, porque no identifican una entidad. |
| `inbound_response_days`, `inbound_day_kind` | small int nulo; `business` o `calendar` | Plazo propio para **responder lo que esta entidad nos manda** (lo que debemos). Es nulo si no se personaliza. |
| `outbound_response_days`, `outbound_day_kind` | small int nulo; `business` o `calendar` | Plazo propio en que **esta entidad debe respondernos** (lo que nos deben). Es nulo si no se personaliza. |
| `is_active` | bool | |
| `created_by`, `created_at`, `updated_by`, `updated_at` | | El patrón de siempre. |

Los dos plazos de la entidad tienen un `CHECK` entre 1 y 120, y en cada par los dos campos son nulos o ninguno lo es. Un plazo de entidad aplica a todos los tipos que requieren respuesta. No cambia si un tipo requiere respuesta, solo cuántos días hay para darla.

**`CorrespondenceContact`** — "Contacto"

| Campo | Tipo | Nota |
|---|---|---|
| `entity` | FK `CorrespondenceEntity` | PROTECT. |
| `name` | char 160 | |
| `position` | char 120, opcional | Cargo. |
| `email` | `EmailField`, opcional | En minúscula. Único por organización entre los contactos activos, con un índice único parcial. |
| `phone` | char 40, opcional | |
| `is_active` | bool | |
| auditoría de autor | | |

Ninguna de las dos se borra si tiene comunicaciones; se desactiva.

### 1.2 Catálogo de tipos (de la organización)

**`CommunicationType`** — "Tipo de comunicación"

| Campo | Tipo | Nota |
|---|---|---|
| `name` | char 80 | Único por organización. |
| `requires_response` | bool | Valor por defecto al registrar. |
| `response_days` | `PositiveSmallIntegerField`, nulo | Plazo por defecto. `CHECK` entre 1 y 120. Es nulo si no requiere respuesta. |
| `response_day_kind` | `business` (hábiles) o `calendar` (calendario) | Por defecto `business`. |
| `is_active` | bool | |

**`ProjectCommunicationTerm`** — "Plazo de la obra" (por proyecto y tipo)

| Campo | Tipo | Nota |
|---|---|---|
| `project` | FK | CASCADE. |
| `type` | FK `CommunicationType` | PROTECT. `UNIQUE (project, type)`. |
| `requires_response` | bool | Reemplaza el del tipo en esta obra. |
| `response_days`, `response_day_kind` | Igual que en el tipo | Mismo `CHECK`. |

Si no hay fila, la obra usa el tipo de la organización. Borrar la fila vuelve al plazo de la organización.

La siembra por organización la hace una migración de datos, y se crea igual al crear una organización. Los tipos sembrados:

| Tipo | Requiere respuesta | Plazo |
|---|---|---|
| Oficio | sí | 10 días hábiles |
| Solicitud | sí | 10 días hábiles |
| Derecho de petición | sí | 15 días hábiles |
| Notificación | no | — |
| Acta | no | — |
| Informe | no | — |
| Otro | no | — |

Los plazos son editables.

### 1.3 Comunicación (del proyecto)

**`Project.correspondence_prefix`** es un campo nuevo, char 20.

- El valor por defecto es el `code` del proyecto o, si está vacío, `PRY`.
- Solo admite `[A-Z0-9-]`.
- Se puede cambiar mientras el proyecto no tenga comunicaciones. Después queda fijo, para que los radicados sean estables.

**`CorrespondenceCounter`** guarda el consecutivo del radicado.

- Campos: `project`, `direction`, `year` y `last_number`.
- `UNIQUE (project, direction, year)`.
- El número se toma con `select_for_update` dentro de la transacción del registro, así que no deja huecos ni repite.

**`Communication`** — "Comunicación"

| Campo | Tipo | Nota |
|---|---|---|
| `project` | FK | PROTECT. |
| `direction` | `IN` o `OUT` | Entrante o saliente. |
| `year`, `sequence` | int | `UNIQUE (project, direction, year, sequence)`. |
| `filing_number` | char 40 | Se calcula al crear: `f"{prefix}-{E\|S}-{year}-{sequence:04d}"` (con más de 9999 crece a 5 dígitos). `UNIQUE (project, filing_number)`. **No se modifica nunca.** |
| `type` | FK `CommunicationType` | PROTECT. |
| `subject` | char 300 | |
| `summary` | text, opcional | |
| `document_date` | date | Fecha del documento. |
| `received_on` | date | Para una entrante, cuándo se recibió. Para una saliente, cuándo se envió. Desde aquí corre el plazo. Se valida que no sea futura. |
| `sender_entity`, `sender_contact` | FK, nulos | En una **entrante**, el remitente es externo (entidad y, si se conoce, contacto). En una **saliente**, el remitente es la propia organización y estos campos quedan nulos. |
| `recipient_entities`, `recipient_contacts` | tablas intermedias | Con `role` `to` o `cc`. En una saliente, el destinatario principal es obligatorio. |
| `external_reference` | char 80, opcional | El radicado de la otra parte, por ejemplo "Oficio INT-2026-114". |
| `message_id` | char 998, opcional | `Message-ID` del correo (sección 3), con índice. Sirve para deduplicar en C2. |
| `source_url` | URL, opcional | Enlace al mensaje en el webmail. Solo `https`. |
| `requires_response` | bool | |
| `response_due_on` | date, nula | Obligatoria si `requires_response`. `CHECK` de coherencia entre ambos campos. |
| `closed_without_response_at`, `_by`, `_reason` | | Cierre manual. El motivo tiene mínimo 10 caracteres. |
| `voided_at`, `_by`, `_reason` | | Anulación. El radicado queda ocupado. Una anulada no cuenta en el tablero ni puede responder ni ser respondida. |
| `registered_by`, `registered_at`, `updated_by`, `updated_at` | | |

**`CommunicationResponse`** registra que una comunicación responde a otra.

- Campos: `request` (FK a la comunicación que pedía respuesta) y `response` (FK a la comunicación que responde).
- `UNIQUE (request, response)` y `CHECK request <> response`.
- Ambas deben ser del **mismo proyecto** y de **sentidos opuestos**: una saliente responde a una entrante y viceversa.
- La `request` debe tener `requires_response`. Una respuesta puede contestar varias solicitudes.

**`CommunicationFile`** es un soporte de la comunicación.

- Campos:
  - `communication`;
  - `blob` (FK `Blob`, el almacenamiento direccionado por contenido de siempre);
  - `role`: `original` o `attachment`;
  - `file_name`, `content_type` y `size`.
- Solo puede haber un `original` por comunicación (índice único parcial).
- Un soporte no se borra ni se reemplaza. Un soporte equivocado se corrige anulando la comunicación y registrándola de nuevo, igual que un radicado en papel.
- Hay una excepción: mientras la comunicación no tenga original, se puede subir uno. Esto cubre la saliente que se radica antes de enviarse.

### 1.4 Estado derivado (no se guarda)

| Estado | Condición |
|---|---|
| `void` — Anulada | `voided_at` no nulo. |
| `no_response_needed` — Informativa | `requires_response = false`. |
| `answered_on_time` — Respondida a tiempo | Tiene respuestas no anuladas y la primera tiene `received_on ≤ response_due_on`. |
| `answered_late` — Respondida tarde | Tiene respuestas, pero la primera llegó después de `response_due_on`. |
| `closed` — Cerrada sin respuesta | Tiene `closed_without_response_at`. |
| `overdue` — Vencida | Ninguno de los anteriores y hoy > `response_due_on`. |
| `pending` — Pendiente | Lo demás. |

"Hoy" es la fecha local de la organización (`America/Bogota`, la misma que usa el resto de SUNO).

Cuando llega una respuesta a una comunicación que estaba cerrada a mano, el cierre manual se conserva en el historial, pero el estado pasa a respondida.

- La fecha de la respuesta es el `received_on` de la comunicación que responde.
- El **sentido de la obligación** se deriva así: una entrante con respuesta requerida es algo que **debemos**; una saliente es algo que **nos deben**.

## 2. Plazos

### 2.1 Festivos de Colombia

Módulo nuevo `suno/correspondence/holidays.py`, puro y sin dependencias. `colombian_holidays(year)` devuelve los 18 festivos de la Ley 51 de 1983:

1. **Fijos:**
   - 1 de enero;
   - 1 de mayo;
   - 20 de julio;
   - 7 de agosto;
   - 8 de diciembre;
   - 25 de diciembre.
2. **Trasladables al lunes siguiente** (Ley Emiliani):
   - 6 de enero;
   - 19 de marzo;
   - 29 de junio;
   - 15 de agosto;
   - 12 de octubre;
   - 1 de noviembre;
   - 11 de noviembre.
3. **Pascua** (algoritmo anónimo gregoriano):
   - Jueves y Viernes Santo;
   - Ascensión (+43 días), trasladada a lunes;
   - Corpus Christi (+64);
   - Sagrado Corazón (+71).

Las pruebas comparan contra los calendarios oficiales de 2025, 2026 y 2027.

### 2.2 Fecha límite

`due_date(start, days, kind)` calcula la fecha límite:

- **Hábiles:** suma `days` días hábiles (lunes a viernes menos festivos), contando desde el día siguiente a `start`. Reusa `projects.workdays.WorkCalendar`, alimentado con los festivos como excepciones no laborables de los años del rango.
- **Calendario:** `start + days`. Si esa fecha cae en un día no hábil, el plazo se corre al siguiente día hábil (art. 62 de la Ley 4 de 1913).

### 2.3 Qué plazo aplica

`resolve_term(project, type, direction, entity)` devuelve `requires_response`, `days`, `kind` y el **origen** del plazo, que el formulario muestra (por ejemplo "5 días calendario — plazo de la entidad Interventoría XYZ"). Se resuelve en dos pasos:

1. **¿Requiere respuesta?** Lo dice el plazo de la obra para ese tipo, si existe. Si no, lo dice el tipo. Si no requiere respuesta, no hay plazo.
2. **¿Cuántos días?** Gana el primero que exista:
   1. El plazo de la **entidad** de la contraparte según el sentido. En una entrante, la entidad es el remitente y aplica su plazo `inbound`. En una saliente, la entidad es la del destinatario principal y aplica su plazo `outbound`.
   2. El plazo de la **obra** para el tipo.
   3. El plazo del **tipo** en la organización.

   Si el tipo requiere respuesta pero ningún nivel trae días, la fecha límite queda vacía y el usuario debe escribirla.

Al registrar una comunicación:

- se proponen `requires_response` y `response_due_on = due_date(received_on, days, kind)` con el plazo resuelto;
- el usuario puede cambiar ambos;
- si cambia `received_on`, el tipo o la entidad y no había editado la fecha límite a mano, la fecha se recalcula en el formulario.

**Los cambios de plazo no tocan lo ya radicado.** Las fechas límite quedan guardadas en cada comunicación, así que cambiar un plazo solo afecta lo que se registre después.

## 3. Carga desde `.eml`

`suno/correspondence/eml.py` usa `email` de la biblioteca estándar con `policy.default`.

1. **Límites:**
   - el `.eml`: 25 MB;
   - cada adjunto: 25 MB;
   - máximo 50 adjuntos.
   - Se rechaza si no parsea como mensaje con `From` y `Date`.
2. **Campos extraídos:**
   - `From`;
   - `To` y `Cc`;
   - `Subject`;
   - `Date`, convertida a la fecha local;
   - `Message-ID`, que se guarda en `Communication.message_id` (char 998, opcional, con índice) para la deduplicación de C2;
   - el cuerpo en **texto plano**. Si solo hay HTML, se pasa a texto quitando las etiquetas: **nunca** se renderiza el HTML del correo.
   - El cuerpo va a `summary` cuando el usuario no escribió un resumen; se trunca a 5000 caracteres.
3. **Adjuntos:** cada parte con `Content-Disposition: attachment` (o con nombre de archivo) se guarda como `CommunicationFile(role=attachment)`. El `.eml` entero se guarda como `original`.
4. **Sugerencias del directorio:**
   - **Remitente:** el correo exacto de un contacto activo da contacto y entidad. Si no hay contacto, el dominio de una entidad activa da la entidad.
   - **Destinatarios:** se aplica la misma regla.
   - **Sentido:** si el remitente es de una entidad del directorio, la comunicación es entrante. Si no, se pregunta.
   - Todo es una sugerencia en el formulario: el usuario confirma antes de radicar.
5. **`.msg` y PDF:** se guardan como `original` sin extraer datos, y el usuario llena el formulario.

El flujo en la web tiene dos pasos:

1. **Subir:** se analiza el archivo y se muestra el formulario prellenado. El archivo queda en el almacenamiento con su huella, sin comunicación.
2. **Radicar:** se crea la comunicación y se liga el archivo.

Un archivo subido que nunca se radica lo recoge el GC de blobs huérfanos que ya existe (ADR-007), si aplica a esta tabla; si no, se agrega.

## 4. Permisos

Se agrega la sección nueva `CORRESPONDENCE` ("Correspondencia") a la matriz fija de `core/access.py`:

| Rol | Comunicaciones | Directorio y tipos |
|---|---|---|
| Gestor | crear, leer, editar, anular, cerrar sin respuesta, ligar respuestas, exportar; editar los plazos de la obra | crear, leer, editar, desactivar; editar los plazos de tipo y de entidad |
| Colaborador | crear, leer, editar, ligar respuestas | leer; crear entidades y contactos (no tipos) |
| Consulta | leer, exportar | leer |

- **Alcance:** las comunicaciones siguen el alcance por proyecto de la concesión (`SectionProjectScope`). El directorio y los tipos son de la organización: cualquiera con la sección los ve.
- **Edición:** se pueden editar el asunto, el resumen, el tipo, las fechas, las partes, la referencia externa, el enlace y la respuesta requerida con su fecha límite. Nunca se editan el radicado, el sentido ni el proyecto.
- **Auditoría:** toda escritura pasa por `audit.record` dentro de `transaction.atomic`. El orden de bloqueo es proyecto → contador → comunicación.

## 5. Web

Las páginas son nuevas, en el estilo de Control, Cierre y Flujo de caja, y deben verse bien a 1440 px y a 390 px.

1. **Correspondencia del proyecto** (pestaña de la obra):
   - **Tablero arriba**, con cuatro tarjetas:
     - Debemos responder: pendientes / vencidas;
     - Nos deben: pendientes / vencidas;
     - Vencen en 7 días;
     - % respondidas a tiempo en los últimos 90 días.
   - **Registro abajo:**
     - tabla con radicado, fecha, sentido, tipo, asunto, entidad, estado y fecha límite;
     - filtros por sentido, tipo, estado, entidad y rango de fechas;
     - búsqueda por radicado, asunto o referencia externa;
     - paginación;
     - exportación a Excel.
2. **Nueva comunicación:** subir el archivo o empezar en blanco, formulario y botón "Radicar". El radicado asignado se muestra al terminar.
3. **Detalle:**
   - datos de la comunicación y su estado;
   - soportes descargables por URL prefirmada y enlace al webmail;
   - "Responde a" y "Respondida por", con enlaces;
   - acciones: ligar respuesta, cerrar sin respuesta, anular y subir el original si falta;
   - historial de auditoría de la comunicación.
4. **Directorio** (organización): entidades con sus contactos, y por entidad, sus comunicaciones en todos los proyectos visibles con el estado de sus pendientes.
5. **Tipos de comunicación** (organización): lista editable, con su plazo y si cuenta en días hábiles o calendario.
6. **Plazos de la obra** (dentro de la pestaña de correspondencia):
   - una tabla con cada tipo activo, el plazo de la organización y el de la obra (vacío si no se personaliza), con edición en línea;
   - el botón "Usar el de la organización" quita el plazo personalizado.
7. **Plazos de entidad:** en el formulario de la entidad del directorio, dos campos opcionales: "Plazo para responderle" y "Plazo en que nos responde", cada uno con días y la opción hábiles o calendario.

## 6. Indicadores

| Indicador | Cálculo |
|---|---|
| Pendientes y vencidas, por sentido de la obligación | Conteo de estados `pending` y `overdue`. |
| Vencen en 7 días | `pending` con `response_due_on` ≤ hoy + 7 días calendario. |
| % respondidas a tiempo (90 días) | `answered_on_time / (answered_on_time + answered_late + overdue)` entre las solicitudes cuya fecha límite cayó en los últimos 90 días. Muestra "—" si no hay ninguna. |
| Días promedio de respuesta | Días hábiles de `received_on` de la solicitud a `received_on` de la primera respuesta, por sentido. En el directorio se muestra también por entidad. |

## 7. Pruebas

- **Festivos:** 2025, 2026 y 2027 contra el calendario oficial. Casos de `due_date` que cruzan Semana Santa y fines de semana, en días hábiles y en días calendario (incluido un vencimiento que cae en festivo y se corre).
- **Plazos:**
  - `resolve_term` con cada nivel y su precedencia: la entidad gana sobre la obra y la obra sobre el tipo;
  - en una entrante aplica el plazo `inbound` y en una saliente el `outbound` del destinatario principal;
  - la obra que desactiva "requiere respuesta";
  - el caso de requiere respuesta sin días;
  - cambiar un plazo no toca las fechas ya guardadas;
  - el origen del plazo se muestra en el formulario.
- **Radicado:**
  - consecutivo por sentido y año;
  - reinicio al cambiar de año;
  - concurrencia (dos registros simultáneos no repiten);
  - el radicado no cambia al editar;
  - un prefijo fijo no se puede cambiar si hay comunicaciones.
- **Estados:** cada estado y sus transiciones, incluidas la respuesta tardía, la anulación de la respuesta (la solicitud vuelve a pendiente o vencida) y el cierre manual seguido de una respuesta.
- **Respuestas:** se rechazan otro proyecto, el mismo sentido, la solicitud sin respuesta requerida, una anulada y la respuesta a sí misma.
- **`.eml`:**
  - correo con texto y adjuntos;
  - correo solo HTML (no se conserva ninguna etiqueta);
  - cabeceras codificadas (RFC 2047);
  - límites excedidos;
  - archivo que no es un correo;
  - sugerencia por correo exacto y por dominio.
- **Permisos:** la matriz por rol, el alcance por proyecto (`404` para un proyecto no visible) y la auditoría.
- **Web:** humo de cada página, filtros, exportación y revisión visual a 1440 y 390 px.

## 8. Documentación

- **ADR-0044:** registro de correspondencia, radicado y estado derivado. También el plan del módulo C1–C4, con la decisión sobre los proveedores (IMAP para Hostinger y Gmail; Graph para Microsoft; Gmail por API no se usa por la auditoría CASA).
- **`docs/arquitectura`:** componentes y modelo de datos.
- **Issues de limitaciones conocidas:**
  - no hay avisos por correo hasta C4;
  - los `.msg` no se analizan;
  - un festivo nuevo creado por ley requiere un cambio de código;
  - no hay vista de la organización con todas las comunicaciones, solo el directorio.
- **Progreso:** entrada en `plans/suno-progreso.md`.

## Fuera de alcance

- Ingesta automática, credenciales y reglas de clasificación: C2 y C3.
- Entregables y avisos: C4.
- Enviar correos desde SUNO.
- Firmar documentos.
- La app móvil.

## Fuentes

- Procore: [Correspondence](https://www.procore.com/blog/elevate-critical-communications-with-the-procore-correspondence-tool) y [responder un ítem](https://v2.support.procore.com/en-ca/product-manuals/correspondence-project/tutorials/respond-to-a-correspondence-item).
- Aconex: [crear correo](https://help.aconex.com/mail/create-mail/), [reglas por tipo](https://help.aconex.com/project-admins/configuring-mail-type-rules/), [registrar correo externo](https://help.aconex.com/mail/register-incoming-mail-received-from-outside-aconex/) y [documentos, transmittals y correo](https://help.aconex.com/mail/what-is-the-difference-between-a-document,-a-transmittal,-and-a-/).
- Newforma: [Project Email](https://projectcenter.help.newforma.com/overviews/project_email/).
- Google: [verificación de alcances restringidos](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification) y [transición a OAuth](https://knowledge.workspace.google.com/admin/sync/transition-from-less-secure-apps-to-oauth?authuser=0).
- Microsoft: [notificaciones de Outlook en Graph](https://learn.microsoft.com/graph/outlook-change-notifications-overview) y [fin de la autenticación básica](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online).
- Hostinger: [configuración IMAP](https://www.hostinger.com/support/1575756-how-to-get-email-account-configuration-details-for-hostinger-email/).
- Entregables: [Procore Submittals](https://support.procore.com/products/online/user-guide/project-level/submittals/best-practices-submittals/best-practices-submittal-project-configurations) y [CMAA, registro de submittals](https://www.cmaanet.org/sites/default/files/resource/Submittal%20Register.pdf).
- Radicación en Colombia: [ANI, boletín 18](https://www.ani.gov.co/sites/default/files/tema-interes-ci//boletin_no._18.pdf) y [IDU, PR-DO-01](https://www.idu.gov.co/Archivos_Portal/Micrositios/Mapa_procesos/doc/3H_Gestion_Documental/03_Procedimientos/2022/02-11-22/PR-DO-01_GESTION_Y_TRAMITE_DE_COMUNICACIONES_OFICIALES_RECI_9.pdf).

## Decisiones del plan

Las decisiones ⚑ del plan (`plans/2026-12-09-correspondencia-c1-registro-plan.md`), aprobadas por el usuario tal como las recomendaba el plan e implementadas así:

- **D1 — Código:** modelos en `core/models/correspondence.py`; paquete `server/suno/correspondence/` sin `apps.py`; plantillas en `core/templates/suno/correspondence/`; estilos `co-*` en `projects.css`; la siembra de tipos en `core/organization_services.py`.
- **D2 — Capacidades:** Gestor `create, read, update, delete, review, assign, reverse, export, schedule`; Colaborador `create, read, update, assign`; Consulta `read, export`.
- **D3 — Quién la recibe:** Propietario y Administración, Gestor con alcance de organización (`LEGACY_GRANTS` y migración idempotente); los demás, por "Usuarios y accesos".
- **D4 — Alcance del directorio y los tipos:** leer y crear entidades y contactos con cualquier alcance (el Colaborador sin plazos); gestionar con `update` + `delete` de toda la organización.
- **D5 — Prefijo:** vacío = el `code` normalizado (o `PRY`), guardado en el primer radicado; editable solo sin comunicaciones; `^[A-Z0-9][A-Z0-9-]{0,19}$`.
- **D6 — Año del radicado:** el de la fecha local de radicación.
- **D7 — Partes:** entrante con entidad remitente obligatoria; saliente sin remitente y con destinatario principal (`is_primary`, solo `to`); un contacto destinatario agrega su entidad.
- **D8 — Carga en dos pasos:** análisis al subir, `put_blob` sin fila `Blob`, token firmado de 1 h con `nonce` de un solo uso (`CommunicationFormToken`), `head` antes de la transacción, GC existente para lo abandonado; `BlobStore` sin cambios.
- **D9 — MIME y descarga:** `Blob.mime` de la lista blanca si los bytes casan, si no `application/octet-stream`; descarga `attachment` con nombre generado.
- **D10 — Originales:** `.eml`, `.msg` (firma OLE) y PDF; lo demás se rechaza.
- **D11 — Recalcular sin JavaScript:** propuestas ocultas, botón "Recalcular plazo" y aviso al radicar si la propuesta cambió un campo no editado.
- **D12 — `Message-ID` repetido:** aviso no bloqueante.
- **D13 — Ligar y desligar:** "Responde a" al radicar, "Ligar respuesta" en el detalle; el Gestor quita un vínculo con auditoría.
- **D14 — Reglas de las acciones:** cerrar solo pendientes o vencidas; motivos de 10 caracteres; una anulada no cambia; original tardío solo si falta.
- **D15 — Siembra:** `seed_communication_types` idempotente, por señal `post_save` y por la migración.
- **D16 — Escrituras del directorio:** bloqueo de la organización y luego de la fila; dominios validados, sin dominios públicos.
- **D17 — Indicadores:** % a tiempo en `[hoy − 90, hoy]` con "—" sin datos; promedio de días hábiles de todas las respondidas.
- **D18 — Comunicaciones de una entidad:** las de las obras que el usuario ve y su alcance cubre; las 200 más recientes.
- **D19 — URLs y navegación:** `plataforma/proyectos/<id>/correspondencia/` y `plataforma/correspondencia/`; pestaña antes de "Importar XML"; enlace con icono `mail` en la barra lateral.
- **D20 — Excel:** registro filtrado, máximo 10 000 filas, auditoría `communication.exported`.
- **D21 — Registro:** 50 filas por página, más recientes primero, filtros en la URL.
- **D22 — Original tardío:** mismos tres tipos; un `.eml` tardío guarda sus anexos y no cambia los datos.
- **D23 — Festivos que coinciden:** una fecha con los nombres unidos por "; ".
- **D24 — Orden de bloqueos:** proyecto → `nonce` → contador → comunicaciones citadas; directorio y tipos: organización → fila.
- **D25 — Datos de demo:** comando `seed_correspondence_demo --org-name …`.
- **D26 — Documentación del modelo:** `docs/arquitectura/modelo-datos-correspondencia.md`.
- **D27 — Admin:** solo lectura para entidades, tipos y comunicaciones.
