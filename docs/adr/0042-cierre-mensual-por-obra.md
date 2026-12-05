# ADR-0042: Cierre mensual de costos por obra, fecha corrida y EAC por método

- **Estado:** Aceptada (amplía [ADR-0026](0026-calculo-de-control-al-momento.md) y [ADR-0030](0030-libro-de-costos-aprobado-y-reverso.md); usa el orden de [ADR-0035](0035-orden-de-bloqueos.md))
- **Fecha:** 2026-12-04

## Contexto

Hasta la pieza 6d el control se calcula al pedir la página y no guarda cortes ([ADR-0026](0026-calculo-de-control-al-momento.md)). Un movimiento aprobado tarde con fecha de un mes ya informado cambia ese mes sin dejar rastro, y no hay una cifra oficial por mes con la que comparar la evolución. El EAC es uno solo (`AC + (BAC − EV) / CPI`, pieza 6a).

Antes de diseñar la pieza 7a (spec `plans/2026-11-29-costos-pieza7a-cierre-design.md`) se revisó cómo lo resuelven otros:

- **Los ERP de construcción cierran el periodo y no dejan registrar en él.** En Vista (Trimble Viewpoint) un mes cerrado "is complete and accurate": se puede consultar, pero ya no se registra ni se corrige nada en él, y el libro mayor no se cierra antes que los auxiliares ([GL Month End Close](https://help.trimble.com/en/vista/vista/accounting/general-ledger/gl-setup-and-maintenance/about-the-gl-month-end-close-form)).
- **Las herramientas de control de proyectos guardan una foto del periodo.** Primavera P6 guarda por periodo financiero el costo real, el valor ganado y el planeado al hacer "Store Period Performance", para comparar periodos pasados con la tendencia ([About Store Period Performance](https://docs.oracle.com/cd/G18294_01/p6help/en/43367.htm), [About Financial Periods](https://docs.oracle.com/cd/G18294_01/p6help/en/17943.htm)). Deltek Cobra "avanza el calendario", que compara con el cierre contable de fin de mes, y guarda en ese momento la historia de la línea base ([Advance Calendar](https://help.deltek.com/Product/Cobra/8.7/GA/Advance%20Calendar.html)). Procore distingue las fotos "Project Status", oficiales y una por periodo, de las fotos sueltas ([Budget & Forecast Snapshots](https://support.procore.com/products/online/user-guide/project-level/budget/tutorials/about-project-status-snapshots-for-the-budget-tool)).
- **Las guías de valor ganado piden controlar los cambios retroactivos y estimar el EAC por más de un método.** EIA-748 pide actualizar el EAC con el desempeño (guía 27 en la revisión D) y controlar los cambios retroactivos: solo se corrigen errores y asientos contables de rutina (guía 30 en la D). La revisión E, de febrero de 2026, las renumeró como 20/23 y 26 ([SAE EIA748E](https://saemobilus.sae.org/standards/eia748e-earned-value-management-systems); correspondencia según [Humphreys & Associates](https://blog.humphreys-assoc.com/planning-ahead-for-the-eia-748-standard-for-evms-revision-e/)). La tarjeta EVMS del DOE trae el EAC por CPI, por CPI × SPI y con el CPI de 3 meses ([DOE EVMS Gold Card, 2019](https://www.energy.gov/sites/default/files/2022-06/DOE%20EVMS%20Gold%20Card%20%2820190710%29.pdf)). La guía de costos de la GAO recomienda comparar varios EAC y presentar un rango, no un número ([GAO-09-3SP](https://www.gao.gov/products/gao-09-3sp)). PMI describe los mismos índices y estimados ([Earned Value Management](https://www.pmi.org/standards/earned-value-management); *Practice Standard for Earned Value Management*, 2.ª ed., 2011, sucedida por *The Standard for Earned Value Management*, 2019).

## Decisión

**1. El cierre es por obra y por mes natural.** Cada obra cierra sus meses (`PeriodClose`, uno por obra y mes; un mes sin fila está abierto) con un calendario común de meses naturales. Una vista de la organización (`plataforma/cierres/`) muestra la matriz de obras por meses y deja "Cerrar seleccionadas", cada obra en su propia transacción. Los meses se cierran en orden y solo se reabre el último mes cerrado. El mes en curso no se cierra.

- Cierra quien tiene `approve` de Costos en la obra (Gestor y Revisor). Reabre solo quien tiene `reverse` de Costos con alcance de toda la organización (Gestor de la organización, administración y propietario), con motivo obligatorio. Exporta quien tiene `export`. La matriz de `core/access.py` no cambia ([ADR-0022](0022-matriz-de-permisos-por-seccion.md)).
- Estados: `open` y `closed`. Reabrir deja el mes en `open` con `reopened_at` y el motivo. El modelo admite agregar un estado "en revisión" más adelante.

**2. Un mes cerrado no recibe movimientos: lo que llega tarde se corre.** Un movimiento aprobado con fecha del último mes cerrado de la obra o de uno anterior queda con `incurred_on` en el primer día del mes siguiente al último cerrado y guarda su fecha original en `CostEntry.document_date` (el libro lo marca "tardío"). No se rechaza. Todo mes en o antes del último cerrado cuenta como cerrado, tenga fila o no: un movimiento con fecha anterior al primer cierre también cambiaría el acumulado de la foto, así que se corre igual y sale en el informe del primer mes cerrado. Por lo mismo, no se puede cerrar un mes anterior al último cerrado.

- Una sola guardia (`closing.dates.effective_date` y `stamp_entries`) que exige estar dentro de `transaction.atomic` y bloquea ella misma la fila del proyecto (`lock_project`, [ADR-0035](0035-orden-de-bloqueos.md); idempotente si el camino ya la bloqueó): así un cierre y una aprobación se serializan y lo aprobado después de un cierre nunca cae en el mes cerrado. Para eso se agregó el bloqueo del proyecto donde faltaba (aprobar y reversar en el libro, aprobar y anular actas).
- La llaman todos los caminos que escriben movimientos aprobados: el libro (aprobar, reversar), las actas, las compras directas, los cortes, los faltantes de los ajustes y las planillas de tareo. Un borrador conserva su fecha y se corre al aprobarse. El documento de origen conserva la suya.
- Las reversas llevan la fecha de hoy y pasan por la guardia; como el mes en curso nunca está cerrado, en la práctica no quedan tardías.
- La guardia es parte del contrato de cada camino: `closing.dates.LEDGER_WRITERS` y `DRAFT_WRITERS` registran las funciones que escriben en el libro, y `closing/tests/test_writer_registry.py` recorre el código con `ast` y falla si aparece una nueva sin registrar o una registrada que no llama a la guardia.
- Antes de aprobar, la ficha del documento muestra la fecha exacta con que quedará; el formulario del libro dice hasta qué mes está cerrado y con qué fecha queda lo anterior, y la vista previa de la importación marca las filas. Sin paso de confirmación extra (sin JavaScript, [ADR-0020](0020-plataforma-web-con-vistas-django.md)).

**3. Cerrar valida, toma una foto y la guarda inmutable y versionada.**

- Bloquean el cierre los borradores con fecha del mes: del libro, compras, cortes, ajustes de inventario y planillas de tareo que tocan el mes; también el mes anterior abierto (salvo en el primer mes con actividad de la obra), el mes sin terminar, un mes anterior al último cerrado y un mes anterior al primer mes con actividad de la obra: no hay fotos en cero de meses previos, y una obra sin actividad (movimientos aprobados del libro, costos automáticos o cantidades validadas; los borradores y los rechazados no cuentan) no cierra ningún mes. Así el primer cierre es el primer mes con actividad y los meses cerrados quedan consecutivos. Las actas en curso solo avisan.
- La foto (`PeriodSnapshot.data`) se calcula con los mismos cargadores del control (`control.loader.load_control_input` + `control.earned_value.compute`) con corte en el último día del mes, dentro del bloqueo del proyecto: obra, capítulos e ítems, acumulados y "del mes", índices y los EAC. "Del mes" es el acumulado de esta foto menos el de la foto vigente del mes anterior, así que la serie oficial suma y lo tardío cae en el mes que lo recoge.
- Cada foto guarda la versión del cálculo (`calc_version`, hoy `7a.1`) y su huella (SHA-256 del JSON canónico). Las versiones de presupuesto vigentes al cerrar (una por presupuesto de la obra) van en la tabla intermedia `PeriodSnapshotBudgetVersion`, con organización ([ADR-0011](0011-multi-tenant-org-id.md)) e igual de inmutable.
- La base de datos hace cumplir la inmutabilidad: el disparador `period_snapshot_immutable` rechaza el `DELETE` y todo `UPDATE` salvo llenar una sola vez `superseded_at` y `reopen_reason`; `period_snapshot_budget_version_immutable` rechaza `UPDATE` y `DELETE` en la tabla intermedia. Una restricción única parcial deja una sola foto vigente por mes.
- Reabrir marca la foto vigente como reemplazada, con el motivo; volver a cerrar crea la versión siguiente. La página muestra la foto tal como se guardó: no se recalcula.
- Auditoría: `period.closed` (mes, versión, huella), `period.reopened` (mes, versión, motivo) y `closing.exported`.

**4. El EAC se muestra como rango de cuatro métodos.** Todos con el AC directo, como el EAC de 6a:

| Método | Fórmula | Vacío cuando |
|---|---|---|
| Por CPI | `AC + (BAC − EV) / CPI` | no hay CPI |
| Por CPI × SPI | `AC + (BAC − EV) / (CPI × SPI)` | falta CPI o SPI |
| Presupuesto restante | `AC + (BAC − EV)` | nunca |
| Tendencia 3 meses | `AC + (BAC − EV) / CPI₃ₘ`, `CPI₃ₘ = Σ EV del mes ÷ Σ AC del mes` de tres meses cerrados consecutivos | faltan meses, o Σ EV o Σ AC es 0 |

Cocientes sin redondear. Se marcan el mínimo y el máximo (solo con dos o más valores distintos), en rojo los que superan el BAC, y con menos del 20 % de avance (EV/BAC) el rango es "indicativo". La foto del mes M usa M, M−1 y M−2; el control vivo usa el último mes cerrado que termina antes del corte y sus dos anteriores. Por ítem solo se guarda el EAC por CPI, y queda vacío en los ítems que comparten índice de grupo.

**5. Lo que no se bloquea se informa.** Cada mes cerrado tiene un informe de excepciones: movimientos tardíos; costos automáticos del mes registrados o cambiados después del primer cierre; lo aprobado mientras el mes estuvo reabierto y la diferencia por indicador entre versiones; y el EV validado tarde (EV acumulado al corte de la foto frente al recalculado hoy con el mismo corte, total y por ítem).

## Consecuencias

- **Los costos automáticos no se corren** ([#130](https://github.com/PMAPP-Org/SUNO_server/issues/130)). Equipos propios y transporte de terceros no son movimientos del libro: el control los calcula al momento a partir de usos y viajes. La foto los congela y el informe los lista como "tardíos automáticos", pero el control vivo del mes cerrado puede diferir de la foto. Los viajes solo se detectan por `created_at` (`Trip` no tiene `updated_at`): un viaje sin tarifa al cerrar que se valora después no sale en el informe.
- **Las cantidades de campo no se bloquean** ([#131](https://github.com/PMAPP-Org/SUNO_server/issues/131)). Un registro validado tarde cambia el EV vivo de un mes cerrado; la foto no cambia y la diferencia sale en "EV validado tarde".
- **Reabrir es excepcional:** pide alcance de organización y motivo, solo el último mes, y deja la versión anterior como historial consultable.
- **Toda aprobación que escribe en el libro toma el bloqueo de la obra** y consulta los meses cerrados. Un camino nuevo que escriba en el libro tiene que registrarse en `LEDGER_WRITERS` (y llamar a la guardia) o la prueba de registro falla.
- **Una tabla más por mes y obra, y una foto por cierre.** Medido (Task 18): la foto de una obra de 5000 ítems toma 0,73 s (umbral 3 s) y la página "Cierres" con 24 meses 0,03 s (umbral 1 s); la tabla de meses lee solo `data.project` de cada foto.
- **"Del mes" por capítulo se empareja por rótulo** ([#136](https://github.com/PMAPP-Org/SUNO_server/issues/136)): si entre dos cierres se aplica un presupuesto nuevo y cambian los rótulos, ese mes el capítulo muestra todo el acumulado como "del mes" (la obra y los ítems no se afectan).
- Las fotos de otra `calc_version` se muestran con lo que tengan (las plantillas leen con valores por defecto); no se migran.
- Si un día se integra un ERP, su cierre manda (spec, "Fuera de alcance").
- **Pendientes registrados como `known-issue`:** [#133](https://github.com/PMAPP-Org/SUNO_server/issues/133) (flujo de caja, pieza 7b), [#134](https://github.com/PMAPP-Org/SUNO_server/issues/134) (la vista de la organización calcula bloqueantes solo del mes elegido) y [#135](https://github.com/PMAPP-Org/SUNO_server/issues/135) (sin ETC manual ni EAC ponderado).

## Alternativas descartadas

- **Rechazar los movimientos con fecha de un mes cerrado.** Es lo que hace un ERP, pero aquí los documentos (actas, compras, planillas) se aprueban días después de su fecha y obligaría a cambiar la fecha del documento a mano. Correr la fecha conserva el documento y deja el rastro en `document_date`.
- **Recalcular las fotos al leer.** No da una cifra oficial: un movimiento tardío o una cantidad validada tarde cambiaría el mes informado, que es justo el problema.
- **Un solo EAC.** Esconde la incertidumbre; la GAO y el DOE piden comparar métodos.
- **Cierre por organización.** Las obras avanzan a ritmos distintos y una obra con pendientes frenaría a las demás; la vista de la organización da el cierre en lote sin atarlas.
- **Estado "en revisión" o cierre definitivo irreversible** ([#132](https://github.com/PMAPP-Org/SUNO_server/issues/132)). Fuera de alcance de 7a; el modelo de estados admite agregar el primero.
- **Inmutabilidad solo en la aplicación.** Un `UPDATE` desde el Admin o una migración de datos podría cambiar la foto sin rastro; el disparador lo impide en la base de datos.

## Referencias

- Spec `plans/2026-11-29-costos-pieza7a-cierre-design.md` (con el anexo "Decisiones del plan") y plan `plans/2026-11-29-costos-pieza7a-cierre-plan.md` (decisiones ⚑D1–D33).
- `server/suno/core/models/closing.py`, `server/suno/core/migrations/0033_closing.py` (disparadores), `server/suno/core/models/cost.py` (`document_date`, `cost_entry_document_date_before`, `cost_entry_late_idx`).
- `server/suno/closing/` (`dates.py`, `checks.py`, `services.py`, `snapshot.py`, `eac.py`, `report.py`, `queries.py`), `server/suno/closing/tests/test_writer_registry.py`, `test_concurrency.py`, `test_performance.py`.
- `server/suno/core/policies.py` (`can_read_closing`, `can_close_period`, `can_reopen_period`, `can_export_closing`).
- CMiC (nombrado en la investigación de la spec): no se encontró una página pública oficial sobre su cierre de periodo que enlazar. Referencia: manual de usuario de Job Costing de CMiC, en docs.cmicglobal.com (documentación para clientes).
