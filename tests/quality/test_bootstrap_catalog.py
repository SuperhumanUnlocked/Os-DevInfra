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
import sys
from pathlib import Path

import pytest

from tests.quality import planned_with_additions


from gepetto_devinfra.quality import (
    BOOTSTRAP_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ExecutionContext,
    GateLevel,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    plan_development,
)
from gepetto_devinfra.quality.catalog_bootstrap import (
    BOOTSTRAP_OWNER,
    BOOTSTRAP_PREFIX,
)
from tests.catalog_support import offline_catalog, slot_runs

REPO_ROOT = reference().root

# The boundaries this AP must leave alone (BL-138 fence). Their repair is BL-138
# scope; pinned here so a well-meant edit to one of them fails in the AP that
# introduced the fence rather than silently later.
#
# M2 left the fence in BL-138 AP-3d (PL ruling E4): it was repaired, not edited
# around. AP-3b WO-9 closed its ownership gap, AP-3c closed the consumer losses
# the containment audit found, and AP-3d added the last five members and earned
# `complete=True` with a measured two-directional partition -- the proof was
# `test_m2_catalog.py::TestM2CompletenessPartition` (retired at BL-182 WO-11-B).
# Leaving it in this dict as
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
    return offline_catalog(context())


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

    def test_a_sibling_directory_is_not_claimed(self, catalog):
        assert catalog.owner_for_path("Gepetto/EC/bootstrapper/thing.py") != BOOTSTRAP_OWNER

    def test_bootstrap_paths_resolve_to_the_new_owner(self, catalog):
        for path in ("plan.py", "tests/test_plan.py", "FACT_SHEET.md"):
            assert catalog.owner_for_path(f"{BOOTSTRAP_PREFIX}{path}") == BOOTSTRAP_OWNER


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
        # BL-182 WO-4-C: the live half of the process-table seam is its slot, not a class name.
        assert slot_runs(
            catalog, plan, "ec_bootstrap.real_observation_contract",
            "ec_bootstrap.real_observation_contract.non_vacuity.parent_chain",
        ), "the live half of the process-table seam is not bound"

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
            catalog, {"ec_bootstrap.start_decision_core"},
            f"{BOOTSTRAP_PREFIX}apply/spawn.py", f"{BOOTSTRAP_PREFIX}apply/tests/test_spawn.py",
        )

    def test_a_bounded_plan_selects_one_ordinary_pytest_batch(self, catalog):
        plan = self._plan(catalog, [f"{BOOTSTRAP_PREFIX}plan.py"])
        assert [batch.provider for batch in plan.batches] == ["pytest"]
        # BL-163 AP-5: product evidence only; no DevInfra self-check rides along.
        assert {catalog.declaration(r.family_id,"member",r.member_id).world for b in plan.batches for r in b.members}=={"product-candidate"}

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
