"""Cerrar y reabrir un mes de costos de la obra (costos, pieza 7a, spec 2.4 y 2.5).

Todo dentro de `transaction.atomic` con la fila del proyecto bloqueada (`lock_project`, el mismo
bloqueo que toman las aprobaciones al pasar por la guardia de fechas): un cierre y una
aprobación se serializan. Después del proyecto se bloquea la fila del mes. El permiso se mira
antes del bloqueo (para no bloquear filas a quien no puede) y otra vez con él.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max
from django.http import Http404
from django.utils import timezone

from suno.cashflow.calc import to_snapshot
from suno.cashflow.loader import load_cashflow
from suno.control.earned_value import compute
from suno.control.loader import load_control_input
from suno.control.periods import MONTH, PeriodRangeError, range_message
from suno.core import audit
from suno.core.audit import AuditAction
from suno.core.context import RequestContext
from suno.core.models import (
    PeriodClose,
    PeriodSnapshot,
    PeriodSnapshotBudgetVersion,
    PeriodStatus,
    Project,
)
from suno.core.policies import can_close_period, can_reopen_period
from suno.core.scoping import scoped_qs
from suno.materials.common import lock_project
from suno.matrix.importer import current_versions

from .checks import check_close
from .months import add_months, label, month_end, month_start
from .queries import current_data, current_flows
from .snapshot import CALC_VERSION, fingerprint, snapshot_data

MAX_REASON = 500


class ClosingRejected(Exception):
    """No se puede cerrar o reabrir; `errors` son mensajes para el usuario."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        super().__init__(self.errors[0] if self.errors else "Rechazado")


def _require(allowed: bool) -> None:
    if not allowed:
        raise PermissionDenied


def close_period(
    ctx: RequestContext, project: Project, month: date, *, today: date | None = None
) -> PeriodSnapshot:
    """Valida, toma la foto con la versión siguiente y deja el mes cerrado (spec 2.4)."""
    if month != month_start(month):
        raise ClosingRejected(["El mes no es válido."])
    _require(can_close_period(ctx, project))
    with transaction.atomic():
        lock_project(ctx, project)
        _require(can_close_period(ctx, project))
        check = check_close(ctx, project, month, today=today)
        if check.blocking:
            raise ClosingRejected([pending.label for pending in check.blocking])
        # Bajo el bloqueo del proyecto no hay carrera en el INSERT de la fila del mes.
        period, _ = (
            scoped_qs(ctx, PeriodClose)
            .select_for_update()
            .get_or_create(project=project, month=month, defaults={"org_id": ctx.org_id})
        )
        # Las versiones vigentes antes que el control (M2): la foto guarda en `budget_versions`
        # las versiones con que se calculó, no unas aplicadas después de cargarlo.
        versions = list(current_versions(ctx, project))
        cut = month_end(month)
        try:
            control = load_control_input(ctx, project, cut=cut, kind=MONTH, costs=True)
            result = compute(control)
        except PeriodRangeError as exc:
            raise ClosingRejected([range_message(exc)]) from exc
        data = snapshot_data(
            result,
            month=month,
            previous=current_data(ctx, project, add_months(month, -1)),
            flows=current_flows(ctx, project, [add_months(month, -2), add_months(month, -1)]),
            budget_versions=[str(version.pk) for version in versions],
            # Pieza 7b (⚑D16): el mismo control, sin cargarlo otra vez.
            cashflow=to_snapshot(
                load_cashflow(ctx, project, today=cut, control=control, result=result)
            ),
        )
        number = (
            scoped_qs(ctx, PeriodSnapshot).filter(period=period).aggregate(n=Max("version"))["n"]
            or 0
        ) + 1
        now = timezone.now()
        taken = scoped_qs(ctx, PeriodSnapshot).create(
            org_id=ctx.org_id,
            period=period,
            version=number,
            taken_at=now,
            taken_by_id=ctx.user_id,
            calc_version=CALC_VERSION,
            data=data,
            fingerprint=fingerprint(data),
        )
        # La tabla intermedia lleva la organización (ADR-011) y es inmutable: solo INSERT.
        scoped_qs(ctx, PeriodSnapshotBudgetVersion).bulk_create(
            PeriodSnapshotBudgetVersion(org_id=ctx.org_id, snapshot=taken, budget_version=version)
            for version in versions
        )
        period.status = PeriodStatus.CLOSED
        period.closed_at = now
        period.closed_by_id = ctx.user_id
        period.version = number
        period.save(update_fields=["status", "closed_at", "closed_by", "version"])
        audit.record(
            ctx,
            action=AuditAction.PERIOD_CLOSED,
            target=f"period:{period.pk}",
            metadata={
                "project": str(project.pk),
                "month": month.isoformat(),
                "version": number,
                "fingerprint": taken.fingerprint,
            },
        )
    return taken


def reopen_period(ctx: RequestContext, project: Project, month: date, reason: str) -> PeriodClose:
    """Solo el último mes cerrado, con motivo (spec 2.5): la foto vigente queda como historial."""
    text = reason.strip()
    if not text:
        raise ClosingRejected(["Escribe el motivo de la reapertura."])
    if len(text) > MAX_REASON:
        raise ClosingRejected([f"El motivo pasa de {MAX_REASON} caracteres."])
    _require(can_reopen_period(ctx, project))
    with transaction.atomic():
        lock_project(ctx, project)
        _require(can_reopen_period(ctx, project))
        period = (
            scoped_qs(ctx, PeriodClose)
            .select_for_update()
            .filter(project=project, month=month, status=PeriodStatus.CLOSED)
            .first()
        )
        if period is None:
            raise ClosingRejected([f"{label(month)} no está cerrado."])
        last = (
            scoped_qs(ctx, PeriodClose)
            .filter(project=project, status=PeriodStatus.CLOSED)
            .order_by("-month")
            .values_list("month", flat=True)
            .first()
        )
        if last != month:
            raise ClosingRejected(
                [f"Solo se reabre el último mes cerrado ({label(last) if last else '—'})."]
            )
        now = timezone.now()
        current = (
            scoped_qs(ctx, PeriodSnapshot)
            .select_for_update()
            .get(period=period, superseded_at__isnull=True)
        )
        current.superseded_at = now
        current.reopen_reason = text
        current.save(update_fields=["superseded_at", "reopen_reason"])
        period.status = PeriodStatus.OPEN
        period.reopened_at = now
        period.reopened_by_id = ctx.user_id
        period.reopen_reason = text
        period.save(update_fields=["status", "reopened_at", "reopened_by", "reopen_reason"])
        audit.record(
            ctx,
            action=AuditAction.PERIOD_REOPENED,
            target=f"period:{period.pk}",
            metadata={
                "project": str(project.pk),
                "month": month.isoformat(),
                "version": current.version,
                "reason": text,
            },
        )
    return period


@dataclass(frozen=True)
class CloseOutcome:
    project: Project
    snapshot: PeriodSnapshot | None = None
    errors: tuple[str, ...] = field(default_factory=tuple)

    @property
    def closed(self) -> bool:
        return self.snapshot is not None


def close_many(ctx: RequestContext, projects: Sequence[Project], month: date) -> list[CloseOutcome]:
    """ "Cerrar seleccionadas" (spec 3.2): cada obra en su propia transacción; las que no pasan
    quedan con su motivo (⚑D31). No se llama dentro de otra transacción."""
    outcomes: list[CloseOutcome] = []
    for project in projects:
        if not can_close_period(ctx, project):
            outcomes.append(CloseOutcome(project, errors=("No puedes cerrar esta obra.",)))
            continue
        try:
            outcomes.append(CloseOutcome(project, close_period(ctx, project, month)))
        except ClosingRejected as exc:
            outcomes.append(CloseOutcome(project, errors=tuple(exc.errors)))
        # Lo que cambia entre la lista y el bloqueo (permiso retirado, obra borrada o fuera de la
        # organización) rechaza solo esa obra: el lote sigue y la página pinta el resultado.
        except PermissionDenied:
            outcomes.append(CloseOutcome(project, errors=("No puedes cerrar esta obra.",)))
        except Http404:
            outcomes.append(CloseOutcome(project, errors=("No encontramos esta obra.",)))
    return outcomes
