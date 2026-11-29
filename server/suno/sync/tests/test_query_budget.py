"""Presupuesto de queries de un push de 200 operaciones — **regresión de H-07**.

Doc 08 ADR-013 lo cita literalmente como "el test que la referencia no tenía".
El hallazgo H-07 (HIGH) de la auditoría es que QFieldCloud llamaba a
`permissions_utils.can_create_delta(user, delta)` **dentro** del bucle de
deltas, y cada llamada re-consultaba la vista SQL de roles: un lote de 500
deltas costaba 500 consultas de permisos. RD-07 exige resolver los roles una
vez, antes del bucle, y que las políticas sean evaluación en memoria.

Un test que solo contara "queries totales" no serviría: dependen de detalles
de Django que no son lo que se protege. Lo que aquí se fija es más fuerte y más
específico:

1. **Un lote de altas cuesta lo mismo sea de 1 o de 200** (#85, ADR-0041): las
   altas consecutivas se escriben en un solo `INSERT` multi-fila, así que ni el
   bucle de permisos ni el de escrituras crecen con el lote. Antes de ADR-0041
   la pendiente era exactamente una query por operación (la sentencia CAS);
   ahora es cero para las altas y sigue siendo una para update y delete.
2. **Las consultas de permisos son una, sea el lote de 1 o de 200** — la del
   `RequestContext`, que `RequestContextAuth` hace antes de la vista.
3. Ninguna consulta del bucle toca las tablas de identidad.

Requiere PostgreSQL (`skip_without_db`), como el resto de la integración.
"""

from __future__ import annotations

import unittest
import uuid

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from suno.core.models import Record
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import build_scenario, create_op, push, update_op

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: Tamaño del lote que cita el brief.
BATCH = 200

#: Tablas cuya consulta es, por definición, una consulta de permisos/identidad.
PERMISSION_TABLES = ("membership", "app_user")


def queries_of(scenario, size: int) -> list[str]:
    ops = [create_op(scenario, record_id=uuid.uuid4()) for _ in range(size)]
    with CaptureQueriesContext(connection) as captured:
        response = push(scenario, ops)
    assert response.status_code == 200, response.content
    return [query["sql"] for query in captured.captured_queries]


def version_of(record_id: uuid.UUID) -> int:
    return Record.objects.values_list("version", flat=True).get(pk=record_id)


def count_touching(queries: list[str], table: str) -> int:
    return sum(1 for sql in queries if f'"{table}"' in sql)


@skip_without_db
class QueryBudgetTests(TestCase):
    def setUp(self) -> None:
        self.scenario = build_scenario()

    def test_a_batch_of_creates_costs_the_same_as_one_create(self) -> None:
        one = queries_of(self.scenario, 1)
        many = queries_of(self.scenario, BATCH)
        # Presupuesto **derivado** del lote de 1, en vez de un literal: el número
        # exacto de queries fijas depende de detalles de Django (savepoints de
        # `TestCase`) que no son lo que este test protege. Lo que se fija es la
        # pendiente: cero queries por alta adicional.
        self.assertEqual(
            len(many),
            len(one),
            "Un alta adicional no debe costar ninguna query "
            f"(lote de 1: {len(one)}; lote de {BATCH}: {len(many)}).",
        )

    def test_the_batch_of_200_matches_its_derived_budget(self) -> None:
        """La forma `assertNumQueries` que pide el brief, con el mismo presupuesto."""
        baseline = len(queries_of(self.scenario, 1))
        ops = [create_op(self.scenario, record_id=uuid.uuid4()) for _ in range(BATCH)]
        with self.assertNumQueries(baseline):
            push(self.scenario, ops)

    def test_the_marginal_cost_of_an_update_is_one_query(self) -> None:
        """Update y delete siguen siendo una sentencia CAS por operación."""
        ids = [uuid.uuid4() for _ in range(BATCH)]
        push(self.scenario, [create_op(self.scenario, record_id=i) for i in ids])

        def updates(size: int) -> int:
            ops = [update_op(i, base_version=version_of(i)) for i in ids[:size]]
            with CaptureQueriesContext(connection) as captured:
                response = push(self.scenario, ops)
            assert response.status_code == 200, response.content
            return len(captured.captured_queries)

        self.assertEqual(updates(BATCH), updates(1) + BATCH - 1)

    def test_permission_queries_are_constant(self) -> None:
        """Una consulta de roles, la del `RequestContext`, cueste el lote 1 o 200."""
        for size in (1, BATCH):
            with self.subTest(size=size):
                queries = queries_of(self.scenario, size)
                self.assertEqual(count_touching(queries, "membership"), 1)

    def test_no_identity_table_is_queried_more_than_once(self) -> None:
        queries = queries_of(self.scenario, BATCH)
        for table in PERMISSION_TABLES:
            with self.subTest(table=table):
                self.assertLessEqual(count_touching(queries, table), 1)

    def test_reference_resolution_does_not_grow_with_the_batch(self) -> None:
        """Las referencias del lote se resuelven en bloque, no una por operación."""
        one = queries_of(self.scenario, 1)
        many = queries_of(self.scenario, BATCH)
        for table in ("form_template_version", "assignment", "device"):
            with self.subTest(table=table):
                self.assertEqual(
                    count_touching(many, table),
                    count_touching(one, table),
                )

    def test_the_op_log_is_read_once_and_written_once(self) -> None:
        queries = queries_of(self.scenario, BATCH)
        reads = [sql for sql in queries if "sync_op_log" in sql and sql.startswith("SELECT")]
        writes = [sql for sql in queries if "sync_op_log" in sql and "INSERT" in sql]
        self.assertEqual(len(reads), 1, "la idempotencia se comprueba en una sola consulta")
        self.assertEqual(len(writes), 1, "el log del lote se escribe en un solo INSERT")

    def test_the_advisory_lock_is_taken_once_per_request(self) -> None:
        queries = queries_of(self.scenario, BATCH)
        locks = [sql for sql in queries if "pg_advisory_xact_lock" in sql]
        self.assertEqual(len(locks), 1)

    def test_the_lock_is_taken_before_any_write(self) -> None:
        """Si el lock llegara después del primer UPSERT no serializaría nada."""
        queries = queries_of(self.scenario, BATCH)
        lock_at = next(i for i, sql in enumerate(queries) if "pg_advisory_xact_lock" in sql)
        first_write = next(
            i for i, sql in enumerate(queries) if sql.startswith("INSERT INTO") and "record" in sql
        )
        self.assertLess(lock_at, first_write)

    def test_only_immutable_reads_happen_before_the_lock(self) -> None:
        """ADR-0041: antes del lock solo se leen las definiciones de plantilla
        (inmutables, ADR-012). La idempotencia, las referencias mutables y el
        `change_seq` se leen bajo el lock, como siempre."""
        queries = queries_of(self.scenario, BATCH)
        lock_at = next(i for i, sql in enumerate(queries) if "pg_advisory_xact_lock" in sql)
        before = [sql for sql in queries[:lock_at] if not sql.startswith(("SAVEPOINT", "RELEASE"))]
        sync_reads = [
            sql for sql in before if any(f'"{t}"' in sql for t in ("form_template_version",))
        ]
        self.assertEqual(len(sync_reads), 1, "las definiciones se leen una vez, antes del lock")
        for table in ("sync_op_log", "record", "assignment", "device", "project_task"):
            with self.subTest(table=table):
                self.assertFalse(
                    [sql for sql in before if f'FROM "{table}"' in sql],
                    f"{table} se lee antes del lock",
                )

    def test_all_the_rows_land(self) -> None:
        """Un presupuesto de queries que se cumple sin escribir nada no valdría."""
        queries_of(self.scenario, BATCH)
        self.assertEqual(Record.objects.count(), BATCH)
