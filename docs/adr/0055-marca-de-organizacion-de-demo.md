# ADR-0055: Marca de organización de demo y borrado completo por introspección

- **Estado:** Aceptada
- **Fecha:** 2026-12-28

## Contexto

El dueño pidió una demo de portafolio en producción: una organización «SUNO Demo» con tres obras ficticias que se pueda regenerar y borrar entera ([`plans/2026-12-28-demo-portafolio-design.md`](../../plans/2026-12-28-demo-portafolio-design.md)). Borrar una organización entera en producción es la operación más peligrosa que tiene un comando: no puede depender solo del nombre, que cualquiera puede repetir.

## Decisión

- **`Organization.is_demo`** (`BooleanField`, `default=False`, `db_default=False`, no editable en el Admin; migración `0045`, reversible). Solo la pone `seed_portfolio_demo` al crear la organización.
- `--delete` y `--reset` exigen la marca **y** el nombre exacto, releídos bajo `select_for_update`. Una organización sin la marca nunca se borra, aunque se llame igual. Crear se niega si ya hay una organización con ese nombre (con o sin marca) o un usuario `demo-*` en otra.
- El borrado recorre `apps.get_models()`: `DELETE` de cada tabla con FK a la organización, de las m2m de sus usuarios, de `app_user` y de `organization`, en una transacción. En PostgreSQL las FK de Django son `DEFERRABLE INITIALLY DEFERRED`, así que el orden no importa; al final se fuerzan (`SET CONSTRAINTS ALL IMMEDIATE`) y, si algo de fuera de la demo apunta a una fila borrada, falla y se revierte todo. Una tabla nueva con `org_id` queda cubierta sin tocar el comando.
- Los disparadores de inmutabilidad de `period_snapshot` y `period_snapshot_budget_version` (ADR-0042) se apagan con `ALTER TABLE … DISABLE TRIGGER` y se encienden **en la misma transacción**; el bloqueo de la tabla impide que otra sesión los vea apagados. No se usa `session_replication_role`, que apagaría también las FK.
- Los blobs que la demo referenciaba y nadie más usa se borran de `blob` y, tras confirmar (`on_commit`), del `BlobStore`.

## Consecuencias

- El usuario de la base de datos que corre el comando tiene que ser dueño de las tablas (el que migra).
- Un dato de otra organización que apunte a la demo (p. ej. una auditoría con un usuario de demo como actor) impide borrarla; el comando lo dice y no borra nada.
- Las capas GeoJSON no son `Blob` y el puerto no tiene cómo borrarlas: quedan en el almacenamiento, con contenido fijo, y se reutilizan al regenerar.
- La marca no da permisos ni cambia ninguna pantalla: solo habilita este borrado.

## Referencias

- `server/suno/demo/purge.py`, `server/suno/management/commands/seed_portfolio_demo.py`, [`docs/operacion/demo.md`](../operacion/demo.md).
