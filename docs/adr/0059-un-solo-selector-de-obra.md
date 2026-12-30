# ADR-0059: Un solo selector de obra, el de la barra superior, y la última obra usada abre las herramientas de obra

- **Estado:** Aceptada
- **Fecha:** 2026-12-29
- **Rama:** `feat/ultima-obra` (ajusta la decisión 2 de [ADR-0058](0058-menu-lateral-por-areas.md))

## Contexto

Con la barra en «Todos», una herramienta que solo existe por obra (Cronograma, Presupuestos, Matriz, Tareo…) abría una página intermedia, «Elige la obra», con su propia lista de obras: un segundo selector fuera de la barra superior. El usuario lo rechazó (2026-12-29). En Procore y Autodesk Construction Cloud el proyecto se elige solo en la cabecera y las herramientas abren el último proyecto usado; en Buildertrend, con «todas» las obras, la pantalla pide elegir en el mismo selector de la cabecera. Oracle Primavera Cloud también cambia el proyecto en la cabecera.

## Decisión

1. **La sesión recuerda la última obra elegida** (`suno_last_project`), aparte de la elección de la barra (`suno_project`, ADR-0056). Se escribe cada vez que la barra queda en una obra, por `?proyecto=`, por una página de obra o por el filtro de una página, y **sobrevive a «Todos»**. Al leerla pasa por la misma regla que la barra: si la obra ya no es elegible, no cuenta. Con menos de dos obras elegibles no se usa (⚑4 de ADR-0056).
2. **La entrada de una herramienta de obra con «Todos»** (`/plataforma/elegir-obra/<herramienta>/`, misma ruta) abre la herramienta en este orden: la obra elegida, la última obra usada, la única obra donde abre. Siempre que la herramienta abra ahí, con las mismas comprobaciones de su vista. Abrirla fija la barra en esa obra (ADR-0056 ⚑6), así que la barra muestra cuál es.
3. **Si no hay a dónde ir, la página pide elegir en la barra superior.** El selector de arriba se resalta y recibe el foco. La página solo nombra, como texto y sin enlaces, las obras donde la herramienta abre. Elegir en la barra vuelve a esa misma ruta y abre la herramienta en la obra elegida. No hay otro selector.
4. **Pasar a «Todos» desde una obra no rebota a esa obra.** El selector devuelve a la entrada con `?elegir=1`, que se salta la última obra y muestra el aviso (decisión 6 de ADR-0058).

## Consecuencias

- Sin rutas nuevas, sin migraciones y sin JS: se reutiliza el `autofocus` nativo y el envío del selector que ya existía. Hay CSS nuevo, solo para el resaltado.
- Tareo con «Todos» abre la última obra, como las demás herramientas de obra.
- La última obra es preferencia de la sesión, no permiso: no amplía nada (regla de ADR-0056).
