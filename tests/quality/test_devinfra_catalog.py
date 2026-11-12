"""Adversarial proofs for the frozen E3 Development-Infrastructure catalog."""

from __future__ import annotations
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from functools import cache

from tests.product_reference import reference as product_inputs
from gepetto_devinfra.quality import catalog as catalog_module

import os
import subprocess
import sys
from tests.catalog_fixture import replace
from pathlib import Path

import pytest

from gepetto_devinfra.devtools.dep_surface import DEPENDENCY_CONTRACT_FILES
from gepetto_devinfra.quality import (
    DEV_INFRA_FAMILY_IDS,
    SCOPED_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    EvidencePlan,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRole,
    ObservationScope,
    PlanLifecycle,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    serialize,
    validate_development_plan,
)
from gepetto_devinfra.quality import execution as execution_module
from gepetto_devinfra.quality.catalog_devinfra import (
    DEPENDENCY_CONTRACT_TRIGGERS,
    DEPENDENCY_DRILLS,
    DEV_LANES_CONTROLLER,
    DEV_LANES_DEPENDENCY,
    DEV_LANES_FACT_SHEET_TESTS,
    DEV_LANES_FORBIDDEN,
    DEV_LANES_GATE,
    DEV_LANES_HARNESS,
    DEV_LANES_MATRIX_MODULES,
    DEV_LANES_MUTATION,
    DEV_LANES_STATE,
)
from gepetto_devinfra.quality.catalog_scoped import (
    DRILL_FAMILIES,
    DRILL_MODULES,
    HOOK_DRILLS,
    LOCKFILES,
    WRITE_BOUNDARY_MODULE,
    WRITE_BOUNDARY_ORACLE,
    WRITE_BOUNDARY_SENTINEL,
)
from gepetto_devinfra.quality.contracts import trigger_matches
from tests.catalog_fixture import with_projected_hook_drills
from gepetto_devinfra.quality.worlds import DependencyDeltas
from tests.quality import (
    planned_with_additions,
    assert_boundary_shape,
    assert_catalog_owners,
    assert_global_substitution_shape,
    marker_exempt_members,
)
from gepetto_devinfra.quality.worlds import pytest_provider_for
from tests.catalog_support import offline_catalog, reference_catalog, slot_member_ids, slot_of

#: BL-147 AP-3: the eight verb-script drill Families that replaced
#: `dev.lifecycle_drill_surface`, and the module each one binds.
DRILL_FAMILY_IDS: tuple[str, ...] = tuple(sorted(spec[0] for spec in DRILL_FAMILIES))
DRILL_MODULE_OF: dict[str, str] = {spec[0]: spec[1] for spec in DRILL_FAMILIES}


def drill_families_triggered_by(catalog, path: str) -> tuple[str, ...]:
    return tuple(sorted(
        family_id for family_id in DRILL_FAMILY_IDS
        if any(trigger_matches(t, path) for t in catalog.family(family_id).triggers)
    ))


EXPECTED_IDS = (
    "dev.lane_provenance",
    "dev.shell_python_identity",
    "dev.gate_declaration",
    "dev.basetemp_privilege_isolation",
    "dev.run_result_contract",
    "dev.dependency_surface_preflight",
    "dev.environment_mutation",
    "dev.integration_candidate_state_machine",
    "dev.gate_evidence_verified",
    "dev.mutation_sentinel",
    "dev.lanes_fact_sheet_consistency",
    "dev.catalog_map_consistency",
    "dev.mirror_parity",
    "dev.bound_export_execution",
    "dev.t0_parallel_policy",
    "dev.quality_engine_core",
    "dev.quality_catalog",
    "dev.quality_gate_timing",
    "dev.quality_node_trace",
    "dev.worktree_mode_observation",
    "dev.dev_binary_channel",
    "dev.release_tooling",
)


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=False,
    )


@pytest.fixture
def catalog() -> EvidenceCatalog:
    return offline_catalog(context())


def entry(
    path: str,
    *,
    kind: ChangeKind = ChangeKind.MODIFIED,
    old_path: str | None = None,
) -> SnapshotEntry:
    deleted = kind is ChangeKind.DELETED
    return SnapshotEntry(
        path=path,
        area=(
            SnapshotArea.UNTRACKED if kind is ChangeKind.UNTRACKED
            else SnapshotArea.WORKTREE
        ),
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:devinfra",
        head_identity="head:devinfra",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


def complete_e3_boundary(catalog: EvidenceCatalog) -> EvidenceCatalog:
    return fixture_catalog(
        catalog.schema_version,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=True) if boundary.owner == "E3" else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
        catalog.machine_consumed_documents,
    )


class TestDevInfraFamilies:
    def test_result_contract_owns_bounded_output_and_all_status_renderers(self, catalog):
        family = catalog.family("dev.run_result_contract")
        assert "Bounded test diagnostics" in family.property
        assert "semantic status colors" in family.property
        assert set(family.triggers) == {
            "tools/lane-exec.ps1", "tools/dev-lanes.core.ps1", "tools/dev-lanes.integrate.ps1",
            "Gepetto/E3/devtools/tests/test_lane_exec.py",
        }
        assert {member.id for member in family.members} == {
            "pytest:Gepetto/E3/devtools/tests/test_lane_exec.py::TestResultContract",
            "pytest:Gepetto/E3/devtools/tests/test_lane_exec.py::TestBoundedTestOutput",
        }
        assert all(member.required and member.provider == "pytest" for member in family.members)

    def test_exact_frozen_dev_infra_family_set_and_e3_ownership(self, catalog):
        # Twelve until BL-138 AP-3.2 WO-3 added `dev.ownership_ratchet`; fourteen
        # since AP-3b WO-8 added `dev.mirror_parity`, which owns the AP-4 mirror
        # guard that until then was owned and triggered by nothing. The list is the
        # pin; the count is a duplicate guard on it.
        assert DEV_INFRA_FAMILY_IDS == EXPECTED_IDS
        # Sixteen since BL-138 AP-3c WO-5: `dev.t0_parallel_policy` takes back
        # the twelve cases AP-6 WO-4 parked in `TestBasetempCollisions` (F138-07),
        # and `dev.quality_engine_surface` claims the 595 engine nodes that ran
        # under every sweep and were attested by nothing.
        # Seventeen since BL-138 AP-7b: `dev.worktree_mode_observation` names the
        # one thing a snapshot claims about the machine rather than about content
        # -- the Git file mode it derives from live inode state.
        # AP-2 adds the dedicated validated catalog-map oracle.
        # Nineteen since BL-161 AP-1b: `dev.dev_binary_channel` claims
        # `tools/fetch_dev_binaries.py` and `tools/bin/manifest.toml`, the last
        # unclaimed corner of `tools/` and the one deciding whether an executed
        # binary is the artifact its audited digest names.
        # Eighteen since BL-147 AP-2: `dev.child_sequencing` merged into
        # `dev.shell_python_identity` (same triggers, its oracle node inside
        # `TestWrapperContract`, carried over by name).
        # Twenty-two since BL-147 AP-3: `dev.quality_engine_surface` split into
        # five module-aligned Families. Twenty-three since BL-147 AP-4 WO-4-C:
        # `dev.consumer_map_parity` pins the generated consumer map (PL R3).
        # Twenty-four since BL-162 AP-3 WO-3-B1: `dev.release_tooling` claims
        # `tools/release/**`, the materializer of release roots.
        # 24 -> 23: `dev.ownership_ratchet` retired into the T3 inventory rules.
        # 23 -> 22 at BL-163 AP-5: `dev.consumer_map_parity` retired into the
        # planner's map-freshness check (E1).
        # 22 -> 21 at BL-178 WO-1h-A: `dev.quality_engine_tests` folded into
        # `dev.quality_engine_core` (same suite, F178-14).
        # 21 -> 22 at BL-178 WO-1h-B: `dev.bound_export_execution` owns the last
        # two unclaimed self-test modules.
        assert len(DEV_INFRA_FAMILY_IDS) == len(set(DEV_INFRA_FAMILY_IDS)) == 22
        assert all(catalog.family(family_id).owner == "E3" for family_id in EXPECTED_IDS)
        assert_catalog_owners(catalog)

    def test_every_required_member_resolves_to_current_evidence(self, catalog):
        for family_id in DEV_INFRA_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.property and family.triggers
            for member in (member for member in family.members if member.required):
                selector = member.id.split(":", 1)[1]
                # File, directory, or `<file>::<test>` node id -- the three shapes
                # the scoped proof below already accepts. `is_file` until BL-138
                # AP-3c WO-5, when `dev.quality_engine_surface` took the whole
                # `E3/quality/tests` directory as one member, so an engine test
                # added later is claimed without a catalog edit.
                from gepetto_devinfra.quality.repository_policy import PRODUCT
                from tests.process_support import TOOL_ROOT
                declaration=catalog.declaration(family.id,"member",member.id)
                root=product_inputs().root if declaration.world==PRODUCT else TOOL_ROOT
                assert (root/declaration.physical.partition("::")[0]).exists(), (family.id, member.id)

    def test_only_basetemp_evidence_requires_elevated_context(self, catalog):
        elevated = [
            (family.id, member)
            for family in catalog.families
            for member in family.members
            if member.provider == "pytest_elevated"
        ]
        assert [(family_id, member.id) for family_id, member in elevated] == [(
            "dev.basetemp_privilege_isolation",
            "pytest-elevated:Gepetto/E3/devtools/tests/test_lane_exec.py::TestBasetempOwnership",
        )]
        assert catalog.provider_context("pytest_elevated").privilege is PrivilegeLevel.ELEVATED
        assert catalog.provider_context("pytest").privilege is PrivilegeLevel.STANDARD

    def test_standard_only_evidence_stays_on_standard_provider(self, catalog):
        for family_id in DEV_INFRA_FAMILY_IDS:
            family = catalog.family(family_id)
            if family_id == "dev.basetemp_privilege_isolation":
                continue
            assert {member.provider for member in family.members if member.required} == {"pytest"}
        # The invariant, not a census: exactly one member of the one Family that
        # needs elevation runs elevated, and every other member of it is
        # standard. Counting the standard members instead pinned the Family's
        # size, so BL-138 adding `TestLaneConsistency` failed a test about
        # providers for a reason that had nothing to do with providers.
        members = catalog.family("dev.basetemp_privilege_isolation").members
        providers = [member.provider for member in members if member.required]
        assert providers.count("pytest_elevated") == 1
        assert set(providers) == {"pytest", "pytest_elevated"}

    def test_gate_declaration_and_verified_evidence_are_distinct(self, catalog):
        declaration = catalog.family("dev.gate_declaration")
        verified = catalog.family("dev.gate_evidence_verified")
        assert declaration.id != verified.id
        assert declaration.property != verified.property
        assert declaration.members != verified.members

    def test_mutation_sentinel_covers_post_evidence_dirty_state(self, catalog):
        family = catalog.family("dev.mutation_sentinel")
        assert family.owner == "E3"
        assert "after evidence invalidates verification" in family.property
        # The T3 fingerprint module is in the trigger set: the candidate
        # identity the sentinel compares against is computed there, so a change to
        # it can move the very value that decides whether verify still holds.
        assert family.triggers == tuple(sorted((
            *DEV_LANES_CONTROLLER,
            DEV_LANES_HARNESS,
            DEV_LANES_MUTATION,
            "Gepetto/E3/quality/integration.py",
        )))
        assert {member.id.removeprefix("pytest:").rpartition("::")[2] for member in family.members} == {
            "TestVerifyGuards", "TestVerifyGuardsContinued", "TestCanonicalCandidateFingerprint",
        }


class TestDevInfraPlanning:
    def test_unowned_controller_wrapper_fails_closed(self, catalog):
        plan=plan_development(changeset(catalog,entry('tools/dev-lanes.ps1')),catalog,product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert ReasonCode.INCOMPLETE_EDGE in {r.code for r in plan.reasons}
        assert set(plan.family_ids)=={f.id for f in product_catalog(catalog).families}

    def test_unowned_lane_wrapper_fails_closed(self, catalog):
        plan=plan_development(changeset(catalog,entry('tools/lane-exec.ps1')),catalog,product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert ReasonCode.INCOMPLETE_EDGE in {r.code for r in plan.reasons}
        assert set(plan.family_ids)=={f.id for f in product_catalog(catalog).families}

    def test_incomplete_unknown_and_structural_impact_broaden_safely(self, catalog):
        # The dependency-surface edge is closed, so the surface that used to
        # stand for INCOMPLETE here is now bounded. The unmapped neighbour below
        # is what still proves the fail-closed path.
        incomplete_path = "Gepetto/Epoptis/dep_surface.py"
        incomplete = plan_development(changeset(catalog, entry(incomplete_path)), catalog, product_root=product_inputs().root)
        assert incomplete.requested_gate is GateLevel.T2
        assert not set(incomplete.family_ids)&{'dev.dependency_surface_preflight','dev.catalog_map_consistency'}
        assert any(b.provider=='full_pytest' for b in incomplete.batches)

        unknown_path = "Gepetto/Epoptis/new_guard.py"
        unknown = plan_development(changeset(catalog, entry(unknown_path)), catalog, product_root=product_inputs().root)
        assert unknown.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in unknown.reasons) == (ReasonCode.INCOMPLETE_EDGE,)

        structural_path = "tools/provider/new_tool.ps1"
        structural = plan_development(changeset(
            catalog, entry(structural_path, kind=ChangeKind.ADDED)
        ), catalog, product_root=product_inputs().root)
        assert structural.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in structural.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )
        for plan in (unknown, structural):
            assert {batch.provider for batch in plan.batches} == {
                "full_pytest", "node_test", "pytest_assessment"
            }
            assert_global_substitution_shape(catalog, plan)

    def test_owner_containment_requires_complete_e3_boundary(self, catalog):
        path = "tools/legacy_helper.ps1"
        global_plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert global_plan.requested_gate is GateLevel.T2
        assert set(global_plan.family_ids) == {family.id for family in product_catalog(catalog).families}

        complete = complete_e3_boundary(catalog)
        contained = plan_development(changeset(complete, entry(path)), complete, product_root=product_inputs().root)
        assert contained.requested_gate is GateLevel.T2
        # Plus the hygiene Family, which every `.ps1` edit selects as a kind of file.
        assert set(contained.family_ids) == set(product_catalog(complete).boundary("E3").blocking_family_ids) | {"e3_devtools.repository_hygiene"}
        # BL-147 AP-1b: the E3 boundary blocks on the assessment Families, which
        # run in their own dependency world.
        assert {batch.provider for batch in contained.batches} == {
            "pytest", "pytest_assessment"
        }
        assert not any(batch.provider == "full_pytest" for batch in contained.batches)


class TestDependencyContractMapping:
    """BL-132 AP-8 F10. The dependency-contract artifacts are triggers, not just
    the tooling that detects them.

    What these assertions protect is a *bounded* plan, not a *small* one. The two
    Families named here prove that the dependency-maintenance control surface and
    all three uv worlds still read consistently. They prove nothing about whether the
    versions a lock moved are safe for their consumers: that breadth comes from
    the dependency-change process and the Test Scope Envelope it gets approved,
    never from the changed path.
    """

    # BL-147 AP-1b: the Assessment Center's world is the third.
    LOCKFILES = (
        "uv.lock", "Gepetto/EC/device_agents/uv.lock", "Gepetto/E3/assessment/uv.lock",
    )

    def test_the_catalog_reads_the_one_dependency_contract_set(self, catalog):
        # Imported from `dep_surface`, never restated: a second copy is how the
        # catalog and the preflight guard would come to disagree.
        assert DEPENDENCY_CONTRACT_TRIGGERS == tuple(sorted(DEPENDENCY_CONTRACT_FILES))
        assert set(LOCKFILES) == set(self.LOCKFILES)
        assert set(LOCKFILES) <= set(DEPENDENCY_CONTRACT_TRIGGERS)

        preflight = catalog.family("dev.dependency_surface_preflight")
        assert set(DEPENDENCY_CONTRACT_TRIGGERS) <= set(preflight.triggers)
        assert preflight.edge_quality is EdgeQuality.DERIVABLE_COMPLETE

        reporting = catalog.family("epoptis.dependency_reporting")
        assert set(self.LOCKFILES) <= set(reporting.triggers)
        assert reporting.edge_quality is EdgeQuality.DERIVABLE_COMPLETE
        # Only the locks. `pyproject.toml` and `.python-version` are carried by
        # the preflight Family; claiming them here would claim evidence this
        # Family does not hold.
        assert not {
            "pyproject.toml",
            ".python-version",
            "Gepetto/EC/device_agents/pyproject.toml",
            "Gepetto/EC/device_agents/.python-version",
            "Gepetto/E3/assessment/pyproject.toml",
            "Gepetto/E3/assessment/.python-version",
        } & set(reporting.triggers)

    # The device-agent lockfile also sits inside the `EC.DeviceAgents` capability
    # registered in BL-138 AP-3b, so it selects that Family too. What this class
    # protects is a BOUNDED plan, not a small one (see the class docstring): the
    # gate stays T1, no reason is recorded, nothing falls back to full pytest.
    #
    # BL-147 AP-1b, PL R3. The Assessment world declares the root runtime
    # dependencies itself, so the ROOT lock re-runs the assessment evidence too
    # (an exact `uv.lock` trigger), and its own lock lies inside the
    # `Gepetto/E3/assessment/**` prefix.
    # BL-147 AP-3: both world locks also select `cross.world_lock_parity`, the
    # P6 oracle that one of them moving on its own would break.
    EXPECTED_LOCKFILE_FAMILIES = {
        # BL-147 AP-4 WO-4-C (design §5.4): no blanket Assessment trigger on the
        # root lock any more -- a moved package reaches that world through the
        # package rule, and only if the world imports it.
        "uv.lock": (
            "cross.world_lock_parity",
            "dev.dependency_surface_preflight",
            "epoptis.dependency_reporting",
        ),
        "Gepetto/E3/assessment/uv.lock": (
            "assessment.evaluation_pipeline",
            "cross.world_lock_parity",
            "dev.dependency_surface_preflight",
            "epoptis.dependency_reporting",
        ),
        "Gepetto/EC/device_agents/uv.lock": (
            "dev.dependency_surface_preflight",
            "ec_device_agents.target_launch_contract",
            "epoptis.dependency_reporting",
        ),
    }

    @pytest.mark.parametrize("path", LOCKFILES)
    @pytest.mark.parametrize("kind", [ChangeKind.MODIFIED, ChangeKind.UNTRACKED])
    def test_a_lockfile_change_is_bounded_to_its_declared_families(
        self, catalog, path, kind
    ):
        """MUST A. Every lockfile, both change kinds, no UNMAPPED_CHANGED_PATH --
        once its package deltas are known (BL-147 AP-4 WO-4-C, F-A); here none
        moved, so the lock-file Families are the whole plan."""
        plan = plan_development(
            changeset(catalog, entry(path, kind=kind)), catalog, lock_deltas=DependencyDeltas(),
             product_root=product_inputs().root,
         )
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(catalog,self.EXPECTED_LOCKFILE_FAMILIES[path],path)
        assert plan.reasons == ()
        assert plan.triggered_family_ids == plan.family_ids
        assert not any(batch.provider == "full_pytest" for batch in plan.batches)

    @pytest.mark.parametrize("path", ("uv.lock", "Gepetto/E3/assessment/uv.lock"))
    def test_a_world_lock_without_its_deltas_is_global(self, catalog, path):
        """F-A (PL R4): an unresolved package set may never plan fewer Families
        than its resolution would, so without the deltas it is GLOBAL."""
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert {(r.code, r.affected_surface) for r in plan.reasons} == {
            (ReasonCode.UNMAPPED_CHANGED_PATH, path)
        }
        assert_global_substitution_shape(catalog, plan)

    def test_all_lockfiles_together_stay_bounded(self, catalog):
        plan = plan_development(
            changeset(catalog, *(entry(path) for path in self.LOCKFILES)), catalog,
            lock_deltas=DependencyDeltas(),
             product_root=product_inputs().root,
         )
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids==planned_with_additions(catalog,{
            'assessment.evaluation_pipeline','cross.world_lock_parity','ec_device_agents.target_launch_contract','epoptis.dependency_reporting'},*self.LOCKFILES)
        assert plan.reasons == ()

    @pytest.mark.parametrize(
        "path",
        [
            "Gepetto/EC/device_agents/pyproject.toml",
            ".python-version",
            "Gepetto/EC/device_agents/.python-version",
            "Gepetto/E3/assessment/pyproject.toml",
            "Gepetto/E3/assessment/.python-version",
        ],
    )
    def test_the_other_dependency_contract_artifacts_are_bounded_to_the_preflight(
        self, catalog, path
    ):
        """They were UNMAPPED before AP-8; the control surface now owns them.

        Root `pyproject.toml` is deliberately absent: it is `_GLOBAL_TEST_INFRA`,
        which the planner resolves before it ever reads a trigger, so it stays
        GLOBAL by a rule this WO does not touch. See the test below.
        """
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        if path=='.python-version':
            # BL-178 WO-1h-A (F180-01): the release a root pin builds, not GLOBAL.
            assert plan.requested_gate is GateLevel.T1
            assert 'dev.dependency_surface_preflight' not in plan.family_ids
            assert 'dev.release_tooling' in plan.family_ids
            assert not any(b.provider=='full_pytest' for b in plan.batches)
            return
        assert plan.requested_gate is GateLevel.T1
        # The two device-agent artifacts also sit inside the `EC.DeviceAgents`
        # capability; the root `.python-version` does not.
        expected = ("dev.dependency_surface_preflight",)
        if path.startswith("Gepetto/EC/device_agents/"):
            expected = expected + ("ec_device_agents.target_launch_contract",)
        if path.startswith("Gepetto/E3/assessment/"):
            expected = expected + ("assessment.evaluation_pipeline",)
        if path == "Gepetto/E3/assessment/pyproject.toml":
            expected = expected + ("cross.world_lock_parity",)
        assert plan.family_ids == planned_with_additions(catalog,expected,path)
        assert plan.reasons == ()

    def test_root_pyproject_still_broadens_as_global_test_infra(self, catalog):
        """The higher-priority rule wins, and provenance still names the Family.

        A trigger must not be able to demote a path the planner has already
        classified as global test infrastructure. It does not: the reason stands,
        every Family is selected — and because provenance is measured outside the
        selection loop, the preflight Family is still recorded as *triggered*,
        which is exactly what that separation exists for.
        """
        plan = plan_development(changeset(catalog, entry("pyproject.toml")), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.GLOBAL_TEST_INFRA_CHANGE,
        )
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert "dev.dependency_surface_preflight" not in plan.family_ids

    def test_an_unrelated_unmapped_path_still_fails_closed(self, catalog):
        """MUST B. The fallback is untouched; the lockfiles simply stopped using it."""
        for path in (
            # BL-138 AP-10 WO-D: `some/unmapped/neighbour.txt` used to sit here
            # and is now documentation-only, so it is not gated at all -- which
            # is the new rule working, not the fallback weakening. Replaced with
            # a non-document neighbour so this still measures what it names.
            "some/unmapped/neighbour.cfg",
            "vendor.lock",
            # Was a device-agent path until AP-3b registered that capability;
            # `EC/caddy/` is the nearest still-unmapped neighbour.
            "Gepetto/EC/caddy/uv.lock.bak",
        ):
            plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
            assert plan.requested_gate is GateLevel.T2, path
            assert tuple(reason.code for reason in plan.reasons) == (
                ReasonCode.UNMAPPED_CHANGED_PATH,
            ), path
            assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}, path


class TestAssessmentContractMapping:
    def test_assessment_contract_family_is_explicit_and_locally_owned(self, catalog):
        family = catalog.family("assessment.contracts")
        assert family.owner == "E3"
        assert family.edge_quality.value == "EXPLICIT"
        # BL-182 WO-4-C: its members are exactly its ORACLE slot, and each file carrying
        # that slot is a trigger -- slots, not pinned paths or member ids.
        oracle = slot_member_ids(family.id, "assessment.contracts.oracle")
        assert {member.id for member in family.members} == oracle
        for member in family.members:
            for selector in catalog.declaration(family.id, "member", member.id).product_selectors:
                assert selector.partition("::")[0] in family.triggers, selector
        # BL-147 AP-1b: executed by the Assessment dependency world.
        assert {member.provider for member in family.members} == {"pytest_assessment"}

    def test_known_assessment_contract_surface_is_bounded_t1(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/E3/assessment/__init__.py", kind=ChangeKind.ADDED),
            entry("Gepetto/E3/assessment/contracts.py", kind=ChangeKind.ADDED),
            entry(
                "Gepetto/E3/assessment/tests/test_contracts.py",
                kind=ChangeKind.ADDED,
            ),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        # BL-138 AP-3b WO-8: these three paths are inside the pipeline prefix as
        # well as being exact triggers of the contract Family, so both are
        # selected. Still T1, still exact, and the contract oracle is joined by
        # the directory member rather than replaced by it.
        # BL-138 AP-10 WO-B adds the ownership ratchet: one of the three paths
        # is a `test_*.py`.
        assert plan.family_ids == planned_with_additions(
            catalog,
            {"assessment.contracts", "assessment.evaluation_pipeline"},
            "Gepetto/E3/assessment/__init__.py", "Gepetto/E3/assessment/contracts.py",
            "Gepetto/E3/assessment/tests/test_contracts.py",
        )
        assert plan.reasons == ()
        # BL-147 AP-1b: the assessment evidence runs in its own world; the
        # `**/*.py` Families stay plain pytest.
        assert sorted(batch.provider for batch in plan.batches) == [
            "pytest", "pytest_assessment",
        ]

    def test_a_future_assessment_file_is_bounded_not_global(self, catalog):
        """The registration, stated as the behaviour change it is.

        Until BL-138 AP-3b WO-8 this file matched no Family at all, so
        `owner_for_path` returned E3, the E3 boundary is incomplete, and one new
        module planned `INCOMPLETE_EDGE` over the entire catalog. 154 of the
        tree's 191 collected nodes were owned by nothing, which is what made that
        the honest answer. `assessment.evaluation_pipeline` triggers on the prefix
        and selects the whole directory, so a module added later is both triggered
        and executed the day it lands, with no catalog edit and therefore no
        `CATALOG_CHANGE` broadening for the next AP in this tree.
        """
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/E3/assessment/runner.py", kind=ChangeKind.ADDED),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"assessment.evaluation_pipeline"}, "Gepetto/E3/assessment/runner.py",
        )
        # The `**/*.py` Families every `.py` change selects are the one root batch.
        assert sorted(batch.provider for batch in plan.batches) == ["pytest", "pytest_assessment"]

    def test_a_structurally_named_assessment_addition_still_escalates(self, catalog):
        """The fail-closed half the registration keeps.

        A prefix trigger can never satisfy the planner's introduced-completeness
        check, so an ADDED path that is also structural still broadens to GLOBAL.
        Ordinary growth is bounded; introducing a new adapter or provider surface
        into the tree is not.
        """
        plan = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/E3/assessment/adapters/runner_adapter.py",
                kind=ChangeKind.ADDED,
            ),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert ReasonCode.STRUCTURAL_EXPANSION in {
            reason.code for reason in plan.reasons
        }
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(catalog, plan)


class TestFallbackOwnersAreReachable:
    """BL-138 AP-X-3-FIX, F138-08. A declared fallback owner must be an owner
    `owner_for_path` can actually return for the tree the Family claims.

    Measured before the fix: `persistence.managed_database_lifecycle` and
    `epoptis.dependency_reporting` both declared `fallback=OWNER:E3` over trees
    the E3 boundary listed no prefix for, so `owner_for_path` returned None for
    every path in them. Latent, because both Families bind their whole prefix
    and the planner only consults `owner_for_path` for a path no Family bounds.
    The day one of those bindings narrowed, an edit in the tree would have
    planned `UNMAPPED_CHANGED_PATH` -- a GLOBAL sweep charged to nobody --
    while the catalog said in writing who owned it.

    Writing the rule down found three more: `Gepetto/E3/tests/` and
    `Gepetto/E3/comms_harness/` carried five Families between them, all
    `OWNER:E3`, and neither tree was mapped either.

    **Subtree triggers only, and no exemption list.** A Family that claims a
    whole directory is making an ownership statement about a tree; a Family
    triggering on a single file in someone else's tree is making a wiring
    statement and is expected to disagree with `owner_for_path` --
    `m2.displaced_s1_evidence` is the name of that case. And a surface with no
    owner at all declares `fallback=GLOBAL`, which this rule asks nothing of:
    that is how `Gepetto/E3/quality/` stays deliberately unmapped without an
    exemption anyone has to maintain.
    """

    @staticmethod
    def _subtree_claims(catalog):
        """(family_id, prefix, declared owner) for every subtree claim."""
        return [
            (family.id, trigger[:-2], family.fallback.removeprefix("OWNER:"))
            for family in catalog.families
            if (family.fallback or "").startswith("OWNER:")
            for trigger in family.triggers
            if trigger.startswith("Gepetto/") and trigger.endswith("/**")
        ]

    def test_every_subtree_claim_resolves_to_the_owner_it_declares(self, catalog):
        claims = self._subtree_claims(catalog)
        assert len(claims) > 10, (
            f"only {len(claims)} subtree claims found; the rule would be vacuous"
        )
        wrong = [
            (family_id, prefix, declared, catalog.owner_for_path(prefix))
            for family_id, prefix, declared in claims
            if catalog.owner_for_path(prefix) != declared
        ]
        assert wrong == [], (
            "a Family claims a subtree and declares an owner the boundary map "
            "cannot produce for it:\n"
            + "\n".join(
                f"  {family_id}: {prefix} declares {declared!r}, "
                f"owner_for_path gives {actual!r}"
                for family_id, prefix, declared, actual in wrong
            )
            + "\n\nAdd the prefix to that owner's boundary, or -- if the tree "
              "genuinely has no owner -- declare `fallback=GLOBAL` instead of "
              "naming one."
        )

    def test_the_rule_would_catch_the_defect_it_was_written_for(self, catalog):
        """Non-vacuity: restate the pre-fix catalog and watch the rule fail."""
        stripped = replace(
            catalog,
            owner_boundaries=tuple(
                replace(boundary, path_prefixes=tuple(
                    prefix for prefix in boundary.path_prefixes
                    if prefix not in ("Gepetto/Epoptis/", "Gepetto/persistence/")
                )) if boundary.owner == "E3" else boundary
                for boundary in catalog.owner_boundaries
            ),
        )
        broken = [
            (family_id, prefix) for family_id, prefix, declared
            in self._subtree_claims(stripped)
            if stripped.owner_for_path(prefix) != declared
        ]
        assert sorted(prefix for _, prefix in broken) == [
            "Gepetto/Epoptis/dependency_reporting/",
            "Gepetto/persistence/",
        ]

    def test_a_wiring_trigger_into_another_tree_is_not_a_subtree_claim(
        self, catalog
    ):
        """The exclusion, stated as the case it exists for.

        `m2.displaced_s1_evidence` triggers on four paths inside S1's tree and
        declares `OWNER:M2`. That is correct and must stay legal: the evidence
        is M2's, the files sit where the code they observe sits. None of those
        triggers is a subtree, so none is a claim of ownership.
        """
        displaced = catalog.family("m2.displaced_s1_evidence")
        assert displaced.fallback == "OWNER:M2"
        assert any(
            trigger.startswith("Gepetto/EC/file_service/")
            for trigger in displaced.triggers
        )
        assert not any(trigger.endswith("/**") for trigger in displaced.triggers)
        assert catalog.owner_for_path("Gepetto/EC/file_service/x.py") == "S1"


class TestDevInfraCatalogInvariants:
    def test_e3_boundary_is_incomplete_and_s1_m2_boundaries_do_not_regress(self, catalog):
        e3 = catalog.boundary("E3")
        assert e3.complete is False
        # BL-138 AP-X-3-FIX (F138-08): four prefixes added, `complete` untouched.
        # The map grows to match what E3 already owned; the containment claim
        # does not, and this assertion is where a future edit that confused the
        # two would be seen.
        assert e3.path_prefixes == (
            "Gepetto/E3/assessment/",
            "Gepetto/E3/tests/",
            "Gepetto/Epoptis/",
            "Gepetto/persistence/",
            "tools/",
        )
        assert e3.blocking_family_ids == tuple(sorted(
            DEV_INFRA_FAMILY_IDS + ("assessment.contracts", "cross.world_lock_parity")
            + SCOPED_FAMILY_IDS
        ))
        # M2 is complete since BL-138 AP-3d (PL ruling E4) and is no longer a
        # neighbour that must not regress -- it is one that was repaired.
        assert_boundary_shape(catalog, "S1")
        assert_boundary_shape(catalog, "M2")

    def test_catalog_refactor_preserves_public_shape_and_hygiene(self, catalog):
        provenance = catalog.family("dev.lane_provenance")
        assert provenance.triggers == (
            "Gepetto/E3/devtools/provenance.py",
            "Gepetto/E3/devtools/tests/test_provenance.py",
        )
        assert len(Path(catalog_module.__file__).read_text(encoding="utf-8").splitlines()) < 1000

    def test_reordered_catalog_and_changeset_preserve_identity(self, catalog):
        reordered = fixture_catalog(
            catalog.schema_version,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
            # BL-182: C1's projection and record come from the candidate's inventory,
            # not from the Families, so the reordered copy carries them (reversed).
            repository_selectors=tuple(reversed(catalog.repository_selectors)),
            cohorts=catalog.cohorts,
        )
        assert serialize(reordered) == serialize(catalog)
        path = "Gepetto/E3/devtools/provenance.py"
        forward = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        reverse = plan_development(changeset(reordered, entry(path)), reordered, product_root=product_inputs().root)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_invalid_family_and_e3_boundary_references_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family"):
            fixture_catalog(
                catalog.schema_version,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )
        boundaries = tuple(
            replace(
                boundary,
                blocking_family_ids=boundary.blocking_family_ids + ("dev.unknown",),
            ) if boundary.owner == "E3" else boundary
            for boundary in catalog.owner_boundaries
        )
        with pytest.raises(ContractError, match="unknown Families"):
            fixture_catalog(
                catalog.schema_version,
                catalog.families,
                catalog.provider_contexts,
                boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )


REPO_ROOT = product_inputs().root


@cache
def collect_world(world, *arguments):
    """Real collection in one declared world, with world-qualified node IDs."""
    from gepetto_devinfra.quality.repository_policy import PRODUCT, DEVINFRA
    from tests.process_support import TOOL_ROOT
    if world not in (PRODUCT,DEVINFRA): raise AssertionError('UNKNOWN_REPOSITORY_WORLD')
    root=product_inputs().root if world==PRODUCT else TOOL_ROOT
    exclusions=()
    if world==PRODUCT and arguments and arguments[0]=='Gepetto':
        exclusions=tuple('--deselect='+d.physical for d in offline_catalog(context()).repository_selectors if d.kind=='full_pytest_exclusion')
    completed=subprocess.run(
        [str(product_inputs().python),'-B','-m','pytest','--collect-only','-q','-p','no:cacheprovider',
         *arguments,*exclusions,*(f'--ignore={root}' for root in execution_module.WORLD_ROOTS.values())],
        cwd=root,capture_output=True,text=True,check=False,
        env={**os.environ,'PYTHONPATH':os.pathsep.join((str(product_inputs().root),str(TOOL_ROOT))),
             'PYTHONDONTWRITEBYTECODE':'1'},
    )
    assert completed.returncode in (0,5),completed.stdout[-6000:]+completed.stderr[-2000:]
    return {world+'/'+line.strip() for line in completed.stdout.splitlines() if '::' in line and not line.startswith(' ')}


@cache
def collect(*arguments):
    from gepetto_devinfra.quality.repository_policy import maintained_location
    requested=arguments[0] if arguments else 'Gepetto'
    world,physical=maintained_location(requested)
    nodes=collect_world(world,physical,*arguments[1:])
    # Tests of legacy logical member identities still compare those identities;
    # collection itself uses only the declared physical repository address.
    return {requested.partition('::')[0]+node[len(world+'/'+physical.partition('::')[0]):]
            for node in nodes} if physical!=requested else {n[len(world)+1:] for n in nodes}



def selects(selector: str, node: str) -> bool:
    """Whether a catalog selector picks up one collected node id.

    The four shapes a member may take -- a directory, a file, a `file::Class`,
    and a `file::[Class::]test` with or without a parametrise suffix -- and
    nothing looser: the separator is always required, so `TestX` can never
    swallow `TestXY` and `Gepetto/E3/tests` can never swallow `Gepetto/E3/testsuite`.
    """
    return (
        node == selector
        or node.startswith(selector + "::")
        or node.startswith(selector + "[")
        or node.startswith(selector + "/")
    )


def required_pytest_members(catalog):
    for family in catalog.families:
        for member in family.members:
            if member.required and member.provider=='pytest':
                declaration=catalog.declaration(family.id,'member',member.id)
                yield family,member,declaration.world+'/'+declaration.physical


class TestSupplementalTriggers:
    """A `**/<glob>` trigger adds a Family that has something to prove about a kind
    of file; it never answers which Family maps the path."""

    def test_the_supplemental_trigger_never_answers_the_mapping_question(
        self, catalog
    ):
        """The rule that keeps a kind-of-file Family additive. The hygiene Family's
        `**/*.py` matches every module; without the rule it would map all of them
        and DISPLACE their owners' evidence."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/M2/tests/test_profiles.py")), catalog,
            product_root=product_inputs().root,
        )
        assert "e3_devtools.repository_hygiene" in plan.family_ids
        assert len(plan.family_ids) > 2, plan.family_ids
        assert plan.requested_gate is GateLevel.T2


class TestDrillTreePartition:
    """Real drill collection must remain fully owned, safely separable and marker-honest."""

    PREFIX = "Gepetto/E3/tests"
    collect = staticmethod(collect)
    OMISSIBLE = DRILL_FAMILY_IDS + ("dev.session_write_boundary",)
    CROSS_OWNED = ("dev.master_guard_hooks", "dev.dependency_surface_preflight")

    @staticmethod
    def _bound(catalog, family_id, collected):
        selectors = [member.id.removeprefix("pytest:") for member in catalog.family(family_id).members]
        return {node for node in collected if any(selects(selector, node) for selector in selectors)}

    @classmethod
    def _assert_partition(cls, catalog, collected, process):
        assert collected, "empty drill collection"
        owned = {fid: cls._bound(catalog, fid, collected) for fid in cls.OMISSIBLE + cls.CROSS_OWNED}
        assert not collected - set().union(*owned.values()), "unowned drill nodes"
        omissible = set().union(*(owned[fid] for fid in cls.OMISSIBLE))
        for fid in cls.CROSS_OWNED:
            assert owned[fid] and not omissible & owned[fid], f"cross-owned collision: {fid}"
        for module, fid in ((HOOK_DRILLS, cls.CROSS_OWNED[0]), (DEPENDENCY_DRILLS, cls.CROSS_OWNED[1])):
            nodes = {node for node in collected if node.split("::")[0] == module}
            assert nodes and nodes <= owned[fid], f"wrong cross owner: {fid}"
        drills = set().union(*(owned[fid] for fid in DRILL_FAMILY_IDS))
        guard = owned["dev.session_write_boundary"]
        assert drills and guard and not drills & guard, "session boundary collision"
        for fid, module in DRILL_MODULE_OF.items():
            nodes = {node for node in collected if node.split("::")[0] == module}
            assert nodes and owned[fid] == nodes, f"wrong drill owner: {fid}"
        assert guard == {node for node in collected if node.split("::")[0] == WRITE_BOUNDARY_MODULE}, "wrong session boundary owner"
        assert drills <= process, "drill node missing process marker"

    def test_real_collection_has_independently_checked_partition(self, catalog):
        collected = self.collect(self.PREFIX)
        process = self.collect(self.PREFIX, "-m", "process")
        self._assert_partition(catalog, collected, process)
        with pytest.raises(AssertionError, match="unowned drill nodes"):
            self._assert_partition(catalog, collected | {self.PREFIX + "/test_future_unowned.py::test_new"}, process)

        first = catalog.family(DRILL_FAMILY_IDS[0])
        for donor, reason in ((self.CROSS_OWNED[0], "cross-owned collision"),
                              ("dev.session_write_boundary", "session boundary collision")):
            changed = replace(first, members=first.members + catalog.family(donor).members)
            damaged = replace(catalog, families=tuple(changed if family.id == first.id else family for family in catalog.families))
            with pytest.raises(AssertionError, match=reason):
                self._assert_partition(damaged, collected, process)

        second = catalog.family(DRILL_FAMILY_IDS[1])
        first_mutant = replace(
            first,
            members=second.members,
            triggers=second.triggers,
        )
        second_mutant = replace(
            second,
            members=first.members,
            triggers=first.triggers,
        )
        swapped = {first.id: first_mutant, second.id: second_mutant}
        damaged = replace(catalog, families=tuple(swapped.get(family.id, family) for family in catalog.families))
        with pytest.raises(AssertionError, match="wrong drill owner"):
            self._assert_partition(damaged, collected, process)

        drill_node = next(node for node in collected if node.split("::")[0] == DRILL_MODULE_OF[first.id])
        with pytest.raises(AssertionError, match="missing process marker"):
            self._assert_partition(catalog, collected, process - {drill_node})


class TestDirectoryScopedFamilies:
    @staticmethod
    @cache
    def _consumer_reference():
        import hashlib
        import json
        from gepetto_devinfra.quality.planner import ConsumerMap

        reference = subprocess.run(
            ["git", "-C", str(product_inputs().root), "show",
             "b86a0e62d4dc801fdc29eab9f30d1576ffca2c66:Gepetto/E3/quality/catalog_consumers.json"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15,
        ).stdout
        if hashlib.sha256(reference).hexdigest() != "0ef2afabd1100787c07c69e8fa12523923983e46a2d0865699ff2524068d125a":
            raise ContractError("pinned consumer reference SHA256 mismatch")
        return ConsumerMap.from_dict(json.loads(reference))


    @staticmethod
    def _current_consumer_reference():
        """Current P6 edges, source-verified without a Product cache or map write."""
        import hashlib
        import json
        from gepetto_devinfra.quality.consumer_map import Graph, importer_class
        from gepetto_devinfra.quality.planner import ConsumerMap

        root = product_inputs().root
        path = root / "Gepetto/E3/quality/catalog_consumers.json"
        raw = path.read_bytes()
        value = json.loads(raw)
        files = tuple(sorted(value["modules"]))
        sources = {file: (root / file).read_bytes() for file in files}
        graph = Graph(files, lambda file: sources[file].decode("utf-8-sig"))
        derived = {file: {kind: [] for kind in ("production", "providers", "tests")} for file in files}
        for importer, targets in graph.imports.items():
            for target in targets:
                derived[target][importer_class(importer)].append(importer)
        for row in derived.values():
            for importers in row.values():
                importers.sort()
        assert derived == value["modules"], "current ConsumerMap import edges are stale"
        identity = hashlib.sha256(json.dumps({
            file: hashlib.sha256(raw_source).hexdigest() for file, raw_source in sources.items()
        }, sort_keys=True).encode()).hexdigest()
        assert all((root / file).read_bytes() == data for file, data in sources.items()), "current source drift"
        assert path.read_bytes() == raw, "current ConsumerMap drift"
        print(f"P6 current reference: map={hashlib.sha256(raw).hexdigest()} source={identity}")
        return ConsumerMap.from_dict(value)

    REPORTING_OFFLINE = "Gepetto/Epoptis/dependency_reporting/tests"
    REPORTING_LIVE = "Gepetto/Epoptis/dependency_reporting/live_tests"

    @staticmethod
    def _catalog_family(catalog, family):
        prior = catalog.family(family.id)
        boundaries = catalog.owner_boundaries
        if prior.owner != family.owner:
            boundaries = tuple(replace(b, blocking_family_ids=tuple(
                fid for fid in b.blocking_family_ids if fid != family.id
            ) + ((family.id,) if b.owner == family.owner else ())) for b in boundaries)
        return replace(catalog, families=tuple(
            family if f.id == family.id else f for f in catalog.families
        ), owner_boundaries=boundaries)

    @staticmethod
    def _prove(proof, detector, actual, *faults):
        detector(actual)
        for fault, damaged in faults:
            with pytest.raises(AssertionError) as refused:
                detector(damaged)
            assert str(refused.value).startswith(proof), (proof, fault, refused.value)
            print(f"{proof}: positive PASS; {fault}: oracle FAIL ({refused.value})")

    @staticmethod
    def _variant(plan, **changes):
        fields = {key: getattr(plan, key) for key in (
            'requested_gate', 'lifecycle', 'source_identity', 'catalog_digest',
            'family_ids', 'triggered_family_ids', 'reasons', 'batches',
            'tool_revision', 'export_content_identity', 'lock_deltas',
        )}
        return EvidencePlan.create(**(fields | changes))

    def _prove_plan(self, proof, plan, gate, codes, required=(), full=None):
        from gepetto_devinfra.quality.contracts import PlanReason

        def detector(candidate):
            assert candidate.requested_gate is gate, proof + ': gate'
            if codes is not None:
                assert {r.code for r in candidate.reasons} == set(codes), proof + ': reason'
            selected = {r.member_id.removeprefix('pytest:')
                        for b in candidate.batches for r in b.members}
            assert set(required) <= selected, proof + ': consumer selector'
            if full is not None:
                assert any(b.provider == 'full_pytest' for b in candidate.batches) == full, proof + ': full run'

        reasons = () if codes else (PlanReason(ReasonCode.UNMAPPED_CHANGED_PATH, 'Gepetto/unexpected.py'),)
        faults = [('wrong gate', self._variant(plan, requested_gate=GateLevel.T2 if gate is GateLevel.T1 else GateLevel.T1))]
        if codes is not None:
            faults.append(('wrong reason', self._variant(plan, reasons=reasons)))
        if required:
            target = 'pytest:' + required[0]
            batches = []
            for batch in plan.batches:
                members = tuple(replace(r, member_id=r.member_id + '::test_wrong')
                                if r.member_id == target else r for r in batch.members)
                changed = replace(batch, members=members)
                batches.append(replace(changed, id=execution_module._batch_identity(changed)))
            faults.append(('lost required consumer', self._variant(plan, batches=tuple(batches))))
        if full is not None:
            batches = list(plan.batches)
            index = next((i for i,b in enumerate(batches) if b.provider == 'full_pytest'), 0)
            changed = replace(batches[index], provider='pytest' if full else 'full_pytest')
            batches[index] = replace(changed, id=execution_module._batch_identity(changed))
            faults.append(('wrong full-run dispatch', self._variant(plan, batches=tuple(batches))))
        self._prove(proof, detector, plan, *faults)

    def test_owner_world_and_provider_placement(self, catalog):
        from gepetto_devinfra.quality.repository_policy import maintained_location

        def detector(candidate):
            for fid in SCOPED_FAMILY_IDS:
                family = candidate.family(fid)
                assert family.owner == 'E3', 'P1: owner'
                for member in family.members:
                    if not member.required:
                        continue
                    selector = member.id.partition(':')[2]
                    expected_provider = 'pytest_assessment' if fid == 'assessment.evaluation_pipeline' else 'pytest'
                    assert member.provider == expected_provider, 'P1: provider'
                    declaration = candidate.declaration(fid, 'member', member.id)
                    assert declaration.world == maintained_location(selector)[0], 'P1: world'

        family = catalog.family('assessment.evaluation_pipeline')
        wrong_owner = self._catalog_family(catalog, replace(family, owner='M2'))
        foreign = replace(family.members[0], id='pytest:Gepetto/config/tests/test_env_architecture.py', provider='pytest')
        wrong_provider = self._catalog_family(catalog, replace(family, members=(foreign,)))
        declaration = next(d for d in catalog.repository_selectors
                           if d.family_id == family.id and d.kind == 'member')
        wrong_world = replace(catalog, repository_selectors=tuple(
            replace(d, world='devinfra') if d == declaration else d for d in catalog.repository_selectors))
        self._prove('P1', detector, catalog, ('foreign owner', wrong_owner),
                    ('wrong repository world', wrong_world), ('foreign provider surface', wrong_provider))

    def test_guard_and_marker_integrity(self, catalog):
        def detector(candidate):
            guard = candidate.family('dev.session_write_boundary')
            assert guard.non_vacuity_required, 'P2: non-vacuity'
            assert {m.id.removeprefix('pytest:'): (m.role, m.deselected_markers) for m in guard.members} == {
                WRITE_BOUNDARY_ORACLE: (MemberRole.ORACLE, ()),
                WRITE_BOUNDARY_SENTINEL: (MemberRole.NON_VACUITY, ()),
            }, 'P2: guard roles and markers'
            hook = candidate.family('dev.master_guard_hooks')
            assert [m.id for m in hook.members] == ['pytest:' + HOOK_DRILLS], 'P2: hook surface'
            assert all(m.deselected_markers == ('process',) for m in hook.members), 'P2: hook marker'

        guard = catalog.family('dev.session_write_boundary')
        hook = catalog.family('dev.master_guard_hooks')
        marked_guard = replace(guard, members=tuple(replace(m, deselected_markers=('process',)) for m in guard.members))
        self._prove('P2', detector, catalog,
                    ('disabled non-vacuity', self._catalog_family(catalog, replace(guard, non_vacuity_required=False))),
                    ('deselected guard', self._catalog_family(catalog, marked_guard)),
                    ('unmarked hook process', self._catalog_family(catalog, replace(hook, members=tuple(replace(m, deselected_markers=()) for m in hook.members)))),
                    ('partial hook selector', self._catalog_family(catalog, replace(hook, members=tuple(replace(m, id=m.id + '::test_one') for m in hook.members)))),
                    ('swapped guard roles', self._catalog_family(catalog, replace(guard, members=tuple(replace(m, role=MemberRole.NON_VACUITY if m.role is MemberRole.ORACLE else MemberRole.ORACLE) for m in guard.members)))))

    def test_directory_coverage_and_live_exclusion(self, catalog):
        def detector(candidate):
            for fid, directory in (('epoptis.dependency_reporting', self.REPORTING_OFFLINE),
                                   ('persistence.managed_database_lifecycle', 'Gepetto/persistence/tests')):
                family = candidate.family(fid)
                oracles = [m for m in family.members if m.role is MemberRole.ORACLE]
                assert [m.id for m in oracles] == ['pytest:' + directory], 'P3: directory coverage'
                assert all(not m.deselected_markers for m in family.members), 'P3: offline marker'
            assert not any(m.required and m.id.partition(':')[2].startswith(self.REPORTING_LIVE)
                           for f in candidate.families for m in f.members), 'P3: live exclusion'

        reporting = catalog.family('epoptis.dependency_reporting')
        persistence = catalog.family('persistence.managed_database_lifecycle')
        def finite(family):
            return self._catalog_family(catalog, replace(family, members=tuple(
                replace(m, id=m.id + '/test_one.py') if m.role is MemberRole.ORACLE else m for m in family.members)))
        live = replace(reporting.members[0], id='pytest:' + self.REPORTING_LIVE + '/test_host.py', role=MemberRole.WIRING)
        claimed = self._catalog_family(catalog, replace(reporting, members=reporting.members + (live,)))
        self._prove('P3', detector, catalog, ('enumerated reporting', finite(reporting)),
                    ('enumerated persistence', finite(persistence)), ('required live smoke', claimed),
                    ('deselected offline evidence', self._catalog_family(catalog, replace(reporting, members=tuple(replace(m, deselected_markers=('process',)) for m in reporting.members)))))

    def test_glob_reach_and_adjacent_exclusion(self, catalog):
        expected = {
            'Gepetto/E3/tests/nested/test_future_drill.py': {'dev.dependency_surface_preflight', 'dev.master_guard_hooks', 'dev.session_write_boundary'},
            '.githooks/nested/helper.sh': {'dev.master_guard_hooks', 'e3_devtools.master_guard_hooks', 'e3_devtools.repository_hygiene'},
            'Gepetto/Epoptis/dependency_reporting/tests/test_future.py': {'epoptis.dependency_reporting'},
            'Gepetto/persistence/nested/future_engine.py': {'persistence.managed_database_lifecycle'},
            'Gepetto/E3/assessment/nested/future_eval.py': {'assessment.evaluation_pipeline'},
            'Gepetto/E3/comms_harness/nested/future_probe.py': {'e3.comms_harness_capture'},
        }
        neighbors = ('Gepetto/E3/testsuite/test_x.py', 'Gepetto/E3/assessments/test_x.py',
                     'Gepetto/E3/comms_harness_legacy/thing.py', 'Gepetto/Epoptis/other_module/thing.py',
                     '.github/workflows/ci.yml', '.githooks.disabled/pre-push')
        def detector(candidate):
            for path, owners in expected.items():
                actual = {f.id for f in candidate.families if any(t.endswith('/**') and trigger_matches(t,path) for t in f.triggers)}
                assert actual == owners, 'P4: future glob reach'
            for path in neighbors:
                assert not any(t.endswith('/**') and trigger_matches(t,path) for f in candidate.families
                               if f.id in SCOPED_FAMILY_IDS for t in f.triggers), 'P4: neighbor capture'

        family = catalog.family('epoptis.dependency_reporting')
        narrow = self._catalog_family(catalog, replace(family, triggers=('Gepetto/Epoptis/dependency_reporting/observe.py',)))
        broad = self._catalog_family(catalog, replace(family, triggers=family.triggers + ('.github/**',)))
        self._prove('P4', detector, catalog, ('missing glob', narrow), ('captured neighbor', broad))

    def test_persistence_wiring_reaches_real_plan_consumers(self, catalog):
        # BL-182 WO-4-C: the WIRING declaration is the Family's five consumer slots, each
        # with every member the fixture candidate resolves for it -- never test paths.
        persistence = 'persistence.managed_database_lifecycle'
        wiring = {persistence + '.wiring', persistence + '.wiring.device_agents', persistence + '.wiring.mk',
                  persistence + '.wiring.profiles', persistence + '.wiring.registry'}
        def declared(candidate):
            members = [m for m in candidate.family(persistence).members if m.role is MemberRole.WIRING]
            present = {m.id for m in members}
            assert {slot_of(persistence, m.id) for m in members} == wiring, 'P5: wiring declaration'
            assert all(slot_member_ids(persistence, s) <= present for s in wiring), 'P5: wiring declaration'
            assert all(m.required for m in members), 'P5: optional wiring'
            assert all(m.derivation is MemberDerivation.INDEPENDENT for m in members), 'P5: self-derived wiring'
        family = catalog.family('persistence.managed_database_lifecycle')
        target = next(m for m in family.members if m.role is MemberRole.WIRING)
        faults = [('missing WIRING', self._catalog_family(catalog, replace(family, members=tuple(m for m in family.members if m != target))))]
        for fault, changes in (('optional WIRING', {'required': False}),
                               ('self-derived WIRING', {'derivation': MemberDerivation.SELF_DERIVED})):
            faults.append((fault, self._catalog_family(catalog, replace(family, members=tuple(replace(m, **changes) if m == target else m for m in family.members)))))
        self._prove('P5', declared, catalog, *faults)
        # A change at each persistence module binds the consumer slots it reaches.
        reached = {
            'Gepetto/persistence/_db.py': (persistence + '.wiring',),
            'Gepetto/persistence/cli.py': (persistence + '.wiring.mk',),
            'Gepetto/persistence/resilience_policy.py': (persistence + '.wiring.registry', persistence + '.wiring.mk'),
        }
        for module, slots in reached.items():
            required = tuple(sorted(
                m.id.removeprefix('pytest:') for m in family.members
                if m.id in set().union(*(slot_member_ids(persistence, s) for s in slots))
                and 'tier_b' not in m.deselected_markers))
            assert required, module
            plan = plan_development(changeset(catalog, entry(module)), catalog,
                                    consumers=self._consumer_reference(), product_root=product_inputs().root)
            self._prove_plan('P5:' + module, plan, GateLevel.T1, (), required, full=False)

    def test_internal_future_and_consumed_persistence_plans(self, catalog):
        for path, kind in (('Gepetto/persistence/recovery.py', ChangeKind.MODIFIED),
                           ('Gepetto/persistence/future/brand_new.py', ChangeKind.UNTRACKED)):
            plan = plan_development(changeset(catalog, entry(path, kind=kind)), catalog,
                                    consumers=self._consumer_reference(), product_root=product_inputs().root)
            self._prove_plan('P6:' + path, plan, GateLevel.T1, (), ('Gepetto/persistence/tests',), full=False)
        plan = plan_development(changeset(catalog, entry('Gepetto/persistence/__init__.py'), entry('Gepetto/persistence/runner.py')),
                                catalog, consumers=self._current_consumer_reference(), product_root=product_inputs().root)
        self._prove_plan('P6:consumed', plan, GateLevel.T2, (ReasonCode.INCOMPLETE_EDGE,), full=False)
        def triggered(candidate):
            assert {'cross.persistence_library_surface', 'persistence.managed_database_lifecycle'} <= set(candidate.triggered_family_ids), 'P6: declaration trigger'
        self._prove('P6', triggered, plan, ('missing declared trigger', self._variant(plan,
                    triggered_family_ids=tuple(fid for fid in plan.triggered_family_ids if fid != 'cross.persistence_library_surface'))))

    def test_current_persistence_consumer_omission_is_refused(self, catalog, record_property):
        from gepetto_devinfra.quality.planner import require_plan_completeness

        consumers = self._current_consumer_reference()
        paths = ("Gepetto/persistence/__init__.py", "Gepetto/persistence/runner.py")
        consumer = "Gepetto/MK/governance/tests/test_persistence_integration.py"
        # This current source imports both the package and MigrationRunner directly.
        assert all(consumer in consumers.modules[path]["tests"] for path in paths)
        plan = plan_development(changeset(catalog, *(entry(path) for path in paths)), catalog,
                                consumers=consumers, product_root=product_inputs().root)
        assert require_plan_completeness(plan, catalog, consumers, paths,
                                         product_root=product_inputs().root) == plan
        batches = []
        removed = []
        for batch in plan.batches:
            members = []
            for member in batch.members:
                selectors = catalog.declaration(member.family_id, "member", member.member_id).product_selectors
                if any(consumer == selector.partition("::")[0]
                       or consumer.startswith(selector.partition("::")[0].rstrip("/") + "/")
                       for selector in selectors):
                    removed.append(member)
                else:
                    members.append(member)
            if members:
                changed = replace(batch, members=tuple(members))
                batches.append(replace(changed, id=execution_module._batch_identity(changed)))
        assert removed, "consumer omission mutation was vacuous"
        damaged = self._variant(plan, batches=tuple(batches))
        with pytest.raises(ContractError, match="CONSUMER_NOT_RUN: " + consumer) as refused:
            require_plan_completeness(damaged, catalog, consumers, paths,
                                      product_root=product_inputs().root)
        record_property("e2_consumer_omission_refused", str(refused.value))

    @pytest.mark.parametrize('kind', [ChangeKind.MODIFIED, ChangeKind.UNTRACKED])
    def test_hooks_and_reporting_are_bounded(self, catalog, kind):
        for path in ('.githooks/pre-push', 'Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py',
                     'Gepetto/Epoptis/dependency_reporting/observe.py'):
            plan = plan_development(changeset(catalog, entry(path, kind=kind)), catalog,
                                    consumers=self._consumer_reference(), product_root=product_inputs().root)
            self._prove_plan('P7:' + kind.value + ':' + path, plan, GateLevel.T1, (), full=False)
            def dispatch(candidate):
                assert all(b.provider == 'pytest' and b.required_context.privilege is PrivilegeLevel.STANDARD for b in candidate.batches), 'P7: provider/context'
            wrong = replace(plan.batches[0], required_context=replace(plan.batches[0].required_context, privilege=PrivilegeLevel.ELEVATED))
            foreign = replace(plan.batches[0], provider='node_test')
            self._prove('P7', dispatch, plan, ('wrong privilege', self._variant(plan, batches=(wrong,) + plan.batches[1:])),
                        ('wrong provider', self._variant(plan, batches=(foreign,) + plan.batches[1:])))
            if path.endswith('/observe.py'):
                family = product_catalog(catalog).family('epoptis.real_observation_contract')
                required = {(family.id, m.id) for m in family.members if m.required}
                # BL-182 WO-4-C: the live host-observation proof is its slot's member, not a pinned class.
                (named_id,) = slot_member_ids(family.id, 'epoptis.real_observation_contract.non_vacuity.replayed_observation')
                named = (family.id, named_id)
                assert named in required, 'P10: named real host-observation oracle'
                proof = 'P10:' + kind.value

                def reporting_consumers(candidate):
                    assert {'epoptis.dependency_reporting', family.id} <= set(candidate.family_ids), proof + ': reporting families'
                    selected = {(ref.family_id, ref.member_id) for batch in candidate.batches for ref in batch.members}
                    assert named in selected and required <= selected, proof + ': real-observation members'

                def omit_members(predicate):
                    batches = []
                    for batch in plan.batches:
                        members = tuple(ref for ref in batch.members if not predicate(ref))
                        if members:
                            changed = replace(batch, members=members)
                            batches.append(replace(changed, id=execution_module._batch_identity(changed)))
                    return tuple(batches)

                without_family = self._variant(
                    plan, family_ids=tuple(fid for fid in plan.family_ids if fid != family.id),
                    triggered_family_ids=tuple(fid for fid in plan.triggered_family_ids if fid != family.id),
                    batches=omit_members(lambda ref: ref.family_id == family.id),
                )
                without_named = self._variant(
                    plan, batches=omit_members(lambda ref: (ref.family_id, ref.member_id) == named),
                )
                self._prove(proof, reporting_consumers, plan,
                            ('omitted real-observation Family', without_family),
                            ('omitted named host-observation selector', without_named))

    def test_hooks_only_and_mixed_global_selection(self, catalog):
        hooks = ('.githooks/pre-push', '.githooks/prepare-commit-msg', '.githooks/pre-commit')
        plan = plan_development(changeset(catalog, *(entry(p) for p in hooks)), catalog,
                                consumers=self._consumer_reference(), product_root=product_inputs().root)
        required = tuple(m.id.removeprefix('pytest:') for fid in ('e3_devtools.master_guard_hooks', 'e3_devtools.repository_hygiene')
                         for m in product_catalog(catalog).family(fid).members)
        self._prove_plan('P8:hooks', plan, GateLevel.T1, (), required, full=False)
        def families(candidate):
            assert candidate.family_ids == ('e3_devtools.master_guard_hooks', 'e3_devtools.repository_hygiene'), 'P8: hook selection'
        self._prove('P8', families, plan, ('extra unrelated family', self._variant(plan, family_ids=plan.family_ids + ('assessment.contracts',))))
        for path in ('tools/dev-lanes.ps1', 'tools/legacy_helper.ps1'):
            plan = plan_development(changeset(catalog, entry(hooks[0]), entry(path)), catalog,
                                    consumers=self._consumer_reference(), product_root=product_inputs().root)
            self._prove_plan('P8:mixed:' + path, plan, GateLevel.T2, (ReasonCode.INCOMPLETE_EDGE,), full=True)
            def retained_hook(candidate):
                assert 'e3_devtools.master_guard_hooks' in candidate.family_ids, 'P8: lost hook'
            lost = tuple(fid for fid in plan.family_ids if fid != 'e3_devtools.master_guard_hooks')
            self._prove('P8', retained_hook, plan, ('omitted hook', self._variant(plan, family_ids=lost,
                        triggered_family_ids=tuple(fid for fid in plan.triggered_family_ids if fid in lost))))

    def test_unowned_future_and_structural_paths_fail_closed(self, catalog):
        path = 'Gepetto/E3/tests/nested/test_future_drill.py'
        for kind in (ChangeKind.MODIFIED, ChangeKind.UNTRACKED):
            plan = plan_development(changeset(catalog, entry(path, kind=kind)), catalog,
                                    consumers=self._consumer_reference(), product_root=product_inputs().root)
            self._prove_plan('P9:unowned:' + kind.value, plan, GateLevel.T2, None, full=True)
            def tool_only(candidate):
                assert not set(candidate.family_ids) & set(DRILL_FAMILY_IDS), 'P9: tool-only projection'
            self._prove('P9', tool_only, plan, ('projected self-test', self._variant(plan, family_ids=plan.family_ids + (DRILL_FAMILY_IDS[0],))))
        path = 'Gepetto/E3/tests/contracts/test_new_shape.py'
        plan = plan_development(changeset(catalog, entry(path, kind=ChangeKind.UNTRACKED)), catalog,
                                consumers=self._consumer_reference(), product_root=product_inputs().root)
        self._prove_plan('P9:structural', plan, GateLevel.T2, (ReasonCode.STRUCTURAL_EXPANSION,), full=True)


LANE_LIFECYCLE_FAMILY_IDS = (
    "dev.dependency_surface_preflight",
    "dev.gate_evidence_verified",
    "dev.integration_candidate_state_machine",
    "dev.mutation_sentinel",
)
DEV_LANES_FACADE_FAMILY_IDS = tuple(sorted((
    *LANE_LIFECYCLE_FAMILY_IDS,
    "dev.lanes_fact_sheet_consistency",
)))
DEV_LANES_MATRIX = DEV_LANES_MATRIX_MODULES
LIFECYCLE_DRILL_MODULE = "Gepetto/E3/tests/test_lifecycle_drills.py"
CONTROL_STATE_MODULE = "Gepetto/E3/tests/test_control_state_drills.py"
PARK_DRILL_MODULE = "Gepetto/E3/tests/test_park_drills.py"
SELFCHECK_DRILL_MODULE = "Gepetto/E3/tests/test_selfcheck_drills.py"


class TestLaneLifecycleFamilyCompletion:
    """The four Families `tools/dev-lanes.ps1` triggers were three
    INCOMPLETE edges and one complete one, which made every edit to the tool a
    GLOBAL sweep. They are complete now, and completeness is a claim about
    evidence, so each proof below is measured against what pytest collects rather
    than against a list someone kept up to date by hand."""

    def test_every_lane_lifecycle_family_is_derivable_complete_e3_evidence(self, catalog):
        for family_id in LANE_LIFECYCLE_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.owner == "E3", family_id
            assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE, family_id
            assert family.fallback == "OWNER:E3", family_id
            assert family.semantic_proof_required is True, family_id
            assert any(
                member.required and member.role is not None for member in family.members
            ), family_id
            for surface in DEV_LANES_CONTROLLER:
                assert surface in family.triggers, (family_id, surface)

    def test_no_lane_lifecycle_family_edge_is_left_incomplete(self, catalog):
        # The planner reaches T1 only when EVERY Family a surface triggers is
        # complete, so a single leftover INCOMPLETE edge on this trigger would
        # make the whole completion inert. Stated against the trigger, not
        # against the four ids, so a Family added here later cannot slip past.
        for family in catalog.families:
            if "tools/dev-lanes.ps1" in family.triggers:
                assert family.edge_quality is not EdgeQuality.INCOMPLETE, family.id

    def test_the_families_name_the_surfaces_the_tool_actually_calls(self, catalog):
        # Measured against the script: dev-lanes.ps1 shells out to the T3 module
        # for the candidate fingerprint, the candidate-bound plan and the bundle
        # check, so that module is part of what these properties depend on.
        from gepetto_devinfra.quality.repository_policy import DEVINFRA, maintained_location
        from tests.process_support import TOOL_ROOT
        addresses = [maintained_location(rel) for rel in DEV_LANES_CONTROLLER]
        assert all(world == DEVINFRA for world, physical in addresses)
        script = "\n".join((TOOL_ROOT / physical).read_text(encoding="utf-8") for world, physical in addresses)
        assert "gepetto_devinfra.quality.integration" in script
        for family_id in (
            "dev.integration_candidate_state_machine",
            "dev.gate_evidence_verified",
            "dev.mutation_sentinel",
        ):
            assert "Gepetto/E3/quality/integration.py" in catalog.family(family_id).triggers
        # The execute leg of that same module builds its provider command in the
        # execution module, and the production-workflow evidence drives it.
        assert "Gepetto/E3/quality/execution.py" in catalog.family(
            "dev.gate_evidence_verified"
        ).triggers
        # And nothing claims a dependency on the lane wrapper: dev-lanes.ps1 never
        # invokes it, so naming it here would be decoration, not a dependency.
        for family_id in LANE_LIFECYCLE_FAMILY_IDS:
            assert "tools/lane-exec.ps1" not in catalog.family(family_id).triggers

    def test_the_lane_lifecycle_families_partition_the_dev_lanes_matrix_exactly(self, catalog):
        """Completeness, measured. Every case in the matrix belongs to exactly one
        Family -- none left over (a case the tool's own gate would not run) and
        none named twice (a case charged to two properties).

        The hook Family joins the four here for one case: the checkout-bytes
        contract lives in this module but proves a `.githooks` property, so it is
        owned there. Excluding it would leave that case unowned, which is the very
        defect this proof exists to catch."""
        module_nodes = set()
        for module in DEV_LANES_MATRIX:
            module_nodes.update(
                node for node in collect(module)
                if node.startswith(module + "::")
            )
        assert module_nodes, "the matrix must collect, or this proves nothing"
        owners: dict[str, list[str]] = {}
        for family_id in (*LANE_LIFECYCLE_FAMILY_IDS, "dev.master_guard_hooks"):
            for member in catalog.family(family_id).members:
                selector = member.id.removeprefix("pytest:")
                if not any(selector == module or selector.startswith(module + "::")
                           for module in DEV_LANES_MATRIX):
                    continue
                hit = {node for node in module_nodes if selects(selector, node)}
                assert hit, (family_id, selector, "selects nothing")
                for node in hit:
                    owners.setdefault(node, []).append(f"{family_id}::{selector}")
        assert sorted(module_nodes - set(owners)) == []
        assert {node: names for node, names in owners.items() if len(names) > 1} == {}

    def test_the_drills_are_named_where_they_drill_and_nowhere_else(self, catalog):
        """The drills reach the states the matrix cannot reproduce in
        place. BL-147 AP-3: the lifecycle drill module belongs to
        `dev.drill_lifecycle_status` alone, and the state machine names no drill
        module any more -- it names the matrix it owns."""
        module_nodes = {
            node for node in collect(LIFECYCLE_DRILL_MODULE)
            if node.startswith(LIFECYCLE_DRILL_MODULE + "::")
        }
        assert module_nodes
        owners: dict[str, list[str]] = {}
        for family_id in (
            *LANE_LIFECYCLE_FAMILY_IDS, "dev.master_guard_hooks", *DRILL_FAMILY_IDS,
        ):
            for member in catalog.family(family_id).members:
                selector = member.id.removeprefix("pytest:")
                if not selector.startswith(LIFECYCLE_DRILL_MODULE):
                    continue
                for node in module_nodes:
                    if selects(selector, node):
                        owners.setdefault(node, []).append(family_id)
        assert sorted(module_nodes - set(owners)) == []
        assert {node: names for node, names in owners.items() if len(names) > 1} == {}
        # The NARROW: no drill module or node is the state machine's any more.
        state_machine = {
            member.id.removeprefix("pytest:").partition("::")[0]
            for member in catalog.family("dev.integration_candidate_state_machine").members
        }
        assert not state_machine & set(DRILL_MODULES)
        for module, family_id in (
            (CONTROL_STATE_MODULE, "dev.drill_control_state"),
            (PARK_DRILL_MODULE, "dev.drill_park"),
            (SELFCHECK_DRILL_MODULE, "dev.drill_selfcheck"),
            (LIFECYCLE_DRILL_MODULE, "dev.drill_lifecycle_status"),
        ):
            assert DRILL_MODULE_OF[family_id] == module

    def test_every_member_selector_still_resolves_to_collected_evidence(self, catalog):
        """A node id that stopped resolving selects nothing, and a batch that
        selects nothing passes. `dev.integration_candidate_state_machine` carried
        exactly that defect into this AP -- a class named `TestLockContention`
        that had been renamed `TestRunContention` -- so the class name is proven
        against collection now instead of being trusted. The catalog is the
        reference candidate's own (BL-182 A1): a DYNAMIC member is whatever that
        candidate tagged, so a renamed or moved tagged test still resolves."""
        universe = collect_world("product-candidate", "Gepetto") | collect_world("devinfra", "tests")
        assert len(universe) > 1000, "the collect-only run must have succeeded"
        candidate = reference_catalog(context())
        unresolved = [
            (family.id, selector)
            for family, _member, selector in required_pytest_members(candidate)
            if not any(selects(selector, node) for node in universe)
        ]
        assert unresolved == []

    @pytest.mark.parametrize("surface", DEV_LANES_CONTROLLER)
    def test_unowned_controller_surface_remains_fail_closed(self, catalog, surface):
        plan=plan_development(changeset(catalog,entry(surface)),catalog,product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert not set(plan.family_ids)&set(DEV_LANES_FACADE_FAMILY_IDS)
        assert any(b.provider=='full_pytest' for b in plan.batches)


class TestProcessDeselectionInvariant:
    """D24's binding invariant: no plan may attest a `process`-marked member
    without executing it.

    The `live` guard above holds its property by forbidding such members outright
    -- host contact has no place in a gate. `process` is the opposite case: the
    evidence is wanted, it just costs minutes, so it is kept OUT of the
    substituting run rather than out of the catalog, and these proofs are about
    that exemption actually happening."""

    def test_the_marker_exempt_set_is_the_two_subprocess_bodies_and_nothing_else(
        self, catalog
    ):
        """D26/E2 added the drill tree to the dev-lanes matrix. Both bodies build
        throwaway repositories and drive real shells; nothing else in the catalog
        costs that, and nothing else may claim the exemption."""
        exempt = marker_exempt_members(catalog)
        # BL-163 AP-4 (F163-08): no process-marked evidence is projected into
        # product plans any more; the hook drills are DevInfra self-tests.
        assert {family for family,_ in marker_exempt_members(product_catalog(catalog))} == set()
        assert exempt, "the exemption must have members, or the mechanism is untested"
        # BL-147 AP-3: the drill surface is eight Families; the session guard
        # left the exemption with its replica.
        # BL-178 WO-1h-B: the external hook module is the third process body; it
        # drives real hooks through `lanes` exactly as the matrix does.
        assert {family_id for family_id, _ in exempt} == set(
            LANE_LIFECYCLE_FAMILY_IDS
        ) | {"dev.master_guard_hooks", "dev.bound_export_execution", *DRILL_FAMILY_IDS}
        bodies = set(DEV_LANES_MATRIX) | {"Gepetto/E3/tests", "tests/devtools/test_external_hooks.py"}
        for _family, member_id in exempt:
            path = member_id.removeprefix("pytest:").partition("::")[0]
            assert any(
                path == body or path.startswith(body + "/") for body in bodies
            ), member_id

    def test_no_member_is_deselected_out_of_its_own_family_execution_path(self, catalog):
        """The property MUST-1 asks for, stated per Family.

        For every Family, in the plan its own trigger produces and in the GLOBAL
        plan alike, each required member lands on a batch whose provider really
        executes it. `full_pytest` executes a member only if the run does not
        deselect a marker that member declares."""
        dropped = execution_module.full_pytest_deselected(PlanLifecycle.DEVELOPMENT)
        plans = [
            plan_development(changeset(catalog, entry(trigger)), catalog, product_root=product_inputs().root)
            for trigger in ("tools/dev-lanes.ps1", ".githooks/pre-push")
        ]
        plans.append(plan_development(changeset(catalog, entry("Gepetto/M2/service.py")), catalog, product_root=product_inputs().root))
        for plan in plans:
            for batch in plan.batches:
                if batch.provider != "full_pytest":
                    continue
                for reference in batch.members:
                    member = next(
                        item for item in catalog.family(reference.family_id).members
                        if item.id == reference.member_id
                    )
                    assert set(member.deselected_markers) & dropped == set(), (
                        plan.requested_gate, reference
                    )

    def test_the_global_hard_case_runs_the_matrix_instead_of_thinning_it(self, catalog):
        """The case D24 names: a changeset that is GLOBAL *and* points at a
        tooling Family whose members are `process`-marked. Under GLOBAL the pytest
        members substitute into `full_pytest`, which deselects those members -- so
        without the exemption the batch would exit 0 on thousands of other tests
        and the receipt would attest a matrix that never ran."""
        # The live product view has no marker-exempt member since BL-163 AP-4; the
        # real-shaped case is the pre-AP-4 hook drill projection.
        catalog = with_projected_hook_drills(catalog)
        plan = plan_development(changeset(
            catalog,
            entry("tools/dev-lanes.ps1"),
            entry("Gepetto/E3/quality/execution.py"),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert_global_substitution_shape(catalog, plan)
        ordinary = [batch for batch in plan.batches if batch.provider == "pytest"]
        assert len(ordinary) == 1
        # `execution.py` is a machinery path, so the D26 sweep forces every
        # process Family TRIGGERED here -- the whole exemption is bound and runs.
        assert {
            (reference.family_id, reference.member_id) for reference in ordinary[0].members
            if any(m.id==reference.member_id and set(m.deselected_markers) & {"live", "process"} for m in catalog.family(reference.family_id).members)
        } == marker_exempt_members(product_catalog(catalog))
        assert ordinary[0].required_context.privilege is PrivilegeLevel.STANDARD

    def test_a_plan_that_folds_a_marked_member_into_the_full_run_is_refused(self, catalog):
        """The other half of run-or-block. The planner will not build such a plan,
        but a stale one on disk, or a hand-written one, must not be executable --
        so the refusal lives where the plan is bound to the live catalog, not only
        where it is built."""
        # The live product view has no marker-exempt member since BL-163 AP-4; the
        # real-shaped case is the pre-AP-4 hook drill projection.
        catalog = with_projected_hook_drills(catalog)
        # A machinery path: GLOBAL, and the conservative sweep makes every
        # process Family TRIGGERED, so the plan really does bind marker-exempt
        # evidence for the fold to attack.
        plan = plan_development(
            changeset(catalog, entry("Gepetto/E3/quality/planner.py")), catalog,
            product_root=product_inputs().root,
        )
        validate_development_plan(plan, catalog)

        full = next(batch for batch in plan.batches if batch.provider == "full_pytest")
        ordinary = next(batch for batch in plan.batches if batch.provider == "pytest")
        merged = replace(
            full,
            id="batch:pending",
            members=tuple(sorted(
                set(full.members) | set(ordinary.members),
                key=lambda item: (item.family_id, item.member_id),
            )),
        )
        merged = replace(merged, id=execution_module._batch_identity(merged))
        thinned = EvidencePlan.create(
            requested_gate=plan.requested_gate,
            lifecycle=plan.lifecycle,
            source_identity=plan.source_identity,
            catalog_digest=plan.catalog_digest,
            family_ids=plan.family_ids,
            triggered_family_ids=plan.triggered_family_ids,
            reasons=plan.reasons,
            batches=tuple(
                batch for batch in plan.batches if batch.provider not in ("full_pytest", "pytest")
            ) + (merged,),
        )
        with pytest.raises(ContractError, match="without executing|tool-owned|repository|Full pytest"):
            validate_development_plan(thinned, catalog)


PROCESS_FAMILY_IDS = tuple(sorted((
    "dev.bound_export_execution",
    "dev.dependency_surface_preflight",
    "dev.gate_evidence_verified",
    "dev.integration_candidate_state_machine",
    "dev.master_guard_hooks",
    "dev.mutation_sentinel",
    *DRILL_FAMILY_IDS,
)))
CATALOG_MODULES = (
    "Gepetto/E3/quality/catalog.py",
    "Gepetto/E3/quality/catalog_devinfra.py",
    "Gepetto/E3/quality/catalog_scoped.py",
    "Gepetto/E3/quality/catalog_shared.py",
)
MACHINERY_MODULES = (
    "Gepetto/E3/quality/contracts.py",
    "Gepetto/E3/quality/execution.py",
    "Gepetto/E3/quality/integration.py",
    "Gepetto/E3/quality/planner.py",
)


def process_families(catalog):
    return {
        family.id for family in catalog.families
        if any(member.required and set(member.deselected_markers) & {"live", "process"} for member in family.members)
    }


def executed_members(catalog, plan):
    """Every member some batch in this plan will actually run.

    A `full_pytest` batch runs the package minus the markers it deselects, so a
    member it binds counts as executed only if the run keeps it -- which is the
    property the whole D24/D26 pair exists to preserve.
    """
    dropped = execution_module.full_pytest_deselected(plan.lifecycle)
    executed = set()
    for batch in plan.batches:
        for reference in batch.members:
            member = next(
                item for item in catalog.family(reference.family_id).members
                if item.id == reference.member_id
            )
            if batch.provider == "full_pytest" and set(member.deselected_markers) & dropped:
                continue
            executed.add((reference.family_id, reference.member_id))
    return executed


class TestSelectionProvenance:
    """D26. The plan records, per selected Family, whether a changed path pointed
    at it, and that answer decides one thing: whether the plan claims the
    Family's marker-exempt evidence.

    The point is not cheapness. It is that a GLOBAL fallback selects every Family
    as a blanket, and a blanket is a poor reason to spend minutes proving a
    property nothing touched -- so long as not spending them is honest, which it
    is only because the evidence is dropped from the claim rather than from the
    run."""

    def test_a_routine_module_change_claims_no_subprocess_evidence(self, catalog):
        # The subject was `Gepetto/M2/service.py` until BL-138 AP-3d promoted the
        # M2 boundary, which is exactly the point of promoting it: that path is
        # contained now, not GLOBAL. What this proves is about a GLOBAL plan, so
        # it moved to a path that still is one -- `access_service.py`, under the
        # S1 boundary, which remains incomplete.
        # BL-147 AP-4 WO-4-C: `access_service.py` left GLOBAL too -- its peer
        # Families' fallback resolves through the consumer map now -- so the
        # subject is an unmapped path, which nothing will ever bound.
        # The live product view has no marker-exempt member since BL-163 AP-4; the
        # real-shaped case is the pre-AP-4 hook drill projection.
        catalog = with_projected_hook_drills(catalog)
        plan = plan_development(
            changeset(catalog, entry("Gepetto/new_unknown.py")),
            catalog,
             product_root=product_inputs().root,
         )
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        # Every process Family is selected -- GLOBAL selects everything -- and
        # none of them is triggered, so none of their matrices is claimed.
        assert process_families(product_catalog(catalog)) <= set(plan.family_ids)
        assert process_families(product_catalog(catalog)) & set(plan.triggered_family_ids) == set()
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "node_test", "pytest_assessment"
        }
        assert not any(catalog.family(r.family_id).members and any(m.deselected_markers for m in catalog.family(r.family_id).members if m.id==r.member_id) for batch in plan.batches for r in batch.members)
        assert_global_substitution_shape(catalog, plan)

    def test_what_is_not_claimed_is_also_not_executed_and_the_reverse(self, catalog):
        """The invariant in both directions, over every shape this AP produces.

        TRIGGERED means executed and attested; untriggered means neither. A plan
        that attested without executing was D24's failure; a plan that executed
        without claiming would be this AP's, and neither is reachable."""
        cases = [
            "Gepetto/M2/service.py",
            "tools/dev-lanes.ps1",
            "Gepetto/E3/tests/test_lifecycle_drills.py",
            "Gepetto/E3/quality/catalog.py",
            "Gepetto/E3/quality/execution.py",
            ".githooks/pre-push",
            "tools/lane-exec.ps1",
        ]
        for path in cases:
            plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
            claimed = {
                (family_id, member.id)
                for family_id in plan.family_ids
                for member in product_catalog(catalog).family(family_id).members
                if member.required and set(member.deselected_markers) & {"live", "process"}
                and plan.triggered(family_id)
            }
            unclaimed = marker_exempt_members(product_catalog(catalog)) - claimed
            executed = executed_members(catalog, plan)
            assert claimed <= executed, (path, sorted(claimed - executed))
            assert unclaimed & executed == set(), (path, sorted(unclaimed & executed))

    def test_unowned_wrapper_keeps_full_product_evidence(self, catalog):
        plan=plan_development(changeset(catalog,entry('tools/dev-lanes.ps1')),catalog,product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids)=={f.id for f in product_catalog(catalog).families}
        assert any(b.provider=='full_pytest' for b in plan.batches)
        assert not set(plan.family_ids)&set(DEV_LANES_FACADE_FAMILY_IDS)

    def test_a_drill_change_triggers_its_own_prefix_and_nothing_heavier(self, catalog):
        plan=plan_development(changeset(catalog,entry(LIFECYCLE_DRILL_MODULE)),catalog,product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert not set(plan.family_ids)&set(DRILL_FAMILY_IDS)
        assert not set(plan.family_ids)&set(DEV_LANES_FACADE_FAMILY_IDS)
        validate_development_plan(plan,catalog)

    @pytest.mark.parametrize("path", CATALOG_MODULES + MACHINERY_MODULES)
    def test_every_forcing_condition_sweeps_every_process_family(self, catalog, path):
        """The fail-closed core. Provenance decides what to skip by trusting
        triggers; these are the changes that can make that trust wrong -- the
        catalog defines the triggers, the machinery decides what a trigger means
        -- so both pay full price regardless of what they appear to point at."""
        # The live product view has no marker-exempt member since BL-163 AP-4; the
        # real-shaped case is the pre-AP-4 hook drill projection.
        catalog = with_projected_hook_drills(catalog)
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert process_families(product_catalog(catalog)) <= set(plan.triggered_family_ids)
        ordinary = [batch for batch in plan.batches if batch.provider == "pytest"]
        assert len(ordinary) == 1
        assert {
            (reference.family_id, reference.member_id)
            for reference in ordinary[0].members
            if any(m.id==reference.member_id and set(m.deselected_markers) & {"live", "process"} for m in catalog.family(reference.family_id).members)
        } == marker_exempt_members(product_catalog(catalog))

    @pytest.mark.parametrize("path", CATALOG_MODULES)
    def test_a_catalog_module_forces_the_sweep_through_its_reason(self, catalog, path):
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert tuple(reason.code for reason in plan.reasons) == (ReasonCode.CATALOG_CHANGE,)

    @pytest.mark.parametrize("path", MACHINERY_MODULES)
    def test_a_machinery_module_forces_the_sweep_through_its_path(self, catalog, path):
        """Not through its reason: `contracts.py` and its neighbours report the
        ordinary shared-surface reason, so the forcing has to be path-based or
        they would broaden the gate without paying for the trust they undermine."""
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.SHARED_GLOBAL_SURFACE,
        )
        assert process_families(product_catalog(catalog)) <= set(plan.triggered_family_ids)

    def test_a_neighbouring_quality_module_broadens_without_forcing(self, catalog):
        """The rule is narrow on purpose. `source.py` is a shared global surface
        like the others, but it is neither the catalog nor the planning machinery,
        so it broadens the gate and claims no subprocess evidence."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/E3/quality/source.py")), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T2
        assert process_families(product_catalog(catalog)) & set(plan.triggered_family_ids) == set()
        assert not any(catalog.family(r.family_id).members and any(m.deselected_markers for m in catalog.family(r.family_id).members if m.id==r.member_id) for batch in plan.batches for r in batch.members)

    def test_a_plan_may_not_execute_evidence_it_records_as_swept(self, catalog):
        """The other direction of the invariant, enforced where a plan is bound to
        the live catalog. A hand-written plan that runs an untriggered Family's
        matrix would attest under a completeness claim it never made."""
        # `access_service.py` rather than `M2/service.py` since AP-3d: the
        # smuggling has to be attempted against a GLOBAL plan, and M2 is
        # contained now. The process evidence to smuggle is the pre-AP-4 hook
        # projection: the live product view carries none (F163-08).
        catalog = with_projected_hook_drills(catalog)
        swept = plan_development(
            changeset(catalog, entry("Gepetto/new_unknown.py")),
            catalog,
             product_root=product_inputs().root,
         )
        validate_development_plan(swept, catalog)
        forced = plan_development(
            changeset(catalog, entry("Gepetto/E3/quality/planner.py")), catalog,
            product_root=product_inputs().root,
        )
        # Select the unclaimed process evidence, independent of batch ordering.
        family = catalog.family("dev.master_guard_hooks")
        assert not swept.triggered(family.id)
        ordinary, reference = next(
            (batch, ref)
            for batch in forced.batches if batch.provider == "pytest"
            for ref in batch.members if ref.family_id == family.id
            if any(member.id == ref.member_id and member.deselected_markers
                   for member in family.members)
        )
        ordinary = replace(ordinary, members=(reference,))
        ordinary = replace(ordinary, id=execution_module._batch_identity(ordinary))
        smuggled = EvidencePlan.create(
            requested_gate=swept.requested_gate,
            lifecycle=swept.lifecycle,
            source_identity=swept.source_identity,
            catalog_digest=swept.catalog_digest,
            family_ids=swept.family_ids,
            triggered_family_ids=swept.triggered_family_ids,
            reasons=swept.reasons,
            batches=swept.batches + (ordinary,),
        )
        with pytest.raises(ContractError, match="swept rather than triggered"):
            validate_development_plan(smuggled, catalog)

    def test_provenance_narrows_only_marker_exempt_evidence(self, catalog):
        """Nothing else moves. Every ordinary member of every selected Family is
        still required in a swept GLOBAL plan -- the Full-pytest run really does
        execute those, so there was never anything to be honest about."""
        plan = plan_development(changeset(catalog, entry("Gepetto/M2/service.py")), catalog, product_root=product_inputs().root)
        bound = {
            (reference.family_id, reference.member_id)
            for batch in plan.batches for reference in batch.members
        }
        expected = {
            (family_id, member.id)
            for family_id in plan.family_ids
            for member in product_catalog(catalog).family(family_id).members
            if member.required and not member.deselected_markers
        }
        assert bound == expected


class TestMarkerLegality:
    """MUST-3. The `process` marker is a licence to be skipped, so where it may
    sit is enforced by the contracts rather than left to review."""

    def test_a_marker_may_only_sit_on_a_complete_edge(self, catalog):
        family = catalog.family("dev.integration_candidate_state_machine")
        assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE
        with pytest.raises(ContractError, match="only DERIVABLE_COMPLETE"):
            replace(family, edge_quality=EdgeQuality.EXPLICIT)
        with pytest.raises(ContractError, match="only DERIVABLE_COMPLETE"):
            replace(
                family, edge_quality=EdgeQuality.INCOMPLETE, fallback="OWNER:E3",
            )

    def test_every_marker_carrying_family_is_complete_in_the_live_catalog(self, catalog):
        assert process_families(catalog) == set(PROCESS_FAMILY_IDS)
        for family_id in PROCESS_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE, family_id
            assert family.triggers, family_id

    def test_marker_exempt_evidence_must_be_reachable_from_some_trigger(self, catalog):
        """The catalog half of the honesty condition. Provenance gates this
        evidence on triggers, so a path hosting it that no binding Family's
        trigger names would be skipped by every plan ever built."""
        stranded = EvidenceFamily(
            schema_version=1,
            id="dev.stranded",
            property="A property whose evidence no trigger can reach.",
            owner="E3",
            evidence_category=EvidenceCategory.DEVINFRA,
            observation_scope=ObservationScope.BOUNDED,
            triggers=("tools/dev-lanes.ps1",),
            edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:E3",
            semantic_proof_required=True,
            non_vacuity_required=False,
            members=(EvidenceMember(
                "pytest:Gepetto/E3/tests/test_drill_harness.py::test_nothing_names_me",
                "pytest",
                MemberRole.ORACLE,
                MemberDerivation.INDEPENDENT,
                deselected_markers=("process",),
            ),),
        )
        # Reachable while the drill Family covers that tree...
        fixture_catalog(
            catalog.schema_version,
            catalog.families + (stranded,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        # ...and refused the moment it is not.
        without_drills = tuple(
            family for family in catalog.families
            if family.id != "dev.drill_harness"
        )
        with pytest.raises(ContractError, match="no Family trigger can reach"):
            fixture_catalog(
                catalog.schema_version,
                without_drills + (stranded,),
                catalog.provider_contexts,
                tuple(
                    replace(
                        boundary,
                        blocking_family_ids=tuple(
                            family_id for family_id in boundary.blocking_family_ids
                            if family_id != "dev.drill_harness"
                        ),
                    ) for boundary in catalog.owner_boundaries
                ),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )
