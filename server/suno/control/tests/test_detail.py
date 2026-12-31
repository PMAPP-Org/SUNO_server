"""«Ver detalle» del control en bloques por pregunta (E3c, ADR-0061): la redacción."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.test import SimpleTestCase

from suno.closing.eac import CPI, CPI_SPI, REMAINING, TREND, EacRange, Estimate
from suno.control.actual_cost import CostIndicators
from suno.control.detail import (
    CPI_FLAG,
    SPI_FLAG,
    admin_line,
    control_detail,
    cost_answer,
    cost_block,
    estimate_answer,
    estimate_block,
    estimate_bounds,
    schedule_answer,
    schedule_block,
    schedule_sentence,
    tcpi_sentence,
)
from suno.control.earned_value import ControlResult, Indicators, Measure, PeriodRow, Warnings
from suno.control.periods import Period

NBSP = "\u00a0"
M = f"{NBSP}M"
D = Decimal
BAC = D("5775380000")


def cost(
    *,
    ev: str = "4389437500",
    ac: str = "3251340673.87",
    unassigned: str = "19474000",
    indirect: str = "150476165.71",
    admin: str | None = "351155000",
    bac: Decimal = BAC,
) -> CostIndicators:
    return CostIndicators(
        bac=bac,
        ev=D(ev),
        ac_assigned=D(ac),
        ac_unassigned=D(unassigned),
        ac_indirect=D(indirect),
        admin_earned=None if admin is None else D(admin),
    )


def result(pv: str = "5486860000", ev: str = "4389437500", c: CostIndicators | None = None):
    period = Period(date(2026, 3, 1), date(2026, 3, 31), "Mar-2026", True)
    row = PeriodRow(period, D(pv), D(pv), D(ev), D(ev))
    return ControlResult(
        cut=date(2026, 3, 31),
        kind="mes",
        has_budget=True,
        has_plan=True,
        indicators=Indicators(BAC, Measure(D(pv), D(ev))),
        periods=(row,),
        by_chapter=(),
        by_task=(),
        by_location=(),
        warnings=Warnings(),
        cost=c,
    )


def eac_range(*values: str | None, indicative: bool = False) -> EacRange:
    found = [D(v) for v in values if v is not None]
    marked = len(set(found)) >= 2
    low, high = (min(found), max(found)) if marked else (None, None)
    estimates = tuple(
        Estimate(
            method,
            None if v is None else D(v),
            None if v is None else BAC - D(v),
            lowest=v is not None and D(v) == low,
            highest=v is not None and D(v) == high,
        )
        for method, v in zip((CPI, CPI_SPI, REMAINING, TREND), values, strict=True)
    )
    return EacRange(estimates=estimates, indicative=indicative)


class ScheduleTests(SimpleTestCase):
    def test_behind_plan(self) -> None:
        answer = schedule_answer(D("5486860000"), D("4389437500"), D("0.80"), "red")
        self.assertEqual(answer.text, f"$1.097{M} atrasado respecto a lo planeado · SPI 0,80")
        self.assertEqual((answer.tone, answer.title), ("bad", "−$1.097.422.500,00"))
        sentence = schedule_sentence(D("0.80"), "red")
        assert sentence is not None
        self.assertEqual(sentence.text, "Ejecutado $0,80 por cada $1 planeado.")

    def test_ahead_of_plan(self) -> None:
        answer = schedule_answer(D("1000000000"), D("1050000000"), D("1.05"), "green")
        self.assertEqual(answer.text, f"$50{M} adelantado respecto a lo planeado · SPI 1,05")
        self.assertEqual(answer.tone, "good")

    def test_on_plan_and_without_plan(self) -> None:
        on_plan = schedule_answer(D("1000"), D("1000.20"), D("1.00"), "green")
        self.assertEqual(on_plan.text, "Según lo planeado · SPI 1,00")
        self.assertEqual(on_plan.title, "")
        self.assertEqual(
            schedule_answer(D(0), D(0), None, "none").text, "Sin valor planeado al corte"
        )
        self.assertIsNone(schedule_sentence(None, "none"))

    def test_block_has_three_stats_and_the_flag_on_the_difference(self) -> None:
        block = schedule_block(result())
        self.assertEqual(block.title, "Cronograma")
        self.assertEqual(
            [(s.label, s.abbr) for s in block.stats],
            [("Planeado al corte", "PV"), ("Ganado al corte", "EV"), ("Diferencia", "SV")],
        )
        planned, earned, diff = block.stats
        self.assertEqual((planned.value, planned.title), (f"$5.487{M}", "$5.486.860.000,00"))
        self.assertEqual(planned.note, f"95,0{NBSP}% del presupuesto")
        self.assertEqual(earned.note, f"76,0{NBSP}% del presupuesto")
        self.assertEqual(diff.value, f"−$1.097{M}")
        self.assertEqual(diff.chip, "SPI 0,80 · Atrasado")
        self.assertEqual(diff.flag, SPI_FLAG)
        green = schedule_block(result(pv="1000000000", ev="1050000000")).stats[2]
        self.assertEqual((green.value, green.flag), (f"+$50{M}", ""))


class CostTests(SimpleTestCase):
    def test_under_earned_value(self) -> None:
        c = cost()
        self.assertEqual(cost_answer(c).text, f"$1.119{M} por debajo del valor ganado · CPI 1,34")
        block = cost_block(c)
        assert block is not None and block.sentence is not None
        self.assertEqual(block.title, "Costo")
        self.assertEqual(block.sentence.text, "Ejecutado $1,34 de obra por cada $1 de costo.")
        spent, earned, diff = block.stats
        self.assertEqual((spent.label, spent.abbr), ("Costo real", "AC"))
        self.assertEqual(spent.value, f"$3.271{M}")
        self.assertEqual(spent.title, "$3.270.814.673,87")
        self.assertEqual(spent.note, f"56,6{NBSP}% del presupuesto · $19,5{M} sin asignar")
        self.assertEqual((earned.label, earned.abbr), ("Valor ganado", "EV"))
        self.assertEqual(
            (diff.value, diff.chip, diff.flag), (f"+$1.119{M}", "CPI 1,34 · En presupuesto", "")
        )

    def test_over_earned_value_is_flagged(self) -> None:
        c = cost(ev="900000", ac="1200000", unassigned="0", bac=D("5400000"))
        self.assertEqual(
            cost_answer(c).text, f"$300{NBSP}mil por encima del valor ganado · CPI 0,75"
        )
        self.assertEqual(cost_answer(c).tone, "bad")
        block = cost_block(c)
        assert block is not None
        self.assertEqual(block.stats[0].note, f"22,2{NBSP}% del presupuesto")
        self.assertEqual(block.stats[2].flag, CPI_FLAG)

    def test_without_module_and_without_costs(self) -> None:
        self.assertIsNone(cost_block(None))
        empty = cost_block(cost(ac="0", unassigned="0", indirect="0"))
        assert empty is not None
        self.assertTrue(empty.empty)
        self.assertEqual(empty.answer.text, "Sin costos aprobados al corte")
        self.assertEqual(empty.stats, ())
        only_indirect = cost(ac="0", unassigned="0")
        self.assertEqual(cost_answer(only_indirect).text, "Sin costo real directo al corte")


class EstimateTests(SimpleTestCase):
    def test_range_under_the_budget(self) -> None:
        bounds = estimate_bounds(
            cost(), eac_range("4303557722.64", "4561800000", "4656800000", "4667991542.34")
        )
        answer = estimate_answer(BAC, bounds)
        self.assertEqual(
            answer.text,
            f"Entre $4.304{M} y $4.668{M} · por debajo del presupuesto de $5.775{M}",
        )
        self.assertEqual(answer.title, "$4.303.557.722,64 – $4.667.991.542,34")
        self.assertEqual(answer.tone, "good")

    def test_range_over_and_around_the_budget(self) -> None:
        over = estimate_answer(BAC, (D("6000000000"), D("6500000000")))
        self.assertEqual(
            over.text, f"Entre $6.000{M} y $6.500{M} · por encima del presupuesto de $5.775{M}"
        )
        self.assertEqual(over.tone, "bad")
        around = estimate_answer(BAC, (D("5000000000"), D("6000000000")))
        self.assertTrue(around.text.endswith(f"el presupuesto de $5.775{M} queda dentro del rango"))

    def test_single_value_indicative_and_none(self) -> None:
        single = estimate_bounds(cost(), eac_range(None, None, "4656800000", None))
        self.assertEqual(single, (D("4656800000"), D("4656800000")))
        answer = estimate_answer(BAC, single, indicative=True)
        self.assertEqual(
            answer.text, f"$4.657{M} · por debajo del presupuesto de $5.775{M} (indicativo)"
        )
        self.assertEqual(estimate_bounds(cost(), None), (cost().eac, cost().eac))
        no_ev = cost(ev="0")
        self.assertIsNone(estimate_bounds(no_ev, None))
        self.assertEqual(
            estimate_answer(BAC, None).text,
            "Sin estimado: falta valor ganado o costo real directo al corte",
        )

    def test_tcpi(self) -> None:
        under = tcpi_sentence(cost())
        self.assertEqual(
            under.text, "TCPI requerido para terminar en presupuesto: 0,55 (con margen)."
        )
        self.assertEqual(under.strong, "0,55")
        over = tcpi_sentence(cost(ev="900000", ac="1200000", unassigned="0", bac=D("5400000")))
        self.assertEqual(
            over.text,
            "TCPI requerido para terminar en presupuesto: 1,07 (exige mejorar el rendimiento).",
        )
        self.assertEqual(over.tone, "bad")
        exhausted = tcpi_sentence(cost(ac="6000000000", unassigned="0"))
        self.assertTrue(exhausted.text.startswith("Presupuesto agotado"))
        self.assertEqual(exhausted.tone, "bad")

    def test_block_only_with_costs(self) -> None:
        self.assertIsNone(estimate_block(None, None))
        self.assertIsNone(estimate_block(cost(ac="0", unassigned="0", indirect="0"), None))
        block = estimate_block(cost(), None)
        assert block is not None
        self.assertEqual(block.title, "Estimado al terminar")


class AdminAndDetailTests(SimpleTestCase):
    def test_admin_line_with_and_without_admin(self) -> None:
        line = admin_line(cost())
        assert line is not None and line.indirect is not None
        self.assertEqual(
            line.text,
            f"Administración: CPI adm. 2,33 · indirectos $150{M} de $351{M} ganados · "
            "CPI total 1,39",
        )
        self.assertEqual(line.indirect.exact, "$150.476.165,71")
        no_admin = admin_line(cost(admin=None))
        assert no_admin is not None
        self.assertFalse(no_admin.has_admin)
        self.assertEqual(
            no_admin.text, "Administración: sin línea de Administración · CPI total 1,28"
        )
        self.assertIsNone(admin_line(None))
        self.assertIsNone(admin_line(cost(ac="0", unassigned="0", indirect="0")))

    def test_control_detail(self) -> None:
        self.assertIsNone(control_detail(None, None))
        detail = control_detail(result(c=cost()), None)
        assert detail is not None
        self.assertEqual(detail.scale_note, "el presupuesto (BAC) es 5.775,4")
        self.assertEqual(
            detail.periods.text, "1 periodo · valor planeado, ganado y costo real por periodo"
        )
        self.assertIsNotNone(detail.cost)
        without_costs = control_detail(result(), None)
        assert without_costs is not None
        self.assertIsNone(without_costs.cost)
        self.assertIsNone(without_costs.estimate)
        self.assertIsNone(without_costs.admin)
        self.assertEqual(
            without_costs.periods.text, "1 periodo · valor planeado y ganado por periodo"
        )
