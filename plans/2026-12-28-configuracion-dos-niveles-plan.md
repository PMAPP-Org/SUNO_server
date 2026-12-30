# Plan · Entrega 2: ⚙ Configuración en dos niveles

Fecha: 2026-12-28 · Especificación: `2026-12-28-navegacion-por-proyecto-design.md` (aprobada),
sección «⚙ Configuración». Entrega 1 (selector global, ADR-0056) ya está en `master` (#264).
Alcance: **solo la entrega 2**. El menú lateral nuevo (entrega 3) queda fuera: aquí solo se
añade la entrada «⚙ Configuración» y sale «Organización», que ahora vive dentro.

## Inventario de páginas donde la gente configura parámetros

Revisadas todas las rutas web (`config/urls.py` y los `urls.py` de cada módulo), los modelos de
parámetros (`Organization.payment_days`, `LocationLevel`, `BenefitFactor`,
`CorrespondenceSettings`, `ProjectCorrespondenceSettings`, `ProjectCommunicationTerm`,
`CommunicationType`, `MailAccount`, `MailRule`) y las plantillas con formularios.

| Página de hoy | Ruta de hoy | Qué cambia | Decisión |
|---|---|---|---|
| Organización (días de pago) | `/plataforma/organizacion/` | El flujo de caja de todas las obras | **Se mueve** → Organización ▸ General |
| Factor prestacional | `/plataforma/trabajadores/factor/` (+ `<id>/`) | El costo estimado del tareo | **Se mueve** → Organización ▸ Mano de obra |
| Tipos de comunicación | `/plataforma/correspondencia/tipos/` (+ `nuevo/`, `<id>/editar/`) | Plazos de respuesta por tipo | **Se mueve** → Organización ▸ Correspondencia ▸ Tipos |
| Cuentas de correo | `/plataforma/correspondencia/cuentas/` (+ `nueva/`, `<id>/`, `<id>/accion/`, `<id>/conectar/`) | La ingesta de correo | **Se mueve** → Organización ▸ Correspondencia ▸ Cuentas |
| Reglas de correo | `/plataforma/correspondencia/reglas/` (+ `nueva/`, `<id>/editar/`, `<id>/mover/`) | La clasificación del correo | **Se mueve** → Organización ▸ Correspondencia ▸ Reglas |
| Seguimiento | `/plataforma/correspondencia/seguimiento/` | Avisos de «Mis pendientes» | **Se mueve** → Organización ▸ Correspondencia ▸ Seguimiento |
| Usuarios y accesos | `/plataforma/accesos/` | Quién ve y hace qué | **Se enlaza** (⚑5): pestaña que abre la página de siempre |
| Niveles de ubicación | `/plataforma/proyectos/<id>/matriz/niveles/` | Cómo se ubica cada tarea (matriz, plantilla, importación) | **Se mueve** → Proyecto ▸ General |
| Correspondencia de la obra | `/plataforma/proyectos/<id>/correspondencia/configuracion/` | Prefijo del radicado, responsable por defecto, plazos | **Se mueve** → Proyecto ▸ Correspondencia |
| Directorio de correspondencia | `/plataforma/correspondencia/` | — | Se queda: datos de trabajo (⚑8) |
| Equipos: tipos, departamentos, campos, colecciones | `/plataforma/equipos/…/nuevo/` | — | Se quedan: catálogos de la flota (⚑8) |
| Transporte: tramos y tarifas; combustible: proveedores, estaciones, tarifas, tanques | `/plataforma/equipos/transporte/…`, `…/combustible/…` | — | Se quedan: datos operativos con vigencia (⚑8) |
| Bodegas, catálogo de materiales, artículos de inventario | `…/materiales/bodegas/`, `/plataforma/materiales/`, `/plataforma/inventario/articulos/nuevo/` | — | Se quedan: catálogos (⚑8) |
| Capas y formularios del mapa | `/plataforma/mapa/capas/`, `…/formularios/…` | — | Se quedan: datos y plantillas (⚑8) |
| Importar XML, presupuestos, matriz, costos, cierres, contratos, tareo, conciliación | varias | — | Se quedan: trabajo del proyecto |
| Microsoft: retorno, aprobación y resultado | `/plataforma/correspondencia/microsoft/…` | — | Se quedan (⚑6): están registradas en Microsoft Entra |

## Rutas nuevas

| Nivel ▸ pestaña | Ruta nueva | Nombre (no cambia) |
|---|---|---|
| Entrada | `/plataforma/configuracion/` | `settings:home` (nuevo) |
| Proyecto (entrada) | `/plataforma/proyectos/<id>/configuracion/` | `settings:project` (nuevo) |
| Proyecto ▸ General | `/plataforma/proyectos/<id>/configuracion/general/` | `matrix:levels` |
| Proyecto ▸ Correspondencia | `/plataforma/proyectos/<id>/configuracion/correspondencia/` | `correspondence:settings` |
| Organización ▸ General | `/plataforma/configuracion/general/` | `organization:settings` |
| Organización ▸ Usuarios y accesos | `/plataforma/accesos/` (enlace) | `access_control:matrix` |
| Organización ▸ Mano de obra | `/plataforma/configuracion/mano-de-obra/` y `<id>/` | `labor_registry:factors`, `labor_registry:factor_update` |
| Organización ▸ Correspondencia (entrada) | `/plataforma/configuracion/correspondencia/` | `settings:correspondence` (nuevo) |
| … ▸ Tipos | `/plataforma/configuracion/correspondencia/tipos/` (+ `nuevo/`, `<id>/editar/`) | `correspondence_org:types`, `type_new`, `type_edit` |
| … ▸ Cuentas | `/plataforma/configuracion/correspondencia/cuentas/` (+ `nueva/`, `<id>/`, `<id>/accion/`, `<id>/conectar/`) | `correspondence_org:accounts`, `account_new`, `account_edit`, `account_action`, `account_connect` |
| … ▸ Reglas | `/plataforma/configuracion/correspondencia/reglas/` (+ `nueva/`, `<id>/editar/`, `<id>/mover/`) | `correspondence_org:rules`, `rule_new`, `rule_edit`, `rule_move` |
| … ▸ Seguimiento | `/plataforma/configuracion/correspondencia/seguimiento/` | `correspondence_org:followup_settings` |

## Mapa de redirecciones

Cada ruta vieja de la tabla del inventario marcada «Se mueve» responde con
`core.legacy.moved("<nombre>")`: el mismo nombre de ruta con los mismos argumentos, y la query
string conservada. `GET`/`HEAD` → **301**; cualquier otro método (los `POST` de formularios
abiertos antes del despliegue) → **308**, que conserva método y cuerpo (⚑3).

| Vieja | Nueva |
|---|---|
| `/plataforma/organizacion/` | `/plataforma/configuracion/general/` |
| `/plataforma/trabajadores/factor/` | `/plataforma/configuracion/mano-de-obra/` |
| `/plataforma/trabajadores/factor/<id>/` | `/plataforma/configuracion/mano-de-obra/<id>/` |
| `/plataforma/correspondencia/tipos/` · `tipos/nuevo/` · `tipos/<id>/editar/` | `/plataforma/configuracion/correspondencia/tipos/…` |
| `/plataforma/correspondencia/cuentas/` · `nueva/` · `<id>/` · `<id>/accion/` · `<id>/conectar/` | `/plataforma/configuracion/correspondencia/cuentas/…` |
| `/plataforma/correspondencia/reglas/` · `nueva/` · `<id>/editar/` · `<id>/mover/` | `/plataforma/configuracion/correspondencia/reglas/…` |
| `/plataforma/correspondencia/seguimiento/` | `/plataforma/configuracion/correspondencia/seguimiento/` |
| `/plataforma/proyectos/<id>/matriz/niveles/` | `/plataforma/proyectos/<id>/configuracion/general/` |
| `/plataforma/proyectos/<id>/correspondencia/configuracion/` | `/plataforma/proyectos/<id>/configuracion/correspondencia/` |

## Decisiones ⚑

- **⚑1 Los nombres de ruta no cambian; cambia el prefijo de montaje.** `matrix`,
  `correspondence`, `correspondence_org`, `labor_registry` y `organization` se montan un nivel
  más arriba (`plataforma/` o `plataforma/proyectos/<id>/`) y cada patrón lleva su ruta completa.
  Así los ~60 `reverse()`/`{% url %}` existentes apuntan solos a la ruta nueva, sin tocarlos, y
  cada vista sigue siendo la misma función con sus mismas comprobaciones de acceso, sus formularios,
  su `transaction.atomic` y su `audit.record`. Se descarta un espacio de nombres nuevo
  (`settings:levels`…): obligaría a reescribir todas las referencias sin ganar nada.
- **⚑2 «Una sola página» = una cabecera y unas pestañas comunes, no una vista que lo pinte todo.**
  Cada pestaña es la página de siempre en su ruta nueva; su plantilla incluye la cabecera común
  (`{% settings_nav %}`, etiqueta de `core/templatetags/settings_tags.py`) con el nivel (Del
  proyecto / De la organización), las pestañas del nivel y, en Correspondencia de la organización,
  sus subpestañas. Las pestañas se calculan con las **mismas** funciones de `core/policies.py` y
  los mismos helpers de acceso que usa cada vista (`core/settings_nav.py`, una función por
  pestaña con la cadena exacta de comprobaciones de su vista). La cabecera nunca abre nada: si una
  pestaña se ve, su vista deja entrar; si no, la URL directa da el mismo 403/404 de antes,
  porque la vista no cambió.
- **⚑3 Redirecciones 301 y 308.** Las rutas viejas se quedan como patrones sin nombre que
  redirigen (`core/legacy.py`). 301 en `GET`/`HEAD` (el traslado es definitivo); 308 en `POST`
  para que un formulario abierto antes del despliegue no se pierda (el navegador repite el `POST`
  con su cuerpo y su token CSRF en la ruta nueva, que es la que comprueba CSRF y permisos). La
  redirección está exenta de CSRF y no consulta nada: no revela si un proyecto o una fila existe;
  el código de acceso lo da la ruta nueva. La query string se reconstruye con
  `request.GET.urlencode()` (nunca la cadena cruda, que podría traer caracteres de control).
- **⚑4 Entradas.** `/plataforma/configuracion/` es la portada: «Del proyecto» con las pestañas
  del proyecto elegido en la barra (o, con «Todos», la lista de proyectos donde la persona tiene
  alguna pestaña para que elija uno; con un solo proyecto elegible, ese), y «De la organización»
  con sus pestañas. `/plataforma/proyectos/<id>/configuracion/` lleva a la primera pestaña visible
  del proyecto; sin ninguna: 403 de `projects._ctx` sin la sección Proyectos, 404 si el proyecto es
  de otra organización o no lo ve (`get_visible_project`, sin fugas). Si lo ve pero no tiene
  pestañas, el código de sus pestañas (`settings_nav.project_denial`): **404** si las dos darían
  404 (sin Presupuestos para ver, que exige `get_matrix_project`, ni Correspondencia que lea ese
  proyecto, que exige `get_correspondence_project`), y **403** si alguna llega hasta su permiso
  de gestión (como la pestaña). Así quien no tiene ninguna de las dos secciones recibe el mismo
  404 que en cualquiera de las pestañas, y quien las ve sin gestionarlas el mismo 403. Al cambiar
  de proyecto en la barra desde una página `…/proyectos/<id>/configuracion/…`, se vuelve a la
  configuración del elegido (`settings:project`) o a la portada con «Todos».
  `/plataforma/configuracion/correspondencia/` lleva a la primera subpestaña visible (404 sin la
  sección, como `org_views._ctx`). La portada sin ninguna pestaña: 403 (como «Organización»).
- **⚑5 Usuarios y accesos se enlaza, no se mueve.** La pestaña abre `/plataforma/accesos/` de
  siempre: es una página de trabajo grande (fichas, altas, roles por proyecto, `?proyecto=` de la
  entrega 1) y su entrada del menú se revisa en la entrega 3. Visible con la misma regla que su
  entrada del menú (`navigation.USERS_ACCESS`).
- **⚑6 Lo de Microsoft no se mueve.** `microsoft/retorno/` y `microsoft/aprobacion/` están
  registradas en Microsoft Entra (`ms_config.CALLBACK_PATH`/`ADMIN_PATH`); `microsoft/resultado/`
  va con ellas. Solo enlazan a Cuentas, que ya apunta a la ruta nueva.
- **⚑7 Proyecto ▸ General y Organización ▸ General muestran nombre y datos, sin editarlos.**
  Hoy no existe ninguna página para renombrar un proyecto ni una organización, y las fechas del
  proyecto salen del cronograma importado (fecha de corte). La pestaña los muestra (nombre,
  código, fecha de corte; nombre de la organización) y edita lo que ya se editaba (niveles de
  ubicación; días de pago). Editarlos sería funcionalidad nueva con su propia auditoría: fuera de
  alcance.
- **⚑8 Qué no es configuración.** Se quedan donde están los **catálogos y datos de trabajo**:
  directorio de correspondencia, tipos/departamentos/campos/colecciones de equipos, tramos y
  tarifas de transporte, proveedores/estaciones/tarifas/tanques de combustible, bodegas, catálogo
  de materiales y de artículos, capas y formularios del mapa. Se crean y se usan en el trabajo
  diario del módulo (muchos con vigencia, como datos), y moverlos obligaría a salir del módulo
  para registrar un tanqueo o un viaje. Configuración = un parámetro que cambia cómo se comporta
  el sistema para toda la organización o toda la obra.
- **⚑9 Tipos de comunicación es configuración aunque lo lea cualquier rol.** Fija los plazos de
  respuesta por defecto. ~~Su pestaña se ve con `can_read_correspondence_directory` (como hoy) y
  solo el Gestor de la organización la edita (como hoy). Consecuencia: la entrada
  «⚙ Configuración» aparece para cualquier rol de Correspondencia.~~ (decisión provisional del
  coordinador, 2026-12-28, revertida).
  **Resuelto por el usuario (2026-12-29): Configuración solo para quien puede cambiar algo.**
  Cada pestaña se pinta solo si la persona puede **modificar** algo en ella, y la entrada
  «⚙ Configuración» solo si hay al menos una así. Revisadas todas las de `core/settings_nav.py`:
  - *Tipos de comunicación*: ahora exige `can_manage_correspondence_directory` (lo que pide
    `_type_form`). Cuentas, Reglas y Seguimiento ya exigían su política de gestión.
  - *Mano de obra* (factor prestacional): se leía con `can_read_labor_registry`; ahora exige
    además `can_manage_labor_registry` (lo que pide `registry_manager` al guardar).
  - General (organización), Usuarios y accesos (su único rol administra) y las dos del proyecto
    (niveles y correspondencia de la obra) ya solo abrían para quien cambia algo: sin cambio.

  La **lectura no se quita**: `org_views.types` y `factor_list` siguen abriendo en solo lectura
  por su URL para quien los lee, y la entrada `settings:correspondence` lleva a quien solo lee a
  los Tipos (un enlace guardado no se rompe). Lo que desaparece para esa gente son los enlaces:
  la pestaña, la entrada del menú, la cabecera común de Configuración (que llevaría a una
  portada con 403) y el enlace «Configuración» de las subnavegaciones de Correspondencia y de
  Mano de obra. La invariante `DriftInvariantTests` pasa de «pestaña ⇔ 200» a «pestaña ⇔ puede
  modificar» (en Tipos y el factor, la acción de escribir: `tipos/nuevo/` y un POST vacío) y se
  añade una prueba aparte de que la lectura sigue abriendo, con un perfil nuevo que solo lee Mano
  de obra.
- **⚑10 Menú lateral.** Entra «⚙ Configuración» (`navigation.SETTINGS`, icono `settings`) si hay
  al menos una pestaña visible, y sale «Organización» (su página es ahora una pestaña). El resto
  del menú no se toca. `navigation.SETTINGS` primero mira las pestañas de la organización (sin
  consultas, solo el contexto) y solo si no hay ninguna busca proyectos con pestaña, y aun así
  sin consultar si ninguna pestaña de proyecto es posible: General pide Presupuestos (ver y
  gestionar) de toda la organización —Presupuestos no admite roles por proyecto— y
  Correspondencia, algún rol efectivo (incluidos los por proyecto, ADR-0047) que lea y fije
  plazos. La lista se memoriza en el contexto de la request (`resolve_entity`).
- **⚑13 Pruebas contra la deriva.** Una prueba exige, para nueve perfiles y todas las URL de
  pestaña (organización, subpestañas y dos proyectos propios más uno ajeno), que una pestaña se
  muestre si y solo si su URL responde 200. Las parejas de redirección se sacan del resolver
  (las vistas `moved` llevan `moved_to`), y otra prueba exige que toda ruta con nombre bajo
  `configuracion/` tenga su ruta vieja, salvo las entradas nuevas `settings:*`.
- **⚑11 Encabezados de módulo.** Salen de las pestañas de cada módulo los enlaces a lo que se
  movió: «Niveles de ubicación» de la matriz, «Configuración» de la correspondencia de la obra,
  «Factor prestacional» de Mano de obra, y «Tipos», «Cuentas», «Reglas», «Seguimiento» de
  Correspondencia de la organización. En su lugar, cada encabezado lleva un enlace
  «⚙ Configuración» a la pestaña correspondiente, solo si esa pestaña se ve. Los enlaces dentro
  del texto (p. ej. «niveles de ubicación» en la importación de la matriz) siguen y ya apuntan a
  la ruta nueva.
- **⚑12 Menú activo.** Las páginas movidas marcan `sidebar_active = "settings"`.

## Pasos (TDD, commits pequeños)

1. `core/legacy.py` (`moved`) con pruebas: 301 con query, 308 en POST, argumentos.
2. `core/settings_nav.py` + pruebas unitarias por pestaña con los roles de cada política.
3. Remontaje de rutas y redirecciones; ajustar las pruebas que usaban la ruta vieja.
4. Portada, entrada del proyecto y de Correspondencia; etiqueta `settings_nav` y plantillas.
5. Menú lateral (`navigation.SETTINGS`) y encabezados de módulo.
6. Pruebas de integración: pestañas por rol, URL directa sin permiso, redirecciones GET/POST,
   guardar y auditar, proyecto ajeno en la URL, «Todos».
7. ADR-0057, `docs/arquitectura/componentes.md`, docs que citan rutas viejas.
