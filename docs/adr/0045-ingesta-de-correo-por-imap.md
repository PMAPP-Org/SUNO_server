# ADR-0045: Ingesta de correo por IMAP, credenciales cifradas y clasificación en orden fijo

- **Estado:** Aceptada (amplía [ADR-0044](0044-registro-de-correspondencia.md))
- **Fecha:** 2026-12-12

## Contexto

La pieza C2 del módulo de Correspondencia hace que el correo de la empresa entre solo al registro de C1. Los proveedores del usuario son Hostinger, Gmail y Google Workspace (IMAP con contraseña o contraseña de aplicación) y Microsoft 365, que eliminó la autenticación básica en IMAP y queda para C3 (Graph con OAuth). Gmail por API no se usa: sus alcances de lectura exigen una auditoría CASA anual (ADR-0044, decisión 7).

La ingesta abre conexiones salientes a servidores que escribe un usuario, guarda credenciales de terceros y radica sin que una persona lo pida. Spec: `plans/2026-12-12-correspondencia-c2-imap-design.md`. Plan: `plans/2026-12-12-correspondencia-c2-imap-plan.md` (decisiones ⚑D1–⚑D30).

## Decisión

**1. IMAP de solo lectura con la biblioteca estándar.** `imaplib` sobre un socket abierto a la IP ya validada, TLS implícito (993) o STARTTLS obligatorio (143), `EXAMINE` y `BODY.PEEK`: SUNO nunca marca, mueve ni borra nada en el buzón. `AUTHENTICATE PLAIN` (UTF-8) si el servidor lo ofrece. Ningún literal pasa de 25 MB. Sin dependencias nuevas.

**2. Lectura incremental por carpeta.** `MailFolderCursor` guarda `UIDVALIDITY` y el último UID de Recibidos y de Enviados (`\Sent` de RFC 6154, la carpeta elegida o un nombre conocido). Un `UIDVALIDITY` distinto relee desde `since`; la deduplicación evita repetir. Hasta 200 UIDs por carpeta y 240 s por cuenta en cada corrida. El periódico `correspondence.sync_mail` corre cada 5 min por organización; "Sincronizar ahora" encola `correspondence.sync_mail_account`.

**3. Un correo, una transacción, idempotente.** Los bytes van al almacén antes; dentro de la transacción se bloquea el cursor, se radica o se deja en la bandeja y el cursor avanza. La deduplicación es por huella en la cuenta y por correo en la organización (mismo `Message-ID`, remitente, asunto y fecha; contra lo radicado a mano en C1, solo `Message-ID`), **con `UNIQUE` en la BD**: dos cuentas que reciben el mismo correo a la vez lo meten una vez. Un correo que revienta por un error inesperado queda en la bandeja como "no se pudo leer" y la cuenta sigue.

> **Cambio del 2026-12-18 (#182).** Hasta ese día bastaba el `Message-ID`: si un remitente mal configurado lo repetía en otro correo, el segundo se perdía sin que nadie lo viera en SUNO. Ahora, si el remitente, el asunto o la fecha (con un minuto de margen) son distintos, el correo se guarda en "Por clasificar" con una nota y **nunca se radica solo**, aunque coincida una regla, un hilo o un radicado reservado: una persona decide. No se usa la huella de los bytes porque el mismo correo en dos cuentas llega con bytes distintos (`Received`, `Delivered-To`) y entraría dos veces.
>
> La fila guarda `repeat_number`: 0 en el primero y 1, 2… en los que repiten su `Message-ID`. La restricción única es (organización, `Message-ID`, número). Dos cuentas que leen a la vez calculan el mismo número, una choca, se deshace y compara otra vez con la fila de la otra ya visible: es una copia, o toma el número siguiente. Así el margen de un minuto, que un índice no puede expresar, no necesita una huella guardada. Una respuesta que cita un `Message-ID` compartido no se liga sola.

**4. Una cuenta la lee un proceso a la vez** con un arriendo en la fila (`UPDATE` condicionado, 15 min), no con un bloqueo de la BD abierto durante la red.

**5. Clasificación en orden fijo, pura** (`correspondence/classify.py`): en Enviados, radicado reservado (antes de todo hilo); hilo por `In-Reply-To`/`References`; hilo por radicado en el asunto; reglas por prioridad; en modo personal se ignora lo que no viene del directorio; obra por defecto; bandeja. Un hilo que apunta a dos obras no decide. Un hilo solo radica si el remitente (en Enviados, algún destinatario) es un contacto o un dominio de la entidad contraparte: el `From` se falsifica fácil y los radicados son predecibles, así que lo demás espera en la bandeja con la propuesta del hilo. Las reglas combinan sus condiciones con "y".

**6. La ingesta radica con el servicio de C1** y un usuario de servicio por organización ("Ingesta de correo": `AppUser` inactivo, sin contraseña utilizable y sin membresía), sin política: la autoriza la configuración que solo crea el Gestor de toda la organización. La auditoría lleva `source = mail`, la regla y la razón. Lo que no pasa la validación de C1 va a la bandeja con el motivo.

**7. Credenciales cifradas con `MultiFernet`** y una llave propia (`SUNO_MAIL_SECRET_KEYS`, distinta de `SECRET_KEY`; o `…_FILE`), con el `id` de la cuenta dentro del texto cifrado; `rotate_mail_secrets` re-cifra con la llave nueva. Sin llave no hay ingesta. La contraseña no sale nunca (vistas, Admin, auditoría, logs); los errores guardados son mensajes fijos por tipo. Desactivar una cuenta borra su contraseña. Tres fallas de autenticación seguidas la pausan; las de red esperan el doble cada vez (hasta 1 h) y a las 24 h de racha la pausan.

**8. Defensa contra SSRF:** nombre (no IP), puerto atado al modo, lista de permitidos opcional (`SUNO_MAIL_HOST_ALLOWLIST`), rechazo si alguna dirección resuelta no es pública (también IPv4 interna dentro de IPv6) y conexión a la IP validada con verificación del nombre.

**9. Bandeja "Por clasificar".** Cada correo guarda sus cabeceras, el texto plano y sus archivos ya registrados; se radica con el formulario de C1 (sin volver a leer el almacén) o se descarta con motivo. La ve quien lee la correspondencia de la obra propuesta; sin obra, quien tiene alcance de organización.

## Consecuencias

- El worker abre conexiones salientes a 993/143 (`docs/arquitectura/contenedores.md`); en producción salen (`ufw default allow outgoing`), pero un proveedor de hosting podría bloquearlas.
- `MailMessage` y los `.eml` no se borran: son el respaldo de lo radicado y del descarte (`docs/seguridad/retencion.md`).
- La matriz no cambia: cuatro políticas nuevas sobre la sección `CORRESPONDENCE`.
- Limitaciones conocidas (borradores en `plans/2026-12-12-correspondencia-c2-issues.md`): sin IMAP IDLE (hasta 5 min de demora); Microsoft 365 hasta C3; contraseñas de aplicación de Google sujetas a su política; sin purga de descartados; el mismo correo en dos cuentas entra por la primera; sin carpetas distintas de Recibidos y Enviados; si el primer correo se cargó a mano en C1 y no está en la ingesta, otro con el mismo `Message-ID` cuenta como repetido y no se guarda (no hay con qué comparar); una copia a la que una lista de correo le cambió el remitente o el asunto entra aparte, a la bandeja; los correos que se saltaron antes del 2026-12-18 no se recuperan (#182). Resueltas después: "Probar conexión" tiene límite de intentos por usuario con `core/ratelimit.py` (#180); el índice de `Communication.message_id` es sobre su MD5, como el de `mail_message` (#185).

## Alternativas descartadas

- **Una librería IMAP de terceros** (`imapclient`, `aioimaplib`): la estándar alcanza con un tope de literales y un cliente de 300 líneas.
- **Bloqueo de la BD durante la lectura** (`SELECT … FOR UPDATE` o `pg_advisory_lock`): una transacción abierta durante la red, o un bloqueo invisible para el reaper.
- **Deduplicar solo con `exists()`**: carrera entre cuentas.
- **Gmail API y OAuth de Google** (CASA) y **Microsoft por IMAP** (sin autenticación básica).
- **Un doble de `imaplib` en las pruebas:** un servidor IMAP en memoria sobre `socketpair` prueba el protocolo real.

## Referencias

- RFC 3501 (IMAP4rev1: `UIDVALIDITY`, `EXAMINE`, `BODY.PEEK`, `n:*`), RFC 6154 (SPECIAL-USE), RFC 4616 (PLAIN), RFC 5530 (códigos de respuesta), RFC 8314 (TLS implícito para correo).
- OWASP, *Server-Side Request Forgery Prevention Cheat Sheet*; NIST SP 800-57 (rotación de llaves).
- `cryptography`, [Fernet y MultiFernet](https://cryptography.io/en/latest/fernet/).
- Google, [contraseñas de aplicación](https://support.google.com/accounts/answer/185833).
- [ADR-0006](0006-cola-de-jobs-en-postgres.md) (cola), [ADR-0007](0007-adjuntos-s3-por-contenido.md) (blobs), [ADR-0020](0020-plataforma-web-con-vistas-django.md) (web), [ADR-0035](0035-orden-de-bloqueos.md) (bloqueos), [ADR-0044](0044-registro-de-correspondencia.md) (C1).
