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

---

## 11. Correspondencia: si una organización quita la app de SUNO, sus cuentas no se pausan

**Qué pasa.** Desde la revisión de código de C3, `unauthorized_client` con AADSTS 70001, 700016 o 7000112 se trata como falla de la app de SUNO: ninguna cuenta se pausa ni pierde su token, y la lista muestra «La conexión con Microsoft no está disponible». Microsoft da el mismo 700016 cuando el administrador de **una** organización quita la app de su Entra. Entonces las cuentas de esa organización reintentan cada 15 minutos con un aviso que manda a hablar con quien opera SUNO, cuando lo que hace falta es que su administrador vuelva a aprobar la app.

**Por qué se dejó así.** Lo más común es un error de configuración de SUNO (id equivocado, app borrada o desactivada) y pausar todas las cuentas por eso es peor. Por la respuesta del servidor de tokens no se distinguen los dos casos.

**Cómo se nota.** Todas las cuentas de una sola organización con «no está disponible» mientras las de las demás leen bien.

**Qué haría falta.** Si la falla se repite solo en las cuentas de un `ms_tenant_id`, mostrar en ellas el enlace de aprobación del administrador. Otra opción es pausarlas al cabo de un día.

---

## 12. Correspondencia: la lista de números AADSTS de «app no encontrada» es fija

**Qué pasa.** `ms_identity._APP_GONE` reconoce 70001, 700016 y 7000112. Si Microsoft usa otro número para el mismo caso, la falla cae en «pausa sin borrar el token»: no se pierde nada, pero las cuentas se pausan aunque la causa sea la app.

**Por qué se dejó así.** Microsoft pide decidir por el campo `error`, y los números solo se usan para no pausar cuentas por un error de SUNO.

**Cómo se nota.** Todas las cuentas de Microsoft en pausa a la vez, con «Reanudar» disponible.

**Qué haría falta.** Revisar la lista con la tabla de códigos de Microsoft cuando cambie, o avisar cuando muchas cuentas se pausen a la vez.

---

## 13. Correspondencia: un enlace de Graph hacia `/users/<id>` en una cuenta propia detiene la lectura

**Qué pasa.** Desde la revisión de código de C3, `@odata.nextLink` y `@odata.deltaLink` solo se siguen si son del mismo buzón: `me` en una cuenta propia, y `users/<correo>` en un buzón compartido. Si Microsoft devolviera para una cuenta propia un enlace con `users/<id>` (el GUID del usuario), la corrida terminaría con error en vez de seguirlo.

**Por qué se dejó así.** Es la opción segura: el token de acceso sirve para todos los buzones que esa persona puede abrir. La documentación y las pruebas de Microsoft muestran enlaces con el mismo prefijo que la petición, pero no se ha probado con una cuenta real.

**Cómo se nota.** Una cuenta de Microsoft en error con «Microsoft respondió algo que SUNO no esperaba» desde la segunda página o desde la marca guardada.

**Qué haría falta.** Probarlo con cuentas reales (Task 14, paso 3) y, si ocurre, aceptar también `users/<ms_user_id>`.

---

## 14. Correspondencia: en modo personal se descargan los enviados que llegan sin cabeceras de hilo

**Qué pasa.** Si Microsoft no entrega `internetMessageHeaders` en un enviado de una cuenta en modo personal, SUNO lo descarga para decidir con las cabeceras del `.eml`, aunque al final lo ignore. El modo personal promete no descargar lo que no entra.

**Por qué se dejó así.** Sin esas cabeceras no se sabe si el correo responde a un hilo ya radicado. Se descarta en memoria y no se guarda. La otra opción, buscar la conversación de Outlook en las demás cuentas de la organización, no se hizo: no está garantizado que `conversationId` coincida entre buzones y podría ligar un correo a la obra de otro buzón.

**Cómo se nota.** Más tráfico hacia Graph en cuentas personales con muchos enviados.

**Qué haría falta.** Medirlo con cuentas reales. Si pesa, pedir solo `internetMessageHeaders` de ese correo antes de descargarlo entero.

---

## 15. Correspondencia: volver a una versión anterior a la 0037 exige un paso a mano

**Qué pasa.** El rollback automático de `deploy.sh` levanta la imagen anterior sobre el esquema nuevo. El C2 de antes ve las cuentas de Microsoft como IMAP sin servidor y las marca con error, y a las 24 h las pausa. No se conecta a ninguna parte.

**Por qué se dejó así.** Revertir la migración borra los tokens y pasa las cuentas a IMAP desactivadas, así que no conviene hacerlo de forma automática.

**Cómo se nota.** Tras un rollback, las cuentas de Microsoft con un error de servidor IMAP.

**Qué haría falta.** Seguir el runbook (`docs/operacion/despliegue.md`, «Release de Microsoft 365 y Outlook»): revertir la `0037` o pausar antes las cuentas de Microsoft.
