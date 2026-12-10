# Correspondencia — Pieza C1 (registro de comunicaciones y directorio): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Un registro de comunicaciones por obra con radicado `PREFIJO-E|S-AAAA-NNNN`, directorio de entidades y contactos de la organización, catálogo de tipos con plazos en tres niveles (tipo, obra, entidad), control de respuestas en ambos sentidos con estado derivado, tablero, carga manual o desde `.eml` con soportes inmutables, detalle con historial, exportación a Excel y una sección nueva `CORRESPONDENCE` en la matriz de permisos.

**Architecture:** Tablas nuevas en `core` (migración `0035_correspondence`, que también siembra los tipos por organización, da la sección a la administración y extiende las opciones de `Blob.mime`). Un paquete nuevo `server/suno/correspondence/` sin `apps.py` (como `closing` y `cashflow`): módulos puros (`holidays.py`, `deadlines.py`, `states.py`, `eml.py`), servicios con `scoped_qs`, auditoría y bloqueos (`directory.py`, `catalog.py`, `files.py`, `services.py`), consultas con el estado derivado en SQL (`queries.py`), Excel (`export.py`) y web (`views.py`, `org_views.py`, `forms.py`, `urls.py`, `org_urls.py`). El `.eml` se analiza **al subirlo**, con los bytes que ya trae la petición: no hace falta leer el objeto completo del almacén, así que el puerto `BlobStore` no cambia (⚑D8).

**Tech Stack:** Django 5.2, PostgreSQL 16 (`ArrayField`), plantillas de Django con CSS propio y formularios sin JavaScript (ADR-0020), `email` y `html.parser` de la biblioteca estándar, `unittest`/`django.test` corridos con pytest en Docker. Sin API Ninja nueva: la app no cambia.

**Spec:** `plans/2026-12-09-correspondencia-c1-registro-design.md` (aprobada el 2026-12-09, con la decisión 9 de plazos personalizables). Planes de referencia de formato: `plans/2026-12-05-costos-pieza7b-flujo-plan.md` y `plans/2026-11-29-costos-pieza7a-cierre-plan.md`.

**Rama y worktree:** `feat/correspondencia-registro` en `C:\Users\gabri\APP\wt-server-corresp` (base `master` en `71c5f85`, v0.23.0; spec en `508d19e` y `9d1e4ce`). Todos los comandos se corren desde la raíz de ese worktree. Sin push ni PR: los hace el controlador.

---

## Decisiones ⚑ para revisar

La spec fija qué se hace; estas decisiones fijan cómo, donde la spec no lo dice. Cada una lleva la recomendación (lo que el plan implementa) y la alternativa. En el cuerpo del plan aparecen como ⚑D1…⚑D27.

| # | Tema | Recomendación (lo que hace el plan) | Alternativa |
|---|---|---|---|
| D1 | Dónde vive el código | Modelos en `core/models/correspondence.py`; paquete `server/suno/correspondence/` sin `apps.py`; plantillas en `core/templates/suno/correspondence/`; estilos `co-*` en `projects.css` (`?v=20261209-corresp-v1`). La siembra de tipos va en `core/organization_services.py` (la usa la señal de `core`, que no debe importar un paquete de negocio). | Una app Django propia con `apps.py` y sus migraciones. |
| D2 | Capacidades de la sección | `CORRESPONDENCE` con tres roles. **Gestor:** `create, read, update, delete, review, assign, reverse, export, schedule`. **Colaborador:** `create, read, update, assign`. **Consulta:** `read, export`. Mapeo: radicar = `create`; editar y subir el original = `update`; ligar respuesta = `assign`; cerrar sin respuesta = `review`; anular y quitar un vínculo = `reverse`; exportar = `export`; plazos de la obra y prefijo = `schedule`; editar y desactivar el directorio, crear y editar tipos y fijar plazos de tipo y de entidad = `update` **y** `delete` con alcance de toda la organización (solo el Gestor tiene `delete`). | Una capacidad nueva `configure` en `Capability` (más clara, pero toca el enum que usan todas las secciones). |
| D3 | Quién recibe la sección | Propietario y Administración: Gestor con alcance de organización (en `LEGACY_GRANTS` y en la migración, idempotente, como `0031_labor`). Supervisión, agentes y observadores no la reciben: se asigna en "Usuarios y accesos". | Dar Colaborador a Supervisión. |
| D4 | Alcance del directorio y los tipos | Leer: cualquier rol de la sección con cualquier alcance (como el catálogo de materiales). Crear entidades y contactos: `create` con cualquier alcance (el Colaborador los crea **sin plazos**). Gestionar (editar, desactivar, plazos, tipos): `update`+`delete` con alcance de toda la organización. | Exigir alcance de organización también para crear. |
| D5 | Prefijo del radicado | `Project.correspondence_prefix` vacío significa "el derivado": el `code` en mayúsculas con todo lo que no sea `[A-Z0-9-]` cambiado por `-`, sin guiones repetidos ni en los extremos, a 20 caracteres; si queda vacío, `PRY`. Se guarda el derivado en el primer radicado (bajo el bloqueo del proyecto). Se edita en la página "Configuración de correspondencia" de la obra (política de plazos, `schedule`) solo mientras no haya comunicaciones; formato `^[A-Z0-9][A-Z0-9-]{0,19}$`. La BD lo acota con `CHECK` (`^[A-Z0-9-]*$`). | Copiar el `code` a todos los proyectos en la migración. |
| D6 | Año del radicado | El año de la **fecha local de radicación** (hoy), no el de `received_on`: el radicado es el orden de registro en SUNO; el número de la otra parte va en "Referencia externa". | El año de `received_on` (útil para cargar correspondencia vieja, pero el consecutivo deja de seguir el orden de registro). |
| D7 | Partes de la comunicación | Entrante: entidad remitente **obligatoria** (CHECK), contacto opcional y de esa entidad. Saliente: sin remitente (CHECK) y con **destinatario principal** obligatorio, marcado `is_primary` en `CommunicationRecipientEntity` (índice único parcial; solo con `role = to`). Elegir un contacto destinatario agrega su entidad con el mismo papel si falta (`to` gana a `cc`). No hay `ManyToManyField`: las tablas intermedias se escriben directo y llevan `org`. | Un FK `primary_recipient` en `Communication`. |
| D8 | Bytes del `.eml` y carga en dos pasos | **Sin método nuevo en el puerto.** Al subir, el servidor lee el archivo de la petición (máx. 25 MB), lo analiza, y sube el original y cada anexo al almacén con `BlobStore.put_blob` **sin crear la fila `Blob`**. Las huellas viajan en un **token firmado** (`django.core.signing`, sal propia, 1 h, con organización, usuario, proyecto, `nonce`, archivos y `Message-ID`). Al radicar se comprueba cada objeto con `head` (fuera de la transacción) y se registra el `Blob` dentro de ella. Lo subido y nunca radicado no tiene fila `Blob`, así que lo borra el GC que ya existe (`collect_unconfirmed_uploads`, 24 h). El `nonce` se gasta en una tabla `CommunicationFormToken` (como `CostImportToken`, ADR-0036), también cuando se empieza en blanco: un doble clic no radica dos veces. | Un método nuevo `BlobStore.read_object(sha256, max_bytes)` para releer el `.eml` al radicar (más I/O y otro método en dos adaptadores). |
| D9 | MIME del blob y descarga | `Blob.mime` = el tipo de la lista blanca si los primeros bytes casan (PDF, JPG, PNG, WebP); si no, `application/octet-stream`. Las opciones de `Blob.mime` se amplían con ese valor (`AlterField` sin SQL); `MimeType` (contrato de la app) **no cambia**, así que el teléfono sigue sin poder subir otros tipos. `CommunicationFile.content_type` guarda el tipo declarado (truncado a 120). La descarga es siempre `attachment`, por URL prefirmada, con nombre generado por el servidor: `<radicado>-original.<ext>` o `<radicado>-anexo-NN.<ext>`, donde `<ext>` sale del nombre original restringido a `[a-z0-9]{1,8}` (si no, `bin`). | Servir el nombre original del archivo (contradice RD-06). |
| D10 | Tipos de original | `.eml` por extensión y porque se analiza; `.msg` por extensión y firma OLE (`D0 CF 11 E0 A1 B1 1A E1`); PDF por `%PDF-`. Cualquier otro se rechaza con un mensaje. | Aceptar también imágenes como original. |
| D11 | Recalcular sin JavaScript | El formulario lleva ocultos `proposed_requires` y `proposed_due` (lo último que propuso SUNO) y el botón "Recalcular plazo". Un campo es "editado a mano" si difiere de su propuesta. Al recalcular, los no editados toman la propuesta nueva. Al **radicar**, si un campo no editado cambiaría con la propuesta nueva, no se radica: se vuelve a mostrar el formulario con el valor nuevo y el aviso "Revisa la fecha límite recalculada y radica de nuevo". La edición posterior no recalcula (la fecha se cambia a mano). | Un script pequeño como `tareo.js`. |
| D12 | `Message-ID` repetido | Aviso no bloqueante en el formulario ("Este correo ya está radicado como …"), buscado en la organización entre las comunicaciones no anuladas. La deduplicación automática es de C2. | Bloquear el registro. |
| D13 | Ligar y desligar | El formulario de registro trae "Responde a" (radicados de la obra separados por comas), que se ligan en la misma transacción. El detalle de una comunicación que requiere respuesta trae "Ligar respuesta" (radicado de la respuesta). El Gestor puede **quitar un vínculo** equivocado (`reverse`, con auditoría): la spec no lo prohíbe y sin él un error obliga a anular una comunicación correcta. | Sin desligar (se corrige anulando). |
| D14 | Reglas de las acciones | Cerrar sin respuesta: solo en estado pendiente o vencida. Anular: motivo de al menos 10 caracteres, como el cierre. Una anulada no se edita, no se cierra, no liga ni recibe soportes. El original tardío solo si no hay original y no está anulada. | Permitir editar una anulada. |
| D15 | Siembra de tipos | `seed_communication_types(ctx)` en `core/organization_services.py` (`bulk_create(..., ignore_conflicts=True)`, idempotente), llamada por una señal `post_save` de `Organization` en `core/signals.py` y, con una copia congelada de la lista, por la migración para las organizaciones existentes. | Sembrar en el primer acceso a la página de tipos. |
| D16 | Escrituras del directorio | Toda escritura de entidades, contactos y tipos bloquea antes la fila de la organización (`lock_organization`), y luego la fila editada: así se serializa la regla "un dominio en una sola entidad activa" (no la puede imponer la BD sobre un arreglo). Dominio válido: `^[a-z0-9-]+(\.[a-z0-9-]+)+$`, máx. 253, minúsculas, sin `@`; se rechazan `gmail.com`, `outlook.com`, `hotmail.com`, `yahoo.com` e `icloud.com`. Correo de contacto en minúscula (CHECK) y único entre activos (índice parcial). | Un índice GIN y una restricción de exclusión. |
| D17 | Bordes de los indicadores | "% a tiempo (90 días)": solicitudes no anuladas con fecha límite en `[hoy − 90 días, hoy]`; numerador `answered_on_time`, denominador `answered_on_time + answered_late + overdue`; "—" sin ninguna; un decimal. "Días promedio de respuesta": todas las solicitudes respondidas (sin ventana), días hábiles con festivos de `received_on` de la solicitud al de la primera respuesta no anulada, con piso 0 y un decimal; se muestra dentro de las tarjetas "Debemos responder" y "Nos deben" y, por entidad, en el directorio. | Ventana de 90 días también para el promedio. |
| D18 | Comunicaciones del directorio | Por entidad: las de los proyectos que el usuario ve (`visible_projects`, sección Proyectos) **y** que su alcance de Correspondencia cubre; la entidad es parte si es la remitente o una destinataria. Se muestran las 200 más recientes con sus cifras. | Solo las de alcance de organización. |
| D19 | URLs, pestaña y menú | Obra: `plataforma/proyectos/<id>/correspondencia/` (`correspondence:`). Organización: `plataforma/correspondencia/` (`correspondence_org:`): `""` (directorio), `entidades/…`, `contactos/…`, `tipos/…`. Pestaña "Correspondencia" antes de "Importar XML", con la clave `can_view_correspondence` de `_project_context`. Enlace "Correspondencia" en la barra lateral (sección Gestión) con un icono nuevo `mail` en `icons.svg`. | Un menú propio de correspondencia en la cabecera. |
| D20 | Excel | Hoja "Correspondencia" con el registro **filtrado** (mismas columnas que la tabla y algunas más); máximo 10 000 filas (si no, aviso y vuelta al registro); auditoría `communication.exported` (`target project:<id>`, filtros y filas); nombre `correspondencia-<código u obra>-AAAA-MM-DD.xlsx`. | Exportar siempre todo. |
| D21 | Registro | 50 filas por página; orden por radicación más reciente primero (`registered_at`, luego `sequence`). Filtros en la URL: `sentido`, `tipo`, `estado`, `entidad`, `desde`/`hasta` (sobre `received_on`) y `texto`. | 100 filas, como el libro de costos. |
| D22 | Original tardío | Desde el detalle, si falta el original: mismos tres tipos; un `.eml` tardío guarda también sus anexos; los datos de la comunicación **no** cambian. | Prellenar campos vacíos con el correo. |
| D23 | Festivos que coinciden | `colombian_holidays(year)` devuelve `dict[date, str]`; si dos festivos caen el mismo día, una fecha con los nombres unidos por "; ". En 2025 Sagrado Corazón y San Pedro y San Pablo caen el 30 de junio: 17 fechas. | Una lista con fechas repetidas. |
| D24 | Orden de bloqueos (ADR-0035) | Radicar: proyecto (`lock_project`) → `nonce` → contador → comunicaciones citadas en "Responde a" (por `pk`). Editar, cerrar, anular, original: proyecto → comunicación. Ligar y desligar: proyecto → las dos comunicaciones por `pk`. Plazos y prefijo: proyecto → fila del plazo. Directorio y tipos: organización → fila. Los `head` del almacén van **antes** de la transacción. | — |
| D25 | Datos para la revisión visual | Comando `seed_correspondence_demo --org-name …` (con prueba): entidades, contactos y una docena de comunicaciones en todos los estados en la primera obra de la organización. | Crear los datos a mano en la revisión. |
| D26 | Documentación del modelo | Archivo nuevo `docs/arquitectura/modelo-datos-correspondencia.md` (el de costos no es su lugar), enlazado desde `docs/arquitectura/README.md`. | Una sección en `modelo-datos-costos.md`. |
| D27 | Admin de Django | Solo lectura (`ReadOnlyAdmin`) para entidades, tipos y comunicaciones: se escribe solo por la web, con auditoría. | No registrarlos. |

---

## Convenciones del repositorio que hay que respetar

- Tests con `unittest`/`django.test` (los corre pytest); los que tocan BD usan `suno/core/tests/dbsupport.py` (`setUpModule = setup_test_database`, `tearDownModule = teardown_test_database`, `skip_without_db`). Ningún módulo de producción usa `Model.objects` ni `_default_manager` (siempre `scoped_qs(ctx, Model)`; `blob_registry()` para `Blob` y `lock_organization` para la organización, ya permitidos en `core/scoping.py`). Las migraciones y las pruebas sí pueden usar `Model.objects`.
- Toda escritura con `audit.record(...)` dentro de `transaction.atomic()`. Nada de `assert` en producción (bandit B101) ni `import xml.etree`. Ruff a 100 columnas. El HTML del correo **nunca** se pinta: se pasa a texto con `html.parser`.
- mypy sin el plugin de Django: los miembros de `TextChoices` que van a un `str` se envuelven con `str(...)`; en las pruebas, `Any` donde haga falta.
- `core/policies.py` es el único lugar donde se decide quién puede qué: cada política nueva va en `__all__`, con su `check_*` y en el registro de `core/tests/test_policies.py`.
- Comentarios y textos de interfaz en español; identificadores en inglés. **Commits en español** (instrucción del controlador), estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Cada cambio con su prueba escrita primero (TDD). Todo texto que va a un Excel pasa por `safe_cell`; el nombre del archivo por `core.download.content_disposition`.
- Formularios POST: `{% csrf_token %}` a 10 líneas o menos del `</form>` (lo exige `core/tests/test_templates_csrf.py`, por Semgrep); en los largos, justo antes del cierre.
- **Antes de cada commit**, sobre los archivos tocados: `ruff check --fix` y `ruff format` (con el runner: `--cmd "ruff check --fix suno/correspondence && ruff format suno/correspondence suno/core"`). El código del plan respeta las reglas, pero no siempre parte las líneas ni ordena los imports como el formateador; en las tareas que dicen "agregar a los imports", `ruff check --fix` une y ordena los `from` repetidos.
- **Verificación del plan:** al escribirlo, todo el código se ensambló en una copia del worktree siguiendo las tareas: la migración se generó, las 162 pruebas de `suno/correspondence` pasaron, la suite completa dio 2917 verdes (22 min; la única falla, un `csrf_token` lejos del cierre en `entity_form.html`, ya está corregida en el plan) y `ruff check`, `ruff format` y `mypy` quedaron limpios. Si una prueba falla al ejecutarlo, lo más probable es un paso aplicado a medias: revisar primero el paso, no la prueba.
- Si cambia `projects.css`, se sube su `?v=` en `server/suno/core/templates/suno/projects/base.html` (hoy `20261205-cashflow-v1`; esta pieza lo deja en `20261209-corresp-v1`).
- Nunca `git init`/`git config` ni git a través de contenedores. No hay Python local: todo corre en Docker.

## Cómo correr las pruebas

Todos los comandos usan un Postgres y una red propios de este worktree (no pisan los de otros):

```bash
# Desde C:/Users/gabri/APP/wt-server-corresp, con Docker Desktop arrancado (el contenedor trabaja en server/)
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_holidays.py   # un archivo
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence suno/core/tests            # paquetes
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh                                              # suite completa (~10-16 min)
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ."
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "mypy . --config-file pyproject.toml"
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --down                                       # al terminar
```

En el resto del plan, `RUN` abrevia `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh` (escríbelo completo en cada comando: cada shell es nueva).

Fallas conocidas, ajenas a este cambio: comprobarlas en la Task 0 y anotarlas (en la 7b solo `healthcheck.py` en `ruff format --check`).

**Fechas de las pruebas.** `timezone.localdate()` se fija en **2026-03-20 (viernes)** con `mock.patch("django.utils.timezone.localdate", return_value=TODAY)` en las pruebas que dependen de "hoy". Ese parche devuelve `TODAY` para **cualquier** argumento, por eso el código convierte instantes a fecha local con `timezone.localtime(x).date()` o con `astimezone(ZoneInfo(settings.TIME_ZONE))`, nunca con `timezone.localdate(x)`. Alrededor de esa fecha: el lunes 23/03/2026 es festivo (San José), y el jueves 02/04 y el viernes 03/04 son Jueves y Viernes Santo. 10 días hábiles desde el 20/03 vencen el **08/04/2026**; 15, el **15/04/2026**.

**El mundo de prueba** (`suno/correspondence/tests/factories.py`, Task 6): organización con `admin` (Administración → Gestor de Correspondencia con alcance de organización, por `LEGACY_GRANTS`), `contributor` y `viewer` (rol de membresía Observador, que da Proyectos; Colaborador y Consulta de Correspondencia), obra `project` (código `OB-1`) y `other_project`; tipos sembrados (`oficio`: 10 hábiles; `informe`: informativo); entidad `supervisor` ("Interventoría XYZ", dominio `interventoria.com`) con su contacto `ana` (`ana@interventoria.com`), y entidad `supplier` ("Concretos SA", dominio `concretos.co`).

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/correspondence/__init__.py` | Paquete (docstring) |
| `server/suno/correspondence/holidays.py` | Festivos de Colombia (puro) |
| `server/suno/correspondence/deadlines.py` | Fecha límite, días hábiles y elección del plazo (puro) |
| `server/suno/correspondence/states.py` | Estado derivado y sentido de la obligación (puro) |
| `server/suno/correspondence/eml.py` | Lectura del `.eml` y HTML a texto (puro) |
| `server/suno/core/access.py`, `core/access_services.py` | Sección `CORRESPONDENCE`, su matriz y `LEGACY_GRANTS` |
| `server/suno/core/policies.py`, `core/audit.py` | Once políticas `can_*`/`check_*`; códigos de auditoría |
| `server/suno/core/models/correspondence.py`, `core/models/__init__.py`, `core/models/project.py`, `core/models/record.py`, `core/models/base.py` | Modelos; `Project.correspondence_prefix`; `OCTET_STREAM` y opciones de `Blob.mime` |
| `server/suno/core/migrations/0035_correspondence.py` | Generada + `RunPython` (tipos, accesos) |
| `server/suno/core/organization_services.py`, `core/signals.py`, `core/admin.py` | Siembra de tipos, señal, Admin de solo lectura |
| `server/suno/correspondence/common.py` | `CorrespondenceRejected`, motivos |
| `server/suno/correspondence/directory.py` | Entidades, contactos y coincidencias por correo y dominio |
| `server/suno/correspondence/catalog.py` | Tipos, plazos de la obra, prefijo y `resolve_term` |
| `server/suno/correspondence/files.py` | Carga, token firmado, registro de blobs y descarga |
| `server/suno/correspondence/prefill.py` | Prellenado del formulario desde el `.eml` (sugerencias del directorio, `Message-ID` repetido) |
| `server/suno/correspondence/services.py` | Radicar, editar, ligar, desligar, cerrar, anular, original tardío |
| `server/suno/correspondence/queries.py` | Estado en SQL, registro filtrado, tablero, promedios, entidad, historial |
| `server/suno/correspondence/access.py` | Proyecto y comunicación de la URL (404), proyectos legibles |
| `server/suno/correspondence/export.py` | Excel del registro |
| `server/suno/correspondence/forms.py` | Formularios web |
| `server/suno/correspondence/views.py`, `urls.py` | Pestaña de la obra: tablero, registro, nueva, detalle, acciones, configuración |
| `server/suno/correspondence/org_views.py`, `org_urls.py` | Directorio y tipos de la organización |
| `server/config/urls.py`, `suno/projects/views.py`, `core/navigation.py` | Montaje, pestaña y barra lateral |
| `server/suno/core/templates/suno/correspondence/*.html`, `projects/{_header,base}.html`, `_sidebar.html` | Plantillas |
| `server/suno/core/static/suno/css/projects.css`, `core/static/suno/brand/icons.svg` | Estilos `co-*`, icono `mail` |
| `server/suno/management/commands/seed_correspondence_demo.py` | Datos de demo (⚑D25) |
| Pruebas | `correspondence/tests/{__init__,factories,test_holidays,test_deadlines,test_states,test_eml,test_models,test_directory,test_catalog,test_files,test_services,test_concurrency,test_actions,test_queries,test_views,test_views_detail,test_views_new,test_views_settings,test_org_views,test_seed_demo}.py`; `core/tests/{test_access_matrix,test_policies,test_correspondence_migration,test_architecture}.py` |
| `docs/adr/0044-registro-de-correspondencia.md`, `docs/adr/README.md`, `docs/arquitectura/{README,componentes,flujos,modelo-datos-correspondencia}.md`, `plans/suno-progreso.md`, spec, `plans/2026-12-09-correspondencia-c1-issues.md` | Documentación (Task 20) |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Comprobar la rama y que el árbol está limpio**

Run: `git -C C:/Users/gabri/APP/wt-server-corresp status --short --branch`
Expected: `## feat/correspondencia-registro` sin cambios pendientes; los últimos commits son el de este plan y los dos de la spec (`9d1e4ce`, `508d19e`).

- [ ] **Step 2: Línea base**

```bash
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh 2>&1 | tail -5
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ." 2>&1 | tail -15
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
ls server/suno/core/migrations | tail -2      # la última debe ser 0034_organization_payment_days.py
ls docs/adr | tail -3                         # 0044 debe estar libre
```

Expected: todo verde salvo las fallas conocidas; `No changes detected`; `0035` y `0044` libres (si otra rama los tomó, usar los siguientes y cambiar los nombres en todo el plan). Anotar el número de pruebas y la duración. Sin commit.

---
### Task 1: Festivos de Colombia (puro)

**Files:**
- Create: `server/suno/correspondence/__init__.py`, `server/suno/correspondence/holidays.py`, `server/suno/correspondence/tests/__init__.py`
- Test: `server/suno/correspondence/tests/test_holidays.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/__init__.py`: vacío.

`server/suno/correspondence/tests/test_holidays.py`:

```python
"""Correspondencia C1, spec 2.1: festivos contra los calendarios oficiales de 2025 a 2027."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from suno.correspondence.holidays import colombian_holidays, easter_sunday, next_monday

#: Calendarios oficiales (mes-día). En 2025 el Sagrado Corazón y San Pedro y San Pablo caen
#: el mismo lunes 30 de junio: 17 fechas (⚑D23).
OFFICIAL = {
    2025: [
        "01-01", "01-06", "03-24", "04-17", "04-18", "05-01", "06-02", "06-23", "06-30",
        "07-20", "08-07", "08-18", "10-13", "11-03", "11-17", "12-08", "12-25",
    ],
    2026: [
        "01-01", "01-12", "03-23", "04-02", "04-03", "05-01", "05-18", "06-08", "06-15",
        "06-29", "07-20", "08-07", "08-17", "10-12", "11-02", "11-16", "12-08", "12-25",
    ],
    2027: [
        "01-01", "01-11", "03-22", "03-25", "03-26", "05-01", "05-10", "05-31", "06-07",
        "07-05", "07-20", "08-07", "08-16", "10-18", "11-01", "11-15", "12-08", "12-25",
    ],
}  # fmt: skip


class HolidayTests(SimpleTestCase):
    def test_official_calendars(self) -> None:
        for year, expected in OFFICIAL.items():
            with self.subTest(year=year):
                found = [day.strftime("%m-%d") for day in colombian_holidays(year)]
                self.assertEqual(found, expected)

    def test_easter(self) -> None:
        self.assertEqual(easter_sunday(2025), date(2025, 4, 20))
        self.assertEqual(easter_sunday(2026), date(2026, 4, 5))
        self.assertEqual(easter_sunday(2027), date(2027, 3, 28))

    def test_two_holidays_on_the_same_monday_keep_both_names(self) -> None:
        name = colombian_holidays(2025)[date(2025, 6, 30)]
        self.assertIn("Sagrado Corazón", name)
        self.assertIn("San Pedro y San Pablo", name)

    def test_a_fixed_holiday_on_a_weekend_is_not_moved(self) -> None:
        holidays = colombian_holidays(2027)
        self.assertIn(date(2027, 5, 1), holidays)  # sábado
        self.assertNotIn(date(2027, 5, 3), holidays)

    def test_next_monday(self) -> None:
        self.assertEqual(next_monday(date(2026, 3, 19)), date(2026, 3, 23))
        self.assertEqual(next_monday(date(2026, 6, 29)), date(2026, 6, 29))  # ya es lunes
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_holidays.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.correspondence'`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/__init__.py`:

```python
"""Correspondencia (pieza C1): registro de comunicaciones por obra con radicado, directorio de
la organización, catálogo de tipos con plazos y control de respuestas.

Spec: plans/2026-12-09-correspondencia-c1-registro-design.md. ADR-0044.
"""
```

`server/suno/correspondence/holidays.py`:

```python
"""Festivos de Colombia (correspondencia C1, spec 2.1). Puro y sin dependencias.

Ley 51 de 1983 ("Ley Emiliani"): seis fijos, siete que se trasladan al lunes siguiente y cinco
que dependen de la Pascua (Jueves y Viernes Santo en su día; Ascensión, Corpus Christi y Sagrado
Corazón ya caen en lunes con los desplazamientos de la ley: +43, +64 y +71 días). Un festivo
nuevo creado por ley exige cambiar este módulo (limitación conocida).
"""

from __future__ import annotations

from datetime import date, timedelta

__all__ = ["colombian_holidays", "easter_sunday", "next_monday"]

FIXED: tuple[tuple[int, int, str], ...] = (
    (1, 1, "Año Nuevo"),
    (5, 1, "Día del Trabajo"),
    (7, 20, "Día de la Independencia"),
    (8, 7, "Batalla de Boyacá"),
    (12, 8, "Inmaculada Concepción"),
    (12, 25, "Navidad"),
)
MOVED_TO_MONDAY: tuple[tuple[int, int, str], ...] = (
    (1, 6, "Reyes Magos"),
    (3, 19, "San José"),
    (6, 29, "San Pedro y San Pablo"),
    (8, 15, "Asunción de la Virgen"),
    (10, 12, "Día de la Raza"),
    (11, 1, "Todos los Santos"),
    (11, 11, "Independencia de Cartagena"),
)
FROM_EASTER: tuple[tuple[int, str], ...] = (
    (-3, "Jueves Santo"),
    (-2, "Viernes Santo"),
    (43, "Ascensión del Señor"),
    (64, "Corpus Christi"),
    (71, "Sagrado Corazón"),
)


def easter_sunday(year: int) -> date:
    """Domingo de Pascua (algoritmo anónimo gregoriano de Meeus, Jones y Butcher)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    shift = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * shift) // 451
    month, day = divmod(h + shift - 7 * m + 114, 31)
    return date(year, month, day + 1)


def next_monday(day: date) -> date:
    """El mismo día si es lunes; si no, el lunes siguiente."""
    return day + timedelta(days=(7 - day.weekday()) % 7)


def colombian_holidays(year: int) -> dict[date, str]:
    """Los festivos del año, por fecha y en orden. Si dos caen el mismo día (en 2025, Sagrado
    Corazón y San Pedro y San Pablo el 30 de junio) la fecha es una sola y los nombres se unen
    con "; " (⚑D23)."""
    found: dict[date, list[str]] = {}
    for month, day, name in FIXED:
        found.setdefault(date(year, month, day), []).append(name)
    for month, day, name in MOVED_TO_MONDAY:
        found.setdefault(next_monday(date(year, month, day)), []).append(name)
    easter = easter_sunday(year)
    for offset, name in FROM_EASTER:
        found.setdefault(easter + timedelta(days=offset), []).append(name)
    return {day: "; ".join(names) for day, names in sorted(found.items())}
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_holidays.py`
Expected: PASS (5 pruebas). El algoritmo y las tres listas se verificaron en Docker al escribir este plan.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): festivos de Colombia

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Fecha límite y elección del plazo (puro)

**Files:**
- Create: `server/suno/correspondence/deadlines.py`
- Test: `server/suno/correspondence/tests/test_deadlines.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deadlines.py`:

```python
"""Correspondencia C1, spec 2.2 y 2.3: fecha límite en días hábiles y calendario, y qué plazo
aplica (entidad, obra, tipo)."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from suno.correspondence.deadlines import (
    BUSINESS,
    CALENDAR,
    Level,
    business_days_between,
    due_date,
    pick_term,
)

FRIDAY = date(2026, 3, 20)  # el lunes 23 es San José; el 2 y el 3 de abril, Semana Santa


class DueDateTests(SimpleTestCase):
    def test_business_days_skip_weekends_and_holy_week(self) -> None:
        self.assertEqual(due_date(FRIDAY, 10, BUSINESS), date(2026, 4, 8))
        self.assertEqual(due_date(FRIDAY, 15, BUSINESS), date(2026, 4, 15))
        self.assertEqual(due_date(FRIDAY, 1, BUSINESS), date(2026, 3, 24))  # el 23 es festivo

    def test_business_days_across_the_new_year(self) -> None:
        # 31/12/2026 jueves = 1; 01/01/2027 festivo; 04/01 = 2; 05/01 = 3.
        self.assertEqual(due_date(date(2026, 12, 30), 3, BUSINESS), date(2027, 1, 5))

    def test_calendar_days_on_a_working_day(self) -> None:
        self.assertEqual(due_date(FRIDAY, 5, CALENDAR), date(2026, 3, 25))

    def test_calendar_days_on_a_holiday_move_to_the_next_working_day(self) -> None:
        """Art. 62 de la Ley 4 de 1913: el 02/04 es Jueves Santo; 03/04, festivo; fin de
        semana; vence el lunes 06/04."""
        self.assertEqual(due_date(date(2026, 3, 23), 10, CALENDAR), date(2026, 4, 6))

    def test_calendar_days_on_a_weekend_and_a_holiday_monday(self) -> None:
        self.assertEqual(due_date(FRIDAY, 1, CALENDAR), date(2026, 3, 24))

    def test_limits(self) -> None:
        for days in (0, 121):
            with self.subTest(days=days), self.assertRaises(ValueError):
                due_date(FRIDAY, days, BUSINESS)
        with self.assertRaises(ValueError):
            due_date(FRIDAY, 5, "weeks")

    def test_business_days_between(self) -> None:
        self.assertEqual(business_days_between(FRIDAY, date(2026, 4, 8)), 10)
        self.assertEqual(business_days_between(FRIDAY, FRIDAY), 0)
        self.assertEqual(business_days_between(date(2026, 4, 8), FRIDAY), -10)


ORG = Level(requires_response=True, days=10, kind=BUSINESS)
INFORMATIVE = Level(requires_response=False, days=None, kind=BUSINESS)


class PickTermTests(SimpleTestCase):
    def test_the_type_when_nothing_else(self) -> None:
        term = pick_term(organization=ORG, project=None, entity=None)
        self.assertEqual((term.requires_response, term.days, term.kind), (True, 10, BUSINESS))
        self.assertEqual(term.label, "10 días hábiles — plazo de la organización")

    def test_the_project_wins_over_the_type(self) -> None:
        project = Level(requires_response=True, days=7, kind=CALENDAR)
        term = pick_term(organization=ORG, project=project, entity=None)
        self.assertEqual((term.days, term.kind, term.source), (7, CALENDAR, "plazo de la obra"))

    def test_the_entity_wins_over_the_project(self) -> None:
        term = pick_term(
            organization=ORG,
            project=Level(True, 7, CALENDAR),
            entity=Level(True, 5, CALENDAR),
            entity_name="Interventoría XYZ",
        )
        self.assertEqual(term.label, "5 días calendario — plazo de la entidad Interventoría XYZ")

    def test_the_project_can_turn_off_the_response(self) -> None:
        term = pick_term(organization=ORG, project=INFORMATIVE, entity=Level(True, 5, CALENDAR))
        self.assertFalse(term.requires_response)
        self.assertIsNone(term.due(FRIDAY))

    def test_an_entity_term_never_turns_on_the_response(self) -> None:
        term = pick_term(organization=INFORMATIVE, project=None, entity=Level(True, 5, CALENDAR))
        self.assertFalse(term.requires_response)

    def test_requires_response_without_days_leaves_the_date_empty(self) -> None:
        term = pick_term(organization=Level(True, None, BUSINESS), project=None, entity=None)
        self.assertTrue(term.requires_response)
        self.assertIsNone(term.days)
        self.assertIsNone(term.due(FRIDAY))
        self.assertIn("escribe la fecha límite", term.label)

    def test_project_without_days_falls_back_to_the_type(self) -> None:
        term = pick_term(organization=ORG, project=Level(True, None, BUSINESS), entity=None)
        self.assertEqual((term.days, term.source), (10, "plazo de la organización"))

    def test_due(self) -> None:
        term = pick_term(organization=ORG, project=None, entity=None)
        self.assertEqual(term.due(FRIDAY), date(2026, 4, 8))
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_deadlines.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.correspondence.deadlines'`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/deadlines.py`:

```python
"""Plazos de respuesta (correspondencia C1, spec 2.2 y 2.3). Puro.

- **Hábiles:** lunes a viernes menos los festivos de Colombia, contando desde el día siguiente
  al inicio. Reutiliza `projects.workdays.WorkCalendar`, con los festivos como excepciones no
  laborables de los años del rango.
- **Calendario:** inicio + días; si esa fecha no es hábil, el plazo se corre al siguiente día
  hábil (art. 62 de la Ley 4 de 1913).
- **Qué plazo aplica:** primero, si requiere respuesta (la obra, si tiene fila; si no, el tipo);
  luego los días: la entidad, la obra y el tipo, en ese orden.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache

from suno.projects.workdays import CalendarException, WorkCalendar

from .holidays import colombian_holidays

__all__ = [
    "BUSINESS",
    "CALENDAR",
    "DAY_KINDS",
    "KIND_LABELS",
    "MAX_TERM_DAYS",
    "Level",
    "ResolvedTerm",
    "business_days_between",
    "due_date",
    "holiday_calendar",
    "pick_term",
]

BUSINESS = "business"
CALENDAR = "calendar"
DAY_KINDS = (BUSINESS, CALENDAR)
KIND_LABELS = {BUSINESS: "hábiles", CALENDAR: "calendario"}
#: Tope de cualquier plazo (spec 1.1 y 1.2: `CHECK` entre 1 y 120).
MAX_TERM_DAYS = 120
ONE_DAY = timedelta(days=1)


@lru_cache(maxsize=16)
def holiday_calendar(first_year: int, last_year: int) -> WorkCalendar:
    """Lunes a viernes sin los festivos de `first_year` a `last_year`. No se modifica nunca:
    se puede compartir entre llamadas."""
    return WorkCalendar(
        exceptions=[
            CalendarException(start=day, end=day, working=False)
            for year in range(first_year, last_year + 1)
            for day in colombian_holidays(year)
        ]
    )


def due_date(start: date, days: int, kind: str) -> date:
    """Fecha límite de un plazo de `days` días (`business` o `calendar`) que corre desde
    `start`."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"El plazo debe estar entre 1 y {MAX_TERM_DAYS} días.")
    # 120 días hábiles o calendario caben en menos de un año: bastan este año y el siguiente.
    calendar = holiday_calendar(start.year, start.year + 1)
    if kind == CALENDAR:
        day = start + timedelta(days=days)
        while not calendar.is_working(day):
            day += ONE_DAY
        return day
    if kind == BUSINESS:
        day, left = start, days
        while left:
            day += ONE_DAY
            if calendar.is_working(day):
                left -= 1
        return day
    raise ValueError(f"Tipo de plazo desconocido: {kind!r}.")


def business_days_between(start: date, end: date) -> int:
    """Días hábiles de `start` a `end`, contados en `(start, end]` (de un viernes al lunes
    siguiente hay 1); negativo si `end` es anterior."""
    calendar = holiday_calendar(min(start, end).year, max(start, end).year)
    return calendar.signed_gap(start, end)


@dataclass(frozen=True)
class Level:
    """Un nivel de plazo: el tipo (organización), el tipo en la obra o la entidad."""

    requires_response: bool
    days: int | None
    kind: str


@dataclass(frozen=True)
class ResolvedTerm:
    requires_response: bool
    days: int | None
    kind: str
    #: De dónde sale, para el formulario ("plazo de la entidad Interventoría XYZ").
    source: str

    @property
    def label(self) -> str:
        if not self.requires_response:
            return f"No requiere respuesta — {self.source}"
        if self.days is None:
            return f"Sin plazo — {self.source}"
        unit = "día" if self.days == 1 else "días"
        return f"{self.days} {unit} {KIND_LABELS[self.kind]} — {self.source}"

    def due(self, start: date) -> date | None:
        if not self.requires_response or self.days is None:
            return None
        return due_date(start, self.days, self.kind)


def pick_term(
    *,
    organization: Level,
    project: Level | None,
    entity: Level | None,
    entity_name: str = "",
) -> ResolvedTerm:
    """Spec 2.3. El plazo de la entidad nunca decide si se requiere respuesta, solo los días."""
    decides = project if project is not None else organization
    if not decides.requires_response:
        where = "la obra" if project is not None else "el tipo"
        return ResolvedTerm(False, None, BUSINESS, f"según {where}")
    levels = (
        (entity, f"plazo de la entidad {entity_name}"),
        (project, "plazo de la obra"),
        (organization, "plazo de la organización"),
    )
    for level, source in levels:
        if level is not None and level.days is not None:
            return ResolvedTerm(True, level.days, level.kind, source)
    return ResolvedTerm(True, None, BUSINESS, "ningún nivel trae días: escribe la fecha límite")
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_deadlines.py`
Expected: PASS (15 pruebas).

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): fecha límite en días hábiles o calendario y precedencia de plazos

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Estado derivado (puro)

**Files:**
- Create: `server/suno/correspondence/states.py`
- Test: `server/suno/correspondence/tests/test_states.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_states.py`:

```python
"""Correspondencia C1, spec 1.4: el estado se deriva, no se guarda."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.test import SimpleTestCase

from suno.correspondence import states
from suno.correspondence.states import derive_state, obligation

TODAY = date(2026, 3, 20)
DUE = date(2026, 3, 18)


def state(**overrides: Any) -> str:
    values: dict[str, Any] = {
        "voided": False,
        "requires_response": True,
        "due": DUE,
        "first_response_on": None,
        "closed": False,
        "today": TODAY,
    }
    values.update(overrides)
    return derive_state(**values)


class DeriveStateTests(SimpleTestCase):
    def test_each_state(self) -> None:
        cases: dict[str, dict[str, Any]] = {
            states.VOID: {"voided": True, "first_response_on": DUE},
            states.NO_RESPONSE_NEEDED: {"requires_response": False, "due": None},
            states.ANSWERED_ON_TIME: {"first_response_on": DUE},
            states.ANSWERED_LATE: {"first_response_on": date(2026, 3, 19)},
            states.CLOSED: {"closed": True},
            states.OVERDUE: {},
            states.PENDING: {"due": TODAY},  # vence hoy: todavía no está vencida
        }
        for expected, overrides in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(state(**overrides), expected)

    def test_an_answer_after_a_manual_close_wins(self) -> None:
        """La respuesta que llega a una cerrada a mano: queda respondida (el cierre sigue en el
        historial)."""
        self.assertEqual(
            state(closed=True, first_response_on=date(2026, 3, 19)), states.ANSWERED_LATE
        )

    def test_closed_is_not_overdue(self) -> None:
        self.assertEqual(state(closed=True, due=date(2026, 1, 1)), states.CLOSED)

    def test_labels_cover_every_state(self) -> None:
        self.assertEqual(set(states.STATE_LABELS), set(states.STATES))
        self.assertEqual(states.STATE_LABELS[states.NO_RESPONSE_NEEDED], "Informativa")

    def test_obligation(self) -> None:
        self.assertEqual(obligation("IN"), states.OWE)  # lo que debemos
        self.assertEqual(obligation("OUT"), states.OWED)  # lo que nos deben
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_states.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/states.py`:

```python
"""Estado derivado de una comunicación (correspondencia C1, spec 1.4). Puro.

`queries.with_state` calcula lo mismo en SQL para filtrar y contar; `test_queries` comprueba que
ambos coinciden. El orden de las reglas importa: anulada, informativa, respondida (a tiempo o
tarde), cerrada sin respuesta, vencida y pendiente.
"""

from __future__ import annotations

from datetime import date

__all__ = [
    "ANSWERED_LATE",
    "ANSWERED_ON_TIME",
    "CLOSED",
    "INBOUND",
    "NO_RESPONSE_NEEDED",
    "OBLIGATION_LABELS",
    "OPEN_STATES",
    "OUTBOUND",
    "OVERDUE",
    "OWE",
    "OWED",
    "PENDING",
    "STATES",
    "STATE_LABELS",
    "VOID",
    "derive_state",
    "obligation",
]

VOID = "void"
NO_RESPONSE_NEEDED = "no_response_needed"
ANSWERED_ON_TIME = "answered_on_time"
ANSWERED_LATE = "answered_late"
CLOSED = "closed"
OVERDUE = "overdue"
PENDING = "pending"

STATE_LABELS = {
    PENDING: "Pendiente",
    OVERDUE: "Vencida",
    ANSWERED_ON_TIME: "Respondida a tiempo",
    ANSWERED_LATE: "Respondida tarde",
    CLOSED: "Cerrada sin respuesta",
    NO_RESPONSE_NEEDED: "Informativa",
    VOID: "Anulada",
}
STATES = tuple(STATE_LABELS)
#: Las que todavía esperan respuesta: cuentan en el tablero y se pueden cerrar a mano.
OPEN_STATES = frozenset({PENDING, OVERDUE})

INBOUND = "IN"
OUTBOUND = "OUT"
#: Sentido de la obligación: una entrante que requiere respuesta es algo que debemos; una
#: saliente, algo que nos deben.
OWE = "owe"
OWED = "owed"
OBLIGATION_LABELS = {OWE: "Debemos responder", OWED: "Nos deben"}


def derive_state(
    *,
    voided: bool,
    requires_response: bool,
    due: date | None,
    first_response_on: date | None,
    closed: bool,
    today: date,
) -> str:
    """`first_response_on`: `received_on` de la primera respuesta **no anulada**."""
    if voided:
        return VOID
    if not requires_response:
        return NO_RESPONSE_NEEDED
    if first_response_on is not None:
        on_time = due is not None and first_response_on <= due
        return ANSWERED_ON_TIME if on_time else ANSWERED_LATE
    if closed:
        return CLOSED
    if due is not None and today > due:
        return OVERDUE
    return PENDING


def obligation(direction: str) -> str:
    return OWE if direction == INBOUND else OWED
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_states.py`
Expected: PASS (5 pruebas, 7 subpruebas).

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): estado derivado de una comunicación

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Lectura del `.eml` (puro)

**Files:**
- Create: `server/suno/correspondence/eml.py`
- Test: `server/suno/correspondence/tests/test_eml.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_eml.py`:

```python
"""Correspondencia C1, spec 3: datos, cuerpo y adjuntos de un `.eml`."""

from __future__ import annotations

from datetime import date
from email.message import EmailMessage
from typing import Any
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from suno.correspondence import eml
from suno.correspondence.eml import EmlRejected, html_to_text, parse_eml

BOGOTA = ZoneInfo("America/Bogota")
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


def message(**overrides: Any) -> EmailMessage:
    values: dict[str, Any] = {
        "From": "=?utf-8?q?Ana_P=C3=A9rez?= <Ana@Interventoria.com>",
        "To": "Obra <obra@constructora.com>, otro@gmail.com",
        "Cc": "copia@interventoria.com",
        "Subject": "=?utf-8?b?U29saWNpdHVkIGRlIGluZm9ybWFjacOzbg==?=",
        "Date": "Wed, 11 Mar 2026 03:30:00 +0000",  # 10/03 a las 22:30 en Bogotá
        "Message-ID": "<abc123@interventoria.com>",
    }
    values.update(overrides)
    msg = EmailMessage()
    for name, value in values.items():
        if value is not None:
            msg[name] = value
    return msg


class ParseEmlTests(SimpleTestCase):
    def test_text_with_attachments(self) -> None:
        msg = message()
        msg.set_content("Buenos días:\n\nSolicitamos el informe.\n")
        msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="oficio.pdf")
        msg.add_attachment(b"a;b\n1;2\n", maintype="text", subtype="csv", filename="datos.csv")
        parsed = parse_eml(msg.as_bytes(), tz=BOGOTA)
        self.assertEqual(parsed.sender.email, "ana@interventoria.com")
        self.assertEqual(parsed.sender.name, "Ana Pérez")
        self.assertEqual(parsed.sender.domain, "interventoria.com")
        self.assertEqual([a.email for a in parsed.to], ["obra@constructora.com", "otro@gmail.com"])
        self.assertEqual([a.email for a in parsed.cc], ["copia@interventoria.com"])
        self.assertEqual(parsed.subject, "Solicitud de información")  # RFC 2047
        self.assertEqual(parsed.sent_on, date(2026, 3, 10))  # fecha local
        self.assertEqual(parsed.message_id, "<abc123@interventoria.com>")
        self.assertEqual(parsed.body, "Buenos días:\n\nSolicitamos el informe.")
        self.assertEqual([a.name for a in parsed.attachments], ["oficio.pdf", "datos.csv"])
        self.assertEqual(parsed.attachments[0].data, PDF)
        self.assertEqual(parsed.attachments[0].content_type, "application/pdf")
        self.assertEqual(parsed.attachments[1].data, b"a;b\n1;2\n")

    def test_html_only_keeps_no_tag(self) -> None:
        msg = message()
        msg.set_content(
            "<html><head><style>p{color:red}</style><title>t</title></head><body>"
            "<p>Hola <b>mundo</b></p><script>alert(1)</script><div>Fin&nbsp;&amp; listo</div>"
            "</body></html>",
            subtype="html",
        )
        parsed = parse_eml(msg.as_bytes(), tz=BOGOTA)
        self.assertEqual(parsed.body, "Hola mundo\nFin & listo")
        self.assertNotIn("<", parsed.body)
        self.assertNotIn("alert", parsed.body)

    def test_the_plain_part_wins_over_the_html_one(self) -> None:
        msg = message()
        msg.set_content("Texto plano")
        msg.add_alternative("<p>HTML</p>", subtype="html")
        self.assertEqual(parse_eml(msg.as_bytes(), tz=BOGOTA).body, "Texto plano")

    def test_a_naive_date_is_local(self) -> None:
        msg = message(Date="Tue, 10 Mar 2026 23:30:00 -0000")
        msg.set_content("x")
        # "-0000" es "zona desconocida" (RFC 5322): Python la lee sin zona y se toma la local.
        self.assertEqual(parse_eml(msg.as_bytes(), tz=BOGOTA).sent_on, date(2026, 3, 10))

    def test_the_body_is_truncated(self) -> None:
        msg = message()
        msg.set_content("a" * (eml.MAX_BODY + 50))
        self.assertEqual(len(parse_eml(msg.as_bytes(), tz=BOGOTA).body), eml.MAX_BODY)

    def test_a_forwarded_email_is_an_attachment(self) -> None:
        inner = message(Subject="Original")
        inner.set_content("adentro")
        msg = message()
        msg.set_content("reenvío")
        msg.add_attachment(inner)
        parsed = parse_eml(msg.as_bytes(), tz=BOGOTA)
        self.assertEqual(len(parsed.attachments), 1)
        self.assertEqual(parsed.attachments[0].content_type, "message/rfc822")
        self.assertTrue(parsed.attachments[0].name.endswith(".eml"))
        self.assertIn(b"adentro", parsed.attachments[0].data)

    def test_attachment_names_lose_their_path(self) -> None:
        msg = message()
        msg.set_content("x")
        msg.add_attachment(PDF, maintype="application", subtype="pdf", filename="C:\\x\\..\\a.pdf")
        self.assertEqual(parse_eml(msg.as_bytes(), tz=BOGOTA).attachments[0].name, "a.pdf")

    def test_not_an_email(self) -> None:
        for data in (b"esto no es un correo", b"\x89PNG\r\n\x1a\n\x00\x00", b""):
            with self.subTest(data=data[:8]), self.assertRaises(EmlRejected):
                parse_eml(data, tz=BOGOTA)

    def test_without_from_or_with_a_bad_date(self) -> None:
        for overrides in ({"From": None}, {"Date": None}, {"Date": "no es fecha"}, {"From": "x"}):
            msg = message(**overrides)
            msg.set_content("x")
            with self.subTest(overrides=overrides), self.assertRaises(EmlRejected):
                parse_eml(msg.as_bytes(), tz=BOGOTA)

    def test_limits(self) -> None:
        msg = message()
        msg.set_content("x")
        with mock.patch.object(eml, "MAX_EML_BYTES", 10), self.assertRaises(EmlRejected):
            parse_eml(msg.as_bytes(), tz=BOGOTA)
        many = message()
        many.set_content("x")
        for n in range(3):
            many.add_attachment(PDF, maintype="application", subtype="pdf", filename=f"{n}.pdf")
        with mock.patch.object(eml, "MAX_ATTACHMENTS", 2), self.assertRaises(EmlRejected):
            parse_eml(many.as_bytes(), tz=BOGOTA)
        with mock.patch.object(eml, "MAX_ATTACHMENT_BYTES", 5), self.assertRaises(EmlRejected):
            parse_eml(many.as_bytes(), tz=BOGOTA)


class HtmlToTextTests(SimpleTestCase):
    def test_blocks_become_lines_and_spaces_collapse(self) -> None:
        self.assertEqual(
            html_to_text("<p>Uno\n   dos</p><br><ul><li>a</li><li>b</li></ul>"), "Uno dos\na\nb"
        )
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_eml.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/eml.py`:

```python
"""Lectura de un `.eml` (correspondencia C1, spec 3). Puro: recibe bytes y devuelve datos.

- `email` de la biblioteca estándar con `policy.default` (cabeceras RFC 2047 ya decodificadas).
- El cuerpo es el **texto plano**; si solo hay HTML, se pasa a texto quitando las etiquetas con
  `html.parser` (nunca `xml.etree`): el HTML del correo no se pinta nunca.
- Adjuntos: las subpartes que no son el cuerpo (`iter_attachments`). Un correo reenviado como
  adjunto (`message/rfc822`) se guarda como `.eml`.
- Límites: el `.eml` y cada adjunto, 25 MB; máximo 50 adjuntos. Se rechaza lo que no tenga
  `From` con una dirección y `Date` legible.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, tzinfo
from email import message_from_bytes, policy
from email.errors import MessageError
from email.message import EmailMessage, Message
from html.parser import HTMLParser
from typing import Any, cast

__all__ = [
    "MAX_ATTACHMENTS",
    "MAX_ATTACHMENT_BYTES",
    "MAX_BODY",
    "MAX_EML_BYTES",
    "Address",
    "EmailAttachment",
    "EmlRejected",
    "ParsedEmail",
    "clean_file_name",
    "html_to_text",
    "parse_eml",
]

MAX_EML_BYTES = 25 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024
MAX_ATTACHMENTS = 50
#: El cuerpo va al resumen cuando el usuario no escribió uno (spec 3.2).
MAX_BODY = 5000
MAX_SUBJECT = 300
MAX_MESSAGE_ID = 998
MAX_FILE_NAME = 255
MAX_CONTENT_TYPE = 120
NOT_AN_EMAIL = "El archivo no es un correo: le falta el remitente (From) o la fecha (Date)."
_PARSE_ERRORS = (MessageError, ValueError, TypeError, IndexError, LookupError, AttributeError)
_BLOCKS = frozenset(
    {"p", "div", "br", "li", "tr", "table", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6",
     "blockquote", "pre", "hr", "section", "article", "header", "footer"}
)  # fmt: skip
_HIDDEN = frozenset({"script", "style", "head", "title", "template", "noscript"})
_SPACES = re.compile(r"\s+")


class EmlRejected(ValueError):
    """El archivo no se acepta; el mensaje es para el usuario."""


@dataclass(frozen=True)
class Address:
    name: str
    #: En minúscula.
    email: str

    @property
    def domain(self) -> str:
        return self.email.rsplit("@", 1)[-1]


@dataclass(frozen=True)
class EmailAttachment:
    name: str
    content_type: str
    data: bytes


@dataclass(frozen=True)
class ParsedEmail:
    sender: Address
    to: tuple[Address, ...]
    cc: tuple[Address, ...]
    subject: str
    #: `Date` en la fecha local de la organización.
    sent_on: date
    message_id: str
    body: str
    attachments: tuple[EmailAttachment, ...]


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _HIDDEN:
            self._hidden += 1
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _HIDDEN:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            # En HTML un salto de línea es un espacio: las líneas salen de los bloques.
            self.parts.append(_SPACES.sub(" ", data))


def _tidy(text: str) -> str:
    """Espacios colapsados por línea; como mucho una línea en blanco seguida."""
    lines = [" ".join(line.replace("\xa0", " ").split()) for line in text.splitlines()]
    kept: list[str] = []
    for line in lines:
        if line or (kept and kept[-1]):
            kept.append(line)
    return "\n".join(kept).strip()


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    text = _tidy("".join(parser.parts))
    # Las líneas en blanco que dejan los bloques anidados no son párrafos del autor.
    return "\n".join(line for line in text.splitlines() if line)


def clean_file_name(name: str, fallback: str) -> str:
    """Sin ruta ni caracteres de control, a 255 caracteres."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip()
    return (base or fallback)[:MAX_FILE_NAME]


def _addresses(message: EmailMessage, header: str) -> tuple[Address, ...]:
    value = message.get(header)
    if value is None:
        return ()
    found: list[Address] = []
    for item in getattr(value, "addresses", ()):
        email = str(item.addr_spec or "").strip().lower()
        if "@" in email and email.rsplit("@", 1)[-1]:
            found.append(Address(name=str(item.display_name or "").strip(), email=email))
    return tuple(found)


def _sent_on(message: EmailMessage, tz: tzinfo) -> date:
    value = message.get("Date")
    moment = getattr(value, "datetime", None) if value is not None else None
    if moment is None:
        raise EmlRejected(NOT_AN_EMAIL)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    return cast(date, moment.astimezone(tz).date())


def _body(message: EmailMessage) -> tuple[str, Message | None]:
    part = message.get_body(preferencelist=("plain", "html"))
    if part is None:
        return "", None
    try:
        content = cast(EmailMessage, part).get_content()
    except _PARSE_ERRORS:
        return "", part
    text = str(content)
    body = html_to_text(text) if part.get_content_type() == "text/html" else _tidy(text)
    return body[:MAX_BODY], part


def _attachment(part: Message, number: int) -> EmailAttachment | None:
    content_type = part.get_content_type()[:MAX_CONTENT_TYPE]
    if part.get_content_maintype() == "message":
        inner: Any = part.get_payload(0)
        data = inner.as_bytes() if isinstance(inner, Message) else b""
        fallback = f"adjunto-{number:02d}.eml"
    else:
        raw = part.get_payload(decode=True)
        data = raw if isinstance(raw, bytes) else b""
        fallback = f"adjunto-{number:02d}"
    if not data:
        return None
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise EmlRejected(f"Un adjunto pesa más de {MAX_ATTACHMENT_BYTES // (1024 * 1024)} MB.")
    name = clean_file_name(part.get_filename() or "", fallback)
    if content_type == "message/rfc822" and not name.lower().endswith(".eml"):
        name = f"{name[: MAX_FILE_NAME - 4]}.eml"
    return EmailAttachment(name=name, content_type=content_type, data=data)


def parse_eml(data: bytes, *, tz: tzinfo) -> ParsedEmail:
    if not data:
        raise EmlRejected("El archivo está vacío.")
    if len(data) > MAX_EML_BYTES:
        raise EmlRejected(f"El correo pesa más de {MAX_EML_BYTES // (1024 * 1024)} MB.")
    try:
        message = message_from_bytes(data, policy=policy.default)
        senders = _addresses(message, "From")
        if not senders:
            raise EmlRejected(NOT_AN_EMAIL)
        sent_on = _sent_on(message, tz)
        subject = " ".join(str(message.get("Subject") or "").split())[:MAX_SUBJECT]
        message_id = str(message.get("Message-ID") or "").strip()[:MAX_MESSAGE_ID]
        body, body_part = _body(message)
        attachments: list[EmailAttachment] = []
        for part in message.iter_attachments():
            if part is body_part:
                continue
            found = _attachment(part, len(attachments) + 1)
            if found is None:
                continue
            if len(attachments) == MAX_ATTACHMENTS:
                raise EmlRejected(f"El correo trae más de {MAX_ATTACHMENTS} adjuntos.")
            attachments.append(found)
        return ParsedEmail(
            sender=senders[0],
            to=_addresses(message, "To"),
            cc=_addresses(message, "Cc"),
            subject=subject,
            sent_on=sent_on,
            message_id=message_id,
            body=body,
            attachments=tuple(attachments),
        )
    except EmlRejected:
        raise
    except _PARSE_ERRORS as exc:
        raise EmlRejected(NOT_AN_EMAIL) from exc
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_eml.py`
Expected: PASS (11 pruebas). Este módulo y sus pruebas (con las de las Tasks 1–3) se corrieron en Docker al escribir el plan, con ruff, `ruff format` y mypy limpios.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): lectura de .eml con cuerpo en texto y adjuntos

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 5: Sección `CORRESPONDENCE`, políticas y códigos de auditoría

**Files:**
- Modify: `server/suno/core/access.py`, `server/suno/core/policies.py`, `server/suno/core/audit.py`
- Test: `server/suno/core/tests/test_access_matrix.py`, `server/suno/core/tests/test_policies.py`

`LEGACY_GRANTS` **no** cambia en esta tarea: la restricción `section_grant_role_allowed` de la BD todavía no admite la sección (cambia con la migración de la Task 6), y una membresía de Administración nueva intentaría crearla.

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/core/tests/test_access_matrix.py`, dentro de `AccessCatalogTests`, después de `test_labor_profiles_match_the_approved_design`:

```python
    def test_correspondence_profiles_match_the_approved_design(self) -> None:
        """Correspondencia C1 (spec 4, ⚑D2): tres roles; solo el Gestor anula, cierra, fija
        plazos y gestiona el directorio (`delete`)."""
        c = Capability
        expected = {
            SectionRole.MANAGER: {
                c.CREATE, c.READ, c.UPDATE, c.DELETE, c.REVIEW, c.ASSIGN, c.REVERSE, c.EXPORT,
                c.SCHEDULE,
            },
            SectionRole.CONTRIBUTOR: {c.CREATE, c.READ, c.UPDATE, c.ASSIGN},
            SectionRole.VIEWER: {c.READ, c.EXPORT},
        }  # fmt: skip
        self.assertEqual(Section(Section.CORRESPONDENCE).label, "Correspondencia")
        self.assertEqual(allowed_roles(Section.CORRESPONDENCE), set(expected))
        for role, capabilities in expected.items():
            with self.subTest(role=role):
                self.assertEqual(
                    capabilities_for(Section.CORRESPONDENCE, role), frozenset(capabilities)
                )
```

En `server/suno/core/tests/test_policies.py`, al final de `NoRoleGrantsNothingTests._registry` (después de `"can_manage_organization": ORG,`):

```python
            # Correspondencia C1: por proyecto (comunicaciones) y de la organización
            # (directorio y tipos).
            "can_read_correspondence": project(),
            "can_create_correspondence": project(),
            "can_update_correspondence": project(),
            "can_link_correspondence": project(),
            "can_close_correspondence": project(),
            "can_void_correspondence": project(),
            "can_export_correspondence": project(),
            "can_manage_correspondence_terms": project(),
            "can_read_correspondence_directory": ORG,
            "can_add_correspondence_contacts": ORG,
            "can_manage_correspondence_directory": ORG,
```

Y al final del archivo:

```python
class CorrespondencePolicyTests(SimpleTestCase):
    """Correspondencia C1 (spec 4, ⚑D2 y ⚑D4): matriz por rol y alcance."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.VIEWER}),
            section_access=(
                SectionAccess(
                    section=Section.CORRESPONDENCE, role=role, scope=scope, project_ids=projects
                ),
            ),
        )

    PROJECT_POLICIES = (
        "can_read_correspondence",
        "can_create_correspondence",
        "can_update_correspondence",
        "can_link_correspondence",
        "can_close_correspondence",
        "can_void_correspondence",
        "can_export_correspondence",
        "can_manage_correspondence_terms",
    )

    def test_role_matrix(self) -> None:
        site = project()
        cases = {
            SectionRole.MANAGER: (True, True, True, True, True, True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, True, True, False, False, False, False),
            SectionRole.VIEWER: (True, False, False, False, False, False, True, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                found = tuple(getattr(policies, name)(actor, site) for name in self.PROJECT_POLICIES)
                self.assertEqual(found, expected)

    def test_directory(self) -> None:
        #: leer, crear entidades y contactos, gestionar
        cases = {
            SectionRole.MANAGER: (True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, False),
            SectionRole.VIEWER: (True, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_read_correspondence_directory(actor, ORG),
                        policies.can_add_correspondence_contacts(actor, ORG),
                        policies.can_manage_correspondence_directory(actor, ORG),
                    ),
                    expected,
                )

    def test_project_scope(self) -> None:
        site, other = project(), project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_void_correspondence(limited, site))
        self.assertFalse(policies.can_read_correspondence(limited, other))
        # El directorio se lee y se completa con cualquier alcance; gestionarlo pide toda la
        # organización (⚑D4).
        self.assertTrue(policies.can_read_correspondence_directory(limited, ORG))
        self.assertTrue(policies.can_add_correspondence_contacts(limited, ORG))
        self.assertFalse(policies.can_manage_correspondence_directory(limited, ORG))

    def test_other_sections_grant_nothing_here(self) -> None:
        actor = RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.ADMIN}),
            section_access=(
                SectionAccess(
                    section=Section.COSTS,
                    role=SectionRole.MANAGER,
                    scope=str(AccessScope.ORGANIZATION),
                ),
            ),
        )
        self.assertFalse(policies.can_read_correspondence(actor, project()))
        self.assertFalse(policies.can_read_correspondence_directory(actor, ORG))
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/core/tests/test_access_matrix.py suno/core/tests/test_policies.py`
Expected: FAIL (`AttributeError: CORRESPONDENCE` y `AttributeError: module 'suno.core.policies' has no attribute 'can_read_correspondence'`).

- [ ] **Step 3: Implementar**

En `server/suno/core/access.py`, en `Section`, después de `LABOR`:

```python
    CORRESPONDENCE = "CORRESPONDENCE", "Correspondencia"
```

Y en `CAPABILITY_MATRIX`, después del bloque `Section.LABOR`:

```python
    # Correspondencia (pieza C1, spec 4, ⚑D2). `review` = cerrar sin respuesta; `assign` = ligar
    # respuestas; `reverse` = anular o quitar un vínculo; `schedule` = plazos de la obra y
    # prefijo; `delete` (con `update` y alcance de organización) = gestionar directorio y tipos.
    Section.CORRESPONDENCE: {
        SectionRole.MANAGER: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.DELETE,
            Capability.REVIEW,
            Capability.ASSIGN,
            Capability.REVERSE,
            Capability.EXPORT,
            Capability.SCHEDULE,
        ),
        SectionRole.CONTRIBUTOR: _caps(
            Capability.CREATE,
            Capability.READ,
            Capability.UPDATE,
            Capability.ASSIGN,
        ),
        SectionRole.VIEWER: _caps(Capability.READ, Capability.EXPORT),
    },
```

En `server/suno/core/policies.py`, agregar a `__all__` (junto a las demás `can_*` y `check_*`):

```python
    "can_add_correspondence_contacts",
    "can_close_correspondence",
    "can_create_correspondence",
    "can_export_correspondence",
    "can_link_correspondence",
    "can_manage_correspondence_directory",
    "can_manage_correspondence_terms",
    "can_read_correspondence",
    "can_read_correspondence_directory",
    "can_update_correspondence",
    "can_void_correspondence",
    "check_add_correspondence_contacts",
    "check_close_correspondence",
    "check_create_correspondence",
    "check_export_correspondence",
    "check_link_correspondence",
    "check_manage_correspondence_directory",
    "check_manage_correspondence_terms",
    "check_read_correspondence",
    "check_read_correspondence_directory",
    "check_update_correspondence",
    "check_void_correspondence",
```

Después de `can_export_labor_registry` (antes de `check_read_record`):

```python
# Correspondencia (pieza C1, spec 4). Las comunicaciones siguen el alcance por proyecto de la
# sección; el directorio y los tipos son de la organización (⚑D2, ⚑D4).


def _correspondence(
    ctx: RequestContext, org_id: UUID, project_id: UUID, capability: Capability
) -> bool:
    return user_has_section_capability(
        ctx, org_id, Section.CORRESPONDENCE, capability, project_id=project_id
    )


def can_read_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ver el tablero, el registro y el detalle: todos los roles de Correspondencia."""
    return _correspondence(ctx, project.org_id, project.id, Capability.READ)


def can_create_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Radicar: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.CREATE)


def can_update_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Editar una comunicación y subir su original si falta: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.UPDATE)


def can_link_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ligar una respuesta: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.ASSIGN)


def can_close_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Cerrar sin respuesta, con motivo: solo el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.REVIEW)


def can_void_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Anular una comunicación o quitar un vínculo de respuesta (⚑D13): solo el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.REVERSE)


def can_export_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Exportar el registro a Excel (queda en la auditoría): Gestor y Consulta."""
    return _correspondence(ctx, project.org_id, project.id, Capability.EXPORT)


def can_manage_correspondence_terms(ctx: RequestContext, project: ProjectResource) -> bool:
    """Plazos de la obra y prefijo del radicado: solo el Gestor."""
    return _correspondence(ctx, project.org_id, project.id, Capability.SCHEDULE)


def _correspondence_any_scope(ctx: RequestContext, org_id: UUID, capability: Capability) -> bool:
    access = ctx.access_for(Section.CORRESPONDENCE)
    return (
        ctx.org_id == org_id
        and ctx.is_member
        and access is not None
        and role_has_capability(access.section, access.role, capability)
    )


def can_read_correspondence_directory(ctx: RequestContext, org_id: UUID) -> bool:
    """Ver el directorio y los tipos: cualquier rol de la sección, con cualquier alcance (los
    formularios de cada obra los usan)."""
    return _correspondence_any_scope(ctx, org_id, Capability.READ)


def can_add_correspondence_contacts(ctx: RequestContext, org_id: UUID) -> bool:
    """Crear entidades y contactos (sin plazos): Gestor y Colaborador, con cualquier alcance."""
    return _correspondence_any_scope(ctx, org_id, Capability.CREATE)


def can_manage_correspondence_directory(ctx: RequestContext, org_id: UUID) -> bool:
    """Editar y desactivar entidades y contactos, fijar sus plazos y gestionar los tipos:
    `update` y `delete` con alcance de toda la organización (solo el Gestor)."""
    return user_has_section_capability(
        ctx, org_id, Section.CORRESPONDENCE, Capability.UPDATE
    ) and user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.DELETE)
```

Y al final del archivo:

```python
def check_read_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_read_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_create_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_create_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_update_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_update_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_link_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_link_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_close_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_close_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_void_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_void_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_export_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_export_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_manage_correspondence_terms(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_manage_correspondence_terms(ctx, project):
        raise _denial(ctx, project.org_id)


def check_read_correspondence_directory(ctx: RequestContext, org_id: UUID) -> None:
    if not can_read_correspondence_directory(ctx, org_id):
        raise _denial(ctx, org_id)


def check_add_correspondence_contacts(ctx: RequestContext, org_id: UUID) -> None:
    if not can_add_correspondence_contacts(ctx, org_id):
        raise _denial(ctx, org_id)


def check_manage_correspondence_directory(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_correspondence_directory(ctx, org_id):
        raise _denial(ctx, org_id)
```

En `server/suno/core/audit.py`, al final de `AuditAction`:

```python
    # Correspondencia (pieza C1).
    COMMUNICATION_REGISTERED = "communication.registered"
    COMMUNICATION_UPDATED = "communication.updated"
    COMMUNICATION_ORIGINAL_ADDED = "communication.original_added"
    COMMUNICATION_RESPONSE_LINKED = "communication.response_linked"
    COMMUNICATION_RESPONSE_UNLINKED = "communication.response_unlinked"
    COMMUNICATION_CLOSED = "communication.closed_without_response"
    COMMUNICATION_VOIDED = "communication.voided"
    COMMUNICATION_EXPORTED = "communication.exported"
    CORRESPONDENCE_PREFIX_CHANGED = "correspondence.prefix_changed"
    CORRESPONDENCE_TERM_CHANGED = "correspondence.project_term_changed"
    CORRESPONDENCE_ENTITY_CREATED = "correspondence_entity.created"
    CORRESPONDENCE_ENTITY_UPDATED = "correspondence_entity.updated"
    CORRESPONDENCE_CONTACT_CREATED = "correspondence_contact.created"
    CORRESPONDENCE_CONTACT_UPDATED = "correspondence_contact.updated"
    COMMUNICATION_TYPE_CREATED = "communication_type.created"
    COMMUNICATION_TYPE_UPDATED = "communication_type.updated"
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/core/tests/test_access_matrix.py suno/core/tests/test_policies.py`
Expected: PASS (incluidas `test_registry_covers_every_policy_of_the_module` y `test_every_policy_has_its_check_counterpart`).

- [ ] **Step 5: Commit**

```bash
git add server/suno/core
git commit -m "feat(correspondencia): sección Correspondencia en la matriz, políticas y auditoría

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Modelos, migración `0035`, siembra de tipos y accesos

**Files:**
- Create: `server/suno/core/models/correspondence.py`, `server/suno/core/migrations/0035_correspondence.py` (generada y completada), `server/suno/correspondence/tests/factories.py`
- Modify: `server/suno/core/models/__init__.py`, `server/suno/core/models/base.py`, `server/suno/core/models/record.py`, `server/suno/core/models/project.py`, `server/suno/core/organization_services.py`, `server/suno/core/signals.py`, `server/suno/core/access_services.py`, `server/suno/core/admin.py`
- Test: `server/suno/correspondence/tests/test_models.py`, `server/suno/core/tests/test_correspondence_migration.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/factories.py`:

```python
"""Mundo de prueba de correspondencia. Las pruebas sí pueden usar `Model.objects`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import set_section_grant
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import (
    AppUser,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Organization,
    Project,
    Role,
)

#: "Hoy" de las pruebas: viernes. El lunes 23/03/2026 es festivo (San José).
TODAY = date(2026, 3, 20)
#: Un PDF mínimo: lo que se revisa son sus primeros bytes (`%PDF-`).
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


@dataclass
class CorrWorld:
    org: Organization
    admin: AppUser
    contributor: AppUser
    viewer: AppUser
    project: Project
    other_project: Project
    oficio: CommunicationType
    informe: CommunicationType
    supervisor: CorrespondenceEntity
    ana: CorrespondenceContact
    supplier: CorrespondenceEntity

    def ctx(self, user: AppUser | None = None) -> RequestContext:
        who = user or self.admin
        return resolve_request_context(Principal(user_id=who.pk, org_id=who.org_id))


def grant_correspondence(
    world: CorrWorld,
    user: AppUser,
    role: Any,
    *,
    scope: Any = AccessScope.ORGANIZATION,
    projects: Sequence[Project] = (),
) -> None:
    set_section_grant(
        world.ctx(),
        user_id=user.pk,
        section=Section.CORRESPONDENCE,
        role=role,
        scope=scope,
        project_ids=[p.pk for p in projects],
    )


def corr_world(name: str = "Constructora") -> CorrWorld:
    """La Administración es Gestora de Correspondencia (`LEGACY_GRANTS`); el Colaborador y la
    Consulta tienen membresía de Observador (que da Proyectos) y su grant de la sección."""
    org = make_org(name)
    slug = name.lower().replace(" ", "-")
    admin = make_user(org, username=f"admin-{slug}", role=Role.ADMIN)
    contributor = make_user(org, username=f"colab-{slug}", role=Role.VIEWER)
    viewer = make_user(org, username=f"consulta-{slug}", role=Role.VIEWER)
    project = Project.objects.create(org=org, name=f"Obra {name}", code="OB-1", created_by=admin)
    other = Project.objects.create(org=org, name=f"Otra obra {name}", created_by=admin)
    supervisor = CorrespondenceEntity.objects.create(
        org=org,
        name="Interventoría XYZ",
        role="supervisor",
        email_domains=["interventoria.com"],
        created_by=admin,
    )
    ana = CorrespondenceContact.objects.create(
        org=org,
        entity=supervisor,
        name="Ana Pérez",
        position="Directora de interventoría",
        email="ana@interventoria.com",
        created_by=admin,
    )
    supplier = CorrespondenceEntity.objects.create(
        org=org, name="Concretos SA", role="supplier", email_domains=["concretos.co"],
        created_by=admin,
    )  # fmt: skip
    world = CorrWorld(
        org=org,
        admin=admin,
        contributor=contributor,
        viewer=viewer,
        project=project,
        other_project=other,
        oficio=CommunicationType.objects.get(org=org, name="Oficio"),
        informe=CommunicationType.objects.get(org=org, name="Informe"),
        supervisor=supervisor,
        ana=ana,
        supplier=supplier,
    )
    grant_correspondence(world, contributor, SectionRole.CONTRIBUTOR)
    grant_correspondence(world, viewer, SectionRole.VIEWER)
    return world
```

`server/suno/correspondence/tests/test_models.py`:

```python
"""Correspondencia C1, spec 1: siembra, accesos y restricciones de la BD."""

from __future__ import annotations

import hashlib
import unittest
from datetime import date
from typing import Any

from django.db import IntegrityError, models, transaction
from django.test import TestCase
from django.utils import timezone

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.context import system_context
from suno.core.models import (
    OCTET_STREAM,
    Blob,
    Communication,
    CommunicationFile,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Project,
    ProjectCommunicationTerm,
    Role,
    SectionGrant,
)
from suno.core.organization_services import seed_communication_types
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SeedAndAccessTests(TestCase):
    def test_a_new_organization_gets_the_default_types(self) -> None:
        org = make_org("Nueva")
        rows = list(
            CommunicationType.objects.filter(org=org)
            .order_by("name")
            .values_list("name", "requires_response", "response_days", "response_day_kind")
        )
        self.assertEqual(
            rows,
            [
                ("Acta", False, None, "business"),
                ("Derecho de petición", True, 15, "business"),
                ("Informe", False, None, "business"),
                ("Notificación", False, None, "business"),
                ("Oficio", True, 10, "business"),
                ("Otro", False, None, "business"),
                ("Solicitud", True, 10, "business"),
            ],
        )

    def test_the_seed_is_idempotent_and_keeps_edits(self) -> None:
        world = corr_world()
        CommunicationType.objects.filter(org=world.org, name="Oficio").update(response_days=5)
        seed_communication_types(system_context(world.org.pk))
        self.assertEqual(CommunicationType.objects.filter(org=world.org).count(), 7)
        self.assertEqual(
            CommunicationType.objects.get(org=world.org, name="Oficio").response_days, 5
        )

    def test_only_the_administration_receives_the_section(self) -> None:
        world = corr_world()
        grant = SectionGrant.objects.get(user=world.admin, section=Section.CORRESPONDENCE)
        self.assertEqual((grant.role, grant.scope), (SectionRole.MANAGER, AccessScope.ORGANIZATION))
        supervisor = make_user(world.org, username="super-x", role=Role.SUPERVISOR)
        self.assertFalse(
            SectionGrant.objects.filter(user=supervisor, section=Section.CORRESPONDENCE).exists()
        )

    def test_octet_stream_is_a_blob_choice_but_not_a_phone_mime(self) -> None:
        from suno.attachments.validation import allowed_mime_types

        self.assertIn(OCTET_STREAM, dict(Blob._meta.get_field("mime").choices or []))
        self.assertNotIn(OCTET_STREAM, allowed_mime_types())


@skip_without_db
class ConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def rejected(self, model: type[models.Model], **values: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            model._default_manager.create(**values)

    def communication(self, **overrides: Any) -> Communication:
        w = self.w
        values: dict[str, Any] = {
            "org": w.org,
            "project": w.project,
            "direction": "IN",
            "year": 2026,
            "sequence": 1,
            "filing_number": "OB-1-E-2026-0001",
            "type": w.oficio,
            "subject": "Solicitud de información",
            "document_date": TODAY,
            "received_on": TODAY,
            "sender_entity": w.supervisor,
            "requires_response": True,
            "response_due_on": date(2026, 4, 8),
            "registered_by": w.admin,
        }
        values.update(overrides)
        return Communication.objects.create(**values)

    def test_entity_terms_come_in_pairs_and_in_range(self) -> None:
        w = self.w
        for days, kind in ((5, None), (None, "business"), (0, "business"), (121, "calendar")):
            with self.subTest(days=days, kind=kind):
                self.rejected(
                    CorrespondenceEntity, org=w.org, name=f"E {days} {kind}", created_by=w.admin,
                    inbound_response_days=days, inbound_day_kind=kind,
                )  # fmt: skip
        CorrespondenceEntity.objects.create(
            org=w.org, name="Con plazo", created_by=w.admin, outbound_response_days=120,
            outbound_day_kind="calendar",
        )  # fmt: skip

    def test_entity_names_are_unique_ignoring_case(self) -> None:
        self.rejected(
            CorrespondenceEntity, org=self.w.org, name="interventoría xyz", created_by=self.w.admin
        )

    def test_contact_emails(self) -> None:
        w = self.w
        base = {"org": w.org, "entity": w.supervisor, "created_by": w.admin}
        self.rejected(CorrespondenceContact, name="Mayúsculas", email="Ana2@x.com", **base)
        self.rejected(CorrespondenceContact, name="Repetido", email="ana@interventoria.com", **base)
        CorrespondenceContact.objects.create(
            name="Inactivo", email="ana@interventoria.com", is_active=False, **base
        )
        CorrespondenceContact.objects.create(name="Sin correo 1", **base)
        CorrespondenceContact.objects.create(name="Sin correo 2", **base)

    def test_type_and_project_terms(self) -> None:
        w = self.w
        self.rejected(CommunicationType, org=w.org, name="A", requires_response=False, response_days=5)
        self.rejected(CommunicationType, org=w.org, name="B", requires_response=True, response_days=0)
        self.rejected(CommunicationType, org=w.org, name="C", response_day_kind="weeks")
        ProjectCommunicationTerm.objects.create(
            org=w.org, project=w.project, type=w.oficio, requires_response=True, response_days=5,
            response_day_kind="calendar", updated_by=w.admin,
        )  # fmt: skip
        self.rejected(
            ProjectCommunicationTerm, org=w.org, project=w.project, type=w.oficio,
            requires_response=False, updated_by=w.admin,
        )  # fmt: skip

    def test_communication_rules(self) -> None:
        w = self.w
        self.communication()
        cases: dict[str, dict[str, Any]] = {
            "sequence repeated": {"filing_number": "OB-1-E-2026-9999"},
            "filing repeated": {"sequence": 2},
            "due without response": {
                "sequence": 3, "filing_number": "x3", "requires_response": False,
            },
            "response without due": {"sequence": 4, "filing_number": "x4", "response_due_on": None},
            "inbound without sender": {"sequence": 5, "filing_number": "x5", "sender_entity": None},
            "outbound with sender": {"sequence": 6, "filing_number": "x6", "direction": "OUT"},
            "http link": {"sequence": 7, "filing_number": "x7", "source_url": "http://mail.x/1"},
            "close without reason": {
                "sequence": 8, "filing_number": "x8", "closed_without_response_at": timezone.now(),
                "closed_without_response_by": w.admin,
            },
            "void without who": {
                "sequence": 9, "filing_number": "x9", "voided_at": timezone.now(),
                "void_reason": "Duplicada.",
            },
        }  # fmt: skip
        for label, overrides in cases.items():
            with self.subTest(label), self.assertRaises(IntegrityError), transaction.atomic():
                self.communication(**overrides)

    def test_recipients_responses_and_files(self) -> None:
        w = self.w
        request = self.communication()
        answer = self.communication(
            direction="OUT", sequence=1, filing_number="OB-1-S-2026-0001", sender_entity=None,
            requires_response=False, response_due_on=None,
        )  # fmt: skip
        link = {"org": w.org, "communication": answer}
        CommunicationRecipientEntity.objects.create(
            entity=w.supervisor, role="to", is_primary=True, **link
        )
        self.rejected(CommunicationRecipientEntity, entity=w.supplier, role="to", is_primary=True, **link)
        self.rejected(CommunicationRecipientEntity, entity=w.supplier, role="cc", is_primary=True, **link)
        self.rejected(CommunicationRecipientEntity, entity=w.supervisor, role="cc", **link)
        self.rejected(
            CommunicationResponse, org=w.org, request=request, response=request, created_by=w.admin
        )
        digest = hashlib.sha256(b"x").hexdigest()
        blob = Blob.objects.create(
            sha256=digest, size=1, mime=OCTET_STREAM, bucket_key=f"blobs/{digest[:2]}/{digest[2:4]}/{digest}"
        )
        files = {"org": w.org, "communication": request, "blob": blob, "created_by": w.admin}
        CommunicationFile.objects.create(role="original", file_name="a.eml", size=1, **files)
        self.rejected(CommunicationFile, role="original", file_name="b.eml", size=1, **files)
        self.rejected(CommunicationFile, role="attachment", file_name="c.pdf", size=0, **files)

    def test_the_prefix_only_takes_upper_letters_digits_and_dashes(self) -> None:
        Project.objects.filter(pk=self.w.project.pk).update(correspondence_prefix="OB-1")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Project.objects.filter(pk=self.w.project.pk).update(correspondence_prefix="ob 1")
```

`server/suno/core/tests/test_correspondence_migration.py`:

```python
"""La migración de correspondencia siembra los tipos y da la sección a la administración."""

from __future__ import annotations

import unittest
from importlib import import_module

from django.apps import apps
from django.test import SimpleTestCase, TestCase

from suno.authn.tests.factories import make_org, make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.models import CommunicationType, Role, SectionGrant
from suno.core.organization_services import DEFAULT_COMMUNICATION_TYPES
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

MIGRATION = import_module("suno.core.migrations.0035_correspondence")

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class CorrespondenceMigrationMappingTests(SimpleTestCase):
    def test_only_owner_and_admin_receive_the_section(self) -> None:
        expected = (Section.CORRESPONDENCE, SectionRole.MANAGER, AccessScope.ORGANIZATION)
        self.assertEqual(
            MIGRATION.CORRESPONDENCE_GRANTS, {Role.OWNER: expected, Role.ADMIN: expected}
        )

    def test_the_frozen_types_match_the_seed(self) -> None:
        self.assertEqual(MIGRATION.DEFAULT_TYPES, DEFAULT_COMMUNICATION_TYPES)


@skip_without_db
class CorrespondenceBackfillTests(TestCase):
    def test_backfill_is_idempotent(self) -> None:
        org = make_org("Previa")
        admin = make_user(org, username="admin-previa", role=Role.ADMIN)
        supervisor = make_user(org, username="super-previa", role=Role.SUPERVISOR)
        # Una organización y una membresía anteriores a la migración no tenían nada.
        SectionGrant.objects.filter(section=Section.CORRESPONDENCE).delete()
        CommunicationType.objects.filter(org=org).delete()
        MIGRATION.forwards_correspondence(apps, None)
        MIGRATION.forwards_correspondence(apps, None)
        self.assertEqual(CommunicationType.objects.filter(org=org).count(), 7)
        grants = SectionGrant.objects.filter(section=Section.CORRESPONDENCE, org=org)
        self.assertEqual(
            list(grants.values_list("user_id", "role", "scope")),
            [(admin.pk, SectionRole.MANAGER, AccessScope.ORGANIZATION)],
        )
        self.assertFalse(grants.filter(user=supervisor).exists())
        MIGRATION.reverse_correspondence(apps, None)
        self.assertFalse(SectionGrant.objects.filter(section=Section.CORRESPONDENCE).exists())
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_models.py suno/core/tests/test_correspondence_migration.py`
Expected: FAIL (`ImportError: cannot import name 'OCTET_STREAM'`).

- [ ] **Step 3: Modelos**

En `server/suno/core/models/base.py`, después de `class MimeType`:

```python
#: Correspondencia C1 (⚑D9): el tipo de un blob cuyos bytes no son de la lista blanca de la
#: app (un `.eml`, un `.msg` o un anexo cualquiera de un correo). No entra en `MimeType`: el
#: teléfono sigue sin poder subirlo.
OCTET_STREAM = "application/octet-stream"
BLOB_MIME_CHOICES = [*MimeType.choices, (OCTET_STREAM, "Binario")]
```

En `server/suno/core/models/record.py`, importar `BLOB_MIME_CHOICES` de `.base` y en `Blob` cambiar la línea de `mime` por:

```python
    mime = models.CharField(max_length=64, choices=BLOB_MIME_CHOICES, editable=False)
```

(y agregar al docstring de `Blob`, al final: "Desde la correspondencia C1, `mime` admite también `application/octet-stream` para los soportes que no son de la lista blanca de la app (⚑D9 del plan C1); los adjuntos de campo siguen limitados por `MimeType`.").

En `server/suno/core/models/project.py`, en `Project`, después de `status_date`:

```python
    #: Correspondencia C1 (spec 1.3, ⚑D5): prefijo del radicado. Vacío = el derivado del
    #: `code`; se fija en el primer radicado y no cambia mientras haya comunicaciones.
    correspondence_prefix = models.CharField(
        max_length=20, blank=True, default="", verbose_name="prefijo de correspondencia"
    )
```

y en sus `constraints`:

```python
            models.CheckConstraint(
                condition=models.Q(correspondence_prefix__regex=r"^[A-Z0-9-]*$"),
                name="project_correspondence_prefix_chars",
            ),
```

`server/suno/core/models/correspondence.py`:

```python
"""Correspondencia, pieza C1 (spec 1): directorio y tipos de la organización; comunicaciones,
contador del radicado, partes, respuestas y soportes de cada obra.

- El estado de una comunicación no se guarda: se deriva (`correspondence.states`).
- El radicado (`filing_number`) se calcula al crear y no se modifica nunca.
- Un soporte no se borra ni se reemplaza; mientras falte el original se puede subir uno.
- Las tablas de partes llevan organización (ADR-011) y se escriben directo: no hay
  `ManyToManyField` (⚑D7).
- La regla "un dominio en una sola entidad activa" la impone el servicio bajo el bloqueo de la
  organización (⚑D16): la BD no la puede expresar sobre un arreglo sin extensiones.
"""

from __future__ import annotations

import uuid

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower

from .base import OrgScopedModel

#: Tope de cualquier plazo (spec 1.1 y 1.2).
MAX_TERM_DAYS = 120
_KINDS = ["business", "calendar"]


class DayKind(models.TextChoices):
    BUSINESS = "business", "Días hábiles"
    CALENDAR = "calendar", "Días calendario"


class EntityRole(models.TextChoices):
    CLIENT = "client", "Cliente"
    SUPERVISOR = "supervisor", "Interventoría"
    SUBCONTRACTOR = "subcontractor", "Subcontratista"
    SUPPLIER = "supplier", "Proveedor"
    AUTHORITY = "authority", "Entidad pública"
    OTHER = "other", "Otro"


class Direction(models.TextChoices):
    IN = "IN", "Entrante"
    OUT = "OUT", "Saliente"


class RecipientRole(models.TextChoices):
    TO = "to", "Para"
    CC = "cc", "Con copia"


class FileRole(models.TextChoices):
    ORIGINAL = "original", "Original"
    ATTACHMENT = "attachment", "Anexo"


def _pair_ok(days: str, kind: str) -> Q:
    """Spec 1.1: los dos nulos, o días entre 1 y 120 con su clase. Los `isnull=False` del segundo
    caso no sobran: en SQL, `NULL >= 1` es `NULL` y un `CHECK` lo deja pasar."""
    both = Q(**{f"{days}__isnull": False, f"{kind}__isnull": False})
    return Q(**{f"{days}__isnull": True, f"{kind}__isnull": True}) | (
        both & Q(**{f"{days}__gte": 1, f"{days}__lte": MAX_TERM_DAYS, f"{kind}__in": _KINDS})
    )


def _term_checks(prefix: str) -> list[models.BaseConstraint]:
    """Spec 1.2: días nulos o entre 1 y 120; sin respuesta, sin días; clase conocida."""
    return [
        models.CheckConstraint(
            condition=Q(response_days__isnull=True)
            | Q(response_days__gte=1, response_days__lte=MAX_TERM_DAYS),
            name=f"{prefix}_days_range",
        ),
        models.CheckConstraint(
            condition=Q(requires_response=True) | Q(response_days__isnull=True),
            name=f"{prefix}_days_need_response",
        ),
        models.CheckConstraint(
            condition=Q(response_day_kind__in=_KINDS), name=f"{prefix}_day_kind"
        ),
    ]


def _author(verbose: str, *, null: bool = False) -> models.ForeignKey:
    return models.ForeignKey(
        "core.AppUser",
        null=null,
        blank=null,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=verbose,
    )


class CorrespondenceEntity(OrgScopedModel):
    """Entidad del directorio (spec 1.1): cliente, interventoría, proveedor… Compartida entre
    proyectos; no se borra si tiene comunicaciones: se desactiva."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, verbose_name="nombre")
    tax_id = models.CharField(max_length=40, blank=True, verbose_name="NIT")
    role = models.CharField(
        max_length=16, choices=EntityRole.choices, default=EntityRole.OTHER, verbose_name="tipo"
    )
    #: En minúscula y sin `@`; sin dominios de correo públicos (⚑D16).
    email_domains = ArrayField(
        models.CharField(max_length=253), default=list, blank=True, verbose_name="dominios"
    )
    #: Plazo para responder lo que esta entidad nos manda (lo que debemos).
    inbound_response_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="plazo para responderle"
    )
    inbound_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, null=True, blank=True, verbose_name="clase"
    )
    #: Plazo en que esta entidad debe respondernos (lo que nos deben).
    outbound_response_days = models.PositiveSmallIntegerField(
        null=True, blank=True, verbose_name="plazo en que nos responde"
    )
    outbound_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, null=True, blank=True, verbose_name="clase"
    )
    is_active = models.BooleanField(default=True, verbose_name="activa")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "correspondence_entity"
        ordering = ["name"]
        verbose_name = "entidad de correspondencia"
        verbose_name_plural = "entidades de correspondencia"
        constraints = [
            models.UniqueConstraint(Lower("name"), "org", name="corr_entity_org_name_ci_uq"),
            models.CheckConstraint(
                condition=_pair_ok("inbound_response_days", "inbound_day_kind"),
                name="corr_entity_inbound_term",
            ),
            models.CheckConstraint(
                condition=_pair_ok("outbound_response_days", "outbound_day_kind"),
                name="corr_entity_outbound_term",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class CorrespondenceContact(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    entity = models.ForeignKey(
        CorrespondenceEntity,
        on_delete=models.PROTECT,
        related_name="contacts",
        verbose_name="entidad",
    )
    name = models.CharField(max_length=160, verbose_name="nombre")
    position = models.CharField(max_length=120, blank=True, verbose_name="cargo")
    email = models.EmailField(blank=True, verbose_name="correo")
    phone = models.CharField(max_length=40, blank=True, verbose_name="teléfono")
    is_active = models.BooleanField(default=True, verbose_name="activo")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "correspondence_contact"
        ordering = ["name"]
        verbose_name = "contacto de correspondencia"
        verbose_name_plural = "contactos de correspondencia"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "email"],
                condition=Q(is_active=True) & ~Q(email=""),
                name="corr_contact_active_email_uq",
            ),
            models.CheckConstraint(
                condition=Q(email=Lower("email")), name="corr_contact_email_lower"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class CommunicationType(OrgScopedModel):
    """Tipo de comunicación de la organización (spec 1.2), con su plazo por defecto."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=80, verbose_name="nombre")
    requires_response = models.BooleanField(default=False, verbose_name="requiere respuesta")
    response_days = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="días")
    response_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, default=DayKind.BUSINESS, verbose_name="clase"
    )
    is_active = models.BooleanField(default=True, verbose_name="activo")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "communication_type"
        ordering = ["name"]
        verbose_name = "tipo de comunicación"
        verbose_name_plural = "tipos de comunicación"
        constraints = [
            models.UniqueConstraint(Lower("name"), "org", name="communication_type_org_name_ci_uq"),
            *_term_checks("communication_type"),
        ]

    def __str__(self) -> str:
        return self.name


class ProjectCommunicationTerm(OrgScopedModel):
    """Plazo de un tipo en una obra (spec 1.2). Sin fila, la obra usa el de la organización."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project", on_delete=models.CASCADE, related_name="communication_terms"
    )
    type = models.ForeignKey(CommunicationType, on_delete=models.PROTECT, related_name="+")
    requires_response = models.BooleanField(verbose_name="requiere respuesta")
    response_days = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="días")
    response_day_kind = models.CharField(
        max_length=10, choices=DayKind.choices, default=DayKind.BUSINESS, verbose_name="clase"
    )
    updated_by = _author("editó")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_communication_term"
        verbose_name = "plazo de la obra"
        verbose_name_plural = "plazos de la obra"
        constraints = [
            models.UniqueConstraint(fields=["project", "type"], name="project_communication_term_uq"),
            *_term_checks("project_communication_term"),
        ]


class CorrespondenceCounter(OrgScopedModel):
    """Consecutivo del radicado por obra, sentido y año (spec 1.3). Se toma con
    `select_for_update` dentro de la transacción del registro."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    direction = models.CharField(max_length=3, choices=Direction.choices)
    year = models.PositiveSmallIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "correspondence_counter"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "direction", "year"], name="corr_counter_uq"
            ),
        ]


class Communication(OrgScopedModel):
    """Una comunicación radicada (spec 1.3)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project", on_delete=models.PROTECT, related_name="communications"
    )
    direction = models.CharField(max_length=3, choices=Direction.choices, verbose_name="sentido")
    year = models.PositiveSmallIntegerField(verbose_name="año")
    sequence = models.PositiveIntegerField(verbose_name="consecutivo")
    #: `PREFIJO-E|S-AAAA-NNNN`. No se modifica nunca.
    filing_number = models.CharField(max_length=40, verbose_name="radicado")
    type = models.ForeignKey(
        CommunicationType, on_delete=models.PROTECT, related_name="communications"
    )
    subject = models.CharField(max_length=300, verbose_name="asunto")
    summary = models.TextField(blank=True, verbose_name="resumen")
    document_date = models.DateField(verbose_name="fecha del documento")
    #: Entrante: cuándo se recibió. Saliente: cuándo se envió. Desde aquí corre el plazo.
    received_on = models.DateField(verbose_name="fecha de recibo o envío")
    sender_entity = models.ForeignKey(
        CorrespondenceEntity,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sent_communications",
    )
    sender_contact = models.ForeignKey(
        CorrespondenceContact,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="sent_communications",
    )
    external_reference = models.CharField(
        max_length=80, blank=True, verbose_name="referencia externa"
    )
    #: `Message-ID` del correo (spec 3). Para la deduplicación de C2.
    message_id = models.CharField(max_length=998, blank=True, verbose_name="Message-ID")
    source_url = models.URLField(max_length=2000, blank=True, verbose_name="enlace al webmail")
    requires_response = models.BooleanField(verbose_name="requiere respuesta")
    response_due_on = models.DateField(null=True, blank=True, verbose_name="fecha límite")
    closed_without_response_at = models.DateTimeField(null=True, blank=True)
    closed_without_response_by = _author("cerró sin respuesta", null=True)
    closed_without_response_reason = models.CharField(max_length=500, blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = _author("anuló", null=True)
    void_reason = models.CharField(max_length=500, blank=True)
    registered_by = _author("radicó")
    registered_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "communication"
        ordering = ["-registered_at", "-sequence"]
        verbose_name = "comunicación"
        verbose_name_plural = "comunicaciones"
        constraints = [
            models.UniqueConstraint(
                fields=["project", "direction", "year", "sequence"],
                name="communication_sequence_uq",
            ),
            models.UniqueConstraint(
                fields=["project", "filing_number"], name="communication_filing_uq"
            ),
            models.CheckConstraint(
                condition=Q(sequence__gte=1), name="communication_sequence_positive"
            ),
            models.CheckConstraint(
                condition=Q(requires_response=True, response_due_on__isnull=False)
                | Q(requires_response=False, response_due_on__isnull=True),
                name="communication_due_coherent",
            ),
            models.CheckConstraint(
                condition=Q(direction="IN", sender_entity__isnull=False)
                | Q(direction="OUT", sender_entity__isnull=True, sender_contact__isnull=True),
                name="communication_sender_by_direction",
            ),
            models.CheckConstraint(
                condition=Q(source_url="") | Q(source_url__startswith="https://"),
                name="communication_source_https",
            ),
            models.CheckConstraint(
                condition=Q(
                    closed_without_response_at__isnull=True,
                    closed_without_response_by__isnull=True,
                    closed_without_response_reason="",
                )
                | (
                    Q(
                        closed_without_response_at__isnull=False,
                        closed_without_response_by__isnull=False,
                    )
                    & ~Q(closed_without_response_reason="")
                ),
                name="communication_closed_ok",
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, voided_by__isnull=True, void_reason="")
                | (Q(voided_at__isnull=False, voided_by__isnull=False) & ~Q(void_reason="")),
                name="communication_void_ok",
            ),
        ]
        indexes = [
            models.Index(fields=["project", "received_on"], name="communication_received_idx"),
            models.Index(
                fields=["org", "message_id"],
                condition=~Q(message_id=""),
                name="communication_message_id_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.filing_number


class CommunicationRecipientEntity(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="recipient_entity_links"
    )
    entity = models.ForeignKey(
        CorrespondenceEntity, on_delete=models.PROTECT, related_name="received_links"
    )
    role = models.CharField(max_length=2, choices=RecipientRole.choices)
    #: Destinatario principal de una saliente: de él sale el plazo de la entidad (⚑D7).
    is_primary = models.BooleanField(default=False)

    class Meta:
        db_table = "communication_recipient_entity"
        constraints = [
            models.UniqueConstraint(
                fields=["communication", "entity"], name="comm_recipient_entity_uq"
            ),
            models.UniqueConstraint(
                fields=["communication"],
                condition=Q(is_primary=True),
                name="comm_recipient_one_primary",
            ),
            models.CheckConstraint(
                condition=Q(is_primary=False) | Q(role="to"), name="comm_recipient_primary_is_to"
            ),
        ]


class CommunicationRecipientContact(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="recipient_contact_links"
    )
    contact = models.ForeignKey(
        CorrespondenceContact, on_delete=models.PROTECT, related_name="received_links"
    )
    role = models.CharField(max_length=2, choices=RecipientRole.choices)

    class Meta:
        db_table = "communication_recipient_contact"
        constraints = [
            models.UniqueConstraint(
                fields=["communication", "contact"], name="comm_recipient_contact_uq"
            ),
        ]


class CommunicationResponse(OrgScopedModel):
    """`response` responde a `request` (spec 1.3). Las reglas de proyecto, sentido y respuesta
    requerida las comprueba el servicio."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    request = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="response_links"
    )
    response = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="request_links"
    )
    created_by = _author("ligó")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communication_response"
        constraints = [
            models.UniqueConstraint(fields=["request", "response"], name="communication_response_uq"),
            models.CheckConstraint(
                condition=~Q(request=F("response")), name="communication_response_not_self"
            ),
        ]


class CommunicationFile(OrgScopedModel):
    """Soporte inmutable de una comunicación (spec 1.3): el original y sus anexos."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="files"
    )
    blob = models.ForeignKey("core.Blob", on_delete=models.PROTECT, related_name="+")
    role = models.CharField(max_length=10, choices=FileRole.choices)
    #: El nombre que traía (solo para mostrarlo; la descarga usa uno generado, ⚑D9).
    file_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=120, blank=True)
    size = models.PositiveBigIntegerField()
    created_by = _author("subió")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communication_file"
        ordering = ["created_at", "file_name"]
        constraints = [
            models.UniqueConstraint(
                fields=["communication"],
                condition=Q(role="original"),
                name="communication_one_original",
            ),
            models.CheckConstraint(condition=Q(size__gte=1), name="communication_file_size"),
        ]


class CommunicationFormToken(OrgScopedModel):
    """El `nonce` de un formulario de radicación ya usado (⚑D8, como `CostImportToken`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nonce = models.CharField(max_length=64, unique=True)
    used_by = _author("radicó")
    used_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "communication_form_token"
```

En `server/suno/core/models/__init__.py`: agregar `- \`correspondence\` — directorio, tipos, comunicaciones y soportes (correspondencia, pieza C1).` al docstring; importar `BLOB_MIME_CHOICES` y `OCTET_STREAM` desde `.base`, y desde `.correspondence`:

```python
from .correspondence import (
    Communication,
    CommunicationFile,
    CommunicationFormToken,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceCounter,
    CorrespondenceEntity,
    DayKind,
    Direction,
    EntityRole,
    FileRole,
    ProjectCommunicationTerm,
    RecipientRole,
)
```

y los mismos nombres (más `"BLOB_MIME_CHOICES"` y `"OCTET_STREAM"`) en `__all__`.

- [ ] **Step 4: Siembra, señal, accesos y Admin**

En `server/suno/core/organization_services.py`: cambiar el docstring a `"""Configuración de la organización: "Días de pago" (costos, pieza 7b) y catálogos por defecto (correspondencia C1)."""`, agregar `from suno.core.models import CommunicationType, Organization` y `from suno.core.scoping import lock_organization, scoped_qs`, y al final:

```python
#: Tipos de comunicación de toda organización nueva (correspondencia C1, spec 1.2): nombre,
#: requiere respuesta y días hábiles. La migración 0035 guarda una copia congelada.
DEFAULT_COMMUNICATION_TYPES: tuple[tuple[str, bool, int | None], ...] = (
    ("Oficio", True, 10),
    ("Solicitud", True, 10),
    ("Derecho de petición", True, 15),
    ("Notificación", False, None),
    ("Acta", False, None),
    ("Informe", False, None),
    ("Otro", False, None),
)


def seed_communication_types(ctx: RequestContext) -> None:
    """Crea los tipos por defecto que falten en la organización del contexto (⚑D15). Un tipo
    con el mismo nombre (sin distinguir mayúsculas) ya existente se deja como está."""
    scoped_qs(ctx, CommunicationType).bulk_create(
        [
            CommunicationType(
                org_id=ctx.org_id,
                name=name,
                requires_response=requires,
                response_days=days,
                response_day_kind="business",
            )
            for name, requires, days in DEFAULT_COMMUNICATION_TYPES
        ],
        ignore_conflicts=True,
    )
```

En `server/suno/core/signals.py`: importar `Organization` desde `suno.core.models` y `seed_communication_types` desde `suno.core.organization_services`, y agregar:

```python
@receiver(post_save, sender=Organization, dispatch_uid="core.seed_communication_types")
def seed_organization_catalogs(
    sender: type[Organization], instance: Organization, created: bool, **kwargs: object
) -> None:
    """Correspondencia C1 (⚑D15): toda organización nueva nace con los tipos por defecto."""
    if created:
        seed_communication_types(system_context(instance.pk))
```

En `server/suno/core/access_services.py`, en `LEGACY_GRANTS`, en las tuplas de `"OWNER"` y de `"ADMIN"`, después de la línea de `Section.LABOR`:

```python
        (Section.CORRESPONDENCE, SectionRole.MANAGER, AccessScope.ORGANIZATION),
```

En `server/suno/core/admin.py`, importar `Communication`, `CommunicationType` y `CorrespondenceEntity` desde `suno.core.models` y al final:

```python
@admin.register(CorrespondenceEntity)
class CorrespondenceEntityAdmin(ReadOnlyAdmin):
    """Correspondencia C1 (⚑D27): se edita en la web, con auditoría."""

    list_display = ("name", "role", "is_active", "org")
    list_filter = ("role", "is_active")


@admin.register(CommunicationType)
class CommunicationTypeAdmin(ReadOnlyAdmin):
    list_display = ("name", "requires_response", "response_days", "response_day_kind", "org")


@admin.register(Communication)
class CommunicationAdmin(ReadOnlyAdmin):
    list_display = ("filing_number", "project", "direction", "subject", "received_on", "org")
    list_filter = ("direction",)
```

- [ ] **Step 5: Migración**

```bash
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations core --name correspondence"
```

Expected: `0035_correspondence.py` con las tablas nuevas, `project.correspondence_prefix` y su `CHECK`, `AlterField` de `blob.mime` y de `sectiongrant.section`, y el cambio de `section_grant_role_allowed` (`RemoveConstraint` + `AddConstraint`). Revisar que no traiga nada más. Agregar al principio del archivo (después de los imports, importando `from django.utils import timezone`):

```python
#: Copia congelada de `core.organization_services.DEFAULT_COMMUNICATION_TYPES` (⚑D15).
DEFAULT_TYPES = (
    ("Oficio", True, 10),
    ("Solicitud", True, 10),
    ("Derecho de petición", True, 15),
    ("Notificación", False, None),
    ("Acta", False, None),
    ("Informe", False, None),
    ("Otro", False, None),
)
#: Como `0031_labor`: la administración que ya existía recibe Correspondencia (⚑D3).
CORRESPONDENCE_GRANTS = {
    "OWNER": ("CORRESPONDENCE", "MANAGER", "organization"),
    "ADMIN": ("CORRESPONDENCE", "MANAGER", "organization"),
}


def forwards_correspondence(apps, schema_editor):
    """Idempotente: no toca tipos ni accesos que ya existan."""
    Organization = apps.get_model("core", "Organization")
    CommunicationType = apps.get_model("core", "CommunicationType")
    Membership = apps.get_model("core", "Membership")
    SectionGrant = apps.get_model("core", "SectionGrant")
    CommunicationType.objects.bulk_create(
        [
            CommunicationType(
                org_id=org_id,
                name=name,
                requires_response=requires,
                response_days=days,
                response_day_kind="business",
                is_active=True,
            )
            for org_id in Organization.objects.values_list("pk", flat=True)
            for name, requires, days in DEFAULT_TYPES
        ],
        ignore_conflicts=True,
    )
    now = timezone.now()
    existing = set(
        SectionGrant.objects.filter(section="CORRESPONDENCE").values_list("org_id", "user_id")
    )
    grants = []
    for org_id, user_id, role in Membership.objects.filter(
        role__in=list(CORRESPONDENCE_GRANTS)
    ).values_list("org_id", "user_id", "role"):
        if (org_id, user_id) in existing:
            continue
        section, grant_role, scope = CORRESPONDENCE_GRANTS[role]
        existing.add((org_id, user_id))
        grants.append(
            SectionGrant(
                org_id=org_id,
                user_id=user_id,
                section=section,
                role=grant_role,
                scope=scope,
                active=True,
                granted_at=now,
                updated_at=now,
            )
        )
    SectionGrant.objects.bulk_create(grants)


def reverse_correspondence(apps, schema_editor):
    """Las tablas se borran con la migración; aquí solo los accesos a la sección."""
    apps.get_model("core", "SectionProjectScope").objects.filter(
        grant__section="CORRESPONDENCE"
    ).delete()
    apps.get_model("core", "SectionGrant").objects.filter(section="CORRESPONDENCE").delete()
```

y como **última** operación de `operations`:

```python
        migrations.RunPython(forwards_correspondence, reverse_correspondence),
```

(Comprobar contra `0031_labor.py` que `SectionGrant` no tenga otros campos obligatorios; si los tiene, copiarlos de allí.)

- [ ] **Step 6: Correr y ver que pasan**

```bash
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_models.py suno/core/tests/test_correspondence_migration.py suno/core/tests/test_models.py suno/core/tests/test_scoping.py suno/core/tests/test_policies.py suno/core/tests/test_section_access.py
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
```

Expected: PASS; `No changes detected`. Las pruebas de `core` confirman que todas las tablas nuevas tienen `org_id NOT NULL` y se pueden acotar con `scoped_qs`.

- [ ] **Step 7: Commit**

```bash
git add server/suno/core server/suno/correspondence
git commit -m "feat(correspondencia): modelos, migración 0035, tipos por defecto y acceso de la administración

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 7: Directorio (entidades, contactos y coincidencias)

**Files:**
- Create: `server/suno/correspondence/common.py`, `server/suno/correspondence/directory.py`
- Test: `server/suno/correspondence/tests/test_directory.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_directory.py`:

```python
"""Correspondencia C1, spec 1.1, 3.4 y 4: directorio de la organización."""

from __future__ import annotations

import unittest

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, CorrespondenceContact, CorrespondenceEntity
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.directory import (
    ContactData,
    EntityData,
    create_contact,
    create_entity,
    match_addresses,
    parse_domains,
    update_contact,
    update_entity,
)

from .factories import corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ParseDomainsTests(unittest.TestCase):
    def test_lowercase_without_at_and_without_repeats(self) -> None:
        self.assertEqual(
            parse_domains("@Cliente.gov.co, cliente.gov.co;\nOBRA.co"), ("cliente.gov.co", "obra.co")
        )


@skip_without_db
class EntityTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_the_contributor_creates_entities_without_terms(self) -> None:
        ctx = self.w.ctx(self.w.contributor)
        entity = create_entity(ctx, EntityData(name="Alcaldía", role="authority",
                                               email_domains=("alcaldia.gov.co",)))  # fmt: skip
        self.assertEqual(entity.created_by_id, self.w.contributor.pk)
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditAction.CORRESPONDENCE_ENTITY_CREATED,
                target=f"correspondence_entity:{entity.pk}",
            ).exists()
        )
        with self.assertRaises(CorrespondenceRejected) as caught:
            create_entity(ctx, EntityData(name="Otra", inbound_days=5, inbound_kind="calendar"))
        self.assertIn("Solo el Gestor", caught.exception.errors[0])

    def test_the_viewer_creates_nothing(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_entity(self.w.ctx(self.w.viewer), EntityData(name="Nada"))

    def test_domains(self) -> None:
        ctx = self.w.ctx()
        cases = {
            "gmail.com": "es un correo público",
            "no_es_dominio": "no es un dominio válido",
            "interventoria.com": "ya es de Interventoría XYZ",
        }
        for domain, message in cases.items():
            with self.subTest(domain=domain), self.assertRaises(CorrespondenceRejected) as caught:
                create_entity(ctx, EntityData(name=f"E {domain}", email_domains=(domain,)))
            self.assertIn(message, " ".join(caught.exception.errors))

    def test_names_are_unique_ignoring_case(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            create_entity(self.w.ctx(), EntityData(name="  concretos sa "))

    def test_the_manager_sets_terms_and_deactivating_frees_the_domain(self) -> None:
        ctx = self.w.ctx()
        data = EntityData(
            name="Interventoría XYZ", role="supervisor", email_domains=("interventoria.com",),
            inbound_days=5, inbound_kind="calendar", outbound_days=3, outbound_kind="business",
        )  # fmt: skip
        entity = update_entity(ctx, self.w.supervisor.pk, data)
        self.assertEqual((entity.inbound_response_days, entity.inbound_day_kind), (5, "calendar"))
        self.assertEqual((entity.outbound_response_days, entity.outbound_day_kind), (3, "business"))
        event = AuditEvent.objects.get(action=AuditAction.CORRESPONDENCE_ENTITY_UPDATED)
        self.assertEqual(event.metadata["before"]["inbound"], [None, None])
        self.assertEqual(event.metadata["after"]["inbound"], [5, "calendar"])
        update_entity(ctx, entity.pk, EntityData(name="Interventoría XYZ", role="supervisor",
                                                 email_domains=("interventoria.com",),
                                                 is_active=False))  # fmt: skip
        create_entity(ctx, EntityData(name="Nueva interventoría", email_domains=("interventoria.com",)))

    def test_only_the_manager_edits(self) -> None:
        with self.assertRaises(PermissionDenied):
            update_entity(self.w.ctx(self.w.contributor), self.w.supplier.pk,
                          EntityData(name="Concretos SAS"))  # fmt: skip

    def test_terms_out_of_range(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            create_entity(self.w.ctx(), EntityData(name="X", outbound_days=121, outbound_kind="business"))


@skip_without_db
class ContactTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_create_normalizes_the_email(self) -> None:
        contact = create_contact(
            self.w.ctx(self.w.contributor),
            ContactData(entity_id=self.w.supplier.pk, name="Luis", email=" Luis@Concretos.CO "),
        )
        self.assertEqual(contact.email, "luis@concretos.co")

    def test_an_active_email_belongs_to_one_contact(self) -> None:
        data = ContactData(entity_id=self.w.supplier.pk, name="Otra Ana", email="ana@interventoria.com")
        with self.assertRaises(CorrespondenceRejected):
            create_contact(self.w.ctx(), data)

    def test_not_in_an_inactive_entity(self) -> None:
        CorrespondenceEntity.objects.filter(pk=self.w.supplier.pk).update(is_active=False)
        with self.assertRaises(CorrespondenceRejected):
            create_contact(self.w.ctx(), ContactData(entity_id=self.w.supplier.pk, name="Luis"))

    def test_the_manager_moves_and_deactivates(self) -> None:
        data = ContactData(entity_id=self.w.supplier.pk, name="Ana Pérez",
                           email="ana@interventoria.com", is_active=False)  # fmt: skip
        update_contact(self.w.ctx(), self.w.ana.pk, data)
        ana = CorrespondenceContact.objects.get(pk=self.w.ana.pk)
        self.assertEqual((ana.entity_id, ana.is_active), (self.w.supplier.pk, False))
        with self.assertRaises(PermissionDenied):
            update_contact(self.w.ctx(self.w.contributor), self.w.ana.pk, data)


@skip_without_db
class MatchTests(TestCase):
    def test_exact_contact_then_domain(self) -> None:
        w = corr_world()
        found = match_addresses(
            w.ctx(), ["ANA@interventoria.com", "otro@interventoria.com", "x@gmail.com"]
        )
        self.assertEqual(found["ana@interventoria.com"].contact, w.ana)
        self.assertEqual(found["ana@interventoria.com"].entity, w.supervisor)
        self.assertIsNone(found["otro@interventoria.com"].contact)
        self.assertEqual(found["otro@interventoria.com"].entity, w.supervisor)
        self.assertIsNone(found["x@gmail.com"].entity)

    def test_inactive_ones_do_not_match(self) -> None:
        w = corr_world()
        CorrespondenceEntity.objects.filter(pk=w.supervisor.pk).update(is_active=False)
        found = match_addresses(w.ctx(), ["ana@interventoria.com"])
        self.assertIsNone(found["ana@interventoria.com"].entity)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_directory.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.correspondence.common'`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/common.py`:

```python
"""Piezas compartidas de los servicios de correspondencia."""

from __future__ import annotations

from collections.abc import Sequence

from .deadlines import DAY_KINDS, MAX_TERM_DAYS

__all__ = ["MIN_REASON", "CorrespondenceRejected", "clean_reason", "term_errors"]

#: Motivo mínimo del cierre sin respuesta (spec 1.3) y de la anulación (⚑D14).
MIN_REASON = 10
MAX_REASON = 500


class CorrespondenceRejected(Exception):
    """La operación no se hace; `errors` son mensajes para el usuario."""

    def __init__(self, errors: Sequence[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = list(errors)


def clean_reason(text: str, what: str) -> str:
    reason = " ".join(text.split())
    if len(reason) < MIN_REASON:
        raise CorrespondenceRejected([f"Escribe el motivo {what} (al menos {MIN_REASON} letras)."])
    if len(reason) > MAX_REASON:
        raise CorrespondenceRejected([f"El motivo {what} pasa de {MAX_REASON} caracteres."])
    return reason


def term_errors(days: int | None, kind: str | None, what: str) -> list[str]:
    """Un plazo opcional: sin días no hay nada que revisar (la clase se descarta)."""
    if days is None:
        return []
    if not 1 <= days <= MAX_TERM_DAYS:
        return [f"{what}: los días van de 1 a {MAX_TERM_DAYS}."]
    if kind not in DAY_KINDS:
        return [f"{what}: elige días hábiles o calendario."]
    return []
```

`server/suno/correspondence/directory.py`:

```python
"""Directorio de la organización (correspondencia C1, spec 1.1): entidades y contactos.

- Leer: cualquier rol de la sección. Crear: Gestor y Colaborador (este, sin plazos). Editar,
  desactivar y fijar plazos: el Gestor con alcance de organización (⚑D4).
- Toda escritura bloquea antes la organización (`lock_organization`, ⚑D16): así se serializan
  los nombres, los correos de contacto y la regla "un dominio, una entidad activa".
- Nada se borra: se desactiva.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import CorrespondenceContact, CorrespondenceEntity, EntityRole
from suno.core.policies import (
    can_add_correspondence_contacts,
    can_manage_correspondence_directory,
)
from suno.core.scoping import lock_organization, scoped_qs

from .common import CorrespondenceRejected, term_errors

__all__ = [
    "PUBLIC_DOMAINS",
    "ContactData",
    "EntityData",
    "Match",
    "create_contact",
    "create_entity",
    "match_addresses",
    "parse_domains",
    "update_contact",
    "update_entity",
]

#: No identifican una entidad (spec 1.1).
PUBLIC_DOMAINS = frozenset({"gmail.com", "outlook.com", "hotmail.com", "yahoo.com", "icloud.com"})
_DOMAIN = re.compile(r"^[a-z0-9-]+(\.[a-z0-9-]+)+$")
_EMAIL = re.compile(r"^[^@\s]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")
_SPLIT = re.compile(r"[,;\s]+")
MAX_ENTITY_NAME = 200
MAX_TAX_ID = 40
MAX_DOMAINS = 20
MAX_DOMAIN = 253
MAX_CONTACT_NAME = 160
MAX_POSITION = 120
MAX_EMAIL = 254
MAX_PHONE = 40
TERMS_ONLY_MANAGER = "Solo el Gestor de toda la organización fija plazos de una entidad."


@dataclass(frozen=True)
class EntityData:
    name: str
    role: str = "other"
    tax_id: str = ""
    email_domains: tuple[str, ...] = ()
    inbound_days: int | None = None
    inbound_kind: str | None = None
    outbound_days: int | None = None
    outbound_kind: str | None = None
    is_active: bool = True

    @property
    def has_terms(self) -> bool:
        return self.inbound_days is not None or self.outbound_days is not None


@dataclass(frozen=True)
class ContactData:
    entity_id: UUID
    name: str
    position: str = ""
    email: str = ""
    phone: str = ""
    is_active: bool = True


@dataclass(frozen=True)
class Match:
    """Lo que el directorio sabe de una dirección: contacto exacto o, si no, entidad por
    dominio (spec 3.4)."""

    email: str
    entity: CorrespondenceEntity | None = None
    contact: CorrespondenceContact | None = None


def parse_domains(text: str) -> tuple[str, ...]:
    """Separados por comas, punto y coma o espacios; en minúscula, sin `@` y sin repetir."""
    found: list[str] = []
    for raw in _SPLIT.split(text):
        domain = raw.strip().lower().lstrip("@")
        if domain and domain not in found:
            found.append(domain)
    return tuple(found)


def _length(value: str, limit: int, what: str) -> list[str]:
    return [f"{what} pasa de {limit} caracteres."] if len(value.strip()) > limit else []


def entity_errors(data: EntityData) -> list[str]:
    errors: list[str] = []
    if not data.name.strip():
        errors.append("Escribe el nombre de la entidad.")
    errors += _length(data.name, MAX_ENTITY_NAME, "El nombre")
    errors += _length(data.tax_id, MAX_TAX_ID, "El NIT")
    if data.role not in EntityRole.values:
        errors.append("Elige el tipo de entidad.")
    if len(data.email_domains) > MAX_DOMAINS:
        errors.append(f"Una entidad lleva como mucho {MAX_DOMAINS} dominios.")
    for domain in data.email_domains:
        if domain in PUBLIC_DOMAINS:
            errors.append(f"{domain} es un correo público: no identifica una entidad.")
        elif len(domain) > MAX_DOMAIN or not _DOMAIN.match(domain):
            errors.append(f"{domain} no es un dominio válido.")
    errors += term_errors(data.inbound_days, data.inbound_kind, "Plazo para responderle")
    errors += term_errors(data.outbound_days, data.outbound_kind, "Plazo en que nos responde")
    return errors


def _entity_fields(data: EntityData) -> dict[str, Any]:
    return {
        "name": data.name.strip(),
        "tax_id": data.tax_id.strip(),
        "role": data.role,
        "email_domains": list(data.email_domains),
        "inbound_response_days": data.inbound_days,
        "inbound_day_kind": data.inbound_kind if data.inbound_days is not None else None,
        "outbound_response_days": data.outbound_days,
        "outbound_day_kind": data.outbound_kind if data.outbound_days is not None else None,
        "is_active": data.is_active,
    }


def _entity_metadata(entity: CorrespondenceEntity) -> dict[str, Any]:
    return {
        "name": entity.name,
        "role": entity.role,
        "domains": list(entity.email_domains),
        "active": entity.is_active,
        "inbound": [entity.inbound_response_days, entity.inbound_day_kind],
        "outbound": [entity.outbound_response_days, entity.outbound_day_kind],
    }


def _entity_clashes(
    ctx: RequestContext, data: EntityData, exclude: UUID | None = None
) -> list[str]:
    """Con la organización bloqueada: nombre repetido y dominios de otra entidad activa."""
    errors: list[str] = []
    named = scoped_qs(ctx, CorrespondenceEntity).filter(name__iexact=data.name.strip())
    if exclude is not None:
        named = named.exclude(pk=exclude)
    if named.exists():
        errors.append(f"Ya hay una entidad llamada {data.name.strip()}.")
    if data.is_active and data.email_domains:
        others = scoped_qs(ctx, CorrespondenceEntity).filter(
            is_active=True, email_domains__overlap=list(data.email_domains)
        )
        if exclude is not None:
            others = others.exclude(pk=exclude)
        for other in others.order_by("name"):
            shared = ", ".join(sorted(set(other.email_domains) & set(data.email_domains)))
            errors.append(f"El dominio {shared} ya es de {other.name}.")
    return errors


def create_entity(ctx: RequestContext, data: EntityData) -> CorrespondenceEntity:
    if not can_add_correspondence_contacts(ctx, ctx.org_id):
        raise PermissionDenied
    if data.has_terms and not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise CorrespondenceRejected([TERMS_ONLY_MANAGER])
    errors = entity_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        errors = _entity_clashes(ctx, data)
        if errors:
            raise CorrespondenceRejected(errors)
        entity = scoped_qs(ctx, CorrespondenceEntity).create(
            org_id=ctx.org_id, created_by_id=ctx.user_id, **_entity_fields(data)
        )
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_ENTITY_CREATED,
            target=f"correspondence_entity:{entity.pk}",
            metadata=_entity_metadata(entity),
        )
    return entity


def update_entity(ctx: RequestContext, entity_id: UUID, data: EntityData) -> CorrespondenceEntity:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = entity_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        entity = (
            scoped_qs(ctx, CorrespondenceEntity).select_for_update().filter(pk=entity_id).first()
        )
        if entity is None:
            raise Http404
        errors = _entity_clashes(ctx, data, exclude=entity.pk)
        if errors:
            raise CorrespondenceRejected(errors)
        before = _entity_metadata(entity)
        for field, value in _entity_fields(data).items():
            setattr(entity, field, value)
        entity.updated_by_id = ctx.user_id
        entity.save()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_ENTITY_UPDATED,
            target=f"correspondence_entity:{entity.pk}",
            metadata={"before": before, "after": _entity_metadata(entity)},
        )
    return entity


def contact_errors(data: ContactData) -> list[str]:
    errors: list[str] = []
    if not data.name.strip():
        errors.append("Escribe el nombre del contacto.")
    errors += _length(data.name, MAX_CONTACT_NAME, "El nombre")
    errors += _length(data.position, MAX_POSITION, "El cargo")
    errors += _length(data.phone, MAX_PHONE, "El teléfono")
    email = data.email.strip().lower()
    if email and (len(email) > MAX_EMAIL or not _EMAIL.match(email)):
        errors.append(f"{email} no es un correo válido.")
    return errors


def _contact_fields(data: ContactData) -> dict[str, Any]:
    return {
        "entity_id": data.entity_id,
        "name": data.name.strip(),
        "position": data.position.strip(),
        "email": data.email.strip().lower(),
        "phone": data.phone.strip(),
        "is_active": data.is_active,
    }


def _contact_metadata(contact: CorrespondenceContact) -> dict[str, Any]:
    return {
        "entity": str(contact.entity_id),
        "name": contact.name,
        "email": contact.email,
        "active": contact.is_active,
    }


def _active_entity(ctx: RequestContext, entity_id: UUID) -> CorrespondenceEntity:
    entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id, is_active=True).first()
    if entity is None:
        raise CorrespondenceRejected(["Elige una entidad activa del directorio."])
    return entity


def _contact_clashes(
    ctx: RequestContext, data: ContactData, exclude: UUID | None = None
) -> list[str]:
    email = data.email.strip().lower()
    if not (data.is_active and email):
        return []
    found = scoped_qs(ctx, CorrespondenceContact).select_related("entity")
    found = found.filter(is_active=True, email=email)
    if exclude is not None:
        found = found.exclude(pk=exclude)
    other = found.first()
    if other is None:
        return []
    return [f"El correo {email} ya es de {other.name} ({other.entity.name})."]


def create_contact(ctx: RequestContext, data: ContactData) -> CorrespondenceContact:
    if not can_add_correspondence_contacts(ctx, ctx.org_id):
        raise PermissionDenied
    errors = contact_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        _active_entity(ctx, data.entity_id)
        errors = _contact_clashes(ctx, data)
        if errors:
            raise CorrespondenceRejected(errors)
        contact = scoped_qs(ctx, CorrespondenceContact).create(
            org_id=ctx.org_id, created_by_id=ctx.user_id, **_contact_fields(data)
        )
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_CONTACT_CREATED,
            target=f"correspondence_contact:{contact.pk}",
            metadata=_contact_metadata(contact),
        )
    return contact


def update_contact(
    ctx: RequestContext, contact_id: UUID, data: ContactData
) -> CorrespondenceContact:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = contact_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        contact = (
            scoped_qs(ctx, CorrespondenceContact).select_for_update().filter(pk=contact_id).first()
        )
        if contact is None:
            raise Http404
        if data.entity_id != contact.entity_id:
            _active_entity(ctx, data.entity_id)
        errors = _contact_clashes(ctx, data, exclude=contact.pk)
        if errors:
            raise CorrespondenceRejected(errors)
        before = _contact_metadata(contact)
        for field, value in _contact_fields(data).items():
            setattr(contact, field, value)
        contact.updated_by_id = ctx.user_id
        contact.save()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_CONTACT_UPDATED,
            target=f"correspondence_contact:{contact.pk}",
            metadata={"before": before, "after": _contact_metadata(contact)},
        )
    return contact


def match_addresses(ctx: RequestContext, emails: Iterable[str]) -> dict[str, Match]:
    """Por dirección (en minúscula): el contacto activo con ese correo exacto y su entidad; si
    no hay, la entidad activa con ese dominio. Dos consultas, sin importar cuántas sean."""
    wanted = sorted({email.strip().lower() for email in emails if "@" in email})
    if not wanted:
        return {}
    contacts = {
        contact.email: contact
        for contact in scoped_qs(ctx, CorrespondenceContact)
        .select_related("entity")
        .filter(is_active=True, entity__is_active=True, email__in=wanted)
    }
    domains = sorted({email.rsplit("@", 1)[1] for email in wanted})
    by_domain: dict[str, CorrespondenceEntity] = {}
    for entity in (
        scoped_qs(ctx, CorrespondenceEntity)
        .filter(is_active=True, email_domains__overlap=domains)
        .order_by("name")
    ):
        for domain in entity.email_domains:
            by_domain.setdefault(domain, entity)
    found: dict[str, Match] = {}
    for email in wanted:
        contact = contacts.get(email)
        if contact is not None:
            found[email] = Match(email=email, entity=contact.entity, contact=contact)
        else:
            found[email] = Match(email=email, entity=by_domain.get(email.rsplit("@", 1)[1]))
    return found
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_directory.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): directorio de entidades y contactos con coincidencias por correo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Tipos, plazos de la obra, prefijo y plazo que aplica

**Files:**
- Create: `server/suno/correspondence/catalog.py`
- Test: `server/suno/correspondence/tests/test_catalog.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_catalog.py`:

```python
"""Correspondencia C1, spec 1.2, 1.3 y 2.3: tipos, plazos de la obra, prefijo y plazo."""

from __future__ import annotations

import unittest

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase, TestCase

from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Project,
    ProjectCommunicationTerm,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.catalog import (
    TypeData,
    clear_project_term,
    create_type,
    default_prefix,
    effective_prefix,
    resolve_term,
    set_prefix,
    set_project_term,
    update_type,
)
from suno.correspondence.common import CorrespondenceRejected

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class PrefixTests(SimpleTestCase):
    def test_default_prefix(self) -> None:
        cases = {"OB-1": "OB-1", "ob 1": "OB-1", "": "PRY", "--": "PRY", "Vía Ñandú 2": "V-A-AND-2",
                 "X" * 30: "X" * 20}  # fmt: skip
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertEqual(default_prefix(code), expected)

    def test_effective_prefix(self) -> None:
        self.assertEqual(effective_prefix(Project(code="ob-1")), "OB-1")
        self.assertEqual(effective_prefix(Project(code="ob-1", correspondence_prefix="INT")), "INT")


@skip_without_db
class TypeTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_create_and_update(self) -> None:
        ctx = self.w.ctx()
        kind = create_type(ctx, TypeData("Circular", True, 5, "calendar"))
        self.assertEqual((kind.response_days, kind.response_day_kind), (5, "calendar"))
        update_type(ctx, kind.pk, TypeData("Circular", False, None, "business", is_active=False))
        kind.refresh_from_db()
        self.assertEqual((kind.requires_response, kind.is_active), (False, False))
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        self.assertTrue(
            {AuditAction.COMMUNICATION_TYPE_CREATED, AuditAction.COMMUNICATION_TYPE_UPDATED}
            <= actions
        )

    def test_rules(self) -> None:
        ctx = self.w.ctx()
        for data in (
            TypeData("oficio", True, 10),  # nombre repetido
            TypeData("Aviso", False, 5),  # informativo con plazo
            TypeData("Aviso", True, 121),
            TypeData("", True, 5),
        ):
            with self.subTest(data=data), self.assertRaises(CorrespondenceRejected):
                create_type(ctx, data)

    def test_only_the_manager(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_type(self.w.ctx(self.w.contributor), TypeData("Aviso", False, None))


@skip_without_db
class ProjectTermTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_set_and_clear(self) -> None:
        ctx = self.w.ctx()
        set_project_term(ctx, self.w.project, self.w.oficio.pk, requires_response=True, days=5,
                         kind="calendar")  # fmt: skip
        term = ProjectCommunicationTerm.objects.get(project=self.w.project, type=self.w.oficio)
        self.assertEqual((term.response_days, term.response_day_kind), (5, "calendar"))
        set_project_term(ctx, self.w.project, self.w.oficio.pk, requires_response=False,
                         days=None, kind="business")  # fmt: skip
        clear_project_term(ctx, self.w.project, self.w.oficio.pk)
        self.assertFalse(ProjectCommunicationTerm.objects.exists())
        events = AuditEvent.objects.filter(action=AuditAction.CORRESPONDENCE_TERM_CHANGED)
        self.assertEqual(events.count(), 3)
        self.assertIsNone(events.order_by("created_at").last().metadata["after"])

    def test_only_the_manager(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_project_term(self.w.ctx(self.w.contributor), self.w.project, self.w.oficio.pk,
                             requires_response=True, days=5, kind="business")  # fmt: skip

    def test_an_informative_term_has_no_days(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk,
                             requires_response=False, days=5, kind="business")  # fmt: skip


@skip_without_db
class ResolveTermTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()
        CorrespondenceEntity.objects.filter(pk=self.w.supervisor.pk).update(
            inbound_response_days=5, inbound_day_kind="calendar",
            outbound_response_days=3, outbound_day_kind="business",
        )  # fmt: skip
        self.w.supervisor.refresh_from_db()

    def test_inbound_uses_the_inbound_term_of_the_sender(self) -> None:
        term = resolve_term(self.w.ctx(), self.w.project, self.w.oficio, "IN", self.w.supervisor)
        self.assertEqual(term.label, "5 días calendario — plazo de la entidad Interventoría XYZ")

    def test_outbound_uses_the_outbound_term_of_the_recipient(self) -> None:
        term = resolve_term(self.w.ctx(), self.w.project, self.w.oficio, "OUT", self.w.supervisor)
        self.assertEqual((term.days, term.kind), (3, "business"))

    def test_the_project_over_the_type_and_the_entity_over_both(self) -> None:
        set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk, requires_response=True,
                         days=7, kind="calendar")  # fmt: skip
        ctx = self.w.ctx()
        self.assertEqual(resolve_term(ctx, self.w.project, self.w.oficio, "IN", None).days, 7)
        self.assertEqual(resolve_term(ctx, self.w.other_project, self.w.oficio, "IN", None).days, 10)
        term = resolve_term(ctx, self.w.project, self.w.oficio, "IN", self.w.supervisor)
        self.assertEqual(term.days, 5)

    def test_the_project_turns_off_the_response(self) -> None:
        set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk, requires_response=False,
                         days=None, kind="business")  # fmt: skip
        term = resolve_term(self.w.ctx(), self.w.project, self.w.oficio, "IN", self.w.supervisor)
        self.assertFalse(term.requires_response)

    def test_an_informative_type_stays_informative(self) -> None:
        term = resolve_term(self.w.ctx(), self.w.project, self.w.informe, "IN", self.w.supervisor)
        self.assertFalse(term.requires_response)


@skip_without_db
class SetPrefixTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_set_while_there_are_no_communications(self) -> None:
        set_prefix(self.w.ctx(), self.w.project, " int-01 ")
        self.w.project.refresh_from_db()
        self.assertEqual(self.w.project.correspondence_prefix, "INT-01")
        event = AuditEvent.objects.get(action=AuditAction.CORRESPONDENCE_PREFIX_CHANGED)
        self.assertEqual(event.metadata, {"before": "OB-1", "after": "INT-01"})

    def test_bad_prefixes(self) -> None:
        for prefix in ("", "-AB", "AB CD", "Ñ", "A" * 21):
            with self.subTest(prefix=prefix), self.assertRaises(CorrespondenceRejected):
                set_prefix(self.w.ctx(), self.w.project, prefix)

    def test_fixed_once_there_are_communications(self) -> None:
        Communication.objects.create(
            org=self.w.org, project=self.w.project, direction="IN", year=2026, sequence=1,
            filing_number="OB-1-E-2026-0001", type=self.w.informe, subject="x",
            document_date=TODAY, received_on=TODAY, sender_entity=self.w.supervisor,
            requires_response=False, registered_by=self.w.admin,
        )  # fmt: skip
        with self.assertRaises(CorrespondenceRejected) as caught:
            set_prefix(self.w.ctx(), self.w.project, "INT")
        self.assertIn("quedó fijo", caught.exception.errors[0])

    def test_only_the_manager(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_prefix(self.w.ctx(self.w.contributor), self.w.project, "INT")
        self.assertEqual(CommunicationType.objects.filter(org=self.w.org).count(), 7)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_catalog.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.correspondence.catalog'`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/catalog.py`:

```python
"""Tipos de comunicación, plazos de la obra, prefijo del radicado y plazo que aplica
(correspondencia C1, spec 1.2, 1.3 y 2.3).

- Tipos: los gestiona el Gestor de toda la organización (`can_manage_correspondence_directory`),
  con la organización bloqueada (⚑D16). No se borran: se desactivan.
- Plazos de la obra y prefijo: `can_manage_correspondence_terms`, con el proyecto bloqueado.
  Cambiar un plazo no toca las fechas límite ya guardadas (spec 2.3).
- El prefijo vacío es el derivado del código (⚑D5); se fija en el primer radicado.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Project,
    ProjectCommunicationTerm,
)
from suno.core.policies import (
    can_manage_correspondence_directory,
    can_manage_correspondence_terms,
)
from suno.core.scoping import lock_organization, scoped_qs
from suno.materials.common import lock_project

from .common import CorrespondenceRejected, term_errors
from .deadlines import DAY_KINDS, Level, ResolvedTerm, pick_term

__all__ = [
    "DEFAULT_PREFIX",
    "TypeData",
    "clear_project_term",
    "create_type",
    "default_prefix",
    "effective_prefix",
    "level_errors",
    "resolve_term",
    "set_prefix",
    "set_project_term",
    "update_type",
]

DEFAULT_PREFIX = "PRY"
MAX_PREFIX = 20
PREFIX_PATTERN = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,19}$")
BAD_PREFIX = (
    "El prefijo lleva de 1 a 20 letras sin tilde, números o guiones, y empieza por letra o número."
)
PREFIX_FIXED = (
    "La obra ya tiene comunicaciones: el prefijo quedó fijo para que los radicados no cambien."
)
MAX_TYPE_NAME = 80


@dataclass(frozen=True)
class TypeData:
    name: str
    requires_response: bool
    response_days: int | None
    response_day_kind: str = "business"
    is_active: bool = True


def level_errors(requires_response: bool, days: int | None, kind: str) -> list[str]:
    errors: list[str] = []
    if kind not in DAY_KINDS:
        errors.append("Elige días hábiles o calendario.")
    if not requires_response and days is not None:
        errors.append("Lo que no requiere respuesta no lleva plazo.")
    return errors + term_errors(days, kind, "Plazo")


def _type_errors(data: TypeData) -> list[str]:
    errors: list[str] = []
    name = data.name.strip()
    if not name:
        errors.append("Escribe el nombre del tipo.")
    elif len(name) > MAX_TYPE_NAME:
        errors.append(f"El nombre pasa de {MAX_TYPE_NAME} caracteres.")
    return errors + level_errors(data.requires_response, data.response_days, data.response_day_kind)


def _type_metadata(kind: CommunicationType) -> dict[str, Any]:
    return {
        "name": kind.name,
        "requires_response": kind.requires_response,
        "days": kind.response_days,
        "kind": kind.response_day_kind,
        "active": kind.is_active,
    }


def _type_taken(ctx: RequestContext, name: str, exclude: UUID | None = None) -> bool:
    found = scoped_qs(ctx, CommunicationType).filter(name__iexact=name.strip())
    if exclude is not None:
        found = found.exclude(pk=exclude)
    return found.exists()


def create_type(ctx: RequestContext, data: TypeData) -> CommunicationType:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = _type_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        if _type_taken(ctx, data.name):
            raise CorrespondenceRejected([f"Ya hay un tipo llamado {data.name.strip()}."])
        kind = scoped_qs(ctx, CommunicationType).create(
            org_id=ctx.org_id,
            name=data.name.strip(),
            requires_response=data.requires_response,
            response_days=data.response_days,
            response_day_kind=data.response_day_kind,
            is_active=data.is_active,
        )
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_TYPE_CREATED,
            target=f"communication_type:{kind.pk}",
            metadata=_type_metadata(kind),
        )
    return kind


def update_type(ctx: RequestContext, type_id: UUID, data: TypeData) -> CommunicationType:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    errors = _type_errors(data)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        kind = scoped_qs(ctx, CommunicationType).select_for_update().filter(pk=type_id).first()
        if kind is None:
            raise Http404
        if _type_taken(ctx, data.name, exclude=kind.pk):
            raise CorrespondenceRejected([f"Ya hay un tipo llamado {data.name.strip()}."])
        before = _type_metadata(kind)
        kind.name = data.name.strip()
        kind.requires_response = data.requires_response
        kind.response_days = data.response_days
        kind.response_day_kind = data.response_day_kind
        kind.is_active = data.is_active
        kind.save()
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_TYPE_UPDATED,
            target=f"communication_type:{kind.pk}",
            metadata={"before": before, "after": _type_metadata(kind)},
        )
    return kind


def default_prefix(code: str) -> str:
    """El código en mayúsculas, con lo que no sea `[A-Z0-9-]` cambiado por guiones, sin guiones
    repetidos ni en los extremos y a 20 caracteres; si no queda nada, `PRY` (⚑D5)."""
    text = re.sub(r"[^A-Z0-9-]+", "-", code.upper())
    text = re.sub(r"-{2,}", "-", text).strip("-")[:MAX_PREFIX].strip("-")
    return text or DEFAULT_PREFIX


def effective_prefix(project: Project) -> str:
    return project.correspondence_prefix or default_prefix(project.code)


def set_prefix(ctx: RequestContext, project: Project, prefix: str) -> Project:
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    value = prefix.strip().upper()
    if not PREFIX_PATTERN.match(value):
        raise CorrespondenceRejected([BAD_PREFIX])
    with transaction.atomic():
        lock_project(ctx, project)
        if scoped_qs(ctx, Communication).filter(project=project).exists():
            raise CorrespondenceRejected([PREFIX_FIXED])
        rows = scoped_qs(ctx, Project).filter(pk=project.pk)
        stored = rows.values_list("correspondence_prefix", flat=True).get()
        rows.update(correspondence_prefix=value)
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_PREFIX_CHANGED,
            target=f"project:{project.pk}",
            metadata={"before": stored or default_prefix(project.code), "after": value},
        )
    project.correspondence_prefix = value
    return project


def _level(term: ProjectCommunicationTerm | None) -> list[Any] | None:
    if term is None:
        return None
    return [term.requires_response, term.response_days, term.response_day_kind]


def _project_type(ctx: RequestContext, type_id: UUID) -> CommunicationType:
    kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
    if kind is None:
        raise Http404
    return kind


def set_project_term(
    ctx: RequestContext,
    project: Project,
    type_id: UUID,
    *,
    requires_response: bool,
    days: int | None,
    kind: str,
) -> ProjectCommunicationTerm:
    """Crea o cambia el plazo del tipo en la obra. Las fechas ya guardadas no cambian."""
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    errors = level_errors(requires_response, days, kind)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_project(ctx, project)
        communication_type = _project_type(ctx, type_id)
        term = (
            scoped_qs(ctx, ProjectCommunicationTerm)
            .select_for_update()
            .filter(project=project, type=communication_type)
            .first()
        )
        before = _level(term)
        if term is None:
            term = ProjectCommunicationTerm(
                org_id=ctx.org_id, project=project, type=communication_type
            )
        term.requires_response = requires_response
        term.response_days = days
        term.response_day_kind = kind
        term.updated_by_id = ctx.user_id
        term.save()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_TERM_CHANGED,
            target=f"project:{project.pk}",
            metadata={"type": communication_type.name, "before": before, "after": _level(term)},
        )
    return term


def clear_project_term(ctx: RequestContext, project: Project, type_id: UUID) -> None:
    """"Usar el de la organización": quita el plazo de la obra para ese tipo."""
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        communication_type = _project_type(ctx, type_id)
        term = (
            scoped_qs(ctx, ProjectCommunicationTerm)
            .select_for_update()
            .filter(project=project, type=communication_type)
            .first()
        )
        if term is None:
            return
        before = _level(term)
        scoped_qs(ctx, ProjectCommunicationTerm).filter(pk=term.pk).delete()
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_TERM_CHANGED,
            target=f"project:{project.pk}",
            metadata={"type": communication_type.name, "before": before, "after": None},
        )


def resolve_term(
    ctx: RequestContext,
    project: Project,
    communication_type: CommunicationType,
    direction: str,
    entity: CorrespondenceEntity | None,
) -> ResolvedTerm:
    """Spec 2.3. `entity`: en una entrante, la remitente; en una saliente, el destinatario
    principal. Se aplica su plazo `inbound` o `outbound` según el sentido."""
    row = (
        scoped_qs(ctx, ProjectCommunicationTerm)
        .filter(project=project, type=communication_type)
        .first()
    )
    organization = Level(
        communication_type.requires_response,
        communication_type.response_days,
        communication_type.response_day_kind,
    )
    project_level = (
        None
        if row is None
        else Level(row.requires_response, row.response_days, row.response_day_kind)
    )
    entity_level: Level | None = None
    if entity is not None:
        if direction == "IN":
            days, day_kind = entity.inbound_response_days, entity.inbound_day_kind
        else:
            days, day_kind = entity.outbound_response_days, entity.outbound_day_kind
        if days is not None and day_kind is not None:
            entity_level = Level(True, days, day_kind)
    return pick_term(
        organization=organization,
        project=project_level,
        entity=entity_level,
        entity_name=entity.name if entity is not None else "",
    )
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_catalog.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): tipos, plazos de la obra, prefijo del radicado y plazo que aplica

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Soportes: carga en dos pasos, token firmado, registro y descarga

**Files:**
- Create: `server/suno/correspondence/files.py`
- Modify: `server/suno/correspondence/tests/factories.py` (agregar `sample_eml`)
- Test: `server/suno/correspondence/tests/test_files.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

Al final de `server/suno/correspondence/tests/factories.py` (agregar `from email.message import EmailMessage` a los imports):

```python
def sample_eml(
    *,
    sender: str = "Ana Pérez <ana@interventoria.com>",
    to: str = "Obra <obra@constructora.com>",
    cc: str = "",
    subject: str = "Solicitud de información",
    date_header: str = "Tue, 17 Mar 2026 10:00:00 -0500",
    message_id: str = "<abc123@interventoria.com>",
    body: str = "Solicitamos el informe de avance.",
    html: bool = False,
    attachments: Sequence[tuple[str, bytes]] = (("oficio.pdf", PDF),),
) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Date"] = date_header
    msg["Message-ID"] = message_id
    msg.set_content(body, subtype="html" if html else "plain")
    for name, data in attachments:
        main, sub = ("application", "pdf") if data.startswith(b"%PDF-") else ("application", "octet-stream")
        msg.add_attachment(data, maintype=main, subtype=sub, filename=name)
    return msg.as_bytes()
```

`server/suno/correspondence/tests/test_files.py`:

```python
"""Correspondencia C1, spec 1.3 y 3, ⚑D8–⚑D10: carga, token, registro, GC y descarga."""

from __future__ import annotations

import tempfile
import unittest
from datetime import timedelta
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from suno.attachments.services import collect_unconfirmed_uploads
from suno.attachments.storage import get_blob_store
from suno.core.models import OCTET_STREAM, Blob, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.files import (
    load_upload,
    original_kind,
    register_staged,
    sign_upload,
    stage_original,
    verify_staged,
)

from .factories import PDF, corr_world, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 24


class OriginalKindTests(unittest.TestCase):
    def test_kinds(self) -> None:
        self.assertEqual(original_kind("oficio.PDF", PDF), "pdf")
        self.assertEqual(original_kind("correo.msg", OLE), "msg")
        self.assertEqual(original_kind("correo.eml", b"From: a@b.co"), "eml")
        for name, data in (("foto.png", b"\x89PNG\r\n\x1a\n"), ("x.msg", b"no ole"), ("a.txt", b"x")):
            with self.subTest(name=name), self.assertRaises(CorrespondenceRejected):
                original_kind(name, data)


@skip_without_db
class StageTests(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()

    def upload(self, name: str, data: bytes) -> SimpleUploadedFile:
        return SimpleUploadedFile(name, data)

    def test_an_eml_stages_the_original_and_its_attachments_without_blob_rows(self) -> None:
        staged = stage_original(self.upload("correo.eml", sample_eml()), "correo.eml")
        self.assertEqual(staged.kind, "eml")
        self.assertEqual(staged.parsed.subject if staged.parsed else "", "Solicitud de información")
        roles = [(f.role, f.name, f.mime) for f in staged.files]
        self.assertEqual(
            roles,
            [("original", "correo.eml", OCTET_STREAM), ("attachment", "oficio.pdf", "application/pdf")],
        )
        store = get_blob_store()
        for f in staged.files:
            self.assertEqual(store.head(f.sha256).size, f.size)
        self.assertFalse(Blob.objects.filter(pk__in=[f.sha256 for f in staged.files]).exists())

    def test_a_pdf_original(self) -> None:
        staged = stage_original(self.upload("oficio.pdf", PDF), "oficio.pdf")
        self.assertEqual((staged.kind, staged.parsed, len(staged.files)), ("pdf", None, 1))
        self.assertEqual(staged.files[0].content_type, "application/pdf")

    def test_a_broken_eml_and_the_size_limit(self) -> None:
        with self.assertRaises(CorrespondenceRejected) as caught:
            stage_original(self.upload("x.eml", b"hola"), "x.eml")
        self.assertIn("no es un correo", caught.exception.errors[0])
        with mock.patch.object(files, "MAX_EML_BYTES", 10), self.assertRaises(CorrespondenceRejected):
            stage_original(self.upload("oficio.pdf", PDF), "oficio.pdf")

    def test_verify_and_register(self) -> None:
        staged = stage_original(self.upload("correo.eml", sample_eml()), "correo.eml")
        verify_staged(staged.files)
        blobs = register_staged(staged.files)
        self.assertEqual(set(blobs), {f.sha256 for f in staged.files})
        self.assertEqual(blobs[staged.files[0].sha256].mime, OCTET_STREAM)
        self.assertEqual(register_staged(staged.files).keys(), blobs.keys())  # idempotente

    def test_a_vanished_object_has_expired(self) -> None:
        staged = stage_original(self.upload("oficio.pdf", PDF + b"x"), "oficio.pdf")
        get_blob_store().delete(staged.files[0].sha256)
        with self.assertRaises(CorrespondenceRejected) as caught:
            verify_staged(staged.files)
        self.assertIn("venció", caught.exception.errors[0])

    def test_the_gc_collects_what_was_never_filed(self) -> None:
        kept = stage_original(self.upload("a.pdf", PDF + b"kept"), "a.pdf").files
        lost = stage_original(self.upload("b.pdf", PDF + b"lost"), "b.pdf").files
        register_staged(kept)
        result = collect_unconfirmed_uploads(now=timezone.now() + timedelta(hours=25))
        self.assertEqual(result.deleted, (lost[0].sha256,))
        self.assertEqual(get_blob_store().head(kept[0].sha256).size, kept[0].size)


@skip_without_db
class TokenTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_round_trip(self) -> None:
        ctx = self.w.ctx()
        staged = files.StagedFile("original", "a" * 64, 10, "application/pdf", "o.pdf", "application/pdf")
        token = sign_upload(ctx, self.w.project, [staged], message_id="<m@x>")
        loaded = load_upload(ctx, self.w.project, token)
        self.assertEqual((loaded.files, loaded.message_id), ((staged,), "<m@x>"))
        self.assertTrue(loaded.nonce)

    def test_rejections(self) -> None:
        ctx = self.w.ctx()
        token = sign_upload(ctx, self.w.project)
        with self.assertRaises(CorrespondenceRejected):
            load_upload(self.w.ctx(self.w.contributor), self.w.project, token)
        with self.assertRaises(CorrespondenceRejected):
            load_upload(ctx, self.w.other_project, token)
        with self.assertRaises(CorrespondenceRejected):
            load_upload(ctx, self.w.project, token + "x")
        with mock.patch.object(files, "TOKEN_MAX_AGE", -1), self.assertRaises(CorrespondenceRejected) as caught:
            load_upload(ctx, self.w.project, token)
        self.assertIn("venció", caught.exception.errors[0])

    def test_a_tampered_file_row_is_rejected(self) -> None:
        ctx = self.w.ctx()
        bad = files.StagedFile("original", "../x", 10, "application/pdf", "o.pdf", "x")
        with self.assertRaises(CorrespondenceRejected):
            load_upload(ctx, self.w.project, sign_upload(ctx, self.w.project, [bad]))


class DownloadNameTests(unittest.TestCase):
    def test_generated_names(self) -> None:
        communication = mock.Mock(filing_number="OB-1-E-2026-0001")
        original = CommunicationFile(role="original", file_name="Oficio 114.EML")
        odd = CommunicationFile(role="attachment", file_name="planos.d<w>g")
        self.assertEqual(files.download_name(communication, original, 0), "OB-1-E-2026-0001-original.eml")
        self.assertEqual(files.download_name(communication, odd, 3), "OB-1-E-2026-0001-anexo-03.bin")
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_files.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/files.py`:

```python
"""Soportes de la correspondencia (spec 1.3 y 3, ⚑D8–⚑D10 y ⚑D22).

Carga en dos pasos **sin método nuevo en el puerto `BlobStore`**:

1. **Subir:** se leen los bytes de la petición (máx. 25 MB), se reconoce el original (`.eml`,
   `.msg` o PDF), se analiza el `.eml` y se sube cada archivo con `put_blob` **sin** crear la fila
   `Blob`. Sus huellas viajan firmadas en el formulario (`sign_upload`: 1 h, `nonce` de un uso).
2. **Radicar:** `verify_staged` comprueba con `head` que cada objeto sigue en el almacén (fuera de
   la transacción: es I/O) y `register_staged` crea las filas `Blob` dentro de ella.

Lo subido y nunca radicado no tiene fila `Blob`: lo borra el GC de siempre
(`attachments.services.collect_unconfirmed_uploads`, 24 h). **No autoriza**: quien llama ya
comprobó la política.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.http import Http404

from suno.attachments import validation
from suno.attachments.blobstore import BlobStore, ObjectNotFound, normalize_sha256
from suno.attachments.services import register_server_upload
from suno.attachments.storage import get_blob_store
from suno.attachments.web import Upload, sniff_mime
from suno.core.context import RequestContext
from suno.core.models import OCTET_STREAM, Blob, Communication, CommunicationFile, FileRole, Project
from suno.core.policies import can_read_correspondence
from suno.core.scoping import blob_registry

from .common import CorrespondenceRejected
from .eml import MAX_EML_BYTES, EmlRejected, ParsedEmail, clean_file_name, parse_eml

__all__ = [
    "ACCEPT_ORIGINAL",
    "Staged",
    "StagedFile",
    "UploadToken",
    "download_name",
    "download_url",
    "load_upload",
    "original_kind",
    "register_staged",
    "sign_upload",
    "stage_original",
    "verify_staged",
]

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
KIND_EML = "eml"
KIND_MSG = "msg"
KIND_PDF = "pdf"
ORIGINAL_CONTENT_TYPES = {
    KIND_EML: "message/rfc822",
    KIND_MSG: "application/vnd.ms-outlook",
    KIND_PDF: "application/pdf",
}
#: Para el `accept` del `<input type="file">`.
ACCEPT_ORIGINAL = ".eml,.msg,.pdf,message/rfc822,application/vnd.ms-outlook,application/pdf"
TOKEN_SALT = "suno.correspondence.upload"
#: Una hora, como las vistas previas de importación (ADR-0036); muy por debajo de las 24 h del GC.
TOKEN_MAX_AGE = 3600
MAX_CONTENT_TYPE = 120
EXPIRED = "La carga del archivo venció: vuelve a subirlo."
BAD_TOKEN = "El formulario no es válido: vuelve a empezar."
_EXTENSION = re.compile(r"^[a-z0-9]{1,8}$")


@dataclass(frozen=True)
class StagedFile:
    role: str
    sha256: str
    size: int
    #: El de la fila `Blob`: de la lista blanca si los bytes casan; si no, `OCTET_STREAM`.
    mime: str
    name: str
    content_type: str

    def as_list(self) -> list[Any]:
        return [self.role, self.sha256, self.size, self.mime, self.name, self.content_type]

    @classmethod
    def from_list(cls, row: Sequence[Any]) -> StagedFile:
        role, sha256, size, mime, name, content_type = row
        if role not in FileRole.values or int(size) < 1:
            raise ValueError("Fila de archivo inválida.")
        if mime != OCTET_STREAM and not validation.is_allowed_mime(mime):
            raise ValueError("MIME inválido.")
        return cls(
            role=str(role),
            sha256=normalize_sha256(str(sha256)),
            size=int(size),
            mime=str(mime),
            name=clean_file_name(str(name), "archivo"),
            content_type=str(content_type)[:MAX_CONTENT_TYPE],
        )


@dataclass(frozen=True)
class Staged:
    kind: str
    files: tuple[StagedFile, ...]
    parsed: ParsedEmail | None


@dataclass(frozen=True)
class UploadToken:
    nonce: str
    files: tuple[StagedFile, ...]
    message_id: str


def _read(upload: Upload, limit: int) -> bytes:
    size = upload.size or 0
    too_big = f"El archivo pesa más de {limit // (1024 * 1024)} MB."
    if size <= 0:
        raise CorrespondenceRejected(["El archivo está vacío."])
    if size > limit:
        raise CorrespondenceRejected([too_big])
    data = b"".join(upload.chunks())
    if len(data) > limit:
        raise CorrespondenceRejected([too_big])
    return data


def original_kind(name: str, data: bytes) -> str:
    """⚑D10: PDF por sus bytes; `.msg` por extensión y firma OLE; `.eml` por extensión (y luego
    porque se analiza)."""
    extension = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if data.startswith(b"%PDF-"):
        return KIND_PDF
    if extension == "msg" and data.startswith(OLE_MAGIC):
        return KIND_MSG
    if extension == "eml":
        return KIND_EML
    raise CorrespondenceRejected(["El original debe ser un correo (.eml o .msg) o un PDF."])


def _stage(data: bytes, *, role: str, name: str, content_type: str, store: BlobStore) -> StagedFile:
    sha256 = hashlib.sha256(data).hexdigest()
    mime = sniff_mime(data[: validation.SNIFF_LENGTH]) or OCTET_STREAM
    if not blob_registry().filter(pk=sha256).exists():
        handle, path = tempfile.mkstemp(prefix="suno-correspondencia-")
        try:
            with os.fdopen(handle, "wb") as target:
                target.write(data)
            store.put_blob(sha256=sha256, path=path, size=len(data), mime=mime)
        finally:
            os.unlink(path)
    return StagedFile(
        role=role,
        sha256=sha256,
        size=len(data),
        mime=mime,
        name=name,
        content_type=content_type[:MAX_CONTENT_TYPE],
    )


def stage_original(upload: Upload, name: str, *, store: BlobStore | None = None) -> Staged:
    """Paso 1: el original (y, si es un `.eml`, sus anexos) queda en el almacén sin `Blob`."""
    data = _read(upload, MAX_EML_BYTES)
    kind = original_kind(name, data)
    parsed: ParsedEmail | None = None
    if kind == KIND_EML:
        try:
            parsed = parse_eml(data, tz=ZoneInfo(settings.TIME_ZONE))
        except EmlRejected as exc:
            raise CorrespondenceRejected([str(exc)]) from exc
    blob_store = store or get_blob_store()
    staged = [
        _stage(
            data,
            role=str(FileRole.ORIGINAL),
            name=clean_file_name(name, f"original.{kind}"),
            content_type=ORIGINAL_CONTENT_TYPES[kind],
            store=blob_store,
        )
    ]
    for attachment in parsed.attachments if parsed is not None else ():
        staged.append(
            _stage(
                attachment.data,
                role=str(FileRole.ATTACHMENT),
                name=attachment.name,
                content_type=attachment.content_type,
                store=blob_store,
            )
        )
    return Staged(kind=kind, files=tuple(staged), parsed=parsed)


def sign_upload(
    ctx: RequestContext,
    project: Project,
    staged: Sequence[StagedFile] = (),
    *,
    message_id: str = "",
) -> str:
    """El token del formulario de radicación, también al empezar en blanco (⚑D8)."""
    payload = {
        "org": str(ctx.org_id),
        "user": str(ctx.user_id),
        "project": str(project.pk),
        "nonce": secrets.token_urlsafe(24),
        "files": [item.as_list() for item in staged],
        "message_id": message_id,
    }
    return signing.dumps(payload, salt=TOKEN_SALT, compress=True)


def load_upload(ctx: RequestContext, project: Project, token: str) -> UploadToken:
    try:
        payload = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.SignatureExpired as exc:
        raise CorrespondenceRejected([EXPIRED]) from exc
    except signing.BadSignature as exc:
        raise CorrespondenceRejected([BAD_TOKEN]) from exc
    expected = (str(ctx.org_id), str(ctx.user_id), str(project.pk))
    found = (payload.get("org"), payload.get("user"), payload.get("project"))
    nonce = payload.get("nonce")
    if found != expected or not isinstance(nonce, str) or not nonce:
        raise CorrespondenceRejected([BAD_TOKEN])
    try:
        rows = tuple(StagedFile.from_list(row) for row in payload.get("files", []))
    except (TypeError, ValueError) as exc:
        raise CorrespondenceRejected([BAD_TOKEN]) from exc
    return UploadToken(nonce=nonce, files=rows, message_id=str(payload.get("message_id", ""))[:998])


def verify_staged(staged: Sequence[StagedFile], *, store: BlobStore | None = None) -> None:
    """Fuera de la transacción: cada archivo sin fila `Blob` debe seguir en el almacén."""
    registered = set(
        blob_registry().filter(pk__in=[item.sha256 for item in staged]).values_list("pk", flat=True)
    )
    blob_store = store or get_blob_store()
    for item in staged:
        if item.sha256 in registered:
            continue
        try:
            head = blob_store.head(item.sha256)
        except ObjectNotFound as exc:
            raise CorrespondenceRejected([EXPIRED]) from exc
        if head.size != item.size:
            raise CorrespondenceRejected([EXPIRED])


def register_staged(staged: Sequence[StagedFile]) -> dict[str, Blob]:
    """Dentro de la transacción del registro: las filas `Blob` (`ON CONFLICT DO NOTHING`)."""
    return {
        item.sha256: register_server_upload(item.sha256, size=item.size, mime=item.mime).blob
        for item in staged
    }


def download_name(communication: Communication, file: CommunicationFile, number: int) -> str:
    """⚑D9: `<radicado>-original.<ext>` o `<radicado>-anexo-NN.<ext>`; la extensión del nombre
    original solo si es `[a-z0-9]{1,8}` (si no, `bin`)."""
    extension = file.file_name.lower().rsplit(".", 1)[-1] if "." in file.file_name else ""
    if not _EXTENSION.match(extension):
        extension = "bin"
    suffix = "original" if file.role == FileRole.ORIGINAL else f"anexo-{number:02d}"
    return f"{communication.filing_number}-{suffix}.{extension}"


def download_url(
    ctx: RequestContext,
    project: Project,
    communication: Communication,
    file: CommunicationFile,
    number: int,
) -> str:
    """URL prefirmada, **después** de comprobar que se lee la correspondencia de la obra (el
    `Blob` no tiene organización), como `costs.services.support_url`."""
    if (
        not can_read_correspondence(ctx, project)
        or communication.project_id != project.pk
        or file.communication_id != communication.pk
    ):
        raise Http404
    blob = blob_registry().filter(pk=file.blob_id).first()
    if blob is None:
        raise Http404
    mime = blob.mime if validation.is_allowed_mime(blob.mime) else OCTET_STREAM
    return get_blob_store().presign_download(
        sha256=blob.sha256,
        expires_in=int(settings.ATTACHMENT_DOWNLOAD_URL_TTL_SECONDS),
        mime=mime,
        filename=download_name(communication, file, number),
    )
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_files.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): soportes en dos pasos con token firmado, registro al radicar y descarga

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 10: Radicar (consecutivo, partes, soportes y "Responde a")

**Files:**
- Create: `server/suno/correspondence/services.py`
- Modify: `server/suno/correspondence/tests/factories.py` (agregar `data` y `register`)
- Test: `server/suno/correspondence/tests/test_services.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

Al final de `server/suno/correspondence/tests/factories.py`:

```python
DUE = date(2026, 4, 8)  # 10 días hábiles desde TODAY


def data(world: CorrWorld, **overrides: Any) -> Any:
    """Una entrante de la interventoría (con Ana), tipo Oficio, recibida hoy, con respuesta."""
    from suno.correspondence.services import CommunicationData

    values: dict[str, Any] = {
        "direction": "IN",
        "type_id": world.oficio.pk,
        "subject": "Solicitud de información",
        "document_date": TODAY,
        "received_on": TODAY,
        "requires_response": True,
        "response_due_on": DUE,
        "sender_entity_id": world.supervisor.pk,
        "sender_contact_id": world.ana.pk,
    }
    values.update(overrides)
    return CommunicationData(**values)


def outbound(world: CorrWorld, **overrides: Any) -> Any:
    """Una saliente informativa a la interventoría."""
    values: dict[str, Any] = {
        "direction": "OUT",
        "type_id": world.informe.pk,
        "subject": "Respuesta",
        "requires_response": False,
        "response_due_on": None,
        "sender_entity_id": None,
        "sender_contact_id": None,
        "primary_recipient_id": world.supervisor.pk,
    }
    values.update(overrides)
    return data(world, **values)


def register(
    world: CorrWorld,
    payload: Any = None,
    *,
    user: AppUser | None = None,
    project: Project | None = None,
    token: str | None = None,
) -> Any:
    from suno.correspondence import files, services

    ctx = world.ctx(user)
    site = project or world.project
    return services.register_communication(
        ctx, site, payload or data(world), token or files.sign_upload(ctx, site)
    )
```

`server/suno/correspondence/tests/test_services.py`:

```python
"""Correspondencia C1, spec 1.3, 2.3 y 4: radicar."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.attachments.storage import get_blob_store
from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Blob,
    Communication,
    CommunicationFile,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    Project,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.catalog import set_project_term
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.services import filing_number, update_communication

from .factories import DUE, TODAY, corr_world, data, outbound, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class FilingNumberTests(unittest.TestCase):
    def test_format(self) -> None:
        self.assertEqual(filing_number("OB-1", "IN", 2026, 7), "OB-1-E-2026-0007")
        self.assertEqual(filing_number("OB-1", "OUT", 2026, 12345), "OB-1-S-2026-12345")


@skip_without_db
class RegisterTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def test_an_inbound_one(self) -> None:
        found = register(self.w)
        self.assertEqual(found.filing_number, "OB-1-E-2026-0001")
        self.assertEqual((found.year, found.sequence, found.response_due_on), (2026, 1, DUE))
        self.assertEqual(found.registered_by_id, self.w.admin.pk)
        self.assertEqual(
            Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "OB-1"
        )  # el prefijo quedó fijo
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.target, f"communication:{found.pk}")
        self.assertEqual(event.metadata["filing_number"], "OB-1-E-2026-0001")

    def test_the_sequence_is_per_direction_and_project(self) -> None:
        numbers = [
            register(self.w).filing_number,
            register(self.w).filing_number,
            register(self.w, outbound(self.w)).filing_number,
            register(self.w, project=self.w.other_project).filing_number,
        ]
        self.assertEqual(
            numbers,
            ["OB-1-E-2026-0001", "OB-1-E-2026-0002", "OB-1-S-2026-0001", "PRY-E-2026-0001"],
        )

    def test_a_new_year_restarts_the_sequence(self) -> None:
        register(self.w)
        with mock.patch("django.utils.timezone.localdate", return_value=date(2027, 1, 4)):
            found = register(self.w, data(self.w, received_on=date(2027, 1, 4),
                                          response_due_on=date(2027, 1, 20)))  # fmt: skip
        self.assertEqual(found.filing_number, "OB-1-E-2027-0001")

    def test_the_stored_prefix_survives_a_new_code(self) -> None:
        register(self.w)
        Project.objects.filter(pk=self.w.project.pk).update(code="ZZ")
        self.assertEqual(register(self.w).filing_number, "OB-1-E-2026-0002")

    def test_the_filing_number_never_changes_on_edit(self) -> None:
        found = register(self.w)
        update_communication(self.w.ctx(), self.w.project, found.pk,
                             data(self.w, subject="Otro asunto"))  # fmt: skip
        found.refresh_from_db()
        self.assertEqual((found.subject, found.filing_number), ("Otro asunto", "OB-1-E-2026-0001"))

    def test_validation(self) -> None:
        w = self.w
        CommunicationType.objects.filter(pk=w.informe.pk).update(is_active=False)
        cases = {
            "fecha futura": data(w, received_on=date(2026, 3, 21)),
            "entrante sin remitente": data(w, sender_entity_id=None, sender_contact_id=None),
            "saliente sin destinatario": outbound(w, primary_recipient_id=None),
            "contacto de otra entidad": data(w, sender_entity_id=w.supplier.pk),
            "tipo inactivo": data(w, type_id=w.informe.pk, requires_response=False,
                                  response_due_on=None),
            "sin fecha límite": data(w, response_due_on=None),
            "límite antes del recibo": data(w, response_due_on=date(2026, 3, 19)),
            "enlace http": data(w, source_url="http://mail.x/1"),
            "sin asunto": data(w, subject="  "),
        }  # fmt: skip
        for label, payload in cases.items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                register(w, payload)
        self.assertFalse(Communication.objects.exists())

    def test_a_double_submit_files_once(self) -> None:
        ctx = self.w.ctx()
        token = files.sign_upload(ctx, self.w.project)
        register(self.w, token=token)
        with self.assertRaises(CorrespondenceRejected) as caught:
            register(self.w, token=token)
        self.assertIn("ya se radicó", caught.exception.errors[0])
        self.assertEqual(Communication.objects.count(), 1)

    def test_a_rejected_registration_does_not_spend_the_token(self) -> None:
        token = files.sign_upload(self.w.ctx(), self.w.project)
        with self.assertRaises(CorrespondenceRejected):
            register(self.w, data(self.w, sender_entity_id=self.w.supplier.pk), token=token)
        self.assertEqual(register(self.w, token=token).sequence, 1)

    def test_recipients(self) -> None:
        w = self.w
        found = register(w, outbound(w, cc_entity_ids=(w.supplier.pk,), to_contact_ids=(w.ana.pk,)))
        links = set(
            CommunicationRecipientEntity.objects.filter(communication=found).values_list(
                "entity_id", "role", "is_primary"
            )
        )
        self.assertEqual(links, {(w.supervisor.pk, "to", True), (w.supplier.pk, "cc", False)})
        self.assertEqual(
            list(CommunicationRecipientContact.objects.filter(communication=found).values_list(
                "contact_id", "role")),
            [(w.ana.pk, "to")],
        )  # fmt: skip
        self.assertIsNone(found.sender_entity_id)

    def test_a_cc_contact_brings_its_entity(self) -> None:
        w = self.w
        found = register(w, data(w, cc_contact_ids=(w.ana.pk,)))
        self.assertEqual(
            list(CommunicationRecipientEntity.objects.filter(communication=found).values_list(
                "entity_id", "role", "is_primary")),
            [(w.supervisor.pk, "cc", False)],
        )  # fmt: skip

    def test_responds_to(self) -> None:
        w = self.w
        request = register(w)
        answer = register(w, outbound(w, responds_to=(request.filing_number.lower(),)))
        self.assertTrue(CommunicationResponse.objects.filter(request=request, response=answer).exists())
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditAction.COMMUNICATION_RESPONSE_LINKED, target=f"communication:{request.pk}"
            ).exists()
        )
        for label, payload in {
            "mismo sentido": data(w, responds_to=(request.filing_number,)),
            "no existe": outbound(w, responds_to=("OB-1-E-2026-0099",)),
            "no requiere respuesta": outbound(w, responds_to=(answer.filing_number,)),
        }.items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                register(w, payload)

    def test_changing_a_term_does_not_touch_stored_dates(self) -> None:
        found = register(self.w)
        set_project_term(self.w.ctx(), self.w.project, self.w.oficio.pk, requires_response=True,
                         days=2, kind="calendar")  # fmt: skip
        found.refresh_from_db()
        self.assertEqual(found.response_due_on, DUE)

    def test_only_who_can_create(self) -> None:
        with self.assertRaises(PermissionDenied):
            register(self.w, user=self.w.viewer)
        self.assertEqual(register(self.w, user=self.w.contributor).sequence, 1)


@skip_without_db
class RegisterWithFilesTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()

    def staged_token(self) -> tuple[str, files.Staged]:
        staged = files.stage_original(SimpleUploadedFile("c.eml", sample_eml()), "c.eml")
        ctx = self.w.ctx()
        message_id = staged.parsed.message_id if staged.parsed else ""
        return files.sign_upload(ctx, self.w.project, staged.files, message_id=message_id), staged

    def test_files_and_message_id(self) -> None:
        token, staged = self.staged_token()
        found = register(self.w, token=token)
        self.assertEqual(found.message_id, "<abc123@interventoria.com>")
        rows = list(
            CommunicationFile.objects.filter(communication=found).values_list("role", "file_name")
        )
        self.assertEqual(rows, [("original", "c.eml"), ("attachment", "oficio.pdf")])
        self.assertEqual(Blob.objects.filter(pk__in=[f.sha256 for f in staged.files]).count(), 2)

    def test_an_expired_upload_files_nothing(self) -> None:
        token, staged = self.staged_token()
        get_blob_store().delete(staged.files[0].sha256)
        with self.assertRaises(CorrespondenceRejected):
            register(self.w, token=token)
        self.assertFalse(Communication.objects.exists())
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_services.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.correspondence.services'`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/services.py` (esta tarea crea el módulo con radicar y editar; la Task 12 agrega ligar, desligar, cerrar, anular y el original tardío):

```python
"""Comunicaciones de una obra (correspondencia C1, spec 1.3, 2 y 4).

- Todo se escribe en `transaction.atomic`, con `scoped_qs` y la auditoría en la misma
  transacción. Orden de bloqueos (⚑D24): proyecto → `nonce` → contador → comunicaciones (por
  `pk`). Los `head` del almacén van **antes** de la transacción.
- El radicado se calcula al crear y no cambia nunca; el consecutivo es por obra, sentido y año
  de la radicación (⚑D6), sin huecos ni repetidos (el contador se toma bajo el bloqueo).
- Nunca se editan el radicado, el sentido ni el proyecto.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import URLValidator
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationFile,
    CommunicationFormToken,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceCounter,
    CorrespondenceEntity,
    Project,
)
from suno.core.policies import can_create_correspondence, can_update_correspondence
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project

from .catalog import default_prefix
from .common import CorrespondenceRejected
from .files import StagedFile, load_upload, register_staged, verify_staged
from .states import INBOUND, OUTBOUND, derive_state

__all__ = [
    "CommunicationData",
    "current_state",
    "data_errors",
    "filing_number",
    "first_response_on",
    "link_errors",
    "register_communication",
    "update_communication",
]

MAX_SUBJECT = 300
MAX_SUMMARY = 5000
MAX_REFERENCE = 80
MAX_URL = 2000
MAX_RESPONDS_TO = 20
ALREADY_FILED = "Esta comunicación ya se radicó: el formulario se envió dos veces."
_https = URLValidator(schemes=["https"])


@dataclass(frozen=True)
class CommunicationData:
    direction: str
    type_id: UUID
    subject: str
    document_date: date
    received_on: date
    requires_response: bool
    response_due_on: date | None
    summary: str = ""
    sender_entity_id: UUID | None = None
    sender_contact_id: UUID | None = None
    #: Destinatario principal de una saliente (⚑D7). Se ignora en una entrante.
    primary_recipient_id: UUID | None = None
    to_entity_ids: tuple[UUID, ...] = ()
    cc_entity_ids: tuple[UUID, ...] = ()
    to_contact_ids: tuple[UUID, ...] = ()
    cc_contact_ids: tuple[UUID, ...] = ()
    external_reference: str = ""
    source_url: str = ""
    #: Radicados de la obra a los que responde (solo al radicar, ⚑D13).
    responds_to: tuple[str, ...] = ()


@dataclass
class _Parties:
    entities: dict[UUID, CorrespondenceEntity] = field(default_factory=dict)
    contacts: dict[UUID, CorrespondenceContact] = field(default_factory=dict)


def filing_number(prefix: str, direction: str, year: int, sequence: int) -> str:
    """`PREFIJO-E|S-AAAA-NNNN`; con más de 9999 crece a 5 dígitos (spec 1.3)."""
    return f"{prefix}-{'E' if direction == INBOUND else 'S'}-{year}-{sequence:04d}"


def data_errors(data: CommunicationData, today: date) -> list[str]:
    """Lo que se revisa sin la BD."""
    errors: list[str] = []
    if data.direction not in (INBOUND, OUTBOUND):
        errors.append("Elige si la comunicación es entrante o saliente.")
    subject = data.subject.strip()
    if not subject:
        errors.append("Escribe el asunto.")
    elif len(subject) > MAX_SUBJECT:
        errors.append(f"El asunto pasa de {MAX_SUBJECT} caracteres.")
    if len(data.summary) > MAX_SUMMARY:
        errors.append(f"El resumen pasa de {MAX_SUMMARY} caracteres.")
    if data.received_on > today:
        errors.append("La fecha de recibo o envío no puede ser futura.")
    if data.direction == INBOUND and data.sender_entity_id is None:
        errors.append("Elige la entidad remitente.")
    if data.direction == OUTBOUND and data.primary_recipient_id is None:
        errors.append("Elige el destinatario principal.")
    if data.requires_response and data.response_due_on is None:
        errors.append("Escribe la fecha límite de respuesta.")
    if data.response_due_on is not None and data.response_due_on < data.received_on:
        errors.append("La fecha límite no puede ser anterior a la de recibo o envío.")
    if len(data.external_reference.strip()) > MAX_REFERENCE:
        errors.append(f"La referencia externa pasa de {MAX_REFERENCE} caracteres.")
    url = data.source_url.strip()
    if url:
        try:
            _https(url)
        except ValidationError:
            errors.append("El enlace al webmail debe ser una dirección https.")
        if len(url) > MAX_URL:
            errors.append(f"El enlace pasa de {MAX_URL} caracteres.")
    if len(data.responds_to) > MAX_RESPONDS_TO:
        errors.append(f"Una comunicación responde a {MAX_RESPONDS_TO} como mucho.")
    return errors


def link_errors(request: Communication, response: Communication) -> list[str]:
    """Spec 1.3: misma obra, sentidos opuestos, la solicitud requiere respuesta, ninguna
    anulada y no a sí misma."""
    if request.pk == response.pk:
        return ["Una comunicación no se responde a sí misma."]
    if request.project_id != response.project_id:
        return ["La respuesta debe ser de la misma obra."]
    if request.direction == response.direction:
        return [
            "Una respuesta va en el sentido contrario: una saliente responde a una entrante y al "
            "revés."
        ]
    if not request.requires_response:
        return [f"{request.filing_number} no requiere respuesta."]
    if request.voided_at is not None or response.voided_at is not None:
        return ["Una comunicación anulada no responde ni se responde."]
    return []


def first_response_on(ctx: RequestContext, communication: Communication) -> date | None:
    """`received_on` de la primera respuesta no anulada."""
    found: date | None = (
        scoped_qs(ctx, CommunicationResponse)
        .filter(request=communication, response__voided_at__isnull=True)
        .order_by("response__received_on")
        .values_list("response__received_on", flat=True)
        .first()
    )
    return found


def current_state(ctx: RequestContext, communication: Communication, today: date) -> str:
    return derive_state(
        voided=communication.voided_at is not None,
        requires_response=communication.requires_response,
        due=communication.response_due_on,
        first_response_on=first_response_on(ctx, communication),
        closed=communication.closed_without_response_at is not None,
        today=today,
    )


def _metadata(communication: Communication) -> dict[str, Any]:
    due = communication.response_due_on
    return {
        "project": str(communication.project_id),
        "filing_number": communication.filing_number,
        "direction": communication.direction,
        "type": str(communication.type_id),
        "requires_response": communication.requires_response,
        "due": due.isoformat() if due else None,
    }


def _linked_ids(ctx: RequestContext, keep: Communication | None) -> tuple[set[UUID], set[UUID]]:
    """Entidades y contactos que la comunicación ya usa: se aceptan aunque estén inactivos."""
    if keep is None:
        return set(), set()
    entities = set(
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=keep)
        .values_list("entity_id", flat=True)
    )
    contacts = set(
        scoped_qs(ctx, CommunicationRecipientContact)
        .filter(communication=keep)
        .values_list("contact_id", flat=True)
    )
    if keep.sender_entity_id:
        entities.add(keep.sender_entity_id)
    if keep.sender_contact_id:
        contacts.add(keep.sender_contact_id)
    return entities, contacts


def _checked(
    ctx: RequestContext, data: CommunicationData, keep: Communication | None
) -> tuple[CommunicationType, _Parties]:
    """Tipo, entidades y contactos de la organización y activos (o ya usados por `keep`)."""
    errors: list[str] = []
    kind = scoped_qs(ctx, CommunicationType).filter(pk=data.type_id).first()
    if kind is None or (not kind.is_active and (keep is None or keep.type_id != kind.pk)):
        errors.append("Elige un tipo de comunicación activo.")
    entity_ids = {
        pk
        for pk in (data.sender_entity_id, data.primary_recipient_id, *data.to_entity_ids,
                   *data.cc_entity_ids)
        if pk is not None
    }  # fmt: skip
    contact_ids = {
        pk
        for pk in (data.sender_contact_id, *data.to_contact_ids, *data.cc_contact_ids)
        if pk is not None
    }
    linked_entities, linked_contacts = _linked_ids(ctx, keep)
    parties = _Parties(
        entities={e.pk: e for e in scoped_qs(ctx, CorrespondenceEntity).filter(pk__in=entity_ids)},
        contacts={
            c.pk: c for c in scoped_qs(ctx, CorrespondenceContact).filter(pk__in=contact_ids)
        },
    )
    if any(
        pk not in parties.entities
        or (not parties.entities[pk].is_active and pk not in linked_entities)
        for pk in entity_ids
    ):
        errors.append("Elige entidades activas del directorio.")
    if any(
        pk not in parties.contacts
        or (not parties.contacts[pk].is_active and pk not in linked_contacts)
        for pk in contact_ids
    ):
        errors.append("Elige contactos activos del directorio.")
    sender = parties.contacts.get(data.sender_contact_id) if data.sender_contact_id else None
    if sender is not None and sender.entity_id != data.sender_entity_id:
        errors.append("El contacto remitente debe ser de la entidad remitente.")
    if errors:
        raise CorrespondenceRejected(errors)
    if kind is None:  # ya rechazado arriba; aquí solo para el tipo
        raise CorrespondenceRejected(["Elige un tipo de comunicación activo."])
    return kind, parties


def _write_recipients(
    ctx: RequestContext, communication: Communication, data: CommunicationData, parties: _Parties
) -> None:
    """Reemplaza las partes destinatarias (⚑D7): un contacto agrega su entidad; `to` gana."""
    scoped_qs(ctx, CommunicationRecipientEntity).filter(communication=communication).delete()
    scoped_qs(ctx, CommunicationRecipientContact).filter(communication=communication).delete()
    primary = data.primary_recipient_id if data.direction == OUTBOUND else None
    entity_roles: dict[UUID, str] = {}
    contact_roles: dict[UUID, str] = {}
    if primary is not None:
        entity_roles[primary] = "to"
    for pk in data.to_contact_ids:
        contact_roles[pk] = "to"
        entity_roles[parties.contacts[pk].entity_id] = "to"
    for pk in data.cc_contact_ids:
        contact_roles.setdefault(pk, "cc")
        entity_roles.setdefault(parties.contacts[pk].entity_id, "cc")
    for pk in data.to_entity_ids:
        entity_roles[pk] = "to"
    for pk in data.cc_entity_ids:
        entity_roles.setdefault(pk, "cc")
    scoped_qs(ctx, CommunicationRecipientEntity).bulk_create(
        [
            CommunicationRecipientEntity(
                org_id=ctx.org_id,
                communication=communication,
                entity_id=pk,
                role=role,
                is_primary=pk == primary,
            )
            for pk, role in entity_roles.items()
        ]
    )
    scoped_qs(ctx, CommunicationRecipientContact).bulk_create(
        [
            CommunicationRecipientContact(
                org_id=ctx.org_id, communication=communication, contact_id=pk, role=role
            )
            for pk, role in contact_roles.items()
        ]
    )


def _write_files(
    ctx: RequestContext, communication: Communication, staged: Sequence[StagedFile]
) -> None:
    if not staged:
        return
    blobs = register_staged(staged)
    scoped_qs(ctx, CommunicationFile).bulk_create(
        [
            CommunicationFile(
                org_id=ctx.org_id,
                communication=communication,
                blob=blobs[item.sha256],
                role=item.role,
                file_name=item.name,
                content_type=item.content_type,
                size=item.size,
                created_by_id=ctx.user_id,
            )
            for item in staged
        ]
    )


def _fixed_prefix(ctx: RequestContext, project: Project) -> str:
    """Con el proyecto bloqueado: el prefijo guardado o, la primera vez, el derivado (⚑D5)."""
    rows = scoped_qs(ctx, Project).filter(pk=project.pk)
    stored, code = rows.values_list("correspondence_prefix", "code").get()
    if stored:
        return str(stored)
    value = default_prefix(str(code))
    rows.update(correspondence_prefix=value)
    return value


def _spend(ctx: RequestContext, nonce: str) -> None:
    try:
        with transaction.atomic():
            scoped_qs(ctx, CommunicationFormToken).create(
                org_id=ctx.org_id, nonce=nonce, used_by_id=ctx.user_id
            )
    except IntegrityError as exc:
        raise CorrespondenceRejected([ALREADY_FILED]) from exc


def _next_sequence(ctx: RequestContext, project: Project, direction: str, year: int) -> int:
    counter, _ = (
        scoped_qs(ctx, CorrespondenceCounter)
        .select_for_update()
        .get_or_create(
            org_id=ctx.org_id,
            project=project,
            direction=direction,
            year=year,
            defaults={"last_number": 0},
        )
    )
    counter.last_number += 1
    counter.save(update_fields=["last_number"])
    return counter.last_number


def _locked_by_number(
    ctx: RequestContext, project: Project, numbers: Iterable[str]
) -> list[Communication]:
    wanted = sorted({number.strip().upper() for number in numbers if number.strip()})
    if not wanted:
        return []
    found = list(
        scoped_qs(ctx, Communication)
        .select_for_update()
        .filter(project=project, filing_number__in=wanted)
        .order_by("pk")
    )
    missing = sorted(set(wanted) - {c.filing_number for c in found})
    if missing:
        raise CorrespondenceRejected(
            [f"No hay en la obra una comunicación con radicado {', '.join(missing)}."]
        )
    return found


def _link(ctx: RequestContext, request: Communication, response: Communication) -> None:
    errors = link_errors(request, response)
    if errors:
        raise CorrespondenceRejected(errors)
    links = scoped_qs(ctx, CommunicationResponse)
    if links.filter(request=request, response=response).exists():
        raise CorrespondenceRejected(["Ese vínculo ya existe."])
    links.create(org_id=ctx.org_id, request=request, response=response, created_by_id=ctx.user_id)
    audit.record(
        ctx,
        action=AuditAction.COMMUNICATION_RESPONSE_LINKED,
        target=f"communication:{request.pk}",
        metadata={
            "communication": str(response.pk),
            "request": request.filing_number,
            "response": response.filing_number,
        },
    )


def register_communication(
    ctx: RequestContext, project: Project, data: CommunicationData, token: str
) -> Communication:
    """Radica: asigna el consecutivo, guarda partes y soportes y liga "Responde a"."""
    if not can_create_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    errors = data_errors(data, today)
    if errors:
        raise CorrespondenceRejected(errors)
    upload = load_upload(ctx, project, token)
    verify_staged(upload.files)
    with transaction.atomic():
        lock_project(ctx, project)
        _spend(ctx, upload.nonce)
        kind, parties = _checked(ctx, data, None)
        prefix = _fixed_prefix(ctx, project)
        year = today.year
        sequence = _next_sequence(ctx, project, data.direction, year)
        requests = _locked_by_number(ctx, project, data.responds_to)
        inbound = data.direction == INBOUND
        communication = scoped_qs(ctx, Communication).create(
            org_id=ctx.org_id,
            project=project,
            direction=data.direction,
            year=year,
            sequence=sequence,
            filing_number=filing_number(prefix, data.direction, year, sequence),
            type=kind,
            subject=data.subject.strip(),
            summary=data.summary.strip(),
            document_date=data.document_date,
            received_on=data.received_on,
            sender_entity_id=data.sender_entity_id if inbound else None,
            sender_contact_id=data.sender_contact_id if inbound else None,
            external_reference=data.external_reference.strip(),
            message_id=upload.message_id,
            source_url=data.source_url.strip(),
            requires_response=data.requires_response,
            response_due_on=data.response_due_on if data.requires_response else None,
            registered_by_id=ctx.user_id,
        )
        _write_recipients(ctx, communication, data, parties)
        _write_files(ctx, communication, upload.files)
        for request in requests:
            _link(ctx, request, communication)
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_REGISTERED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "files": len(upload.files)},
        )
    return communication


def locked_communication(
    ctx: RequestContext, project: Project, communication_id: UUID
) -> Communication:
    found = (
        scoped_qs(ctx, Communication)
        .select_for_update()
        .filter(pk=communication_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


EDITABLE = (
    "type_id", "subject", "summary", "document_date", "received_on", "sender_entity_id",
    "sender_contact_id", "external_reference", "source_url", "requires_response",
    "response_due_on",
)  # fmt: skip


def update_communication(
    ctx: RequestContext, project: Project, communication_id: UUID, data: CommunicationData
) -> Communication:
    """Spec 4: asunto, resumen, tipo, fechas, partes, referencia, enlace y respuesta requerida
    con su fecha límite. El radicado, el sentido y el proyecto no se tocan; una anulada no se
    edita (⚑D14)."""
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    errors = data_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if communication.voided_at is not None:
            raise CorrespondenceRejected(["Una comunicación anulada no se edita."])
        if data.direction != communication.direction:
            raise CorrespondenceRejected(["El sentido de una comunicación no se cambia."])
        _kind, parties = _checked(ctx, data, communication)
        inbound = communication.direction == INBOUND
        values: dict[str, Any] = {
            "type_id": data.type_id,
            "subject": data.subject.strip(),
            "summary": data.summary.strip(),
            "document_date": data.document_date,
            "received_on": data.received_on,
            "sender_entity_id": data.sender_entity_id if inbound else None,
            "sender_contact_id": data.sender_contact_id if inbound else None,
            "external_reference": data.external_reference.strip(),
            "source_url": data.source_url.strip(),
            "requires_response": data.requires_response,
            "response_due_on": data.response_due_on if data.requires_response else None,
        }
        changed = [name for name in EDITABLE if getattr(communication, name) != values[name]]
        for name, value in values.items():
            setattr(communication, name, value)
        communication.updated_by_id = ctx.user_id
        communication.save()
        _write_recipients(ctx, communication, data, parties)
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_UPDATED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "changed": changed},
        )
    return communication
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_services.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): radicar con consecutivo por obra, sentido y año, partes y soportes

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Concurrencia del radicado

**Files:**
- Test: `server/suno/correspondence/tests/test_concurrency.py`

- [ ] **Step 1: Escribir la prueba**

`server/suno/correspondence/tests/test_concurrency.py`:

```python
"""Spec 7 "Radicado": dos registros simultáneos no repiten consecutivo.

Requiere `TransactionTestCase`: con la transacción envolvente de `TestCase` los hilos no verían
los datos ni habría concurrencia real (como `closing/tests/test_concurrency.py`)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase

from suno.core.models import Communication, CorrespondenceCounter
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class FilingRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def race(self, *actions: Callable[[], object]) -> list[str]:
        barrier = threading.Barrier(len(actions))

        def run(action: Callable[[], object]) -> str:
            try:
                barrier.wait(timeout=10)
                action()
                return "ok"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return [f.result() for f in [pool.submit(run, a) for a in actions]]

    def test_four_at_once_take_four_numbers(self) -> None:
        def file() -> object:
            return register(self.w)

        self.assertEqual(self.race(file, file, file, file), ["ok"] * 4)
        numbers = sorted(Communication.objects.values_list("filing_number", flat=True))
        self.assertEqual(numbers, [f"OB-1-E-2026-000{n}" for n in range(1, 5)])
        self.assertEqual(CorrespondenceCounter.objects.get().last_number, 4)
```

- [ ] **Step 2: Correr**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_concurrency.py`
Expected: PASS. Para comprobar que la prueba sirve, quitar temporalmente `lock_project(ctx, project)` de `register_communication`: debe fallar con `IntegrityError` (`corr_counter_uq`) en el primer radicado del año o con números repetidos; volver a ponerlo.

- [ ] **Step 3: Commit**

```bash
git add server/suno/correspondence/tests/test_concurrency.py
git commit -m "test(correspondencia): radicados simultáneos no repiten consecutivo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Ligar, desligar, cerrar sin respuesta, anular y original tardío

**Files:**
- Modify: `server/suno/correspondence/services.py`
- Test: `server/suno/correspondence/tests/test_actions.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_actions.py`:

```python
"""Correspondencia C1, spec 1.3, 1.4 y 4: respuestas, estados, cierre, anulación y original."""

from __future__ import annotations

import tempfile
import unittest
from datetime import date
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Communication, CommunicationFile, CommunicationResponse
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files, services, states
from suno.correspondence.common import CorrespondenceRejected

from .factories import PDF, TODAY, corr_world, data, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class ActionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.ctx = self.w.ctx()
        self.request = register(self.w)  # vence el 08/04/2026

    def state(self, today: date = TODAY) -> str:
        self.request.refresh_from_db()
        return services.current_state(self.ctx, self.request, today)

    def answer(self, received_on: date = TODAY) -> Communication:
        found: Communication = register(self.w, outbound(self.w, received_on=received_on))
        return found

    def link(self, response: Communication) -> CommunicationResponse:
        return services.link_response(
            self.ctx, self.w.project, self.request.pk, response.filing_number
        )

    def test_pending_then_overdue(self) -> None:
        self.assertEqual(self.state(), states.PENDING)
        self.assertEqual(self.state(date(2026, 4, 9)), states.OVERDUE)

    def test_answered_on_time_and_late(self) -> None:
        self.link(self.answer())
        self.assertEqual(self.state(date(2026, 5, 1)), states.ANSWERED_ON_TIME)
        late = Communication.objects.get(direction="OUT")
        Communication.objects.filter(pk=late.pk).update(received_on=date(2026, 4, 9))
        self.assertEqual(self.state(date(2026, 5, 1)), states.ANSWERED_LATE)

    def test_voiding_the_answer_reopens_the_request(self) -> None:
        response = self.answer()
        self.link(response)
        services.void_communication(self.ctx, self.w.project, response.pk, "Se radicó dos veces.")
        self.assertEqual(self.state(), states.PENDING)
        self.assertEqual(self.state(date(2026, 4, 9)), states.OVERDUE)

    def test_close_then_an_answer(self) -> None:
        services.close_without_response(
            self.ctx, self.w.project, self.request.pk, "La interventoría retiró la solicitud."
        )
        self.assertEqual(self.state(date(2026, 4, 9)), states.CLOSED)
        self.link(self.answer())
        self.assertEqual(self.state(), states.ANSWERED_ON_TIME)
        self.request.refresh_from_db()
        self.assertIsNotNone(self.request.closed_without_response_at)  # queda en el historial

    def test_close_rules(self) -> None:
        for reason in ("corto", ""):
            with self.subTest(reason=reason), self.assertRaises(CorrespondenceRejected):
                services.close_without_response(self.ctx, self.w.project, self.request.pk, reason)
        with self.assertRaises(PermissionDenied):
            services.close_without_response(
                self.w.ctx(self.w.contributor), self.w.project, self.request.pk, "x" * 12
            )
        self.link(self.answer())
        with self.assertRaises(CorrespondenceRejected):
            services.close_without_response(self.ctx, self.w.project, self.request.pk, "x" * 12)
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_RESPONSE_LINKED).exists()
        )

    def test_link_rejections(self) -> None:
        w = self.w
        same = register(w)
        informative = self.answer()
        voided = self.answer()
        services.void_communication(self.ctx, w.project, voided.pk, "Error de digitación.")
        elsewhere = register(w, outbound(w), project=w.other_project)
        cases = {
            "a sí misma": (self.request.pk, self.request.filing_number),
            "mismo sentido": (self.request.pk, same.filing_number),
            "no requiere respuesta": (informative.pk, self.request.filing_number),
            "anulada": (self.request.pk, voided.filing_number),
            "otra obra": (self.request.pk, elsewhere.filing_number),
        }
        for label, (request_id, number) in cases.items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                services.link_response(self.ctx, w.project, request_id, number)
        self.link(informative)
        with self.assertRaises(CorrespondenceRejected):
            self.link(informative)  # repetido

    def test_the_contributor_links_but_does_not_unlink(self) -> None:
        response = self.answer()
        link = services.link_response(
            self.w.ctx(self.w.contributor), self.w.project, self.request.pk, response.filing_number
        )
        with self.assertRaises(PermissionDenied):
            services.unlink_response(self.w.ctx(self.w.contributor), self.w.project, link.pk)
        services.unlink_response(self.ctx, self.w.project, link.pk)
        self.assertFalse(CommunicationResponse.objects.exists())
        self.assertEqual(self.state(), states.PENDING)
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_RESPONSE_UNLINKED)
        self.assertEqual(event.metadata["communication"], str(response.pk))

    def test_void_rules(self) -> None:
        with self.assertRaises(PermissionDenied):
            services.void_communication(
                self.w.ctx(self.w.contributor), self.w.project, self.request.pk, "x" * 12
            )
        services.void_communication(self.ctx, self.w.project, self.request.pk, "Radicada por error.")
        self.assertEqual(self.state(), states.VOID)
        for action in (
            lambda: services.void_communication(
                self.ctx, self.w.project, self.request.pk, "x" * 12
            ),
            lambda: services.update_communication(self.ctx, self.w.project, self.request.pk,
                                                  data(self.w)),
            lambda: services.close_without_response(self.ctx, self.w.project, self.request.pk,
                                                    "x" * 12),
        ):  # fmt: skip
            with self.assertRaises(CorrespondenceRejected):
                action()
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditAction.COMMUNICATION_VOIDED, metadata__reason="Radicada por error."
            ).exists()
        )

    def test_edit(self) -> None:
        services.update_communication(
            self.w.ctx(self.w.contributor), self.w.project, self.request.pk,
            data(self.w, subject="Nuevo asunto", response_due_on=date(2026, 4, 10)),
        )  # fmt: skip
        self.request.refresh_from_db()
        self.assertEqual(self.request.response_due_on, date(2026, 4, 10))
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_UPDATED)
        self.assertEqual(event.metadata["changed"], ["subject", "response_due_on"])
        with self.assertRaises(CorrespondenceRejected):
            services.update_communication(self.ctx, self.w.project, self.request.pk, outbound(self.w))
        with self.assertRaises(PermissionDenied):
            services.update_communication(
                self.w.ctx(self.w.viewer), self.w.project, self.request.pk, data(self.w)
            )


@skip_without_db
class OriginalTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()

    def test_only_while_it_has_none(self) -> None:
        found = register(self.w, outbound(self.w))  # una saliente radicada antes de enviarse
        staged = files.stage_original(SimpleUploadedFile("oficio.pdf", PDF), "oficio.pdf")
        services.attach_original(self.w.ctx(self.w.contributor), self.w.project, found.pk, staged.files)
        self.assertEqual(CommunicationFile.objects.get(communication=found).role, "original")
        with self.assertRaises(CorrespondenceRejected):
            services.attach_original(self.w.ctx(), self.w.project, found.pk, staged.files)
        self.assertTrue(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_ORIGINAL_ADDED).exists()
        )
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_actions.py`
Expected: FAIL (`AttributeError: module 'suno.correspondence.services' has no attribute 'link_response'`).

- [ ] **Step 3: Implementar**

En `server/suno/correspondence/services.py`: agregar a los imports de `suno.core.policies` `can_close_correspondence`, `can_link_correspondence` y `can_void_correspondence`; `from .common import CorrespondenceRejected, clean_reason`; `from .states import INBOUND, OPEN_STATES, OUTBOUND, derive_state`; a `__all__` `"attach_original"`, `"close_without_response"`, `"link_response"`, `"locked_communication"`, `"unlink_response"`, `"void_communication"`; y al final:

```python
def _locked_pair(
    ctx: RequestContext, first: UUID, second: UUID
) -> dict[UUID, Communication]:
    """Bloquea dos comunicaciones en orden de `pk` (⚑D24)."""
    rows = (
        scoped_qs(ctx, Communication)
        .select_for_update()
        .filter(pk__in=sorted({first, second}))
        .order_by("pk")
    )
    return {row.pk: row for row in rows}


def link_response(
    ctx: RequestContext, project: Project, request_id: UUID, response_number: str
) -> CommunicationResponse:
    """Liga como respuesta de `request_id` la comunicación de la obra con ese radicado."""
    if not can_link_correspondence(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        request = scoped_qs(ctx, Communication).filter(pk=request_id, project=project).first()
        if request is None:
            raise Http404
        number = response_number.strip().upper()
        response = scoped_qs(ctx, Communication).filter(project=project, filing_number=number).first()
        if response is None:
            raise CorrespondenceRejected([f"No hay en la obra una comunicación con radicado {number}."])
        locked = _locked_pair(ctx, request.pk, response.pk)
        _link(ctx, locked[request.pk], locked[response.pk])
        link = scoped_qs(ctx, CommunicationResponse).get(request=request, response=response)
    return link


def unlink_response(ctx: RequestContext, project: Project, link_id: UUID) -> None:
    """Quita un vínculo equivocado (⚑D13): solo el Gestor, con auditoría."""
    if not can_void_correspondence(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        link = (
            scoped_qs(ctx, CommunicationResponse)
            .select_related("request", "response")
            .filter(pk=link_id, request__project=project)
            .first()
        )
        if link is None:
            raise Http404
        _locked_pair(ctx, link.request_id, link.response_id)
        scoped_qs(ctx, CommunicationResponse).filter(pk=link.pk).delete()
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_RESPONSE_UNLINKED,
            target=f"communication:{link.request_id}",
            metadata={
                "communication": str(link.response_id),
                "request": link.request.filing_number,
                "response": link.response.filing_number,
            },
        )


def close_without_response(
    ctx: RequestContext, project: Project, communication_id: UUID, reason: str
) -> Communication:
    """Cierre manual con motivo (spec 1.3): solo una pendiente o vencida (⚑D14)."""
    if not can_close_correspondence(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "del cierre")
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if current_state(ctx, communication, timezone.localdate()) not in OPEN_STATES:
            raise CorrespondenceRejected(["Solo se cierra una comunicación pendiente o vencida."])
        communication.closed_without_response_at = timezone.now()
        communication.closed_without_response_by_id = ctx.user_id
        communication.closed_without_response_reason = text
        communication.save(
            update_fields=[
                "closed_without_response_at",
                "closed_without_response_by",
                "closed_without_response_reason",
            ]
        )
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_CLOSED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "reason": text},
        )
    return communication


def void_communication(
    ctx: RequestContext, project: Project, communication_id: UUID, reason: str
) -> Communication:
    """Anula: el radicado queda ocupado; no cuenta en el tablero ni responde (spec 1.3)."""
    if not can_void_correspondence(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la anulación")
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if communication.voided_at is not None:
            raise CorrespondenceRejected(["La comunicación ya está anulada."])
        communication.voided_at = timezone.now()
        communication.voided_by_id = ctx.user_id
        communication.void_reason = text
        communication.save(update_fields=["voided_at", "voided_by", "void_reason"])
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_VOIDED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "reason": text},
        )
    return communication


def attach_original(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    staged: Sequence[StagedFile],
) -> Communication:
    """Sube el original que falta (spec 1.3, ⚑D22). `staged` ya está en el almacén (lo subió
    `files.stage_original` en esta misma petición); los datos de la comunicación no cambian."""
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        if communication.voided_at is not None:
            raise CorrespondenceRejected(["Una comunicación anulada no recibe soportes."])
        has_original = (
            scoped_qs(ctx, CommunicationFile)
            .filter(communication=communication, role="original")
            .exists()
        )
        if has_original:
            raise CorrespondenceRejected(
                ["La comunicación ya tiene original: un soporte no se reemplaza."]
            )
        _write_files(ctx, communication, staged)
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_ORIGINAL_ADDED,
            target=f"communication:{communication.pk}",
            metadata={**_metadata(communication), "files": len(staged)},
        )
    return communication
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_actions.py suno/correspondence/tests/test_services.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): ligar y desligar respuestas, cerrar sin respuesta, anular y original tardío

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 13: Consultas: estado en SQL, registro, tablero, promedios, entidad e historial

**Files:**
- Create: `server/suno/correspondence/access.py`, `server/suno/correspondence/queries.py`
- Test: `server/suno/correspondence/tests/test_queries.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_queries.py`:

```python
"""Correspondencia C1, spec 1.4, 5 y 6: estado en SQL igual al puro, filtros, tablero,
promedios, resumen por entidad e historial."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from django.http import Http404
from django.test import TestCase

from suno.core.access import AccessScope, SectionRole
from suno.core.models import Communication, CorrespondenceEntity
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import services, states
from suno.correspondence.access import get_correspondence_project, readable_projects
from suno.correspondence.queries import (
    RegisterFilters,
    dashboard,
    entity_summary,
    history,
    register_rows,
)

from .factories import TODAY, corr_world, data, grant_correspondence, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class QueryTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        w, ctx = self.w, self.w.ctx()
        # Una por estado. Hoy es 20/03/2026.
        self.pending = register(w, data(w, subject="Pendiente"))  # vence 08/04
        self.overdue = register(w, data(w, subject="Vencida", received_on=date(2026, 3, 2),
                                        response_due_on=date(2026, 3, 16)))  # fmt: skip
        self.on_time = register(w, data(w, subject="A tiempo", received_on=date(2026, 3, 2),
                                        response_due_on=date(2026, 3, 16)))  # fmt: skip
        answer = register(w, outbound(w, subject="Respuesta", received_on=date(2026, 3, 10),
                                      responds_to=(self.on_time.filing_number,)))  # fmt: skip
        self.late = register(w, data(w, subject="Tarde", received_on=date(2026, 3, 2),
                                     response_due_on=date(2026, 3, 5)))  # fmt: skip
        services.link_response(ctx, w.project, self.late.pk, answer.filing_number)
        self.closed = register(w, data(w, subject="Cerrada"))
        services.close_without_response(ctx, w.project, self.closed.pk, "Ya no aplica la solicitud.")
        self.voided = register(w, data(w, subject="Anulada"))
        services.void_communication(ctx, w.project, self.voided.pk, "Radicada dos veces.")
        self.owed = register(w, outbound(w, subject="Nos deben", type_id=w.oficio.pk,
                                         requires_response=True,
                                         response_due_on=date(2026, 3, 25)))  # fmt: skip
        self.answer = answer

    def rows(self, **filters: object) -> list[str]:
        found = register_rows(self.w.ctx(), self.w.project, RegisterFilters(**filters), TODAY)  # type: ignore[arg-type]
        return [row.subject for row in found]

    def test_the_sql_state_matches_the_pure_one(self) -> None:
        ctx = self.w.ctx()
        for row in register_rows(ctx, self.w.project, RegisterFilters(), TODAY):
            with self.subTest(row.subject):
                expected = services.current_state(ctx, Communication.objects.get(pk=row.pk), TODAY)
                self.assertEqual(row.state, expected)
        found = {r.subject: r.state for r in register_rows(ctx, self.w.project, RegisterFilters(), TODAY)}
        self.assertEqual(found["Pendiente"], states.PENDING)
        self.assertEqual(found["Vencida"], states.OVERDUE)
        self.assertEqual(found["A tiempo"], states.ANSWERED_ON_TIME)
        self.assertEqual(found["Tarde"], states.ANSWERED_LATE)
        self.assertEqual(found["Cerrada"], states.CLOSED)
        self.assertEqual(found["Anulada"], states.VOID)
        self.assertEqual(found["Respuesta"], states.NO_RESPONSE_NEEDED)

    def test_filters(self) -> None:
        self.assertEqual(self.rows(state=states.OVERDUE), ["Vencida"])
        self.assertEqual(set(self.rows(direction="OUT")), {"Respuesta", "Nos deben"})
        self.assertEqual(set(self.rows(type_id=self.w.informe.pk)), {"Respuesta"})
        self.assertEqual(self.rows(text="tarde"), ["Tarde"])
        self.assertEqual(self.rows(text=self.closed.filing_number.lower()), ["Cerrada"])
        self.assertEqual(set(self.rows(date_from=date(2026, 3, 2), date_to=date(2026, 3, 9))),
                         {"Vencida", "A tiempo", "Tarde"})  # fmt: skip
        self.assertEqual(self.rows(entity_id=self.w.supplier.pk), [])
        self.assertEqual(len(self.rows(entity_id=self.w.supervisor.pk)), 8)  # remitente o destinataria

    def test_filters_from_the_query_ignore_unknown_values(self) -> None:
        filters = RegisterFilters.from_query(
            {"sentido": "X", "estado": "raro", "tipo": "no-uuid", "desde": "ayer", "texto": " ab "}
        )
        self.assertEqual(filters, RegisterFilters(text="ab"))
        self.assertEqual(filters.query, "texto=ab")

    def test_dashboard(self) -> None:
        board = dashboard(self.w.ctx(), self.w.project, TODAY)
        self.assertEqual((board.owe_pending, board.owe_overdue), (1, 1))
        self.assertEqual((board.owed_pending, board.owed_overdue), (1, 0))
        self.assertEqual(board.due_soon, 1)  # la de "Nos deben", que vence el 25/03
        # Con límite en los últimos 90 días: a tiempo 1, tarde 1, vencida 1 → 33,3 %.
        self.assertEqual(board.on_time_pct, Decimal("33.3"))
        # Entrantes respondidas: del 02/03 al 10/03 = 6 días hábiles, dos veces.
        self.assertEqual(board.owe_avg_days, Decimal("6.0"))
        self.assertIsNone(board.owed_avg_days)

    def test_dashboard_without_measured_requests(self) -> None:
        board = dashboard(self.w.ctx(), self.w.other_project, TODAY)
        self.assertIsNone(board.on_time_pct)
        self.assertEqual(board.owe_pending, 0)

    def test_history_shows_links_on_both_sides(self) -> None:
        actions = [e.action for e in history(self.w.ctx(), self.answer)]
        self.assertIn("communication.registered", actions)
        self.assertIn("communication.response_linked", actions)

    def test_entity_summary_only_counts_readable_projects(self) -> None:
        w = self.w
        register(w, data(w, subject="En la otra obra"), project=w.other_project)
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        ctx = w.ctx(w.contributor)
        summary = entity_summary(ctx, w.supervisor, readable_projects(ctx), TODAY)
        self.assertEqual([row.subject for row in summary.rows], ["En la otra obra"])
        self.assertEqual((summary.owe_pending, summary.total), (1, 1))
        full = entity_summary(w.ctx(), w.supervisor, readable_projects(w.ctx()), TODAY)
        self.assertEqual(full.total, 9)
        self.assertEqual(full.owe_avg_days, Decimal("6.0"))
        self.assertEqual(entity_summary(w.ctx(), w.supplier, readable_projects(w.ctx()), TODAY).total, 0)

    def test_project_access(self) -> None:
        w = self.w
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        with self.assertRaises(Http404):
            get_correspondence_project(w.ctx(w.contributor), w.project.pk)
        self.assertEqual(get_correspondence_project(w.ctx(w.contributor), w.other_project.pk),
                         w.other_project)  # fmt: skip
        other = corr_world("Otra")
        with self.assertRaises(Http404):
            get_correspondence_project(other.ctx(), w.project.pk)
        CorrespondenceEntity.objects.all()  # el directorio no depende del alcance de la obra
```

Las cuentas de `test_dashboard` y `test_entity_summary_only_counts_readable_projects`: entrantes que requieren respuesta y no están anuladas: Pendiente, Vencida, A tiempo, Tarde, Cerrada; salientes: Respuesta (informativa) y Nos deben. Todas tienen a la interventoría como remitente o destinatario principal: 8 en la obra (incluida la anulada) y 9 con la de la otra obra.

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_queries.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.correspondence.access'`).

- [ ] **Step 3: Implementar**

`server/suno/correspondence/access.py`:

```python
"""Quién ve la correspondencia de una obra y cómo se resuelven los objetos de la URL (spec 4).

404 (RD-11): sin la sección, **antes** de mirar el proyecto; si el proyecto es de otra
organización o no se ve (sección Proyectos); o si el alcance de Correspondencia no lo incluye.
"""

from __future__ import annotations

from uuid import UUID

from django.db.models import QuerySet
from django.http import Http404

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.models import Communication, Project
from suno.core.policies import can_read_correspondence
from suno.core.scoping import scoped_qs
from suno.projects.access import get_visible_project, visible_projects

__all__ = ["get_communication", "get_correspondence_project", "readable_projects"]


def get_correspondence_project(ctx: RequestContext, project_id: UUID) -> Project:
    if not ctx.has_section_access(Section.CORRESPONDENCE):
        raise Http404
    project = get_visible_project(ctx, project_id)
    if not can_read_correspondence(ctx, project):
        raise Http404
    return project


def get_communication(ctx: RequestContext, project: Project, communication_id: UUID) -> Communication:
    found = (
        scoped_qs(ctx, Communication)
        .select_related(
            "type",
            "sender_entity",
            "sender_contact",
            "registered_by",
            "updated_by",
            "closed_without_response_by",
            "voided_by",
        )
        .filter(pk=communication_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


def readable_projects(ctx: RequestContext) -> QuerySet[Project]:
    """Las obras que el usuario ve (Proyectos) **y** que su alcance de Correspondencia cubre
    (⚑D18)."""
    access = ctx.access_for(Section.CORRESPONDENCE)
    if access is None:
        return scoped_qs(ctx, Project).none()
    projects = visible_projects(ctx)
    if access.scope == AccessScope.ORGANIZATION:
        return projects
    return projects.filter(pk__in=access.project_ids)
```

`server/suno/correspondence/queries.py`:

```python
"""Consultas de la correspondencia (spec 1.4, 5 y 6).

`with_state` calcula en SQL el mismo estado que `states.derive_state` (lo comprueba
`test_queries`), para filtrar y contar sin traer filas. "Hoy" lo pasa quien llama.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.db.models import (
    Case,
    CharField,
    Count,
    DateField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
    When,
)

from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationRecipientContact,
    CommunicationRecipientEntity,
    CommunicationResponse,
    CorrespondenceEntity,
    Project,
)
from suno.core.scoping import scoped_qs

from .deadlines import business_days_between
from .states import (
    ANSWERED_LATE,
    ANSWERED_ON_TIME,
    CLOSED,
    INBOUND,
    NO_RESPONSE_NEEDED,
    OUTBOUND,
    OVERDUE,
    PENDING,
    STATES,
    VOID,
)

__all__ = [
    "ACTION_LABELS",
    "PAGE_SIZE",
    "Dashboard",
    "EntitySummary",
    "RegisterFilters",
    "average_response_days",
    "counterpart",
    "dashboard",
    "duplicate_message",
    "entity_summary",
    "history",
    "links_of",
    "recipients_of",
    "register_rows",
    "with_state",
]

#: ⚑D21.
PAGE_SIZE = 50
HISTORY_LIMIT = 200
#: Filas del directorio por entidad (⚑D18).
ENTITY_LIMIT = 200
ON_TIME_WINDOW = timedelta(days=90)
DUE_SOON = timedelta(days=7)
ONE_DECIMAL = Decimal("0.1")
ACTION_LABELS = {
    AuditAction.COMMUNICATION_REGISTERED: "Radicada",
    AuditAction.COMMUNICATION_UPDATED: "Editada",
    AuditAction.COMMUNICATION_ORIGINAL_ADDED: "Original subido",
    AuditAction.COMMUNICATION_RESPONSE_LINKED: "Respuesta ligada",
    AuditAction.COMMUNICATION_RESPONSE_UNLINKED: "Vínculo quitado",
    AuditAction.COMMUNICATION_CLOSED: "Cerrada sin respuesta",
    AuditAction.COMMUNICATION_VOIDED: "Anulada",
}


def with_state(
    ctx: RequestContext, rows: QuerySet[Communication], today: date
) -> QuerySet[Communication]:
    """Anota `first_response_on`, `primary_recipient_name` y `state`."""
    first = (
        scoped_qs(ctx, CommunicationResponse)
        .filter(request=OuterRef("pk"), response__voided_at__isnull=True)
        .order_by("response__received_on")
        .values("response__received_on")[:1]
    )
    primary = (
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=OuterRef("pk"), is_primary=True)
        .values("entity__name")[:1]
    )
    return rows.annotate(
        first_response_on=Subquery(first, output_field=DateField()),
        primary_recipient_name=Subquery(primary, output_field=CharField()),
    ).annotate(
        state=Case(
            When(voided_at__isnull=False, then=Value(VOID)),
            When(requires_response=False, then=Value(NO_RESPONSE_NEEDED)),
            When(
                first_response_on__isnull=False,
                first_response_on__lte=F("response_due_on"),
                then=Value(ANSWERED_ON_TIME),
            ),
            When(first_response_on__isnull=False, then=Value(ANSWERED_LATE)),
            When(closed_without_response_at__isnull=False, then=Value(CLOSED)),
            When(response_due_on__lt=today, then=Value(OVERDUE)),
            default=Value(PENDING),
            output_field=CharField(),
        )
    )


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


@dataclass(frozen=True)
class RegisterFilters:
    """Filtros del registro (⚑D21); un valor desconocido de la URL se ignora."""

    direction: str = ""
    type_id: UUID | None = None
    state: str = ""
    entity_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    text: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> RegisterFilters:
        direction = query.get("sentido", "")
        state = query.get("estado", "")
        return cls(
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            type_id=_uuid(query.get("tipo")),
            state=state if state in STATES else "",
            entity_id=_uuid(query.get("entidad")),
            date_from=_date(query.get("desde")),
            date_to=_date(query.get("hasta")),
            text=(query.get("texto") or "").strip()[:100],
        )

    @property
    def query(self) -> str:
        values = {
            "sentido": self.direction,
            "tipo": str(self.type_id) if self.type_id else "",
            "estado": self.state,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "desde": self.date_from.isoformat() if self.date_from else "",
            "hasta": self.date_to.isoformat() if self.date_to else "",
            "texto": self.text,
        }
        return urlencode({key: value for key, value in values.items() if value})


def _involves(ctx: RequestContext, entity_id: UUID) -> Q:
    """La entidad es la remitente o una destinataria."""
    recipient = scoped_qs(ctx, CommunicationRecipientEntity).filter(
        communication=OuterRef("pk"), entity_id=entity_id
    )
    return Q(sender_entity_id=entity_id) | Q(Exists(recipient))


def register_rows(
    ctx: RequestContext, project: Project, filters: RegisterFilters, today: date
) -> QuerySet[Communication]:
    rows = with_state(
        ctx,
        scoped_qs(ctx, Communication)
        .filter(project=project)
        .select_related("type", "sender_entity", "sender_contact", "registered_by"),
        today,
    )
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.type_id:
        rows = rows.filter(type_id=filters.type_id)
    if filters.state:
        rows = rows.filter(state=filters.state)
    if filters.entity_id:
        rows = rows.filter(_involves(ctx, filters.entity_id))
    if filters.date_from:
        rows = rows.filter(received_on__gte=filters.date_from)
    if filters.date_to:
        rows = rows.filter(received_on__lte=filters.date_to)
    if filters.text:
        rows = rows.filter(
            Q(filing_number__icontains=filters.text)
            | Q(subject__icontains=filters.text)
            | Q(external_reference__icontains=filters.text)
        )
    return rows.order_by("-registered_at", "-sequence")


def counterpart(row: Communication) -> str:
    """La otra parte: la remitente de una entrante o el destinatario principal de una saliente."""
    if row.direction == INBOUND:
        return row.sender_entity.name if row.sender_entity else ""
    return str(getattr(row, "primary_recipient_name", "") or "")


def average_response_days(rows: QuerySet[Communication]) -> dict[str, Decimal | None]:
    """⚑D17: días hábiles de `received_on` de la solicitud al de su primera respuesta, por
    sentido, con piso 0 y un decimal. `rows` viene de `with_state`."""
    found: dict[str, list[int]] = {INBOUND: [], OUTBOUND: []}
    for direction, start, end in rows.filter(
        requires_response=True, voided_at__isnull=True, first_response_on__isnull=False
    ).values_list("direction", "received_on", "first_response_on"):
        found[direction].append(max(0, business_days_between(start, end)))
    return {
        direction: (Decimal(sum(days)) / len(days)).quantize(ONE_DECIMAL) if days else None
        for direction, days in found.items()
    }


@dataclass(frozen=True)
class Dashboard:
    owe_pending: int
    owe_overdue: int
    owed_pending: int
    owed_overdue: int
    due_soon: int
    on_time_pct: Decimal | None
    owe_avg_days: Decimal | None
    owed_avg_days: Decimal | None


def _counts(rows: QuerySet[Communication], today: date) -> dict[str, Any]:
    window = Q(response_due_on__gte=today - ON_TIME_WINDOW, response_due_on__lte=today)
    measured = [ANSWERED_ON_TIME, ANSWERED_LATE, OVERDUE]
    return rows.aggregate(
        total=Count("pk"),
        owe_pending=Count("pk", filter=Q(direction=INBOUND, state=PENDING)),
        owe_overdue=Count("pk", filter=Q(direction=INBOUND, state=OVERDUE)),
        owed_pending=Count("pk", filter=Q(direction=OUTBOUND, state=PENDING)),
        owed_overdue=Count("pk", filter=Q(direction=OUTBOUND, state=OVERDUE)),
        due_soon=Count("pk", filter=Q(state=PENDING, response_due_on__lte=today + DUE_SOON)),
        on_time=Count("pk", filter=window & Q(state=ANSWERED_ON_TIME)),
        measured=Count("pk", filter=window & Q(state__in=measured)),
    )


def dashboard(ctx: RequestContext, project: Project, today: date) -> Dashboard:
    """Spec 6. Las anuladas no cuentan (su estado es `void`)."""
    rows = with_state(ctx, scoped_qs(ctx, Communication).filter(project=project), today)
    found = _counts(rows, today)
    pct = (
        (Decimal(found["on_time"] * 100) / Decimal(found["measured"])).quantize(ONE_DECIMAL)
        if found["measured"]
        else None
    )
    averages = average_response_days(rows)
    return Dashboard(
        owe_pending=found["owe_pending"],
        owe_overdue=found["owe_overdue"],
        owed_pending=found["owed_pending"],
        owed_overdue=found["owed_overdue"],
        due_soon=found["due_soon"],
        on_time_pct=pct,
        owe_avg_days=averages[INBOUND],
        owed_avg_days=averages[OUTBOUND],
    )


@dataclass(frozen=True)
class EntitySummary:
    rows: list[Communication]
    total: int
    owe_pending: int
    owe_overdue: int
    owed_pending: int
    owed_overdue: int
    owe_avg_days: Decimal | None
    owed_avg_days: Decimal | None


def entity_summary(
    ctx: RequestContext, entity: CorrespondenceEntity, projects: QuerySet[Project], today: date
) -> EntitySummary:
    """Spec 5.4: las comunicaciones de la entidad en las obras legibles (⚑D18)."""
    rows = with_state(
        ctx,
        scoped_qs(ctx, Communication)
        .filter(project__in=projects)
        .filter(_involves(ctx, entity.pk))
        .select_related("project", "type", "sender_entity"),
        today,
    )
    found = _counts(rows, today)
    averages = average_response_days(rows)
    return EntitySummary(
        rows=list(rows.order_by("-registered_at", "-sequence")[:ENTITY_LIMIT]),
        total=found["total"],
        owe_pending=found["owe_pending"],
        owe_overdue=found["owe_overdue"],
        owed_pending=found["owed_pending"],
        owed_overdue=found["owed_overdue"],
        owe_avg_days=averages[INBOUND],
        owed_avg_days=averages[OUTBOUND],
    )


def history(ctx: RequestContext, communication: Communication) -> list[AuditEvent]:
    """Los eventos de la comunicación y los vínculos en que es la respuesta."""
    return list(
        scoped_qs(ctx, AuditEvent)
        .filter(
            Q(target=f"communication:{communication.pk}")
            | Q(metadata__communication=str(communication.pk))
        )
        .select_related("actor")
        .order_by("-created_at")[:HISTORY_LIMIT]
    )


def links_of(
    ctx: RequestContext, communication: Communication
) -> tuple[list[CommunicationResponse], list[CommunicationResponse]]:
    """("Responde a", "Respondida por")."""
    links = scoped_qs(ctx, CommunicationResponse).select_related("request", "response")
    answers_to = list(links.filter(response=communication).order_by("request__filing_number"))
    answered_by = list(
        links.filter(request=communication).order_by("response__received_on", "response__sequence")
    )
    return answers_to, answered_by


def recipients_of(
    ctx: RequestContext, communication: Communication
) -> tuple[list[CommunicationRecipientEntity], list[CommunicationRecipientContact]]:
    entities = list(
        scoped_qs(ctx, CommunicationRecipientEntity)
        .filter(communication=communication)
        .select_related("entity")
        .order_by("-is_primary", "role", "entity__name")
    )
    contacts = list(
        scoped_qs(ctx, CommunicationRecipientContact)
        .filter(communication=communication)
        .select_related("contact", "contact__entity")
        .order_by("role", "contact__name")
    )
    return entities, contacts


def duplicate_message(
    ctx: RequestContext, message_id: str, projects: QuerySet[Project]
) -> Communication | None:
    """⚑D12: una comunicación no anulada de una obra legible con el mismo `Message-ID`."""
    if not message_id:
        return None
    return (
        scoped_qs(ctx, Communication)
        .filter(message_id=message_id, voided_at__isnull=True, project__in=projects)
        .order_by("registered_at")
        .first()
    )
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_queries.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): estado en SQL, registro filtrado, tablero, resumen por entidad e historial

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 14: Pestaña "Correspondencia": tablero, registro y Excel

**Files:**
- Create: `server/suno/correspondence/export.py`, `server/suno/correspondence/views.py`, `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/list.html`, `server/suno/core/templates/suno/correspondence/_nav.html`
- Modify: `server/config/urls.py`, `server/suno/projects/views.py`, `server/suno/core/templates/suno/projects/_header.html`, `server/suno/core/templates/suno/projects/base.html`, `server/suno/core/static/suno/css/projects.css`
- Test: `server/suno/correspondence/tests/test_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_views.py`:

```python
"""Pestaña "Correspondencia" de la obra: tablero, registro, filtros y Excel (spec 5.1)."""

from __future__ import annotations

import io
import unittest
import zipfile
from unittest import mock

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class RegisterPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.request = register(self.w)
        self.base = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.viewer)  # Consulta: lee y exporta

    def test_board_and_register(self) -> None:
        response = self.client.get(self.base)
        self.assertContains(response, 'aria-current="page">Correspondencia</a>', html=False)
        for text in (
            "Debemos responder",
            "Nos deben",
            "Vencen en 7 días",
            "Respondidas a tiempo (90 días)",
            "OB-1-E-2026-0001",
            "Solicitud de información",
            "Interventoría XYZ",
            "Pendiente",
            "08/04/2026",
        ):
            with self.subTest(text=text):
                self.assertContains(response, text)
        self.assertNotContains(response, "Nueva comunicación")  # Consulta no radica

    def test_filters_and_search(self) -> None:
        register(self.w, outbound(self.w, subject="Salida a la interventoría"))
        response = self.client.get(self.base + "?sentido=OUT")
        self.assertContains(response, "Salida a la interventoría")
        self.assertNotContains(response, "Solicitud de información")
        response = self.client.get(self.base + "?texto=e-2026-0001&estado=pending")
        self.assertContains(response, "OB-1-E-2026-0001")

    def test_the_tab_and_the_page_only_for_readers(self) -> None:
        tab = f'href="{self.base}"'
        self.assertContains(self.client.get(f"/plataforma/proyectos/{self.w.project.pk}/"), tab)
        outsider = make_user(self.w.org, username="sin-correspondencia", role=Role.VIEWER)
        self.client.force_login(outsider)
        self.assertNotContains(self.client.get(f"/plataforma/proyectos/{self.w.project.pk}/"), tab)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(self.base + "correspondencia.xlsx").status_code, 404)

    def test_another_organization_gets_404(self) -> None:
        other = corr_world("Otra")
        self.client.force_login(other.admin)
        self.assertEqual(self.client.get(self.base).status_code, 404)

    def test_export_is_audited(self) -> None:
        response = self.client.get(self.base + "correspondencia.xlsx?sentido=IN")
        self.assertEqual(response.status_code, 200)
        self.assertIn('filename="correspondencia-OB-1-2026-03-20.xlsx"', response["Content-Disposition"])
        book = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertIn('name="Correspondencia"', book.read("xl/workbook.xml").decode())
        self.assertIn("OB-1-E-2026-0001", book.read("xl/worksheets/sheet1.xml").decode())
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_EXPORTED)
        self.assertEqual(event.metadata, {"rows": 1, "filters": "sentido=IN"})

    def test_the_contributor_does_not_export(self) -> None:
        self.client.force_login(self.w.contributor)
        page = self.client.get(self.base)
        self.assertNotContains(page, "correspondencia.xlsx")
        self.assertEqual(self.client.get(self.base + "correspondencia.xlsx").status_code, 403)
        self.assertFalse(AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_EXPORTED).exists())

    def test_too_many_rows(self) -> None:
        with mock.patch("suno.correspondence.views.MAX_EXPORT_ROWS", 0):
            response = self.client.get(self.base + "correspondencia.xlsx?estado=pending")
        self.assertRedirects(response, self.base + "?estado=pending", fetch_redirect_response=False)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views.py`
Expected: FAIL (404 en todas: la ruta no existe).

- [ ] **Step 3: Excel, vistas y rutas**

`server/suno/correspondence/export.py`:

```python
"""Excel del registro de correspondencia (spec 5.1, ⚑D20). Asuntos, referencias y nombres los
escribe un usuario o vienen de un correo: todo pasa por `safe_cell`. Fechas en ISO."""

from __future__ import annotations

from collections.abc import Sequence

from suno.backoffice.export import safe_cell, to_xlsx
from suno.core.models import Communication

from .queries import counterpart
from .states import STATE_LABELS

SHEET = "Correspondencia"
#: Más filas no se exportan: se pide filtrar (⚑D20).
MAX_EXPORT_ROWS = 10_000
HEADER = [
    "radicado", "sentido", "tipo", "fecha_documento", "fecha_recibo_envio", "asunto", "entidad",
    "contacto_remitente", "referencia_externa", "requiere_respuesta", "fecha_limite", "estado",
    "primera_respuesta", "radico", "enlace_webmail",
]  # fmt: skip


def register_workbook(rows: Sequence[Communication]) -> bytes:
    """`rows` viene de `queries.register_rows` (con `state` y `first_response_on`)."""
    body = []
    for row in rows:
        first = getattr(row, "first_response_on", None)
        due = row.response_due_on
        body.append(
            [
                safe_cell(value)
                for value in (
                    row.filing_number,
                    "Entrante" if row.direction == "IN" else "Saliente",
                    row.type.name,
                    row.document_date.isoformat(),
                    row.received_on.isoformat(),
                    row.subject,
                    counterpart(row),
                    row.sender_contact.name if row.sender_contact else None,
                    row.external_reference or None,
                    "sí" if row.requires_response else "no",
                    due.isoformat() if due else None,
                    STATE_LABELS[str(getattr(row, "state", ""))],
                    first.isoformat() if first else None,
                    str(row.registered_by),
                    row.source_url or None,
                )
            ]
        )
    return to_xlsx(HEADER, body, sheet_name=SHEET)
```

`server/suno/correspondence/views.py` (esta tarea crea el tablero y la exportación; las Tasks 15 a 17 agregan las demás vistas):

```python
"""Pestaña "Correspondencia" de la obra (correspondencia C1, spec 5).

Acceso: `get_correspondence_project` (404 sin la sección o sin alcance, RD-11); cada acción pide
su política (403). Formularios sin JavaScript (ADR-0020, ⚑D11).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import CommunicationType, CorrespondenceEntity, Direction, Project
from suno.core.policies import (
    can_create_correspondence,
    can_export_correspondence,
    can_manage_correspondence_terms,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _project_context, _render

from .access import get_correspondence_project
from .export import MAX_EXPORT_ROWS, register_workbook
from .queries import PAGE_SIZE, RegisterFilters, counterpart, dashboard, register_rows
from .states import STATE_LABELS

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _context(ctx: RequestContext, project: Project) -> dict[str, Any]:
    """Lo común de las páginas de la pestaña. Claves propias: `_project_context` ya usa
    `can_export` y `can_manage` para el cronograma."""
    return {
        **_project_context(ctx, project),
        "tab": "correspondence",
        "header_cut": timezone.localdate(),
        "can_create_correspondence": can_create_correspondence(ctx, project),
        "can_export_correspondence": can_export_correspondence(ctx, project),
        "can_manage_terms": can_manage_correspondence_terms(ctx, project),
    }


@login_required(login_url="platform_login")
@require_GET
def register_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    filters = RegisterFilters.from_query(request.GET)
    page = Paginator(register_rows(ctx, project, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    rows = []
    for row in page.object_list:
        state = str(getattr(row, "state", ""))
        rows.append((row, counterpart(row), state, STATE_LABELS[state]))
    return _render(
        request,
        ctx,
        "suno/correspondence/list.html",
        {
            **_context(ctx, project),
            "sub": "list",
            "board": dashboard(ctx, project, today),
            "filters": filters,
            "page": page,
            "rows": rows,
            "state_labels": STATE_LABELS,
            "types": scoped_qs(ctx, CommunicationType).order_by("name"),
            "entities": scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
            "directions": Direction.choices,
        },
    )


@login_required(login_url="platform_login")
@require_GET
def export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_export_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    filters = RegisterFilters.from_query(request.GET)
    rows = register_rows(ctx, project, filters, today)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} comunicaciones: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = f"/plataforma/proyectos/{project.pk}/correspondencia/"
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = register_workbook(list(rows))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"rows": count, "filters": filters.query},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"correspondencia-{project.code or project.name}-{today:%Y-%m-%d}",
        ".xlsx",
        fallback="correspondencia",
    )
    return response
```

`server/suno/correspondence/urls.py` (las Tasks 15 a 17 agregan sus rutas aquí):

```python
"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/correspondencia/` (config/urls.py,
⚑D19)."""

from django.urls import path

from . import views

app_name = "correspondence"

C = "<uuid:communication_id>/"

urlpatterns = [
    path("", views.register_list, name="list"),
    path("correspondencia.xlsx", views.export, name="export"),
]
```

En `server/config/urls.py`, después del bloque de `tareo/`:

```python
    path(
        "plataforma/proyectos/<uuid:project_id>/correspondencia/",
        include("suno.correspondence.urls"),
    ),
```

En `server/suno/projects/views.py`: importar `can_read_correspondence` de `suno.core.policies` y agregar a `_project_context`:

```python
        # Pestaña "Correspondencia" (pieza C1, ⚑D19): la sección en ese proyecto.
        "can_view_correspondence": can_read_correspondence(ctx, project),
```

En `server/suno/core/templates/suno/projects/_header.html`, antes de la línea de "Importar XML":

```html
      {% if can_view_correspondence %}<a href="{% url 'correspondence:list' project.pk %}" {% if tab == "correspondence" %}aria-current="page"{% endif %}>Correspondencia</a>{% endif %}
```

- [ ] **Step 4: Plantillas y estilos**

`server/suno/core/templates/suno/correspondence/_nav.html`:

```html
<nav class="co-subnav" aria-label="Correspondencia de la obra">
  <a href="{% url 'correspondence:list' project.pk %}" {% if sub == "list" %}aria-current="page"{% endif %}>Tablero y registro</a>
</nav>
```

(Las Tasks 16, 17 y 18 agregan aquí sus enlaces "Nueva comunicación", "Configuración" y "Directorio", cada una junto con su ruta.)

`server/suno/core/templates/suno/correspondence/list.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Correspondencia · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="co-board">
  <div class="cl-head">
    <h2 id="co-board">Tablero</h2>
  </div>
  <div class="cl-metrics co-metrics">
    <article>
      <span>Debemos responder</span>
      <strong>{{ board.owe_pending }} pendiente{{ board.owe_pending|pluralize }}</strong>
      <small{% if board.owe_overdue %} class="pj-late"{% endif %}>{{ board.owe_overdue }} vencida{{ board.owe_overdue|pluralize }}</small>
      <small>Respuesta promedio: {% if board.owe_avg_days is not None %}{{ board.owe_avg_days|floatformat:1 }} días hábiles{% else %}—{% endif %}</small>
    </article>
    <article>
      <span>Nos deben</span>
      <strong>{{ board.owed_pending }} pendiente{{ board.owed_pending|pluralize }}</strong>
      <small{% if board.owed_overdue %} class="pj-late"{% endif %}>{{ board.owed_overdue }} vencida{{ board.owed_overdue|pluralize }}</small>
      <small>Respuesta promedio: {% if board.owed_avg_days is not None %}{{ board.owed_avg_days|floatformat:1 }} días hábiles{% else %}—{% endif %}</small>
    </article>
    <article><span>Vencen en 7 días</span><strong>{{ board.due_soon }}</strong><small>Pendientes con fecha límite hasta dentro de una semana.</small></article>
    <article><span>Respondidas a tiempo (90 días)</span><strong>{% if board.on_time_pct is not None %}{{ board.on_time_pct|floatformat:1 }}&nbsp;%{% else %}—{% endif %}</strong><small>Solicitudes con fecha límite en los últimos 90 días.</small></article>
  </div>
</section>
<section class="cl-panel" aria-labelledby="co-register">
  <div class="cl-head">
    <h2 id="co-register">Registro</h2>
    {% if can_export_correspondence %}<a class="button secondary" href="{% url 'correspondence:export' project.pk %}{% if filters.query %}?{{ filters.query }}{% endif %}">Exportar (Excel)</a>{% endif %}
  </div>
  <form method="get" class="pj-filters" aria-label="Filtros del registro">
    <label>Radicado, asunto o referencia <input name="texto" value="{{ filters.text }}" maxlength="100"></label>
    <label>Sentido <select name="sentido"><option value="">Todos</option>{% for value, label in directions %}<option value="{{ value }}" {% if value == filters.direction %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Tipo <select name="tipo"><option value="">Todos</option>{% for t in types %}<option value="{{ t.pk }}" {% if t.pk == filters.type_id %}selected{% endif %}>{{ t.name }}</option>{% endfor %}</select></label>
    <label>Estado <select name="estado"><option value="">Todos</option>{% for value, label in state_labels.items %}<option value="{{ value }}" {% if value == filters.state %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Entidad <select name="entidad"><option value="">Todas</option>{% for e in entities %}<option value="{{ e.pk }}" {% if e.pk == filters.entity_id %}selected{% endif %}>{{ e.name }}</option>{% endfor %}</select></label>
    <label>Desde <input type="date" name="desde" value="{{ filters.date_from|date:'Y-m-d' }}"></label>
    <label>Hasta <input type="date" name="hasta" value="{{ filters.date_to|date:'Y-m-d' }}"></label>
    <button class="button" type="submit">Filtrar</button>
  </form>
  {% if rows %}
  <div class="pj-scroll">
    <table class="pj-table co-table">
      <caption class="sr-only">Comunicaciones de la obra</caption>
      <thead><tr><th scope="col">Radicado</th><th scope="col">Fecha</th><th scope="col">Sentido</th><th scope="col">Tipo</th><th scope="col">Asunto</th><th scope="col">Entidad</th><th scope="col">Estado</th><th scope="col">Fecha límite</th></tr></thead>
      <tbody>
      {% for row, party, state, state_label in rows %}
        <tr>
          <td>{{ row.filing_number }}</td>
          <td>{{ row.received_on|date:"d/m/Y" }}</td>
          <td>{{ row.get_direction_display }}</td>
          <td>{{ row.type.name }}</td>
          <td class="pj-name">{{ row.subject }}</td>
          <td class="pj-wrap">{{ party|default:"—" }}</td>
          <td><span class="co-state co-{{ state }}">{{ state_label }}</span></td>
          <td>{{ row.response_due_on|date:"d/m/Y"|default:"—" }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  <nav class="cst-pages" aria-label="Páginas">
    {% if page.has_previous %}<a href="?{{ filters.query }}&amp;pagina={{ page.previous_page_number }}">Anterior</a>{% endif %}
    <span>Página {{ page.number }} de {{ page.paginator.num_pages }} · {{ page.paginator.count }} comunicaci{{ page.paginator.count|pluralize:"ón,ones" }}</span>
    {% if page.has_next %}<a href="?{{ filters.query }}&amp;pagina={{ page.next_page_number }}">Siguiente</a>{% endif %}
  </nav>
  {% else %}<p class="pj-empty">No hay comunicaciones con estos filtros.</p>{% endif %}
</section>
{% endblock %}
```

(La Task 15 convierte el radicado en enlace al detalle, cuando exista su ruta.)

Al final de `server/suno/core/static/suno/css/projects.css`:

```css
/* Correspondencia (pieza C1) */
.co-subnav { display: flex; flex-wrap: wrap; gap: 8px 16px; margin: 12px 0 0; font-size: 13px; }
.co-subnav a[aria-current="page"] { font-weight: 700; color: var(--suno-red); }
.co-metrics article { gap: 2px; }
.co-metrics small { color: var(--suno-muted); }
.co-metrics small.pj-late { color: var(--suno-red); }
.co-state { display: inline-block; padding: 1px 8px; border: 1px solid var(--suno-line); border-radius: var(--suno-radius); font-size: 12px; white-space: nowrap; }
.co-pending { border-color: var(--suno-amber); }
.co-overdue { border-color: var(--suno-red); color: var(--suno-red); font-weight: 600; }
.co-answered_on_time { border-color: var(--suno-green); color: var(--suno-green); }
.co-answered_late { border-color: var(--suno-amber); }
.co-closed, .co-no_response_needed, .co-void { color: var(--suno-muted); }
.co-form { display: grid; gap: 16px; }
.co-form fieldset { min-width: 0; margin: 0; padding: 12px; border: 1px solid var(--suno-line); border-radius: var(--suno-radius-sm); }
.co-form legend { padding: 0 4px; font-weight: 600; }
.co-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(240px, 100%), 1fr)); gap: 12px 16px; }
.co-grid > label, .co-form label { display: grid; gap: 4px; min-width: 0; font-size: 13px; }
.co-form input:not([type="checkbox"]):not([type="radio"]), .co-form select, .co-form textarea { width: 100%; min-height: var(--suno-control-height); padding: 8px 10px; border: 1px solid var(--suno-line-strong); border-radius: var(--suno-radius-sm); background: var(--suno-white); font: inherit; }
.co-form .co-check { display: flex; gap: 8px; align-items: center; }
.co-form .co-wide { grid-column: 1 / -1; }
.co-form ul { display: flex; flex-wrap: wrap; gap: 4px 16px; margin: 0; padding: 0; list-style: none; }
.co-term { margin: 0 0 12px; padding: 8px 12px; border-left: 3px solid var(--suno-amber); background: var(--suno-paper); }
.co-actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.co-facts { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 6px 16px; margin: 0; }
.co-facts dt { color: var(--suno-muted); }
.co-facts dd { margin: 0; overflow-wrap: anywhere; }
.co-summary { white-space: pre-line; overflow-wrap: anywhere; }
.co-inline { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; }
.co-inline input[type="number"] { width: 6em; }
@media (max-width: 640px) {
  .co-facts { grid-template-columns: 1fr; }
  .co-facts dd { margin-bottom: 8px; }
}
```

En `server/suno/core/templates/suno/projects/base.html`, cambiar `projects.css?v=20261205-cashflow-v1` por `projects.css?v=20261209-corresp-v1`.

- [ ] **Step 5: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views.py suno/projects/tests suno/cashflow/tests/test_views.py`
Expected: PASS (las pestañas de las demás páginas no cambian para quien no tiene la sección).

- [ ] **Step 6: Commit**

```bash
git add server/config/urls.py server/suno/correspondence server/suno/projects/views.py server/suno/core/templates server/suno/core/static
git commit -m "feat(correspondencia): pestaña de la obra con tablero, registro filtrado y Excel

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 15: Detalle, edición, acciones y descarga de soportes

**Files:**
- Create: `server/suno/correspondence/forms.py`, `server/suno/core/templates/suno/correspondence/detail.html`, `server/suno/core/templates/suno/correspondence/edit.html`, `server/suno/core/templates/suno/correspondence/_form.html`, `server/suno/core/templates/suno/correspondence/_field.html`
- Modify: `server/suno/correspondence/views.py`, `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/list.html`, `server/suno/core/static/suno/css/projects.css`
- Test: `server/suno/correspondence/tests/test_views_detail.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_views_detail.py`:

```python
"""Detalle de una comunicación (spec 5.3): datos, soportes, respuestas, acciones e historial."""

from __future__ import annotations

import tempfile
import unittest
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.models import Communication, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files

from .factories import PDF, TODAY, corr_world, data, outbound, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class DetailTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()
        ctx = self.w.ctx()
        staged = files.stage_original(SimpleUploadedFile("c.eml", sample_eml()), "c.eml")
        token = files.sign_upload(ctx, self.w.project, staged.files)
        self.request = register(self.w, token=token)
        self.answer = register(self.w, outbound(self.w, responds_to=(self.request.filing_number,)))
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.base = f"{self.root}{self.request.pk}/"
        self.client.force_login(self.w.admin)

    def test_the_page(self) -> None:
        page = self.client.get(self.base)
        for text in (
            "OB-1-E-2026-0001",
            "Respondida a tiempo",
            "Debemos responder",
            "Interventoría XYZ",
            "Ana Pérez",
            "c.eml",
            "oficio.pdf",
            "OB-1-S-2026-0001",
            "Radicada",
            "Respuesta ligada",
            "Editar",
            "Anular",
        ):
            with self.subTest(text=text):
                self.assertContains(page, text)
        self.assertNotContains(page, "Cerrar sin respuesta")  # ya está respondida
        self.assertContains(self.client.get(self.root), f'href="{self.base}"')

    def test_the_viewer_sees_no_actions(self) -> None:
        self.client.force_login(self.w.viewer)
        page = self.client.get(self.base)
        for text in ("Editar", "Anular", "Ligar respuesta", "Quitar vínculo"):
            with self.subTest(text=text):
                self.assertNotContains(page, text)
        self.assertEqual(self.client.post(self.base + "anular/", {"anulacion-reason": "x" * 12}).status_code, 403)

    def test_download_uses_a_generated_name(self) -> None:
        original = CommunicationFile.objects.get(communication=self.request, role="original")
        response = self.client.get(f"{self.base}soportes/{original.pk}/")
        self.assertEqual(response.status_code, 302)
        self.assertIn("OB-1-E-2026-0001-original.eml", response["Location"])
        annex = CommunicationFile.objects.get(communication=self.request, role="attachment")
        self.assertIn("OB-1-E-2026-0001-anexo-01.pdf", self.client.get(f"{self.base}soportes/{annex.pk}/")["Location"])

    def test_a_file_of_another_communication_is_404(self) -> None:
        original = CommunicationFile.objects.get(communication=self.request, role="original")
        url = f"{self.root}{self.answer.pk}/soportes/{original.pk}/"
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_edit(self) -> None:
        self.assertContains(self.client.get(self.base + "editar/"), 'value="Solicitud de información"', html=False)
        response = self.client.post(
            self.base + "editar/",
            {
                "type": str(self.w.oficio.pk),
                "subject": "Asunto corregido",
                "document_date": "2026-03-20",
                "received_on": "2026-03-20",
                "sender_entity": str(self.w.supervisor.pk),
                "sender_contact": str(self.w.ana.pk),
                "requires_response": "on",
                "response_due_on": "2026-04-08",
            },
        )
        self.assertRedirects(response, self.base, fetch_redirect_response=False)
        self.assertEqual(Communication.objects.get(pk=self.request.pk).subject, "Asunto corregido")
        self.client.force_login(self.w.viewer)
        self.assertEqual(self.client.get(self.base + "editar/").status_code, 403)

    def test_link_close_and_void(self) -> None:
        second = register(self.w, data(self.w, subject="Otra solicitud"))
        url = f"{self.root}{second.pk}/"
        page = self.client.post(url + "ligar/", {"filing_number": "OB-1-E-2026-0001"}, follow=True)
        self.assertContains(page, "sentido contrario")
        page = self.client.post(url + "cerrar/", {"cierre-reason": "corto"}, follow=True)
        self.assertContains(page, "al menos 10 letras")
        page = self.client.post(url + "cerrar/", {"cierre-reason": "La interventoría la retiró."}, follow=True)
        self.assertContains(page, "Cerrada sin respuesta")
        page = self.client.post(url + "anular/", {"anulacion-reason": "Radicada por error."}, follow=True)
        self.assertContains(page, "Anulada")
        self.assertNotContains(page, ">Editar<", html=False)

    def test_unlink_only_for_the_manager(self) -> None:
        link = self.request.response_links.get()
        url = f"{self.base}desligar/{link.pk}/"
        self.client.force_login(self.w.contributor)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(self.w.admin)
        page = self.client.post(url, follow=True)
        self.assertContains(page, "Vínculo quitado")
        self.assertContains(page, "Pendiente")

    def test_upload_the_missing_original(self) -> None:
        url = f"{self.root}{self.answer.pk}/"
        page = self.client.post(url + "original/", {"archivo": SimpleUploadedFile("oficio.pdf", PDF)}, follow=True)
        self.assertContains(page, "Original guardado")
        self.assertEqual(CommunicationFile.objects.get(communication=self.answer).file_name, "oficio.pdf")
        self.assertNotContains(self.client.get(url), "Subir original")

    def test_another_organization_gets_404(self) -> None:
        other = corr_world("Otra")
        self.client.force_login(other.admin)
        for path in ("", "editar/"):
            with self.subTest(path):
                self.assertEqual(self.client.get(self.base + path).status_code, 404)
        self.assertEqual(self.client.post(self.base + "anular/", {"anulacion-reason": "x" * 12}).status_code, 404)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views_detail.py`
Expected: FAIL (404).

- [ ] **Step 3: Formularios**

`server/suno/correspondence/forms.py` (las Tasks 17 y 18 agregan sus formularios al final):

```python
"""Formularios de la correspondencia (spec 5). Sin JavaScript (ADR-0020): "Recalcular plazo" es
un envío del formulario (⚑D11) y las partes se eligen en listas del directorio."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django import forms

from suno.core.models import (
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Direction,
)

from .files import ACCEPT_ORIGINAL
from .services import CommunicationData

_SPLIT = re.compile(r"[,;\s]+")
EMPTY = [("", "—")]


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _one(value: str | None) -> UUID | None:
    return UUID(value) if value else None


def _many(values: Iterable[str] | None) -> tuple[UUID, ...]:
    return tuple(UUID(value) for value in values or ())


def _multiple(label: str) -> forms.MultipleChoiceField:
    return forms.MultipleChoiceField(
        label=label, required=False, widget=forms.SelectMultiple(attrs={"size": 4})
    )


class UploadForm(forms.Form):
    archivo = forms.FileField(
        label="Original (.eml, .msg o PDF, hasta 25 MB)",
        widget=forms.FileInput(attrs={"accept": ACCEPT_ORIGINAL}),
    )


class CommunicationForm(forms.Form):
    token = forms.CharField(widget=forms.HiddenInput)
    #: Lo último que propuso SUNO (⚑D11): "1", "0" o vacío si aún no hubo propuesta.
    proposed_requires = forms.CharField(required=False, widget=forms.HiddenInput)
    proposed_due = forms.DateField(required=False, widget=forms.HiddenInput)
    direction = forms.ChoiceField(
        label="Sentido", choices=Direction.choices, widget=forms.RadioSelect
    )
    type = forms.ChoiceField(label="Tipo")
    subject = forms.CharField(label="Asunto", max_length=300)
    summary = forms.CharField(
        label="Resumen", required=False, max_length=5000, widget=forms.Textarea(attrs={"rows": 5})
    )
    document_date = forms.DateField(label="Fecha del documento", widget=_date())
    received_on = forms.DateField(
        label="Fecha de recibo (entrante) o de envío (saliente)", widget=_date()
    )
    sender_entity = forms.ChoiceField(label="Entidad remitente (entrante)", required=False)
    sender_contact = forms.ChoiceField(label="Contacto remitente", required=False)
    primary_recipient = forms.ChoiceField(
        label="Destinatario principal (saliente)", required=False
    )
    to_entities = _multiple("Otras entidades destinatarias")
    cc_entities = _multiple("Entidades con copia")
    to_contacts = _multiple("Contactos destinatarios")
    cc_contacts = _multiple("Contactos con copia")
    external_reference = forms.CharField(
        label="Referencia externa (radicado de la otra parte)", max_length=80, required=False
    )
    source_url = forms.CharField(
        label="Enlace al correo en el webmail (https)", max_length=2000, required=False
    )
    requires_response = forms.BooleanField(label="Requiere respuesta", required=False)
    response_due_on = forms.DateField(
        label="Fecha límite de respuesta", required=False, widget=_date()
    )
    responds_to = forms.CharField(
        label="Responde a (radicados de la obra, separados por comas)",
        max_length=600,
        required=False,
    )

    def __init__(
        self,
        *args: Any,
        types: Iterable[CommunicationType],
        entities: Iterable[CorrespondenceEntity],
        contacts: Iterable[CorrespondenceContact],
        editing: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        entity_choices = [(str(e.pk), e.name) for e in entities]
        contact_choices = [(str(c.pk), f"{c.name} ({c.entity.name})") for c in contacts]
        fields: Any = self.fields
        fields["type"].choices = EMPTY + [(str(t.pk), t.name) for t in types]
        fields["sender_entity"].choices = EMPTY + entity_choices
        fields["primary_recipient"].choices = EMPTY + entity_choices
        fields["sender_contact"].choices = EMPTY + contact_choices
        for name in ("to_entities", "cc_entities"):
            fields[name].choices = entity_choices
        for name in ("to_contacts", "cc_contacts"):
            fields[name].choices = contact_choices
        if editing:
            for name in ("token", "proposed_requires", "proposed_due", "direction", "responds_to"):
                del self.fields[name]

    def to_data(self, direction: str | None = None) -> CommunicationData:
        values = self.cleaned_data
        return CommunicationData(
            direction=direction or values["direction"],
            type_id=UUID(values["type"]),
            subject=values["subject"],
            document_date=values["document_date"],
            received_on=values["received_on"],
            requires_response=bool(values.get("requires_response")),
            response_due_on=values.get("response_due_on"),
            summary=values.get("summary") or "",
            sender_entity_id=_one(values.get("sender_entity")),
            sender_contact_id=_one(values.get("sender_contact")),
            primary_recipient_id=_one(values.get("primary_recipient")),
            to_entity_ids=_many(values.get("to_entities")),
            cc_entity_ids=_many(values.get("cc_entities")),
            to_contact_ids=_many(values.get("to_contacts")),
            cc_contact_ids=_many(values.get("cc_contacts")),
            external_reference=values.get("external_reference") or "",
            source_url=values.get("source_url") or "",
            responds_to=tuple(n for n in _SPLIT.split(values.get("responds_to") or "") if n),
        )


class ReasonForm(forms.Form):
    reason = forms.CharField(
        label="Motivo (al menos 10 letras)",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class LinkForm(forms.Form):
    filing_number = forms.CharField(label="Radicado de la respuesta", max_length=40)
```

- [ ] **Step 4: Vistas**

En `server/suno/correspondence/views.py`, agregar a los imports:

```python
from collections.abc import Callable
from urllib.parse import urlsplit

from django.conf import settings
from django.db.models import Q
from django.http import Http404
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationFile,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    Direction,
    Project,
)
from suno.core.policies import (
    can_close_correspondence,
    can_create_correspondence,
    can_export_correspondence,
    can_link_correspondence,
    can_manage_correspondence_terms,
    can_update_correspondence,
    can_void_correspondence,
)

from .access import get_communication, get_correspondence_project
from .common import CorrespondenceRejected
from .files import download_url, stage_original
from .forms import CommunicationForm, LinkForm, ReasonForm, UploadForm
from .queries import (
    ACTION_LABELS,
    PAGE_SIZE,
    RegisterFilters,
    counterpart,
    dashboard,
    history,
    links_of,
    recipients_of,
    register_rows,
)
from .services import (
    attach_original,
    close_without_response,
    current_state,
    link_response,
    unlink_response,
    update_communication,
    void_communication,
)
from .states import OBLIGATION_LABELS, OPEN_STATES, STATE_LABELS, obligation
```

y al final:

```python
FIELD_LABELS = {
    "type_id": "tipo",
    "subject": "asunto",
    "summary": "resumen",
    "document_date": "fecha del documento",
    "received_on": "fecha de recibo o envío",
    "sender_entity_id": "remitente",
    "sender_contact_id": "contacto remitente",
    "external_reference": "referencia externa",
    "source_url": "enlace",
    "requires_response": "respuesta requerida",
    "response_due_on": "fecha límite",
}


def _choices(ctx: RequestContext, keep: Communication | None = None) -> dict[str, Any]:
    """Listas del formulario: lo activo, más lo que la comunicación ya usa (al editar)."""
    type_id = keep.type_id if keep is not None else None
    entity_ids: set[Any] = set()
    contact_ids: set[Any] = set()
    if keep is not None:
        entities, contacts = recipients_of(ctx, keep)
        entity_ids = {link.entity_id for link in entities} | {keep.sender_entity_id}
        contact_ids = {link.contact_id for link in contacts} | {keep.sender_contact_id}
    return {
        "types": scoped_qs(ctx, CommunicationType)
        .filter(Q(is_active=True) | Q(pk=type_id))
        .order_by("name"),
        "entities": scoped_qs(ctx, CorrespondenceEntity)
        .filter(Q(is_active=True) | Q(pk__in=entity_ids - {None}))
        .order_by("name"),
        "contacts": scoped_qs(ctx, CorrespondenceContact)
        .select_related("entity")
        .filter(Q(is_active=True, entity__is_active=True) | Q(pk__in=contact_ids - {None}))
        .order_by("entity__name", "name"),
    }


def _numbered(ctx: RequestContext, communication: Communication) -> list[tuple[int, CommunicationFile]]:
    """Original primero (número 0) y los anexos numerados desde 1 (para el nombre de descarga)."""
    rows = sorted(
        scoped_qs(ctx, CommunicationFile).filter(communication=communication),
        key=lambda f: (f.role != "original", f.created_at, f.file_name),
    )
    numbered: list[tuple[int, CommunicationFile]] = []
    count = 0
    for item in rows:
        if item.role == "original":
            numbered.append((0, item))
        else:
            count += 1
            numbered.append((count, item))
    return numbered


def _event_detail(event: AuditEvent) -> str:
    data = event.metadata or {}
    parts: list[str] = []
    if data.get("response"):
        parts.append(f"{data.get('request')} respondida por {data['response']}")
    if data.get("changed"):
        parts.append("Cambió " + ", ".join(FIELD_LABELS.get(n, n) for n in data["changed"]))
    if data.get("reason"):
        parts.append(str(data["reason"]))
    if data.get("files"):
        parts.append(f"{data['files']} soporte(s)")
    return " · ".join(parts)


@login_required(login_url="platform_login")
@require_GET
def detail(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    state = current_state(ctx, communication, timezone.localdate())
    answers_to, answered_by = links_of(ctx, communication)
    entities, contacts = recipients_of(ctx, communication)
    numbered = _numbered(ctx, communication)
    voided = communication.voided_at is not None
    has_original = any(item.role == "original" for _, item in numbered)
    return _render(
        request,
        ctx,
        "suno/correspondence/detail.html",
        {
            **_context(ctx, project),
            "sub": "",
            "communication": communication,
            "state": state,
            "state_label": STATE_LABELS[state],
            "obligation": (
                OBLIGATION_LABELS[obligation(communication.direction)]
                if communication.requires_response
                else ""
            ),
            "entities": entities,
            "contacts": contacts,
            "files": numbered,
            "answers_to": answers_to,
            "answered_by": answered_by,
            "history": [
                (event, ACTION_LABELS.get(event.action, event.action), _event_detail(event))
                for event in history(ctx, communication)
            ],
            "can_edit": can_update_correspondence(ctx, project) and not voided,
            "can_link": (
                can_link_correspondence(ctx, project)
                and communication.requires_response
                and not voided
            ),
            "can_unlink": can_void_correspondence(ctx, project),
            "can_close": can_close_correspondence(ctx, project) and state in OPEN_STATES,
            "can_void": can_void_correspondence(ctx, project) and not voided,
            "can_add_original": (
                can_update_correspondence(ctx, project) and not voided and not has_original
            ),
            "link_form": LinkForm(),
            "close_form": ReasonForm(prefix="cierre"),
            "void_form": ReasonForm(prefix="anulacion"),
            "upload_form": UploadForm(),
        },
    )


def _initial(ctx: RequestContext, communication: Communication) -> dict[str, Any]:
    entities, contacts = recipients_of(ctx, communication)
    return {
        "type": str(communication.type_id),
        "subject": communication.subject,
        "summary": communication.summary,
        "document_date": communication.document_date,
        "received_on": communication.received_on,
        "sender_entity": str(communication.sender_entity_id or ""),
        "sender_contact": str(communication.sender_contact_id or ""),
        "primary_recipient": next((str(e.entity_id) for e in entities if e.is_primary), ""),
        "to_entities": [str(e.entity_id) for e in entities if e.role == "to" and not e.is_primary],
        "cc_entities": [str(e.entity_id) for e in entities if e.role == "cc"],
        "to_contacts": [str(c.contact_id) for c in contacts if c.role == "to"],
        "cc_contacts": [str(c.contact_id) for c in contacts if c.role == "cc"],
        "external_reference": communication.external_reference,
        "source_url": communication.source_url,
        "requires_response": communication.requires_response,
        "response_due_on": communication.response_due_on,
    }


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def edit(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, keep=communication)
    errors: list[str] = []
    if request.method == "POST":
        form = CommunicationForm(request.POST, editing=True, **choices)
        if form.is_valid():
            try:
                update_communication(
                    ctx, project, communication.pk, form.to_data(direction=communication.direction)
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Comunicación guardada.")
                return redirect("correspondence:detail", project.pk, communication.pk)
    else:
        form = CommunicationForm(initial=_initial(ctx, communication), editing=True, **choices)
    return _render(
        request,
        ctx,
        "suno/correspondence/edit.html",
        {**_context(ctx, project), "sub": "", "communication": communication, "form": form,
         "errors": errors},
    )  # fmt: skip


def _act(
    request: HttpRequest,
    project: Project,
    communication_id: UUID,
    action: Callable[[], object],
    success: str,
) -> HttpResponse:
    """Una acción del detalle: su mensaje y de vuelta al detalle. Un 403 o un 404 del servicio
    no se atrapan."""
    try:
        action()
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, success)
    return redirect("correspondence:detail", project.pk, communication_id)


@login_required(login_url="platform_login")
@require_POST
def link(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    number = request.POST.get("filing_number", "")
    return _act(
        request,
        project,
        communication_id,
        lambda: link_response(ctx, project, communication_id, number),
        "Respuesta ligada.",
    )


@login_required(login_url="platform_login")
@require_POST
def unlink(
    request: HttpRequest, project_id: UUID, communication_id: UUID, link_id: UUID
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    return _act(
        request,
        project,
        communication_id,
        lambda: unlink_response(ctx, project, link_id),
        "Vínculo quitado.",
    )


@login_required(login_url="platform_login")
@require_POST
def close(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    reason = request.POST.get("cierre-reason", "")
    return _act(
        request,
        project,
        communication_id,
        lambda: close_without_response(ctx, project, communication_id, reason),
        "Comunicación cerrada sin respuesta.",
    )


@login_required(login_url="platform_login")
@require_POST
def void(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    reason = request.POST.get("anulacion-reason", "")
    return _act(
        request,
        project,
        communication_id,
        lambda: void_communication(ctx, project, communication_id, reason),
        "Comunicación anulada.",
    )


@login_required(login_url="platform_login")
@require_POST
def original(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_communication(ctx, project, communication_id)
    if not can_update_correspondence(ctx, project):
        raise PermissionDenied
    form = UploadForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, "Elige el archivo original.")
        return redirect("correspondence:detail", project.pk, communication_id)
    upload = form.cleaned_data["archivo"]

    def store() -> object:
        staged = stage_original(upload, upload.name or "original")
        return attach_original(ctx, project, communication_id, staged.files)

    return _act(request, project, communication_id, store, "Original guardado.")


@login_required(login_url="platform_login")
@require_GET
def file(
    request: HttpRequest, project_id: UUID, communication_id: UUID, file_id: UUID
) -> HttpResponse:
    """URL prefirmada (como el soporte del libro de la 6a); `local://` se arma a mano."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    found = next(
        ((n, f) for n, f in _numbered(ctx, communication) if f.pk == file_id), None
    )
    if found is None:
        raise Http404
    url = download_url(ctx, project, communication, found[1], found[0])
    scheme = urlsplit(url).scheme
    if scheme == "local":
        response = HttpResponse(status=302)
        response["Location"] = url
        return response
    if scheme == "https" or (scheme == "http" and settings.DEBUG):
        return redirect(url)
    raise Http404
```

En `server/suno/correspondence/urls.py`, agregar:

```python
    path(C, views.detail, name="detail"),
    path(C + "editar/", views.edit, name="edit"),
    path(C + "ligar/", views.link, name="link"),
    path(C + "desligar/<uuid:link_id>/", views.unlink, name="unlink"),
    path(C + "cerrar/", views.close, name="close"),
    path(C + "anular/", views.void, name="void"),
    path(C + "original/", views.original, name="original"),
    path(C + "soportes/<uuid:file_id>/", views.file, name="file"),
```

- [ ] **Step 5: Plantillas**

`server/suno/core/templates/suno/correspondence/_field.html`:

```html
<label{% if wide %} class="co-wide"{% endif %}>{{ field.label }}{% if field.field.required %} *{% endif %}
  {{ field }}
  {% for error in field.errors %}<small class="pj-late" role="alert">{{ error }}</small>{% endfor %}
</label>
```

`server/suno/core/templates/suno/correspondence/_form.html` (la Task 18 agrega el enlace al directorio):

```html
{% for error in form.non_field_errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
{% for hidden in form.hidden_fields %}{{ hidden }}{% for error in hidden.errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}{% endfor %}
<fieldset>
  <legend>Comunicación</legend>
  <div class="co-grid">
    {% if form.direction %}<div class="co-wide"><span>Sentido *</span>{{ form.direction }}{% for error in form.direction.errors %}<small class="pj-late" role="alert">{{ error }}</small>{% endfor %}</div>{% endif %}
    {% include "suno/correspondence/_field.html" with field=form.type %}
    {% include "suno/correspondence/_field.html" with field=form.document_date %}
    {% include "suno/correspondence/_field.html" with field=form.received_on %}
    {% include "suno/correspondence/_field.html" with field=form.subject wide=True %}
    {% include "suno/correspondence/_field.html" with field=form.summary wide=True %}
    {% include "suno/correspondence/_field.html" with field=form.external_reference %}
    {% include "suno/correspondence/_field.html" with field=form.source_url %}
  </div>
</fieldset>
<fieldset>
  <legend>Partes</legend>
  <div class="co-grid">
    {% include "suno/correspondence/_field.html" with field=form.sender_entity %}
    {% include "suno/correspondence/_field.html" with field=form.sender_contact %}
    {% include "suno/correspondence/_field.html" with field=form.primary_recipient %}
    {% include "suno/correspondence/_field.html" with field=form.to_entities %}
    {% include "suno/correspondence/_field.html" with field=form.cc_entities %}
    {% include "suno/correspondence/_field.html" with field=form.to_contacts %}
    {% include "suno/correspondence/_field.html" with field=form.cc_contacts %}
  </div>
</fieldset>
<fieldset>
  <legend>Respuesta</legend>
  {% if term %}<p class="co-term">Plazo: {{ term.label }}</p>{% endif %}
  <div class="co-grid">
    <label class="co-check">{{ form.requires_response }} {{ form.requires_response.label }}</label>
    {% include "suno/correspondence/_field.html" with field=form.response_due_on %}
    {% if form.responds_to %}{% include "suno/correspondence/_field.html" with field=form.responds_to wide=True %}{% endif %}
  </div>
</fieldset>
```

`server/suno/core/templates/suno/correspondence/edit.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Editar {{ communication.filing_number }} · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="co-edit">
  <h2 id="co-edit">Editar {{ communication.filing_number }}</h2>
  <p class="cl-note">El radicado, el sentido ({{ communication.get_direction_display|lower }}) y la obra no se cambian. Los soportes no se reemplazan.</p>
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form">
    {% csrf_token %}
    {% include "suno/correspondence/_form.html" %}
    <p class="co-actions"><button class="button" type="submit">Guardar</button> <a class="text-link" href="{% url 'correspondence:detail' project.pk communication.pk %}">Cancelar</a></p>
  </form>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/detail.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{{ communication.filing_number }} · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="co-detail">
  <div class="cl-head">
    <h2 id="co-detail">{{ communication.filing_number }} <span class="co-state co-{{ state }}">{{ state_label }}</span></h2>
    {% if can_edit %}<a class="button secondary" href="{% url 'correspondence:edit' project.pk communication.pk %}">Editar</a>{% endif %}
  </div>
  <dl class="co-facts">
    <dt>Asunto</dt><dd>{{ communication.subject }}</dd>
    <dt>Sentido</dt><dd>{{ communication.get_direction_display }}{% if obligation %} · {{ obligation }}{% endif %}</dd>
    <dt>Tipo</dt><dd>{{ communication.type.name }}</dd>
    <dt>Fecha del documento</dt><dd>{{ communication.document_date|date:"d/m/Y" }}</dd>
    <dt>{% if communication.direction == "IN" %}Recibida{% else %}Enviada{% endif %}</dt><dd>{{ communication.received_on|date:"d/m/Y" }}</dd>
    {% if communication.sender_entity %}<dt>Remitente</dt><dd>{{ communication.sender_entity.name }}{% if communication.sender_contact %} · {{ communication.sender_contact.name }}{% endif %}</dd>{% endif %}
    <dt>Destinatarios</dt>
    <dd>{% for link in entities %}{{ link.entity.name }} ({% if link.is_primary %}principal{% else %}{{ link.get_role_display|lower }}{% endif %}){% if not forloop.last %}, {% endif %}{% empty %}—{% endfor %}{% if contacts %}<br>{% for link in contacts %}{{ link.contact.name }} ({{ link.get_role_display|lower }}){% if not forloop.last %}, {% endif %}{% endfor %}{% endif %}</dd>
    <dt>Referencia externa</dt><dd>{{ communication.external_reference|default:"—" }}</dd>
    <dt>Fecha límite</dt><dd>{% if communication.requires_response %}{{ communication.response_due_on|date:"d/m/Y" }}{% else %}No requiere respuesta{% endif %}</dd>
    {% if communication.source_url %}<dt>Webmail</dt><dd><a href="{{ communication.source_url }}" target="_blank" rel="noopener noreferrer">Abrir el correo</a></dd>{% endif %}
    <dt>Radicó</dt><dd>{{ communication.registered_by }} · {{ communication.registered_at|date:"d/m/Y H:i" }}</dd>
    {% if communication.closed_without_response_at %}<dt>Cerrada sin respuesta</dt><dd>{{ communication.closed_without_response_by }} · {{ communication.closed_without_response_at|date:"d/m/Y" }} · {{ communication.closed_without_response_reason }}</dd>{% endif %}
    {% if communication.voided_at %}<dt>Anulada</dt><dd>{{ communication.voided_by }} · {{ communication.voided_at|date:"d/m/Y" }} · {{ communication.void_reason }}</dd>{% endif %}
  </dl>
  {% if communication.summary %}<h3>Resumen</h3><p class="co-summary">{{ communication.summary }}</p>{% endif %}
</section>
<section class="cl-panel" aria-labelledby="co-files">
  <h2 id="co-files">Soportes</h2>
  {% if files %}
  <ul>{% for number, item in files %}<li><a href="{% url 'correspondence:file' project.pk communication.pk item.pk %}">{{ item.file_name }}</a> <small class="cl-note">({{ item.get_role_display|lower }}, {{ item.size|filesizeformat }})</small></li>{% endfor %}</ul>
  {% else %}<p class="cl-empty">Sin soportes.</p>{% endif %}
  {% if can_add_original %}
  <form method="post" enctype="multipart/form-data" action="{% url 'correspondence:original' project.pk communication.pk %}" class="co-form co-inline">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=upload_form.archivo %}
    <button class="button secondary" type="submit">Subir original</button>
  </form>
  {% endif %}
</section>
<section class="cl-panel" aria-labelledby="co-links">
  <h2 id="co-links">Respuestas</h2>
  <h3>Responde a</h3>
  {% if answers_to %}<ul>{% for item in answers_to %}<li><a href="{% url 'correspondence:detail' project.pk item.request.pk %}">{{ item.request.filing_number }}</a> · {{ item.request.subject }}{% if can_unlink %} <form method="post" action="{% url 'correspondence:unlink' project.pk communication.pk item.pk %}" class="co-inline-form">{% csrf_token %}<button class="text-link" type="submit">Quitar vínculo</button></form>{% endif %}</li>{% endfor %}</ul>{% else %}<p class="cl-empty">—</p>{% endif %}
  <h3>Respondida por</h3>
  {% if answered_by %}<ul>{% for item in answered_by %}<li><a href="{% url 'correspondence:detail' project.pk item.response.pk %}">{{ item.response.filing_number }}</a> · {{ item.response.received_on|date:"d/m/Y" }} · {{ item.response.subject }}{% if item.response.voided_at %} <small class="cl-note">(anulada)</small>{% endif %}{% if can_unlink %} <form method="post" action="{% url 'correspondence:unlink' project.pk communication.pk item.pk %}" class="co-inline-form">{% csrf_token %}<button class="text-link" type="submit">Quitar vínculo</button></form>{% endif %}</li>{% endfor %}</ul>{% else %}<p class="cl-empty">—</p>{% endif %}
  {% if can_link %}
  <form method="post" action="{% url 'correspondence:link' project.pk communication.pk %}" class="co-form co-inline">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=link_form.filing_number %}
    <button class="button secondary" type="submit">Ligar respuesta</button>
  </form>
  {% endif %}
</section>
{% if can_close or can_void %}
<section class="cl-panel" aria-labelledby="co-actions">
  <h2 id="co-actions">Acciones</h2>
  {% if can_close %}
  <form method="post" action="{% url 'correspondence:close' project.pk communication.pk %}" class="co-form">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=close_form.reason %}
    <p class="co-actions"><button class="button secondary" type="submit">Cerrar sin respuesta</button></p>
  </form>
  {% endif %}
  {% if can_void %}
  <form method="post" action="{% url 'correspondence:void' project.pk communication.pk %}" class="co-form">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=void_form.reason %}
    <p class="co-actions"><button class="button secondary" type="submit">Anular</button></p>
  </form>
  {% endif %}
</section>
{% endif %}
<section class="cl-panel" aria-labelledby="co-history">
  <h2 id="co-history">Historial</h2>
  {% if history %}
  <div class="pj-scroll">
    <table class="pj-table">
      <thead><tr><th scope="col">Fecha</th><th scope="col">Qué pasó</th><th scope="col">Quién</th><th scope="col">Detalle</th></tr></thead>
      <tbody>{% for event, label, text in history %}<tr><td>{{ event.created_at|date:"d/m/Y H:i" }}</td><td>{{ label }}</td><td class="pj-wrap">{{ event.actor|default:"Sistema" }}</td><td class="pj-wrap">{{ text }}</td></tr>{% endfor %}</tbody>
    </table>
  </div>
  {% else %}<p class="cl-empty">Sin eventos.</p>{% endif %}
</section>
{% endblock %}
```

En `list.html`, cambiar la celda del radicado por el enlace al detalle:

```html
          <td><a href="{% url 'correspondence:detail' project.pk row.pk %}">{{ row.filing_number }}</a></td>
```

Al final del bloque de correspondencia de `projects.css` (antes del `@media`):

```css
.co-inline-form { display: inline; }
```

- [ ] **Step 6: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views_detail.py suno/correspondence/tests/test_views.py`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add server/suno/correspondence server/suno/core/templates server/suno/core/static
git commit -m "feat(correspondencia): detalle con soportes, respuestas, acciones e historial, y edición

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 16: Nueva comunicación: subir el original o empezar en blanco, recalcular y radicar

**Files:**
- Create: `server/suno/correspondence/prefill.py`, `server/suno/core/templates/suno/correspondence/new.html`
- Modify: `server/suno/correspondence/views.py`, `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/_nav.html`, `server/suno/core/templates/suno/correspondence/list.html`
- Test: `server/suno/correspondence/tests/test_views_new.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_views_new.py`:

```python
"""Nueva comunicación (spec 3 y 5.2, ⚑D8, ⚑D11, ⚑D12): subir, prellenar, recalcular y radicar."""

from __future__ import annotations

import re
import tempfile
import unittest
from typing import Any
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.models import Communication, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import PDF, TODAY, corr_world, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

TOKEN = re.compile(r'name="token" value="([^"]+)"')


@skip_without_db
class NewCommunicationTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()
        self.url = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/nueva/"
        self.client.force_login(self.w.contributor)

    def blank_token(self) -> str:
        found = TOKEN.search(self.client.get(self.url + "?blanco=1").content.decode())
        self.assertIsNotNone(found)
        return found.group(1) if found else ""

    def post(self, action: str, **overrides: Any) -> Any:
        values: dict[str, Any] = {
            "accion": action,
            "token": self.blank_token(),
            "direction": "IN",
            "type": str(self.w.oficio.pk),
            "subject": "Solicitud de información",
            "document_date": "2026-03-20",
            "received_on": "2026-03-20",
            "sender_entity": str(self.w.supervisor.pk),
            "sender_contact": str(self.w.ana.pk),
        }
        values.update(overrides)
        return self.client.post(self.url, {k: v for k, v in values.items() if v is not None})

    def test_the_start_page(self) -> None:
        page = self.client.get(self.url)
        self.assertContains(page, 'name="archivo"', html=False)
        self.assertContains(page, "Empezar en blanco")
        blank = self.client.get(self.url + "?blanco=1")
        self.assertContains(blank, 'value="2026-03-20"', html=False)
        listing = self.client.get(f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/")
        self.assertContains(listing, "Nueva comunicación")
        self.client.force_login(self.w.viewer)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_radicar_without_a_proposal_shows_the_date_first(self) -> None:
        """⚑D11: la fecha límite no se había calculado; no se radica sin que el usuario la vea."""
        page = self.post("radicar")
        self.assertEqual(Communication.objects.count(), 0)
        self.assertContains(page, "Revisa la fecha límite recalculada")
        self.assertContains(page, 'name="response_due_on" value="2026-04-08"', html=False)
        self.assertContains(page, "10 días hábiles — plazo de la organización")

    def test_recalculate_then_file(self) -> None:
        page = self.post("recalcular")
        self.assertContains(page, "10 días hábiles — plazo de la organización")
        token = TOKEN.search(page.content.decode())
        response = self.post(
            "radicar",
            token=token.group(1) if token else "",
            requires_response="on",
            response_due_on="2026-04-08",
            proposed_requires="1",
            proposed_due="2026-04-08",
        )
        found = Communication.objects.get()
        self.assertRedirects(
            response,
            f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/{found.pk}/",
            fetch_redirect_response=False,
        )
        self.assertEqual(found.filing_number, "OB-1-E-2026-0001")
        self.assertIn("OB-1-E-2026-0001", self.client.get(response["Location"]).content.decode())

    def test_an_edited_date_survives_a_recalculation(self) -> None:
        page = self.post("recalcular", requires_response="on", response_due_on="2026-04-30",
                         proposed_requires="1", proposed_due="2026-04-08")  # fmt: skip
        self.assertContains(page, 'name="response_due_on" value="2026-04-30"', html=False)

    def test_errors_keep_the_form(self) -> None:
        page = self.post("radicar", subject="", requires_response="on",
                         response_due_on="2026-04-08", proposed_requires="1",
                         proposed_due="2026-04-08")  # fmt: skip
        self.assertEqual(page.status_code, 200)
        self.assertFalse(Communication.objects.exists())

    def test_upload_an_eml_prefills_the_form(self) -> None:
        register(self.w, token=None)  # ocupa el 0001 con otro correo
        Communication.objects.update(message_id="<abc123@interventoria.com>")
        upload = SimpleUploadedFile("correo.eml", sample_eml())
        page = self.client.post(self.url, {"accion": "subir", "archivo": upload})
        body = page.content.decode()
        self.assertIn('value="Solicitud de información"', body)
        self.assertIn(f'<option value="{self.w.supervisor.pk}" selected>', body)
        self.assertIn(f'<option value="{self.w.ana.pk}" selected>', body)
        self.assertIn('value="2026-03-17"', body)  # la fecha del correo
        self.assertIn("Este correo ya está radicado como OB-1-E-2026-0001", body)
        self.assertIn("correo.eml, oficio.pdf", body)

    def test_upload_and_file_keeps_the_original_and_attachments(self) -> None:
        upload = SimpleUploadedFile("correo.eml", sample_eml())
        page = self.client.post(self.url, {"accion": "subir", "archivo": upload})
        token = TOKEN.search(page.content.decode())
        self.post(
            "radicar",
            token=token.group(1) if token else "",
            document_date="2026-03-17",
            received_on="2026-03-17",
            requires_response="on",
            response_due_on="2026-04-01",
            proposed_requires="1",
            proposed_due="2026-04-01",
        )
        found = Communication.objects.get()
        self.assertEqual(found.response_due_on.isoformat() if found.response_due_on else "", "2026-04-01")
        self.assertEqual(CommunicationFile.objects.filter(communication=found).count(), 2)

    def test_a_bad_file_is_explained(self) -> None:
        upload = SimpleUploadedFile("foto.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 8)
        page = self.client.post(self.url, {"accion": "subir", "archivo": upload})
        self.assertContains(page, "El original debe ser un correo (.eml o .msg) o un PDF.")
        pdf = SimpleUploadedFile("oficio.pdf", PDF)
        self.assertContains(self.client.post(self.url, {"accion": "subir", "archivo": pdf}), "oficio.pdf")

    def test_a_double_submit_is_rejected(self) -> None:
        token = self.blank_token()
        values = {"token": token, "requires_response": "on", "response_due_on": "2026-04-08",
                  "proposed_requires": "1", "proposed_due": "2026-04-08"}  # fmt: skip
        self.post("radicar", **values)
        page = self.post("radicar", **values)
        self.assertContains(page, "ya se radicó")
        self.assertEqual(Communication.objects.count(), 1)
```

Las cuentas: el correo de `sample_eml` es del 17/03/2026 (martes); 10 días hábiles: 18, 19, 20, (23 festivo), 24, 25, 26, 27, 30, 31 de marzo y 1 de abril → **01/04/2026**. Si la propuesta difiriera, el radicar devolvería el aviso de ⚑D11 y la prueba fallaría con `Communication.DoesNotExist`.

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views_new.py`
Expected: FAIL (404).

- [ ] **Step 3: Prellenado desde el correo**

`server/suno/correspondence/prefill.py`:

```python
"""Prellenado del formulario desde un `.eml` (spec 3.4). Todo es sugerencia: el usuario
confirma antes de radicar."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from django.db.models import QuerySet

from suno.core.context import RequestContext
from suno.core.models import Project

from .directory import Match, match_addresses
from .eml import Address
from .files import Staged
from .queries import duplicate_message
from .states import INBOUND

__all__ = ["prefill"]


def _parties(
    matches: Mapping[str, Match], addresses: Iterable[Address], skip: str | None
) -> tuple[list[str], list[str]]:
    entities: list[str] = []
    contacts: list[str] = []
    for address in addresses:
        match = matches.get(address.email)
        if match is None or match.entity is None:
            continue
        entity = str(match.entity.pk)
        if entity != skip and entity not in entities:
            entities.append(entity)
        if match.contact is not None and str(match.contact.pk) not in contacts:
            contacts.append(str(match.contact.pk))
    return entities, contacts


def prefill(
    ctx: RequestContext, staged: Staged, projects: QuerySet[Project]
) -> tuple[dict[str, Any], list[str]]:
    """(valores iniciales del formulario, avisos). Si el remitente es del directorio, la
    comunicación es entrante; si no, se pregunta (spec 3.4)."""
    parsed = staged.parsed
    if parsed is None:
        return {}, []
    matches = match_addresses(
        ctx, [parsed.sender.email, *(a.email for a in parsed.to), *(a.email for a in parsed.cc)]
    )
    initial: dict[str, Any] = {
        "subject": parsed.subject,
        "summary": parsed.body,
        "document_date": parsed.sent_on,
        "received_on": parsed.sent_on,
    }
    notes: list[str] = []
    sender = matches.get(parsed.sender.email)
    sender_entity: str | None = None
    if sender is not None and sender.entity is not None:
        sender_entity = str(sender.entity.pk)
        initial["direction"] = INBOUND
        initial["sender_entity"] = sender_entity
        if sender.contact is not None:
            initial["sender_contact"] = str(sender.contact.pk)
    else:
        notes.append(
            f"El remitente {parsed.sender.email} no está en el directorio: elige el sentido y "
            "las partes."
        )
    to_entities, to_contacts = _parties(matches, parsed.to, sender_entity)
    cc_entities, cc_contacts = _parties(matches, parsed.cc, sender_entity)
    if sender_entity is None and to_entities:
        initial["primary_recipient"] = to_entities.pop(0)
    initial["to_entities"] = to_entities
    initial["cc_entities"] = [e for e in cc_entities if e not in to_entities]
    initial["to_contacts"] = to_contacts
    initial["cc_contacts"] = [c for c in cc_contacts if c not in to_contacts]
    duplicate = duplicate_message(ctx, parsed.message_id, projects)
    if duplicate is not None:
        notes.append(f"Este correo ya está radicado como {duplicate.filing_number}.")
    return initial, notes
```

- [ ] **Step 4: La vista**

En `server/suno/correspondence/views.py`, agregar a los imports `from collections.abc import Mapping` y lo que falte de esta lista (varios ya los trajo la Task 15; `ruff check --fix` ordena y une los `from` repetidos):

```python
from collections.abc import Mapping

from .access import get_correspondence_project, readable_projects
from .catalog import resolve_term
from .common import CorrespondenceRejected
from .deadlines import ResolvedTerm
from .files import load_upload, sign_upload, stage_original
from .forms import CommunicationForm, UploadForm
from .prefill import prefill
from .queries import PAGE_SIZE, RegisterFilters, counterpart, dashboard, recipients_of, register_rows
from .services import register_communication
from .states import INBOUND, OUTBOUND, STATE_LABELS
```

y al final:

```python
NEW_TEMPLATE = "suno/correspondence/new.html"
RECALCULATED = "Revisa la fecha límite recalculada y radica de nuevo."


def _proposal(ctx: RequestContext, project: Project, values: Mapping[str, Any]) -> ResolvedTerm | None:
    """El plazo que aplica a lo que trae el formulario, si ya hay sentido, tipo y fecha."""
    direction = values.get("direction")
    type_id = values.get("type")
    received = values.get("received_on")
    if direction not in (INBOUND, OUTBOUND) or not type_id or received is None:
        return None
    kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
    if kind is None:
        return None
    entity_id = values.get("sender_entity") if direction == INBOUND else values.get("primary_recipient")
    entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id).first() if entity_id else None
    return resolve_term(ctx, project, kind, str(direction), entity)


def _recalculated(form: CommunicationForm, term: ResolvedTerm | None) -> tuple[dict[str, Any], bool]:
    """⚑D11: valores para volver a pintar el formulario. Lo no editado a mano (igual a la
    última propuesta) toma la propuesta nueva. Devuelve también si algo cambió."""
    values = form.cleaned_data
    initial = {name: values[name] for name in form.fields if name in values}
    if term is None:
        return initial, False
    received = values.get("received_on")
    proposed = values.get("proposed_requires") or ""
    requires_now = bool(values.get("requires_response"))
    requires_edited = proposed != "" and requires_now != (proposed == "1")
    new_requires = requires_now if requires_edited else term.requires_response
    proposal_due = term.due(received) if received is not None else None
    new_due = proposal_due if new_requires else None
    due_edited = values.get("response_due_on") != values.get("proposed_due")
    changed = False
    if not requires_edited and requires_now != new_requires:
        initial["requires_response"] = new_requires
        changed = True
    if not due_edited and values.get("response_due_on") != new_due:
        initial["response_due_on"] = new_due
        changed = True
    initial["proposed_requires"] = "1" if term.requires_response else "0"
    initial["proposed_due"] = proposal_due
    return initial, changed


def _staged_names(ctx: RequestContext, project: Project, token: str | None) -> list[str]:
    if not token:
        return []
    try:
        return [item.name for item in load_upload(ctx, project, token).files]
    except CorrespondenceRejected:
        return []


def _new_form(
    request: HttpRequest,
    ctx: RequestContext,
    project: Project,
    form: CommunicationForm,
    **extra: Any,
) -> HttpResponse:
    token = form["token"].value() if "token" in form.fields else None
    return _render(
        request,
        ctx,
        NEW_TEMPLATE,
        {
            **_context(ctx, project),
            "sub": "new",
            "form": form,
            "staged": extra.pop("staged", None) or _staged_names(ctx, project, token),
            **extra,
        },
    )


def _uploaded(
    request: HttpRequest, ctx: RequestContext, project: Project, choices: dict[str, Any]
) -> HttpResponse:
    upload_form = UploadForm(request.POST, request.FILES)
    page = {**_context(ctx, project), "sub": "new", "upload_form": upload_form}
    if not upload_form.is_valid():
        return _render(request, ctx, NEW_TEMPLATE, page)
    upload = upload_form.cleaned_data["archivo"]
    try:
        staged = stage_original(upload, upload.name or "original")
    except CorrespondenceRejected as exc:
        return _render(request, ctx, NEW_TEMPLATE, {**page, "errors": exc.errors})
    initial, notes = prefill(ctx, staged, readable_projects(ctx))
    today = timezone.localdate()
    initial.setdefault("document_date", today)
    initial.setdefault("received_on", today)
    message_id = staged.parsed.message_id if staged.parsed is not None else ""
    initial["token"] = sign_upload(ctx, project, staged.files, message_id=message_id)
    form = CommunicationForm(initial=initial, **choices)
    return _new_form(
        request, ctx, project, form, notes=notes, staged=[item.name for item in staged.files]
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_create_correspondence(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx)
    if request.method == "GET":
        if request.GET.get("blanco") != "1":
            return _render(
                request,
                ctx,
                NEW_TEMPLATE,
                {**_context(ctx, project), "sub": "new", "upload_form": UploadForm()},
            )
        today = timezone.localdate()
        initial = {"token": sign_upload(ctx, project), "document_date": today, "received_on": today}
        return _new_form(request, ctx, project, CommunicationForm(initial=initial, **choices))
    action = request.POST.get("accion", "")
    if action == "subir":
        return _uploaded(request, ctx, project, choices)
    form = CommunicationForm(request.POST, **choices)
    valid = form.is_valid()
    term = _proposal(ctx, project, form.cleaned_data)
    initial, changed = _recalculated(form, term)
    if action == "recalcular" or (valid and changed):
        again = CommunicationForm(initial=initial, **choices)
        notice = "" if action == "recalcular" else RECALCULATED
        return _new_form(request, ctx, project, again, term=term, notice=notice)
    if not valid:
        return _new_form(request, ctx, project, form, term=term)
    try:
        communication = register_communication(
            ctx, project, form.to_data(), form.cleaned_data["token"]
        )
    except CorrespondenceRejected as exc:
        return _new_form(request, ctx, project, form, term=term, errors=exc.errors)
    messages.success(request, f"Comunicación radicada con el número {communication.filing_number}.")
    return redirect("correspondence:detail", project.pk, communication.pk)
```

En `server/suno/correspondence/urls.py`, agregar:

```python
    path("nueva/", views.new, name="new"),
```

- [ ] **Step 5: Plantillas y enlaces**

`server/suno/core/templates/suno/correspondence/new.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Nueva comunicación · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="co-new">
  <h2 id="co-new">Nueva comunicación</h2>
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  {% if upload_form %}
  <form method="post" enctype="multipart/form-data" class="co-form">
    {% csrf_token %}
    <input type="hidden" name="accion" value="subir">
    <div class="co-grid">{% include "suno/correspondence/_field.html" with field=upload_form.archivo wide=True %}</div>
    <p class="cl-note">Del .eml se toman el remitente, los destinatarios, el asunto, la fecha, el cuerpo y los adjuntos; el .msg y el PDF se guardan como original y los datos se escriben a mano.</p>
    <p class="co-actions"><button class="button" type="submit">Subir y continuar</button> <a class="text-link" href="?blanco=1">Empezar en blanco</a></p>
  </form>
  {% else %}
  {% for note in notes %}<p class="cl-warn">{{ note }}</p>{% endfor %}
  {% if notice %}<p class="cl-warn" role="status">{{ notice }}</p>{% endif %}
  {% if staged %}<p class="cl-note">Soportes: {{ staged|join:", " }}</p>{% endif %}
  <form method="post" class="co-form">
    {% csrf_token %}
    {% include "suno/correspondence/_form.html" %}
    <p class="co-actions">
      <button class="button secondary" type="submit" name="accion" value="recalcular">Recalcular plazo</button>
      <button class="button" type="submit" name="accion" value="radicar">Radicar</button>
    </p>
  </form>
  {% endif %}
</section>
{% endblock %}
```

En `_nav.html`, después del enlace "Tablero y registro":

```html
  {% if can_create_correspondence %}<a href="{% url 'correspondence:new' project.pk %}" {% if sub == "new" %}aria-current="page"{% endif %}>Nueva comunicación</a>{% endif %}
```

En `list.html`, dentro del `cl-head` del tablero, después del `<h2>`:

```html
    {% if can_create_correspondence %}<a class="button" href="{% url 'correspondence:new' project.pk %}">Nueva comunicación</a>{% endif %}
```

- [ ] **Step 6: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views_new.py suno/correspondence/tests/test_views.py`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add server/suno/correspondence server/suno/core/templates
git commit -m "feat(correspondencia): nueva comunicación desde .eml, .msg, PDF o en blanco, con recálculo del plazo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 17: Configuración de la obra: prefijo y plazos

**Files:**
- Create: `server/suno/core/templates/suno/correspondence/settings.html`
- Modify: `server/suno/correspondence/deadlines.py`, `server/suno/correspondence/forms.py`, `server/suno/correspondence/views.py`, `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/_nav.html`
- Test: `server/suno/correspondence/tests/test_deadlines.py`, `server/suno/correspondence/tests/test_views_settings.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

Al final de `server/suno/correspondence/tests/test_deadlines.py` (importar `term_text` de `suno.correspondence.deadlines`):

```python
class TermTextTests(SimpleTestCase):
    def test_words(self) -> None:
        self.assertEqual(term_text(True, 10, BUSINESS), "10 días hábiles")
        self.assertEqual(term_text(True, 1, CALENDAR), "1 día calendario")
        self.assertEqual(term_text(True, None, BUSINESS), "Sin plazo")
        self.assertEqual(term_text(False, None, None), "No requiere respuesta")
```

`server/suno/correspondence/tests/test_views_settings.py`:

```python
"""Configuración de correspondencia de la obra (spec 1.3 y 5.6): prefijo y plazos."""

from __future__ import annotations

import unittest
from unittest import mock

from django.test import TestCase

from suno.core.models import Project, ProjectCommunicationTerm
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SettingsPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.url = self.root + "configuracion/"
        self.client.force_login(self.w.admin)

    def row(self, action: str, **values: object) -> dict[str, object]:
        prefix = str(self.w.oficio.pk)
        data: dict[str, object] = {"accion": action, "fila": prefix, f"{prefix}-type_id": prefix}
        data.update({f"{prefix}-{key}": value for key, value in values.items()})
        return data

    def test_the_page(self) -> None:
        page = self.client.get(self.url)
        for text in ("Prefijo del radicado", 'value="OB-1"', "Plazos de la obra", "Oficio",
                     "10 días hábiles", "No requiere respuesta"):  # fmt: skip
            with self.subTest(text=text):
                self.assertContains(page, text, html=False)
        self.assertContains(self.client.get(self.root), 'href="' + self.url + '"', html=False)

    def test_prefix(self) -> None:
        self.client.post(self.url, {"accion": "prefijo", "prefix": "int-7"})
        self.assertEqual(Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "INT-7")
        register(self.w)
        page = self.client.post(self.url, {"accion": "prefijo", "prefix": "ZZ"}, follow=True)
        self.assertContains(page, "quedó fijo")
        self.assertEqual(Project.objects.get(pk=self.w.project.pk).correspondence_prefix, "INT-7")

    def test_set_and_clear_a_term(self) -> None:
        page = self.client.post(
            self.url, self.row("plazo", requires_response="on", days="5", kind="calendar"), follow=True
        )
        self.assertContains(page, "5 días calendario")
        self.assertTrue(ProjectCommunicationTerm.objects.filter(project=self.w.project).exists())
        page = self.client.post(
            self.url, self.row("plazo", days="5", kind="calendar"), follow=True
        )  # sin "requiere respuesta": los días se descartan
        term = ProjectCommunicationTerm.objects.get(project=self.w.project)
        self.assertEqual((term.requires_response, term.response_days), (False, None))
        self.client.post(self.url, self.row("quitar", kind="business"))
        self.assertFalse(ProjectCommunicationTerm.objects.exists())

    def test_only_the_manager(self) -> None:
        self.client.force_login(self.w.contributor)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertNotContains(self.client.get(self.root), "Configuración")
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views_settings.py suno/correspondence/tests/test_deadlines.py`
Expected: FAIL (`ImportError: cannot import name 'term_text'` y 404).

- [ ] **Step 3: Implementar**

Al final de `server/suno/correspondence/deadlines.py` (y `"term_text"` en `__all__`):

```python
def term_text(requires_response: bool, days: int | None, kind: str | None) -> str:
    """Un plazo en palabras: "10 días hábiles", "No requiere respuesta" o "Sin plazo"."""
    if not requires_response:
        return "No requiere respuesta"
    if days is None or kind not in KIND_LABELS:
        return "Sin plazo"
    return f"{days} {'día' if days == 1 else 'días'} {KIND_LABELS[str(kind)]}"
```

En `server/suno/correspondence/forms.py`, agregar `DayKind` al import de `suno.core.models` y al final:

```python
class PrefixForm(forms.Form):
    prefix = forms.CharField(label="Prefijo del radicado", max_length=20)


class TermForm(forms.Form):
    type_id = forms.UUIDField(widget=forms.HiddenInput)
    requires_response = forms.BooleanField(label="Requiere respuesta", required=False)
    days = forms.IntegerField(label="Días", required=False, min_value=1, max_value=120)
    kind = forms.ChoiceField(label="Clase", choices=DayKind.choices)
```

En `server/suno/correspondence/views.py`, agregar a los imports `ProjectCommunicationTerm` (de `suno.core.models`), `from .catalog import clear_project_term, effective_prefix, set_prefix, set_project_term` (junto a `resolve_term`), `from .deadlines import ResolvedTerm, term_text` y `PrefixForm, TermForm` al import de `.forms`; y al final:

```python
def _save_settings(request: HttpRequest, ctx: RequestContext, project: Project) -> None:
    action = request.POST.get("accion", "")
    try:
        if action == "prefijo":
            set_prefix(ctx, project, request.POST.get("prefix", ""))
            messages.success(request, "Prefijo guardado.")
            return
        if action not in ("plazo", "quitar"):
            return
        form = TermForm(request.POST, prefix=request.POST.get("fila", ""))
        if not form.is_valid():
            messages.error(request, "Revisa el plazo: los días van de 1 a 120.")
            return
        values = form.cleaned_data
        if action == "quitar":
            clear_project_term(ctx, project, values["type_id"])
            messages.success(request, "La obra usa el plazo de la organización.")
            return
        requires = bool(values["requires_response"])
        set_project_term(
            ctx,
            project,
            values["type_id"],
            requires_response=requires,
            days=values["days"] if requires else None,
            kind=values["kind"],
        )
        messages.success(request, "Plazo de la obra guardado.")
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def settings_page(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    if request.method == "POST":
        _save_settings(request, ctx, project)
        return redirect("correspondence:settings", project.pk)
    project.refresh_from_db(fields=["correspondence_prefix"])
    terms = {
        term.type_id: term
        for term in scoped_qs(ctx, ProjectCommunicationTerm).filter(project=project)
    }
    rows = []
    for kind in scoped_qs(ctx, CommunicationType).filter(is_active=True).order_by("name"):
        term = terms.get(kind.pk)
        source: Any = term if term is not None else kind
        rows.append(
            {
                "type": kind,
                "organization": term_text(
                    kind.requires_response, kind.response_days, kind.response_day_kind
                ),
                "project": (
                    term_text(term.requires_response, term.response_days, term.response_day_kind)
                    if term is not None
                    else ""
                ),
                "custom": term is not None,
                "form": TermForm(
                    prefix=str(kind.pk),
                    initial={
                        "type_id": kind.pk,
                        "requires_response": source.requires_response,
                        "days": source.response_days,
                        "kind": source.response_day_kind,
                    },
                ),
            }
        )
    prefix = effective_prefix(project)
    return _render(
        request,
        ctx,
        "suno/correspondence/settings.html",
        {
            **_context(ctx, project),
            "sub": "settings",
            "rows": rows,
            "prefix": prefix,
            "prefix_fixed": scoped_qs(ctx, Communication).filter(project=project).exists(),
            "prefix_form": PrefixForm(initial={"prefix": prefix}),
        },
    )
```

En `server/suno/correspondence/urls.py`, agregar:

```python
    path("configuracion/", views.settings_page, name="settings"),
```

En `_nav.html`, después del enlace "Nueva comunicación":

```html
  {% if can_manage_terms %}<a href="{% url 'correspondence:settings' project.pk %}" {% if sub == "settings" %}aria-current="page"{% endif %}>Configuración</a>{% endif %}
```

`server/suno/core/templates/suno/correspondence/settings.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Configuración de correspondencia · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="co-prefix">
  <h2 id="co-prefix">Prefijo del radicado</h2>
  {% if prefix_fixed %}
  <p>Prefijo: <strong>{{ prefix }}</strong>. La obra ya tiene comunicaciones: el prefijo quedó fijo para que los radicados no cambien.</p>
  {% else %}
  <form method="post" class="co-form co-inline">
    {% csrf_token %}
    <input type="hidden" name="accion" value="prefijo">
    {% include "suno/correspondence/_field.html" with field=prefix_form.prefix %}
    <button class="button" type="submit">Guardar prefijo</button>
  </form>
  <p class="cl-note">Los radicados serán {{ prefix }}-E-AAAA-0001 (entrantes) y {{ prefix }}-S-AAAA-0001 (salientes). Letras sin tilde, números y guiones; queda fijo con la primera comunicación.</p>
  {% endif %}
</section>
<section class="cl-panel" aria-labelledby="co-terms">
  <h2 id="co-terms">Plazos de la obra</h2>
  <p class="cl-note">Un plazo de la obra reemplaza el de la organización para ese tipo; el de una entidad del directorio gana sobre ambos. Cambiar un plazo no toca las fechas límite ya radicadas.</p>
  <div class="pj-scroll">
    <table class="pj-table">
      <thead><tr><th scope="col">Tipo</th><th scope="col">Organización</th><th scope="col">Obra</th><th scope="col">Cambiar en la obra</th></tr></thead>
      <tbody>
      {% for row in rows %}
        <tr>
          <td>{{ row.type.name }}</td>
          <td>{{ row.organization }}</td>
          <td>{{ row.project|default:"—" }}</td>
          <td>
            <form method="post" class="co-form co-inline">
              {% csrf_token %}
              <input type="hidden" name="fila" value="{{ row.form.prefix }}">
              {{ row.form.type_id }}
              <label class="co-check">{{ row.form.requires_response }} Requiere respuesta</label>
              <label>Días {{ row.form.days }}</label>
              <label>Clase {{ row.form.kind }}</label>
              <button class="button secondary" type="submit" name="accion" value="plazo">Guardar</button>
              {% if row.custom %}<button class="text-link" type="submit" name="accion" value="quitar">Usar el de la organización</button>{% endif %}
            </form>
          </td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
</section>
{% endblock %}
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_views_settings.py suno/correspondence/tests/test_deadlines.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/correspondence server/suno/core/templates
git commit -m "feat(correspondencia): configuración de la obra con prefijo del radicado y plazos por tipo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 18: Directorio y tipos de la organización

**Files:**
- Create: `server/suno/correspondence/org_views.py`, `server/suno/correspondence/org_urls.py`, `server/suno/core/templates/suno/correspondence/{_org_nav,directory,entity,entity_form,contact_form,types,type_form}.html`
- Modify: `server/suno/correspondence/forms.py`, `server/config/urls.py`, `server/suno/core/templates/suno/_sidebar.html`, `server/suno/core/static/suno/brand/icons.svg`, `server/suno/core/templates/suno/correspondence/{_nav,_form}.html`
- Test: `server/suno/correspondence/tests/test_org_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_org_views.py`:

```python
"""Directorio y tipos de la organización (spec 5.4, 5.5 y 5.7)."""

from __future__ import annotations

import unittest
from unittest import mock

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import CommunicationType, CorrespondenceContact, CorrespondenceEntity, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, data, grant_correspondence, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROOT = "/plataforma/correspondencia/"


@skip_without_db
class DirectoryTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.client.force_login(self.w.contributor)

    def test_list_and_sidebar(self) -> None:
        page = self.client.get(ROOT)
        self.assertContains(page, f'href="{ROOT}"')  # enlace de la barra lateral
        self.assertContains(page, "Interventoría XYZ")
        self.assertContains(page, "interventoria.com")
        self.assertNotContains(self.client.get(ROOT + "?texto=concretos"), "Interventoría XYZ")
        outsider = make_user(self.w.org, username="sin-seccion", role=Role.VIEWER)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(ROOT).status_code, 404)
        self.assertNotContains(self.client.get("/plataforma/proyectos/"), f'href="{ROOT}"')

    def test_the_contributor_creates_an_entity_without_terms(self) -> None:
        page = self.client.get(ROOT + "entidades/nueva/")
        self.assertNotContains(page, "Plazo para responderle")
        response = self.client.post(
            ROOT + "entidades/nueva/",
            {"name": "Alcaldía", "role": "authority", "email_domains": "alcaldia.gov.co"},
        )
        entity = CorrespondenceEntity.objects.get(name="Alcaldía")
        self.assertRedirects(response, f"{ROOT}entidades/{entity.pk}/", fetch_redirect_response=False)
        self.assertEqual(entity.email_domains, ["alcaldia.gov.co"])
        self.assertEqual(self.client.get(f"{ROOT}entidades/{entity.pk}/editar/").status_code, 403)

    def test_errors_are_shown(self) -> None:
        page = self.client.post(
            ROOT + "entidades/nueva/", {"name": "X", "role": "other", "email_domains": "gmail.com"}
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, "es un correo público")

    def test_the_manager_sets_entity_terms(self) -> None:
        self.client.force_login(self.w.admin)
        url = f"{ROOT}entidades/{self.w.supervisor.pk}/editar/"
        self.assertContains(self.client.get(url), "Plazo para responderle")
        self.client.post(url, {
            "name": "Interventoría XYZ", "role": "supervisor", "email_domains": "interventoria.com",
            "inbound_days": "5", "inbound_kind": "calendar", "outbound_kind": "business",
            "is_active": "on",
        })  # fmt: skip
        entity = CorrespondenceEntity.objects.get(pk=self.w.supervisor.pk)
        self.assertEqual((entity.inbound_response_days, entity.inbound_day_kind), (5, "calendar"))
        self.assertIsNone(entity.outbound_response_days)

    def test_entity_page_with_its_communications(self) -> None:
        register(self.w, data(self.w, subject="En la obra"))
        register(self.w, data(self.w, subject="En la otra obra"), project=self.w.other_project)
        grant_correspondence(self.w, self.w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[self.w.project])  # fmt: skip
        page = self.client.get(f"{ROOT}entidades/{self.w.supervisor.pk}/")
        self.assertContains(page, "Ana Pérez")
        self.assertContains(page, "En la obra")
        self.assertNotContains(page, "En la otra obra")
        self.assertContains(page, "OB-1-E-2026-0001")

    def test_contacts(self) -> None:
        url = f"{ROOT}entidades/{self.w.supplier.pk}/contactos/nuevo/"
        self.client.post(url, {"entity": str(self.w.supplier.pk), "name": "Luis", "email": "LUIS@concretos.co"})
        self.assertEqual(CorrespondenceContact.objects.get(name="Luis").email, "luis@concretos.co")
        edit = f"{ROOT}contactos/{self.w.ana.pk}/editar/"
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.client.force_login(self.w.admin)
        self.client.post(edit, {"entity": str(self.w.supervisor.pk), "name": "Ana Pérez",
                                "email": "ana@interventoria.com"})  # fmt: skip
        self.assertFalse(CorrespondenceContact.objects.get(pk=self.w.ana.pk).is_active)


@skip_without_db
class TypeTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_list_and_manage(self) -> None:
        self.client.force_login(self.w.contributor)
        page = self.client.get(ROOT + "tipos/")
        self.assertContains(page, "Derecho de petición")
        self.assertContains(page, "15 días hábiles")
        self.assertNotContains(page, "Nuevo tipo")
        self.assertEqual(self.client.get(ROOT + "tipos/nuevo/").status_code, 403)
        self.client.force_login(self.w.admin)
        self.client.post(ROOT + "tipos/nuevo/", {"name": "Circular", "requires_response": "on",
                                                 "response_days": "3",
                                                 "response_day_kind": "calendar"})  # fmt: skip
        kind = CommunicationType.objects.get(org=self.w.org, name="Circular")
        self.assertEqual((kind.response_days, kind.response_day_kind), (3, "calendar"))
        self.client.post(
            f"{ROOT}tipos/{kind.pk}/editar/", {"name": "Circular", "response_day_kind": "business"}
        )
        kind.refresh_from_db()
        self.assertEqual((kind.requires_response, kind.response_days, kind.is_active),
                         (False, None, False))  # fmt: skip
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_org_views.py`
Expected: FAIL (404).

- [ ] **Step 3: Formularios**

En `server/suno/correspondence/forms.py`, agregar `EntityRole` al import de `suno.core.models`, y los imports `from .catalog import TypeData` y `from .directory import ContactData, EntityData, parse_domains`; y al final:

```python
TERM_FIELDS = ("inbound_days", "inbound_kind", "outbound_days", "outbound_kind")


class EntityForm(forms.Form):
    name = forms.CharField(label="Nombre", max_length=200)
    role = forms.ChoiceField(label="Tipo", choices=EntityRole.choices)
    tax_id = forms.CharField(label="NIT", max_length=40, required=False)
    email_domains = forms.CharField(
        label="Dominios de correo (separados por comas)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    inbound_days = forms.IntegerField(
        label="Plazo para responderle (días)", required=False, min_value=1, max_value=120
    )
    inbound_kind = forms.ChoiceField(label="Clase", choices=DayKind.choices, required=False)
    outbound_days = forms.IntegerField(
        label="Plazo en que nos responde (días)", required=False, min_value=1, max_value=120
    )
    outbound_kind = forms.ChoiceField(label="Clase", choices=DayKind.choices, required=False)
    is_active = forms.BooleanField(label="Activa", required=False)

    def __init__(self, *args: Any, can_set_terms: bool, editing: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not can_set_terms:
            for name in TERM_FIELDS:
                del self.fields[name]
        if not editing:
            del self.fields["is_active"]

    def to_data(self) -> EntityData:
        values = self.cleaned_data
        return EntityData(
            name=values["name"],
            role=values["role"],
            tax_id=values.get("tax_id") or "",
            email_domains=parse_domains(values.get("email_domains") or ""),
            inbound_days=values.get("inbound_days"),
            inbound_kind=values.get("inbound_kind") or None,
            outbound_days=values.get("outbound_days"),
            outbound_kind=values.get("outbound_kind") or None,
            is_active=bool(values["is_active"]) if "is_active" in self.fields else True,
        )


class ContactForm(forms.Form):
    entity = forms.ChoiceField(label="Entidad")
    name = forms.CharField(label="Nombre", max_length=160)
    position = forms.CharField(label="Cargo", max_length=120, required=False)
    email = forms.CharField(label="Correo", max_length=254, required=False)
    phone = forms.CharField(label="Teléfono", max_length=40, required=False)
    is_active = forms.BooleanField(label="Activo", required=False)

    def __init__(
        self, *args: Any, entities: Iterable[CorrespondenceEntity], editing: bool, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["entity"].choices = [(str(e.pk), e.name) for e in entities]
        if not editing:
            del self.fields["is_active"]

    def to_data(self) -> ContactData:
        values = self.cleaned_data
        return ContactData(
            entity_id=UUID(values["entity"]),
            name=values["name"],
            position=values.get("position") or "",
            email=values.get("email") or "",
            phone=values.get("phone") or "",
            is_active=bool(values["is_active"]) if "is_active" in self.fields else True,
        )


class TypeForm(forms.Form):
    name = forms.CharField(label="Nombre", max_length=80)
    requires_response = forms.BooleanField(label="Requiere respuesta", required=False)
    response_days = forms.IntegerField(label="Días", required=False, min_value=1, max_value=120)
    response_day_kind = forms.ChoiceField(label="Clase", choices=DayKind.choices)
    is_active = forms.BooleanField(label="Activo", required=False)

    def __init__(self, *args: Any, editing: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if not editing:
            del self.fields["is_active"]

    def to_data(self) -> TypeData:
        values = self.cleaned_data
        requires = bool(values.get("requires_response"))
        return TypeData(
            name=values["name"],
            requires_response=requires,
            response_days=values.get("response_days") if requires else None,
            response_day_kind=values["response_day_kind"],
            is_active=bool(values["is_active"]) if "is_active" in self.fields else True,
        )
```

- [ ] **Step 4: Vistas y rutas**

`server/suno/correspondence/org_views.py`:

```python
"""Directorio y tipos de comunicación de la organización (correspondencia C1, spec 5.4, 5.5 y
5.7).

Lo ve cualquier rol de la sección (`can_read_correspondence_directory`; si no, 404). Crear
entidades y contactos: Gestor y Colaborador (sin plazos). Editar, desactivar, plazos y tipos: el
Gestor de toda la organización (403).
"""

from __future__ import annotations

from typing import Any, cast
from urllib.parse import urlencode
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import (
    AppUser,
    CommunicationType,
    CorrespondenceContact,
    CorrespondenceEntity,
    EntityRole,
)
from suno.core.policies import (
    can_add_correspondence_contacts,
    can_manage_correspondence_directory,
    can_read_correspondence_directory,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _render

from .access import readable_projects
from .catalog import create_type, update_type
from .common import CorrespondenceRejected
from .deadlines import term_text
from .directory import create_contact, create_entity, update_contact, update_entity
from .forms import ContactForm, EntityForm, TypeForm
from .queries import counterpart, entity_summary
from .states import STATE_LABELS

STATES = {"activas": "Activas", "inactivas": "Inactivas", "todas": "Todas"}
PAGE = 100


def _ctx(request: HttpRequest) -> RequestContext:
    user = cast(AppUser, request.user)
    ctx = resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))
    if not can_read_correspondence_directory(ctx, ctx.org_id):
        raise Http404
    return ctx


def _page(request: HttpRequest, ctx: RequestContext, template: str, **context: Any) -> HttpResponse:
    return _render(
        request,
        ctx,
        template,
        {
            "sidebar_active": "correspondence",
            "can_add": can_add_correspondence_contacts(ctx, ctx.org_id),
            "can_manage_directory": can_manage_correspondence_directory(ctx, ctx.org_id),
            **context,
        },
    )


def _entity(ctx: RequestContext, entity_id: UUID) -> CorrespondenceEntity:
    found = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id).first()
    if found is None:
        raise Http404
    return found


@login_required(login_url="platform_login")
@require_GET
def directory(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    text = (request.GET.get("texto") or "").strip()[:100]
    role = request.GET.get("tipo") or ""
    role = role if role in EntityRole.values else ""
    state = request.GET.get("estado") or "activas"
    state = state if state in STATES else "activas"
    rows = scoped_qs(ctx, CorrespondenceEntity).annotate(
        contact_count=Count("contacts", filter=Q(contacts__is_active=True))
    )
    if text:
        rows = rows.filter(Q(name__icontains=text) | Q(tax_id__icontains=text))
    if role:
        rows = rows.filter(role=role)
    if state != "todas":
        rows = rows.filter(is_active=state == "activas")
    page = Paginator(rows.order_by("name"), PAGE).get_page(request.GET.get("pagina"))
    query = urlencode({k: v for k, v in (("texto", text), ("tipo", role), ("estado", state)) if v})
    return _page(
        request, ctx, "suno/correspondence/directory.html", page=page, text=text, role=role,
        state=state, states=STATES, roles=EntityRole.choices, query=query,
    )  # fmt: skip


def _entity_initial(entity: CorrespondenceEntity) -> dict[str, Any]:
    return {
        "name": entity.name,
        "role": entity.role,
        "tax_id": entity.tax_id,
        "email_domains": ", ".join(entity.email_domains),
        "inbound_days": entity.inbound_response_days,
        "inbound_kind": entity.inbound_day_kind or "business",
        "outbound_days": entity.outbound_response_days,
        "outbound_kind": entity.outbound_day_kind or "business",
        "is_active": entity.is_active,
    }


def _entity_form(
    request: HttpRequest, ctx: RequestContext, entity: CorrespondenceEntity | None
) -> HttpResponse:
    manager = can_manage_correspondence_directory(ctx, ctx.org_id)
    editing = entity is not None
    if (editing and not manager) or not can_add_correspondence_contacts(ctx, ctx.org_id):
        raise PermissionDenied
    errors: list[str] = []
    if request.method == "POST":
        form = EntityForm(request.POST, can_set_terms=manager, editing=editing)
        if form.is_valid():
            try:
                saved = (
                    update_entity(ctx, entity.pk, form.to_data())
                    if entity is not None
                    else create_entity(ctx, form.to_data())
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Entidad guardada.")
                return redirect("correspondence_org:entity", saved.pk)
    else:
        initial = _entity_initial(entity) if entity is not None else {"role": "other"}
        form = EntityForm(initial=initial, can_set_terms=manager, editing=editing)
    return _page(
        request, ctx, "suno/correspondence/entity_form.html", form=form, entity=entity,
        errors=errors,
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def entity_new(request: HttpRequest) -> HttpResponse:
    return _entity_form(request, _ctx(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def entity_edit(request: HttpRequest, entity_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    return _entity_form(request, ctx, _entity(ctx, entity_id))


@login_required(login_url="platform_login")
@require_GET
def entity(request: HttpRequest, entity_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    found = _entity(ctx, entity_id)
    summary = entity_summary(ctx, found, readable_projects(ctx), timezone.localdate())
    rows = []
    for row in summary.rows:
        state = str(getattr(row, "state", ""))
        rows.append((row, counterpart(row), state, STATE_LABELS[state]))
    return _page(
        request,
        ctx,
        "suno/correspondence/entity.html",
        entity=found,
        contacts=scoped_qs(ctx, CorrespondenceContact)
        .filter(entity=found)
        .order_by("-is_active", "name"),
        summary=summary,
        rows=rows,
        inbound=term_text(True, found.inbound_response_days, found.inbound_day_kind)
        if found.inbound_response_days
        else "",
        outbound=term_text(True, found.outbound_response_days, found.outbound_day_kind)
        if found.outbound_response_days
        else "",
    )


def _contact_form(
    request: HttpRequest,
    ctx: RequestContext,
    contact: CorrespondenceContact | None,
    entity: CorrespondenceEntity | None,
) -> HttpResponse:
    editing = contact is not None
    allowed = (
        can_manage_correspondence_directory(ctx, ctx.org_id)
        if editing
        else can_add_correspondence_contacts(ctx, ctx.org_id)
    )
    if not allowed:
        raise PermissionDenied
    keep = contact.entity_id if contact is not None else None
    entities = scoped_qs(ctx, CorrespondenceEntity).filter(Q(is_active=True) | Q(pk=keep))
    errors: list[str] = []
    if request.method == "POST":
        form = ContactForm(request.POST, entities=entities.order_by("name"), editing=editing)
        if form.is_valid():
            try:
                saved = (
                    update_contact(ctx, contact.pk, form.to_data())
                    if contact is not None
                    else create_contact(ctx, form.to_data())
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Contacto guardado.")
                return redirect("correspondence_org:entity", saved.entity_id)
    elif contact is not None:
        form = ContactForm(
            initial={
                "entity": str(contact.entity_id),
                "name": contact.name,
                "position": contact.position,
                "email": contact.email,
                "phone": contact.phone,
                "is_active": contact.is_active,
            },
            entities=entities.order_by("name"),
            editing=True,
        )
    else:
        form = ContactForm(
            initial={"entity": str(entity.pk) if entity else ""},
            entities=entities.order_by("name"),
            editing=False,
        )
    return _page(
        request, ctx, "suno/correspondence/contact_form.html", form=form, contact=contact,
        entity=entity, errors=errors,
    )  # fmt: skip


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def contact_new(request: HttpRequest, entity_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    return _contact_form(request, ctx, None, _entity(ctx, entity_id))


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def contact_edit(request: HttpRequest, contact_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    contact = (
        scoped_qs(ctx, CorrespondenceContact).select_related("entity").filter(pk=contact_id).first()
    )
    if contact is None:
        raise Http404
    return _contact_form(request, ctx, contact, contact.entity)


@login_required(login_url="platform_login")
@require_GET
def types(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    rows = [
        (kind, term_text(kind.requires_response, kind.response_days, kind.response_day_kind))
        for kind in scoped_qs(ctx, CommunicationType).order_by("-is_active", "name")
    ]
    return _page(request, ctx, "suno/correspondence/types.html", rows=rows)


def _type_form(
    request: HttpRequest, ctx: RequestContext, kind: CommunicationType | None
) -> HttpResponse:
    if not can_manage_correspondence_directory(ctx, ctx.org_id):
        raise PermissionDenied
    editing = kind is not None
    errors: list[str] = []
    if request.method == "POST":
        form = TypeForm(request.POST, editing=editing)
        if form.is_valid():
            try:
                if kind is not None:
                    update_type(ctx, kind.pk, form.to_data())
                else:
                    create_type(ctx, form.to_data())
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Tipo guardado.")
                return redirect("correspondence_org:types")
    elif kind is not None:
        form = TypeForm(
            initial={
                "name": kind.name,
                "requires_response": kind.requires_response,
                "response_days": kind.response_days,
                "response_day_kind": kind.response_day_kind,
                "is_active": kind.is_active,
            },
            editing=True,
        )
    else:
        form = TypeForm(initial={"response_day_kind": "business"}, editing=False)
    return _page(
        request, ctx, "suno/correspondence/type_form.html", form=form, kind=kind, errors=errors
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def type_new(request: HttpRequest) -> HttpResponse:
    return _type_form(request, _ctx(request), None)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def type_edit(request: HttpRequest, type_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
    if kind is None:
        raise Http404
    return _type_form(request, ctx, kind)
```

`server/suno/correspondence/org_urls.py`:

```python
"""Montadas bajo `plataforma/correspondencia/` (config/urls.py, ⚑D19)."""

from django.urls import path

from . import org_views

app_name = "correspondence_org"

urlpatterns = [
    path("", org_views.directory, name="directory"),
    path("entidades/nueva/", org_views.entity_new, name="entity_new"),
    path("entidades/<uuid:entity_id>/", org_views.entity, name="entity"),
    path("entidades/<uuid:entity_id>/editar/", org_views.entity_edit, name="entity_edit"),
    path("entidades/<uuid:entity_id>/contactos/nuevo/", org_views.contact_new, name="contact_new"),
    path("contactos/<uuid:contact_id>/editar/", org_views.contact_edit, name="contact_edit"),
    path("tipos/", org_views.types, name="types"),
    path("tipos/nuevo/", org_views.type_new, name="type_new"),
    path("tipos/<uuid:type_id>/editar/", org_views.type_edit, name="type_edit"),
]
```

En `server/config/urls.py`, después de `plataforma/trabajadores/`:

```python
    path("plataforma/correspondencia/", include("suno.correspondence.org_urls")),
```

- [ ] **Step 5: Plantillas, barra lateral e icono**

En `server/suno/core/static/suno/brand/icons.svg`, antes de `</svg>` (mismo trazo que los demás símbolos):

```html
  <symbol id="mail" viewBox="0 0 24 24"><path d="M3 6h18v12H3zM3 7l9 6 9-6"/></symbol>
```

En `server/suno/core/templates/suno/_sidebar.html`, después de la línea de "Trabajadores":

```html
        {% if navigation.CORRESPONDENCE %}<a {% if active == "correspondence" %}class="active" {% endif %}href="{% url 'correspondence_org:directory' %}"><svg class="ui-icon" aria-hidden="true"><use href="{{ suno_icons }}#mail"></use></svg> Correspondencia</a>{% endif %}
```

En `_nav.html`, como último enlace:

```html
  <a href="{% url 'correspondence_org:directory' %}">Directorio</a>
```

En `_form.html`, al final del `<fieldset>` de "Partes" (después del `</div>`):

```html
  <p class="cl-note">¿Falta una entidad o un contacto? <a href="{% url 'correspondence_org:directory' %}" target="_blank" rel="noopener">Abre el directorio</a>, créalo y vuelve con «Recalcular plazo», que actualiza las listas.</p>
```

`server/suno/core/templates/suno/correspondence/_org_nav.html`:

```html
<nav class="co-subnav" aria-label="Correspondencia de la organización">
  <a href="{% url 'correspondence_org:directory' %}" {% if org_sub == "directory" %}aria-current="page"{% endif %}>Directorio</a>
  <a href="{% url 'correspondence_org:types' %}" {% if org_sub == "types" %}aria-current="page"{% endif %}>Tipos de comunicación</a>
</nav>
```

`server/suno/core/templates/suno/correspondence/directory.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Directorio de correspondencia{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Directorio</h1><p>Entidades y contactos de la organización, compartidos entre las obras.</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="directory" %}</div>
</section>
<section class="pj-panel">
  <form method="get" class="pj-filters" aria-label="Filtros del directorio">
    <label>Nombre o NIT <input name="texto" value="{{ text }}" maxlength="100"></label>
    <label>Tipo <select name="tipo"><option value="">Todos</option>{% for value, label in roles %}<option value="{{ value }}" {% if value == role %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Estado <select name="estado">{% for key, label in states.items %}<option value="{{ key }}" {% if key == state %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <button class="button" type="submit">Filtrar</button>
  </form>
  {% if can_add %}<p class="co-actions"><a class="button" href="{% url 'correspondence_org:entity_new' %}">Nueva entidad</a></p>{% endif %}
</section>
<section class="pj-panel">
  {% if page.object_list %}
  <div class="pj-scroll">
    <table class="pj-table">
      <caption class="sr-only">Entidades del directorio</caption>
      <thead><tr><th scope="col">Entidad</th><th scope="col">Tipo</th><th scope="col">NIT</th><th scope="col">Dominios</th><th scope="col" class="num">Contactos</th><th scope="col">Estado</th></tr></thead>
      <tbody>
      {% for e in page.object_list %}
        <tr>
          <td class="pj-name"><a href="{% url 'correspondence_org:entity' e.pk %}">{{ e.name }}</a></td>
          <td>{{ e.get_role_display }}</td>
          <td>{{ e.tax_id|default:"—" }}</td>
          <td class="pj-wrap">{{ e.email_domains|join:", "|default:"—" }}</td>
          <td class="num">{{ e.contact_count }}</td>
          <td>{% if e.is_active %}Activa{% else %}<span class="pj-muted">Inactiva</span>{% endif %}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  <nav class="cst-pages" aria-label="Páginas">
    {% if page.has_previous %}<a href="?{{ query }}&amp;pagina={{ page.previous_page_number }}">Anterior</a>{% endif %}
    <span>Página {{ page.number }} de {{ page.paginator.num_pages }} · {{ page.paginator.count }} entidad{{ page.paginator.count|pluralize:"es" }}</span>
    {% if page.has_next %}<a href="?{{ query }}&amp;pagina={{ page.next_page_number }}">Siguiente</a>{% endif %}
  </nav>
  {% else %}<p class="pj-empty">No hay entidades con estos filtros.</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/entity.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{{ entity.name }} · Directorio{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:directory' %}">Directorio</a></p><h1>{{ entity.name }}</h1>
  <p>{{ entity.get_role_display }}{% if entity.tax_id %} · NIT {{ entity.tax_id }}{% endif %}{% if not entity.is_active %} · <span class="pj-muted">Inactiva</span>{% endif %}</p></div>
</section>
<section class="cl-panel" aria-labelledby="co-entity">
  <div class="cl-head"><h2 id="co-entity">Datos</h2>{% if can_manage_directory %}<a class="button secondary" href="{% url 'correspondence_org:entity_edit' entity.pk %}">Editar</a>{% endif %}</div>
  <dl class="co-facts">
    <dt>Dominios</dt><dd>{{ entity.email_domains|join:", "|default:"—" }}</dd>
    <dt>Plazo para responderle</dt><dd>{{ inbound|default:"El del tipo o de la obra" }}</dd>
    <dt>Plazo en que nos responde</dt><dd>{{ outbound|default:"El del tipo o de la obra" }}</dd>
  </dl>
</section>
<section class="cl-panel" aria-labelledby="co-contacts">
  <div class="cl-head"><h2 id="co-contacts">Contactos</h2>{% if can_add and entity.is_active %}<a class="button secondary" href="{% url 'correspondence_org:contact_new' entity.pk %}">Nuevo contacto</a>{% endif %}</div>
  {% if contacts %}
  <div class="pj-scroll"><table class="pj-table">
    <thead><tr><th scope="col">Nombre</th><th scope="col">Cargo</th><th scope="col">Correo</th><th scope="col">Teléfono</th><th scope="col">Estado</th></tr></thead>
    <tbody>{% for c in contacts %}<tr><td>{% if can_manage_directory %}<a href="{% url 'correspondence_org:contact_edit' c.pk %}">{{ c.name }}</a>{% else %}{{ c.name }}{% endif %}</td><td class="pj-wrap">{{ c.position|default:"—" }}</td><td>{{ c.email|default:"—" }}</td><td>{{ c.phone|default:"—" }}</td><td>{% if c.is_active %}Activo{% else %}<span class="pj-muted">Inactivo</span>{% endif %}</td></tr>{% endfor %}</tbody>
  </table></div>
  {% else %}<p class="cl-empty">Sin contactos.</p>{% endif %}
</section>
<section class="cl-panel" aria-labelledby="co-entity-comms">
  <h2 id="co-entity-comms">Comunicaciones en las obras que ves</h2>
  <div class="cl-metrics co-metrics">
    <article><span>Debemos responderle</span><strong>{{ summary.owe_pending }} pendiente{{ summary.owe_pending|pluralize }}</strong><small{% if summary.owe_overdue %} class="pj-late"{% endif %}>{{ summary.owe_overdue }} vencida{{ summary.owe_overdue|pluralize }}</small><small>Respuesta promedio: {% if summary.owe_avg_days is not None %}{{ summary.owe_avg_days|floatformat:1 }} días hábiles{% else %}—{% endif %}</small></article>
    <article><span>Nos debe</span><strong>{{ summary.owed_pending }} pendiente{{ summary.owed_pending|pluralize }}</strong><small{% if summary.owed_overdue %} class="pj-late"{% endif %}>{{ summary.owed_overdue }} vencida{{ summary.owed_overdue|pluralize }}</small><small>Respuesta promedio: {% if summary.owed_avg_days is not None %}{{ summary.owed_avg_days|floatformat:1 }} días hábiles{% else %}—{% endif %}</small></article>
    <article><span>Total</span><strong>{{ summary.total }}</strong><small>Se muestran las 200 más recientes.</small></article>
  </div>
  {% if rows %}
  <div class="pj-scroll"><table class="pj-table">
    <thead><tr><th scope="col">Obra</th><th scope="col">Radicado</th><th scope="col">Fecha</th><th scope="col">Sentido</th><th scope="col">Asunto</th><th scope="col">Estado</th><th scope="col">Fecha límite</th></tr></thead>
    <tbody>{% for row, party, state, state_label in rows %}<tr><td class="pj-wrap">{{ row.project.name }}</td><td><a href="{% url 'correspondence:detail' row.project_id row.pk %}">{{ row.filing_number }}</a></td><td>{{ row.received_on|date:"d/m/Y" }}</td><td>{{ row.get_direction_display }}</td><td class="pj-name">{{ row.subject }}</td><td><span class="co-state co-{{ state }}">{{ state_label }}</span></td><td>{{ row.response_due_on|date:"d/m/Y"|default:"—" }}</td></tr>{% endfor %}</tbody>
  </table></div>
  {% else %}<p class="cl-empty">Sin comunicaciones en las obras que ves.</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/entity_form.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{% if entity %}Editar {{ entity.name }}{% else %}Nueva entidad{% endif %}{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:directory' %}">Directorio</a></p><h1>{% if entity %}Editar {{ entity.name }}{% else %}Nueva entidad{% endif %}</h1></div>
</section>
<section class="pj-panel">
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form">
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=form.name %}
      {% include "suno/correspondence/_field.html" with field=form.role %}
      {% include "suno/correspondence/_field.html" with field=form.tax_id %}
      {% include "suno/correspondence/_field.html" with field=form.email_domains wide=True %}
    </div>
    {% if form.inbound_days %}
    <fieldset>
      <legend>Plazos propios (opcionales)</legend>
      <p class="cl-note">Ganan sobre el plazo del tipo y el de la obra. No deciden si se requiere respuesta, solo los días.</p>
      <div class="co-grid">
        {% include "suno/correspondence/_field.html" with field=form.inbound_days %}
        {% include "suno/correspondence/_field.html" with field=form.inbound_kind %}
        {% include "suno/correspondence/_field.html" with field=form.outbound_days %}
        {% include "suno/correspondence/_field.html" with field=form.outbound_kind %}
      </div>
    </fieldset>
    {% endif %}
    {% if form.is_active %}<label class="co-check">{{ form.is_active }} {{ form.is_active.label }}</label>{% endif %}
    <p class="co-actions"><button class="button" type="submit">Guardar</button> <a class="text-link" href="{% if entity %}{% url 'correspondence_org:entity' entity.pk %}{% else %}{% url 'correspondence_org:directory' %}{% endif %}">Cancelar</a></p>
    {% csrf_token %}
  </form>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/contact_form.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{% if contact %}Editar {{ contact.name }}{% else %}Nuevo contacto{% endif %}{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:directory' %}">Directorio</a>{% if entity %} · <a href="{% url 'correspondence_org:entity' entity.pk %}">{{ entity.name }}</a>{% endif %}</p><h1>{% if contact %}Editar {{ contact.name }}{% else %}Nuevo contacto{% endif %}</h1></div>
</section>
<section class="pj-panel">
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form">
    {% csrf_token %}
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=form.entity %}
      {% include "suno/correspondence/_field.html" with field=form.name %}
      {% include "suno/correspondence/_field.html" with field=form.position %}
      {% include "suno/correspondence/_field.html" with field=form.email %}
      {% include "suno/correspondence/_field.html" with field=form.phone %}
    </div>
    {% if form.is_active %}<label class="co-check">{{ form.is_active }} {{ form.is_active.label }}</label>{% endif %}
    <p class="co-actions"><button class="button" type="submit">Guardar</button></p>
  </form>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/types.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Tipos de comunicación{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Tipos de comunicación</h1><p>El plazo de cada tipo vale para todas las obras, salvo que la obra o la entidad tengan uno propio.</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="types" %}</div>
</section>
<section class="pj-panel">
  {% if can_manage_directory %}<p class="co-actions"><a class="button" href="{% url 'correspondence_org:type_new' %}">Nuevo tipo</a></p>{% endif %}
  <div class="pj-scroll">
    <table class="pj-table">
      <caption class="sr-only">Tipos de comunicación</caption>
      <thead><tr><th scope="col">Tipo</th><th scope="col">Plazo</th><th scope="col">Estado</th></tr></thead>
      <tbody>{% for kind, text in rows %}<tr><td>{% if can_manage_directory %}<a href="{% url 'correspondence_org:type_edit' kind.pk %}">{{ kind.name }}</a>{% else %}{{ kind.name }}{% endif %}</td><td>{{ text }}</td><td>{% if kind.is_active %}Activo{% else %}<span class="pj-muted">Inactivo</span>{% endif %}</td></tr>{% endfor %}</tbody>
    </table>
  </div>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/type_form.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{% if kind %}Editar {{ kind.name }}{% else %}Nuevo tipo{% endif %}{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:types' %}">Tipos de comunicación</a></p><h1>{% if kind %}Editar {{ kind.name }}{% else %}Nuevo tipo{% endif %}</h1></div>
</section>
<section class="pj-panel">
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form">
    {% csrf_token %}
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=form.name %}
      <label class="co-check">{{ form.requires_response }} {{ form.requires_response.label }}</label>
      {% include "suno/correspondence/_field.html" with field=form.response_days %}
      {% include "suno/correspondence/_field.html" with field=form.response_day_kind %}
    </div>
    {% if form.is_active %}<label class="co-check">{{ form.is_active }} {{ form.is_active.label }}</label>{% endif %}
    <p class="cl-note">Cambiar un plazo no toca las fechas límite ya radicadas.</p>
    <p class="co-actions"><button class="button" type="submit">Guardar</button></p>
  </form>
</section>
{% endblock %}
```

- [ ] **Step 6: Correr y ver que pasan**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence suno/core/tests`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add server/config/urls.py server/suno/correspondence server/suno/core/templates server/suno/core/static
git commit -m "feat(correspondencia): directorio de entidades y contactos y tipos de comunicación en la web

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 19: Datos de demo para la revisión visual

**Files:**
- Create: `server/suno/management/commands/seed_correspondence_demo.py`
- Modify: `server/suno/core/tests/test_architecture.py`
- Test: `server/suno/correspondence/tests/test_seed_demo.py`

- [ ] **Step 1: Escribir la prueba que falla**

`server/suno/correspondence/tests/test_seed_demo.py`:

```python
"""⚑D25: el comando de demo siembra una docena de comunicaciones en todos los estados."""

from __future__ import annotations

import io
import unittest
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase

from suno.core.models import Communication
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import states
from suno.correspondence.queries import RegisterFilters, register_rows

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SeedDemoTests(TestCase):
    def test_every_state_once_and_only_once(self) -> None:
        with mock.patch("django.utils.timezone.localdate", return_value=TODAY):
            world = corr_world("SUNO Demo")
            out = io.StringIO()
            call_command("seed_correspondence_demo", "--org-name", "SUNO Demo", stdout=out)
            self.assertIn("12 comunicaciones", out.getvalue())
            found = {
                str(row.state)
                for row in register_rows(world.ctx(), world.project, RegisterFilters(), TODAY)
            }
            self.assertEqual(found, set(states.STATES))
            self.assertEqual(Communication.objects.filter(project=world.project).count(), 12)
            with self.assertRaises(CommandError):
                call_command("seed_correspondence_demo", "--org-name", "SUNO Demo")
```

- [ ] **Step 2: Correr y ver que falla**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_seed_demo.py`
Expected: FAIL (`CommandError: Unknown command: 'seed_correspondence_demo'`).

- [ ] **Step 3: Implementar**

`server/suno/management/commands/seed_correspondence_demo.py`:

```python
"""Correspondencia de ejemplo para la revisión visual (correspondencia C1, ⚑D25).

Siembra offline, como `seed_control_demo`: busca la organización y su administración sin un
contexto (por eso está en las exenciones de `core/tests/test_architecture.py`) y escribe todo con
los servicios de la pieza, con el contexto de esa administración. En la primera obra de la
organización deja una docena de comunicaciones en todos los estados.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AppUser,
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Organization,
    Project,
    Role,
)
from suno.correspondence import files, services
from suno.correspondence.directory import ContactData, EntityData, create_contact, create_entity
from suno.correspondence.services import CommunicationData

DEMO_ENTITY = "Interventoría Demo"


class Command(BaseCommand):
    help = "Siembra correspondencia de ejemplo en la primera obra de una organización."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--org-name", required=True)

    def handle(self, *args: Any, **options: Any) -> None:
        org = Organization.objects.filter(name=options["org_name"]).first()
        if org is None:
            raise CommandError(f"No existe la organización «{options['org_name']}».")
        admin = (
            AppUser.objects.filter(org=org, memberships__role__in=[Role.OWNER, Role.ADMIN])
            .order_by("date_joined")
            .first()
        )
        project = Project.objects.filter(org=org).order_by("created_at").first()
        if admin is None or project is None:
            raise CommandError("La organización necesita un administrador y una obra.")
        if CorrespondenceEntity.objects.filter(org=org, name=DEMO_ENTITY).exists():
            raise CommandError("La organización ya tiene la correspondencia de ejemplo.")
        ctx = resolve_request_context(Principal(user_id=admin.pk, org_id=org.pk))
        today = timezone.localdate()

        def ago(days: int) -> Any:
            return today - timedelta(days=days)

        supervisor = create_entity(ctx, EntityData(
            name=DEMO_ENTITY, role="supervisor", email_domains=("interventoria-demo.co",),
            inbound_days=5, inbound_kind="calendar",
        ))  # fmt: skip
        client = create_entity(ctx, EntityData(
            name="Instituto de Desarrollo Demo", role="client", email_domains=("idu-demo.gov.co",),
        ))  # fmt: skip
        supplier = create_entity(ctx, EntityData(
            name="Concretos Demo SAS", role="supplier", email_domains=("concretos-demo.co",),
        ))  # fmt: skip
        ana = create_contact(ctx, ContactData(
            entity_id=supervisor.pk, name="Ana Interventora", position="Directora de interventoría",
            email="ana@interventoria-demo.co",
        ))  # fmt: skip
        kinds = {kind.name: kind.pk for kind in CommunicationType.objects.filter(org=org)}

        def file(**values: Any) -> Communication:
            base: dict[str, Any] = {
                "direction": "IN",
                "type_id": kinds["Oficio"],
                "document_date": values.get("received_on", today),
                "received_on": today,
                "requires_response": True,
                "response_due_on": None,
            }
            base.update(values)
            if base["direction"] == "OUT":
                base.setdefault("primary_recipient_id", client.pk)
            payload = CommunicationData(**base)
            return services.register_communication(
                ctx, project, payload, files.sign_upload(ctx, project)
            )

        file(subject="Solicitud de cronograma ajustado", sender_entity_id=supervisor.pk,
             sender_contact_id=ana.pk, received_on=ago(1), response_due_on=today + timedelta(days=4))
        file(subject="Requerimiento de ensayos de concreto", sender_entity_id=supervisor.pk,
             type_id=kinds["Solicitud"], received_on=ago(30), response_due_on=ago(10))
        petition = file(subject="Derecho de petición de un vecino", sender_entity_id=client.pk,
                        type_id=kinds["Derecho de petición"], received_on=ago(20),
                        response_due_on=ago(2))
        file(direction="OUT", subject="Respuesta al derecho de petición", type_id=kinds["Oficio"],
             requires_response=False, received_on=ago(7), responds_to=(petition.filing_number,))
        late = file(subject="Solicitud de plan de manejo de tráfico", sender_entity_id=client.pk,
                    type_id=kinds["Solicitud"], received_on=ago(40), response_due_on=ago(25))
        file(direction="OUT", subject="Plan de manejo de tráfico", type_id=kinds["Informe"],
             requires_response=False, received_on=ago(20), responds_to=(late.filing_number,))
        file(subject="Cotización de concreto", sender_entity_id=supplier.pk, received_on=ago(2),
             response_due_on=today + timedelta(days=3))
        file(subject="Informe semanal de interventoría", sender_entity_id=supervisor.pk,
             type_id=kinds["Informe"], requires_response=False, received_on=ago(3))
        file(direction="OUT", subject="Solicitud de aprobación de diseño de mezcla",
             requires_response=True, received_on=ago(1), response_due_on=today + timedelta(days=5))
        file(direction="OUT", subject="Solicitud de entrega de materiales", type_id=kinds["Solicitud"],
             primary_recipient_id=supplier.pk, received_on=ago(15), response_due_on=ago(3))
        closed = file(subject="Solicitud retirada por la interventoría",
                      sender_entity_id=supervisor.pk, received_on=ago(5),
                      response_due_on=today + timedelta(days=5))
        services.close_without_response(ctx, project, closed.pk, "La interventoría la retiró por oficio.")
        voided = file(subject="Oficio radicado dos veces", sender_entity_id=supplier.pk,
                      received_on=ago(4), response_due_on=today + timedelta(days=6))
        services.void_communication(ctx, project, voided.pk, "Duplicado del oficio anterior.")
        count = Communication.objects.filter(project=project).count()
        self.stdout.write(
            self.style.SUCCESS(
                f"Correspondencia de ejemplo: {count} comunicaciones en «{project.name}». "
                f"Página: /plataforma/proyectos/{project.pk}/correspondencia/"
            )
        )
```

(Los estados que deja, con "hoy": pendiente (la primera, la cotización y la saliente de diseño de mezcla), vencida (ensayos y entrega de materiales), respondida a tiempo (derecho de petición), respondida tarde (plan de manejo de tráfico), informativa (respuestas e informe), cerrada y anulada: todos los de `states.STATES`. Si la prueba encuentra que falta alguno por un festivo, mover unos días la fecha de esa comunicación.)

En `server/suno/core/tests/test_architecture.py`, en `ALLOWED`, después de la entrada de `seed_control_demo.py`:

```python
    # Datos de ejemplo de la correspondencia (pieza C1, ⚑D25): misma razón que el anterior.
    "suno/management/commands/seed_correspondence_demo.py": "siembra offline de correspondencia",
```

y en `test_the_allowlist_is_exactly_the_documented_one`, agregar `"suno/management/commands/seed_correspondence_demo.py",` al conjunto esperado.

- [ ] **Step 4: Correr y ver que pasa**

Run: `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_seed_demo.py suno/core/tests/test_architecture.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/management/commands/seed_correspondence_demo.py server/suno/core/tests/test_architecture.py server/suno/correspondence/tests/test_seed_demo.py
git commit -m "feat(correspondencia): comando de datos de ejemplo para la revisión visual

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 20: Cierre de la pieza: suite, revisión visual, documentación y bitácora

**Files:**
- Create: `docs/adr/0044-registro-de-correspondencia.md`, `docs/arquitectura/modelo-datos-correspondencia.md`, `plans/2026-12-09-correspondencia-c1-issues.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/README.md`, `docs/arquitectura/componentes.md`, `docs/arquitectura/flujos.md`, `plans/suno-progreso.md`, `plans/2026-12-09-correspondencia-c1-registro-design.md` (anexo de decisiones); `docs/bugs/historial.md` solo si durante la pieza se corrige un defecto que ya estaba en `master`

- [ ] **Step 1: Suite completa y compuertas**

```bash
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ."
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "mypy . --config-file pyproject.toml"
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "bandit -c pyproject.toml -r suno config -x '*/tests/*,*/migrations/*'"
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate core 0034_organization_payment_days && python manage.py migrate core 0035_correspondence"
```

Expected: todo verde (salvo las fallas conocidas de la Task 0); migración hacia atrás y adelante sin errores. Anotar el número de pruebas y la duración (~10–16 min). Si `ruff format --check` marca archivos de esta pieza, correr `ruff format` sobre ellos (el plan no siempre parte las líneas como lo haría el formateador) y volver a correr las pruebas del paquete.

- [ ] **Step 2: Revisión visual a 1440 y 390 px**

Levantar la app contra el Postgres de pruebas, como en la 7b:

```bash
SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); user = AppUser.objects.create_user(username='admin-demo', email='admin-demo@example.com', password='Revision-visual-2026', org=org); Membership.objects.create(org=org, user=user, role=Role.ADMIN)\" && python manage.py seed_control_demo && python manage.py seed_correspondence_demo --org-name 'SUNO Demo'"
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-corresp-web --network suno-corresp-net -p 8000:8000 -v "$(cd server && pwd -W):/app" -v suno-corresp-db-venv:/venv -w /app -e POSTGRES_HOST=suno-corresp-db -e POSTGRES_PASSWORD=test -e STORAGE_BACKEND=localfs -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

(Si `seed_control_demo` pide `--org-name` o `--allow-production`, pasarlos como en la 7b; si el almacén local necesita `STORAGE_LOCAL_ROOT`, agregar `-e STORAGE_LOCAL_ROOT=/tmp/suno-blobs`.) Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo` y capturar con Playwright a 1440 px y a 390 px (a 390 px dentro de un iframe si el navegador no baja de 496 px). Mirar:

1. Pestaña "Correspondencia": tarjetas, filtros, tabla con estados en color, paginación, botón de Excel; la cabecera con la pestaña nueva (que no se salga del ancho a 390 px).
2. "Nueva comunicación": subida de un `.eml` de ejemplo (generarlo con `sample_eml` de las pruebas, o exportar uno real), formulario prellenado, avisos, "Recalcular plazo" con el origen del plazo, radicar y el radicado en el mensaje.
3. Detalle: datos, soportes, "Responde a"/"Respondida por", acciones (cerrar, anular, ligar, quitar vínculo, subir original) e historial.
4. Configuración de la obra: prefijo (editable y fijo) y la tabla de plazos con sus formularios en línea.
5. Directorio, ficha de entidad (contactos, cifras y comunicaciones), formularios de entidad (con y sin plazos), contacto y tipos.

Criterios: nada se sale del ancho a 390 px (las tablas se desplazan dentro de `pj-scroll`; los formularios en línea de los plazos se apilan); las tarjetas se leen en una columna a 390 px; los estados se distinguen también por el texto (no solo por el color); foco visible en campos y botones; los `<select multiple>` caben en el ancho. Corregir en `projects.css` o en la plantilla y volver a mirar. Al terminar: `docker rm -f suno-corresp-web` y `SUNO_TEST_DB=suno-corresp-db SUNO_TEST_NET=suno-corresp-net bash infra/scripts/test_docker.sh --down`.

- [ ] **Step 3: ADR-0044**

`docs/adr/0044-registro-de-correspondencia.md`, con el formato de los ADR vecinos (Estado, Fecha, Contexto, Decisión, Consecuencias, Alternativas, Referencias):

- **Contexto:** la spec de C1 y el plan del módulo C1–C4 (registro, IMAP, Microsoft 365, entregables).
- **Decisión (registro):** una comunicación por obra con radicado `PREFIJO-E|S-AAAA-NNNN`, consecutivo por obra, sentido y año de la radicación (⚑D6), tomado con el proyecto bloqueado; el radicado no cambia nunca; la anulación lo deja ocupado. El estado se **deriva** (anulada, informativa, respondida a tiempo o tarde, cerrada, vencida, pendiente), en Python y en SQL con la misma regla; la obligación de responder vive en la comunicación (sin entidad "solicitud", enfoque A). Plazos en tres niveles (tipo, obra, entidad) en días hábiles con festivos de Colombia o calendario; la fecha límite se guarda y cambiar un plazo no la toca. Sección nueva `CORRESPONDENCE` en la matriz (⚑D2).
- **Decisión (soportes):** el `.eml` se analiza al subirlo, con los bytes de la petición; los archivos van al almacén sin fila `Blob` y se registran al radicar, con un token firmado de un solo uso; lo no radicado lo borra el GC de ADR-007. Sin método nuevo en `BlobStore`. `Blob.mime` admite `application/octet-stream` sin ampliar la lista blanca de la app (⚑D8, ⚑D9).
- **Decisión (módulo y proveedores):** C2 por IMAP (Hostinger, Gmail y Google Workspace con contraseña de aplicación); C3 por Microsoft Graph con OAuth (Microsoft eliminó la autenticación básica); Gmail por API no se usa por la auditoría CASA anual de los alcances restringidos; C4, entregables y avisos.
- **Consecuencias:** el tablero se calcula al abrir; el directorio y los tipos son de la organización; las limitaciones de la spec §8 quedan como issues.
- **Alternativas descartadas:** entidad "solicitud" aparte (enfoque B); radicado global de la organización; leer el `.eml` del almacén con un método nuevo; Gmail por API.
- **Referencias:** la spec, este plan, ADR-0007 (adjuntos y GC), ADR-0020 (web sin JavaScript), ADR-0022 (matriz de permisos), ADR-0035 (orden de bloqueos), ADR-0036 (dos pasos con token), y las fuentes de la spec (Google, Microsoft, Hostinger).

Agregar su fila a `docs/adr/README.md` (el índice que hoy termina en 0043).

- [ ] **Step 4: `docs/arquitectura`**

- `docs/arquitectura/modelo-datos-correspondencia.md` (nuevo, ⚑D26): `erDiagram` con `ORGANIZATION`, `PROJECT` (`correspondence_prefix`), `CORRESPONDENCE_ENTITY`, `CORRESPONDENCE_CONTACT`, `COMMUNICATION_TYPE`, `PROJECT_COMMUNICATION_TERM`, `CORRESPONDENCE_COUNTER`, `COMMUNICATION`, `COMMUNICATION_RECIPIENT_ENTITY`, `COMMUNICATION_RECIPIENT_CONTACT`, `COMMUNICATION_RESPONSE`, `COMMUNICATION_FILE`, `BLOB` y `COMMUNICATION_FORM_TOKEN`; la tabla de estados derivados; las invariantes de la BD (los `CHECK` y `UNIQUE` de la Task 6) y las del servicio (dominio único entre entidades activas, partes activas, reglas de respuesta, prefijo fijo).
- `docs/arquitectura/README.md`: enlace al archivo nuevo.
- `docs/arquitectura/componentes.md`: nodo `correspondence` en el diagrama (depende de `core`, `projects` —acceso y `WorkCalendar`—, `attachments` y `materials` —`lock_project`—; lo usa `web`) y una sección "Módulo de correspondencia" con la fila "C1 — Registro y directorio" (paquete, qué hace, spec).
- `docs/arquitectura/flujos.md`: sección "Correspondencia (C1)" con dos secuencias: "Radicar desde un `.eml`" (subir → analizar → `put_blob` sin `Blob` → token → formulario → recalcular → radicar: `head`, bloqueo del proyecto, `nonce`, contador, comunicación, partes, `Blob` y soportes, "Responde a", auditoría) y "Estado de una comunicación" (de los datos guardados al estado derivado, en SQL y en Python).

- [ ] **Step 5: Borradores de los issues de limitaciones conocidas**

No se crean con `gh`: se redactan en `plans/2026-12-09-correspondencia-c1-issues.md` y los crea el usuario (etiqueta `known-issue`, enlace al ADR-0044, sin `@` a nadie). Cada uno con: qué pasa, por qué se dejó así (sección de la spec o decisión ⚑), cómo se nota en la app y qué haría falta.

1. **Correspondencia: sin avisos por correo hasta C4** — los vencimientos solo se ven en el tablero.
2. **Correspondencia: los `.msg` no se analizan** — se guardan como original y el formulario se llena a mano (⚑D10).
3. **Correspondencia: un festivo nuevo creado por ley exige un cambio de código** (`correspondence/holidays.py`).
4. **Correspondencia: sin vista de la organización con todas las comunicaciones** — solo la pestaña de cada obra y la ficha de cada entidad en el directorio.
5. **Correspondencia: el radicado usa el año de la radicación** — la correspondencia vieja que se carga hoy recibe números del año en curso (⚑D6); su número original va en "Referencia externa".
6. **Correspondencia: lo subido y no radicado se pierde a las 24 h** — no hay borradores de radicación; el token del formulario dura 1 h (⚑D8).

- [ ] **Step 6: Bitácora y anexo de decisiones**

- `plans/suno-progreso.md`: entrada "Correspondencia — Pieza C1 (registro y directorio), servidor — <fecha>" arriba, como la de la 7b: rama, plan, spec y ADR; qué entra (tareas 0–19 con sus commits); correcciones al plan durante la ejecución; verificación real (pruebas, compuertas, migración, revisión visual); limitaciones (los borradores del Step 5); y en "Última actualización", la línea nueva.
- `plans/2026-12-09-correspondencia-c1-registro-design.md`: sección final "Decisiones del plan" con las ⚑D1–D27 tal como quedaron (una línea cada una).
- `docs/bugs/historial.md`: solo si se corrigió un defecto que ya estaba en `master` (con su prueba de regresión), según `CONTRIBUTING.md`.
- El `CHANGELOG.md` no se edita a mano (release-please): el título de la PR será `feat(correspondencia): pieza C1 — registro de comunicaciones y directorio`.

- [ ] **Step 7: Commit**

```bash
git add docs plans
git commit -m "docs: ADR-0044, arquitectura y bitácora de la pieza C1 de correspondencia

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Sin `push`: la integración la decide quien revisa la rama.
