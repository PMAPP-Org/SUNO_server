"""Correspondencia C1, spec 1.3 y 3, ⚑D8–⚑D10: carga, token, registro, GC y descarga."""

from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone

from suno.attachments.services import collect_unconfirmed_uploads
from suno.attachments.storage import get_blob_store
from suno.core.models import OCTET_STREAM, Blob, CommunicationFile
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)
from suno.correspondence import files
from suno.correspondence.common import CorrespondenceRejected
from suno.correspondence.files import (
    load_upload,
    original_kind,
    register_staged,
    sign_upload,
    stage_original,
    verify_staged,
)

from .factories import PDF, corr_world, sample_eml

setUpModule = setup_test_database
tearDownModule = teardown_test_database
skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 24


class OriginalKindTests(unittest.TestCase):
    def test_kinds(self) -> None:
        self.assertEqual(original_kind("oficio.PDF", PDF), "pdf")
        self.assertEqual(original_kind("correo.msg", OLE), "msg")
        self.assertEqual(original_kind("correo.eml", b"From: a@b.co"), "eml")
        for name, data in (
            ("foto.png", b"\x89PNG\r\n\x1a\n"),
            ("x.msg", b"no ole"),
            ("a.txt", b"x"),
        ):
            with self.subTest(name=name), self.assertRaises(CorrespondenceRejected):
                original_kind(name, data)


@skip_without_db
class StageTests(TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        overrides = override_settings(STORAGE_BACKEND="localfs", STORAGE_LOCAL_ROOT=self._tmp.name)
        overrides.enable()
        self.addCleanup(overrides.disable)
        self.w = corr_world()

    def upload(self, name: str, data: bytes) -> SimpleUploadedFile:
        return SimpleUploadedFile(name, data)

    def test_an_eml_stages_the_original_and_its_attachments_without_blob_rows(self) -> None:
        staged = stage_original(self.upload("correo.eml", sample_eml()), "correo.eml")
        self.assertEqual(staged.kind, "eml")
        self.assertEqual(staged.parsed.subject if staged.parsed else "", "Solicitud de información")
        roles = [(f.role, f.name, f.mime) for f in staged.files]
        self.assertEqual(
            roles,
            [
                ("original", "correo.eml", OCTET_STREAM),
                ("attachment", "oficio.pdf", "application/pdf"),
            ],
        )
        store = get_blob_store()
        for f in staged.files:
            self.assertEqual(store.head(f.sha256).size, f.size)
        self.assertFalse(Blob.objects.filter(pk__in=[f.sha256 for f in staged.files]).exists())

    def test_a_pdf_original(self) -> None:
        staged = stage_original(self.upload("oficio.pdf", PDF), "oficio.pdf")
        self.assertEqual((staged.kind, staged.parsed, len(staged.files)), ("pdf", None, 1))
        self.assertEqual(staged.files[0].content_type, "application/pdf")

    def test_a_broken_eml_and_the_size_limit(self) -> None:
        with self.assertRaises(CorrespondenceRejected) as caught:
            stage_original(self.upload("x.eml", b"hola"), "x.eml")
        self.assertIn("no es un correo", caught.exception.errors[0])
        with (
            mock.patch.object(files, "MAX_EML_BYTES", 10),
            self.assertRaises(CorrespondenceRejected),
        ):
            stage_original(self.upload("oficio.pdf", PDF), "oficio.pdf")

    def test_verify_and_register(self) -> None:
        staged = stage_original(self.upload("correo.eml", sample_eml()), "correo.eml")
        verify_staged(staged.files)
        blobs = register_staged(staged.files)
        self.assertEqual(set(blobs), {f.sha256 for f in staged.files})
        self.assertEqual(blobs[staged.files[0].sha256].mime, OCTET_STREAM)
        self.assertEqual(register_staged(staged.files).keys(), blobs.keys())  # idempotente

    def test_a_vanished_object_has_expired(self) -> None:
        staged = stage_original(self.upload("oficio.pdf", PDF + b"x"), "oficio.pdf")
        get_blob_store().delete(staged.files[0].sha256)
        with self.assertRaises(CorrespondenceRejected) as caught:
            verify_staged(staged.files)
        self.assertIn("venció", caught.exception.errors[0])

    def test_the_gc_collects_what_was_never_filed(self) -> None:
        kept = stage_original(self.upload("a.pdf", PDF + b"kept"), "a.pdf").files
        lost = stage_original(self.upload("b.pdf", PDF + b"lost"), "b.pdf").files
        register_staged(kept)
        result = collect_unconfirmed_uploads(now=timezone.now() + timedelta(hours=25))
        self.assertEqual(result.deleted, (lost[0].sha256,))
        self.assertEqual(get_blob_store().head(kept[0].sha256).size, kept[0].size)


@skip_without_db
class TokenTests(TestCase):
    def setUp(self) -> None:
        self.w = corr_world()

    def test_round_trip(self) -> None:
        ctx = self.w.ctx()
        staged = files.StagedFile(
            "original", "a" * 64, 10, "application/pdf", "o.pdf", "application/pdf"
        )
        token = sign_upload(ctx, self.w.project, [staged], message_id="<m@x>")
        loaded = load_upload(ctx, self.w.project, token)
        self.assertEqual((loaded.files, loaded.message_id), ((staged,), "<m@x>"))
        self.assertTrue(loaded.nonce)

    def test_rejections(self) -> None:
        ctx = self.w.ctx()
        token = sign_upload(ctx, self.w.project)
        with self.assertRaises(CorrespondenceRejected):
            load_upload(self.w.ctx(self.w.contributor), self.w.project, token)
        with self.assertRaises(CorrespondenceRejected):
            load_upload(ctx, self.w.other_project, token)
        with self.assertRaises(CorrespondenceRejected):
            load_upload(ctx, self.w.project, token + "x")
        with (
            mock.patch.object(files, "TOKEN_MAX_AGE", -1),
            self.assertRaises(CorrespondenceRejected) as caught,
        ):
            load_upload(ctx, self.w.project, token)
        self.assertIn("venció", caught.exception.errors[0])

    def test_a_tampered_file_row_is_rejected(self) -> None:
        ctx = self.w.ctx()
        bad = files.StagedFile("original", "../x", 10, "application/pdf", "o.pdf", "x")
        with self.assertRaises(CorrespondenceRejected):
            load_upload(ctx, self.w.project, sign_upload(ctx, self.w.project, [bad]))


class DownloadNameTests(unittest.TestCase):
    def test_generated_names(self) -> None:
        communication = mock.Mock(filing_number="OB-1-E-2026-0001")
        original = CommunicationFile(role="original", file_name="Oficio 114.EML")
        odd = CommunicationFile(role="attachment", file_name="planos.d<w>g")
        self.assertEqual(
            files.download_name(communication, original, 0), "OB-1-E-2026-0001-original.eml"
        )
        self.assertEqual(
            files.download_name(communication, odd, 3), "OB-1-E-2026-0001-anexo-03.bin"
        )
