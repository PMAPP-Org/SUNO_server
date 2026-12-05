"""Excel de la foto y de la serie (spec 3.1, ⚑D28)."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime
from typing import Any

from django.test import SimpleTestCase

from suno.closing import export

DATA: dict[str, Any] = {
    "project": {"bac": "3600000.00", "ev": "900000.00", "cpi": "1.50",
                "eac": [{"method": "cpi", "eac": "2400000.00", "vac": "1200000.00",
                         "lowest": True, "highest": False, "over_budget": False}]},
    "chapters": [{"label": "2 Estructura", "bac": "3600000.00", "ac": "600000.00"}],
    "items": [{"id": "x", "label": "=HYPERLINK(\"http://x\")", "group": "", "ac": "1.00"}],
}  # fmt: skip


def sheets(content: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(content)) as book:
        return {name: book.read(name).decode() for name in book.namelist()
                if name.startswith("xl/worksheets/")}  # fmt: skip


class ExportTests(SimpleTestCase):
    def test_snapshot_book_has_four_sheets_and_no_formulas(self) -> None:
        found = sheets(export.snapshot_workbook(DATA))
        self.assertEqual(len(found), 4)
        text = "".join(found.values())
        self.assertIn("2 Estructura", text)
        self.assertNotIn("<f>", text)  # safe_cell: el texto con "=" no es fórmula
        self.assertIn("'=HYPERLINK", text)  # el rótulo del usuario queda como texto

    def test_series_book(self) -> None:
        rows = [(date(2026, 3, 1), 2, "=Supervisora", datetime(2026, 4, 2, 10), DATA["project"])]
        found = sheets(export.series_workbook(rows))
        self.assertEqual(len(found), 1)
        self.assertIn("2026-03", "".join(found.values()))
        self.assertIn("'=Supervisora", "".join(found.values()))  # quien cerró: safe_cell
