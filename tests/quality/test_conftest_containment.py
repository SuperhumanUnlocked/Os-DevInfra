"""BL-147 AP-1: an unmapped nested conftest is contained by a complete owner.

A conftest acts on the tests under its own directory. When a complete owner's
boundary holds that whole directory, the owner's containment already executes
every node the file can reach, because completeness is the promise that nothing
collected under the prefix is unowned. Measured before the rule:
`Gepetto/M2/tests/conftest.py` planned GLOBAL over 96 Families under a boundary
`test_m2_catalog.py::TestM2CompletenessPartition` proves complete.

Everything that cannot be shown contained keeps the old answer, and each such
case is pinned here. Deliberately no `conftest.py` of its own: a new one would
be exactly the surface this module is about.
"""

from __future__ import annotations
from tests.quality import guard_additions
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

from tests.catalog_fixture import replace

import pytest

from tests.quality import PYTHON_CHANGE_FAMILIES, owner_sweep_family_ids

from gepetto_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    EvidenceCatalog,
    ExecutionContext,
    GateLevel,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    representative_catalog,
)
from gepetto_devinfra.quality.catalog import OwnerBoundary
from gepetto_devinfra.quality.member_coverage import member_selector

M2_CONFTEST = "Gepetto/M2/tests/conftest.py"
REGISTRY_CONFTEST = "Gepetto/EC/registry/tests/conftest.py"
# BL-147 AP-2: S1 earned `complete=True`, so its conftest is contained too.
S1_CONFTEST = "Gepetto/EC/file_service/tests/conftest.py"
# BL-152 shape: a new package ships its own conftest.
NEW_M2_CONFTEST = "Gepetto/M2/newpkg/tests/conftest.py"

# BL-147 AP-1b: a GLOBAL plan runs the Assessment world in its own batch.
GLOBAL_PROVIDERS = {"full_pytest", "pytest", "node_test", "pytest_assessment"}


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1",
        worktree_identity=r"D:\Gepetto_Os",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX1/ClaudeCode",
        serialized=False,
    )


@pytest.fixture
def catalog() -> EvidenceCatalog:
    return representative_catalog(context())


def plan(catalog: EvidenceCatalog, path: str, kind: ChangeKind = ChangeKind.MODIFIED):
    deleted = kind is ChangeKind.DELETED
    entry = SnapshotEntry(
        path=path,
        area=SnapshotArea.WORKTREE,
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
    )
    return plan_development(
        ChangeSet.create(
            base_identity="base:conftest",
            head_identity="head:conftest",
            entries=(entry,),
            catalog_digest=catalog.digest,
        ),
        catalog,
         product_root=reference().root,
     )


def providers(result) -> set[str]:
    return {batch.provider for batch in result.batches}


def reasons(result) -> tuple[tuple[ReasonCode, str], ...]:
    return tuple((reason.code, reason.affected_surface) for reason in result.reasons)


def assert_global(catalog: EvidenceCatalog, result, path: str, code: ReasonCode) -> None:
    assert result.requested_gate is GateLevel.T2
    assert set(result.family_ids) == {family.id for family in product_catalog(catalog).families}
    assert providers(result) == GLOBAL_PROVIDERS
    assert reasons(result) == ((code, path),)


def with_boundaries(catalog: EvidenceCatalog, boundaries) -> EvidenceCatalog:
    return fixture_catalog(
        catalog.schema_version,
        catalog.families,
        catalog.provider_contexts,
        tuple(boundaries),
        catalog.irrelevant_surfaces,
        catalog.machine_consumed_documents,
    )


class TestCompleteOwnerContains:
    @pytest.mark.parametrize("path,owner,kind", (
        (M2_CONFTEST, "M2", ChangeKind.MODIFIED),
        (NEW_M2_CONFTEST, "M2", ChangeKind.ADDED),
        (M2_CONFTEST, "M2", ChangeKind.DELETED),
        (REGISTRY_CONFTEST, "EC.Registry", ChangeKind.MODIFIED),
        (S1_CONFTEST, "S1", ChangeKind.MODIFIED),
        ("Gepetto/E3/devtools/tests/conftest.py", "E3.DevTools", ChangeKind.MODIFIED),
    ))
    def test_the_owner_contains_it(self, catalog, path, owner, kind):
        boundary = catalog.boundary(owner)
        assert boundary.complete is True
        result = plan(catalog, path, kind)
        assert result.requested_gate is GateLevel.T2
        # BL-147 AP-4 WO-4-C (PL R3): plus the consumer-map parity every `.py`
        # change selects (and since BL-168 F168-21 the ENV-registration scan);
        # a conftest imports nothing the map would close over.
        assert set(result.family_ids) == set(owner_sweep_family_ids(catalog, owner)) | (
            PYTHON_CHANGE_FAMILIES
        ) | guard_additions(catalog,path)
        # Contained, never substituted: plain pytest, plus the Assessment world's
        # batch when the owner binds a caller suite that lives there (BL-147 AP-1b;
        # EC.Registry does, for `test_method_v2_runner.py`).
        world = {
            member.provider
            for family_id in boundary.blocking_family_ids
            for member in catalog.family(family_id).members
            if member.required and member.provider == "pytest_assessment"
        }
        assert providers(result) == {"pytest"} | world
        assert reasons(result) == ((ReasonCode.INCOMPLETE_EDGE, path),)

    @pytest.mark.parametrize("path", (M2_CONFTEST, REGISTRY_CONFTEST, S1_CONFTEST))
    def test_every_selector_under_the_directory_is_executed(self, catalog, path):
        """The soundness half. Any required pytest selector of ANY Family that
        lies under the conftest's directory is bound by the contained plan,
        itself or through a selector that covers it."""
        directory = path.rsplit("/", 1)[0] + "/"
        result = plan(catalog, path)
        bound = {
            member_selector(reference.member_id)
            for batch in result.batches for reference in batch.members
        }
        under = {
            member_selector(member.id)
            for family in catalog.families for member in family.members
            if member.required and member.provider.startswith("pytest")
            and member_selector(member.id).startswith(directory)
        }
        assert under, f"nothing under {directory}; the check would be vacuous"
        uncovered = sorted(
            selector for selector in under
            if not any(
                selector == owner or selector.startswith(owner + "::")
                or selector.startswith(owner + "/")
                for owner in bound
            )
        )
        assert uncovered == []

    def test_the_rule_is_what_changed(self, catalog):
        """Fail-closed proof: the same file under the same owner, with only
        `complete` flipped, still sweeps."""
        incomplete = with_boundaries(catalog, (
            replace(b, complete=False) if b.owner == "M2" else b
            for b in catalog.owner_boundaries
        ))
        assert_global(
            incomplete, plan(incomplete, M2_CONFTEST), M2_CONFTEST,
            ReasonCode.GLOBAL_TEST_INFRA_CHANGE,
        )


class TestEverythingElseStaysGlobal:
    def test_the_root_conftest(self, catalog):
        assert_global(
            catalog, plan(catalog, "conftest.py"), "conftest.py",
            ReasonCode.GLOBAL_TEST_INFRA_CHANGE,
        )

    def test_a_conftest_under_no_owner(self, catalog):
        path = "docs/conftest.py"
        assert catalog.owner_for_path(path) is None
        assert_global(catalog, plan(catalog, path), path, ReasonCode.GLOBAL_TEST_INFRA_CHANGE)

    @pytest.mark.parametrize("path", (
        "Gepetto/Epoptis/dependency_reporting/tests/conftest.py",
        "Gepetto/Epoptis/dependency_reporting/live_tests/conftest.py",
    ))
    def test_a_conftest_under_an_incomplete_owner(self, catalog, path):
        owner = catalog.owner_for_path(path)
        assert owner is not None and catalog.boundary(owner).complete is False
        assert_global(catalog, plan(catalog, path), path, ReasonCode.GLOBAL_TEST_INFRA_CHANGE)

    def test_the_quality_package_keeps_its_own_reason(self, catalog):
        path = "Gepetto/E3/quality/tests/conftest.py"
        result = plan(catalog, path)
        assert result.requested_gate is GateLevel.T2
        assert set(result.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert {reason.code for reason in result.reasons} == {ReasonCode.SHARED_GLOBAL_SURFACE}

    def test_a_foreign_owner_nested_inside_the_directory(self, catalog):
        """The owner's containment would not reach tests another owner holds
        below the conftest, so a nested foreign prefix sweeps."""
        donor = catalog.family("m2.action_vocabulary")
        nested = replace(donor, id="nested.fixture", owner="Nested",
                         triggers=("Gepetto/M2/tests/nested/**",))
        extended = fixture_catalog(
            catalog.schema_version,
            catalog.families + (nested,),
            catalog.provider_contexts,
            catalog.owner_boundaries + (OwnerBoundary(
                "Nested", ("Gepetto/M2/tests/nested/",), ("nested.fixture",), (), True,
            ),),
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        assert_global(
            extended, plan(extended, M2_CONFTEST), M2_CONFTEST,
            ReasonCode.GLOBAL_TEST_INFRA_CHANGE,
        )

    def test_a_family_outside_the_blocking_set_names_the_file(self, catalog):
        """A foreign Family that names the conftest is a consumer the owner's
        containment would not run."""
        foreign = catalog.family("mk.governance_authority")
        assert foreign.id not in catalog.boundary("M2").blocking_family_ids
        named = replace(foreign, triggers=foreign.triggers + (M2_CONFTEST,))
        extended = fixture_catalog(
            catalog.schema_version,
            tuple(named if f.id == foreign.id else f for f in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        assert_global(
            extended, plan(extended, M2_CONFTEST), M2_CONFTEST,
            ReasonCode.GLOBAL_TEST_INFRA_CHANGE,
        )
