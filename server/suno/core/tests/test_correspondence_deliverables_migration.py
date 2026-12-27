"""La migración 0042 (correspondencia C4b) se aplica, se deshace y se vuelve a aplicar con datos,
y la versión anterior sigue escribiendo con ella aplicada (ADR-0025)."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from .dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from .test_quantity_matrix_migration import _admin, _use, migrate_to, tables

setUpModule = setup_test_database
tearDownModule = teardown_test_database

BEFORE = [("core", "0041_correspondence_followup")]
AFTER = [("core", "0042_correspondence_deliverables")]
NEW_TABLES = {"deliverable", "deliverable_submission", "deliverable_series", "deliverable_counter"}


@unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")
class DeliverablesMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        home = connection.settings_dict["NAME"]
        probe = f"{home}_m0042"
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
        project = old.get_model("core", "Project").objects.create(
            org=org, name="Obra", created_by=user
        )
        entity = old.get_model("core", "CorrespondenceEntity").objects.create(
            org=org, name="Interventoría", created_by=user
        )
        kind = old.get_model("core", "CommunicationType").objects.create(
            org=org, name="Informe", requires_response=False, response_day_kind="business"
        )

        def communication(apps: Any, sequence: int) -> Any:
            return apps.get_model("core", "Communication").objects.create(
                org_id=org.pk, project_id=project.pk, direction="OUT", year=2026,
                sequence=sequence, filing_number=f"PRY-S-2026-{sequence:04d}", type_id=kind.pk,
                subject="Informe", document_date=date(2026, 3, 20), received_on=date(2026, 3, 20),
                requires_response=False, registered_by_id=user.pk,
            )  # fmt: skip

        new = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        report = communication(new, 1)
        series = new.get_model("core", "DeliverableSeries").objects.create(
            org_id=org.pk, project_id=project.pk, title="Informe mensual", direction="OUT",
            counterpart_entity_id=entity.pk, frequency="monthly", day_of_month=5,
            start_on=date(2026, 4, 5), count=3, created_by_id=user.pk,
        )  # fmt: skip
        found = new.get_model("core", "Deliverable").objects.create(
            org_id=org.pk, project_id=project.pk, code="ENT-0001", title="Informe mensual",
            origin="contract", direction="OUT", counterpart_entity_id=entity.pk,
            due_on=date(2026, 4, 6), baseline_due_on=date(2026, 4, 6), series_id=series.pk,
            series_index=1,
            created_by_id=user.pk,
        )  # fmt: skip
        new.get_model("core", "DeliverableSubmission").objects.create(
            org_id=org.pk, deliverable_id=found.pk, communication_id=report.pk,
            linked_by_id=user.pk,
        )  # fmt: skip
        new.get_model("core", "DeliverableCounter").objects.create(
            org_id=org.pk, project_id=project.pk, last_number=1
        )
        # La versión anterior, con la 0042 aplicada (despliegue): radica y anula como siempre.
        previous = MigrationExecutor(connection).loader.project_state(BEFORE).apps
        other = communication(previous, 2)
        previous.get_model("core", "Communication").objects.filter(pk=other.pk).update(
            voided_at=timezone.now(), voided_by_id=user.pk, void_reason="Radicada dos veces."
        )

        back = migrate_to(BEFORE)
        self.assertFalse(NEW_TABLES & tables())
        self.assertEqual(back.get_model("core", "Communication").objects.count(), 2)

        again = migrate_to(AFTER)
        self.assertLessEqual(NEW_TABLES, tables())
        self.assertEqual(again.get_model("core", "Deliverable").objects.count(), 0)
        found = again.get_model("core", "DeliverableCounter").objects.create(
            org_id=org.pk, project_id=project.pk
        )
        self.assertEqual(found.last_number, 0)
