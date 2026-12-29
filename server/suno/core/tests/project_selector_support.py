"""Comprobaciones comunes del selector global de proyecto en cada módulo (ADR-0056).

`SelectorContract` es un mixin para `TestCase`. La clase que lo usa define en `setUp`:

- `self.user` (con acceso a los dos proyectos), `self.alpha` y `self.beta` (dos proyectos de la
  organización) y `self.foreign` (un proyecto de otra organización);
- `self.url`, la página del módulo;
- `self.alpha_marks` y `self.beta_marks`: textos únicos que solo aparecen con datos de cada
  proyecto (nunca el nombre del proyecto, que el selector lista siempre);
- opcional, `self.narrow_user` (`make_narrow_user`): el módulo solo en A y B elegible por otra
  sección. Con él corren dos casos más: elegir B no muestra nada de B, y un proyecto de la misma
  organización sin acceso guardado en la sesión vuelve a «Todos».
"""

from __future__ import annotations

import re
from typing import Any

from suno.authn.tests.factories import make_user
from suno.core.access_services import set_project_roles
from suno.core.context import Principal, resolve_request_context
from suno.core.models import AppUser, Project, Role
from suno.core.project_scope import SESSION_KEY


def make_narrow_user(
    admin: AppUser,
    alpha: Project,
    beta: Project,
    *,
    module: dict[str, str],
    other: dict[str, str],
    username: str = "selector-estrecho",
) -> AppUser:
    """Agente de campo con los roles `module` solo en `alpha` y `other` (otra sección) solo en
    `beta`: elige B en el selector, pero el módulo no le deja ver nada de B (ADR-0047)."""
    user = make_user(admin.org, username=username, role=Role.FIELD_AGENT)
    ctx = resolve_request_context(Principal(user_id=admin.pk, org_id=admin.org_id))
    set_project_roles(ctx, user_id=user.pk, project_id=alpha.pk, roles=module)
    set_project_roles(ctx, user_id=user.pk, project_id=beta.pk, roles=other)
    return user


class SelectorContract:
    url: str
    alpha_marks: tuple[str, ...]
    beta_marks: tuple[str, ...]
    #: Datos de la organización que se ven igual con cualquier proyecto elegido.
    org_marks: tuple[str, ...] = ()
    narrow_user: AppUser | None = None

    def page(self, user: AppUser | None = None, **query: str) -> Any:
        self.client.force_login(user or self.user)  # type: ignore[attr-defined]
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

    def test_selector_never_widens_a_narrow_user(self) -> None:
        narrow = self.narrow_user
        if narrow is None:
            self.skipTest("El módulo no declara a nadie con acceso solo en A.")  # type: ignore[attr-defined]
            return
        beta = str(self.beta.pk)  # type: ignore[attr-defined]
        response = self.page(narrow, proyecto=beta)
        # B es elegible (otra sección) y queda elegido, pero el módulo no muestra nada de B.
        self.assertEqual(self.client.session.get(SESSION_KEY), beta)  # type: ignore[attr-defined]
        self.assert_marks(response, (), self.beta_marks)
        self.assert_marks(self.page(narrow), (), self.beta_marks)

    def test_selector_session_project_of_the_org_without_access(self) -> None:
        narrow = self.narrow_user
        if narrow is None:
            self.skipTest("El módulo no declara a nadie con acceso solo en A.")  # type: ignore[attr-defined]
            return
        hidden = Project.objects.create(
            org_id=self.alpha.org_id,  # type: ignore[attr-defined]
            name="Obra Vedada Selector",
            created_by=self.user,  # type: ignore[attr-defined]
        )
        self.client.force_login(narrow)  # type: ignore[attr-defined]
        session = self.client.session  # type: ignore[attr-defined]
        session[SESSION_KEY] = str(hidden.pk)
        session.save()
        response = self.page(narrow)
        self.assertNotContains(response, "Obra Vedada Selector")  # type: ignore[attr-defined]
        self.assertNotIn(SESSION_KEY, self.client.session)  # type: ignore[attr-defined]
        self.assert_marks(response, (), self.beta_marks)


_TOPBAR = re.compile(r'<header class="workspace-topbar">.*?</header>', re.S)


def without_topbar(response: Any) -> str:
    """El HTML sin la barra superior. El selector lista por nombre todos los proyectos que la
    persona puede elegir (por ejemplo, quien tiene Proyectos en toda la organización), así que
    una prueba de que un módulo no muestra una obra debe mirar el contenido, no la barra."""
    return _TOPBAR.sub("", response.content.decode())
