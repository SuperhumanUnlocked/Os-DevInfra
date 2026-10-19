"""Frozen E3-owned Development-Infrastructure evidence Families."""

from __future__ import annotations

from ..devtools.dep_surface import DEPENDENCY_CONTRACT_FILES
from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
    ObservationScope,
)

# The nine dependency-contract artifacts (three per uv world since BL-147
# AP-1b), imported rather than restated. A second copy of this list is how the catalog and the preflight guard would come to
# disagree about what a dependency contract is, so `dep_surface` stays the one
# definition and the catalog reads it. Sorted here only because
# `EvidenceFamily.triggers` is order-normalised anyway.
DEPENDENCY_CONTRACT_TRIGGERS: tuple[str, ...] = tuple(sorted(DEPENDENCY_CONTRACT_FILES))

PYTEST_PROVIDER = "pytest"
ELEVATED_PYTEST_PROVIDER = "pytest_elevated"

DEV_INFRA_FAMILY_IDS: tuple[str, ...] = (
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
    # BL-138 AP-3c WO-5. `dev.t0_parallel_policy` takes back the twelve cases
    # AP-6 WO-4 parked inside `TestBasetempCollisions` to avoid a catalog edit;
    # `dev.quality_engine_surface` (split into the five `dev.quality_*` Families
    # at BL-147 AP-3) named the 595 engine nodes that ran under every GLOBAL
    # sweep and were claimed by nothing.
    "dev.t0_parallel_policy",
    "dev.quality_engine_core",
    "dev.quality_catalog",
    "dev.quality_gate_timing",
    "dev.quality_node_trace",
    "dev.quality_engine_tests",
    # BL-138 AP-7b. The engine Families claim every node under
    # `E3/quality/tests`; this one claims a property instead -- the one place the
    # changeset stops describing bytes and starts describing the operating
    # system.
    "dev.worktree_mode_observation",
    # BL-161 AP-1b. The dev-binary channel was the last unclaimed surface in
    # `tools/`: measured on plan `sha256:f9311496...`, editing the fetcher or its
    # manifest produced `INCOMPLETE_EDGE` and swept 88 of 95 Families into a
    # GLOBAL T2 that still executed nothing testing the change.
    "dev.dev_binary_channel",
    # BL-147 AP-4 WO-4-C (PL R3). The consumer map's parity guard, selected by
    # every `.py` change so an import edge the committed map lacks is red in the
    # plan that introduced it.
    "dev.consumer_map_parity",
    # BL-162 AP-3 WO-3-B1. `tools/release/**`, the materializer of release roots.
    "dev.release_tooling",
)

# BL-138 AP-7b. `source.py` maps live inode state onto Git's mode vocabulary,
# and the module that proves it. Both are triggers so an edit to either re-runs
# the proof: every other field in a snapshot is a digest of content this code
# already holds, and these three modes are the only claim it makes about the
# machine it is running on.
WORKTREE_SOURCE = "Gepetto/E3/quality/source.py"
WORKTREE_MODE_TESTS = "Gepetto/E3/quality/tests/test_source_modes.py"


def _member(
    selector: str,
    *,
    provider: str = PYTEST_PROVIDER,
    role: MemberRole = MemberRole.ORACLE,
    deselected_markers: tuple[str, ...] = (),
) -> EvidenceMember:
    prefix = "pytest-elevated" if provider == ELEVATED_PYTEST_PROVIDER else "pytest"
    return EvidenceMember(
        f"{prefix}:{selector}",
        provider,
        role,
        MemberDerivation.INDEPENDENT,
        deselected_markers=deselected_markers,
    )


def _process_member(selector: str) -> EvidenceMember:
    """A member whose tests carry the `process` marker.

    Declaring the marker is what keeps the member honest: a substituting
    development Full-pytest run deselects `process`, so planning must not fold
    this member into that run. Since D26 the declaration does more -- it is also
    what provenance gates, so this member is claimed only when a changed path
    pointed at its Family. The declaration is not maintained by hand: the catalog
    test measures each member against the markers pytest actually reports and
    fails on any drift, in either direction.
    """
    return _member(selector, deselected_markers=("process",))


def _family(
    family_id: str,
    property: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
    members: tuple[EvidenceMember, ...],
    *,
    fallback: str = "OWNER:E3",
    non_vacuity_required: bool = False,
    # BL-138 AP-10 WO-A / BL-147 AP-2. Every Family here proves the Test Center
    # or the lane tooling itself; since AP-2 derives the domain from the oracle,
    # `dev.dependency_surface_preflight` no longer overrides to CROSS.
    evidence_category: EvidenceCategory = EvidenceCategory.DEVINFRA,
    # Declared, and refutable. BOUNDED is the default because thirteen of the
    # sixteen devinfra Families here observe only a `tmp_path` mirror or their
    # own package; the three whose oracles read the live repository say so.
    # `tests/test_evidence_category.py` runs the detector against every BOUNDED
    # claim and goes red on one it can refute -- it can never grant one.
    observation_scope: ObservationScope = ObservationScope.BOUNDED,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner="E3",
        evidence_category=evidence_category,
        observation_scope=observation_scope,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )


LANE_EXEC_TESTS = "Gepetto/E3/devtools/tests/test_lane_exec.py"

# BL-138. The ratchet is a pair: the guard measures, the inventory records what
# the measurement is allowed to find. Both are triggers so an edit to either
# re-runs the guard, and the guard is the only member because it IS the proof.
# Deliberately under `E3/devtools/` and NOT under `E3/quality/`: anything there
# is SHARED_GLOBAL_SURFACE, so routine inventory maintenance would plan GLOBAL.
# The name must never start with `catalog_` either -- `planner._CATALOG_MODULE`
# prefix-matches it and would force the full sweep on every edit.
# The lane-lifecycle drill tree. Named once, used by every Family that keeps a
# re-run relationship with it after the WO-E split.
DRILL_TREE = "Gepetto/E3/tests/**"

OWNERSHIP_INVENTORY = "Gepetto/E3/devtools/ownership_inventory.json"
OWNERSHIP_RATCHET_TESTS = "Gepetto/E3/devtools/tests/test_ownership_ratchet.py"
# BL-147 AP-3 (F-3 ruling). The periodic import-boundary check, made evidence: a
# red checker now fails the gate that runs it instead of waiting to be noticed.
IMPORT_BOUNDARY_CHECKER = "tools/check_import_boundaries.py"
IMPORT_BOUNDARY_TESTS = "Gepetto/E3/devtools/tests/test_import_boundaries.py"

# BL-161 AP-1b. The checksum-pinned dev-binary channel: the fetcher, the manifest
# it is the only reader of, and the module that proves the pair. All three are
# triggers -- a digest edited in the manifest is exactly as load-bearing as a
# branch edited in the fetcher, and neither is observable from the other.
DEV_BINARY_FETCHER = "tools/fetch_dev_binaries.py"
DEV_BINARY_MANIFEST = "tools/bin/manifest.toml"
DEV_BINARY_TESTS = "Gepetto/E3/devtools/tests/test_fetch_dev_binaries.py"

# BL-162 AP-3. The release tooling turns a tag into a sealed release root; the
# whole directory is the surface, so the trigger is the prefix and every file
# that joins it (activate, switch-back, caddy.lock) is claimed by construction.
RELEASE_TOOLING = "tools/release/**"
RELEASE_TOOLING_TESTS = "Gepetto/E3/devtools/tests/test_release_materialize.py"
# BL-162 AP-3 WO-3-C1: the cut-over tools' oracle, and the scratch-repository
# fixtures both oracles build their releases with.
RELEASE_ACTIVATION_TESTS = "Gepetto/E3/devtools/tests/test_release_activate.py"
RELEASE_FIXTURES = "Gepetto/E3/devtools/tests/release_fixtures.py"

# BL-138 AP-10 WO-B, PL ownership invariant. Every newly collected node must be
# Family-owned before acceptance, and the ratchet is what measures that -- but
# until now it was triggered by exactly two paths, so adding an unowned test
# anywhere else planned a bounded T1 that never ran it. The debt then surfaced at
# the next GLOBAL sweep, which is the wrong place and the wrong AP.
#
# A basename trigger rather than a directory prefix: test trees are scattered
# across every package, so a prefix cannot say "wherever a node can appear" and
# an enumeration of them would be the hand-maintained list this BL has watched
# drift three times. Implemented as catalog data on purpose -- the alternative
# was a planner-side collection on every plan, which would charge every change
# for a guard that only test-touching changes need.
#
# Measured cost: the ratchet module runs in 7.61 s serial, all of it one
# `--collect-only` over `_FULL_PYTEST_SCOPE` in a module-scoped fixture. That is
# what a test-touching T1 now pays; the escalation bar for this WO was 60 s.
ANY_TEST_MODULE = "**/test_*.py"

# BL-138 AP-3b wave 2. The AP-4 mirror guard: three hand-maintained lists name
# the `Gepetto/E3/quality` modules a disposable lane root imports, and the guard
# proves each list is complete and each listed module closes its imports inside
# it. Its eight nodes were owned by nothing and triggered by nothing -- the one
# unregistered surface in `E3/devtools/` -- so an edit to any of the three list
# holders re-ran nothing that checks them. All three holders are triggers for
# that reason; the guard is the only member because it IS the proof, the same
# pair-shape as `dev.ownership_ratchet` above.
MIRROR_PARITY_TESTS = "Gepetto/E3/devtools/tests/test_mirror_parity.py"
DRILL_HARNESS = "Gepetto/E3/tests/drill_harness.py"
DEV_LANES_CONTROLLER: tuple[str, ...] = (
    "tools/dev-lanes.ps1",
    "tools/dev-lanes.core.ps1",
    "tools/dev-lanes.preflight.ps1",
    "tools/dev-lanes.status.ps1",
    "tools/dev-lanes.selfcheck.ps1",
    "tools/dev-lanes.integrate.ps1",
    "tools/dev-lanes.lifecycle.ps1",
    "tools/dev-lanes.recover.ps1",
)
DEV_LANES_FACT_SHEET = "tools/dev-lanes.FACT_SHEET.md"

# Exact declarations from the tracked Markdown inventory. Unknown Markdown is
# deliberately absent: a suffix cannot distinguish prose from fixtures or data.
DECLARED_DOCUMENTATION = frozenset({
    "AGENTS.md",
    "CLAUDE.md",
    "Gepetto/E3/assessment/FACT_SHEET.md",
    "Gepetto/E3/comms_harness/README.md",
    "Gepetto/E3/quality/FACT_SHEET.md",
    "Gepetto/EC/bootstrap/FACT_SHEET.md",
    "Gepetto/EC/caddy/README.md",
    "Gepetto/EC/device_agents/FACT_SHEET.md",
    "Gepetto/EC/file_service/access-service-factsheet.md",
    "Gepetto/EC/profiles/FACT_SHEET.md",
    "Gepetto/EC/registry/FACT_SHEET.md",
    "Gepetto/EC/router/FACT_SHEET.md",
    "Gepetto/EC/ui/FACT_SHEET.md",
    "Gepetto/EC/workerbee/FACT_SHEET.md",
    "Gepetto/Epoptis/dependency_reporting/FACT_SHEET.md",
    "Gepetto/M2/FACT_SHEET.md",
    "Gepetto/M2/policy/FACT_SHEET.md",
    "Gepetto/MK/governance/ANCHOR_RUNBOOK.md",
    "Gepetto/MK/governance/FACT_SHEET.md",
    "Gepetto/config/FACT_SHEET.md",
    "Gepetto/persistence/FACT_SHEET.md",
})

DOCUMENTATION_CONSUMERS: tuple[tuple[str, str], ...] = (
    (DEV_LANES_FACT_SHEET, "Gepetto/E3/devtools/tests/test_dev_lanes_fact_sheet.py"),
    ("Gepetto/E3/quality/CATALOG_MAP.md", "Gepetto/E3/quality/tests/test_catalog_map.py"),
)
DOCUMENTATION_ORACLE_FAMILIES = {
    DEV_LANES_FACT_SHEET: "dev.lanes_fact_sheet_consistency",
    "Gepetto/E3/quality/CATALOG_MAP.md": "dev.catalog_map_consistency",
}
DEV_LANES_HARNESS = "Gepetto/E3/devtools/tests/dev_lanes_harness.py"
DEV_LANES_STATE = "Gepetto/E3/devtools/tests/test_dev_lanes_state.py"
DEV_LANES_GATE = "Gepetto/E3/devtools/tests/test_dev_lanes_gate.py"
DEV_LANES_MUTATION = "Gepetto/E3/devtools/tests/test_dev_lanes_mutation.py"
DEV_LANES_DEPENDENCY = "Gepetto/E3/devtools/tests/test_dev_lanes_dependency.py"
DEV_LANES_HOOKS = "Gepetto/E3/devtools/tests/test_dev_lanes_hooks.py"
DEV_LANES_FORBIDDEN = "Gepetto/E3/devtools/tests/test_dev_lanes_forbidden.py"
DEV_LANES_FACT_SHEET_TESTS = (
    "Gepetto/E3/devtools/tests/test_dev_lanes_fact_sheet.py"
)
DEV_LANES_MATRIX_MODULES: tuple[str, ...] = (
    DEV_LANES_STATE,
    DEV_LANES_GATE,
    DEV_LANES_MUTATION,
    DEV_LANES_DEPENDENCY,
    DEV_LANES_HOOKS,
    DEV_LANES_FORBIDDEN,
)
LIFECYCLE_DRILLS = "Gepetto/E3/tests/test_lifecycle_drills.py"
CONTROL_STATE_DRILLS = "Gepetto/E3/tests/test_control_state_drills.py"
PARK_DRILLS = "Gepetto/E3/tests/test_park_drills.py"
SELFCHECK_DRILLS = "Gepetto/E3/tests/test_selfcheck_drills.py"
T3_ORCHESTRATION_DRILLS = "Gepetto/E3/tests/test_t3_orchestration_drills.py"
# BL-138 AP-3c WO-5. The engine's own package and its own suite. The prefix is a
# capability root, and naming one is normally refused -- PL ruling E3 allows it
# here for exactly one reason: `planner._special_global_reason` already forces
# this prefix to GLOBAL unconditionally, so the trigger cannot broaden anything
# and the Family is measured plan- and batch-neutral.
QUALITY_PACKAGE = "Gepetto/E3/quality"
QUALITY_TESTS = "Gepetto/E3/quality/tests"
QUALITY_EXECUTION = "Gepetto/E3/quality/execution.py"
QUALITY_INTEGRATION = "Gepetto/E3/quality/integration.py"

# BL-147 AP-3: `dev.quality_engine_surface` split into five module-aligned
# Families (census 5.2). Today every path under the package is GLOBAL by
# `planner._special_global_reason` whatever triggers it, so the split changes
# attribution, not selection; it is the shape AP-4's bounded-tests rule needs.
# The original oracle -- the whole suite -- stays on the core Family, so no
# evidence the engine had is lost.
QUALITY_CORE_MODULES: tuple[str, ...] = tuple(
    f"{QUALITY_PACKAGE}/{name}" for name in (
        "__init__.py", "contracts.py", "execution.py", "identity.py",
        "integration.py", "planner.py", "source.py", "worlds.py",
    )
)
QUALITY_CATALOG_MODULES: tuple[str, ...] = tuple(
    f"{QUALITY_PACKAGE}/{name}" for name in (
        "catalog.py", "catalog_bootstrap.py", "catalog_capabilities.py",
        "catalog_devinfra.py", "catalog_m2.py", "catalog_s1.py",
        "catalog_scoped.py", "catalog_shared.py",
    )
)
QUALITY_CATALOG_TESTS: tuple[str, ...] = tuple(
    f"{QUALITY_TESTS}/{name}" for name in (
        "test_bootstrap_catalog.py", "test_capability_catalog.py",
        "test_conftest_containment.py", "test_consumer_containment.py",
        "test_cross_domain_catalog.py", "test_devinfra_catalog.py",
        "test_evidence_category.py", "test_m2_catalog.py", "test_s1_catalog.py",
        "test_ui_catalog.py",
    )
)
QUALITY_GATE_TIMING = f"{QUALITY_PACKAGE}/gate_timing.py"
# BL-147 AP-4 WO-4-C (PL R3). The consumer map: generated data, its generator and
# its parity guard. `**/*.py` because any Python edit can add an import edge --
# the pattern of `ANY_TEST_MODULE` for the ownership ratchet: a statement about a
# kind of file, supplemental by construction, never a mapping of the path.
CONSUMER_MAP_DATA = f"{QUALITY_PACKAGE}/catalog_consumers.json"
CONSUMER_MAP_GENERATOR = f"{QUALITY_TESTS}/consumer_map.py"
CONSUMER_MAP_TESTS = f"{QUALITY_TESTS}/test_consumer_map.py"
ANY_PYTHON_MODULE = "**/*.py"
EOL_POLICY_TESTS = "Gepetto/E3/devtools/tests/test_eol_policy.py"
QUALITY_GATE_TIMING_TESTS = f"{QUALITY_TESTS}/test_gate_timing.py"
QUALITY_NODE_TRACE_MODULES: tuple[str, ...] = tuple(
    f"{QUALITY_PACKAGE}/{name}" for name in (
        "gepetto_node_trace.py", "member_coverage.py", "node_test.py",
    )
)
QUALITY_NODE_TRACE_TESTS: tuple[str, ...] = (
    f"{QUALITY_TESTS}/test_member_coverage.py",
    f"{QUALITY_TESTS}/test_node_test.py",
)

# The lane-lifecycle Families are enumerated against two evidence bodies
# and nothing else. The split test_dev_lanes_*.py modules are the PowerShell 7
# subprocess matrix; the drills under Gepetto/E3/tests reach the states the
# matrix cannot reproduce in place -- a stale target, a foreign upstream, a
# legacy lock, a dead lock owner, an injected merge failure, out-of-band
# movement mid-run.
#
# Granularity rule: a container is named whole when every
# case inside it proves the same Family property, and is broken down to node ids
# only where it straddles two Families. TestReturnBranchFreshness, TestHappyPath
# and TestIllegalPhase straddle across files; nothing else does.
#
# The drill modules are deliberately NOT triggers of these Families. Editing a
# drill changes evidence, not the tool, and dev.lifecycle_drill_surface already
# runs that whole directory for a Gepetto/E3/tests change. Naming them as
# triggers here would pull the minutes-long matrix into every drill edit and
# prove nothing more.

# BL-147 AP-3 SPLIT: `test_dep_surface.py` is named class by class so its one
# P6-valid oracle, `TestWorldLockParity`, can leave for `cross.world_lock_parity`.
# A class added later is caught by `dev.ownership_ratchet` until it is named.
DEP_SURFACE_TESTS = "Gepetto/E3/devtools/tests/test_dep_surface.py"
_DEP_SURFACE_CLASSES: tuple[str, ...] = tuple(
    f"{DEP_SURFACE_TESTS}::{name}"
    for name in ("TestClassify", "TestScan", "TestChangedFiles", "TestRender")
)
WORLD_LOCK_PARITY = f"{DEP_SURFACE_TESTS}::TestWorldLockParity"
#: The only `cross` Families, each with the reason its ONE oracle necessarily
#: protects more than one domain (P6). `tests/test_evidence_category.py` derives
#: `cross` from this table and refutes an entry whose triggers do not reach two
#: domains -- a declaration, never a default.
P6_CROSS_FAMILIES: dict[str, str] = {
    "cross.world_lock_parity": (
        "One assertion constrains the root world and the Assessment world "
        "together: shared packages resolve to one version and the root runtime "
        "dependencies are declared verbatim in the Assessment world, so a change "
        "on either side breaks it (PL R3b)."
    ),
}

# The dependency contract: detected from the named branch, authorized only by a
# declared maintenance lane. The matrix proves the branch-vs-worktree verdict and
# the authority rule; the drills prove a change master authored is not charged to
# the lane, and that a real lane-authored one still is.
_DEPENDENCY_SURFACE_EVIDENCE: tuple[str, ...] = (
    f"{DEV_LANES_DEPENDENCY}::TestReturnBranchFreshness::test_undeclared_dependency_change_is_blocked",
    f"{DEV_LANES_DEPENDENCY}::TestReturnBranchFreshness::test_declared_dependency_maintenance_is_allowed",
    f"{DEV_LANES_DEPENDENCY}::TestReturnBranchFreshness::test_maintenance_word_in_bl_name_does_not_authorize",
    f"{DEV_LANES_DEPENDENCY}::TestReturnBranchFreshness::test_verdict_follows_the_named_branch_not_the_worktree",
)
# BL-138 AP-10 WO-E. One module, not five node ids inside a module another
# Family binds whole. The five cases are unchanged and still the same five: they
# moved file, not meaning. What moved with them is deselectability -- while they
# sat inside `test_lifecycle_drills.py`, no T3 could omit the drill surface
# without deleting this `cross` Family's evidence along with it, because
# `--deselect` matches by node-id prefix. Measured cost of that entanglement at
# WO-B: 5553 s of 5893 s blocked.
DEPENDENCY_DRILLS = "Gepetto/E3/tests/test_dependency_drills.py"
_DEPENDENCY_SURFACE_DRILLS: tuple[str, ...] = (DEPENDENCY_DRILLS,)

# The control state itself: which phases exist, which transitions are legal, what
# happens to the lane when one fails, and who may move master at the end. The
# master guards sit here rather than with the hook Family because what they
# enforce is a phase predicate -- nothing reaches master unless the recorded run
# says VERIFIED -- and a corrupt or missing lock is a state-machine fault.
_STATE_MACHINE_EVIDENCE: tuple[str, ...] = (
    f"{DEV_LANES_STATE}::TestPreconditions",
    f"{DEV_LANES_STATE}::TestHappyPath::test_preflight_ok_on_a_clean_pushed_branch",
    f"{DEV_LANES_STATE}::TestHappyPath::test_prepare_stages_a_candidate_and_locks",
    f"{DEV_LANES_STATE}::TestHappyPath::test_release_after_operator_commit_clears_the_lock",
    f"{DEV_LANES_STATE}::TestHappyPath::test_status_reports_each_phase",
    f"{DEV_LANES_STATE}::TestReturnBranchFreshness::test_stale_return_fast_forwards_locally_then_requires_retry",
    f"{DEV_LANES_STATE}::TestReturnBranchFreshness::test_divergent_return_blocks_without_mutation",
    f"{DEV_LANES_STATE}::TestRunContention",
    f"{DEV_LANES_STATE}::TestControlStateLifecycle",
    # The rewrite primitive under the phases above: repeated rewrite, refusal
    # leaving the prior run intact, and the bounded contention budget. It is the
    # mechanism the whole state machine is written through, so it is owned here
    # rather than beside the gate. Named whole-class, as its neighbours are --
    # every case in it proves one property of that one rewrite.
    f"{DEV_LANES_STATE}::TestControlStateRewrite",
    # Same property seen from the T3 plan boundary: a control state that could
    # not be recorded must be reported as that and must leave the run unchanged,
    # never as an unreadable plan. The claim is about the control state, so it
    # belongs to the Family that owns it; the gate Family draws only on
    # test_dev_lanes_gate.py.
    f"{DEV_LANES_STATE}::TestT3PlanErrorBoundary",
    f"{DEV_LANES_STATE}::TestMergeFailure",
    f"{DEV_LANES_STATE}::TestIllegalPhase::test_release_without_verify",
    f"{DEV_LANES_STATE}::TestIllegalPhase::test_abort_without_a_lock",
    f"{DEV_LANES_STATE}::TestIllegalPhase::test_release_without_the_operator_commit_is_blocked",
    f"{DEV_LANES_STATE}::TestAbort",
    f"{DEV_LANES_STATE}::TestLinkedWorktreeReturnBranch",
    f"{DEV_LANES_STATE}::TestMasterCommitGuard",
    f"{DEV_LANES_STATE}::TestMasterPushGuard",
    f"{DEV_LANES_FORBIDDEN}::TestForbiddenVerbs",
)
# BL-147 AP-3 NARROW. The drill modules this Family used to name -- 19 functions of
# `test_lifecycle_drills.py` and the control-state, park, selfcheck and T3
# orchestration modules whole -- are owned by the verb-script drill Families in
# `catalog_scoped.py` now, triggered by the controller scripts they drive.

# Reaching VERIFIED: the candidate-bound T3 plan, the policy that binds Full
# pytest to it, the bundle that must match the exact candidate, and the two
# transition cases that make VERIFIED a consequence of accepted evidence rather
# than of asking for it.
_GATE_EVIDENCE: tuple[str, ...] = (
    f"{DEV_LANES_GATE}::TestHappyPath::test_verify_promotes_to_verified",
    f"{DEV_LANES_GATE}::TestIllegalPhase::test_verify_without_prepare",
    f"{DEV_LANES_GATE}::TestCandidateBoundT3",
    f"{DEV_LANES_GATE}::TestCandidateValidationAndProductionWorkflow",
)

# Identity and mutation: the fingerprint is computed the same way twice, moves
# when the index moves, and refuses to exist when it cannot be computed -- and
# tracked, untracked or upstream movement after evidence invalidates verify.
_MUTATION_SENTINEL_EVIDENCE: tuple[str, ...] = (
    f"{DEV_LANES_MUTATION}::TestVerifyGuards",
    f"{DEV_LANES_MUTATION}::TestVerifyGuardsContinued",
    f"{DEV_LANES_MUTATION}::TestCanonicalCandidateFingerprint",
)


def devinfra_families() -> tuple[EvidenceFamily, ...]:
    """Build the frozen Families without filesystem-dependent state."""
    lane_exec = LANE_EXEC_TESTS
    return (
        _family(
            "dev.ownership_ratchet",
            "Every collected pytest node is either claimed by a catalog Family member or listed in the shrink-only ownership inventory with a disposition.",
            (
                OWNERSHIP_INVENTORY, OWNERSHIP_RATCHET_TESTS, ANY_TEST_MODULE,
                IMPORT_BOUNDARY_CHECKER, IMPORT_BOUNDARY_TESTS,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(OWNERSHIP_RATCHET_TESTS),
                # BL-147 AP-3 (F-3 ruling). The import-boundary baseline is the
                # same kind of repo-wide ownership fact -- which domain may import
                # which -- and this Family is already never omissible, runs in
                # every GLOBAL plan and on every test-module edit. A red checker
                # is now a red gate.
                _member(IMPORT_BOUNDARY_TESTS),
            ),
            # BL-138 AP-10 WO-A. The oracle IS a repo-wide observation: a real
            # `--collect-only` over `execution._FULL_PYTEST_SCOPE` at the live
            # repo root (`test_ownership_ratchet.py:135-136`). A product-only
            # change that adds a test node moves what it sees, so it can never
            # be omitted from a T3 that reaches no devinfra surface.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "dev.mirror_parity",
            "The three hand-maintained mirror lists name every Gepetto/E3/quality module a disposable lane root will import, and every listed module closes its imports inside the list.",
            (DEV_LANES_HARNESS, LANE_EXEC_TESTS, MIRROR_PARITY_TESTS, DRILL_HARNESS),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member(MIRROR_PARITY_TESTS),),
        ),
        _family(
            "dev.lane_provenance",
            "Development commands execute from the assigned lane and canonical package origin.",
            (
                "Gepetto/E3/devtools/provenance.py",
                "Gepetto/E3/devtools/tests/test_provenance.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member("Gepetto/E3/devtools/tests/test_provenance.py"),),
        ),
        _family(
            "dev.shell_python_identity",
            "The lane wrapper binds canonical Python and a resolved PowerShell 7 child without fallback, "
            "and provenance, interpreter binding, shell resolution and child execution occur in fail-closed order.",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{lane_exec}::TestChildEdition"),
                _member(f"{lane_exec}::TestNoFallback"),
                _member(f"{lane_exec}::TestWrapperContract"),
                # BL-147 AP-2 MERGE of `dev.child_sequencing`: same triggers, and
                # its one oracle node lies inside `TestWrapperContract` above. Kept
                # by name so the sequencing evidence stays visible, not implied.
                _member(
                    f"{lane_exec}::TestWrapperContract::test_provenance_failure_blocks_before_shell_resolution"
                ),
                # BL-138. `-PowerShellPath` is the override half of "binds a
                # resolved PowerShell 7 child without fallback", and it sits at
                # module level rather than in one of the classes above, which is
                # the only reason it was owned by nothing.
                _member(f"{lane_exec}::test_override_selects_the_given_executable"),
            ),
        ),
        _family(
            "dev.gate_declaration",
            "Every test execution declares a supported gate and applicable lane before any basetemp or child work.",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{lane_exec}::TestGateDeclaration"),
                _member(f"{lane_exec}::TestNoTestDeclaration"),
                # BL-138. The plan-bound half of the same property: T1/T2 refuse
                # without a plan, refuse a free-form command, and T0/NoTest
                # cannot claim plan-bound evidence. Registrable only since
                # AP-3.1 -- two of its seven nodes skipped invisibly to protect
                # the live session's basetemp, so binding it before the trace
                # recorded outcomes would have banked a member that could be
                # attested PASS while contributing nothing.
                _member(f"{lane_exec}::TestEvidencePlanCutover"),
            ),
        ),
        _family(
            "dev.basetemp_privilege_isolation",
            "Gate basetemps are isolated by lane and privilege and cannot be caller-selected or reused dirty.",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{lane_exec}::TestBasetempOwnership"),
                _member(
                    f"{lane_exec}::TestBasetempOwnership",
                    provider=ELEVATED_PYTEST_PROVIDER,
                ),
                _member(f"{lane_exec}::TestBasetempCollisions"),
                # BL-138. Lane binding IS basetemp isolation: both cases assert
                # `basetemp_reported(r) is None`, i.e. that a mislabelled lane
                # is refused before section 5 touches any directory.
                _member(f"{lane_exec}::TestLaneConsistency"),
            ),
        ),
        _family(
            "dev.t0_parallel_policy",
            "The wrapper owns PYTEST_ADDOPTS for T0: it decides parallel or serial from the command it is given, states the reason, emits exactly the tokens that decision implies, and never rewrites the caller's command.",
            ("tools/lane-exec.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member(f"{lane_exec}::TestT0ParallelPolicy"),),
        ),
        _family(
            "dev.quality_engine_core",
            "A change to the evidence engine's core -- contracts, identity, planner, execution, integration, worlds and the source snapshot -- is attested by the whole engine suite that proves catalog, planner, execution and integration behaviour.",
            QUALITY_CORE_MODULES,
            # INCOMPLETE with a GLOBAL fallback, and that is the honest edge
            # rather than a weaker one. `planner._special_global_reason` broadens
            # every path under this prefix to GLOBAL before it ever looks at a
            # trigger, so this Family can never bound anything, and claiming
            # DERIVABLE_COMPLETE would assert a containment it never provides.
            # Measured plan-neutral: gate, family selection and batch composition
            # are identical with and without it -- including the 64-member
            # `process` batch, because the member carries no marker and is
            # therefore substituted into the Full-pytest run.
            #
            # What it changes is provenance. Before it, an edit to `gate_timing.py`
            # or `member_coverage.py` triggered ZERO Families, so under D26 the run
            # claimed nothing bound to the change: 595 collected nodes executed by
            # every sweep, attested by no plan, and carried in
            # `ownership_inventory.json` as permanently `exempt`. With it, one
            # Family is triggered and those nodes are claimed, attested and timed.
            EdgeQuality.INCOMPLETE,
            (_member(QUALITY_TESTS),),
            fallback="GLOBAL",
            # BL-138 AP-10 WO-A, F138-13. The most expensive devinfra Family is
            # not devinfra-only. Its partition proofs run `git ls-files --
            # Gepetto/M2/` and `pytest --collect-only Gepetto/M2` with
            # `cwd=REPO_ROOT` (`test_m2_catalog.py:428,440`), the same for
            # `EC/bootstrap` and the six capability roots, and
            # `collect("Gepetto")` asserting `len > 1000`
            # (`test_devinfra_catalog.py:1285,1321`). Adding a file under
            # `Gepetto/M2/` changes what this oracle observes.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "dev.quality_catalog",
            "A change to the catalog modules is attested by the catalog proofs: frozen Family sets, owner partitions, consumer containment, the domain derivation and the conftest rule.",
            QUALITY_CATALOG_MODULES + QUALITY_CATALOG_TESTS,
            # Every catalog module is `CATALOG_CHANGE` -> GLOBAL + D26 sweep in the
            # planner already; INCOMPLETE/GLOBAL says the same thing honestly.
            EdgeQuality.INCOMPLETE,
            tuple(_member(selector) for selector in QUALITY_CATALOG_TESTS),
            fallback="GLOBAL",
            # The partition proofs `git ls-files` and `--collect-only` live trees.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "dev.quality_gate_timing",
            "Gate timing is recorded per batch, family and member into a diagnostic store that never decides a verdict, keeps a window of three per basis and survives its own corruption.",
            (QUALITY_GATE_TIMING, QUALITY_GATE_TIMING_TESTS),
            EdgeQuality.EXPLICIT,
            (_member(QUALITY_GATE_TIMING_TESTS),),
        ),
        _family(
            "dev.quality_node_trace",
            "Every pytest-family member is bound to the node ids its invocation really reported, a node_test member to its structured result, and a member that ran nothing cannot be attested.",
            QUALITY_NODE_TRACE_MODULES + QUALITY_NODE_TRACE_TESTS,
            EdgeQuality.EXPLICIT,
            tuple(_member(selector) for selector in QUALITY_NODE_TRACE_TESTS),
            # The refutation detector sees `--collect-only` in the helpers these
            # suites import, so BOUNDED would be refuted.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "dev.quality_engine_tests",
            "An edit confined to the engine's own tests, fixtures and test helpers re-runs the engine suite it belongs to.",
            (f"{QUALITY_TESTS}/**",),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member(QUALITY_TESTS),),
            # GLOBAL, like the core Family: `Gepetto/E3/quality/` lies under no
            # owner boundary's prefixes, so `OWNER:E3` would name an owner the
            # boundary map cannot produce for this subtree.
            fallback="GLOBAL",
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            # D8. The block is the wrapper's only machine-readable output -- the
            # orchestrator and `result_block` both parse it -- and its property is
            # neither shell identity nor gate declaration nor sequencing, which is
            # why it is owned here rather than folded into a neighbour. Before this
            # Family the class proving it was owned by nothing: `test_lane_exec.py`
            # sits outside the dev-lanes matrix partition proof, so a change that
            # thinned or broke this evidence would have been caught by no guard.
            "dev.run_result_contract",
            "Every wrapper run ends in exactly one terminal, uncoloured result "
            "block naming its verdict, exit code, run id and receipt, and no "
            "earlier line can be read as that verdict. Bounded test diagnostics "
            "and semantic status colors preserve this distinction without exposing raw PASS output.",
            ("tools/lane-exec.ps1", "tools/dev-lanes.core.ps1", "tools/dev-lanes.integrate.ps1", lane_exec),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member(f"{lane_exec}::TestResultContract"),
             _member(f"{lane_exec}::TestBoundedTestOutput")),
        ),
        _family(
            "dev.dependency_surface_preflight",
            # The artifacts themselves are triggers, not only the tooling that
            # detects them: a dependency contract that changes must re-prove the
            # control surface that governs such changes. What this mapping proves
            # is dependency-contract and world consistency. It does NOT prove
            # consumer impact, and a bounded plan here is NOT a claim that a
            # package update has a small blast radius — consumer and effect
            # breadth is determined by Research → Compare → Decide and the Test
            # Scope Envelope that decision approves.
            "Dependency-contract changes are detected from the intended branch and require declared maintenance authority; a dependency-contract artifact re-proves that control surface, never the consumer impact of the change it carries.",
            (
                "Gepetto/E3/devtools/dep_surface.py",
                "Gepetto/E3/devtools/tests/test_dep_surface.py",
                *DEPENDENCY_CONTRACT_TRIGGERS,
                *DEV_LANES_CONTROLLER,
                DEV_LANES_HARNESS,
                DEV_LANES_DEPENDENCY,
                # BL-138 AP-10 WO-E. The drill tree, kept as a trigger although
                # this Family now names only one module inside it. Before the
                # split, ANY edit under this prefix ran these five cases -- the
                # drill Family's file member swept them in -- and dropping that
                # would be a real loss: `drill_harness.py` is shared, so a change
                # to it can break them. The prefix reproduces exactly what the
                # file member used to buy, which is what WO-C did for the same
                # tree and the same reason.
                DRILL_TREE,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                *(_member(selector) for selector in _DEP_SURFACE_CLASSES),
                _member("Gepetto/E3/quality/tests/test_devinfra_catalog.py::TestDependencyContractMapping",
                    role=MemberRole.WIRING),
                *(_process_member(selector) for selector in _DEPENDENCY_SURFACE_EVIDENCE),
                *(_process_member(selector) for selector in _DEPENDENCY_SURFACE_DRILLS),
            ),
            # BL-147 AP-2 (R-A). Was fail-closed CROSS because its triggers
            # (`DEPENDENCY_CONTRACT_TRIGGERS`: root `pyproject.toml`/`uv.lock`/
            # `.python-version`, `EC/device_agents/*`, the Assessment project)
            # span regions (BL-138 AP-10 WO-A). Its oracles guard the lane's
            # dependency-maintenance authority -- DEVINFRA; the triggers stay as
            # reach edges. The one P6-valid oracle inside it,
            # `test_dep_surface.py::TestWorldLockParity`, leaves as
            # `cross.world_lock_parity` in AP-3 (disposition SPLIT, applied).
            # REPO_WIDE: its wiring member collects `_FULL_PYTEST_SCOPE`.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "cross.world_lock_parity",
            "The root and Assessment dependency worlds agree: every shared package resolves to one version, the root runtime dependencies are declared verbatim in the Assessment world, and the root declares no Assessment package.",
            (
                "pyproject.toml",
                "uv.lock",
                "Gepetto/E3/assessment/pyproject.toml",
                "Gepetto/E3/assessment/uv.lock",
                DEP_SURFACE_TESTS,
            ),
            EdgeQuality.EXPLICIT,
            (_member(WORLD_LOCK_PARITY),),
            # BL-147 AP-3. The one P6-valid `cross` (census 4): see
            # `P6_CROSS_FAMILIES`. Not scope-assessed -- `cross` is never omitted.
            evidence_category=EvidenceCategory.CROSS,
            observation_scope=ObservationScope.NOT_ASSESSED,
        ),
        _family(
            "dev.environment_mutation",
            "Central environment fingerprints detect lock, interpreter configuration, and installed-surface mutation without mutating state.",
            (
                "Gepetto/E3/devtools/env_guard.py",
                "Gepetto/E3/devtools/tests/test_env_guard.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member("Gepetto/E3/devtools/tests/test_env_guard.py"),),
        ),
        _family(
            "dev.integration_candidate_state_machine",
            "Integration candidates move only through the declared lock, prepare, verify, abort, and release phases.",
            (
                *DEV_LANES_CONTROLLER,
                DEV_LANES_HARNESS,
                DEV_LANES_STATE,
                DEV_LANES_FORBIDDEN,
                QUALITY_INTEGRATION,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            # BL-147 AP-3 NARROW: the 23 drill members (`_STATE_MACHINE_DRILLS`)
            # moved to the verb-script drill Families (`catalog_scoped.py`), which
            # are triggered by the same controller scripts.
            tuple(_process_member(selector) for selector in _STATE_MACHINE_EVIDENCE),
        ),
        _family(
            "dev.gate_evidence_verified",
            "VERIFIED is reached only after candidate identity remains stable and declared gate evidence has been accepted.",
            (
                *DEV_LANES_CONTROLLER,
                DEV_LANES_HARNESS,
                DEV_LANES_GATE,
                QUALITY_EXECUTION,
                QUALITY_INTEGRATION,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            tuple(_process_member(selector) for selector in _GATE_EVIDENCE),
        ),
        _family(
            "dev.mutation_sentinel",
            "Tracked, untracked, staged-candidate, and upstream-master mutation after evidence invalidates verification.",
            (
                *DEV_LANES_CONTROLLER,
                DEV_LANES_HARNESS,
                DEV_LANES_MUTATION,
                QUALITY_INTEGRATION,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            tuple(
                _process_member(selector) for selector in _MUTATION_SENTINEL_EVIDENCE
            ),
        ),
        _family(
            "dev.consumer_map_parity",
            "The committed consumer map is exactly what the tracked tree, the ownership inventory and the two dependency-world venvs produce: every module's test, fixture-provider and production importers, each world's executed set and imported distributions; and every generated or edited file has the line ending .gitattributes declares for it.",
            (
                CONSUMER_MAP_DATA, CONSUMER_MAP_GENERATOR, CONSUMER_MAP_TESTS,
                OWNERSHIP_INVENTORY, ANY_PYTHON_MODULE, EOL_POLICY_TESTS,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            # BL-147 AP-4 WO-4-D (PL R6, F161-w): the EOL-drift guard joins the
            # generated-artifact guard -- both answer "is what a generator wrote
            # what it should have written", and both run on every `.py` change,
            # which is every change that can touch a generator.
            (_member(CONSUMER_MAP_TESTS), _member(EOL_POLICY_TESTS)),
            fallback="GLOBAL",
            # It regenerates from `git ls-files` over the whole tree and reads
            # both venvs' metadata: a repo-wide observation by construction.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "dev.catalog_map_consistency",
            "The generated catalog map matches the live catalog and preserves its validated-document declarations.",
            # BL-147 AP-4 WO-4-D (PL R7): `dep_surface.py` feeds the catalog
            # digest, so editing it runs the digest pin this Family carries.
            (
                "Gepetto/E3/quality/CATALOG_MAP.md", "Gepetto/E3/quality/tests/test_catalog_map.py",
                "Gepetto/E3/devtools/dep_surface.py",
            ),
            EdgeQuality.EXPLICIT,
            (_member("Gepetto/E3/quality/tests/test_catalog_map.py"),),
            fallback="GLOBAL",
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        _family(
            "dev.lanes_fact_sheet_consistency",
            "The operating FACT_SHEET command, result, phase, recovery, and reference contracts match the live controller.",
            (
                *DEV_LANES_CONTROLLER,
                DEV_LANES_FACT_SHEET,
                DEV_LANES_FACT_SHEET_TESTS,
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (_member(DEV_LANES_FACT_SHEET_TESTS),),
        ),
        # BL-138 AP-7b. The S16 seam. `source.py` reads `lstat` and maps what it
        # finds onto `120000` / `100755` / `100644`; that mapping is the only
        # thing in a snapshot that is a claim about the host rather than a digest
        # of content, and nothing asserted it. The claim is not portable, which is
        # the point: on Windows the execute bit is derived from the file
        # extension, so the mode recorded for an untracked file is a host fact.
        #
        # The `120000` branch is live on POSIX and unreachable on every Windows
        # lane (`core.symlinks=false`, no symlink-mode file tracked). The
        # NON_VACUITY member records that precondition rather than asserting the
        # branch, and fails if either fact changes.
        _family(
            "dev.worktree_mode_observation",
            "The development snapshot translates live inode state into Git's mode vocabulary exactly as this host reports it: an untracked regular file is 100644, an untracked executable is 100755, a tracked path keeps the mode Git recorded, a deletion carries no mode at all, and an ignored path is not observed.",
            (WORKTREE_SOURCE, WORKTREE_MODE_TESTS),
            EdgeQuality.EXPLICIT,
            (
                _member(f"{WORKTREE_MODE_TESTS}::TestWorktreeModesAreReal"),
                _member(
                    f"{WORKTREE_MODE_TESTS}::TestWorktreeModesLive",
                    role=MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
            # BL-138 AP-10 WO-A. `_git(Path.cwd(), "ls-files", "-s")` enumerates
            # the mode of every tracked file in the live repository
            # (`test_source_modes.py:165`), so a symlink-mode file added
            # anywhere -- product included -- changes its verdict.
            observation_scope=ObservationScope.REPO_WIDE,
        ),
        # BL-161 AP-1b. `tools/` had one unclaimed corner left, and it was the one
        # that decides whether a binary this repository executes is the artifact
        # its audited digest names. The gap was not theoretical: AP-1's own WO-1b
        # plan (`sha256:f9311496...`) reported `INCOMPLETE_EDGE` on
        # `tools/fetch_dev_binaries.py` and `tools/bin/manifest.toml`, broadened to
        # GLOBAL over 95 Families, dragged in an elevated batch nothing had
        # triggered -- and among all of it ran no test of the fetcher, because none
        # existed.
        #
        # A non-package path is a first-class trigger here and always has been:
        # `dev.shell_python_identity` and `dev.gate_declaration` already trigger on
        # `tools/lane-exec.ps1`, and `dev.mutation_sentinel` on the whole
        # `dev-lanes` controller set. What was missing was the oracle, not the form.
        #
        # EXPLICIT rather than DERIVABLE_COMPLETE: the channel is exactly these two
        # files plus the module that proves them: no naming rule derives the set,
        # and a third file joining the channel must be added here deliberately.
        # BOUNDED: the oracle builds its own fixture archive in `tmp_path` and
        # redirects the script's `BIN` there, so it observes nothing of the live
        # repository except the one module it imports by path.
        _family(
            "dev.dev_binary_channel",
            "Every pinned development binary is the artifact its manifest digest names: a single-file entry extracts and verifies its one member, a bundle entry verifies every member's own digest before writing any of them and writes nothing at all if one fails, the entry point must resolve to a member that verified, and --check reports 0/1/2 naming the member at fault without ever repairing it.",
            (DEV_BINARY_FETCHER, DEV_BINARY_MANIFEST, DEV_BINARY_TESTS),
            EdgeQuality.EXPLICIT,
            (
                _member(f"{DEV_BINARY_TESTS}::TestSingleFileEntry"),
                _member(f"{DEV_BINARY_TESTS}::TestBundleEntry"),
                _member(f"{DEV_BINARY_TESTS}::TestVerifyExitCodes"),
                _member(f"{DEV_BINARY_TESTS}::TestBundleWritesNothingOnAMismatch"),
                # Every other member here asserts a refusal, and a verifier that
                # refused everything would satisfy them all. This one pins the
                # hinge: the same member verified, flipped by one bit, verified
                # again.
                _member(
                    f"{DEV_BINARY_TESTS}::TestDigestCheckIsLoadBearing",
                    role=MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        # BL-162 AP-3 WO-3-B1. The oracle copies the script into a scratch
        # repository in `tmp_path` and materializes into a scratch ProdRoot
        # beside it; of the live repository it reads only the script and two
        # pinned files it copies. Declared REPO_WIDE all the same: its digest
        # oracle rebuilds the tree and venv listings with `rglob`, which the
        # 6.7 detector refutes a BOUNDED claim on (the `assessment.evaluation_
        # pipeline` precedent); over-declaring costs only an omission. The
        # members drive pwsh, git and uv but run in seconds, so they carry no
        # `process` marker -- that exemption is the dev-lanes and drill
        # matrices' alone. WO-3-B2 added Caddy, the interpreter check and the
        # seal to the materializer; WO-3-C1 the journaled cut-over, whose
        # oracle runs the tools from this worktree against scratch ProdRoots
        # with real junctions and a scratch instance on free ports.
        _family(
            "dev.release_tooling",
            "A release root is materialized only from a tag, only into a release directory that did not exist, and only as a whole: its release.json is exactly the manifest v1 the production reader accepts, naming the tag's full commit and the materializer's own tree; it carries exactly the Caddy binary caddy.lock pins (archive and executable hashes verified, a mismatching cache discarded, one download), was built on the uv-managed interpreter its .python-version pins, and is sealed against writes yet still runs; its file list and venv listing recompute to the recorded tree and venv digests; every refusal happens before anything is created, and a step that fails is named and leaves no partial release behind. A release becomes current only through the activation journal: activate and switch-back re-point previous then current by remove and create, refuse before any change when the journal is unparsable, the target fails full verification (naming the first mismatching path), is a rehearsal on the default ProdRoot, lacks an instance configuration, finds services running or a lifecycle lock held, or fails the interpreter check; every tool start finishes an interrupted cut-over from the journal alone; and no tool starts a service.",
            (RELEASE_TOOLING, RELEASE_TOOLING_TESTS, RELEASE_ACTIVATION_TESTS, RELEASE_FIXTURES),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(f"{RELEASE_TOOLING_TESTS}::TestDigestsRecompute"),
                _member(f"{RELEASE_TOOLING_TESTS}::TestRefusals"),
                _member(f"{RELEASE_TOOLING_TESTS}::TestAbortCleansUp"),
                _member(f"{RELEASE_ACTIVATION_TESTS}::TestInterruptedCutover"),
                _member(f"{RELEASE_ACTIVATION_TESTS}::TestCutoverRefusals"),
                # Every other member asserts a refusal, a recompute or a
                # recovery of what these two made; tools that refused
                # everything would satisfy the refusals. These prove a release
                # is made and a cut-over happens.
                _member(
                    f"{RELEASE_TOOLING_TESTS}::TestHappyPath",
                    role=MemberRole.NON_VACUITY,
                ),
                _member(
                    f"{RELEASE_ACTIVATION_TESTS}::TestActivationCycle",
                    role=MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
            observation_scope=ObservationScope.REPO_WIDE,
        ),
    )
