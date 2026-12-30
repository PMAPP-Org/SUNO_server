# ADR-0057: ⚙ Configuración en dos niveles, con las páginas de siempre en rutas nuevas y las viejas redirigidas

- **Estado:** Aceptada
- **Fecha:** 2026-12-28
- **Rama:** `feat/configuracion-dos-niveles` (entrega 2 de `plans/2026-12-28-navegacion-por-proyecto-design.md`; plan en `plans/2026-12-28-configuracion-dos-niveles-plan.md`)

## Contexto

La configuración que hace la gente estaba repartida en nueve pantallas de cinco módulos: «Organización» (días de pago) en el menú, el factor prestacional dentro de Trabajadores, los niveles de ubicación dentro de la matriz de cada obra, la configuración de correspondencia de la obra dentro de su pestaña, y tipos, cuentas de correo, reglas y seguimiento dentro de Correspondencia de la organización. Procore, Autodesk Construction Cloud y Buildertrend separan la configuración en dos niveles: la de la organización (Account/Company Admin) y la del proyecto (Project Admin).

Cada una de esas páginas ya tenía su propia regla de acceso (`core/policies.py`, roles por proyecto de ADR-0047) y sus pruebas, formularios, bloqueos y auditoría.

## Decisión

1. **Una entrada «⚙ Configuración»** en el menú (`/plataforma/configuracion/`) con dos niveles:
   - **Del proyecto**: General (datos de la obra y niveles de ubicación) y Correspondencia (prefijo del radicado, responsable por defecto y plazos). El proyecto es el de la URL; desde el menú, el elegido en la barra (ADR-0056) o el único elegible; con «Todos», la portada lista los proyectos donde la persona tiene alguna pestaña para que elija uno.
   - **De la organización**: General (días de pago), Usuarios y accesos (enlace a la página de siempre), Mano de obra (factor prestacional) y Correspondencia (tipos, cuentas de correo, reglas y seguimiento).
2. **Cada pestaña es la vista de siempre, en una ruta nueva y con el mismo nombre de ruta.** Los módulos se montan un nivel más arriba (`plataforma/` o `plataforma/proyectos/<id>/`) y cada patrón lleva su ruta completa, así que todos los `reverse()` y `{% url %}` apuntan solos a la ruta nueva. Las vistas no cambian salvo el menú activo: mismas comprobaciones, formularios, `transaction.atomic` y `audit.record`.
3. **La página contenedora no amplía ningún acceso.** `core/settings_nav.py` calcula las pestañas con la misma cadena de comprobaciones de cada vista y las mismas políticas. Si una pestaña se ve, su vista deja entrar; si no se ve, la URL directa da el mismo 403/404 de antes. La portada y las entradas del proyecto y de Correspondencia solo redirigen a una pestaña visible. Sin ninguna, la portada da 403; la entrada de un proyecto da 404 si es de otra organización o la persona no lo ve, y si lo ve, el código de sus pestañas: 404 si las dos darían 404 (sin Presupuestos ni Correspondencia de esa obra) y si no 403. La entrada del menú (`navigation.SETTINGS`) va solo si hay al menos una pestaña; «Organización» sale del menú porque ahora es la pestaña General.
4. **Una cabecera común** (`{% settings_nav %}`): nivel, pestañas del nivel y subpestañas de Correspondencia. Es lo que hace de las páginas una sola: sin JS nuevo.
5. **Las rutas viejas redirigen** (`core/legacy.moved`): 301 en `GET`/`HEAD` con la query string, 308 en `POST` para que un formulario abierto antes del despliegue se repita en la ruta nueva en vez de perderse. La redirección no consulta nada, no mira permisos (no revela si un proyecto o una fila existe) y está exenta de CSRF porque no cambia nada; la ruta nueva aplica login, CSRF y permisos. La query se re-codifica (`request.GET.urlencode()`), nunca se copia cruda.
6. **Lo que no se mueve**: las rutas de Microsoft (`correspondencia/microsoft/retorno/`, `aprobacion/`, `resultado/`), registradas en Microsoft Entra; Usuarios y accesos, que se enlaza (es una página de trabajo grande y su lugar en el menú se revisa en la entrega 3); y los catálogos y datos de trabajo (directorio, tipos y colecciones de equipos, tarifas y tramos, proveedores, estaciones y tanques de combustible, bodegas, catálogos de materiales y artículos, capas y formularios del mapa), que se crean y usan en el trabajo diario de su módulo. Configuración es un parámetro que cambia cómo se comporta el sistema para toda la organización o toda una obra.
7. **Los encabezados de los módulos** pierden las pestañas que se movieron y llevan en su lugar un enlace «Configuración» a la pestaña correspondiente, solo si esa pestaña se ve.
8. **Configuración solo para quien puede cambiar algo** (decisión del usuario, 2026-12-29; resuelve ⚑9 del plan). Una pestaña se pinta solo si la persona puede modificar algo en ella, y la entrada del menú solo si hay al menos una. Tipos de comunicación exige gestionar el directorio (`can_manage_correspondence_directory`) y Mano de obra gestionar el registro (`can_manage_labor_registry`); las demás ya solo abrían para quien cambia algo. La lectura de siempre no se quita: Tipos y el factor prestacional siguen abriendo en solo lectura por su URL (y `settings:correspondence` lleva a quien solo lee a los Tipos), pero sin pestaña, sin cabecera común y sin el enlace «Configuración» de las subnavegaciones de Correspondencia y Mano de obra.

**Enmienda (2026-12-29, decisión del usuario):** a la configuración **solo se entra por ⚙ Configuración**. Las subnavegaciones de Correspondencia (de la obra y de la organización), Mano de obra y la Matriz ya no llevan el enlace «Configuración», y la ayuda de importar la matriz nombra los niveles de ubicación sin enlace. Las URL siguen abriendo con sus permisos de siempre: esto es navegación, no control de acceso.

## Consecuencias

- Los enlaces y marcadores viejos siguen funcionando; los navegadores recuerdan el 301.
- Una página de trabajo nueva con parámetros de comportamiento va como pestaña: su vista bajo `…/configuracion/`, su función de visibilidad en `settings_nav.py` con la misma cadena de comprobaciones y su prueba de «sin permiso no aparece y la URL da el código de siempre».
- Quien solo consulta Correspondencia o Mano de obra ya no ve «⚙ Configuración» (decisión 8); lee los Tipos y el factor por su URL, como antes.
- Una prueba de invariante (pestaña visible ⇔ la persona puede modificar algo en ella, para diez perfiles; en las páginas que solo abren para quien las cambia es su 200, y en Tipos y el factor, la acción de escribir), una aparte de que la lectura sigue abriendo sin pestaña, y otra sobre el resolver (toda ruta nueva bajo `configuracion/` tiene su ruta vieja `moved`) evitan que `settings_nav.py` y las vistas se separen.
- Renombrar un proyecto o la organización no existía y sigue sin existir: General los muestra sin editarlos; las fechas de la obra salen del cronograma.
- La entrega 3 reorganiza el resto del menú lateral.
