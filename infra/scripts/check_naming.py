#!/usr/bin/env python3
"""Guardia de nombres: el sistema se llama `suno` y el concepto "registro".

    python infra/scripts/check_naming.py [package|concept]

`package` (PR 1) solo busca `visitacampo`; `concept` (desde el PR 2) busca además
"visit"/"visita" en código, plantillas, contrato e infraestructura. No se revisan
`plans/` (planes y registro de avance: son historia), `docs/adr/`, `docs/bugs/historial.md`,
el CHANGELOG, `.gitleaksignore` ni
la propia guardia (que nombra lo que busca). Las citas a documentos de `plans/`
(`plans/visitacampo-....md`) se permiten si el archivo citado existe: esos documentos
conservan su nombre. Corre siempre desde la raíz del repositorio.
"""

import os
import re
import subprocess
import sys

_PACKAGE = re.compile(r"visitacampo", re.IGNORECASE)
# Citas a documentos de plans/: se permiten solo si apuntan a un archivo versionado
# (el registro de avance, por ejemplo, ya no se llama plans/visitacampo-progreso.md).
_PLAN_REF = re.compile(r"plans/[\w./-]+\.md")
_WORD = re.compile(r"[A-Za-z_]+")
# Palabras que contienen "visit" pero no son el concepto.
_ALLOWED = {
    "visited",
    "revisit",
    "revisited",
    "revisitar",
    "visitados",
    "visitante",
    "visitantes",
}
_BINARY = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".pdf",
    ".xlsx",
    ".mbtiles",
    ".woff",
    ".woff2",
    ".ttf",
)
_SELF = {"infra/scripts/check_naming.py", "infra/scripts/tests/test_check_naming.py"}
# Historia que cita los nombres de entonces: el CHANGELOG publicado, las huellas de
# gitleaks (`commit:ruta:regla:línea`, con la ruta que tenía el archivo en ese commit),
# el historial de bugs y los ADR (registros inmutables de lo que se decidió entonces).
_HISTORY = {"CHANGELOG.md", ".gitleaksignore", "docs/bugs/historial.md"}
_HISTORY_DIRS = ("plans/", "docs/adr/")
# Migraciones ya aplicadas en producción que nombran la visita (no se reescriben) y la que
# hace el renombre: es la historia de la base de datos, y cada ruta se lista a propósito.
_MIGRATIONS_HISTORY = {
    "server/suno/authn/migrations/0001_initial.py",
    "server/suno/core/migrations/0001_initial.py",
    "server/suno/core/migrations/0002_add_visit_attachment_org_isolation_fk.py",
    "server/suno/core/migrations/0003_add_visit_float_finiteness_checks.py",
    "server/suno/core/migrations/0004_add_sync_cursor_floor.py",
    "server/suno/core/migrations/0007_add_visit_review.py",
    "server/suno/core/migrations/0008_add_privacy_consent.py",
    "server/suno/core/migrations/0012_add_visit_task_progress.py",
    "server/suno/core/migrations/0013_add_budgets.py",
    "server/suno/core/migrations/0014_add_quantity_matrix.py",
    "server/suno/core/migrations/0027_rename_visit_to_record.py",
    "server/suno/core/tests/test_rename_visit_migration.py",
    "server/suno/core/tests/test_quantity_matrix_migration.py",
}
# Compatibilidad de despliegue estrictamente acotada. La primera actualización
# desde v0.13 necesita reconocer su ruta y variable de imagen para poder hacer
# rollback; cualquier aparición del nombre anterior fuera de estos literales
# sigue fallando.
_PACKAGE_COMPATIBILITY: dict[str, tuple[str, ...]] = {
    ".github/workflows/deploy.yml": ("/opt/visitacampo",),
    ".github/workflows/infra.yml": ("VISITACAMPO_API_IMAGE",),
    "infra/scripts/deploy.sh": ("VISITACAMPO_API_IMAGE", "VISITACAMPO_*"),
    # El VPS actual conserva la ruta y el proyecto de Compose heredados: el runbook
    # tiene que nombrarlos hasta que se migre el directorio.
    "docs/operacion/despliegue.md": ("/opt/visitacampo", "COMPOSE_PROJECT_NAME=visitacampo"),
    # El runbook de la demo da los comandos para ese mismo VPS.
    "docs/operacion/demo.md": ("/opt/visitacampo",),
}
# El runbook del renombre cita la migración y los valores viejos de `sync_op_log` que hay
# que contar en producción antes de desplegarla.
_CONCEPT_COMPATIBILITY: dict[str, tuple[str, ...]] = {
    "docs/operacion/despliegue.md": (
        "0027_rename_visit_to_record",
        "'visit_attachment'",
        "'visit'",
    ),
    # La migración del libro de costos depende de la del renombre: solo puede nombrarla.
    "server/suno/core/migrations/0028_costs_ledger.py": ("0027_rename_visit_to_record",),
}


def skipped(path: str) -> bool:
    return (
        path in _HISTORY
        or path in _MIGRATIONS_HISTORY
        or path in _SELF
        or path.endswith(_BINARY)
        or path.startswith(_HISTORY_DIRS)
    )


def _is_concept(word: str) -> bool:
    lower = word.lower()
    return "visit" in lower and not _PACKAGE.search(word) and lower not in _ALLOWED


def offenders(
    text: str,
    mode: str,
    tracked: frozenset[str] = frozenset(),
    allowed_literals: tuple[str, ...] = (),
) -> list[str]:
    """Las apariciones del nombre viejo, en el orden del texto.

    `tracked` son los archivos versionados: una cita `plans/....md` a uno de ellos no cuenta.
    """
    text = _PLAN_REF.sub(lambda m: " " if m.group(0) in tracked else m.group(0), text)
    for literal in allowed_literals:
        text = text.replace(literal, "")
    found = [m.group(0) for m in _PACKAGE.finditer(text)]
    if mode == "concept":
        found += [w for w in _WORD.findall(text) if _is_concept(w)]
    return found


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "concept"
    if mode not in ("package", "concept"):
        print(f"modo desconocido: {mode} (package|concept)")
        return 2
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
    ).stdout.strip()
    os.chdir(top)  # `git ls-files` y `open` trabajan con rutas relativas a la raíz
    listing = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    files = [p for p in listing.decode("utf-8").split("\0") if p]
    tracked = frozenset(files)
    bad = 0
    for path in files:
        if skipped(path):
            continue
        allowed_literals = _PACKAGE_COMPATIBILITY.get(path, ()) + _CONCEPT_COMPATIBILITY.get(
            path, ()
        )
        found = offenders(path + "\n", mode, tracked, allowed_literals)
        try:
            with open(path, encoding="utf-8") as handle:
                found += offenders(handle.read(), mode, tracked, allowed_literals)
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            # Binario, borrado o carpeta: solo cuenta la ruta, ya revisada arriba.
            pass
        if found:
            bad += 1
            print(f"{path}: {', '.join(sorted(set(found)))}")
    if bad:
        print(
            f"\n{bad} archivo(s) con el nombre viejo. "
            "Ver plans/2026-11-06-suno-registro-rename-design.md."
        )
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
