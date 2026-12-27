"""`GET /v1/projects/tasks`: las tareas que el agente puede vincular a un registro."""

from __future__ import annotations

import unittest
from typing import Any
from unittest import mock

from django.test import TestCase

from suno.authn.tests.factories import login
from suno.budgets.tests.factories import apply_rows, make_budget
from suno.budgets.tests.samples import V1_ROWS, V2_ROWS
from suno.core.models import AppUser, FormTemplate, TaskResponsible
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.forms.services import publish_version
from suno.projects import field_tasks
from suno.projects.importer import apply_import, stage_import

from .factories import make_field_world
from .samples import v2

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

URL = "/v1/projects/tasks"


@skip_without_db
class FieldTasksApiTests(TestCase):
    def setUp(self) -> None:
        self.world = make_field_world()
        token = login(self.client, username=self.world.agent.username).json()["tokens"]
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {token['access_token']}"}

    def get(self, **params: str) -> dict[str, Any]:
        response = self.client.get(URL, params, **self.auth)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def names(self, body: dict[str, Any]) -> list[str]:
        return [item["name"] for item in body["items"]]

    def test_requires_authentication(self) -> None:
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_without_responsibilities_the_list_is_empty(self) -> None:
        body = self.get()
        self.assertEqual((body["changed"], body["items"]), (True, []))
        self.assertEqual(len(body["version"]), 64)

    def test_branch_lists_current_detail_tasks_with_last_validated_pct(self) -> None:
        w = self.world
        w.responsible(1)
        w.approve(w.record(3, "40", hours=1))
        w.record(3, "70", hours=2)  # sin validar
        body = self.get()
        self.assertEqual(
            [(i["wbs"], i["name"], i["last_validated_pct"]) for i in body["items"]],
            [("1.1", "Localización", None), ("1.2", "Descapote", 40.0)],
        )
        item = body["items"][1]
        self.assertEqual(item["id"], str(w.task(3).pk))
        self.assertEqual(item["project_id"], str(w.project.pk))
        self.assertEqual(item["project_name"], w.project.name)
        self.assertEqual(item["outline_number"], "1.2")

    def test_same_version_answers_unchanged(self) -> None:
        self.world.responsible(1)
        version = self.get()["version"]
        body = self.get(version=version)
        self.assertEqual((body["changed"], body["items"], body["version"]), (False, [], version))

    def test_reimport_retire_and_rename_change_the_list(self) -> None:
        w = self.world
        w.responsible(4)
        before = self.get()
        self.assertEqual(self.names(before), ["Columnas", "Fin de obra"])
        ctx = w.ctx()
        apply_import(ctx, stage_import(ctx, w.project, file_name="v2.xml", data=v2()).pk)
        after = self.get(version=before["version"])
        self.assertTrue(after["changed"])
        self.assertEqual(self.names(after), ["Vigas", "Fin de obra"])

    def test_a_validation_changes_the_version(self) -> None:
        w = self.world
        w.responsible(1)
        record = w.record(3, "40", hours=1)
        before = self.get()["version"]
        w.approve(record)
        self.assertTrue(self.get(version=before)["changed"])

    def test_removing_the_responsibility_empties_the_list(self) -> None:
        self.world.responsible(1)
        self.assertEqual(len(self.get()["items"]), 2)
        TaskResponsible.objects.all().delete()
        self.assertEqual(self.get()["items"], [])

    def test_another_organization_s_tasks_never_appear(self) -> None:
        other = make_field_world("Otra")
        other.responsible(1)
        self.world.responsible(5)
        self.assertEqual(self.names(self.get()), ["Columnas"])

    def test_project_items_travel_with_the_list(self) -> None:
        w = self.world
        w.responsible(3)
        budget = make_budget(w.project, w.admin)
        apply_rows(w.ctx(), budget, V1_ROWS)
        body = self.get()
        self.assertEqual(len(body["project_items"]), 1)
        catalog = body["project_items"][0]
        self.assertEqual(catalog["project_id"], str(w.project.pk))
        self.assertEqual([i["code"] for i in catalog["items"]], ["1.1", "1.2", "2.1", "2.2", "2.4"])
        unchanged = self.get(version=body["version"])
        self.assertEqual((unchanged["changed"], unchanged["project_items"]), (False, []))
        apply_rows(w.ctx(), budget, V2_ROWS)
        self.assertTrue(self.get(version=body["version"])["changed"])

    def as_user(self, user: AppUser) -> None:
        token = login(self.client, username=user.username).json()["tokens"]
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {token['access_token']}"}

    def test_visible_projects_travel_without_responsibilities(self) -> None:
        w = self.world
        make_field_world("Otra")
        w.project.description = "Vía de acceso"
        w.project.code = "ON-1"
        w.project.save()
        self.as_user(w.supervisor)
        body = self.get()
        self.assertEqual(body["items"], [])
        self.assertEqual(
            body["projects"],
            [
                {
                    "id": str(w.project.pk),
                    "name": w.project.name,
                    "code": "ON-1",
                    "description": "Vía de acceso",
                }
            ],
        )
        unchanged = self.get(version=body["version"])
        self.assertEqual((unchanged["changed"], unchanged["projects"]), (False, []))
        w.project.description = "Otra descripción"
        w.project.save()
        self.assertTrue(self.get(version=body["version"])["changed"])

    def test_an_agent_only_sees_the_projects_of_their_scope(self) -> None:
        self.assertEqual(self.get()["projects"], [])
        self.world.responsible(1)
        self.assertEqual([p["id"] for p in self.get()["projects"]], [str(self.world.project.pk)])

    def test_without_tasks_there_is_no_catalog(self) -> None:
        self.assertEqual(self.get()["project_items"], [])

    def publish(self, template: FormTemplate, dsl: str) -> None:
        if dsl == "suno/form@2":
            fields = [{"key": "p", "type": "lookup", "label": {"es": "P"}, "source": "project"}]
        else:
            fields = [{"key": "p", "type": "text", "label": {"es": "P"}}]
        publish_version(
            self.world.ctx(),
            template_id=template.pk,
            definition={"dsl": dsl, "fields": fields},
            name=template.name,
        )

    def test_forms_with_project_lists_bring_every_visible_budget(self) -> None:
        w = self.world
        apply_rows(w.ctx(), make_budget(w.project, w.admin), V1_ROWS)
        self.as_user(w.admin)
        self.assertEqual(self.get()["project_items"], [])
        template = FormTemplate.objects.create(org=w.org, name="Obra")
        self.publish(template, "suno/form@2")
        catalog = self.get()["project_items"][0]
        self.assertEqual([c["code"] for c in catalog["chapters"]], ["1", "2"])
        self.assertEqual(catalog["items"][0]["chapter_id"], catalog["chapters"][0]["item_id"])
        self.assertEqual(catalog["items"][0]["unit_price"], 1500)
        self.assertIsNotNone(catalog["items"][0]["quantity"])

        # Una `@2` reemplazada por una `@1` ya no amplía el catálogo.
        self.publish(template, "suno/form@1")
        self.assertEqual(self.get()["project_items"], [])

    def test_who_does_not_see_budgets_gets_no_figures_nor_other_projects(self) -> None:
        w = self.world
        apply_rows(w.ctx(), make_budget(w.project, w.admin), V1_ROWS)
        self.publish(FormTemplate.objects.create(org=w.org, name="Obra"), "suno/form@2")
        # Quien ve el proyecto pero no los presupuestos no recibe el de proyectos sin
        # tareas a cargo (aquí, un supervisor al que se le quitan los presupuestos).
        self.as_user(w.supervisor)
        self.assertEqual(len(self.get()["project_items"]), 1)
        with mock.patch.object(field_tasks, "sees_budgets", return_value=False):
            body = self.get()
        self.assertEqual(body["project_items"], [])
        self.assertIn(str(w.project.pk), [p["id"] for p in body["projects"]])

        # El agente de campo no ve presupuestos: sin tareas, nada.
        self.as_user(w.agent)
        self.assertEqual(self.get()["project_items"], [])

        # Con tareas, el de su proyecto, para elegir el ítem, pero sin cifras.
        w.responsible(1)
        catalog = self.get()["project_items"][0]
        self.assertEqual([c["code"] for c in catalog["chapters"]], ["1", "2"])
        self.assertTrue(catalog["items"])
        self.assertEqual(
            {(i["quantity"], i["unit_price"]) for i in catalog["items"]}, {(None, None)}
        )
