# Issues known-issue de la pieza 7a (redactados, sin crear)

Repo: PMAPP-Org/SUNO_server. Etiqueta: `known-issue` en todos. Los issues anteriores (#101–#107) llevan además una severidad (`S3`/`S4`); se sugiere una para cada uno. Se revisó `gh issue list --label known-issue --state all --search Cierre`: no hay ninguno previo de la pieza 7a.

Para crearlos (quien integre la rama), por ejemplo:
`gh issue create -R PMAPP-Org/SUNO_server --label known-issue --label S4 --title "<título>" --body-file <archivo con el cuerpo>`

---

## 1. Cierre: los costos automáticos de un mes cerrado no se corren

Etiquetas: `known-issue`, sugerida `S3`

**Qué pasa.** Los costos de equipos propios (horas × tarifa) y de transporte de terceros no son movimientos del libro: el control los calcula al momento a partir de los usos y los viajes. Cuando se registra, se corrige o se valora un uso o un viaje con fecha de un mes cerrado, no se corre al mes abierto como los movimientos del libro: cambia el AC vivo de ese mes cerrado. La foto del cierre no cambia.

Además, el informe de excepciones detecta los usos tardíos por `created_at` o `updated_at`, pero los viajes solo por `created_at`, porque `Trip` no tiene `updated_at` ni `priced_at`. Un viaje de terceros que no tenía tarifa al cerrar y se valora después (`recalculate_trip_prices`) cambia el AC vivo del mes sin salir en el informe. En los usos recalculados por `recalculate_usage_costs`, la columna "quién" muestra a quien registró el uso, no a quien recalculó, porque ese recálculo no cambia `updated_by`.

**Por qué se dejó así.** Decisión ⚑D6 del plan (`plans/2026-11-29-costos-pieza7a-cierre-plan.md`): correrlos exigía cambiar `control.loader` para fechar cada uso y viaje según su creación y los cierres, y cambiaba la ficha del uso. Se prefirió congelarlos en la foto e informarlos. Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md), "Consecuencias".

**Cómo se nota en la app.** En Control, con corte en un mes cerrado, el AC, el CPI y los EAC pueden diferir de la foto oficial del mes (la nota "Foto oficial" enlaza a la foto). En "Cierres → mes → Excepciones", los usos y viajes del mes registrados después del primer cierre salen como "tardíos automáticos"; un viaje valorado después del cierre no sale.

**Qué haría falta.** Pasar los costos automáticos por la guardia de fechas: guardar en el uso y en el viaje la fecha aplicada (o un `priced_at`/`updated_at` en `Trip`) y que `control.loader` los asigne al mes abierto cuando su mes ya estaba cerrado; o convertirlos en movimientos del libro al cerrar el mes.

---

## 2. Cierre: las cantidades de campo no se bloquean; el EV validado tarde solo se informa

Etiquetas: `known-issue`, sugerida `S4`

**Qué pasa.** Cerrar un mes solo bloquea el libro de costos. Un registro de campo con cantidades de un mes cerrado que se valida después cambia el EV vivo de ese mes (y el CPI, el SPI y los EAC del Control). La foto del cierre no cambia.

**Por qué se dejó así.** Decisión 2 de la spec (`plans/2026-11-29-costos-pieza7a-cierre-design.md`) y "Fuera de alcance" ("Bloqueo de cantidades de campo"): las cantidades llegan desde la app sin conexión y con días de atraso; bloquearlas o correrlas de mes rompería el avance por fecha de captura. La diferencia se informa (⚑D14). Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md).

**Cómo se nota en la app.** En "Cierres → mes → Excepciones", la sección "EV validado tarde" compara el EV acumulado al corte de la foto con el recalculado hoy con el mismo corte, total y por ítem. El Control de ese mes muestra el EV nuevo.

**Qué haría falta.** Decidir una regla para las cantidades validadas después del cierre (correr su fecha de validación al mes abierto en el cálculo del EV, o bloquear la validación de registros con fecha de un mes cerrado) y aplicarla en `control.loader` y en la revisión de registros.

---

## 3. Cierre: no hay estado 'en revisión' ni cierre definitivo

Etiquetas: `known-issue`, sugerida `S4`

**Qué pasa.** Un mes solo puede estar abierto o cerrado. No hay un paso intermedio para congelar el mes mientras se revisa, ni un cierre definitivo que no se pueda reabrir.

**Por qué se dejó así.** Decisión 10 de la spec y "Fuera de alcance" (`plans/2026-11-29-costos-pieza7a-cierre-design.md`). El modelo (`PeriodStatus`) está preparado para agregar estados. Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md), "Alternativas descartadas".

**Cómo se nota en la app.** En "Cierres" un mes aparece "Abierto" o "Cerrado (versión n)". Quien tiene `reverse` de Costos con alcance de organización siempre puede reabrir el último mes cerrado, con motivo; no hay forma de impedirlo para meses ya auditados.

**Qué haría falta.** Agregar los estados a `PeriodStatus` y su regla en la guardia (si "en revisión" bloquea el libro o solo avisa), la transición en `closing.services`, la política de quién lo hace y las pantallas.

---

## 4. Cierre: sin flujo de caja proyectado (pieza 7b)

Etiquetas: `known-issue`, sugerida `S4`

**Qué pasa.** El cierre mensual da el costo real y los EAC por mes, pero no hay flujo de caja: ni proyectado ni real contra proyectado.

**Por qué se dejó así.** La pieza 7 se partió en dos; el flujo de caja es la pieza 7b, porque necesita fechas o plazos de pago que el libro de costos no tiene ("Fuera de alcance" de `plans/2026-11-29-costos-pieza7a-cierre-design.md`). Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md).

**Cómo se nota en la app.** No hay pantalla de flujo de caja en la obra ni en la organización.

**Qué haría falta.** La pieza 7b: plazos de pago por proveedor o contrato, fecha de pago en los movimientos y la proyección contra lo pagado.

---

## 5. Cierre: la vista de la organización calcula bloqueantes solo del mes elegido

Etiquetas: `known-issue`, sugerida `S4`

**Qué pasa.** La matriz de "Cierres" de la organización muestra 12 meses por obra, pero la marca "con bloqueantes" solo se calcula para el mes elegido para cerrar (`?mes=`, por defecto el último terminado). Los otros meses de la matriz muestran solo si están abiertos o cerrados.

**Por qué se dejó así.** Decisión ⚑D23 del plan: calcular los bloqueantes de cada celda serían 12 × obras × 8 consultas por página. Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md).

**Cómo se nota en la app.** Para saber si un mes anterior abierto tiene pendientes hay que elegirlo en el selector del mes o entrar a la obra ("Cierres → Cerrar…").

**Qué haría falta.** Una consulta agregada de pendientes por obra y mes (una por tipo de documento, agrupada por mes) o guardar un contador de pendientes por obra y mes que actualicen los servicios.

---

## 6. Cierre: sin ETC manual ni EAC ponderado

Etiquetas: `known-issue`, sugerida `S4`

**Qué pasa.** Los cuatro EAC (por CPI, por CPI × SPI, presupuesto restante y tendencia 3 meses) salen de fórmulas. No se puede escribir un estimado para terminar (ETC) a mano ni combinar los métodos con pesos.

**Por qué se dejó así.** "Fuera de alcance" de la spec (`plans/2026-11-29-costos-pieza7a-cierre-design.md`): primero se quería el rango por método. Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md), decisión 4.

**Cómo se nota en la app.** En Control y en la foto de cada mes salen los cuatro EAC con su mínimo y su máximo; no hay campo para un ETC del director de obra ni un EAC "recomendado".

**Qué haría falta.** Un ETC por obra (y quizá por capítulo) con autor, fecha y justificación, guardado en la foto del cierre, y la regla de ponderación si se quiere un EAC combinado.

---

## 7. Cierre: "del mes" por capítulo muestra todo el acumulado si cambia el presupuesto entre dos cierres

Etiquetas: `known-issue`, sugerida `S4`

**Qué pasa.** Lo "del mes" de cada capítulo en la foto es su acumulado menos el de la foto vigente del mes anterior (⚑D10). Los capítulos se emparejan entre fotos por su rótulo, y el rótulo lleva el nombre del presupuesto. Si entre dos cierres se aplica un segundo presupuesto (o cambian los rótulos), ese mes el capítulo no encuentra su par y muestra todo su acumulado como "del mes".

**Por qué se dejó así.** Se encontró en la revisión de la Task 8. La obra y los ítems no se afectan (se emparejan por id), y la serie oficial de la obra suma bien. Ver ADR-0042 (docs/adr/0042-cierre-mensual-por-obra.md), "Consecuencias".

**Cómo se nota en la app.** En "Cierres → mes", la tabla de capítulos del mes en que cambió el presupuesto muestra el EV y el AC "del mes" iguales al acumulado; en el Excel de la foto pasa lo mismo con `pv_mes`, `ev_mes` y `ac_mes` de la hoja "Capítulos".

**Qué haría falta.** Guardar en la foto un identificador estable del capítulo (el id del `BudgetItem` de capítulo y el del presupuesto) y emparejar por él; las fotos de `calc_version` 7a.1 seguirían con el rótulo.
