"""Correspondencia, pieza C2 (spec 1): cuentas de correo, puntos de lectura por carpeta, correos
leídos por la ingesta y reglas de clasificación.

- La contraseña de una cuenta va cifrada en `MailAccount.secret` (`correspondence.mail_secrets`)
  y no sale nunca: ni en vistas, ni en el Admin, ni en la auditoría.
- Un `MailMessage` no se borra: el descarte guarda quién, cuándo y por qué.
- La unicidad de `MailMessage` por `(organización, Message-ID)` hace que la deduplicación sea
  segura con dos cuentas leyendo a la vez el mismo correo (⚑D5).
- `MailRule.priority` es única por organización y **diferida**: así se intercambian dos
  prioridades dentro de una transacción (⚑D19).

Pieza C3 (Microsoft 365 y Outlook): `provider = microsoft` usa OAuth en lugar de servidor, usuario
y contraseña. `MailAccount.secret` guarda entonces el token de renovación, cifrado igual. Los
`CHECK` exigen los datos de IMAP solo en IMAP, y una sola identidad por correo: UID o
`external_id`.
"""

from __future__ import annotations

import uuid

from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import MD5, Length, Lower
from django.db.models.lookups import GreaterThanOrEqual

from .base import OrgScopedModel


class MailProvider(models.TextChoices):
    HOSTINGER = "hostinger", "Hostinger"
    GMAIL = "gmail", "Gmail"
    WORKSPACE = "workspace", "Google Workspace"
    OTHER = "other", "Otro servidor IMAP"
    MICROSOFT = "microsoft", "Microsoft 365 / Outlook"


class MailSecurity(models.TextChoices):
    SSL = "ssl", "TLS (puerto 993)"
    STARTTLS = "starttls", "STARTTLS obligatorio (puerto 143)"


class MailMode(models.TextChoices):
    DEDICATED = "dedicated", "Dedicada: entra todo"
    PERSONAL = "personal", "Personal: solo lo del directorio, hilos y reglas"


class MailAccountStatus(models.TextChoices):
    #: Solo Microsoft: la cuenta existe y nadie la ha autorizado todavía.
    PENDING = "pending", "Sin conectar"
    ACTIVE = "active", "Activa"
    ERROR = "error", "Con error"
    PAUSED = "paused", "En pausa"
    DISABLED = "disabled", "Desactivada"


class MailOAuthResult(models.TextChoices):
    """En qué terminó una conexión con Microsoft (los textos están en `ms_views`)."""

    CONNECTED = "connected", "Conectada"
    WRONG_ACCOUNT = "wrong_account", "Otra cuenta"
    NO_MAILBOX = "no_mailbox", "Sin acceso al buzón"
    ADMIN = "admin", "Falta el administrador"
    CANCELLED = "cancelled", "Cancelada"
    CHANGED = "changed", "La cuenta cambió"
    FORBIDDEN = "forbidden", "Sin permiso en SUNO"
    UNAVAILABLE = "unavailable", "Microsoft no disponible"
    FAILED = "failed", "Falló"


class MailFolderRole(models.TextChoices):
    INBOX = "inbox", "Recibidos"
    SENT = "sent", "Enviados"


class MailOutcome(models.TextChoices):
    FILED = "filed", "Radicado"
    INBOX = "inbox", "Por clasificar"
    DISCARDED = "discarded", "Descartado"
    TOO_LARGE = "too_large", "Demasiado grande"


class MailReason(models.TextChoices):
    THREAD = "thread", "Hilo"
    RESERVED_NUMBER = "reserved_number", "Radicado reservado"
    RULE = "rule", "Regla"
    DEFAULT_PROJECT = "default_project", "Obra por defecto"
    NONE = "none", "Sin coincidencia"
    UNREADABLE = "unreadable", "No se pudo leer"


class RuleFolder(models.TextChoices):
    INBOX = "inbox", "Recibidos"
    SENT = "sent", "Enviados"
    ANY = "any", "Las dos"


class RuleAction(models.TextChoices):
    FILE = "file", "Radicar sola"
    INBOX = "inbox", "Mandar a «Por clasificar»"


def _author(verbose: str, *, null: bool = False) -> models.ForeignKey:
    return models.ForeignKey(
        "core.AppUser",
        null=null,
        blank=null,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name=verbose,
    )


class MailAccount(OrgScopedModel):
    """Una cuenta de correo de la organización (spec 1.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    address = models.EmailField(verbose_name="correo")
    provider = models.CharField(
        max_length=12, choices=MailProvider.choices, verbose_name="proveedor"
    )
    #: Servidor, puerto, seguridad y usuario: obligatorios en IMAP y vacíos en Microsoft.
    host = models.CharField(max_length=253, blank=True, verbose_name="servidor IMAP")
    port = models.PositiveSmallIntegerField(
        null=True, blank=True, default=993, verbose_name="puerto"
    )
    security = models.CharField(
        max_length=10, blank=True, choices=MailSecurity.choices, default=MailSecurity.SSL
    )
    username = models.CharField(max_length=254, blank=True, verbose_name="usuario")
    #: Contraseña (IMAP) o token de renovación (Microsoft), cifrado
    #: (`mail_secrets.encrypt_secret`). Vacío: no hay credencial guardada (por ejemplo, tras
    #: desactivar la cuenta, ⚑D12).
    secret = models.BinaryField(default=b"", editable=False)
    #: Microsoft: el buzón es compartido; lo lee la persona que conectó la cuenta.
    #: Con `db_default` (aquí y en las columnas nuevas de abajo): la versión anterior, que no las
    #: conoce, sigue pudiendo insertar filas durante el despliegue o tras un rollback (ADR-0025).
    is_shared = models.BooleanField(
        default=False, db_default=False, verbose_name="buzón compartido"
    )
    #: Identidad estable de quien autorizó (`tid` y `oid`) y su correo, solo para mostrarlo.
    ms_tenant_id = models.CharField(max_length=36, blank=True, editable=False, db_default="")
    ms_user_id = models.CharField(max_length=36, blank=True, editable=False, db_default="")
    ms_username = models.CharField(
        max_length=254, blank=True, db_default="", verbose_name="conectada por"
    )
    connected_at = models.DateTimeField(null=True, blank=True)
    connected_by = _author("conectó", null=True)
    mode = models.CharField(max_length=10, choices=MailMode.choices, verbose_name="modo")
    default_project = models.ForeignKey(
        "core.Project",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="obra por defecto",
    )
    since = models.DateField(verbose_name="leer desde")
    #: Nombre de la carpeta de enviados que elige el gestor si el servidor no marca `\Sent`.
    sent_folder = models.CharField(max_length=300, blank=True, verbose_name="carpeta de enviados")
    status = models.CharField(
        max_length=10, choices=MailAccountStatus.choices, default=MailAccountStatus.ACTIVE
    )
    last_error = models.CharField(max_length=300, blank=True)
    last_error_at = models.DateTimeField(null=True, blank=True)
    #: Inicio de la racha de fallos (spec 2): a las 24 h la cuenta pasa a pausa.
    error_since = models.DateTimeField(null=True, blank=True)
    #: Fallos seguidos (espera creciente) y, de ellos, de autenticación (⚑D10).
    failure_count = models.PositiveSmallIntegerField(default=0)
    auth_failure_count = models.PositiveSmallIntegerField(default=0)
    #: Antes de esta hora el periódico no la lee (espera tras un fallo).
    next_sync_at = models.DateTimeField(null=True, blank=True)
    last_sync_at = models.DateTimeField(null=True, blank=True)
    #: Arriendo de la lectura (⚑D4): una cuenta la lee un solo proceso a la vez.
    sync_lease_owner = models.CharField(max_length=64, blank=True)
    sync_lease_until = models.DateTimeField(null=True, blank=True)
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mail_account"
        ordering = ["address"]
        verbose_name = "cuenta de correo"
        verbose_name_plural = "cuentas de correo"
        constraints = [
            models.UniqueConstraint(fields=["org", "address"], name="mail_account_org_address_uq"),
            models.CheckConstraint(
                condition=Q(address=Lower("address")), name="mail_account_address_lower"
            ),
            # IMAP con todos sus datos; Microsoft sin ninguno.
            models.CheckConstraint(
                condition=Q(
                    ~Q(provider="microsoft"),
                    ~Q(host=""),
                    ~Q(username=""),
                    # Explícito: con el puerto nulo, la comparación de abajo da NULL y pasaría.
                    Q(port__isnull=False),
                    Q(security="ssl", port=993) | Q(security="starttls", port=143),
                )
                | Q(provider="microsoft", host="", port__isnull=True, security="", username=""),
                name="mail_account_server",
            ),
            models.CheckConstraint(
                condition=Q(provider__in=["hostinger", "gmail", "workspace", "other", "microsoft"]),
                name="mail_account_provider",
            ),
            # Lo propio de Microsoft queda vacío en las demás, y `pending` no guarda token.
            models.CheckConstraint(
                condition=Q(provider="microsoft")
                | Q(
                    is_shared=False,
                    ms_tenant_id="",
                    ms_user_id="",
                    ms_username="",
                    connected_at__isnull=True,
                    connected_by__isnull=True,
                ),
                name="mail_account_microsoft_only",
            ),
            models.CheckConstraint(
                condition=~Q(status="pending") | Q(provider="microsoft", secret=b""),
                name="mail_account_pending",
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["dedicated", "personal"]), name="mail_account_mode"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pending", "active", "error", "paused", "disabled"]),
                name="mail_account_status",
            ),
        ]

    def __str__(self) -> str:
        return self.address

    @property
    def is_microsoft(self) -> bool:
        return self.provider == MailProvider.MICROSOFT


class MailOAuthFlow(OrgScopedModel):
    """Una conexión con Microsoft en curso (C3, spec 1.4). Vence a los 10 minutos y sirve una
    sola vez. Del `state` y de la sesión solo se guarda la huella; el `code_verifier` va cifrado
    y se borra al usarlo. `security.purge_logs` borra las filas de más de un día."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="oauth_flows")
    user = models.ForeignKey("core.AppUser", on_delete=models.CASCADE, related_name="+")
    state_hash = models.CharField(max_length=64, unique=True)
    session_hash = models.CharField(max_length=64)
    code_verifier = models.BinaryField(default=b"", editable=False)
    nonce = models.CharField(max_length=64)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    #: Vacío hasta que Microsoft devuelve al usuario.
    result = models.CharField(max_length=16, blank=True, choices=MailOAuthResult.choices)

    class Meta:
        db_table = "mail_oauth_flow"
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    result__in=[
                        "",
                        "connected",
                        "wrong_account",
                        "no_mailbox",
                        "admin",
                        "cancelled",
                        "changed",
                        "forbidden",
                        "unavailable",
                        "failed",
                    ]
                ),
                name="mail_oauth_flow_result",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__gt=F("created_at")), name="mail_oauth_flow_expires"
            ),
            models.CheckConstraint(
                condition=Q(used_at__isnull=True) | Q(code_verifier=b""),
                name="mail_oauth_flow_used_clean",
            ),
        ]
        indexes = [models.Index(fields=["org", "created_at"], name="mail_oauth_flow_created_idx")]


class MailFolderCursor(OrgScopedModel):
    """Hasta dónde se leyó una carpeta (spec 1.2).

    IMAP usa `uidvalidity` y `last_uid`. Microsoft usa `read_from` (lo recibido antes de esa hora
    ya se leyó) y `delta_link` (la dirección con la que sigue `messages/delta`; vacía mientras se
    lee lo anterior)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(MailAccount, on_delete=models.CASCADE, related_name="cursors")
    role = models.CharField(max_length=5, choices=MailFolderRole.choices)
    #: Nombre real en el servidor (UTF-7 modificado, tal como lo da `LIST`).
    name = models.CharField(max_length=300)
    uidvalidity = models.BigIntegerField(null=True, blank=True)
    last_uid = models.BigIntegerField(default=0)
    delta_link = models.TextField(blank=True, default="", db_default="")
    read_from = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mail_folder_cursor"
        constraints = [
            models.UniqueConstraint(fields=["account", "role"], name="mail_cursor_account_role_uq"),
            models.CheckConstraint(condition=Q(last_uid__gte=0), name="mail_cursor_last_uid"),
            models.CheckConstraint(
                condition=Q(role__in=["inbox", "sent"]), name="mail_cursor_role"
            ),
        ]


class MailRule(OrgScopedModel):
    """Regla de clasificación (spec 1.4). Las condiciones llenas se combinan con Y."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120, verbose_name="nombre")
    priority = models.PositiveSmallIntegerField(verbose_name="prioridad")
    is_active = models.BooleanField(default=True, verbose_name="activa")
    account = models.ForeignKey(
        MailAccount,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="rules",
        verbose_name="cuenta",
    )
    folder = models.CharField(max_length=5, choices=RuleFolder.choices, default=RuleFolder.ANY)
    party_email = models.EmailField(blank=True, verbose_name="correo de la parte")
    party_domain = models.CharField(max_length=253, blank=True, verbose_name="dominio")
    party_entity = models.ForeignKey(
        "core.CorrespondenceEntity",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="entidad",
    )
    subject_terms = ArrayField(
        models.CharField(max_length=120), default=list, blank=True, verbose_name="asunto"
    )
    project = models.ForeignKey(
        "core.Project", on_delete=models.PROTECT, related_name="+", verbose_name="obra"
    )
    type = models.ForeignKey(
        "core.CommunicationType", on_delete=models.PROTECT, related_name="+", verbose_name="tipo"
    )
    requires_response = models.BooleanField(
        null=True, blank=True, verbose_name="requiere respuesta"
    )
    action = models.CharField(max_length=5, choices=RuleAction.choices, verbose_name="acción")
    created_by = _author("creó")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_by = _author("editó", null=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "mail_rule"
        ordering = ["priority"]
        verbose_name = "regla de clasificación"
        verbose_name_plural = "reglas de clasificación"
        constraints = [
            models.UniqueConstraint(
                fields=["org", "priority"],
                name="mail_rule_org_priority_uq",
                deferrable=models.Deferrable.DEFERRED,
            ),
            models.CheckConstraint(condition=Q(priority__gte=1), name="mail_rule_priority"),
            models.CheckConstraint(
                condition=~Q(party_email="")
                | ~Q(party_domain="")
                | Q(party_entity__isnull=False)
                | ~Q(subject_terms=[]),
                name="mail_rule_has_condition",
            ),
            models.CheckConstraint(
                condition=Q(party_email=Lower("party_email"))
                & Q(party_domain=Lower("party_domain")),
                name="mail_rule_party_lower",
            ),
            models.CheckConstraint(
                condition=Q(folder__in=["inbox", "sent", "any"]), name="mail_rule_folder"
            ),
            models.CheckConstraint(
                condition=Q(action__in=["file", "inbox"]), name="mail_rule_action"
            ),
        ]

    def __str__(self) -> str:
        return self.name


#: La restricción que cierra la carrera entre dos cuentas (⚑D5, #182); la ingesta la reconoce por
#: este nombre.
MESSAGE_ID_UNIQUE = "mail_message_id_repeat_uq"


class MailMessage(OrgScopedModel):
    """Un correo que leyó la ingesta (spec 1.3). Lo ignorado en modo personal no crea fila."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey(MailAccount, on_delete=models.PROTECT, related_name="messages")
    folder_role = models.CharField(max_length=5, choices=MailFolderRole.choices)
    #: Nombre real de la carpeta al leerlo: con el UIDVALIDITY y el UID identifica el correo en
    #: el servidor (dos carpetas de enviados pueden compartir UIDVALIDITY; revisión de C2).
    folder_name = models.CharField(max_length=300, default="")
    uid = models.BigIntegerField(null=True, blank=True)
    uidvalidity = models.BigIntegerField(null=True, blank=True)
    #: Id inmutable de Microsoft Graph; vacío en IMAP. Distingue mayúsculas.
    external_id = models.CharField(max_length=1024, blank=True, default="", db_default="")
    #: Conversación de Outlook: reconoce un hilo cuando faltan las cabeceras (C3, spec 3.3).
    conversation_id = models.CharField(max_length=512, blank=True, default="", db_default="")
    message_id = models.CharField(max_length=998, blank=True)
    #: 0, o el orden de este correo entre los que traen el mismo `Message-ID` sin ser el mismo
    #: correo (#182). Con `db_default`: la versión anterior, que no la conoce, sigue insertando
    #: el 0 (ADR-0025).
    repeat_number = models.PositiveIntegerField(default=0, db_default=0, editable=False)
    #: Huella del `.eml`; vacía si no se descargó (demasiado grande).
    sha256 = models.CharField(max_length=64, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    blob = models.ForeignKey(
        "core.Blob", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    #: Original y anexos ya registrados como `Blob` (`StagedFile.as_list()`), para radicar desde
    #: la bandeja sin volver a leer el almacén (⚑D16).
    files = models.JSONField(default=list, blank=True)
    from_address = models.CharField(max_length=254, blank=True)
    from_name = models.CharField(max_length=200, blank=True)
    to_addresses = ArrayField(models.CharField(max_length=254), default=list, blank=True)
    cc_addresses = ArrayField(models.CharField(max_length=254), default=list, blank=True)
    subject = models.CharField(max_length=300, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    #: Resumen en texto plano (el lector de C1, máx. 5000); nunca HTML.
    body = models.TextField(blank=True)
    outcome = models.CharField(max_length=10, choices=MailOutcome.choices)
    reason = models.CharField(max_length=16, choices=MailReason.choices)
    #: Por qué no se radicó solo (falla de validación, hilo ambiguo…), para la bandeja.
    note = models.CharField(max_length=300, blank=True)
    rule = models.ForeignKey(
        MailRule, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proposed_project = models.ForeignKey(
        "core.Project", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proposed_type = models.ForeignKey(
        "core.CommunicationType", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    proposed_entity = models.ForeignKey(
        "core.CorrespondenceEntity",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    #: La comunicación del hilo a la que el correo responde, cuando no se radicó solo (remitente
    #: sin verificar; revisión de C2): al radicarlo desde la bandeja queda ligado.
    proposed_response_to = models.ForeignKey(
        "core.Communication",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
    )
    communication = models.ForeignKey(
        "core.Communication",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="mail_messages",
    )
    filed_by = _author("radicó desde la bandeja", null=True)
    filed_at = models.DateTimeField(null=True, blank=True)
    discarded_by = _author("descartó", null=True)
    discarded_at = models.DateTimeField(null=True, blank=True)
    discard_reason = models.CharField(max_length=500, blank=True)
    received_at = models.DateTimeField(verbose_name="leído por SUNO")

    class Meta:
        db_table = "mail_message"
        ordering = ["-received_at"]
        verbose_name = "correo recibido"
        verbose_name_plural = "correos recibidos"
        constraints = [
            models.UniqueConstraint(
                fields=["account", "folder_role", "folder_name", "uidvalidity", "uid"],
                name="mail_message_uid_uq",
            ),
            models.UniqueConstraint(
                fields=["account", "sha256"],
                condition=~Q(sha256=""),
                name="mail_message_sha256_uq",
            ),
            # Sobre el MD5 (revisión de C2): un `Message-ID` de hasta 998 caracteres no ASCII
            # pasa el límite de una fila de índice btree (2704 bytes). Con el número (#182): dos
            # cuentas que leen a la vez chocan aquí, y la que pierde vuelve a comparar
            # (`mail_ingest._store_once`).
            models.UniqueConstraint(
                F("org"),
                MD5("message_id"),
                F("repeat_number"),
                condition=~Q(message_id=""),
                name=MESSAGE_ID_UNIQUE,
            ),
            models.CheckConstraint(
                condition=Q(outcome__in=["filed", "inbox", "discarded", "too_large"]),
                name="mail_message_outcome",
            ),
            models.CheckConstraint(
                condition=Q(folder_role__in=["inbox", "sent"]), name="mail_message_folder_role"
            ),
            models.CheckConstraint(condition=Q(uid__gt=0), name="mail_message_uid_positive"),
            # Exactamente una identidad: el UID de IMAP o el id de Microsoft.
            models.CheckConstraint(
                condition=Q(uid__isnull=False, uidvalidity__isnull=False, external_id="")
                | Q(~Q(external_id=""), uid__isnull=True, uidvalidity__isnull=True),
                name="mail_message_one_identity",
            ),
            models.UniqueConstraint(
                fields=["account", "external_id"],
                condition=~Q(external_id=""),
                name="mail_message_external_id_uq",
            ),
            models.CheckConstraint(
                condition=Q(
                    reason__in=[
                        "thread",
                        "reserved_number",
                        "rule",
                        "default_project",
                        "none",
                        "unreadable",
                    ]
                ),
                name="mail_message_reason",
            ),
            models.CheckConstraint(
                condition=Q(outcome="filed", communication__isnull=False)
                | (~Q(outcome="filed") & Q(communication__isnull=True)),
                name="mail_message_filed_has_communication",
            ),
            models.CheckConstraint(
                condition=Q(
                    ~Q(outcome="discarded"),
                    discarded_at__isnull=True,
                    discarded_by__isnull=True,
                    discard_reason="",
                )
                | Q(
                    GreaterThanOrEqual(Length("discard_reason"), 5),
                    outcome="discarded",
                    discarded_at__isnull=False,
                    discarded_by__isnull=False,
                ),
                name="mail_message_discard_ok",
            ),
            models.CheckConstraint(
                condition=~Q(outcome="too_large") | Q(blob__isnull=True, sha256=""),
                name="mail_message_too_large_no_blob",
            ),
            models.CheckConstraint(
                condition=Q(sha256="") | Q(sha256__regex=r"^[0-9a-f]{64}$"),
                name="mail_message_sha256_hex",
            ),
        ]
        indexes = [
            models.Index(fields=["org", "outcome", "received_at"], name="mail_message_outcome_idx"),
            models.Index(
                fields=["org", "proposed_project"],
                condition=Q(outcome__in=["inbox", "too_large"]),
                name="mail_message_inbox_project_idx",
            ),
            models.Index(fields=["communication"], name="mail_message_communication_idx"),
            models.Index(
                fields=["account", "conversation_id"],
                condition=Q(communication__isnull=False) & ~Q(conversation_id=""),
                name="mail_message_conversation_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.subject or self.message_id or str(self.pk)
