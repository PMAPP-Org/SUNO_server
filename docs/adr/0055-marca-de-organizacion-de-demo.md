# ADR-0055: Marca de organización de demo y borrado completo por introspección

- **Estado:** Aceptada
- **Fecha:** 2026-12-28

## Contexto

El dueño pidió una demo de portafolio en producción: una organización «SUNO Demo» con tres obras ficticias que se pueda regenerar y borrar entera ([`plans/2026-12-28-demo-portafolio-design.md`](../../plans/2026-12-28-demo-portafolio-design.md)). Borrar una organización entera en producción es la operación más peligrosa que tiene un comando: no puede depender solo del nombre, que cualquiera puede repetir.

## Decisión

- **`Organization.is_demo`** (`BooleanField`, `default=False`, `db_default=False`, no editable en el Admin; migración `0045`, reversible). Solo la pone `seed_portfolio_demo` al crear la organización.
- `--delete` y `--reset` exigen la marca **y** el nombre exacto, releídos bajo `select_for_update`. Una organización sin la marca nunca se borra, aunque se llame igual. Crear se niega si ya hay una organización con ese nombre (con o sin marca) o un usuario `demo-*` en otra.
- El borrado recorre `apps.get_models()`: `DELETE` de cada tabla con FK a la organización, de las m2m de sus usuarios, de `app_user` y de `organization`, en una transacción. En PostgreSQL las FK de Django son `DEFERRABLE INITIALLY DEFERRED`, así que el orden no importa; al final se fuerzan (`SET CONSTRAINTS ALL IMMEDIATE`) y, si algo de fuera de la demo apunta a una fila borrada, falla y se revierte todo. Una tabla nueva con `org_id` queda cubierta sin tocar el comando.
- Las fotos del cierre mensual (`period_snapshot` y `period_snapshot_budget_version`, ADR-0042) siguen siendo inmutables. La migración `0046` reemplaza las funciones de sus disparadores para permitir **solo** el `DELETE` de las filas cuya `org_id` coincide con `current_setting('suno.purge_org', true)`; la purga la fija con `SET LOCAL` (vale hasta el fin de su transacción). Todo `UPDATE`, y todo `DELETE` sin la variable o de otra organización, sigue rechazado. Sin DDL: la purga no bloquea ninguna tabla compartida. (Se descartó `ALTER TABLE … DISABLE TRIGGER`: aunque se reactive en la misma transacción, toma un bloqueo exclusivo de la tabla que detiene los cierres de todas las organizaciones hasta el commit, y exige ser dueño de la tabla. Tampoco `session_replication_role`, que apagaría también las FK.)
- La purga fija `SET LOCAL lock_timeout = '5s'`: si una fila de la demo está bloqueada por otra sesión, no espera indefinidamente; se rinde sin borrar nada y pide reintentar.
- Los blobs que la demo referenciaba y nadie más usa se borran de `blob` y, tras confirmar (`on_commit`), del `BlobStore`. Se bloquean (`FOR UPDATE`) antes de comprobar que nadie más los usa, y no se borran los creados hace menos del margen del GC de adjuntos (podrían estar en plena reutilización). Si el almacén falla, se informa y el comando sigue (la BD ya quedó limpia).
- También se borran los intentos de acceso (axes) y las ventanas de rate limiting de los usuarios de la demo, y la purga queda en el log (`WARNING`, sin contraseñas).

## Consecuencias

- Cualquier sesión puede fijar `suno.purge_org`, pero solo levanta la protección de las fotos de esa organización y solo para borrar: quien ya puede ejecutar SQL arbitrario contra la base puede de todas formas borrar filas. La garantía que se conserva es contra errores de la aplicación, no contra un administrador de la base.
- Un dato de otra organización que apunte a la demo (p. ej. una auditoría con un usuario de demo como actor) impide borrarla; el comando lo dice y no borra nada.
- Las capas GeoJSON no son `Blob` y el puerto no tiene cómo borrarlas: quedan en el almacenamiento, con contenido fijo, y se reutilizan al regenerar.
- La marca no da permisos ni cambia ninguna pantalla: solo habilita este borrado.

## Referencias

- `server/suno/demo/purge.py`, `server/suno/core/migrations/0046_period_snapshot_purge_demo.py`, `server/suno/management/commands/seed_portfolio_demo.py`, [`docs/operacion/demo.md`](../operacion/demo.md).
