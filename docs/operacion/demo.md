# Demo de portafolio (`seed_portfolio_demo`)

Crea en el servidor una organización de muestra, **«SUNO Demo»**, con tres obras ficticias y datos en todos los módulos, para recorrer la plataforma con cada rol. Se puede regenerar y borrar con el mismo comando. Diseño: [`plans/2026-12-28-demo-portafolio-design.md`](../../plans/2026-12-28-demo-portafolio-design.md); marca de demo: [ADR-0055](../adr/0055-marca-de-organizacion-de-demo.md).

## Comandos (en el VPS)

```bash
cd /opt/visitacampo/infra
docker compose exec api python manage.py seed_portfolio_demo --allow-production            # crea
docker compose exec api python manage.py seed_portfolio_demo --allow-production --reset    # borra y vuelve a crear
docker compose exec api python manage.py seed_portfolio_demo --allow-production --delete   # solo borra
```

- Con `DEBUG=False` (producción) hay que pasar `--allow-production`; sin él, el comando se niega.
- Si la demo ya existe y no se pasa `--reset`, se detiene sin cambiar nada.
- Si ya hay una organización **sin la marca** con ese nombre, o algún usuario `demo-*` en otra organización, no crea nada. Con `--org-name "<otro nombre>"` se usa otro nombre (y hay que repetirlo en `--reset` y `--delete`).
- Tarda menos de un minuto (unos 25 s en la prueba). Todo va en una transacción: si algo falla, no queda una demo a medias.

## Qué crea

| Obra | Por | Rasgos |
|---|---|---|
| Mejoramiento vía Tunja–Villa de Leyva, tramo 2 (demo) | Abscisas | Movimiento de tierras, base y carpeta, alcantarillas, señales; motoniveladora, vibrocompactador y volqueta alquilada |
| Torre residencial Alameda, 12 pisos (demo) | Pisos | Pilotes, estructura, mampostería, redes y enchapes; torre grúa alquilada, montacargas, bomba; cuadrilla de 8 |
| Urbanización Los Cerezos, etapa 1 (demo) | Manzanas | Acueducto, alcantarillado, vías, andenes y alumbrado; retroexcavadora, apisonador, minicargador alquilado |

En cada obra: cronograma con WBS, línea base, dependencias y frentes; presupuesto contractual y una versión vigente con un cambio; matriz y avance semanal validado (con los casos de aviso del control); libro de costos con AIU, todos los tipos de movimiento, un rechazado, un borrador y un reverso; contratos (subcontrato con otrosí y actas, destajo, uno liquidado, uno en borrador); materiales (compras, salidas, devolución, traslado, ajuste y corte); tareo de tres semanas y una en borrador, con nómina importada; equipos con tarifas, usos, preoperacionales revisados, mantenimiento, tanqueos y, en la vial, viajes propios; inventario con lugares en el mapa y solicitudes en todos los estados; registros de campo con ubicación y fotos (validados, rechazados y sin revisar) y asignaciones; una capa GeoJSON del trazado o los lotes; correspondencia con directorio, comunicaciones en todos los estados, responsables, entregables y una serie; y los meses pasados cerrados (con su EAC y flujo de caja). Los formularios de la organización son dos `suno/form@1` (los que llena el celular) y uno `suno/form@2` con listas del proyecto y un cálculo (solo web).

Al terminar imprime cuántas filas quedaron por módulo, el enlace de cada obra y la tabla `usuario | rol | contraseña`.

## Usuarios

Uno por rol. **Las contraseñas se imprimen una sola vez** en la consola y no se guardan en ningún archivo: cópialas al gestor de contraseñas en ese momento. Si se pierden, `--reset` crea otras. Ninguno es staff ni superusuario de Django (no entran al Admin).

| Usuario | Perfil |
|---|---|
| `demo-propietario` | Propietario: ve y administra todo |
| `demo-gestor` | Gestor de proyecto, solo en la vial y la edificación (rol por proyecto, ADR-0047) |
| `demo-residente` | Residente: registra costos, contratos, materiales y tareo |
| `demo-supervisor` | Supervisor: revisa registros, preoperacionales y solicitudes de inventario |
| `demo-campo` | Agente de campo: responsable de las etapas, operador de los equipos; es quien "capturó" los registros |
| `demo-almacenista` | Almacenista: despacha y recibe inventario |
| `demo-lector` | Lector: solo consulta |

## Borrado

`--delete` (y `--reset`) borran la organización de demo **entera**: usuarios, obras, adjuntos, auditoría y todo lo que cuelga de ella. Solo una organización con la **marca de demo** (que pone este comando) **y** el nombre pedido; una organización normal, aunque se llame igual, no se toca nunca. Si algo de otra organización apuntara a una fila de la demo, la base de datos lo detecta al confirmar y no se borra nada.

Los archivos (fotos y PDF) que solo usaba la demo se borran también del almacenamiento configurado (disco o S3/R2), salvo los subidos hace menos de 24 h (el mismo margen del recolector de adjuntos; si nadie los usa, los recoge él). Si el almacenamiento falla al borrar un archivo, el comando lo informa y sigue: la base de datos ya quedó limpia. Las capas GeoJSON quedan en el almacenamiento (el puerto no las borra), pero su contenido es fijo: al regenerar se reutiliza el mismo archivo.

Las fotos del cierre mensual de la demo se pueden borrar porque la purga se identifica dentro de su transacción (`suno.purge_org`, migración 0046); las de cualquier otra organización siguen inmutables. El borrado no bloquea tablas compartidas: si alguna fila de la demo está en uso por otra sesión más de 5 s, se rinde sin borrar nada y dice que se reintente. Queda en el log del contenedor `api` (nivel `WARNING`, sin contraseñas).

## Datos ficticios

Todo es inventado: obras, empresas, personas (con "(demo)" en el nombre), NIT y documentos con prefijo `9999…`, correos en `@demo.suno.invalid` y dominios `.invalid` (reservados, nunca llegan a nadie) y teléfonos de ejemplo. Las coordenadas caen en zonas plausibles sin direcciones de personas. **No hay datos personales reales**, así que la demo no entra al registro de tratamiento ([`tratamiento-datos-personales.md`](../seguridad/tratamiento-datos-personales.md)). No se siembran cuentas de correo (ni desactivadas): no hay secretos y no hace falta `SUNO_MAIL_SECRET_KEYS`; la correspondencia nunca envía correo (ADR-0048).
