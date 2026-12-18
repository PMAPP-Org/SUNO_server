"""Brand integration must preserve access control and the OTP login form."""

from django.contrib.staticfiles import finders
from django.test import SimpleTestCase, override_settings


@override_settings(ALLOWED_HOSTS=["testserver"])
class BrandingTests(SimpleTestCase):
    def test_home_prioritizes_public_platform_and_keeps_admin_restricted(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "SUNO")
        self.assertContains(response, 'href="/plataforma/ingresar/"')
        self.assertContains(response, 'href="/admin/"')
        self.assertContains(response, "Administración")
        self.assertNotContains(response, 'width="1280"')
        self.assertContains(response, 'lang="es"')
        self.assertContains(response, "suno/css/web.css")
        self.assertContains(response, "topography/suno_banner_hero_derecha.svg")
        self.assertContains(response, "topography/topografia_05_laderas_diagonales.svg")
        self.assertNotContains(response, "suno/brand/topography.png")
        self.assertRedirects(
            self.client.get("/admin/"), "/admin/login/?next=/admin/", fetch_redirect_response=False
        )

    def test_public_platform_has_its_own_login(self):
        response = self.client.get("/plataforma/ingresar/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ACCESO A LA PLATAFORMA")
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        form_html = response.content.decode().split("<form", 1)[1].split("</form>", 1)[0]
        self.assertIn('name="csrfmiddlewaretoken"', form_html)
        self.assertContains(response, "Acceso restringido para administración")
        self.assertNotContains(response, "Logo_Principal.png")
        self.assertContains(response, "topography/topografia_01_relieve_organico.svg")

    @override_settings(ADMIN_REQUIRE_OTP=True)
    def test_branded_login_keeps_csrf_password_and_otp(self):
        response = self.client.get("/admin/login/")
        self.assertContains(response, "suno/css/admin.css")
        self.assertNotContains(response, "suno/brand/Logo_Principal.png")
        for field in ("username", "password", "csrfmiddlewaretoken"):
            self.assertContains(response, f'name="{field}"')
        # django-otp >= 1.8 pide el código en un segundo paso, cuando la contraseña ya es
        # correcta (lo prueba `test_admin_mfa`); el primer formulario no lo muestra.
        self.assertNotContains(response, 'name="otp_token"')

    @override_settings(ADMIN_REQUIRE_OTP=False)
    def test_temporary_mfa_exception_remains_visible(self):
        response = self.client.get("/admin/login/")
        self.assertContains(response, "EXC-003")
        self.assertNotContains(response, 'name="otp_token"')

    def test_brand_assets_are_discoverable_by_collectstatic(self):
        for asset in (
            "css/tokens.css",
            "css/web.css",
            "css/admin.css",
            "fonts/InterVariable.woff2",
            "fonts/LICENSE.txt",
            "brand/Logo_Principal.png",
            "brand/Logo_CabezaSinCirculo.png",
            "brand/Icon_App.png",
            "brand/topography/suno_banner_hero_derecha.svg",
            "brand/topography/suno_fondo_esquinas.svg",
            "brand/topography/topografia_01_relieve_organico.svg",
            "brand/topography/topografia_05_laderas_diagonales.svg",
        ):
            with self.subTest(asset=asset):
                self.assertIsNotNone(finders.find(f"suno/{asset}"))
