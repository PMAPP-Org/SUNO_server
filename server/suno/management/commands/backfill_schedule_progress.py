"""Guarda el avance de las versiones del cronograma aplicadas antes de la curva de avance
(ADR-0062).

Desde la curva, `apply_import` guarda en `ScheduleImport.summary["progress"]` el % real
ponderado de cada versión. Las versiones anteriores no lo tienen, pero sí su XML original
(`source_xml`): este comando lo lee y calcula lo mismo. Es un dato real de cada versión, no una
estimación. Idempotente: solo toca las versiones aplicadas que no lo tienen; un XML que ya no se
lee se cuenta y se deja sin punto.
"""

from __future__ import annotations

import gzip
from typing import Any

from django.core.management.base import BaseCommand

from suno.core.context import system_context
from suno.core.models import ScheduleImport, ScheduleImportStatus
from suno.core.scoping import scoped_qs
from suno.jobs.queue import organization_ids
from suno.projects.mspdi import MspdiError, parse_mspdi
from suno.projects.progress_curve import parsed_snapshot


class Command(BaseCommand):
    help = "Guarda el avance de las versiones del cronograma aplicadas antes de la curva."

    def handle(self, *args: Any, **options: Any) -> None:
        saved = failed = 0
        for org_id in organization_ids():
            imports = scoped_qs(system_context(org_id), ScheduleImport).filter(
                status=ScheduleImportStatus.APPLIED
            )
            pending = [
                pk
                for pk, summary in imports.values_list("pk", "summary")
                if not isinstance(summary, dict) or "progress" not in summary
            ]
            for pk in pending:
                # De a una: cada XML puede pesar decenas de MB.
                imp = imports.only("id", "summary", "source_xml").get(pk=pk)
                try:
                    parsed = parse_mspdi(gzip.decompress(bytes(imp.source_xml)))
                except (MspdiError, ValueError, OSError, EOFError):
                    failed += 1
                    continue
                summary = imp.summary if isinstance(imp.summary, dict) else {}
                imp.summary = {**summary, "progress": parsed_snapshot(parsed)}
                imp.save(update_fields=["summary"])
                saved += 1
        self.stdout.write(f"Versiones con avance guardado: {saved}. Sin leer: {failed}.")
