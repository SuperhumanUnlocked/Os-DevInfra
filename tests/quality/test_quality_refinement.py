"""BL-147 AP-4 R3: `os_organism/E3/quality/**` forces GLOBAL only where gate
semantics change.

Before AP-4 every path under the package was SHARED_GLOBAL_SURFACE before a
trigger was read, so every AP of BL-147 planned GLOBAL for editing a test. The
classes are now declared (`planner.quality_surface_class`) and each has a
fixture here; the last class proves the AP-2/AP-3 commit replayed under the
rule, which is the table the WO asked for.
"""

from __future__ import annotations

from tests.product_reference import reference

from pathlib import Path

import pytest

from os_devinfra.quality import (
    ChangeKind,
    EvidenceCatalog,
    GateLevel,
    ReasonCode,
    plan_development,
)
from os_devinfra.quality.contracts import selector_path
from os_devinfra.quality.planner import (
    QUALITY_CATALOG,
    QUALITY_UNKNOWN,
    quality_surface_class,
)
from tests.quality.test_quality_planner import (
    changeset,
    execution_context,
    snapshot_entry,
)
from tests.catalog_support import offline_catalog

from os_devinfra.quality.repository_policy import (
    DEVINFRA,
    maintained_location,
    product_catalog,
    SELF_TEST_FAMILY_IDS,
)
TOOL_ROOT = Path(__file__).resolve().parents[2]
REPLAY = Path(__file__).resolve().parent / "fixtures" / "bl147_ap2_ap3_dirty_set.txt"
#: The classes of the package paths a candidate can hold, pinned by hand: deriving
#: them from `quality_surface_class` could not notice it moving a file. BL-205
#: WO-X-7d: only the committed consumer map remains a Product path under the
#: logical quality root; the legacy module names of the DevInfra package (no
#: plannable Product ref holds them, no planner input carries them) are gone.
DECLARED = {
    # BL-147 AP-4 WO-4-C: the generated consumer map is catalog data (PL R3).
    # The class stands; BL-160 F160-01 only exempts a measured tests-only diff.
    "os_organism/E3/quality/catalog_consumers.json": QUALITY_CATALOG,
    # Bounded until BL-206 AP-B3 (PL E40): the module lives in the export now, so
    # under the logical root it is UNKNOWN like any other non-catalog path.
    "os_organism/E3/quality/gate_timing.py": QUALITY_UNKNOWN,
}

#: MUST 2. The AP-2/AP-3 commit (`ce9cf5ab`) replayed file by file under R3:
#: path -> (gate, primary reasons). Every quality path here planned T2 GLOBAL
#: before AP-4. GLOBAL means all Families plus the Full-pytest substitution.
#: The package's `tests/` paths moved into the export (BL-206 AP-B3, PL E40): no
#: Product Family names them, so they plan SHARED_GLOBAL_SURFACE, as they did
#: through the retired bounded class.
REPLAYED = {
    "os_organism/E3/devtools/tests/test_import_boundaries.py": ("T1", ()),
    "docs/quality/CATALOG_MAP.md": ("T1", ()),
    "docs/quality/FACT_SHEET.md": ("T1", ()),
    **{
        f"os_organism/E3/quality/{name}.py": ("GLOBAL", ("CATALOG_CHANGE",))
        for name in (
            "catalog", "catalog_bootstrap", "catalog_capabilities", "catalog_devinfra",
            "catalog_m2", "catalog_s1", "catalog_scoped", "catalog_shared",
        )
    },
    "os_organism/E3/quality/contracts.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    "os_organism/E3/quality/execution.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    "os_organism/E3/quality/tests/__init__.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    "os_organism/E3/quality/tests/catalog_map.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    "os_organism/E3/quality/tests/conftest.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    **{
        f"os_organism/E3/quality/tests/test_{name}.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",))
        for name in (
            "bootstrap_catalog", "capability_catalog", "conftest_containment",
            "consumer_containment", "cross_domain_catalog", "dependency_worlds",
            "devinfra_catalog", "evidence_category", "evidence_proportionality",
            "m2_catalog", "member_coverage", "quality_contracts", "quality_execution",
            "quality_integration", "quality_planner", "s1_catalog",
        )
    },
    # Added: STRUCTURAL_EXPANSION is among its secondaries (below).
    "os_organism/E3/quality/tests/test_state_bracket.py": ("GLOBAL", ("SHARED_GLOBAL_SURFACE",)),
    # A DevInfra drill under its legacy logical path: no Product Family runs it, so
    # its owner's INCOMPLETE edge sweeps. The table read "T1" while this row was
    # checked against the retired bounded rule instead of its plan (PL E40).
    "os_organism/E3/tests/test_write_boundary.py": ("GLOBAL", ("INCOMPLETE_EDGE",)),
    # BL-182 WO-8-B (PL R1): its executing Family plans it, at T1, edge unread
    # (`s1.package_surface` is INCOMPLETE and swept the owner before).
    "os_organism/EC/file_service/tests/test_package_surface.py": ("T1", ()),
    "tools/check_import_boundaries.py": ("T1", ()),
}
#: PL E40: the secondaries a non-catalog path under the logical quality root
#: carries -- the ordinary rules, reported under SHARED_GLOBAL_SURFACE -- stated
#: per kind for the replayed `tests/` paths: a conftest adds its own GLOBAL, an
#: added `.py` its STRUCTURAL_EXPANSION.
QUALITY_TESTS_SECONDARIES = {
    "modified": ("UNMAPPED_CHANGED_PATH",),
    "added": ("STRUCTURAL_EXPANSION", "UNMAPPED_CHANGED_PATH"),
    "conftest": ("GLOBAL_TEST_INFRA_CHANGE", "UNMAPPED_CHANGED_PATH"),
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


def secondaries(plan, path=None):
    return tuple(sorted(r.code.value for r in plan.secondary_reasons if path in (None, r.affected_surface)))


def runs(catalog, plan, path) -> bool:
    """Whether a selected Family's required pytest member executes `path`."""
    return any(
        path == selector_path(member.id) or path.startswith(selector_path(member.id) + "/")
        for family_id in plan.family_ids
        for member in catalog.family(family_id).members
        if member.required and member.id.startswith("pytest:")
    )


class TestTheClassification:

    # Synthetic paths: no repository holds them; each stands for a file a
    # candidate could add under the logical quality root (BL-205 WO-X-7d).
    @pytest.mark.parametrize(("path", "expected"), (
        ("os_organism/E3/quality/tests/test_anything.py", QUALITY_UNKNOWN),
        ("os_organism/E3/quality/tests/fixtures/deep/input.json", QUALITY_UNKNOWN),
        ("os_organism/E3/quality/tests/conftest.py", QUALITY_UNKNOWN),
        ("os_organism/E3/quality/tests/sub/conftest.py", QUALITY_UNKNOWN),
        ("os_organism/E3/quality/new_module.py", QUALITY_UNKNOWN),
        ("os_organism/E3/quality/catalog/new.py", QUALITY_CATALOG),
        ("os_organism/E3/quality_other.py", None),
        ("os_organism/E3/devtools/planner.py", None),
    ))
    def test_the_rule_for_paths_no_one_has_written_yet(self, path, expected):
        assert quality_surface_class(path) == expected


class TestGlobalOnlyWhereGateSemanticsChange:
    @pytest.mark.parametrize("path", sorted(p for p, c in DECLARED.items() if c == QUALITY_CATALOG))
    def test_the_catalog_stays_global(self, catalog, path):
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("CATALOG_CHANGE",)

    # MODIFIED keeps the case of a module a candidate already holds (BL-205
    # WO-X-7d: it replaces the legacy module names no candidate can carry).
    @pytest.mark.parametrize("kind", (ChangeKind.ADDED, ChangeKind.MODIFIED), ids=lambda k: k.value)
    def test_a_new_module_fails_closed(self, catalog, kind):
        path = "os_organism/E3/quality/new_module.py"  # synthetic
        plan = plan_of(catalog, path, kind=kind)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)

    def test_the_quality_conftest_stays_global(self, catalog):
        path = "os_organism/E3/quality/tests/conftest.py"
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)
        assert ReasonCode.GLOBAL_TEST_INFRA_CHANGE in [r.code for r in plan.secondary_reasons]
        assert set(r.code for r in plan.secondary_reasons) <= {ReasonCode.GLOBAL_TEST_INFRA_CHANGE, ReasonCode.UNMAPPED_CHANGED_PATH}

    def test_a_new_test_module_is_shared_global(self, catalog):
        """PL E40: a new file under the package's `tests/` plans T2 GLOBAL,
        SHARED_GLOBAL_SURFACE; R4's STRUCTURAL_EXPANSION is among its secondaries."""
        path = "os_organism/E3/quality/tests/test_new.py"
        plan = plan_of(catalog, path, kind=ChangeKind.ADDED)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)
        assert secondaries(plan) == ("STRUCTURAL_EXPANSION", "UNMAPPED_CHANGED_PATH")


class TestFormerlyBoundedPathsAreShared:
    """PL E40: the quality tests and their fixtures live in the export; the
    DevInfra Families that name them there are no Product evidence, so a
    candidate's path under the logical root plans SHARED_GLOBAL_SURFACE."""

    @pytest.mark.parametrize(("path", "self_test"), (
        ("os_organism/E3/quality/tests/test_bootstrap_catalog.py", "dev.quality_catalog"),
        ("os_organism/E3/quality/tests/fixtures/node_minimal.test.cjs", "dev.quality_engine_core"),
    ))
    def test_a_test_or_fixture_is_shared_global(self, catalog, path, self_test):
        plan = plan_of(catalog, path)
        assert is_global(catalog, plan)
        assert primaries(plan) == ("SHARED_GLOBAL_SURFACE",)
        assert secondaries(plan) == ("UNMAPPED_CHANGED_PATH",)
        assert self_test not in plan.family_ids


class TestTheApTwoApThreeReplay:
    """MUST 2: the AP-2/AP-3 dirty set, bounded vs GLOBAL under the new rule."""

    @staticmethod
    def rows():
        return [
            (_KINDS[status], path)
            for status, path in (
                line.split("\t") for line in REPLAY.read_text(encoding="utf-8").replace("os_organism/E3/quality/CATALOG_MAP.md", "docs/quality/CATALOG_MAP.md").replace("os_organism/E3/quality/FACT_SHEET.md", "docs/quality/FACT_SHEET.md").splitlines()
            )
        ]

    def test_each_file_plans_as_tabled(self, catalog):
        for kind, path in self.rows():
            world, _physical = maintained_location(path)
            plan = plan_of(catalog, path, kind=kind)
            if world == DEVINFRA:
                assert not set(plan.family_ids) & set(SELF_TEST_FAMILY_IDS), path
            gate = 'GLOBAL' if is_global(catalog, plan) else plan.requested_gate.value
            assert (gate, primaries(plan)) == REPLAYED[path], path
            if path.startswith("os_organism/E3/quality/tests/"):
                case = ("conftest" if path.endswith("/conftest.py")
                        else "added" if kind is ChangeKind.ADDED else "modified")
                assert secondaries(plan) == QUALITY_TESTS_SECONDARIES[case], path

    def test_the_whole_set_is_still_global(self, catalog):
        """It changed the catalog and the machinery, so R3 bounds nothing of it."""
        plan = plan_development(
            changeset(catalog, *(snapshot_entry(p, kind=k) for k, p in self.rows())), catalog,
            product_root=reference().root,
        )
        assert is_global(catalog, plan)


# `CONSUMER_MAP_GENERATOR` (`catalog_devinfra.py`) is a live `dev.quality_engine_core`
# trigger under its legacy logical id; the catalog projects it onto the module that
# exists. Its sibling `catalog_map.py` had no caller and left (BL-205 WO-X-7d).
@pytest.mark.parametrize('logical,physical', [
    ('os_organism/E3/quality/tests/consumer_map.py','os_devinfra/quality/consumer_map.py'),
])
def test_logical_selector_resolves_final_physical_location(logical,physical):
    assert maintained_location(logical) == (DEVINFRA,physical)
    assert (TOOL_ROOT / physical).is_file()
