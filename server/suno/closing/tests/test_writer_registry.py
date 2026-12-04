"""Ningún camino nuevo escribe en el libro sin la guardia de fechas (spec 2.3, ⚑D32).

Recorre con `ast` el código de producción (sin pruebas, migraciones ni comandos) y encuentra las
funciones que:
- construyen un `CostEntry(...)`;
- llaman `.create(...)` sobre `scoped_qs(<ctx>, CostEntry)`;
- asignan `<algo>.status = CostStatus.APPROVED`.
Cada una debe estar en `closing.dates.LEDGER_WRITERS` (y llamar a `effective_date` o a
`stamp_entries`) o en `DRAFT_WRITERS` (solo borradores, que se corren al aprobarse).
"""

from __future__ import annotations

import ast
from pathlib import Path

from django.test import SimpleTestCase

from suno.closing.dates import DRAFT_WRITERS, GUARD_CALLS, LEDGER_WRITERS

ROOT = Path(__file__).resolve().parents[2]  # server/suno
SKIPPED = {"tests", "migrations", "management"}


def _module(path: Path) -> str:
    return ".".join(("suno", *path.relative_to(ROOT).with_suffix("").parts))


def _is_cost_entry(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "CostEntry"


def _writes(function: ast.AST) -> bool:
    for node in ast.walk(function):
        if isinstance(node, ast.Call):
            if _is_cost_entry(node.func):
                return True
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and func.attr == "create"
                and isinstance(func.value, ast.Call)
                and isinstance(func.value.func, ast.Name)
                and func.value.func.id == "scoped_qs"
                and len(func.value.args) == 2
                and _is_cost_entry(func.value.args[1])
            ):
                return True
        if isinstance(node, ast.Assign):
            target = node.targets[0]
            value = node.value
            if (
                isinstance(target, ast.Attribute)
                and target.attr == "status"
                and isinstance(value, ast.Attribute)
                and value.attr == "APPROVED"
                and isinstance(value.value, ast.Name)
                and value.value.id == "CostStatus"
            ):
                return True
    return False


def _calls_guard(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in GUARD_CALLS
        for node in ast.walk(function)
    )


def ledger_functions() -> dict[str, ast.AST]:
    found: dict[str, ast.AST] = {}
    for path in sorted(ROOT.rglob("*.py")):
        if SKIPPED & set(path.relative_to(ROOT).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and _writes(node):
                found[f"{_module(path)}.{node.name}"] = node
    return found


class WriterRegistryTests(SimpleTestCase):
    def test_every_ledger_writer_is_registered(self) -> None:
        found = ledger_functions()
        unknown = sorted(set(found) - LEDGER_WRITERS - DRAFT_WRITERS)
        self.assertEqual(
            unknown, [], "Camino nuevo que escribe en el libro: regístralo en closing.dates"
        )

    def test_the_registry_has_no_stale_names(self) -> None:
        found = ledger_functions()
        self.assertEqual(sorted((LEDGER_WRITERS | DRAFT_WRITERS) - set(found)), [])

    def test_every_approved_writer_calls_the_guard(self) -> None:
        found = ledger_functions()
        missing = sorted(name for name in LEDGER_WRITERS if not _calls_guard(found[name]))
        self.assertEqual(missing, [])

    def test_the_walk_sees_a_new_writer(self) -> None:
        """La prueba no es vacía: un escritor nuevo sin guardia se detecta."""
        source = "def new_path(ctx):\n    scoped_qs(ctx, CostEntry).create(amount=1)\n"
        function = ast.parse(source).body[0]
        self.assertTrue(_writes(function))
        self.assertFalse(_calls_guard(function))
