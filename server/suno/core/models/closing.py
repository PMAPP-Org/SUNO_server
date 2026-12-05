"""Cierre mensual de costos por obra (costos, pieza 7a).

Diseño: plans/2026-11-29-costos-pieza7a-cierre-design.md, sección 1.

- `PeriodClose`: el estado de un mes natural de la obra. Un mes sin fila está abierto; uno
  reabierto vuelve a `open`. Solo bloquea el libro de costos (decisión 2 de la spec).
- `PeriodSnapshot`: la foto de cada cierre, versionada e inmutable (la BD lo exige con el
  disparador `period_snapshot_immutable` de la migración 0033). La vigente es la única sin
  `superseded_at`; una reapertura la deja como historial con su motivo.
- `PeriodSnapshotBudgetVersion`: las versiones de presupuesto de cada foto, con organización
  (ADR-011) e inmutables como la foto (disparador `period_snapshot_budget_version_immutable`).
"""

from __future__ import annotations

import uuid

from django.db import models

from .base import OrgScopedModel


class PeriodStatus(models.TextChoices):
    """Preparado para más estados ("en revisión" queda fuera de esta pieza, spec 5)."""

    OPEN = "open", "Abierto"
    CLOSED = "closed", "Cerrado"


class PeriodClose(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(
        "core.Project",
        on_delete=models.PROTECT,
        related_name="period_closes",
        verbose_name="proyecto",
    )
    #: Primer día del mes.
    month = models.DateField(verbose_name="mes")
    status = models.CharField(
        max_length=10,
        choices=PeriodStatus.choices,
        default=PeriodStatus.OPEN,
        verbose_name="estado",
    )
    #: Último cierre.
    closed_at = models.DateTimeField(null=True, blank=True, verbose_name="cerrado el")
    closed_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="cerró",
    )
    #: Última reapertura.
    reopened_at = models.DateTimeField(null=True, blank=True, verbose_name="reabierto el")
    reopened_by = models.ForeignKey(
        "core.AppUser",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        verbose_name="reabrió",
    )
    reopen_reason = models.CharField(max_length=500, blank=True, verbose_name="motivo")
    #: Número de la foto vigente; 0 si nunca se cerró.
    version = models.PositiveIntegerField(default=0, verbose_name="versión")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "period_close"
        ordering = ["project", "month"]
        verbose_name = "cierre de mes"
        verbose_name_plural = "cierres de mes"
        constraints = [
            models.UniqueConstraint(fields=["project", "month"], name="period_close_month_uq"),
            models.CheckConstraint(condition=models.Q(month__day=1), name="period_close_first_day"),
            models.CheckConstraint(
                condition=~models.Q(status="closed")
                | models.Q(closed_at__isnull=False, closed_by__isnull=False, version__gte=1),
                name="period_close_closed_ok",
            ),
            models.CheckConstraint(
                condition=models.Q(reopened_at__isnull=True)
                | (models.Q(reopened_by__isnull=False) & ~models.Q(reopen_reason="")),
                name="period_close_reopen_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.project_id}:{self.month:%Y-%m}:{self.status}"


class PeriodSnapshot(OrgScopedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    period = models.ForeignKey(
        PeriodClose, on_delete=models.PROTECT, related_name="snapshots", verbose_name="mes"
    )
    version = models.PositiveIntegerField(verbose_name="versión")
    taken_at = models.DateTimeField(verbose_name="tomada el")
    taken_by = models.ForeignKey(
        "core.AppUser", on_delete=models.PROTECT, related_name="+", verbose_name="cerró"
    )
    #: Las versiones de presupuesto vigentes al cerrar, una por presupuesto (⚑D3).
    budget_versions = models.ManyToManyField(
        "core.BudgetVersion",
        through="PeriodSnapshotBudgetVersion",
        related_name="+",
        blank=True,
        verbose_name="versiones de presupuesto",
    )
    #: Versión del cálculo, para leer fotos viejas si el cálculo cambia (⚑D29).
    calc_version = models.CharField(max_length=20, verbose_name="versión del cálculo")
    data = models.JSONField(verbose_name="foto")
    #: SHA-256 de `data` en JSON canónico (`closing.snapshot.canonical`).
    fingerprint = models.CharField(max_length=64, verbose_name="huella")
    superseded_at = models.DateTimeField(null=True, blank=True, verbose_name="reemplazada el")
    reopen_reason = models.CharField(max_length=500, blank=True, verbose_name="motivo")

    class Meta:
        db_table = "period_snapshot"
        ordering = ["period", "version"]
        verbose_name = "foto de cierre"
        verbose_name_plural = "fotos de cierre"
        constraints = [
            models.UniqueConstraint(
                fields=["period", "version"], name="period_snapshot_version_uq"
            ),
            models.UniqueConstraint(
                fields=["period"],
                condition=models.Q(superseded_at__isnull=True),
                name="period_snapshot_one_current",
            ),
            models.CheckConstraint(
                condition=models.Q(version__gte=1), name="period_snapshot_version_positive"
            ),
            models.CheckConstraint(
                condition=models.Q(superseded_at__isnull=True, reopen_reason="")
                | (models.Q(superseded_at__isnull=False) & ~models.Q(reopen_reason="")),
                name="period_snapshot_superseded_reason",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.period_id}:v{self.version}"


class PeriodSnapshotBudgetVersion(OrgScopedModel):
    """Una versión de presupuesto vigente al tomar la foto (⚑D3). Se escribe al crear la foto
    y nunca cambia: la BD rechaza `UPDATE` y `DELETE`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    snapshot = models.ForeignKey(
        PeriodSnapshot, on_delete=models.PROTECT, related_name="budget_version_links"
    )
    budget_version = models.ForeignKey(
        "core.BudgetVersion", on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "period_snapshot_budget_version"
        constraints = [
            models.UniqueConstraint(
                fields=["snapshot", "budget_version"], name="period_snapshot_budget_version_uq"
            ),
        ]
