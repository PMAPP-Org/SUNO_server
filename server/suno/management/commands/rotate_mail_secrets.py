"""Vuelve a cifrar las contraseñas de las cuentas de correo, y los tokens de renovación de las de
Microsoft (C3), con la primera llave de `SUNO_MAIL_SECRET_KEYS` (correspondencia C2, spec 4.1,
⚑D11).

Procedimiento completo en `docs/operacion/incidentes.md`, "Rotar las llaves del correo":
poner la llave nueva **primera** (la vieja detrás), recrear `api` y `worker`, correr este
comando y, cuando diga que no queda ninguna con la llave vieja, quitarla. Idempotente. Una
contraseña que no se descifra con ninguna llave no se toca: se cuenta y la cuenta sigue con su
error hasta que el gestor escriba la contraseña de nuevo.
"""

from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import system_context
from suno.core.models import MailAccount
from suno.core.scoping import scoped_qs
from suno.correspondence.mail_secrets import MailSecretError, ingest_configured, rotate_secret
from suno.correspondence.mail_sync import ingest_context
from suno.jobs.queue import organization_ids


class Command(BaseCommand):
    help = (
        "Vuelve a cifrar las contraseñas de correo con la primera llave de SUNO_MAIL_SECRET_KEYS."
    )

    def handle(self, *args: Any, **options: Any) -> None:
        if not ingest_configured():
            raise CommandError("Falta SUNO_MAIL_SECRET_KEYS o una llave no es válida.")
        rotated = failed = 0
        for org_id in organization_ids():
            if not scoped_qs(system_context(org_id), MailAccount).exclude(secret=b"").exists():
                continue
            ctx = ingest_context(org_id)
            done = bad = 0
            with transaction.atomic():
                rows = scoped_qs(ctx, MailAccount).select_for_update().exclude(secret=b"")
                for account in rows:
                    try:
                        account.secret = rotate_secret(account.secret)
                    except MailSecretError:
                        bad += 1
                        continue
                    account.save(update_fields=["secret"])
                    done += 1
                if done or bad:
                    audit.record(
                        ctx,
                        action=AuditAction.MAIL_ACCOUNT_KEYS_ROTATED,
                        target=f"org:{org_id}",
                        metadata={"rotated": done, "undecryptable": bad},
                    )
            rotated += done
            failed += bad
        self.stdout.write(
            self.style.SUCCESS(
                f"Contraseñas cifradas de nuevo: {rotated}. Sin descifrar: {failed}."
            )
        )
