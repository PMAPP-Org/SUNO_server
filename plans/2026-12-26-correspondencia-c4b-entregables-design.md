# Correspondencia, pieza C4b: cronograma de entregables

Fecha: 2026-12-26. Repo: `SUNO_server` (una PR, web). La app móvil no cambia.

## Contexto

Esta pieza cubre la última parte de la petición original: "control de cronograma de entregables, respuestas y solicitudes".

Lo que ya existe:
- **C1 (ADR-0044):** controla las **respuestas** que debemos o nos deben, con fecha límite y estado derivado.
- **C4a (ADR-0048):** les dio responsable y la página "Mis pendientes".

Lo que falta es lo que hay que **entregar** en una fecha y no es una respuesta. Puede ser algo fijado por contrato (el informe mensual a la interventoría, el plan de calidad, los informes SST y ambientales) o algo pedido en un oficio ("remitir el cronograma ajustado a más tardar el día X").

Por decisión del usuario del 2026-12-18 (spec de C4a, decisiones 3 y 4), C4 se partió en dos PR:
- C4a fue primero.
- **C4b** trae los entregables: contractuales o creados desde un oficio, y cumplidos **siempre** con un radicado.

### Lo que hace la industria

Investigado el 2026-12-18. Las fuentes están al final.

- **Procore (Submittals)** lleva un registro de entregables:
  - cada uno tiene una fecha requerida, de la que se calculan hacia atrás las fechas planeadas;
  - se puede ligar a una tarea del cronograma;
  - el responsable del momento es el *Ball in Court*.
- **CMAA (Submittal Register)** lleva un registro con la fecha requerida de cada entregable, cuya entrega se liga a una comunicación o transmittal.
- **Aconex** guarda los entregables en documentos y transmittals, aparte del correo.
- **Práctica colombiana de obra:**
  - hay entregables contractuales, muchas veces recurrentes, como el informe mensual o semanal;
  - y entregables pedidos por oficio;
  - lo entregado sin radicar no tiene validez (ANI, IDU, citado en C1).
- **Estados y vistas habituales:**
  - estados: pendiente, por vencer, vencido, entregado a tiempo, entregado tarde y cerrado o anulado;
  - vistas: registro filtrable y calendario.

## Decisiones tomadas

| # | Tema | Decisión | Origen |
|---|---|---|---|
| 1 | Correo | SUNO no envía correos. Los entregables se siguen dentro de SUNO, como en C4a. | Usuario, 2026-12-18 |
| 2 | Qué es un entregable | Puede ser **contractual** (se carga a mano) o **derivado de una comunicación** ("Crear entregable" desde el oficio). Se cumple **siempre** con un radicado de la misma obra. | Usuario, 2026-12-18 |
| 3 | Recurrencia | Series simples: semanal, mensual (un día del mes o el último) y cada N días. Las fechas se crean de una vez, hasta 60 o hasta 24 meses, y se corren al día hábil siguiente o anterior. Cada fecha se edita sola. | Recomendación aprobada con el resumen del 2026-12-18 |
| 4 | Cronograma de obra | Enlace **opcional** a una tarea. Solo muestra la fecha de fin de la tarea y avisa si el entregable vence después o si la tarea se retiró. **Nunca** mueve la fecha sola. | Ídem |
| 5 | Vistas | Registro (lista filtrable con Excel) y calendario mensual, sin Gantt. Los entregables aparecen también en "Mis pendientes" y en el contador. | Ídem |
| 6 | Permisos | Se usa la sección `CORRESPONDENCE` con el rol de cada obra (#222), sin capacidades nuevas. | Práctica de C4a |

## 1. Modelo de datos

Va en una migración nueva de `core`, la `0042`, reversible y con `db_default` (ADR-0025).

### 1.1 Entregable (`Deliverable`, por obra)

| Campo | Tipo | Notas |
|---|---|---|
| `project` | FK `Project`, `PROTECT` | |
| `code` | Char(20) | `ENT-NNNN`, consecutivo por obra e inmutable. Lleva un contador propio con bloqueo, como el radicado de C1. |
| `title` | Char(300) | |
| `description` | Text, vacío | |
| `origin` | `contract` o `request` | `request` exige `source_communication` (`CHECK`). |
| `source_communication` | FK `Communication`, nula, `PROTECT` | El oficio que lo pidió. Debe ser de la misma obra y no estar anulado. |
| `direction` | `OUT` (debemos entregar) o `IN` (nos deben entregar) | Misma semántica de C1. |
| `counterpart_entity` | FK `CorrespondenceEntity`, `PROTECT` | Obligatoria. |
| `expected_type` | FK `CommunicationType`, nula | Solo orienta: el radicado que lo cumple puede ser de otro tipo. |
| `contract_reference` | Char(200), vacío | Por ejemplo, "Cláusula 7.3". |
| `assignee` | FK `AppUser`, nula, `PROTECT` | Con las mismas reglas de C4a (`assignees`). Se propone el responsable por defecto de la obra. |
| `assigned_at` | DateTime nulo | |
| `due_on` | Date | Fecha comprometida vigente. |
| `baseline_due_on` | Date | La primera fecha, inmutable, para medir corrimientos. |
| `task` | FK `Task`, nula, `PROTECT` | Debe ser de la misma obra. |
| `series` | FK `DeliverableSeries`, nula, `PROTECT` | |
| `detached` | Bool, por defecto `false`, no editable | La ocurrencia se cambió a mano (§1.3). |
| `waived_at`, `waived_by`, `waived_reason` | | Cierre sin entrega. Motivo de al menos 10 caracteres (`CHECK`). |
| `voided_at`, `voided_by`, `voided_reason` | | Anulación, como en C1. |
| `created_at`, `created_by`, `updated_at`, `updated_by` | | |

Restricciones:
- `UNIQUE (project, code)`.
- `CHECK`: `due_on` como máximo `baseline_due_on` + 10 años (el mismo tope de C4a).
- `CHECK`: si `origin = request`, debe haber `source_communication`.
- `CHECK`: un entregable no está a la vez cerrado sin entrega y anulado.

Índice: `(project, due_on)` parcial sobre los abiertos.

### 1.2 Entrega (`DeliverableSubmission`)

Liga un entregable con el radicado que lo cumple.

| Campo | Notas |
|---|---|
| `deliverable` | FK, `PROTECT` |
| `communication` | FK `Communication`, `PROTECT` |
| `linked_at`, `linked_by` | |

- Es `UNIQUE (deliverable, communication)`.
- Un entregable puede tener **varias** entregas, por ejemplo una entrega parcial y luego la completa. Una comunicación puede cumplir varios entregables, como un informe que cubre dos.
- Validaciones:
  - la comunicación es de la misma obra y no está anulada;
  - el **sentido es coherente**: una **saliente** cumple un `OUT` y una **entrante** cumple un `IN`.
- Desligar exige motivo y queda en la auditoría (como "desligar respuesta" en C1).
- Si se anula la comunicación, el entregable **vuelve a abierto**: en el estado solo cuentan las entregas no anuladas.

### 1.3 Serie (`DeliverableSeries`)

| Campo | Notas |
|---|---|
| `project`, `title`, `origin`, `direction`, `counterpart_entity`, `expected_type`, `contract_reference`, `assignee`, `task` | Plantilla que copia cada ocurrencia. |
| `frequency` | `weekly`, `monthly` o `every_n_days`. |
| `interval` | 1–12 para semanal y mensual; 1–365 para cada N días. |
| `day_of_month` | 1–31, o `0` para el último día del mes. Solo en la mensual. |
| `weekday` | 0–6. Solo en la semanal. |
| `start_on` | |
| `end_on` o `count` | Uno de los dos (`CHECK`). |
| `business_day_adjust` | `next`, `previous` o `none`. Usa los festivos de C1. |

- Al crear la serie se crean sus ocurrencias, como mucho **60** y nunca más allá de **24 meses** desde `start_on`. Si el fin pedido pasa de ese tope, se avisa.
- **Editar la serie** solo regenera las ocurrencias **futuras** (fecha a partir de hoy) **sin entregas, sin cierre y sin cambios a mano**. Las demás se conservan y se informa cuántas quedaron sin tocar.
- **Cancelar la serie** anula las ocurrencias futuras abiertas, con motivo.
- Una ocurrencia cambia a mano si se reprograma, se reasigna, se edita o se liga una entrega. Esa marca la guarda el campo `Deliverable.detached`, que no se puede editar.

### 1.4 Estado derivado (en Python y en SQL, con una prueba de que coinciden, como en C1)

Gana el primero que aplica:

| Estado | Condición |
|---|---|
| `void` (anulado) | `voided_at` |
| `waived` (cerrado sin entrega) | `waived_at` |
| `delivered_on_time` (entregado a tiempo) | Tiene entregas no anuladas y la **primera**, por `received_on`, cumple `received_on ≤ due_on`. |
| `delivered_late` (entregado tarde) | Tiene entregas, pero la primera llegó después de `due_on`. |
| `overdue` (vencido) | `due_on < hoy` |
| `pending` (pendiente) | Lo demás. |

"Hoy" es la fecha local de `America/Bogota`. "Vence pronto" se calcula con el semáforo de C4a (`followup_signal`) y los umbrales de la organización.

## 2. Servicios

Van en `correspondence/deliverables.py`, con `scoped_qs`, `transaction.atomic` y `audit.record`. El orden de bloqueo es proyecto → contador → entregable → comunicación.

| Servicio | Efecto | Auditoría |
|---|---|---|
| `create_deliverable` | Valida §1.1 y asigna `code`. | `deliverable.created` |
| `create_from_communication` | Precarga desde el oficio: obra, contraparte, sentido contrario al del oficio, responsable y fecha propuesta. | `deliverable.created` (con el radicado de origen) |
| `update_deliverable` | Edita título, descripción, referencia, tipo esperado y tarea. Rechaza un formulario viejo, como en el I1 de C4a. | `deliverable.updated` |
| `reschedule` | Cambia `due_on` con motivo obligatorio. Marca `detached`. | `deliverable.rescheduled`, con la fecha anterior, la nueva y el motivo |
| `assign`, `take`, `release` | Las mismas reglas que en las comunicaciones de C4a. | `deliverable.assigned` |
| `link_submission`, `unlink_submission` | §1.2. La entrega se liga por **radicado**, como "Ligar respuesta" en C1. | `deliverable.submitted` / `.unlinked` |
| `waive`, `void` | Con motivo de 10 caracteres o más. | `deliverable.waived` / `.voided` |
| `create_series`, `update_series`, `cancel_series` | §1.3. | `deliverable_series.*` |

### Permisos

Matriz `CORRESPONDENCE`, con el rol de **cada obra**. No hay capacidades nuevas.

| Acción | Quién |
|---|---|
| Crear entregables o series, ligar entregas | Gestor y Colaborador (`CREATE`) |
| Editar | Gestor y Colaborador (`UPDATE`) |
| Reprogramar, cerrar sin entrega, anular, editar o cancelar una serie, desligar | Gestor |
| Tomar, soltar, reasignar | Igual que en C4a |
| Consulta | Ve y exporta, sin acciones |

## 3. Vistas web

Sin JavaScript nuevo. Tienen que verse bien a 1440 y a 390 px; en el teléfono, cada fila es una ficha, como en C4a.

1. **Pestaña "Entregables"** en Correspondencia de la obra:
   - Filtros por estado, sentido, responsable, contraparte, origen, serie y rango de fechas.
   - Tiene paginación y exportación a Excel con la convención de C1, más las columnas de serie, tarea, primera entrega y corrimiento (`due_on − baseline_due_on`).
   - Botones "Nuevo entregable" y "Nueva serie".
2. **Calendario mensual**, también en la pestaña de la obra:
   - Es una tabla de 7 columnas armada en el servidor, con enlaces al mes anterior y al siguiente.
   - Cada día muestra, como fichas, los entregables y las **fechas límite de respuesta** de las comunicaciones abiertas, con el semáforo en texto.
   - Si hay más de 4 en un día, sale un "+N" que lleva a la lista filtrada.
   - En el teléfono es una lista por día.
3. **Detalle del entregable:**
   - Muestra datos, estado con semáforo, oficio de origen, serie, tarea (fin y fin de línea base) y entregas ligadas con sus radicados.
   - Avisa si vence después del fin de la tarea o si la tarea se retiró (`retired_in`).
   - Tiene un historial de reprogramaciones y la auditoría.
   - Acciones: ligar entrega, reprogramar, tomar o asignar, cerrar sin entrega y anular.
4. **Serie:** formulario de creación con vista previa de las fechas antes de confirmar (un paso más, sin JavaScript). Detalle con sus ocurrencias, editar y cancelar.
5. **Comunicación (C1):**
   - **"Crear entregable"** en el detalle de una comunicación no anulada.
   - Una sección **"Entregables que cumple"**, con los entregables a los que está ligada.
6. **"Mis pendientes" (C4a):** los entregables abiertos entran en las **mismas secciones** que las comunicaciones, con la misma regla de sección y de alcance por obra.
   - Una columna "Clase" (Respuesta o Entregable) los distingue.
   - "Nos deben y está vencido" incluye los entregables `IN` vencidos.
   - "Sin responsable" y "Escaladas" aplican igual.
   - Las filas se ordenan por fecha límite, mezclando las dos clases.
7. **Contador del menú:** suma los entregables urgentes con la misma regla que las comunicaciones. Sigue siendo **una sola consulta**, con una subconsulta por clase, y nunca rompe la página.
8. **Lista de todas las obras (C4a, `pendientes/todas/`):** gana el filtro "Clase" y su Excel incluye los entregables.

## 4. Pruebas

1. **Modelo y migración:** las restricciones de §1; aplicar, revertir y volver a aplicar con datos; la versión anterior corre sin errores mientras se despliega.
2. **Consecutivo:** dos creaciones a la vez no repiten código, y no se salta números al deshacer una transacción.
3. **Estado:** una tabla de casos; Python y SQL dan lo mismo, incluidos fines de semana y festivos; una entrega anulada reabre el entregable.
4. **Sentido:** una entrante no cumple un `OUT`; no se puede ligar una comunicación de otra obra ni una anulada.
5. **Series:**
   - mensual en días 29, 30 y 31, y el último día de febrero en año bisiesto;
   - ajuste al día hábil siguiente o anterior con festivos;
   - los topes de 60 ocurrencias y de 24 meses;
   - al editarla, las ocurrencias separadas, entregadas o pasadas no se tocan;
   - al cancelarla, solo se anulan las futuras abiertas.
6. **Cronograma de obra:** una tarea de otra obra se rechaza; el aviso cuando el entregable vence después de la tarea o cuando la tarea se retira; una nueva importación no mueve `due_on`.
7. **Permisos:** la matriz de §2 con roles distintos en cada obra (Gestor en A, Colaborador en B), IDOR por id y por radicado, y 404 con otra organización.
8. **"Mis pendientes" y contador:** cada fila en una sola sección, la mezcla de las dos clases y el número de consultas constante.
9. **Rendimiento:** "Mis pendientes" con 5000 comunicaciones y 5000 entregables en 20 obras, con `ANALYZE`, en 1 s como máximo; el contador en 0,1 s como máximo.
10. **Vistas:** revisión visual a 1440 y 390 px, y foco con teclado.

## 5. Documentación

- ADR nuevo, el 0049: entregables y su cumplimiento por radicado, series materializadas, enlace a una tarea que no mueve la fecha, y la mezcla en "Mis pendientes".
- `docs/arquitectura`: modelo de datos y flujos.
- Issues de limitaciones conocidas.
- Fila del grupo de revisión en `docs/bugs/historial.md`, sección 2.

## Fuera de alcance

- Flujo de revisión del entregable: aprobado o devuelto con correcciones, al estilo submittals.
- Fechas calculadas hacia atrás desde la fecha requerida en obra, con tiempos de revisión.
- Gantt de entregables, feed ICS y recurrencia RRULE completa.
- Que una nueva importación del cronograma mueva las fechas.
- Ligar entregas solas desde la ingesta de C2 y C3: la persona liga la entrega.
- Cualquier correo saliente.

## Fuentes

- Procore: [crear un submittal (Schedule Task)](https://support.procore.com/products/online/user-guide/project-level/submittals/tutorials/create-a-submittal), [cálculos de fechas desde el cronograma](https://v2.support.procore.com/product-manuals/submittals-project/tutorials/set-up-submittal-schedule-calculations).
- Aconex: [avisos automáticos de vencidos](https://help.aconex.com/tasks/receive-automatic-email-notifications-for-overdue-tasks/).
- Spec de C1 (`plans/2026-12-09-correspondencia-c1-registro-design.md`, con CMAA, ANI e IDU) y de C4a (`plans/2026-12-18-correspondencia-c4a-seguimiento-design.md`).

## Anexo: decisiones del plan

Así quedaron al implementar (plan `plans/2026-12-26-correspondencia-c4b-entregables-plan.md`). En **negrita**, las que simplifican el uso o corrigen la spec.

| # | Tema | Decisión |
|---|---|---|
| D1 | Dónde vive el código | Un archivo por responsabilidad: `deliverable_rules`, `deliverables`, `deliverable_series`, `deliverable_queries`, `deliverable_calendar`, `deliverable_forms` y `deliverable_views`. |
| D2 | Políticas | `can_create_deliverable` (`create`), `can_update_deliverable` (`update`), `can_manage_deliverables` (`schedule`: cerrar sin entrega, anular, desligar y editar o cancelar una serie) y, por decisión del usuario del 2026-12-26, `can_reschedule_deliverable`: el Gestor o el responsable efectivo que es Colaborador en esa obra, solo en los suyos. La matriz no cambia. |
| **D3** | Sentido | "Lo entregamos nosotros" / "Nos lo entregan"; por defecto, lo entregamos nosotros. |
| **D4** | Origen | No se pregunta: sale de dónde se crea. `CHECK` en los dos sentidos. |
| **D5** | Formulario | Tres obligatorios (qué, contraparte, fecha); responsable y contraparte con valor por defecto; lo demás en "Más opciones". |
| D6 | Desde un oficio | El mismo formulario ya lleno (asunto, contraparte, sentido contrario, fecha límite, responsable si se puede elegir). |
| **D7** | Ligar la entrega | Dos caminos al mismo servicio: "Radicado de la entrega" con `<datalist>` y "Es la entrega de" en la comunicación. |
| D8 | Doble envío | `nonce` de un solo uso en "Nuevo entregable" y "Nueva serie". |
| D9 | Código | `ENT-NNNN` con contador propio bloqueado; sin huecos al deshacer. |
| D10 | Estado | La primera entrega no anulada por `received_on`; Python y SQL coinciden. No se liga a un cerrado o anulado. |
| D11 | Reprogramar | Solo abierto, fecha distinta, no antes de hoy, tope de 10 años; lleva la fecha que se vio. |
| D12 | Tope de 10 años | `CHECK` de 3653 días; el servicio usa años de calendario. |
| **D13** | Series | El día sale de la primera entrega; "último día", "número de entregas" y el ajuste al día hábil van en "Más opciones". Siempre contractuales. |
| D14 | Fechas de una serie | Días 29–31 al último del mes; 60 o 24 meses; festivos de C1; dos fechas en el mismo día hábil son una. Revisión de código (M1): una fecha corrida al día hábil no sale de [primera entrega, «Hasta»]: si no cabe, se corre al otro lado; las fechas ya pasadas no se crean y la vista previa dice cuántas. La primera entrega no puede ser de hace más de un año (I2). |
| D15 | Editar una serie | Revisión de código (I1): cada ocurrencia guarda su lugar en la regla (`series_index`) y se empareja con la fecha de ese lugar en la regla nueva. Una conservada (cambiada a mano, entregada o cerrada) ocupa su lugar; una libre futura toma la fecha de su lugar o se anula si su lugar ya no está en el futuro; solo un lugar sin ocurrencia recibe una nueva. Cambiar solo el título no mueve ni crea nada. |
| D16 | Cancelar | Anula las futuras abiertas; la serie guarda `cancelled_*`. |
| D17 | `detached` | Al reprogramar, editar y ligar una entrega. Cambiar el responsable no la marca (revisión de código). |
| D18 | Mis pendientes | La misma regla de C4a; un entregable que debemos se sigue como una entrante. |
| D19 | Consultas | Constantes: una agregada por clase y, por sección, una con filas por clase. |
| D20 | Contador | Una consulta: la de las comunicaciones más los entregables como `(SELECT COUNT(*) FROM (…))`. Se escribe con un `Func` de plantilla fija, no con una subclase de `Subquery`, porque semgrep (`extends-custom-expression`) bloquea la subclase. |
| D21 | Lista de todas las obras | Filtro "Clase"; paginación sobre un `UNION ALL` de llaves. |
| D22 | Filtro "Sentido" | "Debemos" / "Nos deben", con los mismos valores en la URL. |
| D23 | Excel de pendientes | Columnas `clase` y `numero`. |
| D24 | Semáforo | "Vencido" en masculino para un entregable. |
| **D25** | Calendario | Solo lo abierto; lunes a domingo; "+N más" a la lista filtrada; lista por día en el teléfono. |
| D26 | Formularios viejos | Editar, reprogramar, editar serie y la vista previa detectan cambios y no pisan nada. |
| D27 | Tarea del cronograma | Solo informa; nunca mueve la fecha. |
| **D28** | Contraparte | Se puede editar; el sentido no. |
| D29 | En la comunicación | Sección "Entregables" con lo que pide y lo que cumple. |
| D30 | Exportar | `deliverable.exported`; Gestor y Consulta. |
| D31 | Migración | `0042` solo crea tablas; reversible. |
| D32 | Rendimiento | 5000 + 5000 en 20 obras: "Mis pendientes" en 0,60 s y el contador en 0,014 s (límites 1 s y 0,1 s). |

### Recorridos de uso medidos (Task 19, 2026-12-26)

Medidos con Playwright a 1440 px sobre una obra de demostración; las páginas se revisaron también a 390 px.

| Recorrido | Clics | Campos |
|---|---|---|
| R1. Nuevo entregable, la primera vez en la obra | 3 | 3 (qué, contraparte y fecha) |
| R1. Nuevo entregable, con la contraparte ya puesta | 3 | 2 (qué y fecha) |
| R2. Desde un oficio | 2 | 0 (todo viene lleno) |
| R3. "Es la entrega de" en la comunicación | 1 | 1 elección |
| R3. "Radicado de la entrega" en el entregable | 1 | 1 (con sugerencias) |
| R4. Contador del menú → Mis pendientes | 1 | 0 |
| R4. Obra → Entregables → Calendario | 2 | 0 |
| R5. Nueva serie mensual con "Hasta" | 3 | 3 (qué, primera entrega y hasta) |

### Cambio decidido por el usuario (2026-12-26)

Reprogramar no es solo del Gestor: también lo hace el responsable efectivo del entregable cuando es Colaborador en esa obra, solo en los suyos, con motivo, auditoría, `baseline_due_on` intacto, el tope de 10 años y el control de formulario viejo. Cerrar sin entrega, anular, desligar y editar o cancelar una serie siguen siendo del Gestor. Ver ADR-0049, decisión 6.
