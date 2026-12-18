"""El regreso de Microsoft en Caddy (correspondencia C3, ADR-0046).

La dirección de regreso trae el código de autorización y el `state`. Caddy no los escribe en su
log y respeta el `Referrer-Policy: no-referrer` que pone Django en esa respuesta.
"""

import pathlib
import re
import unittest

_CADDYFILE = pathlib.Path(__file__).resolve().parents[2] / "Caddyfile"


class CaddyMicrosoftReturnTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = _CADDYFILE.read_text(encoding="utf-8")

    def test_the_log_drops_the_code_and_the_state(self) -> None:
        block = re.search(r"request>uri query \{(.*?)\}", self.text, re.S)
        self.assertIsNotNone(block)
        for name in ("code", "state"):
            self.assertRegex(block.group(1), rf"(?m)^\s*(replace|delete) {name}\b")

    def test_referrer_policy_is_only_a_default(self) -> None:
        values = re.findall(r"(?m)^\s*(\S*)Referrer-Policy\b", self.text)
        self.assertEqual(values, ["?"])


if __name__ == "__main__":
    unittest.main()
