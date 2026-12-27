"""Correspondencia C4b, spec 2 y 4.2, 4.6 y 4.7: crear (también desde un oficio), editar,
reprogramar, responsable, cerrar sin entrega y anular."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date, timedelta
from typing import Any

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import TestCase
from django.utils import timezone

from suno.core.models import AuditEvent, Deliverable, DeliverableSeries, Project, Task
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.deliverables import (
    ALREADY_CREATED,
    DeliverableData,
    DeliverableEdit,
    assign_deliverable,
    create_deliverable,
    current_state,
    edit_of,
    release_deliverable,
    request_proposal,
    reschedule,
    take_deliverable,
    update_deliverable,
    void_deliverable,
    waive_deliverable,
)
from suno.correspondence.followup import set_project_settings
from suno.correspondence.services import EditConflict

from .deliverable_factories import item
from .factories import TODAY, corr_world, outbound, register
from .followup_factories import comm

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

DUE = date(2026, 4, 6)


class DeliverableCase(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()

    def data(self, **values: Any) -> DeliverableData:
        found: dict[str, Any] = {
            "title": "Informe mensual de avance", "direction": "OUT",
            "counterpart_entity_id": self.w.supervisor.pk, "due_on": DUE,
        }  # fmt: skip
        found.update(values)
        return DeliverableData(**found)

    def create(self, user: Any = None, **values: Any) -> Deliverable:
        return create_deliverable(self.w.ctx(user), self.w.project, self.data(**values))

    def rejected(self, action: Any) -> list[str]:
        with self.assertRaises(CorrespondenceRejected) as caught:
            action()
        return caught.exception.errors

    def task(self, project: Project | None = None, **values: Any) -> Task:
        fields: dict[str, Any] = {
            "org": self.w.org, "project": project or self.w.project,
            "uid": Task.objects.count() + 1,
            "outline_number": "1", "outline_level": 1, "sort_order": 1, "name": "Cimentación",
            "finish": date(2026, 4, 1),
        }  # fmt: skip
        fields.update(values)
        return Task.objects.create(**fields)


@skip_without_db
class CreateTests(DeliverableCase):
    def test_codes_are_consecutive_per_project(self) -> None:
        first, second = self.create(), self.create()
        other = create_deliverable(self.w.ctx(), self.w.other_project, self.data())
        self.assertEqual(
            [first.code, second.code, other.code], ["ENT-0001", "ENT-0002", "ENT-0001"]
        )
        self.assertEqual((first.origin, first.baseline_due_on, first.source_communication_id),
                         ("contract", DUE, None))  # fmt: skip
        event = AuditEvent.objects.get(target=f"deliverable:{first.pk}")
        self.assertEqual(
            (event.action, event.metadata["code"]), ("deliverable.created", "ENT-0001")
        )

    def test_a_rollback_gives_the_number_back(self) -> None:
        with (
            mock.patch("suno.correspondence.deliverables.audit.record", side_effect=RuntimeError),
            self.assertRaises(RuntimeError),
        ):
            self.create()
        self.assertEqual(self.create().code, "ENT-0001")

    def test_the_same_form_twice(self) -> None:
        ctx = self.w.ctx()
        create_deliverable(ctx, self.w.project, self.data(), nonce="n-1")
        errors = self.rejected(
            lambda: create_deliverable(ctx, self.w.project, self.data(), nonce="n-1")
        )
        self.assertEqual(errors, [ALREADY_CREATED])
        self.assertEqual(Deliverable.objects.count(), 1)

    def test_what_is_checked(self) -> None:
        errors = self.rejected(
            lambda: self.create(title=" ", counterpart_entity_id=None, due_on=None, direction="X")
        )
        self.assertEqual(len(errors), 4)
        self.assertIn(
            "revisa el año", self.rejected(lambda: self.create(due_on=date(2036, 3, 21)))[0]
        )
        self.w.supervisor.is_active = False
        self.w.supervisor.save()
        self.assertEqual(
            self.rejected(self.create), ["Elige una contraparte activa del directorio."]
        )

    def test_the_task_is_of_this_project_and_current(self) -> None:
        mine = self.task()
        found = self.create(task_id=mine.pk)
        self.assertEqual(found.task_id, mine.pk)
        other = self.task(project=self.w.other_project)
        self.assertEqual(
            self.rejected(lambda: self.create(task_id=other.pk)),
            ["La tarea debe ser del cronograma de esta obra."],
        )

    def test_who_can_create_and_choose_the_responsible(self) -> None:
        w = self.w
        with self.assertRaises(PermissionDenied):
            self.create(user=w.viewer)
        self.assertEqual(self.create(user=w.contributor, assignee_id=w.contributor.pk).assignee,
                         w.contributor)  # fmt: skip
        with self.assertRaises(PermissionDenied):
            self.create(user=w.contributor, assignee_id=w.viewer.pk)
        set_project_settings(w.ctx(), w.project, w.viewer.pk)
        self.assertEqual(
            self.create(user=w.contributor, assignee_id=w.viewer.pk).assignee, w.viewer
        )


@skip_without_db
class FromCommunicationTests(DeliverableCase):
    def test_from_an_inbound_request(self) -> None:
        w = self.w
        oficio = comm(w, date(2026, 3, 27), assignee=w.contributor, subject="Remitir cronograma")
        proposal = request_proposal(w.ctx(), w.project, oficio)
        self.assertEqual(
            proposal,
            {"title": "Remitir cronograma", "direction": "OUT", "counterpart": str(w.supervisor.pk),
             "due_on": date(2026, 3, 27), "assignee": str(w.contributor.pk)},
        )  # fmt: skip
        found = create_deliverable(
            w.ctx(), w.project, self.data(), source_communication_id=oficio.pk
        )
        self.assertEqual((found.origin, found.source_communication_id), ("request", oficio.pk))
        event = AuditEvent.objects.get(action="deliverable.created")
        self.assertEqual(event.metadata["communication"], str(oficio.pk))

    def test_from_an_outbound_request_we_wait_for_it(self) -> None:
        w = self.w
        sent = register(w, outbound(w, requires_response=True, response_due_on=date(2026, 4, 8)))
        proposal = request_proposal(w.ctx(), w.project, sent)
        self.assertEqual((proposal["direction"], proposal["counterpart"]),
                         ("IN", str(w.supervisor.pk)))  # fmt: skip

    def test_a_voided_or_foreign_communication(self) -> None:
        w = self.w
        voided = comm(w, TODAY, voided_at=timezone.now(), voided_by=w.admin,
                      void_reason="Radicada dos veces.")  # fmt: skip
        self.assertEqual(
            self.rejected(lambda: create_deliverable(
                w.ctx(), w.project, self.data(), source_communication_id=voided.pk
            )),
            ["La comunicación está anulada: no pide nada."],
        )  # fmt: skip
        foreign = comm(w, TODAY, project=w.other_project)
        with self.assertRaises(Http404):
            create_deliverable(w.ctx(), w.project, self.data(), source_communication_id=foreign.pk)


@skip_without_db
class UpdateTests(DeliverableCase):
    def edit(self, found: Deliverable, user: Any = None, **values: Any) -> Deliverable:
        shown = values.pop("shown", edit_of(found))
        data = DeliverableEdit(**{**edit_of(found).__dict__, **values})
        return update_deliverable(self.w.ctx(user), self.w.project, found.pk, data, shown=shown)

    def test_edits_and_marks_a_series_occurrence(self) -> None:
        series = DeliverableSeries.objects.create(
            org=self.w.org, project=self.w.project, title="Informe", direction="OUT",
            counterpart_entity=self.w.supervisor, frequency="monthly", day_of_month=6,
            start_on=DUE, count=1, created_by=self.w.admin,
        )  # fmt: skip
        found = item(self.w, DUE, series=series)
        saved = self.edit(found, user=self.w.contributor, title="Informe de marzo",
                          counterpart_entity_id=self.w.supplier.pk)  # fmt: skip
        self.assertEqual((saved.title, saved.counterpart_entity_id, saved.detached),
                         ("Informe de marzo", self.w.supplier.pk, True))  # fmt: skip
        event = AuditEvent.objects.get(action="deliverable.updated")
        self.assertEqual(event.metadata["changed"], ["title", "counterpart_entity_id"])

    def test_an_old_form_does_not_overwrite(self) -> None:
        found = item(self.w, DUE, description="Línea 1\nLínea 2")
        old = edit_of(found)
        self.edit(found, title="Cambio de otra persona")
        found.refresh_from_db()
        with self.assertRaises(EditConflict) as caught:
            self.edit(found, shown=old, contract_reference="Cláusula 7.3")
        self.assertIn("qué hay que entregar", caught.exception.errors[0])
        # El navegador manda los saltos de línea como \r\n: no es un cambio.
        crlf = DeliverableEdit(**{**old.__dict__, "title": found.title,
                                  "description": "Línea 1\r\nLínea 2"})  # fmt: skip
        self.assertEqual(self.edit(found, shown=crlf, contract_reference="7.3").contract_reference,
                         "7.3")  # fmt: skip

    def test_viewer_and_voided(self) -> None:
        found = item(self.w, DUE)
        with self.assertRaises(PermissionDenied):
            self.edit(found, user=self.w.viewer, title="x" * 20)
        Deliverable.objects.filter(pk=found.pk).update(
            voided_at=timezone.now(), voided_by=self.w.admin, void_reason="Creado dos veces."
        )
        self.assertEqual(self.rejected(lambda: self.edit(found, title="Otro título")),
                         ["Un entregable anulado no se edita."])  # fmt: skip


@skip_without_db
class RescheduleTests(DeliverableCase):
    def move(
        self, found: Deliverable, new: date, user: Any = None, shown: date | None = None
    ) -> Any:
        return reschedule(
            self.w.ctx(user), self.w.project, found.pk, new, "La interventoría amplió el plazo.",
            shown_due=shown or found.due_on,
        )  # fmt: skip

    def test_moves_the_date_and_keeps_the_first_one(self) -> None:
        found = item(self.w, date(2026, 3, 18))  # vencido
        saved = self.move(found, date(2026, 3, 27))
        self.assertEqual(
            (saved.due_on, saved.baseline_due_on), (date(2026, 3, 27), date(2026, 3, 18))
        )
        event = AuditEvent.objects.get(action="deliverable.rescheduled")
        self.assertEqual((event.metadata["before"], event.metadata["after"]),
                         ("2026-03-18", "2026-03-27"))  # fmt: skip
        # También se adelanta, pero no antes de hoy.
        self.assertEqual(self.move(saved, TODAY).due_on, TODAY)

    def test_rules(self) -> None:
        found = item(self.w, DUE)
        self.assertIn("ya vence", self.rejected(lambda: self.move(found, DUE))[0])
        self.assertIn(
            "anterior a hoy", self.rejected(lambda: self.move(found, TODAY - timedelta(days=1)))[0]
        )
        self.assertIn("10 años", self.rejected(lambda: self.move(found, date(2036, 4, 7)))[0])
        with self.assertRaises(EditConflict):
            self.move(found, date(2026, 4, 10), shown=date(2026, 4, 1))
        with self.assertRaises(PermissionDenied):
            self.move(found, date(2026, 4, 10), user=self.w.contributor)
        Deliverable.objects.filter(pk=found.pk).update(
            waived_at=timezone.now(), waived_by=self.w.admin, waived_reason="Ya no se pide."
        )
        self.assertIn(
            "pendiente o vencido", self.rejected(lambda: self.move(found, date(2026, 4, 10)))[0]
        )

    def test_the_contributor_reschedules_only_their_own(self) -> None:
        """Decisión del usuario del 2026-12-26: el responsable efectivo que es Colaborador en la
        obra reprograma los suyos, con motivo y auditoría; la fecha inicial no cambia."""
        w = self.w
        mine = item(w, DUE, assignee=w.contributor)
        saved = self.move(mine, date(2026, 4, 10), user=w.contributor)
        self.assertEqual((saved.due_on, saved.baseline_due_on), (date(2026, 4, 10), DUE))
        event = AuditEvent.objects.get(action="deliverable.rescheduled")
        self.assertEqual((event.actor_id, event.metadata["reason"]),
                         (w.contributor.pk, "La interventoría amplió el plazo."))  # fmt: skip
        # El de otro, no; y Consulta, aunque sea el responsable guardado, tampoco.
        theirs = item(w, DUE, assignee=w.admin)
        with self.assertRaises(PermissionDenied):
            self.move(theirs, date(2026, 4, 10), user=w.contributor)
        viewed = item(w, DUE, assignee=w.viewer)
        with self.assertRaises(PermissionDenied):
            self.move(viewed, date(2026, 4, 10), user=w.viewer)
        # Las demás acciones del Gestor siguen siendo solo suyas.
        with self.assertRaises(PermissionDenied):
            waive_deliverable(w.ctx(w.contributor), w.project, mine.pk, "Ya no se pide más.")
        with self.assertRaises(PermissionDenied):
            void_deliverable(w.ctx(w.contributor), w.project, mine.pk, "Se creó dos veces.")


@skip_without_db
class ResponsibleTests(DeliverableCase):
    def test_take_release_and_assign(self) -> None:
        w = self.w
        found = item(w, DUE)
        ctx = w.ctx(w.contributor)
        self.assertEqual(take_deliverable(ctx, w.project, found.pk).assignee, w.contributor)
        self.assertEqual(self.rejected(lambda: take_deliverable(w.ctx(), w.project, found.pk)),
                         [f"Ya lo tomó {w.contributor}."])  # fmt: skip
        self.assertIsNone(release_deliverable(ctx, w.project, found.pk).assignee)
        self.assertEqual(self.rejected(lambda: release_deliverable(ctx, w.project, found.pk)),
                         ["Ya estaba sin responsable."])  # fmt: skip
        with self.assertRaises(PermissionDenied):
            assign_deliverable(ctx, w.project, found.pk, w.viewer.pk)
        self.assertEqual(assign_deliverable(w.ctx(), w.project, found.pk, w.viewer.pk).assignee,
                         w.viewer)  # fmt: skip
        with self.assertRaises(PermissionDenied):
            take_deliverable(w.ctx(w.viewer), w.project, found.pk)
        self.assertEqual(AuditEvent.objects.filter(action="deliverable.assigned").count(), 3)


@skip_without_db
class CloseTests(DeliverableCase):
    REASON = "La interventoría ya no lo pide."

    def test_waive_only_an_open_one(self) -> None:
        w = self.w
        found = item(w, DUE)
        with self.assertRaises(PermissionDenied):
            waive_deliverable(w.ctx(w.contributor), w.project, found.pk, self.REASON)
        self.assertIn("al menos 10", self.rejected(
            lambda: waive_deliverable(w.ctx(), w.project, found.pk, "corto"))[0])  # fmt: skip
        saved = waive_deliverable(w.ctx(), w.project, found.pk, self.REASON)
        self.assertEqual(current_state(w.ctx(), saved, TODAY), "waived")
        self.assertIn("pendiente o vencido", self.rejected(
            lambda: waive_deliverable(w.ctx(), w.project, found.pk, self.REASON))[0])  # fmt: skip
        self.assertEqual(self.rejected(
            lambda: void_deliverable(w.ctx(), w.project, found.pk, self.REASON)),
            ["Un entregable cerrado sin entrega no se anula."])  # fmt: skip

    def test_void(self) -> None:
        w = self.w
        found = item(w, DUE)
        saved = void_deliverable(w.ctx(), w.project, found.pk, "Se creó dos veces.")
        self.assertEqual(current_state(w.ctx(), saved, TODAY), "void")
        self.assertEqual(self.rejected(
            lambda: void_deliverable(w.ctx(), w.project, found.pk, "Se creó dos veces.")),
            ["El entregable ya está anulado."])  # fmt: skip

    def test_another_project_or_organization_is_404(self) -> None:
        w = self.w
        found = item(w, DUE, project=w.other_project)
        with self.assertRaises(Http404):
            void_deliverable(w.ctx(), w.project, found.pk, self.REASON)
        other = corr_world("Ajena")
        with self.assertRaises(Http404):
            void_deliverable(other.ctx(), other.project, found.pk, self.REASON)
