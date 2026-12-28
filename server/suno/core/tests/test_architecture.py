"""Test de arquitectura: nadie consulta un modelo sin pasar por `scoped_qs`.

Paso 6, tarea 5 — ADR-011 ("test de arquitectura que **falla la build** si un
módulo de servicios usa `Model.objects` directamente sin scoping") y RD-11.

**Qué comprueba**: recorre el código de producción del servidor
(`server/suno/` y `server/config/`), lo parsea con `ast` y falla si
encuentra un acceso a un *manager* de Django (`.objects`, `._default_manager`,
`._base_manager`). El camino legítimo es `scoped_qs(ctx, Model)`, que aplica
`org_id = ctx.org_id` (ver `suno/core/scoping.py`).

**Por qué `ast` y no `grep`/regla de ruff**: un `grep` de `.objects.all(`
se esquiva sin querer con `.objects.filter(...)`, con `qs = Model.objects` en
una línea y el `.filter()` en otra, o con un alias; y una regla custom de ruff
exigiría un plugin propio, que es más maquinaria de la que este invariante
necesita. Con `ast` la comprobación es sobre el árbol sintáctico: cualquier
forma de nombrar el manager —llamada inmediata, asignación a variable,
argumento de otra función— es el mismo nodo `Attribute` y cae igual.

**Por qué prohibir el manager entero y no solo `.all()`**: lo peligroso no es
`.all()`, es *partir de todas las filas*. `Model.objects.filter(id=x)` sin
`org_id` es exactamente la fuga entre tenants que RD-11 describe, y a simple
vista parece código correcto. Prohibiendo la puerta y no las salidas, la única
forma de leer una tabla de negocio es la que lleva el aislamiento incorporado.

La lista de exenciones es deliberadamente diminuta y está fijada por un test:
ampliarla obliga a tocar este archivo, que es la fricción que se busca.
"""

from __future__ import annotations

import ast
import tempfile
from dataclasses import dataclass
from pathlib import Path

from django.test import SimpleTestCase

# `server/` — el raíz del proyecto Django (este archivo está en
# server/suno/core/tests/).
SERVER_ROOT = Path(__file__).resolve().parents[3]

#: Paquetes de producción que se analizan.
SCANNED_PACKAGES = ("suno", "config")

#: Directorios que no son código de producción.
SKIPPED_DIR_NAMES = frozenset({"migrations", "tests", "__pycache__"})

#: Accesos que **son** el manager de un modelo, en cualquiera de sus nombres.
MANAGER_ATTRIBUTES = frozenset({"objects", "_default_manager", "_base_manager"})

#: Exenciones, con su motivo. Rutas relativas a `server/` (un directorio exime
#: todo su contenido). Cada entrada es una decisión de diseño, no una excusa:
ALLOWED = {
    # La capa de modelo: es donde viven managers y querysets por definición.
    "suno/core/models": "definición de los modelos y sus managers",
    # La propia puerta: `scoped_qs` *es* el acceso al manager, con el
    # `org_id = ctx.org_id` incorporado.
    "suno/core/scoping.py": "implementa scoped_qs",
    # Resolver los roles ocurre *antes* de que exista un contexto que aplicar:
    # es la consulta que lo construye, y va filtrada por (user_id, org_id) del
    # principal. No puede scoparse con algo que todavía no existe.
    "suno/core/context.py": "construye el RequestContext (query de roles)",
    # Paso 7: la búsqueda del refresh token por su `selector` ocurre **antes**
    # de que exista un contexto — la organización a la que pertenece el token
    # es precisamente lo que esa consulta averigua. Misma razón que
    # `context.py`, y el módulo se mantiene con una sola función para que la
    # exención siga siendo minúscula y revisable.
    "suno/authn/lookups.py": "consulta de bootstrap de identidad (pre-contexto)",
    # Revisión final de despliegue del demo (hallazgo Crítico): `bootstrap_demo`
    # es un comando de aprovisionamiento offline (`python manage.py
    # bootstrap_demo`), nunca invocado dentro de una request. Su primera
    # escritura es exactamente la `Organization` que un `RequestContext`
    # necesitaría para poder scopear -- no existe todavía ningún `ctx` que
    # pasarle a `scoped_qs` (misma razón que `context.py`/`authn/lookups.py`).
    "suno/management/commands/bootstrap_demo.py": "aprovisionamiento offline, pre-contexto",
    # Paso 15 (MFA del Admin): `enroll_admin_totp` también es aprovisionamiento
    # offline, ejecutado en el servidor. Busca al usuario por nombre antes de
    # que haya contexto, y escribe en las tablas de django-otp, que no tienen
    # `org_id` (son del back-office, no datos de negocio de un tenant).
    "suno/management/commands/enroll_admin_totp.py": "alta offline del 2.º factor del Admin",
    # Datos de ejemplo del panel de costos: siembra offline para desarrollo y demos,
    # fuera de una request y con una organización ya existente (sin `ctx` que scopear).
    "suno/management/commands/seed_equipment_demo.py": "siembra offline de datos de ejemplo",
    # Datos de ejemplo de la página "Control" (costos, pieza 5): misma razón que el anterior.
    "suno/management/commands/seed_control_demo.py": "siembra offline del ejemplo del control",
    # Datos de ejemplo de la correspondencia (pieza C1, ⚑D25): misma razón que el anterior.
    "suno/management/commands/seed_correspondence_demo.py": "siembra offline de correspondencia",
    # Demo de portafolio (ADR-0055): siembra y borra una organización de demo entera, fuera de una
    # request; escribe con los servicios y el contexto de cada rol donde existen.
    "suno/demo": "siembra y borrado offline de la demo de portafolio",
}


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    expression: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.expression}"


def is_allowed(relative_path: str) -> bool:
    """`True` si la ruta (relativa a `server/`) está exenta."""
    return any(
        relative_path == allowed or relative_path.startswith(f"{allowed}/") for allowed in ALLOWED
    )


def scan_source(source: str, relative_path: str) -> list[Violation]:
    """Busca accesos a managers en un módulo, devueltos con línea y expresión."""
    tree = ast.parse(source, filename=relative_path)
    return [
        Violation(relative_path, node.lineno, ast.unparse(node))
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr in MANAGER_ATTRIBUTES
    ]


def production_modules(root: Path = SERVER_ROOT) -> list[Path]:
    """Todos los `.py` de producción bajo `root`, en orden estable.

    `root` es opcional y por defecto es el `SERVER_ROOT` real: todos los
    llamadores existentes (incluido `scan_repository()`) siguen escaneando el
    repositorio de verdad sin cambiar una línea. El parámetro solo existe para
    que `NegativeCaseTests` pueda apuntar el mismo recorrido a un
    `tempfile.TemporaryDirectory()` en vez de escribir en el árbol de
    producción real (ver esa clase).
    """
    modules: list[Path] = []
    for package in SCANNED_PACKAGES:
        for path in sorted((root / package).rglob("*.py")):
            if SKIPPED_DIR_NAMES.intersection(path.relative_to(root).parts):
                continue
            modules.append(path)
    return modules


def scan_repository(root: Path = SERVER_ROOT) -> list[Violation]:
    """Aplica `scan_source` a todo el código de producción no exento bajo `root`.

    Mismo `root` opcional que `production_modules()` y por la misma razón.
    """
    violations: list[Violation] = []
    for path in production_modules(root):
        relative_path = path.relative_to(root).as_posix()
        if is_allowed(relative_path):
            continue
        violations.extend(scan_source(path.read_text(encoding="utf-8"), relative_path))
    return violations


class UnscopedAccessTests(SimpleTestCase):
    """El estado limpio del repositorio pasa; cualquier acceso sin scoping no."""

    def test_no_production_module_touches_a_manager_directly(self) -> None:
        violations = scan_repository()
        self.assertEqual(
            violations,
            [],
            "Acceso a un modelo sin `scoped_qs` (ADR-011/RD-11):\n  "
            + "\n  ".join(str(v) for v in violations)
            + "\n\nUsa `scoped_qs(ctx, Model)` (suno/core/scoping.py). Si el "
            "módulo tiene una razón real para saltárselo, añádelo a ALLOWED de "
            "este archivo con su motivo — y que se revise.",
        )


class ScannerTests(SimpleTestCase):
    """El detector detecta: sin esto, el test de arriba pasaría por vacuidad."""

    SERVICE = "suno/core/services.py"

    def test_flags_objects_all(self) -> None:
        source = "def listar(ctx):\n    return Record.objects.all()\n"
        found = [v.expression for v in scan_source(source, self.SERVICE)]
        self.assertEqual(found, ["Record.objects"])

    def test_flags_objects_filter(self) -> None:
        """El caso realmente peligroso: parece filtrado, pero no por `org_id`."""
        source = "def buscar(ctx, record_id):\n    return Record.objects.filter(id=record_id)\n"
        self.assertEqual(len(scan_source(source, self.SERVICE)), 1)

    def test_flags_a_manager_bound_to_a_variable(self) -> None:
        """La variante que un `grep` de `.objects.all(` no vería."""
        source = "def buscar(ctx):\n    qs = Record.objects\n    return qs.filter(id=1)\n"
        self.assertEqual(len(scan_source(source, self.SERVICE)), 1)

    def test_flags_the_private_manager_aliases(self) -> None:
        source = "def a(ctx):\n    return Record._default_manager.all()\n"
        self.assertEqual(len(scan_source(source, self.SERVICE)), 1)
        source = "def a(ctx):\n    return Record._base_manager.all()\n"
        self.assertEqual(len(scan_source(source, self.SERVICE)), 1)

    def test_accepts_the_scoped_alternative(self) -> None:
        source = (
            "from suno.core.scoping import scoped_qs\n"
            "def listar(ctx):\n"
            "    return scoped_qs(ctx, Record).filter(deleted_at__isnull=True)\n"
        )
        self.assertEqual(scan_source(source, self.SERVICE), [])

    def test_reports_path_and_line(self) -> None:
        source = "def a(ctx):\n    pass\n\n\ndef b(ctx):\n    return Record.objects.all()\n"
        violation = scan_source(source, self.SERVICE)[0]
        self.assertEqual(violation.path, self.SERVICE)
        self.assertEqual(violation.line, 6)


class WalkerTests(SimpleTestCase):
    """Que el recorrido mire donde tiene que mirar (y no donde no debe)."""

    def _scanned(self) -> set[str]:
        return {p.relative_to(SERVER_ROOT).as_posix() for p in production_modules()}

    def test_scans_the_real_production_modules(self) -> None:
        scanned = self._scanned()
        for expected in (
            "suno/core/policies.py",
            "suno/core/scoping.py",
            "suno/core/context.py",
            "suno/health/api.py",
            "suno/authn/services.py",
            "suno/serverinfo/api.py",
            "config/api.py",
        ):
            with self.subTest(module=expected):
                self.assertIn(expected, scanned)

    def test_skips_tests_and_migrations(self) -> None:
        """Los tests sí usan `.objects` (crear datos); las migraciones también."""
        scanned = self._scanned()
        self.assertNotIn("suno/core/tests/test_models.py", scanned)
        self.assertNotIn("suno/core/migrations/0001_initial.py", scanned)

    def test_the_allowlist_is_exactly_the_documented_one(self) -> None:
        """Ampliar las exenciones exige editar este test: fricción a propósito."""
        self.assertEqual(
            set(ALLOWED),
            {
                "suno/core/models",
                "suno/core/scoping.py",
                "suno/core/context.py",
                "suno/authn/lookups.py",
                "suno/management/commands/bootstrap_demo.py",
                "suno/management/commands/enroll_admin_totp.py",
                "suno/management/commands/seed_equipment_demo.py",
                "suno/management/commands/seed_control_demo.py",
                "suno/management/commands/seed_correspondence_demo.py",
                "suno/demo",
            },
        )

    def test_every_allowlisted_path_still_exists(self) -> None:
        """Una exención obsoleta es una exención que nadie está revisando."""
        for allowed in ALLOWED:
            with self.subTest(path=allowed):
                self.assertTrue((SERVER_ROOT / allowed).exists())


class NegativeCaseTests(SimpleTestCase):
    """El caso negativo del brief, ejecutado de verdad y no solo descrito.

    Escribe un módulo de servicios con la violación en un `tempfile.
    TemporaryDirectory()` que replica el único fragmento de layout que
    `production_modules()`/`scan_repository()` necesitan (`suno/core/`
    bajo un `root`), y comprueba que `scan_repository(root=...)` la encuentra.
    Así se prueba la cadena entera —descubrimiento de archivos, exenciones y
    detector— sin escribir nunca un archivo dentro del paquete de producción
    real: si el proceso muriera a mitad de la prueba (`SIGKILL`, timeout de
    CI), lo único que queda huérfano es un directorio temporal que el sistema
    operativo limpia, no un módulo con una violación real dentro de
    `server/suno/core/` que dejaría `UnscopedAccessTests` (y este mismo
    test) en rojo hasta que alguien lo borrara a mano.
    """

    PROBE_SOURCE = '"""Módulo temporal del test de arquitectura."""\n\n\ndef listar():\n    return Record.objects.all()\n'  # noqa: E501

    def test_a_module_with_unscoped_access_breaks_the_build(self) -> None:
        self.assertEqual(scan_repository(), [], "el repositorio real debe partir limpio")

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_root = Path(tmp_dir)
            core_dir = tmp_root / "suno" / "core"
            core_dir.mkdir(parents=True)
            probe = core_dir / "_architecture_probe.py"
            probe.write_text(self.PROBE_SOURCE, encoding="utf-8")

            violations = scan_repository(root=tmp_root)
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0].path, "suno/core/_architecture_probe.py")
            self.assertEqual(violations[0].expression, "Record.objects")
            self.assertEqual(violations[0].line, 5)

        # El `with` ya limpió el directorio temporal completo (probe incluido)
        # sin que este test tocara nunca `SERVER_ROOT`.
        self.assertFalse(probe.exists(), "el directorio temporal debe haberse borrado")
        self.assertEqual(scan_repository(), [], "el repositorio real sigue limpio")
