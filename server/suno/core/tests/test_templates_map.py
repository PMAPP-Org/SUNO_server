"""Toda plantilla con datos para el mapa (`platform-map-data`) dibuja con `gis-map.js` (#257).

`web.js` solo dibuja los puntos en un `[data-platform-map]` y necesita `window.SunoMap`
(`gis-map.js`, que se carga antes). Inventario se escribió con el marcado del mapa anterior
(`data-map-markers`) y, al cambiar `web.js` en #247, su mapa quedó vacío sin que ninguna
prueba lo notara.
"""

from __future__ import annotations

from pathlib import Path

from django.test import SimpleTestCase

TEMPLATES = Path(__file__).resolve().parents[1] / "templates"


class MapTemplateTests(SimpleTestCase):
    def test_templates_with_map_data_load_the_gis_map(self) -> None:
        pages = [
            p for p in TEMPLATES.rglob("*.html") if "platform-map-data" in p.read_text("utf-8")
        ]
        self.assertTrue(pages, "ninguna plantilla con datos del mapa")
        for page in pages:
            text = page.read_text("utf-8")
            name = page.relative_to(TEMPLATES).as_posix()
            with self.subTest(template=name):
                self.assertTrue("data-platform-map" in text, f"{name}: falta [data-platform-map]")
                self.assertTrue("suno/js/gis-map.js" in text, f"{name}: no carga gis-map.js")
                self.assertTrue(
                    text.index("suno/js/gis-map.js") < text.index("suno/js/web.js"),
                    f"{name}: gis-map.js debe ir antes que web.js",
                )
                self.assertFalse("data-map-markers" in text, f"{name}: marcado del mapa anterior")
