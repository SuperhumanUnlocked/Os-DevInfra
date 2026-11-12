"""Adversarial proofs for the frozen M² evidence catalog."""

from __future__ import annotations
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import sys
from tests.catalog_fixture import replace
from pathlib import Path

import pytest


from gepetto_devinfra.quality import (
    EvidenceCategory,
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCatalog,
    ExecutionContext,
    GateLevel,
    MemberRole,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    serialize,
)
from gepetto_devinfra.quality.planner import domain_family_ids
from tests.quality import (
    owner_sweep_family_ids,
    assert_global_substitution_shape,
    planned_with_additions,
)
from tests.catalog_support import offline_catalog, slot_member_ids, slot_runs

#: BL-147 AP-4 WO-4-C (F-B): a module the Assessment world executes adds that
#: world's batch; nothing else may join a bounded plan.
BOUNDED_PROVIDERS = {"pytest", "pytest_assessment"}

REPO_ROOT = reference().root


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
# unexercised. These are the M2 modules. BL-182 WO-4-C: modules only (the change
# side); that every committed-map consumer of each runs is proven for S1 and M2
# together by test_consumer_containment.py::test_a_bounded_module_runs_every_direct_consumer.
CONSUMED_MODULES = (
    "Gepetto/M2/flow/routed_results.py",
    "Gepetto/M2/flow/operation_result.py",
    "Gepetto/M2/flow/wire_renderers.py",
    "Gepetto/M2/flow/wire_result.py",
    "Gepetto/M2/flow/action_registry.py",
    "Gepetto/M2/dtos/ui/execute.py",
    "Gepetto/M2/correlation_contract.py",
    "Gepetto/M2/flow/stores/sqlite_result_store.py",
    "Gepetto/M2/flow/stores/pending_store.py",
    "Gepetto/M2/policy/governance_bundle.py",
    "Gepetto/M2/policy/worker_policy.py",
)

# Direct coverage alone cannot prove these transitive consumers.
TRANSITIVELY_CONSUMED = {
    "Gepetto/M2/flow/confirmation_hub.py": "m2.confirmation_lifecycle",
    "Gepetto/M2/flow/validation_outcome.py": "m2.validation_outcome",
}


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


class TestM2ConsumerMembers:
    """BL-138 AP-3c WO-3. What a bounded M2 plan owes the callers of the module
    it bounds."""

    # BL-182 WO-4-C: the exact-map pin (R1) and the per-member role check (R2) are
    # retired; "runs every direct consumer" is test_consumer_containment.py's.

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
            catalog, set(owner_sweep_family_ids(catalog, "M2")) | {"e3.comms_harness_capture"},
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

    def test_the_m2_half_of_the_port_contract_is_still_proven(self, catalog):
        """What the removal must not have cost.

        The property is `GEPETTO_M2_PORT` precedence, and it is proven on the M2
        side by an ORACLE of this very Family -- which is why the bootstrap
        claim was removable rather than merely expensive.
        """
        # BL-182 WO-4-C: that ORACLE is the Family's oracle slot, not a pinned file.
        family_id, slot_id = "m2.config_dynamic_endpoint", "m2.config_dynamic_endpoint.oracle"
        oracles = [m for m in catalog.family(family_id).members if m.id in slot_member_ids(family_id, slot_id)]
        assert oracles and all(m.role is MemberRole.ORACLE and m.required for m in oracles)
        plan = plan_development(
            changeset(catalog, entry("Gepetto/M2/service.py")), catalog,
            product_root=reference().root,
        )
        assert slot_runs(catalog, plan, family_id, slot_id)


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
            "full_pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(pre, incomplete)

        contained = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert contained.requested_gate is GateLevel.T2
        assert set(contained.family_ids) == set(planned_with_additions(
            catalog, owner_sweep_family_ids(catalog, "M2"), path,
        ))
        assert {batch.provider for batch in contained.batches} <= BOUNDED_PROVIDERS

    def test_unmapped_and_structural_m2_additions_fail_closed(self, catalog):
        # AP-3d. A path the boundary owns but no trigger names is CONTAINED once
        # the boundary is complete -- that is the promotion working, and it is
        # also why `m2.package_surface` exists. Against the pre-promotion boundary the same
        # path falls closed to GLOBAL, which is what this half still proves.
        unmapped_path = "Gepetto/M2/new_module.py"
        pre = incomplete_m2_boundary(catalog)
        unmapped = plan_development(changeset(pre, entry(unmapped_path)), pre, product_root=reference().root)
        assert unmapped.requested_gate is GateLevel.T2
        assert {batch.provider for batch in unmapped.batches} == {
            "full_pytest", "node_test", "pytest_assessment"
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
            "full_pytest", "node_test", "pytest_assessment"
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
            catalog, {"m2.action_vocabulary"},
            "Gepetto/M2/flow/action_registry.py", "Gepetto/M2/flow/tests/test_action_registry.py",
        )


class TestM2CatalogInvariants:

    def test_reordered_catalog_and_changeset_preserve_catalog_and_plan_identity(self, catalog):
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
