"""Cifras abreviadas para las tarjetas de resumen (`money_short`, D3 de las páginas de obra).

Sin BD. Los bordes: vacío, cero, negativos, los cambios de escala y el redondeo que sube de escala.
"""

from __future__ import annotations

from decimal import Decimal

from django.template import Context, Template
from django.test import SimpleTestCase

from suno.core.templatetags.money_tags import NBSP, money_short

D = Decimal


def short(value: object) -> str:
    """El resultado con espacios normales, para leer las aserciones."""
    return money_short(value).replace(NBSP, " ")


class MoneyShortTests(SimpleTestCase):
    def test_empty_like_money(self) -> None:
        self.assertEqual(money_short(None), "")
        self.assertEqual(money_short(""), "")

    def test_zero(self) -> None:
        self.assertEqual(short(D("0")), "$0")
        self.assertEqual(short(D("0.00")), "$0")
        self.assertEqual(short(0), "$0")

    def test_below_a_thousand_has_no_cents(self) -> None:
        self.assertEqual(short(D("950")), "$950")
        self.assertEqual(short(D("950.49")), "$950")
        self.assertEqual(short(D("950.50")), "$951")
        self.assertEqual(short(D("1")), "$1")
        self.assertEqual(short(D("0.4")), "$0")

    def test_thousands(self) -> None:
        self.assertEqual(short(D("1000")), "$1 mil")
        self.assertEqual(short(D("950000")), "$950 mil")
        self.assertEqual(short(D("950499.99")), "$950 mil")
        self.assertEqual(short(D("950500")), "$951 mil")

    def test_millions_below_100_keep_one_decimal(self) -> None:
        self.assertEqual(short(D("1000000")), "$1 M")
        self.assertEqual(short(D("5775000")), "$5,8 M")
        self.assertEqual(short(D("85400000")), "$85,4 M")
        self.assertEqual(short(D("99960000")), "$100 M")

    def test_large_amounts_stay_in_whole_millions(self) -> None:
        self.assertEqual(short(D("100000000")), "$100 M")
        self.assertEqual(short(D("999400000")), "$999 M")
        self.assertEqual(short(D("1000000000")), "$1.000 M")
        self.assertEqual(short(D("5775380000")), "$5.775 M")
        self.assertEqual(short(D("1234500000000")), "$1.234.500 M")

    def test_rounding_up_moves_to_the_next_scale(self) -> None:
        self.assertEqual(short(D("999.5")), "$1 mil")
        self.assertEqual(short(D("999500")), "$1 M")
        self.assertEqual(short(D("999499999")), "$999 M")

    def test_negatives_use_the_typographic_minus_before_the_symbol(self) -> None:
        self.assertEqual(short(D("-1085755833")), "−$1.086 M")
        self.assertEqual(short(D("-1085000")), "−$1,1 M")
        self.assertEqual(short(D("-950000")), "−$950 mil")
        self.assertEqual(short(D("-950")), "−$950")
        self.assertTrue(money_short(D("-1")).startswith("\u2212$"))

    def test_negative_that_rounds_to_zero_has_no_sign(self) -> None:
        self.assertEqual(short(D("-0.4")), "$0")

    def test_accepts_ints_and_strings(self) -> None:
        self.assertEqual(short(1_200_000_000), "$1.200 M")
        self.assertEqual(short("950000"), "$950 mil")

    def test_suffix_does_not_break_across_lines(self) -> None:
        self.assertEqual(money_short(D("5775380000")), f"$5.775{NBSP}M")
        self.assertEqual(money_short(D("5000000")), f"$5{NBSP}M")
        self.assertNotIn(" ", money_short(D("950000")))

    def test_usable_from_a_template(self) -> None:
        template = Template("{% load money_tags %}{{ v|money_short }}")
        rendered = template.render(Context({"v": D("-1085000000")}))
        self.assertEqual(rendered.replace(NBSP, " "), "−$1.085 M")
