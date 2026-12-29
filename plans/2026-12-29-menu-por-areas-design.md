# Navegación por proyecto, entrega 3: menú lateral por áreas

Continúa `plans/2026-12-28-navegacion-por-proyecto-design.md` (entregas 1 y 2 ya en `master`:
selector global ADR-0056 #264, configuración en dos niveles ADR-0057 #265). Aprobado por el
usuario el 2026-12-29.

## Problema

Las herramientas de una obra viven como ~14 pestañas dentro de la página del proyecto
(`projects/_header.html`): Cronograma, Gantt, Historial, Presupuestos, Matriz, Control, Cierres,
Flujo de caja, Costos, Contratos, Materiales, Tareo, Correspondencia, Importar XML. Para llegar a
una hay que entrar a Proyectos, abrir la obra y buscar la pestaña.

## Práctica de la industria

Procore, Autodesk Construction Cloud (Build), Oracle Primavera Cloud/Aconex y Buildertrend usan
el mismo patrón: el proyecto se elige en un selector arriba y las herramientas son entradas de
primer nivel del menú, agrupadas por área (gestión de proyecto / planificación, finanzas /
costos, campo / operación). «Proyecto» es el contexto, no una sección con pestañas.

## Diseño

### Menú lateral

```
General         Inicio · Proyectos · Mapa
Planificación   Cronograma · Gantt · Historial · Importar XML
Costos          Presupuestos · Matriz de homologación · Control (valor ganado)
                Costos · Flujo de caja · Cierres · Contratos
Operación       Registros · Correspondencia · Tareo · Equipos · Inventario · Materiales
⚙ Configuración
```

- Cada entrada aparece solo si la persona tiene acceso a esa herramienta: en la obra elegida
  si hay una, o en alguna obra si está en «Todos». Mismas políticas de `core/policies.py` y
  roles por proyecto (ADR-0047) que hoy deciden cada pestaña; un grupo sin entradas no se pinta.
- Con un proyecto elegido, la entrada abre la herramienta de ese proyecto (la URL de hoy,
  `/plataforma/proyectos/<id>/…`).
- Con «Todos»:
  - las herramientas con vista de organización la abren (Cierres, Correspondencia, Equipos,
    Inventario, Registros, Mapa, Materiales/catálogo, Tareo/trabajadores si existe);
  - las que solo existen por obra (Cronograma, Gantt, Historial, Importar XML, Presupuestos,
    Matriz, Control, Costos, Flujo de caja, Contratos) abren un **elegidor de obra**: lista corta
    de las obras donde la persona puede usar esa herramienta; elegir una fija el selector y abre
    la herramienta. Con una sola obra posible se va directo.
- Entrada activa: la del módulo que se está viendo (`sidebar_active`), también dentro de las
  rutas del proyecto.

### Página del proyecto

- `Proyectos` queda como lista de obras y una ficha (datos generales y resumen: avance, fechas,
  accesos rápidos a las herramientas disponibles).
- Las pestañas del encabezado del proyecto desaparecen o se reducen a las de la misma área
  (p. ej. dentro de Costos: Presupuestos · Matriz · Control · …), para que la navegación primaria
  sea el menú. Decidir en el plan (⚑) qué subnavegación queda.

### URLs

- Las vistas y URLs de hoy no cambian; cambia cómo se llega. Nada que redirigir salvo rutas
  nuevas de entrada (`/plataforma/<herramienta>/` → herramienta del proyecto elegido o elegidor).

### Pendientes de las entregas 1 y 2 que entran aquí

- Insignia de Correspondencia del menú filtrada por la obra elegida.
- Hallazgo 9 de la entrega 1: el filtro propio de Equipos/Correspondencia (`?project=`,
  `?obra=`) contradice la barra; decidir que el filtro de página siga a la barra (cambiarlo
  cambia el selector) o desaparezca donde sobra.
- Usuarios y accesos (⚑5 de la entrega 2): decidir si entra con la cabecera de Configuración.

### Fuera de alcance

App móvil; vistas de portafolio nuevas para herramientas que hoy solo existen por obra.

## Pruebas

- Menú por perfil y por elección (Todos / obra A / obra B): cada entrada visible ⇔ su destino
  abre con 200 (invariante como la de ADR-0057), sin nombrar obras sin acceso.
- Elegidor de obra: solo obras con acceso a esa herramienta; elegir fija el selector; ajena →
  sin fuga.
- Insignia de Correspondencia con obra elegida.
- Conteo de consultas del menú acotado (no N+1 por entrada ni por obra).
