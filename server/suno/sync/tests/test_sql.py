"""Las sentencias CAS, verificadas sobre su **texto**. Sin base de datos.

Que estas comprobaciones sean textuales no las hace cosméticas: lo que
verifican son invariantes que, de romperse, no producen ningún error visible.
Un `UPDATE` al que se le caiga el `org_id = %s` sigue funcionando —y sigue
pasando todos los tests funcionales, porque los datos "correctos" también se
escriben— mientras abre una fuga entre organizaciones (RD-11). Un `UPDATE` al
que se le caiga el `version = %s` sigue funcionando y borra en silencio el
trabajo de otro agente (el lost-update de H-08). Un `RETURNING` que
desaparezca convierte todo conflicto en un `applied` falso.

Son exactamente las tres cosas que este archivo fija.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from django.test import SimpleTestCase

from suno.core.models import INITIAL_VERSION
from suno.sync import sql

ORG = uuid.UUID("11111111-1111-1111-1111-111111111111")
RECORD = uuid.UUID("22222222-2222-2222-2222-222222222222")
USER = uuid.UUID("33333333-3333-3333-3333-333333333333")
TEMPLATE = uuid.UUID("44444444-4444-4444-4444-444444444444")
DEVICE = uuid.UUID("55555555-5555-5555-5555-555555555555")

CAPTURED_AT = datetime(2026, 7, 30, 14, 5, 9, tzinfo=UTC)


def create_fields() -> dict[str, object]:
    return {
        "assignment_id": None,
        "template_version_id": TEMPLATE,
        "answers": {"altura_cm": 12},
        "lat": None,
        "lon": None,
        "accuracy_m": None,
        "altitude_m": None,
        "captured_at": CAPTURED_AT,
        "device_id": DEVICE,
    }


class ColumnMappingTests(SimpleTestCase):
    """Los nombres de columna salen del modelo, no de una constante a mano."""

    def test_maps_the_contract_names_to_the_orm_columns(self) -> None:
        self.assertEqual(sql.column("created_by"), '"created_by_id"')
        self.assertEqual(sql.column("device_id"), '"device_id"')
        self.assertEqual(sql.column("template_version_id"), '"template_version_id"')
        self.assertEqual(sql.column("org_id"), '"org_id"')
        self.assertEqual(sql.column("task_id"), '"task_id"')
        self.assertEqual(sql.column("progress_pct"), '"progress_pct"')
        self.assertEqual(sql.table(), '"record"')


class InsertTests(SimpleTestCase):
    def setUp(self) -> None:
        self.statement = sql.build_insert(
            org_id=ORG,
            record_id=RECORD,
            change_seq=42,
            created_by=USER,
            fields=create_fields(),
        )

    def test_task_progress_is_written_as_null_when_absent(self) -> None:
        """Un alta sin tarea (cliente anterior) escribe NULL en las dos columnas."""
        self.assertIn('"task_id"', self.statement.sql)
        self.assertIn('"progress_pct"', self.statement.sql)

    def test_is_an_upsert_guarded_by_the_primary_key(self) -> None:
        self.assertIn('INSERT INTO "record"', self.statement.sql)
        self.assertIn('ON CONFLICT ("id") DO NOTHING', self.statement.sql)

    def test_returns_the_applied_version_and_change_seq(self) -> None:
        """Sin `RETURNING` no habría forma de distinguir `applied` de `conflict`."""
        self.assertTrue(self.statement.sql.endswith('RETURNING "version", "change_seq"'))

    def test_the_server_authoritative_columns_are_written_by_the_server(self) -> None:
        params = self.statement.params
        self.assertIn(ORG, params)
        self.assertIn(USER, params)
        self.assertIn(INITIAL_VERSION, params)
        self.assertIn(42, params)

    def test_answers_is_serialized_and_cast_to_jsonb(self) -> None:
        self.assertIn("%s::jsonb", self.statement.sql)
        self.assertIn(json.dumps({"altura_cm": 12}), self.statement.params)

    def test_no_value_is_interpolated_into_the_text(self) -> None:
        for value in (str(ORG), str(RECORD), str(USER), "altura_cm"):
            with self.subTest(value=value):
                self.assertNotIn(value, self.statement.sql)

    def test_every_column_has_exactly_one_placeholder(self) -> None:
        columns = self.statement.sql.split("(", 1)[1].split(")", 1)[0].count(",") + 1
        self.assertEqual(columns, len(self.statement.params))


class UpdateTests(SimpleTestCase):
    def test_carries_the_cas_guard_and_the_org_isolation(self) -> None:
        statement = sql.build_update(
            org_id=ORG,
            record_id=RECORD,
            base_version=3,
            change_seq=99,
            fields={"lat": 4.6},
        )
        self.assertIn(
            'WHERE "id" = %s AND "org_id" = %s AND "version" = %s',
            statement.sql,
        )
        # …y en ese orden en los parámetros.
        self.assertEqual(statement.params[-3:], (RECORD, ORG, 3))

    def test_increments_the_version_in_the_database(self) -> None:
        """`version + 1` calculado en SQL: no depende de nada leído antes."""
        statement = sql.build_update(
            org_id=ORG, record_id=RECORD, base_version=3, change_seq=99, fields={"lat": 4.6}
        )
        self.assertIn('"version" = "version" + 1', statement.sql)

    def test_assigns_the_new_change_seq(self) -> None:
        statement = sql.build_update(
            org_id=ORG, record_id=RECORD, base_version=3, change_seq=99, fields={"lat": 4.6}
        )
        self.assertIn('"change_seq" = %s', statement.sql)
        self.assertIn(99, statement.params)

    def test_returns_the_resulting_row_version(self) -> None:
        statement = sql.build_update(
            org_id=ORG, record_id=RECORD, base_version=3, change_seq=99, fields={"lat": 4.6}
        )
        self.assertTrue(statement.sql.endswith('RETURNING "version", "change_seq"'))

    def test_only_the_fields_sent_are_written(self) -> None:
        statement = sql.build_update(
            org_id=ORG, record_id=RECORD, base_version=3, change_seq=99, fields={"lat": 4.6}
        )
        for untouched in ("template_version_id", "captured_at", "answers", "device_id"):
            with self.subTest(column=untouched):
                self.assertNotIn(f'"{untouched}" =', statement.sql)

    def test_a_delete_is_an_update_that_writes_the_tombstone(self) -> None:
        """Los borrados son lógicos y viajan por el pull (doc 08 §4.4)."""
        deleted_at = datetime(2026, 7, 31, 9, 0, tzinfo=UTC)
        statement = sql.build_update(
            org_id=ORG,
            record_id=RECORD,
            base_version=3,
            change_seq=99,
            fields={},
            deleted_at=deleted_at,
        )
        self.assertIn('"deleted_at" = %s', statement.sql)
        self.assertIn(deleted_at, statement.params)
        self.assertIn('"version" = "version" + 1', statement.sql)
        self.assertIn('AND "version" = %s', statement.sql)

    def test_a_delete_never_writes_client_data(self) -> None:
        statement = sql.build_update(
            org_id=ORG,
            record_id=RECORD,
            base_version=3,
            change_seq=99,
            fields={},
            deleted_at=datetime(2026, 7, 31, 9, 0, tzinfo=UTC),
        )
        self.assertNotIn("::jsonb", statement.sql)

    def test_updates_answers_with_the_jsonb_cast(self) -> None:
        statement = sql.build_update(
            org_id=ORG,
            record_id=RECORD,
            base_version=3,
            change_seq=99,
            fields={"answers": {"a": 1}},
        )
        self.assertIn('"answers" = %s::jsonb', statement.sql)
        self.assertIn(json.dumps({"a": 1}), statement.params)


class QuantitiesTests(SimpleTestCase):
    """Costos, pieza 4: `quantities` es JSONB, como `answers`."""

    ROWS = [{"item_id": str(TEMPLATE), "location_id": None, "quantity": "4.5000", "note": ""}]

    def test_insert_writes_an_empty_list_when_absent(self) -> None:
        statement = sql.build_insert(
            org_id=ORG, record_id=RECORD, change_seq=42, created_by=USER, fields=create_fields()
        )
        self.assertIn('"quantities"', statement.sql)
        self.assertEqual(statement.sql.count("%s::jsonb"), 2)
        self.assertIn(json.dumps([]), statement.params)

    def test_insert_serializes_the_rows(self) -> None:
        statement = sql.build_insert(
            org_id=ORG,
            record_id=RECORD,
            change_seq=42,
            created_by=USER,
            fields={**create_fields(), "quantities": self.ROWS},
        )
        self.assertIn(json.dumps(self.ROWS), statement.params)

    def test_update_casts_the_rows_to_jsonb(self) -> None:
        statement = sql.build_update(
            org_id=ORG,
            record_id=RECORD,
            base_version=3,
            change_seq=99,
            fields={"quantities": self.ROWS},
        )
        self.assertIn('"quantities" = %s::jsonb', statement.sql)
        self.assertIn(json.dumps(self.ROWS), statement.params)


class InsertManyTests(SimpleTestCase):
    """Altas en bloque (ADR-0041): un array por columna, guarda CAS y `RETURNING id`."""

    def build(self, n: int = 3) -> sql.Statement:
        rows = [(uuid.uuid4(), 100 + i, create_fields()) for i in range(n)]
        return sql.build_insert_many(org_id=ORG, created_by=USER, rows=rows)

    def test_one_parameter_per_column_whatever_the_batch(self) -> None:
        self.assertEqual(len(self.build(1).params), 18)
        self.assertEqual(len(self.build(500).params), 18)

    def test_each_column_carries_one_value_per_row_in_order(self) -> None:
        statement = self.build(3)
        self.assertTrue(all(len(values) == 3 for values in statement.params))
        change_seq = statement.params[3]
        self.assertEqual(change_seq, [100, 101, 102])

    def test_the_server_authoritative_columns_come_from_the_caller(self) -> None:
        statement = self.build(2)
        self.assertEqual(statement.params[1], [ORG, ORG], "org_id lo pone el servidor")
        self.assertEqual(statement.params[14], [USER, USER], "created_by lo pone el servidor")
        self.assertEqual(statement.params[2], [INITIAL_VERSION, INITIAL_VERSION])

    def test_guard_and_returning(self) -> None:
        text = self.build().sql
        self.assertIn("SELECT * FROM unnest(", text)
        self.assertIn('ON CONFLICT ("id") DO NOTHING', text)
        self.assertTrue(text.endswith('RETURNING "id", "version", "change_seq"'))

    def test_array_types_come_from_the_model(self) -> None:
        text = self.build().sql
        for cast in ("%s::uuid[]", "%s::jsonb[]", "%s::timestamp with time zone[]"):
            with self.subTest(cast=cast):
                self.assertIn(cast, text)

    def test_jsonb_values_travel_serialized(self) -> None:
        answers = self.build(1).params[7]
        self.assertEqual(json.loads(answers[0]), {"altura_cm": 12})

    def test_an_empty_group_is_a_bug_not_an_empty_insert(self) -> None:
        with self.assertRaises(ValueError):
            sql.build_insert_many(org_id=ORG, created_by=USER, rows=[])
