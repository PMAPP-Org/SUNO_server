# ADR-0058: Menú lateral por áreas, con las herramientas de obra como entradas de primer nivel que replican la regla de su vista

- **Estado:** Aceptada
- **Fecha:** 2026-12-29
- **Rama:** `feat/menu-por-areas` (entrega 3 de `plans/2026-12-28-navegacion-por-proyecto-design.md`; spec en `plans/2026-12-29-menu-por-areas-design.md`, plan en `plans/2026-12-29-menu-por-areas-plan.md`)

## Contexto

Las herramientas de una obra vivían como ~14 pestañas en el encabezado del proyecto (Cronograma, Gantt, Historial, Presupuestos, Matriz, Control, Cierres, Flujo de caja, Costos, Contratos, Materiales, Tareo, Correspondencia, Importar XML): para llegar a una había que entrar a Proyectos, abrir la obra y buscar la pestaña. Procore, Autodesk Construction Cloud (Build), Oracle Primavera Cloud/Aconex y Buildertrend eligen el proyecto arriba y ponen las herramientas en el menú, agrupadas por área. Con el selector global (ADR-0056) y la configuración en dos niveles (ADR-0057) ya en `master`, faltaba el menú.

## Decisión

1. **Menú por áreas**: General (Inicio, Proyectos, Mapa y capas), Planificación (Cronograma, Gantt, Historial, Importar XML), Costos (Presupuestos, Matriz de homologación, Control, Costos, Flujo de caja, Cierres, Contratos), Operación (Registros, Correspondencia, Tareo, Equipos, Inventario, Materiales) y «⚙ Configuración». Un área sin entradas no se pinta. Usuarios y accesos sale del menú: es una pestaña de Configuración (ADR-0057) y sus páginas llevan esa cabecera.
2. **Destino según la barra.** Con una obra elegida, la entrada abre la herramienta de esa obra (la URL de siempre) y solo se pinta si abre ahí, también en las que tienen vista de organización. Con «Todos», la vista de la organización si existe y abre (Cierres, Correspondencia ▸ Mis pendientes, Materiales ▸ catálogo); si no, un **elegidor de obra** (`/plataforma/elegir-obra/<herramienta>/`) con las obras donde la herramienta abre, o directo a la obra si hay una sola. Las herramientas de organización (Inicio, Proyectos, Mapa, Registros, Equipos, Inventario) abren su página, que ya filtra por la barra.
3. **El menú no amplía nada.** `core/menu.py` repite, para cada herramienta, la cadena de comprobaciones de su vista con las funciones de `core/policies.py` y la visibilidad de proyectos (ADR-0047). Una prueba de invariante exige para ocho perfiles × tres elecciones que la entrada se pinte si y solo si su destino abre, y que si no se pinta ninguno de sus destinos posibles abra. El elegidor solo nombra obras de la barra donde la herramienta abre.
4. **Sin consultas por entrada ni por obra.** Las comprobaciones son puras sobre el contexto, y las obras salen de la elección de la barra (ya memorizada), que contiene a todas las visibles. El menú se calcula en un context processor perezoso y reutiliza el contexto, la elección y `platform_navigation` (memorizada en el contexto). Su único coste propio es la insignia de Correspondencia, que ahora cuenta solo la obra elegida.
5. **Encabezado del proyecto**: solo las herramientas del área de la página (p. ej. en Costos: Presupuestos · Matriz · Control · Costos · Flujo de caja · Cierres · Contratos), con la misma regla. Una **ficha** nueva (`…/proyectos/<id>/ficha/`) reúne datos, avance y accesos a todas las herramientas que abren; la lista de Proyectos enlaza a ella.
6. **La barra y los filtros no se contradicen.** El filtro de proyecto propio de Equipos (`?project=`) y de la lista de pendientes (`?obra=`) mueve la barra (vacío = «Todos»); un valor ilegible, ajeno o que no se puede elegir en la barra se ignora y la página usa la obra de la barra. El desplegable de Equipos ofrece las obras de la barra que Equipos ve, y la exportación de pendientes no mueve la barra. Cambiar de obra en la barra desde una herramienta de obra vuelve a la misma herramienta en la obra nueva si abre ahí (si no, a su ficha); con «Todos», a su vista de organización, a su elegidor si abre en alguna obra, o a la lista de Proyectos.
8. **Tras la revisión de código**: Tareo con «Todos» va al elegidor, como las demás herramientas que solo existen por obra (Trabajadores sigue en la subnavegación de Mano de obra); y como con una obra elegida el menú abre los cierres de esa obra, su página enlaza «Todas las obras» a la matriz de la organización con la misma regla que la entrada de organización (`menu.closing_org`).
7. **Entrada activa por la ruta resuelta** (espacio de nombres y nombre); `sidebar_active` explícito sigue mandando.

## Consecuencias

- Las URL de siempre no cambian; las rutas nuevas son la ficha y el elegidor. Sin migraciones, sin JS y sin CSS nuevos.
- Una herramienta nueva de obra entra en `TOOLS` con su área, sus rutas y la misma cadena de comprobaciones de su vista; la prueba de invariante la cubre sola.
- Con una obra elegida, Correspondencia abre el registro de la obra; «Mis pendientes» queda en su subnavegación y con «Todos». Cierres hace lo mismo con «Todas las obras».
- Trabajadores no tiene entrada propia en el menú: se llega por Tareo (subnavegación de Mano de obra).
- Las vistas de portafolio nuevas para herramientas que solo existen por obra (p. ej. presupuestos de todas las obras) quedan fuera: el elegidor las sustituye.
