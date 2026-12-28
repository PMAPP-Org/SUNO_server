"""Equipos de la demo (⚑9 del plan), por los servicios de `suno.equipment`.

Por obra: tres equipos (propios y alquilados) con tarifa, vinculados a la obra y con el agente de
campo como operador; jornadas de las últimas semanas (completadas, una cancelada, una en curso y
programadas), preoperacionales revisados (aprobados, uno rechazado y uno con corrección),
mantenimiento (un plan, una preventiva cerrada y una correctiva en borrador), tanqueos y, si hay
volqueta propia, viajes de transporte propio.

Las jornadas de cada obra caen en días distintos de la semana y en franjas distintas por equipo:
el operador es el mismo y el servicio no deja que se cruce consigo mismo.
"""

from __future__ import annotations

import random
import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone

from suno.core.context import RequestContext
from suno.core.models import AppUser, Equipment, EquipmentType, Project
from suno.demo.profiles import PortfolioProfile
from suno.equipment import fuel, inspections, maintenance, services, transport
from suno.equipment.inspections import AnswerIn

#: Días de la semana de las jornadas de cada obra (lunes = 0).
WEEKDAYS = {"vial": (0, 3), "edificacion": (1, 4), "urbanismo": (2, 5)}
#: Franja de cada uno de los tres equipos de una obra.
SLOTS = ((time(6), time(10)), (time(10, 30), time(14, 30)), (time(15), time(18)))
HISTORY_DAYS = 56


class EquipmentSeeder:
    def __init__(
        self,
        *,
        owner: RequestContext,
        manager: RequestContext,
        supervisor: RequestContext,
        operator: RequestContext,
        rng: random.Random,
    ) -> None:
        self.owner, self.manager, self.supervisor, self.operator = (
            owner, manager, supervisor, operator,
        )  # fmt: skip
        self.rng = rng
        self.types: dict[str, EquipmentType] = {}
        self.station: Any = None
        self.counts = {"usages": 0, "inspections": 0, "orders": 0, "fills": 0, "trips": 0}

    def _type(self, code: str, name: str, checklist: tuple[str, ...]) -> EquipmentType:
        if code not in self.types:
            kind = services.create_equipment_type(self.owner, code=code, name=name)
            for number, label in enumerate(checklist):
                inspections.define_checklist_item(
                    self.owner, equipment_type_id=kind.pk, label=label, critical=number == 0
                )
            self.types[code] = kind
        return self.types[code]

    def _station(self) -> Any:
        if self.station is None:
            supplier = fuel.create_supplier(
                self.owner, name="Combustibles La Ruta (demo)", tax_id="999000501"
            )
            self.station = fuel.create_station(
                self.owner, supplier_id=supplier.pk, name="Estación La Ruta (demo)"
            )
            fuel.set_station_rate(
                self.owner, station_id=self.station.pk,
                valid_from=timezone.localdate() - timedelta(days=400),
                price_per_gallon=Decimal("10950"),
            )  # fmt: skip
        return self.station

    def seed(self, project: Project, profile: PortfolioProfile, operator_user: AppUser) -> None:
        today = timezone.localdate()
        start = today - timedelta(days=HISTORY_DAYS)
        machines: list[tuple[Equipment, Any]] = []
        for spec in profile.equipment:
            kind = self._type(spec.type_code, spec.type_name, spec.checklist)
            machine = services.create_equipment(
                self.owner, equipment_type_id=kind.pk, code=spec.code, name=spec.name,
                manufacturer=spec.maker, model=spec.model, manufacture_year=spec.year,
                ownership=spec.ownership,
                owner_name="Alquileres Demo SAS" if spec.ownership == "rented" else "",
            )  # fmt: skip
            own, ope, mnt, lab = spec.rate
            services.set_equipment_rate(
                self.owner, equipment_id=machine.pk, valid_from=start - timedelta(days=30),
                ownership_rate=Decimal(own), operation_rate=Decimal(ope),
                maintenance_rate=Decimal(mnt), labor_rate=Decimal(lab),
                notes="Tarifa de demostración",
            )  # fmt: skip
            services.link_project(
                self.owner, equipment_id=machine.pk, project_id=project.pk, started_on=start
            )
            services.assign_operator(
                self.owner, equipment_id=machine.pk, operator_id=operator_user.pk,
                project_id=project.pk, valid_from=start,
            )  # fmt: skip
            machines.append((machine, spec))
        self._usages(project, profile, machines, operator_user, start, today)
        self._inspections(machines, today)
        self._maintenance(machines, today)
        self._fuel(machines, profile, today)
        self._trips(project, profile, machines, operator_user, today)

    def _days(self, profile: PortfolioProfile, start: date, end: date) -> list[date]:
        weekdays = WEEKDAYS[profile.key]
        return [
            day
            for day in (start + timedelta(days=n) for n in range((end - start).days + 1))
            if day.weekday() in weekdays
        ]

    def _usages(self, project: Project, profile: PortfolioProfile, machines: list[Any],
                operator: AppUser, start: date, today: date) -> None:  # fmt: skip
        past = self._days(profile, start, today - timedelta(days=1))
        future = self._days(profile, today + timedelta(days=1), today + timedelta(days=10))
        for slot, (machine, spec) in enumerate(machines):
            begin, end = SLOTS[slot]
            plan: list[tuple[date, str]] = [(day, "completed") for day in past]
            plan += [(day, "scheduled") for day in future[:2]]
            for number, (day, status) in enumerate(plan):
                if status == "completed" and number % 9 == 4:
                    status = "cancelled"
                services.create_equipment_usage(
                    self.owner, equipment_id=machine.pk, project_id=project.pk,
                    operator_id=operator.pk, usage_date=day, start_time=begin, end_time=end,
                    activity=spec.activity, status=status,
                    budget_item_code=spec.item if number % 5 else "",
                )  # fmt: skip
                self.counts["usages"] += 1

    def _inspections(self, machines: list[Any], today: date) -> None:
        decisions = ("approve", "approve", "reject", "approve", "request_correction")
        for number, (machine, _) in enumerate(machines):
            checklist = inspections.checklist_for(self.operator, machine.equipment_type_id)
            for offset, decision in enumerate(decisions[: 3 + number]):
                faulty = decision != "approve"
                answers = [
                    AnswerIn(
                        item.pk,
                        not (faulty and index == 1),
                        "Fuga leve en una manguera" if faulty and index == 1 else "",
                    )
                    for index, item in enumerate(checklist)
                ]
                at = timezone.make_aware(
                    datetime.combine(today - timedelta(days=12 - 2 * offset), time(6, 10))
                )
                done = inspections.submit_inspection(
                    self.operator, inspection_id=uuid.uuid4(), equipment_id=machine.pk,
                    captured_at=at, answers=answers, meter_unit="hours",
                    meter_value=_meter(number, at.date(), today),
                    notes="Preoperacional de demostración",
                )  # fmt: skip
                inspections.review_inspection(
                    self.supervisor, done.pk, decision=decision,
                    comment="" if decision == "approve" else "Corregir antes de operar.",
                )  # fmt: skip
                self.counts["inspections"] += 1

    def _maintenance(self, machines: list[Any], today: date) -> None:
        machine = machines[0][0]
        plan = maintenance.create_plan(
            self.owner, equipment_id=machine.pk, name="Cambio de aceite y filtros", kind="date",
            interval_days=60, last_done_on=today - timedelta(days=50),
        )  # fmt: skip
        order = maintenance.create_work_order(
            self.owner, equipment_id=machine.pk, kind="preventive",
            description="Cambio de aceite de motor y filtros", plan_id=plan.pk,
            mechanic_ids=[self.operator.user_id],
        )  # fmt: skip
        maintenance.add_line(
            self.owner, order.pk, kind="part", description="Kit de filtros",
            quantity=Decimal("1"), unit_cost=Decimal("380000"), supplier="Repuestos Demo",
        )  # fmt: skip
        maintenance.add_line(
            self.owner, order.pk, kind="labor", description="Mecánico (horas)",
            quantity=Decimal("3"), unit_cost=Decimal("45000"),
        )  # fmt: skip
        maintenance.approve_order(self.supervisor, order.pk)
        maintenance.start_order(self.owner, order.pk)
        maintenance.close_order(
            self.owner, order.pk, downtime_hours=Decimal("4"), notes="Sin novedades"
        )
        maintenance.create_work_order(
            self.owner, equipment_id=machines[1][0].pk, kind="corrective",
            description="Revisar fuga en manguera hidráulica (reportada en preoperacional)",
        )  # fmt: skip
        self.counts["orders"] += 2

    def _fuel(self, machines: list[Any], profile: PortfolioProfile, today: date) -> None:
        station = self._station()
        for number, (machine, _) in enumerate(machines):
            for week in range(3):
                at = timezone.make_aware(
                    datetime.combine(today - timedelta(days=20 - 7 * week), time(16, 30))
                )
                fuel.register_fill(
                    self.operator, fill_id=uuid.uuid4(), equipment_id=machine.pk,
                    source="station", station_id=station.pk,
                    voucher_number=f"V-{profile.control.project_code}-{number}{week:02d}",
                    filled_at=at, gallons=Decimal(18 + 6 * number + week),
                    meter_unit="hours", meter_value=_meter(number, at.date(), today),
                    work_front=profile.control.leaves[3].front,
                )  # fmt: skip
                self.counts["fills"] += 1

    def _trips(self, project: Project, profile: PortfolioProfile, machines: list[Any],
               operator: AppUser, today: date) -> None:  # fmt: skip
        trucks = [machine for machine, spec in machines if spec.type_code == "VOL"]
        if not trucks:
            return
        material = transport.create_material(self.owner, name="Sobrante de excavación (demo)")
        route = transport.create_route(
            self.owner, origin=profile.control.leaves[3].front,
            destination="Botadero autorizado (demo)", distance_km=Decimal("8.4"),
        )  # fmt: skip
        transport.set_rate(
            self.owner, route_id=route.pk, material_id=material.pk,
            valid_from=today - timedelta(days=90), price_per_m3=Decimal("9500"),
        )  # fmt: skip
        for number in range(4):
            transport.register_trip(
                self.operator, trip_id=uuid.uuid4(),
                recorded_at=timezone.make_aware(
                    datetime.combine(today - timedelta(days=10 - 2 * number), time(11))
                ),
                route_id=route.pk, material_id=material.pk, volume_m3=Decimal("14"),
                requested_by_id=self.manager.user_id, dispatched_by_id=operator.pk,
                received_by_id=self.supervisor.user_id, equipment_id=trucks[0].pk,
            )  # fmt: skip
            self.counts["trips"] += 1


def _meter(number: int, day: date, today: date) -> Decimal:
    """Horómetro creciente en el tiempo (las lecturas no pueden bajar): 8 h por día."""
    return Decimal(1000 + 300 * number + 8 * (day - (today - timedelta(days=90))).days)
