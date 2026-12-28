"""Comprobaciones comunes del selector global de proyecto en cada módulo (ADR-0056).

`SelectorContract` es un mixin para `TestCase`. La clase que lo usa define en `setUp`:

- `self.user` (con acceso a los dos proyectos), `self.alpha` y `self.beta` (dos proyectos de la
  organización) y `self.foreign` (un proyecto de otra organización);
- `self.url`, la página del módulo;
- `self.alpha_marks` y `self.beta_marks`: textos únicos que solo aparecen con datos de cada
  proyecto (nunca el nombre del proyecto, que el selector lista siempre).

y hereda las cinco comprobaciones de la especificación por módulo.
"""

from __future__ import annotations

import re
from typing import Any

from suno.core.project_scope import SESSION_KEY


class SelectorContract:
    url: str
    alpha_marks: tuple[str, ...]
    beta_marks: tuple[str, ...]
    #: Datos de la organización que se ven igual con cualquier proyecto elegido.
    org_marks: tuple[str, ...] = ()

    def page(self, **query: str) -> Any:
        self.client.force_login(self.user)  # type: ignore[attr-defined]
        response = self.client.get(self.url, query)  # type: ignore[attr-defined]
        self.assertEqual(response.status_code, 200)  # type: ignore[attr-defined]
        return response

    def assert_marks(self, response: Any, shown: tuple[str, ...], hidden: tuple[str, ...]) -> None:
        for mark in shown:
            self.assertContains(response, mark)  # type: ignore[attr-defined]
        for mark in hidden:
            self.assertNotContains(response, mark)  # type: ignore[attr-defined]

    def test_selector_all_shows_every_project(self) -> None:
        self.assert_marks(self.page(), self.alpha_marks + self.beta_marks + self.org_marks, ())

    def test_selector_project_hides_the_other_project(self) -> None:
        response = self.page(proyecto=str(self.alpha.pk))  # type: ignore[attr-defined]
        self.assert_marks(response, self.alpha_marks + self.org_marks, self.beta_marks)
        response = self.page(proyecto=str(self.beta.pk))  # type: ignore[attr-defined]
        self.assert_marks(response, self.beta_marks + self.org_marks, self.alpha_marks)
        # La sesión lo recuerda sin el parámetro.
        self.assert_marks(self.page(), self.beta_marks, self.alpha_marks)

    def test_selector_foreign_project_falls_back_to_all(self) -> None:
        response = self.page(proyecto=str(self.foreign.pk))  # type: ignore[attr-defined]
        self.assert_marks(response, self.alpha_marks + self.beta_marks, ())
        self.assertNotContains(response, self.foreign.name)  # type: ignore[attr-defined]

    def test_selector_stale_session_falls_back_to_all(self) -> None:
        self.client.force_login(self.user)  # type: ignore[attr-defined]
        session = self.client.session  # type: ignore[attr-defined]
        session[SESSION_KEY] = str(self.foreign.pk)  # type: ignore[attr-defined]
        session.save()
        self.assert_marks(self.page(), self.alpha_marks + self.beta_marks, ())
        self.assertNotIn(SESSION_KEY, self.client.session)  # type: ignore[attr-defined]


_TOPBAR = re.compile(r'<header class="workspace-topbar">.*?</header>', re.S)


def without_topbar(response: Any) -> str:
    """El HTML sin la barra superior. El selector lista por nombre todos los proyectos que la
    persona puede elegir (por ejemplo, quien tiene Proyectos en toda la organización), así que
    una prueba de que un módulo no muestra una obra debe mirar el contenido, no la barra."""
    return _TOPBAR.sub("", response.content.decode())
