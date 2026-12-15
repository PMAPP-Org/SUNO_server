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
