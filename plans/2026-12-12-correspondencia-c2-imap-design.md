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
| 1 | Radicación | Lo que se clasifica **por hilo** se radica solo. Cada **regla** dice si radica sola o manda el correo a la bandeja. Lo que no coincide va a "Por clasificar". |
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

   Si se encuentra una comunicación que **requiere respuesta** y es de **sentido opuesto** al del correo, el correo se radica en su obra como respuesta ligada (`CommunicationResponse`), con el mismo tipo y la entidad de la contraseña. Si la comunicación no requiere respuesta o es del mismo sentido, el correo se radica en esa obra sin ligar, como seguimiento del hilo.
2. **Radicado reservado** (solo en `sent`). El asunto trae el radicado de una saliente **sin original** de la misma organización. El correo pasa a ser su `original` (con sus anexos) y no se crea otra comunicación.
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
