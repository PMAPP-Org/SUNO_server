# ADR-0043: Flujo de caja proyectado por obra (pagos esperados)

- **Estado:** Aceptada (amplía [ADR-0026](0026-calculo-de-control-al-momento.md) y [ADR-0042](0042-cierre-mensual-por-obra.md))
- **Fecha:** 2026-12-06

## Contexto

Hasta la pieza 7a SUNO sabe lo causado (libro de costos, actas, compras, cortes, tareo) y estima el costo al terminar (EAC por método, [ADR-0042](0042-cierre-mensual-por-obra.md)), pero no dice **cuándo** se paga ni cuánta caja va a necesitar la obra. El issue [#133](https://github.com/PMAPP-Org/SUNO_server/issues/133) lo dejó pendiente para la pieza 7b.

El usuario pidió pocos indicadores válidos y ninguna configuración ni concepto nuevo que aprender. SUNO no registra pagos (no es la contabilidad), así que el flujo solo puede ser de pagos **esperados**, derivados de lo causado y de lo que falta por ejecutar. Spec: `plans/2026-12-05-costos-pieza7b-flujo-design.md`.

## Decisión

**1. Solo egresos, por obra, sin registrar pagos.** El flujo es una proyección de pagos esperados; no hay ingresos, cobros al cliente ni flujo neto.

**2. Un solo número: "Días de pago" por organización** (`Organization.payment_days`, 30 por defecto, de 0 a 180, migración `0034`). Lo edita quien administra los accesos en la página nueva "Organización" (`plataforma/organizacion/`), con la fila bloqueada y auditoría `org.payment_days_changed` (valor anterior y nuevo). En el Admin queda de solo lectura. La matriz de `core/access.py` no cambia.

**3. Lo causado se paga `+D`** (`D` = Días de pago), con estas reglas:

- nómina y tareo (`payroll`, `labor` sin acta), el mismo día;
- un acta se paga por su **neto + descuentos** (bruto − amortización − retención de garantía; las retenciones de impuestos se dan por pagadas con el neto, decisión del usuario del 2026-12-09) una sola vez en la fecha de sus movimientos `+D`; su anulación resta lo mismo en la fecha de la reversa `+D`. Una liquidación sin cantidades (neto = devolución de retención) también cuenta;
- **materiales de bodega: se pagan al comprar** (decisión del usuario del 2026-12-06). Cada compra a bodega aprobada paga su total en su fecha `+D` y la anulada resta el total en su fecha de anulación `+D`. Los movimientos del libro de cortes de consumo y de ajustes de inventario no generan pago. Las compras directas ya publican en el libro y se pagan como cualquier movimiento, una vez;
- los costos automáticos del Control (uso de equipos propios y transporte), en su fecha.

**4. Contratos.** El anticipo se paga al aprobar el contrato (si el contrato se anula, se resta el día de la anulación, sin borrarlo hacia atrás); la retención por devolver (Σ retención − Σ devolución de las actas vigentes) en `max(fin del contrato, hoy) + D`.

**5. Costo futuro.** `ETC = max(0, EAC − AC directo)` con el EAC por CPI de la 7a (sin CPI, presupuesto restante); se le resta el anticipo por amortizar (piso 0) y se reparte con la forma del **valor planeado restante de las fechas actuales** del cronograma (no la línea base: el trabajo pendiente sigue el cronograma vigente). Cada mes se paga con **pago repartido en el mes** (decisión del usuario del 2026-12-09): su valor se supone causado parejo durante el mes (el mes en curso, desde mañana) y cada día se paga en su fecha `+D`, así que se reparte por días entre los meses de destino; con D = 30 casi todo pasa al mes siguiente, sin huecos ni dobles. A centavos, el residuo va al mes de mayor peso y nunca es negativo. Sin trabajo pendiente, todo cae en el mes siguiente con un aviso; sin avance medido no se proyecta. El valor planeado restante sale de un segundo `earned_value.compute` del mismo `ControlInput` con las fechas actuales (`TaskWindow.current_start`/`current_finish`).

**6. Salida.** Pestaña "Flujo de caja" de la obra (quien lee Costos): cinco indicadores (pagos de los próximos 3 meses con el resto del mes en curso, por pagar estimado, mes pico, retenciones por devolver y anticipos por amortizar, desviación frente al último cierre), una gráfica SVG sin JavaScript ([ADR-0020](0020-plataforma-web-con-vistas-django.md)) y una tabla mensual; Excel con dos hojas (quien exporta Costos), auditado `cashflow.exported`.

**7. La proyección se guarda en la foto del cierre.** Al cerrar un mes, la foto inmutable de la 7a guarda la clave `cashflow` (serie, indicadores, corte y Días de pago) calculada al último día del mes con el mismo `ControlInput` del cierre (`CALC_VERSION = "7b.1"`). La desviación compara los tres meses siguientes al último mes cerrado en esa foto contra lo que da hoy. Las fotos anteriores no tienen la clave y la desviación queda vacía.

## Consecuencias

- **Se calcula al abrir**, como el Control ([ADR-0026](0026-calculo-de-control-al-momento.md)): dos `compute` por página más cuatro consultas (libro agregado, actas, compras a bodega, contratos). Medido (Task 8): la página de una obra de 5000 ítems y 24 meses en 0,80 s (umbral 1 s; 2 s en CI); la foto del cierre con la clave nueva en 0,54 s (umbral 3 s).
- **`TaskWindow` lleva las fechas actuales** además de las que mide el Control.
- **La foto crece** con la serie mensual del flujo (decimales como texto, dentro de la huella).
- **Cuadre.** En una obra terminada, Σ pagos = EAC − consumos de bodega + compras a bodega (salvo retenciones por devolver); la diferencia es el inventario que queda en bodega.
- **Limitaciones registradas como `known-issue`:** el uso de equipos propios cuenta como salida de caja ([#146](https://github.com/PMAPP-Org/SUNO_server/issues/146)); sin ingresos ni flujo neto ([#147](https://github.com/PMAPP-Org/SUNO_server/issues/147)); sin pagos reales ([#148](https://github.com/PMAPP-Org/SUNO_server/issues/148)); un solo "Días de pago" ([#149](https://github.com/PMAPP-Org/SUNO_server/issues/149)); el ETC no descuenta retención ni amortización de cada contrato ([#150](https://github.com/PMAPP-Org/SUNO_server/issues/150)); sin vista de la organización ([#151](https://github.com/PMAPP-Org/SUNO_server/issues/151)); la administración futura no se proyecta (AC directo, ⚑D11, [#152](https://github.com/PMAPP-Org/SUNO_server/issues/152)); el ETC no descuenta el inventario en bodega (⚑D12, [#153](https://github.com/PMAPP-Org/SUNO_server/issues/153)). Esta pieza resuelve [#133](https://github.com/PMAPP-Org/SUNO_server/issues/133) (pendiente de la 7a).

## Alternativas descartadas

- **Registrar o importar pagos reales.** Duplica la contabilidad y pide un proceso que el usuario no quiere; el flujo esperado basta para prever la caja.
- **Días de pago por tipo de costo, tercero o contrato.** Más exacto, pero es configuración nueva que aprender; queda como issue.
- **Proyectar con la línea base.** El trabajo que falta se hará según el cronograma vigente, no según el original.
- **Flujo neto con ingresos.** Pide modelar la facturación al cliente; fuera de alcance.
- **Una tabla propia para la proyección.** La foto del cierre ya es inmutable y versionada; guardar ahí la clave evita otra tabla y otro disparador.
- **Pagar los cortes de consumo y ajustes en su fecha `+D`** (la recomendación original de ⚑D12). El dinero sale con la compra a bodega, no con el consumo; el usuario decidió pagar al comprar.

## Referencias

- Spec `plans/2026-12-05-costos-pieza7b-flujo-design.md` (con el anexo "Decisiones del plan") y plan `plans/2026-12-05-costos-pieza7b-flujo-plan.md` (⚑D1–D21).
- `server/suno/cashflow/` (`calc.py`, `loader.py`, `chart.py`, `export.py`, `views.py`), `server/suno/closing/snapshot.py` y `services.py`, `server/suno/core/organization_*.py`, `server/suno/core/migrations/0034_organization_payment_days.py`.
- ETC y EAC: PMI, *Practice Standard for Earned Value Management* (2.ª ed., 2011), sucedida por *The Standard for Earned Value Management* (2019): [Earned Value Management](https://www.pmi.org/standards/earned-value-management), la página oficial ya citada en [ADR-0042](0042-cierre-mensual-por-obra.md).
