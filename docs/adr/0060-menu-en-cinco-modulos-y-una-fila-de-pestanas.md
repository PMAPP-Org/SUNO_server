# ADR-0060: Menú en cinco módulos de obra y una sola fila de pestañas por página, con las acciones como botones

- **Estado:** Aceptada
- **Fecha:** 2026-12-30
- **Rama:** `feat/paginas-e2-menu` (entrega 2 de `plans/2026-12-30-paginas-de-obra-design.md`, decisiones D1 y D2; ajusta las decisiones 1 y 5 de [ADR-0058](0058-menu-lateral-por-areas.md))

## Contexto

Con el menú por áreas (ADR-0058) había tres niveles de navegación para lo mismo: el menú listaba 11 herramientas de Planificación y Costos, el encabezado de la obra repetía las del área (`projects/_area_nav.html`) y cada módulo tenía su propia fila (`*/_nav.html`), donde se mezclaban vistas («Contratos», «Por aprobar») con acciones («Nuevo contrato», «Importar Excel», «Exportar a Excel», «Descargar plantilla»). En Autodesk Construction Cloud, Procore y Buildertrend cada herramienta es una sola entrada con sus vistas como pestañas, y crear o exportar son botones. El usuario aprobó el diseño el 2026-12-30.

## Decisión

1. **Cinco módulos de obra en el menú.** Planificación: **Cronograma**. Costos: **Presupuesto · Control de costos · Flujo de caja · Contratos**. General y Operación no cambian. Gantt, Historial, Importar XML, Matriz de homologación, Costos y Cierres salen del menú y quedan como pestañas o botones de su módulo. En `core/menu.py` un `Module` agrupa herramientas (`Tool`), que son sus pestañas; cada `Tool` sigue siendo la única fuente de la cadena de comprobaciones de su vista (ADR-0058, decisión 3).

   | Módulo | Pestañas | Botones |
   |---|---|---|
   | Cronograma | Actividades · Gantt · Historial | Importar XML |
   | Presupuesto | Presupuestos · Matriz de homologación | Nuevo presupuesto; en un presupuesto, Importar Excel; en la Matriz, Descargar plantilla e Importar Excel |
   | Control de costos | Valor ganado · Costo real · Cierres | en Costo real: Nuevo costo, Importar Excel, Exportar a Excel |
   | Flujo de caja | (una sola vista, sin pestañas) | Exportar (en la página) |
   | Contratos | Contratos · Por aprobar | Nuevo contrato · Exportar a Excel |

2. **La entrada de un módulo se pinta si y solo si alguno de sus destinos abre**, y lleva a la **primera pestaña que abre**:
   - con una obra elegida, la primera pestaña que abre en ella (nada si no abre ninguna);
   - con «Todos», la primera pestaña en la única obra donde el módulo abre, o el elegidor del módulo (`/plataforma/elegir-obra/<módulo>/`) si abre en varias: la obra elegida, la última usada o el aviso de elegir en la barra (ADR-0059);
   - si no abre en ninguna obra, la vista de la organización de una pestaña, si abre. Es el caso de quien solo puede abrir la matriz de cierres de la organización (`closing_org`): «Control de costos» lo lleva a `/plataforma/cierres/`. Sin esto, la entrada faltaría aunque uno de sus destinos abre.

   Con «Todos», Control de costos ya no abre la matriz de cierres como antes lo hacía la entrada Cierres: sigue ADR-0059, como pide el diseño. La matriz sigue a un clic con «Todas las obras» en la página de Cierres (`menu.closing_org`).
3. **Las URL no cambian, tampoco las del elegidor.** Los segmentos de las herramientas que salieron del menú (`gantt`, `historial`, `importar-xml`, `matriz`, `control`, `costos`, `cierres`) siguen abriendo su herramienta. Los módulos usan el segmento de su primera pestaña (`cronograma`, `presupuestos`, `flujo-de-caja`, `contratos`; las otras pestañas piden lo mismo o más, así que abre lo mismo), y Control de costos uno nuevo, `control-de-costos`. Cambiar de obra en la barra desde una página sigue volviendo a la misma herramienta (ADR-0058, decisión 6).
4. **Entrada activa por la ruta resuelta, la del módulo** (`menu_key`): las páginas de Gantt, Historial, Importar XML y de una tarea activan Cronograma; la Matriz, Presupuesto; Valor ganado, Costo real (con Por aprobar y Mis rechazados), Cierres y la matriz de cierres de la organización activan Control de costos.
5. **«Por aprobar» de Contratos** es una pestaña que lleva a la bandeja de Costo real (`costs:inbox`), como antes. Se pinta con la regla de esa vista (Costos y `can_approve_costs`, la misma que daba `can_decide_contract`). En la bandeja, la página es de Costo real: el menú marca Control de costos y su segunda fila marca «Por aprobar». No es una entrada del menú ni un acceso de la ficha.
6. **Sin fila de área en el encabezado de la obra.** `project_area_nav` y `projects/_area_nav.html` se eliminan. El encabezado queda con la miga (Proyectos · Ficha de la obra), el nombre y la fecha de corte.
7. **Una sola fila de pestañas por página**, pintada por `{% module_tabs %}…{% endmodule_tabs %}` (`core/templatetags/menu_tags.py`, parcial `suno/_module_tabs.html`) con los datos de `core/menu.py`. Solo pinta las pestañas que abren para la persona. Un módulo de una sola vista (Flujo de caja) no pinta pestañas. Los demás pintan las que abren, aunque sea una, porque esa pestaña lleva a la portada del módulo desde sus páginas de detalle. Una subvista puede tener una **segunda fila, más pequeña** (`.pj-segments`): Matriz (Por ítem · Por ubicación · Historial), Costo real (Libro · Por aprobar (N) · Mis rechazados (N)) y un presupuesto (Comparación · Historial). El enlace «Presupuestos» de un presupuesto es una miga, no una pestaña. Nunca hay más de dos filas.
8. **Las acciones son botones**, a la derecha de la fila de pestañas, y nunca pestañas. Crear es el botón principal (`.button`, rojo). Importar, Exportar y Descargar plantilla son el secundario (`.button.secondary`, que ya usaban 45 botones y no tenía estilo). No llevan ícono, porque `icons.svg` no tiene íconos de carga ni de descarga. Cada botón conserva la comprobación de permisos de la plantilla de siempre.
9. **La ficha de la obra conserva los accesos a todas las herramientas** que abren, por área (`project_areas`).

## Consecuencias

- Sin rutas nuevas (salvo el segmento `control-de-costos` del elegidor), sin migraciones y sin JS. Hay CSS nuevo para la fila del módulo, la segunda fila y el botón secundario, y la versión de los estilos pasa a `?v=20261230-e2`.
- El menú sigue sin consultas propias, porque las comprobaciones de los módulos son las de sus pestañas, puras sobre el contexto. Cuesta lo mismo con dos obras que con veinte.
- La prueba de invariante (`core/tests/test_menu_by_areas.py`) recorre las entradas del menú (`MENU`): herramientas y módulos. Exige, para nueve perfiles × tres elecciones, que la entrada se pinte si y solo si su destino abre. Si no se pinta, no abre ninguna pestaña del módulo en ninguna obra, ni su elegidor, ni la vista de la organización de una pestaña. Con una obra elegida, la entrada de un módulo lleva a la primera pestaña que abre. `core/tests/test_module_tabs.py` cubre las pestañas por permiso, los botones y los segmentos viejos del elegidor.
- Una vista nueva de un módulo entra como `Tool` en `TOOLS` y en las pestañas de su `Module`. La invariante y la fila de pestañas la cubren solas.
- Algunos enlaces de exportar siguen dentro del formulario de filtros de su página, porque usan la fecha de corte o los filtros: el Excel del cronograma completo, el de Valor ganado y el de la comparación de un presupuesto. Pasarlos a la fila queda para la entrega 3, que reordena esas páginas.
