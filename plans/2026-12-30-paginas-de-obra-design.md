# Páginas de obra: menú en cinco módulos, una fila de pestañas, resúmenes, avisos y enlaces

Sigue a la navegación por proyecto (ADR-0056 a ADR-0059, #264–#269). El usuario aprobó todo lo
que sigue el 2026-12-30, después de revisar cómo lo hacen otros programas. Eligió el color de
enlace B (petróleo, `#1b7585`) en una vista de prueba.

## Problema

1. **La barra superior se traslapa.** En anchos medios, el nombre largo de la obra en el
   selector se monta sobre el buscador. La columna del selector tiene un ancho fijo
   (`minmax(180px, 320px)`), pero el contenido es más ancho.
2. **Hay tres niveles de navegación para lo mismo.**
   - El menú lateral lista 11 herramientas de Planificación y Costos.
   - El encabezado de la obra repite las del área (`projects/_area_nav.html`).
   - Cada módulo tiene su propia fila (`*/_nav.html`), donde se mezclan vistas («Contratos»,
     «Por aprobar») con acciones («Nuevo contrato», «Importar Excel», «Exportar a Excel»,
     «Descargar plantilla»).
3. **Hay páginas muy cargadas.** Control (valor ganado) muestra unas 11 tarjetas, los 4
   métodos de EAC, la curva S, su tabla, el desglose y los avisos, todo seguido. En las
   tarjetas, las cifras en pesos con centavos se parten en dos líneas.
4. **Los avisos no tienen un lugar fijo.** En Contratos van arriba. En Control van al final,
   debajo del desglose. Ninguna fila marca qué está afectado. La campana del encabezado no
   hace nada.
5. **Los enlaces no se distinguen del texto.** Los enlaces toman el color del texto
   (`a { color: inherit }`). En las tablas van en negrita y sin subrayado, y solo se vuelven
   rojos al pasar el mouse.

## Práctica de la industria (resumen de la investigación)

- **Autodesk Construction Cloud.** Costos es un solo módulo, con tres pestañas principales
  (Budget, Cost, Change Order) y subpestañas. El menú no las repite. La portada de Costos usa
  tarjetas de resumen, y el detalle está en las pestañas.
- **Procore.**
  - Cada herramienta tiene pestañas que son vistas de la misma información (Budget, Budget
    Details, Forecasting, Snapshots).
  - Crear y exportar son botones.
  - Las vistas definen qué columnas se muestran.
  - En la portada de la obra, «Open Items» muestra lo vencido, lo que vence pronto y el total
    por herramienta, con enlace a cada lista.
  - Las fechas vencidas se marcan en rojo dentro de la fila.
- **Oracle Primavera Cloud y P6.**
  - El Gantt no es otra página: es la tabla de actividades con el diagrama al lado.
  - La curva S de avance está en el histograma de uso de las actividades, sobre la misma
    escala de tiempo.
  - El tablero de valor ganado tiene Resumen, CPI/SPI en el tiempo y detalle por la EDT.
- **Buildertrend.** El cronograma es una sola entrada, con Lista, Gantt y Calendario como
  pestañas.
- **Guías de diseño y WCAG.**
  - El aviso va lo más cerca posible del dato.
  - Una sola franja de avisos por página. Las franjas grandes, solo para avisos del sistema.
  - Un enlace no puede distinguirse solo por el color dentro de un texto (WCAG 1.4.1, G183).

## Decisiones

### D1. Menú: cinco módulos de obra

```
General         Inicio · Proyectos · Mapa y capas · Reportes
Planificación   Cronograma
Costos          Presupuesto · Control de costos · Flujo de caja · Contratos
Operación       (sin cambios)
⚙ Configuración
```

| Módulo | Pestañas (vistas) | Botones (acciones) |
|---|---|---|
| **Cronograma** | Actividades · Gantt · Curva de avance (D6) · Historial | Importar XML |
| **Presupuesto** | Presupuestos · Matriz de homologación | según la vista: Nuevo, Importar Excel, Descargar plantilla |
| **Control de costos** | Valor ganado · Costo real · Cierres | según la vista: Nuevo costo, Importar, Exportar |
| **Flujo de caja** | (una sola vista) | Exportar |
| **Contratos** | Contratos · Por aprobar | Nuevo contrato · Exportar a Excel |

- Gantt, Historial, Importar XML, Matriz de homologación, Costos y Cierres **salen del menú**.
  Quedan como pestañas o como botones de su módulo. La entrada activa del menú se calcula por
  la ruta, así que una página de la Matriz activa «Presupuesto» y una de Cierres activa
  «Control de costos».
- La entrada de un módulo se pinta si **alguna** de sus pestañas abre (misma regla que la
  vista, ADR-0058 decisión 3), y lleva a la **primera pestaña que abra**. La prueba de
  invariante del menú se actualiza para cubrir esto.
- **Cierres con «Todos»**: la entrada «Control de costos» sigue la regla de ADR-0059 (última
  obra, o aviso de elegir en la barra). La matriz de cierres de la organización sigue
  disponible desde el enlace «Todas las obras» de la página de cierres (`menu.closing_org`).
- **Las URL no cambian.** Solo cambia qué entradas pinta el menú y qué pestañas pinta cada
  página.

### D2. Una sola fila de pestañas por página

- **Se quita la fila del área del encabezado de la obra** (`project_area_nav` /
  `_area_nav.html`). El encabezado queda con la miga (Proyectos · Ficha de la obra), el nombre
  y la fecha de corte.
- Cada módulo pinta **una fila de pestañas**, con las vistas de D1.
- Dentro de una vista que tiene sus propias subvistas, se permite **una segunda fila más
  pequeña** (segmentada):
  - Matriz: Por ítem · Por ubicación · Historial.
  - Costo real: Libro · Por aprobar (N) · Mis rechazados (N).
  - Un presupuesto: Comparación · Historial.

  Es lo mismo que hace ACC con sus subpestañas. Nunca hay más de dos filas.
- **Las acciones son botones**, alineados a la derecha de la fila de pestañas:
  - Nuevo y Registrar: botón principal (rojo).
  - Importar, Exportar y Descargar plantilla: botón secundario, con ícono de descarga o de
    carga.

  Las acciones **nunca** son pestañas.
- La ficha de la obra conserva sus accesos a todas las herramientas.

### D3. Resumen arriba y detalle abajo

Regla general:
- Arriba van **3 a 5 tarjetas** con lo esencial.
- Después, el gráfico principal, si la página lo tiene.
- El resto va en bloques plegables «Ver detalle» (`<details>`, sin JS).
- **No se pierde ningún dato.** Solo cambia el orden y lo que se ve al abrir la página.

| Página | Tarjetas arriba | Abajo |
|---|---|---|
| Valor ganado | BAC · % ganado · SPI (con semáforo) · CPI (con semáforo) · EAC del método recomendado | Curva S de costo. «Ver detalle» en bloques plegables con la respuesta en el título (E3c): Cronograma, Costo, Estimado al terminar (los 4 métodos y el TCPI) y Avance por periodo, y la administración en una línea. El desglose, plegado por capítulo. |
| Costo real | Total real · % del BAC · sin asignar | El libro, como hoy. |
| Presupuestos | Total vigente · versión vigente y fecha | La lista, como hoy. |
| Contratos | Valor contratado · Ejecutado · Por pagar · Vencidos sin liquidar | La tabla, como hoy. |
| Flujo de caja | Total por pagar · próximos 3 meses | El gráfico y la tabla de meses. |
| Cronograma (Actividades) | % programado · % real · atraso (días o SPI de tiempo, según lo que ya calcula el cronograma) | La tabla de actividades. |

- **Las cifras de las tarjetas se abrevian y van sin centavos**: «$950 mil», «$5,8 M» y
  «$5.775 M» (todo lo grande en millones, con un decimal por debajo de 100 M). El valor completo va en el `title` y en las tablas.
- Para eso se crea un filtro nuevo `money_short` en `money_tags.py`, con pruebas de bordes:
  negativos, cero, `None` y los cambios de escala.
- Las tablas siguen con el valor completo. Los pesos de las tablas tampoco llevan centavos
  cuando el valor es entero, sin perder exactitud: `money` ya formatea, y solo se ajusta la
  presentación.
- **Reemplazado por E3b (2026-12-30):** las tablas de totales van en millones con un decimal y
  la escala en el `caption`; las de detalle, en pesos sin centavos. Ver ADR-0061, «Reglas de
  cifras (E3b)».

### D4. Avisos en tres niveles

1. **En el dato.** La fila o cifra afectada lleva «⚠», con el detalle en `title`. Ejemplos: la
   fila del contrato con avisos, o el SPI o CPI en rojo cuando están por debajo de su umbral.
2. **En el módulo.** Un parcial común `suno/_notices.html` va **justo debajo de las
   pestañas**. Es plegable y muestra «⚠ N avisos · Ver». Los avisos van ordenados de más
   grave a menos grave, y cada uno enlaza a su fila o detalle cuando existe. Reemplaza a
   `contracts/_alerts.html`, `control/_warnings.html` y `control/_cost_warnings.html`, que
   dejan de ir al final de Control.
3. **En la obra y en la persona (entrega 5).**
   - La **Ficha de la obra** muestra «Por atender», con un contador por módulo: contratos
     vencidos, validado sin pagar, costos por aprobar, cierres pendientes y correspondencia
     urgente. Cada contador enlaza al módulo.
   - La **campana** del encabezado muestra el mismo «Por atender» de todas las obras de la
     persona, solo con lo que esa persona puede ver.
   - Sin correos: los avisos son solo dentro de la aplicación (regla vigente de
     correspondencia).
   - **Ajuste en E5 (ADR-0063):** la campana es un enlace sin número a
     `/plataforma/por-atender/`, que agrupa por obra. Contar todo en cada página costaba 20
     consultas (lo validado sin pagar recorre los registros de campo), así que se cuenta al
     abrir esa página o la Ficha. «Cierres pendientes» cuenta solo el último mes terminado si
     sigue abierto (0 o 1 por obra), decisión del usuario del 2026-12-31.

### D5. Enlaces con un color propio (opción B, petróleo)

- Token nuevo `--suno-link: #1b7585`. Contraste 5,3:1 sobre blanco y 5,0:1 sobre
  `--suno-paper`.
- **En textos, avisos y ayudas**: color `--suno-link` y **siempre subrayado**
  (`text-underline-offset: 3px`). Al pasar el mouse, el subrayado se engruesa.
- **En las tablas**, el identificador de la fila (número o nombre) es el enlace: color
  `--suno-link`, en negrita, sin subrayado, y subrayado al pasar el mouse o con
  `:focus-visible`.
  - El enlace ocupa toda la celda. Ningún color alcanza 3:1 contra el texto `#37352f` y a la
    vez 4,5:1 contra el blanco, así que en las tablas el enlace se distingue por el color y
    por ser el identificador.
  - Se quitan las columnas redundantes «Abrir» o «Ver →» cuando el identificador ya es el
    enlace.
- **No cambian de color**: las pestañas, el menú, los botones, las migas del encabezado (van
  subrayadas, como texto con enlaces) ni las cifras.
- **El rojo sigue siendo** de las alertas y del botón principal.
- Foco del teclado: `outline: 2px solid var(--suno-link)` en todo lo que se puede hacer clic.

### D6. Curva de avance en el Cronograma

La curva S de **costo** (PV, EV, AC) se queda en Valor ganado. La curva de **avance físico**
es nueva y va como pestaña del Cronograma:

- **Programado**: el % acumulado en el tiempo según las fechas de la línea base. Cada tarea
  hoja pesa por su duración (ponderación por duración, la misma de MS Project para el % de las
  tareas resumen). Si no hay línea base, se usan las fechas actuales y la página lo indica.
- **Real**: un punto por cada importación del cronograma (su fecha de corte), con el % físico
  acumulado de las tareas hoja ponderado igual. Así la curva real se arma con el historial de
  importaciones que ya existe.
- Sin JS: un SVG renderizado en el servidor, como la curva de Control, con su tabla accesible.

### D7. Barra superior

- La columna del selector pasa a `minmax(0, auto)`. El `select` corta el nombre con elipsis
  (`max-width` según el ancho). El buscador toma el espacio restante (`minmax(200px, 1fr)`).
- En anchos medios el nombre de la organización se oculta antes de que el selector pise al
  buscador.
- Prueba visual manual en 1280, 1024 y 768 px.

## Entregas

Cada entrega es un PR, con sus pruebas, sus documentos (ADR, componentes) y un merge con el OK
del usuario.

1. **E1. Estilo global (D5, D7 y el filtro `money_short` de D3).**
   - Token y reglas de enlaces.
   - Marcar los identificadores de las tablas con la clase de enlace de tabla.
   - Quitar las columnas «Abrir» redundantes.
   - Arreglar la barra superior.
   - `money_short` con sus pruebas.

   Sin cambios de navegación.
2. **E2. Menú y pestañas (D1, D2).**
   - Cinco módulos en el menú.
   - Fila de pestañas por módulo y acciones como botones.
   - Se quita la fila del área del encabezado.
   - Pruebas de menú e invariantes actualizadas.
   - ADR-0060.
3. **E3. Resúmenes y avisos en la página (D3 y D4 niveles 1 y 2).**
   - Tarjetas, «Ver detalle» y el parcial `_notices.html`.
   - Las marcas ⚠ en las filas.
   - ADR-0061.
4. **E4. Curva de avance (D6).** Cálculo, vista, pestaña y pruebas. ADR-0062.
5. **E5. Por atender y campana (D4 nivel 3).** Contadores por módulo, sección en la Ficha y
   campana. Las consultas por módulo se acotan con la regla de cada vista. ADR-0063 (la
   campana enlaza a la página «Por atender», sin número en cada página).

## Reglas que no cambian

- Todo el acceso pasa por `scoped_qs` y las políticas de `core/policies.py`. El menú y las
  pestañas replican la cadena de comprobaciones de cada vista y nunca amplían nada.
- Sin JS nuevo, salvo reutilizar `data-autosubmit`.
- Ningún enlace de configuración fuera de ⚙ Configuración (decisión del usuario,
  2026-12-29, #269).
- Uso sencillo: lo avanzado queda en segundo plano y no hay paneles personalizables.
