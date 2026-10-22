"""Why `EC.Bootstrap` may carry `complete=True`.

`complete=True` is a promise the planner acts on: it is what lets an affected
owner contain a gate instead of falling back to GLOBAL. The rule this file
exists to satisfy is that the promise is never asserted, only proved.

The proof is a **partition in both directions**, measured rather than declared:

  * nothing owned is unmapped -- every git-tracked path under the boundary
    prefix matches a trigger of a Family the boundary blocks on;
  * nothing collected is unowned -- every pytest node id under the boundary is
    picked up by a required member of one of those Families.

Either direction alone is satisfiable by a catalog that lies. A Family could
trigger on the whole prefix while selecting one file (paths mapped, evidence
absent), or select the whole tree while triggering on one file (evidence
present, changes unmapped). Only the conjunction is completeness.

Collection is a real `--collect-only` run, not a parse: what a selector picks up
is whatever pytest says it picks up, and decorators, parametrisation and marker
inheritance are not readable from source text.
"""

from __future__ import annotations

from tests.product_reference import reference

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.quality import planned_with_additions

from gepetto_devinfra.quality.planner import documentation_only

from gepetto_devinfra.quality import (
    BOOTSTRAP_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    EdgeQuality,
    ExecutionContext,
    GateLevel,
    MemberRole,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    plan_development,
    representative_catalog,
    trigger_matches,
)
from gepetto_devinfra.quality.catalog_bootstrap import (
    BOOTSTRAP_OWNER,
    BOOTSTRAP_PREFIX,
    BOOTSTRAP_ROOT,
    CADDYFILE,
)
from gepetto_devinfra.quality.catalog_capabilities import CAPABILITY_PREFIXES

REPO_ROOT = reference().root

# The boundaries this AP must leave alone (BL-138 fence). Their repair is BL-138
# scope; pinned here so a well-meant edit to one of them fails in the AP that
# introduced the fence rather than silently later.
#
# M2 left the fence in BL-138 AP-3d (PL ruling E4): it was repaired, not edited
# around. AP-3b WO-9 closed its ownership gap, AP-3c closed the consumer losses
# the containment audit found, and AP-3d added the last five members and earned
# `complete=True` with a measured two-directional partition -- the proof is
# `test_m2_catalog.py::TestM2CompletenessPartition`. Leaving it in this dict as
# `False` would now assert the opposite of what was proved.
#: The fence is on `complete`, which is the containment claim. BL-138
#: AP-X-3-FIX (F138-08) widened E3's prefix list -- the map of what the owner is
#: named for -- while leaving `complete=False` untouched, which is exactly the
#: distinction this table exists to hold: a boundary may learn which trees it
#: owns without claiming to have proven them.
FENCED_BOUNDARIES = {
    "E3": (
        (
            "Gepetto/E3/assessment/",
            "Gepetto/E3/tests/",
            "Gepetto/Epoptis/",
            "Gepetto/persistence/",
            "tools/",
        ),
        False,
    ),
}
#: Repaired and promoted, so it is neither fenced nor a capability registration.
PROMOTED_BOUNDARIES = {
    "M2": (("Gepetto/M2/",), True),
    # BL-147 AP-2 (PL ruling 2026-09-23): left the fence by being repaired --
    # same prefix, partition proved over blocking and peer Families in
    # `test_s1_catalog.py::TestS1CompletenessPartition`.
    "S1": (("Gepetto/EC/file_service/",), True),
}
#: Carved out of E3 as complete owners. Their proof is structural rather than a
#: measured partition: a residual Family owns the whole folder
#: (`test_owner_completeness.py`).
RESIDUAL_BOUNDARIES = {
    "E3.CommsHarness": (("Gepetto/E3/comms_harness/",), True),
    "E3.DevTools": (("Gepetto/E3/devtools/",), True),
}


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


@pytest.fixture(scope="module")
def collected_nodes() -> set[str]:
    """Every node id pytest collects under the boundary, measured."""
    completed = subprocess.run(
        [str(reference().python), "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", BOOTSTRAP_ROOT],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    nodes = {
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines()
        if "::" in line and not line.startswith(" ")
    }
    assert nodes, (
        "collected no nodes under the boundary; the proof would be vacuous.\n"
        f"stdout:\n{completed.stdout[-2000:]}\nstderr:\n{completed.stderr[-2000:]}"
    )
    return nodes


def tracked_paths() -> tuple[str, ...]:
    """Git-tracked files under the boundary prefix.

    Tracked only: `.venv` lives inside the repo tree, and an untracked scratch
    file is not a surface the planner will ever see.
    """
    completed = subprocess.run(
        ["git", "ls-files", "--", BOOTSTRAP_ROOT],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=True,
    )
    return tuple(
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines()
        if line.strip()
    )


def owner_families(catalog):
    """The Families the EC.Bootstrap boundary blocks on."""
    boundary = catalog.boundary(BOOTSTRAP_OWNER)
    return tuple(catalog.family(family_id) for family_id in boundary.blocking_family_ids)


def selects(selector: str, node: str) -> bool:
    """Whether a catalog selector picks up one collected node id.

    Separator always required, so `.../tests` can never swallow `.../testsuite`.
    """
    return (
        node == selector
        or node.startswith(selector + "::")
        or node.startswith(selector + "[")
        or node.startswith(selector + "/")
    )


class TestBoundaryRegistration:
    def test_boundary_exists_and_is_declared_complete(self, catalog):
        boundary = catalog.boundary(BOOTSTRAP_OWNER)
        assert boundary is not None
        assert boundary.complete is True

    def test_boundary_owns_exactly_the_bootstrap_prefix(self, catalog):
        assert catalog.boundary(BOOTSTRAP_OWNER).path_prefixes == (BOOTSTRAP_PREFIX,)

    def test_prefix_keeps_its_trailing_slash(self):
        # owner_for_path is a plain startswith; without the slash a sibling
        # `Gepetto/EC/bootstrapper/` would be silently claimed by this owner.
        assert BOOTSTRAP_PREFIX.endswith("/")

    def test_a_sibling_directory_is_not_claimed(self, catalog):
        assert catalog.owner_for_path("Gepetto/EC/bootstrapper/thing.py") != BOOTSTRAP_OWNER

    def test_bootstrap_paths_resolve_to_the_new_owner(self, catalog):
        for path in ("plan.py", "tests/test_plan.py", "FACT_SHEET.md"):
            assert catalog.owner_for_path(f"{BOOTSTRAP_PREFIX}{path}") == BOOTSTRAP_OWNER

    def test_boundary_blocks_only_its_own_families(self, catalog):
        for family in owner_families(catalog):
            assert family.owner == BOOTSTRAP_OWNER

    def test_declared_family_ids_match_the_catalog(self, catalog):
        assert tuple(
            family.id for family in catalog.families if family.owner == BOOTSTRAP_OWNER
        ) == BOOTSTRAP_FAMILY_IDS

    def test_the_family_set_is_the_smallest_sufficient_one(self, catalog):
        """Two Families, and the second one earns its place by refusing.

        It was one until BL-138 AP-7b, recorded as a decision: splitting would
        multiply Families without changing a single test that executes. That
        argument still holds for `real_observation_contract` -- every selector it
        names is already inside the whole-tree member below, so it adds no node
        to any run. What it adds is the ability to FAIL. Its NON_VACUITY members
        select only host-guarded classes, so a host that cannot answer makes them
        report only SKIPPED and coverage refuses; the whole-tree member cannot
        express that, because one passing unit test anywhere satisfies it.
        """
        assert len(BOOTSTRAP_FAMILY_IDS) == 2

        start = catalog.family("ec_bootstrap.start_decision_core")
        assert len([m for m in start.members if m.required and m.role is MemberRole.ORACLE]) == 1

        real = catalog.family("ec_bootstrap.real_observation_contract")
        assert real.non_vacuity_required is True
        roles = [member.role for member in real.members]
        assert roles.count(MemberRole.ORACLE) == roles.count(MemberRole.NON_VACUITY) == 5

        # No node is added: the second Family re-selects what the first already runs.
        tree = "Gepetto/EC/bootstrap"
        for member in real.members:
            assert member.id.removeprefix("pytest:").startswith(f"{tree}/")


class TestCompletenessPartition:
    """The two-directional proof. Neither half alone is completeness."""

    def test_nothing_owned_is_unmapped(self, catalog):
        triggers = [
            trigger for family in owner_families(catalog) for trigger in family.triggers
        ]
        paths = tracked_paths()
        assert paths, "no tracked files under the boundary; the proof would be vacuous"
        unmapped = [
            path for path in paths
            if not documentation_only(catalog, path)
            and not any(trigger_matches(trigger, path) for trigger in triggers)
        ]
        assert unmapped == [], (
            f"{len(unmapped)} path(s) the boundary owns match no Family trigger: {unmapped}"
        )

    def test_nothing_collected_is_unowned(self, catalog, collected_nodes):
        selectors = [
            member.id.removeprefix("pytest:").replace("\\", "/")
            for family in owner_families(catalog)
            for member in family.members
            if member.required and member.provider == "pytest" and member.role is not MemberRole.WIRING
        ]
        unowned = [
            node for node in sorted(collected_nodes)
            if not any(selects(selector, node) for selector in selectors)
        ]
        assert unowned == [], (
            f"{len(unowned)} collected node(s) under the boundary are owned by no "
            f"required member: {unowned[:10]}"
        )

    def test_every_owned_selector_lies_inside_the_boundary(self, catalog):
        # The mirror of the two checks above: evidence that wanders outside the
        # prefix would make the partition true by importing foreign coverage.
        for family in owner_families(catalog):
            for member in family.members:
                path = member.id.removeprefix("pytest:").replace("\\", "/")
                if member.role is MemberRole.WIRING:
                    assert not path.startswith(BOOTSTRAP_PREFIX)
                else:
                    assert path == BOOTSTRAP_ROOT or path.startswith(BOOTSTRAP_PREFIX)

    def test_the_collected_set_is_not_trivially_small(self, collected_nodes):
        # A partition over an empty or near-empty collection proves nothing.
        # The AP-1 suite stands at 132; this guards the proof, not the count.
        assert len(collected_nodes) >= 100


class TestStructuralCompleteness:
    """`complete=True` must not decay on the next file added to the module."""

    def test_the_trigger_is_a_prefix_not_an_enumeration(self, catalog):
        """The completeness claim rests on ONE Family keeping the prefix.

        `real_observation_contract` enumerates three modules on purpose and must
        not be read as a second completeness claim -- so it is asserted to be a
        strict subset of what the prefix already covers, never an extension of
        it. A trigger there that fell outside this tree would be a boundary
        violation wearing a Family's clothes.

        BL-160 AP-3 (F160-02): the prefix Family carries exactly one exact
        trigger outside the tree, the Caddyfile whose `{$GEPETTO_*}` keys
        `tests/test_facts.py` proves against `_CADDY_ENV`. Exact, so it maps
        one file and widens neither the prefix claim nor the boundary.
        """
        start = catalog.family("ec_bootstrap.start_decision_core")
        assert start.triggers == (f"{BOOTSTRAP_ROOT}/**", CADDYFILE)
        assert not CADDYFILE.startswith(BOOTSTRAP_PREFIX) and not CADDYFILE.endswith("**")
        assert catalog.boundary(BOOTSTRAP_OWNER).path_prefixes == (BOOTSTRAP_PREFIX,)

        real = catalog.family("ec_bootstrap.real_observation_contract")
        assert real.triggers and all(
            trigger.startswith(BOOTSTRAP_PREFIX) and not trigger.endswith("/**")
            for trigger in real.triggers
        ), real.triggers

    def test_the_member_selects_the_module_root_not_just_the_test_directory(self, catalog):
        # The whole tree: a suite added in a future subpackage is then covered
        # without a catalog edit, and therefore without a CATALOG_CHANGE gate.
        # This is the member `complete=True` rests on, and exactly one Family may
        # carry it -- the enumerated one must never grow into a second.
        start = catalog.family("ec_bootstrap.start_decision_core")
        assert {
            member.id.removeprefix("pytest:") for member in start.members
            if member.role is MemberRole.ORACLE
        } == {BOOTSTRAP_ROOT}

        whole_tree = [
            (family.id, member.id)
            for family in owner_families(catalog)
            for member in family.members
            if member.id.removeprefix("pytest:") == BOOTSTRAP_ROOT
        ]
        assert len(whole_tree) == 1, whole_tree

    @pytest.mark.parametrize(
        "future_path",
        [
            f"{BOOTSTRAP_PREFIX}lock.py",
            f"{BOOTSTRAP_PREFIX}apply/spawn.py",
            f"{BOOTSTRAP_PREFIX}apply/tests/test_spawn.py",
            f"{BOOTSTRAP_PREFIX}report/render.py",
        ],
    )
    def test_a_file_added_later_is_mapped_without_a_catalog_edit(self, catalog, future_path):
        triggers = [t for family in owner_families(catalog) for t in family.triggers]
        assert any(trigger_matches(trigger, future_path) for trigger in triggers)

    def test_no_owned_family_carries_a_broadening_edge(self, catalog):
        # Only EXPLICIT / DERIVABLE_COMPLETE avoid broadening in the planner, and
        # the two Families take the two shapes for the two reasons: the prefix
        # Family derives its members from the trigger, the enumerated one states
        # them.
        for family in owner_families(catalog):
            assert family.edge_quality is not EdgeQuality.INCOMPLETE
        assert catalog.family(
            "ec_bootstrap.start_decision_core"
        ).edge_quality is EdgeQuality.DERIVABLE_COMPLETE
        assert catalog.family(
            "ec_bootstrap.real_observation_contract"
        ).edge_quality is EdgeQuality.EXPLICIT

    def test_no_conftest_is_required_under_the_boundary(self):
        # The bootstrap suite deliberately uses tests/support.py: a conftest is
        # GLOBAL_TEST_INFRA_CHANGE to the planner and would broaden every future
        # plan that touched it. The registration must not force one into being.
        conftests = [p for p in tracked_paths() if p.endswith("/conftest.py")]
        assert conftests == []

    def test_no_member_carries_undeclared_marker_exemption(self, catalog):
        # The suite is pure unit evidence. If a live/process case is ever added
        # it must be declared, or a substituting run would drop it and still
        # attest the member as passed.
        for family in owner_families(catalog):
            for member in family.members:
                assert member.deselected_markers == ()


class TestContainment:
    """M6: the reason this registration exists."""

    @staticmethod
    def _plan(catalog, paths, kind=ChangeKind.MODIFIED):
        entries = tuple(
            SnapshotEntry(
                path=path,
                area=SnapshotArea.WORKTREE,
                kind=kind,
                content_digest="sha256:" + hashlib.sha256(path.encode()).hexdigest(),
                file_mode="100644",
            )
            for path in paths
        )
        changeset = ChangeSet.create(
            base_identity="base",
            head_identity="head",
            entries=entries,
            catalog_digest=catalog.digest,
        )
        return plan_development(changeset, catalog, product_root=reference().root)

    def test_modifying_a_bootstrap_source_file_plans_bounded(self, catalog):
        # A module that reads no OS binds the prefix Family alone -- which is the
        # point of enumerating the second one rather than triggering it on `**`.
        plan = self._plan(catalog, [f"{BOOTSTRAP_PREFIX}plan.py"])
        assert plan.requested_gate is GateLevel.T1
        # BL-147 AP-4 WO-4-C: plus the consumer closure and map parity (PL R1/R3).
        assert tuple(plan.family_ids) == planned_with_additions(
            catalog, {"ec_bootstrap.start_decision_core"}, f"{BOOTSTRAP_PREFIX}plan.py",
        )
        assert plan.reasons == ()

    def test_modifying_an_os_reading_module_binds_the_observation_family_too(
        self, catalog
    ):
        plan = self._plan(catalog, [f"{BOOTSTRAP_PREFIX}probes.py"])
        assert plan.requested_gate is GateLevel.T1
        assert tuple(plan.family_ids) == planned_with_additions(
            catalog, BOOTSTRAP_FAMILY_IDS, f"{BOOTSTRAP_PREFIX}probes.py",
        )
        assert plan.reasons == ()
        bound = {
            member.member_id for batch in plan.batches for member in batch.members
        }
        assert any("TestProcessAncestryLive" in member for member in bound), (
            "the live half of the process-table seam is not bound"
        )

    def test_adding_a_new_bootstrap_module_plans_bounded(self, catalog):
        # The AP-1 case: this exact shape planned GLOBAL 58/58 before.
        plan = self._plan(catalog, [f"{BOOTSTRAP_PREFIX}lock.py"], ChangeKind.ADDED)
        assert plan.requested_gate is GateLevel.T1
        assert tuple(plan.family_ids) == planned_with_additions(
            catalog, BOOTSTRAP_FAMILY_IDS, f"{BOOTSTRAP_PREFIX}lock.py",
        )

    def test_adding_a_nested_subpackage_plans_bounded(self, catalog):
        # Nested paths, so the enumerated triggers do not match -- the prefix
        # Family alone is what keeps this bounded, which is the property
        # `complete=True` needs and the reason it must stay a prefix.
        plan = self._plan(
            catalog,
            [f"{BOOTSTRAP_PREFIX}apply/spawn.py", f"{BOOTSTRAP_PREFIX}apply/tests/test_spawn.py"],
            ChangeKind.ADDED,
        )
        assert plan.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: the ownership ratchet is selected by every
        # `test_*.py` in the changeset -- supplemental, so it adds a Family
        # without answering the mapping question the rest of this asserts.
        assert tuple(plan.family_ids) == planned_with_additions(
            catalog, {"dev.ownership_ratchet", "ec_bootstrap.start_decision_core"},
            f"{BOOTSTRAP_PREFIX}apply/spawn.py", f"{BOOTSTRAP_PREFIX}apply/tests/test_spawn.py",
        )

    def test_a_bounded_plan_selects_one_ordinary_pytest_batch(self, catalog):
        plan = self._plan(catalog, [f"{BOOTSTRAP_PREFIX}plan.py"])
        assert [batch.provider for batch in plan.batches] == ["pytest", "pytest"]
        assert {catalog.declaration(r.family_id,"member",r.member_id).world for b in plan.batches for r in b.members}=={"product-candidate","devinfra"}

    def test_no_unmapped_changed_path_reason_can_arise_under_the_boundary(self, catalog):
        for path in (f"{BOOTSTRAP_PREFIX}plan.py", f"{BOOTSTRAP_PREFIX}tests/support.py"):
            plan = self._plan(catalog, [path])
            codes = {reason.code for reason in plan.reasons}
            assert ReasonCode.UNMAPPED_CHANGED_PATH not in codes

    def test_a_structurally_named_new_file_is_contained_by_the_boundary(self, catalog):
        # Was the documented limit: a prefix trigger cannot satisfy the
        # introduced-completeness check, so a new structural file swept. BL-147
        # AP-4 WO-4-C (design §1 #9): under this complete boundary, whose prefix
        # is not itself structural, it is owner-contained instead.
        plan = self._plan(
            catalog, [f"{BOOTSTRAP_PREFIX}adapters/wt_adapter.py"], ChangeKind.ADDED
        )
        assert plan.requested_gate is GateLevel.T2
        assert {r.code for r in plan.reasons} == {ReasonCode.INCOMPLETE_EDGE}
        assert not any(batch.provider == "full_pytest" for batch in plan.batches)


class TestNeighbourBoundaryFence:
    """M4/BL-138: this AP registers one boundary and repairs none."""

    @pytest.mark.parametrize(("owner", "expected"), sorted(FENCED_BOUNDARIES.items()))
    def test_existing_boundaries_are_untouched(self, catalog, owner, expected):
        boundary = catalog.boundary(owner)
        prefixes, complete = expected
        assert boundary.path_prefixes == prefixes
        assert boundary.complete is complete

    @pytest.mark.parametrize(("owner", "expected"), sorted(PROMOTED_BOUNDARIES.items()))
    def test_a_promoted_boundary_keeps_its_prefix_and_its_promise(
        self, catalog, owner, expected
    ):
        """A boundary may leave the fence only by being repaired.

        The prefix is unchanged -- promotion is a claim about evidence, never a
        widening of what the boundary owns -- and `complete` is now True.
        """
        boundary = catalog.boundary(owner)
        prefixes, complete = expected
        assert boundary.path_prefixes == prefixes
        assert boundary.complete is complete

    def test_exactly_the_declared_boundaries_exist(self, catalog):
        # Four until BL-138 AP-3.2 WO-2, which registered Registry, Router and
        # runtime Config on the same provable footing as EC.Bootstrap. The list
        # is enumerated rather than counted so a boundary cannot appear by
        # accident and still satisfy an arithmetic check.
        assert {b.owner for b in catalog.owner_boundaries} == {
            *FENCED_BOUNDARIES, *PROMOTED_BOUNDARIES, *RESIDUAL_BOUNDARIES,
            BOOTSTRAP_OWNER, *CAPABILITY_PREFIXES, "EC.UI"
        }

    def test_every_complete_boundary_has_a_measured_partition(self, catalog):
        # `complete=True` is a promise the planner acts on, so the set of
        # boundaries making it is pinned here and each one owes the
        # two-directional partition proof: EC.Bootstrap in TestCompletenessPartition
        # below, the seven capabilities in test_capability_catalog.py, M2 --
        # promoted in BL-138 AP-3d -- in test_m2_catalog.py, and S1 -- promoted in
        # BL-147 AP-2 -- in test_s1_catalog.py.
        complete = {b.owner for b in catalog.owner_boundaries if b.complete}
        assert complete == {
            BOOTSTRAP_OWNER, *CAPABILITY_PREFIXES, *PROMOTED_BOUNDARIES,
            *RESIDUAL_BOUNDARIES, "EC.UI"
        }
        assert not complete.intersection(FENCED_BOUNDARIES)

    def test_no_prefix_authority_overlaps_any_other(self, catalog):
        # Widened from "does not overlap the bootstrap prefix" to the whole
        # matrix: with seven boundaries, `owner_for_path` picking the longest
        # match is only unambiguous while no prefix is a prefix of another.
        prefixes = [
            (boundary.owner, prefix)
            for boundary in catalog.owner_boundaries
            for prefix in boundary.path_prefixes
        ]
        for owner, prefix in prefixes:
            for other_owner, other in prefixes:
                if owner == other_owner:
                    continue
                assert not prefix.startswith(other), (owner, prefix, other_owner, other)
                assert not other.startswith(prefix), (owner, prefix, other_owner, other)
