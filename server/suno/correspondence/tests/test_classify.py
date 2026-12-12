"""Correspondencia C2, spec 3: la clasificación, pura (cada paso y su orden)."""

from __future__ import annotations

import uuid
from typing import Any

from django.test import SimpleTestCase

from suno.correspondence.classify import (
    ATTACH,
    FILE,
    IGNORE,
    INBOX,
    Index,
    MailContext,
    Party,
    ReservedRef,
    RuleSpec,
    ThreadRef,
    classify,
    filing_candidates,
    normalize,
)
from suno.correspondence.eml import Address, HeaderInfo

ACCOUNT = uuid.uuid4()
PROJECT, OTHER_PROJECT, DEFAULT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
OFICIO, INFORME = uuid.uuid4(), uuid.uuid4()
SUPERVISOR, SUPPLIER = uuid.uuid4(), uuid.uuid4()
ANA = uuid.uuid4()


def headers(**values: Any) -> HeaderInfo:
    fields: dict[str, Any] = {
        "sender": Address("Ana", "ana@interventoria.com"),
        "to": (Address("", "obra@constructora.com"),),
        "cc": (),
        "bcc": (),
        "subject": "Solicitud de información",
        "message_id": "<new@interventoria.com>",
        "in_reply_to": "",
        "references": (),
        "sent_at": None,
    }
    fields.update(values)
    return HeaderInfo(**fields)


def context(folder: str = "inbox", mode: str = "dedicated", default: Any = None) -> MailContext:
    return MailContext(account_id=ACCOUNT, mode=mode, folder=folder, default_project_id=default)


def ref(
    direction: str = "OUT", requires: bool = True, project: Any = PROJECT, **extra: Any
) -> ThreadRef:
    values: dict[str, Any] = {
        "communication_id": uuid.uuid4(),
        "project_id": project,
        "filing_number": "OB-1-S-2026-0001",
        "direction": direction,
        "requires_response": requires,
        "type_id": OFICIO,
        "counterpart_id": SUPERVISOR,
    }
    values.update(extra)
    return ThreadRef(**values)


def rule(**values: Any) -> RuleSpec:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "priority": 1,
        "account_id": None,
        "folder": "any",
        "party_email": "",
        "party_domain": "",
        "entity_id": None,
        "entity_emails": frozenset(),
        "entity_domains": frozenset(),
        "terms": (),
        "project_id": PROJECT,
        "type_id": INFORME,
        "requires_response": None,
        "action": "file",
    }
    fields.update(values)
    return RuleSpec(**fields)


KNOWN = {"ana@interventoria.com": Party(SUPERVISOR, ANA)}


class ThreadTests(SimpleTestCase):
    def test_in_reply_to_a_request_of_the_other_direction_files_a_linked_response(self) -> None:
        # Ana es contacto de la interventoría, la contraparte del hilo: remitente verificado.
        request = ref()
        index = Index(parties=KNOWN, threads={"<s1@c.co>": [request]})
        found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
        self.assertEqual((found.action, found.reason), (FILE, "thread"))
        self.assertEqual((found.project_id, found.type_id), (PROJECT, OFICIO))
        self.assertTrue(found.responds)
        self.assertIs(found.thread, request)
        self.assertEqual(found.entity_id, SUPERVISOR)

    def test_references_also_count(self) -> None:
        index = Index(threads={"<s0@c.co>": [ref()]})
        found = classify(headers(references=("<s0@c.co>", "<otra@c.co>")), context(), index)
        self.assertEqual(found.reason, "thread")

    def test_a_filing_number_in_the_subject(self) -> None:
        index = Index(numbers={"OB-1-S-2026-0001": [ref()]})
        found = classify(headers(subject="RE: Respuesta OB-1-S-2026-0001"), context(), index)
        self.assertEqual((found.reason, found.responds), ("thread", True))

    def test_same_direction_or_without_response_files_without_linking(self) -> None:
        for thread in (ref(direction="IN"), ref(requires=False)):
            with self.subTest(thread=thread):
                index = Index(parties=KNOWN, threads={"<s1@c.co>": [thread]})
                found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
                self.assertEqual((found.action, found.responds), (FILE, False))

    def test_without_a_directory_match_the_thread_counterpart_is_the_entity(self) -> None:
        index = Index(threads={"<s1@c.co>": [ref()]})
        found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
        self.assertEqual(found.entity_id, SUPERVISOR)

    def test_an_unverified_sender_goes_to_the_inbox_with_the_thread_proposal(self) -> None:
        """Regresión (revisión de C2): un `From` falso con el `In-Reply-To` o el radicado de un
        hilo se radicaba solo y cerraba la pendiente."""
        request = ref()
        for index in (
            Index(threads={"<s1@c.co>": [request]}),
            # Un contacto de otra entidad tampoco basta.
            Index(
                parties={"ana@interventoria.com": Party(SUPPLIER)}, threads={"<s1@c.co>": [request]}
            ),
        ):
            with self.subTest(index=index):
                found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
                self.assertEqual((found.action, found.reason), (INBOX, "thread"))
                self.assertEqual((found.project_id, found.type_id), (PROJECT, OFICIO))
                self.assertTrue(found.responds)
                self.assertIs(found.thread, request)
                self.assertIn("remitente", found.note)
        found = classify(
            headers(subject="RE: OB-1-S-2026-0001"),
            context(),
            Index(numbers={"OB-1-S-2026-0001": [request]}),
        )
        self.assertEqual(found.action, INBOX)

    def test_in_sent_a_recipient_of_the_counterpart_verifies(self) -> None:
        index = Index(parties=KNOWN, threads={"<e1@c.co>": [ref(direction="IN")]})
        sent = headers(
            sender=Address("", "obra@constructora.com"),
            to=(Address("", "ana@interventoria.com"),),
            in_reply_to="<e1@c.co>",
        )
        found = classify(sent, context("sent"), index)
        self.assertEqual((found.action, found.responds), (FILE, True))
        stranger = headers(
            sender=Address("", "obra@constructora.com"),
            to=(Address("", "x@otra.co"),),
            in_reply_to="<e1@c.co>",
        )
        self.assertEqual(classify(stranger, context("sent"), index).action, INBOX)

    def test_a_thread_in_two_projects_is_ambiguous(self) -> None:
        index = Index(threads={"<s1@c.co>": [ref(), ref(project=OTHER_PROJECT)]})
        found = classify(headers(in_reply_to="<s1@c.co>"), context(), index)
        self.assertEqual(found.action, INBOX)
        self.assertIn("varias obras", found.note)

    def test_an_ambiguous_thread_is_not_ignored_in_personal_mode(self) -> None:
        index = Index(threads={"<s1@c.co>": [ref(), ref(project=OTHER_PROJECT)]})
        found = classify(
            headers(sender=Address("", "x@desconocido.co"), in_reply_to="<s1@c.co>"),
            context(mode="personal"),
            index,
        )
        self.assertEqual(found.action, INBOX)


class ReservedTests(SimpleTestCase):
    def test_a_sent_mail_with_a_reserved_number_becomes_its_original(self) -> None:
        reserved = ReservedRef(uuid.uuid4(), PROJECT, "OB-1-S-2026-0007")
        index = Index(
            reserved={"OB-1-S-2026-0007": [reserved]},
            # El mismo radicado también es un "hilo" por asunto: el reservado va antes (⚑D15).
            numbers={"OB-1-S-2026-0007": [ref(filing_number="OB-1-S-2026-0007")]},
        )
        found = classify(headers(subject="OB-1-S-2026-0007 Entrega"), context("sent"), index)
        self.assertEqual((found.action, found.reason), (ATTACH, "reserved_number"))
        self.assertIs(found.reserved, reserved)

    def test_only_in_sent(self) -> None:
        reserved = ReservedRef(uuid.uuid4(), PROJECT, "OB-1-S-2026-0007")
        index = Index(reserved={"OB-1-S-2026-0007": [reserved]})
        found = classify(headers(subject="OB-1-S-2026-0007"), context("inbox"), index)
        self.assertNotEqual(found.action, ATTACH)

    def test_the_reserved_number_beats_every_thread(self) -> None:
        """Revisión de C2 (⚑D15 ampliado): en Enviados el radicado reservado gana también sobre
        el hilo por `In-Reply-To`/`References`."""
        reserved = ReservedRef(uuid.uuid4(), PROJECT, "OB-1-S-2026-0007")
        index = Index(
            parties=KNOWN,
            threads={"<s1@c.co>": [ref(direction="IN")]},
            reserved={"OB-1-S-2026-0007": [reserved]},
        )
        for thread in ({"in_reply_to": "<s1@c.co>"}, {"references": ("<s1@c.co>",)}):
            with self.subTest(thread=thread):
                found = classify(
                    headers(
                        subject="OB-1-S-2026-0007",
                        to=(Address("", "ana@interventoria.com"),),
                        **thread,
                    ),
                    context("sent"),
                    index,
                )
                self.assertEqual((found.action, found.reason), (ATTACH, "reserved_number"))


class RuleTests(SimpleTestCase):
    def check(self, spec: RuleSpec, head: HeaderInfo, folder: str = "inbox") -> bool:
        found = classify(head, context(folder), Index(rules=[spec]))
        return found.reason == "rule"

    def test_each_condition(self) -> None:
        self.assertTrue(self.check(rule(party_email="ana@interventoria.com"), headers()))
        self.assertFalse(self.check(rule(party_email="otra@interventoria.com"), headers()))
        self.assertTrue(self.check(rule(party_domain="interventoria.com"), headers()))
        self.assertFalse(self.check(rule(party_domain="concretos.co"), headers()))
        entity = rule(entity_id=SUPERVISOR, entity_domains=frozenset({"interventoria.com"}))
        self.assertTrue(self.check(entity, headers()))
        by_contact = rule(entity_id=SUPERVISOR, entity_emails=frozenset({"ana@gmail.com"}))
        self.assertTrue(self.check(by_contact, headers(sender=Address("", "ana@gmail.com"))))
        self.assertFalse(self.check(by_contact, headers()))

    def test_terms_without_accents_or_case(self) -> None:
        spec = rule(terms=(normalize("INFORMACIÓN"),))
        self.assertTrue(self.check(spec, headers(subject="solicitud de informacion")))
        self.assertFalse(self.check(spec, headers(subject="Cotización")))
        self.assertEqual(normalize("  Áéí  ÑU "), "aei nu")

    def test_conditions_combine_with_and(self) -> None:
        spec = rule(party_domain="interventoria.com", terms=("acta",))
        self.assertFalse(self.check(spec, headers()))
        self.assertTrue(self.check(spec, headers(subject="Acta de vecindad")))

    def test_in_sent_the_party_is_any_recipient(self) -> None:
        spec = rule(party_email="ana@interventoria.com")
        sent = headers(
            sender=Address("", "obra@constructora.com"),
            to=(Address("", "x@otra.co"),),
            cc=(Address("", "ana@interventoria.com"),),
        )
        self.assertTrue(self.check(spec, sent, "sent"))
        self.assertFalse(self.check(spec, headers(), "sent"))

    def test_folder_and_account(self) -> None:
        self.assertFalse(
            self.check(rule(party_domain="interventoria.com", folder="sent"), headers())
        )
        other = rule(party_domain="interventoria.com", account_id=uuid.uuid4())
        self.assertFalse(self.check(other, headers()))
        mine = rule(party_domain="interventoria.com", account_id=ACCOUNT)
        self.assertTrue(self.check(mine, headers()))

    def test_priority_and_actions(self) -> None:
        first = rule(
            priority=1, party_domain="interventoria.com", action="inbox", project_id=DEFAULT
        )
        second = rule(priority=2, party_domain="interventoria.com", action="file")
        found = classify(headers(), context(), Index(rules=[second, first]))
        self.assertEqual(
            (found.action, found.rule_id, found.project_id), (INBOX, first.id, DEFAULT)
        )
        found = classify(headers(), context(), Index(rules=[second]))
        self.assertEqual((found.action, found.type_id), (FILE, INFORME))

    def test_the_rule_requires_response_passes_through(self) -> None:
        spec = rule(party_domain="interventoria.com", requires_response=True)
        self.assertTrue(classify(headers(), context(), Index(rules=[spec])).requires_response)

    def test_a_thread_beats_a_rule(self) -> None:
        index = Index(
            parties=KNOWN,
            rules=[rule(party_domain="interventoria.com")],
            threads={"<s@c>": [ref()]},
        )
        self.assertEqual(classify(headers(in_reply_to="<s@c>"), context(), index).reason, "thread")


class FallbackTests(SimpleTestCase):
    def test_default_project_goes_to_the_inbox_with_it(self) -> None:
        found = classify(headers(), context(default=DEFAULT), Index(parties=KNOWN))
        self.assertEqual(
            (found.action, found.reason, found.project_id), (INBOX, "default_project", DEFAULT)
        )
        self.assertEqual(found.entity_id, SUPERVISOR)

    def test_nothing_goes_to_the_inbox_without_proposal(self) -> None:
        found = classify(headers(), context(), Index())
        self.assertEqual((found.action, found.reason, found.project_id), (INBOX, "none", None))

    def test_personal_mode_only_lets_the_directory_in(self) -> None:
        stranger = headers(sender=Address("", "x@desconocido.co"))
        self.assertEqual(classify(stranger, context(mode="personal"), Index()).action, IGNORE)
        self.assertEqual(
            classify(stranger, context(mode="personal", default=DEFAULT), Index()).action, IGNORE
        )
        known = classify(headers(), context(mode="personal"), Index(parties=KNOWN))
        self.assertEqual(known.action, INBOX)
        # En enviados, basta un destinatario del directorio.
        sent = headers(
            sender=Address("", "obra@constructora.com"), to=(Address("", "ana@interventoria.com"),)
        )
        self.assertEqual(
            classify(sent, context("sent", "personal"), Index(parties=KNOWN)).action, INBOX
        )
        ruled = Index(rules=[rule(party_domain="desconocido.co")])
        self.assertEqual(classify(stranger, context(mode="personal"), ruled).reason, "rule")


class CandidateTests(SimpleTestCase):
    def test_filing_numbers_in_a_subject(self) -> None:
        self.assertEqual(
            filing_candidates("RE: ref-ob-1-e-2026-0001 y PRY-S-2026-12345"),
            ("REF-OB-1-E-2026-0001", "OB-1-E-2026-0001", "1-E-2026-0001", "PRY-S-2026-12345"),
        )
        self.assertEqual(filing_candidates("Sin radicado 2026-0001"), ())
