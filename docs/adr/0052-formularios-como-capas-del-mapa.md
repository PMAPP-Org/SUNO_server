# ADR-0052: Formularios como capas del mapa y mapa web con OpenStreetMap

- **Estado:** Aceptada (amplía [ADR-0012](0012-formularios-declarativos.md) y [ADR-0021](0021-mapas-base-mbtiles-raster.md))
- **Fecha:** 2026-12-26

## Contexto

"Mapa" y "Capas GIS" eran dos entradas del menú que llevaban al mismo recuadro, sin mapa de fondo. Las capas solo se importaban por comando, y crear un formulario con geometría exigía un XLSForm en el Admin.

## Decisión

- Una sola página, `/plataforma/mapa/`, con el mapa, las capas de consulta y los formularios.
- **Un formulario con un campo `location`, `line` o `polygon` es una capa que se llena en campo**, y cada registro es una entidad. No hay tablas ni protocolo nuevos: el formulario llega por el pull y lo marcado vuelve por el push.
- Editar una capa publica otra versión. El editor conserva lo que no maneja (condiciones, límites, grupos), y el tipo de un campo publicado no cambia.
- Las capas se suben en **GeoJSON**, que ya se validaba y que la app ya dibuja. GeoPackage exigiría leer SQLite y WKB ajenos y transformar coordenadas, sin ganar nada que QGIS no resuelva al exportar.
- El fondo web son las teselas de `tile.openstreetmap.org`, solo las visibles y con atribución. Su política exige `Referer`: estas páginas responden `Referrer-Policy: strict-origin-when-cross-origin`, que envía el dominio y no la ruta.
- La disposición sigue la de uMap: mapa a todo el espacio, controles para ver a la izquierda y para crear a la derecha, y un panel de capas con grupos, buscador y elementos. Los puntos cercanos se agrupan.
- El visor es propio (`gis-map.js`, `<canvas>`), sin librerías externas.
- La **app** sigue sin pedir teselas a terceros (Ley 1581, ver `docs/operacion/mapas-base.md`).

## Consecuencias

- OpenStreetMap ve la IP y la zona que consulta quien abre el mapa web o el inicio de la plataforma, que también lo dibuja (tratamiento T-12 en [`tratamiento-datos-personales.md`](../seguridad/tratamiento-datos-personales.md)). El servicio es comunitario y sin garantías: con mucho uso habrá que pasar a teselas propias o contratadas.
- El mapa muestra los 5.000 registros más recientes de cada formulario, sin los que supervisión rechazó (la revisión vigente es la más reciente).
- Una capa con formulario todavía no se puede retirar desde la web.

## Referencias

- `server/suno/maps/`, `server/suno/core/static/suno/js/gis-map.js`.
