"""Reglas de cifras de las tablas (E3b, ADR-0061 § «Reglas de cifras»).

Sin BD. `money_whole` y `signed_whole` (pesos sin centavos, tablas de detalle), `money_m` (millones
con un decimal, tablas de totales con «Cifras en millones de $»), `pct` e `index2`. Los bordes: sin
dato frente a cero, redondeo mitad hacia arriba, negativos con el menos tipográfico, lo que redondea
a cero sin signo, y entradas `int`, `str`, `float` y `Decimal`.
"""

from __future__ import annotations

from decimal import Decimal

from django.template import Context, Template
from django.test import SimpleTestCase

from suno.core.templatetags.money_tags import (
    MINUS,
    NBSP,
    index2,
    money,
    money_m,
    money_whole,
    pct,
    signed_whole,
)

D = Decimal


class MoneyWholeTests(SimpleTestCase):
    def test_no_value_is_blank_but_zero_is_written(self) -> None:
        self.assertEqual(money_whole(None), "")
        self.assertEqual(money_whole(""), "")
        self.assertEqual(money_whole(0), "$0")
        self.assertEqual(money_whole(D("0.00")), "$0")

    def test_thousands_with_dot_and_no_cents(self) -> None:
        self.assertEqual(money_whole(D("45320")), "$45.320")
        self.assertEqual(money_whole(D("5775380000.00")), "$5.775.380.000")
        self.assertEqual(money_whole(D("999")), "$999")

    def test_rounds_half_up(self) -> None:
        self.assertEqual(money_whole(D("45320.49")), "$45.320")
        self.assertEqual(money_whole(D("45320.50")), "$45.321")
        self.assertEqual(money_whole(D("999.5")), "$1.000")
        self.assertEqual(money_whole(D("-45320.50")), f"{MINUS}$45.321")

    def test_negatives_use_the_typographic_minus_before_the_symbol(self) -> None:
        self.assertEqual(money_whole(D("-3150000")), f"{MINUS}$3.150.000")

    def test_negative_that_rounds_to_zero_has_no_sign(self) -> None:
        self.assertEqual(money_whole(D("-0.4")), "$0")

    def test_accepts_ints_strings_and_floats(self) -> None:
        self.assertEqual(money_whole(1234567), "$1.234.567")
        self.assertEqual(money_whole("1234.5"), "$1.235")
        self.assertEqual(money_whole(1234.5), "$1.235")

    def test_text_that_is_not_a_number_is_blank(self) -> None:
        self.assertEqual(money_whole("abc"), "")

    def test_signed_whole_has_no_symbol(self) -> None:
        self.assertEqual(signed_whole(D("-45320.5")), f"{MINUS}45.321")
        self.assertEqual(signed_whole(D("45320")), "45.320")
        self.assertEqual(signed_whole(0), "0")
        self.assertEqual(signed_whole(None), "")


class MoneyMillionsTests(SimpleTestCase):
    def test_no_value_is_blank_but_zero_is_written(self) -> None:
        self.assertEqual(money_m(None), "")
        self.assertEqual(money_m(""), "")
        self.assertEqual(money_m(0), "0,0")

    def test_one_decimal_in_millions_without_symbol(self) -> None:
        self.assertEqual(money_m(D("5775380000.00")), "5.775,4")
        self.assertEqual(money_m(D("85400000")), "85,4")
        self.assertEqual(money_m(D("1000000")), "1,0")
        self.assertEqual(money_m(D("120000")), "0,1")

    def test_rounds_half_up(self) -> None:
        self.assertEqual(money_m(D("950000")), "1,0")
        self.assertEqual(money_m(D("949999.99")), "0,9")
        self.assertEqual(money_m(D("1250000")), "1,3")
        self.assertEqual(money_m(D("1249999")), "1,2")
        self.assertEqual(money_m(D("999950000")), "1.000,0")

    def test_negatives_use_the_typographic_minus(self) -> None:
        self.assertEqual(money_m(D("-1085200000")), f"{MINUS}1.085,2")
        self.assertEqual(money_m(D("-1250000")), f"{MINUS}1,3")

    def test_small_negative_that_rounds_to_zero_has_no_sign(self) -> None:
        self.assertEqual(money_m(D("-40000")), "0,0")

    def test_accepts_ints_strings_and_floats(self) -> None:
        self.assertEqual(money_m(5775380000), "5.775,4")
        self.assertEqual(money_m("5775380000.00"), "5.775,4")
        self.assertEqual(money_m(1250000.0), "1,3")


class PercentAndIndexTests(SimpleTestCase):
    def test_pct_one_decimal_with_non_breaking_space(self) -> None:
        self.assertEqual(pct(D("76")), f"76,0{NBSP}%")
        self.assertEqual(pct(D("45.25")), f"45,3{NBSP}%")
        self.assertEqual(pct(D("45.249")), f"45,2{NBSP}%")
        self.assertEqual(pct(D("1234.5")), f"1.234,5{NBSP}%")
        self.assertEqual(pct(D("-3.5")), f"{MINUS}3,5{NBSP}%")

    def test_pct_blank_without_value_and_zero_written(self) -> None:
        self.assertEqual(pct(None), "")
        self.assertEqual(pct(0), f"0,0{NBSP}%")
        self.assertEqual(pct(D("-0.04")), f"0,0{NBSP}%")

    def test_index_two_decimals(self) -> None:
        self.assertEqual(index2(D("0.8")), "0,80")
        self.assertEqual(index2(D("0.845")), "0,85")
        self.assertEqual(index2(D("1.0449")), "1,04")
        self.assertEqual(index2(0), "0,00")
        self.assertEqual(index2(None), "")


class ExactValuesStayTests(SimpleTestCase):
    def test_money_keeps_cents_for_exports_and_documents(self) -> None:
        self.assertEqual(money(D("5775380000")), "$5.775.380.000,00")
        self.assertEqual(money(D("-0.5")), f"{MINUS}$0,50")


class TemplateUsageTests(SimpleTestCase):
    def render(self, source: str, **context: object) -> str:
        return Template("{% load money_tags %}" + source).render(Context(context))

    def test_filters_from_a_template(self) -> None:
        html = self.render(
            "{{ a|money_whole }}|{{ a|money_m }}|{{ b|pct }}|{{ c|index2 }}|{{ n|money_m }}",
            a=D("5775380000.40"),
            b=D("76"),
            c=D("0.8"),
            n=None,
        )
        self.assertEqual(html, f"$5.775.380.000|5.775,4|76,0{NBSP}%|0,80|")

    def test_scale_caption_partial(self) -> None:
        html = self.render(
            '<table>{% include "suno/_table_scale.html" with caption="Contratos" only %}</table>'
        )
        self.assertIn('<caption class="table-scale">', html)
        self.assertIn('<span class="sr-only">Contratos. </span>Cifras en millones de $', html)
        bare = self.render('<table>{% include "suno/_table_scale.html" only %}</table>')
        self.assertIn('<caption class="table-scale">Cifras en millones de $</caption>', bare)
