# Correspondencia — Pieza C2 (ingesta automática de correo por IMAP): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que la correspondencia entre sola desde las cuentas de correo de la empresa (Hostinger, Gmail y Google Workspace por IMAP): una lectura periódica de solo lectura de Recibidos y Enviados, que radica sola lo que es de un hilo o cumple una regla, completa el original de una saliente reservada y deja el resto en una bandeja "Por clasificar" con su propuesta, con contraseñas cifradas, defensa contra SSRF y la matriz de permisos de C1.

**Architecture:** Cuatro tablas nuevas en `core` (`core/models/mail.py`, migración `0036_mail_ingest`). En `server/suno/correspondence/`: módulos puros (`classify.py`), de red (`mail_net.py` para el destino y TLS, `imap.py` sobre `imaplib`), de secretos (`mail_secrets.py`, `MultiFernet`), la ingesta (`mail_ingest.py`: un correo, una transacción; `mail_sync.py`: una cuenta, con arriendo, espera creciente y pausa), los servicios de cuentas, reglas y bandeja (`mail_accounts.py`, `mail_rules.py`, `mail_inbox.py`) y la web (`mail_forms.py`, `mail_views.py`). La radicación automática reutiliza el registro de C1 (`services._create`) con el usuario de servicio "Ingesta de correo" de cada organización. El periódico `correspondence.sync_mail` y el job puntual `correspondence.sync_mail_account` ("Sincronizar ahora") van por la cola de siempre (ADR-0006).

**Tech Stack:** Django 5.2, PostgreSQL 16, `imaplib`, `ssl`, `socket`, `ipaddress` y `email` de la biblioteca estándar, `cryptography` (ya es dependencia directa), plantillas de Django sin JavaScript (ADR-0020), `unittest`/`django.test` corridos con pytest en Docker. **Sin dependencias nuevas.**

**Spec:** `plans/2026-12-12-correspondencia-c2-imap-design.md` (aprobada el 2026-12-12). Plan de referencia de formato: `plans/2026-12-09-correspondencia-c1-registro-plan.md`.

**Rama y worktree:** `feat/correspondencia-imap` en `C:\Users\gabri\APP\wt-server-imap` (base `master` en `76ebae9`, v0.24.0; spec en `85a6d09`). Todos los comandos se corren desde la raíz de ese worktree. Sin push ni PR: los hace el controlador.

**Pedido del usuario:** "haz lo más recomendado según la experiencia de la industria en este tema". Cada decisión que la spec no fija sigue la práctica de clientes e ingestas IMAP maduras y queda en la tabla ⚑ con su justificación. Donde la spec contradice una práctica claramente mejor, la tabla lo marca **(cambia la spec)**, el plan aplica la alternativa y la Task 19 la deja en el anexo de la spec.

---

## Decisiones ⚑ para revisar

La spec fija qué se hace; estas decisiones fijan cómo. En el cuerpo del plan aparecen como ⚑D1…⚑D30.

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
| D15 | Orden de la clasificación **(cambia la spec)** | En Enviados, el **radicado reservado** (paso 2 de la spec) va **antes** del hilo por radicado en el asunto; el hilo por `In-Reply-To`/`References` sigue primero. | Con el orden literal de la spec, el radicado reservado del asunto también es un "hilo" por número (la saliente existe), así que el paso 2 no ocurriría nunca. | El orden literal. |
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

---

## Convenciones del repositorio que hay que respetar

- Tests con `unittest`/`django.test` (los corre pytest); los que tocan BD usan `suno/core/tests/dbsupport.py` (`setUpModule = setup_test_database`, `tearDownModule = teardown_test_database`, `skip_without_db`). **Ningún módulo de producción usa `Model.objects` ni `_default_manager`** (siempre `scoped_qs(ctx, Model)`; `blob_registry()`, `lock_organization` y el nuevo `mail_ingest_user` están en `core/scoping.py`). Las migraciones, los comandos de siembra exentos y las pruebas sí pueden usar `Model.objects`.
- Toda escritura con `audit.record(...)` dentro de `transaction.atomic()`. Nada de `assert` en producción (bandit B101) ni `import xml.etree`. Ruff a 100 columnas. El HTML del correo **nunca** se pinta.
- mypy sin el plugin de Django: los miembros de `TextChoices` que van a un `str` se envuelven con `str(...)`.
- `core/policies.py` es el único lugar donde se decide quién puede qué: cada política nueva va en `__all__`, con su `check_*` y en el registro de `core/tests/test_policies.py`.
- Comentarios y textos de interfaz en español; identificadores en inglés. **Commits en español**, estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Ninguna función de producción se llama `test_*` (pytest la recogería al importarla en una prueba): por eso `probe_connection` y `sample_matches`.
- Formularios POST: `{% csrf_token %}` a 10 líneas o menos del `</form>` (`core/tests/test_templates_csrf.py`); en los largos, justo antes del cierre. Ningún `|safe`. Los `href` empiezan por `{% url %}` (Semgrep `var-in-href`).
- **Antes de cada commit**: `ruff format` primero y luego `ruff check` (el formateador parte líneas que `ruff check` marcaría) y `mypy`. Comando, igual en todas las tareas:

  ```bash
  SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "ruff format suno config && ruff check --fix suno config && ruff check suno config && mypy . --config-file pyproject.toml"
  ```

  Expected: `All checks passed!` y `Success: no issues found`.
- **Verificación del plan:** al escribirlo, todo el código se ensambló en una copia del worktree siguiendo las tareas: la migración se generó con `makemigrations`, las pruebas nuevas pasaron, la suite completa dio 3087 passed (+3354 subtests), sin fallas, en 19 min (con todo el código de C2; los últimos ajustes —el índice parcial de la bandeja, la prueba de logs y la demo con `.eml`— se volvieron a correr en `suno/correspondence`, `suno/jobs` y las guardias de `core`, verdes) y `ruff check`, `ruff format`, `mypy`, `bandit` y `makemigrations --check` quedaron limpios. El código de cada paso es el de esa copia, ya formateado. Si una prueba falla al ejecutarlo, lo más probable es un paso aplicado a medias: revisar primero el paso, no la prueba.
- Nunca `git init`/`git config` ni git a través de contenedores. No hay Python local: todo corre en Docker.

## Cómo correr las pruebas

Todos los comandos usan un Postgres y una red propios de este worktree:

```bash
# Desde C:/Users/gabri/APP/wt-server-imap, con Docker Desktop arrancado (el contenedor trabaja en server/)
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_classify.py   # un archivo
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh suno/correspondence suno/core/tests          # paquetes
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh                                              # suite completa (~15-20 min)
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --down                                       # al terminar
```

En el resto del plan, `RUN` abrevia `SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh` (escríbelo completo en cada comando: cada shell es nueva). `LINT` abrevia el comando de ruff y mypy de las convenciones.

**Fechas de las pruebas.** Como en C1, `timezone.localdate()` se fija en **2026-03-20 (viernes)** (`with_mail_settings` lo hace); los correos de prueba llevan `Date` del martes 17/03/2026 y `since` de la cuenta es el 01/03/2026. 10 días hábiles desde el 17/03 vencen el 01/04/2026 (el 23/03 es festivo); las pruebas lo calculan con `due_date` de C1.

**El mundo de prueba** (`tests/mail_factories.py`, Task 6): el `corr_world` de C1 (organización, `admin` Gestor de toda la organización, `contributor`, `viewer`, obras `project` y `other_project`, tipos `oficio` e `informe`, entidad `supervisor` con dominio `interventoria.com` y su contacto `ana`), más una cuenta `obra@constructora.com` (Hostinger, dedicada, contraseña `clave-de-aplicacion` cifrada con una llave de prueba) y un `FakeMailbox` con la misma cuenta. `with_mail_settings(self)` pone la llave, un almacén local temporal y el `hoy` fijo.

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/correspondence/eml.py` | + `HeaderInfo`, `parse_headers`, `In-Reply-To`/`References`/`Bcc`, `fallback_date` |
| `server/suno/correspondence/classify.py` | Clasificación pura (hilo, reservado, reglas, modo personal, obra por defecto) |
| `server/config/settings/base.py` | Llaves, lista de permitidos, intervalo y límites de la ingesta |
| `server/suno/correspondence/mail_secrets.py` | Contraseñas cifradas (`MultiFernet`), rotación |
| `server/suno/correspondence/mail_net.py` | Destino validado (SSRF) y contexto TLS |
| `server/suno/correspondence/imap.py` | Sesión IMAP de solo lectura sobre `imaplib`, tope de literales, errores seguros |
| `server/suno/core/models/mail.py`, `core/models/__init__.py`, `core/migrations/0036_mail_ingest.py` | `MailAccount`, `MailFolderCursor`, `MailRule`, `MailMessage` |
| `server/suno/core/scoping.py` | `mail_ingest_user` (usuario de servicio) |
| `server/suno/core/admin.py` | Admin de solo lectura, sin la contraseña |
| `server/suno/core/policies.py`, `core/audit.py` | Cuatro políticas nuevas; códigos `mail_*` |
| `server/suno/correspondence/files.py`, `services.py` | `stage_email`; token con el correo de la bandeja; `file_from_mail`, `attach_mail_original` |
| `server/suno/correspondence/mail_ingest.py` | Un correo: índice, deduplicación, radicación o bandeja, en una transacción |
| `server/suno/correspondence/mail_sync.py` | Una cuenta y una organización: arriendo, carpetas, lote, errores, espera, pausa |
| `server/suno/correspondence/mail_accounts.py` | Cuentas: crear, editar, contraseña, estados, probar, sincronizar ahora |
| `server/suno/correspondence/mail_rules.py` | Reglas: crear, editar, mover, probar, prellenar desde un correo |
| `server/suno/correspondence/mail_inbox.py` | Bandeja: visibilidad, descarte, `Staged` desde el correo, contadores, origen |
| `server/suno/jobs/periodic.py`, `jobs/tests/test_kill9.py` | Periódico y job puntual |
| `server/suno/management/commands/rotate_mail_secrets.py` | Re-cifrar con la llave nueva |
| `server/suno/correspondence/mail_forms.py`, `mail_views.py`, `org_urls.py`, `urls.py`, `org_views.py`, `views.py` | Web |
| `server/suno/core/templates/suno/correspondence/{mail_accounts,mail_account_form,mail_rules,mail_rule_form,mail_inbox,mail_inbox_file,project_inbox,_mail_inbox_table}.html`, `{_org_nav,_nav,list,detail}.html` | Plantillas |
| `server/suno/management/commands/seed_correspondence_demo.py` | `--correo`: datos de demo de la ingesta |
| `infra/.env.example`, `infra/docker-compose.yml`, `infra/scripts/ci_dast_env.sh` | Variables de entorno |
| Pruebas | `correspondence/tests/{imap_fake,mail_factories,test_eml_headers,test_classify,test_mail_secrets,test_mail_net,test_imap,test_mail_models,test_mail_services,test_mail_sync,test_mail_filing,test_mail_concurrency,test_mail_accounts,test_mail_rules,test_mail_inbox,test_mail_jobs,test_mail_views}.py`, `test_seed_demo.py`; `core/tests/test_policies.py` |
| `docs/adr/0045-ingesta-de-correo-por-imap.md`, `docs/adr/README.md`, `docs/arquitectura/{contenedores,componentes,flujos,modelo-datos-correspondencia}.md`, `docs/operacion/incidentes.md`, `docs/seguridad/{retencion,inventario-activos}.md`, `plans/suno-progreso.md`, spec, `plans/2026-12-12-correspondencia-c2-issues.md`, `docs/bugs/historial.md` | Documentación (Task 19) |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Comprobar la rama y que el árbol está limpio**

Run: `git -C C:/Users/gabri/APP/wt-server-imap status --short --branch`
Expected: `## feat/correspondencia-imap` sin cambios pendientes; los últimos commits son el de este plan y el de la spec (`85a6d09`).

- [ ] **Step 2: Línea base**

```bash
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh 2>&1 | tail -5
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ." 2>&1 | tail -15
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
ls server/suno/core/migrations | tail -2      # la última debe ser 0035_correspondence.py
ls docs/adr | tail -3                         # 0045 debe estar libre
```

Expected: todo verde (en la copia de verificación: la suite de `master` v0.24.0 sin fallas; anotar el número); `No changes detected`; `0036` y `0045` libres (si otra rama los tomó, usar los siguientes y cambiar los nombres en todo el plan). Anotar el número de pruebas y la duración. Sin commit.

---

### Task 1: Cabeceras sin cuerpo, hilo y fecha de respaldo en `eml.py`

La ingesta decide **con las cabeceras** (spec 2, paso 4) antes de descargar el cuerpo, y el hilo necesita `In-Reply-To` y `References` (spec 3, paso 1). Sin `Date` válida usa la fecha de llegada (spec 3); C1 sigue rechazando un `.eml` sin fecha.

**Files:**
- Modify: `server/suno/correspondence/eml.py`
- Create: `server/suno/correspondence/tests/mail_samples.py`
- Test: `server/suno/correspondence/tests/test_eml_headers.py`

- [ ] **Step 1: El generador de correos de prueba**

`server/suno/correspondence/tests/mail_samples.py` (lo usan casi todas las pruebas de la pieza):

```python
"""Correos de prueba de la ingesta (C2), con CRLF como los entrega un servidor IMAP."""

from __future__ import annotations

from email.message import EmailMessage
from email.policy import SMTP


def eml(
    *,
    sender: str = "Ana Pérez <ana@interventoria.com>",
    to: str = "Obra <obra@constructora.com>",
    subject: str = "Solicitud de información",
    message_id: str = "<m1@interventoria.com>",
    in_reply_to: str = "",
    references: str = "",
    date_header: str = "Tue, 17 Mar 2026 10:00:00 -0500",
    body: str = "Solicitamos el informe de avance.",
    attachment: bytes | None = b"%PDF-1.4\n%%EOF\n",
) -> bytes:
    """Un correo de la interventoría con un PDF adjunto; cada cabecera se puede cambiar."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    if date_header:
        msg["Date"] = date_header
    if message_id:
        msg["Message-ID"] = message_id
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    if attachment is not None:
        msg.add_attachment(attachment, maintype="application", subtype="pdf", filename="oficio.pdf")
    return msg.as_bytes(policy=SMTP)
```

- [ ] **Step 2: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_eml_headers.py`:

```python
"""Correspondencia C2: cabeceras sin cuerpo, hilo (`In-Reply-To`, `References`) y fecha de
respaldo."""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from suno.correspondence.eml import EmlRejected, parse_eml, parse_headers

from .mail_samples import eml

BOGOTA = ZoneInfo("America/Bogota")


class HeaderTests(SimpleTestCase):
    def test_headers_only(self) -> None:
        raw = eml(
            in_reply_to="<s1@constructora.com>",
            references="<s0@constructora.com> <s1@constructora.com>",
        )
        head = raw.split(b"\r\n\r\n", 1)[0]
        found = parse_headers(head, tz=BOGOTA)
        self.assertEqual(found.sender.email if found.sender else "", "ana@interventoria.com")
        self.assertEqual([a.email for a in found.to], ["obra@constructora.com"])
        self.assertEqual(found.subject, "Solicitud de información")
        self.assertEqual(found.message_id, "<m1@interventoria.com>")
        self.assertEqual(found.in_reply_to, "<s1@constructora.com>")
        self.assertEqual(found.references, ("<s0@constructora.com>", "<s1@constructora.com>"))
        # `In-Reply-To` primero; luego `References` del más reciente al más viejo, sin repetir.
        self.assertEqual(found.thread_ids, ("<s1@constructora.com>", "<s0@constructora.com>"))
        self.assertEqual(found.sent_at.date() if found.sent_at else None, date(2026, 3, 17))

    def test_garbage_does_not_raise(self) -> None:
        found = parse_headers(b"\x00\xff no es un correo", tz=BOGOTA)
        self.assertIsNone(found.sender)
        self.assertEqual(found.thread_ids, ())

    def test_references_are_capped(self) -> None:
        many = " ".join(f"<r{n}@x.co>" for n in range(80))
        found = parse_headers(eml(references=many), tz=BOGOTA)
        self.assertEqual(len(found.references), 50)

    def test_parse_eml_keeps_the_thread_and_uses_the_fallback_date(self) -> None:
        parsed = parse_eml(eml(in_reply_to="<s1@x.co>", date_header=""), tz=BOGOTA,
                           fallback_date=date(2026, 3, 19))  # fmt: skip
        self.assertEqual(parsed.sent_on, date(2026, 3, 19))
        self.assertEqual(parsed.in_reply_to, "<s1@x.co>")
        with self.assertRaises(EmlRejected):
            parse_eml(eml(date_header=""), tz=BOGOTA)
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_eml_headers.py`
Expected: FAIL con `ImportError: cannot import name 'parse_headers'`.

- [ ] **Step 4: Implementar**

En `server/suno/correspondence/eml.py`, aplicar este cambio completo:

```diff
--- a/server/suno/correspondence/eml.py
+++ b/server/suno/correspondence/eml.py
@@ -6,17 +6,21 @@
 - Adjuntos: las subpartes que no son el cuerpo (`iter_attachments`). Un correo reenviado como
   adjunto (`message/rfc822`) se guarda como `.eml`.
 - Límites: el `.eml` y cada adjunto, 25 MB; máximo 50 adjuntos. Se rechaza lo que no tenga
-  `From` con una dirección y `Date` legible.
+  `From` con una dirección y `Date` legible (la ingesta de C2 pasa `fallback_date`: sin `Date`
+  válida usa la fecha de llegada).
+- C2: `parse_headers` lee solo las cabeceras (lo que trae `BODY.PEEK[HEADER]`), con
+  `In-Reply-To`, `References` y `Bcc`, para decidir antes de descargar el cuerpo.
 """
 
 from __future__ import annotations
 
 import re
 from dataclasses import dataclass
-from datetime import date, tzinfo
+from datetime import date, datetime, tzinfo
 from email import message_from_bytes, policy
 from email.errors import MessageError
 from email.message import EmailMessage, Message
+from email.parser import BytesHeaderParser
 from html.parser import HTMLParser
 from typing import Any, cast
 
@@ -28,10 +32,12 @@ __all__ = [
     "Address",
     "EmailAttachment",
     "EmlRejected",
+    "HeaderInfo",
     "ParsedEmail",
     "clean_file_name",
     "html_to_text",
     "parse_eml",
+    "parse_headers",
 ]
 
 MAX_EML_BYTES = 25 * 1024 * 1024
@@ -43,6 +49,9 @@ MAX_SUBJECT = 300
 MAX_MESSAGE_ID = 998
 MAX_FILE_NAME = 255
 MAX_CONTENT_TYPE = 120
+#: Cuántos `Message-ID` de `References` se miran como mucho (un hilo largo trae decenas).
+MAX_REFERENCES = 50
+_MESSAGE_IDS = re.compile(r"<[^<>\s]{1,996}>")
 NOT_AN_EMAIL = "El archivo no es un correo: le falta el remitente (From) o la fecha (Date)."
 #: `RecursionError`: un correo con miles de partes anidadas (regresión de la revisión de C1).
 _PARSE_ERRORS = (
@@ -95,6 +104,35 @@ class ParsedEmail:
     message_id: str
     body: str
     attachments: tuple[EmailAttachment, ...]
+    #: C2: hilo y copia oculta (en Enviados).
+    in_reply_to: str = ""
+    references: tuple[str, ...] = ()
+    bcc: tuple[Address, ...] = ()
+
+
+@dataclass(frozen=True)
+class HeaderInfo:
+    """Las cabeceras ya analizadas, sin cuerpo (C2)."""
+
+    sender: Address | None
+    to: tuple[Address, ...]
+    cc: tuple[Address, ...]
+    bcc: tuple[Address, ...]
+    subject: str
+    message_id: str
+    in_reply_to: str
+    references: tuple[str, ...]
+    #: `Date`, con zona; `None` si falta o no se entiende.
+    sent_at: datetime | None
+
+    @property
+    def thread_ids(self) -> tuple[str, ...]:
+        """`In-Reply-To` primero y luego `References` del más reciente al más viejo."""
+        found: list[str] = []
+        for value in (self.in_reply_to, *reversed(self.references)):
+            if value and value not in found:
+                found.append(value)
+        return tuple(found)
 
 
 class _Text(HTMLParser):
@@ -159,14 +197,61 @@ def _addresses(message: EmailMessage, header: str) -> tuple[Address, ...]:
     return tuple(found)
 
 
-def _sent_on(message: EmailMessage, tz: tzinfo) -> date:
-    value = message.get("Date")
-    moment = getattr(value, "datetime", None) if value is not None else None
-    if moment is None:
-        raise EmlRejected(NOT_AN_EMAIL)
+def _moment(message: Message, tz: tzinfo) -> datetime | None:
+    try:
+        value = message.get("Date")
+        moment = getattr(value, "datetime", None) if value is not None else None
+    except _PARSE_ERRORS:
+        return None
+    if not isinstance(moment, datetime):
+        return None
     if moment.tzinfo is None:
         moment = moment.replace(tzinfo=tz)
-    return cast(date, moment.astimezone(tz).date())
+    return moment
+
+
+def _sent_on(message: EmailMessage, tz: tzinfo, fallback: date | None = None) -> date:
+    moment = _moment(message, tz)
+    if moment is None:
+        if fallback is not None:
+            return fallback
+        raise EmlRejected(NOT_AN_EMAIL)
+    return moment.astimezone(tz).date()
+
+
+def _ids(message: Message, header: str, limit: int) -> tuple[str, ...]:
+    try:
+        value = str(message.get(header) or "")
+    except _PARSE_ERRORS:
+        return ()
+    return tuple(_MESSAGE_IDS.findall(value)[:limit])
+
+
+def parse_headers(data: bytes, *, tz: tzinfo) -> HeaderInfo:
+    """Las cabeceras de un correo (o del `.eml` completo: el cuerpo se ignora). No rechaza: lo
+    que no se entiende queda vacío."""
+    try:
+        message = cast(Message, BytesHeaderParser(policy=policy.default).parsebytes(data))
+        senders = _addresses(cast(EmailMessage, message), "From")
+        to = _addresses(cast(EmailMessage, message), "To")
+        cc = _addresses(cast(EmailMessage, message), "Cc")
+        bcc = _addresses(cast(EmailMessage, message), "Bcc")
+        subject = " ".join(str(message.get("Subject") or "").split())[:MAX_SUBJECT]
+        message_id = str(message.get("Message-ID") or "").strip()[:MAX_MESSAGE_ID]
+    except _PARSE_ERRORS:
+        return HeaderInfo(None, (), (), (), "", "", "", (), None)
+    in_reply_to = _ids(message, "In-Reply-To", 1)
+    return HeaderInfo(
+        sender=senders[0] if senders else None,
+        to=to,
+        cc=cc,
+        bcc=bcc,
+        subject=subject,
+        message_id=message_id,
+        in_reply_to=in_reply_to[0] if in_reply_to else "",
+        references=_ids(message, "References", MAX_REFERENCES),
+        sent_at=_moment(message, tz),
+    )
 
 
 def _body(message: EmailMessage) -> tuple[str, Message | None]:
@@ -202,7 +287,7 @@ def _attachment(part: Message, number: int) -> EmailAttachment | None:
     return EmailAttachment(name=name, content_type=content_type, data=data)
 
 
-def parse_eml(data: bytes, *, tz: tzinfo) -> ParsedEmail:
+def parse_eml(data: bytes, *, tz: tzinfo, fallback_date: date | None = None) -> ParsedEmail:
     if not data:
         raise EmlRejected("El archivo está vacío.")
     if len(data) > MAX_EML_BYTES:
@@ -212,7 +297,7 @@ def parse_eml(data: bytes, *, tz: tzinfo) -> ParsedEmail:
         senders = _addresses(message, "From")
         if not senders:
             raise EmlRejected(NOT_AN_EMAIL)
-        sent_on = _sent_on(message, tz)
+        sent_on = _sent_on(message, tz, fallback_date)
         subject = " ".join(str(message.get("Subject") or "").split())[:MAX_SUBJECT]
         message_id = str(message.get("Message-ID") or "").strip()[:MAX_MESSAGE_ID]
         body, body_part = _body(message)
@@ -235,6 +320,9 @@ def parse_eml(data: bytes, *, tz: tzinfo) -> ParsedEmail:
             message_id=message_id,
             body=body,
             attachments=tuple(attachments),
+            in_reply_to=next(iter(_ids(message, "In-Reply-To", 1)), ""),
+            references=_ids(message, "References", MAX_REFERENCES),
+            bcc=_addresses(message, "Bcc"),
         )
     except EmlRejected:
         raise
```

- [ ] **Step 5: Correr las pruebas nuevas y las de C1**

Run: `RUN suno/correspondence/tests/test_eml_headers.py suno/correspondence/tests/test_eml.py`
Expected: PASS (15 passed).

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence/eml.py server/suno/correspondence/tests/mail_samples.py server/suno/correspondence/tests/test_eml_headers.py
git commit -m "feat(correspondencia): cabeceras sin cuerpo, hilo y fecha de respaldo del .eml (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Clasificación pura

Spec 3, con ⚑D14 (hilo ambiguo) y ⚑D15 (reservado antes del hilo por número en Enviados).

**Files:**
- Create: `server/suno/correspondence/classify.py`
- Test: `server/suno/correspondence/tests/test_classify.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_classify.py`:

```python
"""Correspondencia C2, spec 3: la clasificación, pura (cada paso y su orden)."""

from __future__ import annotations

import uuid
from typing import Any

from django.test import SimpleTestCase

from suno.correspondence.classify import (
    ATTACH,
    FILE,
    IGNORE,
    INBOX,
    Index,
    MailContext,
    Party,
    ReservedRef,
    RuleSpec,
    ThreadRef,
    classify,
    filing_candidates,
    normalize,
)
from suno.correspondence.eml import Address, HeaderInfo

ACCOUNT = uuid.uuid4()
PROJECT, OTHER_PROJECT, DEFAULT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
OFICIO, INFORME = uuid.uuid4(), uuid.uuid4()
SUPERVISOR, SUPPLIER = uuid.uuid4(), uuid.uuid4()
ANA = uuid.uuid4()


def headers(**values: Any) -> HeaderInfo:
    fields: dict[str, Any] = {
        "sender": Address("Ana", "ana@interventoria.com"),
        "to": (Address("", "obra@constructora.com"),),
        "cc": (),
        "bcc": (),
        "subject": "Solicitud de información",
        "message_id": "<new@interventoria.com>",
        "in_reply_to": "",
        "references": (),
        "sent_at": None,
    }
    fields.update(values)
    return HeaderInfo(**fields)


def context(folder: str = "inbox", mode: str = "dedicated", default: Any = None) -> MailContext:
    return MailContext(account_id=ACCOUNT, mode=mode, folder=folder, default_project_id=default)


def ref(
    direction: str = "OUT", requires: bool = True, project: Any = PROJECT, **extra: Any
) -> ThreadRef:
    values: dict[str, Any] = {
        "communication_id": uuid.uuid4(),
        "project_id": project,
        "filing_number": "OB-1-S-2026-0001",
        "direction": direction,
        "requires_response": requires,
        "type_id": OFICIO,
        "counterpart_id": SUPERVISOR,
    }
    values.update(extra)
    return ThreadRef(**values)


def rule(**values: Any) -> RuleSpec:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "priority": 1,
        "account_id": None,
        "folder": "any",
        "party_email": "",
        "party_domain": "",
        "entity_id": None,
        "entity_emails": frozenset(),
        "entity_domains": frozenset(),
        "terms": (),
        "project_id": PROJECT,
        "type_id": INFORME,
        "requires_response": None,
        "action": "file",
    }
    fields.update(values)
    return RuleSpec(**fields)


KNOWN = {"ana@interventoria.com": Party(SUPERVISOR, ANA)}


class ThreadTests(SimpleTestCase):
    def test_in_reply_to_a_request_of_the_other_direction_files_a_linked_response(self) -> None:
        request = ref()
        index = Index(parties=KNOWN, threads={"<s1@c.co>": [request]})
        found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
        self.assertEqual((found.action, found.reason), (FILE, "thread"))
        self.assertEqual((found.project_id, found.type_id), (PROJECT, OFICIO))
        self.assertTrue(found.responds)
        self.assertIs(found.thread, request)
        self.assertEqual(found.entity_id, SUPERVISOR)

    def test_references_also_count(self) -> None:
        index = Index(threads={"<s0@c.co>": [ref()]})
        found = classify(headers(references=("<s0@c.co>", "<otra@c.co>")), context(), index)
        self.assertEqual(found.reason, "thread")

    def test_a_filing_number_in_the_subject(self) -> None:
        index = Index(numbers={"OB-1-S-2026-0001": [ref()]})
        found = classify(headers(subject="RE: Respuesta OB-1-S-2026-0001"), context(), index)
        self.assertEqual((found.reason, found.responds), ("thread", True))

    def test_same_direction_or_without_response_files_without_linking(self) -> None:
        for thread in (ref(direction="IN"), ref(requires=False)):
            with self.subTest(thread=thread):
                index = Index(threads={"<s1@c.co>": [thread]})
                found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
                self.assertEqual((found.action, found.responds), (FILE, False))

    def test_without_a_directory_match_the_thread_counterpart_is_the_entity(self) -> None:
        index = Index(threads={"<s1@c.co>": [ref()]})
        found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
        self.assertEqual(found.entity_id, SUPERVISOR)

    def test_a_thread_in_two_projects_is_ambiguous(self) -> None:
        index = Index(threads={"<s1@c.co>": [ref(), ref(project=OTHER_PROJECT)]})
        found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
        self.assertEqual(found.action, INBOX)
        self.assertIn("varias obras", found.note)

    def test_an_ambiguous_thread_is_not_ignored_in_personal_mode(self) -> None:
        index = Index(threads={"<s1@c.co>": [ref(), ref(project=OTHER_PROJECT)]})
        found = classify(
            headers(sender=Address("", "x@desconocido.co"), in_reply_to="<s1@c.co>"),
            context(mode="personal"),
            index,
        )
        self.assertEqual(found.action, INBOX)


class ReservedTests(SimpleTestCase):
    def test_a_sent_mail_with_a_reserved_number_becomes_its_original(self) -> None:
        reserved = ReservedRef(uuid.uuid4(), PROJECT, "OB-1-S-2026-0007")
        index = Index(
            reserved={"OB-1-S-2026-0007": [reserved]},
            # El mismo radicado también es un "hilo" por asunto: el reservado va antes (⚑D15).
            numbers={"OB-1-S-2026-0007": [ref(filing_number="OB-1-S-2026-0007")]},
        )
        found = classify(headers(subject="OB-1-S-2026-0007 Entrega"), context("sent"), index)
        self.assertEqual((found.action, found.reason), (ATTACH, "reserved_number"))
        self.assertIs(found.reserved, reserved)

    def test_only_in_sent(self) -> None:
        reserved = ReservedRef(uuid.uuid4(), PROJECT, "OB-1-S-2026-0007")
        index = Index(reserved={"OB-1-S-2026-0007": [reserved]})
        found = classify(headers(subject="OB-1-S-2026-0007"), context("inbox"), index)
        self.assertNotEqual(found.action, ATTACH)

    def test_message_id_thread_still_wins(self) -> None:
        reserved = ReservedRef(uuid.uuid4(), PROJECT, "OB-1-S-2026-0007")
        index = Index(
            threads={"<s1@c.co>": [ref(direction="IN")]},
            reserved={"OB-1-S-2026-0007": [reserved]},
        )
        found = classify(
            headers(subject="OB-1-S-2026-0007", in_reply_to="<s1@c.co>"), context("sent"), index
        )
        self.assertEqual(found.reason, "thread")


class RuleTests(SimpleTestCase):
    def check(self, spec: RuleSpec, head: HeaderInfo, folder: str = "inbox") -> bool:
        found = classify(head, context(folder), Index(rules=[spec]))
        return found.reason == "rule"

    def test_each_condition(self) -> None:
        self.assertTrue(self.check(rule(party_email="ana@interventoria.com"), headers()))
        self.assertFalse(self.check(rule(party_email="otra@interventoria.com"), headers()))
        self.assertTrue(self.check(rule(party_domain="interventoria.com"), headers()))
        self.assertFalse(self.check(rule(party_domain="concretos.co"), headers()))
        entity = rule(entity_id=SUPERVISOR, entity_domains=frozenset({"interventoria.com"}))
        self.assertTrue(self.check(entity, headers()))
        by_contact = rule(entity_id=SUPERVISOR, entity_emails=frozenset({"ana@gmail.com"}))
        self.assertTrue(self.check(by_contact, headers(sender=Address("", "ana@gmail.com"))))
        self.assertFalse(self.check(by_contact, headers()))

    def test_terms_without_accents_or_case(self) -> None:
        spec = rule(terms=(normalize("INFORMACIÓN"),))
        self.assertTrue(self.check(spec, headers(subject="solicitud de informacion")))
        self.assertFalse(self.check(spec, headers(subject="Cotización")))
        self.assertEqual(normalize("  Áéí  ÑU "), "aei nu")

    def test_conditions_combine_with_and(self) -> None:
        spec = rule(party_domain="interventoria.com", terms=("acta",))
        self.assertFalse(self.check(spec, headers()))
        self.assertTrue(self.check(spec, headers(subject="Acta de vecindad")))

    def test_in_sent_the_party_is_any_recipient(self) -> None:
        spec = rule(party_email="ana@interventoria.com")
        sent = headers(
            sender=Address("", "obra@constructora.com"),
            to=(Address("", "x@otra.co"),),
            cc=(Address("", "ana@interventoria.com"),),
        )
        self.assertTrue(self.check(spec, sent, "sent"))
        self.assertFalse(self.check(spec, headers(), "sent"))

    def test_folder_and_account(self) -> None:
        self.assertFalse(
            self.check(rule(party_domain="interventoria.com", folder="sent"), headers())
        )
        other = rule(party_domain="interventoria.com", account_id=uuid.uuid4())
        self.assertFalse(self.check(other, headers()))
        mine = rule(party_domain="interventoria.com", account_id=ACCOUNT)
        self.assertTrue(self.check(mine, headers()))

    def test_priority_and_actions(self) -> None:
        first = rule(
            priority=1, party_domain="interventoria.com", action="inbox", project_id=DEFAULT
        )
        second = rule(priority=2, party_domain="interventoria.com", action="file")
        found = classify(headers(), context(), Index(rules=[second, first]))
        self.assertEqual(
            (found.action, found.rule_id, found.project_id), (INBOX, first.id, DEFAULT)
        )
        found = classify(headers(), context(), Index(rules=[second]))
        self.assertEqual((found.action, found.type_id), (FILE, INFORME))

    def test_the_rule_requires_response_passes_through(self) -> None:
        spec = rule(party_domain="interventoria.com", requires_response=True)
        self.assertTrue(classify(headers(), context(), Index(rules=[spec])).requires_response)

    def test_a_thread_beats_a_rule(self) -> None:
        index = Index(rules=[rule(party_domain="interventoria.com")], threads={"<s@c>": [ref()]})
        self.assertEqual(classify(headers(in_reply_to="<s@c>"), context(), index).reason, "thread")


class FallbackTests(SimpleTestCase):
    def test_default_project_goes_to_the_inbox_with_it(self) -> None:
        found = classify(headers(), context(default=DEFAULT), Index(parties=KNOWN))
        self.assertEqual(
            (found.action, found.reason, found.project_id), (INBOX, "default_project", DEFAULT)
        )
        self.assertEqual(found.entity_id, SUPERVISOR)

    def test_nothing_goes_to_the_inbox_without_proposal(self) -> None:
        found = classify(headers(), context(), Index())
        self.assertEqual((found.action, found.reason, found.project_id), (INBOX, "none", None))

    def test_personal_mode_only_lets_the_directory_in(self) -> None:
        stranger = headers(sender=Address("", "x@desconocido.co"))
        self.assertEqual(classify(stranger, context(mode="personal"), Index()).action, IGNORE)
        self.assertEqual(
            classify(stranger, context(mode="personal", default=DEFAULT), Index()).action, IGNORE
        )
        known = classify(headers(), context(mode="personal"), Index(parties=KNOWN))
        self.assertEqual(known.action, INBOX)
        # En enviados, basta un destinatario del directorio.
        sent = headers(
            sender=Address("", "obra@constructora.com"), to=(Address("", "ana@interventoria.com"),)
        )
        self.assertEqual(
            classify(sent, context("sent", "personal"), Index(parties=KNOWN)).action, INBOX
        )
        ruled = Index(rules=[rule(party_domain="desconocido.co")])
        self.assertEqual(classify(stranger, context(mode="personal"), ruled).reason, "rule")


class CandidateTests(SimpleTestCase):
    def test_filing_numbers_in_a_subject(self) -> None:
        self.assertEqual(
            filing_candidates("RE: ref-ob-1-e-2026-0001 y PRY-S-2026-12345"),
            ("REF-OB-1-E-2026-0001", "OB-1-E-2026-0001", "1-E-2026-0001", "PRY-S-2026-12345"),
        )
        self.assertEqual(filing_candidates("Sin radicado 2026-0001"), ())
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_classify.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.classify'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/classify.py`:

```python
"""Clasificación de un correo de la ingesta (correspondencia C2, spec 3). Puro: recibe las
cabeceras ya analizadas, la cuenta, la carpeta y un índice en memoria, y devuelve una decisión.

Orden (gana el primero que aplica):

1. **Hilo** por `In-Reply-To` y `References` contra `Communication.message_id`.
2. **Radicado reservado** (solo en Enviados): el asunto trae el radicado de una saliente sin
   original. Va **antes** del hilo por radicado en el asunto: si no, ese mismo radicado lo
   tomaría el paso 3 como seguimiento y el paso 2 no ocurriría nunca (⚑D15).
3. **Hilo** por radicado en el asunto contra `filing_number`.
4. **Reglas** activas por prioridad.
5. En modo personal, lo que no viene de una parte del directorio se **ignora**.
6. **Obra por defecto** de la cuenta, a la bandeja.
7. **Ninguna**: a la bandeja sin propuesta.

Un hilo que apunta a comunicaciones de **dos obras** es ambiguo y no decide (⚑D14).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from uuid import UUID

from .eml import Address, HeaderInfo

__all__ = [
    "ATTACH",
    "FILE",
    "IGNORE",
    "INBOX",
    "Decision",
    "Index",
    "MailContext",
    "Party",
    "ReservedRef",
    "RuleSpec",
    "ThreadRef",
    "classify",
    "filing_candidates",
    "normalize",
    "parties",
    "rule_matches",
]

FILE = "file"
INBOX = "inbox"
ATTACH = "attach"
IGNORE = "ignore"
#: Radicado de C1 (`PREFIJO-E|S-AAAA-NNNN`), buscado en el asunto en mayúsculas.
_NUMBER = re.compile(r"[A-Z0-9][A-Z0-9-]*-[ES]-\d{4}-\d{4,}")
AMBIGUOUS = "El hilo apunta a comunicaciones de varias obras: elige la obra a mano."


@dataclass(frozen=True)
class Party:
    """Lo que el directorio sabe de una dirección."""

    entity_id: UUID | None
    contact_id: UUID | None = None


@dataclass(frozen=True)
class ThreadRef:
    communication_id: UUID
    project_id: UUID
    filing_number: str
    direction: str
    requires_response: bool
    type_id: UUID
    #: La contraparte: en una entrante, la remitente; en una saliente, el destinatario principal.
    counterpart_id: UUID | None


@dataclass(frozen=True)
class ReservedRef:
    communication_id: UUID
    project_id: UUID
    filing_number: str


@dataclass(frozen=True)
class RuleSpec:
    id: UUID
    priority: int
    account_id: UUID | None
    folder: str
    party_email: str
    party_domain: str
    #: Si la regla trae entidad: sus correos de contacto activos y sus dominios.
    entity_id: UUID | None
    entity_emails: frozenset[str]
    entity_domains: frozenset[str]
    #: Normalizados (`normalize`).
    terms: tuple[str, ...]
    project_id: UUID
    type_id: UUID
    requires_response: bool | None
    action: str


@dataclass(frozen=True)
class MailContext:
    account_id: UUID
    #: `dedicated` o `personal`.
    mode: str
    #: `inbox` o `sent`.
    folder: str
    default_project_id: UUID | None = None


@dataclass(frozen=True)
class Index:
    rules: Sequence[RuleSpec] = ()
    #: Por dirección en minúscula: solo las que el directorio conoce.
    parties: Mapping[str, Party] = field(default_factory=dict)
    #: Por `Message-ID` y por radicado, las comunicaciones no anuladas de la organización, de la
    #: más reciente a la más vieja.
    threads: Mapping[str, Sequence[ThreadRef]] = field(default_factory=dict)
    numbers: Mapping[str, Sequence[ThreadRef]] = field(default_factory=dict)
    #: Por radicado: salientes no anuladas y sin original.
    reserved: Mapping[str, Sequence[ReservedRef]] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    project_id: UUID | None = None
    type_id: UUID | None = None
    #: Entidad propuesta (la parte del directorio, o la de la regla o del hilo).
    entity_id: UUID | None = None
    rule_id: UUID | None = None
    requires_response: bool | None = None
    thread: ThreadRef | None = None
    #: El correo responde a `thread` (se liga como respuesta).
    responds: bool = False
    reserved: ReservedRef | None = None
    note: str = ""


def normalize(text: str) -> str:
    """Sin tildes ni mayúsculas, con los espacios colapsados."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.split())


def filing_candidates(subject: str) -> tuple[str, ...]:
    """Radicados posibles en el asunto. `REF-OB-1-E-2026-0001` da también `OB-1-E-2026-0001`
    y `1-E-2026-0001`: la expresión no sabe dónde empieza el prefijo; la BD sí."""
    found: list[str] = []
    for match in _NUMBER.findall(subject.upper()):
        parts = match.split("-")
        # Los cuatro últimos trozos son `X-E-AAAA-NNNN` con X el final del prefijo.
        for start in range(0, len(parts) - 3):
            candidate = "-".join(parts[start:])
            if candidate not in found:
                found.append(candidate)
    return tuple(found)


def parties(headers: HeaderInfo, folder: str) -> tuple[Address, ...]:
    """En Recibidos, el remitente; en Enviados, todos los destinatarios (con la copia oculta)."""
    if folder == "inbox":
        return (headers.sender,) if headers.sender is not None else ()
    return (*headers.to, *headers.cc, *headers.bcc)


def _main_party(headers: HeaderInfo, folder: str, index: Index) -> Party | None:
    for address in parties(headers, folder):
        found = index.parties.get(address.email)
        if found is not None and found.entity_id is not None:
            return found
    return None


def rule_matches(rule: RuleSpec, context: MailContext, headers: HeaderInfo) -> bool:
    if rule.account_id is not None and rule.account_id != context.account_id:
        return False
    if rule.folder not in ("any", context.folder):
        return False
    emails = [address.email for address in parties(headers, context.folder)]
    domains = [email.rsplit("@", 1)[-1] for email in emails]
    if rule.party_email and rule.party_email not in emails:
        return False
    if rule.party_domain and rule.party_domain not in domains:
        return False
    if rule.entity_id is not None and not any(
        email in rule.entity_emails or domain in rule.entity_domains
        for email, domain in zip(emails, domains, strict=True)
    ):
        return False
    if rule.terms:
        subject = normalize(headers.subject)
        if not any(term in subject for term in rule.terms):
            return False
    return True


def _one_project(refs: Iterable[ThreadRef]) -> tuple[ThreadRef | None, bool]:
    """La más reciente, si todas son de la misma obra; si no, ambiguo."""
    found = list(refs)
    if not found:
        return None, False
    if len({ref.project_id for ref in found}) > 1:
        return None, True
    return found[0], False


def _thread_decision(ref: ThreadRef, context: MailContext, main: Party | None) -> Decision:
    direction = "IN" if context.folder == "inbox" else "OUT"
    return Decision(
        action=FILE,
        reason="thread",
        project_id=ref.project_id,
        type_id=ref.type_id,
        entity_id=main.entity_id if main is not None else ref.counterpart_id,
        thread=ref,
        responds=ref.requires_response and ref.direction != direction,
    )


def classify(headers: HeaderInfo, context: MailContext, index: Index) -> Decision:
    main = _main_party(headers, context.folder, index)
    note = ""
    # 1. Hilo por Message-ID.
    for message_id in headers.thread_ids:
        ref, ambiguous = _one_project(index.threads.get(message_id, ()))
        if ref is not None:
            return _thread_decision(ref, context, main)
        if ambiguous:
            note = AMBIGUOUS
            break
    numbers = filing_candidates(headers.subject)
    # 2. Radicado reservado (Enviados).
    if context.folder == "sent":
        for number in numbers:
            reserved = list(index.reserved.get(number, ()))
            if len(reserved) == 1:
                return Decision(
                    action=ATTACH,
                    reason="reserved_number",
                    project_id=reserved[0].project_id,
                    reserved=reserved[0],
                    entity_id=main.entity_id if main is not None else None,
                )
    # 3. Hilo por radicado en el asunto.
    if not note:
        for number in numbers:
            ref, ambiguous = _one_project(index.numbers.get(number, ()))
            if ref is not None:
                return _thread_decision(ref, context, main)
            if ambiguous:
                note = AMBIGUOUS
                break
    # 4. Reglas.
    for rule in sorted(index.rules, key=lambda item: item.priority):
        if not rule_matches(rule, context, headers):
            continue
        return Decision(
            action=FILE if rule.action == "file" else INBOX,
            reason="rule",
            project_id=rule.project_id,
            type_id=rule.type_id,
            entity_id=main.entity_id if main is not None else rule.entity_id,
            rule_id=rule.id,
            requires_response=rule.requires_response,
            note=note,
        )
    # 5. Modo personal: solo lo del directorio.
    if context.mode == "personal" and main is None and not note:
        return Decision(action=IGNORE, reason="none")
    entity = main.entity_id if main is not None else None
    # 6. Obra por defecto.
    if context.default_project_id is not None:
        return Decision(
            action=INBOX,
            reason="default_project",
            project_id=context.default_project_id,
            entity_id=entity,
            note=note,
        )
    # 7. Ninguna.
    return Decision(action=INBOX, reason="none", entity_id=entity, note=note)
```

- [ ] **Step 4: Correrlas**

Run: `RUN suno/correspondence/tests/test_classify.py`
Expected: PASS (22 passed).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/classify.py server/suno/correspondence/tests/test_classify.py
git commit -m "feat(correspondencia): clasificación de correos por hilo, radicado, reglas y modo (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Configuración y contraseñas cifradas

Spec 4.1 con ⚑D11. Esta tarea agrega **todos** los settings de la pieza (los usan las tareas siguientes).

**Files:**
- Modify: `server/config/settings/base.py`
- Create: `server/suno/correspondence/mail_secrets.py`
- Test: `server/suno/correspondence/tests/test_mail_secrets.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_secrets.py`:

```python
"""Correspondencia C2, spec 4.1: contraseñas cifradas, rotación de llaves y sin llave."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from django.test import SimpleTestCase, override_settings

from suno.correspondence.mail_secrets import (
    MailSecretError,
    decrypt_secret,
    encrypt_secret,
    ingest_configured,
    rotate_secret,
)

NEW = Fernet.generate_key().decode()
OLD = Fernet.generate_key().decode()
ACCOUNT = uuid.uuid4()


class MailSecretTests(SimpleTestCase):
    @override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="")
    def test_round_trip_and_the_text_is_not_the_password(self) -> None:
        token = encrypt_secret(ACCOUNT, "contraseña-ñ")
        self.assertNotIn(b"contrase", token)
        self.assertEqual(decrypt_secret(ACCOUNT, token), "contraseña-ñ")
        self.assertEqual(decrypt_secret(ACCOUNT, memoryview(token)), "contraseña-ñ")

    @override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="")
    def test_a_secret_copied_to_another_account_does_not_decrypt(self) -> None:
        token = encrypt_secret(ACCOUNT, "x")
        with self.assertRaises(MailSecretError):
            decrypt_secret(uuid.uuid4(), token)

    def test_rotation_new_key_first_old_key_still_decrypts(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS=OLD, SUNO_MAIL_SECRET_KEYS_FILE=""):
            old_token = encrypt_secret(ACCOUNT, "vieja")
        with override_settings(
            SUNO_MAIL_SECRET_KEYS=f"{NEW}, {OLD}", SUNO_MAIL_SECRET_KEYS_FILE=""
        ):
            self.assertEqual(decrypt_secret(ACCOUNT, old_token), "vieja")
            rotated = rotate_secret(old_token)
        with override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE=""):
            self.assertEqual(decrypt_secret(ACCOUNT, rotated), "vieja")
            with self.assertRaises(MailSecretError):
                decrypt_secret(ACCOUNT, old_token)

    def test_without_a_key_there_is_no_ingest(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS="", SUNO_MAIL_SECRET_KEYS_FILE=""):
            self.assertFalse(ingest_configured())
            with self.assertRaises(MailSecretError):
                encrypt_secret(ACCOUNT, "x")
        with override_settings(
            SUNO_MAIL_SECRET_KEYS="no-es-una-llave", SUNO_MAIL_SECRET_KEYS_FILE=""
        ):
            self.assertFalse(ingest_configured())

    def test_the_file_wins_over_the_variable(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "llaves"
            path.write_text(f"{NEW}\n{OLD}\n", encoding="utf-8")
            with override_settings(SUNO_MAIL_SECRET_KEYS="", SUNO_MAIL_SECRET_KEYS_FILE=str(path)):
                self.assertTrue(ingest_configured())
                self.assertEqual(decrypt_secret(ACCOUNT, encrypt_secret(ACCOUNT, "a")), "a")
        with override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="/no/existe"):
            self.assertFalse(ingest_configured())

    @override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="")
    def test_errors_never_carry_the_password(self) -> None:
        with self.assertRaises(MailSecretError) as caught:
            decrypt_secret(ACCOUNT, b"basura")
        self.assertNotIn(NEW, str(caught.exception))
        with self.assertRaises(MailSecretError):
            decrypt_secret(ACCOUNT, b"")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_secrets.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.mail_secrets'`.

- [ ] **Step 3: Settings**

En `server/config/settings/base.py`, después de `JOB_PURGE_SECURITY_LOGS_INTERVAL_SECONDS`:

```diff
--- a/server/config/settings/base.py
+++ b/server/config/settings/base.py
@@ -415,6 +415,26 @@ JOB_BOOTSTRAP_INTERVAL_SECONDS = int(os.environ.get("JOB_BOOTSTRAP_INTERVAL_SECO
 JOB_PURGE_TOMBSTONES_INTERVAL_SECONDS = 24 * 60 * 60
 JOB_ATTACHMENT_GC_INTERVAL_SECONDS = 6 * 60 * 60
 JOB_PURGE_SECURITY_LOGS_INTERVAL_SECONDS = 24 * 60 * 60
+# Correspondencia C2: cada cuánto se leen las cuentas de correo (spec 2).
+JOB_MAIL_SYNC_INTERVAL_SECONDS = int(os.environ.get("JOB_MAIL_SYNC_INTERVAL_SECONDS", "300"))
+
+# --- Ingesta de correo por IMAP (correspondencia C2, ADR-0045) -------------
+# Llaves Fernet (base64 url-safe de 32 bytes) separadas por comas: la primera cifra y todas
+# descifran, así se rota (docs/operacion/incidentes.md, "Rotar las llaves del correo"). Sin
+# llave no hay ingesta: la web muestra "Ingesta no configurada" y el periódico no hace nada.
+# `..._FILE` (un secreto montado como archivo) gana sobre la variable en línea, como JWT.
+SUNO_MAIL_SECRET_KEYS = os.environ.get("SUNO_MAIL_SECRET_KEYS", "")
+SUNO_MAIL_SECRET_KEYS_FILE = os.environ.get("SUNO_MAIL_SECRET_KEYS_FILE", "")
+# Servidores IMAP permitidos, separados por comas (`imap.gmail.com`, `*.hostinger.com`). Vacía:
+# cualquier servidor público. Nunca deja pasar una IP privada (spec 4.2).
+SUNO_MAIL_HOST_ALLOWLIST = os.environ.get("SUNO_MAIL_HOST_ALLOWLIST", "")
+# Límites de una corrida (spec 2, ⚑D8): mensajes por carpeta, espera por operación de red,
+# tiempo total por cuenta y duración del arriendo de la cuenta (mayor que el tiempo total).
+MAIL_SYNC_BATCH = 200
+MAIL_SOCKET_TIMEOUT_SECONDS = 30
+MAIL_TEST_TIMEOUT_SECONDS = 10
+MAIL_SYNC_BUDGET_SECONDS = 240
+MAIL_SYNC_LEASE_SECONDS = 900
 
 # --- Retención de trazas de seguridad (docs/seguridad/retencion.md) --------
 # AuditEvent: un año, lo bastante para investigar un incidente y para la
```

- [ ] **Step 4: Implementar**

`server/suno/correspondence/mail_secrets.py`:

```python
"""Contraseñas de las cuentas de correo, cifradas (correspondencia C2, spec 4.1).

- `MultiFernet` con las llaves de `SUNO_MAIL_SECRET_KEYS` (o del archivo de
  `SUNO_MAIL_SECRET_KEYS_FILE`): la primera cifra y todas descifran, así se rota sin cortar la
  ingesta; `rotate_mail_secrets` vuelve a cifrar todo con la primera para poder retirar la vieja.
- El texto cifrado lleva delante el `id` de la cuenta (⚑D11): una contraseña copiada a otra fila
  no se descifra (Fernet no tiene datos asociados).
- La llave es distinta de `SECRET_KEY`: si se filtra una, la otra sigue a salvo.
- Ningún mensaje de error lleva la contraseña ni la llave.
"""

from __future__ import annotations

from pathlib import Path
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from django.conf import settings

__all__ = [
    "MailSecretError",
    "decrypt_secret",
    "encrypt_secret",
    "ingest_configured",
    "rotate_secret",
]

NOT_CONFIGURED = "Ingesta no configurada: falta la llave SUNO_MAIL_SECRET_KEYS."
BAD_KEY = "Una llave de SUNO_MAIL_SECRET_KEYS no es válida."
CANNOT_DECRYPT = "La contraseña guardada no se puede descifrar: escríbela de nuevo."
NO_SECRET = "La cuenta no tiene contraseña guardada: escríbela de nuevo."  # nosec B105: mensaje


class MailSecretError(Exception):
    """No hay llave, una llave es inválida o un texto no se descifra. El mensaje es seguro."""


def _keys() -> list[str]:
    path = str(getattr(settings, "SUNO_MAIL_SECRET_KEYS_FILE", "") or "")
    if path:
        try:
            raw = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise MailSecretError(NOT_CONFIGURED) from exc
    else:
        raw = str(getattr(settings, "SUNO_MAIL_SECRET_KEYS", "") or "")
    return [key.strip() for key in raw.replace("\n", ",").split(",") if key.strip()]


def _fernet() -> MultiFernet:
    keys = _keys()
    if not keys:
        raise MailSecretError(NOT_CONFIGURED)
    try:
        return MultiFernet([Fernet(key) for key in keys])
    except (ValueError, TypeError) as exc:
        raise MailSecretError(BAD_KEY) from exc


def ingest_configured() -> bool:
    """Hay al menos una llave y todas son válidas."""
    try:
        _fernet()
    except MailSecretError:
        return False
    return True


def encrypt_secret(account_id: UUID, password: str) -> bytes:
    return _fernet().encrypt(f"{account_id}:{password}".encode())


def decrypt_secret(account_id: UUID, token: bytes | memoryview) -> str:
    data = bytes(token)
    if not data:
        raise MailSecretError(NO_SECRET)
    try:
        plain = _fernet().decrypt(data).decode()
    except (InvalidToken, UnicodeDecodeError) as exc:
        raise MailSecretError(CANNOT_DECRYPT) from exc
    prefix = f"{account_id}:"
    if not plain.startswith(prefix):
        raise MailSecretError(CANNOT_DECRYPT)
    return plain[len(prefix) :]


def rotate_secret(token: bytes | memoryview) -> bytes:
    """Lo mismo, cifrado con la primera llave (para retirar las demás)."""
    try:
        return _fernet().rotate(bytes(token))
    except InvalidToken as exc:
        raise MailSecretError(CANNOT_DECRYPT) from exc
```

- [ ] **Step 5: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_secrets.py`
Expected: PASS (6 passed).

- [ ] **Step 6: LINT y commit**

```bash
git add server/config/settings/base.py server/suno/correspondence/mail_secrets.py server/suno/correspondence/tests/test_mail_secrets.py
git commit -m "feat(correspondencia): contraseñas de correo cifradas con llaves rotables (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Destino de la conexión (SSRF) y TLS

Spec 4.2 con ⚑D9.

**Files:**
- Create: `server/suno/correspondence/mail_net.py`
- Test: `server/suno/correspondence/tests/test_mail_net.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_net.py`:

```python
"""Correspondencia C2, spec 4.2: destino de la conexión (SSRF), puertos y TLS."""

from __future__ import annotations

import socket
import ssl
from typing import Any

from django.test import SimpleTestCase, override_settings

from suno.correspondence.mail_net import (
    MailTargetRejected,
    clean_host,
    host_allowed,
    is_public_address,
    resolve_target,
    tls_context,
)


def resolver(*ips: str) -> Any:
    def resolve(host: str, port: int, **_: Any) -> list[Any]:
        family = socket.AF_INET6 if ":" in ips[0] else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    return resolve


def failing(host: str, port: int, **_: Any) -> list[Any]:
    raise socket.gaierror("no existe")


@override_settings(SUNO_MAIL_HOST_ALLOWLIST="")
class TargetTests(SimpleTestCase):
    def test_a_public_name_resolves_to_its_validated_ip(self) -> None:
        target = resolve_target("IMAP.Gmail.com.", 993, "ssl", resolver=resolver("142.250.1.108"))
        self.assertEqual(
            (target.host, target.port, target.ip), ("imap.gmail.com", 993, "142.250.1.108")
        )

    def test_internal_addresses_are_rejected(self) -> None:
        for ip in (
            "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.1.1", "169.254.169.254",
            "100.64.0.1", "0.0.0.0", "224.0.0.1", "240.0.0.1", "::1", "fe80::1", "fc00::1",
            "::ffff:127.0.0.1", "64:ff9b::a00:1", "2002:a00:1::",
        ):  # fmt: skip
            with self.subTest(ip=ip), self.assertRaises(MailTargetRejected):
                resolve_target("imap.example.com", 993, "ssl", resolver=resolver(ip))

    def test_a_name_with_one_private_address_among_public_ones_is_rejected(self) -> None:
        """DNS que resuelve a una pública y a una privada: basta una para rechazar."""
        with self.assertRaises(MailTargetRejected):
            resolve_target(
                "imap.example.com", 993, "ssl", resolver=resolver("93.184.216.34", "10.1.1.1")
            )

    def test_ip_literals_and_bad_names_are_rejected(self) -> None:
        for host in (
            "127.0.0.1",
            "[::1]",
            "93.184.216.34",
            "localhost",
            "-mal.com",
            "a..b.com",
            "",
        ):
            with self.subTest(host=host), self.assertRaises(MailTargetRejected):
                clean_host(host)

    def test_only_993_with_tls_or_143_with_starttls(self) -> None:
        ok = resolver("93.184.216.34")
        resolve_target("imap.example.com", 143, "starttls", resolver=ok)
        for port, security in ((143, "ssl"), (993, "starttls"), (25, "ssl"), (143, "plain")):
            with self.subTest(port=port, security=security), self.assertRaises(MailTargetRejected):
                resolve_target("imap.example.com", port, security, resolver=ok)

    def test_a_name_that_does_not_resolve(self) -> None:
        with self.assertRaises(MailTargetRejected):
            resolve_target("imap.example.com", 993, "ssl", resolver=failing)

    def test_allowlist(self) -> None:
        self.assertTrue(host_allowed("imap.gmail.com", []))
        entries = ["imap.gmail.com", "*.hostinger.com"]
        self.assertTrue(host_allowed("imap.gmail.com", entries))
        self.assertTrue(host_allowed("imap.hostinger.com", entries))
        self.assertFalse(host_allowed("hostinger.com", entries))
        self.assertFalse(host_allowed("imap.gmail.com.evil.co", entries))
        with override_settings(SUNO_MAIL_HOST_ALLOWLIST="imap.gmail.com"):
            with self.assertRaises(MailTargetRejected):
                resolve_target("imap.otro.com", 993, "ssl", resolver=resolver("93.184.216.34"))
            # La lista no salta la revisión de la IP.
            with self.assertRaises(MailTargetRejected):
                resolve_target("imap.gmail.com", 993, "ssl", resolver=resolver("10.0.0.1"))

    def test_public_addresses(self) -> None:
        self.assertTrue(is_public_address("8.8.8.8"))
        self.assertTrue(is_public_address("2607:f8b0:4004:c1b::6c"))
        self.assertFalse(is_public_address("no-es-ip"))


class TlsContextTests(SimpleTestCase):
    def test_certificate_and_name_are_verified_with_tls_12_or_newer(self) -> None:
        context = tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertGreaterEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_net.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.mail_net'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/mail_net.py`:

```python
"""Destino de la conexión IMAP (correspondencia C2, spec 4.2): defensa contra SSRF y TLS.

El servidor lo escribe un usuario, así que antes de cada conexión (al probar y en cada corrida):

- el nombre se normaliza (IDNA, minúscula, sin punto final) y se rechazan las IP escritas a mano:
  TLS verifica un **nombre** (⚑D9);
- si hay lista de permitidos (`SUNO_MAIL_HOST_ALLOWLIST`), el nombre debe estar en ella;
- solo el puerto 993 con TLS implícito o el 143 con STARTTLS obligatorio;
- se resuelve el nombre y se rechaza si **alguna** dirección no es pública (privada, loopback,
  link-local, multicast, reservada, CGNAT, sin especificar; también una IPv4 privada metida en
  IPv6: mapeada, 6to4 o NAT64);
- se conecta a la IP ya validada (`Target.ip`) con SNI y verificación del nombre original: un DNS
  que cambie entre la validación y la conexión (rebinding) no lleva a otra parte.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import ssl
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from django.conf import settings

__all__ = [
    "PORTS",
    "MailTargetRejected",
    "Resolver",
    "Target",
    "clean_host",
    "host_allowed",
    "is_public_address",
    "resolve_target",
    "tls_context",
]

#: Puerto de cada modo de seguridad (spec 1.1). No hay modo en claro.
PORTS = {"ssl": 993, "starttls": 143}
_LABEL = r"(?!-)[a-z0-9-]{1,63}(?<!-)"
_HOST = re.compile(rf"^(?=.{{1,253}}$){_LABEL}(?:\.{_LABEL})+$")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

BAD_HOST = "Escribe el nombre del servidor IMAP (por ejemplo imap.gmail.com), no una IP."
NOT_ALLOWED = "Ese servidor no está en la lista de servidores de correo permitidos."
BAD_PORT = "Usa el puerto 993 con TLS o el 143 con STARTTLS."
NOT_FOUND = "No se encontró el servidor IMAP: revisa el nombre."
INTERNAL = "El servidor apunta a una dirección interna: SUNO no se conecta a ella."

Resolver = Callable[..., Sequence[Any]]


class MailTargetRejected(Exception):
    """El destino no se acepta; el mensaje es para el usuario."""


@dataclass(frozen=True)
class Target:
    host: str
    port: int
    security: str
    #: La IP pública ya validada a la que se conecta el socket.
    ip: str


def clean_host(value: str) -> str:
    host = value.strip().rstrip(".").lower()
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise MailTargetRejected(BAD_HOST) from exc
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        pass
    else:
        raise MailTargetRejected(BAD_HOST)
    if not _HOST.match(host):
        raise MailTargetRejected(BAD_HOST)
    return host


def _allowlist() -> list[str]:
    raw = str(getattr(settings, "SUNO_MAIL_HOST_ALLOWLIST", "") or "")
    return [item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()]


def host_allowed(host: str, allowlist: Sequence[str] | None = None) -> bool:
    """Vacía: cualquiera. `*.dominio` admite los subdominios (no el dominio solo)."""
    entries = list(allowlist) if allowlist is not None else _allowlist()
    if not entries:
        return True
    for entry in entries:
        if entry.startswith("*."):
            if host.endswith(entry[1:]):
                return True
        elif host == entry:
            return True
    return False


def _embedded_ipv4(address: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if address.ipv4_mapped is not None:
        return address.ipv4_mapped
    if address.sixtofour is not None:
        return address.sixtofour
    if address in _NAT64:
        return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return None


def is_public_address(value: str) -> bool:
    try:
        address: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(
            value.split("%", 1)[0]
        )
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        inner = _embedded_ipv4(address)
        if inner is not None and not is_public_address(str(inner)):
            return False
    return bool(
        address.is_global
        and not address.is_private
        and not address.is_loopback
        and not address.is_link_local
        and not address.is_multicast
        and not address.is_reserved
        and not address.is_unspecified
    )


def resolve_target(
    host: str, port: int, security: str, *, resolver: Resolver | None = None
) -> Target:
    """Valida y resuelve. Lanza `MailTargetRejected` con un mensaje para el usuario."""
    name = clean_host(host)
    if not host_allowed(name):
        raise MailTargetRejected(NOT_ALLOWED)
    if PORTS.get(security) != port:
        raise MailTargetRejected(BAD_PORT)
    lookup = resolver or socket.getaddrinfo
    try:
        infos = lookup(name, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as exc:
        raise MailTargetRejected(NOT_FOUND) from exc
    addresses: list[str] = []
    for info in infos:
        ip = str(info[4][0])
        if ip not in addresses:
            addresses.append(ip)
    if not addresses:
        raise MailTargetRejected(NOT_FOUND)
    if not all(is_public_address(ip) for ip in addresses):
        raise MailTargetRejected(INTERNAL)
    return Target(host=name, port=port, security=security, ip=addresses[0])


def tls_context() -> ssl.SSLContext:
    """Certificado y nombre verificados (los valores por defecto de `create_default_context`),
    y TLS 1.2 como mínimo."""
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context
```

- [ ] **Step 4: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_net.py`
Expected: PASS (9 passed).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/mail_net.py server/suno/correspondence/tests/test_mail_net.py
git commit -m "feat(correspondencia): destino IMAP validado contra SSRF y TLS verificado (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Cliente IMAP de solo lectura y servidor IMAP falso

Spec 2 (conectar, carpetas, `EXAMINE`, `UID SEARCH`, `BODY.PEEK`) con ⚑D8, ⚑D13, ⚑D22 y ⚑D27.

**Files:**
- Create: `server/suno/correspondence/imap.py`
- Create: `server/suno/correspondence/tests/imap_fake.py`
- Test: `server/suno/correspondence/tests/test_imap.py`

- [ ] **Step 1: El servidor IMAP falso** (⚑D27)

`server/suno/correspondence/tests/imap_fake.py`:

```python
"""Un servidor IMAP4rev1 mínimo, en memoria y sin red, para las pruebas de la ingesta (C2).

Habla el protocolo de verdad sobre un `socket.socketpair()` desde un hilo, así que el cliente es
el `imaplib` real con las clases de producción (`imap._Guarded`, `imap._TlsIMAP4`): se prueban
el análisis de las respuestas, los literales y el tope de tamaño, no un doble de `imaplib`.

Lo que entiende: `CAPABILITY`, `NOOP`, `LOGIN`, `AUTHENTICATE PLAIN`, `STARTTLS` (responde `OK`
y sigue en claro: la prueba pasa un contexto TLS falso), `LIST`, `SELECT`/`EXAMINE`,
`UID SEARCH UID n:* SINCE d`, `UID FETCH` (`UID`, `RFC822.SIZE`, `BODY.PEEK[HEADER]`,
`BODY.PEEK[]`, y `BODY[]`/`RFC822`, que marcan `\\Seen` para detectar una lectura que no es
PEEK) y `LOGOUT`. Anota cada comando en `commands`.
"""

from __future__ import annotations

import base64
import re
import socket
import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from suno.correspondence import imap
from suno.correspondence.mail_net import Target

MONTHS = {m: i for i, m in enumerate(imap._MONTHS, start=1)}  # noqa: SLF001


@dataclass
class FakeMessage:
    data: bytes
    internal: date
    flags: set[str] = field(default_factory=set)
    #: Para simular un servidor que miente sobre el tamaño.
    size: int | None = None


@dataclass
class FakeFolder:
    uidvalidity: int = 1
    flags: tuple[str, ...] = ("\\HasNoChildren",)
    messages: dict[int, FakeMessage] = field(default_factory=dict)

    def add(self, uid: int, data: bytes, internal: date, **extra: Any) -> None:
        self.messages[uid] = FakeMessage(data=data, internal=internal, **extra)


@dataclass
class FakeMailbox:
    username: str = "obra@constructora.com"
    password: str = "clave-de-aplicacion"
    capabilities: tuple[str, ...] = ("IMAP4rev1", "AUTH=PLAIN")
    folders: dict[str, FakeFolder] = field(default_factory=lambda: {"INBOX": FakeFolder()})
    #: Texto del `NO` de un inicio de sesión fallido (RFC 5530).
    login_error: str = "[AUTHENTICATIONFAILED] Invalid credentials"
    #: Pone `UID n` después del literal (como hacen algunos servidores).
    uid_after_literal: bool = False
    #: Manda un `FETCH (FLAGS …)` sin pedirlo antes de cada respuesta de `UID FETCH`.
    unsolicited: bool = False
    commands: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def folder(self, name: str, **values: Any) -> FakeFolder:
        found = FakeFolder(**values)
        self.folders[name] = found
        return found


_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|(\S+)')


def _args(text: str) -> list[str]:
    return [
        q.replace('\\"', '"').replace("\\\\", "\\") if q or a == "" else a
        for q, a in _TOKEN.findall(text)
    ]


def _uid_set(text: str, existing: list[int]) -> list[int]:
    top = max(existing) if existing else 0
    found: set[int] = set()
    for part in text.split(","):
        if ":" in part:
            low_text, high_text = part.split(":", 1)
            low = top if low_text == "*" else int(low_text)
            high = top if high_text == "*" else int(high_text)
            low, high = min(low, high), max(low, high)
            found.update(uid for uid in existing if low <= uid <= high)
        else:
            uid = top if part == "*" else int(part)
            if uid in existing:
                found.add(uid)
    return sorted(found)


def _imap_date(text: str) -> date:
    day, month, year = text.split("-")
    return date(int(year), MONTHS[month], int(day))


class FakeImapServer(threading.Thread):
    def __init__(self, mailbox: FakeMailbox, sock: socket.socket) -> None:
        super().__init__(daemon=True)
        self.mailbox = mailbox
        self.sock = sock
        self.selected: FakeFolder | None = None
        self.readonly = False

    def send(self, data: bytes) -> None:
        self.sock.sendall(data)

    def line(self, text: str) -> None:
        self.send(text.encode() + b"\r\n")

    def run(self) -> None:
        reader = self.sock.makefile("rb")
        try:
            self.line("* OK Fake IMAP lista")
            while True:
                raw = reader.readline()
                if not raw:
                    return
                text = raw.decode("utf-8", "replace").rstrip("\r\n")
                tag, _, rest = text.partition(" ")
                command, _, tail = rest.partition(" ")
                with self.mailbox.lock:
                    self.mailbox.commands.append(rest)
                if not self.handle(tag, command.upper(), tail, reader):
                    return
        except OSError:
            return
        finally:
            reader.close()
            self.sock.close()

    def handle(self, tag: str, command: str, tail: str, reader: Any) -> bool:
        box = self.mailbox
        if command == "CAPABILITY":
            self.line("* CAPABILITY " + " ".join(box.capabilities))
            self.line(f"{tag} OK CAPABILITY listo")
        elif command == "NOOP":
            self.line(f"{tag} OK NOOP")
        elif command == "STARTTLS":
            self.line(f"{tag} OK Empieza TLS")
        elif command == "LOGIN":
            user, password = _args(tail)[:2]
            self._auth(tag, user, password)
        elif command == "AUTHENTICATE":
            self.send(b"+ \r\n")
            answer = reader.readline().strip()
            parts = base64.b64decode(answer).decode("utf-8").split("\0")
            self._auth(tag, parts[1], parts[2])
        elif command == "LIST":
            for name, item in box.folders.items():
                flags = " ".join(item.flags)
                quoted = name.replace("\\", "\\\\").replace('"', '\\"')
                self.line(f'* LIST ({flags}) "/" "{quoted}"')
            self.line(f"{tag} OK LIST listo")
        elif command in ("SELECT", "EXAMINE"):
            name = _args(tail)[0]
            folder = box.folders.get(name)
            if folder is None:
                self.line(f"{tag} NO No existe")
                return True
            self.selected, self.readonly = folder, command == "EXAMINE"
            uids = sorted(folder.messages)
            self.line(f"* {len(uids)} EXISTS")
            self.line("* 0 RECENT")
            self.line(f"* OK [UIDVALIDITY {folder.uidvalidity}] UIDs válidos")
            self.line(f"* OK [UIDNEXT {(uids[-1] if uids else 0) + 1}] Siguiente")
            mode = "READ-ONLY" if self.readonly else "READ-WRITE"
            self.line(f"{tag} OK [{mode}] {command} listo")
        elif command == "UID":
            self._uid(tag, tail)
        elif command == "LOGOUT":
            self.line("* BYE Hasta luego")
            self.line(f"{tag} OK LOGOUT listo")
            return False
        else:
            self.line(f"{tag} BAD Comando desconocido")
        return True

    def _auth(self, tag: str, user: str, password: str) -> None:
        box = self.mailbox
        if user == box.username and password == box.password:
            self.line(f"{tag} OK Bienvenido")
        else:
            self.line(f"{tag} NO {box.login_error}")

    def _uid(self, tag: str, tail: str) -> None:
        folder = self.selected
        if folder is None:
            self.line(f"{tag} BAD Sin carpeta")
            return
        sub, _, rest = tail.partition(" ")
        existing = sorted(folder.messages)
        if sub.upper() == "SEARCH":
            words = rest.split()
            uids = _uid_set(words[words.index("UID") + 1], existing)
            if "SINCE" in words:
                since = _imap_date(words[words.index("SINCE") + 1])
                uids = [uid for uid in uids if folder.messages[uid].internal >= since]
            self.line("* SEARCH " + " ".join(str(uid) for uid in uids))
            self.line(f"{tag} OK SEARCH listo")
            return
        uid_text, _, items = rest.partition(" ")
        items = items.upper()
        for number, uid in enumerate(existing, start=1):
            if uid not in _uid_set(uid_text, existing):
                continue
            message = folder.messages[uid]
            if self.mailbox.unsolicited:
                self.line(f"* {number} FETCH (FLAGS ())")
            if "BODY[]" in items.replace("BODY.PEEK[]", "") or "RFC822)" in items:
                message.flags.add("\\Seen")
            parts: list[bytes] = []
            if "RFC822.SIZE" in items:
                parts.append(f"RFC822.SIZE {message.size or len(message.data)}".encode())
            literal: tuple[bytes, bytes] | None
            if "BODY.PEEK[HEADER]" in items:
                header = message.data.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                literal = (b"BODY[HEADER]", header)
            elif "BODY.PEEK[]" in items or "BODY[]" in items:
                literal = (b"BODY[]", message.data)
            else:
                literal = None
            uid_part = f"UID {uid}".encode()
            first: list[bytes] = [] if self.mailbox.uid_after_literal else [uid_part]
            head = b" ".join(first + parts)
            if literal is None:
                self.send(f"* {number} FETCH (".encode() + head + b")\r\n")
                continue
            prefix = (head + b" " if head else b"") + literal[0]
            self.send(
                f"* {number} FETCH (".encode()
                + prefix
                + b" {"
                + str(len(literal[1])).encode()
                + b"}\r\n"
                + literal[1]
            )
            tail_part = b" " + uid_part if self.mailbox.uid_after_literal else b""
            self.send(tail_part + b")\r\n")
        self.line(f"{tag} OK FETCH listo")


class FakeTls:
    """Un "contexto TLS" que no cifra: anota con qué nombre se envolvió el socket."""

    def __init__(self) -> None:
        self.server_hostnames: list[str | None] = []

    def wrap_socket(self, sock: socket.socket, server_hostname: str | None = None) -> Any:
        self.server_hostnames.append(server_hostname)
        return sock


class FakeNetwork:
    """Conecta el cliente de producción con un `FakeImapServer` por cada conexión."""

    def __init__(self, mailbox: FakeMailbox) -> None:
        self.mailbox = mailbox
        self.tls = FakeTls()
        self.connections: list[tuple[str, int]] = []

    def socket_factory(self, ip: str, port: int, timeout: float) -> socket.socket:
        self.connections.append((ip, port))
        client, server = socket.socketpair()
        client.settimeout(timeout)
        FakeImapServer(self.mailbox, server).start()
        return client

    def connector(self, target: Target, timeout: float) -> Any:
        return imap.default_connector(
            target,
            timeout,
            socket_factory=self.socket_factory,
            context=self.tls,  # type: ignore[arg-type]
        )


def public_resolver(ip: str = "93.184.216.34") -> Any:
    """`getaddrinfo` falso que siempre resuelve a una IP pública."""

    def resolve(host: str, port: int, **_: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    return resolve
```

- [ ] **Step 2: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_imap.py`:

```python
"""Correspondencia C2, spec 2: el cliente IMAP contra el servidor falso (sin red)."""

from __future__ import annotations

from datetime import date
from unittest import mock

from django.test import SimpleTestCase

from suno.correspondence import imap
from suno.correspondence.imap import ImapError, ImapSession, imap_date, parse_fetch, parse_list
from suno.correspondence.mail_net import Target

from .imap_fake import FakeMailbox, FakeNetwork
from .mail_samples import eml

TLS = Target(host="imap.example.com", port=993, security="ssl", ip="93.184.216.34")
STARTTLS = Target(host="imap.example.com", port=143, security="starttls", ip="93.184.216.34")


def session(mailbox: FakeMailbox, target: Target = TLS) -> tuple[ImapSession, FakeNetwork]:
    network = FakeNetwork(mailbox)
    opened = ImapSession.open(
        target, mailbox.username, mailbox.password, timeout=5, connector=network.connector
    )
    return opened, network


class ConnectTests(SimpleTestCase):
    def test_tls_wraps_the_socket_to_the_validated_ip_with_the_original_name(self) -> None:
        opened, network = session(FakeMailbox())
        opened.close()
        self.assertEqual(network.connections, [("93.184.216.34", 993)])
        self.assertEqual(network.tls.server_hostnames, ["imap.example.com"])

    def test_starttls_is_required(self) -> None:
        mailbox = FakeMailbox(capabilities=("IMAP4rev1", "AUTH=PLAIN"))
        with self.assertRaises(ImapError) as caught:
            session(mailbox, STARTTLS)
        self.assertEqual(caught.exception.kind, imap.TLS)
        mailbox = FakeMailbox(capabilities=("IMAP4rev1", "STARTTLS", "AUTH=PLAIN"))
        opened, network = session(mailbox, STARTTLS)
        opened.close()
        self.assertIn("STARTTLS", mailbox.commands)
        self.assertEqual(network.tls.server_hostnames, ["imap.example.com"])
        # STARTTLS va antes del inicio de sesión.
        self.assertLess(
            mailbox.commands.index("STARTTLS"), mailbox.commands.index("AUTHENTICATE PLAIN")
        )

    def test_plain_auth_accepts_non_ascii_passwords(self) -> None:
        mailbox = FakeMailbox(password="contraseña-ñ")
        opened, _ = session(mailbox)
        opened.close()
        self.assertIn("AUTHENTICATE PLAIN", mailbox.commands)

    def test_login_without_auth_plain(self) -> None:
        mailbox = FakeMailbox(capabilities=("IMAP4rev1",))
        opened, _ = session(mailbox)
        opened.close()
        self.assertTrue(any(c.startswith("LOGIN") for c in mailbox.commands))
        mailbox = FakeMailbox(capabilities=("IMAP4rev1",), password="contraseña")
        with self.assertRaises(ImapError) as caught:
            session(mailbox)
        self.assertEqual(caught.exception.message, imap.NON_ASCII)

    def test_bad_password_is_an_auth_error_without_the_server_text(self) -> None:
        mailbox = FakeMailbox()
        network = FakeNetwork(mailbox)
        with self.assertRaises(ImapError) as caught:
            ImapSession.open(TLS, mailbox.username, "mala", timeout=5, connector=network.connector)
        self.assertEqual(caught.exception.kind, imap.AUTH)
        self.assertNotIn("Invalid credentials", caught.exception.message)
        self.assertNotIn("mala", caught.exception.message)

    def test_unavailable_is_temporary(self) -> None:
        mailbox = FakeMailbox(login_error="[UNAVAILABLE] Try later")
        network = FakeNetwork(mailbox)
        with self.assertRaises(ImapError) as caught:
            ImapSession.open(TLS, mailbox.username, "x", timeout=5, connector=network.connector)
        self.assertEqual(caught.exception.kind, imap.NETWORK)

    def test_a_network_failure(self) -> None:
        def refused(ip: str, port: int, timeout: float) -> object:
            raise ConnectionRefusedError

        with self.assertRaises(ImapError) as caught:
            ImapSession.open(
                TLS,
                "u",
                "p",
                timeout=5,
                connector=lambda target, timeout: imap.default_connector(
                    target,
                    timeout,
                    socket_factory=refused,  # type: ignore[arg-type]
                ),
            )
        self.assertEqual(caught.exception.kind, imap.NETWORK)


class ReadTests(SimpleTestCase):
    def setUp(self) -> None:
        self.mailbox = FakeMailbox()
        inbox = self.mailbox.folders["INBOX"]
        inbox.uidvalidity = 77
        inbox.add(3, eml(message_id="<a@x>"), date(2026, 2, 1))
        inbox.add(5, eml(message_id="<b@x>"), date(2026, 3, 10))
        inbox.add(9, eml(message_id="<c@x>", subject="Último"), date(2026, 3, 12))
        self.mailbox.folder("[Gmail]/Enviados", flags=("\\HasNoChildren", "\\Sent"))
        self.session, _ = session(self.mailbox)
        self.addCleanup(self.session.close)

    def test_folders_with_special_use(self) -> None:
        folders = {f.name: f.flags for f in self.session.folders()}
        self.assertIn("\\sent", folders["[Gmail]/Enviados"])
        self.assertIn("INBOX", folders)

    def test_examine_is_read_only_and_gives_uidvalidity(self) -> None:
        status = self.session.examine("INBOX")
        self.assertEqual((status.uidvalidity, status.uidnext, status.exists), (77, 10, 3))
        self.assertIn('EXAMINE "INBOX"', self.mailbox.commands)
        self.assertFalse(any(c.startswith("SELECT") for c in self.mailbox.commands))

    def test_search_filters_since_and_the_star_gotcha(self) -> None:
        self.session.examine("INBOX")
        self.assertEqual(self.session.search(0, date(2026, 3, 1)), [5, 9])
        # `10:*` devuelve el 9 en IMAP (el último); el cliente lo descarta.
        self.assertEqual(self.session.search(9, date(2026, 3, 1)), [])
        self.assertIn("UID SEARCH UID 10:* SINCE 1-Mar-2026", self.mailbox.commands)

    def test_headers_and_body_with_peek_never_mark_as_read(self) -> None:
        self.session.examine("INBOX")
        heads = self.session.fetch_headers([5, 9])
        self.assertEqual([h.uid for h in heads], [5, 9])
        self.assertIn(b"Message-ID: <c@x>", heads[1].header)
        self.assertNotIn(b"Solicitamos", heads[1].header)
        raw = self.session.fetch_message(9)
        self.assertEqual(raw, self.mailbox.folders["INBOX"].messages[9].data)
        self.assertTrue(all(not m.flags for m in self.mailbox.folders["INBOX"].messages.values()))
        self.assertTrue(all("PEEK" in c for c in self.mailbox.commands if "FETCH" in c))
        for verb in ("STORE", "COPY", "MOVE", "EXPUNGE", "SELECT"):
            self.assertFalse(any(c.startswith(verb) for c in self.mailbox.commands), verb)

    def test_a_vanished_message(self) -> None:
        self.session.examine("INBOX")
        self.assertIsNone(self.session.fetch_message(4))


class ParseTests(SimpleTestCase):
    def test_uid_after_the_literal_and_unsolicited_responses(self) -> None:
        mailbox = FakeMailbox(uid_after_literal=True, unsolicited=True)
        mailbox.folders["INBOX"].add(7, eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        self.assertEqual([h.uid for h in opened.fetch_headers([7])], [7])
        self.assertIsNotNone(opened.fetch_message(7))

    def test_list_parsing(self) -> None:
        folders = parse_list(
            [
                b'(\\HasNoChildren \\Sent) "/" "Sent Items"',
                b'(\\Noselect) "/" Archivo',
                (b'(\\HasNoChildren) "." {9}', b'Raro "x"'),
                b"basura",
            ]
        )
        self.assertEqual([f.name for f in folders], ["Sent Items", "Archivo", 'Raro "x"'])
        self.assertIn("\\noselect", folders[1].flags)

    def test_fetch_parsing(self) -> None:
        items = parse_fetch(
            [(b"1 (UID 4 RFC822.SIZE 10 BODY[HEADER] {3}", b"abc"), b")", b"2 (UID 5 FLAGS ())"]
        )
        self.assertEqual(
            items,
            [
                (b"1 (UID 4 RFC822.SIZE 10 BODY[HEADER] {3} )", b"abc"),
                (b"2 (UID 5 FLAGS ())", None),
            ],
        )

    def test_imap_dates_do_not_depend_on_the_locale(self) -> None:
        self.assertEqual(imap_date(date(2026, 12, 1)), "1-Dec-2026")


class LiteralLimitTests(SimpleTestCase):
    def test_a_server_that_sends_a_huge_literal_is_cut(self) -> None:
        mailbox = FakeMailbox()
        mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 10))
        opened, _ = session(mailbox)
        self.addCleanup(opened.close)
        opened.examine("INBOX")
        with mock.patch.object(imap, "MAX_LITERAL", 100), self.assertRaises(ImapError) as caught:
            opened.fetch_message(1)
        self.assertEqual(caught.exception.message, imap.TOO_BIG)
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_imap.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.imap'`.

- [ ] **Step 4: Implementar**

`server/suno/correspondence/imap.py`:

```python
"""Cliente IMAP de la ingesta (correspondencia C2, spec 2), sobre `imaplib` de la biblioteca
estándar.

- El socket se abre a la IP ya validada (`mail_net.Target.ip`) y TLS verifica el nombre
  original (SNI). `security = starttls` exige la capacidad `STARTTLS`; sin ella no se sigue.
- Solo lectura: las carpetas se abren con `EXAMINE` y los correos se leen con `BODY.PEEK`, que
  no los marca como leídos. Nunca se manda `STORE`, `COPY`, `MOVE` ni `EXPUNGE`.
- `AUTHENTICATE PLAIN` (UTF-8) si el servidor lo ofrece; si no, `LOGIN`, que solo admite ASCII
  (⚑D13).
- Ningún literal del servidor pasa de `MAX_LITERAL` (25 MB y un margen): un servidor que mienta
  sobre el tamaño no agota la memoria del worker (⚑D8).
- Los errores salen como `ImapError` con un **tipo** (`auth`, `network`, `tls`, `protocol`) y un
  mensaje fijo y seguro: nunca la respuesta cruda del servidor ni la contraseña.
"""

from __future__ import annotations

import imaplib
import re
import socket
import ssl
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from .eml import MAX_EML_BYTES
from .mail_net import Target, tls_context

__all__ = [
    "AUTH",
    "MAX_LITERAL",
    "NETWORK",
    "PROTOCOL",
    "TLS",
    "Connector",
    "Folder",
    "FolderStatus",
    "HeaderFetch",
    "ImapError",
    "ImapSession",
    "default_connector",
    "imap_date",
    "quote_mailbox",
]

AUTH = "auth"
NETWORK = "network"
TLS = "tls"
PROTOCOL = "protocol"
MAX_LITERAL = MAX_EML_BYTES + 256 * 1024
FETCH_CHUNK = 50
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LIST = re.compile(
    rb'^\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.*)$', re.IGNORECASE
)
_LITERAL_END = re.compile(rb"\{\d+\}$")
_UID = re.compile(rb"\bUID (\d+)")
_SIZE = re.compile(rb"\bRFC822\.SIZE (\d+)")
_NEW_RESPONSE = re.compile(rb"^\d+ \(")

MESSAGES = {
    AUTH: "El servidor rechazó el usuario o la contraseña.",
    NETWORK: "No se pudo conectar con el servidor IMAP (red o tiempo de espera).",
    TLS: "No se pudo establecer una conexión cifrada y verificada con el servidor.",
    PROTOCOL: "El servidor IMAP respondió algo que SUNO no esperaba.",
}
NON_ASCII = "El servidor solo acepta contraseñas sin tildes ni eñes (no ofrece AUTHENTICATE PLAIN)."
NO_STARTTLS = "El servidor no ofrece STARTTLS: SUNO no se conecta sin cifrado."
LOGIN_DISABLED = "El servidor no permite iniciar sesión."
NO_FOLDER = "No se pudo abrir la carpeta en el servidor."
TOO_BIG = "El servidor mandó una respuesta demasiado grande."


class ImapError(Exception):
    """Falla de IMAP. `kind` decide la espera; `message` es seguro para mostrarlo."""

    def __init__(self, kind: str, message: str | None = None) -> None:
        self.kind = kind
        self.message = message or MESSAGES[kind]
        super().__init__(self.message)


class _LiteralTooLarge(Exception):
    pass


@dataclass(frozen=True)
class Folder:
    name: str
    #: En minúscula, con la barra (`\sent`, `\noselect`…).
    flags: frozenset[str]


@dataclass(frozen=True)
class FolderStatus:
    uidvalidity: int
    uidnext: int | None
    exists: int


@dataclass(frozen=True)
class HeaderFetch:
    uid: int
    size: int
    header: bytes


SocketFactory = Callable[[str, int, float], socket.socket]
Connector = Callable[[Target, float], imaplib.IMAP4]


def _open_socket(ip: str, port: int, timeout: float) -> socket.socket:
    return socket.create_connection((ip, port), timeout)


class _Guarded(imaplib.IMAP4):
    """Socket a la IP validada y tope de tamaño de los literales."""

    def __init__(
        self, host: str, port: int, *, ip: str, timeout: float, socket_factory: SocketFactory
    ) -> None:
        self._suno_ip = ip
        self._suno_socket_factory = socket_factory
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout: float | None) -> socket.socket:
        return self._suno_socket_factory(self._suno_ip, self.port, timeout or 30.0)

    def read(self, size: int) -> bytes:
        if size > MAX_LITERAL:
            raise _LiteralTooLarge(size)
        return super().read(size)


class _TlsIMAP4(_Guarded):
    """TLS implícito (993): el socket se envuelve antes del saludo, con el nombre original."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        ip: str,
        timeout: float,
        socket_factory: SocketFactory,
        context: ssl.SSLContext,
    ) -> None:
        self._suno_context = context
        super().__init__(host, port, ip=ip, timeout=timeout, socket_factory=socket_factory)

    def _create_socket(self, timeout: float | None) -> socket.socket:
        sock = super()._create_socket(timeout)
        return self._suno_context.wrap_socket(sock, server_hostname=self.host)


def default_connector(
    target: Target,
    timeout: float,
    *,
    socket_factory: SocketFactory = _open_socket,
    context: ssl.SSLContext | None = None,
) -> imaplib.IMAP4:
    """Conexión cifrada y verificada; con `starttls`, el `STARTTLS` antes de cualquier otra
    cosa."""
    tls = context or tls_context()
    if target.security == "ssl":
        return _TlsIMAP4(
            target.host,
            target.port,
            ip=target.ip,
            timeout=timeout,
            socket_factory=socket_factory,
            context=tls,
        )
    conn = _Guarded(
        target.host, target.port, ip=target.ip, timeout=timeout, socket_factory=socket_factory
    )
    if "STARTTLS" not in conn.capabilities:
        _quiet_close(conn)
        raise ImapError(TLS, NO_STARTTLS)
    conn.starttls(ssl_context=tls)
    return conn


def _quiet_close(conn: imaplib.IMAP4) -> None:
    try:
        conn.shutdown()
    except (OSError, imaplib.IMAP4.error):
        pass


def imap_date(day: date) -> str:
    """Fecha IMAP (`1-Dec-2026`), sin depender del idioma del sistema."""
    return f"{day.day}-{_MONTHS[day.month - 1]}-{day.year}"


def quote_mailbox(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(raw: bytes) -> bytes:
    if raw.startswith(b'"') and raw.endswith(b'"') and len(raw) >= 2:
        return raw[1:-1].replace(b'\\"', b'"').replace(b"\\\\", b"\\")
    return raw


def parse_list(data: Iterable[Any]) -> list[Folder]:
    """Respuestas de `LIST`: `(\\HasNoChildren \\Sent) "/" "[Gmail]/Sent Mail"`. El nombre
    puede venir como literal (tupla de imaplib)."""
    folders: list[Folder] = []
    for item in data:
        literal: bytes | None = None
        if isinstance(item, tuple):
            line, literal = bytes(item[0]), bytes(item[1])
            line = _LITERAL_END.sub(b"", line).rstrip() + b" X"
        elif isinstance(item, bytes):
            line = item
        else:
            continue
        found = _LIST.match(line.strip())
        if found is None:
            continue
        raw = literal if literal is not None else _unquote(found.group("name").strip())
        flags = frozenset(
            flag.decode("ascii", "replace").lower() for flag in found["flags"].split()
        )
        folders.append(Folder(name=raw.decode("utf-8", "replace"), flags=flags))
    return folders


def parse_fetch(data: Iterable[Any]) -> list[tuple[bytes, bytes | None]]:
    """De lo que devuelve `imaplib` para `FETCH` a `(metadatos, literal)` por respuesta. Lo que
    va después de un literal (`UID 5)`) se suma a los metadatos de esa respuesta."""
    found: list[list[Any]] = []
    for item in data:
        if isinstance(item, tuple):
            found.append([bytes(item[0]), bytes(item[1])])
        elif isinstance(item, bytes):
            if _NEW_RESPONSE.match(item) or not found:
                found.append([item, None])
            else:
                found[-1][0] = found[-1][0] + b" " + item
    return [(meta, literal) for meta, literal in found]


def _guarded(kind: str) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Traduce las excepciones de red, TLS e IMAP a `ImapError`."""

    def decorate(function: Callable[..., Any]) -> Callable[..., Any]:
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return function(*args, **kwargs)
            except ImapError:
                raise
            except _LiteralTooLarge as exc:
                raise ImapError(PROTOCOL, TOO_BIG) from exc
            except ssl.SSLError as exc:
                raise ImapError(TLS) from exc
            except (OSError, EOFError, imaplib.IMAP4.abort) as exc:
                raise ImapError(NETWORK) from exc
            except imaplib.IMAP4.error as exc:
                raise ImapError(kind) from exc

        return wrapper

    return decorate


class ImapSession:
    """Una sesión de solo lectura."""

    def __init__(self, conn: imaplib.IMAP4) -> None:
        self.conn = conn

    @classmethod
    @_guarded(NETWORK)
    def open(
        cls,
        target: Target,
        username: str,
        password: str,
        *,
        timeout: float,
        connector: Connector | None = None,
    ) -> ImapSession:
        conn = (connector or default_connector)(target, timeout)
        session = cls(conn)
        try:
            session._login(username, password)
        except BaseException:
            session.close()
            raise
        return session

    @_guarded(AUTH)
    def _login(self, username: str, password: str) -> None:
        capabilities = set(self.conn.capabilities)
        if "AUTH=PLAIN" in capabilities:
            plain = f"\0{username}\0{password}".encode()
            try:
                self.conn.authenticate("PLAIN", lambda _challenge: plain)
            except imaplib.IMAP4.error as exc:
                raise ImapError(_auth_kind(exc)) from exc
            return
        if "LOGINDISABLED" in capabilities:
            raise ImapError(AUTH, LOGIN_DISABLED)
        if not (username + password).isascii():
            raise ImapError(AUTH, NON_ASCII)
        try:
            self.conn.login(username, password)
        except imaplib.IMAP4.error as exc:
            raise ImapError(_auth_kind(exc)) from exc

    @_guarded(PROTOCOL)
    def folders(self) -> list[Folder]:
        typ, data = self.conn.list()
        if typ != "OK":
            raise ImapError(PROTOCOL)
        return parse_list(data)

    @_guarded(PROTOCOL)
    def examine(self, name: str) -> FolderStatus:
        typ, data = self.conn.select(quote_mailbox(name), readonly=True)
        if typ != "OK":
            raise ImapError(PROTOCOL, NO_FOLDER)
        validity = _number(self.conn.response("UIDVALIDITY")[1])
        if validity is None:
            raise ImapError(PROTOCOL)
        exists = _number(data) or 0
        return FolderStatus(
            uidvalidity=validity, uidnext=_number(self.conn.response("UIDNEXT")[1]), exists=exists
        )

    @_guarded(PROTOCOL)
    def search(self, after_uid: int, since: date) -> list[int]:
        """UIDs mayores que `after_uid` desde `since`. El filtro `> after_uid` se repite aquí:
        en IMAP `n:*` incluye siempre el último correo aunque su UID sea menor que `n`."""
        typ, data = self.conn.uid("SEARCH", "UID", f"{after_uid + 1}:*", "SINCE", imap_date(since))
        if typ != "OK":
            raise ImapError(PROTOCOL)
        uids: set[int] = set()
        for chunk in data:
            if isinstance(chunk, bytes):
                uids.update(int(token) for token in chunk.split() if token.isdigit())
        return sorted(uid for uid in uids if uid > after_uid)

    @_guarded(PROTOCOL)
    def fetch_headers(self, uids: Sequence[int]) -> list[HeaderFetch]:
        found: dict[int, HeaderFetch] = {}
        for start in range(0, len(uids), FETCH_CHUNK):
            chunk = uids[start : start + FETCH_CHUNK]
            typ, data = self.conn.uid(
                "FETCH", ",".join(str(uid) for uid in chunk), "(UID RFC822.SIZE BODY.PEEK[HEADER])"
            )
            if typ != "OK":
                raise ImapError(PROTOCOL)
            for meta, literal in parse_fetch(data):
                uid_match, size_match = _UID.search(meta), _SIZE.search(meta)
                if literal is None or uid_match is None:
                    continue
                uid = int(uid_match.group(1))
                size = int(size_match.group(1)) if size_match else len(literal)
                found[uid] = HeaderFetch(uid=uid, size=size, header=literal)
        return [found[uid] for uid in uids if uid in found]

    @_guarded(PROTOCOL)
    def fetch_message(self, uid: int) -> bytes | None:
        """El `.eml` completo, sin marcarlo como leído. `None` si ya no está."""
        typ, data = self.conn.uid("FETCH", str(uid), "(UID BODY.PEEK[])")
        if typ != "OK":
            raise ImapError(PROTOCOL)
        for meta, literal in parse_fetch(data):
            found = _UID.search(meta)
            if literal is not None and found is not None and int(found.group(1)) == uid:
                return literal
        return None

    def close(self) -> None:
        try:
            self.conn.logout()
        except (OSError, EOFError, imaplib.IMAP4.error, _LiteralTooLarge):
            _quiet_close(self.conn)


def _auth_kind(exc: Exception) -> str:
    """`[UNAVAILABLE]` (RFC 5530) es temporal: se trata como falla de red."""
    text = str(exc).upper()
    return NETWORK if "UNAVAILABLE" in text else AUTH


def _number(data: Any) -> int | None:
    for item in data or ():
        if isinstance(item, bytes) and item.strip().isdigit():
            return int(item.strip())
    return None
```

- [ ] **Step 5: Correrlas (y las de las Tasks 1 a 4)**

Run: `RUN suno/correspondence/tests/test_imap.py suno/correspondence/tests/test_eml_headers.py suno/correspondence/tests/test_classify.py suno/correspondence/tests/test_mail_secrets.py suno/correspondence/tests/test_mail_net.py`
Expected: PASS (58 passed). El servidor corre en un hilo sobre `socketpair`: sin red.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence/imap.py server/suno/correspondence/tests/imap_fake.py server/suno/correspondence/tests/test_imap.py
git commit -m "feat(correspondencia): cliente IMAP de solo lectura y servidor IMAP de prueba (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Modelos, migración `0036`, usuario de servicio y Admin

Spec 1 con ⚑D2, ⚑D5, ⚑D19, ⚑D21 y ⚑D27 del Admin.

**Files:**
- Create: `server/suno/core/models/mail.py`, `server/suno/core/migrations/0036_mail_ingest.py` (generada)
- Modify: `server/suno/core/models/__init__.py`, `server/suno/core/scoping.py`, `server/suno/core/admin.py`
- Create: `server/suno/correspondence/tests/mail_factories.py`
- Test: `server/suno/correspondence/tests/test_mail_models.py`

- [ ] **Step 1: El mundo de prueba**

`server/suno/correspondence/tests/mail_factories.py`:

```python
"""Mundo de prueba de la ingesta de correo (C2). Las pruebas sí pueden usar `Model.objects`."""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from datetime import date
from typing import Any
from unittest import TestCase, mock

from cryptography.fernet import Fernet
from django.test import override_settings

from suno.core.models import MailAccount, MailMessage
from suno.correspondence.mail_secrets import encrypt_secret

from .factories import TODAY, CorrWorld, corr_world
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver

#: Dos llaves fijas: la primera cifra (como `SUNO_MAIL_SECRET_KEYS="nueva,vieja"`).
KEY = Fernet.generate_key().decode()
OLD_KEY = Fernet.generate_key().decode()
PASSWORD = "clave-de-aplicacion"
SINCE = date(2026, 3, 1)


@dataclass
class MailWorld:
    corr: CorrWorld
    account: MailAccount
    mailbox: FakeMailbox
    network: FakeNetwork

    def ctx(self, user: Any = None) -> Any:
        return self.corr.ctx(user)

    def run_kwargs(self) -> dict[str, Any]:
        return {"connector": self.network.connector, "resolver": public_resolver()}


def with_mail_settings(case: TestCase, **extra: Any) -> None:
    """Llave, almacén local en un directorio temporal y `hoy` fijo para una prueba."""
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    overrides = override_settings(
        SUNO_MAIL_SECRET_KEYS=KEY,
        SUNO_MAIL_SECRET_KEYS_FILE="",
        SUNO_MAIL_HOST_ALLOWLIST="",
        STORAGE_BACKEND="localfs",
        STORAGE_LOCAL_ROOT=folder.name,
        **extra,
    )
    overrides.enable()
    case.addCleanup(overrides.disable)
    patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
    patcher.start()
    case.addCleanup(patcher.stop)


def make_account(world: CorrWorld, **values: Any) -> MailAccount:
    fields: dict[str, Any] = {
        "org": world.org,
        "address": "obra@constructora.com",
        "provider": "hostinger",
        "host": "imap.hostinger.com",
        "port": 993,
        "security": "ssl",
        "username": "obra@constructora.com",
        "mode": "dedicated",
        "since": SINCE,
        "created_by": world.admin,
    }
    fields.update(values)
    password = fields.pop("password", PASSWORD)
    account = MailAccount.objects.create(**fields)
    if password:
        account.secret = encrypt_secret(account.pk, password)
        account.save(update_fields=["secret"])
    return account


def mail_world(name: str = "Constructora", **account: Any) -> MailWorld:
    corr = corr_world(name)
    created = make_account(corr, **account)
    mailbox = FakeMailbox(username=created.username)
    return MailWorld(corr=corr, account=created, mailbox=mailbox, network=FakeNetwork(mailbox))


def inbox_message(world: CorrWorld, account: MailAccount, **values: Any) -> MailMessage:
    """Un correo en la bandeja (sin bytes: para pruebas de vistas, permisos y reglas)."""
    from django.utils import timezone

    fields: dict[str, Any] = {
        "org": world.org,
        "account": account,
        "folder_role": "inbox",
        "uid": MailMessage.objects.filter(account=account).count() + 1,
        "uidvalidity": 1,
        "from_address": "ana@interventoria.com",
        "subject": "Solicitud de información",
        "outcome": "inbox",
        "reason": "none",
        "received_at": timezone.now(),
    }
    fields.update(values)
    return MailMessage.objects.create(**fields)


__all__ = [
    "KEY",
    "OLD_KEY",
    "PASSWORD",
    "SINCE",
    "TODAY",
    "MailWorld",
    "inbox_message",
    "mail_world",
    "make_account",
    "with_mail_settings",
]
```

- [ ] **Step 2: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_models.py`:

```python
"""Correspondencia C2, spec 1: las restricciones de la BD (CHECK y UNIQUE) y el usuario de
servicio."""

from __future__ import annotations

import unittest
from typing import Any

from django.contrib.auth.backends import ModelBackend
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from suno.core.models import AppUser, MailFolderCursor, MailMessage, MailRule, Membership
from suno.core.scoping import MAIL_INGEST_NAME, mail_ingest_user
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .mail_factories import inbox_message, mail_world, make_account, with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class MailConstraintTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()

    def rejects(self, function: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            function()

    def test_account(self) -> None:
        corr = self.w.corr
        self.rejects(lambda: make_account(corr))  # misma dirección en la organización
        self.rejects(lambda: make_account(corr, address="Mayus@Constructora.com"))
        self.rejects(lambda: make_account(corr, address="b@c.co", port=143))  # ssl con 143
        self.rejects(lambda: make_account(corr, address="c@c.co", security="none"))
        self.rejects(lambda: make_account(corr, address="d@c.co", status="otro"))
        make_account(corr, address="e@c.co", security="starttls", port=143)

    def test_cursor_is_one_per_folder(self) -> None:
        values = {
            "org": self.w.corr.org,
            "account": self.w.account,
            "role": "inbox",
            "name": "INBOX",
        }
        MailFolderCursor.objects.create(**values)
        self.rejects(lambda: MailFolderCursor.objects.create(**values))

    def test_rule_needs_a_condition_and_a_unique_priority(self) -> None:
        corr = self.w.corr
        base: dict[str, Any] = {
            "org": corr.org, "name": "R", "project": corr.project, "type": corr.oficio,
            "action": "file", "created_by": corr.admin,
        }  # fmt: skip
        self.rejects(lambda: MailRule.objects.create(priority=1, **base))
        MailRule.objects.create(priority=1, subject_terms=["acta"], **base)
        MailRule.objects.create(priority=2, party_domain="x.co", **base)
        self.rejects(lambda: MailRule.objects.create(priority=3, party_email="Ana@X.co", **base))
        # La prioridad única es diferida: se comprueba al confirmar.
        with self.assertRaises(IntegrityError), transaction.atomic():
            MailRule.objects.create(priority=1, party_domain="y.co", **base)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_message(self) -> None:
        corr, account = self.w.corr, self.w.account
        first = inbox_message(corr, account, message_id="<a@x>", sha256="a" * 64)
        self.rejects(lambda: inbox_message(corr, account, uid=first.uid))  # mismo UID
        self.rejects(lambda: inbox_message(corr, account, message_id="<a@x>"))
        self.rejects(lambda: inbox_message(corr, account, sha256="a" * 64))
        self.rejects(lambda: inbox_message(corr, account, sha256="no-hex"))
        self.rejects(lambda: inbox_message(corr, account, outcome="filed"))  # sin comunicación
        self.rejects(lambda: inbox_message(corr, account, outcome="discarded"))  # sin motivo
        self.rejects(
            lambda: inbox_message(
                corr, account, outcome="discarded", discarded_by=corr.admin,
                discarded_at=first.received_at, discard_reason="no",
            )
        )  # fmt: skip
        self.rejects(lambda: inbox_message(corr, account, reason="otra"))
        inbox_message(
            corr, account, outcome="discarded", discarded_by=corr.admin,
            discarded_at=first.received_at, discard_reason="Publicidad",
        )  # fmt: skip
        inbox_message(corr, account, outcome="too_large")
        self.assertEqual(MailMessage.objects.count(), 3)


@skip_without_db
class IngestUserTests(TestCase):
    def test_one_per_organization_without_login_or_membership(self) -> None:
        with_mail_settings(self)
        world = mail_world()
        user = mail_ingest_user(world.corr.org.pk)
        self.assertEqual(mail_ingest_user(world.corr.org.pk), user)
        self.assertEqual(str(user), MAIL_INGEST_NAME)
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(Membership.objects.filter(user=user).exists())
        self.assertFalse(ModelBackend().user_can_authenticate(user))
        other = mail_world("Otra").corr.org
        self.assertNotEqual(mail_ingest_user(other.pk), user)
        self.assertEqual(AppUser.objects.filter(display_name=MAIL_INGEST_NAME).count(), 2)
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_models.py`
Expected: FAIL con `ImportError: cannot import name 'MailAccount' from 'suno.core.models'`.

- [ ] **Step 4: Los modelos**

`server/suno/core/models/mail.py`:

```python
"""Correspondencia, pieza C2 (spec 1): cuentas de correo, puntos de lectura por carpeta, correos
leídos por la ingesta y reglas de clasificación.

- La contraseña de una cuenta va cifrada en `MailAccount.secret` (`correspondence.mail_secrets`)
  y no sale nunca: ni en vistas, ni en el Admin, ni en la auditoría.
- Un `MailMessage` no se borra: el descarte guarda quién, cuándo y por qué.
- La unicidad de `MailMessage` por `(organización, Message-ID)` hace que la deduplicación sea
  segura con dos cuentas leyendo a la vez el mismo correo (⚑D5).
- `MailRule.priority` es única por organización y **diferida**: así se intercambian dos
  prioridades dentro de una transacción (⚑D19).
"""

from __future__ import annotations

import uuid

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length, Lower
from django.db.models.lookups import GreaterThanOrEqual

from .base import OrgScopedModel


class MailProvider(models.TextChoices):
    HOSTINGER = "hostinger", "Hostinger"
    GMAIL = "gmail", "Gmail"
    WORKSPACE = "workspace", "Google Workspace"
    OTHER = "other", "Otro servidor IMAP"


class MailSecurity(models.TextChoices):
    SSL = "ssl", "TLS (puerto 993)"
    STARTTLS = "starttls", "STARTTLS obligatorio (puerto 143)"


class MailMode(models.TextChoices):
    DEDICATED = "dedicated", "Dedicada: entra todo"
    PERSONAL = "personal", "Personal: solo lo del directorio, hilos y reglas"


class MailAccountStatus(models.TextChoices):
    ACTIVE = "active", "Activa"
    ERROR = "error", "Con error"
    PAUSED = "paused", "En pausa"
    DISABLED = "disabled", "Desactivada"


class MailFolderRole(models.TextChoices):
    INBOX = "inbox", "Recibidos"
    SENT = "sent", "Enviados"


class MailOutcome(models.TextChoices):
    FILED = "filed", "Radicado"
    INBOX = "inbox", "Por clasificar"
    DISCARDED = "discarded", "Descartado"
    TOO_LARGE = "too_large", "Demasiado grande"


class MailReason(models.TextChoices):
    THREAD = "thread", "Hilo"
    RESERVED_NUMBER = "reserved_number", "Radicado reservado"
    RULE = "rule", "Regla"
    DEFAULT_PROJECT = "default_project", "Obra por defecto"
    NONE = "none", "Sin coincidencia"
    UNREADABLE = "unreadable", "No se pudo leer"


class RuleFolder(models.TextChoices):
    INBOX = "inbox", "Recibidos"
    SENT = "sent", "Enviados"
    ANY = "any", "Las dos"


class RuleAction(models.TextChoices):
    FILE = "file", "Radicar sola"
    INBOX = "inbox", "Mandar a «Por clasificar»"


def _author(verbose: str, *, null: bool = False) -> models.ForeignKey:
    return models.ForeignKey(
        "core.AppUser",
        null=null,
        blank=null,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=verbose,
    )


class MailAccount(OrgScopedModel):
    """Una cuenta de correo de la organización (spec 1.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    address = models.EmailField(verbose_name="correo")
    provider = models.CharField(
        max_length=12, choices=MailProvider.choices, verbose_name="proveedor"
    )
    host = models.CharField(max_length=253, verbose_name="servidor IMAP")
    port = models.PositiveSmallIntegerField(default=993, verbose_name="puerto")
    security = models.CharField(
        max_length=10, choices=MailSecurity.choices, default=MailSecurity.SSL
    )
    username = models.CharField(max_length=254, verbose_name="usuario")
    #: Contraseña cifrada (`mail_secrets.encrypt_secret`). Vacía: no hay contraseña guardada
    #: (por ejemplo, tras desactivar la cuenta, ⚑D12).
    secret = models.BinaryField(default=b"", editable=False)
    mode = models.CharField(max_length=10, choices=MailMode.choices, verbose_name="modo")
    default_project = models.ForeignKey(
        "core.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="obra por defecto",
    )
    since = models.DateField(verbose_name="leer desde")
    #: Nombre de la carpeta de enviados que elige el gestor si el servidor no marca `\Sent`.
    sent_folder = models.CharField(max_length=300, blank=True, verbose_name="carpeta de enviados")
    status = models.CharField(
        max_length=10, choices=MailAccountStatus.choices, default=MailAccountStatus.ACTIVE
    )
    last_error = models.CharField(max_length=300, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    #: Inicio de la racha de fallos (spec 2): a las 24 h la cuenta pasa a pausa.
    error_since = models.DateTimeField(null=True, blank=True)
    #: Fallos seguidos (espera creciente) y, de ellos, de autenticación (⚑D10).
    failure_count = models.PositiveSmallIntegerField(default=0)
    auth_failure_count = models.PositiveSmallIntegerField(default=0)
    #: Antes de esta hora el periódico no la lee (espera tras un fallo).
    next_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    #: Arriendo de la lectura (⚑D4): una cuenta la lee un solo proceso a la vez.
    sync_lease_owner = models.CharField(max_length=64, blank=True)
    sync_lease_until = models.DateTimeField(null=True, blank=True)
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mail_account"
        ordering = ["address"]
        verbose_name = "cuenta de correo"
        verbose_name_plural = "cuentas de correo"
        constraints = [
            models.UniqueConstraint(fields=["org", "address"], name="mail_account_org_address_uq"),
            models.CheckConstraint(
                condition=Q(address=Lower("address")), name="mail_account_address_lower"
            ),
            models.CheckConstraint(
                condition=Q(security="ssl", port=993) | Q(security="starttls", port=143),
                name="mail_account_port_security",
            ),
            models.CheckConstraint(
                condition=Q(provider__in=["hostinger", "gmail", "workspace", "other"]),
                name="mail_account_provider",
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["dedicated", "personal"]), name="mail_account_mode"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "error", "paused", "disabled"]),
                name="mail_account_status",
            ),
        ]

    def __str__(self) -> str:
        return self.address


class MailFolderCursor(OrgScopedModel):
    """Hasta dónde se leyó una carpeta (spec 1.2)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="cursors")
    role = models.CharField(max_length=5, choices=MailFolderRole.choices)
    #: Nombre real en el servidor (UTF-7 modificado, tal como lo da `LIST`).
    name = models.CharField(max_length=300)
    uidvalidity = models.BigIntegerField(null=True, blank=True)
    last_uid = models.BigIntegerField(default=0)

    class Meta:
        db_table = "mail_folder_cursor"
        constraints = [
            models.UniqueConstraint(fields=["account", "role"], name="mail_cursor_account_role_uq"),
            models.CheckConstraint(condition=Q(last_uid__gte=0), name="mail_cursor_last_uid"),
        ]


class MailRule(OrgScopedModel):
    """Regla de clasificación (spec 1.4). Las condiciones llenas se combinan con Y."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, verbose_name="nombre")
    priority = models.PositiveSmallIntegerField(verbose_name="prioridad")
    is_active = models.BooleanField(default=True, verbose_name="activa")
    account = models.ForeignKey(
        MailAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="rules",
        verbose_name="cuenta",
    )
    folder = models.CharField(max_length=5, choices=RuleFolder.choices, default=RuleFolder.ANY)
    party_email = models.EmailField(blank=True, verbose_name="correo de la parte")
    party_domain = models.CharField(max_length=253, blank=True, verbose_name="dominio")
    party_entity = models.ForeignKey(
        "core.CorrespondenceEntity",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="entidad",
    )
    subject_terms = ArrayField(
        models.CharField(max_length=120), default=list, blank=True, verbose_name="asunto"
    )
    project = models.ForeignKey(
        "core.Project", on_delete=models.PROTECT, related_name="+", verbose_name="obra"
    )
    type = models.ForeignKey(
        "core.CommunicationType", on_delete=models.PROTECT, related_name="+", verbose_name="tipo"
    )
    requires_response = models.BooleanField(
        null=True, blank=True, verbose_name="requiere respuesta"
    )
    action = models.CharField(max_length=5, choices=RuleAction.choices, verbose_name="acción")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mail_rule"
        ordering = ["priority"]
        verbose_name = "regla de clasificación"
        verbose_name_plural = "reglas de clasificación"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "priority"],
                name="mail_rule_org_priority_uq",
                deferrable=models.Deferrable.DEFERRED,
            ),
            models.CheckConstraint(condition=Q(priority__gte=1), name="mail_rule_priority"),
            models.CheckConstraint(
                condition=~Q(party_email="")
                | ~Q(party_domain="")
                | Q(party_entity__isnull=False)
                | ~Q(subject_terms=[]),
                name="mail_rule_has_condition",
            ),
            models.CheckConstraint(
                condition=Q(party_email=Lower("party_email"))
                & Q(party_domain=Lower("party_domain")),
                name="mail_rule_party_lower",
            ),
            models.CheckConstraint(
                condition=Q(folder__in=["inbox", "sent", "any"]), name="mail_rule_folder"
            ),
            models.CheckConstraint(
                condition=Q(action__in=["file", "inbox"]), name="mail_rule_action"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class MailMessage(OrgScopedModel):
    """Un correo que leyó la ingesta (spec 1.3). Lo ignorado en modo personal no crea fila."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(MailAccount, on_delete=models.PROTECT, related_name="messages")
    folder_role = models.CharField(max_length=5, choices=MailFolderRole.choices)
    uid = models.BigIntegerField()
    uidvalidity = models.BigIntegerField()
    message_id = models.CharField(max_length=998, blank=True)
    #: Huella del `.eml`; vacía si no se descargó (demasiado grande).
    sha256 = models.CharField(max_length=64, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    blob = models.ForeignKey(
        "core.Blob", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    #: Original y anexos ya registrados como `Blob` (`StagedFile.as_list()`), para radicar desde
    #: la bandeja sin volver a leer el almacén (⚑D16).
    files = models.JSONField(default=list, blank=True)
    from_address = models.CharField(max_length=254, blank=True)
    from_name = models.CharField(max_length=200, blank=True)
    to_addresses = ArrayField(models.CharField(max_length=254), default=list, blank=True)
    cc_addresses = ArrayField(models.CharField(max_length=254), default=list, blank=True)
    subject = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    #: Resumen en texto plano (el lector de C1, máx. 5000); nunca HTML.
    body = models.TextField(blank=True)
    outcome = models.CharField(max_length=10, choices=MailOutcome.choices)
    reason = models.CharField(max_length=16, choices=MailReason.choices)
    #: Por qué no se radicó solo (falla de validación, hilo ambiguo…), para la bandeja.
    note = models.CharField(max_length=300, blank=True)
    rule = models.ForeignKey(
        MailRule, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proposed_project = models.ForeignKey(
        "core.Project", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proposed_type = models.ForeignKey(
        "core.CommunicationType", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proposed_entity = models.ForeignKey(
        "core.CorrespondenceEntity",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    communication = models.ForeignKey(
        "core.Communication",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mail_messages",
    )
    filed_by = _author("radicó desde la bandeja", null=True)
    filed_at = models.DateTimeField(null=True, blank=True)
    discarded_by = _author("descartó", null=True)
    discarded_at = models.DateTimeField(null=True, blank=True)
    discard_reason = models.CharField(max_length=500, blank=True)
    received_at = models.DateTimeField(verbose_name="leído por SUNO")

    class Meta:
        db_table = "mail_message"
        ordering = ["-received_at"]
        verbose_name = "correo recibido"
        verbose_name_plural = "correos recibidos"
        constraints = [
            models.UniqueConstraint(
                fields=["account", "folder_role", "uidvalidity", "uid"],
                name="mail_message_uid_uq",
            ),
            models.UniqueConstraint(
                fields=["account", "sha256"],
                condition=~Q(sha256=""),
                name="mail_message_sha256_uq",
            ),
            models.UniqueConstraint(
                fields=["org", "message_id"],
                condition=~Q(message_id=""),
                name="mail_message_message_id_uq",
            ),
            models.CheckConstraint(
                condition=Q(outcome__in=["filed", "inbox", "discarded", "too_large"]),
                name="mail_message_outcome",
            ),
            models.CheckConstraint(
                condition=Q(
                    reason__in=[
                        "thread",
                        "reserved_number",
                        "rule",
                        "default_project",
                        "none",
                        "unreadable",
                    ]
                ),
                name="mail_message_reason",
            ),
            models.CheckConstraint(
                condition=Q(outcome="filed", communication__isnull=False)
                | (~Q(outcome="filed") & Q(communication__isnull=True)),
                name="mail_message_filed_has_communication",
            ),
            models.CheckConstraint(
                condition=Q(
                    ~Q(outcome="discarded"),
                    discarded_at__isnull=True,
                    discarded_by__isnull=True,
                    discard_reason="",
                )
                | Q(
                    GreaterThanOrEqual(Length("discard_reason"), 5),
                    outcome="discarded",
                    discarded_at__isnull=False,
                    discarded_by__isnull=False,
                ),
                name="mail_message_discard_ok",
            ),
            models.CheckConstraint(
                condition=~Q(outcome="too_large") | Q(blob__isnull=True, sha256=""),
                name="mail_message_too_large_no_blob",
            ),
            models.CheckConstraint(
                condition=Q(sha256="") | Q(sha256__regex=r"^[0-9a-f]{64}$"),
                name="mail_message_sha256_hex",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "outcome", "received_at"], name="mail_message_outcome_idx"),
            models.Index(
                fields=["org", "proposed_project"],
                condition=Q(outcome__in=["inbox", "too_large"]),
                name="mail_message_inbox_project_idx",
            ),
            models.Index(fields=["communication"], name="mail_message_communication_idx"),
        ]

    def __str__(self) -> str:
        return self.subject or self.message_id or str(self.pk)
```

En `server/suno/core/models/__init__.py` (docstring, import y `__all__`; `ruff check --fix` ordena `__all__` si hiciera falta):

```diff
--- a/server/suno/core/models/__init__.py
+++ b/server/suno/core/models/__init__.py
@@ -20,6 +20,7 @@ al del propio doc 08:
 - `labor`    — trabajadores, jornales, factor prestacional, asignaciones, planillas de tareo y
   nómina importada (costos, pieza 6d).
 - `correspondence` — directorio, tipos, comunicaciones y soportes (correspondencia, pieza C1).
+- `mail`     — cuentas de correo, cursores, correos leídos y reglas (correspondencia, pieza C2).
 
 Todos los modelos se reexportan aquí para que `from suno.core.models
 import Record` funcione igual que con un `models.py` plano.
@@ -160,6 +161,21 @@ from .labor import (
 )
 from .layer import ReferenceLayer
 from .location import MAX_LEVELS, LocationLevel, LocationNode
+from .mail import (
+    MailAccount,
+    MailAccountStatus,
+    MailFolderCursor,
+    MailFolderRole,
+    MailMessage,
+    MailMode,
+    MailOutcome,
+    MailProvider,
+    MailReason,
+    MailRule,
+    MailSecurity,
+    RuleAction,
+    RuleFolder,
+)
 from .maintenance import (
     OPEN_ORDER_STATUSES,
     MaintenancePlan,
@@ -224,6 +240,19 @@ from .transport import (
 __all__ = [
     "BLOB_MIME_CHOICES",
     "OCTET_STREAM",
+    "MailAccount",
+    "MailAccountStatus",
+    "MailFolderCursor",
+    "MailFolderRole",
+    "MailMessage",
+    "MailMode",
+    "MailOutcome",
+    "MailProvider",
+    "MailReason",
+    "MailRule",
+    "MailSecurity",
+    "RuleAction",
+    "RuleFolder",
     "Communication",
     "CommunicationFile",
     "CommunicationFormToken",
```

- [ ] **Step 5: Generar la migración**

Run: `RUN --cmd "python manage.py makemigrations core --name mail_ingest"`
Expected: `Migrations for 'core': suno/core/migrations/0036_mail_ingest.py` con `Create model MailAccount`, `MailRule`, `MailMessage`, `MailFolderCursor` y sus restricciones. Es reversible tal cual (solo `CreateModel` y restricciones; sin `RunPython`). Debe quedar igual a:

```python
# Generated by Django 5.2.20 on 2026-12-12 06:15

import django.contrib.postgres.fields
import django.db.models.constraints
import django.db.models.deletion
import django.db.models.functions.text
import django.db.models.lookups
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0035_correspondence'),
    ]

    operations = [
        migrations.CreateModel(
            name='MailAccount',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('address', models.EmailField(max_length=254, verbose_name='correo')),
                ('provider', models.CharField(choices=[('hostinger', 'Hostinger'), ('gmail', 'Gmail'), ('workspace', 'Google Workspace'), ('other', 'Otro servidor IMAP')], max_length=12, verbose_name='proveedor')),
                ('host', models.CharField(max_length=253, verbose_name='servidor IMAP')),
                ('port', models.PositiveSmallIntegerField(default=993, verbose_name='puerto')),
                ('security', models.CharField(choices=[('ssl', 'TLS (puerto 993)'), ('starttls', 'STARTTLS obligatorio (puerto 143)')], default='ssl', max_length=10)),
                ('username', models.CharField(max_length=254, verbose_name='usuario')),
                ('secret', models.BinaryField(default=b'')),
                ('mode', models.CharField(choices=[('dedicated', 'Dedicada: entra todo'), ('personal', 'Personal: solo lo del directorio, hilos y reglas')], max_length=10, verbose_name='modo')),
                ('since', models.DateField(verbose_name='leer desde')),
                ('sent_folder', models.CharField(blank=True, max_length=300, verbose_name='carpeta de enviados')),
                ('status', models.CharField(choices=[('active', 'Activa'), ('error', 'Con error'), ('paused', 'En pausa'), ('disabled', 'Desactivada')], default='active', max_length=10)),
                ('last_error', models.CharField(blank=True, max_length=300)),
                ('last_error_at', models.DateTimeField(blank=True, null=True)),
                ('error_since', models.DateTimeField(blank=True, null=True)),
                ('failure_count', models.PositiveSmallIntegerField(default=0)),
                ('auth_failure_count', models.PositiveSmallIntegerField(default=0)),
                ('next_sync_at', models.DateTimeField(blank=True, null=True)),
                ('last_sync_at', models.DateTimeField(blank=True, null=True)),
                ('sync_lease_owner', models.CharField(blank=True, max_length=64)),
                ('sync_lease_until', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='creó')),
                ('default_project', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.project', verbose_name='obra por defecto')),
                ('org', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='%(class)ss', to='core.organization', verbose_name='organización')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='editó')),
            ],
            options={
                'verbose_name': 'cuenta de correo',
                'verbose_name_plural': 'cuentas de correo',
                'db_table': 'mail_account',
                'ordering': ['address'],
            },
        ),
        migrations.CreateModel(
            name='MailFolderCursor',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('role', models.CharField(choices=[('inbox', 'Recibidos'), ('sent', 'Enviados')], max_length=5)),
                ('name', models.CharField(max_length=300)),
                ('uidvalidity', models.BigIntegerField(blank=True, null=True)),
                ('last_uid', models.BigIntegerField(default=0)),
                ('account', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='cursors', to='core.mailaccount')),
                ('org', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='%(class)ss', to='core.organization', verbose_name='organización')),
            ],
            options={
                'db_table': 'mail_folder_cursor',
            },
        ),
        migrations.CreateModel(
            name='MailRule',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('name', models.CharField(max_length=120, verbose_name='nombre')),
                ('priority', models.PositiveSmallIntegerField(verbose_name='prioridad')),
                ('is_active', models.BooleanField(default=True, verbose_name='activa')),
                ('folder', models.CharField(choices=[('inbox', 'Recibidos'), ('sent', 'Enviados'), ('any', 'Las dos')], default='any', max_length=5)),
                ('party_email', models.EmailField(blank=True, max_length=254, verbose_name='correo de la parte')),
                ('party_domain', models.CharField(blank=True, max_length=253, verbose_name='dominio')),
                ('subject_terms', django.contrib.postgres.fields.ArrayField(base_field=models.CharField(max_length=120), blank=True, default=list, size=None, verbose_name='asunto')),
                ('requires_response', models.BooleanField(blank=True, null=True, verbose_name='requiere respuesta')),
                ('action', models.CharField(choices=[('file', 'Radicar sola'), ('inbox', 'Mandar a «Por clasificar»')], max_length=5, verbose_name='acción')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('account', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='rules', to='core.mailaccount', verbose_name='cuenta')),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='creó')),
                ('org', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='%(class)ss', to='core.organization', verbose_name='organización')),
                ('party_entity', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.correspondenceentity', verbose_name='entidad')),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.project', verbose_name='obra')),
                ('type', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.communicationtype', verbose_name='tipo')),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='editó')),
            ],
            options={
                'verbose_name': 'regla de clasificación',
                'verbose_name_plural': 'reglas de clasificación',
                'db_table': 'mail_rule',
                'ordering': ['priority'],
            },
        ),
        migrations.CreateModel(
            name='MailMessage',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('folder_role', models.CharField(choices=[('inbox', 'Recibidos'), ('sent', 'Enviados')], max_length=5)),
                ('uid', models.BigIntegerField()),
                ('uidvalidity', models.BigIntegerField()),
                ('message_id', models.CharField(blank=True, max_length=998)),
                ('sha256', models.CharField(blank=True, max_length=64)),
                ('size', models.PositiveBigIntegerField(default=0)),
                ('files', models.JSONField(blank=True, default=list)),
                ('from_address', models.CharField(blank=True, max_length=254)),
                ('from_name', models.CharField(blank=True, max_length=200)),
                ('to_addresses', django.contrib.postgres.fields.ArrayField(base_field=models.CharField(max_length=254), blank=True, default=list, size=None)),
                ('cc_addresses', django.contrib.postgres.fields.ArrayField(base_field=models.CharField(max_length=254), blank=True, default=list, size=None)),
                ('subject', models.CharField(blank=True, max_length=300)),
                ('sent_at', models.DateTimeField(blank=True, null=True)),
                ('body', models.TextField(blank=True)),
                ('outcome', models.CharField(choices=[('filed', 'Radicado'), ('inbox', 'Por clasificar'), ('discarded', 'Descartado'), ('too_large', 'Demasiado grande')], max_length=10)),
                ('reason', models.CharField(choices=[('thread', 'Hilo'), ('reserved_number', 'Radicado reservado'), ('rule', 'Regla'), ('default_project', 'Obra por defecto'), ('none', 'Sin coincidencia'), ('unreadable', 'No se pudo leer')], max_length=16)),
                ('note', models.CharField(blank=True, max_length=300)),
                ('filed_at', models.DateTimeField(blank=True, null=True)),
                ('discarded_at', models.DateTimeField(blank=True, null=True)),
                ('discard_reason', models.CharField(blank=True, max_length=500)),
                ('received_at', models.DateTimeField(verbose_name='leído por SUNO')),
                ('account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='messages', to='core.mailaccount')),
                ('blob', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.blob')),
                ('communication', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='mail_messages', to='core.communication')),
                ('discarded_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='descartó')),
                ('filed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL, verbose_name='radicó desde la bandeja')),
                ('org', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='%(class)ss', to='core.organization', verbose_name='organización')),
                ('proposed_entity', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.correspondenceentity')),
                ('proposed_project', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.project')),
                ('proposed_type', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.communicationtype')),
                ('rule', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.mailrule')),
            ],
            options={
                'verbose_name': 'correo recibido',
                'verbose_name_plural': 'correos recibidos',
                'db_table': 'mail_message',
                'ordering': ['-received_at'],
            },
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.UniqueConstraint(fields=('org', 'address'), name='mail_account_org_address_uq'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('address', django.db.models.functions.text.Lower('address'))), name='mail_account_address_lower'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('port', 993), ('security', 'ssl')), models.Q(('port', 143), ('security', 'starttls')), _connector='OR'), name='mail_account_port_security'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('provider__in', ['hostinger', 'gmail', 'workspace', 'other'])), name='mail_account_provider'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('mode__in', ['dedicated', 'personal'])), name='mail_account_mode'),
        ),
        migrations.AddConstraint(
            model_name='mailaccount',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ['active', 'error', 'paused', 'disabled'])), name='mail_account_status'),
        ),
        migrations.AddConstraint(
            model_name='mailfoldercursor',
            constraint=models.UniqueConstraint(fields=('account', 'role'), name='mail_cursor_account_role_uq'),
        ),
        migrations.AddConstraint(
            model_name='mailfoldercursor',
            constraint=models.CheckConstraint(condition=models.Q(('last_uid__gte', 0)), name='mail_cursor_last_uid'),
        ),
        migrations.AddConstraint(
            model_name='mailrule',
            constraint=models.UniqueConstraint(deferrable=django.db.models.constraints.Deferrable['DEFERRED'], fields=('org', 'priority'), name='mail_rule_org_priority_uq'),
        ),
        migrations.AddConstraint(
            model_name='mailrule',
            constraint=models.CheckConstraint(condition=models.Q(('priority__gte', 1)), name='mail_rule_priority'),
        ),
        migrations.AddConstraint(
            model_name='mailrule',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('party_email', ''), _negated=True), models.Q(('party_domain', ''), _negated=True), ('party_entity__isnull', False), models.Q(('subject_terms', []), _negated=True), _connector='OR'), name='mail_rule_has_condition'),
        ),
        migrations.AddConstraint(
            model_name='mailrule',
            constraint=models.CheckConstraint(condition=models.Q(('party_email', django.db.models.functions.text.Lower('party_email')), ('party_domain', django.db.models.functions.text.Lower('party_domain'))), name='mail_rule_party_lower'),
        ),
        migrations.AddConstraint(
            model_name='mailrule',
            constraint=models.CheckConstraint(condition=models.Q(('folder__in', ['inbox', 'sent', 'any'])), name='mail_rule_folder'),
        ),
        migrations.AddConstraint(
            model_name='mailrule',
            constraint=models.CheckConstraint(condition=models.Q(('action__in', ['file', 'inbox'])), name='mail_rule_action'),
        ),
        migrations.AddIndex(
            model_name='mailmessage',
            index=models.Index(fields=['org', 'outcome', 'received_at'], name='mail_message_outcome_idx'),
        ),
        migrations.AddIndex(
            model_name='mailmessage',
            index=models.Index(condition=models.Q(('outcome__in', ['inbox', 'too_large'])), fields=['org', 'proposed_project'], name='mail_message_inbox_project_idx'),
        ),
        migrations.AddIndex(
            model_name='mailmessage',
            index=models.Index(fields=['communication'], name='mail_message_communication_idx'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.UniqueConstraint(fields=('account', 'folder_role', 'uidvalidity', 'uid'), name='mail_message_uid_uq'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.UniqueConstraint(condition=models.Q(('sha256', ''), _negated=True), fields=('account', 'sha256'), name='mail_message_sha256_uq'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.UniqueConstraint(condition=models.Q(('message_id', ''), _negated=True), fields=('org', 'message_id'), name='mail_message_message_id_uq'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(('outcome__in', ['filed', 'inbox', 'discarded', 'too_large'])), name='mail_message_outcome'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(('reason__in', ['thread', 'reserved_number', 'rule', 'default_project', 'none', 'unreadable'])), name='mail_message_reason'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('communication__isnull', False), ('outcome', 'filed')), models.Q(models.Q(('outcome', 'filed'), _negated=True), ('communication__isnull', True)), _connector='OR'), name='mail_message_filed_has_communication'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(models.Q(('outcome', 'discarded'), _negated=True), ('discard_reason', ''), ('discarded_at__isnull', True), ('discarded_by__isnull', True)), models.Q(django.db.models.lookups.GreaterThanOrEqual(django.db.models.functions.text.Length('discard_reason'), 5), ('discarded_at__isnull', False), ('discarded_by__isnull', False), ('outcome', 'discarded')), _connector='OR'), name='mail_message_discard_ok'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('outcome', 'too_large'), _negated=True), models.Q(('blob__isnull', True), ('sha256', '')), _connector='OR'), name='mail_message_too_large_no_blob'),
        ),
        migrations.AddConstraint(
            model_name='mailmessage',
            constraint=models.CheckConstraint(condition=models.Q(('sha256', ''), ('sha256__regex', '^[0-9a-f]{64}$'), _connector='OR'), name='mail_message_sha256_hex'),
        ),
    ]
```

- [ ] **Step 6: El usuario de servicio** (⚑D2)

En `server/suno/core/scoping.py`:

```diff
--- a/server/suno/core/scoping.py
+++ b/server/suno/core/scoping.py
@@ -28,7 +28,9 @@ que nadie se entere.
 
 from __future__ import annotations
 
-from django.db import models
+from uuid import UUID
+
+from django.db import IntegrityError, models, transaction
 from django.db.models import QuerySet
 
 from suno.core.context import RequestContext
@@ -40,9 +42,13 @@ __all__ = [
     "get_app_user",
     "get_organization",
     "lock_organization",
+    "mail_ingest_user",
     "scoped_qs",
 ]
 
+#: Nombre que ve el usuario como autor de lo que radica la ingesta de correo (C2).
+MAIL_INGEST_NAME = "Ingesta de correo"
+
 
 class NotOrgScopedError(TypeError):
     """El modelo pedido no tiene `org_id`, así que no puede scoparse.
@@ -151,3 +157,30 @@ def get_app_user(ctx: RequestContext) -> AppUser:
     accesor se llame.
     """
     return AppUser._default_manager.get(pk=ctx.user_id)
+
+
+def mail_ingest_user(org_id: UUID) -> AppUser:
+    """El usuario de servicio "Ingesta de correo" de la organización (correspondencia C2,
+    ⚑D2), creado la primera vez. Es el autor de lo que radica la ingesta: los `registered_by`,
+    `created_by` y el actor de la auditoría son FK `PROTECT` a `AppUser` y el UUID nulo de
+    `system_context` no es una fila.
+
+    Cuarta excepción documentada de este módulo: se busca por un nombre de usuario que solo
+    construye esta función (`suno-ingesta-correo-<org>`), sin contexto (lo usa el worker). **No
+    puede entrar**: `is_active = False` (Django lo rechaza en `authenticate`), contraseña
+    inutilizable y **sin membresía**, así que tampoco tiene roles ni aparece en "Usuarios y
+    accesos"."""
+    username = f"suno-ingesta-correo-{org_id.hex}"
+    manager = AppUser._default_manager
+    found = manager.filter(username=username).first()
+    if found is not None:
+        return found
+    user = AppUser(username=username, org_id=org_id, display_name=MAIL_INGEST_NAME, is_active=False)
+    user.set_unusable_password()
+    try:
+        with transaction.atomic():
+            user.save()
+    except IntegrityError:
+        # Otro proceso lo creó a la vez.
+        return manager.get(username=username)
+    return user
```

- [ ] **Step 7: Admin de solo lectura sin la contraseña**

En `server/suno/core/admin.py`:

```diff
--- a/server/suno/core/admin.py
+++ b/server/suno/core/admin.py
@@ -78,6 +78,9 @@ from suno.core.models import (
     FormTemplateVersion,
     Job,
     LocationNode,
+    MailAccount,
+    MailMessage,
+    MailRule,
     Membership,
     Organization,
     PeriodClose,
@@ -1036,3 +1039,26 @@ class CommunicationTypeAdmin(ReadOnlyAdmin):
 class CommunicationAdmin(ReadOnlyAdmin):
     list_display = ("filing_number", "project", "direction", "subject", "received_on", "org")
     list_filter = ("direction",)
+
+
+@admin.register(MailAccount)
+class MailAccountAdmin(ReadOnlyAdmin):
+    """Correspondencia C2: se gestiona en la web. La contraseña cifrada y el arriendo no se
+    muestran nunca (spec 4.1)."""
+
+    list_display = ("address", "provider", "mode", "status", "last_sync_at", "org")
+    list_filter = ("status", "provider", "mode")
+    exclude = ("secret", "sync_lease_owner", "sync_lease_until")
+
+
+@admin.register(MailRule)
+class MailRuleAdmin(ReadOnlyAdmin):
+    list_display = ("name", "priority", "is_active", "action", "project", "org")
+    list_filter = ("is_active", "action")
+
+
+@admin.register(MailMessage)
+class MailMessageAdmin(ReadOnlyAdmin):
+    list_display = ("subject", "account", "folder_role", "outcome", "reason", "received_at", "org")
+    list_filter = ("outcome", "reason", "folder_role")
+    exclude = ("body", "files")
```

- [ ] **Step 8: Correr las pruebas y las guardias de `core`**

Run: `RUN suno/correspondence/tests/test_mail_models.py suno/core/tests/test_models.py suno/core/tests/test_architecture.py suno/core/tests/test_scoping.py`
Expected: PASS (`test_mail_models.py`: 5 passed). `OrgIsolationSchemaTests` pasa porque las cuatro tablas heredan `OrgScopedModel`.

- [ ] **Step 9: LINT, `makemigrations --check` y commit**

Run: `RUN --cmd "python manage.py makemigrations --check --dry-run"` → `No changes detected`.

```bash
git add server/suno/core/models/mail.py server/suno/core/models/__init__.py server/suno/core/migrations/0036_mail_ingest.py server/suno/core/scoping.py server/suno/core/admin.py server/suno/correspondence/tests/mail_factories.py server/suno/correspondence/tests/test_mail_models.py
git commit -m "feat(correspondencia): cuentas, cursores, reglas y correos de la ingesta (migración 0036)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Políticas y códigos de auditoría

Spec 5: cuentas y reglas, el Gestor de toda la organización; la bandeja sin obra, alcance de organización; descartar, el Gestor (`reverse`) en la obra propuesta o en toda la organización.

**Files:**
- Modify: `server/suno/core/policies.py`, `server/suno/core/audit.py`
- Test: `server/suno/core/tests/test_policies.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/core/tests/test_policies.py` (registro y una prueba nueva al final de `CorrespondencePolicyTests`):

```diff
--- a/server/suno/core/tests/test_policies.py
+++ b/server/suno/core/tests/test_policies.py
@@ -453,6 +453,11 @@ class NoRoleGrantsNothingTests(SimpleTestCase):
             "can_read_correspondence_directory": ORG,
             "can_add_correspondence_contacts": ORG,
             "can_manage_correspondence_directory": ORG,
+            # Correspondencia C2: cuentas y reglas (organización) y la bandeja.
+            "can_manage_mail_ingest": ORG,
+            "can_read_unassigned_mail": ORG,
+            "can_discard_mail": project(),
+            "can_discard_unassigned_mail": ORG,
         }
 
     def test_registry_covers_every_policy_of_the_module(self) -> None:
@@ -908,3 +913,35 @@ class CorrespondencePolicyTests(SimpleTestCase):
         )
         self.assertFalse(policies.can_read_correspondence(actor, project()))
         self.assertFalse(policies.can_read_correspondence_directory(actor, ORG))
+
+    def test_mail_ingest(self) -> None:
+        """C2, spec 5: cuentas y reglas, el Gestor de toda la organización; la bandeja sin obra,
+        alcance de organización; descartar, el Gestor (en la obra o en toda la organización)."""
+        site = project()
+        cases = {
+            SectionRole.MANAGER: (True, True, True, True),
+            SectionRole.CONTRIBUTOR: (False, True, False, False),
+            SectionRole.VIEWER: (False, True, False, False),
+        }
+        for role, expected in cases.items():
+            actor = self.actor(role)
+            with self.subTest(role=role):
+                self.assertEqual(
+                    (
+                        policies.can_manage_mail_ingest(actor, ORG),
+                        policies.can_read_unassigned_mail(actor, ORG),
+                        policies.can_discard_mail(actor, site),
+                        policies.can_discard_unassigned_mail(actor, ORG),
+                    ),
+                    expected,
+                )
+        limited = self.actor(
+            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
+        )
+        self.assertFalse(policies.can_manage_mail_ingest(limited, ORG))
+        self.assertFalse(policies.can_read_unassigned_mail(limited, ORG))
+        self.assertTrue(policies.can_discard_mail(limited, site))
+        self.assertFalse(policies.can_discard_mail(limited, project()))
+        self.assertFalse(policies.can_discard_unassigned_mail(limited, ORG))
+        with self.assertRaises(policies.PolicyDenied):
+            policies.check_manage_mail_ingest(self.actor(SectionRole.CONTRIBUTOR), ORG)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/core/tests/test_policies.py`
Expected: FAIL: `test_registry_covers_every_policy_of_the_module` y `test_mail_ingest` (`AttributeError: module 'suno.core.policies' has no attribute 'can_manage_mail_ingest'`).

- [ ] **Step 3: Implementar**

En `server/suno/core/policies.py`:

```diff
--- a/server/suno/core/policies.py
+++ b/server/suno/core/policies.py
@@ -62,6 +62,10 @@ __all__ = [
     "can_manage_correspondence_terms",
     "can_read_correspondence",
     "can_read_correspondence_directory",
+    "can_discard_mail",
+    "can_discard_unassigned_mail",
+    "can_manage_mail_ingest",
+    "can_read_unassigned_mail",
     "can_update_correspondence",
     "can_void_correspondence",
     "check_add_correspondence_contacts",
@@ -73,6 +77,10 @@ __all__ = [
     "check_manage_correspondence_terms",
     "check_read_correspondence",
     "check_read_correspondence_directory",
+    "check_discard_mail",
+    "check_discard_unassigned_mail",
+    "check_manage_mail_ingest",
+    "check_read_unassigned_mail",
     "check_update_correspondence",
     "check_void_correspondence",
     "can_manage_labor_registry",
@@ -852,6 +860,33 @@ def can_manage_correspondence_directory(ctx: RequestContext, org_id: UUID) -> bo
     ) and user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.DELETE)
 
 
+# Correspondencia C2 (spec 5): cuentas de correo, reglas y la bandeja "Por clasificar". Un correo
+# con obra propuesta lo ve quien lee la correspondencia de esa obra (`can_read_correspondence`) y
+# lo radica quien radica en la obra elegida (`can_create_correspondence`).
+
+
+def can_manage_mail_ingest(ctx: RequestContext, org_id: UUID) -> bool:
+    """Crear, editar, probar, pausar, reanudar y desactivar cuentas, cambiar su contraseña y
+    gestionar las reglas: el Gestor de toda la organización (igual que el directorio)."""
+    return can_manage_correspondence_directory(ctx, org_id)
+
+
+def can_read_unassigned_mail(ctx: RequestContext, org_id: UUID) -> bool:
+    """Ver un correo de la bandeja sin obra propuesta: `read` con alcance de toda la
+    organización."""
+    return user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.READ)
+
+
+def can_discard_mail(ctx: RequestContext, project: ProjectResource) -> bool:
+    """Descartar un correo que propone esa obra: el Gestor en la obra (`reverse`, como anular)."""
+    return _correspondence(ctx, project.org_id, project.id, Capability.REVERSE)
+
+
+def can_discard_unassigned_mail(ctx: RequestContext, org_id: UUID) -> bool:
+    """Descartar un correo sin obra propuesta: el Gestor de toda la organización."""
+    return user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.REVERSE)
+
+
 def check_read_record(ctx: RequestContext, record: OrgScopedResource) -> None:
     if not can_read_record(ctx, record):
         raise _denial(ctx, record.org_id)
@@ -1150,3 +1185,23 @@ def check_add_correspondence_contacts(ctx: RequestContext, org_id: UUID) -> None
 def check_manage_correspondence_directory(ctx: RequestContext, org_id: UUID) -> None:
     if not can_manage_correspondence_directory(ctx, org_id):
         raise _denial(ctx, org_id)
+
+
+def check_manage_mail_ingest(ctx: RequestContext, org_id: UUID) -> None:
+    if not can_manage_mail_ingest(ctx, org_id):
+        raise _denial(ctx, org_id)
+
+
+def check_read_unassigned_mail(ctx: RequestContext, org_id: UUID) -> None:
+    if not can_read_unassigned_mail(ctx, org_id):
+        raise _denial(ctx, org_id)
+
+
+def check_discard_mail(ctx: RequestContext, project: ProjectResource) -> None:
+    if not can_discard_mail(ctx, project):
+        raise _denial(ctx, project.org_id)
+
+
+def check_discard_unassigned_mail(ctx: RequestContext, org_id: UUID) -> None:
+    if not can_discard_unassigned_mail(ctx, org_id):
+        raise _denial(ctx, org_id)
```

En `server/suno/core/audit.py`:

```diff
--- a/server/suno/core/audit.py
+++ b/server/suno/core/audit.py
@@ -262,6 +262,19 @@ class AuditAction:
     CORRESPONDENCE_CONTACT_UPDATED = "correspondence_contact.updated"
     COMMUNICATION_TYPE_CREATED = "communication_type.created"
     COMMUNICATION_TYPE_UPDATED = "communication_type.updated"
+    # Correspondencia (pieza C2): ingesta de correo. Lo que radica la ingesta usa los códigos de
+    # C1 (`communication.registered`, `communication.original_added`) con `source = mail`.
+    MAIL_ACCOUNT_CREATED = "mail_account.created"
+    MAIL_ACCOUNT_UPDATED = "mail_account.updated"
+    MAIL_ACCOUNT_CREDENTIAL_CHANGED = "mail_account.credential_changed"
+    MAIL_ACCOUNT_STATUS_CHANGED = "mail_account.status_changed"
+    MAIL_ACCOUNT_SYNC_REQUESTED = "mail_account.sync_requested"
+    MAIL_ACCOUNT_KEYS_ROTATED = "mail_account.keys_rotated"
+    MAIL_RULE_CREATED = "mail_rule.created"
+    MAIL_RULE_UPDATED = "mail_rule.updated"
+    MAIL_RULE_MOVED = "mail_rule.moved"
+    MAIL_MESSAGE_FILED = "mail_message.filed"
+    MAIL_MESSAGE_DISCARDED = "mail_message.discarded"
 
 
 def hash_ip(ip: str | None) -> str | None:
```

- [ ] **Step 4: Correrlas**

Run: `RUN suno/core/tests/test_policies.py`
Expected: PASS.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/core/policies.py server/suno/core/audit.py server/suno/core/tests/test_policies.py
git commit -m "feat(correspondencia): políticas y auditoría de la ingesta de correo (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Radicación de C1 para la ingesta y para la bandeja

Spec 3 "Al radicar automáticamente" y 1.3 ("al radicar desde la bandeja, el `.eml` y sus anexos pasan a `CommunicationFile` reutilizando el mismo `Blob`"), con ⚑D3, ⚑D6 y ⚑D16. El registro de C1 se parte en `_create` (dentro de la transacción de quien llama) y tres entradas: `register_communication` (C1, con política y token, que ahora puede traer el correo de la bandeja), `file_from_mail` y `attach_mail_original` (la ingesta, sin política). `files.stage_email` sube el `.eml` leído por IMAP y sus anexos.

**Files:**
- Modify: `server/suno/correspondence/files.py`, `server/suno/correspondence/services.py`
- Test: `server/suno/correspondence/tests/test_mail_services.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_services.py`:

```python
"""Correspondencia C2: los servicios de C1 que usa la ingesta (`file_from_mail`,
`attach_mail_original`) y el token del formulario que trae un correo de la bandeja."""

from __future__ import annotations

import unittest

from django.db import transaction
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import AuditEvent, Communication, CommunicationFile
from suno.core.scoping import mail_ingest_user
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.files import stage_email
from suno.correspondence.services import (
    attach_mail_original,
    file_from_mail,
    register_communication,
)

from .factories import data, outbound, register
from .mail_factories import inbox_message, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

EXTRA = {"source": "mail", "reason": "rule"}


@skip_without_db
class MailServiceTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        user = mail_ingest_user(self.c.org.pk)
        self.ctx = RequestContext(user_id=user.pk, org_id=self.c.org.pk, roles=frozenset())
        self.staged = stage_email(eml(), None)

    def test_file_from_mail_without_policy_with_the_mail_in_the_audit(self) -> None:
        # El contexto de la ingesta no tiene roles: `register_communication` lo rechazaría.
        self.assertFalse(self.ctx.roles)
        communication = file_from_mail(
            self.ctx, self.c.project, data(self.c), self.staged, message_id="<m@x>", extra=EXTRA
        )
        self.assertEqual(
            (communication.filing_number, communication.message_id), ("OB-1-E-2026-0001", "<m@x>")
        )
        self.assertEqual(communication.registered_by_id, self.ctx.user_id)
        self.assertTrue(
            CommunicationFile.objects.filter(communication=communication, role="original").exists()
        )
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual((event.metadata["source"], event.actor_id), ("mail", self.ctx.user_id))

    def test_a_rejection_leaves_nothing(self) -> None:
        with transaction.atomic(), self.assertRaises(CorrespondenceRejected):
            file_from_mail(
                self.ctx, self.c.project, data(self.c, sender_entity_id=None), self.staged,
                message_id="", extra=EXTRA,
            )  # fmt: skip
        self.assertFalse(Communication.objects.exists())

    def test_attach_mail_original_only_to_an_outbound_without_one(self) -> None:
        reserved = register(self.c, outbound(self.c))
        attach_mail_original(self.ctx, self.c.project, reserved.pk, self.staged, extra=EXTRA)
        self.assertTrue(
            CommunicationFile.objects.filter(communication=reserved, role="original").exists()
        )
        with self.assertRaises(CorrespondenceRejected):
            attach_mail_original(self.ctx, self.c.project, reserved.pk, self.staged, extra=EXTRA)
        inbound = register(self.c, data(self.c))
        with self.assertRaises(CorrespondenceRejected):
            attach_mail_original(self.ctx, self.c.project, inbound.pk, self.staged, extra=EXTRA)

    def test_the_form_token_carries_the_inbox_message(self) -> None:
        message = inbox_message(self.c, self.w.account)
        admin = self.c.ctx()
        token = files.sign_upload(admin, self.c.project, self.staged, mail_message=str(message.pk))
        self.assertEqual(
            files.load_upload(admin, self.c.project, token).mail_message, str(message.pk)
        )
        communication = register_communication(admin, self.c.project, data(self.c), token)
        message.refresh_from_db()
        self.assertEqual((message.outcome, message.communication_id), ("filed", communication.pk))
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.metadata["mail_message"], str(message.pk))
        # Un token sin correo sigue siendo el de C1.
        plain = files.sign_upload(admin, self.c.project)
        self.assertEqual(files.load_upload(admin, self.c.project, plain).mail_message, "")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_services.py`
Expected: FAIL con `ImportError: cannot import name 'stage_email'`.

- [ ] **Step 3: `files.py`**

```diff
--- a/server/suno/correspondence/files.py
+++ b/server/suno/correspondence/files.py
@@ -62,6 +62,7 @@ __all__ = [
     "original_kind",
     "register_staged",
     "sign_upload",
+    "stage_email",
     "stage_original",
     "verify_staged",
 ]
@@ -128,6 +129,8 @@ class UploadToken:
     nonce: str
     files: tuple[StagedFile, ...]
     message_id: str
+    #: C2: el `MailMessage` de la bandeja que se está radicando ("" si no viene de ella).
+    mail_message: str = ""
 
 
 def _read(upload: Upload, limit: int) -> bytes:
@@ -177,6 +180,34 @@ def _stage(data: bytes, *, role: str, name: str, content_type: str, store: BlobS
     )
 
 
+def stage_email(
+    data: bytes, parsed: ParsedEmail | None, *, store: BlobStore | None = None
+) -> tuple[StagedFile, ...]:
+    """C2: el `.eml` leído por IMAP (y, si se pudo analizar, sus anexos) al almacén, sin fila
+    `Blob` todavía: la ingesta la crea dentro de la transacción del correo."""
+    blob_store = store or get_blob_store()
+    staged = [
+        _stage(
+            data,
+            role=str(FileRole.ORIGINAL),
+            name="correo.eml",
+            content_type=ORIGINAL_CONTENT_TYPES[KIND_EML],
+            store=blob_store,
+        )
+    ]
+    for attachment in parsed.attachments if parsed is not None else ():
+        staged.append(
+            _stage(
+                attachment.data,
+                role=str(FileRole.ATTACHMENT),
+                name=attachment.name,
+                content_type=attachment.content_type,
+                store=blob_store,
+            )
+        )
+    return tuple(staged)
+
+
 def stage_original(upload: Upload, name: str, *, store: BlobStore | None = None) -> Staged:
     """Paso 1: el original (y, si es un `.eml`, sus anexos) queda en el almacén sin `Blob`."""
     data = _read(upload, MAX_EML_BYTES)
@@ -216,8 +247,10 @@ def sign_upload(
     staged: Sequence[StagedFile] = (),
     *,
     message_id: str = "",
+    mail_message: str = "",
 ) -> str:
-    """El token del formulario de radicación, también al empezar en blanco (⚑D8)."""
+    """El token del formulario de radicación, también al empezar en blanco (⚑D8). Desde la
+    bandeja de C2 lleva además el `MailMessage` que se radica."""
     payload = {
         "org": str(ctx.org_id),
         "user": str(ctx.user_id),
@@ -225,6 +258,7 @@ def sign_upload(
         "nonce": secrets.token_urlsafe(24),
         "files": [item.as_list() for item in staged],
         "message_id": message_id,
+        "mail": mail_message,
     }
     return signing.dumps(payload, salt=TOKEN_SALT, compress=True)
 
@@ -245,7 +279,12 @@ def load_upload(ctx: RequestContext, project: Project, token: str) -> UploadToke
         rows = tuple(StagedFile.from_list(row) for row in payload.get("files", []))
     except (TypeError, ValueError) as exc:
         raise CorrespondenceRejected([BAD_TOKEN]) from exc
-    return UploadToken(nonce=nonce, files=rows, message_id=str(payload.get("message_id", ""))[:998])
+    return UploadToken(
+        nonce=nonce,
+        files=rows,
+        message_id=str(payload.get("message_id", ""))[:998],
+        mail_message=str(payload.get("mail", ""))[:36],
+    )
 
 
 def verify_staged(staged: Sequence[StagedFile], *, store: BlobStore | None = None) -> None:
```

- [ ] **Step 4: `services.py`**

```diff
--- a/server/suno/correspondence/services.py
+++ b/server/suno/correspondence/services.py
@@ -6,6 +6,11 @@
 - El radicado se calcula al crear y no cambia nunca; el consecutivo es por obra, sentido y año
   de la radicación (⚑D6), sin huecos ni repetidos (el contador se toma bajo el bloqueo).
 - Nunca se editan el radicado, el sentido ni el proyecto.
+- C2: la ingesta de correo radica con `file_from_mail` y completa un original reservado con
+  `attach_mail_original`, con el usuario de servicio "Ingesta de correo" y **sin política**: la
+  autoriza la configuración que hizo el Gestor (cuenta y reglas, ⚑D3). Radicar desde la bandeja
+  es `register_communication` con el `MailMessage` en el token, que se marca radicado en la misma
+  transacción (proyecto → `nonce` → contador → comunicaciones → correo).
 """
 
 from __future__ import annotations
@@ -37,6 +42,8 @@ from suno.core.models import (
     CorrespondenceContact,
     CorrespondenceCounter,
     CorrespondenceEntity,
+    MailMessage,
+    MailOutcome,
     Project,
 )
 from suno.core.policies import (
@@ -55,7 +62,9 @@ from .files import StagedFile, load_upload, register_staged, verify_staged
 from .states import INBOUND, OPEN_STATES, OUTBOUND, derive_state
 
 __all__ = [
+    "attach_mail_original",
     "attach_original",
+    "file_from_mail",
     "close_without_response",
     "link_response",
     "locked_communication",
@@ -77,6 +86,7 @@ MAX_REFERENCE = 80
 MAX_URL = 2000
 MAX_RESPONDS_TO = 20
 ALREADY_FILED = "Esta comunicación ya se radicó: el formulario se envió dos veces."
+MAIL_TAKEN = "Este correo ya se radicó o se descartó desde la bandeja."
 _https = URLValidator(schemes=["https"])
 _SCHEME = re.compile(r"^\s*([A-Za-z][A-Za-z0-9+.-]*):")
 
@@ -447,61 +457,138 @@ def _link(ctx: RequestContext, request: Communication, response: Communication)
     )
 
 
+def _create(
+    ctx: RequestContext,
+    project: Project,
+    data: CommunicationData,
+    *,
+    files: Sequence[StagedFile],
+    message_id: str,
+    nonce: str | None,
+    extra: dict[str, Any] | None = None,
+) -> Communication:
+    """El registro, dentro de la transacción de quien llama: proyecto → `nonce` → contador →
+    comunicaciones citadas (⚑D24)."""
+    today = timezone.localdate()
+    lock_project(ctx, project)
+    if nonce is not None:
+        _spend(ctx, nonce)
+    kind, parties = _checked(ctx, data, None)
+    prefix = _fixed_prefix(ctx, project)
+    year = today.year
+    sequence = _next_sequence(ctx, project, data.direction, year)
+    requests = _locked_by_number(ctx, project, data.responds_to)
+    inbound = data.direction == INBOUND
+    communication = scoped_qs(ctx, Communication).create(
+        org_id=ctx.org_id,
+        project=project,
+        direction=data.direction,
+        year=year,
+        sequence=sequence,
+        filing_number=filing_number(prefix, data.direction, year, sequence),
+        type=kind,
+        subject=data.subject.strip(),
+        summary=data.summary.strip(),
+        document_date=data.document_date,
+        received_on=data.received_on,
+        sender_entity_id=data.sender_entity_id if inbound else None,
+        sender_contact_id=data.sender_contact_id if inbound else None,
+        external_reference=data.external_reference.strip(),
+        message_id=message_id,
+        source_url=clean_source_url(data.source_url),
+        requires_response=data.requires_response,
+        response_due_on=data.response_due_on if data.requires_response else None,
+        registered_by_id=ctx.user_id,
+    )
+    _write_recipients(ctx, communication, data, parties)
+    _write_files(ctx, communication, files)
+    for request in requests:
+        _link(ctx, request, communication)
+    audit.record(
+        ctx,
+        action=AuditAction.COMMUNICATION_REGISTERED,
+        target=f"communication:{communication.pk}",
+        metadata={**_metadata(communication), "files": len(files), **(extra or {})},
+    )
+    return communication
+
+
+def _claim_mail(ctx: RequestContext, mail_message_id: str, communication: Communication) -> None:
+    """C2: el correo de la bandeja queda radicado con esta comunicación (lo último que se
+    bloquea)."""
+    try:
+        pk = UUID(mail_message_id)
+    except ValueError as exc:
+        raise CorrespondenceRejected([MAIL_TAKEN]) from exc
+    message = scoped_qs(ctx, MailMessage).select_for_update().filter(pk=pk).first()
+    if message is None or message.outcome != MailOutcome.INBOX:
+        raise CorrespondenceRejected([MAIL_TAKEN])
+    message.outcome = str(MailOutcome.FILED)
+    message.communication = communication
+    message.filed_by_id = ctx.user_id
+    message.filed_at = timezone.now()
+    message.save(update_fields=["outcome", "communication", "filed_by", "filed_at"])
+    audit.record(
+        ctx,
+        action=AuditAction.MAIL_MESSAGE_FILED,
+        target=f"mail_message:{message.pk}",
+        metadata={
+            "communication": str(communication.pk),
+            "filing_number": communication.filing_number,
+            "project": str(communication.project_id),
+        },
+    )
+
+
 def register_communication(
     ctx: RequestContext, project: Project, data: CommunicationData, token: str
 ) -> Communication:
     """Radica: asigna el consecutivo, guarda partes y soportes y liga "Responde a"."""
     if not can_create_correspondence(ctx, project):
         raise PermissionDenied
-    today = timezone.localdate()
-    errors = data_errors(data, today)
+    errors = data_errors(data, timezone.localdate())
     if errors:
         raise CorrespondenceRejected(errors)
     upload = load_upload(ctx, project, token)
     verify_staged(upload.files)
     with transaction.atomic():
-        lock_project(ctx, project)
-        _spend(ctx, upload.nonce)
-        kind, parties = _checked(ctx, data, None)
-        prefix = _fixed_prefix(ctx, project)
-        year = today.year
-        sequence = _next_sequence(ctx, project, data.direction, year)
-        requests = _locked_by_number(ctx, project, data.responds_to)
-        inbound = data.direction == INBOUND
-        communication = scoped_qs(ctx, Communication).create(
-            org_id=ctx.org_id,
-            project=project,
-            direction=data.direction,
-            year=year,
-            sequence=sequence,
-            filing_number=filing_number(prefix, data.direction, year, sequence),
-            type=kind,
-            subject=data.subject.strip(),
-            summary=data.summary.strip(),
-            document_date=data.document_date,
-            received_on=data.received_on,
-            sender_entity_id=data.sender_entity_id if inbound else None,
-            sender_contact_id=data.sender_contact_id if inbound else None,
-            external_reference=data.external_reference.strip(),
-            message_id=upload.message_id,
-            source_url=clean_source_url(data.source_url),
-            requires_response=data.requires_response,
-            response_due_on=data.response_due_on if data.requires_response else None,
-            registered_by_id=ctx.user_id,
-        )
-        _write_recipients(ctx, communication, data, parties)
-        _write_files(ctx, communication, upload.files)
-        for request in requests:
-            _link(ctx, request, communication)
-        audit.record(
+        communication = _create(
             ctx,
-            action=AuditAction.COMMUNICATION_REGISTERED,
-            target=f"communication:{communication.pk}",
-            metadata={**_metadata(communication), "files": len(upload.files)},
+            project,
+            data,
+            files=upload.files,
+            message_id=upload.message_id,
+            nonce=upload.nonce,
+            extra={"source": "mail", "mail_message": upload.mail_message}
+            if upload.mail_message
+            else None,
         )
+        if upload.mail_message:
+            _claim_mail(ctx, upload.mail_message, communication)
     return communication
 
 
+def file_from_mail(
+    ctx: RequestContext,
+    project: Project,
+    data: CommunicationData,
+    files: Sequence[StagedFile],
+    *,
+    message_id: str,
+    extra: dict[str, Any],
+) -> Communication:
+    """C2: radicación automática de la ingesta. Sin política (⚑D3) y sin `nonce`; las filas
+    `Blob` las registra `_write_files`. Corre en un punto de guardado de la transacción del
+    correo: si se rechaza, no queda nada de la comunicación."""
+    errors = data_errors(data, timezone.localdate())
+    if errors:
+        raise CorrespondenceRejected(errors)
+    with transaction.atomic():
+        return _create(
+            ctx, project, data, files=files, message_id=message_id, nonce=None, extra=extra
+        )
+
+
 def locked_communication(
     ctx: RequestContext, project: Project, communication_id: UUID
 ) -> Communication:
@@ -701,6 +788,38 @@ def void_communication(
     return communication
 
 
+def _attach(
+    ctx: RequestContext,
+    project: Project,
+    communication_id: UUID,
+    staged: Sequence[StagedFile],
+    extra: dict[str, Any] | None = None,
+) -> Communication:
+    lock_project(ctx, project)
+    communication = locked_communication(ctx, project, communication_id)
+    if communication.voided_at is not None:
+        raise CorrespondenceRejected(["Una comunicación anulada no recibe soportes."])
+    if extra is not None and communication.direction != OUTBOUND:
+        raise CorrespondenceRejected(["Solo una saliente recibe el correo enviado."])
+    has_original = (
+        scoped_qs(ctx, CommunicationFile)
+        .filter(communication=communication, role="original")
+        .exists()
+    )
+    if has_original:
+        raise CorrespondenceRejected(
+            ["La comunicación ya tiene original: un soporte no se reemplaza."]
+        )
+    _write_files(ctx, communication, staged)
+    audit.record(
+        ctx,
+        action=AuditAction.COMMUNICATION_ORIGINAL_ADDED,
+        target=f"communication:{communication.pk}",
+        metadata={**_metadata(communication), "files": len(staged), **(extra or {})},
+    )
+    return communication
+
+
 def attach_original(
     ctx: RequestContext,
     project: Project,
@@ -712,24 +831,18 @@ def attach_original(
     if not can_update_correspondence(ctx, project):
         raise PermissionDenied
     with transaction.atomic():
-        lock_project(ctx, project)
-        communication = locked_communication(ctx, project, communication_id)
-        if communication.voided_at is not None:
-            raise CorrespondenceRejected(["Una comunicación anulada no recibe soportes."])
-        has_original = (
-            scoped_qs(ctx, CommunicationFile)
-            .filter(communication=communication, role="original")
-            .exists()
-        )
-        if has_original:
-            raise CorrespondenceRejected(
-                ["La comunicación ya tiene original: un soporte no se reemplaza."]
-            )
-        _write_files(ctx, communication, staged)
-        audit.record(
-            ctx,
-            action=AuditAction.COMMUNICATION_ORIGINAL_ADDED,
-            target=f"communication:{communication.pk}",
-            metadata={**_metadata(communication), "files": len(staged)},
-        )
-    return communication
+        return _attach(ctx, project, communication_id, staged)
+
+
+def attach_mail_original(
+    ctx: RequestContext,
+    project: Project,
+    communication_id: UUID,
+    staged: Sequence[StagedFile],
+    *,
+    extra: dict[str, Any],
+) -> Communication:
+    """C2, radicado reservado (spec 3, paso 2): el correo enviado pasa a ser el original de una
+    saliente que no lo tenía. Sin política (⚑D3); en un punto de guardado."""
+    with transaction.atomic():
+        return _attach(ctx, project, communication_id, staged, extra)
```

- [ ] **Step 5: Correr las nuevas y todas las de C1**

Run: `RUN suno/correspondence`
Expected: PASS (las de C1 no cambian de comportamiento; `test_mail_services.py`: 4 passed).

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence/files.py server/suno/correspondence/services.py server/suno/correspondence/tests/test_mail_services.py
git commit -m "feat(correspondencia): radicación de C1 para la ingesta y para la bandeja (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: La ingesta: un correo y una cuenta

Spec 2 (sincronización) y 3 (radicación automática) con ⚑D4–⚑D8, ⚑D10, ⚑D14–⚑D18 y ⚑D21–⚑D25. Dos módulos que se prueban juntos contra el servidor falso:

- `mail_ingest.py`: un correo. Índice en memoria para `classify`, deduplicación, bytes al almacén **antes** de la transacción, y una transacción por correo con el cursor bloqueado, que radica (o completa el original reservado) o deja el correo en la bandeja con el motivo.
- `mail_sync.py`: una cuenta (arriendo, destino, sesión, carpetas, lote, tiempo, errores con espera y pausa) y una organización (el periódico).

**Files:**
- Create: `server/suno/correspondence/mail_ingest.py`, `server/suno/correspondence/mail_sync.py`
- Test: `server/suno/correspondence/tests/test_mail_sync.py`, `server/suno/correspondence/tests/test_mail_filing.py`

- [ ] **Step 1: Escribir las pruebas de la sincronización**

`server/suno/correspondence/tests/test_mail_sync.py`:

```python
"""Correspondencia C2, spec 2 y 7 "Sincronización": cursor, UIDVALIDITY, lote, deduplicación,
PEEK, correos grandes, errores con espera creciente y pausa, carpeta de enviados, arriendo."""

from __future__ import annotations

import logging
import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone

from suno.core.models import Blob, MailAccount, MailFolderCursor, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.mail_sync import (
    SyncReport,
    ingest_context,
    pick_sent_folder,
    sync_account,
    sync_organization,
)

from .factories import data, register
from .mail_factories import PASSWORD, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)


class SentFolderTests(unittest.TestCase):
    def test_special_use_then_chosen_then_known_names(self) -> None:
        from suno.correspondence.imap import Folder

        sent = Folder("Elementos enviados", frozenset({"\\sent"}))
        mine = Folder("Mis enviados", frozenset())
        known = Folder("Sent", frozenset())
        hidden = Folder("[Gmail]", frozenset({"\\noselect", "\\sent"}))
        self.assertEqual(
            pick_sent_folder([mine, sent, known], "Mis enviados"), "Elementos enviados"
        )
        self.assertEqual(pick_sent_folder([mine, known], "Mis enviados"), "Mis enviados")
        self.assertEqual(pick_sent_folder([mine, known], ""), "Sent")
        self.assertIsNone(pick_sent_folder([mine, hidden], "No existe"))


@skip_without_db
class SyncTestCase(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.inbox = self.w.mailbox.folders["INBOX"]
        self.inbox.uidvalidity = 10

    def run_sync(self, **kwargs: Any) -> SyncReport:
        ctx = ingest_context(self.w.corr.org.pk)
        options = {"force": True, **self.w.run_kwargs(), **kwargs}
        return sync_account(ctx, self.w.account.pk, **options)

    def cursor(self, role: str = "inbox") -> MailFolderCursor:
        return MailFolderCursor.objects.get(account=self.w.account, role=role)

    def account(self) -> MailAccount:
        return MailAccount.objects.get(pk=self.w.account.pk)


class CursorTests(SyncTestCase):
    def test_reads_new_mail_once_and_advances_the_cursor(self) -> None:
        self.inbox.add(1, eml(message_id="<viejo@x>"), date(2026, 2, 1))  # antes de `since`
        self.inbox.add(2, eml(message_id="<a@x>"), MARCH)
        self.inbox.add(3, eml(message_id="<b@x>", subject="Otra"), MARCH)
        report = self.run_sync()
        self.assertEqual((report.status, report.counts), ("ok", {"inbox": 2}))
        self.assertEqual((self.cursor().uidvalidity, self.cursor().last_uid), (10, 3))
        message = MailMessage.objects.get(message_id="<a@x>")
        self.assertEqual(
            (message.outcome, message.reason, message.folder_role), ("inbox", "none", "inbox")
        )
        self.assertEqual([row[0] for row in message.files], ["original", "attachment"])
        self.assertTrue(Blob.objects.filter(pk=message.blob_id).exists())
        self.assertIn("Solicitamos", message.body)
        account = self.account()
        self.assertEqual(account.status, "active")
        self.assertIsNotNone(account.last_sync_at)
        commands = len(self.w.mailbox.commands)
        self.assertEqual(self.run_sync().counts, {})
        # Sin correo nuevo (UIDNEXT) ni siquiera se busca.
        self.assertFalse(any("SEARCH" in c for c in self.w.mailbox.commands[commands:]))
        self.assertEqual(MailMessage.objects.count(), 2)

    def test_uidvalidity_change_rereads_from_since_without_repeating(self) -> None:
        raw = eml(message_id="<a@x>")
        self.inbox.add(1, raw, MARCH)
        self.run_sync()
        self.inbox.uidvalidity = 11
        self.inbox.messages.clear()
        self.inbox.add(1, raw, MARCH)
        self.inbox.add(2, eml(message_id="<nuevo@x>"), MARCH)
        report = self.run_sync()
        self.assertEqual(report.counts, {"duplicate": 1, "inbox": 1})
        self.assertEqual((self.cursor().uidvalidity, self.cursor().last_uid), (11, 2))
        self.assertEqual(MailMessage.objects.count(), 2)

    @override_settings(MAIL_SYNC_BATCH=2)
    def test_at_most_a_batch_per_folder_and_run(self) -> None:
        for uid in (1, 2, 3):
            self.inbox.add(uid, eml(message_id=f"<{uid}@x>"), MARCH)
        first = self.run_sync()
        self.assertTrue(first.partial)
        self.assertEqual((first.counts, self.cursor().last_uid), ({"inbox": 2}, 2))
        second = self.run_sync()
        self.assertEqual(
            (second.counts, second.partial, self.cursor().last_uid), ({"inbox": 1}, False, 3)
        )

    def test_a_time_budget_leaves_the_rest_for_the_next_run(self) -> None:
        for uid in (1, 2):
            self.inbox.add(uid, eml(message_id=f"<{uid}@x>"), MARCH)
        ticks = iter([0.0, 0.0, 10_000.0, 10_000.0])
        report = self.run_sync(clock=lambda: next(ticks))
        self.assertTrue(report.partial)
        self.assertEqual(self.cursor().last_uid, 1)

    def test_never_marks_as_read(self) -> None:
        self.inbox.add(1, eml(), MARCH)
        self.run_sync()
        self.assertEqual(self.inbox.messages[1].flags, set())
        fetches = [c for c in self.w.mailbox.commands if "FETCH" in c]
        self.assertTrue(fetches and all("PEEK" in c for c in fetches))
        self.assertTrue(any(c.startswith("EXAMINE") for c in self.w.mailbox.commands))


class DedupTests(SyncTestCase):
    def test_same_message_id_in_two_folders_is_read_once(self) -> None:
        self.inbox.add(1, eml(message_id="<a@x>"), MARCH)
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(1, eml(message_id="<a@x>"), MARCH)
        report = self.run_sync()
        self.assertEqual(report.counts, {"inbox": 1, "duplicate": 1})
        self.assertEqual((self.cursor("sent").name, self.cursor("sent").last_uid), ("Enviados", 1))

    def test_same_bytes_without_message_id(self) -> None:
        raw = eml(message_id="")
        self.inbox.add(1, raw, MARCH)
        self.inbox.add(2, raw, MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1, "duplicate": 1})

    def test_already_filed_by_hand_in_c1(self) -> None:
        ctx = self.w.ctx()
        token = files.sign_upload(ctx, self.w.corr.project, message_id="<a@x>")
        register(self.w.corr, data(self.w.corr), token=token)
        self.inbox.add(1, eml(message_id="<a@x>"), MARCH)
        report = self.run_sync()
        self.assertEqual(report.counts, {"duplicate": 1})
        self.assertFalse(MailMessage.objects.exists())
        self.assertEqual(self.cursor().last_uid, 1)
        # No se descargó el cuerpo: se decidió con las cabeceras.
        self.assertFalse(any("BODY.PEEK[]" in c for c in self.w.mailbox.commands))


class SizeAndContentTests(SyncTestCase):
    def test_too_large_keeps_only_the_headers(self) -> None:
        self.inbox.add(1, eml(), MARCH, size=26 * 1024 * 1024)
        self.assertEqual(self.run_sync().counts, {"too_large": 1})
        message = MailMessage.objects.get()
        self.assertEqual(
            (message.outcome, message.sha256, message.blob_id), ("too_large", "", None)
        )
        self.assertEqual(message.subject, "Solicitud de información")
        self.assertFalse(any("BODY.PEEK[]" in c for c in self.w.mailbox.commands))

    def test_unreadable_goes_to_the_inbox_and_keeps_the_eml(self) -> None:
        self.inbox.add(1, b"Subject: sin remitente\r\nMessage-ID: <r@x>\r\n\r\nhola\r\n", MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual((message.reason, message.outcome), ("unreadable", "inbox"))
        self.assertIn("No se pudo leer", message.note)
        self.assertIsNotNone(message.blob_id)

    def test_an_unexpected_error_quarantines_the_message_and_the_account_goes_on(self) -> None:
        self.inbox.add(1, eml(message_id="<a@x>"), MARCH)
        self.inbox.add(2, eml(message_id="<b@x>"), MARCH)
        real = __import__(
            "suno.correspondence.mail_sync", fromlist=["ingest_message"]
        ).ingest_message
        calls: list[int] = []

        def flaky(*args: Any, **kwargs: Any) -> Any:
            calls.append(args[5])
            if args[5] == 1:
                raise RuntimeError("fallo inesperado")
            return real(*args, **kwargs)

        with mock.patch("suno.correspondence.mail_sync.ingest_message", side_effect=flaky):
            report = self.run_sync()
        self.assertEqual(report.counts, {"unreadable": 1, "inbox": 1})
        quarantined = MailMessage.objects.get(uid=1)
        self.assertEqual((quarantined.reason, quarantined.blob_id), ("unreadable", None))
        self.assertEqual((self.cursor().last_uid, self.account().status), (2, "active"))


class PersonalModeTests(SyncTestCase):
    def test_strangers_are_not_downloaded(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.inbox.add(1, eml(sender="x@desconocido.co", message_id="<x@x>"), MARCH)
        self.inbox.add(2, eml(message_id="<ana@x>"), MARCH)
        self.assertEqual(self.run_sync().counts, {"ignored": 1, "inbox": 1})
        self.assertEqual(
            list(MailMessage.objects.values_list("message_id", flat=True)), ["<ana@x>"]
        )
        bodies = [c for c in self.w.mailbox.commands if "BODY.PEEK[]" in c]
        self.assertEqual(bodies, ["UID FETCH 2 (UID BODY.PEEK[])"])
        self.assertEqual(self.cursor().last_uid, 2)


class ErrorTests(SyncTestCase):
    def test_backoff_doubles_up_to_an_hour_and_pauses_after_24_hours(self) -> None:
        self.w.mailbox.password = "otra"  # el servidor ya no acepta la guardada
        self.w.mailbox.login_error = "[UNAVAILABLE] Temporal"  # temporal: no cuenta como auth
        start = timezone.now()
        waits = []
        for hours in (0, 1, 2, 3, 4, 5, 6):
            moment = start + timedelta(hours=hours)
            report = self.run_sync(now=moment)
            account = self.account()
            waits.append(int((account.next_sync_at - moment).total_seconds()))
            self.assertEqual(report.status, "error")
        self.assertEqual(waits, [300, 600, 1200, 2400, 3600, 3600, 3600])
        self.assertEqual(self.account().error_since, start)
        self.assertNotIn("otra", self.account().last_error)
        report = self.run_sync(now=start + timedelta(hours=24))
        self.assertEqual((report.status, self.account().status), ("paused", "paused"))
        self.assertIn("24 horas", self.account().last_error)
        self.assertEqual(self.run_sync(now=start + timedelta(hours=25)).status, "skipped")

    def test_three_authentication_failures_pause_the_account(self) -> None:
        self.w.mailbox.password = "otra"
        statuses = [self.run_sync().status for _ in range(3)]
        self.assertEqual(statuses, ["error", "error", "paused"])
        self.assertIn("tres veces", self.account().last_error)

    def test_a_good_run_clears_the_error(self) -> None:
        self.w.mailbox.password = "otra"
        self.run_sync()
        self.w.mailbox.password = "clave-de-aplicacion"
        self.assertEqual(self.run_sync().status, "ok")
        account = self.account()
        self.assertEqual(
            (account.status, account.last_error, account.failure_count, account.next_sync_at),
            ("active", "", 0, None),
        )

    def test_a_private_address_is_an_error_and_nothing_connects(self) -> None:
        report = self.run_sync(resolver=lambda host, port, **_: [(2, 1, 6, "", ("10.0.0.1", port))])
        self.assertEqual(report.status, "error")
        self.assertEqual(self.w.network.connections, [])
        self.assertIn("dirección interna", self.account().last_error)

    def test_without_a_key_nothing_happens(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS=""):
            self.assertEqual(self.run_sync().status, "not_configured")
            self.assertEqual(sync_organization(self.w.corr.org.pk), {"configured": False})
        self.assertEqual(self.w.network.connections, [])

    def test_the_password_never_reaches_the_logs(self) -> None:
        records: list[logging.LogRecord] = []

        class Keep(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(record)

        handler = Keep(level=logging.DEBUG)
        # "suno" no propaga a la raíz (config/settings/base.py): se escucha en los dos.
        for logger in (logging.getLogger(), logging.getLogger("suno")):
            logger.addHandler(handler)
            self.addCleanup(logger.removeHandler, handler)
        self.w.mailbox.password = "otra"
        self.run_sync()
        self.w.mailbox.password = PASSWORD
        self.inbox.add(1, eml(), MARCH)
        with mock.patch(
            "suno.correspondence.mail_sync.ingest_message", side_effect=RuntimeError("fallo")
        ):
            self.run_sync()
        self.assertTrue(records)  # la cuarentena sí deja rastro
        for record in records:
            self.assertNotIn(PASSWORD, record.getMessage())
            self.assertNotIn(PASSWORD, str(record.exc_info))

    def test_a_secret_that_cannot_be_decrypted(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(secret=b"basura")
        self.assertEqual(self.run_sync().status, "error")
        self.assertIn("escríbela de nuevo", self.account().last_error)


class LeaseAndScheduleTests(SyncTestCase):
    def test_a_leased_account_is_not_read_twice(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            sync_lease_owner="otro", sync_lease_until=timezone.now() + timedelta(minutes=5)
        )
        self.assertEqual(self.run_sync().status, "locked")
        self.assertEqual(self.w.network.connections, [])

    def test_an_expired_lease_is_taken_and_released(self) -> None:
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            sync_lease_owner="muerto", sync_lease_until=timezone.now() - timedelta(minutes=1)
        )
        self.assertEqual(self.run_sync().status, "ok")
        self.assertEqual(
            (self.account().sync_lease_owner, self.account().sync_lease_until), ("", None)
        )

    def test_the_periodic_reads_only_due_accounts(self) -> None:
        later = timezone.now() + timedelta(minutes=30)
        MailAccount.objects.filter(pk=self.w.account.pk).update(next_sync_at=later)
        result = sync_organization(self.w.corr.org.pk, **self.w.run_kwargs())
        self.assertEqual(result, {"accounts": 0})
        MailAccount.objects.filter(pk=self.w.account.pk).update(
            next_sync_at=None, status="disabled"
        )
        self.assertEqual(
            sync_organization(self.w.corr.org.pk, **self.w.run_kwargs()), {"accounts": 0}
        )
        MailAccount.objects.filter(pk=self.w.account.pk).update(status="active")
        self.inbox.add(1, eml(), MARCH)
        result = sync_organization(self.w.corr.org.pk, **self.w.run_kwargs())
        self.assertEqual(result, {"accounts": 1, "ok": 1, "inbox": 1})
```

- [ ] **Step 2: Escribir las pruebas de la radicación automática**

`server/suno/correspondence/tests/test_mail_filing.py`:

```python
"""Correspondencia C2, spec 3 y 7 "Radicación automática": por hilo (con la respuesta ligada que
cierra la pendiente), por regla, radicado reservado, fallas de validación a la bandeja,
auditoría con `source = mail` y plazo según C1."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationFile,
    CommunicationResponse,
    MailMessage,
    MailRule,
)
from suno.core.scoping import mail_ingest_user
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.deadlines import due_date
from suno.correspondence.mail_sync import ingest_context, sync_account
from suno.correspondence.services import current_state

from .factories import TODAY, data, outbound, register
from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)


@skip_without_db
class FilingTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.inbox = self.w.mailbox.folders["INBOX"]

    def run_sync(self) -> Any:
        ctx = ingest_context(self.c.org.pk)
        return sync_account(ctx, self.w.account.pk, force=True, **self.w.run_kwargs())

    def rule(self, **values: Any) -> MailRule:
        fields: dict[str, Any] = {
            "org": self.c.org,
            "name": "Regla",
            "priority": MailRule.objects.filter(org=self.c.org).count() + 1,
            "project": self.c.project,
            "type": self.c.informe,
            "action": "file",
            "created_by": self.c.admin,
        }
        fields.update(values)
        return MailRule.objects.create(**fields)

    def test_a_reply_to_our_request_is_filed_linked_and_closes_it(self) -> None:
        token = files.sign_upload(self.c.ctx(), self.c.project, message_id="<s1@constructora.com>")
        request = register(
            self.c,
            outbound(self.c, type_id=self.c.oficio.pk, requires_response=True,
                     received_on=date(2026, 3, 16), document_date=date(2026, 3, 16),
                     response_due_on=date(2026, 4, 8)),
            token=token,
        )  # fmt: skip
        self.inbox.add(1, eml(in_reply_to="<s1@constructora.com>", message_id="<r1@x>"), MARCH)
        self.assertEqual(self.run_sync().counts, {"filed": 1})
        message = MailMessage.objects.get()
        reply = message.communication
        self.assertIsNotNone(reply)
        assert reply is not None
        self.assertEqual((message.outcome, message.reason), ("filed", "thread"))
        self.assertEqual(
            (reply.direction, reply.project_id, reply.type_id),
            ("IN", self.c.project.pk, self.c.oficio.pk),
        )
        self.assertEqual(
            (reply.sender_entity_id, reply.sender_contact_id), (self.c.supervisor.pk, self.c.ana.pk)
        )
        self.assertEqual(reply.message_id, "<r1@x>")
        self.assertEqual((reply.received_on, reply.document_date), (MARCH, MARCH))
        # El plazo de C1: el oficio pide respuesta en 10 días hábiles.
        self.assertEqual(reply.response_due_on, due_date(MARCH, 10, "business"))
        self.assertTrue(
            CommunicationResponse.objects.filter(request=request, response=reply).exists()
        )
        self.assertEqual(current_state(self.c.ctx(), request, TODAY), "answered_on_time")
        self.assertEqual(reply.registered_by, mail_ingest_user(self.c.org.pk))
        self.assertEqual(
            sorted(
                CommunicationFile.objects.filter(communication=reply).values_list("role", flat=True)
            ),
            ["attachment", "original"],
        )
        event = AuditEvent.objects.get(
            action=AuditAction.COMMUNICATION_REGISTERED, target=f"communication:{reply.pk}"
        )
        self.assertEqual(event.metadata["source"], "mail")
        self.assertEqual((event.metadata["reason"], event.metadata["folder"]), ("thread", "inbox"))
        self.assertEqual(event.actor, mail_ingest_user(self.c.org.pk))

    def test_a_rule_files_by_itself(self) -> None:
        rule = self.rule(party_domain="interventoria.com", subject_terms=["informe"])
        self.inbox.add(1, eml(subject="Informe semanal"), MARCH)
        self.assertEqual(self.run_sync().counts, {"filed": 1})
        message = MailMessage.objects.get()
        communication = message.communication
        assert communication is not None
        self.assertEqual((message.reason, message.rule_id), ("rule", rule.pk))
        self.assertEqual(
            (communication.type_id, communication.requires_response), (self.c.informe.pk, False)
        )
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.metadata["rule"], str(rule.pk))

    def test_the_rule_can_require_a_response(self) -> None:
        self.rule(party_domain="interventoria.com", type=self.c.oficio, requires_response=True)
        self.inbox.add(1, eml(), MARCH)
        self.run_sync()
        communication = Communication.objects.get()
        self.assertEqual(communication.response_due_on, due_date(MARCH, 10, "business"))

    def test_a_rule_that_sends_to_the_inbox(self) -> None:
        self.rule(party_domain="interventoria.com", action="inbox", type=self.c.oficio)
        self.inbox.add(1, eml(), MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual(
            (
                message.reason,
                message.proposed_project_id,
                message.proposed_type_id,
                message.proposed_entity_id,
            ),
            ("rule", self.c.project.pk, self.c.oficio.pk, self.c.supervisor.pk),
        )
        self.assertFalse(Communication.objects.exists())

    def test_a_validation_failure_goes_to_the_inbox_with_the_reason(self) -> None:
        self.rule(party_domain="desconocido.co")
        self.inbox.add(1, eml(sender="x@desconocido.co"), MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual((message.outcome, message.reason), ("inbox", "rule"))
        self.assertIn("remitente", message.note)
        self.assertFalse(Communication.objects.exists())
        self.assertFalse(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_REGISTERED).exists()
        )

    def test_an_inactive_type_goes_to_the_inbox(self) -> None:
        self.rule(party_domain="interventoria.com")
        self.c.informe.is_active = False
        self.c.informe.save()
        self.inbox.add(1, eml(), MARCH)
        self.run_sync()
        self.assertIn("tipo", MailMessage.objects.get().note)

    def test_a_date_in_the_future_is_filed_today(self) -> None:
        self.rule(party_domain="interventoria.com")
        self.inbox.add(1, eml(date_header="Mon, 30 Mar 2026 10:00:00 -0500"), MARCH)
        self.run_sync()
        self.assertEqual(Communication.objects.get().received_on, TODAY)

    def test_a_sent_mail_with_a_reserved_number_becomes_its_original(self) -> None:
        reserved = register(self.c, outbound(self.c))
        self.assertFalse(CommunicationFile.objects.filter(communication=reserved).exists())
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(
            1,
            eml(sender="obra@constructora.com", to="ana@interventoria.com",
                subject=f"{reserved.filing_number} Entrega del informe"),
            MARCH,
        )  # fmt: skip
        self.assertEqual(self.run_sync().counts, {"filed": 1})
        message = MailMessage.objects.get()
        self.assertEqual(
            (message.reason, message.communication_id), ("reserved_number", reserved.pk)
        )
        self.assertEqual(Communication.objects.count(), 1)
        roles = CommunicationFile.objects.filter(communication=reserved).values_list(
            "role", flat=True
        )
        self.assertEqual(sorted(roles), ["attachment", "original"])
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_ORIGINAL_ADDED)
        self.assertEqual(
            (event.metadata["source"], event.metadata["reason"]), ("mail", "reserved_number")
        )

    def test_a_sent_reply_is_an_outbound_response(self) -> None:
        token = files.sign_upload(
            self.c.ctx(), self.c.project, message_id="<in1@interventoria.com>"
        )
        request = register(self.c, data(self.c), token=token)
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(
            1,
            eml(sender="obra@constructora.com", to="Ana <ana@interventoria.com>",
                in_reply_to="<in1@interventoria.com>", message_id="<out1@constructora.com>"),
            MARCH,
        )  # fmt: skip
        self.run_sync()
        reply = Communication.objects.exclude(pk=request.pk).get()
        self.assertEqual((reply.direction, reply.sender_entity_id), ("OUT", None))
        self.assertTrue(
            CommunicationResponse.objects.filter(request=request, response=reply).exists()
        )
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_sync.py suno/correspondence/tests/test_mail_filing.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.mail_sync'`.

- [ ] **Step 4: Un correo**

`server/suno/correspondence/mail_ingest.py`:

```python
"""Un correo de la ingesta, de las cabeceras al registro (correspondencia C2, spec 2 y 3).

- `load_rules` y `thread_index` arman el índice en memoria de `classify` (dos o tres consultas
  por correo, sin importar cuántas reglas o comunicaciones haya).
- `ingest_message` corre **una transacción por correo** con el cursor de la carpeta bloqueado
  (orden: cursor → proyecto → `nonce` → contador → comunicaciones, ⚑D6), y el cursor avanza en
  ella. Los bytes van al almacén **antes** (como en C1): si la transacción se deshace, quedan sin
  fila `Blob` y los borra el GC de subidas sin confirmar.
- Lo que no se puede radicar solo (falta el remitente, una regla apunta a un tipo inactivo, no
  hay plazo…) va a la bandeja con el motivo: no se pierde.
- Un `Message-ID` ya visto en la organización (`MailMessage` o `Communication`) se salta. La
  unicidad de la BD cierra la carrera entre dos cuentas (⚑D5).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from suno.attachments.blobstore import BlobStore
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationFile,
    CommunicationRecipientEntity,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    MailAccount,
    MailFolderCursor,
    MailMessage,
    MailRule,
    Project,
)
from suno.core.scoping import scoped_qs

from .catalog import resolve_term
from .classify import (
    ATTACH,
    FILE,
    Decision,
    Index,
    MailContext,
    Party,
    ReservedRef,
    RuleSpec,
    ThreadRef,
    classify,
    filing_candidates,
    normalize,
)
from .common import CorrespondenceRejected
from .directory import match_addresses
from .eml import Address, EmlRejected, HeaderInfo, ParsedEmail, parse_eml
from .files import StagedFile, register_staged, stage_email
from .services import CommunicationData, attach_mail_original, file_from_mail
from .states import INBOUND, OUTBOUND

__all__ = [
    "DUPLICATE",
    "IGNORED",
    "Outcome",
    "build_index",
    "classify_headers",
    "ingest_message",
    "load_rules",
    "record_too_large",
    "rule_spec",
]

DUPLICATE = "duplicate"
IGNORED = "ignored"
NO_SUBJECT = "(sin asunto)"
MAX_NOTE = 300
UNREADABLE = "No se pudo leer el correo"
WITHOUT_TERM = "Requiere respuesta y ningún plazo trae días: escribe la fecha límite a mano."


@dataclass(frozen=True)
class Outcome:
    #: `filed`, `inbox`, `too_large`, `duplicate` o `ignored`.
    kind: str
    message: MailMessage | None = None


def _tz() -> ZoneInfo:
    return ZoneInfo(settings.TIME_ZONE)


def rule_spec(rule: MailRule, emails: Iterable[str] = (), domains: Iterable[str] = ()) -> RuleSpec:
    return RuleSpec(
        id=rule.pk,
        priority=rule.priority,
        account_id=rule.account_id,
        folder=rule.folder,
        party_email=rule.party_email,
        party_domain=rule.party_domain,
        entity_id=rule.party_entity_id,
        entity_emails=frozenset(emails),
        entity_domains=frozenset(domains),
        terms=tuple(normalize(term) for term in rule.subject_terms if normalize(term)),
        project_id=rule.project_id,
        type_id=rule.type_id,
        requires_response=rule.requires_response,
        action=rule.action,
    )


def entity_parties(
    ctx: RequestContext, entity_ids: Iterable[Any]
) -> tuple[dict[Any, set[str]], dict[Any, set[str]]]:
    """Correos de contacto activos y dominios de cada entidad (para las reglas con entidad)."""
    wanted = {pk for pk in entity_ids if pk is not None}
    emails: dict[Any, set[str]] = {pk: set() for pk in wanted}
    domains: dict[Any, set[str]] = {pk: set() for pk in wanted}
    if not wanted:
        return emails, domains
    for entity_id, email in (
        scoped_qs(ctx, CorrespondenceContact)
        .filter(entity_id__in=wanted, is_active=True)
        .exclude(email="")
        .values_list("entity_id", "email")
    ):
        emails[entity_id].add(email)
    for entity_id, entity_domains in (
        scoped_qs(ctx, CorrespondenceEntity)
        .filter(pk__in=wanted)
        .values_list("pk", "email_domains")
    ):
        domains[entity_id].update(entity_domains)
    return emails, domains


def load_rules(ctx: RequestContext, account: MailAccount) -> tuple[RuleSpec, ...]:
    """Las reglas activas que aplican a la cuenta, por prioridad (una vez por corrida)."""
    rules = list(
        scoped_qs(ctx, MailRule)
        .filter(is_active=True)
        .filter(Q(account__isnull=True) | Q(account=account))
        .order_by("priority")
    )
    emails, domains = entity_parties(ctx, (rule.party_entity_id for rule in rules))
    return tuple(
        rule_spec(rule, emails.get(rule.party_entity_id, ()), domains.get(rule.party_entity_id, ()))
        for rule in rules
    )


def build_index(
    ctx: RequestContext, headers: HeaderInfo, folder: str, rules: Sequence[RuleSpec]
) -> Index:
    """El índice de un correo: partes del directorio, hilos y radicados que cita."""
    emails = [a.email for a in (headers.sender, *headers.to, *headers.cc, *headers.bcc) if a]
    known = {
        email: Party(
            entity_id=match.entity.pk if match.entity is not None else None,
            contact_id=match.contact.pk if match.contact is not None else None,
        )
        for email, match in match_addresses(ctx, emails).items()
        if match.entity is not None
    }
    numbers = list(filing_candidates(headers.subject))
    ids = list(headers.thread_ids)
    threads: dict[str, list[ThreadRef]] = {}
    by_number: dict[str, list[ThreadRef]] = {}
    reserved: dict[str, list[ReservedRef]] = {}
    if ids or numbers:
        rows = list(
            scoped_qs(ctx, Communication)
            .filter(voided_at__isnull=True)
            .filter(Q(message_id__in=ids) | Q(filing_number__in=numbers))
            .order_by("-registered_at", "-sequence")
        )
        primaries = dict(
            scoped_qs(ctx, CommunicationRecipientEntity)
            .filter(communication__in=rows, is_primary=True)
            .values_list("communication_id", "entity_id")
        )
        with_original = set(
            scoped_qs(ctx, CommunicationFile)
            .filter(communication__in=rows, role="original")
            .values_list("communication_id", flat=True)
        )
        for row in rows:
            ref = ThreadRef(
                communication_id=row.pk,
                project_id=row.project_id,
                filing_number=row.filing_number,
                direction=row.direction,
                requires_response=row.requires_response,
                type_id=row.type_id,
                counterpart_id=row.sender_entity_id
                if row.direction == INBOUND
                else primaries.get(row.pk),
            )
            if row.message_id in ids:
                threads.setdefault(row.message_id, []).append(ref)
            if row.filing_number in numbers:
                by_number.setdefault(row.filing_number, []).append(ref)
                if row.direction == OUTBOUND and row.pk not in with_original and folder == "sent":
                    reserved.setdefault(row.filing_number, []).append(
                        ReservedRef(row.pk, row.project_id, row.filing_number)
                    )
    return Index(rules=rules, parties=known, threads=threads, numbers=by_number, reserved=reserved)


def classify_headers(
    ctx: RequestContext,
    account: MailAccount,
    folder: str,
    headers: HeaderInfo,
    rules: Sequence[RuleSpec],
) -> tuple[Decision, Index]:
    context = MailContext(
        account_id=account.pk,
        mode=account.mode,
        folder=folder,
        default_project_id=account.default_project_id,
    )
    index = build_index(ctx, headers, folder, rules)
    return classify(headers, context, index), index


def already_seen(ctx: RequestContext, account: MailAccount, message_id: str, sha256: str) -> bool:
    """Spec 2, paso 5: misma huella en la cuenta, o mismo `Message-ID` en la organización (en la
    ingesta o en una comunicación cargada a mano en C1)."""
    if sha256 and scoped_qs(ctx, MailMessage).filter(account=account, sha256=sha256).exists():
        return True
    if not message_id:
        return False
    return (
        scoped_qs(ctx, MailMessage).filter(message_id=message_id).exists()
        or scoped_qs(ctx, Communication).filter(message_id=message_id).exists()
    )


def _local_date(moment: datetime | None, arrival: datetime) -> date:
    """La fecha local de `Date`, o la de llegada; nunca futura (un reloj adelantado)."""
    today = timezone.localdate()
    value = (moment or arrival).astimezone(_tz()).date()
    return min(value, today)


def _parties_data(
    known: Mapping[str, Party], addresses: Iterable[Address], skip: Any
) -> tuple[list[Any], list[Any]]:
    entities: list[Any] = []
    contacts: list[Any] = []
    for address in addresses:
        party = known.get(address.email)
        if party is None or party.entity_id is None:
            continue
        if party.entity_id != skip and party.entity_id not in entities:
            entities.append(party.entity_id)
        if party.contact_id is not None and party.contact_id not in contacts:
            contacts.append(party.contact_id)
    return entities, contacts


def filing_data(
    ctx: RequestContext,
    project: Project,
    decision: Decision,
    headers: HeaderInfo,
    parsed: ParsedEmail,
    index: Index,
    folder: str,
    arrival: datetime,
) -> CommunicationData:
    """Lo que la radicación automática manda al servicio de C1 (spec 3, "Al radicar")."""
    direction = INBOUND if folder == "inbox" else OUTBOUND
    received = _local_date(headers.sent_at, arrival)
    kind = scoped_qs(ctx, CommunicationType).filter(pk=decision.type_id).first()
    if kind is None:
        raise CorrespondenceRejected(["La regla apunta a un tipo que ya no existe."])
    known = index.parties
    sender = known.get(headers.sender.email) if headers.sender is not None else None
    if direction == INBOUND:
        sender_entity = sender.entity_id if sender is not None else decision.entity_id
        sender_contact = (
            sender.contact_id if sender is not None and sender.entity_id == sender_entity else None
        )
        primary = None
        counterpart = sender_entity
        to_entities, to_contacts = _parties_data(known, headers.to, sender_entity)
        cc_entities, cc_contacts = _parties_data(known, headers.cc, sender_entity)
    else:
        sender_entity = sender_contact = None
        to_entities, to_contacts = _parties_data(known, headers.to, None)
        cc_entities, cc_contacts = _parties_data(known, (*headers.cc, *headers.bcc), None)
        if to_entities:
            primary = to_entities.pop(0)
        elif cc_entities:
            primary = cc_entities.pop(0)
        else:
            primary = decision.entity_id
        counterpart = primary
    entity = (
        scoped_qs(ctx, CorrespondenceEntity).filter(pk=counterpart).first()
        if counterpart is not None
        else None
    )
    term = resolve_term(ctx, project, kind, direction, entity)
    requires = (
        decision.requires_response
        if decision.requires_response is not None
        else term.requires_response
    )
    due = None
    if requires:
        due = term.due(received) if term.requires_response and term.days is not None else None
        if due is None:
            raise CorrespondenceRejected([WITHOUT_TERM])
    return CommunicationData(
        direction=direction,
        type_id=kind.pk,
        subject=(parsed.subject or headers.subject or NO_SUBJECT).strip() or NO_SUBJECT,
        document_date=received,
        received_on=received,
        requires_response=bool(requires),
        response_due_on=due,
        summary=parsed.body,
        sender_entity_id=sender_entity,
        sender_contact_id=sender_contact,
        primary_recipient_id=primary,
        to_entity_ids=tuple(to_entities),
        cc_entity_ids=tuple(e for e in cc_entities if e not in to_entities),
        to_contact_ids=tuple(to_contacts),
        cc_contact_ids=tuple(c for c in cc_contacts if c not in to_contacts),
        responds_to=(decision.thread.filing_number,)
        if decision.responds and decision.thread is not None
        else (),
    )


def _header_fields(headers: HeaderInfo) -> dict[str, Any]:
    sender = headers.sender
    return {
        "message_id": headers.message_id,
        "from_address": sender.email[:254] if sender is not None else "",
        "from_name": sender.name[:200] if sender is not None else "",
        "to_addresses": [a.email[:254] for a in headers.to][:100],
        "cc_addresses": [a.email[:254] for a in headers.cc][:100],
        "subject": headers.subject[:300],
        "sent_at": headers.sent_at,
    }


def _proposal(decision: Decision) -> dict[str, Any]:
    return {
        "reason": decision.reason,
        "rule_id": decision.rule_id,
        "proposed_project_id": decision.project_id,
        "proposed_type_id": decision.type_id,
        "proposed_entity_id": decision.entity_id,
        "note": decision.note[:MAX_NOTE],
    }


class _Duplicate(Exception):
    """La BD encontró otro `MailMessage` con la misma huella o `Message-ID` (carrera)."""


def _locked_cursor(
    ctx: RequestContext, cursor_id: Any, uidvalidity: int, uid: int
) -> MailFolderCursor | None:
    cursor = scoped_qs(ctx, MailFolderCursor).select_for_update().filter(pk=cursor_id).first()
    if cursor is None or cursor.uidvalidity != uidvalidity or cursor.last_uid >= uid:
        return None
    return cursor


def advance(ctx: RequestContext, cursor_id: Any, uidvalidity: int, uid: int) -> None:
    """Avanza el cursor sin más (correo ignorado, repetido o que desapareció)."""
    scoped_qs(ctx, MailFolderCursor).filter(
        pk=cursor_id, uidvalidity=uidvalidity, last_uid__lt=uid
    ).update(last_uid=uid)


def _create_message(ctx: RequestContext, **values: Any) -> MailMessage:
    try:
        with transaction.atomic():
            return scoped_qs(ctx, MailMessage).create(org_id=ctx.org_id, **values)
    except IntegrityError as exc:
        raise _Duplicate from exc


def record_too_large(
    ctx: RequestContext,
    account: MailAccount,
    cursor_id: Any,
    folder: str,
    uidvalidity: int,
    uid: int,
    size: int,
    headers: HeaderInfo,
    decision: Decision,
) -> Outcome:
    """Spec 2, paso 4: más de 25 MB. Solo las cabeceras, sin descargar el cuerpo."""
    with transaction.atomic():
        cursor = _locked_cursor(ctx, cursor_id, uidvalidity, uid)
        if cursor is None:
            return Outcome(DUPLICATE)
        try:
            message = _create_message(
                ctx,
                account=account,
                folder_role=folder,
                uid=uid,
                uidvalidity=uidvalidity,
                size=size,
                outcome="too_large",
                received_at=timezone.now(),
                **_header_fields(headers),
                **_proposal(decision),
            )
        except _Duplicate:
            message = None
        cursor.last_uid = uid
        cursor.save(update_fields=["last_uid"])
    return Outcome("too_large" if message is not None else DUPLICATE, message)


def _file(
    ctx: RequestContext,
    account: MailAccount,
    folder: str,
    decision: Decision,
    headers: HeaderInfo,
    parsed: ParsedEmail,
    index: Index,
    staged: Sequence[StagedFile],
    arrival: datetime,
) -> tuple[Communication | None, str]:
    """Radica solo (o completa el original reservado). Devuelve la comunicación o el motivo por
    el que no se pudo, para la bandeja."""
    project = scoped_qs(ctx, Project).filter(pk=decision.project_id).first()
    if project is None:
        return None, "La obra de la regla ya no existe."
    extra = {
        "source": "mail",
        "account": str(account.pk),
        "folder": folder,
        "reason": decision.reason,
        "rule": str(decision.rule_id) if decision.rule_id else None,
    }
    try:
        if decision.action == ATTACH and decision.reserved is not None:
            communication = attach_mail_original(
                ctx, project, decision.reserved.communication_id, staged, extra=extra
            )
        else:
            data = filing_data(ctx, project, decision, headers, parsed, index, folder, arrival)
            communication = file_from_mail(
                ctx, project, data, staged, message_id=headers.message_id, extra=extra
            )
    except CorrespondenceRejected as exc:
        return None, "; ".join(exc.errors)[:MAX_NOTE]
    return communication, ""


def ingest_message(
    ctx: RequestContext,
    account: MailAccount,
    cursor_id: Any,
    folder: str,
    uidvalidity: int,
    uid: int,
    raw: bytes,
    headers: HeaderInfo,
    decision: Decision,
    index: Index,
    *,
    store: BlobStore | None = None,
) -> Outcome:
    """Analiza, guarda los bytes, clasifica y radica o manda a la bandeja. Spec 2, pasos 4-6."""
    arrival = timezone.now()
    sha256 = hashlib.sha256(raw).hexdigest()
    if already_seen(ctx, account, headers.message_id, sha256):
        advance(ctx, cursor_id, uidvalidity, uid)
        return Outcome(DUPLICATE)
    parsed: ParsedEmail | None
    note = ""
    try:
        parsed = parse_eml(raw, tz=_tz(), fallback_date=_local_date(None, arrival))
    except EmlRejected as exc:
        parsed, note = None, f"{UNREADABLE}: {exc}"[:MAX_NOTE]
    staged = stage_email(raw, parsed, store=store)
    try:
        with transaction.atomic():
            cursor = _locked_cursor(ctx, cursor_id, uidvalidity, uid)
            if cursor is None:
                return Outcome(DUPLICATE)
            outcome = _apply(
                ctx, account, folder, uidvalidity, uid, sha256, len(raw), headers, parsed,
                note, decision, index, staged, arrival,
            )  # fmt: skip
            cursor.last_uid = uid
            cursor.save(update_fields=["last_uid"])
    except _Duplicate:
        advance(ctx, cursor_id, uidvalidity, uid)
        return Outcome(DUPLICATE)
    return outcome


def _apply(
    ctx: RequestContext,
    account: MailAccount,
    folder: str,
    uidvalidity: int,
    uid: int,
    sha256: str,
    size: int,
    headers: HeaderInfo,
    parsed: ParsedEmail | None,
    note: str,
    decision: Decision,
    index: Index,
    staged: Sequence[StagedFile],
    arrival: datetime,
) -> Outcome:
    with transaction.atomic():
        blobs = register_staged(staged)
        communication: Communication | None = None
        reason = decision.reason
        if parsed is None:
            reason = "unreadable"
        elif decision.action in (FILE, ATTACH):
            communication, problem = _file(
                ctx, account, folder, decision, headers, parsed, index, staged, arrival
            )
            note = problem or decision.note
        else:
            note = decision.note
        message = _create_message(
            ctx,
            account=account,
            folder_role=folder,
            uid=uid,
            uidvalidity=uidvalidity,
            sha256=sha256,
            size=size,
            blob=blobs[staged[0].sha256],
            files=[item.as_list() for item in staged],
            body=parsed.body if parsed is not None else "",
            outcome="filed" if communication is not None else "inbox",
            communication=communication,
            received_at=arrival,
            **_header_fields(headers),
            **{**_proposal(decision), "reason": reason, "note": note[:MAX_NOTE]},
        )
    return Outcome(message.outcome, message)
```

- [ ] **Step 5: Una cuenta y una organización**

`server/suno/correspondence/mail_sync.py`:

```python
"""Lectura de las cuentas de correo (correspondencia C2, spec 2).

Lo llama el periódico `correspondence.sync_mail` (una vez por organización) y el job puntual
"Sincronizar ahora" de una cuenta. Por cuenta:

1. **Arriendo** (⚑D4): un `UPDATE` condicionado toma la cuenta por `MAIL_SYNC_LEASE_SECONDS`;
   otro proceso que llegue a la vez no la lee. Se suelta al terminar (y vence solo si el proceso
   muere).
2. Destino validado (SSRF), conexión cifrada, sesión de solo lectura.
3. Carpetas: `INBOX` y la de enviados (`\\Sent` de `LIST`, la que eligió el gestor o un nombre
   conocido, ⚑D17). `UIDVALIDITY` distinto: se vuelve a leer desde `since`.
4. Hasta `MAIL_SYNC_BATCH` UIDs por carpeta y `MAIL_SYNC_BUDGET_SECONDS` por cuenta (⚑D7): lo
   demás queda para la siguiente corrida.
5. Por correo: cabeceras con `BODY.PEEK[HEADER]`, decisión, y el cuerpo con `BODY.PEEK[]` solo
   si entra. Un correo que revienta por un error inesperado queda en la bandeja como "no se pudo
   leer" y la cuenta sigue (⚑D18): un correo envenenado no la bloquea para siempre.

Errores de conexión o de autenticación: la cuenta pasa a `error`, espera el doble cada vez
(hasta 1 h) y a las 24 h de racha pasa a `paused`. Tres fallas **de autenticación** seguidas la
pausan antes (⚑D10): reintentar una contraseña mala bloquea el buzón en algunos proveedores.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from suno.attachments.blobstore import BlobStore
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext, system_context
from suno.core.models import (
    MailAccount,
    MailAccountStatus,
    MailFolderCursor,
    MailFolderRole,
    MailMessage,
)
from suno.core.scoping import mail_ingest_user, scoped_qs

from .classify import IGNORE
from .eml import MAX_EML_BYTES, HeaderInfo, parse_headers
from .imap import AUTH, Connector, Folder, ImapError, ImapSession
from .mail_ingest import (
    DUPLICATE,
    IGNORED,
    Outcome,
    advance,
    already_seen,
    classify_headers,
    ingest_message,
    load_rules,
    record_too_large,
)
from .mail_net import MailTargetRejected, Resolver, resolve_target
from .mail_secrets import MailSecretError, decrypt_secret, ingest_configured

__all__ = [
    "AUTH_FAILURES_TO_PAUSE",
    "MAX_BACKOFF",
    "PAUSE_AFTER",
    "SENT_NAMES",
    "SyncReport",
    "ingest_context",
    "pick_sent_folder",
    "sync_account",
    "sync_organization",
]

logger = logging.getLogger(__name__)

MAX_BACKOFF = timedelta(hours=1)
PAUSE_AFTER = timedelta(hours=24)
AUTH_FAILURES_TO_PAUSE = 3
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
QUARANTINED = "No se pudo procesar este correo: ábrelo en el webmail."
PAUSED_24H = "Lleva 24 horas fallando: la cuenta quedó en pausa. Revisa y reanúdala."
PAUSED_AUTH = "El servidor rechazó la contraseña tres veces: la cuenta quedó en pausa."


@dataclass
class SyncReport:
    status: str = "ok"
    counts: dict[str, int] = field(default_factory=dict)
    partial: bool = False

    def add(self, kind: str) -> None:
        self.counts[kind] = self.counts.get(kind, 0) + 1


def ingest_context(org_id: uuid.UUID) -> RequestContext:
    """El contexto de la ingesta: la organización y el usuario "Ingesta de correo", sin roles
    (ninguna política le concede nada; ⚑D3)."""
    user = mail_ingest_user(org_id)
    return RequestContext(user_id=user.pk, org_id=org_id, roles=frozenset())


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


def _acquire(ctx: RequestContext, account_id: Any, owner: str, now: datetime) -> bool:
    until = now + timedelta(seconds=int(settings.MAIL_SYNC_LEASE_SECONDS))
    taken = (
        scoped_qs(ctx, MailAccount)
        .filter(pk=account_id)
        .filter(Q(sync_lease_until__isnull=True) | Q(sync_lease_until__lt=now))
        .update(sync_lease_owner=owner, sync_lease_until=until)
    )
    return taken == 1


def _release(ctx: RequestContext, account_id: Any, owner: str) -> None:
    scoped_qs(ctx, MailAccount).filter(pk=account_id, sync_lease_owner=owner).update(
        sync_lease_owner="", sync_lease_until=None
    )


def _interval() -> timedelta:
    return timedelta(seconds=int(settings.JOB_MAIL_SYNC_INTERVAL_SECONDS))


def _mark_success(ctx: RequestContext, account: MailAccount, now: datetime) -> None:
    scoped_qs(ctx, MailAccount).filter(pk=account.pk).update(
        status=MailAccountStatus.ACTIVE,
        last_error="",
        last_error_at=None,
        error_since=None,
        failure_count=0,
        auth_failure_count=0,
        next_sync_at=None,
        last_sync_at=now,
    )


def _mark_failure(
    ctx: RequestContext, account: MailAccount, kind: str, message: str, now: datetime
) -> str:
    """Espera creciente (el intervalo, el doble, … hasta 1 h) y pausa a las 24 h o a la tercera
    falla de autenticación. Devuelve el estado nuevo."""
    with transaction.atomic():
        row = scoped_qs(ctx, MailAccount).select_for_update().get(pk=account.pk)
        failures = row.failure_count + 1
        auth_failures = row.auth_failure_count + 1 if kind == AUTH else 0
        since = row.error_since or now
        delay = min(_interval() * (2 ** min(failures - 1, 12)), MAX_BACKOFF)
        status = str(MailAccountStatus.ERROR)
        text = message[:300]
        if now - since >= PAUSE_AFTER:
            status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_24H}"[:300]
        elif auth_failures >= AUTH_FAILURES_TO_PAUSE:
            status, text = str(MailAccountStatus.PAUSED), f"{message} {PAUSED_AUTH}"[:300]
        before = row.status
        if row.status in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR):
            row.status = status
        row.last_error = text
        row.last_error_at = now
        row.error_since = since
        row.failure_count = min(failures, 32000)
        row.auth_failure_count = min(auth_failures, 32000)
        row.next_sync_at = now + delay
        row.save(
            update_fields=[
                "status", "last_error", "last_error_at", "error_since", "failure_count",
                "auth_failure_count", "next_sync_at",
            ]
        )  # fmt: skip
        if row.status == MailAccountStatus.PAUSED and before != MailAccountStatus.PAUSED:
            audit.record(
                ctx,
                action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED,
                target=f"mail_account:{row.pk}",
                metadata={"before": before, "after": row.status, "automatic": True},
            )
    return row.status


def _cursor(ctx: RequestContext, account: MailAccount, role: str, name: str) -> MailFolderCursor:
    cursor, created = scoped_qs(ctx, MailFolderCursor).get_or_create(
        account=account, role=role, defaults={"org_id": ctx.org_id, "name": name}
    )
    if not created and cursor.name != name:
        # Otra carpeta: su UIDVALIDITY será distinto y se vuelve a leer desde `since`.
        cursor.name = name
        cursor.save(update_fields=["name"])
    return cursor


def _quarantine(
    ctx: RequestContext,
    account: MailAccount,
    cursor: MailFolderCursor,
    folder: str,
    uidvalidity: int,
    uid: int,
    size: int,
    headers: HeaderInfo,
) -> None:
    with transaction.atomic():
        locked = scoped_qs(ctx, MailFolderCursor).select_for_update().get(pk=cursor.pk)
        if locked.last_uid >= uid:
            return
        scoped_qs(ctx, MailMessage).create(
            org_id=ctx.org_id,
            account=account,
            folder_role=folder,
            uid=uid,
            uidvalidity=uidvalidity,
            size=size,
            message_id="",
            from_address=headers.sender.email[:254] if headers.sender else "",
            subject=headers.subject[:300],
            sent_at=headers.sent_at,
            outcome="inbox",
            reason="unreadable",
            note=QUARANTINED,
            received_at=timezone.now(),
        )
        locked.last_uid = uid
        locked.save(update_fields=["last_uid"])


def _sync_folder(
    ctx: RequestContext,
    session: ImapSession,
    account: MailAccount,
    cursor: MailFolderCursor,
    rules: Any,
    report: SyncReport,
    deadline: float,
    store: BlobStore | None,
    clock: Callable[[], float],
) -> None:
    status = session.examine(cursor.name)
    if cursor.uidvalidity != status.uidvalidity:
        cursor.uidvalidity = status.uidvalidity
        cursor.last_uid = 0
        cursor.save(update_fields=["uidvalidity", "last_uid"])
    if status.exists == 0:
        return
    if status.uidnext is not None and status.uidnext <= cursor.last_uid + 1:
        return
    uids = session.search(cursor.last_uid, account.since)
    if len(uids) > int(settings.MAIL_SYNC_BATCH):
        uids, report.partial = uids[: int(settings.MAIL_SYNC_BATCH)], True
    tz = ZoneInfo(settings.TIME_ZONE)
    folder = cursor.role
    for head in session.fetch_headers(uids):
        if clock() > deadline:
            report.partial = True
            return
        headers = parse_headers(head.header, tz=tz)
        try:
            outcome = _one(
                ctx, session, account, cursor, folder, status.uidvalidity, head.uid, head.size,
                headers, rules, store,
            )  # fmt: skip
        except ImapError:
            raise
        except Exception:  # noqa: BLE001 — ⚑D18: el correo va a la bandeja y la cuenta sigue
            logger.exception("Correo %s de la cuenta %s no se pudo procesar.", head.uid, account.pk)
            _quarantine(
                ctx, account, cursor, folder, status.uidvalidity, head.uid, head.size, headers
            )
            outcome = Outcome("unreadable")
        report.add(outcome.kind)


def _one(
    ctx: RequestContext,
    session: ImapSession,
    account: MailAccount,
    cursor: MailFolderCursor,
    folder: str,
    uidvalidity: int,
    uid: int,
    size: int,
    headers: HeaderInfo,
    rules: Any,
    store: BlobStore | None,
) -> Outcome:
    if already_seen(ctx, account, headers.message_id, ""):
        # Spec 2, paso 5, antes de descargar: ya se leyó en otra carpeta o cuenta, o ya está
        # radicado a mano.
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(DUPLICATE)
    decision, index = classify_headers(ctx, account, folder, headers, rules)
    if decision.action == IGNORE:
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(IGNORED)
    if size > MAX_EML_BYTES:
        return record_too_large(
            ctx, account, cursor.pk, folder, uidvalidity, uid, size, headers, decision
        )
    raw = session.fetch_message(uid)
    if raw is None:
        advance(ctx, cursor.pk, uidvalidity, uid)
        return Outcome(DUPLICATE)
    if len(raw) > MAX_EML_BYTES:
        return record_too_large(
            ctx, account, cursor.pk, folder, uidvalidity, uid, len(raw), headers, decision
        )
    return ingest_message(
        ctx, account, cursor.pk, folder, uidvalidity, uid, raw, headers, decision, index,
        store=store,
    )  # fmt: skip


def sync_account(
    ctx: RequestContext,
    account_id: Any,
    *,
    force: bool = False,
    now: datetime | None = None,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
    store: BlobStore | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> SyncReport:
    """Lee una cuenta. `force` (Sincronizar ahora) no espera a `next_sync_at`."""
    moment = now or timezone.now()
    report = SyncReport()
    if not ingest_configured():
        report.status = "not_configured"
        return report
    owner = uuid.uuid4().hex
    if not _acquire(ctx, account_id, owner, moment):
        report.status = "locked"
        return report
    try:
        account = scoped_qs(ctx, MailAccount).select_related("default_project").get(pk=account_id)
        due = account.next_sync_at is None or account.next_sync_at <= moment
        if account.status not in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR) or (
            not force and not due
        ):
            report.status = "skipped"
            return report
        session: ImapSession | None = None
        try:
            password = decrypt_secret(account.pk, account.secret)
            target = resolve_target(account.host, account.port, account.security, resolver=resolver)
            session = ImapSession.open(
                target,
                account.username,
                password,
                timeout=float(settings.MAIL_SOCKET_TIMEOUT_SECONDS),
                connector=connector,
            )
            deadline = clock() + float(settings.MAIL_SYNC_BUDGET_SECONDS)
            rules = load_rules(ctx, account)
            cursors = [_cursor(ctx, account, str(MailFolderRole.INBOX), "INBOX")]
            sent = pick_sent_folder(session.folders(), account.sent_folder)
            if sent is not None:
                cursors.append(_cursor(ctx, account, str(MailFolderRole.SENT), sent))
            for cursor in cursors:
                _sync_folder(ctx, session, account, cursor, rules, report, deadline, store, clock)
        except MailSecretError as exc:
            report.status = _mark_failure(ctx, account, AUTH, str(exc), moment)
            return report
        except MailTargetRejected as exc:
            report.status = _mark_failure(ctx, account, "network", str(exc), moment)
            return report
        except ImapError as exc:
            report.status = _mark_failure(ctx, account, exc.kind, exc.message, moment)
            return report
        finally:
            if session is not None:
                session.close()
        _mark_success(ctx, account, moment)
        return report
    finally:
        _release(ctx, account_id, owner)


def sync_organization(
    org_id: uuid.UUID,
    *,
    now: datetime | None = None,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
    store: BlobStore | None = None,
) -> dict[str, Any]:
    """El periódico: las cuentas activas o con error que ya toca leer, la menos reciente
    primero."""
    if not ingest_configured():
        return {"configured": False}
    moment = now or timezone.now()
    due = list(
        scoped_qs(system_context(org_id), MailAccount)
        .filter(status__in=[MailAccountStatus.ACTIVE, MailAccountStatus.ERROR])
        .filter(Q(next_sync_at__isnull=True) | Q(next_sync_at__lte=moment))
        .order_by(F("last_sync_at").asc(nulls_first=True), "pk")
        .values_list("pk", flat=True)
    )
    totals: dict[str, Any] = {"accounts": len(due)}
    if not due:
        # Sin cuentas que leer no se crea el usuario de servicio.
        return totals
    ctx = ingest_context(org_id)
    for account_id in due:
        report = sync_account(
            ctx, account_id, now=moment, connector=connector, resolver=resolver, store=store
        )
        totals[report.status] = totals.get(report.status, 0) + 1
        for kind, count in report.counts.items():
            totals[kind] = totals.get(kind, 0) + count
    return totals
```

- [ ] **Step 6: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_sync.py suno/correspondence/tests/test_mail_filing.py`
Expected: PASS (32 passed).

- [ ] **Step 7: Comprobar que las pruebas atrapan lo que dicen** (sin commit)

Uno por uno, romper y volver a correr la prueba indicada; debe fallar. Luego deshacer con `git checkout -- <archivo>`:

1. En `imap.py`, `search`: quitar el filtro `if uid > after_uid` → falla `test_search_filters_since_and_the_star_gotcha` (Task 5).
2. En `mail_sync.py`, `_mark_failure`: borrar el bloque `elif auth_failures >= AUTH_FAILURES_TO_PAUSE` → falla `test_three_authentication_failures_pause_the_account`.
3. En `mail_ingest.py`, `ingest_message`: quitar `already_seen(...)` y el de `mail_sync._one` → falla `test_same_bytes_without_message_id`.
4. En `mail_sync.py`, `_sync_folder`: reemplazar el `except Exception` por `except ImapError` (quitar la cuarentena) → falla `test_an_unexpected_error_quarantines_the_message_and_the_account_goes_on`.

- [ ] **Step 8: LINT y commit**

```bash
git add server/suno/correspondence/mail_ingest.py server/suno/correspondence/mail_sync.py server/suno/correspondence/tests/test_mail_sync.py server/suno/correspondence/tests/test_mail_filing.py
git commit -m "feat(correspondencia): ingesta de correo por IMAP con radicación automática (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Dos lectores a la vez

Spec 7 "dos workers que no leen la misma cuenta", con ⚑D4 y ⚑D5. `TransactionTestCase` con hilos: la transacción envolvente de `TestCase` ocultaría los datos entre hilos.

**Files:**
- Test: `server/suno/correspondence/tests/test_mail_concurrency.py`

- [ ] **Step 1: Escribir las pruebas**

`server/suno/correspondence/tests/test_mail_concurrency.py`:

```python
"""Spec 7 "Sincronización": dos workers no leen la misma cuenta, y el mismo correo en dos
cuentas leídas a la vez entra una sola vez (⚑D4, ⚑D5).

`TransactionTestCase`: con la transacción envolvente de `TestCase` los hilos no verían los
datos (como `test_concurrency.py` de C1)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase

from suno.core.models import MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import mail_sync
from suno.correspondence.mail_sync import ingest_context, sync_account

from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import mail_world, make_account, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)


def race(*actions: Callable[[], Any]) -> list[Any]:
    def run(action: Callable[[], Any]) -> Any:
        try:
            return action()
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(actions)) as pool:
        return [f.result() for f in [pool.submit(run, a) for a in actions]]


@skip_without_db
class MailRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        for uid in range(1, 6):
            self.w.mailbox.folders["INBOX"].add(uid, eml(message_id=f"<{uid}@x>"), MARCH)

    def test_two_workers_do_not_read_the_same_account(self) -> None:
        barrier = threading.Barrier(2)
        real = mail_sync._acquire  # noqa: SLF001

        def acquire(*args: Any) -> bool:
            taken = real(*args)
            barrier.wait(timeout=10)
            return taken

        ctx = ingest_context(self.w.corr.org.pk)

        def read() -> str:
            return sync_account(ctx, self.w.account.pk, force=True, **self.w.run_kwargs()).status

        with mock.patch.object(mail_sync, "_acquire", side_effect=acquire):
            statuses = race(read, read)
        self.assertEqual(sorted(statuses), ["locked", "ok"])
        self.assertEqual(MailMessage.objects.count(), 5)
        self.assertEqual(sorted(MailMessage.objects.values_list("uid", flat=True)), [1, 2, 3, 4, 5])

    def test_the_same_mail_in_two_accounts_at_once_enters_once(self) -> None:
        other = make_account(self.w.corr, address="gerencia@constructora.com",
                             username="gerencia@constructora.com")  # fmt: skip
        second = FakeMailbox(username=other.username)
        second.folders["INBOX"].add(1, eml(message_id="<1@x>"), MARCH)
        self.w.mailbox.folders["INBOX"].messages = {1: self.w.mailbox.folders["INBOX"].messages[1]}
        barrier = threading.Barrier(2)
        real = mail_sync.classify_headers

        def classify(*args: Any, **kwargs: Any) -> Any:
            barrier.wait(timeout=10)
            return real(*args, **kwargs)

        ctx = ingest_context(self.w.corr.org.pk)

        def read(account: Any, network: FakeNetwork) -> Callable[[], Any]:
            return lambda: sync_account(
                ctx, account.pk, force=True, connector=network.connector,
                resolver=public_resolver(),
            ).counts  # fmt: skip

        with mock.patch.object(mail_sync, "classify_headers", side_effect=classify):
            counts = race(read(self.w.account, self.w.network), read(other, FakeNetwork(second)))
        self.assertEqual(sorted(c.get("inbox", 0) for c in counts), [0, 1])
        self.assertEqual(sorted(c.get("duplicate", 0) for c in counts), [0, 1])
        self.assertEqual(MailMessage.objects.count(), 1)
```

- [ ] **Step 2: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_concurrency.py`
Expected: PASS (2 passed). La implementación ya está (Task 9); estas pruebas fijan la concurrencia.

- [ ] **Step 3: Comprobar que atrapan la regresión** (sin commit)

En `mail_sync.py`, hacer que `_acquire` devuelva siempre `True` (`return True` como primera línea): `test_two_workers_do_not_read_the_same_account` debe fallar (`['ok', 'ok']`). Deshacer con `git checkout -- server/suno/correspondence/mail_sync.py`.

- [ ] **Step 4: LINT y commit**

```bash
git add server/suno/correspondence/tests/test_mail_concurrency.py
git commit -m "test(correspondencia): dos lectores no leen la misma cuenta ni duplican un correo (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Servicios de cuentas de correo

Spec 1.1, 4.1, 5 y 6.1 con ⚑D11, ⚑D12, ⚑D20 y ⚑D26.

**Files:**
- Create: `server/suno/correspondence/mail_accounts.py`
- Test: `server/suno/correspondence/tests/test_mail_accounts.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_accounts.py`:

```python
"""Correspondencia C2, spec 1.1, 4.1 y 6.1: servicios de cuentas de correo."""

from __future__ import annotations

import json
import unittest
from datetime import timedelta
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Job, MailAccount
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_accounts import (
    MAIL_SYNC_ACCOUNT,
    AccountData,
    create_account,
    disable_account,
    pause_account,
    probe_connection,
    request_sync,
    resume_account,
    set_password,
    update_account,
)
from suno.correspondence.mail_secrets import decrypt_secret

from .factories import TODAY, corr_world
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

SECRET = "Clave-Secreta-123"


def account_data(**values: Any) -> AccountData:
    fields: dict[str, Any] = {
        "address": "Obra@Constructora.com",
        "provider": "hostinger",
        "host": "IMAP.hostinger.com",
        "security": "ssl",
        "username": "obra@constructora.com",
        "mode": "dedicated",
        "since": TODAY - timedelta(days=30),
    }
    fields.update(values)
    return AccountData(**fields)


@skip_without_db
class AccountServiceTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.c = corr_world()
        self.ctx = self.c.ctx()

    def test_create_encrypts_and_never_audits_the_password(self) -> None:
        account = create_account(
            self.ctx, account_data(default_project_id=self.c.project.pk), SECRET
        )
        self.assertEqual(
            (account.address, account.host, account.port),
            ("obra@constructora.com", "imap.hostinger.com", 993),
        )
        self.assertNotIn(SECRET.encode(), bytes(account.secret))
        self.assertEqual(decrypt_secret(account.pk, account.secret), SECRET)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CREATED)
        dumped = json.dumps(event.metadata)
        self.assertNotIn(SECRET, dumped)
        self.assertNotIn("username", event.metadata)
        with self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(), SECRET)  # ya vinculada

    def test_validation(self) -> None:
        cases = [
            account_data(host="10.0.0.1"),
            account_data(since=TODAY + timedelta(days=1)),
            account_data(since=TODAY - timedelta(days=366)),
            account_data(security="none"),
            account_data(mode="otro"),
            account_data(address="no-es-correo"),
        ]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(CorrespondenceRejected):
                create_account(self.ctx, data, SECRET)
        with self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(), "")
        with self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(default_project_id=self.c.org.pk), SECRET)

    def test_only_the_organization_manager(self) -> None:
        for user in (self.c.contributor, self.c.viewer):
            with self.subTest(user=user.username), self.assertRaises(PermissionDenied):
                create_account(self.c.ctx(user), account_data(), SECRET)

    def test_without_a_key(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS=""), self.assertRaises(CorrespondenceRejected):
            create_account(self.ctx, account_data(), SECRET)

    def test_update_does_not_touch_the_password_and_clears_the_error(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        MailAccount.objects.filter(pk=account.pk).update(
            status="error", last_error="x", failure_count=3
        )
        updated = update_account(self.ctx, account.pk, account_data(host="mail.constructora.com"))
        self.assertEqual(
            (updated.host, updated.status, updated.failure_count),
            ("mail.constructora.com", "active", 0),
        )
        self.assertEqual(decrypt_secret(account.pk, updated.secret), SECRET)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_UPDATED)
        self.assertEqual(event.metadata["changed"], ["host"])

    def test_change_password_reactivates_a_paused_account(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        MailAccount.objects.filter(pk=account.pk).update(status="paused", auth_failure_count=3)
        changed = set_password(self.ctx, account.pk, "Nueva-Clave")
        self.assertEqual((changed.status, changed.auth_failure_count), ("active", 0))
        self.assertEqual(decrypt_secret(account.pk, changed.secret), "Nueva-Clave")
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_CREDENTIAL_CHANGED)
        self.assertNotIn("Nueva-Clave", json.dumps(event.metadata))

    def test_pause_resume_disable(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        self.assertEqual(pause_account(self.ctx, account.pk).status, "paused")
        with self.assertRaises(CorrespondenceRejected):
            pause_account(self.ctx, account.pk)
        self.assertEqual(resume_account(self.ctx, account.pk).status, "active")
        disabled = disable_account(self.ctx, account.pk)
        self.assertEqual((disabled.status, bytes(disabled.secret)), ("disabled", b""))
        with self.assertRaises(CorrespondenceRejected):
            resume_account(self.ctx, account.pk)  # sin contraseña
        set_password(self.ctx, account.pk, SECRET)
        self.assertEqual(resume_account(self.ctx, account.pk).status, "active")
        actions = list(
            AuditEvent.objects.filter(action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED)
            .order_by("created_at")
            .values_list("metadata__after", flat=True)
        )
        self.assertEqual(actions, ["paused", "active", "disabled", "active"])

    def test_sync_now_enqueues_one_job(self) -> None:
        account = create_account(self.ctx, account_data(), SECRET)
        self.assertTrue(request_sync(self.ctx, account.pk))
        self.assertFalse(request_sync(self.ctx, account.pk))
        job = Job.objects.get(type=MAIL_SYNC_ACCOUNT)
        self.assertEqual((job.org_id, job.payload), (self.c.org.pk, {"account": str(account.pk)}))
        pause_account(self.ctx, account.pk)
        with self.assertRaises(CorrespondenceRejected):
            request_sync(self.ctx, account.pk)

    def test_probe_lists_the_folders_without_saving(self) -> None:
        mailbox = FakeMailbox(username="obra@constructora.com", password=SECRET)
        mailbox.folder("Elementos enviados", flags=("\\Sent",))
        network = FakeNetwork(mailbox)
        found = probe_connection(
            self.ctx,
            account_data(),
            SECRET,
            connector=network.connector,
            resolver=public_resolver(),
        )
        self.assertTrue(found.ok)
        self.assertEqual(
            (found.folders, found.sent_folder),
            (("Elementos enviados", "INBOX"), "Elementos enviados"),
        )
        bad = probe_connection(
            self.ctx,
            account_data(),
            "mala",
            connector=network.connector,
            resolver=public_resolver(),
        )
        self.assertFalse(bad.ok)
        self.assertNotIn("mala", bad.error)
        self.assertFalse(MailAccount.objects.exists())
        private = probe_connection(
            self.ctx, account_data(), SECRET, connector=network.connector,
            resolver=lambda host, port, **_: [(2, 1, 6, "", ("192.168.0.10", port))],
        )  # fmt: skip
        self.assertIn("dirección interna", private.error)

    def test_another_organization_is_a_404(self) -> None:
        from django.http import Http404

        account = create_account(self.ctx, account_data(), SECRET)
        stranger = corr_world("Ajena").ctx()
        for function in (pause_account, resume_account, disable_account, request_sync):
            with self.subTest(function=function.__name__), self.assertRaises(Http404):
                function(stranger, account.pk)
        with self.assertRaises(Http404):
            update_account(stranger, account.pk, account_data())
        with self.assertRaises(Http404):
            set_password(stranger, account.pk, "x")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_accounts.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.mail_accounts'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/mail_accounts.py`:

```python
"""Cuentas de correo de la organización (correspondencia C2, spec 1.1, 4 y 6.1).

- Todo lo gestiona el Gestor de toda la organización (`can_manage_mail_ingest`), con la
  organización y luego la cuenta bloqueadas, y con auditoría. La contraseña entra por
  `create_account` y `set_password`, se cifra al momento y **no sale nunca**: ni en la
  auditoría (solo `credential_changed`), ni en las vistas, ni en el Admin.
- Desactivar borra la contraseña guardada (⚑D12): una cuenta que no se usa no debe guardar una
  credencial; para volver hay que escribirla otra vez.
- "Probar conexión" no escribe nada: conecta, inicia sesión y lista las carpetas, con una espera
  corta (⚑D20).
- "Sincronizar ahora" encola un job de esa cuenta (`correspondence.sync_mail_account`); una
  segunda petición mientras hay uno pendiente no encola otro (clave de idempotencia).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    MailAccount,
    MailAccountStatus,
    MailMode,
    MailProvider,
    Project,
)
from suno.core.policies import can_manage_mail_ingest
from suno.core.scoping import lock_organization, scoped_qs
from suno.jobs import queue

from .common import CorrespondenceRejected
from .imap import Connector, ImapError, ImapSession
from .mail_net import PORTS, MailTargetRejected, Resolver, clean_host, resolve_target
from .mail_secrets import (
    NOT_CONFIGURED,
    MailSecretError,
    decrypt_secret,
    encrypt_secret,
    ingest_configured,
)
from .mail_sync import pick_sent_folder

__all__ = [
    "MAIL_SYNC_ACCOUNT",
    "PROVIDERS",
    "AccountData",
    "ConnectionResult",
    "ProviderPreset",
    "account_data",
    "account_errors",
    "create_account",
    "default_since",
    "disable_account",
    "pause_account",
    "request_sync",
    "resume_account",
    "set_password",
    "stored_password",
    "probe_connection",
    "update_account",
]

MAIL_SYNC_ACCOUNT = "correspondence.sync_mail_account"
MAX_SINCE_DAYS = 365
DEFAULT_SINCE_DAYS = 30
MAX_PASSWORD = 512


@dataclass(frozen=True)
class ProviderPreset:
    host: str
    security: str
    help: str


PROVIDERS: dict[str, ProviderPreset] = {
    "hostinger": ProviderPreset(
        "imap.hostinger.com",
        "ssl",
        "Hostinger: usa la dirección completa como usuario y la contraseña del buzón.",
    ),
    "gmail": ProviderPreset(
        "imap.gmail.com",
        "ssl",
        "Gmail: activa la verificación en 2 pasos y crea una contraseña de aplicación en "
        "myaccount.google.com/apppasswords. La contraseña normal no sirve.",
    ),
    "workspace": ProviderPreset(
        "imap.gmail.com",
        "ssl",
        "Google Workspace: igual que Gmail, con contraseña de aplicación. Si no aparece la "
        "opción, el administrador de Workspace la bloqueó.",
    ),
    "other": ProviderPreset(
        "",
        "ssl",
        "Otro servidor: pide a tu proveedor el servidor IMAP. Solo se aceptan TLS (993) o "
        "STARTTLS (143).",
    ),
}


@dataclass(frozen=True)
class AccountData:
    address: str
    provider: str
    host: str
    security: str
    username: str
    mode: str
    since: date
    default_project_id: UUID | None = None
    sent_folder: str = ""


@dataclass(frozen=True)
class ConnectionResult:
    ok: bool
    folders: tuple[str, ...] = ()
    sent_folder: str | None = None
    error: str = ""


def default_since(today: date) -> date:
    return today - timedelta(days=DEFAULT_SINCE_DAYS)


def account_errors(data: AccountData, today: date) -> list[str]:
    errors: list[str] = []
    try:
        validate_email(data.address)
    except ValidationError:
        errors.append("Escribe un correo válido.")
    if data.provider not in MailProvider.values:
        errors.append("Elige el proveedor.")
    if data.security not in PORTS:
        errors.append("Elige TLS (993) o STARTTLS (143).")
    try:
        clean_host(data.host)
    except MailTargetRejected as exc:
        errors.append(str(exc))
    if not data.username.strip() or len(data.username) > 254:
        errors.append("Escribe el usuario (hasta 254 caracteres).")
    if data.mode not in MailMode.values:
        errors.append("Elige el modo de la cuenta.")
    if data.since > today:
        errors.append("La fecha desde la que se lee no puede ser futura.")
    if data.since < today - timedelta(days=MAX_SINCE_DAYS):
        errors.append(f"Se lee como mucho desde hace {MAX_SINCE_DAYS} días.")
    if len(data.sent_folder) > 300:
        errors.append("El nombre de la carpeta de enviados pasa de 300 caracteres.")
    return errors


def _password_errors(password: str) -> list[str]:
    if not password:
        return ["Escribe la contraseña."]
    if len(password) > MAX_PASSWORD:
        return [f"La contraseña pasa de {MAX_PASSWORD} caracteres."]
    return []


def _metadata(account: MailAccount) -> dict[str, Any]:
    """Sin usuario ni contraseña."""
    return {
        "address": account.address,
        "provider": account.provider,
        "host": account.host,
        "mode": account.mode,
        "default_project": str(account.default_project_id) if account.default_project_id else None,
        "since": account.since.isoformat(),
        "status": account.status,
    }


def _check(ctx: RequestContext) -> None:
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied


def _fields(ctx: RequestContext, data: AccountData) -> dict[str, Any]:
    project_id = data.default_project_id
    if project_id is not None and not scoped_qs(ctx, Project).filter(pk=project_id).exists():
        raise CorrespondenceRejected(["Elige una obra de la organización."])
    return {
        "address": data.address.strip().lower(),
        "provider": data.provider,
        "host": clean_host(data.host),
        "port": PORTS[data.security],
        "security": data.security,
        "username": data.username.strip(),
        "mode": data.mode,
        "since": data.since,
        "default_project_id": project_id,
        "sent_folder": data.sent_folder.strip(),
    }


def _validate(ctx: RequestContext, data: AccountData, exclude: UUID | None = None) -> None:
    errors = account_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    taken = scoped_qs(ctx, MailAccount).filter(address=data.address.strip().lower())
    if exclude is not None:
        taken = taken.exclude(pk=exclude)
    if taken.exists():
        raise CorrespondenceRejected(["Esa cuenta ya está vinculada."])


def create_account(ctx: RequestContext, data: AccountData, password: str) -> MailAccount:
    _check(ctx)
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    errors = _password_errors(password)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        _validate(ctx, data)
        pk = uuid.uuid4()
        account = scoped_qs(ctx, MailAccount).create(
            id=pk,
            org_id=ctx.org_id,
            secret=encrypt_secret(pk, password),
            created_by_id=ctx.user_id,
            **_fields(ctx, data),
        )
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_CREATED,
            target=f"mail_account:{account.pk}",
            metadata=_metadata(account),
        )
    return account


def _locked(ctx: RequestContext, account_id: UUID) -> MailAccount:
    found = scoped_qs(ctx, MailAccount).select_for_update().filter(pk=account_id).first()
    if found is None:
        raise Http404
    return found


UPDATABLE = (
    "address", "provider", "host", "port", "security", "username", "mode", "since",
    "default_project_id", "sent_folder",
)  # fmt: skip
CONNECTION = ("host", "port", "security", "username")


def update_account(ctx: RequestContext, account_id: UUID, data: AccountData) -> MailAccount:
    """Cambiar servidor o usuario limpia el error (se vuelve a probar en la siguiente corrida);
    la contraseña no cambia aquí."""
    _check(ctx)
    with transaction.atomic():
        lock_organization(ctx)
        account = _locked(ctx, account_id)
        _validate(ctx, data, exclude=account.pk)
        values = _fields(ctx, data)
        changed = [name for name in UPDATABLE if getattr(account, name) != values[name]]
        for name, value in values.items():
            setattr(account, name, value)
        if any(name in changed for name in CONNECTION):
            _clear_errors(account)
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_UPDATED,
            target=f"mail_account:{account.pk}",
            metadata={**_metadata(account), "changed": changed},
        )
    return account


def _clear_errors(account: MailAccount) -> None:
    account.last_error = ""
    account.last_error_at = None
    account.error_since = None
    account.failure_count = 0
    account.auth_failure_count = 0
    account.next_sync_at = None
    if account.status == MailAccountStatus.ERROR:
        account.status = str(MailAccountStatus.ACTIVE)


def set_password(ctx: RequestContext, account_id: UUID, password: str) -> MailAccount:
    """Cambia la contraseña. Una cuenta en error o en pausa vuelve a `active` (la nueva
    contraseña es la corrección que se esperaba); una desactivada sigue desactivada."""
    _check(ctx)
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    errors = _password_errors(password)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        account = _locked(ctx, account_id)
        before = account.status
        account.secret = encrypt_secret(account.pk, password)
        _clear_errors(account)
        if account.status == MailAccountStatus.PAUSED:
            account.status = str(MailAccountStatus.ACTIVE)
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_CREDENTIAL_CHANGED,
            target=f"mail_account:{account.pk}",
            metadata={"address": account.address, "before": before, "after": account.status},
        )
    return account


def _transition(
    ctx: RequestContext, account_id: UUID, allowed: tuple[str, ...], after: str, error: str
) -> MailAccount:
    _check(ctx)
    with transaction.atomic():
        account = _locked(ctx, account_id)
        before = account.status
        if before not in allowed:
            raise CorrespondenceRejected([error])
        if after == MailAccountStatus.ACTIVE and not bytes(account.secret):
            raise CorrespondenceRejected(["Escribe la contraseña antes de reanudar la cuenta."])
        account.status = after
        if after == MailAccountStatus.ACTIVE:
            _clear_errors(account)
        if after == MailAccountStatus.DISABLED:
            account.secret = b""
        account.updated_by_id = ctx.user_id
        account.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_STATUS_CHANGED,
            target=f"mail_account:{account.pk}",
            metadata={"address": account.address, "before": before, "after": after},
        )
    return account


def pause_account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    return _transition(
        ctx, account_id, ("active", "error"), "paused", "Solo se pausa una cuenta activa."
    )


def resume_account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    return _transition(
        ctx,
        account_id,
        ("paused", "disabled"),
        "active",
        "Solo se reanuda una cuenta en pausa o desactivada.",
    )


def disable_account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    return _transition(
        ctx,
        account_id,
        ("active", "error", "paused"),
        "disabled",
        "La cuenta ya está desactivada.",
    )


def request_sync(ctx: RequestContext, account_id: UUID) -> bool:
    """Encola la lectura de la cuenta. `False` si ya había una pendiente."""
    _check(ctx)
    if not ingest_configured():
        raise CorrespondenceRejected([NOT_CONFIGURED])
    with transaction.atomic():
        account = _locked(ctx, account_id)
        if account.status not in (MailAccountStatus.ACTIVE, MailAccountStatus.ERROR):
            raise CorrespondenceRejected(["Reanuda la cuenta antes de sincronizarla."])
        job_id = queue.enqueue(
            org_id=ctx.org_id,
            job_type=MAIL_SYNC_ACCOUNT,
            payload={"account": str(account.pk)},
            idempotency_key=f"mail-sync:{account.pk}",
            max_attempts=1,
        )
        audit.record(
            ctx,
            action=AuditAction.MAIL_ACCOUNT_SYNC_REQUESTED,
            target=f"mail_account:{account.pk}",
            metadata={"address": account.address, "queued": job_id is not None},
        )
    return job_id is not None


def probe_connection(
    ctx: RequestContext,
    data: AccountData,
    password: str,
    *,
    connector: Connector | None = None,
    resolver: Resolver | None = None,
) -> ConnectionResult:
    """Conecta, inicia sesión y lista las carpetas. No guarda nada."""
    _check(ctx)
    errors = account_errors(data, timezone.localdate()) + _password_errors(password)
    if errors:
        return ConnectionResult(ok=False, error=" ".join(errors))
    try:
        target = resolve_target(data.host, PORTS[data.security], data.security, resolver=resolver)
        session = ImapSession.open(
            target,
            data.username.strip(),
            password,
            timeout=float(settings.MAIL_TEST_TIMEOUT_SECONDS),
            connector=connector,
        )
    except (MailTargetRejected, ImapError) as exc:
        return ConnectionResult(ok=False, error=str(exc))
    try:
        folders = session.folders()
    except ImapError as exc:
        return ConnectionResult(ok=False, error=exc.message)
    finally:
        session.close()
    return ConnectionResult(
        ok=True,
        folders=tuple(sorted(folder.name for folder in folders)),
        sent_folder=pick_sent_folder(folders, data.sent_folder.strip()),
    )


def stored_password(ctx: RequestContext, account: MailAccount) -> str:
    """Para "Probar conexión" de una cuenta guardada. Solo lo usa el servidor."""
    _check(ctx)
    try:
        return decrypt_secret(account.pk, account.secret)
    except MailSecretError as exc:
        raise CorrespondenceRejected([str(exc)]) from exc


def account_data(account: MailAccount) -> AccountData:
    return AccountData(
        address=account.address,
        provider=account.provider,
        host=account.host,
        security=account.security,
        username=account.username,
        mode=account.mode,
        since=account.since,
        default_project_id=account.default_project_id,
        sent_folder=account.sent_folder,
    )
```

- [ ] **Step 4: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_accounts.py`
Expected: PASS (10 passed).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/mail_accounts.py server/suno/correspondence/tests/test_mail_accounts.py
git commit -m "feat(correspondencia): servicios de cuentas de correo (crear, contraseña, estados, probar)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Servicios de reglas

Spec 1.4 y 6.2 con ⚑D19.

**Files:**
- Create: `server/suno/correspondence/mail_rules.py`
- Test: `server/suno/correspondence/tests/test_mail_rules.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_rules.py`:

```python
"""Correspondencia C2, spec 1.4 y 6.2: reglas (crear, validar, reordenar, probar)."""

from __future__ import annotations

import unittest
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, MailRule
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_rules import (
    RuleData,
    create_rule,
    move_rule,
    rule_from_message,
    sample_matches,
    update_rule,
)

from .mail_factories import inbox_message, mail_world, with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class RuleServiceTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.ctx = self.c.ctx()

    def data(self, **values: Any) -> RuleData:
        fields: dict[str, Any] = {
            "name": "Oficios de la interventoría",
            "project_id": self.c.project.pk,
            "type_id": self.c.oficio.pk,
            "action": "file",
            "party_domain": "Interventoria.com",
        }
        fields.update(values)
        return RuleData(**fields)

    def test_create_with_the_next_priority(self) -> None:
        first = create_rule(self.ctx, self.data())
        second = create_rule(self.ctx, self.data(name="Otra", subject_terms=(" acta ", "acta", "")))
        self.assertEqual((first.priority, second.priority), (1, 2))
        self.assertEqual(
            (first.party_domain, second.subject_terms), ("interventoria.com", ["acta"])
        )
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.MAIL_RULE_CREATED).exists())

    def test_validation(self) -> None:
        cases = [
            self.data(party_domain=""),  # sin condiciones
            self.data(name=""),
            self.data(party_email="no-es-correo"),
            self.data(party_domain="sin punto"),
            self.data(subject_terms=tuple(f"t{n}" for n in range(21))),
            self.data(action="otra"),
            self.data(project_id=self.c.org.pk),
        ]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(CorrespondenceRejected):
                create_rule(self.ctx, data)
        self.c.oficio.is_active = False
        self.c.oficio.save()
        with self.assertRaises(CorrespondenceRejected):
            create_rule(self.ctx, self.data())

    def test_move_swaps_priorities(self) -> None:
        first = create_rule(self.ctx, self.data(name="A"))
        second = create_rule(self.ctx, self.data(name="B"))
        third = create_rule(self.ctx, self.data(name="C"))
        move_rule(self.ctx, third.pk, up=True)
        names = list(MailRule.objects.order_by("priority").values_list("name", flat=True))
        self.assertEqual(names, ["A", "C", "B"])
        move_rule(self.ctx, first.pk, up=True)  # ya es la primera: no cambia
        move_rule(self.ctx, first.pk, up=False)
        names = list(MailRule.objects.order_by("priority").values_list("name", flat=True))
        self.assertEqual(names, ["C", "A", "B"])
        self.assertEqual(MailRule.objects.get(pk=second.pk).priority, 3)

    def test_update_and_permissions(self) -> None:
        rule = create_rule(self.ctx, self.data())
        updated = update_rule(self.ctx, rule.pk, self.data(is_active=False, action="inbox"))
        self.assertEqual((updated.is_active, updated.action), (False, "inbox"))
        with self.assertRaises(PermissionDenied):
            create_rule(self.c.ctx(self.c.contributor), self.data())

    def test_sample_against_the_last_inbox_messages(self) -> None:
        inbox_message(
            self.c, self.w.account, from_address="ana@interventoria.com", subject="Acta 1"
        )
        inbox_message(self.c, self.w.account, from_address="x@otra.co", subject="Acta 2")
        inbox_message(self.c, self.w.account, from_address="ana@interventoria.com",
                      subject="Acta 3", outcome="too_large")  # fmt: skip
        found = sample_matches(self.ctx, self.data())
        self.assertEqual([m.subject for m in found], ["Acta 1"])
        self.assertFalse(MailRule.objects.exists())
        by_terms = sample_matches(self.ctx, self.data(party_domain="", subject_terms=("ACTA",)))
        self.assertEqual(sorted(m.subject for m in by_terms), ["Acta 1", "Acta 2"])

    def test_rule_from_a_message(self) -> None:
        message = inbox_message(
            self.c, self.w.account, subject="RE: RV: Acta de vecindad",
            proposed_project=self.c.project, proposed_type=self.c.oficio,
        )  # fmt: skip
        initial = rule_from_message(message)
        self.assertEqual(
            (
                initial["party_email"],
                initial["subject_terms"],
                initial["project"],
                initial["folder"],
            ),
            ("ana@interventoria.com", "Acta de vecindad", str(self.c.project.pk), "inbox"),
        )
        sent = inbox_message(self.c, self.w.account, folder_role="sent",
                             to_addresses=["compras@proveedor.co"], subject="Pedido")  # fmt: skip
        self.assertEqual(rule_from_message(sent)["party_email"], "compras@proveedor.co")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_rules.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.mail_rules'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/mail_rules.py`:

```python
"""Reglas de clasificación (correspondencia C2, spec 1.4 y 6.2).

- Las gestiona el Gestor de toda la organización, con la organización bloqueada (así la prioridad
  nueva, `max + 1`, no se repite). No se borran: se desactivan.
- Subir o bajar intercambia la prioridad con la vecina; la unicidad `(org, priority)` es diferida
  y se comprueba al final de la transacción (⚑D19).
- "Probar regla" evalúa la regla del formulario, sin guardarla, contra los últimos 50 correos de
  la bandeja con la misma función que la ingesta (`classify.rule_matches`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Max
from django.http import Http404

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    CommunicationType,
    CorrespondenceEntity,
    MailAccount,
    MailMessage,
    MailOutcome,
    MailRule,
    Project,
    RuleAction,
    RuleFolder,
)
from suno.core.policies import can_manage_mail_ingest
from suno.core.scoping import lock_organization, scoped_qs

from .classify import MailContext, rule_matches
from .common import CorrespondenceRejected
from .eml import Address, HeaderInfo
from .mail_ingest import entity_parties, rule_spec

__all__ = [
    "SAMPLE_SIZE",
    "RuleData",
    "create_rule",
    "move_rule",
    "rule_errors",
    "rule_from_message",
    "sample_matches",
    "update_rule",
]

SAMPLE_SIZE = 50
MAX_NAME = 120
MAX_TERMS = 20
MAX_TERM = 120
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_REPLY_PREFIX = re.compile(r"^\s*((re|rv|fw|fwd|reenviar|respuesta)\s*:\s*)+", re.IGNORECASE)


@dataclass(frozen=True)
class RuleData:
    name: str
    project_id: UUID
    type_id: UUID
    action: str
    folder: str = "any"
    account_id: UUID | None = None
    party_email: str = ""
    party_domain: str = ""
    party_entity_id: UUID | None = None
    subject_terms: tuple[str, ...] = ()
    requires_response: bool | None = None
    is_active: bool = True

    def cleaned_terms(self) -> list[str]:
        terms: list[str] = []
        for term in self.subject_terms:
            value = " ".join(term.split())
            if value and value not in terms:
                terms.append(value)
        return terms


def rule_errors(data: RuleData) -> list[str]:
    errors: list[str] = []
    if not data.name.strip():
        errors.append("Escribe el nombre de la regla.")
    elif len(data.name.strip()) > MAX_NAME:
        errors.append(f"El nombre pasa de {MAX_NAME} caracteres.")
    if data.action not in RuleAction.values:
        errors.append("Elige qué hace la regla.")
    if data.folder not in RuleFolder.values:
        errors.append("Elige la carpeta.")
    email = data.party_email.strip().lower()
    if email:
        try:
            validate_email(email)
        except ValidationError:
            errors.append("El correo de la parte no es válido.")
    domain = data.party_domain.strip().lower().lstrip("@")
    if domain and (len(domain) > 253 or not _DOMAIN.match(domain)):
        errors.append("El dominio no es válido (por ejemplo interventoria.com).")
    terms = data.cleaned_terms()
    if len(terms) > MAX_TERMS:
        errors.append(f"Una regla lleva como mucho {MAX_TERMS} términos.")
    if any(len(term) > MAX_TERM for term in terms):
        errors.append(f"Un término pasa de {MAX_TERM} caracteres.")
    if not (email or domain or data.party_entity_id or terms):
        errors.append(
            "Una regla necesita al menos una condición: correo, dominio, entidad o términos."
        )
    return errors


def _fields(ctx: RequestContext, data: RuleData, keep: MailRule | None) -> dict[str, Any]:
    errors: list[str] = []
    if not scoped_qs(ctx, Project).filter(pk=data.project_id).exists():
        errors.append("Elige una obra de la organización.")
    kind = scoped_qs(ctx, CommunicationType).filter(pk=data.type_id).first()
    if kind is None or (not kind.is_active and (keep is None or keep.type_id != kind.pk)):
        errors.append("Elige un tipo de comunicación activo.")
    if data.party_entity_id is not None:
        entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=data.party_entity_id).first()
        if entity is None or (
            not entity.is_active and (keep is None or keep.party_entity_id != entity.pk)
        ):
            errors.append("Elige una entidad activa del directorio.")
    if (
        data.account_id is not None
        and not scoped_qs(ctx, MailAccount).filter(pk=data.account_id).exists()
    ):
        errors.append("Elige una cuenta de la organización.")
    if errors:
        raise CorrespondenceRejected(errors)
    return {
        "name": data.name.strip(),
        "is_active": data.is_active,
        "account_id": data.account_id,
        "folder": data.folder,
        "party_email": data.party_email.strip().lower(),
        "party_domain": data.party_domain.strip().lower().lstrip("@"),
        "party_entity_id": data.party_entity_id,
        "subject_terms": data.cleaned_terms(),
        "project_id": data.project_id,
        "type_id": data.type_id,
        "requires_response": data.requires_response,
        "action": data.action,
    }


def _metadata(rule: MailRule) -> dict[str, Any]:
    return {
        "name": rule.name,
        "priority": rule.priority,
        "is_active": rule.is_active,
        "action": rule.action,
        "project": str(rule.project_id),
        "type": str(rule.type_id),
    }


def _check(ctx: RequestContext) -> None:
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied


def create_rule(ctx: RequestContext, data: RuleData) -> MailRule:
    _check(ctx)
    errors = rule_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        values = _fields(ctx, data, None)
        top = scoped_qs(ctx, MailRule).aggregate(top=Max("priority"))["top"] or 0
        rule = scoped_qs(ctx, MailRule).create(
            org_id=ctx.org_id, priority=top + 1, created_by_id=ctx.user_id, **values
        )
        audit.record(
            ctx,
            action=AuditAction.MAIL_RULE_CREATED,
            target=f"mail_rule:{rule.pk}",
            metadata=_metadata(rule),
        )
    return rule


def _locked(ctx: RequestContext, rule_id: UUID) -> MailRule:
    found = scoped_qs(ctx, MailRule).select_for_update().filter(pk=rule_id).first()
    if found is None:
        raise Http404
    return found


def update_rule(ctx: RequestContext, rule_id: UUID, data: RuleData) -> MailRule:
    _check(ctx)
    errors = rule_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        rule = _locked(ctx, rule_id)
        values = _fields(ctx, data, rule)
        changed = [name for name, value in values.items() if getattr(rule, name) != value]
        for name, value in values.items():
            setattr(rule, name, value)
        rule.updated_by_id = ctx.user_id
        rule.save()
        audit.record(
            ctx,
            action=AuditAction.MAIL_RULE_UPDATED,
            target=f"mail_rule:{rule.pk}",
            metadata={**_metadata(rule), "changed": changed},
        )
    return rule


def move_rule(ctx: RequestContext, rule_id: UUID, up: bool) -> MailRule:
    """Intercambia la prioridad con la regla de arriba (`up`) o la de abajo."""
    _check(ctx)
    with transaction.atomic():
        lock_organization(ctx)
        rule = _locked(ctx, rule_id)
        rows = scoped_qs(ctx, MailRule).select_for_update()
        neighbor = (
            rows.filter(priority__lt=rule.priority).order_by("-priority").first()
            if up
            else rows.filter(priority__gt=rule.priority).order_by("priority").first()
        )
        if neighbor is None:
            return rule
        before = rule.priority
        rule.priority, neighbor.priority = neighbor.priority, rule.priority
        rule.save(update_fields=["priority"])
        neighbor.save(update_fields=["priority"])
        audit.record(
            ctx,
            action=AuditAction.MAIL_RULE_MOVED,
            target=f"mail_rule:{rule.pk}",
            metadata={"name": rule.name, "before": before, "after": rule.priority},
        )
    return rule


def _headers(message: MailMessage) -> HeaderInfo:
    return HeaderInfo(
        sender=Address(message.from_name, message.from_address) if message.from_address else None,
        to=tuple(Address("", email) for email in message.to_addresses),
        cc=tuple(Address("", email) for email in message.cc_addresses),
        bcc=(),
        subject=message.subject,
        message_id=message.message_id,
        in_reply_to="",
        references=(),
        sent_at=message.sent_at,
    )


def sample_matches(ctx: RequestContext, data: RuleData) -> list[MailMessage]:
    """Los correos de la bandeja (los 50 más recientes) que la regla tomaría."""
    _check(ctx)
    errors = rule_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    draft = MailRule(
        id=uuid4(),
        org_id=ctx.org_id,
        priority=1,
        **{**_fields(ctx, data, None), "is_active": True},
    )
    emails, domains = entity_parties(ctx, [data.party_entity_id])
    spec = rule_spec(
        draft, emails.get(data.party_entity_id, ()), domains.get(data.party_entity_id, ())
    )
    sample = (
        scoped_qs(ctx, MailMessage)
        .select_related("account")
        .filter(outcome=MailOutcome.INBOX)
        .order_by("-received_at")[:SAMPLE_SIZE]
    )
    return [
        message
        for message in sample
        if rule_matches(
            spec,
            MailContext(
                account_id=message.account_id,
                mode=message.account.mode,
                folder=message.folder_role,
            ),
            _headers(message),
        )
    ]


def rule_from_message(message: MailMessage) -> dict[str, Any]:
    """Valores iniciales de "Crear regla a partir de este correo": la parte y el asunto sin
    `RE:`/`RV:`."""
    party = message.from_address if message.folder_role == "inbox" else ""
    if message.folder_role == "sent" and message.to_addresses:
        party = message.to_addresses[0]
    subject = _REPLY_PREFIX.sub("", message.subject).strip()[:MAX_TERM]
    return {
        "name": (subject or party)[:MAX_NAME],
        "account": str(message.account_id),
        "folder": message.folder_role,
        "party_email": party,
        "subject_terms": subject,
        "project": str(message.proposed_project_id) if message.proposed_project_id else "",
        "type": str(message.proposed_type_id) if message.proposed_type_id else "",
        "action": "inbox",
    }
```

- [ ] **Step 4: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_rules.py`
Expected: PASS (6 passed).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/mail_rules.py server/suno/correspondence/tests/test_mail_rules.py
git commit -m "feat(correspondencia): reglas de clasificación con orden, prueba y prellenado (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: La bandeja "Por clasificar"

Spec 1.3, 5 y 6.3–6.5 con ⚑D16 y ⚑D28.

**Files:**
- Create: `server/suno/correspondence/mail_inbox.py`
- Test: `server/suno/correspondence/tests/test_mail_inbox.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_inbox.py`:

```python
"""Correspondencia C2, spec 5 y 6.3: visibilidad de la bandeja por obra, descarte y radicación
desde la bandeja con el `.eml` ya ligado."""

from __future__ import annotations

import unittest
from datetime import date

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase

from suno.core.access import AccessScope, SectionRole
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, CommunicationFile, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_inbox import (
    discard_message,
    get_message,
    inbox_count,
    inbox_rows,
    mail_origin,
    staged_from_message,
)
from suno.correspondence.mail_sync import ingest_context, sync_account
from suno.correspondence.services import MAIL_TAKEN, register_communication

from .factories import data, grant_correspondence
from .mail_factories import inbox_message, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class VisibilityTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.mine = inbox_message(self.c, self.w.account, proposed_project=self.c.project)
        self.other = inbox_message(self.c, self.w.account, proposed_project=self.c.other_project)
        self.loose = inbox_message(self.c, self.w.account)
        inbox_message(self.c, self.w.account, outcome="too_large")
        # Solo la obra principal, como Colaborador.
        grant_correspondence(self.c, self.c.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[self.c.project])  # fmt: skip

    def test_organization_scope_sees_everything_pending(self) -> None:
        self.assertEqual(inbox_rows(self.c.ctx()).count(), 4)
        self.assertEqual(list(inbox_rows(self.c.ctx(), self.c.project)), [self.mine])
        self.assertEqual(inbox_count(self.c.ctx(), self.c.project), 1)

    def test_project_scope_sees_only_its_projects(self) -> None:
        ctx = self.c.ctx(self.c.contributor)
        self.assertEqual(list(inbox_rows(ctx)), [self.mine])
        for hidden in (self.other, self.loose):
            with self.subTest(message=hidden.pk), self.assertRaises(Http404):
                get_message(ctx, hidden.pk)

    def test_another_organization_sees_nothing(self) -> None:
        stranger = mail_world("Ajena").corr.ctx()
        self.assertEqual(inbox_rows(stranger).count(), 0)
        with self.assertRaises(Http404):
            get_message(stranger, self.mine.pk)


@skip_without_db
class DiscardTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr

    def test_discard_needs_a_reason_and_a_manager(self) -> None:
        message = inbox_message(self.c, self.w.account, proposed_project=self.c.project)
        with self.assertRaises(CorrespondenceRejected):
            discard_message(self.c.ctx(), message.pk, "no")
        with self.assertRaises(PermissionDenied):
            discard_message(self.c.ctx(self.c.contributor), message.pk, "Publicidad")
        done = discard_message(self.c.ctx(), message.pk, "  Publicidad   del proveedor ")
        self.assertEqual(
            (done.outcome, done.discard_reason, done.discarded_by),
            ("discarded", "Publicidad del proveedor", self.c.admin),
        )
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.MAIL_MESSAGE_DISCARDED).exists()
        )
        with self.assertRaises(CorrespondenceRejected):
            discard_message(self.c.ctx(), message.pk, "Otra vez")

    def test_a_project_manager_discards_only_in_his_projects(self) -> None:
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER,
                             scope=AccessScope.PROJECTS, projects=[self.c.project])  # fmt: skip
        ctx = self.c.ctx(self.c.contributor)
        mine = inbox_message(self.c, self.w.account, proposed_project=self.c.project)
        discard_message(ctx, mine.pk, "No es de la obra")
        loose = inbox_message(self.c, self.w.account)
        with self.assertRaises(Http404):
            discard_message(ctx, loose.pk, "No es de la obra")


@skip_without_db
class FileFromInboxTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.w.mailbox.folders["INBOX"].add(1, eml(message_id="<q@x>"), date(2026, 3, 17))
        sync_account(
            ingest_context(self.c.org.pk), self.w.account.pk, force=True, **self.w.run_kwargs()
        )
        self.message = MailMessage.objects.get()

    def test_the_staged_files_are_the_ones_already_registered(self) -> None:
        staged = staged_from_message(self.message)
        self.assertEqual([f.role for f in staged.files], ["original", "attachment"])
        self.assertEqual(
            staged.parsed.sender.email if staged.parsed else "", "ana@interventoria.com"
        )

    def test_filing_marks_the_message_and_reuses_the_blobs(self) -> None:
        ctx = self.c.ctx()
        staged = staged_from_message(self.message)
        token = files.sign_upload(ctx, self.c.project, staged.files, message_id="<q@x>",
                                  mail_message=str(self.message.pk))  # fmt: skip
        communication = register_communication(ctx, self.c.project, data(self.c), token)
        self.message.refresh_from_db()
        self.assertEqual(
            (self.message.outcome, self.message.communication), ("filed", communication)
        )
        self.assertEqual(self.message.filed_by, self.c.admin)
        blobs = set(
            CommunicationFile.objects.filter(communication=communication).values_list(
                "blob_id", flat=True
            )
        )
        self.assertIn(self.message.blob_id, blobs)
        self.assertEqual(communication.message_id, "<q@x>")
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.MAIL_MESSAGE_FILED).exists())
        self.assertIn("radicado desde la bandeja", mail_origin(ctx, communication))
        # Un segundo intento con otro formulario no lo radica dos veces.
        token = files.sign_upload(
            ctx, self.c.project, staged.files, mail_message=str(self.message.pk)
        )
        with self.assertRaises(CorrespondenceRejected) as caught:
            register_communication(ctx, self.c.project, data(self.c), token)
        self.assertEqual(caught.exception.errors, [MAIL_TAKEN])

    def test_a_too_large_message_cannot_be_filed_from_the_inbox(self) -> None:
        big = inbox_message(self.c, self.w.account, outcome="too_large")
        with self.assertRaises(CorrespondenceRejected):
            staged_from_message(big)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_inbox.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.mail_inbox'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/mail_inbox.py` (el `select_for_update(of=("self",))` del descarte es obligatorio: con `select_related` de un FK nulo, PostgreSQL rechaza `FOR UPDATE` sobre el lado nulo del `LEFT JOIN`):

```python
"""La bandeja "Por clasificar" (correspondencia C2, spec 1.3, 5 y 6.3).

- **Ver** (spec 5): un correo con obra propuesta lo ve quien lee la correspondencia de esa obra
  (`readable_projects`); uno sin obra, solo quien tiene la sección con alcance de toda la
  organización (`can_read_unassigned_mail`). Lo que no se ve es un 404 (RD-11).
- **Radicar** es el formulario de C1 (`views.new` con `?correo=`), prellenado con lo que ya se
  guardó al leer el correo y con su `.eml` y anexos ya registrados (⚑D16): no se vuelve a leer
  el almacén.
- **Descartar** pide un motivo (≥ 5 letras), con el correo bloqueado y auditoría. Nada se borra.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q, QuerySet
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    MailMessage,
    MailOutcome,
    Project,
)
from suno.core.policies import (
    can_discard_mail,
    can_discard_unassigned_mail,
    can_read_unassigned_mail,
)
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .common import CorrespondenceRejected
from .eml import Address, ParsedEmail
from .files import Staged, StagedFile

__all__ = [
    "MIN_DISCARD",
    "PENDING",
    "account_counters",
    "can_discard",
    "discard_message",
    "get_message",
    "inbox_count",
    "inbox_rows",
    "mail_origin",
    "staged_from_message",
    "visible_messages",
]

MIN_DISCARD = 5
MAX_DISCARD = 500
#: Lo que espera a alguien: por clasificar y demasiado grande.
PENDING = (MailOutcome.INBOX, MailOutcome.TOO_LARGE)
REASON_TEXT = {
    "thread": "hilo",
    "reserved_number": "radicado reservado",
    "rule": "regla",
    "default_project": "obra por defecto",
    "none": "sin coincidencia",
    "unreadable": "no se pudo leer",
}


def visible_messages(ctx: RequestContext) -> QuerySet[MailMessage]:
    projects = readable_projects(ctx)
    visible = Q(proposed_project__in=projects)
    if can_read_unassigned_mail(ctx, ctx.org_id):
        visible |= Q(proposed_project__isnull=True)
    return scoped_qs(ctx, MailMessage).filter(visible)


def inbox_rows(ctx: RequestContext, project: Project | None = None) -> QuerySet[MailMessage]:
    rows = visible_messages(ctx).filter(outcome__in=PENDING)
    if project is not None:
        rows = rows.filter(proposed_project=project)
    return rows.select_related(
        "account", "rule", "proposed_project", "proposed_type", "proposed_entity"
    ).order_by("-received_at")


def inbox_count(ctx: RequestContext, project: Project) -> int:
    return scoped_qs(ctx, MailMessage).filter(outcome__in=PENDING, proposed_project=project).count()


def get_message(ctx: RequestContext, message_id: UUID) -> MailMessage:
    found = (
        visible_messages(ctx)
        .select_related("account", "rule", "proposed_project", "proposed_type")
        .filter(pk=message_id)
        .first()
    )
    if found is None:
        raise Http404
    return found


def can_discard(ctx: RequestContext, message: MailMessage) -> bool:
    if message.proposed_project is not None:
        return can_discard_mail(ctx, message.proposed_project)
    return can_discard_unassigned_mail(ctx, ctx.org_id)


def discard_message(ctx: RequestContext, message_id: UUID, reason: str) -> MailMessage:
    text = " ".join(reason.split())
    if len(text) < MIN_DISCARD:
        raise CorrespondenceRejected([f"Escribe el motivo (al menos {MIN_DISCARD} letras)."])
    if len(text) > MAX_DISCARD:
        raise CorrespondenceRejected([f"El motivo pasa de {MAX_DISCARD} caracteres."])
    get_message(ctx, message_id)
    with transaction.atomic():
        message = (
            scoped_qs(ctx, MailMessage)
            .select_for_update(of=("self",))
            .select_related("proposed_project")
            .get(pk=message_id)
        )
        if not can_discard(ctx, message):
            raise PermissionDenied
        if message.outcome not in PENDING:
            raise CorrespondenceRejected(["Este correo ya se radicó o se descartó."])
        message.outcome = str(MailOutcome.DISCARDED)
        message.discarded_by_id = ctx.user_id
        message.discarded_at = timezone.now()
        message.discard_reason = text
        message.save(update_fields=["outcome", "discarded_by", "discarded_at", "discard_reason"])
        audit.record(
            ctx,
            action=AuditAction.MAIL_MESSAGE_DISCARDED,
            target=f"mail_message:{message.pk}",
            metadata={
                "account": str(message.account_id),
                "project": str(message.proposed_project_id)
                if message.proposed_project_id
                else None,
                "reason": text,
            },
        )
    return message


def staged_from_message(message: MailMessage) -> Staged:
    """El `Staged` de C1 armado con lo que guardó la ingesta (⚑D16)."""
    if message.outcome != MailOutcome.INBOX or not message.files:
        raise CorrespondenceRejected(
            ["Este correo no se descargó completo: radícalo a mano desde el webmail."]
        )
    try:
        files = tuple(StagedFile.from_list(row) for row in message.files)
    except (TypeError, ValueError) as exc:
        raise CorrespondenceRejected(["Los archivos del correo no son válidos."]) from exc
    sender = Address(message.from_name, message.from_address) if message.from_address else None
    parsed = None
    if sender is not None:
        parsed = ParsedEmail(
            sender=sender,
            to=tuple(Address("", email) for email in message.to_addresses),
            cc=tuple(Address("", email) for email in message.cc_addresses),
            subject=message.subject,
            sent_on=timezone.localtime(message.sent_at or message.received_at).date(),
            message_id=message.message_id,
            body=message.body,
            attachments=(),
        )
    return Staged(kind="eml", files=files, parsed=parsed)


def account_counters(ctx: RequestContext) -> dict[Any, dict[str, int]]:
    """Por cuenta, lo de los últimos 7 días: radicados, en bandeja y descartados (spec 6.1)."""
    since = timezone.now() - timedelta(days=7)
    rows = (
        scoped_qs(ctx, MailMessage)
        .filter(received_at__gte=since)
        .values("account_id")
        .annotate(
            filed=Count("pk", filter=Q(outcome=MailOutcome.FILED)),
            inbox=Count("pk", filter=Q(outcome__in=PENDING)),
            discarded=Count("pk", filter=Q(outcome=MailOutcome.DISCARDED)),
        )
    )
    return {
        row["account_id"]: {
            "filed": row["filed"],
            "inbox": row["inbox"],
            "discarded": row["discarded"],
        }
        for row in rows
    }


def mail_origin(ctx: RequestContext, communication: Communication) -> str:
    """Spec 6.5: "Llegó por correo: cuenta, carpeta, regla o hilo"."""
    message = (
        scoped_qs(ctx, MailMessage)
        .select_related("account", "rule", "filed_by")
        .filter(communication=communication)
        .order_by("received_at")
        .first()
    )
    if message is None:
        return ""
    folder = "Recibidos" if message.folder_role == "inbox" else "Enviados"
    if message.filed_by is not None:
        how = f"radicado desde la bandeja por {message.filed_by}"
    elif message.rule is not None:
        how = f"regla «{message.rule.name}»"
    else:
        how = REASON_TEXT.get(message.reason, message.reason)
    return f"{message.account.address} · {folder} · {how}"
```

- [ ] **Step 4: Correrlas**

Run: `RUN suno/correspondence/tests/test_mail_inbox.py`
Expected: PASS (8 passed).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/mail_inbox.py server/suno/correspondence/tests/test_mail_inbox.py
git commit -m "feat(correspondencia): bandeja Por clasificar con visibilidad por obra y descarte (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14: El periódico, "Sincronizar ahora" y la rotación de llaves

Spec 2 (periódico `correspondence.sync_mail`, `JOB_MAIL_SYNC_INTERVAL_SECONDS`) y 4.1 (rotación), con ⚑D11 y ⚑D26.

**Files:**
- Modify: `server/suno/jobs/periodic.py`, `server/suno/jobs/tests/test_kill9.py`
- Create: `server/suno/management/commands/rotate_mail_secrets.py`
- Test: `server/suno/correspondence/tests/test_mail_jobs.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_jobs.py`:

```python
"""Correspondencia C2: el periódico `correspondence.sync_mail`, "Sincronizar ahora" por la cola,
la rotación de llaves y los datos de demo."""

from __future__ import annotations

import io
import unittest
import uuid
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Job, MailAccount, MailMessage
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.imap import ImapSession
from suno.correspondence.mail_accounts import MAIL_SYNC_ACCOUNT, request_sync
from suno.correspondence.mail_secrets import decrypt_secret
from suno.jobs import periodic
from suno.jobs.queue import JobRecord
from suno.jobs.registry import handler_for

from .imap_fake import public_resolver
from .mail_factories import KEY, OLD_KEY, PASSWORD, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class RegistryTests(unittest.TestCase):
    def test_the_periodic_and_the_one_off_are_registered(self) -> None:
        self.assertIn(periodic.MAIL_SYNC, {p.type for p in periodic.PERIODIC_JOBS})
        self.assertEqual(periodic.ONE_OFF_JOBS, (MAIL_SYNC_ACCOUNT,))
        self.assertIsNone(periodic.periodic_for(MAIL_SYNC_ACCOUNT))
        self.assertIsNotNone(handler_for(periodic.MAIL_SYNC))
        self.assertIsNotNone(handler_for(MAIL_SYNC_ACCOUNT))


@skip_without_db
class HandlerTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))
        # El handler usa la red de producción: el resolvedor y la conexión se cambian por los
        # falsos (la sesión es la real, sobre el servidor en memoria).
        real = ImapSession.open
        network = self.w.network

        def open_fake(target: Any, username: str, password: str, **_: Any) -> ImapSession:
            return real(target, username, password, timeout=5, connector=network.connector)

        for patcher in (
            mock.patch.object(ImapSession, "open", side_effect=open_fake),
            mock.patch("suno.correspondence.mail_net.socket.getaddrinfo", public_resolver()),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def record(self, job_type: str, payload: dict[str, str] | None = None) -> JobRecord:
        return JobRecord(
            id=uuid.uuid4(), org_id=self.w.corr.org.pk, type=job_type, payload=payload or {},
            attempts=1, max_attempts=1,
        )  # fmt: skip

    def test_the_periodic_reads_the_organization(self) -> None:
        handler = handler_for(periodic.MAIL_SYNC)
        assert handler is not None
        output = handler(self.record(periodic.MAIL_SYNC))
        self.assertEqual(dict(output or {}), {"accounts": 1, "ok": 1, "inbox": 1})
        self.assertEqual(MailMessage.objects.count(), 1)

    def test_sync_now_reads_one_account_even_if_it_is_waiting(self) -> None:
        later = self.w.account.created_at + timedelta(days=1)
        MailAccount.objects.filter(pk=self.w.account.pk).update(next_sync_at=later)
        request_sync(self.w.ctx(), self.w.account.pk)
        job = Job.objects.get(type=MAIL_SYNC_ACCOUNT)
        handler = handler_for(MAIL_SYNC_ACCOUNT)
        assert handler is not None
        output = handler(self.record(MAIL_SYNC_ACCOUNT, job.payload))
        self.assertEqual(dict(output or {}), {"status": "ok", "inbox": 1, "partial": False})

    def test_an_account_of_another_organization_is_not_found(self) -> None:
        other = mail_world("Ajena")
        handler = handler_for(MAIL_SYNC_ACCOUNT)
        assert handler is not None
        output = handler(self.record(MAIL_SYNC_ACCOUNT, {"account": str(other.account.pk)}))
        self.assertEqual(dict(output or {}), {"status": "not_found"})
        self.assertEqual(
            dict(handler(self.record(MAIL_SYNC_ACCOUNT, {"account": "x"})) or {}),
            {"status": "not_found"},
        )


@skip_without_db
class RotateTests(TestCase):
    def test_rotate_re_encrypts_with_the_first_key(self) -> None:
        with_mail_settings(self)
        with override_settings(SUNO_MAIL_SECRET_KEYS=OLD_KEY):
            world = mail_world()
            old = bytes(MailAccount.objects.get(pk=world.account.pk).secret)
        with override_settings(SUNO_MAIL_SECRET_KEYS=f"{KEY},{OLD_KEY}"):
            out = io.StringIO()
            call_command("rotate_mail_secrets", stdout=out)
            self.assertIn("cifradas de nuevo: 1", out.getvalue())
        account = MailAccount.objects.get(pk=world.account.pk)
        self.assertNotEqual(bytes(account.secret), old)
        with override_settings(SUNO_MAIL_SECRET_KEYS=KEY):
            self.assertEqual(decrypt_secret(account.pk, account.secret), PASSWORD)
        event = AuditEvent.objects.get(action=AuditAction.MAIL_ACCOUNT_KEYS_ROTATED)
        self.assertEqual(event.metadata, {"rotated": 1, "undecryptable": 0})

    def test_a_secret_no_key_decrypts_is_counted_and_left(self) -> None:
        with_mail_settings(self)
        world = mail_world()
        MailAccount.objects.filter(pk=world.account.pk).update(secret=b"basura")
        out = io.StringIO()
        call_command("rotate_mail_secrets", stdout=out)
        self.assertIn("Sin descifrar: 1", out.getvalue())
        self.assertEqual(bytes(MailAccount.objects.get(pk=world.account.pk).secret), b"basura")
```

`test_kill9.py` afirma que todo handler registrado es periódico; ahora hay uno puntual:

```diff
--- a/server/suno/jobs/tests/test_kill9.py
+++ b/server/suno/jobs/tests/test_kill9.py
@@ -298,7 +298,7 @@ class KillNineRecoveryTests(TransactionTestCase):
         self.assertNotIn(RECOVERABLE, registered_types())
         self.assertEqual(
             registered_types(),
-            {definition.type for definition in periodic.PERIODIC_JOBS},
+            {definition.type for definition in periodic.PERIODIC_JOBS} | set(periodic.ONE_OFF_JOBS),
         )
 
 
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_jobs.py`
Expected: FAIL (`AttributeError: module 'suno.jobs.periodic' has no attribute 'MAIL_SYNC'` y `CommandError: Unknown command: 'rotate_mail_secrets'`).

- [ ] **Step 3: El periódico y el job puntual**

En `server/suno/jobs/periodic.py`:

```diff
--- a/server/suno/jobs/periodic.py
+++ b/server/suno/jobs/periodic.py
@@ -21,6 +21,11 @@ Los tres:
    `AXES_LOG_RETENTION_DAYS`, y los `nonce` gastados de los formularios de
    correspondencia de más de un día (C1). Plazos y motivo en
    `docs/seguridad/retencion.md`.
+5. `correspondence.sync_mail` — la lectura de las cuentas de correo de la
+   organización (correspondencia C2, `correspondence/mail_sync.py`). Sin llave
+   (`SUNO_MAIL_SECRET_KEYS`) no hace nada. Su hermano puntual,
+   `correspondence.sync_mail_account`, es el "Sincronizar ahora" de una cuenta:
+   no es periódico (no tiene entrada en `PERIODIC_JOBS`) y lo encola la web.
 
 Ninguno de los tres reimplementa nada: el Paso 19 aporta **cuándo** se llaman,
 que es exactamente donde los pasos 9 y 17 pusieron la frontera.
@@ -71,7 +76,11 @@ from django.utils import timezone
 from suno.attachments.services import collect_unconfirmed_uploads
 from suno.core import audit, ratelimit
 from suno.core.context import system_context
+from suno.core.models import MailAccount
+from suno.core.scoping import scoped_qs
 from suno.correspondence.files import purge_spent_tokens
+from suno.correspondence.mail_accounts import MAIL_SYNC_ACCOUNT
+from suno.correspondence.mail_sync import ingest_context, sync_account, sync_organization
 from suno.jobs import queue
 from suno.jobs.queue import JobRecord
 from suno.jobs.registry import register
@@ -79,6 +88,8 @@ from suno.sync.retention import purge_expired_tombstones
 
 __all__ = [
     "ATTACHMENT_GC",
+    "MAIL_SYNC",
+    "ONE_OFF_JOBS",
     "PERIODIC_JOBS",
     "PURGE_SECURITY_LOGS",
     "PURGE_TOMBSTONES",
@@ -93,6 +104,7 @@ QUEUE_REAP = "queue.reap"
 PURGE_TOMBSTONES = "sync.purge_tombstones"
 ATTACHMENT_GC = "attachments.gc_unconfirmed_uploads"
 PURGE_SECURITY_LOGS = "security.purge_logs"
+MAIL_SYNC = "correspondence.sync_mail"
 
 
 @dataclass(frozen=True, slots=True)
@@ -143,10 +155,20 @@ PERIODIC_JOBS: tuple[PeriodicJob, ...] = (
         interval=timedelta(seconds=settings.JOB_PURGE_SECURITY_LOGS_INTERVAL_SECONDS),
         max_attempts=3,
     ),
+    PeriodicJob(
+        type=MAIL_SYNC,
+        interval=timedelta(seconds=settings.JOB_MAIL_SYNC_INTERVAL_SECONDS),
+        # Una corrida fallida no se reintenta en caliente: la siguiente llega en 5 min y cada
+        # cuenta lleva su propia espera (`MailAccount.next_sync_at`).
+        max_attempts=1,
+    ),
 )
 
 _BY_TYPE: dict[str, PeriodicJob] = {periodic.type: periodic for periodic in PERIODIC_JOBS}
 
+#: Handlers registrados que **no** son periódicos: los encola alguien a mano (la web).
+ONE_OFF_JOBS: tuple[str, ...] = (MAIL_SYNC_ACCOUNT,)
+
 
 def periodic_for(job_type: str) -> PeriodicJob | None:
     return _BY_TYPE.get(job_type)
@@ -294,3 +316,26 @@ def run_purge_security_logs(record: JobRecord) -> Mapping[str, Any]:
             system_context(record.org_id), older_than=now - timedelta(days=1)
         ),
     }
+
+
+@register(MAIL_SYNC)
+def run_mail_sync(record: JobRecord) -> Mapping[str, Any]:
+    """Correspondencia C2: las cuentas de correo de la organización que toca leer. La salida son
+    recuentos (radicados, a la bandeja, repetidos…), nunca direcciones ni asuntos."""
+    return sync_organization(record.org_id)
+
+
+@register(MAIL_SYNC_ACCOUNT)
+def run_mail_sync_account(record: JobRecord) -> Mapping[str, Any]:
+    """ "Sincronizar ahora": una cuenta, sin esperar a su `next_sync_at`. El `id` viene del
+    `payload`, pero se busca **dentro de la organización del job**: un `id` de otra no existe."""
+    ctx = ingest_context(record.org_id)
+    raw = str(record.payload.get("account", ""))
+    try:
+        account_id = uuid.UUID(raw)
+    except ValueError:
+        return {"status": "not_found"}
+    if not scoped_qs(ctx, MailAccount).filter(pk=account_id).exists():
+        return {"status": "not_found"}
+    report = sync_account(ctx, account_id, force=True)
+    return {"status": report.status, **report.counts, "partial": report.partial}
```

- [ ] **Step 4: El comando**

`server/suno/management/commands/rotate_mail_secrets.py`:

```python
"""Vuelve a cifrar las contraseñas de las cuentas de correo con la primera llave de
`SUNO_MAIL_SECRET_KEYS` (correspondencia C2, spec 4.1, ⚑D11).

Procedimiento completo en `docs/operacion/incidentes.md`, "Rotar las llaves del correo":
poner la llave nueva **primera** (la vieja detrás), recrear `api` y `worker`, correr este
comando y, cuando diga que no queda ninguna con la llave vieja, quitarla. Idempotente. Una
contraseña que no se descifra con ninguna llave no se toca: se cuenta y la cuenta sigue con su
error hasta que el gestor escriba la contraseña de nuevo.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import system_context
from suno.core.models import MailAccount
from suno.core.scoping import scoped_qs
from suno.correspondence.mail_secrets import MailSecretError, ingest_configured, rotate_secret
from suno.correspondence.mail_sync import ingest_context
from suno.jobs.queue import organization_ids


class Command(BaseCommand):
    help = (
        "Vuelve a cifrar las contraseñas de correo con la primera llave de SUNO_MAIL_SECRET_KEYS."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        if not ingest_configured():
            raise CommandError("Falta SUNO_MAIL_SECRET_KEYS o una llave no es válida.")
        rotated = failed = 0
        for org_id in organization_ids():
            if not scoped_qs(system_context(org_id), MailAccount).exclude(secret=b"").exists():
                continue
            ctx = ingest_context(org_id)
            done = bad = 0
            with transaction.atomic():
                rows = scoped_qs(ctx, MailAccount).select_for_update().exclude(secret=b"")
                for account in rows:
                    try:
                        account.secret = rotate_secret(account.secret)
                    except MailSecretError:
                        bad += 1
                        continue
                    account.save(update_fields=["secret"])
                    done += 1
                if done or bad:
                    audit.record(
                        ctx,
                        action=AuditAction.MAIL_ACCOUNT_KEYS_ROTATED,
                        target=f"org:{org_id}",
                        metadata={"rotated": done, "undecryptable": bad},
                    )
            rotated += done
            failed += bad
        self.stdout.write(
            self.style.SUCCESS(
                f"Contraseñas cifradas de nuevo: {rotated}. Sin descifrar: {failed}."
            )
        )
```

- [ ] **Step 5: Correrlas, con las de la cola**

Run: `RUN suno/correspondence/tests/test_mail_jobs.py suno/jobs`
Expected: PASS (`test_mail_jobs.py`: 6 passed; `suno/jobs` como en la línea base: `bootstrap` ahora encola cinco periódicos por organización y las pruebas lo leen de `PERIODIC_JOBS`).

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/jobs/periodic.py server/suno/jobs/tests/test_kill9.py server/suno/management/commands/rotate_mail_secrets.py server/suno/correspondence/tests/test_mail_jobs.py
git commit -m "feat(correspondencia): periódico de lectura de correo, sincronizar ahora y rotación de llaves

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 15: La web: cuentas, reglas y bandeja

Spec 6 con ⚑D20 y ⚑D28. Sin JavaScript: "Usar los datos del proveedor", "Probar conexión" y "Probar regla" son botones del formulario (`accion`); las reglas se reordenan con ↑/↓ (POST). La bandeja de la organización filtra por obra; la de la obra muestra las que la proponen. "Radicar" elige la obra y abre el formulario de C1 con `?correo=`. El tablero suma la tarjeta "Por clasificar (N)" y el detalle de una comunicación dice "Llegó por correo".

**Files:**
- Create: `server/suno/correspondence/mail_forms.py`, `server/suno/correspondence/mail_views.py`
- Modify: `server/suno/correspondence/org_urls.py`, `server/suno/correspondence/urls.py`, `server/suno/correspondence/org_views.py`, `server/suno/correspondence/views.py`
- Create: `server/suno/core/templates/suno/correspondence/{mail_accounts,mail_account_form,mail_rules,mail_rule_form,mail_inbox,mail_inbox_file,project_inbox,_mail_inbox_table}.html`
- Modify: `server/suno/core/templates/suno/correspondence/{_org_nav,_nav,list,detail}.html`
- Test: `server/suno/correspondence/tests/test_mail_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_mail_views.py`:

```python
"""Correspondencia C2, spec 6 y 7 "Web" y "Permisos": humo de cada página, la matriz, accesos
cruzados entre organizaciones y la contraseña, que no aparece nunca."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.test import TestCase, override_settings

from suno.core.models import (
    Communication,
    Job,
    MailAccount,
    MailMessage,
    MailRule,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import TODAY
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import PASSWORD, inbox_message, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROOT = "/plataforma/correspondencia/"
#: Un `.eml` ya registrado (para que "Radicar" aparezca); no hace falta el objeto en el almacén.
FILES = [["original", "a" * 64, 10, "application/octet-stream", "correo.eml", "message/rfc822"]]


@skip_without_db
class MailPagesTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.client.force_login(self.c.admin)
        self.project_root = f"/plataforma/proyectos/{self.c.project.pk}/correspondencia/"

    def form(self, **values: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "provider": "gmail",
            "address": "gerencia@constructora.com",
            "host": "",
            "security": "ssl",
            "username": "",
            "password": "Clave-App-123",
            "mode": "personal",
            "default_project": str(self.c.project.pk),
            "since": (TODAY - timedelta(days=10)).isoformat(),
            "sent_folder": "",
            "accion": "guardar",
        }
        fields.update(values)
        return fields

    def test_smoke(self) -> None:
        message = inbox_message(
            self.c, self.w.account, proposed_project=self.c.project, files=FILES
        )
        rule = MailRule.objects.create(
            org=self.c.org, name="R", priority=1, party_domain="x.co", project=self.c.project,
            type=self.c.oficio, action="inbox", created_by=self.c.admin,
        )  # fmt: skip
        pages = [
            ROOT + "cuentas/", ROOT + "cuentas/nueva/", f"{ROOT}cuentas/{self.w.account.pk}/",
            ROOT + "reglas/", ROOT + "reglas/nueva/", f"{ROOT}reglas/{rule.pk}/editar/",
            f"{ROOT}reglas/nueva/?correo={message.pk}", ROOT + "por-clasificar/",
            f"{ROOT}por-clasificar/?obra={self.c.project.pk}",
            self.project_root + "por-clasificar/", self.project_root,
        ]  # fmt: skip
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        board = self.client.get(self.project_root)
        self.assertContains(board, "Por clasificar (1)")
        self.assertContains(self.client.get(ROOT), "Cuentas de correo")

    def test_create_an_account_from_the_form(self) -> None:
        response = self.client.post(ROOT + "cuentas/nueva/", self.form())
        self.assertRedirects(response, ROOT + "cuentas/", fetch_redirect_response=False)
        account = MailAccount.objects.get(address="gerencia@constructora.com")
        self.assertEqual(
            (account.host, account.port, account.username),
            ("imap.gmail.com", 993, "gerencia@constructora.com"),
        )
        page = self.client.get(f"{ROOT}cuentas/{account.pk}/")
        self.assertNotContains(page, "Clave-App-123")
        self.assertNotContains(page, bytes(account.secret).decode())

    def test_preset_without_saving(self) -> None:
        page = self.client.post(
            ROOT + "cuentas/nueva/", self.form(accion="precargar", provider="hostinger")
        )
        self.assertContains(page, 'value="imap.hostinger.com"')
        self.assertNotContains(page, "Clave-App-123")
        self.assertFalse(MailAccount.objects.filter(address="gerencia@constructora.com").exists())

    def test_probe_uses_the_stored_password_and_shows_the_folders(self) -> None:
        from suno.correspondence.imap import ImapSession

        mailbox = FakeMailbox(username=self.w.account.username, password=PASSWORD)
        mailbox.folder("Enviados", flags=("\\Sent",))
        network = FakeNetwork(mailbox)
        real = ImapSession.open
        used: list[str] = []

        def open_fake(target: Any, username: str, password: str, **_: Any) -> Any:
            used.append(password)
            return real(target, username, password, timeout=5, connector=network.connector)

        data = self.form(
            provider="hostinger", address=self.w.account.address, host="imap.hostinger.com",
            password="", accion="probar", mode="dedicated", default_project="",
        )  # fmt: skip
        with (
            mock.patch("suno.correspondence.mail_accounts.ImapSession.open", side_effect=open_fake),
            mock.patch("suno.correspondence.mail_net.socket.getaddrinfo", public_resolver()),
        ):
            page = self.client.post(f"{ROOT}cuentas/{self.w.account.pk}/", data)
        self.assertContains(page, "Conexión correcta")
        self.assertContains(page, "Enviados")
        self.assertEqual(used, [PASSWORD])
        self.assertNotContains(page, PASSWORD)

    def test_account_actions(self) -> None:
        url = f"{ROOT}cuentas/{self.w.account.pk}/accion/"
        self.client.post(url, {"accion": "sincronizar"})
        self.assertTrue(Job.objects.filter(type="correspondence.sync_mail_account").exists())
        self.client.post(url, {"accion": "pausar"})
        self.assertEqual(MailAccount.objects.get(pk=self.w.account.pk).status, "paused")
        self.client.post(url, {"accion": "desactivar"})
        self.assertEqual(bytes(MailAccount.objects.get(pk=self.w.account.pk).secret), b"")

    def test_rules_from_the_web(self) -> None:
        data = {
            "name": "Actas", "is_active": "on", "account": "", "folder": "any", "party_email": "",
            "party_domain": "interventoria.com", "party_entity": "", "subject_terms": "acta, Acta",
            "project": str(self.c.project.pk), "type": str(self.c.oficio.pk),
            "requires_response": "", "action": "file",
        }  # fmt: skip
        inbox_message(self.c, self.w.account, subject="Acta de vecindad")
        tried = self.client.post(ROOT + "reglas/nueva/", {**data, "accion": "probar"})
        self.assertContains(tried, "la regla tomaría 1")
        self.assertFalse(MailRule.objects.exists())
        self.client.post(ROOT + "reglas/nueva/", {**data, "accion": "guardar"})
        self.client.post(ROOT + "reglas/nueva/", {**data, "name": "Otra", "accion": "guardar"})
        second = MailRule.objects.get(name="Otra")
        self.client.post(f"{ROOT}reglas/{second.pk}/mover/", {"hacia": "arriba"})
        self.assertEqual(MailRule.objects.get(name="Otra").priority, 1)
        self.assertEqual(MailRule.objects.get(name="Actas").subject_terms, ["acta", "Acta"])

    def test_discard_and_file_from_the_inbox(self) -> None:
        self.w.mailbox.folders["INBOX"].add(1, eml(message_id="<q@x>"), date(2026, 3, 17))
        sync_account(
            ingest_context(self.c.org.pk), self.w.account.pk, force=True, **self.w.run_kwargs()
        )
        message = MailMessage.objects.get()
        chooser = self.client.get(f"{ROOT}por-clasificar/{message.pk}/radicar/")
        self.assertContains(chooser, "Elige la obra")
        go = self.client.get(f"{ROOT}por-clasificar/{message.pk}/radicar/?obra={self.c.project.pk}")
        self.assertRedirects(
            go, f"{self.project_root}nueva/?correo={message.pk}", fetch_redirect_response=False
        )
        form = self.client.get(f"{self.project_root}nueva/?correo={message.pk}")
        self.assertContains(form, "Viene de la bandeja")
        self.assertContains(form, "correo.eml")
        self.assertContains(form, "Solicitud de información")
        bad = self.client.post(f"{ROOT}por-clasificar/{message.pk}/descartar/", {"reason": "x"})
        self.assertEqual(bad.status_code, 302)
        self.assertEqual(MailMessage.objects.get().outcome, "inbox")
        self.client.post(f"{ROOT}por-clasificar/{message.pk}/descartar/", {"reason": "Publicidad"})
        self.assertEqual(MailMessage.objects.get().outcome, "discarded")
        self.assertFalse(Communication.objects.exists())

    def test_communication_detail_says_it_came_by_mail(self) -> None:
        MailRule.objects.create(
            org=self.c.org, name="Todo de la interventoría", priority=1,
            party_domain="interventoria.com", project=self.c.project, type=self.c.informe,
            action="file", created_by=self.c.admin,
        )  # fmt: skip
        self.w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))
        sync_account(
            ingest_context(self.c.org.pk), self.w.account.pk, force=True, **self.w.run_kwargs()
        )
        communication = Communication.objects.get()
        page = self.client.get(f"{self.project_root}{communication.pk}/")
        self.assertContains(page, "Llegó por correo")
        self.assertContains(page, "regla «Todo de la interventoría»")
        self.assertContains(page, "Ingesta de correo")

    @override_settings(SUNO_MAIL_SECRET_KEYS="")
    def test_without_a_key_the_page_says_so(self) -> None:
        page = self.client.get(ROOT + "cuentas/")
        self.assertContains(page, "Ingesta no configurada")
        self.assertNotContains(page, "Vincular una cuenta")


@skip_without_db
class MailPermissionTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr

    def test_accounts_and_rules_only_for_the_organization_manager(self) -> None:
        for user in (self.c.contributor, self.c.viewer):
            self.client.force_login(user)
            for url in (ROOT + "cuentas/", ROOT + "reglas/", ROOT + "cuentas/nueva/"):
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
            page = self.client.get(ROOT + "por-clasificar/")
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "Cuentas de correo")

    def test_cross_organization_access_is_a_404(self) -> None:
        message = inbox_message(self.c, self.w.account, files=FILES)
        rule = MailRule.objects.create(
            org=self.c.org, name="R", priority=1, party_domain="x.co", project=self.c.project,
            type=self.c.oficio, action="inbox", created_by=self.c.admin,
        )  # fmt: skip
        other = mail_world("Ajena").corr
        self.client.force_login(other.admin)
        for url in (
            f"{ROOT}cuentas/{self.w.account.pk}/",
            f"{ROOT}reglas/{rule.pk}/editar/",
            f"{ROOT}por-clasificar/{message.pk}/radicar/",
            f"{ROOT}reglas/nueva/?correo={message.pk}",
            f"/plataforma/proyectos/{other.project.pk}/correspondencia/nueva/?correo={message.pk}",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        for url, payload in (
            (f"{ROOT}cuentas/{self.w.account.pk}/accion/", {"accion": "pausar"}),
            (f"{ROOT}reglas/{rule.pk}/mover/", {"hacia": "abajo"}),
            (f"{ROOT}por-clasificar/{message.pk}/descartar/", {"reason": "Publicidad"}),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, payload).status_code, 404)
        self.assertEqual(MailAccount.objects.get(pk=self.w.account.pk).status, "active")
        self.assertEqual(MailMessage.objects.get(pk=message.pk).outcome, "inbox")

    def test_the_admin_never_shows_the_secret(self) -> None:
        from django.contrib.admin.sites import site

        for model in (MailAccount, MailMessage, MailRule):
            self.assertFalse(site._registry[model].has_change_permission(mock.Mock()))  # noqa: SLF001
        self.assertIn("secret", site._registry[MailAccount].exclude or ())  # noqa: SLF001
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_mail_views.py`
Expected: FAIL (404 en `/plataforma/correspondencia/cuentas/`).

- [ ] **Step 3: Formularios**

`server/suno/correspondence/mail_forms.py`:

```python
"""Formularios de la ingesta de correo (correspondencia C2, spec 6). Sin JavaScript (ADR-0020):
"Usar los datos del proveedor" y "Probar" son envíos del formulario."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django import forms

from suno.core.models import (
    CommunicationType,
    CorrespondenceEntity,
    MailAccount,
    MailMode,
    MailProvider,
    MailSecurity,
    Project,
    RuleAction,
    RuleFolder,
)

from .mail_accounts import PROVIDERS, AccountData
from .mail_rules import RuleData

__all__ = ["AccountForm", "DiscardForm", "RuleForm"]

EMPTY = [("", "—")]
_TERMS = re.compile(r"[,;\n]+")
REQUIRES = [("", "Según el plazo del tipo"), ("1", "Sí"), ("0", "No")]


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class AccountForm(forms.Form):
    provider = forms.ChoiceField(label="Proveedor", choices=MailProvider.choices)
    address = forms.EmailField(label="Correo", max_length=254)
    host = forms.CharField(label="Servidor IMAP", max_length=253, required=False)
    security = forms.ChoiceField(
        label="Seguridad", choices=MailSecurity.choices, initial=MailSecurity.SSL
    )
    username = forms.CharField(
        label="Usuario (casi siempre, el mismo correo)", max_length=254, required=False
    )
    password = forms.CharField(
        label="Contraseña (o contraseña de aplicación)",
        max_length=512,
        required=False,
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}, render_value=False),
    )
    mode = forms.ChoiceField(label="Modo", choices=MailMode.choices, widget=forms.RadioSelect)
    default_project = forms.ChoiceField(label="Obra por defecto (opcional)", required=False)
    since = forms.DateField(label="Leer desde", widget=_date())
    sent_folder = forms.CharField(
        label="Carpeta de enviados (solo si no se detecta)", max_length=300, required=False
    )

    def __init__(self, *args: Any, projects: Iterable[Project], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["default_project"].choices = EMPTY + [(str(p.pk), p.name) for p in projects]

    def to_data(self) -> AccountData:
        values = self.cleaned_data
        project = values.get("default_project")
        address = values["address"].strip().lower()
        return AccountData(
            address=address,
            provider=values["provider"],
            host=values.get("host") or PROVIDERS[values["provider"]].host,
            security=values["security"],
            username=(values.get("username") or "").strip() or address,
            mode=values["mode"],
            since=values["since"],
            default_project_id=UUID(project) if project else None,
            sent_folder=values.get("sent_folder") or "",
        )

    @staticmethod
    def initial_for(account: MailAccount) -> dict[str, Any]:
        return {
            "provider": account.provider,
            "address": account.address,
            "host": account.host,
            "security": account.security,
            "username": account.username,
            "mode": account.mode,
            "default_project": str(account.default_project_id)
            if account.default_project_id
            else "",
            "since": account.since,
            "sent_folder": account.sent_folder,
        }


class RuleForm(forms.Form):
    name = forms.CharField(label="Nombre", max_length=120)
    is_active = forms.BooleanField(label="Activa", required=False, initial=True)
    account = forms.ChoiceField(label="Cuenta", required=False)
    folder = forms.ChoiceField(label="Carpeta", choices=RuleFolder.choices, initial="any")
    party_email = forms.EmailField(label="Correo exacto de la parte", required=False)
    party_domain = forms.CharField(label="Dominio de la parte", max_length=253, required=False)
    party_entity = forms.ChoiceField(label="Entidad del directorio", required=False)
    subject_terms = forms.CharField(
        label="El asunto contiene alguno de (separados por comas)",
        max_length=2500,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    project = forms.ChoiceField(label="Obra")
    type = forms.ChoiceField(label="Tipo")
    requires_response = forms.ChoiceField(
        label="Requiere respuesta", choices=REQUIRES, required=False
    )
    action = forms.ChoiceField(
        label="Qué hace", choices=RuleAction.choices, widget=forms.RadioSelect
    )

    def __init__(
        self,
        *args: Any,
        accounts: Iterable[MailAccount],
        entities: Iterable[CorrespondenceEntity],
        projects: Iterable[Project],
        types: Iterable[CommunicationType],
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["account"].choices = [("", "Todas las cuentas")] + [
            (str(a.pk), a.address) for a in accounts
        ]
        fields["party_entity"].choices = EMPTY + [(str(e.pk), e.name) for e in entities]
        fields["project"].choices = EMPTY + [(str(p.pk), p.name) for p in projects]
        fields["type"].choices = EMPTY + [(str(t.pk), t.name) for t in types]

    def to_data(self) -> RuleData:
        values = self.cleaned_data
        requires = values.get("requires_response") or ""
        account = values.get("account")
        entity = values.get("party_entity")
        return RuleData(
            name=values["name"],
            is_active=bool(values.get("is_active")),
            account_id=UUID(account) if account else None,
            folder=values["folder"],
            party_email=values.get("party_email") or "",
            party_domain=values.get("party_domain") or "",
            party_entity_id=UUID(entity) if entity else None,
            subject_terms=tuple(
                term.strip() for term in _TERMS.split(values.get("subject_terms") or "")
            ),
            project_id=UUID(values["project"]),
            type_id=UUID(values["type"]),
            requires_response=None if requires == "" else requires == "1",
            action=values["action"],
        )


class DiscardForm(forms.Form):
    reason = forms.CharField(
        label="Motivo del descarte (al menos 5 letras)",
        max_length=500,
        widget=forms.TextInput(),
    )
```

- [ ] **Step 4: Vistas**

`server/suno/correspondence/mail_views.py`:

```python
"""Páginas de la ingesta de correo (correspondencia C2, spec 6): cuentas, reglas y la bandeja
"Por clasificar" de la organización y de cada obra.

Acceso: las páginas de la organización piden la sección (`org_views._ctx`, 404 si no); cuentas y
reglas, además, `can_manage_mail_ingest` (403). La bandeja filtra por lo que el usuario ve
(`mail_inbox.visible_messages`). Sin JavaScript (ADR-0020).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.core.context import RequestContext
from suno.core.models import (
    CommunicationType,
    CorrespondenceEntity,
    MailAccount,
    MailRule,
    Project,
)
from suno.core.policies import can_create_correspondence, can_manage_mail_ingest
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx as _project_ctx
from suno.projects.views import _render

from .access import get_correspondence_project, readable_projects
from .common import CorrespondenceRejected
from .mail_accounts import (
    PROVIDERS,
    ConnectionResult,
    create_account,
    default_since,
    disable_account,
    pause_account,
    probe_connection,
    request_sync,
    resume_account,
    set_password,
    stored_password,
    update_account,
)
from .mail_forms import AccountForm, DiscardForm, RuleForm
from .mail_inbox import (
    REASON_TEXT,
    account_counters,
    can_discard,
    discard_message,
    get_message,
    inbox_rows,
)
from .mail_rules import create_rule, move_rule, rule_from_message, sample_matches, update_rule
from .mail_secrets import ingest_configured
from .org_views import _ctx, _page
from .views import _context

PAGE = 50
ACTIONS = {
    "pausar": (pause_account, "Cuenta en pausa."),
    "reanudar": (resume_account, "Cuenta reanudada."),
    "desactivar": (disable_account, "Cuenta desactivada: se borró la contraseña guardada."),
}


def _manager(request: HttpRequest) -> RequestContext:
    ctx = _ctx(request)
    if not can_manage_mail_ingest(ctx, ctx.org_id):
        raise PermissionDenied
    return ctx


def _account(ctx: RequestContext, account_id: UUID) -> MailAccount:
    found = scoped_qs(ctx, MailAccount).select_related("default_project").filter(pk=account_id)
    account = found.first()
    if account is None:
        raise Http404
    return account


# --- Cuentas -------------------------------------------------------------------------------


@login_required(login_url="platform_login")
@require_GET
def accounts(request: HttpRequest) -> HttpResponse:
    ctx = _manager(request)
    counters = account_counters(ctx)
    rows = [
        (account, counters.get(account.pk, {"filed": 0, "inbox": 0, "discarded": 0}))
        for account in scoped_qs(ctx, MailAccount)
        .select_related("default_project")
        .order_by("address")
    ]
    return _page(
        request, ctx, "suno/correspondence/mail_accounts.html", rows=rows,
        configured=ingest_configured(),
    )  # fmt: skip


def _account_form(
    request: HttpRequest, ctx: RequestContext, account: MailAccount | None
) -> HttpResponse:
    projects = scoped_qs(ctx, Project).order_by("name")
    errors: list[str] = []
    result: ConnectionResult | None = None
    if request.method == "POST":
        form = AccountForm(request.POST, projects=projects)
        action = request.POST.get("accion", "guardar")
        if action == "precargar":
            data = request.POST.copy()
            preset = PROVIDERS.get(data.get("provider", ""), PROVIDERS["other"])
            data["host"] = preset.host
            data["security"] = preset.security
            form = AccountForm(data, projects=projects)
            form.is_valid()
        elif form.is_valid():
            data_obj = form.to_data()
            password = form.cleaned_data.get("password") or ""
            try:
                if action == "probar":
                    if not password and account is not None:
                        password = stored_password(ctx, account)
                    result = probe_connection(ctx, data_obj, password)
                elif account is None:
                    saved = create_account(ctx, data_obj, password)
                    messages.success(request, "Cuenta vinculada: se leerá en la próxima corrida.")
                    return redirect("correspondence_org:accounts")
                else:
                    saved = update_account(ctx, account.pk, data_obj)
                    if password:
                        set_password(ctx, saved.pk, password)
                    messages.success(request, "Cuenta guardada.")
                    return redirect("correspondence_org:accounts")
            except CorrespondenceRejected as exc:
                errors = exc.errors
    else:
        initial = (
            AccountForm.initial_for(account)
            if account is not None
            else {
                "provider": "hostinger",
                "host": PROVIDERS["hostinger"].host,
                "security": "ssl",
                "mode": "dedicated",
                "since": default_since(timezone.localdate()),
            }
        )
        form = AccountForm(initial=initial, projects=projects)
    provider = str(form["provider"].value() or "other")
    return _page(
        request, ctx, "suno/correspondence/mail_account_form.html", form=form, account=account,
        errors=errors, result=result, help=PROVIDERS.get(provider, PROVIDERS["other"]).help,
        configured=ingest_configured(),
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def account_new(request: HttpRequest) -> HttpResponse:
    return _account_form(request, _manager(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def account_edit(request: HttpRequest, account_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    return _account_form(request, ctx, _account(ctx, account_id))


@login_required(login_url="platform_login")
@require_POST
def account_action(request: HttpRequest, account_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    account = _account(ctx, account_id)
    action = request.POST.get("accion", "")
    try:
        if action == "sincronizar":
            queued = request_sync(ctx, account.pk)
            messages.success(
                request,
                "Lectura encolada: en unos segundos aparece lo nuevo."
                if queued
                else "Ya hay una lectura pendiente de esta cuenta.",
            )
        elif action in ACTIONS:
            function, done = ACTIONS[action]
            function(ctx, account.pk)
            messages.success(request, done)
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    return redirect("correspondence_org:accounts")


# --- Reglas --------------------------------------------------------------------------------


def _rule_choices(ctx: RequestContext, keep: MailRule | None = None) -> dict[str, Any]:
    type_id = keep.type_id if keep is not None else None
    entity_id = keep.party_entity_id if keep is not None else None
    return {
        "accounts": scoped_qs(ctx, MailAccount).order_by("address"),
        "entities": scoped_qs(ctx, CorrespondenceEntity)
        .filter(Q(is_active=True) | Q(pk=entity_id))
        .order_by("name"),
        "projects": scoped_qs(ctx, Project).order_by("name"),
        "types": scoped_qs(ctx, CommunicationType)
        .filter(Q(is_active=True) | Q(pk=type_id))
        .order_by("name"),
    }


@login_required(login_url="platform_login")
@require_GET
def rules(request: HttpRequest) -> HttpResponse:
    ctx = _manager(request)
    rows = scoped_qs(ctx, MailRule).select_related("account", "project", "type", "party_entity")
    return _page(
        request, ctx, "suno/correspondence/mail_rules.html", rows=list(rows.order_by("priority"))
    )


def _rule_initial(rule: MailRule) -> dict[str, Any]:
    return {
        "name": rule.name,
        "is_active": rule.is_active,
        "account": str(rule.account_id) if rule.account_id else "",
        "folder": rule.folder,
        "party_email": rule.party_email,
        "party_domain": rule.party_domain,
        "party_entity": str(rule.party_entity_id) if rule.party_entity_id else "",
        "subject_terms": ", ".join(rule.subject_terms),
        "project": str(rule.project_id),
        "type": str(rule.type_id),
        "requires_response": ""
        if rule.requires_response is None
        else ("1" if rule.requires_response else "0"),
        "action": rule.action,
    }


def _rule_form(request: HttpRequest, ctx: RequestContext, rule: MailRule | None) -> HttpResponse:
    choices = _rule_choices(ctx, rule)
    errors: list[str] = []
    matches: list[Any] | None = None
    if request.method == "POST":
        form = RuleForm(request.POST, **choices)
        if form.is_valid():
            try:
                if request.POST.get("accion") == "probar":
                    matches = sample_matches(ctx, form.to_data())
                else:
                    if rule is None:
                        create_rule(ctx, form.to_data())
                    else:
                        update_rule(ctx, rule.pk, form.to_data())
                    messages.success(request, "Regla guardada.")
                    return redirect("correspondence_org:rules")
            except CorrespondenceRejected as exc:
                errors = exc.errors
    elif rule is not None:
        form = RuleForm(initial=_rule_initial(rule), **choices)
    else:
        initial: dict[str, Any] = {"folder": "any", "action": "inbox", "is_active": True}
        source = request.GET.get("correo")
        if source:
            try:
                initial.update(rule_from_message(get_message(ctx, UUID(source))))
            except ValueError as exc:
                raise Http404 from exc
        form = RuleForm(initial=initial, **choices)
    return _page(
        request, ctx, "suno/correspondence/mail_rule_form.html", form=form, rule=rule,
        errors=errors, matches=matches,
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def rule_new(request: HttpRequest) -> HttpResponse:
    return _rule_form(request, _manager(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def rule_edit(request: HttpRequest, rule_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    rule = scoped_qs(ctx, MailRule).filter(pk=rule_id).first()
    if rule is None:
        raise Http404
    return _rule_form(request, ctx, rule)


@login_required(login_url="platform_login")
@require_POST
def rule_move(request: HttpRequest, rule_id: UUID) -> HttpResponse:
    ctx = _manager(request)
    move_rule(ctx, rule_id, up=request.POST.get("hacia") == "arriba")
    return redirect("correspondence_org:rules")


# --- Bandeja -------------------------------------------------------------------------------


def _inbox_rows(ctx: RequestContext, page: Any) -> list[dict[str, Any]]:
    rows = []
    for message in page.object_list:
        rows.append(
            {
                "message": message,
                "reason": REASON_TEXT.get(message.reason, message.reason),
                "parties": message.from_address
                if message.folder_role == "inbox"
                else ", ".join(message.to_addresses[:3]),
                "can_discard": can_discard(ctx, message),
                "can_file": message.outcome == "inbox" and bool(message.files),
            }
        )
    return rows


@login_required(login_url="platform_login")
@require_GET
def inbox(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    projects = list(readable_projects(ctx).order_by("name"))
    wanted = request.GET.get("obra") or ""
    project = next((p for p in projects if str(p.pk) == wanted), None)
    page = Paginator(inbox_rows(ctx, project), PAGE).get_page(request.GET.get("pagina"))
    return _page(
        request, ctx, "suno/correspondence/mail_inbox.html", page=page,
        rows=_inbox_rows(ctx, page), projects=projects, project=project,
        query=urlencode({"obra": wanted}) if project else "", discard_form=DiscardForm(),
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_POST
def inbox_discard(request: HttpRequest, message_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    form = DiscardForm(request.POST)
    try:
        if not form.is_valid():
            raise CorrespondenceRejected(["Escribe el motivo (al menos 5 letras)."])
        discard_message(ctx, message_id, form.cleaned_data["reason"])
        messages.success(request, "Correo descartado.")
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    back = request.POST.get("volver", "")
    if back:
        try:
            project = get_correspondence_project(ctx, UUID(back))
        except ValueError as exc:
            raise Http404 from exc
        return redirect("correspondence:inbox", project.pk)
    return redirect("correspondence_org:inbox")


@login_required(login_url="platform_login")
@require_GET
def inbox_file(request: HttpRequest, message_id: UUID) -> HttpResponse:
    """Elige la obra (la propuesta, o la que diga `?obra=`) y abre el formulario de C1."""
    ctx = _ctx(request)
    message = get_message(ctx, message_id)
    wanted = request.GET.get("obra") or (
        str(message.proposed_project_id) if message.proposed_project_id else ""
    )
    options = [
        p for p in readable_projects(ctx).order_by("name") if can_create_correspondence(ctx, p)
    ]
    project = next((p for p in options if str(p.pk) == wanted), None)
    if project is None:
        return _page(
            request, ctx, "suno/correspondence/mail_inbox_file.html", message=message,
            projects=options,
        )  # fmt: skip
    url = reverse("correspondence:new", args=[project.pk])
    return redirect(f"{url}?{urlencode({'correo': str(message.pk)})}")


@login_required(login_url="platform_login")
@require_GET
def project_inbox(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _project_ctx(request)
    project = get_correspondence_project(ctx, project_id)
    page = Paginator(inbox_rows(ctx, project), PAGE).get_page(request.GET.get("pagina"))
    return _render(
        request,
        ctx,
        "suno/correspondence/project_inbox.html",
        {
            **_context(ctx, project),
            "sub": "inbox",
            "page": page,
            "rows": _inbox_rows(ctx, page),
            "discard_form": DiscardForm(),
            "can_manage_mail": can_manage_mail_ingest(ctx, ctx.org_id),
        },
    )
```

- [ ] **Step 5: URLs y lo que cambia en las vistas de C1**

`server/suno/correspondence/org_urls.py`:

```diff
--- a/server/suno/correspondence/org_urls.py
+++ b/server/suno/correspondence/org_urls.py
@@ -2,7 +2,7 @@
 
 from django.urls import path
 
-from . import org_views
+from . import mail_views, org_views
 
 app_name = "correspondence_org"
 
@@ -16,4 +16,20 @@ urlpatterns = [
     path("tipos/", org_views.types, name="types"),
     path("tipos/nuevo/", org_views.type_new, name="type_new"),
     path("tipos/<uuid:type_id>/editar/", org_views.type_edit, name="type_edit"),
+    # C2: ingesta de correo.
+    path("por-clasificar/", mail_views.inbox, name="inbox"),
+    path("por-clasificar/<uuid:message_id>/radicar/", mail_views.inbox_file, name="inbox_file"),
+    path(
+        "por-clasificar/<uuid:message_id>/descartar/",
+        mail_views.inbox_discard,
+        name="inbox_discard",
+    ),
+    path("cuentas/", mail_views.accounts, name="accounts"),
+    path("cuentas/nueva/", mail_views.account_new, name="account_new"),
+    path("cuentas/<uuid:account_id>/", mail_views.account_edit, name="account_edit"),
+    path("cuentas/<uuid:account_id>/accion/", mail_views.account_action, name="account_action"),
+    path("reglas/", mail_views.rules, name="rules"),
+    path("reglas/nueva/", mail_views.rule_new, name="rule_new"),
+    path("reglas/<uuid:rule_id>/editar/", mail_views.rule_edit, name="rule_edit"),
+    path("reglas/<uuid:rule_id>/mover/", mail_views.rule_move, name="rule_move"),
 ]
```

`server/suno/correspondence/urls.py`:

```diff
--- a/server/suno/correspondence/urls.py
+++ b/server/suno/correspondence/urls.py
@@ -3,7 +3,7 @@
 
 from django.urls import path
 
-from . import views
+from . import mail_views, views
 
 app_name = "correspondence"
 
@@ -22,4 +22,5 @@ urlpatterns = [
     path(C + "soportes/<uuid:file_id>/", views.file, name="file"),
     path("nueva/", views.new, name="new"),
     path("configuracion/", views.settings_page, name="settings"),
+    path("por-clasificar/", mail_views.project_inbox, name="inbox"),
 ]
```

`server/suno/correspondence/org_views.py` (la navegación de la organización sabe si mostrar cuentas y reglas):

```diff
--- a/server/suno/correspondence/org_views.py
+++ b/server/suno/correspondence/org_views.py
@@ -33,6 +33,7 @@ from suno.core.models import (
 from suno.core.policies import (
     can_add_correspondence_contacts,
     can_manage_correspondence_directory,
+    can_manage_mail_ingest,
     can_read_correspondence_directory,
 )
 from suno.core.scoping import scoped_qs
@@ -68,6 +69,7 @@ def _page(request: HttpRequest, ctx: RequestContext, template: str, **context: A
             "sidebar_active": "correspondence",
             "can_add": can_add_correspondence_contacts(ctx, ctx.org_id),
             "can_manage_directory": can_manage_correspondence_directory(ctx, ctx.org_id),
+            "can_manage_mail": can_manage_mail_ingest(ctx, ctx.org_id),
             **context,
         },
     )
```

`server/suno/correspondence/views.py` (el contador de la pestaña, "Radicar" desde la bandeja con `?correo=` y el origen en el detalle):

```diff
--- a/server/suno/correspondence/views.py
+++ b/server/suno/correspondence/views.py
@@ -64,6 +64,7 @@ from .deadlines import ResolvedTerm, term_text
 from .export import MAX_EXPORT_ROWS, register_workbook
 from .files import download_url, load_upload, sign_upload, stage_original
 from .forms import CommunicationForm, LinkForm, PrefixForm, ReasonForm, TermForm, UploadForm
+from .mail_inbox import get_message, inbox_count, mail_origin, staged_from_message
 from .prefill import prefill
 from .queries import (
     ACTION_LABELS,
@@ -101,6 +102,7 @@ def _context(ctx: RequestContext, project: Project) -> dict[str, Any]:
         "can_create_correspondence": can_create_correspondence(ctx, project),
         "can_export_correspondence": can_export_correspondence(ctx, project),
         "can_manage_terms": can_manage_correspondence_terms(ctx, project),
+        "inbox_count": inbox_count(ctx, project),
     }
 
 
@@ -278,6 +280,7 @@ def detail(request: HttpRequest, project_id: UUID, communication_id: UUID) -> Ht
                 (event, ACTION_LABELS.get(event.action, event.action), _event_detail(event))
                 for event in history(ctx, communication)
             ],
+            "mail_origin": mail_origin(ctx, communication),
             "can_edit": can_update_correspondence(ctx, project) and not voided,
             "can_link": (
                 can_link_correspondence(ctx, project)
@@ -599,6 +602,47 @@ def _uploaded(
     )
 
 
+def _from_mail(
+    request: HttpRequest,
+    ctx: RequestContext,
+    project: Project,
+    choices: dict[str, Any],
+    message_id: str,
+) -> HttpResponse:
+    """C2: "Radicar" desde la bandeja. El formulario de C1 prellenado con lo que guardó la
+    ingesta, el sentido de la carpeta, la propuesta y el `.eml` ya ligado (⚑D16)."""
+    try:
+        message = get_message(ctx, UUID(message_id))
+    except ValueError as exc:
+        raise Http404 from exc
+    page = {**_context(ctx, project), "sub": "new", "upload_form": UploadForm()}
+    try:
+        staged = staged_from_message(message)
+    except CorrespondenceRejected as exc:
+        return _render(request, ctx, NEW_TEMPLATE, {**page, "errors": exc.errors})
+    initial, notes = prefill(ctx, staged, readable_projects(ctx))
+    today = timezone.localdate()
+    initial.setdefault("document_date", today)
+    initial.setdefault("received_on", today)
+    initial["direction"] = INBOUND if message.folder_role == "inbox" else OUTBOUND
+    if message.proposed_type_id:
+        initial["type"] = str(message.proposed_type_id)
+    if message.folder_role == "sent":
+        # El remitente de un enviado es la propia empresa: no es una parte del directorio.
+        initial.pop("sender_entity", None)
+        initial.pop("sender_contact", None)
+        notes = [note for note in notes if not note.startswith("El remitente")]
+    initial["token"] = sign_upload(
+        ctx, project, staged.files, message_id=message.message_id, mail_message=str(message.pk)
+    )
+    folder = "Recibidos" if message.folder_role == "inbox" else "Enviados"
+    notes.insert(0, f"Viene de la bandeja: {message.account.address} · {folder}.")
+    form = CommunicationForm(initial=initial, **choices)
+    return _new_form(
+        request, ctx, project, form, notes=notes, staged=[item.name for item in staged.files]
+    )
+
+
 def _shown_baseline(form: CommunicationForm, choices: Mapping[str, Any]) -> CommunicationForm:
     """Un formulario con errores se vuelve a pintar con lo que mandó el usuario. Si todavía no
     había propuesta, lo que ve pasa a ser la referencia: cambiar la casilla o la fecha después es
@@ -623,6 +667,8 @@ def new(request: HttpRequest, project_id: UUID) -> HttpResponse:
         raise PermissionDenied
     choices = _choices(ctx)
     if request.method == "GET":
+        if request.GET.get("correo"):
+            return _from_mail(request, ctx, project, choices, request.GET["correo"])
         if request.GET.get("blanco") != "1":
             return _render(
                 request,
```

- [ ] **Step 6: Plantillas nuevas**

`server/suno/core/templates/suno/correspondence/_mail_inbox_table.html`:

```django
{% if rows %}
<div class="pj-scroll">
  <table class="pj-table co-table">
    <caption class="sr-only">Correos por clasificar</caption>
    <thead><tr><th scope="col">Fecha</th><th scope="col">Cuenta</th><th scope="col">Carpeta</th><th scope="col">Remitente o destinatarios</th><th scope="col">Asunto</th><th scope="col">Propuesta</th><th scope="col">Razón</th><th scope="col">Acciones</th></tr></thead>
    <tbody>
    {% for row in rows %}{% with m=row.message %}
      <tr>
        <td>{{ m.sent_at|default:m.received_at|date:"d/m/Y H:i" }}</td>
        <td class="pj-wrap">{{ m.account.address }}</td>
        <td>{{ m.get_folder_role_display }}</td>
        <td class="pj-wrap">{{ row.parties|default:"—" }}</td>
        <td class="pj-name">{{ m.subject|default:"(sin asunto)" }}{% if m.body %}<br><small class="cl-note">{{ m.body|truncatechars:140 }}</small>{% endif %}</td>
        <td class="pj-wrap">{% if m.proposed_project %}{{ m.proposed_project.name }}{% if m.proposed_type %} · {{ m.proposed_type.name }}{% endif %}{% else %}—{% endif %}</td>
        <td class="pj-wrap">{{ row.reason }}{% if m.rule %} «{{ m.rule.name }}»{% endif %}{% if m.outcome == "too_large" %} · <strong>demasiado grande</strong>{% endif %}{% if m.note %}<br><small class="cl-note">{{ m.note }}</small>{% endif %}</td>
        <td class="pj-wrap">
          {% if row.can_file %}<a class="text-link" href="{% url 'correspondence_org:inbox_file' m.pk %}">Radicar</a>{% endif %}
          {% if can_manage_mail %} · <a class="text-link" href="{% url 'correspondence_org:rule_new' %}?correo={{ m.pk }}">Crear regla</a>{% endif %}
          {% if row.can_discard %}
          <form method="post" action="{% url 'correspondence_org:inbox_discard' m.pk %}" class="co-form co-inline">
            {% csrf_token %}
            {% if project %}<input type="hidden" name="volver" value="{{ project.pk }}">{% endif %}
            <label>Motivo <input name="reason" maxlength="500" minlength="5" required></label>
            <button class="button secondary" type="submit">Descartar</button>
          </form>
          {% endif %}
        </td>
      </tr>
    {% endwith %}{% endfor %}
    </tbody>
  </table>
</div>
<nav class="cst-pages" aria-label="Páginas">
  {% if page.has_previous %}<a href="?{{ query }}&amp;pagina={{ page.previous_page_number }}">Anterior</a>{% endif %}
  <span>Página {{ page.number }} de {{ page.paginator.num_pages }} · {{ page.paginator.count }} correo{{ page.paginator.count|pluralize }}</span>
  {% if page.has_next %}<a href="?{{ query }}&amp;pagina={{ page.next_page_number }}">Siguiente</a>{% endif %}
</nav>
{% else %}<p class="pj-empty">No hay correos por clasificar.</p>{% endif %}
```

`server/suno/core/templates/suno/correspondence/mail_inbox.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}Por clasificar{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Por clasificar</h1><p>Correos que leyó la ingesta y no se radicaron solos. Radícalos en una obra o descártalos con un motivo.</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="inbox" %}</div>
</section>
<section class="pj-panel">
  <form method="get" class="pj-filters" aria-label="Filtro de la bandeja">
    <label>Obra <select name="obra"><option value="">Todas las que ves</option>{% for p in projects %}<option value="{{ p.pk }}" {% if project and p.pk == project.pk %}selected{% endif %}>{{ p.name }}</option>{% endfor %}</select></label>
    <button class="button" type="submit">Filtrar</button>
  </form>
</section>
<section class="pj-panel">
  {% include "suno/correspondence/_mail_inbox_table.html" %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/project_inbox.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}Por clasificar · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="co-inbox">
  <h2 id="co-inbox">Por clasificar</h2>
  <p class="cl-note">Correos que proponen esta obra. Los que no proponen ninguna están en la <a href="{% url 'correspondence_org:inbox' %}">bandeja de la organización</a>.</p>
  {% include "suno/correspondence/_mail_inbox_table.html" %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/mail_inbox_file.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}Radicar un correo{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:inbox' %}">Por clasificar</a></p><h1>Radicar «{{ message.subject|default:"(sin asunto)" }}»</h1><p>Elige la obra en la que se radica.</p></div>
</section>
<section class="pj-panel">
  {% if projects %}
  <form method="get" class="co-form">
    <div class="co-grid"><label>Obra * <select name="obra" required><option value="">—</option>{% for p in projects %}<option value="{{ p.pk }}">{{ p.name }}</option>{% endfor %}</select></label></div>
    <p class="co-actions"><button class="button" type="submit">Continuar</button></p>
  </form>
  {% else %}<p class="pj-empty">No puedes radicar en ninguna obra.</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/mail_accounts.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}Cuentas de correo{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Cuentas de correo</h1><p>Las cuentas que SUNO lee para que la correspondencia entre sola. Solo lectura: SUNO no marca, mueve ni borra nada en el buzón.</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="accounts" %}</div>
</section>
<section class="pj-panel">
  {% if not configured %}<p class="pj-message pj-message-error" role="alert">Ingesta no configurada: falta la llave del servidor (SUNO_MAIL_SECRET_KEYS). Pídela a quien opera SUNO.</p>
  {% else %}<p class="co-actions"><a class="button" href="{% url 'correspondence_org:account_new' %}">Vincular una cuenta</a></p>{% endif %}
  {% if rows %}
  <div class="pj-scroll">
    <table class="pj-table co-table">
      <caption class="sr-only">Cuentas de correo</caption>
      <thead><tr><th scope="col">Cuenta</th><th scope="col">Proveedor</th><th scope="col">Modo</th><th scope="col">Obra por defecto</th><th scope="col">Estado</th><th scope="col">Última lectura</th><th scope="col">Último error</th><th scope="col" class="num">Radicados (7 días)</th><th scope="col" class="num">En bandeja</th><th scope="col" class="num">Descartados</th><th scope="col">Acciones</th></tr></thead>
      <tbody>
      {% for account, counts in rows %}
        <tr>
          <td class="pj-name"><a href="{% url 'correspondence_org:account_edit' account.pk %}">{{ account.address }}</a></td>
          <td>{{ account.get_provider_display }}</td>
          <td>{% if account.mode == "dedicated" %}Dedicada{% else %}Personal{% endif %}</td>
          <td class="pj-wrap">{{ account.default_project.name|default:"—" }}</td>
          <td>{{ account.get_status_display }}</td>
          <td>{{ account.last_sync_at|date:"d/m/Y H:i"|default:"—" }}</td>
          <td class="pj-wrap">{% if account.last_error %}<span class="pj-late">{{ account.last_error }}</span><br><small class="cl-note">{{ account.last_error_at|date:"d/m/Y H:i" }}</small>{% else %}—{% endif %}</td>
          <td class="num">{{ counts.filed }}</td>
          <td class="num">{{ counts.inbox }}</td>
          <td class="num">{{ counts.discarded }}</td>
          <td class="pj-wrap">
            <form method="post" action="{% url 'correspondence_org:account_action' account.pk %}" class="co-inline-form">
              {% csrf_token %}
              {% if account.status == "active" or account.status == "error" %}<button class="text-link" type="submit" name="accion" value="sincronizar">Sincronizar ahora</button> · <button class="text-link" type="submit" name="accion" value="pausar">Pausar</button>{% endif %}
              {% if account.status == "paused" or account.status == "disabled" %}<button class="text-link" type="submit" name="accion" value="reanudar">Reanudar</button>{% endif %}
              {% if account.status != "disabled" %} · <button class="text-link" type="submit" name="accion" value="desactivar">Desactivar</button>{% endif %}
            </form>
          </td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  {% else %}<p class="pj-empty">No hay cuentas vinculadas.</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/mail_account_form.html` (el `{% csrf_token %}` va justo antes del cierre: el formulario es largo):

```django
{% extends "suno/projects/base.html" %}
{% block title %}{% if account %}{{ account.address }}{% else %}Vincular una cuenta{% endif %}{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:accounts' %}">Cuentas de correo</a></p><h1>{% if account %}{{ account.address }}{% else %}Vincular una cuenta{% endif %}</h1>{% if account %}<p>Estado: {{ account.get_status_display }}{% if account.last_error %} · <span class="pj-late">{{ account.last_error }}</span>{% endif %}</p>{% endif %}</div>
</section>
<section class="pj-panel">
  {% if not configured %}<p class="pj-message pj-message-error" role="alert">Ingesta no configurada: falta la llave del servidor (SUNO_MAIL_SECRET_KEYS).</p>{% endif %}
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  {% if result %}{% if result.ok %}<p class="cl-warn" role="status">Conexión correcta. Carpetas: {{ result.folders|join:", " }}. Enviados: {{ result.sent_folder|default:"no se encontró: escríbela abajo" }}.</p>{% else %}<p class="pj-message pj-message-error" role="alert">{{ result.error }}</p>{% endif %}{% endif %}
  <p class="cl-note">{{ help }}</p>
  <form method="post" class="co-form" autocomplete="off">
    {% for error in form.non_field_errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
    <fieldset>
      <legend>Servidor</legend>
      <div class="co-grid">
        {% include "suno/correspondence/_field.html" with field=form.provider %}
        <p class="co-actions"><button class="button secondary" type="submit" name="accion" value="precargar">Usar los datos del proveedor</button></p>
        {% include "suno/correspondence/_field.html" with field=form.host %}
        {% include "suno/correspondence/_field.html" with field=form.security %}
      </div>
    </fieldset>
    <fieldset>
      <legend>Cuenta</legend>
      <div class="co-grid">
        {% include "suno/correspondence/_field.html" with field=form.address %}
        {% include "suno/correspondence/_field.html" with field=form.username %}
        {% include "suno/correspondence/_field.html" with field=form.password %}
      </div>
      {% if account %}<p class="cl-note">Déjala en blanco para conservar la contraseña guardada. SUNO no la muestra nunca.</p>{% endif %}
    </fieldset>
    <fieldset>
      <legend>Qué se lee</legend>
      <div class="co-grid">
        <div class="co-wide co-radio"><span>Modo *</span>{{ form.mode }}{% for error in form.mode.errors %}<small class="pj-late" role="alert">{{ error }}</small>{% endfor %}</div>
        {% include "suno/correspondence/_field.html" with field=form.default_project %}
        {% include "suno/correspondence/_field.html" with field=form.since %}
        {% include "suno/correspondence/_field.html" with field=form.sent_folder %}
      </div>
      <p class="cl-note">Dedicada: entra todo lo que llega. Personal: solo los hilos ya radicados, los remitentes del directorio y lo que cumpla una regla; lo demás ni se descarga.</p>
    </fieldset>
    <p class="co-actions">
      <button class="button secondary" type="submit" name="accion" value="probar">Probar conexión</button>
      <button class="button" type="submit" name="accion" value="guardar">Guardar</button>
    </p>
    {% csrf_token %}
  </form>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/mail_rules.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}Reglas de clasificación{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Reglas de clasificación</h1><p>Se prueban en orden: gana la primera que coincide. Las condiciones de una regla se combinan con «y».</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="rules" %}</div>
</section>
<section class="pj-panel">
  <p class="co-actions"><a class="button" href="{% url 'correspondence_org:rule_new' %}">Nueva regla</a></p>
  {% if rows %}
  <div class="pj-scroll">
    <table class="pj-table co-table">
      <caption class="sr-only">Reglas de clasificación</caption>
      <thead><tr><th scope="col" class="num">Orden</th><th scope="col">Regla</th><th scope="col">Condiciones</th><th scope="col">Destino</th><th scope="col">Qué hace</th><th scope="col">Estado</th><th scope="col">Mover</th></tr></thead>
      <tbody>
      {% for rule in rows %}
        <tr>
          <td class="num">{{ forloop.counter }}</td>
          <td class="pj-name"><a href="{% url 'correspondence_org:rule_edit' rule.pk %}">{{ rule.name }}</a></td>
          <td class="pj-wrap">{{ rule.get_folder_display }}{% if rule.account %} · {{ rule.account.address }}{% endif %}{% if rule.party_email %} · {{ rule.party_email }}{% endif %}{% if rule.party_domain %} · @{{ rule.party_domain }}{% endif %}{% if rule.party_entity %} · {{ rule.party_entity.name }}{% endif %}{% if rule.subject_terms %} · asunto: {{ rule.subject_terms|join:", " }}{% endif %}</td>
          <td class="pj-wrap">{{ rule.project.name }} · {{ rule.type.name }}</td>
          <td>{{ rule.get_action_display }}</td>
          <td>{% if rule.is_active %}Activa{% else %}<span class="pj-muted">Inactiva</span>{% endif %}</td>
          <td>
            <form method="post" action="{% url 'correspondence_org:rule_move' rule.pk %}" class="co-inline-form">
              {% csrf_token %}
              {% if not forloop.first %}<button class="text-link" type="submit" name="hacia" value="arriba" aria-label="Subir {{ rule.name }}">↑ Subir</button>{% endif %}
              {% if not forloop.last %}<button class="text-link" type="submit" name="hacia" value="abajo" aria-label="Bajar {{ rule.name }}">↓ Bajar</button>{% endif %}
            </form>
          </td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  {% else %}<p class="pj-empty">No hay reglas: lo que no sea de un hilo va a «Por clasificar».</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/mail_rule_form.html`:

```django
{% extends "suno/projects/base.html" %}
{% block title %}{% if rule %}{{ rule.name }}{% else %}Nueva regla{% endif %}{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:rules' %}">Reglas de clasificación</a></p><h1>{% if rule %}{{ rule.name }}{% else %}Nueva regla{% endif %}</h1></div>
</section>
<section class="pj-panel">
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  {% if matches is not None %}
  <div class="cl-warn" role="status">
    <p>De los últimos 50 correos de la bandeja, la regla tomaría {{ matches|length }}.</p>
    {% if matches %}<ul>{% for m in matches %}<li>{{ m.sent_at|default:m.received_at|date:"d/m/Y" }} · {{ m.from_address }} · {{ m.subject|default:"(sin asunto)" }}</li>{% endfor %}</ul>{% endif %}
  </div>
  {% endif %}
  <form method="post" class="co-form">
    {% for error in form.non_field_errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
    <fieldset>
      <legend>Condiciones (al menos una)</legend>
      <div class="co-grid">
        {% include "suno/correspondence/_field.html" with field=form.name %}
        {% include "suno/correspondence/_field.html" with field=form.account %}
        {% include "suno/correspondence/_field.html" with field=form.folder %}
        {% include "suno/correspondence/_field.html" with field=form.party_email %}
        {% include "suno/correspondence/_field.html" with field=form.party_domain %}
        {% include "suno/correspondence/_field.html" with field=form.party_entity %}
        {% include "suno/correspondence/_field.html" with field=form.subject_terms wide=True %}
      </div>
      <p class="cl-note">En Recibidos la parte es el remitente; en Enviados, cualquier destinatario. Los términos se buscan sin tildes ni mayúsculas.</p>
    </fieldset>
    <fieldset>
      <legend>Destino</legend>
      <div class="co-grid">
        {% include "suno/correspondence/_field.html" with field=form.project %}
        {% include "suno/correspondence/_field.html" with field=form.type %}
        {% include "suno/correspondence/_field.html" with field=form.requires_response %}
        <div class="co-wide co-radio"><span>Qué hace *</span>{{ form.action }}{% for error in form.action.errors %}<small class="pj-late" role="alert">{{ error }}</small>{% endfor %}</div>
        <label class="co-check">{{ form.is_active }} {{ form.is_active.label }}</label>
      </div>
    </fieldset>
    <p class="co-actions">
      <button class="button secondary" type="submit" name="accion" value="probar">Probar regla</button>
      <button class="button" type="submit" name="accion" value="guardar">Guardar</button>
    </p>
    {% csrf_token %}
  </form>
</section>
{% endblock %}
```

- [ ] **Step 7: Plantillas de C1 que cambian**

```diff
--- a/server/suno/core/templates/suno/correspondence/_org_nav.html
+++ b/server/suno/core/templates/suno/correspondence/_org_nav.html
@@ -1,4 +1,7 @@
 <nav class="co-subnav" aria-label="Correspondencia de la organización">
   <a href="{% url 'correspondence_org:directory' %}" {% if org_sub == "directory" %}aria-current="page"{% endif %}>Directorio</a>
   <a href="{% url 'correspondence_org:types' %}" {% if org_sub == "types" %}aria-current="page"{% endif %}>Tipos de comunicación</a>
+  <a href="{% url 'correspondence_org:inbox' %}" {% if org_sub == "inbox" %}aria-current="page"{% endif %}>Por clasificar</a>
+  {% if can_manage_mail %}<a href="{% url 'correspondence_org:accounts' %}" {% if org_sub == "accounts" %}aria-current="page"{% endif %}>Cuentas de correo</a>
+  <a href="{% url 'correspondence_org:rules' %}" {% if org_sub == "rules" %}aria-current="page"{% endif %}>Reglas</a>{% endif %}
 </nav>
```

```diff
--- a/server/suno/core/templates/suno/correspondence/_nav.html
+++ b/server/suno/core/templates/suno/correspondence/_nav.html
@@ -1,6 +1,7 @@
 <nav class="co-subnav" aria-label="Correspondencia de la obra">
   <a href="{% url 'correspondence:list' project.pk %}" {% if sub == "list" %}aria-current="page"{% endif %}>Tablero y registro</a>
   {% if can_create_correspondence %}<a href="{% url 'correspondence:new' project.pk %}" {% if sub == "new" %}aria-current="page"{% endif %}>Nueva comunicación</a>{% endif %}
+  <a href="{% url 'correspondence:inbox' project.pk %}" {% if sub == "inbox" %}aria-current="page"{% endif %}>Por clasificar{% if inbox_count %} ({{ inbox_count }}){% endif %}</a>
   {% if can_manage_terms %}<a href="{% url 'correspondence:settings' project.pk %}" {% if sub == "settings" %}aria-current="page"{% endif %}>Configuración</a>{% endif %}
   <a href="{% url 'correspondence_org:directory' %}">Directorio</a>
 </nav>
```

```diff
--- a/server/suno/core/templates/suno/correspondence/list.html
+++ b/server/suno/core/templates/suno/correspondence/list.html
@@ -22,6 +22,7 @@
       <small>Respuesta promedio: {% if board.owed_avg_days is not None %}{{ board.owed_avg_days|floatformat:1 }} días hábiles{% else %}—{% endif %}</small>
     </article>
     <article><span>Vencen en 7 días</span><strong>{{ board.due_soon }}</strong><small>Pendientes con fecha límite hasta dentro de una semana.</small></article>
+    {% if inbox_count %}<article><span>Por clasificar ({{ inbox_count }})</span><strong><a href="{% url 'correspondence:inbox' project.pk %}">{{ inbox_count }} correo{{ inbox_count|pluralize }}</a></strong><small>Llegaron por correo y proponen esta obra.</small></article>{% endif %}
     <article><span>Respondidas a tiempo (90 días)</span><strong>{% if board.on_time_pct is not None %}{{ board.on_time_pct|floatformat:1 }}&nbsp;%{% else %}—{% endif %}</strong><small>Solicitudes con fecha límite en los últimos 90 días.</small></article>
   </div>
 </section>
```

```diff
--- a/server/suno/core/templates/suno/correspondence/detail.html
+++ b/server/suno/core/templates/suno/correspondence/detail.html
@@ -21,6 +21,7 @@
     <dt>Fecha límite</dt><dd>{% if communication.requires_response %}{{ communication.response_due_on|date:"d/m/Y" }}{% else %}No requiere respuesta{% endif %}</dd>
     {% if communication.source_url %}<dt>Webmail</dt><dd><a href="{{ communication.source_url }}" target="_blank" rel="noopener noreferrer">Abrir el correo</a></dd>{% endif %}{# nosemgrep: generic.html-templates.security.var-in-href.var-in-href -- source_url solo admite https:// (validación del servicio con el esquema normalizado y CHECK communication_source_https en la BD), así que no puede ser javascript: ni data: #}
     <dt>Radicó</dt><dd>{{ communication.registered_by }} · {{ communication.registered_at|date:"d/m/Y H:i" }}</dd>
+    {% if mail_origin %}<dt>Llegó por correo</dt><dd>{{ mail_origin }}</dd>{% endif %}
     {% if communication.closed_without_response_at %}<dt>Cerrada sin respuesta</dt><dd>{{ communication.closed_without_response_by }} · {{ communication.closed_without_response_at|date:"d/m/Y" }} · {{ communication.closed_without_response_reason }}</dd>{% endif %}
     {% if communication.voided_at %}<dt>Anulada</dt><dd>{{ communication.voided_by }} · {{ communication.voided_at|date:"d/m/Y" }} · {{ communication.void_reason }}</dd>{% endif %}
   </dl>
```

- [ ] **Step 8: Correr las de la web, las de C1 y las guardias de plantillas**

Run: `RUN suno/correspondence suno/core/tests/test_templates_csrf.py suno/core/tests/test_architecture.py suno/core/tests/test_policies.py`
Expected: PASS (`test_mail_views.py`: 12 passed).

- [ ] **Step 9: LINT y commit**

```bash
git add server/suno/correspondence/mail_forms.py server/suno/correspondence/mail_views.py server/suno/correspondence/org_urls.py server/suno/correspondence/urls.py server/suno/correspondence/org_views.py server/suno/correspondence/views.py server/suno/core/templates/suno/correspondence server/suno/correspondence/tests/test_mail_views.py
git commit -m "feat(correspondencia): páginas de cuentas de correo, reglas y bandeja Por clasificar (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 16: Variables de entorno y datos de demo

Spec 4.1 ("se agrega la llave a `infra/.env.example` y a `check_envvars.sh`") con ⚑D29. `check_envvars.sh` es genérico: compara las claves de `.env.example` con las del `.env`, así que no cambia; sí hay que pasar la variable a los contenedores y agregarla al `.env` efímero del DAST y de la prueba de carga. La demo de C1 gana `--correo` para la revisión visual (sin servidor IMAP).

**Files:**
- Modify: `infra/.env.example`, `infra/docker-compose.yml`, `infra/scripts/ci_dast_env.sh`
- Modify: `server/suno/management/commands/seed_correspondence_demo.py`
- Test: `server/suno/correspondence/tests/test_seed_demo.py`

- [ ] **Step 1: Escribir la prueba que falla**

En `server/suno/correspondence/tests/test_seed_demo.py`:

```diff
--- a/server/suno/correspondence/tests/test_seed_demo.py
+++ b/server/suno/correspondence/tests/test_seed_demo.py
@@ -41,3 +41,22 @@ class SeedDemoTests(TestCase):
             self.assertEqual(Communication.objects.filter(project=world.project).count(), 12)
             with self.assertRaises(CommandError):
                 call_command("seed_correspondence_demo", "--org-name", "SUNO Demo")
+
+    def test_with_mail(self) -> None:
+        """C2: con `--correo`, dos cuentas (una con error), dos reglas y cinco correos en la
+        bandeja (con almacén local: `with_mail_settings`)."""
+        from suno.core.models import MailAccount, MailMessage, MailRule
+
+        from .mail_factories import with_mail_settings
+
+        with_mail_settings(self)
+        corr_world("SUNO Demo")
+        call_command(
+            "seed_correspondence_demo", "--org-name", "SUNO Demo", "--correo", stdout=io.StringIO()
+        )
+        self.assertEqual(MailAccount.objects.count(), 2)
+        self.assertEqual(MailAccount.objects.filter(status="error").count(), 1)
+        self.assertEqual(MailRule.objects.count(), 2)
+        self.assertEqual(MailMessage.objects.count(), 5)
+        # Los que están por clasificar traen su `.eml` registrado: se pueden radicar.
+        self.assertEqual(MailMessage.objects.exclude(files=[]).count(), 4)
```

- [ ] **Step 2: Correrla y ver que falla**

Run: `RUN suno/correspondence/tests/test_seed_demo.py`
Expected: FAIL (`unrecognized arguments: --correo`).

- [ ] **Step 3: Implementar la demo**

En `server/suno/management/commands/seed_correspondence_demo.py`:

```diff
--- a/server/suno/management/commands/seed_correspondence_demo.py
+++ b/server/suno/management/commands/seed_correspondence_demo.py
@@ -4,11 +4,16 @@ Siembra offline, como `seed_control_demo`: busca la organización y su administr
 contexto (por eso está en las exenciones de `core/tests/test_architecture.py`) y escribe todo con
 los servicios de la pieza, con el contexto de esa administración. En la primera obra de la
 organización deja una docena de comunicaciones en todos los estados.
+
+Con `--correo` (C2) agrega dos cuentas de correo (una con error), dos reglas y cinco correos en
+"Por clasificar", para revisar las páginas de la ingesta sin un servidor IMAP.
 """
 
 from __future__ import annotations
 
 from datetime import timedelta
+from email.message import EmailMessage
+from email.utils import format_datetime
 from typing import Any
 
 from django.core.management.base import BaseCommand, CommandError, CommandParser
@@ -20,12 +25,16 @@ from suno.core.models import (
     Communication,
     CommunicationType,
     CorrespondenceEntity,
+    MailAccount,
+    MailMessage,
     Organization,
     Project,
     Role,
 )
+from suno.core.scoping import scoped_qs
 from suno.correspondence import files, services
 from suno.correspondence.directory import ContactData, EntityData, create_contact, create_entity
+from suno.correspondence.mail_rules import RuleData, create_rule
 from suno.correspondence.services import CommunicationData
 
 DEMO_ENTITY = "Interventoría Demo"
@@ -36,6 +45,7 @@ class Command(BaseCommand):
 
     def add_arguments(self, parser: CommandParser) -> None:
         parser.add_argument("--org-name", required=True)
+        parser.add_argument("--correo", action="store_true", help="También la ingesta (C2).")
 
     def handle(self, *args: Any, **options: Any) -> None:
         org = Organization.objects.filter(name=options["org_name"]).first()
@@ -178,6 +188,8 @@ class Command(BaseCommand):
             response_due_on=today + timedelta(days=6),
         )
         services.void_communication(ctx, project, voided.pk, "Duplicado del oficio anterior.")
+        if options.get("correo"):
+            self._mail(ctx, project, supervisor.pk, kinds)
         count = Communication.objects.filter(project=project).count()
         self.stdout.write(
             self.style.SUCCESS(
@@ -185,3 +197,72 @@ class Command(BaseCommand):
                 f"Página: /plataforma/proyectos/{project.pk}/correspondencia/"
             )
         )
+
+    def _mail(self, ctx: Any, project: Project, entity_id: Any, kinds: dict[str, Any]) -> None:
+        """C2: cuentas, reglas y bandeja de ejemplo (sin contraseña: no se conectan)."""
+        now = timezone.now()
+        today = timezone.localdate()
+        accounts = scoped_qs(ctx, MailAccount)
+        common = {"org_id": ctx.org_id, "created_by_id": ctx.user_id, "since": today}
+        office = accounts.create(
+            address="obra@constructora-demo.co", provider="hostinger",
+            host="imap.hostinger.com", username="obra@constructora-demo.co", mode="dedicated",
+            default_project=project, last_sync_at=now - timedelta(minutes=4), **common,
+        )  # fmt: skip
+        accounts.create(
+            address="gerencia.demo@gmail.com", provider="gmail", host="imap.gmail.com",
+            username="gerencia.demo@gmail.com", mode="personal", status="error",
+            last_error="El servidor rechazó el usuario o la contraseña.",
+            last_error_at=now - timedelta(hours=2), error_since=now - timedelta(hours=3),
+            failure_count=2, auth_failure_count=2, **common,
+        )  # fmt: skip
+        create_rule(ctx, RuleData(
+            name="Oficios de la interventoría", project_id=project.pk, type_id=kinds["Oficio"],
+            action="file", party_entity_id=entity_id, subject_terms=("oficio",),
+        ))  # fmt: skip
+        create_rule(ctx, RuleData(
+            name="Cotizaciones a la bandeja", project_id=project.pk,
+            type_id=kinds["Solicitud"], action="inbox", party_domain="concretos-demo.co",
+        ))  # fmt: skip
+        samples = [
+            ("inbox", "ana@interventoria-demo.co", [], "Observaciones al informe semanal",
+             "default_project", project, ""),
+            ("inbox", "ventas@concretos-demo.co", [], "Cotización de acero de refuerzo",
+             "rule", project, ""),
+            ("inbox", "vecino@gmail.com", [], "Queja por ruido en la noche", "none", None, ""),
+            ("sent", "obra@constructora-demo.co", ["compras@proveedor-demo.co"],
+             "Pedido de cemento", "none", None, ""),
+            ("inbox", "desconocido@empresa-demo.co", [], "Planos actualizados (adjuntos grandes)",
+             "none", None, "too_large"),
+        ]  # fmt: skip
+        body = "Buenos días: les escribimos en relación con la obra."
+        for number, (folder, sender, to, subject, reason, proposed, outcome) in enumerate(samples):
+            sent_at = now - timedelta(hours=number * 5)
+            stored: dict[str, Any] = {}
+            if not outcome:
+                # El `.eml` de verdad en el almacén, para probar "Radicar" desde la bandeja.
+                staged = files.stage_email(_demo_eml(sender, to, subject, body, sent_at), None)
+                blobs = files.register_staged(staged)
+                stored = {
+                    "files": [item.as_list() for item in staged],
+                    "blob": blobs[staged[0].sha256],
+                    "sha256": staged[0].sha256,
+                }
+            scoped_qs(ctx, MailMessage).create(
+                org_id=ctx.org_id, account=office, folder_role=folder, uid=number + 1,
+                uidvalidity=1, from_address=sender, to_addresses=to, subject=subject,
+                body=body, sent_at=sent_at, outcome=outcome or "inbox", reason=reason,
+                proposed_project=proposed,
+                proposed_type_id=kinds["Solicitud"] if proposed else None,
+                received_at=sent_at, **stored,
+            )  # fmt: skip
+
+
+def _demo_eml(sender: str, to: list[str], subject: str, body: str, sent_at: Any) -> bytes:
+    message = EmailMessage()
+    message["From"] = sender
+    message["To"] = ", ".join(to) or "obra@constructora-demo.co"
+    message["Subject"] = subject
+    message["Date"] = format_datetime(sent_at)
+    message.set_content(body)
+    return message.as_bytes()
```

- [ ] **Step 4: Variables de entorno**

```diff
--- a/infra/.env.example
+++ b/infra/.env.example
@@ -119,6 +119,22 @@ EMAIL_HOST_USER=
 EMAIL_HOST_PASSWORD=
 EMAIL_USE_TLS=false
 
+# --- Ingesta de correo por IMAP (correspondencia C2, ADR-0045) -------------
+# Llaves Fernet que cifran las contraseñas de las cuentas de correo, separadas por comas: la
+# PRIMERA cifra y todas descifran (rotación en docs/operacion/incidentes.md, "Rotar las llaves
+# del correo"). Distinta de DJANGO_SECRET_KEY. Vacía: no hay ingesta (la web lo dice). Generar:
+#
+#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
+#
+# Perderla obliga a escribir de nuevo todas las contraseñas: guárdala con los demás secretos.
+SUNO_MAIL_SECRET_KEYS=
+# Alternativa recomendada en producción: ruta a un archivo con las llaves (una por línea o
+# separadas por comas), montado como secreto. Si está definida, gana sobre la variable.
+SUNO_MAIL_SECRET_KEYS_FILE=
+# Servidores IMAP permitidos, separados por comas (`imap.gmail.com,*.hostinger.com`). Vacía:
+# cualquier servidor público. Nunca deja pasar una IP privada.
+SUNO_MAIL_HOST_ALLOWLIST=
+
 # --- Caddy (TLS / reverse proxy, ADR-010, RD-15) ----------------------------
 # "localhost" = certificado interno autofirmado de Caddy (sin red, sin ACME).
 # En producción: el dominio DNS real, p. ej. registros.tuempresa.com — Caddy
```

```diff
--- a/infra/docker-compose.yml
+++ b/infra/docker-compose.yml
@@ -48,6 +48,11 @@ x-server: &server
     JOB_BOOTSTRAP_INTERVAL_SECONDS: ${JOB_BOOTSTRAP_INTERVAL_SECONDS:-300}
     AUDIT_EVENT_RETENTION_DAYS: ${AUDIT_EVENT_RETENTION_DAYS:-365}
     AXES_LOG_RETENTION_DAYS: ${AXES_LOG_RETENTION_DAYS:-90}
+    # Correspondencia C2 (ingesta por IMAP): vacías, no hay ingesta.
+    SUNO_MAIL_SECRET_KEYS: ${SUNO_MAIL_SECRET_KEYS:-}
+    SUNO_MAIL_SECRET_KEYS_FILE: ${SUNO_MAIL_SECRET_KEYS_FILE:-}
+    SUNO_MAIL_HOST_ALLOWLIST: ${SUNO_MAIL_HOST_ALLOWLIST:-}
+    JOB_MAIL_SYNC_INTERVAL_SECONDS: ${JOB_MAIL_SYNC_INTERVAL_SECONDS:-300}
   volumes:
     # Solo se usa con STORAGE_BACKEND=localfs; compartido para que el GC del
     # worker vea los mismos adjuntos que la API.
```

```diff
--- a/infra/scripts/ci_dast_env.sh
+++ b/infra/scripts/ci_dast_env.sh
@@ -51,6 +51,10 @@ EMAIL_PORT=25
 EMAIL_HOST_USER=
 EMAIL_HOST_PASSWORD=
 EMAIL_USE_TLS=false
+# Correspondencia C2: sin llave no hay ingesta de correo (el DAST no la usa).
+SUNO_MAIL_SECRET_KEYS=
+SUNO_MAIL_SECRET_KEYS_FILE=
+SUNO_MAIL_HOST_ALLOWLIST=
 CADDY_DOMAIN=${DAST_HOST}
 CADDY_ACME_EMAIL=ci@example.invalid
 # TEST-NET-3 (RFC 5737): ningún cliente real del CI está ahí, así que el
```

- [ ] **Step 5: Correr la prueba y las comprobaciones de infra**

```bash
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_seed_demo.py
bash infra/scripts/check_envvars.sh infra/.env.example infra/.env.example
ENV_FILE=/tmp/suno-dast.env bash infra/scripts/ci_dast_env.sh > /dev/null && bash infra/scripts/check_envvars.sh /tmp/suno-dast.env infra/.env.example; rm -f /tmp/suno-dast.env
docker compose -f infra/docker-compose.yml --env-file infra/.env.example config > /dev/null && echo compose-ok
```

Expected: PASS; `OK: … define las N variables`; el `.env` del DAST también pasa; `compose-ok`.

- [ ] **Step 6: LINT y commit**

```bash
git add infra/.env.example infra/docker-compose.yml infra/scripts/ci_dast_env.sh server/suno/management/commands/seed_correspondence_demo.py server/suno/correspondence/tests/test_seed_demo.py
git commit -m "chore(correspondencia): variables de la ingesta de correo y datos de demo (C2)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 17: Verificación completa

**Files:** ninguno (salvo correcciones).

- [ ] **Step 1: Suite completa**

Run: `RUN 2>&1 | tail -5`
Expected: todo verde (en la copia de verificación: 3087 passed (+3354 subtests), sin fallas, en 19 min (con todo el código de C2; los últimos ajustes —el índice parcial de la bandeja, la prueba de logs y la demo con `.eml`— se volvieron a correr en `suno/correspondence`, `suno/jobs` y las guardias de `core`, verdes)). Anotar número y duración.

- [ ] **Step 2: Estáticos**

```bash
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check . && mypy . --config-file pyproject.toml && python manage.py makemigrations --check --dry-run && bandit -q -r suno config -x '*/tests/*,*/migrations/*'"
```

Expected: limpio (salvo las fallas conocidas de la línea base).

- [ ] **Step 3: La migración es reversible**

```bash
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate --noinput && python manage.py migrate core 0035 --noinput && python manage.py migrate core --noinput && python manage.py showmigrations core | tail -3"
```

Expected: `Unapplying core.0036_mail_ingest... OK`, luego `Applying core.0036_mail_ingest... OK` y `[X] 0036_mail_ingest`.

- [ ] **Step 4: Ninguna contraseña en logs ni en `job.output`**

Run: `RUN suno/core/tests/test_scrub.py suno/jobs/tests/test_scrub.py suno/correspondence/tests/test_mail_accounts.py suno/correspondence/tests/test_mail_views.py`
Expected: PASS. (Las salidas de los jobs son recuentos; los errores guardados son mensajes fijos de `imap.MESSAGES`; las pruebas de cuentas y vistas buscan la contraseña en la auditoría, en la página y en el Admin.)

- [ ] **Step 5: Commit** solo si hubo correcciones (`fix(correspondencia): …`).

---

### Task 18: Revisión visual a 1440 y 390 px

**Files:** ninguno (salvo correcciones de plantilla).

- [ ] **Step 1: Levantar la app contra el Postgres de pruebas, con datos** (como en C1)

```bash
KEY=$(SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'" | tail -1)
SUNO_TEST_DB=suno-c2p-db SUNO_TEST_NET=suno-c2p-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); user = AppUser.objects.create_user(username='admin-demo', email='admin-demo@example.com', password='Revision-visual-2026', org=org); Membership.objects.create(org=org, user=user, role=Role.ADMIN)\" && python manage.py seed_correspondence_demo --org-name 'SUNO Demo' --correo"
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-c2p-web --network suno-c2p-net -p 8000:8000 -v "$(cd server && pwd -W):/app" -v suno-c2p-db-venv:/venv -w /app -e POSTGRES_HOST=suno-c2p-db -e POSTGRES_PASSWORD=test -e STORAGE_BACKEND=localfs -e STORAGE_LOCAL_ROOT=/tmp/suno-blobs -e SUNO_MAIL_SECRET_KEYS="$KEY" -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

(Si `bootstrap_demo` pide otros argumentos, pasarlos como en la revisión de C1.) Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo` y capturar con Playwright a 1440 px y a 390 px (a 390 px dentro de un iframe si el navegador no baja de 496 px). Para ver el aviso "Ingesta no configurada", repetir el `docker run` sin `SUNO_MAIL_SECRET_KEYS`.

- [ ] **Step 2: Revisar cada página a 1440 px y a 390 px** (DevTools, modo dispositivo)

- `/plataforma/correspondencia/cuentas/`: la tabla cabe con desplazamiento horizontal (`pj-scroll`), la cuenta con error en rojo, las acciones en línea; sin llave, el aviso "Ingesta no configurada".
- `/plataforma/correspondencia/cuentas/nueva/`: los tres `fieldset`; "Usar los datos del proveedor" llena el servidor; el campo de contraseña vacío tras un error; la ayuda de Gmail.
- `/plataforma/correspondencia/reglas/` y `reglas/nueva/`: ↑/↓ en la primera y última fila; "Probar regla" muestra la lista.
- `/plataforma/correspondencia/por-clasificar/`: filtro por obra; la fila "demasiado grande" sin "Radicar"; el formulario de descarte en línea a 390 px.
- `/plataforma/proyectos/<obra>/correspondencia/`: la tarjeta "Por clasificar (N)" en el tablero y el contador en la subnavegación.
- `/plataforma/proyectos/<obra>/correspondencia/por-clasificar/` y "Radicar" de un correo: el formulario de C1 con la nota "Viene de la bandeja".

Expected: nada se sale del ancho a 390 px salvo las tablas, que se desplazan; foco visible en los botones; los textos sin cortes raros. Corregir en las plantillas (no hay CSS nuevo, ⚑D1); si hiciera falta CSS, agregarlo a `projects.css` con prefijo `co-` y subir su `?v=` en `server/suno/core/templates/suno/projects/base.html`.

- [ ] **Step 3: Commit** solo si hubo correcciones (`fix(correspondencia): …`).

---

### Task 19: Documentación

Regla del repo: C4 y stack, ADR, bugs vía issues, por pieza. Todos los textos en español, sin "sin publicar" nuevos.

**Files:**
- Create: `docs/adr/0045-ingesta-de-correo-por-imap.md`, `plans/2026-12-12-correspondencia-c2-issues.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/contenedores.md`, `docs/arquitectura/componentes.md`, `docs/arquitectura/flujos.md`, `docs/arquitectura/modelo-datos-correspondencia.md`, `docs/operacion/incidentes.md`, `docs/seguridad/retencion.md`, `docs/seguridad/inventario-activos.md`, `plans/suno-progreso.md`, `plans/2026-12-12-correspondencia-c2-imap-design.md`, `docs/bugs/historial.md`

- [ ] **Step 1: ADR-0045**

`docs/adr/0045-ingesta-de-correo-por-imap.md`:

````markdown
# ADR-0045: Ingesta de correo por IMAP, credenciales cifradas y clasificación en orden fijo

- **Estado:** Aceptada (amplía [ADR-0044](0044-registro-de-correspondencia.md))
- **Fecha:** 2026-12-12

## Contexto

La pieza C2 del módulo de Correspondencia hace que el correo de la empresa entre solo al registro de C1. Los proveedores del usuario son Hostinger, Gmail y Google Workspace (IMAP con contraseña o contraseña de aplicación) y Microsoft 365, que eliminó la autenticación básica en IMAP y queda para C3 (Graph con OAuth). Gmail por API no se usa: sus alcances de lectura exigen una auditoría CASA anual (ADR-0044, decisión 7).

La ingesta abre conexiones salientes a servidores que escribe un usuario, guarda credenciales de terceros y radica sin que una persona lo pida. Spec: `plans/2026-12-12-correspondencia-c2-imap-design.md`. Plan: `plans/2026-12-12-correspondencia-c2-imap-plan.md` (decisiones ⚑D1–⚑D30).

## Decisión

**1. IMAP de solo lectura con la biblioteca estándar.** `imaplib` sobre un socket abierto a la IP ya validada, TLS implícito (993) o STARTTLS obligatorio (143), `EXAMINE` y `BODY.PEEK`: SUNO nunca marca, mueve ni borra nada en el buzón. `AUTHENTICATE PLAIN` (UTF-8) si el servidor lo ofrece. Ningún literal pasa de 25 MB. Sin dependencias nuevas.

**2. Lectura incremental por carpeta.** `MailFolderCursor` guarda `UIDVALIDITY` y el último UID de Recibidos y de Enviados (`\Sent` de RFC 6154, la carpeta elegida o un nombre conocido). Un `UIDVALIDITY` distinto relee desde `since`; la deduplicación evita repetir. Hasta 200 UIDs por carpeta y 240 s por cuenta en cada corrida. El periódico `correspondence.sync_mail` corre cada 5 min por organización; "Sincronizar ahora" encola `correspondence.sync_mail_account`.

**3. Un correo, una transacción, idempotente.** Los bytes van al almacén antes; dentro de la transacción se bloquea el cursor, se radica o se deja en la bandeja y el cursor avanza. La deduplicación es por huella en la cuenta y por `Message-ID` en la organización (también contra lo radicado a mano en C1), **con `UNIQUE` en la BD**: dos cuentas que reciben el mismo correo a la vez lo meten una vez. Un correo que revienta por un error inesperado queda en la bandeja como "no se pudo leer" y la cuenta sigue.

**4. Una cuenta la lee un proceso a la vez** con un arriendo en la fila (`UPDATE` condicionado, 15 min), no con un bloqueo de la BD abierto durante la red.

**5. Clasificación en orden fijo, pura** (`correspondence/classify.py`): hilo por `In-Reply-To`/`References`; en Enviados, radicado reservado; hilo por radicado en el asunto; reglas por prioridad; en modo personal se ignora lo que no viene del directorio; obra por defecto; bandeja. Un hilo que apunta a dos obras no decide. Las reglas combinan sus condiciones con "y".

**6. La ingesta radica con el servicio de C1** y un usuario de servicio por organización ("Ingesta de correo": `AppUser` inactivo, sin contraseña utilizable y sin membresía), sin política: la autoriza la configuración que solo crea el Gestor de toda la organización. La auditoría lleva `source = mail`, la regla y la razón. Lo que no pasa la validación de C1 va a la bandeja con el motivo.

**7. Credenciales cifradas con `MultiFernet`** y una llave propia (`SUNO_MAIL_SECRET_KEYS`, distinta de `SECRET_KEY`; o `…_FILE`), con el `id` de la cuenta dentro del texto cifrado; `rotate_mail_secrets` re-cifra con la llave nueva. Sin llave no hay ingesta. La contraseña no sale nunca (vistas, Admin, auditoría, logs); los errores guardados son mensajes fijos por tipo. Desactivar una cuenta borra su contraseña. Tres fallas de autenticación seguidas la pausan; las de red esperan el doble cada vez (hasta 1 h) y a las 24 h de racha la pausan.

**8. Defensa contra SSRF:** nombre (no IP), puerto atado al modo, lista de permitidos opcional (`SUNO_MAIL_HOST_ALLOWLIST`), rechazo si alguna dirección resuelta no es pública (también IPv4 interna dentro de IPv6) y conexión a la IP validada con verificación del nombre.

**9. Bandeja "Por clasificar".** Cada correo guarda sus cabeceras, el texto plano y sus archivos ya registrados; se radica con el formulario de C1 (sin volver a leer el almacén) o se descarta con motivo. La ve quien lee la correspondencia de la obra propuesta; sin obra, quien tiene alcance de organización.

## Consecuencias

- El worker abre conexiones salientes a 993/143 (`docs/arquitectura/contenedores.md`); en producción salen (`ufw default allow outgoing`), pero un proveedor de hosting podría bloquearlas.
- `MailMessage` y los `.eml` no se borran: son el respaldo de lo radicado y del descarte (`docs/seguridad/retencion.md`).
- La matriz no cambia: cuatro políticas nuevas sobre la sección `CORRESPONDENCE`.
- Limitaciones conocidas (borradores en `plans/2026-12-12-correspondencia-c2-issues.md`): sin IMAP IDLE (hasta 5 min de demora); Microsoft 365 hasta C3; contraseñas de aplicación de Google sujetas a su política; sin purga de descartados; el mismo correo en dos cuentas entra por la primera; sin carpetas distintas de Recibidos y Enviados; "Probar conexión" sin límite de frecuencia.

## Alternativas descartadas

- **Una librería IMAP de terceros** (`imapclient`, `aioimaplib`): la estándar alcanza con un tope de literales y un cliente de 300 líneas.
- **Bloqueo de la BD durante la lectura** (`SELECT … FOR UPDATE` o `pg_advisory_lock`): una transacción abierta durante la red, o un bloqueo invisible para el reaper.
- **Deduplicar solo con `exists()`**: carrera entre cuentas.
- **Gmail API y OAuth de Google** (CASA) y **Microsoft por IMAP** (sin autenticación básica).
- **Un doble de `imaplib` en las pruebas:** un servidor IMAP en memoria sobre `socketpair` prueba el protocolo real.

## Referencias

- RFC 3501 (IMAP4rev1: `UIDVALIDITY`, `EXAMINE`, `BODY.PEEK`, `n:*`), RFC 6154 (SPECIAL-USE), RFC 4616 (PLAIN), RFC 5530 (códigos de respuesta), RFC 8314 (TLS implícito para correo).
- OWASP, *Server-Side Request Forgery Prevention Cheat Sheet*; NIST SP 800-57 (rotación de llaves).
- `cryptography`, [Fernet y MultiFernet](https://cryptography.io/en/latest/fernet/).
- Google, [contraseñas de aplicación](https://support.google.com/accounts/answer/185833).
- [ADR-0006](0006-cola-de-jobs-en-postgres.md) (cola), [ADR-0007](0007-adjuntos-s3-por-contenido.md) (blobs), [ADR-0020](0020-plataforma-web-con-vistas-django.md) (web), [ADR-0035](0035-orden-de-bloqueos.md) (bloqueos), [ADR-0044](0044-registro-de-correspondencia.md) (C1).
````


En `docs/adr/README.md`, al final de la tabla:

```markdown
| [0045](0045-ingesta-de-correo-por-imap.md) | Ingesta de correo por IMAP, credenciales cifradas y clasificación en orden fijo | Aceptada |
```

- [ ] **Step 2: Arquitectura**

`docs/arquitectura/contenedores.md`, fila `worker`: agregar `correspondence.sync_mail` a la lista de periódicos y, en "Notas", "Abre conexiones salientes IMAP (993/143) a los servidores de correo de las cuentas vinculadas (C2)". Al final de "Puertos y redes":

```markdown
**Salida a Internet.** `api` y `worker` están en la red por defecto de Compose (no `internal`) y el firewall del VPS deja salir todo (`ufw default allow outgoing`, `infra/provision/provision.sh`). Desde C2 el `worker` (lectura de correo) y la `api` ("Probar conexión") abren conexiones a los servidores IMAP de las cuentas vinculadas, por 993 (TLS) o 143 (STARTTLS), **solo a direcciones públicas** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)). Si el proveedor del VPS filtrara esos puertos, las cuentas quedarían en error de red; se comprueba con el comando de `docs/operacion/incidentes.md`, "Comprobar la salida IMAP".
```

`docs/arquitectura/componentes.md`, tabla del módulo de correspondencia, nueva fila:

```markdown
| C2 — Ingesta de correo por IMAP | `correspondence` (`imap`, `mail_net`, `mail_secrets`, `classify`, `mail_ingest`, `mail_sync`, `mail_accounts`, `mail_rules`, `mail_inbox`, `mail_views`) | Cuentas de la organización (Hostinger, Gmail, Workspace) con contraseña cifrada; lectura periódica de solo lectura de Recibidos y Enviados con cursor por `UIDVALIDITY`/UID, arriendo por cuenta, espera creciente y pausa; clasificación por hilo, radicado reservado, reglas, modo y obra por defecto; radicación automática con el servicio de C1 y el usuario "Ingesta de correo"; bandeja "Por clasificar". Depende además de `jobs` (periódico y job puntual). | `2026-12-12-correspondencia-c2-imap-design.md` |
```

`docs/arquitectura/flujos.md`, al final, sección nueva:

````markdown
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
    Y->>I: ¿repetido? (Message-ID) → clasificar con las cabeceras
    alt ignorado (modo personal) o repetido
        Y->>PG: avanza el cursor
    else entra
        Y->>M: BODY.PEEK[] (≤ 25 MB)
        I->>B: put_blob del .eml y sus anexos (sin fila Blob)
        I->>PG: BEGIN; cursor FOR UPDATE; Blob; hilo/regla → S.file_from_mail (proyecto → contador → solicitud) o bandeja; MailMessage; cursor = UID; COMMIT
    end
    Y->>PG: estado de la cuenta (activa, o error con espera / pausa); suelta el arriendo
```

Un correo que no se puede radicar solo (falta el remitente en el directorio, una regla apunta a un tipo inactivo, no hay plazo) queda en "Por clasificar" con el motivo; desde allí se radica con el formulario de C1, que reutiliza los blobs guardados y marca el correo como radicado en la misma transacción.
````

`docs/arquitectura/modelo-datos-correspondencia.md`: cambiar el título a "Modelo de datos de correspondencia (piezas C1 y C2)" y agregar al final:

````markdown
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
````

- [ ] **Step 3: Operación**

En `docs/operacion/incidentes.md`, en "Llave o secreto comprometido", punto 1, agregar el inciso:

```markdown
   - `SUNO_MAIL_SECRET_KEYS` (contraseñas de correo): pon una llave nueva **sola**, recrea `api` y `worker`, y pide a cada gestor que escriba de nuevo la contraseña de sus cuentas (o cámbiala en el proveedor de correo, que es lo correcto si la llave se filtró junto con la BD). Las cuentas quedan en error hasta entonces.
```

Y, después de "Rotar la llave JWT", tres secciones:

````markdown
## Rotar las llaves del correo (planificado)

Las contraseñas de las cuentas de correo (correspondencia C2) se cifran con `SUNO_MAIL_SECRET_KEYS`: lista separada por comas, **la primera cifra y todas descifran** ([ADR-0045](../adr/0045-ingesta-de-correo-por-imap.md)).

1. Genera la llave nueva:
   ```bash
   docker compose exec api python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
2. En `infra/.env`: `SUNO_MAIL_SECRET_KEYS=<nueva>,<actual>` (o, con `SUNO_MAIL_SECRET_KEYS_FILE`, las dos líneas en el archivo, la nueva primero). `docker compose up -d api worker`.
3. `docker compose exec api python manage.py rotate_mail_secrets`. Debe decir `Sin descifrar: 0`; si no, esas cuentas necesitan que el gestor escriba la contraseña.
4. Quita la llave vieja de la lista y repite el `up -d`.
5. Guarda la nueva con los demás secretos (`docs/seguridad/inventario-activos.md` §3). **Perder todas las llaves** obliga a escribir de nuevo todas las contraseñas.

## Cuenta de correo en pausa

La ingesta pausa una cuenta tras **tres** rechazos de la contraseña seguidos o **24 h** de fallas de red; el último error se ve en "Correspondencia → Cuentas de correo". La auditoría registra `mail_account.status_changed` con `automatic: true`.

1. Lee el error. "Rechazó el usuario o la contraseña": la contraseña cambió o Google revocó la contraseña de aplicación (cambio de la contraseña de la cuenta, o el administrador de Workspace las bloqueó). "Dirección interna" o "no se encontró el servidor": revisa el nombre del servidor. "Red o tiempo de espera": comprueba la salida (abajo) y el estado del proveedor.
2. Corrige en el formulario de la cuenta y usa **"Probar conexión"**.
3. Escribir una contraseña nueva reactiva la cuenta; si solo era la red, **"Reanudar"**. Con **"Sincronizar ahora"** se lee en segundos.

Nada se pierde mientras está en pausa: al reanudar, se lee desde el último UID leído.

## Comprobar la salida IMAP

```bash
docker compose exec worker python -c "import socket; socket.create_connection(('imap.gmail.com', 993), 10).close(); print('993 ok')"
docker compose exec worker python -c "import socket; socket.create_connection(('imap.hostinger.com', 993), 10).close(); print('993 ok')"
```

Si falla con *timeout* y el DNS resuelve, el proveedor del VPS bloquea la salida: pide abrir 993/TCP (y 143 si alguna cuenta usa STARTTLS).
````

- [ ] **Step 4: Seguridad**

`docs/seguridad/retencion.md`, filas nuevas en la tabla:

```markdown
| Correos leídos por la ingesta (`mail_message`: cabeceras, texto plano, motivo de descarte) y sus `.eml` y anexos (blobs) | Remitentes, destinatarios, contenido de los correos | Mientras exista la organización: son el respaldo de lo radicado y de lo descartado | — | **Sin purga automática** (ver issue `known-issue` de C2); el modo personal no descarga lo que no es de la obra |
| Contraseña de una cuenta de correo (`mail_account.secret`, cifrada) | Credencial de un tercero | Mientras la cuenta esté vinculada | — | Se borra al **desactivar** la cuenta |
```

Y en "Por qué estos plazos":

```markdown
- **Correos de la ingesta, sin purga**: un correo radicado es el soporte de la comunicación (no se borra en C1) y uno descartado guarda por qué no se radicó. La cuenta en modo **personal** reduce lo que se guarda a hilos, directorio y reglas (minimización). El plazo de los descartados lo debe fijar el responsable del tratamiento; mientras tanto queda como limitación conocida.
```

`docs/seguridad/inventario-activos.md` §3, fila nueva:

```markdown
| `SUNO_MAIL_SECRET_KEYS` (llaves Fernet) | Cifrar las contraseñas de las cuentas de correo (C2) | Archivo de secreto (`SUNO_MAIL_SECRET_KEYS_FILE`) o `.env` del servidor (600); copia en el gestor de secretos | git, logs, CI | Anual o ante sospecha (`rotate_mail_secrets`, `docs/operacion/incidentes.md`) |
```

- [ ] **Step 5: Borradores de issues**

`plans/2026-12-12-correspondencia-c2-issues.md`, con el formato de los de C1 (Qué pasa / Por qué se dejó así / Cómo se nota / Qué haría falta / Referencia: ADR-0045). **No crearlos en GitHub.**

1. **Sin notificación inmediata (IMAP IDLE):** un correo tarda hasta 5 min (el intervalo) en entrar. Fuera de alcance de la spec. Haría falta un proceso de larga vida con IDLE por cuenta.
2. **Microsoft 365 / Outlook no se puede vincular hasta C3:** sin autenticación básica en IMAP. Haría falta OAuth con Graph (C3).
3. **Contraseñas de aplicación de Google:** dependen de la verificación en 2 pasos y de que el administrador de Workspace no las bloquee; Google podría retirarlas. Haría falta OAuth de Google (con su verificación).
4. **Sin purga de correos descartados ni de sus `.eml`:** quedan para siempre. Haría falta un plazo del responsable del tratamiento y un periódico.
5. **El mismo correo en dos cuentas de SUNO entra una vez, por la primera que lo lee:** si una cuenta es personal y la otra dedicada, el sentido puede salir de la que no se esperaba (deduplicación por `Message-ID`, ⚑D5).
6. **Solo Recibidos y Enviados:** lo que el usuario mueve a otra carpeta antes de la lectura no entra. Fuera de alcance de la spec.
7. **"Probar conexión" sin límite de frecuencia:** un gestor puede usarlo para probar servidores públicos en 993/143. Bajo riesgo (solo Gestores de toda la organización, solo direcciones públicas). Haría falta el limitador de `core/ratelimit.py`.
8. **El proveedor del VPS podría bloquear 993/143:** las cuentas quedarían en error de red. Hoy salen (`ufw default allow outgoing`); se comprueba con el runbook.
9. **Un `Message-ID` repetido por un remitente mal configurado** descarta el segundo correo como repetido (⚑D5). Raro; haría falta deduplicar por huella además del `Message-ID`.
10. **Un correo de más de 25 MB** queda en la bandeja solo con cabeceras y se radica a mano desde el webmail.

- [ ] **Step 6: Progreso y anexo de la spec**

`plans/suno-progreso.md`: actualizar "Última actualización" (2026-12-12, correspondencia C2) y agregar arriba la entrada, con el formato de la de C1: **Rama** (`feat/correspondencia-imap`, sin push), plan y spec; **Qué entra** (tareas 0–19 con el hash de cada commit, de `git log --oneline`); **Correcciones al plan durante la ejecución** (si las hubo); **Verificación real** (suite completa con el número y la duración de la Task 17, `ruff`, `mypy`, `makemigrations --check`, `bandit`, migración reversible, revisión visual); **Limitaciones** (los 10 borradores del Step 5); **Lo que sigue** (abrir la PR; crear los issues; configurar `SUNO_MAIL_SECRET_KEYS` en producción antes de vincular cuentas).

`plans/2026-12-12-correspondencia-c2-imap-design.md`, al final, sección nueva **"Anexo: decisiones del plan"**: la tabla ⚑D1–⚑D30 de este plan (copiada tal cual) y, aparte, **"Cambios a la spec"**: ⚑D5 (`UNIQUE` de `Message-ID` en lugar de índice y huella única parcial), ⚑D10 (pausa a la tercera falla de autenticación), ⚑D12 (desactivar borra la contraseña), ⚑D15 (radicado reservado antes del hilo por número en el asunto) y los campos de ⚑D21.

- [ ] **Step 7: Historial de bugs**

En `docs/bugs/historial.md`, sección 1, filas **55**, **57** y **58**: cambiar la tercera columna `sin publicar` por `v0.24.0` (las tres entraron en la release 0.24.0, `76ebae9`). Comprobar:

```bash
grep -n "sin publicar" docs/bugs/historial.md
```

Expected: ninguna de las filas 55, 57 y 58 (las líneas 57–59 del archivo).

- [ ] **Step 8: Commit**

```bash
git add docs plans
git commit -m "docs(correspondencia): ADR-0045, arquitectura, operación y seguridad de la ingesta de correo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## Autorrevisión del plan (hecha al escribirlo)

**Cobertura de la spec:**

| Spec | Tareas |
|---|---|
| 1.1 `MailAccount` | 6 (modelo), 11 (servicios), 15 (web) |
| 1.2 `MailFolderCursor` | 6, 9 |
| 1.3 `MailMessage`, descarte, reuso del `Blob` | 6, 9, 13, 8 (token), 15 |
| 1.4 `MailRule` | 6, 12, 2 (evaluación) |
| 2. Sincronización (conectar, carpetas, `EXAMINE`, `UIDVALIDITY`, `SEARCH`, 200, `PEEK`, 25 MB, deduplicación, transacción por correo, errores, espera, pausa) | 5, 9, 10, 14 |
| 3. Clasificación y radicación automática (hilo, reservado, reglas, obra por defecto, ninguna, sentido, partes, fechas, plazo, autor, auditoría, falla → bandeja) | 1, 2, 8, 9 |
| 4.1 Credenciales | 3, 11, 14 (rotación), 16 (variables) |
| 4.2 SSRF | 4, 9, 11 |
| 4.3 Contenido (sin HTML, texto plano) | 1, 9, 15 |
| 5. Permisos | 7, 11–13, 15 |
| 6. Web (cuentas, reglas, bandeja, tablero, detalle) | 15 |
| 7. Pruebas | cada tarea; 17 (suite); 18 (visual) |
| 8. Documentación | 19 |

**Sin marcadores pendientes:** cada paso de código trae el código completo; los únicos datos que se completan al ejecutar son los hashes de los commits y los números de la suite (Task 19, Step 6).

**Consistencia de nombres:** `probe_connection` y `sample_matches` (no `test_*`), `ingest_context`, `mail_ingest_user`, `file_from_mail`, `attach_mail_original`, `stage_email`, `MAIL_SYNC`, `MAIL_SYNC_ACCOUNT`, `ONE_OFF_JOBS` se usan igual en todas las tareas.
