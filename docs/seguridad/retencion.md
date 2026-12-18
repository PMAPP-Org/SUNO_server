# Retención y eliminación de datos

Plazos de conservación de los datos que SUNO guarda por razones de seguridad u operación, y el mecanismo **automático** que los aplica. Sirve de evidencia para ISO/IEC 27001:2022 A.8.10 (eliminación de información) y A.8.15 (registro), y para el principio de temporalidad de la Ley 1581 de 2012: no conservar datos personales más tiempo del necesario para su finalidad.

Los plazos se configuran con variables de entorno, con valor por defecto en `server/config/settings/base.py`. Cambiar un plazo es una decisión del responsable del tratamiento y se registra en un PR que actualiza este documento.

| Dato | Contiene datos personales | Plazo por defecto | Variable | Mecanismo |
|---|---|---|---|---|
| `AuditEvent` (traza de auditoría) | Usuario actor; IP solo como HMAC | 365 días | `AUDIT_EVENT_RETENTION_DAYS` | Periódico `security.purge_logs`, diario, por organización |
| `AccessFailureLog` / `AccessLog` de django-axes | Usuario e IP **en claro** | 90 días | `AXES_LOG_RETENTION_DAYS` | Periódico `security.purge_logs` (API de axes) |
| Tombstones de sync (filas borradas lógicamente) | Según el registro | Ventana de sync (`sync/retention.py`) | — | Periódico `sync.purge_tombstones` |
| Adjuntos subidos y nunca confirmados | Fotos | 24 h | `ATTACHMENT_UNCONFIRMED_MAX_AGE_HOURS` (setting) | Periódico `attachments.gc_unconfirmed_uploads` |
| `nonce` gastados de los formularios de correspondencia (`communication_form_token`) | Usuario que radicó | 1 día (el token firmado vence a la hora) | — | Periódico `security.purge_logs`, por organización |
| Copias de seguridad de la BD | Todo el contenido | Ver `infra/backup/README.md` | `BACKUP_RETENTION_DAYS` | Rotación en el job de backup |
| Tareo aprobado o anulado (`timesheet`, `timesheet_line`) y sus costos | Trabajador: documento, días y costo | Mientras exista la organización: es soporte contable y laboral (la ley laboral exige conservar los registros de la relación laboral; el plazo exacto lo define el cliente) | — | Sin purga automática; no se borra desde la aplicación |
| Trabajador sin tareo (`worker`, `worker_wage`, `project_worker`) | Documento, nombre, cargo, jornal | Mientras el cliente lo mantenga | — | Se borra desde su ficha solo si no tiene tareo y no aparece en ninguna nómina importada; si no, se retira |
| Nómina importada (`payroll_import`, `payroll_import_line`) | Documento y total pagado | Mientras el cliente la mantenga | — | **Sin borrado en la aplicación** (ver issue `known-issue`); el archivo original no se guarda |
| Correos leídos por la ingesta (`mail_message`: cabeceras, texto plano, motivo de descarte) y sus `.eml` y anexos (blobs) | Remitentes, destinatarios, contenido de los correos | Mientras exista la organización: son el respaldo de lo radicado y de lo descartado | — | **Sin purga automática** (ver issue `known-issue` de C2); el modo personal no descarga lo que no es de la obra |
| Contraseña de una cuenta de correo (`mail_account.secret`, cifrada) | Credencial de un tercero | Mientras la cuenta esté vinculada | — | Se borra al **desactivar** la cuenta |
| Token de renovación de Microsoft (`mail_account.secret`, cifrado) y quién conectó la cuenta (`ms_username`, `tid`, `oid`) | Credencial e identidad de la persona que autorizó | Mientras la cuenta esté conectada. Microsoft lo vence a los 90 días sin uso | — | El token se borra al **desactivar** la cuenta, al cambiar de buzón y cuando Microsoft retira el permiso. El de acceso no se guarda |
| Conexiones con Microsoft en curso (`mail_oauth_flow`) | Usuario que la inició y huella de su sesión | 1 día (sirven 10 minutos) | — | Periódico `security.purge_logs`, por organización |

**Por qué estos plazos**

- **Traza de auditoría, 1 año**: cubre la investigación de un incidente descubierto tarde y la revisión anual del SGSI. No guarda la IP en claro.
- **Registros de axes, 90 días**: son útiles para detectar fuerza bruta y relleno de credenciales recientes, y guardan IP y nombre de usuario en claro, también de intentos con usuarios que no existen. Pasado ese plazo su valor de seguridad es bajo y su coste en privacidad no.
- **Correos de la ingesta, sin purga**: un correo radicado es el soporte de la comunicación (no se borra en C1) y uno descartado guarda por qué no se radicó. La cuenta en modo **personal** reduce lo que se guarda a hilos, directorio y reglas (minimización). El plazo de los descartados lo debe fijar el responsable del tratamiento; mientras tanto queda como limitación conocida.

**Cómo se verifica**

- `server/suno/jobs/tests/test_retention.py` comprueba que la purga borra lo vencido, conserva lo vigente y nunca toca la traza de otra organización.
- El periódico se ejecuta en el servicio `worker` (`infra/docker-compose.yml`). El DAST de CI comprueba que el worker procesa la cola contra el stack de producción. El worker vuelve a programar los periódicos cada `JOB_BOOTSTRAP_INTERVAL_SECONDS` (300 s), así que una organización nueva queda cubierta sin reiniciar nada.
- El resultado de cada pasada (cuántas filas se borraron) queda en `job.output`, visible para ADMIN.

**Lo que este documento no cubre (pendiente)**: el plazo de conservación de los datos de negocio (registros, fotos, respuestas de formulario). Depende del contrato con cada organización cliente y de su finalidad, y debe definirlo el responsable del tratamiento antes de producción.
