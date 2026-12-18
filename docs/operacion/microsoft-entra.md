# Microsoft 365 y Outlook: registrar la app y operarla

Para que SUNO lea correo de Microsoft hay que registrar **una vez** una aplicación en Microsoft Entra y poner dos datos en el servidor. La misma app sirve a todas las organizaciones de SUNO. No necesitas haberlo hecho antes; toma unos 20 minutos.

Los nombres de los menús son los de Microsoft en diciembre de 2026, en inglés. Si tu portal está en español, el orden es el mismo.

## Palabras que vas a ver

| Palabra | Qué es |
|---|---|
| **Microsoft Entra** | El servicio de Microsoft que administra cuentas y aplicaciones. Su página es <https://entra.microsoft.com>. |
| **Tenant** (directorio) | El espacio de una empresa en Microsoft. La app vive en uno: el tuyo. |
| **App registration** | La ficha de SUNO en Microsoft. |
| **Client ID** | El identificador público de esa ficha. No es secreto. |
| **Client secret** | La contraseña de la app. Solo la conocen Microsoft y el servidor de SUNO. |
| **Redirect URI** | La dirección a la que Microsoft devuelve a la persona. Tiene que coincidir letra por letra. |

## Antes de empezar

- **Una cuenta con un tenant.** Sirve la de administrador del Microsoft 365 de tu empresa. Si solo tienes una cuenta personal, crea primero una cuenta gratuita de Azure en <https://azure.microsoft.com/free>: al hacerlo, Microsoft te crea un tenant. Pide una tarjeta para comprobar quién eres.
- **El dominio público de SUNO,** por ejemplo `registros.tuempresa.com`. Es el `CADDY_DOMAIN` de `infra/.env`.
- **La llave del correo** (`SUNO_MAIL_SECRET_KEYS` o su archivo) ya configurada, como para C2.
- **Entrar al servidor** por SSH.

Elige bien el tenant: una app no se puede mover después a otro.

## 1. Registrar la app

1. Entra a <https://entra.microsoft.com>.
2. En el menú de la izquierda abre **Entra ID → App registrations** y pulsa **New registration**.
3. **Name:** `SUNO`. Es el nombre que verán las personas al conectar su correo.
4. **Supported account types:** elige **Any Entra ID Tenant + Personal Microsoft accounts**. Con otra opción, las cuentas de otras empresas o las de Outlook.com no podrán conectarse.
5. **Redirect URI:** en la lista elige **Web** y escribe, con tu dominio:

   ```text
   https://registros.tuempresa.com/plataforma/correspondencia/microsoft/retorno/
   ```

   La barra del final cuenta.
6. Pulsa **Register**.
7. En la página **Overview**, copia **Application (client) ID**. Tiene la forma de ocho, cuatro, cuatro, cuatro y doce caracteres separados por guiones.

## 2. Agregar la segunda dirección

1. En el menú de la app abre **Authentication**.
2. En la plataforma **Web**, agrega otra dirección:

   ```text
   https://registros.tuempresa.com/plataforma/correspondencia/microsoft/aprobacion/
   ```

   Ahí llega el administrador de una empresa después de aprobar SUNO.
3. Deja **sin marcar** las casillas de *Implicit grant and hybrid flows*.
4. Guarda.

## 3. Declarar los permisos

1. Abre **API permissions → Add a permission → Microsoft Graph → Delegated permissions**.
2. Marca `openid`, `profile`, `email`, `offline_access`, `User.Read`, `Mail.Read` y `Mail.Read.Shared`.
3. Pulsa **Add permissions**.

Elige siempre **Delegated**, nunca **Application**. SUNO no usa ningún permiso para escribir o enviar. `Mail.Read.Shared` solo se le pide a quien conecta un buzón compartido.

## 4. Crear el secreto

1. Abre **Certificates & secrets → Client secrets → New client secret**.
2. **Description:** `SUNO producción` y la fecha.
3. **Expires:** 365 días o menos. Microsoft no deja pasar de 24 meses y recomienda menos de 12.
4. Pulsa **Add**.
5. Copia ahora la columna **Value**. Microsoft **no la vuelve a mostrar**. No copies *Secret ID*: es otra cosa y no sirve.
6. Anota en tu calendario un aviso **30 días antes** del vencimiento.

No mandes el secreto por chat ni por correo. Guárdalo en el gestor de secretos.

## 5. Ponerlo en el servidor

En `infra/.env` del servidor, como en el resto de secretos (permisos 600):

```bash
SUNO_MS_CLIENT_ID=<Application (client) ID>
SUNO_MS_CLIENT_SECRET=<Value del secreto>
```

`SUNO_PUBLIC_ORIGIN` se deja vacía: SUNO usa `https://` y tu `CADDY_DOMAIN`. Escríbela solo si publicas SUNO con otro nombre.

Aplica el cambio y comprueba la salida hacia Microsoft desde los dos servicios (la API conecta la cuenta; el worker lee el correo):

```bash
cd /opt/suno/infra
docker compose up -d api worker
for s in api worker; do
  docker compose exec $s python -c "import socket; [socket.create_connection((h, 443), 10).close() for h in ('login.microsoftonline.com', 'graph.microsoft.com')]; print('443 ok')"
done
```

Debe decir `443 ok` dos veces. Después, en SUNO, **Correspondencia → Cuentas de correo → Vincular una cuenta** ya no muestra "(no configurado)" junto a Microsoft.

## 6. Probar

1. Vincula una cuenta con el proveedor **Microsoft 365 / Outlook** y guárdala.
2. Pulsa **Conectar con Microsoft**, inicia sesión con esa misma cuenta y acepta.
3. SUNO debe decir **Cuenta conectada**. Pulsa **Sincronizar ahora** y revisa que entren correos.
4. Si puedes, prueba también una cuenta personal y un buzón compartido.

## Lo que verán las empresas

- **"Need admin approval" / "Se necesita la aprobación del administrador".** Es normal. Microsoft no deja que un empleado apruebe por su cuenta la lectura de correo. SUNO muestra un enlace para el administrador de Microsoft 365: lo aprueba una vez y ya sirve para toda la empresa. Después, la persona conecta la cuenta otra vez.
- **"Unverified" / "Sin verificar".** También es normal. La verificación del editor exige una cuenta verificada del programa de socios de Microsoft. Sin ella la app funciona, pero el administrador ve el aviso.

## Buzones compartidos

- Los conecta una persona con **acceso completo** (*Full Access*) al buzón. El administrador lo da en el centro de administración de Exchange.
- Escribe la dirección principal del buzón. Si falla con el correo visible, prueba con su nombre de usuario en Microsoft 365, que a veces termina en `.onmicrosoft.com`.
- Lo que alguien envía "desde" el buzón compartido se guarda normalmente en los enviados **de esa persona**, no del buzón. Para que SUNO lo lea, el administrador activa la copia en el buzón compartido: `Set-Mailbox <buzón> -MessageCopyForSentAsEnabled $true -MessageCopyForSendOnBehalfEnabled $true`.
- Si la persona que lo conectó se va o pierde el acceso, la cuenta queda en pausa. Otra persona con acceso pulsa **Volver a conectar**. La lectura sigue donde iba.

## Renovar el secreto

Hazlo antes de que venza. Las cuentas no se tocan ni hay que volver a conectarlas.

1. Crea un secreto nuevo (paso 4). El anterior sigue sirviendo.
2. Cambia `SUNO_MS_CLIENT_SECRET` en `infra/.env` y ejecuta `docker compose up -d api worker`.
3. En SUNO, pulsa **Probar conexión** en una cuenta de Microsoft.
4. Borra el secreto viejo en Microsoft.

**Si ya venció,** la lista de cuentas dice "La conexión con Microsoft no está disponible" y el log del worker lleva `Microsoft rechazó la credencial de la app de SUNO`. Ninguna cuenta se pausa. Sigue los mismos pasos: en 15 minutos como mucho vuelven a leerse solas.

**Si el secreto se filtró,** bórralo en Microsoft **primero** y crea otro. Con el secreto solo no se puede leer correo: hacen falta también los tokens de las cuentas, que están cifrados con `SUNO_MAIL_SECRET_KEYS`.

## Qué hacer con cada estado

| Lo que se ve | Qué significa | Qué hacer |
|---|---|---|
| **Sin conectar** | Nadie ha autorizado la cuenta. | **Conectar con Microsoft**. |
| "Microsoft retiró el permiso" y en pausa, **sin** «Reanudar» | El token ya no sirve: alguien retiró el permiso, un administrador cerró las sesiones o restableció la contraseña, o pasaron 90 días sin leer la cuenta. SUNO borró el token. | **Volver a conectar**. No se pierde correo. |
| "Microsoft retiró el permiso" y en pausa, **con** «Reanudar» | Microsoft se negó (acceso denegado, inicio de sesión exigido o la app quitada de esa organización), pero no dijo que el token muriera. SUNO lo conservó. | Si se arregló en Microsoft, **Reanudar**; si no, **Volver a conectar**. |
| "Microsoft negó el acceso a este buzón" | Graph respondió 403 en el buzón propio: una política del buzón o del administrador. El token se conserva. | Revisar el permiso en Microsoft y **Reanudar**, o **Volver a conectar**. |
| "La persona que conectó la cuenta ya no tiene acceso a este buzón" | Le quitaron el acceso al buzón compartido. | Devolvérselo y **Reanudar**, o que otra persona lo conecte. |
| "Microsoft pidió esperar" | Se pasó el límite de peticiones. | Nada: SUNO espera lo que pidió Microsoft. |
| "La conexión con Microsoft no está disponible" | Es de la app de SUNO, no de la cuenta: venció o cambió el secreto, el id está mal, o la app se borró o se desactivó en Entra (`AADSTS700016`, `70001`, `7000112`). Ninguna cuenta se pausa ni pierde su token. | Renovar el secreto, o revisar `SUNO_MS_CLIENT_ID` y que la app siga activa en Entra. |
| "Iniciaste sesión con otra cuenta" | La cuenta de Microsoft no es la escrita. | Conectar con la correcta, o marcar "Es un buzón compartido". |
| "La conexión venció" | Pasaron 10 minutos o se abrió en otra sesión. | Empezar otra vez desde la lista. |
| Error de Microsoft `AADSTS50011` | La dirección de regreso no coincide con la registrada. | Revisar los pasos 1 y 2, letra por letra. |

## Retirar el permiso

Desactivar la cuenta en SUNO borra el token guardado. El permiso en Microsoft se retira aparte:

- **Cuenta de empresa:** <https://myapps.microsoft.com>, o el administrador en **Entra ID → Enterprise apps → SUNO**.
- **Cuenta personal:** <https://account.live.com/consent/Manage>.

## Fuentes

Documentación de Microsoft, consultada el 2026-12-15: [registrar una app](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app), [direcciones de regreso](https://learn.microsoft.com/en-us/entra/identity-platform/reply-url), [credenciales](https://learn.microsoft.com/en-us/entra/identity-platform/how-to-add-credentials), [políticas de consentimiento](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies), [verificación del editor](https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview) y [buzones compartidos en Graph](https://learn.microsoft.com/en-us/graph/outlook-share-messages-folders).
