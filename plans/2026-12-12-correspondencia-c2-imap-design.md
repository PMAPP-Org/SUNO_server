# Correspondencia, pieza C2: ingesta automática por IMAP

Fecha: 2026-12-12. Repo: `SUNO_server` (una PR, web). La app no cambia.

Antecedentes:

- **C1** (v0.24.0, PR #166, ADR-0044): registro de comunicaciones por obra con radicado, directorio, tipos, plazos, control de respuestas y tablero. La carga es manual o desde `.eml`, en dos pasos. `Communication.message_id` ya se guarda e indexa por organización.
- El plan del módulo está en `plans/2026-12-09-correspondencia-c1-registro-design.md`, sección "Piezas del módulo": C1 → **C2** → C3 (Microsoft 365 por Graph) → C4 (entregables y avisos).

## Contexto

El usuario quiere vincular las cuentas de correo de la empresa para que la correspondencia entre sola. Los proveedores que usa son Hostinger, Gmail personal, Google Workspace y Outlook / Microsoft 365.

- Los tres primeros admiten **IMAP** con contraseña:
  - **Hostinger**, con la contraseña del buzón;
  - **Gmail** y **Workspace**, con una contraseña de aplicación, si el administrador de Workspace no las bloqueó.
- **Microsoft** eliminó la autenticación con contraseña en IMAP, así que queda para C3.
- **Gmail por API** no se usa, porque sus permisos de lectura exigen una auditoría CASA anual.

## Decisiones tomadas

Aprobadas por el usuario el 2026-12-12.

| # | Tema | Decisión |
|---|---|---|
| 1 | Radicación | Lo que se clasifica **por hilo** se radica solo **si el remitente está verificado** (es un contacto o un dominio de la entidad contraparte del hilo; en Enviados, algún destinatario); si no, va a la bandeja con la propuesta del hilo (revisión de C2, ver el anexo). Cada **regla** dice si radica sola o manda el correo a la bandeja. Lo que no coincide va a "Por clasificar". |
| 2 | Filtro | **Por cuenta:** en modo *dedicado* entra todo; en modo *personal* solo entran hilos, remitentes del directorio y correos que cumplen una regla. Lo demás no se descarga. |
| 3 | Enviados | Se leen como **salientes**, con las mismas reglas aplicadas a los destinatarios. Una respuesta a una entrante radicada la cierra. Si el asunto trae un radicado saliente reservado sin original, el correo se vuelve su original. |
| 4 | Cuenta | Pertenece a la **organización** y puede tener una **obra por defecto** opcional. |

## 1. Modelo de datos

Migración `core` 0036. Todas las tablas heredan de `OrgScopedModel`.

### 1.1 `MailAccount` — "Cuenta de correo"

| Campo | Tipo | Nota |
|---|---|---|
| `address` | `EmailField` | En minúscula. Único por organización. |
| `provider` | `hostinger`, `gmail`, `workspace` u `other` | Precarga el servidor y el puerto en el formulario y define la ayuda que se muestra. |
| `host` | char 253 | |
| `port` | small int | Valor por defecto: 993. |
| `security` | `ssl` o `starttls` | `ssl` es TLS implícito. `starttls` es el puerto 143 con STARTTLS obligatorio. No hay modo en claro. |
| `username` | char 254 | |
| `secret` | `BinaryField` | La contraseña cifrada (sección 4). Nunca se serializa. |
| `mode` | `dedicated` o `personal` | Decisión 2. |
| `default_project` | FK `Project`, nulo | PROTECT. |
| `since` | date | Fecha desde la que se lee. Por defecto, hoy menos 30 días. No puede ser anterior a hoy menos 365 días. |
| `status` | `active`, `error`, `paused` o `disabled` | |
| `last_error`, `last_error_at`, `error_since` | | Último error visible. `error_since` marca el inicio de la racha de fallos. |
| `last_sync_at` | datetime, nulo | |
| auditoría de autor | | |

### 1.2 `MailFolderCursor` — punto de lectura por carpeta

| Campo | Tipo | Nota |
|---|---|---|
| `account` | FK | CASCADE. |
| `role` | `inbox` o `sent` | `UNIQUE (account, role)`. |
| `name` | char 300 | Nombre real de la carpeta en el servidor, por ejemplo `[Gmail]/Enviados`. |
| `uidvalidity` | bigint, nulo | |
| `last_uid` | bigint | Valor inicial: 0. |

### 1.3 `MailMessage` — correo recibido por la ingesta

| Campo | Tipo | Nota |
|---|---|---|
| `account` | FK | PROTECT. |
| `folder_role` | `inbox` o `sent` | |
| `uid`, `uidvalidity` | bigint | `UNIQUE (account, folder_role, uidvalidity, uid)`. |
| `message_id` | char 998 | Puede estar vacío. Índice por organización. |
| `sha256` | char 64 | Huella del `.eml`. `UNIQUE (account, sha256)`. |
| `blob` | FK `Blob`, nulo | El `.eml` completo. Se registra al llegar, así que el GC no lo borra. |
| `from_address`, `to_addresses`, `cc_addresses`, `subject`, `sent_at` | | Cabeceras ya analizadas, para la bandeja. |
| `outcome` | `filed`, `inbox`, `discarded` o `too_large` | |
| `reason` | `thread`, `reserved_number`, `rule`, `default_project` o `none` | Por qué terminó así. |
| `rule` | FK `MailRule`, nulo | La regla que coincidió. |
| `proposed_project`, `proposed_type`, `proposed_entity` | FK nulos | La propuesta para la bandeja. |
| `communication` | FK `Communication`, nulo | La comunicación radicada, cuando la hay. |
| `discarded_by`, `discarded_at`, `discard_reason` | | Descarte manual. El motivo tiene mínimo 5 caracteres. |
| `received_at` | datetime | Cuando SUNO lo leyó. |

Lo que se ignora en modo personal **no** crea fila: no se descarga.

`MailMessage` no se borra. El descarte se guarda con quién, cuándo y por qué.

Al radicar un correo desde la bandeja, el `.eml` y sus anexos pasan a `CommunicationFile` reutilizando el mismo `Blob`, sin subirlos de nuevo.

### 1.4 `MailRule` — "Regla de clasificación"

| Campo | Tipo | Nota |
|---|---|---|
| `name` | char 120 | |
| `priority` | small int | Gana el número menor. `UNIQUE (org, priority)`. Se reordena desde la web. |
| `is_active` | bool | |
| `account` | FK nulo | Si está vacío, aplica a todas las cuentas. |
| `folder` | `inbox`, `sent` o `any` | |
| `party_email` | email, opcional | Correo exacto. En `inbox` se compara con el remitente; en `sent`, con cualquier destinatario. |
| `party_domain` | char 253, opcional | Dominio, comparado contra las mismas partes. |
| `party_entity` | FK `CorrespondenceEntity`, nulo | Coincide si el correo de la parte es de un contacto de la entidad o de uno de sus dominios. |
| `subject_terms` | `ArrayField(char 120)` | El asunto debe contener **alguno** de los términos. Sin distinguir mayúsculas ni tildes. Vacío no filtra. |
| `project` | FK `Project` | Destino. |
| `type` | FK `CommunicationType` | Destino. |
| `requires_response` | bool nulo | Nulo usa el plazo que aplique según C1. |
| `action` | `file` o `inbox` | `file` radica solo; `inbox` manda a la bandeja con esta propuesta. |

Una regla necesita al menos una condición: parte (`party_*`) o `subject_terms`. Las condiciones que se llenan se combinan con **Y**.

## 2. Sincronización

Hay un periódico nuevo `correspondence.sync_mail` en `jobs/periodic.py`. Su intervalo es `JOB_MAIL_SYNC_INTERVAL_SECONDS`, 300 por defecto. Cada vez que corre recorre las cuentas en estado `active` o `error`, una por una, con un bloqueo por cuenta para que dos workers no lean la misma.

Para cada cuenta:

1. **Conectar.** El cliente es `imaplib` de la biblioteca estándar:
   - TLS con verificación de certificado y del nombre del servidor;
   - 30 s de espera por operación;
   - **antes de conectar** se valida el destino (sección 4.2).
2. **Encontrar las carpetas.**
   - Recibidos es `INBOX`.
   - Enviados se busca por la marca `\Sent` de `LIST` (RFC 6154). Si el servidor no la da, se usa el nombre que el gestor elige en la cuenta.
   - Se guarda el nombre real en el cursor.
3. **Leer lo nuevo por carpeta.**
   - Se hace `SELECT` en modo `EXAMINE` (solo lectura).
   - Si cambió `UIDVALIDITY`, se reinicia `last_uid` y se vuelve a leer desde `since`. La deduplicación de los pasos 4 y 5 evita repetir.
   - Se buscan los `UID SEARCH UID last_uid+1:* SINCE <since>`.
   - Se leen como máximo **200 mensajes por carpeta** en cada corrida; el resto queda para la siguiente.
4. **Por mensaje:**
   - Se leen primero `RFC822.SIZE` y las cabeceras con `BODY.PEEK[HEADER]`.
   - En modo personal se decide **con las cabeceras** si el mensaje entra (sección 3, filtro). Si no entra, se avanza el cursor y no se descarga el cuerpo.
   - Si supera 25 MB, se crea `MailMessage(outcome=too_large)` solo con las cabeceras.
   - En otro caso se descarga con `BODY.PEEK[]` (no marca como leído), se analiza con `correspondence/eml.py` de C1 (mismos límites) y se guarda el blob.
5. **Deduplicar.** Si ya hay un `MailMessage` con la misma `(account, sha256)` o el mismo `message_id` en la organización, el mensaje se salta. También se salta si ya existe una `Communication` con ese `message_id`, por ejemplo una cargada a mano en C1.
6. **Clasificar y radicar** (sección 3), en una transacción por mensaje. El cursor de la carpeta avanza en la misma transacción.

Errores:

- **De conexión o de autenticación:**
  - pasan la cuenta a `error`, con `last_error` (texto corto y seguro, sin la contraseña) y `error_since`;
  - mientras dura la racha, cada corrida espera el doble que la anterior, hasta 1 hora como máximo;
  - si la racha llega a **24 h**, la cuenta pasa a `paused` y solo se reanuda a mano;
  - una corrida buena vuelve a `active` y limpia el error.
- **Un mensaje que no se puede analizar:** queda en la bandeja como `inbox`, con la razón "no se pudo leer". No detiene la cuenta.

## 3. Clasificación

`correspondence/classify.py` es una función pura: recibe las cabeceras ya analizadas, la cuenta, la carpeta y un índice en memoria de reglas, directorio y radicados, y devuelve un resultado. Se evalúa en este orden y gana el primero que aplica:

1. **Hilo.** Se buscan, en la organización y entre las comunicaciones no anuladas:
   - el `In-Reply-To` y cada valor de `References`, contra `Communication.message_id`;
   - un radicado (`[A-Z0-9-]+-[ES]-\d{4}-\d{4,}`) en el asunto, contra `filing_number`.

   Si se encuentra una comunicación que **requiere respuesta** y es de **sentido opuesto** al del correo, el correo se radica en su obra como respuesta ligada (`CommunicationResponse`), con el mismo tipo y la entidad de la contraparte. Si la comunicación no requiere respuesta o es del mismo sentido, el correo se radica en esa obra sin ligar, como seguimiento del hilo.

   **Solo con el remitente verificado** (revisión de C2): el remitente (en `sent`, algún destinatario) debe ser un contacto de la entidad contraparte del hilo o pertenecer a uno de sus dominios. Si no lo es, el correo va a la bandeja con la propuesta del hilo (obra, tipo, entidad y "responde a"); al radicarlo desde allí, el formulario llega con "Responde a" lleno y la respuesta queda ligada.
2. **Radicado reservado** (solo en `sent`). El asunto trae el radicado de una saliente **sin original** de la misma organización. El correo pasa a ser su `original` (con sus anexos) y no se crea otra comunicación. Se evalúa **antes** del paso 1 (⚑D15, ampliado en la revisión de C2).
3. **Reglas** activas, por prioridad. Si coincide una:
   - con `action = file`, se radica en su obra con su tipo;
   - con `action = inbox`, va a la bandeja con esa propuesta.
4. **Obra por defecto** de la cuenta: va a la bandeja con esa obra propuesta.
5. **Ninguna:**
   - en modo `dedicated`, va a la bandeja sin propuesta;
   - en modo `personal`, se ignora. Esto se decide antes de descargar el cuerpo: si el remitente (o un destinatario, en `sent`) no es del directorio y no hay hilo ni regla, el correo no entra.

**El sentido** sale de la carpeta: `inbox` da una comunicación `IN`, y `sent` da una `OUT`.

**Las partes** salen de las sugerencias del directorio de C1, por correo exacto y por dominio. Si una regla trae entidad y no se identifica el contacto, se usa esa entidad.

**Al radicar automáticamente** se usa el servicio de radicación de C1, con estos datos:

- **Fechas:** `received_on` y `document_date` son la fecha local de `Date`, o de la llegada si `Date` no es válida.
- **Plazo:** con el `resolve_term` de C1.
- **Respuesta requerida:** la de la regla, si la trae.
- **Autor:** queda como autor el usuario del sistema "Ingesta de correo" de la organización.
- **Auditoría:** el evento lleva `source = mail`, `mail_message`, `reason` y `rule`.

Si la radicación falla por una validación (por ejemplo, falta el remitente de una entrante, o una regla apunta a un tipo inactivo), el correo va a la bandeja con el motivo y no se pierde.

## 4. Seguridad

### 4.1 Credenciales

- Se cifran con `cryptography.fernet.MultiFernet` y la llave del entorno `SUNO_MAIL_SECRET_KEYS`: lista separada por comas, la primera cifra y todas descifran. Así se puede rotar.
- La llave es distinta de `SECRET_KEY`. Si falta, la sección de cuentas muestra "Ingesta no configurada" y el periódico no hace nada.
- Se agrega la llave a `infra/.env.example` y a `check_envvars.sh`.
- El servicio expone `set_secret` y `get_secret`. La contraseña no se devuelve en ninguna vista, formulario, log, auditoría, admin ni exportación. Los errores de IMAP se resumen antes de guardarse, sin la respuesta cruda del servidor.

### 4.2 Destino de la conexión (SSRF)

`host` lo escribe un usuario, así que antes de conectar (al probar y en cada corrida):

- se resuelve el nombre y se **rechaza** si alguna dirección es privada, de loopback, link-local, multicast, reservada o no enrutable (`ipaddress`, IPv4 e IPv6);
- se conecta a la **IP ya validada**, con SNI y verificación del nombre original, para evitar el DNS rebinding;
- solo se aceptan los puertos 993 y 143.

Se puede agregar una lista de servidores permitidos con `SUNO_MAIL_HOST_ALLOWLIST`. Si está vacía, se acepta cualquier servidor público.

### 4.3 Contenido

- El correo se analiza con el lector de C1: nunca se renderiza su HTML, se aplican sus límites y los anexos quedan como archivos para descargar.
- En la bandeja solo se muestran las cabeceras ya analizadas y el resumen en texto plano.

## 5. Permisos

Se usa la sección `CORRESPONDENCE` de C1.

| Acción | Quién |
|---|---|
| Cuentas: crear, editar, probar, pausar, reanudar, desactivar; cambiar la contraseña | Gestor con alcance de organización. |
| Reglas: crear, editar, reordenar, desactivar | Gestor con alcance de organización. |
| Ver la bandeja | Un correo con obra propuesta lo ve quien tiene la sección en esa obra. Uno sin obra, solo quien tiene alcance de organización. |
| Radicar desde la bandeja | Quien puede radicar en la obra elegida (Colaborador o Gestor). |
| Descartar | Gestor en la obra propuesta, o con alcance de organización si no hay obra. |

Toda escritura pasa por `audit.record` dentro de `transaction.atomic`. El orden de bloqueo es cuenta → (proyecto → contador → comunicación, como en C1).

## 6. Web

1. **Cuentas de correo** (organización):
   - **Lista:** cuenta, proveedor, modo, obra por defecto, estado, última lectura, último error y contadores de los últimos 7 días (radicados, en bandeja, descartados).
   - **Formulario:**
     - proveedor, que precarga el servidor y el puerto;
     - ayuda por proveedor, por ejemplo "Gmail: activa la verificación en 2 pasos y crea una contraseña de aplicación";
     - correo, usuario y contraseña;
     - modo, obra por defecto, "desde" y carpeta de enviados si no se detecta.
   - **"Probar conexión":** muestra las carpetas encontradas o el error.
   - **Acciones:** pausar, reanudar, desactivar y "Sincronizar ahora", que encola una corrida de esa cuenta.
2. **Reglas** (organización):
   - lista ordenada con flechas para subir y bajar;
   - formulario con condiciones y acciones;
   - "Probar regla" contra los últimos 50 correos de la bandeja, que muestra cuáles coincidirían.
3. **Por clasificar** (organización, con filtro por obra; y en la pestaña de cada obra, con los que la proponen):
   - **Tabla:** fecha, cuenta, carpeta, remitente o destinatarios, asunto, propuesta y razón.
   - **Acciones:**
     - **Radicar:** abre el formulario de C1 prellenado y el `.eml` ya ligado;
     - **Descartar:** pide un motivo;
     - **Crear regla a partir de este correo:** prellena la parte y los términos del asunto.
4. **Tablero de la obra:** suma la tarjeta "Por clasificar (N)" cuando hay correos que proponen esa obra.
5. **Detalle de una comunicación de C1:** muestra "Llegó por correo: cuenta, carpeta, regla o hilo".

## 7. Pruebas

- **Clasificación (pura):**
  - cada paso y su orden;
  - el hilo por `In-Reply-To`, por `References` y por radicado en el asunto;
  - un hilo del mismo sentido;
  - el radicado reservado;
  - reglas con cada condición y su combinación;
  - términos sin tildes ni mayúsculas;
  - prioridad;
  - el filtro del modo personal con solo cabeceras;
  - la regla sin condiciones, que se rechaza.
- **Sincronización** contra un servidor IMAP falso en memoria (un `imaplib.IMAP4` simulado o un servidor de prueba en el mismo proceso, sin red):
  - avance del cursor;
  - cambio de `UIDVALIDITY`;
  - límite de 200 mensajes;
  - deduplicación por huella, por `Message-ID` y contra una comunicación manual de C1;
  - `PEEK`, sin marcar como leído;
  - correos demasiado grandes;
  - errores, espera creciente y pausa a las 24 h;
  - detección de la carpeta `\Sent`;
  - dos workers que no leen la misma cuenta.
- **Radicación automática:**
  - por hilo, con la respuesta ligada que cierra la pendiente;
  - por regla;
  - un fallo de validación que manda el correo a la bandeja;
  - la auditoría con `source = mail`;
  - el plazo según C1.
- **Seguridad:**
  - destinos privados, de loopback, IPv6 local y DNS que resuelve a una IP privada, todos rechazados;
  - solo los puertos permitidos;
  - TLS obligatorio;
  - la contraseña nunca aparece en respuestas, logs, auditoría ni admin;
  - rotación de llaves (cifrar con la nueva y descifrar con la vieja);
  - sin llave, no hay ingesta.
- **Permisos:**
  - la matriz;
  - la visibilidad de la bandeja por obra;
  - accesos cruzados entre organizaciones (IDOR) en cuentas, reglas y bandeja.
- **Web:** humo de cada página y revisión visual a 1440 y 390 px.

## 8. Documentación

- **ADR-0045:** ingesta por IMAP, cifrado de credenciales, defensa contra SSRF, orden de clasificación y decisión sobre los proveedores.
- **`docs/arquitectura`:**
  - el worker ahora hace conexiones salientes a servidores IMAP; hay que revisar que la red de producción lo permita;
  - el modelo de datos;
  - el flujo de ingesta.
- **`docs/operacion`:** cómo generar y rotar `SUNO_MAIL_SECRET_KEYS`, y qué hacer con una cuenta pausada.
- **`docs/seguridad`:** retención de `MailMessage` y de los `.eml` descartados.
- **Issues de limitaciones conocidas.**
- **Progreso:** entrada en `plans/suno-progreso.md`.
- **`docs/bugs/historial.md`:** pasar de "sin publicar" a v0.24.0 en las filas 55, 57 y 58.

## Fuera de alcance

- Microsoft 365 / Outlook (OAuth con Graph): C3.
- Avisos por correo: C4.
- Responder o enviar desde SUNO.
- Reglas con expresiones regulares.
- Leer carpetas distintas de Recibidos y Enviados.
- IMAP IDLE (notificación inmediata). La lectura es por intervalo.

## Anexo: decisiones del plan

Decisiones de implementación de `plans/2026-12-12-correspondencia-c2-imap-plan.md` (⚑D1–⚑D30), copiadas tal cual. La spec fija qué se hace; estas fijan cómo.

| # | Tema | Lo que hace el plan (práctica recomendada) | Por qué | Alternativa descartada |
|---|---|---|---|---|
| D1 | Dónde vive el código | Modelos en `core/models/mail.py` (no en `correspondence.py`, que ya tiene 490 líneas); módulos `mail_*.py`, `classify.py` e `imap.py` en `server/suno/correspondence/`; plantillas `suno/correspondence/mail_*.html`. **Sin CSS nuevo**: se reutilizan `pj-*`, `co-*` y `cl-*`, así que `projects.css` y su `?v=` no cambian. | Mismo paquete y mismas convenciones que C1; un archivo por responsabilidad. | Una app Django `mail` con sus migraciones. |
| D2 | Autor "Ingesta de correo" | Un `AppUser` por organización (`suno-ingesta-correo-<org>`), `is_active = False`, contraseña inutilizable y **sin membresía**: no puede entrar, no tiene roles y no aparece en "Usuarios y accesos". Lo crea la primera vez `scoping.mail_ingest_user(org_id)` (cuarta excepción documentada de `scoping.py`, sin tocar la lista de exenciones de `test_architecture.py`). Su `__str__` es "Ingesta de correo", así que sale como autor en el detalle y en el historial. | Los FK `registered_by`, `created_by` y el actor de `AuditEvent` son `PROTECT` a `AppUser`; el `SYSTEM_USER_ID` (UUID 0) no es una fila. Una cuenta de servicio sin credenciales es la práctica estándar (principio de mínimo privilegio, trazabilidad por actor). | `actor = NULL` en la auditoría y un usuario humano como autor. |
| D3 | Autorización de lo que radica la ingesta | `file_from_mail` y `attach_mail_original` (servicios nuevos) **no** piden política: corren con el contexto de la ingesta, sin roles. Lo autoriza la **configuración**: la cuenta y las reglas solo las crea el Gestor de toda la organización (`can_manage_mail_ingest`). Radicar desde la bandeja sí pasa por `register_communication` con la política de C1. | Una acción automática no tiene un usuario que pidió; ampliar `system_context` con roles saltaría `policies.py` en silencio (ADR-013). El patrón es "autorización delegada por configuración", auditada con `source = mail`. | Dar roles al usuario de servicio. |
| D4 | Una cuenta, un lector | **Arriendo** en la fila (`sync_lease_owner`, `sync_lease_until`, 15 min) tomado con un `UPDATE` condicionado y soltado al terminar; vence solo si el proceso muere. | La práctica es no tener una transacción abierta mientras se espera la red (IMAP puede tardar minutos): un `SELECT … FOR UPDATE` la necesitaría, y un `pg_advisory_lock` de sesión es invisible para el reaper y para las pruebas. Mismo patrón que el lease de la cola (ADR-0006). | `select_for_update(skip_locked=True)` durante toda la lectura. |
| D5 | Deduplicación sin carreras **(cambia la spec)** | `UNIQUE (org, message_id)` parcial (si no está vacío) en `MailMessage`, en lugar del índice simple de la spec; la inserción va en un punto de guardado y un choque es "repetido". La huella queda `UNIQUE (account, sha256)` **parcial** (un correo demasiado grande no tiene huella). Además se deduplica **antes de descargar** el cuerpo por `Message-ID` (contra `MailMessage` y contra `Communication`, también las de C1). | La idempotencia de una ingesta se garantiza en la BD, no con un `exists()` previo (TOCTOU): dos cuentas que reciben el mismo correo a la vez lo meterían dos veces. Deduplicar con las cabeceras ahorra la descarga. | Solo el índice y el `exists()`. |
| D6 | Orden de bloqueos | Ingesta: cursor de la carpeta (`select_for_update`) → proyecto → contador → comunicaciones citadas. Radicar desde la bandeja: proyecto → `nonce` → contador → comunicaciones → correo de la bandeja. Descartar: solo el correo. | Mismo orden de ADR-0035 de C1 con la cuenta al frente, como pide la spec; el arriendo (D4) no es un bloqueo de la BD. | — |
| D7 | Límites de una corrida | 200 **UIDs** por carpeta (cuentan también los ignorados), 240 s por cuenta, 30 s por operación de red, 10 s al "Probar conexión", arriendo de 900 s. Lo que no alcanza queda para la siguiente corrida (`SyncReport.partial`). | Trabajo acotado por corrida: un buzón de 50 000 correos no secuestra el worker ni supera el arriendo. | Leer todo de una vez. |
| D8 | Tope de memoria | Ningún literal IMAP pasa de 25 MB + 256 KB (`imap._Guarded.read`), aunque el servidor mienta en `RFC822.SIZE`. Más de 25 MB: solo cabeceras (`too_large`, como dice la spec). | `imaplib` lee un literal entero en memoria; un servidor hostil podría agotar la RAM del worker. | Confiar en `RFC822.SIZE`. |
| D9 | Destino de la conexión (SSRF) | Nombre normalizado (IDNA, minúscula, sin punto final); **sin IP literales** (TLS verifica un nombre); puerto atado al modo (`ssl`↔993, `starttls`↔143) con `CHECK` y el formulario lo deriva; lista de permitidos con `*.dominio`; se rechaza si **alguna** IP resuelta no es pública (privada, loopback, link-local, multicast, reservada, CGNAT `100.64/10`, sin especificar, y una IPv4 interna dentro de IPv6 mapeada, 6to4 o NAT64); se conecta a la IP ya validada con SNI y verificación del nombre (anti DNS-rebinding); TLS ≥ 1.2 con `create_default_context`. | Recomendaciones de OWASP (SSRF Prevention Cheat Sheet) y lo que hacen las librerías de referencia (`advocate`, `ssrf-filter`). | Validar solo la primera IP o el nombre. |
| D10 | Fallas de autenticación **(cambia la spec)** | Tres fallas **de autenticación** seguidas pausan la cuenta de inmediato (además de la regla de 24 h de la spec para las de red). `[UNAVAILABLE]` (RFC 5530) cuenta como falla temporal. | Reintentar una contraseña mala cada hora durante 24 h dispara bloqueos y alertas de seguridad en Google y en los fail2ban de los hostings; los clientes maduros paran y piden reconectar. | Esperar las 24 h también para la contraseña. |
| D11 | Credenciales | `MultiFernet` (la spec) + el `id` de la cuenta delante del texto cifrado (una contraseña copiada a otra fila no se descifra; Fernet no tiene datos asociados) + `SUNO_MAIL_SECRET_KEYS_FILE` (secreto de archivo, como JWT) + comando `rotate_mail_secrets` que vuelve a cifrar todo con la primera llave para poder retirar la vieja. `ingest_configured()` exige que **todas** las llaves sean válidas. | Rotar no es solo "la nueva cifra": sin re-cifrar, la llave vieja no se puede retirar nunca (NIST SP 800-57). | Solo `MultiFernet` con la variable. |
| D12 | Desactivar **(cambia la spec)** | Desactivar una cuenta **borra** la contraseña cifrada; reanudarla exige escribirla de nuevo. Cambiar la contraseña reactiva una cuenta en error o en pausa. | Minimización: una credencial que no se usa no se guarda (ISO 27001 A.8.10). | Conservarla. |
| D13 | Inicio de sesión | `AUTHENTICATE PLAIN` (UTF-8) si el servidor lo ofrece; si no, `LOGIN` (solo ASCII, con un mensaje claro si la contraseña tiene tildes o eñes); se respeta `LOGINDISABLED`; `STARTTLS` antes de cualquier otra cosa en el modo 143. | `imaplib.login` codifica en ASCII: con `LOGIN` una contraseña con "ñ" revienta. RFC 3501 y RFC 4616. | Solo `login`. |
| D14 | Hilo ambiguo | Si un `Message-ID` o un radicado del asunto apunta a comunicaciones de **dos obras**, el hilo no decide: el correo sigue a las reglas y, si nada aplica, a la bandeja con la nota "elige la obra a mano". Si todas son de la misma obra, gana la más reciente. | El radicado no es único entre obras (`PRY` es el prefijo por defecto). Equivocarse de obra es peor que pedir una confirmación. | Tomar la más reciente de cualquier obra. |
| D15 | Orden de la clasificación **(cambia la spec)** | En Enviados, el **radicado reservado** (paso 2 de la spec) va **antes de todo hilo**: del hilo por radicado en el asunto y también del de `In-Reply-To`/`References` (ampliado en la revisión de C2). | Con el orden literal de la spec, el radicado reservado del asunto también es un "hilo" por número (la saliente existe), así que el paso 2 no ocurriría nunca. Y una saliente con radicado reservado que además responde a otro correo (`In-Reply-To`) es el original de esa reserva: si ganara el hilo, la reserva quedaría sin original y el correo se radicaría dos veces. | El orden literal; el hilo por `In-Reply-To` primero (plan original). |
| D16 | Radicar desde la bandeja | Al leer el correo se guardan en `MailMessage` el `.eml` **y sus anexos** ya registrados como `Blob` (`files`, la misma fila que `StagedFile.as_list()`) y el cuerpo en texto plano (`body`). "Radicar" abre el formulario de C1 prellenado con eso, con el token firmado que lleva también el `MailMessage`; `register_communication` lo marca radicado en la misma transacción (y rechaza un segundo intento). | La spec pide reutilizar el mismo `Blob` sin subir de nuevo; C1 decidió no agregar `BlobStore.read_object` (⚑D8 de C1): sin guardar los anexos habría que releer el almacén. | Releer el `.eml` del almacén. |
| D17 | Carpeta de Enviados | `\Sent` de `LIST` (RFC 6154) → la que eligió el gestor → nombres conocidos (`Sent`, `Sent Items`, `Sent Messages`, `Enviados`, `Elementos enviados`, `[Gmail]/Sent Mail`, `[Gmail]/Enviados`, `INBOX.Sent`). Sin ninguna, solo se lee Recibidos y "Probar conexión" lo dice. | Algunos servidores no anuncian `SPECIAL-USE`; es la heurística de Thunderbird y K-9. | Solo `\Sent` y el nombre elegido. |
| D18 | Correo envenenado | Un error **inesperado** al procesar un correo lo deja en la bandeja como "no se pudo leer" (sin cuerpo), avanza el cursor y la cuenta sigue; el error va al log (con `scrub`). Los errores de red cortan la corrida, como dice la spec. | Patrón *dead letter*: sin él, un solo correo raro bloquea la cuenta para siempre (se reintentaría en cada corrida). | Dejar que el job falle. |
| D19 | Reordenar reglas | `UNIQUE (org, priority)` **diferida** (`Deferrable.DEFERRED`): subir o bajar intercambia dos prioridades en una transacción. La regla nueva toma `max + 1` con la organización bloqueada. | La spec pide `UNIQUE (org, priority)`; sin diferirla, el intercambio choca consigo mismo. | Prioridades con huecos (10, 20, …). |
| D20 | "Probar conexión" | En la petición, con 10 s por operación: conecta, inicia sesión y lista carpetas; no guarda nada. En una cuenta guardada, si no se escribe contraseña usa la guardada. La contraseña escrita **nunca** se vuelve a pintar (`render_value=False`). | Respuesta inmediata al gestor sin abrir un job; el tiempo está acotado. | Un job y una página de espera. |
| D21 | Campos que la spec no lista | `MailAccount`: `sent_folder` (la spec lo pide en el formulario), `failure_count`, `auth_failure_count`, `next_sync_at` (la espera creciente) y el arriendo. `MailMessage`: `size`, `files`, `body`, `from_name`, `note` (por qué no se radicó), `filed_by`/`filed_at` y la razón `unreadable`. | Sin ellos no se implementan la espera, la bandeja ni el "no se pudo leer" de la spec. | — |
| D22 | `UID n:*` | El cliente descarta los UIDs `≤ last_uid` que devuelva el servidor. | En IMAP, `n:*` incluye siempre el último correo aunque su UID sea menor que `n` (RFC 3501 §6.4.8): sin el filtro, se relee el último en cada corrida. | — |
| D23 | Atajo por `UIDNEXT` | Si `UIDNEXT ≤ last_uid + 1`, la carpeta no tiene nada nuevo y no se busca. | Una corrida de una cuenta sin correo nuevo cuesta `EXAMINE` y nada más. | Buscar siempre. |
| D24 | Fechas y asunto | `received_on` y `document_date` = fecha local de `Date`, o de la llegada si falta o no se entiende, **nunca futura** (un reloj adelantado del remitente). Sin asunto: "(sin asunto)". | C1 rechaza fechas futuras y asuntos vacíos: sin esto, esos correos irían siempre a la bandeja. | — |
| D25 | Partes de una saliente | Destinatario principal: el primer `To` del directorio; si no, el primer `Cc`/`Bcc`; si no, la entidad de la regla o del hilo. Los demás, como en C1. | La spec dice "las mismas reglas aplicadas a los destinatarios". | — |
| D26 | Jobs | Periódico `correspondence.sync_mail` con `max_attempts = 1` (la siguiente corrida llega a los 5 min y cada cuenta lleva su espera); "Sincronizar ahora" encola `correspondence.sync_mail_account` con clave de idempotencia por cuenta (dos clics, un job). `periodic.ONE_OFF_JOBS` lista los handlers que no son periódicos. | La espera es por cuenta, no por job; los reintentos de la cola duplicarían la espera. | Reintentos de la cola. |
| D27 | Servidor IMAP de prueba | Un servidor IMAP4rev1 mínimo en el mismo proceso sobre `socket.socketpair()` (`tests/imap_fake.py`), con el `imaplib` real y las clases de producción; TLS con un contexto falso que anota el `server_hostname`. **Sin dependencias nuevas** (ni `aiosmtpd` ni GreenMail). | Probar contra el protocolo real atrapa los detalles de `imaplib` (literales, respuestas sin pedir, `UID` después del literal); un doble de `imaplib` no. | Un `imaplib.IMAP4` simulado. |
| D28 | Bandeja | Muestra lo `inbox` y lo `too_large` (este último solo se descarta o sirve para crear una regla). La tarjeta "Por clasificar (N)" del tablero y la pestaña de la obra cuentan los que proponen esa obra. Descartar es del Gestor (`reverse`, como anular). | Un correo demasiado grande también espera a alguien. | Ocultar los `too_large`. |
| D29 | Variables de entorno | `SUNO_MAIL_SECRET_KEYS`, `SUNO_MAIL_SECRET_KEYS_FILE` y `SUNO_MAIL_HOST_ALLOWLIST` en `infra/.env.example`, en `x-server` de `docker-compose.yml` **con `:-` vacío** (un `.env` de producción sin ellas no rompe el despliegue) y en `infra/scripts/ci_dast_env.sh` (sin eso, `check_envvars.sh` del DAST y de la prueba de carga fallaría). `JOB_MAIL_SYNC_INTERVAL_SECONDS` opcional. | `check_envvars.sh` compara las claves de `.env.example`; el compose debe pasar la variable a `api` y `worker`. | — |
| D30 | Red de producción | Verificado en el código: `worker` está en la red por defecto de Compose (no `internal`) y `provision.sh` deja `ufw default allow outgoing`, así que 993/143 salen. El plan agrega a `docs/operacion` el comando para comprobarlo en el VPS y deja el riesgo del proveedor (algunos bloquean puertos de correo) en los issues. | La spec pide revisarlo. | — |

### Cambios a la spec

- **⚑D5:** `MailMessage` lleva `UNIQUE (org, message_id)` parcial (si no está vacío) en lugar del índice simple, y la huella es `UNIQUE (account, sha256)` **parcial** (un correo demasiado grande no tiene huella). La deduplicación se garantiza en la BD, no con un `exists()` previo.
- **⚑D10:** tres fallas **de autenticación** seguidas pausan la cuenta de inmediato; la regla de 24 h queda para las fallas de red.
- **⚑D12:** desactivar una cuenta borra su contraseña cifrada; reanudarla exige escribirla de nuevo. Cambiar la contraseña reactiva una cuenta en error o en pausa.
- **⚑D15:** en Enviados, el radicado reservado (paso 2) se evalúa **antes** del hilo por radicado en el asunto; el hilo por `In-Reply-To`/`References` sigue primero.
- **⚑D21:** campos que la spec no lista. `MailAccount`: `sent_folder`, `failure_count`, `auth_failure_count`, `next_sync_at` y el arriendo (`sync_lease_owner`, `sync_lease_until`). `MailMessage`: `size`, `files`, `body`, `from_name`, `note`, `filed_by`/`filed_at` y la razón `unreadable`.
- **⚑D15 ampliado (revisión de C2):** en Enviados, el radicado reservado gana sobre **todo** hilo, también sobre `In-Reply-To` y `References`.
- **Hilo con remitente verificado (revisión de C2, decisión 1 y sección 3):** un correo del hilo solo se radica y se liga solo si el remitente (en Enviados, algún destinatario) es un contacto de la entidad contraparte o es de uno de sus dominios; si no, va a la bandeja con la propuesta del hilo (obra, tipo, entidad y "responde a", en `MailMessage.proposed_response_to`) y al radicarlo desde allí queda ligado. Por qué: el `From` de un correo se falsifica sin esfuerzo (SPF, DKIM y DMARC no se verifican en la lectura por IMAP y muchos dominios no los aplican) y los radicados son predecibles (`PREFIJO-E|S-AAAA-NNNN` consecutivo), así que un tercero podría colar un correo como respuesta de la interventoría y cerrar una pendiente con plazo legal. Es la práctica de las ingestas de correo maduras: la automatización solo actúa sobre remitentes conocidos y lo demás pide una persona.
- **`MailMessage.folder_name` (revisión de C2):** la unicidad por UID es `(account, folder_role, folder_name, uidvalidity, uid)`: dos carpetas de enviados pueden compartir UIDVALIDITY.
