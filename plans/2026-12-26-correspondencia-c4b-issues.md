# Correspondencia C4b: borradores de issues

Spec: `plans/2026-12-26-correspondencia-c4b-entregables-design.md`. ADR: [ADR-0049](../docs/adr/0049-entregables-de-correspondencia.md). Los aplica el controlador con el PR.

## Issues nuevos (`known-issue`)

### 1. Correspondencia: los entregables no tienen flujo de revisión

**Qué pasa.** Un entregable queda "entregado" al ligar el radicado; no hay "aprobado" ni "devuelto con correcciones".
**Por qué se dejó así.** Fuera del alcance de la spec (submittals).
**Cómo se nota.** Una devolución de la interventoría se ve como otra comunicación, no en el estado del entregable.
**Qué haría falta.** Estados de revisión y la fecha de respuesta de la contraparte.

### 2. Correspondencia: editar una serie puede dejar dos entregas para el mismo periodo

**Qué pasa.** Si una ocurrencia se cambió a mano y se edita la serie, la ocurrencia queda como estaba y la regla nueva puede crear otra para el mismo mes.
**Por qué se dejó así.** La spec pide no tocar lo cambiado a mano; adivinar "el mismo periodo" es frágil.
**Cómo se nota.** El mensaje dice cuántas no se tocaron; el Gestor anula la que sobre.
**Qué haría falta.** Ligar cada ocurrencia a su periodo de la regla.

### 3. Correspondencia: una serie llega a 60 entregas o 24 meses

**Qué pasa.** Un contrato más largo necesita otra serie después.
**Por qué se dejó así.** Spec 1.3: así no se crean cientos de filas de una vez.
**Cómo se nota.** La vista previa y el mensaje lo dicen.
**Qué haría falta.** "Extender la serie" desde su detalle.

### 4. Correspondencia: volver a una versión anterior a la 0042 borra los entregables

**Qué pasa.** Revertir la migración borra las cuatro tablas.
**Por qué se dejó así.** Son tablas nuevas; la versión anterior no las usa.
**Cómo se nota.** Solo en una marcha atrás de la base de datos.
**Qué haría falta.** Desplegar la versión anterior **sin** revertir la migración (es compatible).

## Quitado del borrador del plan

El borrador 4 del plan («reprogramar es solo del Gestor») ya no aplica: el usuario decidió el 2026-12-26 que el responsable efectivo que es Colaborador en la obra también reprograma los suyos (`policies.can_reschedule_deliverable`; ADR-0049, decisión 6; anexo de la spec).
