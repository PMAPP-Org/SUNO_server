# C4 nivel 3: componentes del servidor

El servidor es **una sola app de Django** (`suno`, `server/suno/apps.py`) dividida en paquetes Python. Solo `core` y `authn` tienen migraciones; los modelos de todos los paquetes viven en `server/suno/core/models/` (una migración aditiva por pieza: `0028_costs_ledger`, `0029_contracts`, `0030_materials`…). Los demás paquetes contienen servicios, vistas y cálculo.

Regla de capas (ADR-0004): las vistas solo parsean, llaman a un servicio y serializan. La lógica vive en `services.py` y en módulos de cálculo puro sin BD. Todo acceso a datos pasa por `core.scoping.scoped_qs(ctx, Model)` ([ADR-0023](../adr/0023-scoped-qs-unica-puerta-a-los-datos.md)).

## Puntos de entrada

| Ruta | Quién | Archivo |
|---|---|---|
| `/v1/…` | App móvil (JWT Bearer, deny-by-default) | `config/api.py` (Ninja) |
| `/plataforma/…` | Personas con sesión web | `config/urls.py` → `urls.py` de cada paquete |
| `/admin/` | Administradores (sesión + TOTP, IP permitidas en Caddy) | `core/admin*.py`, `backoffice/` |
| `manage.py run_worker` | Proceso `worker` | `management/commands/run_worker.py` |
| Otros comandos | Operación | `bootstrap_demo`, `seed_control_demo`, `seed_equipment_demo`, `import_basemap`, `import_layer`, `import_xlsform`, `enroll_admin_totp` |

## Mapa de componentes

```mermaid
flowchart TB
    subgraph entrada["Entrada"]
        ninja["config/api.py<br/>(API v1)"]
        web["Vistas web<br/>/plataforma"]
        adm["Django Admin"]
        wk["run_worker"]
    end

    subgraph base["Núcleo transversal"]
        core["core<br/>modelos, RequestContext, políticas,<br/>scoped_qs, matriz de acceso, auditoría,<br/>scrub, rate limit, navegación"]
        authn["authn<br/>login, JWT Ed25519, refresh rotado"]
        serverinfo["serverinfo / health"]
    end

    subgraph campo["Campo y sincronización"]
        sync["sync<br/>push, pull, bootstrap, change_seq"]
        attachments["attachments<br/>BlobStore, presign/commit, GC"]
        forms["forms<br/>DSL, validación, XLSForm"]
        jobs["jobs<br/>cola SKIP LOCKED + lease"]
        privacy["privacy<br/>consentimientos Ley 1581"]
        geo["basemaps / layers"]
        equip["equipment<br/>equipos, SST, combustible, transporte"]
        bo["backoffice<br/>Admin por org, exportaciones, PDF"]
    end

    subgraph costos["Módulo de costos"]
        projects["projects<br/>cronograma MSPDI, avance"]
        budgets["budgets<br/>pieza 3"]
        matrix["matrix<br/>pieza 4"]
        control["control<br/>pieza 5 + CPI de 6a"]
        costs["costs<br/>libro, pieza 6a"]
        contracts["contracts<br/>pieza 6b"]
        materials["materials<br/>pieza 6c (PR #84)"]
        labor["labor<br/>pieza 6d (tareo)"]
        closing["closing<br/>pieza 7a (cierre mensual, EAC)"]
        cashflow["cashflow<br/>pieza 7b (flujo de caja)"]
    end
    subgraph inv["Módulo de inventario"]
        inventory["inventory<br/>catálogos, solicitudes y despacho"]
    end
    subgraph corresp["Módulo de correspondencia"]
        correspondence["correspondence<br/>piezas C1 (registro y directorio), C2 (ingesta IMAP), C3 (Microsoft Graph) y C4a (seguimiento)"]
    end

    ninja --> authn & sync & attachments & privacy & geo & equip & projects & jobs & serverinfo
    web --> projects & budgets & matrix & control & costs & contracts & materials & labor & closing & cashflow & correspondence & inventory & equip & core
    adm --> bo
    wk --> jobs
    sync --> forms & projects
    projects --> budgets & matrix
    matrix --> budgets
    control --> budgets & matrix & projects & equip & contracts & closing
    costs --> budgets & matrix & attachments & contracts & materials & labor & closing
    contracts --> budgets & costs & control & matrix & attachments & closing
    materials --> costs & budgets & attachments & closing
    labor --> costs & budgets & attachments & materials & closing
    closing --> control & costs & materials & matrix & projects & budgets & equip & bo & cashflow
    cashflow --> control & closing & costs & projects & budgets & equip & bo
    correspondence --> projects & attachments & materials & bo
    campo & costos & corresp & inv --> core
```

Las flechas son importaciones reales entre paquetes (sin contar pruebas). Todos dependen de `core`. `closing` usa los cargadores del control para la foto, `lock_project` de `materials` y el acceso a la obra de `costs`; los caminos que escriben en el libro (`costs`, `contracts`, `materials`, `labor`) lo llaman para la guardia de fechas, y `control` para el rango de EAC y el enlace a la foto oficial. `cashflow` (7b) reutiliza los cargadores del control, los meses y el EAC de `closing` y el acceso a la obra de `costs`; `closing.services` lo llama al cerrar para guardar el flujo en la foto (a nivel de paquete es un ciclo, no entre módulos: `cashflow` no importa `closing.services`).

## Núcleo transversal

| Componente | Responsabilidad | Archivos clave |
|---|---|---|
| `core` | Modelos (`core/models/*`), `RequestContext` inmutable resuelto una vez por request, políticas puras `can_*`, `scoped_qs`, matriz de acceso por sección, auditoría (`AuditEvent`), redacción de secretos, rate limit en BD, plantillas y estáticos de la web. | `context.py`, `policies.py`, `scoping.py`, `access.py`, `audit.py`, `scrub.py`, `ratelimit.py` |
| `authn` | Login con Argon2id (y `django-axes`), JWT EdDSA de 15 min con dos llaves vivas para rotar, refresh `selector.verifier` hasheado por dispositivo con detección de reuso. | `services.py`, `tokens.py`, `keys.py`, `auth.py` |
| `serverinfo`, `health` | `/v1/server/info` (versión de esquema, capacidades, `server_time`); `/v1/healthz` y `/v1/readyz`. | `capabilities.py` (`SCHEMA_VERSION = 2`) |

## Campo y sincronización

| Componente | Responsabilidad | Depende de |
|---|---|---|
| `sync` | `POST /v1/sync/push` síncrono y transaccional con CAS por `version`, idempotencia por `op_uuid` (`SyncOpLog`) y `pg_advisory_xact_lock` por organización; altas consecutivas en un `INSERT` multi-fila ([ADR-0041](../adr/0041-ingesta-por-grupos-y-carga-abierta.md)); `GET /v1/sync/pull` y `/v1/sync/bootstrap` por cursor `change_seq`; purga de tombstones. Valida cantidades y avance de tareas del registro. | `forms`, `projects`, `authn`, `serverinfo` |
| `attachments` | Puerto `BlobStore` (S3 y localfs), presign con checksum, commit verificado con `HEAD`, descarga prefirmada, GC de subidas sin confirmar, subida web de soportes (`store_upload`). | `serverinfo` |
| `forms` | Definiciones declarativas (`suno/form@1`), DSL de visibilidad sin efectos, validación de respuestas, importación XLSForm acotada. Paridad con la app por `openapi/fixtures/forms_parity.json`. | `sync` |
| `jobs` | Cola en Postgres con lease, heartbeat, reaper, `dead_letter`, periódicos por organización; `GET /v1/jobs/{id}` con salida redactada. | — |
| `privacy` | `POST /v1/consents`: prueba de la autorización del titular (Ley 1581). | — |
| `basemaps`, `layers` | Mapas base MBTiles ráster y capas GeoJSON por organización; descarga por URL prefirmada. | `attachments` (puerto) |
| `equipment` | Equipos y colecciones, ficha técnica y hoja de vida, QR, lecturas, preoperacionales, mantenimiento, combustible, transporte, informes de uso y costo horario. API para la app y vistas web. | `budgets` |
| `backoffice` | Admin aislado por organización, revisión de registros, exportación CSV/XLSX/GeoJSON/GeoPackage/PDF con `safe_cell`, derechos del titular. | `sync`, `forms`, `authn` |

## Módulo de costos

Se construyó por piezas, cada una con su spec y plan en [`plans/`](../../plans/). El cálculo no se guarda: se hace al pedir la página ([ADR-0026](../adr/0026-calculo-de-control-al-momento.md)); la excepción es la foto de cada mes cerrado (7a, [ADR-0042](../adr/0042-cierre-mensual-por-obra.md)).

| Pieza | Paquete | Responsabilidad | Spec |
|---|---|---|---|
| Etapa 1 | `projects` | Proyectos, importación del cronograma MS Project (MSPDI) en dos pasos, calendario laboral, Gantt SVG, responsables, `GET /v1/projects/tasks` para la app, % de avance desde registros validados. Curva de avance físico (`progress_curve.py`, pestaña del Cronograma): programado por días hábiles de la línea base de las hojas y real con un punto por versión importada, guardado en `ScheduleImport.summary["progress"]` al aplicarla ([ADR-0062](../adr/0062-curva-de-avance-en-el-cronograma.md)). | `2026-10-30-costos-etapa1-cronograma-design.md` |
| 3 | `budgets` | Presupuestos por proyecto con versión contractual y vigente; ítem estable (`BudgetItem`) + valores por versión; cargos AIU/IVA (`totals.py`); importación de `.xlsx` con mapeo; comparación contractual × vigente. | `2026-11-01-costos-pieza3-presupuesto-design.md` |
| 4a / 4b | `matrix` | Árbol de ubicaciones, matriz ítem × tarea (cantidad planeada), avance por cantidades ponderado por costo, ejecutado validado; cantidades por fila con GPS y hora (4b) y catálogo de ítems para la app. | `2026-11-03-costos-pieza4-matriz-design.md`, `2026-11-09-costos-pieza4b-cantidades-design.md` |
| 5 | `control` | Valor ganado: PV, EV, SV, SPI, curva S en SVG, desglose por capítulo, tarea, ubicación e ítem, Excel. Cargador con número fijo de consultas. | `2026-11-11-costos-pieza5-control-design.md` |
| 6a | `costs` + `control/actual_cost.py` | Libro de costos (borrador → aprobado, reverso), importación Excel con vista previa firmada, costos automáticos (equipos propios y transporte); AC, CV, CPI, EAC, VAC, TCPI en Control. | `2026-11-12-costos-pieza6a-costo-real-design.md` |
| 6b | `contracts` | Subcontratos y destajos, otrosíes, actas con cantidad propuesta desde lo validado, anticipo, retención, descuentos, liquidación; el acta aprobada pasa al libro. PDF para firmar. | `2026-11-14-costos-pieza6b-contratos-design.md` |
| 6c | `materials` (PR #84, v0.20.0) | Catálogo de materiales de la organización, bodegas por proyecto, compras, salidas, devoluciones, traslados, ajustes por conteo y cortes de consumos; kárdex al promedio ponderado móvil. | `2026-11-15-costos-pieza6c-materiales-design.md` (en la rama de #84) |
| 6d | `labor` | Registro de trabajadores (datos mínimos), jornal y factor prestacional con vigencia, asignaciones, planillas de tareo con cuadrícula semanal y vista por día, tope de 1,5 jornales entre obras, aprobación con PDF firmado y costo estimado por destino en el libro; importaciones de trabajadores, tareo y nómina; conciliación con la nómina real (sin tocar el libro). | `2026-11-18-costos-pieza6d-tareo-design.md` |
| 7a | `closing` | Cierre mensual por obra: validaciones (borradores que bloquean, actas que avisan), foto versionada e inmutable del control (obra, capítulos e ítems) con huella y versión del cálculo, reapertura con motivo, guardia de fechas que corre al primer día abierto lo aprobado con fecha de un mes cerrado (`CostEntry.document_date`), cuatro EAC por método como rango, informe de excepciones, gráficas de evolución, Excel de la foto y de la serie, y la vista de la organización con "Cerrar seleccionadas" ([ADR-0042](../adr/0042-cierre-mensual-por-obra.md)). | `2026-11-29-costos-pieza7a-cierre-design.md` |
| 7b | `cashflow` | Flujo de caja proyectado por obra: pagos esperados de lo causado con "Días de pago" de la organización (nómina y tareo el mismo día, actas por su neto, bodega al comprar), anticipos y retenciones por devolver de los contratos, costo por ejecutar repartido con el valor planeado restante de las fechas actuales; cinco indicadores, gráfica, tabla y Excel; la proyección se guarda en la foto del cierre (`calc_version 7b.1`) y la desviación se mide contra ella; página "Organización" para "Días de pago" ([ADR-0043](../adr/0043-flujo-de-caja-proyectado.md); hoy ⚙ Configuración ▸ De la organización ▸ General, ADR-0057). | `2026-12-05-costos-pieza7b-flujo-design.md` |

Todas las páginas del módulo usan la sección **Costos** o **Presupuestos** de la matriz de acceso ([ADR-0022](../adr/0022-matriz-de-permisos-por-seccion.md)); el tareo usa la sección **Mano de obra** ([ADR-0040](../adr/0040-seccion-mano-de-obra-separada-de-costos.md)); el agente de campo recibe 404. Las decisiones que dan forma al módulo están en los ADR 0026–0036, 0039, 0040, 0042 y 0043. El modelo de datos está en [`modelo-datos-costos.md`](modelo-datos-costos.md).

## Módulo de correspondencia

Registro de la correspondencia de cada obra, en piezas con su spec y plan en [`plans/`](../../plans/) ([ADR-0044](../adr/0044-registro-de-correspondencia.md)). Usa la sección **Correspondencia** de la matriz de acceso. `correspondence` depende de `projects` (acceso a la obra y `WorkCalendar` para los días hábiles), `attachments` (almacén de blobs y URL prefirmadas), `materials` (`lock_project`) y `backoffice` (exportación a Excel). El modelo de datos está en [`modelo-datos-correspondencia.md`](modelo-datos-correspondencia.md).

| Pieza | Paquete | Responsabilidad | Spec |
|---|---|---|---|
| C1 — Registro y directorio | `correspondence` | Comunicaciones por obra con radicado `PREFIJO-E\|S-AAAA-NNNN` (consecutivo por obra, sentido y año), directorio de entidades y contactos de la organización, tipos con plazos en tres niveles (tipo, obra, entidad) en días hábiles con festivos de Colombia o calendario, control de respuestas en ambos sentidos con estado derivado (Python y SQL), tablero, carga manual o desde `.eml` en dos pasos con soportes inmutables, detalle con historial y Excel. | `2026-12-09-correspondencia-c1-registro-design.md` |
| C2 — Ingesta de correo por IMAP | `correspondence` (`imap`, `mail_net`, `mail_secrets`, `classify`, `mail_ingest`, `mail_sync`, `mail_accounts`, `mail_rules`, `mail_inbox`, `mail_views`) | Cuentas de la organización (Hostinger, Gmail, Workspace) con contraseña cifrada; lectura periódica de solo lectura de Recibidos y Enviados con cursor por `UIDVALIDITY`/UID, arriendo por cuenta, espera creciente y pausa; clasificación por hilo, radicado reservado, reglas, modo y obra por defecto; radicación automática con el servicio de C1 y el usuario "Ingesta de correo"; bandeja "Por clasificar". Depende además de `jobs` (periódico y job puntual). | `2026-12-12-correspondencia-c2-imap-design.md` |
| C3 — Microsoft 365 y Outlook | `correspondence` (`mail_reader`, `imap_reader`, `graph_reader`, `ms_config`, `ms_http`, `ms_throttle`, `ms_identity`, `ms_graph`, `ms_connect`, `ms_views`) | Segundo lector de correo, por Microsoft Graph con permisos delegados de solo lectura. Conexión con código de autorización, PKCE, `state` y `nonce` de un solo uso; token de renovación cifrado como las contraseñas de C2; lectura por fecha y luego con `messages/delta`; hilo también por conversación de Outlook; buzones compartidos. `mail_sync` es común a los dos lectores. | `2026-12-15-correspondencia-c3-microsoft-design.md` |

**Seguimiento (C4a, [ADR-0048](../adr/0048-seguimiento-de-correspondencia-dentro-de-suno.md)).** `followup_rules.py` (puro: cortes en días hábiles, secciones, semáforo), `assignees.py` (quién puede ser responsable), `followup.py` (asignar, prorrogar y configurar), `followup_queries.py` (secciones en SQL, lista y contador) y `followup_views.py` ("Mis pendientes", lista, Excel y "Seguimiento"). `core/menu.py` usa `followup_queries.urgent_count` para el contador del menú (filtrado por la obra elegida, ADR-0058): es la única dependencia de `core` hacia este módulo, y por eso `followup_queries` no importa los servicios. SUNO no envía correos.

**Entregables (C4b, [ADR-0049](../adr/0049-entregables-de-correspondencia.md)).**
- `deliverable_rules.py` (puro): estado, sentido para el seguimiento y fechas de las series.
- `deliverables.py`: crear (también desde un oficio), editar, reprogramar, responsable, entregas, cerrar y anular.
- `deliverable_series.py`: vista previa, crear, editar y cancelar series.
- `deliverable_queries.py`: estado en SQL, abiertos, lista y lecturas del detalle.
- `deliverable_calendar.py`: el mes de la obra.
- `deliverable_forms.py` y `deliverable_views.py`: la web.

`followup_queries` suma los entregables a "Mis pendientes", al contador y a la lista de todas las obras. Importa `deliverable_queries`, que no importa servicios; así `core.menu` no arrastra ningún servicio.

## Módulo de inventario

Inventario de obra por proyecto ([ADR-0054](../adr/0054-inventario-por-proyecto.md)). Usa la sección **Inventario** de la matriz de acceso, con rol propio en cada proyecto ([ADR-0047](../adr/0047-rol-por-proyecto-en-los-accesos.md)). `inventory` solo depende de `core`. Los catálogos se editan en el Admin (`core/admin.py`, `InventoryCatalogAdmin`: sin borrado físico, cada cambio auditado) y en `/plataforma/inventario/`.

| Paquete | Responsabilidad |
|---|---|
| `inventory` (`services.py`, `forms.py`, `views.py`) | Catálogos (unidades, categorías, artículos, proveedores, lugares, unidades serializadas) y solicitudes de insumos: solicitar, aprobar o rechazar, despachar y recibir, con bloqueo de la fila, capacidad por proyecto y auditoría. Despachar graba el único asiento del libro (`InventoryMovement`, solo inserción). Entradas, conteos, reversas y saldos llegan en una fase posterior. |

## Navegación por proyecto (selector global)

La barra superior de la web lleva un selector «Todos los proyectos» / un proyecto ([ADR-0056](../adr/0056-selector-global-de-proyecto.md)). La elección vive en la sesión; `?proyecto=<uuid>` la cambia y las páginas de un proyecto la fijan.

| Pieza | Responsabilidad |
|---|---|
| `core/policies.py` (`selectable_project_ids`) | Proyectos elegibles, sin consultas: todos con un acceso de toda la organización en una sección que trabaja por proyecto (`SELECTOR_PROJECT_SECTIONS`); si no, la unión de los accesos por proyecto (ADR-0047). Registros de campo, Formularios y Mapas no cuentan. |
| `core/context.py` (`web_request_context`) | El `RequestContext` de la web, memorizado en la request: lo usan las vistas de la plataforma y la barra, que así solo suma la consulta de proyectos elegibles. |
| `core/project_scope.py` | `project_choice(request, ctx)` y `selected_project(...)`: resuelve una vez por request la elección (página de proyecto > `?proyecto=` > sesión), descarta en silencio lo ajeno o sin acceso, y no filtra con un solo proyecto. La vista `select_project` (`/plataforma/elegir-proyecto/`) guarda y vuelve solo a rutas de `/plataforma/`. |
| `core/context_processors.py` | `project_selector`, perezoso, para el parcial `suno/_project_selector.html` que incluyen las seis plantillas con barra. |
| Módulos | Aplican su regla de acceso y después `selected_project`: `inventory.views`, `equipment` (lista, usos, costos, preoperacionales, combustible, transporte), `core.views` (Inicio), `maps` (entidades de formularios), `correspondence.followup_views`, `closing.org_views`; `materials.catalog_views` solo enlaza. |

Las pruebas de cada módulo heredan `core/tests/project_selector_support.SelectorContract`.

## ⚙ Configuración en dos niveles

Una sola entrada del menú, «⚙ Configuración» (`/plataforma/configuracion/`), con dos niveles ([ADR-0057](../adr/0057-configuracion-en-dos-niveles.md)): **del proyecto** (General: datos de la obra y niveles de ubicación; Correspondencia: prefijo, responsable y plazos) y **de la organización** (General: días de pago; Usuarios y accesos, que enlaza a `/plataforma/accesos/`; Mano de obra: factor prestacional; Correspondencia: tipos, cuentas, reglas y seguimiento). Cada pestaña es la vista de siempre en una ruta nueva bajo `…/configuracion/`, con el mismo nombre de ruta; las rutas viejas redirigen.

| Pieza | Responsabilidad |
|---|---|
| `core/settings_nav.py` | Qué pestañas ve cada persona: una función por pestaña con la misma cadena de comprobaciones de su vista (`core/policies.py`, `visible_projects`). `has_settings` decide la entrada del menú (`navigation.SETTINGS`): primero las pestañas de la organización, sin consultas; solo si no hay ninguna, si existe un proyecto con pestaña. |
| `core/settings_views.py`, `core/settings_urls.py` (`settings:`) | La portada (`home`: el proyecto elegido en la barra o la lista para elegir uno, y la organización) y las entradas del proyecto (`project`, `…/proyectos/<id>/configuracion/`) y de Correspondencia (`correspondence`), que llevan a la primera pestaña visible. No abren nada: sin pestañas, 403/404 como las páginas. |
| `core/templatetags/settings_tags.py` (`{% settings_nav %}`) | La cabecera común de las pestañas (nivel, pestañas y subpestañas), parcial `suno/settings/_nav.html`. |
| `core/legacy.py` (`moved`) | Las rutas viejas: 301 en `GET`/`HEAD` y 308 en lo demás, con los mismos argumentos y la query re-codificada; sin consultas ni CSRF (decide la ruta nueva). |
| `matrix`, `correspondence`, `correspondence_org`, `labor_registry`, `organization` | Se montan un nivel más arriba (`plataforma/` o `plataforma/proyectos/<id>/`) y cada patrón lleva su ruta completa: sus páginas de parámetros viven bajo `configuracion/` sin cambiar de nombre de ruta. Las de Microsoft (`correspondencia/microsoft/…`) no se mueven: están registradas en Microsoft Entra. |

## Menú lateral por áreas

El menú lateral agrupa las herramientas en **General · Planificación · Costos · Operación** y deja «⚙ Configuración» al final ([ADR-0058](../adr/0058-menu-lateral-por-areas.md)). Planificación y Costos pintan **cinco módulos de obra** (Cronograma; Presupuesto · Control de costos · Flujo de caja · Contratos, [ADR-0060](../adr/0060-menu-en-cinco-modulos-y-una-fila-de-pestanas.md)). La entrada de un módulo se pinta si alguna de sus pestañas abre y lleva a la primera que abra. Cada página pinta una sola fila con las pestañas de su módulo, y las acciones (Nuevo, Importar, Exportar) van como botones a la derecha. Las herramientas de obra son entradas de primer nivel: con un proyecto elegido en la barra abren la de ese proyecto; con «Todos», la vista de la organización si existe; si no, la última obra usada o la única posible, y si no hay ninguna, un aviso que pide elegir en la barra superior (un solo selector, [ADR-0059](../adr/0059-un-solo-selector-de-obra.md)). Las URL de siempre no cambian; la ficha del proyecto (`…/proyectos/<id>/ficha/`) y el elegidor (`/plataforma/elegir-obra/<herramienta>/`) son las únicas rutas nuevas.

| Pieza | Responsabilidad |
|---|---|
| `core/menu.py` | El inventario de herramientas (`TOOLS`): área, ruta de obra, vista de organización y **la misma cadena de comprobaciones de cada vista** (`core/policies.py` y la visibilidad de `visible_projects`, sin consultas). Los módulos (`MODULES`) agrupan herramientas como pestañas, y `MENU` es lo que se pinta: módulos en Planificación y Costos, herramientas en el resto. `destination` decide a dónde lleva cada entrada con la elección de la barra (`module_destination` para un módulo); `build_menu` arma los grupos (uno vacío no se pinta) y la insignia de Correspondencia, filtrada por la obra elegida (`followup_queries.urgent_count(project_id=…)`, una consulta con su punto de guardado); `module_tabs` da las pestañas de un módulo que abren en una obra; `project_areas` da las herramientas de una obra por área (la ficha); `active_key` marca la entrada del módulo por la ruta resuelta (`menu_key`). |
| `core/context_processors.py` (`sidebar_menu`) | El menú, perezoso, para `suno/_sidebar.html`: reutiliza el contexto, la elección y `platform_navigation` (memorizada en el contexto) que la vista ya resolvió. |
| `core/menu_views.py` (`platform_pick_project`) | El elegidor, de una herramienta o de un módulo (su primera pestaña que abre): solo las obras de la barra donde abre; con una obra elegida que la abre o con una sola posible, redirige; sin ninguna, 404. Elegir abre la herramienta, y la página de la obra fija la barra. |
| `core/templatetags/menu_tags.py` (`{% module_tabs %}…{% endmodule_tabs %}`) | La fila de pestañas del módulo (`suno/_module_tabs.html`): solo las vistas que abren, con la pestaña activa por la ruta, y a la derecha los botones de acción que van entre las etiquetas. Las subvistas llevan una segunda fila más pequeña (`.pj-segments`) en el `_nav.html` del módulo. El encabezado de la obra (`projects/_header.html`) ya no lleva pestañas. |
| `core/summary.py`, `core/notices.py` (parciales `suno/_summary_cards.html`, `suno/_notices.html`, `suno/_flag.html`) | Resumen y avisos de una página de módulo ([ADR-0061](../adr/0061-resumen-arriba-y-avisos-en-tres-niveles.md)): de 3 a 5 tarjetas arriba (`Card`, cifras con `money_short` y el valor completo en el `title`), una sola franja de avisos plegada bajo las pestañas (`Notice`, de más grave a menos grave en tres niveles fijos) y la marca «⚠» en la fila o cifra afectada. Cada módulo arma sus tarjetas y avisos en un `summary.py` puro (`control`, `contracts`, `costs`, `budgets`, `cashflow`, `projects`) con lo que su vista ya calcula. |
| `core/attention.py`, `core/attention_views.py` (`platform_attention`, parciales `suno/_attention_list.html`, `suno/_bell.html`) | «Por atender» ([ADR-0063](../adr/0063-por-atender-y-campana.md)): cinco contadores por obra (contratos vencidos, correspondencia urgente, validado sin pagar, cierres pendientes, costos por aprobar), cada uno con la regla de su módulo y calculado solo donde abre la página a la que enlaza (`Tool.opens_in`). Variantes por varias obras con `GROUP BY` (`core/counting.py`): 20 consultas con todos los permisos, para una obra o para muchas. La campana de la barra es un enlace sin número a `/plataforma/por-atender/` (lo de todas las obras de la persona, por obra); no se calcula en cada página. `costs/inbox.py` concentra la regla de «Por aprobar». |
| `projects.views.overview` | La ficha: «Por atender» de la obra arriba (si algún contador le aplica a la persona; si no hay nada, «Nada pendiente.»), datos, avance del cronograma y accesos a las herramientas que abren, por área. La lista de Proyectos enlaza a ella. |
| `projects.views.progress_curve` (`projects/progress_curve.py`) | Cronograma ▸ Curva de avance ([ADR-0062](../adr/0062-curva-de-avance-en-el-cronograma.md)): el mismo acceso que el cronograma. Arriba, % programado, % real y diferencia (⚠ si el real va más de 5 pp atrás); debajo, la curva SVG con el estilo de la de Control y sus tablas plegadas. Dos consultas por `scoped_qs`. Las versiones aplicadas antes de la curva se completan con `manage.py backfill_schedule_progress`. |
| `core/project_scope.py` (`_back`, `page_project_filter`) | Al cambiar de obra en la barra desde una herramienta de obra, la misma herramienta en la obra nueva (o su ficha); con «Todos», su vista de organización o la lista. El filtro propio de Equipos (`?project=`) y de los pendientes (`?obra=`) mueve la barra; un valor que no se puede elegir se ignora (`page_project_filter`). |

`core/tests/test_menu_by_areas.py` exige, para nueve perfiles y tres elecciones, que cada entrada (herramienta o módulo) se pinte si y solo si su destino abre (200). La entrada de un módulo, con una obra elegida, debe llevar a la primera pestaña que abre. El menú debe costar lo mismo con dos obras que con veinte, como mucho tres consultas. `core/tests/test_module_tabs.py` cubre las pestañas por permiso, los botones de acción y los segmentos viejos del elegidor.

## Tablas anchas y Gantt

Convención de la web ([ADR-0064](../adr/0064-tablas-anchas-y-gantt-en-dos-paneles.md)), solo CSS en `projects.css` y marcado en las plantillas:

| Pieza | Responsabilidad |
|---|---|
| `.pj-scroll` | Contenedor de toda tabla ancha: desplazamiento propio en las dos direcciones, del alto de la pantalla menos la barra superior, con los `thead th` fijos arriba. Sin alto propio en avisos, advertencias de Control y formularios `.ctr-form`; al imprimir, sin alto ni celdas fijas. |
| `pj-freeze-1`, `pj-freeze-2` (clases de la tabla) | Primera columna fija, o código (`--pj-freeze-w`) y descripción fijos, con fondo de la fila (`--pj-row-bg`) y sombra en el borde. |
| `.pj-clamp` | Descripción de texto en 2 líneas, con el texto completo en `title`. |
| `suno/projects/gantt.html` + `suno/js/gantt.js` | Gantt en dos paneles con un solo desplazamiento: nombres en HTML fijos a la izquierda (columna redimensionable con puntero o flechas), diagrama SVG con la regla de fechas fija arriba, abre centrado en la fecha de corte y tiene el botón «Ir a la fecha de corte». |

## Pruebas y guardias de arquitectura

- `core/tests/test_architecture.py`: falla si un servicio usa `Model.objects` sin `scoped_qs` (RD-11).
- Presupuesto de consultas (`assertNumQueries`) en push, pull, control, contratos y materiales.
- `closing/tests/test_writer_registry.py`: recorre el código con `ast` y falla si una función que escribe en el libro de costos no está en `closing.dates.LEDGER_WRITERS` (y llama a la guardia de fechas) ni en `DRAFT_WRITERS` (ADR-0042).
- `infra/scripts/check_naming.py`: guardia contra los nombres anteriores del proyecto y del concepto (ver ADR-0024 y ADR-0025).
- Mapa de hallazgos H-01…H-21 → prueba: [`../seguridad/hallazgos-tests.toml`](../seguridad/hallazgos-tests.toml).
