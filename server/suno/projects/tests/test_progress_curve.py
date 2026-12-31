"""Cálculo puro de la curva de avance (ADR-0062): pesos, avance lineal, fuentes del real,
periodos y dibujo."""

from __future__ import annotations

from datetime import date
from unittest import TestCase

from suno.control.periods import PeriodRangeError
from suno.projects.mspdi import parse_mspdi
from suno.projects.progress_curve import (
    BEHIND_THRESHOLD_PP,
    PERCENT,
    PHYSICAL,
    CurveTask,
    RealPoint,
    actual_pct,
    actual_source,
    build_curve,
    default_kind,
    draw,
    parsed_snapshot,
    planned_fraction,
    planned_pct,
    snapshot,
    weigh,
)
from suno.projects.summary import curve_cards, curve_notices
from suno.projects.workdays import CalendarException, WorkCalendar

from .samples import v1, v2

CAL = WorkCalendar()  # lunes a viernes


def task(
    key: str,
    *,
    start: date | None = None,
    finish: date | None = None,
    baseline: tuple[date, date] | None = None,
    summary: bool = False,
    milestone: bool = False,
    pct: float | None = None,
    physical: float | None = None,
) -> CurveTask:
    return CurveTask(
        key=key,
        label=f"{key} Tarea",
        is_summary=summary,
        is_milestone=milestone,
        start=start,
        finish=finish,
        baseline_start=baseline[0] if baseline else None,
        baseline_finish=baseline[1] if baseline else None,
        project_pct=pct,
        project_physical_pct=physical,
    )


# Lunes 2 a viernes 6 de marzo de 2026 (5 días hábiles) y lunes 9 a viernes 20 (10).
WEEK1 = (date(2026, 3, 2), date(2026, 3, 6))
WEEKS23 = (date(2026, 3, 9), date(2026, 3, 20))


class WeightTests(TestCase):
    def test_leaves_weigh_their_working_days(self) -> None:
        plan = weigh([task("1", baseline=WEEK1), task("2", baseline=WEEKS23)], CAL)
        self.assertEqual([i.weight for i in plan.items], [5, 10])
        self.assertEqual(plan.total_weight, 15)
        self.assertTrue(plan.baseline)

    def test_summary_tasks_are_excluded(self) -> None:
        plan = weigh(
            [
                task("1", baseline=(WEEK1[0], WEEKS23[1]), summary=True),
                task("1.1", baseline=WEEK1),
            ],
            CAL,
        )
        self.assertEqual([i.task.key for i in plan.items], ["1.1"])
        self.assertEqual(plan.total_weight, 5)

    def test_milestone_and_span_without_working_days_weigh_zero(self) -> None:
        saturday = (date(2026, 3, 7), date(2026, 3, 8))
        plan = weigh(
            [
                task("1", baseline=(WEEK1[1], WEEK1[1]), milestone=True),
                task("2", baseline=saturday),
                task("3", baseline=WEEK1),
            ],
            CAL,
        )
        self.assertEqual([i.weight for i in plan.items], [0, 0, 5])

    def test_holidays_of_the_calendar_reduce_the_weight(self) -> None:
        holiday = CalendarException(date(2026, 3, 4), date(2026, 3, 4), working=False)
        plan = weigh([task("1", baseline=WEEK1)], WorkCalendar(exceptions=[holiday]))
        self.assertEqual(plan.total_weight, 4)

    def test_without_baseline_uses_current_dates(self) -> None:
        plan = weigh([task("1", start=WEEK1[0], finish=WEEK1[1])], CAL)
        self.assertFalse(plan.baseline)
        self.assertEqual(plan.total_weight, 5)
        self.assertEqual(plan.without_baseline, ())

    def test_leaf_without_baseline_in_a_baselined_schedule_is_flagged(self) -> None:
        plan = weigh(
            [task("1", baseline=WEEK1), task("2", start=WEEKS23[0], finish=WEEKS23[1])], CAL
        )
        self.assertTrue(plan.baseline)
        self.assertEqual(plan.without_baseline, ("2 Tarea",))
        self.assertEqual(plan.total_weight, 15)

    def test_baseline_wins_over_current_dates(self) -> None:
        plan = weigh([task("1", start=WEEKS23[0], finish=WEEKS23[1], baseline=WEEK1)], CAL)
        self.assertEqual((plan.items[0].start, plan.items[0].finish), WEEK1)

    def test_undated_and_inverted_leaves_do_not_count(self) -> None:
        plan = weigh(
            [
                task("1"),
                task("2", start=WEEK1[1], finish=WEEK1[0]),
                task("3", baseline=WEEK1),
            ],
            CAL,
        )
        self.assertEqual(plan.undated, ("1 Tarea", "2 Tarea"))
        self.assertEqual(plan.total_weight, 5)

    def test_empty_schedule(self) -> None:
        plan = weigh([], CAL)
        self.assertEqual(plan.total_weight, 0)
        self.assertIsNone(plan.first)
        self.assertIsNone(planned_pct(plan, date(2026, 3, 1), CAL))
        self.assertIsNone(actual_pct(plan, PERCENT))
        self.assertIsNone(
            build_curve(plan, CAL, cut=date(2026, 3, 1), real=[], real_at_cut=None, kind="mes")
        )


class PlannedTests(TestCase):
    def setUp(self) -> None:
        self.item = weigh([task("1", baseline=WEEK1)], CAL).items[0]

    def test_before_start_is_zero(self) -> None:
        self.assertEqual(planned_fraction(self.item, date(2026, 3, 1), CAL), 0.0)

    def test_inside_is_linear_in_working_days(self) -> None:
        self.assertAlmostEqual(planned_fraction(self.item, date(2026, 3, 2), CAL), 0.2)
        self.assertAlmostEqual(planned_fraction(self.item, date(2026, 3, 4), CAL), 0.6)

    def test_from_finish_on_is_one(self) -> None:
        self.assertEqual(planned_fraction(self.item, date(2026, 3, 6), CAL), 1.0)
        self.assertEqual(planned_fraction(self.item, date(2026, 4, 1), CAL), 1.0)

    def test_zero_span_jumps_at_its_finish(self) -> None:
        sunday = date(2026, 3, 8)
        item = weigh([task("1", baseline=(sunday, sunday))], CAL).items[0]
        self.assertEqual(planned_fraction(item, date(2026, 3, 7), CAL), 0.0)
        self.assertEqual(planned_fraction(item, sunday, CAL), 1.0)

    def test_total_is_duration_weighted(self) -> None:
        plan = weigh([task("1", baseline=WEEK1), task("2", baseline=WEEKS23)], CAL)
        # Al viernes 13: la primera completa (5) y la mitad de la segunda (5 de 10).
        self.assertAlmostEqual(planned_pct(plan, date(2026, 3, 13), CAL) or 0, 100 * 10 / 15)
        self.assertEqual(planned_pct(plan, date(2026, 2, 1), CAL), 0.0)
        self.assertEqual(planned_pct(plan, date(2026, 4, 1), CAL), 100.0)

    def test_only_zero_weights_gives_none(self) -> None:
        plan = weigh([task("1", baseline=(WEEK1[1], WEEK1[1]), milestone=True)], CAL)
        self.assertIsNone(planned_pct(plan, WEEK1[1], CAL))


class ActualTests(TestCase):
    def test_physical_when_any_leaf_has_it(self) -> None:
        tasks = [
            task("1", baseline=WEEK1, pct=100, physical=80),
            task("2", baseline=WEEKS23, pct=50, physical=None),
        ]
        self.assertEqual(actual_source(tasks), PHYSICAL)
        # La que no trae físico usa su % completado: (5·80 + 10·50) / 15.
        self.assertAlmostEqual(actual_pct(weigh(tasks, CAL), PHYSICAL) or 0, 900 / 15)

    def test_percent_when_physical_is_all_zero(self) -> None:
        tasks = [
            task("1", baseline=WEEK1, pct=100, physical=0),
            task("2", baseline=WEEKS23, pct=40, physical=0),
            task("0", baseline=WEEK1, pct=0, physical=90, summary=True),
        ]
        self.assertEqual(actual_source(tasks), PERCENT)
        self.assertAlmostEqual(actual_pct(weigh(tasks, CAL), PERCENT) or 0, 900 / 15)

    def test_missing_pct_counts_as_zero_and_values_are_clamped(self) -> None:
        tasks = [task("1", baseline=WEEK1, pct=None), task("2", baseline=WEEK1, pct=150)]
        self.assertAlmostEqual(actual_pct(weigh(tasks, CAL), PERCENT) or 0, 50.0)

    def test_milestones_do_not_move_the_actual(self) -> None:
        tasks = [
            task("1", baseline=WEEK1, pct=20),
            task("2", baseline=(WEEK1[1], WEEK1[1]), milestone=True, pct=100),
        ]
        self.assertAlmostEqual(actual_pct(weigh(tasks, CAL), PERCENT) or 0, 20.0)

    def test_snapshot(self) -> None:
        tasks = [task("1", baseline=WEEK1, pct=30)]
        self.assertEqual(snapshot(tasks, CAL), {"pct": 30.0, "source": PERCENT})
        self.assertEqual(snapshot([], CAL), {"pct": None, "source": PERCENT})

    def test_parsed_snapshot_of_the_samples(self) -> None:
        # v1: físico en Localización (100) y Descapote (50); Columnas sin físico (0 %). Pesos de
        # la línea base: 5, 5 y 8 (el lunes 23 es festivo); el hito pesa 0.
        self.assertEqual(
            parsed_snapshot(parse_mspdi(v1())), {"pct": round(750 / 18, 2), "source": PHYSICAL}
        )
        # v2: sin físico, % completado: 100, 100 y Vigas 10 sobre 9 días.
        self.assertEqual(
            parsed_snapshot(parse_mspdi(v2())), {"pct": round(1090 / 19, 2), "source": PERCENT}
        )


class CurveTests(TestCase):
    def setUp(self) -> None:
        self.plan = weigh(
            [task("1", baseline=WEEK1, pct=100), task("2", baseline=WEEKS23, pct=20)], CAL
        )
        self.cut = date(2026, 3, 13)

    def curve(self, real: list[RealPoint], *, kind: str = "semana", real_at_cut: float = 40.0):
        curve = build_curve(
            self.plan, CAL, cut=self.cut, real=real, real_at_cut=real_at_cut, kind=kind
        )
        assert curve is not None
        return curve

    def test_rows_are_cumulative_by_period(self) -> None:
        curve = self.curve([RealPoint(self.cut, 40.0, 2)])
        labels = [r.period.label for r in curve.rows]
        # La semana del corte termina en él; el resto de esa semana es otra fila.
        self.assertEqual(
            labels,
            ["02-mar-2026", "09-mar-2026", "09-mar-2026 (tras el corte)", "16-mar-2026"],
        )
        planned = [round(r.planned or 0, 1) for r in curve.rows]
        self.assertEqual(planned, [33.3, 66.7, 66.7, 100.0])
        self.assertEqual(curve.rows[1].real, RealPoint(self.cut, 40.0, 2, 100 * 10 / 15))
        self.assertIsNone(curve.rows[0].real)
        self.assertIsNone(curve.rows[2].real)

    def test_at_cut_and_gap(self) -> None:
        curve = self.curve([], real_at_cut=40.0)
        self.assertAlmostEqual(curve.planned_at_cut or 0, 100 * 10 / 15)
        self.assertAlmostEqual(curve.gap or 0, 40.0 - 100 * 10 / 15)
        self.assertTrue(curve.behind)

    def test_threshold(self) -> None:
        planned = 100 * 10 / 15
        self.assertFalse(self.curve([], real_at_cut=planned - BEHIND_THRESHOLD_PP).behind)
        self.assertTrue(self.curve([], real_at_cut=planned - BEHIND_THRESHOLD_PP - 0.1).behind)
        self.assertFalse(self.curve([], real_at_cut=planned + 10).behind)

    def test_points_sorted_and_one_per_day(self) -> None:
        curve = self.curve(
            [
                RealPoint(self.cut, 40.0, 3),
                RealPoint(date(2026, 3, 6), 25.0, 1),
                RealPoint(self.cut, 35.0, 2),
            ]
        )
        self.assertEqual([(p.day, p.number) for p in curve.points], [(WEEK1[1], 1), (self.cut, 3)])
        self.assertAlmostEqual(curve.points[0].planned or 0, 100 * 5 / 15)
        self.assertAlmostEqual(curve.points[0].gap or 0, 25.0 - 100 * 5 / 15)

    def test_series_covers_points_and_cut_outside_the_plan(self) -> None:
        late_cut = date(2026, 4, 2)
        curve = build_curve(
            self.plan, CAL, cut=late_cut, real=[RealPoint(late_cut, 90.0, 1)], real_at_cut=90.0,
            kind="mes",
        )  # fmt: skip
        assert curve is not None
        self.assertEqual(curve.rows[0].period.start, date(2026, 3, 1))
        self.assertEqual(curve.rows[-1].period.end, late_cut)

    def test_absurd_dates_raise_a_range_error(self) -> None:
        plan = weigh([task("1", baseline=(date(2000, 1, 3), date(2099, 12, 31)))], CAL)
        with self.assertRaises(PeriodRangeError):
            build_curve(plan, CAL, cut=date(2026, 3, 1), real=[], real_at_cut=0.0, kind="semana")

    def test_default_kind(self) -> None:
        self.assertEqual(default_kind(date(2026, 1, 1), date(2026, 4, 30)), "semana")
        self.assertEqual(default_kind(date(2026, 1, 1), date(2026, 12, 31)), "mes")


class DrawTests(TestCase):
    def test_coordinates(self) -> None:
        plan = weigh([task("1", baseline=WEEK1, pct=50)], CAL)
        wednesday = date(2026, 3, 4)
        curve = build_curve(
            plan, CAL, cut=wednesday, real=[RealPoint(wednesday, 50.0, 1)], real_at_cut=50.0,
            kind="semana",
        )  # fmt: skip
        assert curve is not None
        drawing = draw(curve)
        # La semana del 2 al 8 de marzo, partida en el corte: el miércoles 4 es el día 3 de 7 y
        # lleva 3 de 5 días hábiles programados (60 %).
        self.assertEqual(drawing.planned_points, "0,100 42.86,40.00 100.00,0.00")
        self.assertEqual(drawing.real_points, "0,100 42.86,50.00")
        self.assertEqual(drawing.dots, (("42.86", "50.00"),))
        self.assertEqual(drawing.cut_x, "42.86")
        self.assertEqual(drawing.x_labels[0], ("21.43", "02-mar-2026"))

    def test_without_points_there_is_no_real_line(self) -> None:
        plan = weigh([task("1", baseline=WEEK1)], CAL)
        curve = build_curve(plan, CAL, cut=WEEK1[1], real=[], real_at_cut=None, kind="semana")
        assert curve is not None
        self.assertEqual(draw(curve).real_points, "")
        self.assertEqual(draw(curve).dots, ())

    def test_labels_are_capped(self) -> None:
        plan = weigh([task("1", baseline=(date(2026, 1, 5), date(2026, 12, 25)))], CAL)
        curve = build_curve(plan, CAL, cut=date(2026, 6, 1), real=[], real_at_cut=0, kind="semana")
        assert curve is not None
        self.assertLessEqual(len(draw(curve).x_labels), 8)


class CardsAndNoticesTests(TestCase):
    def curve(self, real_at_cut: float):
        plan = weigh([task("1", baseline=WEEK1), task("2", baseline=WEEKS23)], CAL)
        curve = build_curve(
            plan, CAL, cut=date(2026, 3, 13), real=[], real_at_cut=real_at_cut, kind="semana"
        )
        assert curve is not None
        return curve, plan

    def test_cards(self) -> None:
        curve, plan = self.curve(50.0)
        cards = curve_cards(curve, plan, PHYSICAL)
        self.assertEqual([c.label for c in cards], ["% programado", "% real", "Diferencia"])
        self.assertEqual(cards[0].value, "66,7\u00a0%")
        self.assertEqual(cards[0].note, "Al 13/03/2026, según línea base")
        self.assertEqual(cards[1].note, "% físico del Project")
        self.assertEqual(cards[2].value, "\u221216,7\u00a0pp")
        self.assertEqual(cards[2].tone, "red")
        self.assertIn("16,7\u00a0pp atrás", cards[2].flag)
        curve, plan = self.curve(70.0)
        ahead = curve_cards(curve, plan, PERCENT)[2]
        self.assertEqual((ahead.value, ahead.tone, ahead.flag), ("+3,3\u00a0pp", "", ""))

    def test_notices(self) -> None:
        plan = weigh(
            [task("1"), task("2", start=WEEK1[0], finish=WEEK1[1]), task("3", baseline=WEEK1)],
            CAL,
        )
        keys = [n.key for n in curve_notices(plan, missing_versions=2)]
        self.assertEqual(keys, ["undated", "without_baseline", "missing_versions"])
        plan = weigh([task("1", start=WEEK1[0], finish=WEEK1[1])], CAL)
        self.assertEqual([n.key for n in curve_notices(plan, missing_versions=0)], ["no_baseline"])
        milestone = weigh([task("1", baseline=(WEEK1[0], WEEK1[0]), milestone=True)], CAL)
        self.assertEqual(
            [n.key for n in curve_notices(milestone, missing_versions=0)], ["zero_weight"]
        )
        self.assertEqual(curve_notices(weigh([], CAL), missing_versions=0), [])
