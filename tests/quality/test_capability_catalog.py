"""Why the three capability boundaries may carry `complete=True`.

Same rule as `test_bootstrap_catalog.py`, applied to three more boundaries: the
promise is never asserted, only proved, and the proof is a **partition in both
directions**, measured rather than declared —

  * nothing owned is unmapped — every git-tracked path under the prefix matches
    a trigger of a Family the boundary blocks on;
  * nothing collected is unowned — every pytest node under the prefix is picked
    up by a required member of one of those Families.

Either half alone is satisfiable by a catalog that lies. Only the conjunction is
completeness.

This file carries one thing the bootstrap proof does not: a guard on the
cross-domain DTO oracle. `Gepetto/tests/test_dto_discipline.py` reads five Router
API modules and lives OUTSIDE every capability prefix, so the directory members
below cannot cover it. Registering `EC.Router` without
`cross.ui_endpoint_dto_discipline` would have turned "executed under GLOBAL but
unattested" into "neither executed nor attested" for every Router API change.
`TestCrossDomainOracleSurvives` is the regression test for exactly that.
"""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from functools import cache

from tests.product_reference import reference

import hashlib
import os
import re
import subprocess
import sys
from tests.catalog_fixture import replace
from pathlib import Path

import pytest

from gepetto_devinfra.quality.planner import documentation_only

from tests.quality import consumer_additions, planned_with_additions
from gepetto_devinfra.quality.planner import world_family_ids
from gepetto_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceMember,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRole,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    plan_development,
    representative_catalog,
    trigger_matches,
)
from gepetto_devinfra.quality.member_coverage import member_selector
from gepetto_devinfra.quality.worlds import pytest_provider_for
from gepetto_devinfra.quality.catalog_capabilities import (
    CAPABILITY_FAMILY_IDS,
    CAPABILITY_PREFIXES,
    CONFIG_OWNER,
    CONFIG_ROOT,
    CONTRACTS_OWNER,
    CONTRACTS_ROOT,
    DEVICE_AGENTS_OWNER,
    DEVICE_AGENTS_ROOT,
    MAINHOST_LIFECYCLE_OWNER,
    MAINHOST_LIFECYCLE_ROOT,
    MK_OWNER,
    MK_ROOT,
    PROFILES_OWNER,
    PROFILES_ROOT,
    REGISTRY_OWNER,
    REGISTRY_ROOT,
    ROUTER_OWNER,
    ROUTER_ROOT,
    WORKERBEE_OWNER,
    WORKERBEE_ROOT,
)

REPO_ROOT = reference().root

# owner -> (prefix, module root, a sibling directory that must NOT be claimed)
CAPABILITIES = {
    REGISTRY_OWNER: (CAPABILITY_PREFIXES[REGISTRY_OWNER], REGISTRY_ROOT,
                     "Gepetto/EC/registryctl/thing.py"),
    ROUTER_OWNER: (CAPABILITY_PREFIXES[ROUTER_OWNER], ROUTER_ROOT,
                   "Gepetto/EC/routerkit/thing.py"),
    CONFIG_OWNER: (CAPABILITY_PREFIXES[CONFIG_OWNER], CONFIG_ROOT,
                   "Gepetto/configuration/thing.py"),
    WORKERBEE_OWNER: (CAPABILITY_PREFIXES[WORKERBEE_OWNER], WORKERBEE_ROOT,
                      "Gepetto/EC/workerbeehive/thing.py"),
    DEVICE_AGENTS_OWNER: (CAPABILITY_PREFIXES[DEVICE_AGENTS_OWNER], DEVICE_AGENTS_ROOT,
                          "Gepetto/EC/device_agents_legacy/thing.py"),
    MK_OWNER: (CAPABILITY_PREFIXES[MK_OWNER], MK_ROOT,
               "Gepetto/MKII/thing.py"),
    CONTRACTS_OWNER: (CAPABILITY_PREFIXES[CONTRACTS_OWNER], CONTRACTS_ROOT,
                      "Gepetto/EC/contractskit/thing.py"),
    MAINHOST_LIFECYCLE_OWNER: (
        CAPABILITY_PREFIXES[MAINHOST_LIFECYCLE_OWNER], MAINHOST_LIFECYCLE_ROOT,
        "Gepetto/EC/mainhost_lifecyclekit/thing.py",
    ),
    PROFILES_OWNER: (CAPABILITY_PREFIXES[PROFILES_OWNER], PROFILES_ROOT,
                     "Gepetto/EC/profileskit/thing.py"),
}
OWNERS = sorted(CAPABILITIES)

DTO_ORACLE = "Gepetto/tests/test_dto_discipline.py"


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1",
        worktree_identity="wt",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py",
        execution_owner="EX1",
        serialized=False,
    )


@pytest.fixture(scope="module")
def catalog():
    return representative_catalog(context())


@cache
def collect(root: str) -> set[str]:
    """Every node id pytest collects under one root, measured not parsed."""
    completed = subprocess.run(
        [str(reference().python), "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", root],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    nodes = {
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines()
        if "::" in line and not line.startswith(" ")
    }
    assert nodes, (
        f"collected no nodes under {root}; the proof would be vacuous.\n"
        f"stdout:\n{completed.stdout[-2000:]}\nstderr:\n{completed.stderr[-2000:]}"
    )
    return nodes


@pytest.fixture(scope="module")
def collected() -> dict[str, set[str]]:
    return {owner: collect(CAPABILITIES[owner][1]) for owner in OWNERS}


def tracked(prefix: str) -> tuple[str, ...]:
    """Files under the prefix that a dirty-snapshot gate can see.

    Git-tracked files are the normal inventory. A new capability prefix on an
    uncommitted snapshot has none yet; falling back to the worktree is what
    lets the partition proof run against the same dirty set the planner binds.
    Untracked scratch under an already-tracked prefix is still ignored.
    """
    completed = subprocess.run(
        ["git", "ls-files", "--", prefix],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=True,
    )
    paths = tuple(
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines() if line.strip()
    )
    if paths:
        return paths
    root = REPO_ROOT / prefix
    if not root.exists():
        return ()
    found: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        found.append(path.relative_to(REPO_ROOT).as_posix())
    return tuple(sorted(found))


def owner_families(catalog, owner):
    boundary = catalog.boundary(owner)
    return tuple(catalog.family(fid) for fid in boundary.blocking_family_ids)


def oracles(catalog, owner):
    """The members the partition proof is computed from.

    BL-138 AP-3c WO-4b. `complete=True` rests on two set inclusions over the
    capability's own tree, and only a member inside that tree can contribute to
    either. Deriving them here, once, is what keeps the three proofs below from
    quietly widening when a Family gains a consumer.
    """
    return [
        member
        for family in owner_families(catalog, owner)
        for member in family.members
        if member.role is not MemberRole.WIRING
    ]


def consumers(catalog, owner):
    """The members that prove the capability still serves its callers."""
    return [
        member
        for family in owner_families(catalog, owner)
        for member in family.members
        if member.role is MemberRole.WIRING
    ]


def replace_family_members(catalog, owner, *extra):
    """A copy of the catalog with `extra` added to this owner's Family.

    Used to prove a refusal red rather than assert one. Nothing on disk moves.
    """
    target = owner_families(catalog, owner)[0].id
    return fixture_catalog(
        catalog.schema_version,
        tuple(
            replace(family, members=family.members + extra)
            if family.id == target else family
            for family in catalog.families
        ),
        catalog.provider_contexts,
        catalog.owner_boundaries,
        catalog.irrelevant_surfaces,
        catalog.machine_consumed_documents,
    )


def selects(selector: str, node: str) -> bool:
    """Whether one catalog selector picks up one collected node id."""
    return (
        node == selector
        or node.startswith(selector + "::")
        or node.startswith(selector + "[")
        or node.startswith(selector + "/")
    )


def plan_for(catalog, paths, kind=ChangeKind.MODIFIED):
    entries = tuple(
        SnapshotEntry(
            path=path, area=SnapshotArea.WORKTREE, kind=kind,
            content_digest="sha256:" + hashlib.sha256(path.encode()).hexdigest(),
            file_mode="100644",
        )
        for path in paths
    )
    return plan_development(
        ChangeSet.create(
            base_identity="base", head_identity="head",
            entries=entries, catalog_digest=catalog.digest,
        ),
        catalog,
         product_root=reference().root,
     )


class TestBoundaryRegistration:
    @pytest.mark.parametrize("owner", OWNERS)
    def test_boundary_exists_and_is_declared_complete(self, catalog, owner):
        boundary = catalog.boundary(owner)
        assert boundary is not None
        assert boundary.complete is True

    @pytest.mark.parametrize("owner", OWNERS)
    def test_boundary_owns_exactly_its_prefix(self, catalog, owner):
        assert catalog.boundary(owner).path_prefixes == (CAPABILITIES[owner][0],)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_prefix_keeps_its_trailing_slash(self, owner):
        # owner_for_path is a plain startswith; without the slash a sibling
        # `Gepetto/EC/routerkit/` would be silently claimed by this owner.
        assert CAPABILITIES[owner][0].endswith("/")

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_sibling_directory_is_not_claimed(self, catalog, owner):
        assert catalog.owner_for_path(CAPABILITIES[owner][2]) != owner

    @pytest.mark.parametrize("owner", OWNERS)
    def test_boundary_blocks_only_its_own_families(self, catalog, owner):
        for family in owner_families(catalog, owner):
            assert family.owner == owner

    def test_declared_family_ids_match_the_catalog(self, catalog):
        assert tuple(sorted(
            family.id for family in catalog.families
            if family.owner in CAPABILITIES
        )) == CAPABILITY_FAMILY_IDS

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_family_set_is_the_smallest_sufficient_one(self, catalog, owner):
        # One Family, one ORACLE member, per capability. A decision, not an
        # accident: the boundary selects its Families together, so splitting
        # would multiply Families without changing one test that executes.
        #
        # BL-138 AP-3c WO-4b: "one required member" became "one ORACLE member".
        # The partition below is computed from that member alone, so the count
        # that matters is the count of members that can contribute to it.
        # Consumers are a separate claim and are counted separately.
        families = owner_families(catalog, owner)
        assert len(families) == 1
        assert len(oracles(catalog, owner)) == 1
        assert all(member.required for member in families[0].members)


class TestCompletenessPartition:
    """The two-directional proof, per boundary. Neither half alone is enough."""

    @pytest.mark.parametrize("owner", OWNERS)
    def test_nothing_owned_is_unmapped(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        triggers = [t for f in owner_families(catalog, owner) for t in f.triggers]
        paths = tracked(prefix)
        assert paths, f"no tracked files under {prefix}; the proof would be vacuous"
        unmapped = [
            path for path in paths
            if not documentation_only(catalog, path)
            and not any(trigger_matches(trigger, path) for trigger in triggers)
        ]
        assert unmapped == [], (
            f"{len(unmapped)} path(s) {owner} owns match no Family trigger: {unmapped}"
        )

    @pytest.mark.parametrize("owner", OWNERS)
    def test_nothing_collected_is_unowned(self, catalog, owner, collected):
        # ORACLE members only (AP-3c WO-4b). A consumer lives outside the prefix
        # and can select nothing under it, so including it could only ever make
        # this proof look better than it is.
        selectors = [
            member.id.removeprefix("pytest:").replace("\\", "/")
            for member in oracles(catalog, owner)
            if member.required and member.provider == "pytest"
        ]
        unowned = [
            node for node in sorted(collected[owner])
            if not any(selects(selector, node) for selector in selectors)
        ]
        assert unowned == [], (
            f"{len(unowned)} collected node(s) under {owner} are owned by no "
            f"required member: {unowned[:10]}"
        )

    @pytest.mark.parametrize("owner", OWNERS)
    def test_every_owned_selector_lies_inside_the_boundary(self, catalog, owner):
        # The mirror of the two checks above: evidence that wandered outside the
        # prefix would make the partition true by importing foreign coverage.
        # AP-3c WO-4b narrows this to the members the partition is computed
        # from, which is what the sentence was always about.
        prefix, root, _ = CAPABILITIES[owner]
        for member in oracles(catalog, owner):
            path = member.id.removeprefix("pytest:").replace("\\", "/")
            assert path == root or path.startswith(prefix)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_every_consumer_selector_lies_outside_the_boundary(self, catalog, owner):
        """The other direction, and the reason WIRING is a separate kind.

        A consumer inside the prefix is already covered by the root ORACLE, so
        naming it again would be a duplicate claim -- and, worse, a member that
        could be mistaken for partition evidence. Outside is not a tolerance
        here, it is the definition.
        """
        prefix, root, _ = CAPABILITIES[owner]
        for member in consumers(catalog, owner):
            path = member_selector(member.id)
            assert not path.startswith(prefix) and path != root, (owner, path)
            assert member.derivation is MemberDerivation.INDEPENDENT
            assert member.required
            # BL-147 AP-1b: a caller suite under a dependency-world root runs in
            # that world; every other caller is plain pytest.
            assert (member.provider, member.id.partition(":")[0]) == pytest_provider_for(path)
            assert Path(REPO_ROOT / path.split("::", 1)[0]).exists(), path

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_consumer_inside_the_prefix_is_refused(self, catalog, owner):
        """The red proof for the rule above, run for every capability.

        Injecting a WIRING member that lives inside the prefix must fail
        `test_every_consumer_selector_lies_outside_the_boundary` -- otherwise
        that test is satisfiable by a catalog that has quietly moved partition
        evidence into the consumer set, and the split would be decoration.
        """
        prefix, root, _ = CAPABILITIES[owner]
        injected = replace_family_members(
            catalog, owner,
            EvidenceMember(
                f"pytest:{prefix}tests/test_injected.py",
                "pytest",
                MemberRole.WIRING,
                MemberDerivation.INDEPENDENT,
            ),
        )
        # The partition proofs are blind to it -- that is the point of deriving
        # them from ORACLE members.
        assert len(oracles(injected, owner)) == 1
        with pytest.raises(AssertionError):
            self.test_every_consumer_selector_lies_outside_the_boundary(
                injected, owner
            )

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_collected_set_is_not_trivially_small(self, owner, collected):
        # A partition over an empty or near-empty collection proves nothing.
        # AP-1 measured 244 / 195 / 80; this guards the proof, not the count.
        assert len(collected[owner]) >= 50


class TestStructuralCompleteness:
    """`complete=True` must not decay on the next file added to a capability."""

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_trigger_is_a_prefix_not_an_enumeration(self, catalog, owner):
        root = CAPABILITIES[owner][1]
        for family in owner_families(catalog, owner):
            assert family.triggers == (f"{root}/**",)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_member_selects_the_module_root(self, catalog, owner):
        # The anti-enumeration property, and the reason `complete=True` survives
        # the next file added to a capability: the ORACLE is the whole tree, not
        # a list that decays. AP-3c WO-4b scopes it to the ORACLE -- a consumer
        # is by definition not the module root, and pinning it here would have
        # made this test mean "the Family has exactly one member", which is
        # `test_the_family_set_is_the_smallest_sufficient_one`'s job.
        root = CAPABILITIES[owner][1]
        selectors = {
            member.id.removeprefix("pytest:") for member in oracles(catalog, owner)
        }
        assert selectors == {root}

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_file_added_later_is_mapped_without_a_catalog_edit(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        triggers = [t for f in owner_families(catalog, owner) for t in f.triggers]
        for future in (f"{prefix}later.py", f"{prefix}sub/module.py",
                       f"{prefix}sub/tests/test_module.py"):
            assert any(trigger_matches(trigger, future) for trigger in triggers)

    @pytest.mark.parametrize("owner", OWNERS)
    def test_the_family_edge_is_derivable_complete(self, catalog, owner):
        for family in owner_families(catalog, owner):
            assert family.edge_quality is EdgeQuality.DERIVABLE_COMPLETE

    @pytest.mark.parametrize("owner", OWNERS)
    def test_no_member_carries_undeclared_marker_exemption(self, catalog, owner):
        # None of the three suites has a live/process case. If one is added it
        # must be declared, or a substituting run drops it and still attests it.
        for family in owner_families(catalog, owner):
            for member in family.members:
                assert member.deselected_markers == ()


class TestContainment:
    """The reason these registrations exist."""

    @pytest.mark.parametrize("owner", OWNERS)
    def test_modifying_a_capability_source_plans_bounded(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        plan = plan_for(catalog, [f"{prefix}service.py"])
        assert plan.requested_gate is GateLevel.T1
        # BL-147 AP-4 WO-4-C: beyond the consumer closure (PL R1), capability only.
        assert set(plan.family_ids) - consumer_additions(
            catalog, f"{prefix}service.py"
        ) <= set(CAPABILITY_FAMILY_IDS)
        assert ReasonCode.UNMAPPED_CHANGED_PATH not in {r.code for r in plan.reasons}

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_bounded_plan_selects_one_ordinary_pytest_batch(self, catalog, owner):
        prefix = CAPABILITIES[owner][0]
        plan = plan_for(catalog, [f"{prefix}service.py"])
        # One ordinary batch, plus the Assessment world's when the capability
        # binds a caller suite that lives there (BL-147 AP-1b).
        world = sorted({
            member.provider for member in consumers(catalog, owner)
            if member.provider != "pytest"
        })
        # BL-147 AP-4 WO-4-C (F-B): and the Assessment world's when the module is
        # one that world executes.
        reached = ["pytest_assessment"] if world_family_ids(catalog, "assessment") & set(
            plan.family_ids
        ) else []
        assert sorted(batch.provider for batch in plan.batches) == sorted(
            ["pytest", "pytest", *sorted(set(world)|set(reached))]
        )

    @pytest.mark.parametrize("owner", OWNERS)
    def test_a_structurally_named_new_file_is_contained_by_its_owner(self, catalog, owner):
        # Was the documented limit of the prefix-trigger shape: a prefix cannot
        # satisfy the introduced-completeness check, so a new structural file
        # swept. BL-147 AP-4 WO-4-C (design §1 #9): under a complete boundary it
        # is owner-contained -- except under a prefix that is itself structural
        # (`EC/contracts`, below), which still sweeps.
        prefix = CAPABILITIES[owner][0]
        plan = plan_for(catalog, [f"{prefix}adapters/thing_adapter.py"], ChangeKind.ADDED)
        assert plan.requested_gate is GateLevel.T2
        codes = {r.code for r in plan.reasons}
        if owner == CONTRACTS_OWNER:
            assert ReasonCode.STRUCTURAL_EXPANSION in codes
        else:
            assert codes == {ReasonCode.INCOMPLETE_EDGE}
            assert not any(batch.provider == "full_pytest" for batch in plan.batches)

    def test_under_contracts_every_addition_broadens_not_only_a_named_one(self, catalog):
        # `contracts` is itself one of the planner's structural path components,
        # so for this one capability the limit above is total: no ADDED file
        # under the prefix can bind, however ordinarily it is named. Asserted
        # because it is a real difference between this boundary and the other
        # six, and the contrast below is what makes it a property of the prefix
        # rather than of the prefix-trigger shape.
        prefix = CAPABILITIES[CONTRACTS_OWNER][0]
        for added in (f"{prefix}ordinary.py", f"{prefix}domains/ordinary.py"):
            plan = plan_for(catalog, [added], ChangeKind.ADDED)
            assert plan.requested_gate is GateLevel.T2, added
            assert ReasonCode.STRUCTURAL_EXPANSION in {r.code for r in plan.reasons}
        elsewhere = plan_for(
            catalog,
            [f"{CAPABILITY_PREFIXES[REGISTRY_OWNER]}ordinary.py"],
            ChangeKind.ADDED,
        )
        assert elsewhere.requested_gate is GateLevel.T1

    def test_capabilities_are_separate_boundaries_not_one_ec_boundary(self, catalog):
        # Containing a Registry change by running the Router suite is the cost
        # this registration exists to remove.
        registry = plan_for(catalog, [f"{CAPABILITY_PREFIXES[REGISTRY_OWNER]}store.py"])
        # BL-147 AP-2 (F-2): `store.py` is one of the root modules the Assessment
        # tree imports, so it also reaches the Assessment Family by an exact
        # trigger. That is a declared cross-domain reach edge, not a second EC
        # boundary; no other capability is selected.
        # BL-147 AP-4 WO-4-C: the Assessment reach is now the consumer map's world
        # reach, and the other additions are the module's consumer closure.
        assert set(registry.family_ids) == set(planned_with_additions(
            catalog, {"ec_registry.instance_lifecycle_authority", "assessment.evaluation_pipeline"},
            f"{CAPABILITY_PREFIXES[REGISTRY_OWNER]}store.py",
        ))


class TestCrossDomainOracleSurvives:
    """BL-138: the regression these boundaries would have caused, guarded."""

    ROUTER_API = [
        "Gepetto/EC/router/api/clients.py",
        "Gepetto/EC/router/api/heavy.py",
        "Gepetto/EC/router/api/ollama.py",
        "Gepetto/EC/router/api/profiles.py",
        "Gepetto/EC/router/api/routes.py",
    ]

    def test_the_oracle_is_owned_and_triggered(self, catalog):
        family = catalog.family("cross.ui_endpoint_dto_discipline")
        selectors = {m.id.removeprefix("pytest:").split("::")[0] for m in family.members}
        assert DTO_ORACLE in selectors
        assert DTO_ORACLE in family.triggers

    @pytest.mark.parametrize("path", ROUTER_API)
    def test_a_router_api_change_still_runs_the_dto_oracle(self, catalog, path):
        plan = plan_for(catalog, [path])
        bound = {
            member.member_id.removeprefix("pytest:").split("::")[0]
            for batch in plan.batches for member in batch.members
        }
        assert DTO_ORACLE in bound, (
            f"{path} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} without the cross-domain DTO oracle"
        )

    def test_every_module_the_oracle_reads_is_a_trigger(self, catalog):
        # The trigger list IS the module list the AST hook parses. If the hook
        # grows a producer and this Family does not, editing that producer stops
        # firing the evidence that proves it.
        source = (REPO_ROOT / DTO_ORACLE).read_text(encoding="utf-8")
        read = set(re.findall(r'"(Gepetto/[A-Za-z0-9_/.\-]+\.py)"', source))
        assert len(read) >= 9, f"only found {sorted(read)}; the guard would be vacuous"
        triggers = set(catalog.family("cross.ui_endpoint_dto_discipline").triggers)
        assert read <= triggers, f"the hook reads modules nothing triggers on: {read - triggers}"

    def test_the_oracle_family_carries_a_non_vacuity_member(self, catalog):
        # UI_STABLE_ENDPOINTS is opt-in, so the oracle passes vacuously for an
        # endpoint nobody added. The table guard is what makes it non-vacuous.
        family = catalog.family("cross.ui_endpoint_dto_discipline")
        assert family.non_vacuity_required is True
        assert any(m.role.value == "non_vacuity" for m in family.members)


# --- BL-138 AP-3b: the library-surface families -------------------------------
#
# WorkerBee and MK are capabilities that are ALSO libraries. Registering them as
# bounded boundaries (WO-2) cut every cross-domain consumer off: measured, an
# edit to `workerbee/tool_schema.py` ran 733 WorkerBee nodes and 0 of its 4
# consumers, and `MK/governance/store.py` ran 428 MK nodes while seven
# production modules across S1, M2, Router and E3 went unexercised. The two
# families below (WO-3) put exactly the consumed modules back on GLOBAL. These
# classes are the regression tests for that restoration -- the same shape as
# TestCrossDomainOracleSurvives above, one per family.

WORKER_TOOL_SURFACE = "cross.worker_tool_surface"
GOVERNANCE_LIBRARY_SURFACE = "cross.governance_library_surface"
# BL-138 AP-3b wave 2: the same shape a third time. `EC.Contracts` became a
# bounded capability in WO-6 and cut three declaration modules off from every
# consumer they have -- measured 0/6, 0/14 and 0/12 with WO-6 alone in the tree.
CONTRACT_DECLARATION_SURFACE = "cross.contract_declaration_surface"
# BL-138 AP-3c WO-2: the audit found the same shape three more times. The first
# is the declaration module WO-6/WO-7 left behind; the other two are wave-1
# capability/scoped registrations that were written as leaves and are libraries.
TOOL_FAILURE_SURFACE = "cross.tool_failure_surface"
RUNTIME_CONFIG_SURFACE = "cross.runtime_config_surface"
PERSISTENCE_LIBRARY_SURFACE = "cross.persistence_library_surface"
LIBRARY_SURFACES = [
    WORKER_TOOL_SURFACE, GOVERNANCE_LIBRARY_SURFACE, CONTRACT_DECLARATION_SURFACE,
    TOOL_FAILURE_SURFACE, RUNTIME_CONFIG_SURFACE, PERSISTENCE_LIBRARY_SURFACE,
]

# The measured consumer sets: every test file outside the capability root that
# imports the module. Asserted by count so a consumer silently dropping out is a
# failure, not a quiet regression.
WORKER_CONSUMERS = {
    "Gepetto/EC/workerbee/tool_schema.py": (
        "Gepetto/EC/contracts/tests/test_adapter_parity.py",
        "Gepetto/EC/contracts/tests/test_conformance_matrix.py",
        "Gepetto/EC/contracts/tests/test_tool_catalog.py",
        "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
    ),
    "Gepetto/EC/workerbee/tool_result_projection.py": (
        "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
    ),
    "Gepetto/EC/workerbee/preflight.py": (
        "Gepetto/EC/file_service/tests/test_health_workspace_root.py",
    ),
}
GOVERNANCE_CONSUMERS = {
    "Gepetto/MK/governance/store.py": (
        "Gepetto/EC/file_service/tests/test_identity_resolver.py",
    ),
    "Gepetto/MK/governance/models.py": (
        "Gepetto/EC/router/tests/test_api_clients.py",
        "Gepetto/EC/router/tests/test_dto_factory.py",
    ),
    "Gepetto/MK/governance/reconstruction_oracle.py": (
        "Gepetto/persistence/tests/test_semantic_export_gate.py",
    ),
    "Gepetto/MK/governance/testing.py": (
        "Gepetto/EC/file_service/tests/test_bounds.py",
        "Gepetto/EC/file_service/tests/test_ops_authz.py",
        "Gepetto/M2/policy/tests/test_granular_actions.py",
        "Gepetto/persistence/tests/test_boot_semantic_emission.py",
    ),
}
CONTRACT_CONSUMERS = {
    "Gepetto/EC/contracts/__init__.py": (
        "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py",
        "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
        "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
    ),
    "Gepetto/EC/contracts/domains/__init__.py": (
        "Gepetto/EC/file_service/tests/test_bounds.py",
    ),
    "Gepetto/EC/contracts/governance_vocab.py": (
        "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_operation_router_write.py",
    ),
}
# BL-138 AP-3c WO-2. Same measurement, three more surfaces. Nine production
# modules outside `EC/contracts` import `tool_failure_contract.py`; the whole
# WorkerBee suite is downstream of it.
FAILURE_CONSUMERS = {
    "Gepetto/EC/contracts/tool_failure_contract.py": (
        "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py",
        "Gepetto/EC/workerbee/tests/test_loop_control.py",
        "Gepetto/EC/workerbee/tests/test_result_envelope.py",
        "Gepetto/EC/workerbee/tests/test_tool_decode.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_wire_renderers.py",
    ),
}
# `Gepetto/config` was registered as a leaf and is the most widely consumed
# library in the system: five foreign boundaries read it.
RUNTIME_CONFIG_CONSUMERS = {
    "Gepetto/config/env_registry.py": (
        "Gepetto/EC/bootstrap/tests/test_config_snapshot.py",
        "Gepetto/EC/bootstrap/tests/test_preflight.py",
    ),
    "Gepetto/config/errors.py": (
        "Gepetto/EC/bootstrap/tests/test_config_snapshot.py",
        "Gepetto/EC/router/tests/test_config_loader.py",
        "Gepetto/EC/router/tests/test_s2_registry.py",
        "Gepetto/EC/workerbee/tests/test_config_resolution.py",
        "Gepetto/M2/tests/test_dynamic_endpoint.py",
        "Gepetto/M2/tests/test_service_config.py",
    ),
    "Gepetto/config/loader.py": (
        "Gepetto/EC/bootstrap/tests/test_config_snapshot.py",
        "Gepetto/EC/bootstrap/tests/test_preflight.py",
    ),
    "Gepetto/config/models.py": (
        "Gepetto/EC/router/tests/test_s2_registry.py",
        "Gepetto/M2/tests/test_dynamic_endpoint.py",
    ),
}
# `Gepetto/persistence` the same, one wave later. `__init__.py` is absent from
# this map on purpose: it has no direct test importer at all, only six
# production ones, and `test_a_transitively_consumed_module_is_not_bounded`
# below is its regression test instead.
PERSISTENCE_CONSUMERS = {
    "Gepetto/persistence/baseline.py": (
        "Gepetto/EC/registry/tests/test_import_baseline.py",
        "Gepetto/MK/governance/tests/test_baseline_export.py",
        "Gepetto/MK/governance/tests/test_consistency_checks.py",
    ),
    "Gepetto/persistence/classification.py": (
        "Gepetto/EC/registry/tests/test_import_baseline.py",
        "Gepetto/MK/governance/tests/test_baseline_export.py",
        "Gepetto/MK/governance/tests/test_consistency_checks.py",
        "Gepetto/MK/governance/tests/test_reconstruction_sweep.py",
    ),
    "Gepetto/persistence/db_registry.py": (
        "Gepetto/MK/governance/tests/test_baseline_export.py",
        "Gepetto/MK/governance/tests/test_cli.py",
        "Gepetto/MK/governance/tests/test_persistence_integration.py",
        "Gepetto/MK/governance/tests/test_reconstruction_sweep.py",
        "Gepetto/MK/governance/tests/test_store.py",
    ),
    "Gepetto/persistence/identity.py": (
        "Gepetto/EC/registry/tests/test_import_baseline.py",
        "Gepetto/MK/governance/tests/test_baseline_export.py",
    ),
    "Gepetto/persistence/runner.py": (
        "Gepetto/MK/governance/tests/test_cli.py",
        "Gepetto/MK/governance/tests/test_persistence_integration.py",
        "Gepetto/MK/governance/tests/test_store.py",
    ),
    "Gepetto/persistence/seed.py": (
        "Gepetto/MK/governance/tests/test_cli.py",
        "Gepetto/MK/governance/tests/test_persistence_integration.py",
        "Gepetto/MK/governance/tests/test_store.py",
    ),
    "Gepetto/persistence/seed_validation.py": (
        "Gepetto/EC/registry/tests/test_consistency_scan.py",
        "Gepetto/MK/governance/tests/test_consistency_checks.py",
    ),
}
# The production modules outside `Gepetto/persistence` that import its
# package surface. They are why `__init__.py` is a trigger although no test
# names it: this is exactly the reach a bounded plan cannot see. BL-157 AP-1
# added the Assessment store, the seventh and the first in another uv world.
PERSISTENCE_PACKAGE_IMPORTERS = (
    "Gepetto/E3/assessment/assessment_db.py",
    "Gepetto/EC/registry/cli.py",
    "Gepetto/M2/flow/stores/sqlite_pending_store.py",
    "Gepetto/M2/flow/stores/sqlite_result_store.py",
    "Gepetto/MK/governance/store.py",
    "Gepetto/MK/governance/testing.py",
    "Gepetto/MK/governance/tooling.py",
)

# The one contracts module no code outside the package imports. It is what makes
# the trade a trade: the three modules above go back on the full run, and the
# other seventeen files of the package stay bounded.
CONTRACT_INTERNAL = "Gepetto/EC/contracts/facet_model.py"
# The same, for the two libraries AP-3c WO-2 added. `config/__init__.py` is in
# BOUNDED_INTERNALS below because its Family is a capability one; persistence is
# E3-owned and directory-scoped, so it gets its own assertion.
PERSISTENCE_INTERNAL = "Gepetto/persistence/snapshot.py"

# Internals: no consumer outside the root, so they must STAY bounded. Without
# these the families could be "fixed" by triggering on the whole capability,
# which would give back the GLOBAL cost the boundaries exist to remove.
BOUNDED_INTERNALS = {
    "Gepetto/EC/workerbee/worker_loop.py": "EC.WorkerBee",
    "Gepetto/MK/governance/approvals.py": "MK",
    "Gepetto/config/__init__.py": "Gepetto.Config",
}


def executed_nodes(catalog, path):
    """Node ids a plan for one changed path actually runs."""
    plan = plan_for(catalog, [path])
    if any(batch.provider == "full_pytest" for batch in plan.batches):
        return collect("Gepetto"), plan
    selectors = [
        member.member_id.removeprefix("pytest:").removeprefix("pytest-elevated:")
        for batch in plan.batches for member in batch.members
    ]
    universe = collect("Gepetto")
    return (
        {node for node in universe for sel in selectors if selects(sel, node)},
        plan,
    )


class TestLibrarySurfaceFamilies:
    @pytest.mark.parametrize("family_id", LIBRARY_SURFACES)
    def test_the_family_is_not_owned_by_the_capability_it_covers(self, catalog, family_id):
        """Load-bearing: an owner of `MK`/`EC.WorkerBee` would join that
        boundary's blocking set, and its evidence deliberately lives OUTSIDE the
        prefix — which `test_every_owned_selector_lies_inside_the_boundary`
        refuses. Same shape as `cross.failure_vocabulary`."""
        family = catalog.family(family_id)
        assert family.owner in {"S1", "M2"}
        assert family.owner not in CAPABILITIES
        for owner in CAPABILITIES:
            assert family_id not in catalog.boundary(owner).blocking_family_ids

    @pytest.mark.parametrize("family_id", LIBRARY_SURFACES)
    def test_the_family_fails_closed(self, catalog, family_id):
        """`INCOMPLETE` + `GLOBAL` is what puts the consumed API back on the full
        run. A promotion here would silently re-bound it."""
        family = catalog.family(family_id)
        assert family.edge_quality is EdgeQuality.INCOMPLETE
        assert family.fallback == "GLOBAL"


class TestConsumedApiRestoresItsConsumers:
    """WO-2 cut these off and WO-3 put them back; WO-6 and WO-7 are the same
    pair one wave later, for the contracts declaration surface. Asserted by
    count, so a consumer silently dropping out is a failure and not a quiet
    regression."""

    @pytest.mark.parametrize("module", sorted(WORKER_CONSUMERS))
    def test_a_worker_surface_change_runs_every_consumer(self, catalog, module):
        expected = WORKER_CONSUMERS[module]
        assert module in catalog.family(WORKER_TOOL_SURFACE).triggers
        executed, plan = executed_nodes(catalog, module)
        missing = [
            consumer for consumer in expected
            if not any(node.startswith(consumer + "::") for node in executed)
        ]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(GOVERNANCE_CONSUMERS))
    def test_a_governance_surface_change_runs_every_consumer(self, catalog, module):
        expected = GOVERNANCE_CONSUMERS[module]
        assert module in catalog.family(GOVERNANCE_LIBRARY_SURFACE).triggers
        executed, plan = executed_nodes(catalog, module)
        missing = [
            consumer for consumer in expected
            if not any(node.startswith(consumer + "::") for node in executed)
        ]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(CONTRACT_CONSUMERS))
    def test_a_declaration_surface_change_runs_every_consumer(self, catalog, module):
        expected = CONTRACT_CONSUMERS[module]
        assert module in catalog.family(CONTRACT_DECLARATION_SURFACE).triggers
        executed, plan = executed_nodes(catalog, module)
        missing = [
            consumer for consumer in expected
            if not any(node.startswith(consumer + "::") for node in executed)
        ]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(FAILURE_CONSUMERS))
    def test_a_failure_surface_change_runs_every_consumer(self, catalog, module):
        expected = FAILURE_CONSUMERS[module]
        assert module in catalog.family(TOOL_FAILURE_SURFACE).triggers
        executed, plan = executed_nodes(catalog, module)
        missing = [
            consumer for consumer in expected
            if not any(node.startswith(consumer + "::") for node in executed)
        ]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(RUNTIME_CONFIG_CONSUMERS))
    def test_a_runtime_config_change_runs_every_consumer(self, catalog, module):
        expected = RUNTIME_CONFIG_CONSUMERS[module]
        assert module in catalog.family(RUNTIME_CONFIG_SURFACE).triggers
        executed, plan = executed_nodes(catalog, module)
        missing = [
            consumer for consumer in expected
            if not any(node.startswith(consumer + "::") for node in executed)
        ]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(PERSISTENCE_CONSUMERS))
    def test_a_persistence_surface_change_runs_every_consumer(self, catalog, module):
        expected = PERSISTENCE_CONSUMERS[module]
        assert module in catalog.family(PERSISTENCE_LIBRARY_SURFACE).triggers
        executed, plan = executed_nodes(catalog, module)
        missing = [
            consumer for consumer in expected
            if not any(node.startswith(consumer + "::") for node in executed)
        ]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    def test_a_transitively_consumed_module_is_not_bounded(self, catalog):
        """`persistence/__init__.py` has no direct test importer at all.

        Its consumers are one production hop away -- the six modules below --
        which is precisely the reach a bounded plan cannot see and the reason it
        is a trigger of the library surface rather than a member list. Measured
        on `fd1739a0`: bounded, it ran 5 of its 36 transitive consumers.
        """
        module = "Gepetto/persistence/__init__.py"
        assert module in catalog.family(PERSISTENCE_LIBRARY_SURFACE).triggers
        for importer in PERSISTENCE_PACKAGE_IMPORTERS:
            source = (reference().root / importer).read_text(encoding="utf-8")
            assert re.search(r"^\s*from\s+Gepetto\.persistence\b|"
                             r"^\s*import\s+Gepetto\.persistence\b",
                             source, re.MULTILINE), importer
        plan = plan_for(catalog, [module])
        assert plan.requested_gate is GateLevel.T2
        # BL-147 AP-4 WO-4-C: still never bounded by its own Family -- now
        # resolved by its consumer closure instead of GLOBAL, and every one of
        # the six production importers is run by a Family the plan selects.
        assert not any(batch.provider == "full_pytest" for batch in plan.batches)
        assert {r.code for r in plan.reasons} == {ReasonCode.INCOMPLETE_EDGE}
        for importer in PERSISTENCE_PACKAGE_IMPORTERS:
            assert any(
                trigger_matches(trigger, importer) and not trigger.startswith("**/")
                for family_id in plan.family_ids
                for trigger in catalog.family(family_id).triggers
            ), importer

    def test_an_internal_persistence_module_stays_bounded(self, catalog):
        """The other half of the trade for the persistence library surface.

        `snapshot.py` is one of the seven modules kept out of the library surface,
        so it must not be dragged onto the full run. Its one outside importer
        since BL-157 AP-1, `E3/assessment/assessment_db.py`, is reached by
        consumer closure (`planned_with_additions`). Its Family is
        E3-owned and directory-scoped rather than a capability one, which is why
        it is asserted here instead of through `BOUNDED_INTERNALS`.
        """
        plan = plan_for(catalog, [PERSISTENCE_INTERNAL])
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"persistence.managed_database_lifecycle"}, PERSISTENCE_INTERNAL,
        )
        assert PERSISTENCE_LIBRARY_SURFACE not in plan.family_ids
        assert {batch.provider for batch in plan.batches} <= {"pytest", "pytest_assessment"}

    def test_an_internal_contracts_module_stays_bounded(self, catalog):
        """The other half of the trade, spelled out for this capability.

        `facet_model.py` is the one module of the package nothing outside it
        imports, so it must not be dragged onto the full run by the declaration
        surface. It is not asserted through `BOUNDED_INTERNALS` because it is
        also a trigger of `cross.action_parameter_parity`: the property here is
        that every Family it selects is a bounded one, not that only capability
        Families are.
        """
        plan = plan_for(catalog, [CONTRACT_INTERNAL])
        assert plan.requested_gate is GateLevel.T1
        assert "ec_contracts.declaration_authority" in plan.family_ids
        assert not any(batch.provider == "full_pytest" for batch in plan.batches)
        # BL-147 AP-4 WO-4-C: a surface Family may join only as the closure of
        # an importer (PL R1), never by the module's own declaration.
        declared = set(plan.family_ids) - consumer_additions(catalog, CONTRACT_INTERNAL)
        assert CONTRACT_DECLARATION_SURFACE not in declared
        # AP-3c WO-2: and not the failure surface either, which triggers on one
        # further module of this package.
        assert TOOL_FAILURE_SURFACE not in declared
        assert {batch.provider for batch in plan.batches} <= {"pytest", "pytest_assessment"}
        for family_id in declared:
            assert catalog.family(family_id).edge_quality in (
                EdgeQuality.EXPLICIT, EdgeQuality.DERIVABLE_COMPLETE,
            )

    @pytest.mark.parametrize("module", sorted(BOUNDED_INTERNALS))
    def test_an_internal_module_stays_bounded(self, catalog, module):
        """The other half of the trade: restoring consumers must not give back
        the GLOBAL cost for modules nothing outside the root consumes."""
        plan = plan_for(catalog, [module])
        assert plan.requested_gate is GateLevel.T1
        assert set(plan.family_ids) - consumer_additions(catalog, module) <= set(
            CAPABILITY_FAMILY_IDS
        )
