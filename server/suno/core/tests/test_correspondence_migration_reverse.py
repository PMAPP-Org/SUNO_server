"""La migración 0035 (correspondencia C1) se deshace hasta 0034 y se vuelve a aplicar con datos.

Revisión de código de C1: faltaba probar la reversa completa. Como
`test_quantity_matrix_migration.py`: una base aparte y vacía (`test_<NAME>_m0035`), migrada solo
hasta lo que exige el grafo, con la conexión `default` apuntando a ella durante la prueba.
"""

from __future__ import annotations

import unittest

from django.db import connection

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, columns, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0034_organization_payment_days")]
AFTER = [("core", "0035_correspondence")]
NEW_TABLES = {
    "correspondence_entity",
    "correspondence_contact",
    "communication_type",
    "project_communication_term",
    "correspondence_counter",
    "communication",
    "communication_recipient_entity",
    "communication_recipient_contact",
    "communication_response",
    "communication_file",
    "communication_form_token",
}


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class CorrespondenceMigrationReverseTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0035"
        quoted = connection.ops.quote_name(probe)
        _admin(f"DROP DATABASE IF EXISTS {quoted}", f"CREATE DATABASE {quoted}")
        self.addCleanup(_admin, f"DROP DATABASE IF EXISTS {quoted}")
        self.addCleanup(_use, home)
        _use(probe)

    def test_down_to_0034_and_up_again(self) -> None:
        old = migrate_to(BEFORE)
        org = old.get_model("core", "Organization").objects.create(name="Constructora")
        user = old.get_model("core", "AppUser").objects.create(
            username="admin", password="x", org=org
        )
        old.get_model("core", "Membership").objects.create(org=org, user=user, role="ADMIN")
        old.get_model("core", "Project").objects.create(org=org, name="Obra", created_by=user)

        new = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        self.assertIn("correspondence_prefix", columns("project"))
        types = new.get_model("core", "CommunicationType").objects
        self.assertEqual(types.filter(org_id=org.pk).count(), 7)
        grants = new.get_model("core", "SectionGrant").objects
        self.assertTrue(grants.filter(user_id=user.pk, section="CORRESPONDENCE").exists())
        project = new.get_model("core", "Project").objects.get()
        new.get_model("core", "Project").objects.filter(pk=project.pk).update(
            correspondence_prefix="OB-1"
        )
        oficio = types.get(org_id=org.pk, name="Oficio")
        entity = new.get_model("core", "CorrespondenceEntity").objects.create(
            org_id=org.pk, name="Interventoría", created_by_id=user.pk
        )
        new.get_model("core", "CorrespondenceCounter").objects.create(
            org_id=org.pk, project_id=project.pk, direction="IN", year=2026, last_number=1
        )
        new.get_model("core", "Communication").objects.create(
            org_id=org.pk, project_id=project.pk, direction="IN", year=2026, sequence=1,
            filing_number="OB-1-E-2026-0001", type_id=oficio.pk, subject="x",
            document_date="2026-03-20", received_on="2026-03-20", sender_entity_id=entity.pk,
            requires_response=False, registered_by_id=user.pk,
        )  # fmt: skip

        back = migrate_to(BEFORE)
        self.assertFalse(NEW_TABLES & tables())
        self.assertNotIn("correspondence_prefix", columns("project"))
        self.assertFalse(
            back.get_model("core", "SectionGrant").objects.filter(section="CORRESPONDENCE").exists()
        )
        self.assertTrue(back.get_model("core", "Project").objects.filter(name="Obra").exists())

        again = migrate_to(AFTER)
        self.assertEqual(
            again.get_model("core", "CommunicationType").objects.filter(org_id=org.pk).count(), 7
        )
        self.assertTrue(
            again.get_model("core", "SectionGrant")
            .objects.filter(user_id=user.pk, section="CORRESPONDENCE")
            .exists()
        )
