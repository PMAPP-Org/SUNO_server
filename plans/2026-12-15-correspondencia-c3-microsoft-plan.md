# Correspondencia — Pieza C3 (Microsoft 365 y Outlook por Microsoft Graph): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que las cuentas de Microsoft 365 y de Outlook personal (propias y buzones compartidos) se conecten con un botón "Conectar con Microsoft" y se lean por Microsoft Graph con permisos delegados de solo lectura, entrando al mismo flujo de C2: deduplicación, hilo, reglas, bandeja, radicación y auditoría.

**Architecture:** La lectura de C2 se separa en una interfaz `mail_reader.Reader` con dos implementaciones: `imap_reader` (el código de C2, sin cambio de comportamiento) y `graph_reader` (Microsoft). `mail_sync` conserva todo lo común: arriendo, presupuesto, deduplicación, clasificación, cuarentena, espera y pausa. La conexión es OAuth 2.0 con código de autorización, PKCE, `state` y `nonce` (`ms_identity`, `ms_connect`), con una tabla nueva `MailOAuthFlow`. Graph se habla con un cliente HTTPS propio sobre la biblioteca estándar (`ms_http`, `ms_graph`), con destinos fijos, sin redirecciones, con tope de bytes y plazo absoluto. Migración `0037_mail_microsoft`, reversible también con filas de Microsoft.

**Tech Stack:** Django 5.2, PostgreSQL 16, `http.client`, `ssl` y `json` de la biblioteca estándar, `PyJWT` y `cryptography` (ya son dependencias directas), plantillas de Django sin JavaScript (ADR-0020), `unittest`/`django.test` con pytest en Docker. **Sin dependencias nuevas** (⚑D3): los cuatro lockfiles no cambian.

**Spec:** `plans/2026-12-15-correspondencia-c3-microsoft-design.md`. El diseño lo aprobó el usuario el 2026-12-15; la spec la escribió el controlador a partir de él. Plan de referencia de formato: `plans/2026-12-12-correspondencia-c2-imap-plan.md`.

**Rama y worktree:** `feat/correspondencia-microsoft` en `C:\Users\gabri\APP\wt-server-graph` (base `master` en `05e9e6b`, v0.25.0; spec en `0a4d98e`). Todos los comandos se corren desde la raíz de ese worktree. Sin push ni PR: los hace el controlador.

**Pedido:** en lo que la spec no fija, la práctica recomendada de la industria, marcada ⚑ con su justificación. Donde la spec es incorrecta o hay una práctica claramente mejor, la tabla lo marca **(cambia la spec)**. Lo que toca lo aprobado por el usuario va aparte, en "Requiere al usuario".

---

## Decisiones ⚑ para revisar

En el cuerpo del plan y en el código aparecen como ⚑D1…⚑D27.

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

### Requiere al usuario

Nada del plan cambia lo aprobado (cuentas de empresa y personales; botón con permisos delegados; `Mail.Read.Shared` solo en buzones compartidos; una sola app de SUNO; solo lectura; pausa con "Volver a conectar"; la clasificación de C2). Quedan para el usuario:

1. **Registrar la app** en Microsoft Entra con una cuenta que tenga un tenant (el de su Microsoft 365, o uno nuevo con una cuenta gratuita de Azure, que pide tarjeta). Una app no se puede mover de tenant. Guía: Task 15, `docs/operacion/microsoft-entra.md`.
2. **Secreto o certificado (⚑D20).** Microsoft dice que los secretos "should not be used in production". El plan usa secreto; pasar a certificado es el borrador 1.
3. **Verificación del editor.** Sin ella, Microsoft muestra "sin verificar" y algunas empresas no aprueban la app (borrador 3). Es un trámite en Partner Center.
4. **Probar con cuentas reales** (empresa, personal y buzón compartido) antes de anunciarlo: ⚑D7, ⚑D10 y ⚑D11 se apoyan en documentación e informes, no en una cuenta real.

### Lo que se verificó en la documentación de Microsoft (2026-12-15 al 18)

| Tema | Lo que dice Microsoft | Fuente |
|---|---|---|
| `delta` y buzones compartidos | `GET /users/{id}/mailFolders/{id}/messages/delta`; permisos delegados `Mail.ReadBasic`, `Mail.Read`. Para carpetas compartidas: `Mail.Read.Shared`. No dice nada de `delta` sobre una carpeta compartida; hay informes de `403` al seguir el `deltaLink` (⚑D7). | [message: delta](https://learn.microsoft.com/en-us/graph/api/message-delta), [carpetas compartidas](https://learn.microsoft.com/en-us/graph/outlook-share-messages-folders), [Q&A](https://learn.microsoft.com/answers/questions/1043673/graph-api-delta-request-with-deltatoken-or-skiptok.html) |
| Tope de 5000 | "Applying `$filter` in a delta query returns only up to 5,000 messages." Solo `receivedDateTime ge/gt`. | [delta-query-messages](https://learn.microsoft.com/en-us/graph/delta-query-messages) |
| `changeType` y eventos fuera del filtro | `changeType=created` en la petición inicial; aun así pueden llegar `@removed` y cambios de leído. | [message: delta](https://learn.microsoft.com/en-us/graph/api/message-delta) |
| `internetMessageHeaders` | "Requires `$select` to retrieve"; `delta` admite `$select`. En enviados hay informes de que falta (⚑D11). | [message](https://learn.microsoft.com/en-us/graph/api/resources/message?view=graph-rest-1.0), [Q&A](https://learn.microsoft.com/en-us/answers/questions/1036993/internetmessageheaders-not-queryable-on-sent-items) |
| `$value` | MIME por `GET /users/{id}/messages/{id}/$value`; permiso mínimo `Mail.ReadBasic` en la tabla, aunque `Mail.ReadBasic` no da el cuerpo: se pide `Mail.Read`. | [message: get](https://learn.microsoft.com/en-us/graph/api/message-get) |
| Ids estables | `Prefer: IdType="ImmutableId"` en cada petición; también en `delta`. Cambia si se archiva o se reimporta. | [immutable id](https://learn.microsoft.com/en-us/graph/outlook-immutable-id) |
| Marca vencida | Tokens de Outlook sin plazo fijo; `410 Gone` o "a 40X-series error with error codes such as `syncStateNotFound`". | [delta-query-overview](https://learn.microsoft.com/en-us/graph/delta-query-overview) |
| Consentimiento | La política gestionada por Microsoft excluye `Mail.Read` y `Mail.Read.Shared` del consentimiento de usuario. Enlace del administrador `https://login.microsoftonline.com/{tenant}/v2.0/adminconsent?client_id&scope&redirect_uri[&state]`; `{tenant}` puede ser `organizations`, nunca `common`; "Never use the tenant ID value of the `tenant` parameter to authenticate or authorize users". El error de "Need admin approval" es AADSTS90094; de vuelta llega `access_denied` o `consent_required`. | [políticas](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies), [admin consent](https://learn.microsoft.com/en-us/entra/identity-platform/v2-admin-consent), [códigos](https://learn.microsoft.com/en-us/entra/identity-platform/reference-error-codes) |
| Editor no verificado | Apps multitenant registradas después del 8/11/2020 sin editor verificado: si el consentimiento por riesgo está activo, los usuarios no pueden aprobarlas; el administrador sí, con un aviso. | [verificación del editor](https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview) |
| Retorno y cuentas personales | En apps con cuentas personales, la dirección de regreso no admite parámetros de consulta; `https` salvo `localhost`; hasta 100 direcciones; 256 caracteres. Cuentas personales: `tid = 9188040d-6c67-4c5b-b112-36a304b66dad`. | [reply-url](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url), [id_token](https://learn.microsoft.com/en-us/entra/identity-platform/id-token-claims-reference) |
| Emisor multitenant | Reemplazar `{tenantid}` por el `tid`, comprobar el `iss` exacto y el emisor de la llave. | [access tokens, "Validate the issuer"](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens) |
| `email`, `mail`, UPN | `email` "isn't guaranteed to be correct and is mutable"; nunca `email`, `preferred_username`, `unique_name` ni `upn` para autorizar; usar `tid` + `oid`. | [claims-validation](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation) |
| Ritmo | Por app y buzón: 10 000 peticiones en 10 minutos y 4 a la vez. `429` con `Retry-After`; sin él, espera exponencial. | [límites](https://learn.microsoft.com/en-us/graph/throttling-limits), [throttling](https://learn.microsoft.com/en-us/graph/throttling) |
| Token de renovación | 90 días en un cliente confidencial; se reemplaza en cada uso y el anterior no se revoca. | [refresh tokens](https://learn.microsoft.com/en-us/entra/identity-platform/refresh-tokens) |
| Secreto | Máximo 24 meses, recomendado menos de 12; el valor se ve una sola vez; Microsoft recomienda certificado. | [credenciales](https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials) |
| Errores del token | Decidir por `error`; `invalid_grant`, `interaction_required`, `invalid_client`, `unauthorized_client`, `temporarily_unavailable`. | [auth code flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) |

**No verificado con una cuenta real** (no hay una en este entorno): `delta` sobre un buzón compartido, `changeType=created` junto con `$filter`, y si `internetMessageHeaders` llega en `delta` de Enviados. El plan funciona en los dos sentidos de cada duda (⚑D7, ⚑D10, ⚑D11); la Task 14 pide probarlo antes de anunciarlo.

---

## Convenciones del repositorio que hay que respetar

- Tests con `unittest`/`django.test` (los corre pytest); los que tocan BD usan `suno/core/tests/dbsupport.py`. **Ningún módulo de producción usa `Model.objects`** (siempre `scoped_qs`). Toda escritura con `audit.record(...)` dentro de `transaction.atomic()`. Nada de `assert` en producción ni `import xml.etree`. Ruff a 100 columnas.
- Orden de bloqueo: ⚑D21.
- Plantillas: `{% csrf_token %}` a 10 líneas o menos del `</form>`; ningún `|safe`; los `href` empiezan por `{% url %}`. El enlace del administrador va en un `<textarea readonly>`, no en un `href` (Semgrep `var-in-href`).
- Lecciones de C2: nada de `request.POST` después de `is_valid()`; ningún `except …: pass` (los `except` que no relanzan dicen por qué); `ImapSession(...)` y no `cls(...)` detrás de un decorador; los valores de prueba no parecen secretos (gitleaks `generic-api-key`).
- Comentarios y textos en español; identificadores en inglés. **Commits en español**, estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Antes de cada commit**, `LINT`:

  ```bash
  SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "ruff format suno config && ruff check --fix suno config && ruff check suno config && mypy . --config-file pyproject.toml"
  ```

  Expected: `All checks passed!` y `Success: no issues found`.
- **Cómo aplicar el código.** Un archivo nuevo trae su contenido completo: se crea tal cual. Un archivo que cambia trae un bloque `diff` unificado, completo y exacto: guardarlo **fuera del repo** (p. ej. `../c3.patch`) y aplicarlo desde la raíz del worktree con `git apply --verbose ../c3.patch`. Si `git apply` lo rechaza, es que un paso anterior quedó a medias: revisar el paso, no forzar el parche.
- **Verificación del plan:** el código se construyó y se probó en una copia del worktree fuera del repo, tarea por tarea, y el plan se generó desde esas copias (una por tarea). Después se **reprodujo** el plan en otra copia limpia de `master`: cada bloque se aplicó en orden y, al final de cada tarea, la copia coincidió archivo por archivo con la de desarrollo. En cada copia por tarea, `LINT` y las pruebas de la tarea dieron los números de este plan (Task 1: 437 passed; Task 7: 519 passed en `suno/correspondence` y `suno/jobs`). Suite completa: **3254 passed** (+3546 subtests), sin fallas, 21:27 min. Semgrep con los packs de la CI sobre `server` e `infra`: 0 hallazgos. gitleaks sobre el plan, los issues, la guía y las pruebas nuevas: sin hallazgos. Caddy 2 real: `no-referrer` respetado y log sin código.
- Nunca `git init`/`git config` ni git dentro de contenedores. No hay Python local: todo corre en Docker.

## Cómo correr las pruebas

```bash
# Desde C:/Users/gabri/APP/wt-server-graph, con Docker Desktop arrancado (el contenedor trabaja en server/)
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_ms_sync.py   # un archivo
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh suno/correspondence suno/jobs              # paquetes
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh                                             # suite completa (~20-25 min)
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --down                                      # al terminar
```

En el resto del plan, `RUN` abrevia `SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh` (escríbelo completo: cada shell es nueva) y `LINT` el comando de las convenciones.

**Fechas de las pruebas.** Las de C2: `hoy` es el viernes 2026-03-20 y `since` el 2026-03-01. En las de Microsoft, `NOW = 2026-03-20 15:00 UTC` y los correos llegan el 17/03 (`tests/ms_factories.py`).

**El mundo de prueba de Microsoft** (`tests/ms_factories.py`, Task 7): el `corr_world` de C1 con una cuenta `obra@constructora.com` de Microsoft ya conectada (token de renovación cifrado) y un `FakeMicrosoft` con su buzón. `with_microsoft_settings(self)` pone lo de C2 más la app de prueba (`APP_ID`, `APP_KEY`, `ORIGIN` en `tests/test_ms_config.py`).

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/correspondence/mail_reader.py` | Interfaz `Reader`, `Item`, `SyncReport`, `ReaderError`, `MessageTooLarge`, `LeaseLost` |
| `server/suno/correspondence/imap_reader.py` | Lector de IMAP: el código de C2 que estaba en `mail_sync` |
| `server/suno/correspondence/mail_sync.py` | Lo común: arriendo, límites, un correo, cuarentena, espera, pausa; elige el lector |
| `server/suno/correspondence/imap.py` | `ImapError` hereda de `ReaderError`; los tipos de falla vienen de `mail_reader` |
| `server/config/settings/base.py` | `SUNO_MS_CLIENT_ID`, `SUNO_MS_CLIENT_SECRET(_FILE)`, `SUNO_PUBLIC_ORIGIN`, `MS_CONNECT_TIMEOUT_SECONDS` |
| `server/suno/correspondence/ms_config.py` | ¿Está configurado? Direcciones de regreso fijas |
| `server/suno/correspondence/ms_http.py`, `ms_throttle.py` | Cliente HTTPS con destinos fijos; `Retry-After` |
| `server/suno/correspondence/ms_identity.py` | Permisos, PKCE, URL de autorización y del administrador, tokens, `id_token` |
| `server/suno/core/models/mail.py`, `core/migrations/0037_mail_microsoft.py` | Columnas de Microsoft, `MailOAuthFlow`, `CHECK` y `UNIQUE` |
| `server/suno/core/audit.py`, `core/admin.py` | `mail_account.connected` y `connection_rejected`; el Admin no muestra la credencial |
| `server/suno/correspondence/classify.py`, `mail_ingest.py` | Hilo por conversación; identidad `external_id` |
| `server/suno/correspondence/eml.py` | `message_ids`, `merge_headers` |
| `server/suno/correspondence/ms_graph.py` | Graph de solo lectura: páginas, enlaces comprobados, `$value`, errores |
| `server/suno/correspondence/graph_reader.py` | Lector de Microsoft en dos fases (⚑D6) |
| `server/suno/correspondence/mail_accounts.py` | Cuentas de Microsoft en los servicios de C2; `lock_cursors` |
| `server/suno/correspondence/ms_connect.py` | Conectar, probar, enlace del administrador, limpieza |
| `server/suno/correspondence/ms_views.py`, `mail_views.py`, `mail_forms.py`, `org_urls.py` y 4 plantillas | Web |
| `server/suno/jobs/periodic.py`, `management/commands/rotate_mail_secrets.py` | Limpieza diaria; rotación (cubre los tokens) |
| `infra/Caddyfile`, `.env.example`, `docker-compose.yml`, `scripts/ci_dast_env.sh` | Variables; regreso de Microsoft en el borde |
| `docs/…`, `plans/…` | ADR-0046, guía de Entra, arquitectura, seguridad, issues |
| `server/suno/correspondence/tests/` | `ms_fake.py`, `ms_factories.py` y `test_ms_*.py` (11 archivos); ninguna prueba de C2 cambia |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Rama y árbol limpio**

Run: `git -C C:/Users/gabri/APP/wt-server-graph status --short --branch`
Expected: `## feat/correspondencia-microsoft` sin cambios; los últimos commits son el de este plan y el de la spec (`0a4d98e`).

- [ ] **Step 2: Línea base**

```bash
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh suno/correspondence suno/jobs 2>&1 | tail -3
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
ls server/suno/core/migrations | tail -1   # 0036_mail_ingest.py
ls docs/adr | grep 0046                    # nada
```

Expected: `437 passed` (+252 subtests); `No changes detected`; `0037` y `0046` libres (si otra rama los tomó, usar los siguientes y renombrar en todo el plan). Sin commit.

---

### Task 1: Dos lectores con un solo flujo (⚑D1, ⚑D2)

La separación va primero y **sin pruebas nuevas**: lo que la prueba es la suite de C2 sin cambios.

**Files:**
- Create: `server/suno/correspondence/mail_reader.py`, `server/suno/correspondence/imap_reader.py`
- Modify: `server/suno/correspondence/imap.py`, `server/suno/correspondence/mail_sync.py`

- [ ] **Step 1: La interfaz común**

Crear `server/suno/correspondence/mail_reader.py`:

```python
"""Lo que comparten los dos lectores de correo (correspondencia C3, spec 3.1).

Un **lector** sabe hablar con un proveedor: abre la sesión, dice qué carpetas lee (`cursors`) y
entrega los correos nuevos de una carpeta, de a uno y en orden (`items`). Lo demás es común y
vive en `mail_sync`: arriendo, presupuesto de tiempo y de bytes, deduplicación, clasificación,
radicación, cuarentena, espera creciente y pausa.

`items` es un generador y el avance depende de eso: cuando `mail_sync` pide el siguiente, el
anterior ya quedó guardado. Si la corrida se corta, el generador se cierra donde iba y no guarda
un avance que no ocurrió.

- `imap_reader.ImapReader`: C2, sin cambio de comportamiento.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Protocol

from suno.core.models import MailFolderCursor

from .eml import HeaderInfo

__all__ = [
    "AUTH",
    "NETWORK",
    "PROTOCOL",
    "TLS",
    "Item",
    "LeaseLost",
    "Reader",
    "ReaderError",
    "SyncReport",
]

#: Tipos de falla. Deciden la espera y la pausa (`mail_sync._mark_failure`).
AUTH = "auth"
NETWORK = "network"
TLS = "tls"
PROTOCOL = "protocol"


class ReaderError(Exception):
    """Falla del proveedor. `kind` decide la espera; `message` es seguro para mostrarlo: nunca
    lleva la respuesta cruda ni una credencial."""

    def __init__(self, kind: str, message: str) -> None:
        self.kind = kind
        self.message = message
        super().__init__(message)


class LeaseLost(Exception):
    """Otro proceso tomó la cuenta (el arriendo venció): esta corrida se detiene."""


@dataclass
class SyncReport:
    status: str = "ok"
    counts: dict[str, int] = field(default_factory=dict)
    partial: bool = False

    def add(self, kind: str) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1


@dataclass(frozen=True)
class Item:
    """Un correo por leer: lo que hace falta para decidir antes de descargarlo."""

    headers: HeaderInfo
    size: int
    #: El `.eml` completo; `None` si ya no está.
    fetch: Callable[[], bytes | None]
    uidvalidity: int
    uid: int


class Reader(Protocol):
    @property
    def bytes_read(self) -> int: ...

    def cursors(self) -> list[MailFolderCursor]:
        """Las carpetas que se leen, en orden."""

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        """Los correos nuevos de la carpeta. `expired()` dice si se acabó el tiempo."""

    def close(self) -> None: ...
```

- [ ] **Step 2: Los tipos de falla de `imap.py` pasan a `mail_reader`**

Cambios en `server/suno/correspondence/imap.py` (`git apply`):

```diff
--- a/server/suno/correspondence/imap.py
+++ b/server/suno/correspondence/imap.py
@@ -33,6 +33,7 @@
 
 from .eml import MAX_EML_BYTES
 from .mail_net import Target, tls_context
+from .mail_reader import AUTH, NETWORK, PROTOCOL, TLS, ReaderError
 
 __all__ = [
     "AUTH",
@@ -53,10 +54,6 @@
     "quote_mailbox",
 ]
 
-AUTH = "auth"
-NETWORK = "network"
-TLS = "tls"
-PROTOCOL = "protocol"
 MAX_LITERAL = MAX_EML_BYTES + 256 * 1024
 #: Lo que se lee de las cabeceras de un correo (lectura parcial de IMAP).
 MAX_HEADER = 256 * 1024
@@ -86,13 +83,11 @@
 TOO_SLOW = "El servidor tardó más que el tiempo máximo de una lectura: se cortó la conexión."
 
 
-class ImapError(Exception):
+class ImapError(ReaderError):
     """Falla de IMAP. `kind` decide la espera; `message` es seguro para mostrarlo."""
 
     def __init__(self, kind: str, message: str | None = None) -> None:
-        self.kind = kind
-        self.message = message or MESSAGES[kind]
-        super().__init__(self.message)
+        super().__init__(kind, message or MESSAGES[kind])
 
 
 class _LiteralTooLarge(Exception):
```

- [ ] **Step 3: El lector de IMAP** (lo que hacía `mail_sync`, movido)

Crear `server/suno/correspondence/imap_reader.py`:

```python
"""Lector de IMAP (correspondencia C2, spec 2; separado de `mail_sync` en C3).

Carpetas `INBOX` y la de enviados (`\\Sent` de `LIST`, la que eligió el gestor o un nombre
conocido, ⚑D17 de C2). `UIDVALIDITY` distinto: se vuelve a leer desde `since`. Hasta
`MAIL_SYNC_BATCH` UIDs por carpeta; lo demás, en la siguiente corrida.

El último UID lo avanza `mail_ingest` en la transacción de cada correo, no este módulo.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from zoneinfo import ZoneInfo

from django.conf import settings

from suno.core.context import RequestContext
from suno.core.models import MailAccount, MailFolderCursor, MailFolderRole
from suno.core.scoping import scoped_qs

from .eml import parse_headers
from .imap import MAX_LITERAL, Connector, Folder, ImapSession
from .mail_net import Resolver, resolve_target
from .mail_reader import Item, SyncReport
from .mail_secrets import decrypt_secret

__all__ = ["SENT_NAMES", "ImapReader", "open_imap_reader", "pick_sent_folder"]

#: Nombres de enviados que se prueban si el servidor no marca `\Sent` (⚑D17).
SENT_NAMES = (
    "sent",
    "sent items",
    "sent messages",
    "sent mail",
    "inbox.sent",
    "enviados",
    "elementos enviados",
    "[gmail]/sent mail",
    "[gmail]/enviados",
)


def pick_sent_folder(folders: list[Folder], chosen: str) -> str | None:
    """`\\Sent` (RFC 6154), luego la que eligió el gestor, luego un nombre conocido."""
    for folder in folders:
        if "\\sent" in folder.flags and "\\noselect" not in folder.flags:
            return folder.name
    names = {folder.name: folder for folder in folders if "\\noselect" not in folder.flags}
    if chosen and chosen in names:
        return chosen
    lowered = {name.lower(): name for name in names}
    for candidate in SENT_NAMES:
        if candidate in lowered:
            return lowered[candidate]
    return None


def _cursor(ctx: RequestContext, account: MailAccount, role: str, name: str) -> MailFolderCursor:
    cursor, created = scoped_qs(ctx, MailFolderCursor).get_or_create(
        account=account, role=role, defaults={"org_id": ctx.org_id, "name": name}
    )
    if not created and cursor.name != name:
        # Otra carpeta: se vuelve a leer desde `since` (la deduplicación evita repetir). No basta
        # con esperar otro UIDVALIDITY: dos carpetas pueden tenerlo igual (revisión de C2).
        cursor.name = name
        cursor.uidvalidity = None
        cursor.last_uid = 0
        cursor.save(update_fields=["name", "uidvalidity", "last_uid"])
    return cursor


class ImapReader:
    def __init__(self, ctx: RequestContext, account: MailAccount, session: ImapSession) -> None:
        self.ctx = ctx
        self.account = account
        self.session = session

    @property
    def bytes_read(self) -> int:
        return self.session.bytes_read

    def cursors(self) -> list[MailFolderCursor]:
        found = [_cursor(self.ctx, self.account, str(MailFolderRole.INBOX), "INBOX")]
        sent = pick_sent_folder(self.session.folders(), self.account.sent_folder)
        if sent is not None:
            found.append(_cursor(self.ctx, self.account, str(MailFolderRole.SENT), sent))
        return found

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        status = self.session.examine(cursor.name)
        if cursor.uidvalidity != status.uidvalidity:
            cursor.uidvalidity = status.uidvalidity
            cursor.last_uid = 0
            cursor.save(update_fields=["uidvalidity", "last_uid"])
        if status.exists == 0:
            return
        if status.uidnext is not None and status.uidnext <= cursor.last_uid + 1:
            return
        uids = self.session.search(cursor.last_uid, self.account.since)
        if len(uids) > int(settings.MAIL_SYNC_BATCH):
            uids, report.partial = uids[: int(settings.MAIL_SYNC_BATCH)], True
        tz = ZoneInfo(settings.TIME_ZONE)
        for head in self.session.fetch_headers(uids):
            yield Item(
                headers=parse_headers(head.header, tz=tz),
                size=head.size,
                fetch=self._fetcher(head.uid),
                uidvalidity=status.uidvalidity,
                uid=head.uid,
            )

    def _fetcher(self, uid: int) -> Callable[[], bytes | None]:
        def fetch() -> bytes | None:
            return self.session.fetch_message(uid)

        return fetch

    def close(self) -> None:
        self.session.close()


def open_imap_reader(
    ctx: RequestContext,
    account: MailAccount,
    *,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
) -> ImapReader:
    """Destino validado (SSRF), conexión cifrada y sesión de solo lectura."""
    password = decrypt_secret(account.pk, account.secret)
    target = resolve_target(account.host, account.port, account.security, resolver=resolver)
    session = ImapSession.open(
        target,
        account.username,
        password,
        timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
        connector=connector,
        # Plazo absoluto real (no el reloj de las pruebas): un servidor que gotea no
        # retiene el worker (revisión de C2).
        deadline=time.monotonic() + float(settings.MAIL_SYNC_HARD_LIMIT_SECONDS),
        max_bytes=int(settings.MAIL_SYNC_MAX_BYTES) + MAX_LITERAL,
    )
    return ImapReader(ctx, account, session)
```

- [ ] **Step 4: `mail_sync` usa el lector**

Cambios en `server/suno/correspondence/mail_sync.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_sync.py
+++ b/server/suno/correspondence/mail_sync.py
@@ -6,14 +6,13 @@
 1. **Arriendo** (⚑D4): un `UPDATE` condicionado toma la cuenta por `MAIL_SYNC_LEASE_SECONDS`;
    otro proceso que llegue a la vez no la lee. Se suelta al terminar (y vence solo si el proceso
    muere).
-2. Destino validado (SSRF), conexión cifrada, sesión de solo lectura.
-3. Carpetas: `INBOX` y la de enviados (`\\Sent` de `LIST`, la que eligió el gestor o un nombre
-   conocido, ⚑D17). `UIDVALIDITY` distinto: se vuelve a leer desde `since`.
-4. Hasta `MAIL_SYNC_BATCH` UIDs por carpeta y `MAIL_SYNC_BUDGET_SECONDS` por cuenta (⚑D7): lo
+2. Un **lector** según el proveedor (`mail_reader.Reader`, C3): abre la sesión, dice qué carpetas
+   se leen y entrega los correos nuevos de cada una. El de IMAP es `imap_reader`.
+3. Hasta `MAIL_SYNC_BATCH` correos por carpeta y `MAIL_SYNC_BUDGET_SECONDS` por cuenta (⚑D7): lo
    demás queda para la siguiente corrida.
-5. Por correo: cabeceras con `BODY.PEEK[HEADER]`, decisión, y el cuerpo con `BODY.PEEK[]` solo
-   si entra. Un correo que revienta por un error inesperado queda en la bandeja como "no se pudo
-   leer" y la cuenta sigue (⚑D18): un correo envenenado no la bloquea para siempre.
+4. Por correo: decisión con las cabeceras, y el cuerpo solo si entra. Un correo que revienta por
+   un error inesperado queda en la bandeja como "no se pudo leer" y la cuenta sigue (⚑D18): un
+   correo envenenado no la bloquea para siempre.
 
 Errores de conexión o de autenticación: la cuenta pasa a `error`, espera el doble cada vez
 (hasta 1 h) y a las 24 h de racha pasa a `paused`. Tres fallas **de autenticación** seguidas la
@@ -26,10 +25,8 @@
 import time
 import uuid
 from collections.abc import Callable
-from dataclasses import dataclass, field
 from datetime import datetime, timedelta
 from typing import Any
-from zoneinfo import ZoneInfo
 
 from django.conf import settings
 from django.db import transaction
@@ -44,14 +41,14 @@
     MailAccount,
     MailAccountStatus,
     MailFolderCursor,
-    MailFolderRole,
     MailMessage,
 )
 from suno.core.scoping import mail_ingest_user, scoped_qs
 
 from .classify import IGNORE
-from .eml import MAX_EML_BYTES, HeaderInfo, parse_headers
-from .imap import AUTH, MAX_LITERAL, PROTOCOL, Connector, Folder, ImapError, ImapSession
+from .eml import MAX_EML_BYTES
+from .imap import Connector
+from .imap_reader import SENT_NAMES, open_imap_reader, pick_sent_folder
 from .mail_ingest import (
     DUPLICATE,
     IGNORED,
@@ -63,8 +60,18 @@
     load_rules,
     record_too_large,
 )
-from .mail_net import MailTargetRejected, Resolver, resolve_target
-from .mail_secrets import MailSecretError, decrypt_secret, ingest_configured
+from .mail_net import MailTargetRejected, Resolver
+from .mail_reader import (
+    AUTH,
+    NETWORK,
+    PROTOCOL,
+    Item,
+    LeaseLost,
+    Reader,
+    ReaderError,
+    SyncReport,
+)
+from .mail_secrets import MailSecretError, ingest_configured
 
 __all__ = [
     "AUTH_FAILURES_TO_PAUSE",
@@ -83,34 +90,13 @@
 MAX_BACKOFF = timedelta(hours=1)
 PAUSE_AFTER = timedelta(hours=24)
 AUTH_FAILURES_TO_PAUSE = 3
-#: Nombres de enviados que se prueban si el servidor no marca `\Sent` (⚑D17).
-SENT_NAMES = (
-    "sent",
-    "sent items",
-    "sent messages",
-    "sent mail",
-    "inbox.sent",
-    "enviados",
-    "elementos enviados",
-    "[gmail]/sent mail",
-    "[gmail]/enviados",
-)
+
 QUARANTINED = "No se pudo procesar este correo: ábrelo en el webmail."
 PAUSED_24H = "Lleva 24 horas fallando: la cuenta quedó en pausa. Revisa y reanúdala."
 PAUSED_AUTH = "El servidor rechazó la contraseña tres veces: la cuenta quedó en pausa."
 UNEXPECTED = "La lectura falló por un error inesperado; se reintentará."
 
 
-@dataclass
-class SyncReport:
-    status: str = "ok"
-    counts: dict[str, int] = field(default_factory=dict)
-    partial: bool = False
-
-    def add(self, kind: str) -> None:
-        self.counts[kind] = self.counts.get(kind, 0) + 1
-
-
 def ingest_context(org_id: uuid.UUID) -> RequestContext:
     """El contexto de la ingesta: la organización y el usuario "Ingesta de correo", sin roles
     (ninguna política le concede nada; ⚑D3)."""
@@ -118,21 +104,6 @@
     return RequestContext(user_id=user.pk, org_id=org_id, roles=frozenset())
 
 
-def pick_sent_folder(folders: list[Folder], chosen: str) -> str | None:
-    """`\\Sent` (RFC 6154), luego la que eligió el gestor, luego un nombre conocido."""
-    for folder in folders:
-        if "\\sent" in folder.flags and "\\noselect" not in folder.flags:
-            return folder.name
-    names = {folder.name: folder for folder in folders if "\\noselect" not in folder.flags}
-    if chosen and chosen in names:
-        return chosen
-    lowered = {name.lower(): name for name in names}
-    for candidate in SENT_NAMES:
-        if candidate in lowered:
-            return lowered[candidate]
-    return None
-
-
 def _acquire(ctx: RequestContext, account_id: Any, owner: str, now: datetime) -> bool:
     until = now + timedelta(seconds=int(settings.MAIL_SYNC_LEASE_SECONDS))
     taken = (
@@ -148,10 +119,6 @@
 LEASE_RENEW_EVERY = 20
 
 
-class _LeaseLost(Exception):
-    """Otro proceso tomó la cuenta (el arriendo venció): esta corrida se detiene."""
-
-
 def _clock_now() -> datetime:
     """La hora real de cada paso (revisión de C2): no la del inicio del periódico."""
     return timezone.now()
@@ -236,42 +203,25 @@
     return row.status
 
 
-def _cursor(ctx: RequestContext, account: MailAccount, role: str, name: str) -> MailFolderCursor:
-    cursor, created = scoped_qs(ctx, MailFolderCursor).get_or_create(
-        account=account, role=role, defaults={"org_id": ctx.org_id, "name": name}
-    )
-    if not created and cursor.name != name:
-        # Otra carpeta: se vuelve a leer desde `since` (la deduplicación evita repetir). No basta
-        # con esperar otro UIDVALIDITY: dos carpetas pueden tenerlo igual (revisión de C2).
-        cursor.name = name
-        cursor.uidvalidity = None
-        cursor.last_uid = 0
-        cursor.save(update_fields=["name", "uidvalidity", "last_uid"])
-    return cursor
-
-
 def _quarantine(
     ctx: RequestContext,
     account: MailAccount,
     cursor: MailFolderCursor,
-    folder: str,
-    uidvalidity: int,
-    uid: int,
-    size: int,
-    headers: HeaderInfo,
+    item: Item,
 ) -> None:
+    headers = item.headers
     with transaction.atomic():
         locked = scoped_qs(ctx, MailFolderCursor).select_for_update().get(pk=cursor.pk)
-        if locked.last_uid >= uid:
+        if locked.last_uid >= item.uid:
             return
         scoped_qs(ctx, MailMessage).create(
             org_id=ctx.org_id,
             account=account,
-            folder_role=folder,
+            folder_role=cursor.role,
             folder_name=locked.name,
-            uid=uid,
-            uidvalidity=uidvalidity,
-            size=size,
+            uid=item.uid,
+            uidvalidity=item.uidvalidity,
+            size=item.size,
             message_id="",
             from_address=headers.sender.email[:254] if headers.sender else "",
             subject=headers.subject[:300],
@@ -281,13 +231,13 @@
             note=QUARANTINED,
             received_at=timezone.now(),
         )
-        locked.last_uid = uid
+        locked.last_uid = item.uid
         locked.save(update_fields=["last_uid"])
 
 
 def _sync_folder(
     ctx: RequestContext,
-    session: ImapSession,
+    reader: Reader,
     account: MailAccount,
     cursor: MailFolderCursor,
     rules: Any,
@@ -298,61 +248,39 @@
     renew: Callable[[], bool],
 ) -> None:
     if not renew():
-        raise _LeaseLost
-    status = session.examine(cursor.name)
-    if cursor.uidvalidity != status.uidvalidity:
-        cursor.uidvalidity = status.uidvalidity
-        cursor.last_uid = 0
-        cursor.save(update_fields=["uidvalidity", "last_uid"])
-    if status.exists == 0:
-        return
-    if status.uidnext is not None and status.uidnext <= cursor.last_uid + 1:
-        return
-    uids = session.search(cursor.last_uid, account.since)
-    if len(uids) > int(settings.MAIL_SYNC_BATCH):
-        uids, report.partial = uids[: int(settings.MAIL_SYNC_BATCH)], True
-    tz = ZoneInfo(settings.TIME_ZONE)
-    folder = cursor.role
-    for number, head in enumerate(session.fetch_headers(uids), start=1):
+        raise LeaseLost
+    items = reader.items(cursor, report, lambda: clock() > deadline)
+    for number, item in enumerate(items, start=1):
         if number % LEASE_RENEW_EVERY == 0 and not renew():
-            raise _LeaseLost
+            raise LeaseLost
         if clock() > deadline:
             report.partial = True
             return
-        if session.bytes_read + min(head.size, MAX_EML_BYTES) > int(settings.MAIL_SYNC_MAX_BYTES):
+        if reader.bytes_read + min(item.size, MAX_EML_BYTES) > int(settings.MAIL_SYNC_MAX_BYTES):
             # Tope de bytes por corrida (revisión de C2): lo demás, en la siguiente.
             report.partial = True
             return
-        headers = parse_headers(head.header, tz=tz)
         try:
-            outcome = _one(
-                ctx, session, account, cursor, folder, status.uidvalidity, head.uid, head.size,
-                headers, rules, store,
-            )  # fmt: skip
-        except ImapError:
+            outcome = _one(ctx, account, cursor, item, rules, store)
+        except ReaderError:
             raise
         except Exception:  # noqa: BLE001 — ⚑D18: el correo va a la bandeja y la cuenta sigue
-            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", head.uid, account.pk)
-            _quarantine(
-                ctx, account, cursor, folder, status.uidvalidity, head.uid, head.size, headers
-            )
+            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", item.uid, account.pk)
+            _quarantine(ctx, account, cursor, item)
             outcome = Outcome("unreadable")
         report.add(outcome.kind)
 
 
 def _one(
     ctx: RequestContext,
-    session: ImapSession,
     account: MailAccount,
     cursor: MailFolderCursor,
-    folder: str,
-    uidvalidity: int,
-    uid: int,
-    size: int,
-    headers: HeaderInfo,
+    item: Item,
     rules: Any,
     store: BlobStore | None,
 ) -> Outcome:
+    folder, headers = cursor.role, item.headers
+    uidvalidity, uid = item.uidvalidity, item.uid
     if already_seen(ctx, account, headers.message_id, ""):
         # Spec 2, paso 5, antes de descargar: ya se leyó en otra carpeta o cuenta, o ya está
         # radicado a mano.
@@ -362,11 +290,11 @@
     if decision.action == IGNORE:
         advance(ctx, cursor.pk, uidvalidity, uid)
         return Outcome(IGNORED)
-    if size > MAX_EML_BYTES:
+    if item.size > MAX_EML_BYTES:
         return record_too_large(
-            ctx, account, cursor.pk, folder, uidvalidity, uid, size, headers, decision
+            ctx, account, cursor.pk, folder, uidvalidity, uid, item.size, headers, decision
         )
-    raw = session.fetch_message(uid)
+    raw = item.fetch()
     if raw is None:
         advance(ctx, cursor.pk, uidvalidity, uid)
         return Outcome(DUPLICATE)
@@ -418,41 +346,25 @@
         ):
             report.status = "skipped"
             return report
-        session: ImapSession | None = None
+        reader: Reader | None = None
         try:
-            password = decrypt_secret(account.pk, account.secret)
-            target = resolve_target(account.host, account.port, account.security, resolver=resolver)
-            session = ImapSession.open(
-                target,
-                account.username,
-                password,
-                timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
-                connector=connector,
-                # Plazo absoluto real (no el reloj de las pruebas): un servidor que gotea no
-                # retiene el worker (revisión de C2).
-                deadline=time.monotonic() + float(settings.MAIL_SYNC_HARD_LIMIT_SECONDS),
-                max_bytes=int(settings.MAIL_SYNC_MAX_BYTES) + MAX_LITERAL,
-            )
+            reader = open_imap_reader(ctx, account, connector=connector, resolver=resolver)
             deadline = clock() + float(settings.MAIL_SYNC_BUDGET_SECONDS)
             rules = load_rules(ctx, account)
-            cursors = [_cursor(ctx, account, str(MailFolderRole.INBOX), "INBOX")]
-            sent = pick_sent_folder(session.folders(), account.sent_folder)
-            if sent is not None:
-                cursors.append(_cursor(ctx, account, str(MailFolderRole.SENT), sent))
-            for cursor in cursors:
+            for cursor in reader.cursors():
                 _sync_folder(
-                    ctx, session, account, cursor, rules, report, deadline, store, clock, renew
+                    ctx, reader, account, cursor, rules, report, deadline, store, clock, renew
                 )
-        except _LeaseLost:
+        except LeaseLost:
             report.status, report.partial = "lease_lost", True
             return report
         except MailSecretError as exc:
             report.status = _mark_failure(ctx, account, AUTH, str(exc), current())
             return report
         except MailTargetRejected as exc:
-            report.status = _mark_failure(ctx, account, "network", str(exc), current())
+            report.status = _mark_failure(ctx, account, NETWORK, str(exc), current())
             return report
-        except ImapError as exc:
+        except ReaderError as exc:
             report.status = _mark_failure(ctx, account, exc.kind, exc.message, current())
             return report
         except Exception:  # noqa: BLE001 — revisión de C2: una falla inesperada no revienta el job
@@ -461,8 +373,8 @@
             report.status = _mark_failure(ctx, account, PROTOCOL, UNEXPECTED, current())
             return report
         finally:
-            if session is not None:
-                session.close()
+            if reader is not None:
+                reader.close()
         _mark_success(ctx, account, current())
         return report
     finally:
```

- [ ] **Step 5: La suite de C2, sin cambiar ninguna prueba**

Run: `git status --short server/suno/correspondence/tests` → nada. Luego `RUN suno/correspondence suno/jobs`.
Expected: `437 passed` (+252 subtests), como en la Task 0.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "refactor(correspondencia): separar la lectura de IMAP en un lector con la interfaz de C3

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Configuración de Microsoft (⚑D17, ⚑D19)

**Files:**
- Modify: `server/config/settings/base.py`
- Create: `server/suno/correspondence/ms_config.py`, `server/suno/correspondence/tests/test_ms_config.py`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_config.py`:

```python
"""Correspondencia C3, spec 2.1: cuándo está configurado el proveedor Microsoft y con qué
dirección vuelve."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from suno.correspondence.ms_config import load_config, microsoft_configured, public_origin

from .mail_factories import KEY

APP_ID = "-".join(("1" * 8, "2" * 4, "3" * 4, "4" * 4, "5" * 12))
APP_KEY = " ".join(("valor", "de", "prueba"))
ORIGIN = "https://registros.ejemplo.com"


def configured(**extra: Any) -> Any:
    values: dict[str, Any] = {
        "SUNO_MAIL_SECRET_KEYS": KEY,
        "SUNO_MAIL_SECRET_KEYS_FILE": "",
        "SUNO_MS_CLIENT_ID": APP_ID,
        "SUNO_MS_CLIENT_SECRET": APP_KEY,
        "SUNO_MS_CLIENT_SECRET_FILE": "",
        "SUNO_PUBLIC_ORIGIN": ORIGIN,
    }
    values.update(extra)
    return override_settings(**values)


class ConfigTests(SimpleTestCase):
    def test_complete(self) -> None:
        with configured():
            config = load_config()
            self.assertTrue(microsoft_configured())
        assert config is not None
        self.assertEqual(
            config.redirect_uri, f"{ORIGIN}/plataforma/correspondencia/microsoft/retorno/"
        )
        self.assertEqual(
            config.admin_redirect_uri, f"{ORIGIN}/plataforma/correspondencia/microsoft/aprobacion/"
        )
        self.assertNotIn(APP_KEY, repr(config))

    def test_anything_missing_is_not_configured(self) -> None:
        cases: list[dict[str, str]] = [
            {"SUNO_MS_CLIENT_ID": ""},
            {"SUNO_MS_CLIENT_ID": "no-es-un-guid"},
            {"SUNO_MS_CLIENT_SECRET": ""},
            {"SUNO_MS_CLIENT_SECRET_FILE": "/no/existe"},
            {"SUNO_PUBLIC_ORIGIN": ""},
            {"SUNO_PUBLIC_ORIGIN": "http://registros.ejemplo.com"},
            {"SUNO_MAIL_SECRET_KEYS": ""},
        ]
        for case in cases:
            with self.subTest(case=case), configured(**case):
                self.assertFalse(microsoft_configured())

    def test_the_file_wins_over_the_inline_value(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ms"
            path.write_text("otra\n", encoding="utf-8")
            with configured(SUNO_MS_CLIENT_SECRET_FILE=str(path)):
                config = load_config()
        assert config is not None
        self.assertEqual(str(config.client_secret), "otra")


class OriginTests(unittest.TestCase):
    def test_public_origin(self) -> None:
        cases = {
            "https://Registros.Ejemplo.com/": "https://registros.ejemplo.com",
            "https://registros.ejemplo.com:8443": "https://registros.ejemplo.com:8443",
            "http://localhost:8000": "http://localhost:8000",
            "https://localhost": "https://localhost",
            "http://registros.ejemplo.com": "",
            "https://:80": "",
            "https://x.co/ruta": "",
            "https://u:p@x.co": "",
            "https://x.co?a=1": "",
            "https://x.co:puerto": "",
            "x.co": "",
            "": "",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(public_origin(value), expected)


class SessionCookieTests(SimpleTestCase):
    def test_the_session_survives_the_return_from_microsoft(self) -> None:
        """El retorno es una navegación `GET` desde otro sitio: con `Strict` llegaría sin la
        cookie y la conexión no se podría comprobar."""
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_config.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.ms_config'`.

- [ ] **Step 3: Settings**

Cambios en `server/config/settings/base.py` (`git apply`):

```diff
--- a/server/config/settings/base.py
+++ b/server/config/settings/base.py
@@ -440,6 +440,20 @@
 MAIL_SYNC_HARD_LIMIT_SECONDS = 300
 MAIL_SYNC_MAX_BYTES = 256 * 1024 * 1024
 
+# --- Microsoft 365 y Outlook (correspondencia C3, ADR-0046) ----------------
+# La app de SUNO registrada en Microsoft Entra (docs/operacion/microsoft-entra.md). Sin estas
+# variables, o sin la llave de arriba, el proveedor Microsoft aparece como "No configurado".
+SUNO_MS_CLIENT_ID = os.environ.get("SUNO_MS_CLIENT_ID", "")
+SUNO_MS_CLIENT_SECRET = os.environ.get("SUNO_MS_CLIENT_SECRET", "")
+SUNO_MS_CLIENT_SECRET_FILE = os.environ.get("SUNO_MS_CLIENT_SECRET_FILE", "")
+# Origen público del servidor (`https://registros.tudominio.com`, sin ruta). Con él se arma la
+# dirección de retorno de Microsoft; nunca con la cabecera `Host`. El compose lo deriva de
+# CADDY_DOMAIN.
+SUNO_PUBLIC_ORIGIN = os.environ.get("SUNO_PUBLIC_ORIGIN", "")
+# Conectar una cuenta son hasta seis peticiones a Microsoft dentro de una petición web: plazo
+# total.
+MS_CONNECT_TIMEOUT_SECONDS = 20
+
 # --- Retención de trazas de seguridad (docs/seguridad/retencion.md) --------
 # AuditEvent: un año, lo bastante para investigar un incidente y para la
 # revisión anual del SGSI (ISO 27001 A.8.15). Los registros de axes guardan
```

- [ ] **Step 4: Implementar**

Crear `server/suno/correspondence/ms_config.py`:

```python
"""Configuración del conector de Microsoft (correspondencia C3, spec 2.1).

Una sola app de SUNO, registrada en Microsoft Entra, sirve a todas las organizaciones. Con
`SUNO_MS_CLIENT_ID`, `SUNO_MS_CLIENT_SECRET` (o `…_FILE`) y `SUNO_PUBLIC_ORIGIN` válidos, y la
llave de C2, el proveedor está disponible. Si falta algo, la web lo muestra como "No configurado"
y C2 sigue igual.

Las direcciones de retorno se arman con `SUNO_PUBLIC_ORIGIN`, **nunca** con la cabecera `Host`:
Microsoft exige que coincidan con las registradas, y un `Host` manipulado no debe decidir a dónde
va un código de autorización.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from .mail_secrets import Secret, ingest_configured

__all__ = [
    "ADMIN_PATH",
    "CALLBACK_PATH",
    "MicrosoftConfig",
    "load_config",
    "microsoft_configured",
    "public_origin",
]

#: Rutas registradas en Microsoft Entra: cambiarlas aquí exige cambiarlas allá. Una prueba
#: comprueba que son las de `org_urls`.
CALLBACK_PATH = "/plataforma/correspondencia/microsoft/retorno/"
ADMIN_PATH = "/plataforma/correspondencia/microsoft/aprobacion/"

_GUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
#: Microsoft solo acepta `http` en el equipo local (pruebas de desarrollo).
_LOCAL = frozenset({"localhost", "127.0.0.1"})


@dataclass(frozen=True)
class MicrosoftConfig:
    client_id: str
    #: `Secret`: su `repr` no lo muestra.
    client_secret: Secret
    origin: str

    @property
    def redirect_uri(self) -> str:
        return self.origin + CALLBACK_PATH

    @property
    def admin_redirect_uri(self) -> str:
        return self.origin + ADMIN_PATH


def public_origin(value: str) -> str:
    """`https://host[:puerto]` normalizado, o vacío si no sirve como origen público."""
    try:
        parts = urlsplit(value.strip())
        port = parts.port
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        return ""
    if parts.path not in ("", "/"):
        return ""
    if parts.scheme != "https" and not (parts.scheme == "http" and host in _LOCAL):
        return ""
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def _client_secret() -> Secret:
    path = str(settings.SUNO_MS_CLIENT_SECRET_FILE or "")
    if not path:
        return Secret(str(settings.SUNO_MS_CLIENT_SECRET or "").strip())
    try:
        return Secret(Path(path).read_text(encoding="utf-8").strip())
    except OSError:
        # El archivo montado no está: el proveedor queda "No configurado".
        return Secret("")


def load_config() -> MicrosoftConfig | None:
    client_id = str(settings.SUNO_MS_CLIENT_ID or "").strip().lower()
    origin = public_origin(str(settings.SUNO_PUBLIC_ORIGIN or ""))
    client_secret = _client_secret()
    if not _GUID.match(client_id) or not client_secret or not origin:
        return None
    return MicrosoftConfig(client_id=client_id, client_secret=client_secret, origin=origin)


def microsoft_configured() -> bool:
    return ingest_configured() and load_config() is not None
```

- [ ] **Step 5: Correrla**

Run: `RUN suno/correspondence/tests/test_ms_config.py`
Expected: `5 passed` (+19 subtests).

- [ ] **Step 6: LINT y commit**

```bash
git add server/config/settings/base.py server/suno/correspondence/ms_config.py server/suno/correspondence/tests/test_ms_config.py
git commit -m "feat(correspondencia): configuración de la app de Microsoft y origen público

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Cliente HTTPS con destinos fijos (⚑D3)

**Files:**
- Modify: `server/suno/correspondence/mail_reader.py`
- Create: `server/suno/correspondence/ms_http.py`, `server/suno/correspondence/ms_throttle.py`, `server/suno/correspondence/tests/test_ms_http.py`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_http.py`:

```python
"""Correspondencia C3, spec 4: destinos fijos, sin redirecciones, con tope de bytes y plazo
absoluto. La petición es la de producción contra un servidor HTTP en un hilo (sin TLS: la
conexión se cambia; que la de producción sea TLS verificado se comprueba aparte)."""

from __future__ import annotations

import http.client
import ssl
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, cast
from unittest import mock

from suno.correspondence import ms_http
from suno.correspondence.mail_reader import NETWORK, PROTOCOL, MessageTooLarge, ReaderError
from suno.correspondence.ms_http import MicrosoftHttp, default_transport, split_url
from suno.correspondence.ms_throttle import retry_after

URL = "https://graph.microsoft.com/v1.0/me"


class _Server(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.seen: list[str] = []


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *_: Any) -> None:
        return

    def do_GET(self) -> None:
        cast(_Server, self.server).seen.append(self.path)
        if self.path.startswith("/v1.0/redirige"):
            self.send_response(302)
            self.send_header("Location", "/v1.0/otro")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        if self.path.startswith("/v1.0/gotea"):
            self.end_headers()
            try:
                for _ in range(100):
                    self.wfile.write(b"x")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                return
            return
        body = b"a" * 1000
        if not self.path.startswith("/v1.0/sin-tamano"):
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class TransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _Server()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path: str, *, limit: int = 5000, seconds: float = 5) -> ms_http.HttpResponse:
        port = self.server.server_address[1]
        return default_transport(
            "GET",
            f"https://graph.microsoft.com{path}",
            headers={},
            body=None,
            limit=limit,
            timeout=5,
            deadline=time.monotonic() + seconds,
            connection=lambda _host, t: http.client.HTTPConnection("127.0.0.1", port, timeout=t),
        )

    def test_reads_the_response(self) -> None:
        response = self.ask("/v1.0/me?$top=1")
        self.assertEqual((response.status, len(response.body)), (200, 1000))
        self.assertEqual(self.server.seen, ["/v1.0/me?$top=1"])
        self.assertNotIn("aaaa", repr(response))

    def test_a_redirect_is_not_followed(self) -> None:
        self.assertEqual(self.ask("/v1.0/redirige").status, 302)
        self.assertEqual(len(self.server.seen), 1)

    def test_the_size_limit_with_and_without_content_length(self) -> None:
        for path in ("/v1.0/me", "/v1.0/sin-tamano"):
            with self.subTest(path=path), self.assertRaises(MessageTooLarge):
                self.ask(path, limit=999)

    def test_a_slow_drip_does_not_pass_the_deadline(self) -> None:
        started = time.monotonic()
        with self.assertRaises(ReaderError) as caught:
            self.ask("/v1.0/gotea", seconds=0.5)
        self.assertEqual(caught.exception.kind, NETWORK)
        self.assertLess(time.monotonic() - started, 3)

    def test_past_the_deadline_nothing_is_sent(self) -> None:
        with self.assertRaises(ReaderError):
            self.ask("/v1.0/me", seconds=-1)
        self.assertEqual(self.server.seen, [])


class TargetTests(unittest.TestCase):
    def test_only_microsoft_over_https(self) -> None:
        self.assertEqual(split_url(URL + "?a=1"), ("graph.microsoft.com", "/v1.0/me?a=1"))
        for url in (
            "http://graph.microsoft.com/v1.0/me",
            "https://graph.microsoft.com.atacante.com/v1.0/me",
            "https://atacante.com/v1.0/me",
            "https://graph.microsoft.com:8443/v1.0/me",
            "https://u:p@graph.microsoft.com/v1.0/me",
            "https://graph.microsoft.com@atacante.com/v1.0/me",
            "https://graph.microsoft.com/v1.0/me\r\nX: 1",
            "https://graph.microsoft.com/v1.0/me#x",
            "https://graph.microsoft.com/" + "a" * 40000,
            "https://graph.microsoft.com:puerto/",
            "file:///etc/passwd",
            "",
        ):
            with self.subTest(url=url[:60]), self.assertRaises(ReaderError) as caught:
                split_url(url)
            self.assertEqual(caught.exception.kind, PROTOCOL)

    def test_the_connection_verifies_the_certificate_and_the_name(self) -> None:
        conn: Any = ms_http._connection("graph.microsoft.com", 5)  # noqa: SLF001
        self.assertIsInstance(conn, http.client.HTTPSConnection)
        context = conn._context  # noqa: SLF001
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)

    def test_the_client_checks_the_target_before_the_transport(self) -> None:
        transport = mock.Mock()
        client = MicrosoftHttp(timeout=1, deadline=time.monotonic() + 1, transport=transport)
        with self.assertRaises(ReaderError):
            client.request("GET", "https://atacante.com/")
        transport.assert_not_called()


class RetryAfterTests(unittest.TestCase):
    def test_seconds_date_and_garbage(self) -> None:
        self.assertEqual(retry_after({"retry-after": "120"}), timedelta(seconds=120))
        soon = datetime.now(UTC) + timedelta(minutes=5)
        found = retry_after({"retry-after": soon.strftime("%a, %d %b %Y %H:%M:%S GMT")})
        self.assertGreater(found or timedelta(0), timedelta(minutes=4))
        past = {"retry-after": "Wed, 21 Oct 2015 07:28:00 GMT"}
        self.assertEqual(retry_after(past), timedelta(0))
        for value in ("", "mañana", "-5"):
            self.assertIsNone(retry_after({"retry-after": value}))
        self.assertIsNone(retry_after({}))
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_http.py`
Expected: FAIL con `ImportError` (`MessageTooLarge` o `ms_http`).

- [ ] **Step 3: `ReaderError` con `retry_after` y `code`; `MessageTooLarge`**

Cambios en `server/suno/correspondence/mail_reader.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_reader.py
+++ b/server/suno/correspondence/mail_reader.py
@@ -16,6 +16,7 @@
 
 from collections.abc import Callable, Iterator
 from dataclasses import dataclass, field
+from datetime import timedelta
 from typing import Protocol
 
 from suno.core.models import MailFolderCursor
@@ -29,6 +30,7 @@
     "TLS",
     "Item",
     "LeaseLost",
+    "MessageTooLarge",
     "Reader",
     "ReaderError",
     "SyncReport",
@@ -45,12 +47,26 @@
     """Falla del proveedor. `kind` decide la espera; `message` es seguro para mostrarlo: nunca
     lleva la respuesta cruda ni una credencial."""
 
-    def __init__(self, kind: str, message: str) -> None:
+    def __init__(
+        self, kind: str, message: str, *, retry_after: timedelta | None = None, code: str = ""
+    ) -> None:
         self.kind = kind
         self.message = message
+        #: Lo que el proveedor pidió esperar (`Retry-After`), si lo dijo.
+        self.retry_after = retry_after
+        #: Código del proveedor (`invalid_grant`…), para decidir; no se muestra.
+        self.code = code
         super().__init__(message)
 
 
+class MessageTooLarge(Exception):
+    """El correo pasa del tope: se supo al descargarlo (Graph no dice el tamaño antes)."""
+
+    def __init__(self, size: int) -> None:
+        self.size = size
+        super().__init__(size)
+
+
 class LeaseLost(Exception):
     """Otro proceso tomó la cuenta (el arriendo venció): esta corrida se detiene."""
 
```

- [ ] **Step 4: `Retry-After`**

Crear `server/suno/correspondence/ms_throttle.py`:

```python
"""Límites de ritmo de Microsoft (correspondencia C3, spec 3.4): `429`, `503` y `Retry-After`."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

__all__ = ["DOWN", "THROTTLED", "TRY_LATER", "retry_after"]

THROTTLED = "throttled"
TRY_LATER = "Microsoft pidió esperar: SUNO volverá a leer la cuenta más tarde."
DOWN = "Microsoft no respondió bien: SUNO lo intentará otra vez."


def retry_after(headers: Mapping[str, str]) -> timedelta | None:
    """Segundos o fecha HTTP (RFC 9110). `None` si falta o no se entiende. Quien la usa aplica
    el tope de una hora."""
    raw = headers.get("retry-after", "").strip()
    if not raw:
        return None
    if raw.isdigit():
        return timedelta(seconds=min(int(raw), 86400))
    try:
        moment = parsedate_to_datetime(raw)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(moment - datetime.now(UTC), timedelta(0))
```

- [ ] **Step 5: El cliente**

Crear `server/suno/correspondence/ms_http.py`:

```python
"""Cliente HTTPS mínimo para Microsoft (correspondencia C3, spec 4, "Destinos fijos").

Sobre `http.client` de la biblioteca estándar (⚑D3):

- solo `https` y solo hacia `login.microsoftonline.com` y `graph.microsoft.com`, en el puerto
  443: estas peticiones llevan el secreto de la app o un token de acceso;
- **no sigue redirecciones** (`http.client` no lo hace) ni usa los proxys del entorno;
- tope de bytes por respuesta, también si el servidor no dice el tamaño;
- plazo **absoluto** por cliente: un temporizador cierra el socket al vencer, así una respuesta
  que gotea no retiene el worker ni la petición web (igual que `imap._Guarded`);
- los errores salen como `ReaderError` con un mensaje fijo, sin la dirección ni la respuesta.
"""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urlsplit

from .mail_net import tls_context
from .mail_reader import NETWORK, PROTOCOL, TLS, MessageTooLarge, ReaderError

__all__ = [
    "GRAPH_HOST",
    "JSON_LIMIT",
    "LOGIN_HOST",
    "HttpResponse",
    "MicrosoftHttp",
    "Transport",
    "default_transport",
    "json_object",
    "split_url",
]

LOGIN_HOST = "login.microsoftonline.com"
GRAPH_HOST = "graph.microsoft.com"
HOSTS = frozenset({LOGIN_HOST, GRAPH_HOST})
#: Una página de 50 correos con sus cabeceras pesa 1 o 2 MB.
JSON_LIMIT = 16 * 1024 * 1024
CHUNK = 64 * 1024
MAX_URL = 32 * 1024

UNREACHABLE = "No se pudo conectar con Microsoft (red o tiempo de espera)."
NOT_VERIFIED = "No se pudo establecer una conexión cifrada y verificada con Microsoft."
UNEXPECTED = "Microsoft respondió algo que SUNO no esperaba."


@dataclass(frozen=True)
class HttpResponse:
    status: int
    #: Nombres en minúscula.
    headers: Mapping[str, str]
    #: Fuera del `repr`: puede traer tokens.
    body: bytes = field(repr=False)


#: `(method, url, headers, body, limit, timeout, deadline) -> HttpResponse`. Las pruebas pasan
#: otro que contesta dentro del proceso.
Transport = Callable[..., HttpResponse]


def split_url(url: str) -> tuple[str, str]:
    """`(host, ruta con consulta)` de una dirección permitida; si no lo es, `ReaderError`."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ReaderError(PROTOCOL, UNEXPECTED) from exc
    allowed = (
        len(url) <= MAX_URL
        and url.isascii()
        and url.isprintable()
        and " " not in url
        and parts.scheme == "https"
        and parts.hostname in HOSTS
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and not parts.fragment
        and parts.path.startswith("/")
    )
    if not allowed:
        raise ReaderError(PROTOCOL, UNEXPECTED)
    return str(parts.hostname), parts.path + (f"?{parts.query}" if parts.query else "")


def _connection(host: str, timeout: float) -> http.client.HTTPConnection:
    # Contexto explícito: certificado y nombre verificados y TLS >= 1.2 (`mail_net.tls_context`).
    # nosemgrep: python.lang.security.audit.httpsconnection-detected.httpsconnection-detected
    return http.client.HTTPSConnection(host, 443, timeout=timeout, context=tls_context())


def _expire(sock: socket.socket) -> None:
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        # Ya estaba cerrado: no hay nada que cortar.
        return


def default_transport(
    method: str,
    url: str,
    *,
    headers: Mapping[str, str],
    body: bytes | None,
    limit: int,
    timeout: float,
    deadline: float,
    connection: Callable[[str, float], http.client.HTTPConnection] = _connection,
) -> HttpResponse:
    """Una petición, una conexión. `deadline` es un instante de `time.monotonic()`."""
    host, path = split_url(url)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ReaderError(NETWORK, UNREACHABLE)
    conn = connection(host, min(timeout, remaining))
    timer: threading.Timer | None = None
    try:
        conn.connect()
        timer = threading.Timer(max(deadline - time.monotonic(), 0.0), _expire, args=(conn.sock,))
        timer.daemon = True
        timer.start()
        conn.request(method, path, body=body, headers=dict(headers))
        response = conn.getresponse()
        declared = response.getheader("Content-Length") or ""
        if declared.isdigit() and int(declared) > limit:
            raise MessageTooLarge(int(declared))
        parts: list[bytes] = []
        size = 0
        while chunk := response.read(CHUNK):
            size += len(chunk)
            if size > limit:
                raise MessageTooLarge(size)
            parts.append(chunk)
        if time.monotonic() > deadline:
            raise ReaderError(NETWORK, UNREACHABLE)
        found = {name.lower(): value for name, value in response.getheaders()}
        return HttpResponse(status=response.status, headers=found, body=b"".join(parts))
    except ssl.SSLError as exc:
        raise ReaderError(TLS, NOT_VERIFIED) from exc
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise ReaderError(NETWORK, UNREACHABLE) from exc
    finally:
        if timer is not None:
            timer.cancel()
        conn.close()


class MicrosoftHttp:
    """Las peticiones de una corrida o de una conexión: comparten el plazo y la cuenta de bytes."""

    def __init__(
        self, *, timeout: float, deadline: float, transport: Transport | None = None
    ) -> None:
        self.timeout = timeout
        self.deadline = deadline
        self.transport = transport or default_transport
        self.bytes_read = 0

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        limit: int = JSON_LIMIT,
    ) -> HttpResponse:
        split_url(url)
        try:
            response = self.transport(
                method,
                url,
                headers={"User-Agent": "SUNO", **(headers or {})},
                body=body,
                limit=limit,
                timeout=self.timeout,
                deadline=self.deadline,
            )
        except MessageTooLarge as exc:
            # Lo que se alcanzó a leer antes de cortar también gasta el tope de la corrida.
            self.bytes_read += min(exc.size, limit)
            raise
        self.bytes_read += len(response.body)
        return response

    def post_form(self, url: str, values: Mapping[str, str]) -> HttpResponse:
        return self.request(
            "POST",
            url,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
            },
            body=urlencode(values).encode("ascii"),
        )


def json_object(response: HttpResponse) -> dict[str, Any]:
    """El cuerpo como objeto JSON; vacío si no lo es."""
    try:
        data = json.loads(response.body)
    except (ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}
```

- [ ] **Step 6: Correrla**

Run: `RUN suno/correspondence/tests/test_ms_http.py`
Expected: `9 passed` (+14 subtests). `test_a_slow_drip_does_not_pass_the_deadline` tarda menos de 3 s.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): cliente HTTPS para Microsoft con destinos fijos, tope y plazo absoluto

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: OAuth, PKCE e `id_token` (⚑D4, ⚑D5, ⚑D13, ⚑D24, ⚑D26)

**Files:**
- Create: `server/suno/correspondence/ms_identity.py`, `server/suno/correspondence/tests/ms_fake.py`, `server/suno/correspondence/tests/test_ms_identity.py`

- [ ] **Step 1: El Microsoft de prueba**

Crear `server/suno/correspondence/tests/ms_fake.py`:

```python
"""Microsoft simulado dentro del proceso, sin red (correspondencia C3, spec 7).

`FakeMicrosoft.transport` reemplaza a `ms_http.default_transport` y contesta lo que contestarían
`login.microsoftonline.com` (tokens y llaves) y `graph.microsoft.com` (`/me`, carpetas,
`messages`, `messages/delta` y `$value`). Firma los `id_token` con una llave RSA de prueba, rota
los tokens de renovación y anota cada petición en `requests`.

Los valores de prueba se arman en el momento para que gitleaks no los confunda con secretos.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlsplit
from zoneinfo import ZoneInfo

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

from suno.correspondence.eml import parse_headers
from suno.correspondence.mail_reader import MessageTooLarge
from suno.correspondence.ms_http import GRAPH_HOST, HttpResponse

from .test_ms_config import APP_ID, APP_KEY

TENANT = "-".join(("a" * 8, "b" * 4, "c" * 4, "d" * 4, "e" * 12))
OID = "-".join(("6" * 8, "7" * 4, "8" * 4, "9" * 4, "0" * 12))
CONSUMERS = "9188040d-6c67-4c5b-b112-36a304b66dad"
KID, CONSUMER_KID = "llave-empresa", "llave-personal"


@cache
def signing_key(name: str) -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class GraphMessage:
    id: str
    raw: bytes
    received: datetime
    conversation: str = "conv-1"
    draft: bool = False
    #: Graph no siempre devuelve las cabeceras de un enviado.
    with_headers: bool = True
    #: Estado de `$value` (p. ej. 403 en un correo protegido, 500 en uno dañado).
    mime_status: int = 200
    extra: dict[str, Any] = field(default_factory=dict)

    def metadata(self) -> dict[str, Any]:
        head = parse_headers(self.raw, tz=ZoneInfo("America/Bogota"))

        def people(found: Any) -> list[dict[str, Any]]:
            return [{"emailAddress": {"name": a.name, "address": a.email}} for a in found]

        data: dict[str, Any] = {
            "id": self.id,
            "conversationId": self.conversation,
            "internetMessageId": head.message_id,
            "subject": head.subject,
            "from": people([head.sender])[0] if head.sender else None,
            "toRecipients": people(head.to),
            "ccRecipients": people(head.cc),
            "bccRecipients": people(head.bcc),
            "receivedDateTime": self.received.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "sentDateTime": (head.sent_at or self.received).isoformat(),
            "isDraft": self.draft,
        }
        if self.with_headers:
            data["internetMessageHeaders"] = [
                {"name": name, "value": value}
                for name, value in (
                    ("In-Reply-To", head.in_reply_to),
                    ("References", " ".join(head.references)),
                )
                if value
            ]
        return {**data, **self.extra}


def reply(status: int, data: Any, headers: dict[str, str] | None = None) -> HttpResponse:
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return HttpResponse(status=status, headers=headers or {}, body=body)


def error(status: int, code: str, headers: dict[str, str] | None = None) -> HttpResponse:
    return reply(status, {"error": {"code": code, "message": "texto de Microsoft"}}, headers)


@dataclass
class FakeMicrosoft:
    tenant: str = TENANT
    oid: str = OID
    mail: str = "obra@constructora.com"
    upn: str = "obra@constructora.com"
    aliases: tuple[str, ...] = ()
    #: Buzones compartidos a los que quien inició sesión tiene acceso.
    shared: set[str] = field(default_factory=set)
    #: `(buzón, carpeta)` → correos. El propio es `me`.
    folders: dict[tuple[str, str], list[GraphMessage]] = field(default_factory=dict)
    page_size: int = 50
    #: Tokens de renovación vigentes.
    valid_refresh: set[str] = field(default_factory=set)
    rotate: bool = True
    #: Cambios sobre las afirmaciones del `id_token`.
    claims: dict[str, Any] = field(default_factory=dict)
    nonce: str = ""
    kid: str = ""
    sign_with: str = ""
    #: Respuestas forzadas: `(parte de la dirección, respuesta)`; se gastan en orden.
    forced: list[tuple[str, HttpResponse]] = field(default_factory=list)
    requests: list[tuple[str, str, dict[str, str], dict[str, str]]] = field(default_factory=list)
    issued: int = 0
    access: set[str] = field(default_factory=set)
    #: Cambios que `delta` devuelve además de los correos nuevos (leído, borrado…).
    noise: list[dict[str, Any]] = field(default_factory=list)
    #: Qué correos se habían entregado al dar cada `deltaLink`.
    marks: dict[str, set[str]] = field(default_factory=dict)

    # --- Para las pruebas ---------------------------------------------------------------

    def add(self, message: GraphMessage, folder: str = "inbox", mailbox: str = "me") -> None:
        self.folders.setdefault((mailbox, folder), []).append(message)

    def force(self, part: str, response: HttpResponse, times: int = 1) -> None:
        self.forced += [(part, response)] * times

    def fail(
        self,
        part: str,
        status: int,
        code: str = "ErrorDePrueba",
        *,
        times: int = 1,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.force(part, error(status, code, headers), times)

    def fail_token(self, code: str, status: int = 400) -> None:
        self.force("/token", reply(status, {"error": code, "error_description": "AADSTS0: texto"}))

    def urls(self, part: str = "") -> list[str]:
        return [unquote(url) for _m, url, _h, _b in self.requests if part in unquote(url)]

    def grant(self) -> str:
        """Un token de renovación vigente, como si la cuenta ya se hubiera conectado."""
        self.issued += 1
        found = f"renueva-{self.issued}"
        self.valid_refresh.add(found)
        return found

    # --- Servidor -----------------------------------------------------------------------

    def transport(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        body: bytes | None,
        limit: int,
        timeout: float,
        deadline: float,
    ) -> HttpResponse:
        form = {k: v[0] for k, v in parse_qs((body or b"").decode()).items()}
        self.requests.append((method, url, dict(headers), form))
        response = self._answer(url, headers, form)
        if len(response.body) > limit:
            raise MessageTooLarge(len(response.body))
        return response

    def _answer(self, url: str, headers: dict[str, str], form: dict[str, str]) -> HttpResponse:
        for index, (part, response) in enumerate(self.forced):
            if part in unquote(url):
                del self.forced[index]
                return response
        parts = urlsplit(url)
        if parts.hostname == GRAPH_HOST:
            return self._graph(parts.path, parts.query, headers)
        if parts.path.endswith("/token"):
            return self._token(form)
        if parts.path.endswith("/keys"):
            return reply(200, self.keys())
        return error(404, "NotFound")

    def keys(self) -> dict[str, Any]:
        found = []
        for kid, tenant in ((KID, "{tenantid}"), (CONSUMER_KID, CONSUMERS)):
            key = json.loads(RSAAlgorithm.to_jwk(signing_key(kid).public_key()))
            issuer = f"https://login.microsoftonline.com/{tenant}/v2.0"
            found.append(
                {"kty": "RSA", "use": "sig", "kid": kid, "n": key["n"], "e": key["e"],
                 "issuer": issuer}
            )  # fmt: skip
        return {"keys": found}

    def id_token(self) -> str:
        now = int(time.time())
        kid = self.kid or (CONSUMER_KID if self.tenant == CONSUMERS else KID)
        claims = {
            "aud": APP_ID, "iss": f"https://login.microsoftonline.com/{self.tenant}/v2.0",
            "iat": now, "nbf": now, "exp": now + 3600, "tid": self.tenant, "oid": self.oid,
            "sub": "sujeto", "nonce": self.nonce, "preferred_username": self.upn, "ver": "2.0",
            **self.claims,
        }  # fmt: skip
        return jwt.encode(
            claims, signing_key(self.sign_with or kid), algorithm="RS256", headers={"kid": kid}
        )

    def _token(self, form: dict[str, str]) -> HttpResponse:
        if form.get("client_id") != APP_ID or form.get("client_secret") != APP_KEY:
            return reply(401, {"error": "invalid_client", "error_codes": [7000215]})
        if form["grant_type"] == "refresh_token":
            if form["refresh_token"] not in self.valid_refresh:
                return reply(400, {"error": "invalid_grant", "error_codes": [700082]})
        elif form.get("code") != "codigo-bueno" or not form.get("code_verifier"):
            return reply(400, {"error": "invalid_grant", "error_codes": [54005]})
        access = f"acceso-{self.issued + 1}"
        self.access.add(access)
        data = {"access_token": access, "expires_in": 3599, "token_type": "Bearer"}
        if self.rotate:
            data["refresh_token"] = self.grant()
        if form["grant_type"] == "authorization_code":
            data["id_token"] = self.id_token()
        return reply(200, data)

    def _graph(self, path: str, query: str, headers: dict[str, str]) -> HttpResponse:
        if headers.get("Authorization", "").removeprefix("Bearer ") not in self.access:
            return error(401, "InvalidAuthenticationToken")
        params = {k: v[0] for k, v in parse_qs(query).items()}
        rest = path.removeprefix("/v1.0/")
        if rest == "me":
            if params.get("$select") == "proxyAddresses":
                return reply(200, {"proxyAddresses": [f"smtp:{a}" for a in self.aliases]})
            return reply(200, {"mail": self.mail, "userPrincipalName": self.upn})
        mailbox = "me"
        if rest.startswith("users/"):
            _users, owner, rest = rest.split("/", 2)
            mailbox = unquote(owner)
            if mailbox not in self.shared:
                return error(403, "ErrorAccessDenied")
        else:
            rest = rest.removeprefix("me/")
        pieces = rest.split("/")
        if pieces[0] == "messages":
            return self._mime(mailbox, unquote(pieces[1]))
        folder = pieces[1]
        if len(pieces) == 2:
            return reply(200, {"id": folder})
        base = f"https://{GRAPH_HOST}{path}"
        found = self.folders.get((mailbox, folder), [])
        if pieces[-1] == "delta":
            return self._delta(base, found, params)
        return self._list(base, found, params)

    def _mime(self, mailbox: str, message_id: str) -> HttpResponse:
        for (box, _folder), messages in self.folders.items():
            for message in messages:
                if box == mailbox and message.id == message_id:
                    if message.mime_status != 200:
                        return error(message.mime_status, "ErrorMime")
                    return reply(200, message.raw)
        return error(404, "ErrorItemNotFound")

    @staticmethod
    def _since(params: dict[str, str]) -> datetime:
        return datetime.fromisoformat(params["$filter"].removeprefix("receivedDateTime ge "))

    def _page(
        self, base: str, rows: list[dict[str, Any]], start: int, last: dict[str, str], tail: str
    ) -> HttpResponse:
        end = start + self.page_size
        data: dict[str, Any] = {"value": rows[start:end]}
        if end < len(rows):
            data["@odata.nextLink"] = f"{base}?$skiptoken={end}.{quote(tail)}"
        else:
            data.update(last)
        return reply(200, data)

    def _list(self, base: str, found: list[GraphMessage], params: dict[str, str]) -> HttpResponse:
        start, since = 0, None
        if "$skiptoken" in params:
            raw_start, raw = params["$skiptoken"].split(".", 1)
            start, since = int(raw_start), datetime.fromisoformat(raw)
        since = since or self._since(params)
        rows = [m.metadata() for m in sorted(found, key=lambda m: m.received)
                if m.received >= since]  # fmt: skip
        return self._page(base, rows, start, {}, since.isoformat())

    def _delta(self, base: str, found: list[GraphMessage], params: dict[str, str]) -> HttpResponse:
        """El `tail` de un `skiptoken` es la marca de donde partió la ronda, o su fecha."""
        start, tail = 0, ""
        if "$skiptoken" in params:
            raw_start, tail = params["$skiptoken"].split(".", 1)
            start = int(raw_start)
        elif "$deltatoken" in params:
            tail = params["$deltatoken"]
        else:
            tail = self._since(params).isoformat()
        if tail in self.marks:
            rows = [m.metadata() for m in found if m.id not in self.marks[tail]] + self.noise
        else:
            since = datetime.fromisoformat(tail)
            rows = [m.metadata() for m in found if m.received >= since]
        mark = f"marca{len(self.marks) + 1}"
        self.marks[mark] = {m.id for m in found}
        last = {"@odata.deltaLink": f"{base}?$deltatoken={mark}"}
        return self._page(base, rows, start, last, tail)
```

- [ ] **Step 2: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_identity.py`:

```python
"""Correspondencia C3, spec 2.2: permisos pedidos, PKCE, cambio del código y validación del
`id_token` (firma, emisor, emisor de la llave, destinatario, vencimiento y `nonce`)."""

from __future__ import annotations

import base64
import hashlib
import time
import unittest
from typing import Any
from urllib.parse import parse_qs, urlsplit

import jwt

from suno.correspondence.mail_reader import NETWORK, PROTOCOL, ReaderError
from suno.correspondence.mail_secrets import Secret
from suno.correspondence.ms_config import MicrosoftConfig
from suno.correspondence.ms_http import MicrosoftHttp
from suno.correspondence.ms_identity import (
    APP,
    PERMISSION,
    admin_consent_url,
    authorize_url,
    exchange_code,
    new_verifier,
    refresh_tokens,
    validate_id_token,
)
from suno.correspondence.ms_throttle import THROTTLED

from .ms_fake import (
    CONSUMER_KID,
    CONSUMERS,
    KID,
    OID,
    TENANT,
    FakeMicrosoft,
    reply,
    signing_key,
)
from .test_ms_config import APP_ID, APP_KEY, ORIGIN

CONFIG = MicrosoftConfig(client_id=APP_ID, client_secret=Secret(APP_KEY), origin=ORIGIN)
NONCE = "nonce-de-prueba"
VERIFIER = "v" * 43


def query(url: str) -> dict[str, str]:
    return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}


class AuthorizeTests(unittest.TestCase):
    def test_the_request(self) -> None:
        verifier = new_verifier()
        url = authorize_url(CONFIG, shared=False, state="s", nonce="n", verifier=verifier)
        self.assertTrue(
            url.startswith("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?")
        )
        sent = query(url)
        digest = hashlib.sha256(verifier.encode()).digest()
        self.assertEqual(
            sent["code_challenge"], base64.urlsafe_b64encode(digest).decode().rstrip("=")
        )
        self.assertEqual(
            (sent["code_challenge_method"], sent["prompt"], sent["response_mode"]),
            ("S256", "select_account", "query"),
        )
        self.assertEqual(
            sent["redirect_uri"], f"{ORIGIN}/plataforma/correspondencia/microsoft/retorno/"
        )
        self.assertNotIn(verifier, url)
        self.assertTrue(43 <= len(verifier) <= 128)

    def test_only_read_scopes_and_shared_only_when_needed(self) -> None:
        own = query(authorize_url(CONFIG, shared=False, state="s", nonce="n", verifier=VERIFIER))
        shared = query(authorize_url(CONFIG, shared=True, state="s", nonce="n", verifier=VERIFIER))
        self.assertEqual(
            own["scope"].split(),
            ["openid", "profile", "email", "offline_access", "User.Read", "Mail.Read"],
        )
        self.assertEqual(
            set(shared["scope"].split()) - set(own["scope"].split()), {"Mail.Read.Shared"}
        )
        for scope in (own["scope"], shared["scope"]):
            self.assertNotIn("Write", scope)
            self.assertNotIn("Send", scope)

    def test_admin_link(self) -> None:
        url = admin_consent_url(CONFIG, shared=True)
        self.assertTrue(
            url.startswith("https://login.microsoftonline.com/organizations/v2.0/adminconsent?")
        )
        self.assertIn("Mail.Read.Shared", query(url)["scope"])
        self.assertIn(f"/{TENANT}/", admin_consent_url(CONFIG, shared=False, tenant_id=TENANT))
        for bad in (CONSUMERS, "../x", ""):
            self.assertIn("/organizations/", admin_consent_url(CONFIG, shared=False, tenant_id=bad))


class IdentityTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.ms = FakeMicrosoft(nonce=NONCE)
        self.http = MicrosoftHttp(
            timeout=1, deadline=time.monotonic() + 60, transport=self.ms.transport
        )


class TokenTests(IdentityTestCase):
    def refresh(self, value: str = "el-token") -> Any:
        return refresh_tokens(self.http, CONFIG, refresh=value, shared=False)

    def test_exchange_and_refresh(self) -> None:
        tokens = exchange_code(
            self.http, CONFIG, code="codigo-bueno", verifier=VERIFIER, shared=False
        )
        sent = self.ms.requests[0][3]
        self.assertEqual(sent["redirect_uri"], CONFIG.redirect_uri)
        self.assertEqual(sent["code_verifier"], VERIFIER)
        self.assertNotIn(str(tokens.refresh), repr(tokens))
        self.assertNotEqual(self.refresh(tokens.refresh).refresh, tokens.refresh)

    def test_errors_by_code(self) -> None:
        cases = {
            "invalid_grant": PERMISSION,
            "interaction_required": PERMISSION,
            "consent_required": PERMISSION,
            "unauthorized_client": PERMISSION,
            "invalid_client": APP,
            "temporarily_unavailable": NETWORK,
            "invalid_scope": PROTOCOL,
        }
        for code, kind in cases.items():
            self.ms.fail_token(code)
            with (
                self.subTest(code=code),
                self.assertLogs("suno.correspondence.ms_identity") as logs,
                self.assertRaises(ReaderError) as caught,
            ):
                self.refresh()
            self.assertEqual((caught.exception.kind, caught.exception.code), (kind, code))
            self.assertNotIn("AADSTS", caught.exception.message)
            self.assertNotIn("el-token", "".join(logs.output))
            self.assertNotIn(APP_KEY, "".join(logs.output))

    def test_throttled_and_down(self) -> None:
        self.ms.force("/token", reply(429, {}, {"retry-after": "90"}))
        with self.assertLogs("suno"), self.assertRaises(ReaderError) as caught:
            self.refresh()
        self.assertEqual(caught.exception.kind, THROTTLED)
        self.assertEqual(getattr(caught.exception.retry_after, "seconds", 0), 90)
        self.ms.force("/token", reply(502, b"<html>"))
        with self.assertLogs("suno"), self.assertRaises(ReaderError) as caught:
            self.refresh()
        self.assertEqual(caught.exception.kind, NETWORK)


class IdTokenTests(IdentityTestCase):
    def check(self, raw: str | None = None) -> Any:
        token = self.ms.id_token() if raw is None else raw
        return validate_id_token(self.http, CONFIG, id_token=token, nonce=NONCE)

    def rejects(self, raw: str | None = None) -> None:
        with self.assertRaises(ReaderError) as caught:
            self.check(raw)
        self.assertEqual(caught.exception.code, "id_token")

    def test_company_and_personal_accounts(self) -> None:
        found = self.check()
        self.assertEqual((found.tenant_id, found.user_id), (TENANT, OID))
        self.ms.tenant = CONSUMERS
        self.assertEqual(self.check().tenant_id, CONSUMERS)

    def test_wrong_claims(self) -> None:
        login = "https://login.microsoftonline.com"
        cases: dict[str, dict[str, Any]] = {
            "nonce": {"nonce": "otro"},
            "destinatario": {"aud": "otra-app"},
            "vencido": {"exp": int(time.time()) - 600},
            "emisor de otro sitio": {"iss": "https://atacante.com/v2.0"},
            "emisor de otra organización": {"iss": f"{login}/{CONSUMERS}/v2.0"},
            "tid que no es un GUID": {"tid": "x/../y", "iss": f"{login}/x/../y/v2.0"},
            "oid que no es un GUID": {"oid": "admin"},
        }
        for name, claims in cases.items():
            with self.subTest(name=name):
                self.ms.claims = claims
                self.rejects()

    def test_missing_claims(self) -> None:
        for name in ("nonce", "tid", "oid", "exp"):
            claims = jwt.decode(self.ms.id_token(), options={"verify_signature": False})
            del claims[name]
            raw = jwt.encode(claims, signing_key(KID), algorithm="RS256", headers={"kid": KID})
            with self.subTest(name=name):
                self.rejects(raw)

    def test_a_wrong_signature(self) -> None:
        self.ms.sign_with = "otra"
        self.rejects()

    def test_the_personal_key_cannot_sign_for_a_company(self) -> None:
        """El emisor de la llave: la de las cuentas personales solo vale para ellas."""
        self.ms.kid = CONSUMER_KID
        self.rejects()

    def test_unknown_key_other_algorithm_and_garbage(self) -> None:
        self.ms.kid = "desconocida"
        self.rejects()
        symmetric = jwt.encode({"nonce": NONCE}, "k" * 32, algorithm="HS256", headers={"kid": KID})
        unsigned = jwt.encode({"nonce": NONCE}, "", algorithm="none", headers={"kid": KID})
        for raw in (symmetric, unsigned, "basura", ""):
            with self.subTest(raw=raw[:10]):
                self.rejects(raw)
```

- [ ] **Step 3: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_identity.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.ms_identity'`.

- [ ] **Step 4: Implementar**

Crear `server/suno/correspondence/ms_identity.py`:

```python
"""OAuth y OpenID Connect con Microsoft (correspondencia C3, spec 2.2 y 2.3).

- Código de autorización con PKCE (S256), `state` y `nonce`, contra `…/common` (empresa y
  cuentas personales).
- Permisos delegados y **solo de lectura**. `Mail.Read.Shared` se pide únicamente en un buzón
  compartido.
- El `id_token` se valida como pide Microsoft para una app multitenant con los metadatos de
  `common`: firma RS256 con una llave publicada, destinatario, vencimiento, `nonce`, `tid` que es
  un GUID, emisor `https://login.microsoftonline.com/{tid}/v2.0` exacto, y **emisor de la llave**:
  la de las cuentas personales no puede firmar por una empresa.
- Los errores se deciden por el campo `error` de la respuesta, nunca por su texto (Microsoft lo
  pide). El texto no se guarda ni se muestra.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import urlencode

import jwt

from .mail_reader import NETWORK, PROTOCOL, ReaderError
from .mail_secrets import Secret
from .ms_config import MicrosoftConfig
from .ms_http import LOGIN_HOST, UNEXPECTED, HttpResponse, MicrosoftHttp, json_object
from .ms_throttle import DOWN, THROTTLED, TRY_LATER, retry_after

__all__ = [
    "APP",
    "APP_UNAVAILABLE",
    "CONSUMERS",
    "PERMISSION",
    "PERMISSION_LOST",
    "Claims",
    "Tokens",
    "admin_consent_url",
    "authorize_url",
    "exchange_code",
    "new_verifier",
    "refresh_tokens",
    "scopes",
    "validate_id_token",
]

logger = logging.getLogger(__name__)

#: Tipos de falla propios de Microsoft (se suman a los de `mail_reader`).
PERMISSION = "permission"
APP = "app"
PERMISSION_LOST = "Microsoft retiró el permiso: vuelve a conectar la cuenta."
APP_UNAVAILABLE = "La conexión con Microsoft no está disponible."

AUTHORITY = f"https://{LOGIN_HOST}"
TOKEN_URL = f"{AUTHORITY}/common/oauth2/v2.0/token"
AUTHORIZE_URL = f"{AUTHORITY}/common/oauth2/v2.0/authorize"
KEYS_URL = f"{AUTHORITY}/common/discovery/v2.0/keys"
#: Organización (`tid`) de todas las cuentas personales de Microsoft.
CONSUMERS = "9188040d-6c67-4c5b-b112-36a304b66dad"

BASE_SCOPES = ("openid", "profile", "email", "offline_access", "User.Read", "Mail.Read")
SHARED_SCOPE = "Mail.Read.Shared"
#: Errores del servidor de tokens que solo se arreglan conectando otra vez. `unauthorized_client`:
#: el administrador quitó la app de su organización (AADSTS700016).
_RECONNECT = frozenset(
    {
        "access_denied",
        "consent_required",
        "interaction_required",
        "invalid_grant",
        "login_required",
        "unauthorized_client",
    }
)
_TEMPORARY = frozenset({"temporarily_unavailable", "server_error"})
_GUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
_CODE = re.compile(r"^[A-Za-z0-9_.]{1,64}$")
LEEWAY = timedelta(seconds=60)


@dataclass(frozen=True)
class Tokens:
    access: Secret
    #: Vacío si Microsoft no entregó uno nuevo.
    refresh: Secret
    id_token: Secret = field(default=Secret(""))


@dataclass(frozen=True)
class Claims:
    tenant_id: str
    user_id: str


def scopes(shared: bool) -> str:
    return " ".join((*BASE_SCOPES, SHARED_SCOPE) if shared else BASE_SCOPES)


def new_verifier() -> Secret:
    """`code_verifier` de PKCE: 86 caracteres aleatorios (RFC 7636 admite de 43 a 128)."""
    return Secret(secrets.token_urlsafe(64))


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def authorize_url(
    config: MicrosoftConfig, *, shared: bool, state: str, nonce: str, verifier: str
) -> str:
    query = {
        "client_id": config.client_id,
        "response_type": "code",
        "redirect_uri": config.redirect_uri,
        # Por la consulta y no con `form_post`: un `POST` desde otro sitio no trae la cookie de
        # sesión (`SameSite=Lax`) y sin ella no se puede comprobar la sesión.
        "response_mode": "query",
        "scope": scopes(shared),
        "state": state,
        "nonce": nonce,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def admin_consent_url(config: MicrosoftConfig, *, shared: bool, tenant_id: str = "") -> str:
    """El enlace para el administrador de Microsoft 365. Sin organización conocida se usa
    `organizations` (Microsoft no admite `common` aquí)."""
    tenant = tenant_id if _GUID.match(tenant_id) and tenant_id != CONSUMERS else "organizations"
    query = {
        "client_id": config.client_id,
        "scope": scopes(shared),
        "redirect_uri": config.admin_redirect_uri,
    }
    return f"{AUTHORITY}/{tenant}/v2.0/adminconsent?{urlencode(query)}"


def _token_error(response: HttpResponse) -> ReaderError:
    data = json_object(response)
    raw = str(data.get("error") or "")
    code = raw if _CODE.match(raw) else ""
    numbers = [n for n in data.get("error_codes") or () if isinstance(n, int)][:5]
    # Solo el código y los números de Microsoft: ni el texto ni lo que se envió.
    logger.warning(
        "Microsoft rechazó la petición de acceso: %s %s %s", response.status, code, numbers
    )
    if response.status == 429:
        return ReaderError(
            THROTTLED, TRY_LATER, retry_after=retry_after(response.headers), code=code
        )
    if code == "invalid_client":
        return ReaderError(APP, APP_UNAVAILABLE, code=code)
    if code in _RECONNECT:
        return ReaderError(PERMISSION, PERMISSION_LOST, code=code)
    if code in _TEMPORARY or response.status >= 500:
        return ReaderError(NETWORK, DOWN, retry_after=retry_after(response.headers), code=code)
    return ReaderError(PROTOCOL, UNEXPECTED, code=code)


def _ask(http: MicrosoftHttp, config: MicrosoftConfig, values: dict[str, str]) -> Tokens:
    response = http.post_form(
        TOKEN_URL,
        {"client_id": config.client_id, "client_secret": str(config.client_secret), **values},
    )
    if response.status != 200:
        raise _token_error(response)
    data = json_object(response)
    access, refresh = data.get("access_token"), data.get("refresh_token") or ""
    id_token = data.get("id_token") or ""
    if not isinstance(access, str) or not access or not isinstance(refresh, str):
        raise ReaderError(PROTOCOL, UNEXPECTED)
    return Tokens(Secret(access), Secret(refresh), Secret(str(id_token)))


def exchange_code(
    http: MicrosoftHttp, config: MicrosoftConfig, *, code: str, verifier: str, shared: bool
) -> Tokens:
    return _ask(
        http,
        config,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": config.redirect_uri,
            "code_verifier": verifier,
            "scope": scopes(shared),
        },
    )


def refresh_tokens(
    http: MicrosoftHttp, config: MicrosoftConfig, *, refresh: str, shared: bool
) -> Tokens:
    return _ask(
        http,
        config,
        {"grant_type": "refresh_token", "refresh_token": refresh, "scope": scopes(shared)},
    )


def _signing_key(http: MicrosoftHttp, kid: str) -> dict[str, Any]:
    """Las llaves se piden en cada conexión: son pocas al año y así una rotación no estorba."""
    response = http.request("GET", KEYS_URL, headers={"Accept": "application/json"})
    if response.status != 200:
        raise ReaderError(NETWORK, DOWN)
    keys = json_object(response).get("keys")
    for key in keys if isinstance(keys, list) else []:
        if isinstance(key, dict) and key.get("kid") == kid and key.get("kty") == "RSA":
            return key
    raise ReaderError(PROTOCOL, UNEXPECTED, code="id_token")


def validate_id_token(
    http: MicrosoftHttp, config: MicrosoftConfig, *, id_token: str, nonce: str
) -> Claims:
    rejected = ReaderError(PROTOCOL, UNEXPECTED, code="id_token")
    try:
        header = jwt.get_unverified_header(id_token)
        kid = header.get("kid")
        if header.get("alg") != "RS256" or not isinstance(kid, str):
            raise rejected
        key = _signing_key(http, kid)
        claims = jwt.decode(
            id_token,
            key=jwt.PyJWK(key, algorithm="RS256").key,
            algorithms=["RS256"],
            audience=config.client_id,
            leeway=LEEWAY,
            options={"require": ["aud", "exp", "iat", "iss", "nonce", "oid", "tid"]},
        )
    except jwt.PyJWTError as exc:
        raise rejected from exc
    tenant, user = str(claims["tid"]).lower(), str(claims["oid"]).lower()
    issuer = f"{AUTHORITY}/{tenant}/v2.0"
    key_issuer = str(key.get("issuer") or "").replace("{tenantid}", tenant)
    valid = (
        _GUID.match(tenant)
        and _GUID.match(user)
        and claims["iss"] == issuer
        and key_issuer == issuer
        and hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode())
    )
    if not valid:
        raise rejected
    return Claims(tenant_id=tenant, user_id=user)
```

- [ ] **Step 5: Correrla, con las de las Tasks 2 y 3**

Run: `RUN suno/correspondence/tests/test_ms_config.py suno/correspondence/tests/test_ms_http.py suno/correspondence/tests/test_ms_identity.py`
Expected: `26 passed` (+55 subtests).

- [ ] **Step 6: Comprobar que las pruebas atrapan lo que dicen** (sin commit)

Quitar temporalmente la comparación `key_issuer == issuer` de `validate_id_token`: debe fallar `test_the_personal_key_cannot_sign_for_a_company`. Quitar `and claims["iss"] == issuer`: debe fallar `test_wrong_claims` ("emisor de otra organización"). Deshacer los dos cambios.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): OAuth con PKCE y validación del id_token de Microsoft

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Modelos y migración `0037` (⚑D15, ⚑D16)

**Files:**
- Modify: `server/suno/core/models/mail.py`, `server/suno/core/models/__init__.py`, `server/suno/core/audit.py`, `server/suno/core/admin.py`
- Create: `server/suno/core/migrations/0037_mail_microsoft.py`, `server/suno/core/tests/test_mail_microsoft_migration.py`, `server/suno/correspondence/tests/test_ms_models.py`

- [ ] **Step 1: Las pruebas que fallan**

Crear `server/suno/correspondence/tests/test_ms_models.py`:

```python
"""Correspondencia C3, spec 1: las restricciones de la BD para Microsoft."""

from __future__ import annotations

import unittest
from datetime import timedelta
from typing import Any

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.core.models import MailMessage, MailOAuthFlow
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .mail_factories import inbox_message, mail_world, make_account, with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MICROSOFT: dict[str, Any] = {
    "provider": "microsoft",
    "host": "",
    "port": None,
    "security": "",
    "username": "",
    "password": "",
}


@skip_without_db
class MicrosoftConstraintTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()

    def rejects(self, function: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            function()

    def test_the_server_is_for_imap_only(self) -> None:
        corr = self.w.corr
        make_account(corr, address="a@empresa.com", **MICROSOFT)
        extra: tuple[dict[str, Any], ...] = (
            {"host": "x.co"}, {"port": 993}, {"security": "ssl"}, {"username": "x"},
        )  # fmt: skip
        for change in extra:
            values = {**MICROSOFT, **change}
            with self.subTest(change=change):
                self.rejects(lambda v=values: make_account(corr, address="b@empresa.com", **v))
        missing: tuple[dict[str, Any], ...] = (
            {"host": ""}, {"port": None}, {"security": ""}, {"username": ""},
        )  # fmt: skip
        for change in missing:
            with self.subTest(imap=change):
                self.rejects(lambda c=change: make_account(corr, address="c@empresa.com", **c))

    def test_microsoft_fields_stay_empty_in_imap(self) -> None:
        for change in (
            {"is_shared": True},
            {"ms_user_id": "x"},
            {"ms_username": "x@x.co"},
            {"connected_at": timezone.now()},
            {"status": "pending", "password": ""},
        ):
            with self.subTest(change=change):
                self.rejects(
                    lambda c=change: make_account(self.w.corr, address="d@empresa.com", **c)
                )

    def test_pending_has_no_token(self) -> None:
        values = {**MICROSOFT, "status": "pending"}
        make_account(self.w.corr, address="e@empresa.com", **values)
        self.rejects(
            lambda: make_account(
                self.w.corr, address="f@empresa.com", **{**values, "secret": b"token"}
            )
        )

    def test_exactly_one_identity_per_message(self) -> None:
        corr, account = self.w.corr, self.w.account
        graph = {"uid": None, "uidvalidity": None, "external_id": "AAk1"}
        inbox_message(corr, account, **graph)
        self.rejects(lambda: inbox_message(corr, account, **graph))  # el mismo id
        inbox_message(corr, account, **{**graph, "external_id": "aak1"})  # distingue mayúsculas
        self.rejects(lambda: inbox_message(corr, account, external_id="AAk2"))  # las dos
        self.rejects(lambda: inbox_message(corr, account, uid=None, uidvalidity=None))  # ninguna
        self.rejects(lambda: inbox_message(corr, account, uid=None))
        self.assertEqual(MailMessage.objects.count(), 2)

    def test_the_flow(self) -> None:
        now = timezone.now()
        values: dict[str, Any] = {
            "org": self.w.corr.org, "account": self.w.account, "user": self.w.corr.admin,
            "state_hash": "a" * 64, "session_hash": "b" * 64, "code_verifier": b"x", "nonce": "n",
            "created_at": now, "expires_at": now + timedelta(minutes=10),
        }  # fmt: skip
        MailOAuthFlow.objects.create(**values)
        self.rejects(lambda: MailOAuthFlow.objects.create(**values))  # el mismo `state`
        for change in (
            {"expires_at": now},
            {"result": "otro"},
            {"used_at": now},  # usado y con el `code_verifier` guardado
        ):
            with self.subTest(change=change):
                self.rejects(
                    lambda c=change: MailOAuthFlow.objects.create(
                        **{**values, "state_hash": "c" * 64, **c}
                    )
                )
```

Crear `server/suno/core/tests/test_mail_microsoft_migration.py`:

```python
"""La migración 0037 (correspondencia C3) se deshace y se vuelve a aplicar **con filas de
Microsoft**: los correos quedan, la cuenta queda desactivada y sin token."""

from __future__ import annotations

import unittest

from django.db import connection
from django.utils import timezone

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, columns, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0036_mail_ingest")]
AFTER = [("core", "0037_mail_microsoft")]


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class MailMicrosoftMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0037"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_up_down_and_up_again_with_microsoft_rows(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        user = old.get_model("core", "AppUser").objects.create(
            username="admin", password="x", org=org
        )
        now = timezone.now()
        imap = old.get_model("core", "MailAccount").objects.create(
            org=org, address="obra@constructora.com", provider="gmail", host="imap.gmail.com",
            username="obra@constructora.com", mode="dedicated", since="2026-03-01", secret=b"x",
            created_by=user,
        )  # fmt: skip
        values = {"folder_role": "inbox", "outcome": "inbox", "reason": "none", "received_at": now}
        old.get_model("core", "MailMessage").objects.create(
            org=org, account=imap, uid=7, uidvalidity=3, folder_name="INBOX", **values
        )

        new = migrate_to(AFTER)
        self.assertIn("mail_oauth_flow", tables())
        accounts = new.get_model("core", "MailAccount").objects
        microsoft = accounts.create(
            org_id=org.pk, address="correo@empresa.com", provider="microsoft", port=None,
            security="", mode="dedicated", since="2026-03-01", secret=b"token", is_shared=True,
            ms_tenant_id="t", ms_user_id="u", ms_username="ana@empresa.com", connected_at=now,
            connected_by_id=user.pk, created_by_id=user.pk,
        )  # fmt: skip
        pending = accounts.create(
            org_id=org.pk, address="nueva@empresa.com", provider="microsoft", port=None,
            security="", mode="dedicated", since="2026-03-01", status="pending",
            created_by_id=user.pk,
        )  # fmt: skip
        for number in (1, 2):
            new.get_model("core", "MailMessage").objects.create(
                org_id=org.pk, account_id=microsoft.pk, external_id=f"AAk{number}",
                conversation_id="c", folder_name="inbox", message_id=f"<{number}@x>", **values,
            )  # fmt: skip
        new.get_model("core", "MailFolderCursor").objects.create(
            org_id=org.pk, account_id=microsoft.pk, role="inbox", name="inbox", delta_link="x"
        )

        back = migrate_to(BEFORE)
        self.assertNotIn("mail_oauth_flow", tables())
        self.assertNotIn("external_id", columns("mail_message"))
        for pk in (microsoft.pk, pending.pk):
            account = back.get_model("core", "MailAccount").objects.get(pk=pk)
            self.assertEqual(
                (account.provider, account.status, bytes(account.secret), account.username),
                ("other", "disabled", b"", account.address),
            )
        messages = back.get_model("core", "MailMessage").objects
        self.assertEqual(
            sorted(messages.filter(account_id=microsoft.pk).values_list("uid", flat=True)), [1, 2]
        )
        kept = messages.get(account_id=imap.pk)
        self.assertEqual((kept.uid, kept.uidvalidity, kept.folder_name), (7, 3, "INBOX"))
        self.assertFalse(
            back.get_model("core", "MailFolderCursor")
            .objects.filter(account_id=microsoft.pk)
            .exists()
        )
        untouched = back.get_model("core", "MailAccount").objects.get(pk=imap.pk)
        self.assertEqual((untouched.status, bytes(untouched.secret)), ("active", b"x"))

        again = migrate_to(AFTER)
        self.assertEqual(again.get_model("core", "MailMessage").objects.count(), 3)
        # La versión anterior inserta sin conocer las columnas nuevas (despliegue y rollback).
        old_message = back.get_model("core", "MailMessage")
        old_message.objects.create(
            org_id=org.pk, account_id=imap.pk, uid=8, uidvalidity=3, folder_name="INBOX", **values
        )
        old_account = back.get_model("core", "MailAccount")
        old_account.objects.create(
            org_id=org.pk, address="tercera@constructora.com", provider="gmail",
            host="imap.gmail.com", username="tercera@constructora.com", mode="dedicated",
            since="2026-03-01", created_by_id=user.pk,
        )  # fmt: skip
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_ms_models.py`
Expected: FAIL con `ImportError: cannot import name 'MailOAuthFlow'`.

- [ ] **Step 3: Los modelos**

Cambios en `server/suno/core/models/mail.py` (`git apply`):

```diff
--- a/server/suno/core/models/mail.py
+++ b/server/suno/core/models/mail.py
@@ -8,6 +8,11 @@
   segura con dos cuentas leyendo a la vez el mismo correo (⚑D5).
 - `MailRule.priority` es única por organización y **diferida**: así se intercambian dos
   prioridades dentro de una transacción (⚑D19).
+
+Pieza C3 (Microsoft 365 y Outlook): `provider = microsoft` usa OAuth en lugar de servidor, usuario
+y contraseña. `MailAccount.secret` guarda entonces el token de renovación, cifrado igual. Los
+`CHECK` exigen los datos de IMAP solo en IMAP, y una sola identidad por correo: UID o
+`external_id`.
 """
 
 from __future__ import annotations
@@ -28,6 +33,7 @@
     GMAIL = "gmail", "Gmail"
     WORKSPACE = "workspace", "Google Workspace"
     OTHER = "other", "Otro servidor IMAP"
+    MICROSOFT = "microsoft", "Microsoft 365 / Outlook"
 
 
 class MailSecurity(models.TextChoices):
@@ -41,12 +47,28 @@
 
 
 class MailAccountStatus(models.TextChoices):
+    #: Solo Microsoft: la cuenta existe y nadie la ha autorizado todavía.
+    PENDING = "pending", "Sin conectar"
     ACTIVE = "active", "Activa"
     ERROR = "error", "Con error"
     PAUSED = "paused", "En pausa"
     DISABLED = "disabled", "Desactivada"
 
 
+class MailOAuthResult(models.TextChoices):
+    """En qué terminó una conexión con Microsoft (los textos están en `ms_views`)."""
+
+    CONNECTED = "connected", "Conectada"
+    WRONG_ACCOUNT = "wrong_account", "Otra cuenta"
+    NO_MAILBOX = "no_mailbox", "Sin acceso al buzón"
+    ADMIN = "admin", "Falta el administrador"
+    CANCELLED = "cancelled", "Cancelada"
+    CHANGED = "changed", "La cuenta cambió"
+    FORBIDDEN = "forbidden", "Sin permiso en SUNO"
+    UNAVAILABLE = "unavailable", "Microsoft no disponible"
+    FAILED = "failed", "Falló"
+
+
 class MailFolderRole(models.TextChoices):
     INBOX = "inbox", "Recibidos"
     SENT = "sent", "Enviados"
@@ -98,15 +120,33 @@
     provider = models.CharField(
         max_length=12, choices=MailProvider.choices, verbose_name="proveedor"
     )
-    host = models.CharField(max_length=253, verbose_name="servidor IMAP")
-    port = models.PositiveSmallIntegerField(default=993, verbose_name="puerto")
+    #: Servidor, puerto, seguridad y usuario: obligatorios en IMAP y vacíos en Microsoft.
+    host = models.CharField(max_length=253, blank=True, verbose_name="servidor IMAP")
+    port = models.PositiveSmallIntegerField(
+        null=True, blank=True, default=993, verbose_name="puerto"
+    )
     security = models.CharField(
-        max_length=10, choices=MailSecurity.choices, default=MailSecurity.SSL
+        max_length=10, blank=True, choices=MailSecurity.choices, default=MailSecurity.SSL
     )
-    username = models.CharField(max_length=254, verbose_name="usuario")
-    #: Contraseña cifrada (`mail_secrets.encrypt_secret`). Vacía: no hay contraseña guardada
-    #: (por ejemplo, tras desactivar la cuenta, ⚑D12).
+    username = models.CharField(max_length=254, blank=True, verbose_name="usuario")
+    #: Contraseña (IMAP) o token de renovación (Microsoft), cifrado
+    #: (`mail_secrets.encrypt_secret`). Vacío: no hay credencial guardada (por ejemplo, tras
+    #: desactivar la cuenta, ⚑D12).
     secret = models.BinaryField(default=b"", editable=False)
+    #: Microsoft: el buzón es compartido; lo lee la persona que conectó la cuenta.
+    #: Con `db_default` (aquí y en las columnas nuevas de abajo): la versión anterior, que no las
+    #: conoce, sigue pudiendo insertar filas durante el despliegue o tras un rollback (ADR-0025).
+    is_shared = models.BooleanField(
+        default=False, db_default=False, verbose_name="buzón compartido"
+    )
+    #: Identidad estable de quien autorizó (`tid` y `oid`) y su correo, solo para mostrarlo.
+    ms_tenant_id = models.CharField(max_length=36, blank=True, editable=False, db_default="")
+    ms_user_id = models.CharField(max_length=36, blank=True, editable=False, db_default="")
+    ms_username = models.CharField(
+        max_length=254, blank=True, db_default="", verbose_name="conectada por"
+    )
+    connected_at = models.DateTimeField(null=True, blank=True)
+    connected_by = _author("conectó", null=True)
     mode = models.CharField(max_length=10, choices=MailMode.choices, verbose_name="modo")
     default_project = models.ForeignKey(
         "core.Project",
@@ -150,19 +190,45 @@
             models.CheckConstraint(
                 condition=Q(address=Lower("address")), name="mail_account_address_lower"
             ),
+            # IMAP con todos sus datos; Microsoft sin ninguno.
             models.CheckConstraint(
-                condition=Q(security="ssl", port=993) | Q(security="starttls", port=143),
-                name="mail_account_port_security",
+                condition=Q(
+                    ~Q(provider="microsoft"),
+                    ~Q(host=""),
+                    ~Q(username=""),
+                    # Explícito: con el puerto nulo, la comparación de abajo da NULL y pasaría.
+                    Q(port__isnull=False),
+                    Q(security="ssl", port=993) | Q(security="starttls", port=143),
+                )
+                | Q(provider="microsoft", host="", port__isnull=True, security="", username=""),
+                name="mail_account_server",
             ),
             models.CheckConstraint(
-                condition=Q(provider__in=["hostinger", "gmail", "workspace", "other"]),
+                condition=Q(provider__in=["hostinger", "gmail", "workspace", "other", "microsoft"]),
                 name="mail_account_provider",
             ),
+            # Lo propio de Microsoft queda vacío en las demás, y `pending` no guarda token.
+            models.CheckConstraint(
+                condition=Q(provider="microsoft")
+                | Q(
+                    is_shared=False,
+                    ms_tenant_id="",
+                    ms_user_id="",
+                    ms_username="",
+                    connected_at__isnull=True,
+                    connected_by__isnull=True,
+                ),
+                name="mail_account_microsoft_only",
+            ),
+            models.CheckConstraint(
+                condition=~Q(status="pending") | Q(provider="microsoft", secret=b""),
+                name="mail_account_pending",
+            ),
             models.CheckConstraint(
                 condition=Q(mode__in=["dedicated", "personal"]), name="mail_account_mode"
             ),
             models.CheckConstraint(
-                condition=Q(status__in=["active", "error", "paused", "disabled"]),
+                condition=Q(status__in=["pending", "active", "error", "paused", "disabled"]),
                 name="mail_account_status",
             ),
         ]
@@ -170,9 +236,66 @@
     def __str__(self) -> str:
         return self.address
 
+    @property
+    def is_microsoft(self) -> bool:
+        return self.provider == MailProvider.MICROSOFT
+
+
+class MailOAuthFlow(OrgScopedModel):
+    """Una conexión con Microsoft en curso (C3, spec 1.4). Vence a los 10 minutos y sirve una
+    sola vez. Del `state` y de la sesión solo se guarda la huella; el `code_verifier` va cifrado
+    y se borra al usarlo. `security.purge_logs` borra las filas de más de un día."""
+
+    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
+    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="oauth_flows")
+    user = models.ForeignKey("core.AppUser", on_delete=models.CASCADE, related_name="+")
+    state_hash = models.CharField(max_length=64, unique=True)
+    session_hash = models.CharField(max_length=64)
+    code_verifier = models.BinaryField(default=b"", editable=False)
+    nonce = models.CharField(max_length=64)
+    created_at = models.DateTimeField()
+    expires_at = models.DateTimeField()
+    used_at = models.DateTimeField(null=True, blank=True)
+    #: Vacío hasta que Microsoft devuelve al usuario.
+    result = models.CharField(max_length=16, blank=True, choices=MailOAuthResult.choices)
+
+    class Meta:
+        db_table = "mail_oauth_flow"
+        constraints = [
+            models.CheckConstraint(
+                condition=Q(
+                    result__in=[
+                        "",
+                        "connected",
+                        "wrong_account",
+                        "no_mailbox",
+                        "admin",
+                        "cancelled",
+                        "changed",
+                        "forbidden",
+                        "unavailable",
+                        "failed",
+                    ]
+                ),
+                name="mail_oauth_flow_result",
+            ),
+            models.CheckConstraint(
+                condition=Q(expires_at__gt=F("created_at")), name="mail_oauth_flow_expires"
+            ),
+            models.CheckConstraint(
+                condition=Q(used_at__isnull=True) | Q(code_verifier=b""),
+                name="mail_oauth_flow_used_clean",
+            ),
+        ]
+        indexes = [models.Index(fields=["org", "created_at"], name="mail_oauth_flow_created_idx")]
+
 
 class MailFolderCursor(OrgScopedModel):
-    """Hasta dónde se leyó una carpeta (spec 1.2)."""
+    """Hasta dónde se leyó una carpeta (spec 1.2).
+
+    IMAP usa `uidvalidity` y `last_uid`. Microsoft usa `read_from` (lo recibido antes de esa hora
+    ya se leyó) y `delta_link` (la dirección con la que sigue `messages/delta`; vacía mientras se
+    lee lo anterior)."""
 
     id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
     account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="cursors")
@@ -181,6 +304,8 @@
     name = models.CharField(max_length=300)
     uidvalidity = models.BigIntegerField(null=True, blank=True)
     last_uid = models.BigIntegerField(default=0)
+    delta_link = models.TextField(blank=True, default="", db_default="")
+    read_from = models.DateTimeField(null=True, blank=True)
 
     class Meta:
         db_table = "mail_folder_cursor"
@@ -282,8 +407,12 @@
     #: Nombre real de la carpeta al leerlo: con el UIDVALIDITY y el UID identifica el correo en
     #: el servidor (dos carpetas de enviados pueden compartir UIDVALIDITY; revisión de C2).
     folder_name = models.CharField(max_length=300, default="")
-    uid = models.BigIntegerField()
-    uidvalidity = models.BigIntegerField()
+    uid = models.BigIntegerField(null=True, blank=True)
+    uidvalidity = models.BigIntegerField(null=True, blank=True)
+    #: Id inmutable de Microsoft Graph; vacío en IMAP. Distingue mayúsculas.
+    external_id = models.CharField(max_length=1024, blank=True, default="", db_default="")
+    #: Conversación de Outlook: reconoce un hilo cuando faltan las cabeceras (C3, spec 3.3).
+    conversation_id = models.CharField(max_length=512, blank=True, default="", db_default="")
     message_id = models.CharField(max_length=998, blank=True)
     #: Huella del `.eml`; vacía si no se descargó (demasiado grande).
     sha256 = models.CharField(max_length=64, blank=True)
@@ -376,6 +505,17 @@
                 condition=Q(folder_role__in=["inbox", "sent"]), name="mail_message_folder_role"
             ),
             models.CheckConstraint(condition=Q(uid__gt=0), name="mail_message_uid_positive"),
+            # Exactamente una identidad: el UID de IMAP o el id de Microsoft.
+            models.CheckConstraint(
+                condition=Q(uid__isnull=False, uidvalidity__isnull=False, external_id="")
+                | Q(~Q(external_id=""), uid__isnull=True, uidvalidity__isnull=True),
+                name="mail_message_one_identity",
+            ),
+            models.UniqueConstraint(
+                fields=["account", "external_id"],
+                condition=~Q(external_id=""),
+                name="mail_message_external_id_uq",
+            ),
             models.CheckConstraint(
                 condition=Q(
                     reason__in=[
@@ -426,6 +566,11 @@
                 name="mail_message_inbox_project_idx",
             ),
             models.Index(fields=["communication"], name="mail_message_communication_idx"),
+            models.Index(
+                fields=["account", "conversation_id"],
+                condition=Q(communication__isnull=False) & ~Q(conversation_id=""),
+                name="mail_message_conversation_idx",
+            ),
         ]
 
     def __str__(self) -> str:
```

Cambios en `server/suno/core/models/__init__.py` (`git apply`):

```diff
--- a/server/suno/core/models/__init__.py
+++ b/server/suno/core/models/__init__.py
@@ -168,6 +168,8 @@
     MailFolderRole,
     MailMessage,
     MailMode,
+    MailOAuthFlow,
+    MailOAuthResult,
     MailOutcome,
     MailProvider,
     MailReason,
@@ -246,6 +248,8 @@
     "MailFolderRole",
     "MailMessage",
     "MailMode",
+    "MailOAuthFlow",
+    "MailOAuthResult",
     "MailOutcome",
     "MailProvider",
     "MailReason",
```

- [ ] **Step 4: Auditoría y Admin**

Cambios en `server/suno/core/audit.py` (`git apply`):

```diff
--- a/server/suno/core/audit.py
+++ b/server/suno/core/audit.py
@@ -270,6 +270,8 @@
     MAIL_ACCOUNT_STATUS_CHANGED = "mail_account.status_changed"
     MAIL_ACCOUNT_SYNC_REQUESTED = "mail_account.sync_requested"
     MAIL_ACCOUNT_KEYS_ROTATED = "mail_account.keys_rotated"
+    MAIL_ACCOUNT_CONNECTED = "mail_account.connected"
+    MAIL_ACCOUNT_CONNECTION_REJECTED = "mail_account.connection_rejected"
     MAIL_RULE_CREATED = "mail_rule.created"
     MAIL_RULE_UPDATED = "mail_rule.updated"
     MAIL_RULE_MOVED = "mail_rule.moved"
```

Cambios en `server/suno/core/admin.py` (`git apply`):

```diff
--- a/server/suno/core/admin.py
+++ b/server/suno/core/admin.py
@@ -1043,8 +1043,9 @@
 
 @admin.register(MailAccount)
 class MailAccountAdmin(ReadOnlyAdmin):
-    """Correspondencia C2: se gestiona en la web. La contraseña cifrada y el arriendo no se
-    muestran nunca (spec 4.1)."""
+    """Correspondencia C2 y C3: se gestiona en la web. La credencial cifrada (contraseña o token
+    de Microsoft) y el arriendo no se muestran nunca (spec 4.1). `MailOAuthFlow` no se registra
+    en el Admin."""
 
     list_display = ("address", "provider", "mode", "status", "last_sync_at", "org")
     list_filter = ("status", "provider", "mode")
```

- [ ] **Step 5: La migración**

Generarla con `RUN --cmd "python manage.py makemigrations core -n mail_microsoft"`, luego agregar `keep_as_imap` y la operación final. El archivo debe quedar así (solo cambia la fecha de la cabecera):

Crear `server/suno/core/migrations/0037_mail_microsoft.py`:

```python
# Generated by Django 5.2.20 on 2026-12-18 16:24

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


def keep_as_imap(apps, schema_editor):
    """Al revertir (C3, plan ⚑D15): C2 no conoce Microsoft y exige UID y servidor.

    No se borra nada: los correos leídos pueden estar radicados. La cuenta queda como "Otro
    servidor IMAP", **desactivada y sin token**, y cada correo recibe un UID propio. Al volver a
    aplicar la migración quedan así; si la cuenta se pasa a Microsoft y se conecta otra vez, la
    deduplicación por `Message-ID` y por huella evita repetir."""
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM mail_folder_cursor WHERE account_id IN "
            "(SELECT id FROM mail_account WHERE provider = 'microsoft')"
        )
        cursor.execute(
            "UPDATE mail_account SET provider = 'other', host = 'outlook.office365.com', "
            "port = 993, security = 'ssl', username = address, status = 'disabled', "
            "secret = ''::bytea, is_shared = false, ms_tenant_id = '', ms_user_id = '', "
            "ms_username = '', connected_at = NULL, connected_by_id = NULL "
            "WHERE provider = 'microsoft'"
        )
        cursor.execute(
            "UPDATE mail_message AS m SET uid = n.number, uidvalidity = 1, external_id = '', "
            "folder_name = 'microsoft' FROM (SELECT id, row_number() OVER "
            "(PARTITION BY account_id, folder_role ORDER BY received_at, id) AS number "
            "FROM mail_message WHERE external_id <> '') AS n WHERE m.id = n.id"
        )
        # Sin comprobaciones pendientes, PostgreSQL deja alterar las tablas en esta transacción.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0036_mail_ingest'),
    ]

    operations = [
        migrations.CreateModel(
            name='MailOAuthFlow',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('state_hash', models.CharField(max_length=64, unique=True)),
                ('session_hash', models.CharField(max_length=64)),
                ('code_verifier', models.BinaryField(default=b'')),
                ('nonce', models.CharField(max_length=64)),
                ('created_at', models.DateTimeField()),
                ('expires_at', models.DateTimeField()),
                ('used_at', models.DateTimeField(blank=True, null=True)),
                ('result', models.CharField(blank=True, choices=[('connected', 'Conectada'), ('wrong_account', 'Otra cuenta'), ('no_mailbox', 'Sin acceso al buzón'), ('admin', 'Falta el administrador'), ('cancelled', 'Cancelada'), ('changed', 'La cuenta cambió'), ('forbidden', 'Sin permiso en SUNO'), ('unavailable', 'Microsoft no disponible'), ('failed', 'Falló')], max_length=16)),
            ],
            options={
                'db_table': 'mail_oauth_flow',
            },
        ),
        migrations.RemoveConstraint(
            model_name='mailaccount',
            name='mail_account_port_security',
        ),
        migrations.RemoveConstraint(
            model_name='mailaccount',
            name='mail_account_provider',
        ),
        migrations.RemoveConstraint(
            model_name='mailaccount',
            name='mail_account_status',
        ),
        migrations.AddField(
            model_name='mailaccount',
            name='connected_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='mailaccount',
            name='connected_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='conectó'),
        ),
        migrations.AddField(
            model_name='mailaccount',
            name='is_shared',
            field=models.BooleanField(db_default=False, default=False, verbose_name='buzón compartido'),
        ),
        migrations.AddField(
            model_name='mailaccount',
            name='ms_tenant_id',
            field=models.CharField(blank=True, db_default='', editable=False, max_length=36),
        ),
        migrations.AddField(
            model_name='mailaccount',
            name='ms_user_id',
            field=models.CharField(blank=True, db_default='', editable=False, max_length=36),
        ),
        migrations.AddField(
            model_name='mailaccount',
            name='ms_username',
            field=models.CharField(blank=True, db_default='', max_length=254, verbose_name='conectada por'),
        ),
        migrations.AddField(
            model_name='mailfoldercursor',
            name='delta_link',
            field=models.TextField(blank=True, db_default='', default=''),
        ),
        migrations.AddField(
            model_name='mailfoldercursor',
            name='read_from',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='mailmessage',
            name='conversation_id',
            field=models.CharField(blank=True, db_default='', default='', max_length=512),
        ),
        migrations.AddField(
            model_name='mailmessage',
            name='external_id',
            field=models.CharField(blank=True, db_default='', default='', max_length=1024),
        ),
        migrations.AlterField(
            model_name='mailaccount',
            name='host',
            field=models.CharField(blank=True, max_length=253, verbose_name='servidor IMAP'),
        ),
        migrations.AlterField(
            model_name='mailaccount',
            name='port',
            field=models.PositiveSmallIntegerField(blank=True, default=993, null=True, verbose_name='puerto'),
        ),
        migrations.AlterField(
            model_name='mailaccount',
            name='provider',
            field=models.CharField(choices=[('hostinger', 'Hostinger'), ('gmail', 'Gmail'), ('workspace', 'Google Workspace'), ('other', 'Otro servidor IMAP'), ('microsoft', 'Microsoft 365 / Outlook')], max_length=12, verbose_name='proveedor'),
        ),
        migrations.AlterField(
            model_name='mailaccount',
            name='security',
            field=models.CharField(blank=True, choices=[('ssl', 'TLS (puerto 993)'), ('starttls', 'STARTTLS obligatorio (puerto 143)')], default='ssl', max_length=10),
        ),
        migrations.AlterField(
            model_name='mailaccount',
            name='status',
            field=models.CharField(choices=[('pending', 'Sin conectar'), ('active', 'Activa'), ('error', 'Con error'), ('paused', 'En pausa'), ('disabled', 'Desactivada')], default='active', max_length=10),
        ),
        migrations.AlterField(
            model_name='mailaccount',
            name='username',
            field=models.CharField(blank=True, max_length=254, verbose_name='usuario'),
        ),
        migrations.AlterField(
            model_name='mailmessage',
            name='uid',
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='mailmessage',
            name='uidvalidity',
            field=models.BigIntegerField(blank=True, null=True),
        ),
        migrations.AddIndex(
            model_name='mailmessage',
            index=models.Index(condition=models.Q(('communication__isnull', False), models.Q(('conversation_id', ''), _negated=True)), fields=['account', 'conversation_id'], name='mail_message_conversation_idx'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(models.Q(('provider', 'microsoft'), _negated=True), models.Q(('host', ''), _negated=True), models.Q(('username', ''), _negated=True), models.Q(('port__isnull', False)), models.Q(models.Q(('port', 993), ('security', 'ssl')), models.Q(('port', 143), ('security', 'starttls')), _connector='OR')), models.Q(('host', ''), ('port__isnull', True), ('provider', 'microsoft'), ('security', ''), ('username', '')), _connector='OR'), name='mail_account_server'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('provider__in', ['hostinger', 'gmail', 'workspace', 'other', 'microsoft'])), name='mail_account_provider'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('provider', 'microsoft'), models.Q(('connected_at__isnull', True), ('connected_by__isnull', True), ('is_shared', False), ('ms_tenant_id', ''), ('ms_user_id', ''), ('ms_username', '')), _connector='OR'), name='mail_account_microsoft_only'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('status', 'pending'), _negated=True), models.Q(('provider', 'microsoft'), ('secret', b'')), _connector='OR'), name='mail_account_pending'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ['pending', 'active', 'error', 'paused', 'disabled'])), name='mail_account_status'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('external_id', ''), ('uid__isnull', False), ('uidvalidity__isnull', False)), models.Q(models.Q(('external_id', ''), _negated=True), ('uid__isnull', True), ('uidvalidity__isnull', True)), _connector='OR'), name='mail_message_one_identity'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.UniqueConstraint(condition=models.Q(('external_id', ''), _negated=True), fields=('account', 'external_id'), name='mail_message_external_id_uq'),
        ),
        migrations.AddField(
            model_name='mailoauthflow',
            name='account',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='oauth_flows', to='core.mailaccount'),
        ),
        migrations.AddField(
            model_name='mailoauthflow',
            name='org',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='%(class)ss', to='core.organization', verbose_name='organización'),
        ),
        migrations.AddField(
            model_name='mailoauthflow',
            name='user',
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='+', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddIndex(
            model_name='mailoauthflow',
            index=models.Index(fields=['org', 'created_at'], name='mail_oauth_flow_created_idx'),
        ),
        migrations.AddConstraint(
            model_name='mailoauthflow',
            constraint=models.CheckConstraint(condition=models.Q(('result__in', ['', 'connected', 'wrong_account', 'no_mailbox', 'admin', 'cancelled', 'changed', 'forbidden', 'unavailable', 'failed'])), name='mail_oauth_flow_result'),
        ),
        migrations.AddConstraint(
            model_name='mailoauthflow',
            constraint=models.CheckConstraint(condition=models.Q(('expires_at__gt', models.F('created_at'))), name='mail_oauth_flow_expires'),
        ),
        migrations.AddConstraint(
            model_name='mailoauthflow',
            constraint=models.CheckConstraint(condition=models.Q(('used_at__isnull', True), ('code_verifier', b''), _connector='OR'), name='mail_oauth_flow_used_clean'),
        ),
        # La última: al revertir corre primero, con las restricciones de C3 todavía puestas.
        migrations.RunPython(migrations.RunPython.noop, keep_as_imap),
    ]
```

- [ ] **Step 6: Correrlas, con las guardias de `core` y las de C2 sobre los modelos**

Run: `RUN suno/correspondence/tests/test_ms_models.py suno/core/tests/test_mail_microsoft_migration.py suno/correspondence/tests/test_mail_models.py suno/core/tests/test_architecture.py`
Expected: todo verde. La prueba de la migración crea su propia base (`…_m0037`): sube, baja con filas de Microsoft y vuelve a subir, y comprueba que el C2 de antes sigue insertando sobre el esquema nuevo (⚑D16).

- [ ] **Step 7: LINT, `makemigrations --check` y commit**

```bash
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
git add server/suno/core server/suno/correspondence/tests/test_ms_models.py
git commit -m "feat(correspondencia): cuentas de Microsoft, conexión en curso y migración 0037 reversible

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Hilo por conversación e identidad `external_id` (⚑D11)

**Files:**
- Modify: `server/suno/correspondence/classify.py`, `server/suno/correspondence/mail_ingest.py`
- Create: `server/suno/correspondence/tests/test_ms_classify.py`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_classify.py`:

```python
"""Correspondencia C3, spec 3.3: el hilo por conversación de Outlook, y un correo identificado por
`external_id` en lugar de UID."""

from __future__ import annotations

import unittest
from typing import Any

from django.test import SimpleTestCase, TestCase

from suno.core.models import MailFolderCursor, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.classify import FILE, INBOX, Index, Party, classify
from suno.correspondence.eml import parse_headers
from suno.correspondence.mail_ingest import (
    classify_headers,
    ingest_message,
    locked_cursor,
    record_too_large,
)
from suno.correspondence.mail_sync import ingest_context

from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml
from .test_classify import KNOWN, OTHER_PROJECT, SUPPLIER, context, headers, ref, rule

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ConversationTests(SimpleTestCase):
    def test_a_verified_party_files_in_the_thread(self) -> None:
        request = ref()
        found = classify(headers(), context(), Index(parties=KNOWN, conversation=[request]))
        self.assertEqual((found.action, found.reason), (FILE, "thread"))
        self.assertIs(found.thread, request)
        self.assertTrue(found.responds)

    def test_an_unverified_party_waits_in_the_inbox(self) -> None:
        for parties in ({}, {"ana@interventoria.com": Party(SUPPLIER, None)}):
            with self.subTest(parties=parties):
                found = classify(headers(), context(), Index(parties=parties, conversation=[ref()]))
                self.assertEqual((found.action, found.reason), (INBOX, "thread"))

    def test_two_projects_do_not_decide(self) -> None:
        index = Index(
            parties=KNOWN, conversation=[ref(), ref(project=OTHER_PROJECT)], rules=[rule()]
        )
        found = classify(headers(), context(), index)
        self.assertEqual(found.reason, "rule")
        self.assertIn("varias obras", found.note)

    def test_the_headers_win_over_the_conversation(self) -> None:
        mine, other = ref(), ref(project=OTHER_PROJECT)
        index = Index(parties=KNOWN, threads={"<s1@c.co>": [mine]}, conversation=[other])
        self.assertIs(classify(headers(in_reply_to="<s1@c.co>"), context(), index).thread, mine)
        # Con cabeceras que no llevan a nada, la conversación tampoco se usa.
        found = classify(headers(in_reply_to="<otro@c.co>"), context(), index)
        self.assertEqual(found.reason, "none")


@skip_without_db
class ExternalIdTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.ctx = ingest_context(self.w.corr.org.pk)
        self.cursor = MailFolderCursor.objects.create(
            org=self.w.corr.org, account=self.w.account, role="inbox", name="inbox"
        )

    def ingest(self, external_id: str, **values: Any) -> str:
        raw = eml(**values)
        from zoneinfo import ZoneInfo

        head = parse_headers(raw, tz=ZoneInfo("America/Bogota"))
        decision, index = classify_headers(
            self.ctx, self.w.account, "inbox", head, (), conversation_id="conv"
        )
        return ingest_message(
            self.ctx, self.w.account, self.cursor.pk, "inbox", None, None, raw, head, decision,
            index, external_id=external_id, conversation_id="conv",
        ).kind  # fmt: skip

    def test_the_same_id_enters_once_and_the_cursor_does_not_move(self) -> None:
        self.assertEqual(self.ingest("AAk1", message_id="<1@x>"), "inbox")
        self.assertEqual(self.ingest("AAk1", message_id="<2@x>", subject="Otro"), "duplicate")
        self.assertEqual(self.ingest("AAk2", message_id="<1@x>"), "duplicate")
        message = MailMessage.objects.get()
        self.assertEqual(
            (message.external_id, message.conversation_id, message.uid, message.folder_name),
            ("AAk1", "conv", None, "inbox"),
        )
        self.cursor.refresh_from_db()
        self.assertEqual((self.cursor.last_uid, self.cursor.uidvalidity), (0, None))

    def test_too_large(self) -> None:
        head = headers()
        decision, _index = classify_headers(self.ctx, self.w.account, "inbox", head, ())
        kind = record_too_large(
            self.ctx, self.w.account, self.cursor.pk, "inbox", None, None, 30_000_000, head,
            decision, external_id="AAk9",
        ).kind  # fmt: skip
        self.assertEqual(kind, "too_large")
        self.assertEqual(MailMessage.objects.get().external_id, "AAk9")

    def test_a_folder_that_is_no_longer_read_takes_nothing(self) -> None:
        pk = self.cursor.pk
        self.cursor.delete()
        self.assertIsNone(locked_cursor(self.ctx, pk, None, None, "AAk1"))
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_classify.py`
Expected: FAIL con `TypeError: Index.__init__() got an unexpected keyword argument 'conversation'` o `ImportError: cannot import name 'locked_cursor'`.

- [ ] **Step 3: Clasificación** (con `conversation` vacía en IMAP, nada cambia)

Cambios en `server/suno/correspondence/classify.py` (`git apply`):

```diff
--- a/server/suno/correspondence/classify.py
+++ b/server/suno/correspondence/classify.py
@@ -7,7 +7,9 @@
    original. Va **antes** de todo hilo, también del de `In-Reply-To`/`References`: el correo
    que la empresa manda con un radicado reservado es ese original, aunque responda a otro
    (⚑D15, ampliado en la revisión de C2).
-2. **Hilo** por `In-Reply-To` y `References` contra `Communication.message_id`.
+2. **Hilo** por `In-Reply-To` y `References` contra `Communication.message_id`. Si el correo no
+   trae ninguna de las dos (pasa en los enviados de Microsoft), por la **conversación** del
+   buzón (C3, spec 3.3).
 3. **Hilo** por radicado en el asunto contra `filing_number`.
 4. **Reglas** activas por prioridad.
 5. En modo personal, lo que no viene de una parte del directorio se **ignora**.
@@ -134,6 +136,9 @@
     numbers: Mapping[str, Sequence[ThreadRef]] = field(default_factory=dict)
     #: Por radicado: salientes no anuladas y sin original.
     reserved: Mapping[str, Sequence[ReservedRef]] = field(default_factory=dict)
+    #: Comunicaciones de la misma conversación de Outlook en la misma cuenta, de la más reciente
+    #: a la más vieja. Siempre vacía en IMAP.
+    conversation: Sequence[ThreadRef] = ()
 
 
 @dataclass(frozen=True)
@@ -274,6 +279,12 @@
         if ambiguous:
             note = AMBIGUOUS
             break
+    if not headers.thread_ids:
+        ref, ambiguous = _one_project(index.conversation)
+        if ref is not None:
+            return _thread_decision(ref, context, main, headers, index)
+        if ambiguous:
+            note = AMBIGUOUS
     # 3. Hilo por radicado en el asunto.
     if not note:
         for number in numbers:
```

- [ ] **Step 4: Ingesta**

Cambios en `server/suno/correspondence/mail_ingest.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_ingest.py
+++ b/server/suno/correspondence/mail_ingest.py
@@ -10,6 +10,9 @@
   hay plazo…) va a la bandeja con el motivo: no se pierde.
 - Un `Message-ID` ya visto en la organización (`MailMessage` o `Communication`) se salta. La
   unicidad de la BD cierra la carrera entre dos cuentas (⚑D5).
+- Un correo se identifica por `uidvalidity` y `uid` (IMAP) o por `external_id` (Microsoft, C3).
+  Con `external_id` el cursor también se bloquea, pero no avanza aquí: el lector de Microsoft
+  guarda el avance por página (`graph_reader`).
 """
 
 from __future__ import annotations
@@ -75,6 +78,7 @@
     "classify_headers",
     "ingest_message",
     "load_rules",
+    "locked_cursor",
     "record_too_large",
     "rule_spec",
 ]
@@ -157,8 +161,23 @@
     )
 
 
+def _conversation_ids(ctx: RequestContext, account: MailAccount, conversation_id: str) -> set[Any]:
+    """Las comunicaciones a las que quedó ligado otro correo de esa conversación de la cuenta."""
+    if not conversation_id:
+        return set()
+    return set(
+        scoped_qs(ctx, MailMessage)
+        .filter(account=account, conversation_id=conversation_id, communication__isnull=False)
+        .values_list("communication_id", flat=True)
+    )
+
+
 def build_index(
-    ctx: RequestContext, headers: HeaderInfo, folder: str, rules: Sequence[RuleSpec]
+    ctx: RequestContext,
+    headers: HeaderInfo,
+    folder: str,
+    rules: Sequence[RuleSpec],
+    conversation_ids: Iterable[Any] = (),
 ) -> Index:
     """El índice de un correo: partes del directorio, hilos y radicados que cita."""
     emails = [a.email for a in (headers.sender, *headers.to, *headers.cc, *headers.bcc) if a]
@@ -172,14 +191,18 @@
     }
     numbers = list(filing_candidates(headers.subject))
     ids = list(headers.thread_ids)
+    same_conversation = set(conversation_ids)
+    conversation: list[ThreadRef] = []
     threads: dict[str, list[ThreadRef]] = {}
     by_number: dict[str, list[ThreadRef]] = {}
     reserved: dict[str, list[ReservedRef]] = {}
-    if ids or numbers:
+    if ids or numbers or same_conversation:
         rows = list(
             scoped_qs(ctx, Communication)
             .filter(voided_at__isnull=True)
-            .filter(Q(message_id__in=ids) | Q(filing_number__in=numbers))
+            .filter(
+                Q(message_id__in=ids) | Q(filing_number__in=numbers) | Q(pk__in=same_conversation)
+            )
             .order_by("-registered_at", "-sequence")
         )
         primaries = dict(
@@ -204,6 +227,8 @@
                 if row.direction == INBOUND
                 else primaries.get(row.pk),
             )
+            if row.pk in same_conversation:
+                conversation.append(ref)
             if row.message_id in ids:
                 threads.setdefault(row.message_id, []).append(ref)
             if row.filing_number in numbers:
@@ -212,7 +237,10 @@
                     reserved.setdefault(row.filing_number, []).append(
                         ReservedRef(row.pk, row.project_id, row.filing_number)
                     )
-    return Index(rules=rules, parties=known, threads=threads, numbers=by_number, reserved=reserved)
+    return Index(
+        rules=rules, parties=known, threads=threads, numbers=by_number, reserved=reserved,
+        conversation=conversation,
+    )  # fmt: skip
 
 
 def classify_headers(
@@ -221,6 +249,7 @@
     folder: str,
     headers: HeaderInfo,
     rules: Sequence[RuleSpec],
+    conversation_id: str = "",
 ) -> tuple[Decision, Index]:
     context = MailContext(
         account_id=account.pk,
@@ -228,7 +257,8 @@
         folder=folder,
         default_project_id=account.default_project_id,
     )
-    index = build_index(ctx, headers, folder, rules)
+    same = _conversation_ids(ctx, account, "" if headers.thread_ids else conversation_id)
+    index = build_index(ctx, headers, folder, rules, same)
     return classify(headers, context, index), index
 
 
@@ -382,17 +412,37 @@
     """La BD encontró otro `MailMessage` con la misma huella o `Message-ID` (carrera)."""
 
 
-def _locked_cursor(
-    ctx: RequestContext, cursor_id: Any, uidvalidity: int, uid: int
+def locked_cursor(
+    ctx: RequestContext,
+    cursor_id: Any,
+    uidvalidity: int | None,
+    uid: int | None,
+    external_id: str = "",
 ) -> MailFolderCursor | None:
+    """El cursor bloqueado, o `None` si ese correo ya se guardó o la carpeta dejó de leerse."""
     cursor = scoped_qs(ctx, MailFolderCursor).select_for_update().filter(pk=cursor_id).first()
-    if cursor is None or cursor.uidvalidity != uidvalidity or cursor.last_uid >= uid:
+    if cursor is None:
+        return None
+    if uid is None:
+        known = scoped_qs(ctx, MailMessage).filter(
+            account_id=cursor.account_id, external_id=external_id
+        )
+        return None if known.exists() else cursor
+    if cursor.uidvalidity != uidvalidity or cursor.last_uid >= uid:
         return None
     return cursor
 
 
-def advance(ctx: RequestContext, cursor_id: Any, uidvalidity: int, uid: int) -> None:
+def _move(cursor: MailFolderCursor, uid: int | None) -> None:
+    if uid is not None:
+        cursor.last_uid = uid
+        cursor.save(update_fields=["last_uid"])
+
+
+def advance(ctx: RequestContext, cursor_id: Any, uidvalidity: int | None, uid: int | None) -> None:
     """Avanza el cursor sin más (correo ignorado, repetido o que desapareció)."""
+    if uid is None:
+        return
     scoped_qs(ctx, MailFolderCursor).filter(
         pk=cursor_id, uidvalidity=uidvalidity, last_uid__lt=uid
     ).update(last_uid=uid)
@@ -411,15 +461,18 @@
     account: MailAccount,
     cursor_id: Any,
     folder: str,
-    uidvalidity: int,
-    uid: int,
+    uidvalidity: int | None,
+    uid: int | None,
     size: int,
     headers: HeaderInfo,
     decision: Decision,
+    *,
+    external_id: str = "",
+    conversation_id: str = "",
 ) -> Outcome:
     """Spec 2, paso 4: más de 25 MB. Solo las cabeceras, sin descargar el cuerpo."""
     with transaction.atomic():
-        cursor = _locked_cursor(ctx, cursor_id, uidvalidity, uid)
+        cursor = locked_cursor(ctx, cursor_id, uidvalidity, uid, external_id)
         if cursor is None:
             return Outcome(DUPLICATE)
         try:
@@ -430,6 +483,8 @@
                 folder_name=cursor.name,
                 uid=uid,
                 uidvalidity=uidvalidity,
+                external_id=external_id,
+                conversation_id=conversation_id,
                 size=size,
                 outcome="too_large",
                 received_at=timezone.now(),
@@ -438,8 +493,7 @@
             )
         except _Duplicate:
             message = None
-        cursor.last_uid = uid
-        cursor.save(update_fields=["last_uid"])
+        _move(cursor, uid)
     return Outcome("too_large" if message is not None else DUPLICATE, message)
 
 
@@ -489,14 +543,16 @@
     account: MailAccount,
     cursor_id: Any,
     folder: str,
-    uidvalidity: int,
-    uid: int,
+    uidvalidity: int | None,
+    uid: int | None,
     raw: bytes,
     headers: HeaderInfo,
     decision: Decision,
     index: Index,
     *,
     store: BlobStore | None = None,
+    external_id: str = "",
+    conversation_id: str = "",
 ) -> Outcome:
     """Analiza, guarda los bytes, clasifica y radica o manda a la bandeja. Spec 2, pasos 4-6."""
     arrival = timezone.now()
@@ -513,15 +569,15 @@
     staged = stage_email(raw, parsed, store=store)
     try:
         with transaction.atomic():
-            cursor = _locked_cursor(ctx, cursor_id, uidvalidity, uid)
+            cursor = locked_cursor(ctx, cursor_id, uidvalidity, uid, external_id)
             if cursor is None:
                 return Outcome(DUPLICATE)
             outcome = _apply(
                 ctx, account, folder, uidvalidity, uid, sha256, len(raw), headers, parsed,
                 note, decision, index, staged, arrival, folder_name=cursor.name,
+                external_id=external_id, conversation_id=conversation_id,
             )  # fmt: skip
-            cursor.last_uid = uid
-            cursor.save(update_fields=["last_uid"])
+            _move(cursor, uid)
     except _Duplicate:
         advance(ctx, cursor_id, uidvalidity, uid)
         return Outcome(DUPLICATE)
@@ -532,8 +588,8 @@
     ctx: RequestContext,
     account: MailAccount,
     folder: str,
-    uidvalidity: int,
-    uid: int,
+    uidvalidity: int | None,
+    uid: int | None,
     sha256: str,
     size: int,
     headers: HeaderInfo,
@@ -545,6 +601,8 @@
     arrival: datetime,
     *,
     folder_name: str = "",
+    external_id: str = "",
+    conversation_id: str = "",
 ) -> Outcome:
     message_pk = uuid.uuid4()
     with transaction.atomic():
@@ -569,6 +627,8 @@
             folder_name=folder_name,
             uid=uid,
             uidvalidity=uidvalidity,
+            external_id=external_id,
+            conversation_id=conversation_id,
             sha256=sha256,
             size=size,
             blob=blobs[staged[0].sha256],
```

- [ ] **Step 5: Correrla, con las de C2**

Run: `RUN suno/correspondence/tests/test_ms_classify.py suno/correspondence/tests/test_classify.py suno/correspondence/tests/test_mail_sync.py suno/correspondence/tests/test_mail_filing.py`
Expected: todo verde.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): hilo por conversación de Outlook y correos identificados por id de Graph

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Lectura por Microsoft Graph (⚑D6–⚑D11, ⚑D13, ⚑D14, ⚑D22)

**Files:**
- Create: `server/suno/correspondence/ms_graph.py`, `server/suno/correspondence/graph_reader.py`, `server/suno/correspondence/tests/ms_factories.py`, `server/suno/correspondence/tests/test_ms_sync.py`
- Modify: `server/suno/correspondence/eml.py`, `server/suno/correspondence/mail_reader.py`, `server/suno/correspondence/mail_sync.py`

- [ ] **Step 1: El mundo de prueba**

Crear `server/suno/correspondence/tests/ms_factories.py`:

```python
"""Mundo de prueba de Microsoft (C3): el de C1 con una cuenta de Microsoft 365 ya conectada y un
`FakeMicrosoft` con su buzón."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from unittest import TestCase

from django.test import override_settings
from django.utils import timezone

from suno.core.models import MailAccount, MailFolderCursor
from suno.correspondence.mail_reader import SyncReport
from suno.correspondence.mail_secrets import encrypt_secret
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import CorrWorld, corr_world
from .mail_factories import make_account, with_mail_settings
from .mail_samples import eml
from .ms_fake import OID, TENANT, FakeMicrosoft, GraphMessage
from .test_ms_config import APP_ID, APP_KEY, ORIGIN

#: Ahora, en las pruebas: el mismo viernes que `TODAY`.
NOW = datetime(2026, 3, 20, 15, 0, tzinfo=UTC)
MARCH = datetime(2026, 3, 17, 15, 0, tzinfo=UTC)


@dataclass
class MicrosoftWorld:
    corr: CorrWorld
    account: MailAccount
    ms: FakeMicrosoft

    def sync(self, **options: Any) -> SyncReport:
        values: dict[str, Any] = {
            "force": True, "now": NOW, "transport": self.ms.transport, **options,
        }  # fmt: skip
        return sync_account(ingest_context(self.corr.org.pk), self.account.pk, **values)

    def reload(self) -> MailAccount:
        return MailAccount.objects.get(pk=self.account.pk)

    def cursor(self, role: str = "inbox") -> MailFolderCursor:
        return MailFolderCursor.objects.get(account=self.account, role=role)


def with_microsoft_settings(case: TestCase, **extra: Any) -> None:
    with_mail_settings(case)
    overrides = override_settings(
        SUNO_MS_CLIENT_ID=APP_ID,
        SUNO_MS_CLIENT_SECRET=APP_KEY,
        SUNO_MS_CLIENT_SECRET_FILE="",
        SUNO_PUBLIC_ORIGIN=ORIGIN,
        **extra,
    )
    overrides.enable()
    case.addCleanup(overrides.disable)


def make_microsoft(
    world: CorrWorld, ms: FakeMicrosoft, *, connected: bool = True, **values: Any
) -> MailAccount:
    fields: dict[str, Any] = {
        "provider": "microsoft", "host": "", "port": None, "security": "", "username": "",
        "password": "", "status": "pending",
    }  # fmt: skip
    if connected:
        fields |= {
            "status": "active", "ms_tenant_id": TENANT, "ms_user_id": OID, "ms_username": ms.upn,
            "connected_at": timezone.now(), "connected_by": world.admin,
        }  # fmt: skip
    account = make_account(world, **{**fields, **values})
    if connected:
        account.secret = encrypt_secret(account.pk, ms.grant())
        account.save(update_fields=["secret"])
    return account


def microsoft_world(name: str = "Constructora", **account: Any) -> MicrosoftWorld:
    corr = corr_world(name)
    ms = FakeMicrosoft()
    if account.get("is_shared"):
        ms.shared.add("obra@constructora.com")
    return MicrosoftWorld(corr=corr, account=make_microsoft(corr, ms, **account), ms=ms)


def message(number: int, received: datetime = MARCH, **values: Any) -> GraphMessage:
    """Un correo de la interventoría con `Message-ID` e id de Graph propios."""
    own = {
        name: values.pop(name)
        for name in ("conversation", "draft", "with_headers", "mime_status", "extra")
        if name in values
    }
    values.setdefault("message_id", f"<{number}@x>")
    values.setdefault("subject", f"Correo {number}")
    own.setdefault("conversation", f"conv-{number}")
    return GraphMessage(id=f"AAk{number}=", raw=eml(**values), received=received, **own)
```

- [ ] **Step 2: Las pruebas que fallan** (cada fila de la tabla 3.4 de la spec, en `ErrorTests`)

Crear `server/suno/correspondence/tests/test_ms_sync.py`:

```python
"""Correspondencia C3, spec 3: la lectura por Microsoft Graph con el flujo de C2."""

from __future__ import annotations

import logging
import unittest
from datetime import timedelta
from typing import Any
from unittest import mock

from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, MailAccount, MailFolderCursor, MailMessage, MailRule
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import mail_sync, ms_graph
from suno.correspondence.mail_secrets import decrypt_secret, encrypt_secret
from suno.correspondence.mail_sync import sync_organization
from suno.correspondence.ms_graph import is_messages_link

from .mail_factories import inbox_message, make_account
from .ms_factories import MARCH, NOW, message, microsoft_world, with_microsoft_settings
from .ms_fake import reply
from .test_ms_config import APP_KEY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class MicrosoftTestCase(TestCase):
    account: dict[str, Any] = {}

    def setUp(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("suno.correspondence").setLevel, logging.NOTSET)
        with_microsoft_settings(self)
        self.w = microsoft_world(**self.account)
        self.ms = self.w.ms

    def ids(self) -> list[str]:
        return sorted(MailMessage.objects.values_list("external_id", flat=True))


class ReadingTests(MicrosoftTestCase):
    def test_first_load_then_only_the_new(self) -> None:
        self.ms.add(message(1, MARCH - timedelta(days=60)))  # antes de `since`
        self.ms.add(message(2))
        self.ms.add(message(3, sender="Obra <obra@constructora.com>"), "sentitems")
        report = self.w.sync()
        self.assertEqual((report.status, report.counts), ("ok", {"inbox": 2}))
        self.assertEqual(self.ids(), ["AAk2=", "AAk3="])
        found = MailMessage.objects.get(external_id="AAk2=")
        self.assertEqual(
            (found.folder_role, found.folder_name, found.uid, found.conversation_id),
            ("inbox", "inbox", None, "conv-2"),
        )
        self.assertEqual([row[0] for row in found.files], ["original", "attachment"])
        self.assertIn("Solicitamos", found.body)
        self.assertIn("$deltatoken", self.w.cursor().delta_link)
        self.assertEqual(self.w.cursor().read_from, NOW)
        before = len(self.ms.requests)
        self.assertEqual(self.w.sync().counts, {})
        # Sin nada nuevo: el token y un `delta` por carpeta.
        self.assertEqual(len(self.ms.requests) - before, 3)
        self.ms.add(message(4, NOW))
        self.assertEqual(self.w.sync().counts, {"inbox": 1})

    def test_what_is_asked(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        listing = self.ms.urls("/me/mailFolders/inbox/messages?")[0]
        self.assertIn("$filter=receivedDateTime ge 2026-03-01T05:00:00Z", listing)
        self.assertIn("$orderby=receivedDateTime asc", listing)
        delta = self.ms.urls("/me/mailFolders/inbox/messages/delta?")[0]
        self.assertIn("changeType=created", delta)
        self.assertIn("internetMessageHeaders", delta)
        for method, url, headers, _form in self.ms.requests:
            if "graph.microsoft.com" in url:
                self.assertEqual(method, "GET")
                self.assertIn('IdType="ImmutableId"', headers["Prefer"])

    def test_pages_and_the_batch_limit_continue_in_the_next_run(self) -> None:
        self.ms.page_size = 2
        for number in range(1, 8):
            self.ms.add(message(number, MARCH + timedelta(minutes=number * 30)))
        with override_settings(MAIL_SYNC_BATCH=3):
            first = self.w.sync()
            self.assertEqual((first.partial, first.counts), (True, {"inbox": 4}))
            self.assertEqual(self.w.cursor().delta_link, "")
            second = self.w.sync()
        self.assertEqual((second.partial, second.counts), (False, {"inbox": 3}))
        self.assertIn("$deltatoken", self.w.cursor().delta_link)

    def test_more_than_the_batch_in_the_same_second_does_not_get_stuck(self) -> None:
        self.ms.page_size = 2
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        for number in range(1, 10):
            self.ms.add(message(number, sender="x@desconocido.co"))
        with override_settings(MAIL_SYNC_BATCH=2):
            for _ in range(3):
                self.w.sync()
        self.assertIn("$deltatoken", self.w.cursor().delta_link)

    def test_delta_pages_keep_their_place(self) -> None:
        self.w.sync()
        self.ms.page_size = 2
        for number in range(1, 6):
            self.ms.add(message(number, NOW))
        with override_settings(MAIL_SYNC_BATCH=2):
            first = self.w.sync()
            self.assertEqual((first.partial, first.counts), (True, {"inbox": 2}))
            self.assertIn("$skiptoken", self.w.cursor().delta_link)
        self.assertEqual(self.w.sync().counts, {"inbox": 3})
        self.assertEqual(len(self.ids()), 5)

    def test_removed_read_changes_and_drafts_are_skipped(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        self.ms.noise = [
            {"id": "AAk1=", "@removed": {"reason": "deleted"}},
            self.ms.folders[("me", "inbox")][0].metadata(),  # lo marcaron como leído
        ]
        self.ms.add(message(2, NOW, draft=True))
        downloads = len(self.ms.urls("$value"))
        self.assertEqual(self.w.sync().counts, {})
        self.assertEqual(len(self.ms.urls("$value")), downloads)

    def test_a_cut_in_the_middle_of_a_page_repeats_it_without_duplicates(self) -> None:
        for number in (1, 2, 3):
            self.ms.add(message(number, MARCH + timedelta(minutes=number)))
        ticks = iter([0.0, 0.0, 0.0] + [1e9] * 50)
        report = self.w.sync(clock=lambda: next(ticks))
        self.assertTrue(report.partial)
        self.assertEqual(self.ids(), ["AAk1=", "AAk2="])
        self.assertIsNone(self.w.cursor().read_from)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(MailMessage.objects.count(), 3)

    def test_an_expired_link_reads_again_by_date(self) -> None:
        self.ms.add(message(1))
        self.w.sync()
        for status, code in ((410, "SyncStateNotFound"), (400, "syncStateNotFound")):
            with self.subTest(status=status):
                self.ms.add(message(status, NOW, message_id=f"<{status}@x>"))
                self.ms.fail("$deltatoken", status, code, times=1)
                report = self.w.sync()
                self.assertEqual((report.status, report.counts), ("ok", {"inbox": 1}))
                # Desde un día antes de la última ronda completa, no desde `since`.
                self.assertIn("2026-03-19T14:50:00Z", self.ms.urls("inbox/messages?")[-1])
                self.assertIn("$deltatoken", self.w.cursor().delta_link)

    def test_deduplicates_against_imap_and_by_message_id(self) -> None:
        other = make_account(self.w.corr, address="otra@constructora.com")
        inbox_message(self.w.corr, other, message_id="<1@x>")
        self.ms.add(message(1))
        self.ms.add(message(2))
        self.ms.add(message(3, message_id="<2@x>"))
        self.assertEqual(self.w.sync().counts, {"duplicate": 2, "inbox": 1})
        # El repetido ni se descargó.
        self.assertEqual(len(self.ms.urls("$value")), 1)

    def test_personal_mode_decides_before_downloading(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.ms.add(message(1, sender="x@desconocido.co"))
        self.ms.add(message(2))
        self.assertEqual(self.w.sync().counts, {"ignored": 1, "inbox": 1})
        self.assertEqual(len(self.ms.urls("$value")), 1)

    def test_a_large_mail_keeps_only_its_headers(self) -> None:
        self.ms.add(message(1))
        with mock.patch.object(ms_graph, "MAX_EML_BYTES", 100):
            self.assertEqual(self.w.sync().counts, {"too_large": 1})
        found = MailMessage.objects.get()
        self.assertEqual(
            (found.outcome, found.blob, found.subject), ("too_large", None, "Correo 1")
        )
        self.assertGreater(found.size, 100)

    def test_the_byte_limit_stops_the_run(self) -> None:
        for number in (1, 2, 3):
            self.ms.add(message(number, MARCH + timedelta(minutes=number)))
        with override_settings(MAIL_SYNC_MAX_BYTES=1):
            self.assertTrue(self.w.sync().partial)
        self.assertEqual(self.w.sync().counts, {"inbox": 3})

    def test_a_mail_microsoft_does_not_deliver_waits_in_the_inbox(self) -> None:
        self.ms.add(message(1, mime_status=403))
        self.ms.add(message(2))
        self.assertEqual(self.w.sync().counts, {"unreadable": 1, "inbox": 1})
        self.assertEqual(MailMessage.objects.get(external_id="AAk1=").reason, "unreadable")
        self.assertEqual(self.w.reload().status, "active")

    def test_a_broken_mail_does_not_block_the_account_for_ever(self) -> None:
        self.ms.add(message(1, mime_status=500))
        self.ms.add(message(2, MARCH + timedelta(minutes=1)))
        for _ in range(3):
            self.assertEqual(self.w.sync().status, "error")
        self.assertEqual(self.w.sync().counts, {"unreadable": 1, "inbox": 1})
        self.assertEqual(self.w.reload().status, "active")

    def test_the_lease(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            sync_lease_owner="otro", sync_lease_until=NOW + timedelta(minutes=5)
        )
        self.assertEqual(self.w.sync().status, "locked")
        self.assertEqual(self.ms.requests, [])

    def test_the_periodic_reads_it_and_skips_the_pending(self) -> None:
        self.ms.add(message(1))
        totals = sync_organization(self.w.corr.org.pk, transport=self.ms.transport)
        self.assertEqual((totals["accounts"], totals["inbox"]), (1, 1))
        MailAccount.objects.filter(pk=self.w.account.pk).update(status="pending", secret=b"")
        self.assertEqual(sync_organization(self.w.corr.org.pk), {"accounts": 0})

    def test_without_configuration_the_account_waits(self) -> None:
        with override_settings(SUNO_MS_CLIENT_ID=""):
            self.assertEqual(self.w.sync().status, "not_configured")
        account = self.w.reload()
        self.assertEqual((account.status, account.last_error), ("active", ""))
        self.assertEqual(account.sync_lease_owner, "")


class SharedTests(MicrosoftTestCase):
    account = {"is_shared": True}
    box = "obra@constructora.com"

    def test_reads_the_shared_mailbox(self) -> None:
        self.ms.add(message(1), mailbox=self.box)
        self.ms.add(message(2))  # en el buzón de quien conectó: no se lee
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(self.ids(), ["AAk1="])
        self.assertIn("Mail.Read.Shared", self.ms.requests[0][3]["scope"])
        self.assertFalse(self.ms.urls("/me/"))

    def test_losing_access_pauses_at_once_and_keeps_the_token(self) -> None:
        self.ms.shared.clear()
        self.assertEqual(self.w.sync().status, "paused")
        account = self.w.reload()
        self.assertIn("ya no tiene acceso", account.last_error)
        self.assertTrue(bytes(account.secret))

    def test_a_delta_link_that_is_denied_falls_back_to_dates(self) -> None:
        """Hay informes de `403` al seguir un `deltaLink` en un buzón compartido."""
        self.ms.add(message(1), mailbox=self.box)
        self.w.sync()
        self.ms.add(message(2, NOW), mailbox=self.box)
        self.ms.fail("$deltatoken", 403, "ErrorAccessDenied", times=2)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(self.w.reload().status, "active")

    def test_without_delta_at_all_it_reads_by_date(self) -> None:
        self.ms.add(message(1), mailbox=self.box)
        self.ms.fail("/delta", 403, "ErrorAccessDenied", times=4)
        self.assertEqual(self.w.sync().status, "ok")
        self.ms.add(message(2, NOW), mailbox=self.box)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})

    def test_only_the_inbox_is_shared(self) -> None:
        self.ms.add(message(1), mailbox=self.box)
        self.ms.fail("sentitems", 403, "ErrorAccessDenied", times=1)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertEqual(self.w.reload().status, "active")


class ThreadTests(MicrosoftTestCase):
    def rule(self) -> None:
        MailRule.objects.create(
            org=self.w.corr.org, name="R", priority=1, party_domain="interventoria.com",
            project=self.w.corr.project, type=self.w.corr.oficio, action="file",
            created_by=self.w.corr.admin,
        )  # fmt: skip

    def sent(self, number: int, to: str = "Ana <ana@interventoria.com>", **extra: Any) -> None:
        self.ms.add(
            message(
                number, NOW, sender="Obra <obra@constructora.com>", to=to, conversation="hilo",
                **extra,
            ),
            "sentitems",
        )  # fmt: skip

    def first(self) -> MailMessage:
        self.rule()
        self.ms.add(message(1, conversation="hilo"))
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        MailRule.objects.update(is_active=False)
        return MailMessage.objects.get()

    def test_by_headers(self) -> None:
        first = self.first()
        self.sent(2, in_reply_to="<1@x>")
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        second = MailMessage.objects.get(external_id="AAk2=")
        self.assertEqual(second.reason, "thread")
        assert second.communication is not None and first.communication is not None
        self.assertEqual(second.communication.direction, "OUT")
        self.assertEqual(second.communication.project_id, first.communication.project_id)

    def test_headers_missing_in_the_metadata_come_from_the_mail(self) -> None:
        self.first()
        self.sent(2, in_reply_to="<1@x>", with_headers=False)
        self.assertEqual(self.w.sync().counts, {"filed": 1})

    def test_by_conversation(self) -> None:
        self.first()
        self.sent(2)
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        self.assertEqual(MailMessage.objects.get(external_id="AAk2=").reason, "thread")

    def test_by_conversation_in_personal_mode(self) -> None:
        self.first()
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.sent(2, to="Otro <otro@desconocido.co>")
        self.assertEqual(self.w.sync().counts, {"inbox": 1})

    def test_an_unverified_party_waits(self) -> None:
        self.first()
        self.sent(2, to="Otro <otro@desconocido.co>")
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        found = MailMessage.objects.get(external_id="AAk2=")
        self.assertEqual((found.reason, found.proposed_project), ("thread", self.w.corr.project))

    def test_the_conversation_of_another_account_does_not_count(self) -> None:
        first = self.first()
        other = make_account(self.w.corr, address="otra@constructora.com")
        MailMessage.objects.filter(pk=first.pk).update(account=other)
        self.sent(2)
        self.assertEqual(self.w.sync().counts, {"inbox": 1})
        self.assertNotEqual(MailMessage.objects.get(external_id="AAk2=").reason, "thread")


class TokenTests(MicrosoftTestCase):
    def stored(self) -> str:
        account = self.w.reload()
        return str(decrypt_secret(account.pk, account.secret))

    def test_the_new_token_is_saved_before_reading(self) -> None:
        before = self.stored()
        self.ms.fail("/messages", 500, times=1)
        self.assertEqual(self.w.sync().status, "error")
        self.assertNotEqual(self.stored(), before)

    def test_if_the_process_dies_after_saving_the_account_still_works(self) -> None:
        with (
            mock.patch.object(mail_sync, "load_rules", side_effect=KeyboardInterrupt),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.w.sync()
        # Microsoft puede retirar el anterior en cuanto entrega el nuevo.
        self.ms.valid_refresh = {self.stored()}
        self.assertEqual(self.w.sync().status, "ok")

    def test_without_a_new_token_the_old_one_stays(self) -> None:
        before = self.stored()
        self.ms.rotate = False
        self.assertEqual(self.w.sync().status, "ok")
        self.assertEqual(self.stored(), before)

    def test_a_reconnection_during_the_run_is_not_overwritten(self) -> None:
        account = self.w.account
        fresh = encrypt_secret(account.pk, "recien-conectada")
        real = self.ms.transport

        def transport(method: str, url: str, **kwargs: Any) -> Any:
            answer = real(method, url, **kwargs)
            if "/token" in url:
                MailAccount.objects.filter(pk=account.pk).update(secret=fresh)
            return answer

        self.assertEqual(self.w.sync(transport=transport).status, "lease_lost")
        self.assertEqual(self.stored(), "recien-conectada")

    def test_nothing_secret_in_the_logs(self) -> None:
        before = self.stored()
        logging.getLogger("suno.correspondence").setLevel(logging.DEBUG)
        self.ms.add(message(1, mime_status=403))
        with self.assertLogs("suno", logging.DEBUG) as logs:
            self.w.sync()
            self.ms.fail_token("invalid_grant")
            self.w.sync()
        text = "\n".join(logs.output)
        for value in (before, "renueva-", "acceso-", APP_KEY, "$deltatoken", "AADSTS"):
            self.assertNotIn(value, text)


class ErrorTests(MicrosoftTestCase):
    """Cada fila de la tabla 3.4 de la spec."""

    def test_permission_lost_pauses_at_once_and_deletes_the_token(self) -> None:
        for code in ("invalid_grant", "interaction_required"):
            with self.subTest(code=code):
                MailAccount.objects.filter(pk=self.w.account.pk).update(
                    status="active", secret=encrypt_secret(self.w.account.pk, self.ms.grant())
                )
                self.ms.fail_token(code)
                self.assertEqual(self.w.sync().status, "paused")
                account = self.w.reload()
                self.assertIn("vuelve a conectar la cuenta", account.last_error)
                self.assertEqual(bytes(account.secret), b"")
        event = AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED).first()
        assert event is not None
        self.assertEqual(event.metadata, {"before": "active", "after": "paused", "automatic": True})

    def test_a_denied_own_mailbox_is_a_lost_permission(self) -> None:
        self.ms.fail("/messages", 403, "ErrorAccessDenied")
        self.assertEqual(self.w.sync().status, "paused")

    def test_401_with_a_fresh_token_counts_as_authentication(self) -> None:
        for expected in ("error", "error", "paused"):
            self.ms.fail("/messages", 401, "InvalidAuthenticationToken")
            self.assertEqual(self.w.sync().status, expected)
        self.assertIn("Vuelve a conectarla", self.w.reload().last_error)

    def test_throttling_waits_what_microsoft_says_up_to_an_hour(self) -> None:
        for status, wait, expected in ((429, "120", 120), (503, "90", 90), (429, "86400", 3600)):
            with self.subTest(status=status, wait=wait):
                self.ms.fail("/messages", status, "x", headers={"retry-after": wait})
                self.assertEqual(self.w.sync().status, "error")
                account = self.w.reload()
                assert account.next_sync_at is not None
                self.assertEqual((account.next_sync_at - NOW).total_seconds(), expected)
        self.assertEqual(self.w.sync().status, "ok")
        self.assertIsNone(self.w.reload().error_since)
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            error_since=NOW - timedelta(hours=25)
        )
        self.ms.fail("/messages", 429)
        self.assertEqual(self.w.sync().status, "paused")

    def test_the_app_credential_never_pauses_an_account(self) -> None:
        with override_settings(SUNO_MS_CLIENT_SECRET="vencida"):
            MailAccount.objects.filter(pk=self.w.account.pk).update(
                error_since=NOW - timedelta(hours=48)
            )
            with self.assertLogs("suno.correspondence.mail_sync", logging.ERROR):
                logging.getLogger("suno.correspondence").setLevel(logging.ERROR)
                for _ in range(4):
                    self.assertEqual(self.w.sync().status, "app_unavailable")
        account = self.w.reload()
        self.assertEqual((account.status, account.failure_count), ("active", 0))
        self.assertIn("no está disponible", account.last_error)
        self.assertEqual(self.w.sync().status, "ok")
        self.assertEqual(self.w.reload().last_error, "")

    def test_server_errors_wait_longer_each_time_and_pause_after_a_day(self) -> None:
        for status in (500, 502, 503):
            self.ms.fail("/messages", status)
            self.assertEqual(self.w.sync().status, "error")
        self.assertEqual(self.w.reload().failure_count, 3)
        self.ms.fail("/messages", 500)
        self.assertEqual(self.w.sync(now=NOW + timedelta(hours=25)).status, "paused")

    def test_a_token_that_cannot_be_decrypted(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(secret=b"basura")
        self.assertEqual(self.w.sync().status, "error")
        self.assertIn("vuelve a conectar", self.w.reload().last_error)


class LinkTests(MicrosoftTestCase):
    def test_accepted_and_rejected(self) -> None:
        root = "https://graph.microsoft.com/v1.0"
        for url in (
            f"{root}/me/mailFolders/inbox/messages/delta?$deltatoken=x",
            f"{root}/me/mailfolders('AQMk-_=')/messages/delta?$skiptoken=x",
            f"{root}/users/obra%40constructora.com/mailFolders/inbox/messages?$skip=50",
            f"{root}/users('obra%40constructora.com')/mailFolders('inbox')/messages/delta()?$x=1",
            f"{root}/me/mailFolders/inbox/messages/microsoft.graph.delta?$deltatoken=x",
        ):
            with self.subTest(url=url):
                self.assertTrue(is_messages_link(url))
        for url in (
            "https://atacante.com/v1.0/me/mailFolders/inbox/messages/delta",
            "http://graph.microsoft.com/v1.0/me/mailFolders/inbox/messages/delta",
            "https://graph.microsoft.com:444/v1.0/me/mailFolders/inbox/messages/delta",
            "https://graph.microsoft.com@atacante.com/v1.0/me/mailFolders/inbox/messages",
            f"{root}/me/sendMail",
            f"{root}/me/mailFolders/inbox/messages/AAk1/$value",
            f"{root}/me/mailFolders/../messages",
            f"{root}/users/x/y/mailFolders/inbox/messages",
        ):
            with self.subTest(url=url):
                self.assertFalse(is_messages_link(url))

    def test_a_link_to_another_server_stops_the_run_without_sending_the_token(self) -> None:
        for name in ("@odata.nextLink", "@odata.deltaLink"):
            with self.subTest(name=name):
                bad = "https://atacante.com/v1.0/me/mailFolders/inbox/messages/delta?x=1"
                self.ms.force("/delta", reply(200, {"value": [], name: bad}))
                self.assertEqual(self.w.sync().status, "error")
                self.assertFalse(self.ms.urls("atacante.com"))
                self.assertEqual(self.w.cursor().delta_link, "")

    def test_a_tampered_stored_link_is_not_followed(self) -> None:
        self.w.sync()
        MailFolderCursor.objects.filter(account=self.w.account).update(
            delta_link="https://atacante.com/x"
        )
        self.assertEqual(self.w.sync().status, "error")
        self.assertFalse(self.ms.urls("atacante.com"))

    def test_an_unexpected_answer_is_a_protocol_failure(self) -> None:
        answers: tuple[Any, ...] = (
            b"<html>",
            {"value": "x"},
            {"value": [{"subject": "sin id"}]},
            {"value": []},
        )
        for data in answers:
            with self.subTest(data=data):
                self.ms.force("/delta", reply(200, data))
                self.assertEqual(self.w.sync().status, "error")
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_ms_sync.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.ms_graph'`.

- [ ] **Step 4: `Item` con la identidad de Graph**

Cambios en `server/suno/correspondence/mail_reader.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_reader.py
+++ b/server/suno/correspondence/mail_reader.py
@@ -10,6 +10,7 @@
 un avance que no ocurrió.
 
 - `imap_reader.ImapReader`: C2, sin cambio de comportamiento.
+- `graph_reader.GraphReader`: Microsoft Graph (C3).
 """
 
 from __future__ import annotations
@@ -86,11 +87,18 @@
     """Un correo por leer: lo que hace falta para decidir antes de descargarlo."""
 
     headers: HeaderInfo
+    #: Bytes del correo; 0 si el proveedor no lo dice.
     size: int
-    #: El `.eml` completo; `None` si ya no está.
+    #: El `.eml` completo; `None` si ya no está. Puede lanzar `MessageTooLarge`.
     fetch: Callable[[], bytes | None]
-    uidvalidity: int
-    uid: int
+    #: Identidad en IMAP…
+    uidvalidity: int | None = None
+    uid: int | None = None
+    #: … o en Microsoft Graph (id inmutable). Exactamente una de las dos.
+    external_id: str = ""
+    conversation_id: str = ""
+    #: `False`: `headers` sale de los metadatos del proveedor y se completa con el `.eml`.
+    complete: bool = True
 
 
 class Reader(Protocol):
```

- [ ] **Step 5: Cabeceras de los metadatos**

Cambios en `server/suno/correspondence/eml.py` (`git apply`):

```diff
--- a/server/suno/correspondence/eml.py
+++ b/server/suno/correspondence/eml.py
@@ -10,6 +10,7 @@
   válida usa la fecha de llegada).
 - C2: `parse_headers` lee solo las cabeceras (lo que trae `BODY.PEEK[HEADER]`), con
   `In-Reply-To`, `References` y `Bcc`, para decidir antes de descargar el cuerpo.
+- C3: Microsoft da esos datos como metadatos; `merge_headers` los completa con el `.eml`.
 """
 
 from __future__ import annotations
@@ -36,6 +37,8 @@
     "ParsedEmail",
     "clean_file_name",
     "html_to_text",
+    "merge_headers",
+    "message_ids",
     "parse_eml",
     "parse_headers",
 ]
@@ -219,12 +222,33 @@
     return moment.astimezone(tz).date()
 
 
+def message_ids(value: str, limit: int) -> tuple[str, ...]:
+    """Los `<id@dominio>` de una cabecera `In-Reply-To` o `References`."""
+    return tuple(_MESSAGE_IDS.findall(value)[:limit])
+
+
 def _ids(message: Message, header: str, limit: int) -> tuple[str, ...]:
     try:
         value = str(message.get(header) or "")
     except _PARSE_ERRORS:
         return ()
-    return tuple(_MESSAGE_IDS.findall(value)[:limit])
+    return message_ids(value, limit)
+
+
+def merge_headers(message: HeaderInfo, metadata: HeaderInfo) -> HeaderInfo:
+    """C3: las cabeceras del `.eml`, completadas con los metadatos del proveedor. Un enviado de
+    Outlook no siempre trae `Bcc` en su MIME, y un borrador enviado puede no traer `Date`."""
+    return HeaderInfo(
+        sender=message.sender or metadata.sender,
+        to=message.to or metadata.to,
+        cc=message.cc or metadata.cc,
+        bcc=message.bcc or metadata.bcc,
+        subject=message.subject or metadata.subject,
+        message_id=message.message_id or metadata.message_id,
+        in_reply_to=message.in_reply_to or metadata.in_reply_to,
+        references=message.references or metadata.references,
+        sent_at=message.sent_at or metadata.sent_at,
+    )
 
 
 def parse_headers(data: bytes, *, tz: tzinfo) -> HeaderInfo:
```

- [ ] **Step 6: Graph**

Crear `server/suno/correspondence/ms_graph.py`:

```python
"""Microsoft Graph, solo lectura (correspondencia C3, spec 3.2 y 3.4).

- Todas las peticiones son `GET` a `graph.microsoft.com` con el token de acceso en la cabecera y
  `Prefer: IdType="ImmutableId"` (el id no cambia al mover el correo de carpeta).
- `@odata.nextLink` y `@odata.deltaLink` se siguen con ese mismo token, así que se comprueban
  antes: servidor, esquema y que apunten a los correos de una carpeta de ese buzón.
- Los errores salen con un tipo y un mensaje fijo. Al log van el estado y el código de Microsoft,
  nunca el texto ni la dirección (lleva el correo del buzón y las marcas de lectura).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote, unquote, urlencode, urlsplit

from .eml import MAX_EML_BYTES
from .mail_reader import AUTH, NETWORK, PROTOCOL, ReaderError
from .mail_secrets import Secret
from .ms_http import GRAPH_HOST, UNEXPECTED, HttpResponse, MicrosoftHttp, json_object
from .ms_throttle import DOWN, THROTTLED, TRY_LATER, retry_after

__all__ = [
    "PAGE_SIZE",
    "AccessDenied",
    "GraphClient",
    "MessageUnavailable",
    "Page",
    "SyncReset",
    "graph_time",
    "is_messages_link",
]

logger = logging.getLogger(__name__)

ROOT = f"https://{GRAPH_HOST}/v1.0"
PAGE_SIZE = 50
#: Lo que hace falta para decidir sin descargar el correo.
SELECT = ",".join(
    (
        "id", "conversationId", "internetMessageId", "subject", "from", "toRecipients",
        "ccRecipients", "bccRecipients", "receivedDateTime", "sentDateTime", "isDraft",
        "internetMessageHeaders",
    )
)  # fmt: skip
REJECTED = "Microsoft rechazó el acceso al buzón."
#: Códigos con los que Graph dice que la marca de lectura ya no sirve (además de `410`).
_RESET = frozenset({"syncstatenotfound", "syncstateinvalid", "resyncrequired"})
_CODE = re.compile(r"^[A-Za-z0-9_.]{1,80}$")
#: `/v1.0/me/mailFolders/inbox/messages/delta`, o con paréntesis: `users('x')/mailFolders('y')`.
_LINK = re.compile(
    r"/v1\.0/(?:me|users(?:/[^/'()]+|\('[^/'()]+'\)))"
    r"/mailfolders(?:/[^/'()]+|\('[^/'()]+'\))"
    r"/messages(?:/(?:microsoft\.graph\.)?delta(?:\(\))?)?",
    re.IGNORECASE,
)


class SyncReset(Exception):
    """Microsoft ya no reconoce el `deltaLink`: hay que volver a leer desde una fecha."""


class AccessDenied(Exception):
    """`403` o `404` del buzón o de la carpeta."""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(status)


class MessageUnavailable(Exception):
    """Microsoft no entrega **ese** correo (protegido o dañado): no es una falla de la cuenta."""


@dataclass(frozen=True)
class Page:
    rows: tuple[dict[str, Any], ...]
    #: La página siguiente, o vacío.
    next_link: str
    #: Solo en `delta` y en la última página: por dónde seguir la próxima vez.
    delta_link: str


def is_messages_link(url: str) -> bool:
    """¿Es una página de correos de una carpeta en Microsoft Graph?"""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    path = unquote(parts.path)
    return (
        parts.scheme == "https"
        and parts.netloc.lower() == GRAPH_HOST
        and ".." not in path
        and _LINK.fullmatch(path) is not None
    )


def graph_time(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class GraphClient:
    """`mailbox` vacío: el buzón de quien autorizó (`/me`). Si no, un buzón compartido."""

    def __init__(self, http: MicrosoftHttp, access: Secret, mailbox: str = "") -> None:
        self.http = http
        self._access = access
        self.base = f"{ROOT}/users/{quote(mailbox, safe='')}" if mailbox else f"{ROOT}/me"

    # --- Peticiones ---------------------------------------------------------------------

    def _get(self, url: str, *, limit: int | None = None) -> HttpResponse:
        headers = {
            "Authorization": f"Bearer {self._access}",
            "Prefer": f'IdType="ImmutableId", odata.maxpagesize={PAGE_SIZE}',
        }
        if limit is None:
            return self.http.request("GET", url, headers={**headers, "Accept": "application/json"})
        return self.http.request("GET", url, headers=headers, limit=limit)

    def _failure(self, response: HttpResponse) -> Exception:
        error = json_object(response).get("error")
        raw = str(error.get("code") or "") if isinstance(error, dict) else ""
        code = raw if _CODE.match(raw) else ""
        logger.warning("Microsoft Graph respondió %s %s.", response.status, code)
        wait = retry_after(response.headers)
        if response.status == 429 or (response.status == 503 and wait is not None):
            return ReaderError(THROTTLED, TRY_LATER, retry_after=wait, code=code)
        if response.status == 410 or code.lower() in _RESET:
            return SyncReset()
        if response.status == 401:
            return ReaderError(AUTH, REJECTED, code=code)
        if response.status in (403, 404):
            return AccessDenied(response.status)
        if response.status >= 500:
            return ReaderError(NETWORK, DOWN, retry_after=wait, code=code)
        return ReaderError(PROTOCOL, UNEXPECTED, code=code)

    def get_json(self, url: str) -> dict[str, Any]:
        response = self._get(url)
        if response.status != 200:
            raise self._failure(response)
        return json_object(response)

    # --- Correos ------------------------------------------------------------------------

    def messages_url(self, folder: str, since: datetime) -> str:
        """Los correos de una carpeta desde una fecha, del más viejo al más nuevo. Sin el tope de
        5000 que `$filter` tiene en `delta`."""
        return self._url(
            folder, "messages", since, {"$orderby": "receivedDateTime asc", "$top": str(PAGE_SIZE)}
        )

    def delta_url(self, folder: str, since: datetime) -> str:
        """El comienzo del seguimiento: después, solo los correos creados."""
        return self._url(folder, "messages/delta", since, {"changeType": "created"})

    def _url(self, folder: str, what: str, since: datetime, extra: dict[str, str]) -> str:
        query = {
            "$filter": f"receivedDateTime ge {graph_time(since)}",
            "$select": SELECT,
            **extra,
        }
        return f"{self.base}/mailFolders/{folder}/{what}?{urlencode(query, quote_via=quote)}"

    def page(self, url: str) -> Page:
        data = self.get_json(url)
        rows = data.get("value")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ReaderError(PROTOCOL, UNEXPECTED)
        return Page(
            rows=tuple(rows),
            next_link=self._link(data.get("@odata.nextLink")),
            delta_link=self._link(data.get("@odata.deltaLink")),
        )

    def _link(self, value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str) or not is_messages_link(value):
            raise ReaderError(PROTOCOL, UNEXPECTED)
        return value

    def mime(self, message_id: str, *, patient: bool = True) -> bytes | None:
        """El `.eml` (`$value`), o `None` si ya no está. Un correo que Microsoft no entrega lanza
        `MessageUnavailable`; si la falla es del servidor, solo cuando `patient` es `False` (ya se
        intentó en varias corridas)."""
        url = f"{self.base}/messages/{quote(message_id, safe='')}/$value"
        response = self._get(url, limit=MAX_EML_BYTES)
        if response.status == 200:
            return response.body
        if response.status in (404, 410):
            return None
        failure = self._failure(response)
        if isinstance(failure, AccessDenied | SyncReset):
            raise MessageUnavailable
        if isinstance(failure, ReaderError):
            client_error = failure.kind == PROTOCOL
            if client_error or (failure.kind == NETWORK and not patient):
                raise MessageUnavailable
        raise failure

    def check_folder(self, folder: str) -> None:
        """Lee la carpeta (sin correos): comprueba el acceso al buzón."""
        self.get_json(f"{self.base}/mailFolders/{folder}?$select=id")

    def profile(self) -> dict[str, Any]:
        return self.get_json(f"{ROOT}/me?$select=mail,userPrincipalName")

    def aliases(self) -> tuple[str, ...]:
        """Las demás direcciones de una cuenta de empresa (`proxyAddresses`)."""
        found = self.get_json(f"{ROOT}/me?$select=proxyAddresses").get("proxyAddresses")
        rows = found if isinstance(found, list) else []
        return tuple(str(row)[5:].lower() for row in rows if str(row).lower().startswith("smtp:"))
```

- [ ] **Step 7: El lector**

Crear `server/suno/correspondence/graph_reader.py`:

```python
"""Lector de Microsoft 365 y Outlook (correspondencia C3, spec 3.2).

Dos fases por carpeta (⚑D6):

1. **Lo anterior:** `messages` desde `since`, del más viejo al más nuevo, hasta llegar al
   presente. No se empieza con `messages/delta` porque con `$filter` entrega **como mucho 5000
   correos** y un buzón con más perdería el resto en silencio. El avance es la fecha del último
   correo leído (`MailFolderCursor.read_from`).
2. **Lo nuevo:** `messages/delta` desde un día antes, con `changeType=created`. El avance es la
   dirección que devuelve Microsoft (`delta_link`).

Si Microsoft rechaza el `delta_link` (`410`, `syncStateNotFound`, o `403` al seguirlo en un buzón
compartido), se vuelve a la fase 1 desde un día antes de la última ronda **completa**. Nada se
pierde y la deduplicación evita repetir. Si el buzón compartido no admite `delta`, la cuenta se
queda en la fase 1: más lecturas, el mismo resultado.

El avance se guarda al terminar cada página. Si la corrida se corta a la mitad, la página se
repite: los correos ya guardados se saltan por su id.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Generator, Iterator
from datetime import datetime, timedelta
from datetime import time as clock_time
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import MailAccount, MailFolderCursor, MailFolderRole, MailMessage
from suno.core.scoping import scoped_qs

from .eml import MAX_MESSAGE_ID, MAX_REFERENCES, MAX_SUBJECT, Address, HeaderInfo, message_ids
from .mail_reader import PROTOCOL, Item, LeaseLost, ReaderError, SyncReport
from .mail_secrets import decrypt_secret
from .ms_config import MicrosoftConfig
from .ms_graph import AccessDenied, GraphClient, Page, SyncReset
from .ms_http import UNEXPECTED, MicrosoftHttp, Transport
from .ms_identity import PERMISSION, PERMISSION_LOST, refresh_tokens

__all__ = ["MAILBOX", "MAILBOX_LOST", "GraphReader", "metadata_headers", "open_graph_reader"]

logger = logging.getLogger(__name__)

#: Falla propia: el token sirve, pero el buzón compartido ya no se puede leer.
MAILBOX = "mailbox"
MAILBOX_LOST = "La persona que conectó la cuenta ya no tiene acceso a este buzón."
NO_MAILBOX = "Microsoft no encontró el buzón de esta cuenta."
#: Nombres fijos de Graph (no dependen del idioma del buzón).
FOLDERS = ((str(MailFolderRole.INBOX), "inbox"), (str(MailFolderRole.SENT), "sentitems"))
#: Cuánto se repite al pasar de una fase a otra: relojes distintos y entregas tardías.
MARGIN = timedelta(days=1)
#: Cuánto se repite entre dos corridas de la primera fase.
OVERLAP = timedelta(minutes=10)
MAX_EXTERNAL_ID = 1024
MAX_CONVERSATION_ID = 512
#: Con estas fallas seguidas, un correo que Microsoft no entrega se da por dañado.
GIVE_UP_AFTER = 3


def _addresses(value: Any) -> tuple[Address, ...]:
    found: list[Address] = []
    for item in value if isinstance(value, list) else [value]:
        data = item.get("emailAddress") if isinstance(item, dict) else None
        if not isinstance(data, dict):
            continue
        email = str(data.get("address") or "").strip().lower()
        if "@" in email and email.rsplit("@", 1)[-1]:
            found.append(Address(name=str(data.get("name") or "").strip(), email=email))
    return tuple(found)


def _moment(value: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def metadata_headers(row: dict[str, Any]) -> HeaderInfo:
    """Los metadatos de Graph como las cabeceras de C2. `In-Reply-To` y `References` solo vienen
    en `internetMessageHeaders`, que en un enviado puede faltar."""
    raw = row.get("internetMessageHeaders")
    named: dict[str, str] = {}
    for header in raw if isinstance(raw, list) else []:
        if isinstance(header, dict):
            named.setdefault(str(header.get("name")).lower(), str(header.get("value") or ""))
    senders = _addresses(row.get("from"))
    in_reply_to = message_ids(named.get("in-reply-to", ""), 1)
    return HeaderInfo(
        sender=senders[0] if senders else None,
        to=_addresses(row.get("toRecipients")),
        cc=_addresses(row.get("ccRecipients")),
        bcc=_addresses(row.get("bccRecipients")),
        subject=" ".join(str(row.get("subject") or "").split())[:MAX_SUBJECT],
        message_id=str(row.get("internetMessageId") or "").strip()[:MAX_MESSAGE_ID],
        in_reply_to=in_reply_to[0] if in_reply_to else "",
        references=message_ids(named.get("references", ""), MAX_REFERENCES),
        sent_at=_moment(row.get("sentDateTime")),
    )


class _Budget:
    """Los correos nuevos de una carpeta en esta corrida (`MAIL_SYNC_BATCH`)."""

    def __init__(self) -> None:
        self.seen = 0

    @property
    def spent(self) -> bool:
        return self.seen >= int(settings.MAIL_SYNC_BATCH)


class GraphReader:
    def __init__(
        self, ctx: RequestContext, account: MailAccount, client: GraphClient, started: datetime
    ) -> None:
        self.ctx = ctx
        self.account = account
        self.client = client
        #: Antes de la primera petición: lo recibido antes de esta hora ya está en Microsoft.
        self.started = started

    @property
    def bytes_read(self) -> int:
        return self.client.http.bytes_read

    def cursors(self) -> list[MailFolderCursor]:
        return [
            scoped_qs(self.ctx, MailFolderCursor).get_or_create(
                account=self.account,
                role=role,
                defaults={"org_id": self.ctx.org_id, "name": name},
            )[0]
            for role, name in FOLDERS
        ]

    def close(self) -> None:
        """Cada petición cierra su conexión: no queda nada abierto."""

    # --- Lectura ------------------------------------------------------------------------

    def items(
        self, cursor: MailFolderCursor, report: SyncReport, expired: Callable[[], bool]
    ) -> Iterator[Item]:
        budget = _Budget()
        if cursor.delta_link:
            try:
                yield from self._delta(cursor, cursor.delta_link, report, expired, budget)
            except (SyncReset, AccessDenied) as exc:
                logger.warning(
                    "Cuenta %s: Microsoft rechazó la marca de %s (%s); se lee por fecha.",
                    self.account.pk, cursor.role, type(exc).__name__,
                )  # fmt: skip
                back = cursor.read_from - MARGIN if cursor.read_from is not None else None
                self._save(cursor, delta_link="", read_from=back)
            else:
                return
        try:
            finished = yield from self._previous(cursor, report, expired, budget)
        except AccessDenied as exc:
            if self.account.is_shared and cursor.role == MailFolderRole.SENT:
                # Pueden haber compartido solo Recibidos: se sigue sin Enviados, como C2 cuando
                # no encuentra la carpeta (⚑D9).
                logger.warning("Cuenta %s: sin acceso a los enviados.", self.account.pk)
                return
            raise self._denied(exc) from exc
        except SyncReset as exc:
            raise ReaderError(PROTOCOL, UNEXPECTED) from exc
        if not finished:
            report.partial = True
            return
        url = self.client.delta_url(cursor.name, max(self._since(), self.started - MARGIN))
        try:
            yield from self._delta(cursor, url, report, expired, budget)
        except AccessDenied:
            # La carpeta se acaba de leer: lo que no se admite es `delta` (⚑D7).
            logger.warning("Cuenta %s: sin `delta` en %s.", self.account.pk, cursor.role)
        except SyncReset as exc:
            raise ReaderError(PROTOCOL, UNEXPECTED) from exc

    def _since(self) -> datetime:
        tz = ZoneInfo(settings.TIME_ZONE)
        return datetime.combine(self.account.since, clock_time.min, tzinfo=tz)

    def _previous(
        self,
        cursor: MailFolderCursor,
        report: SyncReport,
        expired: Callable[[], bool],
        budget: _Budget,
    ) -> Generator[Item, None, bool]:
        """Fase 1. Devuelve si llegó al presente."""
        before = cursor.read_from
        start = self._since() if before is None else max(self._since(), before - OVERLAP)
        url = self.client.messages_url(cursor.name, start)
        while url:
            page = self.client.page(url)
            yield from self._page(page, budget)
            received = [m for m in (_moment(r.get("receivedDateTime")) for r in page.rows) if m]
            latest = max([*received, *([cursor.read_from] if cursor.read_from else [])],
                         default=None)  # fmt: skip
            self._save(cursor, delta_link="", read_from=latest)
            # Solo se para si se avanzó: si no, la próxima corrida empezaría en el mismo sitio.
            moved = latest is not None and (before is None or latest > before)
            if page.next_link and (expired() or (budget.spent and moved)):
                return False
            url = page.next_link
        return True

    def _delta(
        self,
        cursor: MailFolderCursor,
        url: str,
        report: SyncReport,
        expired: Callable[[], bool],
        budget: _Budget,
    ) -> Iterator[Item]:
        """Fase 2. `read_from` solo avanza al completar la ronda."""
        while True:
            page = self.client.page(url)
            yield from self._page(page, budget)
            if page.delta_link:
                self._save(cursor, delta_link=page.delta_link, read_from=self.started)
                return
            if not page.next_link or page.next_link == url:
                raise ReaderError(PROTOCOL, UNEXPECTED)
            url = page.next_link
            self._save(cursor, delta_link=url, read_from=cursor.read_from)
            if expired() or budget.spent:
                report.partial = True
                return

    def _page(self, page: Page, budget: _Budget) -> Iterator[Item]:
        """Los correos de la página que no se conocen, del más viejo al más nuevo: `delta` no
        garantiza el orden y un hilo se arma desde su primer correo."""
        rows = [row for row in page.rows if "@removed" not in row and not row.get("isDraft")]
        ids = [self._id(row) for row in rows]
        known = set(
            scoped_qs(self.ctx, MailMessage)
            .filter(account=self.account, external_id__in=ids)
            .values_list("external_id", flat=True)
        )
        rows.sort(key=lambda row: str(row.get("receivedDateTime") or ""))
        for row in rows:
            external_id = self._id(row)
            if external_id in known:
                continue
            known.add(external_id)
            budget.seen += 1
            conversation = str(row.get("conversationId") or "")
            yield Item(
                headers=metadata_headers(row),
                size=0,
                fetch=self._fetcher(external_id),
                external_id=external_id,
                conversation_id=conversation if len(conversation) <= MAX_CONVERSATION_ID else "",
                complete=False,
            )

    @staticmethod
    def _id(row: dict[str, Any]) -> str:
        value = row.get("id")
        if not isinstance(value, str) or not 0 < len(value) <= MAX_EXTERNAL_ID:
            raise ReaderError(PROTOCOL, UNEXPECTED)
        return value

    def _fetcher(self, external_id: str) -> Callable[[], bytes | None]:
        patient = self.account.failure_count < GIVE_UP_AFTER

        def fetch() -> bytes | None:
            return self.client.mime(external_id, patient=patient)

        return fetch

    def _save(
        self, cursor: MailFolderCursor, *, delta_link: str, read_from: datetime | None
    ) -> None:
        """Por consulta y no con `save()`: si el gestor cambió la cuenta, la fila ya no está."""
        cursor.delta_link, cursor.read_from = delta_link, read_from
        scoped_qs(self.ctx, MailFolderCursor).filter(pk=cursor.pk).update(
            delta_link=delta_link, read_from=read_from
        )

    def _denied(self, exc: AccessDenied) -> ReaderError:
        if self.account.is_shared:
            return ReaderError(MAILBOX, MAILBOX_LOST)
        if exc.status == 403:
            return ReaderError(PERMISSION, PERMISSION_LOST)
        return ReaderError(PROTOCOL, NO_MAILBOX)


def open_graph_reader(
    ctx: RequestContext,
    account: MailAccount,
    config: MicrosoftConfig,
    *,
    save_token: Callable[[str], bool],
    started: datetime | None = None,
    transport: Transport | None = None,
) -> GraphReader:
    """Cambia el token de renovación por uno de acceso. El de renovación nuevo se guarda **antes**
    de leer: si el proceso muere después, la cuenta sigue funcionando."""
    http = MicrosoftHttp(
        timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
        # Plazo absoluto real, como en IMAP (no el reloj de las pruebas).
        deadline=time.monotonic() + float(settings.MAIL_SYNC_HARD_LIMIT_SECONDS),
        transport=transport,
    )
    current = decrypt_secret(account.pk, account.secret)
    tokens = refresh_tokens(http, config, refresh=current, shared=account.is_shared)
    if tokens.refresh and tokens.refresh != current and not save_token(tokens.refresh):
        raise LeaseLost
    client = GraphClient(http, tokens.access, account.address if account.is_shared else "")
    return GraphReader(ctx, account, client, started or timezone.now())
```

- [ ] **Step 8: `mail_sync`: elegir el lector, guardar el token y las fallas de Microsoft**

Cambios en `server/suno/correspondence/mail_sync.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_sync.py
+++ b/server/suno/correspondence/mail_sync.py
@@ -7,7 +7,8 @@
    otro proceso que llegue a la vez no la lee. Se suelta al terminar (y vence solo si el proceso
    muere).
 2. Un **lector** según el proveedor (`mail_reader.Reader`, C3): abre la sesión, dice qué carpetas
-   se leen y entrega los correos nuevos de cada una. El de IMAP es `imap_reader`.
+   se leen y entrega los correos nuevos de cada una. El de IMAP es `imap_reader`; el de
+   Microsoft, `graph_reader`.
 3. Hasta `MAIL_SYNC_BATCH` correos por carpeta y `MAIL_SYNC_BUDGET_SECONDS` por cuenta (⚑D7): lo
    demás queda para la siguiente corrida.
 4. Por correo: decisión con las cabeceras, y el cuerpo solo si entra. Un correo que revienta por
@@ -17,6 +18,11 @@
 Errores de conexión o de autenticación: la cuenta pasa a `error`, espera el doble cada vez
 (hasta 1 h) y a las 24 h de racha pasa a `paused`. Tres fallas **de autenticación** seguidas la
 pausan antes (⚑D10): reintentar una contraseña mala bloquea el buzón en algunos proveedores.
+
+Microsoft (C3, spec 3.4): un permiso retirado o un buzón compartido sin acceso pausan **de
+inmediato** (reintentar no sirve); `Retry-After` manda sobre la espera creciente, con el mismo
+tope de 1 h; y una credencial inválida de la app de SUNO no es culpa de la cuenta: no cuenta como
+falla ni la pausa.
 """
 
 from __future__ import annotations
@@ -27,6 +33,7 @@
 from collections.abc import Callable
 from datetime import datetime, timedelta
 from typing import Any
+from zoneinfo import ZoneInfo
 
 from django.conf import settings
 from django.db import transaction
@@ -46,7 +53,8 @@
 from suno.core.scoping import mail_ingest_user, scoped_qs
 
 from .classify import IGNORE
-from .eml import MAX_EML_BYTES
+from .eml import MAX_EML_BYTES, merge_headers, parse_headers
+from .graph_reader import MAILBOX, open_graph_reader
 from .imap import Connector
 from .imap_reader import SENT_NAMES, open_imap_reader, pick_sent_folder
 from .mail_ingest import (
@@ -58,6 +66,7 @@
     classify_headers,
     ingest_message,
     load_rules,
+    locked_cursor,
     record_too_large,
 )
 from .mail_net import MailTargetRejected, Resolver
@@ -67,11 +76,15 @@
     PROTOCOL,
     Item,
     LeaseLost,
+    MessageTooLarge,
     Reader,
     ReaderError,
     SyncReport,
 )
-from .mail_secrets import MailSecretError, ingest_configured
+from .mail_secrets import MailSecretError, encrypt_secret, ingest_configured
+from .ms_config import load_config
+from .ms_http import Transport
+from .ms_identity import APP, PERMISSION
 
 __all__ = [
     "AUTH_FAILURES_TO_PAUSE",
@@ -94,6 +107,10 @@
 QUARANTINED = "No se pudo procesar este correo: ábrelo en el webmail."
 PAUSED_24H = "Lleva 24 horas fallando: la cuenta quedó en pausa. Revisa y reanúdala."
 PAUSED_AUTH = "El servidor rechazó la contraseña tres veces: la cuenta quedó en pausa."
+PAUSED_MICROSOFT = "Pasó tres veces seguidas: la cuenta quedó en pausa. Vuelve a conectarla."
+RECONNECT = "El permiso guardado no se puede descifrar: vuelve a conectar la cuenta."
+#: Espera si falla la credencial de la app de SUNO: las cuentas vuelven solas al corregirla.
+APP_RETRY = timedelta(minutes=15)
 UNEXPECTED = "La lectura falló por un error inesperado; se reintentará."
 
 
@@ -161,23 +178,69 @@
     )
 
 
+def _store_token(
+    ctx: RequestContext, account: MailAccount, owner: str, refresh: str, now: datetime
+) -> bool:
+    """Guarda el token de renovación nuevo si la cuenta sigue siendo de esta corrida y nadie
+    cambió la credencial entretanto (el gestor la volvió a conectar o la desactivó)."""
+    new = encrypt_secret(account.pk, refresh)
+    stored = (
+        scoped_qs(ctx, MailAccount)
+        .filter(pk=account.pk, sync_lease_owner=owner, secret=bytes(account.secret))
+        .update(secret=new, updated_at=now)
+    )
+    if stored == 1:
+        account.secret = new
+    return stored == 1
+
+
+def _mark_app_failure(
+    ctx: RequestContext, account: MailAccount, message: str, now: datetime
+) -> str:
+    """La credencial de la app de SUNO no sirve: se avisa y se espera, sin contarla como falla de
+    la cuenta."""
+    logger.error("Microsoft rechazó la credencial de la app de SUNO: revisa SUNO_MS_CLIENT_SECRET.")
+    scoped_qs(ctx, MailAccount).filter(pk=account.pk).update(
+        last_error=message[:300], last_error_at=now, next_sync_at=now + APP_RETRY
+    )
+    return "app_unavailable"
+
+
 def _mark_failure(
-    ctx: RequestContext, account: MailAccount, kind: str, message: str, now: datetime
+    ctx: RequestContext,
+    account: MailAccount,
+    kind: str,
+    message: str,
+    now: datetime,
+    retry_after: timedelta | None = None,
 ) -> str:
     """Espera creciente (el intervalo, el doble, … hasta 1 h) y pausa a las 24 h o a la tercera
     falla de autenticación. Devuelve el estado nuevo."""
+    if kind == APP:
+        return _mark_app_failure(ctx, account, message, now)
     with transaction.atomic():
         row = scoped_qs(ctx, MailAccount).select_for_update().get(pk=account.pk)
+        if row.is_microsoft and bytes(row.secret) != bytes(account.secret):
+            # La volvieron a conectar durante la corrida: la falla es del token anterior.
+            return row.status
         failures = row.failure_count + 1
         auth_failures = row.auth_failure_count + 1 if kind == AUTH else 0
         since = row.error_since or now
         delay = min(_interval() * (2 ** min(failures - 1, 12)), MAX_BACKOFF)
+        if retry_after is not None:
+            delay = min(retry_after, MAX_BACKOFF)
         status = str(MailAccountStatus.ERROR)
         text = message[:300]
-        if now - since >= PAUSE_AFTER:
+        if kind in (PERMISSION, MAILBOX):
+            status = str(MailAccountStatus.PAUSED)
+        elif now - since >= PAUSE_AFTER:
             status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_24H}"[:300]
         elif auth_failures >= AUTH_FAILURES_TO_PAUSE:
-            status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_AUTH}"[:300]
+            why = PAUSED_MICROSOFT if row.is_microsoft else PAUSED_AUTH
+            status, text = str(MailAccountStatus.PAUSED), f"{message} {why}"[:300]
+        if kind == PERMISSION:
+            # El token ya no sirve: no se guarda (mismo criterio que al desactivar, ⚑D12 de C2).
+            row.secret = b""
         before = row.status
         if row.status in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR):
             row.status = status
@@ -190,7 +253,7 @@
         row.save(
             update_fields=[
                 "status", "last_error", "last_error_at", "error_since", "failure_count",
-                "auth_failure_count", "next_sync_at",
+                "auth_failure_count", "next_sync_at", "secret",
             ]
         )  # fmt: skip
         if row.status == MailAccountStatus.PAUSED and before != MailAccountStatus.PAUSED:
@@ -211,8 +274,8 @@
 ) -> None:
     headers = item.headers
     with transaction.atomic():
-        locked = scoped_qs(ctx, MailFolderCursor).select_for_update().get(pk=cursor.pk)
-        if locked.last_uid >= item.uid:
+        locked = locked_cursor(ctx, cursor.pk, item.uidvalidity, item.uid, item.external_id)
+        if locked is None:
             return
         scoped_qs(ctx, MailMessage).create(
             org_id=ctx.org_id,
@@ -221,6 +284,8 @@
             folder_name=locked.name,
             uid=item.uid,
             uidvalidity=item.uidvalidity,
+            external_id=item.external_id,
+            conversation_id=item.conversation_id,
             size=item.size,
             message_id="",
             from_address=headers.sender.email[:254] if headers.sender else "",
@@ -231,8 +296,9 @@
             note=QUARANTINED,
             received_at=timezone.now(),
         )
-        locked.last_uid = item.uid
-        locked.save(update_fields=["last_uid"])
+        if item.uid is not None:
+            locked.last_uid = item.uid
+            locked.save(update_fields=["last_uid"])
 
 
 def _sync_folder(
@@ -265,7 +331,8 @@
         except ReaderError:
             raise
         except Exception:  # noqa: BLE001 — ⚑D18: el correo va a la bandeja y la cuenta sigue
-            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", item.uid, account.pk)
+            which = item.uid if item.uid is not None else item.external_id
+            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", which, account.pk)
             _quarantine(ctx, account, cursor, item)
             outcome = Outcome("unreadable")
         report.add(outcome.kind)
@@ -281,30 +348,47 @@
 ) -> Outcome:
     folder, headers = cursor.role, item.headers
     uidvalidity, uid = item.uidvalidity, item.uid
+    identity = {"external_id": item.external_id, "conversation_id": item.conversation_id}
     if already_seen(ctx, account, headers.message_id, ""):
         # Spec 2, paso 5, antes de descargar: ya se leyó en otra carpeta o cuenta, o ya está
         # radicado a mano.
         advance(ctx, cursor.pk, uidvalidity, uid)
         return Outcome(DUPLICATE)
-    decision, index = classify_headers(ctx, account, folder, headers, rules)
+    decision, index = classify_headers(
+        ctx, account, folder, headers, rules, conversation_id=item.conversation_id
+    )
     if decision.action == IGNORE:
         advance(ctx, cursor.pk, uidvalidity, uid)
         return Outcome(IGNORED)
-    if item.size > MAX_EML_BYTES:
+
+    def too_large(size: int) -> Outcome:
         return record_too_large(
-            ctx, account, cursor.pk, folder, uidvalidity, uid, item.size, headers, decision
+            ctx, account, cursor.pk, folder, uidvalidity, uid, size, headers, decision, **identity
         )
-    raw = item.fetch()
+
+    if item.size > MAX_EML_BYTES:
+        return too_large(item.size)
+    try:
+        raw = item.fetch()
+    except MessageTooLarge as exc:
+        return too_large(exc.size)
     if raw is None:
         advance(ctx, cursor.pk, uidvalidity, uid)
         return Outcome(DUPLICATE)
     if len(raw) > MAX_EML_BYTES:
-        return record_too_large(
-            ctx, account, cursor.pk, folder, uidvalidity, uid, len(raw), headers, decision
+        return too_large(len(raw))
+    if not item.complete:
+        # Microsoft: se decidió con los metadatos. El `.eml` trae las cabeceras completas (el hilo
+        # de un enviado, por ejemplo), así que la decisión final es la misma que en IMAP.
+        headers = merge_headers(parse_headers(raw, tz=ZoneInfo(settings.TIME_ZONE)), headers)
+        again, full_index = classify_headers(
+            ctx, account, folder, headers, rules, conversation_id=item.conversation_id
         )
+        if again.action != IGNORE:
+            decision, index = again, full_index
     return ingest_message(
         ctx, account, cursor.pk, folder, uidvalidity, uid, raw, headers, decision, index,
-        store=store,
+        store=store, **identity,
     )  # fmt: skip
 
 
@@ -318,6 +402,7 @@
     resolver: Resolver | None = None,
     store: BlobStore | None = None,
     clock: Callable[[], float] = time.monotonic,
+    transport: Transport | None = None,
 ) -> SyncReport:
     """Lee una cuenta. `force` (Sincronizar ahora) no espera a `next_sync_at`. `now` fija la
     hora (pruebas); si no, cada paso usa la hora real (revisión de C2: el arriendo y los estados
@@ -346,9 +431,23 @@
         ):
             report.status = "skipped"
             return report
+        config = load_config() if account.is_microsoft else None
+        if account.is_microsoft and config is None:
+            report.status = "not_configured"
+            return report
         reader: Reader | None = None
         try:
-            reader = open_imap_reader(ctx, account, connector=connector, resolver=resolver)
+            if config is not None:
+                reader = open_graph_reader(
+                    ctx,
+                    account,
+                    config,
+                    save_token=lambda new: _store_token(ctx, account, owner, new, current()),
+                    started=current(),
+                    transport=transport,
+                )
+            else:
+                reader = open_imap_reader(ctx, account, connector=connector, resolver=resolver)
             deadline = clock() + float(settings.MAIL_SYNC_BUDGET_SECONDS)
             rules = load_rules(ctx, account)
             for cursor in reader.cursors():
@@ -359,13 +458,16 @@
             report.status, report.partial = "lease_lost", True
             return report
         except MailSecretError as exc:
-            report.status = _mark_failure(ctx, account, AUTH, str(exc), current())
+            text = RECONNECT if account.is_microsoft else str(exc)
+            report.status = _mark_failure(ctx, account, AUTH, text, current())
             return report
         except MailTargetRejected as exc:
             report.status = _mark_failure(ctx, account, NETWORK, str(exc), current())
             return report
         except ReaderError as exc:
-            report.status = _mark_failure(ctx, account, exc.kind, exc.message, current())
+            report.status = _mark_failure(
+                ctx, account, exc.kind, exc.message, current(), exc.retry_after
+            )
             return report
         except Exception:  # noqa: BLE001 — revisión de C2: una falla inesperada no revienta el job
             # Cuenta como falla de protocolo: espera creciente, error visible y pausa a las 24 h.
@@ -388,6 +490,7 @@
     connector: Connector | None = None,
     resolver: Resolver | None = None,
     store: BlobStore | None = None,
+    transport: Transport | None = None,
 ) -> dict[str, Any]:
     """El periódico: las cuentas activas o con error que ya toca leer, la menos reciente
     primero."""
@@ -409,8 +512,9 @@
     for account_id in due:
         # Sin `now=moment`: cada cuenta usa la hora real al tomarla (revisión de C2).
         report = sync_account(
-            ctx, account_id, now=now, connector=connector, resolver=resolver, store=store
-        )
+            ctx, account_id, now=now, connector=connector, resolver=resolver, store=store,
+            transport=transport,
+        )  # fmt: skip
         totals[report.status] = totals.get(report.status, 0) + 1
         for kind, count in report.counts.items():
             totals[kind] = totals.get(kind, 0) + count
```

- [ ] **Step 9: Correrlas, con todas las de C2**

Run: `RUN suno/correspondence suno/jobs`
Expected: todo verde; las de C2 siguen sin cambios.

- [ ] **Step 10: Comprobar que las pruebas atrapan lo que dicen** (sin commit)

1. En `graph_reader.GraphReader.items`, empezar por `delta` desde `since` (como decía la spec) en lugar de `_previous`: deben fallar `test_what_is_asked` y `test_pages_and_the_batch_limit_continue_in_the_next_run`.
2. En `mail_sync._store_token`, quitar `secret=bytes(account.secret)` del filtro: debe fallar `test_a_reconnection_during_the_run_is_not_overwritten`.
3. En `ms_graph.GraphClient._link`, aceptar cualquier `str`: debe fallar `test_a_link_to_another_server_stops_the_run_without_sending_the_token`.

Deshacer los tres cambios.

- [ ] **Step 11: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): lector de Microsoft Graph en dos fases con el flujo de C2

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Cuentas de Microsoft en los servicios (⚑D21, ⚑D23)

**Files:**
- Modify: `server/suno/correspondence/mail_accounts.py`
- Create: `server/suno/correspondence/tests/test_ms_accounts.py`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_accounts.py`:

```python
"""Correspondencia C3, spec 1.1 y 2.4: las cuentas de Microsoft en los servicios de C2."""

from __future__ import annotations

import unittest
from datetime import timedelta
from typing import Any

from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, MailAccount, MailFolderCursor
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_accounts import (
    AccountData,
    account_data,
    create_account,
    disable_account,
    pause_account,
    request_sync,
    resume_account,
    set_password,
    stored_password,
    update_account,
)

from .factories import TODAY
from .mail_factories import PASSWORD, make_account
from .ms_factories import microsoft_world, with_microsoft_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def data(**values: Any) -> AccountData:
    fields: dict[str, Any] = {
        "address": "Correspondencia@Empresa.com",
        "provider": "microsoft",
        # Lo que el formulario pudo traer de otro proveedor no cuenta.
        "host": "imap.gmail.com",
        "security": "ssl",
        "username": "x",
        "mode": "dedicated",
        "since": TODAY - timedelta(days=30),
    }
    fields.update(values)
    return AccountData(**fields)


@skip_without_db
class MicrosoftAccountTests(TestCase):
    def setUp(self) -> None:
        with_microsoft_settings(self)
        self.w = microsoft_world()
        self.ctx = self.w.corr.ctx()
        for role in ("inbox", "sent"):
            MailFolderCursor.objects.create(
                org=self.w.corr.org, account=self.w.account, role=role, name=role, delta_link="x"
            )

    def test_create_stays_pending_without_a_credential(self) -> None:
        account = create_account(self.ctx, data(is_shared=True), "se-ignora")
        self.assertEqual(
            (account.address, account.status, account.is_shared),
            ("correspondencia@empresa.com", "pending", True),
        )
        self.assertEqual(
            (account.host, account.port, account.security, account.username), ("", None, "", "")
        )
        self.assertEqual(bytes(account.secret), b"")
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CREATED)
        self.assertTrue(event.metadata["shared"])
        for function in (pause_account, resume_account, request_sync):
            with (
                self.subTest(function=function.__name__),
                self.assertRaises(CorrespondenceRejected),
            ):
                function(self.ctx, account.pk)

    def test_without_configuration_it_cannot_be_created(self) -> None:
        with override_settings(SUNO_MS_CLIENT_ID=""):
            with self.assertRaisesMessage(CorrespondenceRejected, "no está configurado"):
                create_account(self.ctx, data(), "")
            with self.assertRaises(CorrespondenceRejected):
                request_sync(self.ctx, self.w.account.pk)
            # Lo demás de C2 sigue igual.
            create_account(self.ctx, data(provider="gmail", host="imap.gmail.com"), PASSWORD)

    def test_another_mode_keeps_the_connection(self) -> None:
        values = account_data(self.w.account)
        changed = AccountData(**{**values.__dict__, "mode": "personal"})
        account = update_account(self.ctx, self.w.account.pk, changed)
        self.assertEqual((account.mode, account.status), ("personal", "active"))
        self.assertTrue(bytes(account.secret))
        self.assertEqual(MailFolderCursor.objects.count(), 2)

    def test_another_mailbox_forgets_the_connection(self) -> None:
        for change in ({"address": "otra@empresa.com"}, {"is_shared": True}):
            with self.subTest(change=change):
                world = microsoft_world(f"Org {next(iter(change))}")
                MailFolderCursor.objects.create(
                    org=world.corr.org, account=world.account, role="inbox", name="inbox"
                )
                values = {**account_data(world.account).__dict__, **change}
                account = update_account(world.corr.ctx(), world.account.pk, AccountData(**values))
                self.assertEqual((account.status, bytes(account.secret)), ("pending", b""))
                self.assertEqual(
                    (account.ms_user_id, account.connected_at, account.connected_by_id),
                    ("", None, None),
                )
                self.assertFalse(MailFolderCursor.objects.filter(account=account).exists())

    def test_from_imap_to_microsoft_and_back(self) -> None:
        imap = make_account(self.w.corr, address="vieja@empresa.com", status="paused")
        cursor = MailFolderCursor.objects.create(
            org=self.w.corr.org, account=imap, role="inbox", name="INBOX", last_uid=9
        )
        account = update_account(self.ctx, imap.pk, data(address=imap.address))
        self.assertEqual((account.status, account.host), ("pending", ""))
        self.assertFalse(MailFolderCursor.objects.filter(pk=cursor.pk).exists())
        back = data(address=imap.address, provider="gmail", username="vieja@empresa.com")
        with self.assertRaises(CorrespondenceRejected):
            update_account(self.ctx, imap.pk, back)
        account = update_account(self.ctx, imap.pk, back, PASSWORD)
        self.assertEqual((account.status, account.host), ("active", "imap.gmail.com"))
        self.assertTrue(bytes(account.secret))

    def test_disable_deletes_the_token_and_resuming_asks_to_connect(self) -> None:
        account = disable_account(self.ctx, self.w.account.pk)
        self.assertEqual((account.status, bytes(account.secret)), ("disabled", b""))
        with self.assertRaisesMessage(CorrespondenceRejected, "Conecta la cuenta"):
            resume_account(self.ctx, account.pk)

    def test_pause_and_resume_keep_the_token(self) -> None:
        pause_account(self.ctx, self.w.account.pk)
        account = resume_account(self.ctx, self.w.account.pk)
        self.assertEqual(account.status, "active")

    def test_there_is_no_password(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            set_password(self.ctx, self.w.account.pk, PASSWORD)
        with self.assertRaises(CorrespondenceRejected):
            # Ni siquiera apuntando la cuenta a un servidor IMAP sale el token.
            stored_password(self.ctx, self.w.account, data(provider="other", host="imap.x.com"))
        self.assertTrue(MailAccount.objects.get(pk=self.w.account.pk).secret)
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_accounts.py`
Expected: FAIL (`AccountData` no acepta `is_shared`).

- [ ] **Step 3: Implementar**

Cambios en `server/suno/correspondence/mail_accounts.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_accounts.py
+++ b/server/suno/correspondence/mail_accounts.py
@@ -10,6 +10,9 @@
   corta (⚑D20).
 - "Sincronizar ahora" encola un job de esa cuenta (`correspondence.sync_mail_account`); una
   segunda petición mientras hay uno pendiente no encola otro (clave de idempotencia).
+- Microsoft (C3): la cuenta se crea sin credencial, en `pending`, y se autoriza en `ms_connect`.
+  Cambiar de dirección, de buzón compartido a propio, o de IMAP a Microsoft (y al revés) cambia
+  **qué buzón se lee**: se borran la credencial y los puntos de lectura.
 """
 
 from __future__ import annotations
@@ -35,6 +38,7 @@
 from suno.core.models import (
     MailAccount,
     MailAccountStatus,
+    MailFolderCursor,
     MailMode,
     MailProvider,
     Project,
@@ -55,12 +59,14 @@
     ingest_configured,
 )
 from .mail_sync import pick_sent_folder
+from .ms_config import load_config
 
 __all__ = [
     "MAIL_SYNC_ACCOUNT",
     "PROVIDERS",
     "AccountData",
     "ConnectionResult",
+    "MICROSOFT_NOT_CONFIGURED",
     "ProviderPreset",
     "account_data",
     "account_errors",
@@ -68,6 +74,7 @@
     "create_account",
     "default_since",
     "disable_account",
+    "lock_cursors",
     "pause_account",
     "request_sync",
     "resume_account",
@@ -114,7 +121,17 @@
         "Otro servidor: pide a tu proveedor el servidor IMAP. Solo se aceptan TLS (993) o "
         "STARTTLS (143).",
     ),
+    "microsoft": ProviderPreset(
+        "",
+        "",
+        "Microsoft 365 y Outlook: no se escribe la contraseña. Guarda la cuenta y pulsa "
+        "«Conectar con Microsoft»: allí inicias sesión y apruebas el acceso de solo lectura.",
+    ),
 }
+MICROSOFT_NOT_CONFIGURED = (
+    "Microsoft no está configurado en este servidor. Pídelo a quien opera SUNO."
+)
+MICROSOFT_CONNECT = "Conecta la cuenta con Microsoft antes de reanudarla."
 
 
 @dataclass(frozen=True)
@@ -128,6 +145,11 @@
     since: date
     default_project_id: UUID | None = None
     sent_folder: str = ""
+    is_shared: bool = False
+
+    @property
+    def is_microsoft(self) -> bool:
+        return self.provider == MailProvider.MICROSOFT
 
 
 @dataclass(frozen=True)
@@ -150,6 +172,22 @@
         errors.append("Escribe un correo válido.")
     if data.provider not in MailProvider.values:
         errors.append("Elige el proveedor.")
+    if not data.is_microsoft:
+        errors += _server_errors(data)
+    if data.mode not in MailMode.values:
+        errors.append("Elige el modo de la cuenta.")
+    if data.since > today:
+        errors.append("La fecha desde la que se lee no puede ser futura.")
+    if data.since < today - timedelta(days=MAX_SINCE_DAYS):
+        errors.append(f"Se lee como mucho desde hace {MAX_SINCE_DAYS} días.")
+    if len(data.sent_folder) > 300:
+        errors.append("El nombre de la carpeta de enviados pasa de 300 caracteres.")
+    return errors
+
+
+def _server_errors(data: AccountData) -> list[str]:
+    """Lo que solo tiene una cuenta IMAP."""
+    errors: list[str] = []
     if data.security not in PORTS:
         errors.append("Elige TLS (993) o STARTTLS (143).")
     try:
@@ -161,14 +199,6 @@
     if _has_control(data.username) or _has_control(data.host):
         # Un CR, LF o NUL podría inyectar comandos IMAP (revisión de C2).
         errors.append("El usuario y el servidor no pueden llevar caracteres de control.")
-    if data.mode not in MailMode.values:
-        errors.append("Elige el modo de la cuenta.")
-    if data.since > today:
-        errors.append("La fecha desde la que se lee no puede ser futura.")
-    if data.since < today - timedelta(days=MAX_SINCE_DAYS):
-        errors.append(f"Se lee como mucho desde hace {MAX_SINCE_DAYS} días.")
-    if len(data.sent_folder) > 300:
-        errors.append("El nombre de la carpeta de enviados pasa de 300 caracteres.")
     return errors
 
 
@@ -194,6 +224,7 @@
         "default_project": str(account.default_project_id) if account.default_project_id else None,
         "since": account.since.isoformat(),
         "status": account.status,
+        **({"shared": account.is_shared} if account.is_microsoft else {}),
     }
 
 
@@ -206,17 +237,27 @@
     project_id = data.default_project_id
     if project_id is not None and not scoped_qs(ctx, Project).filter(pk=project_id).exists():
         raise CorrespondenceRejected(["Elige una obra de la organización."])
-    return {
+    common = {
         "address": data.address.strip().lower(),
         "provider": data.provider,
+        "mode": data.mode,
+        "since": data.since,
+        "default_project_id": project_id,
+    }
+    if data.is_microsoft:
+        # Aunque el formulario traiga datos de servidor, aquí no aplican.
+        return {
+            **common, "host": "", "port": None, "security": "", "username": "", "sent_folder": "",
+            "is_shared": data.is_shared,
+        }  # fmt: skip
+    return {
+        **common,
         "host": clean_host(data.host),
         "port": PORTS[data.security],
         "security": data.security,
         "username": data.username.strip(),
-        "mode": data.mode,
-        "since": data.since,
-        "default_project_id": project_id,
         "sent_folder": data.sent_folder.strip(),
+        "is_shared": False,
     }
 
 
@@ -235,17 +276,22 @@
     _check(ctx)
     if not ingest_configured():
         raise CorrespondenceRejected([NOT_CONFIGURED])
-    errors = _password_errors(password)
-    if errors:
-        raise CorrespondenceRejected(errors)
+    if data.is_microsoft:
+        _require_microsoft()
+    else:
+        errors = _password_errors(password)
+        if errors:
+            raise CorrespondenceRejected(errors)
     with transaction.atomic():
         lock_organization(ctx)
         _validate(ctx, data)
         pk = uuid.uuid4()
+        status = MailAccountStatus.PENDING if data.is_microsoft else MailAccountStatus.ACTIVE
         account = scoped_qs(ctx, MailAccount).create(
             id=pk,
             org_id=ctx.org_id,
-            secret=encrypt_secret(pk, password),
+            secret=b"" if data.is_microsoft else encrypt_secret(pk, password),
+            status=str(status),
             created_by_id=ctx.user_id,
             **_fields(ctx, data),
         )
@@ -258,6 +304,11 @@
     return account
 
 
+def _require_microsoft() -> None:
+    if load_config() is None:
+        raise CorrespondenceRejected([MICROSOFT_NOT_CONFIGURED])
+
+
 def _locked(ctx: RequestContext, account_id: UUID) -> MailAccount:
     found = scoped_qs(ctx, MailAccount).select_for_update().filter(pk=account_id).first()
     if found is None:
@@ -267,7 +318,7 @@
 
 UPDATABLE = (
     "address", "provider", "host", "port", "security", "username", "mode", "since",
-    "default_project_id", "sent_folder",
+    "default_project_id", "sent_folder", "is_shared",
 )  # fmt: skip
 CONNECTION = ("host", "port", "security", "username")
 #: Revisión de C2: la contraseña guardada solo vale para el servidor y el usuario con los que
@@ -280,6 +331,8 @@
 
 def connection_changed(account: MailAccount, data: AccountData) -> bool:
     """¿El servidor, el puerto, la seguridad o el usuario de `data` difieren de los guardados?"""
+    if account.is_microsoft:
+        return True  # sin contraseña de IMAP que reutilizar
     try:
         host = clean_host(data.host)
     except MailTargetRejected:
@@ -292,8 +345,11 @@
     ctx: RequestContext, account_id: UUID, data: AccountData, password: str = ""
 ) -> MailAccount:
     """Cambiar servidor, seguridad o usuario exige una contraseña nueva (revisión de C2) y limpia
-    el error. Los datos y la contraseña cambian en la misma transacción."""
+    el error. Los datos y la contraseña cambian en la misma transacción. En Microsoft, cambiar la
+    dirección o el tipo de buzón deja la cuenta sin conectar (C3, spec 2.4)."""
     _check(ctx)
+    if data.is_microsoft:
+        password = ""  # nosec B105: en Microsoft no hay contraseña
     if password:
         if not ingest_configured():
             raise CorrespondenceRejected([NOT_CONFIGURED])
@@ -301,16 +357,23 @@
         if errors:
             raise CorrespondenceRejected(errors)
     with transaction.atomic():
+        lock_cursors(ctx, account_id)
         lock_organization(ctx)
         account = _locked(ctx, account_id)
         _validate(ctx, data, exclude=account.pk)
         values = _fields(ctx, data)
         changed = [name for name in UPDATABLE if getattr(account, name) != values[name]]
-        if any(name in changed for name in CONNECTION) and not password:
+        was_microsoft = account.is_microsoft
+        new_kind = was_microsoft != data.is_microsoft
+        if data.is_microsoft and new_kind:
+            _require_microsoft()
+        if not data.is_microsoft and any(name in changed for name in CONNECTION) and not password:
             raise CorrespondenceRejected([PASSWORD_FOR_NEW_CONNECTION])
         for name, value in values.items():
             setattr(account, name, value)
-        if any(name in changed for name in CONNECTION):
+        if new_kind or (was_microsoft and {"address", "is_shared"} & set(changed)):
+            _forget_connection(ctx, account)
+        elif any(name in changed for name in CONNECTION):
             _clear_errors(account)
         account.updated_by_id = ctx.user_id
         account.save()
@@ -325,6 +388,29 @@
     return account
 
 
+def lock_cursors(ctx: RequestContext, account_id: UUID) -> None:
+    """Los puntos de lectura, **antes** que la organización y la cuenta: es el orden de la ingesta
+    (cursor y luego lo demás, ⚑D6 de C2). Al revés, guardar la cuenta mientras se lee un correo
+    sería un interbloqueo."""
+    rows = scoped_qs(ctx, MailFolderCursor).filter(account_id=account_id).order_by("pk")
+    list(rows.select_for_update().values_list("pk", flat=True))
+
+
+def _forget_connection(ctx: RequestContext, account: MailAccount) -> None:
+    """Otro buzón: ni la credencial ni los puntos de lectura sirven. Microsoft queda sin
+    conectar; IMAP, con la contraseña que se guarda en la misma transacción."""
+    scoped_qs(ctx, MailFolderCursor).filter(account=account).delete()
+    account.secret = b""
+    account.ms_tenant_id = account.ms_user_id = account.ms_username = ""
+    account.connected_at = None
+    account.connected_by_id = None
+    _clear_errors(account)
+    if account.is_microsoft:
+        account.status = str(MailAccountStatus.PENDING)
+    elif account.status == MailAccountStatus.PENDING:
+        account.status = str(MailAccountStatus.ACTIVE)
+
+
 def _clear_errors(account: MailAccount) -> None:
     account.last_error = ""
     account.last_error_at = None
@@ -347,6 +433,8 @@
         raise CorrespondenceRejected(errors)
     with transaction.atomic():
         account = _locked(ctx, account_id)
+        if account.is_microsoft:
+            raise CorrespondenceRejected([MICROSOFT_CONNECT])
         _apply_password(ctx, account, password)
     return account
 
@@ -378,7 +466,13 @@
         if before not in allowed:
             raise CorrespondenceRejected([error])
         if after == MailAccountStatus.ACTIVE and not bytes(account.secret):
-            raise CorrespondenceRejected(["Escribe la contraseña antes de reanudar la cuenta."])
+            raise CorrespondenceRejected(
+                [
+                    MICROSOFT_CONNECT
+                    if account.is_microsoft
+                    else "Escribe la contraseña antes de reanudar la cuenta."
+                ]
+            )
         account.status = after
         if after == MailAccountStatus.ACTIVE:
             _clear_errors(account)
@@ -415,7 +509,7 @@
     return _transition(
         ctx,
         account_id,
-        ("active", "error", "paused"),
+        ("pending", "active", "error", "paused"),
         "disabled",
         "La cuenta ya está desactivada.",
     )
@@ -430,6 +524,8 @@
         account = _locked(ctx, account_id)
         if account.status not in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR):
             raise CorrespondenceRejected(["Reanuda la cuenta antes de sincronizarla."])
+        if account.is_microsoft:
+            _require_microsoft()
         job_id = queue.enqueue(
             org_id=ctx.org_id,
             job_type=MAIL_SYNC_ACCOUNT,
@@ -508,4 +604,5 @@
         since=account.since,
         default_project_id=account.default_project_id,
         sent_folder=account.sent_folder,
+        is_shared=account.is_shared,
     )
```

- [ ] **Step 4: Correrla, con las de C2**

Run: `RUN suno/correspondence/tests/test_ms_accounts.py suno/correspondence/tests/test_mail_accounts.py`
Expected: `21 passed` (+23 subtests).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): crear, cambiar, pausar y desactivar cuentas de Microsoft

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Conectar con Microsoft (⚑D4, ⚑D12, ⚑D24, ⚑D25)

**Files:**
- Create: `server/suno/correspondence/ms_connect.py`, `server/suno/correspondence/tests/test_ms_connect.py`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_connect.py`:

```python
"""Correspondencia C3, spec 2.2 a 2.4: conectar, con todo lo que puede salir mal."""

from __future__ import annotations

import json
import logging
import unittest
from datetime import timedelta
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings
from django.utils import timezone

from suno.core.access import SectionRole
from suno.core.audit import AuditAction
from suno.core.context import system_context
from suno.core.models import (
    AuditEvent,
    MailAccount,
    MailFolderCursor,
    MailMessage,
    MailOAuthFlow,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_accounts import disable_account
from suno.correspondence.mail_secrets import decrypt_secret
from suno.correspondence.ms_connect import (
    admin_link,
    complete_connection,
    probe_microsoft,
    purge_flows,
    start_connection,
)

from .factories import corr_world, grant_correspondence
from .ms_factories import make_microsoft, message, with_microsoft_settings
from .ms_fake import CONSUMERS, FakeMicrosoft
from .test_ms_config import APP_KEY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

SESSION = "sesion-del-gestor"


@skip_without_db
class ConnectTestCase(TestCase):
    def setUp(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("suno.correspondence").setLevel, logging.NOTSET)
        with_microsoft_settings(self)
        self.c = corr_world()
        self.ms = FakeMicrosoft()
        self.account = make_microsoft(self.c, self.ms, connected=False)
        self.ctx = self.c.ctx()

    def start(self, account: MailAccount | None = None) -> dict[str, str]:
        url = start_connection(self.ctx, (account or self.account).pk, SESSION)
        sent = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        self.ms.nonce = sent["nonce"]
        return sent

    def finish(self, sent: dict[str, str], **params: str) -> str | None:
        values = {"code": "codigo-bueno", "state": sent["state"], **params}
        flow = complete_connection(self.ctx, values, SESSION, transport=self.ms.transport)
        return flow.result if flow is not None else None

    def reload(self) -> MailAccount:
        return MailAccount.objects.get(pk=self.account.pk)

    def untouched(self) -> None:
        account = self.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("pending", b""))


class HappyPathTests(ConnectTestCase):
    def test_connect_own_account(self) -> None:
        self.assertEqual(self.finish(self.start()), "connected")
        account = self.reload()
        self.assertEqual((account.status, account.ms_username), ("active", self.ms.upn))
        self.assertEqual((account.ms_tenant_id, account.ms_user_id), (self.ms.tenant, self.ms.oid))
        self.assertEqual(account.connected_by, self.c.admin)
        self.assertIn(str(decrypt_secret(account.pk, account.secret)), self.ms.valid_refresh)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CONNECTED)
        self.assertEqual(
            event.metadata,
            {
                "address": account.address, "shared": False, "before": "pending",
                "after": "active", "reconnected": False,
            },
        )  # fmt: skip

    def test_personal_account(self) -> None:
        self.ms.tenant = CONSUMERS
        self.assertEqual(self.finish(self.start()), "connected")

    def test_an_alias_of_a_company_account(self) -> None:
        self.ms.mail = self.ms.upn = "ana@constructora.com"
        self.ms.aliases = ("obra@constructora.com",)
        self.assertEqual(self.finish(self.start()), "connected")

    def test_shared_mailbox(self) -> None:
        shared = make_microsoft(
            self.c, self.ms, connected=False, address="correo@empresa.com", is_shared=True
        )
        self.assertNotIn("Mail.Read.Shared", self.start()["scope"])
        sent = self.start(shared)
        self.assertIn("Mail.Read.Shared", sent["scope"])
        self.ms.upn = self.ms.mail = "ana@empresa.com"
        self.assertEqual(self.finish(sent), "no_mailbox")
        self.ms.shared.add("correo@empresa.com")
        self.assertEqual(self.finish(self.start(shared)), "connected")
        shared.refresh_from_db()
        self.assertEqual((shared.status, shared.ms_username), ("active", "ana@empresa.com"))

    def test_reconnecting_goes_on_where_it_was(self) -> None:
        self.finish(self.start())
        MailFolderCursor.objects.create(
            org=self.c.org, account=self.account, role="inbox", name="inbox", delta_link="x"
        )
        MailAccount.objects.filter(pk=self.account.pk).update(
            status="paused", secret=b"", last_error="x", failure_count=4
        )
        self.assertEqual(self.finish(self.start()), "connected")
        account = self.reload()
        self.assertEqual((account.status, account.last_error), ("active", ""))
        self.assertEqual(MailFolderCursor.objects.get().delta_link, "x")
        last = AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_CONNECTED).order_by(
            "-created_at"
        )[0]
        self.assertTrue(last.metadata["reconnected"])

    def test_the_same_address_for_another_person_starts_again(self) -> None:
        self.finish(self.start())
        MailFolderCursor.objects.create(
            org=self.c.org, account=self.account, role="inbox", name="inbox", delta_link="x"
        )
        self.ms.oid = self.ms.oid.replace("6", "5")
        self.assertEqual(self.finish(self.start()), "connected")
        self.assertFalse(MailFolderCursor.objects.exists())

    def test_a_disabled_account_comes_back(self) -> None:
        self.finish(self.start())
        disable_account(self.ctx, self.account.pk)
        self.assertEqual(self.finish(self.start()), "connected")
        self.assertEqual(self.reload().status, "active")


class StateTests(ConnectTestCase):
    def test_missing_unknown_expired_and_reused(self) -> None:
        self.assertIsNone(self.finish({"state": ""}))
        self.assertIsNone(self.finish({"state": "inventado"}))
        sent = self.start()
        MailOAuthFlow.objects.update(expires_at=timezone.now(), created_at=timezone.now()
                                     - timedelta(minutes=11))  # fmt: skip
        self.assertIsNone(self.finish(sent))
        sent = self.start()
        self.assertEqual(self.finish(sent), "connected")
        requests = len(self.ms.requests)
        self.assertIsNone(self.finish(sent))
        self.assertEqual(len(self.ms.requests), requests)

    def test_another_user_or_another_session(self) -> None:
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER)
        sent = self.start()
        values = {"code": "codigo-bueno", "state": sent["state"]}
        for ctx, session in (
            (self.c.ctx(self.c.contributor), SESSION),
            (self.ctx, "otra-sesion"),
            (corr_world("Ajena").ctx(), SESSION),
        ):
            with self.subTest(user=ctx.user_id, session=session):
                self.assertIsNone(
                    complete_connection(ctx, values, session, transport=self.ms.transport)
                )
        self.assertEqual(self.ms.requests, [])
        self.untouched()
        # Un tercero no gasta la conexión del gestor.
        self.assertEqual(self.finish(sent), "connected")

    def test_what_is_stored(self) -> None:
        sent = self.start()
        flow = MailOAuthFlow.objects.get()
        self.assertEqual(flow.expires_at - flow.created_at, timedelta(minutes=10))
        for value in (flow.state_hash, flow.session_hash, bytes(flow.code_verifier).decode()):
            self.assertNotIn(sent["state"], value)
            self.assertNotIn(SESSION, value)
        self.finish(sent)
        flow.refresh_from_db()
        self.assertEqual((bytes(flow.code_verifier), flow.result), (b"", "connected"))

    def test_a_manager_who_lost_the_role(self) -> None:
        sent = self.start()
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER)
        with mock.patch(
            "suno.correspondence.ms_connect.can_manage_mail_ingest", return_value=False
        ):
            self.assertEqual(self.finish(sent), "forbidden")
        self.assertEqual(self.ms.requests, [])
        self.untouched()

    def test_only_the_manager_starts(self) -> None:
        with self.assertRaises(PermissionDenied):
            start_connection(self.c.ctx(self.c.contributor), self.account.pk, SESSION)
        with self.assertRaises(CorrespondenceRejected):
            start_connection(corr_world("Ajena").ctx(), self.account.pk, SESSION)
        with override_settings(SUNO_MS_CLIENT_ID=""), self.assertRaises(CorrespondenceRejected):
            start_connection(self.ctx, self.account.pk, SESSION)
        self.assertFalse(MailOAuthFlow.objects.exists())

    def test_purge(self) -> None:
        self.start()
        ctx = system_context(self.c.org.pk)
        self.assertEqual(purge_flows(ctx, older_than=timezone.now() - timedelta(days=1)), 0)
        MailOAuthFlow.objects.update(created_at=timezone.now() - timedelta(days=2))
        other = system_context(corr_world("Ajena").org.pk)
        limit = timezone.now() - timedelta(days=1)
        self.assertEqual(purge_flows(other, older_than=limit), 0)
        self.assertEqual(purge_flows(ctx, older_than=limit), 1)


class RejectedTests(ConnectTestCase):
    def test_what_microsoft_returns(self) -> None:
        cases = {
            "access_denied": "cancelled",
            "consent_required": "admin",
            "interaction_required": "admin",
            "server_error": "unavailable",
            "invalid_request": "failed",
            "<script>": "failed",
        }
        for error, expected in cases.items():
            with self.subTest(error=error):
                found = self.finish(
                    self.start(), error=error, error_description="AADSTS90094: texto"
                )
                self.assertEqual(found, expected)
        self.assertEqual(self.ms.requests, [])
        self.untouched()
        events = AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_CONNECTION_REJECTED)
        self.assertEqual(events.count(), len(cases))
        dumped = json.dumps([event.metadata for event in events])
        self.assertNotIn("AADSTS", dumped)
        self.assertNotIn("script", dumped)

    def test_another_account(self) -> None:
        self.ms.mail = self.ms.upn = "personal@otra.com"
        self.assertEqual(self.finish(self.start()), "wrong_account")
        self.untouched()

    def test_another_personal_account_does_not_ask_for_aliases(self) -> None:
        self.ms.tenant = CONSUMERS
        self.ms.upn = self.ms.mail = "otra@outlook.com"
        self.assertEqual(self.finish(self.start()), "wrong_account")
        self.assertFalse(self.ms.urls("proxyAddresses"))

    def test_bad_id_token(self) -> None:
        for change in ({"nonce": "otro"}, {"aud": "otra"}, {"iss": "https://x.co"}):
            with self.subTest(change=change):
                self.ms.claims = change
                self.assertEqual(self.finish(self.start()), "failed")
        self.ms.claims = {}
        self.ms.sign_with = "otra"
        self.assertEqual(self.finish(self.start()), "failed")
        self.untouched()

    def test_bad_code_and_app_credential(self) -> None:
        self.assertEqual(self.finish(self.start(), code="malo"), "failed")
        self.assertEqual(self.finish(self.start(), code=""), "failed")
        sent = self.start()
        with override_settings(SUNO_MS_CLIENT_SECRET="vencida"):
            self.assertEqual(self.finish(sent), "unavailable")
        self.untouched()

    def test_without_a_mailbox_or_a_refresh_token(self) -> None:
        self.ms.fail("mailFolders/inbox", 404, "MailboxNotEnabledForRESTAPI")
        self.assertEqual(self.finish(self.start()), "no_mailbox")
        self.ms.rotate = False
        self.assertEqual(self.finish(self.start()), "failed")
        self.untouched()

    def test_the_account_changed_meanwhile(self) -> None:
        sent = self.start()
        real = self.ms.transport

        def transport(method: str, url: str, **kwargs: Any) -> Any:
            MailAccount.objects.filter(pk=self.account.pk).update(address="nueva@constructora.com")
            return real(method, url, **kwargs)

        with mock.patch.object(self.ms, "transport", transport):
            self.assertEqual(self.finish(sent), "changed")
        self.untouched()

    def test_a_failure_leaves_a_connected_account_as_it_was(self) -> None:
        self.finish(self.start())
        before = bytes(self.reload().secret)
        self.assertEqual(self.finish(self.start(), error="access_denied"), "cancelled")
        account = self.reload()
        self.assertEqual((account.status, bytes(account.secret)), ("active", before))

    def test_an_unexpected_failure_is_not_a_500(self) -> None:
        with mock.patch(
            "suno.correspondence.ms_connect.exchange_code", side_effect=RuntimeError("x")
        ):
            self.assertEqual(self.finish(self.start()), "failed")

    def test_nothing_secret_in_audit_or_logs(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.DEBUG)
        with self.assertLogs("suno", logging.DEBUG) as logs:
            sent = self.start()
            self.finish(sent)
            bad = self.start()
            self.finish(bad, code="codigo-malo")
        text = "\n".join(logs.output) + json.dumps(
            list(AuditEvent.objects.values_list("metadata", flat=True))
        )
        for value in (
            sent["state"], bad["state"], "codigo-", "renueva-", "acceso-", APP_KEY, SESSION,
        ):  # fmt: skip
            self.assertNotIn(value, text)


class ProbeAndLinkTests(ConnectTestCase):
    def probe(self, account: MailAccount | None = None) -> Any:
        return probe_microsoft(self.ctx, account or self.reload(), transport=self.ms.transport)

    def test_probe(self) -> None:
        self.assertIn("Conecta la cuenta", self.probe().error)
        self.finish(self.start())
        self.ms.add(message(1))
        before = bytes(self.reload().secret)
        found = self.probe()
        self.assertEqual((found.ok, found.folders), (True, ("Recibidos", "Enviados")))
        self.assertNotEqual(bytes(self.reload().secret), before)
        self.assertFalse(MailMessage.objects.exists())
        self.ms.fail("sentitems", 403)
        self.assertEqual(self.probe().folders, ("Recibidos",))
        self.ms.fail_token("invalid_grant")
        self.assertIn("vuelve a conectar", self.probe().error)
        self.assertEqual(self.reload().status, "active")

    def test_admin_link(self) -> None:
        self.assertIn("/organizations/v2.0/adminconsent?", admin_link(self.account))
        self.finish(self.start())
        self.assertIn(f"/{self.ms.tenant}/", admin_link(self.reload()))
        with override_settings(SUNO_PUBLIC_ORIGIN=""):
            self.assertEqual(admin_link(self.account), "")
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_connect.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.ms_connect'`.

- [ ] **Step 3: Implementar**

Crear `server/suno/correspondence/ms_connect.py`:

```python
"""Conectar una cuenta con Microsoft (correspondencia C3, spec 2.2 a 2.4).

1. `start_connection`: crea un `MailOAuthFlow` (10 minutos, un solo uso) y da la dirección de
   Microsoft. Del `state` y de la sesión se guarda solo la huella.
2. `complete_connection`: el regreso. El `state` tiene que existir, estar vigente y sin usar, y ser
   **del mismo usuario y de la misma sesión** que lo creó: así nadie hace que un gestor conecte el
   buzón de otro. Se gasta **antes** de hablar con Microsoft. Después: código por tokens,
   `id_token`, buzón comprobado y, en una transacción, el token cifrado y la cuenta activa.

La dirección escrita se compara con las de quien inició sesión (`mail`, `userPrincipalName` y, en
una cuenta de empresa, sus alias). Es una ayuda contra equivocarse de cuenta, **no** una
autorización: esos datos los puede cambiar el administrador de la otra organización. La identidad
que se guarda es `tid` + `oid`, y lo que se puede leer lo decide el token.

Cualquier falla deja la cuenta como estaba. El motivo sale como un código (`MailOAuthResult`); el
texto de Microsoft no se muestra ni se guarda.
"""

from __future__ import annotations

import hashlib
import logging
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone
from django.utils.crypto import salted_hmac

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    MailAccount,
    MailAccountStatus,
    MailFolderCursor,
    MailOAuthFlow,
    MailOAuthResult,
)
from suno.core.policies import can_manage_mail_ingest
from suno.core.scoping import lock_organization, scoped_qs

from .common import CorrespondenceRejected
from .graph_reader import MAILBOX_LOST
from .mail_accounts import (
    MICROSOFT_CONNECT,
    MICROSOFT_NOT_CONFIGURED,
    ConnectionResult,
    lock_cursors,
)
from .mail_reader import NETWORK, TLS, ReaderError
from .mail_secrets import (
    NOT_CONFIGURED,
    MailSecretError,
    Secret,
    decrypt_secret,
    encrypt_secret,
    ingest_configured,
)
from .ms_config import MicrosoftConfig, load_config
from .ms_graph import AccessDenied, GraphClient, SyncReset
from .ms_http import MicrosoftHttp, Transport
from .ms_identity import (
    APP,
    CONSUMERS,
    Claims,
    admin_consent_url,
    authorize_url,
    exchange_code,
    new_verifier,
    refresh_tokens,
    validate_id_token,
)
from .ms_throttle import THROTTLED

__all__ = [
    "FLOW_TTL",
    "admin_link",
    "complete_connection",
    "probe_microsoft",
    "purge_flows",
    "start_connection",
]

logger = logging.getLogger(__name__)

FLOW_TTL = timedelta(minutes=10)
_SESSION_SALT = "suno.correspondence.ms_connect"
#: Errores del regreso con los que Microsoft dice que falta el administrador. `access_denied` es
#: "el usuario no aceptó", pero también lo que llega al volver desde la página "Se necesita la
#: aprobación del administrador": la página de "cancelada" ofrece el mismo enlace.
_ADMIN = frozenset({"consent_required", "interaction_required", "unauthorized_client"})
_CANCELLED = frozenset({"access_denied"})
_TEMPORARY = frozenset({"server_error", "temporarily_unavailable"})
NOT_MICROSOFT = "La cuenta no es de Microsoft."


class _Stopped(Exception):
    """La conexión no sigue; `result` dice por qué."""

    def __init__(self, result: Any) -> None:
        self.result = str(result)
        super().__init__(self.result)


@dataclass(frozen=True)
class _Person:
    claims: Claims
    username: str


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _session_hash(session_key: str) -> str:
    """La clave de sesión es una credencial: se guarda su HMAC."""
    return salted_hmac(_SESSION_SALT, session_key, algorithm="sha256").hexdigest()


def _http(transport: Transport | None) -> MicrosoftHttp:
    return MicrosoftHttp(
        timeout=float(settings.MAIL_TEST_TIMEOUT_SECONDS),
        deadline=time.monotonic() + float(settings.MS_CONNECT_TIMEOUT_SECONDS),
        transport=transport,
    )


def _config() -> MicrosoftConfig:
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    config = load_config()
    if config is None:
        raise CorrespondenceRejected([MICROSOFT_NOT_CONFIGURED])
    return config


def start_connection(ctx: RequestContext, account_id: UUID, session_key: str) -> str:
    """La dirección de Microsoft a la que se manda al gestor."""
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied
    config = _config()
    account = scoped_qs(ctx, MailAccount).filter(pk=account_id).first()
    if account is None or not account.is_microsoft or not session_key:
        raise CorrespondenceRejected([NOT_MICROSOFT])
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), new_verifier()
    now = timezone.now()
    flow = MailOAuthFlow(
        org_id=ctx.org_id,
        account=account,
        user_id=ctx.user_id,
        state_hash=_hash(state),
        session_hash=_session_hash(session_key),
        nonce=nonce,
        created_at=now,
        expires_at=now + FLOW_TTL,
    )
    flow.code_verifier = encrypt_secret(flow.pk, verifier)
    flow.save(force_insert=True)
    return authorize_url(
        config, shared=account.is_shared, state=state, nonce=nonce, verifier=verifier
    )


def _consume(
    ctx: RequestContext, state: str, session_key: str, now: datetime
) -> tuple[MailOAuthFlow, bytes] | None:
    """Gasta la conexión en curso. `None` si no existe, venció, ya se usó o es de otro usuario u
    otra sesión (en esos casos no se toca: un tercero no puede gastar la de otro)."""
    with transaction.atomic():
        flow = (
            scoped_qs(ctx, MailOAuthFlow)
            .select_for_update()
            .filter(
                state_hash=_hash(state),
                session_hash=_session_hash(session_key),
                user_id=ctx.user_id,
                used_at__isnull=True,
                expires_at__gt=now,
            )
            .first()
        )
        if flow is None:
            return None
        verifier = bytes(flow.code_verifier)
        flow.used_at, flow.code_verifier = now, b""
        flow.save(update_fields=["used_at", "code_verifier"])
    return flow, verifier


def complete_connection(
    ctx: RequestContext,
    params: Mapping[str, str],
    session_key: str,
    *,
    transport: Transport | None = None,
) -> MailOAuthFlow | None:
    """El regreso de Microsoft. Devuelve la conexión con su `result`, o `None` si el `state` no
    vale (la página lo explica sin decir por qué)."""
    found = _consume(ctx, params.get("state", ""), session_key, timezone.now())
    if found is None:
        logger.warning("Regreso de Microsoft con un estado que no vale.")
        return None
    flow, verifier = found
    account = scoped_qs(ctx, MailAccount).get(pk=flow.account_id)
    try:
        if not can_manage_mail_ingest(ctx, ctx.org_id):
            raise _Stopped(MailOAuthResult.FORBIDDEN)
        _connect(ctx, flow, account, verifier, params, _http(transport))
        result = str(MailOAuthResult.CONNECTED)
    except _Stopped as exc:
        result = exc.result
    except ReaderError as exc:
        result = _result_of(exc)
    except Exception:  # noqa: BLE001 — ver el comentario
        # Sin esto, una falla inesperada dejaría un 500 con el código en la dirección.
        logger.exception("La conexión %s con Microsoft falló sin esperarlo.", flow.pk)
        result = str(MailOAuthResult.FAILED)
    with transaction.atomic():
        flow.result = result
        flow.save(update_fields=["result"])
        if result != MailOAuthResult.CONNECTED:
            audit.record(
                ctx,
                action=AuditAction.MAIL_ACCOUNT_CONNECTION_REJECTED,
                target=f"mail_account:{account.pk}",
                metadata={"address": account.address, "reason": result},
            )
    return flow


def _result_of(exc: ReaderError) -> str:
    if exc.code == "consent_required":
        return str(MailOAuthResult.ADMIN)
    if exc.kind == APP:
        logger.error(
            "Microsoft rechazó la credencial de la app de SUNO: revisa SUNO_MS_CLIENT_SECRET."
        )
        return str(MailOAuthResult.UNAVAILABLE)
    if exc.kind in (NETWORK, TLS, THROTTLED):
        return str(MailOAuthResult.UNAVAILABLE)
    return str(MailOAuthResult.FAILED)


def _returned_error(params: Mapping[str, str]) -> str:
    error = params.get("error", "")
    if error in _ADMIN:
        return str(MailOAuthResult.ADMIN)
    if error in _CANCELLED:
        return str(MailOAuthResult.CANCELLED)
    if error in _TEMPORARY:
        return str(MailOAuthResult.UNAVAILABLE)
    return str(MailOAuthResult.FAILED)


def _connect(
    ctx: RequestContext,
    flow: MailOAuthFlow,
    account: MailAccount,
    verifier: bytes,
    params: Mapping[str, str],
    http: MicrosoftHttp,
) -> None:
    if "error" in params or not params.get("code"):
        raise _Stopped(_returned_error(params))
    config = load_config()
    if config is None:
        raise _Stopped(MailOAuthResult.UNAVAILABLE)
    tokens = exchange_code(
        http,
        config,
        code=params["code"],
        verifier=decrypt_secret(flow.pk, verifier),
        shared=account.is_shared,
    )
    claims = validate_id_token(http, config, id_token=tokens.id_token, nonce=flow.nonce)
    if not tokens.refresh:
        raise _Stopped(MailOAuthResult.FAILED)
    username = _check_mailbox(http, tokens.access, account, claims)
    _save(ctx, account, _Person(claims, username), tokens.refresh)


def _check_mailbox(
    http: MicrosoftHttp, access: Secret, account: MailAccount, claims: Claims
) -> str:
    """Que sea la cuenta escrita y que su Recibidos se pueda leer. Devuelve el correo de quien
    inició sesión, para mostrarlo."""
    client = GraphClient(http, access, account.address if account.is_shared else "")
    try:
        profile = client.profile()
        names = [str(profile.get(key) or "").lower() for key in ("userPrincipalName", "mail")]
        known = {name for name in names if name}
        if not account.is_shared and account.address not in known:
            # Los alias solo existen en las cuentas de empresa.
            aliases = client.aliases() if claims.tenant_id != CONSUMERS else ()
            if account.address not in aliases:
                raise _Stopped(MailOAuthResult.WRONG_ACCOUNT)
    except (AccessDenied, SyncReset) as exc:
        raise _Stopped(MailOAuthResult.FAILED) from exc
    try:
        client.check_folder("inbox")
    except (AccessDenied, SyncReset) as exc:
        raise _Stopped(MailOAuthResult.NO_MAILBOX) from exc
    return next((name for name in names if "@" in name), "")[:254]


def _save(ctx: RequestContext, seen: MailAccount, person: _Person, refresh: Secret) -> None:
    """Guarda el token y activa la cuenta, si sigue siendo la que se comprobó."""
    with transaction.atomic():
        lock_cursors(ctx, seen.pk)
        lock_organization(ctx)
        account = scoped_qs(ctx, MailAccount).select_for_update().get(pk=seen.pk)
        same = (account.provider, account.address, account.is_shared) == (
            seen.provider, seen.address, seen.is_shared,
        )  # fmt: skip
        if not same:
            raise _Stopped(MailOAuthResult.CHANGED)
        before = account.status
        identity = (person.claims.tenant_id, person.claims.user_id)
        previous = (account.ms_tenant_id, account.ms_user_id)
        if not account.is_shared and any(previous) and previous != identity:
            # La misma dirección, otro buzón (se la dieron a otra persona): se lee desde `since`.
            scoped_qs(ctx, MailFolderCursor).filter(account=account).delete()
        account.secret = encrypt_secret(account.pk, refresh)
        account.ms_tenant_id, account.ms_user_id = identity
        account.ms_username = person.username
        account.connected_at = timezone.now()
        account.connected_by_id = ctx.user_id
        account.status = str(MailAccountStatus.ACTIVE)
        account.last_error = ""
        account.last_error_at = account.error_since = account.next_sync_at = None
        account.failure_count = account.auth_failure_count = 0
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_CONNECTED,
            target=f"mail_account:{account.pk}",
            metadata={
                "address": account.address,
                "shared": account.is_shared,
                "before": before,
                "after": account.status,
                "reconnected": any(previous),
            },
        )


def admin_link(account: MailAccount) -> str:
    """El enlace de aprobación para el administrador de Microsoft 365, o vacío si no está
    configurado."""
    config = load_config()
    if config is None:
        return ""
    return admin_consent_url(config, shared=account.is_shared, tenant_id=account.ms_tenant_id)


def probe_microsoft(
    ctx: RequestContext, account: MailAccount, *, transport: Transport | None = None
) -> ConnectionResult:
    """ "Probar conexión": renueva el token y lee las dos carpetas (sin correos)."""
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied
    config = _config()
    if not bytes(account.secret):
        return ConnectionResult(ok=False, error=MICROSOFT_CONNECT)
    http = _http(transport)
    try:
        current = decrypt_secret(account.pk, account.secret)
        tokens = refresh_tokens(http, config, refresh=current, shared=account.is_shared)
        if tokens.refresh and tokens.refresh != current:
            # Solo si nadie lo cambió entretanto (una lectura en curso también lo renueva). El
            # anterior sigue sirviendo: Microsoft no lo retira al usarlo.
            scoped_qs(ctx, MailAccount).filter(pk=account.pk, secret=bytes(account.secret)).update(
                secret=encrypt_secret(account.pk, tokens.refresh)
            )
        client = GraphClient(http, tokens.access, account.address if account.is_shared else "")
        client.check_folder("inbox")
    except (AccessDenied, SyncReset):
        return ConnectionResult(
            ok=False, error=MAILBOX_LOST if account.is_shared else MICROSOFT_CONNECT
        )
    except (ReaderError, MailSecretError) as exc:
        return ConnectionResult(ok=False, error=str(exc))
    try:
        client.check_folder("sentitems")
    except (AccessDenied, SyncReset, ReaderError):
        # Solo compartieron Recibidos: la cuenta funciona sin Enviados.
        return ConnectionResult(ok=True, folders=("Recibidos",))
    return ConnectionResult(ok=True, folders=("Recibidos", "Enviados"), sent_folder="Enviados")


def purge_flows(ctx: RequestContext, *, older_than: datetime) -> int:
    """Borra las conexiones de la organización anteriores a `older_than`. Vencen a los 10 minutos;
    lo llama `security.purge_logs` con un día de margen."""
    deleted, _ = scoped_qs(ctx, MailOAuthFlow).filter(created_at__lt=older_than).delete()
    return deleted
```

- [ ] **Step 4: Correrla**

Run: `RUN suno/correspondence/tests/test_ms_connect.py`
Expected: `25 passed` (+12 subtests).

- [ ] **Step 5: Comprobar que las pruebas atrapan lo que dicen** (sin commit)

En `_consume`, quitar `session_hash=_session_hash(session_key),` del filtro: debe fallar `test_another_user_or_another_session`. Deshacerlo.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): conectar una cuenta con Microsoft con state de un solo uso ligado a la sesión

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: La web (⚑D18, ⚑D23, ⚑D24)

**Files:**
- Create: `server/suno/correspondence/ms_views.py`, `server/suno/core/templates/suno/correspondence/ms_result.html`, `server/suno/core/templates/suno/correspondence/ms_admin_done.html`, `server/suno/correspondence/tests/test_ms_views.py`
- Modify: `server/suno/correspondence/org_urls.py`, `server/suno/correspondence/mail_forms.py`, `server/suno/correspondence/mail_views.py`, `server/suno/core/templates/suno/correspondence/mail_accounts.html`, `server/suno/core/templates/suno/correspondence/mail_account_form.html`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_views.py`:

```python
"""Correspondencia C3, spec 2, 4 y 6: las páginas de Microsoft, de punta a punta y con Microsoft
simulado."""

from __future__ import annotations

import logging
import unittest
from datetime import timedelta
from typing import Any
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from suno.core.models import MailAccount, MailOAuthFlow
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.ms_config import ADMIN_PATH, CALLBACK_PATH
from suno.correspondence.ms_identity import APP_UNAVAILABLE
from suno.correspondence.ms_views import TEXTS

from .factories import TODAY, corr_world
from .ms_factories import make_microsoft, with_microsoft_settings
from .ms_fake import FakeMicrosoft
from .test_ms_config import APP_KEY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROOT = "/plataforma/correspondencia/"


@skip_without_db
class MicrosoftPagesTests(TestCase):
    def setUp(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("suno.correspondence").setLevel, logging.NOTSET)
        with_microsoft_settings(self)
        self.c = corr_world()
        self.ms = FakeMicrosoft()
        patcher = mock.patch("suno.correspondence.ms_http.default_transport", self.ms.transport)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.account = make_microsoft(self.c, self.ms, connected=False)
        self.client.force_login(self.c.admin)

    def start(self, client: Client | None = None) -> dict[str, str]:
        response = (client or self.client).post(f"{ROOT}cuentas/{self.account.pk}/conectar/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response["Location"]).hostname, "login.microsoftonline.com")
        self.private(response)
        sent = {k: v[0] for k, v in parse_qs(urlsplit(response["Location"]).query).items()}
        self.ms.nonce = sent["nonce"]
        return sent

    def back(self, sent: dict[str, str], client: Client | None = None, **params: str) -> Any:
        values = {"code": "codigo-bueno", "state": sent["state"], **params}
        return (client or self.client).get(CALLBACK_PATH, values)

    def private(self, response: Any) -> None:
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", response["Cache-Control"])

    def form(self, **values: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "provider": "microsoft", "address": "nueva@constructora.com", "mode": "dedicated",
            "default_project": "", "since": (TODAY - timedelta(days=10)).isoformat(),
            "accion": "guardar",
        }  # fmt: skip
        return {**fields, **values}

    def test_the_registered_paths(self) -> None:
        self.assertEqual(reverse("correspondence_org:ms_callback"), CALLBACK_PATH)
        self.assertEqual(reverse("correspondence_org:ms_admin_done"), ADMIN_PATH)

    def test_connect_end_to_end(self) -> None:
        page = self.client.get(ROOT + "cuentas/")
        self.assertContains(page, "Sin conectar")
        self.assertContains(page, "Conectar con Microsoft")
        response = self.back(self.start())
        self.private(response)
        clean = response["Location"]
        self.assertNotIn("code", clean)
        self.assertNotIn("state", clean)
        result = self.client.get(clean)
        self.private(result)
        self.assertContains(result, "Cuenta conectada")
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "active")
        page = self.client.get(ROOT + "cuentas/")
        self.assertNotContains(page, "onectar con Microsoft")
        self.assertNotContains(page, "Volver a conectar")

    def test_every_result_has_its_page(self) -> None:
        self.start()
        flow = MailOAuthFlow.objects.get()
        for result, text in TEXTS.items():
            with self.subTest(result=result):
                MailOAuthFlow.objects.update(result=str(result))
                page = self.client.get(f"{ROOT}microsoft/resultado/{flow.pk}/")
                self.assertContains(page, text.title)
                self.assertEqual("/adminconsent?" in page.content.decode(), text.admin)
        self.assertContains(self.client.get(f"{ROOT}microsoft/resultado/"), "La conexión venció")

    def test_the_text_of_microsoft_is_never_shown(self) -> None:
        response = self.back(
            self.start(), error="access_denied", error_description="AADSTS65004 <b>texto</b>"
        )
        page = self.client.get(response["Location"])
        self.assertContains(page, "No se conectó la cuenta")
        self.assertNotContains(page, "AADSTS")
        self.assertNotContains(page, "<b>texto")

    def test_without_a_session_the_code_does_not_travel_to_the_login(self) -> None:
        sent = self.start()
        response = self.back(sent, Client())
        self.assertEqual(response["Location"], f"{ROOT}microsoft/resultado/")
        login = Client().get(response["Location"])
        self.assertIn("/ingresar/", login["Location"])
        self.assertNotIn("codigo", login["Location"])
        self.assertEqual(self.ms.requests, [])

    def test_another_session_of_the_same_user(self) -> None:
        sent = self.start()
        other = Client()
        other.force_login(self.c.admin)
        self.assertEqual(self.back(sent, other)["Location"], f"{ROOT}microsoft/resultado/")
        self.assertEqual(self.ms.requests, [])
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "pending")

    def test_only_the_manager_and_only_with_post(self) -> None:
        url = f"{ROOT}cuentas/{self.account.pk}/conectar/"
        self.assertEqual(self.client.get(url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.c.admin)
        self.assertEqual(strict.post(url).status_code, 403)
        self.client.force_login(self.c.contributor)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(corr_world("Ajena").admin)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertFalse(MailOAuthFlow.objects.exists())

    def test_the_result_of_another_user_or_organization_is_a_404(self) -> None:
        self.back(self.start())
        url = f"{ROOT}microsoft/resultado/{MailOAuthFlow.objects.get().pk}/"
        self.client.force_login(corr_world("Ajena").admin)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_the_administrator_page_is_public_and_changes_nothing(self) -> None:
        for query, text in (
            ({"admin_consent": "True", "tenant": "<script>x"}, "Puedes cerrar esta página"),
            ({"error": "access_denied"}, "no se completó"),
        ):
            with self.subTest(query=query), self.assertNumQueries(0):
                page = Client().get(ADMIN_PATH, query)
                self.private(page)
                self.assertContains(page, text)
                self.assertNotContains(page, "<script>x")
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "pending")

    def test_the_form_for_microsoft(self) -> None:
        page = self.client.post(ROOT + "cuentas/nueva/", self.form(accion="precargar"))
        self.assertContains(page, "Es un buzón compartido")
        for name in ("host", "security", "username", "password", "sent_folder"):
            self.assertNotContains(page, f'name="{name}"')
        page = self.client.post(
            ROOT + "cuentas/nueva/", self.form(accion="precargar", provider="gmail")
        )
        self.assertContains(page, 'name="host"')
        self.assertNotContains(page, "Es un buzón compartido")
        response = self.client.post(ROOT + "cuentas/nueva/", self.form(is_shared="on"))
        self.assertRedirects(response, ROOT + "cuentas/", fetch_redirect_response=False)
        account = MailAccount.objects.get(address="nueva@constructora.com")
        self.assertEqual((account.status, account.is_shared), ("pending", True))

    def test_probe_from_the_form(self) -> None:
        url = f"{ROOT}cuentas/{self.account.pk}/"
        new = self.client.post(ROOT + "cuentas/nueva/", self.form(accion="probar"))
        self.assertContains(new, "Guarda la cuenta")
        self.back(self.start())
        page = self.client.post(url, self.form(address=self.account.address, accion="probar"))
        self.assertContains(page, "Conexión correcta")
        self.assertContains(page, "Recibidos")

    def test_the_list_by_state(self) -> None:
        self.back(self.start())
        accounts = MailAccount.objects.filter(pk=self.account.pk)
        accounts.update(status="paused", secret=b"", last_error="Microsoft retiró el permiso")
        page = self.client.get(ROOT + "cuentas/")
        self.assertContains(page, "Volver a conectar")
        self.assertNotContains(page, 'value="reanudar"')
        accounts.update(secret=b"x", is_shared=True, ms_username="ana@constructora.com")
        page = self.client.get(ROOT + "cuentas/")
        self.assertContains(page, 'value="reanudar"')
        self.assertContains(page, "Conectada por ana@constructora.com")
        accounts.update(status="active", last_error=APP_UNAVAILABLE)
        self.assertContains(
            self.client.get(ROOT + "cuentas/"), "La conexión con Microsoft no está disponible"
        )
        page = self.client.post(
            f"{ROOT}cuentas/{self.account.pk}/accion/", {"accion": "desactivar"}, follow=True
        )
        self.assertContains(page, "También puedes retirarlo en Microsoft")

    def test_not_configured(self) -> None:
        with override_settings(SUNO_MS_CLIENT_ID=""):
            page = self.client.get(ROOT + "cuentas/")
            self.assertContains(page, "Microsoft: no configurado")
            self.assertNotContains(page, "Conectar con Microsoft")
            self.assertContains(
                self.client.get(ROOT + "cuentas/nueva/"), "Outlook (no configurado)"
            )
            page = self.client.post(ROOT + "cuentas/nueva/", self.form())
            self.assertContains(page, "no está configurado")
            response = self.client.post(f"{ROOT}cuentas/{self.account.pk}/conectar/", follow=True)
            self.assertContains(response, "no está configurado")

    def test_nothing_secret_in_the_pages(self) -> None:
        self.back(self.start())
        secret = bytes(MailAccount.objects.get(pk=self.account.pk).secret).decode()
        for url in (ROOT + "cuentas/", f"{ROOT}cuentas/{self.account.pk}/"):
            page = self.client.get(url)
            for value in (secret, "renueva-", APP_KEY, self.ms.oid, self.ms.tenant):
                self.assertNotContains(page, value)
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_views.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.ms_views'`.

- [ ] **Step 3: Formulario**

Cambios en `server/suno/correspondence/mail_forms.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_forms.py
+++ b/server/suno/correspondence/mail_forms.py
@@ -1,5 +1,6 @@
 """Formularios de la ingesta de correo (correspondencia C2, spec 6). Sin JavaScript (ADR-0020):
-"Usar los datos del proveedor" y "Probar" son envíos del formulario."""
+"Usar este proveedor" y "Probar" son envíos del formulario. Con Microsoft (C3) no hay servidor,
+usuario ni contraseña: la plantilla no los muestra y `to_data` los deja vacíos."""
 
 from __future__ import annotations
 
@@ -41,7 +42,7 @@
     address = forms.EmailField(label="Correo", max_length=254)
     host = forms.CharField(label="Servidor IMAP", max_length=253, required=False)
     security = forms.ChoiceField(
-        label="Seguridad", choices=MailSecurity.choices, initial=MailSecurity.SSL
+        label="Seguridad", choices=MailSecurity.choices, initial=MailSecurity.SSL, required=False
     )
     username = forms.CharField(
         label="Usuario (casi siempre, el mismo correo)", max_length=254, required=False
@@ -53,6 +54,7 @@
         strip=False,
         widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}, render_value=False),
     )
+    is_shared = forms.BooleanField(label="Es un buzón compartido", required=False)
     mode = forms.ChoiceField(label="Modo", choices=MailMode.choices, widget=forms.RadioSelect)
     default_project = forms.ChoiceField(label="Obra por defecto (opcional)", required=False)
     since = forms.DateField(label="Leer desde", widget=_date())
@@ -60,25 +62,35 @@
         label="Carpeta de enviados (solo si no se detecta)", max_length=300, required=False
     )
 
-    def __init__(self, *args: Any, projects: Iterable[Project], **kwargs: Any) -> None:
+    def __init__(
+        self, *args: Any, projects: Iterable[Project], microsoft: bool = True, **kwargs: Any
+    ) -> None:
+        """`microsoft`: el servidor tiene configurada la app de Microsoft."""
         super().__init__(*args, **kwargs)
         fields: Any = self.fields
         fields["default_project"].choices = EMPTY + [(str(p.pk), p.name) for p in projects]
+        if not microsoft:
+            fields["provider"].choices = [
+                (value, f"{label} (no configurado)" if value == MailProvider.MICROSOFT else label)
+                for value, label in MailProvider.choices
+            ]
 
     def to_data(self) -> AccountData:
         values = self.cleaned_data
         project = values.get("default_project")
         address = values["address"].strip().lower()
+        microsoft = values["provider"] == MailProvider.MICROSOFT
         return AccountData(
             address=address,
             provider=values["provider"],
-            host=values.get("host") or PROVIDERS[values["provider"]].host,
-            security=values["security"],
-            username=(values.get("username") or "").strip() or address,
+            host="" if microsoft else values.get("host") or PROVIDERS[values["provider"]].host,
+            security="" if microsoft else values.get("security") or str(MailSecurity.SSL),
+            username="" if microsoft else (values.get("username") or "").strip() or address,
             mode=values["mode"],
             since=values["since"],
             default_project_id=UUID(project) if project else None,
-            sent_folder=values.get("sent_folder") or "",
+            sent_folder="" if microsoft else values.get("sent_folder") or "",
+            is_shared=microsoft and bool(values.get("is_shared")),
         )
 
     @staticmethod
@@ -95,6 +107,7 @@
             else "",
             "since": account.since,
             "sent_folder": account.sent_folder,
+            "is_shared": account.is_shared,
         }
 
 
```

- [ ] **Step 4: Vistas de cuentas**

Cambios en `server/suno/correspondence/mail_views.py` (`git apply`):

```diff
--- a/server/suno/correspondence/mail_views.py
+++ b/server/suno/correspondence/mail_views.py
@@ -62,6 +62,9 @@
 )
 from .mail_rules import create_rule, move_rule, rule_from_message, sample_matches, update_rule
 from .mail_secrets import Secret, ingest_configured
+from .ms_config import microsoft_configured
+from .ms_connect import probe_microsoft
+from .ms_identity import APP_UNAVAILABLE
 from .org_views import _ctx, _page
 from .views import _context
 
@@ -71,6 +74,12 @@
     "reanudar": (resume_account, "Cuenta reanudada."),
     "desactivar": (disable_account, "Cuenta desactivada: se borró la contraseña guardada."),
 }
+DISABLED_MICROSOFT = (
+    "Cuenta desactivada: se borró el permiso guardado. También puedes retirarlo en Microsoft, en "
+    "las aplicaciones de tu cuenta."
+)
+CREATED_MICROSOFT = "Cuenta guardada. Pulsa «Conectar con Microsoft» para autorizar la lectura."
+NEW_MICROSOFT = "Guarda la cuenta y conéctala con Microsoft: después se puede probar."
 
 
 def _manager(request: HttpRequest) -> RequestContext:
@@ -91,13 +100,28 @@
 # --- Cuentas -------------------------------------------------------------------------------
 
 
+def _connect_label(account: MailAccount, microsoft: bool) -> str:
+    """El botón de la cuenta: vacío si no es de Microsoft, si ya funciona o si falta configurar."""
+    if not account.is_microsoft or not microsoft or account.status == "active":
+        return ""
+    return "Volver a conectar" if account.connected_at else "Conectar con Microsoft"
+
+
 @login_required(login_url="platform_login")
 @require_GET
 def accounts(request: HttpRequest) -> HttpResponse:
     ctx = _manager(request)
     counters = account_counters(ctx)
+    microsoft = microsoft_configured()
     rows = [
-        (account, counters.get(account.pk, {"filed": 0, "inbox": 0, "discarded": 0}))
+        {
+            "account": account,
+            "counts": counters.get(account.pk, {"filed": 0, "inbox": 0, "discarded": 0}),
+            "connect": _connect_label(account, microsoft),
+            # Microsoft sin permiso guardado: no se reanuda, se vuelve a conectar.
+            "can_resume": account.status in ("paused", "disabled")
+            and (bool(account.secret) or not account.is_microsoft),
+        }
         for account in scoped_qs(ctx, MailAccount)
         .select_related("default_project")
         .order_by("address")
@@ -105,6 +129,8 @@
     return _page(
         request, ctx, "suno/correspondence/mail_accounts.html", rows=rows,
         configured=ingest_configured(),
+        microsoft_missing=not microsoft and any(row["account"].is_microsoft for row in rows),
+        microsoft_down=any(row["account"].last_error == APP_UNAVAILABLE for row in rows),
     )  # fmt: skip
 
 
@@ -112,29 +138,39 @@
     request: HttpRequest, ctx: RequestContext, account: MailAccount | None
 ) -> HttpResponse:
     projects = scoped_qs(ctx, Project).order_by("name")
+    microsoft = microsoft_configured()
     errors: list[str] = []
     result: ConnectionResult | None = None
     if request.method == "POST":
-        form = AccountForm(request.POST, projects=projects)
+        form = AccountForm(request.POST, projects=projects, microsoft=microsoft)
         action = request.POST.get("accion", "guardar")
         if action == "precargar":
             data = request.POST.copy()
             preset = PROVIDERS.get(data.get("provider", ""), PROVIDERS["other"])
             data["host"] = preset.host
             data["security"] = preset.security
-            form = AccountForm(data, projects=projects)
+            form = AccountForm(data, projects=projects, microsoft=microsoft)
             form.is_valid()
         elif form.is_valid():
             data_obj = form.to_data()
             password: str = Secret(form.cleaned_data.get("password") or "")
             try:
-                if action == "probar":
+                if action == "probar" and data_obj.is_microsoft:
+                    if account is None or not account.is_microsoft:
+                        raise CorrespondenceRejected([NEW_MICROSOFT])
+                    result = probe_microsoft(ctx, account)
+                elif action == "probar":
                     if not password and account is not None:
                         password = stored_password(ctx, account, data_obj)
                     result = probe_connection(ctx, data_obj, password)
                 elif account is None:
                     create_account(ctx, data_obj, password)
-                    messages.success(request, "Cuenta vinculada: se leerá en la próxima corrida.")
+                    messages.success(
+                        request,
+                        CREATED_MICROSOFT
+                        if data_obj.is_microsoft
+                        else "Cuenta vinculada: se leerá en la próxima corrida.",
+                    )
                     return redirect("correspondence_org:accounts")
                 else:
                     update_account(ctx, account.pk, data_obj, password)
@@ -154,12 +190,14 @@
                 "since": default_since(timezone.localdate()),
             }
         )
-        form = AccountForm(initial=initial, projects=projects)
+        form = AccountForm(initial=initial, projects=projects, microsoft=microsoft)
     provider = str(form["provider"].value() or "other")
     return _page(
         request, ctx, "suno/correspondence/mail_account_form.html", form=form, account=account,
         errors=errors, result=result, help=PROVIDERS.get(provider, PROVIDERS["other"]).help,
-        configured=ingest_configured(),
+        configured=ingest_configured(), is_microsoft=provider == "microsoft",
+        microsoft_configured=microsoft,
+        connect=_connect_label(account, microsoft) if account is not None else "",
     )  # fmt: skip
 
 
@@ -194,6 +232,8 @@
         elif action in ACTIONS:
             function, done = ACTIONS[action]
             function(ctx, account.pk)
+            if action == "desactivar" and account.is_microsoft:
+                done = DISABLED_MICROSOFT
             messages.success(request, done)
     except CorrespondenceRejected as exc:
         for error in exc.errors[:5]:
```

- [ ] **Step 5: Vistas de Microsoft y URLs**

Crear `server/suno/correspondence/ms_views.py`:

```python
"""Páginas de la conexión con Microsoft (correspondencia C3, spec 2 y 6).

El regreso (`callback`) llega como una navegación `GET` desde otro sitio: la cookie de sesión es
`SameSite=Lax`, así que viene. La dirección trae el código y el `state`, por eso:

- siempre termina en una redirección a una dirección limpia (el código no queda en el historial);
- no usa `login_required`: pondría la dirección completa, con el código, en `?next=`;
- responde con `Referrer-Policy: no-referrer` y `Cache-Control: no-store`. Caddy respeta esa
  cabecera y quita el código y el `state` de su log (`infra/Caddyfile`).
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.utils.cache import add_never_cache_headers
from django.views.decorators.http import require_GET, require_POST

from suno.core.context import RequestContext
from suno.core.models import MailOAuthFlow, MailOAuthResult
from suno.core.scoping import scoped_qs

from .common import CorrespondenceRejected
from .mail_views import _account, _manager
from .ms_connect import admin_link, complete_connection, start_connection
from .org_views import _ctx, _page


@dataclass(frozen=True)
class _Text:
    title: str
    body: str
    #: Con el enlace de aprobación para el administrador.
    admin: bool = False


#: Lo único que se lee del regreso. `error_description` no: ni se muestra ni se guarda.
PARAMS = ("code", "state", "error")
EXPIRED = _Text(
    "La conexión venció",
    "Pasaron más de 10 minutos, ya se había usado o se abrió en otra sesión. Vuelve a la lista y "
    "pulsa «Conectar con Microsoft» otra vez.",
)
TEXTS: dict[str, _Text] = {
    str(MailOAuthResult.CONNECTED): _Text(
        "Cuenta conectada", "SUNO leerá el correo en la próxima corrida, en unos minutos."
    ),
    str(MailOAuthResult.WRONG_ACCOUNT): _Text(
        "Iniciaste sesión con otra cuenta",
        "La cuenta de Microsoft no es la que escribiste en SUNO. Conéctala otra vez y elige la "
        "correcta. Si la dirección es un alias de una cuenta personal, escribe la principal. Si "
        "es un buzón compartido, márcalo en la cuenta.",
    ),
    str(MailOAuthResult.NO_MAILBOX): _Text(
        "No se pudo leer el buzón",
        "La cuenta inició sesión, pero Microsoft no deja leer ese buzón. Si es compartido, pide "
        "al administrador acceso completo para la persona que lo conecta y comprueba que la "
        "dirección sea la principal. Si es propio, comprueba que tenga correo de Outlook.",
    ),
    str(MailOAuthResult.ADMIN): _Text(
        "Falta la aprobación del administrador",
        "En tu empresa, un administrador de Microsoft 365 debe aprobar SUNO una vez. Envíale este "
        "enlace y, cuando lo apruebe, conecta la cuenta otra vez.",
        admin=True,
    ),
    str(MailOAuthResult.CANCELLED): _Text(
        "No se conectó la cuenta",
        "El acceso no se aprobó en Microsoft. Si Microsoft te dijo que hace falta un "
        "administrador, envíale este enlace y, cuando lo apruebe, conecta la cuenta otra vez.",
        admin=True,
    ),
    str(MailOAuthResult.CHANGED): _Text(
        "La cuenta cambió mientras la conectabas",
        "Alguien cambió la dirección o el tipo de buzón. Revísala y conéctala otra vez.",
    ),
    str(MailOAuthResult.FORBIDDEN): _Text(
        "Ya no puedes conectar cuentas", "Tu acceso en SUNO cambió mientras conectabas la cuenta."
    ),
    str(MailOAuthResult.UNAVAILABLE): _Text(
        "La conexión con Microsoft no está disponible",
        "No es un problema de tu cuenta. Inténtalo más tarde y, si sigue igual, avisa a quien "
        "opera SUNO.",
    ),
    str(MailOAuthResult.FAILED): _Text(
        "No se pudo conectar la cuenta",
        "Microsoft respondió algo que SUNO no pudo comprobar. La cuenta quedó como estaba: "
        "inténtalo otra vez.",
    ),
}


def _private(response: HttpResponse) -> HttpResponse:
    add_never_cache_headers(response)
    response["Referrer-Policy"] = "no-referrer"
    return response


@login_required(login_url="platform_login")
@require_POST
def connect(request: HttpRequest, account_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    account = _account(ctx, account_id)
    try:
        url = start_connection(ctx, account.pk, request.session.session_key or "")
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
        return redirect("correspondence_org:accounts")
    # La arma `ms_identity.authorize_url` con un servidor fijo: nada viene de la petición.
    return _private(HttpResponseRedirect(url))


def _return_context(request: HttpRequest) -> RequestContext | None:
    """`None` sin sesión o sin la sección: la página limpia pide entrar o contesta 404, sin el
    código en la dirección."""
    if not request.user.is_authenticated:
        return None
    try:
        return _ctx(request)
    except Http404:
        return None


@require_GET
def callback(request: HttpRequest) -> HttpResponse:
    ctx = _return_context(request)
    flow: MailOAuthFlow | None = None
    if ctx is not None:
        params = {name: request.GET[name] for name in PARAMS if name in request.GET}
        flow = complete_connection(ctx, params, request.session.session_key or "")
    if flow is None:
        return _private(redirect("correspondence_org:ms_expired"))
    return _private(redirect("correspondence_org:ms_result", flow.pk))


@login_required(login_url="platform_login")
@require_GET
def expired(request: HttpRequest) -> HttpResponse:
    return _result(request, EXPIRED, ok=False)


@login_required(login_url="platform_login")
@require_GET
def result(request: HttpRequest, flow_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    flow = (
        scoped_qs(ctx, MailOAuthFlow)
        .select_related("account")
        .filter(pk=flow_id, user_id=ctx.user_id)
        .exclude(result="")
        .first()
    )
    if flow is None:
        raise Http404
    text = TEXTS[flow.result]
    return _result(
        request, text, ok=flow.result == MailOAuthResult.CONNECTED, flow=flow,
        admin_url=admin_link(flow.account) if text.admin else "",
    )  # fmt: skip


def _result(request: HttpRequest, text: _Text, **context: object) -> HttpResponse:
    ctx = _manager(request)
    return _private(_page(request, ctx, "suno/correspondence/ms_result.html", text=text, **context))


@require_GET
def admin_done(request: HttpRequest) -> HttpResponse:
    """Adonde Microsoft devuelve al administrador. Quien llega puede no tener cuenta en SUNO: es
    una página informativa, que **no comprueba, vincula ni cambia nada** (Microsoft advierte que
    estos parámetros los puede inventar cualquiera)."""
    approved = "error" not in request.GET
    return _private(
        render(request, "suno/correspondence/ms_admin_done.html", {"approved": approved})
    )
```

Cambios en `server/suno/correspondence/org_urls.py` (`git apply`):

```diff
--- a/server/suno/correspondence/org_urls.py
+++ b/server/suno/correspondence/org_urls.py
@@ -2,7 +2,7 @@
 
 from django.urls import path
 
-from . import mail_views, org_views
+from . import mail_views, ms_views, org_views
 
 app_name = "correspondence_org"
 
@@ -28,6 +28,13 @@
     path("cuentas/nueva/", mail_views.account_new, name="account_new"),
     path("cuentas/<uuid:account_id>/", mail_views.account_edit, name="account_edit"),
     path("cuentas/<uuid:account_id>/accion/", mail_views.account_action, name="account_action"),
+    # C3: Microsoft. `retorno/` y `aprobacion/` están registradas en Microsoft Entra
+    # (`ms_config.CALLBACK_PATH` y `ADMIN_PATH`).
+    path("cuentas/<uuid:account_id>/conectar/", ms_views.connect, name="account_connect"),
+    path("microsoft/retorno/", ms_views.callback, name="ms_callback"),
+    path("microsoft/aprobacion/", ms_views.admin_done, name="ms_admin_done"),
+    path("microsoft/resultado/", ms_views.expired, name="ms_expired"),
+    path("microsoft/resultado/<uuid:flow_id>/", ms_views.result, name="ms_result"),
     path("reglas/", mail_views.rules, name="rules"),
     path("reglas/nueva/", mail_views.rule_new, name="rule_new"),
     path("reglas/<uuid:rule_id>/editar/", mail_views.rule_edit, name="rule_edit"),
```

- [ ] **Step 6: Plantillas nuevas**

Crear `server/suno/core/templates/suno/correspondence/ms_result.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}{{ text.title }}{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:accounts' %}">Cuentas de correo</a></p><h1>{{ text.title }}</h1>{% if flow %}<p>{{ flow.account.address }}</p>{% endif %}</div>
</section>
<section class="pj-panel">
  <p class="{% if ok %}cl-warn{% else %}pj-message pj-message-error{% endif %}" role="{% if ok %}status{% else %}alert{% endif %}">{{ text.body }}</p>
  {% if admin_url %}
  <div class="co-form"><div class="co-grid"><label class="co-wide">Enlace para el administrador de Microsoft 365
    <textarea rows="4" readonly>{{ admin_url }}</textarea>
  </label></div></div>
  <p class="cl-note">El enlace abre una página de Microsoft que muestra los permisos: leer el correo, sin escribir ni enviar. Aprobarlo no conecta ninguna cuenta.</p>
  {% endif %}
  {% if flow and not ok %}
  <form method="post" action="{% url 'correspondence_org:account_connect' flow.account.pk %}">
    {% csrf_token %}
    <p class="co-actions"><button class="button" type="submit">Conectar con Microsoft otra vez</button> <a class="button secondary" href="{% url 'correspondence_org:account_edit' flow.account.pk %}">Revisar la cuenta</a></p>
  </form>
  {% else %}
  <p class="co-actions"><a class="button" href="{% url 'correspondence_org:accounts' %}">Ver las cuentas</a></p>
  {% endif %}
</section>
{% endblock %}
```

Crear `server/suno/core/templates/suno/correspondence/ms_admin_done.html`:

```django
{% load static %}
<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex">
  <meta name="theme-color" content="#faf9f2">
  <title>Aprobación en Microsoft 365 · SUNO</title>
  <link rel="icon" type="image/png" href="{% static 'suno/brand/Icon_App.png' %}">
  <link rel="stylesheet" href="{% static 'suno/css/tokens.css' %}?v=20261108-topo-v1">
  <link rel="stylesheet" href="{% static 'suno/css/web.css' %}?v=20261112-names-v1">
  <link rel="stylesheet" href="{% static 'suno/css/projects.css' %}?v=20261212-corresp-c2">
</head>
<body class="workspace-page pj-page">
  <main class="workspace-content">
    <section class="workspace-heading"><div><p class="editorial-label">SUNO · Microsoft 365</p>
      <h1>{% if approved %}Puedes cerrar esta página{% else %}La aprobación no se completó{% endif %}</h1></div></section>
    <section class="pj-panel">
      {% if approved %}
      <p>Si aprobaste SUNO en Microsoft 365, avisa a la persona que te envió el enlace: ya puede conectar la cuenta de correo desde SUNO.</p>
      {% else %}
      <p>Microsoft no registró la aprobación. Puedes abrir el enlace otra vez con una cuenta de administrador de la empresa.</p>
      {% endif %}
      <p class="cl-note">Esta página no cambia nada en SUNO. El permiso se puede retirar en el centro de administración de Microsoft Entra, en «Aplicaciones empresariales».</p>
    </section>
  </main>
</body>
</html>
```

- [ ] **Step 7: Plantillas de C2 que cambian**

Cambios en `server/suno/core/templates/suno/correspondence/mail_accounts.html` (`git apply`):

```diff
--- a/server/suno/core/templates/suno/correspondence/mail_accounts.html
+++ b/server/suno/core/templates/suno/correspondence/mail_accounts.html
@@ -8,29 +8,35 @@
 <section class="pj-panel">
   {% if not configured %}<p class="pj-message pj-message-error" role="alert">Ingesta no configurada: falta la llave del servidor (SUNO_MAIL_SECRET_KEYS). Pídela a quien opera SUNO.</p>
   {% else %}<p class="co-actions"><a class="button" href="{% url 'correspondence_org:account_new' %}">Vincular una cuenta</a></p>{% endif %}
+  {% if microsoft_missing %}<p class="pj-message pj-message-error" role="alert">Microsoft: no configurado en este servidor. Las cuentas de Microsoft no se leen. Pídelo a quien opera SUNO.</p>
+  {% elif microsoft_down %}<p class="pj-message pj-message-error" role="alert">La conexión con Microsoft no está disponible. No es un problema de tus cuentas: avisa a quien opera SUNO.</p>{% endif %}
   {% if rows %}
   <div class="pj-scroll">
     <table class="pj-table co-table">
       <caption class="sr-only">Cuentas de correo</caption>
       <thead><tr><th scope="col">Cuenta</th><th scope="col">Obra por defecto</th><th scope="col">Estado</th><th scope="col">Último error</th><th scope="col">Últimos 7 días</th><th scope="col">Acciones</th></tr></thead>
       <tbody>
-      {% for account, counts in rows %}
+      {% for row in rows %}{% with account=row.account counts=row.counts %}
         <tr>
-          <td class="pj-name"><a href="{% url 'correspondence_org:account_edit' account.pk %}">{{ account.address }}</a><br><small class="cl-note">{{ account.get_provider_display }} · {% if account.mode == "dedicated" %}dedicada{% else %}personal{% endif %}</small></td>
+          <td class="pj-name"><a href="{% url 'correspondence_org:account_edit' account.pk %}">{{ account.address }}</a><br><small class="cl-note">{{ account.get_provider_display }} · {% if account.mode == "dedicated" %}dedicada{% else %}personal{% endif %}{% if account.is_shared %} · buzón compartido{% endif %}</small>{% if account.is_shared and account.ms_username %}<br><small class="cl-note">Conectada por {{ account.ms_username }}</small>{% endif %}</td>
           <td class="pj-wrap">{{ account.default_project.name|default:"—" }}</td>
-          <td>{% if account.status == "error" or account.status == "paused" %}<span class="pj-late">{{ account.get_status_display }}</span>{% else %}{{ account.get_status_display }}{% endif %}<br><small class="cl-note">Última lectura: {{ account.last_sync_at|date:"d/m/Y H:i"|default:"nunca" }}</small></td>
+          <td>{% if account.status == "error" or account.status == "paused" or account.status == "pending" %}<span class="pj-late">{{ account.get_status_display }}</span>{% else %}{{ account.get_status_display }}{% endif %}<br><small class="cl-note">Última lectura: {{ account.last_sync_at|date:"d/m/Y H:i"|default:"nunca" }}</small></td>
           <td class="pj-wrap">{% if account.last_error %}<span class="pj-late">{{ account.last_error }}</span><br><small class="cl-note">{{ account.last_error_at|date:"d/m/Y H:i" }}</small>{% else %}—{% endif %}</td>
           <td>{{ counts.filed }} radicado{{ counts.filed|pluralize }}<br><small class="cl-note">{{ counts.inbox }} en bandeja · {{ counts.discarded }} descartado{{ counts.discarded|pluralize }}</small></td>
           <td class="pj-wrap">
+            {% if row.connect %}<form method="post" action="{% url 'correspondence_org:account_connect' account.pk %}" class="co-inline-form">
+              {% csrf_token %}
+              <button class="button" type="submit">{{ row.connect }}</button>
+            </form>{% endif %}
             <form method="post" action="{% url 'correspondence_org:account_action' account.pk %}" class="co-inline-form">
               {% csrf_token %}
               {% if account.status == "active" or account.status == "error" %}<button class="text-link" type="submit" name="accion" value="sincronizar">Sincronizar ahora</button> · <button class="text-link" type="submit" name="accion" value="pausar">Pausar</button>{% endif %}
-              {% if account.status == "paused" or account.status == "disabled" %}<button class="text-link" type="submit" name="accion" value="reanudar">Reanudar</button>{% endif %}
+              {% if row.can_resume %}<button class="text-link" type="submit" name="accion" value="reanudar">Reanudar</button>{% endif %}
               {% if account.status != "disabled" %} · <button class="text-link" type="submit" name="accion" value="desactivar">Desactivar</button>{% endif %}
             </form>
           </td>
         </tr>
-      {% endfor %}
+      {% endwith %}{% endfor %}
       </tbody>
     </table>
   </div>
```

Cambios en `server/suno/core/templates/suno/correspondence/mail_account_form.html` (`git apply`):

```diff
--- a/server/suno/core/templates/suno/correspondence/mail_account_form.html
+++ b/server/suno/core/templates/suno/correspondence/mail_account_form.html
@@ -8,26 +8,33 @@
   {% if not configured %}<p class="pj-message pj-message-error" role="alert">Ingesta no configurada: falta la llave del servidor (SUNO_MAIL_SECRET_KEYS).</p>{% endif %}
   {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
   {% if result %}{% if result.ok %}<p class="cl-warn" role="status">Conexión correcta. Carpetas: {{ result.folders|join:", " }}. Enviados: {{ result.sent_folder|default:"no se encontró: escríbela abajo" }}.</p>{% else %}<p class="pj-message pj-message-error" role="alert">{{ result.error }}</p>{% endif %}{% endif %}
+  {% if is_microsoft and not microsoft_configured %}<p class="pj-message pj-message-error" role="alert">Microsoft: no configurado en este servidor. Pídelo a quien opera SUNO.</p>{% endif %}
   <p class="cl-note">{{ help }}</p>
+  {% if connect %}<form method="post" action="{% url 'correspondence_org:account_connect' account.pk %}">
+    {% csrf_token %}
+    <p class="co-actions"><button class="button" type="submit">{{ connect }}</button></p>
+  </form>{% endif %}
   <form method="post" class="co-form" autocomplete="off">
     {% for error in form.non_field_errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
     <fieldset>
-      <legend>Servidor</legend>
+      <legend>{% if is_microsoft %}Proveedor{% else %}Servidor{% endif %}</legend>
       <div class="co-grid">
         {% include "suno/correspondence/_field.html" with field=form.provider %}
-        <p class="co-actions"><button class="button secondary" type="submit" name="accion" value="precargar">Usar los datos del proveedor</button></p>
-        {% include "suno/correspondence/_field.html" with field=form.host %}
-        {% include "suno/correspondence/_field.html" with field=form.security %}
+        <p class="co-actions"><button class="button secondary" type="submit" name="accion" value="precargar">Usar este proveedor</button></p>
+        {% if not is_microsoft %}{% include "suno/correspondence/_field.html" with field=form.host %}
+        {% include "suno/correspondence/_field.html" with field=form.security %}{% endif %}
       </div>
     </fieldset>
     <fieldset>
       <legend>Cuenta</legend>
       <div class="co-grid">
         {% include "suno/correspondence/_field.html" with field=form.address %}
-        {% include "suno/correspondence/_field.html" with field=form.username %}
-        {% include "suno/correspondence/_field.html" with field=form.password %}
+        {% if is_microsoft %}<label class="co-check">{{ form.is_shared }} {{ form.is_shared.label }}</label>
+        {% else %}{% include "suno/correspondence/_field.html" with field=form.username %}
+        {% include "suno/correspondence/_field.html" with field=form.password %}{% endif %}
       </div>
-      {% if account %}<p class="cl-note">Déjala en blanco para conservar la contraseña guardada. SUNO no la muestra nunca.</p>{% endif %}
+      {% if is_microsoft %}<p class="cl-note">Un buzón compartido lo conecta una persona con acceso completo a él. SUNO pide permiso para leer sus buzones compartidos solo en ese caso.{% if account.connected_at %} Cambiar la dirección o esta casilla obliga a conectar otra vez.{% endif %}</p>
+      {% elif account %}<p class="cl-note">Déjala en blanco para conservar la contraseña guardada. SUNO no la muestra nunca.</p>{% endif %}
     </fieldset>
     <fieldset>
       <legend>Qué se lee</legend>
@@ -35,12 +42,12 @@
         <div class="co-wide co-radio"><span>Modo *</span>{{ form.mode }}{% for error in form.mode.errors %}<small class="pj-late" role="alert">{{ error }}</small>{% endfor %}</div>
         {% include "suno/correspondence/_field.html" with field=form.default_project %}
         {% include "suno/correspondence/_field.html" with field=form.since %}
-        {% include "suno/correspondence/_field.html" with field=form.sent_folder %}
+        {% if not is_microsoft %}{% include "suno/correspondence/_field.html" with field=form.sent_folder %}{% endif %}
       </div>
       <p class="cl-note">Dedicada: entra todo lo que llega. Personal: solo los hilos ya radicados, los remitentes del directorio y lo que cumpla una regla; lo demás ni se descarga.</p>
     </fieldset>
     <p class="co-actions">
-      <button class="button secondary" type="submit" name="accion" value="probar">Probar conexión</button>
+      {% if not is_microsoft or account.connected_at %}<button class="button secondary" type="submit" name="accion" value="probar">Probar conexión</button>{% endif %}
       <button class="button" type="submit" name="accion" value="guardar">Guardar</button>
     </p>
     {% csrf_token %}
```

- [ ] **Step 8: Correr las de la web, las de C2 y las guardias de plantillas**

Run: `RUN suno/correspondence/tests/test_ms_views.py suno/correspondence/tests/test_mail_views.py suno/core/tests/test_templates_csrf.py suno/core/tests/test_architecture.py`
Expected: `42 passed` (+54 subtests).

- [ ] **Step 9: LINT y commit**

```bash
git add server/suno
git commit -m "feat(correspondencia): conectar, volver a conectar y resultado de Microsoft en la web

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Limpieza diaria y rotación de llaves (⚑D27)

**Files:**
- Modify: `server/suno/jobs/periodic.py`, `server/suno/management/commands/rotate_mail_secrets.py`
- Create: `server/suno/correspondence/tests/test_ms_jobs.py`

- [ ] **Step 1: La prueba que falla**

Crear `server/suno/correspondence/tests/test_ms_jobs.py`:

```python
"""Correspondencia C3: la limpieza diaria de las conexiones y la rotación de llaves con tokens de
Microsoft."""

from __future__ import annotations

import io
import unittest
import uuid
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from suno.core.models import MailOAuthFlow
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.ms_connect import start_connection
from suno.jobs import periodic
from suno.jobs.queue import JobRecord
from suno.jobs.registry import handler_for

from .mail_factories import KEY, OLD_KEY
from .ms_factories import microsoft_world, with_microsoft_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class MicrosoftJobTests(TestCase):
    def test_the_daily_purge_deletes_old_flows(self) -> None:
        with_microsoft_settings(self)
        world = microsoft_world()
        for _ in range(2):
            start_connection(world.corr.ctx(), world.account.pk, "sesion")
        old = MailOAuthFlow.objects.all()[0]
        MailOAuthFlow.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=2)
        )
        handler = handler_for(periodic.PURGE_SECURITY_LOGS)
        assert handler is not None
        output = handler(
            JobRecord(
                id=uuid.uuid4(), org_id=world.corr.org.pk, type=periodic.PURGE_SECURITY_LOGS,
                payload={}, attempts=1, max_attempts=1,
            )
        )  # fmt: skip
        self.assertEqual((output or {})["mail_oauth_flows"], 1)
        self.assertEqual(MailOAuthFlow.objects.count(), 1)

    def test_rotated_tokens_still_work(self) -> None:
        with_microsoft_settings(self)
        with override_settings(SUNO_MAIL_SECRET_KEYS=OLD_KEY):
            world = microsoft_world()
        with override_settings(SUNO_MAIL_SECRET_KEYS=f"{KEY},{OLD_KEY}"):
            call_command("rotate_mail_secrets", stdout=io.StringIO())
        with override_settings(SUNO_MAIL_SECRET_KEYS=KEY):
            self.assertEqual(world.sync().status, "ok")
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_ms_jobs.py`
Expected: FAIL con `KeyError: 'mail_oauth_flows'`.

- [ ] **Step 3: Implementar**

Cambios en `server/suno/jobs/periodic.py` (`git apply`):

```diff
--- a/server/suno/jobs/periodic.py
+++ b/server/suno/jobs/periodic.py
@@ -19,10 +19,11 @@
    más antiguos que `AUDIT_EVENT_RETENTION_DAYS` y los registros de
    django-axes (usuario e IP en claro) más antiguos que
    `AXES_LOG_RETENTION_DAYS`, y los `nonce` gastados de los formularios de
-   correspondencia de más de un día (C1). Plazos y motivo en
-   `docs/seguridad/retencion.md`.
+   correspondencia (C1) y las conexiones con Microsoft (C3) de más de un día.
+   Plazos y motivo en `docs/seguridad/retencion.md`.
 5. `correspondence.sync_mail` — la lectura de las cuentas de correo de la
-   organización (correspondencia C2, `correspondence/mail_sync.py`). Sin llave
+   organización por IMAP y por Microsoft Graph (correspondencia C2 y C3,
+   `correspondence/mail_sync.py`). Sin llave
    (`SUNO_MAIL_SECRET_KEYS`) no hace nada. Su hermano puntual,
    `correspondence.sync_mail_account`, es el "Sincronizar ahora" de una cuenta:
    no es periódico (no tiene entrada en `PERIODIC_JOBS`) y lo encola la web.
@@ -81,6 +82,7 @@
 from suno.correspondence.files import purge_spent_tokens
 from suno.correspondence.mail_accounts import MAIL_SYNC_ACCOUNT
 from suno.correspondence.mail_sync import ingest_context, sync_account, sync_organization
+from suno.correspondence.ms_connect import purge_flows
 from suno.jobs import queue
 from suno.jobs.queue import JobRecord
 from suno.jobs.registry import register
@@ -315,6 +317,10 @@
         "communication_form_tokens": purge_spent_tokens(
             system_context(record.org_id), older_than=now - timedelta(days=1)
         ),
+        # Conexiones con Microsoft en curso, usadas o abandonadas (vencen a los 10 minutos).
+        "mail_oauth_flows": purge_flows(
+            system_context(record.org_id), older_than=now - timedelta(days=1)
+        ),
     }
 
 
```

Cambios en `server/suno/management/commands/rotate_mail_secrets.py` (`git apply`):

```diff
--- a/server/suno/management/commands/rotate_mail_secrets.py
+++ b/server/suno/management/commands/rotate_mail_secrets.py
@@ -1,5 +1,6 @@
-"""Vuelve a cifrar las contraseñas de las cuentas de correo con la primera llave de
-`SUNO_MAIL_SECRET_KEYS` (correspondencia C2, spec 4.1, ⚑D11).
+"""Vuelve a cifrar las contraseñas de las cuentas de correo, y los tokens de renovación de las de
+Microsoft (C3), con la primera llave de `SUNO_MAIL_SECRET_KEYS` (correspondencia C2, spec 4.1,
+⚑D11).
 
 Procedimiento completo en `docs/operacion/incidentes.md`, "Rotar las llaves del correo":
 poner la llave nueva **primera** (la vieja detrás), recrear `api` y `worker`, correr este
```

- [ ] **Step 4: Correrla, con las de la cola**

Run: `RUN suno/correspondence/tests/test_ms_jobs.py suno/correspondence/tests/test_mail_jobs.py suno/jobs`
Expected: todo verde.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno
git commit -m "feat(correspondencia): limpieza diaria de las conexiones con Microsoft

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Variables de entorno y Caddy (⚑D17, ⚑D18)

**Files:**
- Modify: `infra/.env.example`, `infra/docker-compose.yml`, `infra/scripts/ci_dast_env.sh`, `infra/Caddyfile`
- Create: `infra/scripts/tests/test_caddy_microsoft.py`

- [ ] **Step 1: La prueba que falla**

Crear `infra/scripts/tests/test_caddy_microsoft.py`:

```python
"""El regreso de Microsoft en Caddy (correspondencia C3, ADR-0046).

La dirección de regreso trae el código de autorización y el `state`. Caddy no los escribe en su
log y respeta el `Referrer-Policy: no-referrer` que pone Django en esa respuesta.
"""

import pathlib
import re
import unittest

_CADDYFILE = pathlib.Path(__file__).resolve().parents[2] / "Caddyfile"


class CaddyMicrosoftReturnTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _CADDYFILE.read_text(encoding="utf-8")

    def test_the_log_drops_the_code_and_the_state(self) -> None:
        block = re.search(r"request>uri query \{(.*?)\}", self.text, re.S)
        self.assertIsNotNone(block)
        for name in ("code", "state"):
            self.assertRegex(block.group(1), rf"(?m)^\s*(replace|delete) {name}\b")

    def test_referrer_policy_is_only_a_default(self) -> None:
        values = re.findall(r"(?m)^\s*(\S*)Referrer-Policy\b", self.text)
        self.assertEqual(values, ["?"])


if __name__ == "__main__":
    unittest.main()
```

Run: `MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/r:ro" -w /r python:3.12-slim python -m unittest infra/scripts/tests/test_caddy_microsoft.py`
Expected: FAIL en las dos pruebas.

- [ ] **Step 2: Caddy**

Cambios en `infra/Caddyfile` (`git apply`):

```diff
--- a/infra/Caddyfile
+++ b/infra/Caddyfile
@@ -92,7 +92,9 @@
 		# certificado interno o HTTP plano el navegador la ignora o no aplica.
 		Strict-Transport-Security "max-age=31536000; includeSubDomains; preload"
 		X-Content-Type-Options "nosniff"
-		Referrer-Policy "same-origin"
+		# Con `?`, solo si Django no puso otra: el regreso de Microsoft trae un código en la
+		# dirección y responde `no-referrer` (correspondencia C3, ms_views.py).
+		?Referrer-Policy "same-origin"
 		# Sin nombre ni versión del servidor en las respuestas.
 		-Server
 	}
@@ -109,8 +111,18 @@
 		Cross-Origin-Opener-Policy "same-origin"
 	}
 
+	# Las direcciones van completas al log. La del regreso de Microsoft trae el código de
+	# autorización y el `state` (correspondencia C3): se quitan de la consulta.
 	log {
 		output stdout
-		format json
+		format filter {
+			wrap json
+			fields {
+				request>uri query {
+					replace code REDACTED
+					replace state REDACTED
+				}
+			}
+		}
 	}
 }
```

- [ ] **Step 3: Variables**

Cambios en `infra/.env.example` (`git apply`):

```diff
--- a/infra/.env.example
+++ b/infra/.env.example
@@ -135,6 +135,19 @@
 # cualquier servidor público. Nunca deja pasar una IP privada.
 SUNO_MAIL_HOST_ALLOWLIST=
 
+# --- Microsoft 365 y Outlook (correspondencia C3, ADR-0046) ----------------
+# La app de SUNO en Microsoft Entra: guía paso a paso en docs/operacion/microsoft-entra.md.
+# Vacías: Microsoft aparece como "No configurado" y lo demás sigue igual. El identificador es el
+# "Id. de aplicación (cliente)"; el secreto es el VALOR del secreto de cliente, no su id.
+SUNO_MS_CLIENT_ID=
+SUNO_MS_CLIENT_SECRET=
+# Alternativa recomendada en producción: ruta a un archivo montado con el secreto. Gana sobre la
+# variable.
+SUNO_MS_CLIENT_SECRET_FILE=
+# Origen público, sin ruta ni barra final. Vacío: https://CADDY_DOMAIN. Solo hace falta si SUNO
+# se publica con otro nombre o puerto.
+SUNO_PUBLIC_ORIGIN=
+
 # --- Caddy (TLS / reverse proxy, ADR-010, RD-15) ----------------------------
 # "localhost" = certificado interno autofirmado de Caddy (sin red, sin ACME).
 # En producción: el dominio DNS real, p. ej. registros.tuempresa.com — Caddy
```

Cambios en `infra/docker-compose.yml` (`git apply`):

```diff
--- a/infra/docker-compose.yml
+++ b/infra/docker-compose.yml
@@ -53,6 +53,12 @@
     SUNO_MAIL_SECRET_KEYS_FILE: ${SUNO_MAIL_SECRET_KEYS_FILE:-}
     SUNO_MAIL_HOST_ALLOWLIST: ${SUNO_MAIL_HOST_ALLOWLIST:-}
     JOB_MAIL_SYNC_INTERVAL_SECONDS: ${JOB_MAIL_SYNC_INTERVAL_SECONDS:-300}
+    # Correspondencia C3 (Microsoft Graph): vacías, Microsoft queda "No configurado". `api` cambia
+    # el código por los tokens y `worker` lee el correo: los dos las necesitan.
+    SUNO_MS_CLIENT_ID: ${SUNO_MS_CLIENT_ID:-}
+    SUNO_MS_CLIENT_SECRET: ${SUNO_MS_CLIENT_SECRET:-}
+    SUNO_MS_CLIENT_SECRET_FILE: ${SUNO_MS_CLIENT_SECRET_FILE:-}
+    SUNO_PUBLIC_ORIGIN: ${SUNO_PUBLIC_ORIGIN:-https://${CADDY_DOMAIN}}
   volumes:
     # Solo se usa con STORAGE_BACKEND=localfs; compartido para que el GC del
     # worker vea los mismos adjuntos que la API.
```

Cambios en `infra/scripts/ci_dast_env.sh` (`git apply`):

```diff
--- a/infra/scripts/ci_dast_env.sh
+++ b/infra/scripts/ci_dast_env.sh
@@ -55,6 +55,11 @@
 SUNO_MAIL_SECRET_KEYS=
 SUNO_MAIL_SECRET_KEYS_FILE=
 SUNO_MAIL_HOST_ALLOWLIST=
+# Correspondencia C3: sin app de Microsoft (el DAST no la usa).
+SUNO_MS_CLIENT_ID=
+SUNO_MS_CLIENT_SECRET=
+SUNO_MS_CLIENT_SECRET_FILE=
+SUNO_PUBLIC_ORIGIN=
 CADDY_DOMAIN=${DAST_HOST}
 CADDY_ACME_EMAIL=ci@example.invalid
 # TEST-NET-3 (RFC 5737): ningún cliente real del CI está ahí, así que el
```

- [ ] **Step 4: Comprobar**

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/r:ro" -w /r python:3.12-slim python -m unittest infra/scripts/tests/test_caddy_microsoft.py infra/scripts/tests/test_keepalive.py
bash infra/scripts/check_envvars.sh infra/.env.example infra/.env.example
ENV_FILE=../c3-dast.env bash infra/scripts/ci_dast_env.sh >/dev/null && bash infra/scripts/check_envvars.sh ../c3-dast.env infra/.env.example && rm ../c3-dast.env
sed 's/^CADDY_DOMAIN=.*/CADDY_DOMAIN=registros.ejemplo.com/' infra/.env.example > ../c3.env
docker compose --env-file ../c3.env -f infra/docker-compose.yml config | grep -c "SUNO_PUBLIC_ORIGIN: https://registros.ejemplo.com"
rm ../c3.env
```

Expected: `OK` en las pruebas, las dos comprobaciones de variables `OK` (47 variables) y `3` (`api`, `worker` y el ancla).

- [ ] **Step 5: Caddy real** (sin commit)

```bash
mkdir -p ../c3-caddy && printf '%s\n' 'from http.server import BaseHTTPRequestHandler, HTTPServer' 'class H(BaseHTTPRequestHandler):' '    def do_GET(self):' '        self.send_response(200); self.send_header("Referrer-Policy", "no-referrer"); self.end_headers(); self.wfile.write(b"ok")' 'HTTPServer(("0.0.0.0", 8000), H).serve_forever()' > ../c3-caddy/api.py
export MSYS_NO_PATHCONV=1; docker network create c3-caddy
docker run -d --rm --name c3-api --network c3-caddy --network-alias api -v "$(cd ../c3-caddy && pwd -W):/t:ro" python:3.12-slim python /t/api.py
docker run -d --rm --name c3-caddy --network c3-caddy -e CADDY_DOMAIN=:80 -v "$(pwd -W)/infra/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0
sleep 4; docker exec c3-caddy wget -qSO- "http://localhost/plataforma/correspondencia/microsoft/retorno/?code=CODIGO&state=ESTADO" 2>&1 | grep -i referrer
docker logs c3-caddy 2>&1 | grep -c "CODIGO\|ESTADO"
docker rm -f c3-caddy c3-api; docker network rm c3-caddy; rm -rf ../c3-caddy
```

Expected: `Referrer-Policy: no-referrer` y `0` (el log dice `code=REDACTED&state=REDACTED`).

- [ ] **Step 6: Commit**

```bash
git add infra
git commit -m "feat(infra): variables de Microsoft y regreso de OAuth sin código en el log de Caddy

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: Verificación completa

**Files:** ninguno (salvo correcciones).

- [ ] **Step 1: Suite completa**

Run: `RUN 2>&1 | tail -5`
Expected: sin fallas. En la verificación del plan: **3254 passed** (+3546 subtests), sin fallas, en 21:27 min; `ruff check`, `mypy` (684 archivos), `bandit` y `makemigrations --check` limpios.

- [ ] **Step 2: Lint, tipos y SAST**

```bash
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "ruff check . && mypy . --config-file pyproject.toml && bandit -q -r suno config -x '*/tests/*,*/migrations/*' && python manage.py makemigrations --check --dry-run"
```

Expected: limpio (`ruff format --check .` solo marca `healthcheck.py`, como en la línea base).

Semgrep con los packs de CI (`.github/workflows/security.yml`), en Docker:

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/r:ro" -w /r python:3.12 sh -c "python -m venv /v && /v/bin/pip install -q --require-hashes -r server/requirements-sast.lock && /v/bin/semgrep scan --metrics=off --error --config=p/owasp-top-ten --config=p/python --config=p/django --config=p/security-audit --config=p/secrets --config=p/dockerfile --config=p/github-actions --exclude='*/tests/*' --exclude='*/migrations/*' server infra"
```

Expected: `0 findings`. (Al escribir el plan, semgrep marcó un `logger.warning` cuyo texto decía "tokens" — `python-logger-credential-disclosure`; el texto ya es otro. El `HTTPSConnection` lleva `# nosemgrep` con la razón en la línea de arriba.)

- [ ] **Step 3: gitleaks sobre lo que agrega la rama**

Sin git dentro del contenedor (convención del repo): se copian fuera del repo los archivos que cambia la rama y se revisan en modo `dir`. El historial completo lo revisa la CI. (En modo `dir` no valen las huellas de `.gitleaksignore`, que citan commits: por eso solo los archivos de la rama.)

```bash
rm -rf ../c3-gl && mkdir ../c3-gl && git diff --name-only --diff-filter=d master...HEAD | xargs -I{} cp --parents {} ../c3-gl/
MSYS_NO_PATHCONV=1 docker run --rm -v "$(cd ../c3-gl && pwd -W):/g:ro" zricethezav/gitleaks:v8.30.1 dir /g --redact --no-banner --exit-code 1
rm -rf ../c3-gl
```

Expected: `no leaks found`. Si algo aparece en una prueba, cambiar el valor (⚑D26), no agregarlo a `.gitleaksignore`.

- [ ] **Step 4: La migración hacia atrás con datos**

`suno/core/tests/test_mail_microsoft_migration.py` ya corre la reversa con filas de Microsoft (Step 1). A mano, sobre la base de pruebas:

```bash
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py migrate core 0036 -v 1 && python manage.py migrate -v 1"
```

Expected: sin errores.

- [ ] **Step 5: Nada secreto en logs, auditoría ni páginas**

Ya lo comprueban `TokenTests.test_nothing_secret_in_the_logs`, `RejectedTests.test_nothing_secret_in_audit_or_logs`, `MicrosoftPagesTests.test_nothing_secret_in_the_pages` y `test_the_admin_never_shows_the_secret` de C2. Revisar además que ningún `logger` de `ms_*.py` y `graph_reader.py` reciba una dirección de Graph ni un cuerpo:

```bash
grep -n "logger\.\(warning\|error\|exception\|info\)" server/suno/correspondence/ms_*.py server/suno/correspondence/graph_reader.py
```

Expected: solo estados, códigos de Microsoft saneados (`_CODE`), ids de cuenta y de conexión.

- [ ] **Step 6: Commit** solo si hubo correcciones (`fix(correspondencia): …`).

---

### Task 14: Revisión visual a 1440 y 390 px, y prueba con cuentas reales

**Files:** ninguno (salvo correcciones de plantilla).

- [ ] **Step 1: Levantar la app con datos** (como en C2)

```bash
KEY=$(SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'" | tail -1)
SUNO_TEST_DB=suno-c3p-db SUNO_TEST_NET=suno-c3p-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); user = AppUser.objects.create_user(username='admin-demo', email='admin-demo@example.com', password='Revision-visual-2026', org=org); Membership.objects.create(org=org, user=user, role=Role.ADMIN)\" && python manage.py seed_correspondence_demo --org-name 'SUNO Demo' --correo"
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-c3p-web --network suno-c3p-net -p 8000:8000 -v "$(cd server && pwd -W):/app" -v suno-c3p-db-venv:/venv -w /app -e POSTGRES_HOST=suno-c3p-db -e POSTGRES_PASSWORD=test -e STORAGE_BACKEND=localfs -e STORAGE_LOCAL_ROOT=/tmp/suno-blobs -e SUNO_MAIL_SECRET_KEYS="$KEY" -e SUNO_MS_CLIENT_ID=11111111-2222-3333-4444-555555555555 -e SUNO_MS_CLIENT_SECRET=prueba -e SUNO_PUBLIC_ORIGIN=http://localhost:8000 -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo`. Crear una cuenta de Microsoft propia y una compartida. Para los estados, en `RUN --cmd "python manage.py shell -c …"` poner una en `paused` sin token, otra con `last_error` = "La conexión con Microsoft no está disponible." y crear un `MailOAuthFlow` por cada `result` (o abrir `/plataforma/correspondencia/microsoft/resultado/` para "venció"). Repetir el `docker run` sin `SUNO_MS_CLIENT_ID` para "no configurado".

- [ ] **Step 2: Revisar a 1440 y 390 px** (Playwright o DevTools)

- `cuentas/`: "Sin conectar" con el botón **Conectar con Microsoft**; "Volver a conectar" en pausa; "buzón compartido · Conectada por …"; el aviso de "no configurado" y el de "no disponible"; nada se sale del ancho (la tabla se desplaza en `pj-scroll`).
- `cuentas/nueva/` con Microsoft: sin servidor, usuario, contraseña ni carpeta de enviados; la casilla "Es un buzón compartido" alineada (`co-check`); el botón "Usar este proveedor".
- `cuentas/<id>/` de Microsoft: el botón de conectar arriba; "Probar conexión" solo si está conectada.
- `microsoft/resultado/<id>/`: cada resultado; el enlace del administrador en el `textarea` cabe a 390 px.
- `microsoft/aprobacion/` (sin sesión): se ve con los estilos de la plataforma.

Expected: nada se sale del ancho a 390 px salvo las tablas, que se desplazan; foco visible; ningún CSS nuevo (si hiciera falta, en `projects.css` con prefijo `co-` y subir su `?v=` en `suno/projects/base.html`).

- [ ] **Step 3: Con una app real** (cuando el usuario la registre; ver "Requiere al usuario")

Con la app de prueba de la guía en un entorno con dominio: conectar una cuenta de empresa, una personal y un buzón compartido; comprobar que entra un correo nuevo en Recibidos y uno enviado con su hilo; y anotar en `plans/suno-progreso.md` qué pasó con ⚑D7 (`delta` en el buzón compartido), ⚑D10 y ⚑D11 (`internetMessageHeaders` en Enviados).

- [ ] **Step 4: Commit** solo si hubo correcciones (`fix(correspondencia): …`).

---

### Task 15: Documentación

**Files:**
- Create: `docs/adr/0046-conector-microsoft-graph.md`, `docs/operacion/microsoft-entra.md`, `plans/2026-12-15-correspondencia-c3-issues.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/{README,componentes,contenedores,contexto,flujos,modelo-datos-correspondencia,stack}.md`, `docs/operacion/{README,incidentes}.md`, `docs/seguridad/{inventario-activos,retencion,tratamiento-datos-personales}.md`, `docs/bugs/historial.md`, `plans/suno-progreso.md`, `plans/2026-12-15-correspondencia-c3-microsoft-design.md`

- [ ] **Step 1: ADR-0046**

Crear `docs/adr/0046-conector-microsoft-graph.md`:

```markdown
# ADR-0046: Microsoft 365 y Outlook por Graph, con permisos delegados y dos lectores en un flujo

- **Estado:** Aceptada (amplía [ADR-0045](0045-ingesta-de-correo-por-imap.md))
- **Fecha:** 2026-12-15

## Contexto

Microsoft eliminó la autenticación con contraseña en IMAP, así que las cuentas de Microsoft 365 y de Outlook personal no se pueden vincular con C2. La pieza C3 agrega un segundo lector. Lo que pasa después de leer un correo (deduplicación, hilo, reglas, bandeja, radicación y auditoría) es lo de C2.

Spec: `plans/2026-12-15-correspondencia-c3-microsoft-design.md`. Plan: `plans/2026-12-15-correspondencia-c3-microsoft-plan.md` (decisiones ⚑D1–⚑D27, con las fuentes de Microsoft).

## Decisión

**1. Permisos delegados, solo de lectura.** Quien conecta la cuenta inicia sesión en Microsoft y aprueba `Mail.Read`. `Mail.Read.Shared` se pide únicamente si la cuenta es un buzón compartido. No hay permisos de aplicación (darían todos los buzones de la empresa), de escritura ni de envío.

**2. Una sola app de SUNO, multitenant,** para empresas y cuentas personales. La credencial de la app y la llave de cifrado son del servidor, no de cada organización.

**3. Código de autorización con PKCE, `state` y `nonce`.** `MailOAuthFlow` dura 10 minutos, sirve una vez y solo vale para el usuario y la sesión que lo crearon. El `id_token` se valida con la firma, el destinatario, el `nonce`, el emisor exacto de su organización y el emisor de la llave. La identidad guardada es `tid` + `oid`; el correo solo se usa para avisar de que se eligió otra cuenta.

**4. Dos lectores, un flujo.** `mail_reader.Reader` es la interfaz. `imap_reader` es el código de C2 y `graph_reader` el de Microsoft. `mail_sync` conserva arriendo, límites, clasificación, cuarentena, espera y pausa.

**5. Lectura en dos fases.** Lo anterior se lee por fecha, del más viejo al más nuevo, y lo nuevo con `messages/delta`. Empezar con `delta` perdería correos: con `$filter` entrega como mucho 5000. Si Microsoft rechaza la marca de `delta`, se vuelve a leer por fecha desde un día antes de la última ronda completa.

**6. Sondeo cada 5 minutos, sin webhooks.** Las notificaciones no existen con permisos delegados en buzones compartidos, exigen un punto público más y hay que renovarlas.

**7. Una falla se trata según de quién es.** Permiso retirado o buzón sin acceso: pausa inmediata. Límite de ritmo: se espera lo que diga Microsoft. Credencial de la app inválida: es de SUNO, no pausa ninguna cuenta.

**8. Sin dependencias nuevas.** `http.client` con destinos fijos, sin redirecciones, con tope de bytes y plazo absoluto; `PyJWT` y `cryptography` ya eran dependencias.

## Consecuencias

- El servidor sale por 443 a `login.microsoftonline.com` (desde `api` y `worker`) y a `graph.microsoft.com`.
- En casi todas las empresas un administrador aprueba la app una vez. La app no tiene editor verificado: la pantalla de Microsoft lo dice.
- El secreto de la app vence. Hay que renovarlo antes (`docs/operacion/microsoft-entra.md`).
- Revertir la migración 0037 deja las cuentas de Microsoft desactivadas y sin token, y conserva sus correos.
- Limitaciones conocidas: `plans/2026-12-15-correspondencia-c3-issues.md`.

## Alternativas descartadas

- **Permisos de aplicación con RBAC de Exchange:** más privilegio del necesario y una configuración de PowerShell en cada empresa.
- **IMAP con OAuth (XOAUTH2):** reutiliza el lector de C2, pero pide `IMAP.AccessAsUser.All`, que permite escribir y borrar.
- **`msal`:** agrega `requests` y cuatro paquetes más, y no valida la firma del `id_token`.
- **Certificado en lugar de secreto:** es lo que recomienda Microsoft en producción. Queda para después: hoy el certificado viviría en el mismo servidor que el secreto y también habría que renovarlo.

## Referencias

- Microsoft: [message: delta](https://learn.microsoft.com/en-us/graph/api/message-delta), [cambios en los correos de una carpeta](https://learn.microsoft.com/en-us/graph/delta-query-messages), [código de autorización](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow), [validar tokens](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens), [consentimiento del administrador](https://learn.microsoft.com/en-us/entra/identity-platform/v2-admin-consent).
- RFC 7636 (PKCE), RFC 9700 (buenas prácticas de seguridad de OAuth 2.0), RFC 9110 (`Retry-After`).
- [ADR-0035](0035-orden-de-bloqueos.md) (bloqueos), [ADR-0045](0045-ingesta-de-correo-por-imap.md) (C2).
```

Cambios en `docs/adr/README.md` (`git apply`):

```diff
--- a/docs/adr/README.md
+++ b/docs/adr/README.md
@@ -50,3 +50,4 @@
 | [0043](0043-flujo-de-caja-proyectado.md) | Flujo de caja proyectado por obra (pagos esperados) | Aceptada |
 | [0044](0044-registro-de-correspondencia.md) | Registro de correspondencia por obra, radicado y estado derivado | Aceptada |
 | [0045](0045-ingesta-de-correo-por-imap.md) | Ingesta de correo por IMAP, credenciales cifradas y clasificación en orden fijo | Aceptada |
+| [0046](0046-conector-microsoft-graph.md) | Microsoft 365 y Outlook por Graph, con permisos delegados y dos lectores en un flujo | Aceptada |
```

- [ ] **Step 2: Guía para registrar la app en Microsoft Entra** (escrita para quien nunca lo ha hecho)

Crear `docs/operacion/microsoft-entra.md`:

````markdown
# Microsoft 365 y Outlook: registrar la app y operarla

Para que SUNO lea correo de Microsoft hay que registrar **una vez** una aplicación en Microsoft Entra y poner dos datos en el servidor. La misma app sirve a todas las organizaciones de SUNO. No necesitas haberlo hecho antes; toma unos 20 minutos.

Los nombres de los menús son los de Microsoft en diciembre de 2026, en inglés. Si tu portal está en español, el orden es el mismo.

## Palabras que vas a ver

| Palabra | Qué es |
|---|---|
| **Microsoft Entra** | El servicio de Microsoft que administra cuentas y aplicaciones. Su página es <https://entra.microsoft.com>. |
| **Tenant** (directorio) | El espacio de una empresa en Microsoft. La app vive en uno: el tuyo. |
| **App registration** | La ficha de SUNO en Microsoft. |
| **Client ID** | El identificador público de esa ficha. No es secreto. |
| **Client secret** | La contraseña de la app. Solo la conocen Microsoft y el servidor de SUNO. |
| **Redirect URI** | La dirección a la que Microsoft devuelve a la persona. Tiene que coincidir letra por letra. |

## Antes de empezar

- **Una cuenta con un tenant.** Sirve la de administrador del Microsoft 365 de tu empresa. Si solo tienes una cuenta personal, crea primero una cuenta gratuita de Azure en <https://azure.microsoft.com/free>: al hacerlo, Microsoft te crea un tenant. Pide una tarjeta para comprobar quién eres.
- **El dominio público de SUNO,** por ejemplo `registros.tuempresa.com`. Es el `CADDY_DOMAIN` de `infra/.env`.
- **La llave del correo** (`SUNO_MAIL_SECRET_KEYS` o su archivo) ya configurada, como para C2.
- **Entrar al servidor** por SSH.

Elige bien el tenant: una app no se puede mover después a otro.

## 1. Registrar la app

1. Entra a <https://entra.microsoft.com>.
2. En el menú de la izquierda abre **Entra ID → App registrations** y pulsa **New registration**.
3. **Name:** `SUNO`. Es el nombre que verán las personas al conectar su correo.
4. **Supported account types:** elige **Any Entra ID Tenant + Personal Microsoft accounts**. Con otra opción, las cuentas de otras empresas o las de Outlook.com no podrán conectarse.
5. **Redirect URI:** en la lista elige **Web** y escribe, con tu dominio:

   ```text
   https://registros.tuempresa.com/plataforma/correspondencia/microsoft/retorno/
   ```

   La barra del final cuenta.
6. Pulsa **Register**.
7. En la página **Overview**, copia **Application (client) ID**. Tiene la forma de ocho, cuatro, cuatro, cuatro y doce caracteres separados por guiones.

## 2. Agregar la segunda dirección

1. En el menú de la app abre **Authentication**.
2. En la plataforma **Web**, agrega otra dirección:

   ```text
   https://registros.tuempresa.com/plataforma/correspondencia/microsoft/aprobacion/
   ```

   Ahí llega el administrador de una empresa después de aprobar SUNO.
3. Deja **sin marcar** las casillas de *Implicit grant and hybrid flows*.
4. Guarda.

## 3. Declarar los permisos

1. Abre **API permissions → Add a permission → Microsoft Graph → Delegated permissions**.
2. Marca `openid`, `profile`, `email`, `offline_access`, `User.Read`, `Mail.Read` y `Mail.Read.Shared`.
3. Pulsa **Add permissions**.

Elige siempre **Delegated**, nunca **Application**. SUNO no usa ningún permiso para escribir o enviar. `Mail.Read.Shared` solo se le pide a quien conecta un buzón compartido.

## 4. Crear el secreto

1. Abre **Certificates & secrets → Client secrets → New client secret**.
2. **Description:** `SUNO producción` y la fecha.
3. **Expires:** 365 días o menos. Microsoft no deja pasar de 24 meses y recomienda menos de 12.
4. Pulsa **Add**.
5. Copia ahora la columna **Value**. Microsoft **no la vuelve a mostrar**. No copies *Secret ID*: es otra cosa y no sirve.
6. Anota en tu calendario un aviso **30 días antes** del vencimiento.

No mandes el secreto por chat ni por correo. Guárdalo en el gestor de secretos.

## 5. Ponerlo en el servidor

En `infra/.env` del servidor, como en el resto de secretos (permisos 600):

```bash
SUNO_MS_CLIENT_ID=<Application (client) ID>
SUNO_MS_CLIENT_SECRET=<Value del secreto>
```

`SUNO_PUBLIC_ORIGIN` se deja vacía: SUNO usa `https://` y tu `CADDY_DOMAIN`. Escríbela solo si publicas SUNO con otro nombre.

Aplica el cambio y comprueba la salida hacia Microsoft desde los dos servicios (la API conecta la cuenta; el worker lee el correo):

```bash
cd /opt/suno/infra
docker compose up -d api worker
for s in api worker; do
  docker compose exec $s python -c "import socket; [socket.create_connection((h, 443), 10).close() for h in ('login.microsoftonline.com', 'graph.microsoft.com')]; print('443 ok')"
done
```

Debe decir `443 ok` dos veces. Después, en SUNO, **Correspondencia → Cuentas de correo → Vincular una cuenta** ya no muestra "(no configurado)" junto a Microsoft.

## 6. Probar

1. Vincula una cuenta con el proveedor **Microsoft 365 / Outlook** y guárdala.
2. Pulsa **Conectar con Microsoft**, inicia sesión con esa misma cuenta y acepta.
3. SUNO debe decir **Cuenta conectada**. Pulsa **Sincronizar ahora** y revisa que entren correos.
4. Si puedes, prueba también una cuenta personal y un buzón compartido.

## Lo que verán las empresas

- **"Need admin approval" / "Se necesita la aprobación del administrador".** Es normal. Microsoft no deja que un empleado apruebe por su cuenta la lectura de correo. SUNO muestra un enlace para el administrador de Microsoft 365: lo aprueba una vez y ya sirve para toda la empresa. Después, la persona conecta la cuenta otra vez.
- **"Unverified" / "Sin verificar".** También es normal. La verificación del editor exige una cuenta verificada del programa de socios de Microsoft. Sin ella la app funciona, pero el administrador ve el aviso.

## Buzones compartidos

- Los conecta una persona con **acceso completo** (*Full Access*) al buzón. El administrador lo da en el centro de administración de Exchange.
- Escribe la dirección principal del buzón. Si falla con el correo visible, prueba con su nombre de usuario en Microsoft 365, que a veces termina en `.onmicrosoft.com`.
- Lo que alguien envía "desde" el buzón compartido se guarda normalmente en los enviados **de esa persona**, no del buzón. Para que SUNO lo lea, el administrador activa la copia en el buzón compartido: `Set-Mailbox <buzón> -MessageCopyForSentAsEnabled $true -MessageCopyForSendOnBehalfEnabled $true`.
- Si la persona que lo conectó se va o pierde el acceso, la cuenta queda en pausa. Otra persona con acceso pulsa **Volver a conectar**. La lectura sigue donde iba.

## Renovar el secreto

Hazlo antes de que venza. Las cuentas no se tocan ni hay que volver a conectarlas.

1. Crea un secreto nuevo (paso 4). El anterior sigue sirviendo.
2. Cambia `SUNO_MS_CLIENT_SECRET` en `infra/.env` y ejecuta `docker compose up -d api worker`.
3. En SUNO, pulsa **Probar conexión** en una cuenta de Microsoft.
4. Borra el secreto viejo en Microsoft.

**Si ya venció,** la lista de cuentas dice "La conexión con Microsoft no está disponible" y el log del worker lleva `Microsoft rechazó la credencial de la app de SUNO`. Ninguna cuenta se pausa. Sigue los mismos pasos: en 15 minutos como mucho vuelven a leerse solas.

**Si el secreto se filtró,** bórralo en Microsoft **primero** y crea otro. Con el secreto solo no se puede leer correo: hacen falta también los tokens de las cuentas, que están cifrados con `SUNO_MAIL_SECRET_KEYS`.

## Qué hacer con cada estado

| Lo que se ve | Qué significa | Qué hacer |
|---|---|---|
| **Sin conectar** | Nadie ha autorizado la cuenta. | **Conectar con Microsoft**. |
| "Microsoft retiró el permiso" y en pausa | Alguien retiró el permiso, un administrador cerró las sesiones o restableció la contraseña, o pasaron 90 días sin leer la cuenta. | **Volver a conectar**. No se pierde correo. |
| "La persona que conectó la cuenta ya no tiene acceso a este buzón" | Le quitaron el acceso al buzón compartido. | Devolvérselo y **Reanudar**, o que otra persona lo conecte. |
| "Microsoft pidió esperar" | Se pasó el límite de peticiones. | Nada: SUNO espera lo que pidió Microsoft. |
| "La conexión con Microsoft no está disponible" | Venció o cambió el secreto de la app. | Renovar el secreto. |
| "Iniciaste sesión con otra cuenta" | La cuenta de Microsoft no es la escrita. | Conectar con la correcta, o marcar "Es un buzón compartido". |
| "La conexión venció" | Pasaron 10 minutos o se abrió en otra sesión. | Empezar otra vez desde la lista. |
| Error de Microsoft `AADSTS50011` | La dirección de regreso no coincide con la registrada. | Revisar los pasos 1 y 2, letra por letra. |

## Retirar el permiso

Desactivar la cuenta en SUNO borra el token guardado. El permiso en Microsoft se retira aparte:

- **Cuenta de empresa:** <https://myapps.microsoft.com>, o el administrador en **Entra ID → Enterprise apps → SUNO**.
- **Cuenta personal:** <https://account.live.com/consent/Manage>.

## Fuentes

Documentación de Microsoft, consultada el 2026-12-15: [registrar una app](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app), [direcciones de regreso](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url), [credenciales](https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials), [políticas de consentimiento](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies), [verificación del editor](https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview) y [buzones compartidos en Graph](https://learn.microsoft.com/en-us/graph/outlook-share-messages-folders).
````

Cambios en `docs/operacion/README.md` (`git apply`):

```diff
--- a/docs/operacion/README.md
+++ b/docs/operacion/README.md
@@ -7,6 +7,7 @@
 | [`despliegue.md`](despliegue.md) | Primer despliegue, actualizar a una release, comprobaciones y **rollback** |
 | [`incidentes.md`](incidentes.md) | Suena una alerta (una sección por alerta) o hay un incidente de seguridad |
 | [`restauracion.md`](restauracion.md) | Hay que restaurar la BD desde un backup; registro de simulacros |
+| [`microsoft-entra.md`](microsoft-entra.md) | Registrar la app de SUNO en Microsoft para leer correo de Microsoft 365 y Outlook, renovar su secreto y qué hacer con cada estado |
 | [`mapas-base.md`](mapas-base.md) | Importar o retirar un mapa base offline (MBTiles) para una organización |
 
 Referencias:
```

Cambios en `docs/operacion/incidentes.md` (`git apply`):

````diff
--- a/docs/operacion/incidentes.md
+++ b/docs/operacion/incidentes.md
@@ -71,7 +71,8 @@
 1. **Rotar** el secreto (inventario en [`docs/seguridad/inventario-activos.md`](../seguridad/inventario-activos.md) §3) y `docker compose up -d`.
    - `DJANGO_SECRET_KEY` invalida las sesiones del Admin y la correlación de las IP de auditoría.
    - La llave JWT invalida todos los access tokens: los teléfonos se re-autentican con su refresh. **Comprometida, no se deja como `JWT_PREVIOUS_KEY`**: eso aceptaría durante 15 minutos los tokens que firme el atacante. Se cambia y punto.
-   - `SUNO_MAIL_SECRET_KEYS` (contraseñas de correo): pon una llave nueva **sola**, recrea `api` y `worker`, y pide a cada gestor que escriba de nuevo la contraseña de sus cuentas (o cámbiala en el proveedor de correo, que es lo correcto si la llave se filtró junto con la BD). Las cuentas quedan en error hasta entonces.
+   - `SUNO_MAIL_SECRET_KEYS` (contraseñas de correo): pon una llave nueva **sola**, recrea `api` y `worker`, y pide a cada gestor que escriba de nuevo la contraseña de sus cuentas (o cámbiala en el proveedor de correo, que es lo correcto si la llave se filtró junto con la BD). Las cuentas quedan en error hasta entonces. Las de Microsoft se vuelven a conectar.
+   - `SUNO_MS_CLIENT_SECRET` (app de Microsoft): bórralo en Microsoft Entra **antes** de crear el nuevo ([`microsoft-entra.md`](microsoft-entra.md), "Renovar el secreto"). Las cuentas no se tocan.
 2. Credenciales de R2 o GitHub: revócalas en el proveedor **antes** de crear las nuevas.
 3. Llave privada de backups: genera un par nuevo, cambia `BACKUP_AGE_RECIPIENT` y decide si re-cifrar o borrar los backups existentes.
 4. Revisa `AuditEvent` y los logs para acotar qué se hizo con el secreto.
@@ -93,7 +94,7 @@
 
 ## Rotar las llaves del correo (planificado)
 
-Las contraseñas de las cuentas de correo (correspondencia C2) se cifran con `SUNO_MAIL_SECRET_KEYS`: lista separada por comas, **la primera cifra y todas descifran** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)).
+Las contraseñas de las cuentas de correo (correspondencia C2) y los tokens de las de Microsoft (C3) se cifran con `SUNO_MAIL_SECRET_KEYS`: lista separada por comas, **la primera cifra y todas descifran** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)).
 
 1. Genera la llave nueva:
    ```bash
@@ -114,8 +115,12 @@
 
 Nada se pierde mientras está en pausa: al reanudar, se lee desde el último UID leído.
 
+Las cuentas de **Microsoft** no tienen contraseña: se pausan en cuanto Microsoft retira el permiso y se arreglan con **"Volver a conectar"**. Estados y soluciones en [`microsoft-entra.md`](microsoft-entra.md).
+
 ## Comprobar la salida IMAP
 
+La de Microsoft (443, desde `api` y `worker`) está en [`microsoft-entra.md`](microsoft-entra.md), paso 5.
+
 ```bash
 docker compose exec worker python -c "import socket; socket.create_connection(('imap.gmail.com', 993), 10).close(); print('993 ok')"
 docker compose exec worker python -c "import socket; socket.create_connection(('imap.hostinger.com', 993), 10).close(); print('993 ok')"
````

- [ ] **Step 3: Arquitectura** (C4: contexto, contenedores, componentes; flujos; datos; stack)

Cambios en `docs/arquitectura/contexto.md` (`git apply`):

````diff
--- a/docs/arquitectura/contexto.md
+++ b/docs/arquitectura/contexto.md
@@ -20,6 +20,7 @@
     smtp["Servidor SMTP<br/>(avisos de Alertmanager)"]
     msp["MS Project / Excel<br/>(archivos que se importan y exportan)"]
     maps["Google Maps<br/>(navegación externa)"]
+    ms["Microsoft 365 / Outlook<br/>(Entra ID y Graph)"]
 
     agente --> app
     operador --> app
@@ -34,6 +35,8 @@
     srv -- "alertas por correo" --> smtp
     oficina -- "sube XML MSPDI y .xlsx; descarga .xlsx y PDF" --> srv
     app -- "solo lat/lon del destino" --> maps
+    oficina -- "inicia sesión y aprueba leer el correo" --> ms
+    srv -- "OAuth y lectura de correo (HTTPS)" --> ms
 ```
 
 ## Personas
@@ -54,6 +57,7 @@
 | GitHub | CI, imágenes en GHCR con procedencia, despliegue por SSH, `uptime.yml` que abre y cierra issues `incidente`. | |
 | SMTP | Alertmanager envía las alertas por correo. | La app Django no envía correo hoy. |
 | MS Project, Excel | Archivos: cronograma MSPDI (XML), presupuestos, matriz, costos y catálogo de materiales (`.xlsx`). Exportaciones `.xlsx`, PDF, GeoJSON y GeoPackage. | No hay integración en línea: solo archivos. |
+| Microsoft Entra ID y Graph | El gestor autoriza una cuenta de correo y SUNO la lee (correspondencia C3). | Solo lectura, con permisos delegados ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). |
 | Google Maps | La app abre la ruta al punto de una asignación. | Solo se envía la latitud y longitud del destino ([`c4-navegacion.md` del cliente](https://github.com/PMAPP-Org/SUNO_client/blob/master/docs/c4-navegacion.md)). |
 
 La seguridad de cada frontera (TLS, tokens, aislamiento entre organizaciones) está en [`../seguridad/`](../seguridad/README.md) y en los ADR 0008, 0009, 0011 y 0013.
````

Cambios en `docs/arquitectura/contenedores.md` (`git apply`):

```diff
--- a/docs/arquitectura/contenedores.md
+++ b/docs/arquitectura/contenedores.md
@@ -56,7 +56,7 @@
 |---|---|---|---|
 | `caddy` | Caddy 2 (alpine, por digest) | Borde: TLS automático, HTTP/3, HSTS, cabeceras de seguridad, sobrescribe `X-Forwarded-*` (RD-15). `/admin` responde 404 fuera de `CADDY_ADMIN_ALLOWED_IPS`. | `infra/Caddyfile`. |
 | `api` | Imagen `server/Dockerfile` (Python 3.12, usuario no root, código de solo lectura) | API v1 (Ninja), plataforma web, Django Admin con MFA, estáticos con whitenoise. `entrypoint.sh` espera la BD, migra y recolecta estáticos. | `gunicorn config.asgi:application` con 3 workers `uvicorn_worker.UvicornWorker`. |
-| `worker` | Misma imagen | Bucle de la cola (`suno/jobs`): toma jobs con `SKIP LOCKED`, lease y heartbeat, reaper; periódicos `queue.reap`, `sync.purge_tombstones`, `attachments.gc_unconfirmed_uploads`, `security.purge_logs`, `correspondence.sync_mail`. | Sin Celery ni Redis (ADR-0006). Abre conexiones salientes IMAP (993/143) a los servidores de correo de las cuentas vinculadas (C2). |
+| `worker` | Misma imagen | Bucle de la cola (`suno/jobs`): toma jobs con `SKIP LOCKED`, lease y heartbeat, reaper; periódicos `queue.reap`, `sync.purge_tombstones`, `attachments.gc_unconfirmed_uploads`, `security.purge_logs`, `correspondence.sync_mail`. | Sin Celery ni Redis (ADR-0006). Abre conexiones salientes IMAP (993/143) a los servidores de correo de las cuentas vinculadas (C2) y HTTPS a Microsoft (C3). |
 | `db` | PostgreSQL 16 (sin PostGIS, ADR-0005) | Datos de negocio, cola `job`, `sync_op_log`, `audit_event`, buckets de rate limit. | Volumen `pgdata`. Sin puerto público. |
 | `backup` | `postgres:16` + `age` + `rclone` | `pg_dump` periódico cifrado con llave pública, retención, copia de blobs, métrica para Prometheus. | `infra/backup/`; simulacro de restauración en CI (`backup.yml`). |
 | Monitoreo | Prometheus, Alertmanager, Grafana, node-, postgres- y blackbox-exporter | Alertas probadas (`promtool test rules`); interfaces solo en `127.0.0.1` (túnel SSH). Raspa además `api:8000/metrics` (latencia de `/v1/sync/push`, ADR-0041) por la red interna. | ADR-0014, ADR-0041, `infra/monitoring/`. |
@@ -75,4 +75,4 @@
 
 Solo `caddy` publica puertos (80, 443 TCP/UDP). Postgres, la API y el monitoreo no se exponen. El monitoreo escucha en `127.0.0.1` del host.
 
-**Salida a Internet.** `api` y `worker` están en la red por defecto de Compose (no `internal`) y el firewall del VPS deja salir todo (`ufw default allow outgoing`, `infra/provision/provision.sh`). Desde C2 el `worker` (lectura de correo) y la `api` ("Probar conexión") abren conexiones a los servidores IMAP de las cuentas vinculadas, por 993 (TLS) o 143 (STARTTLS), **solo a direcciones públicas** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)). Si el proveedor del VPS filtrara esos puertos, las cuentas quedarían en error de red; se comprueba con el comando de `docs/operacion/incidentes.md`, "Comprobar la salida IMAP".
+**Salida a Internet.** `api` y `worker` están en la red por defecto de Compose (no `internal`) y el firewall del VPS deja salir todo (`ufw default allow outgoing`, `infra/provision/provision.sh`). Desde C2 el `worker` (lectura de correo) y la `api` ("Probar conexión") abren conexiones a los servidores IMAP de las cuentas vinculadas, por 993 (TLS) o 143 (STARTTLS), **solo a direcciones públicas** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)). Si el proveedor del VPS filtrara esos puertos, las cuentas quedarían en error de red; se comprueba con el comando de `docs/operacion/incidentes.md`, "Comprobar la salida IMAP". Desde C3 los dos salen también por 443, y solo a dos servidores fijos: `login.microsoftonline.com` (tokens) y `graph.microsoft.com` (correo). La `api` cambia el código de autorización y comprueba el buzón al conectar una cuenta; el `worker` renueva el token y lee ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). No hay entradas nuevas: Microsoft devuelve a la persona por el navegador.
```

Cambios en `docs/arquitectura/componentes.md` (`git apply`):

```diff
--- a/docs/arquitectura/componentes.md
+++ b/docs/arquitectura/componentes.md
@@ -55,7 +55,7 @@
         cashflow["cashflow<br/>pieza 7b (flujo de caja)"]
     end
     subgraph corresp["Módulo de correspondencia"]
-        correspondence["correspondence<br/>piezas C1 (registro y directorio) y C2 (ingesta IMAP)"]
+        correspondence["correspondence<br/>piezas C1 (registro y directorio), C2 (ingesta IMAP) y C3 (Microsoft Graph)"]
     end
 
     ninja --> authn & sync & attachments & privacy & geo & equip & projects & jobs & serverinfo
@@ -126,6 +126,7 @@
 |---|---|---|---|
 | C1 — Registro y directorio | `correspondence` | Comunicaciones por obra con radicado `PREFIJO-E\|S-AAAA-NNNN` (consecutivo por obra, sentido y año), directorio de entidades y contactos de la organización, tipos con plazos en tres niveles (tipo, obra, entidad) en días hábiles con festivos de Colombia o calendario, control de respuestas en ambos sentidos con estado derivado (Python y SQL), tablero, carga manual o desde `.eml` en dos pasos con soportes inmutables, detalle con historial y Excel. | `2026-12-09-correspondencia-c1-registro-design.md` |
 | C2 — Ingesta de correo por IMAP | `correspondence` (`imap`, `mail_net`, `mail_secrets`, `classify`, `mail_ingest`, `mail_sync`, `mail_accounts`, `mail_rules`, `mail_inbox`, `mail_views`) | Cuentas de la organización (Hostinger, Gmail, Workspace) con contraseña cifrada; lectura periódica de solo lectura de Recibidos y Enviados con cursor por `UIDVALIDITY`/UID, arriendo por cuenta, espera creciente y pausa; clasificación por hilo, radicado reservado, reglas, modo y obra por defecto; radicación automática con el servicio de C1 y el usuario "Ingesta de correo"; bandeja "Por clasificar". Depende además de `jobs` (periódico y job puntual). | `2026-12-12-correspondencia-c2-imap-design.md` |
+| C3 — Microsoft 365 y Outlook | `correspondence` (`mail_reader`, `imap_reader`, `graph_reader`, `ms_config`, `ms_http`, `ms_throttle`, `ms_identity`, `ms_graph`, `ms_connect`, `ms_views`) | Segundo lector de correo, por Microsoft Graph con permisos delegados de solo lectura. Conexión con código de autorización, PKCE, `state` y `nonce` de un solo uso; token de renovación cifrado como las contraseñas de C2; lectura por fecha y luego con `messages/delta`; hilo también por conversación de Outlook; buzones compartidos. `mail_sync` es común a los dos lectores. | `2026-12-15-correspondencia-c3-microsoft-design.md` |
 
 ## Pruebas y guardias de arquitectura
 
```

Cambios en `docs/arquitectura/flujos.md` (`git apply`):

````diff
--- a/docs/arquitectura/flujos.md
+++ b/docs/arquitectura/flujos.md
@@ -262,3 +262,41 @@
 ```
 
 Un correo que no se puede radicar solo (falta el remitente en el directorio, una regla apunta a un tipo inactivo, no hay plazo) queda en "Por clasificar" con el motivo; desde allí se radica con el formulario de C1, que reutiliza los blobs guardados y marca el correo como radicado en la misma transacción.
+
+## Microsoft 365 y Outlook (C3)
+
+Conectar una cuenta y leerla por Microsoft Graph ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). Desde "clasificar" en adelante es el flujo de C2.
+
+```mermaid
+sequenceDiagram
+    autonumber
+    actor G as Gestor (navegador)
+    participant A as api (ms_views + ms_connect)
+    participant PG as PostgreSQL
+    participant L as login.microsoftonline.com
+    participant M as graph.microsoft.com
+    participant W as worker (mail_sync + graph_reader)
+
+    G->>A: POST conectar (CSRF)
+    A->>PG: MailOAuthFlow: huella del state y de la sesión, code_verifier cifrado (10 min)
+    A-->>G: 302 a Microsoft (PKCE, state, nonce, solo lectura)
+    G->>L: inicia sesión y aprueba
+    L-->>G: 302 a /microsoft/retorno/?code&state
+    G->>A: GET retorno (cookie SameSite=Lax)
+    A->>PG: gasta el flujo: mismo usuario, misma sesión, vigente y sin usar
+    A->>L: code + code_verifier + secreto de la app → tokens
+    A->>L: llaves públicas → valida el id_token
+    A->>M: /me y Recibidos: ¿es la cuenta escrita?, ¿se puede leer?
+    A->>PG: cursores → organización → cuenta: token cifrado, cuenta activa, auditoría
+    A-->>G: 302 a la página de resultado, sin el código
+
+    W->>PG: arriendo de la cuenta
+    W->>L: token de renovación → token de acceso (y uno de renovación nuevo)
+    W->>PG: guarda el nuevo antes de leer
+    loop Recibidos y Enviados
+        W->>M: primero por fecha; después messages/delta (solo metadatos)
+        W->>M: $value del correo que entra (≤ 25 MB)
+        W->>PG: un correo, una transacción (C2)
+        W->>PG: avance, al terminar cada página
+    end
+```
````

Cambios en `docs/arquitectura/modelo-datos-correspondencia.md` (`git apply`):

````diff
--- a/docs/arquitectura/modelo-datos-correspondencia.md
+++ b/docs/arquitectura/modelo-datos-correspondencia.md
@@ -190,3 +190,44 @@
 Invariantes de la base de datos: `mail_account` con correo en minúscula, puerto atado al modo y valores conocidos; un cursor por cuenta y carpeta, `last_uid ≥ 0`; `mail_rule` con al menos una condición (correo, dominio, entidad o términos), parte en minúscula y prioridad ≥ 1; `mail_message` con `UNIQUE (account, folder_role, uidvalidity, uid)`, radicado si y solo si tiene comunicación, descarte con fecha, autor y motivo de 5 o más letras (o nada), sin blob ni huella si es demasiado grande, y huella hexadecimal.
 
 Invariantes del servicio: la contraseña solo entra cifrada y no sale; el cursor solo avanza; un correo se radica o se descarta una vez; lo ignorado en modo personal no crea fila.
+
+### Pieza C3: Microsoft 365 y Outlook
+
+Migración `0037_mail_microsoft` ([ADR-0046](../adr/0046-conector-microsoft-graph.md)). Una tabla nueva y columnas en las de C2.
+
+```mermaid
+erDiagram
+    MAIL_ACCOUNT ||--o{ MAIL_OAUTH_FLOW : "conexiones en curso"
+    APP_USER ||--o{ MAIL_OAUTH_FLOW : "la inició"
+
+    MAIL_ACCOUNT {
+        char provider "microsoft: sin servidor, puerto ni usuario"
+        bytes secret "token de renovación cifrado"
+        char status "además, pending: sin conectar"
+        bool is_shared "buzón compartido"
+        char ms_tenant_id "tid de quien autorizó"
+        char ms_user_id "oid de quien autorizó"
+        char ms_username "su correo, para mostrarlo"
+        datetime connected_at
+    }
+    MAIL_FOLDER_CURSOR {
+        datetime read_from "lo recibido antes ya se leyó"
+        text delta_link "por dónde sigue messages/delta"
+    }
+    MAIL_MESSAGE {
+        char external_id "id inmutable de Graph; único por cuenta"
+        char conversation_id "conversación de Outlook"
+    }
+    MAIL_OAUTH_FLOW {
+        char state_hash "SHA-256, único"
+        char session_hash "HMAC de la sesión"
+        bytes code_verifier "cifrado; se borra al usarlo"
+        datetime expires_at "10 minutos"
+        datetime used_at "un solo uso"
+        char result "en qué terminó"
+    }
+```
+
+Invariantes de la base de datos: una cuenta IMAP tiene servidor, puerto y usuario, y una de Microsoft no tiene ninguno; los datos de Microsoft están vacíos en las demás; una cuenta sin conectar no guarda token; un correo tiene UID de IMAP o id de Microsoft, nunca los dos; una conexión usada no conserva el `code_verifier`.
+
+Al revertir la 0037, las cuentas de Microsoft quedan como "Otro servidor IMAP", desactivadas y sin token, y sus correos reciben un UID propio: no se borra nada.
````

Cambios en `docs/arquitectura/stack.md` (`git apply`):

```diff
--- a/docs/arquitectura/stack.md
+++ b/docs/arquitectura/stack.md
@@ -21,7 +21,7 @@
 | Librería | Versión | Para qué | Por qué / dónde se decidió |
 |---|---|---|---|
 | argon2-cffi | 25.1.0 | Hash de contraseñas Argon2id. | [ADR-0008](../adr/0008-autenticacion-jwt-y-refresh-hasheado.md) |
-| PyJWT + cryptography | 2.15.1 / 50.0.2 | Access token JWT EdDSA (Ed25519). | [ADR-0008](../adr/0008-autenticacion-jwt-y-refresh-hasheado.md); comparación de librerías en `suno/authn/tokens.py` |
+| PyJWT + cryptography | 2.15.1 / 50.0.2 | Access token JWT EdDSA (Ed25519). Cifrado de las credenciales de correo (C2) y validación RS256 del `id_token` de Microsoft (C3). | [ADR-0008](../adr/0008-autenticacion-jwt-y-refresh-hasheado.md); comparación de librerías en `suno/authn/tokens.py` |
 | django-axes | 7.1.0 | Bloqueo por intentos de login. | [ADR-0008](../adr/0008-autenticacion-jwt-y-refresh-hasheado.md) |
 | django-otp | 1.7.5 | MFA TOTP y códigos de respaldo en el Admin. | Riesgo R-20, ISO 27001 A.8.5 (`docs/seguridad/`) |
 | boto3 | 1.43.124 | Firma de URLs S3 (sin red) y `HEAD`/`put` contra R2. | [ADR-0007](../adr/0007-adjuntos-s3-por-contenido.md); motivo en `requirements.txt` |
```

Cambios en `docs/arquitectura/README.md` (`git apply`):

```diff
--- a/docs/arquitectura/README.md
+++ b/docs/arquitectura/README.md
@@ -10,7 +10,7 @@
 | [`contenedores.md`](contenedores.md) | C4 nivel 2: servicios Docker, base de datos, almacenamiento, monitoreo, app móvil y web. |
 | [`componentes.md`](componentes.md) | C4 nivel 3: módulos de `server/suno/`, sus responsabilidades y dependencias, incluido el módulo de costos. |
 | [`modelo-datos-costos.md`](modelo-datos-costos.md) | Modelo de datos del módulo de costos, a alto nivel. |
-| [`modelo-datos-correspondencia.md`](modelo-datos-correspondencia.md) | Modelo de datos del módulo de correspondencia (pieza C1). |
+| [`modelo-datos-correspondencia.md`](modelo-datos-correspondencia.md) | Modelo de datos del módulo de correspondencia (piezas C1, C2 y C3). |
 | [`flujos.md`](flujos.md) | Sincronización y flujo de datos entre la app y el servidor. |
 | [`stack.md`](stack.md) | Lenguajes, frameworks y librerías clave, con versión y motivo. |
 
```

- [ ] **Step 4: Seguridad** (salida a Microsoft, inventario de secretos y retención)

Cambios en `docs/seguridad/inventario-activos.md` (`git apply`):

```diff
--- a/docs/seguridad/inventario-activos.md
+++ b/docs/seguridad/inventario-activos.md
@@ -40,7 +40,8 @@
 | Llave de subida Android (`.jks`) | Firmar las releases de la app | Gestor de secretos + environment `release` de GitHub | git (`.gitignore`), equipos personales | No rotable fácilmente: custodia estricta (R-19) |
 | Contraseña de Grafana | Panel de monitoreo | `.env` del servidor | git | Anual |
 | Token de GitHub de despliegue / `RELEASE_PLEASE_TOKEN` | Automatización | Environment `release` | Repositorio, código | Caducidad ≤ 1 año (token *fine-grained*) |
-| `SUNO_MAIL_SECRET_KEYS` (llaves Fernet) | Cifrar las contraseñas de las cuentas de correo (C2) | Archivo de secreto (`SUNO_MAIL_SECRET_KEYS_FILE`) o `.env` del servidor (600); copia en el gestor de secretos | git, logs, CI | Anual o ante sospecha (`rotate_mail_secrets`, `docs/operacion/incidentes.md`) |
+| `SUNO_MAIL_SECRET_KEYS` (llaves Fernet) | Cifrar las contraseñas de las cuentas de correo (C2) y los tokens de renovación de Microsoft (C3) | Archivo de secreto (`SUNO_MAIL_SECRET_KEYS_FILE`) o `.env` del servidor (600); copia en el gestor de secretos | git, logs, CI | Anual o ante sospecha (`rotate_mail_secrets`, `docs/operacion/incidentes.md`) |
+| `SUNO_MS_CLIENT_SECRET` (app de SUNO en Microsoft Entra) | Pedir los tokens de las cuentas de Microsoft (C3) | Archivo de secreto (`SUNO_MS_CLIENT_SECRET_FILE`) o `.env` del servidor (600); copia en el gestor de secretos | git, logs, CI, chat y correo | Antes de vencer (365 días o menos) o ante sospecha (`docs/operacion/microsoft-entra.md`) |
 
 ## 4. Proveedores (A.5.19–A.5.23)
 
@@ -49,6 +50,7 @@
 | GitHub (Microsoft) | Código, CI, GHCR, releases | Código; secretos de release | Compromiso de cuenta, cadena de suministro de actions | MFA obligatorio para colaboradores; permisos mínimos; actions por SHA (hecho) |
 | Proveedor del VPS (por elegir) | Cómputo y disco del servidor | Todos los datos en uso | Disponibilidad, acceso físico | Certificaciones (ISO 27001/SOC 2), ubicación de los datos, backups propios |
 | Cloudflare (R2) | Almacenamiento de adjuntos y backups | Fotos; backups cifrados | Transferencia internacional (Ley 1581); disponibilidad | Términos de tratamiento de datos (DPA), región, bucket lock |
+| Microsoft (Entra ID y Graph) | Autorizar y leer las cuentas de correo de Microsoft de cada cliente (C3) | Los correos ya están en Microsoft; SUNO recibe una copia | Retiro del permiso, vencimiento del secreto de la app, cambios del API | App sin editor verificado; permisos solo de lectura; aviso de vencimiento del secreto |
 | Let's Encrypt (vía Caddy) | Certificados TLS | Nombre de dominio | Fallo de renovación | Alerta `TlsCertExpiringSoon` (hecho) |
 | PyPI, pub.dev, Docker Hub, GHCR | Dependencias e imágenes | — | Paquete malicioso | Hashes, digests, espera de 7 días, escaneo (hecho) |
 | Proveedor de SMTP (por elegir) | Correos de alerta | Direcciones del equipo | Alertas que no llegan | Probar el envío al desplegar |
```

Cambios en `docs/seguridad/retencion.md` (`git apply`):

```diff
--- a/docs/seguridad/retencion.md
+++ b/docs/seguridad/retencion.md
@@ -17,6 +17,8 @@
 | Nómina importada (`payroll_import`, `payroll_import_line`) | Documento y total pagado | Mientras el cliente la mantenga | — | **Sin borrado en la aplicación** (ver issue `known-issue`); el archivo original no se guarda |
 | Correos leídos por la ingesta (`mail_message`: cabeceras, texto plano, motivo de descarte) y sus `.eml` y anexos (blobs) | Remitentes, destinatarios, contenido de los correos | Mientras exista la organización: son el respaldo de lo radicado y de lo descartado | — | **Sin purga automática** (ver issue `known-issue` de C2); el modo personal no descarga lo que no es de la obra |
 | Contraseña de una cuenta de correo (`mail_account.secret`, cifrada) | Credencial de un tercero | Mientras la cuenta esté vinculada | — | Se borra al **desactivar** la cuenta |
+| Token de renovación de Microsoft (`mail_account.secret`, cifrado) y quién conectó la cuenta (`ms_username`, `tid`, `oid`) | Credencial e identidad de la persona que autorizó | Mientras la cuenta esté conectada. Microsoft lo vence a los 90 días sin uso | — | El token se borra al **desactivar** la cuenta, al cambiar de buzón y cuando Microsoft retira el permiso. El de acceso no se guarda |
+| Conexiones con Microsoft en curso (`mail_oauth_flow`) | Usuario que la inició y huella de su sesión | 1 día (sirven 10 minutos) | — | Periódico `security.purge_logs`, por organización |
 
 **Por qué estos plazos**
 
```

Cambios en `docs/seguridad/tratamiento-datos-personales.md` (`git apply`):

```diff
--- a/docs/seguridad/tratamiento-datos-personales.md
+++ b/docs/seguridad/tratamiento-datos-personales.md
@@ -17,7 +17,7 @@
 | T-5 | Respuestas de formulario | Según la plantilla (pueden incluir datos de terceros) | Objeto del servicio del cliente | Teléfono → PostgreSQL | **Por definir** | Ninguno | Validación por esquema, aislamiento por organización |
 | T-6 | Traza de auditoría (actor, acción, dispositivo, **IP como HMAC**) | Usuarios | Seguridad y trazabilidad (A.8.15) | PostgreSQL | 365 días ([`retencion.md`](retencion.md)) | Ninguno | Solo lectura; IP no reversible |
 | T-7 | Intentos fallidos de login (**usuario e IP en claro**) | Quien intenta entrar, aunque el usuario no exista | Defensa contra fuerza bruta | PostgreSQL (django-axes) | 90 días ([`retencion.md`](retencion.md)) | Ninguno | Purga automática |
-| T-8 | Logs del proxy (IP, ruta, hora) | Cualquier cliente | Operación y seguridad | stdout de Caddy en el VPS | Rotación de Docker: 5 archivos de 10 MB (`infra/provision/provision.sh`) | Ninguno | Sin cuerpos de petición ni cabeceras de autorización |
+| T-8 | Logs del proxy (IP, ruta, hora) | Cualquier cliente | Operación y seguridad | stdout de Caddy en el VPS | Rotación de Docker: 5 archivos de 10 MB (`infra/provision/provision.sh`) | Ninguno | Sin cuerpos de petición ni cabeceras de autorización; sin el código ni el `state` del regreso de Microsoft |
 | T-9 | **Autorización del titular**: versión del aviso, finalidades aceptadas, dispositivo, fecha | Agente | Prueba de la autorización (art. 9) | PostgreSQL (`privacy_consent`) | Mientras exista la cuenta (es la prueba de que el tratamiento fue autorizado) | Ninguno | Solo lectura en el Admin; se escribe solo desde `POST /v1/consents`; incluida en la consulta del titular |
 | T-10 | **Trabajadores de obra**: tipo y número de documento, nombre, cargo, fechas de ingreso y retiro, jornal básico con su historial, días tareados y su costo; en la conciliación, el total pagado por la nómina | Trabajadores de la organización cliente (no son usuarios de SUNO) | Tareo y costo estimado de la mano de obra de cada obra; conciliación con la nómina (pieza 6d) | PostgreSQL (`worker`, `worker_wage`, `timesheet_line`, `payroll_import_line`) → backups | El tareo aprobado se conserva según la ley laboral (ver [`retencion.md`](retencion.md)); un trabajador sin tareo ni nómina importada se puede borrar; si no, se retira | Ninguno; Cloudflare R2 para los backups (**transferencia internacional**) | Datos mínimos (sin dirección, teléfono, correo, cuenta, EPS ni fondo); sección **Mano de obra** separada de Costos (ADR-0040); documento enmascarado (`***4567`) en listas, planillas, PDF y Excel; auditoría de altas, cambios de jornal, importaciones, exportes y consultas de la conciliación (sin nombres en la metadata); del Excel de nómina solo se guardan nombre, tamaño y SHA-256 |
 
```

- [ ] **Step 5: Borradores de issues** (sin crearlos en GitHub)

Crear `plans/2026-12-15-correspondencia-c3-issues.md`:

```markdown
# Correspondencia C3: borradores de issues de limitaciones conocidas

Para crear a mano en GitHub con la etiqueta `known-issue`. Cada uno enlaza a [ADR-0046](../docs/adr/0046-conector-microsoft-graph.md). Spec: `plans/2026-12-15-correspondencia-c3-microsoft-design.md`; plan: `plans/2026-12-15-correspondencia-c3-microsoft-plan.md`.

---

## 1. Correspondencia: la app de Microsoft usa un secreto y no un certificado

**Qué pasa.** SUNO se identifica ante Microsoft con un secreto de cliente (`SUNO_MS_CLIENT_SECRET`), que vence y hay que renovar a mano.

**Por qué se dejó así.** Microsoft recomienda un certificado en producción. Hoy la llave del certificado viviría en el mismo servidor que el secreto y también vencería, así que cambia poco y complica el primer registro.

**Cómo se nota.** Si nadie lo renueva, ninguna cuenta de Microsoft se lee y la página dice que la conexión no está disponible.

**Qué haría falta.** Firmar un `client_assertion` (PyJWT, PS256) con una llave montada como secreto, y documentar su renovación.

---

## 2. Correspondencia: nadie avisa antes de que venza el secreto de Microsoft

**Qué pasa.** El vencimiento se descubre cuando las cuentas dejan de leerse.

**Por qué se dejó así.** Microsoft no informa la fecha al usar el secreto; habría que escribirla a mano.

**Cómo se nota.** Aviso en la página de cuentas y un error en el log del worker.

**Qué haría falta.** Una variable con la fecha de vencimiento y una alerta de Prometheus 30 días antes, como la del certificado TLS.

---

## 3. Correspondencia: Microsoft muestra SUNO como app sin verificar

**Qué pasa.** Al aprobar el acceso, Microsoft avisa de que el editor no está verificado.

**Por qué se dejó así.** La verificación exige una cuenta verificada del programa de socios de Microsoft y un dominio comprobado. Es un trámite, no código.

**Cómo se nota.** Algún administrador puede desconfiar o tener prohibidas las apps sin verificar.

**Qué haría falta.** Completar la verificación del editor en Partner Center.

---

## 4. Correspondencia: lo enviado "desde" un buzón compartido puede no entrar

**Qué pasa.** Microsoft guarda esos correos en los enviados de la persona, no en los del buzón compartido.

**Por qué se dejó así.** Es la configuración por defecto de Exchange. SUNO solo lee el buzón vinculado.

**Cómo se nota.** Entran las respuestas que llegan, pero no las que salen.

**Qué haría falta.** Que el administrador active `MessageCopyForSentAsEnabled` y `MessageCopyForSendOnBehalfEnabled` en el buzón (está en la guía).

---

## 5. Correspondencia: un correo viejo que se mueve a Recibidos después de conectar no entra

**Qué pasa.** Si alguien rescata del correo no deseado un mensaje recibido antes de conectar la cuenta, SUNO no lo ve.

**Por qué se dejó así.** El seguimiento de Microsoft se pide desde un día antes de terminar la primera lectura. Pedirlo sobre toda la carpeta obligaría a recorrer buzones enteros.

**Cómo se nota.** El correo está en Recibidos y no en SUNO. Lo recibido después de conectar sí entra aunque se mueva más tarde.

**Qué haría falta.** Un `delta` sin filtro, con el costo de la primera carga, o cargar ese `.eml` a mano.

---

## 6. Correspondencia: en modo personal, un enviado sin cabeceras de hilo puede ignorarse

**Qué pasa.** En una cuenta personal, un enviado a alguien que no está en el directorio se ignora si Microsoft no entrega `In-Reply-To` y su conversación no tiene nada radicado.

**Por qué se dejó así.** El modo personal decide antes de descargar, y en los enviados Microsoft no siempre da esas cabeceras.

**Cómo se nota.** Falta una respuesta enviada a un correo nuevo de una entidad conocida.

**Qué haría falta.** Pedir `In-Reply-To` como propiedad extendida (`String 0x1042`), después de probarlo con cuentas reales.

---

## 7. Correspondencia: el correo de Microsoft tarda hasta 5 minutos en entrar

**Qué pasa.** SUNO pregunta cada 5 minutos; Microsoft no le avisa.

**Por qué se dejó así.** Los avisos de Microsoft no funcionan con permisos delegados en buzones compartidos, piden un punto público y hay que renovarlos cada pocos días.

**Cómo se nota.** Igual que en IMAP. "Sincronizar ahora" lo adelanta.

**Qué haría falta.** Suscripciones de Graph para las cuentas propias, además del sondeo.

---

## 8. Correspondencia: los alias de una cuenta personal de Outlook no se reconocen

**Qué pasa.** Si se escribe un alias, la conexión dice que se inició sesión con otra cuenta.

**Por qué se dejó así.** Microsoft no entrega los alias de las cuentas personales.

**Cómo se nota.** Mensaje "Iniciaste sesión con otra cuenta". Con la dirección principal funciona.

**Qué haría falta.** Que Microsoft los publique, o dejar que el gestor confirme la diferencia.

---

## 9. Correspondencia: conectar y probar una cuenta de Microsoft no tienen límite de frecuencia

**Qué pasa.** Un Gestor puede repetirlos sin límite, como "Probar conexión" de IMAP.

**Por qué se dejó así.** Solo pueden hacerlo los Gestores de toda la organización y el destino siempre es Microsoft, que pone sus propios límites.

**Cómo se nota.** No se nota en el uso normal.

**Qué haría falta.** El limitador de `core/ratelimit.py` para las dos acciones, junto con la de IMAP.

---

## 10. Correspondencia: el log de errores de Caddy puede llevar el código de Microsoft

**Qué pasa.** El log de accesos quita el código y el `state`. Si la API no responde justo en ese momento, Caddy escribe además una línea de error con la dirección completa.

**Por qué se dejó así.** El código dura cerca de un minuto, sirve una vez y no vale sin el `code_verifier` ni el secreto de la app.

**Cómo se nota.** Solo en el log del servidor, con un 502 durante una conexión.

**Qué haría falta.** Aplicar el mismo filtro al registrador por defecto de Caddy.
```

- [ ] **Step 6: Progreso y anexo de la spec**

`plans/suno-progreso.md`: actualizar "Última actualización" (fecha de hoy, correspondencia C3) y agregar arriba la entrada con el formato de la de C2: **Rama** (`feat/correspondencia-microsoft`, sin push), plan, spec y ADR-0046; **Qué entra** (tareas 0–15 con el hash de cada commit, de `git log --oneline`); **Correcciones al plan durante la ejecución** (si las hubo); **Verificación real** (suite completa con número y duración de la Task 13, `ruff`, `mypy`, `bandit`, `semgrep`, `gitleaks`, `makemigrations --check`, migración reversible con filas de Microsoft, Caddy real, revisión visual); **Limitaciones** (los 10 borradores del Step 5); **Lo que sigue**: registrar la app (guía), poner `SUNO_MS_CLIENT_ID` y `SUNO_MS_CLIENT_SECRET` en producción, comprobar la salida 443 desde `api` y `worker`, probar con cuentas reales (Task 14, Step 3) y crear los issues.

`plans/2026-12-15-correspondencia-c3-microsoft-design.md`, al final, sección nueva **"Anexo: decisiones del plan"**: la tabla ⚑D1–⚑D27 de este plan (copiada tal cual) y, aparte, **"Cambios a la spec"**: la lista de la sección del mismo nombre de este plan.

- [ ] **Step 7: Historial de bugs**

En `docs/bugs/historial.md`, fila **60** (issue #188, gitleaks), la tercera columna pasa de `sin publicar` a `v0.25.0`:

```bash
sed -i 's/^| 60 | 2026-12-13 | sin publicar |/| 60 | 2026-12-13 | v0.25.0 |/' docs/bugs/historial.md
grep -n "^| 60 " docs/bugs/historial.md | cut -c1-40
```

Expected: `…| 60 | 2026-12-13 | v0.25.0 |`.

- [ ] **Step 8: gitleaks y commit**

Run: el comando de la Task 13, Step 3. Expected: `no leaks found`.

```bash
git add docs plans
git commit -m "docs(correspondencia): ADR-0046, guía de Microsoft Entra, arquitectura, seguridad e issues de C3

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## Autorrevisión del plan (hecha al escribirlo)

**Cobertura de la spec:**

| Spec | Tareas |
|---|---|
| Contexto y decisiones aprobadas (cuentas de empresa y personales, botón, compartidos, una app) | 4, 5, 8, 9, 10, 15 |
| 1.1 `MailAccount` (`provider`, `CHECK` por proveedor, `secret`, `is_shared`, `ms_*`, `connected_*`, `pending`) | 5, 8 |
| 1.2 `MailFolderCursor.delta_link` (y `read_from`, ⚑D6) | 5, 7 |
| 1.3 `MailMessage.external_id`, una identidad, `conversation_id` | 5, 6 |
| 1.4 `MailOAuthFlow` (10 min, un uso, retención) | 5, 9, 11 |
| 2.1 Configuración y "No configurado" | 2, 8, 10, 12 |
| 2.2 Flujo (PKCE, `state`, `nonce`, permisos, mismo usuario y sesión, rol, `id_token`, buzón, guardar) | 4, 9, 10 |
| 2.3 Aprobación del administrador | 4, 9, 10 |
| 2.4 Volver a conectar, cambiar de buzón, desactivar | 8, 9, 10 |
| 3.1 Un lector por proveedor, C2 sin cambio | 1, 7 |
| 3.2 Graph por carpeta (token antes de leer, `inbox`/`sentitems`, primera carga, páginas, `410`, límites) | 7 |
| 3.3 Hilos (cabeceras, conversación, verificada, dos obras) | 6, 7 |
| 3.4 Errores (cada fila) | 4, 7 (`ErrorTests`) |
| 4 Seguridad (vinculación forzada, destinos fijos, enlaces, secretos, página de retorno, contenido, CSP) | 3, 7, 9, 10, 12, 13 |
| 5 Permisos y auditoría | 8, 9, 10 |
| 6 Web (formulario sin JS, lista, resultado, probar y sincronizar) | 10, 14 |
| 7 Pruebas (conexión, lectura, hilos, tokens, errores, seguridad, regresión de IMAP, web) | 1–12, 13, 14 |
| 8 Documentación (ADR, operación, arquitectura, seguridad, infra, progreso, anexo, issues, historial) | 12, 15 |

**Sin marcadores pendientes:** cada paso de código trae el código completo o el `diff` exacto; lo único que se completa al ejecutar son los hashes de los commits y los números de la suite (Task 15, Step 6).

**Consistencia de nombres:** `Reader`, `Item`, `ReaderError`, `MessageTooLarge`, `LeaseLost`, `open_imap_reader`, `open_graph_reader`, `GraphClient`, `is_messages_link`, `merge_headers`, `locked_cursor`, `lock_cursors`, `start_connection`, `complete_connection`, `probe_microsoft`, `admin_link`, `purge_flows`, `MailOAuthFlow`, `MailOAuthResult` se usan igual en todas las tareas.
