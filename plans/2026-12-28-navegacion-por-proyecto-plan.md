# Plan · Entrega 1: selector global de proyecto y filtro por proyecto

Fecha: 2026-12-28 · Especificación: `2026-12-28-navegacion-por-proyecto-design.md` (aprobada).
Alcance: **solo la entrega 1**. La configuración en dos niveles (entrega 2) y el menú lateral
nuevo (entrega 3) quedan fuera.

## Lo que hay hoy

- Las páginas de la plataforma se pintan con seis plantillas que traen la barra superior
  (`workspace-topbar`): `projects/base.html` (la usan ~100 plantillas: proyectos, materiales,
  cierres, correspondencia, mapa…), `equipment/base.html`, `inventory/base.html`,
  `access/base.html`, `platform.html` (Inicio) e `inventory/dashboard.html`. En todas,
  `project-selector` es solo un rótulo («Organización / nombre»).
- `navigation` lo arma `core.navigation.platform_navigation(ctx)`, que no recibe la request y se
  llama desde ~11 sitios (`_render` de proyectos y de equipos, inventario, mapa, inicio, accesos).
- Qué proyectos ve cada quien: `SectionAccess` por sección (`scope` organización o proyectos con
  `project_ids`, ADR-0047). Cada módulo ya recorta con su propia regla (`visible_projects`,
  `visible_sites`, `visible_equipment`, `readable_projects`…).
- `web.js` ya envía los formularios con `data-autosubmit` al cambiar: **no hace falta JS nuevo**.

## Decisiones ⚑

- **⚑1 Estado: sesión + `?proyecto=`.** Clave de sesión `suno_project`. `?proyecto=<uuid>` en
  cualquier página de la plataforma la cambia; `?proyecto=todos` (o vacío) vuelve a «Todos».
  Valor que no es UUID, de otra organización o sin acceso → «Todos» y se borra de la sesión, sin
  error. Un proyecto guardado que la persona ya no puede ver se descarta en silencio.
- **⚑2 Helper único `project_choice(request, ctx)`** en `suno/core/project_scope.py`. Devuelve un
  `ProjectChoice` inmutable con `projects` (los elegibles, por nombre), `shown` (lo que muestra
  la barra) y `selected` (el proyecto por el que **filtran** los módulos, o `None` = «Todos»).
  Se memoriza en la request: los módulos y la barra comparten una sola resolución. Atajo
  `selected_project(request, ctx) -> Project | None`.
- **⚑3 Qué proyectos lista el selector.** Todos los de la organización si la persona tiene un
  acceso de toda la organización en alguna sección **que trabaja por proyecto**
  (`SELECTOR_PROJECT_SECTIONS`: Proyectos, Presupuestos, Costos —con Cierres y Materiales—, Mano
  de obra, Correspondencia, Equipos, Inventario, Usuarios y accesos); si no, la unión de sus
  accesos por proyecto en cualquier sección. No cuentan los accesos de organización de Registros
  de campo, Formularios, Mapas, Reportes ni Operación, que `LEGACY_GRANTS` da al agente de campo
  en toda la organización (si contaran, vería todas las obras). La regla pura vive en
  `core/policies.py` (`selectable_project_ids`, sin consultas); la consulta va por `scoped_qs`. Como cada módulo sigue aplicando su propia regla de acceso, la elección solo
  **reduce** lo que ya se veía: si alguien elige un proyecto que ve en Inventario pero no en
  Equipos, Equipos queda vacío, nunca muestra lo ajeno.
- **⚑4 Con un solo proyecto elegible** la barra lo muestra como texto (queda «elegido») pero
  `selected` es `None` y no se guarda nada en la sesión: los módulos quedan **exactamente como
  hoy**. Filtrar por él escondería lo
  que no tiene proyecto (equipos sin asignar, registros sin tarea, bodegas generales ya salen),
  que en una organización de un solo proyecto también es de ese proyecto. Así no cambia nada para
  quien tiene una sola obra (regla «uso sencillo»).
- **⚑5 Inyección sin repetir código: un context processor** (`core.context_processors.
  project_selector`) que entrega `project_selector` de forma **perezosa** (`SimpleLazyObject`):
  solo consulta si la plantilla lo pinta, y reutiliza lo que el módulo ya resolvió. Las seis
  barras incluyen un único parcial `suno/_project_selector.html`. Se descarta meterlo en
  `platform_navigation`: no tiene la request y obligaría a tocar sus once llamadas.
- **⚑6 Páginas dentro de un proyecto fijan la elección.** Si la ruta resuelta está bajo
  `/plataforma/proyectos/<project_id>/…` y el proyecto es elegible, ese proyecto manda sobre
  `?proyecto=` y la sesión, y queda guardado. Lo decide el mismo helper con la expresión
  `PROJECT_PATH` sobre `request.path_info` (no con `resolver_match`).
- **⚑7 El formulario del selector va a una ruta propia**, `GET /plataforma/elegir-proyecto/`
  (`proyecto`, `volver`): guarda la elección y redirige a `volver` (solo rutas locales bajo
  `/plataforma/`; si no, a Inicio). Si `volver` es una página de proyecto, redirige al
  cronograma del proyecto elegido (o a la lista de proyectos con «Todos»), porque las subrutas
  (tareas, compras…) son de la obra anterior. Funciona sin JS (botón «Ver» en `<noscript>`).
  Se pierden los filtros propios de la página al cambiar de proyecto, a propósito.
- **⚑8 Insignia de Correspondencia del menú: sin filtrar.** Sigue contando lo urgente de todos
  los proyectos que la persona lee (es un aviso, no una vista). Se revisa en la entrega 3.
- **⚑9 Recursos de la organización no se filtran:** catálogo de artículos y de materiales,
  proveedores, activos serializados (`InventoryAsset` no tiene proyecto), tipos y colecciones de
  equipos, estaciones de combustible, contratistas y tarifas de transporte, capas de referencia,
  trabajadores, plantillas, usuarios, directorio y cuentas de correo, mantenimiento (las órdenes
  no tienen proyecto).
- **⚑10 Selección explícita de la página manda.** Donde un módulo ya tiene su propio filtro de
  proyecto (`?project=` en Equipos y Usos, `?obra=` en la lista de pendientes), el selector solo
  rellena el valor por defecto; si la URL trae el suyo, se respeta (sigue recortado por acceso).

- **⚑11 Usuarios y accesos** (hallado en la revisión visual con la demo): ya usaba
  `?proyecto=<uuid>` para su propio proyecto y respondía 404 a `?proyecto=todos`. Se queda con
  el mismo parámetro: abre el pedido si lo administra; con cualquier otro valor (ajeno, no
  administrado, «todos», ilegible) o sin él, el elegido en la barra si lo administra, o el
  primero. Nunca 404 ni nada del proyecto ajeno (las pruebas que exigían 404 exigen ahora eso).
- **⚑12 Equipos: solo vínculos vigentes** (revisión de código). El filtro de la lista por
  proyecto usa `project_links__project_id` y `project_links__ended_on__isnull=True` en el mismo
  `filter()`, para el selector y también para el `?project=` de la página: un equipo que pasó de
  A a B es de B. Antes el `?project=` contaba vínculos terminados; ninguna prueba dependía de
  eso y la columna «proyecto» de la lista ya mostraba el vigente. Un `?project=` que no es UUID
  se ignora (antes, un 500).
- **⚑13 El contexto de la web se memoriza en la request** (`core.context.web_request_context`),
  y lo usan las vistas de la plataforma y la barra: la barra suma una sola consulta (los
  proyectos elegibles), probado en una página de proyecto.

## Para la entrega 3

- Hallazgo 9 de la revisión de código de la entrega 1: en Equipos y Correspondencia, elegir
  «Todos» en el filtro propio de la página (`?project=` u `?obra=` vacío) muestra todo mientras
  la barra sigue nombrando la obra elegida (⚑10). Es intencional, pero confunde; se decide con el
  menú lateral nuevo si el filtro de la página desaparece, sigue a la barra o la cambia.
- Insignia de Correspondencia por proyecto (⚑8).

## Qué hace cada módulo con un proyecto elegido

| Módulo | Filtra | No filtra |
|---|---|---|
| Inventario (tablero) | solicitudes y sus conteos; lugares (del proyecto + sin proyecto), su conteo y el mapa de acopios | artículos, proveedores, activos |
| Equipos | lista (por defecto `?project=`, solo vínculos vigentes), usos (por defecto `?project=`), preoperacionales (`project`), tanqueos y su total del mes (`project`), tanques (del proyecto + sin proyecto), viajes y sus totales (`project`) | tipos, colecciones, estaciones, contratistas, mantenimiento, costos |
| Materiales | el catálogo es de la organización; con un proyecto, la página enlaza a los materiales de esa obra (ya filtrados) | catálogo |
| Mapa y capas | entidades de los formularios: registros de tareas del proyecto | capas de referencia, lista de formularios |
| Registros (Inicio) | recientes, conteos y puntos del mapa: registros de tareas del proyecto | asignaciones pendientes (no tienen proyecto), miembros, proyectos |
| Correspondencia | «Mis pendientes» y la lista completa (por defecto `?obra=`, y así su Excel) | directorio, tipos, por clasificar, cuentas, reglas, insignia (⚑8) |
| Cierres | la matriz muestra solo la obra elegida | — |

Con «Todos» (o un solo proyecto, ⚑4) cada módulo queda como hoy.

## Pasos (TDD)

1. `core/policies.py`: `selectable_project_ids(ctx)`. `core/project_scope.py`: `ProjectChoice`,
   `project_choice`, `selected_project`, vista `select_project`. Context processor y parcial.
   Pruebas en `core/tests/test_project_selector.py`: lista del selector por rol (ADR-0047), un
   solo proyecto como texto, `?proyecto=` válido/ajeno/no UUID/«todos», sesión que pierde el
   acceso, fijado en páginas de proyecto, ruta `elegir-proyecto` y su `volver` (abierta
   redirección rechazada), barra presente en las seis plantillas.
2. Inventario (primero) y sus pruebas.
3. Equipos, Materiales, Mapa, Registros, Correspondencia y Cierres, cada uno con su prueba: con A
   no aparece nada de B (`assertNotContains` con nombres únicos), `?proyecto=` ajeno → «Todos»
   sin datos ajenos, sesión sin acceso → «Todos»; las pruebas existentes siguen pasando.
4. Demo (`suno/demo/`): correr sus pruebas de humo; ajustar si hace falta.
5. ADR-0056 «Selector global de proyecto», fila en `docs/adr/README.md` y sección en
   `docs/arquitectura/componentes.md`.
6. Verificación: ruff, mypy, `makemigrations --check`, suite completa en paralelo y render de
   cada página con «Todos» y con un proyecto (sin 5xx).
