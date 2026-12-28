# Navegación por proyecto y configuración en dos niveles

Fecha: 2026-12-28 · Estado: aprobado por el dueño.

## Problema

En una organización con varios proyectos, los módulos del menú lateral (Inventario, Equipos,
Materiales, Mapa, Registros, Correspondencia, Cierres) muestran los de **todos** los proyectos
juntos y no hay forma de ver solo uno. Y la configuración que hace la gente está repartida en
unas diez pantallas de distintos módulos.

## Referencia de la industria (investigada el 2026-12-28)

Procore, Autodesk Construction Cloud y Buildertrend coinciden en:

1. **Selector de proyecto siempre visible arriba**, que recuerda la elección y solo lista los
   proyectos a los que la persona tiene acceso.
2. **Dos niveles de herramientas**: de proyecto (filtradas por el elegido) y de organización
   (recursos compartidos y vistas consolidadas). Buildertrend ofrece además «todas las obras».
3. **Configuración en dos niveles**: organización (Account/Company Admin) y proyecto
   (Project Admin).

## Diseño

### Selector global

- En la barra superior de todas las páginas de la plataforma: **«Todos los proyectos»** o uno.
- Lista solo los proyectos que el rol de la persona le deja ver (ADR-0047, `core/policies.py`).
- La elección se guarda en la **sesión** (no en la BD) y se mantiene al navegar. Un parámetro de
  URL (`?proyecto=<id>`) la cambia, para que los enlaces compartidos abran el proyecto correcto.
- Un proyecto guardado que la persona ya no puede ver se descarta en silencio y vuelve a «Todos»
  (nunca 403 por la elección guardada, nunca datos del proyecto ajeno).
- Las páginas que ya viven dentro de un proyecto (`/plataforma/proyectos/<id>/…`) fijan la
  elección a ese proyecto.

### Qué filtra cada módulo

| Módulo | Con un proyecto | Con «Todos» |
|---|---|---|
| Inventario | Solicitudes, lugares y mapa de acopios del proyecto + lugares sin proyecto (bodegas generales) | Todo (como hoy) |
| Equipos | Equipos asignados al proyecto (`EquipmentProject`), usos, preoperacionales, tanqueos y viajes del proyecto | Toda la flota |
| Materiales | Inventario, compras, salidas, traslados del proyecto | Consolidado |
| Mapa y capas | Registros y acopios del proyecto + capas generales (las capas no tienen proyecto) | Todo |
| Registros | Los de tareas del proyecto | Todos, incluidos los sin tarea |
| Correspondencia | Comunicaciones, entregables y pendientes del proyecto | «Mis pendientes» de todos |
| Cierres | Cierres del proyecto | Matriz de la organización (como hoy) |

**No se filtran** (recursos de la organización): catálogos de artículos y materiales,
proveedores, flota (como recurso), trabajadores, plantillas de formularios, usuarios. Donde
aplica, muestran en qué proyectos se usan.

El filtro va **siempre en el servidor**, sobre `scoped_qs` y la política de acceso por proyecto: la
elección del selector solo **reduce** lo que ya se podía ver; nunca amplía.

### ⚙ Configuración (dos niveles)

- **Del proyecto** (si hay uno elegido y el rol lo permite): General (nombre, fechas, niveles de
  ubicación/frentes) y Correspondencia (prefijo del radicado, responsable por defecto, plazos).
- **De la organización**: General (nombre, días de pago), Usuarios y accesos, Mano de obra
  (factor prestacional), Correspondencia (tipos, cuentas de correo, reglas, seguimiento).
- Cada persona ve solo lo que puede cambiar. Las URLs viejas redirigen (301/302) a las nuevas.

### Menú lateral

General (Inicio, Proyecto ▸ pestañas del proyecto elegido), Operación (Inventario, Equipos,
Materiales, Mapa y capas, Registros, Correspondencia, Cierres), Recursos (Catálogos,
Trabajadores, Flota), ⚙ Configuración.

## Entregas

1. **Selector global y filtro por proyecto** en los módulos de la tabla (Inventario primero).
2. **⚙ Configuración** en dos niveles, moviendo las páginas actuales con redirecciones.
3. **Menú lateral** reorganizado.

Cada entrega con su PR, pruebas y documentación. Fuera de alcance: la app móvil.

## Reglas y pruebas

- Uso sencillo: el selector es un solo control; sin pasos extra para quien tiene un solo proyecto
  (con uno solo, queda elegido y el control se muestra como texto).
- Pruebas por módulo: con un proyecto elegido no aparece nada de otro; con un proyecto sin
  acceso guardado en la sesión se vuelve a «Todos»; `?proyecto=` de otra organización → «Todos»
  sin fugas; el consolidado sigue igual que hoy.
- Accesibilidad: el selector es un `<select>`/formulario GET nativo, funciona sin JS (la web es
  server-rendered, sin JS nuevo salvo enviar al cambiar).
- Documentación: ADR (siguiente libre, 0056) y `docs/arquitectura`.
