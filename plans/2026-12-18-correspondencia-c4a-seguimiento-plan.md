# Correspondencia — Pieza C4a (responsables y seguimiento de vencimientos dentro de SUNO): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que cada comunicación tenga un responsable (con uno por defecto por obra, también en la ingesta de C2 y C3), que cada persona vea en una página "Mis pendientes" lo que vence o ya venció en todas sus obras, con un contador en el menú lateral, el escalamiento a los Gestores y la prórroga de la Ley 1755. Todo dentro de SUNO, sin enviar correos.

**Architecture:** Una migración `core` (`0041_correspondence_followup`, después de la `0039_mail_message_repeat` de la PR #215 (#182)) agrega el responsable y la prórroga a `Communication`, la marca "Ley 1755" a `CommunicationType` y dos tablas de configuración (`CorrespondenceSettings` de la organización y `ProjectCorrespondenceSettings` de la obra). En `server/suno/correspondence/`: reglas puras (`followup_rules.py`: cortes en días hábiles, secciones y semáforo), quién puede ser responsable (`assignees.py`: una sola expresión SQL que usan el formulario, los servicios, "Mis pendientes" y el contador), los servicios (`followup.py`: asignar, prorrogar y configurar), las consultas (`followup_queries.py`: secciones en SQL iguales a las puras, lista filtrable y contador en una consulta) y la web (`followup_views.py` y cambios en `views.py`, `org_views.py`, `forms.py`, `export.py`). El contador se calcula en `core/navigation.platform_navigation`.

**Tech Stack:** Django 5.2, PostgreSQL 16, plantillas de Django sin JavaScript (ADR-0020), `unittest`/`django.test` corridos con pytest en Docker. **Sin dependencias nuevas.**

**Spec:** `plans/2026-12-18-correspondencia-c4a-seguimiento-design.md` (aprobada el 2026-12-18). Planes de referencia de formato: `plans/2026-12-12-correspondencia-c2-imap-plan.md` y `plans/2026-12-09-correspondencia-c1-registro-plan.md`.

**Nota del 2026-12-26:** la rama pasó encima de la PR #222 (roles por proyecto), que trae la migración `0040_project_scope_role` y el ADR-0047. La de C4a pasa a ser la `0041_correspondence_followup`, que depende de esa, y su ADR el 0048. Lo que sigue conserva la historia del plan con los números nuevos.

**Rama y worktree:** `feat/correspondencia-seguimiento` en `C:\Users\gabri\APP\wt-server-c4a`. **El plan asume ya fusionados en `master`:** C3 (PR #210, `d9e7b55`), la `0038_communication_message_id_md5` (PR #212) y, sin fusionar aún al empezar, la PR #215 (`615d5e1`, #182), de la que parte la rama y que agrega la `0039_mail_message_repeat`. La migración de C4a es la `0041` y depende de esa `0039`. Un correo con `repeat_number > 0` nunca se radica solo. El responsable por defecto de la ingesta va en `mail_ingest.filing_data`, el paso común de IMAP (`imap_reader.py`) y Microsoft Graph (`graph_reader.py`); ninguna de las dos toca esa función. El controlador pasa la rama a `master` cuando se fusione #215. Todos los comandos se corren desde la raíz del worktree. Sin push ni PR.

---

## Decisiones del plan (⚑ para revisar)

La spec fija qué se hace; estas decisiones fijan cómo. En el cuerpo del plan aparecen como ⚑D1…⚑D28. Las marcadas **(corrige la spec)** cambian algo que la spec da por hecho y que el código contradice; las marcadas **(interpreta la spec)** eligen entre dos lecturas posibles.

| # | Tema | Lo que hace el plan | Por qué | Alternativa descartada |
|---|---|---|---|---|
| D1 | Dónde vive el código | Puro en `followup_rules.py`; responsables en `assignees.py`; servicios en `followup.py`; consultas en `followup_queries.py`; páginas de la organización en `followup_views.py`. Modelos en `core/models/correspondence.py` (son del mismo módulo). Sin JavaScript. CSS: tres reglas `co-signal-*` en `projects.css` y `.nav-count` en `web.css` (con su `?v=`). | Un archivo por responsabilidad, como C2. `services.py` ya tiene 850 líneas. | Todo en `services.py` y `queries.py`. |
| D2 | **"Tomar" una comunicación (spec §2) (corrige la spec)** | La spec supone que `ASSIGN` es del Gestor. En `core/access.py` el **Colaborador ya tiene `ASSIGN`** en `CORRESPONDENCE` (C1 lo usa para "ligar respuestas"). No se cambia la matriz de ningún rol. Dos políticas puras: `can_reassign_correspondence` = `ASSIGN` **y** `REVIEW` (solo el Gestor; mismo patrón que `can_modify_record`, donde `REVIEW` es "actuar sobre el trabajo de otro") y `can_take_correspondence` = `ASSIGN` y el responsable **efectivo** vacío o propio (el servicio se lo pasa ya resuelto: la política sigue sin I/O, ADR-013). El Colaborador solo se asigna a sí mismo o suelta la suya; al radicar puede aceptar el responsable por defecto de la obra. | Es la opción mínima: cero cambios en la matriz y en los grants existentes. Usar `ASSIGN` a secas habría dejado al Colaborador reasignar a cualquiera. | Una capacidad nueva `TAKE` en la matriz (cambia `CAPABILITY_MATRIX`, `section_role_pairs_q` y el contrato de accesos). |
| D3 | Quién es asignable (spec §1.1) | Usuario **activo**, **miembro** de la organización, con concesión **activa** de Correspondencia **y** de Proyectos que cubran la obra. Incluye al rol Consulta (la spec dice "pueda leer"). Una sola regla (`assignees._covers`) para el formulario, los servicios, "Mis pendientes", el contador y la ingesta. | La spec nombra solo Correspondencia, pero sin Proyectos el responsable no puede abrir la comunicación (`access.readable_projects` exige las dos). | Solo la concesión de Correspondencia. |
| D4 | Firmas de los servicios | `assign(ctx, project, communication_id, user_id)` y `extend(ctx, project, communication_id, new_due_on, reason, notice_number="")`, en vez de `assign(ctx, communication, user)`. | Convención de C1: el proyecto ya resuelto da el 404 de alcance y el bloqueo proyecto → comunicación. | La firma literal de la spec. |
| D5 | Capacidades de las demás acciones | Prorrogar = `SCHEDULE` (`can_extend_correspondence`: los plazos ya son `SCHEDULE`). Responsable por defecto = `can_manage_correspondence_terms` (la misma página de Configuración de la obra). Configuración de la organización = `SCHEDULE` sin proyecto, o sea alcance de toda la organización (`can_manage_correspondence_followup`). Ver "Sin responsable" = `ASSIGN` con cualquier alcance; ver "Escaladas" = `ASSIGN` y `REVIEW` con cualquier alcance. | Solo el Gestor tiene `SCHEDULE` y `REVIEW`; nada cambia en la matriz. | Reusar `can_manage_correspondence_directory` (pide `DELETE`, que no tiene que ver). |
| D6 | **Secciones de "Mis pendientes" (interpreta la spec)** | Las secciones 1 a 5 son de lo que **debemos** (entrantes); la 6 es lo que **nos deben** (salientes) vencido. "Sin responsable" (4) y "Escaladas" (5) son entrantes. El contador (1 + 2 + 5) solo cuenta entrantes. | Con la regla "la primera sección que aplique", una saliente vencida a mi cargo caería siempre en la 1 y la 6 quedaría vacía. | Que 1–5 incluyan salientes. |
| D7 | Días hábiles en SQL | Los umbrales se convierten en **fechas de corte** en Python (`deadlines.business_days_back`): "lleva N o más días hábiles de atraso" equivale a "fecha límite ≤ corte". Así las secciones son condiciones sobre columnas (`followup_queries.section_filters`), excluyentes entre sí, y no hace falta el `state` anotado de C1: entre las abiertas, vencida es `response_due_on < hoy`. Una prueba recorre todas las fechas y comprueba la equivalencia. | PostgreSQL no conoce los festivos de Colombia; una tabla calendario sería una pieza nueva. Comparar columnas usa el índice de D25. | `generate_series` con los festivos como parámetro, por fila. |
| D8 | **Contador en una sola consulta (spec §4)** | El contador necesita los umbrales de la organización (otra tabla) y fechas que solo Python sabe calcular. La consulta lleva como parámetro el arreglo con los 120 cortes posibles de hoy y toma la posición N con la configuración como subconsulta: `(ARRAY[…])[(SELECT escalate_after…)]`. "Mis pendientes" y la lista leen la configuración aparte y usan fechas ya calculadas, con la misma función de condiciones. | Cumple "a lo sumo una consulta por página" sin caché entre procesos (no hay `CACHES` configurado: un `LocMemCache` daría valores distintos por worker). | Dos consultas (la fila de configuración y el conteo): algo más simple, pero contradice la spec. Si la revisión prefiere esa, se quita `followup_queries._cut` y la prueba pasa a "≤ 2". |
| D9 | Contador barato y a prueba de fallas | Filtra antes `direction = IN` y fecha límite entre el corte de las antiguas y hoy (todo lo urgente vence hoy o antes). Corre en un punto de guardado (`transaction.atomic()`): una excepción se registra con `logger.exception`, el menú sale sin número y la conexión sigue usable. `navigation` lo pide solo si el usuario tiene la sección. | Un error de BD dentro de una transacción la deja abortada; sin el punto de guardado, el resto de la página fallaría. | `try/except` sin punto de guardado. |
| D10 | Consultas de "Mis pendientes" | Una para la configuración, una agregada con el total de cada sección y de las antiguas, y una por sección **no vacía** (máximo 6, con `LIMIT 50`). Constante con 50 o 5000 comunicaciones. | La spec pide un número constante; traer todas las filas para repartirlas en Python crecería con los datos. | Una consulta con todas las filas. |
| D11 | Renglón de las antiguas (spec §3.2) | Cuenta las antiguas que caerían en **mis** secciones, dice "hace 30 o más días hábiles" (la spec decía "más de 30", pero su regla es N o más) y enlaza a `pendientes/todas/?seccion=antiguas`, que muestra exactamente esas. | El renglón y la lista deben dar el mismo número. | Enlazar a "todas las vencidas hace más de N" de las obras (incluiría las de otros). |
| D12 | Lista filtrable (spec §3.3) | En `/correspondencia/pendientes/todas/`, con los filtros de la spec más `seccion` (cada "Ver todas" filtra la sección exacta). Exportar: solo las obras donde el usuario tiene `EXPORT` (Gestor y Consulta, como el registro de C1); el Colaborador no ve el botón. Audita `communication.exported` con `target = organization:<id>`. | Una sola definición de sección para la página y la lista. | Traducir cada sección a filtros aproximados. |
| D13 | Issue #163 | #163 pide el registro de todas las obras **y** un tablero agregado. El plan agrega el estado "Todas (también cerradas)" a la lista (el mismo código, sin el filtro de abiertas) y deja el tablero agregado en el issue, que se retitula. | Cubre el registro de la organización con una línea de código; el tablero es otra pieza. | Cerrar #163 solo con las pendientes. |
| D14 | Reglas de la prórroga que la spec no fija | La nueva fecha debe ser **posterior a la actual** y **no anterior a hoy**. El aviso se escribe por **radicado** (como "Ligar respuesta"); debe ser saliente, no anulada y de la misma obra. El aviso no se bloquea (no se modifica). | Una prórroga que acorta el plazo o que ya pasó no tiene sentido. Sin JavaScript, el radicado es la forma de elegir otra comunicación que ya usa C1. | Un desplegable con todas las salientes. |
| D15 | **Tope de la Ley 1755 por encima de 120 días (corrige la spec)** | `deadlines.due_date` rechaza más de 120 días; el doble de un plazo de 61 a 120 días pasaría de ese tope. Se agrega `doubled_due_date` (hasta 240) con el mismo algoritmo. Si el plazo resuelto hoy no trae días (un tipo editado), el tope es el doble de la distancia en días calendario entre el recibo y la fecha límite original. | La spec calcula `received_on + 2 × días`; con `due_date` daría `ValueError` (500). | Limitar la prórroga a 120 días. |
| D16 | `CHECK` del motivo de la prórroga | `char_length(extension_reason) >= 10` con `Length` en el `CheckConstraint`, como pide la spec. Comprobado aparte con Django 5.2 y PostgreSQL 16: se serializa en la migración y rechaza 9 caracteres. Si aun así `makemigrations` fallara, se cae a `~Q(extension_reason="")` (como `communication_void_ok` de C1) y se anota. | La spec lo pide en la BD. | Solo en el servicio. |
| D17 | Quitar "requiere respuesta" a una prorrogada | `update_communication` lo rechaza con un mensaje. | El `CHECK` `original_due_on → requires_response` daría `IntegrityError` (500). | Borrar la prórroga en silencio. |
| D18 | Migración | `RunPython` al final (las FK diferidas de `CommunicationType` dejarían eventos pendientes antes de un `ALTER TABLE`). La reversa **no** borra los dos tipos sembrados: pueden tener comunicaciones (`PROTECT`) y C1 los acepta como tipos normales; al volver a aplicar no se duplican (`ignore_conflicts` contra el `UNIQUE` sin mayúsculas). | ADR-0025: reversible y aplicable con la versión anterior corriendo. | Borrar los tipos al revertir. |
| D19 | Semáforo con 0 días hábiles | Si una vencida lleva 0 días hábiles de atraso (venció el viernes y hoy es sábado), el texto es "Venció el dd/mm/aaaa"; si una que vence pronto está a 0 días hábiles (hoy sábado, vence el domingo), "Vence el dd/mm/aaaa". | "Vencida hace 0 días hábiles" confunde. | El texto literal con 0. |
| D20 | Contador accesible y visible | `<span class="nav-count" aria-hidden="true">3</span><span class="sr-only">, 3 pendientes urgentes</span>`; en el menú colapsado (768–1100 px) el número queda en la esquina del ícono. | `aria-label` en un `span` sin rol no lo leen todos los lectores. El menú colapsado pone `font-size: 0` a los enlaces. | `aria-label`. |
| D21 | **Pestaña "Seguimiento" (interpreta la spec §5.5)** | Va en la subnavegación de **Correspondencia** de la organización (`/correspondencia/seguimiento/`), no en la página "Organización". | La edita el Gestor de Correspondencia de toda la organización; "Organización" es de `can_manage_organization` (otra persona). | La página "Organización". |
| D22 | Responsable en "Editar" | El campo pasa por `apply_assignment` en la misma transacción de la edición (con su auditoría `communication.assigned`), y solo si el usuario **cambió** el campo: si el responsable perdió el acceso, la casilla sale vacía y guardar otra cosa no lo borra. Para el Colaborador, si la comunicación es de otra persona, el campo sale fijo. | Mismas reglas de §2 por cualquier camino. | Ignorar el campo al editar. |
| D23 | Anuladas | Una anulada no se asigna (mensaje); al anular se conserva el responsable (spec). | No hay nada que seguir. | — |
| D24 | Historial | `communication.assigned` guarda `from`/`to` (ids) y `from_name`/`to_name`; `communication.extended` guarda las fechas. El detalle los muestra ("De Ana a Luis", "Nueva fecha límite: …"). | El nombre del momento queda aunque el usuario cambie de nombre. | Resolver los nombres al mostrar. |
| D25 | Índice | Índice parcial `communication_open_due_idx (project, response_due_on) WHERE requires_response AND voided_at IS NULL AND closed_without_response_at IS NULL`. | "Mis pendientes" y el contador filtran exactamente eso. | Sin índice (lo decide la prueba de rendimiento). |
| D26 | "Tomarla" desde "Mis pendientes" | El botón manda `volver=pendientes` y la vista solo acepta ese valor (lista blanca, sin redirección abierta). | El usuario sigue en su lista. | Volver siempre al detalle. |
| D27 | Siembra de tipos | `DEFAULT_COMMUNICATION_TYPES` (C1) no cambia; los tipos nuevos van en `STATUTORY_COMMUNICATION_TYPES` y `STATUTORY_TYPE_NAMES`. Las pruebas de C1 que contaban 7 tipos de una organización nueva pasan a 9. | La prueba de C1 compara la copia congelada de `0035` con la constante. | Cambiar la forma de la tupla de C1. |
| D28 | Ingesta (spec §5.7) | `mail_ingest.filing_data` (común a IMAP y Graph) pone `assignee_id = default_assignee_id(ctx, project)`, que ya filtra por asignable; `_create` lo valida otra vez en la misma transacción y la auditoría `communication.registered` lleva `assignee` (también en lo manual). | Un solo punto para los dos lectores. | Asignarlo después de radicar. |

---

## Convenciones del repositorio que hay que respetar

- Tests con `unittest`/`django.test` (los corre pytest); los que tocan BD usan `suno/core/tests/dbsupport.py` (`setUpModule = setup_test_database`, `tearDownModule = teardown_test_database`, `skip_without_db`). **Ningún módulo de producción usa `Model.objects` ni `_default_manager`** (siempre `scoped_qs(ctx, Model)`); las migraciones y las pruebas sí pueden.
- Toda escritura con `audit.record(...)` dentro de `transaction.atomic()`. Orden de bloqueo: proyecto (`materials.common.lock_project`) → comunicación (`services.locked_communication`). Las políticas se revisan **antes** de los `FOR UPDATE`.
- Nada de `assert` en producción (bandit B101) ni `import xml.etree`. Ruff a 100 columnas. mypy sin el plugin de Django: los miembros de `TextChoices` que van a un `str` se envuelven con `str(...)`.
- `core/policies.py` es el único lugar donde se decide quién puede qué: cada política nueva va en `__all__`, con su `check_*` y en el registro de `core/tests/test_policies.py`. Las políticas no hacen I/O.
- Semgrep: no leer `request.POST` después de `form.is_valid()` (se lee antes o se usa `cleaned_data`); los `href` empiezan por `{% url %}`. CodeQL: nada de `except: pass` sin comentario; no importar `unittest` con `import` y `from` a la vez en el mismo archivo; los `Protocol` solo con atributos o métodos con `...`.
- Formularios POST: `{% csrf_token %}` a 10 líneas o menos del `</form>` (`core/tests/test_templates_csrf.py`). Ningún `|safe`.
- Comentarios y textos de interfaz en español; identificadores en inglés. **Commits en español**, estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Ninguna función de producción se llama `test_*`.
- **Antes de cada commit** (`LINT`):

  ```bash
  SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "ruff format suno config && ruff check --fix suno config && ruff check suno config && mypy . --config-file pyproject.toml"
  ```

  Expected: `All checks passed!` y `Success: no issues found`.
- Nunca `git init`/`git config` ni git a través de contenedores. No hay Python local: todo corre en Docker.
- **Lo que el plan no verificó:** a diferencia de C2, el código de este plan **no** se ensambló ni se corrió al escribirlo (la tarea pedía solo el plan). Sí se comprobó la sintaxis de todos los bloques y, en una base aparte con Django 5.2 y PostgreSQL 16, las tres expresiones menos comunes: el `CHECK` con `Length` (⚑D16), el arreglo indexado por una subconsulta del contador (⚑D8) y los conteos con `EXISTS` en el `FILTER` de "Mis pendientes" (⚑D10). Las fechas de las pruebas están calculadas a mano con el calendario de C1 y anotadas junto a cada una; si una prueba falla, revisar primero la fecha esperada con `due_date`/`business_days_between` en un `manage.py shell`, luego el código.

## Cómo correr las pruebas

```bash
# Desde C:/Users/gabri/APP/wt-server-c4a, con Docker Desktop arrancado (el contenedor trabaja en server/)
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_followup_rules.py   # un archivo
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh suno/correspondence suno/core/tests                  # paquetes
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh                                                      # suite completa (~20 min)
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --down                                               # al terminar
```

En el resto del plan, `RUN` abrevia `SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh` (escríbelo completo en cada comando: cada shell es nueva). `LINT` abrevia el comando de ruff y mypy de las convenciones.

**Fechas de las pruebas.** Como en C1, `timezone.localdate()` se fija en **2026-03-20 (viernes)** (`factories.TODAY`). El lunes 23/03 es festivo (San José); Jueves y Viernes Santo son el 2 y el 3 de abril; el 1 de mayo es viernes. Con la configuración por defecto (3, 3, 30):

| Corte | Fecha | Cálculo |
|---|---|---|
| "Vence pronto" hasta | jueves 26/03/2026 | 3 días hábiles después del 20/03: 24, 25 y 26 |
| Escalada si vence hasta | martes 17/03/2026 | del 17 al 20 hay 3 días hábiles (18, 19 y 20) |
| Antigua si vence hasta | domingo 08/02/2026 | del 09/02 al 20/03 hay 29 días hábiles; del 08/02, 30 |

**El mundo de prueba** es el `corr_world` de C1 (`correspondence/tests/factories.py`): organización, `admin` (Gestor de toda la organización), `contributor` (Colaborador), `viewer` (Consulta), obras `project` y `other_project`, tipos `oficio` (10 días hábiles) e `informe`, entidad `supervisor` y su contacto `ana`. La Task 5 agrega `followup_factories.py` con un creador rápido de comunicaciones.

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/correspondence/deadlines.py` | + `business_days_back`, `doubled_due_date` |
| `server/suno/correspondence/followup_rules.py` (nuevo) | Configuración por defecto y rangos, cortes, secciones, antiguas y semáforo (puro) |
| `server/suno/core/models/correspondence.py`, `core/models/__init__.py`, `core/migrations/0041_correspondence_followup.py` | Campos de responsable y prórroga, `statutory_petition`, `CorrespondenceSettings`, `ProjectCorrespondenceSettings` |
| `server/suno/core/organization_services.py` | Siembra de los tipos de la Ley 1755 |
| `server/suno/core/policies.py`, `core/audit.py` | Seis políticas nuevas; cuatro códigos de auditoría |
| `server/suno/correspondence/assignees.py` (nuevo) | Quién es asignable, responsable efectivo y por defecto, aplicar una asignación, opciones del formulario |
| `server/suno/correspondence/services.py` | `CommunicationData.assignee_id`, radicar y editar con responsable |
| `server/suno/correspondence/catalog.py` | `TypeData.statutory_petition` |
| `server/suno/correspondence/followup.py` (nuevo) | `load_settings`, `set_org_settings`, `set_project_settings`, `assign`, `extension_cap`, `extend` |
| `server/suno/correspondence/queries.py` | `involves` público; filtro de responsable del registro; etiquetas del historial |
| `server/suno/correspondence/followup_queries.py` (nuevo) | Filas abiertas, secciones en SQL, resumen, contador, lista filtrable |
| `server/suno/correspondence/mail_ingest.py` | Responsable por defecto en `filing_data` |
| `server/suno/core/navigation.py`, `core/templates/suno/_sidebar.html`, `core/static/suno/css/web.css` y las siete plantillas con `web.css?v=` | Contador del menú |
| `server/suno/correspondence/export.py` | `followup_workbook` |
| `server/suno/correspondence/forms.py` | Campo "Responsable"; `AssigneeForm`, `ExtendForm`, `FollowupSettingsForm`; casilla de la Ley 1755 |
| `server/suno/correspondence/followup_views.py` (nuevo), `org_urls.py`, `org_views.py` | "Mis pendientes", lista, Excel y "Seguimiento" |
| `server/suno/correspondence/views.py`, `urls.py` | Formulario, detalle (asignar, tomar, soltar, prorrogar), registro, configuración de la obra |
| `server/suno/core/templates/suno/correspondence/{followup,followup_list,followup_settings,_followup_table}.html` (nuevas); `{_org_nav,_form,detail,list,settings,types,type_form}.html` | Plantillas |
| `server/suno/core/static/suno/css/projects.css`, `core/templates/suno/projects/base.html` | Semáforo |
| Pruebas | `correspondence/tests/{followup_factories,test_followup_rules,test_followup_models,test_assignees,test_followup_services,test_extension,test_followup_queries,test_followup_ingest,test_followup_navigation,test_followup_views,test_followup_project_views,test_followup_performance}.py`; `core/tests/{test_policies,test_correspondence_followup_migration}.py`; ajustes en `correspondence/tests/{test_models,test_catalog}.py` |
| `docs/adr/0048-seguimiento-de-correspondencia-dentro-de-suno.md`, `docs/adr/README.md`, `docs/arquitectura/{componentes,flujos,modelo-datos-correspondencia}.md`, `plans/2026-12-18-correspondencia-c4a-issues.md`, `plans/suno-progreso.md`, la spec, `docs/bugs/historial.md` | Documentación (Task 17) |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Comprobar la rama, el rebase sobre C3 y que el árbol está limpio**

```bash
git -C C:/Users/gabri/APP/wt-server-c4a status --short --branch
ls server/suno/core/migrations | tail -4      # la última debe ser 0039_mail_message_repeat.py
ls server/suno/correspondence | grep -E "mail_reader|graph_reader|imap_reader"
ls docs/adr | tail -3                         # 0046 es de C3; 0048 debe estar libre (la 0047 es de #222)
grep -n "def filing_data" server/suno/correspondence/mail_ingest.py
```

Expected: `## feat/correspondencia-seguimiento` sin cambios pendientes; `0039_mail_message_repeat.py`; los tres lectores; `0046-conector-microsoft-graph.md` y ninguna `0047`; `filing_data` existe. Si falta C3 o la `0039`, **parar** y avisar al controlador: el plan no aplica sin ellas. Si `0041` o `0047` ya están tomados, usar los siguientes y cambiar los nombres en todo el plan.

- [ ] **Step 2: Línea base**

```bash
# La suite completa de 615d5e1 ya se corrió el 2026-12-19: 3292 pasan. No se repite.
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check . && python manage.py makemigrations --check --dry-run"
```

Expected: la suite verde (anotar número de pruebas y duración; las fallas conocidas de `test_load_script.py` (#86), si aparecen, se anotan y no se tocan); `No changes detected`. Sin commit.

---

### Task 1: Cortes en días hábiles y tope del doble

`business_days_back` convierte "N días hábiles de atraso" en una fecha de corte (⚑D7). `doubled_due_date` calcula el tope de la Ley 1755 sin el límite de 120 días de `due_date` (⚑D15).

**Files:**
- Modify: `server/suno/correspondence/deadlines.py`
- Test: `server/suno/correspondence/tests/test_deadlines.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

Agregar al final de `server/suno/correspondence/tests/test_deadlines.py` (los imports nuevos van con los existentes del archivo: `from datetime import date, timedelta` y `from suno.correspondence.deadlines import business_days_back, business_days_between, doubled_due_date, due_date`; si alguno ya está, no se repite):

```python
class FollowupCutoffTests(SimpleTestCase):
    """C4a, ⚑D7: "N o más días hábiles de atraso" equivale a "fecha límite <= corte"."""

    def test_known_cutoffs(self) -> None:
        today = date(2026, 3, 20)  # viernes; el 23/03 es festivo
        self.assertEqual(business_days_back(today, 1), date(2026, 3, 19))
        self.assertEqual(business_days_back(today, 3), date(2026, 3, 17))
        self.assertEqual(business_days_back(today, 30), date(2026, 2, 8))
        # Un lunes: el viernes anterior lleva 1 día hábil de atraso.
        self.assertEqual(business_days_back(date(2026, 3, 30), 1), date(2026, 3, 29))

    def test_matches_business_days_between_for_every_date(self) -> None:
        for today in (date(2026, 3, 20), date(2026, 3, 22), date(2026, 1, 5)):
            for days in (1, 3, 10, 30, 120):
                cut = business_days_back(today, days)
                for back in range(0, 260):
                    due = today - timedelta(days=back)
                    with self.subTest(today=today, days=days, due=due):
                        late = business_days_between(due, today)
                        self.assertEqual(late >= days, due <= cut)

    def test_rejects_out_of_range(self) -> None:
        with self.assertRaises(ValueError):
            business_days_back(date(2026, 3, 20), 0)


class DoubledDueDateTests(SimpleTestCase):
    """C4a, ⚑D15: el doble del plazo, con el mismo tipo de día, también por encima de 120."""

    def test_same_as_due_date_when_it_fits(self) -> None:
        start = date(2026, 3, 20)
        self.assertEqual(doubled_due_date(start, 15, "business"), due_date(start, 30, "business"))
        self.assertEqual(doubled_due_date(start, 10, "calendar"), due_date(start, 20, "calendar"))

    def test_beyond_120_days(self) -> None:
        start = date(2026, 3, 20)
        found = doubled_due_date(start, 90, "business")
        self.assertEqual(business_days_between(start, found), 180)
        found = doubled_due_date(start, 120, "calendar")
        self.assertGreaterEqual(found, start + timedelta(days=240))

    def test_calendar_moves_to_a_working_day(self) -> None:
        # 14/03 + 20 días = 03/04, Viernes Santo: pasa al lunes 06/04.
        self.assertEqual(doubled_due_date(date(2026, 3, 14), 10, "calendar"), date(2026, 4, 6))
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deadlines.py`
Expected: FAIL con `ImportError: cannot import name 'business_days_back'`.

- [ ] **Step 3: Implementar**

En `server/suno/correspondence/deadlines.py`:

1. En `__all__`, agregar `"business_days_back"` y `"doubled_due_date"`.
2. Reemplazar la función `due_date` completa por:

```python
def _advance(start: date, days: int, kind: str, last_year: int) -> date:
    calendar = holiday_calendar(start.year, last_year)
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


def due_date(start: date, days: int, kind: str) -> date:
    """Fecha límite de un plazo de `days` días (`business` o `calendar`) que corre desde
    `start`."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"El plazo debe estar entre 1 y {MAX_TERM_DAYS} días.")
    # 120 días hábiles o calendario caben en menos de un año: bastan este año y el siguiente.
    return _advance(start, days, kind, start.year + 1)


def doubled_due_date(start: date, days: int, kind: str) -> date:
    """Tope de una prórroga de la Ley 1755 (C4a, spec 1.4, ⚑D15): el doble de un plazo de
    `days` días, desde el mismo inicio y con el mismo tipo de día. Hasta 240 días."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"El plazo debe estar entre 1 y {MAX_TERM_DAYS} días.")
    return _advance(start, 2 * days, kind, start.year + 2)


def business_days_back(end: date, days: int) -> date:
    """La fecha más reciente `d` con al menos `days` días hábiles en `(d, end]` (C4a, ⚑D7): una
    comunicación con fecha límite `<= d` lleva `days` o más días hábiles de atraso en `end`."""
    if not 1 <= days <= MAX_TERM_DAYS:
        raise ValueError(f"Los días deben estar entre 1 y {MAX_TERM_DAYS}.")
    # 120 días hábiles hacia atrás caben en menos de un año.
    calendar = holiday_calendar(end.year - 1, end.year)
    day, left = end, days
    while left:
        if calendar.is_working(day):
            left -= 1
        day -= ONE_DAY
    return day
```

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deadlines.py`
Expected: PASS (las de C1 también: `due_date` se comporta igual).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/deadlines.py server/suno/correspondence/tests/test_deadlines.py
git commit -m "feat(correspondencia): cortes en días hábiles y tope del doble de un plazo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Reglas puras del seguimiento

Secciones de "Mis pendientes" (spec §3.2, ⚑D6), antiguas, configuración por defecto con sus rangos (§1.3) y semáforo (§3.4, ⚑D19).

**Files:**
- Create: `server/suno/correspondence/followup_rules.py`
- Test: `server/suno/correspondence/tests/test_followup_rules.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_rules.py`:

```python
"""Correspondencia C4a, spec 1.3, 3.2 y 3.4: configuración, cortes, secciones y semáforo
(puro)."""

from __future__ import annotations

import uuid
from datetime import date

from django.test import SimpleTestCase

from suno.correspondence.followup_rules import (
    ESCALATED,
    OVERDUE_MINE,
    OWED,
    SOON_MINE,
    TODAY_MINE,
    UNASSIGNED,
    Audience,
    FollowupSettings,
    cutoffs,
    followup_signal,
    is_stale,
    section_of,
    settings_errors,
)
from suno.correspondence.states import ANSWERED_ON_TIME, OVERDUE, PENDING

TODAY = date(2026, 3, 20)
ME = uuid.uuid4()
OTHER = uuid.uuid4()
CUT = cutoffs(TODAY, FollowupSettings())
MANAGER = Audience(user_id=ME, sees_unassigned=True, sees_escalated=True)
CONTRIBUTOR = Audience(user_id=ME, sees_unassigned=True, sees_escalated=False)
VIEWER = Audience(user_id=ME, sees_unassigned=False, sees_escalated=False)


def state_for(due: date) -> str:
    return OVERDUE if due < TODAY else PENDING


def section(due: date, *, assignee: uuid.UUID | None, audience: Audience = MANAGER,
            direction: str = "IN") -> str | None:  # fmt: skip
    return section_of(
        direction=direction, state=state_for(due), due=due, assignee_id=assignee,
        audience=audience, cut=CUT,
    )  # fmt: skip


class SettingsTests(SimpleTestCase):
    def test_defaults_are_valid(self) -> None:
        self.assertEqual(settings_errors(FollowupSettings()), [])
        self.assertEqual(
            (FollowupSettings().lead_business_days, FollowupSettings().escalate_after_business_days,
             FollowupSettings().stale_after_business_days),
            (3, 3, 30),
        )  # fmt: skip

    def test_ranges(self) -> None:
        self.assertTrue(settings_errors(FollowupSettings(lead_business_days=0)))
        self.assertTrue(settings_errors(FollowupSettings(lead_business_days=16)))
        self.assertTrue(settings_errors(FollowupSettings(escalate_after_business_days=31)))
        self.assertTrue(settings_errors(FollowupSettings(stale_after_business_days=9)))
        self.assertTrue(settings_errors(FollowupSettings(stale_after_business_days=121)))
        self.assertTrue(
            settings_errors(FollowupSettings(escalate_after_business_days=20,
                                             stale_after_business_days=20))
        )  # fmt: skip


class CutoffTests(SimpleTestCase):
    def test_default_cutoffs(self) -> None:
        self.assertEqual(CUT.soon_until, date(2026, 3, 26))
        self.assertEqual(CUT.escalate_until, date(2026, 3, 17))
        self.assertEqual(CUT.stale_until, date(2026, 2, 8))


class SectionTests(SimpleTestCase):
    def test_mine(self) -> None:
        self.assertEqual(section(date(2026, 3, 19), assignee=ME), OVERDUE_MINE)
        self.assertEqual(section(TODAY, assignee=ME), TODAY_MINE)
        self.assertEqual(section(date(2026, 3, 24), assignee=ME), SOON_MINE)
        self.assertEqual(section(date(2026, 3, 26), assignee=ME), SOON_MINE)  # último día
        self.assertIsNone(section(date(2026, 3, 27), assignee=ME))

    def test_unassigned(self) -> None:
        self.assertEqual(section(date(2026, 3, 2), assignee=None), UNASSIGNED)
        self.assertEqual(section(date(2026, 3, 26), assignee=None), UNASSIGNED)
        self.assertIsNone(section(date(2026, 3, 27), assignee=None))
        self.assertEqual(section(TODAY, assignee=None, audience=CONTRIBUTOR), UNASSIGNED)
        self.assertIsNone(section(TODAY, assignee=None, audience=VIEWER))

    def test_escalated_from_the_exact_day(self) -> None:
        self.assertEqual(section(date(2026, 3, 17), assignee=OTHER), ESCALATED)
        self.assertIsNone(section(date(2026, 3, 18), assignee=OTHER))
        self.assertIsNone(section(date(2026, 3, 17), assignee=OTHER, audience=CONTRIBUTOR))

    def test_owed(self) -> None:
        self.assertEqual(section(date(2026, 3, 19), assignee=ME, direction="OUT"), OWED)
        self.assertIsNone(section(TODAY, assignee=ME, direction="OUT"))  # aún no vence
        self.assertEqual(section(date(2026, 3, 19), assignee=None, direction="OUT"), OWED)
        self.assertIsNone(
            section(date(2026, 3, 19), assignee=None, direction="OUT", audience=CONTRIBUTOR)
        )
        self.assertIsNone(section(date(2026, 3, 19), assignee=OTHER, direction="OUT"))

    def test_closed_states_have_no_section(self) -> None:
        self.assertIsNone(
            section_of(direction="IN", state=ANSWERED_ON_TIME, due=TODAY, assignee_id=ME,
                       audience=MANAGER, cut=CUT)
        )  # fmt: skip

    def test_stale_from_the_exact_day(self) -> None:
        self.assertTrue(is_stale(OVERDUE, date(2026, 2, 8), CUT))
        self.assertFalse(is_stale(OVERDUE, date(2026, 2, 9), CUT))
        self.assertFalse(is_stale(PENDING, date(2026, 2, 8), CUT))


class SignalTests(SimpleTestCase):
    def test_table(self) -> None:
        settings = FollowupSettings()
        cases = [
            (OVERDUE, date(2026, 3, 16), TODAY, "overdue", "Vencida hace 4 días hábiles"),
            (OVERDUE, date(2026, 3, 19), TODAY, "overdue", "Vencida hace 1 día hábil"),
            (PENDING, TODAY, TODAY, "today", "Vence hoy"),
            (PENDING, date(2026, 3, 24), TODAY, "soon", "Vence en 1 día hábil"),  # 23 festivo
            (PENDING, date(2026, 3, 26), TODAY, "soon", "Vence en 3 días hábiles"),
            (PENDING, date(2026, 3, 27), TODAY, "ok", "Vence el 27/03/2026"),
            # ⚑D19: sábado y domingo.
            (OVERDUE, date(2026, 3, 21), date(2026, 3, 22), "overdue", "Venció el 21/03/2026"),
            (PENDING, date(2026, 3, 22), date(2026, 3, 21), "soon", "Vence el 22/03/2026"),
        ]
        for state, due, today, code, text in cases:
            with self.subTest(due=due, today=today):
                found = followup_signal(state, due, today, settings)
                assert found is not None
                self.assertEqual((found.code, found.text), (code, text))

    def test_no_signal_when_closed_or_without_date(self) -> None:
        self.assertIsNone(followup_signal(ANSWERED_ON_TIME, TODAY, TODAY, FollowupSettings()))
        self.assertIsNone(followup_signal(PENDING, None, TODAY, FollowupSettings()))
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_rules.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.followup_rules'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/followup_rules.py`:

```python
"""Seguimiento de la correspondencia (C4a, spec 1.3, 3.2 y 3.4). Puro: sin BD.

- `cutoffs` convierte la configuración en fechas (⚑D7): "vence pronto" hasta hoy + N días
  hábiles; escalada o antigua si la fecha límite es igual o anterior a su corte.
- `section_of` decide la sección de "Mis pendientes" de una comunicación abierta. Las secciones
  1 a 5 son de lo que debemos (entrantes) y la 6 de lo que nos deben (⚑D6). Cada comunicación
  va en una sola, la primera que le aplique. `followup_queries.with_sections` hace lo mismo en
  SQL y `test_followup_queries` comprueba que coinciden.
- `followup_signal` es el semáforo: el texto lleva siempre el número de días, así que el color
  nunca es la única señal. Los días hábiles se cuentan con los festivos de C1 aunque el plazo
  sea en días calendario.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from uuid import UUID

from .deadlines import BUSINESS, business_days_back, business_days_between, due_date
from .states import INBOUND, OVERDUE, PENDING

__all__ = [
    "ESCALATED",
    "ESCALATE_RANGE",
    "LEAD_RANGE",
    "OVERDUE_MINE",
    "OWED",
    "SECTIONS",
    "SECTION_LABELS",
    "SHOWS_ASSIGNEE",
    "SOON_MINE",
    "STALE",
    "STALE_RANGE",
    "TODAY_MINE",
    "UNASSIGNED",
    "URGENT",
    "Audience",
    "Cutoffs",
    "FollowupSettings",
    "Signal",
    "cutoffs",
    "followup_signal",
    "is_stale",
    "section_of",
    "settings_errors",
]

OVERDUE_MINE = "overdue_mine"
TODAY_MINE = "today_mine"
SOON_MINE = "soon_mine"
UNASSIGNED = "unassigned"
ESCALATED = "escalated"
OWED = "owed"
#: No es una sección: lo que lleva N o más días hábiles de atraso sale de todas (⚑D11).
STALE = "antiguas"
SECTIONS = (OVERDUE_MINE, TODAY_MINE, SOON_MINE, UNASSIGNED, ESCALATED, OWED)
SECTION_LABELS = {
    OVERDUE_MINE: "Vencidas a tu cargo",
    TODAY_MINE: "Vencen hoy a tu cargo",
    SOON_MINE: "Vencen pronto a tu cargo",
    UNASSIGNED: "Sin responsable",
    ESCALATED: "Escaladas",
    OWED: "Nos deben y está vencido, a tu cargo",
}
#: Secciones con la columna "Responsable" (spec 3.2).
SHOWS_ASSIGNEE = frozenset({UNASSIGNED, ESCALATED, OWED})
#: Lo que suma el contador del menú (spec 4): las secciones 1 y 2, y las escaladas del Gestor.
URGENT = (OVERDUE_MINE, TODAY_MINE, ESCALATED)

LEAD_RANGE = (1, 15)
ESCALATE_RANGE = (1, 30)
STALE_RANGE = (10, 120)


@dataclass(frozen=True)
class FollowupSettings:
    """La configuración de la organización (spec 1.3); sin fila, estos valores."""

    lead_business_days: int = 3
    escalate_after_business_days: int = 3
    stale_after_business_days: int = 30


def _outside(value: int, bounds: tuple[int, int]) -> bool:
    return not bounds[0] <= value <= bounds[1]


def settings_errors(value: FollowupSettings) -> list[str]:
    errors: list[str] = []
    if _outside(value.lead_business_days, LEAD_RANGE):
        errors.append("La anticipación va de 1 a 15 días hábiles.")
    if _outside(value.escalate_after_business_days, ESCALATE_RANGE):
        errors.append("El escalamiento va de 1 a 30 días hábiles de atraso.")
    if _outside(value.stale_after_business_days, STALE_RANGE):
        errors.append("El tope de las antiguas va de 10 a 120 días hábiles de atraso.")
    if value.stale_after_business_days <= value.escalate_after_business_days:
        errors.append("El tope de las antiguas debe ser mayor que el escalamiento.")
    return errors


@dataclass(frozen=True)
class Cutoffs:
    today: date
    #: "Vence pronto": la fecha límite cae después de hoy y hasta este día.
    soon_until: date
    #: Escalada: vencida con fecha límite igual o anterior.
    escalate_until: date
    #: Antigua: vencida con fecha límite igual o anterior; sale de las secciones.
    stale_until: date


def cutoffs(today: date, settings: FollowupSettings) -> Cutoffs:
    return Cutoffs(
        today=today,
        soon_until=due_date(today, settings.lead_business_days, BUSINESS),
        escalate_until=business_days_back(today, settings.escalate_after_business_days),
        stale_until=business_days_back(today, settings.stale_after_business_days),
    )


@dataclass(frozen=True)
class Audience:
    """Quién mira "Mis pendientes" y qué le deja ver su rol (⚑D5)."""

    user_id: UUID
    #: Gestor y Colaborador (`ASSIGN`).
    sees_unassigned: bool
    #: Gestor (`ASSIGN` y `REVIEW`).
    sees_escalated: bool


def section_of(
    *,
    direction: str,
    state: str,
    due: date | None,
    assignee_id: UUID | None,
    audience: Audience,
    cut: Cutoffs,
) -> str | None:
    """`assignee_id` es el responsable **efectivo**: `None` si no tiene o si perdió el
    acceso."""
    if state not in (PENDING, OVERDUE) or due is None:
        return None
    mine = assignee_id is not None and assignee_id == audience.user_id
    if direction == INBOUND:
        if mine:
            if state == OVERDUE:
                return OVERDUE_MINE
            if due == cut.today:
                return TODAY_MINE
            return SOON_MINE if due <= cut.soon_until else None
        if assignee_id is None:
            urgent = state == OVERDUE or due <= cut.soon_until
            return UNASSIGNED if audience.sees_unassigned and urgent else None
        escalated = audience.sees_escalated and state == OVERDUE and due <= cut.escalate_until
        return ESCALATED if escalated else None
    if state == OVERDUE and (mine or (assignee_id is None and audience.sees_escalated)):
        return OWED
    return None


def is_stale(state: str, due: date | None, cut: Cutoffs) -> bool:
    return state == OVERDUE and due is not None and due <= cut.stale_until


@dataclass(frozen=True)
class Signal:
    #: `overdue`, `today`, `soon` u `ok` (clase CSS `co-signal-<code>`).
    code: str
    text: str


def _days(count: int) -> str:
    return "1 día hábil" if count == 1 else f"{count} días hábiles"


def followup_signal(
    state: str, due: date | None, today: date, settings: FollowupSettings
) -> Signal | None:
    """Spec 3.4. `None` si la comunicación no está abierta o no tiene fecha límite."""
    if state not in (PENDING, OVERDUE) or due is None:
        return None
    if state == OVERDUE:
        late = business_days_between(due, today)
        text = f"Vencida hace {_days(late)}" if late >= 1 else f"Venció el {due:%d/%m/%Y}"
        return Signal("overdue", text)
    if due == today:
        return Signal("today", "Vence hoy")
    if due <= due_date(today, settings.lead_business_days, BUSINESS):
        left = business_days_between(today, due)
        text = f"Vence en {_days(left)}" if left >= 1 else f"Vence el {due:%d/%m/%Y}"
        return Signal("soon", text)
    return Signal("ok", f"Vence el {due:%d/%m/%Y}")
```

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_rules.py`
Expected: PASS.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/followup_rules.py server/suno/correspondence/tests/test_followup_rules.py
git commit -m "feat(correspondencia): reglas puras de secciones, antiguas y semáforo del seguimiento

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 3: Modelos, migración `0041` y siembra de los tipos de la Ley 1755

Spec §1 completa. Campos nuevos con `db_default` donde no admiten nulo (ADR-0025); `CHECK` en la BD (⚑D16); índice parcial (⚑D25); `RunPython` al final y reversa sin borrar tipos (⚑D18); constantes de siembra aparte (⚑D27).

**Files:**
- Modify: `server/suno/core/models/correspondence.py`, `server/suno/core/models/__init__.py`, `server/suno/core/organization_services.py`
- Create: `server/suno/core/migrations/0041_correspondence_followup.py` (con `makemigrations` + lo que se agrega a mano)
- Test: `server/suno/correspondence/tests/test_followup_models.py`, `server/suno/core/tests/test_correspondence_followup_migration.py`
- Modify (pruebas de C1 que contaban 7 tipos): `server/suno/correspondence/tests/test_models.py`, `server/suno/correspondence/tests/test_catalog.py`

- [ ] **Step 1: Escribir las pruebas de modelo que fallan**

`server/suno/correspondence/tests/test_followup_models.py`:

```python
"""Correspondencia C4a, spec 1 y 6.1: constraints del responsable, la prórroga y la
configuración, y la siembra de los tipos de la Ley 1755."""

from __future__ import annotations

import unittest
from datetime import date

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.authn.tests.factories import make_org
from suno.core.models import (
    Communication,
    CommunicationType,
    CorrespondenceSettings,
    ProjectCorrespondenceSettings,
)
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
class FollowupConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def communication(self, **values: object) -> Communication:
        fields: dict[str, object] = {
            "org": self.w.org, "project": self.w.project, "direction": "IN", "year": 2026,
            "sequence": 1, "filing_number": "OB-1-E-2026-0001", "type": self.w.oficio,
            "subject": "x", "document_date": TODAY, "received_on": TODAY,
            "sender_entity": self.w.supervisor, "requires_response": True,
            "response_due_on": date(2026, 4, 8), "registered_by": self.w.admin,
        }  # fmt: skip
        fields.update(values)
        return Communication.objects.create(**fields)

    def rejects(self, **values: object) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.communication(**values)

    def test_a_valid_extension(self) -> None:
        found = self.communication(
            assignee=self.w.contributor, assigned_at=timezone.now(),
            original_due_on=date(2026, 4, 8), response_due_on=date(2026, 4, 20),
            extended_at=timezone.now(), extended_by=self.w.admin,
            extension_reason="La interventoría pidió más información.",
        )  # fmt: skip
        self.assertEqual(found.original_due_on, date(2026, 4, 8))

    def test_extension_needs_original_author_and_a_reason_of_ten(self) -> None:
        now = timezone.now()
        self.rejects(extended_at=now, extended_by=self.w.admin, extension_reason="Motivo largo.")
        self.rejects(original_due_on=date(2026, 4, 8), extended_at=now,
                     extension_reason="Motivo largo.")  # fmt: skip
        self.rejects(original_due_on=date(2026, 4, 8), extended_at=now, extended_by=self.w.admin,
                     extension_reason="Corto 9ch")  # fmt: skip

    def test_original_due_needs_a_response(self) -> None:
        self.rejects(requires_response=False, response_due_on=None, original_due_on=TODAY)

    def test_org_settings_ranges(self) -> None:
        for values in (
            {"lead_business_days": 0},
            {"lead_business_days": 16},
            {"escalate_after_business_days": 31},
            {"stale_after_business_days": 9},
            {"stale_after_business_days": 121},
            {"escalate_after_business_days": 20, "stale_after_business_days": 20},
        ):
            with self.subTest(values), self.assertRaises(IntegrityError), transaction.atomic():
                CorrespondenceSettings.objects.create(
                    org=self.w.org, updated_by=self.w.admin, **values
                )
        CorrespondenceSettings.objects.create(org=self.w.org, updated_by=self.w.admin)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CorrespondenceSettings.objects.create(org=self.w.org, updated_by=self.w.admin)

    def test_one_project_settings_per_project(self) -> None:
        ProjectCorrespondenceSettings.objects.create(
            org=self.w.org, project=self.w.project, updated_by=self.w.admin
        )
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProjectCorrespondenceSettings.objects.create(
                org=self.w.org, project=self.w.project, updated_by=self.w.admin
            )


@skip_without_db
class StatutorySeedTests(TestCase):
    def test_a_new_organization_gets_the_statutory_types(self) -> None:
        org = make_org("Nueva")
        rows = dict(
            CommunicationType.objects.filter(org=org, statutory_petition=True).values_list(
                "name", "response_days"
            )
        )
        self.assertEqual(
            rows,
            {"Derecho de petición": 15, "Petición de documentos e información": 10, "Consulta": 30},
        )
        self.assertEqual(CommunicationType.objects.filter(org=org).count(), 9)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_models.py`
Expected: FAIL con `ImportError: cannot import name 'CorrespondenceSettings'`.

- [ ] **Step 3: Modelos**

En `server/suno/core/models/correspondence.py`:

1. Imports: cambiar `from django.db.models.functions import MD5, Lower` por `from django.db.models.functions import MD5, Length, Lower` y agregar `from django.db.models.lookups import GreaterThanOrEqual`.
2. Debajo de `MAX_TERM_DAYS = 120`:

```python
#: Motivo mínimo de una prórroga (C4a, spec 1.4; el mismo de C1 para cerrar y anular).
MIN_EXTENSION_REASON = 10
```

3. En `CommunicationType`, después de `is_active`:

```python
    #: C4a (spec 1.5): la prórroga tiene el tope del doble del plazo (art. 14).
    statutory_petition = models.BooleanField(
        default=False, db_default=False, verbose_name="sujeto a los términos de la Ley 1755"
    )
```

4. En `Communication`, después de `void_reason`:

```python
    #: C4a (spec 1.1): responde por la comunicación. Si pierde el acceso, las vistas la tratan
    #: como sin responsable (`correspondence.assignees`); el campo no se borra.
    assignee = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="responsable",
    )
    assigned_at = models.DateTimeField(null=True, blank=True, verbose_name="asignada el")
    #: C4a (spec 1.4): prórroga de lo que debemos. `original_due_on` es la fecha límite antes de
    #: la primera prórroga y no se sobrescribe.
    original_due_on = models.DateField(null=True, blank=True, verbose_name="fecha límite original")
    extended_at = models.DateTimeField(null=True, blank=True, verbose_name="prorrogada el")
    extended_by = _author("prorrogó", null=True)
    extension_reason = models.CharField(
        max_length=500, blank=True, default="", db_default="", verbose_name="motivo de la prórroga"
    )
    extension_notice = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="aviso de la prórroga",
    )
```

5. En `Communication.Meta.constraints`, al final de la lista:

```python
            # C4a (spec 1.4, ⚑D16).
            models.CheckConstraint(
                condition=Q(extended_at__isnull=True)
                | (
                    Q(original_due_on__isnull=False, extended_by__isnull=False)
                    & Q(GreaterThanOrEqual(Length("extension_reason"), MIN_EXTENSION_REASON))
                ),
                name="communication_extension_ok",
            ),
            models.CheckConstraint(
                condition=Q(original_due_on__isnull=True) | Q(requires_response=True),
                name="communication_original_due_needs_response",
            ),
```

6. En `Communication.Meta.indexes`, al final:

```python
            # C4a (⚑D25): "Mis pendientes" y el contador del menú.
            models.Index(
                fields=["project", "response_due_on"],
                condition=Q(
                    requires_response=True,
                    voided_at__isnull=True,
                    closed_without_response_at__isnull=True,
                ),
                name="communication_open_due_idx",
            ),
```

7. Al final del archivo:

```python
class CorrespondenceSettings(OrgScopedModel):
    """Seguimiento de la organización (C4a, spec 1.3). Se crea la primera vez que se guarda;
    sin fila valen los valores por defecto (`followup_rules.FollowupSettings`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    lead_business_days = models.PositiveSmallIntegerField(
        default=3, verbose_name="anticipación (días hábiles)"
    )
    escalate_after_business_days = models.PositiveSmallIntegerField(
        default=3, verbose_name="escalar a los Gestores tras (días hábiles de atraso)"
    )
    stale_after_business_days = models.PositiveSmallIntegerField(
        default=30, verbose_name="sacar de las secciones tras (días hábiles de atraso)"
    )
    updated_by = _author("editó")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "correspondence_settings"
        verbose_name = "seguimiento de correspondencia"
        verbose_name_plural = "seguimiento de correspondencia"
        constraints = [
            models.UniqueConstraint(fields=["org"], name="correspondence_settings_org_uq"),
            models.CheckConstraint(
                condition=Q(lead_business_days__gte=1, lead_business_days__lte=15),
                name="correspondence_settings_lead_range",
            ),
            models.CheckConstraint(
                condition=Q(
                    escalate_after_business_days__gte=1, escalate_after_business_days__lte=30
                ),
                name="correspondence_settings_escalate_range",
            ),
            models.CheckConstraint(
                condition=Q(stale_after_business_days__gte=10, stale_after_business_days__lte=120),
                name="correspondence_settings_stale_range",
            ),
            models.CheckConstraint(
                condition=Q(stale_after_business_days__gt=F("escalate_after_business_days")),
                name="correspondence_settings_stale_after_escalate",
            ),
        ]


class ProjectCorrespondenceSettings(OrgScopedModel):
    """Configuración de correspondencia de una obra (C4a, spec 1.2). Aparte de `Project` para
    no tocar un modelo de todos los módulos; C4b suma aquí la de entregables."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.OneToOneField("core.Project", on_delete=models.PROTECT, related_name="+")
    default_assignee = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="responsable por defecto",
    )
    updated_by = _author("editó")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "project_correspondence_settings"
        verbose_name = "configuración de correspondencia de la obra"
        verbose_name_plural = "configuración de correspondencia de las obras"
```

8. En `server/suno/core/models/__init__.py`, agregar `CorrespondenceSettings` y `ProjectCorrespondenceSettings` al `from .correspondence import (...)` (orden alfabético) y a `__all__` junto a los demás de correspondencia (`"CorrespondenceSettings"` después de `"CorrespondenceEntity"`, `"ProjectCorrespondenceSettings"` después de `"ProjectCommunicationTerm"`).

- [ ] **Step 4: Siembra**

En `server/suno/core/organization_services.py`, debajo de `DEFAULT_COMMUNICATION_TYPES`:

```python
#: Correspondencia C4a (spec 1.5): tipos con los términos de la Ley 1755 (art. 14), además de
#: "Derecho de petición". La migración 0041 guarda una copia congelada (⚑D27).
STATUTORY_COMMUNICATION_TYPES: tuple[tuple[str, bool, int | None], ...] = (
    ("Petición de documentos e información", True, 10),
    ("Consulta", True, 30),
)
STATUTORY_TYPE_NAMES = frozenset(
    {"Derecho de petición", *(name for name, _, _ in STATUTORY_COMMUNICATION_TYPES)}
)
```

y reemplazar `seed_communication_types` por:

```python
def seed_communication_types(ctx: RequestContext) -> None:
    """Crea los tipos por defecto que falten en la organización del contexto (⚑D15 de C1). Un
    tipo con el mismo nombre (sin distinguir mayúsculas) ya existente se deja como está."""
    scoped_qs(ctx, CommunicationType).bulk_create(
        [
            CommunicationType(
                org_id=ctx.org_id,
                name=name,
                requires_response=requires,
                response_days=days,
                response_day_kind="business",
                statutory_petition=name in STATUTORY_TYPE_NAMES,
            )
            for name, requires, days in (
                *DEFAULT_COMMUNICATION_TYPES,
                *STATUTORY_COMMUNICATION_TYPES,
            )
        ],
        ignore_conflicts=True,
    )
```

- [ ] **Step 5: Generar la migración y completarla**

```bash
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations core --name correspondence_followup"
```

Expected: `server/suno/core/migrations/0041_correspondence_followup.py` con: `AddField` de `assigned_at`, `assignee`, `extended_at`, `extended_by`, `extension_notice`, `extension_reason` (con `db_default=''`) y `original_due_on` en `communication`; `AddField` de `statutory_petition` (con `db_default=False`) en `communicationtype`; `CreateModel` de `CorrespondenceSettings` y `ProjectCorrespondenceSettings`; `AddIndex` de `communication_open_due_idx`; `AddConstraint` de los dos `CHECK` de `communication` (el primero con `GreaterThanOrEqual(Length('extension_reason'), 10)`). La dependencia debe ser `('core', '0040_project_scope_role')`.

**Si `makemigrations` no sabe serializar el `CHECK` con `Length`** (⚑D16): cambiar en el modelo esa parte por `& ~Q(extension_reason="")`, quitar los imports de `Length` y `GreaterThanOrEqual`, volver a generar, cambiar en `test_extension_needs_original_author_and_a_reason_of_ten` el tercer caso por `extension_reason=""` y anotarlo en la Task 17 (spec, anexo).

A mano, en el archivo generado:

1. Debajo de los imports:

```python
#: Copias congeladas de `core.organization_services` (correspondencia C4a, spec 1.5, ⚑D27).
STATUTORY_NAME = "Derecho de petición"
NEW_TYPES = (
    ("Petición de documentos e información", True, 10),
    ("Consulta", True, 30),
)


def forwards_followup(apps, schema_editor):
    """Idempotente (⚑D18): marca solo "Derecho de petición" (nombre exacto) y siembra los dos
    tipos nuevos donde la organización no tenga uno con ese nombre (sin distinguir mayúsculas,
    por el `UNIQUE` de C1). La reversa no los borra: pueden tener comunicaciones."""
    CommunicationType = apps.get_model("core", "CommunicationType")
    Organization = apps.get_model("core", "Organization")
    CommunicationType.objects.filter(name=STATUTORY_NAME).update(statutory_petition=True)
    CommunicationType.objects.bulk_create(
        [
            CommunicationType(
                org_id=org_id,
                name=name,
                requires_response=requires,
                response_days=days,
                response_day_kind="business",
                is_active=True,
                statutory_petition=True,
            )
            for org_id in Organization.objects.values_list("pk", flat=True)
            for name, requires, days in NEW_TYPES
        ],
        ignore_conflicts=True,
    )
```

2. Como **última** operación de `operations`:

```python
        migrations.RunPython(forwards_followup, migrations.RunPython.noop),
```

- [ ] **Step 6: Prueba de la migración (ida, vuelta y otra vez ida, con la versión anterior insertando)**

`server/suno/core/tests/test_correspondence_followup_migration.py`:

```python
"""La migración 0041 (correspondencia C4a) marca solo "Derecho de petición", siembra los dos
tipos nuevos sin duplicar, se deshace y se vuelve a aplicar con datos (ADR-0025)."""

from __future__ import annotations

import unittest
from datetime import date
from importlib import import_module

from django.db import connection
from django.test import SimpleTestCase
from django.utils import timezone

from suno.core.organization_services import STATUTORY_COMMUNICATION_TYPES, STATUTORY_TYPE_NAMES

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, columns, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

MIGRATION = import_module("suno.core.migrations.0041_correspondence_followup")
BEFORE = [("core", "0040_project_scope_role")]
AFTER = [("core", "0041_correspondence_followup")]


class FrozenCopyTests(unittest.TestCase):
    def test_the_frozen_types_match_the_seed(self) -> None:
        self.assertEqual(MIGRATION.NEW_TYPES, STATUTORY_COMMUNICATION_TYPES)
        self.assertEqual(
            {MIGRATION.STATUTORY_NAME, *(name for name, _, _ in MIGRATION.NEW_TYPES)},
            set(STATUTORY_TYPE_NAMES),
        )


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class FollowupMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0041"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_up_down_and_up_again(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        user = old.get_model("core", "AppUser").objects.create(
            username="admin", password="x", org=org
        )
        types = old.get_model("core", "CommunicationType").objects
        petition = types.create(org=org, name="Derecho de petición", requires_response=True,
                                response_days=15, response_day_kind="business")  # fmt: skip
        types.create(org=org, name="Derecho de petición urgente", requires_response=True,
                     response_days=5, response_day_kind="business")  # fmt: skip
        mine = types.create(org=org, name="consulta", requires_response=False,
                            response_day_kind="business")  # fmt: skip
        project = old.get_model("core", "Project").objects.create(
            org=org, name="Obra", created_by=user
        )
        entity = old.get_model("core", "CorrespondenceEntity").objects.create(
            org=org, name="Interventoría", created_by=user
        )

        new = migrate_to(AFTER)
        self.assertLessEqual(
            {"correspondence_settings", "project_correspondence_settings"}, tables()
        )
        self.assertIn("assignee_id", columns("communication"))
        kinds = new.get_model("core", "CommunicationType").objects.filter(org_id=org.pk)
        self.assertEqual(
            set(kinds.filter(statutory_petition=True).values_list("name", flat=True)),
            {"Derecho de petición", "Petición de documentos e información"},
        )
        # Ya tenía "consulta": no se duplica ni se marca (spec 1.5).
        self.assertEqual(kinds.filter(name__iexact="consulta").count(), 1)
        self.assertFalse(kinds.get(pk=mine.pk).statutory_petition)
        new.get_model("core", "Communication").objects.create(
            org_id=org.pk, project_id=project.pk, direction="IN", year=2026, sequence=1,
            filing_number="PRY-E-2026-0001", type_id=petition.pk, subject="x",
            document_date=date(2026, 3, 20), received_on=date(2026, 3, 20),
            sender_entity_id=entity.pk, requires_response=True,
            response_due_on=date(2026, 5, 7), original_due_on=date(2026, 4, 15),
            extended_at=timezone.now(), extended_by_id=user.pk,
            extension_reason="La contraparte pidió más tiempo.", assignee_id=user.pk,
            registered_by_id=user.pk,
        )  # fmt: skip

        back = migrate_to(BEFORE)
        self.assertNotIn("correspondence_settings", tables())
        self.assertNotIn("statutory_petition", columns("communication_type"))
        self.assertEqual(
            back.get_model("core", "CommunicationType").objects.filter(org_id=org.pk).count(), 4
        )
        # La versión anterior inserta sin conocer las columnas nuevas (despliegue y rollback).
        back.get_model("core", "CommunicationType").objects.create(
            org_id=org.pk, name="Acta", requires_response=False, response_day_kind="business"
        )
        back.get_model("core", "Communication").objects.create(
            org_id=org.pk, project_id=project.pk, direction="IN", year=2026, sequence=2,
            filing_number="PRY-E-2026-0002", type_id=petition.pk, subject="y",
            document_date=date(2026, 3, 20), received_on=date(2026, 3, 20),
            sender_entity_id=entity.pk, requires_response=False, registered_by_id=user.pk,
        )  # fmt: skip

        again = migrate_to(AFTER)
        kinds = again.get_model("core", "CommunicationType").objects.filter(org_id=org.pk)
        self.assertEqual(kinds.count(), 5)
        self.assertEqual(kinds.filter(name="Petición de documentos e información").count(), 1)
        second = again.get_model("core", "Communication").objects.get(sequence=2)
        self.assertEqual((second.extension_reason, second.assignee_id), ("", None))
```

(Las cuentas: antes de la ida, 3 tipos; la ida agrega "Petición de documentos e información" → 4; la vuelta los conserva (⚑D18); "Acta" → 5; la segunda ida no agrega nada.)

- [ ] **Step 7: Actualizar las pruebas de C1 que contaban 7 tipos de una organización nueva**

- `server/suno/correspondence/tests/test_models.py`, en `test_a_new_organization_gets_the_default_types`: la lista esperada pasa a incluir, en orden alfabético, `("Consulta", True, 30, "business")` después de `("Acta", False, None, "business")` y `("Petición de documentos e información", True, 10, "business")` después de `("Otro", False, None, "business")`. En `test_the_seed_is_idempotent_and_keeps_edits`: `count(), 7` → `count(), 9`.
- `server/suno/correspondence/tests/test_catalog.py`, en `test_only_the_manager` (línea ~192): `count(), 7` → `count(), 9`.

(`core/tests/test_correspondence_migration.py` y `..._reverse.py` siguen con 7: usan la migración 0035 o borran los tipos antes.)

- [ ] **Step 8: Correr las pruebas**

```bash
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_followup_models.py suno/core/tests/test_correspondence_followup_migration.py suno/correspondence/tests/test_models.py suno/correspondence/tests/test_catalog.py suno/core/tests/test_correspondence_migration.py suno/core/tests/test_correspondence_migration_reverse.py
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
```

Expected: PASS; `No changes detected`. Si otra prueba de C1/C2/C3 contaba los tipos de una organización nueva o listaba sus nombres, aparecerá en la suite completa de la Task 15: se corrige igual (9 tipos).

- [ ] **Step 9: LINT y commit**

```bash
git add server/suno/core/models server/suno/core/migrations/0041_correspondence_followup.py server/suno/core/organization_services.py server/suno/correspondence/tests/test_followup_models.py server/suno/core/tests/test_correspondence_followup_migration.py server/suno/correspondence/tests/test_models.py server/suno/correspondence/tests/test_catalog.py
git commit -m "feat(correspondencia): responsable, prórroga, Ley 1755 y configuración del seguimiento en el modelo

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Políticas y códigos de auditoría

⚑D2 y ⚑D5. Políticas puras: el responsable **efectivo** llega ya resuelto en el recurso.

**Files:**
- Modify: `server/suno/core/policies.py`, `server/suno/core/audit.py`
- Test: `server/suno/core/tests/test_policies.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/core/tests/test_policies.py`:

1. Agregar `Communication` al `from suno.core.models import (...)` existente.
2. En `NoRoleGrantsNothingTests._registry`, al final del diccionario:

```python
            # Correspondencia C4a: responsables, prórroga y seguimiento.
            "can_reassign_correspondence": project(),
            "can_take_correspondence": Communication(org_id=ORG, project_id=uuid.uuid4()),
            "can_extend_correspondence": project(),
            "can_manage_correspondence_followup": ORG,
            "can_see_unassigned_correspondence": ORG,
            "can_see_escalated_correspondence": ORG,
```

3. Al final del archivo:

```python
class CorrespondenceFollowupPolicyTests(SimpleTestCase):
    """C4a, spec 2 (⚑D2, ⚑D5): reasignar y prorrogar, el Gestor; tomar o soltar, quien liga
    respuestas, si no tiene responsable o es suya; la configuración, el Gestor de toda la
    organización."""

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

    def item(self, site: Project, assignee: uuid.UUID | None = None) -> Communication:
        return Communication(org_id=ORG, project_id=site.id, assignee_id=assignee)

    def test_role_matrix(self) -> None:
        site = project()
        #: reasignar, tomar sin responsable, tomar la de otro, tomar la propia, prorrogar,
        #: configurar, ver sin responsable, ver escaladas
        cases = {
            SectionRole.MANAGER: (True, True, False, True, True, True, True, True),
            SectionRole.CONTRIBUTOR: (False, True, False, True, False, False, True, False),
            SectionRole.VIEWER: (False, False, False, False, False, False, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_reassign_correspondence(actor, site),
                        policies.can_take_correspondence(actor, self.item(site)),
                        policies.can_take_correspondence(actor, self.item(site, OTHER_USER)),
                        policies.can_take_correspondence(actor, self.item(site, USER)),
                        policies.can_extend_correspondence(actor, site),
                        policies.can_manage_correspondence_followup(actor, ORG),
                        policies.can_see_unassigned_correspondence(actor, ORG),
                        policies.can_see_escalated_correspondence(actor, ORG),
                    ),
                    expected,
                )

    def test_project_scope(self) -> None:
        site, other = project(), project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_reassign_correspondence(limited, site))
        self.assertFalse(policies.can_reassign_correspondence(limited, other))
        self.assertFalse(policies.can_take_correspondence(limited, self.item(other)))
        self.assertTrue(policies.can_extend_correspondence(limited, site))
        # La configuración de la organización pide toda la organización; ver secciones, no.
        self.assertFalse(policies.can_manage_correspondence_followup(limited, ORG))
        self.assertTrue(policies.can_see_escalated_correspondence(limited, ORG))
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_correspondence_followup(limited, ORG)
```

(`Any`, `AccessScope`, `Section`, `SectionAccess`, `SectionRole`, `Project` y `OTHER_USER` ya están importados o definidos en el archivo: los usa `CorrespondencePolicyTests`.)

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/core/tests/test_policies.py`
Expected: FAIL (`AttributeError: module 'suno.core.policies' has no attribute 'can_reassign_correspondence'`).

- [ ] **Step 3: Implementar las políticas**

En `server/suno/core/policies.py`:

1. En `__all__`, en orden alfabético con los demás: `"AssignableResource"`, `"can_extend_correspondence"`, `"can_manage_correspondence_followup"`, `"can_reassign_correspondence"`, `"can_see_escalated_correspondence"`, `"can_see_unassigned_correspondence"`, `"can_take_correspondence"` y sus seis `check_*`.
2. Después de `class PayrollResource`:

```python
class AssignableResource(OrgScopedResource, Protocol):
    """Una comunicación con su responsable **efectivo** ya resuelto (correspondencia C4a):
    `None` si no tiene o si el que tiene perdió el acceso."""

    project_id: UUID
    assignee_id: UUID | None
```

3. Después de `can_discard_unassigned_mail`:

```python
# Correspondencia C4a (spec 2, ⚑D2, ⚑D5). El Colaborador ya tiene `assign` (C1: ligar
# respuestas); reasignar a otra persona pide además `review` (actuar sobre el trabajo de otro,
# como `can_modify_record`), que solo tiene el Gestor. La matriz no cambia.


def can_reassign_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Asignar, reasignar o quitar el responsable de cualquier comunicación: el Gestor."""
    return _correspondence(
        ctx, project.org_id, project.id, Capability.ASSIGN
    ) and _correspondence(ctx, project.org_id, project.id, Capability.REVIEW)


def can_take_correspondence(ctx: RequestContext, item: AssignableResource) -> bool:
    """Tomar una comunicación sin responsable o soltar la propia: quien liga respuestas
    (Gestor y Colaborador). Nunca quitársela a otro."""
    return item.assignee_id in (None, ctx.user_id) and _correspondence(
        ctx, item.org_id, item.project_id, Capability.ASSIGN
    )


def can_extend_correspondence(ctx: RequestContext, project: ProjectResource) -> bool:
    """Prorrogar lo que debemos (Ley 1755): el Gestor (`schedule`, como los plazos)."""
    return _correspondence(ctx, project.org_id, project.id, Capability.SCHEDULE)


def can_manage_correspondence_followup(ctx: RequestContext, org_id: UUID) -> bool:
    """Configuración del seguimiento de la organización: el Gestor de toda la organización."""
    return user_has_section_capability(ctx, org_id, Section.CORRESPONDENCE, Capability.SCHEDULE)


def can_see_unassigned_correspondence(ctx: RequestContext, org_id: UUID) -> bool:
    """Sección "Sin responsable" de "Mis pendientes" (en las obras que lee): quien puede
    tomarlas."""
    return _correspondence_any_scope(ctx, org_id, Capability.ASSIGN)


def can_see_escalated_correspondence(ctx: RequestContext, org_id: UUID) -> bool:
    """Sección "Escaladas" (en las obras que lee): el Gestor."""
    return _correspondence_any_scope(
        ctx, org_id, Capability.ASSIGN
    ) and _correspondence_any_scope(ctx, org_id, Capability.REVIEW)
```

4. Al final del archivo:

```python
def check_reassign_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reassign_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_take_correspondence(ctx: RequestContext, item: AssignableResource) -> None:
    if not can_take_correspondence(ctx, item):
        raise _denial(ctx, item.org_id)


def check_extend_correspondence(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_extend_correspondence(ctx, project):
        raise _denial(ctx, project.org_id)


def check_manage_correspondence_followup(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_correspondence_followup(ctx, org_id):
        raise _denial(ctx, org_id)


def check_see_unassigned_correspondence(ctx: RequestContext, org_id: UUID) -> None:
    if not can_see_unassigned_correspondence(ctx, org_id):
        raise _denial(ctx, org_id)


def check_see_escalated_correspondence(ctx: RequestContext, org_id: UUID) -> None:
    if not can_see_escalated_correspondence(ctx, org_id):
        raise _denial(ctx, org_id)
```

- [ ] **Step 4: Códigos de auditoría**

En `server/suno/core/audit.py`, al final de `class AuditAction` (después de los de C2 y C3):

```python
    # Correspondencia (pieza C4a): responsables, prórroga y seguimiento.
    COMMUNICATION_ASSIGNED = "communication.assigned"
    COMMUNICATION_EXTENDED = "communication.extended"
    CORRESPONDENCE_PROJECT_SETTINGS_CHANGED = "correspondence_project_settings.changed"
    CORRESPONDENCE_SETTINGS_CHANGED = "correspondence_settings.changed"
```

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/core/tests/test_policies.py`
Expected: PASS (incluidas `test_registry_covers_every_policy_of_the_module` y `test_every_policy_has_its_check_counterpart`).

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/core/policies.py server/suno/core/audit.py server/suno/core/tests/test_policies.py
git commit -m "feat(correspondencia): políticas de responsables, prórroga y seguimiento sin cambiar la matriz

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: Quién puede ser responsable

Spec §1.1 y §1.2, ⚑D3. La regla vive en un solo módulo: la usan el formulario, los servicios, "Mis pendientes", el contador y la ingesta. No importa `services.py` (que sí lo importa a él).

**Files:**
- Create: `server/suno/correspondence/assignees.py`, `server/suno/correspondence/tests/followup_factories.py`
- Test: `server/suno/correspondence/tests/test_assignees.py`

- [ ] **Step 1: Creador rápido de comunicaciones para las pruebas**

`server/suno/correspondence/tests/followup_factories.py`:

```python
"""Comunicaciones de prueba del seguimiento (C4a), creadas directo en la BD: las secciones
necesitan muchas, con fechas límite exactas."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

from django.utils import timezone

from suno.core.access import Section
from suno.core.models import AppUser, Communication, Project, SectionGrant

from .factories import CorrWorld

_numbers = itertools.count(1)


def comm(
    world: CorrWorld,
    due: date,
    *,
    direction: str = "IN",
    assignee: AppUser | None = None,
    project: Project | None = None,
    subject: str = "Solicitud",
    save: bool = True,
    **values: Any,
) -> Communication:
    """Una comunicación abierta que vence en `due` (entrante de la interventoría o saliente)."""
    number = next(_numbers)
    fields: dict[str, Any] = {
        "org": world.org,
        "project": project or world.project,
        "direction": direction,
        "year": 2026,
        "sequence": number,
        "filing_number": f"T-{'E' if direction == 'IN' else 'S'}-2026-{number:05d}",
        "type": world.oficio,
        "subject": subject,
        "document_date": date(2026, 1, 2),
        "received_on": date(2026, 1, 2),
        "sender_entity": world.supervisor if direction == "IN" else None,
        "requires_response": True,
        "response_due_on": due,
        "assignee": assignee,
        "assigned_at": timezone.now() if assignee else None,
        "registered_by": world.admin,
    }
    fields.update(values)
    found = Communication(**fields)
    if save:
        found.save()
    return found


def revoke(user: AppUser, section: Any = Section.CORRESPONDENCE) -> None:
    """Le quita a `user` el acceso a una sección, como "Usuarios y accesos"."""
    SectionGrant.objects.filter(user=user, section=section).update(
        active=False, revoked_at=timezone.now()
    )
```

- [ ] **Step 2: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_assignees.py`:

```python
"""Correspondencia C4a, spec 1.1, 1.2 y 6.3: quién puede ser responsable, responsable efectivo
y por defecto, y lo que ofrece el formulario a cada rol."""

from __future__ import annotations

import unittest

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.models import AppUser, Communication, ProjectCorrespondenceSettings, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.assignees import (
    assignable_users,
    assignee_options,
    correspondence_people,
    default_assignee_id,
    effective_assignee_id,
    filter_by_assignee,
    is_assignable,
    with_assignee,
)

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm, revoke

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class AssigneeTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_who_can_be_assigned(self) -> None:
        w = self.w
        make_user(w.org, username="sin-seccion", role=Role.VIEWER)
        inactive = make_user(w.org, username="inactivo", role=Role.VIEWER)
        grant_correspondence(w, inactive, SectionRole.CONTRIBUTOR)
        AppUser.objects.filter(pk=inactive.pk).update(is_active=False)
        elsewhere = make_user(w.org, username="otra-obra", role=Role.VIEWER)
        grant_correspondence(w, elsewhere, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        corr_world("Otra")
        found = assignable_users(w.ctx(), w.project)
        self.assertEqual({u.pk for u in found}, {w.admin.pk, w.contributor.pk, w.viewer.pk})
        self.assertEqual([str(u) for u in found], sorted(str(u) for u in found))
        self.assertTrue(is_assignable(w.ctx(), w.other_project.pk, elsewhere.pk))
        self.assertFalse(is_assignable(w.ctx(), w.project.pk, elsewhere.pk))
        # Sin Proyectos no podría abrir la comunicación (⚑D3).
        revoke(w.viewer, Section.PROJECTS)
        self.assertFalse(is_assignable(w.ctx(), w.project.pk, w.viewer.pk))
        self.assertIn(elsewhere, correspondence_people(w.ctx()))

    def test_losing_access_reads_as_unassigned_and_keeps_the_field(self) -> None:
        w = self.w
        found = comm(w, TODAY, assignee=w.contributor)
        rows = with_assignee(w.ctx(), Communication.objects.filter(pk=found.pk))
        self.assertEqual(effective_assignee_id(w.ctx(), found), w.contributor.pk)
        self.assertEqual(rows.get().fu_assignee, w.contributor.pk)
        revoke(w.contributor)
        self.assertIsNone(effective_assignee_id(w.ctx(), found))
        self.assertIsNone(rows.get().fu_assignee)
        self.assertEqual(rows.get().assignee_id, w.contributor.pk)

    def test_filter(self) -> None:
        w = self.w
        mine = comm(w, TODAY, assignee=w.admin)
        other = comm(w, TODAY, assignee=w.contributor)
        free = comm(w, TODAY)
        rows = with_assignee(w.ctx(), Communication.objects.all())

        def found(value: str) -> set[object]:
            return set(filter_by_assignee(rows, value, w.admin.pk).values_list("pk", flat=True))

        self.assertEqual(found("yo"), {mine.pk})
        self.assertEqual(found("sin"), {free.pk})
        self.assertEqual(found(str(w.contributor.pk)), {other.pk})
        self.assertEqual(found(""), {mine.pk, other.pk, free.pk})

    def test_default_assignee(self) -> None:
        w = self.w
        self.assertIsNone(default_assignee_id(w.ctx(), w.project))
        ProjectCorrespondenceSettings.objects.create(
            org=w.org, project=w.project, default_assignee=w.viewer, updated_by=w.admin
        )
        self.assertEqual(default_assignee_id(w.ctx(), w.project), w.viewer.pk)
        self.assertIsNone(default_assignee_id(w.ctx(), w.other_project))
        revoke(w.viewer)
        self.assertIsNone(default_assignee_id(w.ctx(), w.project))

    def test_form_options(self) -> None:
        w = self.w
        everyone = {w.admin.pk, w.contributor.pk, w.viewer.pk}
        ctx = w.ctx(w.contributor)

        def options(who: object, current: object = None, creating: bool = False) -> object:
            users, editable = assignee_options(
                who, w.project, current_id=current, creating=creating  # type: ignore[arg-type]
            )
            return {u.pk for u in users}, editable

        self.assertEqual(options(w.ctx(), w.viewer.pk), (everyone, True))
        self.assertEqual(options(ctx), ({w.contributor.pk}, True))
        # De otra persona: sale fijo (⚑D22).
        self.assertEqual(options(ctx, w.viewer.pk), ({w.viewer.pk}, False))
        ProjectCorrespondenceSettings.objects.create(
            org=w.org, project=w.project, default_assignee=w.viewer, updated_by=w.admin
        )
        self.assertEqual(
            options(ctx, creating=True), ({w.contributor.pk, w.viewer.pk}, True)
        )
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_assignees.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.assignees'`.

- [ ] **Step 4: Implementar**

`server/suno/correspondence/assignees.py`:

```python
"""Quién puede ser responsable de una comunicación (correspondencia C4a, spec 1.1, 1.2 y 2).

Es asignable en una obra quien está activo, es miembro de la organización y tiene concesiones
activas de Correspondencia **y** de Proyectos que cubren la obra: lo mismo que necesita para
abrirla (`access.readable_projects`, ⚑D3). Un responsable que pierde el acceso se lee como "sin
responsable" (responsable efectivo) sin borrar el campo, así que el historial no cambia.

`apply_assignment` corre dentro de la transacción de quien llama, con el proyecto y la
comunicación ya bloqueados. Este módulo no importa `services` (que lo usa al radicar y editar).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db.models import Case, Exists, F, OuterRef, Q, QuerySet, UUIDField, When
from django.utils import timezone

from suno.core import audit
from suno.core.access import AccessScope, Section
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    Communication,
    Membership,
    Project,
    ProjectCorrespondenceSettings,
    SectionGrant,
)
from suno.core.policies import can_reassign_correspondence, can_take_correspondence
from suno.core.scoping import scoped_qs

from .common import CorrespondenceRejected

__all__ = [
    "MINE",
    "NOBODY",
    "NOT_ASSIGNABLE",
    "Assignable",
    "apply_assignment",
    "assignable_q",
    "assignable_users",
    "assignee_options",
    "check_assignee",
    "correspondence_people",
    "default_assignee_id",
    "effective_assignee_id",
    "filter_by_assignee",
    "is_assignable",
    "with_assignee",
]

NOT_ASSIGNABLE = "Elige a alguien activo que pueda ver la correspondencia de esta obra."
#: Valores del filtro "Responsable" en la URL; cualquier otro es el id de una persona.
MINE = "yo"
NOBODY = "sin"


@dataclass(frozen=True)
class Assignable:
    """`policies.AssignableResource`: una comunicación con su responsable efectivo."""

    org_id: UUID
    project_id: UUID
    assignee_id: UUID | None


def _covers(ctx: RequestContext, section: Section, user: Any, project: Any) -> Q:
    """Concesión activa de `section` para `user` que cubre `project` (valores u `OuterRef`)."""
    grants = scoped_qs(ctx, SectionGrant).filter(
        user_id=user, section=str(section), active=True
    )
    return Q(Exists(grants.filter(scope=str(AccessScope.ORGANIZATION)))) | Q(
        Exists(
            grants.filter(scope=str(AccessScope.PROJECTS), project_scopes__project_id=project)
        )
    )


def assignable_q(ctx: RequestContext) -> Q:
    """Para filas `Communication`: el responsable guardado conserva el acceso. Falso si no
    hay responsable."""
    user, project = OuterRef("assignee_id"), OuterRef("project_id")
    member = scoped_qs(ctx, Membership).filter(user_id=user, user__is_active=True)
    return (
        Q(Exists(member))
        & _covers(ctx, Section.CORRESPONDENCE, user, project)
        & _covers(ctx, Section.PROJECTS, user, project)
    )


def with_assignee(
    ctx: RequestContext, rows: QuerySet[Communication]
) -> QuerySet[Communication]:
    """Anota `fu_assignee`: el responsable efectivo, o `NULL`."""
    return rows.annotate(
        fu_assignee=Case(
            When(assignable_q(ctx), then=F("assignee_id")),
            default=None,
            output_field=UUIDField(),
        )
    )


def filter_by_assignee(
    rows: QuerySet[Communication], value: str, user_id: UUID
) -> QuerySet[Communication]:
    """`rows` viene de `with_assignee`; `value` ya está validado (`MINE`, `NOBODY` o un id)."""
    if not value:
        return rows
    if value == NOBODY:
        return rows.filter(fu_assignee__isnull=True)
    return rows.filter(fu_assignee=user_id if value == MINE else UUID(value))


def _members(ctx: RequestContext, project_id: UUID) -> QuerySet[Membership]:
    user = OuterRef("user_id")
    return (
        scoped_qs(ctx, Membership)
        .filter(user__is_active=True)
        .filter(
            _covers(ctx, Section.CORRESPONDENCE, user, project_id)
            & _covers(ctx, Section.PROJECTS, user, project_id)
        )
        .select_related("user")
    )


def _by_name(members: QuerySet[Membership]) -> list[AppUser]:
    return sorted((m.user for m in members), key=lambda u: (str(u).lower(), u.username))


def assignable_users(ctx: RequestContext, project: Project) -> list[AppUser]:
    """Quienes pueden ser responsables en la obra, por nombre."""
    return _by_name(_members(ctx, project.pk))


def correspondence_people(ctx: RequestContext) -> list[AppUser]:
    """Quienes tienen la sección, con cualquier alcance: el filtro "Responsable" de la lista de
    la organización."""
    grants = scoped_qs(ctx, SectionGrant).filter(
        user_id=OuterRef("user_id"), section=str(Section.CORRESPONDENCE), active=True
    )
    members = scoped_qs(ctx, Membership).filter(user__is_active=True).filter(Exists(grants))
    return _by_name(members.select_related("user"))


def is_assignable(ctx: RequestContext, project_id: UUID, user_id: UUID) -> bool:
    return _members(ctx, project_id).filter(user_id=user_id).exists()


def effective_assignee_id(ctx: RequestContext, communication: Communication) -> UUID | None:
    found: UUID | None = communication.assignee_id
    if found is None or not is_assignable(ctx, communication.project_id, found):
        return None
    return found


def default_assignee_id(ctx: RequestContext, project: Project) -> UUID | None:
    """Spec 1.2: el responsable por defecto de la obra, si hoy cumple las reglas."""
    found: UUID | None = (
        scoped_qs(ctx, ProjectCorrespondenceSettings)
        .filter(project=project)
        .values_list("default_assignee_id", flat=True)
        .first()
    )
    if found is None or not is_assignable(ctx, project.pk, found):
        return None
    return found


def check_assignee(
    ctx: RequestContext, project: Project, user_id: UUID | None
) -> AppUser | None:
    """El usuario elegido, o un mensaje si no puede responder por la obra."""
    if user_id is None:
        return None
    member = _members(ctx, project.pk).filter(user_id=user_id).first()
    if member is None:
        raise CorrespondenceRejected([NOT_ASSIGNABLE])
    return member.user


def _may_assign(
    ctx: RequestContext,
    project: Project,
    effective: UUID | None,
    target: UUID | None,
) -> bool:
    """Spec 2 (⚑D2): el Gestor, a cualquiera; el Colaborador toma la que no tiene responsable
    o suelta la suya."""
    if can_reassign_correspondence(ctx, project):
        return True
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, effective)):
        return False
    return target == ctx.user_id or (target is None and effective == ctx.user_id)


def apply_assignment(
    ctx: RequestContext, project: Project, communication: Communication, user_id: UUID | None
) -> bool:
    """Asigna o quita el responsable y lo audita. Sin cambio no hace nada (`False`)."""
    if communication.assignee_id == user_id:
        return False
    if communication.voided_at is not None:
        raise CorrespondenceRejected(["Una comunicación anulada no se asigna."])
    if not _may_assign(ctx, project, effective_assignee_id(ctx, communication), user_id):
        raise PermissionDenied
    user = check_assignee(ctx, project, user_id)
    before = communication.assignee
    communication.assignee = user
    communication.assigned_at = timezone.now() if user is not None else None
    communication.save(update_fields=["assignee", "assigned_at"])
    audit.record(
        ctx,
        action=AuditAction.COMMUNICATION_ASSIGNED,
        target=f"communication:{communication.pk}",
        metadata={
            "project": str(project.pk),
            "filing_number": communication.filing_number,
            "from": str(before.pk) if before is not None else None,
            "from_name": str(before) if before is not None else None,
            "to": str(user.pk) if user is not None else None,
            "to_name": str(user) if user is not None else None,
        },
    )
    return True


def assignee_options(
    ctx: RequestContext, project: Project, *, current_id: UUID | None, creating: bool
) -> tuple[list[AppUser], bool]:
    """La lista del campo "Responsable" y si se puede cambiar (spec 2 y 5.1, ⚑D22). El Gestor
    elige entre todos; el Colaborador, entre él mismo y, al radicar, el responsable por defecto
    de la obra. Si la comunicación es de otra persona, al Colaborador le sale fijo."""
    users = assignable_users(ctx, project)
    if can_reassign_correspondence(ctx, project):
        return users, True
    current = current_id if any(u.pk == current_id for u in users) else None
    if current is not None and current != ctx.user_id:
        return [u for u in users if u.pk == current], False
    allowed = {ctx.user_id}
    default = default_assignee_id(ctx, project) if creating else None
    if default is not None:
        allowed.add(default)
    return [u for u in users if u.pk in allowed], True
```

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_assignees.py`
Expected: PASS.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence/assignees.py server/suno/correspondence/tests/followup_factories.py server/suno/correspondence/tests/test_assignees.py
git commit -m "feat(correspondencia): quién puede ser responsable de una comunicación

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Asignar, radicar con responsable y configurar

Spec §1.2, §1.3 y §2. `load_settings` va en `followup_queries.py`, que no depende de los servicios: así `core/navigation.py` (Task 10) no los importa.

**Files:**
- Create: `server/suno/correspondence/followup.py`, `server/suno/correspondence/followup_queries.py` (solo `load_settings`; la Task 8 lo completa)
- Modify: `server/suno/correspondence/services.py`
- Test: `server/suno/correspondence/tests/test_followup_services.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_services.py`:

```python
"""Correspondencia C4a, spec 2, 6.2 y 6.9: asignar, tomar y soltar, radicar y editar con
responsable, y la configuración de la obra y de la organización."""

from __future__ import annotations

import unittest
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.audit import AuditAction
from suno.core.models import (
    AppUser,
    AuditEvent,
    Communication,
    CorrespondenceSettings,
    ProjectCorrespondenceSettings,
    Role,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.followup import assign, set_org_settings, set_project_settings
from suno.correspondence.followup_queries import load_settings
from suno.correspondence.followup_rules import FollowupSettings
from suno.correspondence.services import update_communication, void_communication

from .factories import TODAY, corr_world, data, grant_correspondence, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class FollowupServiceCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.request = register(self.w)

    def events(self, action: str) -> list[dict[str, Any]]:
        return [
            e.metadata for e in AuditEvent.objects.filter(action=action).order_by("created_at")
        ]

    def assign(self, user: AppUser | None, *, by: AppUser | None = None) -> Communication:
        return assign(
            self.w.ctx(by), self.w.project, self.request.pk, user.pk if user else None
        )


@skip_without_db
class AssignTests(FollowupServiceCase):
    def test_the_manager_assigns_and_only_changes_are_audited(self) -> None:
        w = self.w
        found = self.assign(w.contributor)
        self.assertEqual(found.assignee_id, w.contributor.pk)
        self.assertIsNotNone(found.assigned_at)
        self.assign(w.contributor)
        self.assign(w.viewer)
        self.assertIsNone(self.assign(None).assigned_at)
        events = self.events(AuditAction.COMMUNICATION_ASSIGNED)
        self.assertEqual(
            [(e["from"], e["to"]) for e in events],
            [
                (None, str(w.contributor.pk)),
                (str(w.contributor.pk), str(w.viewer.pk)),
                (str(w.viewer.pk), None),
            ],
        )
        self.assertEqual(events[0]["to_name"], str(w.contributor))

    def test_rejects_who_cannot_read_the_project(self) -> None:
        w = self.w
        inactive = make_user(w.org, username="inactivo", role=Role.VIEWER)
        grant_correspondence(w, inactive, SectionRole.CONTRIBUTOR)
        AppUser.objects.filter(pk=inactive.pk).update(is_active=False)
        elsewhere = make_user(w.org, username="otra-obra", role=Role.VIEWER)
        grant_correspondence(w, elsewhere, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        outsider = make_user(w.org, username="sin-seccion", role=Role.VIEWER)
        for user in (inactive, elsewhere, outsider, corr_world("Otra").admin):
            with self.subTest(user.username), self.assertRaises(CorrespondenceRejected):
                self.assign(user)
        self.assertEqual(self.events(AuditAction.COMMUNICATION_ASSIGNED), [])

    def test_the_contributor_takes_and_releases_but_never_takes_from_others(self) -> None:
        w = self.w
        self.assertEqual(
            self.assign(w.contributor, by=w.contributor).assignee_id, w.contributor.pk
        )
        with self.assertRaises(PermissionDenied):
            self.assign(w.viewer, by=w.contributor)
        self.assertIsNone(self.assign(None, by=w.contributor).assignee_id)
        with self.assertRaises(PermissionDenied):
            self.assign(w.viewer, by=w.contributor)
        self.assign(w.viewer)
        for target in (w.contributor, None):
            with self.assertRaises(PermissionDenied):
                self.assign(target, by=w.contributor)
        # El responsable perdió el acceso: se lee como sin responsable y la puede tomar.
        AppUser.objects.filter(pk=w.viewer.pk).update(is_active=False)
        self.assertEqual(
            self.assign(w.contributor, by=w.contributor).assignee_id, w.contributor.pk
        )

    def test_the_viewer_does_not_assign(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.assign(self.w.viewer, by=self.w.viewer)

    def test_another_project_is_404(self) -> None:
        w = self.w
        with self.assertRaises(Http404):
            assign(w.ctx(), w.other_project, self.request.pk, w.contributor.pk)

    def test_voiding_keeps_the_assignee_and_blocks_changes(self) -> None:
        w = self.w
        self.assign(w.contributor)
        void_communication(w.ctx(), w.project, self.request.pk, "Radicada dos veces.")
        self.assertEqual(
            Communication.objects.get(pk=self.request.pk).assignee_id, w.contributor.pk
        )
        with self.assertRaises(CorrespondenceRejected):
            self.assign(w.viewer)


@skip_without_db
class RegisterAndEditTests(FollowupServiceCase):
    def test_register_with_an_assignee(self) -> None:
        w = self.w
        found = register(w, data(w, assignee_id=w.viewer.pk))
        self.assertEqual(found.assignee_id, w.viewer.pk)
        self.assertIsNotNone(found.assigned_at)
        events = self.events(AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual([e["assignee"] for e in events], [None, str(w.viewer.pk)])
        with self.assertRaises(CorrespondenceRejected):
            register(w, data(w, assignee_id=corr_world("Otra").admin.pk))

    def test_the_contributor_registers_for_himself_or_the_default(self) -> None:
        w = self.w
        own = register(w, data(w, assignee_id=w.contributor.pk), user=w.contributor)
        self.assertEqual(own.assignee_id, w.contributor.pk)
        with self.assertRaises(PermissionDenied):
            register(w, data(w, assignee_id=w.viewer.pk), user=w.contributor)
        set_project_settings(w.ctx(), w.project, w.viewer.pk)
        found = register(w, data(w, assignee_id=w.viewer.pk), user=w.contributor)
        self.assertEqual(found.assignee_id, w.viewer.pk)

    def test_editing_only_touches_the_assignee_when_asked(self) -> None:
        w = self.w
        self.assign(w.viewer)
        update_communication(w.ctx(), w.project, self.request.pk, data(w, subject="Otro"))
        self.request.refresh_from_db()
        self.assertEqual((self.request.subject, self.request.assignee_id), ("Otro", w.viewer.pk))
        update_communication(
            w.ctx(), w.project, self.request.pk, data(w, assignee_id=w.contributor.pk), assign=True
        )
        self.request.refresh_from_db()
        self.assertEqual(self.request.assignee_id, w.contributor.pk)
        self.assertEqual(len(self.events(AuditAction.COMMUNICATION_ASSIGNED)), 2)
        self.assign(w.viewer)
        with self.assertRaises(PermissionDenied):
            update_communication(
                w.ctx(w.contributor), w.project, self.request.pk,
                data(w, subject="No pasa", assignee_id=w.contributor.pk), assign=True,
            )  # fmt: skip


@skip_without_db
class SettingsTests(FollowupServiceCase):
    def test_project_settings(self) -> None:
        w = self.w
        set_project_settings(w.ctx(), w.project, w.contributor.pk)
        set_project_settings(w.ctx(), w.project, w.contributor.pk)
        set_project_settings(w.ctx(), w.project, None)
        self.assertEqual(
            [
                (e["before"], e["after"])
                for e in self.events(AuditAction.CORRESPONDENCE_PROJECT_SETTINGS_CHANGED)
            ],
            [(None, str(w.contributor.pk)), (str(w.contributor.pk), None)],
        )
        self.assertEqual(ProjectCorrespondenceSettings.objects.count(), 1)
        with self.assertRaises(PermissionDenied):
            set_project_settings(w.ctx(w.contributor), w.project, w.contributor.pk)
        with self.assertRaises(CorrespondenceRejected):
            set_project_settings(w.ctx(), w.project, corr_world("Otra").admin.pk)

    def test_org_settings(self) -> None:
        w = self.w
        self.assertEqual(load_settings(w.ctx()), FollowupSettings())
        set_org_settings(w.ctx(), FollowupSettings())
        self.assertFalse(CorrespondenceSettings.objects.exists())
        wanted = FollowupSettings(5, 10, 60)
        set_org_settings(w.ctx(), wanted)
        set_org_settings(w.ctx(), wanted)
        self.assertEqual(load_settings(w.ctx()), wanted)
        self.assertEqual(load_settings(corr_world("Otra").ctx()), FollowupSettings())
        events = self.events(AuditAction.CORRESPONDENCE_SETTINGS_CHANGED)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["after"]["stale_after_business_days"], 60)
        with self.assertRaises(CorrespondenceRejected):
            set_org_settings(w.ctx(), FollowupSettings(3, 30, 30))

    def test_org_settings_need_the_whole_organization(self) -> None:
        w = self.w
        grant_correspondence(w, w.contributor, SectionRole.MANAGER,
                             scope=AccessScope.PROJECTS, projects=[w.project])  # fmt: skip
        with self.assertRaises(PermissionDenied):
            set_org_settings(w.ctx(w.contributor), FollowupSettings(5, 10, 60))
        # En su obra sí es Gestor.
        set_project_settings(w.ctx(w.contributor), w.project, w.contributor.pk)
        with self.assertRaises(PermissionDenied):
            set_project_settings(w.ctx(w.contributor), w.other_project, w.contributor.pk)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_services.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.followup'`.

- [ ] **Step 3: `services.py`: radicar y editar con responsable**

1. Agregar `can_reassign_correspondence` al `from suno.core.policies import (...)` y, antes de `from .catalog import default_prefix`, `from .assignees import apply_assignment, check_assignee, default_assignee_id`.
2. En `CommunicationData`, al final:

```python
    #: C4a: responde por la comunicación. Al editar solo cuenta con `assign=True`.
    assignee_id: UUID | None = None
```

3. Antes de `_create`:

```python
def _check_assignee_choice(ctx: RequestContext, project: Project, user_id: UUID | None) -> None:
    """C4a, spec 2 (⚑D2): al radicar, el Colaborador se pone a sí mismo o acepta el responsable
    por defecto de la obra; asignar a otra persona es del Gestor."""
    if user_id is None or user_id == ctx.user_id or can_reassign_correspondence(ctx, project):
        return
    if user_id != default_assignee_id(ctx, project):
        raise PermissionDenied
```

4. En `_create`, después de `kind, parties = _checked(ctx, data, None)`: `assignee = check_assignee(ctx, project, data.assignee_id)`. En el `.create(...)` de la comunicación, después de `registered_by_id=ctx.user_id,`:

```python
        assignee=assignee,
        assigned_at=timezone.now() if assignee is not None else None,
```

   y en la auditoría de `COMMUNICATION_REGISTERED`, la `metadata` pasa a:

```python
        metadata={
            **_metadata(communication),
            "files": len(files),
            "assignee": str(assignee.pk) if assignee is not None else None,
            **(extra or {}),
        },
```

5. En `register_communication`, después de `raise CorrespondenceRejected(errors)`: `_check_assignee_choice(ctx, project, data.assignee_id)`.
6. `update_communication` recibe `assign` y cambia en tres puntos:

```python
def update_communication(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    data: CommunicationData,
    *,
    assign: bool = False,
) -> Communication:
```

   Al final del docstring: `` `assign`: aplica también `data.assignee_id`, con las reglas de C4a (⚑D22).`` Después del bloque `if communication.requires_response and not data.requires_response:`:

```python
        if communication.original_due_on is not None and not data.requires_response:
            # C4a (⚑D17): el CHECK `communication_original_due_needs_response` daría un 500.
            raise CorrespondenceRejected(
                ["La comunicación está prorrogada: no se le quita la respuesta requerida."]
            )
```

   Y justo antes del `return communication`, dentro del `with`, después del `audit.record(...)`:

```python
        if assign:
            apply_assignment(ctx, project, communication, data.assignee_id)
```

- [ ] **Step 4: `followup_queries.py` (inicio) y `followup.py`**

`server/suno/correspondence/followup_queries.py`:

```python
"""Consultas del seguimiento (correspondencia C4a, spec 1.3, 3 y 4)."""

from __future__ import annotations

from suno.core.context import RequestContext
from suno.core.models import CorrespondenceSettings
from suno.core.scoping import scoped_qs

from .followup_rules import FollowupSettings

__all__ = ["load_settings"]


def load_settings(ctx: RequestContext) -> FollowupSettings:
    """La configuración de la organización; sin fila, los valores por defecto (spec 1.3)."""
    row = (
        scoped_qs(ctx, CorrespondenceSettings)
        .values_list(
            "lead_business_days", "escalate_after_business_days", "stale_after_business_days"
        )
        .first()
    )
    return FollowupSettings(*row) if row is not None else FollowupSettings()
```

`server/suno/correspondence/followup.py`:

```python
"""Responsables y configuración del seguimiento (correspondencia C4a, spec 1.2, 1.3 y 2).

Todo en `transaction.atomic`, con la auditoría en la misma transacción. Orden de bloqueos, como
C1: proyecto → comunicación. Las políticas se revisan antes de bloquear. SUNO no envía correos
(decisión 1 de la spec): la asignación se ve en "Mis pendientes".
"""

from __future__ import annotations

from dataclasses import asdict
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CorrespondenceSettings,
    Project,
    ProjectCorrespondenceSettings,
)
from suno.core.policies import (
    can_manage_correspondence_followup,
    can_manage_correspondence_terms,
    can_take_correspondence,
)
from suno.core.scoping import lock_organization, scoped_qs
from suno.materials.common import lock_project

from .assignees import Assignable, apply_assignment, check_assignee
from .common import CorrespondenceRejected
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, settings_errors
from .services import locked_communication

__all__ = ["assign", "set_org_settings", "set_project_settings"]


def assign(
    ctx: RequestContext, project: Project, communication_id: UUID, user_id: UUID | None
) -> Communication:
    """Asigna, reasigna o quita el responsable (`None`). Sin cambio no audita."""
    # Quien no puede ni tomar una libre no asigna nada (el Gestor también tiene `assign`).
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, None)):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        apply_assignment(ctx, project, communication, user_id)
    return communication


def set_project_settings(
    ctx: RequestContext, project: Project, default_assignee_id: UUID | None
) -> None:
    """Responsable por defecto de la obra (spec 1.2): el Gestor de la obra."""
    if not can_manage_correspondence_terms(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        rows = scoped_qs(ctx, ProjectCorrespondenceSettings)
        row = rows.select_for_update().filter(project=project).first()
        before = row.default_assignee_id if row is not None else None
        if before == default_assignee_id:
            return
        user = check_assignee(ctx, project, default_assignee_id)
        if row is None:
            rows.create(
                org_id=ctx.org_id,
                project=project,
                default_assignee=user,
                updated_by_id=ctx.user_id,
            )
        else:
            row.default_assignee = user
            row.updated_by_id = ctx.user_id
            row.save(update_fields=["default_assignee", "updated_by", "updated_at"])
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_PROJECT_SETTINGS_CHANGED,
            target=f"project:{project.pk}",
            metadata={
                "before": str(before) if before else None,
                "after": str(default_assignee_id) if default_assignee_id else None,
            },
        )


def set_org_settings(ctx: RequestContext, value: FollowupSettings) -> None:
    """Configuración del seguimiento (spec 1.3): el Gestor de toda la organización. Bloquea la
    organización, que es lo que serializa la primera vez (aún sin fila)."""
    if not can_manage_correspondence_followup(ctx, ctx.org_id):
        raise PermissionDenied
    errors = settings_errors(value)
    if errors:
        raise CorrespondenceRejected(errors)
    with transaction.atomic():
        lock_organization(ctx)
        before = load_settings(ctx)
        if before == value:
            return
        scoped_qs(ctx, CorrespondenceSettings).update_or_create(
            org_id=ctx.org_id, defaults={**asdict(value), "updated_by_id": ctx.user_id}
        )
        audit.record(
            ctx,
            action=AuditAction.CORRESPONDENCE_SETTINGS_CHANGED,
            target=f"organization:{ctx.org_id}",
            metadata={"before": asdict(before), "after": asdict(value)},
        )
```

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_services.py suno/correspondence/tests/test_services.py suno/correspondence/tests/test_actions.py suno/correspondence/tests/test_concurrency.py`
Expected: PASS. Si una prueba de C1 o C2 compara la `metadata` completa de `communication.registered`, se le agrega `"assignee": None`.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): asignar, tomar y soltar, y configuración del seguimiento

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Prórroga de la Ley 1755

Spec §1.4, ⚑D14, ⚑D15 y ⚑D17.

**Files:**
- Modify: `server/suno/correspondence/followup.py`
- Test: `server/suno/correspondence/tests/test_extension.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_extension.py`:

```python
"""Correspondencia C4a, spec 1.4 y 6.4: la prórroga y el tope del doble de la Ley 1755."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Communication, CommunicationType
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deadlines import due_date
from suno.correspondence.followup import extend, extension_cap
from suno.correspondence.services import current_state, update_communication, void_communication

from .factories import TODAY, corr_world, data, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

REASON = "La interventoría pidió más información."
ONE_DAY = timedelta(days=1)


@skip_without_db
class ExtensionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.petition = CommunicationType.objects.get(org=self.w.org, name="Derecho de petición")

    def file_petition(self, **values: Any) -> Communication:
        fields = {
            "type_id": self.petition.pk,
            "response_due_on": due_date(TODAY, 15, "business"),
            **values,
        }
        return register(self.w, data(self.w, **fields))

    def extend(self, item: Communication, due: date, **values: Any) -> Communication:
        ctx = self.w.ctx(values.pop("by", None))
        return extend(ctx, self.w.project, item.pk, due, values.pop("reason", REASON), **values)

    def rejects(self, text: str, item: Communication, due: date, **values: Any) -> None:
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.extend(item, due, **values)
        self.assertIn(text, " ".join(caught.exception.errors))

    def test_up_to_the_double_in_business_days(self) -> None:
        item = self.file_petition()
        first = item.response_due_on
        cap = due_date(TODAY, 30, "business")
        self.assertEqual(cap, date(2026, 5, 7))  # con Semana Santa y el 1 de mayo
        self.assertEqual(extension_cap(self.w.ctx(), self.w.project, item), cap)
        self.rejects("Ley 1755", item, cap + ONE_DAY)
        found = self.extend(item, cap)
        self.assertEqual((found.response_due_on, found.original_due_on), (cap, first))
        self.assertEqual((found.extended_by_id, found.extension_reason), (self.w.admin.pk, REASON))
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_EXTENDED)
        self.assertEqual(
            (event.metadata["before"], event.metadata["after"], event.metadata["original"]),
            (first.isoformat(), "2026-05-07", first.isoformat()),
        )

    def test_up_to_the_double_in_calendar_days(self) -> None:
        kind = CommunicationType.objects.create(
            org=self.w.org, name="Tutela", requires_response=True, response_days=10,
            response_day_kind="calendar", statutory_petition=True,
        )  # fmt: skip
        received = date(2026, 3, 14)
        item = self.file_petition(type_id=kind.pk, received_on=received, document_date=received,
                                  response_due_on=date(2026, 3, 24))  # fmt: skip
        # 14/03 + 20 días = Viernes Santo: corre al lunes 06/04.
        self.rejects("06/04/2026", item, date(2026, 4, 7))
        self.assertEqual(self.extend(item, date(2026, 4, 6)).response_due_on, date(2026, 4, 6))

    def test_successive_extensions_keep_the_first_original_and_the_same_cap(self) -> None:
        item = self.file_petition()
        first = item.response_due_on
        self.extend(item, date(2026, 4, 24))
        found = self.extend(item, date(2026, 5, 7), reason="Segundo motivo de la prórroga.")
        self.assertEqual(found.original_due_on, first)
        self.assertEqual(found.extension_reason, "Segundo motivo de la prórroga.")
        self.rejects("Ley 1755", item, date(2026, 5, 8))
        self.assertEqual(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_EXTENDED).count(), 2
        )

    def test_the_cap_ignores_a_manual_edit_of_the_date(self) -> None:
        item = self.file_petition()
        edited = date(2026, 4, 20)
        update_communication(
            self.w.ctx(), self.w.project, item.pk,
            data(self.w, type_id=self.petition.pk, response_due_on=edited),
        )  # fmt: skip
        self.rejects("07/05/2026", item, date(2026, 5, 8))
        self.assertEqual(self.extend(item, date(2026, 5, 7)).original_due_on, edited)

    def test_a_type_without_days_falls_back_to_the_calendar_gap(self) -> None:
        item = self.file_petition(response_due_on=date(2026, 3, 30))
        CommunicationType.objects.filter(pk=self.petition.pk).update(response_days=None)
        self.assertEqual(
            extension_cap(self.w.ctx(), self.w.project, item), date(2026, 4, 9)
        )  # 20/03 + 2 × 10

    def test_other_types_are_free_but_need_a_reason(self) -> None:
        item = register(self.w)
        self.assertIsNone(extension_cap(self.w.ctx(), self.w.project, item))
        self.rejects("motivo", item, date(2026, 12, 1), reason="Corto")
        self.assertEqual(self.extend(item, date(2026, 12, 1)).response_due_on, date(2026, 12, 1))

    def test_what_cannot_be_extended(self) -> None:
        w = self.w
        owed = register(w, outbound(w, type_id=w.oficio.pk, requires_response=True,
                                    response_due_on=date(2026, 4, 8)))  # fmt: skip
        self.rejects("debemos", owed, date(2026, 4, 20))
        informative = register(w, data(w, requires_response=False, response_due_on=None))
        self.rejects("debemos", informative, date(2026, 4, 20))
        voided = register(w)
        void_communication(w.ctx(), w.project, voided.pk, "Radicada dos veces.")
        self.rejects("pendiente o vencida", voided, date(2026, 4, 20))
        answered = register(w)
        register(w, outbound(w, responds_to=(answered.filing_number,)))
        self.rejects("pendiente o vencida", answered, date(2026, 4, 20))
        with self.assertRaises(PermissionDenied):
            self.extend(register(w), date(2026, 4, 20), by=w.contributor)

    def test_the_new_date_moves_forward(self) -> None:
        item = register(self.w)
        self.rejects("posterior", item, date(2026, 4, 8))
        late = register(self.w, data(self.w, received_on=date(2026, 3, 2),
                                     response_due_on=date(2026, 3, 16)))  # fmt: skip
        self.rejects("hoy", late, date(2026, 3, 18))

    def test_the_notice_is_an_outbound_of_the_project(self) -> None:
        w = self.w
        item = register(w)
        inbound = register(w)
        elsewhere = register(w, outbound(w), project=w.other_project)
        notice = register(w, outbound(w))
        due = date(2026, 4, 20)
        self.rejects("saliente", item, due, notice_number=inbound.filing_number)
        self.rejects("No hay en la obra", item, due, notice_number=elsewhere.filing_number)
        found = self.extend(item, due, notice_number=f" {notice.filing_number.lower()} ")
        self.assertEqual(found.extension_notice_id, notice.pk)
        void_communication(w.ctx(), w.project, notice.pk, "Radicada dos veces.")
        self.rejects("saliente", item, date(2026, 4, 21), notice_number=notice.filing_number)

    def test_an_answer_within_the_new_date_is_on_time(self) -> None:
        w = self.w
        item = register(w, data(w, received_on=date(2026, 3, 2),
                                response_due_on=date(2026, 3, 16)))  # fmt: skip
        self.assertEqual(current_state(w.ctx(), item, TODAY), "overdue")
        self.extend(item, date(2026, 3, 27))
        register(w, outbound(w, responds_to=(item.filing_number,)))
        item.refresh_from_db()
        self.assertEqual(current_state(w.ctx(), item, TODAY), "answered_on_time")

    def test_an_extended_one_keeps_requiring_a_response(self) -> None:
        item = register(self.w)
        self.extend(item, date(2026, 4, 20))
        with self.assertRaises(CorrespondenceRejected):
            update_communication(
                self.w.ctx(), self.w.project, item.pk,
                data(self.w, requires_response=False, response_due_on=None),
            )  # fmt: skip
```

(`elsewhere` es la primera saliente de `other_project`, que no tiene código: su prefijo es `PRY`, distinto del `OB-1` de la obra.)

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_extension.py`
Expected: FAIL con `ImportError: cannot import name 'extend'`.

- [ ] **Step 3: Implementar**

En `server/suno/correspondence/followup.py`: agregar `"extend"` y `"extension_cap"` a `__all__`; a los imports, `from datetime import date`, `from django.utils import timezone`, `CommunicationType` y `CorrespondenceEntity` (de `suno.core.models`), `can_extend_correspondence`, `from .catalog import resolve_term`, `clean_reason` (de `.common`), `from .deadlines import doubled_due_date`, `current_state` (de `.services`) y `from .states import INBOUND, OPEN_STATES, OUTBOUND`. Cambiar la primera línea del docstring por `"""Responsables, prórroga y configuración del seguimiento (correspondencia C4a, spec 1 y 2).`. Al final:

```python
def extension_cap(
    ctx: RequestContext, project: Project, communication: Communication
) -> date | None:
    """Tope del doble (spec 1.4, art. 14 de la Ley 1755), o `None` si el tipo no está sujeto.

    Se cuenta desde el recibo con el plazo que resuelve hoy `resolve_term`, aunque alguien haya
    editado la fecha límite a mano. Si ese plazo ya no trae días, el doble de la distancia en
    días calendario hasta la fecha límite original (⚑D15)."""
    kind = scoped_qs(ctx, CommunicationType).get(pk=communication.type_id)
    if not kind.statutory_petition:
        return None
    entity = (
        scoped_qs(ctx, CorrespondenceEntity).filter(pk=communication.sender_entity_id).first()
    )
    term = resolve_term(ctx, project, kind, communication.direction, entity)
    if term.requires_response and term.days is not None:
        return doubled_due_date(communication.received_on, term.days, term.kind)
    original = communication.original_due_on or communication.response_due_on
    if original is None:
        return None
    return communication.received_on + 2 * (original - communication.received_on)


def _notice(ctx: RequestContext, project: Project, number: str) -> Communication | None:
    """La saliente con que se informó la prórroga, por su radicado (⚑D14). No se modifica: no
    se bloquea."""
    wanted = number.strip().upper()
    if not wanted:
        return None
    found = scoped_qs(ctx, Communication).filter(project=project, filing_number=wanted).first()
    if found is None:
        raise CorrespondenceRejected([f"No hay en la obra una comunicación con radicado {wanted}."])
    if found.direction != OUTBOUND or found.voided_at is not None:
        raise CorrespondenceRejected(
            ["El aviso de la prórroga debe ser una saliente de la obra, sin anular."]
        )
    return found


def extend(
    ctx: RequestContext,
    project: Project,
    communication_id: UUID,
    new_due_on: date,
    reason: str,
    notice_number: str = "",
) -> Communication:
    """Prorroga lo que debemos (spec 1.4): solo una entrante abierta que requiere respuesta, con
    motivo, hacia adelante y dentro del tope si aplica la Ley 1755. El estado derivado no
    cambia: la fecha que vale es `response_due_on`."""
    if not can_extend_correspondence(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la prórroga")
    today = timezone.localdate()
    with transaction.atomic():
        lock_project(ctx, project)
        communication = locked_communication(ctx, project, communication_id)
        before = communication.response_due_on
        if communication.direction != INBOUND or before is None:
            raise CorrespondenceRejected(
                ["Solo se prorroga lo que debemos: una entrante que requiere respuesta."]
            )
        if current_state(ctx, communication, today) not in OPEN_STATES:
            raise CorrespondenceRejected(["Solo se prorroga una comunicación pendiente o vencida."])
        if new_due_on <= before:
            raise CorrespondenceRejected(
                [f"La nueva fecha límite debe ser posterior a la actual ({before:%d/%m/%Y})."]
            )
        if new_due_on < today:
            raise CorrespondenceRejected(["La nueva fecha límite no puede ser anterior a hoy."])
        cap = extension_cap(ctx, project, communication)
        if cap is not None and new_due_on > cap:
            raise CorrespondenceRejected(
                [
                    "La Ley 1755 permite prorrogar hasta el doble del plazo inicial: a más "
                    f"tardar el {cap:%d/%m/%Y}."
                ]
            )
        notice = _notice(ctx, project, notice_number)
        original = communication.original_due_on or before
        communication.original_due_on = original
        communication.response_due_on = new_due_on
        communication.extended_at = timezone.now()
        communication.extended_by_id = ctx.user_id
        communication.extension_reason = text
        communication.extension_notice = notice
        communication.save(
            update_fields=[
                "original_due_on",
                "response_due_on",
                "extended_at",
                "extended_by",
                "extension_reason",
                "extension_notice",
            ]
        )
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXTENDED,
            target=f"communication:{communication.pk}",
            metadata={
                "project": str(project.pk),
                "filing_number": communication.filing_number,
                "before": before.isoformat(),
                "after": new_due_on.isoformat(),
                "original": original.isoformat(),
                "reason": text,
                "notice": notice.filing_number if notice is not None else None,
            },
        )
    return communication
```

(La última prórroga manda: si la nueva no trae aviso, `extension_notice` queda vacío; el anterior sigue en la auditoría.)

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_extension.py`
Expected: PASS.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/followup.py server/suno/correspondence/tests/test_extension.py
git commit -m "feat(correspondencia): prórroga con el tope del doble de la Ley 1755

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Secciones, lista y contador en SQL

Spec §3.1 a §3.3 y §4; ⚑D6 a ⚑D13.

**Files:**
- Modify: `server/suno/correspondence/followup_queries.py`, `server/suno/correspondence/queries.py`
- Test: `server/suno/correspondence/tests/test_followup_queries.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_queries.py`:

```python
"""Correspondencia C4a, spec 3, 4, 6.3 y 6.5: las secciones en SQL iguales a las puras, el
resumen, el contador y la lista de la organización."""

from __future__ import annotations

import itertools
import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.core.access import AccessScope, SectionRole
from suno.core.models import AppUser, Communication, CommunicationResponse, CorrespondenceSettings
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.access import readable_projects
from suno.correspondence.assignees import effective_assignee_id
from suno.correspondence.followup_queries import (
    FollowupFilters,
    audience_for,
    followup_rows,
    followup_summary,
    open_rows,
    section_filters,
    urgent_count,
)
from suno.correspondence.followup_rules import (
    ESCALATED,
    OVERDUE_MINE,
    OWED,
    SECTIONS,
    SOON_MINE,
    TODAY_MINE,
    UNASSIGNED,
    URGENT,
    FollowupSettings,
    cutoffs,
    is_stale,
    section_of,
)
from suno.correspondence.services import current_state

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm, revoke

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: Alrededor de cada corte: 30 días hábiles (08/02), escalamiento (17/03), hoy (20/03), fin de
#: semana y festivo (21 a 23/03) y último día de "pronto" (26/03).
DATES = [
    date(2026, 1, 15), date(2026, 2, 8), date(2026, 2, 9), date(2026, 3, 16), date(2026, 3, 17),
    date(2026, 3, 18), date(2026, 3, 19), TODAY, date(2026, 3, 21), date(2026, 3, 23),
    date(2026, 3, 24), date(2026, 3, 26), date(2026, 3, 27), date(2026, 4, 8),
]  # fmt: skip


class FollowupQueryCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def sections(self, user: AppUser | None = None) -> dict[str, list[str]]:
        found = followup_summary(self.w.ctx(user), TODAY)
        return {s.code: [row.subject for row in s.rows] for s in found.sections}


@skip_without_db
class SameRuleTests(FollowupQueryCase):
    def check(self, settings: FollowupSettings) -> None:
        """Todas las filas, para cada rol: la sección en SQL es la de `section_of`, una sola, y el
        contador es la suma de las urgentes."""
        cut = cutoffs(TODAY, settings)
        for user in (self.w.admin, self.w.contributor, self.w.viewer):
            ctx = self.w.ctx(user)
            audience = audience_for(ctx)
            expected: dict[Any, str | None] = {}
            urgent = 0
            for row in Communication.objects.all():
                state = current_state(ctx, row, TODAY)
                section = section_of(
                    direction=row.direction, state=state, due=row.response_due_on,
                    assignee_id=effective_assignee_id(ctx, row), audience=audience, cut=cut,
                )  # fmt: skip
                expected[row.pk] = section
                stale = is_stale(state, row.response_due_on, cut)
                urgent += section in URGENT and not stale
            found: dict[Any, str | None] = dict.fromkeys(expected)
            rows = open_rows(ctx, readable_projects(ctx))
            for code, condition in section_filters(ctx, audience, cut).items():
                for pk in rows.filter(condition).values_list("pk", flat=True):
                    self.assertIsNone(found[pk], "una comunicación en dos secciones")
                    found[pk] = code
            with self.subTest(user=user.username, settings=settings):
                self.assertEqual(found, expected)
                self.assertEqual(urgent_count(ctx, TODAY), urgent)

    def test_sql_matches_the_pure_rule(self) -> None:
        w = self.w
        gone = AppUser.objects.create_user(username="retirado", password="x", org=w.org)
        people = (None, w.admin, w.contributor, w.viewer, gone)
        for direction, assignee, due in itertools.product(("IN", "OUT"), people, DATES):
            comm(w, due, direction=direction, assignee=assignee)
        # Las cerradas, anuladas, informativas y respondidas no tienen sección.
        comm(w, TODAY, closed_without_response_at="2026-03-01T00:00Z",
             closed_without_response_by=w.admin,
             closed_without_response_reason="Ya no aplica.")  # fmt: skip
        comm(w, TODAY, voided_at="2026-03-01T00:00Z", voided_by=w.admin,
             void_reason="Radicada dos veces.")  # fmt: skip
        comm(w, TODAY, requires_response=False, response_due_on=None)
        answered = comm(w, date(2026, 3, 19), assignee=w.admin)
        reply = comm(w, TODAY, direction="OUT", requires_response=False, response_due_on=None)
        CommunicationResponse.objects.create(
            org=w.org, request=answered, response=reply, created_by=w.admin
        )
        # Una respuesta anulada no responde: sigue vencida.
        reopened = comm(w, date(2026, 3, 19), assignee=w.admin)
        void = comm(w, TODAY, direction="OUT", requires_response=False, response_due_on=None,
                    voided_at="2026-03-01T00:00Z", voided_by=w.admin,
                    void_reason="Radicada dos veces.")  # fmt: skip
        CommunicationResponse.objects.create(
            org=w.org, request=reopened, response=void, created_by=w.admin
        )
        self.check(FollowupSettings())
        CorrespondenceSettings.objects.create(
            org=w.org, lead_business_days=1, escalate_after_business_days=1,
            stale_after_business_days=10, updated_by=w.admin,
        )  # fmt: skip
        self.check(FollowupSettings(1, 1, 10))


@skip_without_db
class SummaryTests(FollowupQueryCase):
    def test_one_in_each_section(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin, subject="vencida")
        comm(w, TODAY, assignee=w.admin, subject="hoy")
        comm(w, date(2026, 3, 26), assignee=w.admin, subject="pronto")
        comm(w, date(2026, 3, 24), subject="libre pronto")
        comm(w, date(2026, 3, 2), subject="libre vencida")
        comm(w, date(2026, 3, 17), assignee=w.contributor, subject="escalada")
        comm(w, date(2026, 3, 18), assignee=w.contributor, subject="aún no escala")
        comm(w, date(2026, 3, 19), direction="OUT", assignee=w.admin, subject="nos deben")
        comm(w, date(2026, 3, 18), direction="OUT", subject="nos deben, libre")
        comm(w, date(2026, 2, 8), assignee=w.admin, subject="antigua")
        comm(w, date(2026, 2, 8), direction="OUT", assignee=w.viewer, subject="antigua ajena")
        self.assertEqual(
            self.sections(),
            {
                OVERDUE_MINE: ["vencida"],
                TODAY_MINE: ["hoy"],
                SOON_MINE: ["pronto"],
                UNASSIGNED: ["libre vencida", "libre pronto"],
                ESCALATED: ["escalada"],
                OWED: ["nos deben, libre", "nos deben"],
            },
        )
        self.assertEqual(tuple(self.sections()), SECTIONS)
        self.assertEqual(followup_summary(w.ctx(), TODAY).stale, 1)
        self.assertEqual(
            self.sections(w.contributor),
            {
                OVERDUE_MINE: ["escalada", "aún no escala"],  # suyas
                UNASSIGNED: ["libre vencida", "libre pronto"],
            },
        )
        self.assertEqual(self.sections(w.viewer), {})

    def test_losing_access_moves_it_to_unassigned(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.contributor, subject="x")
        self.assertEqual(self.sections(), {})  # un día de atraso: todavía no escala
        self.assertEqual(urgent_count(w.ctx(w.contributor), TODAY), 1)
        revoke(w.contributor)
        self.assertEqual(self.sections(), {UNASSIGNED: ["x"]})
        self.assertEqual(urgent_count(w.ctx(), TODAY), 0)  # lo sin responsable no suma

    def test_project_scope(self) -> None:
        w = self.w
        comm(w, TODAY, subject="obra")
        comm(w, TODAY, subject="otra", project=w.other_project)
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        self.assertEqual(self.sections(w.contributor), {UNASSIGNED: ["otra"]})
        self.assertEqual(self.sections(), {UNASSIGNED: ["obra", "otra"]})
        comm(corr_world("Ajena"), TODAY)
        self.assertEqual(self.sections(), {UNASSIGNED: ["obra", "otra"]})

    def test_fifty_rows_per_section(self) -> None:
        for _ in range(52):
            comm(self.w, TODAY)
        section = followup_summary(self.w.ctx(), TODAY).sections[0]
        self.assertEqual((len(section.rows), section.total), (50, 52))


@skip_without_db
class ListTests(FollowupQueryCase):
    def rows(self, user: AppUser | None = None, **query: str) -> list[str]:
        filters = FollowupFilters.from_query(query)
        return [r.subject for r in followup_rows(self.w.ctx(user), filters, TODAY)]

    def test_filters(self) -> None:
        w = self.w
        comm(w, date(2026, 2, 8), subject="antigua", assignee=w.admin)
        comm(w, date(2026, 3, 18), subject="vencida", assignee=w.contributor)
        comm(w, TODAY, subject="pronto", project=w.other_project)
        comm(w, date(2026, 4, 8), subject="pendiente", direction="OUT", sender_entity=None)
        comm(w, TODAY, subject="informativa", requires_response=False, response_due_on=None)
        self.assertEqual(self.rows(), ["antigua", "vencida", "pronto", "pendiente"])
        self.assertEqual(self.rows(estado="pendiente"), ["pendiente"])
        self.assertEqual(self.rows(estado="pronto"), ["pronto"])
        self.assertEqual(self.rows(estado="vencida"), ["vencida"])
        self.assertEqual(self.rows(estado="antiguas"), ["antigua"])
        self.assertEqual(self.rows(estado="todas")[-1], "informativa")
        self.assertEqual(self.rows(responsable="yo"), ["antigua"])
        self.assertEqual(self.rows(responsable="sin"), ["pronto", "pendiente"])
        self.assertEqual(self.rows(responsable=str(w.contributor.pk)), ["vencida"])
        self.assertEqual(self.rows(sentido="OUT"), ["pendiente"])
        self.assertEqual(self.rows(obra=str(w.other_project.pk)), ["pronto"])
        self.assertEqual(self.rows(entidad=str(w.supplier.pk)), [])
        self.assertEqual(self.rows(desde="2026-03-19", hasta="2026-03-31"), ["pronto"])
        self.assertEqual(self.rows(seccion=UNASSIGNED), ["pronto"])
        self.assertEqual(self.rows(seccion="antiguas"), ["antigua"])
        self.assertEqual(self.rows(estado="raro", responsable="nadie", seccion="x"), self.rows())

    def test_another_organization_or_project_is_empty(self) -> None:
        w, other = self.w, corr_world("Ajena")
        comm(other, TODAY, subject="ajena")
        comm(w, TODAY, subject="propia")
        self.assertEqual(self.rows(obra=str(other.project.pk)), [])
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        self.assertEqual(self.rows(w.contributor, obra=str(w.project.pk), estado="todas"), [])

    def test_the_query_round_trips(self) -> None:
        query = {"seccion": UNASSIGNED, "responsable": "sin", "estado": "pronto", "sentido": "IN"}
        filters = FollowupFilters.from_query(query)
        self.assertEqual(
            filters.query, "responsable=sin&sentido=IN&estado=pronto&seccion=unassigned"
        )
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_queries.py`
Expected: FAIL con `ImportError: cannot import name 'FollowupFilters'`.

- [ ] **Step 3: Hacer público `involves`**

En `server/suno/correspondence/queries.py`, renombrar `_involves` a `involves` (la definición y sus dos usos, en `register_rows` y `entity_summary`) y agregar `"involves"` a `__all__`.

- [ ] **Step 4: Implementar**

`server/suno/correspondence/followup_queries.py`, completo:

```python
"""Consultas del seguimiento (correspondencia C4a, spec 1.3, 3 y 4).

- `section_filters` expresa en SQL la misma regla que `followup_rules.section_of`
  (`test_followup_queries` comprueba que coinciden). Son condiciones sobre columnas y
  excluyentes: entre las abiertas, vencida es `response_due_on < hoy` (⚑D7). Lo propio se
  compara con `assignee_id` sin revisar el acceso: quien mira una obra legible lo tiene.
- `followup_summary` hace un número constante de consultas (⚑D10).
- `urgent_count` es una sola consulta (⚑D8): corre en cada página, dentro del menú. Este módulo
  no importa los servicios porque lo carga `core.navigation`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache, reduce
from operator import or_
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.db.models import (
    Count,
    DateField,
    Exists,
    F,
    Func,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce

from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationResponse,
    CorrespondenceSettings,
    Project,
)
from suno.core.policies import (
    can_see_escalated_correspondence,
    can_see_unassigned_correspondence,
)
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .assignees import MINE, NOBODY, assignable_q, filter_by_assignee, with_assignee
from .deadlines import business_days_back
from .followup_rules import (
    ESCALATE_RANGE,
    ESCALATED,
    OVERDUE_MINE,
    OWED,
    SECTION_LABELS,
    SECTIONS,
    SHOWS_ASSIGNEE,
    SOON_MINE,
    STALE,
    STALE_RANGE,
    TODAY_MINE,
    UNASSIGNED,
    Audience,
    Cutoffs,
    FollowupSettings,
    cutoffs,
)
from .queries import involves, with_state
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALL",
    "LIST_STATES",
    "SECTION_LIMIT",
    "FollowupFilters",
    "FollowupSection",
    "FollowupSummary",
    "audience_for",
    "followup_rows",
    "followup_summary",
    "load_settings",
    "open_rows",
    "section_filters",
    "urgent_count",
]

SECTION_LIMIT = 50
#: Estados de la lista (spec 3.3); "todas" incluye las cerradas (⚑D13).
ALL = "todas"
LIST_STATES = {
    "pendiente": "Pendiente",
    "pronto": "Vence pronto",
    "vencida": "Vencida",
    STALE: "Vencida antigua",
    ALL: "Todas (también cerradas)",
}


def load_settings(ctx: RequestContext) -> FollowupSettings:
    """La configuración de la organización; sin fila, los valores por defecto (spec 1.3)."""
    row = (
        scoped_qs(ctx, CorrespondenceSettings)
        .values_list(
            "lead_business_days", "escalate_after_business_days", "stale_after_business_days"
        )
        .first()
    )
    return FollowupSettings(*row) if row is not None else FollowupSettings()


def audience_for(ctx: RequestContext) -> Audience:
    return Audience(
        user_id=ctx.user_id,
        sees_unassigned=can_see_unassigned_correspondence(ctx, ctx.org_id),
        sees_escalated=can_see_escalated_correspondence(ctx, ctx.org_id),
    )


def open_rows(ctx: RequestContext, projects: QuerySet[Project]) -> QuerySet[Communication]:
    """Lo **pendiente** de C4a (spec 3.1): requiere respuesta, sin anular, sin cerrar y sin una
    respuesta vigente. Es `state in (pending, overdue)` de C1 escrito sobre columnas, para usar
    el índice `communication_open_due_idx`."""
    answered = scoped_qs(ctx, CommunicationResponse).filter(
        request=OuterRef("pk"), response__voided_at__isnull=True
    )
    return (
        scoped_qs(ctx, Communication)
        .filter(
            project__in=projects,
            requires_response=True,
            voided_at__isnull=True,
            closed_without_response_at__isnull=True,
        )
        .filter(~Exists(answered))
    )


def _escalated(ctx: RequestContext, until: Any) -> Q:
    """Entrante de otro responsable con acceso, vencida hasta `until` (una fecha o su expresión
    en SQL)."""
    return (
        Q(direction=INBOUND, assignee__isnull=False, response_due_on__lte=until)
        & ~Q(assignee_id=ctx.user_id)
        & assignable_q(ctx)
    )


def section_filters(ctx: RequestContext, audience: Audience, cut: Cutoffs) -> dict[str, Q]:
    """La condición de cada sección que este usuario puede ver, sobre filas de `open_rows`."""
    mine = Q(assignee_id=audience.user_id)
    nobody = Q(assignee__isnull=True) | ~assignable_q(ctx)
    inbound = Q(direction=INBOUND)
    found = {
        OVERDUE_MINE: inbound & mine & Q(response_due_on__lt=cut.today),
        TODAY_MINE: inbound & mine & Q(response_due_on=cut.today),
        SOON_MINE: inbound
        & mine
        & Q(response_due_on__gt=cut.today, response_due_on__lte=cut.soon_until),
    }
    owed = mine
    if audience.sees_unassigned:
        found[UNASSIGNED] = inbound & Q(response_due_on__lte=cut.soon_until) & nobody
    if audience.sees_escalated:
        found[ESCALATED] = _escalated(ctx, cut.escalate_until)
        owed = mine | nobody
    found[OWED] = Q(direction=OUTBOUND, response_due_on__lt=cut.today) & owed
    return found


@dataclass(frozen=True)
class FollowupSection:
    code: str
    rows: list[Communication]
    total: int

    @property
    def label(self) -> str:
        return SECTION_LABELS[self.code]

    @property
    def shows_assignee(self) -> bool:
        return self.code in SHOWS_ASSIGNEE

    @property
    def can_take(self) -> bool:
        """Quien ve "Sin responsable" puede tomar sus comunicaciones (spec 3.2)."""
        return self.code == UNASSIGNED


@dataclass(frozen=True)
class FollowupSummary:
    sections: list[FollowupSection]
    #: Antiguas que caerían en alguna de estas secciones (⚑D11).
    stale: int
    settings: FollowupSettings


def _shown(ctx: RequestContext, rows: QuerySet[Communication], today: date) -> Any:
    """Lo que pinta una fila: estado, contraparte, responsable efectivo y relaciones."""
    return with_assignee(ctx, with_state(ctx, rows, today)).select_related(
        "project", "type", "sender_entity", "assignee"
    )


def followup_summary(ctx: RequestContext, today: date) -> FollowupSummary:
    settings = load_settings(ctx)
    cut = cutoffs(today, settings)
    rows = open_rows(ctx, readable_projects(ctx))
    filters = section_filters(ctx, audience_for(ctx), cut)
    fresh = Q(response_due_on__gt=cut.stale_until)
    counts = rows.aggregate(
        stale=Count("pk", filter=~fresh & reduce(or_, filters.values())),
        **{code: Count("pk", filter=fresh & condition) for code, condition in filters.items()},
    )
    sections = [
        FollowupSection(
            code=code,
            rows=list(
                _shown(ctx, rows.filter(fresh & filters[code]), today).order_by(
                    "response_due_on", "filing_number"
                )[:SECTION_LIMIT]
            ),
            total=counts[code],
        )
        for code in SECTIONS
        if counts.get(code)
    ]
    return FollowupSummary(sections=sections, stale=counts["stale"], settings=settings)


@lru_cache(maxsize=4)
def _cut_dates(today: date) -> tuple[date, ...]:
    """El corte de 1, 2, … 120 días hábiles de atraso (posición 1 en SQL)."""
    highest = max(ESCALATE_RANGE[1], STALE_RANGE[1])
    return tuple(business_days_back(today, days) for days in range(1, highest + 1))


def _cut(ctx: RequestContext, field: str, default: int, today: date) -> Func:
    """La fecha de corte que corresponde a la configuración de la organización, dentro de la
    misma consulta (⚑D8): `(ARRAY[fechas])[(SELECT campo …)]`."""
    days = Coalesce(
        Subquery(scoped_qs(ctx, CorrespondenceSettings).values(field)[:1]), Value(default)
    )
    dates = Value(list(_cut_dates(today)), output_field=ArrayField(DateField()))
    return Func(
        dates, days, template="(%(expressions)s]", arg_joiner=")[", output_field=DateField()
    )


def urgent_count(ctx: RequestContext, today: date) -> int:
    """Contador del menú (spec 4): vencidas y que vencen hoy a mi cargo y, para el Gestor, las
    escaladas; sin las antiguas. Una consulta."""
    defaults = FollowupSettings()
    stale = _cut(ctx, "stale_after_business_days", defaults.stale_after_business_days, today)
    urgent = Q(assignee_id=ctx.user_id)
    if can_see_escalated_correspondence(ctx, ctx.org_id):
        urgent |= _escalated(
            ctx,
            _cut(
                ctx,
                "escalate_after_business_days",
                defaults.escalate_after_business_days,
                today,
            ),
        )
    return (
        open_rows(ctx, readable_projects(ctx))
        .filter(direction=INBOUND, response_due_on__lte=today, response_due_on__gt=stale)
        .filter(urgent)
        .count()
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
class FollowupFilters:
    """Filtros de la lista de la organización (spec 3.3); un valor desconocido se ignora."""

    project_id: UUID | None = None
    assignee: str = ""
    direction: str = ""
    state: str = ""
    entity_id: UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    section: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> FollowupFilters:
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        direction = query.get("sentido", "")
        state = query.get("estado", "")
        section = query.get("seccion", "")
        return cls(
            project_id=_uuid(query.get("obra")),
            assignee=assignee,
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            state=state if state in LIST_STATES else "",
            entity_id=_uuid(query.get("entidad")),
            due_from=_date(query.get("desde")),
            due_to=_date(query.get("hasta")),
            section=section if section in (*SECTIONS, STALE) else "",
        )

    @property
    def query(self) -> str:
        values = {
            "obra": str(self.project_id) if self.project_id else "",
            "responsable": self.assignee,
            "sentido": self.direction,
            "estado": self.state,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "desde": self.due_from.isoformat() if self.due_from else "",
            "hasta": self.due_to.isoformat() if self.due_to else "",
            "seccion": self.section,
        }
        return urlencode({key: value for key, value in values.items() if value})


def followup_rows(ctx: RequestContext, filters: FollowupFilters, today: date) -> Any:
    """La lista completa de las obras visibles. Una obra ajena o sin acceso da una lista vacía."""
    cut = cutoffs(today, load_settings(ctx))
    projects = readable_projects(ctx)
    if filters.project_id:
        projects = projects.filter(pk=filters.project_id)
    if filters.state == ALL and not filters.section:
        rows = scoped_qs(ctx, Communication).filter(project__in=projects)
    else:
        rows = open_rows(ctx, projects)
    if filters.state == "pendiente":
        rows = rows.filter(response_due_on__gt=cut.soon_until)
    elif filters.state == "pronto":
        rows = rows.filter(response_due_on__gte=today, response_due_on__lte=cut.soon_until)
    elif filters.state == "vencida":
        rows = rows.filter(response_due_on__lt=today, response_due_on__gt=cut.stale_until)
    elif filters.state == STALE:
        rows = rows.filter(response_due_on__lte=cut.stale_until)
    if filters.section:
        conditions = section_filters(ctx, audience_for(ctx), cut)
        if filters.section == STALE:
            rows = rows.filter(reduce(or_, conditions.values())).filter(
                response_due_on__lte=cut.stale_until
            )
        elif filters.section in conditions:
            rows = rows.filter(conditions[filters.section]).filter(
                response_due_on__gt=cut.stale_until
            )
        else:
            rows = rows.none()
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.entity_id:
        rows = rows.filter(involves(ctx, filters.entity_id))
    if filters.due_from:
        rows = rows.filter(response_due_on__gte=filters.due_from)
    if filters.due_to:
        rows = rows.filter(response_due_on__lte=filters.due_to)
    found = filter_by_assignee(_shown(ctx, rows, today), filters.assignee, ctx.user_id)
    return found.order_by(F("response_due_on").asc(nulls_last=True), "filing_number")
```

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_queries.py suno/correspondence/tests/test_queries.py suno/correspondence/tests/test_followup_services.py`
Expected: PASS. Si el `Func` de `_cut` falla en PostgreSQL, imprimir `str(rows.query)`: la forma esperada es `… > (%s::date[])[COALESCE((SELECT …), 30)]`.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence
git commit -m "feat(correspondencia): secciones, lista y contador del seguimiento en SQL

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Responsable por defecto en la ingesta de correo

Spec §5.7, ⚑D28. `filing_data` es el paso común de IMAP y Microsoft Graph; corre dentro del `transaction.atomic` del correo.

**Files:**
- Modify: `server/suno/correspondence/mail_ingest.py`
- Test: `server/suno/correspondence/tests/test_followup_ingest.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_ingest.py`:

```python
"""Correspondencia C4a, spec 5.7 y 6.8: la ingesta de C2 (IMAP) y C3 (Microsoft) radica con el
responsable por defecto de la obra, si puede verla."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Communication,
    MailRule,
    ProjectCorrespondenceSettings,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import CorrWorld
from .followup_factories import revoke
from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml
from .ms_factories import message, microsoft_world, with_microsoft_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def prepare(world: CorrWorld) -> None:
    """Una regla que radica lo de la interventoría y el Colaborador como responsable por
    defecto."""
    MailRule.objects.create(
        org=world.org, name="R", priority=1, party_domain="interventoria.com",
        project=world.project, type=world.oficio, action="file", created_by=world.admin,
    )  # fmt: skip
    ProjectCorrespondenceSettings.objects.create(
        org=world.org, project=world.project, default_assignee=world.contributor,
        updated_by=world.admin,
    )  # fmt: skip


class IngestCase(TestCase):
    def check(self, world: CorrWorld, expected: Any) -> None:
        found = Communication.objects.get()
        self.assertEqual(found.assignee_id, expected)
        self.assertEqual(found.assigned_at is not None, expected is not None)
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.metadata["assignee"], str(expected) if expected else None)
        self.assertEqual(event.metadata["source"], "mail")


@skip_without_db
class ImapTests(IngestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        prepare(self.w.corr)
        self.w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))

    def sync(self) -> None:
        ctx = ingest_context(self.w.corr.org.pk)
        report = sync_account(ctx, self.w.account.pk, force=True, **self.w.run_kwargs())
        self.assertEqual(report.counts, {"filed": 1})

    def test_the_default_assignee(self) -> None:
        self.sync()
        self.check(self.w.corr, self.w.corr.contributor.pk)

    def test_without_access_it_stays_unassigned(self) -> None:
        revoke(self.w.corr.contributor)
        self.sync()
        self.check(self.w.corr, None)


@skip_without_db
class MicrosoftTests(IngestCase):
    def setUp(self) -> None:
        with_microsoft_settings(self)
        self.w = microsoft_world()
        prepare(self.w.corr)
        self.w.ms.add(message(1))

    def test_the_default_assignee(self) -> None:
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        self.check(self.w.corr, self.w.corr.contributor.pk)

    def test_without_access_it_stays_unassigned(self) -> None:
        revoke(self.w.corr.contributor)
        self.assertEqual(self.w.sync().counts, {"filed": 1})
        self.check(self.w.corr, None)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_ingest.py`
Expected: FAIL en los dos `test_the_default_assignee` (`None != UUID(...)`); los otros dos pasan.

- [ ] **Step 3: Implementar**

En `server/suno/correspondence/mail_ingest.py`: agregar `from .assignees import default_assignee_id` antes de `from .catalog import resolve_term` y, en `filing_data`, como último argumento del `CommunicationData(...)` que devuelve (después de `responds_to=...`):

```python
        # C4a (spec 5.7, ⚑D28): el de la obra, si hoy puede verla; si no, sin responsable.
        assignee_id=default_assignee_id(ctx, project),
```

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_ingest.py suno/correspondence/tests/test_mail_filing.py suno/correspondence/tests/test_mail_sync.py suno/correspondence/tests/test_ms_sync.py`
Expected: PASS.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/mail_ingest.py server/suno/correspondence/tests/test_followup_ingest.py
git commit -m "feat(correspondencia): la ingesta radica con el responsable por defecto de la obra

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Contador en el menú lateral

Spec §4; ⚑D8, ⚑D9 y ⚑D20. El enlace del menú todavía va al directorio: lo cambia la Task 13, cuando existe la página.

**Files:**
- Modify: `server/suno/core/navigation.py`, `server/suno/core/templates/suno/_sidebar.html`, `server/suno/core/static/suno/css/web.css` y las siete plantillas que lo cargan
- Test: `server/suno/correspondence/tests/test_followup_navigation.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_navigation.py`:

```python
"""Correspondencia C4a, spec 4 y 6.7: el contador del menú lateral."""

from __future__ import annotations

import logging
import unittest
from datetime import date
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.authn.tests.factories import make_user
from suno.core.context import RequestContext
from suno.core.models import Role
from suno.core.navigation import platform_navigation
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PAGE = "/plataforma/correspondencia/tipos/"


@skip_without_db
class CounterTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def queries(self, ctx: RequestContext) -> tuple[object, list[str]]:
        """El contador y sus consultas, sin los puntos de guardado (en la prueba ya hay una
        transacción; en producción no)."""
        with CaptureQueriesContext(connection) as captured:
            found = platform_navigation(ctx)["CORRESPONDENCE_URGENT"]
        sql = [q["sql"] for q in captured.captured_queries]
        return found, [s for s in sql if "SAVEPOINT" not in s]

    def test_counts_what_is_urgent_in_one_query(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin)
        comm(w, TODAY, assignee=w.admin)
        comm(w, date(2026, 3, 24), assignee=w.admin)  # pronto: no suma
        comm(w, TODAY)  # sin responsable: no suma
        comm(w, date(2026, 2, 8), assignee=w.admin)  # antigua: no suma
        comm(w, date(2026, 3, 19), direction="OUT", assignee=w.admin)  # nos deben: no suma
        comm(w, date(2026, 3, 17), assignee=w.contributor)  # escalada
        found, sql = self.queries(w.ctx())
        self.assertEqual((found, len(sql)), (3, 1))
        found, sql = self.queries(w.ctx(w.contributor))
        self.assertEqual((found, len(sql)), (1, 1))
        self.assertEqual(self.queries(w.ctx(w.viewer))[0], 0)

    def test_no_query_without_the_section(self) -> None:
        outsider = make_user(self.w.org, username="sin-seccion", role=Role.VIEWER)
        self.assertEqual(self.queries(self.w.ctx(outsider)), (None, []))

    def page(self, count: int) -> str:
        self.client.force_login(self.w.admin)
        with mock.patch("suno.core.navigation.urgent_count", return_value=count):
            return self.client.get(PAGE).content.decode()

    def test_the_badge(self) -> None:
        self.assertNotIn("nav-count", self.page(0))
        page = self.page(1)
        self.assertIn('<span class="nav-count" aria-hidden="true">1</span>', page)
        self.assertIn(", 1 pendiente urgente</span>", page)
        self.assertIn(", 3 pendientes urgentes</span>", self.page(3))
        self.assertIn('aria-hidden="true">99</span>', self.page(99))
        self.assertIn('aria-hidden="true">99+</span>', self.page(100))

    def test_a_failure_does_not_break_the_page(self) -> None:
        """La falla es de la BD: el punto de guardado deja usable la conexión (⚑D9)."""

        def broken(*_args: object) -> int:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 / 0")
            return 0

        self.client.force_login(self.w.admin)
        with (
            mock.patch("suno.core.navigation.urgent_count", side_effect=broken),
            self.assertLogs("suno.core.navigation", logging.ERROR),
        ):
            page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "nav-count")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_navigation.py`
Expected: FAIL con `KeyError: 'CORRESPONDENCE_URGENT'` y `AttributeError` al simular `urgent_count`.

- [ ] **Step 3: `core/navigation.py`**

El archivo completo pasa a ser:

```python
"""Estado de navegación derivado del mismo RequestContext que autoriza."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from suno.core.access import Section
from suno.core.context import RequestContext
from suno.core.policies import can_manage_organization, can_read_labor_registry
from suno.correspondence.followup_queries import urgent_count

logger = logging.getLogger(__name__)


def _correspondence_urgent(ctx: RequestContext) -> int | None:
    """Pendientes urgentes de correspondencia (pieza C4a, spec 4). Si falla, el menú sale sin
    número. El punto de guardado evita que un error de la BD deje abortada la transacción de
    quien pinta la página (⚑D9)."""
    try:
        with transaction.atomic():
            return urgent_count(ctx, timezone.localdate())
    except Exception:
        logger.exception("No se pudo contar lo urgente de correspondencia para el menú.")
        return None


def platform_navigation(ctx: RequestContext) -> dict[str, Any]:
    found: dict[str, Any] = {
        section: ctx.has_section_access(section) for section in Section.values
    }
    # "Trabajadores" (costos, pieza 6d): solo con Mano de obra en toda la organización.
    found["LABOR_REGISTRY"] = can_read_labor_registry(ctx, ctx.org_id)
    # "Organización" (costos, pieza 7b, ⚑D2): solo quien administra la organización.
    found["ORGANIZATION"] = can_manage_organization(ctx, ctx.org_id)
    # Una consulta, y solo con la sección.
    found["CORRESPONDENCE_URGENT"] = (
        _correspondence_urgent(ctx) if found[str(Section.CORRESPONDENCE)] else None
    )
    return found
```

(Si el arranque falla por un import circular, comprobar que `followup_queries` no importe `services`, `followup` ni `projects.views`: solo `access`, `assignees`, `queries`, `deadlines`, `followup_rules` y `core`.)

- [ ] **Step 4: Plantilla y CSS**

En `server/suno/core/templates/suno/_sidebar.html`, en la línea de Correspondencia, reemplazar ` Correspondencia</a>{% endif %}` por:

```html
 Correspondencia{% if navigation.CORRESPONDENCE_URGENT %}<span class="nav-count" aria-hidden="true">{% if navigation.CORRESPONDENCE_URGENT > 99 %}99+{% else %}{{ navigation.CORRESPONDENCE_URGENT }}{% endif %}</span><span class="sr-only">, {{ navigation.CORRESPONDENCE_URGENT }} pendiente{{ navigation.CORRESPONDENCE_URGENT|pluralize }} urgente{{ navigation.CORRESPONDENCE_URGENT|pluralize }}</span>{% endif %}</a>{% endif %}
```

Al final de `server/suno/core/static/suno/css/web.css`:

```css

/* Contador del menú (correspondencia C4a). El enlace es una cuadrícula ícono | texto | contador;
   colapsado (768-1100 px) oculta el texto con font-size: 0, por eso el contador fija el suyo. */
.sidebar-nav a .nav-count { min-width: 20px; padding: 0 6px; border-radius: 10px; background: var(--suno-red); color: var(--suno-white); font-size: 11px; font-weight: 600; line-height: 18px; text-align: center; }
@media (min-width: 768px) and (max-width: 1100px) {
  .sidebar-nav a { position: relative; }
  .sidebar-nav a .nav-count { position: absolute; top: 2px; right: 8px; min-width: 16px; padding: 0 4px; font-size: 10px; line-height: 16px; }
}
```

Cambiar la versión del archivo en las siete plantillas que lo cargan:

```bash
grep -rl "css/web.css' %}?v=20261112-names-v1" server/suno/core/templates/suno | xargs sed -i "s/css\/web.css' %}?v=20261112-names-v1/css\/web.css' %}?v=20261219-corresp-c4a/"
grep -rn "css/web.css" server/suno/core/templates | grep -vc "20261219-corresp-c4a"     # debe dar 0
```

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_navigation.py suno/core/tests suno/projects/tests suno/equipment`
Expected: PASS. Una prueba que cuente consultas de una página completa con `assertNumQueries` y un usuario con Correspondencia sube en 1 (más `SAVEPOINT` y `RELEASE`, que solo existen dentro de la transacción de la prueba): actualizar el número con un comentario que diga por qué.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/core server/suno/correspondence/tests/test_followup_navigation.py
git commit -m "feat(correspondencia): contador de pendientes urgentes en el menú lateral

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Detalle y registro de la obra

Spec §5.2 y §5.3: responsable con sus acciones, semáforo, prórroga, columna y filtro en el registro, e historial (⚑D24).

**Files:**
- Modify: `server/suno/correspondence/{forms,queries,views,urls,access}.py`, `server/suno/core/templates/suno/correspondence/{detail,list}.html`, `server/suno/core/static/suno/css/projects.css`, `server/suno/core/templates/suno/projects/base.html`
- Test: `server/suno/correspondence/tests/test_followup_project_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_project_views.py`:

```python
"""Correspondencia C4a, spec 5.1 a 5.4 y 6.9: responsable, semáforo y prórroga en las pantallas
de la obra."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.core.models import Communication, CommunicationType
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, data, outbound, register
from .followup_factories import comm, revoke

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ProjectPagesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.admin)

    def post(self, path: str, **values: Any) -> Any:
        return self.client.post(self.root + path, values)


@skip_without_db
class DetailTests(ProjectPagesCase):
    def setUp(self) -> None:
        super().setUp()
        self.item = register(self.w)
        self.base = f"{self.item.pk}/"

    def page(self) -> Any:
        return self.client.get(self.root + self.base)

    def test_the_manager_assigns_and_sees_the_signal(self) -> None:
        w = self.w
        page = self.page()
        self.assertContains(page, "Sin responsable")
        self.assertContains(page, '<span class="co-state co-signal-ok">Vence el 08/04/2026</span>')
        response = self.post(self.base + "responsable/", responsable=str(w.contributor.pk))
        self.assertRedirects(response, self.root + self.base)
        page = self.page()
        self.assertContains(page, f'value="{w.contributor.pk}" selected')
        self.assertContains(page, f"De nadie a {w.contributor}")
        self.post(self.base + "responsable/", responsable="")
        self.item.refresh_from_db()
        self.assertIsNone(self.item.assignee_id)

    def test_someone_from_another_organization_is_refused(self) -> None:
        other = corr_world("Otra")
        response = self.client.post(
            self.root + self.base + "responsable/", {"responsable": str(other.admin.pk)},
            follow=True,
        )  # fmt: skip
        self.assertContains(response, "Elige a alguien activo")
        self.item.refresh_from_db()
        self.assertIsNone(self.item.assignee_id)

    def test_the_contributor_takes_and_releases(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        self.assertContains(self.page(), "Tomarla")
        self.assertNotContains(self.page(), "Prorrogar")
        self.post(self.base + "responsable/", responsable=str(w.contributor.pk))
        self.assertContains(self.page(), "Soltarla")
        self.assertNotContains(self.page(), "Tomarla")
        Communication.objects.filter(pk=self.item.pk).update(assignee=w.viewer)
        page = self.page()
        self.assertNotContains(page, "Tomarla")
        self.assertNotContains(page, "Soltarla")
        for path, values in (
            ("responsable/", {"responsable": str(w.contributor.pk)}),
            ("prorrogar/", {"new_due_on": "2026-04-20", "reason": "Un motivo suficiente."}),
        ):
            self.assertEqual(self.post(self.base + path, **values).status_code, 403)

    def test_the_viewer_only_reads(self) -> None:
        w = self.w
        Communication.objects.filter(pk=self.item.pk).update(assignee=w.contributor)
        self.client.force_login(w.viewer)
        page = self.page()
        self.assertContains(page, str(w.contributor))
        self.assertNotContains(page, "Seguimiento</h2>")
        response = self.post(self.base + "responsable/", responsable=str(w.viewer.pk))
        self.assertEqual(response.status_code, 403)

    def test_losing_access_reads_as_unassigned(self) -> None:
        Communication.objects.filter(pk=self.item.pk).update(assignee=self.w.contributor)
        revoke(self.w.contributor)
        self.assertContains(self.page(), "<dt>Responsable</dt><dd>Sin responsable</dd>", html=False)

    def test_other_projects_and_organizations_are_404(self) -> None:
        w, other = self.w, corr_world("Otra")
        foreign = register(other)
        elsewhere = register(w, project=w.other_project)
        for path in ("responsable/", "prorrogar/"):
            for item in (foreign, elsewhere):
                self.assertEqual(self.post(f"{item.pk}/{path}").status_code, 404)
            url = f"/plataforma/proyectos/{other.project.pk}/correspondencia/{foreign.pk}/{path}"
            self.assertEqual(self.client.post(url).status_code, 404)

    def test_extend_with_the_cap_in_sight(self) -> None:
        w = self.w
        petition = CommunicationType.objects.get(org=w.org, name="Derecho de petición")
        item = register(w, data(w, type_id=petition.pk, response_due_on=date(2026, 4, 15)))
        notice = register(w, outbound(w))
        page = self.client.get(f"{self.root}{item.pk}/")
        self.assertContains(page, "puede ir hasta el 07/05/2026")
        values = {"new_due_on": "2026-05-08", "reason": "Falta el concepto del diseñador."}
        response = self.client.post(f"{self.root}{item.pk}/prorrogar/", values, follow=True)
        self.assertContains(response, "La Ley 1755 permite prorrogar")
        values.update(new_due_on="2026-05-07", notice=notice.filing_number)
        page = self.client.post(f"{self.root}{item.pk}/prorrogar/", values, follow=True)
        self.assertContains(page, "Antes vencía el 15/04/2026")
        self.assertContains(page, "Falta el concepto del diseñador.")
        self.assertContains(page, f"/{notice.pk}/")
        self.assertContains(page, "Nueva fecha límite: 07/05/2026")
        response = self.client.post(
            f"{self.root}{item.pk}/prorrogar/", {"new_due_on": "", "reason": ""}, follow=True
        )
        self.assertContains(response, "Escribe la nueva fecha límite y el motivo")

    def test_what_we_are_owed_is_not_extended(self) -> None:
        w = self.w
        owed = register(w, outbound(w, type_id=w.oficio.pk, requires_response=True,
                                    response_due_on=date(2026, 4, 8)))  # fmt: skip
        self.assertNotContains(self.client.get(f"{self.root}{owed.pk}/"), "Prorrogar")


@skip_without_db
class RegisterTests(ProjectPagesCase):
    def test_column_signal_and_filter(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 16), subject="la mía", assignee=w.admin)
        comm(w, TODAY, subject="la otra", assignee=w.contributor)
        comm(w, TODAY, subject="la libre")
        page = self.client.get(self.root)
        self.assertContains(page, "Vencida hace 4 días hábiles")
        self.assertContains(page, "Vence hoy")
        self.assertContains(page, "<th scope=\"col\">Responsable</th>")
        for value, expected in (("yo", "la mía"), (w.contributor.pk, "la otra"),
                                ("sin", "la libre")):  # fmt: skip
            found = self.client.get(self.root, {"responsable": str(value)}).context["rows"]
            self.assertEqual([row[0].subject for row in found], [expected])
        self.assertEqual(
            len(self.client.get(self.root, {"responsable": "raro"}).context["rows"]), 3
        )
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_project_views.py`
Expected: FAIL (404 en `responsable/` y `prorrogar/`; falta "Sin responsable").

- [ ] **Step 3: Formularios**

En `server/suno/correspondence/forms.py`: agregar `AppUser` a los imports de `suno.core.models`; debajo de `EMPTY`:

```python
NO_ASSIGNEE = [("", "Sin responsable")]


def _people(users: Iterable[AppUser]) -> list[tuple[str, str]]:
    return NO_ASSIGNEE + [(str(user.pk), str(user)) for user in users]
```

y después de `LinkForm`:

```python
class AssigneeForm(forms.Form):
    """Responsable de una comunicación o por defecto de la obra (C4a)."""

    responsable = forms.ChoiceField(label="Responsable", required=False)

    def __init__(self, *args: Any, users: Iterable[AppUser], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["responsable"].choices = _people(users)

    def user_id(self) -> UUID | None:
        return _one(self.cleaned_data["responsable"])


class ExtendForm(forms.Form):
    """Prórroga de lo que debemos (C4a, spec 1.4)."""

    new_due_on = forms.DateField(label="Nueva fecha límite", widget=_date())
    reason = forms.CharField(
        label="Motivo (al menos 10 letras)",
        max_length=500,
        widget=forms.Textarea(attrs={"rows": 2}),
    )
    notice = forms.CharField(
        label="Radicado de la saliente con que se informó", max_length=40, required=False
    )
```

- [ ] **Step 4: Filtro del registro e historial en `queries.py`**

1. Imports: `from .assignees import MINE, NOBODY, filter_by_assignee, with_assignee` (antes de `.common`).
2. En `ACTION_LABELS`: `AuditAction.COMMUNICATION_ASSIGNED: "Responsable",` y `AuditAction.COMMUNICATION_EXTENDED: "Prorrogada",`.
3. En `RegisterFilters`: el campo `assignee: str = ""` al final; en `from_query`, antes del `return`:

```python
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
```

   y `assignee=assignee,` como último argumento de `cls(...)`; en `query`, `"responsable": self.assignee,` al final del diccionario.
4. En `register_rows`: envolver la consulta con el responsable, agregar `"assignee"` al `select_related` y el filtro. Queda:

```python
    rows = with_assignee(
        ctx,
        with_state(
            ctx,
            scoped_qs(ctx, Communication)
            .filter(project=project)
            .select_related("type", "sender_entity", "sender_contact", "registered_by", "assignee"),
            today,
        ),
    )
    rows = filter_by_assignee(rows, filters.assignee, ctx.user_id)
```

   (el resto de la función no cambia).

- [ ] **Step 5: Vistas y URL**

En `server/suno/correspondence/access.py`, en `get_communication`, agregar al `select_related`: `"assignee"`, `"extended_by"` y `"extension_notice"`.

En `server/suno/correspondence/urls.py`, después de `anular/`:

```python
    path(C + "responsable/", views.assign_view, name="assign"),
    path(C + "prorrogar/", views.extend_view, name="extend"),
```

En `server/suno/correspondence/views.py`:

1. Imports: `from suno.core.policies import (...)` + `can_extend_correspondence`, `can_reassign_correspondence`, `can_take_correspondence`; `from .assignees import NOT_ASSIGNABLE, Assignable, assignable_users, effective_assignee_id`; `from .followup import assign, extend, extension_cap`; `from .followup_queries import load_settings`; `from .followup_rules import followup_signal`; `AssigneeForm` y `ExtendForm` en el de `.forms`.
2. En `register_list`, el bucle de filas y dos claves del contexto:

```python
    followup_settings = load_settings(ctx)
    rows = []
    for row in page.object_list:
        state = str(getattr(row, "state", ""))
        signal = followup_signal(state, row.response_due_on, today, followup_settings)
        assignee = row.assignee if getattr(row, "fu_assignee", None) else None
        rows.append((row, counterpart(row), state, STATE_LABELS[state], signal, assignee))
```

```python
            "people": [(str(user.pk), str(user)) for user in assignable_users(ctx, project)],
```

   (No llamarla `settings`: taparía `django.conf.settings`, importado arriba.)
3. En `_event_detail`, antes de `if data.get("reason")`:

```python
    if event.action == AuditAction.COMMUNICATION_ASSIGNED:
        parts.append(f"De {data.get('from_name') or 'nadie'} a {data.get('to_name') or 'nadie'}")
    if event.action == AuditAction.COMMUNICATION_EXTENDED and data.get("after"):
        parts.append(f"Nueva fecha límite: {date.fromisoformat(data['after']):%d/%m/%Y}")
```

4. En `detail`, calcular antes del `return` y agregar al contexto:

```python
    today = timezone.localdate()
    effective = effective_assignee_id(ctx, communication)
    can_reassign = can_reassign_correspondence(ctx, project) and not voided
    can_take = (
        not voided
        and not can_reassign
        and can_take_correspondence(ctx, Assignable(project.org_id, project.pk, effective))
    )
    can_extend = (
        can_extend_correspondence(ctx, project)
        and communication.direction == INBOUND
        and state in OPEN_STATES
    )
```

```python
            "signal": followup_signal(
                state, communication.response_due_on, today, load_settings(ctx)
            ),
            "assignee": communication.assignee if effective is not None else None,
            "can_reassign": can_reassign,
            "can_take": can_take and effective is None,
            "can_release": can_take and effective is not None,
            "assign_form": AssigneeForm(
                users=assignable_users(ctx, project), initial={"responsable": str(effective or "")}
            )
            if can_reassign
            else None,
            "can_extend": can_extend,
            "extension_cap": extension_cap(ctx, project, communication) if can_extend else None,
            "extend_form": ExtendForm(),
```

   (y `current_state(ctx, communication, timezone.localdate())` pasa a usar `today`, que se define arriba).
5. Después de `void`:

```python
@login_required(login_url="platform_login")
@require_POST
def assign_view(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    """Asignar (Gestor), o tomar y soltar (C4a, spec 2). El servicio decide quién puede."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    form = AssigneeForm(request.POST, users=assignable_users(ctx, project))
    if not form.is_valid():
        messages.error(request, NOT_ASSIGNABLE)
        return redirect("correspondence:detail", project.pk, communication.pk)
    user_id = form.user_id()
    return _act(
        request,
        project,
        communication.pk,
        lambda: assign(ctx, project, communication.pk, user_id),
        "Responsable asignado." if user_id else "La comunicación quedó sin responsable.",
    )


@login_required(login_url="platform_login")
@require_POST
def extend_view(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    """Prórroga de la Ley 1755 (C4a, spec 1.4): solo el Gestor."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    if not can_extend_correspondence(ctx, project):
        raise PermissionDenied
    form = ExtendForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe la nueva fecha límite y el motivo de la prórroga.")
        return redirect("correspondence:detail", project.pk, communication.pk)
    values = form.cleaned_data
    return _act(
        request,
        project,
        communication.pk,
        lambda: extend(
            ctx,
            project,
            communication.pk,
            values["new_due_on"],
            values["reason"],
            values.get("notice") or "",
        ),
        "Comunicación prorrogada. Informa a la contraparte el motivo y la nueva fecha.",
    )
```

- [ ] **Step 6: Plantillas y CSS**

En `detail.html`, la línea de "Fecha límite" se reemplaza por:

```html
    <dt>Fecha límite</dt><dd>{% if communication.requires_response %}{{ communication.response_due_on|date:"d/m/Y" }}{% if signal %} <span class="co-state co-signal-{{ signal.code }}">{{ signal.text }}</span>{% endif %}{% else %}No requiere respuesta{% endif %}</dd>
    {% if communication.extended_at %}<dt>Prorrogada</dt><dd>Antes vencía el {{ communication.original_due_on|date:"d/m/Y" }} · {{ communication.extended_by }} · {{ communication.extended_at|date:"d/m/Y" }} · {{ communication.extension_reason }}{% if communication.extension_notice %} · Informada con <a href="{% url 'correspondence:detail' project.pk communication.extension_notice_id %}">{{ communication.extension_notice.filing_number }}</a>{% endif %}</dd>{% endif %}
    <dt>Responsable</dt><dd>{% if assignee %}{{ assignee }} · desde el {{ communication.assigned_at|date:"d/m/Y" }}{% else %}Sin responsable{% endif %}</dd>
```

y, entre la sección de datos (`co-detail`) y la de "Soportes":

```html
{% if can_reassign or can_take or can_release or can_extend %}
<section class="cl-panel" aria-labelledby="co-followup">
  <h2 id="co-followup">Seguimiento</h2>
  {% if can_reassign %}
  <form method="post" action="{% url 'correspondence:assign' project.pk communication.pk %}" class="co-form co-inline">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=assign_form.responsable %}
    <button class="button secondary" type="submit">Asignar</button>
  </form>
  {% elif can_take %}
  <form method="post" action="{% url 'correspondence:assign' project.pk communication.pk %}" class="co-form">{% csrf_token %}<input type="hidden" name="responsable" value="{{ request.user.pk }}"><p class="co-actions"><button class="button secondary" type="submit">Tomarla</button></p></form>
  {% elif can_release %}
  <form method="post" action="{% url 'correspondence:assign' project.pk communication.pk %}" class="co-form">{% csrf_token %}<input type="hidden" name="responsable" value=""><p class="co-actions"><button class="button secondary" type="submit">Soltarla</button></p></form>
  {% endif %}
  {% if can_extend %}
  <h3>Prorrogar</h3>
  <p class="cl-note">{% if extension_cap %}Este tipo está sujeto a la Ley 1755: la nueva fecha puede ir hasta el {{ extension_cap|date:"d/m/Y" }}, el doble del plazo inicial.{% else %}Este tipo no tiene tope de ley.{% endif %} SUNO no envía correos: informa tú a la contraparte el motivo y la nueva fecha.</p>
  <form method="post" action="{% url 'correspondence:extend' project.pk communication.pk %}" class="co-form">
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=extend_form.new_due_on %}
      {% include "suno/correspondence/_field.html" with field=extend_form.notice %}
      {% include "suno/correspondence/_field.html" with field=extend_form.reason wide=True %}
    </div>
    {% csrf_token %}
    <p class="co-actions"><button class="button secondary" type="submit">Prorrogar</button></p>
  </form>
  {% endif %}
</section>
{% endif %}
```

En `list.html`:

1. Después del filtro "Entidad":

```html
    <label>Responsable <select name="responsable"><option value="">Todos</option><option value="yo" {% if filters.assignee == "yo" %}selected{% endif %}>Yo</option><option value="sin" {% if filters.assignee == "sin" %}selected{% endif %}>Sin responsable</option>{% for value, label in people %}<option value="{{ value }}" {% if value == filters.assignee %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
```

2. En el `thead`, `<th scope="col">Responsable</th>` después de `<th scope="col">Entidad</th>`.
3. El bucle pasa a `{% for row, party, state, state_label, signal, assignee in rows %}`; después de la celda de la entidad:

```html
          <td class="pj-wrap">{{ assignee|default:"—" }}</td>
```

   y la del estado:

```html
          <td><span class="co-state {% if signal %}co-signal-{{ signal.code }}{% else %}co-{{ state }}{% endif %}">{% if signal %}{{ signal.text }}{% else %}{{ state_label }}{% endif %}</span></td>
```

   (El texto del semáforo ya dice si está vencida o pendiente.) Las pruebas de C1 que buscan "Pendiente" o "Vencida" en la tabla siguen: "Vencida hace…" contiene "Vencida" y las opciones del filtro "Estado" traen las dos.

En `server/suno/core/static/suno/css/projects.css`, después de `.co-answered_late`:

```css
.co-signal-overdue { border-color: var(--suno-red); color: var(--suno-red); font-weight: 600; }
.co-signal-today { border-color: var(--suno-red); font-weight: 600; }
.co-signal-soon { border-color: var(--suno-amber); }
```

y en `server/suno/core/templates/suno/projects/base.html` y `correspondence/ms_admin_done.html` (los dos que lo cargan), `projects.css' %}?v=20261218-corresp-c3` → `projects.css' %}?v=20261219-corresp-c4a`.

- [ ] **Step 7: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_project_views.py suno/correspondence/tests/test_views.py suno/correspondence/tests/test_views_detail.py suno/correspondence/tests/test_queries.py suno/core/tests/test_templates_csrf.py`
Expected: PASS.

- [ ] **Step 8: LINT y commit**

```bash
git add server/suno/correspondence server/suno/core/templates server/suno/core/static/suno/css/projects.css
git commit -m "feat(correspondencia): responsable, semáforo y prórroga en el detalle y el registro de la obra

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Formulario, configuración de la obra y tipos

Spec §1.2, §5.1, §5.4 y §5.6; ⚑D22.

**Files:**
- Modify: `server/suno/correspondence/{forms,views,catalog,org_views}.py`, `server/suno/core/templates/suno/correspondence/{_form,settings,types,type_form}.html`
- Test: `server/suno/correspondence/tests/test_followup_project_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

Al final de `server/suno/correspondence/tests/test_followup_project_views.py` (y en los imports: `AuditEvent` y `ProjectCorrespondenceSettings` de `suno.core.models`, y `from suno.correspondence import files`):

```python
@skip_without_db
class FormTests(ProjectPagesCase):
    def default_is(self, user: Any) -> None:
        ProjectCorrespondenceSettings.objects.create(
            org=self.w.org, project=self.w.project, default_assignee=user, updated_by=self.w.admin
        )

    def values(self, **extra: Any) -> dict[str, Any]:
        w = self.w
        return {
            "type": str(w.oficio.pk), "subject": "Solicitud de información",
            "document_date": TODAY.isoformat(), "received_on": TODAY.isoformat(),
            "sender_entity": str(w.supervisor.pk), "requires_response": "on",
            "response_due_on": "2026-04-08", **extra,
        }  # fmt: skip

    def new(self, user: Any, **extra: Any) -> Any:
        token = files.sign_upload(self.w.ctx(user), self.w.project)
        self.client.force_login(user)
        return self.post(
            "nueva/",
            **self.values(accion="radicar", direction="IN", token=token, proposed_requires="1",
                          proposed_due="2026-04-08", **extra),
        )  # fmt: skip

    def test_the_default_assignee_is_proposed(self) -> None:
        w = self.w
        self.default_is(w.viewer)
        selected = f'value="{w.viewer.pk}" selected'
        self.assertContains(self.client.get(self.root + "nueva/?blanco=1"), selected)
        self.client.force_login(w.contributor)
        page = self.client.get(self.root + "nueva/?blanco=1")
        self.assertContains(page, selected)
        # El Colaborador ve el propuesto y a sí mismo, no al resto.
        self.assertContains(page, f'value="{w.contributor.pk}"')
        self.assertNotContains(page, f'value="{w.admin.pk}"')

    def test_register_with_and_without_an_assignee(self) -> None:
        w = self.w
        self.assertEqual(self.new(w.admin, assignee=str(w.contributor.pk)).status_code, 302)
        self.assertEqual(Communication.objects.get().assignee_id, w.contributor.pk)
        self.assertEqual(self.new(w.admin, assignee="").status_code, 302)
        self.assertEqual(Communication.objects.filter(assignee=None).count(), 1)
        # Fuera de su lista: el formulario vuelve con el error y no radica.
        self.assertEqual(self.new(w.contributor, assignee=str(w.viewer.pk)).status_code, 200)
        self.assertEqual(Communication.objects.count(), 2)

    def test_editing(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        path = f"{item.pk}/editar/"
        self.post(path, **self.values(assignee=str(w.contributor.pk)))
        item.refresh_from_db()
        self.assertEqual(item.assignee_id, w.contributor.pk)
        # De otra persona, al Colaborador le sale fijo y editar lo demás no lo toca.
        Communication.objects.filter(pk=item.pk).update(assignee=w.viewer)
        self.client.force_login(w.contributor)
        page = self.client.get(self.root + path)
        self.assertTrue(page.context["form"].fields["assignee"].disabled)
        self.post(path, **self.values(subject="Otro", assignee=str(w.contributor.pk)))
        item.refresh_from_db()
        self.assertEqual((item.subject, item.assignee_id), ("Otro", w.viewer.pk))

    def test_editing_does_not_clear_who_lost_access(self) -> None:
        w = self.w
        item = register(w, data(w, assignee_id=w.viewer.pk))
        revoke(w.viewer)
        self.post(f"{item.pk}/editar/", **self.values(subject="Otro", assignee=""))
        item.refresh_from_db()
        self.assertEqual((item.subject, item.assignee_id), ("Otro", w.viewer.pk))
        self.assertFalse(AuditEvent.objects.filter(action="communication.assigned").exists())


@skip_without_db
class ConfigurationTests(ProjectPagesCase):
    def test_default_assignee_of_the_project(self) -> None:
        w = self.w
        response = self.post("configuracion/", accion="responsable",
                             responsable=str(w.contributor.pk))  # fmt: skip
        self.assertRedirects(response, self.root + "configuracion/")
        found = ProjectCorrespondenceSettings.objects.get()
        self.assertEqual(found.default_assignee_id, w.contributor.pk)
        page = self.client.get(self.root + "configuracion/")
        self.assertContains(page, f'value="{w.contributor.pk}" selected')
        self.post("configuracion/", accion="responsable", responsable="no-es-nadie")
        found.refresh_from_db()
        self.assertEqual(found.default_assignee_id, w.contributor.pk)
        self.client.force_login(w.contributor)
        self.assertEqual(self.client.get(self.root + "configuracion/").status_code, 403)

    def test_statutory_types(self) -> None:
        w = self.w
        base = "/plataforma/correspondencia/tipos/"
        self.assertContains(self.client.get(base), "Ley 1755")
        self.client.post(
            base + "nuevo/",
            {"name": "Tutela", "requires_response": "on", "response_days": "10",
             "response_day_kind": "business", "statutory_petition": "on"},
        )  # fmt: skip
        found = CommunicationType.objects.get(org=w.org, name="Tutela")
        self.assertTrue(found.statutory_petition)
        self.assertContains(self.client.get(f"{base}{found.pk}/editar/"), "checked")
        self.client.post(
            f"{base}{found.pk}/editar/",
            {"name": "Tutela", "requires_response": "on", "response_days": "10",
             "response_day_kind": "business", "is_active": "on"},
        )  # fmt: skip
        found.refresh_from_db()
        self.assertFalse(found.statutory_petition)
        event = AuditEvent.objects.get(action="communication_type.updated")
        self.assertEqual(
            (event.metadata["before"]["statutory"], event.metadata["after"]["statutory"]),
            (True, False),
        )
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_project_views.py`
Expected: FAIL en `FormTests` y `ConfigurationTests`.

- [ ] **Step 3: Campo "Responsable" del formulario**

En `forms.py`, en `CommunicationForm`:

1. Después de `responds_to`: `assignee = forms.ChoiceField(label="Responsable", required=False)`.
2. En `__init__`, dos parámetros nuevos después de `contacts` (`assignees: Iterable[AppUser] = (),` y `assignee_locked: bool = False,`) y, antes de `if editing:`:

```python
        fields["assignee"].choices = _people(assignees)
        fields["assignee"].disabled = assignee_locked
```

3. En `to_data`, al final: `assignee_id=_one(values.get("assignee")),`.

En `_form.html`, en el `co-grid` de "Respuesta", después de `response_due_on`:

```html
    {% include "suno/correspondence/_field.html" with field=form.assignee %}
```

En `views.py`:

1. `from .assignees import ...` + `assignee_options`, `default_assignee_id`.
2. `_choices` recibe el proyecto y agrega el responsable:

```python
def _choices(
    ctx: RequestContext, project: Project, keep: Communication | None = None
) -> dict[str, Any]:
    """Listas del formulario: lo activo, más lo que la comunicación ya usa (al editar), y quién
    puede ser responsable (C4a)."""
    users, editable = assignee_options(
        ctx,
        project,
        current_id=keep.assignee_id if keep is not None else None,
        creating=keep is None,
    )
```

   (sigue igual) y, en el diccionario que devuelve: `"assignees": users,` y `"assignee_locked": not editable,`. Las dos llamadas pasan a `_choices(ctx, project, keep=communication)` y `_choices(ctx, project)`.
3. Antes de `_uploaded`:

```python
def _default_assignee(ctx: RequestContext, project: Project) -> str:
    """El responsable por defecto de la obra, para el valor inicial (C4a, spec 1.2)."""
    return str(default_assignee_id(ctx, project) or "")
```

   y `initial["assignee"] = _default_assignee(ctx, project)` en `_uploaded` y en `_from_mail` (en las dos, justo antes de `initial["token"] = ...`); en `new`, el `initial` del formulario en blanco agrega `"assignee": _default_assignee(ctx, project)`.
4. En `_initial`, al final del diccionario: `"assignee": str(effective_assignee_id(ctx, communication) or ""),` (con el responsable **efectivo**: si perdió el acceso, la casilla sale vacía y guardar sin tocarla no lo borra).
5. En `edit`, el formulario del POST recibe también los valores iniciales y solo asigna si el campo cambió (un campo fijo nunca cambia):

```python
        form = CommunicationForm(
            request.POST, initial=_initial(ctx, communication), editing=True, **choices
        )
        if form.is_valid():
            try:
                update_communication(
                    ctx,
                    project,
                    communication.pk,
                    form.to_data(direction=communication.direction),
                    assign="assignee" in form.changed_data,
                )
```

- [ ] **Step 4: Responsable por defecto en la configuración de la obra**

En `views.py`: `ProjectCorrespondenceSettings` no hace falta; importar `set_project_settings` de `.followup`. En `_save_settings`, dentro del `try`, antes de `if action not in ("plazo", "quitar")`:

```python
        if action == "responsable":
            assignee_form = AssigneeForm(request.POST, users=assignable_users(ctx, project))
            if not assignee_form.is_valid():
                messages.error(request, NOT_ASSIGNABLE)
                return
            set_project_settings(ctx, project, assignee_form.user_id())
            messages.success(request, "Responsable por defecto guardado.")
            return
```

En `settings_page`, al contexto:

```python
            "assignee_form": AssigneeForm(
                users=assignable_users(ctx, project),
                initial={"responsable": _default_assignee(ctx, project)},
            ),
```

En `settings.html`, entre la sección del prefijo y la de "Plazos de la obra":

```html
<section class="cl-panel" aria-labelledby="co-default">
  <h2 id="co-default">Responsable por defecto</h2>
  <form method="post" class="co-form co-inline">
    {% csrf_token %}
    <input type="hidden" name="accion" value="responsable">
    {% include "suno/correspondence/_field.html" with field=assignee_form.responsable %}
    <button class="button" type="submit">Guardar responsable</button>
  </form>
  <p class="cl-note">Se propone al radicar a mano y se asigna solo a lo que entra por correo. Cambiarlo no toca las comunicaciones ya radicadas. Si pierde el acceso a la obra, lo nuevo queda sin responsable.</p>
</section>
```

- [ ] **Step 5: Tipos sujetos a la Ley 1755**

- `catalog.py`: en `TypeData`, al final, `statutory_petition: bool = False`; en `_type_metadata`, `"statutory": kind.statutory_petition,`; en `create_type`, `statutory_petition=data.statutory_petition,` en el `.create(...)`; en `update_type`, `kind.statutory_petition = data.statutory_petition` antes de `kind.save()`.
- `forms.py`, en `TypeForm`, después de `response_day_kind`:

```python
    statutory_petition = forms.BooleanField(
        label="Sujeto a los términos de la Ley 1755", required=False
    )
```

  y en su `to_data`: `statutory_petition=bool(values.get("statutory_petition")),`.
- `org_views.py`, en `_type_form`, el `initial` al editar agrega `"statutory_petition": kind.statutory_petition,`.
- `type_form.html`, después del `</div>` de `co-grid`:

```html
    <label class="co-check">{{ form.statutory_petition }} {{ form.statutory_petition.label }}</label>
    <p class="cl-note">La prórroga de estas comunicaciones no puede pasar del doble del plazo inicial (art. 14).</p>
```

- `types.html`: en el `thead`, `<th scope="col">Ley 1755</th>` después de "Plazo"; en las filas, `<td>{% if kind.statutory_petition %}Sí{% else %}—{% endif %}</td>` después de `<td>{{ text }}</td>`.

- [ ] **Step 6: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_project_views.py suno/correspondence/tests/test_views_new.py suno/correspondence/tests/test_views_settings.py suno/correspondence/tests/test_views_detail.py suno/correspondence/tests/test_org_views.py suno/correspondence/tests/test_catalog.py suno/correspondence/tests/test_mail_views.py suno/core/tests/test_templates_csrf.py`
Expected: PASS. Si `test_catalog.py` compara la `metadata` completa de un tipo, agregar `"statutory": False`.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence server/suno/core/templates
git commit -m "feat(correspondencia): responsable en el formulario, por defecto en la obra y tipos de la Ley 1755

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: "Mis pendientes", la lista, el Excel y "Seguimiento"

Spec §3, §5.5; ⚑D11, ⚑D12, ⚑D13, ⚑D21 y ⚑D26.

**Files:**
- Create: `server/suno/correspondence/followup_views.py`, `server/suno/core/templates/suno/correspondence/{followup,followup_list,followup_settings,_followup_table}.html`
- Modify: `server/suno/correspondence/{org_urls,org_views,views,forms,export}.py`, `server/suno/core/templates/suno/correspondence/_org_nav.html`, `server/suno/core/templates/suno/_sidebar.html`
- Test: `server/suno/correspondence/tests/test_followup_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_followup_views.py`:

```python
"""Correspondencia C4a, spec 3, 5.5 y 6.9: "Mis pendientes", la lista, el Excel y la pestaña
"Seguimiento"."""

from __future__ import annotations

import io
import unittest
import zipfile
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import AuditEvent, CorrespondenceSettings, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world, grant_correspondence
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

BASE = "/plataforma/correspondencia/"
PENDING = BASE + "pendientes/"
LIST = PENDING + "todas/"
EXPORT = PENDING + "todas.xlsx"
SETTINGS = BASE + "seguimiento/"


class OrgPagesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.client.force_login(self.w.admin)


@skip_without_db
class PendingPageTests(OrgPagesCase):
    def test_empty(self) -> None:
        page = self.client.get(PENDING)
        self.assertContains(page, "No tienes pendientes de correspondencia")
        self.assertContains(page, "20/03/2026")

    def test_sections_for_the_manager(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin, subject="A" * 130)
        comm(w, TODAY, subject="libre", project=w.other_project)
        comm(w, date(2026, 3, 17), assignee=w.contributor, subject="escalada")
        comm(w, date(2026, 2, 8), subject="antigua")
        page = self.client.get(PENDING)
        for text in ("Vencidas a tu cargo (1)", "Sin responsable (1)", "Escaladas (1)",
                     "Vencida hace 1 día hábil", "Vence hoy", "Debemos responder",
                     "Interventoría XYZ", w.other_project.name, str(w.contributor),
                     "1 vencida hace 30 o más días hábiles", "?seccion=antiguas"):  # fmt: skip
            self.assertContains(page, text)
        self.assertNotContains(page, "A" * 121)
        self.assertNotContains(page, "Vencen hoy a tu cargo")
        self.assertNotContains(page, "antigua</td>")

    def test_the_menu_opens_it(self) -> None:
        page = self.client.get(PENDING)
        self.assertContains(page, f'class="active" href="{PENDING}"')
        self.assertContains(page, "Seguimiento</a>")

    def test_the_contributor_takes_one_and_comes_back(self) -> None:
        w = self.w
        item = comm(w, TODAY, subject="libre")
        self.client.force_login(w.contributor)
        self.assertContains(self.client.get(PENDING), "Tomarla")
        url = f"/plataforma/proyectos/{w.project.pk}/correspondencia/{item.pk}/responsable/"
        values = {"responsable": str(w.contributor.pk), "volver": "pendientes"}
        self.assertRedirects(self.client.post(url, values), PENDING)
        item.refresh_from_db()
        self.assertEqual(item.assignee_id, w.contributor.pk)
        page = self.client.get(PENDING)
        self.assertContains(page, "Vencen hoy a tu cargo (1)")
        self.assertNotContains(page, "Tomarla")
        # Solo se acepta ese destino (⚑D26).
        values["volver"] = "https://malo.example/"
        response = self.client.post(url, values)
        self.assertEqual(response["Location"], url.removesuffix("responsable/"))

    def test_the_viewer_has_no_actions(self) -> None:
        w = self.w
        comm(w, TODAY, subject="libre")
        comm(w, date(2026, 3, 17), assignee=w.contributor, subject="de otro")
        self.client.force_login(w.viewer)
        page = self.client.get(PENDING)
        self.assertContains(page, "No tienes pendientes")
        self.assertNotContains(page, "Seguimiento</a>")

    def test_without_the_section_is_404(self) -> None:
        self.client.force_login(make_user(self.w.org, username="sin", role=Role.VIEWER))
        for url in (PENDING, LIST, EXPORT, SETTINGS):
            self.assertEqual(self.client.get(url).status_code, 404)


@skip_without_db
class ListPageTests(OrgPagesCase):
    def test_filters_and_pages(self) -> None:
        w = self.w
        for number in range(51):
            comm(w, date(2026, 4, 8), subject=f"n{number}")
        mine = comm(w, TODAY, subject="la mía", assignee=w.admin, project=w.other_project)
        page = self.client.get(LIST)
        self.assertContains(page, "Página 1 de 2 · 52 comunicaciones")
        self.assertContains(page, "Vencida hace 30 o más días hábiles")
        page = self.client.get(LIST, {"responsable": "yo", "obra": str(w.other_project.pk)})
        self.assertEqual([row[0] for row in page.context["rows"]], [mine])
        self.assertContains(page, f"todas.xlsx?obra={w.other_project.pk}&amp;responsable=yo")

    def test_the_scope_hides_projects(self) -> None:
        w = self.w
        comm(w, TODAY, subject="oculta")
        grant_correspondence(w, w.contributor, SectionRole.CONTRIBUTOR,
                             scope=AccessScope.PROJECTS, projects=[w.other_project])  # fmt: skip
        self.client.force_login(w.contributor)
        page = self.client.get(LIST, {"obra": str(w.project.pk), "estado": "todas"})
        self.assertNotContains(page, "oculta")
        self.assertNotContains(page, w.project.name)

    def sheet(self, **query: str) -> str:
        response = self.client.get(EXPORT, query)
        self.assertEqual(response.status_code, 200)
        self.assertIn("pendientes-correspondencia-2026-03-20.xlsx", response["Content-Disposition"])
        book = zipfile.ZipFile(io.BytesIO(response.content))
        return book.read("xl/worksheets/sheet1.xml").decode()

    def test_export(self) -> None:
        w = self.w
        comm(w, date(2026, 4, 20), subject="prorrogada", assignee=w.contributor,
             original_due_on=date(2026, 4, 8), extended_at="2026-03-18T15:00Z",
             extended_by=w.admin, extension_reason="Falta un concepto técnico.")  # fmt: skip
        comm(w, TODAY, subject="=HYPERLINK(1)")
        content = self.sheet(responsable=str(w.contributor.pk))
        for text in ("prorrogada", "2026-04-08", "2026-03-18", "Falta un concepto técnico.",
                     str(w.contributor), "responsable"):  # fmt: skip
            self.assertIn(text, content)
        self.assertNotIn("HYPERLINK", content)
        event = AuditEvent.objects.get(action="communication.exported")
        self.assertEqual(event.target, f"organization:{w.org.pk}")
        self.assertEqual((event.metadata["rows"], event.metadata["view"]), (1, "pendientes"))
        self.assertIn("&apos;=HYPERLINK(1)", self.sheet().replace("'", "&apos;"))

    def test_who_exports(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        self.assertNotContains(self.client.get(LIST), "todas.xlsx")
        self.assertEqual(self.client.get(EXPORT).status_code, 403)
        self.client.force_login(w.viewer)
        self.assertContains(self.client.get(LIST), "todas.xlsx")
        self.sheet()

    def test_too_many_rows(self) -> None:
        comm(self.w, TODAY)
        with mock.patch("suno.correspondence.followup_views.MAX_EXPORT_ROWS", 0):
            response = self.client.get(EXPORT, {"sentido": "IN"})
        self.assertRedirects(response, LIST + "?sentido=IN")


@skip_without_db
class SettingsPageTests(OrgPagesCase):
    def send(self, *values: int, **extra: Any) -> Any:
        names = ("lead_business_days", "escalate_after_business_days", "stale_after_business_days")
        return self.client.post(SETTINGS, dict(zip(names, values, strict=True)), **extra)

    def test_the_manager_changes_it(self) -> None:
        self.assertContains(self.client.get(SETTINGS), 'value="30"')
        self.assertRedirects(self.send(5, 10, 60), SETTINGS)
        found = CorrespondenceSettings.objects.get()
        self.assertEqual((found.lead_business_days, found.stale_after_business_days), (5, 60))
        self.assertContains(self.send(5, 30, 30), "debe ser mayor que el escalamiento")
        self.assertEqual(self.send(99, 3, 30).status_code, 200)
        found.refresh_from_db()
        self.assertEqual(found.stale_after_business_days, 60)

    def test_only_the_manager_of_the_whole_organization(self) -> None:
        w = self.w
        grant_correspondence(w, w.contributor, SectionRole.MANAGER,
                             scope=AccessScope.PROJECTS, projects=[w.project])  # fmt: skip
        for user in (w.contributor, w.viewer):
            self.client.force_login(user)
            self.assertEqual(self.client.get(SETTINGS).status_code, 403)
            self.assertEqual(self.send(5, 10, 60).status_code, 403)
            self.assertNotContains(self.client.get(PENDING), "Seguimiento</a>")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_followup_views.py`
Expected: FAIL con 404 en todas las páginas.

- [ ] **Step 3: Excel**

En `server/suno/correspondence/export.py`: imports `from datetime import date`, `from django.utils import timezone`, `from .followup_rules import FollowupSettings, followup_signal` y `from .states import OBLIGATION_LABELS, STATE_LABELS, obligation`. Al final:

```python
FOLLOWUP_SHEET = "Pendientes"
FOLLOWUP_HEADER = [
    "radicado", "obra", "sentido", "obligacion", "tipo", "asunto", "contraparte",
    "fecha_recibo_envio", "fecha_limite", "estado", "semaforo", "responsable",
    "fecha_limite_original", "prorrogada_el", "motivo_prorroga",
]  # fmt: skip


def followup_workbook(
    rows: Sequence[Communication], today: date, settings: FollowupSettings
) -> bytes:
    """La lista de la organización (C4a, spec 3.3). `rows` viene de
    `followup_queries.followup_rows`."""
    body = []
    for row in rows:
        state = str(getattr(row, "state", ""))
        due, original = row.response_due_on, row.original_due_on
        signal = followup_signal(state, due, today, settings)
        extended = timezone.localtime(row.extended_at).date() if row.extended_at else None
        body.append(
            [
                safe_cell(value)
                for value in (
                    row.filing_number,
                    row.project.name,
                    "Entrante" if row.direction == "IN" else "Saliente",
                    OBLIGATION_LABELS[obligation(row.direction)] if row.requires_response else None,
                    row.type.name,
                    row.subject,
                    counterpart(row),
                    row.received_on.isoformat(),
                    due.isoformat() if due else None,
                    STATE_LABELS[state],
                    signal.text if signal else None,
                    str(row.assignee) if getattr(row, "fu_assignee", None) else None,
                    original.isoformat() if original else None,
                    extended.isoformat() if extended else None,
                    row.extension_reason or None,
                )
            ]
        )
    return to_xlsx(FOLLOWUP_HEADER, body, sheet_name=FOLLOWUP_SHEET)
```

- [ ] **Step 4: Formulario, vistas y URL**

En `forms.py` (imports: `from .followup_rules import ESCALATE_RANGE, LEAD_RANGE, STALE_RANGE, FollowupSettings`), al final:

```python
def _days_field(label: str, bounds: tuple[int, int]) -> forms.IntegerField:
    return forms.IntegerField(label=label, min_value=bounds[0], max_value=bounds[1])


class FollowupSettingsForm(forms.Form):
    """Seguimiento de la organización (C4a, spec 1.3)."""

    lead_business_days = _days_field("Vence pronto: días hábiles antes (1 a 15)", LEAD_RANGE)
    escalate_after_business_days = _days_field(
        "Escalar a los Gestores: días hábiles de atraso (1 a 30)", ESCALATE_RANGE
    )
    stale_after_business_days = _days_field(
        "Sacar de las secciones: días hábiles de atraso (10 a 120)", STALE_RANGE
    )

    def to_settings(self) -> FollowupSettings:
        return FollowupSettings(**self.cleaned_data)
```

`server/suno/correspondence/followup_views.py`:

```python
"""Páginas del seguimiento de la organización (correspondencia C4a, spec 3 y 5.5): "Mis
pendientes", la lista completa con su Excel y la pestaña "Seguimiento".

Las abre cualquier rol de la sección (`org_views._ctx`: si no, 404). Cada fila respeta el alcance
por proyecto (`readable_projects`, en `followup_queries`). SUNO no envía correos: esta página es
el resumen diario (decisiones 1 y 2 de la spec).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import Communication, CorrespondenceEntity, Direction
from suno.core.policies import can_export_correspondence, can_manage_correspondence_followup
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .assignees import correspondence_people
from .common import CorrespondenceRejected
from .export import MAX_EXPORT_ROWS, followup_workbook
from .followup import set_org_settings
from .followup_queries import (
    LIST_STATES,
    FollowupFilters,
    followup_rows,
    followup_summary,
    load_settings,
)
from .followup_rules import STALE, FollowupSettings, followup_signal
from .forms import FollowupSettingsForm
from .org_views import _ctx, _page
from .queries import PAGE_SIZE, counterpart
from .states import OBLIGATION_LABELS, STATE_LABELS, obligation
from .views import XLSX_TYPE


def _row(row: Communication, today: date, settings: FollowupSettings) -> tuple[Any, ...]:
    """Fila de la tabla: comunicación, contraparte, sentido de la obligación, semáforo, estado
    y responsable efectivo."""
    state = str(getattr(row, "state", ""))
    return (
        row,
        counterpart(row),
        OBLIGATION_LABELS[obligation(row.direction)] if row.requires_response else "Informativa",
        followup_signal(state, row.response_due_on, today, settings),
        STATE_LABELS[state],
        row.assignee if getattr(row, "fu_assignee", None) else None,
    )


@login_required(login_url="platform_login")
@require_GET
def followup(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    today = timezone.localdate()
    summary = followup_summary(ctx, today)
    return _page(
        request,
        ctx,
        "suno/correspondence/followup.html",
        today=today,
        summary=summary,
        sections=[
            (section, [_row(row, today, summary.settings) for row in section.rows])
            for section in summary.sections
        ],
    )


def _list_states(settings: FollowupSettings) -> dict[str, str]:
    days = settings.stale_after_business_days
    return {**LIST_STATES, STALE: f"Vencida hace {days} o más días hábiles"}


@login_required(login_url="platform_login")
@require_GET
def followup_list(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = FollowupFilters.from_query(request.GET)
    projects = list(readable_projects(ctx).order_by("name"))
    page = Paginator(followup_rows(ctx, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    return _page(
        request,
        ctx,
        "suno/correspondence/followup_list.html",
        filters=filters,
        page=page,
        rows=[_row(row, today, settings) for row in page.object_list],
        projects=projects,
        people=[(str(user.pk), str(user)) for user in correspondence_people(ctx)],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        directions=Direction.choices,
        states=_list_states(settings),
        can_export=any(can_export_correspondence(ctx, project) for project in projects),
    )


@login_required(login_url="platform_login")
@require_GET
def followup_export(request: HttpRequest) -> HttpResponse:
    """La lista en Excel, solo de las obras donde el usuario exporta (⚑D12). Queda en la
    auditoría."""
    ctx: RequestContext = _ctx(request)
    allowed = [p.pk for p in readable_projects(ctx) if can_export_correspondence(ctx, p)]
    if not allowed:
        raise PermissionDenied
    today = timezone.localdate()
    filters = FollowupFilters.from_query(request.GET)
    rows = followup_rows(ctx, filters, today).filter(project__in=allowed)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} comunicaciones: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence_org:followup_list")
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = followup_workbook(list(rows), today, load_settings(ctx))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXPORTED,
            target=f"organization:{ctx.org_id}",
            metadata={"rows": count, "filters": filters.query, "view": "pendientes"},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"pendientes-correspondencia-{today:%Y-%m-%d}", ".xlsx", fallback="pendientes"
    )
    return response


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def followup_settings(request: HttpRequest) -> HttpResponse:
    """Pestaña "Seguimiento" (⚑D21): el Gestor de toda la organización."""
    ctx = _ctx(request)
    if not can_manage_correspondence_followup(ctx, ctx.org_id):
        raise PermissionDenied
    errors: list[str] = []
    if request.method == "POST":
        form = FollowupSettingsForm(request.POST)
        if form.is_valid():
            try:
                set_org_settings(ctx, form.to_settings())
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Seguimiento guardado.")
                return redirect("correspondence_org:followup_settings")
    else:
        form = FollowupSettingsForm(initial=asdict(load_settings(ctx)))
    return _page(
        request, ctx, "suno/correspondence/followup_settings.html", form=form, errors=errors
    )
```

En `org_urls.py`: importar `followup_views` y, antes de `entidades/nueva/`:

```python
    # C4a: seguimiento.
    path("pendientes/", followup_views.followup, name="followup"),
    path("pendientes/todas/", followup_views.followup_list, name="followup_list"),
    path("pendientes/todas.xlsx", followup_views.followup_export, name="followup_export"),
    path("seguimiento/", followup_views.followup_settings, name="followup_settings"),
```

En `org_views.py`, en `_page`: `"can_manage_followup": can_manage_correspondence_followup(ctx, ctx.org_id),` (e importar la política).

En `views.py`, "Tomarla" vuelve a "Mis pendientes" (⚑D26): `_act` recibe un destino opcional y `assign_view` lo lee **antes** de validar el formulario:

```python
def _act(
    request: HttpRequest,
    project: Project,
    communication_id: UUID,
    action: Callable[[], object],
    success: str,
    *,
    to_pending: bool = False,
) -> HttpResponse:
```

con, al final de `_act`:

```python
    if to_pending:
        return redirect("correspondence_org:followup")
    return redirect("correspondence:detail", project.pk, communication_id)
```

y en `assign_view`, antes de `form = ...`: `to_pending = request.POST.get("volver") == "pendientes"`, que se pasa como `to_pending=to_pending` a `_act`.

- [ ] **Step 5: Plantillas**

`server/suno/core/templates/suno/correspondence/_followup_table.html`:

```html
<div class="pj-scroll">
  <table class="pj-table co-table">
    <caption class="sr-only">{{ caption }}</caption>
    <thead><tr><th scope="col">Radicado</th><th scope="col">Obra</th><th scope="col">Sentido</th><th scope="col">Asunto</th><th scope="col">Contraparte</th><th scope="col">Fecha límite</th><th scope="col">Estado</th>{% if show_assignee %}<th scope="col">Responsable</th>{% endif %}{% if can_take %}<th scope="col">Acción</th>{% endif %}</tr></thead>
    <tbody>
    {% for row, party, obligation, signal, state_label, assignee in rows %}
      <tr>
        <td><a href="{% url 'correspondence:detail' row.project_id row.pk %}">{{ row.filing_number }}</a></td>
        <td class="pj-wrap">{{ row.project.name }}</td>
        <td>{{ obligation }}</td>
        <td class="pj-name">{{ row.subject|truncatechars:120 }}{% if row.extended_at %} <small class="cl-note">Prorrogada</small>{% endif %}</td>
        <td class="pj-wrap">{{ party|default:"—" }}</td>
        <td>{{ row.response_due_on|date:"d/m/Y"|default:"—" }}</td>
        <td><span class="co-state{% if signal %} co-signal-{{ signal.code }}{% endif %}">{% if signal %}{{ signal.text }}{% else %}{{ state_label }}{% endif %}</span></td>
        {% if show_assignee %}<td class="pj-wrap">{{ assignee|default:"Sin responsable" }}</td>{% endif %}
        {% if can_take %}<td><form method="post" action="{% url 'correspondence:assign' row.project_id row.pk %}" class="co-inline-form">{% csrf_token %}<input type="hidden" name="responsable" value="{{ request.user.pk }}"><input type="hidden" name="volver" value="pendientes"><button class="button secondary" type="submit" aria-label="Tomarla: {{ row.filing_number }}">Tomarla</button></form></td>{% endif %}
      </tr>
    {% endfor %}
    </tbody>
  </table>
</div>
```

`server/suno/core/templates/suno/correspondence/followup.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Mis pendientes de correspondencia{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Mis pendientes</h1><p>Lo que vence o ya venció en las obras que ves, al {{ today|date:"d/m/Y" }}.</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="followup" %}</div>
</section>
{% for section, rows in sections %}
<section class="pj-panel" aria-labelledby="fu-{{ section.code }}">
  <div class="cl-head">
    <h2 id="fu-{{ section.code }}">{{ section.label }} ({{ section.total }})</h2>
    <a class="text-link" href="{% url 'correspondence_org:followup_list' %}?seccion={{ section.code }}">Ver todas<span class="sr-only">: {{ section.label }}</span></a>
  </div>
  {% include "suno/correspondence/_followup_table.html" with caption=section.label show_assignee=section.shows_assignee can_take=section.can_take %}
</section>
{% empty %}
<section class="pj-panel"><p class="pj-empty">No tienes pendientes de correspondencia. Hoy es {{ today|date:"d/m/Y" }}.</p></section>
{% endfor %}
<section class="pj-panel">
  {% if summary.stale %}<p><a href="{% url 'correspondence_org:followup_list' %}?seccion=antiguas">{{ summary.stale }} vencida{{ summary.stale|pluralize }} hace {{ summary.settings.stale_after_business_days }} o más días hábiles</a></p>{% endif %}
  <p class="co-actions"><a class="button secondary" href="{% url 'correspondence_org:followup_list' %}">Todas las pendientes de mis obras</a></p>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/followup_list.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Pendientes de correspondencia{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label"><a href="{% url 'correspondence_org:followup' %}">Mis pendientes</a></p><h1>Pendientes de todas las obras</h1>
  {% include "suno/correspondence/_org_nav.html" with org_sub="followup_list" %}</div>
</section>
<section class="pj-panel">
  <form method="get" class="pj-filters" aria-label="Filtros de las pendientes">
    <label>Obra <select name="obra"><option value="">Todas</option>{% for p in projects %}<option value="{{ p.pk }}" {% if p.pk == filters.project_id %}selected{% endif %}>{{ p.name }}</option>{% endfor %}</select></label>
    <label>Responsable <select name="responsable"><option value="">Todos</option><option value="yo" {% if filters.assignee == "yo" %}selected{% endif %}>Yo</option><option value="sin" {% if filters.assignee == "sin" %}selected{% endif %}>Sin responsable</option>{% for value, label in people %}<option value="{{ value }}" {% if value == filters.assignee %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Sentido <select name="sentido"><option value="">Todos</option>{% for value, label in directions %}<option value="{{ value }}" {% if value == filters.direction %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Estado <select name="estado"><option value="">Pendientes y vencidas</option>{% for value, label in states.items %}<option value="{{ value }}" {% if value == filters.state %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Entidad <select name="entidad"><option value="">Todas</option>{% for e in entities %}<option value="{{ e.pk }}" {% if e.pk == filters.entity_id %}selected{% endif %}>{{ e.name }}</option>{% endfor %}</select></label>
    <label>Vence desde <input type="date" name="desde" value="{{ filters.due_from|date:'Y-m-d' }}"></label>
    <label>Vence hasta <input type="date" name="hasta" value="{{ filters.due_to|date:'Y-m-d' }}"></label>
    <button class="button" type="submit">Filtrar</button>
  </form>
  {% if filters.section %}<p class="cl-note">Viendo una sección de Mis pendientes. <a href="{% url 'correspondence_org:followup_list' %}">Ver todas las pendientes</a></p>{% endif %}
  {% if can_export %}<p class="co-actions"><a class="button secondary" href="{% url 'correspondence_org:followup_export' %}{% if filters.query %}?{{ filters.query }}{% endif %}">Exportar (Excel)</a></p>{% endif %}
</section>
<section class="pj-panel">
  {% if rows %}
  {% include "suno/correspondence/_followup_table.html" with caption="Comunicaciones de todas las obras" show_assignee=True can_take=False %}
  <nav class="cst-pages" aria-label="Páginas">
    {% if page.has_previous %}<a href="?{{ filters.query }}&amp;pagina={{ page.previous_page_number }}">Anterior</a>{% endif %}
    <span>Página {{ page.number }} de {{ page.paginator.num_pages }} · {{ page.paginator.count }} comunicaci{{ page.paginator.count|pluralize:"ón,ones" }}</span>
    {% if page.has_next %}<a href="?{{ filters.query }}&amp;pagina={{ page.next_page_number }}">Siguiente</a>{% endif %}
  </nav>
  {% else %}<p class="pj-empty">No hay comunicaciones con estos filtros.</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/followup_settings.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Seguimiento de correspondencia{% endblock %}
{% block content %}
<section class="workspace-heading">
  <div><p class="editorial-label">Correspondencia</p><h1>Seguimiento</h1><p>Cuándo avisa SUNO dentro de Mis pendientes. Vale para todas las obras. SUNO no envía correos.</p>
  {% include "suno/correspondence/_org_nav.html" with org_sub="followup_settings" %}</div>
</section>
<section class="pj-panel">
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form">
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=form.lead_business_days %}
      {% include "suno/correspondence/_field.html" with field=form.escalate_after_business_days %}
      {% include "suno/correspondence/_field.html" with field=form.stale_after_business_days %}
    </div>
    {% csrf_token %}
    <p class="co-actions"><button class="button" type="submit">Guardar</button></p>
  </form>
</section>
{% endblock %}
```

En `_org_nav.html`, primera pestaña y última (antes de `</nav>`):

```html
  <a href="{% url 'correspondence_org:followup' %}" {% if org_sub == "followup" %}aria-current="page"{% endif %}>Mis pendientes</a>
```

```html
  {% if can_manage_followup %}<a href="{% url 'correspondence_org:followup_settings' %}" {% if org_sub == "followup_settings" %}aria-current="page"{% endif %}>Seguimiento</a>{% endif %}
```

En `_sidebar.html`, en la línea de Correspondencia, `{% url 'correspondence_org:directory' %}` → `{% url 'correspondence_org:followup' %}`.

- [ ] **Step 6: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_followup_views.py suno/correspondence/tests/test_followup_project_views.py suno/correspondence/tests/test_followup_navigation.py suno/correspondence/tests/test_org_views.py suno/core/tests/test_templates_csrf.py`
Expected: PASS. (Si `safe_cell` neutraliza las fórmulas de otra forma que anteponer `'`, ajustar la última línea de `test_export` a lo que hace `backoffice/export.py`; no cambiar `safe_cell`.)

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence server/suno/core/templates
git commit -m "feat(correspondencia): Mis pendientes, lista de todas las obras con Excel y pestaña Seguimiento

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14: Rendimiento

Spec §6.11: 5000 comunicaciones en 20 obras, con `ANALYZE` antes de medir (#170), y un número de consultas constante.

**Files:**
- Test: `server/suno/correspondence/tests/test_followup_performance.py`

- [ ] **Step 1: Escribir la prueba**

```python
"""Carga de "Mis pendientes" (correspondencia C4a, spec 6.11): 5000 comunicaciones abiertas en
20 obras, en menos de 1 s (2 s con `CI=true`), con las mismas consultas que con unas pocas; la
mejor de 3 tras una de calentamiento, como `cashflow/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import unittest
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.core.models import Communication, Project
from suno.core.navigation import platform_navigation
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, CorrWorld, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LIMIT_SECONDS = 2.0 if os.environ.get("CI") == "true" else 1.0
COUNTER_LIMIT_SECONDS = 0.2 if os.environ.get("CI") == "true" else 0.1
MEASUREMENTS = 3
TOTAL = 5000
PAGE = "/plataforma/correspondencia/pendientes/"


@skip_without_db
class FollowupLoadTests(TestCase):
    world: CorrWorld

    @classmethod
    def setUpTestData(cls) -> None:
        w = cls.world = corr_world("Carga del seguimiento")
        projects = [
            Project.objects.create(org=w.org, name=f"Obra {n}", created_by=w.admin)
            for n in range(20)
        ]
        people = (w.admin, w.contributor, w.viewer, None)
        # Fechas límite desde 60 días antes hasta 39 después de hoy; una de cada cinco, saliente.
        # El ciclo de personas (4) y el de sentidos (5) son primos entre sí, y el bloque de 20
        # recorre las obras: todas las secciones salen con filas.
        Communication.objects.bulk_create(
            [
                comm(
                    w,
                    TODAY + timedelta(days=(n // 20) % 100 - 60),
                    direction="OUT" if n % 5 == 0 else "IN",
                    assignee=people[n % 4],
                    project=projects[(n // 4) % 20],
                    save=False,
                )
                for n in range(TOTAL)
            ],
            batch_size=1000,
        )
        # Lo cargado en la transacción de la prueba no tiene estadísticas (issue #170).
        with connection.cursor() as cursor:
            for table in ("communication", "communication_response", "section_grant",
                          "section_project_scope", "membership", "app_user",
                          "project"):  # fmt: skip
                cursor.execute(f"ANALYZE {table}")

    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.world.admin)

    def best(self, action: object) -> float:
        action()  # type: ignore[operator]  # calienta
        timings = []
        for _ in range(MEASUREMENTS):
            started = time.perf_counter()
            action()  # type: ignore[operator]
            timings.append(time.perf_counter() - started)
        return min(timings)

    def test_page_and_counter_with_5000(self) -> None:
        with CaptureQueriesContext(connection) as many:
            page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.context["sections"]), 6)
        best = self.best(lambda: self.client.get(PAGE))
        ctx = self.world.ctx()
        counter = self.best(lambda: platform_navigation(ctx))
        print(f"\nMis pendientes, {TOTAL}: {best:.3f} s; contador del menú: {counter:.3f} s")
        self.assertLess(best, LIMIT_SECONDS)
        self.assertLess(counter, COUNTER_LIMIT_SECONDS)
        # Con unas pocas en las mismas seis secciones, las mismas consultas.
        kept = [row[0].pk for _section, rows in page.context["sections"] for row in rows[:2]]
        Communication.objects.exclude(pk__in=kept).delete()
        with CaptureQueriesContext(connection) as few:
            page = self.client.get(PAGE)
        self.assertEqual(len(page.context["sections"]), 6)
        self.assertEqual(len(many), len(few))
```

- [ ] **Step 2: Correrla**

Run: `RUN suno/correspondence/tests/test_followup_performance.py -s`
Expected: PASS y los dos tiempos impresos (anotarlos para la Task 17). Si no pasa, mirar primero el plan (`EXPLAIN (ANALYZE, BUFFERS)` de la agregada de `followup_summary`): lo caro debe ser `assignable_q` (subconsultas por fila), que solo se evalúa en "Sin responsable", "Escaladas" y "Nos deben". No subir el límite sin haberlo mirado.

- [ ] **Step 3: LINT y commit**

```bash
git add server/suno/correspondence/tests/test_followup_performance.py
git commit -m "test(correspondencia): carga de Mis pendientes y del contador con 5000 comunicaciones

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 15: Verificación completa

**Files:** ninguno (salvo correcciones).

- [ ] **Step 1: Suite completa**

Run: `RUN 2>&1 | tail -5`
Expected: todo verde, salvo las fallas conocidas de la línea base. Anotar número y duración.

- [ ] **Step 2: Estáticos**

```bash
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check . && mypy . --config-file pyproject.toml && python manage.py makemigrations --check --dry-run && bandit -q -r suno config -x '*/tests/*,*/migrations/*'"
git grep -nE "send_mail|EmailMessage\(|smtplib" -- 'server/suno/correspondence/*.py' ':!server/suno/correspondence/tests'
```

Expected: limpio; el `git grep` no encuentra nada (SUNO no envía correos, decisión 1).

- [ ] **Step 3: La migración es reversible**

```bash
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate --noinput && python manage.py migrate core 0040 --noinput && python manage.py migrate core --noinput && python manage.py showmigrations core | tail -3"
```

Expected: `Unapplying core.0041_correspondence_followup... OK`, luego `Applying core.0041_correspondence_followup... OK` y `[X] 0041_correspondence_followup`.

- [ ] **Step 4: Commit** solo si hubo correcciones (`fix(correspondencia): …`, con la línea `Co-Authored-By`).

---

### Task 16: Revisión visual a 1440 y 390 px

**Files:** ninguno (salvo correcciones de plantilla o CSS).

- [ ] **Step 1: Levantar la app con datos** (como en C1 y C2)

```bash
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); [Membership.objects.create(org=org, user=AppUser.objects.create_user(username=n, email=n + '@example.com', password='Revision-visual-2026', org=org), role=Role.ADMIN) for n in ('admin-demo', 'gestora-demo')]\" && python manage.py seed_correspondence_demo --org-name 'SUNO Demo' && python manage.py shell -c \"from django.utils import timezone; from suno.core.models import AppUser, Communication; ana, luz = (AppUser.objects.get(username=n) for n in ('admin-demo', 'gestora-demo')); rows = Communication.objects.filter(requires_response=True); now = timezone.now(); [rows.filter(subject__startswith=s).update(assignee=u, assigned_at=now) for s, u in (('Solicitud de cronograma', ana), ('Requerimiento de ensayos', luz), ('Solicitud de entrega', ana))]\""
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-c4a-web --network suno-c4a-net -p 8000:8000 -v "$(cd server && pwd -W):/app" -v suno-c4a-db-venv:/venv -w /app -e POSTGRES_HOST=suno-c4a-db -e POSTGRES_PASSWORD=test -e STORAGE_BACKEND=localfs -e STORAGE_LOCAL_ROOT=/tmp/suno-blobs -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo`. Para ver también la vista del Colaborador, darle a `agente-demo` Correspondencia (Colaborador) y Proyectos (Consulta) en "Usuarios y accesos".

- [ ] **Step 2: Revisar cada página a 1440 px y a 390 px** (a 390 px dentro de un iframe si el navegador no baja de 496 px)

- Menú lateral: el contador a 1440 px, colapsado a 1000 px (en la esquina del ícono) y dentro del menú desplegado a 390 px; no empuja ni corta "Correspondencia".
- `/plataforma/correspondencia/pendientes/`: una tabla por sección, que se desplaza dentro de su contenedor; "Ver todas" alineado con el título; el botón "Tomarla"; y la página vacía (entrar como un usuario sin pendientes).
- `/plataforma/correspondencia/pendientes/todas/`: los siete filtros se acomodan a 390 px; `?estado=todas`; paginación.
- `/plataforma/correspondencia/seguimiento/`: errores de validación visibles junto al campo y arriba.
- Subnavegación de la organización: siete pestañas a 390 px.
- Obra: el detalle de una entrante (asignar y prorrogar, con y sin tope), de una prorrogada, y como Colaborador ("Tomarla", "Soltarla"); el registro con la columna y el filtro; "Configuración"; "Nueva comunicación" y "Editar".
- `tipos/` y el formulario del tipo.

Expected: nada se sale del ancho a 390 px salvo las tablas, que se desplazan; foco visible; el texto del semáforo se entiende sin el color. Corregir en las plantillas o en `projects.css`/`web.css` (subir su `?v=`).

- [ ] **Step 3: Apagar y commit** solo si hubo correcciones (`fix(correspondencia): …`)

```bash
docker stop suno-c4a-web
```

---

### Task 17: Documentación

Regla del repo: C4 y stack, ADR, bugs vía issues, por pieza. Todos los textos en español. **No se crean ni se cierran issues en GitHub en esta tarea:** quedan los textos listos para el controlador.

**Files:**
- Create: `docs/adr/0048-seguimiento-de-correspondencia-dentro-de-suno.md`, `plans/2026-12-18-correspondencia-c4a-issues.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/componentes.md`, `docs/arquitectura/flujos.md`, `docs/arquitectura/modelo-datos-correspondencia.md`, `plans/suno-progreso.md`, `plans/2026-12-18-correspondencia-c4a-seguimiento-design.md`, `docs/bugs/historial.md`

- [ ] **Step 1: ADR-0048**

`docs/adr/0048-seguimiento-de-correspondencia-dentro-de-suno.md`:

```markdown
# ADR-0048: Seguimiento de la correspondencia dentro de SUNO, con responsable y sin correos

- **Estado:** Aceptada (amplía [ADR-0044](0044-registro-de-correspondencia.md); reemplaza su previsión de "avisos por correo" en C4)
- **Fecha:** 2026-12-18

## Contexto

C1 registra las comunicaciones y deriva su estado; C2 y C3 radican el correo solas. Nadie respondía por una comunicación en particular y lo que vence solo se veía entrando a cada obra. ADR-0044 preveía avisos por correo en C4.

## Decisión

**1. SUNO no envía correos**, ni correspondencia ni recordatorios (decisión del usuario del 2026-12-18). El aviso es una página, "Mis pendientes", y un contador en el menú lateral. No hay SMTP, remitente ni DNS que configurar.

**2. Cada comunicación tiene a lo sumo un responsable** (`Communication.assignee`), con uno por defecto por obra (`ProjectCorrespondenceSettings`) que se propone al radicar a mano y se asigna solo en la ingesta de correo (`mail_ingest.filing_data`, común a IMAP y Microsoft Graph). Es asignable quien está activo y tiene Correspondencia y Proyectos sobre la obra (`correspondence/assignees.py`). Quien pierde el acceso se lee como "sin responsable"; el campo no se borra.

**3. La matriz de permisos no cambia.** El Colaborador ya tenía `assign` (ligar respuestas): con esa capacidad toma una comunicación sin responsable o suelta la suya. Reasignar pide además `review`, y prorrogar y configurar piden `schedule`: solo el Gestor.

**4. Los umbrales en días hábiles se convierten en fechas de corte.** La regla de las secciones está en Python (`followup_rules.section_of`) y en SQL (`followup_queries.section_filters`), con una prueba que comprueba que coinciden, como el estado de C1. El contador se calcula en `platform_navigation` con una sola consulta: la configuración entra como subconsulta que elige la fecha de corte en un arreglo calculado en Python. Si falla, el menú sale sin número.

**5. Prórroga según el art. 14 de la Ley 1755 de 2015.** Los tipos marcados como sujetos a la ley no pasan del doble del plazo inicial, contado con el plazo que resuelve la obra y no con una fecha editada a mano. `response_due_on` pasa a la nueva fecha (el estado derivado no cambia) y `original_due_on` guarda la primera.

## Consecuencias

- Quien no entra a SUNO no se entera de un vencimiento. Es una consecuencia aceptada de la decisión 1.
- Cada página del servidor hace una consulta más para los usuarios con la sección.
- Las antiguas (30 días hábiles por defecto) salen de las secciones y del contador, para que el número no se vuelva ruido; quedan en un renglón con su lista.
- C4b (entregables) se suma a "Mis pendientes" y a la configuración de la obra.

## Alternativas descartadas

- **Resumen diario por correo** (Procore, Aconex, Autodesk): descartado por el usuario.
- **Una capacidad nueva para "tomar":** cambiaba la matriz y la restricción de la BD para un caso que `assign` ya cubre.
- **Tabla calendario en PostgreSQL** para contar días hábiles: una pieza más que mantener al día con los festivos de `holidays.py`.
- **Limpiar el responsable al revocar un acceso:** cambiaba el historial y ataba la gestión de accesos a este módulo.

## Referencias

- Spec `plans/2026-12-18-correspondencia-c4a-seguimiento-design.md`; plan `plans/2026-12-18-correspondencia-c4a-seguimiento-plan.md` (⚑D1–⚑D28).
- [Ley 1755 de 2015, art. 14](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=65334).
```

En `docs/adr/README.md`, última fila de la tabla:

```markdown
| [0048](0048-seguimiento-de-correspondencia-dentro-de-suno.md) | Seguimiento de la correspondencia dentro de SUNO, con responsable y sin correos | Aceptada |
```

- [ ] **Step 2: Arquitectura**

- `docs/arquitectura/componentes.md`, al final de "Módulo de correspondencia":

```markdown
**Seguimiento (C4a, [ADR-0048](../adr/0048-seguimiento-de-correspondencia-dentro-de-suno.md)).** `followup_rules.py` (puro: cortes en días hábiles, secciones, semáforo), `assignees.py` (quién puede ser responsable), `followup.py` (asignar, prorrogar y configurar), `followup_queries.py` (secciones en SQL, lista y contador) y `followup_views.py` ("Mis pendientes", lista, Excel y "Seguimiento"). `core/navigation.py` usa `followup_queries.urgent_count` para el contador del menú: es la única dependencia de `core` hacia este módulo, y por eso `followup_queries` no importa los servicios. SUNO no envía correos.
```

- `docs/arquitectura/flujos.md`, al final:

````markdown
## Seguimiento de la correspondencia (C4a)

```mermaid
flowchart LR
    R[Radicar a mano] --> A{Responsable}
    I[Ingesta IMAP o Graph] -->|por defecto de la obra| A
    A --> P[Mis pendientes]
    A --> N[Contador del menú]
    P -->|sin responsable| T[Tomarla]
    T --> A
    P -->|atraso ≥ 3 días hábiles| E[Escaladas a los Gestores]
    P -->|atraso ≥ 30 días hábiles| S[Renglón de antiguas]
    D[Detalle] -->|Gestor| X[Prorrogar: hasta el doble si aplica la Ley 1755]
    X --> P
```

Todo se calcula al abrir la página, con la fecha local de `America/Bogota`: no hay tarea periódica ni correo.
````

- `docs/arquitectura/modelo-datos-correspondencia.md`: en el título, "(piezas C1 y C2)" → "(piezas C1 a C4a)"; al final:

```markdown
## Pieza C4a: responsables y seguimiento

| Tabla | Campos nuevos |
|---|---|
| `communication` | `assignee_id`, `assigned_at`; `original_due_on`, `extended_at`, `extended_by_id`, `extension_reason`, `extension_notice_id` |
| `communication_type` | `statutory_petition` (Ley 1755) |
| `project_correspondence_settings` (nueva, una por obra) | `default_assignee_id` |
| `correspondence_settings` (nueva, una por organización) | `lead_business_days` (3), `escalate_after_business_days` (3), `stale_after_business_days` (30) |

Invariantes en la BD: una prórroga tiene fecha original, autor y un motivo de 10 caracteres o más (`communication_extension_ok`); una prorrogada requiere respuesta (`communication_original_due_needs_response`); los rangos de la configuración y que el tope de las antiguas sea mayor que el escalamiento. Invariantes del servicio: el responsable puede ver la obra al asignarlo; el tope del doble. Índice parcial `communication_open_due_idx` para lo abierto por obra y fecha límite. Migración `0041_correspondence_followup`; al revertirla se pierden responsables, prórrogas y configuración, y los dos tipos sembrados quedan como tipos normales.
```

- [ ] **Step 3: Issues**

`plans/2026-12-18-correspondencia-c4a-issues.md`:

```markdown
# Correspondencia C4a: cambios y borradores de issues

Spec: `plans/2026-12-18-correspondencia-c4a-seguimiento-design.md`. ADR: [ADR-0048](../docs/adr/0048-seguimiento-de-correspondencia-dentro-de-suno.md). Los aplica el controlador con el PR.

## Issues que ya existen

- **#160** → título "Correspondencia: los avisos son dentro de SUNO, no por correo". Comentario: "Decisión del usuario del 2026-12-18: SUNO hace seguimiento, no envía correos. Los avisos son la página «Mis pendientes» y el contador del menú (ADR-0048). Se cierra con el PR de C4a." Cerrar con el PR.
- **#163** → título "Correspondencia: sin tablero agregado de la organización". Comentario: "C4a agregó la lista de todas las obras con filtros y Excel (`/plataforma/correspondencia/pendientes/todas/`, con «Todas» para las cerradas). Falta el tablero agregado." Queda abierto.

## Issues nuevos (`known-issue`)

### 1. Correspondencia: quien no entra a SUNO no se entera de un vencimiento

**Qué pasa.** No hay aviso fuera de SUNO: ni correo, ni push, ni SMS.
**Por qué se dejó así.** Decisión del usuario (ADR-0048, decisión 1).
**Cómo se nota.** El responsable que no abre SUNO no ve "Mis pendientes" ni el contador; el Gestor ve la escalada a los 3 días hábiles de atraso.
**Qué haría falta.** Reabrir la decisión; por ejemplo, un aviso en la app móvil.

### 2. Correspondencia: un solo responsable por comunicación

**Qué pasa.** No se pueden asignar dos personas, ni un cargo o rol.
**Por qué se dejó así.** Un responsable del momento por ítem es la práctica de referencia; varios quedaron fuera del alcance.
**Cómo se nota.** En vacaciones hay que reasignar a mano, una por una.
**Qué haría falta.** Reasignación en lote o un suplente por persona.

### 3. Correspondencia: al perder el acceso, sus comunicaciones no se reasignan

**Qué pasa.** Lo asignado a quien perdió el acceso pasa a "Sin responsable"; nadie recibe un aviso y, si recupera el acceso, vuelve a ser suyo.
**Por qué se dejó así.** El campo no se borra para no cambiar el historial ni atar la gestión de accesos a este módulo (spec 1.1).
**Cómo se nota.** Crece la sección "Sin responsable", que no suma al contador.
**Qué haría falta.** Un paso en "Usuarios y accesos" que ofrezca reasignar antes de revocar.

### 4. Correspondencia: los umbrales del seguimiento son iguales para todas las obras

**Qué pasa.** La anticipación, el escalamiento y el tope de las antiguas son de la organización.
**Por qué se dejó así.** La spec los pone en la organización; nadie ha pedido otros por obra.
**Cómo se nota.** Una obra con plazos muy cortos no puede pedir más anticipación.
**Qué haría falta.** Los mismos campos, opcionales, en `ProjectCorrespondenceSettings`.

### 5. Correspondencia: volver a una versión anterior a la 0041 pierde responsables y prórrogas

**Qué pasa.** Revertir la migración 0041 borra las columnas y las dos tablas de configuración.
**Por qué se dejó así.** La versión anterior no las conoce; la fecha límite prorrogada sí se conserva.
**Cómo se nota.** Solo en una marcha atrás de la base de datos.
**Qué haría falta.** Desplegar la versión anterior **sin** revertir la migración (es compatible) o reconstruirlas desde la auditoría.
```

- [ ] **Step 4: Spec, progreso e historial**

- En la spec, al final, un anexo `## Anexo: decisiones del plan` con la tabla ⚑D1–⚑D28 resumida a "Tema | Decisión" **tal como quedó** tras implementar, resaltando las que corrigen o interpretan la spec (D2, D6, D15, D21) y si el `CHECK` del motivo quedó con `Length` o no (D16).
- En `plans/suno-progreso.md`: la línea "Última actualización" y una sección `## Correspondencia — Pieza C4a (responsables y seguimiento), servidor — <fecha>` antes de la de C3, con la rama, los enlaces a spec, plan y ADR-0048, qué quedó hecho, los números de la suite (Task 15), los tiempos de la Task 14 y las limitaciones con el enlace al archivo de issues.
- En `docs/bugs/historial.md`, sección 2: una fila con el siguiente número libre (después de la 62 de C3 y de las que haya agregado `fix/correspondencia-c2-limites`) cuando la revisión de código del PR encuentre defectos: fecha, PR, "Correspondencia / seguimiento", los defectos con su commit y las pruebas de regresión; y subir el total de grupos de revisión al pie. Si todavía no hay revisión, se deja para la ronda de correcciones y se anota en el informe.

- [ ] **Step 5: Comprobar los enlaces y commit**

```bash
grep -rn "0047" docs/adr/README.md docs/arquitectura plans/2026-12-18-correspondencia-c4a-issues.md | head
git add docs plans
git commit -m "docs(correspondencia): ADR-0048, arquitectura, issues y progreso del seguimiento

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
SUNO_TEST_DB=suno-c4a-db SUNO_TEST_NET=suno-c4a-net bash infra/scripts/test_docker.sh --down
```

---

## Autorrevisión del plan (hecha al escribirlo)

**Cobertura de la spec:**

| Spec | Tareas |
|---|---|
| 1.1 Responsable | 3 (modelo), 5 (quién), 6 (servicio), 8 (pérdida de acceso en las vistas) |
| 1.2 Responsable por defecto | 3, 5, 6, 9 (ingesta), 12 (formulario, bandeja y configuración) |
| 1.3 Configuración de la organización | 2, 3, 6, 13 |
| 1.4 Prórroga | 1 (tope), 3 (`CHECK`), 7, 11 |
| 1.5 Ley 1755 en los tipos | 3 (siembra y migración), 12 |
| 2. Servicios y permisos | 4, 5, 6, 7 |
| 3.1 y 3.2 "Mis pendientes" | 2, 8, 13 |
| 3.3 Lista, Excel y #163 | 8, 13, 17 |
| 3.4 Semáforo | 2, 11, 13 |
| 4. Contador | 8, 10, 13 (enlace) |
| 5.1 a 5.7 | 12, 11, 11, 12, 13, 12, 9 |
| 6. Pruebas | 1–14 (cada tarea), 15 y 16 |
| 7. Documentación | 17 |

**Riesgos que quedan para la ejecución:**

1. El código no se ensambló ni se corrió contra el repositorio al escribir el plan (solo la sintaxis y tres expresiones de SQL, ver "Convenciones"). Lo menos seguro: los tiempos de la Task 14 y los detalles de las plantillas en las pruebas de vistas.
2. `core.navigation` pasa a importar `correspondence.followup_queries`: un import de más en ese módulo puede crear un ciclo (aviso en la Task 10).
3. Pruebas de C1 a C3 que comparan metadatos completos de auditoría, cuentan consultas o listan los tipos sembrados: los casos conocidos están en las Tasks 3, 6, 10 y 12; los demás saldrán en la Task 15.
4. La PR #215 (`0039_mail_message_repeat`) aún no está fusionada al empezar: si su migración cambia de nombre, cambia la dependencia de la `0041` y la prueba de la Task 3.

**Consistencia de nombres:** `assignee_id` (modelo, `CommunicationData` y política), `fu_assignee` (anotación del responsable efectivo), `responsable` (campo HTML y parámetro de la URL), `assign_view`/`extend_view` (vistas) frente a `assign`/`extend` (servicios), `FollowupSettings` (dato puro) frente a `CorrespondenceSettings` (tabla).
