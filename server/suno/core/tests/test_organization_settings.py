"""Costos, pieza 7b: "Días de pago" de la organización (spec 1 y 3)."""

from __future__ import annotations

import unittest

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase

from suno.core.admin import OrganizationAdmin
from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, Organization
from suno.core.organization_services import set_payment_days
from suno.core.scoping import lock_organization
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.projects.tests.factories import make_field_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class PaymentDaysModelTests(TestCase):
    def test_thirty_by_default_and_at_most_180(self) -> None:
        world = make_field_world()
        self.assertEqual(world.org.payment_days, 30)
        Organization.objects.filter(pk=world.org.pk).update(payment_days=180)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Organization.objects.filter(pk=world.org.pk).update(payment_days=181)

    def test_lock_reads_only_the_organization_of_the_context(self) -> None:
        mine = make_field_world("Mía")
        make_field_world("Otra")
        with transaction.atomic():
            self.assertEqual(lock_organization(mine.ctx()).pk, mine.org.pk)

    def test_the_admin_does_not_edit_it(self) -> None:
        """⚑D4: solo cambia por la página "Organización", que deja auditoría."""
        self.assertIn("payment_days", OrganizationAdmin.readonly_fields)


#: ⚙ Configuración ▸ De la organización ▸ General (ADR-0057); la ruta vieja redirige.
URL = "/plataforma/configuracion/general/"
MENU = "/plataforma/configuracion/"


@skip_without_db
class PaymentDaysServiceTests(TestCase):
    def setUp(self) -> None:
        self.world = make_field_world()

    def days(self) -> int:
        return Organization.objects.get(pk=self.world.org.pk).payment_days

    def test_the_administration_changes_it_and_it_is_audited(self) -> None:
        set_payment_days(self.world.ctx(), 45)
        self.assertEqual(self.days(), 45)
        event = AuditEvent.objects.get(action=AuditAction.ORG_PAYMENT_DAYS_CHANGED)
        self.assertEqual(
            (event.target, event.metadata),
            (f"organization:{self.world.org.pk}", {"before": 30, "after": 45}),
        )

    def test_the_same_value_writes_nothing(self) -> None:
        set_payment_days(self.world.ctx(), 30)
        self.assertFalse(
            AuditEvent.objects.filter(action=AuditAction.ORG_PAYMENT_DAYS_CHANGED).exists()
        )

    def test_out_of_range(self) -> None:
        for value in (-1, 181):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                set_payment_days(self.world.ctx(), value)
        self.assertEqual(self.days(), 30)

    def test_the_supervision_cannot(self) -> None:
        with self.assertRaises(PermissionDenied):
            set_payment_days(self.world.ctx(self.world.supervisor), 10)

    def test_only_its_own_organization(self) -> None:
        other = make_field_world("Otra")
        set_payment_days(other.ctx(), 10)
        self.assertEqual(self.days(), 30)


@skip_without_db
class OrganizationPageTests(TestCase):
    def setUp(self) -> None:
        self.world = make_field_world()

    def test_the_administration_sees_and_saves(self) -> None:
        self.client.force_login(self.world.admin)
        response = self.client.get(URL)
        self.assertContains(response, "Días de pago")
        self.assertContains(response, 'value="30"')
        response = self.client.post(URL, {"payment_days": "60"})
        self.assertRedirects(response, URL, fetch_redirect_response=False)
        self.assertEqual(Organization.objects.get(pk=self.world.org.pk).payment_days, 60)

    def test_an_invalid_value_is_shown_and_not_saved(self) -> None:
        self.client.force_login(self.world.admin)
        response = self.client.post(URL, {"payment_days": "200"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("payment_days", response.context["form"].errors)
        self.assertEqual(Organization.objects.get(pk=self.world.org.pk).payment_days, 30)

    def test_the_link_and_the_page_only_for_the_administration(self) -> None:
        self.client.force_login(self.world.admin)
        self.assertContains(self.client.get("/plataforma/"), f'href="{MENU}"')
        self.assertContains(self.client.get(MENU), f'href="{URL}"')
        self.client.force_login(self.world.supervisor)
        self.assertNotContains(self.client.get("/plataforma/"), f'href="{MENU}"')
        self.assertEqual(self.client.get(MENU).status_code, 403)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL, {"payment_days": "5"}).status_code, 403)
