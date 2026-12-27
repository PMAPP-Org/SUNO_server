"""Acciones del back-office (Paso 24): políticas, aislamiento y auditoría.

Las acciones se prueban directamente contra los servicios, no a través del
Admin: la política tiene que valer aunque alguien llame al servicio desde
otro sitio (un comando, otra vista).
"""

from __future__ import annotations

import csv
import io
import unittest
import unittest.mock as mock
import uuid
import zipfile
from xml.etree import ElementTree

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django_otp.plugins.otp_totp.models import TOTPDevice

from suno.authn.models import RefreshToken
from suno.backoffice import export
from suno.backoffice.export import (
    ExportTooLarge,
    record_table,
    safe_cell,
    to_csv,
    to_xlsx,
    to_xlsx_book,
)
from suno.backoffice.personal_data import (
    SUPPRESSED_PREFIX,
    export_personal_data,
    suppress_personal_data,
)
from suno.backoffice.services import (
    create_assignment,
    retry_job,
    review_record,
    revoke_device_sessions,
)
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Job, Record, RecordReview, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.sync.changeseq import highest_change_seq

from .factories import Tenant, make_tenant

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


def live_token(tenant: Tenant) -> RefreshToken:
    return RefreshToken.objects.create(
        org=tenant.org,
        selector=uuid.uuid4().hex[:22],
        verifier_hash="h" * 64,
        device=tenant.device,
        user=tenant.agent,
        expires_at=timezone.now() + timezone.timedelta(days=1),
    )


def audited(action: str) -> bool:
    return AuditEvent.objects.filter(action=action).exists()


@skip_without_db
class ReviewTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A", staff_role=Role.SUPERVISOR)
        self.b = make_tenant("Org B")

    def test_supervision_reviews_and_it_is_audited(self) -> None:
        record = self.a.record()
        review = review_record(self.a.ctx(), record, status="rejected", comment="  falta la foto  ")
        self.assertEqual(review.org_id, self.a.org.pk)
        self.assertEqual(review.reviewer_id, self.a.staff.pk)
        self.assertEqual(review.comment, "falta la foto")
        self.assertTrue(audited(AuditAction.RECORD_REVIEWED))

    def test_a_review_takes_the_organization_push_lock(self) -> None:
        record = self.a.record()
        with CaptureQueriesContext(connection) as captured:
            review_record(self.a.ctx(), record, status="approved")
        self.assertTrue(any("pg_advisory_xact_lock" in q["sql"] for q in captured.captured_queries))

    def test_each_decision_is_a_new_row(self) -> None:
        record = self.a.record()
        review_record(self.a.ctx(), record, status="rejected")
        review_record(self.a.ctx(), record, status="approved")
        self.assertEqual(RecordReview.objects.filter(record=record).count(), 2)

    def test_a_field_agent_cannot_review(self) -> None:
        with self.assertRaises(PermissionDenied):
            review_record(self.a.ctx(self.a.agent), self.a.record(), status="approved")

    def test_a_foreign_record_cannot_be_reviewed(self) -> None:
        with self.assertRaises(PermissionDenied):
            review_record(self.a.ctx(), self.b.record(), status="approved")
        self.assertFalse(RecordReview.objects.exists())

    def test_an_unknown_decision_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            review_record(self.a.ctx(), self.a.record(), status="maybe")


@skip_without_db
class RevokeDeviceTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A")
        self.b = make_tenant("Org B")

    def test_revokes_every_live_session_of_the_device(self) -> None:
        live_token(self.a), live_token(self.a)
        other = live_token(self.b)
        self.assertEqual(revoke_device_sessions(self.a.ctx(), self.a.device), 2)
        self.assertFalse(
            RefreshToken.objects.filter(device=self.a.device, revoked_at__isnull=True).exists()
        )
        other.refresh_from_db()
        self.assertIsNone(other.revoked_at, "las sesiones de otra organización no se tocan")
        self.assertTrue(audited(AuditAction.DEVICE_REVOKED))

    def test_a_foreign_device_cannot_be_revoked(self) -> None:
        token = live_token(self.b)
        with self.assertRaises(PermissionDenied):
            revoke_device_sessions(self.a.ctx(), self.b.device)
        token.refresh_from_db()
        self.assertIsNone(token.revoked_at)


@skip_without_db
class AssignmentTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A", staff_role=Role.SUPERVISOR)
        self.b = make_tenant("Org B")

    def test_gets_the_next_change_seq_so_the_phone_pulls_it(self) -> None:
        before = highest_change_seq(self.a.ctx())
        assignment = create_assignment(
            self.a.ctx(), template_version=self.a.version, assigned_to=self.a.agent, title="Finca 4"
        )
        self.assertEqual(assignment.change_seq, before + 1)
        self.assertEqual(assignment.org_id, self.a.org.pk)
        self.assertTrue(audited(AuditAction.ASSIGNMENT_CREATED))

    def test_cannot_mix_organizations(self) -> None:
        for version, agent in ((self.b.version, self.a.agent), (self.a.version, self.b.agent)):
            with self.subTest(version=version.pk), self.assertRaises(PermissionDenied):
                create_assignment(self.a.ctx(), template_version=version, assigned_to=agent)

    def test_only_published_versions(self) -> None:
        self.a.version.published_at = None
        self.a.version.save()
        with self.assertRaises(ValueError):
            create_assignment(
                self.a.ctx(), template_version=self.a.version, assigned_to=self.a.agent
            )

    def test_a_field_agent_cannot_assign(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_assignment(
                self.a.ctx(self.a.agent), template_version=self.a.version, assigned_to=self.a.agent
            )


@skip_without_db
class RetryJobTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A")
        self.b = make_tenant("Org B")

    def test_a_dead_letter_job_goes_back_to_pending(self) -> None:
        job = Job.objects.create(
            org=self.a.org, type="t", status="dead_letter", attempts=5, error={"msg": "boom"}
        )
        self.assertTrue(retry_job(self.a.ctx(), job))
        job.refresh_from_db()
        self.assertEqual((job.status, job.attempts), ("pending", 0))
        self.assertEqual(job.error, {"msg": "boom"}, "la pista del fallo se conserva")
        self.assertTrue(audited(AuditAction.JOB_RETRIED))

    def test_a_running_job_is_left_alone(self) -> None:
        job = Job.objects.create(org=self.a.org, type="t", status="running")
        self.assertFalse(retry_job(self.a.ctx(), job))
        self.assertFalse(audited(AuditAction.JOB_RETRIED))

    def test_a_foreign_job_cannot_be_retried(self) -> None:
        job = Job.objects.create(org=self.b.org, type="t", status="failed")
        with self.assertRaises(PermissionDenied):
            retry_job(self.a.ctx(), job)


@skip_without_db
class ExportTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A", staff_role=Role.SUPERVISOR)
        self.b = make_tenant("Org B")

    def test_only_the_own_organization_reaches_the_file(self) -> None:
        own = self.a.record(altura_cm=12, notas='=HYPERLINK("http://x")')
        self.b.record()
        header, rows = record_table(self.a.ctx(), Record.objects.all())
        self.assertEqual([row[0] for row in rows], [str(own.pk)])
        self.assertIn("answers.altura_cm", header)
        notes = rows[0][header.index("answers.notas")]
        self.assertTrue(notes.startswith("'="), "la fórmula sale como texto")
        self.assertEqual(rows[0][header.index("answers.altura_cm")], 12)

    def test_the_latest_review_is_exported(self) -> None:
        record = self.a.record()
        review_record(self.a.ctx(), record, status="rejected")
        review_record(self.a.ctx(), record, status="approved")
        header, rows = record_table(self.a.ctx(), Record.objects.all())
        self.assertEqual(rows[0][header.index("revision")], "approved")

    def test_over_the_limit_it_refuses_instead_of_truncating(self) -> None:
        self.a.record(), self.a.record()
        with mock.patch.object(export, "MAX_EXPORT_ROWS", 1), self.assertRaises(ExportTooLarge):
            record_table(self.a.ctx(), Record.objects.all())

    def test_query_count_does_not_grow_with_the_rows(self) -> None:
        """Paso 25, tarea 2 (H-07): coste fijo en queries, sin N+1 por fila."""

        def queries_for(count: int) -> int:
            tenant = make_tenant(f"Org {count} filas", staff_role=Role.SUPERVISOR)
            for _ in range(count):
                review_record(tenant.ctx(), tenant.record(), status="approved")
            ctx = tenant.ctx()
            with CaptureQueriesContext(connection) as captured:
                record_table(ctx, Record.objects.all())
            return len(captured.captured_queries)

        self.assertEqual(queries_for(1), queries_for(30))

    def test_csv_and_xlsx_are_readable(self) -> None:
        self.a.record(notas="ñandú & <b>")
        header, rows = record_table(self.a.ctx(), Record.objects.all())

        data = to_csv(header, rows)
        self.assertTrue(data.startswith("﻿".encode()))
        parsed = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
        self.assertEqual(parsed[0], header)
        self.assertIn("ñandú & <b>", parsed[1])

        with zipfile.ZipFile(io.BytesIO(to_xlsx(header, rows))) as book:
            self.assertIsNone(book.testzip())
            self.assertIn("[Content_Types].xml", book.namelist())
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("ñandú &amp; &lt;b&gt;", sheet, "el XML va escapado")

    def test_control_characters_do_not_break_the_xlsx(self) -> None:
        """Un carácter de control pegado en una respuesta no puede dejar el
        libro ilegible: XML 1.0 no lo admite ni escapado."""
        self.a.record(notas="antes\x01\x0b\x1fdespués\tcon tab")
        header, rows = record_table(self.a.ctx(), Record.objects.all())
        with zipfile.ZipFile(io.BytesIO(to_xlsx(header, rows))) as book:
            for name in book.namelist():
                with self.subTest(part=name):
                    ElementTree.fromstring(book.read(name))  # bien formado
            sheet = book.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("antesdespués\tcon tab", sheet)

    def test_sheet_name_defaults_to_registros(self) -> None:
        for kwargs, expected in (({}, "Registros"), ({"sheet_name": "A & B"}, "A &amp; B")):
            with zipfile.ZipFile(io.BytesIO(to_xlsx(["a"], [], **kwargs))) as book:
                workbook = book.read("xl/workbook.xml").decode()
            self.assertIn(f'<sheet name="{expected}"', workbook)


class SafeCellTests(TestCase):
    def test_formula_prefixes_are_neutralized(self) -> None:
        for value in ("=1+1", "+1", "-1", "@SUM(A1)", "\tx", "\rx"):
            with self.subTest(value=value):
                self.assertEqual(safe_cell(value), f"'{value}")

    def test_numbers_and_plain_text_are_kept(self) -> None:
        self.assertEqual(safe_cell(-3), -3, "un número negativo sigue siendo un número")
        self.assertEqual(safe_cell("hola"), "hola")
        self.assertEqual(safe_cell(None), "")
        self.assertEqual(safe_cell(True), "sí")
        self.assertEqual(safe_cell(["=x"]), '["=x"]', "una lista se serializa y no empieza por =")


@skip_without_db
class PersonalDataTests(TestCase):
    def setUp(self) -> None:
        self.a = make_tenant("Org A")
        self.b = make_tenant("Org B")

    def test_export_contains_the_person_and_their_traces(self) -> None:
        record = self.a.record()
        data = export_personal_data(self.a.ctx(), self.a.agent)
        self.assertEqual(data["usuario"]["usuario"], self.a.agent.username)
        self.assertEqual([v["id"] for v in data["registros"]], [str(record.pk)])
        self.assertEqual([d["id"] for d in data["dispositivos"]], [str(self.a.device.pk)])
        self.assertTrue(audited(AuditAction.PERSONAL_DATA_EXPORTED))

    def test_suppression_anonymizes_and_closes_everything(self) -> None:
        record = self.a.record()
        token = live_token(self.a)
        TOTPDevice.objects.create(user=self.a.agent, name="tel", confirmed=True)
        suppress_personal_data(self.a.ctx(), self.a.agent)

        agent = type(self.a.agent).objects.get(pk=self.a.agent.pk)
        self.assertTrue(agent.username.startswith(SUPPRESSED_PREFIX))
        self.assertEqual((agent.first_name, agent.last_name, agent.email), ("", "", ""))
        self.assertFalse(agent.is_active)
        self.assertFalse(agent.has_usable_password())
        token.refresh_from_db()
        self.assertIsNotNone(token.revoked_at)
        self.assertFalse(TOTPDevice.objects.filter(user=agent).exists())
        self.a.device.refresh_from_db()
        self.assertIsNone(self.a.device.display_name)
        self.assertTrue(
            Record.objects.filter(pk=record.pk).exists(), "los registros son de la organización"
        )
        self.assertTrue(audited(AuditAction.PERSONAL_DATA_SUPPRESSED))

    def test_no_one_suppresses_themselves(self) -> None:
        with self.assertRaises(PermissionDenied):
            suppress_personal_data(self.a.ctx(), self.a.staff)

    def test_another_organization_cannot_touch_the_person(self) -> None:
        for action in (export_personal_data, suppress_personal_data):
            with self.subTest(action=action.__name__), self.assertRaises(PermissionDenied):
                action(self.a.ctx(), self.b.agent)
        self.b.agent.refresh_from_db()
        self.assertTrue(self.b.agent.is_active)

    def test_supervision_is_not_enough(self) -> None:
        supervised = make_tenant("Org S", staff_role=Role.SUPERVISOR)
        with self.assertRaises(PermissionDenied):
            export_personal_data(supervised.ctx(), supervised.agent)


class XlsxBookTests(SimpleTestCase):
    """Costos, pieza 5: el Excel del control lleva dos hojas."""

    def test_book_with_several_sheets(self) -> None:
        data = to_xlsx_book([("Uno", ["a"], [[1]]), ("Dos & tres", ["b"], [["x"]])])
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            self.assertIsNone(book.testzip())
            workbook = book.read("xl/workbook.xml").decode()
            relations = book.read("xl/_rels/workbook.xml.rels").decode()
            types = book.read("[Content_Types].xml").decode()
            first = book.read("xl/worksheets/sheet1.xml").decode()
            second = book.read("xl/worksheets/sheet2.xml").decode()
        self.assertIn('<sheet name="Uno" sheetId="1" r:id="rId1"/>', workbook)
        self.assertIn('<sheet name="Dos &amp; tres" sheetId="2" r:id="rId2"/>', workbook)
        self.assertIn('Id="rId2"', relations)
        self.assertIn('Target="worksheets/sheet2.xml"', relations)
        self.assertIn('PartName="/xl/worksheets/sheet2.xml"', types)
        self.assertIn("<v>1</v>", first)
        self.assertIn(">x<", second)

    def test_single_sheet_keeps_its_layout(self) -> None:
        with zipfile.ZipFile(io.BytesIO(to_xlsx(["a"], [["b"]], sheet_name="Hoja"))) as book:
            self.assertEqual(
                sorted(book.namelist()),
                [
                    "[Content_Types].xml",
                    "_rels/.rels",
                    "xl/_rels/workbook.xml.rels",
                    "xl/workbook.xml",
                    "xl/worksheets/sheet1.xml",
                ],
            )
            workbook = book.read("xl/workbook.xml").decode()
        self.assertIn('<sheet name="Hoja" sheetId="1" r:id="rId1"/>', workbook)

    def test_a_book_needs_a_sheet(self) -> None:
        with self.assertRaises(ValueError):
            to_xlsx_book([])
