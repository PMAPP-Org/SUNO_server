"""La migración 0040 (correspondencia C4a) marca solo "Derecho de petición", siembra los dos
tipos nuevos sin duplicar, se deshace y se vuelve a aplicar con datos (ADR-0025)."""

from __future__ import annotations

import unittest
from datetime import date
from importlib import import_module

from django.db import connection
from django.utils import timezone

from suno.core.organization_services import STATUTORY_COMMUNICATION_TYPES, STATUTORY_TYPE_NAMES

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, columns, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

MIGRATION = import_module("suno.core.migrations.0040_correspondence_followup")
BEFORE = [("core", "0039_mail_message_repeat")]
AFTER = [("core", "0040_correspondence_followup")]


class FrozenCopyTests(unittest.TestCase):
    def test_the_frozen_types_match_the_seed(self) -> None:
        self.assertEqual(MIGRATION.NEW_TYPES, STATUTORY_COMMUNICATION_TYPES)
        self.assertEqual(
            {MIGRATION.STATUTORY_NAME, *(name for name, _, _ in MIGRATION.NEW_TYPES)},
            set(STATUTORY_TYPE_NAMES),
        )


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class FollowupMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0040"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_up_down_and_up_again(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        user = old.get_model("core", "AppUser").objects.create(
            username="admin", password="x", org=org
        )
        types = old.get_model("core", "CommunicationType").objects
        petition = types.create(org=org, name="Derecho de petición", requires_response=True,
                                response_days=15, response_day_kind="business")  # fmt: skip
        types.create(org=org, name="Derecho de petición urgente", requires_response=True,
                     response_days=5, response_day_kind="business")  # fmt: skip
        mine = types.create(org=org, name="consulta", requires_response=False,
                            response_day_kind="business")  # fmt: skip
        project = old.get_model("core", "Project").objects.create(
            org=org, name="Obra", created_by=user
        )
        entity = old.get_model("core", "CorrespondenceEntity").objects.create(
            org=org, name="Interventoría", created_by=user
        )

        new = migrate_to(AFTER)
        self.assertLessEqual(
            {"correspondence_settings", "project_correspondence_settings"}, tables()
        )
        self.assertIn("assignee_id", columns("communication"))
        kinds = new.get_model("core", "CommunicationType").objects.filter(org_id=org.pk)
        self.assertEqual(
            set(kinds.filter(statutory_petition=True).values_list("name", flat=True)),
            {"Derecho de petición", "Petición de documentos e información"},
        )
        # Ya tenía "consulta": no se duplica ni se marca (spec 1.5).
        self.assertEqual(kinds.filter(name__iexact="consulta").count(), 1)
        self.assertFalse(kinds.get(pk=mine.pk).statutory_petition)
        new.get_model("core", "Communication").objects.create(
            org_id=org.pk, project_id=project.pk, direction="IN", year=2026, sequence=1,
            filing_number="PRY-E-2026-0001", type_id=petition.pk, subject="x",
            document_date=date(2026, 3, 20), received_on=date(2026, 3, 20),
            sender_entity_id=entity.pk, requires_response=True,
            response_due_on=date(2026, 5, 7), original_due_on=date(2026, 4, 15),
            extended_at=timezone.now(), extended_by_id=user.pk,
            extension_reason="La contraparte pidió más tiempo.", assignee_id=user.pk,
            registered_by_id=user.pk,
        )  # fmt: skip

        back = migrate_to(BEFORE)
        self.assertNotIn("correspondence_settings", tables())
        self.assertNotIn("statutory_petition", columns("communication_type"))
        self.assertEqual(
            back.get_model("core", "CommunicationType").objects.filter(org_id=org.pk).count(), 4
        )
        # La versión anterior inserta sin conocer las columnas nuevas (despliegue y rollback).
        back.get_model("core", "CommunicationType").objects.create(
            org_id=org.pk, name="Acta", requires_response=False, response_day_kind="business"
        )
        back.get_model("core", "Communication").objects.create(
            org_id=org.pk, project_id=project.pk, direction="IN", year=2026, sequence=2,
            filing_number="PRY-E-2026-0002", type_id=petition.pk, subject="y",
            document_date=date(2026, 3, 20), received_on=date(2026, 3, 20),
            sender_entity_id=entity.pk, requires_response=False, registered_by_id=user.pk,
        )  # fmt: skip

        again = migrate_to(AFTER)
        kinds = again.get_model("core", "CommunicationType").objects.filter(org_id=org.pk)
        self.assertEqual(kinds.count(), 5)
        self.assertEqual(kinds.filter(name="Petición de documentos e información").count(), 1)
        # La reversa borra la columna: los dos tipos sembrados vuelven sin la marca (documentado
        # en la migración). Solo se marca de nuevo "Derecho de petición", por su nombre.
        self.assertEqual(
            dict(kinds.values_list("name", "statutory_petition")),
            {
                "Derecho de petición": True,
                "Derecho de petición urgente": False,
                "Petición de documentos e información": False,
                "consulta": False,
                "Acta": False,
            },
        )
        second = again.get_model("core", "Communication").objects.get(sequence=2)
        self.assertEqual((second.extension_reason, second.assignee_id), ("", None))
