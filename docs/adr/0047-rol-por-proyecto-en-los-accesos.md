# ADR-0047: Rol propio por proyecto en los accesos

- **Estado:** Aceptada (amplía [ADR-0022](0022-matriz-de-permisos-por-seccion.md))
- **Fecha:** 2026-12-26

## Contexto

Cada persona tenía un solo rol por sección, aplicado a todos los proyectos de su alcance. Quien reparte accesos piensa al revés: elige un proyecto y decide qué hace cada persona en él. Además, las cuentas creadas en el Admin sin `Membership` no aparecían en "Usuarios y accesos" ni podían iniciar sesión.

## Decisión

- `SectionProjectScope.role` guarda el rol en ese proyecto; vacío equivale al del acceso (`SectionGrant.role`). `RequestContext.has_capability` usa el rol del proyecto consultado.
- `/plataforma/accesos/` abre con la lista de proyectos y las personas de cada uno; la ficha por usuario sigue en `?vista=usuarios`.
- Solo se reparten por proyecto las secciones cuyas políticas preguntan por él (`PROJECT_SCOPED_SECTIONS`). En **Equipos** el rol es el mismo en todos los proyectos, porque el filtro "el operador solo ve lo suyo" se decide con un único rol.
- Lo que no depende de un proyecto (directorio de correspondencia, catálogo de materiales) se concede si algún rol vigente lo permite.
- Las cuentas activas sin membresía se listan y se incorporan con un perfil. "Propietario" no se concede desde ahí.
- `USERS_ACCESS` también se reparte por proyecto: nombra a la persona **administradora de ese proyecto**. La página solo aparece a quien administra algún proyecto, y solo con los suyos. No puede nombrar a otros administradores, abrir fichas por usuario ni incorporar cuentas: eso es de quien administra toda la organización.
- Nadie cambia sus propios accesos, salvo el superusuario, que administra todos los de su organización aunque no tenga un acceso asignado.

## Consecuencias

- Migración `0040`: una columna con valor por defecto, sin cambio para los accesos existentes.
- `GET /v1/auth/access` no cambia de forma. Con roles distintos por proyecto, `capabilities` trae solo las comunes a todos, para no prometer de más a la app.
- Volver a una versión anterior del servidor haría que rija el rol del acceso en todos sus proyectos: antes habría que revisar las filas con `role` propio.

## Referencias

- `server/suno/core/access_services.py` (`set_project_roles`, `add_member`), `server/suno/core/tests/test_access_projects.py`.
