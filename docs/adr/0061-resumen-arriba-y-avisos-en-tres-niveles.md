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
7. **`money` no cambia.** Quitar «,00» a los enteros en las tablas tocaba 18 pruebas y las plantillas de documentos (actas en PDF); queda como está. Las tarjetas ya van sin centavos. *Enmienda E3b:* las tablas usan ahora filtros propios (ver «Reglas de cifras (E3b)»); `money` sigue igual y es el valor exacto.

## Consecuencias

- Sin rutas, migraciones ni JS nuevos. Hay CSS nuevo (tarjetas de 2 a 5, franja, marca y bloques plegables) y la versión de los estilos pasa a `?v=20261230-e3`.
- Las consultas no cambian: las tarjetas y avisos dan formato a lo que cada vista ya cargaba, siempre con `scoped_qs` y las políticas de siempre. El enlace a los borradores de costo solo se arma para quien lee costos.
- Una página nueva de módulo arma `cards` y `notices` en su `summary.py` e incluye los dos parciales bajo `{% module_tabs %}`.
- Pruebas: `core/tests/test_summary_notices.py` (tarjetas, orden de los avisos, parciales) y, por página, las tarjetas con la cifra corta y la completa en el `title`, la franja bajo las pestañas con su conteo y orden, que Control ya no pinta avisos al final, la marca de la fila del contrato y de SPI/CPI, los botones de exportar con sus parámetros y que el detalle conserva las cifras.
- Queda para la entrega 5 el nivel 3 (Por atender en la ficha y la campana).

## Reglas de cifras (E3b)

- **Fecha:** 2026-12-30 · **Rama:** `feat/paginas-e3b-cifras`. El usuario aprobó las reglas el 2026-12-30.

Solo cambia lo que se ve en pantalla. El cálculo, las exportaciones a Excel, los PDF y las actas legales conservan el valor exacto con centavos (`money`, `number` de las exportaciones), y sus pruebas no cambian.

| Dónde | Cómo se ve | Filtro | Ejemplo |
|---|---|---|---|
| Tarjetas de resumen | abreviado (E1) | `money_short` | $5.775 M |
| Tablas de totales | una sola escala por tabla, declarada arriba; un decimal en millones, sin «$» | `money_m` + `suno/_table_scale.html` | 5.775,4 |
| Tablas de detalle | pesos completos sin centavos (mitad hacia arriba) | `money_whole` / `signed_whole` | $45.320 |
| Precios unitarios y cantidades | con sus decimales | `money` / `qty` (o `floatformat` como estaban) | $1.234,50 · 151,6665 m³ |
| Porcentajes e índices | % con un decimal; SPI/CPI/TCPI con dos | `pct` / `index2` | 76,0 % · 0,80 |
| Excel, PDF y actas | exactos | sin cambio | 5.775.380.000,00 |

1. **Filtros nuevos en `core/templatetags/money_tags.py`.** Todos redondean mitad hacia arriba con `Decimal` (un `float` pasa por `str`), usan el menos tipográfico «−» y no ponen signo a lo que redondea a cero; sin dato (`None` o "") devuelven vacío y un cero real se escribe («$0», «0,0», «0,0 %»). `money_m(950000)` es «1,0» y `money_m(949999,99)` es «0,9».
2. **La escala va en el `caption`** con `{% include "suno/_table_scale.html" with caption="…" only %}`: «Cifras en millones de $», visible, pequeño, gris y a la izquierda (`caption.table-scale`); `caption` conserva, oculta, la descripción que la tabla tenía para lectores de pantalla. Un solo patrón: no se escribe «(M$)» en los encabezados. En una tabla de totales con precios unitarios (la comparación del presupuesto), el precio unitario lleva «$» y centavos, y así se distingue de las cifras en millones, que no llevan símbolo.
3. **Sin `title` con el valor exacto en cada celda en millones:** sería ruido en tablas de cientos de celdas; el valor exacto está en el detalle de cada fila y en las exportaciones.
4. **Celdas.** En toda tabla, las cifras van a la derecha y con `font-variant-numeric: tabular-nums` (regla global en `web.css` para `.num`, `.eq-num`, `.mat-num` y `.ctr-num`). Sin dato, la celda queda vacía: se quitan «—» y `default:"—"` de las celdas numéricas tocadas. Los negativos no se pintan de rojo por serlo; el rojo queda para los avisos que ya existían (`bg-up` de la comparación, `pj-late`, `ctr-diff`, el semáforo).
5. **Clasificación.**
   - *Totales (`money_m` + escala):* presupuestos (lista, historial de versiones, comparación), matriz por ubicación, Valor ganado (tabla de la curva y desglose), EAC por método (`closing/_range.html`, en Control y en el cierre), Flujo de caja (meses), cierres (lista y por capítulo), contratos (lista).
   - *Detalle (`money_whole`):* ítems de una versión del presupuesto, el libro de costos y sus totales, bandeja y rechazados, ítems del cierre, movimientos tardíos y diferencias de EV del cierre, actas de un contrato y su detalle (líneas y totales, también en el formulario del acta), saldo de las líneas del contrato, valor planeado de la tarea, materiales (compras, salidas, traslados, ajustes, cortes, inventario y kárdex), tareo y nómina (planillas, conciliación, por persona y por destino), equipos (costo por equipo, por partida y por uso) y las tablas de los avisos de Control.
   - *Exactos (sin cambio):* las vistas previas de importación (presupuesto, matriz, costos, trabajadores), donde se verifica lo que se subió; los campos de los formularios; las tarjetas «Ver detalle» de Valor ganado y Flujo de caja (no son tablas) y los textos sueltos.
6. **Redondeo en pantalla.** Cada celda se redondea por separado: en un acta, el neto en pesos puede diferir en $1 de la resta de las cifras visibles. El PDF del acta es el valor legal y conserva los centavos.

Consecuencias: sin rutas, consultas, migraciones ni JS nuevos; la versión de los estilos pasa a `?v=20261230-e3b`. Pruebas: `core/tests/test_table_figures.py` (filtros y parcial) y las de cada página que esperaban «,00» o «—».

## Detalle por preguntas (E3c)

- **Fecha:** 2026-12-31 · **Rama:** `feat/paginas-e3c-detalle`. El usuario aprobó la vista de prueba el 2026-12-31 y pidió un tono impersonal (la cifra primero, sin «vamos», «hemos» ni «Sí:/No:»).

En Valor ganado, «Ver detalle» era un solo `<details>` con nueve tarjetas en pesos y centavos que partían en dos líneas, siglas por todas partes y cifras que ya estaban arriba (BAC, rango del EAC). Pasa a bloques plegables separados (`<details class="ctl-block">`, sin JS), cada uno con un título corto y la respuesta en el `<summary>`, que se lee sin abrirlo:

| Bloque | Respuesta en el summary (ejemplo) | Dentro | Abierto |
|---|---|---|---|
| Cronograma | $1.097 M atrasado respecto a lo planeado · SPI 0,80 | Planeado al corte (PV) · Ganado al corte (EV) · Diferencia (SV); «Ejecutado $0,80 por cada $1 planeado.» | sí |
| Costo | $1.119 M por debajo del valor ganado · CPI 1,34 | Costo real (AC, con lo sin asignar) · Valor ganado (EV) · Diferencia (CV); «Ejecutado $1,34 de obra por cada $1 de costo.» | sí |
| Estimado al terminar | Entre $4.304 M y $4.668 M · por debajo del presupuesto de $5.775 M | la tabla de los 4 métodos («Costará al final (EAC)», «Sobrante (VAC)»; la escala dice el BAC) y «TCPI requerido para terminar en presupuesto: 0,55 (con margen).» | no |
| Avance por periodo | 12 periodos · valor planeado, ganado y costo real por periodo | la tabla de la curva, como estaba | no |

Al final, una línea: «Administración: CPI adm. 2,33 · indirectos $150 M de $351 M ganados · CPI total 1,39» (sin línea de Administración, solo el CPI total) y el costo directo contractual, que antes iba en la tarjeta del BAC.

1. **La redacción va en Python** (`control/detail.py`, puro, como `summary.py`): `Phrase` (texto con la parte destacada y su valor exacto), `Stat` (nombre en castellano, sigla, valor abreviado y exacto, nota, semáforo y marca «⚠») y `Block`. Casos: atrasado, adelantado o según lo planeado; costo por debajo o por encima del valor ganado; rango por debajo, por encima o que contiene el presupuesto; un solo valor si los métodos coinciden; sin estimado; TCPI menor, igual o mayor que 1 y sin valor por presupuesto agotado. Las plantillas solo pintan (`control/_detail.html`, `_stats.html`, `_phrase.html`).
2. **Cifras:** a lo más tres por fila (en pantallas angostas se apilan), abreviadas con `money_short` y el valor exacto (`money`) en el `title` y en un texto oculto; % e índices con `pct` e `index2`. La sigla va en gris en un `<abbr title>` junto al nombre. La marca «⚠» va en la diferencia cuando el SPI o el CPI están en rojo.
3. **Estados de siempre:** sin permiso de costos no hay bloque Costo, ni Estimado, ni línea de Administración; sin costos aprobados al corte, el bloque Costo dice «Sin costos aprobados al corte» con el enlace al libro y no hay Estimado.
4. **Parcial compartido:** la tabla de los 4 métodos pasa a `closing/_range_table.html`, con `eac_label`, `vac_label` y `scale_note` opcionales; el cierre la usa como antes (`_range.html`, columnas «EAC» y «VAC»). `suno/_table_scale.html` acepta `note`, que sigue a la escala.
5. **Cierres:** las seis tarjetas del detalle de un cierre pasan a la misma regla (abreviadas con el exacto en el `title`, nombre en castellano y sigla en gris). El libro de costos no tiene un muro de tarjetas y no cambia.

Consecuencias: sin rutas, consultas, migraciones ni JS nuevos; sale `control/_cost_metrics.html` y el CSS de las tarjetas viejas (`.ctl-metrics`, `.ctl-cost`, `.ctl-long`); la versión de los estilos pasa a `?v=20261231-e3c`. Pruebas: `control/tests/test_detail.py` (la redacción) y, en `control/tests/test_views.py`, los bloques con su título, cuáles van abiertos, las cifras cortas con el `title` exacto, la marca en la SV, que el BAC no se repite y el estado sin costos.
