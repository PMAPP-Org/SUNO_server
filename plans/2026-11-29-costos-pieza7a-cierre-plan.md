# Costos — Pieza 7a (cierre mensual de costos por obra y EAC por método): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cerrar cada mes de costos por obra con una foto versionada e inmutable del control (obra, capítulos e ítems), correr al primer día abierto lo que llegue tarde al libro (conservando la fecha original en `document_date`), mostrar cuatro EAC por método con su rango y entregar por mes un informe de excepciones, en una pestaña "Cierres" de la obra y una vista de la organización.

**Architecture:** Dos modelos nuevos (`PeriodClose`, `PeriodSnapshot`) en `core/models/closing.py` y la columna `CostEntry.document_date`, en una migración `0033_closing` (generada, más un disparador que hace inmutable la foto). Un paquete nuevo `server/suno/closing/` lleva lo puro (`months.py`: meses y corrimiento; `eac.py`: los cuatro EAC; `snapshot.py`: el contenido y la huella de la foto; `chart.py`: la evolución), la guardia de fechas que llaman todos los caminos que escriben en el libro (`dates.py`), las validaciones (`checks.py`), los servicios con auditoría (`services.py`: cerrar, reabrir, cerrar varias), las consultas (`queries.py`), el informe de excepciones (`report.py`), los Excel (`export.py`) y la web (`views.py`, `org_views.py`). La foto se calcula con los mismos cargadores del control (`control.loader.load_control_input` + `control.earned_value.compute`) con corte en el último día del mes, con la fila del proyecto bloqueada. El libro, las actas, las compras, los cortes, los ajustes y el tareo pasan por la guardia dentro de su transacción; el control muestra los cuatro EAC.

**Tech Stack:** Django 5.2, PostgreSQL 16, plantillas de Django con CSS propio y sin JavaScript (ADR-0020), `unittest`/`django.test` corridos en Docker. No hay API Ninja nueva: la pieza es solo web, como 6a–6d.

**Spec:** `plans/2026-11-29-costos-pieza7a-cierre-design.md` (aprobada el 2026-11-29). Plan de referencia de formato: `plans/2026-11-18-costos-pieza6d-tareo-plan.md`.

**Rama y worktree:** `feat/costos-cierre` en `C:\Users\gabri\APP\wt-server-cierre` (base `master` en `6d939d0`, v0.21.1; spec en `561cc78`). Todos los comandos se corren desde la raíz de ese worktree. Sin push: el push y la PR los hace el controlador.

---

## Decisiones ⚑ para revisar

La spec fija qué se hace; estas decisiones fijan cómo, donde la spec no lo dice. Cada una lleva la recomendación (lo que el plan implementa) y la alternativa. En el cuerpo del plan aparecen marcadas con ⚑ y su número (⚑D1…).

| # | Tema | Recomendación (lo que hace el plan) | Alternativa |
|---|---|---|---|
| D1 | Dónde vive el código | Paquete `server/suno/closing/` sin `apps.py` (como `labor` y `materials`); modelos en `core/models/closing.py`; plantillas en `core/templates/suno/closing/`. | Meterlo en `control/`. |
| D2 | Migración | Una sola `0033_closing`, generada por `makemigrations`, más un `RunSQL` con un disparador `period_snapshot_immutable` que rechaza `DELETE` y todo `UPDATE` salvo llenar una vez `superseded_at` y `reopen_reason`. | Inmutabilidad solo en la aplicación (Admin de solo lectura, sin servicio de borrado). |
| D3 | "Versión de presupuesto vigente" de la foto | `PeriodSnapshot.budget_versions`, M2M a `BudgetVersion`: una obra puede tener varios presupuestos, cada uno con su versión vigente (`matrix.importer.current_versions`). Los ids se copian también en `data.meta.budget_versions`. | La FK única de la spec, llena solo cuando la obra tiene un presupuesto (nula con varios). |
| D4 | Firma de la guardia | `closing.dates.effective_date(ctx, project, day)` (necesita `ctx` para `scoped_qs`) y `stamp_entries(ctx, project, entries)` para lotes sin guardar; las dos exigen estar dentro de `transaction.atomic` (`RuntimeError` si no). | La firma literal de la spec, `effective_date(project, day)`, con `Model.objects` (prohibido en producción). |
| D5 | Bloqueo del proyecto | Se reutiliza `materials.common.lock_project` (`FOR NO KEY UPDATE`). Se agrega a `costs.services.approve` y `reverse`, y a `contracts.certificates.approve_certificate` y `void_certificate`, que hoy no bloquean el proyecto. Orden: proyecto → contrato → acta (ningún camino bloquea el contrato y después el proyecto). | Mover `lock_project` a `core/locks.py` (más diff, mismo efecto). |
| D6 | Costos automáticos (equipos propios y transporte) | **No se corren**: no son movimientos del libro, se calculan en vivo de usos y viajes. La foto los congela; el informe de excepciones los lista como "tardíos automáticos" (usos o viajes del mes creados o modificados después del primer cierre). Queda un issue `known-issue`. | Correrlos en `control.loader` según la fecha de creación y el cierre (cambia el control vivo y la ficha del uso). |
| D7 | Ajustes de inventario (6c) | Pasan por la guardia (escriben en el libro) y sus borradores **bloquean** el cierre (fecha del conteo), aunque la spec no los nombra. | Solo la guardia, sin bloquear. |
| D8 | Qué es "sin aprobar" | Estado `draft` en todos los documentos; un rechazado no bloquea (está decidido; si se reenvía vuelve a borrador). Compras: todas (directas y a bodega). | Contar también los rechazados; o solo las compras directas. |
| D9 | Primer mes de la obra (regla del orden) | El mes más antiguo entre: movimientos del libro (cualquier estado), usos de equipos propios contados, viajes de terceros y registros validados con cantidades. Un mes anterior se puede cerrar (foto en cero). | Prohibir cerrar meses sin actividad. |
| D10 | Valores "del mes" de la foto | Acumulado de esta foto − acumulado de la **foto vigente del mes anterior** (sin foto anterior: todo el acumulado). La serie oficial suma el acumulado vigente y lo tardío cae en el mes que lo recoge. Un solo cálculo por cierre. | Recalcular también el acumulado al fin del mes anterior (dos cálculos; la serie deja de sumar). |
| D11 | Ventana de la tendencia | Foto del mes M: meses M, M−1 y M−2 (el de M con lo que se está guardando). Control vivo: el último mes cerrado L con fin ≤ corte, y L−1, L−2. Vacía también si ΣEV ≤ 0. | En la foto, M−1..M−3 (sin el mes que se cierra). |
| D12 | Aritmética de los EAC | Cocientes sin redondear, como el EAC de 6a: por CPI × SPI = `AC + (BAC−EV)·AC·PV/EV²`. Mínimo y máximo solo con dos o más valores distintos. "Indicativo" si BAC ≤ 0 o EV/BAC < 0,20. | Usar CPI y SPI redondeados a dos decimales. |
| D13 | EAC por ítem | Vacío en los ítems que comparten índice de grupo (6a no reparte el costo de un capítulo o una selección entre sus ítems); capítulos y demás ítems lo llevan. | Usar el CPI del grupo con el AC propio del ítem. |
| D14 | "EV validado tarde" | Compara el **EV acumulado al corte** de la foto vigente con el recalculado hoy con el mismo corte (un cálculo, sin costos); total y por ítem con diferencia. Va en una página aparte (`…/excepciones/`) porque recalcula. | EV del mes recalculado (dos cálculos). |
| D15 | "Cambios durante una reapertura" | Movimientos con `incurred_on` en el mes y `decided_at` entre `superseded_at` de la versión n y `taken_at` de la n+1 (los reversos son aprobados con `decided_at`); y la diferencia de cada indicador de la obra entre ambas versiones. | Buscar en la auditoría. |
| D16 | URLs | Obra: `plataforma/proyectos/<id>/cierres/` (`closing:list`, `closing:detail` `AAAA-MM/`, `closing:items`, `closing:exceptions`, `closing:close`, `closing:reopen`, `closing:snapshot_xlsx`, `closing:series_xlsx`). Organización: `plataforma/cierres/` (`closing_org:matrix`, `closing_org:close`). El mes va en la URL como `2026-03`. | `…/cierres/2026/3/`. |
| D17 | Navegación | Pestaña "Cierres" del proyecto después de "Control", para quien lee Costos en la obra; enlace "Cierres" en la barra lateral para quien tiene la sección Costos. | Una subpestaña dentro de "Costos". |
| D18 | Aviso de fecha corrida | Sin paso de confirmación extra (sin JS, ADR-0020): el formulario del libro lista los meses cerrados; la ficha del borrador y la de cada documento (acta, compra, corte, ajuste, planilla) muestran junto a "Aprobar" la fecha exacta con que quedará; la vista previa de la importación marca las filas. | Confirmación en dos pasos al guardar. |
| D19 | Lista de pendientes | Hasta 50 por tipo, con "y N más". | Todos. |
| D20 | Gráfica de evolución | Dos gráficas apiladas (CPI y SPI; EAC frente al BAC), cada una con su eje, en SVG como la curva S. | Una sola gráfica con eje doble. |
| D21 | Detalle de la foto | Capítulos en la ficha; ítems en una página aparte paginada de 200 en 200 (5000 ítems). | Todo en una página. |
| D22 | Meses de la tabla de la obra | Del primer mes de la obra (o del primer cierre, si es anterior) al último mes terminado, el más reciente arriba. Las columnas se leen con `values("data__project")` para no traer capítulos ni ítems. | Solo los meses con fila de cierre. |
| D23 | Matriz de la organización | Los 12 últimos meses terminados (`?hasta=AAAA-MM`); "con bloqueantes" se calcula para el mes elegido para cerrar (`?mes=`, por defecto el último terminado), una validación por obra visible. | Calcular bloqueantes de cada celda (12 × obras × 8 consultas). |
| D24 | Auditoría | `period.closed` (mes, versión, huella), `period.reopened` (mes, versión, motivo), `closing.exported` (tipo, mes, versión). | — |
| D25 | Invariante de `document_date` | Check `cost_entry_document_date_before` (`document_date` nula o anterior a `incurred_on`); índice parcial `cost_entry_late_idx` (`project`, `document_date`) donde no es nula, como dice la spec. | Sin check. |
| D26 | Datos de ejemplo | `seed_control_demo` no cambia; la revisión visual cierra meses desde la pantalla. | Sembrar dos cierres. |
| D27 | Orden de tareas | Modelos y guardia primero (todo lo que escribe en el libro queda protegido antes de que exista "Cerrar"), luego cálculo puro, validaciones, servicios, consultas, web, carga; documentación en la tarea final. | Web primero. |
| D28 | Excel | Foto: hojas "Obra", "EAC", "Capítulos", "Ítems" (`cierre-<obra>-2026-03-v2.xlsx`). Serie: hoja "Serie", una fila por mes cerrado con su versión vigente (`cierres-<obra>.xlsx`). | Un solo libro. |
| D29 | Versión del cálculo | `CALC_VERSION = "7a.1"`. Las plantillas leen la foto con valores por defecto (`.get`), así una foto de otra versión se muestra con lo que tenga. | Migrar fotos viejas al cambiar el cálculo. |
| D30 | Reversas | Siguen con fecha de hoy y pasan por la guardia; como el mes en curso nunca se cierra, en la práctica nunca quedan tardías. | Darles la fecha del original. |
| D31 | "Cerrar seleccionadas" | Solo las obras que el usuario puede aprobar; cada una en su `transaction.atomic`; el resultado (cerradas y rechazadas con motivo) se pinta en la misma página. | Redirigir con mensajes. |
| D32 | Prueba del registro de caminos | Un recorrido `ast` por `server/suno/**/*.py` (sin `tests`, `migrations` ni `management`) que encuentra `CostEntry(...)`, `….create(...)` sobre `scoped_qs(…, CostEntry)` y asignaciones `x.status = CostStatus.APPROVED`; cada función debe estar en `closing.dates.LEDGER_WRITERS` (y llamar a la guardia) o en `DRAFT_WRITERS`. | Una lista escrita a mano sin recorrido. |
| D33 | Umbrales de carga | Foto de 5000 ítems < 3 s (6 s con `CI=true`); página "Cierres" con 24 meses < 1 s (2 s en CI), la mejor de 3 mediciones, como `control/tests/test_performance.py`. | — |

---

## Convenciones del repositorio que hay que respetar

- Tests con `unittest`/`django.test`; los que tocan BD usan `suno/core/tests/dbsupport.py` (`setUpModule = setup_test_database`, `tearDownModule = teardown_test_database`, `skip_without_db`). Ningún módulo de producción usa `Model.objects` (siempre `scoped_qs(ctx, Model)`; las pruebas y los comandos sí pueden). Auditoría con `audit.record(...)` dentro de `transaction.atomic()`, con un código nuevo en `AuditAction`. Nada de `assert` en producción (bandit B101) ni `import xml.etree`. Ruff a 100 columnas (`E, F, I, UP, B, C4, DJ`; B008).
- mypy sin el plugin de Django: en producción, los miembros de `TextChoices` que van a un `str` se envuelven con `str(...)`; en las pruebas, `Any` donde haga falta.
- `core/policies.py` es el único lugar donde se decide quién puede qué. Toda política nueva va en `__all__`, con su `check_*` y en el registro de `core/tests/test_policies.py`. La matriz de `core/access.py` **no cambia**: `COSTS` ya da `REVERSE` solo al Gestor y `APPROVE` al Gestor y al Revisor.
- Orden de bloqueo: fila del proyecto (`lock_project`) → documento (`select_for_update`) → saldos o trabajadores por id. Cerrar y reabrir bloquean solo la fila del proyecto y la fila de `PeriodClose`.
- Comentarios y textos de interfaz en español; identificadores en inglés. Commits en inglés, estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Cada cambio con su prueba de regresión, escrita primero (TDD).
- La guardia de nombres (`infra/scripts/check_naming.py concept`) rechaza "visit"/"visita" en código y plantillas.
- Si cambia `projects.css`, se sube su `?v=` en `server/suno/core/templates/suno/projects/base.html` (hoy `20261124-deuda-v1`; esta pieza lo deja en `20261129-closing-v1`).
- Todo texto que escribe un usuario y va a un Excel pasa por `safe_cell`.
- Formularios POST largos: el comentario `nosemgrep` de CSRF del repositorio cuando `{% csrf_token %}` va en la línea siguiente al `<form>`; un `href` armado con `reverse()` y pintado desde una variable lleva al final de la línea `{# nosemgrep: generic.html-templates.security.var-in-href.var-in-href -- href hecho en el servidor con reverse() (ruta de la app), nunca texto del usuario #}`.
- Nunca `git init`/`git config` ni git que modifique el repo a través de contenedores Docker. No hay Python local: todo corre en Docker.

## Cómo correr las pruebas

```bash
# Desde C:/Users/gabri/APP/wt-server-cierre, con Docker Desktop arrancado (el contenedor trabaja en server/)
bash infra/scripts/test_docker.sh suno/closing/tests/test_months.py      # un archivo
bash infra/scripts/test_docker.sh suno/closing suno/costs suno/control    # paquetes
bash infra/scripts/test_docker.sh                                         # suite completa (~10 min, #94)
bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ."
bash infra/scripts/test_docker.sh --cmd "mypy . --config-file pyproject.toml"
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
bash infra/scripts/test_docker.sh --down                                  # al terminar

# Guardia de nombres (python + git de solo lectura, imagen rename-py:local)
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/w" -v "C:/Users/gabri/APP/SUNO_server/.git:/g" \
  -e GIT_DIR=/g/worktrees/wt-server-cierre -e GIT_WORK_TREE=/w \
  -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
  -w /w rename-py:local sh -c "python -m unittest infra/scripts/tests/test_check_naming.py && python infra/scripts/check_naming.py concept"
```

Fallas conocidas, ajenas a este cambio: comprobarlas en la Task 0 y anotarlas (en la 6d eran las 4 pruebas de `suno/sync/tests/test_load_script.py` y `healthcheck.py` en `ruff format --check`; #119 y #121 pudieron cambiarlas).

**Fechas de las pruebas.** Los servicios usan `timezone.localdate()`; las pruebas lo fijan en **2026-05-15** con `mock.patch("django.utils.timezone.localdate", return_value=TODAY)`. Marzo y abril de 2026 se pueden cerrar; mayo es el mes en curso. El mundo de ejemplo (`closing_world`, Task 2) es `cost_world` con el ítem 2.1 (Concreto zapatas, 450.000,00 / m³) planeado en la tarea 5 (8 m³ → BAC 3.600.000,00) y 2 m³ validados el 10/03/2026 (EV 900.000,00). Con 600.000,00 aprobados en 2.1 el 12/03: CPI 1,50; EAC por CPI 2.400.000,00; presupuesto restante 3.300.000,00.

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/core/policies.py` | `can_read_closing`, `can_close_period`, `can_reopen_period`, `can_export_closing` y sus `check_*` |
| `server/suno/core/audit.py` | `PERIOD_CLOSED`, `PERIOD_REOPENED`, `CLOSING_EXPORTED` |
| `server/suno/core/models/closing.py` | `PeriodStatus`, `PeriodClose`, `PeriodSnapshot` |
| `server/suno/core/models/cost.py` | `CostEntry.document_date`, `is_late`, check e índice |
| `server/suno/core/models/__init__.py` | Reexporta los modelos nuevos |
| `server/suno/core/admin.py` | `PeriodClose` y `PeriodSnapshot` de solo lectura |
| `server/suno/core/migrations/0033_closing.py` | Generada, más el disparador de inmutabilidad |
| `server/suno/closing/months.py` | Meses naturales y corrimiento (puro) |
| `server/suno/closing/dates.py` | Guardia de fechas, registro de caminos, aviso |
| `server/suno/closing/eac.py` | Los cuatro EAC y el rango (puro) |
| `server/suno/closing/snapshot.py` | Contenido, huella y flujo mensual de la foto (puro) |
| `server/suno/closing/checks.py` | Primer mes de la obra y validaciones antes de cerrar |
| `server/suno/closing/services.py` | Cerrar, reabrir y cerrar varias |
| `server/suno/closing/queries.py` | Foto vigente, flujos, meses de la obra, matriz, rango vivo, enlace a la foto |
| `server/suno/closing/report.py` | Informe de excepciones |
| `server/suno/closing/chart.py` | Gráficas de evolución (puro) |
| `server/suno/closing/export.py` | Excel de la foto y de la serie |
| `server/suno/closing/views.py`, `urls.py` | Pestaña "Cierres" de la obra |
| `server/suno/closing/org_views.py`, `org_urls.py` | "Cierres" de la organización |
| `server/config/urls.py` | Monta `plataforma/cierres/` y `plataforma/proyectos/<uuid:project_id>/cierres/` |
| `server/suno/costs/services.py`, `contracts/certificates.py`, `materials/{common,purchases,cuts,adjustments}.py`, `labor/approval.py` | Llaman a la guardia (y bloquean el proyecto donde faltaba) |
| `server/suno/costs/{ledger,views,importer}.py`, `core/templates/suno/costs/{list,detail,form,import}.html` | Columna "Fecha documento", filtro "tardíos", avisos |
| `server/suno/{contracts,materials,labor}/views*.py` (`labor/views_timesheets.py`), `core/templates/suno/materials/_decide.html`, `contracts/certificate_detail.html`, `labor/timesheet_detail.html` | Aviso junto a "Aprobar" |
| `server/suno/control/views.py`, `core/templates/suno/control/{dashboard,_cost_metrics}.html` | Cuatro EAC con el rango; nota a la foto oficial |
| `server/suno/core/templates/suno/closing/*.html` | Plantillas nuevas |
| `server/suno/core/templates/suno/projects/{_header,base}.html`, `suno/_sidebar.html`, `server/suno/projects/views.py` (`can_view_closing`) | Pestaña, enlace lateral, versión del CSS |
| `server/suno/core/static/suno/css/projects.css` | Estilos `cl-*` |
| Pruebas | `core/tests/test_policies.py`; `closing/tests/{__init__,factories,test_months,test_models,test_dates,test_writer_registry,test_eac,test_snapshot,test_checks,test_services,test_concurrency,test_queries,test_report,test_chart,test_export,test_views,test_org_views,test_screens,test_performance}.py` |
| `docs/adr/0042-…`, `docs/adr/README.md`, `docs/arquitectura/{componentes,modelo-datos-costos,flujos}.md` | Documentación (Task 19) |
| `plans/suno-progreso.md`, spec | Registro de avance y decisiones (Task 19) |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Comprobar la rama y que el árbol está limpio**

Run: `git -C C:/Users/gabri/APP/wt-server-cierre status --short --branch`
Expected: `## feat/costos-cierre` sin cambios pendientes; los dos últimos commits son el de este plan y el de la spec (`561cc78`).

- [ ] **Step 2: Línea base**

```bash
bash infra/scripts/test_docker.sh 2>&1 | tail -5
bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ." 2>&1 | tail -15
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
bash infra/scripts/test_docker.sh suno/control/tests/test_performance.py -s 2>&1 | tail -5
ls server/suno/core/migrations | tail -2      # la última debe ser 0032_frozen_document_labels.py
ls docs/adr | tail -3                         # 0042 debe estar libre
```

Expected: todo verde salvo las fallas conocidas; `No changes detected`; la prueba de carga del control pasa; `0033` y `0042` libres (si otra rama los tomó, usar los siguientes y cambiar los nombres en todo el plan). Anotar el número de pruebas y los tiempos (para el registro de avance). No hay commit en esta tarea.

---

### Task 1: Políticas de cierre y acciones de auditoría

**Files:**
- Modify: `server/suno/core/policies.py`, `server/suno/core/audit.py`
- Test: `server/suno/core/tests/test_policies.py`

Todo es puro (`SimpleTestCase`). La matriz no cambia (spec 3.4).

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/core/tests/test_policies.py`:

1. En `_registry()` de `NoRoleGrantsNothingTests`, después de las de mano de obra:

```python
            # Costos, pieza 7a: cierre mensual.
            "can_read_closing": project(),
            "can_close_period": project(),
            "can_reopen_period": project(),
            "can_export_closing": project(),
```

2. Una clase nueva al final del archivo:

```python
class ClosingPolicyTests(SimpleTestCase):
    """Costos, pieza 7a (spec 3.4): cerrar pide `approve` de Costos en la obra; reabrir,
    `reverse` con alcance de toda la organización."""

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
            roles=frozenset({Role.SUPERVISOR}),
            section_access=(
                SectionAccess(section=Section.COSTS, role=role, scope=scope, project_ids=projects),
            ),
        )

    def test_by_role(self) -> None:
        target = project()
        expected = {
            SectionRole.MANAGER: (True, True, True, True),
            SectionRole.REVIEWER: (True, True, False, True),
            SectionRole.CONTRIBUTOR: (True, False, False, True),
            SectionRole.VIEWER: (True, False, False, True),
        }
        for role, (read, close, reopen, export) in expected.items():
            ctx = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(policies.can_read_closing(ctx, target), read)
                self.assertEqual(policies.can_close_period(ctx, target), close)
                self.assertEqual(policies.can_reopen_period(ctx, target), reopen)
                self.assertEqual(policies.can_export_closing(ctx, target), export)

    def test_a_manager_limited_to_some_projects_closes_there_but_never_reopens(self) -> None:
        target = project()
        limited = self.actor(
            SectionRole.MANAGER,
            scope=AccessScope.PROJECTS,
            projects=frozenset({target.id}),
        )
        self.assertTrue(policies.can_close_period(limited, target))
        self.assertFalse(policies.can_reopen_period(limited, target))
        self.assertFalse(policies.can_close_period(limited, project()))

    def test_another_organization_gets_nothing(self) -> None:
        other = project(org_id=uuid.uuid4())
        ctx = self.actor(SectionRole.MANAGER)
        self.assertFalse(policies.can_read_closing(ctx, other))
        self.assertFalse(policies.can_reopen_period(ctx, other))

    def test_check_helpers_raise(self) -> None:
        ctx = self.actor(SectionRole.VIEWER)
        with self.assertRaises(policies.PolicyDenied):
            policies.check_close_period(ctx, project())
        with self.assertRaises(policies.PolicyDenied):
            policies.check_reopen_period(ctx, project())
```


- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/core/tests/test_policies.py`
Expected: FAIL (`AttributeError: module 'suno.core.policies' has no attribute 'can_read_closing'`).

- [ ] **Step 3: Implementar**

En `server/suno/core/policies.py`, en `__all__` (orden alfabético):

```python
    "can_close_period",
    "can_export_closing",
    "can_read_closing",
    "can_reopen_period",
    "check_close_period",
    "check_export_closing",
    "check_read_closing",
    "check_reopen_period",
```

Después de `can_reverse_costs`:

```python
# Costos, pieza 7a: cierre mensual de costos por obra (spec 3.4). Sin sección nueva: Costos.


def can_read_closing(ctx: RequestContext, project: ProjectResource) -> bool:
    """Ver los cierres, las fotos y el informe de excepciones: todos los roles de Costos."""
    return _costs(ctx, project.org_id, project.id, Capability.READ)


def can_close_period(ctx: RequestContext, project: ProjectResource) -> bool:
    """Cerrar un mes de la obra: quien aprueba costos en ella (Gestor y Revisor)."""
    return _costs(ctx, project.org_id, project.id, Capability.APPROVE)


def can_reopen_period(ctx: RequestContext, project: ProjectResource) -> bool:
    """Reabrir el último mes cerrado: `reverse` de Costos con alcance de **toda la
    organización** (sin `project_id`, `user_has_section_capability` solo lo concede a ese
    alcance): el Gestor de toda la organización, la administración y el propietario."""
    return user_has_section_capability(ctx, project.org_id, Section.COSTS, Capability.REVERSE)


def can_export_closing(ctx: RequestContext, project: ProjectResource) -> bool:
    """Exportar la foto o la serie (queda en la auditoría): todos los roles de Costos."""
    return _costs(ctx, project.org_id, project.id, Capability.EXPORT)
```

Y junto a los demás `check_*`:

```python
def check_read_closing(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_read_closing(ctx, project):
        raise _denial(ctx, project.org_id)


def check_close_period(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_close_period(ctx, project):
        raise _denial(ctx, project.org_id)


def check_reopen_period(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_reopen_period(ctx, project):
        raise _denial(ctx, project.org_id)


def check_export_closing(ctx: RequestContext, project: ProjectResource) -> None:
    if not can_export_closing(ctx, project):
        raise _denial(ctx, project.org_id)
```

En `server/suno/core/audit.py`, en `AuditAction`, después de `COST_EXPORTED`:

```python
    # Costos, pieza 7a: cierre mensual.
    PERIOD_CLOSED = "period.closed"
    PERIOD_REOPENED = "period.reopened"
    CLOSING_EXPORTED = "closing.exported"
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/core/tests/test_policies.py suno/core/tests/test_access_matrix.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/core/policies.py server/suno/core/audit.py server/suno/core/tests/test_policies.py
git commit -m "feat(closing): policies and audit actions for monthly cost closing

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---
### Task 2: Modelos `PeriodClose` y `PeriodSnapshot`, `CostEntry.document_date` y migración `0033_closing`

**Files:**
- Create: `server/suno/core/models/closing.py`, `server/suno/core/migrations/0033_closing.py` (generada y editada), `server/suno/closing/__init__.py`, `server/suno/closing/tests/__init__.py`, `server/suno/closing/tests/factories.py`
- Modify: `server/suno/core/models/cost.py`, `server/suno/core/models/__init__.py`, `server/suno/core/admin.py`, `server/suno/costs/tests/factories.py`
- Test: `server/suno/closing/tests/test_models.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/__init__.py` y `server/suno/closing/tests/__init__.py`, vacíos.

En `server/suno/costs/tests/factories.py`, `entry(...)` gana el parámetro `document_date: date | None = None` (después de `description`) y lo pasa a `CostEntry.objects.create(..., document_date=document_date)`.

`server/suno/closing/tests/factories.py`:

```python
"""Datos de prueba del cierre mensual (costos, pieza 7a). Las pruebas sí usan `Model.objects`.

`closing_world`: `cost_world` (presupuesto V1 con AIU) más la Revisora (supervisión), un
Colaborador y un Consulta de Costos; el ítem 2.1 planeado en la tarea 5 (8 m³ a 450.000,00:
BAC 3.600.000,00) y 2 m³ validados el 10/03/2026 (EV 900.000,00)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.utils import timezone

from suno.authn.tests.factories import make_user
from suno.core.access import SectionRole
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    Budget,
    BudgetItem,
    CostEntry,
    CostScope,
    CostStatus,
    PeriodClose,
    PeriodSnapshot,
    PeriodStatus,
    Project,
    Role,
)
from suno.costs.tests.factories import cost_world, entry, grant_costs, item
from suno.matrix.tests.factories import plan, quantity_record, quantity_row
from suno.projects.tests.factories import FieldWorld

TODAY = date(2026, 5, 15)
FEBRUARY = date(2026, 2, 1)
MARCH = date(2026, 3, 1)
APRIL = date(2026, 4, 1)


@dataclass
class ClosingWorld:
    world: FieldWorld
    budget: Budget
    concrete: BudgetItem
    contributor: AppUser
    viewer: AppUser

    @property
    def project(self) -> Project:
        return self.world.project

    def ctx(self, user: AppUser | None = None) -> RequestContext:
        return self.world.ctx(user)

    def cost(self, amount: str, day: date, **fields: Any) -> CostEntry:
        """Un movimiento aprobado de 2.1 (directo, con ítem) escrito en la BD."""
        return entry(
            self.world,
            amount=amount,
            day=day,
            status=CostStatus.APPROVED,
            scope=CostScope.ITEM,
            items=(self.concrete,),
            chapter=item(self.budget, "2"),
            **fields,
        )


def closing_world(name: str = "Constructora") -> ClosingWorld:
    world, budget = cost_world(name)
    concrete = item(budget, "2.1")
    plan(world, 5, concrete, "8")
    world.approve(quantity_record(world, 5, quantity_row(concrete, "2")))
    slug = name.lower().replace(" ", "-")
    grant_costs(world, world.supervisor, SectionRole.REVIEWER)
    contributor = make_user(world.org, username=f"colaborador-{slug}", role=Role.VIEWER)
    grant_costs(world, contributor, SectionRole.CONTRIBUTOR)
    viewer = make_user(world.org, username=f"consulta-{slug}", role=Role.VIEWER)
    grant_costs(world, viewer, SectionRole.VIEWER)
    return ClosingWorld(world, budget, concrete, contributor, viewer)


def mark_closed(world: FieldWorld, month: date, version: int = 1) -> PeriodClose:
    """El mes cerrado (sin foto): basta para la guardia y las validaciones. Recibe el
    `FieldWorld` para que lo usen también las pruebas de contratos, materiales y tareo."""
    period, _ = PeriodClose.objects.get_or_create(
        org=world.org, project=world.project, month=month
    )
    period.status = PeriodStatus.CLOSED
    period.closed_at = timezone.now()
    period.closed_by = world.admin
    period.version = version
    period.save()
    return period


def stored_snapshot(
    cw: ClosingWorld,
    month: date,
    data: dict[str, Any],
    *,
    version: int = 1,
    superseded: bool = False,
) -> PeriodSnapshot:
    """Una foto escrita directo (sin el servicio); si es la vigente, su mes queda cerrado."""
    if superseded:
        period, _ = PeriodClose.objects.get_or_create(
            org=cw.world.org, project=cw.project, month=month
        )
    else:
        period = mark_closed(cw.world, month, version)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return PeriodSnapshot.objects.create(
        org=cw.world.org,
        period=period,
        version=version,
        taken_at=timezone.now(),
        taken_by=cw.world.admin,
        calc_version="7a.1",
        data=data,
        fingerprint=hashlib.sha256(canonical.encode()).hexdigest(),
        superseded_at=timezone.now() if superseded else None,
        reopen_reason="Corrección" if superseded else "",
    )


def project_flow(ev_month: str, ac_month: str, **more: Any) -> dict[str, Any]:
    """El mínimo de `data` que leen la tendencia y la tabla de meses."""
    return {"project": {"ev_month": ev_month, "ac_direct_month": ac_month, **more}}
```

`server/suno/closing/tests/test_models.py`:

```python
"""Modelos del cierre (spec 1): restricciones de la BD y la foto inmutable."""

from __future__ import annotations

import unittest
from datetime import date

from django.db import IntegrityError, InternalError, transaction
from django.test import TestCase
from django.utils import timezone

from suno.core.models import CostEntry, PeriodClose, PeriodSnapshot, PeriodStatus
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import MARCH, closing_world, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class PeriodCloseConstraintTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()

    def make(self, **fields: object) -> PeriodClose:
        values: dict[str, object] = {
            "org": self.cw.world.org,
            "project": self.cw.project,
            "month": MARCH,
        }
        values.update(fields)
        return PeriodClose.objects.create(**values)

    def test_a_new_row_starts_open_without_version(self) -> None:
        period = self.make()
        self.assertEqual((period.status, period.version), (PeriodStatus.OPEN, 0))

    def test_month_is_the_first_day(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(month=date(2026, 3, 2))

    def test_one_row_per_project_and_month(self) -> None:
        self.make()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make()

    def test_closed_needs_who_when_and_a_version(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(status=PeriodStatus.CLOSED, version=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(
                status=PeriodStatus.CLOSED,
                closed_at=timezone.now(),
                closed_by=self.cw.world.admin,
            )

    def test_reopened_needs_who_and_a_reason(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.make(reopened_at=timezone.now(), reopened_by=self.cw.world.admin)


@skip_without_db
class PeriodSnapshotTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()
        self.snapshot = stored_snapshot(self.cw, MARCH, project_flow("100", "50"))

    def test_one_current_version_per_month(self) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            PeriodSnapshot.objects.create(
                org=self.cw.world.org,
                period=self.snapshot.period,
                version=2,
                taken_at=timezone.now(),
                taken_by=self.cw.world.admin,
                calc_version="7a.1",
                data={},
                fingerprint="0" * 64,
            )

    def test_the_database_refuses_to_change_or_delete_a_snapshot(self) -> None:
        with self.assertRaises(InternalError), transaction.atomic():
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(data={"otra": "cosa"})
        with self.assertRaises(InternalError), transaction.atomic():
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).delete()

    def test_superseding_once_is_the_only_allowed_change(self) -> None:
        PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(
            superseded_at=timezone.now(), reopen_reason="Faltaba una factura"
        )
        with self.assertRaises(InternalError), transaction.atomic():
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(reopen_reason="Otro motivo")

    def test_superseded_needs_its_reason(self) -> None:
        # El disparador (BEFORE) lo rechaza antes que el CHECK: llega como InternalError.
        with self.assertRaises(InternalError), transaction.atomic():
            PeriodSnapshot.objects.filter(pk=self.snapshot.pk).update(superseded_at=timezone.now())


@skip_without_db
class DocumentDateTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()

    def test_document_date_is_before_the_applied_date(self) -> None:
        late = self.cw.cost("100.00", date(2026, 4, 1), document_date=date(2026, 3, 20))
        self.assertTrue(late.is_late)
        self.assertFalse(self.cw.cost("100.00", date(2026, 4, 2)).is_late)
        with self.assertRaises(IntegrityError), transaction.atomic():
            CostEntry.objects.filter(pk=late.pk).update(document_date=date(2026, 4, 1))
```

La violación de un `CHECK` llega como `IntegrityError`; un `RAISE EXCEPTION` del disparador (SQLSTATE `P0001`), como `InternalError`.

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_models.py`
Expected: FAIL (`ImportError: cannot import name 'PeriodClose'`).

- [ ] **Step 3: Modelos**

`server/suno/core/models/closing.py`:

```python
"""Cierre mensual de costos por obra (costos, pieza 7a).

Diseño: plans/2026-11-29-costos-pieza7a-cierre-design.md, sección 1.

- `PeriodClose`: el estado de un mes natural de la obra. Un mes sin fila está abierto; uno
  reabierto vuelve a `open`. Solo bloquea el libro de costos (decisión 2 de la spec).
- `PeriodSnapshot`: la foto de cada cierre, versionada e inmutable (la BD lo exige con el
  disparador `period_snapshot_immutable` de la migración 0033). La vigente es la única sin
  `superseded_at`; una reapertura la deja como historial con su motivo.
"""

from __future__ import annotations

import uuid

from django.db import models

from .base import OrgScopedModel


class PeriodStatus(models.TextChoices):
    """Preparado para más estados ("en revisión" queda fuera de esta pieza, spec 5)."""

    OPEN = "open", "Abierto"
    CLOSED = "closed", "Cerrado"


class PeriodClose(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project",
        on_delete=models.PROTECT,
        related_name="period_closes",
        verbose_name="proyecto",
    )
    #: Primer día del mes.
    month = models.DateField(verbose_name="mes")
    status = models.CharField(
        max_length=10,
        choices=PeriodStatus.choices,
        default=PeriodStatus.OPEN,
        verbose_name="estado",
    )
    #: Último cierre.
    closed_at = models.DateTimeField(null=True, blank=True, verbose_name="cerrado el")
    closed_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="cerró",
    )
    #: Última reapertura.
    reopened_at = models.DateTimeField(null=True, blank=True, verbose_name="reabierto el")
    reopened_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="reabrió",
    )
    reopen_reason = models.CharField(max_length=500, blank=True, verbose_name="motivo")
    #: Número de la foto vigente; 0 si nunca se cerró.
    version = models.PositiveIntegerField(default=0, verbose_name="versión")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "period_close"
        ordering = ["project", "month"]
        verbose_name = "cierre de mes"
        verbose_name_plural = "cierres de mes"
        constraints = [
            models.UniqueConstraint(fields=["project", "month"], name="period_close_month_uq"),
            models.CheckConstraint(condition=models.Q(month__day=1), name="period_close_first_day"),
            models.CheckConstraint(
                condition=~models.Q(status="closed")
                | models.Q(closed_at__isnull=False, closed_by__isnull=False, version__gte=1),
                name="period_close_closed_ok",
            ),
            models.CheckConstraint(
                condition=models.Q(reopened_at__isnull=True)
                | (models.Q(reopened_by__isnull=False) & ~models.Q(reopen_reason="")),
                name="period_close_reopen_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.project_id}:{self.month:%Y-%m}:{self.status}"


class PeriodSnapshot(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    period = models.ForeignKey(
        PeriodClose, on_delete=models.PROTECT, related_name="snapshots", verbose_name="mes"
    )
    version = models.PositiveIntegerField(verbose_name="versión")
    taken_at = models.DateTimeField(verbose_name="tomada el")
    taken_by = models.ForeignKey(
        "core.AppUser", on_delete=models.PROTECT, related_name="+", verbose_name="cerró"
    )
    #: Las versiones de presupuesto vigentes al cerrar, una por presupuesto (⚑D3).
    budget_versions = models.ManyToManyField(
        "core.BudgetVersion", related_name="+", blank=True, verbose_name="versiones de presupuesto"
    )
    #: Versión del cálculo, para leer fotos viejas si el cálculo cambia (⚑D29).
    calc_version = models.CharField(max_length=20, verbose_name="versión del cálculo")
    data = models.JSONField(verbose_name="foto")
    #: SHA-256 de `data` en JSON canónico (`closing.snapshot.canonical`).
    fingerprint = models.CharField(max_length=64, verbose_name="huella")
    superseded_at = models.DateTimeField(null=True, blank=True, verbose_name="reemplazada el")
    reopen_reason = models.CharField(max_length=500, blank=True, verbose_name="motivo")

    class Meta:
        db_table = "period_snapshot"
        ordering = ["period", "version"]
        verbose_name = "foto de cierre"
        verbose_name_plural = "fotos de cierre"
        constraints = [
            models.UniqueConstraint(fields=["period", "version"], name="period_snapshot_version_uq"),
            models.UniqueConstraint(
                fields=["period"],
                condition=models.Q(superseded_at__isnull=True),
                name="period_snapshot_one_current",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="period_snapshot_version_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(superseded_at__isnull=True, reopen_reason="")
                | (models.Q(superseded_at__isnull=False) & ~models.Q(reopen_reason="")),
                name="period_snapshot_superseded_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.period_id}:v{self.version}"
```

En `server/suno/core/models/cost.py`, en `CostEntry`, después de `incurred_on`:

```python
    #: Costos, pieza 7a: la fecha original cuando el movimiento se corrió a un mes abierto
    #: porque el suyo estaba cerrado ("tardío"). Nula cuando coincide con `incurred_on`.
    document_date = models.DateField(null=True, blank=True, verbose_name="fecha del documento")
```

En su `Meta.indexes`:

```python
            models.Index(
                fields=["project", "document_date"],
                condition=models.Q(document_date__isnull=False),
                name="cost_entry_late_idx",
            ),
```

En `Meta.constraints` (⚑D25):

```python
            models.CheckConstraint(
                condition=models.Q(document_date__isnull=True)
                | models.Q(document_date__lt=models.F("incurred_on")),
                name="cost_entry_document_date_before",
            ),
```

Y después de `from_document`:

```python
    @property
    def is_late(self) -> bool:
        """Se corrió al primer día abierto porque su mes estaba cerrado (pieza 7a)."""
        return self.document_date is not None
```

En `server/suno/core/models/__init__.py`, junto a los demás:

```python
from .closing import PeriodClose, PeriodSnapshot, PeriodStatus
```

y los tres nombres en `__all__` (orden alfabético).

- [ ] **Step 4: Generar la migración y agregar el disparador (⚑D2)**

```bash
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations core --name closing"
```

Expected: `server/suno/core/migrations/0033_closing.py` con `AddField` de `costentry.document_date`, los dos `CreateModel`, el índice y las restricciones. Antes de `class Migration`, agregar:

```python
#: Costos, pieza 7a (⚑D2): la foto no se edita ni se borra. Lo único permitido es llenar una vez
#: `superseded_at` con su motivo (la reapertura). `TRUNCATE` (el vaciado de las pruebas) no
#: dispara triggers de fila. `data` es jsonb: su texto es una forma normalizada y estable.
IMMUTABLE_SNAPSHOT = """
CREATE FUNCTION period_snapshot_immutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'period_snapshot es inmutable: no se borra';
    END IF;
    IF NEW.id <> OLD.id OR NEW.org_id <> OLD.org_id OR NEW.period_id <> OLD.period_id
       OR NEW.version <> OLD.version OR NEW.taken_at <> OLD.taken_at
       OR NEW.taken_by_id <> OLD.taken_by_id OR NEW.calc_version <> OLD.calc_version
       OR NEW.data::text <> OLD.data::text OR NEW.fingerprint <> OLD.fingerprint THEN
        RAISE EXCEPTION 'period_snapshot es inmutable: solo se marca como reemplazada';
    END IF;
    IF OLD.superseded_at IS NOT NULL
       AND (NEW.superseded_at IS DISTINCT FROM OLD.superseded_at
            OR NEW.reopen_reason <> OLD.reopen_reason) THEN
        RAISE EXCEPTION 'period_snapshot ya está reemplazada';
    END IF;
    IF NEW.superseded_at IS NOT NULL AND NEW.reopen_reason = '' THEN
        RAISE EXCEPTION 'period_snapshot reemplazada sin motivo';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER period_snapshot_immutable
    BEFORE UPDATE OR DELETE ON period_snapshot
    FOR EACH ROW EXECUTE FUNCTION period_snapshot_immutable();
"""
```

y al final de `operations`:

```python
        migrations.RunSQL(
            sql=IMMUTABLE_SNAPSHOT,
            reverse_sql=(
                "DROP TRIGGER IF EXISTS period_snapshot_immutable ON period_snapshot;"
                "DROP FUNCTION IF EXISTS period_snapshot_immutable();"
            ),
        ),
```

- [ ] **Step 5: Admin de solo lectura**

En `server/suno/core/admin.py` (importar los dos modelos con los demás; `ReadOnlyAdmin` ya se importa de `suno.backoffice.admin_base`):

```python
@admin.register(PeriodClose)
class PeriodCloseAdmin(ReadOnlyAdmin):
    """Costos, pieza 7a: se cierra y se reabre desde la pestaña Cierres, con auditoría."""

    list_display = ("project", "month", "status", "version", "closed_at", "reopened_at")
    list_filter = ("status",)


@admin.register(PeriodSnapshot)
class PeriodSnapshotAdmin(ReadOnlyAdmin):
    """La foto es inmutable (también en la BD)."""

    list_display = ("period", "version", "taken_at", "superseded_at", "fingerprint")
```

- [ ] **Step 6: Correr y ver que pasan**

```bash
bash infra/scripts/test_docker.sh suno/closing/tests/test_models.py suno/costs/tests/test_models.py suno/backoffice
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
```

Expected: PASS; `No changes detected`. Si alguna prueba del back-office recorre los modelos registrados en el Admin (p. ej. que todo `OrgScopedModel` tenga Admin, o que los de solo lectura no tengan acciones), ajustarla para incluir los dos nuevos.

- [ ] **Step 7: Commit**

```bash
git add server/suno/core/models server/suno/core/migrations/0033_closing.py server/suno/core/admin.py server/suno/closing server/suno/costs/tests/factories.py
git commit -m "feat(closing): period close and immutable snapshot models, late document date

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Meses naturales y corrimiento (puro)

**Files:**
- Create: `server/suno/closing/months.py`
- Test: `server/suno/closing/tests/test_months.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_months.py`:

```python
"""Meses del cierre y corrimiento de fechas (spec 2.3). Puro."""

from __future__ import annotations

from datetime import date

from django.test import SimpleTestCase

from suno.closing import months

JAN, FEB, MAR, APR = (date(2026, m, 1) for m in (1, 2, 3, 4))


class MonthTests(SimpleTestCase):
    def test_start_end_and_add(self) -> None:
        self.assertEqual(months.month_start(date(2026, 2, 17)), FEB)
        self.assertEqual(months.month_end(FEB), date(2026, 2, 28))
        self.assertEqual(months.month_end(date(2024, 2, 10)), date(2024, 2, 29))
        self.assertEqual(months.add_months(date(2025, 12, 1), 1), JAN)
        self.assertEqual(months.add_months(JAN, -1), date(2025, 12, 1))

    def test_between_includes_both_ends(self) -> None:
        self.assertEqual(
            months.months_between(date(2026, 1, 20), date(2026, 3, 2)), [JAN, FEB, MAR]
        )
        self.assertEqual(months.months_between(MAR, JAN), [])

    def test_slug_round_trip(self) -> None:
        self.assertEqual(months.slug(MAR), "2026-03")
        self.assertEqual(months.parse_slug("2026-03"), MAR)
        for bad in ("2026-3", "2026-13", "abcd-ef", "", "2026-03-01", "0000-01"):
            with self.subTest(bad=bad):
                self.assertIsNone(months.parse_slug(bad))

    def test_label_is_the_one_of_the_control(self) -> None:
        self.assertEqual(months.label(MAR), "Mar-2026")


class ShiftTests(SimpleTestCase):
    def test_an_open_month_keeps_the_date(self) -> None:
        self.assertEqual(months.shift(date(2026, 3, 20), {FEB}), (date(2026, 3, 20), None))

    def test_a_closed_month_moves_to_the_first_day_of_the_first_open_month_after(self) -> None:
        day = date(2026, 1, 20)
        self.assertEqual(months.shift(day, {JAN}), (FEB, day))
        self.assertEqual(months.shift(day, {JAN, FEB, MAR}), (APR, day))

    def test_only_later_months_are_searched(self) -> None:
        self.assertEqual(months.shift(date(2026, 2, 3), {FEB}), (MAR, date(2026, 2, 3)))
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_months.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/closing/months.py`:

```python
"""Meses naturales del cierre (costos, pieza 7a). Puro: sin BD.

Un mes se representa por su primer día. `shift` es el corrimiento de la spec 2.3: lo que llega
con fecha de un mes cerrado entra el primer día del primer mes abierto posterior y conserva su
fecha original como fecha del documento.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from datetime import date, timedelta

from suno.equipment.charts import month_label

ONE_DAY = timedelta(days=1)
_SLUG = re.compile(r"^(\d{4})-(\d{2})$")


def month_start(day: date) -> date:
    return day.replace(day=1)


def add_months(month: date, count: int) -> date:
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def month_end(month: date) -> date:
    return add_months(month_start(month), 1) - ONE_DAY


def months_between(first: date, last: date) -> list[date]:
    """Los meses de `first` a `last`, ambos incluidos; vacío si `last` es anterior."""
    found: list[date] = []
    current, stop = month_start(first), month_start(last)
    while current <= stop:
        found.append(current)
        current = add_months(current, 1)
    return found


def slug(month: date) -> str:
    """`2026-03`, para la URL (⚑D16)."""
    return f"{month.year:04d}-{month.month:02d}"


def parse_slug(text: str) -> date | None:
    """El mes de un `2026-03`; `None` si no es un mes válido (la vista responde 404)."""
    found = _SLUG.match(text or "")
    if found is None:
        return None
    year, month = int(found.group(1)), int(found.group(2))
    if year < 1 or not 1 <= month <= 12:
        return None
    return date(year, month, 1)


def label(month: date) -> str:
    """`Mar-2026`, como los periodos mensuales del control."""
    return month_label(month)


def shift(day: date, closed: Collection[date]) -> tuple[date, date | None]:
    """`(fecha aplicada, fecha del documento)`. Si el mes de `day` está en `closed`, el primer
    día del primer mes abierto posterior y `day`; si no, `(day, None)`."""
    month = month_start(day)
    if month not in closed:
        return day, None
    following = add_months(month, 1)
    while following in closed:
        following = add_months(following, 1)
    return following, day
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_months.py`
Expected: PASS. (Si `test_label_is_the_one_of_the_control` falla, la etiqueta del control cambió: ajustar la prueba a lo que devuelve `control.periods.period_label(MAR, "mes")`, que es la referencia.)

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/months.py server/suno/closing/tests/test_months.py
git commit -m "feat(closing): calendar months and the late-date shift

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Guardia de fechas (`closing.dates`)

**Files:**
- Create: `server/suno/closing/dates.py`
- Test: `server/suno/closing/tests/test_dates.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_dates.py`:

```python
"""Guardia de fechas (spec 2.3): con BD, dentro de la transacción."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from django.db import transaction
from django.test import TestCase
from django.utils import timezone

from suno.closing import dates
from suno.core.models import (
    CostDocumentType,
    CostEntry,
    CostKind,
    CostScope,
    CostStatus,
    PeriodClose,
    PeriodStatus,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import APRIL, MARCH, TODAY, closing_world, mark_closed

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class GuardTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.ctx = self.cw.ctx()

    def unsaved(self, day: date) -> CostEntry:
        return CostEntry(
            org_id=self.cw.world.org.pk,
            project=self.cw.project,
            incurred_on=day,
            kind=CostKind.OTHER,
            description="x",
            amount=Decimal("1.00"),
            document_type=CostDocumentType.OTHER,
            scope=CostScope.INDIRECT,
            status=CostStatus.APPROVED,
        )

    def effective(self, day: date) -> tuple[date, date | None]:
        with transaction.atomic():
            return dates.effective_date(self.ctx, self.cw.project, day)

    def test_open_month_keeps_the_date(self) -> None:
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))

    def test_closed_months_move_to_the_first_open_day(self) -> None:
        mark_closed(self.cw.world, MARCH)
        mark_closed(self.cw.world, APRIL)
        self.assertEqual(
            self.effective(date(2026, 3, 20)), (date(2026, 5, 1), date(2026, 3, 20))
        )

    def test_a_reopened_month_is_open(self) -> None:
        mark_closed(self.cw.world, MARCH)
        PeriodClose.objects.filter(month=MARCH).update(
            status=PeriodStatus.OPEN,
            reopened_at=timezone.now(),
            reopened_by=self.cw.world.admin,
            reopen_reason="Faltaba una factura",
        )
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))

    def test_another_project_closing_does_not_count(self) -> None:
        mark_closed(closing_world("Otra").world, MARCH)
        self.assertEqual(self.effective(date(2026, 3, 20)), (date(2026, 3, 20), None))

    def test_stamp_entries_moves_in_place_and_counts_the_late_ones(self) -> None:
        mark_closed(self.cw.world, MARCH)
        rows = [self.unsaved(date(2026, 3, 31)), self.unsaved(date(2026, 4, 2))]
        with transaction.atomic():
            self.assertEqual(dates.stamp_entries(self.ctx, self.cw.project, rows), 1)
        self.assertEqual((rows[0].incurred_on, rows[0].document_date), (APRIL, date(2026, 3, 31)))
        self.assertEqual((rows[1].incurred_on, rows[1].document_date), (date(2026, 4, 2), None))

    def test_stamping_twice_keeps_the_original_date(self) -> None:
        mark_closed(self.cw.world, MARCH)
        row = self.unsaved(date(2026, 3, 31))
        with transaction.atomic():
            dates.stamp_entries(self.ctx, self.cw.project, [row])
            dates.stamp_entries(self.ctx, self.cw.project, [row])
        self.assertEqual((row.incurred_on, row.document_date), (APRIL, date(2026, 3, 31)))

    def test_outside_a_transaction_is_a_programming_error(self) -> None:
        # `TestCase` envuelve cada prueba en una transacción: se simula que no la hay.
        with mock.patch.object(dates, "_in_transaction", return_value=False):
            with self.assertRaises(RuntimeError):
                dates.effective_date(self.ctx, self.cw.project, date(2026, 3, 20))
            with self.assertRaises(RuntimeError):
                dates.stamp_entries(self.ctx, self.cw.project, [self.unsaved(date(2026, 3, 1))])

    def test_notice_and_closed_labels(self) -> None:
        self.assertEqual(dates.late_notice(self.ctx, self.cw.project, date(2026, 3, 20)), "")
        mark_closed(self.cw.world, MARCH)
        self.assertEqual(
            dates.late_notice(self.ctx, self.cw.project, date(2026, 3, 20)),
            "El mes Mar-2026 está cerrado; este movimiento quedará con fecha 01/04/2026.",
        )
        self.assertEqual(dates.closed_labels(self.ctx, self.cw.project), ["Mar-2026"])
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_dates.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/closing/dates.py`:

```python
"""Guardia de fechas del libro de costos (costos, pieza 7a, spec 2.3).

Todo camino que crea o aprueba un movimiento **aprobado** del libro llama a `effective_date` o
a `stamp_entries` dentro de su `transaction.atomic`, con la fila del proyecto ya bloqueada
(`materials.common.lock_project`): así un cierre y una aprobación se serializan y lo aprobado
después de un cierre nunca cae en el mes cerrado. Un borrador conserva su fecha: se corre al
aprobarse.

`LEDGER_WRITERS` y `DRAFT_WRITERS` son el registro de caminos que escriben en el libro; la prueba
`closing/tests/test_writer_registry.py` recorre el código y falla si aparece uno nuevo sin
registrar (⚑D32).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from django.db import transaction

from suno.core.context import RequestContext
from suno.core.models import CostEntry, PeriodClose, PeriodStatus, Project
from suno.core.scoping import scoped_qs

from .months import label, month_start, shift

#: Funciones que escriben movimientos aprobados: todas llaman a la guardia.
LEDGER_WRITERS = frozenset(
    {
        "suno.costs.services.approve",
        "suno.costs.services.reverse",
        "suno.contracts.certificates.post_to_ledger",
        "suno.contracts.certificates.void_certificate",
        "suno.materials.common.reverse_entries",
        "suno.materials.purchases._post_direct",
        "suno.materials.cuts._post",
        "suno.materials.adjustments._post_shortage",
        "suno.labor.approval._post",
    }
)
#: Funciones que solo escriben borradores: la guardia actúa cuando se aprueban.
DRAFT_WRITERS = frozenset({"suno.costs.services.create_draft", "suno.costs.importer.apply"})
#: Los nombres que cuentan como "llama a la guardia" en la prueba del registro.
GUARD_CALLS = frozenset({"effective_date", "stamp_entries"})


def _in_transaction() -> bool:
    return transaction.get_connection().in_atomic_block


def _require_transaction() -> None:
    if not _in_transaction():
        raise RuntimeError(
            "La guardia de fechas va dentro de transaction.atomic, con el proyecto bloqueado."
        )


def closed_months(ctx: RequestContext, project: Project, *, since: date) -> frozenset[date]:
    """Los meses cerrados de la obra desde el mes de `since` (los anteriores no importan)."""
    return frozenset(
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED, month__gte=month_start(since))
        .values_list("month", flat=True)
    )


def effective_date(ctx: RequestContext, project: Project, day: date) -> tuple[date, date | None]:
    """`(incurred_on, document_date)` para un movimiento con fecha `day` (⚑D4)."""
    _require_transaction()
    return shift(day, closed_months(ctx, project, since=day))


def stamp_entries(ctx: RequestContext, project: Project, entries: Sequence[CostEntry]) -> int:
    """Corre en su sitio `incurred_on` y llena `document_date` de movimientos sin guardar o por
    aprobar, con una sola consulta. Idempotente: parte de la fecha original si ya la tiene.
    Devuelve cuántos quedaron tardíos."""
    if not entries:
        return 0
    _require_transaction()
    originals = [entry.document_date or entry.incurred_on for entry in entries]
    closed = closed_months(ctx, project, since=min(originals))
    late = 0
    for entry, day in zip(entries, originals, strict=True):
        entry.incurred_on, entry.document_date = shift(day, closed)
        late += entry.document_date is not None
    return late


def late_notice(ctx: RequestContext, project: Project, day: date | None) -> str:
    """El aviso de la spec 3.3, para mostrar antes de aprobar; vacío si el mes está abierto.
    Solo lectura: no exige transacción (lo que vale es la guardia al aprobar)."""
    if day is None:
        return ""
    applied, original = shift(day, closed_months(ctx, project, since=day))
    if original is None:
        return ""
    return (
        f"El mes {label(month_start(original))} está cerrado; este movimiento quedará con "
        f"fecha {applied:%d/%m/%Y}."
    )


def closed_labels(ctx: RequestContext, project: Project) -> list[str]:
    """Los meses cerrados de la obra (`Mar-2026`), para el formulario del libro (⚑D18)."""
    return [
        label(month)
        for month in scoped_qs(ctx, PeriodClose)
        .filter(project=project, status=PeriodStatus.CLOSED)
        .order_by("month")
        .values_list("month", flat=True)
    ]
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_dates.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/dates.py server/suno/closing/tests/test_dates.py
git commit -m "feat(closing): ledger date guard with the registry of writers

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: La guardia en todos los caminos que escriben en el libro

**Files:**
- Modify: `server/suno/costs/services.py`, `server/suno/contracts/certificates.py`, `server/suno/materials/common.py`, `server/suno/materials/purchases.py`, `server/suno/materials/cuts.py`, `server/suno/materials/adjustments.py`, `server/suno/labor/approval.py`
- Test: `server/suno/costs/tests/test_services.py`, `server/suno/contracts/tests/test_ledger_posting.py`, `server/suno/materials/tests/test_purchases.py`, `server/suno/materials/tests/test_cuts.py`, `server/suno/materials/tests/test_adjustments.py`, `server/suno/labor/tests/test_approval.py`

Cada prueba va en la clase que ya arma el documento aprobable de ese camino (mismos `setUp` y ayudantes), con el mes cerrado por `closing.tests.factories.mark_closed(world, mes)`. Patrón de cada camino: con el mes cerrado, el movimiento queda con `incurred_on` = primer día abierto y `document_date` = fecha original; con el mes abierto, igual que hoy (las pruebas actuales lo cubren); el documento de origen conserva su fecha.

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/costs/tests/test_services.py` — imports nuevos: `from django.test.utils import CaptureQueriesContext` y `from suno.closing.tests.factories import mark_closed`. En `CostServiceTests`:

```python
    # Costos, pieza 7a (spec 2.3): la guardia de fechas.

    def test_approving_a_draft_of_a_closed_month_moves_it_to_the_first_open_day(self) -> None:
        draft = self.create(self.contributor)  # 10/03/2026
        mark_closed(self.world, date(2026, 3, 1))
        services.approve(self.world.ctx(self.world.supervisor), self.project, draft.pk)
        draft.refresh_from_db()
        self.assertEqual(
            (draft.incurred_on, draft.document_date), (date(2026, 4, 1), date(2026, 3, 10))
        )
        event = AuditEvent.objects.get(action=AuditAction.COST_APPROVED, target=f"cost:{draft.pk}")
        self.assertEqual(
            (event.metadata["incurred_on"], event.metadata["document_date"]),
            ("2026-04-01", "2026-03-10"),
        )

    def test_approving_in_an_open_month_keeps_the_date(self) -> None:
        draft = self.create(self.contributor)
        mark_closed(self.world, date(2026, 2, 1))
        services.approve(self.world.ctx(self.world.supervisor), self.project, draft.pk)
        draft.refresh_from_db()
        self.assertEqual((draft.incurred_on, draft.document_date), (date(2026, 3, 10), None))

    def test_reversing_an_entry_of_a_closed_month_lands_today_in_the_open_month(self) -> None:
        original = entry(self.world, status=CostStatus.APPROVED, day=date(2026, 3, 10))
        mark_closed(self.world, date(2026, 3, 1))
        reversal = services.reverse(self.world.ctx(), self.project, original.pk, "Duplicado")
        self.assertEqual((reversal.incurred_on, reversal.document_date), (timezone.localdate(), None))
        original.refresh_from_db()
        self.assertEqual(original.incurred_on, date(2026, 3, 10))  # el original no se toca

    def test_approval_locks_the_project_before_the_entry(self) -> None:
        draft = self.create(self.contributor)
        with CaptureQueriesContext(connection) as queries:
            services.approve(self.world.ctx(self.world.supervisor), self.project, draft.pk)
        locks = [q["sql"] for q in queries.captured_queries if " FOR " in q["sql"]]
        self.assertIn('FROM "project"', locks[0])
        self.assertIn('FROM "cost_entry"', locks[1])

    def test_no_row_is_locked_for_someone_who_cannot_approve(self) -> None:
        draft = self.create(self.contributor)
        with CaptureQueriesContext(connection) as queries:
            with self.assertRaises(PermissionDenied):
                services.approve(self.world.ctx(self.viewer), self.project, draft.pk)
        self.assertEqual([q for q in queries.captured_queries if " FOR " in q["sql"]], [])
```

`server/suno/contracts/tests/test_ledger_posting.py` — import `from suno.closing.tests.factories import mark_closed`. En `CertificateApprovalTests` (TODAY = 15/05/2026):

```python
    def test_a_certificate_of_a_closed_month_posts_to_the_first_open_day(self) -> None:
        """Costos, pieza 7a: el acta conserva su periodo; sus movimientos se corren."""
        certificate = self.prepared()
        mark_closed(self.world, date(2026, 3, 1))
        approved = self.approve(certificate)
        self.assertEqual((approved.period_start, approved.period_end), MARCH)
        dates = set(
            CostEntry.objects.filter(certificate=approved).values_list(
                "incurred_on", "document_date"
            )
        )
        self.assertEqual(dates, {(date(2026, 4, 1), date(2026, 3, 31))})

    def test_voiding_after_the_close_reverses_today(self) -> None:
        approved = self.approve(self.prepared())
        mark_closed(self.world, date(2026, 3, 1))
        certificates.void_certificate(
            self.world.ctx(), self.project, self.contract.pk, approved.pk, "Error de cantidades"
        )
        reversals = CostEntry.objects.filter(certificate=approved, reverses__isnull=False)
        self.assertEqual(set(reversals.values_list("incurred_on", "document_date")),
                         {(TODAY, None)})  # fmt: skip

    def test_approval_locks_project_then_contract_then_certificate(self) -> None:
        certificate = self.prepared()
        with CaptureQueriesContext(connection) as queries:
            self.approve(certificate)
        locks = [q["sql"] for q in queries.captured_queries if " FOR " in q["sql"]]
        self.assertIn('FROM "project"', locks[0])
        self.assertIn('FROM "contract"', locks[1])
        self.assertIn('FROM "contract_certificate"', locks[2])
```

(Imports: `from django.db import connection`, `from django.test.utils import CaptureQueriesContext`. Las tablas son `project`, `contract` y `contract_certificate`.)

`server/suno/materials/tests/test_purchases.py` — import `mark_closed`. En `PurchaseTests` (TODAY = 15/04/2026; la compra directa es del 05/03):

```python
    def test_a_direct_purchase_of_a_closed_month_posts_to_the_first_open_day(self) -> None:
        purchase = self.direct()
        self.supported(purchase)
        mark_closed(self.mw.world, date(2026, 3, 1))
        approved = purchases.approve_purchase(self.supervisor, self.project, purchase.pk)
        self.assertEqual(approved.purchased_on, date(2026, 3, 5))
        self.assertEqual(
            set(CostEntry.objects.filter(material_purchase=approved).values_list(
                "incurred_on", "document_date"
            )),
            {(date(2026, 4, 1), date(2026, 3, 5))},
        )  # fmt: skip

    def test_voiding_a_purchase_after_the_close_reverses_today(self) -> None:
        purchase = self.direct()
        self.supported(purchase)
        purchases.approve_purchase(self.supervisor, self.project, purchase.pk)
        mark_closed(self.mw.world, date(2026, 3, 1))
        purchases.void_purchase(self.admin, self.project, purchase.pk, "Factura anulada")
        reversals = CostEntry.objects.filter(material_purchase=purchase, reverses__isnull=False)
        self.assertEqual(set(reversals.values_list("incurred_on", "document_date")),
                         {(TODAY, None)})  # fmt: skip
```

`server/suno/materials/tests/test_cuts.py` — import `mark_closed`. En `CutTests`:

```python
    def test_a_cut_of_a_closed_month_posts_to_the_first_open_day(self) -> None:
        signed = self.signed(MARCH_END)
        mark_closed(self.mw.world, date(2026, 3, 1))
        cut = cuts.approve_cut(self.supervisor, self.project, signed.pk)
        self.assertEqual(cut.period_end, MARCH_END)
        self.assertEqual(
            set(CostEntry.objects.filter(consumption_cut=cut).values_list(
                "incurred_on", "document_date"
            )),
            {(date(2026, 4, 1), MARCH_END)},
        )  # fmt: skip
```

`server/suno/materials/tests/test_adjustments.py` — import `mark_closed`. En `AdjustmentTests`:

```python
    def test_a_shortage_of_a_closed_month_posts_to_the_first_open_day(self) -> None:
        """⚑D7: el ajuste también escribe en el libro y pasa por la guardia."""
        draft = self.count(AdjustmentLineData(self.mw.cement.pk, D("145")))
        mark_closed(self.mw.world, date(2026, 3, 1))
        approved = adjustments.approve_adjustment(self.supervisor, self.project, draft.pk)
        entry = CostEntry.objects.get(inventory_adjustment=approved)
        self.assertEqual(
            (approved.counted_on, entry.incurred_on, entry.document_date),
            (date(2026, 3, 31), date(2026, 4, 1), date(2026, 3, 31)),
        )
```

`server/suno/labor/tests/test_approval.py` — import `mark_closed`. En `ApprovalTests` (planilla del 2 al 8 de marzo):

```python
    def test_a_timesheet_of_a_closed_month_posts_to_the_first_open_day(self) -> None:
        self.sign()
        mark_closed(self.lw.world, date(2026, 3, 1))
        sheet = approval.approve_timesheet(self.approver, self.lw.project, self.sheet.pk)
        self.assertEqual((sheet.starts_on, sheet.ends_on), WEEK)
        self.assertEqual(
            set(CostEntry.objects.filter(timesheet=sheet).values_list(
                "incurred_on", "document_date"
            )),
            {(date(2026, 4, 1), WEEK[1])},
        )  # fmt: skip
```

- [ ] **Step 2: Correr y ver que fallan**

```bash
bash infra/scripts/test_docker.sh suno/costs/tests/test_services.py suno/contracts/tests/test_ledger_posting.py suno/materials/tests/test_purchases.py suno/materials/tests/test_cuts.py suno/materials/tests/test_adjustments.py suno/labor/tests/test_approval.py
```

Expected: FAIL en las pruebas nuevas (el movimiento queda en marzo, `document_date` nula, faltan los bloqueos del proyecto).

- [ ] **Step 3: Libro (`costs/services.py`)**

Imports:

```python
from suno.closing.dates import effective_date, stamp_entries
from suno.materials.common import lock_project
```

(`materials.common` solo importa de `suno.core`: no hay ciclo.)

`_metadata` gana la fecha del documento:

```python
def _metadata(entry: CostEntry) -> dict[str, Any]:
    data = {
        "project": str(entry.project_id),
        "incurred_on": entry.incurred_on.isoformat(),
        "kind": entry.kind,
        "scope": entry.scope,
        "amount": str(entry.amount),
        "status": entry.status,
    }
    if entry.document_date is not None:
        data["document_date"] = entry.document_date.isoformat()
    return data
```

`approve` queda (permiso antes y después del bloqueo; orden proyecto → movimiento; ⚑D5):

```python
def approve(ctx: RequestContext, project: Project, entry_id: UUID) -> CostEntry:
    """Aprueba un borrador. Pieza 7a: si su mes está cerrado, se corre al primer día abierto y
    conserva su fecha como fecha del documento (`closing.dates`)."""
    if not can_approve_costs(ctx, project):
        raise PermissionDenied
    with transaction.atomic():
        lock_project(ctx, project)
        entry = _locked(ctx, project, entry_id)
        if not can_approve_costs(ctx, project):
            raise PermissionDenied
        _require_decidable(ctx, entry)
        if entry.attachment_id is None:
            raise CostRejected(["Adjunta el soporte antes de aprobar."])
        stamp_entries(ctx, project, [entry])
        entry.status = CostStatus.APPROVED
        entry.decided_by_id = ctx.user_id
        entry.decided_at = timezone.now()
        entry.decision_note = ""
        entry.save(
            update_fields=[
                "status", "decided_by", "decided_at", "decision_note",
                "incurred_on", "document_date",
            ]
        )  # fmt: skip
        audit.record(
            ctx,
            action=AuditAction.COST_APPROVED,
            target=f"cost:{entry.pk}",
            metadata=_metadata(entry),
        )
    return entry
```

En `reverse`: antes de `with transaction.atomic():`, `if not can_reverse_costs(ctx, project): raise PermissionDenied`; como primera línea dentro, `lock_project(ctx, project)`; y antes de crear el reverso:

```python
        incurred_on, document_date = effective_date(ctx, project, timezone.localdate())
```

con `incurred_on=incurred_on, document_date=document_date,` en el `create(...)` (en lugar de `incurred_on=timezone.localdate()`). (⚑D30: hoy nunca está en un mes cerrado; la guardia queda por si cambia la regla.)

- [ ] **Step 4: Actas (`contracts/certificates.py`)**

Imports: `from suno.closing.dates import stamp_entries` y `from suno.materials.common import lock_project` (comprobar que `materials.common` no importa de `contracts`: hoy solo importa `suno.core.models.contract.OPEN_STATES`, así que no hay ciclo).

En `post_to_ledger`, justo antes de `scoped_qs(ctx, CostEntry).bulk_create(entries)`:

```python
    stamp_entries(ctx, project, entries)  # pieza 7a: el acta conserva su periodo
```

En `approve_certificate`, dentro de `with transaction.atomic():` y antes de `locked_contract(...)`:

```python
        lock_project(ctx, project)  # pieza 7a: proyecto → contrato → acta (⚑D5)
```

y antes del `with`, `if not can_approve_costs(ctx, project): raise PermissionDenied` (la comprobación de dentro se queda). En `void_certificate`, lo mismo con `can_reverse_costs` y `lock_project`, y antes de `scoped_qs(ctx, CostEntry).bulk_create(reversals)`:

```python
        stamp_entries(ctx, project, reversals)
```

- [ ] **Step 5: Materiales y tareo**

`materials/common.py` — import `from suno.closing.dates import stamp_entries` (comprobar con `python -c "import suno.closing.dates"` en el contenedor que no hay ciclo: `closing.dates` solo importa `suno.core`). En `reverse_entries`, antes de `scoped_qs(ctx, CostEntry).bulk_create(reversals)`:

```python
    stamp_entries(ctx, project, reversals)  # pieza 7a: hoy, que nunca está cerrado (⚑D30)
```

`materials/purchases.py` (`_post_direct`), `materials/cuts.py` (`_post`) y `labor/approval.py` (`_post`) — import `from suno.closing.dates import stamp_entries` y, en cada una, antes de `scoped_qs(ctx, CostEntry).bulk_create(entries)`:

```python
    stamp_entries(ctx, project, entries)  # pieza 7a: el documento conserva su fecha
```

`materials/adjustments.py` (`_post_shortage`) — import `from suno.closing.dates import effective_date`; al principio de la función:

```python
    incurred_on, document_date = effective_date(ctx, project, adjustment.counted_on)
```

y en el `create(...)`: `incurred_on=incurred_on, document_date=document_date,` en lugar de `incurred_on=adjustment.counted_on,`.

Los cuatro ya corren con `lock_project` antes del documento (6c y 6d): no cambia el orden de bloqueo.

- [ ] **Step 6: Correr y ver que pasan**

```bash
bash infra/scripts/test_docker.sh suno/costs suno/contracts suno/materials suno/labor suno/closing
```

Expected: PASS (las pruebas viejas siguen verdes: sin meses cerrados la guardia no cambia nada). Si alguna prueba vieja cuenta consultas (`assertNumQueries`) de una aprobación, sube en 1 (la de `closed_months`) o en 2 (más `lock_project` en libro y actas): actualizar el número con un comentario `# + guardia de fechas (pieza 7a)`.

- [ ] **Step 7: Commit**

```bash
git add server/suno/costs server/suno/contracts server/suno/materials server/suno/labor
git commit -m "feat(closing): every ledger writer goes through the date guard under the project lock

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Prueba del registro de caminos que escriben en el libro (⚑D32)

**Files:**
- Test: `server/suno/closing/tests/test_writer_registry.py`

- [ ] **Step 1: Escribir la prueba**

`server/suno/closing/tests/test_writer_registry.py`:

```python
"""Ningún camino nuevo escribe en el libro sin la guardia de fechas (spec 2.3, ⚑D32).

Recorre con `ast` el código de producción (sin pruebas, migraciones ni comandos) y encuentra las
funciones que:
- construyen un `CostEntry(...)`;
- llaman `.create(...)` sobre `scoped_qs(<ctx>, CostEntry)`;
- asignan `<algo>.status = CostStatus.APPROVED`.
Cada una debe estar en `closing.dates.LEDGER_WRITERS` (y llamar a `effective_date` o a
`stamp_entries`) o en `DRAFT_WRITERS` (solo borradores, que se corren al aprobarse).
"""

from __future__ import annotations

import ast
from pathlib import Path

from django.test import SimpleTestCase

from suno.closing.dates import DRAFT_WRITERS, GUARD_CALLS, LEDGER_WRITERS

ROOT = Path(__file__).resolve().parents[2]  # server/suno
SKIPPED = {"tests", "migrations", "management"}


def _module(path: Path) -> str:
    return ".".join(("suno", *path.relative_to(ROOT).with_suffix("").parts))


def _is_cost_entry(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "CostEntry"


def _writes(function: ast.AST) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            if _is_cost_entry(node.func):
                return True
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "create"
                and isinstance(func.value, ast.Call)
                and isinstance(func.value.func, ast.Name)
                and func.value.func.id == "scoped_qs"
                and len(func.value.args) == 2
                and _is_cost_entry(func.value.args[1])
            ):
                return True
        if isinstance(node, ast.Assign):
            target = node.targets[0]
            value = node.value
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "status"
                and isinstance(value, ast.Attribute)
                and value.attr == "APPROVED"
                and isinstance(value.value, ast.Name)
                and value.value.id == "CostStatus"
            ):
                return True
    return False


def _calls_guard(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in GUARD_CALLS
        for node in ast.walk(function)
    )


def ledger_functions() -> dict[str, ast.AST]:
    found: dict[str, ast.AST] = {}
    for path in sorted(ROOT.rglob("*.py")):
        if SKIPPED & set(path.relative_to(ROOT).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and _writes(node):
                found[f"{_module(path)}.{node.name}"] = node
    return found


class WriterRegistryTests(SimpleTestCase):
    def test_every_ledger_writer_is_registered(self) -> None:
        found = ledger_functions()
        unknown = sorted(set(found) - LEDGER_WRITERS - DRAFT_WRITERS)
        self.assertEqual(
            unknown, [], "Camino nuevo que escribe en el libro: regístralo en closing.dates"
        )

    def test_the_registry_has_no_stale_names(self) -> None:
        found = ledger_functions()
        self.assertEqual(sorted((LEDGER_WRITERS | DRAFT_WRITERS) - set(found)), [])

    def test_every_approved_writer_calls_the_guard(self) -> None:
        found = ledger_functions()
        missing = sorted(name for name in LEDGER_WRITERS if not _calls_guard(found[name]))
        self.assertEqual(missing, [])

    def test_the_walk_sees_a_new_writer(self) -> None:
        """La prueba no es vacía: un escritor nuevo sin guardia se detecta."""
        source = "def new_path(ctx):\n    scoped_qs(ctx, CostEntry).create(amount=1)\n"
        function = ast.parse(source).body[0]
        self.assertTrue(_writes(function))
        self.assertFalse(_calls_guard(function))
```

- [ ] **Step 2: Correr**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_writer_registry.py`
Expected: PASS. Si `test_every_ledger_writer_is_registered` lista algo inesperado (p. ej. una función anidada o un camino que el plan no vio), **no** agregarlo a ciegas: revisar si escribe aprobados (entonces lleva guardia y prueba como en la Task 5) o borradores (a `DRAFT_WRITERS`), y anotarlo en el registro de avance. Si lista `suno.costs.services.update_draft` u otra que solo pone `status = DRAFT`, el detector no la debería ver; si la ve, el detector está mal.

- [ ] **Step 3: Commit**

```bash
git add server/suno/closing/tests/test_writer_registry.py
git commit -m "test(closing): walk the code so no ledger writer skips the date guard

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Los cuatro EAC y su rango (puro)

**Files:**
- Create: `server/suno/closing/eac.py`
- Test: `server/suno/closing/tests/test_eac.py`

Números del ejemplo: BAC 3.600.000; EV 900.000; AC directo 600.000; PV 1.200.000.
- Por CPI: 600.000 + 2.700.000 × 600.000 / 900.000 = **2.400.000,00**.
- Por CPI × SPI: 600.000 + 2.700.000 × 600.000 × 1.200.000 / 900.000² = **3.000.000,00**.
- Presupuesto restante: 600.000 + 2.700.000 = **3.300.000,00**.
- Tendencia con (EV 100, AC 50), (100, 200), (100, 100): ΣEV 300, ΣAC 350 → 600.000 + 2.700.000 × 350 / 300 = **3.750.000,00** (con el promedio de los CPI, 2+0,5+1 / 3 = 1,1667, daría 2.914.285,71: la prueba lo descarta).

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_eac.py`:

```python
"""EAC por método (spec 2.2). Puro."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from suno.closing import eac
from suno.closing.eac import CPI, CPI_SPI, REMAINING, TREND, MonthFlow

D = Decimal
JAN, FEB, MAR = (date(2026, m, 1) for m in (1, 2, 3))
FLOWS = (MonthFlow(JAN, D("100"), D("50")), MonthFlow(FEB, D("100"), D("200")),
         MonthFlow(MAR, D("100"), D("100")))  # fmt: skip
BASE = {"bac": D("3600000.00"), "ev": D("900000.00"), "ac": D("600000.00"), "pv": D("1200000.00")}


def values(found: eac.EacRange) -> dict[str, Decimal | None]:
    return {estimate.method: estimate.eac for estimate in found.estimates}


class EstimateTests(SimpleTestCase):
    def test_the_four_methods(self) -> None:
        found = eac.estimate_range(**BASE, trend=FLOWS)
        self.assertEqual(
            values(found),
            {CPI: D("2400000.00"), CPI_SPI: D("3000000.00"), REMAINING: D("3300000.00"),
             TREND: D("3750000.00")},
        )  # fmt: skip
        self.assertEqual(found.get(CPI).vac, D("1200000.00"))
        self.assertEqual(found.trend_cpi, D("0.86"))

    def test_the_trend_is_a_ratio_of_sums_not_an_average_of_indices(self) -> None:
        found = eac.estimate_range(**BASE, trend=FLOWS)
        self.assertNotEqual(found.get(TREND).eac, D("2914285.71"))

    def test_lowest_highest_and_over_budget(self) -> None:
        found = eac.estimate_range(**BASE, trend=FLOWS)
        self.assertTrue(found.get(CPI).lowest)
        self.assertTrue(found.get(TREND).highest)
        self.assertEqual(
            [e.method for e in found.estimates if e.over_budget], [TREND]
        )  # 3.750.000 > BAC
        self.assertEqual((found.low, found.high), (D("2400000.00"), D("3750000.00")))

    def test_without_cpi_only_the_remaining_budget_is_left(self) -> None:
        found = eac.estimate_range(**{**BASE, "ac": D("0")}, trend=None)
        self.assertEqual(
            values(found),
            {CPI: None, CPI_SPI: None, REMAINING: D("2700000.00"), TREND: None},
        )
        # Un solo valor: no hay mínimo ni máximo que marcar (⚑D12).
        self.assertFalse(any(e.lowest or e.highest for e in found.estimates))

    def test_without_ev_there_is_no_cpi(self) -> None:
        found = eac.estimate_range(**{**BASE, "ev": D("0")}, trend=None)
        self.assertIsNone(found.get(CPI).eac)
        self.assertIsNone(found.get(CPI_SPI).eac)

    def test_without_spi(self) -> None:
        found = eac.estimate_range(**{**BASE, "pv": D("0")}, trend=None)
        self.assertEqual(found.get(CPI).eac, D("2400000.00"))
        self.assertIsNone(found.get(CPI_SPI).eac)

    def test_trend_is_empty_when_the_months_add_no_cost(self) -> None:
        zero = tuple(MonthFlow(f.month, f.ev, D("0")) for f in FLOWS)
        self.assertIsNone(eac.estimate_range(**BASE, trend=zero).get(TREND).eac)
        no_ev = tuple(MonthFlow(f.month, D("0"), f.ac) for f in FLOWS)
        self.assertIsNone(eac.estimate_range(**BASE, trend=no_ev).get(TREND).eac)

    def test_indicative_below_twenty_percent(self) -> None:
        self.assertFalse(eac.estimate_range(**BASE, trend=None).indicative)  # 25 %
        self.assertTrue(eac.estimate_range(**{**BASE, "ev": D("500000.00")}, trend=None).indicative)
        self.assertTrue(eac.estimate_range(**{**BASE, "bac": D("0")}, trend=None).indicative)

    def test_eac_by_cpi_alone(self) -> None:
        self.assertEqual(eac.eac_by_cpi(D("3600000"), D("900000"), D("600000")), D("2400000.00"))
        self.assertIsNone(eac.eac_by_cpi(D("3600000"), D("0"), D("600000")))
        self.assertIsNone(eac.eac_by_cpi(D("0"), D("10"), D("10")))


class TrendWindowTests(SimpleTestCase):
    def test_three_consecutive_months_ending_in_the_last(self) -> None:
        self.assertEqual(eac.trend_window(FLOWS, MAR), FLOWS)

    def test_fewer_than_three_or_a_gap_gives_nothing(self) -> None:
        self.assertIsNone(eac.trend_window(FLOWS[1:], MAR))
        self.assertIsNone(eac.trend_window((FLOWS[0], FLOWS[2]), MAR))
        self.assertIsNone(eac.trend_window(FLOWS, None))

    def test_only_the_last_three(self) -> None:
        older = MonthFlow(date(2025, 12, 1), D("999"), D("1"))
        self.assertEqual(eac.trend_window((older, *FLOWS), MAR), FLOWS)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_eac.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/closing/eac.py`:

```python
"""Estimado al terminar (EAC) por método (costos, pieza 7a, spec 2.2). Puro: sin BD.

Todos usan el AC **directo**, como el EAC de 6a (la administración se controla contra la línea
del AIU). Los cocientes van sin redondear y el resultado a centavos (⚑D12):

- por CPI: `AC + (BAC − EV) / CPI`, con `CPI = EV / AC`;
- por CPI × SPI: `AC + (BAC − EV) / (CPI × SPI)` = `AC + (BAC − EV) · AC · PV / EV²`;
- presupuesto restante: `AC + (BAC − EV)`;
- tendencia 3 meses: `AC + (BAC − EV) / CPI₃ₘ`, con `CPI₃ₘ = Σ EV del mes ÷ Σ AC del mes` de los
  tres últimos meses cerrados (un cociente de sumas, no un promedio de índices).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, localcontext

from suno.budgets.totals import WIDE_PRECISION, money
from suno.control.indices import ratio_of

from .months import add_months

ZERO = Decimal(0)
CPI = "cpi"
CPI_SPI = "cpi_spi"
REMAINING = "remaining"
TREND = "trend"
METHODS = (CPI, CPI_SPI, REMAINING, TREND)
METHOD_LABELS = {
    CPI: "Por CPI",
    CPI_SPI: "Por CPI × SPI",
    REMAINING: "Presupuesto restante",
    TREND: "Tendencia 3 meses",
}
#: Con menos avance (EV / BAC) el rango es "indicativo" (spec 2.2).
INDICATIVE_BELOW = Decimal("0.20")
TREND_MONTHS = 3


@dataclass(frozen=True)
class MonthFlow:
    """Lo del mes de una foto vigente: EV y AC directo del mes."""

    month: date
    ev: Decimal
    ac: Decimal


@dataclass(frozen=True)
class Estimate:
    method: str
    eac: Decimal | None
    vac: Decimal | None
    lowest: bool = False
    highest: bool = False
    over_budget: bool = False

    @property
    def label(self) -> str:
        return METHOD_LABELS[self.method]


@dataclass(frozen=True)
class EacRange:
    estimates: tuple[Estimate, ...]
    indicative: bool
    #: CPI de la tendencia (Σ EV ÷ Σ AC) a dos decimales; `None` sin tendencia.
    trend_cpi: Decimal | None = None

    def get(self, method: str) -> Estimate:
        return next(estimate for estimate in self.estimates if estimate.method == method)

    @property
    def low(self) -> Decimal | None:
        found = [e.eac for e in self.estimates if e.lowest]
        return found[0] if found else None

    @property
    def high(self) -> Decimal | None:
        found = [e.eac for e in self.estimates if e.highest]
        return found[0] if found else None


def eac_by_cpi(bac: Decimal, ev: Decimal, ac: Decimal) -> Decimal | None:
    """El EAC de 6a (`CostIndicators.eac`): vacío sin BAC, sin AC o sin EV."""
    if bac <= 0 or ac <= 0 or ev <= 0:
        return None
    with localcontext() as context:
        context.prec = WIDE_PRECISION
        return money(ac + (bac - ev) * ac / ev)


def trend_window(flows: Sequence[MonthFlow], last: date | None) -> tuple[MonthFlow, ...] | None:
    """Los tres meses consecutivos que terminan en `last`, todos con foto; si falta alguno,
    `None` (⚑D11)."""
    if last is None:
        return None
    by_month = {flow.month: flow for flow in flows}
    wanted = [add_months(last, -back) for back in reversed(range(TREND_MONTHS))]
    if any(month not in by_month for month in wanted):
        return None
    return tuple(by_month[month] for month in wanted)


def estimate_range(
    *,
    bac: Decimal,
    ev: Decimal,
    ac: Decimal,
    pv: Decimal,
    trend: Sequence[MonthFlow] | None,
) -> EacRange:
    raw: dict[str, Decimal | None] = {CPI: eac_by_cpi(bac, ev, ac)}
    trend_cpi: Decimal | None = None
    with localcontext() as context:
        context.prec = WIDE_PRECISION
        raw[CPI_SPI] = (
            money(ac + (bac - ev) * ac * pv / (ev * ev))
            if raw[CPI] is not None and pv > 0
            else None
        )
        raw[REMAINING] = money(ac + (bac - ev))
        raw[TREND] = None
        if trend:
            sum_ev = sum((flow.ev for flow in trend), ZERO)
            sum_ac = sum((flow.ac for flow in trend), ZERO)
            if sum_ac > 0 and sum_ev > 0:
                raw[TREND] = money(ac + (bac - ev) * sum_ac / sum_ev)
                trend_cpi = ratio_of(sum_ev, sum_ac)
    found = [value for value in raw.values() if value is not None]
    marked = len(set(found)) >= 2
    low = min(found) if marked else None
    high = max(found) if marked else None
    estimates = tuple(
        Estimate(
            method=method,
            eac=raw[method],
            vac=None if raw[method] is None else bac - raw[method],
            lowest=marked and raw[method] == low,
            highest=marked and raw[method] == high,
            over_budget=raw[method] is not None and raw[method] > bac,
        )
        for method in METHODS
    )
    indicative = bac <= 0 or ev / bac < INDICATIVE_BELOW
    return EacRange(estimates=estimates, indicative=indicative, trend_cpi=trend_cpi)
```

mypy: `raw[method]` dentro de la comprensión es `Decimal | None`; si se queja de `bac - raw[method]`, sacar `value = raw[method]` a una función auxiliar `_estimate(method, value, ...)`.

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_eac.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/eac.py server/suno/closing/tests/test_eac.py
git commit -m "feat(closing): EAC by CPI, CPI x SPI, remaining budget and 3-month trend

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Contenido y huella de la foto

**Files:**
- Create: `server/suno/closing/snapshot.py`
- Test: `server/suno/closing/tests/test_snapshot.py`

La foto se arma desde el `ControlResult` (con costos) que da `control.earned_value.compute` con corte en el último día del mes. Forma de `data` (decimales como texto, `null` si no hay valor; ⚑D10 para "del mes"):

```json
{
  "meta": {"month": "2026-03-01", "cut": "2026-03-31", "calc_version": "7a.1",
           "budget_versions": ["<uuid>", "..."]},
  "project": {"bac": "...", "pv": "...", "ev": "...", "ac_direct": "...", "ac_indirect": "...",
              "ac_total": "...", "pv_month": "...", "ev_month": "...", "ac_direct_month": "...",
              "ac_indirect_month": "...", "ac_total_month": "...", "cpi": "1.50", "spi": "...",
              "progress": "25.0", "tcpi": "...", "indicative": false, "trend_cpi": null,
              "eac": [{"method": "cpi", "eac": "...", "vac": "...", "lowest": true,
                       "highest": false, "over_budget": false}, "..."]},
  "chapters": [{"label": "2 Estructura", "bac": "...", "pv": "...", "ev": "...", "ac": "...",
                "pv_month": "...", "ev_month": "...", "ac_month": "...", "cpi": "...",
                "eac": "..."}],
  "items": [{"id": "<uuid>", "label": "2.1 Concreto zapatas", "group": "", "bac": "...", "...": "..."}]
}
```

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_snapshot.py`:

```python
"""Contenido de la foto (spec 2.1) con el cálculo real del control."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from typing import Any

from django.test import SimpleTestCase, TestCase

from suno.closing import snapshot
from suno.closing.eac import MonthFlow
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH
from suno.core.models import CostScope, CostStatus
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry

from .factories import APRIL, FEBRUARY, MARCH, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

D = Decimal


class CanonicalTests(SimpleTestCase):
    def test_the_fingerprint_ignores_key_order(self) -> None:
        self.assertEqual(
            snapshot.fingerprint({"b": "1", "a": ["x", {"d": None, "c": "2"}]}),
            snapshot.fingerprint({"a": ["x", {"c": "2", "d": None}], "b": "1"}),
        )
        self.assertEqual(len(snapshot.fingerprint({})), 64)

    def test_flow_of_reads_the_month_values(self) -> None:
        data = {"project": {"ev_month": "100.00", "ac_direct_month": "50.00"}}
        self.assertEqual(snapshot.flow_of(MARCH, data), MonthFlow(MARCH, D("100.00"), D("50.00")))
        self.assertEqual(snapshot.flow_of(MARCH, {}), MonthFlow(MARCH, D("0"), D("0")))


@skip_without_db
class SnapshotDataTests(TestCase):
    def setUp(self) -> None:
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        entry(self.cw.world, amount="100000.00", day=date(2026, 3, 20),
              status=CostStatus.APPROVED, scope=CostScope.INDIRECT)  # fmt: skip

    def data(self, month: date, previous: dict[str, Any] | None = None,
             flows: tuple[MonthFlow, ...] = ()) -> dict[str, Any]:  # fmt: skip
        cut = snapshot.month_end(month)
        result = compute(
            load_control_input(self.cw.ctx(), self.cw.project, cut=cut, kind=MONTH, costs=True)
        )
        return snapshot.snapshot_data(
            result, month=month, previous=previous, flows=flows, budget_versions=["v1"]
        )

    def test_project_values_indices_and_eac(self) -> None:
        data = self.data(MARCH)
        project = data["project"]
        self.assertEqual(
            {key: project[key] for key in ("bac", "ev", "ac_direct", "ac_indirect", "ac_total",
                                            "ev_month", "ac_direct_month", "cpi", "progress")},
            {"bac": "3600000.00", "ev": "900000.00", "ac_direct": "600000.00",
             "ac_indirect": "100000.00", "ac_total": "700000.00", "ev_month": "900000.00",
             "ac_direct_month": "600000.00", "cpi": "1.50", "progress": "25.0"},
        )  # fmt: skip
        by_method = {row["method"]: row for row in project["eac"]}
        self.assertEqual(by_method["cpi"]["eac"], "2400000.00")
        self.assertEqual(by_method["remaining"]["eac"], "3300000.00")
        self.assertIsNone(by_method["trend"]["eac"])  # menos de 3 meses cerrados
        self.assertFalse(project["indicative"])
        self.assertEqual(
            data["meta"],
            {"month": "2026-03-01", "cut": "2026-03-31", "calc_version": "7a.1",
             "budget_versions": ["v1"]},
        )  # fmt: skip

    def test_chapters_and_items(self) -> None:
        data = self.data(MARCH)
        chapter = next(row for row in data["chapters"] if row["label"] == "2 Estructura")
        self.assertEqual((chapter["ac"], chapter["ev"], chapter["cpi"], chapter["eac"]),
                         ("600000.00", "900000.00", "1.50", "2400000.00"))  # fmt: skip
        concrete = next(row for row in data["items"] if row["id"] == str(self.cw.concrete.pk))
        self.assertEqual((concrete["label"], concrete["ac"], concrete["group"], concrete["eac"]),
                         ("2.1 Concreto zapatas", "600000.00", "", "2400000.00"))  # fmt: skip

    def test_month_values_subtract_the_previous_current_snapshot(self) -> None:
        march = self.data(MARCH)
        self.cw.cost("300000.00", date(2026, 4, 5))
        april = self.data(APRIL, previous=march)
        self.assertEqual(
            (april["project"]["ac_direct"], april["project"]["ac_direct_month"],
             april["project"]["ev_month"]),
            ("900000.00", "300000.00", "0.00"),
        )  # fmt: skip
        chapter = next(row for row in april["chapters"] if row["label"] == "2 Estructura")
        self.assertEqual(chapter["ac_month"], "300000.00")

    def test_the_trend_uses_this_month_and_the_two_before(self) -> None:
        flows = (MonthFlow(date(2026, 1, 1), D("100"), D("50")),
                 MonthFlow(FEBRUARY, D("100"), D("200")))  # fmt: skip
        project = self.data(MARCH, flows=flows)["project"]
        trend = next(row for row in project["eac"] if row["method"] == "trend")
        # ΣEV = 100 + 100 + 900.000; ΣAC = 50 + 200 + 600.000 (marzo es el que se cierra).
        self.assertIsNotNone(trend["eac"])
        self.assertEqual(project["trend_cpi"], "1.50")

    def test_same_data_same_fingerprint(self) -> None:
        self.assertEqual(snapshot.fingerprint(self.data(MARCH)),
                         snapshot.fingerprint(self.data(MARCH)))  # fmt: skip
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_snapshot.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/closing/snapshot.py`:

```python
"""Contenido y huella de la foto del cierre (costos, pieza 7a, spec 2.1). Puro: sin BD.

`snapshot_data` toma el resultado del control con costos al último día del mes y guarda la obra,
cada capítulo y cada ítem: acumulados, "del mes" (lo de esta foto menos lo de la foto vigente
del mes anterior, ⚑D10), índices y EAC. La página la muestra tal como se guardó: no se recalcula.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from suno.control.earned_value import BreakdownRow, ControlResult

from .eac import MonthFlow, eac_by_cpi, estimate_range, trend_window
from .months import month_end

__all__ = ["CALC_VERSION", "canonical", "dec", "fingerprint", "flow_of", "month_end",
           "snapshot_data"]  # fmt: skip

CALC_VERSION = "7a.1"
ZERO = Decimal(0)
PROJECT_KEYS = ("pv", "ev", "ac_direct", "ac_indirect", "ac_total")
ROW_KEYS = ("pv", "ev", "ac")


def canonical(data: Mapping[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fingerprint(data: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(data).encode("utf-8")).hexdigest()


def dec(value: object) -> Decimal | None:
    """Un valor de la foto como `Decimal`; `None` si está vacío."""
    if value is None or value == "":
        return None
    return Decimal(str(value))


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def flow_of(month: date, data: Mapping[str, Any]) -> MonthFlow:
    project = data.get("project", {})
    return MonthFlow(
        month,
        dec(project.get("ev_month")) or ZERO,
        dec(project.get("ac_direct_month")) or ZERO,
    )


def _minus(now: Decimal, before: Mapping[str, Any], key: str) -> Decimal:
    return now - (dec(before.get(key)) or ZERO)


def _row(row: BreakdownRow, before: Mapping[str, Any]) -> dict[str, Any]:
    cost = row.cost
    ac = cost.ac if cost is not None else ZERO
    grouped = bool(cost is not None and cost.group)
    now = {"pv": row.measure.pv, "ev": row.measure.ev, "ac": ac}
    found: dict[str, Any] = {
        "label": row.label,
        "bac": _text(row.bac),
        **{key: _text(value) for key, value in now.items()},
        **{f"{key}_month": _text(_minus(now[key], before, key)) for key in ROW_KEYS},
        "cpi": _text(cost.cpi if cost is not None else None),
        # ⚑D13: un ítem de grupo comparte índice con el grupo; su EAC propio no tiene sentido.
        "eac": None if grouped else _text(eac_by_cpi(row.bac, row.measure.ev, ac)),
    }
    if row.item_id is not None:
        found["id"] = str(row.item_id)
        found["group"] = cost.group if cost is not None else ""
    return found


def snapshot_data(
    result: ControlResult,
    *,
    month: date,
    previous: Mapping[str, Any] | None,
    flows: Sequence[MonthFlow],
    budget_versions: Sequence[str],
) -> dict[str, Any]:
    """`flows`: lo del mes de las fotos vigentes de los meses anteriores (para la tendencia)."""
    cost = result.cost
    if cost is None:
        raise ValueError("La foto necesita el control con costos (costs=True).")
    before = previous or {}
    before_project = before.get("project", {})
    indicators, at_cut = result.indicators, result.indicators.at_cut
    now = {
        "pv": at_cut.pv,
        "ev": at_cut.ev,
        "ac_direct": cost.ac_direct,
        "ac_indirect": cost.ac_indirect,
        "ac_total": cost.ac_direct + cost.ac_indirect,
    }
    in_month = {key: _minus(now[key], before_project, key) for key in PROJECT_KEYS}
    this_month = MonthFlow(month, in_month["ev"], in_month["ac_direct"])
    estimates = estimate_range(
        bac=indicators.bac,
        ev=at_cut.ev,
        ac=cost.ac_direct,
        pv=at_cut.pv,
        trend=trend_window([*flows, this_month], month),
    )
    project = {
        "bac": _text(indicators.bac),
        **{key: _text(value) for key, value in now.items()},
        **{f"{key}_month": _text(value) for key, value in in_month.items()},
        "cpi": _text(cost.cpi),
        "spi": _text(at_cut.spi),
        "progress": _text(indicators.ev_share),
        "tcpi": _text(cost.tcpi),
        "indicative": estimates.indicative,
        "trend_cpi": _text(estimates.trend_cpi),
        "eac": [
            {
                "method": e.method,
                "eac": _text(e.eac),
                "vac": _text(e.vac),
                "lowest": e.lowest,
                "highest": e.highest,
                "over_budget": e.over_budget,
            }
            for e in estimates.estimates
        ],
    }
    before_chapters = {row["label"]: row for row in before.get("chapters", [])}
    before_items = {row["id"]: row for row in before.get("items", [])}
    return {
        "meta": {
            "month": month.isoformat(),
            "cut": month_end(month).isoformat(),
            "calc_version": CALC_VERSION,
            "budget_versions": sorted(budget_versions),
        },
        "project": project,
        "chapters": [
            _row(row, before_chapters.get(row.label, {}))
            for row in sorted(result.by_chapter, key=lambda r: r.label)
        ],
        "items": [
            _row(row, before_items.get(str(row.item_id), {}))
            for row in sorted(result.by_item, key=lambda r: r.label)
        ],
    }
```

(`month_end` se reexporta para que las pruebas y los servicios lo tomen de un solo lugar.)

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_snapshot.py`
Expected: PASS. Si `progress` sale con otra forma (p. ej. `"25"`), es la de `Indicators.ev_share` (`share_of`, un decimal): ajustar la prueba a esa forma, no el código.

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/snapshot.py server/suno/closing/tests/test_snapshot.py
git commit -m "feat(closing): snapshot content with month values, EAC range and fingerprint

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Validaciones antes de cerrar y primer mes de la obra

**Files:**
- Create: `server/suno/closing/checks.py`
- Test: `server/suno/closing/tests/test_checks.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_checks.py`:

```python
"""Validaciones antes de cerrar (spec 2.6) y el primer mes de la obra (⚑D9)."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.test import TestCase
from django.utils import timezone

from suno.closing import checks
from suno.closing.checks import BLOCK, WARN
from suno.contracts.tests.factories import make_certificate, make_contract
from suno.core.models import CertificateStatus, CostStatus, InventoryAdjustment
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry
from suno.labor.tests.factories import bare_timesheet, labor_world
from suno.materials.tests.factories import (
    MaterialWorld,
    bare_cut,
    draft_purchase,
    make_material,
    make_warehouse,
)

from .factories import APRIL, FEBRUARY, MARCH, TODAY, mark_closed

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CloseCheckTests(TestCase):
    """Un mundo con libro, contratos, materiales y tareo (`labor_world` envuelve
    `contract_world`; la bodega y los materiales se le agregan)."""

    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.lw = labor_world()
        self.world = self.lw.world
        self.project = self.lw.project
        self.mw = MaterialWorld(
            cw=self.lw.cw,
            warehouse=make_warehouse(self.world, "Almacén principal"),
            cement=make_material(self.world.org, "CEM-01", "Cemento gris 50 kg", "und"),
            sand=make_material(self.world.org, "ARE-01", "Arena de río", "m3"),
            steel=make_material(self.world.org, "ACE-12", "Varilla de 1/2 pulgada", "kg"),
        )
        entry(self.world, status=CostStatus.APPROVED, day=date(2026, 3, 2))  # primer mes: marzo

    def check(self, month: date = MARCH, user: Any = None) -> checks.CloseCheck:
        return checks.check_close(self.lw.ctx(user), self.project, month)

    def kinds(self, found: checks.CloseCheck, level: str) -> list[str]:
        return [p.kind for p in found.items if p.level == level]

    def test_a_clean_finished_month_can_close(self) -> None:
        found = self.check()
        self.assertTrue(found.can_close)
        self.assertEqual(found.items, ())

    def test_each_blocking_document(self) -> None:
        entry(self.world, day=date(2026, 3, 10), description="Arena sin factura")  # borrador
        entry(self.world, day=date(2026, 3, 11), status=CostStatus.REJECTED)  # decidido: no
        draft_purchase(self.mw, purchased_on=date(2026, 3, 5))
        bare_cut(self.mw)  # 1 al 31 de marzo, borrador
        InventoryAdjustment.objects.create(
            org=self.world.org, project=self.project, number=1, warehouse=self.mw.warehouse,
            counted_on=date(2026, 3, 31), scope="indirect",
            created_by=self.world.admin, updated_by=self.world.admin,
        )  # fmt: skip
        bare_timesheet(self.lw, start=date(2026, 2, 27), end=date(2026, 3, 5))  # toca marzo
        found = self.check()
        self.assertFalse(found.can_close)
        self.assertEqual(
            self.kinds(found, BLOCK), ["ledger", "purchase", "cut", "adjustment", "timesheet"]
        )
        ledger = found.items[0]
        self.assertEqual(ledger.label, "Borrador del libro: Arena sin factura (10/03/2026)")
        self.assertTrue(ledger.url.endswith("/"))

    def test_documents_of_another_month_do_not_count(self) -> None:
        entry(self.world, day=date(2026, 4, 2))
        draft_purchase(self.mw, purchased_on=date(2026, 4, 5))
        bare_timesheet(self.lw, start=date(2026, 4, 1), end=date(2026, 4, 7))
        self.assertTrue(self.check().can_close)

    def test_open_certificates_only_warn(self) -> None:
        contract = make_contract(self.lw.cw)
        make_certificate(self.lw.cw, contract, status=CertificateStatus.DRAFT)  # hasta 31/03
        found = self.check()
        self.assertTrue(found.can_close)
        self.assertEqual(self.kinds(found, WARN), ["certificate"])

    def test_the_current_month_and_a_closed_one_do_not_close(self) -> None:
        self.assertIn("not_over", self.kinds(self.check(date(2026, 5, 1)), BLOCK))
        mark_closed(self.world, MARCH)
        self.assertIn("closed", self.kinds(self.check(MARCH), BLOCK))

    def test_months_close_in_order_from_the_first_month_of_the_project(self) -> None:
        self.assertIn("previous_open", self.kinds(self.check(APRIL), BLOCK))
        self.assertNotIn("previous_open", self.kinds(self.check(MARCH), BLOCK))  # febrero: antes
        mark_closed(self.world, MARCH)
        self.assertNotIn("previous_open", self.kinds(self.check(APRIL), BLOCK))

    def test_first_activity_month(self) -> None:
        self.assertEqual(checks.first_activity_month(self.lw.ctx(), self.project), MARCH)
        entry(self.world, day=date(2026, 4, 1), document_date=date(2026, 2, 10),
              status=CostStatus.APPROVED)  # fmt: skip
        self.assertEqual(checks.first_activity_month(self.lw.ctx(), self.project), FEBRUARY)

    def test_the_timesheet_has_no_link_without_labor(self) -> None:
        bare_timesheet(self.lw, start=date(2026, 3, 2), end=date(2026, 3, 8))
        with_labor = self.check().blocking[0]
        without = self.check(user=self.lw.accountant).blocking[0]
        self.assertEqual((with_labor.label, without.label), ("Tareo TA-001", "Tareo TA-001"))
        self.assertTrue(with_labor.url)
        self.assertEqual(without.url, "")

    def test_long_lists_are_cut(self) -> None:
        for day in range(1, 29):
            for _ in range(2):
                entry(self.world, day=date(2026, 3, day))
        ledger = [p for p in self.check().blocking if p.kind == "ledger"]
        self.assertEqual(len(ledger), checks.MAX_LISTED + 1)
        self.assertEqual(ledger[-1].label, "y 6 más")
```

(`make_certificate` con `status=DRAFT` deja el acta en curso; si su `CHECK` pide algo más para un borrador, usar `CertificateStatus.REJECTED`, que también es "en curso". Si `InventoryAdjustment` pide más campos obligatorios, tomarlos de `materials.adjustments.create_adjustment`.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_checks.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/closing/checks.py`:

```python
"""Validaciones antes de cerrar un mes (costos, pieza 7a, spec 2.6).

Bloquean: el mes ya cerrado, el mes que no ha terminado, el mes anterior abierto (si no es
anterior al primer mes de la obra, ⚑D9) y los borradores con fecha del mes: del libro, compras,
cortes, ajustes (⚑D7) y planillas de tareo que lo tocan. Avisan: las actas en curso. "Sin aprobar"
es `draft` (⚑D8). La planilla se muestra como "Tareo TA-00x" y solo lleva enlace para quien lee
Mano de obra (ADR-0040).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from django.db.models import Min, QuerySet
from django.urls import reverse
from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import (
    ConsumptionCut,
    ContractCertificate,
    CostEntry,
    CostStatus,
    EquipmentOwnership,
    EquipmentUsage,
    EquipmentUsageStatus,
    InventoryAdjustment,
    MaterialPurchase,
    PeriodClose,
    PeriodStatus,
    Project,
    Record,
    Timesheet,
    Trip,
)
from suno.core.models.contract import OPEN_STATES
from suno.core.policies import can_read_labor
from suno.core.scoping import scoped_qs
from suno.projects.field_progress import approved

from .months import add_months, label, month_end, month_start

BLOCK = "block"
WARN = "warn"
#: Pendientes listados por tipo (⚑D19); el resto, en una línea "y N más".
MAX_LISTED = 50
COUNTED_USAGE = (EquipmentUsageStatus.COMPLETED, EquipmentUsageStatus.IN_PROGRESS)


@dataclass(frozen=True)
class Pending:
    level: str
    kind: str
    label: str
    url: str = ""


@dataclass(frozen=True)
class CloseCheck:
    month: date
    items: tuple[Pending, ...]

    @property
    def blocking(self) -> tuple[Pending, ...]:
        return tuple(p for p in self.items if p.level == BLOCK)

    @property
    def warnings(self) -> tuple[Pending, ...]:
        return tuple(p for p in self.items if p.level == WARN)

    @property
    def can_close(self) -> bool:
        return not self.blocking


def _local_day(value: Any) -> date | None:
    return None if value is None else timezone.localtime(value).date()


def first_activity_month(ctx: RequestContext, project: Project) -> date | None:
    """El mes más antiguo con movimientos del libro (cualquier estado, también por su fecha de
    documento), costos automáticos o cantidades validadas (⚑D9); `None` sin actividad."""
    ledger = scoped_qs(ctx, CostEntry).filter(project=project).aggregate(
        first=Min("incurred_on"), late=Min("document_date")
    )
    days = [
        ledger["first"],
        ledger["late"],
        scoped_qs(ctx, EquipmentUsage)
        .filter(project=project, status__in=COUNTED_USAGE, equipment__ownership=EquipmentOwnership.OWN)
        .aggregate(first=Min("usage_date"))["first"],
        _local_day(
            scoped_qs(ctx, Trip)
            .filter(project=project, vehicle__isnull=False)
            .aggregate(first=Min("recorded_at"))["first"]
        ),
        _local_day(
            approved(
                scoped_qs(ctx, Record).filter(task__project=project, deleted_at__isnull=True)
            )
            .exclude(quantities=[])
            .aggregate(first=Min("captured_at"))["first"]
        ),
    ]
    found = [day for day in days if day is not None]
    return month_start(min(found)) if found else None


def _listed[M](
    items: list[Pending],
    rows: QuerySet[M],
    level: str,
    kind: str,
    text: Callable[[M], str],
    url: Callable[[M], str],
) -> None:
    found = list(rows[: MAX_LISTED + 1])
    for row in found[:MAX_LISTED]:
        items.append(Pending(level, kind, text(row), url(row)))
    if len(found) > MAX_LISTED:
        items.append(Pending(level, kind, f"y {rows.count() - MAX_LISTED} más"))


def check_close(
    ctx: RequestContext, project: Project, month: date, *, today: date | None = None
) -> CloseCheck:
    today = today or timezone.localdate()
    end = month_end(month)
    previous = add_months(month, -1)
    items: list[Pending] = []
    statuses = dict(
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, month__in=[month, previous])
        .values_list("month", "status")
    )
    if statuses.get(month) == PeriodStatus.CLOSED:
        items.append(Pending(BLOCK, "closed", f"{label(month)} ya está cerrado."))
    if end >= today:
        items.append(
            Pending(
                BLOCK,
                "not_over",
                f"{label(month)} no ha terminado: se puede cerrar desde el "
                f"{end + timedelta(days=1):%d/%m/%Y}.",
            )
        )
    if statuses.get(previous) != PeriodStatus.CLOSED:
        first = first_activity_month(ctx, project)
        if first is not None and previous >= first:
            items.append(
                Pending(
                    BLOCK,
                    "previous_open",
                    f"Cierra primero {label(previous)}: los meses se cierran en orden.",
                )
            )
    pk = project.pk
    _listed(
        items,
        scoped_qs(ctx, CostEntry)
        .filter(project=project, status=CostStatus.DRAFT, incurred_on__range=(month, end))
        .order_by("incurred_on", "created_at"),
        BLOCK, "ledger",
        lambda e: f"Borrador del libro: {e.description} ({e.incurred_on:%d/%m/%Y})",
        lambda e: reverse("costs:detail", args=[pk, e.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, MaterialPurchase)
        .filter(project=project, status="draft", purchased_on__range=(month, end))
        .order_by("number"),
        BLOCK, "purchase",
        lambda p: f"Compra {p.code} sin aprobar ({p.purchased_on:%d/%m/%Y})",
        lambda p: reverse("materials:purchase", args=[pk, p.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, ConsumptionCut)
        .filter(project=project, status="draft", period_end__range=(month, end))
        .order_by("number"),
        BLOCK, "cut",
        lambda c: f"{c.code} de consumos sin aprobar (hasta {c.period_end:%d/%m/%Y})",
        lambda c: reverse("materials:cut", args=[pk, c.pk]),
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, InventoryAdjustment)
        .filter(project=project, status="draft", counted_on__range=(month, end))
        .order_by("number"),
        BLOCK, "adjustment",
        lambda a: f"Ajuste {a.code} sin aprobar ({a.counted_on:%d/%m/%Y})",
        lambda a: reverse("materials:adjustment", args=[pk, a.pk]),
    )  # fmt: skip
    labor = can_read_labor(ctx, project)
    _listed(
        items,
        scoped_qs(ctx, Timesheet)
        .filter(project=project, status="draft", starts_on__lte=end, ends_on__gte=month)
        .order_by("number"),
        BLOCK, "timesheet",
        lambda t: f"Tareo {t.code}",
        lambda t: reverse("labor:timesheet", args=[pk, t.pk]) if labor else "",
    )  # fmt: skip
    _listed(
        items,
        scoped_qs(ctx, ContractCertificate)
        .filter(project=project, status__in=OPEN_STATES, period_end__range=(month, end))
        .select_related("contract")
        .order_by("contract__number", "number"),
        WARN, "certificate",
        lambda c: f"Acta {c.number} del contrato {c.contract.number} en curso "
        f"(hasta {c.period_end:%d/%m/%Y})",
        lambda c: reverse("contracts:certificate", args=[pk, c.contract_id, c.pk]),
    )  # fmt: skip
    return CloseCheck(month=month, items=tuple(items))
```

Notas: la sintaxis de genéricos `def _listed[M](...)` es la que ya usa `materials.common.locked`. Si `ContractCertificate` no tiene `project` (tiene: "El del contrato, repetido"), filtrar por `contract__project`.

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_checks.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/checks.py server/suno/closing/tests/test_checks.py
git commit -m "feat(closing): pre-close checks and the first month of a project

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 10: Servicios: cerrar, reabrir y cerrar varias

**Files:**
- Create: `server/suno/closing/services.py`, `server/suno/closing/queries.py` (las dos lecturas de fotos que usa el cierre; la Task 12 la completa)
- Test: `server/suno/closing/tests/test_services.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_services.py`:

```python
"""Cerrar y reabrir (spec 2.4, 2.5 y 4 "Versiones" y "Permisos")."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any
from unittest import mock

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.closing import services, snapshot
from suno.closing.services import ClosingRejected
from suno.core.access import AccessScope, SectionRole
from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    CostEntry,
    CostStatus,
    PeriodClose,
    PeriodSnapshot,
    PeriodStatus,
    Project,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs import services as cost_services
from suno.costs.tests.factories import entry, grant_costs, support_blob
from suno.matrix.importer import current_versions

from .factories import APRIL, MARCH, TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CloseTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.reviewer = self.cw.ctx(self.cw.world.supervisor)
        self.manager = self.cw.ctx()

    def close(self, month: date = MARCH, ctx: Any = None) -> PeriodSnapshot:
        return services.close_period(ctx or self.reviewer, self.project, month)

    def test_closing_takes_version_one_and_records_it(self) -> None:
        taken = self.close()
        period = PeriodClose.objects.get(project=self.project, month=MARCH)
        self.assertEqual((period.status, period.version, period.closed_by),
                         (PeriodStatus.CLOSED, 1, self.cw.world.supervisor))  # fmt: skip
        self.assertEqual((taken.version, taken.calc_version), (1, "7a.1"))
        self.assertEqual(taken.fingerprint, snapshot.fingerprint(taken.data))
        self.assertEqual(taken.data["project"]["ac_direct"], "600000.00")
        self.assertEqual(
            set(taken.budget_versions.all()),
            set(current_versions(self.cw.ctx(), self.project)),
        )
        event = AuditEvent.objects.get(action=AuditAction.PERIOD_CLOSED)
        self.assertEqual(
            (event.target, event.metadata["month"], event.metadata["version"],
             event.metadata["fingerprint"]),
            (f"period:{period.pk}", "2026-03-01", 1, taken.fingerprint),
        )  # fmt: skip

    def test_the_month_values_follow_the_previous_snapshot(self) -> None:
        self.close()
        self.cw.cost("300000.00", date(2026, 4, 5))
        april = self.close(APRIL)
        self.assertEqual(
            (april.data["project"]["ac_direct"], april.data["project"]["ac_direct_month"]),
            ("900000.00", "300000.00"),
        )

    def test_blockers_refuse_to_close(self) -> None:
        entry(self.cw.world, day=date(2026, 3, 20), description="Arena sin factura")
        with self.assertRaises(ClosingRejected) as raised:
            self.close()
        self.assertIn("Borrador del libro: Arena sin factura (20/03/2026)", raised.exception.errors)
        self.assertFalse(PeriodSnapshot.objects.exists())

    def test_order_current_month_and_already_closed(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.close(APRIL)  # marzo abierto
        with self.assertRaises(ClosingRejected):
            self.close(date(2026, 5, 1))  # mes en curso
        self.close()
        with self.assertRaises(ClosingRejected):
            self.close()

    def test_a_day_that_is_not_the_first_is_refused(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.close(date(2026, 3, 2))

    def test_who_closes(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.close(ctx=self.cw.ctx(self.cw.contributor))
        with self.assertRaises(PermissionDenied):
            self.close(ctx=self.cw.ctx(self.cw.viewer))
        self.assertEqual(self.close(ctx=self.manager).version, 1)


@skip_without_db
class ReopenTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.reviewer = self.cw.ctx(self.cw.world.supervisor)
        self.manager = self.cw.ctx()
        self.first = services.close_period(self.reviewer, self.project, MARCH)

    def reopen(self, month: date = MARCH, reason: str = "Faltaba una factura",
               ctx: Any = None) -> PeriodClose:  # fmt: skip
        return services.reopen_period(ctx or self.manager, self.project, month, reason)

    def test_reopen_and_close_again_makes_version_two_and_keeps_one(self) -> None:
        data, fingerprint = self.first.data, self.first.fingerprint
        period = self.reopen()
        self.assertEqual((period.status, period.reopen_reason),
                         (PeriodStatus.OPEN, "Faltaba una factura"))  # fmt: skip
        self.cw.cost("50000.00", date(2026, 3, 25))  # entra con su fecha: marzo está abierto
        second = services.close_period(self.reviewer, self.project, MARCH)
        first = PeriodSnapshot.objects.get(pk=self.first.pk)
        self.assertEqual((first.data, first.fingerprint), (data, fingerprint))
        self.assertEqual(first.reopen_reason, "Faltaba una factura")
        self.assertIsNotNone(first.superseded_at)
        self.assertEqual((second.version, second.data["project"]["ac_direct"]),
                         (2, "650000.00"))  # fmt: skip
        self.assertEqual(PeriodClose.objects.get(month=MARCH).version, 2)
        event = AuditEvent.objects.get(action=AuditAction.PERIOD_REOPENED)
        self.assertEqual((event.metadata["version"], event.metadata["reason"]),
                         (1, "Faltaba una factura"))  # fmt: skip

    def test_while_reopened_an_approval_keeps_its_date(self) -> None:
        self.reopen()
        draft = entry(self.cw.world, day=date(2026, 3, 20), attachment=support_blob(),
                      created_by=self.cw.contributor)  # fmt: skip
        cost_services.approve(self.reviewer, self.project, draft.pk)
        draft.refresh_from_db()
        self.assertEqual((draft.incurred_on, draft.document_date), (date(2026, 3, 20), None))

    def test_only_the_last_closed_month_reopens(self) -> None:
        services.close_period(self.reviewer, self.project, APRIL)
        with self.assertRaises(ClosingRejected) as raised:
            self.reopen(MARCH)
        self.assertIn("Abr-2026", raised.exception.errors[0])
        self.assertEqual(self.reopen(APRIL).status, PeriodStatus.OPEN)

    def test_an_open_month_does_not_reopen(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.reopen(APRIL)

    def test_reason_is_required_and_short(self) -> None:
        with self.assertRaises(ClosingRejected):
            self.reopen(reason="   ")
        with self.assertRaises(ClosingRejected):
            self.reopen(reason="x" * 501)

    def test_who_reopens(self) -> None:
        with self.assertRaises(PermissionDenied):
            self.reopen(ctx=self.reviewer)  # Revisora: approve sin reverse
        limited = self.cw.contributor
        grant_costs(self.cw.world, limited, SectionRole.MANAGER, scope=AccessScope.PROJECTS,
                    projects=[self.project])  # fmt: skip
        with self.assertRaises(PermissionDenied):
            self.reopen(ctx=self.cw.ctx(limited))  # Gestor de algunos proyectos
        self.assertEqual(self.reopen().status, PeriodStatus.OPEN)  # administración


@skip_without_db
class CloseManyTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.second = Project.objects.create(
            org=self.cw.world.org, name="Obra 2", created_by=self.cw.world.admin
        )

    def test_each_project_closes_on_its_own(self) -> None:
        CostEntry.objects.create(
            org=self.cw.world.org, project=self.second, incurred_on=date(2026, 3, 3),
            kind="other", description="Borrador", amount="10.00", document_type="other",
            scope="indirect", status=CostStatus.DRAFT,
            created_by=self.cw.world.admin, updated_by=self.cw.world.admin,
        )  # fmt: skip
        outcomes = services.close_many(self.cw.ctx(), [self.cw.project, self.second], MARCH)
        self.assertEqual([o.closed for o in outcomes], [True, False])
        self.assertIn("Borrador del libro", outcomes[1].errors[0])
        self.assertTrue(
            PeriodClose.objects.filter(project=self.cw.project, status="closed").exists()
        )
        self.assertFalse(PeriodClose.objects.filter(project=self.second).exists())
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_services.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Lecturas de fotos (`queries.py`, primera parte)**

`server/suno/closing/queries.py`:

```python
"""Lecturas del cierre (costos, pieza 7a): fotos vigentes, meses de la obra, matriz de la
organización, rango vivo del control y enlace a la foto oficial."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from suno.core.context import RequestContext
from suno.core.models import PeriodSnapshot, Project
from suno.core.scoping import scoped_qs

from .eac import MonthFlow
from .snapshot import dec


def _current(ctx: RequestContext, project: Project) -> Any:
    return scoped_qs(ctx, PeriodSnapshot).filter(
        period__project=project, superseded_at__isnull=True
    )


def current_data(ctx: RequestContext, project: Project, month: date) -> dict[str, Any] | None:
    """`data` de la foto vigente del mes, o `None` si el mes no está cerrado."""
    return _current(ctx, project).filter(period__month=month).values_list("data", flat=True).first()


def current_flows(
    ctx: RequestContext, project: Project, months: Sequence[date]
) -> list[MonthFlow]:
    """Lo del mes (EV y AC directo) de las fotos vigentes de `months`, sin traer capítulos ni
    ítems (⚑D22)."""
    zero = Decimal(0)
    return [
        MonthFlow(month, dec(ev) or zero, dec(ac) or zero)
        for month, ev, ac in _current(ctx, project)
        .filter(period__month__in=list(months))
        .values_list("period__month", "data__project__ev_month", "data__project__ac_direct_month")
    ]
```

- [ ] **Step 4: Servicios**

`server/suno/closing/services.py`:

```python
"""Cerrar y reabrir un mes de costos de la obra (costos, pieza 7a, spec 2.4 y 2.5).

Todo dentro de `transaction.atomic` con la fila del proyecto bloqueada (`lock_project`, el mismo
bloqueo que toman las aprobaciones al pasar por la guardia de fechas): un cierre y una
aprobación se serializan. Después del proyecto se bloquea la fila del mes. El permiso se mira
antes del bloqueo (para no bloquear filas a quien no puede) y otra vez con él.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH, PeriodRangeError, range_message
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import PeriodClose, PeriodSnapshot, PeriodStatus, Project
from suno.core.policies import can_close_period, can_reopen_period
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project
from suno.matrix.importer import current_versions

from .checks import check_close
from .months import add_months, label, month_end, month_start
from .queries import current_data, current_flows
from .snapshot import CALC_VERSION, fingerprint, snapshot_data

MAX_REASON = 500


class ClosingRejected(Exception):
    """No se puede cerrar o reabrir; `errors` son mensajes para el usuario."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__(self.errors[0] if self.errors else "Rechazado")


def _require(allowed: bool) -> None:
    if not allowed:
        raise PermissionDenied


def close_period(
    ctx: RequestContext, project: Project, month: date, *, today: date | None = None
) -> PeriodSnapshot:
    """Valida, toma la foto con la versión siguiente y deja el mes cerrado (spec 2.4)."""
    if month != month_start(month):
        raise ClosingRejected(["El mes no es válido."])
    _require(can_close_period(ctx, project))
    with transaction.atomic():
        lock_project(ctx, project)
        _require(can_close_period(ctx, project))
        check = check_close(ctx, project, month, today=today)
        if check.blocking:
            raise ClosingRejected([pending.label for pending in check.blocking])
        period, _ = (
            scoped_qs(ctx, PeriodClose)
            .select_for_update()
            .get_or_create(project=project, month=month, defaults={"org_id": ctx.org_id})
        )
        try:
            result = compute(
                load_control_input(ctx, project, cut=month_end(month), kind=MONTH, costs=True)
            )
        except PeriodRangeError as exc:
            raise ClosingRejected([range_message(exc)]) from exc
        versions = list(current_versions(ctx, project))
        data = snapshot_data(
            result,
            month=month,
            previous=current_data(ctx, project, add_months(month, -1)),
            flows=current_flows(ctx, project, [add_months(month, -2), add_months(month, -1)]),
            budget_versions=[str(version.pk) for version in versions],
        )
        number = (
            scoped_qs(ctx, PeriodSnapshot).filter(period=period).aggregate(n=Max("version"))["n"]
            or 0
        ) + 1
        now = timezone.now()
        taken = scoped_qs(ctx, PeriodSnapshot).create(
            org_id=ctx.org_id,
            period=period,
            version=number,
            taken_at=now,
            taken_by_id=ctx.user_id,
            calc_version=CALC_VERSION,
            data=data,
            fingerprint=fingerprint(data),
        )
        taken.budget_versions.set(versions)
        period.status = PeriodStatus.CLOSED
        period.closed_at = now
        period.closed_by_id = ctx.user_id
        period.version = number
        period.save(update_fields=["status", "closed_at", "closed_by", "version"])
        audit.record(
            ctx,
            action=AuditAction.PERIOD_CLOSED,
            target=f"period:{period.pk}",
            metadata={
                "project": str(project.pk),
                "month": month.isoformat(),
                "version": number,
                "fingerprint": taken.fingerprint,
            },
        )
    return taken


def reopen_period(
    ctx: RequestContext, project: Project, month: date, reason: str
) -> PeriodClose:
    """Solo el último mes cerrado, con motivo (spec 2.5): la foto vigente queda como historial."""
    text = reason.strip()
    if not text:
        raise ClosingRejected(["Escribe el motivo de la reapertura."])
    if len(text) > MAX_REASON:
        raise ClosingRejected([f"El motivo pasa de {MAX_REASON} caracteres."])
    _require(can_reopen_period(ctx, project))
    with transaction.atomic():
        lock_project(ctx, project)
        _require(can_reopen_period(ctx, project))
        period = (
            scoped_qs(ctx, PeriodClose)
            .select_for_update()
            .filter(project=project, month=month, status=PeriodStatus.CLOSED)
            .first()
        )
        if period is None:
            raise ClosingRejected([f"{label(month)} no está cerrado."])
        last = (
            scoped_qs(ctx, PeriodClose)
            .filter(project=project, status=PeriodStatus.CLOSED)
            .order_by("-month")
            .values_list("month", flat=True)
            .first()
        )
        if last != month:
            raise ClosingRejected(
                [f"Solo se reabre el último mes cerrado ({label(last) if last else '—'})."]
            )
        now = timezone.now()
        current = (
            scoped_qs(ctx, PeriodSnapshot)
            .select_for_update()
            .get(period=period, superseded_at__isnull=True)
        )
        current.superseded_at = now
        current.reopen_reason = text
        current.save(update_fields=["superseded_at", "reopen_reason"])
        period.status = PeriodStatus.OPEN
        period.reopened_at = now
        period.reopened_by_id = ctx.user_id
        period.reopen_reason = text
        period.save(update_fields=["status", "reopened_at", "reopened_by", "reopen_reason"])
        audit.record(
            ctx,
            action=AuditAction.PERIOD_REOPENED,
            target=f"period:{period.pk}",
            metadata={
                "project": str(project.pk),
                "month": month.isoformat(),
                "version": current.version,
                "reason": text,
            },
        )
    return period


@dataclass(frozen=True)
class CloseOutcome:
    project: Project
    snapshot: PeriodSnapshot | None = None
    errors: tuple[str, ...] = field(default_factory=tuple)

    @property
    def closed(self) -> bool:
        return self.snapshot is not None


def close_many(
    ctx: RequestContext, projects: Sequence[Project], month: date
) -> list[CloseOutcome]:
    """"Cerrar seleccionadas" (spec 3.2): cada obra en su propia transacción; las que no pasan
    quedan con su motivo (⚑D31). No se llama dentro de otra transacción."""
    outcomes: list[CloseOutcome] = []
    for project in projects:
        if not can_close_period(ctx, project):
            outcomes.append(CloseOutcome(project, errors=("No puedes cerrar esta obra.",)))
            continue
        try:
            outcomes.append(CloseOutcome(project, close_period(ctx, project, month)))
        except ClosingRejected as exc:
            outcomes.append(CloseOutcome(project, errors=tuple(exc.errors)))
    return outcomes
```

La fila del mes se bloquea con `select_for_update().get_or_create(...)`: bajo el bloqueo del proyecto no hay carrera en el `INSERT`.

- [ ] **Step 5: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add server/suno/closing/services.py server/suno/closing/queries.py server/suno/closing/tests/test_services.py
git commit -m "feat(closing): close, reopen and close-many services with versioned snapshots

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 11: Concurrencia con hilos

**Files:**
- Test: `server/suno/closing/tests/test_concurrency.py`

Requiere `TransactionTestCase` (como `labor/tests/test_concurrency.py`). Dos carreras de la spec 4: un cierre contra una aprobación (la aprobación queda antes del cierre, y entonces está en la foto, o después, y entonces se corre) y dos cierres del mismo mes. La aprobación que se usa es la de un **acta**: los borradores del libro bloquean el cierre, pero un acta en curso solo avisa, así que es la carrera real.

- [ ] **Step 1: Escribir la prueba**

`server/suno/closing/tests/test_concurrency.py`:

```python
"""Cierre contra aprobación y dos cierres a la vez (spec 4 "Concurrencia")."""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from unittest import mock, skipUnless

from django.db import connections
from django.test import TransactionTestCase, override_settings

from suno.closing import services
from suno.closing.services import ClosingRejected
from suno.contracts import certificates
from suno.contracts.certificates import CertificateData
from suno.contracts.services import ContractRejected
from suno.contracts.tests.factories import contract_world, field_quantity, make_contract
from suno.core.models import CostEntry, PeriodSnapshot
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import pdf_upload

from .factories import MARCH, TODAY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH_END = date(2026, 3, 31)


@skip_without_db
class CloseRaceTests(TransactionTestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.cw = contract_world()
        self.world = self.cw.world
        self.project = self.world.project
        self.contract = make_contract(self.cw)
        field_quantity(self.cw, 5, "2.1", "4", date(2026, 3, 10))
        ctx = self.world.ctx(self.cw.contributor)
        draft = certificates.create_certificate(
            ctx, self.project, self.contract.pk, CertificateData(MARCH, MARCH_END, ())
        )
        self.certificate = certificates.attach_signed(
            ctx, self.project, self.contract.pk, draft.pk, pdf_upload("acta.pdf"), "acta.pdf"
        )

    def race(self, *actions: Callable[[], object]) -> list[str]:
        barrier = threading.Barrier(len(actions))

        def run(action: Callable[[], object]) -> str:
            try:
                barrier.wait(timeout=10)
                action()
                return "ok"
            except (ClosingRejected, ContractRejected) as exc:
                return exc.errors[0]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            return [f.result() for f in [pool.submit(run, a) for a in actions]]

    def close(self) -> object:
        return services.close_period(self.world.ctx(self.world.supervisor), self.project, MARCH)

    def approve(self) -> object:
        return certificates.approve_certificate(
            self.world.ctx(self.world.supervisor), self.project, self.contract.pk,
            self.certificate.pk,
        )  # fmt: skip

    def test_an_approval_lands_before_the_close_or_moves_after_it(self) -> None:
        self.assertEqual(self.race(self.close, self.approve), ["ok", "ok"])
        entries = CostEntry.objects.filter(certificate=self.certificate)
        total = sum((e.amount for e in entries), Decimal(0))
        taken = PeriodSnapshot.objects.get()
        in_snapshot = Decimal(taken.data["project"]["ac_direct"])
        days = set(entries.values_list("incurred_on", "document_date"))
        if days == {(MARCH_END, None)}:  # la aprobación entró primero: está en la foto
            self.assertEqual(in_snapshot, total)
        else:  # el cierre entró primero: la aprobación se corrió a abril
            self.assertEqual(days, {(date(2026, 4, 1), MARCH_END)})
            self.assertEqual(in_snapshot, Decimal(0))

    def test_two_closes_of_the_same_month_end_with_one_snapshot(self) -> None:
        results = sorted(self.race(self.close, self.close))
        self.assertEqual(results[1], "ok")
        self.assertEqual(results[0], "Mar-2026 ya está cerrado.")
        self.assertEqual(PeriodSnapshot.objects.count(), 1)
```

- [ ] **Step 2: Correr**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_concurrency.py`
Expected: PASS. Para comprobar que la prueba sirve, quitar temporalmente `lock_project(ctx, project)` de `approve_certificate` y correrla varias veces: en algún intento la foto no debe cuadrar con lo aprobado (o fallar por la foto doble); volver a ponerlo. No dejar ese cambio.

- [ ] **Step 3: Commit**

```bash
git add server/suno/closing/tests/test_concurrency.py
git commit -m "test(closing): close against approval and two closes at once, with threads

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 12: Consultas: meses de la obra, matriz de la organización, rango vivo y foto oficial

**Files:**
- Modify: `server/suno/closing/queries.py`
- Test: `server/suno/closing/tests/test_queries.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_queries.py`:

```python
"""Lecturas del cierre (spec 3.1, 3.2 y 3.3 "Control")."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from suno.closing import queries
from suno.closing.eac import TREND
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH
from suno.core.access import AccessScope, SectionRole
from suno.core.models import Project
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry, grant_costs

from .factories import APRIL, FEBRUARY, MARCH, TODAY, closing_world, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

D = Decimal
JANUARY = date(2026, 1, 1)


@skip_without_db
class ProjectMonthTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.ctx = self.cw.ctx()

    def test_months_from_the_first_one_to_the_last_finished_newest_first(self) -> None:
        stored_snapshot(self.cw, MARCH, project_flow("900000.00", "600000.00", cpi="1.50",
                        eac=[{"method": "cpi", "eac": "2400000.00", "lowest": True},
                             {"method": "remaining", "eac": "3300000.00", "highest": True}]))  # fmt: skip
        rows = queries.project_months(self.ctx, self.cw.project)
        self.assertEqual([row.month for row in rows], [APRIL, MARCH])  # mayo es el mes en curso
        march = rows[1]
        self.assertEqual((march.closed, march.version, march.cpi, march.eac_cpi, march.low,
                          march.high), (True, 1, D("1.50"), D("2400000.00"), D("2400000.00"),
                                        D("3300000.00")))  # fmt: skip
        self.assertFalse(rows[0].closed)

    def test_no_activity_no_months(self) -> None:
        other = Project.objects.create(org=self.cw.world.org, name="Vacía",
                                       created_by=self.cw.world.admin)  # fmt: skip
        self.assertEqual(queries.project_months(self.ctx, other), [])


@skip_without_db
class LiveRangeTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.ctx = self.cw.ctx()
        self.cw.cost("600000.00", date(2026, 3, 12))
        for month, ev, ac in ((JANUARY, "100", "50"), (FEBRUARY, "100", "200"),
                              (MARCH, "100", "100")):  # fmt: skip
            stored_snapshot(self.cw, month, project_flow(ev, ac))

    def live(self, cut: date) -> object:
        result = compute(load_control_input(self.ctx, self.cw.project, cut=cut, kind=MONTH,
                                            costs=True))  # fmt: skip
        return queries.live_range(self.ctx, self.cw.project, result)

    def test_the_trend_uses_the_three_closed_months_before_the_cut(self) -> None:
        found = self.live(date(2026, 4, 20))
        self.assertIsNotNone(found.get(TREND).eac)  # type: ignore[attr-defined]
        self.assertEqual(found.trend_cpi, D("0.86"))  # type: ignore[attr-defined]

    def test_a_cut_inside_march_only_sees_up_to_february(self) -> None:
        self.assertIsNone(self.live(date(2026, 3, 20)).get(TREND).eac)  # type: ignore[attr-defined]

    def test_the_official_snapshot_link(self) -> None:
        self.assertEqual(
            queries.official_link(self.ctx, self.cw.project, date(2026, 3, 20)),
            ("Mar-2026", f"/plataforma/proyectos/{self.cw.project.pk}/cierres/2026-03/"),
        )
        self.assertIsNone(queries.official_link(self.ctx, self.cw.project, date(2026, 4, 20)))


@skip_without_db
class OrgMatrixTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.second = Project.objects.create(org=self.cw.world.org, name="Obra 2",
                                             created_by=self.cw.world.admin)  # fmt: skip
        entry(self.cw.world, day=date(2026, 4, 3), description="Pendiente")  # borrador en abril
        stored_snapshot(self.cw, MARCH, project_flow("1", "1"))
        self.foreign = closing_world("Otra")

    def test_cells_blockers_and_what_each_user_can_do(self) -> None:
        matrix = queries.org_matrix(self.cw.ctx(), until=APRIL, month=APRIL)
        self.assertNotIn(self.foreign.project, [row.project for row in matrix.rows])
        self.assertEqual(len(matrix.months), 12)
        first = next(row for row in matrix.rows if row.project == self.cw.project)
        self.assertEqual(dict(first.cells)[MARCH], "closed")
        self.assertEqual(dict(first.cells)[APRIL], "open")
        self.assertTrue(first.blocked)
        self.assertTrue(first.can_close)
        second = next(row for row in matrix.rows if row.project == self.second)
        self.assertFalse(second.blocked)

    def test_a_user_limited_to_one_project_sees_only_that_one(self) -> None:
        grant_costs(self.cw.world, self.cw.viewer, SectionRole.VIEWER,
                    scope=AccessScope.PROJECTS, projects=[self.second])  # fmt: skip
        matrix = queries.org_matrix(self.cw.ctx(self.cw.viewer), until=APRIL, month=APRIL)
        self.assertEqual([row.project for row in matrix.rows], [self.second])
        self.assertFalse(matrix.rows[0].can_close)
```

(`closing_world("Otra")` crea otra organización: `org_matrix` nunca debe verla.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_queries.py`
Expected: FAIL (`AttributeError: module 'suno.closing.queries' has no attribute 'project_months'`).

- [ ] **Step 3: Implementar**

Agregar a `server/suno/closing/queries.py` (imports nuevos: `from dataclasses import dataclass`, `from datetime import datetime`, `from django.urls import reverse`, `from django.utils import timezone`, `from suno.control.earned_value import ControlResult`, `from suno.core.models import AppUser, PeriodClose, PeriodStatus`, `from suno.core.policies import can_close_period, can_read_closing`, `from suno.projects.access import visible_projects`, `from .checks import CloseCheck, check_close, first_activity_month`, `from .eac import EacRange, estimate_range, trend_window`, `from .months import add_months, label, month_end, month_start, months_between, slug`):

```python
def _who(user: AppUser | None) -> str:
    if user is None:
        return ""
    return user.display_name or user.username


def _marked(project_data: dict[str, Any], flag: str) -> Decimal | None:
    for row in project_data.get("eac", []):
        if row.get(flag):
            return dec(row.get("eac"))
    return None


def _eac_of(project_data: dict[str, Any], method: str) -> Decimal | None:
    for row in project_data.get("eac", []):
        if row.get("method") == method:
            return dec(row.get("eac"))
    return None


@dataclass(frozen=True)
class MonthRow:
    month: date
    status: str
    version: int
    closed_by: str
    closed_at: datetime | None
    reopened_at: datetime | None
    bac: Decimal | None
    cpi: Decimal | None
    spi: Decimal | None
    eac_cpi: Decimal | None
    low: Decimal | None
    high: Decimal | None
    indicative: bool

    @property
    def closed(self) -> bool:
        return self.status == PeriodStatus.CLOSED

    @property
    def slug(self) -> str:
        return slug(self.month)

    @property
    def label(self) -> str:
        return label(self.month)


def project_months(
    ctx: RequestContext, project: Project, *, today: date | None = None
) -> list[MonthRow]:
    """Del primer mes de la obra (o del primer cierre) al último mes terminado, el más
    reciente primero (⚑D22). Lee de cada foto vigente solo `data.project`."""
    last = add_months(month_start(today or timezone.localdate()), -1)
    periods = {
        period.month: period
        for period in scoped_qs(ctx, PeriodClose)
        .filter(project=project)
        .select_related("closed_by")
    }
    starts = [m for m in (first_activity_month(ctx, project), min(periods, default=None)) if m]
    if not starts:
        return []
    values = dict(_current(ctx, project).values_list("period__month", "data__project"))
    rows: list[MonthRow] = []
    for month in reversed(months_between(min(starts), last)):
        period = periods.get(month)
        data = values.get(month) or {}
        rows.append(
            MonthRow(
                month=month,
                status=str(period.status) if period else str(PeriodStatus.OPEN),
                version=period.version if period else 0,
                closed_by=_who(period.closed_by) if period else "",
                closed_at=period.closed_at if period else None,
                reopened_at=period.reopened_at if period else None,
                bac=dec(data.get("bac")),
                cpi=dec(data.get("cpi")),
                spi=dec(data.get("spi")),
                eac_cpi=_eac_of(data, "cpi"),
                low=_marked(data, "lowest"),
                high=_marked(data, "highest"),
                indicative=bool(data.get("indicative")),
            )
        )
    return rows


def _last_measured_month(cut: date) -> date:
    """El último mes que termina en la fecha de corte o antes."""
    month = month_start(cut)
    return month if cut == month_end(month) else add_months(month, -1)


def live_range(ctx: RequestContext, project: Project, result: ControlResult) -> EacRange | None:
    """Los cuatro EAC del control vivo; la tendencia con las fotos vigentes de los tres últimos
    meses cerrados que terminan en el corte o antes (spec 2.2, ⚑D11)."""
    cost = result.cost
    if cost is None:
        return None
    last = (
        scoped_qs(ctx, PeriodClose)
        .filter(
            project=project,
            status=PeriodStatus.CLOSED,
            month__lte=_last_measured_month(result.cut),
        )
        .order_by("-month")
        .values_list("month", flat=True)
        .first()
    )
    window = None
    if last is not None:
        flows = current_flows(ctx, project, [add_months(last, -2), add_months(last, -1), last])
        window = trend_window(flows, last)
    return estimate_range(
        bac=cost.bac,
        ev=cost.ev,
        ac=cost.ac_direct,
        pv=result.indicators.at_cut.pv,
        trend=window,
    )


def official_link(ctx: RequestContext, project: Project, cut: date) -> tuple[str, str] | None:
    """`(mes, url)` de la foto oficial si la fecha de corte cae en un mes cerrado."""
    month = month_start(cut)
    closed = (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, month=month, status=PeriodStatus.CLOSED)
        .exists()
    )
    if not closed:
        return None
    return label(month), reverse("closing:detail", args=[project.pk, slug(month)])


MATRIX_MONTHS = 12


@dataclass(frozen=True)
class MatrixRow:
    project: Project
    #: (mes, estado) del más antiguo al más reciente.
    cells: tuple[tuple[date, str], ...]
    can_close: bool
    check: CloseCheck

    @property
    def blocked(self) -> bool:
        return not self.check.can_close


@dataclass(frozen=True)
class OrgMatrix:
    months: tuple[date, ...]
    month: date
    rows: tuple[MatrixRow, ...]


def org_matrix(ctx: RequestContext, *, until: date, month: date) -> OrgMatrix:
    """Obras que el usuario lee × los 12 meses hasta `until`; los bloqueantes de cada obra para
    `month`, el mes que se quiere cerrar (⚑D23)."""
    months = tuple(add_months(until, -back) for back in reversed(range(MATRIX_MONTHS)))
    projects = [
        project
        for project in visible_projects(ctx).order_by("name")
        if can_read_closing(ctx, project)
    ]
    statuses = {
        (project_id, period_month): status
        for project_id, period_month, status in scoped_qs(ctx, PeriodClose)
        .filter(project__in=projects, month__in=months)
        .values_list("project_id", "month", "status")
    }
    rows = tuple(
        MatrixRow(
            project=project,
            cells=tuple(
                (m, statuses.get((project.pk, m), str(PeriodStatus.OPEN))) for m in months
            ),
            can_close=can_close_period(ctx, project),
            check=check_close(ctx, project, month),
        )
        for project in projects
    )
    return OrgMatrix(months=months, month=month, rows=rows)


def series(ctx: RequestContext, project: Project) -> list[tuple[date, int, str, Any, dict[str, Any]]]:
    """Cada mes cerrado con su foto vigente: (mes, versión, cerró, cerrado el, `data.project`),
    para la gráfica y el Excel de la serie."""
    return [
        (month, version, _who_name(name, username), taken_at, data or {})
        for month, version, name, username, taken_at, data in _current(ctx, project)
        .order_by("period__month")
        .values_list(
            "period__month",
            "version",
            "taken_by__display_name",
            "taken_by__username",
            "taken_at",
            "data__project",
        )
    ]


def _who_name(display_name: str | None, username: str) -> str:
    return display_name or username
```

El nombre visible del usuario es `display_name` (vacío si no lo llenó), con `username` de respaldo, como en `_sidebar.html`.

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_queries.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/queries.py server/suno/closing/tests/test_queries.py
git commit -m "feat(closing): project months, organization matrix, live EAC range and official link

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 13: Informe de excepciones

**Files:**
- Create: `server/suno/closing/report.py`
- Test: `server/suno/closing/tests/test_report.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_report.py`:

```python
"""Informe de excepciones del mes (spec 2.7)."""

from __future__ import annotations

import unittest
from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import TestCase

from suno.closing import report, services
from suno.core.models import PeriodSnapshot
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs import services as cost_services
from suno.costs.tests.factories import entry, equipment, support_blob, usage
from suno.matrix.tests.factories import quantity_record, quantity_row

from .factories import MARCH, TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

D = Decimal


@skip_without_db
class ExceptionsReportTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.reviewer = self.cw.ctx(self.cw.world.supervisor)
        services.close_period(self.reviewer, self.project, MARCH)

    def approve_march_draft(self, amount: str = "80000.00") -> object:
        draft = entry(self.cw.world, amount=amount, day=date(2026, 3, 20),
                      attachment=support_blob(), created_by=self.cw.contributor,
                      description="Factura tardía")  # fmt: skip
        return cost_services.approve(self.reviewer, self.project, draft.pk)

    def test_late_entries(self) -> None:
        self.approve_march_draft()
        found = report.late_entries(self.cw.ctx(), self.project, MARCH)
        self.assertEqual(
            [(row.description, row.amount, row.document_date, row.incurred_on, row.decided_by,
              row.automatic) for row in found],
            [("Factura tardía", D("80000.00"), date(2026, 3, 20), date(2026, 4, 1),
              self.cw.world.supervisor.username, False)],
        )  # fmt: skip

    def test_automatic_costs_registered_after_the_close_are_listed(self) -> None:
        """⚑D6: no se corren; se informan."""
        usage(self.cw.world, equipment(self.cw.world), date(2026, 3, 25), "200000.00")
        found = report.late_entries(self.cw.ctx(), self.project, MARCH)
        self.assertEqual([(row.automatic, row.amount, row.incurred_on) for row in found],
                         [(True, D("200000.00"), date(2026, 3, 25))])  # fmt: skip

    def test_changes_during_a_reopening(self) -> None:
        services.reopen_period(self.cw.ctx(), self.project, MARCH, "Faltaba una factura")
        self.approve_march_draft("50000.00")  # entra con su fecha: el mes está abierto
        services.close_period(self.reviewer, self.project, MARCH)
        windows = report.reopen_windows(self.cw.ctx(), self.project, MARCH)
        self.assertEqual(len(windows), 1)
        window = windows[0]
        self.assertEqual((window.version, window.reason), (1, "Faltaba una factura"))
        self.assertEqual([row.amount for row in window.entries], [D("50000.00")])
        changes = {change.label: change for change in window.differences}
        self.assertEqual((changes["AC directo"].before, changes["AC directo"].after,
                          changes["AC directo"].delta),
                         (D("600000.00"), D("650000.00"), D("50000.00")))  # fmt: skip
        self.assertNotIn("BAC", changes)  # sin cambio: no se lista

    def test_ev_validated_late(self) -> None:
        # Un registro de marzo (mismo calendario que `closing_world`) validado después del cierre.
        self.cw.world.approve(quantity_record(self.cw.world, 6, quantity_row(self.cw.concrete, "1")))
        current = PeriodSnapshot.objects.get(superseded_at__isnull=True)
        found = report.ev_differences(self.cw.ctx(), self.project, MARCH, current.data)
        self.assertEqual((found.snapshot, found.now, found.delta),
                         (D("900000.00"), D("1350000.00"), D("450000.00")))  # fmt: skip
        self.assertEqual([row.delta for row in found.items], [D("450000.00")])

    def test_no_late_ev_no_items(self) -> None:
        current = PeriodSnapshot.objects.get(superseded_at__isnull=True)
        found = report.ev_differences(self.cw.ctx(), self.project, MARCH, current.data)
        self.assertEqual((found.delta, found.items), (D("0.00"), ()))
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_report.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar**

`server/suno/closing/report.py`:

```python
"""Informe de excepciones de un mes cerrado (costos, pieza 7a, spec 2.7).

1. Tardíos: movimientos del libro con fecha del documento en el mes y aplicados después; y los
   costos automáticos del mes (equipos propios, transporte) registrados o cambiados después del
   primer cierre, que no se corren (⚑D6).
2. Cambios durante una reapertura: lo aprobado con fecha del mes entre la reapertura y el cierre
   siguiente, y la diferencia por indicador entre las dos versiones (⚑D15).
3. EV validado tarde: el EV acumulado al corte de la foto frente al recalculado hoy con el mismo
   corte, total y por ítem con diferencia (⚑D14).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Min, Q
from django.db.models.functions import TruncDate
from django.utils import timezone

from suno.budgets.totals import money
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH, PeriodRangeError
from suno.core.context import RequestContext
from suno.core.models import (
    CostEntry,
    CostStatus,
    EquipmentOwnership,
    EquipmentUsage,
    PeriodSnapshot,
    Project,
    Trip,
)
from suno.core.scoping import scoped_qs

from .checks import COUNTED_USAGE
from .months import month_end
from .snapshot import dec

ZERO = Decimal(0)
INDICATORS = (
    ("bac", "BAC"),
    ("pv", "PV"),
    ("ev", "EV"),
    ("ac_direct", "AC directo"),
    ("ac_indirect", "AC administración"),
    ("ac_total", "AC total"),
    ("cpi", "CPI"),
    ("spi", "SPI"),
)


@dataclass(frozen=True)
class LateEntry:
    description: str
    kind: str
    amount: Decimal
    document_date: date
    incurred_on: date
    decided_by: str
    entry_id: UUID | None = None
    automatic: bool = False


@dataclass(frozen=True)
class Change:
    label: str
    before: Decimal | None
    after: Decimal | None

    @property
    def delta(self) -> Decimal | None:
        if self.before is None or self.after is None:
            return None
        return self.after - self.before


@dataclass(frozen=True)
class ReopenWindow:
    version: int
    reason: str
    reopened_at: datetime
    reclosed_at: datetime | None
    entries: tuple[LateEntry, ...]
    differences: tuple[Change, ...]


@dataclass(frozen=True)
class ItemDifference:
    label: str
    snapshot: Decimal
    now: Decimal

    @property
    def delta(self) -> Decimal:
        return self.now - self.snapshot


@dataclass(frozen=True)
class EvDifference:
    snapshot: Decimal
    now: Decimal
    items: tuple[ItemDifference, ...]

    @property
    def delta(self) -> Decimal:
        return money(self.now - self.snapshot)


def _who(user: Any) -> str:
    return (user.display_name or user.username) if user is not None else ""


def _row(entry: CostEntry) -> LateEntry:
    return LateEntry(
        description=entry.description,
        kind=entry.get_kind_display(),
        amount=entry.amount,
        document_date=entry.document_date or entry.incurred_on,
        incurred_on=entry.incurred_on,
        decided_by=_who(entry.decided_by),
        entry_id=entry.pk,
    )


def late_entries(ctx: RequestContext, project: Project, month: date) -> list[LateEntry]:
    end = month_end(month)
    found = [
        _row(entry)
        for entry in scoped_qs(ctx, CostEntry)
        .filter(project=project, document_date__range=(month, end), incurred_on__gt=end)
        .select_related("decided_by")
        .order_by("document_date", "created_at")
    ]
    first_close = (
        scoped_qs(ctx, PeriodSnapshot)
        .filter(period__project=project, period__month=month)
        .aggregate(first=Min("taken_at"))["first"]
    )
    if first_close is None:
        return found
    for usage in (
        scoped_qs(ctx, EquipmentUsage)
        .filter(
            project=project,
            usage_date__range=(month, end),
            status__in=COUNTED_USAGE,
            equipment__ownership=EquipmentOwnership.OWN,
            cost__isnull=False,
        )
        .filter(Q(created_at__gt=first_close) | Q(updated_at__gt=first_close))
        .select_related("equipment", "updated_by")
        .order_by("usage_date")
    ):
        found.append(
            LateEntry(
                description=f"{usage.equipment.code} · {usage.activity}",
                kind="Equipos propios",
                amount=usage.cost or ZERO,
                document_date=usage.usage_date,
                incurred_on=usage.usage_date,
                decided_by=_who(usage.updated_by),
                automatic=True,
            )
        )
    for trip in (
        scoped_qs(ctx, Trip)
        .annotate(day=TruncDate("recorded_at"))
        .filter(
            project=project,
            vehicle__isnull=False,
            day__range=(month, end),
            created_at__gt=first_close,
            amount__isnull=False,
        )
        .select_related("material", "created_by")
        .order_by("recorded_at")
    ):
        day = timezone.localtime(trip.recorded_at).date()
        found.append(
            LateEntry(
                description=f"Viaje {trip.number} · {trip.material.name}",
                kind="Transporte de terceros",
                amount=trip.amount or ZERO,
                document_date=day,
                incurred_on=day,
                decided_by=_who(trip.created_by),
                automatic=True,
            )
        )
    return found


def _changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[Change, ...]:
    rows = [Change(name, dec(before.get(key)), dec(after.get(key))) for key, name in INDICATORS]
    eac = [
        Change(
            "EAC por CPI",
            dec(next((r.get("eac") for r in before.get("eac", []) if r["method"] == "cpi"), None)),
            dec(next((r.get("eac") for r in after.get("eac", []) if r["method"] == "cpi"), None)),
        )
    ]
    return tuple(change for change in rows + eac if change.before != change.after)


def reopen_windows(ctx: RequestContext, project: Project, month: date) -> list[ReopenWindow]:
    versions = list(
        scoped_qs(ctx, PeriodSnapshot)
        .filter(period__project=project, period__month=month)
        .order_by("version")
        .values("version", "taken_at", "superseded_at", "reopen_reason", "data__project")
    )
    windows: list[ReopenWindow] = []
    for index, version in enumerate(versions):
        reopened_at = version["superseded_at"]
        if reopened_at is None:
            continue
        following = versions[index + 1] if index + 1 < len(versions) else None
        reclosed_at = following["taken_at"] if following else None
        entries = scoped_qs(ctx, CostEntry).filter(
            project=project,
            status=CostStatus.APPROVED,
            incurred_on__range=(month, month_end(month)),
            decided_at__gt=reopened_at,
        )
        if reclosed_at is not None:
            entries = entries.filter(decided_at__lte=reclosed_at)
        windows.append(
            ReopenWindow(
                version=version["version"],
                reason=version["reopen_reason"],
                reopened_at=reopened_at,
                reclosed_at=reclosed_at,
                entries=tuple(
                    _row(e) for e in entries.select_related("decided_by").order_by("decided_at")
                ),
                differences=_changes(
                    version["data__project"] or {},
                    (following["data__project"] or {}) if following else {},
                )
                if following
                else (),
            )
        )
    return windows


def ev_differences(
    ctx: RequestContext, project: Project, month: date, data: Mapping[str, Any]
) -> EvDifference | None:
    """Recalcula el EV al mismo corte (sin costos). `None` si el cronograma ya no se puede medir."""
    try:
        result = compute(
            load_control_input(ctx, project, cut=month_end(month), kind=MONTH, costs=False)
        )
    except PeriodRangeError:
        return None
    stored = {row["id"]: row for row in data.get("items", []) if "id" in row}
    now = {str(row.item_id): row for row in result.by_item if row.item_id is not None}
    items = []
    for item_id in set(stored) | set(now):
        before = dec(stored.get(item_id, {}).get("ev")) or ZERO
        after = now[item_id].measure.ev if item_id in now else ZERO
        if before != after:
            label = now[item_id].label if item_id in now else stored[item_id].get("label", "")
            items.append(ItemDifference(label, before, after))
    items.sort(key=lambda row: (-abs(row.delta), row.label))
    return EvDifference(
        snapshot=dec(data.get("project", {}).get("ev")) or ZERO,
        now=result.indicators.at_cut.ev,
        items=tuple(items),
    )
```

Campos usados (verificados): `EquipmentUsage.usage_date/activity/cost/created_at/updated_at/updated_by` (`core/models/equipment.py`) y `Trip.number/recorded_at/vehicle/material/amount/created_by/created_at` (`core/models/transport.py`).

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_report.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing/report.py server/suno/closing/tests/test_report.py
git commit -m "feat(closing): exceptions report: late entries, reopening changes and late EV

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 14: Gráficas de evolución y Excel

**Files:**
- Create: `server/suno/closing/chart.py`, `server/suno/closing/export.py`
- Test: `server/suno/closing/tests/test_chart.py`, `server/suno/closing/tests/test_export.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_chart.py`:

```python
"""Gráficas de evolución (spec 3.1, ⚑D20). Puro."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from suno.closing import chart

D = Decimal


def point(month: int, cpi: str | None, spi: str | None, eac: str | None) -> chart.MonthPoint:
    return chart.MonthPoint(
        month=date(2026, month, 1),
        cpi=D(cpi) if cpi else None,
        spi=D(spi) if spi else None,
        bac=D("1000"),
        eac_cpi=D(eac) if eac else None,
        low=D(eac) if eac else None,
        high=D("1200") if eac else None,
    )


class EvolutionTests(SimpleTestCase):
    def test_no_points_no_chart(self) -> None:
        self.assertIsNone(chart.build_evolution([]))

    def test_positions_and_skipped_values(self) -> None:
        found = chart.build_evolution(
            [point(1, "1.00", "0.50", "900"), point(2, None, "1.00", None),
             point(3, "1.50", "1.50", "1100")]  # fmt: skip
        )
        assert found is not None  # noqa: S101 (solo en pruebas)
        indices = {line.name: line for line in found.indices.lines}
        self.assertEqual(indices["CPI"].points, "0.00,33.33 100.00,0.00")  # sin febrero
        self.assertEqual(indices["SPI"].points, "0.00,66.67 50.00,33.33 100.00,0.00")
        self.assertEqual(found.indices.reference, D("33.33"))  # 1,00 con tope 1,50
        self.assertEqual([label for _, label in found.indices.x_labels],
                         ["Ene-2026", "Feb-2026", "Mar-2026"])  # fmt: skip
        estimates = {line.name: line for line in found.estimates.lines}
        self.assertIn("EAC por CPI", estimates)
        self.assertIsNotNone(found.estimates.reference)  # el BAC

    def test_a_single_month_is_centered(self) -> None:
        found = chart.build_evolution([point(3, "1.00", "1.00", "900")])
        assert found is not None  # noqa: S101
        self.assertTrue(found.indices.lines[0].points.startswith("50.00,"))
```

`server/suno/closing/tests/test_export.py`:

```python
"""Excel de la foto y de la serie (spec 3.1, ⚑D28)."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime

from django.test import SimpleTestCase

from suno.closing import export

DATA = {
    "project": {"bac": "3600000.00", "ev": "900000.00", "cpi": "1.50",
                "eac": [{"method": "cpi", "eac": "2400000.00", "vac": "1200000.00",
                         "lowest": True, "highest": False, "over_budget": False}]},
    "chapters": [{"label": "2 Estructura", "bac": "3600000.00", "ac": "600000.00"}],
    "items": [{"id": "x", "label": "=HYPERLINK(\"http://x\")", "group": "", "ac": "1.00"}],
}  # fmt: skip


def sheets(content: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(content)) as book:
        return {name: book.read(name).decode() for name in book.namelist()
                if name.startswith("xl/worksheets/")}  # fmt: skip


class ExportTests(SimpleTestCase):
    def test_snapshot_book_has_four_sheets_and_no_formulas(self) -> None:
        found = sheets(export.snapshot_workbook(DATA))
        self.assertEqual(len(found), 4)
        text = "".join(found.values())
        self.assertIn("2 Estructura", text)
        self.assertNotIn("<f>", text)  # safe_cell: el texto con "=" no es fórmula

    def test_series_book(self) -> None:
        rows = [(date(2026, 3, 1), 2, "Supervisora", datetime(2026, 4, 2, 10), DATA["project"])]
        found = sheets(export.series_workbook(rows))
        self.assertEqual(len(found), 1)
        self.assertIn("2026-03", "".join(found.values()))
```

(`to_xlsx_book` escribe las cadenas dentro de la hoja como `inlineStr`: basta leer `xl/worksheets/`.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_chart.py suno/closing/tests/test_export.py`
Expected: FAIL (`ImportError`).

- [ ] **Step 3: Implementar la gráfica**

`server/suno/closing/chart.py`:

```python
"""Evolución de los cierres (costos, pieza 7a, spec 3.1). Puro: coordenadas ya calculadas.

Dos gráficas apiladas (⚑D20), con el estilo de la curva S del control (`control.chart`): SVG con
`viewBox` 0-100 y `preserveAspectRatio="none"`. Una lleva CPI y SPI con la referencia en 1,00;
la otra el EAC por CPI y el mínimo y el máximo del rango con la referencia en el BAC. Los meses
sin valor se saltan en su línea.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

from suno.equipment.charts import money_axis

from .months import label

HUNDRED = Decimal(100)
COORD = Decimal("0.01")
HALF_STEP = Decimal("0.5")
MIN_INDEX_TOP = Decimal("1.5")
ONE = Decimal(1)


@dataclass(frozen=True)
class MonthPoint:
    month: date
    cpi: Decimal | None
    spi: Decimal | None
    bac: Decimal | None
    eac_cpi: Decimal | None
    low: Decimal | None
    high: Decimal | None


@dataclass(frozen=True)
class Line:
    name: str
    css: str
    points: str


@dataclass(frozen=True)
class Panel:
    top_label: str
    lines: tuple[Line, ...]
    #: Altura (0-100, hacia abajo) de la línea de referencia: 1,00 o el BAC.
    reference: Decimal | None
    x_labels: tuple[tuple[Decimal, str], ...]


@dataclass(frozen=True)
class Evolution:
    indices: Panel
    estimates: Panel


def _x(index: int, count: int) -> Decimal:
    if count == 1:
        return Decimal(50).quantize(COORD)
    return (Decimal(index) * HUNDRED / Decimal(count - 1)).quantize(COORD)


def _line(
    name: str,
    css: str,
    points: Sequence[MonthPoint],
    value: Callable[[MonthPoint], Decimal | None],
    top: Decimal,
) -> Line:
    coords = []
    for index, point in enumerate(points):
        found = value(point)
        if found is None:
            continue
        y = (HUNDRED - found / top * HUNDRED).quantize(COORD)
        coords.append(f"{_x(index, len(points))},{y}")
    return Line(name, css, " ".join(coords))


def build_evolution(points: Sequence[MonthPoint]) -> Evolution | None:
    if not points:
        return None
    labels = tuple((_x(i, len(points)), label(p.month)) for i, p in enumerate(points))
    indices = [v for p in points for v in (p.cpi, p.spi) if v is not None]
    index_top = max([MIN_INDEX_TOP, *indices])
    index_top = (index_top / HALF_STEP).to_integral_value(ROUND_CEILING) * HALF_STEP
    money = [v for p in points for v in (p.bac, p.eac_cpi, p.low, p.high) if v is not None]
    axis = money_axis(max(money) if money else ONE)
    bac = next((p.bac for p in reversed(points) if p.bac is not None), None)
    return Evolution(
        indices=Panel(
            top_label=f"{index_top:.2f}".replace(".", ","),
            lines=(
                _line("CPI", "cl-cpi", points, lambda p: p.cpi, index_top),
                _line("SPI", "cl-spi", points, lambda p: p.spi, index_top),
            ),
            reference=(HUNDRED - ONE / index_top * HUNDRED).quantize(COORD),
            x_labels=labels,
        ),
        estimates=Panel(
            top_label=axis.ticks[-1][1] if axis.ticks else "",
            lines=(
                _line("EAC por CPI", "cl-eac", points, lambda p: p.eac_cpi, axis.maximum),
                _line("Mínimo", "cl-low", points, lambda p: p.low, axis.maximum),
                _line("Máximo", "cl-high", points, lambda p: p.high, axis.maximum),
            ),
            reference=None
            if bac is None
            else (HUNDRED - bac / axis.maximum * HUNDRED).quantize(COORD),
            x_labels=labels,
        ),
    )
```

(`money_axis` devuelve `Axis(maximum, unit, ticks)` con `ticks` como lista de `(posición %, etiqueta)`; la última es la del máximo. Si `axis.unit` no está vacío, agregarlo a `top_label`: `f"{axis.ticks[-1][1]} {axis.unit}".strip()`.)

- [ ] **Step 4: Implementar los Excel**

`server/suno/closing/export.py`:

```python
"""Excel de la foto de un mes y de la serie de cierres (costos, pieza 7a, ⚑D28).

Las etiquetas de capítulos e ítems las escribe un usuario: todo pasa por `safe_cell`. Montos como
número (`float`) y fechas en ISO, como `control.export`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from suno.backoffice.export import safe_cell, to_xlsx_book

from .eac import METHOD_LABELS
from .snapshot import dec

PROJECT_ROWS = (
    ("bac", "BAC"), ("pv", "PV acumulado"), ("ev", "EV acumulado"),
    ("ac_direct", "AC directo acumulado"), ("ac_indirect", "AC administración acumulado"),
    ("ac_total", "AC total acumulado"), ("pv_month", "PV del mes"), ("ev_month", "EV del mes"),
    ("ac_direct_month", "AC directo del mes"), ("ac_indirect_month", "AC administración del mes"),
    ("ac_total_month", "AC total del mes"), ("cpi", "CPI"), ("spi", "SPI"),
    ("progress", "% de avance"), ("tcpi", "TCPI"), ("trend_cpi", "CPI de la tendencia"),
)  # fmt: skip
ROW_HEADER = ["bac", "pv", "ev", "ac", "pv_mes", "ev_mes", "ac_mes", "cpi", "eac_por_cpi"]
ROW_KEYS = ["bac", "pv", "ev", "ac", "pv_month", "ev_month", "ac_month", "cpi", "eac"]
SERIES_HEADER = [
    "mes", "version", "cerro", "cerrado_el", "bac", "pv", "ev", "ac_directo", "ac_total",
    "pv_mes", "ev_mes", "ac_directo_mes", "cpi", "spi", "eac_por_cpi", "eac_minimo",
    "eac_maximo",
]  # fmt: skip


def _num(value: object) -> float | None:
    found = dec(value)
    return None if found is None else float(found)


def _eac(project: Mapping[str, Any], *, method: str = "", flag: str = "") -> float | None:
    for row in project.get("eac", []):
        if (method and row.get("method") == method) or (flag and row.get(flag)):
            return _num(row.get("eac"))
    return None


def snapshot_workbook(data: Mapping[str, Any]) -> bytes:
    project = data.get("project", {})
    obra = [[safe_cell(name), safe_cell(_num(project.get(key)))] for key, name in PROJECT_ROWS]
    obra.append([safe_cell("Rango indicativo (avance < 20 %)"),
                 safe_cell(bool(project.get("indicative")))])  # fmt: skip
    estimates = [
        [safe_cell(value) for value in (
            METHOD_LABELS.get(row.get("method", ""), row.get("method", "")),
            _num(row.get("eac")), _num(row.get("vac")), bool(row.get("lowest")),
            bool(row.get("highest")), bool(row.get("over_budget")),
        )]  # fmt: skip
        for row in project.get("eac", [])
    ]
    chapters = [
        [safe_cell(row.get("label", "")), *(safe_cell(_num(row.get(k))) for k in ROW_KEYS)]
        for row in data.get("chapters", [])
    ]
    items = [
        [safe_cell(row.get("label", "")), safe_cell(row.get("group", "")),
         *(safe_cell(_num(row.get(k))) for k in ROW_KEYS)]  # fmt: skip
        for row in data.get("items", [])
    ]
    return to_xlsx_book(
        [
            ("Obra", ["indicador", "valor"], obra),
            ("EAC", ["metodo", "eac", "vac", "minimo", "maximo", "sobre_bac"], estimates),
            ("Capítulos", ["capitulo", *ROW_HEADER], chapters),
            ("Ítems", ["item", "grupo", *ROW_HEADER], items),
        ]
    )


def series_workbook(
    rows: Sequence[tuple[date, int, str, datetime | None, Mapping[str, Any]]],
) -> bytes:
    lines = []
    for month, version, who, taken_at, project in rows:
        lines.append(
            [safe_cell(value) for value in (
                f"{month:%Y-%m}", version, who, taken_at.isoformat() if taken_at else "",
                _num(project.get("bac")), _num(project.get("pv")), _num(project.get("ev")),
                _num(project.get("ac_direct")), _num(project.get("ac_total")),
                _num(project.get("pv_month")), _num(project.get("ev_month")),
                _num(project.get("ac_direct_month")), _num(project.get("cpi")),
                _num(project.get("spi")), _eac(project, method="cpi"),
                _eac(project, flag="lowest"), _eac(project, flag="highest"),
            )]  # fmt: skip
        )
    return to_xlsx_book([("Serie", SERIES_HEADER, lines)])
```

- [ ] **Step 5: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_chart.py suno/closing/tests/test_export.py`
Expected: PASS. (`assert` solo vive en las pruebas; bandit excluye `*/tests/*`.)

- [ ] **Step 6: Commit**

```bash
git add server/suno/closing/chart.py server/suno/closing/export.py server/suno/closing/tests/test_chart.py server/suno/closing/tests/test_export.py
git commit -m "feat(closing): evolution charts and Excel books for a snapshot and the series

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 15: Pestaña "Cierres" del proyecto

**Files:**
- Create: `server/suno/closing/urls.py`, `server/suno/closing/views.py`
- Create: `server/suno/core/templates/suno/closing/list.html`, `detail.html`, `items.html`, `exceptions.html`, `close.html`, `reopen.html`, `_checks.html`, `_range.html`, `_evolution.html`
- Modify: `server/config/urls.py` (montaje), `server/suno/core/templates/suno/projects/_header.html` (pestaña), `server/suno/projects/views.py` (`_project_context`: `can_view_closing`), `server/suno/core/static/suno/css/projects.css` (clases `cl-*`), `server/suno/core/templates/suno/projects/base.html` (versión del CSS `20261129-closing-v1`)
- Test: `server/suno/closing/tests/test_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_views.py`:

```python
"""Pestaña "Cierres" del proyecto (spec 3.1, 3.4 y 3.5)."""

from __future__ import annotations

import io
import unittest
import zipfile
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, PeriodClose, PeriodSnapshot, PeriodStatus
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry

from .factories import MARCH, TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class ClosingPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.base = f"/plataforma/proyectos/{self.cw.project.pk}/cierres/"
        self.client.force_login(self.cw.world.supervisor)  # REVIEWER: cierra, no reabre

    def close_march(self) -> None:
        response = self.client.post(f"{self.base}2026-03/cerrar/")
        self.assertRedirects(response, f"{self.base}2026-03/", fetch_redirect_response=False)

    def test_month_table_and_tab(self) -> None:
        response = self.client.get(self.base)
        self.assertContains(response, 'aria-current="page">Cierres</a>', html=False)
        self.assertContains(response, "Abr-2026")
        self.assertContains(response, "Mar-2026")
        self.assertNotContains(response, "May-2026")  # mes en curso

    def test_close_page_lists_blockers_and_the_button_only_without_them(self) -> None:
        entry(self.cw.world, day=date(2026, 3, 20), description="Factura pendiente")
        response = self.client.get(f"{self.base}2026-03/cerrar/")
        self.assertContains(response, "Factura pendiente")
        self.assertNotContains(response, ">Cerrar Mar-2026</button>")
        response = self.client.post(f"{self.base}2026-03/cerrar/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Factura pendiente")
        self.assertFalse(PeriodClose.objects.filter(status=PeriodStatus.CLOSED).exists())

    def test_close_then_detail_with_four_estimates(self) -> None:
        self.close_march()
        response = self.client.get(f"{self.base}2026-03/")
        self.assertContains(response, "Versión 1")
        for name in ("EAC por CPI", "EAC por CPI y SPI", "EAC presupuesto restante",
                     "EAC por tendencia"):  # fmt: skip
            self.assertContains(response, name)
        self.assertContains(response, "2.400.000")  # EAC por CPI
        self.assertContains(response, "falta historia")  # tendencia sin 3 meses

    def test_reopen_needs_reverse_permission(self) -> None:
        self.close_march()
        self.assertEqual(self.client.get(f"{self.base}2026-03/reabrir/").status_code, 403)
        self.client.force_login(self.cw.world.admin)  # MANAGER de Costos
        response = self.client.post(f"{self.base}2026-03/reabrir/", {"reason": ""})
        self.assertContains(response, "Escribe el motivo")
        response = self.client.post(f"{self.base}2026-03/reabrir/", {"reason": "Factura"})
        self.assertRedirects(response, f"{self.base}2026-03/", fetch_redirect_response=False)
        self.assertEqual(PeriodClose.objects.get().status, PeriodStatus.REOPENED)

    def test_items_and_exceptions_pages(self) -> None:
        self.close_march()
        self.assertContains(self.client.get(f"{self.base}2026-03/items/"), "2.1")
        response = self.client.get(f"{self.base}2026-03/excepciones/")
        self.assertContains(response, "Movimientos tardíos")
        self.assertContains(response, "EV validado tarde")

    def test_exports_are_audited(self) -> None:
        self.close_march()
        for url in (f"{self.base}2026-03/cierre-2026-03.xlsx", f"{self.base}serie.xlsx"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            zipfile.ZipFile(io.BytesIO(response.content)).testzip()
        self.assertEqual(
            AuditEvent.objects.filter(action=AuditAction.CLOSING_EXPORTED).count(), 2
        )

    def test_viewer_reads_but_cannot_close_or_export(self) -> None:
        self.close_march()
        self.client.force_login(self.cw.viewer)
        self.assertEqual(self.client.get(f"{self.base}2026-03/").status_code, 200)
        self.assertEqual(self.client.get(f"{self.base}2026-04/cerrar/").status_code, 403)
        self.assertEqual(self.client.get(f"{self.base}serie.xlsx").status_code, 403)

    def test_without_costs_or_from_another_org_404(self) -> None:
        self.client.force_login(self.cw.world.agent)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        other = closing_world("Otra")
        self.client.force_login(other.world.admin)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.post(f"{self.base}2026-03/cerrar/").status_code, 404)

    def test_bad_or_future_month_404(self) -> None:
        for slug in ("2026-13", "marzo", "2026-05", "2026-06"):
            self.assertEqual(self.client.get(f"{self.base}{slug}/cerrar/").status_code, 404)

    def test_open_month_detail_redirects_to_the_close_page(self) -> None:
        response = self.client.get(f"{self.base}2026-04/")
        self.assertRedirects(response, f"{self.base}2026-04/cerrar/", fetch_redirect_response=False)

    def test_a_snapshot_is_never_recomputed_on_read(self) -> None:
        self.close_march()
        before = PeriodSnapshot.objects.get().data
        self.cw.cost("1.00", date(2026, 4, 2))
        self.client.get(f"{self.base}2026-03/")
        self.assertEqual(PeriodSnapshot.objects.get().data, before)
```

(`world.agent` es el agente de campo de `make_field_world`: no tiene la sección Costos.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_views.py`
Expected: FAIL (404 en todo: la ruta no existe).

- [ ] **Step 3: Rutas**

`server/suno/closing/urls.py`:

```python
"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/cierres/` (config/urls.py, ⚑D16)."""

from django.urls import path

from . import views

app_name = "closing"

urlpatterns = [
    path("", views.month_list, name="list"),
    path("serie.xlsx", views.series_export, name="series_xlsx"),
    path("<str:month>/", views.detail, name="detail"),
    path("<str:month>/items/", views.items, name="items"),
    path("<str:month>/excepciones/", views.exceptions, name="exceptions"),
    path("<str:month>/cerrar/", views.close, name="close"),
    path("<str:month>/reabrir/", views.reopen, name="reopen"),
    path("<str:month>/cierre-<str:file_month>.xlsx", views.snapshot_export, name="snapshot_xlsx"),
]
```

En `server/config/urls.py`, después del bloque de `control/`:

```python
    path(
        "plataforma/proyectos/<uuid:project_id>/cierres/",
        include("suno.closing.urls"),
    ),
```

- [ ] **Step 4: Vistas**

`server/suno/closing/views.py`:

```python
"""Pestaña "Cierres" del proyecto (costos, pieza 7a, spec 3.1).

Acceso: el de Costos (`get_costs_project`, 404 por RD-11). Cerrar pide `can_close_period` (APPROVE),
reabrir `can_reopen_period` (REVERSE, solo MANAGER) y exportar `can_export_closing`; sin el permiso,
403. Lo que se muestra de un mes cerrado sale de la foto vigente: nunca se recalcula al leer.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import PeriodClose, PeriodStatus, Project
from suno.core.policies import can_close_period, can_export_closing, can_reopen_period
from suno.core.scoping import scoped_qs
from suno.costs.access import get_costs_project
from suno.projects.views import _ctx, _project_context, _render

from . import queries, report
from .chart import MonthPoint, build_evolution
from .checks import check_close
from .eac import METHOD_LABELS
from .export import series_workbook, snapshot_workbook
from .months import add_months, label, month_start, parse_slug, slug
from .services import ClosingRejected, close_period, reopen_period
from .snapshot import dec

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ITEMS_PER_PAGE = 200  # ⚑D21


def _month(text: str) -> date:
    """El mes de la URL; 404 si no es `AAAA-MM` o si no ha terminado (⚑D16)."""
    found = parse_slug(text)
    if found is None or found > add_months(month_start(timezone.localdate()), -1):
        raise Http404
    return found


def _context(ctx: RequestContext, project: Project, **more: Any) -> dict[str, Any]:
    return {
        **_project_context(ctx, project),
        "tab": "closing",
        "can_close": can_close_period(ctx, project),
        "can_reopen": can_reopen_period(ctx, project),
        "can_export": can_export_closing(ctx, project),
        **more,
    }


def _period(ctx: RequestContext, project: Project, month: date) -> PeriodClose | None:
    return (
        scoped_qs(ctx, PeriodClose)
        .filter(project=project, month=month)
        .select_related("closed_by", "reopened_by")
        .first()
    )


def _estimates(data: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for row in data.get("eac", []):
        rows.append(
            {
                **row,
                "name": METHOD_LABELS.get(row.get("method", ""), row.get("method", "")),
                "eac": dec(row.get("eac")),
                "vac": dec(row.get("vac")),
            }
        )
    return rows


@login_required(login_url="platform_login")
@require_GET
def month_list(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    rows = queries.project_months(ctx, project)
    points = [
        MonthPoint(
            month=row.month, cpi=row.cpi, spi=row.spi, bac=row.bac,
            eac_cpi=row.eac_cpi, low=row.low, high=row.high,
        )  # fmt: skip
        for row in reversed(rows)
        if row.closed
    ]
    return _render(
        request,
        ctx,
        "suno/closing/list.html",
        _context(ctx, project, rows=rows, evolution=build_evolution(points)),
    )


@login_required(login_url="platform_login")
@require_GET
def detail(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    data = queries.current_data(ctx, project, found)
    if data is None:
        return redirect("closing:close", project.pk, slug(found))
    period = _period(ctx, project, found)
    return _render(
        request,
        ctx,
        "suno/closing/detail.html",
        _context(
            ctx,
            project,
            month=found,
            month_label=label(found),
            month_slug=slug(found),
            period=period,
            data=data,
            totals=data.get("project", {}),
            estimates=_estimates(data.get("project", {})),
            chapters=data.get("chapters", []),
            header_cut=found if period is None else None,
        ),
    )


@login_required(login_url="platform_login")
@require_GET
def items(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    data = queries.current_data(ctx, project, found)
    if data is None:
        raise Http404
    page = Paginator(data.get("items", []), ITEMS_PER_PAGE).get_page(request.GET.get("pagina"))
    return _render(
        request,
        ctx,
        "suno/closing/items.html",
        _context(ctx, project, month=found, month_label=label(found), month_slug=slug(found),
                 page=page),  # fmt: skip
    )


@login_required(login_url="platform_login")
@require_GET
def exceptions(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    data = queries.current_data(ctx, project, found)
    if data is None:
        raise Http404
    return _render(
        request,
        ctx,
        "suno/closing/exceptions.html",
        _context(
            ctx,
            project,
            month=found,
            month_label=label(found),
            month_slug=slug(found),
            late=report.late_entries(ctx, project, found),
            windows=report.reopen_windows(ctx, project, found),
            ev=report.ev_differences(ctx, project, found, data),
        ),
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def close(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    if not can_close_period(ctx, project):
        raise PermissionDenied
    period = _period(ctx, project, found)
    if period is not None and period.status == PeriodStatus.CLOSED:
        return redirect("closing:detail", project.pk, slug(found))
    errors: list[str] = []
    if request.method == "POST":
        try:
            close_period(ctx, project, found)
        except ClosingRejected as exc:
            errors = exc.errors
        else:
            return redirect("closing:detail", project.pk, slug(found))
    return _render(
        request,
        ctx,
        "suno/closing/close.html",
        _context(
            ctx,
            project,
            month=found,
            month_label=label(found),
            month_slug=slug(found),
            period=period,
            check=check_close(ctx, project, found),
            errors=errors,
        ),
    )


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def reopen(request: HttpRequest, project_id: UUID, month: str) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    if not can_reopen_period(ctx, project):
        raise PermissionDenied
    period = _period(ctx, project, found)
    if period is None or period.status != PeriodStatus.CLOSED:
        raise Http404
    errors: list[str] = []
    reason = request.POST.get("reason", "").strip() if request.method == "POST" else ""
    if request.method == "POST":
        try:
            reopen_period(ctx, project, found, reason)
        except ClosingRejected as exc:
            errors = exc.errors
        else:
            return redirect("closing:detail", project.pk, slug(found))
    return _render(
        request,
        ctx,
        "suno/closing/reopen.html",
        _context(ctx, project, month=found, month_label=label(found), month_slug=slug(found),
                 period=period, reason=reason, errors=errors),  # fmt: skip
    )


def _xlsx(content: bytes, stem: str) -> HttpResponse:
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(stem, ".xlsx", fallback="cierre")
    return response


@login_required(login_url="platform_login")
@require_GET
def snapshot_export(
    request: HttpRequest, project_id: UUID, month: str, file_month: str
) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    found = _month(month)
    if file_month != slug(found):
        raise Http404
    if not can_export_closing(ctx, project):
        raise PermissionDenied
    data = queries.current_data(ctx, project, found)
    period = _period(ctx, project, found)
    if data is None or period is None:
        raise Http404
    content = snapshot_workbook(data)
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CLOSING_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"kind": "snapshot", "month": found.isoformat(), "version": period.version},
        )
    return _xlsx(content, f"cierre-{project.code or project.name}-{slug(found)}-v{period.version}")


@login_required(login_url="platform_login")
@require_GET
def series_export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    if not can_export_closing(ctx, project):
        raise PermissionDenied
    content = series_workbook(queries.series(ctx, project))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CLOSING_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"kind": "series"},
        )
    return _xlsx(content, f"cierres-{project.code or project.name}")
```

`audit.record` y `content_disposition` se llaman como en `suno/control/views.py:export` (exportación auditada: `action=`, `target="project:<id>"`, nombre sin extensión + `".xlsx"` + `fallback`).

En `server/suno/projects/views.py`, `_project_context` gana una clave (la pestaña la ve quien lee costos del proyecto, ⚑D17):

```python
        "can_view_closing": can_read_closing(ctx, project),
```

(import: `from suno.core.policies import can_read_closing`).

En `_header.html`, justo después de la línea de Control:

```html
      {% if can_view_closing %}<a href="{% url 'closing:list' project.pk %}" {% if tab == "closing" %}aria-current="page"{% endif %}>Cierres</a>{% endif %}
```

- [ ] **Step 5: Plantillas**

Todas extienden `suno/projects/base.html` e incluyen `suno/projects/_header.html`, como `suno/control/dashboard.html` (copiar su bloque de apertura: `{% extends %}`, `{% load money_tags %}`, `{% block content %}` e `{% include "suno/projects/_header.html" %}`). Contenido de cada una:

`list.html` (spec 3.1):

```html
<section class="cl-panel" aria-labelledby="cl-evolution">
  <div class="cl-head">
    <h2 id="cl-evolution">Evolución de los cierres</h2>
    {% if can_export %}<a class="button secondary" href="{% url 'closing:series_xlsx' project.pk %}">Exportar serie (Excel)</a>{% endif %}
  </div>
  {% if evolution %}{% include "suno/closing/_evolution.html" %}{% else %}<p class="cl-empty">Aún no hay meses cerrados.</p>{% endif %}
</section>
<section class="cl-panel" aria-labelledby="cl-months">
  <h2 id="cl-months">Meses</h2>
  {% if rows %}
  <div class="pj-scroll">
    <table class="cl-table">
      <thead><tr><th scope="col">Mes</th><th scope="col">Estado</th><th scope="col">Versión</th><th scope="col">Cerró</th><th scope="col">Fecha</th><th scope="col" class="num">CPI</th><th scope="col" class="num">SPI</th><th scope="col" class="num">EAC por CPI</th><th scope="col" class="num">Rango</th><th scope="col"><span class="visually-hidden">Acciones</span></th></tr></thead>
      <tbody>
      {% for row in rows %}
        <tr>
          <th scope="row">{{ row.label }}</th>
          <td><span class="cl-status cl-{{ row.status }}">{% if row.closed %}Cerrado{% elif row.status == "reopened" %}Reabierto{% else %}Abierto{% endif %}</span></td>
          <td>{% if row.version %}v{{ row.version }}{% else %}—{% endif %}</td>
          <td>{{ row.closed_by|default:"—" }}</td>
          <td>{% if row.closed_at %}{{ row.closed_at|date:"d/m/Y" }}{% else %}—{% endif %}</td>
          <td class="num">{{ row.cpi|default_if_none:"—" }}</td>
          <td class="num">{{ row.spi|default_if_none:"—" }}</td>
          <td class="num">{% if row.eac_cpi is not None %}{{ row.eac_cpi|money }}{% else %}—{% endif %}</td>
          <td class="num">{% if row.low is not None %}{{ row.low|money }} – {{ row.high|money }}{% if row.indicative %} <small>(indicativo)</small>{% endif %}{% else %}—{% endif %}</td>
          <td>{% if row.closed %}<a href="{% url 'closing:detail' project.pk row.slug %}">Ver</a>{% elif can_close %}<a href="{% url 'closing:close' project.pk row.slug %}">Cerrar…</a>{% endif %}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  {% else %}<p class="cl-empty">La obra todavía no tiene movimientos ni avance.</p>{% endif %}
</section>
```

`_evolution.html` (⚑D20; mismo marcado SVG que la curva S de `control/dashboard.html`: `viewBox="0 0 100 100"`, `preserveAspectRatio="none"`, `vector-effect="non-scaling-stroke"`, ejes y leyenda en HTML):

```html
{% for panel, title in evolution_panels %}
<figure class="cl-chart">
  <figcaption>{{ title }}</figcaption>
  <div class="cl-plot">
    <span class="cl-top">{{ panel.top_label }}</span>
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="{{ title }}">
      {% if panel.reference is not None %}<line class="cl-ref" x1="0" x2="100" y1="{{ panel.reference|stringformat:'s' }}" y2="{{ panel.reference|stringformat:'s' }}" vector-effect="non-scaling-stroke"/>{% endif %}
      {% for line in panel.lines %}{% if line.points %}<polyline class="{{ line.css }}" points="{{ line.points }}" fill="none" vector-effect="non-scaling-stroke"/>{% endif %}{% endfor %}
    </svg>
  </div>
  <ol class="cl-x">{% for x, text in panel.x_labels %}<li style="left: {{ x|stringformat:'s' }}%">{{ text }}</li>{% endfor %}</ol>
  <ul class="cl-legend">{% for line in panel.lines %}<li><span class="{{ line.css }}"></span>{{ line.name }}</li>{% endfor %}</ul>
</figure>
{% endfor %}
```

Las coordenadas pasan por `stringformat:'s'`, como en la curva S: con la configuración regional en español un `Decimal` se pintaría "33,33" y el SVG no lo entiende. El `style="left: …"` en línea ya lo usa la curva S (no hay CSP que lo impida).

En `month_list`, en lugar de `evolution=build_evolution(points)`:

```python
    evolution = build_evolution(points)
    panels = (
        [(evolution.indices, "CPI y SPI"), (evolution.estimates, "EAC y rango")]
        if evolution
        else []
    )
```

y pasar `evolution_panels=panels`; en `list.html`, `{% if evolution_panels %}` en vez de `{% if evolution %}`.

`detail.html` (spec 3.1, foto vigente):

```html
<p class="editorial-label"><a href="{% url 'closing:list' project.pk %}">Cierres</a></p>
<div class="cl-head">
  <h2>{{ month_label }} · Versión {{ period.version }}</h2>
  <div class="cl-actions">
    <a class="button secondary" href="{% url 'closing:items' project.pk month_slug %}">Ítems</a>
    <a class="button secondary" href="{% url 'closing:exceptions' project.pk month_slug %}">Excepciones</a>
    {% if can_export %}<a class="button secondary" href="{% url 'closing:snapshot_xlsx' project.pk month_slug month_slug %}">Excel</a>{% endif %}
    {% if can_reopen and period.status == "closed" %}<a class="button secondary" href="{% url 'closing:reopen' project.pk month_slug %}">Reabrir…</a>{% endif %}
  </div>
</div>
<p class="cl-meta">Cerró {{ period.closed_by.display_name|default:period.closed_by.username }} el {{ period.closed_at|date:"d/m/Y H:i" }}.{% if period.status == "reopened" %} <strong>Reabierto</strong> el {{ period.reopened_at|date:"d/m/Y" }}: {{ period.reopen_reason }}. Se muestra la última foto.{% endif %}</p>
<section class="cl-metrics" aria-label="Indicadores del mes">
  <article><span>BAC</span><strong>{{ totals.bac|money }}</strong></article>
  <article><span>EV acumulado</span><strong>{{ totals.ev|money }}</strong><small>del mes {{ totals.ev_month|money }}</small></article>
  <article><span>AC directo acumulado</span><strong>{{ totals.ac_direct|money }}</strong><small>del mes {{ totals.ac_direct_month|money }}</small></article>
  <article><span>AC total</span><strong>{{ totals.ac_total|money }}</strong><small>con administración</small></article>
  <article><span>CPI</span><strong>{{ totals.cpi|floatformat:2|default:"—" }}</strong></article>
  <article><span>SPI</span><strong>{{ totals.spi|floatformat:2|default:"—" }}</strong></article>
</section>
{% include "suno/closing/_range.html" %}
<section class="cl-panel" aria-labelledby="cl-chapters">
  <h2 id="cl-chapters">Por capítulo</h2>
  <div class="pj-scroll"><table class="cl-table">
    <thead><tr><th scope="col">Capítulo</th><th scope="col" class="num">BAC</th><th scope="col" class="num">EV</th><th scope="col" class="num">AC</th><th scope="col" class="num">EV del mes</th><th scope="col" class="num">AC del mes</th><th scope="col" class="num">CPI</th><th scope="col" class="num">EAC por CPI</th></tr></thead>
    <tbody>{% for row in chapters %}<tr><th scope="row">{{ row.label }}</th><td class="num">{{ row.bac|money }}</td><td class="num">{{ row.ev|money }}</td><td class="num">{{ row.ac|money }}</td><td class="num">{{ row.ev_month|money }}</td><td class="num">{{ row.ac_month|money }}</td><td class="num">{{ row.cpi|floatformat:2|default:"—" }}</td><td class="num">{% if row.eac %}{{ row.eac|money }}{% else %}—{% endif %}</td></tr>{% endfor %}</tbody>
  </table></div>
</section>
```

Los valores de la foto son texto (`"2400000.00"`): `money` y `signed` los aceptan (`money_tags._parts` hace `Decimal(value)`). CPI y SPI se muestran como vienen ("1.50"); para la coma decimal usar `{{ totals.cpi|floatformat:2 }}`.

`_range.html` (lo comparten el detalle y Control, Task 17):

```html
<section class="cl-panel" aria-labelledby="cl-range">
  <h2 id="cl-range">Estimado al terminar (EAC)</h2>
  {% if indicative %}<p class="cl-note">Rango indicativo: el avance es menor al 20 % o el BAC es cero.</p>{% endif %}
  <div class="pj-scroll"><table class="cl-table">
    <thead><tr><th scope="col">Método</th><th scope="col" class="num">EAC</th><th scope="col" class="num">VAC</th><th scope="col"><span class="visually-hidden">Marca</span></th></tr></thead>
    <tbody>{% for e in estimates %}
      <tr{% if e.over_budget %} class="cl-over"{% endif %}>
        <th scope="row">{{ e.name }}</th>
        <td class="num">{% if e.eac is not None %}{{ e.eac|money }}{% elif e.method == "trend" %}<small>falta historia (3 meses cerrados)</small>{% else %}—{% endif %}</td>
        <td class="num">{% if e.vac is not None %}{{ e.vac|signed }}{% else %}—{% endif %}</td>
        <td>{% if e.lowest %}<span class="cl-tag">mínimo</span>{% elif e.highest %}<span class="cl-tag">máximo</span>{% endif %}</td>
      </tr>{% endfor %}</tbody>
  </table></div>
</section>
```

En `detail`, pasar `indicative=data["project"].get("indicative", False)`.

`items.html`: el encabezado de `detail.html` (enlace "Cierres" y título del mes), una tabla con las columnas de `ROW_HEADER` (Ítem, Grupo, BAC, PV, EV, AC, PV del mes, EV del mes, AC del mes, CPI, EAC por CPI) recorriendo `page.object_list`, y la paginación de `suno/costs/list.html` (`?pagina=`). El EAC de las filas con `group` vacío; en las agrupadas "—" (⚑D13).

`exceptions.html` (spec 2.7), tres secciones:

```html
<section class="cl-panel" aria-labelledby="cl-late">
  <h2 id="cl-late">Movimientos tardíos</h2>
  {% if late %}<div class="pj-scroll"><table class="cl-table">
    <thead><tr><th scope="col">Descripción</th><th scope="col">Tipo</th><th scope="col">Fecha del documento</th><th scope="col">Aplicado el</th><th scope="col">Aprobó</th><th scope="col" class="num">Monto</th></tr></thead>
    <tbody>{% for row in late %}<tr><th scope="row">{% if row.entry_id %}<a href="{% url 'costs:detail' project.pk row.entry_id %}">{{ row.description }}</a>{% else %}{{ row.description }}{% endif %}{% if row.automatic %} <span class="cl-tag">automático, no se corre</span>{% endif %}</th><td>{{ row.kind }}</td><td>{{ row.document_date|date:"d/m/Y" }}</td><td>{{ row.incurred_on|date:"d/m/Y" }}</td><td>{{ row.decided_by|default:"—" }}</td><td class="num">{{ row.amount|money }}</td></tr>{% endfor %}</tbody>
  </table></div>{% else %}<p class="cl-empty">Ningún movimiento tardío.</p>{% endif %}
</section>
<section class="cl-panel" aria-labelledby="cl-reopen">
  <h2 id="cl-reopen">Cambios durante reaperturas</h2>
  {% for w in windows %}
    <h3>Reapertura de la versión {{ w.version }} · {{ w.reopened_at|date:"d/m/Y" }}{% if w.reclosed_at %} a {{ w.reclosed_at|date:"d/m/Y" }}{% else %} (sigue abierto){% endif %}</h3>
    <p>Motivo: {{ w.reason }}</p>
    {% if w.entries %}<ul>{% for row in w.entries %}<li><a href="{% url 'costs:detail' project.pk row.entry_id %}">{{ row.description }}</a> · {{ row.amount|money }}</li>{% endfor %}</ul>{% endif %}
    {% if w.differences %}<table class="cl-table"><thead><tr><th scope="col">Indicador</th><th scope="col" class="num">Antes</th><th scope="col" class="num">Después</th><th scope="col" class="num">Diferencia</th></tr></thead>
      <tbody>{% for c in w.differences %}<tr><th scope="row">{{ c.label }}</th><td class="num">{{ c.before|default_if_none:"—" }}</td><td class="num">{{ c.after|default_if_none:"—" }}</td><td class="num">{{ c.delta|default_if_none:"—" }}</td></tr>{% endfor %}</tbody></table>{% endif %}
  {% empty %}<p class="cl-empty">El mes no se ha reabierto.</p>{% endfor %}
</section>
<section class="cl-panel" aria-labelledby="cl-ev">
  <h2 id="cl-ev">EV validado tarde</h2>
  {% if ev is None %}<p class="cl-empty">El cronograma ya no permite medir este corte.</p>
  {% elif ev.items %}<p>EV de la foto {{ ev.snapshot|money }} · recalculado hoy {{ ev.now|money }} · diferencia {{ ev.delta|signed }}.</p>
    <table class="cl-table"><thead><tr><th scope="col">Ítem</th><th scope="col" class="num">Foto</th><th scope="col" class="num">Hoy</th><th scope="col" class="num">Diferencia</th></tr></thead>
    <tbody>{% for row in ev.items %}<tr><th scope="row">{{ row.label }}</th><td class="num">{{ row.snapshot|money }}</td><td class="num">{{ row.now|money }}</td><td class="num">{{ row.delta|signed }}</td></tr>{% endfor %}</tbody></table>
  {% else %}<p class="cl-empty">Sin diferencias: nadie validó cantidades del mes después del cierre.</p>{% endif %}
</section>
```

`_checks.html` (lo comparten `close.html` y la vista de la organización):

```html
{% if check.blocking %}<div class="cl-block" role="alert"><h3>No se puede cerrar todavía</h3><ul>{% for p in check.blocking %}<li>{% if p.url %}<a href="{{ p.url }}">{{ p.label }}</a>{% else %}{{ p.label }}{% endif %}</li>{% endfor %}</ul></div>{% endif %}
{% if check.warnings %}<div class="cl-warn"><h3>Avisos</h3><ul>{% for p in check.warnings %}<li>{% if p.url %}<a href="{{ p.url }}">{{ p.label }}</a>{% else %}{{ p.label }}{% endif %}</li>{% endfor %}</ul></div>{% endif %}
```

`close.html`:

```html
<p class="editorial-label"><a href="{% url 'closing:list' project.pk %}">Cierres</a></p>
<h2>Cerrar {{ month_label }}</h2>
{% if period.status == "reopened" %}<p class="cl-note">El mes está reabierto ({{ period.reopen_reason }}). Al cerrarlo se toma la versión {{ period.version|add:1 }}.</p>{% endif %}
{% if errors %}<div class="cl-block" role="alert"><ul>{% for e in errors %}<li>{{ e }}</li>{% endfor %}</ul></div>{% endif %}
{% include "suno/closing/_checks.html" %}
{% if check.can_close %}
<form method="post" class="cl-form">{% csrf_token %}
  <p>Se guardará la foto de los indicadores al {{ month|date:"t/m/Y" }}. Lo que se apruebe después con fecha de {{ month_label }} quedará con fecha del primer día del mes abierto siguiente.</p>
  <button type="submit" class="button">Cerrar {{ month_label }}</button>
</form>
{% endif %}
```

(`{{ month|date:"t/m/Y" }}` da el último día del mes: `t` es el número de días.)

`reopen.html`:

```html
<p class="editorial-label"><a href="{% url 'closing:detail' project.pk month_slug %}">{{ month_label }}</a></p>
<h2>Reabrir {{ month_label }}</h2>
<p>La versión {{ period.version }} queda guardada. Mientras el mes esté abierto, lo que se apruebe con su fecha entra en él; al volver a cerrarlo se toma la versión {{ period.version|add:1 }}.</p>
{% if errors %}<div class="cl-block" role="alert"><ul>{% for e in errors %}<li>{{ e }}</li>{% endfor %}</ul></div>{% endif %}
<form method="post" class="cl-form">{% csrf_token %}
  <label for="reason">Motivo</label>
  <textarea id="reason" name="reason" rows="3" maxlength="500" required>{{ reason }}</textarea>
  <button type="submit" class="button">Reabrir</button>
</form>
```

El mensaje "Escribe el motivo de la reapertura." lo devuelve `reopen_period` (Task 10) como `ClosingRejected`; la prueba busca "Escribe el motivo".

- [ ] **Step 6: CSS**

Al final de `server/suno/core/static/suno/css/projects.css`, con los tokens de `tokens.css` (los mismos que usa el bloque `ctl-*` del control; copiar de allí colores y espaciados):

```css
/* Cierres (costos, pieza 7a) */
.cl-panel { margin-block: 24px; }
.cl-head { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; }
.cl-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.cl-table { width: 100%; border-collapse: collapse; font-size: 14px; }
.cl-table th, .cl-table td { padding: 8px 12px; border-bottom: 1px solid var(--suno-line); text-align: left; }
.cl-table .num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cl-status { font-size: 13px; padding: 2px 8px; border-radius: var(--suno-radius-xs); background: var(--suno-cream); white-space: nowrap; }
.cl-closed { color: var(--suno-green); }
.cl-reopened { color: var(--suno-amber); }
.cl-tag { font-size: 12px; padding: 1px 6px; border-radius: var(--suno-radius-xs); background: var(--suno-cream); }
.cl-over td, .cl-over th { color: var(--suno-red); }
.cl-block { border-left: 4px solid var(--suno-red); padding: 12px; background: var(--suno-paper); }
.cl-warn { border-left: 4px solid var(--suno-amber); padding: 12px; background: var(--suno-paper); }
.cl-note, .cl-meta, .cl-empty { color: var(--suno-muted); }
.cl-metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; }
.cl-metrics article { display: flex; flex-direction: column; padding: 12px; border: 1px solid var(--suno-line); border-radius: var(--suno-radius-sm); }
.cl-chart { margin: 0 0 20px; }
.cl-plot { position: relative; height: 192px; border-left: 1px solid var(--suno-line); border-bottom: 1px solid var(--suno-line); }
.cl-plot svg { width: 100%; height: 100%; display: block; }
.cl-top { position: absolute; top: 0; left: 4px; font-size: 12px; color: var(--suno-muted); }
.cl-x { position: relative; list-style: none; margin: 0; padding: 0; height: 20px; font-size: 12px; color: var(--suno-muted); }
.cl-x li { position: absolute; transform: translateX(-50%); white-space: nowrap; }
.cl-legend { display: flex; flex-wrap: wrap; gap: 16px; list-style: none; padding: 0; font-size: 13px; }
.cl-legend span { display: inline-block; width: 16px; height: 2px; margin-right: 4px; vertical-align: middle; background: currentColor; }
.cl-ref { stroke: var(--suno-muted); stroke-dasharray: 4 3; stroke-width: 1; }
polyline.cl-cpi, polyline.cl-eac { stroke: var(--chart-petrol); stroke-width: 2; }
polyline.cl-spi { stroke: var(--chart-amber); stroke-width: 2; }
polyline.cl-low, polyline.cl-high { stroke: var(--chart-steel); stroke-width: 1.5; stroke-dasharray: 2 2; }
.cl-legend .cl-cpi, .cl-legend .cl-eac { color: var(--chart-petrol); }
.cl-legend .cl-spi { color: var(--chart-amber); }
.cl-legend .cl-low, .cl-legend .cl-high { color: var(--chart-steel); }
.cl-form { display: grid; gap: 12px; max-width: 576px; }
.cl-matrix td { text-align: center; }
@media (max-width: 640px) {
  .cl-x li:nth-child(even) { display: none; }
  .cl-plot { height: 144px; }
}
```

Solo variables de `tokens.css` (`--suno-*`, `--chart-*`) y medidas en px, como el bloque `ctl-*`. El contenedor con desplazamiento horizontal de las tablas es `pj-scroll` (no `table-scroll`): usarlo en todas las plantillas de esta tarea y la siguiente. En `server/suno/core/templates/suno/projects/base.html` cambiar `?v=20261124-deuda-v1` por `?v=20261129-closing-v1`.

- [ ] **Step 7: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_views.py suno/projects suno/control`
Expected: PASS (la cabecera cambió: las pruebas de proyectos y control siguen verdes).

- [ ] **Step 8: Commit**

```bash
git add server/config/urls.py server/suno/closing/urls.py server/suno/closing/views.py server/suno/closing/tests/test_views.py server/suno/core/templates/suno/closing server/suno/core/templates/suno/projects/_header.html server/suno/core/templates/suno/projects/base.html server/suno/projects/views.py server/suno/core/static/suno/css/projects.css
git commit -m "feat(closing): project Closings tab: months, snapshot, items, exceptions, close and reopen

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 16: Vista de la organización "Cierres"

**Files:**
- Create: `server/suno/closing/org_urls.py`, `server/suno/closing/org_views.py`, `server/suno/core/templates/suno/closing/org.html`
- Modify: `server/config/urls.py`, `server/suno/core/templates/suno/_sidebar.html`
- Test: `server/suno/closing/tests/test_org_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_org_views.py`:

```python
"""Vista de la organización: obras × meses y "Cerrar seleccionadas" (spec 3.2)."""

from __future__ import annotations

import unittest
from dataclasses import replace
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.core.models import PeriodClose, PeriodStatus, Project
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import entry

from .factories import TODAY, closing_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

URL = "/plataforma/cierres/"


@skip_without_db
class OrgClosingTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.blocked = Project.objects.create(org=self.cw.world.org, name="Obra bloqueada",
                                              created_by=self.cw.world.admin)  # fmt: skip
        entry(replace(self.cw.world, project=self.blocked), day=date(2026, 4, 3),
              description="Pendiente")  # fmt: skip
        self.client.force_login(self.cw.world.supervisor)

    def test_matrix_and_sidebar_link(self) -> None:
        response = self.client.get(URL + "?mes=2026-04")
        self.assertContains(response, ">Cierres</a>", html=False)
        self.assertContains(response, self.cw.project.name)
        self.assertContains(response, "Obra bloqueada")
        self.assertContains(response, "Pendiente")  # el bloqueante del mes elegido
        self.assertContains(response, "May-2025")  # 12 meses hasta abril
        self.assertContains(response, "Abr-2026")

    def test_close_selected_closes_what_passes_and_explains_the_rest(self) -> None:
        response = self.client.post(
            URL + "cerrar/",
            {"mes": "2026-04", "obras": [str(self.cw.project.pk), str(self.blocked.pk)]},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Cerrada")
        self.assertContains(response, "Pendiente")
        self.assertEqual(
            PeriodClose.objects.get(project=self.cw.project, month=date(2026, 4, 1)).status,
            PeriodStatus.CLOSED,
        )
        self.assertFalse(PeriodClose.objects.filter(project=self.blocked,
                                                    status=PeriodStatus.CLOSED).exists())  # fmt: skip

    def test_a_foreign_project_id_is_ignored(self) -> None:
        other = closing_world("Otra")
        response = self.client.post(URL + "cerrar/", {"mes": "2026-04", "obras": [str(other.project.pk)]})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(PeriodClose.objects.exists())

    def test_without_costs_404_and_viewer_cannot_post(self) -> None:
        self.client.force_login(self.cw.world.agent)
        self.assertEqual(self.client.get(URL).status_code, 404)
        self.client.force_login(self.cw.viewer)
        self.assertEqual(self.client.get(URL).status_code, 200)
        response = self.client.post(URL + "cerrar/", {"mes": "2026-04", "obras": [str(self.cw.project.pk)]})
        self.assertContains(response, "No puedes cerrar esta obra.")
        self.assertFalse(PeriodClose.objects.exists())
```

(`entry` escribe en `world.project`; `dataclasses.replace` da el mismo mundo con la otra obra. `FieldWorld` es un `@dataclass`.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_org_views.py`
Expected: FAIL (404).

- [ ] **Step 3: Implementar**

`server/suno/closing/org_urls.py`:

```python
"""Montadas bajo `plataforma/cierres/` (config/urls.py, ⚑D16)."""

from django.urls import path

from . import org_views

app_name = "closing_org"

urlpatterns = [
    path("", org_views.matrix, name="matrix"),
    path("cerrar/", org_views.close_selected, name="close"),
]
```

En `server/config/urls.py`, junto a `plataforma/materiales/`:

```python
    path("plataforma/cierres/", include("suno.closing.org_urls")),
```

`server/suno/closing/org_views.py`:

```python
"""Vista de la organización "Cierres" (costos, pieza 7a, spec 3.2).

La ve quien tiene la sección Costos (si no, 404); las filas son las obras cuyos costos lee. Los
bloqueantes se calculan solo para el mes elegido (`?mes=`, por defecto el último terminado, ⚑D23).
"""

from __future__ import annotations

from datetime import date
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpRequest, HttpResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from suno.core.access import Section
from suno.core.context import RequestContext
from suno.core.policies import can_read_closing
from suno.projects.access import visible_projects
from suno.projects.views import _ctx, _render

from .months import add_months, label, month_start, parse_slug
from .queries import org_matrix
from .services import close_many


def _org_ctx(request: HttpRequest) -> RequestContext:
    ctx = _ctx(request)
    if not ctx.has_section_access(Section.COSTS):
        raise Http404
    return ctx


def _last_finished() -> date:
    return add_months(month_start(timezone.localdate()), -1)


def _chosen(text: str | None) -> date:
    found = parse_slug(text or "")
    last = _last_finished()
    return found if found is not None and found <= last else last


def _uuids(values: list[str]) -> list[UUID]:
    found = []
    for value in values:
        try:
            found.append(UUID(value))
        except ValueError:
            continue
    return found


def _page(request: HttpRequest, ctx: RequestContext, month: date, **more: object) -> HttpResponse:
    until = _chosen(request.GET.get("hasta")) if request.GET.get("hasta") else _last_finished()
    matrix = org_matrix(ctx, until=max(until, month), month=month)
    return _render(
        request,
        ctx,
        "suno/closing/org.html",
        {
            "sidebar_active": "closing",
            "matrix": matrix,
            "month": month,
            "month_label": label(month),
            "month_labels": [label(m) for m in matrix.months],
            **more,
        },
    )


@login_required(login_url="platform_login")
@require_GET
def matrix(request: HttpRequest) -> HttpResponse:
    ctx = _org_ctx(request)
    return _page(request, ctx, _chosen(request.GET.get("mes")))


@login_required(login_url="platform_login")
@require_POST
def close_selected(request: HttpRequest) -> HttpResponse:
    """Cada obra en su propia transacción (⚑D31); el resultado se muestra en la misma página. Los
    identificadores que no son obras visibles con costos legibles se ignoran (IDOR)."""
    ctx = _org_ctx(request)
    month = _chosen(request.POST.get("mes"))
    wanted = _uuids(request.POST.getlist("obras"))
    projects = [
        project
        for project in visible_projects(ctx).filter(pk__in=wanted).order_by("name")
        if can_read_closing(ctx, project)
    ]
    outcomes = close_many(ctx, projects, month)
    return _page(request, ctx, month, outcomes=outcomes)
```

`server/suno/core/templates/suno/closing/org.html` (extiende la misma base que `suno/materials/catalog.html`; copiar su apertura):

```html
<section class="workspace-heading"><div><p class="editorial-label">Costos</p><h1>Cierres</h1></div></section>
<form method="get" class="cl-head">
  <label for="mes">Mes a cerrar</label>
  <select id="mes" name="mes">{% for m, text in month_options %}<option value="{{ m|date:'Y-m' }}"{% if m == month %} selected{% endif %}>{{ text }}</option>{% endfor %}</select>
  <button type="submit" class="button secondary">Ver</button>
</form>
{% if outcomes %}
<section class="cl-panel" aria-labelledby="cl-result" role="status">
  <h2 id="cl-result">Resultado del cierre de {{ month_label }}</h2>
  <ul>{% for o in outcomes %}<li><strong>{{ o.project.name }}</strong>: {% if o.closed %}Cerrada (versión {{ o.snapshot.version }}){% else %}{{ o.errors|join:" " }}{% endif %}</li>{% endfor %}</ul>
</section>
{% endif %}
<form method="post" action="{% url 'closing_org:close' %}">{% csrf_token %}
  <input type="hidden" name="mes" value="{{ month|date:'Y-m' }}">
  <div class="pj-scroll"><table class="cl-table cl-matrix">
    <thead><tr><th scope="col">Obra</th>{% for text in month_labels %}<th scope="col">{{ text }}</th>{% endfor %}<th scope="col">{{ month_label }}</th></tr></thead>
    <tbody>{% for row in matrix.rows %}
      <tr>
        <th scope="row"><a href="{% url 'closing:list' row.project.pk %}">{{ row.project.name }}</a></th>
        {% for m, status in row.cells %}<td><span class="cl-status cl-{{ status }}" title="{{ status }}">{% if status == "closed" %}Cerrado{% elif status == "reopened" %}Reabierto{% else %}Abierto{% endif %}</span></td>{% endfor %}
        <td>{% if row.blocked %}<details><summary>{{ row.check.blocking|length }} bloqueante{{ row.check.blocking|length|pluralize }}</summary>{% with check=row.check %}{% include "suno/closing/_checks.html" %}{% endwith %}</details>
            {% elif row.can_close %}<label><input type="checkbox" name="obras" value="{{ row.project.pk }}"> Cerrar</label>{% else %}Lista{% endif %}</td>
      </tr>{% empty %}<tr><td colspan="14">No hay obras con costos que puedas ver.</td></tr>{% endfor %}</tbody>
  </table></div>
  <button type="submit" class="button">Cerrar seleccionadas</button>
</form>
```

Sin JavaScript (ADR-0020): el mes se cambia con el botón "Ver". En `_page`, agregar `"month_options": [(m, label(m)) for m in reversed(matrix.months)]`. Una obra que ya tiene el mes cerrado no está "bloqueada" pero tampoco se puede cerrar otra vez: en la última celda, si `dict(row.cells)[month] == "closed"` mostrar "Cerrado"; para eso `MatrixRow` gana la propiedad

```python
    @property
    def month_closed(self) -> bool:
        return dict(self.cells).get(self.check.month) == PeriodStatus.CLOSED
```

(en `queries.py`, Task 12) y la plantilla pregunta primero `{% if row.month_closed %}Cerrado{% elif row.blocked %}…`.

En `server/suno/core/templates/suno/_sidebar.html`, después de la línea de Materiales (⚑D17):

```html
        {% if navigation.COSTS %}<a {% if active == "closing" %}class="active" {% endif %}href="{% url 'closing_org:matrix' %}"><svg class="ui-icon" aria-hidden="true"><use href="{{ suno_icons }}#report"></use></svg> Cierres</a>{% endif %}
```

(La barra lateral lee `active`, que `suno/projects/base.html` toma de `sidebar_active`; por eso `_page` pasa `"sidebar_active": "closing"`.)

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_org_views.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/config/urls.py server/suno/closing/org_urls.py server/suno/closing/org_views.py server/suno/closing/queries.py server/suno/closing/tests/test_org_views.py server/suno/core/templates/suno/closing/org.html server/suno/core/templates/suno/_sidebar.html
git commit -m "feat(closing): organization Closings view with close-selected

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 17: Pantallas existentes: libro, formularios, aprobaciones y Control

**Files:**
- Modify: `server/suno/costs/ledger.py` (`LedgerFilters.late`, `LedgerLine.document_date`), `server/suno/core/templates/suno/costs/list.html`, `server/suno/costs/views.py` (formulario e importación: meses cerrados; detalle: aviso), `server/suno/core/templates/suno/costs/form.html`, `server/suno/core/templates/suno/costs/import.html`, `server/suno/core/templates/suno/costs/detail.html`
- Modify: `server/suno/contracts/views.py` + `server/suno/core/templates/suno/contracts/certificate_detail.html`
- Modify: `server/suno/materials/views_purchases.py`, `views_cuts.py`, `views_adjustments.py` + `server/suno/core/templates/suno/materials/_decide.html`
- Modify: `server/suno/labor/views_timesheets.py` + `server/suno/core/templates/suno/labor/timesheet_detail.html`
- Modify: `server/suno/control/views.py` + `server/suno/core/templates/suno/control/_cost_metrics.html`
- Create: `server/suno/core/templates/suno/closing/_late_notice.html`
- Test: `server/suno/closing/tests/test_screens.py`

Vistas de detalle con botón de aprobar: `costs/views.py:detail`, `contracts/views.py:certificate_detail`, `materials/views_purchases.py`, `views_cuts.py`, `views_adjustments.py` (detalles de compra, corte y ajuste) y `labor/views_timesheets.py:timesheet_detail`.

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/closing/tests/test_screens.py`:

```python
"""El cierre en las pantallas que ya existían (spec 3.3)."""

from __future__ import annotations

import unittest
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs import services as cost_services
from suno.costs.tests.factories import entry, support_blob

from .factories import MARCH, TODAY, closing_world, mark_closed, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

NOTICE = "El mes Mar-2026 está cerrado; este movimiento quedará con fecha 01/04/2026."


@skip_without_db
class ExistingScreensTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.project = self.cw.project
        self.costs = f"/plataforma/proyectos/{self.project.pk}/costos/"
        mark_closed(self.cw.world, MARCH)
        self.client.force_login(self.cw.world.supervisor)

    def late_draft(self) -> object:
        return entry(self.cw.world, amount="80000.00", day=date(2026, 3, 20),
                     attachment=support_blob(), created_by=self.cw.contributor,
                     description="Factura tardía")  # fmt: skip

    def test_cost_detail_warns_before_approving(self) -> None:
        draft = self.late_draft()
        self.assertContains(self.client.get(f"{self.costs}{draft.pk}/"), NOTICE)

    def test_ledger_shows_the_document_date_and_filters_late_ones(self) -> None:
        draft = self.late_draft()
        cost_services.approve(self.cw.ctx(self.cw.world.supervisor), self.project, draft.pk)
        self.cw.cost("1000.00", date(2026, 4, 10), description="A tiempo")
        response = self.client.get(self.costs)
        self.assertContains(response, "Fecha documento")
        self.assertContains(response, "20/03/2026")
        self.assertContains(response, "tardío")
        response = self.client.get(self.costs + "?tardios=1")
        self.assertContains(response, "Factura tardía")
        self.assertNotContains(response, "A tiempo")

    def test_the_form_lists_the_closed_months(self) -> None:
        response = self.client.get(self.costs + "nuevo/")
        self.assertContains(response, "Meses cerrados: Mar-2026")

    def test_control_shows_the_range_and_the_official_link(self) -> None:
        stored_snapshot(self.cw, MARCH, project_flow("900000.00", "600000.00"))
        self.cw.cost("600000.00", date(2026, 3, 12))
        url = f"/plataforma/proyectos/{self.project.pk}/control/?corte=2026-03-31"
        response = self.client.get(url)
        self.assertContains(response, "EAC por CPI y SPI")
        self.assertContains(response, "Foto oficial de Mar-2026")
        response = self.client.get(url.replace("2026-03-31", "2026-04-20"))
        self.assertNotContains(response, "Foto oficial")
```

Más una prueba por cada aprobación de documento, en el archivo de pruebas de vistas de cada módulo (junto a las que ya abren el detalle): `suno/contracts/tests/test_views.py` (acta con `date` en marzo, estado por aprobar), `suno/materials/tests/test_views_purchases.py`, `test_views_cuts.py`, `test_views_adjustments.py` y `suno/labor/tests/test_views.py` (tareo de marzo enviado). Cada una: `mark_closed(world, MARCH)`; abrir el detalle con un usuario que aprueba; `assertContains(response, "El mes Mar-2026 está cerrado")`. Para el tareo, `mark_closed` va con `labor_world()` (es un `FieldWorld`). Copiar el `setUp` de la clase vecina del mismo archivo y usar las fábricas de la Task 5 (`make_certificate`, `draft_purchase`, `bare_cut`, `bare_timesheet`).

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_screens.py`
Expected: FAIL (no aparece el aviso ni la columna).

- [ ] **Step 3: Aviso compartido**

`server/suno/core/templates/suno/closing/_late_notice.html`:

```html
{% if late_notice %}<p class="cl-warn" role="note">{{ late_notice }}</p>{% endif %}
```

Cada vista de detalle con botón de aprobar agrega al contexto, solo si quien mira puede aprobar y el documento está por aprobar:

```python
from suno.closing.dates import late_notice
...
        "late_notice": late_notice(ctx, project, <fecha del documento>) if <puede aprobar y está pendiente> else "",
```

con la fecha que cada aprobación escribe en `incurred_on`: gasto `entry.incurred_on`; acta `certificate.period_end` (`contracts/certificates.py`); compra `purchase.purchased_on`; corte `cut.period_end`; ajuste `adjustment.counted_on`; tareo `sheet.ends_on` (`labor/approval.py`). La plantilla incluye `{% include "suno/closing/_late_notice.html" %}` encima del formulario de aprobar (en materiales, dentro de `_decide.html`, que comparten los tres documentos).

- [ ] **Step 4: Libro**

En `server/suno/costs/ledger.py`:

```python
# LedgerFilters
    late: bool = False
# from_query
            late=query.get("tardios") == "1",
# query
            "tardios": "1" if self.late else "",
# LedgerLine
    #: Fecha del documento cuando difiere de la aplicada (pieza 7a): un movimiento tardío.
    document_date: date | None = None
# _entry_line
        document_date=entry.document_date,
```

En `manual_entries`, después del filtro de estado: `if filters.late: entries = entries.filter(document_date__isnull=False)`. Con `late`, los automáticos no se listan: en `shows_automatic` agregar `and not self.late`.

En `suno/costs/list.html`: una columna "Fecha documento" después de la fecha (`{{ line.document_date|date:"d/m/Y"|default:"" }}` y, si hay, `<span class="cl-tag">tardío</span>`), y en el formulario de filtros una casilla `<label><input type="checkbox" name="tardios" value="1"{% if filters.late %} checked{% endif %}> Solo tardíos</label>`. Ajustar el `colspan` de la fila vacía.

- [ ] **Step 5: Formulario e importación**

En `costs/views.py:_entry_form` agregar `"closed_months": closed_labels(ctx, project)`; en `form.html`, bajo el campo de fecha:

```html
{% if closed_months %}<p class="field-help">Meses cerrados: {{ closed_months|join:", " }}. Al aprobar, un gasto con fecha en un mes cerrado queda con fecha del primer día del mes abierto siguiente.</p>{% endif %}
```

En la vista previa de la importación (`import.html`), por fila: si `late_notice(ctx, project, row.incurred_on)` no está vacío, mostrar `<span class="cl-tag">mes cerrado</span>` en la celda de la fecha (calcular en la vista con `closed_months(ctx, project, since=min_fecha)` una sola vez y `shift` por fila, no una consulta por fila).

- [ ] **Step 6: Control**

En `control/views.py:dashboard`, si `costs and result`:

```python
from suno.closing.queries import live_range, official_link
...
        "estimates": live_range(ctx, project, result) if costs and result else None,
        "official": official_link(ctx, project, options.cut) if costs else None,
```

En `_cost_metrics.html`, la tarjeta "Estimado al terminar (EAC)" se cambia por el rango:

```html
  <article class="bg-money"><span>Estimado al terminar (EAC)</span>{% if estimates and estimates.low is not None %}<strong>{{ estimates.low|money }} – {{ estimates.high|money }}</strong><small>{% if estimates.indicative %}indicativo · {% endif %}4 métodos, abajo</small>{% else %}<strong{% if c.over_budget %} class="ctl-over"{% endif %}>{% if c.eac is not None %}{{ c.eac|money }}{% else %}—{% endif %}</strong><small>VAC {% if c.vac is not None %}{{ c.vac|money }}{% else %}—{% endif %}</small>{% endif %}</article>
```

y debajo de las tarjetas (en `dashboard.html`, dentro del bloque de costos) el detalle por método y el enlace:

```html
{% if estimates %}{% with estimates=estimates.estimates indicative=estimates.indicative %}{% include "suno/closing/_range.html" %}{% endwith %}{% endif %}
{% if official %}<p class="cl-note">Foto oficial de {{ official.0 }}: <a href="{{ official.1 }}">ver el cierre</a>. Lo de esta página es el cálculo vivo.</p>{% endif %}
```

`_range.html` espera filas con `name`, `method`, `eac`, `vac`, `lowest`, `highest`, `over_budget`: `Estimate` (Task 7) tiene todo menos `name`; agregarle la propiedad

```python
    @property
    def name(self) -> str:
        return METHOD_LABELS[self.method]
```

- [ ] **Step 7: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing suno/costs suno/contracts suno/materials suno/labor suno/control`
Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add server/suno/costs server/suno/contracts server/suno/materials server/suno/labor server/suno/control server/suno/closing server/suno/core/templates
git commit -m "feat(closing): late notices, ledger document date, closed months in forms and EAC range in Control

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 18: Pruebas de carga

**Files:**
- Modify: `server/suno/control/tests/test_performance.py` (`build_large_project` con el tamaño del presupuesto como parámetro)
- Create: `server/suno/closing/tests/test_performance.py`

Umbrales (⚑D33): la foto de una obra con 5000 ítems en menos de 3 s (6 s con `CI=true`); la página "Cierres" con 24 meses en menos de 1 s (2 s con `CI=true`); la mejor de 3 mediciones tras una de calentamiento, como `ControlLoadTests`.

- [ ] **Step 1: Hacer el presupuesto de carga configurable**

En `server/suno/control/tests/test_performance.py`, la firma pasa a

```python
def build_large_project(
    world: FieldWorld, *, chapters: int = CHAPTERS, items_per_chapter: int = ITEMS_PER_CHAPTER
) -> None:
```

y dentro se usan `chapters`/`items_per_chapter` donde hoy dice `CHAPTERS`/`ITEMS_PER_CHAPTER` (la variable local `chapters` que guarda los capítulos creados se renombra `chapter_rows` para no chocar). Con los valores por defecto los datos del control no cambian.

Run: `bash infra/scripts/test_docker.sh suno/control/tests/test_performance.py`
Expected: PASS (igual que antes).

- [ ] **Step 2: Escribir las pruebas de carga**

`server/suno/closing/tests/test_performance.py`:

```python
"""Carga del cierre (costos, pieza 7a, spec 4)."""

from __future__ import annotations

import os
import time
import unittest
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.closing import services
from suno.closing.months import add_months
from suno.control.tests.test_performance import build_large_project
from suno.core.access import SectionRole
from suno.core.models import BudgetItem
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import grant_costs
from suno.projects.tests.factories import FieldWorld, make_field_world

from .factories import ClosingWorld, closing_world, project_flow, stored_snapshot

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

CI = os.environ.get("CI") == "true"
SNAPSHOT_LIMIT = 6.0 if CI else 3.0
PAGE_LIMIT = 2.0 if CI else 1.0
MEASUREMENTS = 3


@skip_without_db
class SnapshotLoadTests(TestCase):
    world: FieldWorld

    @classmethod
    def setUpTestData(cls) -> None:
        cls.world = make_field_world("Carga del cierre")
        build_large_project(cls.world, chapters=50, items_per_chapter=100)
        grant_costs(cls.world, cls.world.supervisor, SectionRole.REVIEWER)

    def test_closing_a_month_of_a_5000_item_project(self) -> None:
        self.assertEqual(
            BudgetItem.objects.filter(budget__project=self.world.project).count(), 50 + 5000
        )
        ctx = self.world.ctx(self.world.supervisor)
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 1, 15)):
            started = time.perf_counter()
            snapshot = services.close_period(ctx, self.world.project, date(2025, 12, 1))
            took = time.perf_counter() - started
        self.assertEqual(len(snapshot.data["items"]), 5000)
        self.assertLess(took, SNAPSHOT_LIMIT, f"la foto tardó {took:.3f} s")


@skip_without_db
class MonthPageLoadTests(TestCase):
    cw: ClosingWorld

    @classmethod
    def setUpTestData(cls) -> None:
        cls.cw = closing_world()
        first = date(2024, 5, 1)
        for n in range(24):
            stored_snapshot(cls.cw, add_months(first, n), project_flow("100.00", "90.00"))

    def test_the_closings_page_with_24_months(self) -> None:
        self.client.force_login(self.cw.world.supervisor)
        url = f"/plataforma/proyectos/{self.cw.project.pk}/cierres/"
        with mock.patch("django.utils.timezone.localdate", return_value=date(2026, 5, 15)):
            self.assertEqual(self.client.get(url).status_code, 200)  # calienta
            timings = []
            for _ in range(MEASUREMENTS):
                started = time.perf_counter()
                response = self.client.get(url)
                timings.append(time.perf_counter() - started)
                self.assertContains(response, "Abr-2026")
                self.assertContains(response, "May-2024")
        best = min(timings)
        self.assertLess(best, PAGE_LIMIT, f"la página tardó {best:.3f} s (mejor de {timings})")
```

La foto de diciembre de 2025 incluye los registros validados de la obra de carga con fecha hasta ese mes; los que tienen fecha posterior quedan fuera por el corte. Con todos los registros aprobados y sin movimientos en borrador no hay bloqueantes.

- [ ] **Step 3: Correr**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_performance.py`
Expected: PASS. Si la foto supera el umbral, perfilar antes de subirlo (`python -m cProfile` dentro del contenedor con `--cmd`): lo probable es una consulta por ítem en `snapshot_data` o en `check_close`; corregirla con `values()`/`in_bulk`, no subiendo el límite.

- [ ] **Step 4: Commit**

```bash
git add server/suno/control/tests/test_performance.py server/suno/closing/tests/test_performance.py
git commit -m "test(closing): load tests for a 5000-item snapshot and a 24-month page

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 19: Cierre de la pieza: suite, revisión visual, documentación y bitácora

**Files:**
- Create: `docs/adr/0042-cierre-mensual-por-obra.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/componentes.md`, `docs/arquitectura/modelo-datos-costos.md`, `docs/arquitectura/flujos.md`
- Modify: `plans/suno-progreso.md`, `plans/2026-11-29-costos-pieza7a-cierre-design.md` (anexo de decisiones)

- [ ] **Step 1: Suite completa y compuertas**

```bash
bash infra/scripts/test_docker.sh
bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ."
bash infra/scripts/test_docker.sh --cmd "mypy ."
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
bash infra/scripts/test_docker.sh --cmd "bandit -c pyproject.toml -r suno"
```

Expected: todo verde; la suite tarda ~10 min. La cobertura no baja respecto de `master` (comparar el total que imprime la suite con el de la última corrida de `master` en CI).

- [ ] **Step 2: Migración hacia atrás y adelante**

```bash
bash infra/scripts/test_docker.sh --cmd "python manage.py migrate core 0032_frozen_document_labels && python manage.py migrate core 0033_closing"
```

Expected: sin errores (el `RunSQL` del disparador tiene su `reverse_sql`).

- [ ] **Step 3: Guardia de nombres**

El mismo chequeo que corre la CI (`.github/workflows/backend.yml`, paso "Nombres"), sobre el worktree:

```bash
GIT_DIR=/g/worktrees/wt-server-cierre python -m unittest infra/scripts/tests/test_check_naming.py
GIT_DIR=/g/worktrees/wt-server-cierre python infra/scripts/check_naming.py concept
```

Expected: sin hallazgos.

- [ ] **Step 4: Revisión visual a 1440 y 390 px**

Levantar la app contra el Postgres de pruebas (sigue vivo hasta `--down`), sembrar y abrir, como en la pieza 6d:

```bash
bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); user = AppUser.objects.create_user(username='admin-demo', email='admin-demo@example.com', password='Revision-visual-2026', org=org); Membership.objects.create(org=org, user=user, role=Role.ADMIN)\" && python manage.py seed_control_demo"
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-closing-web --network suno-test -p 8000:8000   -v "$(cd server && pwd -W):/app" -v suno-test-venv:/venv -w /app   -e POSTGRES_HOST=suno-test-db -e POSTGRES_PASSWORD=test -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin"   python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo` y capturar con Playwright (o Edge headless) a 1440 px y a 390 px (a 390 px dentro de un iframe si el navegador no baja de 496 px). La semilla no cambia (⚑D26): los meses se cierran desde la interfaz.

Con la semilla, cerrar un mes desde la interfaz (pestaña Cierres → "Cerrar…"), reabrirlo con un MANAGER y volver a cerrarlo, para tener versiones 1 y 2. Mirar a 1440 px y a 390 px:

1. Cierres de la obra (tabla de meses y las dos gráficas).
2. Detalle del mes (indicadores, los cuatro EAC, capítulos).
3. Ítems del mes (paginación).
4. Excepciones (las tres secciones; al menos un tardío aprobado después del cierre).
5. Cerrar con bloqueantes y sin bloqueantes; Reabrir con el error del motivo vacío.
6. Cierres de la organización (matriz de 12 meses, detalle de bloqueantes, resultado de "Cerrar seleccionadas").
7. Pantallas tocadas: libro con "Fecha documento" y filtro "Solo tardíos"; formulario de gasto con meses cerrados; aviso en el detalle de un gasto, un acta, una compra y un tareo; Control con el rango y el enlace a la foto oficial.

Criterios: nada se sale del ancho a 390 px (las tablas se desplazan dentro de `pj-scroll`); las gráficas se leen (etiquetas del eje x sin encimarse; a 390 px se ocultan las pares); los avisos no tapan botones; foco visible en los controles del formulario. Corregir lo que se vea mal en `projects.css` o en la plantilla y volver a mirar. Al terminar: `docker rm -f suno-closing-web` y `bash infra/scripts/test_docker.sh --down`.

- [ ] **Step 5: ADR-0042**

`docs/adr/0042-cierre-mensual-por-obra.md`, con el formato de los ADR vecinos (Estado, Contexto, Decisión, Consecuencias, Alternativas, Fuentes):

- **Decisión:** cierre mensual por obra (no por organización); un mes cerrado no recibe movimientos: lo que llega con fecha de un mes cerrado se aplica el primer día del mes abierto siguiente y conserva la fecha del documento (`document_date`); la foto del cierre es una fila inmutable (disparador en la BD), versionada al reabrir, con la versión del cálculo (`calc_version`) y su huella; el EAC se muestra por cuatro métodos (CPI, CPI×SPI, presupuesto restante, tendencia de 3 meses) como rango, no como un número.
- **Consecuencias:** los costos automáticos (equipos propios, transporte) no se corren y se informan como excepción; las cantidades de campo no se bloquean (el EV validado tarde se informa); reabrir pide MANAGER y motivo; los escritores del libro toman el bloqueo de la obra (ADR-0035) y la guardia es parte del contrato de cada camino (prueba de registro con `ast`).
- **Alternativas descartadas:** bloquear los movimientos de meses cerrados (rechazo duro), recalcular las fotos al leer, un solo EAC, cierre por organización, estado "en revisión".
- **Fuentes** (la spec remite aquí, sección "Contexto"): cómo cierran el periodo Vista (Trimble Viewpoint), CMiC, Primavera P6 (periodos financieros y "store period performance"), Deltek Cobra y Procore; la guía de EVM de PMI (Practice Standard for Earned Value Management); EIA-748 con las guías 27 (EAC) y 30 (cambios retroactivos); la tarjeta EVMS del DOE; y GAO-09-3SP (Cost Estimating and Assessment Guide, EAC por varios métodos). Cada una con su enlace a la página oficial consultada al escribir el ADR.

Agregar su fila a `docs/adr/README.md` (el índice que hoy termina en 0041).

- [ ] **Step 6: `docs/arquitectura`**

- `componentes.md`: nodo `closing` en el diagrama de componentes del servidor (depende de `control`, `costs`, `contracts`, `materials`, `labor`; lo usan `costs`, `control` y las vistas) y la fila "7a — Cierre mensual y EAC" en la tabla de piezas.
- `modelo-datos-costos.md`: `PERIOD_CLOSE` y `PERIOD_SNAPSHOT` en el `erDiagram` (relaciones con `PROJECT`, `APP_USER`, `BUDGET_VERSION`) y `COST_ENTRY.document_date`; invariantes: un `PeriodClose` por obra y mes; una sola foto vigente por mes; la foto no se edita (solo se marca reemplazada una vez); `document_date < incurred_on` cuando existe.
- `flujos.md`: secuencia "Cerrar un mes" (validar → bloqueo de la obra → foto → mes cerrado → auditoría) y "Aprobar con fecha de un mes cerrado" (bloqueo de la obra → guardia → fecha corrida → `document_date`).

- [ ] **Step 7: Issues `known-issue` para cada limitación**

Una por limitación, con la etiqueta `known-issue` y el enlace al ADR-0042 (sin `@` a nadie):

```bash
gh issue create --label known-issue --title "Cierre: los costos automáticos de un mes cerrado no se corren" --body "..."
gh issue create --label known-issue --title "Cierre: las cantidades de campo no se bloquean; el EV validado tarde solo se informa" --body "..."
gh issue create --label known-issue --title "Cierre: no hay estado 'en revisión' ni cierre definitivo" --body "..."
gh issue create --label known-issue --title "Cierre: sin flujo de caja proyectado (pieza 7b)" --body "..."
gh issue create --label known-issue --title "Cierre: la vista de la organización calcula bloqueantes solo del mes elegido" --body "..."
gh issue create --label known-issue --title "Cierre: sin ETC manual ni EAC ponderado" --body "..."
```

Cada cuerpo: qué pasa, por qué se dejó así (la decisión ⚑ del plan o el "Fuera de alcance" de la spec), cómo se nota en la app y qué haría falta para resolverlo. Anotar los números en la bitácora.

- [ ] **Step 8: Bitácora y anexo de decisiones**

- `plans/suno-progreso.md`: entrada de la pieza 7a con la fecha, lo entregado (tareas 0–18), las cifras de carga medidas, la revisión visual, los issues creados y lo que queda (7b).
- `plans/2026-11-29-costos-pieza7a-cierre-design.md`: sección final "Decisiones del plan" con las ⚑ D1–D33 tal como quedaron (una línea cada una), para que la spec y el código digan lo mismo.

- [ ] **Step 9: Commit**

```bash
git add docs plans
git commit -m "docs: ADR-0042, architecture and progress log for piece 7a (monthly close and EAC)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Sin `push`: la integración la decide quien revisa la rama.
