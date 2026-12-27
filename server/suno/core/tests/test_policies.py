"""Tests de las funciones de política (Paso 6, ADR-013).

Todo el archivo es `SimpleTestCase`: las políticas son **puras** (sin I/O),
así que no necesitan base de datos — y como `SimpleTestCase` prohíbe tocar la
BD, cualquier query que se colase en una política haría fallar estos tests.
Esa prohibición es parte de lo que se está verificando.

Los recursos son instancias **reales** de los modelos, sin guardar: la política
solo lee `org_id`/`owner_id`, así que un `Record(...)` en memoria es un recurso
tan real como uno persistido, y evita montar una BD para probar aritmética de
conjuntos.

Hallazgo cubierto de forma explícita: **H-16** (org-membership disclosure).
`can_read_members` de QFieldCloud hacía `return True` sin comprobar membresía;
aquí se prueba que devuelve `False` para un no-miembro, y además
`NoRoleGrantsNothingTests` lo generaliza a **todas** las políticas del módulo.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from django.test import SimpleTestCase
from ninja.errors import HttpError

from suno.core import policies
from suno.core.access import AccessScope, Section, SectionRole
from suno.core.access_services import LEGACY_GRANTS
from suno.core.context import RequestContext, SectionAccess
from suno.core.models import (
    Communication,
    Contract,
    CostEntry,
    Deliverable,
    Device,
    FormTemplate,
    Job,
    Project,
    Record,
    Role,
    Timesheet,
)
from suno.core.policies import (
    can_manage_device,
    can_publish_form_template,
    can_read_job_output,
    can_read_members,
    can_read_record,
    can_write_record,
    check_manage_device,
    check_read_job_output,
    check_read_members,
    check_read_record,
    check_write_record,
    user_has_organization_roles,
)

ORG = uuid.uuid4()
OTHER_ORG = uuid.uuid4()
USER = uuid.uuid4()
OTHER_USER = uuid.uuid4()


def ctx(*roles: object, org_id: uuid.UUID = ORG, user_id: uuid.UUID = USER) -> RequestContext:
    section_access = tuple(
        SectionAccess(section=section, role=section_role, scope=scope)
        for role in roles
        for section, section_role, scope in LEGACY_GRANTS.get(str(role), ())
    )
    return RequestContext(
        user_id=user_id,
        org_id=org_id,
        roles=frozenset(roles),
        section_access=section_access,
    )


def record(org_id: uuid.UUID = ORG) -> Record:
    return Record(id=uuid.uuid4(), org_id=org_id)


def device(org_id: uuid.UUID = ORG, owner_id: uuid.UUID = USER) -> Device:
    return Device(id=uuid.uuid4(), org_id=org_id, owner_id=owner_id)


def form_template(org_id: uuid.UUID = ORG) -> FormTemplate:
    return FormTemplate(id=uuid.uuid4(), org_id=org_id)


def job(org_id: uuid.UUID = ORG) -> Job:
    return Job(id=uuid.uuid4(), org_id=org_id, type="export_records_csv")


def project(org_id: uuid.UUID = ORG) -> Project:
    return Project(org_id=org_id)


def cost_entry(org_id: uuid.UUID = ORG, created_by_id: uuid.UUID = USER) -> CostEntry:
    return CostEntry(org_id=org_id, project_id=uuid.uuid4(), created_by_id=created_by_id)


def timesheet(org_id: uuid.UUID = ORG, created_by_id: uuid.UUID = USER) -> Timesheet:
    return Timesheet(org_id=org_id, project_id=uuid.uuid4(), created_by_id=created_by_id)


# --- La primitiva -----------------------------------------------------------


class UserHasOrganizationRolesTests(SimpleTestCase):
    """`user_has_organization_roles` es la única puerta: org **y** rol."""

    def test_true_for_a_member_with_the_role(self) -> None:
        self.assertTrue(user_has_organization_roles(ctx(Role.ADMIN), ORG, {Role.ADMIN}))

    def test_false_for_the_right_role_in_the_wrong_organization(self) -> None:
        self.assertFalse(user_has_organization_roles(ctx(Role.OWNER), OTHER_ORG, {Role.OWNER}))

    def test_false_for_a_member_without_the_role(self) -> None:
        self.assertFalse(user_has_organization_roles(ctx(Role.VIEWER), ORG, {Role.ADMIN}))

    def test_false_without_memberships(self) -> None:
        self.assertFalse(user_has_organization_roles(ctx(), ORG, set(Role.values)))


# --- H-16: membresías -------------------------------------------------------


class CanReadMembersTests(SimpleTestCase):
    """Regresión explícita del hallazgo **H-16** (RD-11)."""

    def test_false_for_a_user_who_is_not_a_member(self) -> None:
        """El bug original: `return True` sin comprobar nada."""
        self.assertFalse(can_read_members(ctx(), ORG))

    def test_false_for_a_member_of_another_organization(self) -> None:
        """Enumerar los miembros de la org ajena era el exploit descrito."""
        self.assertFalse(can_read_members(ctx(Role.OWNER, org_id=OTHER_ORG), ORG))

    def test_true_for_a_member(self) -> None:
        for role in Role.values:
            with self.subTest(role=role):
                self.assertTrue(can_read_members(ctx(role), ORG))

    def test_check_raises_404_for_a_non_member(self) -> None:
        """RD-11: denegación por inexistencia, no por prohibición."""
        with self.assertRaises(HttpError) as raised:
            check_read_members(ctx(), ORG)
        self.assertEqual(raised.exception.status_code, 404)

    def test_check_passes_for_a_member(self) -> None:
        check_read_members(ctx(Role.VIEWER), ORG)  # no debe lanzar


# --- Registros ----------------------------------------------------------------


class CanReadRecordTests(SimpleTestCase):
    def test_true_for_any_member_role(self) -> None:
        for role in Role.values:
            with self.subTest(role=role):
                self.assertTrue(can_read_record(ctx(role), record()))

    def test_false_without_memberships(self) -> None:
        self.assertFalse(can_read_record(ctx(), record()))

    def test_false_for_a_record_of_another_organization(self) -> None:
        self.assertFalse(can_read_record(ctx(Role.OWNER), record(org_id=OTHER_ORG)))

    def test_check_passes_for_a_viewer(self) -> None:
        check_read_record(ctx(Role.VIEWER), record())  # no debe lanzar

    def test_check_raises_404_across_organizations(self) -> None:
        with self.assertRaises(HttpError) as raised:
            check_read_record(ctx(Role.OWNER), record(org_id=OTHER_ORG))
        self.assertEqual(raised.exception.status_code, 404)

    def test_check_raises_404_for_a_non_member(self) -> None:
        """Sin membresía no se distingue "no puedes" de "no existe" (RD-11)."""
        with self.assertRaises(HttpError) as raised:
            check_read_record(ctx(), record())
        self.assertEqual(raised.exception.status_code, 404)


class CanWriteRecordTests(SimpleTestCase):
    def test_true_for_roles_that_capture_or_supervise(self) -> None:
        for role in (Role.OWNER, Role.ADMIN, Role.SUPERVISOR, Role.FIELD_AGENT):
            with self.subTest(role=role):
                self.assertTrue(can_write_record(ctx(role), record()))

    def test_false_for_a_viewer(self) -> None:
        self.assertFalse(can_write_record(ctx(Role.VIEWER), record()))

    def test_false_without_memberships(self) -> None:
        self.assertFalse(can_write_record(ctx(), record()))

    def test_false_for_a_record_of_another_organization(self) -> None:
        self.assertFalse(can_write_record(ctx(Role.OWNER), record(org_id=OTHER_ORG)))

    def test_check_raises_403_for_a_viewer_in_the_same_organization(self) -> None:
        with self.assertRaises(HttpError) as raised:
            check_write_record(ctx(Role.VIEWER), record())
        self.assertEqual(raised.exception.status_code, 403)

    def test_check_raises_404_across_organizations(self) -> None:
        """Un 403 confirmaría que el recurso existe (RD-11)."""
        with self.assertRaises(HttpError) as raised:
            check_write_record(ctx(Role.OWNER), record(org_id=OTHER_ORG))
        self.assertEqual(raised.exception.status_code, 404)

    def test_check_passes_for_a_field_agent(self) -> None:
        check_write_record(ctx(Role.FIELD_AGENT), record())  # no debe lanzar


# --- Dispositivos -----------------------------------------------------------


class CanManageDeviceTests(SimpleTestCase):
    def test_true_for_the_owner_of_the_device(self) -> None:
        self.assertTrue(can_manage_device(ctx(Role.FIELD_AGENT), device()))

    def test_false_for_someone_elses_device(self) -> None:
        agent = ctx(Role.FIELD_AGENT)
        self.assertFalse(can_manage_device(agent, device(owner_id=OTHER_USER)))

    def test_false_for_a_supervisor_over_someone_elses_device(self) -> None:
        """Supervisar registros no es administrar dispositivos ajenos."""
        self.assertFalse(can_manage_device(ctx(Role.SUPERVISOR), device(owner_id=OTHER_USER)))

    def test_true_for_administrators_over_any_device_of_their_org(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(can_manage_device(ctx(role), device(owner_id=OTHER_USER)))

    def test_false_for_a_viewer_even_over_its_own_device(self) -> None:
        self.assertFalse(can_manage_device(ctx(Role.VIEWER), device()))

    def test_false_across_organizations_even_for_an_owner(self) -> None:
        self.assertFalse(can_manage_device(ctx(Role.OWNER), device(org_id=OTHER_ORG)))

    def test_false_across_organizations_for_the_same_user_id(self) -> None:
        """Coincidir en `owner_id` no puede saltarse el aislamiento por org."""
        self.assertFalse(
            can_manage_device(ctx(Role.FIELD_AGENT), device(org_id=OTHER_ORG, owner_id=USER))
        )

    def test_check_raises_403_within_the_organization(self) -> None:
        with self.assertRaises(HttpError) as raised:
            check_manage_device(ctx(Role.FIELD_AGENT), device(owner_id=OTHER_USER))
        self.assertEqual(raised.exception.status_code, 403)

    def test_check_raises_404_across_organizations(self) -> None:
        with self.assertRaises(HttpError) as raised:
            check_manage_device(ctx(Role.OWNER), device(org_id=OTHER_ORG))
        self.assertEqual(raised.exception.status_code, 404)


class CanPublishFormTemplateTests(SimpleTestCase):
    """Paso 20: publicar una versión de plantilla es administración del tenant."""

    def test_true_for_administration(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(can_publish_form_template(ctx(role), form_template()))

    def test_false_for_everyone_else(self) -> None:
        """Un formulario define qué captura toda la organización, no un registro."""
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(can_publish_form_template(ctx(role), form_template()))

    def test_false_across_organizations(self) -> None:
        self.assertFalse(
            can_publish_form_template(ctx(Role.OWNER), form_template(org_id=OTHER_ORG))
        )


class CanReadJobOutputTests(SimpleTestCase):
    """Paso 19 / RD-12 (H-17): `job.output` es ADMIN-only, y punto."""

    def test_true_for_administration(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(can_read_job_output(ctx(role), job()))

    def test_false_for_every_non_administrative_role(self) -> None:
        """El caso literal del plan: un `REPORTER`/no-ADMIN no lee la salida."""
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(can_read_job_output(ctx(role), job()))

    def test_false_across_organizations_even_for_an_owner(self) -> None:
        self.assertFalse(can_read_job_output(ctx(Role.OWNER), job(org_id=OTHER_ORG)))

    def test_check_raises_403_within_the_organization(self) -> None:
        with self.assertRaises(HttpError) as raised:
            check_read_job_output(ctx(Role.VIEWER), job())
        self.assertEqual(raised.exception.status_code, 403)

    def test_check_raises_404_across_organizations(self) -> None:
        """RD-11: el job de otra organización no existe, no está prohibido."""
        with self.assertRaises(HttpError) as raised:
            check_read_job_output(ctx(Role.ADMIN), job(org_id=OTHER_ORG))
        self.assertEqual(raised.exception.status_code, 404)


class BackofficePoliciesTests(SimpleTestCase):
    """Paso 24: quién revisa, asigna, exporta y atiende datos personales."""

    def test_supervision_reviews_assigns_and_exports(self) -> None:
        checks: tuple[tuple[Callable[..., bool], object], ...] = (
            (policies.can_review_record, record()),
            (policies.can_assign_work, ORG),
            (policies.can_export_records, ORG),
        )
        for policy, resource in checks:
            for role in (Role.OWNER, Role.ADMIN, Role.SUPERVISOR):
                with self.subTest(policy=policy.__name__, role=role):
                    self.assertTrue(policy(ctx(role), resource))
            for role in (Role.FIELD_AGENT, Role.VIEWER):
                with self.subTest(policy=policy.__name__, role=role):
                    self.assertFalse(policy(ctx(role), resource))

    def test_personal_data_is_for_administration_only(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(policies.can_manage_personal_data(ctx(role), ORG))
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(policies.can_manage_personal_data(ctx(role), ORG))


class BudgetPoliciesTests(SimpleTestCase):
    """Costos, pieza 3: el agente de campo no ve presupuestos."""

    def test_everyone_but_the_field_agent_views_and_exports(self) -> None:
        for policy in (policies.can_view_budgets, policies.can_export_budgets):
            for role in (Role.OWNER, Role.ADMIN, Role.SUPERVISOR, Role.VIEWER):
                with self.subTest(policy=policy.__name__, role=role):
                    self.assertTrue(policy(ctx(role), ORG))
            with self.subTest(policy=policy.__name__, role=Role.FIELD_AGENT):
                self.assertFalse(policy(ctx(Role.FIELD_AGENT), ORG))

    def test_only_administration_manages(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(policies.can_manage_budgets(ctx(role), ORG))
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(policies.can_manage_budgets(ctx(role), ORG))

    def test_another_organization_gets_404(self) -> None:
        with self.assertRaises(HttpError) as raised:
            policies.check_view_budgets(ctx(Role.ADMIN, org_id=OTHER_ORG), ORG)
        self.assertEqual(raised.exception.status_code, 404)


# --- Deny-by-default, para toda política presente y futura ------------------


class NoRoleGrantsNothingTests(SimpleTestCase):
    """ADR-013: **ninguna** política concede acceso sin comprobar membresía.

    El registro de abajo debe cubrir todas las funciones `can_*` del módulo;
    el propio test lo verifica. Así, añadir una política nueva obliga a
    declarar aquí con qué recurso se prueba, y esa política queda
    automáticamente sujeta a los dos invariantes de H-16/RD-11: un usuario sin
    membresías no obtiene nada, y un miembro de otra organización tampoco.
    """

    def _registry(self) -> dict[str, object]:
        return {
            "can_read_record": record(),
            "can_write_record": record(),
            "can_modify_record": record(),
            "can_read_members": ORG,
            "can_manage_device": device(),
            "can_publish_form_template": form_template(),
            # Paso 17: el recurso es la organización, no un registro, porque
            # `record_id` es opcional en `PresignRequest` (ver el docstring de
            # la política). Queda igualmente sujeta a los dos invariantes de
            # H-16/RD-11 que comprueban los tests de esta clase.
            "can_upload_attachment": ORG,
            # Paso 19: el recurso es la fila `job`, que lleva `org_id` como
            # cualquier tabla de negocio (ADR-011). La política es ADMIN-only
            # (RD-12/H-17), pero lo que esta clase comprueba es el suelo común:
            # sin membresía, y desde otra organización, no concede nada.
            "can_read_job_output": job(),
            # Paso 24 (back-office): supervisión revisa, asigna y exporta;
            # administración atiende los derechos del titular.
            "can_review_record": record(),
            "can_assign_work": ORG,
            "can_export_records": ORG,
            "can_manage_personal_data": ORG,
            # Ley 1581: cualquier miembro registra su propia autorización.
            "can_record_consent": ORG,
            # Fase B: todo miembro ve y descarga los mapas; solo
            # administración los importa y retira.
            "can_read_basemaps": ORG,
            "can_manage_basemaps": ORG,
            # Costos, etapa 1 (cronograma de proyectos).
            "can_manage_projects": ORG,
            "can_assign_task_responsibles": ORG,
            "can_export_schedule": ORG,
            # Avance de campo: cualquier miembro pide sus tareas.
            "can_read_field_tasks": ORG,
            # Presupuestos (costos, pieza 3): todos menos el agente de campo
            # ven y exportan; administración gestiona.
            "can_view_budgets": ORG,
            "can_manage_budgets": ORG,
            "can_export_budgets": ORG,
            # Costos, pieza 6a: libro de costos, por proyecto.
            "can_read_costs": project(),
            "can_create_costs": project(),
            "can_import_costs": project(),
            "can_export_costs": project(),
            "can_approve_costs": project(),
            "can_reject_costs": project(),
            "can_reverse_costs": project(),
            "can_update_cost": cost_entry(),
            "can_delete_cost": cost_entry(),
            # Costos, pieza 6c: catálogo de materiales de la organización.
            "can_read_material_catalog": ORG,
            "can_manage_material_catalog": ORG,
            # Costos, pieza 6d: mano de obra por proyecto y registro de la organización.
            "can_read_labor": project(),
            "can_create_labor": project(),
            "can_approve_labor": project(),
            "can_reject_labor": project(),
            "can_reverse_labor": project(),
            "can_export_labor": project(),
            "can_update_labor": timesheet(),
            "can_delete_labor": timesheet(),
            "can_read_labor_registry": ORG,
            "can_manage_labor_registry": ORG,
            "can_export_labor_registry": ORG,
            # Costos, pieza 7a: cierre mensual.
            "can_read_closing": project(),
            "can_close_period": project(),
            "can_reopen_period": project(),
            "can_export_closing": project(),
            # Costos, pieza 7b: configuración de la organización ("Días de pago").
            "can_manage_organization": ORG,
            # Correspondencia C1: por proyecto (comunicaciones) y de la organización
            # (directorio y tipos).
            "can_read_correspondence": project(),
            "can_create_correspondence": project(),
            "can_update_correspondence": project(),
            "can_link_correspondence": project(),
            "can_close_correspondence": project(),
            "can_void_correspondence": project(),
            "can_export_correspondence": project(),
            "can_manage_correspondence_terms": project(),
            "can_read_correspondence_directory": ORG,
            "can_add_correspondence_contacts": ORG,
            "can_manage_correspondence_directory": ORG,
            # Correspondencia C2: cuentas y reglas (organización) y la bandeja.
            "can_manage_mail_ingest": ORG,
            "can_read_unassigned_mail": ORG,
            "can_discard_mail": project(),
            "can_discard_unassigned_mail": ORG,
            # Correspondencia C4a: responsables, prórroga y seguimiento.
            "can_reassign_correspondence": project(),
            "can_take_correspondence": Communication(org_id=ORG, project_id=uuid.uuid4()),
            "can_extend_correspondence": project(),
            "can_manage_correspondence_followup": ORG,
            "can_see_unassigned_correspondence": ORG,
            "can_see_escalated_correspondence": ORG,
            # Correspondencia C4b: entregables, por obra.
            "can_create_deliverable": project(),
            "can_update_deliverable": project(),
            "can_manage_deliverables": project(),
            "can_reschedule_deliverable": Deliverable(org_id=ORG, project_id=uuid.uuid4()),
        }

    def test_registry_covers_every_policy_of_the_module(self) -> None:
        exported = {name for name in policies.__all__ if name.startswith("can_")}
        self.assertEqual(exported, set(self._registry()))

    def test_a_user_without_memberships_gets_nothing(self) -> None:
        actor = ctx()
        for name, resource in self._registry().items():
            with self.subTest(policy=name):
                self.assertFalse(getattr(policies, name)(actor, resource))

    def test_a_member_of_another_organization_gets_nothing(self) -> None:
        """Todos los roles de otra org, contra todos los recursos de esta."""
        for role in Role.values:
            actor = ctx(role, org_id=OTHER_ORG)
            for name, resource in self._registry().items():
                with self.subTest(policy=name, role=role):
                    self.assertFalse(getattr(policies, name)(actor, resource))

    def test_every_policy_has_its_check_counterpart(self) -> None:
        """ADR-013: cada `can_x` con su `check_x` que lanza el error HTTP."""
        for name in self._registry():
            with self.subTest(policy=name):
                self.assertTrue(callable(getattr(policies, name.replace("can_", "check_", 1))))


class CostPolicyTests(SimpleTestCase):
    """Costos, pieza 6a: matriz por rol, alcance por proyecto y "solo propios"."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.SUPERVISOR}),
            section_access=(
                SectionAccess(section=Section.COSTS, role=role, scope=scope, project_ids=projects),
            ),
        )

    def test_legacy_profiles(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(policies.can_reverse_costs(ctx(role), project()))
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(policies.can_read_costs(ctx(role), project()))

    def test_role_matrix(self) -> None:
        site = project()
        #: crear, importar, aprobar, reversar, exportar
        cases = {
            SectionRole.MANAGER: (True, True, True, True, True),
            SectionRole.REVIEWER: (True, False, True, False, True),
            SectionRole.CONTRIBUTOR: (True, True, False, False, True),
            SectionRole.VIEWER: (False, False, False, False, True),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertTrue(policies.can_read_costs(actor, site))
                self.assertEqual(
                    (
                        policies.can_create_costs(actor, site),
                        policies.can_import_costs(actor, site),
                        policies.can_approve_costs(actor, site),
                        policies.can_reverse_costs(actor, site),
                        policies.can_export_costs(actor, site),
                    ),
                    expected,
                )
                self.assertEqual(policies.can_reject_costs(actor, site), expected[2])

    def test_contributor_updates_and_deletes_only_its_own(self) -> None:
        own, other = cost_entry(created_by_id=USER), cost_entry(created_by_id=OTHER_USER)
        contributor = self.actor(SectionRole.CONTRIBUTOR)
        self.assertTrue(policies.can_update_cost(contributor, own))
        self.assertTrue(policies.can_delete_cost(contributor, own))
        self.assertFalse(policies.can_update_cost(contributor, other))
        self.assertFalse(policies.can_delete_cost(contributor, other))
        for role in (SectionRole.MANAGER, SectionRole.REVIEWER):
            with self.subTest(role=role):
                self.assertTrue(policies.can_update_cost(self.actor(role), other))
                self.assertTrue(policies.can_delete_cost(self.actor(role), other))
        self.assertFalse(policies.can_update_cost(self.actor(SectionRole.VIEWER), own))

    def test_contracts_use_the_cost_policies(self) -> None:
        """Costos, pieza 6b: contratos, otrosíes y actas se editan con `can_update_cost`."""
        own = Contract(org_id=ORG, project_id=uuid.uuid4(), created_by_id=USER)
        other = Contract(org_id=ORG, project_id=uuid.uuid4(), created_by_id=OTHER_USER)
        contributor = self.actor(SectionRole.CONTRIBUTOR)
        self.assertTrue(policies.can_update_cost(contributor, own))
        self.assertFalse(policies.can_update_cost(contributor, other))
        self.assertFalse(policies.can_delete_cost(contributor, other))
        self.assertTrue(policies.can_update_cost(self.actor(SectionRole.REVIEWER), other))
        self.assertFalse(policies.can_update_cost(self.actor(SectionRole.VIEWER), own))

    def test_material_catalog(self) -> None:
        """Costos, pieza 6c (decisión 2 del plan): lo ve cualquier rol de Costos con cualquier
        alcance; lo gestiona quien crea y actualiza con alcance de toda la organización."""
        cases = {
            SectionRole.MANAGER: True,
            SectionRole.REVIEWER: True,
            SectionRole.CONTRIBUTOR: True,
            SectionRole.VIEWER: False,
        }
        for role, manages in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertTrue(policies.can_read_material_catalog(actor, ORG))
                self.assertEqual(policies.can_manage_material_catalog(actor, ORG), manages)
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({uuid.uuid4()})
        )
        self.assertTrue(policies.can_read_material_catalog(limited, ORG))
        self.assertFalse(policies.can_manage_material_catalog(limited, ORG))
        self.assertFalse(
            policies.can_read_material_catalog(self.actor(SectionRole.MANAGER), OTHER_ORG)
        )
        self.assertFalse(policies.can_read_material_catalog(ctx(Role.SUPERVISOR), ORG))
        with self.assertRaises(HttpError) as denied:
            policies.check_manage_material_catalog(self.actor(SectionRole.VIEWER), ORG)
        self.assertEqual(denied.exception.status_code, 403)

    def test_project_scope(self) -> None:
        inside, outside = project(), project()
        actor = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({inside.id})
        )
        self.assertTrue(policies.can_read_costs(actor, inside))
        self.assertFalse(policies.can_read_costs(actor, outside))
        entry = CostEntry(org_id=ORG, project_id=outside.id, created_by_id=USER)
        self.assertFalse(policies.can_update_cost(actor, entry))

    def test_check_variants_follow_rd11(self) -> None:
        with self.assertRaises(HttpError) as denied:
            policies.check_approve_costs(self.actor(SectionRole.VIEWER), project())
        self.assertEqual(denied.exception.status_code, 403)
        with self.assertRaises(HttpError) as hidden:
            policies.check_read_costs(ctx(Role.ADMIN, org_id=OTHER_ORG), project())
        self.assertEqual(hidden.exception.status_code, 404)


class LaborPolicyTests(SimpleTestCase):
    """Costos, pieza 6d (decisiones 2 a 4 del plan)."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.SUPERVISOR}),
            section_access=(
                SectionAccess(section=Section.LABOR, role=role, scope=scope, project_ids=projects),
            ),
        )

    def test_administration_receives_labor_and_nobody_else(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(policies.can_reverse_labor(ctx(role), project()))
                self.assertTrue(policies.can_manage_labor_registry(ctx(role), ORG))
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(policies.can_read_labor(ctx(role), project()))

    def test_role_matrix(self) -> None:
        site = project()
        #: crear, aprobar, rechazar, anular, exportar
        cases = {
            SectionRole.MANAGER: (True, True, True, True, True),
            SectionRole.REVIEWER: (True, True, True, False, True),
            SectionRole.CONTRIBUTOR: (True, False, False, False, True),
            SectionRole.VIEWER: (False, False, False, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertTrue(policies.can_read_labor(actor, site))
                self.assertEqual(
                    (
                        policies.can_create_labor(actor, site),
                        policies.can_approve_labor(actor, site),
                        policies.can_reject_labor(actor, site),
                        policies.can_reverse_labor(actor, site),
                        policies.can_export_labor(actor, site),
                    ),
                    expected,
                )

    def test_contributor_updates_and_deletes_only_its_own(self) -> None:
        own, other = timesheet(created_by_id=USER), timesheet(created_by_id=OTHER_USER)
        contributor = self.actor(SectionRole.CONTRIBUTOR)
        self.assertTrue(policies.can_update_labor(contributor, own))
        self.assertTrue(policies.can_delete_labor(contributor, own))
        self.assertFalse(policies.can_update_labor(contributor, other))
        self.assertFalse(policies.can_delete_labor(contributor, other))
        self.assertTrue(policies.can_update_labor(self.actor(SectionRole.REVIEWER), other))
        self.assertFalse(policies.can_update_labor(self.actor(SectionRole.VIEWER), own))

    def test_costs_do_not_open_labor(self) -> None:
        costs_manager = RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.SUPERVISOR}),
            section_access=(
                SectionAccess(
                    section=Section.COSTS,
                    role=SectionRole.MANAGER,
                    scope=str(AccessScope.ORGANIZATION),
                ),
            ),
        )
        self.assertTrue(policies.can_read_costs(costs_manager, project()))
        self.assertFalse(policies.can_read_labor(costs_manager, project()))
        self.assertFalse(policies.can_read_labor_registry(costs_manager, ORG))

    def test_project_scope_does_not_open_the_registry(self) -> None:
        site = project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_read_labor(limited, site))
        self.assertTrue(policies.can_approve_labor(limited, site))
        self.assertFalse(policies.can_read_labor(limited, project()))
        self.assertFalse(policies.can_read_labor_registry(limited, ORG))
        self.assertFalse(policies.can_manage_labor_registry(limited, ORG))
        self.assertFalse(policies.can_export_labor_registry(limited, ORG))

    def test_registry_by_role(self) -> None:
        #: leer, gestionar, exportar (con alcance de organización)
        cases = {
            SectionRole.MANAGER: (True, True, True),
            SectionRole.REVIEWER: (True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, True),
            SectionRole.VIEWER: (True, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_read_labor_registry(actor, ORG),
                        policies.can_manage_labor_registry(actor, ORG),
                        policies.can_export_labor_registry(actor, ORG),
                    ),
                    expected,
                )
        with self.assertRaises(HttpError) as denied:
            policies.check_manage_labor_registry(self.actor(SectionRole.VIEWER), ORG)
        self.assertEqual(denied.exception.status_code, 403)


class ClosingPolicyTests(SimpleTestCase):
    """Costos, pieza 7a (spec 3.4): cerrar pide `approve` de Costos en la obra; reabrir,
    `reverse` con alcance de toda la organización."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.SUPERVISOR}),
            section_access=(
                SectionAccess(section=Section.COSTS, role=role, scope=scope, project_ids=projects),
            ),
        )

    def test_by_role(self) -> None:
        target = project()
        expected = {
            SectionRole.MANAGER: (True, True, True, True),
            SectionRole.REVIEWER: (True, True, False, True),
            SectionRole.CONTRIBUTOR: (True, False, False, True),
            SectionRole.VIEWER: (True, False, False, True),
        }
        for role, (read, close, reopen, export) in expected.items():
            ctx = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(policies.can_read_closing(ctx, target), read)
                self.assertEqual(policies.can_close_period(ctx, target), close)
                self.assertEqual(policies.can_reopen_period(ctx, target), reopen)
                self.assertEqual(policies.can_export_closing(ctx, target), export)

    def test_a_manager_limited_to_some_projects_closes_there_but_never_reopens(self) -> None:
        target = project()
        limited = self.actor(
            SectionRole.MANAGER,
            scope=AccessScope.PROJECTS,
            projects=frozenset({target.id}),
        )
        self.assertTrue(policies.can_close_period(limited, target))
        self.assertFalse(policies.can_reopen_period(limited, target))
        self.assertFalse(policies.can_close_period(limited, project()))

    def test_another_organization_gets_nothing(self) -> None:
        other = project(org_id=uuid.uuid4())
        ctx = self.actor(SectionRole.MANAGER)
        self.assertFalse(policies.can_read_closing(ctx, other))
        self.assertFalse(policies.can_reopen_period(ctx, other))

    def test_check_helpers_raise(self) -> None:
        ctx = self.actor(SectionRole.VIEWER)
        with self.assertRaises(policies.PolicyDenied):
            policies.check_close_period(ctx, project())
        with self.assertRaises(policies.PolicyDenied):
            policies.check_reopen_period(ctx, project())


class OrganizationSettingsPolicyTests(SimpleTestCase):
    """Costos, pieza 7b (⚑D3): "Días de pago" lo edita quien administra los accesos."""

    def test_by_organization_role(self) -> None:
        for role in (Role.OWNER, Role.ADMIN):
            with self.subTest(role=role):
                self.assertTrue(policies.can_manage_organization(ctx(role), ORG))
        for role in (Role.SUPERVISOR, Role.FIELD_AGENT, Role.VIEWER):
            with self.subTest(role=role):
                self.assertFalse(policies.can_manage_organization(ctx(role), ORG))

    def test_the_access_admin_section_role_is_what_counts(self) -> None:
        def only(section: Any, role: Any) -> RequestContext:
            return RequestContext(
                user_id=USER,
                org_id=ORG,
                roles=frozenset({Role.SUPERVISOR}),
                section_access=(
                    SectionAccess(section=section, role=role, scope=str(AccessScope.ORGANIZATION)),
                ),
            )

        self.assertTrue(
            policies.can_manage_organization(
                only(Section.USERS_ACCESS, SectionRole.ACCESS_ADMIN), ORG
            )
        )
        self.assertFalse(
            policies.can_manage_organization(only(Section.COSTS, SectionRole.MANAGER), ORG)
        )

    def test_check_raises(self) -> None:
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_organization(ctx(Role.SUPERVISOR), ORG)


class CorrespondencePolicyTests(SimpleTestCase):
    """Correspondencia C1 (spec 4, ⚑D2 y ⚑D4): matriz por rol y alcance."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.VIEWER}),
            section_access=(
                SectionAccess(
                    section=Section.CORRESPONDENCE, role=role, scope=scope, project_ids=projects
                ),
            ),
        )

    PROJECT_POLICIES = (
        "can_read_correspondence",
        "can_create_correspondence",
        "can_update_correspondence",
        "can_link_correspondence",
        "can_close_correspondence",
        "can_void_correspondence",
        "can_export_correspondence",
        "can_manage_correspondence_terms",
    )

    def test_role_matrix(self) -> None:
        site = project()
        cases = {
            SectionRole.MANAGER: (True, True, True, True, True, True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, True, True, False, False, False, False),
            SectionRole.VIEWER: (True, False, False, False, False, False, True, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                found = tuple(
                    getattr(policies, name)(actor, site) for name in self.PROJECT_POLICIES
                )
                self.assertEqual(found, expected)

    def test_directory(self) -> None:
        #: leer, crear entidades y contactos, gestionar
        cases = {
            SectionRole.MANAGER: (True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, False),
            SectionRole.VIEWER: (True, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_read_correspondence_directory(actor, ORG),
                        policies.can_add_correspondence_contacts(actor, ORG),
                        policies.can_manage_correspondence_directory(actor, ORG),
                    ),
                    expected,
                )

    def test_project_scope(self) -> None:
        site, other = project(), project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_void_correspondence(limited, site))
        self.assertFalse(policies.can_read_correspondence(limited, other))
        # El directorio se lee y se completa con cualquier alcance; gestionarlo pide toda la
        # organización (⚑D4).
        self.assertTrue(policies.can_read_correspondence_directory(limited, ORG))
        self.assertTrue(policies.can_add_correspondence_contacts(limited, ORG))
        self.assertFalse(policies.can_manage_correspondence_directory(limited, ORG))

    def test_other_sections_grant_nothing_here(self) -> None:
        actor = RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.ADMIN}),
            section_access=(
                SectionAccess(
                    section=Section.COSTS,
                    role=SectionRole.MANAGER,
                    scope=str(AccessScope.ORGANIZATION),
                ),
            ),
        )
        self.assertFalse(policies.can_read_correspondence(actor, project()))
        self.assertFalse(policies.can_read_correspondence_directory(actor, ORG))

    def test_mail_ingest(self) -> None:
        """C2, spec 5: cuentas y reglas, el Gestor de toda la organización; la bandeja sin obra,
        alcance de organización; descartar, el Gestor (en la obra o en toda la organización)."""
        site = project()
        cases = {
            SectionRole.MANAGER: (True, True, True, True),
            SectionRole.CONTRIBUTOR: (False, True, False, False),
            SectionRole.VIEWER: (False, True, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_manage_mail_ingest(actor, ORG),
                        policies.can_read_unassigned_mail(actor, ORG),
                        policies.can_discard_mail(actor, site),
                        policies.can_discard_unassigned_mail(actor, ORG),
                    ),
                    expected,
                )
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertFalse(policies.can_manage_mail_ingest(limited, ORG))
        self.assertFalse(policies.can_read_unassigned_mail(limited, ORG))
        self.assertTrue(policies.can_discard_mail(limited, site))
        self.assertFalse(policies.can_discard_mail(limited, project()))
        self.assertFalse(policies.can_discard_unassigned_mail(limited, ORG))
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_mail_ingest(self.actor(SectionRole.CONTRIBUTOR), ORG)


class CorrespondenceFollowupPolicyTests(SimpleTestCase):
    """C4a, spec 2 (⚑D2, ⚑D5): reasignar y prorrogar, el Gestor; tomar o soltar, quien liga
    respuestas, si no tiene responsable o es suya; la configuración, el Gestor de toda la
    organización."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.VIEWER}),
            section_access=(
                SectionAccess(
                    section=Section.CORRESPONDENCE, role=role, scope=scope, project_ids=projects
                ),
            ),
        )

    def item(self, site: Project, assignee: uuid.UUID | None = None) -> Communication:
        return Communication(org_id=ORG, project_id=site.id, assignee_id=assignee)

    def test_role_matrix(self) -> None:
        site = project()
        #: reasignar, tomar sin responsable, tomar la de otro, tomar la propia, prorrogar,
        #: configurar, ver sin responsable, ver escaladas
        cases = {
            SectionRole.MANAGER: (True, True, False, True, True, True, True, True),
            SectionRole.CONTRIBUTOR: (False, True, False, True, False, False, True, False),
            SectionRole.VIEWER: (False, False, False, False, False, False, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_reassign_correspondence(actor, site),
                        policies.can_take_correspondence(actor, self.item(site)),
                        policies.can_take_correspondence(actor, self.item(site, OTHER_USER)),
                        policies.can_take_correspondence(actor, self.item(site, USER)),
                        policies.can_extend_correspondence(actor, site),
                        policies.can_manage_correspondence_followup(actor, ORG),
                        policies.can_see_unassigned_correspondence(actor, ORG),
                        policies.can_see_escalated_correspondence(actor, ORG),
                    ),
                    expected,
                )

    def test_project_scope(self) -> None:
        site, other = project(), project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_reassign_correspondence(limited, site))
        self.assertFalse(policies.can_reassign_correspondence(limited, other))
        self.assertFalse(policies.can_take_correspondence(limited, self.item(other)))
        self.assertTrue(policies.can_extend_correspondence(limited, site))
        # La configuración de la organización pide toda la organización; ver secciones, no.
        self.assertFalse(policies.can_manage_correspondence_followup(limited, ORG))
        self.assertTrue(policies.can_see_escalated_correspondence(limited, ORG))
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_correspondence_followup(limited, ORG)


class DeliverablePolicyTests(SimpleTestCase):
    """Correspondencia C4b (spec 2, ⚑D2): crear y ligar, Gestor y Colaborador; editar, Gestor y
    Colaborador; reprogramar, cerrar, anular, desligar y las series, solo el Gestor."""

    def actor(
        self,
        role: Any,
        *,
        scope: Any = AccessScope.ORGANIZATION,
        projects: frozenset[uuid.UUID] = frozenset(),
    ) -> RequestContext:
        return RequestContext(
            user_id=USER,
            org_id=ORG,
            roles=frozenset({Role.VIEWER}),
            section_access=(
                SectionAccess(
                    section=Section.CORRESPONDENCE, role=role, scope=scope, project_ids=projects
                ),
            ),
        )

    def test_role_matrix(self) -> None:
        site = project()
        #: crear y ligar, editar, gestionar
        cases = {
            SectionRole.MANAGER: (True, True, True),
            SectionRole.CONTRIBUTOR: (True, True, False),
            SectionRole.VIEWER: (False, False, False),
        }
        for role, expected in cases.items():
            actor = self.actor(role)
            with self.subTest(role=role):
                self.assertEqual(
                    (
                        policies.can_create_deliverable(actor, site),
                        policies.can_update_deliverable(actor, site),
                        policies.can_manage_deliverables(actor, site),
                    ),
                    expected,
                )

    def test_project_scope(self) -> None:
        site, other = project(), project()
        limited = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({site.id})
        )
        self.assertTrue(policies.can_manage_deliverables(limited, site))
        self.assertFalse(policies.can_create_deliverable(limited, other))
        with self.assertRaises(policies.PolicyDenied):
            policies.check_manage_deliverables(limited, other)

    def test_reschedule_manager_or_the_effective_assignee(self) -> None:
        """Decisión del usuario del 2026-12-26: el Gestor de la obra reprograma cualquiera; el
        Colaborador, solo los entregables de los que es el responsable efectivo. Consulta nunca,
        y el Gestor de otra obra tampoco."""
        site, other = project(), project()

        def deliverable(assignee: uuid.UUID | None, where: Project = site) -> Deliverable:
            return Deliverable(org_id=ORG, project_id=where.id, assignee_id=assignee)

        manager = self.actor(SectionRole.MANAGER)
        contributor = self.actor(SectionRole.CONTRIBUTOR)
        viewer = self.actor(SectionRole.VIEWER)
        elsewhere = self.actor(
            SectionRole.MANAGER, scope=AccessScope.PROJECTS, projects=frozenset({other.id})
        )
        cases = (
            (manager, deliverable(None), True),
            (manager, deliverable(uuid.uuid4()), True),
            (contributor, deliverable(USER), True),
            (contributor, deliverable(uuid.uuid4()), False),
            (contributor, deliverable(None), False),
            (viewer, deliverable(USER), False),
            (elsewhere, deliverable(USER), False),
            (elsewhere, deliverable(USER, other), True),
        )
        for actor, item, expected in cases:
            with self.subTest(actor=actor.section_access, assignee=item.assignee_id):
                self.assertEqual(policies.can_reschedule_deliverable(actor, item), expected)
        # El Colaborador responsable no gana las demás acciones del Gestor.
        self.assertFalse(policies.can_manage_deliverables(contributor, site))
        with self.assertRaises(policies.PolicyDenied):
            policies.check_reschedule_deliverable(contributor, deliverable(uuid.uuid4()))
