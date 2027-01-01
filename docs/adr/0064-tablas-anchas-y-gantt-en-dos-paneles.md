# ADR-0064: Tablas anchas con scroll propio y Gantt en dos paneles

- **Estado:** Aceptada
- **Fecha:** 2026-12-31
- **Rama:** `feat/tablas-anchas-gantt` (vista de prueba aprobada «tablas anchas y Gantt», bloques «Propuesta»)

## Contexto

Las tablas anchas (cronograma, presupuesto, matriz, control, contratos, cierres, flujo de caja, materiales, tareo) iban en `.pj-scroll { overflow-x: auto }`. La barra horizontal quedaba al final de la tabla, muchas veces fuera de la pantalla, y el `th { position: sticky; top: 0 }` no servía: el contenedor del desplazamiento no bajaba, así que los encabezados se iban al bajar. Solo el cronograma (`.pj-schedule`) y la comparación de presupuestos (`.bg-compare`) dejaban fijas las columnas del ítem, cada una con reglas propias; en las demás, al mover a la derecha se perdía qué fila era.

El Gantt dibujaba los nombres dentro del mismo SVG (300 px, cortados a 44 caracteres): al ir hacia la fecha de corte desaparecían, la regla de fechas se iba al bajar y el diagrama abría en el inicio de la obra.

## Decisión

1. **Cada `.pj-scroll` tiene su propio desplazamiento, del alto de la pantalla**: `overflow: auto; max-height: max(320px, calc(100vh - 140px))` (en el teléfono, `max(280px, calc(100vh - 190px))`, porque la barra superior lleva la búsqueda en otra fila). Los 140 px dejan a la vista la barra superior fija (56 px) y el margen del panel. La barra horizontal queda siempre abajo en la pantalla y los `thead th` de `.pj-table` y `.cl-table` quedan fijos arriba (con `z-index` sobre el cuerpo). Una tabla corta no cambia: solo hay alto máximo. Dentro de `.pj-scroll` las tablas usan bordes por celda (`border-collapse: separate`), para que los bordes acompañen a las celdas fijas.
   - **Sin alto propio** donde un segundo desplazamiento estorba: los avisos plegados (`.notices-list`), las advertencias de Control (`.ctl-warning`) y los formularios con filas de campos (`.ctr-form`: líneas de contratos, actas, otrosíes y materiales). En el teléfono, las tablas que pasan a fichas (`.co-followup`, `.co-terms`).
   - Al imprimir no hay alto máximo, ni columnas ni encabezados fijos.
2. **Columnas que identifican la fila, fijas con dos clases reutilizables**: `pj-freeze-1` (la primera columna) y `pj-freeze-2` (código, de ancho `--pj-freeze-w`, 72 px por omisión, y descripción). `position: sticky` con fondo opaco que sigue a la fila (`--pj-row-bg`: blanco, papel en etapas y al pasar el mouse, crema en el mes en curso del flujo de caja), el encabezado por encima (`z-index` 3) y una sombra suave en el borde de la última columna fija, que avisa que hay más columnas. Solo `thead` y `tbody` (los totales del `tfoot` con `colspan` no se fijan), y una primera celda con `colspan` no arrastra a la segunda. Reemplazan las reglas propias de `.pj-schedule`, `.bg-compare` y `.ta-grid`.
   - `pj-freeze-2`: Cronograma ▸ Actividades (`--pj-freeze-w: 64px`), detalle de versión y comparación de presupuestos, ítems de la matriz, vista previa de la importación de la matriz, ítems de la tarea, líneas del contrato («#» e Ítem, `--pj-freeze-w: 48px`).
   - `pj-freeze-1`: historial de versiones del presupuesto y del cronograma (ahora dentro de `.pj-scroll`), ubicaciones de la matriz, desglose de Control, periodos del detalle de Control, lista de contratos, detalle y formulario del acta, lista, detalle e ítems de los cierres, meses del flujo de caja, kárdex, salidas y compras de materiales, conciliación y planilla semanal del tareo.
   - Sin congelar: el libro de costos y sus bandejas (la fila la identifica la descripción, en la cuarta columna; cambiar el orden de las columnas no entra aquí), las tablas de correspondencia (caben a 1440 px y en el teléfono son fichas), Equipos (tiene su propio CSS) y las tablas cortas.
3. **Descripción larga en 2 líneas** (`.pj-clamp`, `line-clamp: 2`) con el texto completo en `title`, solo donde la descripción es texto sin enlace: presupuesto (versión y comparación), matriz, vista previa de la matriz, ítems de la tarea y líneas del contrato.
4. **Gantt en dos paneles con un solo desplazamiento** (`.pj-gantt`, cuadrícula de dos columnas con `overflow: auto` y alto de pantalla):
   - A la izquierda, los nombres en HTML (`.pj-gantt-names`, `position: sticky; left: 0`) bajo el encabezado «Tarea», fijo arriba. Cada nombre en hasta 2 líneas con el nombre completo en `title`, sangrado por nivel, los resúmenes en negrita y las críticas con una raya roja a la izquierda.
   - A la derecha, el diagrama SVG y, encima, la regla de fechas en un SVG aparte, fija arriba (`.pj-gantt-head`). Filas de 44 px en los dos lados (`ROW` en `gantt.js` y `.pj-gantt-row` en CSS); la regla, 34 px.
   - Columna de nombres de 360 px (180 px si el Gantt tiene menos de 640 px de ancho). Se ensancha arrastrando la agarradera del encabezado «Tarea» (eventos de puntero) o, con el teclado, con las flechas de 20 en 20 px: la agarradera es un `role="separator"` `aria-orientation="vertical"` enfocable con `aria-valuenow`. Entre 220 px (140 px en pantallas angostas) y el 60 % del ancho de la ventana.
   - Abre con la fecha de corte centrada en el diagrama y la vuelve a centrar al cambiar la escala; el botón «Ir a la fecha de corte» (`.button.secondary`, junto a la escala) la centra de nuevo.
   - Siguen igual la escala, la línea base, la ruta crítica, las dependencias, los hitos y la línea de corte, y el `aria-label` del diagrama. Sin cronograma, la página muestra «Todavía no hay cronograma importado.» y no pinta el Gantt ni el botón.

## Consecuencias

- Solo estilo y marcado: no cambian datos, consultas ni exportaciones. Sin JS nuevo: todo el Gantt sigue en `gantt.js` (ahora con `?v=20261231-tablas`), sin librerías. La versión de los estilos pasa a `?v=20261231-tablas`.
- Una tabla ancha nueva solo necesita ir dentro de `.pj-scroll` y llevar `pj-freeze-1` o `pj-freeze-2`; si su código es más ancho, fija `--pj-freeze-w` en su clase.
- Pruebas de vista: las clases de congelar en Actividades, la versión del presupuesto y la matriz; el Gantt con los dos paneles, la agarradera, el botón y el script servido. No hay pruebas de JS: el arrastre, el teclado y el centrado en la fecha de corte se revisan en el navegador.
- **Para revisar:** si alguna tabla sigue con demasiadas columnas, el paso siguiente serían vistas fijas (por ejemplo «Fechas · Avance · Costo»), sin personalizar.
