# Correspondencia C2: borradores de issues de limitaciones conocidas

Para crear a mano en GitHub con la etiqueta `known-issue`. Cada uno enlaza a [ADR-0045](../docs/adr/0045-ingesta-de-correo-por-imap.md). Spec: `plans/2026-12-12-correspondencia-c2-imap-design.md`; plan: `plans/2026-12-12-correspondencia-c2-imap-plan.md`.

---

## 1. Correspondencia: el correo tarda hasta 5 minutos en entrar (sin IMAP IDLE)

**Qué pasa.** Un correo que llega al buzón no aparece en SUNO de inmediato: espera a la siguiente lectura periódica.

**Por qué se dejó así.** La spec deja IMAP IDLE fuera de alcance: la lectura es por intervalo (`JOB_MAIL_SYNC_INTERVAL_SECONDS`, 300 s) desde la cola de jobs de siempre (ADR-0006).

**Cómo se nota.** Entre la llegada al buzón y el registro en SUNO pasan hasta 5 minutos (más si la cuenta está en espera tras un fallo). "Sincronizar ahora" lo adelanta a mano.

**Qué haría falta.** Un proceso de larga vida con una conexión IDLE por cuenta (o el intervalo más corto, con su costo en conexiones).

Referencia: ADR-0045.

---

## 2. Correspondencia: Microsoft 365 / Outlook no se puede vincular hasta C3

**Qué pasa.** Las cuentas de Outlook y Microsoft 365 no se pueden vincular por IMAP con contraseña.

**Por qué se dejó así.** Microsoft eliminó la autenticación básica en IMAP. La integración con Microsoft Graph y OAuth es la pieza C3.

**Cómo se nota.** "Probar conexión" contra `outlook.office365.com` falla con un rechazo de autenticación.

**Qué haría falta.** C3: OAuth con Microsoft Graph.

Referencia: ADR-0045.

---

## 3. Correspondencia: las contraseñas de aplicación de Google dependen de la política de Google

**Qué pasa.** Gmail y Google Workspace se vinculan con una contraseña de aplicación, que exige la verificación en 2 pasos y que el administrador de Workspace no las haya bloqueado.

**Por qué se dejó así.** Leer Gmail por API exige una auditoría CASA anual (ADR-0044, decisión 7); IMAP con contraseña de aplicación no.

**Cómo se nota.** Si Google revoca la contraseña de aplicación (por ejemplo, al cambiar la contraseña de la cuenta) o el administrador las bloquea, la cuenta pasa a error y se pausa a la tercera falla de autenticación.

**Qué haría falta.** OAuth de Google (XOAUTH2) con su verificación, si Google retira las contraseñas de aplicación.

Referencia: ADR-0045.

---

## 4. Correspondencia: sin purga de correos descartados ni de sus `.eml`

**Qué pasa.** Los `MailMessage` y sus `.eml` y anexos se conservan para siempre, también los descartados.

**Por qué se dejó así.** Un correo radicado es el soporte de la comunicación y uno descartado guarda por qué no se radicó. El plazo de los descartados lo debe fijar el responsable del tratamiento (`docs/seguridad/retencion.md`).

**Cómo se nota.** El almacén y la tabla `mail_message` solo crecen. El modo personal reduce lo que entra.

**Qué haría falta.** Un plazo acordado y un periódico que purgue los descartados vencidos y libere sus blobs.

Referencia: ADR-0045.

---

## 5. Correspondencia: el mismo correo en dos cuentas entra una vez, por la primera que lo lee

**Qué pasa.** Si un correo llega a dos cuentas vinculadas (por ejemplo, una dedicada y una personal en copia), SUNO lo guarda una sola vez, con la cuenta, la carpeta y el sentido de la primera lectura.

**Por qué se dejó así.** La deduplicación por `Message-ID` en la organización es una restricción `UNIQUE` en la BD (⚑D5): evita duplicados aun con lecturas simultáneas.

**Cómo se nota.** El correo aparece en la bandeja o radicado según la cuenta que se leyó primero, que puede no ser la esperada.

**Qué haría falta.** Preferir una cuenta sobre otra (por modo o por prioridad) al deduplicar.

Referencia: ADR-0045.

---

## 6. Correspondencia: solo se leen Recibidos y Enviados

**Qué pasa.** Un correo que el usuario mueve a otra carpeta (o que un filtro del servidor archiva) antes de la lectura no entra.

**Por qué se dejó así.** Leer otras carpetas está fuera de alcance de la spec.

**Cómo se nota.** Correos que se ven en el webmail en carpetas propias no aparecen en SUNO.

**Qué haría falta.** Elegir carpetas adicionales por cuenta, con su cursor.

Referencia: ADR-0045.

---

## 7. Correspondencia: "Probar conexión" no tiene límite de frecuencia

**Qué pasa.** Un Gestor de toda la organización puede usar "Probar conexión" repetidamente contra servidores públicos en 993/143.

**Por qué se dejó así.** Riesgo bajo: solo Gestores de toda la organización, solo direcciones públicas y solo esos dos puertos (defensa contra SSRF).

**Cómo se nota.** No se nota en el uso normal.

**Qué haría falta.** Aplicar el limitador de `core/ratelimit.py` a la acción.

Referencia: ADR-0045.

---

## 8. Correspondencia: el proveedor del VPS podría bloquear 993/143

**Qué pasa.** Algunos proveedores de hosting filtran los puertos de correo salientes.

**Por qué se dejó así.** Hoy salen (`ufw default allow outgoing` y la red por defecto de Compose). El riesgo depende del proveedor del VPS, que está por elegir.

**Cómo se nota.** Todas las cuentas quedan en error de red y, a las 24 h, en pausa.

**Qué haría falta.** Comprobarlo con `docs/operacion/incidentes.md`, "Comprobar la salida IMAP", al elegir el proveedor, y pedir que abran 993/TCP si hiciera falta.

Referencia: ADR-0045.

---

## 9. Correspondencia: un `Message-ID` repetido por un remitente mal configurado descarta el segundo correo

**Qué pasa.** Si un sistema remitente reutiliza el mismo `Message-ID` para correos distintos, SUNO toma el segundo como repetido y no lo guarda.

**Por qué se dejó así.** El `Message-ID` debe ser único (RFC 5322) y deduplicar por él es lo que hacen las ingestas maduras (⚑D5). Es raro.

**Cómo se nota.** Un correo visible en el webmail no aparece en SUNO; el recuento de la corrida lo cuenta como repetido.

**Qué haría falta.** Deduplicar por `Message-ID` **y** huella, o avisar cuando el mismo `Message-ID` trae otra huella.

Referencia: ADR-0045.

---

## 10. Correspondencia: un correo de más de 25 MB queda solo con cabeceras

**Qué pasa.** Un correo de más de 25 MB no se descarga: queda en "Por clasificar" como "demasiado grande", sin cuerpo ni anexos.

**Por qué se dejó así.** El límite es el del lector de `.eml` de C1 y protege la memoria del worker (⚑D8).

**Cómo se nota.** La fila de la bandeja no tiene "Radicar": solo se descarta o sirve para crear una regla.

**Qué haría falta.** Radicarlo a mano desde el webmail (descargando los anexos por separado), o una descarga por partes.

Referencia: ADR-0045.
