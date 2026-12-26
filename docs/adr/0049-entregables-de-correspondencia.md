# ADR-0049: Entregables de la obra, cumplidos siempre con un radicado

- **Estado:** Aceptada (amplía [ADR-0044](0044-registro-de-correspondencia.md) y [ADR-0048](0048-seguimiento-de-correspondencia-dentro-de-suno.md))
- **Fecha:** 2026-12-26

## Contexto

C1 sigue las respuestas que debemos y nos deben; C4a les dio responsable, "Mis pendientes" y el contador del menú. Faltaba lo que hay que **entregar** en una fecha y no es una respuesta: lo que fija el contrato (el informe mensual, el plan de calidad) o lo que pide un oficio. El usuario aprobó la spec con una condición: «mientras mantengas sencillo su uso».

## Decisión

**1. Un entregable se cumple siempre con un radicado de la misma obra** (`DeliverableSubmission`). Lo entregado sin radicar no cuenta. El sentido tiene que coincidir: una saliente cumple lo que entregamos y una entrante, lo que nos entregan. Si se anula la comunicación, el entregable vuelve a abierto. El estado no se guarda: se deriva en Python y en SQL, con una prueba de que coinciden, como en C1.

**2. Pocos campos y valores por defecto.**
- Para crear uno bastan qué, contraparte y fecha.
- "Quién entrega" viene en "Lo entregamos nosotros"; el responsable, en el de la obra; la contraparte, en la del último entregable.
- El origen no se pregunta: sale de dónde se crea.
- Desde un oficio, el formulario viene lleno.
- La entrega se liga desde la comunicación ("Es la entrega de") o por radicado con sugerencias (`<datalist>`, sin JavaScript).
- Lo demás va plegado en "Más opciones".

**3. Series materializadas.** Una serie (semanal, mensual o cada N días) crea de una vez sus ocurrencias futuras, hasta 60 y antes de 24 meses, corridas al día hábil con los festivos de C1 sin salir del rango pedido. Cada ocurrencia guarda su **lugar** en la regla (`series_index`, único por serie). Editar la serie empareja cada lugar con su fecha nueva: una ocurrencia conservada (cambiada a mano al editarla o reprogramarla, entregada o cerrada) ocupa su lugar y no se recicla; una libre toma la fecha de su lugar o se anula si su lugar ya no está en el futuro; solo los lugares sin ninguna ocurrencia reciben una nueva. Cambiar el responsable no cuenta como cambio a mano. (Corregido en la revisión de código: la primera versión repartía las libres desde la primera fecha y duplicaba obligaciones.)

**4. El cronograma de obra solo informa.** La tarea ligada muestra su fin y avisa si el entregable vence después o si la tarea se retiró. Nunca mueve la fecha.

**5. Una sola regla de seguimiento.** "Mis pendientes", el contador y la lista de todas las obras suman los entregables con la regla de C4a (`followup_rules.section_of`). Un entregable que debemos se sigue como una entrante; en SQL, `followup_queries._Kind` cambia la columna de fecha y el sentido. El contador sigue siendo una consulta: los entregables entran como `COUNT(*)` de una subconsulta. La lista mezclada se pagina con un `UNION ALL` de llaves.

**6. La matriz de permisos no cambia.** Crear y ligar es `create` (Gestor y Colaborador); editar, `update`; cerrar sin entrega, anular, desligar y editar o cancelar una serie, `schedule` (solo el Gestor). Todo con el rol de cada obra (ADR-0047).

**Reprogramar** (decisión del usuario del 2026-12-26, sobre el plan): lo hace el Gestor de la obra (`schedule`) y también el **responsable efectivo** del entregable cuando es Colaborador en esa obra (`update`), solo en los suyos. Es una política propia, `policies.can_reschedule_deliverable`, que recibe el responsable ya resuelto (quien perdió el acceso no cuenta). Sigue pidiendo motivo, queda en la auditoría, conserva `baseline_due_on`, respeta el tope de 10 años y rechaza un formulario viejo. Consulta nunca reprograma, y ser Gestor en otra obra no da nada en esta.

Un Colaborador puede tomar un entregable libre (C4a), reprogramarlo y soltarlo: es coherente con esta decisión, porque mientras lo tiene es su responsable. Cada paso queda en la auditoría del entregable (responsable, reprogramación con el motivo y la fecha anterior), así que el Gestor ve quién movió qué. Se dejó así a propósito en la revisión de código (M2).

## Consecuencias

- "Mis pendientes" hace una consulta agregada más y, por sección, una más con filas; siguen siendo constantes.
- Una serie de 24 entregas son 24 filas: cambiar la regla no deja "fantasmas", pero puede anular ocurrencias libres.
- El `CHECK` de 10 años es de 3653 días; el servicio usa años de calendario.
- Revertir la `0042` borra los entregables (solo tablas nuevas).

## Alternativas descartadas

- **RRULE completa o feed ICS:** más de lo que pide el uso diario.
- **Fechas virtuales de la serie (sin filas):** cada ocurrencia necesita su responsable, su entrega y su historial.
- **Mover la fecha con el cronograma:** la fecha es un compromiso con la contraparte; el cronograma solo avisa.
- **Secciones aparte para los entregables en "Mis pendientes":** dos reglas que mantener y dos listas que revisar.

## Referencias

- Spec `plans/2026-12-26-correspondencia-c4b-entregables-design.md`; plan `plans/2026-12-26-correspondencia-c4b-entregables-plan.md` (⚑D1–⚑D32 y "Recorridos de uso").
