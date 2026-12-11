# Progreso de ejecución — SUNO

**Seguimiento de**: [visitacampo-construccion.md](visitacampo-construccion.md)
**Última actualización**: 2026-12-09 (correspondencia, pieza C1: registro de comunicaciones y directorio, servidor. Anterior, 2026-12-09: módulo de costos, pieza 7b: flujo de caja proyectado por obra, servidor, con la ronda de correcciones. Anterior, 2026-12-04: pieza 7a, cierre mensual por obra y EAC por método. Anterior, 2026-11-24: deuda menor: #86, #92, #88, #89, #103, #106 y #107. Anterior, 2026-11-23: módulo de costos, pieza 6d: tareo y conciliación de nómina, servidor, con las correcciones de la revisión de código. Anterior: pieza 6c, materiales, bodegas y cortes de consumos; pieza 6b, subcontratos y destajos; pieza 6a, libro de costos y control de costo; pieza 5, control con valor ganado; pieza 4b, cantidades en la app; renombre a SUNO y registros; ver «Estado al 2026-10-29» abajo)

## Correspondencia — Pieza C1 (registro y directorio), servidor — 2026-12-09

**Rama**: `feat/correspondencia-registro` (sin push; el PR lo abre el controlador). Plan: [2026-12-09-correspondencia-c1-registro-plan.md](2026-12-09-correspondencia-c1-registro-plan.md). Spec: [2026-12-09-correspondencia-c1-registro-design.md](2026-12-09-correspondencia-c1-registro-design.md) (con el anexo «Decisiones del plan», D1–D27 tal como quedaron). ADR-0044. Primer módulo de Correspondencia (C1 → C2 IMAP → C3 Microsoft 365 → C4 entregables); la app no cambia.

**Qué entra** (tareas 0–19, un commit por tarea): (1) festivos de Colombia (`18e37d1`); (2) fecha límite en días hábiles o calendario y precedencia de plazos (`94c484f`); (3) estado derivado (`4273087`); (4) lectura de `.eml` con cuerpo en texto y adjuntos (`33c7886`); (5) sección `CORRESPONDENCE` en la matriz, once políticas y códigos de auditoría (`b8b2904`); (6) modelos, migración `0035_correspondence` (11 tablas, `Project.correspondence_prefix`, `Blob.mime` con `application/octet-stream`), tipos por defecto y acceso de la administración (`3f97066`); (7) directorio con coincidencias por correo y dominio (`f3afdf0`); (8) tipos, plazos de la obra, prefijo y plazo que aplica (`8d66647`); (9) soportes en dos pasos con token firmado (`ae17f4f`); (10) radicar (`64327c1`); (11) concurrencia del radicado (`ad15904`); (12) ligar, desligar, cerrar, anular y original tardío (`088eae7`); (13) estado en SQL, registro, tablero, entidad e historial (`6015747`); (14) pestaña de la obra con tablero, registro y Excel (`c6d1637`); (15) detalle y edición (`7beac8f`); (16) nueva comunicación (`9194939`); (17) configuración de la obra (`f40e615`); (18) directorio y tipos en la web, «Correspondencia» en la barra lateral (`964cc27`); (19) `seed_correspondence_demo` (`6a6e2cb`); (20) bandit (`60b3fca`), revisión visual (`ef5c6bb`) y documentación.

**Correcciones al plan durante la ejecución**: la prueba de concurrencia (Task 11) **no** falla al quitar `lock_project` de `register_communication`, como decía el plan: el `get_or_create` del contador con `select_for_update` ya serializa el consecutivo (el segundo `INSERT` choca, Django reintenta el `get` y espera el bloqueo). El bloqueo del proyecto se mantiene por el orden de ADR-0035 y por el prefijo; la prueba sigue cubriendo que no se repiten números. Bandit marcó B105 (falso positivo) en la sal del token y en un mensaje de `files.py`: `# nosec B105` con su razón. Revisión visual: a 390 px las tarjetas del tablero pasan a una columna y la tabla de plazos de la obra se apila por tipo (antes el formulario en línea quedaba fuera de la pantalla y estiraba las filas); el «Sentido» (radios) quedaba con los botones lejos de su texto; las etiquetas de los formularios estiraban los `select` y dejaban huecos (ahora se alinean abajo). `projects.css` queda en `?v=20261209-corresp-v2`. La línea base completa de la Task 0 no llegó a correr limpia (se mezcló con los primeros archivos nuevos); la de lint dio solo `healthcheck.py` en `ruff format --check`, como en la 7b.

**Verificación real**: suite completa en Docker **2917 passed** (+3181 subtests), **sin fallas**, 17 min. `ruff check`, `mypy` (627 archivos), `makemigrations --check` y `bandit -r suno config -x '*/tests/*,*/migrations/*'` limpios; `ruff format --check` solo marca `healthcheck.py` (ajeno). Migración `0035` hacia atrás (a `0034`) y adelante sin errores. **Revisión visual** a 1440 y 390 px con Playwright sobre `seed_control_demo` + `seed_correspondence_demo` (tablero, filtro por estado, nueva en blanco y con un `.eml` prellenado, configuración con prefijo fijo y plazos, doce detalles en todos los estados, edición, directorio, ficha de entidad, formularios de entidad, contacto y tipo, tipos): ningún elemento se sale del ancho; las tablas largas se desplazan dentro de `pj-scroll`.

**Correcciones de la revisión de código** (2026-12-11): enlace con `HTTPS://` (500 por el CHECK) (`88549fb`); `.eml` con anidamiento MIME profundo (500) (`7550653`); no se desmarca «requiere respuesta» con respuestas ligadas o cerrada sin respuesta (`a464ff6`); recalcular con una fecha extrema (500) (`0ddba1d`); la auditoría de la edición registra los destinatarios (`a87ec3d`); `security.purge_logs` borra los `nonce` gastados de más de un día (`ff432df`); prefijo sin guion en los extremos, fecha del documento no futura y sin plazo de obra para un tipo inactivo (`bb75d3d`); la casilla «requiere respuesta» cambiada antes de la primera propuesta se respeta (`d3b37bf`); la reversa de la 0035 fallaba con accesos a la sección (`711ea90`); pruebas de IDOR, bordes del estado y doble envío (`3a2a277`). Grupo de revisión en `docs/bugs/historial.md`, fila **55**.

**Limitaciones** (borradores para crear a mano con `known-issue`, en [2026-12-09-correspondencia-c1-issues.md](2026-12-09-correspondencia-c1-issues.md)): sin avisos por correo hasta C4; los `.msg` no se analizan; un festivo nuevo exige un cambio de código; sin vista de la organización con todas las comunicaciones; el radicado usa el año de la radicación; lo subido y no radicado se pierde a las 24 h.

## Módulo de costos — Pieza 7b (flujo de caja proyectado por obra), servidor — 2026-12-06

**Rama**: `feat/costos-flujo` (sin push; el PR lo abre el controlador). Plan: [2026-12-05-costos-pieza7b-flujo-plan.md](2026-12-05-costos-pieza7b-flujo-plan.md). Spec: [2026-12-05-costos-pieza7b-flujo-design.md](2026-12-05-costos-pieza7b-flujo-design.md) (con el anexo «Decisiones del plan», D1–D21 tal como quedaron). ADR-0043.

**Decisión del usuario del 2026-12-06 (cambia ⚑D12)**: los materiales de bodega se pagan **al comprar**. Las compras a bodega aprobadas pagan su total en su fecha + Días de pago (la anulada resta en su fecha de anulación + Días de pago); los movimientos del libro de cortes de consumo y ajustes de inventario no generan pago; las compras directas siguen por el libro, una vez. Cuadre: Σ pagos = EAC − consumos de bodega + compras a bodega (salvo retenciones por devolver). Spec y plan actualizados antes de implementar (`09ca8bf`).

**Qué entra** (tareas 0–9, un commit por tarea): (1) `Organization.payment_days` (30 por defecto, `CHECK ≤ 180`, migración `0034`), `lock_organization` y el campo de solo lectura en el Admin (`b00b951`); (2) política `can_manage_organization`, servicio `set_payment_days` con auditoría `org.payment_days_changed` y página **Organización** (`plataforma/organizacion/`) con enlace en la barra lateral (`40daaec`); (3) `suno/cashflow/calc.py` puro: pagos esperados, ETC repartido, serie, indicadores, desviación y forma de la foto (`4508872`); (4) `TaskWindow.current_start/current_finish` y `cashflow/loader.py`: libro (sin actas, cortes ni ajustes), actas por su neto, compras a bodega, contratos y valor planeado restante con un segundo `compute` (`3c843da`); (5) la foto del cierre guarda `data.cashflow` al último día del mes con el mismo control, `CALC_VERSION 7b.1` (`81b438d`); (6) gráfica SVG pura (`cdf5935`); (7) pestaña **Flujo de caja** con cinco tarjetas, gráfica, tabla, avisos, nota y Excel auditado `cashflow.exported` (`69324db`); (8) prueba de carga (`5043f3b`); (9) compuertas (`aa3c996`), revisión visual (`ab4392a`) y documentación.

**Correcciones al plan durante la ejecución**: la prueba del acta anulada del plan ponía `status=voided` sin `voided_at`/`voided_by`/`void_note` (viola `contract_certificate_void_pair`): se llenan; las compras de prueba llevan soporte y decisión coherentes con `material_purchase_approval_ok` y el ajuste de inventario `scope="indirect"`; `str(AccessScope.ORGANIZATION)` en la prueba de la política (mypy sin plugin); la prueba de carga imprime su tiempo, como la de 7a; a 390 px las tarjetas pasan a una columna (`cf-metrics`) y la ayuda de «Días de pago» se liga al campo (`aria-describedby`). Commits en español (instrucción del controlador; el plan decía inglés). Los issues no se crean con `gh`: quedan redactados para el usuario.

**Verificación real**: suite completa en Docker **2729 passed** (+2811 subtests), **sin fallas**, 15:30 min (línea base al empezar: 2689 de las pruebas existentes, sin fallas). `ruff check`, `mypy` (585 archivos), `makemigrations --check` y `bandit -r suno config -x '*/tests/*,*/migrations/*'` (0 hallazgos) limpios; `ruff format --check` solo marca `healthcheck.py` (ajeno, ya en la línea base). Migración `0034` hacia atrás (a `0033_closing`) y adelante sin errores. **Carga** (la mejor de 3, Docker local): página «Flujo de caja» de 5000 ítems y 24 meses **0,80 s** (umbral 1 s; 2 s en CI); foto del cierre de 5000 ítems con la clave nueva 0,54 s (umbral 3 s). **Revisión visual** a 1440 y 390 px con Playwright sobre `seed_control_demo` (pestaña sin cierre y con cierres de Jun a Ago-2026, cabecera con la pestaña nueva, Organización con error, guardado y foco): sin desbordes ni etiquetas del eje x encimadas; se corrigieron las tarjetas en dos columnas a 390 px.

**Observación para el usuario** (2026-12-06): el ETC de cada mes se movía a «fin de mes + D» y, con D = 30, febrero quedaba en cero y marzo doble. **Resuelta el 2026-12-09** con «pago repartido en el mes» (ver la ronda de correcciones abajo).

**Limitaciones conocidas** (issues `known-issue` creados por el usuario, #146–#153): (1) #146: equipos propios como salida de caja; (2) #147: sin ingresos ni flujo neto; (3) #148: sin pagos reales; (4) #149: un solo «Días de pago»; (5) #150: el ETC no descuenta retención ni amortización por contrato; (6) #151: sin vista de la organización; (7) #152: la administración futura no se proyecta (⚑D11); (8) #153: el ETC no descuenta el inventario en bodega (⚑D12). Nota para la PR: «Closes #133» (pendiente de la 7a: sin flujo de caja proyectado).

**Ronda de correcciones** (2026-12-09, decisiones del usuario y revisión de código; un commit por corrección, con pruebas primero):

- **Decisión 1, «pago repartido en el mes»** (`b93105b`): el valor de cada mes del ETC se causa parejo (el mes en curso, desde mañana) y cada día se paga en su fecha + D, repartido por días entre los meses de destino (`calc.shift_by_days`); reemplaza «fin de mes + D» (con D = 30, febrero ya no queda en cero ni marzo doble: en la semilla, Feb-2027 pasa de $0 a $68,7 M). Los repartos truncan a centavos y el residuo va al mes de mayor peso, nunca negativo (**M5**). Pruebas con D = 0, 15, 30, 45 y febrero de 28 días.
- **Decisión 2, actas por neto + descuentos** (`df80d6c`): el acta y su anulación pagan bruto − amortización − retención de garantía; las retenciones de impuestos salen con el neto. La prueba del cuadre ya usa un contrato con retenciones de impuestos.
- **I2** (`9485b41`, solo pruebas): corte en el pasado para actas (posterior al corte, anulada después del corte) y contratos (aprobado después del corte), y bordes de zona horaria (03:00 UTC del 01/05 = 30/04 en Bogotá) para la anulación de una compra a bodega, la de un acta sin movimientos y la aprobación de un contrato. El comportamiento ya era el correcto.
- **M1** (`047b58b`): un contrato anulado no borra su anticipo hacia atrás: cuenta al aprobar y se resta en la fecha local de la anulación (`closed_at`) si es ≤ corte.
- **M2** (`1eb43bb`, documentación): junto a ⚑D10, la foto usa el `ends_on` vigente del contrato.
- **M3** (`a67110e`): con D = 0, la retención de un contrato terminado sigue pendiente en «Resto de este mes».
- **M4** (`9e5794f`): «Por pagar estimado» con piso 0 y nota «Descuenta reversas por …» cuando las hay.
- **M6** (`a532d0c`, pruebas): la foto del 31/03 contra hoy con meses y valores conocidos (en lugar de la ida y vuelta, que siempre daba 0); 403 del Excel sin exportar (política en falso, como en `closing` y `materials`, porque todos los roles de Costos de la matriz exportan); parte del ETC pagada en el mes en curso dentro de «Resto de este mes».
- Issues `known-issue` enlazados (#146–#153) en ADR-0043 y aquí (`e821589`); grupo de defectos de revisión en `docs/bugs/historial.md`, fila **54** (`546a56b`, `2ef8bbf`; la PR #156 usa la 51 a la 53). En la revisión visual el «%» de la desviación se partía antes del signo a 1440 px (`b2d1cbf`).

**Verificación de la ronda**: suite completa en Docker **2746 passed** (+2860 subtests), **sin fallas**, 16:15 min (con todo salvo `b2d1cbf`, que solo cambia la plantilla; su prueba pasa). `ruff check`, `mypy` (585 archivos), `makemigrations --check` y `bandit` (0 hallazgos) limpios; `ruff format --check` solo marca `healthcheck.py` (ajeno). Revisión visual de la pestaña a 1440 y 390 px sobre la semilla con cierres de Jun a Ago-2026: sin desbordes ni etiquetas encimadas; nota de reversas y desviación a la vista.

**Lo que sigue**: abrir la PR (con «Closes #133»).

## Módulo de costos — Pieza 7a (cierre mensual por obra y EAC por método), servidor — 2026-12-04

**Rama**: `feat/costos-cierre` (sin push; el PR lo abre el controlador). Plan: [2026-11-29-costos-pieza7a-cierre-plan.md](2026-11-29-costos-pieza7a-cierre-plan.md). Spec: [2026-11-29-costos-pieza7a-cierre-design.md](2026-11-29-costos-pieza7a-cierre-design.md) (con el anexo «Decisiones del plan», D1–D33 tal como quedaron). ADR-0042.

**Qué entra** (tareas 0–19, un commit por tarea más los ajustes de revisión): (1) `PeriodClose`, `PeriodSnapshot` (inmutable por disparador; solo se marca reemplazada una vez) y la tabla intermedia `PeriodSnapshotBudgetVersion` con `org_id` (también inmutable), y `CostEntry.document_date` con su check e índice parcial, en `0033_closing`; (2) guardia de fechas `closing.dates` en los nueve caminos que escriben aprobados en el libro (gasto, reversa, acta y su anulación, compra directa, corte, ajuste con faltante, tareo y reversas de materiales), con el bloqueo de la obra agregado en `costs.approve/reverse` y en `approve_certificate/void_certificate` (proyecto → contrato → acta), y una prueba `ast` que no deja entrar un camino nuevo sin registrar (métodos, `str(APPROVED)`, `update(status=…)` y querysets en variables); (3) cuatro EAC por método con rango, «indicativo» y VAC; (4) foto con obra, capítulos e ítems, valores del mes contra la foto vigente anterior y huella SHA-256; (5) validaciones antes de cerrar, cerrar/reabrir/cerrar varias con auditoría; (6) informe de excepciones (tardíos, cambios durante la reapertura, EV validado tarde y tardíos automáticos); (7) gráficas SVG y Excel de la foto y de la serie (auditados); (8) pestaña **Cierres** de la obra, vista **Cierres** de la organización y avisos en libro, formularios, actas, compras, cortes, ajustes, tareo y Control.

**Correcciones al plan durante la ejecución** (detalle en el anexo de la spec): el disparador lanza `ProgrammingError` con psycopg 3 (no `InternalError`); M2M de la foto con tabla intermedia con organización; `_listed` sin genérico (mypy sin plugin); la carrera de la Task 11 no detectaba quitar el bloqueo de `approve_certificate` (5 de 5 en verde con la mutación): se agregó una prueba determinista que sí falla sin él; `close_many` atrapa `PermissionDenied` y `Http404` por obra; piso de año 2000 en el mes de la URL (un `?mes=0001-01` daba 500); el detalle de un mes abierto lleva a «Cerrar» solo a quien puede cerrar; «Cerrar seleccionadas» con un mes inválido responde 400 sin cerrar nada; la gráfica pinta el primer mes cerrado (punto); Consulta de Costos sí exporta (la matriz le da `export`; la prueba del plan esperaba 403); varias pruebas ajustadas a los rótulos y datos reales (cierre en orden, ítems planeados); la prueba de carga marca cerrados los meses previos y planea los 5000 ítems.

**Verificación real**: suite completa en Docker **2648 passed** (+2785 subtests), **sin fallas**, 23 min (línea base al empezar: 2468). `ruff check`, `mypy` (568 archivos), `makemigrations --check`, `bandit` (0 hallazgos) y `check_naming.py concept` limpios; `ruff format --check` solo marca `healthcheck.py` (ajeno, ya estaba en la línea base). Migración `0033` hacia atrás y adelante sin errores. **Carga** (la mejor de 3, Docker local): foto de 5000 ítems 0,73 s (umbral 3 s); página «Cierres» con 24 meses 0,03 s (umbral 1 s). **Revisión visual** a 1440 y 390 px con Playwright sobre la semilla (cerrar, reabrir con motivo vacío y con motivo, versión 2, tardío aprobado después del cierre, cerrar seleccionadas, bloqueantes y avisos): se corrigieron la columna de acción de la matriz (fuera de pantalla a 1440), las etiquetas extremas del eje x, márgenes de avisos y bloqueantes, celdas que partían «Nov-2026» y estilos de controles (`11678cb`).

**Limitaciones conocidas** (issues `known-issue` creados, #130–#136): (1) S3 — #130: los costos automáticos de un mes cerrado no se corren (y los viajes valorados después del cierre no salen en el informe); (2) S4 — #131: las cantidades de campo no se bloquean; el EV validado tarde solo se informa; (3) S4 — #132: sin estado «en revisión» ni cierre definitivo; (4) S4 — #133: sin flujo de caja proyectado (7b); (5) S4 — #134: la vista de la organización calcula bloqueantes solo del mes elegido; (6) S4 — #135: sin ETC manual ni EAC ponderado; (7) S4 — #136: «del mes» por capítulo se empareja por rótulo (un segundo presupuesto entre dos cierres lo muestra todo como del mes).

**Decisión del usuario sobre ⚑D9**: «Rechazar meses previos» (no se puede cerrar un mes anterior al primer mes con actividad de la obra; implementado en `feb5344`). Menores anotados sin cambio: en Control con costo vacío la tarjeta puede anunciar el rango sin la tabla debajo; el aviso del ajuste sale aunque el faltante valga 0; en compras, cortes y ajustes (6c) el permiso se comprueba solo bajo el bloqueo.

**Correcciones de la revisión de código** (2026-12-04): crítico — **C1** la guardia trata como cerrado todo mes hasta el último cierre de la obra (un movimiento fechado antes del primer cierre o en un hueco se corre al mes siguiente al último cerrado) y no se cierra un mes anterior al último cerrado (`8a3e052`); **D9** no se cierra un mes anterior al primer mes con actividad, y una obra sin actividad no cierra ninguno (`feb5344`). Importante — **I1** el primer mes de la obra cuenta solo movimientos aprobados (`bd8d08c`). Menores — **M1** la matriz de la organización valida todas las obras con consultas fijas (antes 28 con 2 obras y 64 con 5) (`d81b6f6`); **M2** la foto lee las versiones de presupuesto antes de cargar el control (`a6c12c9`); **M3** el Excel del libro lleva `fecha_documento` (`9597126`); **M4** la auditoría de las aprobaciones de tareo, compra, corte, ajuste y acta lleva `late` (`2e503e7`); **M5** la guardia bloquea ella misma el proyecto y la prueba del CPI de 3 meses fija el valor exacto (`f6cc4ac`); menores de Control, aviso del ajuste con faltante 0 y punto doble (`018855e`). Master (v0.21.3) integrado en la rama (`3d33d77`). Suite completa tras las correcciones: **2663 passed**, sin fallas, 20 min; ruff, mypy, `makemigrations --check` y bandit limpios; revisión visual a 1440 y 390 px de las pantallas tocadas sin desbordes. Queda anotado sin cambio: en compras, cortes y ajustes (6c) el permiso se comprueba solo bajo el bloqueo.

**Lo que sigue**: 7b (flujo de caja proyectado contra el real).

## Deuda menor (#86, #92, #88, #89, #103, #106, #107), servidor — 2026-11-24

**Rama**: `fix/deuda-menor` (sin push; el PR lo abre el controlador).

- **#86** (`835a63a`): `test_docker.sh` monta `infra/load/` de solo lectura; las 4 pruebas de `test_load_script.py` pasan en local. `SUNO_TEST_DB`/`SUNO_TEST_NET`/`SUNO_TEST_VENV` permiten correr la suite en dos worktrees a la vez.
- **#92** (`5dcfae1`): prueba de la reversa de `0014_add_quantity_matrix` con `MigrationExecutor`. La reversa completa desde las hojas tardaba ~5 min (>60 s): la prueba crea una base aparte y vacía, migra solo hasta 0014, siembra, va a 0013 y vuelve (~11 s), sin tocar la plantilla de `dbsupport`.
- **#88** (`ee0d239`): la descripción del libro sale de lo impreso. Migración `0032_frozen_document_labels` (`CertificateLine.label`, `MaterialPurchaseLine.material_label`); cortes y planillas guardan la clave de cada destino en `summary.groups`. Sin datos retroactivos: lo anterior usa el nombre vigente.
- **#89** (`c243f95`): el token CSRF va a 10 líneas o menos de `</form>` (justo antes del cierre en los 17 formularios largos) y no queda ningún `nosemgrep` de esa regla. Semgrep 1.185 con la configuración de `security.yml`: 0 hallazgos. Nada se descartó en GitHub.
- **#103** (`c248c1e`): «Borrar importación» de nómina con confirmación, `can_delete_payroll` (`delete` de Mano de obra en toda la organización), auditoría `payroll.deleted` en la transacción y cascada de líneas.
- **#106** (`b6b5e68`): «Desactualizada» en la lista de planillas (borradores cuya huella guardada no es el recálculo de hoy); tres consultas por página.
- **#107** (`5cf18be`): planillas firmadas de otros en la bandeja «Por aprobar» de Costos, solo para quien aprueba tareo; número, periodo, proyecto y total.

Spec de la 6d: nota del 2026-11-24 en «Decisiones tomadas al planear» (revisa la decisión 19). `docs/arquitectura` (componentes y modelo de datos) y `docs/bugs` (KI-02, KI-04, KI-07 y KI-10 resueltos; historial 42 a 44) al día.

**Verificación real**: suite completa en Docker **2407 passed** (+2666 subtests), **sin fallas** (incluidas las 4 de `test_load_script.py`), 19 min. `ruff check`, `ruff format --check suno`, `mypy`, `makemigrations --check` y `check_naming.py` limpios. Revisión visual a 1440 y 390 px (lista de planillas, bandeja, conciliación y confirmación de borrado): sin recortes, encimados ni scroll horizontal de la página.

## Módulo de costos — Pieza 6d (mano de obra por jornal: tareo y conciliación de nómina), servidor — 2026-11-18

**PR**: #108 (la abre el controlador; rama `feat/costos-tareo`). Plan: [2026-11-18-costos-pieza6d-tareo-plan.md](2026-11-18-costos-pieza6d-tareo-plan.md). Spec: [2026-11-18-costos-pieza6d-tareo-design.md](2026-11-18-costos-pieza6d-tareo-design.md).

**Qué entra**: (1) sección **`LABOR` ("Mano de obra")** en la matriz fija, con políticas `can_*_labor` y `can_*_labor_registry`, y migración `0031_labor` (10 tablas, `CostEntry.timesheet` en el origen único y un `RunPython` que da la sección a la administración existente); (2) paquete **`suno/labor`**: registro de trabajadores con datos mínimos, jornal básico y factor prestacional con vigencia (lo usado por planillas aprobadas o anuladas no se edita); asignaciones al proyecto; planillas `TA-001` de hasta 31 días con tope de 1,5 jornales por persona y día entre todas las obras (filas de trabajadores bloqueadas en orden de `pk`); resumen guardado ("lo aprobado es lo firmado"); aprobación con planilla firmada y sin autoaprobación, que congela jornal, factor y valor y escribe un costo de Mano de obra por destino; rechazo y anulación con reversos; importaciones en dos pasos de trabajadores, tareo y nómina (`LaborImportToken`); conciliación tareado contra pagado por trabajador y por proyecto (prorrateo por jornales), sin tocar el libro; (3) **web**: "Trabajadores" en la barra lateral (lista con documento enmascarado, ficha, jornales, factor, importación y conciliación con Excel) y pestaña **Tareo** del proyecto (planillas, asignaciones, cuadrícula semanal con "Repetir" y "Partir" sin JavaScript, vista por día a 390 px, PDF A4 horizontal para firmar, Excel, importación); `tareo.js` opcional para totales en vivo; `DATA_UPLOAD_MAX_NUMBER_FIELDS` = 4.000; (4) **Costos**: origen "Tareo" en el libro, enlazado solo para quien lee Mano de obra, sin nombres ni salarios; esos movimientos no se reversan desde el libro; Control sin cambios (la mano de obra entra al AC y al CPI); (5) `seed_control_demo` siembra trabajadores, factor, asignaciones, una planilla aprobada, otra en borrador y la nómina del mes; (6) ADR-0039 y ADR-0040, arquitectura y seguridad (T-10, inventario, retención) al día.

**Decisiones del plan** (al final de la spec, revisadas y aceptadas por el usuario el 2026-11-18): ⚑ grant de la `0031` a OWNER/ADMIN; ⚑ matriz de `LABOR` (Consulta solo lee); ⚑ registro con alcance de toda la organización; ⚑ retiro y documento limpio; ⚑ jornal y factor "usados"; ⚑ importación de trabajadores; ⚑ destino escrito con `destination_key`; ⚑ cuadrícula semanal y vista por día; ⚑ "Repetir" y "Partir" como botones; ⚑ huella por destino y por trabajador; ⚑ valores congelados; ⚑ sin planillas en "Por aprobar" de Costos; ⚑ de la nómina solo nombre, tamaño y SHA-256; ⚑ prorrateo por proyecto; ⚑ PDF; ⚑ auditoría sin nombres; ⚑ prueba de concurrencia.

**Correcciones al plan durante la ejecución**: el CHECK `timesheet_line_frozen` dejaba pasar (jornal, NULL, NULL) por la semántica de NULL en un CHECK: la rama congelada exige además `IS NOT NULL`; "0.500" en la prueba adversarial de tareo se lee 0,5 (se usa "1.500"); el cargador de Control agrega lo indirecto en una línea al corte (la prueba de integración lo refleja); `seed_control_demo` no repite el tareo en un segundo proyecto de ejemplo de la misma organización (chocaría con el tope entre obras); la prueba de la pestaña verifica el enlace y no la palabra "Tareo" (que ahora está en el filtro de origen del libro); `{% load money_tags %}` en `_grid.html`; ajustes de mypy (sin plugin) y de longitud de línea en pruebas.

**Números**: suite completa 2.315 pruebas: 2.310 pasan y fallan solo las 4 conocidas de `test_load_script.py` (#86) más, bajo `coverage run`, la de carga de Control (ver abajo); línea base de `master` 2.206 pasan en 10:45. Cobertura total 92 % (el plan esperaba ≥ 93 %) y `suno/labor` 88 % (vistas del registro 68 %, conciliación 80 %): por debajo de lo previsto, queda para una PR de pruebas. Bajo `coverage run`, la prueba de carga de Control pasa de 1 s por el trazado; sin cobertura pasa. Consultas fijas: cuadrícula 6, listas 1–2, conciliación 4. Carga (mejor de 3, 60 trabajadores × 31 días × 3 destinos = 5.580 líneas; conciliación de 500): cuadrícula 0,187 s, PDF 0,313 s, conciliación 0,056 s (límite 1 s). ruff, mypy, `makemigrations --check`, bandit, guardia de nombres y migración 0031 → 0030 → 0031 en verde (solo `healthcheck.py` en `ruff format --check`, conocido).

**Revisión visual** (1440 y 390 px, con nombre de 200 caracteres, cargo de 80, proyecto de 120 y jornal de 12 cifras): nombre largo que se montaba sobre la cuadrícula (ahora se parte), `<select>` de trabajador que desbordaba la página en Asignaciones (ahora cabe), días del PDF en inglés (ahora "lun 24"). Sin scroll horizontal ni recortes en las demás páginas.

**Limitaciones conocidas** (issues `known-issue` por crear): (1) S3 — sin captura del tareo en la app móvil; (2) S3 — sin flujo de derechos del titular para trabajadores que no son usuarios (T-10); (3) S3 — una nómina importada no se borra ni se reemplaza desde la aplicación; (4) S4 — sin recargos por tipo de hora extra, novedades ni nómina electrónica; (5) S4 — la conciliación por proyecto deja fuera a quien fue pagado sin tareo; (6) S4 — un cambio de jornal o factor después de imprimir obliga a recalcular y volver a firmar, sin aviso en la lista; (7) S4 — la bandeja "Por aprobar" de Costos no muestra planillas.

**Correcciones de la revisión de código** (2026-11-19 a 2026-11-23, PR #108): críticos — **C2** la importación de trabajadores no deja regir un jornal sobre días congelados y la cuadrícula, el PDF y el Excel de una planilla aprobada o anulada usan los valores congelados (`f90aadd`); **C1** el soporte de un costo de tareo (la planilla firmada) solo lo baja quien lee Mano de obra: 404 y sin enlace para los demás (`80b6ea6`); **C3** versión de la planilla, código de 8 caracteres en el PDF, la carga del soporte pide el "Código impreso en la planilla" y se rechaza si la planilla cambió desde que se imprimió, y la ficha muestra el código junto a "Aprobar" (`8131743`, `2628d58`). Importantes — **I1** borrar a un trabajador que está en una nómina es un mensaje, no un 500 (`af76272`); **I2** la cuadrícula con más de 250 filas se rechaza sin perder líneas (`d1b3741`); **I3** concurrencia optimista con `Timesheet.version` (`8131743`); **I4** el destino de una fila que ya no está en el presupuesto nunca cambia en silencio (`16f3a62`); **I5** retirar contra guardar o asignar se serializa por la fila del trabajador, sin ciclos (ADR-0035, `abfcff9`). Menores — **M1** el tope no nombra proyectos que el usuario no lee (`657aa5e`); **M3** bajar el escaneo firmado es exportar (`8d8f357`); **M4** documentos cortos enmascarados (8+ → últimos 4; 5–7 → últimos 2; ≤4 → nada) (`f2b25a3`); **M5** políticas antes de los `FOR UPDATE` (`b50c4b6`); **M6** factor duplicado concurrente → mensaje (`6d12496`); **M7** auditoría de cada cambio de jornal importado (`986c595`); **M8** líneas de nómina fuera del registro se resuelven por documento al conciliar (`4ce4c24`); **M9** nóminas paginadas de a 100 (`949f381`); **M10** exportes con la convención compartida (`b298126`); "1 jornal" (`ca6a98b`); cobertura de `suno/labor` de 89 % a 98 % (`registry_views` 99 %, `reconciliation_views` 100 %; el filtro de proyecto de la conciliación con un id inválido o ajeno da 404) (`5dd41c9`, `0052670`). **Decisiones del usuario del 2026-11-19**: C1 (se mantiene el adjunto en el costo, decisión 17 y ADR-0040), C3 (soporte atado a la versión impresa, decisión 14 y ADR-0032), M1, M2 (el selector de asignación muestra a todos los activos de la organización: decisión aceptada en ADR-0040) y M3 (tabla de permisos de la spec y ADR-0040). Suite completa: solo las 4 fallas conocidas de `test_load_script.py` (#86). Revisión visual a 1440 y 390 px sin recortes ni desbordes.

**Lo que sigue**: captura del tareo en la app (pieza posterior).

## Módulo de costos — Pieza 6c (materiales: compras, bodegas y consumos), servidor — 2026-11-17

**PR**: [#84](https://github.com/PMAPP-Org/SUNO_server/pull/84) (rama `feat/costos-materiales`). Plan: [2026-11-15-costos-pieza6c-materiales-plan.md](2026-11-15-costos-pieza6c-materiales-plan.md). Spec: [2026-11-15-costos-pieza6c-materiales-design.md](2026-11-15-costos-pieza6c-materiales-design.md).

**Qué entra**: (1) modelos de materiales en `core/models/material.py` (catálogo, bodegas, compras con líneas, salidas, devoluciones, traslados, ajustes, cortes, kárdex `StockMovement` y saldos `StockBalance`, token de importación) y los tres orígenes nuevos de `CostEntry` (compra, corte y ajuste), en una migración `0030_materials`; la restricción de signo del libro admite el neto negativo de un corte y "un solo origen" es nueva; (2) paquete **`suno/materials`**: promedio ponderado móvil puro (`stock.py`) y motor de saldos con bloqueo de fila en orden (`kardex.py`); destino escrito como texto y validado con `costs.services.check_assignment` (extraída de la 6a); catálogo de la organización con importación desde Excel (vista previa firmada, nonce de un solo uso); bodegas; compras directas (costo al aprobar) y a bodega (inventario al aprobar) con anulación; salidas (editables mientras no estén en un corte ni tengan devoluciones), devoluciones al costo de la línea y traslados; ajustes por conteo físico (faltante al libro, sobrante al promedio o al costo de la última entrada) con anulación; cortes de consumos (propuesta por destino, "lo aprobado es lo firmado" línea por línea, costo por destino, periodo cerrado, anulación del último); servicios con auditoría y consultas de número fijo; (3) **web**: catálogo en la barra lateral ("Materiales") y pestaña **Materiales** del proyecto (inventario, kárdex, compras, salidas y devoluciones, traslados, ajustes, cortes, bodegas y avisos), formularios sin JavaScript con "Agregar líneas" y "Recalcular", PDF del corte para firmar y Excel de inventario, kárdex, salidas y corte; (4) **Costos**: compras, ajustes y cortes en "Por aprobar", orígenes "Compras", "Cortes" y "Ajustes" en el libro con la etiqueta enlazada, y esos movimientos no se reversan desde el libro; (5) **Control**: "Valor en bodega del proyecto" en "Por ítem" (inventario, no costo; solo cuando hay resultado); (6) `seed_control_demo` siembra materiales por los servicios (catálogo, dos bodegas, compras, salidas, una devolución, un traslado, un ajuste y un corte aprobados, una salida vieja sin cortar y una compra en borrador).

**Decisiones del plan** (anotadas al final de la spec; ⚑ las revisadas por el usuario): ⚑ permiso del catálogo con `create` y `update` de Costos en toda la organización; ⚑ bodegas con `can_update_cost`; ⚑ destino escrito como texto; ⚑ precisión (4 decimales, centavos, unitario con 6) y salidas que nunca se llevan más valor que el saldo; ⚑ kárdex en orden de registro; ⚑ retiros por anulación sin pasar del valor del saldo; ⚑ editar una salida reescribe sus movimientos y devoluciones y traslados no se editan; ⚑ devolución al costo de la línea; ⚑ estados neutros; ⚑ la factura de una compra no es una edición; ⚑ `client_id` único por proyecto; ⚑ reglas del ajuste y del corte; ⚑ la unidad de un material con movimientos no cambia.

**Revisión de código** (aplicada con pruebas): el PDF del corte escapa el texto de usuario; `client_id` único por proyecto (restricción parcial en `0030`), un reintento devuelve la salida y una carrera es un rechazo normal; un costo de última entrada de 0 es válido para un sobrante; los Excel piden el permiso de exportar antes de armarse; un id de bodega que no es UUID en "Traer el inventario" es un error del formulario; valores de línea y totales de compra por encima del campo se rechazan con mensaje; la importación bloquea el catálogo en orden de `pk`; la huella del corte incluye cada línea (id, material, cantidad y valor) y la aprobación no reescribe el resumen impreso; no se devuelve a una bodega inactiva. Pruebas nuevas: salida editada a otra bodega, devoluciones parciales que cierran exacto, anulación de un sobrante que deja cantidad sin valor y una carrera entre aprobar un corte y registrar una salida de su periodo.

**Revisión visual** (1440 y 390 px, Playwright, `seed_control_demo` con textos de 120 caracteres y un valor de 15 cifras): un `select` con una bodega de 120 caracteres pisaba el campo vecino a 1440 px y salía del panel a 390 px; se corrigió en `projects.css` (`?v=20261116-materials-v2`). Las cuentas de salidas y devoluciones del corte usan singular y plural. El PDF del corte cabe en A4 horizontal con las firmas al final.

**Verificación real**: `pytest` completo bajo `coverage` **2204 passed** (+2358 subtests); fallan las 4 conocidas de `sync/tests/test_load_script.py` y, solo bajo la instrumentación de cobertura, la carga del control con costos (1,092 s contra 1 s; sin cobertura pasa). Cobertura **93 %** (`suno/materials`, 88 %). ruff limpio y `ruff format --check` solo marca `healthcheck.py`; mypy sin hallazgos; `makemigrations --check` sin cambios; bandit sin hallazgos; guardia de nombres en 0; migración hacia atrás a la 0029 y de vuelta sin errores. Consultas fijas: inventario 2, kárdex 1, propuesta del corte 5, avisos 4, bandeja 3. Prueba de carga (2.000 materiales, 5 bodegas, 50.000 movimientos; mejor de 3): inventario **0,038 s**, kárdex 0,047 s, propuesta del corte 0,079 s (con `ANALYZE` sobre las tablas cargadas).

**Siguiente**: captura móvil de salidas sin conexión (el `client_id` ya está), 6d tareo y nómina de obra.

## Módulo de costos — Pieza 6b (subcontratos y destajos), servidor — 2026-11-14

**PR**: [#79](https://github.com/PMAPP-Org/SUNO_server/pull/79) (rama `feat/costos-contratos`). Plan: [2026-11-14-costos-pieza6b-contratos-plan.md](2026-11-14-costos-pieza6b-contratos-plan.md). Spec: [2026-11-14-costos-pieza6b-contratos-design.md](2026-11-14-costos-pieza6b-contratos-design.md).

**Qué entra**: (1) modelos `Contract`, `ContractLine` (con sus tareas), `ContractCharge`, `ContractDeduction`, `ContractAmendment` (y sus aumentos), `ContractCertificate` y `CertificateLine`, más `CostEntry.certificate` y el tipo de documento "Acta de avance", en una migración aditiva `0029_contracts` con sus restricciones (número único por proyecto sin distinguir mayúsculas, una sola acta y un solo otrosí abiertos, aprobación por otra persona y con el acta firmada, justificación cuando la cantidad difiere de la propuesta); (2) paquete **`suno/contracts`**: cálculo puro del valor del contrato y del acta (cargos AIU o IVA sobre `budgets.totals`, amortización del anticipo, retención de garantía, descuentos sobre el directo, el bruto o una línea de cargos, liquidación con devolución de lo retenido y neto que puede ser negativo, reparto al libro que suma exacto); cantidad propuesta desde lo validado en campo hasta el fin del periodo menos lo pagado (la validación tardía entra en la siguiente acta); servicios con auditoría (`contract.*`, `amendment.*`, `certificate.*`) para contratos, otrosíes y actas; aprobación del acta con paso al libro (un movimiento por línea, Subcontrato o Mano de obra si es destajo), anulación de la última aprobada con reversos de hoy y liquidación que cierra el contrato; (3) pestaña **Contratos**: lista con saldos y avisos (actas en borrador viejas, validado sin pagar, vencidos, anticipo por amortizar, traslapes), formulario sin JavaScript con plantillas de cargos y retenciones y aviso de traslape, ficha con Resumen, Líneas, Actas, Otrosíes e Historial, otrosíes, nueva acta con "Recalcular", ficha del acta con el firmado, PDF para firmar y Excel de la lista y del contrato; (4) **Costos**: sección de contratos, otrosíes y actas en "Por aprobar", origen "Actas" en el libro con la etiqueta enlazada, los movimientos de acta no se reversan desde el libro y un costo manual de Subcontrato o Mano de obra sobre un ítem contratado avisa; (5) **control**: "Comprometido en contratos" en la pestaña "Por ítem" y aviso cuando supera el presupuesto, sin cambiar el cálculo; (6) `seed_control_demo` con contratos sembrados por los servicios (SC-001 con otrosí y actas, una anulada y una en borrador firmada; destajo DT-001; SC-002 liquidado; SC-003 en borrador).

**Decisiones del plan** (anotadas en la spec; ⚑ las revisadas por el usuario): sin políticas nuevas (las de Costos; liquidar pide `reverse`); ⚑ un contrato rechazado queda en borrador con el motivo; ⚑ otrosíes solo amplían (cantidades, líneas nuevas, fecha de fin), uno abierto a la vez; ⚑ el anticipo se fija al aprobar el contrato; ⚑ bases de los descuentos `direct`, `gross` y `line:<n>` de los cargos; ⚑ plantillas AIU con IVA sobre utilidad, IVA pleno, sin cargos y retenciones típicas en 0 %; ⚑ la propuesta no se recorta al saldo (la aprobación exige el tope); ⚑ una sola acta abierta por contrato con número asignado al crearla; ⚑ el acta firmada no es una edición y editar el borrador la quita; ⚑ la liquidación amortiza todo, no retiene y devuelve lo retenido; ⚑ formularios sin JavaScript. Limitación conocida: el PDF de un acta vieja muestra el contratado vigente de hoy.

**Revisión de código** (aplicada con pruebas primero): lo aprobado es lo firmado (la aprobación recalcula y rechaza si los totales o los valores por línea cambiaron; no se anula el acta anterior ni se aprueba un otrosí con un acta abierta); no se crea ni se aprueba una liquidación con un otrosí abierto y la bandeja solo muestra otrosíes y actas de contratos aprobados; lo pagado del proyecto se lee sin una lista de miles de ids; no se aprueba un contrato devuelto sin corregir; un número duplicado por carrera se vuelve el mensaje de siempre; un otrosí no adelanta la fecha de fin; sin periodo disponible la nueva acta lo explica; pruebas de 404 con ids de otro contrato o proyecto y de una liquidación en cero con neto negativo por la web.

**Revisión visual** (1440 y 390 px, Playwright, `seed_control_demo` con textos de 120 caracteres y un valor de 15 cifras): a 390 px los formularios de contrato, otrosí y acta desbordaban la página (la rejilla del formulario no encogía y las etiquetas ocultas de las filas escapaban del desplazamiento) y las tablas de cargos y descuentos aplastaban sus campos; se corrigió en `projects.css` (`?v=20261114-contracts-v3`). El PDF del acta cabe en A4 horizontal.

**Verificación real**: `pytest` completo **2095 passed** (+2099 subtests), 4 fallos conocidos del entorno en `sync/tests/test_load_script.py`; cobertura **93 %** (`suno/contracts`, 91 %); ruff limpio y `ruff format --check` solo marca `healthcheck.py`; mypy sin hallazgos; `makemigrations --check` sin cambios; bandit sin hallazgos; guardia de nombres en 0; migración hacia atrás a la 0028 y de vuelta sin errores (con contratos sembrados). Consultas fijas: lista 2, ficha 8, documento del acta 2, propuesta 3. Prueba de carga (200 contratos, 2000 líneas, 5000 actas aprobadas con 50 000 líneas; mejor de 3): lista **0,339 s**, ficha (Líneas) 0,048 s, ficha (Actas) 0,050 s. La prueba corre `ANALYZE` sobre las tablas cargadas: sin estadísticas (datos recién insertados en la transacción de la prueba) el planificador estima una sola acta y la lista tarda 2,55 s; en producción las pone el autovacuum.

**Siguiente**: 6c materiales (almacén y costo promedio), 6d tareo y nómina de obra.

## Módulo de costos — Pieza 6a (libro de costos y control de costo), servidor — 2026-11-13

**PR**: [#75](https://github.com/PMAPP-Org/SUNO_server/pull/75) (rama `feat/costos-libro`). Plan: [2026-11-12-costos-pieza6a-costo-real-plan.md](2026-11-12-costos-pieza6a-costo-real-plan.md). Spec: [2026-11-12-costos-pieza6a-costo-real-design.md](2026-11-12-costos-pieza6a-costo-real-design.md).

**Qué entra**: (1) sección **Costos** en el RBAC por secciones, con la capacidad nueva `reverse` y la matriz por rol (Gestor, Revisor, Colaborador "solo propios", Consulta), alcance por proyecto (404/403 según RD-11) y Gestor de Costos para Propietario y Administrador (migración y `LEGACY_GRANTS`); (2) modelos `CostEntry`, `CostEntryItem` y `CostImportToken` en una migración aditiva `0028_costs_ledger` con sus restricciones (valor con signo solo en reversos, aprobado con soporte y aprobador distinto de quien registró y de quien modificó por última vez, rechazo con motivo, reverso único); (3) soporte subido desde la web al almacén de adjuntos (`BlobStore.put_blob`, `attachments.web.store_upload`, reconocido por sus primeros bytes); (4) paquete **`suno/costs`**: catálogo de asignación sobre la versión vigente (ítem, capítulo, selección, indirecto), servicios con auditoría (`cost.*`), importación desde Excel con vista previa firmada que se carga una sola vez, libro combinado con los costos automáticos (equipos propios por horas × tarifa y transporte de terceros) y su Excel; (5) pestaña **Costos**: libro con filtros y totales, formulario en dos pasos sin JavaScript, ficha, bandeja "Por aprobar", "Mis rechazados", reverso (con borrador precargado), importar y exportar; (6) **control**: AC directo (asignado y sin asignar) e indirecto, CV, CPI, EAC, VAC, TCPI, administración ganada y CPI de administración y total; serie AC en la curva y la tabla; pestaña "Por ítem" con grupos de capítulo y selección; orden por CPI; avisos de costo (sin asignar, sin línea de Administración, ítems y tareas retirados, borradores, presupuesto agotado, automáticos sin valor); hoja "Indicadores" en el Excel; todo solo para quien lee costos; (7) `seed_control_demo` con costos de ejemplo.

**Decisiones del plan** (anotadas en la spec): paquete `suno/costs` y cálculo puro en `control/actual_cost.py`; un movimiento de ítem guarda su capítulo de origen; la autoaprobación incluye al último editor; reverso con fecha de hoy; la vista previa de importación viaja firmada (sin tabla de preparación); el libro mezcla movimientos y automáticos por fecha (100 por página); CPI a dos decimales con los umbrales del SPI; grupos por unión de conjuntos; la propiedad del equipo se lee de su valor actual.

**Revisión de código** (aplicada con pruebas primero): la vista previa firmada lleva un nonce y se carga una sola vez (`CostImportToken`, único); los números de fórmula de Excel con ruido de coma flotante se redondean a centavos (el texto escrito sigue estricto); "1.234" se avisa por fila; el costo de tareas retiradas y la parte retirada de una selección quedan en avisos (el desglose por tarea más los avisos suma el AC directo); redirección del soporte solo a https (http en DEBUG; `local://` a mano); el soporte se sube antes del bloqueo de la fila; restricción de la base para el último editor; una sola regla para el sufijo del presupuesto en las etiquetas; el control informa el costo aunque no haya pares que midan; el cargador lee el libro agregado (16 consultas con costos, 14 sin presupuesto aplicado, 9 sin permiso); la guardia de nombres permite a la `0028` citar solo su dependencia.

**Revisión visual** (1440 y 390 px, Playwright, `seed_control_demo`): se achicaron los montos de la fila de costo (cinco tarjetas), se quitó una etiqueta oculta que ensanchaba la bandeja a 390 px, las casillas de la selección y del reverso se ven como casillas y el aviso del punto de miles escribe los miles con punto.

**Verificación real**: `pytest` completo **1978 passed** (+2003 subtests), 4 fallos conocidos del entorno en `sync/tests/test_load_script.py`; cobertura **93 %**; ruff limpio y `ruff format --check` solo marca `healthcheck.py`; mypy sin hallazgos; `makemigrations --check` sin cambios; bandit sin hallazgos; guardia de nombres en 0; migración hacia atrás a la 0027 y de vuelta sin errores. Prueba de carga (5000 pares, 20 000 movimientos, semanal, desglose por tarea, orden por CPI): **0,436 s** (mejor de 3; antes de leer el libro agregado, 0,655 s); la de la pieza 5, 0,213 s.

**Siguiente**: 6b subcontratos y destajos (actas), 6c materiales (almacén y costo promedio), 6d tareo y nómina de obra.

## Módulo de costos — Pieza 5 (control con valor ganado), servidor — 2026-11-11

**PR**: pendiente (rama `feat/costos-control`). Plan: [2026-11-11-costos-pieza5-control-plan.md](2026-11-11-costos-pieza5-control-plan.md). Spec: [2026-11-11-costos-pieza5-control-design.md](2026-11-11-costos-pieza5-control-design.md).

**Qué entra**: (1) paquete **`suno/control`**: cálculo puro del valor planeado (PV, repartido parejo por días laborables de la línea base) y del valor ganado (EV, cantidades validadas × precio vigente, acotado por par a [0, planeada]), SV, SPI y estado (0,95 / 0,85), periodos semanales y mensuales partidos en el corte; cargador con **9 queries fijas** (`scoped_qs` en todas); (2) **página "Control"** y pestaña del proyecto (mismo acceso que la Matriz): indicadores con BAC vigente y referencia contractual, **curva S** en SVG del servidor (eje X por tiempo) con su tabla, desglose por capítulo, tarea y ubicación de peor a mejor SPI, y avisos (sin línea base, sin fechas, sin precio vigente, sobreejecución, fuera del plan, tareas por %); (3) **Excel auditado** (`control.exported`, pide `can_export_budgets`) con hojas Periodos y Desglose, `safe_cell` en todo; `to_xlsx_book` en `backoffice/export.py` para libros de varias hojas; filtros `money`/`signed` (signo menos antes del símbolo); (4) **`seed_control_demo`** para la revisión visual. Sin migraciones ni cambios de contrato.

**Decisiones del plan** (anotadas en la spec): URL con `corte`, `periodo` y `desglose` (valores desconocidos caen al de por defecto); el periodo del corte termina en él y el resto es una fila "(tras el corte)"; tope de 1000 periodos (y fechas más allá del año 9999) como error de rango; hitos y ventanas sin días laborables cargan en su fin; tareas con plan y sin fechas se avisan y no suman; tareas retiradas no cuentan; fecha del registro = `captured_at` en hora de Colombia; tareas por % con su % validado al corte; con varios presupuestos, ítems y capítulos llevan el nombre del presupuesto y la referencia contractual parcial se marca; SPI a dos decimales y color sobre el redondeado.

**Revisión de código**: sin hallazgos críticos ni importantes; se corrigieron los menores (pruebas del error de rango, 400 y 403 del Excel; % de tareas al corte; fechas > 9999; eje X por tiempo; matriz solo en tareas retiradas = sin plan; "Sin capítulo" por presupuesto y referencia contractual parcial; signo de los montos negativos).

**Revisión visual** (1440 y 390 px, montos de 14–15 cifras y nombres de 120 caracteres, capturas con Playwright): sin desbordes de página ni etiquetas del eje que se pisen; se corrigieron montos largos en los indicadores (parten la línea sin pisar la tarjeta), ancho del eje Y según sus etiquetas, menos etiquetas del eje X en teléfono y, al final, el signo menos que quedaba solo en una línea a 390 px.

**Verificación real**: `pytest` completo **1875 passed** (+1857 subtests), 4 fallos conocidos del entorno en `sync/tests/test_load_script.py`; cobertura **93 %** (`suno/control` al 100 %); prueba de carga (5000 pares, 1000 registros, semanal, desglose por tarea) en **~0,25 s** por request (límite 1 s); `ruff check` limpio y `ruff format --check` solo marca `healthcheck.py`, como en master; `mypy` limpio (378 archivos); `makemigrations --check` sin cambios; bandit sin hallazgos; guardia de nombres en verde.

**Siguiente**: costo real (AC), CPI y EAC en una pieza posterior.

## Módulo de costos — Pieza 4b (cantidades en la app), servidor — 2026-11-10

**PR**: pendiente (rama `feat/costos-cantidades-campo`). Plan: [2026-11-09-costos-pieza4b-cantidades-plan.md](2026-11-09-costos-pieza4b-cantidades-plan.md) (Parte A). Spec: [2026-11-09-costos-pieza4b-cantidades-design.md](2026-11-09-costos-pieza4b-cantidades-design.md).

**Qué entra**: (1) **campos automáticos por fila** en `RecordQuantityPayload` (`client_id`, `captured_at`, `gps`, `seen`, `location_mode`), opcionales y nulables, guardados dentro de `Record.quantities` solo si vienen; `client_id` repetido en un registro se rechaza con `duplicate_client_id`; en el pull (`RecordQuantity`) salen siempre, `null` si la fila no los tiene; esquemas nuevos `QuantityGps` y `QuantitySeen`; (2) **`FieldTaskList.project_items`**: por proyecto con tareas en la lista, los ítems medibles (sin capítulos ni precios) de la versión vigente de cada presupuesto del proyecto, dentro de la huella `version` (dos queries); (3) **avisos de la revisión** en el Admin del registro: hora de captura y GPS de cada fila, con "otro día que el registro" (hora de Colombia) y "precisión baja" (> 100 m); (4) **`bootstrap_demo --with-quantities`** (con `--with-schedule`) para la E2E de la app, documentado en `docs/testing/e2e-fase0.md`. Aditivo: sin cambio de `SCHEMA_VERSION`, compatible con la app 0.12.0.

**Decisiones del plan** (anotadas en la spec): los campos automáticos se guardan solo si vienen (una fila de 0.12.0 queda igual); el catálogo sale de la versión vigente de cada presupuesto del proyecto y va vacío con `changed: false`; "otro día" en hora de Colombia y GPS impreciso > 100 m; las tareas por % no cambian su payload; el rechazo no identifica la fila (la app la deduce); la app sabe que un registro está validado por el rechazo `record_validated`. **Para la app**: las filas que bajan sin campos automáticos se reenvían sin cambios (sin `client_id` nuevo), o la actualización de un registro validado se rechaza con `record_validated`.

**Verificación real**: `pytest` completo **1792 passed** (+1856 subtests), 4 fallos conocidos del entorno en `sync/tests/test_load_script.py`; cobertura **93 %** (suelo 90 %); `ruff check` limpio y `ruff format --check` solo marca `healthcheck.py`, que ya fallaba en master; `mypy` limpio (358 archivos); `makemigrations --check` sin cambios (no toca modelos); bandit sin hallazgos; guardia de nombres (`check_naming.py concept`) en verde; `openapi/v1.yaml` valida como OpenAPI 3.1.

**Siguiente**: la app (Parte B del plan) copia el contrato del merge de este PR.

## Renombre: SUNO y registros — 2026-11-06

**PR**: [#57](https://github.com/PMAPP-Org/SUNO_server/pull/57) (paquete `visitacampo` → `suno` e infraestructura, fusionado) y [#60](https://github.com/PMAPP-Org/SUNO_server/pull/60), el de concepto (`Visit` → `Record`, "visita" → "registro"), abierto y pendiente de merge: se libera junto con la app (`SUNO_client`, PR 3). Plan: [2026-11-06-suno-registro-rename-plan.md](2026-11-06-suno-registro-rename-plan.md). Spec: [2026-11-06-suno-registro-rename-design.md](2026-11-06-suno-registro-rename-design.md).

**2026-11-09 — producción existe**: como master despliega a producción en cada commit, #60 ya no reescribe las migraciones 0001–0014. Quedan como en master y el renombre va en la migración aditiva `0027_rename_visit_to_record.py`, reversible y probada con datos reales (`core/tests/test_rename_visit_migration.py`). Reemplaza la decisión de «reescribir en el sitio» del diseño.

**Qué entra en el servidor**: modelos `Record`, `RecordAttachment`, `RecordReview` y `RecordReviewStatus` (tablas `record`, `record_attachment`, `record_review`); filas del pull `RecordRow`, `RecordAttachmentRow` y `RecordQuantityRow` (el resto de `*Record` del pull no cambia); entidades de sync `record` y `record_attachment`; motivo de rechazo `record_validated`; permisos `view_record` y demás; auditoría `backoffice.record_reviewed` y `backoffice.records_exported`; Admin, plantillas, exportaciones (`registros.gpkg`, hoja «Registros», columnas `capturado_en`/`creado_por`) y textos con "registro" y su concordancia. La guardia `infra/scripts/check_naming.py` corre en CI en modo `concept`.

**Decisiones**: (1) **migraciones 0001–0014 reescritas en el sitio**, nombres de archivo y `dependencies` incluidos (`0002_add_record_attachment_org_isolation_fk`, `0003_add_record_float_finiteness_checks`, `0007_add_record_review`, `0012_add_record_task_progress`), sin `RenameModel`: no hay producción y todos los ambientes recrean la base; (2) **contrato con `SCHEMA_VERSION = 2` y `MIN_SUPPORTED_SCHEMA_VERSION = 2`** (`openapi/v1.yaml` `info.version` 2.0.0): la app que habla de visitas deja de sincronizar, sin período de convivencia; (3) `audit.record(...)` no cambia de nombre; donde un parámetro `record` lo habría ocultado, se llama como `audit.record`.

**Nota**: los documentos de `plans/` anteriores a este cambio conservan "visita" y "visitacampo": son historia y no se reescriben. Las entradas anteriores de este registro de avance tampoco: citan los nombres que el código tenía entonces.

## Módulo de costos — Pieza 4a (Matriz de homologación y ubicación), servidor — 2026-11-06

**PR**: [#56](https://github.com/PMAPP-Org/SUNO_server/pull/56), pendiente de merge. Plan: [2026-11-03-costos-pieza4-matriz-plan.md](2026-11-03-costos-pieza4-matriz-plan.md). Spec: [2026-11-03-costos-pieza4-matriz-design.md](2026-11-03-costos-pieza4-matriz-design.md). Rama `feat/costos-matriz`.

**Qué entra (Tasks 0–20)**: migración `0014_add_quantity_matrix` (reversible) con `LocationLevel`, `LocationNode` (árbol con `path`, hasta 6 niveles), `QuantityPlan`, `QuantityPlanImport`, `Task.location` y `Visit.quantities` (JSONB, con el `CHECK` del trío tarea/%/cantidades); paquete `suno/matrix/` (niveles y árbol, avance por cantidades ponderado por costo, ejecutado validado y precios, plantilla Excel, diferencias, importación en dos pasos con vista previa obsoleta y bloqueo, ediciones web, vistas por ítem y por ubicación); ubicación leída de campos personalizados de MS Project (todo o nada) o asignada en SUNO; consolidación del cronograma por valor planeado; `quantities` en el push y el pull del sync; `FieldTask` con `measured_by`, `location`, `location_options` y `planned_items`; ficha de tarea con el bloque "Cantidades planeadas" (% por ítem, registros validados, avisos de capítulo, de ítem retirado y de cantidades fuera del plan); Admin de visitas con las cantidades y sus avisos; la vista previa de presupuestos avisa de ítems con plan o ejecución que desaparecen o pasan a capítulo. Pestaña **Matriz** con las políticas de presupuestos (el agente de campo recibe 404).

**Verificación real**: `pytest` completo **1437 passed** (+1515 subtests), 4 fallos conocidos del entorno en `sync/tests/test_load_script.py`; cobertura **94,65 %** (master 93,77 %; suelo 90 %); `ruff check` limpio y `ruff format --check` sin archivos nuevos (los 8 ajenos de siempre); `mypy` limpio (291 archivos); `makemigrations --check` sin cambios; bandit y semgrep (packs de CI) sin hallazgos.

**Revisión visual** (1440 px y 390 px, Edge headless, textos de 100+ caracteres, 6 niveles, montos de 12 dígitos): a 390 px los filtros con nombres largos (presupuesto, ubicación) desbordaban el formulario, y las tablas del historial de la matriz, del detalle de la tarea y de "Avance de campo" se salían del panel. Corregido: los `select` de `.pj-filters` se encogen a su etiqueta, los nombres de presupuesto en los `select` se recortan a 60 caracteres y esas tablas van en `pj-scroll`.

**Decisiones registradas en la spec**: (1) el servidor solo rechaza cantidades por problemas estructurales (`quantities_without_task`, `item_not_in_project`, `location_outside_task`, `visit_validated`); un ítem fuera del plan o un ajuste negativo sin nota se aceptan y se resaltan en la revisión, y la nota obligatoria la exige la app al capturar; (2) una versión anterior de la app que edita la tarea o el % de una visita aún no validada le borra las cantidades (su `update` no lleva `quantities`); las validadas están protegidas; (3) el retiro de nodos de ubicación se aplaza (el modelo tiene `retired_at`, pero no hay cómo retirar desde la web ni la plantilla). Además: las cantidades viajan dentro de la visita; la ubicación sale toda de Project o toda de SUNO; un ítem planeado que se vuelve capítulo conserva su fila del plan y lo registrado, sin sumar al %.

**Pendiente para 4b (app)**: (a) exigir la versión actualizada de la app antes de usar cantidades en campo (por la decisión 2); (b) la regla de la nota (cantidad negativa o ítem fuera del plan) al capturar; (c) un caso todavía rechaza para siempre un registro sin conexión: un ítem capturado mientras estaba en el plan de la tarea, cuyo par la oficina quita (aún sin ejecución) y que una reimportación del presupuesto vuelve capítulo. El push contesta `item_not_in_project` y el cliente 4b debe tratarlo con claridad (reasignar o quitar la cantidad). **Deuda**: la reversa de la migración `0014` no tiene prueba automática. Más adelante: valor ganado (pieza 5) y etiquetas transversales.

## Módulo de costos — Pieza 3 (Presupuesto), servidor — 2026-11-01

**PR**: [#53](https://github.com/PMAPP-Org/SUNO_server/pull/53), publicado en v0.12.0. Plan: [2026-11-01-costos-pieza3-presupuesto-plan.md](2026-11-01-costos-pieza3-presupuesto-plan.md). Rama `feat/costos-presupuesto`.

**Qué entra (Tasks 0–15)**: modelos y migración `0013_add_budgets` (`Budget`, `BudgetVersion`, `BudgetCharge`, `BudgetItem`, `BudgetItemVersion`); políticas `can_view/manage/export_budgets` y códigos de auditoría `budgets.*`; paquete `suno/budgets/` con aritmética (`totals`), mapeo de columnas (`mapping`), lector seguro de `.xlsx` (`excel`), etiquetas y resumen de cambios (`diff`), importación en dos pasos con bloqueo y vista previa obsoleta (`importer`), comparación contractual contra vigente en consultas fijas (`comparison`) y las páginas web (lista, comparación, subir, mapear, vista previa con cargos AIU + IVA, historial, versión, Excel original, "Marcar como contractual", exportación a Excel). El agente de campo recibe 404 en todas las URL y no ve la pestaña. Además, `config/formats/es/formats.py` fija el punto como separador de miles (Django 5 usa NBSP en `es`).

**Verificación real**: `pytest` completo **1227 passed** (+1463 subtests), 4 fallos conocidos del entorno en `sync/tests/test_load_script.py`; `ruff` y `mypy` limpios (256 archivos); `makemigrations --check` sin cambios; cobertura **93,77 %** (suelo 90 %). Incluye las correcciones de revisión: la subida no se pierde si el mapeo guardado no sirve, la etiqueta y los cargos se conservan si aplicar falla o si hay un cargo inválido (se vuelve a mostrar lo escrito), confirmación para "Marcar como contractual", nombres de descarga con `filename*` (RFC 5987), vistas de solo lectura limitadas a GET y mejoras de accesibilidad.

**Para el uso**: la columna opcional "capítulo" no se implementa (el capítulo se reconoce por la fila); un código numérico en Excel (`1.10`) llega como `1.1`, hay que formatear la columna como texto; las fórmulas sin valor calculado se leen vacías; límites: 20 MB, 20.000 filas, 60 columnas, sin macros.

**Siguiente**: pieza 4 (homologación con el cronograma).

## Módulo de costos — Etapa 1 (Cronograma) — cerrada el 2026-11-01

Las dos partes de la etapa 1 están integradas y publicadas: cronograma desde MS Project ([SUNO_server#45](https://github.com/PMAPP-Org/SUNO_server/pull/45), v0.10.0) y avance desde campo ([SUNO_server#46](https://github.com/PMAPP-Org/SUNO_server/pull/46) + [SUNO_client#46](https://github.com/PMAPP-Org/SUNO_client/pull/46), v0.11.0 en ambos repos). Siguiente pieza del módulo: presupuesto (pieza 3), luego homologación y llaves contextualizadoras (pieza 4) y control con valor ganado (pieza 5).

**Pendientes conocidos**: prueba manual en navegador y en emulador de lo que la E2E no cubre (aviso "menor que el último validado", quitar un responsable, editar el % después de sincronizar); la lista de proyectos recalcula el cronograma de cada proyecto por petición (O(proyectos × tareas)).

## Módulo de costos — Etapa 1, avance desde campo — app — 2026-11-01

**PR**: [SUNO_client#46](https://github.com/PMAPP-Org/SUNO_client/pull/46) (merge `2a95096`), release v0.11.0. Plan: [2026-10-31-costos-etapa1-campo-plan.md](2026-10-31-costos-etapa1-campo-plan.md), Parte B.

**Qué entra (Tasks B0–B9)**: `contract/` fijado al merge del servidor (`694aa99`); Drift v9 (tareas, su versión y `Visits.taskId`/`progressPct`; reinicia el cursor del pull); `ScheduleTaskSync` descarga la lista del agente en cada ciclo y la borra al cambiar de usuario u organización; la captura de visita gana "Tarea del cronograma" (búsqueda por EDT o nombre) y "% avance acumulado" con el último validado como referencia; "Para revisar" explica los rechazos por la tarea, ofrece "Quitar la tarea y reenviar" (también limpia ediciones pendientes posteriores) y, si la visita ya fue validada, solo deja descartar; "Enviar lo mío" solo manda la tarea si el agente la editó.

**Verificación (números reales)**: `flutter test --concurrency=1` 494 tests: 493 pasan y 1 falla por entorno en un worktree (`visit_export_test` escribe en `.git`). Cobertura sin código generado 86,5 % (mínimo 75). `dart analyze` y lints limpios. E2E real en emulador: la visita llega al servidor vinculada a la tarea 1.1 con 35 %.

## Módulo de costos — Etapa 1 (Cronograma), avance desde campo — servidor — 2026-10-31

**PR**: [SUNO_server#46](https://github.com/PMAPP-Org/SUNO_server/pull/46) (merge `694aa99`), release v0.11.0. Plan: [2026-10-31-costos-etapa1-campo-plan.md](2026-10-31-costos-etapa1-campo-plan.md).

**Qué entra (Tasks A1–A12, más una corrección de revisión)**: `Visit.task` y `Visit.progress_pct` (migración `0012`, `CHECK` de par, índice) y su viaje por el contrato de sync (campos opcionales: los clientes anteriores no cambian); responsable efectivo por rama del número de esquema (`projects/access.py`); validación de la tarea en el push (organización, vigente, de detalle, responsable, 0–100); `projects/field_progress.py` (último % validado por tarea y "menor que el último validado", calculado al leer); el % SUNO del cronograma, lista, Gantt y Excel sale de las visitas validadas; `GET /v1/projects/tasks` (lista completa con `version`, `changed: false` si no cambió); ficha de tarea con "Avance de campo"; Admin de visitas con columna, filtro y aviso de retroceso; aviso en la vista previa de importación de tareas retiradas con avance de campo; `bootstrap_demo --with-schedule` para la E2E. Corrección de revisión: la importación rechaza un XML cuya tarea no trae su tarea superior (p. ej. "1.2.3" sin "1.2"), para que la responsabilidad por esquema y la herencia por `parent` nunca discrepen.

**Correcciones de la revisión**: (a) inmutabilidad: una visita validada no cambia su tarea ni su % por el push (`visit_validated`) y tampoco se puede borrar; (b) una operación con `base_version` obsoleto contesta `conflict`, no `visit_validated`; (c) las filas validadas del lote se bloquean (`select_for_update`) y `review_visit` toma el candado de organización del push, así una revisión concurrente no se cuela; (d) la lista de proyectos calcula el % SUNO en una sola query para todos; (e) la revisión vigente se decide con una subconsulta `-created_at, -id` (desempate determinista) y `validated_pct_by_task` devuelve una fila por tarea (`DISTINCT ON`); (f) la importación rechaza tareas sin su tarea superior; (g) formato de % unificado ("40,5 %"), enlace al Admin solo con permiso `view_visit`, índice redundante de `Visit.task` eliminado (migración `0012` editada, sin publicar) y filtro del Admin que no calcula el "último validado" para visitas sin tarea.

**Verificación (números reales)**: suite completa 1088 tests: 1084 pasan y 4 fallan en `sync/tests/test_load_script.py` por entorno (el contenedor no monta `/infra/load/push_load.py`). Cobertura 93,45 % (suelo 90 %). `ruff check` y `mypy` limpios (228 archivos), `makemigrations --check` sin cambios, contrato `v1.yaml` válido. La prueba manual en navegador (Task A13 paso 2) queda pendiente.

**Decisiones que cambian la spec**: (1) la descarga de tareas es un endpoint propio con lista completa y `version`, no el pull por `change_seq`; (4) solo se reporta avance en tareas de detalle; (7) quien vincula una tarea debe ser responsable efectivo (desvincular no lo exige); (8) "menor que el último validado" se calcula al leer, no se guarda; (13) la ruta es `/v1/projects/tasks` sin barra final; (15, decidida en revisión) una visita cuya última revisión es `approved` no puede cambiar su tarea ni su % por el push (`validation_error` / `visit_validated`), así el % validado no se altera sin una nueva revisión.

**App (Parte B del mismo plan)**: integrada, ver la sección de arriba.

## Módulo de costos — Etapa 1 (Cronograma), servidor — 2026-10-31

**PR**: [SUNO_server#45](https://github.com/PMAPP-Org/SUNO_server/pull/45), release v0.10.0. Plan: [2026-10-31-costos-etapa1-servidor-plan.md](2026-10-31-costos-etapa1-servidor-plan.md).

**Qué entra (Tasks 1–14, más portada)**: modelos y migración (proyecto, importación, tarea, responsables); calendario laboral; lector MSPDI; cálculos de atraso y avance por fuente (SUNO / Project); permisos y visibilidad por rol; importación en dos pasos (vista previa y aplicar/descartar en una transacción bloqueada); armado del cronograma; páginas en `/plataforma/proyectos/` (lista, cronograma con filtros, ficha de tarea con responsables, importar, vista previa, historial y descarga del XML); Gantt SVG propio con línea base, ruta crítica, dependencias y fecha de corte; exportación a Excel auditada; la portada de la plataforma lista los proyectos visibles.

**Verificación (números reales)**: suite completa 995 tests: 991 pasan y 4 fallan en `sync/tests/test_load_script.py` por entorno (el contenedor de pruebas no monta `/infra/load/push_load.py`; en CI el repo completo sí está). Cobertura 93,12 % (suelo 90 %). `ruff check` y `mypy` limpios (219 archivos), `makemigrations --check` sin cambios. Pruebas nuevas en las últimas tasks: Gantt 2, Excel 2, portada 1. La prueba manual en navegador (Task 15 paso 3) queda pendiente.

**Desviaciones de la spec**: (1) la importación se calcula en la misma petición, sin la cola `jobs`; (2) Gantt en SVG propio en vez de Frappe Gantt desde CDN.

**Mejoras pendientes**: la lista de proyectos recalcula el cronograma de cada proyecto en cada petición (O(proyectos × tareas)); cachear o guardar el rollup cuando llegue el avance de campo.

**Avance desde campo**: integrado en v0.11.0, ver las secciones de arriba.


## Estado al 2026-10-29

**Qué cambió desde el 18 de octubre.** Después de cerrar los pasos que no exigían hardware, el trabajo pasó a una serie de funcionalidades de campo agrupadas en **Fases A, B y C**. Esa hoja de ruta no está escrita en ningún documento de los repositorios; se reconstruye aquí a partir de los PR. Versiones publicadas: SUNO_server **0.8.0**, SUNO_client **0.9.0**.

| Fase | Qué cubre | PR |
|---|---|---|
| Cierre de pasos | Paso 16 (TrustStore), mapa H-01…H-21 y prueba de carga (Paso 25), rotación de la clave JWT, conformidad con el contrato, Ley 1581 (aviso y registro de la autorización), identidad visual SUNO | server #16–#26; client #8, #10–#13 |
| **A** — uso diario sin conexión | sesión offline tras reiniciar, sincronización automática con la app abierta, GPS preciso con promedio, detalle/búsqueda/paginación, edición y borrado offline, ajustes y traspaso seguro del dispositivo | client #14, #15, #17–#20 |
| **B** — mapa y asignaciones | asignaciones desde el servidor, mapa de visitas/asignaciones/posición, mapas base offline por organización (descarga automática y reanudable) | server #27; client #21, #22, #24, #26, #27 |
| **C** — geodatos | selección de CRS, campos línea y polígono, capas GeoJSON de referencia por organización | server #33, #35; client #30, #31, #34 |
| Transversal | solo el autor o un supervisor edita/borra una visita; rediseño web público y del espacio de trabajo | server #31, #36; client #29, #33 |

**Abierto, con CI en verde y sin fusionar (revisado el 2026-10-29):**

| PR | Contenido | Hallazgos de la revisión |
|---|---|---|
| [SUNO_client#36](https://github.com/PMAPP-Org/SUNO_client/pull/36) | **C4** navegación a la asignación | GPS apagado durante la sesión se muestra como «sin señal»; el mapa vuelve a pedir permiso de ubicación al volver de la navegación; la pantalla puede quedarse en «Comprobando el GPS…» sin reintento |
| [SUNO_server#37](https://github.com/PMAPP-Org/SUNO_server/pull/37) | **C5** repetibles, valores iniciales, QR, importación XLSForm; **C6** GeoJSON, GeoPackage y PDF | repetibles anidados siempre superan el tope de 10 000 campos (no se llega a los 3 niveles anunciados); `relevant` compuesto se importa como literal basura; fechas de Excel y `TypeError` en defaults rompen la importación (500); CSV/XLSX siguen exportando visitas borradas |
| [SUNO_client#37](https://github.com/PMAPP-Org/SUNO_client/pull/37) | **C5/C6** en la app | un repetible oculto con filas bloquea el guardado; errores del servidor dentro de filas no se pueden limpiar; PDF sin GPS muestra «null, null»; GeoJSON copia todas las respuestas en cada geometría |

> **Verificado el 2026-11-23 (issue #90):** los cuatro hallazgos de SUNO_server#37 se corrigieron antes del merge, en `181759b` (squash `ae782ad`). No hay bug vigente; quedan pruebas de regresión `test_regression_90_*` en `server/suno/forms/tests/test_xlsform.py` y `server/suno/backoffice/tests/test_c5_c6.py` ([historial](../docs/bugs/historial.md), entrada 41).

Los dos #37 van juntos (el cliente fija el contrato a `SUNO_server@8546e55`). El plan de C5/C6 vive en `plans/fase-c5-c6.md` de la rama `feat/forms-and-exports` y entra con el PR.

**Sigue pendiente, sin cambios respecto a la tabla de abajo:** Pasos 18 (subida con la app cerrada), 23 (conflicto contra backend real), 25 (primera ejecución de la carga y mediciones en dispositivo) y la prueba en dispositivo del Paso 16; las pruebas físicas de C4–C6 (cámara QR, compartir, GPS); issues #7 (Admin) y #21 (sustituto de MinIO); validación jurídica del aviso y aprobación del SGSI.


## Estado al 2026-10-17

**Qué cambió desde agosto.** Antes de seguir con los pasos pendientes se paró a dejar el proyecto con buenas prácticas y alineado con ISO/IEC 27001:2022 y OWASP Top 10:2025. Todo está en una **cadena de PR apilados que se integran en orden**, cada uno con el CI en verde salvo *Dependency Review*, que necesita que un admin active el Dependency graph (issue #7):

| PR | Contenido |
|---|---|
| #1 | Línea base: CI real (antes Mobile CI fallaba y Backend CI nunca había corrido), CVE corregidas, lockfiles con hashes, gates de seguridad, fuga de `Bearer` en logs corregida |
| #2 | Traza de auditoría de autenticación; release Android publicable (faltaba `INTERNET`, firmaba con debug) |
| #4 | CodeQL, DAST (Schemathesis + ZAP) contra el stack de producción, grype, SBOM, releases automáticos con procedencia firmada |
| #6 | Endurecimiento de prod (`SECRET_KEY`, RD-15, `/admin/` por origen), backups cifrados con simulacro, retención, worker activado, monitoreo (ADR-014) |
| #7 | Semgrep OWASP, plantilla de PR, CODEOWNERS, CHANGELOG, actionlint |
| #8 | Sistema de diseño e internacionalización de la app |
| #9 | Documentación del SGSI (borradores) |
| #10 | Runbooks de operación, `SECURITY.md`, este seguimiento |
| #11 | MFA obligatorio en el Admin; Paso 15 (rotación con detección de reutilización) y límites de tasa en la API |
| #12 | Aprovisionamiento endurecido del VPS y despliegue automático con verificación de procedencia y rollback, ambos probados en CI |
| #13 | Paso 21: renderer dinámico de formularios en Flutter, con paridad servidor ↔ cliente comprobada por un fixture común |
| #21 | Paso 22: captura de visita completa offline (formulario, GPS, fotos, firma) y alta de `visit_attachment` en el push |

**Separación en dos repositorios (2026-10-17, tras v0.2.0):** el monorepo `PMAPP-Org/Seguimiento_Proyectos` queda archivado. El trabajo sigue en dos repositorios, cada uno con su historial y con la misma línea base de CI, seguridad, plantillas, Dependabot y release-please:

| Repositorio | Contenido | Pasos del plan |
|---|---|---|
| [PMAPP-Org/SUNO_server](https://github.com/PMAPP-Org/SUNO_server) (este) | `server/`, `infra/`, `docs/` (incluido el SGSI), `plans/` | backend, infraestructura e integración (24, 25 y la parte de servidor de cada paso) |
| [PMAPP-Org/SUNO_client](https://github.com/PMAPP-Org/SUNO_client) | la app Flutter en la raíz; `contract/` con la copia fijada del contrato; `tool/` con sus lints | carril móvil (14, 16, 18, 23) |

Las rutas `app/…` que citan los pasos anteriores corresponden ahora a la raíz de SUNO_client (`app/lib/…` → `lib/…`, `infra/scripts/lint_*.sh` → `tool/lint_*.sh`). Los dos repositorios se versionan por separado. La compatibilidad entre ellos la dan el contrato (`contract.yml` en el cliente) y la negociación de `schema_version` en `/v1/server/info`.

**Pendiente de terceros:** rol Admin y revisión independiente de los PR (issue #7); aprobación del SGSI por la dirección; validación jurídica de Ley 1581; VPS, dominio, buckets R2 y SMTP.

**Orden de trabajo acordado a continuación:** (1) runbooks y este seguimiento ✔ → (2) MFA en el Admin + Paso 15 ✔ → (3) aprovisionamiento del VPS + workflow de despliegue ✔ → (4) Pasos 21 ✔ → 22 ✔ → 18 (en curso) → 23 ✔ → 24 ✔ → 16 ✔ → 25.

### Lo que falta, verificado contra el código (2026-10-18)

Revisado paso a paso contra lo que hay de verdad en SUNO_server y SUNO_client, no contra este documento:

| Paso | Qué falta | ¿Se puede hacer sin hardware? |
|---|---|---|
| **23** Revisión de cuarentena | En [SUNO_client#4](https://github.com/PMAPP-Org/SUNO_client/pull/4): pantalla, corrección, reintento, descarte con confirmación y conflictos. El PR corrige además dos fallos: un conflicto pisaba la versión del agente, y el reintento reutilizaba el `op_uuid` y nunca podía funcionar. **Falta** el flujo de conflicto contra el backend real (entorno del Paso 14). | Sí, salvo esa prueba |
| **24** Back-office | Hecho en [SUNO_server#12](https://github.com/PMAPP-Org/SUNO_server/pull/12): Admin aislado por organización (probado por HTTP), revisión de visitas, revocación de dispositivos, asignaciones, plantillas, reintento de jobs, exportación CSV/XLSX con límite y derechos del titular. | — |
| **16** TLS y tokens del cliente | Hecho en [SUNO_client#8](https://github.com/PMAPP-Org/SUNO_client/pull/8): `TrustStore` (pinning SPKI con dos pines y caducidad, TOFU con diálogo y bloqueo ante cambio de certificado, verificación antes de enviar la petición), Keychain *ThisDeviceOnly* con migración, `network_security_config.xml`, ATS sin excepciones y re-login limpio ante familia revocada. Falta probarlo en dispositivo y fijar los pines reales cuando exista el dominio oficial. | La prueba en dispositivo, no |
| **25** Suite final | Ya hay tests de aislamiento, presupuesto de queries, traversal, checksum, reuso de token y spoof de `X-Forwarded-Proto`, pero dispersos. Faltan la suite consolidada, el **mapa H-01…H-21 → test** y un script de carga (no hay locust ni k6). | En parte: la carga y las mediciones de dispositivo van fuera de esta máquina |
| **18** (resto) | Subida con la app cerrada (WorkManager/BGTask) y medición en iOS. | No: dispositivo real |
| **14** E2E Fase 0 | Cerrado el 2026-10-29 (ver Paso 14 abajo). | — |
| **Ley 1581 en la app** | Mecánica hecha: aviso de privacidad antes del login con autorización por finalidad ([SUNO_client#13](https://github.com/PMAPP-Org/SUNO_client/pull/13)) y prueba guardada en el servidor (`POST /v1/consents`, [SUNO_server#25](https://github.com/PMAPP-Org/SUNO_server/pull/25)). **Falta** la validación jurídica del texto del aviso. | El texto, no: asesor jurídico |

**Entorno de desarrollo (máquina actual):** no tiene Python 3.12, Flutter ni Docker en marcha. Se verifica con herramientas montadas en un directorio temporal (Python 3.12 con uv, PostgreSQL 16 embebido, Flutter 3.44.9). Los stacks con Docker (DAST, simulacro de backup, monitoreo) solo se verifican en GitHub Actions.

---

## Fase actual: construcción de código continua (emulador diferido)

**Decisión de esta sesión**: dejar de intercalar verificación en emulador por checkpoint (14c se cerró parcialmente — el emulador llegó a booteear pero no había harness de debug para insertar una visita, y cada sesión de emulador cuesta reconquistar RAM manualmente). A partir de aquí: construir código de los pasos restantes con toda su verificación no-emulador (`pytest`/`ruff`/`mypy`, `dart analyze`/`flutter test` headless) y diferir todo lo que exija el emulador/dispositivo real a una fase de testeo dedicada, en bloque, más adelante. Además (continuación 2), se retira la confirmación obligatoria por paso: se ejecuta en continuo, commiteando cada paso verificado, pausando solo en los casos listados en el plan §12 (fallo de verificación no resuelto, ambigüedad de diseño real, o paso siguiente que exige emulador).

- **Paso 14**: 14a ✅ y 14b ✅ cerrados (backend real probado de punta a punta). **14c queda a medio camino** — el emulador booteó pero no se insertó ninguna visita (no existe todavía un harness de debug en `app/lib/main.dart`, que sigue siendo el demo `flutter create` sin modificar). 14c/14d se retoman en la fase de testeo. No bloquean el resto del plan (ver justificación en §12).
- **Grupo C completo desbloqueado**: Pasos 15 (auth hardening), 17 (adjuntos backend), 19 (cola de jobs) y 20 (formularios backend) ya no esperan a 14c/14d — su dependencia real es Paso 7/5/6, todos cerrados (plan §12, "continuación 2"). Los cuatro son construibles ahora, sin emulador.
- **Orden de construcción de esta sesión**: **Paso 20** primero (ya en curso al momento de este ajuste, cero fricción con los otros tres), seguido de 17, 19 y 15 — **20 y 17 ya cerrados; quedan 19 y 15** — cada uno commiteado por separado en cuanto su propia verificación esté en verde, sin pausar a confirmar entre pasos (ver "Fase actual" arriba).
**Cómo mantener este archivo**: al cerrar un paso (commit + comandos de verificación en verde), marcar su casilla aquí y anotar el/los commit(s) correspondientes. Si un paso se reabre por un hallazgo de revisión posterior, anotarlo como sub-ítem bajo el paso original en vez de crear una entrada nueva — el plan no numera "pasos de corrección" aparte.

---

## Diagnóstico de estancamiento (2026-08-03)

La ejecución se detuvo entre el cierre del Paso 13 (2026-08-03) y el Paso 14: hay un archivo sin commitear (`server/suno/core/admin.py`, la tarea 1 del Paso 14) pero ningún commit posterior. Causa raíz identificada: el Paso 14 original exige Docker completo + emulador Android + Flutter corriendo a la vez, y esta máquina tiene 7.4 GB de RAM totales con Docker limitado a ~900 MB/1 CPU y el AVD `visitacampo_e2e` reservando 2 GB él solo — combinación que no cabe en la memoria disponible (coincide con los `Out of memory`/hangs ya registrados en los Pasos 11–13 más abajo). Detalle completo, regla de secuenciación nueva, el Paso 14 reescrito en checkpoints (14a–14e) y las metas intermedias A–D: [visitacampo-construccion.md §12](visitacampo-construccion.md#12-ajuste-post-diagnóstico-2026-08-03--restricción-de-entorno-resecuenciación-y-metas-intermedias).

### Checklist de entorno (correr antes de cualquier checkpoint que use Docker o el emulador)

- [ ] ¿Cuánta RAM libre hay ahora mismo? (`Get-CimInstance Win32_OperatingSystem | Select FreePhysicalMemory` en PowerShell). Si hay menos de ~2 GB libres, cerrar navegador/IDE pesado antes de continuar.
- [ ] ¿Está el checkpoint anterior realmente cerrado (Docker abajo / emulador cerrado según corresponda) antes de levantar el siguiente? Nunca Docker completo + emulador + `flutter test` a la vez.
- [ ] Si `flutter test`/`flutter analyze` falla con errores nativos de memoria: reintentar una vez, y si persiste usar `--concurrency=1` (mitigación ya validada en el Paso 13).

### Metas intermedias (Pasos 14–25)

- [ ] **Meta A — Fase 0 cerrada de verdad**: Paso 14 vía checkpoints 14a ✅ (`43e4c29`) → 14b ✅ (`2a5ee36`) → **14c (siguiente)** (cliente solo) → 14d (integración real) → 14e (documentar y cerrar).
- [ ] **Meta B — Demo interna funcional**: Pasos 17, 20 → 18, 21 → 22. No dependen de 15/16/19; se priorizan porque producen el primer resultado mostrable (formulario + foto + GPS + sync visible).
- [ ] **Meta C — Endurecimiento de seguridad**: Pasos 15, 19 → 16.
- [ ] **Meta D — Cierre MVP**: Pasos 23, 24 → 25 (prueba de carga de 50 dispositivos: ejecutar fuera de esta máquina, ver §12).

## Cómo continuar en una nueva sesión

**Modo de ejecución vigente (2026-08-03, continuación 2): construcción continua, sin confirmación obligatoria por paso.** El modo "paso a paso, con confirmación explícita" de la revisión anterior aplicaba al riesgo de las sesiones de emulador/Docker (caras de RAM, valía la pena revisar antes de seguir); ese riesgo no existe en pasos de construcción pura de backend/Dart headless. Se mantiene la unidad de **checkpoint** (14a, 14b, ...) donde un paso esté desglosado, pero ya no se pausa a pedir aprobación entre pasos/checkpoints salvo los casos listados abajo.

Para cada paso (o checkpoint) del plan (`visitacampo-construccion.md`):

1. Releer la sección correspondiente en `visitacampo-construccion.md` (tareas, comandos de verificación, criterios de salida — y §12 si el paso tiene una nota de secuenciación de entorno) — no asumir de memoria. No hace falta releer el plan completo, solo el bloque del paso.
2. Correr el checklist de entorno de arriba si el checkpoint usa Docker y/o el emulador (en fase de construcción, normalmente no aplica).
3. Implementar el paso/checkpoint completo (código + tests) — delegar a un subagente con el bloque del paso como contexto autocontenido cuando el paso sea sustancial, para mantener esta sesión liviana en tokens (ver "harness engineering" en plan §12).
4. Correr los comandos de verificación propios **y** la suite relevante con alcance acotado al módulo tocado primero; la suite completa (`pytest`/`ruff`/`mypy`, `flutter analyze`/`flutter test`, `ci_local.sh`) se reserva para el cierre de una Meta — en verde de verdad, no asumido.
5. Hacer commit (mensaje descriptivo, ver convención en `README.md`).
6. Actualizar este archivo: marcar la casilla, anotar el/los commit(s), actualizar la tabla de "Resumen" y la fecha de "Última actualización".
7. **Continuar directamente con el siguiente paso/checkpoint** — se pausa a pedir confirmación solo si: el paso siguiente exige emulador/dispositivo real (se salta a la fase de testeo, no se pregunta), una verificación falla sin resolverse tras diagnóstico razonable, aparece una ambigüedad de diseño real no cubierta por doc 08, o se cierra una Meta completa (checkpoint natural de resumen).

El **orden de construcción vigente es Paso 20 → 17 → 19 → 15** (Grupo C completo, ver "Fase actual" arriba), seguido del Grupo D móvil (18/21/16) cuando corresponda. El Paso 14 (checkpoints 14c/14d) queda diferido a la fase de testeo en emulador.

---

## Fase 0 — Cimientos

### Track Infraestructura

- [x] **Paso 0** — Inicialización del monorepo y control de versiones
  `c98f177` Inicializa monorepo VisitaCampo: estructura app/server/infra/docs
- [x] **Paso 1** — Contrato de API v1 (OpenAPI 3.1 + esquemas Pydantic)
  `fccfe9d` Define el contrato de API v1 en OpenAPI 3.1 (Paso 1)
  `a39923e` Corrige hallazgos de revisión del Paso 1 (contrato API v1)
- [x] **Paso 2** — Docker Compose de desarrollo (Caddy, Postgres, esqueleto de servicios)
  `d16443f` Añade Docker Compose de desarrollo: Caddy, Postgres, esqueleto de servicios (Paso 2)
- [x] **Paso 3** — Pipelines de CI y gates de seguridad/calidad
  `07ff987` Añade pipelines de CI y gate RD-01 anti-bypass TLS (Paso 3)
  `e800a5c` Corrige alcance del allow-list de TrustStore en el lint RD-01 (Paso 3)
  `2e349af` Exige postgres real en CI: services block + VISITACAMPO_REQUIRE_DB=1

### Track Backend (Django)

- [x] **Paso 4** — Esqueleto del backend: Django 5 + Django Ninja + settings + Argon2
  `416100a` Crea el esqueleto del backend: Django 5 + Django Ninja + Argon2 (Paso 4)
- [x] **Paso 5** — Modelo de datos núcleo y migración inicial
  `90fd888` Añade el modelo de datos núcleo y la migración inicial (Paso 5)
- [x] **Paso 6** — RequestContext, funciones de política puras y `scoped_qs`
  `7c11875` Añade el núcleo de autorización: RequestContext, políticas y scoped_qs (Paso 6)
  `6e6b091` Evita que el caso negativo del test de arquitectura escriba en producción
- [x] **Paso 7** — Autenticación mínima: login + JWT + registro de dispositivo
  `f53017d` Añade autenticación mínima: login, JWT Ed25519 y refresh hasheado (Paso 7)
  `5f6a7f8` Cierra logout: revoca todas las familias vivas del dispositivo, no solo la presentada
- [x] **Paso 8** — Endpoint `POST /v1/sync/push` (aplicación transaccional síncrona)
  `fa0834a` Añade el motor de sincronización: POST /v1/sync/push (Paso 8)
  `6979f4e` Corrige hallazgos C-1/C-2/I-1 de la revisión del Paso 8 (surrogates Unicode no emparejados, floats no finitos en lat/lon/accuracy_m/altitude_m, manejadores de error para que ningún /v1/* responda el 500 desnudo de Django)
- [x] **Paso 9** — Endpoint `GET /v1/sync/pull` (cursor incremental, tombstones, bootstrap)
  `bdee2b0` Añade GET /v1/sync/pull y GET /v1/sync/bootstrap (Paso 9)

### Track Móvil (Flutter)

- [x] **Paso 10** — Esqueleto Flutter: arquitectura en capas, freezed, Riverpod, CI
  `82af44c` Crea el esqueleto Flutter: arquitectura en capas, freezed, Riverpod (Paso 10)
- [x] **Paso 11** — Almacén local: Drift + SQLCipher, escritor único, migraciones
  `169694a` Añade el almacén local: Drift + SQLCipher, escritor único, migraciones (Paso 11)
- [x] **Paso 12** — `SyncEngine`: dominio puro del protocolo de sync (outbox, CAS, cursor)
  `6841bc7` Añade el SyncEngine: dominio puro del protocolo de sync (Paso 12)
- [x] **Paso 13** — Autenticación cliente mínima + base de TLS estricto
  `c1e4b4d` Añade autenticación cliente mínima + base de TLS estricto (Paso 13)

### Integración

- [x] **Paso 14** — Integración end-to-end: cierre de Fase 0 (checkpoints 14a–14e, ver §12 del plan). **Cerrado el 2026-10-29**: 14c–14e con la prueba automática de [docs/testing/e2e-fase0.md](../docs/testing/e2e-fase0.md) ([SUNO_server#43](https://github.com/PMAPP-Org/SUNO_server/pull/43) y la rama `feat/e2e-fase0` de SUNO_client). Una visita creada en modo avión en el emulador API 36 llega al servidor al reconectar, con TOFU real y settings de producción; dos ejecuciones seguidas en verde (`version=1`, `change_seq=2`). Lo que sigue debajo sobre 14c/14d describe el intento de agosto y queda como historia.
  - [x] 14a — Registrar Visit/VisitAttachment/SyncOpLog en Admin
    `43e4c29` Registra Visit/VisitAttachment/SyncOpLog en Django Admin (Paso 14, checkpoint 14a)
  - [x] 14b — Backend solo, sin emulador
    `2a5ee36` Reduce memory_cost de Argon2 en dev.py para máquinas con RAM escasa (Paso 14, checkpoint 14b)
    Verificado con `manage.py runserver` (127.0.0.1:8000) contra el `db` de `docker compose` ya corriendo — **no** se activó el placeholder Docker del servicio `api` (sigue como placeholder de `infra/docker-compose.yml`, `sleep infinity`; construir su imagen es scope de un paso futuro si hace falta correrlo en contenedor, no bloqueante aquí). Flujo real por `curl`: `POST /v1/auth/login` → JWT real; `POST /v1/sync/push` de una visita → `status: applied`, `server_version: 1`; `GET /v1/sync/pull?cursor=c1:00…0` → devuelve la visita con `change_seq` correcto; confirmado en BD que `admin.site.is_registered(Visit)` es `True` y los datos persistidos coinciden. Bloqueo encontrado y resuelto en el camino: Argon2 fallaba con `HashingError: Memory allocation error` por falta de RAM real (~350-450 MB libres) — mitigado con `DevArgon2PasswordHasher` (memory_cost 19 MiB, solo dev.py, ver commit).
  - [~] 14c — Cliente solo, sin backend — **diferido a la fase de testeo**: el emulador `visitacampo_e2e` booteó correctamente (con Docker Desktop detenido para liberar RAM: ~290 MB → ~900 MB libres), pero no se insertó ninguna visita porque `app/lib/main.dart` sigue siendo el demo `flutter create` sin modificar (no existe el harness de debug que la tarea supone). Retomar en la fase de testeo, momento en el que ya debería existir código de dominio adicional (Meta B) que dar de alta ahí también.
  - [ ] 14d — Integración real (ambos a la vez) — diferido a la fase de testeo
  - [ ] 14e — Documentación y cierre — diferido a la fase de testeo

---

## Fase 1 — MVP

### Backend

- [x] **Paso 15** — Endurecimiento de autenticación: rotación, detección de reuso, rate limiting
  Rotación con `SELECT FOR UPDATE`, ventana de gracia de 30 s y revocación de toda la familia ante reuso (con auditoría); rate limiting sobre PostgreSQL en login, refresh y presign (`429` + `Retry-After`); trabajo de hash uniforme en el login; logs de auth sin secretos. Además, MFA obligatorio en el Admin (django-otp). Verificación: `test_rotation.py` (incluye concurrencia con hilos), `test_rate_limit.py`, `test_admin_mfa.py`; 701 tests en verde.
- [x] **Paso 17** — Adjuntos backend: `BlobStore`, presign/commit, verificación
  `076567e` Añade el carril de adjuntos: BlobStore, presign/commit verificado y GC (Paso 17)
- [x] **Paso 19** — Cola de trabajos: `SKIP LOCKED` + lease + heartbeat + reaper
  `3b06073` WIP: cola de trabajos (Paso 19) — commit sin revisión previa
  Revisado y cerrado en la línea base de seguridad: ruff/mypy y 5 tests que fallaban en el WIP corregidos (PR #1); el worker pasa de placeholder a servicio real en Compose, con re-aseguramiento periódico de los periódicos (bug: una organización creada tras arrancar el worker nunca los recibía) y el periódico nuevo `security.purge_logs` (PR #6). Criterios de salida verificados en CI: `test_kill9` (H-12), `test_toctou` (H-13, con el test endurecido contra intercalados), `test_scrub` (H-17) y el DAST, que comprueba que el worker procesa la cola en el stack de producción. Backups: decididos como tarea de despliegue (`infra/backup/`, con simulacro de restauración en CI), como prevé la tarea 9.
- [x] **Paso 20** — Formularios declarativos: `form_template` + JSON Schema versionado
  `1268240` Añade formularios declarativos: DSL restringido + meta-schema versionado (Paso 20)

### Móvil

- [x] **Paso 16** — Autenticación cliente completa: `TrustStore`, TOFU explícito, pinning SPKI ([SUNO_client#8](https://github.com/PMAPP-Org/SUNO_client/pull/8); falta la prueba en dispositivo y los pines reales del dominio oficial)
- [ ] **Paso 18** — Adjuntos móvil: subida en segundo plano con reintento (en curso: cola, reintento y streaming hechos en [SUNO_client#3](https://github.com/PMAPP-Org/SUNO_client/pull/3); falta la subida con la app cerrada y su medición en dispositivo)
- [x] **Paso 21** — Renderer dinámico de formularios en Flutter
- [x] **Paso 22** — Captura de visita: UI de formulario + GPS + fotos + firma (falta la prueba manual en emulador)
- [ ] **Paso 23** — UI de conflictos: `quarantine` y reenvío (en curso: [SUNO_client#4](https://github.com/PMAPP-Org/SUNO_client/pull/4); falta el flujo contra el backend real)

### Integración final y cierre

- [x] **Paso 24** — Django Admin personalizado (back-office) + exportación CSV/Excel. Aislamiento por organización en todo el Admin (H-16 probado por HTTP), revisión de visitas (`VisitReview`), revocación de dispositivos, asignaciones con `change_seq`, publicación de plantillas validada, reintento de jobs, exportación CSV/XLSX con límite de 10 000 filas y neutralización de fórmulas, y derechos del titular (consulta y supresión por anonimización; ver `docs/seguridad/tratamiento-datos-personales.md`). Todas las acciones pasan por `backoffice/services.py` (política + auditoría).
- [ ] **Paso 25** — Suite de seguridad, prueba de carga y validación de criterios de aceptación MVP (en curso: suite y mapa H-01…H-21 automatizados, workflow de carga listo; faltan su primera ejecución y las mediciones en dispositivo, ver [`docs/seguridad/verificacion-mvp.md`](../docs/seguridad/verificacion-mvp.md))
  - **2026-11-28, #85 (rama `perf/sync-push`, sin integrar):** las 6 corridas semanales de `load.yml` fallaron (p95 de la ráfaga entre 2,33 y 4,26 s).
    - **Diagnóstico:** el lock por organización serializa la ráfaga y, dentro del lock, había un `INSERT` por alta.
    - **Cambio:** [ADR-0041](../docs/adr/0041-ingesta-por-grupos-y-carga-abierta.md).
      - Altas consecutivas en un `INSERT … SELECT FROM unnest` con el mismo lock.
      - Antes del lock, solo trabajo puro.
      - Fase abierta (Poisson, 1 push/s × 10 min) que bloquea con p95 < 1,5 s y p99 < 3 s; la ráfaga queda como reporte.
      - Histograma `suno_sync_push_duration_seconds` y alerta `SyncPushSlow` (disparador de ADR-0010).
    - **Local, misma sesión:** ráfaga p95 3,1–3,3 → 1,8–2,4 s; abierta p95 0,13 → 0,10 s.
    - **Verificación:** suite completa 2468 passed (con `infra/load` montado, tras la revisión); ruff, mypy, `makemigrations --check`, `check --deploy`, `check_naming.py`, `check_findings_map.py`, `check_lockfiles.py`, promtool y amtool limpios.
    - **Pendiente:** la primera corrida de `load.yml` con el criterio nuevo tras integrar.
    - Issues aparte: #113 (502 de la ráfaga del 02-11) y #118 (answers sin validar en un update sobre un alta del mismo lote, corregido en la rama).

---

## Fuera de alcance de este plan (roadmap, sin desglosar)

Ver [visitacampo-construccion.md §9](visitacampo-construccion.md#9-roadmap-de-alto-nivel--fase-2-y-fase-3-fuera-de-alcance-de-este-plan): Fase 2 (multi-tenant real, reportes PDF, push, mapa offline, SPA de back-office, Postgres gestionado, webhooks, miniaturas, PostGIS) y Fase 3 (réplica de lectura, CDN, observabilidad, blue/green, SSO/MFA, auditoría exportable, tracking GPS continuo, mTLS, extracción de servicio de ingesta). No se activan por calendario, solo por disparador observable — no forman parte de este seguimiento.

---

## Resumen

| Fase | Pasos completados | Total |
|---|---|---|
| Fase 0 | 15 (Pasos 0–14) | 15 (Pasos 0–14) |
| Fase 1 | 8 (Pasos 15, 16, 17, 19, 20, 21, 22, 24) | 11 (Pasos 15–25) |
| **Total** | **23** | **26** |

Las Fases A, B y C (posteriores a este plan) se siguen en «Estado al 2026-10-29», arriba.

**Estado del Paso 18 (móvil, en curso; [SUNO_client#3](https://github.com/PMAPP-Org/SUNO_client/pull/3))**:
- **Hecho y verificado** (`flutter test` 175 passed, cobertura 84,5 %):
  - cola de subida con estado persistente (esquema Drift v5, con test de migración v4→v5);
  - backoff exponencial con jitter, que sobrevive a reiniciar la app;
  - fallos transitorios separados de los permanentes;
  - recuperación de subidas interrumpidas;
  - `PUT` en streaming con el archivo cerrado siempre en `finally`. **H-05 queda mitigado en el cliente**, con un test que cuenta aperturas y cierres, incluido un cliente HTTP que abandona el cuerpo;
  - planificador en primer plano (al iniciar sesión, al volver a primer plano, cada minuto y al guardar);
  - independencia del outbox de datos, probada en los dos sentidos: **criterio de salida cumplido**.
- **Comandos de verificación del plan:** (a) subida correcta → `uploaded`; (b) fallo de red → backoff sin bloquear el resto de la cola; (c) `already_present` → `uploaded` sin subir bytes. Están en `test/core/attachments/` de SUNO_client.
- **Pendiente para cerrar el paso:**
  - la subida con la app cerrada o suspendida mucho tiempo (WorkManager en Android, BGTaskScheduler en iOS), que exige un plugin nativo;
  - la **medición en dispositivo real**, sobre todo en iOS (riesgo de doc 08 §9).

  Sin ellas, la cola se retoma en el siguiente arranque y no se pierde nada.
- **Decisiones:**
  - (a) No se envía `visit_id` al presign (es opcional en el contrato). Con él, la cuota por visita exigiría que la visita ya estuviera en el servidor, y eso ataría esta cola al push de datos.
  - (b) "Sincronizar" fuerza un intento inmediato (ignora el backoff y reintenta las fallidas). Los disparos automáticos respetan el backoff.
  - (c) 401/403 son transitorios: el token se renueva, y una URL firmada caducada se vuelve a pedir.

**Estado de verificación del Paso 22 (móvil + servidor, último paso cerrado)**:
- **Pruebas:** `flutter test` **159 passed**, cobertura 83,3 → 83,6 %; `dart analyze` y los tres lints limpios. Servidor: `pytest` completo **715 passed**, `ruff` y `mypy` limpios.
- **Atomicidad:** visita + adjuntos + outbox + cola de subida se guardan en una transacción. El test fuerza un fallo a mitad y comprueba que no queda nada (`test/core/capture/visit_capture_test.dart`).
- **UI optimista:** la visita aparece en la pantalla de inicio en cuanto se guarda, con estado *Pendiente* y sus adjuntos por subir, sin red.
- **Prueba preliminar de carga:** 50 visitas × 10 fotos (500 adjuntos, 550 operaciones) sin degradación. Se compara el tiempo medio de las 10 últimas contra las 10 primeras. La validación completa es el Paso 25.
- **Pendiente:** la prueba manual en emulador (sin emulador en esta máquina). La subida automática con reintento llegó después, en el Paso 18 (SUNO_client#3).

**Hallazgos del Paso 22** (corregidos):
- (1) **El servidor no creaba nunca un `visit_attachment`**: el push los rechazaba como `unsupported_entity` aunque el contrato los declara. Una respuesta de foto o firma guardaba un `id` que no apuntaba a nada. Ahora el push acepta su **alta** (`sync/payloads.py`, `services.py`, `sql.py`):
  - payload sellado;
  - la visita tiene que existir y estar viva en la organización, o crearse antes en el mismo lote;
  - si no, `not_found` sin tumbar el lote;
  - idempotencia, y conflicto con su `server_row`;
  - `update`/`delete` se rechazan con detalle.
- (2) **El cliente leía `server_row` como si fuera el `data` de la visita.** El contrato lo envía como `{entity, data}`, y los tests usaban la forma equivocada. Un `conflict` real lanzaba un `TypeError` dentro de la transacción y la operación quedaba atascada en `inflight`. Ahora se interpreta como `EntityRecord`; si no tiene esa forma, la op va a cuarentena con motivo.
- (3) **El outbox se ordenaba solo por `createdAt`**, que Drift guarda con precisión de segundos. Una visita y sus adjuntos empataban y el adjunto podía viajar antes que su visita. Desempata el `rowid` (orden de inserción).
- (4) **La subida de adjuntos fijaba `image/jpeg`**, y la firma es PNG: el servidor la habría rechazado por magic bytes. La cola guarda ahora el MIME de cada archivo (`attachment_queue.mime`, esquema v4).

**Decisiones de diseño registradas (Paso 22)**:
- (a) **Solo viajan las respuestas de campos visibles** y los adjuntos referenciados. Una foto repetida antes de guardar no se crea.
- (b) **La firma es un lienzo propio** (`SignaturePad`, PNG con tinta y papel fijos) y no un paquete externo: menos dependencias que auditar.
- (c) **Fotos adicionales** fuera de la plantilla, para el caso "10 fotos por visita".
- (d) **Tabla local `visit_attachments`** (esquema v4, con test de migración v3→v4) que enlaza cada adjunto con su fila de subida. Es lo que permite mostrar "sincronizada con fotos por subir".

**Estado de verificación del Paso 21 (móvil)**:
- **Pruebas:** `flutter test` **140 passed**; cobertura de líneas 83,3 % (gate 75 %). `dart analyze` limpio. En el servidor, `pytest suno/forms suno/sync` 236 passed.
- **Paridad servidor ↔ cliente:** `server/openapi/fixtures/forms_parity.json` es la fuente única de casos. Lo ejecutan `forms/tests/test_parity.py` y `app/test/core/forms/parity_test.dart`, y ambos coinciden en los 35 casos:
  - 2 plantillas válidas con 9 combinaciones de respuestas: visibilidad y violaciones idénticas;
  - 26 plantillas inválidas, rechazadas por los dos lados, entre ellas `op: eval`/`system`, claves extra, literal estructurado, referencia hacia delante o a sí mismo, regex, dialecto `@2` y profundidad excesiva.
- **Comandos de verificación del plan:**
  - render de cada tipo de campo (`test/ui/forms/`);
  - expresiones condicionales `eq`, `in`, `and(gt, ne)`, `not(is_empty)` y `or(gte, is_not_empty)` cambiando valores en pantalla;
  - plantilla mal formada → resultado tipado, nunca excepción (incluido un JSON de 5000 niveles);
  - inyección de expresión rechazada sin evaluarse;
  - **regresión de H-11** (`form_template_repository_test.dart`): al llegar la v2, una visita nueva usa la v2 y la caché de la plantilla se invalida explícitamente; una visita que referencia la v1 la sigue leyendo.
- **Criterio de salida "cero ejecución dinámica":** `infra/scripts/lint_no_dynamic_code.sh` es un gate nuevo en `mobile.yml` y `ci_local.sh`. Prohíbe `dart:mirrors`, `Function.apply`, `noSuchMethod`, `spawnUri` y la evaluación de JavaScript en toda `app/lib`.

**Decisiones de diseño registradas (Paso 21)**:
- (a) **Parser escrito a mano en vez de `freezed`.** El meta-schema necesita rechazar claves extra y no convertir tipos, y `json_serializable` no hace ninguna de las dos cosas. Los modelos son clases selladas inmutables, y el `switch` del renderer sobre ellas es exhaustivo: un tipo de campo nuevo no compila hasta tener su widget.
- (b) **El cliente es más estricto que Pydantic** (`"true"` no es `true`). Esto no rompe nada porque el servidor guarda la definición normalizada (`model_dump`).
- (c) **Caché indexada por `(org_id, template_version_id)`.** Se invalida al recibir cualquier versión de la plantilla. Los tombstones marcan `deleted_at` en vez de borrar, para que una visita histórica siga siendo interpretable.
- (d) **Una definición corrupta en disco se borra** y fuerza un pull completo (`resetCursor`). Una de un dialecto desconocido no se borra: la app pide actualizarse.
- (e) **Las filas `form_template_version` que no cumplen el contrato se ignoran** sin bloquear el pull, para no envenenar la sincronización de visitas.
- (f) **Foto, firma y ubicación se capturan fuera del renderer**, a través de `FormMediaDelegate`. El renderer solo guarda el identificador. La captura real y la integración en `CaptureScreen` son el Paso 22.

**Estado de verificación del Paso 17 (backend)**: `pytest server/` **553 passed** (+744 subtests) contra PostgreSQL real (452 antes de este paso: +101 tests nuevos), `ruff check server/` y `mypy server/ --config-file server/pyproject.toml` limpios, `manage.py makemigrations --check --dry-run` sin cambios y `manage.py check` sin incidencias — el paso **no añade ninguna tabla**: `Blob` y `VisitAttachment` ya existían desde el Paso 5. Los comandos de verificación del plan corren de verdad, en `attachments/tests/`: (a) presign de un `sha256` ya existente → `already_present: true`, sin URL y **sin tocar el object storage**; (b) commit con checksum que no coincide con el `HEAD` real → `422 attachment_checksum_mismatch` y el `Blob` **no** se registra (ídem para el tamaño); (c) commit válido → `Blob` creado, y doble commit idempotente devolviendo la misma fila byte a byte. Más: **test de traversal explícito** con 15 familias de entrada hostil (`../`, rutas absolutas POSIX y Windows, UNC, URL-encoding, byte nulo, mayúsculas, longitud incorrecta) contra `bucket_key_for()` y contra la resolución de ruta del adaptador local, comprobando además que no se crea nada en el filesystem; y **test de concurrencia** (`TransactionTestCase` + `ThreadPoolExecutor`) con dos y con ocho commits simultáneos del mismo `sha256`: todos resuelven sin error de constraint, queda **una** fila y **exactamente uno** reporta haberla creado.

**Criterios de salida del Paso 17, uno a uno**: **H-08 mitigado por construcción** — el registro es `bulk_create(ignore_conflicts=True)` (= `INSERT ... ON CONFLICT DO NOTHING`) sobre `sha256`, sin `select_for_update`, y un test comprueba sobre el modelo real que `blob` no tiene **ningún** campo mutable que perder (los cinco campos son los de doc 08 §4.4 y cuatro son `editable=False`); si alguien añadiera un `latest_version`/`estado`/`updated_at`, ese test lo detendría. **H-06/H-21 mitigados** — la única función que compone una ruta es `bucket_key_for()` y solo acepta 64 caracteres `[0-9a-f]`; el nombre de descarga se genera localmente (`{uuid}.{ext}` desde el MIME ya verificado) y el API **no tiene por dónde recibir un nombre de archivo**, porque el contrato no declara ese campo. **H-05 no reproducida** — los bytes nunca pasan por el API (`PUT` directo a URL prefirmada); el servidor solo hace `HEAD` y lee 16 bytes de prefijo para el sniffing, con el stream cerrado en `finally` (verificado por un doble que cuenta cierres).

**Decisiones de diseño registradas (Paso 17)**: (a) **paquete Python, no app de Django** (`server/suno/attachments/`), mismo criterio que `forms/` del Paso 20 — no hay tablas nuevas que migrar; (b) se añade **`boto3`** a `requirements.txt` en vez de implementar SigV4 a mano: el resultado de una firma es un hash, o coincide byte a byte o el store devuelve `403` sin decir por qué, y una implementación propia sin un R2 real contra el que contrastarla daría un backend que **pasa en local y falla en producción** — además `generate_presigned_url` firma **sin red**, así que `S3BlobStore` se prueba offline de verdad (URL real, `X-Amz-SignedHeaders`, caducidad, firmas distintas para contenidos distintos) y solo `head`/`read_prefix`/`list_objects`/`delete` usan un doble del cliente; (c) **la verificación del checksum es real y no un gesto**: el presign firma `x-amz-checksum-sha256`, de modo que S3/R2 rechazan el `PUT` cuyo cuerpo no case y devuelven ese checksum en el `HEAD` (`ChecksumMode=ENABLED`) — el servidor compara contra un valor que calculó el object storage, no contra algo que le contó el cliente, y un `HEAD` **sin** checksum certificado se rechaza igual ("no he podido comprobarlo" no es "está bien"); (d) el puerto tiene **seis** métodos y no los tres del plan (`read_prefix` para el sniffing de la tarea 5, `list_objects`/`delete` para el GC de la tarea 7) y **todos hablan de `sha256`, nunca de claves**, que es lo que cierra H-06/H-21 por construcción; (e) se distingue `attachment_checksum_mismatch` (checksum/tamaño) de `validation_error` (MIME fuera de allow-list o magic bytes que no casan), como el propio contrato enumera en el `422` del commit — para el cliente son acciones distintas; (f) se añade `blob_registry()` a `core/scoping.py` como **tercera excepción documentada** de ADR-011 (junto a `get_organization`/`get_app_user`), la que el docstring de `NotOrgScopedError` ya anticipaba desde el Paso 6: `Blob` no tiene `org_id` a propósito (RD-08) y la autorización de descarga se resuelve por `visit_attachment`, que sí lo lleva — se deja **sin parámetro `ctx`** deliberadamente, para que la firma no sugiera un aislamiento que no aplica; (g) cuota **acumulada por visita** (200 MiB) además del tope por archivo (25 MiB), anunciada en `ServerCapabilities` (cuyo esquema declara `additionalProperties: true`) para que el cliente no gaste datos móviles en una foto que va a ser rechazada; los adjuntos con tombstone no ocupan cuota; (h) el GC separa la **decisión pura** (`unconfirmed_sha256`, probable sin store ni BD ni esperar 24 h) del cableado, y **nunca borra un objeto cuya clave no revierta a un `sha256` válido** — un backup que comparta bucket no es basura de este job.

**Diferido explícitamente del Paso 17**: el *rate limiting* que el contrato anota sobre `/v1/attachments/presign` ("Endpoint rate-limited, ADR-008") **no se implementa aquí**. El proyecto no tiene todavía ninguna infraestructura de throttling — ni siquiera para `login`, que es donde ADR-008 la exige primero y que es alcance del **Paso 15**—, y montarla solo en este endpoint dejaría la del login sin hacer y dispersaría la política en dos sitios. Queda anotado en el docstring de `attachments/api.py` y es trabajo del Paso 15.

**Estado de verificación del Paso 20 (backend, paso anterior)**: `pytest server/` **452 passed** (+634 subtests) contra PostgreSQL real, `ruff check server/` y `mypy server/ --config-file server/pyproject.toml` limpios, `manage.py makemigrations --check` sin cambios (el paso no altera ninguna columna: la validación vive en `FormTemplateVersion.clean()` y en el paquete nuevo `suno/forms/`). Los tres comandos de verificación del plan corren de verdad: plantilla mal formada rechazada al publicar (`forms/tests/test_templates.py`), `answers` fuera del schema rechazada en el push con `code: validation_error` y `details {"field": "answers.<clave>", "reason": ...}` (`sync/tests/test_push_answers.py`), retrocompatibilidad histórica verificada con dos versiones incompatibles de la misma plantilla, y test de seguridad de H-06/RD-06 con 10 expresiones hostiles (`{"op": "eval"...}`, llamadas a función, acceso a atributos, regex) todas rechazadas al validar la plantilla y **nunca evaluadas**, más una comprobación por AST de que el paquete no contiene `eval`/`exec`/`compile`/`__import__` ni importa `os`/`subprocess`/`pickle`.

**Entorno**: se levantó **solo** el servicio `db` (`docker compose -f infra/docker-compose.yml -f infra/docker-compose.override.dev.yml up -d db`, patrón del Paso 14b), nunca el stack completo; RAM libre al arrancar ~1.3 GB. El contenedor `infra-db-1` se deja **corriendo** para los Pasos 19/15 (el Paso 17 lo reutilizó sin reiniciarlo). El Paso 17 **no levantó MinIO** pese a estar ya declarado en el override de desarrollo: `LocalFsBlobStore` cubre la suite de integración y `S3BlobStore` se firma sin red, así que un contenedor más habría costado RAM sin añadir cobertura. Las variables `POSTGRES_*` de `infra/.env` se exportan al entorno del shell con `POSTGRES_HOST=localhost` para que `pytest` alcance el contenedor (sin ellas, `dbsupport.SKIP_REASON` salta los tests de integración en silencio).

**Decisiones de diseño registradas (Paso 20)**: (a) el DSL de visibilidad es **JSON con discriminador `op`**, no un lenguaje de expresiones en texto — sin gramática no hay parser que desbordar; (b) referencias **solo hacia atrás**, lo que hace el grafo de dependencias acíclico por construcción; (c) se descarta `schema_unsupported` como código de rechazo de `answers` (en este contrato significa "no hablo tu versión del protocolo" y pararía la sincronización entera por un campo fuera de rango) en favor de `validation_error`; (d) **sin API pública de CRUD de plantillas en el MVP** — el contrato de Paso 1 no la declara y el back-office es el Django Admin del Paso 24 sobre `forms.services.publish_version()`; (e) sin expresiones regulares en el meta-schema (ReDoS); (f) una definición vacía (`{}`, las filas anteriores a este paso) significa "sin esquema declarado" y no restringe `answers`, para no invalidar dato histórico. Todas están escritas en el código, no solo aquí.

**Estado de verificación del último paso cerrado del carril móvil (Paso 13)**: `flutter analyze app/` limpio; `flutter test app/` **51/51** verde (ejecutado con `--concurrency=1`, ver nota de entorno abajo) — incluye el consumo real de `/v1/auth/login|refresh|logout` y `/v1/server/info` (`AuthApiClient`), el dominio de sesión (`AuthController`: login/logout, refresh single-flight, un único reintento tras 401 sin loop) y el rechazo por defecto de un certificado autofirmado real sin ningún bypass (`tls_default_rejects_invalid_cert_test.dart`, servidor HTTPS real en loopback). `infra/scripts/lint_no_tls_bypass.sh` (RD-01) **OK**: 48 archivos `.dart` escaneados, sin bypass de TLS fuera de `TrustStore`. El archivo de diagnóstico temporal `_diag_socket_smoke_test.dart` (usado para depurar el hang de `bindSecure` con el fixture autofirmado) se eliminó tras confirmar que el test real ya cubre ese caso de forma estable. `ci_local.sh` completo no se corrió hasta el final esta vez: con concurrencia por defecto, el paso `flutter test app/` de ese script quedó colgado más de 15 minutos sin producir salida (mismo tipo de fallo de hilos que motivó el `--concurrency=1` — ver nota de entorno); se detuvo la ejecución en background y se dio por válida la verificación directa de los comandos propios del Paso 13, ya que este paso no toca `server/`.

**Estado de verificación del Paso 12 (referencia)**: `flutter test app/` **28/28** verde — incluye los 4 casos obligatorios de doc 08 §8 (idempotencia, backoff exponencial con reloj falso, conflicto sin merge de 3 vías, `409 cursor_expired` → bootstrap automático), la máquina de estados del outbox probada en aislamiento (Dart puro, sin BD), y la primera migración real del esquema local (v1→v2, con datos de ejemplo). `flutter analyze app/` limpio, `ci_local.sh` **PASS=9 SKIP=0 FAIL=0**.

**Hallazgos de este paso**: (1) `json_serializable` esperaba claves JSON camelCase en vez del snake_case real del contrato — el mismo bug ya existía sin detectar en el `Visit` del Paso 10 (su test de roundtrip solo se comparaba consigo mismo). Corregido globalmente con `field_rename: snake` en `app/build.yaml`, más un test de regresión que parsea JSON snake_case real. (2) `OutboxInflight` no arrastraba el contador de intentos de backoff al transicionar desde `pending`.

**Hallazgo del Paso 11** (referencia): `sqlcipher_flutter_libs`/`sqlite3_flutter_libs` (los paquetes que ADR-002 nombra literalmente) están descontinuados desde `sqlite3` v3.x — el cifrado SQLCipher se activa ahora vía `pubspec.yaml: hooks.user_defines.sqlite3.source: sqlcipher`. Verificado funcionando de extremo a extremo en este host Windows.

**Entorno de desarrollo, actualizado en sesiones recientes**: Flutter 3.44.8 stable + Android SDK (cmdline-tools, licencias aceptadas) instalados y en el PATH de usuario; Docker Desktop instalado con el daemon corriendo; PATH de usuario también incluye el directorio de scripts de pip (`ruff`/`mypy`/`pytest` ejecutables directamente). `riverpod_generator` quedó fuera del stack móvil por un conflicto de versiones con `freezed`/macros — documentado en `app/DEPENDENCIES.md`. Sigue sin haber emulador/dispositivo Android configurado en esta máquina (relevante para Paso 14 en adelante).

**Nota de entorno (Paso 13)**: esta máquina tiene poca RAM física (~7.4 GB, con frecuencia menos de 1 GB libre bajo carga normal de escritorio). `flutter analyze`/`flutter test` con concurrencia por defecto fallan intermitentemente con errores nativos del VM de Dart (`Out of memory` / `Could not start thread DartWorker`, a veces también al invocar `flutter`/`git` desde Git Bash con "el archivo de paginación es demasiado pequeño"). Mitigación verificada: reintentar una vez (a menudo transitorio) y, si persiste, usar `flutter test --concurrency=1`. Tenerlo en cuenta en los pasos siguientes con más tests (14+): preferir `--concurrency=1` o cerrar aplicaciones pesadas (IDE, navegador, WSL) antes de correr la suite completa.
