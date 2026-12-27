"""Correspondencia C1: regresiones de la revisión de código (una clase por hallazgo)."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from datetime import UTC, timedelta
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Communication, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import eml, services
from suno.correspondence.common import CorrespondenceRejected

from .factories import DUE, TODAY, corr_world, data, outbound, register

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class _World(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()
        self.ctx = self.w.ctx()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/"

    def edit(self, communication: Communication, **overrides: Any) -> Communication:
        return services.update_communication(
            self.ctx, self.w.project, communication.pk, data(self.w, **overrides)
        )


@skip_without_db
class UppercaseSchemeTests(_World):
    """Hallazgo 1: `HTTPS://` pasaba `URLValidator` y violaba el CHECK (500)."""

    def test_register_and_edit_lowercase_the_scheme(self) -> None:
        found = register(self.w, data(self.w, source_url="HTTPS://mail.example.com/m/1"))
        found.refresh_from_db()
        self.assertEqual(found.source_url, "https://mail.example.com/m/1")
        self.edit(found, source_url="  Https://mail.example.com/m/2 ")
        found.refresh_from_db()
        self.assertEqual(found.source_url, "https://mail.example.com/m/2")

    def test_other_schemes_are_still_rejected(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            register(self.w, data(self.w, source_url="HTTP://mail.example.com/m/1"))


def deep_eml(levels: int = 1200) -> bytes:
    """Un correo con `levels` multipart anidados (unos 80 KB)."""
    head = (
        "From: ana@interventoria.com\r\nDate: Tue, 17 Mar 2026 10:00:00 -0500\r\n"
        "Subject: hondo\r\nMIME-Version: 1.0\r\n"
    )
    parts = [head]
    for n in range(levels):
        parts.append(f'Content-Type: multipart/mixed; boundary="b{n}"\r\n\r\n--b{n}\r\n')
    parts.append("Content-Type: text/plain\r\n\r\nfin\r\n")
    for n in reversed(range(levels)):
        parts.append(f"--b{n}--\r\n")
    return "".join(parts).encode()


class DeepMimeTests(unittest.TestCase):
    """Hallazgo 2: el anidamiento MIME profundo lanzaba `RecursionError` (500)."""

    def test_parse_eml_rejects_it(self) -> None:
        with self.assertRaises(eml.EmlRejected) as caught:
            eml.parse_eml(deep_eml(), tz=UTC)
        self.assertEqual(str(caught.exception), eml.NOT_AN_EMAIL)


@skip_without_db
class DeepMimeViewTests(_World):
    def test_upload_and_late_original_explain_it(self) -> None:
        self.client.force_login(self.w.admin)
        page = self.client.post(
            self.root + "nueva/",
            {"accion": "subir", "archivo": SimpleUploadedFile("hondo.eml", deep_eml())},
        )
        self.assertContains(page, eml.NOT_AN_EMAIL)
        found = register(self.w)
        page = self.client.post(
            f"{self.root}{found.pk}/original/",
            {"archivo": SimpleUploadedFile("hondo.eml", deep_eml())},
            follow=True,
        )
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, eml.NOT_AN_EMAIL)
        self.assertFalse(CommunicationFile.objects.exists())


@skip_without_db
class UnsetResponseTests(_World):
    """Hallazgo 3: desmarcar "requiere respuesta" dejaba huérfanos los vínculos y el cierre."""

    def test_not_with_linked_answers(self) -> None:
        request = register(self.w)
        register(self.w, outbound(self.w, responds_to=(request.filing_number,)))
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.edit(request, requires_response=False, response_due_on=None)
        self.assertIn("Quita primero las respuestas ligadas.", caught.exception.errors)
        request.refresh_from_db()
        self.assertTrue(request.requires_response)

    def test_a_voided_answer_does_not_block(self) -> None:
        request = register(self.w)
        answer = register(self.w, outbound(self.w, responds_to=(request.filing_number,)))
        services.void_communication(self.ctx, self.w.project, answer.pk, "Radicada por error.")
        self.edit(request, requires_response=False, response_due_on=None)
        request.refresh_from_db()
        self.assertFalse(request.requires_response)

    def test_not_when_closed_without_response(self) -> None:
        request = register(self.w)
        services.close_without_response(
            self.ctx, self.w.project, request.pk, "La interventoría la retiró."
        )
        with self.assertRaises(CorrespondenceRejected) as caught:
            self.edit(request, requires_response=False, response_due_on=None)
        self.assertIn("La comunicación está cerrada sin respuesta.", caught.exception.errors)


@skip_without_db
class ExtremeDateTests(_World):
    """Hallazgo 4: recalcular con `received_on` 9999-12-31 daba 500 en `due_date`."""

    def test_recalculate_with_a_far_date(self) -> None:
        self.client.force_login(self.w.admin)
        blank = self.client.get(self.root + "nueva/?blanco=1").content.decode()
        token = blank.split('name="token" value="', 1)[1].split('"', 1)[0]
        values = {
            "accion": "recalcular", "token": token, "direction": "IN",
            "type": str(self.w.oficio.pk), "subject": "x", "document_date": "2026-03-20",
            "received_on": "9999-12-31", "sender_entity": str(self.w.supervisor.pk),
        }  # fmt: skip
        page = self.client.post(self.root + "nueva/", values)
        self.assertEqual(page.status_code, 200)
        self.assertFalse(Communication.objects.exists())


@skip_without_db
class RecipientAuditTests(_World):
    """Hallazgo 5: la auditoría de la edición no registraba el cambio de partes."""

    def changed(self) -> list[str]:
        event = AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_UPDATED).latest(
            "created_at"
        )
        return list(event.metadata["changed"])

    def test_recipients_in_changed(self) -> None:
        found = register(self.w, outbound(self.w))
        self.edit(found, **_outbound_values(self.w))
        self.assertNotIn("recipients", self.changed())
        self.edit(found, **_outbound_values(self.w, cc_entity_ids=(self.w.supplier.pk,)))
        self.assertIn("recipients", self.changed())
        self.edit(
            found,
            **_outbound_values(
                self.w, cc_entity_ids=(self.w.supplier.pk,), cc_contact_ids=(self.w.ana.pk,)
            ),
        )
        self.assertIn("recipients", self.changed())


def _outbound_values(world: Any, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "direction": "OUT", "type_id": world.informe.pk, "subject": "Respuesta",
        "requires_response": False, "response_due_on": None, "sender_entity_id": None,
        "sender_contact_id": None, "primary_recipient_id": world.supervisor.pk,
    }  # fmt: skip
    values.update(overrides)
    return values


@skip_without_db
class SpentTokenPurgeTests(_World):
    """Hallazgo 6: `CommunicationFormToken` no se limpiaba nunca."""

    def test_the_security_purge_removes_old_tokens(self) -> None:
        from django.utils import timezone

        from suno.core.models import CommunicationFormToken
        from suno.jobs import periodic, queue
        from suno.jobs.worker import Worker, WorkerSettings

        register(self.w)
        register(self.w)
        old, recent = CommunicationFormToken.objects.order_by("used_at")
        CommunicationFormToken.objects.filter(pk=old.pk).update(
            used_at=timezone.now() - timedelta(days=2)
        )
        other = corr_world("Otra")
        register(other)
        CommunicationFormToken.objects.filter(org=other.org).update(
            used_at=timezone.now() - timedelta(days=2)
        )
        job_id = queue.enqueue(org_id=self.w.org.pk, job_type=periodic.PURGE_SECURITY_LOGS)
        self.assertIsNotNone(job_id)
        Worker(WorkerSettings(worker_id="w", bootstrap_periodic=False)).run_once()
        left = set(CommunicationFormToken.objects.values_list("pk", flat=True))
        self.assertNotIn(old.pk, left)
        self.assertIn(recent.pk, left)
        self.assertEqual(CommunicationFormToken.objects.filter(org=other.org).count(), 1)


@skip_without_db
class ValidationTests(_World):
    """Hallazgo 7: prefijo con guion en un extremo, fecha del documento futura y plazo de la
    obra para un tipo inactivo."""

    def test_prefix_without_edge_hyphens(self) -> None:
        from suno.correspondence.catalog import PREFIX_PATTERN, set_prefix

        for value in ("-OB", "OB-", "-", "O-"):
            with self.subTest(value=value):
                self.assertIsNone(PREFIX_PATTERN.match(value))
        for value in ("O", "OB-1", "A1B2"):
            with self.subTest(value=value):
                self.assertIsNotNone(PREFIX_PATTERN.match(value))
        with self.assertRaises(CorrespondenceRejected):
            set_prefix(self.ctx, self.w.project, "OB-")

    def test_document_date_not_in_the_future(self) -> None:
        with self.assertRaises(CorrespondenceRejected) as caught:
            register(self.w, data(self.w, document_date=TODAY + timedelta(days=1)))
        self.assertIn("La fecha del documento no puede ser futura.", caught.exception.errors)
        found = register(self.w)
        with self.assertRaises(CorrespondenceRejected):
            self.edit(found, document_date=TODAY + timedelta(days=1))

    def test_project_term_rejects_an_inactive_type(self) -> None:
        from suno.correspondence.catalog import set_project_term

        self.w.informe.is_active = False
        self.w.informe.save(update_fields=["is_active"])
        with self.assertRaises(CorrespondenceRejected):
            set_project_term(
                self.ctx, self.w.project, self.w.informe.pk,
                requires_response=True, days=5, kind="business",
            )  # fmt: skip


@skip_without_db
class ExplicitRequiresTests(_World):
    """Hallazgo 8: en el formulario en blanco, la casilla que el usuario cambió antes de la
    primera propuesta no se sobrescribe al radicar."""

    def post(self, **overrides: Any) -> Any:
        blank = self.client.get(self.root + "nueva/?blanco=1").content.decode()
        token = blank.split('name="token" value="', 1)[1].split('"', 1)[0]
        values: dict[str, Any] = {
            "accion": "radicar", "token": token, "direction": "IN",
            "type": str(self.w.informe.pk), "subject": "Informe", "document_date": "2026-03-20",
            "received_on": "2026-03-20", "sender_entity": str(self.w.supervisor.pk),
        }  # fmt: skip
        values.update(overrides)
        return self.client.post(self.root + "nueva/", values)

    def test_an_explicit_check_on_an_informative_type_is_kept(self) -> None:
        self.client.force_login(self.w.admin)
        response = self.post(requires_response="on", response_due_on="2026-04-08")
        found = Communication.objects.get()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(found.requires_response)
        self.assertEqual(found.response_due_on, DUE)

    def test_the_untouched_box_still_takes_the_proposal(self) -> None:
        """⚑D11 sigue igual: sin propuesta previa, lo que el usuario no tocó toma la propuesta y
        se muestra antes de radicar."""
        self.client.force_login(self.w.admin)
        page = self.post(type=str(self.w.oficio.pk))
        self.assertFalse(Communication.objects.exists())
        self.assertContains(page, 'name="response_due_on" value="2026-04-08"', html=False)

    def test_unchecking_after_an_error_is_respected(self) -> None:
        """Marcada, el formulario vuelve con un error (sin propuesta todavía) y el usuario la
        desmarca: el siguiente "Radicar" no la vuelve a marcar."""
        self.client.force_login(self.w.admin)
        page = self.post(type=str(self.w.oficio.pk), subject="", requires_response="on")
        body = page.content.decode()
        self.assertIn('name="proposed_requires" value="1"', body)
        token = body.split('name="token" value="', 1)[1].split('"', 1)[0]
        values = {
            "accion": "radicar", "token": token, "direction": "IN",
            "type": str(self.w.oficio.pk), "subject": "Oficio", "document_date": "2026-03-20",
            "received_on": "2026-03-20", "sender_entity": str(self.w.supervisor.pk),
            "proposed_requires": "1", "proposed_due": "",
        }  # fmt: skip
        response = self.client.post(self.root + "nueva/", values)
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Communication.objects.get().requires_response)
