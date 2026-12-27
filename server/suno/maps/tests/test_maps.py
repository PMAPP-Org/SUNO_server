"""Página "Mapa y capas": capas GeoJSON, formularios con geometría y permisos."""

from __future__ import annotations

import json
import tempfile
import unittest
import uuid
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from suno.authn.tests.factories import make_org, make_user
from suno.budgets.tests.factories import apply_rows, make_budget
from suno.budgets.tests.samples import V1_ROWS
from suno.core.context import Principal, resolve_request_context
from suno.core.models import (
    AuditEvent,
    Device,
    FormTemplate,
    FormTemplateVersion,
    Project,
    Record,
    RecordReview,
    ReferenceLayer,
    Role,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.forms.services import publish_version
from suno.maps.form_layers import InvalidForm, parse_fields

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

HOME = "/plataforma/mapa/"
POINTS: dict[str, Any] = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"nombre": "Pozo"},
            "geometry": {"type": "Point", "coordinates": [-74.075, 4.605]},
        }
    ],
}
LINE = {"type": "LineString", "coordinates": [[-74.1, 4.6], [-74.0, 4.7]]}


class ParseFieldsTests(SimpleTestCase):
    def test_malformed_payloads_are_rejected(self) -> None:
        for raw in ("{", "{}", "[1]", "[" * 100_000, json.dumps([{}] * 101)):
            with self.subTest(raw=raw[:10]), self.assertRaises(InvalidForm):
                parse_fields(raw)


@skip_without_db
class MapPageTests(TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.org = make_org("Org A")
        self.admin = make_user(self.org, username="admin-a", role=Role.ADMIN)
        self.agent = make_user(self.org, username="agente")
        self.foreign = make_user(make_org("Org B"), username="admin-b", role=Role.ADMIN)
        self.client.force_login(self.admin)

    def upload(self, data: Any = POINTS, filename: str = "Pozos.geojson") -> Any:
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        return self.client.post(HOME + "capas/", {"file": SimpleUploadedFile(filename, body)})

    def save(self, path: str = "nuevo/", **data: Any) -> Any:
        fields = data.pop("fields", [{"label": "Estado", "type": "text"}])
        return self.client.post(
            HOME + "formularios/" + path,
            {"name": "Señales", "geometry": "line", "fields": json.dumps(fields), **data},
        )

    def latest(self) -> FormTemplateVersion:
        return FormTemplateVersion.objects.order_by("-version_number")[0]

    def add_record(self, version: FormTemplateVersion, **values: Any) -> Record:
        device = Device.objects.create(
            id=uuid.uuid4(),
            org=self.org,
            owner=self.agent,
            platform="android",
            app_version="0.3.0",
        )
        return Record.objects.create(
            id=uuid.uuid4(),
            org=self.org,
            template_version=version,
            device=device,
            created_by=self.agent,
            captured_at=timezone.now(),
            change_seq=1000,
            **values,
        )

    # --- página ------------------------------------------------------------

    def test_the_page_sends_only_the_origin_to_openstreetmap(self) -> None:
        response = self.client.get(HOME)
        self.assertContains(response, "Mapa y capas")
        self.assertEqual(response["Referrer-Policy"], "strict-origin-when-cross-origin")
        self.assertContains(self.client.get("/plataforma/"), 'href="/plataforma/mapa/"')

    def test_the_create_buttons_preselect_what_is_drawn(self) -> None:
        response = self.client.get(HOME + "formularios/nuevo/?geometry=polygon")
        self.assertContains(response, '<option value="polygon" selected>')

    def test_anonymous_goes_to_login(self) -> None:
        self.client.logout()
        self.assertEqual(self.client.get(HOME).status_code, 302)

    def test_a_field_agent_sees_but_does_not_manage(self) -> None:
        self.upload()
        self.save()
        self.client.force_login(self.agent)
        page = self.client.get(HOME)
        self.assertContains(page, "Señales")
        for action in ("Crear capa", "Retirar", "Cargar un archivo", "Editar formulario"):
            self.assertNotContains(page, action)
        layer, version = ReferenceLayer.objects.get(), self.latest()
        self.assertEqual(self.upload().status_code, 403)
        self.assertEqual(self.save().status_code, 403)
        self.assertEqual(self.save(f"{version.template_id}/").status_code, 403)
        self.assertEqual(self.client.post(f"{HOME}capas/{layer.pk}/retirar/").status_code, 403)
        self.assertEqual(ReferenceLayer.objects.filter(deleted_at=None).count(), 1)

    # --- capas GeoJSON -----------------------------------------------------

    def test_upload_view_and_retire(self) -> None:
        self.assertRedirects(self.upload(), HOME)
        layer = ReferenceLayer.objects.get()
        self.assertEqual(layer.name, "Pozos")
        data = f"{HOME}capas/{layer.pk}/datos/"
        response = self.client.get(data)
        self.assertEqual(response.json(), POINTS)
        cached = self.client.get(data, headers={"If-None-Match": response["ETag"]})
        self.assertEqual(cached.status_code, 304)
        self.client.post(f"{HOME}capas/{layer.pk}/retirar/")
        self.assertEqual(self.client.get(data).status_code, 404)

    def test_bad_files_are_explained_and_not_saved(self) -> None:
        for data, filename, text in (
            (b"x", "capa.gpkg", "tiene que ser GeoJSON"),
            (b"{roto", "capa.geojson", "No se pudo cargar la capa"),
        ):
            with self.subTest(filename=filename):
                self.assertContains(self.upload(data, filename), text, status_code=422)
        with override_settings(LAYER_MAX_BYTES=5):
            self.assertContains(self.upload(), "El archivo supera", status_code=422)
        self.assertFalse(ReferenceLayer.objects.exists())

    def test_other_organizations_get_404(self) -> None:
        self.upload()
        self.save()
        layer, version = ReferenceLayer.objects.get(), self.latest()
        self.client.force_login(self.foreign)
        for path in (
            f"capas/{layer.pk}/datos/",
            f"formularios/{version.template_id}/datos/",
            f"formularios/{version.template_id}/",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(HOME + path).status_code, 404)
        self.assertEqual(self.client.post(f"{HOME}capas/{layer.pk}/retirar/").status_code, 404)

    # --- formularios -------------------------------------------------------

    def test_create_a_layer_with_its_form(self) -> None:
        fields = [
            {"label": "Estado", "type": "single_choice", "options": ["Bueno", "Malo", " "]},
            {"label": "¿Estado?", "type": "text", "required": True},
        ]
        self.assertRedirects(self.save(fields=fields), HOME)
        version = self.latest()
        self.assertEqual(version.name, "Señales")
        self.assertIsNotNone(version.published_at)
        drawn, state, note = version.definition["fields"]
        self.assertEqual((drawn["type"], drawn["required"]), ("line", True))
        self.assertEqual(state["options"][1], {"value": "malo", "label": {"es": "Malo"}})
        self.assertEqual((note["key"], note["required"]), ("estado_2", True))
        self.assertTrue(AuditEvent.objects.filter(metadata__source="map").exists())

    def test_invalid_forms_keep_what_was_typed(self) -> None:
        cases: list[tuple[dict[str, Any], str]] = [
            ({"geometry": ""}, "puntos, líneas o polígonos"),
            ({"name": " "}, "nombre de la capa"),
            ({"fields": [{"label": "Mi pregunta", "type": "eval"}]}, "Mi pregunta"),
            ({"fields": [{"label": "Mi lista", "type": "single_choice"}]}, "al menos una opción"),
        ]
        for data, text in cases:
            with self.subTest(text=text):
                self.assertContains(self.save(**data), text, status_code=422)
        self.assertFalse(FormTemplate.objects.exists())

    def test_editing_publishes_another_version_and_keeps_keys(self) -> None:
        self.save(fields=[{"label": "Estado", "type": "single_choice", "options": ["Bueno"]}])
        first = self.latest()
        path = f"{first.template_id}/"
        self.assertContains(self.client.get(HOME + "formularios/" + path), "No cambia después")
        same = {"key": "estado", "label": "Estado", "type": "single_choice", "options": ["Bueno"]}
        self.save(path, base_version=1, fields=[same])
        self.assertEqual(FormTemplateVersion.objects.count(), 1)

        changed = {**same, "label": "Estado actual", "options": ["Malo", "Bueno"]}
        self.save(path, base_version=1, fields=[changed], geometry="polygon", name="Vial")
        second = self.latest()
        self.assertEqual((second.version_number, second.name), (2, "Vial"))
        drawn, state = second.definition["fields"]
        self.assertEqual(drawn["type"], "line")
        self.assertEqual((state["key"], state["label"]["es"]), ("estado", "Estado actual"))
        self.assertEqual([o["value"] for o in state["options"]], ["malo", "bueno"])
        first.refresh_from_db()
        self.assertEqual(first.definition["fields"][1]["label"]["es"], "Estado")

        stale = self.save(path, base_version=1, fields=[same])
        self.assertContains(stale, "Otra persona cambió", status_code=422)
        self.assertEqual(FormTemplateVersion.objects.count(), 2)

    def test_what_the_editor_cannot_edit_is_preserved(self) -> None:
        ctx = resolve_request_context(Principal(user_id=self.admin.pk, org_id=self.org.pk))
        template = FormTemplate.objects.create(org=self.org, name="XLS")
        label = {"es": "P"}
        original = publish_version(
            ctx,
            template_id=template.pk,
            name="XLS",
            definition={
                "fields": [
                    {"key": "hay", "type": "boolean", "label": label},
                    {"key": "sitio", "type": "location", "label": label},
                    {
                        "key": "alto",
                        "type": "number",
                        "label": label,
                        "max": 9,
                        "visible_if": {"op": "eq", "field": "hay", "value": True},
                    },
                    {"key": "firma", "type": "signature", "label": label},
                ]
            },
        )
        fields = [
            {"key": "hay", "type": "boolean", "label": "P"},
            {"key": "alto", "type": "text", "label": "Altura"},
            {"key": "firma", "type": "signature", "label": "P"},
        ]
        self.save(f"{template.pk}/", base_version=1, name="XLS", fields=fields)
        expected = json.loads(json.dumps(original.definition))
        expected["fields"][2]["label"] = {"es": "Altura"}
        self.assertEqual(self.latest().definition, expected)

        broken = self.save(f"{template.pk}/", base_version=2, name="XLS", fields=fields[1:])
        self.assertContains(broken, "depende de otro", status_code=422)

    # --- lo marcado en campo -------------------------------------------------

    def test_records_are_drawn_with_labels(self) -> None:
        fields = [
            {"label": "Estado", "type": "single_choice", "options": ["Muy malo"]},
            {"label": "Código", "type": "text"},
        ]
        self.save(fields=fields)
        version = self.latest()
        self.add_record(
            version,
            answers={"geometria": LINE, "estado": "muy_malo", "codigo": "SV-1"},
            lat=4.6,
            lon=-74.1,
        )
        self.add_record(version, answers={}, lat=4.5, lon=-74.2)
        self.add_record(version, answers={"geometria": LINE}, deleted_at=timezone.now())
        url = f"{HOME}formularios/{version.template_id}/datos/"
        features = self.client.get(url).json()["features"]
        self.assertEqual([f["geometry"]["type"] for f in features], ["Point", "LineString"])
        self.assertEqual(features[1]["geometry"], LINE)
        self.assertEqual(
            features[1]["properties"]["values"], [["Estado", "Muy malo"], ["Código", "SV-1"]]
        )
        self.assertEqual([f["properties"]["title"] for f in features], ["", "SV-1"])

    def test_rejected_records_are_not_drawn(self) -> None:
        self.save(fields=[{"label": "Código", "type": "text"}])
        version = self.latest()
        kept = self.add_record(version, answers={"codigo": "A"}, lat=4.6, lon=-74.1)
        rejected = self.add_record(version, answers={"codigo": "B"}, lat=4.6, lon=-74.1)
        revalidated = self.add_record(version, answers={"codigo": "C"}, lat=4.6, lon=-74.1)
        for record, statuses in (
            (kept, ["approved"]),
            (rejected, ["approved", "rejected"]),
            (revalidated, ["rejected", "approved"]),
        ):
            for status in statuses:
                RecordReview.objects.create(
                    org=self.org, record=record, status=status, reviewer=self.admin
                )
        self.add_record(version, answers={"codigo": "D"}, lat=4.6, lon=-74.1)
        url = f"{HOME}formularios/{version.template_id}/datos/"
        titles = sorted(f["properties"]["title"] for f in self.client.get(url).json()["features"])
        self.assertEqual(titles, ["A", "C", "D"])

    def cost_fields(self) -> list[dict[str, Any]]:
        """Lo que arma el botón "Costo de un ítem", con los `id` provisionales del editor."""
        price = {"op": "field", "field": "n3", "property": "unit_price"}
        return [
            {"id": "n1", "type": "lookup", "label": "Proyecto", "source": "project"},
            {
                "id": "n2",
                "type": "lookup",
                "label": "Capítulo",
                "source": "budget_chapter",
                "parent": "n1",
            },
            {
                "id": "n3",
                "type": "lookup",
                "label": "Ítem",
                "source": "budget_item",
                "parent": "n2",
            },
            {
                "id": "n4",
                "type": "reference",
                "label": "Unidad",
                "from": "n3",
                "property": "unit",
            },
            {"id": "n5", "type": "number", "label": "Cantidad", "min": 0, "help": "En obra"},
            {
                "id": "n6",
                "type": "calculated",
                "label": "Costo total",
                "format": "money",
                "formula": {"op": "mul", "args": [{"op": "field", "field": "n5"}, price]},
            },
            {
                "id": "n7",
                "type": "single_choice",
                "label": "Estado",
                "options": ["Bueno", "Malo"],
            },
            {
                "id": "n8",
                "type": "text",
                "label": "Motivo",
                "condition": {"op": "eq", "field": "n7", "value": "Malo"},
            },
        ]

    def test_project_lists_and_calculations(self) -> None:
        response = self.save(name="Obra", geometry="location", fields=self.cost_fields())
        self.assertRedirects(response, HOME)
        definition = FormTemplateVersion.objects.get().definition
        self.assertEqual(definition["dsl"], "suno/form@2")
        by_key = {f["key"]: f for f in definition["fields"]}
        self.assertEqual(by_key["item"]["parent"], "capitulo")
        self.assertEqual(
            (by_key["unidad"]["field"], by_key["unidad"]["property"]), ("item", "unit")
        )
        self.assertEqual(
            by_key["costo_total"]["formula"],
            {
                "op": "mul",
                "args": [
                    {"op": "field", "field": "cantidad"},
                    {"op": "field", "field": "item", "property": "unit_price"},
                ],
            },
        )
        self.assertEqual(
            by_key["motivo"]["visible_if"], {"op": "eq", "field": "estado", "value": "malo"}
        )
        self.assertEqual(
            (by_key["cantidad"]["min"], by_key["cantidad"]["help"]), (0, {"es": "En obra"})
        )

        # Abrir y publicar sin cambios no crea otra versión: el editor lo recupera todo.
        template = FormTemplate.objects.get()
        editor = self.client.get(f"{HOME}formularios/{template.pk}/").context["editor"]
        self.save(f"{template.pk}/", name="Obra", base_version=1, fields=editor["fields"])
        self.assertEqual(FormTemplateVersion.objects.count(), 1)

        # Sin campos nuevos vuelve al dialecto que entienden las apps anteriores.
        plain = [f for f in editor["fields"] if f["type"] in {"number", "single_choice", "text"}]
        self.save(f"{template.pk}/", name="Obra", base_version=1, fields=plain)
        latest = FormTemplateVersion.objects.order_by("-version_number")[0]
        self.assertEqual((latest.version_number, latest.definition["dsl"]), (2, "suno/form@1"))

    def test_lists_or_calculations_on_a_form_in_use_need_confirmation(self) -> None:
        """La app móvil solo entiende `suno/form@1`: pasar a `@2` se confirma."""
        self.save(name="Obra", geometry="location", fields=[{"label": "Nota", "type": "text"}])
        template = FormTemplate.objects.get()
        path = f"{template.pk}/"
        editor = self.client.get(HOME + "formularios/" + path).context["editor"]
        self.assertTrue(editor["warn_mobile"])
        self.assertIn("dejará de estar disponible en los celulares", editor["mobile_warning"])
        fields = [*editor["fields"], *self.cost_fields()]

        refused = self.save(path, name="Obra", base_version=1, fields=fields)
        self.assertContains(refused, "La app móvil todavía no puede llenar", status_code=422)
        self.assertEqual(FormTemplateVersion.objects.count(), 1)

        confirmed = self.save(
            path, name="Obra", base_version=1, fields=fields, confirm_mobile_incompatible="1"
        )
        self.assertRedirects(confirmed, HOME)
        self.assertEqual(self.latest().definition["dsl"], "suno/form@2")
        # Ya es `@2`: editarlo otra vez no vuelve a preguntar.
        editor = self.client.get(HOME + "formularios/" + path).context["editor"]
        self.assertFalse(editor["warn_mobile"])
        renamed = self.save(path, name="Obra 2", base_version=2, fields=editor["fields"])
        self.assertRedirects(renamed, HOME)

    def test_a_question_only_uses_earlier_ones(self) -> None:
        fields = self.cost_fields()
        fields.insert(0, fields.pop(5))
        response = self.save(name="Obra", geometry="location", fields=fields)
        self.assertContains(response, "que está más abajo", status_code=422)
        for broken in (
            {"type": "calculated", "label": "T", "formula": "1+1"},
            {"type": "calculated", "label": "T", "formula": {"op": "exec", "args": []}},
            {"type": "calculated", "label": "T", "formula": {"op": "add", "args": [[], {}]}},
            {"type": "lookup", "label": "L", "source": "users"},
            {"type": "lookup", "label": "L", "source": ["project"]},
            {"type": "lookup", "label": "L", "source": "budget_item"},
            {"type": "reference", "label": "R", "from": {"a": 1}},
            {"type": "number", "label": "N", "min": "x"},
            {"type": "number", "label": "N", "min": 5, "max": 1},
            {"type": "text", "label": "C", "condition": {"op": "eq", "field": "zz", "value": 1}},
        ):
            with self.subTest(broken=broken):
                response = self.save(name="Obra", geometry="location", fields=[broken])
                self.assertEqual(response.status_code, 422)
        self.assertEqual(FormTemplate.objects.count(), 0)

    def test_the_preview_reads_the_budget(self) -> None:
        project = Project.objects.create(org=self.org, name="Vía", created_by=self.admin)
        ctx = resolve_request_context(Principal(user_id=self.admin.pk, org_id=self.org.pk))
        apply_rows(ctx, make_budget(project, self.admin), V1_ROWS)
        url = HOME + "formularios/datos-del-proyecto/"
        Project.objects.create(org=self.org, name="Zona sin presupuesto", created_by=self.admin)
        projects = self.client.get(url).json()["projects"]
        self.assertEqual(
            [(p["name"], p["has_budget"]) for p in projects],
            [("Vía", True), ("Zona sin presupuesto", False)],
        )
        budget = self.client.get(url, {"project": str(project.pk)}).json()
        chapter = budget["chapters"][1]
        self.assertEqual((chapter["code"], chapter["parent_id"]), ("2", None))
        items = [i for i in budget["items"] if i["chapter_id"] == chapter["item_id"]]
        self.assertEqual([i["code"] for i in items], ["2.1", "2.2", "2.4"])
        self.assertEqual((items[0]["quantity"], items[0]["unit_price"]), (10, 450000))
        for wrong in (uuid.uuid4(), "x"):
            self.assertEqual(self.client.get(url, {"project": wrong}).status_code, 404)
        self.client.force_login(self.agent)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.foreign)
        self.assertEqual(self.client.get(url, {"project": str(project.pk)}).status_code, 404)
