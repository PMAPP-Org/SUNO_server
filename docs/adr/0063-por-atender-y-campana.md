# ADR-0063: «Por atender» en la Ficha de la obra y una campana que lleva a lo de todas las obras

- **Estado:** Aceptada
- **Fecha:** 2026-12-31
- **Rama:** `feat/paginas-e5-por-atender` (entrega 5 de `plans/2026-12-30-paginas-de-obra-design.md`, decisión D4 nivel 3; sigue a [ADR-0061](0061-resumen-arriba-y-avisos-en-tres-niveles.md))

## Contexto

ADR-0061 dejó los avisos en el dato (nivel 1) y en una franja por página de módulo (nivel 2). Faltaba el nivel 3: lo que hay por atender **en la obra** y **en la persona**. La Ficha de la obra no decía qué esperaba algo, y la campana de la barra de Inicio era un botón que no hacía nada (solo estaba en Inicio). Cada módulo ya tiene su regla de «pendiente»: los avisos de Contratos (`tab_alerts`), el número de «Por aprobar» de Costos, los meses abiertos de la lista de Cierres y la insignia de Correspondencia del menú (C4). Ninguna de esas reglas se podía contar para varias obras sin repetir consultas por obra.

## Decisión

1. **Cinco contadores, cada uno con la regla de su módulo** (`core/attention.py`). No hay reglas de negocio nuevas:

   | Contador | Qué cuenta | Regla que reutiliza | Enlace | Nivel |
   |---|---|---|---|---|
   | Contratos vencidos | contratos aprobados (sin liquidar ni anular) cuyo plazo terminó | el aviso `overdue` de `contracts.queries.tab_alerts` (`is_overdue`) | Contratos | Importante |
   | Correspondencia urgente | vencidas y que vencen hoy a mi cargo y, para el Gestor, las escaladas, de comunicaciones y entregables | la insignia del menú (`urgent_count`, C4) | Correspondencia de la obra | Importante |
   | Validado sin pagar | líneas vigentes de contratos aprobados con lo validado en campo hasta hoy por encima de lo pagado | el aviso `unpaid` de `tab_alerts` (`unpaid_validated`); uno por línea, como la franja | Contratos | Revisar |
   | Cierres pendientes | 1 por obra cuyo último mes terminado sigue sin cerrar (abierto o reabierto); los meses anteriores no cuentan, y sin actividad hasta ese mes no hay nada pendiente | la lista de Cierres, `closing.queries.project_months` (`_listed_months`) | Cierres | Revisar |
   | Costos por aprobar | borradores de otras personas en el libro, contratos (y sus otrosíes y actas), materiales y, para quien aprueba tareo, planillas firmadas | el número de la pestaña «Por aprobar» (`costs.inbox.pending_count`, antes en `costs.views._context`) | Por aprobar | Nota |

   Van de más grave a menos grave con los niveles de ADR-0061, y los «Importante» llevan la etiqueta visible. Un contador en cero no se pinta.
2. **El acceso es el de la página a la que enlaza.** Cada contador se calcula solo en las obras donde su página abre, con la misma comprobación que el menú (`Tool.opens_in` de `core/menu.py`: Contratos y Cierres con `_costs`, Por aprobar con `_cost_inbox`, Correspondencia con `_correspondence`), y cada consulta pasa por `scoped_qs`. Si la persona no puede abrir la página, no ve el número ni el enlace. Las obras son las que la persona puede elegir en la barra (`project_choice`); otra organización nunca suma. Las planillas solo suman donde la persona aprueba tareo, como en la bandeja.
3. **Consultas fijas, sin importar cuántas obras.** Cada regla tiene ahora una variante por varias obras que agrupa por obra (`GROUP BY`, `core/counting.count_by_project`): `overdue_by_project`, `unpaid_by_project` (con `executed_by_project`, que separa lo validado por obra para que una línea sin tareas no sume lo de otra obra), `last_month_open_by_project`, `urgent_count_by_project` y `pending_by_project`. Las funciones de una obra comparten el filtro con ellas (`_waiting_in`, `_awaiting_in`, `_urgent_rows`, `_validated`, `_listed_months`), para que no se separen. Con todos los permisos son **20 consultas** para una obra o para cinco (prueba `test_fixed_query_count_whatever_the_number_of_projects`).
4. **La campana es un enlace, sin número, a `/plataforma/por-atender/`** (`platform_attention`), en la barra superior de todas las páginas que la tienen (`suno/_bell.html`, con `aria-label="Por atender"` y `aria-current="page"` en su página). Reemplaza al botón muerto de Inicio. La página agrupa por obra (por nombre, como la barra), cada obra con su lista; sin nada, «Nada pendiente.». Sin JS, sin correos ni avisos push (regla de correspondencia).
   - **Por qué sin número en cada página:** las 20 consultas no son baratas. «Validado sin pagar» recorre los registros de campo validados de las obras con contratos (con la subconsulta de su revisión vigente) y «Cierres pendientes» busca el primer mes con actividad en cuatro fuentes. Pagar eso en cada página para un número en la campana era demasiado; se calcula solo al abrir la página de la campana o la Ficha. Un `<details>` en la barra tampoco ahorra nada: sin JS su contenido se calcula igual con la página.
5. **La Ficha muestra «Por atender» arriba**, antes del avance, con los contadores de esa obra y sus enlaces. Si ninguno se cuenta, «Nada pendiente.». Si a la persona no le aplica ningún contador en la obra (por ejemplo, solo ve Proyectos), la sección no aparece.
6. **Sin configuración.** No hay umbrales, paneles ni preferencias: cada contador usa la regla y los parámetros de su módulo (los días de Correspondencia siguen en ⚙ Configuración).

## Consecuencias

- Ruta nueva `/plataforma/por-atender/`, vista `core/attention_views.attention_page` y plantillas `suno/attention.html`, `suno/_attention_list.html` y `suno/_bell.html`. Sin migraciones ni JS. CSS nuevo (`.topbar-bell`, `.attention-list`, `.attention-empty`); la versión de los estilos pasa a `?v=20261230-e5`.
- Refactor sin cambio de comportamiento: `costs.inbox` concentra la regla de «Por aprobar» (la usan la pestaña, la bandeja y Por atender); `matrix.quantities._counted_records` es el filtro común de lo validado; `contracts.queries.is_overdue` y `proposal.unpaid_validated` son la regla de los dos avisos.
- Un contador nuevo es una fila de `COUNTERS`: su etiqueta, su nivel, la herramienta del menú a la que enlaza (que fija el acceso) y una función que cuenta varias obras con consultas fijas.
- Pruebas en `core/tests/test_attention.py`: cada contador igual a lo que muestra su módulo, oculto en cero, otra organización que no suma, permisos por módulo y por obra, la sección de la Ficha, la campana en las barras y la página agrupada, y el mismo número de consultas con una y con varias obras.
- **Para revisar:** si se quiere el número en la campana, basta un context processor perezoso con `attention.total`, pagando las 20 consultas en cada página (o guardarlo por sesión unos minutos, con el riesgo de mostrar un número viejo).
