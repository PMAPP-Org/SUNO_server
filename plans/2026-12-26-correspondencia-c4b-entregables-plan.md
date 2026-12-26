# Correspondencia — Pieza C4b (cronograma de entregables): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que cada obra lleve el registro de lo que hay que **entregar** en una fecha, sea por contrato o porque lo pidió un oficio. Cada entregable se cumple siempre con un radicado de la misma obra y puede repetirse en series simples. Se ve en "Mis pendientes", en el contador del menú, en una lista con Excel y en un calendario mensual. Todo dentro de SUNO, sin correos y con los caminos comunes cortos (condición del usuario al aprobar la spec: «mientras mantengas sencillo su uso»).

**Architecture:** Una migración `core` (`0042_correspondence_deliverables`, después de la `0041_correspondence_followup` de C4a) agrega cuatro tablas nuevas: `deliverable`, `deliverable_submission`, `deliverable_series` y `deliverable_counter`. En `server/suno/correspondence/` van:
- las reglas puras (`deliverable_rules.py`: estado, sentido para el seguimiento y fechas de las series);
- los servicios (`deliverables.py` para un entregable y sus entregas, `deliverable_series.py` para las series);
- las consultas (`deliverable_queries.py`: estado en SQL, abiertos y registro filtrable) y el calendario (`deliverable_calendar.py`);
- la web (`deliverable_forms.py`, `deliverable_views.py` y plantillas nuevas).

"Mis pendientes", la lista de todas las obras y el contador de C4a (`followup_queries.py`) suman los entregables con la **misma** regla de secciones, generalizada por la columna de fecha y el sentido.

**Tech Stack:** Django 5.2, PostgreSQL 16, plantillas de Django sin JavaScript (ADR-0020), `unittest`/`django.test` corridos con pytest en Docker. **Sin dependencias nuevas.**

**Spec:** `plans/2026-12-26-correspondencia-c4b-entregables-design.md` (aprobada el 2026-12-26 con la condición «mientras mantengas sencillo su uso»). Plan de referencia de formato: `plans/2026-12-18-correspondencia-c4a-seguimiento-plan.md`.

**Rama y worktree:** `feat/correspondencia-entregables` en `C:\Users\gabri\APP\wt-server-c4b`, basada en `origin/master` (v0.27.0, con C4a, #234).
- La última migración es `0041_correspondence_followup`; la de C4b es la `0042`.
- El último ADR es el 0048; el de C4b es el 0049.
- Todos los comandos se corren desde la raíz del worktree. Sin push ni PR.

---

## Decisiones del plan (⚑ para revisar)

La spec fija qué se hace; estas decisiones fijan cómo. En el cuerpo del plan aparecen como ⚑D1…⚑D32. Las marcas significan:
- **(simplifica):** cumple la condición del usuario, porque quita pasos o campos del uso diario.
- **(corrige la spec):** cambia algo que la spec da por hecho y que el código contradice o que agrega fricción.
- **(interpreta la spec):** elige entre dos lecturas posibles.

| # | Tema | Lo que hace el plan | Por qué | Alternativa descartada |
|---|---|---|---|---|
| D1 | Dónde vive el código | Puro en `deliverable_rules.py`; servicios en `deliverables.py` (entregable y entregas) y `deliverable_series.py`; consultas en `deliverable_queries.py`; calendario en `deliverable_calendar.py`; formularios en `deliverable_forms.py`; vistas en `deliverable_views.py`. Modelos en `core/models/correspondence.py`. "Mis pendientes" y el contador siguen en `followup_queries.py`. Sin JavaScript. | Un archivo por responsabilidad, como C4a; `services.py` (945 líneas) y `views.py` (1041) no crecen más. | Todo en `services.py` y `views.py`. |
| D2 | Políticas | Tres nuevas en `core/policies.py`, por obra y con el rol de cada obra (#222):<br>• `can_create_deliverable` (`create`): crear entregables y series y ligar entregas. Gestor y Colaborador.<br>• `can_update_deliverable` (`update`): editar. Gestor y Colaborador.<br>• `can_manage_deliverables` (`schedule`): reprogramar, cerrar sin entrega, anular, desligar y editar o cancelar una serie. Solo el Gestor.<br>Tomar, soltar y reasignar usan las de C4a (`can_take_correspondence`, `can_reassign_correspondence`). Ver usa `can_read_correspondence` y exportar, `can_export_correspondence`. La matriz no cambia. | Es la matriz de la spec (§2), con nombres que se leen bien en las plantillas. Las cinco acciones del Gestor son del mismo rol, así que basta una capacidad; `schedule` es la de los plazos de la obra. | Una política por acción (seis nuevas): más nombres sin cambiar quién puede. |
| D3 | **Sentido del entregable (simplifica)** | Los valores son los de la spec (`OUT`: debemos entregar; `IN`: nos deben entregar), con etiquetas propias en `DeliverableDirection`: "Lo entregamos nosotros" y "Nos lo entregan". Por defecto, "Lo entregamos nosotros". | "Saliente" y "Entrante" son palabras de la correspondencia, no de un entregable. | Reusar `Direction` ("Entrante" y "Saliente"). |
| D4 | **Origen (simplifica)** | El usuario nunca elige el origen. Es contractual si se crea desde la pestaña "Entregables" y "pedido en un oficio" si se crea con "Crear entregable" en una comunicación. El `CHECK` exige que sea coherente en los dos sentidos: hay oficio si y solo si el origen es `request`. | Es un campo menos en el formulario, y no puede quedar un "pedido" sin oficio ni un "contractual" con oficio. | Un desplegable "Origen". |
| D5 | **Formulario corto (simplifica)** | Tres campos obligatorios: "Qué hay que entregar", "Contraparte" y "Fecha de entrega".<br>"Quién entrega" y "Responsable" vienen con su valor por defecto: el responsable es el de la obra (C4a). La contraparte por defecto es la del último entregable de la obra.<br>Lo demás va plegado en `<details>` "Más opciones", sin JavaScript: descripción, referencia del contrato, tipo de comunicación y tarea del cronograma. | La mayoría de las obras entregan a una sola interventoría. | Todos los campos a la vista. |
| D6 | Desde el oficio (spec §2, `create_from_communication`) **(interpreta la spec)** | "Crear entregable" abre el mismo formulario ya lleno:<br>• título: el asunto del oficio;<br>• contraparte: la remitente de una entrante o el destinatario principal de una saliente;<br>• sentido: el contrario al del oficio;<br>• fecha: la fecha límite del oficio, si la tiene;<br>• responsable: el efectivo del oficio, si quien crea puede elegirlo; si no, el de la obra.<br>Basta revisar y guardar. | Lo que nos piden en una entrante lo entregamos nosotros. | Pedir todo de nuevo. |
| D7 | **Ligar la entrega por dos caminos (simplifica; amplía la spec)** | Los dos llaman al mismo servicio:<br>1) En el entregable, el campo "Radicado de la entrega" sugiere las últimas 30 comunicaciones del sentido que sirve, con `<datalist>` (HTML, sin JS). El servidor resuelve por radicado, como "Ligar respuesta" de C1.<br>2) En la comunicación, "Es la entrega de" ofrece los entregables abiertos del mismo sentido, primero el que vence antes. | Lo natural es marcarlo al radicar el informe, y SUNO lleva al detalle de la comunicación recién radicada. | Solo escribir el radicado a mano en el entregable. |
| D8 | Doble envío | "Nuevo entregable" y "Nueva serie" llevan un `nonce` de un solo uso, que se gasta en `CommunicationFormToken` igual que al radicar en C1. | Un doble clic en "Crear las 24 entregas" crearía 48. | Sin protección. |
| D9 | Consecutivo `ENT-NNNN` (spec §1.1, riesgo 4) | `DeliverableCounter` tiene una fila por obra (`UNIQUE (project)`) y se toma con `select_for_update` justo después del bloqueo del proyecto.<br>Una serie toma todos sus números de una vez. Pasado el 9999, el código crece a 5 dígitos.<br>Si la transacción se deshace, el contador también vuelve atrás: no hay huecos. | Es el patrón del radicado de C1 (`CorrespondenceCounter`). | `MAX(code) + 1`, sin contador. |
| D10 | Estado y entregas (spec §1.2 y §1.4, riesgo 3) | `first_submitted_on` es el `received_on` de la primera entrega no anulada, ordenada por esa fecha. Se calcula en Python (`current_state`) y en SQL (`with_deliverable_state`, una subconsulta), con una prueba de que coinciden.<br>Se puede ligar una entrega a un entregable **ya entregado** (una parcial y luego la completa), pero no a uno cerrado sin entrega ni a uno anulado. "Cerrar sin entrega" solo se hace sobre uno pendiente o vencido. | Es la tabla de la spec. Si se liga una entrega a uno cerrado, el estado se contradice. | Ligar a cualquiera. |
| D11 | Reprogramar | Solo un entregable pendiente o vencido. La nueva fecha es distinta de la actual, no es anterior a hoy y no pasa de 10 años desde la fecha inicial. Lleva la fecha que mostró la página (⚑D26). | Es lo mismo que la prórroga de C4a, salvo que aquí también se puede adelantar. | Solo hacia adelante. |
| D12 | Tope de 10 años (spec §1.1) | El `CHECK` es `due_on <= baseline_due_on + 3653 días`, con un intervalo de PostgreSQL. Se comprobó que se serializa y que rechaza el día 3654.<br>El servicio usa `latest_due`, que cuenta años de calendario y es más estricto, así que el `CHECK` solo respalda. | Un `CHECK` no conoce años de calendario. | Sin `CHECK`. |
| D13 | **Series sencillas (simplifica; corrige la spec)** | • El día del mes (mensual) y el día de la semana (semanal) salen de la "Primera entrega".<br>• En "Más opciones" quedan "el último día de cada mes", "un número de entregas" en vez de "Hasta" y qué hacer si la fecha cae en un día no hábil (por defecto, el día hábil siguiente). La serie guarda el día efectivo.<br>• Las series son siempre contractuales, sin oficio. La spec pone `origin` en la plantilla, pero un oficio que pide algo recurrente es raro y su radicado cabe en "Referencia".<br>• "Número de entregas" va de 1 a 60. El aviso de tope solo sale con "Hasta". | El caso común, "informe mensual el día 5 hasta el fin del contrato", queda en cinco campos. | `day_of_month` y `weekday` a la vista. |
| D14 | Fechas de una serie (riesgo 5) | • Un día 29, 30 o 31 que el mes no tiene pasa al último día del mes (en año bisiesto, al 29 de febrero).<br>• Las fechas van desde la primera hasta antes de los 24 meses, con 60 como máximo.<br>• Después se corren con los festivos de C1.<br>• Dos fechas que caen en el mismo día hábil quedan en una sola (pasa con "cada 1 día" y un fin de semana).<br>`series_dates` es pura; sus casos se comprobaron en Docker al escribir el plan. | Es lo que hace un calendario de obra. | Rechazar un día 31. |
| D15 | Editar una serie (spec §1.3) **(corregida en la revisión de código, I1)** | • Cada ocurrencia guarda su **lugar** en la regla (`series_index`, `UNIQUE (series, series_index)`).<br>• Al editar, el lugar *i* de la regla nueva se empareja con la ocurrencia de lugar *i*.<br>• Una conservada (cambiada a mano, entregada con una comunicación no anulada o cerrada) ocupa su lugar y no se recicla.<br>• Una libre futura recibe la plantilla y la fecha de su lugar (su fecha inicial pasa a ser esa); si su lugar ya no existe o quedó en el pasado, se anula con "La serie cambió".<br>• Solo un lugar sin ninguna ocurrencia, ni anulada, y con fecha futura recibe una nueva.<br>• Lo pasado no se toca. El mensaje dice cuántas se conservaron.<br>• Un formulario viejo se detecta con el `updated_at` de la serie (⚑D26). | Cambiar solo el título no mueve ni crea nada, y ningún día queda con dos ocurrencias de la serie. La versión anterior repartía las libres desde la primera fecha y duplicaba obligaciones. | Reciclar las libres en orden: duplica cuando hay conservadas. |
| D16 | Cancelar una serie | Anula las ocurrencias futuras abiertas, con el motivo. La serie guarda `cancelled_at`, `cancelled_by` y `cancel_reason`, campos que la spec no lista. Una serie cancelada no se edita. | Hay que mostrar que se canceló y por qué. | Solo anular las ocurrencias. |
| D17 | `detached` (spec §1.3) **(corregida en la revisión de código)** | Se marca al reprogramar, editar y ligar una entrega. Cambiar el responsable (tomar, soltar o asignar) **no** la marca: la ocurrencia sigue la serie y conserva a quien la tomó; el responsable nuevo de la serie solo pasa a las que seguían al anterior. Solo en ocurrencias de una serie. | Tomar una ocurrencia no es cambiar la obligación. | Marcar también al cambiar el responsable (la spec lo lista): una serie con responsables repartidos ya no se podía editar. |
| D18 | "Mis pendientes" (spec §3.6, riesgo 1) | La regla de secciones no cambia (`followup_rules.section_of`). Un entregable `OUT` se sigue como una entrante (algo que debemos) y uno `IN`, como una saliente (`as_followup_direction`).<br>`section_filters` se generaliza con la columna de fecha y el sentido (`_Kind`); las comunicaciones siguen con la misma condición.<br>Las pruebas de equivalencia Python/SQL se hacen por clase y con roles distintos por obra (Gestor en A, Colaborador en B), y comprueban también que cada fila cae en una sola sección. | Con una sola regla, "Sin responsable", "Escaladas", lo que nos deben y el alcance por obra aplican igual (spec). | Secciones aparte para los entregables. |
| D19 | Consultas de "Mis pendientes" | Una para la configuración y una agregada por clase con el total de cada sección y de las antiguas. Por cada sección no vacía, una consulta con filas por clase (`LIMIT 50`). Las filas se mezclan en Python por fecha y número. Son a lo sumo 15: las mismas con 50 que con 10 000 filas. | Extiende ⚑D10 de C4a sin un `UNION` de modelos distintos. | Una consulta con todas las filas. |
| D20 | **Contador en una sola consulta (spec §3.7, riesgo 2) (interpreta la spec)** | La consulta de fuera es la de C4a: las comunicaciones urgentes. Los entregables urgentes entran como `COUNT(*)` de una subconsulta (`SubqueryCount`) en el mismo `aggregate`: `COUNT(comunicaciones) + COALESCE((SELECT COUNT(*) FROM (entregables)), 0)`.<br>Se comprobó en Docker al escribir el plan: da el número correcto y devuelve fila aunque no haya comunicaciones. Sigue en el punto de guardado de `navigation` (⚑D9 de C4a). | Es "una consulta con una subconsulta por clase" sin tocar la parte de C4a. | Dos consultas. |
| D21 | Lista de todas las obras (spec §3.8) | Filtro "Clase" (`clase=respuestas` o `entregables`; vacío, las dos).<br>La paginación va sobre un `UNION ALL` de llaves (clase, id, fecha, número), ordenado por fecha y número. Luego se traen las 50 filas de la página, con una consulta por clase.<br>Se comprobó en Docker que `Paginator` cuenta y corta bien el `UNION`. | Es una sola lista ordenada por fecha, como pide la spec. | Paginar cada clase por separado. |
| D22 | **Filtro "Sentido" de esa lista (interpreta la spec)** | Pasa a decir "Debemos" y "Nos deben". En la URL los valores siguen siendo `IN` y `OUT`: en las comunicaciones significan lo mismo que en C4a, y en los entregables se invierten. | "Entrante" no dice nada de un entregable. Con los mismos valores, los enlaces guardados no se rompen. | Un filtro nuevo "obligación". |
| D23 | Excel de pendientes | La columna `clase` va al inicio y `radicado` pasa a `numero` (radicado o `ENT-NNNN`). En un entregable, `fecha_limite_original` es la fecha inicial, si cambió. | Las dos clases en el mismo libro, como pide la spec. | Dos hojas. |
| D24 | Semáforo en masculino | `followup_signal(..., masculine=True)` dice "Vencido hace…" para un entregable. Lo demás no cambia. | "Vencida" se refiere a la comunicación. | Dejar el mismo texto. |
| D25 | **Calendario (simplifica)** | • Muestra solo lo abierto, lo que todavía vence: entregables y fechas límite de respuesta de las comunicaciones abiertas. Lo entregado o cerrado se ve en la lista.<br>• La semana va de lunes a domingo, y el mes se elige con `?mes=AAAA-MM`; un valor que no se entiende da el mes de hoy.<br>• Si un día tiene más de 4, "+N más" lleva a la lista de todas las obras filtrada por la obra y ese día, que ya trae las dos clases.<br>• En el teléfono es una lista de los días que tienen algo. | El calendario responde "qué vence". | Mostrar todo, también lo entregado. |
| D26 | Formularios viejos (riesgo 6, patrón del I1 de C4a) | • "Editar" lleva lo que mostró de cada campo editable, y se compara con lo actual con la fila bloqueada. Los textos se comparan con los saltos de línea normalizados, porque el navegador manda `\r\n`. Si algo cambió, no guarda: pone lo actual en lo que el usuario no tocó y conserva lo que escribió.<br>• "Reprogramar" lleva la fecha que mostró.<br>• "Editar serie" lleva el `updated_at` de la serie.<br>• "Crear las N entregas" lleva la huella de lo que se vio en la vista previa; si se cambió algo después, vuelve a mostrar las fechas.<br>Esos valores vienen del navegador: solo detectan cambios, no dan permisos. | Nada se pisa sin avisar (ADR-0048, decisión 6). | `updated_at` en todo, que da falsos conflictos al tomar o ligar. |
| D27 | Tarea del cronograma (spec, decisión 4) | La lista ofrece las tareas vigentes que no son resumen, en el orden del Project, más la actual aunque se haya retirado. Se rechaza una tarea de otra obra.<br>El detalle avisa si el entregable vence después del fin de la tarea o si la tarea ya no está en el cronograma (`retired_in`). Nunca mueve `due_on`. | Es lo que pide la spec. | — |
| D28 | **Contraparte editable (simplifica; amplía la spec)** | "Editar" deja cambiar también la contraparte; la spec (§2) solo nombra título, descripción, referencia, tipo y tarea. El sentido no se edita, porque las entregas ligadas dependen de él. | Equivocarse de interventoría no debería obligar a anular y crear otro. | Lo literal de la spec. |
| D29 | En la comunicación | Una sección "Entregables" con los que pide y los que cumple, el botón "Crear entregable" y "Es la entrega de" (⚑D7).<br>El historial de la comunicación muestra cuándo se creó o se ligó un entregable desde ella: la auditoría lleva `communication`, como en C1. | Spec §3.5. | — |
| D30 | Exportar entregables | Código de auditoría nuevo, `deliverable.exported`. Exportan los mismos que en C1: Gestor y Consulta (`can_export_correspondence`). | Igual que el registro de C1. | Reusar `communication.exported`. |
| D31 | Migración (spec §1, ADR-0025) | `0042_correspondence_deliverables` solo crea tablas, así que la versión anterior no ve nada distinto. Llevan `db_default` los campos con valor por defecto (`detached`, `business_day_adjust`, `cancel_reason` y los textos vacíos). La reversa borra las tablas. | Es reversible y se puede aplicar con la versión anterior corriendo. | — |
| D32 | Rendimiento (spec §4.9, riesgo 7) | 5000 comunicaciones y 5000 entregables en 20 obras, con `ANALYZE` de las tablas nuevas. "Mis pendientes" en 1 s (2 s con `CI=true`) y el contador en 0,1 s (0,2 s). Con dos filas por sección y clase, las mismas consultas. | Lo pide la spec, con la holgura del CI de C4a. | — |

---

## Convenciones del repositorio que hay que respetar

- **Pruebas:** con `unittest`/`django.test` (las corre pytest). Las que tocan BD usan `suno/core/tests/dbsupport.py` (`setUpModule = setup_test_database`, `tearDownModule = teardown_test_database`, `skip_without_db`).
- **Consultas:** **ningún módulo de producción usa `Model.objects` ni `_default_manager`**; siempre `scoped_qs(ctx, Model)`. Las migraciones y las pruebas sí pueden.
- **Escrituras:** toda escritura lleva `audit.record(...)` dentro de `transaction.atomic()`. El orden de bloqueo (ADR-0035) es:
  1. proyecto (`materials.common.lock_project`);
  2. `nonce`;
  3. contador;
  4. entregable (`deliverables.locked_deliverable`; las ocurrencias de una serie, por `due_on` y `code`);
  5. comunicación (`services.locked_communication`).

  Las políticas se revisan **antes** de los `FOR UPDATE`.
- **Código:** nada de `assert` en producción (bandit B101) ni `import xml.etree`. Ruff a 100 columnas. mypy corre sin el plugin de Django: los miembros de `TextChoices` que van a un `str` se envuelven con `str(...)`.
- **Políticas:** `core/policies.py` es el único lugar donde se decide quién puede qué. Cada política nueva va en `__all__`, con su `check_*` y en el registro de `core/tests/test_policies.py`. Las políticas no hacen I/O.
- **Semgrep:** no leer `request.POST` después de `form.is_valid()` (se lee antes o se usa `cleaned_data`). Los `href` empiezan por `{% url %}`; con filtros, `{% url '…' %}?{{ query }}`.
- **CodeQL:** nada de `except: pass` sin comentario. No importar `unittest` con `import` y `from` a la vez en el mismo archivo: las pruebas usan `import unittest` y `from unittest import mock`, como las de C4a.
- **Plantillas:**
  - En los formularios POST, el `{% csrf_token %}` va a 10 líneas o menos del `</form>` (`core/tests/test_templates_csrf.py`). Ningún `|safe`.
  - Las opciones avanzadas van en `<details><summary>Más opciones</summary>…</details>`, sin JavaScript.
- **Idioma:** comentarios y textos de interfaz en español; identificadores en inglés.
  - Los textos de interfaz, en lenguaje de obra: "Qué hay que entregar", "Fecha de entrega", "Lo entregamos nosotros", "Radicado de la entrega".
  - Sin "entregable contractual", "detached", "origen" ni "serie materializada".
- **Commits:** en español, estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Sin correos:** SUNO no envía correos (decisión 1 de la spec). Ningún módulo nuevo importa `send_mail`, `EmailMessage` ni `smtplib`.
- Ninguna función de producción se llama `test_*`.
- **Antes de cada commit** (`LINT`):

  ```bash
  SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "ruff format suno config && ruff check --fix suno config && ruff check suno config && mypy . --config-file pyproject.toml"
  ```

  Expected: `All checks passed!` y `Success: no issues found`.
- Nunca `git init`/`git config` ni git a través de contenedores. No hay Python local: todo corre en Docker.
- **Qué verificó el plan:**
  - El código **no** se ensambló ni se corrió completo contra el repositorio al escribirlo: la tarea pedía solo el plan.
  - Sí se comprobaron en Docker (Django 5.2.20 y PostgreSQL 16, red `suno-c4b-net`), con pruebas temporales que luego se borraron:
    - la agregada del contador con `SubqueryCount` (⚑D20), también sin filas fuera;
    - el `UNION ALL` paginado de la lista (⚑D21);
    - el `CHECK` con el intervalo de 3653 días (⚑D12);
    - **todos** los casos de `series_dates` de la Task 1 (días 29 a 31, año bisiesto, festivos de 2027, topes), que pasaron con el código de esa tarea.
  - El resto de las fechas de las pruebas se calcularon a mano con el calendario de C1. Si una prueba falla, revisar primero la fecha esperada con `due_date`/`business_days_between` en un `manage.py shell` y luego el código.

## Cómo correr las pruebas

```bash
# Desde C:/Users/gabri/APP/wt-server-c4b, con Docker Desktop arrancado (el contenedor trabaja en server/)
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_deliverable_rules.py   # un archivo
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh suno/correspondence suno/core/tests                    # paquetes
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh                                                        # suite completa (~20 min)
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --down                                                 # al terminar
```

En el resto del plan, `RUN` abrevia `SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh`; escríbelo completo en cada comando, porque cada shell es nueva. `LINT` abrevia el comando de ruff y mypy de las convenciones.

**Fechas de las pruebas.** Como en C1 y C4a, `timezone.localdate()` se fija en **2026-03-20 (viernes)** (`factories.TODAY`). El lunes 23/03 es festivo (San José). Con la configuración por defecto (3, 3, 30):
- "vence pronto" llega hasta el jueves 26/03/2026;
- es "escalada" si vence hasta el martes 17/03/2026;
- es "antigua" si vence hasta el domingo 08/02/2026.

Las series puras usan 2027, con estos festivos:
- 1 de enero (viernes) y 11 de enero (Reyes, lunes);
- 22 de marzo (San José, lunes);
- 25 y 26 de marzo (Jueves y Viernes Santo; Pascua el 28/03);
- 1 de mayo (sábado).

**El mundo de prueba** es el `corr_world` de C1 (`correspondence/tests/factories.py`):
- la organización y sus usuarios: `admin` (Gestor de toda la organización), `contributor` (Colaborador) y `viewer` (Consulta);
- las obras `project` y `other_project`;
- los tipos `oficio` (10 días hábiles) e `informe`;
- la entidad `supervisor` (Interventoría XYZ) con su contacto `ana`, y la entidad `supplier`.

Para crear filas rápido, C4a dejó `followup_factories.comm`; la Task 2 agrega `deliverable_factories.item` y `letter`.

---

## Recorridos de uso (condición del usuario)

Para cada camino común se cuentan los clics y los campos que hay que escribir o elegir, desde la página de partida, y se revisan con el criterio de la condición: caminos cortos y obvios, pocos campos obligatorios y valores por defecto razonables. La Task 19 los recorre de verdad a 1440 y 390 px.

### R1. Crear un entregable (contractual)

| Paso | Dónde | Qué hace la persona |
|---|---|---|
| 1 | Correspondencia de la obra | Clic en la pestaña **"Entregables"**. |
| 2 | Entregables | Clic en **"Nuevo entregable"**. |
| 3 | Formulario | Escribe **"Qué hay que entregar"** (p. ej. "Informe mensual de avance de marzo"). |
| 4 | Formulario | Revisa la **"Contraparte"**, que ya trae la del último entregable de la obra (⚑D5). |
| 5 | Formulario | Elige la **"Fecha de entrega"**. |
| 6 | Formulario | Clic en **"Guardar"**. SUNO muestra el detalle con el código `ENT-0007`. |

**Total:** 3 clics y 2 o 3 campos. "Quién entrega" viene en "Lo entregamos nosotros" y el responsable es el de la obra.

**Revisión:** lo obligatorio es solo lo que la persona sabe: qué y cuándo. La referencia del contrato, el tipo y la tarea quedan plegados en "Más opciones", y el origen no se pregunta (⚑D4). Sin el atajo de la contraparte serían 3 campos.

### R2. Crearlo desde un oficio

| Paso | Dónde | Qué hace la persona |
|---|---|---|
| 1 | Detalle del oficio (entrante) | Clic en **"Crear entregable"**. |
| 2 | Formulario lleno | Revisa el título (el asunto), la contraparte (la remitente), "Lo entregamos nosotros", la fecha (la fecha límite del oficio) y el responsable (el del oficio). |
| 3 | Formulario | Cambia la fecha si el oficio pide otra ("a más tardar el día X"). |
| 4 | Formulario | Clic en **"Guardar"**. |

**Total:** 2 clics y 0 o 1 campo.

**Revisión:** es el camino más corto y no hay que copiar nada. La nota "Pedido en OB-1-E-2026-0012" en el formulario dice de dónde sale, y el entregable queda en la sección "Entregables" del oficio.

### R3. Ligar el radicado que lo cumple

**Camino A, al radicar la entrega (el más común):**

| Paso | Dónde | Qué hace la persona |
|---|---|---|
| 1 | Nueva comunicación | Radica la saliente con el informe, como siempre. SUNO lleva al detalle. |
| 2 | Detalle, sección "Entregables" | En **"Es la entrega de"** elige el entregable. Salen los abiertos del mismo sentido, primero el que vence antes. |
| 3 | Detalle | Clic en **"Marcar como entregado"**. |

**Camino B, desde el entregable:**

| Paso | Dónde | Qué hace la persona |
|---|---|---|
| 1 | Detalle del entregable | Escribe el radicado en **"Radicado de la entrega"**; el navegador sugiere los últimos 30 del sentido que sirve. |
| 2 | Detalle | Clic en **"Ligar entrega"**. |

**Total:** 1 elección y 1 clic, en los dos caminos, después de radicar.

**Revisión:** no hay que recordar ni copiar el radicado. Un sentido incoherente (una entrante para algo que entregamos) no aparece en las listas, y si se escribe, el servidor lo rechaza con un mensaje.

### R4. Ver qué vence

| Camino | Clics | Qué ve |
|---|---|---|
| Contador del menú → **"Mis pendientes"** | 1 | Respuestas y entregables mezclados en las mismas secciones, por fecha, con la columna "Clase" y el semáforo en texto. |
| Obra → **"Entregables"** | 1 | La lista ya filtrada en "Abiertos" (pendientes y vencidos), ordenada por fecha y con el semáforo. |
| Obra → Entregables → **"Calendario"** | 2 | El mes, con los entregables y las fechas límite de respuesta; "+N más" si un día tiene más de 4. |

**Revisión:** el filtro por defecto de la lista ya responde la pregunta, sin tocar nada. Los filtros que se usan poco (origen, serie, sentido y contraparte) van plegados en "Más filtros".

### R5. Crear una serie (secundario)

| Paso | Dónde | Qué hace la persona |
|---|---|---|
| 1 | Entregables | Clic en **"Nueva serie"**. |
| 2 | Formulario | Escribe "Qué hay que entregar", revisa la contraparte, deja "Cada **1** **mes**", elige la "Primera entrega" (p. ej. 05/01/2027) y "Hasta" (el fin del contrato). |
| 3 | Formulario | Clic en **"Ver fechas"**. |
| 4 | Vista previa | Revisa la lista, ya corrida al día hábil siguiente si alguna cae en festivo, y hace clic en **"Crear las 24 entregas"**. |

**Total:** 3 clics y 3 o 4 campos.

**Revisión:** el día del mes no se pregunta, porque sale de la primera fecha (⚑D13). Ver las fechas antes de crear 24 filas es un paso que pide la spec y que evita errores.

### Lo que queda secundario (Gestor)

Reprogramar (nueva fecha y motivo), cerrar sin entrega y anular (motivo), desligar una entrega, y editar o cancelar una serie. Todo eso va en un panel "Acciones" al final del detalle o en "Más opciones".

---

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/correspondence/deliverable_rules.py` (nuevo) | Estados, sentido para el seguimiento, reglas y fechas de las series (puro) |
| `server/suno/correspondence/followup_rules.py` | `followup_signal(..., masculine=False)` (⚑D24) |
| `server/suno/core/models/correspondence.py`, `core/models/__init__.py`, `core/migrations/0042_correspondence_deliverables.py` | `DeliverableCounter`, `DeliverableSeries`, `Deliverable`, `DeliverableSubmission` y sus opciones |
| `server/suno/core/policies.py`, `core/audit.py` | Tres políticas (⚑D2); doce códigos de auditoría |
| `server/suno/correspondence/assignees.py` | `may_assign` público; tipos genéricos (`Communication \| Deliverable`) |
| `server/suno/correspondence/services.py` | `check_assignee_choice` y `spend_nonce` públicos (antes `_check_assignee_choice` y `_spend`) |
| `server/suno/correspondence/deliverables.py` (nuevo) | Crear (también desde un oficio), editar, reprogramar, responsable, entregas, cerrar y anular |
| `server/suno/correspondence/deliverable_series.py` (nuevo) | Vista previa, crear, editar y cancelar series |
| `server/suno/correspondence/deliverable_queries.py` (nuevo) | Estado en SQL, abiertos, registro filtrable, buscar por URL, historial, sugerencias |
| `server/suno/correspondence/deliverable_calendar.py` (nuevo) | Mes en 7 columnas con entregables y fechas límite de respuesta |
| `server/suno/correspondence/followup_queries.py` | Secciones generalizadas (`_Kind`), resumen y contador con las dos clases, filtro "Clase", página mezclada |
| `server/suno/correspondence/export.py` | `deliverables_workbook`; `followup_workbook` con las dos clases |
| `server/suno/correspondence/deliverable_forms.py` (nuevo) | Formularios del entregable, la serie, reprogramar, entregar y "Es la entrega de" |
| `server/suno/correspondence/deliverable_views.py` (nuevo), `urls.py` | Lista, Excel, calendario, nuevo, detalle, editar, acciones, series y "Es la entrega de" |
| `server/suno/correspondence/views.py`, `queries.py` | Sección "Entregables" en el detalle de la comunicación; etiquetas del historial |
| `server/suno/correspondence/followup_views.py` | `PendingLine`; lista mezclada y Excel con las dos clases |
| `server/suno/core/templates/suno/correspondence/{deliverables,deliverable_calendar,_calendar_entry,deliverable_form,deliverable_edit,deliverable_detail,_deliverable_fields,_deliverable_tabs,series_form,series_detail}.html` (nuevas); `{_nav,_field,detail,_followup_table,followup,followup_list}.html` | Plantillas |
| `server/suno/core/static/suno/css/projects.css`, `core/templates/suno/projects/base.html`, `correspondence/ms_admin_done.html` | Calendario, fichas a 390 px, `?v=` |
| Pruebas | `correspondence/tests/{deliverable_factories,test_deliverable_rules,test_deliverable_models,test_deliverable_services,test_deliverable_concurrency,test_deliverable_submissions,test_deliverable_queries,test_deliverable_series,test_deliverable_followup,test_deliverable_forms,test_deliverable_views,test_deliverable_series_views,test_deliverable_communication_views,test_deliverable_followup_views,test_deliverable_project_roles}.py`; `core/tests/{test_policies,test_correspondence_deliverables_migration}.py`; ajustes en `correspondence/tests/{test_followup_rules,test_followup_views}.py`; `correspondence/tests/test_followup_performance.py` se reemplaza (5000 + 5000) |
| `docs/adr/0049-entregables-de-correspondencia.md`, `docs/adr/README.md`, `docs/arquitectura/{componentes,flujos,modelo-datos-correspondencia}.md`, `plans/2026-12-26-correspondencia-c4b-issues.md`, `plans/suno-progreso.md`, la spec, `docs/bugs/historial.md` | Documentación (Task 20) |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Comprobar la rama, la última migración y los números libres**

```bash
git -C C:/Users/gabri/APP/wt-server-c4b status --short --branch
ls server/suno/core/migrations | tail -2       # la última debe ser 0041_correspondence_followup.py
ls docs/adr | tail -3                          # 0048 es de C4a; 0049 debe estar libre
grep -c "^| 6[5-9] " docs/bugs/historial.md    # 0: la fila 65 está libre (la última es la 64 de C4a)
grep -n "def _check_assignee_choice\|def _spend\|def _may_assign" server/suno/correspondence/services.py server/suno/correspondence/assignees.py
```

Expected:
- `## feat/correspondencia-entregables...`, sin cambios pendientes salvo el plan;
- `0041_correspondence_followup.py`;
- `0048-seguimiento-de-correspondencia-dentro-de-suno.md` y ninguna `0049`;
- `0`;
- las tres funciones existen.

Si `0042` o `0049` ya están tomados, usar los siguientes y cambiar los nombres en todo el plan.

- [ ] **Step 2: Estáticos de la línea base**

```bash
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check . && python manage.py makemigrations --check --dry-run"
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh suno/correspondence suno/core/tests 2>&1 | tail -3
```

Expected: `No changes detected` y las pruebas de correspondencia y `core` en verde (anotar el número y la duración). Sin commit.

---
### Task 1: Reglas puras de los entregables y semáforo en masculino

Spec §1.3 y §1.4; ⚑D10, ⚑D13, ⚑D14, ⚑D18 y ⚑D24. El código de `series_dates` y sus casos de prueba se corrieron en Docker al escribir el plan: pasan.

**Files:**
- Create: `server/suno/correspondence/deliverable_rules.py`
- Modify: `server/suno/correspondence/followup_rules.py`
- Test: `server/suno/correspondence/tests/test_deliverable_rules.py`, `server/suno/correspondence/tests/test_followup_rules.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_rules.py`:

```python
"""Correspondencia C4b, spec 1.3, 1.4 y 4.3 y 4.5: estado de un entregable y fechas de una
serie (puro). Las fechas de 2027 usan los festivos de C1: 1 y 11 de enero, 22 de marzo, 25 y 26
de marzo (Semana Santa) y 1 de mayo (sábado)."""

from __future__ import annotations

from datetime import date
from typing import Any

from django.test import SimpleTestCase

from suno.correspondence.deliverable_rules import (
    DELIVERED_LATE,
    DELIVERED_ON_TIME,
    EVERY_N_DAYS,
    LAST_DAY,
    MONTHLY,
    NEXT,
    NO_ADJUST,
    PREVIOUS,
    VOID,
    WAIVED,
    WEEKLY,
    SeriesRule,
    add_months,
    as_followup_direction,
    derive_state,
    rule_errors,
    series_dates,
)
from suno.correspondence.states import INBOUND, OUTBOUND, OVERDUE, PENDING

TODAY = date(2026, 3, 20)
DUE = date(2026, 3, 19)


def dates(**values: Any) -> list[date]:
    values.setdefault("interval", 1)
    values.setdefault("adjust", NO_ADJUST)
    return list(series_dates(SeriesRule(**values)).dates)


class StateTests(SimpleTestCase):
    def state(self, **values: Any) -> str:
        found: dict[str, Any] = {
            "voided": False, "waived": False, "due": DUE, "first_submitted_on": None,
            "today": TODAY,
        }  # fmt: skip
        found.update(values)
        return derive_state(**found)

    def test_the_first_rule_that_applies_wins(self) -> None:
        self.assertEqual(self.state(), OVERDUE)
        self.assertEqual(self.state(due=TODAY), PENDING)
        self.assertEqual(self.state(first_submitted_on=DUE), DELIVERED_ON_TIME)
        self.assertEqual(self.state(first_submitted_on=TODAY), DELIVERED_LATE)
        self.assertEqual(self.state(waived=True, first_submitted_on=DUE), WAIVED)
        self.assertEqual(self.state(voided=True, waived=True), VOID)

    def test_the_followup_direction(self) -> None:
        """Lo que entregamos se sigue como lo que debemos (una entrante) y al revés (⚑D18)."""
        self.assertEqual(as_followup_direction(OUTBOUND), INBOUND)
        self.assertEqual(as_followup_direction(INBOUND), OUTBOUND)


class MonthTests(SimpleTestCase):
    def test_add_months(self) -> None:
        self.assertEqual(add_months(date(2027, 1, 31), 1), date(2027, 2, 28))
        self.assertEqual(add_months(date(2027, 11, 15), 3, LAST_DAY), date(2028, 2, 29))
        self.assertEqual(add_months(date(2027, 1, 5), 24), date(2029, 1, 5))

    def test_days_29_to_31_and_the_leap_year(self) -> None:
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 1, 31), count=4),
            [date(2027, 1, 31), date(2027, 2, 28), date(2027, 3, 31), date(2027, 4, 30)],
        )
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 11, 1), count=4, day_of_month=LAST_DAY),
            [date(2027, 11, 30), date(2027, 12, 31), date(2028, 1, 31), date(2028, 2, 29)],
        )
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2026, 12, 29), count=3),
            [date(2026, 12, 29), date(2027, 1, 29), date(2027, 2, 28)],
        )
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 12, 30), count=3),
            [date(2027, 12, 30), date(2028, 1, 30), date(2028, 2, 29)],
        )

    def test_a_day_before_the_start_goes_to_the_next_month(self) -> None:
        self.assertEqual(
            dates(frequency=MONTHLY, start_on=date(2027, 1, 20), count=2, day_of_month=5),
            [date(2027, 2, 5), date(2027, 3, 5)],
        )


class BusinessDayTests(SimpleTestCase):
    ONE = {"frequency": MONTHLY, "count": 1}

    def test_next_and_previous_working_day(self) -> None:
        for start, adjust, expected in (
            (date(2027, 3, 22), NEXT, date(2027, 3, 23)),  # San José, lunes
            (date(2027, 3, 22), PREVIOUS, date(2027, 3, 19)),
            (date(2027, 5, 1), NEXT, date(2027, 5, 3)),  # sábado y festivo
            (date(2027, 5, 1), PREVIOUS, date(2027, 4, 30)),
            (date(2027, 1, 1), PREVIOUS, date(2026, 12, 31)),  # cruza el año
            (date(2027, 3, 25), NEXT, date(2027, 3, 29)),  # Jueves Santo a lunes
        ):
            with self.subTest(start=start, adjust=adjust):
                self.assertEqual(dates(start_on=start, adjust=adjust, **self.ONE), [expected])

    def test_two_dates_on_the_same_working_day_are_one(self) -> None:
        # Del 9 al 11 de enero de 2027: sábado, domingo y Reyes (lunes).
        self.assertEqual(
            dates(frequency=EVERY_N_DAYS, start_on=date(2027, 1, 4), count=7, adjust=NEXT),
            [date(2027, 1, d) for d in (4, 5, 6, 7, 8, 12)],
        )

    def test_weekly_on_a_weekday(self) -> None:
        self.assertEqual(
            dates(frequency=WEEKLY, start_on=date(2027, 1, 6), weekday=0, count=2),
            [date(2027, 1, 11), date(2027, 1, 18)],
        )
        self.assertEqual(
            dates(frequency=WEEKLY, start_on=date(2027, 1, 6), weekday=0, count=2, adjust=NEXT),
            [date(2027, 1, 12), date(2027, 1, 18)],
        )


class CapTests(SimpleTestCase):
    def test_sixty_occurrences(self) -> None:
        found = series_dates(
            SeriesRule(WEEKLY, 1, date(2027, 1, 4), end_on=date(2030, 1, 1), adjust=NO_ADJUST)
        )
        self.assertEqual((len(found.dates), found.capped, found.dates[-1]),
                         (60, True, date(2028, 2, 21)))  # fmt: skip
        exact = series_dates(SeriesRule(WEEKLY, 1, date(2027, 1, 4), count=60, adjust=NO_ADJUST))
        self.assertEqual((len(exact.dates), exact.capped), (60, False))

    def test_twenty_four_months(self) -> None:
        found = series_dates(
            SeriesRule(MONTHLY, 1, date(2027, 1, 5), end_on=date(2030, 12, 31), adjust=NO_ADJUST)
        )
        self.assertEqual(
            (len(found.dates), found.capped, found.dates[-1], found.horizon),
            (24, True, date(2028, 12, 5), date(2029, 1, 5)),
        )
        every = series_dates(
            SeriesRule(EVERY_N_DAYS, 30, date(2027, 1, 1), end_on=date(2029, 6, 30),
                       adjust=NO_ADJUST)
        )  # fmt: skip
        self.assertEqual((len(every.dates), every.capped), (25, True))
        exact = series_dates(
            SeriesRule(MONTHLY, 1, date(2027, 1, 5), end_on=date(2028, 12, 5), adjust=NO_ADJUST)
        )
        self.assertEqual((len(exact.dates), exact.capped), (24, False))


class RuleErrorTests(SimpleTestCase):
    def test_rejects(self) -> None:
        start = date(2027, 1, 1)
        for rule in (
            SeriesRule(MONTHLY, 1, start),  # ni fin ni número
            SeriesRule(MONTHLY, 1, start, end_on=date(2027, 2, 1), count=2),  # las dos
            SeriesRule(MONTHLY, 13, start, count=2),
            SeriesRule(EVERY_N_DAYS, 366, start, count=2),
            SeriesRule(WEEKLY, 1, start, count=2, day_of_month=3),
            SeriesRule(MONTHLY, 1, start, count=2, weekday=1),
            SeriesRule(MONTHLY, 1, start, count=61),
            SeriesRule(MONTHLY, 1, start, end_on=date(2026, 12, 1)),
            SeriesRule("yearly", 1, start, count=2),
            SeriesRule(MONTHLY, 1, start, count=2, adjust="raro"),
        ):
            with self.subTest(rule=rule):
                self.assertTrue(rule_errors(rule))

    def test_accepts(self) -> None:
        self.assertEqual(rule_errors(SeriesRule(EVERY_N_DAYS, 365, date(2027, 1, 1), count=2)), [])
        self.assertEqual(
            rule_errors(SeriesRule(MONTHLY, 12, date(2027, 1, 1), count=2, day_of_month=LAST_DAY)),
            [],
        )
```

Al final de `server/suno/correspondence/tests/test_followup_rules.py`:

```python
class MasculineSignalTests(SimpleTestCase):
    """C4b, ⚑D24: un entregable está "vencido"; el resto del texto no cambia."""

    def text(self, state: str, due: date, *, masculine: bool) -> str:
        found = followup_signal(state, due, TODAY, FollowupSettings(), masculine=masculine)
        return found.text if found else ""

    def test_overdue_in_masculine(self) -> None:
        late = date(2026, 3, 19)
        self.assertEqual(self.text(OVERDUE, late, masculine=True), "Vencido hace 1 día hábil")
        self.assertEqual(self.text(OVERDUE, late, masculine=False), "Vencida hace 1 día hábil")
        self.assertEqual(self.text(PENDING, TODAY, masculine=True), "Vence hoy")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_rules.py suno/correspondence/tests/test_followup_rules.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.deliverable_rules'` y `TypeError: followup_signal() got an unexpected keyword argument 'masculine'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/deliverable_rules.py`:

```python
"""Reglas puras de los entregables (correspondencia C4b, spec 1.3 y 1.4). Sin BD.

- `derive_state` es el estado de un entregable; `deliverable_queries.with_deliverable_state`
  hace lo mismo en SQL y `test_deliverable_queries` comprueba que coinciden. Solo cuentan las
  entregas cuya comunicación no está anulada.
- `as_followup_direction`: "Mis pendientes" sigue un entregable con la regla de C4a; lo que
  debemos entregar va como una entrante (⚑D18).
- `series_dates` arma las fechas de una serie: como mucho `MAX_OCCURRENCES` y antes de
  `MAX_MONTHS` meses desde la primera; un día que no existe en el mes (29 a 31) pasa al último
  del mes; luego se corre al día hábil siguiente o anterior con los festivos de C1 (⚑D14).
"""

from __future__ import annotations

import calendar
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from .deadlines import holiday_calendar
from .states import INBOUND, OUTBOUND, OVERDUE, PENDING

__all__ = [
    "ADJUST_LABELS",
    "DELIVERED_LATE",
    "DELIVERED_ON_TIME",
    "EVERY_N_DAYS",
    "FREQUENCY_LABELS",
    "INTERVAL_RANGES",
    "LAST_DAY",
    "MAX_MONTHS",
    "MAX_OCCURRENCES",
    "MONTHLY",
    "NEXT",
    "NO_ADJUST",
    "OPEN_STATES",
    "PREVIOUS",
    "STATES",
    "STATE_LABELS",
    "VOID",
    "WAIVED",
    "WEEKLY",
    "SeriesDates",
    "SeriesRule",
    "add_months",
    "as_followup_direction",
    "derive_state",
    "rule_errors",
    "series_dates",
]

VOID = "void"
WAIVED = "waived"
DELIVERED_ON_TIME = "delivered_on_time"
DELIVERED_LATE = "delivered_late"
STATE_LABELS = {
    PENDING: "Pendiente",
    OVERDUE: "Vencido",
    DELIVERED_ON_TIME: "Entregado a tiempo",
    DELIVERED_LATE: "Entregado tarde",
    WAIVED: "Cerrado sin entrega",
    VOID: "Anulado",
}
STATES = tuple(STATE_LABELS)
#: Los que todavía esperan una entrega: van en "Mis pendientes" y se pueden cerrar o reprogramar.
OPEN_STATES = frozenset({PENDING, OVERDUE})

WEEKLY = "weekly"
MONTHLY = "monthly"
EVERY_N_DAYS = "every_n_days"
#: Lo que sigue a "Cada N" en el formulario.
FREQUENCY_LABELS = {MONTHLY: "mes(es)", WEEKLY: "semana(s)", EVERY_N_DAYS: "día(s)"}
INTERVAL_RANGES = {WEEKLY: (1, 12), MONTHLY: (1, 12), EVERY_N_DAYS: (1, 365)}
NEXT = "next"
PREVIOUS = "previous"
NO_ADJUST = "none"
ADJUST_LABELS = {
    NEXT: "Al día hábil siguiente",
    PREVIOUS: "Al día hábil anterior",
    NO_ADJUST: "Dejarla en ese día",
}
#: `day_of_month` 0: el último día de cada mes.
LAST_DAY = 0
MAX_OCCURRENCES = 60
MAX_MONTHS = 24
ONE_DAY = timedelta(days=1)


def derive_state(
    *, voided: bool, waived: bool, due: date, first_submitted_on: date | None, today: date
) -> str:
    """Spec 1.4: gana el primero que aplica. `first_submitted_on` es el `received_on` de la
    primera entrega cuya comunicación no está anulada."""
    if voided:
        return VOID
    if waived:
        return WAIVED
    if first_submitted_on is not None:
        return DELIVERED_ON_TIME if first_submitted_on <= due else DELIVERED_LATE
    return OVERDUE if due < today else PENDING


def as_followup_direction(direction: str) -> str:
    """El sentido con que "Mis pendientes" sigue un entregable: lo que debemos entregar (`OUT`)
    va como una entrante (algo que debemos) y lo que nos deben (`IN`), como una saliente. Es su
    propia inversa: también traduce el filtro "Sentido" de la lista (⚑D22)."""
    return INBOUND if direction == OUTBOUND else OUTBOUND


def add_months(day: date, months: int, day_of_month: int | None = None) -> date:
    """`months` meses después de `day`, en el día `day_of_month` (por defecto el de `day`; 0 es
    el último). Si el mes no tiene ese día (29 a 31), su último día."""
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    last = calendar.monthrange(year, month)[1]
    wanted = day.day if day_of_month is None else day_of_month
    return date(year, month, last if wanted == LAST_DAY else min(wanted, last))


@dataclass(frozen=True)
class SeriesRule:
    frequency: str
    interval: int
    start_on: date
    end_on: date | None = None
    count: int | None = None
    #: Solo la mensual: 1 a 31 o `LAST_DAY`. Sin valor, el día de `start_on`.
    day_of_month: int | None = None
    #: Solo la semanal: 0 (lunes) a 6. Sin valor, el de `start_on`.
    weekday: int | None = None
    adjust: str = NEXT


def rule_errors(rule: SeriesRule) -> list[str]:
    """Lo que se revisa antes de calcular; los mismos límites que los `CHECK` de la serie."""
    errors: list[str] = []
    bounds = INTERVAL_RANGES.get(rule.frequency)
    if bounds is None:
        return ["Elige cada cuánto se repite: semanas, meses o días."]
    if not bounds[0] <= rule.interval <= bounds[1]:
        errors.append(f"«Cada» va de {bounds[0]} a {bounds[1]}.")
    if (rule.end_on is None) == (rule.count is None):
        errors.append("Escribe hasta qué fecha se repite o cuántas entregas son, no las dos.")
    if rule.end_on is not None and rule.end_on < rule.start_on:
        errors.append("La fecha final no puede ser anterior a la primera.")
    if rule.count is not None and not 1 <= rule.count <= MAX_OCCURRENCES:
        errors.append(f"Las entregas van de 1 a {MAX_OCCURRENCES}.")
    if rule.day_of_month is not None and (
        rule.frequency != MONTHLY or not LAST_DAY <= rule.day_of_month <= 31
    ):
        errors.append("El día del mes va de 1 a 31, y solo en una serie mensual.")
    if rule.weekday is not None and (rule.frequency != WEEKLY or not 0 <= rule.weekday <= 6):
        errors.append("El día de la semana solo aplica a una serie semanal.")
    if rule.adjust not in ADJUST_LABELS:
        errors.append("Elige qué pasa si la fecha cae en un día no hábil.")
    return errors


def _raw(rule: SeriesRule) -> Iterator[date]:
    """Las fechas de la regla, sin tope ni ajuste, desde `start_on`."""
    start = rule.start_on
    if rule.frequency == MONTHLY:
        day = start.day if rule.day_of_month is None else rule.day_of_month
        first = start.replace(day=1)
        months = 0
        while True:
            found = add_months(first, months, day)
            if found >= start:
                yield found
            months += rule.interval
    elif rule.frequency == WEEKLY:
        weekday = start.weekday() if rule.weekday is None else rule.weekday
        found = start + timedelta(days=(weekday - start.weekday()) % 7)
        while True:
            yield found
            found += timedelta(weeks=rule.interval)
    else:
        found = start
        while True:
            yield found
            found += timedelta(days=rule.interval)


@dataclass(frozen=True)
class SeriesDates:
    dates: tuple[date, ...]
    #: El tope (60 entregas o 24 meses) cortó la serie antes del fin pedido.
    capped: bool
    #: 24 meses después de la primera fecha: ninguna fecha llega a este día.
    horizon: date


def series_dates(rule: SeriesRule) -> SeriesDates:
    """Spec 1.3. `rule` ya pasó `rule_errors`."""
    horizon = add_months(rule.start_on, MAX_MONTHS)
    found: list[date] = []
    capped = False
    for day in _raw(rule):
        if rule.end_on is not None and day > rule.end_on:
            break
        if rule.count is not None and len(found) >= rule.count:
            break
        if day >= horizon or len(found) >= MAX_OCCURRENCES:
            capped = True
            break
        found.append(day)
    step = {NEXT: ONE_DAY, PREVIOUS: -ONE_DAY}.get(rule.adjust)
    if step is not None:
        # Un año antes por el ajuste hacia atrás de un 1 de enero.
        working = holiday_calendar(rule.start_on.year - 1, horizon.year)
        moved = []
        for day in found:
            while not working.is_working(day):
                day += step
            moved.append(day)
        # Dos fechas que caen en el mismo día hábil (cada día, un fin de semana) son una sola.
        found = sorted(set(moved))
    return SeriesDates(dates=tuple(found), capped=capped, horizon=horizon)
```

En `server/suno/correspondence/followup_rules.py`, reemplazar `followup_signal` completa por:

```python
def followup_signal(
    state: str,
    due: date | None,
    today: date,
    settings: FollowupSettings,
    *,
    masculine: bool = False,
) -> Signal | None:
    """Spec 3.4. `None` si no está abierta o no tiene fecha límite. `masculine`: un entregable
    está "vencido" (C4b, ⚑D24)."""
    if state not in (PENDING, OVERDUE) or due is None:
        return None
    if state == OVERDUE:
        recent = today.year - due.year <= COUNTED_YEARS
        late = business_days_between(due, today) if recent else 0
        word = "Vencido" if masculine else "Vencida"
        text = f"{word} hace {_days(late)}" if late >= 1 else f"Venció el {due:%d/%m/%Y}"
        return Signal("overdue", text)
    if due == today:
        return Signal("today", "Vence hoy")
    if due <= due_date(today, settings.lead_business_days, BUSINESS):
        left = business_days_between(today, due)
        text = f"Vence en {_days(left)}" if left >= 1 else f"Vence el {due:%d/%m/%Y}"
        return Signal("soon", text)
    return Signal("ok", f"Vence el {due:%d/%m/%Y}")
```

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_rules.py suno/correspondence/tests/test_followup_rules.py`
Expected: PASS (las de C4a también: sin `masculine` el texto no cambia).

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_rules.py server/suno/correspondence/followup_rules.py server/suno/correspondence/tests/test_deliverable_rules.py server/suno/correspondence/tests/test_followup_rules.py
git commit -m "feat(correspondencia): reglas puras de los entregables y sus series

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 2: Modelos, migración `0042` y fábricas de prueba

Spec §1 completa; ⚑D4, ⚑D9, ⚑D12, ⚑D13, ⚑D16 y ⚑D31. Solo tablas nuevas: la versión anterior no ve ningún cambio.

**Files:**
- Modify: `server/suno/core/models/correspondence.py`, `server/suno/core/models/__init__.py`
- Create: `server/suno/core/migrations/0042_correspondence_deliverables.py` (con `makemigrations`)
- Create: `server/suno/correspondence/tests/deliverable_factories.py`
- Test: `server/suno/correspondence/tests/test_deliverable_models.py`, `server/suno/core/tests/test_correspondence_deliverables_migration.py`

- [ ] **Step 1: Escribir la fábrica de prueba**

`server/suno/correspondence/tests/deliverable_factories.py`:

```python
"""Entregables de prueba (C4b), creados directo en la BD: las secciones y la carga necesitan
muchos, con fechas exactas. El código sale de un contador propio del módulo, no de
`DeliverableCounter` (eso lo prueban los servicios)."""

from __future__ import annotations

import itertools
from datetime import date
from typing import Any

from django.utils import timezone

from suno.core.models import (
    AppUser,
    Communication,
    Deliverable,
    DeliverableSubmission,
    Project,
)

from .factories import CorrWorld
from .followup_factories import comm

_numbers = itertools.count(1)


def item(
    world: CorrWorld,
    due: date,
    *,
    direction: str = "OUT",
    assignee: AppUser | None = None,
    project: Project | None = None,
    title: str = "Informe mensual",
    save: bool = True,
    **values: Any,
) -> Deliverable:
    """Un entregable contractual abierto, con la interventoría, que vence en `due`."""
    number = next(_numbers)
    fields: dict[str, Any] = {
        "org": world.org,
        "project": project or world.project,
        "code": f"ENT-{number:05d}",
        "title": title,
        "origin": "contract",
        "direction": direction,
        "counterpart_entity": world.supervisor,
        "due_on": due,
        "baseline_due_on": due,
        "assignee": assignee,
        "assigned_at": timezone.now() if assignee else None,
        "created_by": world.admin,
    }
    fields.update(values)
    found = Deliverable(**fields)
    if save:
        found.save()
    return found


def letter(
    world: CorrWorld,
    received_on: date,
    *,
    direction: str = "OUT",
    project: Project | None = None,
    subject: str = "Entrega",
    **values: Any,
) -> Communication:
    """Una comunicación informativa (no requiere respuesta) recibida o enviada en
    `received_on`: la entrega de un entregable."""
    return comm(
        world,
        received_on,
        direction=direction,
        project=project,
        subject=subject,
        requires_response=False,
        response_due_on=None,
        received_on=received_on,
        document_date=received_on,
        **values,
    )


def deliver(world: CorrWorld, deliverable: Deliverable, communication: Communication) -> None:
    """Liga una entrega sin pasar por el servicio."""
    DeliverableSubmission.objects.create(
        org=world.org, deliverable=deliverable, communication=communication, linked_by=world.admin
    )
```

- [ ] **Step 2: Escribir las pruebas de modelo que fallan**

`server/suno/correspondence/tests/test_deliverable_models.py`:

```python
"""Correspondencia C4b, spec 1 y 4.1: restricciones de entregables, entregas, series y
contador."""

from __future__ import annotations

import unittest
from datetime import date, timedelta

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.core.models import Deliverable, DeliverableCounter, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import deliver, item
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class DeliverableConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def rejects(self, **values: object) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            item(self.w, TODAY, **values)

    def test_a_valid_one(self) -> None:
        found = item(self.w, TODAY)
        self.assertEqual((found.detached, found.description, found.contract_reference),
                         (False, "", ""))  # fmt: skip

    def test_the_code_is_unique_per_project(self) -> None:
        item(self.w, TODAY, code="ENT-0001")
        item(self.w, TODAY, code="ENT-0001", project=self.w.other_project)
        self.rejects(code="ENT-0001")

    def test_the_origin_and_its_communication_go_together(self) -> None:
        oficio = comm(self.w, TODAY)
        item(self.w, TODAY, origin="request", source_communication=oficio)
        self.rejects(origin="request")
        self.rejects(origin="contract", source_communication=oficio)
        self.rejects(origin="otro")

    def test_ten_years_from_the_first_date(self) -> None:
        item(self.w, TODAY + timedelta(days=3653), baseline_due_on=TODAY)
        self.rejects(due_on=TODAY + timedelta(days=3654), baseline_due_on=TODAY)

    def test_waived_and_voided_need_author_and_a_reason_of_ten(self) -> None:
        now = timezone.now()
        a = self.w.admin
        item(self.w, TODAY, waived_at=now, waived_by=a, waived_reason="Ya no se pide.")
        self.rejects(waived_at=now, waived_reason="Ya no se pide.")
        self.rejects(waived_at=now, waived_by=a, waived_reason="Corto 9ch")
        self.rejects(waived_reason="Sin fecha de cierre.")
        self.rejects(voided_at=now, voided_by=a, void_reason="Corto 9ch")
        self.rejects(waived_at=now, waived_by=a, waived_reason="Ya no se pide.",
                     voided_at=now, voided_by=a, void_reason="Creado dos veces.")  # fmt: skip

    def test_one_submission_per_communication(self) -> None:
        found = item(self.w, TODAY)
        report = comm(self.w, TODAY, direction="OUT", requires_response=False,
                      response_due_on=None)  # fmt: skip
        deliver(self.w, found, report)
        with self.assertRaises(IntegrityError), transaction.atomic():
            deliver(self.w, found, report)

    def test_one_counter_per_project(self) -> None:
        DeliverableCounter.objects.create(org=self.w.org, project=self.w.project)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DeliverableCounter.objects.create(org=self.w.org, project=self.w.project)


@skip_without_db
class SeriesConstraintTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def series(self, **values: object) -> DeliverableSeries:
        fields: dict[str, object] = {
            "org": self.w.org, "project": self.w.project, "title": "Informe mensual",
            "direction": "OUT", "counterpart_entity": self.w.supervisor, "frequency": "monthly",
            "interval": 1, "day_of_month": 5, "start_on": date(2027, 1, 5),
            "end_on": date(2027, 12, 31), "created_by": self.w.admin,
        }  # fmt: skip
        fields.update(values)
        return DeliverableSeries.objects.create(**fields)

    def rejects(self, **values: object) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.series(**values)

    def test_valid(self) -> None:
        found = self.series()
        self.assertEqual((found.business_day_adjust, found.cancel_reason), ("next", ""))
        self.series(frequency="weekly", day_of_month=None, weekday=0, interval=12)
        self.series(frequency="every_n_days", day_of_month=None, interval=365,
                    end_on=None, count=60)  # fmt: skip
        self.series(day_of_month=0)

    def test_rejects(self) -> None:
        for values in (
            {"end_on": None},  # ni fin ni número
            {"count": 3},  # las dos
            {"end_on": None, "count": 61},
            {"end_on": date(2026, 12, 31)},
            {"interval": 13},
            {"frequency": "every_n_days", "day_of_month": None, "interval": 366},
            {"day_of_month": 32},
            {"day_of_month": None},  # la mensual guarda su día
            {"frequency": "weekly", "day_of_month": 5, "weekday": 0},
            {"frequency": "weekly", "day_of_month": None, "weekday": None},
            {"frequency": "weekly", "day_of_month": None, "weekday": 7},
            {"frequency": "yearly"},
            {"business_day_adjust": "raro"},
            {"cancelled_at": timezone.now(), "cancelled_by": self.w.admin, "cancel_reason": "x"},
        ):
            with self.subTest(values):
                self.rejects(**values)

    def test_an_occurrence_points_to_its_series(self) -> None:
        series = self.series()
        found = item(self.w, date(2027, 1, 5), series=series)
        self.assertEqual(list(series.occurrences.all()), [found])
        self.assertIsInstance(found, Deliverable)
```

- [ ] **Step 3: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_models.py`
Expected: FAIL con `ImportError: cannot import name 'Deliverable'`.

- [ ] **Step 4: Escribir los modelos**

En `server/suno/core/models/correspondence.py`:

1. En los imports, agregar `from datetime import timedelta` (después de `import uuid`).
2. Después de `MIN_EXTENSION_REASON = 10`, agregar:

```python
#: C4b (spec 1.1): motivo mínimo de cerrar sin entrega, anular y cancelar una serie.
MIN_DELIVERABLE_REASON = 10
#: C4b (⚑D12): 10 años desde la primera fecha, con los bisiestos. El servicio usa `latest_due`.
MAX_DELIVERABLE_SHIFT = timedelta(days=3653)
```

3. Al final del archivo:

```python
class DeliverableOrigin(models.TextChoices):
    """C4b (⚑D4): no se elige; sale de dónde se creó."""

    CONTRACT = "contract", "Contractual"
    REQUEST = "request", "Pedido en una comunicación"


class DeliverableDirection(models.TextChoices):
    """C4b (⚑D3): los valores de la spec con palabras de obra."""

    OUT = "OUT", "Lo entregamos nosotros"
    IN = "IN", "Nos lo entregan"


class SeriesFrequency(models.TextChoices):
    WEEKLY = "weekly", "Semanal"
    MONTHLY = "monthly", "Mensual"
    EVERY_N_DAYS = "every_n_days", "Cada N días"


class BusinessDayAdjust(models.TextChoices):
    NEXT = "next", "Al día hábil siguiente"
    PREVIOUS = "previous", "Al día hábil anterior"
    NONE = "none", "Dejarla en ese día"


def _closing_ok(at: str, by: str, reason: str, name: str) -> models.CheckConstraint:
    """Las tres nulas o vacías, o las tres con un motivo de 10 caracteres o más (C4b)."""
    return models.CheckConstraint(
        condition=Q(**{f"{at}__isnull": True, f"{by}__isnull": True, reason: ""})
        | (
            Q(**{f"{at}__isnull": False, f"{by}__isnull": False})
            & Q(GreaterThanOrEqual(Length(reason), MIN_DELIVERABLE_REASON))
        ),
        name=name,
    )


def _choice(field: str, choices: type[models.TextChoices], name: str) -> models.CheckConstraint:
    return models.CheckConstraint(condition=Q(**{f"{field}__in": choices.values}), name=name)


class DeliverableCounter(OrgScopedModel):
    """Consecutivo `ENT-NNNN` de la obra (C4b, ⚑D9). Se toma con `select_for_update` después
    del bloqueo del proyecto."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    last_number = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        db_table = "deliverable_counter"
        constraints = [
            models.UniqueConstraint(fields=["project"], name="deliverable_counter_uq"),
        ]


class DeliverableSeries(OrgScopedModel):
    """Plantilla de entregables que se repiten (C4b, spec 1.3). Sus ocurrencias se crean de una
    vez (`deliverable_series.create_series`). Siempre contractual (⚑D13)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey("core.Project", on_delete=models.PROTECT, related_name="+")
    title = models.CharField(max_length=300, verbose_name="qué hay que entregar")
    description = models.TextField(blank=True, default="", db_default="")
    direction = models.CharField(
        max_length=3, choices=DeliverableDirection.choices, verbose_name="quién entrega"
    )
    counterpart_entity = models.ForeignKey(
        CorrespondenceEntity, on_delete=models.PROTECT, related_name="+"
    )
    expected_type = models.ForeignKey(
        CommunicationType, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    contract_reference = models.CharField(max_length=200, blank=True, default="", db_default="")
    assignee = models.ForeignKey(
        "core.AppUser", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    task = models.ForeignKey(
        "core.Task", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    frequency = models.CharField(max_length=14, choices=SeriesFrequency.choices)
    interval = models.PositiveSmallIntegerField(default=1, db_default=1)
    #: La mensual: 1 a 31 o 0 (el último). Nulo en las demás.
    day_of_month = models.PositiveSmallIntegerField(null=True, blank=True)
    #: La semanal: 0 (lunes) a 6. Nulo en las demás.
    weekday = models.PositiveSmallIntegerField(null=True, blank=True)
    start_on = models.DateField(verbose_name="primera entrega")
    end_on = models.DateField(null=True, blank=True, verbose_name="hasta")
    count = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="entregas")
    business_day_adjust = models.CharField(
        max_length=10,
        choices=BusinessDayAdjust.choices,
        default=BusinessDayAdjust.NEXT,
        db_default=BusinessDayAdjust.NEXT,
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = _author("canceló", null=True)
    cancel_reason = models.CharField(max_length=500, blank=True, default="", db_default="")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "deliverable_series"
        verbose_name = "serie de entregables"
        verbose_name_plural = "series de entregables"
        constraints = [
            _choice("direction", DeliverableDirection, "deliverable_series_direction"),
            _choice("frequency", SeriesFrequency, "deliverable_series_frequency"),
            _choice("business_day_adjust", BusinessDayAdjust, "deliverable_series_adjust"),
            models.CheckConstraint(
                condition=Q(end_on__isnull=False, count__isnull=True)
                | Q(end_on__isnull=True, count__isnull=False),
                name="deliverable_series_end_or_count",
            ),
            models.CheckConstraint(
                condition=Q(end_on__isnull=True) | Q(end_on__gte=F("start_on")),
                name="deliverable_series_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(count__isnull=True) | Q(count__gte=1, count__lte=60),
                name="deliverable_series_count_range",
            ),
            models.CheckConstraint(
                condition=Q(frequency__in=["weekly", "monthly"], interval__gte=1, interval__lte=12)
                | Q(frequency="every_n_days", interval__gte=1, interval__lte=365),
                name="deliverable_series_interval_range",
            ),
            # Los `isnull=False` no sobran: en SQL, `NULL >= 0` es `NULL` y el `CHECK` lo deja
            # pasar (la misma trampa que `_pair_ok` de C1).
            models.CheckConstraint(
                condition=Q(
                    frequency="monthly",
                    day_of_month__isnull=False,
                    day_of_month__gte=0,
                    day_of_month__lte=31,
                )
                | (~Q(frequency="monthly") & Q(day_of_month__isnull=True)),
                name="deliverable_series_day_of_month",
            ),
            models.CheckConstraint(
                condition=Q(frequency="weekly", weekday__isnull=False, weekday__gte=0, weekday__lte=6)
                | (~Q(frequency="weekly") & Q(weekday__isnull=True)),
                name="deliverable_series_weekday",
            ),
            _closing_ok(
                "cancelled_at", "cancelled_by", "cancel_reason", "deliverable_series_cancel_ok"
            ),
        ]

    def __str__(self) -> str:
        return self.title


class Deliverable(OrgScopedModel):
    """Algo que hay que entregar en una fecha (C4b, spec 1.1). El estado no se guarda: se deriva
    de las entregas (`deliverable_rules.derive_state`)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project", on_delete=models.PROTECT, related_name="deliverables"
    )
    #: `ENT-NNNN`, por obra. No se modifica nunca.
    code = models.CharField(max_length=20, verbose_name="código")
    title = models.CharField(max_length=300, verbose_name="qué hay que entregar")
    description = models.TextField(blank=True, default="", db_default="")
    origin = models.CharField(max_length=10, choices=DeliverableOrigin.choices)
    source_communication = models.ForeignKey(
        Communication,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="requested_deliverables",
    )
    direction = models.CharField(
        max_length=3, choices=DeliverableDirection.choices, verbose_name="quién entrega"
    )
    counterpart_entity = models.ForeignKey(
        CorrespondenceEntity, on_delete=models.PROTECT, related_name="+"
    )
    #: Solo orienta: el radicado que lo cumple puede ser de otro tipo (spec 1.1).
    expected_type = models.ForeignKey(
        CommunicationType, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    contract_reference = models.CharField(max_length=200, blank=True, default="", db_default="")
    assignee = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="responsable",
    )
    assigned_at = models.DateTimeField(null=True, blank=True)
    due_on = models.DateField(verbose_name="fecha de entrega")
    #: La primera fecha; no cambia al reprogramar (spec 1.1).
    baseline_due_on = models.DateField(verbose_name="fecha inicial")
    task = models.ForeignKey(
        "core.Task", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    series = models.ForeignKey(
        DeliverableSeries,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="occurrences",
    )
    #: La ocurrencia se cambió a mano: editar la serie ya no la toca (spec 1.3, ⚑D17).
    detached = models.BooleanField(default=False, db_default=False, editable=False)
    waived_at = models.DateTimeField(null=True, blank=True)
    waived_by = _author("cerró sin entrega", null=True)
    waived_reason = models.CharField(max_length=500, blank=True, default="", db_default="")
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = _author("anuló", null=True)
    void_reason = models.CharField(max_length=500, blank=True, default="", db_default="")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "deliverable"
        ordering = ["due_on", "code"]
        verbose_name = "entregable"
        verbose_name_plural = "entregables"
        constraints = [
            models.UniqueConstraint(fields=["project", "code"], name="deliverable_code_uq"),
            _choice("origin", DeliverableOrigin, "deliverable_origin"),
            _choice("direction", DeliverableDirection, "deliverable_direction"),
            models.CheckConstraint(
                condition=Q(origin="contract", source_communication__isnull=True)
                | Q(origin="request", source_communication__isnull=False),
                name="deliverable_origin_source",
            ),
            models.CheckConstraint(
                condition=Q(due_on__lte=F("baseline_due_on") + MAX_DELIVERABLE_SHIFT),
                name="deliverable_due_within_ten_years",
            ),
            models.CheckConstraint(
                condition=Q(waived_at__isnull=True) | Q(voided_at__isnull=True),
                name="deliverable_waived_or_voided",
            ),
            _closing_ok("waived_at", "waived_by", "waived_reason", "deliverable_waive_ok"),
            _closing_ok("voided_at", "voided_by", "void_reason", "deliverable_void_ok"),
        ]
        indexes = [
            # "Mis pendientes", el contador y el calendario (⚑D19).
            models.Index(
                fields=["project", "due_on"],
                condition=Q(voided_at__isnull=True, waived_at__isnull=True),
                name="deliverable_open_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.code} {self.title}"


class DeliverableSubmission(OrgScopedModel):
    """El radicado con que se cumple un entregable (C4b, spec 1.2). Puede haber varias (una
    parcial y la completa); una comunicación puede cumplir varios. Desligar la borra y queda en
    la auditoría."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deliverable = models.ForeignKey(
        Deliverable, on_delete=models.PROTECT, related_name="submissions"
    )
    communication = models.ForeignKey(
        Communication, on_delete=models.PROTECT, related_name="deliverable_links"
    )
    linked_by = _author("ligó")
    linked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "deliverable_submission"
        constraints = [
            models.UniqueConstraint(
                fields=["deliverable", "communication"], name="deliverable_submission_uq"
            ),
        ]
```

En `server/suno/core/models/__init__.py`, en el import de `.correspondence` y en `__all__` (en orden alfabético, como los demás), agregar: `BusinessDayAdjust`, `Deliverable`, `DeliverableCounter`, `DeliverableDirection`, `DeliverableOrigin`, `DeliverableSeries`, `DeliverableSubmission`, `SeriesFrequency`.

- [ ] **Step 5: Generar la migración**

```bash
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations core --name correspondence_deliverables"
```

Expected: `server/suno/core/migrations/0042_correspondence_deliverables.py`, con `dependencies = [('core', '0041_correspondence_followup')]`, cuatro `CreateModel` y las restricciones e índice de arriba. Revisar que:
- la condición de `deliverable_due_within_ten_years` quede como `models.Q(('due_on__lte', models.F('baseline_due_on') + datetime.timedelta(days=3653)))`, con `import datetime` arriba;
- los `db_default` estén en `detached`, `description`, `contract_reference`, `waived_reason`, `void_reason`, `interval`, `business_day_adjust`, `cancel_reason` y `last_number`.

Agregar al inicio del archivo, después de la línea `# Generated by Django…`:

```python
"""Correspondencia C4b (ADR-0049): entregables, entregas, series y su contador. Solo tablas
nuevas: la versión anterior corre igual con ellas y la reversa las borra (ADR-0025). Al revertir
se pierden los entregables; las comunicaciones no cambian."""
```

- [ ] **Step 6: Escribir la prueba de la migración**

`server/suno/core/tests/test_correspondence_deliverables_migration.py`:

```python
"""La migración 0042 (correspondencia C4b) se aplica, se deshace y se vuelve a aplicar con datos,
y la versión anterior sigue escribiendo con ella aplicada (ADR-0025)."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0041_correspondence_followup")]
AFTER = [("core", "0042_correspondence_deliverables")]
NEW_TABLES = {"deliverable", "deliverable_submission", "deliverable_series", "deliverable_counter"}


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class DeliverablesMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0042"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_up_down_and_up_again(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        user = old.get_model("core", "AppUser").objects.create(
            username="admin", password="x", org=org
        )
        project = old.get_model("core", "Project").objects.create(
            org=org, name="Obra", created_by=user
        )
        entity = old.get_model("core", "CorrespondenceEntity").objects.create(
            org=org, name="Interventoría", created_by=user
        )
        kind = old.get_model("core", "CommunicationType").objects.create(
            org=org, name="Informe", requires_response=False, response_day_kind="business"
        )

        def communication(apps: Any, sequence: int) -> Any:
            return apps.get_model("core", "Communication").objects.create(
                org_id=org.pk, project_id=project.pk, direction="OUT", year=2026,
                sequence=sequence, filing_number=f"PRY-S-2026-{sequence:04d}", type_id=kind.pk,
                subject="Informe", document_date=date(2026, 3, 20), received_on=date(2026, 3, 20),
                requires_response=False, registered_by_id=user.pk,
            )  # fmt: skip

        new = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        report = communication(new, 1)
        series = new.get_model("core", "DeliverableSeries").objects.create(
            org_id=org.pk, project_id=project.pk, title="Informe mensual", direction="OUT",
            counterpart_entity_id=entity.pk, frequency="monthly", day_of_month=5,
            start_on=date(2026, 4, 5), count=3, created_by_id=user.pk,
        )  # fmt: skip
        found = new.get_model("core", "Deliverable").objects.create(
            org_id=org.pk, project_id=project.pk, code="ENT-0001", title="Informe mensual",
            origin="contract", direction="OUT", counterpart_entity_id=entity.pk,
            due_on=date(2026, 4, 6), baseline_due_on=date(2026, 4, 6), series_id=series.pk,
            created_by_id=user.pk,
        )  # fmt: skip
        new.get_model("core", "DeliverableSubmission").objects.create(
            org_id=org.pk, deliverable_id=found.pk, communication_id=report.pk,
            linked_by_id=user.pk,
        )  # fmt: skip
        new.get_model("core", "DeliverableCounter").objects.create(
            org_id=org.pk, project_id=project.pk, last_number=1
        )
        # La versión anterior, con la 0042 aplicada (despliegue): radica y anula como siempre.
        previous = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        other = communication(previous, 2)
        previous.get_model("core", "Communication").objects.filter(pk=other.pk).update(
            voided_at=timezone.now(), voided_by_id=user.pk, void_reason="Radicada dos veces."
        )

        back = migrate_to(BEFORE)
        self.assertFalse(NEW_TABLES & tables())
        self.assertEqual(back.get_model("core", "Communication").objects.count(), 2)

        again = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        self.assertEqual(again.get_model("core", "Deliverable").objects.count(), 0)
        found = again.get_model("core", "DeliverableCounter").objects.create(
            org_id=org.pk, project_id=project.pk
        )
        self.assertEqual(found.last_number, 0)
```

- [ ] **Step 7: Correr las pruebas**

```bash
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh suno/correspondence/tests/test_deliverable_models.py suno/core/tests/test_correspondence_deliverables_migration.py
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
```

Expected: PASS y `No changes detected`.
- Si `CheckConstraint` con `F + timedelta` no se serializa, escribir la condición en la migración a mano tal como arriba (⚑D12). Se comprobó con Django 5.2.20 y genera `"due_on" <= ("baseline_due_on" + '3653 days 0:00:00'::interval)`.
- Si `makemigrations` pide un valor por defecto para un campo, revisar que el modelo tenga `default` y `db_default`.

- [ ] **Step 8: LINT y commit**

```bash
git add server/suno/core/models server/suno/core/migrations/0042_correspondence_deliverables.py server/suno/correspondence/tests/deliverable_factories.py server/suno/correspondence/tests/test_deliverable_models.py server/suno/core/tests/test_correspondence_deliverables_migration.py
git commit -m "feat(correspondencia): modelo de entregables, entregas, series y su contador

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 3: Políticas y códigos de auditoría

Spec §2 (permisos); ⚑D2 y ⚑D30. La matriz `CAPABILITY_MATRIX` no cambia.

**Files:**
- Modify: `server/suno/core/policies.py`, `server/suno/core/audit.py`
- Test: `server/suno/core/tests/test_policies.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/core/tests/test_policies.py`:

1. En el registro (`_registry`), después del bloque "Correspondencia C4a":

```python
            # Correspondencia C4b: entregables, por obra.
            "can_create_deliverable": project(),
            "can_update_deliverable": project(),
            "can_manage_deliverables": project(),
```

2. Al final del archivo:

```python
class DeliverablePolicyTests(SimpleTestCase):
    """Correspondencia C4b (spec 2, ⚑D2): crear y ligar, Gestor y Colaborador; editar, Gestor y
    Colaborador; reprogramar, cerrar, anular, desligar y las series, solo el Gestor."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.VIEWER}),
            section_access=(
                SectionAccess(
                    section=Section.CORRESPONDENCE, role=role, scope=scope, project_ids=projects
                ),
            ),
        )

    def test_role_matrix(self) -> None:
        site = project()
        #: crear y ligar, editar, gestionar
        cases = {
            SectionRole.MANAGER: (True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, False),
            SectionRole.VIEWER: (False, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_create_deliverable(actor, site),
                        policies.can_update_deliverable(actor, site),
                        policies.can_manage_deliverables(actor, site),
                    ),
                    expected,
                )

    def test_project_scope(self) -> None:
        site, other = project(), project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_manage_deliverables(limited, site))
        self.assertFalse(policies.can_create_deliverable(limited, other))
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_deliverables(limited, other)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/core/tests/test_policies.py`
Expected: FAIL con `AttributeError: module 'suno.core.policies' has no attribute 'can_create_deliverable'` (y `test_registry_covers_every_policy_of_the_module`).

- [ ] **Step 3: Implementar las políticas**

En `server/suno/core/policies.py`:

1. En `__all__`, junto a las de C4a: `"can_create_deliverable"`, `"can_manage_deliverables"`, `"can_update_deliverable"`, `"check_create_deliverable"`, `"check_manage_deliverables"`, `"check_update_deliverable"`.
2. Después de `can_see_escalated_correspondence`:

```python
# Correspondencia C4b (spec 2, ⚑D2): entregables. Siguen el rol de cada obra (#222) y la matriz
# no cambia: el Gestor es el único con `schedule`. Ver y exportar son los de C1; tomar y
# reasignar, los de C4a.


def can_create_deliverable(ctx: RequestContext, project: ProjectResource) -> bool:
    """Crear entregables y series y ligar el radicado que los cumple: Gestor y Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.CREATE)


def can_update_deliverable(ctx: RequestContext, project: ProjectResource) -> bool:
    """Editar qué hay que entregar, la contraparte, la referencia, el tipo y la tarea: Gestor y
    Colaborador."""
    return _correspondence(ctx, project.org_id, project.id, Capability.UPDATE)


def can_manage_deliverables(ctx: RequestContext, project: ProjectResource) -> bool:
    """Reprogramar, cerrar sin entrega, anular, desligar una entrega y editar o cancelar una
    serie: el Gestor (`schedule`, como los plazos de la obra)."""
    return _correspondence(ctx, project.org_id, project.id, Capability.SCHEDULE)
```

3. Al final, con los demás `check_*`:

```python
def check_create_deliverable(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_create_deliverable(ctx, project):
        raise _denial(ctx, project.org_id)


def check_update_deliverable(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_update_deliverable(ctx, project):
        raise _denial(ctx, project.org_id)


def check_manage_deliverables(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_manage_deliverables(ctx, project):
        raise _denial(ctx, project.org_id)
```

- [ ] **Step 4: Códigos de auditoría**

En `server/suno/core/audit.py`, al final de `AuditAction`, después de `CORRESPONDENCE_SETTINGS_CHANGED`:

```python
    # Correspondencia (pieza C4b): entregables y series. Los eventos de un entregable van con
    # `target = deliverable:<id>`; los de una serie, `deliverable_series:<id>`.
    DELIVERABLE_CREATED = "deliverable.created"
    DELIVERABLE_UPDATED = "deliverable.updated"
    DELIVERABLE_RESCHEDULED = "deliverable.rescheduled"
    DELIVERABLE_ASSIGNED = "deliverable.assigned"
    DELIVERABLE_SUBMITTED = "deliverable.submitted"
    DELIVERABLE_UNLINKED = "deliverable.unlinked"
    DELIVERABLE_WAIVED = "deliverable.waived"
    DELIVERABLE_VOIDED = "deliverable.voided"
    DELIVERABLE_EXPORTED = "deliverable.exported"
    DELIVERABLE_SERIES_CREATED = "deliverable_series.created"
    DELIVERABLE_SERIES_UPDATED = "deliverable_series.updated"
    DELIVERABLE_SERIES_CANCELLED = "deliverable_series.cancelled"
```

(Los códigos caben en `AuditEvent.action`, `max_length=64`.)

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/core/tests/test_policies.py suno/core/tests/test_audit.py`
Expected: PASS. Si `test_audit.py` no existe, correr solo `test_policies.py`. Si alguna prueba de `core` lista todos los códigos de `AuditAction`, agregar los doce.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/core/policies.py server/suno/core/audit.py server/suno/core/tests/test_policies.py
git commit -m "feat(correspondencia): políticas y auditoría de los entregables

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Piezas de C4a que reusan los entregables

Sin cambio de comportamiento. Las funciones que la Task 5 necesita pasan a ser públicas y aceptan también un `Deliverable`. Las pruebas de C1 y C4a son la red de seguridad.

**Files:**
- Modify: `server/suno/correspondence/assignees.py`, `server/suno/correspondence/services.py`, `server/suno/correspondence/followup.py`

- [ ] **Step 1: `assignees.py`**

1. Los imports de modelos pasan a incluir `Deliverable`, y se agrega `from django.db.models import Model` (junto al import de `django.db.models` que ya existe).
2. En `__all__`, agregar `"may_assign"`.
3. Reemplazar las firmas de `with_assignee`, `filter_by_assignee` y `effective_assignee_id` (los cuerpos no cambian):

```python
def with_assignee[M: Model](ctx: RequestContext, rows: QuerySet[M]) -> QuerySet[M]:
    """Anota `fu_assignee`: el responsable efectivo, o `NULL`. Sirve para comunicaciones y
    entregables (C4b): los dos tienen `assignee_id` y `project_id`."""


def filter_by_assignee[M: Model](rows: QuerySet[M], value: str, user_id: UUID) -> QuerySet[M]:
    """`rows` viene de `with_assignee`; `value` ya está validado (`MINE`, `NOBODY` o un id)."""


def effective_assignee_id(
    ctx: RequestContext, communication: Communication | Deliverable
) -> UUID | None:
```

4. Renombrar `_may_assign` a `may_assign`, con su llamada en `apply_assignment`, y cambiar su docstring a:

```python
    """Spec 2 de C4a (⚑D2): el Gestor, a cualquiera; el Colaborador toma lo que no tiene
    responsable o suelta lo suyo. También para los entregables (C4b)."""
```

5. En la docstring de `assignable_q`, "Para filas `Communication`" pasa a "Para filas `Communication` o `Deliverable`".

- [ ] **Step 2: `services.py`**

1. Renombrar `_check_assignee_choice` a `check_assignee_choice` (también donde se llama, en `register_communication`) y `_spend` a `spend_nonce` (en `_create`).
2. Agregar `"check_assignee_choice"` y `"spend_nonce"` a `__all__`.
3. `spend_nonce` recibe el mensaje del rechazo, para que el de un entregable no hable de "comunicación". Reemplazarla completa por:

```python
def spend_nonce(ctx: RequestContext, nonce: str, message: str = ALREADY_FILED) -> None:
    """Gasta un `nonce` de formulario (⚑D8 de C1): el segundo envío del mismo formulario se
    rechaza con `message`. También lo usan "Nuevo entregable" y "Nueva serie" (C4b, ⚑D8)."""
    try:
        with transaction.atomic():
            scoped_qs(ctx, CommunicationFormToken).create(
                org_id=ctx.org_id, nonce=nonce, used_by_id=ctx.user_id
            )
    except IntegrityError as exc:
        raise CorrespondenceRejected([message]) from exc
```

- [ ] **Step 3: `followup.py`**

Nada que cambiar en el código: usa `apply_assignment`, que conserva su nombre. Comprobar que no quede ninguna referencia a los nombres viejos:

```bash
git grep -n "_may_assign\|_check_assignee_choice\|_spend(" -- server/suno
```

Expected: nada.

- [ ] **Step 4: Correr las pruebas de C1 a C4a**

Run: `RUN suno/correspondence`
Expected: PASS, el mismo número de pruebas que en la línea base.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/assignees.py server/suno/correspondence/services.py
git commit -m "refactor(correspondencia): responsable y nonce reutilizables por los entregables

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 5: Servicios de un entregable

Spec §2: `create_deliverable`, `create_from_communication`, `update_deliverable`, `reschedule`, `assign`, `take`, `release`, `waive` y `void`. ⚑D4, ⚑D6, ⚑D8, ⚑D9, ⚑D11, ⚑D17, ⚑D26 y ⚑D28. Las entregas van en la Task 6.

**Files:**
- Create: `server/suno/correspondence/deliverables.py`
- Test: `server/suno/correspondence/tests/test_deliverable_services.py`, `server/suno/correspondence/tests/test_deliverable_concurrency.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_services.py`:

```python
"""Correspondencia C4b, spec 2 y 4.2, 4.6 y 4.7: crear (también desde un oficio), editar,
reprogramar, responsable, cerrar sin entrega y anular."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Deliverable, DeliverableSeries, Project, Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverables import (
    ALREADY_CREATED,
    DeliverableData,
    DeliverableEdit,
    assign_deliverable,
    create_deliverable,
    current_state,
    edit_of,
    release_deliverable,
    request_proposal,
    reschedule,
    take_deliverable,
    update_deliverable,
    void_deliverable,
    waive_deliverable,
)
from suno.correspondence.followup import set_project_settings
from suno.correspondence.services import EditConflict

from .deliverable_factories import item
from .factories import TODAY, corr_world, outbound, register
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

DUE = date(2026, 4, 6)


class DeliverableCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def data(self, **values: Any) -> DeliverableData:
        found: dict[str, Any] = {
            "title": "Informe mensual de avance", "direction": "OUT",
            "counterpart_entity_id": self.w.supervisor.pk, "due_on": DUE,
        }  # fmt: skip
        found.update(values)
        return DeliverableData(**found)

    def create(self, user: Any = None, **values: Any) -> Deliverable:
        return create_deliverable(self.w.ctx(user), self.w.project, self.data(**values))

    def rejected(self, action: Any) -> list[str]:
        with self.assertRaises(CorrespondenceRejected) as caught:
            action()
        return caught.exception.errors

    def task(self, project: Project | None = None, **values: Any) -> Task:
        fields: dict[str, Any] = {
            "org": self.w.org, "project": project or self.w.project, "uid": Task.objects.count() + 1,
            "outline_number": "1", "outline_level": 1, "sort_order": 1, "name": "Cimentación",
            "finish": date(2026, 4, 1),
        }  # fmt: skip
        fields.update(values)
        return Task.objects.create(**fields)


@skip_without_db
class CreateTests(DeliverableCase):
    def test_codes_are_consecutive_per_project(self) -> None:
        first, second = self.create(), self.create()
        other = create_deliverable(self.w.ctx(), self.w.other_project, self.data())
        self.assertEqual([first.code, second.code, other.code], ["ENT-0001", "ENT-0002", "ENT-0001"])
        self.assertEqual((first.origin, first.baseline_due_on, first.source_communication_id),
                         ("contract", DUE, None))  # fmt: skip
        event = AuditEvent.objects.get(target=f"deliverable:{first.pk}")
        self.assertEqual((event.action, event.metadata["code"]), ("deliverable.created", "ENT-0001"))

    def test_a_rollback_gives_the_number_back(self) -> None:
        with (
            mock.patch("suno.correspondence.deliverables.audit.record", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.create()
        self.assertEqual(self.create().code, "ENT-0001")

    def test_the_same_form_twice(self) -> None:
        ctx = self.w.ctx()
        create_deliverable(ctx, self.w.project, self.data(), nonce="n-1")
        errors = self.rejected(
            lambda: create_deliverable(ctx, self.w.project, self.data(), nonce="n-1")
        )
        self.assertEqual(errors, [ALREADY_CREATED])
        self.assertEqual(Deliverable.objects.count(), 1)

    def test_what_is_checked(self) -> None:
        errors = self.rejected(
            lambda: self.create(title=" ", counterpart_entity_id=None, due_on=None, direction="X")
        )
        self.assertEqual(len(errors), 4)
        self.assertIn("revisa el año", self.rejected(lambda: self.create(due_on=date(2036, 3, 21)))[0])
        self.w.supervisor.is_active = False
        self.w.supervisor.save()
        self.assertEqual(self.rejected(self.create), ["Elige una contraparte activa del directorio."])

    def test_the_task_is_of_this_project_and_current(self) -> None:
        mine = self.task()
        found = self.create(task_id=mine.pk)
        self.assertEqual(found.task_id, mine.pk)
        other = self.task(project=self.w.other_project)
        self.assertEqual(
            self.rejected(lambda: self.create(task_id=other.pk)),
            ["La tarea debe ser del cronograma de esta obra."],
        )

    def test_who_can_create_and_choose_the_responsible(self) -> None:
        w = self.w
        with self.assertRaises(PermissionDenied):
            self.create(user=w.viewer)
        self.assertEqual(self.create(user=w.contributor, assignee_id=w.contributor.pk).assignee,
                         w.contributor)  # fmt: skip
        with self.assertRaises(PermissionDenied):
            self.create(user=w.contributor, assignee_id=w.viewer.pk)
        set_project_settings(w.ctx(), w.project, w.viewer.pk)
        self.assertEqual(self.create(user=w.contributor, assignee_id=w.viewer.pk).assignee, w.viewer)


@skip_without_db
class FromCommunicationTests(DeliverableCase):
    def test_from_an_inbound_request(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), assignee=w.contributor, subject="Remitir cronograma")
        proposal = request_proposal(w.ctx(), w.project, oficio)
        self.assertEqual(
            proposal,
            {"title": "Remitir cronograma", "direction": "OUT", "counterpart": str(w.supervisor.pk),
             "due_on": date(2026, 3, 27), "assignee": str(w.contributor.pk)},
        )  # fmt: skip
        found = create_deliverable(
            w.ctx(), w.project, self.data(), source_communication_id=oficio.pk
        )
        self.assertEqual((found.origin, found.source_communication_id), ("request", oficio.pk))
        event = AuditEvent.objects.get(action="deliverable.created")
        self.assertEqual(event.metadata["communication"], str(oficio.pk))

    def test_from_an_outbound_request_we_wait_for_it(self) -> None:
        w = self.w
        sent = register(w, outbound(w, requires_response=True, response_due_on=date(2026, 4, 8)))
        proposal = request_proposal(w.ctx(), w.project, sent)
        self.assertEqual((proposal["direction"], proposal["counterpart"]),
                         ("IN", str(w.supervisor.pk)))  # fmt: skip

    def test_a_voided_or_foreign_communication(self) -> None:
        w = self.w
        voided = comm(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
                      void_reason="Radicada dos veces.")  # fmt: skip
        self.assertEqual(
            self.rejected(lambda: create_deliverable(
                w.ctx(), w.project, self.data(), source_communication_id=voided.pk
            )),
            ["La comunicación está anulada: no pide nada."],
        )  # fmt: skip
        foreign = comm(w, TODAY, project=w.other_project)
        with self.assertRaises(Http404):
            create_deliverable(w.ctx(), w.project, self.data(), source_communication_id=foreign.pk)


@skip_without_db
class UpdateTests(DeliverableCase):
    def edit(self, found: Deliverable, user: Any = None, **values: Any) -> Deliverable:
        shown = values.pop("shown", edit_of(found))
        data = DeliverableEdit(**{**edit_of(found).__dict__, **values})
        return update_deliverable(self.w.ctx(user), self.w.project, found.pk, data, shown=shown)

    def test_edits_and_marks_a_series_occurrence(self) -> None:
        series = DeliverableSeries.objects.create(
            org=self.w.org, project=self.w.project, title="Informe", direction="OUT",
            counterpart_entity=self.w.supervisor, frequency="monthly", day_of_month=6,
            start_on=DUE, count=1, created_by=self.w.admin,
        )  # fmt: skip
        found = item(self.w, DUE, series=series)
        saved = self.edit(found, user=self.w.contributor, title="Informe de marzo",
                          counterpart_entity_id=self.w.supplier.pk)  # fmt: skip
        self.assertEqual((saved.title, saved.counterpart_entity_id, saved.detached),
                         ("Informe de marzo", self.w.supplier.pk, True))  # fmt: skip
        event = AuditEvent.objects.get(action="deliverable.updated")
        self.assertEqual(event.metadata["changed"], ["title", "counterpart_entity_id"])

    def test_an_old_form_does_not_overwrite(self) -> None:
        found = item(self.w, DUE, description="Línea 1\nLínea 2")
        old = edit_of(found)
        self.edit(found, title="Cambio de otra persona")
        found.refresh_from_db()
        with self.assertRaises(EditConflict) as caught:
            self.edit(found, shown=old, contract_reference="Cláusula 7.3")
        self.assertIn("qué hay que entregar", caught.exception.errors[0])
        # El navegador manda los saltos de línea como \r\n: no es un cambio.
        crlf = DeliverableEdit(**{**old.__dict__, "title": found.title,
                                  "description": "Línea 1\r\nLínea 2"})  # fmt: skip
        self.assertEqual(self.edit(found, shown=crlf, contract_reference="7.3").contract_reference,
                         "7.3")  # fmt: skip

    def test_viewer_and_voided(self) -> None:
        found = item(self.w, DUE)
        with self.assertRaises(PermissionDenied):
            self.edit(found, user=self.w.viewer, title="x" * 20)
        Deliverable.objects.filter(pk=found.pk).update(
            voided_at=timezone.now(), voided_by=self.w.admin, void_reason="Creado dos veces."
        )
        self.assertEqual(self.rejected(lambda: self.edit(found, title="Otro título")),
                         ["Un entregable anulado no se edita."])  # fmt: skip


@skip_without_db
class RescheduleTests(DeliverableCase):
    def move(self, found: Deliverable, new: date, user: Any = None, shown: date | None = None) -> Any:
        return reschedule(self.w.ctx(user), self.w.project, found.pk, new,
                          "La interventoría amplió el plazo.", shown_due=shown or found.due_on)  # fmt: skip

    def test_moves_the_date_and_keeps_the_first_one(self) -> None:
        found = item(self.w, date(2026, 3, 18))  # vencido
        saved = self.move(found, date(2026, 3, 27))
        self.assertEqual((saved.due_on, saved.baseline_due_on), (date(2026, 3, 27), date(2026, 3, 18)))
        event = AuditEvent.objects.get(action="deliverable.rescheduled")
        self.assertEqual((event.metadata["before"], event.metadata["after"]),
                         ("2026-03-18", "2026-03-27"))  # fmt: skip
        # También se adelanta, pero no antes de hoy.
        self.assertEqual(self.move(saved, TODAY).due_on, TODAY)

    def test_rules(self) -> None:
        found = item(self.w, DUE)
        self.assertIn("ya vence", self.rejected(lambda: self.move(found, DUE))[0])
        self.assertIn("anterior a hoy", self.rejected(lambda: self.move(found, TODAY - timedelta(days=1)))[0])
        self.assertIn("10 años", self.rejected(lambda: self.move(found, date(2036, 4, 7)))[0])
        with self.assertRaises(EditConflict):
            self.move(found, date(2026, 4, 10), shown=date(2026, 4, 1))
        with self.assertRaises(PermissionDenied):
            self.move(found, date(2026, 4, 10), user=self.w.contributor)
        Deliverable.objects.filter(pk=found.pk).update(
            waived_at=timezone.now(), waived_by=self.w.admin, waived_reason="Ya no se pide."
        )
        self.assertIn("pendiente o vencido", self.rejected(lambda: self.move(found, date(2026, 4, 10)))[0])


@skip_without_db
class ResponsibleTests(DeliverableCase):
    def test_take_release_and_assign(self) -> None:
        w = self.w
        found = item(w, DUE)
        ctx = w.ctx(w.contributor)
        self.assertEqual(take_deliverable(ctx, w.project, found.pk).assignee, w.contributor)
        self.assertEqual(self.rejected(lambda: take_deliverable(w.ctx(), w.project, found.pk)),
                         [f"Ya lo tomó {w.contributor}."])  # fmt: skip
        self.assertIsNone(release_deliverable(ctx, w.project, found.pk).assignee)
        self.assertEqual(self.rejected(lambda: release_deliverable(ctx, w.project, found.pk)),
                         ["Ya estaba sin responsable."])  # fmt: skip
        with self.assertRaises(PermissionDenied):
            assign_deliverable(ctx, w.project, found.pk, w.viewer.pk)
        self.assertEqual(assign_deliverable(w.ctx(), w.project, found.pk, w.viewer.pk).assignee,
                         w.viewer)  # fmt: skip
        with self.assertRaises(PermissionDenied):
            take_deliverable(w.ctx(w.viewer), w.project, found.pk)
        self.assertEqual(AuditEvent.objects.filter(action="deliverable.assigned").count(), 3)


@skip_without_db
class CloseTests(DeliverableCase):
    REASON = "La interventoría ya no lo pide."

    def test_waive_only_an_open_one(self) -> None:
        w = self.w
        found = item(w, DUE)
        with self.assertRaises(PermissionDenied):
            waive_deliverable(w.ctx(w.contributor), w.project, found.pk, self.REASON)
        self.assertIn("al menos 10", self.rejected(
            lambda: waive_deliverable(w.ctx(), w.project, found.pk, "corto"))[0])  # fmt: skip
        saved = waive_deliverable(w.ctx(), w.project, found.pk, self.REASON)
        self.assertEqual(current_state(w.ctx(), saved, TODAY), "waived")
        self.assertIn("pendiente o vencido", self.rejected(
            lambda: waive_deliverable(w.ctx(), w.project, found.pk, self.REASON))[0])  # fmt: skip
        self.assertEqual(self.rejected(
            lambda: void_deliverable(w.ctx(), w.project, found.pk, self.REASON)),
            ["Un entregable cerrado sin entrega no se anula."])  # fmt: skip

    def test_void(self) -> None:
        w = self.w
        found = item(w, DUE)
        saved = void_deliverable(w.ctx(), w.project, found.pk, "Se creó dos veces.")
        self.assertEqual(current_state(w.ctx(), saved, TODAY), "void")
        self.assertEqual(self.rejected(
            lambda: void_deliverable(w.ctx(), w.project, found.pk, "Se creó dos veces.")),
            ["El entregable ya está anulado."])  # fmt: skip

    def test_another_project_or_organization_is_404(self) -> None:
        w = self.w
        found = item(w, DUE, project=w.other_project)
        with self.assertRaises(Http404):
            void_deliverable(w.ctx(), w.project, found.pk, self.REASON)
        other = corr_world("Ajena")
        with self.assertRaises(Http404):
            void_deliverable(other.ctx(), other.project, found.pk, self.REASON)
```

`server/suno/correspondence/tests/test_deliverable_concurrency.py`:

```python
"""Correspondencia C4b, spec 4.2: cuatro creaciones a la vez no repiten código. Requiere
`TransactionTestCase`, como `test_concurrency.py` de C1."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase

from suno.core.models import Deliverable, DeliverableCounter
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverables import DeliverableData, create_deliverable

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CodeRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def race(self, *actions: Callable[[], object]) -> list[str]:
        barrier = threading.Barrier(len(actions))

        def run(action: Callable[[], object]) -> str:
            try:
                barrier.wait(timeout=10)
                action()
                return "ok"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return [f.result() for f in [pool.submit(run, a) for a in actions]]

    def test_four_at_once_take_four_codes(self) -> None:
        data = DeliverableData(
            title="Informe", direction="OUT", counterpart_entity_id=self.w.supervisor.pk,
            due_on=TODAY,
        )  # fmt: skip

        def create() -> object:
            return create_deliverable(self.w.ctx(), self.w.project, data)

        self.assertEqual(self.race(create, create, create, create), ["ok"] * 4)
        codes = sorted(Deliverable.objects.values_list("code", flat=True))
        self.assertEqual(codes, [f"ENT-000{n}" for n in range(1, 5)])
        self.assertEqual(DeliverableCounter.objects.get().last_number, 4)
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_services.py suno/correspondence/tests/test_deliverable_concurrency.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.deliverables'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/deliverables.py`:

```python
"""Entregables de una obra (correspondencia C4b, spec 1 y 2).

- Todo en `transaction.atomic`, con `scoped_qs` y la auditoría en la misma transacción. Orden de
  bloqueos (ADR-0035): proyecto → `nonce` → contador → entregable → comunicación. Las políticas
  se revisan antes de bloquear.
- El código `ENT-NNNN` sale de `DeliverableCounter` bajo el bloqueo (⚑D9): sin repetidos, y un
  `rollback` devuelve el número.
- Un entregable se cumple siempre con un radicado de la misma obra (spec 1.2). SUNO no envía
  correos: lo que vence se ve en "Mis pendientes".
- `detached` (⚑D17): una ocurrencia de una serie que alguien cambió a mano. Editar la serie ya
  no la toca.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from datetime import date
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationRecipientEntity,
    CommunicationType,
    CorrespondenceEntity,
    Deliverable,
    DeliverableCounter,
    DeliverableOrigin,
    DeliverableSeries,
    DeliverableSubmission,
    Project,
    Task,
)
from suno.core.policies import (
    can_create_deliverable,
    can_manage_deliverables,
    can_take_correspondence,
    can_update_deliverable,
)
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project

from .assignees import (
    Assignable,
    check_assignee,
    default_assignee_id,
    effective_assignee_id,
    may_assign,
)
from .common import CorrespondenceRejected, clean_reason
from .deadlines import latest_due
from .deliverable_rules import OPEN_STATES, derive_state
from .services import EditConflict, check_assignee_choice, spend_nonce
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALREADY_CREATED",
    "EDIT_LABELS",
    "DeliverableData",
    "DeliverableEdit",
    "apply_deliverable_assignment",
    "assign_deliverable",
    "check_references",
    "clean_text",
    "create_deliverable",
    "current_state",
    "data_errors",
    "deliverable_code",
    "edit_of",
    "first_submitted_on",
    "lock_counter",
    "locked_deliverable",
    "next_codes",
    "release_deliverable",
    "request_proposal",
    "reschedule",
    "take_codes",
    "take_deliverable",
    "text_errors",
    "update_deliverable",
    "void_deliverable",
    "waive_deliverable",
]

MAX_TITLE = 300
MAX_DESCRIPTION = 5000
MAX_REFERENCE = 200
CODE_PREFIX = "ENT"
ALREADY_CREATED = "Este entregable ya se creó: el formulario se envió dos veces."
#: Lo que dice "Editar" de cada campo que cambió mientras alguien editaba (⚑D26).
EDIT_LABELS = {
    "title": "qué hay que entregar",
    "counterpart_entity_id": "la contraparte",
    "description": "la descripción",
    "contract_reference": "la referencia del contrato",
    "expected_type_id": "el tipo de comunicación",
    "task_id": "la tarea",
}


def clean_text(text: str) -> str:
    """Sin espacios en los extremos y con los saltos de línea del navegador (`\\r\\n`) como
    `\\n`: así se guarda y así se compara lo que mostró un formulario (⚑D26)."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


@dataclass(frozen=True)
class DeliverableData:
    """Lo que se escribe al crear (spec 1.1, ⚑D5). El origen sale de dónde se crea (⚑D4)."""

    title: str
    direction: str
    counterpart_entity_id: UUID | None
    due_on: date | None
    assignee_id: UUID | None = None
    description: str = ""
    contract_reference: str = ""
    expected_type_id: UUID | None = None
    task_id: UUID | None = None


@dataclass(frozen=True)
class DeliverableEdit:
    """Lo que se edita (spec 2 y ⚑D28). También es lo que "mostró" un formulario (⚑D26)."""

    title: str
    counterpart_entity_id: UUID | None
    description: str = ""
    contract_reference: str = ""
    expected_type_id: UUID | None = None
    task_id: UUID | None = None

    def cleaned(self) -> DeliverableEdit:
        return replace(
            self,
            title=clean_text(self.title),
            description=clean_text(self.description),
            contract_reference=clean_text(self.contract_reference),
        )


def edit_of(deliverable: Deliverable) -> DeliverableEdit:
    return DeliverableEdit(
        title=deliverable.title,
        counterpart_entity_id=deliverable.counterpart_entity_id,
        description=deliverable.description,
        contract_reference=deliverable.contract_reference,
        expected_type_id=deliverable.expected_type_id,
        task_id=deliverable.task_id,
    )


def deliverable_code(number: int) -> str:
    """`ENT-0001`; pasados 9999 crece a 5 dígitos, como el radicado (⚑D9)."""
    return f"{CODE_PREFIX}-{number:04d}"


def text_errors(title: str, description: str, reference: str) -> list[str]:
    errors: list[str] = []
    text = clean_text(title)
    if not text:
        errors.append("Escribe qué hay que entregar.")
    elif len(text) > MAX_TITLE:
        errors.append(f"«Qué hay que entregar» pasa de {MAX_TITLE} caracteres.")
    if len(clean_text(description)) > MAX_DESCRIPTION:
        errors.append(f"La descripción pasa de {MAX_DESCRIPTION} caracteres.")
    if len(clean_text(reference)) > MAX_REFERENCE:
        errors.append(f"La referencia del contrato pasa de {MAX_REFERENCE} caracteres.")
    return errors


def data_errors(data: DeliverableData, today: date) -> list[str]:
    """Lo que se revisa sin la BD."""
    errors = text_errors(data.title, data.description, data.contract_reference)
    if data.direction not in (INBOUND, OUTBOUND):
        errors.append("Elige quién entrega: nosotros o la contraparte.")
    if data.counterpart_entity_id is None:
        errors.append("Elige la contraparte.")
    if data.due_on is None:
        errors.append("Elige la fecha de entrega.")
    elif data.due_on > latest_due(today):
        errors.append(
            f"La fecha de entrega no puede pasar del {latest_due(today):%d/%m/%Y}: revisa el año."
        )
    return errors


def check_references(
    ctx: RequestContext,
    project: Project,
    *,
    entity_id: UUID | None,
    type_id: UUID | None,
    task_id: UUID | None,
    keep: Deliverable | DeliverableSeries | None = None,
) -> None:
    """Contraparte activa del directorio, tipo activo y tarea vigente del cronograma de esta obra
    (⚑D27). Al editar se aceptan los que `keep` ya usa aunque ya no estén activos o la tarea se
    haya retirado."""
    errors: list[str] = []
    if entity_id is not None:
        entity = scoped_qs(ctx, CorrespondenceEntity).filter(pk=entity_id).first()
        kept = keep is not None and keep.counterpart_entity_id == entity_id
        if entity is None or (not entity.is_active and not kept):
            errors.append("Elige una contraparte activa del directorio.")
    if type_id is not None:
        kind = scoped_qs(ctx, CommunicationType).filter(pk=type_id).first()
        kept = keep is not None and keep.expected_type_id == type_id
        if kind is None or (not kind.is_active and not kept):
            errors.append("Elige un tipo de comunicación activo.")
    if task_id is not None:
        task = scoped_qs(ctx, Task).filter(pk=task_id, project=project).first()
        kept = keep is not None and keep.task_id == task_id
        if task is None:
            errors.append("La tarea debe ser del cronograma de esta obra.")
        elif task.retired_in_id is not None and not kept:
            errors.append("Esa tarea ya no está en el cronograma vigente de la obra.")
    if errors:
        raise CorrespondenceRejected(errors)


def lock_counter(ctx: RequestContext, project: Project) -> DeliverableCounter:
    """El contador de la obra, bloqueado; con el proyecto ya bloqueado, crearlo no compite
    (⚑D9). Va antes de bloquear entregables (orden de bloqueos)."""
    counter, _ = (
        scoped_qs(ctx, DeliverableCounter)
        .select_for_update()
        .get_or_create(org_id=ctx.org_id, project=project, defaults={"last_number": 0})
    )
    return counter


def take_codes(counter: DeliverableCounter, count: int) -> list[str]:
    """`count` códigos seguidos de un contador ya bloqueado."""
    first = counter.last_number + 1
    counter.last_number += count
    counter.save(update_fields=["last_number"])
    return [deliverable_code(number) for number in range(first, first + count)]


def next_codes(ctx: RequestContext, project: Project, count: int) -> list[str]:
    """`count` códigos seguidos de la obra, con el proyecto ya bloqueado (⚑D9)."""
    return take_codes(lock_counter(ctx, project), count)


def locked_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    found = (
        scoped_qs(ctx, Deliverable)
        .select_for_update()
        .filter(pk=deliverable_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


def first_submitted_on(ctx: RequestContext, deliverable: Deliverable) -> date | None:
    """`received_on` de la primera entrega cuya comunicación no está anulada (⚑D10)."""
    found: date | None = (
        scoped_qs(ctx, DeliverableSubmission)
        .filter(deliverable=deliverable, communication__voided_at__isnull=True)
        .order_by("communication__received_on")
        .values_list("communication__received_on", flat=True)
        .first()
    )
    return found


def current_state(ctx: RequestContext, deliverable: Deliverable, today: date) -> str:
    return derive_state(
        voided=deliverable.voided_at is not None,
        waived=deliverable.waived_at is not None,
        due=deliverable.due_on,
        first_submitted_on=first_submitted_on(ctx, deliverable),
        today=today,
    )


def _record(ctx: RequestContext, action: str, deliverable: Deliverable, **extra: Any) -> None:
    audit.record(
        ctx,
        action=action,
        target=f"deliverable:{deliverable.pk}",
        metadata={"project": str(deliverable.project_id), "code": deliverable.code, **extra},
    )


def _touch(deliverable: Deliverable) -> list[str]:
    """Marca como cambiada a mano una ocurrencia de una serie (⚑D17). Devuelve el campo que
    hay que sumar a `update_fields`."""
    if deliverable.series_id is None or deliverable.detached:
        return []
    deliverable.detached = True
    return ["detached"]


def _source(ctx: RequestContext, project: Project, communication_id: UUID) -> Communication:
    """La comunicación que pide el entregable: de la obra y sin anular. No se bloquea: anularla
    también bloquea el proyecto, que ya tenemos."""
    found = scoped_qs(ctx, Communication).filter(pk=communication_id, project=project).first()
    if found is None:
        raise Http404
    if found.voided_at is not None:
        raise CorrespondenceRejected(["La comunicación está anulada: no pide nada."])
    return found


def create_deliverable(
    ctx: RequestContext,
    project: Project,
    data: DeliverableData,
    *,
    nonce: str = "",
    source_communication_id: UUID | None = None,
) -> Deliverable:
    """Spec 2, `create_deliverable` y `create_from_communication`. Con
    `source_communication_id` es un entregable pedido en esa comunicación (⚑D4)."""
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    errors = data_errors(data, timezone.localdate())
    if errors:
        raise CorrespondenceRejected(errors)
    check_assignee_choice(ctx, project, data.assignee_id)
    with transaction.atomic():
        lock_project(ctx, project)
        if nonce:
            spend_nonce(ctx, nonce, ALREADY_CREATED)
        check_references(
            ctx,
            project,
            entity_id=data.counterpart_entity_id,
            type_id=data.expected_type_id,
            task_id=data.task_id,
        )
        assignee = check_assignee(ctx, project, data.assignee_id)
        source = (
            _source(ctx, project, source_communication_id)
            if source_communication_id is not None
            else None
        )
        (code,) = next_codes(ctx, project, 1)
        origin = DeliverableOrigin.REQUEST if source is not None else DeliverableOrigin.CONTRACT
        deliverable = scoped_qs(ctx, Deliverable).create(
            org_id=ctx.org_id,
            project=project,
            code=code,
            title=clean_text(data.title),
            description=clean_text(data.description),
            origin=str(origin),
            source_communication=source,
            direction=data.direction,
            counterpart_entity_id=data.counterpart_entity_id,
            expected_type_id=data.expected_type_id,
            contract_reference=clean_text(data.contract_reference),
            assignee=assignee,
            assigned_at=timezone.now() if assignee is not None else None,
            due_on=data.due_on,
            baseline_due_on=data.due_on,
            task_id=data.task_id,
            created_by_id=ctx.user_id,
        )
        extra: dict[str, Any] = (
            {"communication": str(source.pk), "filing_number": source.filing_number}
            if source is not None
            else {}
        )
        _record(
            ctx,
            AuditAction.DELIVERABLE_CREATED,
            deliverable,
            due=str(data.due_on),
            assignee=str(assignee.pk) if assignee is not None else None,
            **extra,
        )
    return deliverable


def request_proposal(
    ctx: RequestContext, project: Project, communication: Communication
) -> dict[str, Any]:
    """⚑D6: lo que se precarga al crear un entregable desde una comunicación. Lo que nos piden
    en una entrante lo entregamos nosotros, y al revés. La vista comprueba que quien crea pueda
    elegir ese responsable."""
    if communication.direction == INBOUND:
        direction, entity = OUTBOUND, communication.sender_entity_id
    else:
        direction = INBOUND
        entity = (
            scoped_qs(ctx, CommunicationRecipientEntity)
            .filter(communication=communication, is_primary=True)
            .values_list("entity_id", flat=True)
            .first()
        )
    assignee = effective_assignee_id(ctx, communication) or default_assignee_id(ctx, project)
    return {
        "title": communication.subject[:MAX_TITLE],
        "direction": direction,
        "counterpart": str(entity or ""),
        "due_on": communication.response_due_on,
        "assignee": str(assignee or ""),
    }


def update_deliverable(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    data: DeliverableEdit,
    *,
    shown: DeliverableEdit | None = None,
) -> Deliverable:
    """Spec 2 y ⚑D28: qué, contraparte, descripción, referencia, tipo y tarea. `shown`: lo que
    mostró el formulario; si ya no es lo actual, `EditConflict` y no se guarda nada (⚑D26)."""
    if not can_update_deliverable(ctx, project):
        raise PermissionDenied
    errors = text_errors(data.title, data.description, data.contract_reference)
    if data.counterpart_entity_id is None:
        errors.append("Elige la contraparte.")
    if errors:
        raise CorrespondenceRejected(errors)
    values = data.cleaned()
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if deliverable.voided_at is not None:
            raise CorrespondenceRejected(["Un entregable anulado no se edita."])
        current = edit_of(deliverable)
        if shown is not None:
            seen = shown.cleaned()
            moved = [
                EDIT_LABELS[f.name]
                for f in fields(current)
                if getattr(current, f.name) != getattr(seen, f.name)
            ]
            if moved:
                raise EditConflict(
                    [f"Mientras editabas, alguien cambió {', '.join(moved)}: revisa y guarda."]
                )
        check_references(
            ctx,
            project,
            entity_id=values.counterpart_entity_id,
            type_id=values.expected_type_id,
            task_id=values.task_id,
            keep=deliverable,
        )
        changed = [
            f.name for f in fields(values) if getattr(values, f.name) != getattr(current, f.name)
        ]
        if not changed:
            return deliverable
        for name in changed:
            setattr(deliverable, name, getattr(values, name))
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(update_fields=[*changed, *_touch(deliverable), "updated_by", "updated_at"])
        _record(ctx, AuditAction.DELIVERABLE_UPDATED, deliverable, changed=changed)
    return deliverable


def reschedule(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    new_due_on: date,
    reason: str,
    *,
    shown_due: date,
) -> Deliverable:
    """Spec 2 y ⚑D11: el Gestor cambia la fecha de un entregable abierto, con motivo. La fecha
    inicial no cambia: el corrimiento es la diferencia."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la reprogramación")
    today = timezone.localdate()
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if current_state(ctx, deliverable, today) not in OPEN_STATES:
            raise CorrespondenceRejected(["Solo se reprograma un entregable pendiente o vencido."])
        before = deliverable.due_on
        if shown_due != before:
            raise EditConflict(
                [f"La fecha cambió mientras tanto: ahora es el {before:%d/%m/%Y}. Revísala."]
            )
        if new_due_on == before:
            raise CorrespondenceRejected([f"El entregable ya vence el {before:%d/%m/%Y}."])
        if new_due_on < today:
            raise CorrespondenceRejected(["La nueva fecha no puede ser anterior a hoy."])
        limit = latest_due(deliverable.baseline_due_on)
        if new_due_on > limit:
            raise CorrespondenceRejected(
                [
                    f"La nueva fecha no puede pasar del {limit:%d/%m/%Y}, 10 años después de la "
                    "fecha inicial: revisa el año."
                ]
            )
        deliverable.due_on = new_due_on
        deliverable.updated_by_id = ctx.user_id
        deliverable.save(update_fields=["due_on", *_touch(deliverable), "updated_by", "updated_at"])
        _record(
            ctx,
            AuditAction.DELIVERABLE_RESCHEDULED,
            deliverable,
            before=before.isoformat(),
            after=new_due_on.isoformat(),
            reason=text,
        )
    return deliverable


def apply_deliverable_assignment(
    ctx: RequestContext, project: Project, deliverable: Deliverable, user_id: UUID | None
) -> bool:
    """Las reglas de C4a (`assignees.may_assign`) con el entregable ya bloqueado. Sin cambio no
    hace nada (`False`)."""
    if deliverable.assignee_id == user_id:
        return False
    if deliverable.voided_at is not None:
        raise CorrespondenceRejected(["Un entregable anulado no se asigna."])
    if not may_assign(ctx, project, effective_assignee_id(ctx, deliverable), user_id):
        raise PermissionDenied
    user = check_assignee(ctx, project, user_id)
    before = deliverable.assignee
    deliverable.assignee = user
    deliverable.assigned_at = timezone.now() if user is not None else None
    deliverable.save(update_fields=["assignee", "assigned_at", *_touch(deliverable)])
    _record(
        ctx,
        AuditAction.DELIVERABLE_ASSIGNED,
        deliverable,
        **{
            "from": str(before.pk) if before is not None else None,
            "from_name": str(before) if before is not None else None,
            "to": str(user.pk) if user is not None else None,
            "to_name": str(user) if user is not None else None,
        },
    )
    return True


def _may_touch(ctx: RequestContext, project: Project) -> None:
    """Quien no puede ni tomar uno libre no cambia ningún responsable (como C4a)."""
    if not can_take_correspondence(ctx, Assignable(project.org_id, project.pk, None)):
        raise PermissionDenied


def assign_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID, user_id: UUID | None
) -> Deliverable:
    """Asignar, reasignar o quitar el responsable (`None`): el Gestor, a cualquiera."""
    _may_touch(ctx, project)
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        apply_deliverable_assignment(ctx, project, deliverable, user_id)
    return deliverable


def _take_or_release(
    ctx: RequestContext, project: Project, deliverable_id: UUID, *, taking: bool
) -> Deliverable:
    _may_touch(ctx, project)
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        effective = effective_assignee_id(ctx, deliverable)
        if effective is not None and effective != ctx.user_id:
            name = deliverable.assignee
            raise CorrespondenceRejected(
                [f"Ya lo tomó {name}." if taking else f"Ahora lo tiene {name}: no se soltó."]
            )
        if effective is None and not taking:
            raise CorrespondenceRejected(["Ya estaba sin responsable."])
        apply_deliverable_assignment(ctx, project, deliverable, ctx.user_id if taking else None)
    return deliverable


def take_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    """«Tomarlo»: solo si no tiene responsable o ya es de quien lo toma (como C4a)."""
    return _take_or_release(ctx, project, deliverable_id, taking=True)


def release_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID
) -> Deliverable:
    """«Soltarlo»: solo el propio."""
    return _take_or_release(ctx, project, deliverable_id, taking=False)


def waive_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID, reason: str
) -> Deliverable:
    """Cerrar sin entrega (spec 2): el Gestor, un entregable pendiente o vencido (⚑D10)."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "del cierre")
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if current_state(ctx, deliverable, timezone.localdate()) not in OPEN_STATES:
            raise CorrespondenceRejected(
                ["Solo se cierra sin entrega un entregable pendiente o vencido."]
            )
        deliverable.waived_at = timezone.now()
        deliverable.waived_by_id = ctx.user_id
        deliverable.waived_reason = text
        deliverable.save(update_fields=["waived_at", "waived_by", "waived_reason"])
        _record(ctx, AuditAction.DELIVERABLE_WAIVED, deliverable, reason=text)
    return deliverable


def void_deliverable(
    ctx: RequestContext, project: Project, deliverable_id: UUID, reason: str
) -> Deliverable:
    """Anular (spec 2): el Gestor. El código queda ocupado; no cuenta en "Mis pendientes"."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la anulación")
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        if deliverable.voided_at is not None:
            raise CorrespondenceRejected(["El entregable ya está anulado."])
        if deliverable.waived_at is not None:
            # El CHECK `deliverable_waived_or_voided` daría un 500.
            raise CorrespondenceRejected(["Un entregable cerrado sin entrega no se anula."])
        deliverable.voided_at = timezone.now()
        deliverable.voided_by_id = ctx.user_id
        deliverable.void_reason = text
        deliverable.save(update_fields=["voided_at", "voided_by", "void_reason"])
        _record(ctx, AuditAction.DELIVERABLE_VOIDED, deliverable, reason=text)
    return deliverable
```

(La Task 6 agrega a este módulo `submission_errors`, `link_submission` y `unlink_submission`, con sus nombres en `__all__`.)

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_services.py suno/correspondence/tests/test_deliverable_concurrency.py`
Expected: PASS.

- [ ] **Step 5: LINT y commit**


```bash
git add server/suno/correspondence/deliverables.py server/suno/correspondence/tests/test_deliverable_services.py server/suno/correspondence/tests/test_deliverable_concurrency.py
git commit -m "feat(correspondencia): crear, editar, reprogramar, asignar, cerrar y anular entregables

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 6: Entregas y estado en SQL

Spec §1.2, §1.4 y pruebas 3 y 4. Se cubren ⚑D7 (el servicio), ⚑D10 y ⚑D17.

**Files:**
- Modify: `server/suno/correspondence/deliverables.py`
- Create: `server/suno/correspondence/deliverable_queries.py`
- Test: `server/suno/correspondence/tests/test_deliverable_submissions.py`, `server/suno/correspondence/tests/test_deliverable_queries.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_submissions.py`:

```python
"""Correspondencia C4b, spec 1.2 y 4.3 y 4.4: ligar y desligar el radicado que cumple un
entregable, con su sentido; una entrega anulada reabre el entregable."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Communication, Deliverable, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverables import current_state, link_submission, unlink_submission
from suno.correspondence.services import void_communication

from .deliverable_factories import item, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

DUE = date(2026, 3, 18)
REASON = "Se ligó el radicado equivocado."


@skip_without_db
class SubmissionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def link(self, found: Deliverable, sent: Communication | str, user: Any = None) -> Any:
        number = sent if isinstance(sent, str) else sent.filing_number
        return link_submission(self.w.ctx(user), self.w.project, found.pk, number)

    def rejected(self, found: Deliverable, sent: Communication | str) -> list[str]:
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.link(found, sent)
        return caught.exception.errors

    def state(self, found: Deliverable) -> str:
        found.refresh_from_db()
        return current_state(self.w.ctx(), found, TODAY)

    def test_an_outbound_letter_delivers_what_we_owe(self) -> None:
        found, sent = item(self.w, DUE), letter(self.w, DUE)
        self.link(found, f"  {sent.filing_number.lower()} ")
        self.assertEqual(self.state(found), "delivered_on_time")
        event = AuditEvent.objects.get(action="deliverable.submitted")
        self.assertEqual(
            (event.metadata["communication"], event.metadata["filing_number"]),
            (str(sent.pk), sent.filing_number),
        )

    def test_late(self) -> None:
        found = item(self.w, DUE)
        self.link(found, letter(self.w, date(2026, 3, 19)))
        self.assertEqual(self.state(found), "delivered_late")

    def test_the_direction_must_match(self) -> None:
        received = letter(self.w, DUE, direction="IN", sender_entity=self.w.supervisor)
        self.assertEqual(
            self.rejected(item(self.w, DUE), received),
            ["Lo que entregamos se cumple con una saliente y lo que nos entregan, con una entrante."],
        )
        theirs = item(self.w, DUE, direction="IN")
        self.link(theirs, received)
        self.assertEqual(self.state(theirs), "delivered_on_time")

    def test_what_is_rejected(self) -> None:
        w = self.w
        found = item(w, DUE)
        elsewhere = letter(w, DUE, project=w.other_project)
        self.assertEqual(
            self.rejected(found, elsewhere),
            [f"No hay en la obra una comunicación con radicado {elsewhere.filing_number}."],
        )
        voided = letter(w, DUE, voided_at=timezone.now(), voided_by=w.admin,
                        void_reason="Radicada dos veces.")  # fmt: skip
        self.assertEqual(self.rejected(found, voided),
                         ["Una comunicación anulada no cumple ningún entregable."])  # fmt: skip
        self.assertEqual(self.rejected(found, " "), ["Escribe el radicado de la entrega."])
        sent = letter(w, DUE)
        self.link(found, sent)
        self.assertIn("ya está ligada", self.rejected(found, sent)[0])
        closed = item(w, DUE, waived_at=timezone.now(), waived_by=w.admin,
                      waived_reason="Ya no se pide.")  # fmt: skip
        self.assertEqual(self.rejected(closed, letter(w, DUE)),
                         ["Un entregable anulado o cerrado sin entrega no recibe entregas."])  # fmt: skip

    def test_a_partial_and_then_the_complete_one(self) -> None:
        """La primera entrega por fecha decide, aunque se ligue después (spec 1.4)."""
        found = item(self.w, DUE)
        self.link(found, letter(self.w, date(2026, 3, 19)))
        self.assertEqual(self.state(found), "delivered_late")
        self.link(found, letter(self.w, date(2026, 3, 17)))
        self.assertEqual(self.state(found), "delivered_on_time")
        self.assertEqual(found.submissions.count(), 2)

    def test_voiding_the_letter_reopens_it(self) -> None:
        found, sent = item(self.w, DUE), letter(self.w, DUE)
        self.link(found, sent)
        void_communication(self.w.ctx(), self.w.project, sent.pk, "Radicada dos veces.")
        self.assertEqual(self.state(found), "overdue")

    def test_unlink(self) -> None:
        w = self.w
        found, sent = item(w, DUE), letter(w, DUE)
        link = self.link(found, sent)
        with self.assertRaises(PermissionDenied):
            unlink_submission(w.ctx(w.contributor), w.project, link.pk, REASON)
        with self.assertRaises(CorrespondenceRejected):
            unlink_submission(w.ctx(), w.project, link.pk, "corto")
        unlink_submission(w.ctx(), w.project, link.pk, REASON)
        self.assertEqual(self.state(found), "overdue")
        event = AuditEvent.objects.get(action="deliverable.unlinked")
        self.assertEqual((event.metadata["reason"], event.metadata["filing_number"]),
                         (REASON, sent.filing_number))  # fmt: skip

    def test_who_can_link(self) -> None:
        w = self.w
        found = item(w, DUE)
        with self.assertRaises(PermissionDenied):
            self.link(found, letter(w, DUE), user=w.viewer)
        self.link(found, letter(w, DUE), user=w.contributor)
        self.assertEqual(self.state(found), "delivered_on_time")

    def test_a_series_occurrence_is_marked(self) -> None:
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.project, title="Informe", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=18, start_on=DUE,
            count=1, created_by=w.admin,
        )  # fmt: skip
        found = item(w, DUE, series=series)
        self.link(found, letter(w, DUE))
        found.refresh_from_db()
        self.assertTrue(found.detached)
```

`server/suno/correspondence/tests/test_deliverable_queries.py`:

```python
"""Correspondencia C4b, spec 1.4 y 4.3: el estado en SQL es el de Python, también un fin de
semana y un festivo, y los abiertos son los pendientes y vencidos."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from suno.core.models import Deliverable, Project
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverable_queries import open_deliverables, with_deliverable_state
from suno.correspondence.deliverable_rules import OPEN_STATES
from suno.correspondence.deliverables import current_state

from .deliverable_factories import deliver, item, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: Jueves, hoy (viernes), sábado, lunes festivo (San José) y martes.
DATES = (date(2026, 3, 19), TODAY, date(2026, 3, 21), date(2026, 3, 23), date(2026, 3, 24))


@skip_without_db
class SameStateTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def test_sql_matches_python(self) -> None:
        w = self.w
        for due in DATES:
            item(w, due)
            deliver(w, item(w, due), letter(w, due))
            deliver(w, item(w, due), letter(w, due + timedelta(days=1)))
        both = item(w, date(2026, 3, 19))
        deliver(w, both, letter(w, date(2026, 3, 25)))
        deliver(w, both, letter(w, date(2026, 3, 18)))
        reopened = item(w, date(2026, 3, 19))
        deliver(w, reopened, letter(w, date(2026, 3, 18), voided_at=timezone.now(),
                                    voided_by=w.admin, void_reason="Radicada dos veces."))  # fmt: skip
        item(w, TODAY, waived_at=timezone.now(), waived_by=w.admin,
             waived_reason="Ya no se pide.")  # fmt: skip
        item(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
             void_reason="Creado dos veces.")  # fmt: skip
        ctx = w.ctx()
        for today in (TODAY, date(2026, 3, 21), date(2026, 3, 23)):
            python = {row.pk: current_state(ctx, row, today) for row in Deliverable.objects.all()}
            sql = dict(
                with_deliverable_state(ctx, Deliverable.objects.all(), today).values_list(
                    "pk", "state"
                )
            )
            with self.subTest(today=today):
                self.assertEqual(sql, python)
        python = {row.pk: current_state(ctx, row, TODAY) for row in Deliverable.objects.all()}
        self.assertEqual((python[both.pk], python[reopened.pk]), ("delivered_on_time", "overdue"))
        self.assertEqual(
            set(open_deliverables(ctx, Project.objects.all()).values_list("pk", flat=True)),
            {pk for pk, state in python.items() if state in OPEN_STATES},
        )
        self.assertEqual(
            set(python.values()),
            {"pending", "overdue", "delivered_on_time", "delivered_late", "waived", "void"},
        )

    def test_another_organization_is_not_open(self) -> None:
        other = corr_world("Ajena")
        item(other, TODAY)
        self.assertFalse(open_deliverables(self.w.ctx(), Project.objects.all()).exists())
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_submissions.py suno/correspondence/tests/test_deliverable_queries.py`
Expected: FAIL con `ImportError: cannot import name 'link_submission'` y `No module named 'suno.correspondence.deliverable_queries'`.

- [ ] **Step 3: Implementar las entregas**

En `server/suno/correspondence/deliverables.py`, importar `locked_communication` de `.services` (en la misma línea que `EditConflict`), agregar `"link_submission"`, `"submission_errors"` y `"unlink_submission"` a `__all__` (en orden alfabético) y, al final del archivo:

```python
def submission_errors(deliverable: Deliverable, communication: Communication) -> list[str]:
    """Spec 1.2: la misma obra, sin anular, y en el sentido que lo cumple: una saliente cumple
    lo que entregamos y una entrante, lo que nos entregan. No a uno cerrado ni anulado (⚑D10)."""
    if communication.project_id != deliverable.project_id:
        return ["La entrega debe ser una comunicación de la misma obra."]
    if communication.voided_at is not None:
        return ["Una comunicación anulada no cumple ningún entregable."]
    if deliverable.voided_at is not None or deliverable.waived_at is not None:
        return ["Un entregable anulado o cerrado sin entrega no recibe entregas."]
    if communication.direction != deliverable.direction:
        return [
            "Lo que entregamos se cumple con una saliente y lo que nos entregan, con una entrante."
        ]
    return []


def link_submission(
    ctx: RequestContext, project: Project, deliverable_id: UUID, filing_number: str
) -> DeliverableSubmission:
    """Liga, por su radicado, la comunicación que cumple el entregable (spec 1.2, ⚑D7). Un
    entregable ya entregado puede recibir otra (la completa tras una parcial)."""
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    wanted = filing_number.strip().upper()
    if not wanted:
        raise CorrespondenceRejected(["Escribe el radicado de la entrega."])
    with transaction.atomic():
        lock_project(ctx, project)
        deliverable = locked_deliverable(ctx, project, deliverable_id)
        found = (
            scoped_qs(ctx, Communication)
            .filter(project=project, filing_number=wanted)
            .values_list("pk", flat=True)
            .first()
        )
        if found is None:
            raise CorrespondenceRejected(
                [f"No hay en la obra una comunicación con radicado {wanted}."]
            )
        communication = locked_communication(ctx, project, found)
        errors = submission_errors(deliverable, communication)
        if errors:
            raise CorrespondenceRejected(errors)
        links = scoped_qs(ctx, DeliverableSubmission)
        if links.filter(deliverable=deliverable, communication=communication).exists():
            raise CorrespondenceRejected([f"{wanted} ya está ligada a {deliverable.code}."])
        link = links.create(
            org_id=ctx.org_id,
            deliverable=deliverable,
            communication=communication,
            linked_by_id=ctx.user_id,
        )
        touched = _touch(deliverable)
        if touched:
            deliverable.save(update_fields=touched)
        _record(
            ctx,
            AuditAction.DELIVERABLE_SUBMITTED,
            deliverable,
            communication=str(communication.pk),
            filing_number=communication.filing_number,
        )
    return link


def unlink_submission(
    ctx: RequestContext, project: Project, submission_id: UUID, reason: str
) -> Deliverable:
    """Quita una entrega equivocada: el Gestor, con motivo (spec 1.2). Si era la única, el
    entregable vuelve a pendiente o vencido."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "para desligar la entrega")
    with transaction.atomic():
        lock_project(ctx, project)
        link = (
            scoped_qs(ctx, DeliverableSubmission)
            .select_related("communication")
            .filter(pk=submission_id, deliverable__project=project)
            .first()
        )
        if link is None:
            raise Http404
        deliverable = locked_deliverable(ctx, project, link.deliverable_id)
        locked_communication(ctx, project, link.communication_id)
        scoped_qs(ctx, DeliverableSubmission).filter(pk=link.pk).delete()
        _record(
            ctx,
            AuditAction.DELIVERABLE_UNLINKED,
            deliverable,
            communication=str(link.communication_id),
            filing_number=link.communication.filing_number,
            reason=text,
        )
    return deliverable
```

- [ ] **Step 4: Implementar el estado en SQL**

`server/suno/correspondence/deliverable_queries.py`:

```python
"""Consultas de los entregables (correspondencia C4b, spec 1.4 y 3).

- `with_deliverable_state` calcula en SQL el mismo estado que `deliverable_rules.derive_state`
  (lo comprueba `test_deliverable_queries`).
- `open_deliverables` es lo que todavía espera una entrega, escrito sobre columnas para usar
  `deliverable_open_due_idx`.
- Este módulo no importa servicios ni `followup_queries`: lo usa `followup_queries`, que carga
  `core.navigation` en cada página.
"""

from __future__ import annotations

from datetime import date

from django.db.models import (
    Case,
    CharField,
    DateField,
    Exists,
    F,
    OuterRef,
    QuerySet,
    Subquery,
    Value,
    When,
)

from suno.core.context import RequestContext
from suno.core.models import Deliverable, DeliverableSubmission, Project
from suno.core.scoping import scoped_qs

from .deliverable_rules import DELIVERED_LATE, DELIVERED_ON_TIME, VOID, WAIVED
from .states import OVERDUE, PENDING

__all__ = ["open_deliverables", "with_deliverable_state"]


def _active_submissions(ctx: RequestContext) -> QuerySet[DeliverableSubmission]:
    """Las entregas de la fila de fuera cuya comunicación no está anulada (⚑D10)."""
    return scoped_qs(ctx, DeliverableSubmission).filter(
        deliverable=OuterRef("pk"), communication__voided_at__isnull=True
    )


def with_deliverable_state(
    ctx: RequestContext, rows: QuerySet[Deliverable], today: date
) -> QuerySet[Deliverable]:
    """Anota `first_submitted_on` (la primera entrega vigente, por fecha) y `state`."""
    first = (
        _active_submissions(ctx)
        .order_by("communication__received_on")
        .values("communication__received_on")[:1]
    )
    return rows.annotate(first_submitted_on=Subquery(first, output_field=DateField())).annotate(
        state=Case(
            When(voided_at__isnull=False, then=Value(VOID)),
            When(waived_at__isnull=False, then=Value(WAIVED)),
            When(
                first_submitted_on__isnull=False,
                first_submitted_on__lte=F("due_on"),
                then=Value(DELIVERED_ON_TIME),
            ),
            When(first_submitted_on__isnull=False, then=Value(DELIVERED_LATE)),
            When(due_on__lt=today, then=Value(OVERDUE)),
            default=Value(PENDING),
            output_field=CharField(),
        )
    )


def open_deliverables(ctx: RequestContext, projects: QuerySet[Project]) -> QuerySet[Deliverable]:
    """Pendientes y vencidos de `projects`: sin anular, sin cerrar y sin una entrega vigente. Es
    `state in OPEN_STATES` escrito sobre columnas, como `followup_queries.open_rows`."""
    return (
        scoped_qs(ctx, Deliverable)
        .filter(project__in=projects, voided_at__isnull=True, waived_at__isnull=True)
        .filter(~Exists(_active_submissions(ctx)))
    )
```

- [ ] **Step 5: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_submissions.py suno/correspondence/tests/test_deliverable_queries.py suno/correspondence/tests/test_deliverable_services.py`
Expected: PASS.

- [ ] **Step 6: LINT y commit**

```bash
git add server/suno/correspondence/deliverables.py server/suno/correspondence/deliverable_queries.py server/suno/correspondence/tests/test_deliverable_submissions.py server/suno/correspondence/tests/test_deliverable_queries.py
git commit -m "feat(correspondencia): entregas por radicado y estado de los entregables en SQL

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 7: Series: vista previa, crear, editar y cancelar

Spec §1.3 y prueba 5; ⚑D13 a ⚑D16 y ⚑D26.

Orden de bloqueos: proyecto → `nonce` → serie → contador → ocurrencias (por `due_on` y `code`). La serie va justo después del proyecto, porque es la "dueña" de las ocurrencias, y nada bloquea una serie después de un entregable.

**Fechas de la prueba** (hoy, viernes 20/03/2026). La serie mensual "día 6" desde el 06/02/2026, con 8 entregas y el ajuste al día hábil siguiente, da:

| Entrega | Fecha | Por qué |
|---|---|---|
| ENT-0001 | 06/02 | |
| ENT-0002 | 06/03 | |
| ENT-0003 | 06/04 | |
| ENT-0004 | 06/05 | |
| ENT-0005 | 09/06 | El 06/06 es sábado y el 08/06, Corpus Christi. |
| ENT-0006 | 06/07 | |
| ENT-0007 | 06/08 | |
| ENT-0008 | 07/09 | El 06/09 es domingo. |

La regla "día 10" desde el 10/02/2026 da 10/02, 10/03, 10/04, 11/05 (el 10/05 es domingo), 10/06 y 10/07. Estos festivos se comprobaron con `colombian_holidays(2026)` en Docker.

**Files:**
- Create: `server/suno/correspondence/deliverable_series.py`
- Test: `server/suno/correspondence/tests/test_deliverable_series.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_series.py`:

```python
"""Correspondencia C4b, spec 1.3 y 4.5: crear, editar y cancelar una serie sin tocar lo que ya
pasó, lo entregado, lo cerrado ni lo cambiado a mano."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Deliverable, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverable_series import (
    ALREADY_CREATED,
    CHANGED,
    SeriesChange,
    SeriesData,
    cancel_series,
    create_series,
    data_of,
    fingerprint,
    preview_series,
    update_series,
)
from suno.correspondence.services import EditConflict

from .deliverable_factories import deliver, letter
from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

FIRST = [date(2026, 2, 6), date(2026, 3, 6), date(2026, 4, 6), date(2026, 5, 6),
         date(2026, 6, 9), date(2026, 7, 6), date(2026, 8, 6), date(2026, 9, 7)]  # fmt: skip


class SeriesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def data(self, **values: Any) -> SeriesData:
        found: dict[str, Any] = {
            "title": "Informe mensual de avance", "direction": "OUT",
            "counterpart_entity_id": self.w.supervisor.pk, "frequency": "monthly",
            "interval": 1, "start_on": date(2026, 2, 6), "count": 8,
        }  # fmt: skip
        found.update(values)
        return SeriesData(**found)

    def create(self, user: Any = None, **values: Any) -> DeliverableSeries:
        series, _planned = create_series(self.w.ctx(user), self.w.project, self.data(**values))
        return series

    def occurrences(self, series: DeliverableSeries) -> list[tuple[str, date, str]]:
        return [
            (row.code, row.due_on, row.title)
            for row in Deliverable.objects.filter(series=series, voided_at__isnull=True)
        ]


@skip_without_db
class CreateTests(SeriesCase):
    def test_creates_every_date_at_once(self) -> None:
        series = self.create()
        self.assertEqual(
            [(code, due) for code, due, _title in self.occurrences(series)],
            [(f"ENT-000{n}", day) for n, day in enumerate(FIRST, start=1)],
        )
        self.assertEqual((series.day_of_month, series.weekday, series.business_day_adjust),
                         (6, None, "next"))  # fmt: skip
        first = Deliverable.objects.get(code="ENT-0001")
        self.assertEqual((first.origin, first.baseline_due_on, first.detached),
                         ("contract", FIRST[0], False))  # fmt: skip
        event = AuditEvent.objects.get(target=f"deliverable_series:{series.pk}")
        self.assertEqual((event.action, event.metadata["occurrences"]),
                         ("deliverable_series.created", 8))  # fmt: skip

    def test_the_cap_is_announced(self) -> None:
        planned = preview_series(
            self.data(frequency="weekly", start_on=date(2026, 4, 6), count=None,
                      end_on=date(2028, 12, 31)),
            TODAY,
        )  # fmt: skip
        self.assertEqual((len(planned.dates), planned.capped), (60, True))

    def test_the_last_day_of_each_month(self) -> None:
        series = self.create(start_on=date(2026, 4, 1), count=3, last_day=True, adjust="none")
        self.assertEqual(series.day_of_month, 0)
        self.assertEqual([due for _c, due, _t in self.occurrences(series)],
                         [date(2026, 4, 30), date(2026, 5, 31), date(2026, 6, 30)])  # fmt: skip

    def test_rules(self) -> None:
        w = self.w
        with self.assertRaises(PermissionDenied):
            self.create(user=w.viewer)
        self.assertEqual(self.create(user=w.contributor).created_by, w.contributor)
        with self.assertRaises(CorrespondenceRejected) as caught:
            preview_series(self.data(start_on=date(2026, 4, 1), count=None,
                                     end_on=date(2026, 4, 20), last_day=True), TODAY)  # fmt: skip
        self.assertEqual(caught.exception.errors, ["Con estas reglas no sale ninguna fecha."])
        with self.assertRaises(CorrespondenceRejected):
            preview_series(self.data(frequency="weekly", last_day=True), TODAY)
        ctx = w.ctx()
        create_series(ctx, w.project, self.data(), nonce="serie-1")
        with self.assertRaises(CorrespondenceRejected) as caught:
            create_series(ctx, w.project, self.data(), nonce="serie-1")
        self.assertEqual(caught.exception.errors, [ALREADY_CREATED])

    def test_the_fingerprint_changes_with_any_field(self) -> None:
        self.assertEqual(fingerprint(self.data()), fingerprint(self.data()))
        self.assertNotEqual(fingerprint(self.data()), fingerprint(self.data(count=7)))


@skip_without_db
class UpdateTests(SeriesCase):
    def prepare(self) -> DeliverableSeries:
        """Futuras: ENT-0004 cambiada a mano, ENT-0005 entregada y ENT-0006 cerrada."""
        w = self.w
        series = self.create()
        Deliverable.objects.filter(code="ENT-0004").update(detached=True)
        deliver(w, Deliverable.objects.get(code="ENT-0005"), letter(w, date(2026, 3, 19)))
        Deliverable.objects.filter(code="ENT-0006").update(
            waived_at=timezone.now(), waived_by=w.admin, waived_reason="Ya no se pide."
        )
        series.refresh_from_db()
        return series

    def update(self, series: DeliverableSeries, user: Any = None, **values: Any) -> SeriesChange:
        series.refresh_from_db()
        return update_series(self.w.ctx(user), self.w.project, series.pk, self.data(**values),
                             shown_version=series.updated_at.isoformat())  # fmt: skip

    def test_only_the_free_future_ones_move(self) -> None:
        series = self.prepare()
        change = self.update(series, title="Informe de avance", start_on=date(2026, 2, 10),
                             count=6)  # fmt: skip
        self.assertEqual(change, SeriesChange(moved=3, added=1, voided=0, kept=3))
        found = {code: (due, title) for code, due, title in self.occurrences(series)}
        # Las pasadas no se tocan.
        self.assertEqual(found["ENT-0001"], (date(2026, 2, 6), "Informe mensual de avance"))
        self.assertEqual(found["ENT-0002"], (date(2026, 3, 6), "Informe mensual de avance"))
        # Las libres toman las nuevas fechas futuras, en orden, con su código.
        self.assertEqual(found["ENT-0003"], (date(2026, 4, 10), "Informe de avance"))
        self.assertEqual(found["ENT-0007"], (date(2026, 5, 11), "Informe de avance"))
        self.assertEqual(found["ENT-0008"], (date(2026, 6, 10), "Informe de avance"))
        self.assertEqual(found["ENT-0009"], (date(2026, 7, 10), "Informe de avance"))
        # Cambiada a mano, entregada y cerrada: igual que antes.
        self.assertEqual(found["ENT-0004"], (date(2026, 5, 6), "Informe mensual de avance"))
        self.assertEqual(found["ENT-0005"][0], date(2026, 6, 9))
        self.assertEqual(found["ENT-0006"][0], date(2026, 7, 6))
        moved = Deliverable.objects.get(code="ENT-0003")
        self.assertEqual(moved.baseline_due_on, date(2026, 4, 10))
        # Con menos fechas, las libres que sobran se anulan con motivo.
        change = self.update(series, start_on=date(2026, 2, 10), count=3)
        self.assertEqual(change, SeriesChange(moved=1, added=0, voided=3, kept=3))
        voided = Deliverable.objects.filter(series=series, voided_at__isnull=False)
        self.assertEqual(sorted(voided.values_list("code", flat=True)),
                         ["ENT-0007", "ENT-0008", "ENT-0009"])  # fmt: skip
        self.assertEqual({row.void_reason for row in voided}, {CHANGED})

    def test_an_old_form_and_permissions(self) -> None:
        w = self.w
        series = self.prepare()
        with self.assertRaises(EditConflict):
            update_series(w.ctx(), w.project, series.pk, self.data(count=4),
                          shown_version="2026-01-01T00:00:00+00:00")  # fmt: skip
        with self.assertRaises(PermissionDenied):
            self.update(series, user=w.contributor, count=4)

    def test_the_form_comes_from_the_series(self) -> None:
        series = self.create(last_day=True, start_on=date(2026, 4, 1), count=2, adjust="none")
        self.assertEqual(data_of(series), self.data(last_day=True, start_on=date(2026, 4, 1),
                                                    count=2, adjust="none"))  # fmt: skip


@skip_without_db
class CancelTests(SeriesCase):
    def test_voids_only_the_future_open_ones(self) -> None:
        w = self.w
        series = self.create()
        Deliverable.objects.filter(code="ENT-0004").update(detached=True)
        deliver(w, Deliverable.objects.get(code="ENT-0005"), letter(w, date(2026, 3, 19)))
        Deliverable.objects.filter(code="ENT-0006").update(
            waived_at=timezone.now(), waived_by=w.admin, waived_reason="Ya no se pide."
        )
        with self.assertRaises(PermissionDenied):
            cancel_series(w.ctx(w.contributor), w.project, series.pk, "Terminó el contrato.")
        self.assertEqual(cancel_series(w.ctx(), w.project, series.pk, "Terminó el contrato."), 4)
        voided = Deliverable.objects.filter(series=series, voided_at__isnull=False)
        self.assertEqual(sorted(voided.values_list("code", flat=True)),
                         ["ENT-0003", "ENT-0004", "ENT-0007", "ENT-0008"])  # fmt: skip
        series.refresh_from_db()
        self.assertEqual(series.cancel_reason, "Terminó el contrato.")
        with self.assertRaises(CorrespondenceRejected):
            cancel_series(w.ctx(), w.project, series.pk, "Terminó el contrato.")
        with self.assertRaises(CorrespondenceRejected):
            self.update_cancelled(series)

    def update_cancelled(self, series: DeliverableSeries) -> None:
        series.refresh_from_db()
        update_series(self.w.ctx(), self.w.project, series.pk, self.data(count=4),
                      shown_version=series.updated_at.isoformat())  # fmt: skip
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_series.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.deliverable_series'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/deliverable_series.py`:

```python
"""Series de entregables (correspondencia C4b, spec 1.3, ⚑D13 a ⚑D16).

- `preview_series` calcula las fechas sin tocar la BD; `create_series` crea la serie y todas sus
  ocurrencias de una vez, con códigos seguidos (⚑D9).
- `update_series` cambia la regla y la plantilla, y recicla solo las ocurrencias **libres**:
  futuras, sin cambios a mano, sin entregas y sin cerrar ni anular (⚑D15).
- `cancel_series` anula las futuras abiertas (⚑D16).
- Orden de bloqueos: proyecto → `nonce` → serie → contador → ocurrencias (por fecha y código).
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.http import Http404
from django.utils import timezone

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    Deliverable,
    DeliverableOrigin,
    DeliverableSeries,
    DeliverableSubmission,
    Project,
)
from suno.core.policies import can_create_deliverable, can_manage_deliverables
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project

from .assignees import check_assignee
from .common import CorrespondenceRejected, clean_reason
from .deadlines import latest_due
from .deliverable_rules import (
    LAST_DAY,
    MONTHLY,
    NEXT,
    WEEKLY,
    SeriesDates,
    SeriesRule,
    rule_errors,
    series_dates,
)
from .deliverables import check_references, clean_text, lock_counter, take_codes, text_errors
from .services import EditConflict, check_assignee_choice, spend_nonce
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALREADY_CREATED",
    "CHANGED",
    "SeriesChange",
    "SeriesData",
    "cancel_series",
    "create_series",
    "data_of",
    "fingerprint",
    "locked_series",
    "preview_series",
    "series_errors",
    "update_series",
]

ALREADY_CREATED = "Esta serie ya se creó: el formulario se envió dos veces."
#: Motivo con que se anula una ocurrencia libre que la serie editada ya no tiene (⚑D15).
CHANGED = "La serie cambió: esta fecha ya no está en la serie."


@dataclass(frozen=True)
class SeriesData:
    """Lo que se escribe en "Nueva serie" (⚑D13). El día del mes o de la semana sale de
    `start_on`; `last_day` es "el último día de cada mes"."""

    title: str
    direction: str
    counterpart_entity_id: UUID | None
    frequency: str
    interval: int
    start_on: date | None
    end_on: date | None = None
    count: int | None = None
    last_day: bool = False
    adjust: str = NEXT
    assignee_id: UUID | None = None
    description: str = ""
    contract_reference: str = ""
    expected_type_id: UUID | None = None
    task_id: UUID | None = None

    def rule(self) -> SeriesRule:
        """La regla con el día efectivo. `start_on` ya pasó `series_errors`."""
        start = self.start_on or date.min
        day = (LAST_DAY if self.last_day else start.day) if self.frequency == MONTHLY else None
        return SeriesRule(
            frequency=self.frequency,
            interval=self.interval,
            start_on=start,
            end_on=self.end_on,
            count=self.count,
            day_of_month=day,
            weekday=start.weekday() if self.frequency == WEEKLY else None,
            adjust=self.adjust,
        )


def fingerprint(data: SeriesData) -> str:
    """La huella de lo que se vio en la vista previa (⚑D26): si algo cambia, "Crear" vuelve a
    mostrar las fechas. No es un control de seguridad."""
    text = repr(sorted(asdict(data).items()))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def data_of(series: DeliverableSeries) -> SeriesData:
    """La serie guardada, como datos del formulario de "Editar"."""
    return SeriesData(
        title=series.title,
        direction=series.direction,
        counterpart_entity_id=series.counterpart_entity_id,
        frequency=series.frequency,
        interval=series.interval,
        start_on=series.start_on,
        end_on=series.end_on,
        count=series.count,
        last_day=series.day_of_month == LAST_DAY,
        adjust=series.business_day_adjust,
        assignee_id=series.assignee_id,
        description=series.description,
        contract_reference=series.contract_reference,
        expected_type_id=series.expected_type_id,
        task_id=series.task_id,
    )


def series_errors(data: SeriesData, today: date) -> list[str]:
    """Lo que se revisa sin la BD."""
    errors = text_errors(data.title, data.description, data.contract_reference)
    if data.direction not in (INBOUND, OUTBOUND):
        errors.append("Elige quién entrega: nosotros o la contraparte.")
    if data.counterpart_entity_id is None:
        errors.append("Elige la contraparte.")
    if data.start_on is None:
        return [*errors, "Elige la fecha de la primera entrega."]
    if data.last_day and data.frequency != MONTHLY:
        errors.append("«El último día de cada mes» solo aplica a una serie mensual.")
    limit = latest_due(today)
    if data.start_on > limit or (data.end_on is not None and data.end_on > limit):
        errors.append(f"Las fechas no pueden pasar del {limit:%d/%m/%Y}: revisa el año.")
    return errors + rule_errors(data.rule())


def preview_series(data: SeriesData, today: date) -> SeriesDates:
    """Las fechas que se van a crear (spec 3.4: vista previa antes de confirmar)."""
    errors = series_errors(data, today)
    if errors:
        raise CorrespondenceRejected(errors)
    found = series_dates(data.rule())
    if not found.dates:
        raise CorrespondenceRejected(["Con estas reglas no sale ninguna fecha."])
    return found


def _template(data: SeriesData) -> dict[str, Any]:
    """Lo que la serie copia a cada ocurrencia (spec 1.3)."""
    return {
        "title": clean_text(data.title),
        "description": clean_text(data.description),
        "direction": data.direction,
        "counterpart_entity_id": data.counterpart_entity_id,
        "expected_type_id": data.expected_type_id,
        "contract_reference": clean_text(data.contract_reference),
        "task_id": data.task_id,
    }


def _rule_fields(rule: SeriesRule) -> dict[str, Any]:
    return {
        "frequency": rule.frequency,
        "interval": rule.interval,
        "day_of_month": rule.day_of_month,
        "weekday": rule.weekday,
        "start_on": rule.start_on,
        "end_on": rule.end_on,
        "count": rule.count,
        "business_day_adjust": rule.adjust,
    }


def _occurrences(
    ctx: RequestContext,
    project: Project,
    series: DeliverableSeries,
    template: dict[str, Any],
    codes: list[str],
    days: list[date],
    assignee: AppUser | None,
) -> list[Deliverable]:
    now = timezone.now()
    return [
        Deliverable(
            org_id=ctx.org_id,
            project=project,
            code=code,
            origin=str(DeliverableOrigin.CONTRACT),
            series=series,
            assignee=assignee,
            assigned_at=now if assignee is not None else None,
            due_on=day,
            baseline_due_on=day,
            created_by_id=ctx.user_id,
            **template,
        )
        for code, day in zip(codes, days, strict=True)
    ]


def _record(ctx: RequestContext, action: str, series: DeliverableSeries, **extra: Any) -> None:
    audit.record(
        ctx,
        action=action,
        target=f"deliverable_series:{series.pk}",
        metadata={"project": str(series.project_id), "title": series.title, **extra},
    )


def create_series(
    ctx: RequestContext, project: Project, data: SeriesData, *, nonce: str = ""
) -> tuple[DeliverableSeries, SeriesDates]:
    """Crea la serie y sus ocurrencias (spec 1.3): Gestor y Colaborador, como un entregable."""
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    planned = preview_series(data, timezone.localdate())
    check_assignee_choice(ctx, project, data.assignee_id)
    template = _template(data)
    with transaction.atomic():
        lock_project(ctx, project)
        if nonce:
            spend_nonce(ctx, nonce, ALREADY_CREATED)
        check_references(
            ctx,
            project,
            entity_id=data.counterpart_entity_id,
            type_id=data.expected_type_id,
            task_id=data.task_id,
        )
        assignee = check_assignee(ctx, project, data.assignee_id)
        series = scoped_qs(ctx, DeliverableSeries).create(
            org_id=ctx.org_id,
            project=project,
            assignee=assignee,
            created_by_id=ctx.user_id,
            **template,
            **_rule_fields(data.rule()),
        )
        days = list(planned.dates)
        codes = take_codes(lock_counter(ctx, project), len(days))
        scoped_qs(ctx, Deliverable).bulk_create(
            _occurrences(ctx, project, series, template, codes, days, assignee)
        )
        _record(
            ctx,
            AuditAction.DELIVERABLE_SERIES_CREATED,
            series,
            occurrences=len(codes),
            first=codes[0],
            last=codes[-1],
            capped=planned.capped,
        )
    return series, planned


def locked_series(ctx: RequestContext, project: Project, series_id: UUID) -> DeliverableSeries:
    found = (
        scoped_qs(ctx, DeliverableSeries)
        .select_for_update()
        .filter(pk=series_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


@dataclass(frozen=True)
class SeriesChange:
    """Lo que hizo `update_series`, para el mensaje (⚑D15)."""

    #: Libres que tomaron una fecha nueva (conservan su código).
    moved: int
    #: Ocurrencias nuevas, con códigos nuevos.
    added: int
    #: Libres que la regla nueva ya no tiene: anuladas con `CHANGED`.
    voided: int
    #: Futuras que no se tocaron: cambiadas a mano, entregadas o cerradas.
    kept: int


def update_series(
    ctx: RequestContext,
    project: Project,
    series_id: UUID,
    data: SeriesData,
    *,
    shown_version: str,
) -> SeriesChange:
    """Edita la serie (spec 1.3): el Gestor. Solo las ocurrencias libres cambian; las pasadas,
    las cambiadas a mano, las entregadas y las cerradas quedan como están. `shown_version`: el
    `updated_at` que vio el formulario (⚑D26)."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    errors = series_errors(data, today)
    if errors:
        raise CorrespondenceRejected(errors)
    rule = data.rule()
    planned = [day for day in series_dates(rule).dates if day >= today]
    template = _template(data)
    with transaction.atomic():
        lock_project(ctx, project)
        series = locked_series(ctx, project, series_id)
        if series.cancelled_at is not None:
            raise CorrespondenceRejected(["La serie está cancelada: no se edita."])
        if shown_version != series.updated_at.isoformat():
            raise EditConflict(
                ["Alguien cambió la serie mientras la editabas: revisa y guarda de nuevo."]
            )
        check_references(
            ctx,
            project,
            entity_id=data.counterpart_entity_id,
            type_id=data.expected_type_id,
            task_id=data.task_id,
            keep=series,
        )
        assignee = check_assignee(ctx, project, data.assignee_id)
        for name, value in {**template, **_rule_fields(rule)}.items():
            setattr(series, name, value)
        series.assignee = assignee
        series.updated_by_id = ctx.user_id
        series.save()
        counter = lock_counter(ctx, project)
        delivered = scoped_qs(ctx, DeliverableSubmission).filter(deliverable=OuterRef("pk"))
        future = list(
            scoped_qs(ctx, Deliverable)
            .select_for_update()
            .filter(series=series, due_on__gte=today, voided_at__isnull=True)
            .annotate(has_submissions=Exists(delivered))
            .order_by("due_on", "code")
        )
        free = [
            row
            for row in future
            if not row.detached
            and row.waived_at is None
            and not getattr(row, "has_submissions", False)
        ]
        now = timezone.now()
        moved = free[: len(planned)]
        for row, day in zip(moved, planned, strict=False):
            for name, value in template.items():
                setattr(row, name, value)
            if row.assignee_id != (assignee.pk if assignee is not None else None):
                row.assignee = assignee
                row.assigned_at = now if assignee is not None else None
            row.due_on = row.baseline_due_on = day
            row.updated_by_id = ctx.user_id
            row.updated_at = now
        scoped_qs(ctx, Deliverable).bulk_update(
            moved,
            [*template, "assignee", "assigned_at", "due_on", "baseline_due_on", "updated_by",
             "updated_at"],
        )  # fmt: skip
        extra = planned[len(moved) :]
        if extra:
            codes = take_codes(counter, len(extra))
            scoped_qs(ctx, Deliverable).bulk_create(
                _occurrences(ctx, project, series, template, codes, extra, assignee)
            )
        leftover = [row.pk for row in free[len(planned) :]]
        if leftover:
            scoped_qs(ctx, Deliverable).filter(pk__in=leftover).update(
                voided_at=now, voided_by_id=ctx.user_id, void_reason=CHANGED
            )
        change = SeriesChange(
            moved=len(moved), added=len(extra), voided=len(leftover), kept=len(future) - len(free)
        )
        _record(ctx, AuditAction.DELIVERABLE_SERIES_UPDATED, series, **asdict(change))
    return change


def cancel_series(ctx: RequestContext, project: Project, series_id: UUID, reason: str) -> int:
    """Cancela la serie (spec 1.3, ⚑D16): el Gestor, con motivo. Anula las ocurrencias futuras
    abiertas y devuelve cuántas; lo pasado, entregado o cerrado queda."""
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    text = clean_reason(reason, "de la cancelación")
    today = timezone.localdate()
    with transaction.atomic():
        lock_project(ctx, project)
        series = locked_series(ctx, project, series_id)
        if series.cancelled_at is not None:
            raise CorrespondenceRejected(["La serie ya está cancelada."])
        active = scoped_qs(ctx, DeliverableSubmission).filter(
            deliverable=OuterRef("pk"), communication__voided_at__isnull=True
        )
        rows = list(
            scoped_qs(ctx, Deliverable)
            .select_for_update()
            .filter(series=series, due_on__gte=today, voided_at__isnull=True)
            .filter(waived_at__isnull=True)
            .filter(~Exists(active))
            .order_by("due_on", "code")
        )
        now = timezone.now()
        scoped_qs(ctx, Deliverable).filter(pk__in=[row.pk for row in rows]).update(
            voided_at=now, voided_by_id=ctx.user_id, void_reason=f"Serie cancelada: {text}"[:500]
        )
        series.cancelled_at = now
        series.cancelled_by_id = ctx.user_id
        series.cancel_reason = text
        series.updated_by_id = ctx.user_id
        series.save(
            update_fields=["cancelled_at", "cancelled_by", "cancel_reason", "updated_by", "updated_at"]
        )
        _record(ctx, AuditAction.DELIVERABLE_SERIES_CANCELLED, series, voided=len(rows), reason=text)
    return len(rows)
```

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_series.py`
Expected: PASS. Si una fecha no coincide, revisarla con `series_dates` en un `manage.py shell` antes de tocar el código. La tabla de arriba ya se comprobó con los festivos de 2026.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_series.py server/suno/correspondence/tests/test_deliverable_series.py
git commit -m "feat(correspondencia): series de entregables con vista previa, edición y cancelación

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 8: Registro filtrable, lecturas del detalle, calendario y Excel de entregables

Spec §3.1 a §3.3, §3.5 y pruebas 6 y 9; ⚑D5, ⚑D7, ⚑D25, ⚑D27 y ⚑D29.

**Files:**
- Modify: `server/suno/correspondence/deliverable_queries.py`, `server/suno/correspondence/export.py`
- Create: `server/suno/correspondence/deliverable_calendar.py`
- Test: `server/suno/correspondence/tests/test_deliverable_queries.py` (se agregan clases)

- [ ] **Step 1: Escribir las pruebas que fallan**

Al final de `server/suno/correspondence/tests/test_deliverable_queries.py`. Los imports nuevos van con los del archivo:
- `from suno.core.models import DeliverableSeries, ScheduleImport, Task` y `from typing import Any`;
- `from suno.correspondence.deliverable_calendar import PER_DAY, month_calendar, month_of`;
- `from suno.correspondence.deliverable_queries import DeliverableFilters, deliverable_rows, filing_suggestions, fulfilment_options, last_counterpart_id, task_choices, task_warnings`;
- `from suno.correspondence.followup_rules import FollowupSettings`;
- `from .followup_factories import comm`.

```python
@skip_without_db
class RegisterTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def codes(self, **query: str) -> list[str]:
        filters = DeliverableFilters.from_query(query)
        return [r.title for r in deliverable_rows(self.w.ctx(), self.w.project, filters, TODAY)]

    def test_filters(self) -> None:
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.project, title="Serie", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
            start_on=date(2026, 4, 6), count=1, created_by=w.admin,
        )  # fmt: skip
        oficio = comm(w, TODAY)
        item(w, date(2026, 3, 18), title="vencido", assignee=w.admin)
        item(w, date(2026, 4, 6), title="de la serie", series=series)
        item(w, date(2026, 4, 8), title="nos deben", direction="IN", counterpart_entity=w.supplier)
        item(w, date(2026, 4, 9), title="pedido", origin="request", source_communication=oficio,
             contract_reference="Cláusula 7.3")  # fmt: skip
        done = item(w, date(2026, 3, 18), title="entregado")
        deliver(w, done, letter(w, date(2026, 3, 17)))
        item(w, TODAY, title="anulado", voided_at=timezone.now(), voided_by=w.admin,
             void_reason="Creado dos veces.")  # fmt: skip
        item(w, TODAY, title="otra obra", project=w.other_project)
        # Por defecto, los abiertos por fecha: lo que "vence" (recorrido R4).
        self.assertEqual(self.codes(), ["vencido", "de la serie", "nos deben", "pedido"])
        self.assertEqual(self.codes(estado="todos")[-1], "pedido")
        self.assertEqual(len(self.codes(estado="todos")), 6)
        self.assertEqual(self.codes(estado="delivered_on_time"), ["entregado"])
        self.assertEqual(self.codes(estado="void"), ["anulado"])
        self.assertEqual(self.codes(estado="overdue"), ["vencido"])
        self.assertEqual(self.codes(sentido="IN"), ["nos deben"])
        self.assertEqual(self.codes(responsable="yo"), ["vencido"])
        self.assertEqual(self.codes(entidad=str(w.supplier.pk)), ["nos deben"])
        self.assertEqual(self.codes(origen="request"), ["pedido"])
        self.assertEqual(self.codes(serie=str(series.pk)), ["de la serie"])
        self.assertEqual(self.codes(desde="2026-04-07", hasta="2026-04-30"), ["nos deben", "pedido"])
        self.assertEqual(self.codes(texto="7.3"), ["pedido"])
        self.assertEqual(self.codes(estado="raro", sentido="X", origen="?"), self.codes())

    def test_the_query_round_trips_and_opens_more_filters(self) -> None:
        filters = DeliverableFilters.from_query({"estado": "todos", "origen": "request"})
        self.assertEqual(filters.query, "estado=todos&origen=request")
        self.assertTrue(filters.advanced)
        self.assertEqual(DeliverableFilters.from_query({}).query, "")
        self.assertFalse(DeliverableFilters.from_query({"responsable": "yo"}).advanced)


@skip_without_db
class DetailReadTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def task(self, **values: Any) -> Task:
        fields: dict[str, Any] = {
            "org": self.w.org, "project": self.w.project, "uid": Task.objects.count() + 1,
            "outline_number": "1", "outline_level": 1, "sort_order": Task.objects.count(),
            "name": "Cimentación", "finish": date(2026, 3, 31),
        }  # fmt: skip
        fields.update(values)
        return Task.objects.create(**fields)

    def test_task_choices_and_warnings(self) -> None:
        current = self.task(name="Vigente")
        self.task(name="Resumen", is_summary=True)
        load = ScheduleImport.objects.create(
            org=self.w.org, project=self.w.project, file_name="v2.xml", source_xml=b"",
            uploaded_by=self.w.admin,
        )  # fmt: skip
        retired = self.task(name="Retirada", retired_in=load)
        ctx = self.w.ctx()
        self.assertEqual([t.name for t in task_choices(ctx, self.w.project)], ["Vigente"])
        self.assertEqual(
            [t.name for t in task_choices(ctx, self.w.project, keep_id=retired.pk)],
            ["Vigente", "Retirada"],
        )
        late = item(self.w, date(2026, 4, 6), task=current)
        self.assertEqual(task_warnings(late), ["Vence después del fin de la tarea (31/03/2026)."])
        self.assertEqual(task_warnings(item(self.w, date(2026, 3, 30), task=current)), [])
        gone = item(self.w, date(2026, 3, 30), task=retired)
        self.assertEqual(task_warnings(gone),
                         ["La tarea ya no está en el cronograma vigente de la obra."])  # fmt: skip
        # Una importación nueva no mueve la fecha (spec 4.6): due_on solo cambia al reprogramar.
        Task.objects.filter(pk=current.pk).update(finish=date(2026, 5, 30))
        late.refresh_from_db()
        self.assertEqual(late.due_on, date(2026, 4, 6))

    def test_suggestions_options_and_default_counterpart(self) -> None:
        w = self.w
        ctx = w.ctx()
        self.assertIsNone(last_counterpart_id(ctx, w.project))
        mine = item(w, date(2026, 4, 6))
        item(w, date(2026, 4, 6), direction="IN", counterpart_entity=w.supplier)
        self.assertEqual(last_counterpart_id(ctx, w.project), w.supplier.pk)
        sent, received = letter(w, TODAY), letter(w, TODAY, direction="IN")
        letter(w, TODAY, voided_at=timezone.now(), voided_by=w.admin, void_reason="Radicada dos veces.")
        self.assertEqual([number for number, _ in filing_suggestions(ctx, w.project, mine)],
                         [sent.filing_number])  # fmt: skip
        self.assertEqual([d.pk for d in fulfilment_options(ctx, w.project, sent)], [mine.pk])
        self.assertEqual(len(fulfilment_options(ctx, w.project, received)), 1)


@skip_without_db
class CalendarTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_the_month(self) -> None:
        w = self.w
        item(w, date(2026, 3, 19), title="vencido")
        for n in range(3):
            item(w, date(2026, 3, 26), title=f"entregable {n}")
        comm(w, date(2026, 3, 26), subject="respuesta 1")
        comm(w, date(2026, 3, 26), subject="respuesta 2")
        done = item(w, date(2026, 3, 24), title="entregado")
        deliver(w, done, letter(w, date(2026, 3, 24)))
        comm(w, date(2026, 3, 26), subject="de otra obra", project=w.other_project)
        found = month_calendar(w.ctx(), w.project, date(2026, 3, 1), TODAY, FollowupSettings())
        self.assertEqual(found.title, "marzo de 2026")
        self.assertEqual((found.previous, found.next), ("2026-02", "2026-04"))
        days = [day for week in found.weeks for day in week]
        self.assertEqual((days[0].day, days[-1].day, len(found.weeks)),
                         (date(2026, 2, 23), date(2026, 4, 5), 6))  # fmt: skip
        by_day = {day.day: day for day in days}
        thursday = by_day[date(2026, 3, 19)]
        self.assertEqual([e.signal.text for e in thursday.entries if e.signal],
                         ["Vencido hace 1 día hábil"])  # fmt: skip
        busy = by_day[date(2026, 3, 26)]
        self.assertEqual(len(busy.entries), PER_DAY)
        self.assertEqual(busy.more, 1)
        self.assertEqual([e.is_deliverable for e in busy.entries], [True, True, True, False])
        self.assertEqual(by_day[date(2026, 3, 24)].entries, ())
        self.assertTrue(by_day[TODAY].is_today)
        self.assertFalse(by_day[date(2026, 2, 23)].in_month)
        self.assertEqual([d.day for d in found.busy_days], [date(2026, 3, 19), date(2026, 3, 26)])

    def test_month_of(self) -> None:
        self.assertEqual(month_of("2026-02", TODAY), date(2026, 2, 1))
        for raw in ("", "2026-13", "abc", "1999-01", "2026-2-1", None):
            with self.subTest(raw=raw):
                self.assertEqual(month_of(raw, TODAY), date(2026, 3, 1))
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_queries.py`
Expected: FAIL con `ImportError: cannot import name 'DeliverableFilters'` y `No module named 'suno.correspondence.deliverable_calendar'`.

- [ ] **Step 3: Implementar las consultas**

En `server/suno/correspondence/deliverable_queries.py`:

1. Imports. Se suman a los que ya hay:

```python
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlencode
from uuid import UUID

from django.db.models import Q
from django.http import Http404

from suno.core.models import (
    AuditEvent,
    Communication,
    DeliverableOrigin,
    DeliverableSeries,
    Task,
)

from .assignees import MINE, NOBODY, filter_by_assignee, with_assignee
from .deliverable_rules import OPEN_STATES, STATE_LABELS
from .states import INBOUND, OUTBOUND
```

(`Deliverable`, `DeliverableSubmission` y `Project` ya se importan; se juntan en un solo `from suno.core.models import (...)` en orden alfabético.)

2. `__all__` pasa a:

```python
__all__ = [
    "ALL",
    "LIST_STATES",
    "OPEN",
    "DeliverableFilters",
    "deliverable_history",
    "deliverable_rows",
    "deliverables_of",
    "filing_suggestions",
    "fulfilment_options",
    "get_deliverable",
    "get_series",
    "last_counterpart_id",
    "open_deliverables",
    "series_of_project",
    "submissions_of",
    "task_choices",
    "task_warnings",
    "with_deliverable_state",
]
```

3. Al final del archivo:

```python
#: Estados del filtro de la lista. Por defecto, los abiertos: la lista responde "qué vence"
#: sin tocar nada (recorrido R4).
OPEN = "abiertos"
ALL = "todos"
LIST_STATES = {OPEN: "Abiertos (pendientes y vencidos)", **STATE_LABELS, ALL: "Todos"}
HISTORY_LIMIT = 200
#: Radicados que sugiere "Radicado de la entrega" (⚑D7).
SUGGESTIONS = 30
#: Entregables que ofrece "Es la entrega de" en una comunicación (⚑D7).
OPTIONS_LIMIT = 100


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


@dataclass(frozen=True)
class DeliverableFilters:
    """Filtros de la lista de la obra (spec 3.1); un valor desconocido se ignora."""

    state: str = OPEN
    direction: str = ""
    assignee: str = ""
    entity_id: UUID | None = None
    origin: str = ""
    series_id: UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    text: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> DeliverableFilters:
        state = query.get("estado") or OPEN
        direction = query.get("sentido", "")
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        origin = query.get("origen", "")
        return cls(
            state=state if state in LIST_STATES else OPEN,
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            assignee=assignee,
            entity_id=_uuid(query.get("entidad")),
            origin=origin if origin in DeliverableOrigin.values else "",
            series_id=_uuid(query.get("serie")),
            due_from=_date(query.get("desde")),
            due_to=_date(query.get("hasta")),
            text=(query.get("texto") or "").strip()[:100],
        )

    @property
    def query(self) -> str:
        values = {
            "estado": self.state if self.state != OPEN else "",
            "sentido": self.direction,
            "responsable": self.assignee,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "origen": self.origin,
            "serie": str(self.series_id) if self.series_id else "",
            "desde": self.due_from.isoformat() if self.due_from else "",
            "hasta": self.due_to.isoformat() if self.due_to else "",
            "texto": self.text,
        }
        return urlencode({key: value for key, value in values.items() if value})

    @property
    def advanced(self) -> bool:
        """Algún filtro de "Más filtros" está puesto: se abre plegado ya abierto."""
        return bool(self.direction or self.entity_id or self.origin or self.series_id)


def deliverable_rows(
    ctx: RequestContext, project: Project, filters: DeliverableFilters, today: date
) -> QuerySet[Deliverable]:
    """La lista de la obra, por fecha de entrega, con `state`, `first_submitted_on` y
    `fu_assignee`."""
    rows = with_assignee(
        ctx,
        with_deliverable_state(
            ctx,
            scoped_qs(ctx, Deliverable)
            .filter(project=project)
            .select_related(
                "counterpart_entity", "assignee", "series", "task", "source_communication",
                "expected_type",
            ),
            today,
        ),
    )  # fmt: skip
    rows = filter_by_assignee(rows, filters.assignee, ctx.user_id)
    if filters.state == OPEN:
        rows = rows.filter(state__in=sorted(OPEN_STATES))
    elif filters.state != ALL:
        rows = rows.filter(state=filters.state)
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.entity_id:
        rows = rows.filter(counterpart_entity_id=filters.entity_id)
    if filters.origin:
        rows = rows.filter(origin=filters.origin)
    if filters.series_id:
        rows = rows.filter(series_id=filters.series_id)
    if filters.due_from:
        rows = rows.filter(due_on__gte=filters.due_from)
    if filters.due_to:
        rows = rows.filter(due_on__lte=filters.due_to)
    if filters.text:
        rows = rows.filter(
            Q(code__icontains=filters.text)
            | Q(title__icontains=filters.text)
            | Q(contract_reference__icontains=filters.text)
        )
    return rows.order_by("due_on", "code")


def get_deliverable(ctx: RequestContext, project: Project, deliverable_id: UUID) -> Deliverable:
    """404 si es de otra obra u organización (IDOR por id, spec 4.7)."""
    found = (
        scoped_qs(ctx, Deliverable)
        .select_related(
            "counterpart_entity", "assignee", "series", "task", "source_communication",
            "expected_type", "created_by", "waived_by", "voided_by",
        )
        .filter(pk=deliverable_id, project=project)
        .first()
    )  # fmt: skip
    if found is None:
        raise Http404
    return found


def get_series(ctx: RequestContext, project: Project, series_id: UUID) -> DeliverableSeries:
    found = (
        scoped_qs(ctx, DeliverableSeries)
        .select_related("counterpart_entity", "assignee", "task", "expected_type", "cancelled_by")
        .filter(pk=series_id, project=project)
        .first()
    )
    if found is None:
        raise Http404
    return found


def series_of_project(ctx: RequestContext, project: Project) -> QuerySet[DeliverableSeries]:
    return scoped_qs(ctx, DeliverableSeries).filter(project=project).order_by("title", "start_on")


def submissions_of(ctx: RequestContext, deliverable: Deliverable) -> list[DeliverableSubmission]:
    return list(
        scoped_qs(ctx, DeliverableSubmission)
        .filter(deliverable=deliverable)
        .select_related("communication", "linked_by")
        .order_by("communication__received_on", "communication__filing_number")
    )


def deliverable_history(ctx: RequestContext, deliverable: Deliverable) -> list[AuditEvent]:
    """Los eventos del entregable y los de su serie."""
    targets = [f"deliverable:{deliverable.pk}"]
    if deliverable.series_id is not None:
        targets.append(f"deliverable_series:{deliverable.series_id}")
    return list(
        scoped_qs(ctx, AuditEvent)
        .filter(target__in=targets)
        .select_related("actor")
        .order_by("-created_at")[:HISTORY_LIMIT]
    )


def filing_suggestions(
    ctx: RequestContext, project: Project, deliverable: Deliverable
) -> list[tuple[str, str]]:
    """⚑D7: las últimas comunicaciones de la obra del sentido que cumple el entregable, sin
    anular ni ligar ya a él, para el `<datalist>` de "Radicado de la entrega"."""
    return list(
        scoped_qs(ctx, Communication)
        .filter(project=project, direction=deliverable.direction, voided_at__isnull=True)
        .exclude(deliverable_links__deliverable=deliverable)
        .order_by("-registered_at", "-sequence")
        .values_list("filing_number", "subject")[:SUGGESTIONS]
    )


def fulfilment_options(
    ctx: RequestContext, project: Project, communication: Communication
) -> list[Deliverable]:
    """⚑D7: los entregables abiertos de la obra que esta comunicación puede cumplir, primero el
    que vence antes."""
    if communication.voided_at is not None:
        return []
    projects = scoped_qs(ctx, Project).filter(pk=project.pk)
    return list(
        open_deliverables(ctx, projects)
        .filter(direction=communication.direction)
        .order_by("due_on", "code")[:OPTIONS_LIMIT]
    )


def deliverables_of(
    ctx: RequestContext, communication: Communication
) -> tuple[list[Deliverable], list[DeliverableSubmission]]:
    """(Los que pide la comunicación, las entregas que es) para su detalle (⚑D29)."""
    requested = list(
        scoped_qs(ctx, Deliverable)
        .filter(source_communication=communication)
        .order_by("due_on", "code")
    )
    fulfilled = list(
        scoped_qs(ctx, DeliverableSubmission)
        .filter(communication=communication)
        .select_related("deliverable")
        .order_by("deliverable__code")
    )
    return requested, fulfilled


def last_counterpart_id(ctx: RequestContext, project: Project) -> UUID | None:
    """⚑D5: la contraparte del último entregable de la obra, si sigue activa."""
    found: UUID | None = (
        scoped_qs(ctx, Deliverable)
        .filter(project=project, counterpart_entity__is_active=True)
        .order_by("-created_at")
        .values_list("counterpart_entity_id", flat=True)
        .first()
    )
    return found


def task_choices(
    ctx: RequestContext, project: Project, keep_id: UUID | None = None
) -> list[Task]:
    """⚑D27: tareas vigentes que no son resumen, en el orden del Project, más la que ya tiene."""
    return list(
        scoped_qs(ctx, Task)
        .filter(project=project)
        .filter(Q(retired_in__isnull=True, is_summary=False) | Q(pk=keep_id))
        .order_by("sort_order")
    )


def task_warnings(deliverable: Deliverable) -> list[str]:
    """Spec decisión 4: solo avisa; nunca mueve la fecha (⚑D27)."""
    task = deliverable.task
    if task is None:
        return []
    if task.retired_in_id is not None:
        return ["La tarea ya no está en el cronograma vigente de la obra."]
    if task.finish is not None and deliverable.due_on > task.finish:
        return [f"Vence después del fin de la tarea ({task.finish:%d/%m/%Y})."]
    return []
```

- [ ] **Step 4: Implementar el calendario**

`server/suno/correspondence/deliverable_calendar.py`:

```python
"""Calendario mensual de una obra (correspondencia C4b, spec 3.2, ⚑D25).

Una tabla de lunes a domingo armada en el servidor, con los entregables abiertos y las fechas
límite de respuesta de las comunicaciones abiertas. Dos consultas por mes. Lo entregado o
cerrado no sale: el calendario responde "qué vence".
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from uuid import UUID

from suno.core.context import RequestContext
from suno.core.models import Project
from suno.core.scoping import scoped_qs

from .deliverable_queries import open_deliverables
from .deliverable_rules import add_months
from .followup_queries import open_rows
from .followup_rules import FollowupSettings, Signal, followup_signal
from .states import OVERDUE, PENDING

__all__ = ["PER_DAY", "CalendarDay", "CalendarEntry", "CalendarMonth", "month_calendar", "month_of"]

#: Más de estas en un día: "+N más" lleva a la lista filtrada (spec 3.2).
PER_DAY = 4
FIRST_YEAR = 2000
LAST_YEAR = 2100
MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
    "octubre", "noviembre", "diciembre",
)  # fmt: skip


@dataclass(frozen=True)
class CalendarEntry:
    is_deliverable: bool
    pk: UUID
    #: `ENT-0003` o el radicado.
    number: str
    label: str
    signal: Signal | None


@dataclass(frozen=True)
class CalendarDay:
    day: date
    in_month: bool
    is_today: bool
    entries: tuple[CalendarEntry, ...]
    more: int


@dataclass(frozen=True)
class CalendarMonth:
    first: date
    title: str
    weeks: tuple[tuple[CalendarDay, ...], ...]
    #: `AAAA-MM` del mes anterior y del siguiente, para los enlaces.
    previous: str
    next: str

    @property
    def busy_days(self) -> list[CalendarDay]:
        """Los días del mes con algo: la lista que se ve en el teléfono."""
        return [d for week in self.weeks for d in week if d.in_month and (d.entries or d.more)]


def month_of(value: str | None, today: date) -> date:
    """El primer día del mes `AAAA-MM`; cualquier otra cosa da el mes de hoy."""
    parts = (value or "").split("-")
    if len(parts) == 2 and len(parts[0]) == 4 and all(p.isdigit() for p in parts):
        year, month = int(parts[0]), int(parts[1])
        if FIRST_YEAR <= year <= LAST_YEAR and 1 <= month <= 12:
            return date(year, month, 1)
    return today.replace(day=1)


def _weeks(first: date) -> list[list[date]]:
    start = first - timedelta(days=first.weekday())
    last = add_months(first, 1) - timedelta(days=1)
    end = last + timedelta(days=6 - last.weekday())
    days = [start + timedelta(days=n) for n in range((end - start).days + 1)]
    return [days[n : n + 7] for n in range(0, len(days), 7)]


def month_calendar(
    ctx: RequestContext,
    project: Project,
    first: date,
    today: date,
    settings: FollowupSettings,
) -> CalendarMonth:
    weeks = _weeks(first)
    start, end = weeks[0][0], weeks[-1][-1]
    projects = scoped_qs(ctx, Project).filter(pk=project.pk)
    found: dict[date, list[CalendarEntry]] = defaultdict(list)
    deliverables = (
        open_deliverables(ctx, projects)
        .filter(due_on__range=(start, end))
        .order_by("due_on", "code")
        .values_list("pk", "code", "title", "due_on")
    )
    for pk, code, title, due in deliverables:
        state = OVERDUE if due < today else PENDING
        signal = followup_signal(state, due, today, settings, masculine=True)
        found[due].append(CalendarEntry(True, pk, code, title, signal))
    responses = (
        open_rows(ctx, projects)
        .filter(response_due_on__range=(start, end))
        .order_by("response_due_on", "filing_number")
        .values_list("pk", "filing_number", "subject", "response_due_on")
    )
    for pk, number, subject, due in responses:
        state = OVERDUE if due < today else PENDING
        found[due].append(CalendarEntry(False, pk, number, subject, followup_signal(state, due, today, settings)))
    return CalendarMonth(
        first=first,
        title=f"{MONTHS[first.month - 1]} de {first.year}",
        weeks=tuple(
            tuple(
                CalendarDay(
                    day=day,
                    in_month=day.month == first.month,
                    is_today=day == today,
                    entries=tuple(found[day][:PER_DAY]),
                    more=max(0, len(found[day]) - PER_DAY),
                )
                for day in week
            )
            for week in weeks
        ),
        previous=f"{add_months(first, -1):%Y-%m}",
        next=f"{add_months(first, 1):%Y-%m}",
    )
```

(`deliverable_calendar` importa `followup_queries`, que a su vez importa `deliverable_queries`. No hay ciclo: ni `followup_queries` ni `deliverable_queries` importan el calendario.)

- [ ] **Step 5: Excel de entregables**

En `server/suno/correspondence/export.py`:
- Imports: `from suno.core.models import Communication, Deliverable, DeliverableDirection, DeliverableOrigin` y `from .deliverable_rules import STATE_LABELS as DELIVERABLE_STATE_LABELS`.
- Al final del archivo:

```python
DELIVERABLE_SHEET = "Entregables"
DELIVERABLE_HEADER = [
    "codigo", "que_hay_que_entregar", "quien_entrega", "origen", "pedido_en", "contraparte",
    "tipo_esperado", "referencia_contrato", "responsable", "fecha_entrega", "fecha_inicial",
    "corrimiento_dias", "estado", "primera_entrega", "serie", "tarea", "fin_tarea",
]  # fmt: skip


def deliverables_workbook(rows: Sequence[Deliverable]) -> bytes:
    """La lista de entregables de la obra (spec 3.1): la convención de C1 más la serie, la
    tarea, la primera entrega y el corrimiento (`due_on − baseline_due_on`, en días). `rows`
    viene de `deliverable_queries.deliverable_rows`."""
    body = []
    for row in rows:
        first = getattr(row, "first_submitted_on", None)
        task = row.task
        body.append(
            [
                safe_cell(value)
                for value in (
                    row.code,
                    row.title,
                    DeliverableDirection(row.direction).label,
                    DeliverableOrigin(row.origin).label,
                    row.source_communication.filing_number if row.source_communication else None,
                    row.counterpart_entity.name,
                    row.expected_type.name if row.expected_type else None,
                    row.contract_reference or None,
                    str(row.assignee) if getattr(row, "fu_assignee", None) else None,
                    row.due_on.isoformat(),
                    row.baseline_due_on.isoformat(),
                    (row.due_on - row.baseline_due_on).days,
                    DELIVERABLE_STATE_LABELS[str(getattr(row, "state", ""))],
                    first.isoformat() if first else None,
                    row.series.title if row.series else None,
                    str(task) if task else None,
                    task.finish.isoformat() if task and task.finish else None,
                )
            ]
        )
    return to_xlsx(DELIVERABLE_HEADER, body, sheet_name=DELIVERABLE_SHEET)
```

- [ ] **Step 6: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_queries.py`
Expected: PASS.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_queries.py server/suno/correspondence/deliverable_calendar.py server/suno/correspondence/export.py server/suno/correspondence/tests/test_deliverable_queries.py
git commit -m "feat(correspondencia): lista, calendario, lecturas del detalle y Excel de entregables

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 9: "Mis pendientes", el contador y la lista de todas las obras con las dos clases

Spec §3.6 a §3.8 y prueba 8; ⚑D18 a ⚑D22. Es la tarea de más riesgo (riesgos 1 y 2). La regla de las comunicaciones **no cambia**: `section_filters` da las mismas condiciones, solo que escritas a través de `_Kind`. Las pruebas de C4a (`test_followup_queries`, `test_followup_project_roles`, `test_followup_navigation`, `test_followup_views` y `test_followup_performance`) son la red de seguridad y deben pasar sin tocarlas.

**Files:**
- Modify: `server/suno/correspondence/followup_queries.py` (se reemplaza completo)
- Test: `server/suno/correspondence/tests/test_deliverable_followup.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_followup.py`:

```python
"""Correspondencia C4b, spec 3.6 a 3.8 y 4.8: los entregables en "Mis pendientes", el contador y
la lista de todas las obras, con la misma regla que las comunicaciones (⚑D18). Cada fila en una
sola sección; las consultas no crecen con los datos."""

from __future__ import annotations

import itertools
import unittest
from datetime import date, timedelta
from typing import Any

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from suno.core.models import AppUser, Communication, CorrespondenceSettings, Deliverable
from suno.core.navigation import platform_navigation
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.access import readable_projects
from suno.correspondence.assignees import effective_assignee_id
from suno.correspondence.deliverable_queries import open_deliverables
from suno.correspondence.deliverable_rules import as_followup_direction
from suno.correspondence.deliverables import current_state
from suno.correspondence.followup_queries import (
    FollowupFilters,
    audience_for,
    deliverable_section_filters,
    followup_summary,
    pending_page,
    urgent_count,
)
from suno.correspondence.followup_rules import (
    ESCALATED,
    OVERDUE_MINE,
    OWED,
    TODAY_MINE,
    UNASSIGNED,
    URGENT,
    FollowupSettings,
    cutoffs,
    is_stale,
    section_of,
)

from .deliverable_factories import deliver, item, letter
from .factories import TODAY
from .followup_factories import comm
from .test_followup_queries import DATES, FollowupQueryCase

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def label(row: Communication | Deliverable) -> str:
    return row.subject if isinstance(row, Communication) else row.title


class DeliverableRuleCase(FollowupQueryCase):
    def check(self, settings: FollowupSettings, today: date = TODAY) -> None:
        """Cada entregable, para cada rol: la sección en SQL es la de `section_of`, una sola, y
        el contador suma los urgentes (aquí no hay comunicaciones)."""
        cut = cutoffs(today, settings)
        for user in (self.w.admin, self.w.contributor, self.w.viewer):
            ctx = self.w.ctx(user)
            audience = audience_for(ctx)
            expected: dict[Any, str | None] = {}
            urgent = 0
            for row in Deliverable.objects.all():
                state = current_state(ctx, row, today)
                section = section_of(
                    direction=as_followup_direction(row.direction), state=state, due=row.due_on,
                    assignee_id=effective_assignee_id(ctx, row), audience=audience, cut=cut,
                    project_id=row.project_id,
                )  # fmt: skip
                expected[row.pk] = section
                urgent += section in URGENT and not is_stale(state, row.due_on, cut)
            found: dict[Any, str | None] = dict.fromkeys(expected)
            rows = open_deliverables(ctx, readable_projects(ctx))
            for code, condition in deliverable_section_filters(ctx, audience, cut).items():
                for pk in rows.filter(condition).values_list("pk", flat=True):
                    self.assertIsNone(found[pk], "un entregable en dos secciones")
                    found[pk] = code
            with self.subTest(user=user.username, settings=settings, today=today):
                self.assertEqual(found, expected)
                self.assertEqual(urgent_count(ctx, today), urgent)


@skip_without_db
class DeliverableSameRuleTests(DeliverableRuleCase):
    def test_sql_matches_the_pure_rule(self) -> None:
        w = self.w
        gone = AppUser.objects.create_user(username="retirado", password="x", org=w.org)
        people = (None, w.admin, w.contributor, w.viewer, gone)
        for direction, assignee, due in itertools.product(("OUT", "IN"), people, DATES):
            item(w, due, direction=direction, assignee=assignee)
        # Cerrado, anulado y entregado no tienen sección; una entrega anulada lo reabre.
        item(w, TODAY, waived_at=timezone.now(), waived_by=w.admin,
             waived_reason="Ya no se pide.")  # fmt: skip
        item(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
             void_reason="Creado dos veces.")  # fmt: skip
        done = item(w, date(2026, 3, 19), assignee=w.admin)
        deliver(w, done, letter(w, date(2026, 3, 18)))
        reopened = item(w, date(2026, 3, 19), assignee=w.admin)
        deliver(w, reopened, letter(w, date(2026, 3, 18), voided_at=timezone.now(),
                                    voided_by=w.admin, void_reason="Radicada dos veces."))  # fmt: skip
        self.check(FollowupSettings())
        CorrespondenceSettings.objects.create(
            org=w.org, lead_business_days=1, escalate_after_business_days=1,
            stale_after_business_days=10, updated_by=w.admin,
        )  # fmt: skip
        self.check(FollowupSettings(1, 1, 10))

    def test_on_days_without_work(self) -> None:
        w = self.w
        for direction, assignee, due in itertools.product(
            ("OUT", "IN"), (None, w.admin, w.contributor), DATES
        ):
            item(w, due, direction=direction, assignee=assignee)
        for today in (date(2026, 3, 21), date(2026, 3, 22), date(2026, 3, 23)):
            self.check(FollowupSettings(), today)


@skip_without_db
class MixedSummaryTests(FollowupQueryCase):
    def sections(self, user: AppUser | None = None) -> dict[str, list[str]]:
        found = followup_summary(self.w.ctx(user), TODAY)
        return {s.code: [label(row) for row in s.rows] for s in found.sections}

    def test_both_classes_in_the_same_sections(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin, subject="respuesta vencida")
        item(w, date(2026, 3, 18), assignee=w.admin, title="entregable vencido")
        item(w, TODAY, assignee=w.admin, title="entregable hoy")
        item(w, date(2026, 3, 24), title="entregable libre")
        item(w, date(2026, 3, 17), assignee=w.contributor, title="entregable escalado")
        item(w, date(2026, 3, 19), direction="IN", assignee=w.admin, title="nos deben entregar")
        item(w, date(2026, 2, 8), assignee=w.admin, title="entregable antiguo")
        self.assertEqual(
            self.sections(),
            {
                OVERDUE_MINE: ["entregable vencido", "respuesta vencida"],  # por fecha: 18 y 19
                TODAY_MINE: ["entregable hoy"],
                UNASSIGNED: ["entregable libre"],
                ESCALATED: ["entregable escalado"],
                OWED: ["nos deben entregar"],
            },
        )
        self.assertEqual(followup_summary(w.ctx(), TODAY).stale, 1)
        self.assertEqual(self.sections(w.viewer), {})
        self.assertEqual(
            self.sections(w.contributor),
            {OVERDUE_MINE: ["entregable escalado"], UNASSIGNED: ["entregable libre"]},
        )

    def test_fifty_rows_across_both_classes(self) -> None:
        for _ in range(30):
            comm(self.w, TODAY)
            item(self.w, TODAY)
        section = followup_summary(self.w.ctx(), TODAY).sections[0]
        self.assertEqual((section.code, len(section.rows), section.total), (UNASSIGNED, 50, 60))

    def test_the_same_queries_with_few_or_many(self) -> None:
        w = self.w
        ctx = w.ctx()

        def queries() -> int:
            with CaptureQueriesContext(connection) as captured:
                followup_summary(ctx, TODAY)
            return len(captured)

        for due in (date(2026, 3, 19), TODAY, date(2026, 3, 17)):
            comm(w, due, assignee=w.admin)
            item(w, due, assignee=w.admin)
            comm(w, due)
            item(w, due)
        few = queries()
        for due in (date(2026, 3, 19), TODAY, date(2026, 3, 17)):
            for _ in range(20):
                comm(w, due, assignee=w.admin)
                item(w, due, assignee=w.admin)
        self.assertEqual(queries(), few)
        self.assertLessEqual(few, 15)


@skip_without_db
class CounterTests(FollowupQueryCase):
    def test_one_query_with_both_classes(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), assignee=w.admin)  # suma
        item(w, TODAY, assignee=w.admin)  # suma
        item(w, date(2026, 3, 17), assignee=w.contributor)  # escalado: suma al Gestor
        item(w, date(2026, 3, 24), assignee=w.admin)  # pronto: no suma
        item(w, date(2026, 3, 19), direction="IN", assignee=w.admin)  # nos deben: no suma
        item(w, date(2026, 2, 8), assignee=w.admin)  # antiguo: no suma
        ctx = w.ctx()
        with CaptureQueriesContext(connection) as captured:
            found = platform_navigation(ctx)["CORRESPONDENCE_URGENT"]
        sql = [
            q["sql"]
            for q in captured.captured_queries
            if "SAVEPOINT" not in q["sql"]
            and ('"communication"' in q["sql"] or '"deliverable"' in q["sql"])
        ]
        self.assertEqual((found, len(sql)), (3, 1))
        self.assertIn('"deliverable"', sql[0])
        self.assertEqual(urgent_count(w.ctx(w.contributor), TODAY), 1)

    def test_only_deliverables(self) -> None:
        item(self.w, TODAY, assignee=self.w.admin)
        self.assertEqual(urgent_count(self.w.ctx(), TODAY), 1)


@skip_without_db
class MixedListTests(FollowupQueryCase):
    def rows(self, user: AppUser | None = None, **query: str) -> list[str]:
        _page, rows = pending_page(self.w.ctx(user), FollowupFilters.from_query(query), TODAY, None)
        return [label(row) for row in rows]

    def test_mixed_by_date_and_the_class_filter(self) -> None:
        w = self.w
        comm(w, date(2026, 3, 19), subject="respuesta")
        item(w, date(2026, 3, 18), title="entregable")
        item(w, date(2026, 4, 8), direction="IN", title="nos deben", counterpart_entity=w.supplier)
        item(w, TODAY, title="otra obra", project=w.other_project)
        self.assertEqual(self.rows(), ["entregable", "respuesta", "otra obra", "nos deben"])
        self.assertEqual(self.rows(clase="respuestas"), ["respuesta"])
        self.assertEqual(self.rows(clase="entregables"), ["entregable", "otra obra", "nos deben"])
        # "Sentido" habla de la obligación (⚑D22): IN es lo que debemos.
        self.assertEqual(self.rows(sentido="IN"), ["entregable", "respuesta", "otra obra"])
        self.assertEqual(self.rows(sentido="OUT"), ["nos deben"])
        self.assertEqual(self.rows(entidad=str(w.supplier.pk)), ["nos deben"])
        self.assertEqual(self.rows(obra=str(w.project.pk), estado="vencida"),
                         ["entregable", "respuesta"])  # fmt: skip
        self.assertEqual(self.rows(seccion=UNASSIGNED), ["entregable", "respuesta", "otra obra"])
        self.assertEqual(self.rows(desde="2026-04-01"), ["nos deben"])
        self.assertEqual(self.rows(clase="otra"), self.rows())

    def test_pagination_across_both(self) -> None:
        w = self.w
        for n in range(30):
            comm(w, TODAY + timedelta(days=n), subject=f"r{n:02d}")
            item(w, TODAY + timedelta(days=n), title=f"e{n:02d}")
        page, rows = pending_page(w.ctx(), FollowupFilters(), TODAY, "2")
        self.assertEqual((page.paginator.count, len(rows)), (60, 10))
        # El mismo día, por número: "ENT-…" va antes que "T-E-…".
        self.assertEqual([label(row) for row in rows][:4], ["e25", "r25", "e26", "r26"])

    def test_the_query_round_trips_with_the_class(self) -> None:
        filters = FollowupFilters.from_query({"clase": "entregables", "sentido": "IN"})
        self.assertEqual(filters.query, "sentido=IN&clase=entregables")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_followup.py`
Expected: FAIL con `ImportError: cannot import name 'deliverable_section_filters'`.

- [ ] **Step 3: Reemplazar `followup_queries.py`**

`server/suno/correspondence/followup_queries.py`, completo:

```python
"""Consultas del seguimiento (correspondencia C4a, spec 1.3, 3 y 4; C4b, spec 3.6 a 3.8).

- `section_filters` expresa en SQL la misma regla que `followup_rules.section_of`
  (`test_followup_queries` comprueba que coinciden). Son condiciones sobre columnas y
  excluyentes: entre las abiertas, vencida es `fecha < hoy` (⚑D7 de C4a). Lo propio se compara
  con `assignee_id` sin revisar el acceso: quien mira una obra legible lo tiene.
- C4b (⚑D18): los entregables entran con la misma regla. `_Kind` dice cuál es la columna de la
  fecha y qué sentido es "lo que debemos": un entregable `OUT` se sigue como una entrante.
  `test_deliverable_followup` comprueba la de los entregables.
- `followup_summary` hace un número constante de consultas (⚑D10 de C4a, ⚑D19 de C4b).
- `urgent_count` es una sola consulta (⚑D8 de C4a, ⚑D20 de C4b): corre en cada página, dentro
  del menú. Este módulo no importa los servicios porque lo carga `core.navigation`.
- `pending_page` pagina las dos clases juntas con un `UNION ALL` de llaves (⚑D21).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache, reduce
from operator import or_
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

from django.contrib.postgres.fields import ArrayField
from django.core.paginator import Page, Paginator
from django.db.models import (
    Count,
    DateField,
    Exists,
    F,
    Func,
    IntegerField,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Value,
)
from django.db.models.functions import Coalesce

from suno.core.access import AccessScope, Section
from suno.core.context import RequestContext
from suno.core.models import (
    Communication,
    CommunicationResponse,
    CorrespondenceSettings,
    Deliverable,
    Project,
)
from suno.core.policies import (
    can_reassign_correspondence,
    can_see_escalated_correspondence,
    can_see_unassigned_correspondence,
    can_take_correspondence,
)
from suno.core.scoping import scoped_qs

from .access import readable_projects
from .assignees import MINE, NOBODY, Assignable, assignable_q, filter_by_assignee, with_assignee
from .deadlines import business_days_back
from .deliverable_queries import open_deliverables, with_deliverable_state
from .deliverable_rules import as_followup_direction
from .followup_rules import (
    ESCALATE_RANGE,
    ESCALATED,
    EVERYWHERE,
    NOWHERE,
    OVERDUE_MINE,
    OWED,
    SECTION_LABELS,
    SECTIONS,
    SHOWS_ASSIGNEE,
    SOON_MINE,
    STALE,
    STALE_RANGE,
    TODAY_MINE,
    UNASSIGNED,
    Audience,
    Cutoffs,
    FollowupSettings,
    Reach,
    cutoffs,
)
from .queries import PAGE_SIZE, involves, with_state
from .states import INBOUND, OUTBOUND

__all__ = [
    "ALL",
    "CLASSES",
    "CLASS_DELIVERABLES",
    "CLASS_RESPONSES",
    "LIST_STATES",
    "SECTION_LIMIT",
    "FollowupFilters",
    "FollowupSection",
    "FollowupSummary",
    "SubqueryCount",
    "audience_for",
    "deliverable_followup_rows",
    "deliverable_section_filters",
    "escalated_reach",
    "followup_rows",
    "followup_summary",
    "load_settings",
    "open_rows",
    "pending_key",
    "pending_page",
    "pending_querysets",
    "section_filters",
    "unassigned_reach",
    "urgent_count",
]

SECTION_LIMIT = 50
#: Estados de la lista (spec 3.3 de C4a); "todas" incluye las cerradas y entregadas (⚑D13).
ALL = "todas"
LIST_STATES = {
    "pendiente": "Pendiente",
    "pronto": "Vence pronto",
    "vencida": "Vencida",
    STALE: "Vencida antigua",
    ALL: "Todas (también cerradas y entregadas)",
}
#: Filtro "Clase" de la lista (C4b, spec 3.8, ⚑D21); vacío, las dos.
CLASS_RESPONSES = "respuestas"
CLASS_DELIVERABLES = "entregables"
CLASSES = {CLASS_RESPONSES: "Respuestas", CLASS_DELIVERABLES: "Entregables"}


def load_settings(ctx: RequestContext) -> FollowupSettings:
    """La configuración de la organización; sin fila, los valores por defecto (spec 1.3)."""
    row = (
        scoped_qs(ctx, CorrespondenceSettings)
        .values_list(
            "lead_business_days", "escalate_after_business_days", "stale_after_business_days"
        )
        .first()
    )
    return FollowupSettings(*row) if row is not None else FollowupSettings()


@dataclass
class _Site:
    """Una obra para las políticas (`ProjectResource`), sin cargarla."""

    org_id: UUID
    id: UUID


def _reach(ctx: RequestContext, anywhere: bool, allowed: Callable[[UUID], bool]) -> Reach:
    """Las obras donde `allowed`. Con un acceso de toda la organización el rol es el mismo en
    todas; si no, se pregunta por cada obra del alcance con su rol (#222). Sin consultas."""
    access = ctx.access_for(Section.CORRESPONDENCE)
    if access is None or not anywhere:
        return NOWHERE
    if access.scope == AccessScope.ORGANIZATION:
        return EVERYWHERE
    return Reach(projects=frozenset(p for p in access.project_ids if allowed(p)))


def unassigned_reach(ctx: RequestContext) -> Reach:
    """Obras de "Sin responsable": donde puede tomarlas (⚑D29)."""
    return _reach(
        ctx,
        can_see_unassigned_correspondence(ctx, ctx.org_id),
        lambda p: can_take_correspondence(ctx, Assignable(ctx.org_id, p, None)),
    )


def escalated_reach(ctx: RequestContext) -> Reach:
    """Obras de "Escaladas" y de lo que nos deben sin responsable: donde es Gestor (⚑D29)."""
    return _reach(
        ctx,
        can_see_escalated_correspondence(ctx, ctx.org_id),
        lambda p: can_reassign_correspondence(ctx, _Site(ctx.org_id, p)),
    )


def audience_for(ctx: RequestContext) -> Audience:
    return Audience(
        user_id=ctx.user_id,
        unassigned=unassigned_reach(ctx),
        escalated=escalated_reach(ctx),
    )


def _within(found: Reach) -> Q:
    return Q() if found.everywhere else Q(project_id__in=sorted(found.projects))


@dataclass(frozen=True)
class _Kind:
    """Una clase de pendiente (C4b, ⚑D18): la columna de la fecha y el sentido de lo que debemos
    y de lo que nos deben. Las dos tablas tienen `direction`, `assignee_id` y `project_id`."""

    due: str
    owe: str
    owed: str

    def due_q(self, lookup: str, value: Any) -> Q:
        return Q(**{f"{self.due}{lookup}": value})


_RESPONSES = _Kind(due="response_due_on", owe=INBOUND, owed=OUTBOUND)
_DELIVERABLES = _Kind(due="due_on", owe=OUTBOUND, owed=INBOUND)


def open_rows(ctx: RequestContext, projects: QuerySet[Project]) -> QuerySet[Communication]:
    """Lo **pendiente** de C4a (spec 3.1): requiere respuesta, sin anular, sin cerrar y sin una
    respuesta vigente. Es `state in (pending, overdue)` de C1 escrito sobre columnas, para usar
    el índice `communication_open_due_idx`."""
    answered = scoped_qs(ctx, CommunicationResponse).filter(
        request=OuterRef("pk"), response__voided_at__isnull=True
    )
    return (
        scoped_qs(ctx, Communication)
        .filter(
            project__in=projects,
            requires_response=True,
            voided_at__isnull=True,
            closed_without_response_at__isnull=True,
        )
        .filter(~Exists(answered))
    )


def _escalated(ctx: RequestContext, until: Any, kind: _Kind = _RESPONSES) -> Q:
    """Lo que debemos, de otro responsable con acceso, vencido hasta `until` (una fecha o su
    expresión en SQL)."""
    return (
        Q(direction=kind.owe, assignee__isnull=False)
        & kind.due_q("__lte", until)
        & ~Q(assignee_id=ctx.user_id)
        & assignable_q(ctx)
    )


def _section_filters(
    ctx: RequestContext, audience: Audience, cut: Cutoffs, kind: _Kind
) -> dict[str, Q]:
    mine = Q(assignee_id=audience.user_id)
    nobody = Q(assignee__isnull=True) | ~assignable_q(ctx)
    owe = Q(direction=kind.owe)
    found = {
        OVERDUE_MINE: owe & mine & kind.due_q("__lt", cut.today),
        TODAY_MINE: owe & mine & kind.due_q("", cut.today),
        SOON_MINE: owe
        & mine
        & kind.due_q("__gt", cut.today)
        & kind.due_q("__lte", cut.soon_until),
    }
    owed = mine
    if audience.unassigned.anywhere:
        found[UNASSIGNED] = (
            owe & kind.due_q("__lte", cut.soon_until) & nobody & _within(audience.unassigned)
        )
    if audience.escalated.anywhere:
        found[ESCALATED] = _escalated(ctx, cut.escalate_until, kind) & _within(audience.escalated)
        owed = mine | (nobody & _within(audience.escalated))
    found[OWED] = Q(direction=kind.owed) & kind.due_q("__lt", cut.today) & owed
    return found


def section_filters(ctx: RequestContext, audience: Audience, cut: Cutoffs) -> dict[str, Q]:
    """La condición de cada sección que este usuario puede ver, sobre filas de `open_rows`."""
    return _section_filters(ctx, audience, cut, _RESPONSES)


def deliverable_section_filters(
    ctx: RequestContext, audience: Audience, cut: Cutoffs
) -> dict[str, Q]:
    """Lo mismo sobre filas de `deliverable_queries.open_deliverables` (C4b, ⚑D18)."""
    return _section_filters(ctx, audience, cut, _DELIVERABLES)


@dataclass(frozen=True)
class FollowupSection:
    code: str
    #: Comunicaciones y entregables mezclados por fecha (`pending_key`).
    rows: list[Communication | Deliverable]
    total: int

    @property
    def label(self) -> str:
        return SECTION_LABELS[self.code]

    @property
    def shows_assignee(self) -> bool:
        return self.code in SHOWS_ASSIGNEE

    @property
    def can_take(self) -> bool:
        """Quien ve "Sin responsable" puede tomar sus filas (spec 3.2 de C4a)."""
        return self.code == UNASSIGNED


@dataclass(frozen=True)
class FollowupSummary:
    sections: list[FollowupSection]
    #: Antiguas que caerían en alguna de estas secciones (⚑D11 de C4a), de las dos clases.
    stale: int
    settings: FollowupSettings


def _shown(ctx: RequestContext, rows: QuerySet[Communication], today: date) -> Any:
    """Lo que pinta una fila: estado, contraparte, responsable efectivo y relaciones."""
    return with_assignee(ctx, with_state(ctx, rows, today)).select_related(
        "project", "type", "sender_entity", "assignee"
    )


def _shown_deliverables(ctx: RequestContext, rows: QuerySet[Deliverable], today: date) -> Any:
    return with_assignee(ctx, with_deliverable_state(ctx, rows, today)).select_related(
        "project", "counterpart_entity", "assignee"
    )


def pending_key(row: Communication | Deliverable) -> tuple[date, str]:
    """El orden de las dos clases mezcladas (spec 3.6): por fecha límite y número."""
    if isinstance(row, Deliverable):
        return row.due_on, row.code
    return row.response_due_on or date.max, row.filing_number


def _counts(rows: QuerySet[Any], filters: dict[str, Q], fresh: Q) -> dict[str, int]:
    """El total de cada sección y de las antiguas, en una consulta."""
    found: dict[str, int] = rows.aggregate(
        stale=Count("pk", filter=~fresh & reduce(or_, filters.values())),
        **{code: Count("pk", filter=fresh & condition) for code, condition in filters.items()},
    )
    return found


def followup_summary(ctx: RequestContext, today: date) -> FollowupSummary:
    """Las secciones con las dos clases (⚑D19): la configuración, una agregada por clase y, por
    sección no vacía, una consulta por clase con filas."""
    settings = load_settings(ctx)
    cut = cutoffs(today, settings)
    projects = readable_projects(ctx)
    audience = audience_for(ctx)
    responses = open_rows(ctx, projects)
    deliverables = open_deliverables(ctx, projects)
    response_filters = section_filters(ctx, audience, cut)
    deliverable_filters = deliverable_section_filters(ctx, audience, cut)
    response_fresh = Q(response_due_on__gt=cut.stale_until)
    deliverable_fresh = Q(due_on__gt=cut.stale_until)
    response_counts = _counts(responses, response_filters, response_fresh)
    deliverable_counts = _counts(deliverables, deliverable_filters, deliverable_fresh)
    sections = []
    for code in SECTIONS:
        total = response_counts.get(code, 0) + deliverable_counts.get(code, 0)
        if not total:
            continue
        rows: list[Communication | Deliverable] = []
        if response_counts.get(code):
            rows.extend(
                _shown(ctx, responses.filter(response_fresh & response_filters[code]), today)
                .order_by("response_due_on", "filing_number")[:SECTION_LIMIT]
            )
        if deliverable_counts.get(code):
            rows.extend(
                _shown_deliverables(
                    ctx, deliverables.filter(deliverable_fresh & deliverable_filters[code]), today
                ).order_by("due_on", "code")[:SECTION_LIMIT]
            )
        rows.sort(key=pending_key)
        sections.append(FollowupSection(code=code, rows=rows[:SECTION_LIMIT], total=total))
    return FollowupSummary(
        sections=sections,
        stale=response_counts["stale"] + deliverable_counts["stale"],
        settings=settings,
    )


@lru_cache(maxsize=4)
def _cut_dates(today: date) -> tuple[date, ...]:
    """El corte de 1, 2, … 120 días hábiles de atraso (posición 1 en SQL)."""
    highest = max(ESCALATE_RANGE[1], STALE_RANGE[1])
    return tuple(business_days_back(today, days) for days in range(1, highest + 1))


def _cut(ctx: RequestContext, field: str, default: int, today: date) -> Func:
    """La fecha de corte que corresponde a la configuración de la organización, dentro de la
    misma consulta (⚑D8 de C4a): `(ARRAY[fechas])[(SELECT campo …)]`."""
    days = Coalesce(
        Subquery(scoped_qs(ctx, CorrespondenceSettings).values(field)[:1]), Value(default)
    )
    dates = Value(list(_cut_dates(today)), output_field=ArrayField(DateField()))
    return Func(
        dates, days, template="(%(expressions)s]", arg_joiner=")[", output_field=DateField()
    )


class SubqueryCount(Subquery):
    """`(SELECT COUNT(*) FROM (…))`: cuántas filas trae otra consulta, dentro de esta (C4b,
    ⚑D20). Comprobado con Django 5.2 y PostgreSQL 16 al escribir el plan."""

    template = "(SELECT COUNT(*) FROM (%(subquery)s) _count)"
    output_field = IntegerField()


def _urgent(
    ctx: RequestContext, rows: QuerySet[Any], kind: _Kind, today: date, escalated: Reach
) -> QuerySet[Any]:
    """Lo que debemos, vencido o que vence hoy, a mi cargo o escalado; sin las antiguas."""
    defaults = FollowupSettings()
    stale = _cut(ctx, "stale_after_business_days", defaults.stale_after_business_days, today)
    urgent = Q(assignee_id=ctx.user_id)
    if escalated.anywhere:
        until = _cut(
            ctx, "escalate_after_business_days", defaults.escalate_after_business_days, today
        )
        urgent |= _within(escalated) & _escalated(ctx, until, kind)
    return (
        rows.filter(Q(direction=kind.owe) & kind.due_q("__lte", today) & kind.due_q("__gt", stale))
        .filter(urgent)
    )


def urgent_count(ctx: RequestContext, today: date) -> int:
    """Contador del menú (spec 4 de C4a y 3.7 de C4b): vencidas y que vencen hoy a mi cargo y,
    para el Gestor, las escaladas, de las dos clases; sin las antiguas. Una consulta: la de las
    comunicaciones, con los entregables como subconsulta (⚑D20)."""
    projects = readable_projects(ctx)
    escalated = escalated_reach(ctx)
    responses = _urgent(ctx, open_rows(ctx, projects), _RESPONSES, today, escalated)
    deliverables = _urgent(ctx, open_deliverables(ctx, projects), _DELIVERABLES, today, escalated)
    found = responses.aggregate(
        total=Count("pk") + Coalesce(SubqueryCount(deliverables.order_by().values("pk")), Value(0))
    )
    return int(found["total"])


def _uuid(value: str | None) -> UUID | None:
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _date(value: str | None) -> date | None:
    try:
        return date.fromisoformat(value) if value else None
    except ValueError:
        return None


@dataclass(frozen=True)
class FollowupFilters:
    """Filtros de la lista de la organización (spec 3.3 de C4a; "Clase", C4b); un valor
    desconocido se ignora. `direction` habla de la obligación (⚑D22): `IN` es lo que debemos
    (una entrante o un entregable nuestro) y `OUT`, lo que nos deben."""

    project_id: UUID | None = None
    assignee: str = ""
    direction: str = ""
    state: str = ""
    entity_id: UUID | None = None
    due_from: date | None = None
    due_to: date | None = None
    section: str = ""
    kind: str = ""

    @classmethod
    def from_query(cls, query: Mapping[str, str]) -> FollowupFilters:
        assignee = query.get("responsable", "")
        if assignee not in (MINE, NOBODY):
            assignee = str(_uuid(assignee) or "")
        direction = query.get("sentido", "")
        state = query.get("estado", "")
        section = query.get("seccion", "")
        kind = query.get("clase", "")
        return cls(
            project_id=_uuid(query.get("obra")),
            assignee=assignee,
            direction=direction if direction in (INBOUND, OUTBOUND) else "",
            state=state if state in LIST_STATES else "",
            entity_id=_uuid(query.get("entidad")),
            due_from=_date(query.get("desde")),
            due_to=_date(query.get("hasta")),
            section=section if section in (*SECTIONS, STALE) else "",
            kind=kind if kind in CLASSES else "",
        )

    @property
    def query(self) -> str:
        values = {
            "obra": str(self.project_id) if self.project_id else "",
            "responsable": self.assignee,
            "sentido": self.direction,
            "estado": self.state,
            "entidad": str(self.entity_id) if self.entity_id else "",
            "desde": self.due_from.isoformat() if self.due_from else "",
            "hasta": self.due_to.isoformat() if self.due_to else "",
            "seccion": self.section,
            "clase": self.kind,
        }
        return urlencode({key: value for key, value in values.items() if value})


def _projects(ctx: RequestContext, filters: FollowupFilters) -> QuerySet[Project]:
    """Las obras visibles; una obra ajena o sin acceso da una lista vacía."""
    projects = readable_projects(ctx)
    return projects.filter(pk=filters.project_id) if filters.project_id else projects


def _narrow(
    rows: QuerySet[Any],
    kind: _Kind,
    filters: FollowupFilters,
    cut: Cutoffs,
    conditions: dict[str, Q],
) -> QuerySet[Any]:
    """Estado, sección y fechas: lo mismo en las dos clases."""
    if filters.state == "pendiente":
        rows = rows.filter(kind.due_q("__gt", cut.soon_until))
    elif filters.state == "pronto":
        rows = rows.filter(kind.due_q("__gte", cut.today) & kind.due_q("__lte", cut.soon_until))
    elif filters.state == "vencida":
        rows = rows.filter(kind.due_q("__lt", cut.today) & kind.due_q("__gt", cut.stale_until))
    elif filters.state == STALE:
        rows = rows.filter(kind.due_q("__lte", cut.stale_until))
    if filters.section == STALE:
        rows = rows.filter(reduce(or_, conditions.values())).filter(
            kind.due_q("__lte", cut.stale_until)
        )
    elif filters.section in conditions:
        rows = rows.filter(conditions[filters.section]).filter(
            kind.due_q("__gt", cut.stale_until)
        )
    elif filters.section:
        rows = rows.none()
    if filters.due_from:
        rows = rows.filter(kind.due_q("__gte", filters.due_from))
    if filters.due_to:
        rows = rows.filter(kind.due_q("__lte", filters.due_to))
    return rows


def followup_rows(
    ctx: RequestContext,
    filters: FollowupFilters,
    today: date,
    *,
    settings: FollowupSettings | None = None,
) -> Any:
    """Las comunicaciones de la lista de las obras visibles."""
    cut = cutoffs(today, settings or load_settings(ctx))
    projects = _projects(ctx, filters)
    if filters.state == ALL and not filters.section:
        rows: QuerySet[Communication] = scoped_qs(ctx, Communication).filter(project__in=projects)
    else:
        rows = open_rows(ctx, projects)
    conditions = section_filters(ctx, audience_for(ctx), cut) if filters.section else {}
    rows = _narrow(rows, _RESPONSES, filters, cut, conditions)
    if filters.direction:
        rows = rows.filter(direction=filters.direction)
    if filters.entity_id:
        rows = rows.filter(involves(ctx, filters.entity_id))
    found = filter_by_assignee(_shown(ctx, rows, today), filters.assignee, ctx.user_id)
    return found.order_by(F("response_due_on").asc(nulls_last=True), "filing_number")


def deliverable_followup_rows(
    ctx: RequestContext,
    filters: FollowupFilters,
    today: date,
    *,
    settings: FollowupSettings | None = None,
) -> Any:
    """Los entregables de la lista de las obras visibles (C4b, spec 3.8), con los mismos
    filtros. `sentido` se invierte (⚑D22)."""
    cut = cutoffs(today, settings or load_settings(ctx))
    projects = _projects(ctx, filters)
    if filters.state == ALL and not filters.section:
        rows: QuerySet[Deliverable] = scoped_qs(ctx, Deliverable).filter(project__in=projects)
    else:
        rows = open_deliverables(ctx, projects)
    conditions = (
        deliverable_section_filters(ctx, audience_for(ctx), cut) if filters.section else {}
    )
    rows = _narrow(rows, _DELIVERABLES, filters, cut, conditions)
    if filters.direction:
        rows = rows.filter(direction=as_followup_direction(filters.direction))
    if filters.entity_id:
        rows = rows.filter(counterpart_entity_id=filters.entity_id)
    found = filter_by_assignee(_shown_deliverables(ctx, rows, today), filters.assignee, ctx.user_id)
    return found.order_by("due_on", "code")


def pending_querysets(
    ctx: RequestContext, filters: FollowupFilters, today: date, settings: FollowupSettings
) -> tuple[Any, Any]:
    """(Comunicaciones, entregables) de la lista; `None` la clase que el filtro "Clase" quita."""
    responses = (
        followup_rows(ctx, filters, today, settings=settings)
        if filters.kind != CLASS_DELIVERABLES
        else None
    )
    deliverables = (
        deliverable_followup_rows(ctx, filters, today, settings=settings)
        if filters.kind != CLASS_RESPONSES
        else None
    )
    return responses, deliverables


def pending_page(
    ctx: RequestContext, filters: FollowupFilters, today: date, number: str | None
) -> tuple[Page[Any], list[Communication | Deliverable]]:
    """La lista mezclada (⚑D21): un `UNION ALL` de llaves (clase, id, fecha, número) paginado
    por fecha y número; después, una consulta por clase con las filas de la página."""
    responses, deliverables = pending_querysets(ctx, filters, today, load_settings(ctx))
    keys: list[QuerySet[Any]] = []
    if responses is not None:
        keys.append(
            responses.annotate(
                fu_kind=Value(CLASS_RESPONSES),
                fu_due=Coalesce("response_due_on", Value(date.max)),
                fu_number=F("filing_number"),
            )
            .values_list("fu_kind", "pk", "fu_due", "fu_number")
            .order_by()
        )
    if deliverables is not None:
        keys.append(
            deliverables.annotate(
                fu_kind=Value(CLASS_DELIVERABLES), fu_due=F("due_on"), fu_number=F("code")
            )
            .values_list("fu_kind", "pk", "fu_due", "fu_number")
            .order_by()
        )
    combined = keys[0] if len(keys) == 1 else keys[0].union(keys[1], all=True)
    page = Paginator(combined.order_by("fu_due", "fu_number"), PAGE_SIZE).get_page(number)
    wanted = list(page.object_list)
    found: dict[tuple[str, UUID], Communication | Deliverable] = {}
    for kind, rows in ((CLASS_RESPONSES, responses), (CLASS_DELIVERABLES, deliverables)):
        ids = [pk for name, pk, _due, _number in wanted if name == kind]
        if rows is not None and ids:
            found.update({(kind, row.pk): row for row in rows.filter(pk__in=ids)})
    return page, [found[(kind, pk)] for kind, pk, _due, _number in wanted]
```

Diferencias con C4a, para la revisión: `section_filters`, `_escalated`, `followup_rows` y `urgent_count` dan las mismas condiciones que antes; `followup_rows` acepta `settings` y usa `_narrow`; el estado "todas" cambia su etiqueta. `followup_summary` agrega una agregada (la de entregables), así que "Mis pendientes" hace una consulta más que en C4a. `test_followup_performance` sigue comparando muchas y pocas dentro de la misma prueba.

- [ ] **Step 4: Correr las pruebas nuevas y las de C4a**

Run: `RUN suno/correspondence/tests/test_deliverable_followup.py suno/correspondence/tests/test_followup_queries.py suno/correspondence/tests/test_followup_project_roles.py suno/correspondence/tests/test_followup_navigation.py suno/correspondence/tests/test_followup_views.py`

Expected: PASS. En las pruebas de C4a no debe cambiar nada. Si falla `test_followup_navigation.test_counts_what_is_urgent_in_one_query`, mirar la consulta del contador:
- tiene que seguir siendo una;
- la de entregables va dentro como `(SELECT COUNT(*) FROM (...) _count)`.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/followup_queries.py server/suno/correspondence/tests/test_deliverable_followup.py
git commit -m "feat(correspondencia): entregables en Mis pendientes, en el contador y en la lista de las obras

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 10: Formularios

Spec §3; ⚑D5, ⚑D7, ⚑D13, ⚑D26 y ⚑D28. Los textos están en lenguaje de obra. Las plantillas pintan los campos uno por uno, con "Más opciones" plegado. `opens_more()` abre el `<details>` cuando hay un error o un valor adentro, para que nada quede escondido.

**Files:**
- Create: `server/suno/correspondence/deliverable_forms.py`
- Test: `server/suno/correspondence/tests/test_deliverable_forms.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_forms.py`:

```python
"""Correspondencia C4b: los formularios piden lo mínimo y traducen a los datos de los
servicios."""

from __future__ import annotations

import unittest
import uuid
from datetime import date

from django.test import TestCase

from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverable_forms import (
    DeliverableEditForm,
    DeliverableForm,
    FulfilForm,
    SeriesForm,
)

from .deliverable_factories import item
from .factories import corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class FormTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()
        self.choices = {
            "entities": [self.w.supervisor, self.w.supplier],
            "types": [self.w.oficio],
            "tasks": [],
            "assignees": [self.w.admin],
        }

    def test_three_fields_are_enough(self) -> None:
        form = DeliverableForm(
            {"nonce": "n", "title": "Informe", "counterpart": str(self.w.supervisor.pk),
             "due_on": "2026-04-06", "direction": "OUT"},
            **self.choices,
        )  # fmt: skip
        self.assertTrue(form.is_valid(), form.errors)
        data = form.to_data()
        self.assertEqual((data.title, data.due_on, data.assignee_id, data.task_id),
                         ("Informe", date(2026, 4, 6), None, None))  # fmt: skip
        self.assertFalse(form.opens_more())
        required = {name for name, field in form.fields.items() if field.required}
        self.assertEqual(required, {"title", "counterpart", "due_on", "direction"})

    def test_more_options_open_when_they_have_something(self) -> None:
        form = DeliverableForm(
            {"title": "Informe", "counterpart": str(self.w.supervisor.pk), "due_on": "2026-04-06",
             "direction": "OUT", "contract_reference": "Cláusula 7.3"},
            **self.choices,
        )  # fmt: skip
        self.assertTrue(form.is_valid())
        self.assertTrue(form.opens_more())

    def test_the_edit_form_keeps_what_it_showed(self) -> None:
        found = item(self.w, date(2026, 4, 6), description="a\nb")
        initial = DeliverableEditForm.initial_for(found)
        self.assertEqual(initial["shown_title"], found.title)
        sent = {**initial, "title": "Nuevo", "description": "a\r\nb"}
        form = DeliverableEditForm(sent, **self.choices)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.to_edit().title, "Nuevo")
        self.assertEqual(form.shown().title, found.title)
        self.assertEqual(form.shown().counterpart_entity_id, self.w.supervisor.pk)
        self.assertNotIn("due_on", form.fields)  # la fecha se reprograma (Gestor)

    def test_a_series_in_five_fields(self) -> None:
        form = SeriesForm(
            {"nonce": "n", "title": "Informe mensual", "counterpart": str(self.w.supervisor.pk),
             "direction": "OUT", "interval": "1", "frequency": "monthly",
             "start_on": "2027-01-05", "end_on": "2027-12-31", "adjust": "next"},
            **self.choices,
        )  # fmt: skip
        self.assertTrue(form.is_valid(), form.errors)
        data = form.to_data()
        self.assertEqual((data.frequency, data.count, data.last_day, data.adjust),
                         ("monthly", None, False, "next"))  # fmt: skip
        self.assertFalse(form.opens_more())
        self.assertNotIn("shown_version", form.fields)
        self.assertNotIn("nonce", SeriesForm(editing=True, **self.choices).fields)

    def test_fulfil_only_offers_the_options(self) -> None:
        mine = item(self.w, date(2026, 4, 6), title="Informe de marzo")
        form = FulfilForm({"entregable": str(uuid.uuid4())}, options=[mine])
        self.assertFalse(form.is_valid())
        self.assertIn("Informe de marzo", form.fields["entregable"].choices[1][1])
        self.assertTrue(FulfilForm({"entregable": str(mine.pk)}, options=[mine]).is_valid())
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_forms.py`
Expected: FAIL con `ModuleNotFoundError: No module named 'suno.correspondence.deliverable_forms'`.

- [ ] **Step 3: Implementar**

`server/suno/correspondence/deliverable_forms.py`:

```python
"""Formularios de los entregables (correspondencia C4b, spec 3). Sin JavaScript (ADR-0020):
"Más opciones" es un `<details>` de la plantilla y la vista previa de una serie es otro envío
del formulario. Textos en lenguaje de obra (condición del usuario)."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Any
from uuid import UUID

from django import forms

from suno.core.models import (
    AppUser,
    CommunicationType,
    CorrespondenceEntity,
    Deliverable,
    DeliverableDirection,
    Task,
)

from .deliverable_rules import ADJUST_LABELS, FREQUENCY_LABELS, MAX_OCCURRENCES, MONTHLY, NEXT
from .deliverable_series import SeriesData
from .deliverables import DeliverableData, DeliverableEdit
from .forms import EMPTY, NO_ASSIGNEE

__all__ = [
    "ADVANCED",
    "SHOWN",
    "DeliverableEditForm",
    "DeliverableForm",
    "FulfilForm",
    "RescheduleForm",
    "SeriesForm",
    "SubmitForm",
]

#: Lo que va plegado en "Más opciones" (⚑D5).
ADVANCED = ("description", "contract_reference", "expected_type", "task")
#: Lo que "Editar" recuerda haber mostrado (⚑D26), con el nombre del campo del formulario.
SHOWN = ("title", "counterpart", "description", "contract_reference", "expected_type", "task")
SERIES_ADVANCED = ("count", "last_day", "adjust", *ADVANCED)


def _date() -> forms.DateInput:
    return forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


def _uuid(value: str | None) -> UUID | None:
    """Un id del formulario; vacío o ilegible es "ninguno" (los ocultos vienen del navegador)."""
    try:
        return UUID(value) if value else None
    except ValueError:
        return None


def _people(users: Iterable[AppUser]) -> list[tuple[str, str]]:
    return NO_ASSIGNEE + [(str(user.pk), str(user)) for user in users]


def _title() -> forms.CharField:
    return forms.CharField(
        label="Qué hay que entregar",
        max_length=300,
        widget=forms.TextInput(attrs={"placeholder": "Informe mensual de avance de marzo"}),
    )


def _counterpart() -> forms.ChoiceField:
    return forms.ChoiceField(label="Contraparte")


def _direction() -> forms.ChoiceField:
    return forms.ChoiceField(
        label="Quién entrega",
        choices=DeliverableDirection.choices,
        initial=str(DeliverableDirection.OUT),
        widget=forms.RadioSelect,
    )


def _advanced_fields() -> dict[str, forms.Field]:
    return {
        "description": forms.CharField(
            label="Descripción",
            required=False,
            max_length=5000,
            widget=forms.Textarea(attrs={"rows": 3}),
        ),
        "contract_reference": forms.CharField(
            label="Referencia del contrato (p. ej. «Cláusula 7.3»)", max_length=200, required=False
        ),
        "expected_type": forms.ChoiceField(
            label="Se suele entregar como",
            required=False,
            help_text="Solo orienta: la entrega puede llegar en otro tipo de comunicación.",
        ),
        "task": forms.ChoiceField(
            label="Tarea del cronograma",
            required=False,
            help_text="Solo para ver la fecha de fin de la tarea; no mueve la fecha de entrega.",
        ),
    }


def _fill_choices(
    form: forms.Form,
    entities: Iterable[CorrespondenceEntity],
    types: Iterable[CommunicationType],
    tasks: Iterable[Task],
) -> None:
    fields: Any = form.fields
    fields["counterpart"].choices = EMPTY + [(str(e.pk), e.name) for e in entities]
    fields["expected_type"].choices = EMPTY + [(str(t.pk), t.name) for t in types]
    fields["task"].choices = EMPTY + [(str(t.pk), str(t)) for t in tasks]


def _opens(form: forms.Form, names: Iterable[str]) -> bool:
    """"Más opciones" se abre si algo de adentro tiene un error o un valor (nada escondido)."""
    for name in names:
        if name not in form.fields:
            continue
        field = form[name]
        value = field.value()
        if field.errors or (value not in (None, "", False) and str(value) != str(field.initial)):
            return True
    return False


class DeliverableForm(forms.Form):
    """Nuevo entregable (⚑D5): tres campos obligatorios; lo demás, con valor por defecto o en
    "Más opciones"."""

    nonce = forms.CharField(required=False, widget=forms.HiddenInput)
    title = _title()
    counterpart = _counterpart()
    due_on = forms.DateField(label="Fecha de entrega", widget=_date())
    direction = _direction()
    assignee = forms.ChoiceField(label="Responsable", required=False)

    def __init__(
        self,
        *args: Any,
        entities: Iterable[CorrespondenceEntity],
        types: Iterable[CommunicationType],
        tasks: Iterable[Task],
        assignees: Iterable[AppUser],
        assignee_locked: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields.update(_advanced_fields())
        _fill_choices(self, entities, types, tasks)
        fields: Any = self.fields
        fields["assignee"].choices = _people(assignees)
        fields["assignee"].disabled = assignee_locked

    def opens_more(self) -> bool:
        return _opens(self, ADVANCED)

    def to_data(self) -> DeliverableData:
        values = self.cleaned_data
        return DeliverableData(
            title=values["title"],
            direction=values["direction"],
            counterpart_entity_id=_uuid(values.get("counterpart")),
            due_on=values.get("due_on"),
            assignee_id=_uuid(values.get("assignee")),
            description=values.get("description") or "",
            contract_reference=values.get("contract_reference") or "",
            expected_type_id=_uuid(values.get("expected_type")),
            task_id=_uuid(values.get("task")),
        )


class DeliverableEditForm(forms.Form):
    """Editar (spec 2 y ⚑D28). La fecha se reprograma y el responsable se asigna aparte; los
    ocultos `shown_*` son lo que mostró al abrirse (⚑D26)."""

    title = _title()
    counterpart = _counterpart()

    def __init__(
        self,
        *args: Any,
        entities: Iterable[CorrespondenceEntity],
        types: Iterable[CommunicationType],
        tasks: Iterable[Task],
        **kwargs: Any,
    ) -> None:
        kwargs.pop("assignees", None)
        kwargs.pop("assignee_locked", None)
        super().__init__(*args, **kwargs)
        self.fields.update(_advanced_fields())
        for name in SHOWN:
            self.fields[f"shown_{name}"] = forms.CharField(
                required=False, strip=False, widget=forms.HiddenInput
            )
        _fill_choices(self, entities, types, tasks)

    @staticmethod
    def initial_for(deliverable: Deliverable) -> dict[str, Any]:
        values = {
            "title": deliverable.title,
            "counterpart": str(deliverable.counterpart_entity_id),
            "description": deliverable.description,
            "contract_reference": deliverable.contract_reference,
            "expected_type": str(deliverable.expected_type_id or ""),
            "task": str(deliverable.task_id or ""),
        }
        return {**values, **{f"shown_{name}": value for name, value in values.items()}}

    def opens_more(self) -> bool:
        return _opens(self, ADVANCED)

    def to_edit(self) -> DeliverableEdit:
        values = self.cleaned_data
        return DeliverableEdit(
            title=values["title"],
            counterpart_entity_id=_uuid(values.get("counterpart")),
            description=values.get("description") or "",
            contract_reference=values.get("contract_reference") or "",
            expected_type_id=_uuid(values.get("expected_type")),
            task_id=_uuid(values.get("task")),
        )

    def shown(self) -> DeliverableEdit:
        values = self.cleaned_data
        return DeliverableEdit(
            title=values.get("shown_title") or "",
            counterpart_entity_id=_uuid(values.get("shown_counterpart")),
            description=values.get("shown_description") or "",
            contract_reference=values.get("shown_contract_reference") or "",
            expected_type_id=_uuid(values.get("shown_expected_type")),
            task_id=_uuid(values.get("shown_task")),
        )


class RescheduleForm(forms.Form):
    """Reprogramar (⚑D11): la nueva fecha, el motivo y la fecha que se vio."""

    new_due_on = forms.DateField(label="Nueva fecha de entrega", widget=_date())
    reason = forms.CharField(
        label="Motivo (al menos 10 letras)", max_length=500, widget=forms.Textarea(attrs={"rows": 2})
    )
    shown_due = forms.DateField(widget=forms.HiddenInput)


class SubmitForm(forms.Form):
    """Ligar la entrega por radicado (⚑D7). El `<datalist>` de la plantilla sugiere radicados."""

    filing_number = forms.CharField(
        label="Radicado de la entrega",
        max_length=40,
        widget=forms.TextInput(attrs={"list": "radicados", "autocomplete": "off"}),
    )


class FulfilForm(forms.Form):
    """"Es la entrega de" en el detalle de una comunicación (⚑D7)."""

    entregable = forms.ChoiceField(label="Es la entrega de")

    def __init__(self, *args: Any, options: Iterable[Deliverable], **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        fields: Any = self.fields
        fields["entregable"].choices = EMPTY + [
            (str(d.pk), f"{d.code} · {d.title[:60]} · vence el {d.due_on:%d/%m/%Y}") for d in options
        ]


class SeriesForm(forms.Form):
    """Nueva serie (⚑D13): qué, contraparte, "Cada 1 mes", primera entrega y hasta. Lo demás va
    en "Más opciones". `previewed` es la huella de la vista previa; `shown_version`, la versión
    de la serie que se editaba (⚑D26)."""

    nonce = forms.CharField(required=False, widget=forms.HiddenInput)
    previewed = forms.CharField(required=False, widget=forms.HiddenInput)
    shown_version = forms.CharField(required=False, widget=forms.HiddenInput)
    title = _title()
    counterpart = _counterpart()
    direction = _direction()
    interval = forms.IntegerField(
        label="Cada", min_value=1, max_value=365, initial=1,
        widget=forms.NumberInput(attrs={"class": "co-number"}),
    )  # fmt: skip
    frequency = forms.ChoiceField(
        label="Cada cuánto", choices=list(FREQUENCY_LABELS.items()), initial=MONTHLY
    )
    start_on = forms.DateField(label="Primera entrega", widget=_date())
    end_on = forms.DateField(label="Hasta", required=False, widget=_date())
    assignee = forms.ChoiceField(label="Responsable", required=False)
    count = forms.IntegerField(
        label="O un número de entregas (en vez de «Hasta»)",
        required=False,
        min_value=1,
        max_value=MAX_OCCURRENCES,
    )
    last_day = forms.BooleanField(label="El último día de cada mes", required=False)
    adjust = forms.ChoiceField(
        label="Si cae en un día no hábil", choices=list(ADJUST_LABELS.items()), initial=NEXT
    )

    def __init__(
        self,
        *args: Any,
        entities: Iterable[CorrespondenceEntity],
        types: Iterable[CommunicationType],
        tasks: Iterable[Task],
        assignees: Iterable[AppUser],
        assignee_locked: bool = False,
        editing: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.fields.update(_advanced_fields())
        _fill_choices(self, entities, types, tasks)
        fields: Any = self.fields
        fields["assignee"].choices = _people(assignees)
        fields["assignee"].disabled = assignee_locked
        if editing:
            del self.fields["nonce"], self.fields["previewed"]
        else:
            del self.fields["shown_version"]

    def opens_more(self) -> bool:
        return _opens(self, SERIES_ADVANCED)

    def to_data(self) -> SeriesData:
        values = self.cleaned_data
        start: date | None = values.get("start_on")
        return SeriesData(
            title=values["title"],
            direction=values["direction"],
            counterpart_entity_id=_uuid(values.get("counterpart")),
            frequency=values["frequency"],
            interval=values["interval"],
            start_on=start,
            end_on=values.get("end_on"),
            count=values.get("count"),
            last_day=bool(values.get("last_day")),
            adjust=values.get("adjust") or NEXT,
            assignee_id=_uuid(values.get("assignee")),
            description=values.get("description") or "",
            contract_reference=values.get("contract_reference") or "",
            expected_type_id=_uuid(values.get("expected_type")),
            task_id=_uuid(values.get("task")),
        )
```

- [ ] **Step 4: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_forms.py`
Expected: PASS.

- [ ] **Step 5: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_forms.py server/suno/correspondence/tests/test_deliverable_forms.py
git commit -m "feat(correspondencia): formularios cortos de entregables y series

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 11: Pestaña "Entregables": lista, Excel y calendario

Spec §3.1 y §3.2; recorrido R4; ⚑D25 y ⚑D30. Sin JavaScript. A 390 px la lista usa las fichas de `co-followup` (C4a) y el calendario pasa a una lista por día.

**Files:**
- Create: `server/suno/correspondence/deliverable_views.py`
- Create: `server/suno/core/templates/suno/correspondence/{_deliverable_tabs,deliverables,deliverable_calendar,_calendar_entry}.html`
- Modify: `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/_nav.html`, `server/suno/core/static/suno/css/projects.css`, `server/suno/core/templates/suno/projects/base.html` y `server/suno/core/templates/suno/correspondence/ms_admin_done.html` (los `?v=`)
- Test: `server/suno/correspondence/tests/test_deliverable_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_views.py`:

```python
"""Correspondencia C4b, spec 3 y 4.7 y 4.10: las páginas de entregables de la obra, sus
permisos y su IDOR."""

from __future__ import annotations

import io
import unittest
import zipfile
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.core.models import AuditEvent
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import deliver, item, letter
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class PagesCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/entregables/"
        self.client.force_login(self.w.admin)

    def get(self, path: str = "", **query: Any) -> Any:
        return self.client.get(self.root + path, query)


@skip_without_db
class ListPageTests(PagesCase):
    def test_what_is_due_by_default(self) -> None:
        w = self.w
        item(w, date(2026, 3, 19), title="Informe de febrero")
        item(w, date(2026, 4, 6), title="Plan de calidad", direction="IN")
        done = item(w, date(2026, 3, 18), title="Entregado")
        deliver(w, done, letter(w, date(2026, 3, 18)))
        page = self.get()
        self.assertEqual([row[0].title for row in page.context["rows"]],
                         ["Informe de febrero", "Plan de calidad"])  # fmt: skip
        for text in ("Vencido hace 1 día hábil", "Nos lo entregan", "Lo entregamos nosotros",
                     "Interventoría XYZ", "Nuevo entregable", "Nueva serie", "Calendario",
                     'aria-current="page">Entregables</a>'):  # fmt: skip
            self.assertContains(page, text)
        self.assertNotContains(page, "Entregado</td>")
        self.assertContains(self.get(estado="todos"), "Entregado a tiempo")

    def test_empty_and_the_viewer(self) -> None:
        self.assertContains(self.get(), "No hay entregables abiertos.")
        self.client.force_login(self.w.viewer)
        page = self.get()
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Nuevo entregable")
        self.assertContains(page, "entregables.xlsx")

    def test_more_filters_open_when_used(self) -> None:
        self.assertNotContains(self.get(), "<details class=\"co-more\" open>")
        self.assertContains(self.get(origen="request"), "<details class=\"co-more\" open>")

    def test_another_organization_or_no_section_is_404(self) -> None:
        other = corr_world("Ajena")
        self.client.force_login(other.admin)
        self.assertEqual(self.get().status_code, 404)


@skip_without_db
class ExportTests(PagesCase):
    def test_the_manager_and_the_viewer_export(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6), title="=HYPERLINK(1)", baseline_due_on=date(2026, 4, 1))
        response = self.get("entregables.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertIn("entregables-OB-1-2026-03-20.xlsx", response["Content-Disposition"])
        sheet = zipfile.ZipFile(io.BytesIO(response.content)).read("xl/worksheets/sheet1.xml")
        text = sheet.decode()
        for value in (found.code, "corrimiento_dias", "Lo entregamos nosotros", "Contractual"):
            self.assertIn(value, text)
        self.assertNotIn("<t>=HYPERLINK", text)
        event = AuditEvent.objects.get(action="deliverable.exported")
        self.assertEqual((event.target, event.metadata["rows"]), (f"project:{w.project.pk}", 1))
        self.client.force_login(w.contributor)
        self.assertEqual(self.get("entregables.xlsx").status_code, 403)


@skip_without_db
class CalendarPageTests(PagesCase):
    def test_the_month(self) -> None:
        w = self.w
        found = item(w, date(2026, 3, 19), title="Informe de febrero")
        for n in range(5):
            comm(w, date(2026, 3, 26), subject=f"respuesta {n}")
        page = self.get("calendario/")
        for text in ("Marzo de 2026", "?mes=2026-02", "?mes=2026-04", "Informe de febrero",
                     "Vencido hace 1 día hábil", "+1 más", f"obra={w.project.pk}",
                     "desde=2026-03-26", "Respuesta"):  # fmt: skip
            self.assertContains(page, text)
        self.assertContains(page, f"/entregables/{found.pk}/")
        self.assertContains(self.get("calendario/", mes="2026-04"), "Abril de 2026")
        self.assertContains(self.get("calendario/", mes="9999-99"), "Marzo de 2026")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_views.py`
Expected: FAIL con 404 (las URL no existen).

- [ ] **Step 3: Las vistas**

`server/suno/correspondence/deliverable_views.py`:

```python
"""Pestaña "Entregables" de la obra (correspondencia C4b, spec 3).

Acceso: `get_correspondence_project` (404 sin la sección o sin alcance, RD-11); cada acción pide
su política (403) y cada objeto de la URL se busca en la obra (404, IDOR). Formularios sin
JavaScript (ADR-0020). Caminos cortos (condición del usuario): la lista abre en "Abiertos" por
fecha, "Nuevo entregable" pide tres campos y lo demás va en "Más opciones".
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import (
    CorrespondenceEntity,
    Deliverable,
    DeliverableDirection,
    DeliverableOrigin,
    Project,
)
from suno.core.policies import (
    can_create_deliverable,
    can_export_correspondence,
    can_manage_deliverables,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _render

from .access import get_correspondence_project
from .assignees import assignable_users
from .deliverable_calendar import month_calendar, month_of
from .deliverable_queries import (
    LIST_STATES,
    DeliverableFilters,
    deliverable_rows,
    series_of_project,
)
from .deliverable_rules import STATE_LABELS
from .export import MAX_EXPORT_ROWS, deliverables_workbook
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, followup_signal
from .queries import PAGE_SIZE
from .views import XLSX_TYPE, _context


def _page(
    request: HttpRequest, ctx: RequestContext, project: Project, template: str, **extra: Any
) -> HttpResponse:
    """Lo común de las páginas de entregables: la pestaña de Correspondencia de la obra."""
    return _render(
        request,
        ctx,
        template,
        {
            **_context(ctx, project),
            "sub": "deliverables",
            "can_create_deliverable": can_create_deliverable(ctx, project),
            "can_manage_deliverables": can_manage_deliverables(ctx, project),
            **extra,
        },
    )


def _line(row: Deliverable, today: date, settings: FollowupSettings) -> tuple[Any, ...]:
    """Fila de la lista: entregable, estado, semáforo, responsable efectivo y corrimiento."""
    state = str(getattr(row, "state", ""))
    return (
        row,
        STATE_LABELS[state],
        followup_signal(state, row.due_on, today, settings, masculine=True),
        row.assignee if getattr(row, "fu_assignee", None) else None,
        (row.due_on - row.baseline_due_on).days,
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = DeliverableFilters.from_query(request.GET)
    page = Paginator(deliverable_rows(ctx, project, filters, today), PAGE_SIZE).get_page(
        request.GET.get("pagina")
    )
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverables.html",
        view="list",
        filters=filters,
        page=page,
        rows=[_line(row, today, settings) for row in page.object_list],
        states=LIST_STATES,
        directions=DeliverableDirection.choices,
        origins=DeliverableOrigin.choices,
        people=[(str(user.pk), str(user)) for user in assignable_users(ctx, project)],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        series=series_of_project(ctx, project),
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """El Excel de la lista (spec 3.1, ⚑D30): Gestor y Consulta. Queda en la auditoría."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_export_correspondence(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    filters = DeliverableFilters.from_query(request.GET)
    rows = deliverable_rows(ctx, project, filters, today)
    count = rows.count()
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} entregables: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence:deliverables", args=[project.pk])
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    content = deliverables_workbook(list(rows))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.DELIVERABLE_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"rows": count, "filters": filters.query},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"entregables-{project.code or project.name}-{today:%Y-%m-%d}",
        ".xlsx",
        fallback="entregables",
    )
    return response


@login_required(login_url="platform_login")
@require_GET
def deliverable_calendar(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """El mes de la obra (spec 3.2, ⚑D25): `?mes=AAAA-MM`; sin valor o ilegible, el de hoy."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    today = timezone.localdate()
    first = month_of(request.GET.get("mes"), today)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_calendar.html",
        view="calendar",
        month=month_calendar(ctx, project, first, today, load_settings(ctx)),
    )
```

- [ ] **Step 4: Las URL**

En `server/suno/correspondence/urls.py`:
- el import pasa a `from . import deliverable_views, mail_views, views`;
- junto a `C = ...`, agregar las constantes `D` y `S` (`S` lo usa la Task 13);
- al final de `urlpatterns`, las tres rutas de abajo (las demás las agregan las Tasks 12 a 14).

```python
D = "entregables/<uuid:deliverable_id>/"
S = "entregables/series/<uuid:series_id>/"
```

```python
    # C4b: entregables.
    path("entregables/", deliverable_views.deliverable_list, name="deliverables"),
    path(
        "entregables/entregables.xlsx",
        deliverable_views.deliverable_export,
        name="deliverables_export",
    ),
    path(
        "entregables/calendario/",
        deliverable_views.deliverable_calendar,
        name="deliverables_calendar",
    ),
```

(Si `ruff` marca `D` o `S` como sin usar, no pasa nada: son de módulo. Las Tasks 12 y 13 los usan.)

- [ ] **Step 5: Las plantillas**

`server/suno/core/templates/suno/correspondence/_nav.html`, después del enlace "Tablero y registro":

```html
  <a href="{% url 'correspondence:deliverables' project.pk %}" {% if sub == "deliverables" %}aria-current="page"{% endif %}>Entregables</a>
```

`server/suno/core/templates/suno/correspondence/_deliverable_tabs.html`:

```html
<nav class="co-subnav co-tabs" aria-label="Entregables de la obra">
  <a href="{% url 'correspondence:deliverables' project.pk %}" {% if view == "list" %}aria-current="page"{% endif %}>Lista</a>
  <a href="{% url 'correspondence:deliverables_calendar' project.pk %}" {% if view == "calendar" %}aria-current="page"{% endif %}>Calendario</a>
  {% if can_create_deliverable %}<span class="co-tab-actions"><a class="button" href="{% url 'correspondence:deliverable_new' project.pk %}">Nuevo entregable</a> <a class="button secondary" href="{% url 'correspondence:series_new' project.pk %}">Nueva serie</a></span>{% endif %}
</nav>
```

(Los enlaces `deliverable_new` y `series_new` existen desde las Tasks 12 y 13. Hasta entonces, `{% url %}` fallaría para quien puede crear. Por eso en esta tarea se agregan ya las dos rutas, apuntando a vistas que la Task 12 y la 13 escriben. Ver el Step 6.)

`server/suno/core/templates/suno/correspondence/deliverables.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Entregables · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="de-list">
  <div class="cl-head">
    <h2 id="de-list">Entregables</h2>
    {% if can_export_correspondence %}<a class="button secondary" href="{% url 'correspondence:deliverables_export' project.pk %}{% if filters.query %}?{{ filters.query }}{% endif %}">Exportar (Excel)</a>{% endif %}
  </div>
  {% include "suno/correspondence/_deliverable_tabs.html" %}
  <form method="get" class="pj-filters" aria-label="Filtros de los entregables">
    <label>Estado <select name="estado">{% for value, label in states.items %}<option value="{{ value }}" {% if value == filters.state %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Responsable <select name="responsable"><option value="">Todos</option><option value="yo" {% if filters.assignee == "yo" %}selected{% endif %}>Yo</option><option value="sin" {% if filters.assignee == "sin" %}selected{% endif %}>Sin responsable</option>{% for value, label in people %}<option value="{{ value }}" {% if value == filters.assignee %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
    <label>Vence desde <input type="date" name="desde" value="{{ filters.due_from|date:'Y-m-d' }}"></label>
    <label>Vence hasta <input type="date" name="hasta" value="{{ filters.due_to|date:'Y-m-d' }}"></label>
    <label>Buscar <input name="texto" value="{{ filters.text }}" maxlength="100" placeholder="Código, qué o referencia"></label>
    <details class="co-more"{% if filters.advanced %} open{% endif %}>
      <summary>Más filtros</summary>
      <label>Quién entrega <select name="sentido"><option value="">Todos</option>{% for value, label in directions %}<option value="{{ value }}" {% if value == filters.direction %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
      <label>Contraparte <select name="entidad"><option value="">Todas</option>{% for e in entities %}<option value="{{ e.pk }}" {% if e.pk == filters.entity_id %}selected{% endif %}>{{ e.name }}</option>{% endfor %}</select></label>
      <label>De dónde salió <select name="origen"><option value="">Todos</option>{% for value, label in origins %}<option value="{{ value }}" {% if value == filters.origin %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
      <label>Serie <select name="serie"><option value="">Todas</option>{% for s in series %}<option value="{{ s.pk }}" {% if s.pk == filters.series_id %}selected{% endif %}>{{ s.title }}</option>{% endfor %}</select></label>
    </details>
    <button class="button" type="submit">Filtrar</button>
  </form>
  {% if rows %}
  <div class="pj-scroll">
    <table class="pj-table co-table co-followup">
      <caption class="sr-only">Entregables de la obra</caption>
      <thead><tr><th scope="col">Código</th><th scope="col">Qué hay que entregar</th><th scope="col">Quién entrega</th><th scope="col">Contraparte</th><th scope="col">Fecha de entrega</th><th scope="col">Estado</th><th scope="col">Responsable</th></tr></thead>
      <tbody>
      {% for row, state_label, signal, assignee, shift in rows %}
        <tr>
          <td><a href="{% url 'correspondence:deliverable' project.pk row.pk %}">{{ row.code }}</a></td>
          <td class="pj-name" data-label="Qué">{{ row.title|truncatechars:120 }}{% if row.series_id %} <small class="cl-note">Serie</small>{% endif %}</td>
          <td class="co-side" data-label="Quién entrega">{{ row.get_direction_display }}</td>
          <td class="pj-wrap" data-label="Contraparte">{{ row.counterpart_entity.name }}</td>
          <td data-label="Fecha de entrega">{{ row.due_on|date:"d/m/Y" }}{% if shift %} <small class="cl-note">{% if shift > 0 %}+{% endif %}{{ shift }} día{{ shift|pluralize }} desde la fecha inicial</small>{% endif %}</td>
          <td data-label="Estado"><span class="co-state {% if signal %}co-signal-{{ signal.code }}{% else %}co-{{ row.state }}{% endif %}">{% if signal and signal.code != "ok" %}{{ signal.text }}{% else %}{{ state_label }}{% endif %}</span></td>
          <td class="pj-wrap" data-label="Responsable">{{ assignee|default:"Sin responsable" }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  <nav class="cst-pages" aria-label="Páginas">
    {% if page.has_previous %}<a href="{% url 'correspondence:deliverables' project.pk %}?{{ filters.query }}&amp;pagina={{ page.previous_page_number }}">Anterior</a>{% endif %}
    <span>Página {{ page.number }} de {{ page.paginator.num_pages }} · {{ page.paginator.count }} entregable{{ page.paginator.count|pluralize }}</span>
    {% if page.has_next %}<a href="{% url 'correspondence:deliverables' project.pk %}?{{ filters.query }}&amp;pagina={{ page.next_page_number }}">Siguiente</a>{% endif %}
  </nav>
  {% elif filters.query %}<p class="pj-empty">No hay entregables con estos filtros.</p>
  {% else %}<p class="pj-empty">No hay entregables abiertos.{% if can_create_deliverable %} <a href="{% url 'correspondence:deliverable_new' project.pk %}">Crea el primero</a>.{% endif %}</p>{% endif %}
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/_calendar_entry.html`:

```html
{% if entry.is_deliverable %}<a class="co-cal-entry{% if entry.signal %} co-signal-{{ entry.signal.code }}{% endif %}" href="{% url 'correspondence:deliverable' project.pk entry.pk %}"><span class="co-cal-kind">Entregable</span> {{ entry.number }} · {{ entry.label|truncatechars:40 }}{% if entry.signal and entry.signal.code != "ok" %} <small>{{ entry.signal.text }}</small>{% endif %}</a>
{% else %}<a class="co-cal-entry{% if entry.signal %} co-signal-{{ entry.signal.code }}{% endif %}" href="{% url 'correspondence:detail' project.pk entry.pk %}"><span class="co-cal-kind">Respuesta</span> {{ entry.number }} · {{ entry.label|truncatechars:40 }}{% if entry.signal and entry.signal.code != "ok" %} <small>{{ entry.signal.text }}</small>{% endif %}</a>{% endif %}
```

`server/suno/core/templates/suno/correspondence/deliverable_calendar.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Calendario de entregables · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="de-cal">
  <div class="cl-head">
    <h2 id="de-cal">{{ month.title|capfirst }}</h2>
    <p class="co-actions"><a class="text-link" href="{% url 'correspondence:deliverables_calendar' project.pk %}?mes={{ month.previous }}">‹ Mes anterior</a> <a class="text-link" href="{% url 'correspondence:deliverables_calendar' project.pk %}?mes={{ month.next }}">Mes siguiente ›</a></p>
  </div>
  {% include "suno/correspondence/_deliverable_tabs.html" %}
  <p class="cl-note">Lo que todavía hay que entregar y las respuestas que vencen. Lo entregado está en la <a href="{% url 'correspondence:deliverables' project.pk %}?estado=todos">lista</a>.</p>
  <div class="pj-scroll co-cal-wide">
    <table class="co-calendar">
      <caption class="sr-only">Entregables y respuestas de {{ month.title }}</caption>
      <thead><tr><th scope="col"><abbr title="Lunes">Lun</abbr></th><th scope="col"><abbr title="Martes">Mar</abbr></th><th scope="col"><abbr title="Miércoles">Mié</abbr></th><th scope="col"><abbr title="Jueves">Jue</abbr></th><th scope="col"><abbr title="Viernes">Vie</abbr></th><th scope="col"><abbr title="Sábado">Sáb</abbr></th><th scope="col"><abbr title="Domingo">Dom</abbr></th></tr></thead>
      <tbody>
      {% for week in month.weeks %}<tr>
        {% for day in week %}<td class="{% if not day.in_month %}co-cal-out{% endif %}{% if day.is_today %} co-cal-today{% endif %}">
          <span class="co-cal-day">{{ day.day.day }}{% if day.is_today %} <span class="sr-only">(hoy)</span>{% endif %}</span>
          {% for entry in day.entries %}{% include "suno/correspondence/_calendar_entry.html" %}{% endfor %}
          {% if day.more %}<a class="co-cal-more" href="{% url 'correspondence_org:followup_list' %}?obra={{ project.pk }}&amp;desde={{ day.day|date:'Y-m-d' }}&amp;hasta={{ day.day|date:'Y-m-d' }}">+{{ day.more }} más</a>{% endif %}
        </td>{% endfor %}
      </tr>{% endfor %}
      </tbody>
    </table>
  </div>
  <ol class="co-cal-list" aria-label="Días con algo que vence">
    {% for day in month.busy_days %}<li>
      <h3>{{ day.day|date:"l j \d\e F" }}{% if day.is_today %} (hoy){% endif %}</h3>
      {% for entry in day.entries %}{% include "suno/correspondence/_calendar_entry.html" %}{% endfor %}
      {% if day.more %}<a class="co-cal-more" href="{% url 'correspondence_org:followup_list' %}?obra={{ project.pk }}&amp;desde={{ day.day|date:'Y-m-d' }}&amp;hasta={{ day.day|date:'Y-m-d' }}">+{{ day.more }} más</a>{% endif %}
    </li>{% empty %}<li class="pj-empty">Nada vence este mes.</li>{% endfor %}
  </ol>
</section>
{% endblock %}
```

- [ ] **Step 6: Rutas provisionales para los dos botones**

Para que `_deliverable_tabs.html` pinte sin error antes de las Tasks 12 y 13:
- en `deliverable_views.py`, agregar dos vistas provisionales que la Task 12 (`deliverable_new`) y la Task 13 (`series_new`) reemplazan por las de verdad;
- y sus rutas en `urls.py`.

```python
@login_required(login_url="platform_login")
@require_GET
def deliverable_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Provisional: la Task 12 la reemplaza."""
    return redirect("correspondence:deliverables", project_id)


@login_required(login_url="platform_login")
@require_GET
def series_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Provisional: la Task 13 la reemplaza."""
    return redirect("correspondence:deliverables", project_id)
```

```python
    path("entregables/nuevo/", deliverable_views.deliverable_new, name="deliverable_new"),
    path("entregables/series/nueva/", deliverable_views.series_new, name="series_new"),
```

También hace falta la ruta del detalle, porque la lista y el calendario enlazan a `correspondence:deliverable`. Se agrega aquí con una vista provisional que la Task 12 reemplaza:

```python
@login_required(login_url="platform_login")
@require_GET
def deliverable_detail(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    """Provisional: la Task 12 la reemplaza."""
    return redirect("correspondence:deliverables", project_id)
```

```python
    path(D, deliverable_views.deliverable_detail, name="deliverable"),
```

- [ ] **Step 7: CSS**

Al final de `server/suno/core/static/suno/css/projects.css`:

```css
/* Entregables (correspondencia C4b): pestañas, "Más opciones" plegado, estados y calendario.
   A 390 px el calendario pasa a una lista por día y la lista usa las fichas de co-followup. */
.co-tabs { align-items: center; margin: 0 0 12px; }
.co-tab-actions { display: inline-flex; flex-wrap: wrap; gap: 8px; margin-left: auto; }
.co-more { grid-column: 1 / -1; }
.co-more summary { cursor: pointer; font-size: 13px; }
.co-more[open] summary { margin-bottom: 8px; }
.pj-filters .co-more > label { display: inline-grid; gap: 4px; margin: 0 12px 8px 0; }
.co-form .co-more { padding: 8px 12px; border: 1px solid var(--suno-line); border-radius: var(--suno-radius-sm); }
.co-form .co-more > .co-grid { margin-top: 8px; }
.co-number { max-width: 6em; }
.co-every { display: flex; flex-wrap: wrap; gap: 8px; align-items: end; }
.co-delivered_on_time { border-color: var(--suno-green); color: var(--suno-green); }
.co-delivered_late { border-color: var(--suno-amber); }
.co-waived { color: var(--suno-muted); }
.co-warning { margin: 8px 0; padding: 8px 12px; border-left: 3px solid var(--suno-amber); background: var(--suno-paper); }
.co-calendar { width: 100%; min-width: 760px; border-collapse: collapse; table-layout: fixed; }
.co-calendar th { padding: 6px; font-size: 12px; font-weight: 600; color: var(--suno-muted); text-align: left; }
.co-calendar td { height: 96px; padding: 4px 6px; vertical-align: top; border: 1px solid var(--suno-line); }
.co-cal-out { background: var(--suno-paper); color: var(--suno-muted); }
.co-cal-today { outline: 2px solid var(--suno-red); outline-offset: -2px; }
.co-cal-day { display: block; font-size: 12px; font-weight: 600; }
.co-cal-entry { display: block; margin-top: 4px; padding: 2px 4px; border-left: 3px solid var(--suno-line); font-size: 12px; overflow-wrap: anywhere; }
.co-cal-entry.co-signal-overdue, .co-cal-entry.co-signal-today { border-left-color: var(--suno-red); }
.co-cal-entry.co-signal-soon { border-left-color: var(--suno-amber); }
.co-cal-kind { font-weight: 600; }
.co-cal-more { display: block; margin-top: 4px; font-size: 12px; }
.co-cal-list { display: none; margin: 0; padding: 0; list-style: none; }
.co-cal-list h3 { margin: 12px 0 4px; font-size: 14px; }
@media (max-width: 640px) {
  .co-cal-wide { display: none; }
  .co-cal-list { display: block; }
  .co-tab-actions { margin-left: 0; }
}
```

En `server/suno/core/templates/suno/projects/base.html` y en `server/suno/core/templates/suno/correspondence/ms_admin_done.html`, el `?v=` de `projects.css` pasa a `?v=20261226-corresp-c4b`. Antes, comprobar con `grep -rn "projects.css?v=" server/suno/core/templates` que no haya otras.

- [ ] **Step 8: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_views.py suno/core/tests/test_templates_csrf.py suno/correspondence/tests/test_views.py`
Expected: PASS. `test_views` de C1 sigue verde con la pestaña nueva en `_nav.html`.

- [ ] **Step 9: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_views.py server/suno/correspondence/urls.py server/suno/core/templates/suno/correspondence server/suno/core/static/suno/css/projects.css server/suno/core/templates/suno/projects/base.html server/suno/correspondence/tests/test_deliverable_views.py
git commit -m "feat(correspondencia): pestaña Entregables con lista, Excel y calendario del mes

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 12: Nuevo entregable (también desde un oficio), detalle, editar y acciones

Spec §3.3; recorridos R1, R2 y R3 (camino B). Se cubren ⚑D5 a ⚑D7, ⚑D11, ⚑D26 a ⚑D28, y la prueba 7 (IDOR por id).

**Files:**
- Modify: `server/suno/correspondence/deliverable_views.py` (se reemplazan las vistas provisionales `deliverable_new` y `deliverable_detail`), `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/_field.html`
- Create: `server/suno/core/templates/suno/correspondence/{_deliverable_fields,deliverable_form,deliverable_detail,deliverable_edit}.html`
- Test: `server/suno/correspondence/tests/test_deliverable_views.py` (se agregan clases)

- [ ] **Step 1: Escribir las pruebas que fallan**

Al final de `server/suno/correspondence/tests/test_deliverable_views.py`. Los imports nuevos van con los del archivo:
- `from suno.core.models import Deliverable, Task`;
- `from suno.correspondence.followup import set_project_settings`;
- `from django.utils import timezone`.

```python
@skip_without_db
class NewPageTests(PagesCase):
    def send(self, path: str = "nuevo/", **values: str) -> Any:
        data = {"title": "Informe de marzo", "counterpart": str(self.w.supervisor.pk),
                "due_on": "2026-04-06", "direction": "OUT", "assignee": ""}  # fmt: skip
        data.update(values)
        return self.client.post(self.root + path, data)

    def test_three_fields_and_the_defaults(self) -> None:
        w = self.w
        set_project_settings(w.ctx(), w.project, w.contributor.pk)
        item(w, date(2026, 4, 6), counterpart_entity=w.supplier)
        page = self.get("nuevo/")
        initial = page.context["form"].initial
        self.assertEqual(
            (initial["direction"], initial["assignee"], initial["counterpart"]),
            ("OUT", str(w.contributor.pk), str(w.supplier.pk)),
        )
        self.assertContains(page, "<summary>Más opciones</summary>")
        self.assertNotContains(page, '<details class="co-more" open>')
        response = self.send(nonce=initial["nonce"])
        found = Deliverable.objects.get(title="Informe de marzo")
        self.assertRedirects(response, self.root + f"{found.pk}/", fetch_redirect_response=False)
        self.assertContains(self.send(nonce=initial["nonce"]), "ya se creó")
        self.assertEqual(Deliverable.objects.filter(title="Informe de marzo").count(), 1)

    def test_from_an_oficio(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), subject="Remitir el cronograma ajustado",
                      assignee=w.admin)  # fmt: skip
        page = self.get("nuevo/", desde=str(oficio.pk))
        initial = page.context["form"].initial
        self.assertEqual(
            (initial["title"], initial["due_on"], initial["direction"], initial["assignee"]),
            ("Remitir el cronograma ajustado", date(2026, 3, 27), "OUT", str(w.admin.pk)),
        )
        self.assertContains(page, f"Pedido en <a href=\"/plataforma/proyectos/{w.project.pk}/")
        self.send(f"nuevo/?desde={oficio.pk}", title="Remitir el cronograma ajustado")
        found = Deliverable.objects.get()
        self.assertEqual((found.origin, found.source_communication_id), ("request", oficio.pk))

    def test_the_contributor_gets_a_responsible_it_can_choose(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), assignee=w.viewer)
        self.client.force_login(w.contributor)
        initial = self.get("nuevo/", desde=str(oficio.pk)).context["form"].initial
        self.assertEqual(initial["assignee"], "")  # Consulta no es elegible para él

    def test_bad_sources_and_the_viewer(self) -> None:
        w = self.w
        foreign = comm(w, TODAY, project=w.other_project)
        self.assertEqual(self.get("nuevo/", desde=str(foreign.pk)).status_code, 404)
        self.assertEqual(self.get("nuevo/", desde="no-es-un-id").status_code, 404)
        voided = comm(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
                      void_reason="Radicada dos veces.")  # fmt: skip
        response = self.get("nuevo/", desde=str(voided.pk))
        self.assertEqual(response.status_code, 302)
        self.client.force_login(w.viewer)
        self.assertEqual(self.get("nuevo/").status_code, 403)


@skip_without_db
class DetailPageTests(PagesCase):
    def task(self, **values: Any) -> Task:
        fields: dict[str, Any] = {
            "org": self.w.org, "project": self.w.project, "uid": 1, "outline_number": "1",
            "outline_level": 1, "sort_order": 1, "name": "Cimentación",
            "finish": date(2026, 4, 1), "baseline_finish": date(2026, 3, 25),
        }  # fmt: skip
        fields.update(values)
        return Task.objects.create(**fields)

    def test_what_it_shows_by_role(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6), baseline_due_on=date(2026, 4, 1), task=self.task(),
                     contract_reference="Cláusula 7.3")  # fmt: skip
        sent = letter(w, TODAY)
        url = f"{found.pk}/"
        page = self.get(url)
        for text in (found.code, "Cláusula 7.3", "Interventoría XYZ", "+5 días desde la fecha inicial",
                     "Vence después del fin de la tarea (01/04/2026)", "fin de línea base 25/03/2026",
                     "Ligar entrega</button>", f'<option value="{sent.filing_number}">',
                     "Reprogramar</button>", "Cerrar sin entrega</button>", "Anular</button>",
                     "Asignar</button>"):  # fmt: skip
            self.assertContains(page, text)
        self.client.force_login(w.contributor)
        page = self.get(url)
        self.assertContains(page, "Ligar entrega</button>")
        self.assertContains(page, "Tomarlo</button>")
        self.assertNotContains(page, "Reprogramar</button>")
        self.client.force_login(w.viewer)
        page = self.get(url)
        for text in ("Ligar entrega", "Tomarlo", "Reprogramar", "Editar</a>"):
            self.assertNotContains(page, text)

    def test_link_reschedule_take_and_close(self) -> None:
        w = self.w
        found = item(w, date(2026, 4, 6))
        sent = letter(w, TODAY)
        self.client.post(self.root + f"{found.pk}/entregar/", {"filing_number": sent.filing_number})
        page = self.get(f"{found.pk}/")
        self.assertContains(page, "Entregado a tiempo")
        self.assertContains(page, "Entrega ligada")
        other = item(w, date(2026, 4, 6))
        self.client.post(self.root + f"{other.pk}/reprogramar/", {
            "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
            "shown_due": "2026-04-06",
        })  # fmt: skip
        other.refresh_from_db()
        self.assertEqual(other.due_on, date(2026, 4, 10))
        self.assertContains(self.get(f"{other.pk}/"), "del 06/04/2026 al 10/04/2026")
        self.client.post(self.root + f"{other.pk}/cerrar/",
                         {"cierre-reason": "La interventoría ya no lo pide."})  # fmt: skip
        self.assertContains(self.get(f"{other.pk}/"), "Cerrado sin entrega")
        self.client.force_login(w.contributor)
        third = item(w, date(2026, 4, 6))
        self.client.post(self.root + f"{third.pk}/responsable/", {"accion": "tomar"})
        third.refresh_from_db()
        self.assertEqual(third.assignee, w.contributor)
        response = self.client.post(self.root + f"{third.pk}/anular/",
                                    {"anulacion-reason": "Se creó dos veces."})  # fmt: skip
        self.assertEqual(response.status_code, 403)

    def test_a_stale_reschedule_says_so(self) -> None:
        found = item(self.w, date(2026, 4, 6))
        response = self.client.post(self.root + f"{found.pk}/reprogramar/", {
            "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
            "shown_due": "2026-04-01",
        }, follow=True)  # fmt: skip
        self.assertContains(response, "La fecha cambió mientras tanto")

    def test_idor(self) -> None:
        w = self.w
        elsewhere = item(w, date(2026, 4, 6), project=w.other_project)
        self.assertEqual(self.get(f"{elsewhere.pk}/").status_code, 404)
        self.assertEqual(
            self.client.post(self.root + f"{elsewhere.pk}/entregar/",
                             {"filing_number": letter(w, TODAY).filing_number}).status_code,
            404,
        )  # fmt: skip
        other = corr_world("Ajena")
        foreign = item(other, date(2026, 4, 6))
        self.assertEqual(self.get(f"{foreign.pk}/").status_code, 404)


@skip_without_db
class EditPageTests(PagesCase):
    def test_an_old_form_keeps_what_was_typed(self) -> None:
        found = item(self.w, date(2026, 4, 6))
        url = self.root + f"{found.pk}/editar/"
        initial = self.client.get(url).context["form"].initial
        Deliverable.objects.filter(pk=found.pk).update(title="Cambio de otra persona")
        response = self.client.post(url, {**initial, "contract_reference": "Cláusula 9"})
        self.assertContains(response, "alguien cambió qué hay que entregar")
        form = response.context["form"]
        self.assertEqual(form["title"].value(), "Cambio de otra persona")
        self.assertEqual(form["contract_reference"].value(), "Cláusula 9")
        self.assertEqual(self.client.post(url, form.data.dict()).status_code, 302)
        found.refresh_from_db()
        self.assertEqual((found.title, found.contract_reference),
                         ("Cambio de otra persona", "Cláusula 9"))  # fmt: skip
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_views.py`
Expected: FAIL (las vistas provisionales redirigen y faltan las rutas de las acciones).

- [ ] **Step 3: Las vistas**

En `server/suno/correspondence/deliverable_views.py`:

1. **Imports.** Se reemplazan por estos (los de la Task 11 más los nuevos):

```python
import secrets
from collections.abc import Callable
from datetime import date
from typing import Any
from uuid import UUID

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationType,
    CorrespondenceEntity,
    Deliverable,
    DeliverableDirection,
    DeliverableOrigin,
    DeliverableSeries,
    Project,
)
from suno.core.policies import (
    can_create_deliverable,
    can_export_correspondence,
    can_manage_deliverables,
    can_reassign_correspondence,
    can_take_correspondence,
    can_update_deliverable,
)
from suno.core.scoping import scoped_qs
from suno.projects.views import _ctx, _render

from .access import get_communication, get_correspondence_project
from .assignees import (
    NOT_ASSIGNABLE,
    Assignable,
    assignable_users,
    assignee_options,
    default_assignee_id,
    effective_assignee_id,
)
from .common import CorrespondenceRejected
from .deliverable_calendar import month_calendar, month_of
from .deliverable_forms import (
    SHOWN,
    DeliverableEditForm,
    DeliverableForm,
    RescheduleForm,
    SubmitForm,
)
from .deliverable_queries import (
    LIST_STATES,
    DeliverableFilters,
    deliverable_history,
    deliverable_rows,
    filing_suggestions,
    get_deliverable,
    last_counterpart_id,
    series_of_project,
    submissions_of,
    task_choices,
    task_warnings,
)
from .deliverable_rules import OPEN_STATES, STATE_LABELS
from .deliverables import (
    EDIT_LABELS,
    assign_deliverable,
    clean_text,
    create_deliverable,
    current_state,
    link_submission,
    release_deliverable,
    request_proposal,
    reschedule,
    take_deliverable,
    unlink_submission,
    update_deliverable,
    void_deliverable,
    waive_deliverable,
)
from .export import MAX_EXPORT_ROWS, deliverables_workbook
from .followup_queries import load_settings
from .followup_rules import FollowupSettings, followup_signal
from .forms import AssigneeForm, ReasonForm
from .queries import PAGE_SIZE
from .services import EditConflict
from .states import OUTBOUND
from .views import XLSX_TYPE, _context
```

2. **Las vistas provisionales.** Se borran `deliverable_new` y `deliverable_detail`; `series_new` se deja para la Task 13.

3. **Al final del archivo:**

```python
ACTION_LABELS = {
    AuditAction.DELIVERABLE_CREATED: "Creado",
    AuditAction.DELIVERABLE_UPDATED: "Editado",
    AuditAction.DELIVERABLE_RESCHEDULED: "Reprogramado",
    AuditAction.DELIVERABLE_ASSIGNED: "Responsable",
    AuditAction.DELIVERABLE_SUBMITTED: "Entrega ligada",
    AuditAction.DELIVERABLE_UNLINKED: "Entrega desligada",
    AuditAction.DELIVERABLE_WAIVED: "Cerrado sin entrega",
    AuditAction.DELIVERABLE_VOIDED: "Anulado",
    AuditAction.DELIVERABLE_SERIES_CREATED: "Serie creada",
    AuditAction.DELIVERABLE_SERIES_UPDATED: "Serie editada",
    AuditAction.DELIVERABLE_SERIES_CANCELLED: "Serie cancelada",
}


def _event_detail(event: AuditEvent) -> str:
    data = event.metadata or {}
    parts: list[str] = []
    if data.get("filing_number"):
        parts.append(str(data["filing_number"]))
    if data.get("changed"):
        parts.append("Cambió " + ", ".join(EDIT_LABELS.get(n, n) for n in data["changed"]))
    if event.action == AuditAction.DELIVERABLE_ASSIGNED:
        parts.append(f"De {data.get('from_name') or 'nadie'} a {data.get('to_name') or 'nadie'}")
    if event.action == AuditAction.DELIVERABLE_RESCHEDULED:
        before, after = date.fromisoformat(data["before"]), date.fromisoformat(data["after"])
        parts.append(f"Del {before:%d/%m/%Y} al {after:%d/%m/%Y}")
    if data.get("reason"):
        parts.append(str(data["reason"]))
    return " · ".join(parts)


def _choices(
    ctx: RequestContext,
    project: Project,
    *,
    keep: Deliverable | DeliverableSeries | None = None,
    creating: bool = True,
) -> dict[str, Any]:
    """Listas de los formularios: lo activo, más lo que ya usa `keep`, y quién puede ser
    responsable (reglas de C4a)."""
    users, editable = assignee_options(
        ctx, project, current_id=keep.assignee_id if keep else None, creating=creating
    )
    entity_ids = {keep.counterpart_entity_id} if keep is not None else set()
    type_ids = {keep.expected_type_id} if keep is not None and keep.expected_type_id else set()
    return {
        "entities": scoped_qs(ctx, CorrespondenceEntity)
        .filter(Q(is_active=True) | Q(pk__in=entity_ids))
        .order_by("name"),
        "types": scoped_qs(ctx, CommunicationType)
        .filter(Q(is_active=True) | Q(pk__in=type_ids))
        .order_by("name"),
        "tasks": task_choices(ctx, project, keep.task_id if keep is not None else None),
        "assignees": users,
        "assignee_locked": not editable,
    }


def _allowed(choices: dict[str, Any], wanted: str) -> str:
    """El responsable propuesto, si quien crea puede elegirlo (⚑D6); si no, vacío."""
    return wanted if wanted and any(str(u.pk) == wanted for u in choices["assignees"]) else ""


def _new_initial(
    ctx: RequestContext, project: Project, choices: dict[str, Any], source: Communication | None
) -> dict[str, Any]:
    """Los valores por defecto (⚑D5) y, desde un oficio, lo que trae (⚑D6)."""
    default = str(default_assignee_id(ctx, project) or "")
    initial: dict[str, Any] = {
        "nonce": secrets.token_urlsafe(24),
        "direction": OUTBOUND,
        "assignee": default,
        "counterpart": str(last_counterpart_id(ctx, project) or ""),
    }
    if source is not None:
        initial.update(request_proposal(ctx, project, source))
    initial["assignee"] = _allowed(choices, initial["assignee"]) or _allowed(choices, default)
    return initial


def _source(ctx: RequestContext, project: Project, raw: str | None) -> Communication | None:
    """La comunicación de `?desde=`: de la obra (si no, 404)."""
    if not raw:
        return None
    try:
        wanted = UUID(raw)
    except ValueError as exc:
        raise Http404 from exc
    return get_communication(ctx, project, wanted)


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def deliverable_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Nuevo entregable (recorrido R1) o desde una comunicación con `?desde=` (R2)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    source = _source(ctx, project, request.GET.get("desde"))
    if source is not None and source.voided_at is not None:
        messages.error(request, "La comunicación está anulada: no pide nada.")
        return redirect("correspondence:detail", project.pk, source.pk)
    choices = _choices(ctx, project)
    errors: list[str] = []
    if request.method == "POST":
        form = DeliverableForm(request.POST, **choices)
        if form.is_valid():
            try:
                found = create_deliverable(
                    ctx,
                    project,
                    form.to_data(),
                    nonce=form.cleaned_data["nonce"],
                    source_communication_id=source.pk if source is not None else None,
                )
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, f"Entregable {found.code} creado.")
                return redirect("correspondence:deliverable", project.pk, found.pk)
    else:
        form = DeliverableForm(initial=_new_initial(ctx, project, choices, source), **choices)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_form.html",
        form=form,
        errors=errors,
        source=source,
    )


@login_required(login_url="platform_login")
@require_GET
def deliverable_detail(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    deliverable = get_deliverable(ctx, project, deliverable_id)
    today = timezone.localdate()
    state = current_state(ctx, deliverable, today)
    is_open = state in OPEN_STATES
    voided = deliverable.voided_at is not None
    closed = deliverable.waived_at is not None
    effective = effective_assignee_id(ctx, deliverable)
    can_reassign = can_reassign_correspondence(ctx, project) and not voided
    can_take = (
        not voided
        and not can_reassign
        and can_take_correspondence(ctx, Assignable(project.org_id, project.pk, effective))
    )
    can_link = can_create_deliverable(ctx, project) and not voided and not closed
    can_manage = can_manage_deliverables(ctx, project)
    history = deliverable_history(ctx, deliverable)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_detail.html",
        deliverable=deliverable,
        state=state,
        state_label=STATE_LABELS[state],
        signal=followup_signal(
            state, deliverable.due_on, today, load_settings(ctx), masculine=True
        ),
        shift=(deliverable.due_on - deliverable.baseline_due_on).days,
        task_warnings=task_warnings(deliverable),
        submissions=submissions_of(ctx, deliverable),
        suggestions=filing_suggestions(ctx, project, deliverable) if can_link else [],
        assignee=deliverable.assignee if effective is not None else None,
        can_edit=can_update_deliverable(ctx, project) and not voided,
        can_link=can_link,
        can_unlink=can_manage,
        can_reschedule=can_manage and is_open,
        can_waive=can_manage and is_open,
        can_void=can_manage and not voided and not closed,
        can_reassign=can_reassign,
        can_take=can_take and effective is None,
        can_release=can_take and effective is not None,
        assign_form=AssigneeForm(
            users=assignable_users(ctx, project), initial={"responsable": str(effective or "")}
        )
        if can_reassign
        else None,
        submit_form=SubmitForm(),
        reschedule_form=RescheduleForm(initial={"shown_due": deliverable.due_on}),
        waive_form=ReasonForm(prefix="cierre"),
        void_form=ReasonForm(prefix="anulacion"),
        unlink_form=ReasonForm(prefix="desligar"),
        reschedules=[
            (event, date.fromisoformat(event.metadata["before"]),
             date.fromisoformat(event.metadata["after"]))
            for event in history
            if event.action == AuditAction.DELIVERABLE_RESCHEDULED
        ],  # fmt: skip
        history=[
            (event, ACTION_LABELS.get(event.action, event.action), _event_detail(event))
            for event in history
        ],
    )


def _refreshed(
    ctx: RequestContext,
    project: Project,
    deliverable_id: UUID,
    sent: QueryDict,
    choices: dict[str, Any],
) -> DeliverableEditForm:
    """Tras un `EditConflict` (⚑D26): conserva lo que el usuario escribió, pone lo actual en lo
    que no tocó y la nueva referencia, para poder volver a guardar (patrón del I1 de C4a)."""
    current = DeliverableEditForm.initial_for(get_deliverable(ctx, project, deliverable_id))
    values = sent.copy()
    for name in SHOWN:
        if clean_text(sent.get(name, "")) == clean_text(sent.get(f"shown_{name}", "")):
            values[name] = current[name]
        values[f"shown_{name}"] = current[name]
    form = DeliverableEditForm(values, **choices)
    form.is_valid()
    return form


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def deliverable_edit(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    deliverable = get_deliverable(ctx, project, deliverable_id)
    if not can_update_deliverable(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, project, keep=deliverable, creating=False)
    errors: list[str] = []
    if request.method == "POST":
        sent = request.POST.copy()
        form = DeliverableEditForm(sent, **choices)
        if form.is_valid():
            try:
                update_deliverable(
                    ctx, project, deliverable.pk, form.to_edit(), shown=form.shown()
                )
            except EditConflict as exc:
                errors = exc.errors
                form = _refreshed(ctx, project, deliverable.pk, sent, choices)
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, "Entregable guardado.")
                return redirect("correspondence:deliverable", project.pk, deliverable.pk)
    else:
        form = DeliverableEditForm(initial=DeliverableEditForm.initial_for(deliverable), **choices)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/deliverable_edit.html",
        deliverable=deliverable,
        form=form,
        errors=errors,
    )


def _act(
    request: HttpRequest,
    project: Project,
    deliverable_id: UUID,
    action: Callable[[], object],
    success: str,
    *,
    to_pending: bool = False,
) -> HttpResponse:
    """Una acción del detalle: su mensaje y de vuelta. Un 403 o un 404 del servicio no se
    atrapan."""
    try:
        action()
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, success)
    if to_pending:
        return redirect("correspondence_org:followup")
    return redirect("correspondence:deliverable", project.pk, deliverable_id)


@login_required(login_url="platform_login")
@require_POST
def deliverable_submit(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    """Ligar la entrega por radicado (recorrido R3, camino B)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    number = request.POST.get("filing_number", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: link_submission(ctx, project, deliverable_id, number),
        "Entrega ligada.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_unlink(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID, submission_id: UUID
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    reason = request.POST.get("desligar-reason", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: unlink_submission(ctx, project, submission_id, reason),
        "Entrega desligada.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_reschedule(
    request: HttpRequest, project_id: UUID, deliverable_id: UUID
) -> HttpResponse:
    """Reprogramar (⚑D11): el Gestor, con la fecha que vio (⚑D26)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    form = RescheduleForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Escribe la nueva fecha de entrega y el motivo.")
        return redirect("correspondence:deliverable", project.pk, deliverable_id)
    values = form.cleaned_data
    return _act(
        request,
        project,
        deliverable_id,
        lambda: reschedule(
            ctx,
            project,
            deliverable_id,
            values["new_due_on"],
            values["reason"],
            shown_due=values["shown_due"],
        ),
        "Entregable reprogramado.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_assign(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    """Asignar (Gestor), o tomar y soltar, con las reglas de C4a. El servicio decide quién."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    to_pending = request.POST.get("volver") == "pendientes"
    action = request.POST.get("accion")
    if action in ("tomar", "soltar"):
        taking = action == "tomar"
        service = take_deliverable if taking else release_deliverable
        return _act(
            request,
            project,
            deliverable_id,
            lambda: service(ctx, project, deliverable_id),
            "El entregable quedó a tu cargo." if taking else "El entregable quedó sin responsable.",
            to_pending=to_pending,
        )
    form = AssigneeForm(request.POST, users=assignable_users(ctx, project))
    if not form.is_valid():
        messages.error(request, NOT_ASSIGNABLE)
        return redirect("correspondence:deliverable", project.pk, deliverable_id)
    user_id = form.user_id()
    return _act(
        request,
        project,
        deliverable_id,
        lambda: assign_deliverable(ctx, project, deliverable_id, user_id),
        "Responsable asignado." if user_id else "El entregable quedó sin responsable.",
        to_pending=to_pending,
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_waive(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    reason = request.POST.get("cierre-reason", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: waive_deliverable(ctx, project, deliverable_id, reason),
        "Entregable cerrado sin entrega.",
    )


@login_required(login_url="platform_login")
@require_POST
def deliverable_void(request: HttpRequest, project_id: UUID, deliverable_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    get_deliverable(ctx, project, deliverable_id)
    reason = request.POST.get("anulacion-reason", "")
    return _act(
        request,
        project,
        deliverable_id,
        lambda: void_deliverable(ctx, project, deliverable_id, reason),
        "Entregable anulado.",
    )
```

(La Task 13 usa `DeliverableSeries` en `_choices` y quita del archivo los imports que sobren si `ruff` los marca; aquí `DeliverableSeries` ya se usa en la firma de `_choices`.)

- [ ] **Step 4: Las URL**

En `server/suno/correspondence/urls.py`, junto a las de la Task 11 (la del detalle ya está):

```python
    path(D + "editar/", deliverable_views.deliverable_edit, name="deliverable_edit"),
    path(D + "entregar/", deliverable_views.deliverable_submit, name="deliverable_submit"),
    path(
        D + "desligar/<uuid:submission_id>/",
        deliverable_views.deliverable_unlink,
        name="deliverable_unlink",
    ),
    path(D + "reprogramar/", deliverable_views.deliverable_reschedule, name="deliverable_reschedule"),
    path(D + "responsable/", deliverable_views.deliverable_assign, name="deliverable_assign"),
    path(D + "cerrar/", deliverable_views.deliverable_waive, name="deliverable_waive"),
    path(D + "anular/", deliverable_views.deliverable_void, name="deliverable_void"),
```

- [ ] **Step 5: Las plantillas**

`server/suno/core/templates/suno/correspondence/_field.html`: después de `{{ field }}`, agregar la ayuda del campo. El texto aclara "Se suele entregar como" y "Tarea del cronograma":

```html
  {% if field.help_text %}<small class="cl-note">{{ field.help_text }}</small>{% endif %}
```

`server/suno/core/templates/suno/correspondence/_deliverable_fields.html` (los campos de "Nuevo" y "Editar"):

```html
{% for field in form.hidden_fields %}{{ field }}{% endfor %}
<div class="co-grid">
  {% include "suno/correspondence/_field.html" with field=form.title wide=True %}
  {% include "suno/correspondence/_field.html" with field=form.counterpart %}
  {% if form.due_on %}{% include "suno/correspondence/_field.html" with field=form.due_on %}{% endif %}
  {% if form.assignee %}{% include "suno/correspondence/_field.html" with field=form.assignee %}{% endif %}
</div>
{% if form.direction %}<fieldset class="co-radio"><legend>{{ form.direction.label }}</legend>{{ form.direction }}</fieldset>{% endif %}
<details class="co-more"{% if form.opens_more %} open{% endif %}>
  <summary>Más opciones</summary>
  <div class="co-grid">
    {% include "suno/correspondence/_field.html" with field=form.contract_reference %}
    {% include "suno/correspondence/_field.html" with field=form.expected_type %}
    {% include "suno/correspondence/_field.html" with field=form.task %}
    {% include "suno/correspondence/_field.html" with field=form.description wide=True %}
  </div>
</details>
```

`server/suno/core/templates/suno/correspondence/deliverable_form.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Nuevo entregable · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="de-new">
  <h2 id="de-new">Nuevo entregable</h2>
  {% if source %}<p class="co-term">Pedido en <a href="{% url 'correspondence:detail' project.pk source.pk %}">{{ source.filing_number }}</a> · {{ source.subject }}. Revisa la fecha: viene de la fecha límite de la comunicación, si la tiene.</p>{% endif %}
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form" action="{% url 'correspondence:deliverable_new' project.pk %}{% if source %}?desde={{ source.pk }}{% endif %}">
    {% include "suno/correspondence/_deliverable_fields.html" %}
    {% csrf_token %}
    <p class="co-actions"><button class="button" type="submit">Guardar</button> <a class="text-link" href="{% url 'correspondence:deliverables' project.pk %}">Cancelar</a></p>
  </form>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/deliverable_edit.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}Editar {{ deliverable.code }} · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="de-edit">
  <h2 id="de-edit">Editar {{ deliverable.code }}</h2>
  <p class="cl-note">El código y quién entrega no se cambian. La fecha se cambia con «Reprogramar» y el responsable, en el detalle.</p>
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  <form method="post" class="co-form">
    {% include "suno/correspondence/_deliverable_fields.html" %}
    {% csrf_token %}
    <p class="co-actions"><button class="button" type="submit">Guardar</button> <a class="text-link" href="{% url 'correspondence:deliverable' project.pk deliverable.pk %}">Cancelar</a></p>
  </form>
</section>
{% endblock %}
```

`server/suno/core/templates/suno/correspondence/deliverable_detail.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{{ deliverable.code }} · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="de-detail">
  <div class="cl-head">
    <h2 id="de-detail">{{ deliverable.code }} <span class="co-state {% if signal %}co-signal-{{ signal.code }}{% else %}co-{{ state }}{% endif %}">{% if signal and signal.code != "ok" %}{{ signal.text }}{% else %}{{ state_label }}{% endif %}</span></h2>
    {% if can_edit %}<a class="button secondary" href="{% url 'correspondence:deliverable_edit' project.pk deliverable.pk %}">Editar</a>{% endif %}
  </div>
  {% for warning in task_warnings %}<p class="co-warning" role="status">{{ warning }}</p>{% endfor %}
  <dl class="co-facts">
    <dt>Qué hay que entregar</dt><dd>{{ deliverable.title }}</dd>
    <dt>Quién entrega</dt><dd>{{ deliverable.get_direction_display }}</dd>
    <dt>Contraparte</dt><dd>{{ deliverable.counterpart_entity.name }}</dd>
    <dt>Fecha de entrega</dt><dd>{{ deliverable.due_on|date:"d/m/Y" }} · {{ state_label }}{% if shift %} · antes el {{ deliverable.baseline_due_on|date:"d/m/Y" }} ({% if shift > 0 %}+{% endif %}{{ shift }} día{{ shift|pluralize }} desde la fecha inicial){% endif %}</dd>
    <dt>Responsable</dt><dd>{% if assignee %}{{ assignee }}{% if deliverable.assigned_at %} · desde el {{ deliverable.assigned_at|date:"d/m/Y" }}{% endif %}{% else %}Sin responsable{% endif %}</dd>
    <dt>De dónde salió</dt><dd>{% if deliverable.source_communication %}Pedido en <a href="{% url 'correspondence:detail' project.pk deliverable.source_communication_id %}">{{ deliverable.source_communication.filing_number }}</a> · {{ deliverable.source_communication.subject }}{% else %}Contractual{% endif %}</dd>
    {% if deliverable.contract_reference %}<dt>Referencia del contrato</dt><dd>{{ deliverable.contract_reference }}</dd>{% endif %}
    {% if deliverable.series %}<dt>Serie</dt><dd><a href="{% url 'correspondence:series' project.pk deliverable.series_id %}">{{ deliverable.series.title }}</a>{% if deliverable.detached %} · cambiado a mano: si se edita la serie, este no cambia{% endif %}</dd>{% endif %}
    {% if deliverable.task %}<dt>Tarea del cronograma</dt><dd>{{ deliverable.task }} · fin {{ deliverable.task.finish|date:"d/m/Y"|default:"sin fecha" }}{% if deliverable.task.baseline_finish %} · fin de línea base {{ deliverable.task.baseline_finish|date:"d/m/Y" }}{% endif %}</dd>{% endif %}
    {% if deliverable.expected_type %}<dt>Se suele entregar como</dt><dd>{{ deliverable.expected_type.name }}</dd>{% endif %}
    <dt>Creó</dt><dd>{{ deliverable.created_by }} · {{ deliverable.created_at|date:"d/m/Y H:i" }}</dd>
    {% if deliverable.waived_at %}<dt>Cerrado sin entrega</dt><dd>{{ deliverable.waived_by }} · {{ deliverable.waived_at|date:"d/m/Y" }} · {{ deliverable.waived_reason }}</dd>{% endif %}
    {% if deliverable.voided_at %}<dt>Anulado</dt><dd>{{ deliverable.voided_by }} · {{ deliverable.voided_at|date:"d/m/Y" }} · {{ deliverable.void_reason }}</dd>{% endif %}
  </dl>
  {% if deliverable.description %}<h3>Descripción</h3><p class="co-summary">{{ deliverable.description }}</p>{% endif %}
</section>
<section class="cl-panel" aria-labelledby="de-submissions">
  <h2 id="de-submissions">Entregas</h2>
  {% if submissions %}<ul>{% for link in submissions %}<li><a href="{% url 'correspondence:detail' project.pk link.communication_id %}">{{ link.communication.filing_number }}</a> · {{ link.communication.received_on|date:"d/m/Y" }} · {{ link.communication.subject }}{% if link.communication.voided_at %} <small class="cl-note">(anulada: no cuenta)</small>{% endif %}
    {% if can_unlink %}<details class="co-discard"><summary>Desligar</summary><form method="post" action="{% url 'correspondence:deliverable_unlink' project.pk deliverable.pk link.pk %}" class="co-form">
      {% include "suno/correspondence/_field.html" with field=unlink_form.reason %}
      {% csrf_token %}
      <p class="co-actions"><button class="button secondary" type="submit">Desligar la entrega</button></p>
    </form></details>{% endif %}</li>{% endfor %}</ul>
  {% else %}<p class="cl-empty">Todavía no tiene entregas.</p>{% endif %}
  {% if can_link %}
  <form method="post" action="{% url 'correspondence:deliverable_submit' project.pk deliverable.pk %}" class="co-form co-inline">
    {% include "suno/correspondence/_field.html" with field=submit_form.filing_number %}
    <datalist id="radicados">{% for number, subject in suggestions %}<option value="{{ number }}">{{ subject|truncatechars:60 }}</option>{% endfor %}</datalist>
    {% csrf_token %}
    <button class="button" type="submit">Ligar entrega</button>
  </form>
  <p class="cl-note">{% if deliverable.direction == "OUT" %}Se cumple con una saliente de la obra.{% else %}Se cumple con una entrante de la obra.{% endif %} También puedes marcarlo desde la comunicación, en «Es la entrega de».</p>
  {% endif %}
</section>
{% if can_reassign or can_take or can_release %}
<section class="cl-panel" aria-labelledby="de-assignee">
  <h2 id="de-assignee">Responsable</h2>
  {% if can_reassign %}
  <form method="post" action="{% url 'correspondence:deliverable_assign' project.pk deliverable.pk %}" class="co-form co-inline">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=assign_form.responsable %}
    <button class="button secondary" type="submit">Asignar</button>
  </form>
  {% elif can_take %}
  <form method="post" action="{% url 'correspondence:deliverable_assign' project.pk deliverable.pk %}" class="co-form">{% csrf_token %}<input type="hidden" name="accion" value="tomar"><p class="co-actions"><button class="button secondary" type="submit">Tomarlo</button></p></form>
  {% elif can_release %}
  <form method="post" action="{% url 'correspondence:deliverable_assign' project.pk deliverable.pk %}" class="co-form">{% csrf_token %}<input type="hidden" name="accion" value="soltar"><p class="co-actions"><button class="button secondary" type="submit">Soltarlo</button></p></form>
  {% endif %}
</section>
{% endif %}
{% if can_reschedule or can_waive or can_void %}
<section class="cl-panel" aria-labelledby="de-actions">
  <h2 id="de-actions">Acciones</h2>
  {% if can_reschedule %}
  <details class="co-discard"><summary>Reprogramar</summary>
  <form method="post" action="{% url 'correspondence:deliverable_reschedule' project.pk deliverable.pk %}" class="co-form">
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=reschedule_form.new_due_on %}
      {% include "suno/correspondence/_field.html" with field=reschedule_form.reason wide=True %}
    </div>
    {{ reschedule_form.shown_due }}
    {% csrf_token %}
    <p class="co-actions"><button class="button secondary" type="submit">Reprogramar</button></p>
  </form></details>
  {% endif %}
  {% if can_waive %}
  <details class="co-discard"><summary>Cerrar sin entrega</summary>
  <form method="post" action="{% url 'correspondence:deliverable_waive' project.pk deliverable.pk %}" class="co-form">
    {% include "suno/correspondence/_field.html" with field=waive_form.reason %}
    {% csrf_token %}
    <p class="co-actions"><button class="button secondary" type="submit">Cerrar sin entrega</button></p>
  </form></details>
  {% endif %}
  {% if can_void %}
  <details class="co-discard"><summary>Anular</summary>
  <form method="post" action="{% url 'correspondence:deliverable_void' project.pk deliverable.pk %}" class="co-form">
    {% include "suno/correspondence/_field.html" with field=void_form.reason %}
    {% csrf_token %}
    <p class="co-actions"><button class="button secondary" type="submit">Anular</button></p>
  </form></details>
  {% endif %}
</section>
{% endif %}
{% if reschedules %}
<section class="cl-panel" aria-labelledby="de-dates">
  <h2 id="de-dates">Cambios de fecha</h2>
  <ul>{% for event, before, after in reschedules %}<li>{{ event.created_at|date:"d/m/Y" }} · del {{ before|date:"d/m/Y" }} al {{ after|date:"d/m/Y" }} · {{ event.actor|default:"Sistema" }} · {{ event.metadata.reason }}</li>{% endfor %}</ul>
</section>
{% endif %}
<section class="cl-panel" aria-labelledby="de-history">
  <h2 id="de-history">Historial</h2>
  {% if history %}
  <div class="pj-scroll">
    <table class="pj-table">
      <thead><tr><th scope="col">Fecha</th><th scope="col">Qué pasó</th><th scope="col">Quién</th><th scope="col">Detalle</th></tr></thead>
      <tbody>{% for event, label, text in history %}<tr><td>{{ event.created_at|date:"d/m/Y H:i" }}</td><td>{{ label }}</td><td class="pj-wrap">{{ event.actor|default:"Sistema" }}</td><td class="pj-wrap">{{ text }}</td></tr>{% endfor %}</tbody>
    </table>
  </div>
  {% else %}<p class="cl-empty">Sin eventos.</p>{% endif %}
</section>
{% endblock %}
```

(El detalle enlaza a `correspondence:series`, que agrega la Task 13. Django resuelve `{% url %}` al pintar, no al cargar la plantilla, y ese enlace solo se pinta si el entregable tiene serie. Las pruebas de esta tarea no crean series.)

- [ ] **Step 6: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_views.py suno/core/tests/test_templates_csrf.py`
Expected: PASS.

Si `assertContains(..., "Reprogramar</button>")` falla para el Gestor, revisar que el entregable esté abierto: la prueba usa uno que vence el 06/04.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_views.py server/suno/correspondence/urls.py server/suno/core/templates/suno/correspondence server/suno/correspondence/tests/test_deliverable_views.py
git commit -m "feat(correspondencia): crear entregables (también desde un oficio), su detalle, editar y acciones

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 13: Series en la web: nueva con vista previa, detalle, editar y cancelar

Spec §3.4; recorrido R5; ⚑D13 a ⚑D16 y ⚑D26. La vista previa es otro envío del formulario, sin JavaScript. "Crear" solo vale si lo que llega es lo mismo que se vio (`previewed` = huella).

**Files:**
- Modify: `server/suno/correspondence/deliverable_views.py` (se reemplaza la provisional `series_new`), `server/suno/correspondence/urls.py`
- Create: `server/suno/core/templates/suno/correspondence/{series_form,series_detail}.html`
- Test: `server/suno/correspondence/tests/test_deliverable_series_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_series_views.py`:

```python
"""Correspondencia C4b, spec 3.4 y recorrido R5: nueva serie con vista previa, detalle, editar y
cancelar."""

from __future__ import annotations

import unittest
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.core.models import Deliverable, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SeriesPagesTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/entregables/"
        self.client.force_login(self.w.admin)

    def values(self, **extra: str) -> dict[str, str]:
        found = {
            "title": "Informe mensual de avance", "counterpart": str(self.w.supervisor.pk),
            "direction": "OUT", "interval": "1", "frequency": "monthly",
            "start_on": "2026-04-06", "end_on": "2026-09-30", "adjust": "next", "assignee": "",
        }  # fmt: skip
        found.update(extra)
        return found

    def test_preview_then_create(self) -> None:
        page = self.client.get(self.root + "series/nueva/")
        nonce = page.context["form"].initial["nonce"]
        preview = self.client.post(self.root + "series/nueva/", self.values(nonce=nonce))
        self.assertContains(preview, "Crear las 6 entregas")
        self.assertContains(preview, "09/06/2026")  # el 06/06 es sábado y el 08/06, festivo
        self.assertEqual(DeliverableSeries.objects.count(), 0)
        previewed = preview.context["form"]["previewed"].value()
        # Si cambia algo después de ver las fechas, se vuelven a mostrar.
        changed = self.client.post(self.root + "series/nueva/", {
            **self.values(nonce=nonce, end_on="2026-12-31"), "previewed": previewed,
            "accion": "crear",
        })  # fmt: skip
        self.assertContains(changed, "Cambiaste algo después de ver las fechas")
        self.assertEqual(DeliverableSeries.objects.count(), 0)
        created = self.client.post(self.root + "series/nueva/", {
            **self.values(nonce=nonce), "previewed": previewed, "accion": "crear",
        })  # fmt: skip
        series = DeliverableSeries.objects.get()
        self.assertRedirects(created, self.root + f"series/{series.pk}/",
                             fetch_redirect_response=False)  # fmt: skip
        self.assertEqual(Deliverable.objects.filter(series=series).count(), 6)
        detail = self.client.get(self.root + f"series/{series.pk}/")
        for text in ("Informe mensual de avance", "Cada 1 mes(es)", "ENT-0006", "Editar la serie",
                     "Cancelar la serie"):  # fmt: skip
            self.assertContains(detail, text)

    def test_the_cap_is_shown(self) -> None:
        page = self.client.post(self.root + "series/nueva/",
                                self.values(frequency="weekly", end_on="2028-12-31"))  # fmt: skip
        self.assertContains(page, "Crear las 60 entregas")
        self.assertContains(page, "como mucho 60 entregas")

    def test_edit_and_cancel(self) -> None:
        w = self.w
        self.client.post(self.root + "series/nueva/", {
            **self.values(nonce="s-1"), "accion": "crear",
            "previewed": self.client.post(
                self.root + "series/nueva/", self.values(nonce="s-1")
            ).context["form"]["previewed"].value(),
        })  # fmt: skip
        series = DeliverableSeries.objects.get()
        edit = self.client.get(self.root + f"series/{series.pk}/editar/")
        initial = {k: v for k, v in edit.context["form"].initial.items() if v is not None}
        response = self.client.post(self.root + f"series/{series.pk}/editar/",
                                    {**initial, "title": "Informe de avance"})  # fmt: skip
        self.assertRedirects(response, self.root + f"series/{series.pk}/",
                             fetch_redirect_response=False)  # fmt: skip
        self.assertEqual(set(Deliverable.objects.values_list("title", flat=True)),
                         {"Informe de avance"})  # fmt: skip
        stale = self.client.post(self.root + f"series/{series.pk}/editar/",
                                 {**initial, "title": "Otro"})  # fmt: skip
        self.assertContains(stale, "Alguien cambió la serie")
        self.client.force_login(w.contributor)
        self.assertEqual(self.client.get(self.root + f"series/{series.pk}/editar/").status_code, 403)
        self.client.force_login(w.admin)
        self.client.post(self.root + f"series/{series.pk}/cancelar/",
                         {"cancelar-reason": "Terminó el contrato de obra."})  # fmt: skip
        self.assertEqual(Deliverable.objects.filter(voided_at__isnull=True).count(), 0)
        self.assertContains(self.client.get(self.root + f"series/{series.pk}/"),
                            "Cancelada")  # fmt: skip

    def test_another_project_is_404(self) -> None:
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.other_project, title="Ajena", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
            start_on=date(2026, 4, 6), count=1, created_by=w.admin,
        )  # fmt: skip
        self.assertEqual(self.client.get(self.root + f"series/{series.pk}/").status_code, 404)

```


- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_series_views.py`
Expected: FAIL (la vista provisional redirige y faltan las rutas).

- [ ] **Step 3: Las vistas**

En `server/suno/correspondence/deliverable_views.py`:
- Se borra la vista provisional `series_new`.
- Se suman estos imports: `from .deliverable_forms import SeriesForm` (en el import que ya existe); `from .deliverable_queries import get_series` (ídem); `from .deliverable_rules import MAX_OCCURRENCES, NEXT` (ídem); `from .deliverable_series import SeriesChange, cancel_series, create_series, data_of, fingerprint, preview_series, update_series`; y `from .deliverable_queries import with_deliverable_state` (ídem).
- Al final del archivo:

```python
CAPPED = (
    "La serie llega hasta el {last:%d/%m/%Y}: SUNO crea como mucho {limit} entregas y 24 meses "
    "de una vez. Para las siguientes, crea otra serie más adelante."
)


def _series_initial(series: DeliverableSeries) -> dict[str, Any]:
    data = data_of(series)
    return {
        "title": data.title,
        "counterpart": str(data.counterpart_entity_id),
        "direction": data.direction,
        "interval": data.interval,
        "frequency": data.frequency,
        "start_on": data.start_on,
        "end_on": data.end_on,
        "count": data.count,
        "last_day": data.last_day,
        "adjust": data.adjust,
        "assignee": str(data.assignee_id or ""),
        "description": data.description,
        "contract_reference": data.contract_reference,
        "expected_type": str(data.expected_type_id or ""),
        "task": str(data.task_id or ""),
        "shown_version": series.updated_at.isoformat(),
    }


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def series_new(request: HttpRequest, project_id: UUID) -> HttpResponse:
    """Nueva serie (recorrido R5): "Ver fechas" y después "Crear las N entregas" (spec 3.4)."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    if not can_create_deliverable(ctx, project):
        raise PermissionDenied
    choices = _choices(ctx, project)
    today = timezone.localdate()
    errors: list[str] = []
    notice = ""
    preview = None
    if request.method == "POST":
        sent = request.POST.copy()
        action = sent.get("accion", "")
        form = SeriesForm(sent, **choices)
        if form.is_valid():
            data = form.to_data()
            try:
                preview = preview_series(data, today)
                if action == "crear" and form.cleaned_data["previewed"] == fingerprint(data):
                    series, planned = create_series(
                        ctx, project, data, nonce=form.cleaned_data["nonce"]
                    )
                    messages.success(
                        request,
                        f"Serie creada: {len(planned.dates)} entregas, del "
                        f"{planned.dates[0]:%d/%m/%Y} al {planned.dates[-1]:%d/%m/%Y}.",
                    )
                    if planned.capped:
                        messages.warning(
                            request, CAPPED.format(last=planned.dates[-1], limit=MAX_OCCURRENCES)
                        )
                    return redirect("correspondence:series", project.pk, series.pk)
                if action == "crear":
                    notice = "Cambiaste algo después de ver las fechas: revísalas y vuelve a crear."
                sent["previewed"] = fingerprint(data)
                form = SeriesForm(sent, **choices)
                form.is_valid()
            except CorrespondenceRejected as exc:
                errors = exc.errors
                preview = None
    else:
        form = SeriesForm(
            initial={
                "nonce": secrets.token_urlsafe(24),
                "direction": OUTBOUND,
                "interval": 1,
                "adjust": NEXT,
                "assignee": _allowed(choices, str(default_assignee_id(ctx, project) or "")),
                "counterpart": str(last_counterpart_id(ctx, project) or ""),
            },
            **choices,
        )
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/series_form.html",
        form=form,
        errors=errors,
        notice=notice,
        preview=preview,
        capped=CAPPED.format(last=preview.dates[-1], limit=MAX_OCCURRENCES)
        if preview is not None and preview.capped
        else "",
        editing=False,
    )


@login_required(login_url="platform_login")
@require_GET
def series_detail(request: HttpRequest, project_id: UUID, series_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    series = get_series(ctx, project, series_id)
    today = timezone.localdate()
    settings = load_settings(ctx)
    rows = with_deliverable_state(
        ctx, scoped_qs(ctx, Deliverable).filter(series=series), today
    ).order_by("due_on", "code")
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/series_detail.html",
        series=series,
        rows=[
            (row, STATE_LABELS[str(getattr(row, "state", ""))],
             followup_signal(str(getattr(row, "state", "")), row.due_on, today, settings,
                             masculine=True))
            for row in rows
        ],  # fmt: skip
        frequency=dict(FREQUENCY_LABELS)[series.frequency],
        can_change=can_manage_deliverables(ctx, project) and series.cancelled_at is None,
        cancel_form=ReasonForm(prefix="cancelar"),
    )


def _change_text(change: SeriesChange) -> str:
    text = (
        f"Serie guardada: {change.moved} entrega(s) con la nueva fecha, {change.added} nueva(s) y "
        f"{change.voided} anulada(s)."
    )
    if change.kept:
        text += (
            f" {change.kept} no se tocaron porque se cambiaron a mano, ya tienen entrega o están "
            "cerradas: revísalas."
        )
    return text


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def series_edit(request: HttpRequest, project_id: UUID, series_id: UUID) -> HttpResponse:
    """Editar la serie (spec 1.3, ⚑D15): el Gestor. Solo cambian las entregas libres."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    series = get_series(ctx, project, series_id)
    if not can_manage_deliverables(ctx, project):
        raise PermissionDenied
    if series.cancelled_at is not None:
        messages.error(request, "La serie está cancelada: no se edita.")
        return redirect("correspondence:series", project.pk, series.pk)
    choices = _choices(ctx, project, keep=series, creating=False)
    errors: list[str] = []
    if request.method == "POST":
        sent = request.POST.copy()
        form = SeriesForm(sent, editing=True, **choices)
        if form.is_valid():
            try:
                change = update_series(
                    ctx,
                    project,
                    series.pk,
                    form.to_data(),
                    shown_version=form.cleaned_data["shown_version"],
                )
            except EditConflict as exc:
                errors = exc.errors
                sent["shown_version"] = get_series(ctx, project, series.pk).updated_at.isoformat()
                form = SeriesForm(sent, editing=True, **choices)
                form.is_valid()
            except CorrespondenceRejected as exc:
                errors = exc.errors
            else:
                messages.success(request, _change_text(change))
                return redirect("correspondence:series", project.pk, series.pk)
    else:
        form = SeriesForm(initial=_series_initial(series), editing=True, **choices)
    return _page(
        request,
        ctx,
        project,
        "suno/correspondence/series_form.html",
        form=form,
        errors=errors,
        notice="",
        preview=None,
        capped="",
        editing=True,
        series=series,
    )


@login_required(login_url="platform_login")
@require_POST
def series_cancel(request: HttpRequest, project_id: UUID, series_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    series = get_series(ctx, project, series_id)
    reason = request.POST.get("cancelar-reason", "")
    try:
        voided = cancel_series(ctx, project, series.pk, reason)
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, f"Serie cancelada: {voided} entrega(s) futura(s) anulada(s).")
    return redirect("correspondence:series", project.pk, series.pk)
```

(Hay que importar también `FREQUENCY_LABELS` desde `.deliverable_rules`.)

- [ ] **Step 4: Las URL**

En `server/suno/correspondence/urls.py`, la de `series_new` ya está (Task 11). Agregar:

```python
    path(S, deliverable_views.series_detail, name="series"),
    path(S + "editar/", deliverable_views.series_edit, name="series_edit"),
    path(S + "cancelar/", deliverable_views.series_cancel, name="series_cancel"),
```

- [ ] **Step 5: Las plantillas**

`server/suno/core/templates/suno/correspondence/series_form.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{% if editing %}Editar serie{% else %}Nueva serie{% endif %} · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="se-form">
  <h2 id="se-form">{% if editing %}Editar la serie «{{ series.title }}»{% else %}Nueva serie{% endif %}</h2>
  <p class="cl-note">{% if editing %}Solo cambian las entregas que vencen de hoy en adelante y que nadie ha tocado: las cambiadas a mano, las entregadas y las cerradas quedan como están.{% else %}Para lo que se repite: el informe mensual, el semanal… SUNO crea todas las fechas de una vez, como mucho 60 entregas y 24 meses.{% endif %}</p>
  {% for error in errors %}<p class="pj-message pj-message-error" role="alert">{{ error }}</p>{% endfor %}
  {% if notice %}<p class="pj-message" role="status">{{ notice }}</p>{% endif %}
  <form method="post" class="co-form">
    {% for field in form.hidden_fields %}{{ field }}{% endfor %}
    <div class="co-grid">
      {% include "suno/correspondence/_field.html" with field=form.title wide=True %}
      {% include "suno/correspondence/_field.html" with field=form.counterpart %}
      {% include "suno/correspondence/_field.html" with field=form.assignee %}
    </div>
    <fieldset class="co-radio"><legend>{{ form.direction.label }}</legend>{{ form.direction }}</fieldset>
    <div class="co-every">
      {% include "suno/correspondence/_field.html" with field=form.interval %}
      {% include "suno/correspondence/_field.html" with field=form.frequency %}
      {% include "suno/correspondence/_field.html" with field=form.start_on %}
      {% include "suno/correspondence/_field.html" with field=form.end_on %}
    </div>
    <p class="cl-note">El día del mes o de la semana es el de la primera entrega.</p>
    <details class="co-more"{% if form.opens_more %} open{% endif %}>
      <summary>Más opciones</summary>
      <div class="co-grid">
        {% include "suno/correspondence/_field.html" with field=form.count %}
        <label class="co-check">{{ form.last_day }} {{ form.last_day.label }}</label>
        {% include "suno/correspondence/_field.html" with field=form.adjust %}
        {% include "suno/correspondence/_field.html" with field=form.contract_reference %}
        {% include "suno/correspondence/_field.html" with field=form.expected_type %}
        {% include "suno/correspondence/_field.html" with field=form.task %}
        {% include "suno/correspondence/_field.html" with field=form.description wide=True %}
      </div>
    </details>
    {% if preview %}
    <section aria-labelledby="se-preview" class="co-term">
      <h3 id="se-preview">Estas son las fechas</h3>
      {% if capped %}<p class="co-warning" role="status">{{ capped }}</p>{% endif %}
      <ol>{% for day in preview.dates %}<li>{{ day|date:"l d/m/Y" }}</li>{% endfor %}</ol>
    </section>
    {% endif %}
    {% csrf_token %}
    <p class="co-actions">
      {% if editing %}<button class="button" type="submit">Guardar cambios</button>
      {% elif preview %}<button class="button" type="submit" name="accion" value="crear">Crear las {{ preview.dates|length }} entregas</button> <button class="button secondary" type="submit" name="accion" value="ver">Ver fechas otra vez</button>
      {% else %}<button class="button" type="submit" name="accion" value="ver">Ver fechas</button>{% endif %}
      {% if editing %}<a class="text-link" href="{% url 'correspondence:series' project.pk series.pk %}">Cancelar</a>{% else %}<a class="text-link" href="{% url 'correspondence:deliverables' project.pk %}">Cancelar</a>{% endif %}
    </p>
  </form>
</section>
{% endblock %}
```

(Son dos enlaces y no un `href` con `{% if %}` adentro: la regla de semgrep pide que el `href` empiece con `{% url %}`.)

`server/suno/core/templates/suno/correspondence/series_detail.html`:

```html
{% extends "suno/projects/base.html" %}
{% block title %}{{ series.title }} · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% include "suno/correspondence/_nav.html" %}
<section class="cl-panel" aria-labelledby="se-detail">
  <div class="cl-head">
    <h2 id="se-detail">{{ series.title }}{% if series.cancelled_at %} <span class="co-state co-void">Cancelada</span>{% endif %}</h2>
    {% if can_change %}<a class="button secondary" href="{% url 'correspondence:series_edit' project.pk series.pk %}">Editar la serie</a>{% endif %}
  </div>
  <dl class="co-facts">
    <dt>Se repite</dt><dd>Cada {{ series.interval }} {{ frequency }}{% if series.frequency == "monthly" %}, {% if series.day_of_month == 0 %}el último día{% else %}el día {{ series.day_of_month }}{% endif %}{% endif %} · desde el {{ series.start_on|date:"d/m/Y" }}{% if series.end_on %} hasta el {{ series.end_on|date:"d/m/Y" }}{% else %} · {{ series.count }} entregas{% endif %} · {{ series.get_business_day_adjust_display|lower }} si cae en un día no hábil</dd>
    <dt>Quién entrega</dt><dd>{{ series.get_direction_display }}</dd>
    <dt>Contraparte</dt><dd>{{ series.counterpart_entity.name }}</dd>
    {% if series.contract_reference %}<dt>Referencia del contrato</dt><dd>{{ series.contract_reference }}</dd>{% endif %}
    {% if series.cancelled_at %}<dt>Cancelada</dt><dd>{{ series.cancelled_by }} · {{ series.cancelled_at|date:"d/m/Y" }} · {{ series.cancel_reason }}</dd>{% endif %}
  </dl>
</section>
<section class="cl-panel" aria-labelledby="se-rows">
  <h2 id="se-rows">Entregas</h2>
  <div class="pj-scroll">
    <table class="pj-table co-table co-followup">
      <caption class="sr-only">Entregas de la serie</caption>
      <thead><tr><th scope="col">Código</th><th scope="col">Fecha de entrega</th><th scope="col">Estado</th><th scope="col">Responsable</th></tr></thead>
      <tbody>{% for row, label, signal in rows %}<tr>
        <td><a href="{% url 'correspondence:deliverable' project.pk row.pk %}">{{ row.code }}</a>{% if row.detached %} <small class="cl-note">cambiado a mano</small>{% endif %}</td>
        <td data-label="Fecha de entrega">{{ row.due_on|date:"d/m/Y" }}</td>
        <td data-label="Estado"><span class="co-state {% if signal %}co-signal-{{ signal.code }}{% else %}co-{{ row.state }}{% endif %}">{% if signal and signal.code != "ok" %}{{ signal.text }}{% else %}{{ label }}{% endif %}</span></td>
        <td class="pj-wrap" data-label="Responsable">{{ row.assignee|default:"Sin responsable" }}</td>
      </tr>{% endfor %}</tbody>
    </table>
  </div>
</section>
{% if can_change %}
<section class="cl-panel" aria-labelledby="se-cancel">
  <h2 id="se-cancel">Cancelar la serie</h2>
  <p class="cl-note">Se anulan las entregas que vencen de hoy en adelante y siguen abiertas. Lo pasado, lo entregado y lo cerrado queda.</p>
  <form method="post" action="{% url 'correspondence:series_cancel' project.pk series.pk %}" class="co-form">
    {% include "suno/correspondence/_field.html" with field=cancel_form.reason %}
    {% csrf_token %}
    <p class="co-actions"><button class="button secondary" type="submit">Cancelar la serie</button></p>
  </form>
</section>
{% endif %}
{% endblock %}
```

- [ ] **Step 6: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_series_views.py suno/core/tests/test_templates_csrf.py`
Expected: PASS. Si "Crear las 6 entregas" no aparece, revisar las fechas (06/04, 06/05, 09/06, 06/07, 06/08, 07/09) con `series_dates`.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_views.py server/suno/correspondence/urls.py server/suno/core/templates/suno/correspondence server/suno/correspondence/tests/test_deliverable_series_views.py
git commit -m "feat(correspondencia): series de entregables en la web con vista previa

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 14: En la comunicación: "Crear entregable", "Es la entrega de" y la sección "Entregables"

Spec §3.5; recorridos R2 y R3 (camino A); ⚑D7 y ⚑D29.

**Files:**
- Modify: `server/suno/correspondence/views.py` (detalle y `_event_detail`), `server/suno/correspondence/queries.py` (`ACTION_LABELS`), `server/suno/correspondence/deliverable_views.py` (vista `fulfil`), `server/suno/correspondence/urls.py`, `server/suno/core/templates/suno/correspondence/detail.html`
- Test: `server/suno/correspondence/tests/test_deliverable_communication_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_communication_views.py`:

```python
"""Correspondencia C4b, spec 3.5: desde una comunicación se crea el entregable que pide y se
marca el que cumple (recorridos R2 y R3)."""

from __future__ import annotations

import unittest
from datetime import date
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from suno.core.models import DeliverableSubmission
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import item, letter
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CommunicationSectionTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.base = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"
        self.client.force_login(self.w.admin)

    def test_create_from_the_oficio(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), subject="Remitir el cronograma ajustado")
        page = self.client.get(self.base + f"{oficio.pk}/")
        self.assertContains(page, f"entregables/nuevo/?desde={oficio.pk}")
        self.assertContains(page, "Crear entregable</a>")
        asked = item(w, date(2026, 3, 27), title="Cronograma ajustado", origin="request",
                     source_communication=oficio)  # fmt: skip
        page = self.client.get(self.base + f"{oficio.pk}/")
        self.assertContains(page, "Pedidos en esta comunicación")
        self.assertContains(page, asked.code)

    def test_mark_the_letter_as_the_delivery(self) -> None:
        w = self.w
        ours = item(w, date(2026, 4, 6), title="Informe de marzo")
        theirs = item(w, date(2026, 4, 6), title="Plan de calidad", direction="IN")
        sent = letter(w, TODAY)
        page = self.client.get(self.base + f"{sent.pk}/")
        self.assertContains(page, "Es la entrega de")
        self.assertContains(page, "Informe de marzo")
        self.assertNotContains(page, "Plan de calidad")  # nos lo entregan: no con una saliente
        response = self.client.post(self.base + f"{sent.pk}/cumple/", {"entregable": str(ours.pk)})
        self.assertRedirects(response, self.base + f"{sent.pk}/", fetch_redirect_response=False)
        self.assertTrue(DeliverableSubmission.objects.filter(deliverable=ours, communication=sent).exists())
        page = self.client.get(self.base + f"{sent.pk}/")
        self.assertContains(page, "Entregables que cumple")
        self.assertContains(page, ours.code)
        self.assertContains(page, "Entrega de un entregable")  # historial de la comunicación
        bad = self.client.post(self.base + f"{sent.pk}/cumple/", {"entregable": str(theirs.pk)},
                               follow=True)  # fmt: skip
        self.assertContains(bad, "Elige el entregable que cumple esta comunicación.")

    def test_who_sees_the_actions(self) -> None:
        w = self.w
        item(w, date(2026, 4, 6))
        sent = letter(w, TODAY)
        self.client.force_login(w.viewer)
        page = self.client.get(self.base + f"{sent.pk}/")
        self.assertContains(page, "Entregables que cumple")
        self.assertNotContains(page, "Crear entregable")
        self.assertNotContains(page, "Marcar como entregado")
        self.client.force_login(w.admin)
        voided = letter(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
                        void_reason="Radicada dos veces.")  # fmt: skip
        page = self.client.get(self.base + f"{voided.pk}/")
        self.assertNotContains(page, "Crear entregable")
        self.assertNotContains(page, "Marcar como entregado")
```

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_communication_views.py`
Expected: FAIL: no aparece "Crear entregable" y `cumple/` da 404.

- [ ] **Step 3: El detalle de la comunicación**

En `server/suno/correspondence/views.py`:

1. Imports: agregar `can_create_deliverable` al import de `suno.core.policies`, `from .deliverable_forms import FulfilForm` y `from .deliverable_queries import deliverables_of, fulfilment_options`.
2. En `detail`, antes del `return`:

```python
    requested, fulfilled = deliverables_of(ctx, communication)
    can_add_deliverable = can_create_deliverable(ctx, project) and not voided
    linked = {link.deliverable_id for link in fulfilled}
    options = (
        [d for d in fulfilment_options(ctx, project, communication) if d.pk not in linked]
        if can_add_deliverable
        else []
    )
```

y en el diccionario del contexto:

```python
            # C4b (⚑D7, ⚑D29): lo que pide y lo que cumple esta comunicación.
            "deliverables_requested": requested,
            "deliverables_fulfilled": fulfilled,
            "can_add_deliverable": can_add_deliverable,
            "fulfil_form": FulfilForm(options=options) if options else None,
```

3. En `_event_detail`, al principio de las partes (después de `parts: list[str] = []`):

```python
    if data.get("code"):
        parts.append(str(data["code"]))
```

En `server/suno/correspondence/queries.py`, al final de `ACTION_LABELS`:

```python
    # C4b: lo que se hizo con un entregable desde esta comunicación (metadata `communication`).
    AuditAction.DELIVERABLE_CREATED: "Entregable creado",
    AuditAction.DELIVERABLE_SUBMITTED: "Entrega de un entregable",
    AuditAction.DELIVERABLE_UNLINKED: "Entrega desligada",
```

- [ ] **Step 4: La vista "Es la entrega de"**

En `server/suno/correspondence/deliverable_views.py`, sumar `FulfilForm` al import de `.deliverable_forms` y `fulfilment_options` al de `.deliverable_queries`, y al final del archivo:

```python
@login_required(login_url="platform_login")
@require_POST
def fulfil(request: HttpRequest, project_id: UUID, communication_id: UUID) -> HttpResponse:
    """"Es la entrega de" (recorrido R3, camino A, ⚑D7): la comunicación cumple el entregable
    elegido. Solo se aceptan los que la página ofrecía."""
    ctx = _ctx(request)
    project = get_correspondence_project(ctx, project_id)
    communication = get_communication(ctx, project, communication_id)
    form = FulfilForm(request.POST, options=fulfilment_options(ctx, project, communication))
    if not form.is_valid():
        messages.error(request, "Elige el entregable que cumple esta comunicación.")
        return redirect("correspondence:detail", project.pk, communication.pk)
    deliverable_id = UUID(form.cleaned_data["entregable"])
    try:
        link_submission(ctx, project, deliverable_id, communication.filing_number)
    except CorrespondenceRejected as exc:
        for error in exc.errors[:5]:
            messages.error(request, error)
    else:
        messages.success(request, "Marcado como entregado.")
    return redirect("correspondence:detail", project.pk, communication.pk)
```

En `server/suno/correspondence/urls.py`, junto a las rutas de la comunicación (`C + ...`):

```python
    path(C + "cumple/", deliverable_views.fulfil, name="fulfil"),
```

- [ ] **Step 5: La plantilla**

En `server/suno/core/templates/suno/correspondence/detail.html`, después de la sección "Respuestas" (`co-links`):

```html
<section class="cl-panel" aria-labelledby="co-deliverables">
  <div class="cl-head">
    <h2 id="co-deliverables">Entregables</h2>
    {% if can_add_deliverable %}<a class="button secondary" href="{% url 'correspondence:deliverable_new' project.pk %}?desde={{ communication.pk }}">Crear entregable</a>{% endif %}
  </div>
  <h3>Pedidos en esta comunicación</h3>
  {% if deliverables_requested %}<ul>{% for d in deliverables_requested %}<li><a href="{% url 'correspondence:deliverable' project.pk d.pk %}">{{ d.code }}</a> · {{ d.title }} · para el {{ d.due_on|date:"d/m/Y" }}</li>{% endfor %}</ul>{% else %}<p class="cl-empty">—</p>{% endif %}
  <h3>Entregables que cumple</h3>
  {% if deliverables_fulfilled %}<ul>{% for link in deliverables_fulfilled %}<li><a href="{% url 'correspondence:deliverable' project.pk link.deliverable_id %}">{{ link.deliverable.code }}</a> · {{ link.deliverable.title }}</li>{% endfor %}</ul>{% else %}<p class="cl-empty">—</p>{% endif %}
  {% if fulfil_form %}
  <form method="post" action="{% url 'correspondence:fulfil' project.pk communication.pk %}" class="co-form co-inline">
    {% csrf_token %}
    {% include "suno/correspondence/_field.html" with field=fulfil_form.entregable %}
    <button class="button" type="submit">Marcar como entregado</button>
  </form>
  {% endif %}
</section>
```

- [ ] **Step 6: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_communication_views.py suno/correspondence/tests/test_views_detail.py suno/correspondence/tests/test_views.py suno/core/tests/test_templates_csrf.py`
Expected: PASS. Si una prueba de C1 cuenta las consultas del detalle, sube en tres (deliverables_of y fulfilment_options): ajustar el número y anotarlo.

- [ ] **Step 7: LINT y commit**

```bash
git add server/suno/correspondence/views.py server/suno/correspondence/queries.py server/suno/correspondence/deliverable_views.py server/suno/correspondence/urls.py server/suno/core/templates/suno/correspondence/detail.html server/suno/correspondence/tests/test_deliverable_communication_views.py
git commit -m "feat(correspondencia): crear el entregable desde la comunicación y marcar la que lo cumple

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 15: "Mis pendientes", la lista de todas las obras y su Excel en la web

Spec §3.6 y §3.8; recorrido R4; ⚑D21 a ⚑D24. La Task 9 dejó las consultas listas; aquí se mezclan en las páginas. Las filas pasan a ser un `PendingLine` (`NamedTuple`): `row[0]` sigue siendo la comunicación o el entregable, y por eso las pruebas de C4a que leen `row[0]` no cambian.

**Files:**
- Modify: `server/suno/correspondence/deliverable_rules.py` (`OBLIGATION_LABELS`), `server/suno/correspondence/followup_views.py`, `server/suno/correspondence/export.py` (`followup_workbook`)
- Modify: `server/suno/core/templates/suno/correspondence/{_followup_table,followup,followup_list}.html`
- Test: `server/suno/correspondence/tests/test_deliverable_followup_views.py`; ajuste en `server/suno/correspondence/tests/test_followup_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/correspondence/tests/test_deliverable_followup_views.py`:

```python
"""Correspondencia C4b, spec 3.6 a 3.8: los entregables en "Mis pendientes", en la lista de todas
las obras y en su Excel, con la columna "Clase"."""

from __future__ import annotations

import io
import unittest
import zipfile
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import item
from .factories import TODAY, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

PENDING = "/plataforma/correspondencia/pendientes/"
LIST = PENDING + "todas/"
EXPORT = PENDING + "todas.xlsx"


@skip_without_db
class MixedPagesTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.client.force_login(self.w.admin)

    def test_my_pending_with_both_classes(self) -> None:
        w = self.w
        found = item(w, date(2026, 3, 19), assignee=w.admin, title="Informe de febrero")
        comm(w, date(2026, 3, 18), assignee=w.admin, subject="Solicitud vencida")
        free = item(w, TODAY, title="Plan de calidad")
        page = self.client.get(PENDING)
        for text in ("Clase</th>", "Entregable", "Respuesta", "Debemos entregar",
                     "Vencido hace 1 día hábil", "Vencida hace 2 días hábiles",
                     f"/entregables/{found.pk}/", "Tomarlo</button>"):  # fmt: skip
            self.assertContains(page, text)
        overdue = next(rows for section, rows in page.context["sections"]
                       if section.code == "overdue_mine")  # fmt: skip
        self.assertEqual([line.number for line in overdue][1], found.code)  # 18 y 19
        response = self.client.post(
            f"/plataforma/proyectos/{w.project.pk}/correspondencia/entregables/{free.pk}/responsable/",
            {"accion": "tomar", "volver": "pendientes"},
        )
        self.assertRedirects(response, PENDING, fetch_redirect_response=False)
        free.refresh_from_db()
        self.assertEqual(free.assignee, w.admin)

    def test_the_list_filters_by_class(self) -> None:
        w = self.w
        item(w, TODAY, title="Plan de calidad")
        comm(w, TODAY, subject="Solicitud")
        page = self.client.get(LIST)
        self.assertContains(page, "Página 1 de 1 · 2 pendientes")
        self.assertContains(page, '<option value="entregables"')
        self.assertContains(page, ">Debemos</option>")
        only = self.client.get(LIST, {"clase": "entregables"})
        self.assertEqual([line.subject for line in only.context["rows"]], ["Plan de calidad"])

    def test_the_export_has_both(self) -> None:
        w = self.w
        found = item(w, TODAY, title="Plan de calidad", baseline_due_on=date(2026, 3, 16))
        comm(w, TODAY, subject="Solicitud")
        response = self.client.get(EXPORT)
        sheet = zipfile.ZipFile(io.BytesIO(response.content)).read("xl/worksheets/sheet1.xml")
        text = sheet.decode()
        for value in ("clase", "numero", "Entregable", "Respuesta", found.code, "Plan de calidad",
                      "Debemos entregar", "2026-03-16"):  # fmt: skip
            self.assertIn(value, text)
```

En `server/suno/correspondence/tests/test_followup_views.py`, en `ListPageTests.test_filters_and_pages`, el texto `"Página 1 de 2 · 52 comunicaciones"` pasa a `"Página 1 de 2 · 52 pendientes"`. La lista ya no es solo de comunicaciones (⚑D21).

- [ ] **Step 2: Correrlas y ver que fallan**

Run: `RUN suno/correspondence/tests/test_deliverable_followup_views.py suno/correspondence/tests/test_followup_views.py`
Expected: FAIL: no está la columna "Clase" y el texto de la paginación es el viejo.

- [ ] **Step 3: La obligación de un entregable**

En `server/suno/correspondence/deliverable_rules.py`, agregar `"OBLIGATION_LABELS"` a `__all__` y, después de `OPEN_STATES`:

```python
#: La columna "Sentido" de "Mis pendientes" y del Excel (⚑D22): qué obligación es.
OBLIGATION_LABELS = {OUTBOUND: "Debemos entregar", INBOUND: "Nos deben entregar"}
```

- [ ] **Step 4: Las vistas**

En `server/suno/correspondence/followup_views.py`:

1. Imports. Se suman:

```python
from typing import NamedTuple

from suno.core.models import AppUser, Deliverable
from .deliverable_rules import OBLIGATION_LABELS as DELIVERABLE_OBLIGATIONS
from .deliverable_rules import STATE_LABELS as DELIVERABLE_STATES
from .followup_queries import CLASSES, pending_key, pending_page, pending_querysets
from .followup_rules import Signal
from .states import INBOUND, OUTBOUND
```

En el import de `.followup_queries` ya no hace falta `followup_rows`. En el de `suno.core.models` ya no hace falta `Direction`.

2. Reemplazar `_row` por:

```python
class PendingLine(NamedTuple):
    """Una fila de "Mis pendientes" o de la lista (C4b): una comunicación o un entregable. El
    índice 0 es el objeto, como en C4a."""

    item: Communication | Deliverable
    party: str
    obligation: str
    signal: Signal | None
    state_label: str
    assignee: AppUser | None
    is_deliverable: bool
    number: str
    subject: str
    due: date | None
    kind_label: str


def pending_line(
    row: Communication | Deliverable, today: date, settings: FollowupSettings
) -> PendingLine:
    state = str(getattr(row, "state", ""))
    assignee = row.assignee if getattr(row, "fu_assignee", None) else None
    if isinstance(row, Deliverable):
        return PendingLine(
            item=row,
            party=row.counterpart_entity.name,
            obligation=DELIVERABLE_OBLIGATIONS[row.direction],
            signal=followup_signal(state, row.due_on, today, settings, masculine=True),
            state_label=DELIVERABLE_STATES[state],
            assignee=assignee,
            is_deliverable=True,
            number=row.code,
            subject=row.title,
            due=row.due_on,
            kind_label="Entregable",
        )
    return PendingLine(
        item=row,
        party=counterpart(row),
        obligation=OBLIGATION_LABELS[obligation(row.direction)]
        if row.requires_response
        else "Informativa",
        signal=followup_signal(state, row.response_due_on, today, settings),
        state_label=STATE_LABELS[state],
        assignee=assignee,
        is_deliverable=False,
        number=row.filing_number,
        subject=row.subject,
        due=row.response_due_on,
        kind_label="Respuesta",
    )


#: El filtro "Sentido" habla de la obligación (⚑D22); en la URL siguen IN y OUT.
DIRECTIONS = [(INBOUND, "Debemos"), (OUTBOUND, "Nos deben")]
```

3. En `followup`, el comprehension de las filas pasa a `[pending_line(row, today, summary.settings) for row in section.rows]`.

4. `followup_list` completa:

```python
@login_required(login_url="platform_login")
@require_GET
def followup_list(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = FollowupFilters.from_query(request.GET)
    projects = list(readable_projects(ctx).order_by("name"))
    page, items = pending_page(ctx, filters, today, request.GET.get("pagina"))
    return _page(
        request,
        ctx,
        "suno/correspondence/followup_list.html",
        filters=filters,
        page=page,
        rows=[pending_line(row, today, settings) for row in items],
        projects=projects,
        people=[
            (str(user.pk), str(user)) for user in correspondence_people(ctx, readable_projects(ctx))
        ],
        entities=scoped_qs(ctx, CorrespondenceEntity).order_by("name"),
        directions=DIRECTIONS,
        classes=CLASSES,
        states=_list_states(settings),
        can_export=any(can_export_correspondence(ctx, project) for project in projects),
    )
```

(Ya no se usa `Paginator` ni `PAGE_SIZE`; si quedan importados, quitarlos.)

5. `followup_export` completa:

```python
@login_required(login_url="platform_login")
@require_GET
def followup_export(request: HttpRequest) -> HttpResponse:
    """La lista en Excel, con las dos clases, solo de las obras donde el usuario exporta (⚑D12
    de C4a, ⚑D23). Queda en la auditoría."""
    ctx: RequestContext = _ctx(request)
    allowed = [p.pk for p in readable_projects(ctx) if can_export_correspondence(ctx, p)]
    if not allowed:
        raise PermissionDenied
    today = timezone.localdate()
    settings = load_settings(ctx)
    filters = FollowupFilters.from_query(request.GET)
    parts = [
        rows.filter(project__in=allowed)
        for rows in pending_querysets(ctx, filters, today, settings)
        if rows is not None
    ]
    count = sum(part.count() for part in parts)
    if count > MAX_EXPORT_ROWS:
        messages.error(
            request, f"Son {count} pendientes: filtra hasta {MAX_EXPORT_ROWS} para exportar."
        )
        url = reverse("correspondence_org:followup_list")
        return redirect(f"{url}?{filters.query}" if filters.query else url)
    rows = sorted((row for part in parts for row in part), key=pending_key)
    content = followup_workbook(rows, today, settings)
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.COMMUNICATION_EXPORTED,
            target=f"organization:{ctx.org_id}",
            metadata={"rows": count, "filters": filters.query, "view": "pendientes"},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"pendientes-correspondencia-{today:%Y-%m-%d}", ".xlsx", fallback="pendientes"
    )
    return response
```

- [ ] **Step 5: El Excel de pendientes**

En `server/suno/correspondence/export.py`, sumar a los imports `from .deliverable_rules import OBLIGATION_LABELS as DELIVERABLE_OBLIGATIONS` y reemplazar `FOLLOWUP_HEADER` y `followup_workbook` por:

```python
FOLLOWUP_HEADER = [
    "clase", "numero", "obra", "sentido", "obligacion", "tipo", "asunto", "contraparte",
    "fecha_recibo_envio", "fecha_limite", "estado", "semaforo", "responsable",
    "fecha_limite_original", "prorrogada_el", "motivo_prorroga",
]  # fmt: skip


def _followup_row(
    row: Communication | Deliverable, today: date, settings: FollowupSettings
) -> list[object]:
    state = str(getattr(row, "state", ""))
    responsible = str(row.assignee) if getattr(row, "fu_assignee", None) else None
    if isinstance(row, Deliverable):
        signal = followup_signal(state, row.due_on, today, settings, masculine=True)
        moved = row.baseline_due_on if row.baseline_due_on != row.due_on else None
        return [
            "Entregable", row.code, row.project.name, DeliverableDirection(row.direction).label,
            DELIVERABLE_OBLIGATIONS[row.direction], None, row.title, row.counterpart_entity.name,
            None, row.due_on.isoformat(), DELIVERABLE_STATE_LABELS[state],
            signal.text if signal else None, responsible,
            moved.isoformat() if moved else None, None, None,
        ]  # fmt: skip
    due, original = row.response_due_on, row.original_due_on
    signal = followup_signal(state, due, today, settings)
    extended = timezone.localtime(row.extended_at).date() if row.extended_at else None
    return [
        "Respuesta", row.filing_number, row.project.name,
        "Entrante" if row.direction == "IN" else "Saliente",
        OBLIGATION_LABELS[obligation(row.direction)] if row.requires_response else None,
        row.type.name, row.subject, counterpart(row), row.received_on.isoformat(),
        due.isoformat() if due else None, STATE_LABELS[state], signal.text if signal else None,
        responsible, original.isoformat() if original else None,
        extended.isoformat() if extended else None, row.extension_reason or None,
    ]  # fmt: skip


def followup_workbook(
    rows: Sequence[Communication | Deliverable], today: date, settings: FollowupSettings
) -> bytes:
    """La lista de la organización (spec 3.3 de C4a), con las dos clases (C4b, ⚑D23). `rows`
    viene de `followup_queries.pending_querysets`, ya mezclada por `pending_key`."""
    body = [[safe_cell(value) for value in _followup_row(row, today, settings)] for row in rows]
    return to_xlsx(FOLLOWUP_HEADER, body, sheet_name=FOLLOWUP_SHEET)
```

- [ ] **Step 6: Las plantillas**

`server/suno/core/templates/suno/correspondence/_followup_table.html`, completa:

```html
<div class="pj-scroll">
  <table class="pj-table co-table co-followup">
    <caption class="sr-only">{{ caption }}</caption>
    <thead><tr><th scope="col">Número</th><th scope="col">Clase</th><th scope="col">Obra</th><th scope="col">Sentido</th><th scope="col">Asunto</th><th scope="col">Contraparte</th><th scope="col">Fecha límite</th><th scope="col">Estado</th>{% if show_assignee %}<th scope="col">Responsable</th>{% endif %}</tr></thead>
    <tbody>
    {% for line in rows %}
      <tr>
        <td>{% if line.is_deliverable %}<a href="{% url 'correspondence:deliverable' line.item.project_id line.item.pk %}">{{ line.number }}</a>{% else %}<a href="{% url 'correspondence:detail' line.item.project_id line.item.pk %}">{{ line.number }}</a>{% endif %}</td>
        <td data-label="Clase">{{ line.kind_label }}</td>
        <td class="pj-wrap" data-label="Obra">{{ line.item.project.name }}</td>
        <td class="co-side" data-label="Sentido">{{ line.obligation }}</td>
        <td class="pj-name" data-label="Asunto">{{ line.subject|truncatechars:120 }}{% if not line.is_deliverable and line.item.extended_at %} <small class="cl-note">Prorrogada</small>{% endif %}</td>
        <td class="pj-wrap" data-label="Contraparte">{{ line.party|default:"—" }}</td>
        <td data-label="Fecha límite">{{ line.due|date:"d/m/Y"|default:"—" }}</td>
        <td data-label="Estado"><span class="co-state{% if line.signal %} co-signal-{{ line.signal.code }}{% endif %}">{% if line.signal %}{{ line.signal.text }}{% else %}{{ line.state_label }}{% endif %}</span></td>
        {% if show_assignee %}<td class="pj-wrap" data-label="Responsable">{{ line.assignee|default:"Sin responsable" }}{% if can_take %}{% if line.is_deliverable %} <form method="post" action="{% url 'correspondence:deliverable_assign' line.item.project_id line.item.pk %}" class="co-inline-form">{% csrf_token %}<input type="hidden" name="accion" value="tomar"><input type="hidden" name="volver" value="pendientes"><button class="button secondary" type="submit" aria-label="Tomarlo: {{ line.number }}">Tomarlo</button></form>{% else %} <form method="post" action="{% url 'correspondence:assign' line.item.project_id line.item.pk %}" class="co-inline-form">{% csrf_token %}<input type="hidden" name="accion" value="tomar"><input type="hidden" name="volver" value="pendientes"><button class="button secondary" type="submit" aria-label="Tomarla: {{ line.number }}">Tomarla</button></form>{% endif %}{% endif %}</td>{% endif %}
      </tr>
    {% endfor %}
    </tbody>
  </table>
</div>
```

`server/suno/core/templates/suno/correspondence/followup.html`: la frase de la cabecera pasa a «Las respuestas y los entregables que vencen o ya vencieron en las obras que ves, al {{ today|date:"d/m/Y" }}.» Lo demás no cambia.

`server/suno/core/templates/suno/correspondence/followup_list.html`:
- Antes del `<label>Estado`, un filtro nuevo:

```html
    <label>Clase <select name="clase"><option value="">Respuestas y entregables</option>{% for value, label in classes.items %}<option value="{{ value }}" {% if value == filters.kind %}selected{% endif %}>{{ label }}</option>{% endfor %}</select></label>
```

- El `include` de la tabla lleva `caption="Pendientes de todas las obras"`.
- La paginación pasa a:

```html
  <nav class="cst-pages" aria-label="Páginas">
    {% if page.has_previous %}<a href="{% url 'correspondence_org:followup_list' %}?{{ filters.query }}&amp;pagina={{ page.previous_page_number }}">Anterior</a>{% endif %}
    <span>Página {{ page.number }} de {{ page.paginator.num_pages }} · {{ page.paginator.count }} pendiente{{ page.paginator.count|pluralize }}</span>
    {% if page.has_next %}<a href="{% url 'correspondence_org:followup_list' %}?{{ filters.query }}&amp;pagina={{ page.next_page_number }}">Siguiente</a>{% endif %}
  </nav>
  {% else %}<p class="pj-empty">No hay pendientes con estos filtros.</p>{% endif %}
```

El select "Sentido" no cambia: ahora `directions` trae "Debemos" y "Nos deben".

- [ ] **Step 7: Correr las pruebas**

Run: `RUN suno/correspondence/tests/test_deliverable_followup_views.py suno/correspondence/tests/test_followup_views.py suno/correspondence/tests/test_followup_project_views.py suno/correspondence/tests/test_followup_project_roles.py suno/correspondence/tests/test_followup_review.py suno/core/tests/test_templates_csrf.py`
Expected: PASS. Si una prueba de C4a buscaba el texto `Radicado</th>` o `Comunicaciones de todas las obras`, cambiarla al texto nuevo y anotarla en el informe.

- [ ] **Step 8: LINT y commit**

```bash
git add server/suno/correspondence/deliverable_rules.py server/suno/correspondence/followup_views.py server/suno/correspondence/export.py server/suno/core/templates/suno/correspondence server/suno/correspondence/tests/test_deliverable_followup_views.py server/suno/correspondence/tests/test_followup_views.py
git commit -m "feat(correspondencia): Mis pendientes, la lista de las obras y su Excel con entregables

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 16: Roles distintos por obra (#222)

Spec §2 (permisos) y prueba 7, con ⚑D2 y ⚑D18. El mundo: el Colaborador pasa a Gestor en `project` (A) y sigue de Colaborador en `other_project` (B), como en `test_followup_project_roles` de C4a.

**Files:**
- Test: `server/suno/correspondence/tests/test_deliverable_project_roles.py`

- [ ] **Step 1: Escribir las pruebas**

`server/suno/correspondence/tests/test_deliverable_project_roles.py`:

```python
"""Correspondencia C4b con los roles por proyecto de #222 (ADR-0047): Gestor en A y
Colaborador en B. Lo que depende del rol sigue al rol de cada obra, también para los
entregables, en "Mis pendientes" y en el contador."""

from __future__ import annotations

import itertools
import unittest
from datetime import date

from suno.core import policies
from suno.core.models import DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.followup_queries import followup_summary, urgent_count
from suno.correspondence.followup_rules import ESCALATED, OWED, UNASSIGNED, FollowupSettings

from .deliverable_factories import item
from .factories import TODAY
from .test_deliverable_followup import DeliverableRuleCase, label
from .test_followup_project_roles import MixedCase, mixed
from .test_followup_queries import DATES

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LATE = date(2026, 3, 16)  # 4 días hábiles de atraso: escala


@skip_without_db
class DeliverablePolicyTests(MixedCase):
    def test_the_role_of_each_project(self) -> None:
        ctx, a, b = self.ctx, self.a, self.b
        self.assertTrue(policies.can_manage_deliverables(ctx, a))
        self.assertFalse(policies.can_manage_deliverables(ctx, b))
        for site in (a, b):
            self.assertTrue(policies.can_create_deliverable(ctx, site))
            self.assertTrue(policies.can_update_deliverable(ctx, site))


@skip_without_db
class DeliverableSectionTests(MixedCase):
    def test_escalated_and_unassigned_follow_the_project_role(self) -> None:
        w = self.w
        item(w, LATE, assignee=w.viewer, title="escala en A")
        item(w, LATE, assignee=w.viewer, title="no escala en B", project=self.b)
        item(w, TODAY, title="libre en A")
        item(w, TODAY, title="libre en B", project=self.b)
        item(w, LATE, direction="IN", title="nos deben en A")
        item(w, LATE, direction="IN", title="nos deben en B", project=self.b)
        found = {
            s.code: [label(row) for row in s.rows] for s in followup_summary(self.ctx, TODAY).sections
        }
        self.assertEqual(found[ESCALATED], ["escala en A"])
        self.assertEqual(found[UNASSIGNED], ["libre en A", "libre en B"])
        self.assertEqual(found[OWED], ["nos deben en A"])
        self.assertEqual(urgent_count(self.ctx, TODAY), 1)


@skip_without_db
class DeliverableSameRuleMixedTests(DeliverableRuleCase):
    """La regla en SQL sigue igual a la pura cuando el rol cambia de una obra a otra."""

    def test_sql_matches_with_mixed_roles(self) -> None:
        mixed(self.w)
        w = self.w
        for project, direction, assignee, due in itertools.product(
            (w.project, w.other_project), ("OUT", "IN"), (None, w.admin, w.contributor, w.viewer),
            DATES,
        ):  # fmt: skip
            item(w, due, direction=direction, assignee=assignee, project=project)
        self.check(FollowupSettings())


@skip_without_db
class DeliverableActionTests(MixedCase):
    def test_reschedule_only_where_manager(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        for site, expected in ((self.a, 302), (self.b, 403)):
            with self.subTest(project=site.name):
                found = item(w, date(2026, 4, 6), project=site)
                root = f"/plataforma/proyectos/{site.pk}/correspondencia/entregables/{found.pk}/"
                response = self.client.post(root + "reprogramar/", {
                    "new_due_on": "2026-04-10", "reason": "La interventoría amplió el plazo.",
                    "shown_due": "2026-04-06",
                })  # fmt: skip
                self.assertEqual(response.status_code, expected)
                self.assertEqual(
                    "Reprogramar</button>" in self.client.get(root).content.decode(),
                    expected == 302,
                )

    def test_series_only_where_manager(self) -> None:
        w = self.w
        self.client.force_login(w.contributor)
        for site, expected in ((self.a, 200), (self.b, 403)):
            series = DeliverableSeries.objects.create(
                org=w.org, project=site, title="Informe", direction="OUT",
                counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
                start_on=date(2026, 4, 6), count=1, created_by=w.admin,
            )  # fmt: skip
            url = f"/plataforma/proyectos/{site.pk}/correspondencia/entregables/series/{series.pk}/editar/"
            with self.subTest(project=site.name):
                self.assertEqual(self.client.get(url).status_code, expected)
```



Las clases de C4a se importan sin ser subclases directas de `TestCase` que pytest recoja dos veces:
- `MixedCase` (sin pruebas propias);
- `mixed`;
- `DeliverableRuleCase` (sin pruebas propias).

- [ ] **Step 2: Correrlas**

Run: `RUN suno/correspondence/tests/test_deliverable_project_roles.py`
Expected: PASS. Si `test_sql_matches_with_mixed_roles` encuentra una diferencia, el error está en `deliverable_section_filters`: `_within` tiene que usar `project_id`, y el `Deliverable` lo tiene. No en la prueba.

- [ ] **Step 3: LINT y commit**

```bash
git add server/suno/correspondence/tests/test_deliverable_project_roles.py
git commit -m "test(correspondencia): entregables con un rol distinto en cada obra

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 17: Rendimiento con 5000 comunicaciones y 5000 entregables

Spec §4.9; riesgo 7; ⚑D32. Se reemplaza la prueba de carga de C4a: ahora carga las dos clases y comprueba lo mismo, con los límites de la spec y la holgura del CI.

**Files:**
- Modify: `server/suno/correspondence/tests/test_followup_performance.py` (se reemplaza completa)

- [ ] **Step 1: Escribir la prueba**

`server/suno/correspondence/tests/test_followup_performance.py`:

```python
"""Carga de "Mis pendientes" (correspondencia C4a, spec 6.11; C4b, spec 4.9): 5000
comunicaciones y 5000 entregables abiertos en 20 obras, en menos de 1 s (2 s con `CI=true`), y
el contador del menú en menos de 0,1 s (0,2 s), con las mismas consultas que con unas pocas; la
mejor de 3 tras una de calentamiento, como `cashflow/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import itertools
import unittest
from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.core.models import Communication, Deliverable, Project
from suno.core.navigation import platform_navigation
from suno.core.models import DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .deliverable_factories import item
from .factories import TODAY, CorrWorld, corr_world
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LIMIT_SECONDS = 2.0 if os.environ.get("CI") == "true" else 1.0
COUNTER_LIMIT_SECONDS = 0.2 if os.environ.get("CI") == "true" else 0.1
MEASUREMENTS = 3
TOTAL = 5000
PAGE = "/plataforma/correspondencia/pendientes/"
TABLES = (
    "communication", "communication_response", "deliverable", "deliverable_submission",
    "section_grant", "section_project_scope", "membership", "app_user", "project",
)  # fmt: skip


@skip_without_db
class FollowupLoadTests(TestCase):
    world: CorrWorld

    @classmethod
    def setUpTestData(cls) -> None:
        w = cls.world = corr_world("Carga del seguimiento")
        projects = [
            Project.objects.create(org=w.org, name=f"Obra {n}", created_by=w.admin)
            for n in range(20)
        ]
        people = (w.admin, w.contributor, w.viewer, None)
        # Fechas desde 60 días antes hasta 39 después de hoy; una de cada cinco, en el otro
        # sentido. El ciclo de personas (4) y el de sentidos (5) son primos entre sí, y el bloque
        # de 20 recorre las obras: todas las secciones salen con filas de las dos clases.
        Communication.objects.bulk_create(
            [
                comm(
                    w,
                    TODAY + timedelta(days=(n // 20) % 100 - 60),
                    direction="OUT" if n % 5 == 0 else "IN",
                    assignee=people[n % 4],
                    project=projects[(n // 4) % 20],
                    save=False,
                )
                for n in range(TOTAL)
            ],
            batch_size=1000,
        )
        Deliverable.objects.bulk_create(
            [
                item(
                    w,
                    TODAY + timedelta(days=(n // 20) % 100 - 60),
                    direction="IN" if n % 5 == 0 else "OUT",
                    assignee=people[n % 4],
                    project=projects[(n // 4) % 20],
                    save=False,
                )
                for n in range(TOTAL)
            ],
            batch_size=1000,
        )
        # Lo cargado en la transacción de la prueba no tiene estadísticas (issue #170).
        with connection.cursor() as cursor:
            for table in TABLES:
                cursor.execute(f"ANALYZE {table}")

    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client.force_login(self.world.admin)

    def best(self, action: object) -> float:
        action()  # type: ignore[operator]  # calienta
        timings = []
        for _ in range(MEASUREMENTS):
            started = time.perf_counter()
            action()  # type: ignore[operator]
            timings.append(time.perf_counter() - started)
        return min(timings)

    def test_page_and_counter_with_5000_and_5000(self) -> None:
        with CaptureQueriesContext(connection) as many:
            page = self.client.get(PAGE)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(len(page.context["sections"]), 6)
        kinds = {line.is_deliverable for _section, rows in page.context["sections"] for line in rows}
        self.assertEqual(kinds, {True, False})
        best = self.best(lambda: self.client.get(PAGE))
        ctx = self.world.ctx()
        counter = self.best(lambda: platform_navigation(ctx))
        print(f"\nMis pendientes, {TOTAL} + {TOTAL}: {best:.3f} s; contador del menú: {counter:.3f} s")
        self.assertLess(best, LIMIT_SECONDS)
        self.assertLess(counter, COUNTER_LIMIT_SECONDS)
        # Con unas pocas de cada clase en las mismas seis secciones, las mismas consultas.
        kept_comms, kept_items = set(), set()
        for _section, rows in page.context["sections"]:
            for line in [r for r in rows if not r.is_deliverable][:2]:
                kept_comms.add(line.item.pk)
            for line in [r for r in rows if r.is_deliverable][:2]:
                kept_items.add(line.item.pk)
        Communication.objects.exclude(pk__in=kept_comms).delete()
        Deliverable.objects.exclude(pk__in=kept_items).delete()
        with CaptureQueriesContext(connection) as few:
            page = self.client.get(PAGE)
        self.assertEqual(len(page.context["sections"]), 6)
        self.assertEqual(len(many), len(few))
```

- [ ] **Step 2: Correrla**

Run: `RUN suno/correspondence/tests/test_followup_performance.py -s`
Expected: PASS y los dos tiempos impresos (anotarlos para la Task 20).

Si no pasa, mirar primero el plan, no subir el límite:
- `EXPLAIN (ANALYZE, BUFFERS)` de la agregada de entregables de `followup_summary` y del contador;
- lo caro debería ser `assignable_q`, que solo se evalúa en "Sin responsable", "Escaladas" y "Nos deben";
- el índice `deliverable_open_due_idx` tiene que aparecer en el `NOT EXISTS` de las entregas.

Si en alguna sección quedan menos de dos filas de una clase con las pocas, las consultas siguen siendo las mismas: la de esa clase solo se omite cuando su total es 0.

- [ ] **Step 3: LINT y commit**

```bash
git add server/suno/correspondence/tests/test_followup_performance.py
git commit -m "test(correspondencia): carga de Mis pendientes y del contador con 5000 y 5000

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 18: Verificación completa

**Files:** ninguno (salvo correcciones).

- [ ] **Step 1: Suite completa**

Run: `RUN 2>&1 | tail -5`
Expected: todo verde. Anotar el número de pruebas y la duración.

- [ ] **Step 2: Estáticos y correos**

```bash
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check . && mypy . --config-file pyproject.toml && python manage.py makemigrations --check --dry-run && bandit -q -r suno config -x '*/tests/*,*/migrations/*'"
git grep -nE "send_mail|EmailMessage\(|smtplib" -- 'server/suno/correspondence/*.py' ':!server/suno/correspondence/tests'
git grep -nE "Model\.objects|\.objects\." -- 'server/suno/correspondence/deliverable*.py'
git grep -n "assert " -- 'server/suno/correspondence/deliverable*.py'
```

Expected:
- los estáticos, limpios;
- los tres `git grep`, vacíos. SUNO no envía correos, la producción usa `scoped_qs` y no hay `assert`.

- [ ] **Step 3: La migración es reversible**

```bash
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate --noinput && python manage.py migrate core 0041 --noinput && python manage.py migrate core --noinput && python manage.py showmigrations core | tail -3"
```

Expected: `Unapplying core.0042_correspondence_deliverables... OK`, luego `Applying core.0042_correspondence_deliverables... OK` y `[X] 0042_correspondence_deliverables`.

- [ ] **Step 4: Commit** solo si hubo correcciones (`fix(correspondencia): …`, con la línea `Co-Authored-By`).

---

### Task 19: Revisión visual a 1440 y 390 px, teclado y recorridos de uso

Spec §4.10 y condición del usuario. Se recorren de verdad R1 a R5 y se cuentan los clics.

**Files:** ninguno (salvo correcciones de plantilla o CSS).

- [ ] **Step 1: Levantar la app con datos** (como en C4a)

```bash
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); [Membership.objects.create(org=org, user=AppUser.objects.create_user(username=n, email=n + '@example.com', password='Revision-visual-2026', org=org), role=Role.ADMIN) for n in ('admin-demo', 'gestora-demo')]\" && python manage.py seed_correspondence_demo --org-name 'SUNO Demo'"
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-c4b-web --network suno-c4b-net -p 8000:8000 -v "$(cd server && pwd -W):/app" -v suno-c4b-db-venv:/venv -w /app -e POSTGRES_HOST=suno-c4b-db -e POSTGRES_PASSWORD=test -e STORAGE_BACKEND=localfs -e STORAGE_LOCAL_ROOT=/tmp/suno-blobs -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo`. Los entregables se crean a mano en el recorrido, sin semilla nueva: así se prueba el camino real.

- [ ] **Step 2: Los recorridos (anotar clics y campos de cada uno)**

1. **R1:** obra → "Entregables" → "Nuevo entregable" → solo "Qué hay que entregar" y "Fecha de entrega" (la contraparte ya viene si hubo uno antes) → "Guardar". Expected: 3 clics y 2 o 3 campos.
2. **R2:** detalle de una entrante con fecha límite → "Crear entregable" → revisar → "Guardar". Expected: 2 clics; el formulario viene lleno y dice "Pedido en …".
3. **R3, camino A:** radicar una saliente → en su detalle, "Es la entrega de" → elegir → "Marcar como entregado". **Camino B:** en el entregable, escribir dos letras del radicado y elegir la sugerencia del navegador → "Ligar entrega". Expected: 1 elección y 1 clic; el estado pasa a "Entregado a tiempo".
4. **R4:** contador del menú → "Mis pendientes" (aparecen las dos clases con "Clase") y, en la obra, "Entregables" (ya filtrada en "Abiertos") → "Calendario" ("+N más" con 5 en un día).
5. **R5:** "Nueva serie" → 5 campos → "Ver fechas" → "Crear las N entregas".

Si alguno pide más clics o campos de los esperados, corregirlo (plantilla o valor por defecto) y anotarlo. Si la corrección cambia una decisión ⚑, avisar al controlador.

- [ ] **Step 3: Revisar cada página a 1440 px y a 390 px**

A 390 px, dentro de un iframe si el navegador no baja de 496 px.

- Entregables (lista):
  - los filtros y "Más filtros" plegado;
  - la tabla como fichas a 390 px;
  - los botones "Nuevo entregable" y "Nueva serie" sin salirse.
- Calendario:
  - a 1440 px, los 7 días sin desbordar el panel (se desplaza dentro de `pj-scroll` si hace falta);
  - a 390 px, la lista por día;
  - "+N más" y el día de hoy marcado con algo más que el color: el texto "(hoy)" para lectores.
- Nuevo entregable, desde un oficio y editar:
  - "Más opciones" plegado y abierto;
  - los errores junto al campo;
  - el formulario viejo (abrir dos pestañas, guardar en una y luego en la otra).
- Detalle:
  - entregas con su `datalist`;
  - "Desligar" plegado;
  - "Acciones" con "Reprogramar", "Cerrar sin entrega" y "Anular" plegados;
  - el aviso de la tarea.
- Nueva serie:
  - la vista previa con el aviso de tope;
  - el detalle de la serie, editarla y cancelarla.
- Comunicación: la sección "Entregables".
- "Mis pendientes" y la lista de todas las obras:
  - la columna "Clase";
  - "Tomarlo" y "Tomarla";
  - el filtro "Clase".

**Teclado:** recorrer con Tab cada formulario, abrir `<details>` con Enter o espacio, y comprobar que el foco se vea siempre.

Expected:
- nada se sale del ancho a 390 px salvo las tablas, que se desplazan;
- foco visible;
- el semáforo se entiende sin el color.

Las correcciones van en las plantillas o en `projects.css`; si se tocó el CSS, subir su `?v=`.

- [ ] **Step 4: Apagar y commit** solo si hubo correcciones (`fix(correspondencia): …`)

```bash
docker stop suno-c4b-web
```

---
### Task 20: Documentación

La regla del repo pide, por pieza: C4 y stack, ADR y bugs vía issues. Todos los textos van en español. **En esta tarea no se crean ni se cierran issues en GitHub:** quedan los textos listos para el controlador.

**Files:**
- Create: `docs/adr/0049-entregables-de-correspondencia.md`, `plans/2026-12-26-correspondencia-c4b-issues.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/componentes.md`, `docs/arquitectura/flujos.md`, `docs/arquitectura/modelo-datos-correspondencia.md`, `plans/suno-progreso.md`, `plans/2026-12-26-correspondencia-c4b-entregables-design.md`, `docs/bugs/historial.md`

- [ ] **Step 1: ADR-0049**

`docs/adr/0049-entregables-de-correspondencia.md`:

```markdown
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

**3. Series materializadas.** Una serie (semanal, mensual o cada N días) crea todas sus ocurrencias de una vez, hasta 60 y antes de 24 meses, corridas al día hábil con los festivos de C1. Editar la serie recicla solo las ocurrencias libres: futuras, sin cambios a mano, sin entregas y sin cerrar. Las demás no se tocan y se dice cuántas son.

**4. El cronograma de obra solo informa.** La tarea ligada muestra su fin y avisa si el entregable vence después o si la tarea se retiró. Nunca mueve la fecha.

**5. Una sola regla de seguimiento.** "Mis pendientes", el contador y la lista de todas las obras suman los entregables con la regla de C4a (`followup_rules.section_of`). Un entregable que debemos se sigue como una entrante; en SQL, `followup_queries._Kind` cambia la columna de fecha y el sentido. El contador sigue siendo una consulta: los entregables entran como `COUNT(*)` de una subconsulta. La lista mezclada se pagina con un `UNION ALL` de llaves.

**6. La matriz de permisos no cambia.** Crear y ligar es `create` (Gestor y Colaborador); editar, `update`; reprogramar, cerrar sin entrega, anular, desligar y las series, `schedule` (solo el Gestor). Todo con el rol de cada obra (ADR-0047).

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
```

En `docs/adr/README.md`, como última fila de la tabla:

```markdown
| [0049](0049-entregables-de-correspondencia.md) | Entregables de la obra, cumplidos siempre con un radicado | Aceptada |
```

- [ ] **Step 2: Arquitectura**

- `docs/arquitectura/componentes.md`, al final de "Módulo de correspondencia":

```markdown
**Entregables (C4b, [ADR-0049](../adr/0049-entregables-de-correspondencia.md)).**
- `deliverable_rules.py` (puro): estado, sentido para el seguimiento y fechas de las series.
- `deliverables.py`: crear (también desde un oficio), editar, reprogramar, responsable, entregas, cerrar y anular.
- `deliverable_series.py`: vista previa, crear, editar y cancelar series.
- `deliverable_queries.py`: estado en SQL, abiertos, lista y lecturas del detalle.
- `deliverable_calendar.py`: el mes de la obra.
- `deliverable_forms.py` y `deliverable_views.py`: la web.

`followup_queries` suma los entregables a "Mis pendientes", al contador y a la lista de todas las obras. Importa `deliverable_queries`, que no importa servicios; así `core.navigation` no arrastra ningún servicio.
```

- `docs/arquitectura/flujos.md`, al final:

````markdown
## Entregables (C4b)

```mermaid
flowchart LR
    C[Contrato] -->|Nuevo entregable o serie| E[Entregable abierto]
    O[Oficio radicado] -->|Crear entregable| E
    E --> P[Mis pendientes y contador]
    E --> K[Calendario de la obra]
    R[Radicar la entrega] -->|Es la entrega de| D[Entregado a tiempo o tarde]
    E -->|Radicado de la entrega| D
    D -->|se anula la comunicación| E
    E -->|Gestor| X[Reprogramar, cerrar sin entrega o anular]
    T[Tarea del cronograma] -.->|solo avisa| E
```

Todo se calcula al abrir la página, con la fecha local de `America/Bogota`. No hay tarea periódica ni correo.
````

- `docs/arquitectura/modelo-datos-correspondencia.md`: en el título, "(piezas C1 a C4a)" pasa a "(piezas C1 a C4b)". Al final:

```markdown
## Pieza C4b: entregables

| Tabla | Campos |
|---|---|
| `deliverable` | `project_id`, `code` (`ENT-NNNN`), `title`, `description`, `origin` (`contract`/`request`), `source_communication_id`, `direction` (`OUT` debemos / `IN` nos deben), `counterpart_entity_id`, `expected_type_id`, `contract_reference`, `assignee_id`, `assigned_at`, `due_on`, `baseline_due_on`, `task_id`, `series_id`, `detached`, `waived_*`, `voided_*`, autoría |
| `deliverable_submission` | `deliverable_id`, `communication_id`, `linked_by_id`, `linked_at` |
| `deliverable_series` | La plantilla (como el entregable), `frequency`, `interval`, `day_of_month`, `weekday`, `start_on`, `end_on` o `count`, `business_day_adjust`, `cancelled_*`, autoría |
| `deliverable_counter` | `project_id` (único), `last_number` |

**Invariantes en la BD:**
- `UNIQUE (project, code)` y `UNIQUE (deliverable, communication)`;
- el origen `request` va si y solo si hay comunicación de origen;
- `due_on <= baseline_due_on + 3653 días`;
- un entregable no está a la vez cerrado sin entrega y anulado;
- motivos de 10 o más caracteres;
- en la serie: fin o número de entregas (uno de los dos), rangos de `interval`, el día del mes solo en la mensual y el de la semana solo en la semanal.

**Invariantes del servicio:**
- la entrega es de la misma obra, sin anular y del sentido que cumple;
- el responsable puede ver la obra;
- la tarea es de la obra.

**Estado derivado:** anulado, cerrado sin entrega, entregado a tiempo o tarde (primera entrega no anulada, por `received_on`), vencido o pendiente.

Índice parcial `deliverable_open_due_idx (project, due_on)` sobre los abiertos. Migración `0042_correspondence_deliverables`; al revertirla se borran las cuatro tablas.
```

- [ ] **Step 3: Issues**

`plans/2026-12-26-correspondencia-c4b-issues.md`:

```markdown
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

### 4. Correspondencia: reprogramar es solo del Gestor

**Qué pasa.** El Colaborador no puede mover una fecha, ni siquiera de lo suyo.
**Por qué se dejó así.** Spec 2: la fecha es un compromiso con la contraparte.
**Cómo se nota.** El Colaborador le pide al Gestor el cambio.
**Qué haría falta.** Si molesta en el uso diario, dejarlo reprogramar lo suyo con motivo.

### 5. Correspondencia: volver a una versión anterior a la 0042 borra los entregables

**Qué pasa.** Revertir la migración borra las cuatro tablas.
**Por qué se dejó así.** Son tablas nuevas; la versión anterior no las usa.
**Cómo se nota.** Solo en una marcha atrás de la base de datos.
**Qué haría falta.** Desplegar la versión anterior **sin** revertir la migración (es compatible).
```

- [ ] **Step 4: Spec, progreso e historial**

- **En la spec**, al final, un anexo `## Anexo: decisiones del plan`:
  - la tabla ⚑D1–⚑D32 resumida a "Tema | Decisión", **tal como quedó** al implementar;
  - con las que simplifican o corrigen la spec resaltadas (D3, D4, D5, D7, D13, D25 y D28);
  - con la sección "Recorridos de uso" resumida, con los clics que se contaron en la Task 19.
- **En `plans/suno-progreso.md`:**
  - la línea "Última actualización";
  - una sección `## Correspondencia — Pieza C4b (cronograma de entregables), servidor — <fecha>`, antes de la de C4a, con:
    - la rama;
    - los enlaces a la spec, el plan y el ADR-0049;
    - qué quedó hecho;
    - los números de la suite (Task 18) y los tiempos de la Task 17;
    - las limitaciones, con el enlace al archivo de issues.
- **En `docs/bugs/historial.md`, sección 2:** la fila **65** (la 64 es de C4a), cuando la revisión de código del PR encuentre defectos. Va con:
  - la fecha y el PR;
  - "Correspondencia / entregables";
  - los defectos con su commit;
  - las pruebas de regresión.

  Subir también el total de grupos de revisión al pie: hoy dice 15 y pasaría a 16. Si todavía no hay revisión, se deja para la ronda de correcciones y se anota en el informe.

- [ ] **Step 5: Comprobar los enlaces y commit**

```bash
grep -rn "0049" docs/adr/README.md docs/arquitectura plans/2026-12-26-correspondencia-c4b-issues.md | head
git add docs plans
git commit -m "docs(correspondencia): ADR-0049, arquitectura, issues y progreso de los entregables

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
SUNO_TEST_DB=suno-c4b-db SUNO_TEST_NET=suno-c4b-net bash infra/scripts/test_docker.sh --down
```

---

## Autorrevisión del plan (hecha al escribirlo)

**Cobertura de la spec:**

| Spec | Tareas |
|---|---|
| Decisión 1 (sin correos) | 18 (`git grep`), 20 (ADR) |
| Decisión 2 y §1.1 (entregable, contractual o desde un oficio) | 2, 5, 12, 14 |
| Decisión 3 y §1.3 (series) | 1, 2, 7, 13 |
| Decisión 4 (tarea del cronograma) | 5 (validación), 8 (lista y avisos), 12 (detalle) |
| Decisión 5 (registro, calendario, Mis pendientes, contador) | 8, 9, 11, 15 |
| Decisión 6 y §2, permisos | 3, 5, 12, 13, 16 |
| §1.2 entregas | 6, 12, 14 |
| §1.4 estado | 1, 6 |
| §2 servicios | 5, 6, 7 |
| §3.1 a §3.8 vistas | 11, 12, 13, 14, 15 (+ 9 para las consultas) |
| §4.1 a §4.10 pruebas | 2, 5 (concurrencia), 6, 7, 8, 9, 16, 17, 19 |
| §5 documentación | 20 |
| Condición del usuario | "Recorridos de uso", ⚑D3 a ⚑D7, D13, D25 y D28; 10 (formularios); 19 (recorridos medidos) |

**Lo que el plan corrige o cambia de la spec (para avisar al usuario):**
- ⚑D4: el origen no se elige.
- ⚑D13: las series son siempre contractuales, sin `origin` propio; el día del mes sale de la primera fecha; el número de entregas va de 1 a 60.
- ⚑D16: la serie gana `cancelled_*`.
- ⚑D20: el contador es "la consulta de las comunicaciones + una subconsulta de entregables", no una subconsulta por clase en una consulta vacía.
- ⚑D22: el filtro "Sentido" de la lista de todas las obras pasa a "Debemos / Nos deben".
- ⚑D23: el Excel de pendientes cambia `radicado` por `numero` y agrega `clase`.
- ⚑D28: la contraparte se puede editar.
- ⚑D7: se agrega "Es la entrega de" en la comunicación.

**Riesgos que quedan para la ejecución:**
1. El código no se ensambló ni se corrió contra el repositorio al escribir el plan. Solo se comprobaron en Docker cuatro piezas: el contador con `SubqueryCount`, el `UNION ALL` paginado, el `CHECK` de 3653 días y las fechas de `series_dates`. Lo menos seguro son los textos exactos de las plantillas en las pruebas de vistas (Tasks 11 a 15) y los tiempos de la Task 17.
2. La Task 9 reemplaza `followup_queries.py` completo. Las condiciones de las comunicaciones son las mismas, pero cualquier diferencia se ve en las pruebas de C4a: correrlas todas antes del commit.
3. `views._context` y `projects.views._render` se importan desde `deliverable_views` (como hace C4a con `org_views._ctx`): si cambian de nombre, se rompe.
4. Pruebas de C1 a C4a que cuentan consultas del detalle de una comunicación, o que buscan textos viejos de la lista de pendientes ("comunicaciones" en la paginación, "Radicado" en la tabla), cambian. Las conocidas están en la Task 15; las demás saldrán en la Task 18.
5. La vista previa de la serie y el `nonce` dependen de que los ocultos lleguen en el segundo envío. Lo prueba la Task 13, pero un navegador que no reenvíe un `<input type="hidden">` vacío fallaría con un mensaje, no con un 500.

**Consistencia de nombres:**
- `due_on` / `baseline_due_on` (modelo) frente a `response_due_on` (comunicación), unidos en `_Kind.due` y `pending_key`.
- `direction` `OUT`/`IN` (modelo) frente a "Lo entregamos nosotros" y "Nos lo entregan" (etiquetas) y a "Debemos entregar" y "Nos deben entregar" (obligación).
- `fu_assignee` (anotación de C4a, también en entregables) y `state` (anotación en las dos clases).
- `deliverable_*` (rutas y vistas) frente a `create_deliverable`, `link_submission`, etc. (servicios).
- `SeriesData` (dato) frente a `DeliverableSeries` (tabla) y `SeriesRule` (regla pura).
- `PendingLine` (fila de la web) frente a `FollowupSection.rows` (modelos).
