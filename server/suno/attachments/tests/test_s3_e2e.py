"""`S3BlobStore` de punta a punta contra un servidor S3 **real** (issue #21).

`test_blobstore.py` prueba la firma de botocore sin red y el resto del
adaptador con un doble del cliente; `test_presign_commit.py` prueba la
verificación del commit contra `LocalFsBlobStore`. Ninguno de los dos puede
decir si un servidor S3 de verdad hace lo que el commit da por supuesto:

- acepta la URL prefirmada de `PUT` con `x-amz-checksum-sha256` firmado;
- **rechaza** ese `PUT` si los bytes no tienen el SHA-256 firmado;
- devuelve el checksum que calculó en el `HEAD` con `ChecksumMode=ENABLED`.

Si el servidor no hace lo tercero, el commit rechaza todos los adjuntos
("checksum no certificado"); si no hace lo segundo, la garantía de contenido
direccionado depende solo del commit. Estos tests lo comprueban contra el S3
de desarrollo (SeaweedFS, `infra/docker-compose.override.dev.yml`) en el job
`s3-e2e` de `.github/workflows/backend.yml`, y sirven igual contra R2.

**Se saltan si no hay servidor**: sin `SUNO_S3_E2E_ENDPOINT` (lo normal en
`infra/scripts/test_docker.sh` y en el job `lint-and-test`) no hacen nada.
Con `SUNO_REQUIRE_S3=1` (lo que fija el job `s3-e2e`), un servidor ausente o
inalcanzable es un fallo, no un skip: igual que `SUNO_REQUIRE_DB`.

Variables: `SUNO_S3_E2E_ENDPOINT`, `SUNO_S3_E2E_ACCESS_KEY_ID`,
`SUNO_S3_E2E_SECRET_ACCESS_KEY`, `SUNO_S3_E2E_BUCKET` (por defecto
`suno-e2e`, se crea si no existe) y `SUNO_S3_E2E_REGION` (por defecto `auto`,
como R2).
"""

from __future__ import annotations

import os
import secrets
import tempfile
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from django.test import SimpleTestCase, TestCase, override_settings

from suno.attachments.blobstore import BlobStoreError, ObjectNotFound
from suno.attachments.s3 import S3BlobStore, S3Config
from suno.core.models import Blob, Role

from .factories import (
    JPEG_BYTES,
    JPEG_MIME,
    PNG_MIME,
    build_scenario,
    commit_url,
    digest_of,
    presign_body,
)

ENDPOINT_ENV = "SUNO_S3_E2E_ENDPOINT"
REQUIRE_S3_ENV = "SUNO_REQUIRE_S3"
PRESIGN_URL = "/v1/attachments/presign"


def _config() -> S3Config | None:
    endpoint = os.environ.get(ENDPOINT_ENV, "").strip()
    if not endpoint:
        return None
    return S3Config(
        bucket=os.environ.get("SUNO_S3_E2E_BUCKET", "suno-e2e"),
        endpoint_url=endpoint,
        access_key_id=os.environ.get("SUNO_S3_E2E_ACCESS_KEY_ID", ""),
        secret_access_key=os.environ.get("SUNO_S3_E2E_SECRET_ACCESS_KEY", ""),
        region=os.environ.get("SUNO_S3_E2E_REGION", "auto"),
        use_path_style=True,
    )


CONFIG = _config()


def _probe() -> str | None:
    """`None` si el servidor responde y el bucket existe (lo crea si falta)."""
    if CONFIG is None:
        return f"Sin servidor S3 para la prueba de punta a punta ({ENDPOINT_ENV} vacío)."
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3",
        endpoint_url=CONFIG.endpoint_url,
        aws_access_key_id=CONFIG.access_key_id,
        aws_secret_access_key=CONFIG.secret_access_key,
        region_name=CONFIG.region,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            read_timeout=10,
            retries={"max_attempts": 2},
        ),
    )
    try:
        names = {bucket["Name"] for bucket in client.list_buckets().get("Buckets", ())}
        if CONFIG.bucket not in names:
            client.create_bucket(Bucket=CONFIG.bucket)
    except Exception as exc:  # noqa: BLE001 — cualquier fallo de conexión sirve
        return f"S3 en {CONFIG.endpoint_url} no utilizable ({type(exc).__name__}: {exc})"
    return None


#: `None` cuando hay servidor S3; si no, el motivo legible del skip.
SKIP_REASON: str | None = _probe()

if SKIP_REASON is not None and os.environ.get(REQUIRE_S3_ENV) == "1":
    raise RuntimeError(
        f"{REQUIRE_S3_ENV}=1 exige un servidor S3 alcanzable y no lo está. {SKIP_REASON} "
        "Revisa el paso que lo levanta en el job s3-e2e de .github/workflows/backend.yml."
    )

skip_without_s3 = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")


# La BD de test solo se crea si hay S3: sin servidor, el módulo entero se
# salta y `test_docker.sh` no paga la copia de la plantilla.
def setUpModule() -> None:
    if SKIP_REASON is None:
        from suno.core.tests.dbsupport import setup_test_database

        setup_test_database()


def tearDownModule() -> None:
    if SKIP_REASON is None:
        from suno.core.tests.dbsupport import teardown_test_database

        teardown_test_database()


def _unique_jpeg() -> bytes:
    """Un JPEG que pasa el sniffing y cuyo hash no se repite entre ejecuciones.

    El bucket es direccionado por contenido y sobrevive a la prueba en local:
    con bytes fijos, la segunda ejecución encontraría el objeto de la primera
    y un `PUT` rechazado parecería aceptado.
    """
    return JPEG_BYTES + secrets.token_bytes(64)


def _http(
    method: str, url: str, *, data: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes, Any]:
    """Lo que haría el dispositivo: HTTP plano contra la URL firmada, sin boto3."""
    request = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return int(response.status), response.read(), response.headers
    except urllib.error.HTTPError as exc:
        with exc:
            return int(exc.code), exc.read(), exc.headers


@skip_without_s3
class S3AdapterAgainstRealServerTests(SimpleTestCase):
    """El adaptador solo, sin BD: lo que el commit da por supuesto del store."""

    def setUp(self) -> None:
        assert CONFIG is not None  # garantizado por `skip_without_s3`
        self.store = S3BlobStore(CONFIG)

    def _forget(self, digest: str) -> None:
        self.addCleanup(self.store.delete, digest)

    def test_presigned_put_with_checksum_is_certified_by_head(self) -> None:
        data = _unique_jpeg()
        digest = digest_of(data)
        self._forget(digest)
        upload = self.store.presign_upload(
            sha256=digest, size=len(data), mime=JPEG_MIME, expires_in=300
        )

        status, _, _ = _http("PUT", upload.url, data=data, headers=dict(upload.required_headers))
        self.assertEqual(status, 200)

        head = self.store.head(digest)
        self.assertEqual(head.size, len(data))
        self.assertEqual(head.content_type, JPEG_MIME)
        # Lo que certifica el store, no lo que dijo el cliente: sin esto el
        # commit rechazaría el adjunto por "checksum no certificado".
        self.assertEqual(head.sha256, digest)
        self.assertEqual(self.store.read_prefix(digest, 3), data[:3])

    def test_put_whose_bytes_do_not_match_the_signed_checksum_is_rejected(self) -> None:
        """Mismo tamaño, mismas cabeceras firmadas, otros bytes: el store dice que no."""
        signed = _unique_jpeg()
        digest = digest_of(signed)
        self._forget(digest)
        upload = self.store.presign_upload(
            sha256=digest, size=len(signed), mime=JPEG_MIME, expires_in=300
        )
        forged = JPEG_BYTES + secrets.token_bytes(len(signed) - len(JPEG_BYTES))

        status, _, _ = _http("PUT", upload.url, data=forged, headers=dict(upload.required_headers))
        self.assertEqual(status, 400)
        with self.assertRaises(ObjectNotFound):
            self.store.head(digest)

    def test_changing_a_signed_header_invalidates_the_url(self) -> None:
        data = _unique_jpeg()
        digest = digest_of(data)
        self._forget(digest)
        upload = self.store.presign_upload(
            sha256=digest, size=len(data), mime=JPEG_MIME, expires_in=300
        )
        headers = {**upload.required_headers, "Content-Type": PNG_MIME}

        status, _, _ = _http("PUT", upload.url, data=data, headers=headers)
        self.assertEqual(status, 403)
        with self.assertRaises(ObjectNotFound):
            self.store.head(digest)

    def test_presigned_download_serves_the_bytes_with_the_generated_name(self) -> None:
        data = _unique_jpeg()
        digest = digest_of(data)
        self._forget(digest)
        upload = self.store.presign_upload(
            sha256=digest, size=len(data), mime=JPEG_MIME, expires_in=300
        )
        _http("PUT", upload.url, data=data, headers=dict(upload.required_headers))

        url = self.store.presign_download(
            sha256=digest, expires_in=300, mime=JPEG_MIME, filename="adjunto.jpg"
        )
        status, body, headers = _http("GET", url)
        self.assertEqual(status, 200)
        self.assertEqual(body, data)
        self.assertEqual(headers.get("Content-Type"), JPEG_MIME)
        self.assertIn('filename="adjunto.jpg"', headers.get("Content-Disposition", ""))

    def test_server_side_put_is_verified_against_its_checksum(self) -> None:
        """`put_blob` (subidas desde la web): el store recalcula y certifica el hash."""
        data = _unique_jpeg()
        digest = digest_of(data)
        self._forget(digest)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "soporte.jpg"
            path.write_bytes(data)
            self.store.put_blob(sha256=digest, path=str(path), size=len(data), mime=JPEG_MIME)

            liar = digest_of(_unique_jpeg())
            self._forget(liar)
            with self.assertRaises(BlobStoreError):
                self.store.put_blob(sha256=liar, path=str(path), size=len(data), mime=JPEG_MIME)

        self.assertEqual(self.store.head(digest).sha256, digest)
        with self.assertRaises(ObjectNotFound):
            self.store.head(liar)

    def test_listing_and_idempotent_delete(self) -> None:
        data = _unique_jpeg()
        digest = digest_of(data)
        self._forget(digest)
        upload = self.store.presign_upload(
            sha256=digest, size=len(data), mime=JPEG_MIME, expires_in=300
        )
        _http("PUT", upload.url, data=data, headers=dict(upload.required_headers))

        listed = {obj.sha256: obj.size for obj in self.store.list_objects()}
        self.assertEqual(listed.get(digest), len(data))

        self.store.delete(digest)
        self.store.delete(digest)  # borrar lo que ya no está no es un error
        with self.assertRaises(ObjectNotFound):
            self.store.head(digest)


@skip_without_s3
class CommitAgainstRealServerTests(TestCase):
    """El carril completo por la API: presign → PUT del dispositivo → commit."""

    def setUp(self) -> None:
        from suno.core.tests.dbsupport import SKIP_REASON as DB_SKIP_REASON

        if DB_SKIP_REASON is not None:
            self.skipTest(DB_SKIP_REASON)
        assert CONFIG is not None  # garantizado por `skip_without_s3`
        overrides = override_settings(
            STORAGE_BACKEND="s3",
            STORAGE_S3_ENDPOINT_URL=CONFIG.endpoint_url,
            STORAGE_S3_ACCESS_KEY_ID=CONFIG.access_key_id,
            STORAGE_S3_SECRET_ACCESS_KEY=CONFIG.secret_access_key,
            STORAGE_S3_BUCKET_NAME=CONFIG.bucket,
            STORAGE_S3_REGION=CONFIG.region,
            STORAGE_S3_USE_PATH_STYLE=True,
        )
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.store = S3BlobStore(CONFIG)
        self.scenario = build_scenario(
            role=Role.FIELD_AGENT, username=f"agente-{uuid.uuid4().hex[:8]}"
        )

    def _post(self, url: str, body: dict[str, Any]) -> Any:
        return self.scenario.client.post(
            url, data=body, content_type="application/json", **self.scenario.auth()
        )

    def _presign(self, data: bytes) -> dict[str, Any]:
        response = self._post(PRESIGN_URL, presign_body(data=data, mime=JPEG_MIME))
        self.assertEqual(response.status_code, 200)
        body: dict[str, Any] = response.json()
        self.assertFalse(body["already_present"])
        self.addCleanup(self.store.delete, digest_of(data))
        return body

    def test_presign_put_head_commit(self) -> None:
        data = _unique_jpeg()
        digest = digest_of(data)
        ticket = self._presign(data)

        status, _, _ = _http(
            "PUT", ticket["upload_url"], data=data, headers=ticket["required_headers"]
        )
        self.assertEqual(status, 200)

        response = self._post(commit_url(digest), {"size": len(data), "mime": JPEG_MIME})
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["sha256"], digest)
        self.assertTrue(Blob.objects.filter(pk=digest, size=len(data)).exists())

        again = self._post(commit_url(digest), {"size": len(data), "mime": JPEG_MIME})
        self.assertEqual(again.status_code, 201)
        self.assertEqual(Blob.objects.filter(pk=digest).count(), 1)

    def test_a_put_with_the_wrong_checksum_never_becomes_a_blob(self) -> None:
        signed = _unique_jpeg()
        digest = digest_of(signed)
        ticket = self._presign(signed)
        forged = JPEG_BYTES + secrets.token_bytes(len(signed) - len(JPEG_BYTES))

        status, _, _ = _http(
            "PUT", ticket["upload_url"], data=forged, headers=ticket["required_headers"]
        )
        self.assertEqual(status, 400)

        response = self._post(commit_url(digest), {"size": len(signed), "mime": JPEG_MIME})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "not_found")
        self.assertFalse(Blob.objects.filter(pk=digest).exists())
