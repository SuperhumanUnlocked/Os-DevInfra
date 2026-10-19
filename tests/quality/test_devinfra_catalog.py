"""Adversarial proofs for the frozen E3 Development-Infrastructure catalog."""

from __future__ import annotations

from functools import cache

from tests.product_reference import reference as product_inputs
from gepetto_devinfra.quality import catalog as catalog_module

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from gepetto_devinfra.devtools.dep_surface import DEPENDENCY_CONTRACT_FILES
from gepetto_devinfra.quality import (
    DESELECTABLE_MARKERS,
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
    representative_catalog,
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
    DEV_LANES_HOOKS,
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
from gepetto_devinfra.quality.worlds import DependencyDeltas
from tests.quality import (
    planned_with_additions,
    assert_boundary_shape,
    assert_catalog_owners,
    assert_global_substitution_shape,
    marker_exempt_members,
)
from gepetto_devinfra.quality.worlds import pytest_provider_for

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
    "dev.ownership_ratchet",
    "dev.mirror_parity",
    "dev.t0_parallel_policy",
    "dev.quality_engine_core",
    "dev.quality_catalog",
    "dev.quality_gate_timing",
    "dev.quality_node_trace",
    "dev.quality_engine_tests",
    "dev.worktree_mode_observation",
    "dev.dev_binary_channel",
    "dev.consumer_map_parity",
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
    return representative_catalog(context())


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
    return EvidenceCatalog(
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
        assert len(DEV_INFRA_FAMILY_IDS) == len(set(DEV_INFRA_FAMILY_IDS)) == 24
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
                assert (product_inputs().root / selector.split("::", 1)[0]).exists(), (family.id, member.id)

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
    def test_bounded_complete_change_selects_exact_family(self, catalog):
        path = "Gepetto/E3/devtools/provenance.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(catalog, {"dev.lane_provenance"}, path)
        assert plan.reasons == ()

    def test_lane_wrapper_change_selects_exact_complete_union_and_contexts(self, catalog):
        plan = plan_development(changeset(catalog, entry("tools/lane-exec.ps1")), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == (
            "dev.basetemp_privilege_isolation",
            "dev.gate_declaration",
            "dev.run_result_contract",
            "dev.shell_python_identity",
            # AP-3c WO-5 (F138-07). The wrapper's T0 PYTEST_ADDOPTS policy is its
            # own property and its own Family now; before, these twelve cases
            # were attested by `dev.basetemp_privilege_isolation`, whose property
            # names basetemp isolation and not the parallel decision.
            "dev.t0_parallel_policy",
        )
        assert {batch.provider for batch in plan.batches} == {"pytest", "pytest_elevated"}

    def test_incomplete_unknown_and_structural_impact_broaden_safely(self, catalog):
        # The dependency-surface edge is closed, so the surface that used to
        # stand for INCOMPLETE here is now bounded. The unmapped neighbour below
        # is what still proves the fail-closed path.
        incomplete_path = "Gepetto/E3/devtools/dep_surface.py"
        incomplete = plan_development(changeset(catalog, entry(incomplete_path)), catalog, product_root=product_inputs().root)
        assert incomplete.requested_gate is GateLevel.T1
        # BL-147 AP-4 WO-4-D (PL R7): `dep_surface.py` feeds the catalog digest,
        # so it also runs the digest pin (`dev.catalog_map_consistency`).
        assert incomplete.family_ids == planned_with_additions(
            catalog, {"dev.dependency_surface_preflight", "dev.catalog_map_consistency"},
            incomplete_path,
        )
        assert incomplete.reasons == ()

        unknown_path = "Gepetto/E3/devtools/new_guard.py"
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
                "full_pytest", "pytest_elevated", "node_test", "pytest_assessment"
            }
            assert_global_substitution_shape(catalog, plan)

    def test_owner_containment_requires_complete_e3_boundary(self, catalog):
        path = "tools/legacy_helper.ps1"
        global_plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert global_plan.requested_gate is GateLevel.T2
        assert set(global_plan.family_ids) == {family.id for family in catalog.families}

        complete = complete_e3_boundary(catalog)
        contained = plan_development(changeset(complete, entry(path)), complete, product_root=product_inputs().root)
        assert contained.requested_gate is GateLevel.T2
        assert set(contained.family_ids) == set(complete.boundary("E3").blocking_family_ids)
        # BL-147 AP-1b: the E3 boundary blocks on the assessment Families, which
        # run in their own dependency world.
        assert {batch.provider for batch in contained.batches} == {
            "pytest", "pytest_elevated", "pytest_assessment"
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
        assert plan.family_ids == self.EXPECTED_LOCKFILE_FAMILIES[path]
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
        assert plan.family_ids == (
            "assessment.evaluation_pipeline",
            "cross.world_lock_parity",
            "dev.dependency_surface_preflight",
            "ec_device_agents.target_launch_contract",
            "epoptis.dependency_reporting",
        )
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
        assert plan.family_ids == tuple(sorted(expected))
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
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert "dev.dependency_surface_preflight" in plan.triggered_family_ids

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
            assert set(plan.family_ids) == {family.id for family in catalog.families}, path


class TestAssessmentContractMapping:
    def test_assessment_contract_family_is_explicit_and_locally_owned(self, catalog):
        family = catalog.family("assessment.contracts")
        assert family.owner == "E3"
        assert family.edge_quality.value == "EXPLICIT"
        assert family.triggers == (
            "Gepetto/E3/assessment/__init__.py",
            "Gepetto/E3/assessment/contracts.py",
            "Gepetto/E3/assessment/tests/test_contracts.py",
        )
        # BL-147 AP-1b: executed by the Assessment dependency world.
        assert tuple(member.id for member in family.members) == (
            "pytest-assessment:Gepetto/E3/assessment/tests/test_contracts.py",
        )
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
            {"assessment.contracts", "assessment.evaluation_pipeline", "dev.ownership_ratchet"},
            "Gepetto/E3/assessment/__init__.py", "Gepetto/E3/assessment/contracts.py",
            "Gepetto/E3/assessment/tests/test_contracts.py",
        )
        assert plan.reasons == ()
        # BL-147 AP-1b: the assessment evidence runs in its own world; only the
        # ratchet (a devinfra oracle over the root collection) stays plain pytest.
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
        # The parity Family every `.py` change selects is the one root batch.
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
            "full_pytest", "pytest_elevated", "node_test", "pytest_assessment"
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
            "Gepetto/E3/comms_harness/",
            "Gepetto/E3/devtools/",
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
        reordered = EvidenceCatalog(
            catalog.schema_version,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert serialize(reordered) == serialize(catalog)
        path = "Gepetto/E3/devtools/provenance.py"
        forward = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        reverse = plan_development(changeset(reordered, entry(path)), reordered, product_root=product_inputs().root)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_invalid_family_and_e3_boundary_references_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family"):
            EvidenceCatalog(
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
            EvidenceCatalog(
                catalog.schema_version,
                catalog.families,
                catalog.provider_contexts,
                boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )


REPO_ROOT = product_inputs().root


@cache
def collect(*arguments: str) -> set[str]:
    """Node ids pytest would select, via a real collect-only run.

    Measured rather than parsed: a declaration about what a selector picks up is
    only worth what pytest itself says, and decorators, fixtures, parametrisation
    and marker inheritance are not readable from the source text.
    """
    completed = subprocess.run(
        [str(product_inputs().python), "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", *arguments,
         *(f"--ignore={root}" for root in execution_module.WORLD_ROOTS.values())],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    assert completed.returncode in (0, 5), completed.stdout[-6000:] + completed.stderr[-2000:]
    nodes = {
        line.strip() for line in completed.stdout.splitlines()
        if "::" in line and not line.startswith(" ")
    }
    # Catalog selectors keep their identity while split oracles live in the tool.
    logical = "Gepetto/E3/devtools/tests/test_dep_surface.py"
    requested = arguments[0] if arguments else "Gepetto"
    if requested == "Gepetto" or requested.startswith(logical):
        tool = Path(__file__).resolve().parents[2]
        physical = "tests/devtools/test_dep_surface.py"
        suffix = requested[len(logical):] if requested.startswith(logical) else ""
        moved = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "--collect-only", "-q",
             "-p", "no:cacheprovider", physical + suffix, *arguments[1:]],
            cwd=tool, capture_output=True, text=True, check=False,
            env={**os.environ, "PYTHONPATH": str(tool)},
        )
        assert moved.returncode in (0, 5), moved.stdout[-6000:] + moved.stderr[-2000:]
        classes = ("TestClassify", "TestScan", "TestChangedFiles", "TestRender")
        for line in moved.stdout.splitlines():
            node = line.strip()
            if any(node.startswith(physical + "::" + name + "::") for name in classes):
                nodes.add(logical + node[len(physical):])
    return nodes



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
            if member.required and member.provider == "pytest":
                yield family, member, member.id.removeprefix("pytest:")


class TestLiveDeselectionInteraction:
    """D21. `full_pytest` deselects the `live` marker, so a required member that
    is live-marked would be silently dropped from a substituted run.

    Measured on this tree: that case does NOT fail closed at runtime --
    the batch still exits 0 because thousands of other tests pass, and the
    deselected member is attested PASS without ever executing. Escalated for PL.
    Until the provider learns to notice, the invariant is held HERE: no required
    member may be live-marked, and this test goes red the day one is.
    """

    collect = staticmethod(collect)

    def test_no_required_member_is_live_marked(self, catalog):
        """The invariant the runtime cannot yet enforce.

        Every required pytest member is resolved against the set of live-marked
        tests. A member naming a live test -- or a whole file whose tests are all
        live -- would be deselected inside `full_pytest` and attested anyway.
        """
        live = self.collect("Gepetto", "-m", "live")
        assert live, "the live marker must still select something, or this proves nothing"
        live_files = {node.split("::")[0] for node in live}

        offenders = []
        for family in catalog.families:
            for member in family.members:
                if not member.required or member.provider != "pytest":
                    continue
                selector = member.id.removeprefix("pytest:")
                path, separator, _ = selector.partition("::")
                if separator and selector in live:
                    offenders.append((family.id, selector, "names a live test"))
                elif not separator and path in live_files:
                    # The file is a member and holds live tests: the member still
                    # runs, but its evidence is quietly thinner than it looks.
                    remaining = self.collect(path, "-m", "not live")
                    if not remaining:
                        offenders.append((family.id, selector, "all tests live"))
        assert offenders == [], offenders

    def test_no_required_member_names_a_file_that_holds_live_tests(self, catalog):
        """D22-b closed the last one.

        Measured: `epoptis.dependency_reporting` named `test_world_state.py`
        whole while three of its tests were deselected -- the receipt credited
        more than the run produced. A file-level member of a mixed module is
        exactly that defect, so none may exist.
        """
        live_files = {node.split("::")[0] for node in self.collect("Gepetto", "-m", "live")}
        file_members = {
            member.id.removeprefix("pytest:")
            for family in catalog.families for member in family.members
            if member.required and member.provider == "pytest"
            and "::" not in member.id.removeprefix("pytest:")
        }
        assert sorted(file_members & live_files) == []

    def test_no_module_mixes_live_and_offline_tests_any_more(self, catalog):
        """BL-138 AP-X-3-FIX (F138-11) replaced the D22-b exception with its
        absence.

        This used to assert that `test_world_state.py`'s node-level selectors
        resolved to exactly the tests surviving `-m "not live"` -- the honest
        way to live with one mixed module. There is now no mixed module to live
        with: every `live` node in the repository sits in a file that is wholly
        live, so a member is either credited with everything its selector picks
        up or with nothing, and the twenty-six node ids that stood between those
        two cases are gone.

        Stated over the whole tree rather than over the one module the exception
        used to name, because the property is now general and a NEW mixed module
        is the thing that has to be noticed.
        """
        live_nodes = self.collect("Gepetto", "-m", "live")
        assert live_nodes, "no live tests collected; this proof would be vacuous"
        live_files = {node.split("::")[0] for node in live_nodes}
        mixed = sorted(
            path for path in live_files if self.collect(path, "-m", "not live")
        )
        assert mixed == [], (
            "these modules mix live and offline tests, so any file- or "
            "directory-level member covering them is credited with evidence the "
            f"gate never runs: {mixed}"
        )


class TestOwnershipInvariantIsReachable:
    """PL ownership invariant (BL-138 AP-10 WO-B), as catalog data.

    Every newly collected node must be Family-owned before acceptance, and
    `dev.ownership_ratchet` is what measures it. Until this WO it triggered on
    two paths, so adding an unowned test anywhere else planned a bounded T1 that
    never ran the guard -- the debt surfaced at the next GLOBAL sweep instead,
    which is the wrong place and the wrong AP.

    Catalog data rather than a planner-side collection on every plan: only a
    change that can add a node needs the guard, and only such a change pays for
    it. Measured cost of that payment: 7.61 s, one `--collect-only` over
    `_FULL_PYTEST_SCOPE` in a module-scoped fixture.
    """

    collect = staticmethod(collect)

    def test_the_ratchet_triggers_on_every_collected_test_module(self, catalog):
        """Measured against the real collection, not against a path convention:
        every file pytest collects a node from must reach the guard."""
        modules = {node.split("::")[0] for node in self.collect("Gepetto")}
        assert len(modules) > 100, f"only {len(modules)} modules; proof would be thin"
        triggers = catalog.family("dev.ownership_ratchet").triggers
        unreachable = sorted(
            module for module in modules
            if not any(trigger_matches(trigger, module) for trigger in triggers)
        )
        assert unreachable == []

    @pytest.mark.parametrize("path", [
        "Gepetto/M2/tests/test_brand_new.py",
        "Gepetto/EC/registry/tests/nested/test_deep.py",
        "Gepetto/Epoptis/dependency_reporting/tests/test_added_today.py",
        "test_at_the_repository_root.py",
    ])
    @pytest.mark.parametrize("kind", [ChangeKind.ADDED, ChangeKind.UNTRACKED])
    def test_a_test_module_that_does_not_exist_yet_still_reaches_the_guard(
        self, catalog, path, kind
    ):
        plan = plan_development(changeset(catalog, entry(path, kind=kind)), catalog, product_root=product_inputs().root)
        assert "dev.ownership_ratchet" in plan.family_ids, path
        assert "dev.ownership_ratchet" in plan.triggered_family_ids, path
        bound = {
            reference.member_id for batch in plan.batches for reference in batch.members
        }
        assert "pytest:Gepetto/E3/devtools/tests/test_ownership_ratchet.py" in bound

    @pytest.mark.parametrize("path", [
        "Gepetto/M2/service.py",
        "Gepetto/EC/registry/store.py",
        "Gepetto/E3/tests/drill_harness.py",
        "tools/lane-exec.ps1",
    ])
    def test_a_change_that_can_add_no_node_does_not_pay_for_the_guard(
        self, catalog, path
    ):
        """The other half of choosing catalog data over a collection per plan."""
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert "dev.ownership_ratchet" not in plan.triggered_family_ids, path

    def test_the_supplemental_trigger_never_answers_the_mapping_question(
        self, catalog
    ):
        """The rule that keeps the guard additive. Without it the ratchet, whose
        trigger matches every `test_*.py`, would map all of them and DISPLACE
        their owners: measured before the split existed,
        `Gepetto/M2/tests/test_profiles.py` planned `['dev.ownership_ratchet']`
        alone, having silently dropped its M2 containment."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/M2/tests/test_profiles.py")), catalog,
            product_root=product_inputs().root,
        )
        assert "dev.ownership_ratchet" in plan.family_ids
        assert len(plan.family_ids) > 2, plan.family_ids
        assert plan.requested_gate is GateLevel.T2


class TestDrillTreePartition:
    """The drill tree is split by what its evidence OBSERVES, and the split is
    measured against a real collection rather than declared.

    `dev.lifecycle_drill_surface` used to select `Gepetto/E3/tests` whole, which
    bought completeness for free: a drill added later was covered the day it
    landed. BL-138 AP-10 WO-C gave that up, because a directory member cannot
    exclude a file and one file under this prefix is not a drill --
    `test_write_boundary.py` spawns the whole `Gepetto` scope and hashes every
    live data directory, so it observes every session repo-wide. While one member
    held both, the Family's own observation scope was repo-wide and the tree could
    never be omitted from a T3 that reaches no devinfra surface.

    Enumeration without a proof would be exactly the hand-maintained list this BL
    watched drift three times. So the completeness the directory member gave by
    construction is re-bought here, by measurement: both directions, over a real
    `--collect-only`. A drill added and not named fails the first assertion; a
    node claimed by both Families fails the second.
    """

    PREFIX = "Gepetto/E3/tests"
    collect = staticmethod(collect)

    @staticmethod
    def _bound(catalog, family_id, collected):
        selectors = [
            member.id.removeprefix("pytest:") for member in catalog.family(family_id).members
        ]
        return {
            node for node in collected
            if any(selects(selector, node) for selector in selectors)
        }

    # BL-138 AP-10 WO-E. Four Families now own nodes under this prefix, not two:
    # the split gave the master-guard drills and the dependency-surface drills
    # their own modules so that a T3 can omit the drill surface without deleting
    # `cross` evidence. The partition is therefore stated over all four, and the
    # WO-E property is asserted separately below: the omissible Families and the
    # `cross` ones must not share a deselectable unit.
    # BL-147 AP-3: the drill surface is eight Families now, one per module. The
    # two "cross" owners of BL-138 are devinfra since BL-147 AP-2; the
    # disjointness below still matters because `dev.dependency_surface_preflight`
    # is REPO_WIDE and so never omissible.
    OMISSIBLE = DRILL_FAMILY_IDS + ("dev.session_write_boundary",)
    CROSS_OWNED = ("dev.master_guard_hooks", "dev.dependency_surface_preflight")

    def test_the_four_families_partition_every_collected_node_under_the_prefix(
        self, catalog
    ):
        collected = self.collect(self.PREFIX)
        assert len(collected) > 200, (
            f"only {len(collected)} nodes collected under {self.PREFIX}; "
            "the partition proof would be vacuous"
        )
        owned = set()
        for family_id in self.OMISSIBLE + self.CROSS_OWNED:
            owned |= self._bound(catalog, family_id, collected)
        # Nothing unowned: a drill module added and not named in DRILL_MODULES
        # lands here, not silently outside every Family's evidence.
        assert collected - owned == set()

    def test_no_omissible_family_shares_a_node_with_a_cross_family(self, catalog):
        """The WO-E property, and the reason the split exists.

        `--deselect` matches by node-id prefix, so a node claimed by both an
        omissible Family and a `cross` one cannot be dropped from a T3 without
        deleting evidence 6.7 never omits. Before the split nine nodes of
        `test_lifecycle_drills.py` were in exactly that position, which cost
        5553 s of the 5893 s otherwise available.
        """
        collected = self.collect(self.PREFIX)
        omissible = set()
        for family_id in self.OMISSIBLE:
            omissible |= self._bound(catalog, family_id, collected)
        for family_id in self.CROSS_OWNED:
            shared = omissible & self._bound(catalog, family_id, collected)
            assert shared == set(), (family_id, sorted(shared)[:5])

    def test_the_moved_modules_are_owned_only_by_the_family_they_prove(
        self, catalog
    ):
        collected = self.collect(self.PREFIX)
        for module, family_id in (
            (HOOK_DRILLS, "dev.master_guard_hooks"),
            (DEPENDENCY_DRILLS, "dev.dependency_surface_preflight"),
        ):
            nodes = {node for node in collected if node.split("::")[0] == module}
            assert nodes, module
            assert nodes <= self._bound(catalog, family_id, collected)
            for other in self.OMISSIBLE:
                assert not nodes & self._bound(catalog, other, collected), (module, other)

    def test_the_split_kept_every_case(self, catalog):
        """Nine functions moved file; none was dropped on the way."""
        collected = self.collect(self.PREFIX)
        names = {node.split("::")[-1].split("[")[0] for node in collected}
        for name in (
            "test_hook_self_test_writes_no_audit_log_on_master_with_break_glass",
            "test_the_same_conditions_do_write_when_the_hook_runs_for_real",
            "test_direct_master_commit_is_still_blocked_by_the_real_hook",
            "test_hook_self_test_mode_is_wired_into_both_hooks",
            "test_dependency_moved_by_master_is_not_charged_to_the_target",
            "test_target_authored_dependency_change_is_still_detected",
            "test_lane_authored_dependency_change_is_undeclared",
            "test_a_maintenance_lane_declares_the_same_change",
            "test_master_authored_dependency_change_is_not_charged_to_the_lane",
        ):
            assert name in names, name

    def test_the_drill_surface_and_the_session_guard_stay_disjoint(self, catalog):
        """WO-C's property, still asserted: the guard's nodes are not drill
        evidence. WO-E added two more owners under this prefix and neither
        weakens that."""
        collected = self.collect(self.PREFIX)
        drills = set()
        for family_id in DRILL_FAMILY_IDS:
            drills |= self._bound(catalog, family_id, collected)
        guard = self._bound(catalog, "dev.session_write_boundary", collected)
        assert drills & guard == set()
        assert drills and guard

    def test_each_drill_family_owns_exactly_its_module(self, catalog):
        """BL-147 AP-3 SPLIT: no drill node is owned twice, none is lost."""
        collected = self.collect(self.PREFIX)
        for family_id, module in DRILL_MODULE_OF.items():
            nodes = {node for node in collected if node.split("::")[0] == module}
            assert nodes, module
            assert self._bound(catalog, family_id, collected) == nodes, family_id

    def test_the_guard_nodes_are_exactly_the_write_boundary_module(self, catalog):
        collected = self.collect(self.PREFIX)
        guard = self._bound(catalog, "dev.session_write_boundary", collected)
        assert guard == {
            node for node in collected if node.split("::")[0] == WRITE_BOUNDARY_MODULE
        }
        assert guard, "the guard module must still collect nodes"

    def test_every_drill_module_is_process_marked_so_a_file_member_is_honest(self):
        """D22-b: a member may name a whole file only if the file's nodes all
        carry the marker the member declares. Measured, not read off the source.

        BL-147 AP-3: the session guard is no longer `process` -- its two members
        are unmarked unit proofs -- so the rule is asserted over the drill modules
        the drill Families name whole."""
        everything = {
            node for node in self.collect(self.PREFIX)
            if node.split("::")[0] in DRILL_MODULES
        }
        process = self.collect(self.PREFIX, "-m", "process")
        assert everything and everything <= process, sorted(everything - process)


class TestDirectoryScopedFamilies:
    def test_every_scoped_family_is_registered_as_derivable_complete_e3_evidence(self, catalog):
        for family_id in SCOPED_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.owner == "E3"
            assert family.fallback == "OWNER:E3"
            assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE
            assert family.semantic_proof_required is True
            required = tuple(member for member in family.members if member.required)
            assert required
            for member in required:
                # BL-147 AP-1b: plain pytest, or the Assessment world's provider
                # for the one scoped tree that runs there.
                selector = member.id.partition(":")[2]
                assert (member.provider, member.id.partition(":")[0]) == (
                    pytest_provider_for(selector)
                )
                # Selectors are file, directory, or `<file>::<test>` node ids.
                assert (product_inputs().root / selector.partition("::")[0]).exists()

    def test_drill_family_enumerates_the_drill_modules_and_not_the_session_guard(
        self, catalog
    ):
        # BL-147 AP-3: one Family per drill module, each binding its module whole.
        assert set(DRILL_MODULE_OF.values()) == set(DRILL_MODULES)
        for family_id, module in DRILL_MODULE_OF.items():
            members = catalog.family(family_id).members
            assert [member.id for member in members] == [f"pytest:{module}"]
            assert (product_inputs().root / module).is_file(), module
            assert module in catalog.family(family_id).triggers
            assert not any(WRITE_BOUNDARY_MODULE in member.id for member in members)

    def test_each_drill_family_is_triggered_by_the_scripts_whose_verbs_it_drives(
        self, catalog
    ):
        """The SPLIT's point, pinned: a script edit reaches exactly these drills."""
        common = {"tools/dev-lanes.ps1", "tools/dev-lanes.core.ps1",
                  "Gepetto/E3/tests/drill_harness.py"}
        expected_scripts = {
            "dev.drill_assign_sync": {"integrate", "lifecycle", "preflight", "recover", "status"},
            "dev.drill_control_state": {"integrate", "preflight", "recover", "status"},
            "dev.drill_harness": set(),
            "dev.drill_lifecycle_status": {"integrate", "lifecycle", "preflight", "status"},
            "dev.drill_park": {"integrate", "lifecycle", "recover"},
            "dev.drill_retire_recover": {"integrate", "lifecycle", "recover", "status"},
            "dev.drill_selfcheck": {"lifecycle", "recover", "selfcheck", "status"},
            "dev.drill_t3_orchestration": {"integrate", "preflight", "recover", "status"},
        }
        for family_id, verbs in expected_scripts.items():
            triggers = set(catalog.family(family_id).triggers)
            assert common <= triggers, family_id
            scripts = {
                t.removeprefix("tools/dev-lanes.").removesuffix(".ps1")
                for t in triggers
                if t.startswith("tools/dev-lanes.") and t not in common
            }
            assert scripts == verbs, family_id

    def test_session_guard_family_binds_both_halves_with_honest_roles(self, catalog):
        family = catalog.family("dev.session_write_boundary")
        assert family.non_vacuity_required is True
        roles = {
            member.id.removeprefix("pytest:"): (member.role, member.deselected_markers)
            for member in family.members
        }
        # BL-147 AP-3 NARROW: the replica is retired; the oracle is the planted
        # write the executor's bracket BLOCKS, the non-vacuity the clean batch it
        # passes. Neither spawns anything, so neither is `process`.
        assert roles == {
            WRITE_BOUNDARY_ORACLE: (MemberRole.ORACLE, ()),
            WRITE_BOUNDARY_SENTINEL: (MemberRole.NON_VACUITY, ()),
        }
        # The prefix is kept: every edit under the tree that hosts the sessions'
        # heaviest writers re-proves the bracket. `execution.py` is where the
        # bracket lives.
        assert family.triggers == (
            "Gepetto/E3/quality/execution.py", "Gepetto/E3/tests/**",
        )

    def test_hook_family_names_the_hook_drill_module_and_nothing_else(self, catalog):
        """BL-138 AP-10 WO-E: one module, not four node ids inside a module the
        drill surface binds whole.

        The four cases are unchanged and still the only hook evidence; naming
        their module instead of their node ids is what lets a T3 omit the drill
        surface without deleting this `cross` Family's evidence with it.
        """
        family = catalog.family("dev.master_guard_hooks")
        module = (product_inputs().root / HOOK_DRILLS)
        defined = {
            line.partition("(")[0].removeprefix("def ")
            for line in module.read_text(encoding="utf-8").splitlines()
            if line.startswith("def test_")
        }
        assert defined == {
            "test_hook_self_test_writes_no_audit_log_on_master_with_break_glass",
            "test_the_same_conditions_do_write_when_the_hook_runs_for_real",
            "test_direct_master_commit_is_still_blocked_by_the_real_hook",
            "test_hook_self_test_mode_is_wired_into_both_hooks",
        }
        # The .githooks trigger covers .gitattributes too, and the bytes
        # contract it governs is proven in the dev-lanes matrix, not in the drill
        # module -- so the Family names one case from that body as well.
        checkout_contract = (
            f"{DEV_LANES_HOOKS}"
            "::TestHookCheckoutContract::test_fresh_autocrlf_clone_keeps_posix_hook_bytes"
        )
        # WO-E keeps the drill tree in the triggers although the Family now names
        # only one module inside it: before the split, ANY edit under that prefix
        # ran these four cases through the drill Family's file member, and
        # `drill_harness.py` is shared, so dropping it would be a real reduction.
        assert family.triggers == tuple(sorted((
            ".githooks/**", DEV_LANES_HOOKS, DEV_LANES_HARNESS, "Gepetto/E3/tests/**",
        )))
        assert sorted(member.id.removeprefix("pytest:") for member in family.members) == [
            checkout_contract, HOOK_DRILLS,
        ]
        for member in family.members:
            # Every member drives a real hook through a real shell, so every one
            # of them declares the marker (the drill tree carries it since D26).
            assert member.deselected_markers == ("process",), member.id

    def test_hook_family_covers_every_hook_in_the_directory(self, catalog):
        triggers = tuple(catalog.family("dev.master_guard_hooks").triggers)
        hooks = sorted(
            path.relative_to(product_inputs().root).as_posix() for path in (product_inputs().root / ".githooks").iterdir() if path.is_file()
        )
        assert ".githooks/pre-push" in hooks and ".githooks/prepare-commit-msg" in hooks
        for path in hooks + [".githooks/pre-commit", ".githooks/nested/hook"]:
            assert any(
                trigger.endswith("/**") and path.startswith(trigger[:-2])
                for trigger in triggers
            ), path

    REPORTING_OFFLINE = "Gepetto/Epoptis/dependency_reporting/tests"
    REPORTING_LIVE = "Gepetto/Epoptis/dependency_reporting/live_tests"

    def test_reporting_family_selects_its_whole_offline_directory(self, catalog):
        """BL-138 AP-X-3-FIX (F138-11). The shape that replaced the enumeration.

        This Family used to name eight modules and twenty-six node ids, because
        `test_world_state.py` mixed three `live` tests among its offline ones
        and D22-b forbids crediting a member for evidence a marker deselection
        drops. Two things followed from that list and neither was wanted: a new
        offline test in the mixed module joined the evidence only if someone
        remembered to add it, and a new module in the package failed the
        equality check outright -- a `CATALOG_CHANGE` gate for writing a test.

        The mixing is gone rather than described. One member, one directory, and
        a test written later is covered the day it lands.
        """
        members = catalog.family("epoptis.dependency_reporting").members
        assert [member.id for member in members] == [
            f"pytest:{self.REPORTING_OFFLINE}"
        ]
        assert (product_inputs().root / self.REPORTING_OFFLINE).is_dir()
        assert all(member.deselected_markers == () for member in members)

    def test_the_offline_directory_carries_no_live_node_at_all(self, catalog):
        """Why the directory member is legal here, measured not asserted.

        The persistence tree earns its directory member by carrying no marker.
        This one earns it the same way, and only because the live nodes were
        moved out: a directory member cannot exclude a file, which is exactly
        why AP-10 WO-C gave one up for the drill tree rather than keep one that
        swallowed `test_write_boundary.py`.
        """
        everything = collect(self.REPORTING_OFFLINE)
        assert everything, "the offline tree must still collect, or this proves nothing"
        assert collect(self.REPORTING_OFFLINE, "-m", "live") == set()
        assert collect(self.REPORTING_OFFLINE, "-m", "not live") == everything

    def test_the_two_directories_partition_the_package(self, catalog):
        """Both directions, over a real collection.

        Nothing was lost in the move -- every node in the package is in exactly
        one of the two directories -- and the split is by marker, not by
        convenience: everything offline is owned, everything live is not.
        """
        package = collect("Gepetto/Epoptis/dependency_reporting")
        offline = collect(self.REPORTING_OFFLINE)
        live = collect(self.REPORTING_LIVE)
        assert len(package) > 250, (
            f"only {len(package)} nodes collected; the partition would be thin"
        )
        assert offline | live == package
        assert offline & live == set()

        # The live directory is wholly live, which is what makes it excludable.
        assert collect(self.REPORTING_LIVE, "-m", "live") == live

        selector = f"{self.REPORTING_OFFLINE}"
        assert all(selects(selector, node) for node in offline)
        assert not any(selects(selector, node) for node in live)

    def test_no_family_claims_the_live_directory(self, catalog):
        """The other half of the honesty condition.

        These nodes never run in a gate, so no required member may be credited
        with them. They are unowned on purpose and carried in
        `ownership_inventory.json`, where the ratchet keeps the count from
        drifting upward.
        """
        claimed = [
            (family.id, member.id)
            for family in catalog.families
            for member in family.members
            if member.required
            and member.id.removeprefix("pytest:").startswith(self.REPORTING_LIVE)
        ]
        assert claimed == [], claimed

    def test_persistence_family_selects_its_whole_directory(self, catalog):
        """Directory-level, like the drill Family: a persistence test written
        later is covered the moment it lands, with no catalog edit and therefore
        no CATALOG_CHANGE gate to pay for it.

        BL-138 AP-3c WO-4 added four WIRING consumers alongside it. The property
        this test guards is the ORACLE: it must stay the whole directory and not
        decay into an enumeration. The consumers are asserted separately, by
        `test_the_persistence_consumers_are_wiring_and_run_the_bounded_internals`.
        """
        members = catalog.family("persistence.managed_database_lifecycle").members
        oracles = [m for m in members if m.role is MemberRole.ORACLE]
        assert [member.id for member in oracles] == ["pytest:Gepetto/persistence/tests"]
        assert (product_inputs().root / "Gepetto/persistence/tests").is_dir()
        assert all(member.deselected_markers == () for member in members)

    def test_the_persistence_tree_carries_no_marker_to_deselect(self, catalog):
        """Why the directory member is safe, measured rather than asserted.

        D22-b exists because a member must not be credited for tests a marker
        deselection silently drops. Enumeration is the remedy only where a
        directory mixes marked and unmarked tests. This tree mixes nothing: no
        node under it carries any deselectable marker, so what the member
        attests and what the provider executes are the same set under every
        provider in the catalog -- `pytest` and the `-m "not live"` substitution
        alike.
        """
        directory = "Gepetto/persistence/tests"
        everything = collect(directory)
        assert everything, "the persistence tree must still collect, or this proves nothing"

        for marker in DESELECTABLE_MARKERS:
            marked = collect(directory, "-m", marker)
            assert marked == set(), f"{marker}-marked persistence tests: {sorted(marked)[:5]}"
            # ...and the complement is therefore the whole tree: nothing is
            # dropped by any deselection the providers can apply.
            assert collect(directory, "-m", f"not {marker}") == everything

    def test_a_persistence_only_change_plans_bounded_not_global(self, catalog):
        """The defect this Family was registered to close (BL-133 AP-4.5 WO-2).

        Before registration every path under the framework planned
        UNMAPPED_CHANGED_PATH and fell closed to GLOBAL -- 56 of 56 Families and
        a full-pytest batch, for a change to one connection helper. The WO-2
        change is replayed here as the regression case.

        BL-138 AP-3c WO-2 split the replay. Two of the five WO-2 paths --
        `runner.py` and `__init__.py` -- are consumed outside the package and are
        now triggers of `cross.persistence_library_surface`, so they broaden on
        purpose; the assertion for them is the test below. The three that nothing
        outside the package imports still plan exactly what this Family was
        registered for, which is the property that was at stake.
        """
        wo2_internal = (
            "Gepetto/persistence/_db.py",
            "Gepetto/persistence/recovery.py",
            "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
        )
        plan = plan_development(
            changeset(catalog, *(entry(path) for path in wo2_internal)), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: the third path is a `test_*.py`, so the ownership
        # ratchet joins. Supplemental -- it adds a Family without answering the
        # mapping question, which is what this test is about and what still holds.
        assert plan.family_ids == planned_with_additions(
            catalog, {"dev.ownership_ratchet", "persistence.managed_database_lifecycle"},
            *wo2_internal,
        )
        assert plan.reasons == ()
        assert not any(
            reason.code is ReasonCode.UNMAPPED_CHANGED_PATH for reason in plan.reasons
        )

    def test_the_persistence_consumers_are_wiring_and_run_the_bounded_internals(
        self, catalog
    ):
        """BL-138 AP-3c WO-4, the other half of WO-2.

        `cross.persistence_library_surface` put the eight modules consumed
        outside the package back on the full run. Three stayed bounded --
        `_db.py`, `cli.py`, `resilience_policy.py` -- and each still had a direct
        consumer the plan dropped: measured with WO-2 in the tree, `_db.py` ran 0
        of 1, `resilience_policy.py` 7 of 9, `cli.py` 8 of 9. These four members
        close that, and they are WIRING: they read the framework, they do not
        prove the lifecycle property.
        """
        family = catalog.family("persistence.managed_database_lifecycle")
        wiring = {
            member.id.removeprefix("pytest:")
            for member in family.members if member.role is MemberRole.WIRING
        }
        assert wiring == {
            "Gepetto/EC/device_agents/tests/test_binding.py::test_both_entry_points_default_to_the_state_root",
            "Gepetto/EC/profiles/tests/test_reconcile.py::TestRootGuard",
            "Gepetto/EC/registry/tests/test_import_baseline.py",
            "Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py",
            "Gepetto/MK/governance/tests/test_baseline_export.py",
            "Gepetto/MK/governance/tests/test_persistence_integration.py",
        }
        for member in family.members:
            if member.role is not MemberRole.WIRING:
                continue
            assert member.derivation is MemberDerivation.INDEPENDENT
            assert member.required
            assert member.deselected_markers == ()
            assert (product_inputs().root / member.id.removeprefix("pytest:").split("::", 1)[0]).exists()

        expected = {
            "Gepetto/persistence/_db.py": (
                "Gepetto/Epoptis/dependency_reporting/tests/test_runtime_context.py",
            ),
            "Gepetto/persistence/cli.py": (
                "Gepetto/MK/governance/tests/test_persistence_integration.py",
            ),
            "Gepetto/persistence/resilience_policy.py": (
                "Gepetto/EC/registry/tests/test_import_baseline.py",
                "Gepetto/MK/governance/tests/test_baseline_export.py",
            ),
        }
        for module, consumers in expected.items():
            plan = plan_development(changeset(catalog, entry(module)), catalog, product_root=product_inputs().root)
            # Bounded, still: the internals must not join the library surface.
            assert plan.requested_gate is GateLevel.T1, module
            assert plan.family_ids == planned_with_additions(
                catalog, {"persistence.managed_database_lifecycle"}, module,
            )
            selectors = {
                reference.member_id.removeprefix("pytest:")
                for batch in plan.batches for reference in batch.members
            }
            missing = [c for c in consumers if c not in selectors]
            assert missing == [], (module, missing)

    def test_a_consumed_persistence_module_broadens_by_declaration_not_by_hole(
        self, catalog
    ):
        """The other two WO-2 paths, and the distinction that matters.

        BL-133 broadened because nothing owned the path -- a hole. AP-3c WO-2
        broadens because a Family says so: measured on `fd1739a0`, an edit to
        `persistence/__init__.py` ran 5 of its 36 test consumers while six
        production modules across S1, EC.Registry, M2 and MK import it. The
        reason code is what separates the two: `SHARED_GLOBAL_SURFACE` from a
        declared library surface, never `UNMAPPED_CHANGED_PATH`.
        """
        consumed = ("Gepetto/persistence/__init__.py", "Gepetto/persistence/runner.py")
        plan = plan_development(
            changeset(catalog, *(entry(path) for path in consumed)), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T2
        # BL-147 AP-4 WO-4-C: the declared library surface now resolves through
        # the consumer map (design §3.4 closed its hole with the `test_support`
        # declaration) -- INCOMPLETE_EDGE, still never UNMAPPED_CHANGED_PATH.
        assert {reason.code for reason in plan.reasons} == {ReasonCode.INCOMPLETE_EDGE}
        assert not any(batch.provider == "full_pytest" for batch in plan.batches)
        assert "cross.persistence_library_surface" in plan.triggered_family_ids
        assert "persistence.managed_database_lifecycle" in plan.triggered_family_ids

    def test_a_persistence_module_that_does_not_exist_yet_is_already_bounded(
        self, catalog
    ):
        """The point of the glob over enumeration: coverage without a catalog edit."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/persistence/future/brand_new.py")), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"persistence.managed_database_lifecycle"},
            "Gepetto/persistence/future/brand_new.py",
        )

    def test_glob_triggers_reach_paths_that_do_not_exist_yet(self, catalog):
        # BL-138 AP-10 WO-C: the drill prefix is the one glob two Families share.
        # The session guard observes every test session, so it triggers on every
        # edit under the tree it lives in -- exactly what the drill Family's
        # directory member used to buy it.
        # BL-138 AP-10 WO-E: four Families now glob this prefix. The drill
        # surface and the session guard prove properties OF the tree; the two
        # `cross` Families keep the prefix because their moved modules live in
        # it and a shared `drill_harness.py` change must still re-run them.
        # BL-147 AP-3: the drill Families trigger on exact module and script
        # paths, not on the prefix, so three Families glob it now.
        drill_tree = {
            "dev.dependency_surface_preflight",
            "dev.master_guard_hooks", "dev.session_write_boundary",
        }
        expected = {
            "Gepetto/E3/tests/drill_harness.py": drill_tree,
            "Gepetto/E3/tests/nested/test_future_drill.py": drill_tree,
            ".githooks/pre-commit": "dev.master_guard_hooks",
            ".githooks/nested/helper.sh": "dev.master_guard_hooks",
            "Gepetto/Epoptis/dependency_reporting/observe.py": "epoptis.dependency_reporting",
            "Gepetto/Epoptis/dependency_reporting/tests/test_future.py":
                "epoptis.dependency_reporting",
            "Gepetto/E3/assessment/nested/future_eval.py": "assessment.evaluation_pipeline",
            "Gepetto/E3/comms_harness/nested/future_probe.py": "e3.comms_harness_capture",
            "Gepetto/persistence/_db.py": "persistence.managed_database_lifecycle",
            "Gepetto/persistence/nested/future_engine.py":
                "persistence.managed_database_lifecycle",
        }
        for path, family_ids in expected.items():
            matched = {
                family.id for family in catalog.families
                if any(
                    trigger.endswith("/**") and path.startswith(trigger[:-2])
                    for trigger in family.triggers
                )
            }
            want = family_ids if isinstance(family_ids, set) else {family_ids}
            assert matched == want, path

    def test_neighbouring_surfaces_stay_outside_the_globs(self, catalog):
        for path in (
            "Gepetto/E3/devtools/tests/test_dev_lanes.py",
            "Gepetto/E3/testsuite/test_x.py",
            "Gepetto/E3/assessments/test_x.py",
            "Gepetto/E3/comms_harness_legacy/thing.py",
            "Gepetto/Epoptis/other_module/thing.py",
            ".github/workflows/ci.yml",
            ".githooks.disabled/pre-push",
        ):
            assert not any(
                trigger.endswith("/**") and path.startswith(trigger[:-2])
                for family in catalog.families
                for trigger in family.triggers
                if family.id in SCOPED_FAMILY_IDS
            ), path

    @pytest.mark.parametrize(
        ("path", "family_ids"),
        [
            # The drill tree selects two Families since BL-138 AP-10 WO-C, and is
            # still one bounded T1 on one pytest batch: the split moved evidence
            # between Families, it did not broaden the gate.
            # BL-138 AP-10 WO-B: every `test_*.py` here also selects the
            # ownership ratchet, supplementally -- it adds a Family and settles
            # nothing about the mapping, which is what these rows assert. The
            # `.githooks/` and `observe.py` rows are not test modules and are
            # unchanged, which is the contrast worth keeping in one table.
            # WO-E: the two `cross` Families glob this prefix too, so a drill
            # module selects six Families and is still one bounded T1 on one
            # pytest batch -- the split moved evidence between Families, it did
            # not broaden the gate.
            # BL-147 AP-3: `test_drill_harness.py` is `dev.drill_harness`'s own
            # module; a future drill module is caught by the three prefix
            # Families until it gets a drill Family of its own.
            (
                "Gepetto/E3/tests/test_drill_harness.py",
                (
                    "dev.dependency_surface_preflight", "dev.drill_harness",
                    "dev.master_guard_hooks", "dev.ownership_ratchet",
                    "dev.session_write_boundary",
                ),
            ),
            (
                "Gepetto/E3/tests/nested/test_future_drill.py",
                (
                    "dev.dependency_surface_preflight",
                    "dev.master_guard_hooks", "dev.ownership_ratchet",
                    "dev.session_write_boundary",
                ),
            ),
            (".githooks/pre-push", ("dev.master_guard_hooks",)),
            (".githooks/prepare-commit-msg", ("dev.master_guard_hooks",)),
            (".githooks/pre-commit", ("dev.master_guard_hooks",)),
            (
                "Gepetto/Epoptis/dependency_reporting/observe.py",
                ("epoptis.dependency_reporting",),
            ),
            (
                "Gepetto/Epoptis/dependency_reporting/tests/test_world_state.py",
                ("dev.ownership_ratchet", "epoptis.dependency_reporting"),
            ),
        ],
    )
    @pytest.mark.parametrize("kind", [ChangeKind.MODIFIED, ChangeKind.UNTRACKED])
    def test_scoped_change_derives_bounded_t1(self, catalog, path, family_ids, kind):
        plan = plan_development(changeset(catalog, entry(path, kind=kind)), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(catalog, family_ids, path)
        assert plan.reasons == ()
        assert len(plan.batches) == 1
        batch = plan.batches[0]
        assert batch.provider == "pytest"
        assert batch.required_context.privilege is PrivilegeLevel.STANDARD

    def test_a_hooks_only_changeset_is_bounded_t1_with_no_unmapped_path(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry(".githooks/pre-push"),
            entry(".githooks/prepare-commit-msg"),
            entry(".githooks/pre-commit", kind=ChangeKind.UNTRACKED),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == ("dev.master_guard_hooks",)
        assert plan.reasons == ()
        assert len(plan.batches) == 1
        assert plan.batches[0].provider == "pytest"
        # BL-138 AP-10 WO-E: two members, not five -- the four hook drills became
        # one module member. Same four cases, same executed nodes.
        assert len(plan.batches[0].members) == 2

    def test_hooks_plus_dev_lanes_is_now_bounded_t1(self, catalog):
        """The same changeset used to be GLOBAL: every Family
        `tools/dev-lanes.ps1` triggered was INCOMPLETE, and E3's containment
        boundary is declared incomplete, so one tooling edit swept the repository.
        Completing the four lane-lifecycle Families removes the only reason, and
        the hook Family already covered the other path -- so the smallest
        sufficient evidence set is now reachable and the gate is bounded."""
        plan = plan_development(changeset(
            catalog,
            entry(".githooks/pre-push"),
            entry("tools/dev-lanes.ps1"),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.reasons == ()
        assert plan.family_ids == tuple(sorted((
            "dev.dependency_surface_preflight",
            "dev.gate_evidence_verified",
            "dev.integration_candidate_state_machine",
            "dev.lanes_fact_sheet_consistency",
            "dev.master_guard_hooks",
            "dev.mutation_sentinel",
            # BL-147 AP-3: `dev-lanes.ps1` is common to every drill Family.
            *drill_families_triggered_by(catalog, "tools/dev-lanes.ps1"),
        )))
        # Bounded, and still executed for real: nothing here is substituted into a
        # run that would deselect it, because T1 substitutes nothing at all.
        assert [batch.provider for batch in plan.batches] == ["pytest"]

    def test_an_e3_surface_outside_the_completed_families_still_broadens(self, catalog):
        """The fail-closed path the test above used to prove. `tools/` is E3's,
        the boundary is incomplete, and no Family claims this file -- so it is
        still GLOBAL, and completing four Families did not weaken that."""
        plan = plan_development(changeset(
            catalog,
            entry(".githooks/pre-push"),
            entry("tools/legacy_helper.ps1"),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert [(reason.code, reason.affected_surface) for reason in plan.reasons] == [
            (ReasonCode.INCOMPLETE_EDGE, "tools/legacy_helper.ps1"),
        ]
        assert plan.family_ids == tuple(sorted(family.id for family in catalog.families))
        assert "dev.master_guard_hooks" in plan.family_ids

    def test_introduced_structural_path_still_broadens_under_a_glob_trigger(self, catalog):
        # A glob can never satisfy the planner's introduced-completeness check, which
        # demands an exact trigger. New drill directories must therefore avoid the
        # structural token set (contracts/providers/adapters/routes) or pay GLOBAL.
        path = "Gepetto/E3/tests/contracts/test_new_shape.py"
        plan = plan_development(
            changeset(catalog, entry(path, kind=ChangeKind.UNTRACKED)), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )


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
        script = "\n".join(
            (REPO_ROOT / rel).read_text(encoding="utf-8")
            for rel in DEV_LANES_CONTROLLER
        )
        assert "Gepetto.E3.quality.integration" in script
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
        against collection now instead of being trusted."""
        universe = collect("Gepetto")
        assert len(universe) > 1000, "the collect-only run must have succeeded"
        unresolved = [
            (family.id, selector)
            for family, _member, selector in required_pytest_members(catalog)
            if not any(selects(selector, node) for node in universe)
        ]
        assert unresolved == []

    @pytest.mark.parametrize("surface", DEV_LANES_CONTROLLER)
    def test_a_dev_lanes_only_changeset_is_bounded_t1(self, catalog, surface):
        plan = plan_development(changeset(catalog, entry(surface)), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.reasons == ()
        expected = DEV_LANES_FACADE_FAMILY_IDS
        if surface in {"tools/dev-lanes.core.ps1", "tools/dev-lanes.integrate.ps1"}:
            expected = tuple(sorted((*expected, "dev.run_result_contract")))
        # BL-147 AP-3: plus exactly the drill Families whose verbs the script
        # implements (pinned in `test_each_drill_family_is_triggered_by...`).
        expected = tuple(sorted((*expected, *drill_families_triggered_by(catalog, surface))))
        assert plan.family_ids == expected
        assert [batch.provider for batch in plan.batches] == ["pytest"]


class TestProcessDeselectionInvariant:
    """D24's binding invariant: no plan may attest a `process`-marked member
    without executing it.

    The `live` guard above holds its property by forbidding such members outright
    -- host contact has no place in a gate. `process` is the opposite case: the
    evidence is wanted, it just costs minutes, so it is kept OUT of the
    substituting run rather than out of the catalog, and these proofs are about
    that exemption actually happening."""

    def test_every_required_member_declares_exactly_the_markers_it_carries(self, catalog):
        """The declaration is not maintained by hand.

        Each member is resolved against the tests pytest reports for each
        deselectable marker. A member that carries one must declare it, a member
        that does not must not, and a member whose cases are split -- some marked,
        some not -- is refused outright: the run would execute part of it and the
        receipt would credit all of it."""
        universe = collect("Gepetto")
        marked = {marker: collect("Gepetto", "-m", marker) for marker in DESELECTABLE_MARKERS}
        assert marked["process"], "the process marker must select something"
        assert marked["live"], "the live marker must select something"

        offenders = []
        for family, member, selector in required_pytest_members(catalog):
            nodes = {node for node in universe if selects(selector, node)}
            assert nodes, (family.id, selector)
            carried = set()
            for marker, marked_nodes in marked.items():
                overlap = nodes & marked_nodes
                if not overlap:
                    continue
                if overlap != nodes:
                    offenders.append((family.id, selector, f"{marker}: partially marked"))
                    continue
                carried.add(marker)
            if carried != set(member.deselected_markers):
                offenders.append((
                    family.id, selector,
                    f"declares {sorted(member.deselected_markers)}, carries {sorted(carried)}",
                ))
        assert offenders == []

    def test_the_marker_exempt_set_is_the_two_subprocess_bodies_and_nothing_else(
        self, catalog
    ):
        """D26/E2 added the drill tree to the dev-lanes matrix. Both bodies build
        throwaway repositories and drive real shells; nothing else in the catalog
        costs that, and nothing else may claim the exemption."""
        exempt = marker_exempt_members(catalog)
        assert exempt, "the exemption must have members, or the mechanism is untested"
        # BL-147 AP-3: the drill surface is eight Families; the session guard
        # left the exemption with its replica.
        assert {family_id for family_id, _ in exempt} == set(
            LANE_LIFECYCLE_FAMILY_IDS
        ) | {"dev.master_guard_hooks", *DRILL_FAMILY_IDS}
        bodies = set(DEV_LANES_MATRIX) | {"Gepetto/E3/tests"}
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
        plan = plan_development(changeset(
            catalog,
            entry("tools/dev-lanes.ps1"),
            entry("Gepetto/E3/quality/execution.py"),
        ), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert_global_substitution_shape(catalog, plan)
        ordinary = [batch for batch in plan.batches if batch.provider == "pytest"]
        assert len(ordinary) == 1
        # `execution.py` is a machinery path, so the D26 sweep forces every
        # process Family TRIGGERED here -- the whole exemption is bound and runs.
        assert {
            (reference.family_id, reference.member_id) for reference in ordinary[0].members
        } == marker_exempt_members(catalog)
        assert ordinary[0].required_context.privilege is PrivilegeLevel.STANDARD

    def test_a_plan_that_folds_a_marked_member_into_the_full_run_is_refused(self, catalog):
        """The other half of run-or-block. The planner will not build such a plan,
        but a stale one on disk, or a hand-written one, must not be executable --
        so the refusal lives where the plan is bound to the live catalog, not only
        where it is built."""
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
        with pytest.raises(ContractError, match="without executing"):
            validate_development_plan(thinned, catalog)


PROCESS_FAMILY_IDS = tuple(sorted((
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
        if any(member.required and member.deselected_markers for member in family.members)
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
        plan = plan_development(
            changeset(catalog, entry("Gepetto/new_unknown.py")),
            catalog,
             product_root=product_inputs().root,
         )
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        # Every process Family is selected -- GLOBAL selects everything -- and
        # none of them is triggered, so none of their matrices is claimed.
        assert process_families(catalog) <= set(plan.family_ids)
        assert process_families(catalog) & set(plan.triggered_family_ids) == set()
        assert {batch.provider for batch in plan.batches} == {
            "pytest_elevated", "full_pytest", "node_test", "pytest_assessment"
        }
        assert not any(batch.provider == "pytest" for batch in plan.batches)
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
                for member in catalog.family(family_id).members
                if member.required and member.deselected_markers
                and plan.triggered(family_id)
            }
            unclaimed = marker_exempt_members(catalog) - claimed
            executed = executed_members(catalog, plan)
            assert claimed <= executed, (path, sorted(claimed - executed))
            assert unclaimed & executed == set(), (path, sorted(unclaimed & executed))

    def test_a_dev_lanes_change_triggers_and_runs_both_subprocess_bodies(self, catalog):
        plan = plan_development(changeset(catalog, entry("tools/dev-lanes.ps1")), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.triggered_family_ids == tuple(sorted((
            *DEV_LANES_FACADE_FAMILY_IDS,
            *drill_families_triggered_by(catalog, "tools/dev-lanes.ps1"),
        )))
        assert [batch.provider for batch in plan.batches] == ["pytest"]
        files = {
            reference.member_id.removeprefix("pytest:").partition("::")[0]
            for reference in plan.batches[0].members
        }
        assert {DEV_LANES_HOOKS} == set(DEV_LANES_MATRIX) - files
        assert LIFECYCLE_DRILL_MODULE in files
        assert CONTROL_STATE_MODULE in files
        assert PARK_DRILL_MODULE in files
        assert SELFCHECK_DRILL_MODULE in files
        assert DEV_LANES_FACT_SHEET_TESTS in files

    def test_a_drill_change_triggers_its_own_prefix_and_nothing_heavier(self, catalog):
        plan = plan_development(
            changeset(catalog, entry(LIFECYCLE_DRILL_MODULE)), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T1
        # BL-147 AP-3: a drill module edit selects its own drill Family, the
        # three prefix Families (the session guard, the hook and dependency
        # Families that keep the prefix for a shared-harness change) and the
        # supplemental ownership ratchet -- and no other drill Family.
        both = planned_with_additions(catalog, (
            "dev.dependency_surface_preflight", "dev.drill_lifecycle_status",
            "dev.master_guard_hooks", "dev.ownership_ratchet",
            "dev.session_write_boundary",
        ), LIFECYCLE_DRILL_MODULE)
        assert plan.family_ids == both
        assert plan.triggered_family_ids == both
        assert [batch.provider for batch in plan.batches] == ["pytest"]
        bound = {
            reference.member_id.removeprefix("pytest:")
            for reference in plan.batches[0].members
        }
        # Every drill module, the guard's two halves, the ratchet's oracle, and
        # the two `cross` Families' evidence -- including the modules WO-E carved
        # out, which is what keeps this gate's executed set what it always was.
        assert bound >= {LIFECYCLE_DRILL_MODULE, HOOK_DRILLS, DEPENDENCY_DRILLS}
        assert not bound & (set(DRILL_MODULES) - {LIFECYCLE_DRILL_MODULE})
        # "nothing heavier" is now a measured statement rather than a blanket
        # one, and WO-E is what changed it. The two `cross` Families glob this
        # tree so that a shared-harness change still re-runs the nine cases the
        # split moved out -- and they name evidence in the dev-lanes matrix as
        # well, so two of its six modules come in with them. Measured cost on
        # `drill_harness.py`: +25 test functions, +31.9 s, and nothing lost.
        # The four heavy lane-lifecycle matrix modules stay out, which is the
        # part the original assertion was written to protect.
        bound_files = {selector.partition("::")[0] for selector in bound}
        assert bound_files & set(DEV_LANES_MATRIX) == {
            DEV_LANES_DEPENDENCY, DEV_LANES_HOOKS,
        }
        assert not bound_files & {
            DEV_LANES_STATE, DEV_LANES_GATE, DEV_LANES_MUTATION, DEV_LANES_FORBIDDEN,
        }

    @pytest.mark.parametrize("path", CATALOG_MODULES + MACHINERY_MODULES)
    def test_every_forcing_condition_sweeps_every_process_family(self, catalog, path):
        """The fail-closed core. Provenance decides what to skip by trusting
        triggers; these are the changes that can make that trust wrong -- the
        catalog defines the triggers, the machinery decides what a trigger means
        -- so both pay full price regardless of what they appear to point at."""
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=product_inputs().root)
        assert plan.requested_gate is GateLevel.T2
        assert process_families(catalog) <= set(plan.triggered_family_ids)
        ordinary = [batch for batch in plan.batches if batch.provider == "pytest"]
        assert len(ordinary) == 1
        assert {
            (reference.family_id, reference.member_id)
            for reference in ordinary[0].members
        } == marker_exempt_members(catalog)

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
        assert process_families(catalog) <= set(plan.triggered_family_ids)

    def test_a_neighbouring_quality_module_broadens_without_forcing(self, catalog):
        """The rule is narrow on purpose. `source.py` is a shared global surface
        like the others, but it is neither the catalog nor the planning machinery,
        so it broadens the gate and claims no subprocess evidence."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/E3/quality/source.py")), catalog,
            product_root=product_inputs().root,
        )
        assert plan.requested_gate is GateLevel.T2
        assert process_families(catalog) & set(plan.triggered_family_ids) == set()
        assert not any(batch.provider == "pytest" for batch in plan.batches)

    def test_a_plan_may_not_execute_evidence_it_records_as_swept(self, catalog):
        """The other direction of the invariant, enforced where a plan is bound to
        the live catalog. A hand-written plan that runs an untriggered Family's
        matrix would attest under a completeness claim it never made."""
        # `access_service.py` rather than `M2/service.py` since AP-3d: the
        # smuggling has to be attempted against a GLOBAL plan, and M2 is
        # contained now.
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
        ordinary = next(batch for batch in forced.batches if batch.provider == "pytest")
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
            for member in catalog.family(family_id).members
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
        EvidenceCatalog(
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
            EvidenceCatalog(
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
