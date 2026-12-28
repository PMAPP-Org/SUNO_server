"""`python manage.py seed_portfolio_demo` — la demo de portafolio (ADR-0055).

Crea una organización de muestra, «SUNO Demo», con tres obras ficticias (vial, edificación y
urbanismo) y datos en todos los módulos, y un usuario por rol. Con `--reset` la borra y la vuelve a
crear; con `--delete` solo la borra. Borrar exige la marca de demo **y** el nombre: una organización
sin la marca nunca se toca. Ver `docs/operacion/demo.md`.

Las contraseñas se imprimen una sola vez al final; no se guardan en ningún archivo.
"""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import IntegrityError

from suno.core.models import Organization
from suno.demo.purge import DemoBusy, DemoRefused, find_demo, purge
from suno.demo.seeder import DEMO_NAME, NameTaken, check_free, create_demo
from suno.demo.users import USERS


class Command(BaseCommand):
    help = (
        "Crea (o con --reset regenera, o con --delete borra) la organización de demo con tres "
        "obras ficticias y un usuario por rol."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--org-name", default=DEMO_NAME, help="Nombre de la organización.")
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--reset", action="store_true", help="Borra la demo y la crea de nuevo.")
        group.add_argument("--delete", action="store_true", help="Solo borra la demo.")
        parser.add_argument(
            "--allow-production", action="store_true", help="Permite correrlo con DEBUG=False."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        if not settings.DEBUG and not options["allow_production"]:
            raise CommandError(
                "Con DEBUG=False hay que pasar --allow-production (la demo es para producción "
                "solo si se pide a propósito)."
            )
        name: str = options["org_name"]
        demo = find_demo(name)
        if options["delete"] or options["reset"]:
            if demo is None:
                raise CommandError(
                    f"No hay una organización de demo «{name}» (con la marca de demo): no se "
                    "borra nada."
                )
            if options["reset"]:
                # Antes de borrar: si no se podría volver a crear, no se borra.
                self._check_free(name, exclude=demo)
            self._purge(demo, name)
            if options["delete"]:
                return
        elif demo is not None:
            raise CommandError(f"Ya existe la demo «{name}». Usa --reset para regenerarla.")
        self._check_free(name)
        result = create_demo(name)
        self._report(result)

    def _purge(self, demo: Organization, name: str) -> None:
        try:
            result = purge(demo, name=name)
        except IntegrityError as exc:
            raise CommandError(
                f"Algo fuera de la demo apunta a sus filas; no se borró nada. Detalle: {exc}"
            ) from exc
        except (DemoRefused, DemoBusy) as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            self.style.SUCCESS(
                f"Demo «{name}» borrada: {result.rows} filas en {result.tables} tablas, "
                f"{result.users} usuarios y {len(result.blobs)} archivos."
            )
        )
        if result.recent:
            self.stdout.write(
                f"  {result.recent} archivos recientes se conservan (los recoge el GC si nadie "
                "los usa)."
            )
        if result.store_failures:
            self.stdout.write(
                self.style.WARNING(
                    f"  {result.store_failures} archivos no se pudieron borrar del almacenamiento "
                    "(la base de datos ya está limpia); ver el log."
                )
            )

    def _check_free(self, name: str, exclude: Organization | None = None) -> None:
        try:
            check_free(name, exclude=exclude)
        except NameTaken as exc:
            raise CommandError(str(exc)) from exc

    def _report(self, result: Any) -> None:
        write = self.stdout.write
        write(self.style.SUCCESS(f"Demo «{result.org.name}» lista en {result.seconds:.0f} s."))
        for project in result.projects:
            write(f"  {project.name}: /plataforma/proyectos/{project.pk}/")
        write("  Filas por módulo:")
        for label, count in result.counts.items():
            write(f"    {label}: {count}")
        write("")
        write(self.style.WARNING("Usuarios (las contraseñas no se vuelven a mostrar):"))
        width = max(len(spec.username) for spec in USERS)
        write(f"  {'usuario'.ljust(width)} | rol | contraseña")
        for spec in USERS:
            password = result.passwords[spec.username]
            write(f"  {spec.username.ljust(width)} | {spec.label} | {password}")
