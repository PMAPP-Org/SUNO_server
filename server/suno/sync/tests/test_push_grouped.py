"""Ingesta por grupos de altas (#85, ADR-0041).

El push escribe las altas **consecutivas** de `record` en un solo
`INSERT … SELECT * FROM unnest(…) ON CONFLICT (id) DO NOTHING RETURNING`, y vacía el
grupo antes de cualquier otra operación (update, delete, adjunto). Lo que se
fija aquí es que la semántica por operación de ADR-0003 no cambia:

- un update o delete del mismo id en el mismo lote ve la fila recién creada;
- dos altas del mismo id: la primera se aplica y la segunda es `conflict` con
  la fila, igual que si llegaran en lotes distintos;
- un `op_uuid` repetido recibe el resultado de la primera aparición, aunque
  esta siga pendiente en el grupo;
- un id de otra organización es `rejected`/`not_found` sin filtrar nada;
- un adjunto ve el registro creado antes en el mismo lote;
- `change_seq` sigue el orden de las operaciones, y una operación rechazada no
  gasta número;
- los conflictos de un grupo se resuelven con **una** consulta, no una por fila.

Requiere PostgreSQL, como el resto de la integración de sync.
"""

from __future__ import annotations

import re
import unittest
import uuid

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.core.models import INITIAL_VERSION, Record, RecordAttachment, SyncOpLog
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.serverinfo import capabilities as caps

from .factories import build_scenario, create_op, delete_op, push, record_of, update_op
from .test_push_attachments import attachment_op

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

_RECORD_INSERT = re.compile(r'^INSERT INTO\s+"record"\s', re.IGNORECASE)
#: La lectura de filas en conflicto: un SELECT sobre `record` filtrado por `id IN`.
_RECORD_LOOKUP = re.compile(r'^SELECT .* FROM "record" WHERE .*"record"\."id" IN', re.DOTALL)


def _record_inserts(captured: CaptureQueriesContext) -> list[str]:
    return [q["sql"] for q in captured.captured_queries if _RECORD_INSERT.search(q["sql"])]


@skip_without_db
class GroupedCreatesTests(TestCase):
    def setUp(self) -> None:
        self.scenario = build_scenario()

    def _results(self, ops):
        response = push(self.scenario, ops)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    def test_consecutive_creates_are_one_insert(self) -> None:
        ops = [create_op(self.scenario) for _ in range(5)]
        with CaptureQueriesContext(connection) as captured:
            results = self._results(ops)
        self.assertEqual([r["status"] for r in results], ["applied"] * 5)
        self.assertEqual(len(_record_inserts(captured)), 1)

    def test_a_batch_at_the_limit_is_one_insert_and_keeps_the_order(self) -> None:
        ids = [uuid.uuid4() for _ in range(caps.SYNC_PUSH_MAX_OPS)]
        ops = [create_op(self.scenario, record_id=record_id) for record_id in ids]
        with CaptureQueriesContext(connection) as captured:
            results = self._results(ops)

        self.assertEqual(len(results), caps.SYNC_PUSH_MAX_OPS)
        self.assertEqual({r["status"] for r in results}, {"applied"})
        self.assertEqual([r["entity_id"] for r in results], [str(i) for i in ids])
        self.assertEqual({r["server_version"] for r in results}, {INITIAL_VERSION})
        self.assertEqual(len(_record_inserts(captured)), 1)
        seqs = dict(Record.objects.filter(pk__in=ids).values_list("pk", "change_seq"))
        ordered = [seqs[record_id] for record_id in ids]
        self.assertEqual(ordered, sorted(ordered), "change_seq sigue el orden de las operaciones")
        self.assertEqual(len(set(ordered)), len(ordered))
        self.assertEqual(SyncOpLog.objects.count(), caps.SYNC_PUSH_MAX_OPS)

    def test_create_then_update_then_delete_of_the_same_id_in_one_batch(self) -> None:
        record_id = uuid.uuid4()
        results = self._results(
            [
                create_op(self.scenario, record_id=record_id),
                update_op(record_id, base_version=INITIAL_VERSION, lat=1.5),
                delete_op(record_id, base_version=INITIAL_VERSION + 1),
            ]
        )
        self.assertEqual([r["status"] for r in results], ["applied"] * 3)
        self.assertEqual(
            [r["server_version"] for r in results],
            [INITIAL_VERSION, INITIAL_VERSION + 1, INITIAL_VERSION + 2],
        )
        record = record_of(record_id)
        self.assertEqual(record.lat, 1.5)
        self.assertIsNotNone(record.deleted_at)

    def test_change_seq_follows_the_ops_across_groups(self) -> None:
        first, second = uuid.uuid4(), uuid.uuid4()
        self._results(
            [
                create_op(self.scenario, record_id=first),
                update_op(first, base_version=INITIAL_VERSION),
                create_op(self.scenario, record_id=second),
            ]
        )
        self.assertLess(record_of(first).change_seq, record_of(second).change_seq)

    def test_two_creates_of_the_same_id_apply_once_and_conflict_once(self) -> None:
        record_id = uuid.uuid4()
        results = self._results(
            [
                create_op(self.scenario, record_id=record_id, answers={"altura_cm": 1}),
                create_op(self.scenario, record_id=record_id, answers={"altura_cm": 2}),
            ]
        )
        self.assertEqual([r["status"] for r in results], ["applied", "conflict"])
        self.assertEqual(results[1]["server_row"]["data"]["answers"], {"altura_cm": 1})
        self.assertEqual(record_of(record_id).answers, {"altura_cm": 1})

    def test_a_repeated_op_uuid_gets_the_result_of_its_pending_first_occurrence(self) -> None:
        op = create_op(self.scenario)
        results = self._results([op, create_op(self.scenario), op])
        self.assertEqual(results[0], results[2])
        self.assertEqual(results[0]["status"], "applied")
        self.assertEqual(Record.objects.count(), 2)
        self.assertEqual(SyncOpLog.objects.filter(op_uuid=op["op_uuid"]).count(), 1)

    def test_an_id_of_another_org_in_a_group_is_rejected_without_leaking(self) -> None:
        theirs = build_scenario(username="ajeno")
        their_record = uuid.uuid4()
        push(theirs, [create_op(theirs, record_id=their_record)])

        results = self._results(
            [
                create_op(self.scenario),
                create_op(self.scenario, record_id=their_record),
                create_op(self.scenario),
            ]
        )
        self.assertEqual([r["status"] for r in results], ["applied", "rejected", "applied"])
        self.assertEqual(results[1]["error"]["code"], "not_found")
        self.assertIsNone(results[1]["server_row"])
        self.assertEqual(record_of(their_record).org_id, theirs.org.pk)

    def test_attachments_see_records_created_earlier_in_the_batch(self) -> None:
        first, second = uuid.uuid4(), uuid.uuid4()
        results = self._results(
            [
                create_op(self.scenario, record_id=first),
                create_op(self.scenario, record_id=second),
                attachment_op(first),
                attachment_op(second, order=1),
            ]
        )
        self.assertEqual([r["status"] for r in results], ["applied"] * 4)
        self.assertEqual(RecordAttachment.objects.count(), 2)

    def test_a_rejected_create_inside_a_group_spends_no_change_seq(self) -> None:
        first, second = uuid.uuid4(), uuid.uuid4()
        bad = create_op(self.scenario)
        bad["payload"]["answers"] = {"altura_cm": "no-es-un-número"}
        results = self._results(
            [
                create_op(self.scenario, record_id=first),
                bad,
                create_op(self.scenario, record_id=second),
            ]
        )
        self.assertEqual([r["status"] for r in results], ["applied", "rejected", "applied"])
        self.assertEqual(record_of(second).change_seq, record_of(first).change_seq + 1)

    def test_a_payload_that_does_not_parse_does_not_split_the_group(self) -> None:
        broken = create_op(self.scenario)
        broken["payload"]["campo_desconocido"] = 1
        ops = [create_op(self.scenario), broken, create_op(self.scenario)]
        with CaptureQueriesContext(connection) as captured:
            results = self._results(ops)
        self.assertEqual([r["status"] for r in results], ["applied", "rejected", "applied"])
        self.assertEqual(len(_record_inserts(captured)), 1)

    def test_integer_and_float_coordinates_share_a_group(self) -> None:
        """Un array por columna: `lat` entero y `lat` decimal en el mismo `unnest`."""
        whole, fractional = uuid.uuid4(), uuid.uuid4()
        results = self._results(
            [
                create_op(self.scenario, record_id=whole, lat=4, lon=-74),
                create_op(self.scenario, record_id=fractional, lat=4.6, lon=-74.08),
                create_op(self.scenario, accuracy_m=5, altitude_m=2600.5),
            ]
        )
        self.assertEqual({r["status"] for r in results}, {"applied"})
        self.assertEqual((record_of(whole).lat, record_of(whole).lon), (4.0, -74.0))
        self.assertEqual(record_of(fractional).lat, 4.6)


@skip_without_db
class AnswersOfRecordsCreatedInTheBatchTests(TestCase):
    """Regresión de #118 (RD-03): un `update` que cambia `answers` sin nombrar la
    plantilla se valida contra la de la fila, también si la fila se creó en el
    mismo lote."""

    def setUp(self) -> None:
        self.scenario = build_scenario()

    def test_update_answers_of_record_created_in_same_batch_is_validated(self) -> None:
        record_id = uuid.uuid4()
        response = push(
            self.scenario,
            [
                create_op(self.scenario, record_id=record_id),
                update_op(record_id, base_version=1, answers={"altura_cm": "basura", "x": 1}),
            ],
        )
        results = response.json()["results"]
        self.assertEqual([r["status"] for r in results], ["applied", "rejected"])
        self.assertEqual(results[1]["error"]["code"], "validation_error")
        self.assertEqual(record_of(record_id).answers, {"altura_cm": 12})

    def test_valid_answers_of_record_created_in_same_batch_are_applied(self) -> None:
        record_id = uuid.uuid4()
        results = push(
            self.scenario,
            [
                create_op(self.scenario, record_id=record_id),
                update_op(record_id, base_version=1, answers={"altura_cm": 40}),
            ],
        ).json()["results"]
        self.assertEqual([r["status"] for r in results], ["applied", "applied"])
        self.assertEqual(record_of(record_id).answers, {"altura_cm": 40})


@skip_without_db
class MassConflictTests(TestCase):
    """Un lote reenviado con `op_uuid` nuevos y los mismos ids: todo `conflict`."""

    def setUp(self) -> None:
        self.scenario = build_scenario()

    def test_a_group_of_conflicts_is_resolved_with_one_query(self) -> None:
        ids = [uuid.uuid4() for _ in range(50)]
        push(self.scenario, [create_op(self.scenario, record_id=i) for i in ids])

        with CaptureQueriesContext(connection) as captured:
            response = push(self.scenario, [create_op(self.scenario, record_id=i) for i in ids])
        results = response.json()["results"]

        self.assertEqual({r["status"] for r in results}, {"conflict"})
        self.assertEqual([r["server_row"]["data"]["id"] for r in results], [str(i) for i in ids])
        lookups = [q["sql"] for q in captured.captured_queries if _RECORD_LOOKUP.search(q["sql"])]
        self.assertEqual(len(lookups), 1, "los conflictos del grupo se leen en una sola consulta")
