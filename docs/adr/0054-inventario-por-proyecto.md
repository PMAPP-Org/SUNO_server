# ADR-0054: Inventario por proyecto: catálogos, solicitudes y un libro que por ahora solo graba despachos

- **Estado:** Aceptada (la segregación de funciones queda abierta, punto 5)
- **Fecha:** 2026-12-27
- **PR:** #246 (`feat/inventario`)

## Contexto

El PR #246 añade el módulo de inventario de obra: doce tablas (`0043_inventory`), una sección **Inventario** en la matriz de acceso con cinco roles (Gestor de inventario, Almacenista, Solicitante, Aprobador y Auditor) y las capacidades nuevas `REQUEST`, `RECEIVE`, `DISPATCH`, `COUNT` y `REVERSE`, la provisión del rol Gestor a dueños y administradores (`0044_provision_inventory_access`), catálogos en el Admin y en `/plataforma/inventario/`, y el flujo de solicitudes de insumos: solicitar, aprobar o rechazar, despachar y recibir.

En la revisión salió que el módulo anuncia más de lo que hace. Existen las capacidades de entrada, conteo y reversa, pero solo hay despacho. El despacho no mira existencias, porque ninguna entrada las ha registrado todavía. Y el `TRANSFER` hacia el destino se graba al despachar, aunque el material siga en camino. Este ADR fija el alcance de esta fase y deja escrito el diseño del libro antes de que acumule asientos.

## Decisión

**1. Alcance de esta fase: catálogos, solicitudes y el asiento del despacho.**
- Catálogos por organización: unidades, categorías jerárquicas, artículos (por cantidad, lote o serial), unidades alternativas, proveedores y sus referencias, alias (código de barras, fabricante, proveedor), lugares (bodega, acopio, frente, punto de instalación, móvil, cuarentena) y unidades serializadas.
- Una solicitud tiene una línea. Su estado va de *pendiente* a *aprobada* o *rechazada*, y de *aprobada* a *despachada* y luego a *recibida*. Cada paso bloquea la fila (`select_for_update`), comprueba la capacidad en el proyecto de la solicitud (ADR-0047) y se audita.
- **Despachar es lo único que escribe en el libro** (`InventoryMovement`): un `TRANSFER` si el destino mantiene existencias, o un `ISSUE` (consumo) si no las mantiene, como un frente de obra.
- **No se validan existencias al despachar.** No hay entradas todavía, así que cualquier validación bloquearía todos los despachos. Es una decisión consciente de esta fase: hoy el libro dice lo que salió y adónde, no lo que queda.
- El servicio valida lo mismo que el formulario, porque también será la puerta de la API móvil:
  - el origen mantiene existencias;
  - la actividad no es una tarea resumen;
  - la cantidad respeta los decimales de la unidad base, y es entera si el artículo se controla por serial;
  - el motivo de rechazo cabe en su columna;
  - al aprobar y al despachar, los lugares y el artículo siguen activos.

**2. Lo que llega después, en este orden:**
1. **Entradas**: compra o recepción de proveedor, devolución y ajuste de apertura, con `RECEIVE`.
2. **Conteos** (`COUNT`): toma física y ajuste por diferencia, con su motivo.
3. **Reversa** (`REVERSE`): un asiento de signo contrario que apunta al original.
4. **Saldos**: se derivan del libro (suma de entradas menos salidas por artículo y lugar), nunca se guardan en el catálogo. Con saldos existirá la validación de existencias al despachar, que necesitará su propio bloqueo por lugar y artículo.

Hasta entonces, las capacidades `RECEIVE` (fuera de la recepción de una solicitud), `COUNT` y `REVERSE` existen en la matriz pero ninguna pantalla las usa.

**3. El libro es de solo inserción.** `InventoryMovement.save()` rechaza una fila ya guardada y `delete()` siempre falla (`ImmutableMovementError`). Corregir un asiento será grabar su reversa (punto 2.3). Las operaciones de `QuerySet` (`update()` y `delete()`) no pasan por el modelo; ningún código del módulo las usa. Un trigger en la base de datos llegará con la reversa, si hace falta.

**4. Tránsito.** Hoy el `TRANSFER` se graba al despachar, y recibir solo cambia el estado de la solicitud. Así, cuando haya saldos, el destino mostraría como suyo un material que todavía está en camino. Antes de calcular saldos hay que elegir una de dos opciones:
- **a)** un lugar de tránsito por organización: el despacho mueve del origen al tránsito, y la recepción del tránsito al destino;
- **b)** que la recepción grabe el `TRANSFER` y el despacho solo reserve.

Cualquiera de las dos cambia el asiento del despacho. Por eso los despachos grabados antes del cambio necesitarán una migración de datos, o se tratarán como recibidos en el momento del despacho (lo que hace hoy el libro).

**5. Segregación de funciones: decisión abierta.** Quien solicita puede aprobar y despachar su propia solicitud si su rol lo permite. El Gestor de inventario tiene todas las capacidades, y dueños y administradores reciben ese rol con la 0044. Se deja así en esta fase: en obras pequeñas una misma persona hace las tres cosas, y exigir dos personas bloquearía el uso diario, que tiene que ser sencillo. Queda por decidir si se prohíbe aprobar lo propio, si se permite y se audita como excepción, o si se configura por organización. El rastro ya existe: la auditoría guarda quién solicitó, quién aprobó y quién despachó.

**6. Reversa de las migraciones.**
- `0043_inventory` se deshace borrando las doce tablas con sus datos y devolviendo la restricción `section_grant_role_allowed` a la versión sin Inventario.
- `0044_provision_inventory_access` se deshace borrando **todos** los accesos de la sección Inventario, también los concedidos a mano después de migrar, y antes las filas de proyecto de esos accesos (`SectionProjectScope`, cuya clave hacia el acceso es `PROTECT`). Hay que borrarlos: con la 0043 deshecha, la restricción de roles no admite la sección.
- Volver a migrar provisiona de nuevo solo a dueños y administradores. `core/tests/test_inventory_migration.py` prueba la ida, la vuelta y la nueva ida con datos.

## Consecuencias

- La descripción del PR y la interfaz prometen solicitudes y despachos, no control de existencias. Un tablero de saldos antes del punto 2.4 sería engañoso.
- Si los despachos se acumulan sin entradas, el primer cálculo de saldos dará negativos. La carga de apertura (punto 2.1) tiene que llegar antes que los saldos.
- Los proveedores guardan datos personales de contacto (nombre, correo y teléfono). Están en el registro de tratamientos como T-11, con la retención pendiente.
- `GET /v1/auth/access` puede devolver ahora la sección `INVENTORY`, y el contrato de SUNO_client (`contract/`) tiene que admitirla.

## Alternativas descartadas

- **Validar existencias ya.** Sin entradas, todo despacho fallaría. Validar contra un saldo que se permite negativo no protege nada.
- **No grabar nada al despachar hasta tener el diseño completo.** Se perdería la trazabilidad de lo que ya sale de bodega. El asiento es inmutable y tiene una migración posible (punto 4).

