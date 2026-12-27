"""#182: otro correo con un `Message-ID` ya recibido va a la bandeja con una nota, y una persona
decide. El mismo correo, en otra cuenta o carpeta, sigue entrando una sola vez."""

from __future__ import annotations

import threading
import unittest
import unittest.mock as mock
from collections.abc import Callable
from datetime import date
from typing import Any

from django.db import IntegrityError, transaction
from django.test import TestCase, TransactionTestCase

from suno.core.models import (
    Communication,
    CommunicationFile,
    CommunicationResponse,
    MailAccount,
    MailMessage,
    MailRule,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files, mail_ingest
from suno.correspondence.classify import SHARED_ID
from suno.correspondence.common import REPEATED_ID
from suno.correspondence.mail_inbox import staged_from_message
from suno.correspondence.mail_sync import ingest_context, sync_account
from suno.correspondence.services import register_communication

from .factories import data, outbound, register
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import inbox_message, mail_world, make_account, with_mail_settings
from .mail_samples import eml
from .ms_factories import message, microsoft_world, with_microsoft_settings
from .test_mail_concurrency import race

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MARCH = date(2026, 3, 17)
FIXED = "<fijo@x>"
LATER = "Wed, 18 Mar 2026 09:00:00 -0500"


def first(**values: Any) -> bytes:
    return eml(message_id=FIXED, **values)


def second(**values: Any) -> bytes:
    """Otro correo del mismo remitente mal configurado."""
    fields = {"subject": "Acta de vecindad", "date_header": LATER, **values}
    return eml(message_id=FIXED, **fields)


@skip_without_db
class RepeatedIdCase(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.inbox = self.w.mailbox.folders["INBOX"]

    def sync(self) -> dict[str, int]:
        ctx = ingest_context(self.c.org.pk)
        return sync_account(
            ctx, self.w.account.pk, force=True, **self.w.run_kwargs()
        ).counts  # fmt: skip

    def sync_other(self, *mails: bytes) -> dict[str, int]:
        """La misma organización, otra cuenta con esos correos en Recibidos."""
        number = MailAccount.objects.count()
        account = make_account(self.c, address=f"c{number}@constructora.com",
                               username=f"c{number}@constructora.com")  # fmt: skip
        mailbox = FakeMailbox(username=account.username)
        for uid, raw in enumerate(mails, start=1):
            mailbox.folders["INBOX"].add(uid, raw, MARCH)
        return sync_account(
            ingest_context(self.c.org.pk), account.pk, force=True,
            connector=FakeNetwork(mailbox).connector, resolver=public_resolver(),
        ).counts  # fmt: skip

    def rule(self, **values: Any) -> MailRule:
        return MailRule.objects.create(**{
            "org": self.c.org, "name": "Interventoría", "priority": 1,
            "party_domain": "interventoria.com", "project": self.c.project,
            "type": self.c.informe, "action": "file", "created_by": self.c.admin, **values,
        })  # fmt: skip

    def repeated(self) -> MailMessage:
        return MailMessage.objects.get(repeat_number__gt=0)


class StoreTests(RepeatedIdCase):
    def test_another_mail_waits_in_the_inbox_with_a_note(self) -> None:
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH)
        self.assertEqual(self.sync(), {"inbox": 2})
        found = self.repeated()
        self.assertEqual(
            (found.subject, found.message_id, found.repeat_number, found.outcome),
            ("Acta de vecindad", FIXED, 1, "inbox"),
        )
        self.assertTrue(found.note.startswith(REPEATED_ID))
        self.assertEqual(MailMessage.objects.get(repeat_number=0).note, "")

    def test_sender_or_date_alone_make_it_another_mail(self) -> None:
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, first(sender="Luis <luis@interventoria.com>"), MARCH)
        self.inbox.add(3, first(date_header=LATER), MARCH)
        self.assertEqual(self.sync(), {"inbox": 3})
        numbers = MailMessage.objects.order_by("uid").values_list("repeat_number", flat=True)
        self.assertEqual(list(numbers), [0, 1, 2])

    def test_copies_of_either_mail_enter_once(self) -> None:
        """Se compara con todas las filas: la copia del segundo también es repetida."""
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH)
        route = b"Received: from mx2.constructora.com\r\n"
        self.inbox.add(3, route + second(), MARCH)
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(1, second(), MARCH)
        self.assertEqual(self.sync(), {"inbox": 2, "duplicate": 2})
        self.assertEqual(self.sync_other(route + second(), route + first()), {"duplicate": 2})
        # Un minuto de margen en la fecha.
        close = second(date_header="Wed, 18 Mar 2026 09:00:40 -0500")
        self.assertEqual(self.sync_other(close), {"duplicate": 1})
        self.assertEqual(MailMessage.objects.count(), 2)

    def test_a_filed_by_hand_mail_still_counts_as_the_same(self) -> None:
        """Límite conocido: de lo cargado a mano en C1 no se guarda con qué comparar."""
        token = files.sign_upload(self.w.ctx(), self.c.project, message_id=FIXED)
        register(self.c, data(self.c), token=token)
        self.inbox.add(1, second(), MARCH)
        self.assertEqual(self.sync(), {"duplicate": 1})
        self.assertFalse(MailMessage.objects.exists())

    def test_too_large_keeps_its_headers_and_the_note(self) -> None:
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH, size=26 * 1024 * 1024)
        self.assertEqual(self.sync(), {"inbox": 1, "too_large": 1})
        found = self.repeated()
        self.assertIsNone(found.blob)
        self.assertTrue(found.note.startswith(REPEATED_ID))
        self.assertEqual(self.sync_other(second()), {"duplicate": 1})

    def test_personal_mode_still_ignores_it_without_downloading(self) -> None:
        inbox_message(self.c, make_account(self.c, address="otra@constructora.com"),
                      message_id=FIXED)  # fmt: skip
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.inbox.add(1, second(sender="x@desconocido.co"), MARCH)
        self.assertEqual(self.sync(), {"ignored": 1})
        self.assertEqual(MailMessage.objects.count(), 1)
        self.assertFalse(any("BODY.PEEK[]" in c for c in self.w.mailbox.commands))

    def test_the_database_refuses_the_same_number_twice(self) -> None:
        inbox_message(self.c, self.w.account, message_id=FIXED)
        with self.assertRaises(IntegrityError), transaction.atomic():
            inbox_message(self.c, self.w.account, message_id=FIXED, subject="Otro")
        inbox_message(self.c, self.w.account, message_id=FIXED, subject="Otro", repeat_number=1)


class NeverFiledTests(RepeatedIdCase):
    def test_a_rule_does_not_file_it(self) -> None:
        self.rule()
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH)
        self.assertEqual(self.sync(), {"filed": 1, "inbox": 1})
        found = self.repeated()
        # La propuesta de la regla se conserva para quien lo revise.
        self.assertEqual(
            (found.reason, found.proposed_project_id, found.communication),
            ("rule", self.c.project.pk, None),
        )
        self.assertEqual(Communication.objects.count(), 1)

    def test_a_verified_thread_does_not_file_it(self) -> None:
        token = files.sign_upload(self.w.ctx(), self.c.project, message_id="<s1@x>")
        register(self.c, outbound(self.c), token=token)
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(in_reply_to="<s1@x>"), MARCH)
        self.assertEqual(self.sync(), {"inbox": 2})
        self.assertEqual(self.repeated().reason, "thread")
        self.assertEqual(Communication.objects.count(), 1)

    def test_a_reserved_number_is_not_completed(self) -> None:
        reserved = register(self.c, outbound(self.c))
        self.inbox.add(1, first(), MARCH)
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(1, second(sender="obra@constructora.com", to="ana@interventoria.com",
                           subject=f"{reserved.filing_number} Respuesta"), MARCH)  # fmt: skip
        self.assertEqual(self.sync(), {"inbox": 2})
        self.assertEqual(self.repeated().reason, "reserved_number")
        self.assertFalse(CommunicationFile.objects.filter(communication=reserved).exists())


class ReviewTests(RepeatedIdCase):
    """Desde la bandeja: radicar, descartar y a cuál de los dos responde un tercero."""

    def setUp(self) -> None:
        super().setUp()
        self.client.force_login(self.c.admin)
        self.root = f"/plataforma/proyectos/{self.c.project.pk}/correspondencia/"

    def file(self, found: MailMessage) -> Communication:
        ctx = self.w.ctx()
        staged = staged_from_message(found)
        token = files.sign_upload(
            ctx, self.c.project, staged.files, message_id=found.message_id,
            mail_message=str(found.pk),
        )  # fmt: skip
        return register_communication(ctx, self.c.project, data(self.c), token)

    def test_both_can_be_filed(self) -> None:
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH)
        self.sync()
        self.assertContains(
            self.client.get("/plataforma/correspondencia/por-clasificar/"), REPEATED_ID
        )
        one = self.file(MailMessage.objects.get(repeat_number=0))
        page = self.client.get(f"{self.root}nueva/?correo={self.repeated().pk}")
        self.assertContains(page, REPEATED_ID)
        self.assertContains(page, f"{one.filing_number} tiene el mismo identificador")
        self.assertNotContains(page, "Este correo ya está radicado")
        two = self.file(self.repeated())
        self.assertEqual({one.message_id, two.message_id}, {FIXED})
        self.assertEqual(MailMessage.objects.filter(outcome="filed").count(), 2)

    def test_it_can_be_discarded(self) -> None:
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH)
        self.sync()
        self.client.post(
            f"/plataforma/correspondencia/por-clasificar/{self.repeated().pk}/descartar/",
            {"reason": "Publicidad"},
        )
        self.assertEqual(self.repeated().outcome, "discarded")
        # Descartado también cuenta como visto.
        self.assertEqual(self.sync_other(second()), {"duplicate": 1})

    def test_a_reply_to_a_shared_id_is_not_linked(self) -> None:
        """Solo el primero está radicado, pero la respuesta puede ser al segundo."""
        self.inbox.add(1, first(), MARCH)
        self.inbox.add(2, second(), MARCH)
        self.sync()
        self.file(MailMessage.objects.get(repeat_number=0))
        sent = self.w.mailbox.folder("Enviados", flags=("\\Sent",))
        sent.add(1, eml(sender="obra@constructora.com", to="ana@interventoria.com",
                        subject="Re: Acta", message_id="<r@x>", in_reply_to=FIXED),
                 MARCH)  # fmt: skip
        self.assertEqual(self.sync(), {"inbox": 1})
        reply = MailMessage.objects.get(message_id="<r@x>")
        self.assertEqual((reply.note, reply.proposed_response_to), (SHARED_ID, None))
        self.assertFalse(CommunicationResponse.objects.exists())


@skip_without_db
class MicrosoftTests(TestCase):
    def setUp(self) -> None:
        with_microsoft_settings(self)
        self.w = microsoft_world()

    def test_another_mail_enters_once_and_its_copy_is_not_downloaded(self) -> None:
        self.w.ms.add(message(1, message_id=FIXED))
        self.w.ms.add(message(2, message_id=FIXED))
        self.w.ms.add(message(3, message_id=FIXED, subject="Correo 2"))
        self.assertEqual(self.w.sync().counts, {"inbox": 2, "duplicate": 1})
        found = MailMessage.objects.get(repeat_number=1)
        self.assertEqual(found.subject, "Correo 2")
        self.assertTrue(found.note.startswith(REPEATED_ID))
        self.assertEqual(len(self.w.ms.urls("$value")), 2)

    def test_personal_mode_still_ignores_it_without_downloading(self) -> None:
        other = make_account(self.w.corr, address="otra@constructora.com")
        inbox_message(self.w.corr, other, message_id=FIXED)
        MailAccount.objects.filter(pk=self.w.account.pk).update(mode="personal")
        self.w.ms.add(message(1, message_id=FIXED, sender="x@desconocido.co"))
        self.assertEqual(self.w.sync().counts, {"ignored": 1})
        self.assertEqual(self.w.ms.urls("$value"), [])
        self.assertEqual(MailMessage.objects.count(), 1)


@skip_without_db
class RepeatedRaceTests(TransactionTestCase):
    """Dos cuentas leen a la vez (⚑D5): las dos calculan el mismo número antes de guardar."""

    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.other = make_account(self.w.corr, address="gerencia@constructora.com",
                                  username="gerencia@constructora.com")  # fmt: skip
        self.mailbox = FakeMailbox(username=self.other.username)

    def race(self, mine: bytes, theirs: bytes) -> list[dict[str, int]]:
        self.w.mailbox.folders["INBOX"].add(1, mine, MARCH)
        self.mailbox.folders["INBOX"].add(1, theirs, MARCH)
        barrier = threading.Barrier(2)
        waited = threading.local()
        real = mail_ingest._store_once  # noqa: SLF001
        number = mail_ingest.repeat_number

        def compare(*args: Any, **kwargs: Any) -> int | None:
            found = number(*args, **kwargs)
            if getattr(waited, "storing", False):
                waited.storing = False  # solo el primer cálculo: el reintento no espera
                barrier.wait(timeout=20)
            return found

        def store(*args: Any) -> Any:
            waited.storing = True
            return real(*args)

        ctx = ingest_context(self.w.corr.org.pk)

        def read(account: Any, network: FakeNetwork) -> Callable[[], Any]:
            return lambda: sync_account(
                ctx, account.pk, force=True, connector=network.connector,
                resolver=public_resolver(),
            ).counts  # fmt: skip

        with (
            mock.patch.object(mail_ingest, "_store_once", side_effect=store),
            mock.patch.object(mail_ingest, "repeat_number", side_effect=compare),
        ):
            return race(
                read(self.w.account, self.w.network), read(self.other, FakeNetwork(self.mailbox))
            )

    def test_two_different_mails_both_enter(self) -> None:
        self.assertEqual(self.race(first(), second()), [{"inbox": 1}, {"inbox": 1}])
        numbers = MailMessage.objects.values_list("repeat_number", flat=True)
        self.assertEqual(sorted(numbers), [0, 1])

    def test_the_loser_is_not_filed_by_its_rule(self) -> None:
        corr = self.w.corr
        MailRule.objects.create(
            org=corr.org, name="Todo", priority=1, party_domain="interventoria.com",
            project=corr.project, type=corr.informe, action="file", created_by=corr.admin,
        )  # fmt: skip
        counts = self.race(first(), second())
        self.assertEqual(sorted(map(str, counts)), ["{'filed': 1}", "{'inbox': 1}"])
        self.assertEqual(Communication.objects.count(), 1)
        self.assertEqual(MailMessage.objects.get(outcome="inbox").repeat_number, 1)

    def test_two_copies_of_the_second_enter_once(self) -> None:
        third = make_account(self.w.corr, address="archivo@constructora.com")
        inbox_message(self.w.corr, third, message_id=FIXED)
        close = second(date_header="Wed, 18 Mar 2026 09:00:40 -0500")
        counts = self.race(second(), close)
        self.assertEqual(sorted(map(str, counts)), ["{'duplicate': 1}", "{'inbox': 1}"])
        self.assertEqual(MailMessage.objects.count(), 2)
