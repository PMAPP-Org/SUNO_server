# Costos — Pieza 7b (flujo de caja proyectado por obra): plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mostrar por obra los pagos esperados (lo causado más "Días de pago", anticipos, devolución de retenciones y el costo por ejecutar repartido con el cronograma vigente) en una pestaña "Flujo de caja" con cinco indicadores, una gráfica, una tabla mensual y Excel, y guardar esa proyección en la foto de cada cierre para compararla después.

**Architecture:** Un solo cambio de esquema: `Organization.payment_days` (migración `0034`), editable en una página nueva "Organización" con auditoría. Un paquete nuevo `server/suno/cashflow/` con el cálculo puro (`calc.py`), el cargador (`loader.py`, que reutiliza `control.loader.load_control_input` y `control.earned_value.compute`), la gráfica pura (`chart.py`), el Excel (`export.py`) y la web (`views.py`, `urls.py`). El valor planeado restante sale de un segundo `compute` del mismo `ControlInput` con las fechas actuales de las tareas (`TaskWindow` gana `current_start`/`current_finish`). El cierre de la 7a guarda la clave `cashflow` en la foto (`CALC_VERSION = "7b.1"`) calculada con el mismo `ControlInput` que ya carga.

**Tech Stack:** Django 5.2, PostgreSQL 16, plantillas de Django con CSS propio y sin JavaScript (ADR-0020), `unittest`/`django.test` corridos en Docker. Sin API Ninja nueva: la pieza es solo web, como 7a.

**Spec:** `plans/2026-12-05-costos-pieza7b-flujo-design.md` (aprobada el 2026-12-05). Plan de referencia de formato: `plans/2026-11-29-costos-pieza7a-cierre-plan.md`.

**Rama y worktree:** `feat/costos-flujo` en `C:\Users\gabri\APP\wt-server-flujo` (base `master` en `4db9e52`, v0.22.0; spec en `6ade34f`). Todos los comandos se corren desde la raíz de ese worktree. Sin push: el push y la PR los hace el controlador.

---

## Decisiones ⚑ para revisar

La spec fija qué se hace; estas decisiones fijan cómo, donde la spec no lo dice. Cada una lleva la recomendación (lo que el plan implementa) y la alternativa. En el cuerpo del plan aparecen como ⚑D1…⚑D21.

| # | Tema | Recomendación (lo que hace el plan) | Alternativa |
|---|---|---|---|
| D1 | Dónde vive el código | Paquete `server/suno/cashflow/` sin `apps.py` (como `closing`): `calc.py` (puro), `loader.py`, `chart.py` (puro), `export.py`, `views.py`, `urls.py`; plantillas en `core/templates/suno/cashflow/`. | Meterlo en `closing/`. |
| D2 | Dónde se edita "Días de pago" | No existe hoy una "configuración de la organización": se crea una página mínima **"Organización"** en `plataforma/organizacion/` (`organization:settings`, `core/organization_views.py`), con enlace en la barra lateral (icono `settings`), que extiende `suno/access/base.html`. Un solo campo. | Un panel dentro de "Usuarios y accesos" (`access_control:matrix`), o solo el Admin de Django (sin auditoría de negocio). |
| D3 | Quién edita "Días de pago" | Política nueva `can_manage_organization(ctx, org_id)` = `Section.USERS_ACCESS` + `Capability.MANAGE_ACCESS` (rol `ACCESS_ADMIN`, que `LEGACY_GRANTS` da al Propietario y a la Administración), como `can_manage_personal_data` ("solo administración"). La matriz de `core/access.py` **no cambia**. | Por rol de membresía `ADMIN_ROLES` (OWNER, ADMIN), como `can_manage_device`. |
| D4 | Escritura de `Organization` | Helper `lock_organization(ctx)` en `core/scoping.py` (cuarta excepción documentada junto a `get_organization`: `select_for_update` por `pk=ctx.org_id`), para que la auditoría lleve el valor anterior exacto. Sin cambio no se escribe ni se audita. En el Admin el campo queda de solo lectura (solo cambia por la página auditada). | `update()` sin bloqueo; o dejarlo editable en el Admin. |
| D5 | Migración | `0034_organization_payment_days`, generada; `PositiveSmallIntegerField(default=30)` y `CheckConstraint` `organization_payment_days_max` (`payment_days <= 180`). Se permite 0 (pago de contado). | Mínimo 1 día. |
| D6 | PV restante con fechas actuales | `TaskWindow` gana `current_start`/`current_finish` (opcionales, el cargador ya lee `start`/`finish` y hoy los descarta cuando hay línea base). `cashflow.loader.current_schedule` copia el `ControlInput` con esas fechas y sin costos; un segundo `earned_value.compute` (periodo mensual, corte hoy) da las filas; se toman las de `period.measured == False` (incluida la de "tras el corte" del mes en curso). | Un cargador aparte con fechas actuales (nueve consultas más), o un reparto propio en `cashflow` copiando `_Spread`. |
| D7 | Rango imposible en el cronograma actual | Un `PeriodRangeError` del segundo `compute` se trata como "sin cronograma" (aviso de la spec 2.3): nunca bloquea la página ni el cierre. Si falla el del EAC (fechas base), la página muestra `range_message`, como el Control. | Mostrar error también en el primer caso. |
| D8 | Actas de destajo | La regla del acta va primero: un acta de destajo (sus movimientos son `kind=labor`) se paga por su **neto** a `+D`, no el mismo día. "Mismo día" es solo para movimientos `payroll`/`labor` sin acta (tareo y nómina). | Destajo el mismo día. |
| D9 | Fuente de las actas | **Cambio del usuario del 2026-12-09:** cada acta paga `net + deductions` (bruto − amortización − retención de garantía; las retenciones de impuestos se dan por pagadas con el neto), y su anulación resta lo mismo. Tabla `ContractCertificate` (aprobadas y anuladas) con dos anotaciones sobre `cost_entries`: fecha = la de sus movimientos originales (`Min(incurred_on)`; respeta la fecha corrida por la guardia de la 7a) o, sin movimientos, `period_end`; reversa = la fecha de sus movimientos de reverso o, sin ellos, `voided_at` local. Así una liquidación sin cantidades (neto = devolución de retención) también cuenta. Los saldos de 2.2 suman las actas vigentes al corte. | Derivar todo de los movimientos del libro (pierde la liquidación sin cantidades). |
| D10 | Corte en el pasado (foto del cierre) | Todo se filtra al corte: libro por `incurred_on`, actas por su fecha de libro y de anulación, contratos por `approved_at` local (y los anulados, por la fecha local de `closed_at`: hasta el corte devuelven el anticipo ese día, después del corte cuentan como aprobados; revisión de código, M1). Las fechas "actuales" del cronograma son las de hoy (no hay historia de fechas). El fin del contrato (`ends_on`) es el vigente al calcular, no el de la fecha del corte (un otrosí que lo cambia no guarda historia), así que la foto de un mes proyecta la devolución de la retención con la fecha de fin que tenga el contrato al cerrar (revisión de código, M2). | — |
| D11 | AC del ETC | ETC = EAC − **AC directo**, como el EAC de la 7a. Los indirectos (administración) aprobados se pagan como causados, pero su futuro no se proyecta. Issue `known-issue`. | Proyectar la administración con su razón del AIU. |
| D12 | Materiales de bodega (**cambiada por el usuario el 2026-12-06**) | Se pagan al comprar: `cashflow.loader` lee `MaterialPurchase` de la obra con `kind=warehouse` en estado aprobado o anulado; cada una paga su `total` en `purchased_on + D` y, si se anuló, resta el total en la fecha local de `voided_at` `+ D` (como una reversa). Los movimientos del libro con `consumption_cut` o `inventory_adjustment` (y sus reversas) no generan pago. Las compras directas siguen como cualquier movimiento del libro (una sola vez). Cuadre: Σ pagos = EAC − consumos de bodega + compras a bodega. Issue `known-issue`: el ETC no descuenta el inventario en bodega. | (La recomendación original: pagar cortes y ajustes en su fecha `+D`, sin leer las compras a bodega.) |
| D13 | Reparto del ETC | Proporcional al PV restante de cada mes desde el mes en curso, a centavos. **Cambiada por el usuario el 2026-12-09:** cada mes se corre con "pago repartido en el mes" (`calc.shift_by_days`: cada día del mes, el en curso desde mañana, se paga en su fecha `+D` y el valor se reparte por días entre los meses de destino), en vez de moverlo entero a `fin de mes + D`; en ambos repartos cada parte se trunca a centavos y el residuo va al mes de mayor peso (M5, nunca negativo). El aviso "sin cronograma" sale solo si hay algo por repartir (> 0); ese monto va al mes siguiente al actual sin sumar `D` (texto literal de la spec). | Sumar `D` también en ese caso. |
| D14 | Bordes de los indicadores | (1) "Resto de este mes" = pagos del mes en curso con fecha > hoy más la parte del ETC que cae en el mes en curso, más la retención por devolver que vence en el mes en curso aunque su fecha sea hoy (con D = 0 y el contrato terminado: sigue pendiente; revisión de código, M3). (2) "Por pagar" = causados y actas con fecha > hoy (sin anticipos, retenciones ni ETC), con piso 0; si hay reversas por pagar, la tarjeta dice cuánto descuenta (`Indicators.payable_reversals`; revisión de código, M4). (3) Mes pico: meses posteriores al mes en curso con total > 0; empate → el primero; sin ninguno → "—". (4) Contratos: los que tienen saldo distinto de cero en cada concepto. | Contar el mes en curso en el mes pico. |
| D15 | Desviación (indicador 5) | Suma de los totales de los tres meses L+1..L+3 (L = último mes cerrado) en la foto vigente de L contra los mismos meses de hoy; valor = hoy − foto; % = valor ÷ foto con `control.indices.share_of` (un decimal; vacío si la foto da ≤ 0). | Desviación mes a mes. |
| D16 | Foto del cierre | `closing.snapshot.snapshot_data(..., cashflow=...)` guarda la clave dentro de `data` (entra en la huella); `CALC_VERSION = "7b.1"`. `close_period` reutiliza el `ControlInput` y el `ControlResult` que ya calcula (sin segunda carga del control). Forma: `{"payment_days", "cut", "etc", "months": [{"month", "caused", "advances", "retentions", "future", "total"}], "indicators": {...}}`, decimales como texto. | Agregar la clave en `services` fuera de `snapshot_data`. |
| D17 | URLs y plantillas | Obra: `plataforma/proyectos/<id>/flujo/` (`cashflow:dashboard`) y `…/flujo/flujo.xlsx` (`cashflow:xlsx`); plantillas `suno/cashflow/dashboard.html` y `_chart.html`. Organización: `plataforma/organizacion/` (`organization:settings`), plantilla `suno/organization/settings.html`. CSS `cf-*` en `projects.css` (`?v=20261205-cashflow-v1`). | `…/flujo-de-caja/`. |
| D18 | Permisos y pestaña | Ver: `can_read_costs`; exportar: `can_export_costs` (sin políticas nuevas de flujo). La pestaña usa la clave `can_view_costs` que ya existe en `_project_context`, después de "Cierres". | Políticas propias `can_read_cashflow`/`can_export_cashflow`. |
| D19 | Gráfica | SVG sin JS, como la evolución de 7a: barras = total del mes (eje izquierdo), línea = acumulado (su propio eje, rótulo a la derecha), línea vertical punteada en el mes en curso; un total negativo se pinta en el piso (la tabla lleva el valor). Con más de 12 meses se ocultan las etiquetas pares del eje x. | Dos gráficas apiladas (como ⚑D20 de la 7a). |
| D20 | Excel y auditoría | Hojas "Flujo" (la tabla, con estado pasado/en curso/futuro) e "Indicadores"; `flujo-<código u obra>-AAAA-MM-DD.xlsx`. Auditoría `cashflow.exported` (`target project:<id>`, `cut`, `payment_days`) y `org.payment_days_changed` (`target organization:<id>`, `before`, `after`). | — |
| D21 | Umbral de carga | La página con 5000 ítems y 24 meses < 1 s (2 s con `CI=true`), la mejor de 3 tras una de calentamiento; la foto de 7a sigue < 3 s con la clave nueva. Si no se cumple, se perfila y se optimiza; el umbral no se sube sin preguntar. | — |

---

## Convenciones del repositorio que hay que respetar

- Tests con `unittest`/`django.test`; los que tocan BD usan `suno/core/tests/dbsupport.py` (`setUpModule = setup_test_database`, `tearDownModule = teardown_test_database`, `skip_without_db`). Ningún módulo de producción usa `Model.objects` ni `_default_manager` (siempre `scoped_qs(ctx, Model)`; la única excepción nueva es `lock_organization`, dentro de `core/scoping.py`, que `core/tests/test_architecture.py` ya permite). Auditoría con `audit.record(...)` dentro de `transaction.atomic()`. Nada de `assert` en producción (bandit B101) ni `import xml.etree`. Ruff a 100 columnas. Dinero en `Decimal` (a centavos con `budgets.totals.money`).
- mypy sin el plugin de Django: los miembros de `TextChoices` que van a un `str` se envuelven con `str(...)`; en las pruebas, `Any` donde haga falta.
- `core/policies.py` es el único lugar donde se decide quién puede qué: la política nueva va en `__all__`, con su `check_*` y en el registro de `core/tests/test_policies.py`. La matriz de `core/access.py` **no cambia**.
- Comentarios y textos de interfaz en español; identificadores en inglés. Commits en inglés, estilo conventional, terminados en una línea en blanco y `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Cada cambio con su prueba de regresión, escrita primero (TDD).
- Todo texto que va a un Excel pasa por `safe_cell`; el nombre del archivo por `core.download.content_disposition`.
- Si cambia `projects.css`, se sube su `?v=` en `server/suno/core/templates/suno/projects/base.html` (hoy `20261129-closing-v1`; esta pieza lo deja en `20261205-cashflow-v1`).
- Nunca `git init`/`git config` ni git que modifique el repo a través de contenedores Docker. No hay Python local: todo corre en Docker.

## Cómo correr las pruebas

```bash
# Desde C:/Users/gabri/APP/wt-server-flujo, con Docker Desktop arrancado (el contenedor trabaja en server/)
bash infra/scripts/test_docker.sh suno/cashflow/tests/test_calc.py       # un archivo
bash infra/scripts/test_docker.sh suno/cashflow suno/closing suno/control  # paquetes
bash infra/scripts/test_docker.sh                                        # suite completa (~10-25 min)
bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ."
bash infra/scripts/test_docker.sh --cmd "mypy . --config-file pyproject.toml"
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
bash infra/scripts/test_docker.sh --down                                 # al terminar
```

Fallas conocidas, ajenas a este cambio: comprobarlas en la Task 0 y anotarlas (en la 7a solo `healthcheck.py` en `ruff format --check`).

**Fechas de las pruebas.** Como en la 7a: `timezone.localdate()` se fija en **2026-05-15** con `mock.patch("django.utils.timezone.localdate", return_value=TODAY)`; mayo es el mes en curso. Ojo: ese parche devuelve `TODAY` para **cualquier** argumento, por eso el código convierte fechas con `timezone.localtime(x).date()` y no con `timezone.localdate(x)`. El mundo es `closing_world` (`closing/tests/factories.py`): ítem 2.1 (450.000,00 / m³) planeado 8 m³ en la tarea 5 (BAC 3.600.000,00), 2 m³ validados el 10/03/2026 (EV 900.000,00); con un costo de 600.000,00 el 12/03: CPI 1,50, EAC 2.400.000,00, **ETC 1.800.000,00**. Las fechas actuales de la tarea 5 (18/03–30/03/2026) ya pasaron: sin trabajo pendiente, el ETC cae en junio. "Días de pago" = 30 (el valor por defecto).

## Mapa de archivos

| Archivo | Responsabilidad |
|---|---|
| `server/suno/core/models/tenancy.py` | `Organization.payment_days`, `MAX_PAYMENT_DAYS` y el check |
| `server/suno/core/migrations/0034_organization_payment_days.py` | Generada |
| `server/suno/core/scoping.py` | `lock_organization` |
| `server/suno/core/admin.py` | `payment_days` de solo lectura en `OrganizationAdmin` |
| `server/suno/core/policies.py`, `core/audit.py` | `can_manage_organization`/`check_manage_organization`; `ORG_PAYMENT_DAYS_CHANGED`, `CASHFLOW_EXPORTED` |
| `server/suno/core/organization_services.py` | `set_payment_days` |
| `server/suno/core/organization_views.py`, `organization_urls.py` | Página "Organización" |
| `server/suno/core/navigation.py`, `templates/suno/_sidebar.html`, `templates/suno/access/base.html` | Enlace "Organización" |
| `server/suno/core/templates/suno/organization/settings.html` | Formulario "Días de pago" |
| `server/suno/control/earned_value.py`, `control/loader.py` | `TaskWindow.current_start`/`current_finish` |
| `server/suno/cashflow/calc.py` | Pagos esperados, ETC, serie, indicadores, desviación, forma de la foto (puro) |
| `server/suno/cashflow/loader.py` | Lectura de la BD y último flujo cerrado |
| `server/suno/cashflow/chart.py` | Barras y acumulado (puro) |
| `server/suno/cashflow/export.py` | Excel |
| `server/suno/cashflow/views.py`, `urls.py` | Pestaña y exportación |
| `server/suno/closing/snapshot.py`, `closing/services.py` | Clave `cashflow` y `CALC_VERSION` |
| `server/config/urls.py` | Monta `plataforma/organizacion/` y `plataforma/proyectos/<uuid:project_id>/flujo/` |
| `server/suno/core/templates/suno/cashflow/{dashboard,_chart}.html`, `projects/{_header,base}.html` | Pestaña y versión del CSS |
| `server/suno/core/static/suno/css/projects.css` | Estilos `cf-*` |
| Pruebas | `core/tests/{test_policies,test_organization_settings}.py`; `control/tests/test_loader.py`; `closing/tests/{test_snapshot,test_services}.py`; `cashflow/tests/{__init__,test_calc,test_loader,test_chart,test_views,test_performance}.py` |
| `docs/adr/0043-flujo-de-caja-proyectado.md`, `docs/adr/README.md`, `docs/arquitectura/{componentes,modelo-datos-costos,flujos}.md`, `plans/suno-progreso.md`, spec | Documentación (Task 9) |

---

### Task 0: Línea base

**Files:** ninguno.

- [ ] **Step 1: Comprobar la rama y que el árbol está limpio**

Run: `git -C C:/Users/gabri/APP/wt-server-flujo status --short --branch`
Expected: `## feat/costos-flujo` sin cambios pendientes; los dos últimos commits son el de este plan y el de la spec (`6ade34f`).

- [ ] **Step 2: Línea base**

```bash
bash infra/scripts/test_docker.sh 2>&1 | tail -5
bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ." 2>&1 | tail -15
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
bash infra/scripts/test_docker.sh suno/closing/tests/test_performance.py suno/control/tests/test_performance.py 2>&1 | tail -5
ls server/suno/core/migrations | tail -2      # la última debe ser 0033_closing.py
ls docs/adr | tail -3                         # 0043 debe estar libre
```

Expected: todo verde salvo las fallas conocidas; `No changes detected`; las pruebas de carga pasan; `0034` y `0043` libres (si otra rama los tomó, usar los siguientes y cambiar los nombres en todo el plan). Anotar el número de pruebas y los tiempos. Sin commit.

---

### Task 1: `Organization.payment_days`, migración y bloqueo de la organización

**Files:**
- Modify: `server/suno/core/models/tenancy.py`, `server/suno/core/scoping.py`, `server/suno/core/admin.py`
- Create: `server/suno/core/migrations/0034_organization_payment_days.py` (generada)
- Test: `server/suno/core/tests/test_organization_settings.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/core/tests/test_organization_settings.py`:

```python
"""Costos, pieza 7b: "Días de pago" de la organización (spec 1 y 3)."""

from __future__ import annotations

import unittest

from django.db import IntegrityError, transaction
from django.test import TestCase

from suno.core.admin import OrganizationAdmin
from suno.core.models import Organization
from suno.core.scoping import lock_organization
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.projects.tests.factories import make_field_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class PaymentDaysModelTests(TestCase):
    def test_thirty_by_default_and_at_most_180(self) -> None:
        world = make_field_world()
        self.assertEqual(world.org.payment_days, 30)
        Organization.objects.filter(pk=world.org.pk).update(payment_days=180)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Organization.objects.filter(pk=world.org.pk).update(payment_days=181)

    def test_lock_reads_only_the_organization_of_the_context(self) -> None:
        mine = make_field_world("Mía")
        make_field_world("Otra")
        with transaction.atomic():
            self.assertEqual(lock_organization(mine.ctx()).pk, mine.org.pk)

    def test_the_admin_does_not_edit_it(self) -> None:
        """⚑D4: solo cambia por la página "Organización", que deja auditoría."""
        self.assertIn("payment_days", OrganizationAdmin.readonly_fields)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/core/tests/test_organization_settings.py`
Expected: FAIL (`ImportError: cannot import name 'lock_organization'`).

- [ ] **Step 3: Implementar**

En `server/suno/core/models/tenancy.py`, antes de `class Organization`:

```python
#: Costos, pieza 7b (⚑D5): tope de "Días de pago".
MAX_PAYMENT_DAYS = 180
```

En `Organization`, después de `created_at`:

```python
    #: Costos, pieza 7b (spec 1): días entre un costo causado y su pago esperado en el flujo de
    #: caja de cada obra. Uno solo por organización; nómina y tareo se pagan el mismo día.
    payment_days = models.PositiveSmallIntegerField(default=30, verbose_name="días de pago")
```

y en su `Meta`:

```python
        constraints = [
            models.CheckConstraint(
                condition=models.Q(payment_days__lte=MAX_PAYMENT_DAYS),
                name="organization_payment_days_max",
            ),
        ]
```

En `server/suno/core/scoping.py`, después de `get_organization`:

```python
def lock_organization(ctx: RequestContext) -> Organization:
    """La fila `Organization` del contexto, bloqueada (`SELECT … FOR UPDATE`) hasta el fin de la
    transacción. Misma excepción documentada que `get_organization` (lee la única fila que el
    contexto nombra por su clave primaria). Costos, pieza 7b (⚑D4): cambiar "Días de pago" con
    el valor anterior exacto en la auditoría. Fuera de `transaction.atomic`, Django la rechaza."""
    return Organization._default_manager.select_for_update().get(pk=ctx.org_id)
```

En `server/suno/core/admin.py`, en `OrganizationAdmin` (después de `search_fields`):

```python
    # Costos, pieza 7b (⚑D4): "Días de pago" se cambia en la página "Organización", que audita.
    readonly_fields = ("payment_days",)
```

Generar la migración:

```bash
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations core --name organization_payment_days"
```

Expected: `server/suno/core/migrations/0034_organization_payment_days.py` con `AddField` y `AddConstraint`.

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/core/tests/test_organization_settings.py suno/core/tests/test_architecture.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/core/models/tenancy.py server/suno/core/scoping.py server/suno/core/admin.py server/suno/core/migrations/0034_organization_payment_days.py server/suno/core/tests/test_organization_settings.py
git commit -m "feat(core): organization payment days for the projected cash flow

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: Política, servicio y página "Organización"

**Files:**
- Modify: `server/suno/core/policies.py`, `server/suno/core/audit.py`, `server/suno/core/navigation.py`, `server/suno/core/templates/suno/_sidebar.html`, `server/suno/core/templates/suno/access/base.html`, `server/config/urls.py`
- Create: `server/suno/core/organization_services.py`, `server/suno/core/organization_views.py`, `server/suno/core/organization_urls.py`, `server/suno/core/templates/suno/organization/settings.html`
- Test: `server/suno/core/tests/test_policies.py`, `server/suno/core/tests/test_organization_settings.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/core/tests/test_policies.py`:

1. En `_registry()` de `NoRoleGrantsNothingTests`, después de las de la 7a:

```python
            # Costos, pieza 7b: configuración de la organización ("Días de pago").
            "can_manage_organization": ORG,
```

2. Una clase nueva al final:

```python
class OrganizationSettingsPolicyTests(SimpleTestCase):
    """Costos, pieza 7b (⚑D3): "Días de pago" lo edita quien administra los accesos."""

    def test_by_organization_role(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(policies.can_manage_organization(ctx(role), ORG))
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(policies.can_manage_organization(ctx(role), ORG))

    def test_the_access_admin_section_role_is_what_counts(self) -> None:
        def only(section: Any, role: Any) -> RequestContext:
            return RequestContext(
                user_id=USER,
                org_id=ORG,
                roles=frozenset({Role.SUPERVISOR}),
                section_access=(
                    SectionAccess(section=section, role=role, scope=AccessScope.ORGANIZATION),
                ),
            )

        self.assertTrue(
            policies.can_manage_organization(
                only(Section.USERS_ACCESS, SectionRole.ACCESS_ADMIN), ORG
            )
        )
        self.assertFalse(
            policies.can_manage_organization(only(Section.COSTS, SectionRole.MANAGER), ORG)
        )

    def test_check_raises(self) -> None:
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_organization(ctx(Role.SUPERVISOR), ORG)
```

En `server/suno/core/tests/test_organization_settings.py`, agregar a los imports:

```python
from django.core.exceptions import PermissionDenied, ValidationError

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent
from suno.core.organization_services import set_payment_days
```

y al final:

```python
URL = "/plataforma/organizacion/"


@skip_without_db
class PaymentDaysServiceTests(TestCase):
    def setUp(self) -> None:
        self.world = make_field_world()

    def days(self) -> int:
        return Organization.objects.get(pk=self.world.org.pk).payment_days

    def test_the_administration_changes_it_and_it_is_audited(self) -> None:
        set_payment_days(self.world.ctx(), 45)
        self.assertEqual(self.days(), 45)
        event = AuditEvent.objects.get(action=AuditAction.ORG_PAYMENT_DAYS_CHANGED)
        self.assertEqual(
            (event.target, event.metadata),
            (f"organization:{self.world.org.pk}", {"before": 30, "after": 45}),
        )

    def test_the_same_value_writes_nothing(self) -> None:
        set_payment_days(self.world.ctx(), 30)
        self.assertFalse(
            AuditEvent.objects.filter(action=AuditAction.ORG_PAYMENT_DAYS_CHANGED).exists()
        )

    def test_out_of_range(self) -> None:
        for value in (-1, 181):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                set_payment_days(self.world.ctx(), value)
        self.assertEqual(self.days(), 30)

    def test_the_supervision_cannot(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_payment_days(self.world.ctx(self.world.supervisor), 10)

    def test_only_its_own_organization(self) -> None:
        other = make_field_world("Otra")
        set_payment_days(other.ctx(), 10)
        self.assertEqual(self.days(), 30)


@skip_without_db
class OrganizationPageTests(TestCase):
    def setUp(self) -> None:
        self.world = make_field_world()

    def test_the_administration_sees_and_saves(self) -> None:
        self.client.force_login(self.world.admin)
        response = self.client.get(URL)
        self.assertContains(response, "Días de pago")
        self.assertContains(response, 'value="30"')
        response = self.client.post(URL, {"payment_days": "60"})
        self.assertRedirects(response, URL, fetch_redirect_response=False)
        self.assertEqual(Organization.objects.get(pk=self.world.org.pk).payment_days, 60)

    def test_an_invalid_value_is_shown_and_not_saved(self) -> None:
        self.client.force_login(self.world.admin)
        response = self.client.post(URL, {"payment_days": "200"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("payment_days", response.context["form"].errors)
        self.assertEqual(Organization.objects.get(pk=self.world.org.pk).payment_days, 30)

    def test_the_link_and_the_page_only_for_the_administration(self) -> None:
        self.client.force_login(self.world.admin)
        self.assertContains(self.client.get("/plataforma/"), f'href="{URL}"')
        self.client.force_login(self.world.supervisor)
        self.assertNotContains(self.client.get("/plataforma/"), f'href="{URL}"')
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL, {"payment_days": "5"}).status_code, 403)
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/core/tests/test_policies.py suno/core/tests/test_organization_settings.py`
Expected: FAIL (`AttributeError: ... has no attribute 'can_manage_organization'` y `ModuleNotFoundError: suno.core.organization_services`).

- [ ] **Step 3: Implementar**

En `server/suno/core/policies.py`, en `__all__` (orden alfabético): `"can_manage_organization"` y `"check_manage_organization"`. Después de `can_manage_personal_data`:

```python
def can_manage_organization(ctx: RequestContext, org_id: UUID) -> bool:
    """Configuración de la organización ("Días de pago" del flujo de caja, costos, pieza 7b,
    ⚑D3): quien administra los accesos (Usuarios y accesos con `manage_access`; el propietario y
    la administración lo reciben por `LEGACY_GRANTS`). La matriz no cambia."""
    return user_has_section_capability(ctx, org_id, Section.USERS_ACCESS, Capability.MANAGE_ACCESS)
```

y junto a los demás `check_*`:

```python
def check_manage_organization(ctx: RequestContext, org_id: UUID) -> None:
    if not can_manage_organization(ctx, org_id):
        raise _denial(ctx, org_id)
```

En `server/suno/core/audit.py`, en `AuditAction`, después de `CLOSING_EXPORTED`:

```python
    # Costos, pieza 7b: flujo de caja proyectado.
    ORG_PAYMENT_DAYS_CHANGED = "org.payment_days_changed"
    CASHFLOW_EXPORTED = "cashflow.exported"
```

`server/suno/core/organization_services.py`:

```python
"""Configuración de la organización (costos, pieza 7b, spec 3): "Días de pago"."""

from __future__ import annotations

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import Organization
from suno.core.models.tenancy import MAX_PAYMENT_DAYS
from suno.core.policies import can_manage_organization
from suno.core.scoping import lock_organization


def set_payment_days(ctx: RequestContext, days: int) -> Organization:
    """Cambia "Días de pago" de la organización del contexto, con la fila bloqueada (⚑D4) para
    auditar el valor anterior exacto. Sin cambio no escribe ni audita."""
    if not can_manage_organization(ctx, ctx.org_id):
        raise PermissionDenied
    if not 0 <= days <= MAX_PAYMENT_DAYS:
        raise ValidationError(f"Los días de pago van de 0 a {MAX_PAYMENT_DAYS}.")
    with transaction.atomic():
        organization = lock_organization(ctx)
        before = organization.payment_days
        if before == days:
            return organization
        organization.payment_days = days
        organization.save(update_fields=["payment_days"])
        audit.record(
            ctx,
            action=AuditAction.ORG_PAYMENT_DAYS_CHANGED,
            target=f"organization:{organization.pk}",
            metadata={"before": before, "after": days},
        )
    return organization
```

`server/suno/core/organization_views.py`:

```python
"""Página "Organización" (costos, pieza 7b, ⚑D2): la configuración que vale para todas las
obras. Hoy, solo "Días de pago". Acceso: `can_manage_organization` (403 sin él)."""

from __future__ import annotations

from typing import cast

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser
from suno.core.models.tenancy import MAX_PAYMENT_DAYS
from suno.core.navigation import platform_navigation
from suno.core.organization_services import set_payment_days
from suno.core.policies import can_manage_organization
from suno.core.scoping import get_organization


class PaymentDaysForm(forms.Form):
    payment_days = forms.IntegerField(
        label="Días de pago", min_value=0, max_value=MAX_PAYMENT_DAYS
    )


def _ctx(request: HttpRequest) -> RequestContext:
    user = cast(AppUser, request.user)
    ctx = resolve_request_context(Principal(user_id=user.pk, org_id=user.org_id))
    if not can_manage_organization(ctx, ctx.org_id):
        raise PermissionDenied
    return ctx


@login_required(login_url="platform_login")
@require_http_methods(["GET", "POST"])
def settings_page(request: HttpRequest) -> HttpResponse:
    ctx = _ctx(request)
    organization = get_organization(ctx)
    form = PaymentDaysForm(
        request.POST or None, initial={"payment_days": organization.payment_days}
    )
    if request.method == "POST" and form.is_valid():
        set_payment_days(ctx, form.cleaned_data["payment_days"])
        messages.success(request, "Días de pago guardados.")
        return redirect("organization:settings")
    return render(
        request,
        "suno/organization/settings.html",
        {
            "organization": organization,
            "navigation": platform_navigation(ctx),
            "sidebar_active": "organization",
            "form": form,
        },
    )
```

`server/suno/core/organization_urls.py`:

```python
"""Montadas bajo `plataforma/organizacion/` (config/urls.py, ⚑D17)."""

from django.urls import path

from suno.core.organization_views import settings_page

app_name = "organization"

urlpatterns = [path("", settings_page, name="settings")]
```

En `server/config/urls.py`, después de `plataforma/accesos/`:

```python
    path("plataforma/organizacion/", include("suno.core.organization_urls")),
```

En `server/suno/core/navigation.py`:

```python
from suno.core.policies import can_manage_organization, can_read_labor_registry
...
    # "Organización" (costos, pieza 7b, ⚑D2): solo quien administra la organización.
    found["ORGANIZATION"] = can_manage_organization(ctx, ctx.org_id)
```

En `server/suno/core/templates/suno/_sidebar.html`, después de la línea de "Usuarios y accesos":

```html
        {% if navigation.ORGANIZATION %}<a {% if active == "organization" %}class="active" {% endif %}href="{% url 'organization:settings' %}"><svg class="ui-icon" aria-hidden="true"><use href="{{ suno_icons }}#settings"></use></svg> Organización</a>{% endif %}
```

En `server/suno/core/templates/suno/access/base.html`, la inclusión de la barra lateral queda:

```html
    {% include "suno/_sidebar.html" with active=sidebar_active|default:"access" %}
```

y el título por defecto se mantiene (`{% block title %}Usuarios y accesos{% endblock %}`; la página nueva lo sobrescribe).

`server/suno/core/templates/suno/organization/settings.html`:

```html
{% extends "suno/access/base.html" %}
{% block title %}Organización{% endblock %}
{% block content %}
<section class="workspace-heading access-heading">
  <div><p class="editorial-label">Configuración</p><h1>{{ organization.name }}</h1><p>Lo que vale para todas las obras de la organización.</p></div>
</section>
<section class="access-panel" aria-labelledby="payment-days-title">
  <div class="access-panel-head"><div><h2 id="payment-days-title">Días de pago</h2></div></div>
  <form method="post" class="access-card">
    {% csrf_token %}
    <label for="{{ form.payment_days.id_for_label }}">Días de pago</label>
    {{ form.payment_days }}
    <small id="payment-days-help">Días entre la fecha de un costo y su pago esperado en el flujo de caja de cada obra. Nómina y tareo se pagan el mismo día. De 0 a 180.</small>
    {% if form.payment_days.errors %}<p class="access-message access-message-error" role="alert">{{ form.payment_days.errors.0 }}</p>{% endif %}
    <div class="access-card-actions"><button class="button" type="submit">Guardar</button></div>
  </form>
</section>
{% endblock %}
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/core/tests/test_policies.py suno/core/tests/test_organization_settings.py suno/core/tests/test_access_web.py suno/core/tests/test_platform_access.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/core server/config/urls.py
git commit -m "feat(core): organization page to edit payment days, with audit

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: Cálculo puro del flujo (`cashflow/calc.py`)

**Files:**
- Create: `server/suno/cashflow/__init__.py` (vacío), `server/suno/cashflow/calc.py`, `server/suno/cashflow/tests/__init__.py` (vacío)
- Test: `server/suno/cashflow/tests/test_calc.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/cashflow/tests/test_calc.py`:

```python
"""Flujo de caja proyectado (costos, pieza 7b, spec 2 y 4). Puro: sin BD. Hoy es 15/05/2026 y
"Días de pago" 30."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from typing import Any

from django.test import SimpleTestCase

from suno.cashflow.calc import (
    NO_PROGRESS,
    NO_SCHEDULE,
    Caused,
    Cashflow,
    CashflowInput,
    ContractTerms,
    MonthRow,
    compute_cashflow,
    deviation,
    estimate_to_complete,
    to_snapshot,
)

TODAY = date(2026, 5, 15)
MARCH, APRIL, MAY = date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)
JUNE, JULY, AUGUST, SEPTEMBER = (date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1),
                                 date(2026, 9, 1))  # fmt: skip
#: Valor planeado restante por mes (fechas actuales).
SHAPE = [(MAY, D("100")), (JUNE, D("200")), (JULY, D("100"))]
#: CPI 1,25: EAC 800,00, ETC 600,00.
PROGRESS: dict[str, Any] = {"bac": D("1000.00"), "ev": D("250.00"), "ac": D("200.00")}
TERMS = ContractTerms(
    approved_on=date(2026, 3, 2),
    advance=D("300.00"),
    amortized=D("100.00"),
    retained=D("50.00"),
    returned=D("0.00"),
    ends_on=date(2026, 8, 31),
)


def flow(payment_days: int = 30, **fields: Any) -> Cashflow:
    return compute_cashflow(CashflowInput(today=TODAY, payment_days=payment_days, **fields))


def row(result: Cashflow, month: date) -> MonthRow:
    return next(found for found in result.rows if found.month == month)


class CausedTests(SimpleTestCase):
    def test_payroll_and_labor_are_paid_the_same_day(self) -> None:
        result = flow(caused=[Caused(date(2026, 5, 10), D("100.00"), same_day=True)])
        self.assertEqual([(r.month, r.caused) for r in result.rows], [(MAY, D("100.00"))])
        self.assertEqual(result.indicators.payable, D("0.00"))

    def test_an_invoice_is_paid_payment_days_later(self) -> None:
        result = flow(caused=[Caused(date(2026, 5, 10), D("200.00"))])  # 09/06
        self.assertEqual([(r.month, r.caused) for r in result.rows], [(JUNE, D("200.00"))])
        self.assertEqual(result.indicators.payable, D("200.00"))

    def test_zero_payment_days(self) -> None:
        result = flow(payment_days=0, caused=[Caused(date(2026, 5, 10), D("200.00"))])
        self.assertEqual([r.month for r in result.rows], [MAY])

    def test_a_reversal_subtracts_on_its_own_date(self) -> None:
        result = flow(
            caused=[Caused(date(2026, 4, 10), D("200.00")), Caused(date(2026, 5, 12), D("-200.00"))]
        )
        self.assertEqual(
            [(r.month, r.caused) for r in result.rows], [(MAY, D("200.00")), (JUNE, D("-200.00"))]
        )

    def test_a_payment_dated_today_is_already_made(self) -> None:
        result = flow(
            caused=[Caused(date(2026, 4, 15), D("100.00")), Caused(date(2026, 4, 16), D("40.00"))]
        )  # 15/05 (hoy: hecho) y 16/05
        self.assertEqual(result.indicators.payable, D("40.00"))
        self.assertEqual(result.indicators.rest_of_month, D("40.00"))


class ContractTests(SimpleTestCase):
    def test_advance_on_approval_and_retention_after_the_end(self) -> None:
        result = flow(contracts=[TERMS])
        self.assertEqual(row(result, MARCH).advances, D("300.00"))
        self.assertEqual(row(result, SEPTEMBER).retentions, D("50.00"))  # 31/08 + 30 = 30/09
        found = result.indicators
        self.assertEqual(
            (found.advance_pending, found.advance_contracts,
             found.retention_pending, found.retention_contracts),
            (D("200.00"), 1, D("50.00"), 1),
        )  # fmt: skip

    def test_the_retention_of_an_ended_contract_is_due_from_today(self) -> None:
        result = flow(contracts=[replace(TERMS, ends_on=date(2026, 4, 30))])
        self.assertEqual(row(result, JUNE).retentions, D("50.00"))  # 15/05 + 30 = 14/06

    def test_a_settled_contract_has_nothing_pending(self) -> None:
        result = flow(contracts=[replace(TERMS, amortized=D("300.00"), returned=D("50.00"))])
        self.assertEqual(sum((r.retentions for r in result.rows), D(0)), D("0.00"))
        self.assertEqual(
            (result.indicators.retention_contracts, result.indicators.advance_contracts), (0, 0)
        )


class EstimateTests(SimpleTestCase):
    def test_estimate_to_complete(self) -> None:
        self.assertEqual(estimate_to_complete(D("1000"), D("250"), D("200")), D("600.00"))
        # Sin CPI (sin AC): presupuesto restante.
        self.assertEqual(estimate_to_complete(D("1000"), D("250"), D("0")), D("750.00"))
        # EAC por debajo del AC (EV > BAC): 0.
        self.assertEqual(estimate_to_complete(D("1000"), D("1100"), D("500")), D("0.00"))
        self.assertIsNone(estimate_to_complete(D("1000"), D("0"), D("200")))  # sin EV
        self.assertIsNone(estimate_to_complete(D("0"), D("250"), D("200")))  # sin presupuesto

    def test_spread_with_the_remaining_schedule_plus_payment_days(self) -> None:
        result = flow(remaining_pv=SHAPE, **PROGRESS)
        # 150 / 300 / 150; fin de mayo + 30 = 30/06, fin de junio + 30 = 30/07, julio → 30/08.
        self.assertEqual(
            [(r.month, r.future) for r in result.rows],
            [(JUNE, D("150.00")), (JULY, D("300.00")), (AUGUST, D("150.00"))],
        )
        self.assertEqual((result.etc, result.notices), (D("600.00"), ()))

    def test_rounding_leaves_the_remainder_in_the_last_month(self) -> None:
        result = flow(
            remaining_pv=[(MAY, D("1")), (JUNE, D("1")), (JULY, D("1"))],
            bac=D("1000.00"), ev=D("300.00"), ac=D("0.00"),
        )  # fmt: skip
        self.assertEqual(
            [r.future for r in result.rows], [D("233.33"), D("233.33"), D("233.34")]
        )

    def test_without_pending_work_everything_falls_next_month(self) -> None:
        result = flow(**PROGRESS)
        self.assertEqual([(r.month, r.future) for r in result.rows], [(JUNE, D("600.00"))])
        self.assertEqual(result.notices, (NO_SCHEDULE,))

    def test_without_progress_there_is_no_estimate(self) -> None:
        result = flow(
            remaining_pv=SHAPE,
            bac=D("1000.00"), ev=D("0.00"), ac=D("200.00"),
            caused=[Caused(date(2026, 5, 10), D("200.00"))],
        )  # fmt: skip
        self.assertIsNone(result.etc)
        self.assertEqual(sum((r.future for r in result.rows), D(0)), D("0.00"))
        self.assertEqual(result.notices, (NO_PROGRESS,))

    def test_the_unamortized_advance_is_not_paid_again(self) -> None:
        result = flow(remaining_pv=SHAPE, contracts=[TERMS], **PROGRESS)  # 600 − 200
        self.assertEqual(sum((r.future for r in result.rows), D(0)), D("400.00"))

    def test_an_advance_larger_than_the_estimate_floors_at_zero(self) -> None:
        big = replace(TERMS, advance=D("1000.00"), amortized=D("0.00"))
        result = flow(remaining_pv=SHAPE, contracts=[big], **PROGRESS)
        self.assertEqual(sum((r.future for r in result.rows), D(0)), D("0.00"))
        self.assertEqual(result.notices, ())


class SeriesTests(SimpleTestCase):
    def test_months_from_first_to_last_with_gaps_and_cumulative(self) -> None:
        result = flow(
            caused=[Caused(date(2026, 2, 10), D("100.00")), Caused(date(2026, 5, 20), D("50.00"))]
        )  # 12/03 y 19/06
        self.assertEqual(
            [(r.month, r.total, r.cumulative) for r in result.rows],
            [(MARCH, D("100.00"), D("100.00")), (APRIL, D("0.00"), D("100.00")),
             (MAY, D("0.00"), D("100.00")), (JUNE, D("50.00"), D("150.00"))],
        )  # fmt: skip
        self.assertEqual(
            [(r.past, r.current) for r in result.rows],
            [(True, False), (True, False), (False, True), (False, False)],
        )

    def test_empty(self) -> None:
        result = flow()
        self.assertEqual(result.rows, ())
        self.assertIsNone(result.indicators.peak_month)
        self.assertEqual(result.indicators.next_total, D("0.00"))


class IndicatorTests(SimpleTestCase):
    def test_next_three_months_and_the_rest_of_this_month(self) -> None:
        result = flow(
            caused=[
                Caused(date(2026, 4, 20), D("10.00")),  # 20/05: resto de este mes
                Caused(date(2026, 5, 10), D("20.00")),  # junio
                Caused(date(2026, 6, 10), D("30.00")),  # julio
                Caused(date(2026, 7, 10), D("40.00")),  # agosto
                Caused(date(2026, 8, 10), D("50.00")),  # septiembre: fuera de los 3 meses
            ]
        )
        found = result.indicators
        self.assertEqual(
            found.next_months, ((JUNE, D("20.00")), (JULY, D("30.00")), (AUGUST, D("40.00")))
        )
        self.assertEqual(
            (found.next_total, found.rest_of_month, found.payable),
            (D("90.00"), D("10.00"), D("150.00")),
        )

    def test_the_peak_is_the_first_of_a_tie_and_only_in_the_future(self) -> None:
        result = flow(
            caused=[
                Caused(date(2026, 4, 20), D("900.00")),  # mayo, el mes en curso: no cuenta
                Caused(date(2026, 5, 10), D("300.00")),  # junio
                Caused(date(2026, 6, 10), D("300.00")),  # julio
            ]
        )
        self.assertEqual(
            (result.indicators.peak_month, result.indicators.peak_total), (JUNE, D("300.00"))
        )


class DeviationTests(SimpleTestCase):
    def test_compares_the_three_months_after_the_last_close(self) -> None:
        stored = {
            "months": [
                {"month": "2026-05-01", "total": "100.00"},
                {"month": "2026-06-01", "total": "200.00"},
                {"month": "2026-07-01", "total": "100.00"},
                {"month": "2026-08-01", "total": "999.00"},  # fuera de la ventana
            ]
        }
        result = flow(
            caused=[Caused(date(2026, 4, 10), D("150.00")), Caused(date(2026, 5, 10), D("300.00"))]
        )  # mayo 150, junio 300
        found: Any = deviation(result, APRIL, stored)
        self.assertEqual(found.months, (MAY, JUNE, JULY))
        self.assertEqual(
            (found.projected, found.now, found.diff, found.pct),
            (D("400.00"), D("450.00"), D("50.00"), D("12.5")),
        )

    def test_empty_without_a_close_or_without_the_key(self) -> None:
        result = flow()
        self.assertIsNone(deviation(result, None, None))
        self.assertIsNone(deviation(result, APRIL, None))  # foto anterior a la 7b

    def test_round_trip_through_the_snapshot(self) -> None:
        result = flow(remaining_pv=SHAPE, contracts=[TERMS], **PROGRESS)
        stored = to_snapshot(result)
        self.assertEqual((stored["payment_days"], stored["cut"]), (30, "2026-05-15"))
        self.assertEqual(stored["indicators"]["advance_pending"], "200.00")
        found: Any = deviation(result, APRIL, stored)
        self.assertEqual(found.diff, D("0.00"))
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/cashflow/tests/test_calc.py`
Expected: FAIL (`ModuleNotFoundError: No module named 'suno.cashflow'`).

- [ ] **Step 3: Implementar**

`server/suno/cashflow/calc.py`:

```python
"""Flujo de caja proyectado por obra (costos, pieza 7b, spec 2). Puro: sin BD.

SUNO no registra pagos: el flujo es de pagos **esperados**. `D` = "Días de pago".

- Lo causado (`Caused`): en su fecha si es nómina, tareo o un costo automático; si no, `+D`.
- Contratos (`ContractTerms`): el anticipo en la fecha de aprobación; la retención por devolver en
  `max(fin del contrato, hoy) + D`.
- Costo por ejecutar: `ETC = max(0, EAC − AC)` (EAC por CPI de la 7a o, sin CPI, presupuesto
  restante), menos el anticipo por amortizar, repartido con la forma del valor planeado restante
  (fechas actuales, ⚑D13) y movido `D` días.

Los pagos con fecha hasta hoy se dan por hechos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, localcontext
from typing import Any

from suno.budgets.totals import WIDE_PRECISION, money
from suno.closing.eac import eac_by_cpi
from suno.closing.months import add_months, month_end, month_start, months_between
from suno.closing.snapshot import dec
from suno.control.indices import share_of

ZERO = Decimal("0.00")
#: Meses del indicador 1 y de la desviación (spec 2.5).
HORIZON = 3
NO_SCHEDULE = (
    "El cronograma no tiene trabajo pendiente: el costo por ejecutar se muestra en un solo mes."
)
NO_PROGRESS = "Sin avance medido no se proyecta el costo por ejecutar."


@dataclass(frozen=True)
class Caused:
    """Un pago de lo causado: un movimiento del libro, el neto de un acta (o su reversa, con
    signo menos) o un costo automático."""

    day: date
    amount: Decimal
    #: Nómina, tareo y costos automáticos: se pagan el mismo día (sin `D`).
    same_day: bool = False


@dataclass(frozen=True)
class ContractTerms:
    """Un contrato aprobado o liquidado, con los saldos de sus actas vigentes."""

    approved_on: date
    advance: Decimal
    amortized: Decimal
    retained: Decimal
    returned: Decimal
    ends_on: date

    @property
    def advance_pending(self) -> Decimal:
        return self.advance - self.amortized

    @property
    def retention_pending(self) -> Decimal:
        return self.retained - self.returned


@dataclass(frozen=True)
class CashflowInput:
    today: date
    payment_days: int
    caused: Sequence[Caused] = ()
    contracts: Sequence[ContractTerms] = ()
    bac: Decimal = ZERO
    ev: Decimal = ZERO
    #: AC directo (⚑D11).
    ac: Decimal = ZERO
    #: Valor planeado posterior a hoy por mes (primer día del mes), con las fechas actuales.
    remaining_pv: Sequence[tuple[date, Decimal]] = ()


@dataclass(frozen=True)
class MonthRow:
    month: date
    caused: Decimal
    advances: Decimal
    retentions: Decimal
    future: Decimal
    total: Decimal
    cumulative: Decimal
    #: Terminó antes de hoy.
    past: bool
    current: bool


@dataclass(frozen=True)
class Indicators:
    next_months: tuple[tuple[date, Decimal], ...]
    next_total: Decimal
    rest_of_month: Decimal
    payable: Decimal
    peak_month: date | None
    peak_total: Decimal | None
    retention_pending: Decimal
    retention_contracts: int
    advance_pending: Decimal
    advance_contracts: int


@dataclass(frozen=True)
class Cashflow:
    today: date
    payment_days: int
    rows: tuple[MonthRow, ...]
    indicators: Indicators
    #: `None` sin presupuesto o sin avance medido.
    etc: Decimal | None
    notices: tuple[str, ...]


@dataclass(frozen=True)
class Deviation:
    """Indicador 5 (⚑D15): los meses siguientes al último cierre, en su foto y hoy."""

    closed_month: date
    months: tuple[date, ...]
    projected: Decimal
    now: Decimal

    @property
    def diff(self) -> Decimal:
        return self.now - self.projected

    @property
    def pct(self) -> Decimal | None:
        return share_of(self.diff, self.projected)


def estimate_to_complete(bac: Decimal, ev: Decimal, ac: Decimal) -> Decimal | None:
    """`max(0, EAC − AC)` con el EAC por CPI (7a) o, sin CPI, el de presupuesto restante.
    `None` sin presupuesto o sin avance medido (spec 2.3)."""
    if bac <= 0 or ev <= 0:
        return None
    eac = eac_by_cpi(bac, ev, ac)
    if eac is None:
        eac = money(ac + bac - ev)
    return max(ZERO, eac - ac)


def _spread(
    amount: Decimal, shape: Sequence[tuple[date, Decimal]], current: date
) -> list[tuple[date, Decimal]]:
    """`amount` por mes en proporción al valor planeado restante desde el mes en curso; el último
    mes lleva el residuo del redondeo. Vacío sin valor planeado (⚑D13)."""
    weights = [(month, pv) for month, pv in shape if month >= current and pv > 0]
    total = sum((pv for _, pv in weights), Decimal(0))
    parts: list[tuple[date, Decimal]] = []
    given = ZERO
    for index, (month, pv) in enumerate(weights):
        if index == len(weights) - 1:
            part = amount - given
        else:
            with localcontext() as context:
                context.prec = WIDE_PRECISION
                part = money(amount * pv / total)
        given += part
        parts.append((month, part))
    return parts


def compute_cashflow(data: CashflowInput) -> Cashflow:
    lag = timedelta(days=data.payment_days)
    today, current = data.today, month_start(data.today)
    caused: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    advances: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    retentions: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    future: defaultdict[date, Decimal] = defaultdict(lambda: ZERO)
    rest = payable = ZERO

    def book(bucket: defaultdict[date, Decimal], day: date, amount: Decimal) -> None:
        nonlocal rest
        bucket[month_start(day)] += amount
        if day > today and month_start(day) == current:
            rest += amount

    for cost in data.caused:
        day = cost.day if cost.same_day else cost.day + lag
        book(caused, day, cost.amount)
        if day > today:
            payable += cost.amount
    for terms in data.contracts:
        if terms.advance:
            book(advances, terms.approved_on, terms.advance)
        if terms.retention_pending:
            book(retentions, max(terms.ends_on, today) + lag, terms.retention_pending)

    advance_pending = sum((terms.advance_pending for terms in data.contracts), ZERO)
    notices: list[str] = []
    etc = estimate_to_complete(data.bac, data.ev, data.ac)
    if etc is None:
        notices.append(NO_PROGRESS)
    else:
        pending = max(ZERO, etc - advance_pending)
        parts = _spread(pending, data.remaining_pv, current) if pending > 0 else []
        if pending > 0 and not parts:
            notices.append(NO_SCHEDULE)
            shifted = [(add_months(current, 1), pending)]
        else:
            shifted = [(month_start(month_end(month) + lag), part) for month, part in parts]
        for month, part in shifted:
            future[month] += part
            if month == current:
                rest += part

    months = set(caused) | set(advances) | set(retentions) | set(future)
    rows: list[MonthRow] = []
    cumulative = ZERO
    if months:
        for month in months_between(min(months), max(months)):
            parts_of_month = (caused[month], advances[month], retentions[month], future[month])
            total = sum(parts_of_month, ZERO)
            cumulative += total
            rows.append(
                MonthRow(
                    month=month,
                    caused=parts_of_month[0],
                    advances=parts_of_month[1],
                    retentions=parts_of_month[2],
                    future=parts_of_month[3],
                    total=total,
                    cumulative=cumulative,
                    past=month_end(month) < today,
                    current=month == current,
                )
            )

    by_month = {row.month: row for row in rows}
    following = tuple(add_months(current, count) for count in range(1, HORIZON + 1))
    next_months = tuple(
        (month, by_month[month].total if month in by_month else ZERO) for month in following
    )
    upcoming = [row for row in rows if row.month > current and row.total > 0]
    # `max` devuelve el primero de un empate (⚑D14).
    peak = max(upcoming, key=lambda row: row.total, default=None)
    indicators = Indicators(
        next_months=next_months,
        next_total=sum((total for _, total in next_months), ZERO),
        rest_of_month=rest,
        payable=payable,
        peak_month=peak.month if peak is not None else None,
        peak_total=peak.total if peak is not None else None,
        retention_pending=sum((terms.retention_pending for terms in data.contracts), ZERO),
        retention_contracts=sum(1 for terms in data.contracts if terms.retention_pending),
        advance_pending=advance_pending,
        advance_contracts=sum(1 for terms in data.contracts if terms.advance_pending),
    )
    return Cashflow(
        today=today,
        payment_days=data.payment_days,
        rows=tuple(rows),
        indicators=indicators,
        etc=etc,
        notices=tuple(notices),
    )


def deviation(
    flow: Cashflow, closed_month: date | None, stored: Mapping[str, Any] | None
) -> Deviation | None:
    """Indicador 5 (spec 2.5, ⚑D15). `None` sin cierre o si su foto no trae flujo (anterior a
    la 7b)."""
    if closed_month is None or not stored:
        return None
    months = tuple(add_months(closed_month, count) for count in range(1, HORIZON + 1))
    then = {
        date.fromisoformat(row["month"]): dec(row.get("total")) or ZERO
        for row in stored.get("months", [])
    }
    now = {row.month: row.total for row in flow.rows}
    return Deviation(
        closed_month=closed_month,
        months=months,
        projected=sum((then.get(month, ZERO) for month in months), ZERO),
        now=sum((now.get(month, ZERO) for month in months), ZERO),
    )


def _text(value: Decimal | None) -> str | None:
    return None if value is None else str(value)


def to_snapshot(flow: Cashflow) -> dict[str, Any]:
    """La clave `cashflow` de la foto del cierre (spec 2.6, ⚑D16): decimales como texto."""
    found = flow.indicators
    return {
        "payment_days": flow.payment_days,
        "cut": flow.today.isoformat(),
        "etc": _text(flow.etc),
        "months": [
            {
                "month": row.month.isoformat(),
                "caused": str(row.caused),
                "advances": str(row.advances),
                "retentions": str(row.retentions),
                "future": str(row.future),
                "total": str(row.total),
            }
            for row in flow.rows
        ],
        "indicators": {
            "next_total": str(found.next_total),
            "rest_of_month": str(found.rest_of_month),
            "payable": str(found.payable),
            "peak_month": found.peak_month.isoformat() if found.peak_month else None,
            "peak_total": _text(found.peak_total),
            "retention_pending": str(found.retention_pending),
            "retention_contracts": found.retention_contracts,
            "advance_pending": str(found.advance_pending),
            "advance_contracts": found.advance_contracts,
        },
    }
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/cashflow/tests/test_calc.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/cashflow
git commit -m "feat(cashflow): pure expected-payments calculation, indicators and deviation

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: Fechas actuales en el control y cargador del flujo

**Files:**
- Modify: `server/suno/control/earned_value.py`, `server/suno/control/loader.py`
- Create: `server/suno/cashflow/loader.py`
- Test: `server/suno/control/tests/test_loader.py`, `server/suno/cashflow/tests/test_loader.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/control/tests/test_loader.py`, `test_windows_items_and_executions`: el `TaskWindow` esperado de la tarea 3 gana sus fechas actuales (base 09/03–13/03, actuales 09/03–17/03):

```python
                order=task.sort_order,
                current_start=date(2026, 3, 9),
                current_finish=date(2026, 3, 17),
```

`server/suno/cashflow/tests/test_loader.py`:

```python
"""Cargador del flujo de caja (costos, pieza 7b, spec 2 y 4): qué entra y el cuadre."""

from __future__ import annotations

import unittest
from datetime import UTC, date, datetime
from decimal import Decimal as D
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.cashflow.calc import NO_PROGRESS, NO_SCHEDULE, Cashflow, MonthRow
from suno.cashflow.loader import load_cashflow
from suno.closing.tests.factories import TODAY, ClosingWorld, closing_world
from suno.contracts.tests.factories import make_certificate, make_contract
from suno.core.models import (
    CertificateStatus,
    Contract,
    ContractCertificate,
    CostEntry,
    CostKind,
    Organization,
    Task,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.costs.tests.factories import cost_world, equipment, trip, usage
from suno.matrix.tests.factories import quantity_record, quantity_row

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH, APRIL, MAY = date(2026, 3, 1), date(2026, 4, 1), date(2026, 5, 1)
JUNE, JULY, AUGUST, SEPTEMBER = (date(2026, 6, 1), date(2026, 7, 1), date(2026, 8, 1),
                                 date(2026, 9, 1))  # fmt: skip


def month_of(result: Cashflow, month: date) -> MonthRow:
    return next(row for row in result.rows if row.month == month)


@skip_without_db
class CashflowLoaderTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw: ClosingWorld = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))  # pago esperado 11/04

    def load(self, today: date = TODAY) -> Cashflow:
        return load_cashflow(self.cw.ctx(), self.cw.project, today=today)

    def contract(self, **fields: Any) -> Contract:
        """Un subcontrato sin retenciones de impuestos, aprobado el 02/03/2026."""
        found = make_contract(self.cw, deductions=(), **fields)  # type: ignore[arg-type]
        Contract.objects.filter(pk=found.pk).update(
            approved_at=datetime(2026, 3, 2, 15, tzinfo=UTC)
        )
        found.refresh_from_db()
        return found

    def certificate(
        self, contract: Contract, gross: str, net: str, *, day: date = date(2026, 3, 31),
        **totals: str,
    ) -> ContractCertificate:  # fmt: skip
        """Un acta aprobada con un movimiento de `gross` en el libro (2.1, subcontrato)."""
        found = make_certificate(
            self.cw,  # type: ignore[arg-type]
            contract,
            end=day,
            totals={"gross": gross, "net": net, **totals},
        )
        posted = self.cw.cost(gross, day, kind=CostKind.SUBCONTRACT)
        CostEntry.objects.filter(pk=posted.pk).update(certificate=found)
        return found

    def test_invoice_and_estimate_without_pending_work(self) -> None:
        result = self.load()
        self.assertEqual(month_of(result, APRIL).caused, D("600000.00"))
        self.assertEqual(month_of(result, JUNE).future, D("1800000.00"))
        self.assertEqual(result.notices, (NO_SCHEDULE,))

    def test_the_payment_days_of_the_organization(self) -> None:
        Organization.objects.filter(pk=self.cw.world.org.pk).update(payment_days=0)
        result = self.load()
        self.assertEqual((result.payment_days, month_of(result, MARCH).caused),
                         (0, D("600000.00")))  # fmt: skip

    def test_payroll_and_labor_the_same_day(self) -> None:
        self.cw.cost("100000.00", date(2026, 5, 10), kind=CostKind.PAYROLL)
        self.cw.cost("50000.00", date(2026, 5, 11), kind=CostKind.LABOR)
        self.assertEqual(month_of(self.load(), MAY).caused, D("150000.00"))

    def test_a_reversal_subtracts_on_its_date(self) -> None:
        original = self.cw.cost("50000.00", date(2026, 4, 1))  # 01/05
        self.cw.cost("-50000.00", date(2026, 5, 5), reverses=original)  # 04/06
        result = self.load()
        self.assertEqual(month_of(result, MAY).caused, D("50000.00"))
        self.assertEqual(month_of(result, JUNE).caused, D("-50000.00"))

    def test_automatic_costs_are_paid_on_the_day(self) -> None:
        """Spec 2.1: uso de equipos propios y transporte, sin días (issue: un equipo propio no
        es una salida de caja)."""
        usage(self.cw.world, equipment(self.cw.world), date(2026, 5, 10), "80000.00",
              budget_item=self.cw.concrete)  # fmt: skip
        trip(self.cw.world, date(2026, 5, 11), "20000.00")
        self.assertEqual(month_of(self.load(), MAY).caused, D("100000.00"))

    def test_a_certificate_counts_once_by_its_net_and_its_voiding_subtracts_it(self) -> None:
        contract = self.contract()
        found = self.certificate(contract, "1000000.00", "700000.00")
        second = self.cw.cost("1.00", date(2026, 3, 31), kind=CostKind.SUBCONTRACT)
        CostEntry.objects.filter(pk=second.pk).update(certificate=found)  # dos movimientos
        result = self.load()
        self.assertEqual(month_of(result, APRIL).caused, D("1300000.00"))  # 600.000 + neto
        # Anulación el 05/05: reversos de sus movimientos y el acta anulada.
        for original in CostEntry.objects.filter(certificate=found):
            reversal = self.cw.cost(f"-{original.amount}", date(2026, 5, 5), reverses=original)
            CostEntry.objects.filter(pk=reversal.pk).update(certificate=found)
        ContractCertificate.objects.filter(pk=found.pk).update(status=CertificateStatus.VOIDED)
        result = self.load()
        self.assertEqual(month_of(result, JUNE).caused, D("-700000.00"))  # 05/05 + 30
        self.assertEqual(result.indicators.retention_contracts, 0)

    def test_advance_retention_and_settlement(self) -> None:
        contract = self.contract()
        self.certificate(contract, "1000000.00", "700000.00",
                         amortization="250000.00", retention="50000.00")  # fmt: skip
        result = self.load()
        self.assertEqual(month_of(result, MARCH).advances, contract.advance_amount)
        self.assertEqual(month_of(result, SEPTEMBER).retentions, D("50000.00"))  # 31/08 + 30
        self.assertEqual(
            (result.indicators.advance_pending, result.indicators.retention_pending),
            (contract.advance_amount - D("250000.00"), D("50000.00")),
        )
        # La liquidación, sin cantidades: su neto es la devolución (⚑D9).
        make_certificate(self.cw, contract, number=2, start=date(2026, 4, 1),  # type: ignore[arg-type]
                         end=date(2026, 4, 30), settlement=True,
                         totals={"retention_returned": "50000.00", "net": "50000.00"})  # fmt: skip
        result = self.load()
        self.assertEqual(month_of(result, MAY).caused, D("50000.00"))  # 30/04 + 30
        self.assertEqual(result.indicators.retention_pending, D("0.00"))

    def test_the_remaining_schedule_uses_current_dates(self) -> None:
        Task.objects.filter(project=self.cw.project, uid=5).update(
            start=date(2026, 6, 1), finish=date(2026, 7, 31)
        )  # la línea base sigue en marzo
        result = self.load()
        future = {row.month: row.future for row in result.rows if row.future}
        self.assertEqual(set(future), {JULY, AUGUST})  # fin de junio + 30, fin de julio + 30
        self.assertEqual(sum(future.values(), D(0)), D("1800000.00"))
        self.assertEqual(result.notices, ())

    def test_without_progress(self) -> None:
        world, _ = cost_world("Sin avance")
        result = load_cashflow(world.ctx(), world.project, today=TODAY)
        self.assertEqual((result.etc, result.notices), (None, (NO_PROGRESS,)))

    def test_a_cut_in_the_past_ignores_what_came_later(self) -> None:
        """⚑D10: la foto de marzo no ve lo de abril."""
        self.cw.cost("70000.00", date(2026, 4, 5))
        result = self.load(today=date(2026, 3, 31))
        self.assertEqual(sum((row.caused for row in result.rows), D(0)), D("600000.00"))

    def purchase(self, total: str, day: date, *, kind: str = "warehouse", number: int = 1,
                 status: str = "approved", voided_on: date | None = None) -> MaterialPurchase:
        """Una compra de materiales escrita en la BD (sin líneas): solo cuentan su tipo, estado,
        fecha, total y anulación (⚑D12)."""
        world = self.cw.world
        voided = datetime(voided_on.year, voided_on.month, voided_on.day, 15, tzinfo=UTC) \
            if voided_on else None
        return MaterialPurchase.objects.create(
            org=world.org, project=self.cw.project, number=number, kind=kind,
            warehouse=self.warehouse() if kind == "warehouse" else None,
            supplier="Ferretería", document_type="invoice", purchased_on=day,
            total=D(total), status=status, created_by=world.admin, updated_by=world.admin,
            decided_by=world.supervisor, decided_at=datetime(2026, 3, 2, 15, tzinfo=UTC),
            voided_by=world.admin if voided else None, voided_at=voided,
            void_note="Anulada en la prueba" if voided else "",
        )  # fmt: skip

    def warehouse(self) -> Warehouse:
        found = Warehouse.objects.filter(project=self.cw.project).first()
        return found or make_warehouse(self.cw.world, "Almacén")

    def test_warehouse_purchases_are_paid_when_bought(self) -> None:
        """⚑D12 (decisión del usuario del 2026-12-06): la compra a bodega en su fecha + D; la
        anulada resta en su fecha de anulación + D; borradores y rechazadas no cuentan."""
        self.purchase("300000.00", date(2026, 4, 20))  # 20/05
        self.purchase("80000.00", date(2026, 4, 2), number=2,
                      status="voided", voided_on=date(2026, 5, 4))  # +02/05, −03/06  # fmt: skip
        self.purchase("999.00", date(2026, 4, 2), number=3, status="draft")
        self.purchase("999.00", date(2026, 4, 2), number=4, status="rejected")
        result = self.load()
        self.assertEqual(month_of(result, MAY).caused, D("380000.00"))
        self.assertEqual(month_of(result, JUNE).caused, D("-80000.00"))
        self.assertEqual(result.indicators.payable, D("220000.00"))  # 300.000 − 80.000

    def test_consumption_cuts_and_inventory_adjustments_are_not_paid(self) -> None:
        """⚑D12: el material sale de la bodega, ya pagada; tampoco sus reversas."""
        world = self.cw.world
        cut = ConsumptionCut.objects.create(
            org=world.org, project=self.cw.project, number=1, period_start=date(2026, 4, 1),
            period_end=date(2026, 4, 30), created_by=world.admin, updated_by=world.admin,
        )  # fmt: skip
        adjustment = InventoryAdjustment.objects.create(
            org=world.org, project=self.cw.project, number=1, warehouse=self.warehouse(),
            counted_on=date(2026, 4, 30), created_by=world.admin, updated_by=world.admin,
        )  # fmt: skip
        consumed = self.cw.cost("250000.00", date(2026, 4, 30), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=consumed.pk).update(consumption_cut=cut)
        undone = self.cw.cost("-250000.00", date(2026, 5, 5), kind=CostKind.MATERIALS,
                              reverses=consumed)  # fmt: skip
        CostEntry.objects.filter(pk=undone.pk).update(consumption_cut=cut)
        shortage = self.cw.cost("40000.00", date(2026, 4, 30), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=shortage.pk).update(inventory_adjustment=adjustment)
        result = self.load()
        self.assertEqual(sum((row.caused for row in result.rows), D(0)), D("600000.00"))

    def test_a_direct_purchase_is_paid_once_through_the_ledger(self) -> None:
        found = self.purchase("120000.00", date(2026, 4, 20), kind="direct")
        posted = self.cw.cost("120000.00", date(2026, 4, 20), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=posted.pk).update(material_purchase=found)
        self.assertEqual(month_of(self.load(), MAY).caused, D("120000.00"))

    def test_a_cut_in_the_past_ignores_later_purchases_and_voidings(self) -> None:
        """⚑D10 con ⚑D12: al 31/03, la compra de marzo cuenta y su anulación de abril no."""
        self.purchase("80000.00", date(2026, 3, 20), status="voided", voided_on=date(2026, 4, 4))
        self.purchase("50000.00", date(2026, 4, 2), number=2)
        result = self.load(today=date(2026, 3, 31))
        self.assertEqual(month_of(result, APRIL).caused, D("680000.00"))  # 600.000 + 80.000
        self.assertNotIn(MAY, {row.month for row in result.rows})

    def test_a_finished_project_pays_its_estimate(self) -> None:
        """Spec 4, cuadre: EV = BAC, sin retenciones de impuestos y con el anticipo amortizado,
        Σ de todos los pagos (también la retención por devolver) = EAC − consumos de bodega +
        compras a bodega, con EAC = AC directo; la diferencia es el inventario (⚑D12)."""
        world = self.cw.world
        world.approve(quantity_record(world, 5, quantity_row(self.cw.concrete, "6"), hours=24))
        self.cw.cost("100000.00", date(2026, 3, 20), kind=CostKind.PAYROLL)
        contract = self.contract()
        advance = contract.advance_amount
        net = D("4000000.00") - advance - D("200000.00")
        self.certificate(contract, "4000000.00", str(net),
                         amortization=str(advance), retention="200000.00")  # fmt: skip
        self.purchase("500000.00", date(2026, 3, 5))  # a bodega: 500.000
        cut = ConsumptionCut.objects.create(
            org=world.org, project=self.cw.project, number=1, period_start=date(2026, 3, 1),
            period_end=date(2026, 3, 31), created_by=world.admin, updated_by=world.admin,
        )  # fmt: skip
        consumed = self.cw.cost("300000.00", date(2026, 3, 31), kind=CostKind.MATERIALS)
        CostEntry.objects.filter(pk=consumed.pk).update(consumption_cut=cut)  # consumo: 300.000
        result = self.load()
        self.assertEqual(result.etc, D("0.00"))
        # EAC = 600.000 + 100.000 + 4.000.000 + 300.000 = 5.000.000; − 300.000 + 500.000.
        self.assertEqual(sum((row.total for row in result.rows), D(0)), D("5200000.00"))
```

(Imports adicionales de esta prueba por ⚑D12: `ConsumptionCut`, `InventoryAdjustment`, `MaterialPurchase` y `Warehouse` de `suno.core.models`; `make_warehouse` de `suno.materials.tests.factories`. Los campos obligatorios de `InventoryAdjustment` se ajustan a su modelo.)

`make_contract` y `make_certificate` reciben un `ContractWorld`; `ClosingWorld` tiene los mismos atributos que usan (`world`, `budget`), por eso los `# type: ignore[arg-type]`. `approved_at` se fija a mano porque la fábrica pone `timezone.now()` (la fecha real, posterior al `TODAY` de las pruebas).

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/control/tests/test_loader.py suno/cashflow/tests/test_loader.py`
Expected: FAIL (`TypeError: TaskWindow.__init__() got an unexpected keyword argument 'current_start'` y `ModuleNotFoundError: suno.cashflow.loader`).

- [ ] **Step 3: Implementar**

En `server/suno/control/earned_value.py`, `TaskWindow`, después de `order`:

```python
    #: Fechas actuales del cronograma (no la línea base), para el trabajo pendiente del flujo de
    #: caja (costos, pieza 7b, ⚑D6). El control mide con `start`/`finish`.
    current_start: date | None = None
    current_finish: date | None = None
```

En `server/suno/control/loader.py`, al construir `TaskWindow` (después de `order=order,`):

```python
            current_start=start,
            current_finish=finish,
```

`server/suno/cashflow/loader.py`:

```python
"""Lo que el flujo de caja necesita de la BD (costos, pieza 7b, spec 2).

Reutiliza el control: `load_control_input` con costos (BAC, EV, AC directo y los costos
automáticos) y un segundo `compute` con las fechas actuales para el valor planeado restante
(⚑D6). Del libro, una consulta agregada por día y tipo (sin las actas, los cortes de consumo
ni los ajustes de inventario); de las actas, una con sus fechas en el libro (⚑D9); de las
compras a bodega, una (⚑D12); de los contratos, una. Todo hasta `today`, que en la foto del
cierre es el último día del mes (⚑D10).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from django.db.models import Min, Q, Sum
from django.utils import timezone

from suno.closing.months import month_start
from suno.control.actual_cost import EQUIPMENT, TRANSPORT
from suno.control.earned_value import ControlInput, ControlResult, compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH, PeriodRangeError
from suno.core.context import RequestContext
from suno.core.models import (
    CertificateStatus,
    Contract,
    ContractCertificate,
    ContractStatus,
    CostEntry,
    CostKind,
    CostStatus,
    MaterialPurchase,
    MaterialStatus,
    PeriodSnapshot,
    PeriodStatus,
    Project,
    PurchaseKind,
)
from suno.core.scoping import get_organization, scoped_qs

from .calc import Caused, Cashflow, CashflowInput, ContractTerms, compute_cashflow

ZERO = Decimal("0.00")
#: Nómina y tareo: se pagan el mismo día (spec 2.1). Un acta de destajo no (⚑D8).
SAME_DAY_KINDS = frozenset({str(CostKind.PAYROLL), str(CostKind.LABOR)})
AUTOMATIC = frozenset({EQUIPMENT, TRANSPORT})


def current_schedule(data: ControlInput) -> ControlInput:
    """El mismo control con las fechas **actuales** de las tareas y sin costos: la forma del
    trabajo pendiente (spec 2.3, ⚑D6)."""
    tasks = {
        pk: replace(task, start=task.current_start, finish=task.current_finish,
                    from_baseline=False)  # fmt: skip
        for pk, task in data.tasks.items()
    }
    return replace(data, tasks=tasks, costs=None)


def remaining_pv(data: ControlInput) -> list[tuple[date, Decimal]]:
    """Valor planeado posterior al corte, por mes. Un rango imposible cuenta como sin
    cronograma (⚑D7)."""
    try:
        result = compute(current_schedule(data))
    except PeriodRangeError:
        return []
    return [
        (month_start(row.period.start), row.pv)
        for row in result.periods
        if not row.period.measured and row.pv > 0
    ]


def _ledger(ctx: RequestContext, project: Project, today: date) -> list[Caused]:
    """Movimientos aprobados sin acta (incluidas las reversas, con su signo). Sin los de cortes
    de consumo ni ajustes de inventario: la bodega se paga al comprar (⚑D12)."""
    return [
        Caused(day, total, same_day=kind in SAME_DAY_KINDS)
        for day, kind, total in scoped_qs(ctx, CostEntry)
        .filter(
            project=project,
            status=CostStatus.APPROVED,
            certificate__isnull=True,
            consumption_cut__isnull=True,
            inventory_adjustment__isnull=True,
            incurred_on__lte=today,
        )
        .order_by()
        .values("incurred_on", "kind")
        .annotate(total=Sum("amount"))
        .values_list("incurred_on", "kind", "total")
        if total
    ]


def _certificates(
    ctx: RequestContext, project: Project, today: date
) -> tuple[list[Caused], dict[UUID, list[Decimal]]]:
    """El neto de cada acta una vez (y su reversa) y, por contrato, amortización, retención y
    devolución de las actas vigentes al corte (⚑D9)."""
    caused: list[Caused] = []
    balances: dict[UUID, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO, ZERO])
    for (
        contract_id, status, net, amortization, retention, returned, period_end, voided_at,
        posted_on, reversed_on,
    ) in (
        scoped_qs(ctx, ContractCertificate)
        .filter(
            project=project,
            status__in=[str(CertificateStatus.APPROVED), str(CertificateStatus.VOIDED)],
        )
        .annotate(
            posted_on=Min(
                "cost_entries__incurred_on", filter=Q(cost_entries__reverses__isnull=True)
            ),
            reversed_on=Min(
                "cost_entries__incurred_on", filter=Q(cost_entries__reverses__isnull=False)
            ),
        )
        .order_by()
        .values_list(
            "contract_id", "status", "net", "amortization", "retention", "retention_returned",
            "period_end", "voided_at", "posted_on", "reversed_on",
        )
    ):  # fmt: skip
        posted = posted_on or period_end
        if posted > today:
            continue
        if net:
            caused.append(Caused(posted, net))
        undone = reversed_on or (timezone.localtime(voided_at).date() if voided_at else None)
        if status == str(CertificateStatus.VOIDED) and undone is not None and undone <= today:
            if net:
                caused.append(Caused(undone, -net))
            continue
        found = balances[contract_id]
        found[0] += amortization
        found[1] += retention
        found[2] += returned
    return caused, balances


def _warehouse_purchases(ctx: RequestContext, project: Project, today: date) -> list[Caused]:
    """Compras a bodega aprobadas o anuladas (⚑D12, decisión del usuario del 2026-12-06): el
    total en la fecha de la compra y, si se anuló, el mismo total con signo menos en la fecha
    de anulación. Ambas a `+D` (`Caused` sin `same_day`)."""
    caused: list[Caused] = []
    for purchased_on, total, status, voided_at in (
        scoped_qs(ctx, MaterialPurchase)
        .filter(
            project=project,
            kind=str(PurchaseKind.WAREHOUSE),
            status__in=[str(MaterialStatus.APPROVED), str(MaterialStatus.VOIDED)],
            purchased_on__lte=today,
        )
        .order_by()
        .values_list("purchased_on", "total", "status", "voided_at")
    ):
        if not total:
            continue
        caused.append(Caused(purchased_on, total))
        if status == str(MaterialStatus.VOIDED) and voided_at is not None:
            undone = timezone.localtime(voided_at).date()
            if undone <= today:
                caused.append(Caused(undone, -total))
    return caused


def _contracts(
    ctx: RequestContext, project: Project, today: date, balances: dict[UUID, list[Decimal]]
) -> list[ContractTerms]:
    terms: list[ContractTerms] = []
    for pk, approved_at, advance, ends_on in (
        scoped_qs(ctx, Contract)
        .filter(
            project=project,
            status__in=[str(ContractStatus.APPROVED), str(ContractStatus.SETTLED)],
            approved_at__isnull=False,
        )
        .order_by()
        .values_list("pk", "approved_at", "advance_amount", "ends_on")
    ):
        approved_on = timezone.localtime(approved_at).date()
        if approved_on > today:
            continue
        amortized, retained, returned = balances.get(pk, [ZERO, ZERO, ZERO])
        terms.append(ContractTerms(approved_on, advance, amortized, retained, returned, ends_on))
    return terms


def load_cashflow(
    ctx: RequestContext,
    project: Project,
    *,
    today: date,
    control: ControlInput | None = None,
    result: ControlResult | None = None,
) -> Cashflow:
    """El flujo de la obra con corte `today`. El cierre pasa el `ControlInput` (con costos) y el
    resultado que ya calculó (⚑D16); la página los carga aquí. `compute` puede lanzar
    `PeriodRangeError` (la vista muestra el mensaje del control, ⚑D7)."""
    if control is None:
        control = load_control_input(ctx, project, cut=today, kind=MONTH, costs=True)
    if result is None:
        result = compute(control)
    cost = result.cost
    certificates, balances = _certificates(ctx, project, today)
    automatic = [
        Caused(line.day, line.amount, same_day=True)
        for line in (control.costs.lines if control.costs is not None else ())
        if line.origin in AUTOMATIC
    ]
    return compute_cashflow(
        CashflowInput(
            today=today,
            payment_days=get_organization(ctx).payment_days,
            caused=[
                *_ledger(ctx, project, today),
                *certificates,
                *_warehouse_purchases(ctx, project, today),
                *automatic,
            ],
            contracts=_contracts(ctx, project, today, balances),
            bac=cost.bac if cost is not None else ZERO,
            ev=cost.ev if cost is not None else ZERO,
            ac=cost.ac_direct if cost is not None else ZERO,
            remaining_pv=remaining_pv(control),
        )
    )


def last_closed_cashflow(
    ctx: RequestContext, project: Project
) -> tuple[date, dict[str, Any] | None] | None:
    """`(último mes cerrado, clave cashflow de su foto vigente)`; la clave es `None` en una foto
    anterior a la 7b. Lee solo esa clave, no capítulos ni ítems."""
    found: tuple[date, dict[str, Any] | None] | None = (
        scoped_qs(ctx, PeriodSnapshot)
        .filter(
            period__project=project,
            period__status=PeriodStatus.CLOSED,
            superseded_at__isnull=True,
        )
        .order_by("-period__month")
        .values_list("period__month", "data__cashflow")
        .first()
    )
    return found
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/control suno/cashflow`
Expected: PASS. Si el cuadre no da 4.700.000,00, imprimir `[(r.month, r.caused, r.advances, r.retentions, r.future) for r in result.rows]` y revisar contra la cuenta del docstring (600.000 + 100.000 + neto + anticipo + 200.000 de retención = 4.700.000; el EAC = AC directo = 600.000 + 100.000 + 4.000.000).

- [ ] **Step 5: Commit**

```bash
git add server/suno/control server/suno/cashflow
git commit -m "feat(cashflow): loader with current schedule dates, certificates and contracts

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: La foto del cierre guarda el flujo

**Files:**
- Modify: `server/suno/closing/snapshot.py`, `server/suno/closing/services.py`
- Test: `server/suno/closing/tests/test_snapshot.py`, `server/suno/closing/tests/test_services.py`, `server/suno/cashflow/tests/test_loader.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

En `server/suno/closing/tests/test_snapshot.py`, la `meta` esperada de `test_project_values_indices_and_eac` pasa a `"calc_version": "7b.1"`, y una prueba nueva en la misma clase (la que tiene `self.cw` y el helper `self.data`; `compute`, `load_control_input`, `MONTH` y `date` ya están importados):

```python
    def test_the_cash_flow_goes_inside_when_given(self) -> None:
        """Spec 2.6, ⚑D16: dentro de `data`, así entra en la huella."""
        self.assertNotIn("cashflow", self.data(MARCH))
        stored = {"payment_days": 30, "cut": "2026-03-31", "months": []}
        result = compute(load_control_input(self.cw.ctx(), self.cw.project, cut=date(2026, 3, 31),
                                            kind=MONTH, costs=True))  # fmt: skip
        data = snapshot.snapshot_data(result, month=MARCH, previous=None, flows=[],
                                      budget_versions=["v1"], cashflow=stored)  # fmt: skip
        self.assertEqual(data["cashflow"], stored)
```

En `server/suno/closing/tests/test_services.py`, en `test_closing_takes_version_one_and_records_it`, `(1, "7a.1")` pasa a `(1, "7b.1")`, y dos pruebas nuevas en `CloseTests` (usan su `self.close()`):

```python
    def test_the_snapshot_keeps_the_cash_flow_at_the_end_of_the_month(self) -> None:
        """Spec 2.6: calculado al 31/03 (no hoy). Sin trabajo pendiente: el ETC en abril."""
        cashflow = self.close().data["cashflow"]
        self.assertEqual((cashflow["payment_days"], cashflow["cut"], cashflow["etc"]),
                         (30, "2026-03-31", "1800000.00"))  # fmt: skip
        self.assertEqual(
            cashflow["months"],
            [{"month": "2026-04-01", "caused": "600000.00", "advances": "0.00",
              "retentions": "0.00", "future": "1800000.00", "total": "2400000.00"}],
        )  # fmt: skip

    def test_the_snapshot_uses_the_payment_days_of_the_organization(self) -> None:
        Organization.objects.filter(pk=self.cw.world.org.pk).update(payment_days=0)
        months = self.close().data["cashflow"]["months"]
        self.assertEqual(months[0]["month"], "2026-03-01")
```

(importar `Organization` de `suno.core.models` si falta).

En `server/suno/cashflow/tests/test_loader.py`, una clase nueva:

```python
@skip_without_db
class LastClosedCashflowTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))

    def test_the_last_closed_month_with_its_cash_flow_and_none_after_reopening(self) -> None:
        reviewer = self.cw.ctx(self.cw.world.supervisor)
        self.assertIsNone(last_closed_cashflow(reviewer, self.cw.project))
        services.close_period(reviewer, self.cw.project, MARCH)
        month, stored = last_closed_cashflow(reviewer, self.cw.project)  # type: ignore[misc]
        self.assertEqual((month, stored["cut"]), (MARCH, "2026-03-31"))  # type: ignore[index]
        services.reopen_period(self.cw.ctx(), self.cw.project, MARCH, "Faltaba una factura")
        self.assertIsNone(last_closed_cashflow(reviewer, self.cw.project))

    def test_a_snapshot_before_7b_has_no_cash_flow(self) -> None:
        stored_snapshot(self.cw, APRIL, project_flow("0", "0"))
        self.assertEqual(last_closed_cashflow(self.cw.ctx(), self.cw.project), (APRIL, None))
```

(imports: `from suno.cashflow.loader import last_closed_cashflow`, `from suno.closing import services`, `from suno.closing.tests.factories import project_flow, stored_snapshot`.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/closing/tests/test_snapshot.py suno/closing/tests/test_services.py suno/cashflow/tests/test_loader.py`
Expected: FAIL (`unexpected keyword argument 'cashflow'`, `'7a.1' != '7b.1'`, `KeyError: 'cashflow'`).

- [ ] **Step 3: Implementar**

En `server/suno/closing/snapshot.py`: `CALC_VERSION = "7b.1"` (con el comentario `#: 7b.1: la foto trae la clave "cashflow" (costos, pieza 7b, spec 2.6).`); `snapshot_data` gana el parámetro `cashflow: Mapping[str, Any] | None = None` (después de `budget_versions`) y termina:

```python
    data = {
        "meta": {...},  # igual que hoy
        "project": project,
        "chapters": [...],  # igual que hoy
        "items": [...],  # igual que hoy
    }
    if cashflow is not None:
        # Costos, pieza 7b (spec 2.6): el flujo proyectado al último día del mes.
        data["cashflow"] = dict(cashflow)
    return data
```

(es decir, el `return {...}` actual se asigna a `data` sin tocar su contenido).

En `server/suno/closing/services.py`, imports:

```python
from suno.cashflow.calc import to_snapshot
from suno.cashflow.loader import load_cashflow
```

y en `close_period` el bloque del control y la foto queda:

```python
        cut = month_end(month)
        try:
            control = load_control_input(ctx, project, cut=cut, kind=MONTH, costs=True)
            result = compute(control)
        except PeriodRangeError as exc:
            raise ClosingRejected([range_message(exc)]) from exc
        data = snapshot_data(
            result,
            month=month,
            previous=current_data(ctx, project, add_months(month, -1)),
            flows=current_flows(ctx, project, [add_months(month, -2), add_months(month, -1)]),
            budget_versions=[str(version.pk) for version in versions],
            # Pieza 7b (⚑D16): el mismo control, sin cargarlo otra vez.
            cashflow=to_snapshot(
                load_cashflow(ctx, project, today=cut, control=control, result=result)
            ),
        )
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/closing suno/cashflow`
Expected: PASS (incluida `test_budget_versions_are_read_before_the_control_is_loaded`, que sigue viendo `["versions", "load"]`).

- [ ] **Step 5: Commit**

```bash
git add server/suno/closing server/suno/cashflow
git commit -m "feat(closing): store the projected cash flow in the monthly snapshot (7b.1)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: Gráfica del flujo (puro)

**Files:**
- Create: `server/suno/cashflow/chart.py`
- Test: `server/suno/cashflow/tests/test_chart.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/cashflow/tests/test_chart.py`:

```python
"""Gráfica del flujo de caja (costos, pieza 7b, spec 3, ⚑D19). Puro."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

from django.test import SimpleTestCase

from suno.cashflow.calc import MonthRow
from suno.cashflow.chart import COORD, build_chart
from suno.equipment.charts import money_axis

ZERO = D("0.00")


def month(number: int, total: str, cumulative: str, *, current: bool = False) -> MonthRow:
    value = D(total)
    return MonthRow(date(2026, number, 1), value, ZERO, ZERO, ZERO, value, D(cumulative),
                    past=False, current=current)  # fmt: skip


class ChartTests(SimpleTestCase):
    def test_nothing_to_draw(self) -> None:
        self.assertIsNone(build_chart([]))

    def test_bars_on_their_axis_and_the_cumulative_on_its_own(self) -> None:
        rows = [month(5, "100.00", "100.00"), month(6, "300.00", "400.00", current=True),
                month(7, "-50.00", "350.00"), month(8, "0.00", "350.00")]  # fmt: skip
        chart = build_chart(rows)
        assert chart is not None  # noqa: S101 (prueba)
        bars_top = money_axis(D("300.00")).maximum
        line_top = money_axis(D("400.00")).maximum
        self.assertEqual(chart.bars[1].y, (100 - D("300.00") / bars_top * 100).quantize(COORD))
        self.assertEqual(chart.bars[2].height, D("0.00"))  # un mes negativo, en el piso
        self.assertEqual((chart.bars[0].x, chart.bars[0].width), (D("3.75"), D("17.50")))
        first = (100 - D("100.00") / line_top * 100).quantize(COORD)
        self.assertTrue(chart.line.startswith(f"12.50,{first} "))
        self.assertEqual(chart.current_x, D("37.50"))
        self.assertEqual([text for _, text in chart.x_labels][0], "May-2026")
        self.assertFalse(chart.dot)

    def test_one_month_is_a_dot(self) -> None:
        chart = build_chart([month(5, "100.00", "100.00")])
        assert chart is not None  # noqa: S101 (prueba)
        self.assertTrue(chart.dot)
        self.assertEqual(chart.line.split(" ")[0], chart.line.split(" ")[1])
```

(`assert … # noqa: S101` en pruebas sigue a `closing/tests/test_chart.py`.)

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/cashflow/tests/test_chart.py`
Expected: FAIL (`ModuleNotFoundError: suno.cashflow.chart`).

- [ ] **Step 3: Implementar**

`server/suno/cashflow/chart.py`:

```python
"""Gráfica del flujo de caja (costos, pieza 7b, spec 3, ⚑D19). Puro: coordenadas ya calculadas.

SVG con `viewBox` 0-100 y `preserveAspectRatio="none"`, como la evolución de los cierres: una
barra por mes con el total (eje izquierdo), la línea del acumulado con su propia escala (rótulo
a la derecha) y una línea vertical en el mes en curso. Un mes con total negativo (reversas) se
pinta en el piso: la tabla lleva el valor.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from suno.closing.months import label
from suno.equipment.charts import money_axis

from .calc import MonthRow

HUNDRED = Decimal(100)
COORD = Decimal("0.01")
ONE = Decimal(1)
ZERO = Decimal(0)
#: Parte del ancho del mes que ocupa la barra.
BAR_SHARE = Decimal("0.7")


@dataclass(frozen=True)
class Bar:
    x: Decimal
    width: Decimal
    y: Decimal
    height: Decimal
    past: bool
    label: str
    total: Decimal


@dataclass(frozen=True)
class CashChart:
    bars: tuple[Bar, ...]
    line: str
    #: Un solo mes: `line` repite la coordenada y se pinta como punto (`cf-dot`).
    dot: bool
    bars_top: str
    line_top: str
    x_labels: tuple[tuple[Decimal, str], ...]
    current_x: Decimal | None


def _axis(raw: Decimal) -> tuple[Decimal, str]:
    axis = money_axis(max(raw, ONE))
    text = f"{axis.ticks[-1][1]} {axis.unit}".strip() if axis.ticks else ""
    return axis.maximum, text


def _y(value: Decimal, top: Decimal) -> Decimal:
    return min(HUNDRED, max(ZERO, HUNDRED - value / top * HUNDRED)).quantize(COORD)


def build_chart(rows: Sequence[MonthRow]) -> CashChart | None:
    if not rows:
        return None
    slot = HUNDRED / len(rows)
    bars_max, bars_top = _axis(max(row.total for row in rows))
    line_max, line_top = _axis(max(row.cumulative for row in rows))
    bars: list[Bar] = []
    coords: list[str] = []
    labels: list[tuple[Decimal, str]] = []
    current_x: Decimal | None = None
    for index, row in enumerate(rows):
        left = slot * index
        center = (left + slot / 2).quantize(COORD)
        y = _y(row.total, bars_max)
        bars.append(
            Bar(
                x=(left + slot * (ONE - BAR_SHARE) / 2).quantize(COORD),
                width=(slot * BAR_SHARE).quantize(COORD),
                y=y,
                height=(HUNDRED - y).quantize(COORD),
                past=row.past,
                label=label(row.month),
                total=row.total,
            )
        )
        coords.append(f"{center},{_y(row.cumulative, line_max)}")
        labels.append((center, label(row.month)))
        if row.current:
            current_x = center
    dot = len(coords) == 1
    return CashChart(
        bars=tuple(bars),
        line=f"{coords[0]} {coords[0]}" if dot else " ".join(coords),
        dot=dot,
        bars_top=bars_top,
        line_top=line_top,
        x_labels=tuple(labels),
        current_x=current_x,
    )
```

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/cashflow/tests/test_chart.py`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/cashflow/chart.py server/suno/cashflow/tests/test_chart.py
git commit -m "feat(cashflow): monthly bars and cumulative line chart

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: Pestaña "Flujo de caja" y Excel

**Files:**
- Create: `server/suno/cashflow/export.py`, `server/suno/cashflow/views.py`, `server/suno/cashflow/urls.py`, `server/suno/core/templates/suno/cashflow/dashboard.html`, `server/suno/core/templates/suno/cashflow/_chart.html`
- Modify: `server/config/urls.py`, `server/suno/core/templates/suno/projects/_header.html`, `server/suno/core/templates/suno/projects/base.html`, `server/suno/core/static/suno/css/projects.css`
- Test: `server/suno/cashflow/tests/test_views.py`

- [ ] **Step 1: Escribir las pruebas que fallan**

`server/suno/cashflow/tests/test_views.py`:

```python
"""Pestaña "Flujo de caja" de la obra y su Excel (costos, pieza 7b, spec 3)."""

from __future__ import annotations

import io
import unittest
import zipfile
from datetime import date
from unittest import mock

from django.test import TestCase

from suno.authn.tests.factories import make_user
from suno.closing.tests.factories import TODAY, closing_world, stored_snapshot
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Organization, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CashflowPageTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cw = closing_world()
        self.cw.cost("600000.00", date(2026, 3, 12))
        self.base = f"/plataforma/proyectos/{self.cw.project.pk}/flujo/"
        self.client.force_login(self.cw.viewer)  # Consulta de Costos: ve y exporta

    def test_the_page_with_cards_chart_table_notice_and_note(self) -> None:
        response = self.client.get(self.base)
        self.assertContains(response, 'aria-current="page">Flujo de caja</a>', html=False)
        for text in ("Pagos de los próximos 3 meses", "Por pagar estimado", "Mes pico",
                     "Retenciones por devolver", "Desviación frente al último cierre",
                     "Abr-2026", "Jun-2026", "1.800.000",
                     "El cronograma no tiene trabajo pendiente",
                     "Pagos esperados según Días de pago (30 días). SUNO no registra pagos."):
            with self.subTest(text=text):
                self.assertContains(response, text)  # fmt: skip
        self.assertContains(response, 'class="cf-chart"', html=False)
        self.assertContains(response, "15/05/2026")  # fecha de corte de la cabecera

    def test_the_deviation_against_the_last_close(self) -> None:
        stored_snapshot(self.cw, date(2026, 4, 1), {"cashflow": {"months": [
            {"month": "2026-05-01", "total": "0.00"},
            {"month": "2026-06-01", "total": "1500000.00"},
        ]}})  # fmt: skip
        response = self.client.get(self.base)
        self.assertContains(response, "Abr-2026")
        self.assertContains(response, "300.000")  # 1.800.000 hoy − 1.500.000 proyectado
        self.assertContains(response, "20,0 %")

    def test_the_tab_and_the_page_only_for_costs_readers(self) -> None:
        tab = f'href="{self.base}"'
        self.assertContains(self.client.get(f"/plataforma/proyectos/{self.cw.project.pk}/"), tab)
        reader = make_user(self.cw.world.org, username="sin-costos", role=Role.VIEWER)
        self.client.force_login(reader)
        self.assertNotContains(self.client.get(f"/plataforma/proyectos/{self.cw.project.pk}/"), tab)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(f"{self.base}flujo.xlsx").status_code, 404)

    def test_another_organization_gets_404(self) -> None:
        other = closing_world("Otra")
        self.client.force_login(other.world.admin)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.get(f"{self.base}flujo.xlsx").status_code, 404)

    def test_the_payment_days_come_from_the_organization(self) -> None:
        Organization.objects.filter(pk=self.cw.world.org.pk).update(payment_days=0)
        self.assertContains(self.client.get(self.base), "(0 días)")

    def test_export_two_sheets_audited(self) -> None:
        response = self.client.get(f"{self.base}flujo.xlsx")
        self.assertEqual(response.status_code, 200)
        self.assertIn('filename="flujo-', response["Content-Disposition"])
        self.assertIn('-2026-05-15.xlsx"', response["Content-Disposition"])
        book = zipfile.ZipFile(io.BytesIO(response.content))
        workbook = book.read("xl/workbook.xml").decode()
        self.assertIn('name="Flujo"', workbook)
        self.assertIn('name="Indicadores"', workbook)
        self.assertIn("2026-06", book.read("xl/worksheets/sheet1.xml").decode())
        event = AuditEvent.objects.get(action=AuditAction.CASHFLOW_EXPORTED)
        self.assertEqual(
            (event.target, event.metadata),
            (f"project:{self.cw.project.pk}", {"cut": "2026-05-15", "payment_days": 30}),
        )
```

- [ ] **Step 2: Correr y ver que fallan**

Run: `bash infra/scripts/test_docker.sh suno/cashflow/tests/test_views.py`
Expected: FAIL (404 en `/flujo/`).

- [ ] **Step 3: Implementar**

`server/suno/cashflow/export.py`:

```python
"""Excel del flujo de caja (costos, pieza 7b, spec 3, ⚑D20). Montos como número, como
`closing.export`; todo pasa por `safe_cell`. La vista registra `cashflow.exported`."""

from __future__ import annotations

from suno.backoffice.export import safe_cell, to_xlsx_book
from suno.closing.months import label

from .calc import Cashflow, Deviation, MonthRow

FLOW_HEADER = [
    "mes", "pagos_causado", "anticipos", "devolucion_retenciones", "pagos_futuros", "total",
    "acumulado", "estado",
]  # fmt: skip


def _state(row: MonthRow) -> str:
    if row.current:
        return "en curso"
    return "pasado" if row.past else "futuro"


def workbook(flow: Cashflow, found: Deviation | None) -> bytes:
    rows = [
        [
            safe_cell(value)
            for value in (
                f"{row.month:%Y-%m}", float(row.caused), float(row.advances),
                float(row.retentions), float(row.future), float(row.total),
                float(row.cumulative), _state(row),
            )
        ]  # fmt: skip
        for row in flow.rows
    ]
    ind = flow.indicators
    indicators: list[tuple[str, object]] = [
        ("Corte", flow.today.isoformat()),
        ("Días de pago", flow.payment_days),
        *((f"Pagos de {label(month)}", float(total)) for month, total in ind.next_months),
        ("Pagos de los próximos 3 meses", float(ind.next_total)),
        ("Resto de este mes", float(ind.rest_of_month)),
        ("Por pagar estimado", float(ind.payable)),
        ("Mes pico", label(ind.peak_month) if ind.peak_month else ""),
        ("Valor del mes pico", float(ind.peak_total) if ind.peak_total is not None else None),
        ("Retenciones por devolver", float(ind.retention_pending)),
        ("Contratos con retención por devolver", ind.retention_contracts),
        ("Anticipos por amortizar", float(ind.advance_pending)),
        ("Contratos con anticipo por amortizar", ind.advance_contracts),
        ("Costo por ejecutar (ETC)", float(flow.etc) if flow.etc is not None else None),
    ]
    if found is not None:
        indicators += [
            ("Último mes cerrado", label(found.closed_month)),
            ("Proyectado en el cierre", float(found.projected)),
            ("Proyectado hoy", float(found.now)),
            ("Desviación", float(found.diff)),
            ("Desviación %", float(found.pct) if found.pct is not None else None),
        ]
    return to_xlsx_book(
        [
            ("Flujo", FLOW_HEADER, rows),
            ("Indicadores", ["indicador", "valor"],
             [[safe_cell(name), safe_cell(value)] for name, value in indicators]),
        ]  # fmt: skip
    )
```

`server/suno/cashflow/views.py`:

```python
"""Pestaña "Flujo de caja" de la obra (costos, pieza 7b, spec 3).

Acceso: el de Costos (`get_costs_project`, 404 por RD-11); exportar pide `can_export_costs`
(403, ⚑D18). Se calcula al abrir, con corte hoy, como el Control.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.views.decorators.http import require_GET

from suno.closing.months import label
from suno.control.periods import PeriodRangeError, range_message
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.download import content_disposition
from suno.core.models import Project
from suno.core.policies import can_export_costs
from suno.costs.access import get_costs_project
from suno.projects.views import _ctx, _project_context, _render

from .calc import Cashflow, Deviation, deviation
from .chart import build_chart
from .export import workbook
from .loader import last_closed_cashflow, load_cashflow

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TEMPLATE = "suno/cashflow/dashboard.html"


def _deviation(ctx: RequestContext, project: Project, flow: Cashflow) -> Deviation | None:
    found = last_closed_cashflow(ctx, project)
    return None if found is None else deviation(flow, *found)


@login_required(login_url="platform_login")
@require_GET
def dashboard(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    today = timezone.localdate()
    context: dict[str, Any] = {
        **_project_context(ctx, project),
        "tab": "cashflow",
        "header_cut": today,
        "can_export": can_export_costs(ctx, project),
    }
    try:
        flow = load_cashflow(ctx, project, today=today)
    except PeriodRangeError as exc:
        return _render(request, ctx, TEMPLATE, {**context, "range_error": range_message(exc)})
    found = _deviation(ctx, project, flow)
    ind = flow.indicators
    return _render(
        request,
        ctx,
        TEMPLATE,
        {
            **context,
            "flow": flow,
            "rows": [(label(row.month), row) for row in flow.rows],
            "next_months": [(label(month), total) for month, total in ind.next_months],
            "peak_label": label(ind.peak_month) if ind.peak_month else "",
            "deviation": found,
            "closed_label": label(found.closed_month) if found else "",
            "deviation_months": (
                f"{label(found.months[0])} a {label(found.months[-1])}" if found else ""
            ),
            "chart": build_chart(flow.rows),
        },
    )


@login_required(login_url="platform_login")
@require_GET
def export(request: HttpRequest, project_id: UUID) -> HttpResponse:
    ctx = _ctx(request)
    project = get_costs_project(ctx, project_id)
    if not can_export_costs(ctx, project):
        raise PermissionDenied
    today = timezone.localdate()
    try:
        flow = load_cashflow(ctx, project, today=today)
    except PeriodRangeError:
        return redirect("cashflow:dashboard", project_id=project.pk)
    content = workbook(flow, _deviation(ctx, project, flow))
    with transaction.atomic():
        audit.record(
            ctx,
            action=AuditAction.CASHFLOW_EXPORTED,
            target=f"project:{project.pk}",
            metadata={"cut": today.isoformat(), "payment_days": flow.payment_days},
        )
    response = HttpResponse(content, content_type=XLSX_TYPE)
    response["Content-Disposition"] = content_disposition(
        f"flujo-{project.code or project.name}-{today:%Y-%m-%d}", ".xlsx", fallback="flujo"
    )
    return response
```

`server/suno/cashflow/urls.py`:

```python
"""Montadas bajo `plataforma/proyectos/<uuid:project_id>/flujo/` (config/urls.py, ⚑D17)."""

from django.urls import path

from . import views

app_name = "cashflow"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("flujo.xlsx", views.export, name="xlsx"),
]
```

En `server/config/urls.py`, después del bloque de `cierres/`:

```python
    path(
        "plataforma/proyectos/<uuid:project_id>/flujo/",
        include("suno.cashflow.urls"),
    ),
```

En `server/suno/core/templates/suno/projects/_header.html`, después de la línea de "Cierres":

```html
      {% if can_view_costs %}<a href="{% url 'cashflow:dashboard' project.pk %}" {% if tab == "cashflow" %}aria-current="page"{% endif %}>Flujo de caja</a>{% endif %}
```

`server/suno/core/templates/suno/cashflow/_chart.html`:

```html
{% load money_tags %}
<figure class="cf-chart">
  <figcaption>Pagos esperados por mes y acumulado</figcaption>
  <div class="cf-plot">
    <span class="cf-top">{{ chart.bars_top }}</span>
    <span class="cf-top cf-top-right">Acumulado: {{ chart.line_top }}</span>
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="Pagos esperados por mes y acumulado; los valores están en la tabla Meses">
      {% for bar in chart.bars %}<rect class="cf-bar{% if bar.past %} cf-past{% endif %}" x="{{ bar.x|stringformat:'s' }}" y="{{ bar.y|stringformat:'s' }}" width="{{ bar.width|stringformat:'s' }}" height="{{ bar.height|stringformat:'s' }}"><title>{{ bar.label }}: {{ bar.total|money }}</title></rect>{% endfor %}
      {% if chart.current_x is not None %}<line class="cf-now" x1="{{ chart.current_x|stringformat:'s' }}" x2="{{ chart.current_x|stringformat:'s' }}" y1="0" y2="100" vector-effect="non-scaling-stroke"/>{% endif %}
      <polyline class="cf-cum{% if chart.dot %} cf-dot{% endif %}" points="{{ chart.line }}" fill="none" vector-effect="non-scaling-stroke"/>
    </svg>
  </div>
  <ol class="cf-x{% if chart.x_labels|length > 12 %} cf-dense{% endif %}">{% for x, text in chart.x_labels %}<li style="left: {{ x|stringformat:'s' }}%">{{ text }}</li>{% endfor %}</ol>
  <ul class="cf-legend"><li><span class="cf-key-bar"></span>Pagos del mes</li><li><span class="cf-key-cum"></span>Acumulado</li><li><span class="cf-key-now"></span>Mes en curso</li></ul>
</figure>
```

`server/suno/core/templates/suno/cashflow/dashboard.html`:

```html
{% extends "suno/projects/base.html" %}
{% load money_tags %}
{% block title %}Flujo de caja · {{ project.name }}{% endblock %}
{% block content %}
{% include "suno/projects/_header.html" %}
{% if range_error %}<div class="cl-block" role="alert">{{ range_error }}</div>{% else %}
<section class="cl-panel" aria-labelledby="cf-title">
  <div class="cl-head">
    <h2 id="cf-title">Flujo de caja proyectado</h2>
    {% if can_export %}<a class="button secondary" href="{% url 'cashflow:xlsx' project.pk %}">Exportar (Excel)</a>{% endif %}
  </div>
  <p class="cl-note">Pagos esperados según Días de pago ({{ flow.payment_days }} día{{ flow.payment_days|pluralize }}). SUNO no registra pagos.</p>
  {% for notice in flow.notices %}<p class="cl-warn">{{ notice }}</p>{% endfor %}
  <div class="cl-metrics">
    <article>
      <span>Pagos de los próximos 3 meses</span>
      <strong>{{ flow.indicators.next_total|money }}</strong>
      <ul class="cf-detail">{% for text, total in next_months %}<li>{{ text }}: {{ total|money }}</li>{% endfor %}<li>Resto de este mes: {{ flow.indicators.rest_of_month|money }}</li></ul>
    </article>
    <article><span>Por pagar estimado</span><strong>{{ flow.indicators.payable|money }}</strong><small class="cl-note">Lo causado y las actas con pago después de hoy.</small></article>
    <article><span>Mes pico</span>{% if peak_label %}<strong>{{ flow.indicators.peak_total|money }}</strong><small>{{ peak_label }}</small>{% else %}<strong>—</strong>{% endif %}</article>
    <article>
      <span>Retenciones por devolver</span><strong>{{ flow.indicators.retention_pending|money }}</strong><small>{{ flow.indicators.retention_contracts }} contrato{{ flow.indicators.retention_contracts|pluralize }}</small>
      <span>Anticipos por amortizar</span><strong>{{ flow.indicators.advance_pending|money }}</strong><small>{{ flow.indicators.advance_contracts }} contrato{{ flow.indicators.advance_contracts|pluralize }}</small>
    </article>
    <article>
      <span>Desviación frente al último cierre</span>
      {% if deviation %}<strong>{{ deviation.diff|money }}{% if deviation.pct is not None %} ({{ deviation.pct|floatformat:1 }} %){% endif %}</strong><small>{{ deviation_months }}: proyectado en el cierre de {{ closed_label }} {{ deviation.projected|money }}, hoy {{ deviation.now|money }}</small>{% else %}<strong>—</strong><small>Sin un cierre con flujo de caja.</small>{% endif %}
    </article>
  </div>
</section>
<section class="cl-panel" aria-labelledby="cf-chart-title">
  <h2 id="cf-chart-title">Pagos por mes</h2>
  {% if chart %}{% include "suno/cashflow/_chart.html" %}{% else %}<p class="cl-empty">La obra todavía no tiene pagos esperados.</p>{% endif %}
</section>
<section class="cl-panel" aria-labelledby="cf-months">
  <h2 id="cf-months">Meses</h2>
  {% if rows %}
  <div class="pj-scroll">
    <table class="cl-table cl-nowrap">
      <thead><tr><th scope="col">Mes</th><th scope="col" class="num">Pagos de lo causado</th><th scope="col" class="num">Anticipos</th><th scope="col" class="num">Devolución de retenciones</th><th scope="col" class="num">Pagos futuros</th><th scope="col" class="num">Total</th><th scope="col" class="num">Acumulado</th></tr></thead>
      <tbody>
      {% for text, row in rows %}
        <tr{% if row.current %} class="cf-current"{% endif %}>
          <th scope="row">{{ text }}{% if row.current %} <small>(en curso)</small>{% elif row.past %} <small>(pasado)</small>{% endif %}</th>
          <td class="num">{{ row.caused|money }}</td>
          <td class="num">{{ row.advances|money }}</td>
          <td class="num">{{ row.retentions|money }}</td>
          <td class="num">{{ row.future|money }}</td>
          <td class="num">{{ row.total|money }}</td>
          <td class="num">{{ row.cumulative|money }}</td>
        </tr>
      {% endfor %}
      </tbody>
    </table>
  </div>
  {% else %}<p class="cl-empty">La obra todavía no tiene pagos esperados.</p>{% endif %}
</section>
{% endif %}
{% endblock %}
```

(`floatformat:1` da "20,0" con la configuración regional del repo, como `pv_share` en `control/dashboard.html`.)

En `server/suno/core/static/suno/css/projects.css`, al final del bloque `cl-*` (antes del `@media (max-width: 640px)`):

```css
/* Costos, pieza 7b: flujo de caja (⚑D19). */
.cf-detail { list-style: none; margin: 8px 0 0; padding: 0; font-size: 13px; color: var(--suno-muted); }
.cf-chart { margin: 0 0 20px; }
.cf-plot { position: relative; height: 224px; border-left: 1px solid var(--suno-line); border-right: 1px solid var(--suno-line); border-bottom: 1px solid var(--suno-line); }
.cf-plot svg { width: 100%; height: 100%; display: block; }
.cf-top { position: absolute; top: 0; left: 4px; font-size: 12px; color: var(--suno-muted); }
.cf-top-right { left: auto; right: 4px; }
.cf-bar { fill: var(--chart-petrol); }
.cf-bar.cf-past { fill: var(--chart-steel); }
.cf-cum { stroke: var(--chart-amber); stroke-width: 2; }
.cf-cum.cf-dot { stroke-width: 8; stroke-linecap: round; }
.cf-now { stroke: var(--suno-muted); stroke-dasharray: 4 3; stroke-width: 1; }
.cf-x { position: relative; list-style: none; margin: 0; padding: 0; height: 20px; font-size: 12px; color: var(--suno-muted); }
.cf-x li { position: absolute; transform: translateX(-50%); white-space: nowrap; }
.cf-dense li:nth-child(even) { display: none; }
.cf-legend { display: flex; flex-wrap: wrap; gap: 16px; list-style: none; padding: 0; font-size: 13px; }
.cf-legend span { display: inline-block; width: 16px; margin-right: 4px; vertical-align: middle; }
.cf-key-bar { height: 8px; background: var(--chart-petrol); }
.cf-key-cum { height: 2px; background: var(--chart-amber); }
.cf-key-now { height: 0; border-top: 1px dashed var(--suno-muted); }
.cl-table tr.cf-current th, .cl-table tr.cf-current td { background: var(--suno-cream); }
```

y dentro del `@media (max-width: 640px)` existente:

```css
  .cf-x li:nth-child(even) { display: none; }
  .cf-dense li:not(:nth-child(4n+1)) { display: none; }
  .cf-plot { height: 160px; }
```

En `server/suno/core/templates/suno/projects/base.html`: `projects.css?v=20261205-cashflow-v1`.

- [ ] **Step 4: Correr y ver que pasan**

Run: `bash infra/scripts/test_docker.sh suno/cashflow suno/closing/tests/test_views.py suno/projects`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add server/suno/cashflow server/config/urls.py server/suno/core/templates server/suno/core/static/suno/css/projects.css
git commit -m "feat(cashflow): project cash flow tab with indicators, chart, table and Excel

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: Prueba de carga

**Files:**
- Create: `server/suno/cashflow/tests/test_performance.py`

Umbral (spec 4, ⚑D21): la página de una obra de 5000 ítems y 24 meses en menos de 1 s (2 s con `CI=true`), la mejor de 3 tras una de calentamiento.

- [ ] **Step 1: Escribir la prueba**

```python
"""Carga del flujo de caja (costos, pieza 7b, spec 4, ⚑D21): la página de una obra de 5000 ítems
y 24 meses en menos de 1 s (2 s con `CI=true`); la mejor de 3 tras una de calentamiento, como
`control/tests/test_performance.py`."""

from __future__ import annotations

import os
import time
import unittest
from datetime import date, timedelta
from unittest import mock

from django.db.models import F
from django.test import TestCase

from suno.closing.tests.test_performance import plan_every_item
from suno.control.tests.test_performance import add_cost_entries, build_large_project
from suno.core.models import Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.projects.tests.factories import FieldWorld, make_field_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

LIMIT_SECONDS = 2.0 if os.environ.get("CI") == "true" else 1.0
MEASUREMENTS = 3
TODAY = date(2026, 1, 30)


@skip_without_db
class CashflowLoadTests(TestCase):
    world: FieldWorld

    @classmethod
    def setUpTestData(cls) -> None:
        cls.world = make_field_world("Carga del flujo")
        build_large_project(cls.world, chapters=50, items_per_chapter=100)
        plan_every_item(cls.world)
        add_cost_entries(cls.world)
        # Pagos desde febrero de 2025; las fechas actuales se corren 180 días (la línea base
        # no): trabajo pendiente hasta fin de 2026 y 24 meses en la tabla.
        Task.objects.filter(project=cls.world.project, uid__gte=1000).update(
            finish=F("finish") + timedelta(days=180)
        )

    def test_page_with_5000_items_and_24_months_under_a_second(self) -> None:
        self.client.force_login(self.world.admin)
        url = f"/plataforma/proyectos/{self.world.project.pk}/flujo/"
        with mock.patch("django.utils.timezone.localdate", return_value=TODAY):
            first = self.client.get(url)  # calienta
            self.assertEqual(first.status_code, 200)
            self.assertGreaterEqual(len(first.context["rows"]), 24)
            timings = []
            for _ in range(MEASUREMENTS):
                started = time.perf_counter()
                response = self.client.get(url)
                timings.append(time.perf_counter() - started)
                self.assertEqual(response.status_code, 200)
        best = min(timings)
        self.assertLess(best, LIMIT_SECONDS, f"la página tardó {best:.3f} s (mejor de {timings})")
```

- [ ] **Step 2: Correr con la salida de tiempos**

```bash
bash infra/scripts/test_docker.sh suno/cashflow/tests/test_performance.py suno/closing/tests/test_performance.py -s
```

Expected: PASS; anotar el tiempo de la página y el de la foto de 7a (con la clave nueva sigue < 3 s). Si la página pasa de 1 s: perfilar (`cProfile` sobre `load_cashflow`) y optimizar (lo más probable: el segundo `compute`; se puede saltar si ningún `TaskWindow` tiene `current_finish` posterior a hoy). No subir el umbral sin preguntar.

- [ ] **Step 3: Commit**

```bash
git add server/suno/cashflow/tests/test_performance.py
git commit -m "test(cashflow): load test for 5000 items and 24 months

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: Cierre de la pieza: suite, revisión visual, documentación y bitácora

**Files:**
- Create: `docs/adr/0043-flujo-de-caja-proyectado.md`
- Modify: `docs/adr/README.md`, `docs/arquitectura/componentes.md`, `docs/arquitectura/modelo-datos-costos.md`, `docs/arquitectura/flujos.md`, `plans/suno-progreso.md`, `plans/2026-12-05-costos-pieza7b-flujo-design.md` (anexo de decisiones)

- [ ] **Step 1: Suite completa y compuertas**

```bash
bash infra/scripts/test_docker.sh
bash infra/scripts/test_docker.sh --cmd "ruff check . && ruff format --check ."
bash infra/scripts/test_docker.sh --cmd "mypy . --config-file pyproject.toml"
bash infra/scripts/test_docker.sh --cmd "python manage.py makemigrations --check --dry-run"
bash infra/scripts/test_docker.sh --cmd "bandit -c pyproject.toml -r suno"
bash infra/scripts/test_docker.sh --cmd "python manage.py migrate core 0033_closing && python manage.py migrate core 0034_organization_payment_days"
```

Expected: todo verde (salvo las fallas conocidas de la Task 0); migración hacia atrás y adelante sin errores. Anotar el número de pruebas y la duración.

- [ ] **Step 2: Revisión visual a 1440 y 390 px**

Levantar la app contra el Postgres de pruebas, como en la 7a:

```bash
bash infra/scripts/test_docker.sh --cmd "python manage.py migrate -v 0 && python manage.py bootstrap_demo --org-name 'SUNO Demo' --username agente-demo --password 'Revision-visual-2026' && python manage.py shell -c \"from suno.core.models import AppUser, Membership, Organization, Role; org = Organization.objects.get(name='SUNO Demo'); user = AppUser.objects.create_user(username='admin-demo', email='admin-demo@example.com', password='Revision-visual-2026', org=org); Membership.objects.create(org=org, user=user, role=Role.ADMIN)\" && python manage.py seed_control_demo"
MSYS_NO_PATHCONV=1 docker run --rm -d --name suno-cashflow-web --network suno-test -p 8000:8000 -v "$(cd server && pwd -W):/app" -v suno-test-venv:/venv -w /app -e POSTGRES_HOST=suno-test-db -e POSTGRES_PASSWORD=test -e PATH="/venv/bin:/usr/local/bin:/usr/bin:/bin" python:3.12-slim sh -c "python manage.py runserver 0.0.0.0:8000"
```

Entrar en `http://localhost:8000/plataforma/ingresar/` como `admin-demo` y capturar con Playwright (o Edge headless) a 1440 px y a 390 px (a 390 px dentro de un iframe si el navegador no baja de 496 px). Cerrar un mes desde la pestaña Cierres para tener la desviación. Mirar:

1. "Flujo de caja" de la obra: tarjetas, gráfica (barras, línea del acumulado, marca del mes en curso, rótulos de los dos ejes), tabla, aviso y nota; con y sin cierre previo.
2. "Organización": formulario, error con 200, mensaje de guardado, enlace activo en la barra lateral.
3. La cabecera del proyecto con la pestaña nueva (que no se salga del ancho a 390 px).

Criterios: nada se sale del ancho a 390 px (la tabla se desplaza dentro de `pj-scroll`); las etiquetas del eje x no se enciman; las tarjetas se leen en una columna a 390 px; foco visible en el campo y el botón. Corregir en `projects.css` o en la plantilla y volver a mirar. Al terminar: `docker rm -f suno-cashflow-web` y `bash infra/scripts/test_docker.sh --down`.

- [ ] **Step 3: ADR-0043**

`docs/adr/0043-flujo-de-caja-proyectado.md`, con el formato de los ADR vecinos (Estado, Contexto, Decisión, Consecuencias, Alternativas, Fuentes):

- **Decisión:** flujo de pagos **esperados** por obra (SUNO no registra pagos), solo egresos; un solo "Días de pago" por organización; lo causado `+D` (nómina y tareo el mismo día, actas por su neto), anticipo al aprobar el contrato, retención por devolver al fin del contrato `+D`; costo futuro = ETC (EAC por CPI − AC directo) menos el anticipo por amortizar, repartido con el PV restante de las fechas **actuales** del cronograma; la proyección se guarda en la foto del cierre (`CALC_VERSION 7b.1`) y la desviación se mide contra ella.
- **Decisión (materiales, ⚑D12 del 2026-12-06):** la bodega se paga al comprar: las compras a bodega aprobadas pagan su total a `+D` (la anulada resta en su fecha de anulación `+D`) y los cortes de consumo y ajustes de inventario no generan pago; el cuadre es Σ pagos = EAC − consumos de bodega + compras a bodega.
- **Consecuencias:** se calcula al abrir (como el Control, dos `compute` por página); `TaskWindow` lleva las fechas actuales; la foto del cierre crece con la serie del flujo; las limitaciones de la spec §5 y la de ⚑D11 quedan como issues, y por ⚑D12 la de que el ETC no descuenta el inventario en bodega.
- **Alternativas descartadas:** registrar o importar pagos; días por tipo, tercero o contrato; proyectar con la línea base; flujo neto con ingresos; tabla propia para la proyección.
- **Fuentes:** la spec (`plans/2026-12-05-costos-pieza7b-flujo-design.md`), ADR-0042 (cierre y EAC) y la definición de ETC de la guía de EVM de PMI (Practice Standard for Earned Value Management), con el enlace a la página oficial consultada al escribir el ADR.

Agregar su fila a `docs/adr/README.md` (el índice que hoy termina en 0042).

- [ ] **Step 4: `docs/arquitectura`**

- `componentes.md`: nodo `cashflow` en el diagrama de componentes del servidor (depende de `control`, `closing.eac`/`months`, `costs`, `contracts`; lo usa `closing.services`) y la fila "7b — Flujo de caja proyectado" en la tabla de piezas.
- `modelo-datos-costos.md`: `ORGANIZATION.payment_days` en el `erDiagram`; invariante `0 ≤ payment_days ≤ 180`; la foto de `PERIOD_SNAPSHOT` trae `data.cashflow` desde `calc_version 7b.1`.
- `flujos.md`: secuencia "Ver el flujo de caja" (cargar control con costos → segundo `compute` con fechas actuales → libro, actas y contratos → serie e indicadores → foto vigente del último cierre → desviación) y, en "Cerrar un mes", el paso "flujo al último día del mes en la foto".

- [ ] **Step 5: Issues `known-issue` para cada limitación**

Una por limitación, con la etiqueta `known-issue` y el enlace al ADR-0043 (sin `@` a nadie). Cada cuerpo: qué pasa, por qué se dejó así (la sección de la spec o la decisión ⚑), cómo se nota en la app y qué haría falta para resolverlo.

```bash
gh issue create --label known-issue --title "Flujo de caja: el uso de equipos propios cuenta como salida de caja" --body "..."
gh issue create --label known-issue --title "Flujo de caja: sin ingresos, cobros al cliente ni flujo neto" --body "..."
gh issue create --label known-issue --title "Flujo de caja: no registra ni importa pagos reales" --body "..."
gh issue create --label known-issue --title "Flujo de caja: un solo 'Días de pago' por organización" --body "..."
gh issue create --label known-issue --title "Flujo de caja: el costo por ejecutar no descuenta retención ni amortización de cada contrato" --body "..."
gh issue create --label known-issue --title "Flujo de caja: sin vista de la organización" --body "..."
gh issue create --label known-issue --title "Flujo de caja: la administración (indirectos) futura no se proyecta" --body "..."
gh issue create --label known-issue --title "Flujo de caja: el costo por ejecutar no descuenta el inventario en bodega" --body "..."
```

La penúltima solo si ⚑D11 queda como está. La última sale de ⚑D12 tal como la cambió el usuario el 2026-12-06 (la bodega se paga al comprar): el ETC incluye el consumo futuro de materiales ya comprados y pagados. **Cambio del 2026-12-06:** los issues no se crean con `gh`: se redactan en un archivo y los crea el usuario. Buscar el issue de la 7a "Cierre: sin flujo de caja proyectado (pieza 7b)" (`gh issue list --label known-issue --search "flujo de caja"`) y dejarle un comentario de que lo resuelve esta rama (se cierra al integrar la PR). Anotar los números en la bitácora.

- [ ] **Step 6: Bitácora y anexo de decisiones**

- `plans/suno-progreso.md`: entrada de la pieza 7b (arriba, como la de la 7a) con la fecha, lo entregado (tareas 0–8), las cifras de carga, la revisión visual, los issues creados y lo que queda.
- `plans/2026-12-05-costos-pieza7b-flujo-design.md`: sección final "Decisiones del plan" con las ⚑D1–D21 tal como quedaron (una línea cada una).

- [ ] **Step 7: Commit**

```bash
git add docs plans
git commit -m "docs: ADR-0043, architecture and progress log for piece 7b (projected cash flow)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

Sin `push`: la integración la decide quien revisa la rama.
