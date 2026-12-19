# ADR-0046: Microsoft 365 y Outlook por Graph, con permisos delegados y dos lectores en un flujo

- **Estado:** Aceptada (amplía [ADR-0045](0045-ingesta-de-correo-por-imap.md))
- **Fecha:** 2026-12-15

## Contexto

Microsoft eliminó la autenticación con contraseña en IMAP, así que las cuentas de Microsoft 365 y de Outlook personal no se pueden vincular con C2. La pieza C3 agrega un segundo lector. Lo que pasa después de leer un correo (deduplicación, hilo, reglas, bandeja, radicación y auditoría) es lo de C2.

Spec: `plans/2026-12-15-correspondencia-c3-microsoft-design.md`. Plan: `plans/2026-12-15-correspondencia-c3-microsoft-plan.md` (decisiones ⚑D1–⚑D27, con las fuentes de Microsoft).

## Decisión

**1. Permisos delegados, solo de lectura.** Quien conecta la cuenta inicia sesión en Microsoft y aprueba `Mail.Read`. `Mail.Read.Shared` se pide únicamente si la cuenta es un buzón compartido. No hay permisos de aplicación (darían todos los buzones de la empresa), de escritura ni de envío.

**2. Una sola app de SUNO, multitenant,** para empresas y cuentas personales. La credencial de la app y la llave de cifrado son del servidor, no de cada organización.

**3. Código de autorización con PKCE, `state` y `nonce`.** `MailOAuthFlow` dura 10 minutos, sirve una vez y solo vale para el usuario y la sesión que lo crearon. El `id_token` se valida con la firma, el destinatario, el `nonce`, el emisor exacto de su organización y el emisor de la llave. La identidad guardada es `tid` + `oid`; el correo solo se usa para avisar de que se eligió otra cuenta.

**4. Dos lectores, un flujo.** `mail_reader.Reader` es la interfaz. `imap_reader` es el código de C2 y `graph_reader` el de Microsoft. `mail_sync` conserva arriendo, límites, clasificación, cuarentena, espera y pausa.

**5. Lectura en dos fases.** Lo anterior se lee por fecha, del más viejo al más nuevo, y lo nuevo con `messages/delta`. Empezar con `delta` perdería correos: con `$filter` entrega como mucho 5000. Si Microsoft rechaza la marca de `delta`, se vuelve a leer por fecha desde un día antes de la última ronda completa.

**6. Sondeo cada 5 minutos, sin webhooks.** Las notificaciones no existen con permisos delegados en buzones compartidos, exigen un punto público más y hay que renovarlas.

**7. Una falla se trata según de quién es.** Permiso retirado o buzón sin acceso: pausa inmediata. El token se borra solo cuando el servidor de tokens dice que ya no sirve (`invalid_grant`, `interaction_required`, `consent_required`); con cualquier otra negativa, también un 403 de Graph, se conserva y «Reanudar» sirve cuando se arregla. Límite de ritmo: se espera lo que diga Microsoft. Credencial de la app inválida, o la app que no existe o está desactivada (`unauthorized_client` con `AADSTS700016`, `70001` o `7000112`): es de SUNO, no pausa ninguna cuenta. Estas dos distinciones se agregaron en la revisión de código de C3.

**8. Sin dependencias nuevas.** `http.client` con destinos fijos, sin redirecciones, con tope de bytes y plazo absoluto; `PyJWT` y `cryptography` ya eran dependencias.

## Consecuencias

- El servidor sale por 443 a `login.microsoftonline.com` (desde `api` y `worker`) y a `graph.microsoft.com`.
- En casi todas las empresas un administrador aprueba la app una vez. La app no tiene editor verificado: la pantalla de Microsoft lo dice.
- El secreto de la app vence. Hay que renovarlo antes (`docs/operacion/microsoft-entra.md`).
- Revertir la migración 0037 deja las cuentas de Microsoft desactivadas y sin token, y conserva sus correos.
- Limitaciones conocidas: `plans/2026-12-15-correspondencia-c3-issues.md`.

## Alternativas descartadas

- **Permisos de aplicación con RBAC de Exchange:** más privilegio del necesario y una configuración de PowerShell en cada empresa.
- **IMAP con OAuth (XOAUTH2):** reutiliza el lector de C2, pero pide `IMAP.AccessAsUser.All`, que permite escribir y borrar.
- **`msal`:** agrega `requests` y cuatro paquetes más, y no valida la firma del `id_token`.
- **Certificado en lugar de secreto:** es lo que recomienda Microsoft en producción. Queda para después: hoy el certificado viviría en el mismo servidor que el secreto y también habría que renovarlo.

## Referencias

- Microsoft: [message: delta](https://learn.microsoft.com/en-us/graph/api/message-delta), [cambios en los correos de una carpeta](https://learn.microsoft.com/en-us/graph/delta-query-messages), [código de autorización](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow), [validar tokens](https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens), [consentimiento del administrador](https://learn.microsoft.com/en-us/entra/identity-platform/v2-admin-consent).
- RFC 7636 (PKCE), RFC 9700 (buenas prácticas de seguridad de OAuth 2.0), RFC 9110 (`Retry-After`).
- [ADR-0035](0035-orden-de-bloqueos.md) (bloqueos), [ADR-0045](0045-ingesta-de-correo-por-imap.md) (C2).
