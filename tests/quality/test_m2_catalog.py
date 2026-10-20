"""Adversarial proofs for the frozen M² evidence catalog."""

from __future__ import annotations
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from functools import cache
from tests.product_reference import reference

import os
import subprocess
import sys
from tests.catalog_fixture import replace
from pathlib import Path

import pytest

from gepetto_devinfra.quality.planner import documentation_only

from gepetto_devinfra.quality import (
    EvidenceCategory,
    M2_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCatalog,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRole,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    representative_catalog,
    serialize,
    trigger_matches,
)
from gepetto_devinfra.quality.member_coverage import member_selector, selector_matches_nodeid
from gepetto_devinfra.quality.planner import domain_family_ids
from tests.quality import (
    assert_boundary_shape,
    assert_catalog_owners,
    assert_global_substitution_shape,
    owner_family_ids,
    planned_with_additions,
)

#: BL-147 AP-4 WO-4-C (F-B): a module the Assessment world executes adds that
#: world's batch; nothing else may join a bounded plan.
BOUNDED_PROVIDERS = {"pytest", "pytest_assessment"}

REPO_ROOT = reference().root
M2_PREFIX = "Gepetto/M2/"
M2_ROOT = "Gepetto/M2"

EXPECTED_M2_IDS = (
    "m2.action_vocabulary",
    "m2.routing",
    "m2.batch_preflight",
    "m2.poll_projection",
    "m2.confirmation_lifecycle",
    "m2.result_wire_contracts",
    "m2.sessions",
    "m2.displaced_s1_evidence",
    "m2.governance_bundle",
    "m2.s2_forwarding",
    "m2.s5_forwarding",
    "m2.component_journey",
    "m2.caller_gate",
    "m2.correlation",
    "m2.result_capture",
    "m2.execute_dto",
    "m2.profile_dto",
    "m2.config_dynamic_endpoint",
    "m2.discovery",
    "m2.thin_boundary_sentinel",
    "m2.result_store_durability",
    "m2.validation_outcome",
    "m2.worker_policy_actions",
    "m2.instance_selection",
    "m2.package_surface",
    "m2.capability_gate",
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
        area=SnapshotArea.WORKTREE,
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:m2",
        head_identity="head:m2",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


# --- BL-138 AP-3c WO-3: the consumer members -------------------------------
#
# The audit measured every bounded Family against import analysis: a Family that
# claims DERIVABLE_COMPLETE or EXPLICIT over a module its callers import, while
# its members name only its own suite, plans T1 and leaves those callers
# unexercised. These are the M2 instances. Pinned as an exact map so a member
# silently leaving is a failure and not a quiet regression, the same shape
# `test_capability_catalog.py` uses for the library surfaces.
WIRING_MEMBERS = {
    "m2.action_vocabulary": (
        "Gepetto/EC/contracts/tests/test_capability_manifest.py",
    ),
    "m2.result_wire_contracts": (
        "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
        "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
        "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py",
        "Gepetto/EC/file_service/tests/test_mcp_delete.py",
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
        "Gepetto/M2/flow/tests/test_operation_router_poll.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_surface_projection.py",
        "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
    ),
    # AP-3c closed the direct half; AP-3d added the two that close the
    # transitive half for the boundary promotion.
    "m2.sessions": (
        "Gepetto/EC/file_service/tests/test_persistence_bootstrap.py",
        "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
        "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
    ),
    # BL-138 AP-3d: both reach the router through S1 access_service.py.
    "m2.routing": (
        "Gepetto/EC/file_service/tests/test_health_workspace_root.py",
        "Gepetto/EC/file_service/tests/test_mcp_writes.py",
    ),
    "m2.poll_projection": (
        "Gepetto/EC/file_service/tests/test_mcp_writes.py",
    ),
    "m2.governance_bundle": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",
        "Gepetto/M2/tests/test_profiles_api.py",
    ),
    "m2.correlation": (
        "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
    ),
    "m2.execute_dto": (
        "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
        "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
    ),
    # The first entry predates AP-3c (WO-9); the other four are the repair.
    "m2.result_store_durability": (
        "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
        "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
        "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
    ),
    # The first two predate AP-3c (WO-9); the third is the repair.
    "m2.worker_policy_actions": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
        "Gepetto/M2/tests/test_governance_bundle.py",
    ),
    # These two predate AP-3c entirely (WO-9) and are listed so the map is the
    # whole wiring surface of `catalog_m2.py`, not just this AP's additions.
    "m2.component_journey": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
    ),
    # `m2.config_dynamic_endpoint` used to sit here with
    # `Gepetto/EC/bootstrap/tests/test_ports.py`. BL-138 AP-X-3-FIX (F138-10)
    # removed it: that module imports nothing from `Gepetto.M2`, so it was never
    # a consumer, and naming it also made it a trigger of an INCOMPLETE Family.
    # See `TestPortsIsNoLongerAnM2Surface` below for the cost that bought.
}

# Transitive callers require evidence even when they share M2 ownership.
for _family_id, _selectors in {'m2.action_vocabulary': ('Gepetto/M2/policy/tests/test_granular_actions.py',
                          'Gepetto/M2/flow/tests/test_operation_router_read.py'),
 'm2.confirmation_lifecycle': ('Gepetto/EC/file_service/tests/test_workspace_root_per_client.py::TestApplyWorkspaceRootChangeIdempotent',
                               'Gepetto/M2/flow/tests/test_operation_router_write.py'),
 'm2.result_wire_contracts': ('Gepetto/M2/flow/tests/test_confirmation_hub.py',
                              'Gepetto/M2/flow/tests/test_validation_outcome.py'),
 'm2.validation_outcome': ('Gepetto/M2/flow/tests/test_confirmation_hub.py',)}.items():
    WIRING_MEMBERS[_family_id] = WIRING_MEMBERS.get(_family_id, ()) + _selectors

# The measured direct consumer set of every module the repair touches: each test
# file that imports the module. Asserted by name, so a consumer dropping out of
# a bounded plan fails here.
CONSUMED_MODULES = {
    "Gepetto/M2/flow/routed_results.py": (
        "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
        "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
        "Gepetto/M2/flow/tests/test_wire_renderers.py",
    ),
    "Gepetto/M2/flow/operation_result.py": (
        "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py",
        "Gepetto/EC/file_service/tests/test_mcp_delete.py",
        "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
        "Gepetto/M2/flow/tests/test_operation_result.py",
        "Gepetto/M2/flow/tests/test_operation_router_poll.py",
    ),
    "Gepetto/M2/flow/wire_renderers.py": (
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_wire_renderers.py",
    ),
    "Gepetto/M2/flow/wire_result.py": (
        "Gepetto/M2/flow/tests/test_surface_projection.py",
        "Gepetto/M2/flow/tests/test_wire_result.py",
    ),
    "Gepetto/M2/flow/action_registry.py": (
        "Gepetto/EC/contracts/tests/test_capability_manifest.py",
        "Gepetto/M2/flow/tests/test_action_registry.py",
    ),
    "Gepetto/M2/dtos/ui/execute.py": (
        "Gepetto/M2/tests/test_bl064_execute_contract.py",
        "Gepetto/M2/tests/test_bl103_ap1_correlation_body.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
        "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
    ),
    "Gepetto/M2/correlation_contract.py": (
        "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
        "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
    ),
    "Gepetto/M2/flow/stores/sqlite_result_store.py": (
        "Gepetto/M2/flow/stores/tests/test_sqlite_result_store.py",
        "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
        "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
        "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
        "Gepetto/M2/tests/test_bl063_lock_contracts.py",
        "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
        "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
    ),
    "Gepetto/M2/flow/stores/pending_store.py": (
        "Gepetto/M2/flow/stores/tests/test_pending_retention.py",
        "Gepetto/M2/flow/stores/tests/test_sqlite_pending_store.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
    ),
    "Gepetto/M2/policy/governance_bundle.py": (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",
        "Gepetto/M2/tests/test_bl077_ap3_bundle_contract.py",
        "Gepetto/M2/tests/test_governance_bundle.py",
        "Gepetto/M2/tests/test_profiles_api.py",
    ),
    "Gepetto/M2/policy/worker_policy.py": (
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/M2/tests/test_governance_bundle.py",
    ),
}

# Direct coverage alone cannot prove these transitive consumers.
TRANSITIVELY_CONSUMED = {
    "Gepetto/M2/flow/confirmation_hub.py": "m2.confirmation_lifecycle",
    "Gepetto/M2/flow/validation_outcome.py": "m2.validation_outcome",
}


def bound_selectors(catalog: EvidenceCatalog, plan) -> set[str]:
    """The evidence selectors a plan actually binds."""
    return {
        reference.member_id.removeprefix("pytest:").removeprefix("pytest-elevated:")
        for batch in plan.batches for reference in batch.members
    }


def runs(selectors: set[str], consumer: str) -> bool:
    """Does some bound selector execute this consumer file?

    File, `file::Class` and directory selectors are the three shapes M2 members
    use, so path containment decides it. The measured proof over real
    `--collect-only` node ids lives in
    `test_capability_catalog.py::TestConsumedApiRestoresItsConsumers`; this is
    the cheap pin that keeps `test_m2_catalog.py` a pure planning test.
    """
    return any(
        selector.split("::", 1)[0] == consumer or consumer.startswith(selector + "/")
        for selector in selectors
    )


def incomplete_m2_boundary(catalog: EvidenceCatalog) -> EvidenceCatalog:
    """The catalog as it stood before BL-138 AP-3d promoted the boundary.

    Several proofs below are about what an INCOMPLETE boundary does -- that a
    path it owns falls closed to GLOBAL rather than being contained. Promotion
    does not retire those proofs, it moves their subject: they now demonstrate
    the difference the promotion makes, which is the point of having made it.
    """
    return fixture_catalog(
        catalog.schema_version,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=False) if boundary.owner == "M2" else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
        catalog.machine_consumed_documents,
    )


class TestM2Families:
    def test_exact_frozen_family_set_and_semantic_owners(self, catalog):
        # Twenty until BL-138 AP-3b WO-9 closed the ownership gap with four
        # more: 119 of M2's 634 collected nodes were claimed by no required
        # member. Gap closure only -- the boundary is still `complete=False`.
        assert M2_FAMILY_IDS == EXPECTED_M2_IDS
        # Twenty-five since BL-138 AP-3d: `m2.package_surface` closes the mapping
        # half of the boundary promotion. Twenty-six since BL-165 AP-3 WO-3-D1:
        # `m2.capability_gate`.
        assert len(M2_FAMILY_IDS) == len(set(M2_FAMILY_IDS)) == 26
        assert all(catalog.family(family_id).owner == "M2" for family_id in M2_FAMILY_IDS)
        assert_catalog_owners(catalog)

    def test_every_required_member_resolves_to_existing_evidence(self, catalog):
        for family_id in M2_FAMILY_IDS:
            family = catalog.family(family_id)
            assert family.property
            assert family.triggers
            required = tuple(member for member in family.members if member.required)
            assert required
            for member in required:
                assert member.provider == "pytest"
                selector = member.id.removeprefix("pytest:")
                evidence_path = selector.split("::", 1)[0]
                # File, directory, or `<file>::<test>` node id -- the same three
                # shapes `test_devinfra_catalog.py` accepts for the scoped
                # Families. `is_file` until BL-138 AP-3b WO-9, when
                # `m2.result_store_durability` took the whole
                # `flow/stores/tests` directory as one member so a store test
                # added later is covered without a catalog edit.
                assert (reference().root / evidence_path).exists(), (family.id, member.id)

    def test_displaced_s1_evidence_retains_m2_ownership(self, catalog):
        family = catalog.family("m2.displaced_s1_evidence")
        assert family.owner == "M2"
        assert any("Gepetto/EC/file_service/" in trigger for trigger in family.triggers)
        assert all(
            "Gepetto/EC/file_service/" in member.id
            for member in family.members if member.required
        )

    def test_m2_boundary_is_complete_and_contains_every_m2_owned_family(self, catalog):
        """BL-138 AP-3d, PL ruling E4: the first non-bootstrap, non-capability
        boundary to earn `complete=True`. The prefix is unchanged -- promotion is
        a claim about evidence, never a widening of what the boundary owns."""
        boundary = catalog.boundary("M2")
        assert boundary is not None
        assert boundary.complete is True
        assert boundary.path_prefixes == ("Gepetto/M2/",)
        assert boundary.blocking_family_ids == tuple(sorted(
            family.id for family in catalog.families if family.owner == "M2"
        ))
        assert set(M2_FAMILY_IDS).issubset(boundary.blocking_family_ids)
        assert boundary.peer_family_ids == ()


class TestM2CompletenessPartition:
    """Why the M2 boundary may carry `complete=True` (BL-138 AP-3d, PL E4).

    Same rule as `test_bootstrap_catalog.py` and `test_capability_catalog.py`:
    the promise is never asserted, only proved, and the proof is a **partition in
    both directions**, measured rather than declared --

      * nothing owned is unmapped -- every git-tracked path under the prefix
        matches a trigger of a Family the boundary blocks on;
      * nothing collected is unowned -- every pytest node under the prefix is
        picked up by a required member of one of those Families.

    Either half alone is satisfiable by a catalog that lies. Only the conjunction
    is completeness.

    M2 differs from every other complete boundary in one way that matters here.
    The others carry a single `<root>/**` trigger, so their mapped half holds by
    construction and cannot decay. **M2 is thirty-four Families over enumerated
    triggers, so its mapped half is an enumeration and every new file under
    `Gepetto/M2/` reopens this proof.** A red `test_nothing_owned_is_unmapped`
    after adding an M2 file means *map it* -- name it in the Family whose
    property it belongs to, or in `m2.package_surface` if it is a package
    surface. That is the design working, not a defect in it.
    """

    @staticmethod
    def _blocking(catalog):
        boundary = catalog.boundary("M2")
        return tuple(catalog.family(fid) for fid in boundary.blocking_family_ids)

    @staticmethod
    def _tracked():
        completed = subprocess.run(
            ["git", "ls-files", "--", M2_PREFIX],
            cwd=str(REPO_ROOT), capture_output=True, text=True, check=True,
        )
        return tuple(
            line.strip().replace("\\", "/")
            for line in completed.stdout.splitlines() if line.strip()
        )

    @staticmethod
    @cache
    def _collected():
        """Every node id pytest collects under the prefix, measured not parsed."""
        completed = subprocess.run(
            [str(reference().python), "-m", "pytest", "--collect-only", "-q",
             "-p", "no:cacheprovider", M2_ROOT],
            cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
            env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
        )
        nodes = {
            line.strip().replace("\\", "/")
            for line in completed.stdout.splitlines()
            if "::" in line and not line.startswith(" ")
        }
        assert nodes, (
            "collected no nodes under " + M2_ROOT + "; the proof would be vacuous."
            "\nstdout:\n" + completed.stdout[-2000:]
        )
        return nodes

    def test_the_boundary_claims_completeness(self, catalog):
        assert catalog.boundary("M2").complete is True

    def test_nothing_owned_is_unmapped(self, catalog):
        triggers = [t for f in self._blocking(catalog) for t in f.triggers]
        paths = self._tracked()
        assert paths, "no tracked files under the prefix; the proof would be vacuous"
        unmapped = [
            path for path in paths
            if not documentation_only(catalog, path)
            and not any(trigger_matches(trigger, path) for trigger in triggers)
            # The planner handles conftest separately: a complete path-shaped
            # member set, or GLOBAL on ambiguity, without relying on triggers.
            and not path.endswith("/conftest.py")
        ]
        assert unmapped == [], (
            str(len(unmapped)) + " path(s) M2 owns match no Family trigger. Map "
            "each one -- name it in the Family whose property it belongs to, or "
            "in `m2.package_surface` if it is a package surface:\n"
            + "\n".join("  " + path for path in unmapped)
        )

    def test_nothing_collected_is_unowned(self, catalog):
        selectors = [
            member_selector(member.id)
            for family in self._blocking(catalog)
            for member in family.members
            if member.required and member.provider == "pytest"
        ]
        nodes = sorted(self._collected())
        unowned = [
            node for node in nodes
            if not any(selector_matches_nodeid(s, node) for s in selectors)
        ]
        assert unowned == [], (
            str(len(unowned)) + " collected node(s) under M2 are owned by no "
            "required member: " + str(unowned[:10])
        )

    def test_the_partition_is_not_propped_up_by_foreign_coverage(self, catalog):
        """The mirror of the two checks above.

        M2 Families deliberately bind evidence outside `Gepetto/M2/` --
        `m2.displaced_s1_evidence` is built on it, and every WIRING member is
        outside by construction. None of it can contribute to the collected half:
        a selector rooted elsewhere cannot pick up a node under this prefix. That
        is asserted rather than assumed, because it is what stops the partition
        being satisfiable by importing foreign coverage.
        """
        outside = [
            member_selector(member.id)
            for family in self._blocking(catalog)
            for member in family.members
            if member.required and member.provider == "pytest"
            and not (member_selector(member.id) == M2_ROOT
                     or member_selector(member.id).startswith(M2_PREFIX))
        ]
        assert outside, "no outside evidence at all would make this vacuous"
        nodes = self._collected()
        claimed = [
            (s, n) for s in outside for n in nodes if selector_matches_nodeid(s, n)
        ]
        assert claimed == [], claimed[:5]

    def test_the_collected_set_is_not_trivially_small(self):
        # A partition over an empty or near-empty collection proves nothing.
        # AP-3b WO-9 measured 634; this guards the proof, not the count.
        assert len(self._collected()) >= 400


class TestM2ConsumerMembers:
    """BL-138 AP-3c WO-3. What a bounded M2 plan owes the callers of the module
    it bounds."""

    def test_the_wiring_surface_is_exactly_the_measured_consumer_set(self, catalog):
        actual = {
            family.id: tuple(sorted(
                member.id.removeprefix("pytest:")
                for member in family.members
                if member.role is MemberRole.WIRING
            ))
            for family in catalog.families
            if family.id in M2_FAMILY_IDS
            and any(member.role is MemberRole.WIRING for member in family.members)
        }
        assert actual == {
            family_id: tuple(sorted(selectors))
            for family_id, selectors in WIRING_MEMBERS.items()
        }

    def test_a_consumer_member_is_wiring_and_independent_never_an_oracle(self, catalog):
        """A suite that consumes an M2 module proves the module still serves its
        caller. Calling it an ORACLE of the M2 property would overstate what it
        checks -- the rule `_m2_family` is built around."""
        for family_id, selectors in WIRING_MEMBERS.items():
            family = catalog.family(family_id)
            for selector in selectors:
                member = next(
                    m for m in family.members if m.id == f"pytest:{selector}"
                )
                assert member.role is MemberRole.WIRING, (family_id, selector)
                assert member.derivation is MemberDerivation.INDEPENDENT
                assert member.required
                assert member.deselected_markers == ()
                assert (reference().root / selector.split("::", 1)[0]).exists(), selector

    @pytest.mark.parametrize("module", sorted(CONSUMED_MODULES))
    def test_a_bounded_module_runs_every_direct_consumer(self, catalog, module):
        """The finding, inverted. Measured on `fd1739a0`, before the repair:
        `routed_results.py` T1 96n ran 1 of 5, `dtos/ui/execute.py` T1 15n ran 1
        of 4, `policy/governance_bundle.py` T1 42n ran 2 of 5."""
        plan = plan_development(changeset(catalog, entry(module)), catalog, product_root=reference().root)
        selectors = bound_selectors(catalog, plan)
        missing = [c for c in CONSUMED_MODULES[module] if not runs(selectors, c)]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(CONSUMED_MODULES))
    def test_the_repair_kept_the_plan_bounded(self, catalog, module):
        """The other half of the trade, and why these are members rather than a
        library-surface Family in `catalog_shared.py`: restoring the consumers
        must not hand back the GLOBAL cost. A Family was measured as the
        alternative for `m2.result_wire_contracts` -- T2 GLOBAL, 5/5 direct,
        13/13 transitive -- and rejected: only S1 is crossed, and its consumers
        enumerate."""
        plan = plan_development(changeset(catalog, entry(module)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert "pytest" in {batch.provider for batch in plan.batches}
        assert {batch.provider for batch in plan.batches} <= BOUNDED_PROVIDERS
        assert plan.reasons == ()

    @pytest.mark.parametrize("module", sorted(TRANSITIVELY_CONSUMED))
    def test_transitive_consumers_are_bound_without_globalising_the_family(
        self, catalog, module
    ):
        """A direct-only proof cannot exempt the real callers one hop away."""
        family_id = TRANSITIVELY_CONSUMED[module]
        plan = plan_development(changeset(catalog, entry(module)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(catalog, {family_id}, module)
        assert any(
            member.role is MemberRole.WIRING
            for member in catalog.family(family_id).members
        )

    def test_the_consumer_members_did_not_widen_service_py(self, catalog):
        """AP-3c WO-3 asserted this as `M2.complete is False` and `service.py`
        GLOBAL: the members were not allowed to move the boundary, because the
        boundary was AP-3d's decision to make.

        AP-3d made it. What the members still owe is unchanged and is what this
        now asserts: `service.py` is contained by the boundary, not widened by
        them -- every Family the boundary blocks on, one `pytest` batch, and the
        whole 20-file consumer set still executed. The GLOBAL half of the old
        assertion lives on in
        `test_owner_containment_requires_complete_m2_boundary`, measured against
        the pre-promotion catalog.
        """
        boundary = catalog.boundary("M2")
        assert boundary.complete is True
        plan = plan_development(
            changeset(catalog, entry("Gepetto/M2/service.py")), catalog,
            product_root=reference().root,
        )
        assert plan.requested_gate is GateLevel.T2
        # BL-147 AP-2: plus the comms harness, which imports `service.py` and
        # names it as an exact reach trigger since it left `cross` for devinfra.
        # A trigger of another domain, never a widening of the M2 boundary.
        assert set(plan.family_ids) == set(planned_with_additions(
            catalog, set(boundary.blocking_family_ids) | {"e3.comms_harness_capture"},
            "Gepetto/M2/service.py",
        ))
        assert {batch.provider for batch in plan.batches} <= BOUNDED_PROVIDERS


class TestPortsIsNoLongerAnM2Surface:
    """BL-138 AP-X-3-FIX, F138-10. The probe, and the arithmetic behind it.

    `Gepetto/EC/bootstrap/tests/test_ports.py` was a trigger and a WIRING member
    of `m2.config_dynamic_endpoint`, which is INCOMPLETE. Naming a path in an
    INCOMPLETE Family pulls that path into M2's containment, so editing this one
    bootstrap test planned **T2 over 36 Families and 2107 nodes**, while every
    sibling module in the same directory planned **T1 over 2**. The 113 bound
    members it paid for included no M2 evidence that the Family's own oracles
    did not already carry.

    Both directions are asserted. A future edit that re-adds the claim fails the
    first; one that quietly drops the M2 property's real coverage fails the last.
    """

    PORTS = "Gepetto/EC/bootstrap/tests/test_ports.py"
    SIBLING = "Gepetto/EC/bootstrap/tests/test_startup_facts.py"

    def test_the_bootstrap_test_plans_like_its_siblings(self, catalog):
        ports = plan_development(changeset(catalog, entry(self.PORTS)), catalog, product_root=reference().root)
        sibling = plan_development(changeset(catalog, entry(self.SIBLING)), catalog, product_root=reference().root)
        assert ports.requested_gate is GateLevel.T1
        assert ports.family_ids == sibling.family_ids, (
            f"{self.PORTS} still plans differently from its own directory: "
            f"{ports.family_ids} vs {sibling.family_ids}"
        )
        assert sum(len(batch.members) for batch in ports.batches) == sum(
            len(batch.members) for batch in sibling.batches
        )

    def test_no_m2_family_names_the_bootstrap_prefix_at_all(self, catalog):
        """Trigger and member both, because either one alone reintroduces half
        the defect: the member costs an M2 change a foreign suite, the trigger
        costs a foreign change the whole M2 gate."""
        offenders = [
            (family.id, claim)
            for family in catalog.families
            if family.id in M2_FAMILY_IDS
            for claim in tuple(family.triggers) + tuple(
                member.id.removeprefix("pytest:") for member in family.members
            )
            if claim.startswith("Gepetto/EC/bootstrap/")
        ]
        assert offenders == [], offenders

    def test_the_m2_half_of_the_port_contract_is_still_proven(self, catalog):
        """What the removal must not have cost.

        The property is `GEPETTO_M2_PORT` precedence, and it is proven on the M2
        side by an ORACLE of this very Family -- which is why the bootstrap
        claim was removable rather than merely expensive.
        """
        family = catalog.family("m2.config_dynamic_endpoint")
        oracles = {
            member.id.removeprefix("pytest:") for member in family.members
            if member.role is MemberRole.ORACLE and member.required
        }
        assert "Gepetto/M2/tests/test_service_config.py" in oracles
        plan = plan_development(
            changeset(catalog, entry("Gepetto/M2/service.py")), catalog,
            product_root=reference().root,
        )
        assert runs(
            bound_selectors(catalog, plan),
            "Gepetto/M2/tests/test_service_config.py",
        )


class TestM2Planning:
    def test_bounded_complete_change_selects_exact_family(self, catalog):
        plan = plan_development(changeset(
            catalog, entry("Gepetto/M2/flow/action_registry.py")
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"m2.action_vocabulary"}, "Gepetto/M2/flow/action_registry.py",
        )
        assert plan.reasons == ()

    def test_two_bounded_families_select_exact_union(self, catalog):
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/M2/flow/action_registry.py"),
            entry("Gepetto/M2/caller_gate.py"),
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"m2.action_vocabulary", "m2.caller_gate"},
            "Gepetto/M2/flow/action_registry.py", "Gepetto/M2/caller_gate.py",
        )
        refs = {
            (reference.family_id, reference.member_id)
            for batch in plan.batches for reference in batch.members
        }
        assert {family_id for family_id, _ in refs} == set(plan.family_ids)

    def test_incomplete_relation_broadens_to_its_domain(self, catalog):
        # AP-3d: an INCOMPLETE Family under an INCOMPLETE boundary is what falls
        # closed. The promotion changed the boundary, so the subject of this
        # proof is the pre-promotion catalog. BL-147 AP-4 WO-4-C (PL R4): it
        # falls closed to its DOMAIN -- every product Family, plus its reach --
        # never to "contained anyway", and no longer to every domain.
        catalog = incomplete_m2_boundary(catalog)
        path = "Gepetto/M2/flow/operation_router.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == set(planned_with_additions(
            catalog, domain_family_ids(catalog, EvidenceCategory.PRODUCT), path,
        ))
        assert tuple((reason.code, reason.affected_surface) for reason in plan.reasons) == (
            (ReasonCode.INCOMPLETE_EDGE, path),
        )
        assert "full_pytest" not in {batch.provider for batch in plan.batches}

    def test_owner_containment_requires_complete_m2_boundary(self, catalog):
        """The promotion, stated as the difference it makes.

        Both halves are measured against the same path: under the pre-promotion
        boundary it falls closed to GLOBAL, and under the live one it is
        contained. That difference is the whole of BL-138 AP-3d.
        """
        path = "Gepetto/M2/legacy_internal.py"
        pre = incomplete_m2_boundary(catalog)
        incomplete = plan_development(changeset(pre, entry(path)), pre, product_root=reference().root)
        assert incomplete.requested_gate is GateLevel.T2
        assert set(incomplete.family_ids) == {family.id for family in product_catalog(pre).families}
        assert {batch.provider for batch in incomplete.batches} == {
            "full_pytest", "pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(pre, incomplete)

        contained = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert contained.requested_gate is GateLevel.T2
        assert set(contained.family_ids) == set(planned_with_additions(
            catalog, catalog.boundary("M2").blocking_family_ids, path,
        ))
        assert {batch.provider for batch in contained.batches} <= BOUNDED_PROVIDERS

    def test_unmapped_and_structural_m2_additions_fail_closed(self, catalog):
        # AP-3d. A path the boundary owns but no trigger names is CONTAINED once
        # the boundary is complete -- that is the promotion working, and it is
        # also why `m2.package_surface` exists and why
        # `TestM2CompletenessPartition` goes red the moment a new M2 file is
        # added without being mapped. Against the pre-promotion boundary the same
        # path falls closed to GLOBAL, which is what this half still proves.
        unmapped_path = "Gepetto/M2/new_module.py"
        pre = incomplete_m2_boundary(catalog)
        unmapped = plan_development(changeset(pre, entry(unmapped_path)), pre, product_root=reference().root)
        assert unmapped.requested_gate is GateLevel.T2
        assert {batch.provider for batch in unmapped.batches} == {
            "full_pytest", "pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(pre, unmapped)
        assert tuple(reason.code for reason in unmapped.reasons) == (ReasonCode.INCOMPLETE_EDGE,)

        contained = plan_development(changeset(catalog, entry(unmapped_path)), catalog, product_root=reference().root)
        assert contained.requested_gate is GateLevel.T2
        assert {batch.provider for batch in contained.batches} <= BOUNDED_PROVIDERS

        # BL-147 AP-4 WO-4-C (design §1 #9). An introduced structural path under
        # the COMPLETE boundary is contained by it; under the pre-promotion
        # boundary it still falls closed to GLOBAL -- the route the promotion
        # must not weaken.
        structural_path = "Gepetto/M2/flow/new_provider.py"
        structural = plan_development(changeset(
            catalog, entry(structural_path, kind=ChangeKind.ADDED)
        ), catalog, product_root=reference().root)
        assert structural.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in structural.reasons) == (
            ReasonCode.INCOMPLETE_EDGE,
        )
        assert "full_pytest" not in {batch.provider for batch in structural.batches}
        swept = plan_development(changeset(
            pre, entry(structural_path, kind=ChangeKind.ADDED)
        ), pre, product_root=reference().root)
        assert ReasonCode.STRUCTURAL_EXPANSION in {reason.code for reason in swept.reasons}
        assert {batch.provider for batch in swept.batches} == {
            "full_pytest", "pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(pre, swept)

    def test_delete_and_rename_of_mapped_surfaces_remain_covered(self, catalog):
        deleted = plan_development(changeset(
            catalog,
            entry("Gepetto/M2/flow/action_registry.py", kind=ChangeKind.DELETED),
        ), catalog, product_root=reference().root)
        assert deleted.requested_gate is GateLevel.T1
        assert deleted.family_ids == planned_with_additions(
            catalog, {"m2.action_vocabulary"}, "Gepetto/M2/flow/action_registry.py",
        )

        renamed = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/M2/flow/tests/test_action_registry.py",
                kind=ChangeKind.RENAMED,
                old_path="Gepetto/M2/flow/action_registry.py",
            ),
        ), catalog, product_root=reference().root)
        assert renamed.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: the rename names a `test_*.py`, so the ownership
        # ratchet joins it; the delete above names production only and does not.
        assert renamed.family_ids == planned_with_additions(
            catalog, {"dev.ownership_ratchet", "m2.action_vocabulary"},
            "Gepetto/M2/flow/action_registry.py", "Gepetto/M2/flow/tests/test_action_registry.py",
        )


class TestM2CatalogInvariants:
    def test_s1_boundary_does_not_regress(self, catalog):
        boundary = catalog.boundary("S1")
        assert_boundary_shape(catalog, "S1")
        assert boundary.blocking_family_ids == owner_family_ids(catalog, "S1")
        assert not set(M2_FAMILY_IDS).intersection(boundary.blocking_family_ids)

    def test_reordered_catalog_and_changeset_preserve_catalog_and_plan_identity(self, catalog):
        reordered = fixture_catalog(
            catalog.schema_version,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert serialize(reordered) == serialize(catalog)
        assert reordered.digest == catalog.digest
        forward = plan_development(changeset(
            catalog,
            entry("Gepetto/M2/flow/action_registry.py"),
            entry("Gepetto/M2/caller_gate.py"),
        ), catalog, product_root=reference().root)
        reverse = plan_development(changeset(
            reordered,
            entry("Gepetto/M2/caller_gate.py"),
            entry("Gepetto/M2/flow/action_registry.py"),
        ), reordered, product_root=reference().root)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_m2_metadata_mutation_changes_catalog_and_plan_identity(self, catalog):
        target = catalog.family("m2.action_vocabulary")
        mutated_family = replace(target, property=target.property + " Mutated.")
        mutated = fixture_catalog(
            catalog.schema_version,
            tuple(mutated_family if family.id == target.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        assert mutated.digest != catalog.digest
        path = "Gepetto/M2/flow/action_registry.py"
        assert plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root).plan_digest != (
            plan_development(changeset(mutated, entry(path)), mutated, product_root=reference().root).plan_digest
        )

    def test_duplicate_family_and_unknown_boundary_reference_fail_closed(self, catalog):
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
                blocking_family_ids=boundary.blocking_family_ids + ("m2.unknown",),
            ) if boundary.owner == "M2" else boundary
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
