"""Registros (Inicio) y Mapa con el selector global de proyecto (ADR-0056): con un proyecto,
solo los registros de sus tareas; con «Todos», también los que no tienen tarea."""

from __future__ import annotations

import json
import tempfile
import unittest
import uuid
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import (
    AppUser,
    Device,
    FormTemplateVersion,
    Project,
    Record,
    Role,
    Task,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.core.tests.project_selector_support import SelectorContract

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

MAP = "/plataforma/mapa/"


class RecordWorld:
    """Un formulario de mapa con un registro por proyecto y uno sin tarea."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)  # type: ignore[attr-defined]
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)  # type: ignore[attr-defined]
        self.org = make_org("Registros selector")
        self.user = make_user(self.org, username="reg-selector", role=Role.ADMIN)
        self.alpha, self.beta = (
            Project.objects.create(org=self.org, name=name, created_by=self.user)
            for name in ("Obra Alfa", "Obra Beta")
        )
        other = make_org("Registros ajena")
        self.foreign = Project.objects.create(
            org=other,
            name="Obra Foránea",
            created_by=make_user(other, username="reg-ajeno", role=Role.ADMIN),
        )
        self.client.force_login(self.user)  # type: ignore[attr-defined]
        self.client.post(  # type: ignore[attr-defined]
            MAP + "formularios/nuevo/",
            {
                "name": "Señales",
                "geometry": "location",
                "fields": json.dumps([{"label": "Código", "type": "text"}]),
            },
        )
        self.version = FormTemplateVersion.objects.filter(template__org=self.org).get()
        self.add_record("autor-alfazeta", "COD-ALFAZETA", self.alpha)
        self.add_record("autor-betaomega", "COD-BETAOMEGA", self.beta)
        self.add_record("autor-suelto", "COD-SUELTO", None)

    def add_record(self, author_name: str, code: str, project: Project | None) -> Record:
        author: AppUser = make_user(self.org, username=author_name, role=Role.FIELD_AGENT)
        task = None
        if project is not None:
            task = Task.objects.create(
                org=self.org, project=project, uid=1, outline_number="1", outline_level=1,
                sort_order=1, name=f"Tarea de {project.name}",
            )  # fmt: skip
        device = Device.objects.create(
            id=uuid.uuid4(), org=self.org, owner=author, platform="android", app_version="0.3.0"
        )
        return Record.objects.create(
            id=uuid.uuid4(), org=self.org, template_version=self.version, device=device,
            created_by=author, captured_at=timezone.now(), change_seq=1000, task=task,
            answers={"codigo": code}, lat=4.6, lon=-74.1,
            progress_pct=Decimal("10") if task is not None else None,
        )  # fmt: skip


@skip_without_db
class HomeRecordsSelectorTests(RecordWorld, SelectorContract, TestCase):
    url = "/plataforma/"
    alpha_marks = ("autor-alfazeta",)
    beta_marks = ("autor-betaomega",)

    def test_records_without_task_only_with_all(self) -> None:
        self.assertContains(self.page(), "autor-suelto")
        chosen = self.page(proyecto=str(self.alpha.pk))
        self.assertNotContains(chosen, "autor-suelto")
        self.assertEqual(chosen.context["record_count"], 1)
        self.assertEqual(len(chosen.context["map_points"]), 1)


@skip_without_db
class MapFeaturesSelectorTests(RecordWorld, SelectorContract, TestCase):
    alpha_marks = ("COD-ALFAZETA",)
    beta_marks = ("COD-BETAOMEGA",)

    def setUp(self) -> None:
        super().setUp()
        self.url = f"{MAP}formularios/{self.version.template_id}/datos/"

    def test_map_page_keeps_every_layer(self) -> None:
        page = self.page(proyecto=str(self.alpha.pk))
        self.assertEqual(page.status_code, 200)
        self.assertContains(self.client.get(MAP), "Señales")
        features = self.client.get(self.url).json()["features"]
        self.assertEqual([f["properties"]["title"] for f in features], ["COD-ALFAZETA"])
