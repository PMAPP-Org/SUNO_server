# Demo de portafolio: tres proyectos de muestra con todos los módulos

Fecha: 2026-12-28 · Estado: aprobado por el dueño (decisiones abajo).

## Objetivo

Un comando de gestión que crea, en **producción**, una organización de muestra **«SUNO Demo»** con
tres proyectos realistas y distintos (**vial**, **edificación** y **urbanismo**) y datos en
**todos los módulos**, para que el dueño vea cómo funciona la plataforma por dentro y con cada
rol. Se puede **regenerar** y **borrar** con el mismo comando.

## Decisiones del dueño

1. **Entorno:** producción (VPS), en una organización aparte. Nunca toca otra organización.
2. **Borrado:** borra la organización de demo **completa** (usuarios, proyectos, adjuntos, auditoría
   y todo lo que cuelga de ella), y **solo** si la creó el propio comando.
3. **Usuarios:** uno por rol, para ver qué ve cada uno. Contraseñas aleatorias que el comando
   imprime **una sola vez** en la consola; no se guardan en ningún archivo ni pasan por el asistente.

## Uso

```bash
python manage.py seed_portfolio_demo --allow-production            # crea
python manage.py seed_portfolio_demo --allow-production --reset    # borra y vuelve a crear
python manage.py seed_portfolio_demo --allow-production --delete   # solo borra
```

- Sin `--allow-production` y con `DEBUG=False`, se niega (igual que `seed_control_demo`).
- Si «SUNO Demo» ya existe y no se pasa `--reset`, se detiene sin cambiar nada.
- `--delete`/`--reset` se niegan si la organización no lleva la marca de demo (ver «Marca»).
- Es determinista (semilla fija) salvo las contraseñas; las fechas son relativas a hoy.
- Todo en una transacción por fase; si algo falla, no queda una demo a medias.

## Marca de demo (seguridad del borrado)

El borrado no puede depender solo del nombre. La organización lleva una marca inequívoca que solo
pone este comando (p. ej. un campo `is_demo`/`demo_seed` en `Organization` con migración reversible
y `db_default=False`, o un registro equivalente). `--delete` exige la marca **y** el nombre, y
nunca borra una organización con la marca apagada. Prueba explícita: una organización normal con el
mismo nombre no se borra.

## Los tres proyectos

Fechas alrededor de hoy (líneas base de 8 a 14 meses, con avance parcial), nombres y cifras
ficticios pero verosímiles para Colombia. **Ningún dato personal real**: nombres inventados,
NIT y documentos con formato válido pero inexistentes, correos en `@demo.suno.invalid`, teléfonos
de ejemplo. Coordenadas en zonas plausibles (sin direcciones reales de personas).

| Proyecto | Perfil | Rasgos propios |
|---|---|---|
| **Vial** (p. ej. «Mejoramiento vía Tunja–Villa de Leyva, tramo 2») | Lineal, por abscisas (PR) | Movimiento de tierras, subbase/base, carpeta asfáltica, obras de drenaje, señalización; frentes por abscisa; equipos pesados (motoniveladora, vibrocompactador, volquetas) |
| **Edificación** (p. ej. «Torre residencial Alameda, 12 pisos») | Vertical, por pisos | Cimentación, estructura por piso, mampostería, instalaciones, acabados; frentes por piso/torre; tareo con cuadrillas grandes |
| **Urbanismo** (p. ej. «Urbanización Los Cerezos, etapa 1») | Por manzanas | Redes de acueducto y alcantarillado, vías internas, andenes, zonas verdes, alumbrado; frentes por manzana |

## Qué siembra por módulo (en cada proyecto, adaptado al perfil)

- **Organización y accesos:** roles por proyecto (ADR-0047) para cada usuario; secciones activas
  según el rol.
- **Cronograma:** tareas con WBS, resumen y hojas, línea base, dependencias, frentes como ubicación.
- **Presupuestos:** capítulos e ítems con APU/precios, versión contractual y vigente con un cambio.
- **Matriz** ítem × tarea y **control / valor ganado** con avance semanal validado y los casos de
  aviso (como `seed_control_demo`).
- **Costos:** AIU, libro con todos los tipos de movimiento, aprobaciones, un rechazado y un reverso.
- **Contratos:** subcontrato con otrosí y actas, destajo, uno liquidado, uno en borrador.
- **Materiales:** catálogo, bodegas, compras, salidas, devolución, traslado, ajuste y corte.
- **Inventario:** catálogo con categorías, unidades y proveedores; lugares (bodega y acopios con
  coordenadas, que se ven en el mapa); solicitudes en todos los estados (borrador, enviada,
  aprobada, rechazada, despachada, recibida).
- **Tareo / mano de obra:** trabajadores ficticios, cuadrillas, planillas de varias semanas, factores.
- **Equipos:** propios y alquilados, tarifas, usos, preoperacionales, mantenimiento, combustible,
  transporte.
- **Cierre mensual + EAC** de los meses pasados; **flujo de caja** proyectado.
- **Formularios:** plantillas `@1` (las que llena el celular) y al menos una `@2` con listas del
  proyecto y cálculos (solo web, con su aviso).
- **Registros de campo** con ubicación, respuestas y **fotos** (adjuntos pequeños generados, no
  imágenes reales), en estados validado, rechazado y pendiente de revisión; asignaciones.
- **Mapa y capas:** capa GeoJSON del trazado/lotes y formularios como capa.
- **Correspondencia:** directorio, comunicaciones en todos los estados (recibidas, enviadas,
  respondidas, vencidas, por vencer), seguimiento, entregables sueltos y una serie. **Sin cuentas de
  correo reales**: si se siembran cuentas, son de ejemplo, desactivadas y sin secretos (no exige
  `SUNO_MAIL_SECRET_KEYS`). Nunca se envía correo (ADR-0048).

Donde ya exista un sembrador (control, correspondencia, equipos), se reutiliza su lógica
parametrizada por perfil en vez de duplicarla.

## Usuarios

Un usuario por rol relevante, con nombre visible ficticio y usuario `demo-<rol>`:
propietario/administrador, gestor de proyecto, residente, agente de campo, supervisor/revisor,
almacenista (inventario), y un lector. Al final el comando imprime una tabla
`usuario | rol | contraseña` una sola vez. Las contraseñas cumplen la política de contraseñas.
El administrador de la demo **no** es staff ni superusuario de Django.

## Reglas del repo que aplican

- Escribe con los servicios de cada módulo y un `RequestContext` de la organización de demo cuando
  existan (como hacen los sembradores actuales); exención en `core/tests/test_architecture.py`
  solo si es imprescindible.
- `audit.record` dentro de `transaction.atomic`; orden de bloqueos proyecto → contador → fila.
- Sin `assert` en producción. Si hace falta la marca en `Organization`: migración reversible con
  `db_default`.
- Adjuntos por el `BlobStore` configurado (sirve con `localfs` y con `s3`); el borrado elimina
  también los blobs de la demo que no use otra organización (por contenido, `sha256`).

## Pruebas

- La demo se crea completa en una BD de prueba y cada módulo tiene datos (conteos por módulo).
- Repetir sin `--reset` no cambia nada; `--reset` deja el mismo resultado; `--delete` no deja filas
  de la organización de demo en ninguna tabla con `org_id`.
- `--delete` no toca una organización sin marca aunque se llame igual, ni otra organización.
- Sin `--allow-production` con `DEBUG=False` se niega.
- Las páginas principales de cada módulo responden 200 para el usuario de cada rol (humo).
- Rendimiento razonable: el comando completo en pocos minutos.

## Documentación

- `docs/operacion/demo.md` (o sección en el runbook): cómo crear, regenerar y borrar en el VPS
  (`/opt/visitacampo/infra`, `docker compose exec api python manage.py …`).
- ADR solo si se añade la marca de demo al modelo (siguiente libre: 0055).
- Registro de tratamiento: no aplica si todos los datos son ficticios; dejarlo dicho en el doc.
