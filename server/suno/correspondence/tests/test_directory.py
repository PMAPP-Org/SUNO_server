"""Correspondencia C1, spec 1.1, 3.4 y 4: directorio de la organización."""

from __future__ import annotations

import unittest

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, CorrespondenceContact, CorrespondenceEntity
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.directory import (
    ContactData,
    EntityData,
    create_contact,
    create_entity,
    match_addresses,
    parse_domains,
    update_contact,
    update_entity,
)

from .factories import corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


class ParseDomainsTests(unittest.TestCase):
    def test_lowercase_without_at_and_without_repeats(self) -> None:
        self.assertEqual(
            parse_domains("@Cliente.gov.co, cliente.gov.co;\nOBRA.co"),
            ("cliente.gov.co", "obra.co"),
        )


@skip_without_db
class EntityTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_the_contributor_creates_entities_without_terms(self) -> None:
        ctx = self.w.ctx(self.w.contributor)
        entity = create_entity(ctx, EntityData(name="Alcaldía", role="authority",
                                               email_domains=("alcaldia.gov.co",)))  # fmt: skip
        self.assertEqual(entity.created_by_id, self.w.contributor.pk)
        self.assertTrue(
            AuditEvent.objects.filter(
                action=AuditAction.CORRESPONDENCE_ENTITY_CREATED,
                target=f"correspondence_entity:{entity.pk}",
            ).exists()
        )
        with self.assertRaises(CorrespondenceRejected) as caught:
            create_entity(ctx, EntityData(name="Otra", inbound_days=5, inbound_kind="calendar"))
        self.assertIn("Solo el Gestor", caught.exception.errors[0])

    def test_the_viewer_creates_nothing(self) -> None:
        with self.assertRaises(PermissionDenied):
            create_entity(self.w.ctx(self.w.viewer), EntityData(name="Nada"))

    def test_domains(self) -> None:
        ctx = self.w.ctx()
        cases = {
            "gmail.com": "es un correo público",
            "no_es_dominio": "no es un dominio válido",
            "interventoria.com": "ya es de Interventoría XYZ",
        }
        for domain, message in cases.items():
            with self.subTest(domain=domain), self.assertRaises(CorrespondenceRejected) as caught:
                create_entity(ctx, EntityData(name=f"E {domain}", email_domains=(domain,)))
            self.assertIn(message, " ".join(caught.exception.errors))

    def test_names_are_unique_ignoring_case(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            create_entity(self.w.ctx(), EntityData(name="  concretos sa "))

    def test_the_manager_sets_terms_and_deactivating_frees_the_domain(self) -> None:
        ctx = self.w.ctx()
        data = EntityData(
            name="Interventoría XYZ", role="supervisor", email_domains=("interventoria.com",),
            inbound_days=5, inbound_kind="calendar", outbound_days=3, outbound_kind="business",
        )  # fmt: skip
        entity = update_entity(ctx, self.w.supervisor.pk, data)
        self.assertEqual((entity.inbound_response_days, entity.inbound_day_kind), (5, "calendar"))
        self.assertEqual((entity.outbound_response_days, entity.outbound_day_kind), (3, "business"))
        event = AuditEvent.objects.get(action=AuditAction.CORRESPONDENCE_ENTITY_UPDATED)
        self.assertEqual(event.metadata["before"]["inbound"], [None, None])
        self.assertEqual(event.metadata["after"]["inbound"], [5, "calendar"])
        update_entity(ctx, entity.pk, EntityData(name="Interventoría XYZ", role="supervisor",
                                                 email_domains=("interventoria.com",),
                                                 is_active=False))  # fmt: skip
        create_entity(
            ctx, EntityData(name="Nueva interventoría", email_domains=("interventoria.com",))
        )

    def test_only_the_manager_edits(self) -> None:
        with self.assertRaises(PermissionDenied):
            update_entity(self.w.ctx(self.w.contributor), self.w.supplier.pk,
                          EntityData(name="Concretos SAS"))  # fmt: skip

    def test_terms_out_of_range(self) -> None:
        with self.assertRaises(CorrespondenceRejected):
            create_entity(
                self.w.ctx(), EntityData(name="X", outbound_days=121, outbound_kind="business")
            )


@skip_without_db
class ContactTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_create_normalizes_the_email(self) -> None:
        contact = create_contact(
            self.w.ctx(self.w.contributor),
            ContactData(entity_id=self.w.supplier.pk, name="Luis", email=" Luis@Concretos.CO "),
        )
        self.assertEqual(contact.email, "luis@concretos.co")

    def test_an_active_email_belongs_to_one_contact(self) -> None:
        data = ContactData(
            entity_id=self.w.supplier.pk, name="Otra Ana", email="ana@interventoria.com"
        )
        with self.assertRaises(CorrespondenceRejected):
            create_contact(self.w.ctx(), data)

    def test_not_in_an_inactive_entity(self) -> None:
        CorrespondenceEntity.objects.filter(pk=self.w.supplier.pk).update(is_active=False)
        with self.assertRaises(CorrespondenceRejected):
            create_contact(self.w.ctx(), ContactData(entity_id=self.w.supplier.pk, name="Luis"))

    def test_the_manager_moves_and_deactivates(self) -> None:
        data = ContactData(entity_id=self.w.supplier.pk, name="Ana Pérez",
                           email="ana@interventoria.com", is_active=False)  # fmt: skip
        update_contact(self.w.ctx(), self.w.ana.pk, data)
        ana = CorrespondenceContact.objects.get(pk=self.w.ana.pk)
        self.assertEqual((ana.entity_id, ana.is_active), (self.w.supplier.pk, False))
        with self.assertRaises(PermissionDenied):
            update_contact(self.w.ctx(self.w.contributor), self.w.ana.pk, data)


@skip_without_db
class MatchTests(TestCase):
    def test_exact_contact_then_domain(self) -> None:
        w = corr_world()
        found = match_addresses(
            w.ctx(), ["ANA@interventoria.com", "otro@interventoria.com", "x@gmail.com"]
        )
        self.assertEqual(found["ana@interventoria.com"].contact, w.ana)
        self.assertEqual(found["ana@interventoria.com"].entity, w.supervisor)
        self.assertIsNone(found["otro@interventoria.com"].contact)
        self.assertEqual(found["otro@interventoria.com"].entity, w.supervisor)
        self.assertIsNone(found["x@gmail.com"].entity)

    def test_inactive_ones_do_not_match(self) -> None:
        w = corr_world()
        CorrespondenceEntity.objects.filter(pk=w.supervisor.pk).update(is_active=False)
        found = match_addresses(w.ctx(), ["ana@interventoria.com"])
        self.assertIsNone(found["ana@interventoria.com"].entity)
