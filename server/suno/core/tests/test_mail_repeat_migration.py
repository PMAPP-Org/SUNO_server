"""La migración de #182 (`mail_message.repeat_number`) se deshace y se vuelve a aplicar con
correos repetidos guardados: no se borra ninguno."""

from __future__ import annotations

import unittest

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from suno.correspondence.tests.mail_factories import inbox_message, mail_world, with_mail_settings

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0038_communication_message_id_md5")]
AFTER = [("core", "0039_mail_message_repeat")]


def migrate_to(targets):
    """Migra y devuelve los modelos históricos de ese punto del grafo."""
    executor = MigrationExecutor(connection)
    executor.migrate(targets)
    return MigrationExecutor(connection).loader.project_state(targets).apps


def restore() -> None:
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class MailRepeatMigrationTests(TransactionTestCase):
    def test_back_and_forth_with_repeated_rows(self) -> None:
        with_mail_settings(self)
        world = mail_world()
        for number in range(3):
            inbox_message(world.corr, world.account, message_id="<fijo@x>",
                          subject=f"Correo {number}", repeat_number=number)  # fmt: skip
        self.addCleanup(restore)
        old = migrate_to(BEFORE).get_model("core", "MailMessage")
        rows = list(old.objects.order_by("uid").values_list("subject", "message_id"))
        self.assertEqual(rows, [("Correo 0", "<fijo@x>"), ("Correo 1", ""), ("Correo 2", "")])
        with connection.cursor() as cursor, self.assertRaises(IntegrityError), transaction.atomic():
            cursor.execute("UPDATE mail_message SET message_id = '<fijo@x>'")
        new = migrate_to(AFTER).get_model("core", "MailMessage")
        self.assertEqual(list(new.objects.values_list("repeat_number", flat=True)), [0, 0, 0])

    def test_the_previous_version_can_still_insert(self) -> None:
        """ADR-0025: sin nombrar la columna nueva, la fila queda con el 0."""
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_default FROM information_schema.columns "
                "WHERE table_name = 'mail_message' AND column_name = 'repeat_number'"
            )
            self.assertEqual(cursor.fetchone()[0], "0")
