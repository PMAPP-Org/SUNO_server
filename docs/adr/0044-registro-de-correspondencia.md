# ADR-0044: Registro de correspondencia por obra, radicado y estado derivado

- **Estado:** Aceptada (amplía [ADR-0022](0022-matriz-de-permisos-por-seccion.md) con la sección `CORRESPONDENCE`)
- **Fecha:** 2026-12-09

## Contexto

El usuario pidió un módulo de **Correspondencia**: vincular cuentas de Gmail, Outlook y Hostinger, clasificar los correos, llevar historial y trazabilidad, controlar qué solicitudes se respondieron, llevar el cronograma de entregables y mantener un directorio. En las entidades públicas colombianas lo entregado sin radicar no tiene validez, así que el valor central es saber quién mandó qué, cuándo y con qué número.

El módulo se parte en cuatro piezas (decisión del usuario del 2026-12-09):

| Pieza | Alcance |
|---|---|
| **C1** (este ADR) | Registro de comunicaciones con radicado, directorio, catálogo de tipos con plazos, control de respuestas y tablero. Carga manual o desde `.eml`. |
| C2 | Ingesta automática por IMAP (Hostinger, Gmail, Google Workspace), reglas de clasificación y bandeja "Por clasificar". |
| C3 | Conector Microsoft 365 / Outlook por OAuth (Microsoft Graph). |
| C4 | Cronograma de entregables y avisos. Los avisos son dentro de SUNO, no por correo ([ADR-0048](0048-seguimiento-de-correspondencia-dentro-de-suno.md)). |

Spec: `plans/2026-12-09-correspondencia-c1-registro-design.md`. Plan: `plans/2026-12-09-correspondencia-c1-registro-plan.md` (decisiones ⚑D1–⚑D27).

## Decisión

**1. Una comunicación pertenece a una obra y tiene radicado.** El radicado es `PREFIJO-E|S-AAAA-NNNN`. El consecutivo es independiente por obra, sentido y **año de la radicación** (la fecha local del registro, no la del documento, ⚑D6) y se toma en `CorrespondenceCounter` con `select_for_update` dentro de la transacción, con el proyecto bloqueado antes (orden de [ADR-0035](0035-orden-de-bloqueos.md): proyecto → `nonce` → contador → comunicaciones citadas). El radicado no cambia nunca: no se editan el radicado, el sentido ni el proyecto. Anular deja el número ocupado. El prefijo es `Project.correspondence_prefix` (si está vacío, el `code` normalizado o `PRY`), queda fijo con el primer radicado y solo se cambia mientras la obra no tenga comunicaciones.

**2. La obligación de responder vive en la comunicación y el estado se deriva** (enfoque A, sin entidad "solicitud" aparte). Los estados son anulada, informativa, respondida a tiempo, respondida tarde, cerrada sin respuesta, vencida y pendiente, en ese orden de reglas. Se calculan igual en Python (`correspondence/states.py`) y en SQL (`correspondence/queries.py`, para filtrar y contar); una prueba comprueba que coinciden. Una entrante que requiere respuesta es algo que **debemos**; una saliente, algo que **nos deben**. Una respuesta se registra en `CommunicationResponse`: mismo proyecto, sentidos opuestos, la solicitud con respuesta requerida, ninguna anulada.

**3. Plazos en tres niveles, guardados en cada comunicación.** El tipo (organización), el tipo en la obra (`ProjectCommunicationTerm`) y la entidad de la contraparte (plazo `inbound` u `outbound` según el sentido). La obra decide si se requiere respuesta; para los días gana la entidad, luego la obra y luego el tipo. Cada plazo cuenta en días **hábiles** (lunes a viernes sin los festivos de Colombia, Ley 51 de 1983, calculados en `correspondence/holidays.py`) o **calendario** (si vence en día no hábil se corre al siguiente). La fecha límite se propone en el formulario, se puede editar y se guarda; cambiar un plazo después no toca lo ya radicado.

**4. Soportes inmutables en dos pasos** (como la importación de costos de [ADR-0036](0036-importaciones-en-dos-pasos.md)). El `.eml` se analiza **al subirlo**, con los bytes de la petición (biblioteca estándar `email`; el HTML del correo nunca se pinta: se pasa a texto con `html.parser`). El original y sus anexos van al almacén con `BlobStore.put_blob` **sin fila `Blob`**; sus huellas viajan en un token firmado (1 h) con un `nonce` de un solo uso (`CommunicationFormToken`). Al radicar se comprueba cada objeto con `head` fuera de la transacción y se registran `Blob` y `CommunicationFile` dentro de ella. Lo subido y no radicado no tiene fila `Blob` y lo borra el GC de subidas sin confirmar de [ADR-0007](0007-adjuntos-s3-por-contenido.md). El puerto `BlobStore` no cambia. `Blob.mime` admite `application/octet-stream` para un `.eml`, un `.msg` o un anexo cualquiera; la lista blanca de la app (`MimeType`) no cambia (⚑D8, ⚑D9). La descarga es siempre `attachment` por URL prefirmada, con nombre generado por el servidor.

**5. Directorio y tipos de la organización.** Entidades (con dominios de correo, sin los públicos, y un dominio en una sola entidad activa) y contactos (correo único entre activos) compartidos entre obras; no tocan contratos ni compras. Toda organización nace con siete tipos (señal `post_save` y migración `0035` para las existentes).

**6. Sección nueva `CORRESPONDENCE` en la matriz** (⚑D2): Gestor, Colaborador y Consulta. Las comunicaciones siguen el alcance por proyecto de la concesión; el directorio y los tipos se leen con cualquier alcance y se gestionan con `update` + `delete` de toda la organización. Propietario y Administración la reciben como Gestor (`LEGACY_GRANTS` y migración).

**7. Proveedores de correo para C2 y C3.** C2 entra por **IMAP** (Hostinger; Gmail y Google Workspace con contraseña de aplicación). C3 entra por **Microsoft Graph con OAuth**, porque Microsoft eliminó la autenticación básica en IMAP. **Gmail por API no se usa**: leer correo exige alcances restringidos con una auditoría de seguridad anual (CASA). C4 trae los entregables y los avisos.

## Consecuencias

- El tablero (debemos y nos deben, vencen en 7 días, % a tiempo en 90 días, días promedio de respuesta) se calcula al abrir la página, con el estado en SQL.
- La web sigue [ADR-0020](0020-plataforma-web-con-vistas-django.md): sin JavaScript. "Recalcular plazo" es un botón del formulario; al radicar, si la propuesta cambió un campo que el usuario no tocó, se vuelve a mostrar el formulario con un aviso (⚑D11).
- Todas las escrituras pasan por servicios con `scoped_qs`, bloqueos y `audit.record` (códigos `communication.*`, `correspondence*.*`, `communication_type.*`). El Admin de Django es de solo lectura.
- Limitaciones conocidas (borradores de issues en `plans/2026-12-09-correspondencia-c1-issues.md`): sin avisos por correo hasta C4; los `.msg` no se analizan; un festivo nuevo exige un cambio de código; sin vista de la organización con todas las comunicaciones; el radicado usa el año de la radicación; lo subido y no radicado se pierde a las 24 h.

## Alternativas descartadas

- **Una entidad "solicitud" aparte** (enfoque B): duplicaba datos de la comunicación y obligaba a mantener dos estados en sincronía.
- **Radicado global de la organización:** la radicación se lleva por obra, que es como la piden las entidades contratantes.
- **Un método nuevo `BlobStore.read_object` para releer el `.eml` al radicar:** más I/O y otro método en los dos adaptadores, sin ganancia.
- **Gmail por API:** auditoría CASA anual.
- **Una app Django propia con sus migraciones:** el resto de módulos de negocio vive en `core` (⚑D1).

## Referencias

- Spec y plan de C1 (arriba).
- [ADR-0007](0007-adjuntos-s3-por-contenido.md) (adjuntos y GC), [ADR-0020](0020-plataforma-web-con-vistas-django.md) (web sin JavaScript), [ADR-0022](0022-matriz-de-permisos-por-seccion.md) (matriz de permisos), [ADR-0035](0035-orden-de-bloqueos.md) (orden de bloqueos), [ADR-0036](0036-importaciones-en-dos-pasos.md) (dos pasos con token).
- Google: [verificación de alcances restringidos](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification). Microsoft: [fin de la autenticación básica](https://learn.microsoft.com/en-us/exchange/clients-and-mobile-in-exchange-online/deprecation-of-basic-authentication-exchange-online) y [notificaciones de Outlook en Graph](https://learn.microsoft.com/graph/outlook-change-notifications-overview). Hostinger: [configuración IMAP](https://www.hostinger.com/support/1575756-how-to-get-email-account-configuration-details-for-hostinger-email/).
