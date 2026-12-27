"""Correspondencia C4b, spec 3.4 y recorrido R5: nueva serie con vista previa, detalle, editar y
cancelar."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date

from django.test import TestCase

from suno.core.models import Deliverable, DeliverableSeries
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import TODAY, corr_world

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class SeriesPagesTests(TestCase):
    def setUp(self) -> None:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.w = corr_world()
        self.root = f"/plataforma/proyectos/{self.w.project.pk}/correspondencia/entregables/"
        self.client.force_login(self.w.admin)

    def values(self, **extra: str) -> dict[str, str]:
        found = {
            "title": "Informe mensual de avance", "counterpart": str(self.w.supervisor.pk),
            "direction": "OUT", "interval": "1", "frequency": "monthly",
            "start_on": "2026-04-06", "end_on": "2026-09-30", "adjust": "next", "assignee": "",
        }  # fmt: skip
        found.update(extra)
        return found

    def test_preview_then_create(self) -> None:
        page = self.client.get(self.root + "series/nueva/")
        nonce = page.context["form"].initial["nonce"]
        preview = self.client.post(self.root + "series/nueva/", self.values(nonce=nonce))
        self.assertContains(preview, "Crear las 6 entregas")
        self.assertContains(preview, "09/06/2026")  # el 06/06 es sábado y el 08/06, festivo
        self.assertEqual(DeliverableSeries.objects.count(), 0)
        previewed = preview.context["form"]["previewed"].value()
        # Si cambia algo después de ver las fechas, se vuelven a mostrar.
        changed = self.client.post(self.root + "series/nueva/", {
            **self.values(nonce=nonce, end_on="2026-12-31"), "previewed": previewed,
            "accion": "crear",
        })  # fmt: skip
        self.assertContains(changed, "Cambiaste algo después de ver las fechas")
        self.assertEqual(DeliverableSeries.objects.count(), 0)
        created = self.client.post(self.root + "series/nueva/", {
            **self.values(nonce=nonce), "previewed": previewed, "accion": "crear",
        })  # fmt: skip
        series = DeliverableSeries.objects.get()
        self.assertRedirects(created, self.root + f"series/{series.pk}/",
                             fetch_redirect_response=False)  # fmt: skip
        self.assertEqual(Deliverable.objects.filter(series=series).count(), 6)
        detail = self.client.get(self.root + f"series/{series.pk}/")
        for text in ("Informe mensual de avance", "Cada 1 mes(es)", "ENT-0006", "Editar la serie",
                     "Cancelar la serie"):  # fmt: skip
            self.assertContains(detail, text)

    def test_the_cap_is_shown(self) -> None:
        page = self.client.post(self.root + "series/nueva/",
                                self.values(frequency="weekly", end_on="2028-12-31"))  # fmt: skip
        self.assertContains(page, "Crear las 60 entregas")
        self.assertContains(page, "como mucho 60 entregas")

    def test_edit_and_cancel(self) -> None:
        w = self.w
        self.client.post(self.root + "series/nueva/", {
            **self.values(nonce="s-1"), "accion": "crear",
            "previewed": self.client.post(
                self.root + "series/nueva/", self.values(nonce="s-1")
            ).context["form"]["previewed"].value(),
        })  # fmt: skip
        series = DeliverableSeries.objects.get()
        edit = self.client.get(self.root + f"series/{series.pk}/editar/")
        initial = {k: v for k, v in edit.context["form"].initial.items() if v is not None}
        response = self.client.post(self.root + f"series/{series.pk}/editar/",
                                    {**initial, "title": "Informe de avance"})  # fmt: skip
        self.assertRedirects(response, self.root + f"series/{series.pk}/",
                             fetch_redirect_response=False)  # fmt: skip
        self.assertEqual(set(Deliverable.objects.values_list("title", flat=True)),
                         {"Informe de avance"})  # fmt: skip
        stale = self.client.post(self.root + f"series/{series.pk}/editar/",
                                 {**initial, "title": "Otro"})  # fmt: skip
        self.assertContains(stale, "Alguien cambió la serie")
        self.client.force_login(w.contributor)
        self.assertEqual(
            self.client.get(self.root + f"series/{series.pk}/editar/").status_code, 403
        )
        self.client.force_login(w.admin)
        self.client.post(self.root + f"series/{series.pk}/cancelar/",
                         {"cancelar-reason": "Terminó el contrato de obra."})  # fmt: skip
        self.assertEqual(Deliverable.objects.filter(voided_at__isnull=True).count(), 0)
        self.assertContains(self.client.get(self.root + f"series/{series.pk}/"),
                            "Cancelada")  # fmt: skip

    def test_another_project_is_404(self) -> None:
        w = self.w
        series = DeliverableSeries.objects.create(
            org=w.org, project=w.other_project, title="Ajena", direction="OUT",
            counterpart_entity=w.supervisor, frequency="monthly", day_of_month=6,
            start_on=date(2026, 4, 6), count=1, created_by=w.admin,
        )  # fmt: skip
        self.assertEqual(self.client.get(self.root + f"series/{series.pk}/").status_code, 404)
