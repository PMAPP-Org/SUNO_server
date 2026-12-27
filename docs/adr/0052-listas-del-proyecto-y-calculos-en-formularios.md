# ADR-0052: Listas del proyecto, datos copiados y cálculos en los formularios

- **Estado:** Aceptada (amplía [ADR-0012](0012-formularios-declarativos.md) y [ADR-0051](0051-formularios-como-capas-del-mapa.md))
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
- Los datos bajan por `GET /v1/projects/tasks`: `project_items` incluye capítulos, cantidades y precio. Con alguna plantilla `@2` publicada, van todos los proyectos visibles.
- **El precio unitario solo se envía a quien puede ver presupuestos.** Para los demás, los cálculos que lo usan quedan sin resultado.

## Consecuencias

- Si quien registra ve precios, el precio y el costo quedan en su registro y los lee cualquiera que pueda leer ese registro.
- El servidor no comprueba que el ítem elegido exista ni que su precio sea el vigente: el teléfono pudo trabajar días sin conexión con el presupuesto anterior.
- Un tipo o una operación nueva exige cambiar el servidor, la app y los casos de `forms_parity.json`.

## Referencias

- `server/suno/forms/formula.py`, `server/suno/forms/definition.py`, `server/suno/maps/form_layers.py`.
