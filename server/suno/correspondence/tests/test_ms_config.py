"""Correspondencia C3, spec 2.1: cuándo está configurado el proveedor Microsoft y con qué
dirección vuelve."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from suno.correspondence.ms_config import load_config, microsoft_configured, public_origin

from .mail_factories import KEY

APP_ID = "-".join(("1" * 8, "2" * 4, "3" * 4, "4" * 4, "5" * 12))
APP_KEY = " ".join(("valor", "de", "prueba"))
ORIGIN = "https://registros.ejemplo.com"


def configured(**extra: Any) -> Any:
    values: dict[str, Any] = {
        "SUNO_MAIL_SECRET_KEYS": KEY,
        "SUNO_MAIL_SECRET_KEYS_FILE": "",
        "SUNO_MS_CLIENT_ID": APP_ID,
        "SUNO_MS_CLIENT_SECRET": APP_KEY,
        "SUNO_MS_CLIENT_SECRET_FILE": "",
        "SUNO_PUBLIC_ORIGIN": ORIGIN,
    }
    values.update(extra)
    return override_settings(**values)


class ConfigTests(SimpleTestCase):
    def test_complete(self) -> None:
        with configured():
            config = load_config()
            self.assertTrue(microsoft_configured())
        assert config is not None
        self.assertEqual(
            config.redirect_uri, f"{ORIGIN}/plataforma/correspondencia/microsoft/retorno/"
        )
        self.assertEqual(
            config.admin_redirect_uri, f"{ORIGIN}/plataforma/correspondencia/microsoft/aprobacion/"
        )
        self.assertNotIn(APP_KEY, repr(config))

    def test_anything_missing_is_not_configured(self) -> None:
        cases: list[dict[str, str]] = [
            {"SUNO_MS_CLIENT_ID": ""},
            {"SUNO_MS_CLIENT_ID": "no-es-un-guid"},
            {"SUNO_MS_CLIENT_SECRET": ""},
            {"SUNO_MS_CLIENT_SECRET_FILE": "/no/existe"},
            {"SUNO_PUBLIC_ORIGIN": ""},
            {"SUNO_PUBLIC_ORIGIN": "http://registros.ejemplo.com"},
            {"SUNO_MAIL_SECRET_KEYS": ""},
        ]
        for case in cases:
            with self.subTest(case=case), configured(**case):
                self.assertFalse(microsoft_configured())

    def test_the_file_wins_over_the_inline_value(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "ms"
            path.write_text("otra\n", encoding="utf-8")
            with configured(SUNO_MS_CLIENT_SECRET_FILE=str(path)):
                config = load_config()
        assert config is not None
        self.assertEqual(str(config.client_secret), "otra")


class OriginTests(unittest.TestCase):
    def test_public_origin(self) -> None:
        cases = {
            "https://Registros.Ejemplo.com/": "https://registros.ejemplo.com",
            "https://registros.ejemplo.com:8443": "https://registros.ejemplo.com:8443",
            "http://localhost:8000": "http://localhost:8000",
            "https://localhost": "https://localhost",
            # Revisión de C3: el puerto por defecto no se escribe (Microsoft compara el texto).
            "https://registros.ejemplo.com:443": "https://registros.ejemplo.com",
            "http://localhost:80": "http://localhost",
            "http://registros.ejemplo.com": "",
            "https://:80": "",
            "https://x.co/ruta": "",
            "https://u:p@x.co": "",
            "https://x.co?a=1": "",
            "https://x.co:puerto": "",
            "x.co": "",
            "": "",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(public_origin(value), expected)


class SessionCookieTests(SimpleTestCase):
    def test_the_session_survives_the_return_from_microsoft(self) -> None:
        """El retorno es una navegación `GET` desde otro sitio: con `Strict` llegaría sin la
        cookie y la conexión no se podría comprobar."""
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
