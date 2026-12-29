"""Correspondencia C2, spec 6 y 7 "Web" y "Permisos": humo de cada página, la matriz, accesos
cruzados entre organizaciones y la contraseña, que no aparece nunca."""

from __future__ import annotations

import unittest
import unittest.mock as mock
from datetime import date, timedelta
from typing import Any

from django.test import TestCase, override_settings

from suno.core.models import (
    Communication,
    Job,
    MailAccount,
    MailMessage,
    MailRule,
)
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.mail_sync import ingest_context, sync_account

from .factories import TODAY
from .imap_fake import FakeMailbox, FakeNetwork, public_resolver
from .mail_factories import PASSWORD, inbox_message, mail_world, with_mail_settings
from .mail_samples import eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROOT = "/plataforma/correspondencia/"
#: Cuentas y reglas: ⚙ Configuración ▸ De la organización ▸ Correspondencia (ADR-0057).
CONFIG = "/plataforma/configuracion/correspondencia/"
#: Un `.eml` ya registrado (para que "Radicar" aparezca); no hace falta el objeto en el almacén.
FILES = [["original", "a" * 64, 10, "application/octet-stream", "correo.eml", "message/rfc822"]]


@skip_without_db
class MailPagesTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr
        self.client.force_login(self.c.admin)
        self.project_root = f"/plataforma/proyectos/{self.c.project.pk}/correspondencia/"

    def form(self, **values: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "provider": "gmail",
            "address": "gerencia@constructora.com",
            "host": "",
            "security": "ssl",
            "username": "",
            "password": "Clave-App-123",
            "mode": "personal",
            "default_project": str(self.c.project.pk),
            "since": (TODAY - timedelta(days=10)).isoformat(),
            "sent_folder": "",
            "accion": "guardar",
        }
        fields.update(values)
        return fields

    def test_smoke(self) -> None:
        message = inbox_message(
            self.c, self.w.account, proposed_project=self.c.project, files=FILES
        )
        rule = MailRule.objects.create(
            org=self.c.org, name="R", priority=1, party_domain="x.co", project=self.c.project,
            type=self.c.oficio, action="inbox", created_by=self.c.admin,
        )  # fmt: skip
        pages = [
            CONFIG + "cuentas/", CONFIG + "cuentas/nueva/", f"{CONFIG}cuentas/{self.w.account.pk}/",
            CONFIG + "reglas/", CONFIG + "reglas/nueva/", f"{CONFIG}reglas/{rule.pk}/editar/",
            f"{CONFIG}reglas/nueva/?correo={message.pk}", ROOT + "por-clasificar/",
            f"{ROOT}por-clasificar/?obra={self.c.project.pk}",
            self.project_root + "por-clasificar/", self.project_root,
        ]  # fmt: skip
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        board = self.client.get(self.project_root)
        self.assertContains(board, "Por clasificar (1)")
        # La pestaña está en la cabecera de ⚙ Configuración (ADR-0057).
        self.assertContains(self.client.get(CONFIG + "tipos/"), "Cuentas de correo")

    def test_create_an_account_from_the_form(self) -> None:
        response = self.client.post(CONFIG + "cuentas/nueva/", self.form())
        self.assertRedirects(response, CONFIG + "cuentas/", fetch_redirect_response=False)
        account = MailAccount.objects.get(address="gerencia@constructora.com")
        self.assertEqual(
            (account.host, account.port, account.username),
            ("imap.gmail.com", 993, "gerencia@constructora.com"),
        )
        page = self.client.get(f"{CONFIG}cuentas/{account.pk}/")
        self.assertNotContains(page, "Clave-App-123")
        self.assertNotContains(page, bytes(account.secret).decode())

    def test_preset_without_saving(self) -> None:
        page = self.client.post(
            CONFIG + "cuentas/nueva/", self.form(accion="precargar", provider="hostinger")
        )
        self.assertContains(page, 'value="imap.hostinger.com"')
        self.assertNotContains(page, "Clave-App-123")
        self.assertFalse(MailAccount.objects.filter(address="gerencia@constructora.com").exists())

    def test_probe_uses_the_stored_password_and_shows_the_folders(self) -> None:
        from suno.correspondence.imap import ImapSession

        mailbox = FakeMailbox(username=self.w.account.username, password=PASSWORD)
        mailbox.folder("Enviados", flags=("\\Sent",))
        network = FakeNetwork(mailbox)
        real = ImapSession.open
        used: list[str] = []

        def open_fake(target: Any, username: str, password: str, **_: Any) -> Any:
            used.append(password)
            return real(target, username, password, timeout=5, connector=network.connector)

        data = self.form(
            provider="hostinger", address=self.w.account.address, host="imap.hostinger.com",
            password="", accion="probar", mode="dedicated", default_project="",
        )  # fmt: skip
        with (
            mock.patch("suno.correspondence.mail_accounts.ImapSession.open", side_effect=open_fake),
            mock.patch("suno.correspondence.mail_net.socket.getaddrinfo", public_resolver()),
        ):
            page = self.client.post(f"{CONFIG}cuentas/{self.w.account.pk}/", data)
        self.assertContains(page, "Conexión correcta")
        self.assertContains(page, "Enviados")
        self.assertEqual(used, [PASSWORD])
        self.assertNotContains(page, PASSWORD)

    @override_settings(RATE_LIMITS={"mail_probe:user": (0, 300)})
    def test_probe_over_the_limit_says_to_wait(self) -> None:
        """#180: pasado el límite, la página lo dice y no se abre ninguna conexión."""
        data = self.form(
            provider="hostinger", address=self.w.account.address, host="imap.hostinger.com",
            password="", accion="probar", mode="dedicated", default_project="",
        )  # fmt: skip
        with mock.patch("suno.correspondence.mail_accounts.ImapSession.open") as opened:
            page = self.client.post(f"{CONFIG}cuentas/{self.w.account.pk}/", data)
        self.assertContains(page, "Probaste la conexión muchas veces seguidas")
        opened.assert_not_called()

    def test_a_new_server_never_receives_the_stored_password(self) -> None:
        """Regresión (revisión de C2, crítico): "Probar" o "Guardar" con otro servidor y sin
        contraseña usaba la guardada."""
        used: list[str] = []

        def open_spy(target: Any, username: str, password: str, **_: Any) -> Any:
            used.append(password)
            raise AssertionError("no debía conectar")

        url = f"{CONFIG}cuentas/{self.w.account.pk}/"
        for action in ("probar", "guardar"):
            data = self.form(
                provider="other", address=self.w.account.address, host="imap.atacante.com",
                username=self.w.account.username, password="", accion=action,
                mode="dedicated", default_project="",
            )  # fmt: skip
            with (
                self.subTest(action=action),
                mock.patch(
                    "suno.correspondence.mail_accounts.ImapSession.open", side_effect=open_spy
                ),
                mock.patch("suno.correspondence.mail_net.socket.getaddrinfo", public_resolver()),
            ):
                page = self.client.post(url, data)
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, "Escribe la contraseña")
        self.assertEqual(used, [])
        self.w.account.refresh_from_db()
        self.assertEqual(self.w.account.host, "imap.hostinger.com")

    def test_account_actions(self) -> None:
        url = f"{CONFIG}cuentas/{self.w.account.pk}/accion/"
        self.client.post(url, {"accion": "sincronizar"})
        self.assertTrue(Job.objects.filter(type="correspondence.sync_mail_account").exists())
        self.client.post(url, {"accion": "pausar"})
        self.assertEqual(MailAccount.objects.get(pk=self.w.account.pk).status, "paused")
        self.client.post(url, {"accion": "desactivar"})
        self.assertEqual(bytes(MailAccount.objects.get(pk=self.w.account.pk).secret), b"")

    def test_rules_from_the_web(self) -> None:
        data = {
            "name": "Actas", "is_active": "on", "account": "", "folder": "any", "party_email": "",
            "party_domain": "interventoria.com", "party_entity": "", "subject_terms": "acta, Acta",
            "project": str(self.c.project.pk), "type": str(self.c.oficio.pk),
            "requires_response": "", "action": "file",
        }  # fmt: skip
        inbox_message(self.c, self.w.account, subject="Acta de vecindad")
        tried = self.client.post(CONFIG + "reglas/nueva/", {**data, "accion": "probar"})
        self.assertContains(tried, "la regla tomaría 1")
        self.assertFalse(MailRule.objects.exists())
        self.client.post(CONFIG + "reglas/nueva/", {**data, "accion": "guardar"})
        self.client.post(CONFIG + "reglas/nueva/", {**data, "name": "Otra", "accion": "guardar"})
        second = MailRule.objects.get(name="Otra")
        self.client.post(f"{CONFIG}reglas/{second.pk}/mover/", {"hacia": "arriba"})
        self.assertEqual(MailRule.objects.get(name="Otra").priority, 1)
        self.assertEqual(MailRule.objects.get(name="Actas").subject_terms, ["acta", "Acta"])

    def test_discard_and_file_from_the_inbox(self) -> None:
        self.w.mailbox.folders["INBOX"].add(1, eml(message_id="<q@x>"), date(2026, 3, 17))
        sync_account(
            ingest_context(self.c.org.pk), self.w.account.pk, force=True, **self.w.run_kwargs()
        )
        message = MailMessage.objects.get()
        chooser = self.client.get(f"{ROOT}por-clasificar/{message.pk}/radicar/")
        self.assertContains(chooser, "Elige la obra")
        go = self.client.get(f"{ROOT}por-clasificar/{message.pk}/radicar/?obra={self.c.project.pk}")
        self.assertRedirects(
            go, f"{self.project_root}nueva/?correo={message.pk}", fetch_redirect_response=False
        )
        form = self.client.get(f"{self.project_root}nueva/?correo={message.pk}")
        self.assertContains(form, "Viene de la bandeja")
        self.assertContains(form, "correo.eml")
        self.assertContains(form, "Solicitud de información")
        bad = self.client.post(f"{ROOT}por-clasificar/{message.pk}/descartar/", {"reason": "x"})
        self.assertEqual(bad.status_code, 302)
        self.assertEqual(MailMessage.objects.get().outcome, "inbox")
        self.client.post(f"{ROOT}por-clasificar/{message.pk}/descartar/", {"reason": "Publicidad"})
        self.assertEqual(MailMessage.objects.get().outcome, "discarded")
        self.assertFalse(Communication.objects.exists())

    def test_communication_detail_says_it_came_by_mail(self) -> None:
        MailRule.objects.create(
            org=self.c.org, name="Todo de la interventoría", priority=1,
            party_domain="interventoria.com", project=self.c.project, type=self.c.informe,
            action="file", created_by=self.c.admin,
        )  # fmt: skip
        self.w.mailbox.folders["INBOX"].add(1, eml(), date(2026, 3, 17))
        sync_account(
            ingest_context(self.c.org.pk), self.w.account.pk, force=True, **self.w.run_kwargs()
        )
        communication = Communication.objects.get()
        page = self.client.get(f"{self.project_root}{communication.pk}/")
        self.assertContains(page, "Llegó por correo")
        self.assertContains(page, "regla «Todo de la interventoría»")
        self.assertContains(page, "Ingesta de correo")

    @override_settings(SUNO_MAIL_SECRET_KEYS="")
    def test_without_a_key_the_page_says_so(self) -> None:
        page = self.client.get(CONFIG + "cuentas/")
        self.assertContains(page, "Ingesta no configurada")
        self.assertNotContains(page, "Vincular una cuenta")


@skip_without_db
class MailPermissionTests(TestCase):
    def setUp(self) -> None:
        with_mail_settings(self)
        self.w = mail_world()
        self.c = self.w.corr

    def test_accounts_and_rules_only_for_the_organization_manager(self) -> None:
        for user in (self.c.contributor, self.c.viewer):
            self.client.force_login(user)
            for url in (CONFIG + "cuentas/", CONFIG + "reglas/", CONFIG + "cuentas/nueva/"):
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(self.client.get(url).status_code, 403)
            page = self.client.get(ROOT + "por-clasificar/")
            self.assertEqual(page.status_code, 200)
            self.assertNotContains(page, "Cuentas de correo")

    def test_file_link_only_for_who_can_file(self) -> None:
        """Regresión (revisión de C2): el Visor veía "Radicar" sin poder radicar en ninguna obra."""
        inbox_message(self.c, self.w.account, proposed_project=self.c.project, files=FILES)
        self.client.force_login(self.c.viewer)
        page = self.client.get(ROOT + "por-clasificar/")
        self.assertContains(page, "Solicitud de información")
        self.assertNotContains(page, "/radicar/")
        self.client.force_login(self.c.contributor)
        self.assertContains(self.client.get(ROOT + "por-clasificar/"), "/radicar/")

    def test_cross_organization_access_is_a_404(self) -> None:
        message = inbox_message(self.c, self.w.account, files=FILES)
        rule = MailRule.objects.create(
            org=self.c.org, name="R", priority=1, party_domain="x.co", project=self.c.project,
            type=self.c.oficio, action="inbox", created_by=self.c.admin,
        )  # fmt: skip
        other = mail_world("Ajena").corr
        self.client.force_login(other.admin)
        for url in (
            f"{CONFIG}cuentas/{self.w.account.pk}/",
            f"{CONFIG}reglas/{rule.pk}/editar/",
            f"{ROOT}por-clasificar/{message.pk}/radicar/",
            f"{CONFIG}reglas/nueva/?correo={message.pk}",
            f"/plataforma/proyectos/{other.project.pk}/correspondencia/nueva/?correo={message.pk}",
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 404)
        for url, payload in (
            (f"{CONFIG}cuentas/{self.w.account.pk}/accion/", {"accion": "pausar"}),
            (f"{CONFIG}reglas/{rule.pk}/mover/", {"hacia": "abajo"}),
            (f"{ROOT}por-clasificar/{message.pk}/descartar/", {"reason": "Publicidad"}),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.post(url, payload).status_code, 404)
        self.assertEqual(MailAccount.objects.get(pk=self.w.account.pk).status, "active")
        self.assertEqual(MailMessage.objects.get(pk=message.pk).outcome, "inbox")

    def test_the_admin_never_shows_the_secret(self) -> None:
        from django.contrib.admin.sites import site

        for model in (MailAccount, MailMessage, MailRule):
            self.assertFalse(site._registry[model].has_change_permission(mock.Mock()))  # noqa: SLF001
        self.assertIn("secret", site._registry[MailAccount].exclude or ())  # noqa: SLF001
