"""Correspondencia C2, spec 4.1: contraseñas cifradas, rotación de llaves y sin llave."""

from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from django.test import SimpleTestCase, override_settings

from suno.correspondence.mail_secrets import (
    MailSecretError,
    decrypt_secret,
    encrypt_secret,
    ingest_configured,
    rotate_secret,
)

NEW = Fernet.generate_key().decode()
OLD = Fernet.generate_key().decode()
ACCOUNT = uuid.uuid4()


class SecretReprTests(SimpleTestCase):
    def test_the_password_does_not_show_in_repr_or_frame_dumps(self) -> None:
        """Regresión (revisión de C2): la contraseña descifrada viajaba en los volcados de
        variables de un error (Sentry)."""
        import traceback

        from suno.correspondence.mail_secrets import Secret

        with override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE=""):
            secret = decrypt_secret(ACCOUNT, encrypt_secret(ACCOUNT, "Clave-Muy-Secreta"))
        self.assertIsInstance(secret, Secret)
        self.assertEqual(secret, "Clave-Muy-Secreta")
        self.assertEqual(f"{secret}", "Clave-Muy-Secreta")
        self.assertNotIn("Clave-Muy-Secreta", repr(secret))
        self.assertNotIn("Clave-Muy-Secreta", repr({"password": secret}))

        def fails(password: str) -> None:
            raise RuntimeError("x")

        try:
            fails(secret)
        except RuntimeError as exc:
            dump = "".join(
                traceback.TracebackException.from_exception(exc, capture_locals=True).format()
            )
        self.assertIn("Secret(***)", dump)
        self.assertNotIn("Clave-Muy-Secreta", dump)


class MailSecretTests(SimpleTestCase):
    @override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="")
    def test_round_trip_and_the_text_is_not_the_password(self) -> None:
        token = encrypt_secret(ACCOUNT, "contraseña-ñ")
        self.assertNotIn(b"contrase", token)
        self.assertEqual(decrypt_secret(ACCOUNT, token), "contraseña-ñ")
        self.assertEqual(decrypt_secret(ACCOUNT, memoryview(token)), "contraseña-ñ")

    @override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="")
    def test_a_secret_copied_to_another_account_does_not_decrypt(self) -> None:
        token = encrypt_secret(ACCOUNT, "x")
        with self.assertRaises(MailSecretError):
            decrypt_secret(uuid.uuid4(), token)

    def test_rotation_new_key_first_old_key_still_decrypts(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS=OLD, SUNO_MAIL_SECRET_KEYS_FILE=""):
            old_token = encrypt_secret(ACCOUNT, "vieja")
        with override_settings(
            SUNO_MAIL_SECRET_KEYS=f"{NEW}, {OLD}", SUNO_MAIL_SECRET_KEYS_FILE=""
        ):
            self.assertEqual(decrypt_secret(ACCOUNT, old_token), "vieja")
            rotated = rotate_secret(old_token)
        with override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE=""):
            self.assertEqual(decrypt_secret(ACCOUNT, rotated), "vieja")
            with self.assertRaises(MailSecretError):
                decrypt_secret(ACCOUNT, old_token)

    def test_without_a_key_there_is_no_ingest(self) -> None:
        with override_settings(SUNO_MAIL_SECRET_KEYS="", SUNO_MAIL_SECRET_KEYS_FILE=""):
            self.assertFalse(ingest_configured())
            with self.assertRaises(MailSecretError):
                encrypt_secret(ACCOUNT, "x")
        with override_settings(
            SUNO_MAIL_SECRET_KEYS="no-es-una-llave", SUNO_MAIL_SECRET_KEYS_FILE=""
        ):
            self.assertFalse(ingest_configured())

    def test_the_file_wins_over_the_variable(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "llaves"
            path.write_text(f"{NEW}\n{OLD}\n", encoding="utf-8")
            with override_settings(SUNO_MAIL_SECRET_KEYS="", SUNO_MAIL_SECRET_KEYS_FILE=str(path)):
                self.assertTrue(ingest_configured())
                self.assertEqual(decrypt_secret(ACCOUNT, encrypt_secret(ACCOUNT, "a")), "a")
        with override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="/no/existe"):
            self.assertFalse(ingest_configured())

    @override_settings(SUNO_MAIL_SECRET_KEYS=NEW, SUNO_MAIL_SECRET_KEYS_FILE="")
    def test_errors_never_carry_the_password(self) -> None:
        with self.assertRaises(MailSecretError) as caught:
            decrypt_secret(ACCOUNT, b"basura")
        self.assertNotIn(NEW, str(caught.exception))
        with self.assertRaises(MailSecretError):
            decrypt_secret(ACCOUNT, b"")
