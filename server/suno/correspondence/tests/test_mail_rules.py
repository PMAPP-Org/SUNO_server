"""Correspondencia C2, spec 1.4 y 6.2: reglas (crear, validar, reordenar, probar)."""

from __future__ import annotations

import unittest
from typing import Any

from django.core.exceptions import PermissionDenied
from django.test import TestCase

from suno.core.audit import AuditAction
from suno.core.models import AuditEvent, MailRule
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.mail_rules import (
    RuleData,
    create_rule,
    move_rule,
    rule_from_message,
    sample_matches,
    update_rule,
)

from .mail_factories import inbox_message, mail_world, with_mail_settings

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class RuleServiceTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.ctx = self.c.ctx()

    def data(self, **values: Any) -> RuleData:
        fields: dict[str, Any] = {
            "name": "Oficios de la interventoría",
            "project_id": self.c.project.pk,
            "type_id": self.c.oficio.pk,
            "action": "file",
            "party_domain": "Interventoria.com",
        }
        fields.update(values)
        return RuleData(**fields)

    def test_create_with_the_next_priority(self) -> None:
        first = create_rule(self.ctx, self.data())
        second = create_rule(self.ctx, self.data(name="Otra", subject_terms=(" acta ", "acta", "")))
        self.assertEqual((first.priority, second.priority), (1, 2))
        self.assertEqual(
            (first.party_domain, second.subject_terms), ("interventoria.com", ["acta"])
        )
        self.assertTrue(AuditEvent.objects.filter(action=AuditAction.MAIL_RULE_CREATED).exists())

    def test_validation(self) -> None:
        cases = [
            self.data(party_domain=""),  # sin condiciones
            self.data(name=""),
            self.data(party_email="no-es-correo"),
            self.data(party_domain="sin punto"),
            self.data(subject_terms=tuple(f"t{n}" for n in range(21))),
            self.data(action="otra"),
            # Regresión (revisión de C2): un término que `normalize` deja vacío (solo un acento).
            self.data(party_domain="", subject_terms=("\u0301",)),
            self.data(project_id=self.c.org.pk),
        ]
        for data in cases:
            with self.subTest(data=data), self.assertRaises(CorrespondenceRejected):
                create_rule(self.ctx, data)
        self.c.oficio.is_active = False
        self.c.oficio.save()
        with self.assertRaises(CorrespondenceRejected):
            create_rule(self.ctx, self.data())

    def test_move_swaps_priorities(self) -> None:
        first = create_rule(self.ctx, self.data(name="A"))
        second = create_rule(self.ctx, self.data(name="B"))
        third = create_rule(self.ctx, self.data(name="C"))
        move_rule(self.ctx, third.pk, up=True)
        names = list(MailRule.objects.order_by("priority").values_list("name", flat=True))
        self.assertEqual(names, ["A", "C", "B"])
        move_rule(self.ctx, first.pk, up=True)  # ya es la primera: no cambia
        move_rule(self.ctx, first.pk, up=False)
        names = list(MailRule.objects.order_by("priority").values_list("name", flat=True))
        self.assertEqual(names, ["C", "A", "B"])
        self.assertEqual(MailRule.objects.get(pk=second.pk).priority, 3)

    def test_update_and_permissions(self) -> None:
        rule = create_rule(self.ctx, self.data())
        updated = update_rule(self.ctx, rule.pk, self.data(is_active=False, action="inbox"))
        self.assertEqual((updated.is_active, updated.action), (False, "inbox"))
        with self.assertRaises(PermissionDenied):
            create_rule(self.c.ctx(self.c.contributor), self.data())

    def test_sample_against_the_last_inbox_messages(self) -> None:
        inbox_message(
            self.c, self.w.account, from_address="ana@interventoria.com", subject="Acta 1"
        )
        inbox_message(self.c, self.w.account, from_address="x@otra.co", subject="Acta 2")
        inbox_message(self.c, self.w.account, from_address="ana@interventoria.com",
                      subject="Acta 3", outcome="too_large")  # fmt: skip
        found = sample_matches(self.ctx, self.data())
        self.assertEqual([m.subject for m in found], ["Acta 1"])
        self.assertFalse(MailRule.objects.exists())
        by_terms = sample_matches(self.ctx, self.data(party_domain="", subject_terms=("ACTA",)))
        self.assertEqual(sorted(m.subject for m in by_terms), ["Acta 1", "Acta 2"])

    def test_rule_from_a_message(self) -> None:
        message = inbox_message(
            self.c, self.w.account, subject="RE: RV: Acta de vecindad",
            proposed_project=self.c.project, proposed_type=self.c.oficio,
        )  # fmt: skip
        initial = rule_from_message(message)
        self.assertEqual(
            (
                initial["party_email"],
                initial["subject_terms"],
                initial["project"],
                initial["folder"],
            ),
            ("ana@interventoria.com", "Acta de vecindad", str(self.c.project.pk), "inbox"),
        )
        sent = inbox_message(self.c, self.w.account, folder_role="sent",
                             to_addresses=["compras@proveedor.co"], subject="Pedido")  # fmt: skip
        self.assertEqual(rule_from_message(sent)["party_email"], "compras@proveedor.co")
