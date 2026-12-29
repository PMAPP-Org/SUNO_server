"""Usuarios y accesos por proyecto: roles propios de cada proyecto y cuentas sin incorporar."""

from __future__ import annotations

import unittest

from django.core.exceptions import ValidationError
from django.test import TestCase

from suno.authn.tests.factories import login, make_org, make_user
from suno.core.access import AccessScope, Capability, Section, SectionRole
from suno.core.access_services import set_project_roles, set_section_grant
from suno.core.context import Principal, RequestContext, resolve_request_context
from suno.core.models import AppUser, AuditEvent, Membership, Project, Role, SectionGrant
from suno.core.policies import can_add_correspondence_contacts, can_manage_organization
from suno.core.tests.dbsupport import (
    SKIP_REASON,
    setup_test_database,
    teardown_test_database,
)

setUpModule = setup_test_database
tearDownModule = teardown_test_database

skip_without_db = unittest.skipUnless(SKIP_REASON is None, SKIP_REASON or "")

URL = "/plataforma/accesos/"


@skip_without_db
class ProjectAccessTests(TestCase):
    def setUp(self) -> None:
        self.org = make_org("Constructora Norte")
        self.admin = make_user(self.org, username="admin", role=Role.ADMIN)
        self.agent = make_user(self.org, username="operador", role=Role.FIELD_AGENT)
        self.north = Project.objects.create(org=self.org, name="Norte", created_by=self.admin)
        self.south = Project.objects.create(org=self.org, name="Sur", created_by=self.admin)
        self.client.force_login(self.admin)

    def ctx(self, user: AppUser) -> RequestContext:
        return resolve_request_context(Principal(user_id=user.pk, org_id=self.org.pk))

    def assign(self, project: Project, **roles: str) -> bool:
        return set_project_roles(
            self.ctx(self.admin), user_id=self.agent.pk, project_id=project.pk, roles=roles
        )

    def post(self, user: AppUser, project: Project, **roles: str):
        return self.client.post(
            URL,
            {
                "action": "project_roles",
                "user_id": str(user.pk),
                "project_id": str(project.pk),
                **{f"role_{section}": role for section, role in roles.items()},
            },
            follow=True,
        )

    def test_first_page_lists_projects_and_every_member(self) -> None:
        response = self.client.get(URL)
        for text in ("Norte", "Sur", "operador", "admin", "Por usuario"):
            self.assertContains(response, text)

    def test_saved_roles_are_shown_and_effective_only_in_that_project(self) -> None:
        response = self.post(self.agent, self.north, COSTS="REVIEWER", PROJECTS="VIEWER")
        self.assertContains(response, "Accesos del proyecto guardados")
        self.assertContains(
            response, '<option value="REVIEWER" selected>Revisor</option>', html=True
        )
        ctx = self.ctx(self.agent)
        self.assertTrue(ctx.has_capability(Section.COSTS, Capability.APPROVE, self.north.pk))
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.READ, self.south.pk))
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.READ))
        self.assertTrue(AuditEvent.objects.filter(action="access.granted").exists())

    def test_each_project_keeps_its_own_role(self) -> None:
        self.assign(self.north, COSTS="MANAGER")
        self.assign(self.south, COSTS="VIEWER")
        ctx = self.ctx(self.agent)
        self.assertTrue(ctx.has_capability(Section.COSTS, Capability.APPROVE, self.north.pk))
        self.assertTrue(ctx.has_capability(Section.COSTS, Capability.READ, self.south.pk))
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.APPROVE, self.south.pk))

        self.assign(self.north, COSTS="")
        ctx = self.ctx(self.agent)
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.READ, self.north.pk))
        self.assertTrue(ctx.has_capability(Section.COSTS, Capability.READ, self.south.pk))
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.APPROVE, self.south.pk))

    def test_section_wide_permission_uses_roles_really_held(self) -> None:
        self.assign(self.north, CORRESPONDENCE="MANAGER")
        self.assign(self.south, CORRESPONDENCE="VIEWER")
        self.assertTrue(can_add_correspondence_contacts(self.ctx(self.agent), self.org.pk))
        self.assign(self.north, CORRESPONDENCE="")
        self.assertFalse(can_add_correspondence_contacts(self.ctx(self.agent), self.org.pk))

    def test_app_profile_reports_only_what_holds_in_every_project(self) -> None:
        self.assign(self.north, COSTS="MANAGER")
        self.assign(self.south, COSTS="VIEWER")
        token = login(self.client, username="operador").json()["tokens"]["access_token"]
        body = self.client.get("/v1/auth/access", HTTP_AUTHORIZATION=f"Bearer {token}").json()
        costs = next(item for item in body["sections"] if item["section"] == "COSTS")
        self.assertEqual(costs["capabilities"], ["export", "read"])

    def test_removing_the_last_project_revokes_the_section(self) -> None:
        self.assign(self.north, COSTS="MANAGER")
        self.assign(self.north, COSTS="", PROJECTS="")
        self.assertFalse(SectionGrant.objects.get(user=self.agent, section=Section.COSTS).active)
        # Proyectos sigue activo y vacío: una tarea asignada debe poder abrirlo.
        projects = SectionGrant.objects.get(user=self.agent, section=Section.PROJECTS)
        self.assertTrue(projects.active)
        self.assertEqual(projects.project_scopes.count(), 0)

    def test_revoked_projects_do_not_come_back(self) -> None:
        set_section_grant(
            self.ctx(self.admin),
            user_id=self.agent.pk,
            section=Section.COSTS,
            role=SectionRole.MANAGER,
            scope=AccessScope.PROJECTS,
            project_ids=[self.north.pk],
        )
        self.client.post(
            URL, {"action": "revoke", "user_id": str(self.agent.pk), "section": Section.COSTS}
        )
        self.assign(self.south, COSTS="VIEWER")
        ctx = self.ctx(self.agent)
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.READ, self.north.pk))

    def test_costs_also_opens_the_project(self) -> None:
        response = self.post(self.agent, self.north, COSTS="VIEWER", PROJECTS="")
        self.assertContains(response, "También se le dio Consulta en Proyectos")
        self.client.force_login(self.agent)
        self.assertContains(self.client.get("/plataforma/proyectos/"), "Norte")

    def test_equipment_keeps_a_single_role_and_saves_nothing_on_error(self) -> None:
        self.assign(self.north, EQUIPMENT="EQUIPMENT_OPERATOR")
        response = self.post(self.agent, self.south, COSTS="VIEWER", EQUIPMENT="MANAGER")
        self.assertContains(response, "el rol es el mismo en todos sus proyectos")
        self.assertFalse(SectionGrant.objects.filter(user=self.agent, section="COSTS").exists())

    def test_organization_wide_access_is_not_narrowed(self) -> None:
        other = make_user(self.org, username="jefe", role=Role.ADMIN)
        response = self.post(other, self.north, COSTS="VIEWER")
        self.assertContains(response, "ya tiene acceso a toda la organización")
        grant = SectionGrant.objects.get(user=other, section=Section.COSTS)
        self.assertEqual((grant.role, grant.scope), ("MANAGER", "organization"))

    def test_saving_the_user_card_keeps_project_roles(self) -> None:
        self.assign(self.north, COSTS="MANAGER")
        self.assign(self.south, COSTS="VIEWER")
        set_section_grant(
            self.ctx(self.admin),
            user_id=self.agent.pk,
            section=Section.COSTS,
            role=SectionRole.MANAGER,
            scope=AccessScope.PROJECTS,
            project_ids=[self.north.pk, self.south.pk],
        )
        ctx = self.ctx(self.agent)
        self.assertFalse(ctx.has_capability(Section.COSTS, Capability.APPROVE, self.south.pk))
        self.assertContains(
            self.client.get(f"{URL}?usuario={self.agent.pk}"), "El rol varía según el proyecto"
        )

    def project_admin(self) -> AppUser:
        self.assign(self.north, USERS_ACCESS="ACCESS_ADMIN")
        self.client.force_login(self.agent)
        return self.agent

    def test_superuser_edits_own_access(self) -> None:
        root = make_user(self.org, username="raiz", role=Role.VIEWER)
        AppUser.objects.filter(pk=root.pk).update(is_superuser=True)
        self.client.force_login(root)
        self.assertContains(self.client.get("/plataforma/"), 'href="/plataforma/configuracion/"')
        self.assertContains(
            self.client.get("/plataforma/configuracion/"), 'href="/plataforma/accesos/"'
        )
        self.assertNotContains(self.client.get(f"{URL}?usuario={root.pk}"), "tu propia cuenta")
        self.assertNotContains(self.client.get(URL), "Debe cambiarla otro administrador")
        self.client.post(
            URL,
            {
                "action": "set",
                "user_id": str(root.pk),
                "section": Section.COSTS,
                "role": SectionRole.MANAGER,
                "scope": AccessScope.ORGANIZATION,
            },
        )
        self.assertTrue(self.ctx(root).has_capability(Section.COSTS, Capability.APPROVE))
        self.assertContains(self.post(root, self.north, LABOR="VIEWER"), "guardados")

    def test_page_is_hidden_from_who_administers_nothing(self) -> None:
        self.client.force_login(self.agent)
        self.assertNotContains(self.client.get("/plataforma/"), 'href="/plataforma/accesos/"')
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_project_admin_sees_and_edits_only_assigned_projects(self) -> None:
        other = make_user(self.org, username="peon", role=Role.FIELD_AGENT)
        make_user(self.org, username="suelto", with_membership=False)
        self.project_admin()
        # Usuarios y accesos va dentro de ⚙ Configuración (ADR-0058).
        self.assertContains(self.client.get("/plataforma/"), 'href="/plataforma/configuracion/"')
        self.assertContains(
            self.client.get("/plataforma/configuracion/"), 'href="/plataforma/accesos/"'
        )
        page = self.client.get(URL)
        self.assertContains(page, "Norte")
        for hidden in ("Sur", "Por usuario", "suelto", "role_USERS_ACCESS"):
            self.assertNotContains(page, hidden)
        # Un proyecto que no administra no da 404 (es el parámetro del selector, ADR-0056):
        # abre uno suyo y no muestra nada del ajeno.
        page = self.client.get(f"{URL}?proyecto={self.south.pk}")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["selected"], self.north)
        self.assertNotContains(page, "Sur")
        self.assertContains(self.post(other, self.north, COSTS="VIEWER"), "guardados")
        self.assertTrue(
            self.ctx(other).has_capability(Section.COSTS, Capability.READ, self.north.pk)
        )
        self.assertEqual(self.post(other, self.south, COSTS="VIEWER").status_code, 404)

    def test_project_admin_cannot_escalate(self) -> None:
        other = make_user(self.org, username="peon", role=Role.FIELD_AGENT)
        loose = make_user(self.org, username="suelto", with_membership=False)
        agent = self.project_admin()
        self.assertContains(
            self.post(agent, self.north, COSTS="MANAGER"), "No puedes modificar tus propios accesos"
        )
        self.assertEqual(self.post(other, self.north, USERS_ACCESS="ACCESS_ADMIN").status_code, 403)
        self.assertEqual(self.client.get(f"{URL}?usuario={other.pk}").status_code, 403)
        self.assertEqual(self.client.get(f"{URL}?vista=usuarios").status_code, 403)
        for action in (
            {"action": "add_member", "user_id": str(loose.pk), "role": "ADMIN"},
            {
                "action": "set",
                "user_id": str(other.pk),
                "section": "COSTS",
                "role": "MANAGER",
                "scope": "organization",
            },
            {"action": "revoke", "user_id": str(other.pk), "section": "PROJECTS"},
        ):
            self.assertEqual(self.client.post(URL, action).status_code, 403)
        self.assertFalse(can_manage_organization(self.ctx(agent), self.org.pk))

    def test_last_organization_admin_cannot_be_narrowed_to_projects(self) -> None:
        root = make_user(self.org, username="raiz", role=Role.VIEWER)
        AppUser.objects.filter(pk=root.pk).update(is_superuser=True)
        with self.assertRaisesMessage(ValidationError, "Debe permanecer al menos un"):
            set_section_grant(
                self.ctx(root),
                user_id=self.admin.pk,
                section=Section.USERS_ACCESS,
                role=SectionRole.ACCESS_ADMIN,
                scope=AccessScope.PROJECTS,
                project_ids=[self.north.pk],
            )

    def test_own_access_is_read_only_and_explained(self) -> None:
        self.assertContains(self.client.get(f"{URL}?usuario={self.admin.pk}"), "tu propia cuenta")
        response = self.post(self.admin, self.north, COSTS="VIEWER")
        self.assertContains(response, "No puedes modificar tus propios accesos")

    def test_other_organization_is_invisible(self) -> None:
        other = make_org("Otra")
        outsider = make_user(other, username="externo", with_membership=False)
        foreign = Project.objects.create(org=other, name="Ajeno", created_by=outsider)
        page = self.client.get(URL)
        self.assertNotContains(page, "externo")
        self.assertNotContains(page, "Ajeno")
        # Sin 404 (es el parámetro del selector, ADR-0056) y sin nada de la otra organización.
        page = self.client.get(f"{URL}?proyecto={foreign.pk}")
        self.assertEqual(page.status_code, 200)
        self.assertNotEqual(page.context["selected"], foreign)
        self.assertNotContains(page, "Ajeno")
        self.assertEqual(self.post(self.agent, foreign, COSTS="VIEWER").status_code, 404)
        response = self.client.post(
            URL, {"action": "add_member", "user_id": str(outsider.pk), "role": "VIEWER"}
        )
        self.assertEqual(response.status_code, 404)

    def test_account_without_membership_is_listed_and_joined(self) -> None:
        loose = make_user(self.org, username="suelto", with_membership=False)
        make_user(self.org, username="cuenta-retirada", with_membership=False, is_active=False)
        page = self.client.get(URL)
        self.assertContains(page, "Cuentas sin incorporar")
        self.assertContains(page, "suelto")
        self.assertNotContains(page, "cuenta-retirada")
        self.assertNotEqual(login(self.client, username="suelto").status_code, 200)

        self.client.post(
            URL, {"action": "add_member", "user_id": str(loose.pk), "role": "FIELD_AGENT"}
        )
        self.assertEqual(Membership.objects.get(user=loose).role, Role.FIELD_AGENT)
        self.assertTrue(AuditEvent.objects.filter(action="access.member_added").exists())
        self.assertEqual(login(self.client, username="suelto").status_code, 200)
        self.assertNotContains(self.client.get(URL), "Cuentas sin incorporar")

    def test_owner_profile_cannot_be_granted_here(self) -> None:
        loose = make_user(self.org, username="suelto", with_membership=False)
        response = self.client.post(
            URL, {"action": "add_member", "user_id": str(loose.pk), "role": "OWNER"}, follow=True
        )
        self.assertContains(response, "El perfil no es válido")
        self.assertFalse(Membership.objects.filter(user=loose).exists())

    def test_unknown_role_is_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            self.assign(self.north, COSTS="ACCESS_ADMIN")

    def test_non_admin_cannot_assign(self) -> None:
        self.client.force_login(self.agent)
        self.assertEqual(self.post(self.agent, self.north, COSTS="MANAGER").status_code, 403)
