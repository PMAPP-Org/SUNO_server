"""`seed_portfolio_demo`: la demo completa, su regeneración y, sobre todo, un borrado seguro."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from datetime import date
from io import StringIO
from typing import Any

from django.contrib.auth.password_validation import validate_password
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings

from suno.authn.tests.factories import make_org, make_user
from suno.core.models import (
    AppUser,
    Blob,
    BudgetVersion,
    CostEntry,
    FormTemplateVersion,
    InventoryMaterialRequest,
    Organization,
    Project,
    Record,
    RecordReview,
    Role,
)
from suno.core.tests.dbsupport import SKIP_REASON, setup_test_database, teardown_test_database
from suno.demo.purge import org_tables
from suno.demo.seeder import DEMO_NAME, count_by_module
from suno.demo.users import DEMO_DOMAIN, USERS

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

#: "Hoy" fijo, como en las pruebas del sembrador del control.
TODAY = date(2026, 12, 28)


def seed(*flags: str, name: str = DEMO_NAME) -> str:
    out = StringIO()
    call_command(
        "seed_portfolio_demo", f"--org-name={name}", "--allow-production", *flags, stdout=out
    )
    return out.getvalue()


def rows_of(org_id: Any) -> dict[str, int]:
    """Filas de `org_id` en cada tabla con FK a la organización (por introspección)."""
    found = {}
    with connection.cursor() as cursor:
        for model, column in org_tables():
            table = connection.ops.quote_name(model._meta.db_table)
            cursor.execute(
                f"SELECT count(*) FROM {table} WHERE {connection.ops.quote_name(column)} = %s",
                [org_id],
            )
            count = cursor.fetchone()[0]
            if count:
                found[model._meta.db_table] = count
    return found


class _Fixed(TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._patch()

    @classmethod
    def _patch_class(cls) -> Any:
        patcher = mock.patch("django.utils.timezone.localdate", return_value=TODAY)
        patcher.start()
        folder = tempfile.TemporaryDirectory()
        storage = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=folder.name)
        storage.enable()
        return patcher, folder, storage

    def _patch(self) -> None:
        patcher, folder, storage = self._patch_class()
        self.addCleanup(patcher.stop)
        self.addCleanup(folder.cleanup)
        self.addCleanup(storage.disable)


@skip_without_db
class PortfolioDemoTests(TestCase):
    """Una sola siembra para todas las comprobaciones de contenido (tarda)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls._patcher, cls._folder, cls._storage = _Fixed._patch_class()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls) -> None:
        super().tearDownClass()
        cls._storage.disable()
        cls._folder.cleanup()
        cls._patcher.stop()

    @classmethod
    def setUpTestData(cls) -> None:
        cls.output = seed()
        cls.org = Organization.objects.get(name=DEMO_NAME)

    def test_the_org_is_marked_and_has_three_distinct_projects(self) -> None:
        self.assertTrue(self.org.is_demo)
        projects = Project.objects.filter(org=self.org)
        self.assertEqual(projects.count(), 3)
        self.assertEqual(set(projects.values_list("code", flat=True)), {"VIA", "EDI", "URB"})
        levels = {
            project.code: list(project.location_levels.values_list("name", flat=True))
            for project in projects
        }
        self.assertEqual(levels, {"VIA": ["Abscisa"], "EDI": ["Piso"], "URB": ["Manzana"]})

    def test_every_module_has_data(self) -> None:
        counts = count_by_module(self.org)
        empty = [label for label, count in counts.items() if count == 0]
        self.assertEqual(empty, [])
        self.assertEqual(counts["proyectos"], 3)
        self.assertEqual(counts["capas"], 3)
        self.assertEqual(counts["series de entregables"], 3)
        self.assertGreaterEqual(counts["meses cerrados"], 3)
        # Cada obra: una versión contractual y una vigente.
        self.assertEqual(counts["versiones de presupuesto"], 6)
        for project in Project.objects.filter(org=self.org):
            with self.subTest(project=project.code):
                self.assertEqual(BudgetVersion.objects.filter(budget__project=project).count(), 2)
                entries = CostEntry.objects.filter(project=project)
                self.assertTrue(entries.filter(status="rejected").exists())
                self.assertTrue(entries.filter(reverses__isnull=False).exists())
                self.assertTrue(entries.filter(status="draft").exists())
        self.assertEqual(
            set(
                InventoryMaterialRequest.objects.filter(org=self.org).values_list(
                    "status", flat=True
                )
            ),
            {"submitted", "approved", "rejected", "dispatched", "received"},
        )
        reviews = set(RecordReview.objects.filter(org=self.org).values_list("status", flat=True))
        self.assertEqual(reviews, {"approved", "rejected"})
        unreviewed = Record.objects.filter(org=self.org, reviews__isnull=True)
        self.assertTrue(unreviewed.exists())
        dialects = {
            version.definition["dsl"]
            for version in FormTemplateVersion.objects.filter(org=self.org)
        }
        self.assertEqual(dialects, {"suno/form@1", "suno/form@2"})

    def test_users_one_per_role_with_valid_passwords_and_no_staff(self) -> None:
        users = AppUser.objects.filter(org=self.org)
        self.assertEqual(
            set(users.values_list("username", flat=True)), {spec.username for spec in USERS}
        )
        self.assertFalse(users.filter(is_staff=True).exists())
        self.assertFalse(users.filter(is_superuser=True).exists())
        self.assertFalse(users.exclude(email__endswith=f"@{DEMO_DOMAIN}").exists())
        for spec in USERS:
            with self.subTest(user=spec.username):
                line = next(row for row in self.output.splitlines() if spec.username + " " in row)
                password = line.rsplit("|", 1)[1].strip()
                user = users.get(username=spec.username)
                validate_password(password, user)
                self.assertTrue(user.check_password(password))
        # Se imprimen una sola vez y no quedan en la BD en claro.
        self.assertEqual(self.output.count("contraseña"), 2)

    def test_fictitious_data_only(self) -> None:
        self.assertFalse(
            AppUser.objects.filter(org=self.org).exclude(display_name__endswith="(demo)").exists()
        )
        from suno.core.models import CorrespondenceContact, InventorySupplier, Worker

        self.assertFalse(
            Worker.objects.filter(org=self.org).exclude(document_number__startswith="9999").exists()
        )
        self.assertFalse(
            CorrespondenceContact.objects.filter(org=self.org)
            .exclude(email__endswith=".invalid")
            .exists()
        )
        self.assertFalse(
            InventorySupplier.objects.filter(org=self.org)
            .exclude(email__endswith=f"@{DEMO_DOMAIN}")
            .exists()
        )
        from suno.core.models import MailAccount

        self.assertFalse(MailAccount.objects.filter(org=self.org).exists())

    def test_seeding_again_without_reset_changes_nothing(self) -> None:
        before = rows_of(self.org.pk)
        with self.assertRaises(CommandError):
            seed()
        self.assertEqual(rows_of(self.org.pk), before)

    def test_main_pages_answer_for_every_role(self) -> None:
        projects = list(Project.objects.filter(org=self.org).order_by("code"))
        project_pages = ["", "gantt/", "presupuestos/", "matriz/", "control/", "cierres/",
                         "flujo/", "costos/", "contratos/", "materiales/", "tareo/",
                         "correspondencia/"]  # fmt: skip
        org_pages = ["/plataforma/", "/plataforma/proyectos/", "/plataforma/mapa/",
                     "/plataforma/equipos/", "/plataforma/inventario/",
                     "/plataforma/correspondencia/pendientes/", "/plataforma/cierres/",
                     "/plataforma/trabajadores/", "/plataforma/accesos/"]  # fmt: skip
        pages = org_pages + [
            f"/plataforma/proyectos/{project.pk}/{page}" for project in projects
            for page in project_pages
        ]  # fmt: skip
        vial = next(project for project in projects if project.code == "VIA")
        expected = {
            "demo-propietario": set(pages),
            "demo-gestor": {f"/plataforma/proyectos/{vial.pk}/{page}" for page in
                            ("", "costos/", "tareo/", "correspondencia/")}
            | {"/plataforma/inventario/", "/plataforma/equipos/"},
            "demo-residente": {f"/plataforma/proyectos/{vial.pk}/{page}" for page in
                               ("", "costos/", "contratos/", "materiales/", "tareo/")},
            "demo-supervisor": {f"/plataforma/proyectos/{vial.pk}/", "/plataforma/mapa/",
                                "/plataforma/equipos/"},
            "demo-campo": {f"/plataforma/proyectos/{vial.pk}/", "/plataforma/mapa/"},
            "demo-almacenista": {"/plataforma/inventario/"},
            "demo-lector": {f"/plataforma/proyectos/{vial.pk}/",
                            f"/plataforma/proyectos/{vial.pk}/costos/"},
        }  # fmt: skip
        for spec in USERS:
            user = AppUser.objects.get(username=spec.username)
            self.client.force_login(user)
            for page in pages:
                status = self.client.get(page).status_code
                with self.subTest(user=spec.username, page=page):
                    self.assertLess(status, 500)
                    if page in expected[spec.username] or page in org_pages[:2]:
                        self.assertEqual(status, 200)
            self.client.logout()


@skip_without_db
class PortfolioDemoLifecycleTests(_Fixed):
    """`--reset`, `--delete` y lo que el borrado nunca debe tocar."""

    def test_refuses_without_allow_production(self) -> None:
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            call_command("seed_portfolio_demo", stdout=StringIO())
        self.assertFalse(Organization.objects.filter(name=DEMO_NAME).exists())

    def test_delete_and_reset_need_the_marked_demo(self) -> None:
        normal = make_org(DEMO_NAME)
        make_user(normal, username="admin-normal", role=Role.ADMIN)
        for flag in ("--delete", "--reset"):
            with self.subTest(flag=flag), self.assertRaises(CommandError):
                seed(flag)
        # Tampoco se crea una segunda organización con ese nombre.
        with self.assertRaises(CommandError):
            seed()
        self.assertTrue(Organization.objects.filter(pk=normal.pk).exists())
        self.assertEqual(Organization.objects.filter(name=DEMO_NAME).count(), 1)

    def test_refuses_when_a_demo_username_exists_elsewhere(self) -> None:
        other = make_org("Otra organización")
        make_user(other, username="demo-lector", role=Role.VIEWER)
        with self.assertRaises(CommandError):
            seed()
        self.assertFalse(Organization.objects.filter(name=DEMO_NAME).exists())

    def test_reset_and_delete_leave_nothing_and_spare_the_rest(self) -> None:
        other = make_org("Constructora real (prueba)")
        admin = make_user(other, username="admin-otra", role=Role.ADMIN)
        call_command(
            "seed_control_demo", "--org-name=Constructora real (prueba)", "--allow-production",
            stdout=StringIO(),
        )  # fmt: skip
        other_rows = rows_of(other.pk)
        blobs_of_other = set(Blob.objects.values_list("sha256", flat=True))

        seed()
        first = Organization.objects.get(name=DEMO_NAME, is_demo=True)
        counts = count_by_module(first)
        demo_blobs = set(Blob.objects.values_list("sha256", flat=True)) - blobs_of_other
        self.assertTrue(demo_blobs)

        output = seed("--reset")
        self.assertIn("borrada", output)
        second = Organization.objects.get(name=DEMO_NAME, is_demo=True)
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(rows_of(first.pk), {})
        recounted = count_by_module(second)
        self.assertEqual(
            {k: v for k, v in recounted.items() if k != "auditoría"},
            {k: v for k, v in counts.items() if k != "auditoría"},
        )

        # Si algo de fuera apunta a la demo, la BD lo detecta y no se borra nada.
        from suno.core.models import AuditEvent

        outsider = AuditEvent.objects.create(
            org=other, actor=AppUser.objects.get(username="demo-lector"), action="prueba",
            target="demo",
        )  # fmt: skip
        kept = rows_of(second.pk)
        with self.assertRaises(CommandError):
            seed("--delete")
        self.assertEqual(rows_of(second.pk), kept)
        outsider.delete()

        with self.captureOnCommitCallbacks(execute=True):
            seed("--delete")
        self.assertFalse(Organization.objects.filter(pk=second.pk).exists())
        self.assertEqual(rows_of(second.pk), {})
        self.assertFalse(AppUser.objects.filter(username__startswith="demo-").exists())
        # Los blobs que solo usaba la demo se van; los de la otra organización (el PDF de ejemplo
        # es el mismo contenido) se quedan.
        remaining = set(Blob.objects.values_list("sha256", flat=True))
        self.assertEqual(remaining & demo_blobs, set())
        self.assertTrue(blobs_of_other <= remaining)
        # La otra organización, intacta.
        self.assertEqual(rows_of(other.pk), other_rows)
        self.assertTrue(AppUser.objects.filter(pk=admin.pk).exists())
        with self.assertRaises(CommandError):
            seed("--delete")
