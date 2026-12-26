# ADR-0048: Seguimiento de la correspondencia dentro de SUNO, con responsable y sin correos

- **Estado:** Aceptada (amplía [ADR-0044](0044-registro-de-correspondencia.md); reemplaza su previsión de "avisos por correo" en C4)
- **Fecha:** 2026-12-18

## Contexto

C1 registra las comunicaciones y deriva su estado; C2 y C3 radican el correo solas. Nadie respondía por una comunicación en particular y lo que vence solo se veía entrando a cada obra. ADR-0044 preveía avisos por correo en C4.

## Decisión

**1. SUNO no envía correos**, ni correspondencia ni recordatorios (decisión del usuario del 2026-12-18). El aviso es una página, "Mis pendientes", y un contador en el menú lateral. No hay SMTP, remitente ni DNS que configurar.

**2. Cada comunicación tiene a lo sumo un responsable** (`Communication.assignee`), con uno por defecto por obra (`ProjectCorrespondenceSettings`) que se propone al radicar a mano y se asigna solo en la ingesta de correo (`mail_ingest.filing_data`, común a IMAP y Microsoft Graph). Es asignable quien está activo y tiene Correspondencia y Proyectos sobre la obra (`correspondence/assignees.py`). Quien pierde el acceso se lee como "sin responsable"; el campo no se borra.

**3. La matriz de permisos no cambia.** El Colaborador ya tenía `assign` (ligar respuestas): con esa capacidad toma una comunicación sin responsable o suelta la suya. Reasignar pide además `review`, y prorrogar y configurar piden `schedule`: solo el Gestor.

**4. Los umbrales en días hábiles se convierten en fechas de corte.** La regla de las secciones está en Python (`followup_rules.section_of`) y en SQL (`followup_queries.section_filters`), con una prueba que comprueba que coinciden, como el estado de C1. El contador se calcula en `platform_navigation` con una sola consulta: la configuración entra como subconsulta que elige la fecha de corte en un arreglo calculado en Python. Si falla, el menú sale sin número.

**5. Prórroga según el art. 14 de la Ley 1755 de 2015.** Los tipos marcados como sujetos a la ley no pasan del doble del plazo inicial, contado con el plazo que resuelve la obra y no con una fecha editada a mano. `response_due_on` pasa a la nueva fecha (el estado derivado no cambia) y `original_due_on` guarda la primera. El tope es estricto en la prórroga. Al editar la fecha límite a mano es solo una advertencia («La fecha límite pasa del tope de la Ley 1755»): la edición corrige errores de captura y puede hacerla un Colaborador, y bloquearla impediría guardar una fecha que la contraparte sí aceptó. Toda fecha límite tiene un máximo de 10 años desde el recibo o envío.

**6. Nada se pisa sin avisar.** «Tomarla» solo vale si la comunicación no tiene responsable o ya es propia, también para el Gestor; quitársela a otro es reasignar. El formulario de edición lleva la fecha límite y el responsable que mostró: si cambiaron mientras tanto, no guarda y pide revisarlos. Esos valores vienen del navegador, así que solo detectan cambios; los permisos se deciden con la fila bloqueada.

**7. El rol de cada obra (desde [ADR-0047](0047-rol-por-proyecto-en-los-accesos.md)).** Una persona puede ser Gestora en una obra y Colaboradora en otra. Reasignar, prorrogar, tomar, exportar y el responsable por defecto preguntan por la obra, así que siguen al rol de cada una. «Sin responsable», «Escaladas» y lo que nos deben sin responsable solo muestran filas de las obras donde la persona puede tomarlas o es Gestora (`followup_queries.unassigned_reach` y `escalated_reach`, con las mismas políticas). El contador hace lo mismo. Quién puede ser responsable no cambia: basta tener la sección en la obra, con cualquier rol. La configuración de la organización sigue pidiendo ser Gestor de toda la organización.

## Consecuencias

- Quien no entra a SUNO no se entera de un vencimiento. Es una consecuencia aceptada de la decisión 1.
- Cada página del servidor hace una consulta más para los usuarios con la sección.
- Las antiguas (30 días hábiles por defecto) salen de las secciones y del contador, para que el número no se vuelva ruido; quedan en un renglón con su lista.
- C4b (entregables) se suma a "Mis pendientes" y a la configuración de la obra.

## Alternativas descartadas

- **Resumen diario por correo** (Procore, Aconex, Autodesk): descartado por el usuario.
- **Una capacidad nueva para "tomar":** cambiaba la matriz y la restricción de la BD para un caso que `assign` ya cubre.
- **Tabla calendario en PostgreSQL** para contar días hábiles: una pieza más que mantener al día con los festivos de `holidays.py`.
- **Limpiar el responsable al revocar un acceso:** cambiaba el historial y ataba la gestión de accesos a este módulo.

## Referencias

- Spec `plans/2026-12-18-correspondencia-c4a-seguimiento-design.md`; plan `plans/2026-12-18-correspondencia-c4a-seguimiento-plan.md` (⚑D1–⚑D28).
- [Ley 1755 de 2015, art. 14](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=65334).
