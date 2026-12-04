"""Ningún camino nuevo escribe en el libro sin la guardia de fechas (spec 2.3, ⚑D32).

Recorre con `ast` el código de producción (sin pruebas, migraciones ni comandos) y encuentra las
funciones y los métodos (`modulo.Clase.metodo`) que:
- construyen un `CostEntry(...)`;
- llaman `.create(...)` o `.bulk_create(...)` sobre `scoped_qs(<ctx>, CostEntry)`, directo o
  sobre una variable que lo guarda (también con `.filter(...)` u otros encadenados);
- asignan `<algo>.status = CostStatus.APPROVED` (o `str(CostStatus.APPROVED)`), también con
  anotación de tipo o con varios destinos;
- llaman un método que escribe (`.create`, `.update`, `.get_or_create`, `.update_or_create`) con
  `status=CostStatus.APPROVED` (o `str(...)` de él).
Cada una debe estar en `closing.dates.LEDGER_WRITERS` (y llamar a `effective_date` o a
`stamp_entries`) o en `DRAFT_WRITERS` (solo borradores, que se corren al aprobarse). Una función
anidada cuenta como parte de la que la contiene.
"""

from __future__ import annotations

import ast
from pathlib import Path

from django.test import SimpleTestCase

from suno.closing.dates import DRAFT_WRITERS, GUARD_CALLS, LEDGER_WRITERS

ROOT = Path(__file__).resolve().parents[2]  # server/suno
SKIPPED = {"tests", "migrations", "management"}
#: Métodos de `QuerySet`/`Manager` que escriben filas.
WRITE_METHODS = frozenset({"create", "update", "get_or_create", "update_or_create"})
#: Métodos que crean filas en el `QuerySet` de `CostEntry`.
CREATE_METHODS = frozenset({"create", "bulk_create", "get_or_create", "update_or_create"})
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _module(path: Path) -> str:
    return ".".join(("suno", *path.relative_to(ROOT).with_suffix("").parts))


def _is_cost_entry(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == "CostEntry"


def _is_approved(node: ast.AST | None) -> bool:
    """`CostStatus.APPROVED` o `str(CostStatus.APPROVED)`."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "str"
        and len(node.args) == 1
    ):
        node = node.args[0]
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "APPROVED"
        and isinstance(node.value, ast.Name)
        and node.value.id == "CostStatus"
    )


def _is_ledger_qs(node: ast.AST, ledger_names: set[str]) -> bool:
    """`scoped_qs(<ctx>, CostEntry)`, con encadenados (`.filter(...)`), o una variable que lo
    guarda."""
    while isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        node = node.func.value
    if isinstance(node, ast.Name):
        return node.id in ledger_names
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "scoped_qs"
        and len(node.args) == 2
        and _is_cost_entry(node.args[1])
    )


def _ledger_names(function: ast.AST) -> set[str]:
    """Las variables de la función que guardan un `QuerySet` de `CostEntry`."""
    names: set[str] = set()
    changed = True
    while changed:  # `qs = scoped_qs(...)`, luego `drafts = qs.filter(...)`
        changed = False
        for node in ast.walk(function):
            targets: list[ast.expr] = []
            value: ast.AST | None = None
            if isinstance(node, ast.Assign):
                targets, value = list(node.targets), node.value
            elif isinstance(node, ast.AnnAssign):
                targets, value = [node.target], node.value
            if value is None or not _is_ledger_qs(value, names):
                continue
            for target in targets:
                if isinstance(target, ast.Name) and target.id not in names:
                    names.add(target.id)
                    changed = True
    return names


def _assigns_approved(node: ast.AST) -> bool:
    targets: list[ast.expr] = []
    value: ast.AST | None = None
    if isinstance(node, ast.Assign):
        targets, value = list(node.targets), node.value
    elif isinstance(node, ast.AnnAssign):
        targets, value = [node.target], node.value
    return _is_approved(value) and any(
        isinstance(target, ast.Attribute) and target.attr == "status" for target in targets
    )


def _writes(function: ast.AST) -> bool:
    ledger = _ledger_names(function)
    for node in ast.walk(function):
        if _assigns_approved(node):
            return True
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if _is_cost_entry(func):
            return True
        if not isinstance(func, ast.Attribute):
            continue
        if func.attr in CREATE_METHODS and _is_ledger_qs(func.value, ledger):
            return True
        if func.attr in WRITE_METHODS and any(
            keyword.arg == "status" and _is_approved(keyword.value) for keyword in node.keywords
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


def _outer_functions(tree: ast.AST, prefix: str) -> dict[str, ast.AST]:
    """Las funciones de módulo y los métodos (también de clases anidadas), con su nombre
    calificado. Las funciones anidadas en otra función se recorren con la que las contiene."""
    parents: dict[ast.AST, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    found: dict[str, ast.AST] = {}
    for node in ast.walk(tree):
        if not isinstance(node, FUNCTIONS):
            continue
        names = [node.name]
        parent = parents.get(node)
        nested = False
        while parent is not None:
            if isinstance(parent, FUNCTIONS):
                nested = True
                break
            if isinstance(parent, ast.ClassDef):
                names.append(parent.name)
            parent = parents.get(parent)
        if not nested:
            found[".".join((prefix, *reversed(names)))] = node
    return found


def writers_in(tree: ast.AST, prefix: str) -> dict[str, ast.AST]:
    return {name: node for name, node in _outer_functions(tree, prefix).items() if _writes(node)}


def ledger_functions() -> dict[str, ast.AST]:
    found: dict[str, ast.AST] = {}
    for path in sorted(ROOT.rglob("*.py")):
        if SKIPPED & set(path.relative_to(ROOT).parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found.update(writers_in(tree, _module(path)))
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


def _found(source: str) -> list[str]:
    return sorted(writers_in(ast.parse(source), "m"))


class DetectorTests(SimpleTestCase):
    """Cada rama del detector, sobre código sintético (⚑D32)."""

    def test_methods_get_a_qualified_name(self) -> None:
        source = (
            "class Poster:\n"
            "    def post(self, ctx):\n"
            "        scoped_qs(ctx, CostEntry).create(amount=1)\n"
            "    async def apost(self, ctx):\n"
            "        CostEntry(amount=1)\n"
            "    class Inner:\n"
            "        def run(self, entry):\n"
            "            entry.status = CostStatus.APPROVED\n"
            "async def top(ctx):\n"
            "    CostEntry(amount=1)\n"
        )
        self.assertEqual(
            _found(source), ["m.Poster.Inner.run", "m.Poster.apost", "m.Poster.post", "m.top"]
        )

    def test_a_nested_function_counts_for_the_enclosing_one(self) -> None:
        source = (
            "def outer(ctx):\n"
            "    def inner():\n"
            "        CostEntry(amount=1)\n"
            "    inner()\n"
        )  # fmt: skip
        self.assertEqual(_found(source), ["m.outer"])

    def test_status_assignments(self) -> None:
        for line in (
            "entry.status = CostStatus.APPROVED",
            "entry.status = str(CostStatus.APPROVED)",
            "entry.status: str = str(CostStatus.APPROVED)",
            "other.status = entry.status = CostStatus.APPROVED",
            "entry.status = other.note = CostStatus.APPROVED",
        ):
            with self.subTest(line=line):
                self.assertEqual(_found(f"def f(entry, other):\n    {line}\n"), ["m.f"])

    def test_writes_with_an_approved_status_keyword(self) -> None:
        for call in (
            "scoped_qs(ctx, CostEntry).filter(pk=1).update(status=CostStatus.APPROVED)",
            "qs.update(status=str(CostStatus.APPROVED))",
            "qs.create(status=CostStatus.APPROVED)",
            "qs.get_or_create(pk=1, defaults={}, status=CostStatus.APPROVED)",
            "qs.update_or_create(pk=1, status=str(CostStatus.APPROVED))",
        ):
            with self.subTest(call=call):
                self.assertEqual(_found(f"def f(ctx, qs):\n    {call}\n"), ["m.f"])

    def test_creating_through_a_variable(self) -> None:
        for body in (
            "qs = scoped_qs(ctx, CostEntry)\n    qs.create(amount=1)",
            "qs = scoped_qs(ctx, CostEntry)\n    qs.bulk_create(rows)",
            "qs: Any = scoped_qs(ctx, CostEntry)\n    qs.bulk_create(rows)",
            "qs = scoped_qs(ctx, CostEntry)\n    own = qs.filter(pk=1)\n    own.get_or_create()",
            "scoped_qs(ctx, CostEntry).bulk_create(rows)",
        ):
            with self.subTest(body=body):
                self.assertEqual(_found(f"def f(ctx, rows):\n    {body}\n"), ["m.f"])

    def test_reads_and_other_models_are_not_writes(self) -> None:
        for body in (
            "scoped_qs(ctx, CostEntry).filter(status=CostStatus.APPROVED)",
            "scoped_qs(ctx, CostEntry).exclude(status=str(CostStatus.APPROVED))",
            "replace(filters, status=str(CostStatus.APPROVED))",
            "scoped_qs(ctx, CostEntryItem).bulk_create(rows)",
            "qs = scoped_qs(ctx, Contract)\n    qs.create(amount=1)",
            "entry.status = CostStatus.DRAFT",
            "entry.note = CostStatus.APPROVED",
            "ok = entry.status == CostStatus.APPROVED",
        ):
            with self.subTest(body=body):
                self.assertEqual(_found(f"def f(ctx, rows, entry, filters):\n    {body}\n"), [])
