# ADR-0061: Resumen arriba y detalle abajo, y los avisos en el dato y en una sola franja por página

- **Estado:** Aceptada
- **Fecha:** 2026-12-30
- **Rama:** `feat/paginas-e3-resumenes` (entrega 3 de `plans/2026-12-30-paginas-de-obra-design.md`, decisiones D3 y D4 niveles 1 y 2; sigue a [ADR-0060](0060-menu-en-cinco-modulos-y-una-fila-de-pestanas.md))

## Contexto

Valor ganado mostraba unas 11 tarjetas, los 4 métodos de EAC, la curva S, su tabla, el desglose y los avisos, todo seguido, con las cifras en pesos y centavos partidas en dos líneas. Los avisos no tenían un lugar fijo: en Contratos iban arriba, dentro del panel de filtros; en Control, al final, debajo del desglose; en Flujo de caja, sueltos entre las tarjetas. Ninguna fila marcaba qué estaba afectado. ADR-0060 dejó para esta entrega tres exportaciones que seguían dentro del formulario de filtros. El usuario aprobó el diseño el 2026-12-30.

## Decisión

1. **De 3 a 5 tarjetas arriba, con un parcial común.** `core/summary.py` define `Card` (etiqueta, valor visible, valor completo en `title`, nota, semáforo y marca «⚠») y sus ayudas (`money_card`, `index_card`, `pct_text`); `suno/_summary_cards.html` las pinta con el aspecto de `.metrics-strip`. Un importe va abreviado y sin centavos (`money_short`, E1) y el valor completo va en el `title` y, para los lectores de pantalla, en un texto oculto. Cada módulo arma sus tarjetas en un `summary.py` puro con lo que su vista ya calcula; no hay consultas nuevas.

   | Página | Tarjetas |
   |---|---|
   | Valor ganado | BAC vigente · % ganado · SPI (semáforo) · CPI (semáforo) · EAC por CPI; sin permiso de costos, las tres primeras |
   | Costo real (libro) | Total real · Sin asignar · Movimientos |
   | Presupuestos | Total vigente · Total contractual (con la diferencia) · Versión vigente y fecha |
   | Contratos | Valor contratado · Ejecutado · Por ejecutar · Vencidos sin liquidar |
   | Flujo de caja | Por pagar estimado · Pagos de los próximos 3 meses · Mes pico |
   | Cronograma (Actividades) | % programado · % SUNO · % Project · Atraso en días hábiles |

   - **EAC de la tarjeta: el por CPI.** El control no marca un método recomendado: la tabla de los cuatro métodos solo marca el mínimo y el máximo. El por CPI (`CostIndicators.eac`) es el que la página mostraba cuando no hay rango; la nota de la tarjeta da el rango de los cuatro.
   - **Costo real sin «% del BAC».** El BAC es el del control (costo directo de los pares con precio y fechas); el libro no lo calcula, y sumar los presupuestos daría otra base (con AIU). El % del BAC del AC sigue en Valor ganado. «Sin asignar» es lo automático sin ítem, sumado de las líneas que el libro ya carga (`LedgerPage.unassigned`).
   - **Contratos: «Por ejecutar» en vez de «Por pagar».** SUNO no registra pagos de contratos en pesos (el aviso «validado sin pagar» es en cantidades). Las cifras son de los contratos aprobados y liquidados de la lista, con sus filtros.
   - **Presupuestos**: la fecha de la versión vigente sale de la misma consulta de `budget_summaries` (`applied_at`).
2. **El resto, plegado en «Ver detalle»** (`<details>`, sin JS). En Valor ganado, después de las tarjetas va la curva S; «Ver detalle» lleva las tarjetas de antes (BAC con el costo contractual, PV, EV, SV, AC, CV, EAC, TCPI, Administración), los cuatro métodos de EAC y la tabla de la curva. El desglose va en su propio bloque plegado, abierto cuando la URL trae `desglose` u `orden` (al cambiar de pestaña o de orden). Plegarlo por capítulo dentro de cada pestaña pedía reestructurar las filas del desglose y quedó fuera. En Flujo de caja, «Ver detalle» lleva los meses, retenciones, anticipos y la desviación frente al último cierre. No se pierde ningún dato.
3. **Una sola franja de avisos por página, justo debajo de las pestañas** (`suno/_notices.html`): plegada, con «⚠ N avisos · Ver» (singular «1 aviso»). Cada aviso es un `core/notices.Notice` (texto, nivel, enlace a su fila o detalle, detalle plegado como lista o con una plantilla fija del código). Reemplaza a `contracts/_alerts.html`, `control/_warnings.html` y `control/_cost_warnings.html`; los avisos de Control dejan de ir al final, y el de lo contratado sobre el presupuesto deja el desglose para ir a la franja. Flujo de caja pasa sus notas del cálculo a la franja. Los enlaces van con el estilo de texto de E1 (petróleo y subrayado). Sin `role`: son avisos no urgentes y la franja está plegada; los errores que bloquean (`role="alert"`) siguen donde estaban.
4. **Gravedad en tres niveles fijos**, porque el sistema no la modela: `important` (algo queda por fuera o vencido: tareas sin fechas, ítems sin precio, costos automáticos sin valor, presupuesto agotado, lo contratado sobre el presupuesto, contrato vencido), `warning` (hay que revisarlo pero el cálculo lo tiene en cuenta: sobreejecución, fuera del plan, sin línea base, sin asignar, retirados, validado sin pagar, traslapes, anticipo por amortizar) e `info` (cómo se calcula: tareas medidas por %, borradores por aprobar, presupuestos sin Administración, actas en borrador). `notices.ordered` los ordena de más grave a menos grave sin cambiar el orden dentro de un nivel; los de nivel `important` llevan la etiqueta visible «Importante» (no solo el color).
5. **La marca en el dato** (`suno/_flag.html`): «⚠» con el detalle en `title` y en un texto oculto para lectores de pantalla. Va en la fila del contrato con avisos (los textos de sus avisos), en SPI y CPI cuando están en rojo (por debajo de 0,85, `control.indices.status_of`), en las tarjetas y en las filas del desglose, en el comprometido del ítem que supera su presupuesto, en «Vencidos sin liquidar» y en el atraso del cronograma.
6. **Las tres exportaciones pasan a la fila de pestañas** como botones secundarios, con la URL hecha en el servidor con lo que la página muestra: Valor ganado (`?corte=…&periodo=…`), el cronograma completo (`?corte=…`, solo en Actividades) y la comparación del presupuesto (sin filtros, como antes). Salen de los formularios de filtros.
7. **`money` no cambia.** Quitar «,00» a los enteros en las tablas tocaba 18 pruebas y las plantillas de documentos (actas en PDF); queda como está. Las tarjetas ya van sin centavos.

## Consecuencias

- Sin rutas, migraciones ni JS nuevos. Hay CSS nuevo (tarjetas de 2 a 5, franja, marca y bloques plegables) y la versión de los estilos pasa a `?v=20261230-e3`.
- Las consultas no cambian: las tarjetas y avisos dan formato a lo que cada vista ya cargaba, siempre con `scoped_qs` y las políticas de siempre. El enlace a los borradores de costo solo se arma para quien lee costos.
- Una página nueva de módulo arma `cards` y `notices` en su `summary.py` e incluye los dos parciales bajo `{% module_tabs %}`.
- Pruebas: `core/tests/test_summary_notices.py` (tarjetas, orden de los avisos, parciales) y, por página, las tarjetas con la cifra corta y la completa en el `title`, la franja bajo las pestañas con su conteo y orden, que Control ya no pinta avisos al final, la marca de la fila del contrato y de SPI/CPI, los botones de exportar con sus parámetros y que el detalle conserva las cifras.
- Queda para la entrega 5 el nivel 3 (Por atender en la ficha y la campana).
