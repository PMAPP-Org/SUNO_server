"""Tarjetas de resumen, franja de avisos y marca «⚠» (D3 y D4 niveles 1 y 2, ADR-0061)."""

from __future__ import annotations

from decimal import Decimal

from django.template.loader import render_to_string
from django.test import SimpleTestCase

from suno.core.notices import IMPORTANT, INFO, WARNING, Notice, ordered
from suno.core.summary import Card, index_card, money_card, pct_text

NBSP = "\u00a0"


class CardTests(SimpleTestCase):
    def test_money_card_is_short_with_the_full_value_in_the_title(self) -> None:
        card = money_card("BAC", Decimal("5812345.67"))
        self.assertEqual(card.value, f"$5,8{NBSP}M")
        self.assertEqual(card.title, "$5.812.345,67")
        self.assertEqual(money_card("BAC", None).value, "—")
        self.assertEqual(money_card("BAC", None).title, "")

    def test_index_card_flags_only_in_red(self) -> None:
        red = index_card("SPI", Decimal("0.22"), "red", "Atrasado", flag="bajo")
        self.assertEqual((red.value, red.tone, red.flag), ("0,22", "red", "bajo"))
        amber = index_card("SPI", Decimal("0.90"), "amber", "En riesgo", flag="bajo")
        self.assertEqual(amber.flag, "")
        self.assertEqual(index_card("SPI", None, "none", "Sin datos", flag="x").value, "—")

    def test_pct_text(self) -> None:
        self.assertEqual(pct_text(Decimal("16.7")), f"16,7{NBSP}%")
        self.assertEqual(pct_text(None), "—")

    def test_partial_renders_value_title_tone_and_flag(self) -> None:
        html = render_to_string(
            "suno/_summary_cards.html",
            {
                "cards": [
                    money_card("BAC vigente", Decimal("5400000")),
                    Card("SPI", "0,22", tone="red", tone_label="Atrasado", flag="SPI bajo"),
                    Card("% ganado", "16,7 %"),
                ]
            },
        )
        self.assertIn('class="metrics-strip summary-cards summary-n3"', html)
        self.assertIn(f'<strong title="$5.400.000,00">$5,4{NBSP}M', html)
        self.assertIn('class="summary-tone summary-red"', html)
        self.assertIn('<b class="bg-label ctl-red">Atrasado</b>', html)
        self.assertIn('<span class="flag" title="SPI bajo">', html)
        self.assertIn('<span class="sr-only">Aviso: SPI bajo</span>', html)
        self.assertEqual(render_to_string("suno/_summary_cards.html", {"cards": []}).strip(), "")


class NoticeTests(SimpleTestCase):
    def test_ordered_by_level_and_stable_inside_a_level(self) -> None:
        notices = [
            Notice("nota", INFO),
            Notice("b", WARNING),
            Notice("grave", IMPORTANT),
            Notice("a", WARNING),
        ]
        self.assertEqual([n.text for n in ordered(notices)], ["grave", "b", "a", "nota"])

    def test_unknown_level_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Notice("x", "urgentísimo")

    def test_strip_is_folded_with_the_count_and_links(self) -> None:
        one = render_to_string("suno/_notices.html", {"notices": [Notice("Solo uno", INFO)]})
        self.assertIn('<details class="notices">', one)
        self.assertIn('<span aria-hidden="true">⚠</span> 1 aviso · Ver', one)
        self.assertNotIn(" open", one)
        html = render_to_string(
            "suno/_notices.html",
            {
                "notices": ordered(
                    [
                        Notice("Revisar esto", WARNING, items=("uno", "dos")),
                        Notice("Vencido", IMPORTANT, url="/plataforma/x/"),
                    ]
                )
            },
        )
        self.assertIn("2 avisos · Ver", html)
        self.assertLess(html.index("Vencido"), html.index("Revisar esto"))
        self.assertIn('<span class="notice-level">Importante</span>', html)
        self.assertIn('<a href="/plataforma/x/">Vencido</a>', html)
        self.assertIn("<summary>Revisar esto</summary><ul><li>uno</li><li>dos</li></ul>", html)
        self.assertEqual(render_to_string("suno/_notices.html", {"notices": []}).strip(), "")
