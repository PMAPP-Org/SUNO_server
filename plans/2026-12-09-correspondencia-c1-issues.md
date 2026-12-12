# Correspondencia C1: borradores de issues de limitaciones conocidas

Para crear a mano en GitHub con la etiqueta `known-issue`. Cada uno enlaza a [ADR-0044](../docs/adr/0044-registro-de-correspondencia.md). Spec: `plans/2026-12-09-correspondencia-c1-registro-design.md`; plan: `plans/2026-12-09-correspondencia-c1-registro-plan.md`.

---

## 1. Correspondencia: sin avisos por correo hasta C4

**Qué pasa.** SUNO no avisa cuando una comunicación está por vencer o ya venció, ni a quien debe responder ni a quien espera la respuesta.

**Por qué se dejó así.** Los avisos son de la pieza C4 (cronograma de entregables y avisos), según el orden C1 → C2 → C3 → C4 acordado (spec, "Piezas del módulo" y "Fuera de alcance").

**Cómo se nota.** Los vencimientos solo se ven al abrir la pestaña "Correspondencia" de la obra (tarjetas "Debemos responder", "Nos deben" y "Vencen en 7 días") o el directorio.

**Qué haría falta.** En C4: tarea periódica que recorra las pendientes que vencen pronto y las vencidas, con destinatarios por obra y por rol, y preferencias de aviso.

Referencia: ADR-0044.

---

## 2. Correspondencia: los `.msg` no se analizan

**Qué pasa.** Un `.msg` de Outlook se acepta como original (firma OLE), pero SUNO no lee su remitente, destinatarios, asunto, fecha ni anexos.

**Por qué se dejó así.** El formato `.msg` es binario (OLE/CFB) y la biblioteca estándar no lo lee; agregar un analizador es una dependencia nueva. La spec (§3.5) y la decisión ⚑D10 del plan lo dejan como original sin extracción.

**Cómo se nota.** Al subir un `.msg`, el formulario de "Nueva comunicación" llega vacío y se llena a mano; los anexos que trae el `.msg` no aparecen como soportes aparte.

**Qué haría falta.** Un analizador de `.msg` (por ejemplo `extract-msg` u `olefile`) con los mismos límites y la misma regla de no pintar HTML; o exportar el correo como `.eml` desde Outlook. Con C3 (Microsoft Graph) el correo llega en MIME y este caso se reduce.

Referencia: ADR-0044.

---

## 3. Correspondencia: un festivo nuevo creado por ley exige un cambio de código

**Qué pasa.** Los festivos de Colombia se calculan en `server/suno/correspondence/holidays.py` con las reglas de la Ley 51 de 1983. Un festivo nuevo o un cambio de la ley no se puede cargar desde la web.

**Por qué se dejó así.** La spec (§2.1) pide un módulo puro y sin dependencias, probado contra los calendarios oficiales de 2025 a 2027.

**Cómo se nota.** Los plazos en días hábiles que crucen ese día vencerían un día antes de lo debido.

**Qué haría falta.** Cambiar `holidays.py` con su prueba y desplegar; o, si se vuelve frecuente, una tabla de excepciones por organización que se sume a las reglas.

Referencia: ADR-0044.

---

## 4. Correspondencia: sin vista de la organización con todas las comunicaciones

**Qué pasa.** No hay una página que liste las comunicaciones de todas las obras a la vez.

**Por qué se dejó así.** C1 pone cada comunicación en una obra, con los permisos de la obra (spec, decisión 2). La vista de la organización quedó fuera del alcance (spec §8).

**Cómo se nota.** Para ver todo, hay que entrar a la pestaña de cada obra; la única vista transversal es la ficha de cada entidad en el directorio (sus comunicaciones en las obras que el usuario ve, las 200 más recientes, ⚑D18).

**Qué haría falta.** Una página de la organización con el registro filtrado por obra, respetando el alcance por proyecto de la sección, y su tablero agregado.

Referencia: ADR-0044.

---

## 5. Correspondencia: el radicado usa el año de la radicación

**Qué pasa.** El año del radicado es el de la fecha en que se registra en SUNO, no el de la fecha del documento ni el de la fecha de recibo.

**Por qué se dejó así.** El radicado sigue el orden de registro en SUNO (⚑D6 del plan); el número que le dio la otra parte se guarda en "Referencia externa".

**Cómo se nota.** La correspondencia vieja que se carga hoy (por ejemplo, de 2025) recibe números de 2026 (`OB-1-E-2026-0007`), aunque su fecha de recibo sea de otro año.

**Qué haría falta.** Si se necesita cargar históricos con su año, un modo de "carga histórica" con consecutivo propio por año de recibo, o un campo de radicado anterior.

Referencia: ADR-0044.

---

## 6. Correspondencia: lo subido y no radicado se pierde a las 24 h

**Qué pasa.** Si se sube un archivo en "Nueva comunicación" y no se radica, el archivo se borra del almacén a las 24 horas, y el formulario deja de servir a la hora (vence el token).

**Por qué se dejó así.** La carga es en dos pasos con un token firmado de 1 h y sin fila `Blob` hasta radicar (⚑D8); así lo abandonado lo recoge el GC de subidas sin confirmar de ADR-0007, sin tablas de borradores.

**Cómo se nota.** Volver al día siguiente a un formulario abierto da el aviso de que el formulario venció y hay que subir el archivo otra vez.

**Qué haría falta.** Borradores de radicación (una tabla con el archivo ya registrado y los datos del formulario), con su propia limpieza.

Referencia: ADR-0044.
