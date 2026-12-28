# Plan: `seed_portfolio_demo` (demo de portafolio)

Fecha: 2026-12-28 · Especificación: [`2026-12-28-demo-portafolio-design.md`](2026-12-28-demo-portafolio-design.md).

## Estructura de archivos

```
server/suno/demo/                       # paquete nuevo (exento en test_architecture: siembra offline)
  __init__.py
  users.py         # usuarios demo-<rol>, contraseñas, membresías y roles por proyecto
  profiles.py      # los tres perfiles (vial, edificación, urbanismo): textos, cifras, frentes
  schedule.py      # dependencias, responsables y versión vigente del presupuesto (sobre lo de control)
  fieldwork.py     # formularios @1/@2, asignaciones, registros con fotos y revisiones, capa GeoJSON
  photos.py        # PNG pequeños generados (zlib + struct, sin imágenes reales)
  inventory.py     # catálogo, lugares con coordenadas, solicitudes en todos los estados
  equipment.py     # equipos propios y alquilados, tarifas, usos, preoperacionales, mantenimiento,
                   # combustible y transporte (por los servicios)
  correspondence.py# directorio, comunicaciones, seguimiento, entregables y una serie
  closing.py       # cierre de los meses pasados (EAC queda en las fotos); el flujo se calcula solo
  purge.py         # buscar la demo (marca + nombre) y borrarla entera con sus blobs huérfanos
  seeder.py        # orquesta: org → usuarios → por proyecto (control + módulos) → cierre
server/suno/management/commands/seed_portfolio_demo.py   # CLI delgada (sin managers)
server/suno/management/commands/seed_control_demo.py     # refactor: `ControlSeeder` (antes `_Seeder`) recibe un perfil
server/suno/management/commands/seed_correspondence_demo.py # refactor: lógica en funciones
server/suno/core/migrations/0045_organization_is_demo.py
server/suno/demo/tests/test_portfolio_demo.py
docs/operacion/demo.md, docs/adr/0055-marca-de-organizacion-de-demo.md
```

## Decisiones ⚑

- **⚑1 Marca:** campo `Organization.is_demo` (`BooleanField(default=False, db_default=False)`,
  migración reversible, ADR-0055). Solo lo pone este comando. `--delete`/`--reset` buscan
  `is_demo=True` **y** el nombre exacto; una org sin marca nunca se borra. Alternativa descartada:
  una tabla aparte "demo_registry" (más piezas para el mismo dato, y el Admin no lo mostraría).
- **⚑2 Nombre ocupado:** si existe una org **sin marca** con el nombre pedido, la creación se
  niega (dos orgs con el mismo nombre confunden al Admin y a los sembradores que buscan por
  nombre); `--org-name` permite otro nombre. Si algún `demo-*` existe fuera de la demo, también se
  niega antes de escribir.
- **⚑3 Borrado:** dentro de una transacción, por introspección de `apps.get_models()`:
  `DELETE` crudo de cada tabla con `org_id` de la demo (en cualquier orden: en PostgreSQL Django crea
  las FK `DEFERRABLE INITIALLY DEFERRED`, así que la integridad se verifica al confirmar), luego
  las tablas m2m de los usuarios de la demo, `app_user` y `organization`. Si algo de **fuera** de
  la demo apunta a una fila borrada, el `COMMIT` falla y no se borra nada (la BD es la red).
  Las fotos del cierre (`period_snapshot*`) siguen inmutables: tras la revisión (I2) ya **no** se
  apagan sus disparadores con `ALTER TABLE` (bloqueo exclusivo de una tabla compartida). La
  migración 0046 solo admite el `DELETE` de la org que la purga nombra con
  `SET LOCAL suno.purge_org`; con `lock_timeout` de 5 s la purga se rinde y pide reintentar.
  La auditoría de la org se borra con ella (es de la org); el comando informa en consola.
- **⚑4 Blobs:** antes de borrar se reúnen los `sha256` que la demo referencia (todas las FK a
  `Blob` desde tablas con `org_id`); tras borrar, los que ya nadie referencia se borran de `blob` y
  del `BlobStore` configurado en `transaction.on_commit` (si se revierte, los bytes siguen ahí).
  Las capas GeoJSON no son `Blob` (clave `layers/…`) y el puerto no tiene cómo borrarlas: su
  contenido es determinista, así que al regenerar se reutiliza la misma clave y no crece.
- **⚑5 Fotos:** PNG de 96×64 generados en memoria con `zlib`+`struct` (degradado con el color
  del proyecto y una franja por registro), deterministas; se suben con `store_upload` (el
  `BlobStore` configurado, `localfs` o `s3`).
- **⚑6 Usuarios (roles reales):** `Role` = OWNER, ADMIN, SUPERVISOR, FIELD_AGENT, VIEWER; las
  secciones dan el resto (ADR-0047). Se crean:
  `demo-propietario` (OWNER), `demo-gestor` (SUPERVISOR + Gestor por proyecto en Proyectos,
  Costos, Mano de obra, Correspondencia e Inventario en vial y edificación: muestra el rol por
  proyecto), `demo-residente` (SUPERVISOR + Revisor de Costos y Mano de obra; registra costos,
  contratos, materiales y tareo), `demo-supervisor` (SUPERVISOR: revisa registros y
  preoperacionales), `demo-campo` (FIELD_AGENT: responsable de etapas, operador de equipos,
  captura registros), `demo-almacenista` (FIELD_AGENT + Almacenista en Inventario) y `demo-lector`
  (VIEWER). Contraseñas de 20 caracteres con `secrets`, validadas con `validate_password`, impresas
  una vez; nunca staff ni superusuario. Correos `@demo.suno.invalid`.
- **⚑7 Reutilizar `seed_control_demo`:** `_Seeder` (ahora `ControlSeeder`) recibe un `ControlProfile` (textos, cifras,
  frentes, catálogo, trabajadores, contratos, equipo) cuyo valor por defecto reproduce las
  constantes de hoy, de modo que sus pruebas no cambian; también recibe el residente (en la demo,
  `demo-residente`) y el número de semanas de tareo. Las tareas se referencian por posición (las 10
  hojas tienen la misma estructura en todos los perfiles). Lo que la demo añade (dependencias,
  versión vigente, responsables) va en `suno/demo/schedule.py`, sin tocar el control.
- **⚑8 Correspondencia:** la lógica de `seed_correspondence_demo` pasa a funciones
  (`create_directory`, `file_samples`) con las entidades parametrizadas; la demo usa dominios
  `.invalid`. **No se siembran cuentas de correo** (ni desactivadas): así no hay nada que cifrar y
  no se exige `SUNO_MAIL_SECRET_KEYS`. Nunca se envía correo (ADR-0048).
- **⚑9 Equipos:** `seed_equipment_demo` exige equipos que ya existan y escribe sin servicios; la
  demo usa los servicios de equipos (crear, tarifa, proyecto, operador, uso, preoperacional,
  mantenimiento, combustible, transporte) con su propia lista por perfil.
- **⚑10 Inventario:** el modelo no tiene estado "borrador"; se siembran solicitada, aprobada,
  rechazada, despachada y recibida (no hay servicio para cancelar).
- **⚑11 Transacción:** al implementar se eligió **una sola** transacción para toda la siembra (más
  simple y más fuerte que una por fase con purga al fallar): si algo falla no queda nada; los bytes
  ya subidos sin fila en `blob` los recoge el GC de adjuntos. (Idea inicial, descartada: una por
  proyecto, una para org+usuarios y otra para el cierre, con `purge` si alguna fallaba.)
- **⚑12 Cierre:** se cierran en orden los meses pasados desde el primero con actividad hasta el
  primero que alguna validación bloquee (el tareo en borrador queda en un mes reciente); es lo
  último de cada proyecto porque un mes cerrado rechaza escrituras fechadas en él. El flujo de caja
  no guarda datos propios: se calcula de lo sembrado (y queda en la foto de cada cierre).
- **⚑13 Determinismo:** `random.Random(20261228)` para todo lo variable; las fechas, relativas a
  `timezone.localdate()`. Los UUID son aleatorios (no afectan el contenido).

## Tareas

1. Plan (este archivo).
2. Migración `is_demo` + ADR-0055 + fila en el índice.
3. Refactor de `seed_control_demo` con `ControlProfile` (sus pruebas, en verde).
4. Refactor de `seed_correspondence_demo` en funciones (sus pruebas, en verde).
5. `suno/demo/`: marca, usuarios, perfiles, sembrador por módulo, purga.
6. Comando `seed_portfolio_demo` (`--allow-production`, `--reset`, `--delete`, `--org-name`).
7. Pruebas: conteos por módulo, idempotencia, `--reset`, `--delete` sin restos (introspección),
   seguridad del borrado, negativa sin `--allow-production`, humo de páginas por rol.
8. Docs `docs/operacion/demo.md` (+ enlace en `despliegue.md` y `README.md` de operación).
9. ruff, mypy, pruebas de los sembradores, suite completa y una corrida real.

## Revisión de código (2026-12-28)

- **I1:** la prueba de aislamiento siembra una segunda copia **completa y sin marca** (otro nombre y
  otro prefijo de usuarios) y compara tabla por tabla (filas y hash del contenido) antes y después
  de un `--delete` fallido y de uno exitoso; sus fotos de cierre siguen protegidas.
- **I2:** sin DDL (ver ⚑3): migración 0046, `SET LOCAL suno.purge_org` y `lock_timeout`.
- **M1–M6:** blobs recientes conservados y candidatos bloqueados `FOR UPDATE`; fallos del almacén
  contados sin romper; `--reset` valida nombres antes de borrar; purga en el log; axes y
  `rate_limit_bucket` de los usuarios de la demo; comentario del modo de las constraints al anidar.
- **M7 (para la descripción del PR):** por decisión del coordinador se deja como está; hay que
  mencionarlo en la descripción del PR.
