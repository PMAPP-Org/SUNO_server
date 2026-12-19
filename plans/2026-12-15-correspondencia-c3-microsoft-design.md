# Correspondencia, pieza C3: conector de Microsoft 365 y Outlook

Fecha: 2026-12-15. Repo: `SUNO_server` (una PR, web). La app no cambia.

Antecedentes:

- **C1** (v0.24.0, ADR-0044): registro de comunicaciones con radicado, directorio, plazos y respuestas.
- **C2** (v0.25.0, ADR-0045): ingesta por IMAP con cuentas, reglas, hilos y bandeja "Por clasificar".
- Plan del módulo: C1 → C2 → **C3** → C4 (entregables y avisos).

## Contexto

Microsoft eliminó la autenticación con contraseña en IMAP, así que las cuentas de Microsoft 365 y de Outlook personal no se pueden vincular con C2 (issue #175). C3 agrega un segundo **lector** de correo, por Microsoft Graph con OAuth. Todo lo que pasa después de leer un correo (deduplicación, hilo, reglas, bandeja, radicación y auditoría) es el de C2 y no se duplica.

### Lo que fija Microsoft

Verificado en su documentación el 2026-12-15 (fuentes al final).

- **Consentimiento.** La política por defecto que administra Microsoft no deja que un usuario final autorice `Mail.Read` a una app. En Microsoft 365 lo aprueba un administrador, una vez por empresa. En las cuentas personales lo acepta el dueño.
- **Lectura incremental.** `messages/delta` funciona por carpeta. Admite cuentas personales y `$filter=receivedDateTime ge …`. Puede devolver entradas `@removed` y cambios de leído o no leído.
- **Correo original.** `GET …/messages/{id}/$value` devuelve el MIME.
- **Ids estables.** Con la cabecera `Prefer: IdType="ImmutableId"`, el id no cambia al mover el correo de carpeta dentro del buzón.
- **Token de renovación.** Dura 90 días en una app web. Cada uso entrega uno nuevo, y el anterior hay que borrarlo.

## Decisiones tomadas

Aprobadas por el usuario el 2026-12-15.

| # | Tema | Decisión |
|---|---|---|
| 1 | Cuentas | Microsoft 365 de empresa **y** personales (`@outlook.com`, `@hotmail.com`). |
| 2 | Conexión | Botón **"Conectar con Microsoft"** con permisos delegados. Sin permiso de toda la empresa. |
| 3 | Buzones compartidos | **Incluidos.** El permiso más amplio se pide solo cuando la cuenta es un buzón compartido. |
| 4 | Registro | **Una sola app de SUNO**, multitenant, para todas las organizaciones. La registra el usuario en Microsoft Entra. |

## 1. Modelo de datos

Migración `core` 0037, reversible. No hay tablas nuevas salvo la del flujo de conexión.

### 1.1 `MailAccount`

| Cambio | Detalle |
|---|---|
| `provider` | Se agrega `microsoft`. |
| `host`, `port`, `security`, `username` | No aplican a Microsoft. Los `CHECK` quedan condicionados al proveedor: obligatorios en IMAP y vacíos en Microsoft. |
| `secret` | En Microsoft guarda el **token de renovación**, cifrado igual que las contraseñas de C2 y ligado al id de la cuenta. El token de acceso no se guarda. |
| `is_shared` | bool. El buzón es compartido. Solo en Microsoft. |
| `ms_tenant_id`, `ms_user_id` | Identidad estable de quien autorizó (`tid` y `oid`). |
| `ms_username` | Correo de quien autorizó. En un buzón compartido es distinto de `address`. |
| `connected_at`, `connected_by` | Cuándo se conectó y quién lo hizo en SUNO. |
| `status` | Se agrega `pending` ("Sin conectar"): la cuenta existe y todavía nadie la autorizó. El periódico no la lee. |

### 1.2 `MailFolderCursor`

Se agrega `delta_link` (texto, vacío en IMAP). `uidvalidity` y `last_uid` no se usan en Microsoft.

### 1.3 `MailMessage`

- `uid` y `uidvalidity` pasan a ser nulos en Microsoft. Se agrega `external_id` (el id inmutable de Graph), con `UNIQUE (account, external_id)` parcial.
- Un `CHECK` exige exactamente una de las dos identidades: UID de IMAP o `external_id`.
- Se agrega `conversation_id`, para reconocer hilos cuando faltan las cabeceras (sección 3.3).

### 1.4 `MailOAuthFlow` — conexión en curso

Guarda el hash del `state`, la cuenta, el usuario que la inició, el `code_verifier` cifrado, el `nonce`, la fecha y la de uso. Vence a los **10 minutos** y sirve **una sola vez**. El periódico de retención que ya existe borra los vencidos.

## 2. Conectar

### 2.1 Configuración

Variables de entorno nuevas:

- `SUNO_MS_CLIENT_ID`;
- `SUNO_MS_CLIENT_SECRET` (y su variante `_FILE`).

La dirección de retorno se arma con el origen público que ya tiene configurado el servidor, nunca con la cabecera `Host` de la petición. Si falta alguna variable, o falta la llave de C2, el proveedor Microsoft aparece como **"No configurado"** y C2 sigue igual.

### 2.2 Flujo

Código de autorización con PKCE (S256), `state` y `nonce`, contra `login.microsoftonline.com/common`.

1. El gestor crea la cuenta con proveedor Microsoft: dirección, si es compartida, modo, obra por defecto y "desde". Queda en `pending`.
2. Pulsa "Conectar con Microsoft" (un `POST` con CSRF). SUNO crea el flujo y redirige a Microsoft con `prompt=select_account`.
3. Permisos que pide:
   - siempre: `openid`, `profile`, `email`, `offline_access`, `User.Read` y `Mail.Read`;
   - `Mail.Read.Shared`, **solo si la cuenta es compartida**.

   Nunca pide permisos de escritura ni de envío.
4. Al volver, SUNO comprueba que el `state` exista, no esté vencido ni usado y sea **del mismo usuario y la misma sesión** que lo inició, y que ese usuario siga siendo Gestor de la organización. Después cambia el código por los tokens y valida el `id_token` (firma, emisor, destinatario, vencimiento y `nonce`).
5. **Comprueba el buzón:**
   - en una cuenta propia, la dirección autorizada (`mail` o `userPrincipalName` de `/me`) debe ser la escrita;
   - en una compartida, se lee la carpeta Recibidos de `/users/{address}`. Si falla, no se conecta.
6. Guarda el token, pone la cuenta en `active` y la lee en la corrida siguiente.

Si algo falla, la cuenta conserva lo que tenía, y la página explica el motivo con un texto propio de SUNO. El texto de error que manda Microsoft no se muestra ni se guarda tal cual.

### 2.3 Aprobación del administrador

Si Microsoft responde que hace falta el administrador, la página lo explica y muestra un **enlace de aprobación** para enviarle. Ese enlace lleva a la página de consentimiento de Microsoft. Cuando el administrador vuelve a SUNO llega a una página informativa que **no vincula ni cambia nada**. Después, el gestor pulsa "Conectar" otra vez.

### 2.4 Volver a conectar y desactivar

- **Volver a conectar** repite el flujo sobre la misma cuenta. No cambia los cursores: la lectura sigue donde iba.
- Cambiar `address` o `is_shared` borra el token y los cursores, y deja la cuenta en `pending`.
- **Desactivar** borra el token, como en C2. La página explica que el permiso también se puede retirar en Microsoft.

## 3. Lectura

### 3.1 Un lector por proveedor

`sync_account` conserva lo que es común: arriendo, presupuesto, espera creciente, pausa y reporte. La lectura se separa en dos lectores con la misma interfaz, uno de IMAP (el código de C2, **sin cambio de comportamiento**) y otro de Graph. `classify.py`, las reglas, la bandeja y la radicación no distinguen el proveedor.

### 3.2 Graph, por carpeta

1. Se obtiene un token de acceso con el de renovación. Si Microsoft entrega uno nuevo, se guarda **antes** de leer correos, bajo el arriendo de la cuenta.
2. Base: `/me`, o `/users/{address}` en un buzón compartido. Carpetas `inbox` y `sentitems`.
3. La primera vez se pide `messages/delta` con `receivedDateTime ge <since>`. Después, con el `delta_link` guardado. Solo interesan los correos nuevos: las entradas `@removed` y los cambios de un correo ya visto se saltan.
4. Por cada correo: deduplicación, clasificación con los metadatos y, si entra, descarga del MIME con `$value` y la ingesta de C2. El modo personal decide **antes** de descargar.
5. El avance se guarda por página ya procesada. Si la corrida se corta, la página se repite y la deduplicación evita duplicados.
6. Si Microsoft rechaza el `delta_link` por viejo (`410`), se vuelve a leer desde `since`, también sin duplicar.

Rigen los límites de C2: 200 correos por carpeta, 240 s y tope de bytes por cuenta, y 25 MB por correo.

### 3.3 Hilos

La cadena `In-Reply-To` / `References` sale de `internetMessageHeaders`. Un enviado puede no traerlas. En ese caso se usa `conversation_id`: si otro correo del mismo buzón y la misma conversación ya quedó ligado a una comunicación, se toma como su hilo.

Para radicar solo se mantiene la regla de C2: la otra parte debe estar **verificada en el directorio**. Si la conversación apunta a más de una obra, no decide.

### 3.4 Errores

| Respuesta | Qué hace SUNO |
|---|---|
| `invalid_grant`, `interaction_required` o permiso retirado | Pausa la cuenta **de inmediato**, con "Microsoft retiró el permiso: vuelve a conectar la cuenta". Reintentar no sirve. |
| `401` con un token recién obtenido | Cuenta como falla de autenticación. |
| `403` o `404` en un buzón compartido | Pausa: "La persona que conectó la cuenta ya no tiene acceso a este buzón". |
| `429` o `503` | Espera lo que diga `Retry-After`, con el tope de 1 hora de C2. No cuenta para la pausa de 24 h salvo que dure todo ese tiempo. |
| Credencial de la app inválida o vencida | Es una falla **de SUNO**, no de la cuenta: no pausa ninguna cuenta, queda en el log como error y la página muestra "La conexión con Microsoft no está disponible". |
| Red u otro `5xx` | Espera creciente y pausa a las 24 h, como en C2. |

## 4. Seguridad

- **Vinculación forzada.** Sin el `state` ligado a la sesión, un tercero podría hacer que un gestor conecte el buzón del atacante, o al revés. Por eso el `state` es de un solo uso, vence, y se compara con el usuario y la sesión.
- **Destinos fijos.** Solo se habla por HTTPS con `login.microsoftonline.com` y `graph.microsoft.com`. No se siguen redirecciones. `@odata.nextLink` y `@odata.deltaLink` se validan (esquema, servidor y ruta) antes de usarlos, porque llevan el token de acceso.
- **Secretos.** Tokens, código, `code_verifier` y secreto de la app no aparecen en respuestas, formularios, logs, auditoría, admin ni mensajes de error. `rotate_mail_secrets` también cubre los tokens.
- **Página de retorno.** Responde con `Referrer-Policy: no-referrer` y `Cache-Control: no-store`, y redirige a una dirección limpia para que el código no quede en el historial.
- **Contenido.** Rigen las reglas de C2: límites, sin HTML y anexos solo para descargar.
- **CSP.** Hay que comprobar que `form-action` permita la redirección a Microsoft después del `POST`. Si no, se abre solo para ese servidor.

## 5. Permisos

No cambia la matriz. Crear, conectar, reconectar, pausar y desactivar cuentas es del **Gestor con alcance de organización**. Conectar, reconectar y una conexión rechazada quedan en auditoría, sin tokens.

## 6. Web

1. **Formulario de cuenta:** al elegir Microsoft se ocultan servidor, puerto, usuario y contraseña, y aparece "Es un buzón compartido". Funciona sin JavaScript, como el resto de la plataforma.
2. **Lista de cuentas:**
   - estado "Sin conectar" con el botón **"Conectar con Microsoft"**;
   - "Volver a conectar" cuando está en pausa por permiso;
   - "Conectada por <correo>" en los buzones compartidos.
3. **Página de resultado:** conectada, cuenta equivocada, sin acceso al buzón compartido, falta el administrador (con el enlace) o cancelada.
4. "Probar conexión" y "Sincronizar ahora" funcionan también con Microsoft.

## 7. Pruebas

Microsoft se simula dentro del proceso, sin red.

- **Conexión:**
  - `state` ausente, vencido, reutilizado, de otro usuario y de otra sesión;
  - `nonce`, firma, emisor o destinatario incorrectos;
  - otra cuenta distinta de la escrita;
  - buzón compartido con y sin acceso;
  - cancelación y falta del administrador;
  - `Mail.Read.Shared` solo se pide en compartidos;
  - gestor que pierde el rol a mitad del flujo.
- **Lectura:**
  - primera carga, páginas y `delta_link`;
  - `@removed`, cambio de leído, `410` y corte a mitad de página;
  - deduplicación por id, por `Message-ID` y contra IMAP o C1;
  - correo grande, y modo personal sin descargar el cuerpo;
  - límites y arriendo.
- **Hilos:** por cabeceras, por conversación, con una parte sin verificar y con conversación en dos obras.
- **Tokens:** el nuevo se guarda antes de leer; si el proceso muere después, la cuenta sigue funcionando; rotación de llaves.
- **Errores:** cada fila de la tabla 3.4.
- **Seguridad:**
  - `nextLink` y `deltaLink` hacia otro servidor;
  - redirecciones;
  - secretos ausentes en logs, auditoría, admin y respuestas;
  - accesos cruzados entre organizaciones.
- **Regresión de IMAP:** toda la suite de C2 pasa sin cambiar lo que comprueba.
- **Web:** humo de cada página y revisión visual a 1440 y 390 px.

## 8. Documentación

- **ADR-0046:** Graph delegado frente a permisos de aplicación, una sola app multitenant, sondeo en lugar de webhooks, y dos lectores con un solo flujo.
- **`docs/operacion`:** guía paso a paso para **registrar la app en Microsoft Entra**, renovar el secreto antes de que venza, y qué hacer con cada estado.
- **`docs/arquitectura`** y **`docs/seguridad`:** salida a Microsoft, inventario de secretos y retención.
- `infra/.env.example`, `docker-compose.yml`, `check_envvars.sh` y `ci_dast_env.sh`.
- `plans/suno-progreso.md`, anexo de decisiones y borradores de issues de limitaciones.
- `docs/bugs/historial.md`: pasar de "sin publicar" a v0.25.0 en la fila 60.

## Fuera de alcance

- Avisos por correo y entregables: C4.
- Enviar o responder desde SUNO.
- Permisos de aplicación para toda la empresa.
- Notificaciones inmediatas (webhooks): se lee cada 5 minutos.
- Carpetas distintas de Recibidos y Enviados.
- Nubes gubernamentales o de China de Microsoft.
- Gmail con OAuth.

## Fuentes

- [Políticas de consentimiento de apps](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies) y [configurar el consentimiento de usuarios](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/configure-user-consent).
- [message: delta](https://learn.microsoft.com/en-us/graph/api/message-delta), [message: get](https://learn.microsoft.com/en-us/graph/api/message-get) e [ids inmutables](https://learn.microsoft.com/en-us/graph/outlook-immutable-id).
- [Tokens de renovación](https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens).
- [RBAC para aplicaciones en Exchange Online](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac), la alternativa descartada en la decisión 2.

## Anexo: decisiones del plan

Las decisiones ⚑D1–⚑D27 del [plan de implementación](2026-12-15-correspondencia-c3-microsoft-plan.md), copiadas tal cual.

| # | Tema | Lo que hace el plan | Por qué | Alternativa descartada |
|---|---|---|---|---|
| D1 | Dos lectores, un flujo | `mail_reader.Reader` con `cursors()`, `items()` (un **generador** de `Item`: cabeceras, tamaño, identidad y `fetch()`), `bytes_read` y `close()`. `mail_sync._sync_folder` y `_one` son comunes: deduplicación, clasificación, 25 MB, ingesta y cuarentena una sola vez. El avance de Graph se guarda en el generador **después** de entregar la página: si `mail_sync` corta, el generador se cierra y no guarda un avance que no ocurrió. | Un solo lugar para las reglas de C2; agregar un proveedor es escribir un lector. | Duplicar el bucle por proveedor. |
| D2 | Pruebas de C2 intactas | Ningún archivo de prueba de C2 cambia. Por eso `mail_sync` conserva los nombres que las pruebas parchean (`_acquire`, `_renew`, `_clock_now`, `load_rules`, `classify_headers`, `ingest_message`) y reexporta `pick_sent_folder` y `SENT_NAMES`; `ingest_message`, `record_too_large` y `advance` conservan `(…, uidvalidity, uid, …)` en la misma posición (una prueba lee `args[5]`) y reciben `external_id` y `conversation_id` como argumentos con nombre; `ImapError` pasa a heredar de `ReaderError` con el mismo `kind` y `message`. | La spec pide la separación "sin cambio de comportamiento". La prueba de eso es la suite de C2 sin tocar: 437 pruebas en `suno/correspondence` y `suno/jobs` verdes tras la Task 1. | Ajustar las pruebas de C2 a la nueva forma. |
| D3 | Cliente HTTP | `http.client.HTTPSConnection` con `mail_net.tls_context()` (certificado y nombre verificados, TLS ≥ 1.2). Solo `https`, puerto 443 y dos servidores fijos; ninguna redirección (`http.client` no las sigue); no usa los proxys del entorno; tope de bytes con y sin `Content-Length`; **plazo absoluto** con un temporizador que cierra el socket (como `imap._Guarded`); una conexión por petición. | Comparación: **`requests`** sigue redirecciones por defecto, sus tiempos son por operación y no absolutos, lee proxys del entorno y no es dependencia directa (llega por `boto3`). **`httpx`**: lo mismo con mejores tiempos, pero es una dependencia nueva (y `httpcore`, `h11`, `anyio`, `sniffio`). **`msal`**: agrega `requests`; según su propio código "MSAL does not validate the ID token", y la spec pide validar la firma; tampoco cubre Graph. Todas obligarían a regenerar los cuatro lockfiles. La biblioteca estándar ya es el criterio de C2 (`imaplib`). | `httpx` o `requests`; `msal`. |
| D4 | Conexión | Código de autorización con PKCE S256 (verificador de 86 caracteres), `state` y `nonce` de 32 bytes, `response_mode=query`, `prompt=select_account`. `MailOAuthFlow` guarda el SHA-256 del `state`, el **HMAC de la clave de sesión** (`session_hash`), el `code_verifier` cifrado con la llave de C2 y su id, y el `result`. Se gasta (`used_at`, verificador borrado) **antes** de hablar con Microsoft, con `select_for_update` y filtrando por usuario, sesión, vigencia y uso: un `state` de otro usuario o sesión no se gasta. | `form_post` llegaría como `POST` desde otro sitio, sin la cookie de sesión (`SameSite=Lax`), y no se podría atar a la sesión. El HMAC de la sesión permite varias pestañas a la vez y caduca solo al rotar la sesión en el login. RFC 9700 §2.1 y 4.7. | Guardar el `state` en la sesión (una sola conexión a la vez); `form_post`. |
| D5 | `id_token` | PyJWT con RS256 y la llave del `kid`; `aud` = id de la app, `exp`, `iat`, `nonce` (en tiempo constante), `tid` y `oid` GUID, `iss == https://login.microsoftonline.com/{tid}/v2.0` **y** emisor de la llave igual (la de cuentas personales `9188040d-…` solo firma por ellas). Las llaves se piden a `common/discovery/v2.0/keys` en cada conexión. | Es la validación que Microsoft pide para apps multitenant con los metadatos de `common` ("Validate the signing key issuer"). Conectar es raro: pedir las llaves cada vez evita un caché y resuelve la rotación. | Validar sin el emisor de la llave; caché de llaves. |
| D6 | Primera carga **(cambia la spec)** | Dos fases por carpeta: (1) `GET …/messages?$filter=receivedDateTime ge {since}&$orderby=receivedDateTime asc&$top=50` hasta el presente, con `read_from` como avance; (2) `messages/delta?changeType=created&$filter=receivedDateTime ge {inicio − 1 día}`, con `delta_link` como avance. | Microsoft: "Applying `$filter` in a delta query returns only up to 5,000 messages". Con `delta` desde `since` (lo que dice la spec), un buzón con más de 5000 correos en el periodo perdería el resto **sin aviso**: 14 correos al día durante un año bastan. `messages` con `$filter` y `$orderby` no tiene ese tope y entrega del más viejo al más nuevo, como C2. | `delta` desde `since`; `delta` sin filtro (recorre todo el buzón). |
| D7 | `delta` en buzones compartidos | Si Microsoft niega (`403`/`404`) el `delta` inicial justo después de leer la carpeta, la cuenta sigue en la fase 1 (por fecha), sin pausar; si niega un `deltaLink` guardado, se vuelve a la fase 1 desde un día antes de la última ronda completa. | La documentación de `messages/delta` admite `/users/{id}` y `Mail.Read.Shared`, pero no lo confirma para un buzón compartido; hay informes en Microsoft Q&A de `403` al seguir el `deltaLink` de una carpeta compartida. Así funciona en los dos casos y nada se pierde. | Pausar la cuenta. |
| D8 | Marca rechazada (`410`) **(cambia la spec)** | `410`, o `syncStateNotFound`/`syncStateInvalid`/`resyncRequired`: se vuelve a leer por fecha desde `read_from − 1 día` (la hora de la última ronda **completa**), no desde `since`. | Igual de seguro (todo lo anterior a esa hora ya se leyó) y no relee meses de metadatos. Microsoft: los tokens de Outlook vencen sin plazo fijo y avisa con "a 40X-series error with error codes such as `syncStateNotFound`". | Releer desde `since`. |
| D9 | Enviados de un buzón compartido | `403` en `sentitems` de un buzón compartido: se sigue solo con Recibidos (aviso en el log), como C2 sin carpeta de enviados. "Probar conexión" lo dice. | Pueden haber compartido solo Recibidos; pausar por eso dejaría sin leer lo que sí se puede. | Pausar. |
| D10 | Qué devuelve `delta` | `changeType=created` en la petición inicial; aun así se saltan `@removed`, borradores y todo id ya guardado (una consulta por página), porque Microsoft avisa de que `delta` "can return change events that don't match the filter conditions". Dentro de una página se ordena por `receivedDateTime`. `Prefer: IdType="ImmutableId", odata.maxpagesize=50` en cada petición. | Lo nuevo y nada más, también si Microsoft repite. Un hilo se arma desde su primer correo. | Sin `changeType`. |
| D11 | Cabeceras | La decisión previa a la descarga usa los metadatos de Graph (`from`, destinatarios, `internetMessageId` e `In-Reply-To`/`References` de `internetMessageHeaders`, con `$select`). Si el correo entra, la decisión final es con las cabeceras del `.eml` (`$value`), completadas con los metadatos (`merge_headers`: un enviado de Outlook puede no traer `Bcc`). La conversación de Outlook (`conversation_id`) se usa **solo si el correo no trae `In-Reply-To` ni `References`**, después del hilo por cabeceras y antes del radicado en el asunto; si apunta a dos obras, no decide. | `internetMessageHeaders` no siempre viene en los enviados (informes en Microsoft Q&A); el `.eml` sí trae las cabeceras. Con esto la decisión final es la misma que en IMAP, y la conversación solo llena el hueco que dice la spec 3.3. | Pedir cada correo con `$select=internetMessageHeaders`; propiedades extendidas MAPI sin probar. |
| D12 | ¿Es la cuenta escrita? | Compara la dirección con `mail` y `userPrincipalName` de `/me` y, en cuentas de empresa, con `proxyAddresses` (alias). **No** usa el claim `email`. Es una ayuda contra equivocarse de cuenta, **no** una autorización. La identidad guardada es `tid` + `oid`; si en una cuenta propia cambia, se borran los cursores. Además lee la carpeta Recibidos también en cuentas propias. | Microsoft: `email` "isn't guaranteed to be correct and is mutable"; nunca `email`, `preferred_username`, `upn` para autorizar; usar `tid` + `oid`. Leer Recibidos detecta una cuenta personal sin buzón de Outlook (p. ej. una cuenta Microsoft con dirección de Gmail). | `email` del `id_token`. |
| D13 | Fallas **(precisa la spec)** | `invalid_grant`, `interaction_required`, `consent_required`, `login_required`, `access_denied` y `unauthorized_client` (la app quitada de la organización, AADSTS700016) pausan de inmediato **y borran el token**; `403` del propio buzón, igual. `403`/`404` de un buzón compartido pausa **sin** borrar el token ("Reanudar" sirve al devolver el acceso). `invalid_client` (AADSTS7000215 y 7000222: secreto inválido o vencido) no toca la cuenta: guarda el aviso y espera 15 min. `401` con token recién obtenido cuenta como autenticación: a la tercera, pausa. `429`, o `503` con `Retry-After`: espera lo que diga Microsoft, con el tope de 1 h. Se decide por el campo `error`, nunca por el texto ni por el número AADSTS. | Microsoft pide reaccionar al `error` y no al `error_description`. Un token que ya no sirve no se guarda (como ⚑D12 de C2). | Decidir por AADSTS. |
| D14 | Un correo que Microsoft no entrega | `$value` con `403`/`400`: "no se pudo leer" en la bandeja y la cuenta sigue. Con `5xx` se reintenta; tras tres corridas fallidas seguidas, también va a la bandeja. | Un correo protegido o dañado no debe parar la cuenta para siempre (⚑D18 de C2). | Pausar la cuenta. |
| D15 | Reversa de la 0037 | `RunPython(noop, keep_as_imap)` al final de la migración (al revertir corre primero): las cuentas de Microsoft pasan a "Otro servidor IMAP" (`outlook.office365.com`, 993, usuario = dirección), **desactivadas y sin token**; sus correos reciben `uidvalidity = 1`, un UID por carpeta y `folder_name = 'microsoft'`; se borran sus cursores; `SET CONSTRAINTS ALL IMMEDIATE` antes de alterar las tablas. | No se borra nada: un correo puede estar radicado. Al volver a aplicar, la cuenta se pasa a Microsoft y se conecta; la deduplicación por `Message-ID` y huella evita repetir. | Borrar las filas de Microsoft; prohibir la reversa. |
| D16 | Columnas nuevas | `db_default` en `is_shared`, `ms_*`, `delta_link`, `external_id` y `conversation_id`. | ADR-0025 y la plantilla de PR piden que la versión anterior siga funcionando con el esquema nuevo (despliegue y rollback). Sin `db_default`, el C2 viejo no puede insertar un correo. | — |
| D17 | Origen público **(cambia la spec)** | Variable nueva `SUNO_PUBLIC_ORIGIN`; en `docker-compose.yml`, `${SUNO_PUBLIC_ORIGIN:-https://${CADDY_DOMAIN}}`. Se valida: `https`, sin ruta ni credenciales (`http` solo para `localhost`). Las rutas registradas están fijas en `ms_config` y una prueba las compara con `org_urls`. | La spec dice "el origen público que ya tiene configurado el servidor": **no existe**. `ALLOWED_HOSTS` es una lista, `CADDY_DOMAIN` no llega a `api` y la cabecera `Host` no debe decidir a dónde va un código. Con el valor por defecto del compose, el operador no escribe nada más. | Derivar de `ALLOWED_HOSTS` o de `Host`. |
| D18 | Regreso de Microsoft **(la spec no lo cubre)** | `ms_views.callback`: sin `login_required` (pondría la dirección con el código en `?next=`), redirige siempre a una dirección limpia, `Referrer-Policy: no-referrer` y `Cache-Control: no-store`. **Caddy**: la cabecera pasa a `?Referrer-Policy` (solo si Django no puso otra: hoy Caddy la reemplazaba con `defer`) y el log de accesos reemplaza `code` y `state` de la consulta. Se lee solo `code`, `state` y `error`; `error_description` no se muestra ni se guarda. | Verificado con Caddy 2 real: el log quedaba con `?code=…&state=…` y la cabecera de Django se pisaba. | Confiar en que el código dura un minuto. |
| D19 | CSP y cookies | No se toca: la plataforma web no envía `Content-Security-Policy` (Caddy la pone solo en `/v1/*`), así que `form-action` no bloquea la redirección. La cookie de sesión es `SameSite=Lax` (el valor de Django) y viaja en la navegación `GET` de regreso; una prueba lo fija. | Comprobado en `config/settings/*.py` e `infra/Caddyfile`. | Abrir `form-action` (no hace falta). |
| D20 | Credencial de la app | Secreto de cliente (`SUNO_MS_CLIENT_SECRET` o `…_FILE`), de 365 días o menos, con la renovación en la guía y aviso en la web si vence. | Microsoft recomienda un certificado en producción. Aquí la llave del certificado viviría en el mismo servidor y también vencería; el secreto simplifica el primer registro. Queda como issue (borrador 1). | Certificado (`client_assertion`). |
| D21 | Orden de bloqueo | Cambiar una cuenta y guardar una conexión bloquean **cursores → organización → cuenta** (`mail_accounts.lock_cursors`). | La ingesta bloquea el cursor y después toca la organización y la cuenta (las FK piden `KEY SHARE`). Con el orden de C2 (organización → cuenta) y el borrado de cursores al cambiar de buzón, habría un interbloqueo (ADR-0035). | El orden de C2. |
| D22 | El token nuevo | Se guarda antes de leer con un `UPDATE` condicionado al dueño del arriendo **y** al texto cifrado anterior: si alguien reconectó o desactivó la cuenta durante la corrida, no se pisa y la corrida termina (`lease_lost`). Una falla con un token viejo no pausa una cuenta recién conectada. | Microsoft: el nuevo reemplaza al anterior y "the old refresh token" se descarta. | Guardar al final. |
| D23 | Estados en la web | "Conectar con Microsoft" en `pending` y "Volver a conectar" en `error`, `paused` o `disabled` ya conectada; "Reanudar" solo si queda token guardado. Cambiar de IMAP a Microsoft o al revés está permitido: borra la credencial y los cursores (`pending` en Microsoft; en IMAP exige la contraseña). | La dirección es única por organización y las cuentas no se borran: sin esto no se podría pasar una cuenta `other` a Microsoft. | Prohibir el cambio de proveedor. |
| D24 | Aprobación del administrador | Dos direcciones de regreso registradas: `/microsoft/retorno/` y `/microsoft/aprobacion/`. El enlace es `…/{tid o organizations}/v2.0/adminconsent` con los mismos permisos. La página del administrador es **pública e informativa**: no lee la BD ni confía en sus parámetros. Se ofrece el enlace en "falta el administrador" y en "cancelada". | Microsoft: nunca usar el `tenant` de esa respuesta para autorizar; no usar `common`. Quien vuelve de "Se necesita la aprobación del administrador" llega con `access_denied`: la página de cancelada ofrece el mismo enlace. | Un `state` para el administrador. |
| D25 | "Probar conexión" | En una cuenta de Microsoft guardada y conectada: renueva el token (y guarda el nuevo si nadie lo cambió) y lee las dos carpetas sin correos. En una cuenta nueva o sin conectar dice que primero se conecte. | La credencial no la escribe el gestor: solo se puede probar la guardada. | — |
| D26 | Microsoft de prueba | `tests/ms_fake.py`: un Microsoft en el proceso que reemplaza el transporte (`/token`, llaves, `/me`, carpetas, `messages`, `delta`, `$value`), firma `id_token` con llaves RSA de prueba y rota tokens. El transporte real se prueba aparte contra un `ThreadingHTTPServer` en un hilo. Los valores de prueba se arman en el momento (`"-".join(...)`) para que gitleaks no los confunda con secretos. | Sin red y sin dependencias (`responses`, `respx`), como el IMAP falso de C2. | Dobles de `http.client`. |
| D27 | Retención | `security.purge_logs` borra los `MailOAuthFlow` de más de un día (salen como `mail_oauth_flows`). | Sirven 10 minutos; un día de margen como los `nonce` de C1. | Borrarlos al usarlos (se perdería la página de resultado). |

### Cambios a la spec

- **⚑D6:** la primera carga es por fecha con `messages`, no con `messages/delta` desde `since`: con `$filter`, `delta` entrega como mucho 5000 correos y el resto se perdería.
- **⚑D8:** con un `410` se relee desde un día antes de la última ronda completa, no desde `since`.
- **⚑D17:** `SUNO_PUBLIC_ORIGIN` es nueva: el servidor no tenía un origen público configurado.
- **⚑D13:** `unauthorized_client` cuenta como permiso retirado y la pausa por permiso borra el token; el `403` de un buzón compartido pausa sin borrarlo.
- **Spec 1.1 y 1.4, campos que no lista:** `MailOAuthFlow.session_hash` y `result`; `MailFolderCursor.read_from`.
- **Spec 2.2, paso 5:** también en una cuenta propia se lee Recibidos (⚑D12); en una compartida, Enviados es opcional (⚑D9).
- **Spec 4, "Página de retorno":** además del `no-referrer` hace falta que Caddy no lo pise y que su log no guarde el código (⚑D18).

### Cambios de la revisión de código (2026-12-18)

La tabla de arriba es la del plan tal como se aprobó. La revisión de código cambió estas decisiones (fila 62 de `docs/bugs/historial.md`):

- **⚑D13:** `unauthorized_client` con AADSTS 70001, 700016 o 7000112 es falla de la app de SUNO, como `invalid_client`: no pausa cuentas. El token se borra solo con `invalid_grant`, `interaction_required` y `consent_required`. Las demás negativas (`unauthorized_client`, `access_denied`, `login_required`) y el `403` de Graph en el buzón propio pausan **conservando** el token.
- **⚑D11:** en modo personal, un enviado sin `internetMessageHeaders` se descarga para decidir con las cabeceras del `.eml`, en vez de ignorarse con los metadatos.
- **Spec 4, "Destinos fijos":** además del esquema, el servidor y la ruta, el enlace de Graph debe ser del mismo buzón (`me` o `users('<correo>')` del compartido).
- **Spec 2.4:** desactivar gasta las conexiones en curso; una que vuelve después no reactiva la cuenta.
