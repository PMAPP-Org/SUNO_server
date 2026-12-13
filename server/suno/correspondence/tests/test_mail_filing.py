"""Correspondencia C2, spec 3 y 7 "Radicación automática": por hilo (con la respuesta ligada que
cierra la pendiente), por regla, radicado reservado, fallas de validación a la bandeja,
auditoría con `source = mail` y plazo según C1."""

from __future__ import annotations

import unittest
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import (
    AuditEvent,
    Communication,
    CommunicationFile,
    CommunicationResponse,
    MailMessage,
    MailRule,
)
from suno.core.scoping import mail_ingest_user
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.deadlines import due_date
from suno.correspondence.mail_sync import ingest_context, sync_account
from suno.correspondence.services import current_state

from .factories import TODAY, data, outbound, register
from .mail_factories import mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)


@skip_without_db
class FilingTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.inbox = self.w.mailbox.folders["INBOX"]

    def run_sync(self) -> Any:
        ctx = ingest_context(self.c.org.pk)
        return sync_account(ctx, self.w.account.pk, force=True, **self.w.run_kwargs())

    def rule(self, **values: Any) -> MailRule:
        fields: dict[str, Any] = {
            "org": self.c.org,
            "name": "Regla",
            "priority": MailRule.objects.filter(org=self.c.org).count() + 1,
            "project": self.c.project,
            "type": self.c.informe,
            "action": "file",
            "created_by": self.c.admin,
        }
        fields.update(values)
        return MailRule.objects.create(**fields)

    def test_a_reply_to_our_request_is_filed_linked_and_closes_it(self) -> None:
        token = files.sign_upload(self.c.ctx(), self.c.project, message_id="<s1@constructora.com>")
        request = register(
            self.c,
            outbound(self.c, type_id=self.c.oficio.pk, requires_response=True,
                     received_on=date(2026, 3, 16), document_date=date(2026, 3, 16),
                     response_due_on=date(2026, 4, 8)),
            token=token,
        )  # fmt: skip
        self.inbox.add(1, eml(in_reply_to="<s1@constructora.com>", message_id="<r1@x>"), MARCH)
        self.assertEqual(self.run_sync().counts, {"filed": 1})
        message = MailMessage.objects.get()
        reply = message.communication
        self.assertIsNotNone(reply)
        assert reply is not None
        self.assertEqual((message.outcome, message.reason), ("filed", "thread"))
        self.assertEqual(
            (reply.direction, reply.project_id, reply.type_id),
            ("IN", self.c.project.pk, self.c.oficio.pk),
        )
        self.assertEqual(
            (reply.sender_entity_id, reply.sender_contact_id), (self.c.supervisor.pk, self.c.ana.pk)
        )
        self.assertEqual(reply.message_id, "<r1@x>")
        self.assertEqual((reply.received_on, reply.document_date), (MARCH, MARCH))
        # El plazo de C1: el oficio pide respuesta en 10 días hábiles.
        self.assertEqual(reply.response_due_on, due_date(MARCH, 10, "business"))
        self.assertTrue(
            CommunicationResponse.objects.filter(request=request, response=reply).exists()
        )
        self.assertEqual(current_state(self.c.ctx(), request, TODAY), "answered_on_time")
        self.assertEqual(reply.registered_by, mail_ingest_user(self.c.org.pk))
        self.assertEqual(
            sorted(
                CommunicationFile.objects.filter(communication=reply).values_list("role", flat=True)
            ),
            ["attachment", "original"],
        )
        event = AuditEvent.objects.get(
            action=AuditAction.COMMUNICATION_REGISTERED, target=f"communication:{reply.pk}"
        )
        self.assertEqual(event.metadata["source"], "mail")
        self.assertEqual((event.metadata["reason"], event.metadata["folder"]), ("thread", "inbox"))
        # Regresión (revisión de C2): el evento dice qué correo de la ingesta se radicó.
        self.assertEqual(event.metadata["mail_message"], str(message.pk))
        self.assertEqual(event.actor, mail_ingest_user(self.c.org.pk))

    def test_an_unverified_reply_waits_in_the_inbox_and_links_when_filed(self) -> None:
        """Regresión (revisión de C2): un `From` falso con el `In-Reply-To` de nuestra solicitud
        se radicaba solo y la cerraba. Ahora espera en la bandeja con la propuesta del hilo y, al
        radicarlo desde allí, la respuesta queda ligada."""
        from suno.correspondence.mail_inbox import staged_from_message
        from suno.correspondence.services import register_communication

        token = files.sign_upload(self.c.ctx(), self.c.project, message_id="<s1@constructora.com>")
        request = register(
            self.c,
            outbound(self.c, type_id=self.c.oficio.pk, requires_response=True,
                     received_on=date(2026, 3, 16), document_date=date(2026, 3, 16),
                     response_due_on=date(2026, 4, 8)),
            token=token,
        )  # fmt: skip
        self.inbox.add(
            1,
            eml(sender="Ana <ana@interventoria-falsa.com>", in_reply_to="<s1@constructora.com>",
                message_id="<r1@x>"),
            MARCH,
        )  # fmt: skip
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual((message.outcome, message.reason), ("inbox", "thread"))
        self.assertEqual(
            (message.proposed_project_id, message.proposed_type_id, message.proposed_entity_id),
            (self.c.project.pk, self.c.oficio.pk, self.c.supervisor.pk),
        )
        self.assertEqual(message.proposed_response_to_id, request.pk)
        self.assertIn("remitente", message.note)
        self.assertFalse(CommunicationResponse.objects.exists())
        # El formulario de C1 llega con "Responde a" prellenado.
        self.client.force_login(self.c.admin)
        page = self.client.get(
            f"/plataforma/proyectos/{self.c.project.pk}/correspondencia/nueva/?correo={message.pk}"
        )
        self.assertContains(page, f'value="{request.filing_number}"')
        ctx = self.c.ctx()
        staged = staged_from_message(message)
        reply = register_communication(
            ctx, self.c.project,
            data(self.c, received_on=MARCH, document_date=MARCH, requires_response=False,
                 response_due_on=None, responds_to=(request.filing_number,)),
            files.sign_upload(ctx, self.c.project, staged.files, message_id=message.message_id,
                              mail_message=str(message.pk)),
        )  # fmt: skip
        self.assertTrue(
            CommunicationResponse.objects.filter(request=request, response=reply).exists()
        )

    def test_a_rule_files_by_itself(self) -> None:
        rule = self.rule(party_domain="interventoria.com", subject_terms=["informe"])
        self.inbox.add(1, eml(subject="Informe semanal"), MARCH)
        self.assertEqual(self.run_sync().counts, {"filed": 1})
        message = MailMessage.objects.get()
        communication = message.communication
        assert communication is not None
        self.assertEqual((message.reason, message.rule_id), ("rule", rule.pk))
        self.assertEqual(
            (communication.type_id, communication.requires_response), (self.c.informe.pk, False)
        )
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_REGISTERED)
        self.assertEqual(event.metadata["rule"], str(rule.pk))

    def test_the_rule_can_require_a_response(self) -> None:
        self.rule(party_domain="interventoria.com", type=self.c.oficio, requires_response=True)
        self.inbox.add(1, eml(), MARCH)
        self.run_sync()
        communication = Communication.objects.get()
        self.assertEqual(communication.response_due_on, due_date(MARCH, 10, "business"))

    def test_a_rule_that_sends_to_the_inbox(self) -> None:
        self.rule(party_domain="interventoria.com", action="inbox", type=self.c.oficio)
        self.inbox.add(1, eml(), MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual(
            (
                message.reason,
                message.proposed_project_id,
                message.proposed_type_id,
                message.proposed_entity_id,
            ),
            ("rule", self.c.project.pk, self.c.oficio.pk, self.c.supervisor.pk),
        )
        self.assertFalse(Communication.objects.exists())

    def test_a_validation_failure_goes_to_the_inbox_with_the_reason(self) -> None:
        self.rule(party_domain="desconocido.co")
        self.inbox.add(1, eml(sender="x@desconocido.co"), MARCH)
        self.assertEqual(self.run_sync().counts, {"inbox": 1})
        message = MailMessage.objects.get()
        self.assertEqual((message.outcome, message.reason), ("inbox", "rule"))
        self.assertIn("remitente", message.note)
        self.assertFalse(Communication.objects.exists())
        self.assertFalse(
            AuditEvent.objects.filter(action=AuditAction.COMMUNICATION_REGISTERED).exists()
        )

    def test_an_inactive_type_goes_to_the_inbox(self) -> None:
        self.rule(party_domain="interventoria.com")
        self.c.informe.is_active = False
        self.c.informe.save()
        self.inbox.add(1, eml(), MARCH)
        self.run_sync()
        self.assertIn("tipo", MailMessage.objects.get().note)

    def test_a_date_in_the_future_is_filed_today(self) -> None:
        self.rule(party_domain="interventoria.com")
        self.inbox.add(1, eml(date_header="Mon, 30 Mar 2026 10:00:00 -0500"), MARCH)
        self.run_sync()
        self.assertEqual(Communication.objects.get().received_on, TODAY)

    def test_a_sent_mail_with_a_reserved_number_becomes_its_original(self) -> None:
        reserved = register(self.c, outbound(self.c))
        self.assertFalse(CommunicationFile.objects.filter(communication=reserved).exists())
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(
            1,
            eml(sender="obra@constructora.com", to="ana@interventoria.com",
                subject=f"{reserved.filing_number} Entrega del informe"),
            MARCH,
        )  # fmt: skip
        self.assertEqual(self.run_sync().counts, {"filed": 1})
        message = MailMessage.objects.get()
        self.assertEqual(
            (message.reason, message.communication_id), ("reserved_number", reserved.pk)
        )
        self.assertEqual(Communication.objects.count(), 1)
        roles = CommunicationFile.objects.filter(communication=reserved).values_list(
            "role", flat=True
        )
        self.assertEqual(sorted(roles), ["attachment", "original"])
        event = AuditEvent.objects.get(action=AuditAction.COMMUNICATION_ORIGINAL_ADDED)
        self.assertEqual(
            (event.metadata["source"], event.metadata["reason"]), ("mail", "reserved_number")
        )

    def test_a_sent_reply_is_an_outbound_response(self) -> None:
        token = files.sign_upload(
            self.c.ctx(), self.c.project, message_id="<in1@interventoria.com>"
        )
        request = register(self.c, data(self.c), token=token)
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(
            1,
            eml(sender="obra@constructora.com", to="Ana <ana@interventoria.com>",
                in_reply_to="<in1@interventoria.com>", message_id="<out1@constructora.com>"),
            MARCH,
        )  # fmt: skip
        self.run_sync()
        reply = Communication.objects.exclude(pk=request.pk).get()
        self.assertEqual((reply.direction, reply.sender_entity_id), ("OUT", None))
        self.assertTrue(
            CommunicationResponse.objects.filter(request=request, response=reply).exists()
        )
