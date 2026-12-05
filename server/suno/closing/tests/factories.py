"""Datos de prueba del cierre mensual (costos, pieza 7a). Las pruebas sí usan `Model.objects`.

`closing_world`: `cost_world` (presupuesto V1 con AIU) más la Revisora (supervisión), un
Colaborador y un Consulta de Costos; el ítem 2.1 planeado en la tarea 5 (8 m³ a 450.000,00:
BAC 3.600.000,00) y 2 m³ validados el 10/03/2026 (EV 900.000,00)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from typing import Any

from django.utils import timezone

from suno.authn.tests.factories import make_user
from suno.core.access import SectionRole
from suno.core.context import RequestContext
from suno.core.models import (
    AppUser,
    Budget,
    BudgetItem,
    CostEntry,
    CostScope,
    CostStatus,
    PeriodClose,
    PeriodSnapshot,
    PeriodStatus,
    Project,
    Role,
)
from suno.costs.tests.factories import cost_world, entry, grant_costs, item
from suno.matrix.tests.factories import plan, quantity_record, quantity_row
from suno.projects.tests.factories import FieldWorld

TODAY = date(2026, 5, 15)
FEBRUARY = date(2026, 2, 1)
MARCH = date(2026, 3, 1)
APRIL = date(2026, 4, 1)


@dataclass
class ClosingWorld:
    world: FieldWorld
    budget: Budget
    concrete: BudgetItem
    contributor: AppUser
    viewer: AppUser

    @property
    def project(self) -> Project:
        return self.world.project

    def ctx(self, user: AppUser | None = None) -> RequestContext:
        return self.world.ctx(user)

    def cost(self, amount: str, day: date, **fields: Any) -> CostEntry:
        """Un movimiento aprobado de 2.1 (directo, con ítem) escrito en la BD."""
        return entry(
            self.world,
            amount=amount,
            day=day,
            status=CostStatus.APPROVED,
            scope=CostScope.ITEM,
            items=(self.concrete,),
            chapter=item(self.budget, "2"),
            **fields,
        )


def closing_world(name: str = "Constructora") -> ClosingWorld:
    world, budget = cost_world(name)
    concrete = item(budget, "2.1")
    plan(world, 5, concrete, "8")
    world.approve(quantity_record(world, 5, quantity_row(concrete, "2")))
    slug = name.lower().replace(" ", "-")
    grant_costs(world, world.supervisor, SectionRole.REVIEWER)
    contributor = make_user(world.org, username=f"colaborador-{slug}", role=Role.VIEWER)
    grant_costs(world, contributor, SectionRole.CONTRIBUTOR)
    viewer = make_user(world.org, username=f"consulta-{slug}", role=Role.VIEWER)
    grant_costs(world, viewer, SectionRole.VIEWER)
    return ClosingWorld(world, budget, concrete, contributor, viewer)


def mark_closed(world: FieldWorld, month: date, version: int = 1) -> PeriodClose:
    """El mes cerrado (sin foto): basta para la guardia y las validaciones. Recibe el
    `FieldWorld` para que lo usen también las pruebas de contratos, materiales y tareo."""
    period, _ = PeriodClose.objects.get_or_create(org=world.org, project=world.project, month=month)
    period.status = PeriodStatus.CLOSED
    period.closed_at = timezone.now()
    period.closed_by = world.admin
    period.version = version
    period.save()
    return period


def stored_snapshot(
    cw: ClosingWorld,
    month: date,
    data: dict[str, Any],
    *,
    version: int = 1,
    superseded: bool = False,
) -> PeriodSnapshot:
    """Una foto escrita directo (sin el servicio); si es la vigente, su mes queda cerrado."""
    if superseded:
        period, _ = PeriodClose.objects.get_or_create(
            org=cw.world.org, project=cw.project, month=month
        )
    else:
        period = mark_closed(cw.world, month, version)
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return PeriodSnapshot.objects.create(
        org=cw.world.org,
        period=period,
        version=version,
        taken_at=timezone.now(),
        taken_by=cw.world.admin,
        calc_version="7a.1",
        data=data,
        fingerprint=hashlib.sha256(canonical.encode()).hexdigest(),
        superseded_at=timezone.now() if superseded else None,
        reopen_reason="Corrección" if superseded else "",
    )


def project_flow(ev_month: str, ac_month: str, **more: Any) -> dict[str, Any]:
    """El mínimo de `data` que leen la tendencia y la tabla de meses."""
    return {"project": {"ev_month": ev_month, "ac_direct_month": ac_month, **more}}
