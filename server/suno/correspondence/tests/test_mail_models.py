"""Correspondencia C2, spec 1: las restricciones de la BD (CHECK y UNIQUE) y el usuario de
servicio."""

from __future__ import annotations

import unittest
from typing import Any

from django.contrib.auth.backends import ModelBackend
from django.db import IntegrityError, connection, transaction
from django.test import TestCase

from suno.core.models import AppUser, MailFolderCursor, MailMessage, MailRule, Membership
from suno.core.scoping import MAIL_INGEST_NAME, mail_ingest_user
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .mail_factories import inbox_message, mail_world, make_account, with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class MailConstraintTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()

    def rejects(self, function: Any) -> None:
        with self.assertRaises(IntegrityError), transaction.atomic():
            function()

    def test_account(self) -> None:
        corr = self.w.corr
        self.rejects(lambda: make_account(corr))  # misma dirección en la organización
        self.rejects(lambda: make_account(corr, address="Mayus@Constructora.com"))
        self.rejects(lambda: make_account(corr, address="b@c.co", port=143))  # ssl con 143
        self.rejects(lambda: make_account(corr, address="c@c.co", security="none"))
        self.rejects(lambda: make_account(corr, address="d@c.co", status="otro"))
        make_account(corr, address="e@c.co", security="starttls", port=143)

    def test_cursor_is_one_per_folder(self) -> None:
        values = {
            "org": self.w.corr.org,
            "account": self.w.account,
            "role": "inbox",
            "name": "INBOX",
        }
        MailFolderCursor.objects.create(**values)
        self.rejects(lambda: MailFolderCursor.objects.create(**values))
        # Regresión (revisión de C2): la carpeta solo es inbox o sent.
        self.rejects(lambda: MailFolderCursor.objects.create(**{**values, "role": "spam"}))

    def test_rule_needs_a_condition_and_a_unique_priority(self) -> None:
        corr = self.w.corr
        base: dict[str, Any] = {
            "org": corr.org, "name": "R", "project": corr.project, "type": corr.oficio,
            "action": "file", "created_by": corr.admin,
        }  # fmt: skip
        self.rejects(lambda: MailRule.objects.create(priority=1, **base))
        MailRule.objects.create(priority=1, subject_terms=["acta"], **base)
        MailRule.objects.create(priority=2, party_domain="x.co", **base)
        self.rejects(lambda: MailRule.objects.create(priority=3, party_email="Ana@X.co", **base))
        # La prioridad única es diferida: se comprueba al confirmar.
        with self.assertRaises(IntegrityError), transaction.atomic():
            MailRule.objects.create(priority=1, party_domain="y.co", **base)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_message(self) -> None:
        corr, account = self.w.corr, self.w.account
        first = inbox_message(corr, account, message_id="<a@x>", sha256="a" * 64)
        self.rejects(lambda: inbox_message(corr, account, uid=first.uid))  # mismo UID
        self.rejects(lambda: inbox_message(corr, account, message_id="<a@x>"))
        self.rejects(lambda: inbox_message(corr, account, sha256="a" * 64))
        self.rejects(lambda: inbox_message(corr, account, sha256="no-hex"))
        self.rejects(lambda: inbox_message(corr, account, outcome="filed"))  # sin comunicación
        self.rejects(lambda: inbox_message(corr, account, outcome="discarded"))  # sin motivo
        self.rejects(
            lambda: inbox_message(
                corr, account, outcome="discarded", discarded_by=corr.admin,
                discarded_at=first.received_at, discard_reason="no",
            )
        )  # fmt: skip
        self.rejects(lambda: inbox_message(corr, account, reason="otra"))
        # Regresión (revisión de C2): carpeta conocida y UID positivo.
        self.rejects(lambda: inbox_message(corr, account, folder_role="spam"))
        self.rejects(lambda: inbox_message(corr, account, uid=0))
        inbox_message(
            corr, account, outcome="discarded", discarded_by=corr.admin,
            discarded_at=first.received_at, discard_reason="Publicidad",
        )  # fmt: skip
        inbox_message(corr, account, outcome="too_large")
        self.assertEqual(MailMessage.objects.count(), 3)


@skip_without_db
class IngestUserTests(TestCase):
    def test_one_per_organization_without_login_or_membership(self) -> None:
        with_mail_settings(self)
        world = mail_world()
        user = mail_ingest_user(world.corr.org.pk)
        self.assertEqual(mail_ingest_user(world.corr.org.pk), user)
        self.assertEqual(str(user), MAIL_INGEST_NAME)
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertFalse(Membership.objects.filter(user=user).exists())
        self.assertFalse(ModelBackend().user_can_authenticate(user))
        other = mail_world("Otra").corr.org
        self.assertNotEqual(mail_ingest_user(other.pk), user)
        self.assertEqual(AppUser.objects.filter(display_name=MAIL_INGEST_NAME).count(), 2)

    def test_never_the_user_of_another_organization(self) -> None:
        """Regresión (revisión de C2): la búsqueda era solo por nombre de usuario."""
        with_mail_settings(self)
        mine = mail_world().corr.org
        other = mail_world("Otra").corr.org
        AppUser.objects.create(
            username=f"suno-ingesta-correo-{mine.pk.hex}", org=other, is_active=False
        )
        with self.assertRaises(AppUser.DoesNotExist):
            mail_ingest_user(mine.pk)
