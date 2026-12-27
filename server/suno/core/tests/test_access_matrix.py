"""Matriz cerrada de autorización por sección (ACC-01).

Estas pruebas son puras: la matriz debe poder auditarse sin base de datos y
debe negar cualquier sección, rol o capacidad que no conozca.
"""

from __future__ import annotations

from django.test import SimpleTestCase

from suno.core.access import (
    CAPABILITY_MATRIX,
    AccessScope,
    Capability,
    Section,
    SectionRole,
    allowed_roles,
    capabilities_for,
    role_has_capability,
)


class AccessCatalogTests(SimpleTestCase):
    def test_every_section_has_an_explicit_role_matrix(self) -> None:
        self.assertEqual(set(CAPABILITY_MATRIX), set(Section.values))
        for section in Section.values:
            with self.subTest(section=section):
                self.assertTrue(allowed_roles(section))

    def test_every_declared_role_has_at_least_one_capability(self) -> None:
        for section, roles in CAPABILITY_MATRIX.items():
            for role, capabilities in roles.items():
                with self.subTest(section=section, role=role):
                    self.assertTrue(capabilities)
                    self.assertLessEqual(capabilities, frozenset(Capability))

    def test_unknown_values_are_denied(self) -> None:
        self.assertEqual(capabilities_for("unknown", SectionRole.MANAGER), frozenset())
        self.assertEqual(capabilities_for(Section.PROJECTS, "unknown"), frozenset())
        self.assertFalse(role_has_capability("unknown", "unknown", Capability.READ))
        self.assertFalse(role_has_capability(Section.PROJECTS, SectionRole.MANAGER, "unknown"))

    def test_access_administration_uses_its_dedicated_role(self) -> None:
        self.assertEqual(allowed_roles(Section.USERS_ACCESS), {SectionRole.ACCESS_ADMIN})
        self.assertTrue(
            role_has_capability(
                Section.USERS_ACCESS,
                SectionRole.ACCESS_ADMIN,
                Capability.MANAGE_ACCESS,
            )
        )

    def test_equipment_profiles_match_the_approved_design(self) -> None:
        self.assertEqual(
            allowed_roles(Section.EQUIPMENT),
            {
                SectionRole.MANAGER,
                SectionRole.REVIEWER,
                SectionRole.EQUIPMENT_OPERATOR,
                SectionRole.SST_AUDITOR,
                SectionRole.VIEWER,
            },
        )
        self.assertTrue(
            role_has_capability(
                Section.EQUIPMENT,
                SectionRole.EQUIPMENT_OPERATOR,
                Capability.CREATE,
            )
        )
        self.assertFalse(
            role_has_capability(
                Section.EQUIPMENT,
                SectionRole.EQUIPMENT_OPERATOR,
                Capability.REVIEW,
            )
        )
        self.assertTrue(
            role_has_capability(
                Section.EQUIPMENT,
                SectionRole.SST_AUDITOR,
                Capability.EXPORT,
            )
        )

    def test_inventory_profiles_separate_field_duties(self) -> None:
        self.assertEqual(
            allowed_roles(Section.INVENTORY),
            {
                SectionRole.INVENTORY_MANAGER,
                SectionRole.STOCK_KEEPER,
                SectionRole.INVENTORY_REQUESTER,
                SectionRole.INVENTORY_APPROVER,
                SectionRole.INVENTORY_AUDITOR,
            },
        )
        self.assertTrue(
            role_has_capability(
                Section.INVENTORY,
                SectionRole.STOCK_KEEPER,
                Capability.DISPATCH,
            )
        )
        self.assertFalse(
            role_has_capability(
                Section.INVENTORY,
                SectionRole.STOCK_KEEPER,
                Capability.APPROVE,
            )
        )
        self.assertTrue(
            role_has_capability(
                Section.INVENTORY,
                SectionRole.INVENTORY_REQUESTER,
                Capability.REQUEST,
            )
        )
        self.assertFalse(
            role_has_capability(
                Section.INVENTORY,
                SectionRole.INVENTORY_REQUESTER,
                Capability.RECEIVE,
            )
        )
        self.assertTrue(
            role_has_capability(
                Section.INVENTORY,
                SectionRole.INVENTORY_AUDITOR,
                Capability.EXPORT,
            )
        )

    def test_scope_values_are_explicit(self) -> None:
        self.assertEqual(set(AccessScope.values), {"organization", "projects"})

    def test_costs_profiles_match_the_approved_design(self) -> None:
        """Costos, pieza 6a (spec, sección 5)."""
        c = Capability
        expected = {
            SectionRole.MANAGER: {
                c.CREATE, c.IMPORT, c.READ, c.UPDATE, c.DELETE,
                c.APPROVE, c.REJECT, c.REVERSE, c.EXPORT,
            },
            SectionRole.REVIEWER: {
                c.CREATE, c.READ, c.UPDATE, c.DELETE, c.APPROVE, c.REJECT, c.EXPORT,
            },
            SectionRole.CONTRIBUTOR: {c.CREATE, c.IMPORT, c.READ, c.UPDATE, c.DELETE, c.EXPORT},
            SectionRole.VIEWER: {c.READ, c.EXPORT},
        }  # fmt: skip
        self.assertEqual(allowed_roles(Section.COSTS), set(expected))
        for role, capabilities in expected.items():
            with self.subTest(role=role):
                self.assertEqual(capabilities_for(Section.COSTS, role), frozenset(capabilities))
        self.assertTrue(role_has_capability(Section.COSTS, SectionRole.MANAGER, "reverse"))
        self.assertFalse(role_has_capability(Section.BUDGETS, SectionRole.MANAGER, "reverse"))

    def test_labor_profiles_match_the_approved_design(self) -> None:
        """Costos, pieza 6d (decisión 2 del plan): Consulta solo lee; nada de `import`."""
        c = Capability
        expected = {
            SectionRole.MANAGER: {
                c.CREATE, c.READ, c.UPDATE, c.DELETE, c.APPROVE, c.REJECT, c.REVERSE, c.EXPORT,
            },
            SectionRole.REVIEWER: {
                c.CREATE, c.READ, c.UPDATE, c.DELETE, c.APPROVE, c.REJECT, c.EXPORT,
            },
            SectionRole.CONTRIBUTOR: {c.CREATE, c.READ, c.UPDATE, c.DELETE, c.EXPORT},
            SectionRole.VIEWER: {c.READ},
        }  # fmt: skip
        self.assertEqual(Section(Section.LABOR).label, "Mano de obra")
        self.assertEqual(allowed_roles(Section.LABOR), set(expected))
        for role, capabilities in expected.items():
            with self.subTest(role=role):
                self.assertEqual(capabilities_for(Section.LABOR, role), frozenset(capabilities))
        # Costos no cambia: la mano de obra es otra sección.
        self.assertTrue(role_has_capability(Section.COSTS, SectionRole.VIEWER, Capability.EXPORT))
        self.assertFalse(role_has_capability(Section.LABOR, SectionRole.VIEWER, Capability.EXPORT))

    def test_correspondence_profiles_match_the_approved_design(self) -> None:
        """Correspondencia C1 (spec 4, ⚑D2): tres roles; solo el Gestor anula, cierra, fija
        plazos y gestiona el directorio (`delete`)."""
        c = Capability
        expected = {
            SectionRole.MANAGER: {
                c.CREATE, c.READ, c.UPDATE, c.DELETE, c.REVIEW, c.ASSIGN, c.REVERSE, c.EXPORT,
                c.SCHEDULE,
            },
            SectionRole.CONTRIBUTOR: {c.CREATE, c.READ, c.UPDATE, c.ASSIGN},
            SectionRole.VIEWER: {c.READ, c.EXPORT},
        }  # fmt: skip
        self.assertEqual(Section(Section.CORRESPONDENCE).label, "Correspondencia")
        self.assertEqual(allowed_roles(Section.CORRESPONDENCE), set(expected))
        for role, capabilities in expected.items():
            with self.subTest(role=role):
                self.assertEqual(
                    capabilities_for(Section.CORRESPONDENCE, role), frozenset(capabilities)
                )
