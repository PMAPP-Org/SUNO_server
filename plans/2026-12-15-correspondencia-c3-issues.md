# Correspondencia C3: borradores de issues de limitaciones conocidas

Para crear a mano en GitHub con la etiqueta `known-issue`. Cada uno enlaza a [ADR-0046](../docs/adr/0046-conector-microsoft-graph.md). Spec: `plans/2026-12-15-correspondencia-c3-microsoft-design.md`; plan: `plans/2026-12-15-correspondencia-c3-microsoft-plan.md`.

---

## 1. Correspondencia: la app de Microsoft usa un secreto y no un certificado

**Qué pasa.** SUNO se identifica ante Microsoft con un secreto de cliente (`SUNO_MS_CLIENT_SECRET`), que vence y hay que renovar a mano.

**Por qué se dejó así.** Microsoft recomienda un certificado en producción. Hoy la llave del certificado viviría en el mismo servidor que el secreto y también vencería, así que cambia poco y complica el primer registro.

**Cómo se nota.** Si nadie lo renueva, ninguna cuenta de Microsoft se lee y la página dice que la conexión no está disponible.

**Qué haría falta.** Firmar un `client_assertion` (PyJWT, PS256) con una llave montada como secreto, y documentar su renovación.

---

## 2. Correspondencia: nadie avisa antes de que venza el secreto de Microsoft

**Qué pasa.** El vencimiento se descubre cuando las cuentas dejan de leerse.

**Por qué se dejó así.** Microsoft no informa la fecha al usar el secreto; habría que escribirla a mano.

**Cómo se nota.** Aviso en la página de cuentas y un error en el log del worker.

**Qué haría falta.** Una variable con la fecha de vencimiento y una alerta de Prometheus 30 días antes, como la del certificado TLS.

---

## 3. Correspondencia: Microsoft muestra SUNO como app sin verificar

**Qué pasa.** Al aprobar el acceso, Microsoft avisa de que el editor no está verificado.

**Por qué se dejó así.** La verificación exige una cuenta verificada del programa de socios de Microsoft y un dominio comprobado. Es un trámite, no código.

**Cómo se nota.** Algún administrador puede desconfiar o tener prohibidas las apps sin verificar.

**Qué haría falta.** Completar la verificación del editor en Partner Center.

---

## 4. Correspondencia: lo enviado "desde" un buzón compartido puede no entrar

**Qué pasa.** Microsoft guarda esos correos en los enviados de la persona, no en los del buzón compartido.

**Por qué se dejó así.** Es la configuración por defecto de Exchange. SUNO solo lee el buzón vinculado.

**Cómo se nota.** Entran las respuestas que llegan, pero no las que salen.

**Qué haría falta.** Que el administrador active `MessageCopyForSentAsEnabled` y `MessageCopyForSendOnBehalfEnabled` en el buzón (está en la guía).

---

## 5. Correspondencia: un correo viejo que se mueve a Recibidos después de conectar no entra

**Qué pasa.** Si alguien rescata del correo no deseado un mensaje recibido antes de conectar la cuenta, SUNO no lo ve.

**Por qué se dejó así.** El seguimiento de Microsoft se pide desde un día antes de terminar la primera lectura. Pedirlo sobre toda la carpeta obligaría a recorrer buzones enteros.

**Cómo se nota.** El correo está en Recibidos y no en SUNO. Lo recibido después de conectar sí entra aunque se mueva más tarde.

**Qué haría falta.** Un `delta` sin filtro, con el costo de la primera carga, o cargar ese `.eml` a mano.

---

## 6. Correspondencia: en modo personal, un enviado sin cabeceras de hilo puede ignorarse

**Qué pasa.** En una cuenta personal, un enviado a alguien que no está en el directorio se ignora si Microsoft no entrega `In-Reply-To` y su conversación no tiene nada radicado.

**Por qué se dejó así.** El modo personal decide antes de descargar, y en los enviados Microsoft no siempre da esas cabeceras.

**Cómo se nota.** Falta una respuesta enviada a un correo nuevo de una entidad conocida.

**Qué haría falta.** Pedir `In-Reply-To` como propiedad extendida (`String 0x1042`), después de probarlo con cuentas reales.

---

## 7. Correspondencia: el correo de Microsoft tarda hasta 5 minutos en entrar

**Qué pasa.** SUNO pregunta cada 5 minutos; Microsoft no le avisa.

**Por qué se dejó así.** Los avisos de Microsoft no funcionan con permisos delegados en buzones compartidos, piden un punto público y hay que renovarlos cada pocos días.

**Cómo se nota.** Igual que en IMAP. "Sincronizar ahora" lo adelanta.

**Qué haría falta.** Suscripciones de Graph para las cuentas propias, además del sondeo.

---

## 8. Correspondencia: los alias de una cuenta personal de Outlook no se reconocen

**Qué pasa.** Si se escribe un alias, la conexión dice que se inició sesión con otra cuenta.

**Por qué se dejó así.** Microsoft no entrega los alias de las cuentas personales.

**Cómo se nota.** Mensaje "Iniciaste sesión con otra cuenta". Con la dirección principal funciona.

**Qué haría falta.** Que Microsoft los publique, o dejar que el gestor confirme la diferencia.

---

## 9. Correspondencia: conectar y probar una cuenta de Microsoft no tienen límite de frecuencia

**Qué pasa.** Un Gestor puede repetirlos sin límite, como "Probar conexión" de IMAP.

**Por qué se dejó así.** Solo pueden hacerlo los Gestores de toda la organización y el destino siempre es Microsoft, que pone sus propios límites.

**Cómo se nota.** No se nota en el uso normal.

**Qué haría falta.** El limitador de `core/ratelimit.py` para las dos acciones, junto con la de IMAP.

---

## 10. Correspondencia: el log de errores de Caddy puede llevar el código de Microsoft

**Qué pasa.** El log de accesos quita el código y el `state`. Si la API no responde justo en ese momento, Caddy escribe además una línea de error con la dirección completa.

**Por qué se dejó así.** El código dura cerca de un minuto, sirve una vez y no vale sin el `code_verifier` ni el secreto de la app.

**Cómo se nota.** Solo en el log del servidor, con un 502 durante una conexión.

**Qué haría falta.** Aplicar el mismo filtro al registrador por defecto de Caddy.
