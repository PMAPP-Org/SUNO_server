# Costos, pieza 7a: cierre mensual de costos por obra y EAC por método

Fecha: 2026-11-29. Repo: `SUNO_server` (una PR). La app no cambia.

Antecedentes:

- pieza 5: control con valor ganado (PV, EV, SPI) por periodos;
- pieza 6a: libro de costos con AC, CPI, EAC (`AC + (BAC − EV) / CPI`) y TCPI;
- piezas 6b, 6c y 6d: actas, compras y cortes de materiales, y planillas de tareo que publican
  movimientos aprobados en el libro.

La pieza 7 ("proyección y cierre") se parte en dos:

- **7a (esta):** cierre mensual por obra con foto versionada del control, EAC por método e informe de
  excepciones;
- **7b:** flujo de caja proyectado contra el real (necesita fechas o plazos de pago que el libro no
  tiene).

## Contexto

Hoy el control se calcula al momento y no hay cortes guardados (6a, decisión "Persistencia del
cálculo"). Un movimiento aprobado tarde con fecha de un mes ya informado cambia ese mes, y no hay una
cifra oficial por mes para comparar la evolución. El EAC es uno solo.

Antes de diseñar se revisó cómo lo resuelven SAP S/4HANA (OB52), Oracle Fusion y Primavera Unifier,
Dynamics 365 Finance, Odoo, QuickBooks, Sage Intacct Construction y Sage 300 CRE, Trimble Viewpoint
Vista, CMiC, Primavera P6, Deltek Cobra y Procore, más las guías de PMI, EIA-748 (guías 27 y 30), la
tarjeta EVMS del DOE y GAO-09-3SP. Las fuentes están en el ADR-0042.

## Decisiones tomadas

Aprobadas por el usuario el 2026-11-29.

| # | Tema | Decisión |
|---|---|---|
| 1 | Alcance | Por obra, con calendario común de meses naturales y una vista de la organización. |
| 2 | Qué bloquea | Solo el libro de costos. Las cantidades de campo no se bloquean. |
| 3 | Lo que llega tarde | Se corre al primer día abierto y conserva su fecha original (`document_date`), con marca "tardío". Igual para las reversas. |
| 4 | Validaciones | Dos niveles: bloquean los borradores del libro, compras, cortes y planillas de tareo sin decidir con fecha del mes; las actas en curso solo avisan. No se cierra el mes en curso. |
| 5 | Orden | Los meses se cierran en orden; solo se reabre el último mes cerrado. |
| 6 | Permisos | Cierra quien tiene `approve` de Costos en la obra. Reabre solo quien tiene `reverse` de Costos con alcance de organización (Gestor, Admin, Propietario), con motivo obligatorio. |
| 7 | Foto | Obra, capítulos e ítems; versionada e inmutable. Cada cierre crea una versión; la última es la vigente. |
| 8 | EAC | Cuatro, nombrados por método: por CPI, por CPI × SPI, presupuesto restante y tendencia 3 meses (ΣEV ÷ ΣAC de los 3 últimos meses cerrados). Se marcan el mínimo y el máximo. |
| 9 | Informe de excepciones | Tardíos, cambios durante una reapertura y diferencia de EV por cantidades validadas tarde. |
| 10 | Estados | `open` y `closed`; el modelo admite agregar después "en revisión". Sin cierre definitivo irreversible. |

## 1. Modelo de datos

Migración nueva en `core` (la siguiente libre).

### 1.1 `PeriodClose`

Uno por obra y mes. `OrgScopedModel`.

| Campo | Tipo | Nota |
|---|---|---|
| `project` | FK `Project`, `PROTECT` | |
| `month` | `DateField` | Primer día del mes. `CHECK (EXTRACT(day FROM month) = 1)`. |
| `status` | `open` \| `closed` | `TextChoices`; preparado para más estados. |
| `closed_at`, `closed_by` | fecha y FK usuario | Último cierre. |
| `reopened_at`, `reopened_by`, `reopen_reason` | | Última reapertura; el motivo es obligatorio al reabrir. |
| `version` | entero | Número de la foto vigente (0 si nunca se cerró). |

Restricciones: único `(project, month)`; `CHECK` de coherencia (cerrado ⇒ `closed_at` y `closed_by`
no nulos; `reopen_reason` no vacío si hay `reopened_at`).

Un mes sin fila está abierto. Un mes reabierto vuelve a `open`.

### 1.2 `PeriodSnapshot`

Una por cada cierre, inmutable. `OrgScopedModel`.

| Campo | Tipo | Nota |
|---|---|---|
| `period` | FK `PeriodClose`, `PROTECT` | |
| `version` | entero ≥ 1 | Único con `period`. |
| `taken_at`, `taken_by` | | |
| `budget_version` | FK a la versión de presupuesto vigente al cerrar | |
| `calc_version` | texto | Versión del cálculo (para leer fotos viejas si cambia). |
| `data` | `JSONField` | Ver 2.1. |
| `fingerprint` | SHA-256 de `data` canónico | |
| `superseded_at`, `reopen_reason` | | Se llenan cuando una reapertura deja esta versión como historial. |

No se edita ni se borra desde la aplicación; el Admin la muestra de solo lectura.

### 1.3 `CostEntry`

- `document_date` (`DateField`, nulo): la fecha original cuando el movimiento se corrió a un mes
  abierto. Nula cuando coincide con `incurred_on`.
- Propiedad `is_late`: `document_date is not None`.
- Índice parcial por `(project, document_date)` donde `document_date IS NOT NULL` para el informe.

## 2. Cálculo y flujos

### 2.1 Foto del cierre

Se calcula con los mismos cargadores del control (piezas 5 y 6a), con fecha de corte en el último
día del mes, dentro del bloqueo de la fila del proyecto. `data` guarda:

- **obra:** BAC, PV, EV y AC acumulados y del mes (AC directo, de administración y total, como hoy),
  CPI, SPI, % de avance, los cuatro EAC con su VAC, y TCPI;
- **cada capítulo y cada ítem:** PV, EV y AC acumulados y del mes, CPI y EAC por CPI;
- **metadatos:** fecha de corte, versión de presupuesto, `calc_version`.

La foto no se recalcula. La página la muestra tal como se guardó.

### 2.2 EAC

Todos usan el AC directo, como el EAC actual (6a: la administración se controla contra la línea del
AIU).

| Método | Fórmula | Vacío cuando |
|---|---|---|
| Por CPI | `AC + (BAC − EV) / CPI` | no hay CPI |
| Por CPI × SPI | `AC + (BAC − EV) / (CPI × SPI)` | falta CPI o SPI, o el producto es 0 |
| Presupuesto restante | `AC + (BAC − EV)` | nunca |
| Tendencia 3 meses | `AC + (BAC − EV) / CPI₃ₘ`, con `CPI₃ₘ = Σ EV del mes ÷ Σ AC del mes` de los 3 últimos meses cerrados (fotos vigentes) | hay menos de 3 meses cerrados consecutivos, o `Σ AC del mes = 0` |

- Se marcan el mínimo y el máximo del rango y en rojo los que superan el BAC.
- Con menos del 20 % de avance (EV/BAC) el rango lleva la nota "indicativo".
- VAC = BAC − EAC para cada uno. TCPI no cambia.
- En Control (vivo), la tendencia usa las fotos vigentes de los 3 últimos meses cerrados anteriores a
  la fecha de corte.

### 2.3 Guardia de fechas

Una sola función, `closing.effective_date(project, day) -> (incurred_on, document_date)`:

- si el mes de `day` está cerrado, devuelve el primer día del primer mes abierto posterior y
  `document_date = day`;
- si está abierto, devuelve `(day, None)`.

Se llama dentro del bloqueo de la fila del proyecto, en todos los caminos que crean o aprueban un
movimiento del libro:

- formulario e importación del libro (6a), al aprobar;
- costos automáticos de equipos propios y transporte (6a);
- actas de contratos (6b), compras y cortes de materiales (6c) y planillas de tareo (6d), al publicar
  en el libro;
- reversas: el movimiento inverso cae en el mes abierto aunque el original sea de un mes cerrado.

El documento de origen (acta, compra, corte, planilla) conserva su propia fecha; solo cambia el
`incurred_on` del movimiento.

Una prueba recorre el registro de todos los caminos que escriben en el libro, para que uno nuevo no
quede sin el guardia.

### 2.4 Cerrar

Dentro de `transaction.atomic`, con `select_for_update` de la fila del proyecto (el orden de bloqueo
de las piezas 6b a 6d se mantiene: proyecto, documento):

1. Comprueba el permiso (antes y después del bloqueo).
2. Comprueba el orden: el mes anterior está cerrado (o es anterior al primer mes con movimientos o
   cantidades de la obra) y el mes ya terminó.
3. Recalcula las validaciones (2.6). Si hay bloqueantes, rechaza.
4. Calcula la foto, crea `PeriodSnapshot` con la versión siguiente y deja `PeriodClose` en `closed`.
5. `audit.record("period.closed")` con el mes, la versión y la huella.

### 2.5 Reabrir

Solo el último mes cerrado de la obra. Con motivo obligatorio. Dentro del bloqueo del proyecto:
marca la foto vigente con `superseded_at` y el motivo, deja `PeriodClose` en `open` y registra
`period.reopened`. Mientras está abierto, los movimientos con fecha de ese mes entran con su fecha.

### 2.6 Validaciones antes de cerrar

| Nivel | Qué | Con fecha dentro del mes |
|---|---|---|
| Bloquea | Borradores del libro sin aprobar ni rechazar | `incurred_on` |
| Bloquea | Compras de materiales sin aprobar | fecha de la compra |
| Bloquea | Cortes de consumo sin aprobar | fin del corte |
| Bloquea | Planillas de tareo en borrador | periodo que toca el mes |
| Avisa | Actas de contratos en curso | fecha de corte del acta |
| Bloquea | El mes no ha terminado | — |
| Bloquea | El mes anterior está abierto | — |

La pantalla lista cada pendiente con su enlace. Quien no tiene permiso de Mano de obra ve la planilla
como "Tareo TA-00x" sin enlace ni datos de trabajadores (6d, ADR-0040).

### 2.7 Informe de excepciones

Por mes cerrado:

1. **Tardíos:** movimientos con `document_date` dentro del mes y `incurred_on` posterior; valor, tipo,
   fecha original, fecha aplicada, quién aprobó.
2. **Cambios durante una reapertura:** movimientos aprobados o reversados mientras el mes estuvo
   reabierto, y la diferencia por indicador entre la versión anterior y la nueva de la foto.
3. **EV validado tarde:** EV del mes según la foto vigente frente al EV recalculado hoy con la misma
   fecha de corte; diferencia total y por ítem (solo los ítems con diferencia).

## 3. Pantallas y permisos

### 3.1 "Cierres" de la obra (sección Costos)

- Tabla mes a mes: estado, versión, quién cerró y cuándo, CPI, SPI, EAC por CPI y el rango.
- Gráfica de evolución: CPI y SPI en un eje, los EAC frente al BAC en otro.
- Detalle de cada foto: obra, capítulos e ítems; historial de versiones con el motivo de cada
  reapertura; informe de excepciones del mes.
- "Cerrar mes": muestra las validaciones (bloqueantes y avisos) y pide confirmación.
- "Reabrir": solo en el último mes cerrado; pide motivo.
- Exporte a Excel de la foto y de la serie (auditado).

### 3.2 "Cierres" de la organización

- Matriz de obras por meses con el estado de cada mes; marca las obras con bloqueantes.
- "Cerrar seleccionadas": valida cada obra y cierra las que pasan, cada una en su propia transacción;
  lista las que no, con su motivo.
- Solo muestra las obras que el usuario puede leer; la acción, solo las que puede aprobar.

### 3.3 Cambios en pantallas existentes

- **Libro:** columna "Fecha documento" con la marca "tardío" cuando difiere; filtro "tardíos"; en el
  formulario y en la importación, aviso antes de guardar ("El mes X está cerrado; este movimiento
  quedará con fecha DD/MM").
- **Actas, compras, cortes y tareo:** el mismo aviso en la aprobación.
- **Control:** la tarjeta de EAC muestra los cuatro con el rango; si la fecha de corte cae en un mes
  cerrado, una nota enlaza a la foto oficial.

### 3.4 Permisos

Sin sección nueva: matriz fija de `core/access.py`, sección `COSTS`.

| Acción | Capacidad | Alcance |
|---|---|---|
| Ver cierres, fotos e informe | `read` | proyecto |
| Cerrar | `approve` | proyecto |
| Reabrir | `reverse` | organización |
| Exportar | `export` | proyecto |

Políticas nuevas en `core/policies.py`: `can_read_closing`, `can_close_period`,
`can_reopen_period`, `can_export_closing`. 404 para lo que no se puede leer; 403 para lo que se lee
pero no se puede hacer.

## 4. Pruebas, rendimiento y entrega

- **Guardia:** cada camino que escribe en el libro corre la fecha con el mes cerrado y la deja igual
  con el mes abierto; las reversas de un mes cerrado caen en el abierto; la prueba de registro de
  caminos.
- **Validaciones:** cada bloqueante impide cerrar; las actas solo avisan; el mes en curso y el orden.
- **Versiones:** reabrir y volver a cerrar crea la versión 2 y la 1 no cambia; solo se reabre el
  último.
- **EAC:** casos sin CPI, sin SPI, con menos de 3 meses cerrados, con `Σ AC = 0` y con avance < 20 %;
  la tendencia es un cociente de sumas, no un promedio de CPI.
- **Informe de excepciones:** tardíos, cambios durante la reapertura y EV validado tarde.
- **Concurrencia (hilos):** cierre contra aprobación (la aprobación queda antes del cierre o se corre);
  dos cierres simultáneos del mismo mes.
- **Permisos:** 403/404 e IDOR de otra organización; vista de la organización con cierre parcial.
- **Carga:** foto de una obra con 5000 ítems en menos de 3 s; página "Cierres" con 24 meses en menos
  de 1 s (2 s en CI).
- **Revisión visual** a 1440 y 390 px.
- **Documentación:** ADR-0042 (cierre por obra, corrimiento de fechas, fotos versionadas, EAC por
  método) con las fuentes de la investigación; `docs/arquitectura`; issues `known-issue` para lo que
  queda fuera.

## 5. Fuera de alcance

- Flujo de caja proyectado (7b).
- Estado "en revisión" o congelamiento previo al cierre.
- Cierre definitivo irreversible.
- Bloqueo de cantidades de campo.
- ETC manual y EAC ponderado.
- Integración con un ERP (si llega, su cierre manda).
