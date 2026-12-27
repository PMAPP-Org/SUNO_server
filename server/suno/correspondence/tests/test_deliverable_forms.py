"""Correspondencia C4b: los formularios piden lo mínimo y traducen a los datos de los
servicios."""

from __future__ import annotations

import unittest
import uuid
from datetime import date
from typing import Any

from django.test import TestCase

from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.deliverable_forms import (
    DeliverableEditForm,
    DeliverableForm,
    FulfilForm,
    SeriesForm,
)

from .deliverable_factories import item
from .factories import corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class FormTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()
        self.choices: dict[str, Any] = {
            "entities": [self.w.supervisor, self.w.supplier],
            "types": [self.w.oficio],
            "tasks": [],
            "assignees": [self.w.admin],
        }

    def test_three_fields_are_enough(self) -> None:
        form = DeliverableForm(
            {"nonce": "n", "title": "Informe", "counterpart": str(self.w.supervisor.pk),
             "due_on": "2026-04-06", "direction": "OUT"},
            **self.choices,
        )  # fmt: skip
        self.assertTrue(form.is_valid(), form.errors)
        data = form.to_data()
        self.assertEqual((data.title, data.due_on, data.assignee_id, data.task_id),
                         ("Informe", date(2026, 4, 6), None, None))  # fmt: skip
        self.assertFalse(form.opens_more())
        required = {name for name, field in form.fields.items() if field.required}
        self.assertEqual(required, {"title", "counterpart", "due_on", "direction"})

    def test_more_options_open_when_they_have_something(self) -> None:
        form = DeliverableForm(
            {"title": "Informe", "counterpart": str(self.w.supervisor.pk), "due_on": "2026-04-06",
             "direction": "OUT", "contract_reference": "Cláusula 7.3"},
            **self.choices,
        )  # fmt: skip
        self.assertTrue(form.is_valid())
        self.assertTrue(form.opens_more())

    def test_the_edit_form_keeps_what_it_showed(self) -> None:
        found = item(self.w, date(2026, 4, 6), description="a\nb")
        initial = DeliverableEditForm.initial_for(found)
        self.assertEqual(initial["shown_title"], found.title)
        sent = {**initial, "title": "Nuevo", "description": "a\r\nb"}
        form = DeliverableEditForm(sent, **self.choices)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.to_edit().title, "Nuevo")
        self.assertEqual(form.shown().title, found.title)
        self.assertEqual(form.shown().counterpart_entity_id, self.w.supervisor.pk)
        self.assertNotIn("due_on", form.fields)  # la fecha se reprograma (Gestor)

    def test_a_series_in_five_fields(self) -> None:
        form = SeriesForm(
            {"nonce": "n", "title": "Informe mensual", "counterpart": str(self.w.supervisor.pk),
             "direction": "OUT", "interval": "1", "frequency": "monthly",
             "start_on": "2027-01-05", "end_on": "2027-12-31", "adjust": "next"},
            **self.choices,
        )  # fmt: skip
        self.assertTrue(form.is_valid(), form.errors)
        data = form.to_data()
        self.assertEqual((data.frequency, data.count, data.last_day, data.adjust),
                         ("monthly", None, False, "next"))  # fmt: skip
        self.assertFalse(form.opens_more())
        self.assertNotIn("shown_version", form.fields)
        self.assertNotIn("nonce", SeriesForm(editing=True, **self.choices).fields)

    def test_fulfil_only_offers_the_options(self) -> None:
        mine = item(self.w, date(2026, 4, 6), title="Informe de marzo")
        form = FulfilForm({"entregable": str(uuid.uuid4())}, options=[mine])
        self.assertFalse(form.is_valid())
        self.assertIn("Informe de marzo", form.fields["entregable"].choices[1][1])
        self.assertTrue(FulfilForm({"entregable": str(mine.pk)}, options=[mine]).is_valid())
