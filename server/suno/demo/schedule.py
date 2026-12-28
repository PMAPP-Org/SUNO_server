"""Lo que la demo añade al cronograma y al presupuesto que siembra el control (⚑7 del plan).

- Dependencias fin-comienzo entre las hojas de cada etapa y entre etapas.
- El agente de campo responsable de las etapas (le abre el proyecto en el celular).
- Una versión **vigente** del presupuesto con un cambio (más cantidad en el ítem 2.2), que deja la
  primera como contractual.
"""

from __future__ import annotations

from decimal import Decimal

from django.utils import timezone

from suno.budgets.totals import compute_charges, money
from suno.core.models import (
    AppUser,
    Budget,
    BudgetCharge,
    BudgetItemVersion,
    BudgetRowKind,
    BudgetVersion,
    BudgetVersionStatus,
    Project,
    Task,
    TaskDependency,
    TaskResponsible,
)
from suno.management.commands.seed_control_demo import CHARGES

#: El cambio de la versión vigente: el ítem y cuánto crece su cantidad.
CHANGED_ITEM, GROWTH = "2.2", Decimal("1.12")


def link_tasks(project: Project) -> int:
    """Fin-comienzo entre hojas consecutivas de cada etapa y de la última hoja de una etapa a la
    primera de la siguiente. Devuelve cuántas dependencias creó."""
    stages = Task.objects.filter(project=project, parent__isnull=True, is_summary=True).order_by(
        "sort_order"
    )
    previous: Task | None = None
    links = []
    for stage in stages:
        leaves = list(Task.objects.filter(parent=stage).order_by("sort_order"))
        for leaf in leaves:
            if previous is not None:
                links.append(
                    TaskDependency(
                        org_id=project.org_id, project=project, predecessor=previous,
                        successor=leaf, lag_days=Decimal(0),
                    )
                )  # fmt: skip
            previous = leaf
    TaskDependency.objects.bulk_create(links)
    return len(links)


def assign_responsible(project: Project, user: AppUser, by: AppUser) -> None:
    """El agente de campo responde por todas las etapas (las hojas lo heredan)."""
    for stage in Task.objects.filter(project=project, parent__isnull=True, is_summary=True):
        TaskResponsible.objects.create(org_id=project.org_id, task=stage, user=user, assigned_by=by)


def current_version(project: Project, by: AppUser) -> BudgetVersion:
    """Copia la versión contractual como versión 2 aplicada, con el ítem 2.2 aumentado."""
    budget = Budget.objects.get(project=project)
    contractual = budget.contractual_version
    if contractual is None:
        raise ValueError("El presupuesto de la demo no tiene versión contractual.")
    rows = list(BudgetItemVersion.objects.filter(version=contractual).order_by("sort_order"))
    direct = Decimal(0)
    copies = []
    for row in rows:
        quantity, total = row.quantity, row.total
        if row.kind == BudgetRowKind.ITEM and row.item.code == CHANGED_ITEM:
            quantity = (row.quantity or Decimal(0)) * GROWTH
            total = money(quantity * (row.unit_price or Decimal(0)))
        if row.kind == BudgetRowKind.ITEM:
            direct += total
        copies.append((row, quantity, total))
    charges = compute_charges(money(direct), CHARGES)
    version = BudgetVersion.objects.create(
        org_id=project.org_id,
        budget=budget,
        number=2,
        status=BudgetVersionStatus.APPLIED,
        label="Vigente (mayor cantidad de 2.2)",
        file_name="presupuesto-vigente-demo.xlsx",
        source_file=b"",
        uploaded_by=by,
        applied_at=timezone.now(),
        direct_cost=money(direct),
        total=charges.total,
    )
    BudgetCharge.objects.bulk_create(
        BudgetCharge(
            org_id=project.org_id, version=version, order=line.order, name=line.name,
            pct=line.pct, base=line.base, amount=line.amount,
        )
        for line in charges.lines
    )  # fmt: skip
    chapter_totals: dict[object, Decimal] = {}
    for row, _, total in copies:
        if row.kind == BudgetRowKind.ITEM and row.parent_id is not None:
            chapter_totals[row.parent_id] = chapter_totals.get(row.parent_id, Decimal(0)) + total
    BudgetItemVersion.objects.bulk_create(
        BudgetItemVersion(
            org_id=project.org_id, version=version, item_id=row.item_id, kind=row.kind,
            sort_order=row.sort_order, description=row.description, unit=row.unit,
            quantity=quantity, unit_price=row.unit_price,
            total=chapter_totals.get(row.item_id, total)
            if row.kind == BudgetRowKind.CHAPTER else total,
            parent_id=row.parent_id,
        )
        for row, quantity, total in copies
    )  # fmt: skip
    return version
