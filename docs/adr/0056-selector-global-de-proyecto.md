# ADR-0056: Selector global de proyecto, guardado en la sesión, que solo reduce lo que cada módulo ya muestra

- **Estado:** Aceptada
- **Fecha:** 2026-12-28
- **Rama:** `feat/selector-proyecto` (entrega 1 de `plans/2026-12-28-navegacion-por-proyecto-design.md`)

## Contexto

En una organización con varios proyectos, los módulos del menú (Inventario, Equipos, Materiales, Mapa, Registros, Correspondencia, Cierres) mostraban los datos de **todos** los proyectos juntos y no había forma de ver solo uno. Procore, Autodesk Construction Cloud y Buildertrend resuelven esto con un selector de proyecto siempre visible arriba, que recuerda la elección y lista solo los proyectos a los que la persona tiene acceso, más una vista «todas las obras».

La web es server-rendered y la autorización vive en `RequestContext` + `core/policies.py` + `scoped_qs` (ADR-013), con roles por proyecto (ADR-0047). Cada módulo ya tiene su propia regla de visibilidad (`visible_projects`, `visible_sites`, `visible_equipment`, `readable_projects`…).

## Decisión

1. **Un selector en la barra superior de todas las páginas de la plataforma**: «Todos los proyectos» o uno. Es un `<select>` en un formulario `GET` nativo hacia `/plataforma/elegir-proyecto/` (`proyecto`, `volver`). Con JS se envía al cambiar (`data-autosubmit`, que ya existía en `web.js`; no hay JS nuevo); sin JS, con el botón «Ver». Con un solo proyecto elegible se muestra como texto.
2. **La elección vive en la sesión** (`suno_project`), no en la base de datos. `?proyecto=<uuid>` la cambia desde cualquier página (los enlaces compartidos abren el proyecto correcto) y `?proyecto=todos` vuelve a «Todos». Que un `GET` escriba en la sesión es aceptado a propósito: la elección solo reduce lo que se ve, así que un enlace con `?proyecto=` no puede ampliar nada (a lo sumo deja elegida una obra que la persona ya podía elegir). Las páginas bajo `/plataforma/proyectos/<id>/…` la fijan a ese proyecto (lo decide `PROJECT_PATH` sobre `request.path_info`). `volver` solo acepta rutas locales bajo `/plataforma/`, sin barras invertidas, espacios ni caracteres de control; si era una página de proyecto, se abre el cronograma del elegido (o la lista con «Todos»), porque sus subrutas son de la obra anterior.
3. **Qué proyectos lista**: `policies.selectable_project_ids(ctx)`, pura y sin consultas. Con un acceso de toda la organización en una sección que trabaja por proyecto (`SELECTOR_PROJECT_SECTIONS`: Proyectos, Presupuestos, Costos, Mano de obra, Correspondencia, Equipos, Inventario y Usuarios y accesos; Cierres y Materiales van con Costos), todos; si no, la unión de los proyectos de los accesos **por proyecto** de cualquier sección. Los accesos de organización de las secciones sin proyecto (Registros de campo, Formularios, Mapas, Reportes, Operación) no cuentan: `LEGACY_GRANTS` da Registros de campo y Mapas en toda la organización al agente de campo, y si contaran vería todos los proyectos.
4. **Un solo camino**: `core/project_scope.project_choice(request, ctx)` resuelve la elección una vez por request (memorizada en la request) y la comparten el módulo que filtra (`selected_project`) y la barra que la pinta. La barra la recibe de un context processor perezoso (`core.context_processors.project_selector`): solo consulta si la plantilla la usa, y un parcial único (`suno/_project_selector.html`) la pinta en las seis plantillas con barra. El `RequestContext` de la web también se memoriza en la request (`core.context.web_request_context`), que usan las vistas de la plataforma: la barra no vuelve a resolver membresía y accesos.
5. **La elección solo reduce.** Cada módulo aplica primero su regla de acceso de siempre y después, si hay un proyecto elegido, el filtro por ese proyecto. Elegir un proyecto que la persona ve en un módulo pero no en otro deja el segundo vacío, nunca con datos ajenos. Un valor que no es UUID, de otra organización o sin acceso, y un proyecto guardado que la persona perdió, vuelven en silencio a «Todos» y se borran de la sesión: nunca un 4xx por la elección, nunca datos del proyecto ajeno.
6. **Con menos de dos proyectos elegibles no se filtra ni se guarda nada**: la barra nombra el único, pero los módulos quedan como hoy y la sesión no lleva la clave. Filtrar escondería lo que no tiene proyecto (equipos sin asignar, registros sin tarea), que en una organización de una sola obra también es de esa obra.
7. **Qué filtra cada módulo con un proyecto elegido** (con «Todos», todo queda como antes):
   - Inventario: solicitudes y sus conteos; lugares del proyecto y sin proyecto, su conteo y el mapa de acopios. La nueva solicitud propone el proyecto.
   - Equipos: la lista, los usos y los costos traen el proyecto en su propio filtro (`?project=`, que manda si viene en la URL). En la lista cuenta solo el vínculo **vigente** con el proyecto (`ended_on` nulo), igual con el filtro de la página que con el selector: un equipo que pasó de A a B es de B. Preoperacionales y novedades abiertas, tanqueos y su total del mes, tanques (del proyecto y sin proyecto) y viajes con sus totales.
   - Registros (Inicio) y Mapa: los registros de las tareas del proyecto; los sin tarea, solo con «Todos». Las capas de referencia no.
   - Correspondencia: «Mis pendientes» y la lista (su `?obra=` por defecto, y así su Excel).
   - Cierres: la matriz solo con esa obra.
   - Materiales: el catálogo es de la organización; la página enlaza a los materiales de la obra elegida, que ya viven en sus pestañas.
   - Usuarios y accesos ya usaba `?proyecto=<uuid>` para elegir su proyecto (es el mismo parámetro): abre el pedido si lo administra; con cualquier otro valor (ajeno, no administrado, «todos», ilegible) o sin él, el elegido en la barra si lo administra, o el primero. Nunca un 404 ni nada del proyecto ajeno.
8. **No se filtran** los recursos de la organización: catálogos de artículos y materiales, proveedores, activos serializados, tipos y colecciones de equipos, estaciones, contratistas y tarifas, mantenimiento, trabajadores, plantillas, usuarios, directorio y cuentas de correo. La insignia de Correspondencia del menú sigue contando lo urgente de todas las obras que la persona lee (es un aviso, no una vista); se revisa con el menú nuevo (entrega 3).

## Consecuencias

- Cambiar de proyecto descarta los filtros propios de la página: el formulario solo lleva `proyecto` y `volver`.
- Cada página con barra paga una consulta más (los proyectos elegibles) y, la primera vez que se entra a una obra, la escritura de la sesión. El contexto lo reutiliza de la vista (`web_request_context`); una vista que no lo use pagaría además las dos consultas del contexto. El context processor no consulta nada en páginas que no pintan la barra.
- Un módulo nuevo con datos por proyecto debe llamar a `selected_project(request, ctx)` **después** de su regla de acceso y añadir su prueba del contrato (`core/tests/project_selector_support.SelectorContract`): con A no aparece nada de B, `?proyecto=` ajeno y sesión sin acceso vuelven a «Todos».
- La app móvil no cambia.
