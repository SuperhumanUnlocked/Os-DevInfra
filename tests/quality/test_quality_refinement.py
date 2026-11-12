"""BL-147 AP-4 R3: `Gepetto/E3/quality/**` forces GLOBAL only where gate
semantics change.

Before AP-4 every path under the package was SHARED_GLOBAL_SURFACE before a
trigger was read, so every AP of BL-147 planned GLOBAL for editing a test. The
classes are now declared (`planner.quality_surface_class`) and each has a
fixture here; the last class proves the AP-2/AP-3 commit replayed under the
rule, which is the table the WO asked for.
"""

from __future__ import annotations

from gepetto_devinfra.quality.catalog_map import CATALOG_MAP, context
from tests.product_reference import reference

from pathlib import Path

import pytest

from gepetto_devinfra.quality import (
    ChangeKind,
    EvidenceCatalog,
    GateLevel,
    ReasonCode,
    plan_development,
)
from gepetto_devinfra.quality import planner
from gepetto_devinfra.quality.contracts import selector_path
from gepetto_devinfra.quality.planner import (
    CATALOG_MAP_PATH,
    DIGEST_PIN_ORACLE,
    QUALITY_BOUNDED,
    QUALITY_CATALOG,
    QUALITY_DIGEST_BOUND,
    QUALITY_MACHINERY,
    QUALITY_UNKNOWN,
    quality_surface_class,
)
from tests.quality.test_quality_planner import (
    changeset,
    execution_context,
    snapshot_entry,
)
from gepetto_devinfra.quality.catalog import policy_catalog
from tests.catalog_support import offline_catalog

ROOT = reference().root
TOOL_ROOT = Path(__file__).resolve().parents[2]
from gepetto_devinfra.quality.repository_policy import (DEVINFRA, PRODUCT, maintained_location, product_catalog, SELF_TEST_FAMILY_IDS)
REPLAY = Path(__file__).resolve().parent / "fixtures" / "bl147_ap2_ap3_dirty_set.txt"
WORLDS = "Gepetto/E3/quality/worlds.py"

#: The classes of every non-test file in the package, pinned by hand: deriving
#: them from `quality_surface_class` could not notice it moving a file.
DECLARED = {
    "docs/quality/CATALOG_MAP.md": QUALITY_BOUNDED,
    "docs/quality/FACT_SHEET.md": QUALITY_BOUNDED,
    "Gepetto/E3/quality/__init__.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/catalog.py": QUALITY_CATALOG,
    # BL-147 AP-4 WO-4-C: the generated consumer map is catalog data (PL R3).
    # The class stands; BL-160 F160-01 only exempts a measured tests-only diff.
    "Gepetto/E3/quality/catalog_consumers.json": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_bootstrap.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_capabilities.py": QUALITY_CATALOG,
    # BL-182 AP-2 WO-2-C: the cohort record and DYNAMIC build checks (catalog data).
    "Gepetto/E3/quality/catalog_cohorts.py": QUALITY_CATALOG,
    # BL-182 AP-4 WO-4-A: the generated slot policy of every non-C1 binding.
    "Gepetto/E3/quality/catalog_slots.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_devinfra.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_m2.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_owners.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_s1.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_scoped.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/catalog_shared.py": QUALITY_CATALOG,
    "Gepetto/E3/quality/consumer_nodes.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/qualification.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/contracts.py": QUALITY_MACHINERY,
    "Gepetto/E3/quality/execution.py": QUALITY_MACHINERY,
    # BL-147 AP-4 WO-4-C (design §1 #3): diagnostic by construction.
    "Gepetto/E3/quality/gate_timing.py": QUALITY_BOUNDED,
    "Gepetto/E3/quality/gepetto_node_trace.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/identity.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/integration.py": QUALITY_MACHINERY,
    "Gepetto/E3/quality/member_coverage.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/node_test.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/planner.py": QUALITY_MACHINERY,
    # BL-182 AP-2 WO-2-B: slot policy + resolver, unwired; fails closed until a
    # factory consumes it (WO-2-C decides its class).
    "Gepetto/E3/quality/proof_slots.py": QUALITY_UNKNOWN,
    # BL-182 AP-10 WO-10-A: the slot delta diagnostic. Nothing imports it, but the
    # planner has no bounded class for it, so an edit fails closed like any module.
    "Gepetto/E3/quality/slot_delta.py": QUALITY_UNKNOWN,
    "Gepetto/E3/quality/source.py": QUALITY_UNKNOWN,
    WORLDS: QUALITY_DIGEST_BOUND,
    "Gepetto/E3/quality/tests/consumer_map.py": QUALITY_BOUNDED,
    "Gepetto/E3/quality/tests/catalog_map.py": QUALITY_BOUNDED,
    "Gepetto/E3/quality/repository_policy.py": QUALITY_UNKNOWN,
}

#: MUST 2. The AP-2/AP-3 commit (`ce9cf5ab`) replayed file by file under R3:
#: path -> (gate, primary reasons). Every quality path here planned T2 GLOBAL
#: before AP-4. GLOBAL means all Families plus the Full-pytest substitution.
REPLAYED = {
    "Gepetto/E3/devtools/tests/test_import_boundaries.py": ("T1", ()),
    "docs/quality/CATALOG_MAP.md": ("T1", ()),
    "docs/quality/FACT_SHEET.md": ("T1", ()),
    **{
        f"Gepetto/E3/quality/{name}.py": ("GLOBAL", ("CATALOG_CHANGE",))
        for name in (
            "catalog", "catalog_bootstrap", "catalog_capabilities", "catalog_devinfra",
            "catalog_m2", "catalog_s1", "catalog_scoped", "catalog_shared",
        )
    },
    "Gepetto/E3/quality/contracts.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    "Gepetto/E3/quality/execution.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    "Gepetto/E3/quality/tests/__init__.py": ("T1", ()),
    "Gepetto/E3/quality/tests/catalog_map.py": ("T1", ()),
    "Gepetto/E3/quality/tests/conftest.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    **{
        f"Gepetto/E3/quality/tests/test_{name}.py": ("T1", ())
        for name in (
            "bootstrap_catalog", "capability_catalog", "conftest_containment",
            "consumer_containment", "cross_domain_catalog", "dependency_worlds",
            "devinfra_catalog", "evidence_category", "evidence_proportionality",
            "m2_catalog", "member_coverage", "quality_contracts", "quality_execution",
            "quality_integration", "quality_planner", "s1_catalog",
        )
    },
    # Added, so R4 leaves it to STRUCTURAL_EXPANSION like any new file.
    "Gepetto/E3/quality/tests/test_state_bracket.py": ("GLOBAL", ("STRUCTURAL_EXPANSION",)),
    "Gepetto/E3/tests/test_write_boundary.py": ("T1", ()),
    # BL-182 WO-8-B (PL R1): its executing Family plans it, at T1, edge unread
    # (`s1.package_surface` is INCOMPLETE and swept the owner before).
    "Gepetto/EC/file_service/tests/test_package_surface.py": ("T1", ()),
    "tools/check_import_boundaries.py": ("T1", ()),
}
_KINDS = {"A": ChangeKind.ADDED, "M": ChangeKind.MODIFIED, "D": ChangeKind.DELETED}


@pytest.fixture(scope="module")
def catalog() -> EvidenceCatalog:
    return offline_catalog(execution_context())


def plan_of(catalog, *paths, kind=ChangeKind.MODIFIED):
    return plan_development(
        changeset(catalog, *(snapshot_entry(path, kind=kind) for path in paths)), catalog,
        product_root=reference().root,
    )


def is_global(catalog, plan) -> bool:
    return (
        plan.requested_gate is GateLevel.T2
        and set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        and sum(batch.provider == "full_pytest" for batch in plan.batches) == 1
    )


def primaries(plan, path=None):
    return tuple(r.code.value for r in plan.reasons if path in (None, r.affected_surface))


def runs(catalog, plan, path) -> bool:
    """Whether a selected Family's required pytest member executes `path`."""
    return any(
        path == selector_path(member.id) or path.startswith(selector_path(member.id) + "/")
        for family_id in plan.family_ids
        for member in catalog.family(family_id).members
        if member.required and member.id.startswith("pytest:")
    )


def bounded_source(catalog, path, changed=None):
    """Test the unfiltered classification rule; product audience is a separate invariant."""
    return planner._quality_bounded(catalog, planner._Surface(path, ChangeKind.MODIFIED, False),
                                    frozenset(changed or {path}), set())


class TestTheClassification:
    def test_every_non_test_file_has_its_declared_class(self):
        expected = {}
        for logical, classification in DECLARED.items():
            world, physical = maintained_location(logical)
            root = TOOL_ROOT if world == DEVINFRA else ROOT
            assert (root / physical).is_file(), (world, physical)
            expected[world + '/' + physical] = classification
            assert quality_surface_class(logical) == classification, logical
        actual = {DEVINFRA + '/' + path.relative_to(TOOL_ROOT).as_posix()
                  for path in (TOOL_ROOT / 'gepetto_devinfra/quality').glob('*.py')}
        actual |= {DEVINFRA + '/' + path.relative_to(TOOL_ROOT).as_posix()
                   for path in (TOOL_ROOT / 'docs/quality').glob('*.md')
                   if path.name in {'CATALOG_MAP.md', 'FACT_SHEET.md'}}
        actual.add(PRODUCT + '/Gepetto/E3/quality/catalog_consumers.json')
        assert actual == set(expected)

    @pytest.mark.parametrize(("path", "expected"), (
        ("Gepetto/E3/quality/tests/test_anything.py", QUALITY_BOUNDED),
        ("Gepetto/E3/quality/tests/fixtures/deep/input.json", QUALITY_BOUNDED),
        ("Gepetto/E3/quality/tests/conftest.py", QUALITY_UNKNOWN),
        ("Gepetto/E3/quality/tests/sub/conftest.py", QUALITY_UNKNOWN),
        ("Gepetto/E3/quality/new_module.py", QUALITY_UNKNOWN),
        ("Gepetto/E3/quality/catalog/new.py", QUALITY_CATALOG),
        ("Gepetto/E3/quality_other.py", None),
        ("Gepetto/E3/devtools/planner.py", None),
    ))
    def test_the_rule_for_paths_no_one_has_written_yet(self, path, expected):
        assert quality_surface_class(path) == expected


class TestGlobalOnlyWhereGateSemanticsChange:
    @pytest.mark.parametrize("path", sorted(p for p, c in DECLARED.items() if c == QUALITY_MACHINERY))
    def test_the_machinery_stays_global(self, catalog, path):
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)

    @pytest.mark.parametrize("path", sorted(p for p, c in DECLARED.items() if c == QUALITY_CATALOG))
    def test_the_catalog_stays_global(self, catalog, path):
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("CATALOG_CHANGE",)

    @pytest.mark.parametrize("path", sorted(p for p, c in DECLARED.items() if c == QUALITY_UNKNOWN))
    def test_an_unclassified_module_fails_closed(self, catalog, path):
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)

    def test_a_new_module_fails_closed(self, catalog):
        path = "Gepetto/E3/quality/new_module.py"
        plan = plan_of(catalog, path, kind=ChangeKind.ADDED)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)

    def test_the_quality_conftest_stays_global(self, catalog):
        path = "Gepetto/E3/quality/tests/conftest.py"
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)
        assert ReasonCode.GLOBAL_TEST_INFRA_CHANGE in [r.code for r in plan.secondary_reasons]
        assert set(r.code for r in plan.secondary_reasons) <= {ReasonCode.GLOBAL_TEST_INFRA_CHANGE, ReasonCode.UNMAPPED_CHANGED_PATH}

    def test_a_new_test_module_is_still_a_structural_expansion(self, catalog):
        """R4: STRUCTURAL_EXPANSION is untouched, so a new test file sweeps."""
        path = "Gepetto/E3/quality/tests/test_new.py"
        reasons, families = planner._quality_bounded(catalog, planner._Surface(path, ChangeKind.ADDED, True), frozenset({path}), set())
        assert [reason.code for reason in reasons] == [ReasonCode.STRUCTURAL_EXPANSION]
        assert not families
        assert is_global(catalog, plan_of(catalog, path, kind=ChangeKind.ADDED))


class TestTestsAndDocumentsAreBounded:
    def test_every_modified_test_module_runs_itself_and_nothing_global(self, catalog):
        tests = sorted((TOOL_ROOT / 'tests/quality').glob('test_*.py'))
        assert len(tests) > 20
        for physical in tests:
            logical = 'Gepetto/E3/quality/tests/' + physical.name
            assert maintained_location(logical) == (DEVINFRA, physical.relative_to(TOOL_ROOT).as_posix())
            reasons, families = bounded_source(catalog, logical)
            assert not reasons, logical
            assert 'dev.quality_engine_core' in {family.id for family in families}
            assert any(planner._member_covers(family, logical) for family in families)
            assert len(families) < len(catalog.families)

    def test_an_incomplete_quality_family_that_names_the_file_is_selected(self, catalog):
        reasons, families = bounded_source(catalog, 'Gepetto/E3/quality/tests/test_bootstrap_catalog.py')
        assert not reasons
        assert 'dev.quality_catalog' in {family.id for family in families}

    def test_a_fixture_is_bounded(self, catalog):
        reasons, families = bounded_source(catalog, 'Gepetto/E3/quality/tests/fixtures/node_minimal.test.cjs')
        assert not reasons
        assert 'dev.quality_engine_core' in {family.id for family in families}

    def test_the_fact_sheet_needs_no_gate(self, catalog):
        plan = plan_of(catalog, "docs/quality/FACT_SHEET.md")
        assert plan.family_ids == plan.batches == ()

    def test_the_catalog_map_runs_its_oracle_only(self, catalog):
        assert planner._document_oracle(catalog, CATALOG_MAP_PATH) == 'dev.catalog_map_consistency'
        row = catalog.declaration('dev.catalog_map_consistency', 'member', 'pytest:' + DIGEST_PIN_ORACLE)
        assert row.world == DEVINFRA
        assert (TOOL_ROOT / row.physical).is_file()
        assert 'dev.catalog_map_consistency' not in plan_of(catalog, CATALOG_MAP_PATH).family_ids


class TestWorldsIsBoundedWhileTheDigestHolds:
    def test_alone_it_runs_the_quality_suite_including_the_pin(self, catalog):
        reasons, families = bounded_source(catalog, WORLDS)
        assert not reasons
        assert 'dev.quality_engine_core' in {family.id for family in families}
        assert any(planner._member_covers(family, DIGEST_PIN_ORACLE) for family in families)

    def test_beside_a_moved_map_it_is_a_catalog_change(self, catalog):
        reasons, families = bounded_source(catalog, WORLDS, changed={WORLDS, CATALOG_MAP_PATH})
        assert [reason.code for reason in reasons] == [ReasonCode.CATALOG_CHANGE]
        assert not families

    def test_without_the_pin_oracle_in_reach_it_is_a_catalog_change(self, catalog, monkeypatch):
        monkeypatch.setattr(planner, 'DIGEST_PIN_ORACLE', 'Gepetto/E3/elsewhere/test_pin.py')
        reasons, families = bounded_source(catalog, WORLDS)
        assert [reason.code for reason in reasons] == [ReasonCode.CATALOG_CHANGE]
        assert not families



    def test_the_map_pins_the_digest_it_was_rendered_from(self):
        pinned = policy_catalog(context()).digest
        assert f"Catalog policy digest (map context): `{pinned}`" in CATALOG_MAP.read_text(encoding="utf-8")


class TestTheApTwoApThreeReplay:
    """MUST 2: the AP-2/AP-3 dirty set, bounded vs GLOBAL under the new rule."""

    @staticmethod
    def rows():
        return [
            (_KINDS[status], path)
            for status, path in (
                line.split("\t") for line in REPLAY.read_text(encoding="utf-8").replace("Gepetto/E3/quality/CATALOG_MAP.md", "docs/quality/CATALOG_MAP.md").replace("Gepetto/E3/quality/FACT_SHEET.md", "docs/quality/FACT_SHEET.md").splitlines()
            )
        ]

    def test_the_fixture_is_the_whole_commit(self):
        assert sorted(path for _, path in self.rows()) == sorted(REPLAYED)

    def test_each_file_plans_as_tabled(self, catalog):
        for kind, path in self.rows():
            world, physical = maintained_location(path)
            if world == DEVINFRA and REPLAYED[path] == ('T1', ()):
                if path == CATALOG_MAP_PATH:
                    assert planner._document_oracle(catalog, path) == 'dev.catalog_map_consistency'
                elif quality_surface_class(path) != QUALITY_BOUNDED or not path.endswith('.md'):
                    reasons, families = bounded_source(catalog, path)
                    assert not reasons and families, path
                assert not set(plan_of(catalog, path, kind=kind).family_ids) & set(SELF_TEST_FAMILY_IDS)
                continue
            plan = plan_of(catalog, path, kind=kind)
            if world == DEVINFRA and REPLAYED[path] == ('GLOBAL', ('STRUCTURAL_EXPANSION',)):
                reasons, families = planner._quality_bounded(catalog, planner._Surface(path, kind, True), frozenset({path}), set())
                assert [reason.code for reason in reasons] == [ReasonCode.STRUCTURAL_EXPANSION]
                assert not families and is_global(catalog, plan)
                continue
            gate = 'GLOBAL' if is_global(catalog, plan) else plan.requested_gate.value
            assert (gate, primaries(plan)) == REPLAYED[path], path

    def test_the_whole_set_is_still_global(self, catalog):
        """It changed the catalog and the machinery, so R3 bounds nothing of it."""
        plan = plan_development(
            changeset(catalog, *(snapshot_entry(p, kind=k) for k, p in self.rows())), catalog,
            product_root=reference().root,
        )
        assert is_global(catalog, plan)

@pytest.mark.parametrize('logical,physical', [
    ('Gepetto/E3/quality/tests/consumer_map.py','gepetto_devinfra/quality/consumer_map.py'),
    ('Gepetto/E3/quality/tests/catalog_map.py','gepetto_devinfra/quality/catalog_map.py'),
    (DIGEST_PIN_ORACLE,'tests/quality/test_catalog_map.py'),
])
def test_logical_selector_resolves_final_physical_location(logical,physical):
    assert maintained_location(logical) == (DEVINFRA,physical)
    assert (TOOL_ROOT / physical).is_file()
