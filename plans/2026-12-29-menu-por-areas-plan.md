# Menú lateral por áreas (navegación por proyecto, entrega 3): plan

Spec: `plans/2026-12-29-menu-por-areas-design.md` (aprobada 2026-12-29). Entregas 1 (ADR-0056,
#264) y 2 (ADR-0057, #265) ya en `master`. Rama `feat/menu-por-areas`.

## Inventario de entradas

Cada entrada repite **la cadena de comprobaciones de la vista que abre**, con las mismas funciones
de `core/policies.py` y la misma visibilidad de proyectos que `projects.access.visible_projects`
(sección Proyectos que cubre la obra; ADR-0047). «Páginas de proyecto» = `projects.views._ctx`
(miembro con la sección Proyectos).

| Área | Entrada | Con obra elegida (`/plataforma/proyectos/<id>/…`) | Con «Todos» | Comprobación que replica |
|---|---|---|---|---|
| General | Inicio | `platform_home` | igual | miembro |
| General | Proyectos | `projects:list` | igual | páginas de proyecto |
| General | Mapa y capas | `maps:home` | igual | `can_read_basemaps` (`_map_view`) |
| Planificación | Cronograma | `projects:schedule` | elegidor | páginas de proyecto + obra visible |
| Planificación | Gantt | `projects:gantt` | elegidor | ídem |
| Planificación | Historial | `projects:history` | elegidor | ídem |
| Planificación | Importar XML | `projects:import` | elegidor | ídem + `can_manage_projects` |
| Costos | Presupuestos | `budgets:list` | elegidor | páginas + sección Presupuestos + `can_view_budgets` + visible (`get_budget_project`) |
| Costos | Matriz de homologación | `matrix:items` | elegidor | ídem (`get_matrix_project`) |
| Costos | Control (valor ganado) | `control:dashboard` | elegidor | ídem |
| Costos | Costos | `costs:list` | elegidor | páginas + sección Costos + visible + `can_read_costs` (`get_costs_project`) |
| Costos | Flujo de caja | `cashflow:dashboard` | elegidor | ídem |
| Costos | Cierres | `closing:list` | `closing_org:matrix` (con una sola obra elegible, `closing:list` de esa obra, ⚑15) | obra: ídem; Todos: páginas + sección Costos (`_org_ctx`) |
| Costos | Contratos | `contracts:list` | elegidor | ídem a Costos |
| Operación | Registros | `platform_home#actividad` | igual | sección Registros de campo |
| Operación | Correspondencia | `correspondence:list` | `correspondence_org:followup` (una sola obra: la de esa obra, ⚑15) | obra: páginas + sección + visible + `can_read_correspondence`; Todos: `can_read_correspondence_directory` (`org_views._ctx`) |
| Operación | Tareo | `labor:timesheets` | elegidor (revisión, ⚑14) | páginas + sección Mano de obra + visible + `can_read_labor` |
| Operación | Equipos | `equipment:list` | igual | sección Equipos |
| Operación | Inventario | `inventory:dashboard` | igual | sección Inventario |
| Operación | Materiales | `materials:inventory` | `materials_catalog:list` (una sola obra: la de esa obra, ⚑15) | obra: ídem a Costos; Todos: `can_read_material_catalog` |
| — | ⚙ Configuración | `settings:home` | igual | `navigation.SETTINGS` (ADR-0057) |

«Elegidor» = `/plataforma/elegir-obra/<herramienta>/`: las obras elegibles en la barra donde la
herramienta abre. Con una sola, el menú enlaza directo a ella (y el elegidor también redirige).
Sin ninguna, la entrada no se pinta (y el elegidor da 404). Se mantienen, como hoy, las entradas
deshabilitadas «Reportes · Próximamente» y «Formularios» y el enlace a Administración (staff).

## Decisiones (⚑)

- **⚑1 Un solo módulo decide el menú**: `core/menu.py`. Cada herramienta declara su ruta de
  obra, su vista de organización (si existe) y sus dos comprobaciones. Todas son puras sobre el
  contexto (sin consultas): la lista de obras sale de la elección de la barra
  (`project_choice`, ya memorizada), que contiene a todas las visibles
  (`selectable_project_ids` incluye la sección Proyectos). Coste del menú: 0 consultas propias
  salvo la insignia; `platform_navigation` se memoriza en el contexto para no repetir la del
  superusuario ni la de `settings_projects`.
- **⚑2 El menú se calcula en un context processor perezoso** (`core.context_processors.
  sidebar_menu`), como la barra (ADR-0056 ⚑5): necesita la request (la elección) y así no se
  tocan las once llamadas a `platform_navigation`. `navigation` sigue en las vistas para lo que
  no es el menú (Inicio, Mapa, Mano de obra).
- **⚑3 Con una obra elegida, la entrada abre la herramienta de esa obra y solo se pinta si abre
  ahí**, también en las que tienen vista de organización (Cierres, Correspondencia, Tareo,
  Materiales). Las de organización pura (Inicio, Proyectos, Mapa, Registros, Equipos,
  Inventario) abren su página de siempre, que ya filtra por la barra.
- **⚑4 El elegidor no fija la sesión él mismo**: enlaza a la herramienta de la obra, y las páginas
  de obra fijan la elección (ADR-0056 ⚑6). Solo nombra obras de `project_choice` donde la
  herramienta abre: sin fugas.
- **⚑5 Encabezado del proyecto: subnavegación del área.** Las ~14 pestañas se cambian por las del
  área de la página (Planificación: Cronograma · Gantt · Historial · Importar XML; Costos:
  Presupuestos · Matriz · Control · Costos · Flujo de caja · Cierres · Contratos; Operación:
  Correspondencia · Tareo · Materiales), con la misma regla del menú (`{% project_area_nav %}`).
  Con una sola herramienta en el área no se pinta. El rótulo lleva a «Proyectos» y a la ficha.
- **⚑6 Ficha del proyecto**: ruta nueva `projects:overview` (`/plataforma/proyectos/<id>/ficha/`),
  mismo acceso que el cronograma. Muestra código, descripción, fecha de corte, avance del
  cronograma (el mismo cálculo de la lista) y los accesos a las herramientas disponibles por área.
  La lista de Proyectos enlaza a la ficha. El cronograma sigue en `/proyectos/<id>/`.
- **⚑7 Cambiar de obra en la barra desde una página de obra** vuelve a la misma herramienta en la
  obra nueva si abre ahí; si no, a su ficha (o a Inicio si la obra no se ve en Proyectos). Con
  «Todos», a la vista de organización de la herramienta si existe; si no, a la lista de
  Proyectos (como hoy; tras la revisión, el elegidor si la herramienta abre en alguna obra, ⚑14).
  Configuración sigue como en ADR-0057.
- **⚑8 Insignia de Correspondencia filtrada por la obra elegida**: `urgent_count(ctx, today,
  project_id=…)`; con «Todos», todas las obras que lee (como hoy). Sale de `platform_navigation`
  (solo la pinta el menú) y va al menú; sigue siendo una consulta con su punto de guardado.
- **⚑9 Hallazgo 9: el filtro de la página sigue a la barra.** En Equipos (lista, usos, costos) y
  en la lista de pendientes de Correspondencia, un `?project=`/`?obra=` explícito **cambia la
  barra**: vacío = «Todos»; una obra elegible = esa obra. Un valor ajeno o ilegible no cambia la
  barra y la página lo ignora (usa la de la barra, ⚑14). Así nunca se contradicen, sin quitar
  filtros que la gente usa ni romper enlaces. «Por clasificar» no filtra por la barra
  (ADR-0056 ⚑9) y no cambia.
- **⚑10 Usuarios y accesos sale del menú** y queda bajo ⚙ Configuración (ya es su pestaña
  «Usuarios y accesos», ADR-0057 ⚑5, con la misma regla): sus páginas llevan la cabecera
  `{% settings_nav "org" "access" %}` y marcan «Configuración» como activa. Nadie la pierde:
  `navigation.SETTINGS` es cierta siempre que lo es `navigation.USERS_ACCESS`.
- **⚑11 Entrada activa** por la ruta resuelta (`request.resolver_match`: espacio de nombres y
  nombre), para las páginas de proyecto (que antes marcaban «Proyectos»); `sidebar_active`
  explícito sigue mandando (p. ej. Configuración).
- **⚑12 Correspondencia de la obra** enlaza a «Mis pendientes» en su subnavegación, ya que con una
  obra elegida el menú lleva al registro de la obra.
- **⚑14 Revisión de código (2026-12-29).**
  - *Cierres de la organización con obra elegida*: el menú abre los cierres de la obra, así que
    la página de cierres de la obra enlaza «Todas las obras» a `closing_org:matrix`, con la misma
    regla que su entrada de organización (`menu.closing_org`).
  - *Tareo con «Todos» va al elegidor* (decisión del coordinador), como las demás herramientas
    que solo existen por obra; Trabajadores sigue enlazado desde `labor/_nav.html`. Con una obra
    elegida, sin cambio.
  - *Filtros de página (⚑9)*: un `?project=`/`?obra=` ilegible, ajeno o que no se puede elegir
    en la barra **se ignora** y la página usa la obra de la barra; el desplegable de Equipos
    ofrece las obras de la barra que Equipos ve. La exportación de pendientes no mueve la barra.
  - Con «Todos», cambiar la barra desde una herramienta sin vista de organización lleva a su
    elegidor si abre en alguna obra; si no, a la lista de Proyectos.
- **⚑15 Una sola obra elegible: la herramienta de su obra** (decisión del usuario,
  2026-12-29). Antes, con una sola obra (la barra la nombra sin filtrar, ADR-0056 ⚑4) las
  entradas con vista de organización abrían esa vista. Ahora `menu.destination` mira primero la
  única obra (`menu.only_project`): toda herramienta con ruta de obra abre la de esa obra si abre
  ahí; si no, lo de «Todos». Criterio uniforme para todas las herramientas de obra: Cronograma,
  Presupuestos, Costos, Tareo… ya iban directo (única obra posible); cambian Correspondencia,
  Cierres y Materiales. Las de organización pura no cambian, ni el resto de ⚑4 (los listados de
  la organización no se filtran y siguen abriendo por su URL). `_same_tool` (⚑7) sigue la misma
  regla. Pruebas: un perfil nuevo `una-obra-costos` en la invariante y
  `OneProjectOpensItsToolsTests` (una obra → la de su obra; dos obras → la vista de
  organización; herramienta que no abre en su obra → la vista de organización).
- **⚑13 Sin migraciones, sin JS, sin CSS nuevo**: el menú usa las clases de siempre
  (`sidebar-nav`, `<p>` de grupo, `nav-count`), el encabezado `pj-tabs`, la ficha `pj-panel`.

## Pasos (TDD)

1. `core/menu.py` + pruebas unitarias del inventario (puras) y de la invariante «entrada visible ⇔
   destino 200» para siete perfiles × (Todos, obra A, obra B ajena para quien tiene una obra).
2. Context processor + `_sidebar.html` por áreas; insignia filtrada; entrada activa.
3. Elegidor `platform_pick_project` y su plantilla; pruebas (solo obras con acceso, una sola →
   directo, ajena sin fuga, elegir fija la barra).
4. Encabezado del proyecto por área (`{% project_area_nav %}`) y ficha `projects:overview`;
   lista enlaza a la ficha.
5. `_back` por herramienta (⚑7).
6. Hallazgo 9 (⚑9) y Usuarios y accesos bajo Configuración (⚑10).
7. Conteo de consultas del menú.
8. ADR-0058, `docs/arquitectura/componentes.md`. Verificación completa y revisión con la demo.
