# Costos, pieza 7b: flujo de caja proyectado por obra

Fecha: 2026-12-05. Repo: `SUNO_server` (una PR). La app no cambia.

Antecedentes:

- pieza 5: control con valor ganado (PV, EV, SPI) y el cronograma con fechas por tarea;
- pieza 6a–6d: libro de costos con movimientos aprobados (`incurred_on`, `kind`), actas de
  subcontratos y destajos con anticipo, amortización, retención y neto, compras, cortes y tareo;
- pieza 7a (v0.22.0): cierre mensual por obra con foto versionada e inmutable y EAC por método.

## Contexto

SUNO sabe lo causado, pero no cuándo se paga ni cuánto falta por pagar. El usuario quiere ver la caja
que va a necesitar la obra con **pocos indicadores válidos** y **sin configuración ni conceptos
nuevos que aprender**. SUNO no registra pagos: el flujo es de pagos **esperados**, derivados de lo
causado y de lo que falta por ejecutar.

## Decisiones tomadas

Aprobadas por el usuario el 2026-12-05.

| # | Tema | Decisión |
|---|---|---|
| 1 | Alcance | Solo egresos, por obra. Sin ingresos ni cobros al cliente. |
| 2 | Pago real | No se registra ni se importa. El flujo es de pagos esperados. |
| 3 | Condiciones de pago | Un solo número por organización, "Días de pago" (30 por defecto). Nómina y tareo se pagan el mismo día. Sin tablas por tipo, tercero ni contrato. |
| 4 | Contratos | Se modelan solos con lo que ya existe: anticipo al aprobar el contrato, neto de cada acta y retención por devolver. |
| 5 | Costo futuro | ETC = EAC − AC, repartido con la forma del cronograma restante, más los días de pago. |
| 6 | Comparación | Contra la proyección guardada en la foto del último cierre (7a). |
| 7 | Salida | Cinco indicadores, una gráfica y una tabla mensual, en una pestaña de la obra. Excel. Sin vista de la organización. |
| 8 | Materiales de bodega | Se pagan **al comprar**: la compra a bodega aprobada genera el pago; los cortes de consumo y los ajustes de inventario no. Decisión del usuario del 2026-12-06 (cambia ⚑D12 del plan). |

## 1. Modelo de datos

Un solo cambio de esquema, en la migración siguiente libre de `core`:

| Modelo | Campo | Tipo | Nota |
|---|---|---|---|
| `Organization` | `payment_days` | `PositiveSmallIntegerField`, default 30 | `CHECK (payment_days <= 180)`. "Días de pago". |

No hay tablas nuevas. El flujo se calcula al momento (como el Control) y la foto del cierre lo
guarda dentro de su JSON (sección 2.6).

## 2. Cálculo

Módulo nuevo `suno/cashflow/`, puro y sin estado: recibe la obra, el día de hoy y "Días de pago", y
devuelve una serie mensual y los indicadores. `D` = "Días de pago".

### 2.1 Pagos de lo causado

Cada movimiento **aprobado** del libro (`CostEntry`, incluidas las reversas con su signo) genera un
pago esperado:

- `kind` en `payroll` o `labor`: en `incurred_on`;
- movimiento de un acta (`certificate` no nulo): el **neto + descuentos** del acta (= bruto −
  amortización − retención de garantía, más la devolución en una liquidación) en `incurred_on + D`.
  Las retenciones de impuestos (descuentos) se tratan como pagadas con el neto: salen de la obra
  aunque las reciba la DIAN y no el contratista (decisión del usuario del 2026-12-09; antes, solo
  el neto). El acta se cuenta una sola vez aunque tenga varios movimientos; su reversa (anulación
  del acta) resta el mismo valor en la fecha de la reversa `+ D`;
- movimiento de un corte de consumos (`consumption_cut` no nulo) o de un ajuste de inventario
  (`inventory_adjustment` no nulo), y sus reversas: **ningún pago**. El material sale de la bodega,
  que ya se pagó al comprarlo;
- todo lo demás: `incurred_on + D`. Las compras directas (`material_purchase` no nulo) publican sus
  movimientos en el libro y entran aquí, una sola vez.

**Compras a bodega** (decisión del usuario del 2026-12-06): cada compra de materiales a bodega
(`MaterialPurchase` de la obra con `kind = warehouse`) aprobada genera el pago de su `total` en
`purchased_on + D`. Una compra anulada después de aprobada resta el mismo total en su fecha de
anulación (`voided_at`, en hora local) `+ D`, como la reversa de un movimiento. Las compras en
borrador o rechazadas no cuentan. Con corte en el pasado, la compra cuenta si `purchased_on` ≤ corte
y la anulación si su fecha ≤ corte.

Los costos automáticos que el Control suma al AC (uso de equipos propios y transporte) se cuentan como
pagados en la fecha del uso o del viaje, sin días. Así el total pagado al terminar la obra cuadra con
el EAC menos los consumos de bodega más las compras a bodega; la diferencia es el inventario que
queda en bodega (limitación conocida: un equipo propio no es una salida de caja).

### 2.2 Contratos

Contratos aprobados o liquidados, y los anulados que se aprobaron (revisión de código, M1):
un contrato anulado no borra su anticipo hacia atrás: el anticipo cuenta en su fecha de
aprobación y se resta, sin días, en la fecha local de la anulación (`closed_at`) si es ≤ corte;
desde ahí no tiene nada pendiente. Anulado después del corte, cuenta como aprobado.


- **Anticipo**: `advance_amount` en la fecha de aprobación del contrato (`approved_at`), sin días.
- **Anticipo por amortizar** = Σ anticipos − Σ `amortization` de las actas aprobadas.
- **Retención por devolver** = Σ `retention` − Σ `retention_returned` de las actas aprobadas. Se
  proyecta su pago en `ends_on + D` del contrato (si `ends_on` ya pasó, en `hoy + D`). Cuando se
  aprueba la liquidación, su neto ya incluye la devolución y deja de estar pendiente.

### 2.3 Costo futuro

- EAC: el **EAC por CPI** de la 7a (`AC + (BAC − EV) / CPI`); si no hay CPI, el de presupuesto
  restante (`AC + BAC − EV`). Corte: hoy.
- ETC = max(0, EAC − AC).
- Pagos futuros = ETC − anticipo por amortizar (no se vuelve a pagar lo que ya se anticipó), con piso 0.
- Se reparten por mes desde el mes en curso hasta el fin del cronograma con la forma del **valor
  planeado restante** de las tareas según sus fechas **actuales** (`start`/`finish`, no la línea
  base), porque el trabajo pendiente sigue el cronograma vigente.
- **Pago repartido en el mes** (decisión del usuario del 2026-12-09; reemplaza "el valor de un mes
  se mueve entero al mes donde cae `fin de mes + D`", que con D = 30 dejaba febrero en cero y
  doblaba marzo): el valor de cada mes se supone causado parejo durante el mes (el mes en curso,
  desde mañana); al correrlo `D` días cada día cae en su fecha `+ D`, así que el valor se reparte
  entre los meses de destino en proporción a los días. Con D = 30 casi todo pasa al mes
  siguiente, sin huecos ni dobles. Los repartos van a centavos: cada parte se trunca y el residuo
  va al mes de mayor peso (el primero en un empate), así que la suma se conserva exacta y ningún
  mes queda negativo.
- Sin cronograma con fechas, o con el cronograma ya terminado: todo el ETC cae en el mes siguiente
  al actual, con el aviso "El cronograma no tiene trabajo pendiente: el costo por ejecutar se
  muestra en un solo mes".
- Sin presupuesto o sin EV: no hay ETC; el flujo muestra solo lo causado y los contratos, con el aviso
  "Sin avance medido no se proyecta el costo por ejecutar".

### 2.4 Serie mensual

Desde el primer mes con un pago esperado hasta el último. Por mes: pagos de lo causado, anticipos,
devoluciones de retención, pagos futuros, total y acumulado. Un mes es "pasado" si terminó antes de
hoy. Los pagos con fecha anterior o igual a hoy se dan por hechos.

### 2.5 Indicadores

| # | Indicador | Definición |
|---|---|---|
| 1 | Pagos de los próximos 3 meses | Σ del total de los meses M+1, M+2 y M+3 (M = mes en curso; los pagos que faltan del mes en curso van aparte como "resto de este mes"). Con el detalle por mes. |
| 2 | Por pagar estimado | Pagos de lo causado, de actas y de compras a bodega con fecha posterior a hoy: deuda corriente de la obra. Nunca negativo (piso 0); si descuenta reversas, la tarjeta lo dice con su valor (revisión de código, M4). |
| 3 | Mes pico | Mes futuro con el mayor total y su valor. |
| 4 | Retenciones por devolver / anticipos por amortizar | Los dos saldos de 2.2, con el número de contratos. |
| 5 | Desviación frente al último cierre | Para los 3 meses siguientes al último mes cerrado: lo que proyectaba la foto vigente de ese cierre contra lo que da hoy para esos mismos meses, en valor y en %. Vacío si no hay cierre o la foto no trae flujo. |

### 2.6 Foto del cierre

Al cerrar un mes (7a), la foto guarda en su JSON la clave `cashflow`: la serie mensual y los
indicadores 1 a 4 calculados al último día del mes cerrado (en vez de hoy), y `payment_days`. Sube
`CALC_VERSION`. Las fotos anteriores no tienen la clave: la desviación queda vacía hasta el siguiente
cierre. La foto sigue siendo inmutable.

## 3. Pantallas y permisos

- Pestaña **"Flujo de caja"** de la obra, después de "Cierres":
  - fila de tarjetas con los indicadores 1 a 5;
  - una gráfica de barras mensuales (pagos) con la línea del acumulado y una marca en el mes en curso;
  - tabla mensual con las columnas de 2.4;
  - los avisos de 2.3 cuando apliquen y una nota fija: "Pagos esperados según Días de pago (N días).
    SUNO no registra pagos."
- Exportar a Excel (`flujo-<obra>-AAAA-MM-DD`): una hoja con la tabla y otra con los indicadores.
- "Días de pago" se edita en la configuración de la organización.
- Permisos: ver, quien lee Costos en la obra; exportar, quien exporta Costos; editar "Días de pago",
  quien administra la organización. Auditoría `org.payment_days_changed` y `cashflow.exported`.

## 4. Pruebas

- Cálculo puro (`cashflow`) con casos fijos: nómina el mismo día; factura a `+D`; acta por su neto
  más descuentos y una sola vez; anulación de acta; reversa de un costo; anticipo; retención por devolver y su
  desaparición al liquidar; ETC con cronograma, sin cronograma, terminado y sin EV; ETC negativo → 0;
  anticipo mayor que el ETC → piso 0; costos automáticos; compra a bodega a `+D` y su anulación;
  cortes de consumo y ajustes de inventario sin pago; compra directa una sola vez.
- Cuadre: en una obra terminada (EV = BAC), Σ de todos los pagos = EAC − consumos de bodega (cortes
  y ajustes) + compras a bodega (salvo retenciones por devolver); la diferencia es el inventario.
- Indicadores: bordes del mes en curso y del día de hoy; mes pico con empates (el primero).
- Foto: la clave `cashflow` se guarda al cerrar, la desviación compara los mismos meses, y una foto
  sin clave deja el indicador vacío.
- Permisos y aislamiento entre organizaciones en la pestaña, el Excel y la configuración.
- Carga: el flujo de una obra de 5000 ítems y 24 meses en menos de 1 s (2 s en CI).

## 5. Fuera de alcance

- Ingresos, cobros al cliente y flujo neto.
- Registro o importación de pagos reales.
- Días de pago por tipo de costo, tercero o contrato.
- Retención y amortización sobre lo que falta ejecutar de cada contrato (el ETC se reparte sin
  descontarlas).
- Descontar del costo por ejecutar el inventario que ya está en bodega: el ETC incluye el consumo
  futuro de materiales ya comprados (y pagados), que el flujo cuenta otra vez.
- Vista de la organización.

## Decisiones del plan

Tal como quedaron al implementar (plan `2026-12-05-costos-pieza7b-flujo-plan.md`; aprobadas por el
usuario el 2026-12-06, con el cambio de ⚑D12).

- **D1** Paquete `suno/cashflow/` sin `apps.py`: `calc.py` y `chart.py` puros, `loader.py`, `export.py`, `views.py`, `urls.py`; plantillas en `core/templates/suno/cashflow/`.
- **D2** Página nueva "Organización" (`plataforma/organizacion/`, `organization:settings`) con enlace en la barra lateral; un solo campo.
- **D3** `can_manage_organization` = Usuarios y accesos con `manage_access` (propietario y administración por `LEGACY_GRANTS`); la matriz no cambia.
- **D4** `lock_organization` en `core/scoping.py`; sin cambio no se escribe ni se audita; en el Admin el campo es de solo lectura.
- **D5** Migración `0034_organization_payment_days`, default 30, `CHECK payment_days <= 180`; se permite 0.
- **D6** `TaskWindow.current_start/current_finish`; el valor planeado restante sale de un segundo `compute` con las fechas actuales y sin costos (periodos no medidos, incluido "tras el corte").
- **D7** Un `PeriodRangeError` del segundo `compute` cuenta como sin cronograma; el del primero muestra el mensaje del Control.
- **D8** Un acta de destajo se paga por su neto + descuentos a `+D` (decisión del usuario del 2026-12-09); "mismo día" es solo nómina y tareo sin acta.
- **D9** Actas desde `ContractCertificate` (aprobadas y anuladas) con su fecha en el libro (o `period_end`) y su reversa (o `voided_at` local); cuenta la liquidación sin cantidades.
- **D10** Con corte en el pasado todo se filtra al corte (libro, actas, compras a bodega, contratos); las fechas actuales del cronograma son las de hoy. El fin del contrato (`ends_on`) es el vigente al calcular, no el de la fecha del corte (un otrosí que lo cambia no guarda historia), así que la foto de un mes proyecta la devolución de la retención con la fecha de fin que tenga el contrato al cerrar (revisión de código, M2).
- **D11** ETC = EAC − AC directo; la administración futura no se proyecta (known-issue).
- **D12** (cambiada por el usuario el 2026-12-06) La bodega se paga al comprar: compras a bodega aprobadas a `purchased_on + D`, la anulada resta en su fecha de anulación `+ D`; cortes de consumo y ajustes de inventario sin pago; las compras directas por el libro. Known-issue: el ETC no descuenta el inventario en bodega.
- **D13** Reparto proporcional al valor planeado restante desde el mes en curso y, dentro de cada mes, por días con "pago repartido en el mes" (decisión del usuario del 2026-12-09); a centavos, residuo al mes de mayor peso (nunca negativo); sin cronograma, el monto (> 0) al mes siguiente sin `D`.
- **D14** "Resto de este mes" = pagos del mes en curso con fecha > hoy + ETC del mes en curso + la retención por devolver que vence en el mes en curso aunque sea hoy (con D = 0 y el contrato terminado; revisión de código, M3); "Por pagar" = causados, actas y compras a bodega con fecha > hoy; mes pico solo meses futuros con total > 0, empate → el primero.
- **D15** Desviación = Σ de los tres meses siguientes al último cerrado: hoy − foto; % con `share_of`.
- **D16** Clave `cashflow` dentro de `data` (en la huella), `CALC_VERSION = "7b.1"`, con el mismo `ControlInput` del cierre.
- **D17** URLs `…/proyectos/<id>/flujo/` y `…/flujo/flujo.xlsx`; CSS `cf-*` en `projects.css` (`?v=20261205-cashflow-v1`).
- **D18** Ver con `can_read_costs`, exportar con `can_export_costs`; pestaña después de "Cierres".
- **D19** Gráfica SVG sin JS: barras del total, línea del acumulado con su eje, marca del mes en curso; negativo en el piso.
- **D20** Excel "Flujo" e "Indicadores", `flujo-<código u obra>-AAAA-MM-DD.xlsx`; auditoría `cashflow.exported` y `org.payment_days_changed`.
- **D21** Página de 5000 ítems y 24 meses < 1 s (2 s en CI): medido 0,80 s; la foto del cierre con la clave nueva 0,54 s.
