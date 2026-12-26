# Correspondencia, pieza C4a: responsables y seguimiento de vencimientos dentro de SUNO

Fecha: 2026-12-18. Repo: `SUNO_server` (una PR, web). La app móvil no cambia.

## Contexto

C1 (ADR-0044) creó el registro con radicado, plazos y estados derivados. C2 (ADR-0045) y C3 (ADR-0046) radican correos de forma automática. Falta la parte de la petición original que dice "control sobre solicitudes respondidas y no atendidas" y "control de cronograma de entregables, respuestas y solicitudes".

Hoy el estado de cada comunicación se ve en el tablero de **una** obra. Nadie responde por una comunicación en particular y no hay una vista de lo que vence en todas las obras.

C4 se partió en dos PR, por decisión del usuario del 2026-12-18:

| Pieza | Alcance |
|---|---|
| **C4a** (esta) | Responsable por comunicación, página "Mis pendientes" de la organización, contador en el menú, escalamiento a Gestores y prórroga de la Ley 1755. |
| C4b | Cronograma de entregables (contractuales y derivados de un oficio, cumplidos con un radicado), series simples, enlace opcional a una tarea del cronograma de obra, lista, calendario mensual y Excel. Se suma a "Mis pendientes". |

### Lo que hace la industria

Investigado el 2026-12-18. Las fuentes están al final.

- **Hay un responsable del momento por ítem.** Procore lo llama *Ball in Court*. Aconex le recuerda al responsable y, aparte, a quien envió.
- **Las alertas se agrupan y se limitan.**
  - Procore, Aconex y Autodesk Construction Cloud juntan los vencimientos en un resumen diario por persona.
  - Procore deja de recordar a los 45 días de atraso.
  - Aquí el resumen es una **página**, no un correo (decisión 1).
- **Los términos colombianos los fija la Ley 1755 de 2015, art. 14:**
  - 15 días para peticiones en general;
  - 10 días para solicitudes de documentos e información;
  - 30 días para consultas.
  - Si no se puede responder a tiempo, se informa el motivo y el nuevo plazo, que no puede pasar del doble del inicial.
- **Las unidades de correspondencia deben tener alertas de seguimiento a los tiempos de respuesta.** Lo exigía el Acuerdo AGN 060 de 2001, derogado por el Acuerdo 001 de 2024. Se conserva como buena práctica.

## Decisiones tomadas

Las aprobó el usuario el 2026-12-18.

| # | Tema | Decisión |
|---|---|---|
| 1 | Correo | **SUNO no envía correos** de ningún tipo: ni correspondencia ni recordatorios. Todo el seguimiento se hace dentro de SUNO. Por eso C4 no configura SMTP, remitente ni DNS. |
| 2 | Forma de la alerta | Hay una página "Mis pendientes" que hace de resumen diario, y un contador en el menú lateral. La asignación se ve en esa página. |
| 3 | División | C4a primero y C4b después, en dos PR. |
| 4 | Entregables (C4b) | Son contractuales o se crean desde un oficio, y se cumplen siempre con un radicado. |

Las decisiones de diseño de esta spec siguen la práctica de la industria: el responsable por comunicación con uno por defecto por obra, la anticipación de 3 días hábiles, el escalamiento a los 3 días hábiles, el tope de 30 días hábiles y la prórroga. El usuario aprobó el resumen el 2026-12-18.

## 1. Modelo de datos

Todo va en una sola migración nueva de `core`, reversible, con `db_default` en los campos nuevos (ADR-0025).

### 1.1 Responsable de la comunicación

Campo nuevo en `Communication`:

| Campo | Tipo | Notas |
|---|---|---|
| `assignee` | FK `AppUser`, nula, `PROTECT`, `related_name="+"` | Responde por la comunicación. En lo que **debemos**, prepara la respuesta. En lo que **nos deben**, hace el seguimiento a la contraparte. |
| `assigned_at` | DateTime nulo | Se llena al asignar. |

Reglas:

- Solo se le puede asignar la comunicación a un usuario **activo** de la misma organización que **pueda leer la correspondencia de esa obra**. Se valida con su concesión de `CORRESPONDENCE` y su alcance por proyecto.
- Asignar cualquier comunicación, incluso una informativa, es útil para el seguimiento. Pero las secciones de vencimiento solo muestran las que requieren respuesta.
- Al anular una comunicación se conserva el responsable, que solo sale de las listas.
- **Si el responsable pierde el acceso** (usuario inactivo, concesión revocada o alcance sin la obra), la comunicación se trata como **sin responsable** en las vistas. El campo no se borra, así que el historial no cambia. Esto evita un trabajo de limpieza al revocar accesos.

### 1.2 Responsable por defecto de la obra

Modelo nuevo `ProjectCorrespondenceSettings` (`OrgScopedModel`), uno por obra:

| Campo | Tipo | Notas |
|---|---|---|
| `project` | OneToOne `Project`, `PROTECT` | |
| `default_assignee` | FK `AppUser`, nula, `PROTECT` | Se usa con las mismas reglas que `assignee`. |
| `updated_at`, `updated_by` | | |

Este responsable se usa en tres casos:

- **Al radicar a mano,** el formulario lo propone como valor inicial y el usuario puede cambiarlo o dejarlo vacío.
- **En la ingesta automática de C2 y C3,** la comunicación radicada toma este responsable si cumple las reglas al momento de radicar. Si no las cumple, queda sin responsable.
- **Al pasar un correo de "Por clasificar" a una obra,** lo propone igual que el radicado manual.

Va en un modelo aparte, y no como campo de `Project`, para no tocar un modelo compartido por todos los módulos. Así C4b puede sumar ahí su configuración de entregables.

### 1.3 Configuración de seguimiento de la organización

Modelo nuevo `CorrespondenceSettings` (`OrgScopedModel`), uno por organización. Se crea solo la primera vez que se guarda. Si no existe, se usan los valores por defecto.

| Campo | Defecto | Rango | Significado |
|---|---|---|---|
| `lead_business_days` | 3 | 1–15 | "Vence pronto": la fecha límite cae entre mañana y hoy + N días hábiles. |
| `escalate_after_business_days` | 3 | 1–30 | Las vencidas con N o más días hábiles de atraso se muestran también a los Gestores de la obra. |
| `stale_after_business_days` | 30 | 10–120 | Con N o más días hábiles de atraso, el ítem sale de las secciones y se cuenta en un renglón aparte (§3.2). |

Hay constraints `CHECK` en la base de datos para los rangos y para `stale > escalate`.

### 1.4 Prórroga

Campos nuevos en `Communication`:

| Campo | Tipo | Notas |
|---|---|---|
| `original_due_on` | Date nula | La fecha límite antes de la **primera** prórroga. Nunca se sobrescribe. |
| `extended_at` | DateTime nulo | Fecha de la última prórroga. |
| `extended_by` | FK `AppUser` nula | |
| `extension_reason` | Char(500), vacío por defecto | Motivo de la última prórroga. Las anteriores quedan en la auditoría. |
| `extension_notice` | FK `Communication` nula, `PROTECT` | Opcional: la saliente con que se informó la prórroga a la contraparte. Debe ser de la misma obra, saliente y no anulada. |

Hay constraints `CHECK` en la base de datos:

- `extended_at` no nulo implica `original_due_on` no nulo y un motivo de al menos 10 caracteres;
- `original_due_on` no nulo implica `requires_response`.

Reglas:

- **Quién puede prorrogar:** solo lo que **debemos** (entrantes) con respuesta requerida, en estado pendiente o vencida. Lo que nos deben no se prorroga: si la contraparte avisa un nuevo plazo, se edita la fecha límite como en C1.
- **Tope del doble:** el nuevo plazo no puede pasar de `received_on` + 2 × los días del plazo original, contados con el mismo tipo de día. Aplica si el tipo de la comunicación está marcado como **"sujeto a la Ley 1755"** (§1.5). Para los demás tipos la prórroga es libre, pero siempre lleva motivo.
- **Desde qué plazo se cuenta:** el original es el que resolvió `resolve_term` al radicar, es decir, el que aplica hoy a la obra, el tipo y la entidad. Si alguien editó la fecha límite a mano antes de prorrogar, el tope se calcula igual desde el plazo resuelto, no desde la fecha editada.
- **Prórrogas sucesivas:** se permiten, todas dentro del mismo tope del doble y siempre contra `original_due_on`.
- **Cierre:** el estado derivado no cambia. Una respuesta posterior a `original_due_on` pero dentro del nuevo plazo cuenta como **respondida a tiempo**, porque la fecha que vale es `response_due_on`. El detalle muestra "Prorrogada (antes vencía el …)".
- **Editar la fecha límite** en el formulario de C1 sigue funcionando y no toca los campos de prórroga.

### 1.5 Tipo sujeto a la Ley 1755

Campo nuevo en `CommunicationType`: `statutory_petition` (bool, por defecto `false`, `db_default=False`), con la etiqueta "Sujeto a los términos de la Ley 1755".

La migración lo pone en `true` para el tipo sembrado **"Derecho de petición"** de cada organización, identificado por su nombre exacto, sin tocar los demás. Las organizaciones nuevas lo siembran así.

Se siembran dos tipos nuevos para organizaciones nuevas y, en la migración, para las existentes solo si no tienen ya un tipo con ese nombre:

- "Petición de documentos e información": requiere respuesta, 10 días hábiles, Ley 1755;
- "Consulta": requiere respuesta, 30 días hábiles, Ley 1755.

## 2. Servicios

En `correspondence/services.py` o en un módulo nuevo `correspondence/followup.py`. Todos usan `scoped_qs`, `transaction.atomic`, `audit.record` y el orden de bloqueo proyecto → comunicación.

| Servicio | Efecto | Auditoría |
|---|---|---|
| `assign(ctx, communication, user \| None)` | Asigna o quita el responsable y valida §1.1. Es un no-op si no cambia. | `communication.assigned` con `from` y `to` (ids). |
| `extend(ctx, communication, new_due_on, reason, notice=None)` | Prórroga según §1.4. | `communication.extended` con la fecha anterior, la nueva, la original, el motivo y el aviso. |
| `set_project_settings(ctx, project, default_assignee)` | | `correspondence_project_settings.changed` |
| `set_org_settings(ctx, ...)` | | `correspondence_settings.changed` |

**Permisos (matriz `CORRESPONDENCE`, sin capacidades nuevas):**

| Acción | Quién |
|---|---|
| Asignar o reasignar | Gestor (capacidad `ASSIGN`), y también el Colaborador cuando la comunicación no tiene responsable o el responsable es él mismo. El Colaborador no le quita la comunicación a otro. |
| Prorrogar | Gestor. |
| Responsable por defecto de la obra | Gestor con alcance sobre la obra. |
| Configuración de la organización | Gestor con alcance de **toda la organización**. |
| Consulta | Ve el responsable y "Mis pendientes" de sus obras, sin acciones. |

El plan debe verificar con `core/access.py` que el Colaborador puede tener una capacidad que cubra "tomar" la comunicación. Si no la tiene, debe proponer la opción mínima marcada ⚑ sin cambiar la matriz de otros roles.

## 3. "Mis pendientes"

### 3.1 Qué es

Página de la organización en `/correspondencia/pendientes/`, dentro de la URL de Correspondencia de la organización. El ítem "Correspondencia" del menú lateral pasa a abrir esta página en lugar del directorio. El directorio, los tipos y "Por clasificar" quedan como pestañas de la misma sección.

Muestra las comunicaciones de **todas las obras que el usuario puede ver** en `CORRESPONDENCE`, con `requires_response`, sin anular y en estado `pending` u `overdue`. El estado se calcula en SQL con `queries.with_state`.

Lo que entra ahí es la definición de **pendiente** de C4a.

### 3.2 Secciones

Las secciones salen en este orden y cada comunicación aparece en una sola, la primera que le aplique:

1. **Vencidas a tu cargo:** el responsable soy yo y el estado es `overdue`.
2. **Vencen hoy a tu cargo.**
3. **Vencen pronto a tu cargo:** dentro de `lead_business_days`.
4. **Sin responsable:**
   - para el Gestor, todas las de sus obras, vencidas o que vencen pronto;
   - para el Colaborador, las mismas de sus obras, con el botón "Tomarla" (§2);
   - Consulta no ve esta sección.
5. **Escaladas** (solo Gestor): de otro responsable, con `escalate_after_business_days` o más días hábiles de atraso, en obras donde soy Gestor.
6. **Nos deben y está vencido, a tu cargo:** lo saliente vencido que me toca seguir. Para el Gestor incluye también lo saliente vencido sin responsable.

Reglas comunes:

- Lo que lleva `stale_after_business_days` o más días hábiles de atraso sale de todas las secciones y se resume en un renglón: "N vencidas hace más de 30 días hábiles", con un enlace a la lista filtrada (§3.3).
- Una sección vacía no se muestra. Si todas están vacías, la página dice "No tienes pendientes de correspondencia" y muestra la fecha de hoy.
- Cada sección se ordena por fecha límite ascendente y luego por radicado, con un máximo de 50 filas y un enlace "Ver todas" a la lista filtrada.

Columnas de cada fila:

- radicado, como enlace al detalle;
- obra;
- sentido de la obligación (debemos o nos deben);
- asunto, recortado a 120 caracteres;
- contraparte;
- fecha límite;
- semáforo con texto (§3.4);
- responsable, en las secciones 4 a 6.

La marca "Prorrogada" se muestra si aplica.

### 3.3 Lista filtrable

Debajo de las secciones, o en `/correspondencia/pendientes/todas/`, va la lista completa de pendientes de las obras visibles. Filtros (guardados en la URL, sin JavaScript):

- obra;
- responsable: yo, sin responsable, una persona;
- sentido de la obligación;
- estado: pendiente, vence pronto, vencida, vencida hace más de N;
- entidad;
- rango de fecha límite.

Tiene paginación y exportación a Excel con la convención de C1 (`correspondence/export.py`), con columnas de responsable y prórroga.

Esta vista cierra el issue #163 ("sin vista de la organización con todas las comunicaciones") **para las pendientes**. Si el plan considera que #163 pide también las cerradas, puede agregar un filtro "Todas" con el mismo código o dejar el resto anotado en el issue.

### 3.4 Semáforo

Función única `followup_signal(state, due_on, today, settings)` que devuelve un código y un texto. La usan "Mis pendientes", el registro de la obra y el detalle.

| Código | Cuándo | Texto |
|---|---|---|
| `overdue` | vencida | "Vencida hace N días hábiles" |
| `today` | `due_on == hoy` | "Vence hoy" |
| `soon` | entre mañana y hoy + `lead_business_days` días hábiles | "Vence en N días hábiles" |
| `ok` | pendiente, más adelante | "Vence el dd/mm/aaaa" |

Los días hábiles se cuentan con el calendario de festivos de C1 (`correspondence/holidays.py`), aunque el plazo de la comunicación sea en días calendario. El texto lleva siempre el número de días, así que el color nunca es la única señal. Los colores usan los tokens de estado del sistema de diseño.

"Hoy" es la fecha local de `America/Bogota`, como en C1.

## 4. Contador en el menú lateral

El ítem "Correspondencia" del menú muestra un contador cuando el usuario tiene **vencidas o que vencen hoy a su cargo**, con la suma de las secciones 1 y 2. Si es Gestor, suma también las **escaladas**. Lo sin responsable no suma, para que el número no se vuelva ruido permanente.

Detalles:

- El número tiene una etiqueta accesible, por ejemplo "3 pendientes urgentes", y muestra "99+" desde 100.
- El contador se calcula en `platform_navigation(ctx)`, que ya arma la navegación de todas las páginas. Es una sola consulta agregada, limitada a las obras visibles, y se calcula solo si el usuario tiene la sección `CORRESPONDENCE`.
- Hay una prueba de rendimiento que cuenta las consultas, como en las pruebas de rendimiento existentes, para asegurar que agrega a lo sumo una consulta por página.
- Si el cálculo falla, el menú se muestra sin contador y se registra la excepción. El fallo nunca rompe la página.

## 5. Cambios en las pantallas de C1, C2 y C3

1. **Formulario "Nueva comunicación" y edición:** tiene el campo "Responsable", con una lista de los usuarios válidos según §1.1, ordenada por nombre. Al crear, propone el responsable por defecto de la obra.
2. **Detalle de la comunicación:**
   - muestra el responsable con la acción "Asignar" o "Tomarla" según §2;
   - lleva el semáforo;
   - si hubo prórroga, muestra el bloque "Prorrogada" con la fecha original, el motivo y el aviso enlazado;
   - tiene la acción "Prorrogar" para el Gestor, con nueva fecha, motivo y aviso opcional, que muestra el tope calculado cuando aplica la Ley 1755.
3. **Registro de la obra:** gana la columna "Responsable", el filtro por responsable (yo, sin responsable, una persona) y el semáforo en la columna de estado.
4. **Correspondencia de la obra:** gana una sección "Configuración", visible solo para el Gestor, con el responsable por defecto. Va junto a "Plazos de la obra".
5. **Organización:** se agrega una pestaña "Seguimiento" con los tres valores de §1.3, editable por el Gestor de toda la organización.
6. **Tipos de comunicación:** el formulario gana la casilla "Sujeto a los términos de la Ley 1755" y la lista la muestra.
7. **Ingesta automática (C2 y C3):** asigna el responsable por defecto (§1.2) en el mismo `transaction.atomic` en que radica y deja el responsable en la auditoría de radicación.

## 6. Pruebas

1. **Modelo y migración:**
   - constraints `CHECK` de §1.3 y §1.4;
   - que la migración marque solo "Derecho de petición" y siembre los dos tipos nuevos sin duplicar;
   - la migración revertida y aplicada de nuevo (patrón de ADR-0025).
2. **Asignación:**
   - usuario de otra organización, inactivo o sin acceso a la obra, que debe ser rechazado;
   - el Colaborador toma una comunicación sin responsable, pero no se la quita a otro;
   - un no-op no audita;
   - la auditoría lleva `from` y `to`.
3. **Responsable que pierde el acceso:** se muestra como sin responsable en "Mis pendientes" y en el contador.
4. **Prórroga:**
   - tope del doble en hábiles y en calendario, con festivos;
   - prórrogas sucesivas;
   - tipo no sujeto a la Ley 1755, donde la prórroga es libre pero con motivo;
   - lo que nos deben no se prorroga;
   - comunicación anulada o respondida rechazada;
   - aviso de otra obra o entrante rechazado;
   - respuesta entre la fecha original y la nueva, que da a tiempo;
   - prórroga después de una edición manual de la fecha límite.
5. **Secciones de "Mis pendientes":**
   - una comunicación en cada sección, más los casos borde: vence hoy, el último día de "pronto", el día exacto de escalamiento, el día exacto del tope de 30 y fines de semana y festivos;
   - que cada comunicación salga en una sola sección;
   - que el alcance por proyecto oculte las obras sin acceso;
   - la vista de un Consulta;
   - la regla de la §3.2 implementada en Python y en SQL debe dar lo mismo (patrón de C1).
6. **Semáforo:** una tabla de casos con fechas fijas.
7. **Contador:** el número correcto, ninguna consulta si no tiene la sección, a lo sumo una consulta por página, "99+" desde 100 y que un fallo no rompa la página.
8. **Ingesta:** C2 y C3 radican con el responsable por defecto. Un responsable por defecto sin acceso deja la comunicación sin responsable.
9. **Permisos:** la matriz de §2 para cada acción, con pruebas de que IDOR por id de otra organización u obra devuelve 404.
10. **Vistas:** se ven bien a 1440 px y a 390 px (revisión visual), sin JavaScript nuevo.
11. **Rendimiento:** "Mis pendientes" con 5000 comunicaciones en 20 obras, con `ANALYZE` antes de medir (lección de #170) y un número de consultas constante.

## 7. Documentación

- ADR nuevo con el responsable, el seguimiento dentro de SUNO sin correo (decisión 1), la prórroga de la Ley 1755 y el contador en el menú.
- Actualizar `docs/arquitectura` (C4 y stack, según la regla de documentación).
- Actualizar el issue #160: cambiar el título a "los avisos son dentro de SUNO, no por correo" y cerrarlo con el PR, explicando la decisión 1.
- Actualizar el issue #163 según la §3.3.
- Abrir issues de limitaciones conocidas para lo que quede fuera.
- Agregar una fila del grupo de revisión en `docs/bugs/historial.md`, sección 2.

## Fuera de alcance

- Cualquier correo saliente: avisos, resúmenes o notificaciones (decisión 1).
- Avisos *push*, en la app móvil o por SMS.
- Entregables y cronograma: van en C4b.
- Varios responsables por comunicación, o responsable por rol.
- Reasignación automática cuando un responsable pierde el acceso. Solo se muestra como sin responsable.
- Prórroga de lo que nos deben.
- Horarios por organización: se usa una sola zona horaria, `America/Bogota`.

## Fuentes

- Procore: [ajustes de submittals (recordatorio de vencido, tope de 45 días)](https://v2.support.procore.com/product-manuals/submittals-project/tutorials/configure-settings-submittals-tool), [avisos de flujos (resumen a las 7 AM)](https://pl-pl.support.procore.com/faq/when-are-email-notifications-sent-from-workflows).
- Aconex: [avisos automáticos de vencidos](https://help.aconex.com/tasks/receive-automatic-email-notifications-for-overdue-tasks/).
- Autodesk Construction Cloud: [ajustes de avisos (resumen diario)](https://help.autodesk.com/cloudhelp/ENU/Docs-Admin/files/project-administration/Admin_Notifications.html).
- [Ley 1755 de 2015, art. 14 (Función Pública)](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=65334).
- [Acuerdo AGN 060 de 2001](https://www.funcionpublica.gov.co/eva/gestornormativo/norma_pdf.php?i=10551) y [Acuerdo AGN 001 de 2024](https://cancilleria.gov.co/normograma/compilacion/docs/acuerdo_archivo_0001_2024.htm).

## Anexo: decisiones del plan (tal como quedaron)

Las ⚑ son las del [plan](2026-12-18-correspondencia-c4a-seguimiento-plan.md). **En negrita**, las que corrigen o interpretan esta spec.

| # | Tema | Decisión |
|---|---|---|
| D1 | Código | `followup_rules`, `assignees`, `followup`, `followup_queries` y `followup_views`; sin JavaScript. |
| **D2** | **Tomar una comunicación (corrige §2)** | El Colaborador ya tenía `ASSIGN`. Reasignar pide además `REVIEW` (solo el Gestor). La matriz no cambia. |
| **D3** | **Quién es asignable (precisa §1.1)** | Activo, miembro, con Correspondencia **y** Proyectos sobre la obra. |
| D4 | Firmas | Los servicios reciben el proyecto y el id, como C1. |
| D5 | Capacidades | Prorrogar y configurar: `SCHEDULE`. «Sin responsable»: `ASSIGN`. «Escaladas»: `ASSIGN` y `REVIEW`. |
| **D6** | **Secciones (interpreta §3.2)** | 1 a 5 son lo que debemos; 6, lo que nos deben. El contador solo cuenta lo que debemos. |
| D7 | Días hábiles en SQL | Los umbrales se convierten en fechas de corte; una prueba compara SQL y Python. |
| D8 | Contador | Una sola consulta: la configuración elige la fecha en un arreglo. |
| D9 | Fallas del contador | Punto de guardado y `logger.exception`; el menú sale sin número. |
| D10 | Consultas de «Mis pendientes» | Constantes: configuración, totales y una por sección no vacía. |
| **D11** | **Antiguas (precisa §3.2)** | «N o más» días hábiles, solo de mis secciones, con el mismo número en la lista. |
| D12 | Lista y Excel | Filtro `seccion`; se exportan solo las obras con `EXPORT`. |
| D13 | #163 | «Todas (también cerradas)»; el tablero agregado sigue abierto. |
| D14 | Prórroga | Posterior a la fecha actual, no anterior a hoy; el aviso se escribe por radicado. |
| **D15** | **Tope por encima de 120 días (corrige §1.4)** | `doubled_due_date`, hasta 240 días; si el plazo ya no trae días, el doble de la distancia en días calendario. |
| D16 | `CHECK` del motivo | Quedó con `Length(...) >= 10`, como pedía la spec. |
| D17 | Quitar «requiere respuesta» | Se rechaza si la comunicación está prorrogada. |
| D18 | Migración | `0041_correspondence_followup`; la reversa no borra los tipos sembrados. |
| D19 | Semáforo con 0 días hábiles | «Venció el …» o «Vence el …». |
| D20 | Contador accesible | Número con `aria-hidden` y texto `sr-only`. |
| **D21** | **Pestaña «Seguimiento» (interpreta §5.5)** | En la subnavegación de Correspondencia, no en «Organización». |
| D22 | Responsable al editar | Solo se aplica si el campo cambió; fijo para el Colaborador si es de otro. |
| D23 | Anuladas | No se asignan; conservan el responsable. |
| D24 | Historial | Guarda ids y nombres del momento. |
| D25 | Índice | Parcial, `communication_open_due_idx`. |
| D26 | «Tomarla» | Vuelve a «Mis pendientes» con una lista blanca. |
| D27 | Siembra | Tipos nuevos aparte de los de C1. |
| D28 | Ingesta | En `filing_data`, común a IMAP y Graph. |

Cambios durante la ejecución, fuera del plan:

- **«Tomarla» va en la celda «Responsable»,** sin columna «Acción», y las columnas de «Mis pendientes» son más angostas: a 1440 px el botón quedaba fuera de la pantalla.
- **A 767 px o menos, cada fila de «Mis pendientes» y de la lista es una ficha:** con la tabla desplazada no se veía el estado.
- **Con la prórroga en el tope,** el detalle lo dice y no muestra el formulario, que el servicio rechazaría siempre.
- **Más de 10 años de atraso:** el semáforo dice «Venció el …» sin contar días. Con un año mal escrito (`0026`) el calendario de festivos no alcanza y una sola fila dejaba con error toda la lista.

Cambios tras la revisión de código:

- **Edición con un formulario viejo (precisa D22):** si la fecha límite o el responsable cambiaron mientras alguien editaba, no se guarda nada y se muestran los valores actuales, aunque el usuario no hubiera tocado esos campos.
- **Máximo de la fecha límite:** 10 años desde el recibo o envío, al radicar, editar y prorrogar. Una fila anterior fuera de ese rango se abre y se corrige.
- **Tomar y soltar (precisa §2 y D26):** son acciones aparte de reasignar. Si otra persona ya la tiene, un mensaje dice quién, también al Gestor.
- **Filtro «Responsable» de la lista (§3.3):** solo las personas que pueden ser responsables en alguna obra visible.
- **Ingesta (§5.7):** si el responsable por defecto deja de ser válido justo al radicar, se radica sin responsable.
- **Tope de la Ley 1755 al editar (§1.4):** pasar del tope con una edición manual no se bloquea; al guardar sale una advertencia.
- **Semáforo en el registro de la obra (§3.4 y §5.3):** lo que no está por vencer dice «Pendiente», porque la fecha límite está en la columna de al lado. En el detalle, en «Mis pendientes» y en la lista sigue «Vence el dd/mm/aaaa».

Cambios al pasar encima de la PR #222 (roles por proyecto, ADR-0047), el 2026-12-26:

- **⚑D29 (interpreta §2 y §3.2):** el rol puede ser distinto en cada obra. Se elige la lectura más restrictiva. «Sin responsable» muestra solo las obras donde la persona puede tomarlas. «Escaladas», y para el Gestor lo que nos deben sin responsable, solo las obras donde es Gestora. El contador suma las escaladas igual. Reasignar, prorrogar y exportar ya preguntaban por la obra. La configuración de la organización sigue pidiendo el rol de Gestor en toda la organización.
- La migración pasa a ser la `0041_correspondence_followup` y el ADR el 0048: la 0040 y el ADR-0047 son de #222.
