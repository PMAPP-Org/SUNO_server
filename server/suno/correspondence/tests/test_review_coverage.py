"""Correspondencia C1: pruebas que pidió la revisión de código (IDOR entre organizaciones y
obras, bordes de la equivalencia del estado en SQL y en Python)."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from datetime import date
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.test import TestCase, override_settings

from suno.core.models import Communication, CommunicationResponse, ProjectCommunicationTerm
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files, services, states
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.queries import with_state

from .factories import PDF, TODAY, corr_world, data, outbound, register, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class _Base(TestCase):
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


@skip_without_db
class CrossOrganizationTests(_Base):
    """Ids de tipo, entidad o contacto de otra organización no entran."""

    def setUp(self) -> None:
        super().setUp()
        self.other = corr_world("Otra")

    def cases(self) -> dict[str, dict[str, Any]]:
        o = self.other
        return {
            "tipo": {"type_id": o.oficio.pk},
            "entidad remitente": {"sender_entity_id": o.supervisor.pk, "sender_contact_id": None},
            "contacto remitente": {"sender_contact_id": o.ana.pk},
            "entidad destinataria": {"to_entity_ids": (o.supplier.pk,)},
            "entidad con copia": {"cc_entity_ids": (o.supervisor.pk,)},
            "contacto destinatario": {"to_contact_ids": (o.ana.pk,)},
            "contacto con copia": {"cc_contact_ids": (o.ana.pk,)},
        }

    def test_register(self) -> None:
        for label, overrides in self.cases().items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                register(self.w, data(self.w, **overrides))
        self.assertFalse(Communication.objects.filter(org=self.w.org).exists())

    def test_update(self) -> None:
        found = register(self.w)
        for label, overrides in self.cases().items():
            with self.subTest(label), self.assertRaises(CorrespondenceRejected):
                services.update_communication(
                    self.ctx, self.w.project, found.pk, data(self.w, **overrides)
                )
        found.refresh_from_db()
        self.assertEqual(found.type_id, self.w.oficio.pk)
        self.assertEqual(found.sender_entity_id, self.w.supervisor.pk)

    def test_a_project_term_for_a_type_of_another_organization(self) -> None:
        self.client.force_login(self.w.admin)
        prefix = str(self.other.oficio.pk)
        response = self.client.post(
            f"/plataforma/proyectos/{self.w.project.pk}/configuracion/correspondencia/",
            {"accion": "plazo", "fila": prefix, f"{prefix}-type_id": prefix,
             f"{prefix}-requires_response": "on", f"{prefix}-days": "5",
             f"{prefix}-kind": "calendar"},
        )  # fmt: skip
        self.assertEqual(response.status_code, 404)
        self.assertFalse(ProjectCommunicationTerm.objects.exists())


@skip_without_db
class CrossProjectTests(_Base):
    """Una comunicación o un vínculo de la obra B no se alcanza por las URL de la obra A."""

    def setUp(self) -> None:
        super().setUp()
        w = self.w
        staged = files.stage_original(SimpleUploadedFile("c.eml", sample_eml()), "c.eml")
        token = files.sign_upload(self.ctx, w.other_project, staged.files)
        self.theirs = register(w, project=w.other_project, token=token)
        answer = register(
            w, outbound(w, responds_to=(self.theirs.filing_number,)), project=w.other_project
        )
        self.their_link = CommunicationResponse.objects.get(response=answer)
        self.ours = register(w)
        self.root = f"/plataforma/proyectos/{w.project.pk}/correspondencia/"
        self.client.force_login(w.admin)

    def test_unlink_with_a_link_of_another_project(self) -> None:
        with self.assertRaises(Http404):
            services.unlink_response(self.ctx, self.w.project, self.their_link.pk)
        response = self.client.post(f"{self.root}{self.ours.pk}/desligar/{self.their_link.pk}/")
        self.assertEqual(response.status_code, 404)
        self.assertTrue(CommunicationResponse.objects.filter(pk=self.their_link.pk).exists())

    def test_their_communication_by_our_urls(self) -> None:
        base = f"{self.root}{self.theirs.pk}/"
        original = self.theirs.files.get(role="original")
        for url in (base, base + "editar/", f"{base}soportes/{original.pk}/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        posts: dict[str, dict[str, Any]] = {
            "editar/": {"subject": "x"},
            "ligar/": {"filing_number": self.ours.filing_number},
            "cerrar/": {"cierre-reason": "Ya no aplica la solicitud."},
            "anular/": {"anulacion-reason": "Radicada por error."},
            "original/": {"archivo": SimpleUploadedFile("o.pdf", PDF)},
        }
        for path, values in posts.items():
            with self.subTest(path=path):
                self.assertEqual(self.client.post(base + path, values).status_code, 404)
        self.theirs.refresh_from_db()
        self.assertIsNone(self.theirs.voided_at)
        self.assertIsNone(self.theirs.closed_without_response_at)


@skip_without_db
class StateEdgeTests(_Base):
    """Bordes de la equivalencia del estado en SQL (`with_state`) y en Python."""

    def both(self, communication: Communication) -> str:
        python = services.current_state(
            self.ctx, Communication.objects.get(pk=communication.pk), TODAY
        )
        sql = with_state(self.ctx, Communication.objects.filter(pk=communication.pk), TODAY)
        self.assertEqual(sql.get().state, python)
        return python

    def request(self, received: date, due: date) -> Communication:
        found: Communication = register(
            self.w, data(self.w, received_on=received, document_date=received, response_due_on=due)
        )
        return found

    def answer(self, request: Communication, received: date) -> Communication:
        found: Communication = register(
            self.w, outbound(self.w, received_on=received, document_date=received)
        )
        services.link_response(self.ctx, self.w.project, request.pk, found.filing_number)
        return found

    def test_an_answer_on_the_due_date_is_on_time(self) -> None:
        request = self.request(date(2026, 3, 2), date(2026, 3, 10))
        self.answer(request, date(2026, 3, 10))
        self.assertEqual(self.both(request), states.ANSWERED_ON_TIME)

    def test_due_today_is_pending(self) -> None:
        self.assertEqual(self.both(self.request(date(2026, 3, 2), TODAY)), states.PENDING)

    def test_a_voided_first_answer_and_a_later_one(self) -> None:
        request = self.request(date(2026, 3, 2), date(2026, 3, 16))
        first = self.answer(request, date(2026, 3, 10))
        self.assertEqual(self.both(request), states.ANSWERED_ON_TIME)
        services.void_communication(self.ctx, self.w.project, first.pk, "Radicada por error.")
        self.answer(request, date(2026, 3, 18))
        self.assertEqual(self.both(request), states.ANSWERED_LATE)

    def test_closed_then_a_late_answer(self) -> None:
        request = self.request(date(2026, 3, 2), date(2026, 3, 5))
        services.close_without_response(
            self.ctx, self.w.project, request.pk, "La interventoría la retiró."
        )
        self.assertEqual(self.both(request), states.CLOSED)
        self.answer(request, date(2026, 3, 10))
        self.assertEqual(self.both(request), states.ANSWERED_LATE)

    def test_an_answer_older_than_the_request(self) -> None:
        request = self.request(date(2026, 3, 10), date(2026, 3, 20))
        self.answer(request, date(2026, 3, 2))
        self.assertEqual(self.both(request), states.ANSWERED_ON_TIME)
