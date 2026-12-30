"""Pestaña "Costos" (spec, 2.1, 2.2 y 5): permisos, lista, formulario, ficha y soporte."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from typing import Any

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from suno.authn.tests.factories import make_user
from suno.core.access import AccessScope, SectionRole
from suno.core.models import CostEntry, CostScope, CostStatus, Project, Role
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

from .factories import cost_world, entry, grant_costs, item, pdf_upload

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


@skip_without_db
class CostPagesTests(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.world, self.budget = cost_world()
        self.project_url = f"/plataforma/proyectos/{self.world.project.pk}/"
        self.base = f"{self.project_url}costos/"
        self.contributor = make_user(self.world.org, username="colaborador", role=Role.VIEWER)
        grant_costs(self.world, self.contributor, SectionRole.CONTRIBUTOR)
        self.viewer = make_user(self.world.org, username="consulta", role=Role.VIEWER)
        grant_costs(self.world, self.viewer, SectionRole.VIEWER)
        self.client.force_login(self.world.admin)

    def form(self, **overrides: Any) -> dict[str, Any]:
        values: dict[str, Any] = {
            "alcance": "item",
            "capitulo": "",
            "item": "2.1 Concreto zapatas",
            "task": str(self.world.task(5).pk),
            "incurred_on": "2026-03-10",
            "kind": "materials",
            "description": "Concreto premezclado",
            "amount": "1500000.00",
            "third_party": "Concretos SA",
            "document_type": "invoice",
            "document_number": "F-101",
            "support": pdf_upload(),
        }
        values.update(overrides)
        return values

    def test_who_sees_the_tab(self) -> None:
        # La herramienta va en la ficha de la obra y en el menú (ADR-0058).
        tab = f'href="{self.base}"'
        self.assertContains(self.client.get(f"{self.project_url}ficha/"), tab)
        self.client.force_login(self.world.supervisor)  # sin la sección Costos
        self.assertNotContains(self.client.get(f"{self.project_url}ficha/"), tab)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.client.force_login(self.world.agent)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        other, _ = cost_world("Otra constructora")
        self.client.force_login(other.admin)
        self.assertEqual(self.client.get(self.base).status_code, 404)

    def test_project_scope(self) -> None:
        elsewhere = Project.objects.create(
            org=self.world.org, name="Otra obra", created_by=self.world.admin
        )
        scoped = make_user(self.world.org, username="limitado", role=Role.VIEWER)
        grant_costs(
            self.world,
            scoped,
            SectionRole.VIEWER,
            scope=AccessScope.PROJECTS,
            projects=(elsewhere,),
        )
        self.client.force_login(scoped)
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(
            self.client.get(f"/plataforma/proyectos/{elsewhere.pk}/costos/").status_code, 200
        )

    def test_list_filters_and_totals(self) -> None:
        entry(self.world, status=CostStatus.APPROVED, description="Cemento gris")
        entry(self.world, description="Papelería")
        response = self.client.get(self.base)
        # La pestaña Costo real de Control de costos (ADR-0060).
        self.assertContains(response, 'aria-current="page">Costo real</a>')
        self.assertContains(response, "Cemento gris")
        self.assertContains(response, "Papelería")
        self.assertContains(response, "Total aprobado")
        # D3 (ADR-0061): las tarjetas del libro, con el total completo en el title.
        html = response.content.decode()
        top = html[html.index("summary-cards") : html.index('class="pj-filters"')]
        for label in ("Total real", "Sin asignar", "Movimientos"):
            with self.subTest(label=label):
                self.assertIn(f"<span>{label}</span>", top)
        self.assertIn("<span>Movimientos</span><strong>2</strong>", top)
        self.assertIn('<strong title="$1.000,00">$1\u00a0mil', top)
        drafts = self.client.get(self.base + "?estado=draft")
        self.assertContains(drafts, "Sin aprobados con estos filtros")
        self.assertNotContains(drafts, "Cemento gris")
        self.assertContains(drafts, '<option value="draft" selected>')

    def test_viewer_reads_but_does_not_create(self) -> None:
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(self.base).status_code, 200)
        self.assertEqual(self.client.get(self.base + "nuevo/").status_code, 403)

    def test_create_an_item_draft_with_support(self) -> None:
        page = self.client.get(self.base + "nuevo/")
        self.assertContains(page, '<datalist id="cst-items">')
        self.assertContains(page, '<option value="2.1 Concreto zapatas">')
        response = self.client.post(self.base + "nuevo/", self.form())
        cost = CostEntry.objects.get()
        self.assertRedirects(response, f"{self.base}{cost.pk}/")
        self.assertEqual((cost.status, cost.task_id), ("draft", self.world.task(5).pk))
        detail = self.client.get(f"{self.base}{cost.pk}/")
        self.assertContains(detail, "2.1 Concreto zapatas · tarea 2.1 Columnas")
        self.assertContains(detail, "factura.pdf")
        support = self.client.get(f"{self.base}{cost.pk}/soporte/")
        self.assertEqual(support.status_code, 302)
        self.assertIn(cost.attachment_id, support["Location"])

    def test_errors_are_shown(self) -> None:
        response = self.client.post(self.base + "nuevo/", self.form(item="9.9 No existe"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "versión vigente de su presupuesto")
        self.assertFalse(CostEntry.objects.exists())

    def test_selection_in_two_steps(self) -> None:
        chapter = item(self.budget, "2")
        step = self.client.get(self.base + f"nuevo/?alcance=selection&capitulo={chapter.pk}")
        for code in ("2.1", "2.2", "2.4"):
            self.assertContains(step, f'value="{item(self.budget, code).pk}"')
        self.client.post(
            self.base + "nuevo/",
            self.form(
                alcance="selection",
                capitulo=str(chapter.pk),
                items=[str(item(self.budget, "2.1").pk), str(item(self.budget, "2.2").pk)],
            ),
        )
        cost = CostEntry.objects.get()
        self.assertEqual((cost.scope, cost.items.count()), (CostScope.SELECTION, 2))

    def test_edit_rules(self) -> None:
        theirs = entry(self.world)
        self.client.force_login(self.contributor)
        self.assertEqual(self.client.get(f"{self.base}{theirs.pk}/editar/").status_code, 403)
        self.client.force_login(self.world.admin)
        self.client.post(f"{self.base}{theirs.pk}/editar/", self.form(description="Corregido"))
        theirs.refresh_from_db()
        self.assertEqual(theirs.description, "Corregido")
        approved = entry(self.world, status=CostStatus.APPROVED)
        response = self.client.get(f"{self.base}{approved.pk}/editar/", follow=True)
        self.assertContains(response, "se reversa")

    def test_delete_and_copy(self) -> None:
        draft = entry(self.world, description="Para borrar")
        copy = self.client.get(self.base + f"nuevo/?copiar={draft.pk}")
        self.assertContains(copy, 'value="Para borrar"')
        self.client.post(f"{self.base}{draft.pk}/borrar/")
        self.assertFalse(CostEntry.objects.filter(pk=draft.pk).exists())

    def test_support_redirect_allows_only_safe_schemes(self) -> None:
        cost = entry(self.world)
        url = f"{self.base}{cost.pk}/soporte/"
        with mock.patch(
            "suno.costs.views.services.support_url", return_value="https://r2.example/b?sig=1"
        ):
            self.assertRedirects(
                self.client.get(url), "https://r2.example/b?sig=1", fetch_redirect_response=False
            )
        for unsafe in ("javascript:alert(1)", "http://r2.example/b", "ftp://r2.example/b"):
            with (
                self.subTest(unsafe),
                override_settings(DEBUG=False),
                mock.patch("suno.costs.views.services.support_url", return_value=unsafe),
            ):
                self.assertEqual(self.client.get(url).status_code, 404)
        with (
            override_settings(DEBUG=True),
            mock.patch("suno.costs.views.services.support_url", return_value="http://r2/b"),
        ):
            self.assertEqual(self.client.get(url)["Location"], "http://r2/b")

    def test_another_organization_gets_404(self) -> None:
        cost = entry(self.world, attachment=None)
        other, _ = cost_world("Otra constructora")
        self.client.force_login(other.admin)
        for path in ("", f"{cost.pk}/", f"{cost.pk}/soporte/", f"{cost.pk}/editar/"):
            with self.subTest(path):
                self.assertEqual(self.client.get(self.base + path).status_code, 404)
        for path in (f"{cost.pk}/aprobar/", "importar/aplicar/", f"{cost.pk}/borrar/"):
            with self.subTest(path):
                self.assertEqual(self.client.post(self.base + path).status_code, 404)

    def test_the_form_explains_a_rejected_support(self) -> None:
        bad = SimpleUploadedFile("factura.pdf", b"MZ\x90\x00" + b"\x00" * 40, "application/pdf")
        response = self.client.post(self.base + "nuevo/", self.form(support=bad))
        self.assertContains(response, "debe ser un PDF")
        with mock.patch("suno.attachments.web.MAX_BYTES", 10):
            response = self.client.post(self.base + "nuevo/", self.form())
        self.assertContains(response, "pesa más de")
        self.assertFalse(CostEntry.objects.exists())

    def test_certificate_entries_link_to_their_certificate_and_are_not_reversed(self) -> None:
        from suno.contracts.tests.factories import ContractWorld, make_certificate, make_contract

        cw = ContractWorld(self.world, self.budget, self.contributor, self.viewer)
        certificate = make_certificate(cw, make_contract(cw), quantities={"2.1": "1"})
        cost = entry(self.world, status=CostStatus.APPROVED, description="Del acta")
        CostEntry.objects.filter(pk=cost.pk).update(certificate=certificate)
        listing = self.client.get(self.base)
        self.assertContains(listing, "Acta 1 · Contrato SC-001")
        detail = self.client.get(f"{self.base}{cost.pk}/")
        self.assertContains(detail, "Viene del acta")
        self.assertNotContains(detail, ">Reversar</a>")

    def test_a_manual_subcontract_on_a_contracted_item_warns(self) -> None:
        from suno.contracts.tests.factories import ContractWorld, make_contract

        make_contract(ContractWorld(self.world, self.budget, self.contributor, self.viewer))
        response = self.client.post(self.base + "nuevo/", self.form(kind="subcontract"),
                                    follow=True)  # fmt: skip
        self.assertContains(response, "tiene contrato vigente (SC-001)")
        cost = CostEntry.objects.get()
        self.assertContains(self.client.get(f"{self.base}{cost.pk}/"), "SC-001")
