# Correspondencia C4a: cambios y borradores de issues

Spec: `plans/2026-12-18-correspondencia-c4a-seguimiento-design.md`. ADR: [ADR-0047](../docs/adr/0047-seguimiento-de-correspondencia-dentro-de-suno.md). Los aplica el controlador con el PR.

## Issues que ya existen

- **#160** → título "Correspondencia: los avisos son dentro de SUNO, no por correo". Comentario: "Decisión del usuario del 2026-12-18: SUNO hace seguimiento, no envía correos. Los avisos son la página «Mis pendientes» y el contador del menú (ADR-0047). Se cierra con el PR de C4a." Cerrar con el PR.
- **#163** → título "Correspondencia: sin tablero agregado de la organización". Comentario: "C4a agregó la lista de todas las obras con filtros y Excel (`/plataforma/correspondencia/pendientes/todas/`, con «Todas» para las cerradas). Falta el tablero agregado." Queda abierto.

## Issues nuevos (`known-issue`)

### 1. Correspondencia: quien no entra a SUNO no se entera de un vencimiento

**Qué pasa.** No hay aviso fuera de SUNO: ni correo, ni push, ni SMS.
**Por qué se dejó así.** Decisión del usuario (ADR-0047, decisión 1).
**Cómo se nota.** El responsable que no abre SUNO no ve "Mis pendientes" ni el contador; el Gestor ve la escalada a los 3 días hábiles de atraso.
**Qué haría falta.** Reabrir la decisión; por ejemplo, un aviso en la app móvil.

### 2. Correspondencia: un solo responsable por comunicación

**Qué pasa.** No se pueden asignar dos personas, ni un cargo o rol.
**Por qué se dejó así.** Un responsable del momento por ítem es la práctica de referencia; varios quedaron fuera del alcance.
**Cómo se nota.** En vacaciones hay que reasignar a mano, una por una.
**Qué haría falta.** Reasignación en lote o un suplente por persona.

### 3. Correspondencia: al perder el acceso, sus comunicaciones no se reasignan

**Qué pasa.** Lo asignado a quien perdió el acceso pasa a "Sin responsable"; nadie recibe un aviso y, si recupera el acceso, vuelve a ser suyo.
**Por qué se dejó así.** El campo no se borra para no cambiar el historial ni atar la gestión de accesos a este módulo (spec 1.1).
**Cómo se nota.** Crece la sección "Sin responsable", que no suma al contador.
**Qué haría falta.** Un paso en "Usuarios y accesos" que ofrezca reasignar antes de revocar.

### 4. Correspondencia: los umbrales del seguimiento son iguales para todas las obras

**Qué pasa.** La anticipación, el escalamiento y el tope de las antiguas son de la organización.
**Por qué se dejó así.** La spec los pone en la organización; nadie ha pedido otros por obra.
**Cómo se nota.** Una obra con plazos muy cortos no puede pedir más anticipación.
**Qué haría falta.** Los mismos campos, opcionales, en `ProjectCorrespondenceSettings`.

### 5. Correspondencia: volver a una versión anterior a la 0040 pierde responsables y prórrogas

**Qué pasa.** Revertir la migración 0040 borra las columnas y las dos tablas de configuración. Si después se vuelve a aplicar, «Petición de documentos e información» y «Consulta» quedan **sin** la marca de la Ley 1755 (sus prórrogas no tendrían tope) hasta marcarlas a mano en «Tipos de comunicación»; «Derecho de petición» sí se marca de nuevo.
**Por qué se dejó así.** La versión anterior no las conoce; la fecha límite prorrogada sí se conserva. Los dos tipos no se marcan por su nombre porque no se distinguen de uno creado por la organización.
**Cómo se nota.** Solo en una marcha atrás de la base de datos.
**Qué haría falta.** Desplegar la versión anterior **sin** revertir la migración (es compatible) o reconstruirlas desde la auditoría.

### 6. Correspondencia: el registro de la obra en el teléfono esconde el estado y el responsable

**Qué pasa.** A 390 px la tabla del registro de la obra se desplaza hacia el lado y solo se ven radicado, fecha, sentido y tipo. Ya pasaba con el estado en C1; C4a agrega el responsable.
**Por qué se dejó así.** C4a convirtió en fichas la tabla de «Mis pendientes» y la de la lista de la organización; el registro es una tabla de C1 y quedó fuera de la pieza.
**Cómo se nota.** En el teléfono hay que deslizar la tabla para ver qué está vencido.
**Qué haría falta.** Usar el mismo patrón (`co-followup` en `projects.css`) en `list.html`.

### 7. Web: en el teléfono, el foco del teclado pasa por el menú lateral cerrado

**Qué pasa.** Por debajo de 768 px el menú se esconde moviéndolo fuera de la pantalla, pero sus enlaces siguen recibiendo el foco: hay que pulsar Tab entre 9 y 15 veces sin ver dónde está el foco antes de llegar a «Abrir navegación».
**Por qué se dejó así.** Es del menú común de todas las páginas, anterior a C4a; se encontró al revisar el foco en «Mis pendientes».
**Cómo se nota.** Con teclado o lector de pantalla en una ventana angosta. «Saltar al contenido» lo evita.
**Qué haría falta.** `visibility: hidden` en `.sidebar` cerrada (y visible con `.open`) en `web.css`.
