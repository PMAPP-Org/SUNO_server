"""Correspondencia C3, spec 2, 4 y 6: las páginas de Microsoft, de punta a punta y con Microsoft
simulado."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any
from unittest import mock, skipUnless
from urllib.parse import parse_qs, urlsplit

from django.test import Client, TestCase, override_settings
from django.urls import reverse

from suno.core.access import SectionRole
from suno.core.models import MailAccount, MailOAuthFlow
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence.ms_config import ADMIN_PATH, CALLBACK_PATH
from suno.correspondence.ms_identity import APP_UNAVAILABLE
from suno.correspondence.ms_views import TEXTS

from .factories import TODAY, corr_world, grant_correspondence
from .ms_factories import make_microsoft, with_microsoft_settings
from .ms_fake import FakeMicrosoft
from .test_ms_config import APP_KEY

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = skipUnless(SKIP_REASON is None, SKIP_REASON or "")

ROOT = "/plataforma/correspondencia/"
#: Cuentas y reglas: ⚙ Configuración ▸ De la organización ▸ Correspondencia (ADR-0057).
CONFIG = "/plataforma/configuracion/correspondencia/"


@skip_without_db
class MicrosoftPagesTests(TestCase):
    def setUp(self) -> None:
        logging.getLogger("suno.correspondence").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("suno.correspondence").setLevel, logging.NOTSET)
        with_microsoft_settings(self)
        self.c = corr_world()
        self.ms = FakeMicrosoft()
        patcher = mock.patch("suno.correspondence.ms_http.default_transport", self.ms.transport)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.account = make_microsoft(self.c, self.ms, connected=False)
        self.client.force_login(self.c.admin)

    def start(self, client: Client | None = None) -> dict[str, str]:
        response = (client or self.client).post(f"{CONFIG}cuentas/{self.account.pk}/conectar/")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response["Location"]).hostname, "login.microsoftonline.com")
        self.private(response)
        sent = {k: v[0] for k, v in parse_qs(urlsplit(response["Location"]).query).items()}
        self.ms.nonce = sent["nonce"]
        return sent

    def back(self, sent: dict[str, str], client: Client | None = None, **params: str) -> Any:
        values = {"code": "codigo-bueno", "state": sent["state"], **params}
        return (client or self.client).get(CALLBACK_PATH, values)

    def private(self, response: Any) -> None:
        self.assertEqual(response["Referrer-Policy"], "no-referrer")
        self.assertIn("no-store", response["Cache-Control"])

    def form(self, **values: Any) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "provider": "microsoft", "address": "nueva@constructora.com", "mode": "dedicated",
            "default_project": "", "since": (TODAY - timedelta(days=10)).isoformat(),
            "accion": "guardar",
        }  # fmt: skip
        return {**fields, **values}

    def test_the_registered_paths(self) -> None:
        self.assertEqual(reverse("correspondence_org:ms_callback"), CALLBACK_PATH)
        self.assertEqual(reverse("correspondence_org:ms_admin_done"), ADMIN_PATH)

    def test_connect_end_to_end(self) -> None:
        page = self.client.get(CONFIG + "cuentas/")
        self.assertContains(page, "Sin conectar")
        self.assertContains(page, "Conectar con Microsoft")
        response = self.back(self.start())
        self.private(response)
        clean = response["Location"]
        self.assertNotIn("code", clean)
        self.assertNotIn("state", clean)
        result = self.client.get(clean)
        self.private(result)
        self.assertContains(result, "Cuenta conectada")
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "active")
        page = self.client.get(CONFIG + "cuentas/")
        self.assertNotContains(page, "onectar con Microsoft")
        self.assertNotContains(page, "Volver a conectar")

    def test_every_result_has_its_page(self) -> None:
        self.start()
        flow = MailOAuthFlow.objects.get()
        for result, text in TEXTS.items():
            with self.subTest(result=result):
                MailOAuthFlow.objects.update(result=str(result))
                page = self.client.get(f"{ROOT}microsoft/resultado/{flow.pk}/")
                self.assertContains(page, text.title)
                self.assertEqual("/adminconsent?" in page.content.decode(), text.admin)
        self.assertContains(self.client.get(f"{ROOT}microsoft/resultado/"), "La conexión venció")

    def test_the_text_of_microsoft_is_never_shown(self) -> None:
        response = self.back(
            self.start(), error="access_denied", error_description="AADSTS65004 <b>texto</b>"
        )
        page = self.client.get(response["Location"])
        self.assertContains(page, "No se conectó la cuenta")
        self.assertNotContains(page, "AADSTS")
        self.assertNotContains(page, "<b>texto")

    def test_without_a_session_the_code_does_not_travel_to_the_login(self) -> None:
        sent = self.start()
        response = self.back(sent, Client())
        self.assertEqual(response["Location"], f"{ROOT}microsoft/resultado/")
        login = Client().get(response["Location"])
        self.assertIn("/ingresar/", login["Location"])
        self.assertNotIn("codigo", login["Location"])
        self.assertEqual(self.ms.requests, [])

    def test_another_session_of_the_same_user(self) -> None:
        sent = self.start()
        other = Client()
        other.force_login(self.c.admin)
        self.assertEqual(self.back(sent, other)["Location"], f"{ROOT}microsoft/resultado/")
        self.assertEqual(self.ms.requests, [])
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "pending")

    def test_only_the_manager_and_only_with_post(self) -> None:
        url = f"{CONFIG}cuentas/{self.account.pk}/conectar/"
        self.assertEqual(self.client.get(url).status_code, 405)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.c.admin)
        self.assertEqual(strict.post(url).status_code, 403)
        self.client.force_login(self.c.contributor)
        self.assertEqual(self.client.post(url).status_code, 403)
        self.client.force_login(corr_world("Ajena").admin)
        self.assertEqual(self.client.post(url).status_code, 404)
        self.assertFalse(MailOAuthFlow.objects.exists())

    def test_the_result_of_another_user_or_organization_is_a_404(self) -> None:
        self.back(self.start())
        url = f"{ROOT}microsoft/resultado/{MailOAuthFlow.objects.get().pk}/"
        self.client.force_login(corr_world("Ajena").admin)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_who_lost_the_role_still_sees_why(self) -> None:
        # Revisión de C3: la página «Ya no puedes conectar cuentas» es justo para quien perdió el
        # rol de gestor; antes le daba 403.
        grant_correspondence(self.c, self.c.contributor, SectionRole.MANAGER)
        self.client.force_login(self.c.contributor)
        sent = self.start()
        grant_correspondence(self.c, self.c.contributor, SectionRole.CONTRIBUTOR)
        response = self.back(sent)
        page = self.client.get(response["Location"])
        self.assertContains(page, "Ya no puedes conectar cuentas")
        self.assertNotContains(page, "/conectar/")
        self.assertNotContains(page, "/cuentas/")
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "pending")
        self.client.force_login(self.c.admin)
        self.assertEqual(self.client.get(response["Location"]).status_code, 404)

    def test_the_administrator_page_is_public_and_changes_nothing(self) -> None:
        for query, text in (
            ({"admin_consent": "True", "tenant": "<script>x"}, "Puedes cerrar esta página"),
            ({"error": "access_denied"}, "no se completó"),
        ):
            with self.subTest(query=query), self.assertNumQueries(0):
                page = Client().get(ADMIN_PATH, query)
                self.private(page)
                self.assertContains(page, text)
                self.assertNotContains(page, "<script>x")
        self.assertEqual(MailAccount.objects.get(pk=self.account.pk).status, "pending")

    def test_the_form_for_microsoft(self) -> None:
        page = self.client.post(CONFIG + "cuentas/nueva/", self.form(accion="precargar"))
        self.assertContains(page, "Es un buzón compartido")
        for name in ("host", "security", "username", "password", "sent_folder"):
            self.assertNotContains(page, f'name="{name}"')
        page = self.client.post(
            CONFIG + "cuentas/nueva/", self.form(accion="precargar", provider="gmail")
        )
        self.assertContains(page, 'name="host"')
        self.assertNotContains(page, "Es un buzón compartido")
        response = self.client.post(CONFIG + "cuentas/nueva/", self.form(is_shared="on"))
        self.assertRedirects(response, CONFIG + "cuentas/", fetch_redirect_response=False)
        account = MailAccount.objects.get(address="nueva@constructora.com")
        self.assertEqual((account.status, account.is_shared), ("pending", True))

    def test_probe_from_the_form(self) -> None:
        url = f"{CONFIG}cuentas/{self.account.pk}/"
        new = self.client.post(CONFIG + "cuentas/nueva/", self.form(accion="probar"))
        self.assertContains(new, "Guarda la cuenta")
        self.back(self.start())
        page = self.client.post(url, self.form(address=self.account.address, accion="probar"))
        self.assertContains(page, "Conexión correcta")
        self.assertContains(page, "Recibidos")

    def test_the_list_by_state(self) -> None:
        self.back(self.start())
        accounts = MailAccount.objects.filter(pk=self.account.pk)
        accounts.update(status="paused", secret=b"", last_error="Microsoft retiró el permiso")
        page = self.client.get(CONFIG + "cuentas/")
        self.assertContains(page, "Volver a conectar")
        self.assertNotContains(page, 'value="reanudar"')
        accounts.update(secret=b"x", is_shared=True, ms_username="ana@constructora.com")
        page = self.client.get(CONFIG + "cuentas/")
        self.assertContains(page, 'value="reanudar"')
        self.assertContains(page, "Conectada por ana@constructora.com")
        accounts.update(status="active", last_error=APP_UNAVAILABLE)
        self.assertContains(
            self.client.get(CONFIG + "cuentas/"), "La conexión con Microsoft no está disponible"
        )
        page = self.client.post(
            f"{CONFIG}cuentas/{self.account.pk}/accion/", {"accion": "desactivar"}, follow=True
        )
        self.assertContains(page, "También puedes retirarlo en Microsoft")

    def test_not_configured(self) -> None:
        with override_settings(SUNO_MS_CLIENT_ID=""):
            page = self.client.get(CONFIG + "cuentas/")
            self.assertContains(page, "Microsoft: no configurado")
            self.assertNotContains(page, "Conectar con Microsoft")
            self.assertContains(
                self.client.get(CONFIG + "cuentas/nueva/"), "Outlook (no configurado)"
            )
            page = self.client.post(CONFIG + "cuentas/nueva/", self.form())
            self.assertContains(page, "no está configurado")
            response = self.client.post(f"{CONFIG}cuentas/{self.account.pk}/conectar/", follow=True)
            self.assertContains(response, "no está configurado")

    def test_nothing_secret_in_the_pages(self) -> None:
        self.back(self.start())
        secret = bytes(MailAccount.objects.get(pk=self.account.pk).secret).decode()
        for url in (CONFIG + "cuentas/", f"{CONFIG}cuentas/{self.account.pk}/"):
            page = self.client.get(url)
            for value in (secret, "renueva-", APP_KEY, self.ms.oid, self.ms.tenant):
                self.assertNotContains(page, value)
