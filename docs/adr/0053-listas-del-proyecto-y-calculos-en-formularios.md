# ADR-0053: Listas del proyecto, datos copiados y cálculos en los formularios

- **Estado:** Aceptada (amplía [ADR-0012](0012-formularios-declarativos.md) y [ADR-0052](0052-formularios-como-capas-del-mapa.md))
- **Fecha:** 2026-12-26

## Contexto

Las capas que se llenan en campo necesitan elegir datos que ya existen (el proyecto, un capítulo del presupuesto, uno de sus ítems) y obtener resultados (cantidad × precio unitario). Copiar esos datos como opciones de la plantilla los dejaría viejos en cuanto cambiara el presupuesto. Todo tiene que funcionar sin conexión.

## Decisión

- Tres tipos nuevos, en el binario como los demás:
  - `lookup`: una lista que sale del proyecto (`project`, `budget_chapter`, `budget_item`, `task`) y puede depender de otra lista anterior.
  - `reference`: copia, solo de lectura, de un campo anterior o de un dato de lo elegido.
  - `calculated`: una fórmula sobre campos anteriores.
- **La fórmula es un árbol de datos** con números, campos y las cuatro operaciones. Nunca se guarda ni se ejecuta texto. Sin dato o dividiendo entre cero, el resultado queda vacío.
- Las referencias son solo hacia atrás, así que no hay ciclos.
- **La respuesta de una lista es una copia** (`id`, código, nombre, unidad, cantidad, precio): el registro conserva lo que se eligió aunque el presupuesto cambie.
- El servidor recalcula cada resultado y rechaza el que no coincide.
- Dialecto `suno/form@2`, solo en las plantillas que usan estos tipos. Una app anterior avisa que hay que actualizarla y sigue abriendo las demás.
- Los datos bajan por `GET /v1/projects/tasks`: `project_items` incluye los capítulos (código, nombre y capítulo padre, sin montos) y, por ítem, unidad, cantidad y precio.
- **Las cifras del presupuesto (`quantity`, `unit_price`) solo se envían a quien puede ver presupuestos** (la sección Presupuestos en su rol y `can_view_budgets`). Para los demás van en `null`, y la copia de lo elegido las omite; los cálculos que las usan quedan sin resultado. Con eso las listas siguen funcionando: para elegir basta el código, el nombre, la unidad y el capítulo.
- **Qué proyectos viajan:** los de las tareas a cargo, como en la pieza 4b. Solo para quien ve presupuestos, y si la versión **vigente** de alguna plantilla es `@2` (una `@2` ya reemplazada no cuenta), van además todos los proyectos visibles. Quien no ve presupuestos no recibe el presupuesto de proyectos donde no tiene tareas.

## Consecuencias

- Si quien registra ve precios, el precio y el costo quedan en su registro y los lee cualquiera que pueda leer ese registro.
- El servidor no comprueba que el ítem elegido exista ni que su cantidad o su precio sean los vigentes (`LookupField.check_answer` solo revisa la forma): el teléfono pudo trabajar días sin conexión con el presupuesto anterior. Por eso **esas cifras y los cálculos hechos con ellas son lo que se registró en campo, no datos verificados contra el presupuesto**. Las exportaciones (CSV y PDF) muestran de lo elegido solo el código y el nombre; quien necesite el costo verificado lo toma de Presupuestos y Costos, no del registro.
- Pasar un formulario que ya se usa de `@1` a `@2` lo deja fuera de las apps que solo entienden `@1` (hoy, todas). El editor pide confirmarlo con un aviso, y el servidor rechaza el cambio si no llega la confirmación (`confirm_mobile_incompatible`).
- `GET /v1/projects/tasks` arma el catálogo en cada sincronización, aunque la respuesta sea "sin cambios": la huella sale de su contenido. Pendiente, si pesa: una huella que no exija leer el presupuesto.
- Un tipo o una operación nueva exige cambiar el servidor, la app y los casos de `forms_parity.json`.

## Referencias

- `server/suno/forms/formula.py`, `server/suno/forms/definition.py`, `server/suno/maps/form_layers.py`.
