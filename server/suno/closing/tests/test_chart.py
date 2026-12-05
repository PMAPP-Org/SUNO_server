"""Gráficas de evolución (spec 3.1, ⚑D20). Puro."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.template.loader import render_to_string
from django.test import SimpleTestCase

from suno.closing import chart

D = Decimal


def point(month: int, cpi: str | None, spi: str | None, eac: str | None) -> chart.MonthPoint:
    return chart.MonthPoint(
        month=date(2026, month, 1),
        cpi=D(cpi) if cpi else None,
        spi=D(spi) if spi else None,
        bac=D("1000"),
        eac_cpi=D(eac) if eac else None,
        low=D(eac) if eac else None,
        high=D("1200") if eac else None,
    )


class EvolutionTests(SimpleTestCase):
    def test_no_points_no_chart(self) -> None:
        self.assertIsNone(chart.build_evolution([]))

    def test_positions_and_skipped_values(self) -> None:
        found = chart.build_evolution(
            [
                point(1, "1.00", "0.50", "900"),
                point(2, None, "1.00", None),
                point(3, "1.50", "1.50", "1100"),
            ]  # fmt: skip
        )
        assert found is not None  # noqa: S101 (solo en pruebas)
        indices = {line.name: line for line in found.indices.lines}
        self.assertEqual(indices["CPI"].points, "0.00,33.33 100.00,0.00")  # sin febrero
        self.assertEqual(indices["SPI"].points, "0.00,66.67 50.00,33.33 100.00,0.00")
        self.assertEqual(found.indices.reference, D("33.33"))  # 1,00 con tope 1,50
        self.assertEqual([label for _, label in found.indices.x_labels],
                         ["Ene-2026", "Feb-2026", "Mar-2026"])  # fmt: skip
        estimates = {line.name: line for line in found.estimates.lines}
        self.assertIn("EAC por CPI", estimates)
        self.assertIsNotNone(found.estimates.reference)  # el BAC

    def test_a_single_month_is_centered(self) -> None:
        found = chart.build_evolution([point(3, "1.00", "1.00", "900")])
        assert found is not None  # noqa: S101
        self.assertTrue(found.indices.lines[0].points.startswith("50.00,"))


class SinglePointTests(SimpleTestCase):
    """Con un solo mes cerrado (o un solo valor en una línea) la línea es un punto: un
    `<polyline>` de una coordenada no pinta nada, así que se repite el punto (trazo de largo
    cero) y se marca `dot` para que la plantilla lo dibuje con extremo redondo."""

    def test_a_lone_value_repeats_its_point_and_is_marked(self) -> None:
        found = chart.build_evolution([point(3, "1.00", "0.50", "900")])
        assert found is not None  # noqa: S101
        cpi = found.indices.lines[0]
        self.assertEqual(cpi.points, "50.00,33.33 50.00,33.33")
        self.assertTrue(cpi.dot)

    def test_a_line_with_one_value_among_several_months_is_a_dot(self) -> None:
        found = chart.build_evolution(
            [point(1, None, "1.00", None), point(2, "1.00", "1.00", None)]
        )
        assert found is not None  # noqa: S101
        indices = {line.name: line for line in found.indices.lines}
        self.assertTrue(indices["CPI"].dot)
        self.assertEqual(indices["CPI"].points, "100.00,33.33 100.00,33.33")
        self.assertFalse(indices["SPI"].dot)

    def test_negative_values_stay_inside_the_plot(self) -> None:
        found = chart.build_evolution(
            [point(1, "-0.50", "1.00", None), point(2, "1.00", "1.00", None)]
        )
        assert found is not None  # noqa: S101
        self.assertEqual(found.indices.lines[0].points, "0.00,100.00 100.00,33.33")

    def test_the_template_and_the_css_draw_the_dot(self) -> None:
        found = chart.build_evolution([point(3, "1.00", "1.00", "900")])
        assert found is not None  # noqa: S101
        html = render_to_string(
            "suno/closing/_evolution.html",
            {"evolution_panels": [(found.indices, "CPI y SPI"), (found.estimates, "EAC")]},
        )
        self.assertIn('class="cl-cpi cl-dot"', html)
        self.assertIn('points="50.00,33.33 50.00,33.33"', html)
        css = (Path(settings.BASE_DIR) / "suno/core/static/suno/css/projects.css").read_text(
            encoding="utf-8"
        )
        dot = re.search(r"\.cl-plot polyline\.cl-dot \{([^}]*)\}", css)
        assert dot is not None  # noqa: S101
        self.assertIn("stroke-linecap: round", dot.group(1))
        self.assertIn("stroke-dasharray: none", dot.group(1))  # Mínimo y Máximo van punteados
