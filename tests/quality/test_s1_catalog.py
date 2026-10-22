"""Adversarial proofs for the E³ cutover and frozen S1 Family mapping."""

from __future__ import annotations
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from functools import cache

from tests.product_reference import reference

import importlib.util
import os
import subprocess
import sys
from tests.catalog_fixture import replace
from functools import lru_cache
from pathlib import Path

import pytest

from gepetto_devinfra.quality import (
    S1_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCatalog,
    EvidenceFamily,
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
from gepetto_devinfra.quality.planner import documentation_only
from tests.quality import (
    owner_sweep_family_ids,
    PYTHON_CHANGE_FAMILIES,
    assert_boundary_shape,
    assert_catalog_owners,
    assert_global_substitution_shape,
    owner_family_ids,
    planned_with_additions,
)

#: BL-147 AP-4 WO-4-C (F-B): a module the Assessment world executes adds that
#: world's batch; nothing else may join a bounded plan.
BOUNDED_PROVIDERS = {"pytest", "pytest_assessment"}

EXPECTED_OWNERS = {
    "s1.workspace_path_containment": "S1",
    "s1.file_io_search_resource_bounds": "S1",
    "shared.input_bound_parity": "S1",
    "s1.http_projection": "S1",
    "s1.mcp_projection": "S1",
    "m2.identity_binding": "M2",
    "governance.ops_authorization": "M2",
    "governance.session_approval_poll": "M2",
    "s1.workspace_root_isolation": "S1",
    "s1.pending_write_integrity": "S1",
    "s1.persistence_bootstrap": "S1",
    "s1.ui_dto_response_shape": "S1",
    "shared.tool_catalog_contract": "S1",
    "s1.package_surface": "S1",
    "s1.file_action_executor": "S1",
}

REPO_ROOT = reference().root
S1_PREFIX = "Gepetto/EC/file_service/"
S1_ROOT = "Gepetto/EC/file_service"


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
        area=SnapshotArea.INDEX,
        kind=kind,
        content_digest=None if deleted else digest_content(path.encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:s1",
        head_identity="head:s1",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


# --- BL-138 AP-3c WO-4: the consumer members --------------------------------
#
# The audit measured every bounded Family against import analysis. These are the
# S1 instances: a Family bounding a module its callers import, with members
# naming only its own suite. Pinned as an exact map so a member silently leaving
# is a failure, the same shape `test_m2_catalog.py` uses for M2.
WIRING_MEMBERS = {
    "s1.workspace_root_isolation": (
        "Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter",
    ),
    "s1.workspace_path_containment": (
        "Gepetto/EC/file_service/tests/test_write_executor.py::test_path_resolution_failure_domain_error",
        "Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_operation_router_write.py",
    ),
    "s1.pending_write_integrity": (
        "Gepetto/EC/file_service/tests/test_http_adapter.py::TestOpsReadEndpoints",
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
    ),
    # Predates AP-3c; listed so the map is the whole wiring surface of the
    # S1-owned set, not just this AP's additions.
    "shared.tool_catalog_contract": (
        "Gepetto/EC/contracts/tests/test_adapter_parity.py",
        "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
    ),
}

# Each test file that imports the module. Measured, and asserted by name.
CONSUMED_MODULES = {
    "Gepetto/EC/file_service/path_resolver.py": (
        "Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py",
        "Gepetto/EC/file_service/tests/test_path_resolver.py",
        "Gepetto/M2/flow/tests/test_operation_router_read.py",
        "Gepetto/M2/flow/tests/test_operation_router_write.py",
    ),
    "Gepetto/EC/file_service/write_executor.py": (
        "Gepetto/EC/file_service/tests/test_mcp_governance.py",
        "Gepetto/EC/file_service/tests/test_write_executor.py",
        "Gepetto/M2/flow/tests/test_confirmation_hub.py",
    ),
    "Gepetto/EC/file_service/pending_maintenance.py": (
        "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
    ),
}


def bound_selectors(plan) -> set[str]:
    return {
        reference.member_id.removeprefix("pytest:").removeprefix("pytest-elevated:")
        for batch in plan.batches for reference in batch.members
    }


def runs(selectors: set[str], consumer: str) -> bool:
    """Does some bound selector execute this consumer file?

    File, `file::Class` and directory selectors are the shapes these members
    use, so path containment decides it. The measured proof over real
    `--collect-only` node ids is
    `test_capability_catalog.py::TestConsumedApiRestoresItsConsumers`; this keeps
    `test_s1_catalog.py` a pure planning test.
    """
    return any(
        selector.split("::", 1)[0] == consumer or consumer.startswith(selector + "/")
        for selector in selectors
    )


class TestS1ConsumerMembers:
    def test_the_wiring_surface_is_exactly_the_measured_consumer_set(self, catalog):
        actual = {
            family.id: tuple(sorted(
                member.id.removeprefix("pytest:")
                for member in family.members
                if member.role is MemberRole.WIRING
            ))
            for family in catalog.families
            if family.owner == "S1" and family.id in S1_FAMILY_IDS
            and any(member.role is MemberRole.WIRING for member in family.members)
        }
        assert actual == {
            family_id: tuple(sorted(selectors))
            for family_id, selectors in WIRING_MEMBERS.items()
        }

    def test_a_consumer_member_is_wiring_and_independent_never_an_oracle(self, catalog):
        for family_id, selectors in WIRING_MEMBERS.items():
            if family_id == "shared.tool_catalog_contract":
                continue  # not an AP-3c addition; its own file already pins it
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
        """Measured on `fd1739a0`, before the repair: `path_resolver.py` T1 19n
        ran 1 of 4 -- the smallest bounded plan in S1 -- `write_executor.py` 1 of
        3, and `pending_maintenance.py` 0 of 1."""
        plan = plan_development(changeset(catalog, entry(module)), catalog, product_root=reference().root)
        selectors = bound_selectors(plan)
        missing = [c for c in CONSUMED_MODULES[module] if not runs(selectors, c)]
        assert missing == [], (
            f"{module} plans {plan.requested_gate.value} "
            f"{sorted(plan.family_ids)} and does not run {missing}"
        )

    @pytest.mark.parametrize("module", sorted(CONSUMED_MODULES))
    def test_the_repair_kept_the_plan_bounded(self, catalog, module):
        """The other half of the trade: restoring the consumers must not hand
        back the GLOBAL cost these Families exist to avoid."""
        plan = plan_development(changeset(catalog, entry(module)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert "pytest" in {batch.provider for batch in plan.batches}
        assert {batch.provider for batch in plan.batches} <= BOUNDED_PROVIDERS
        assert plan.reasons == ()


class TestRelocation:
    @staticmethod
    def _python_implementation(root: Path) -> tuple[Path, ...]:
        """Real package/source artifacts, excluding cache-only runtime residue."""
        if not root.exists():
            return ()
        implementation_suffixes = {".py", ".pyi", ".pyd", ".so"}
        return tuple(sorted(
            path for path in root.rglob("*")
            if path.is_file() and path.suffix.lower() in implementation_suffixes
        ))

    def test_old_ec_quality_package_and_import_are_absent(self):
        old_parts = ("Gepetto", "EC", "devtools", "quality")
        assert self._python_implementation((reference().root / Path(*old_parts))) == ()
        try:
            old_spec = importlib.util.find_spec(".".join(old_parts))
        except ModuleNotFoundError:
            old_spec = None
        assert old_spec is None

    def test_old_ec_devtools_has_no_python_implementation(self):
        old_parts = ("Gepetto", "EC", "devtools")
        assert self._python_implementation((reference().root / Path(*old_parts))) == ()
        assert engine_contracts_path().is_file()
        assert importlib.util.find_spec("gepetto_devinfra.quality") is not None

    @pytest.mark.parametrize("path", [
        "Gepetto/E3/quality/catalog.py",
        # The catalog is several modules; each of them
        # defines Family triggers and marker declarations, so each is a catalog
        # change. Reporting them as ordinary shared surfaces was harmless while
        # GLOBAL swept everything and is not harmless now that D26 lets a plan
        # skip evidence on the strength of a trigger.
        "Gepetto/E3/quality/catalog_capabilities.py",
        "Gepetto/E3/quality/catalog_devinfra.py",
        "Gepetto/E3/quality/catalog_m2.py",
        "Gepetto/E3/quality/catalog_owners.py",
        "Gepetto/E3/quality/catalog_s1.py",
        "Gepetto/E3/quality/catalog_scoped.py",
        "Gepetto/E3/quality/catalog_shared.py",
        "Gepetto/E3/quality/catalog/new.py",
    ])
    def test_every_catalog_module_is_a_catalog_change(self, catalog, path):
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert tuple((reason.code, reason.affected_surface) for reason in plan.reasons) == (
            (ReasonCode.CATALOG_CHANGE, path),
        )
        # ...and CATALOG_CHANGE forces the conservative sweep, so every Family
        # carrying marker-exempt evidence is TRIGGERED and really runs.
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest", "pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(catalog, plan)
        sweep = {
            family.id for family in product_catalog(catalog).families
            if any(m.required and m.deselected_markers for m in family.members)
        }
        assert sweep <= set(plan.triggered_family_ids)
        # BL-138 AP-3c WO-5: the sweep is no longer the whole triggered set. A
        # catalog module IS a change to the evidence engine, and since BL-147
        # AP-3 `dev.quality_catalog` names each catalog module exactly, so it is
        # claimed here on its own merit rather than by the sweep. Asserted as an
        # exact difference, not tolerated: anything else appearing would mean a
        # Family started matching the catalog modules by accident. A module that
        # does not exist yet (`catalog/new.py`) is named by nothing -- the
        # planner's CATALOG_CHANGE still sweeps for it.
        expected = {"dev.quality_catalog"} if path.endswith(".py") and "/catalog/" not in path else set()
        # BL-147 AP-4 WO-4-C (PL R3): any Python path triggers the map's parity,
        # and since BL-168 F168-21 the ENV-registration scan.
        from tests.quality import guard_additions
        expected |= PYTHON_CHANGE_FAMILIES if path.endswith(".py") else set()
        expected |= guard_additions(catalog,path)
        assert set(plan.triggered_family_ids) - sweep == expected

    def test_a_neighbouring_quality_module_is_not_a_catalog_change(self, catalog):
        """The prefix rule stops at the catalog: `catalog_devinfra.py` is one,
        `contracts.py` beside it is a shared global surface (and forces the sweep
        for its own reason, as a machinery path)."""
        plan = plan_development(
            changeset(catalog, entry("Gepetto/E3/quality/source.py")), catalog,
            product_root=reference().root,
        )
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.SHARED_GLOBAL_SURFACE,
        )


class TestFrozenFamilies:
    def test_exact_family_set_uses_only_architecture_owners(self, catalog):
        # 13 -> 14 at BL-147 AP-2: `s1.package_surface`.
        # 14 -> 15 at BL-165 AP-3 WO-3-C: `s1.file_action_executor`.
        assert len(S1_FAMILY_IDS) == 15
        assert len(set(S1_FAMILY_IDS)) == 15
        assert {family_id: catalog.family(family_id).owner for family_id in S1_FAMILY_IDS} == (
            EXPECTED_OWNERS
        )
        assert_catalog_owners(catalog)
        assert catalog.family("m2.identity_binding").owner == "M2"
        assert catalog.family("shared.input_bound_parity").owner == "S1"
        assert catalog.family("governance.ops_authorization").owner == "M2"
        assert catalog.family("governance.session_approval_poll").owner == "M2"
        assert catalog.family("shared.tool_catalog_contract").owner == "S1"

    def test_lane_provenance_is_e3_owned_without_provisional_boundary(self, catalog):
        family = catalog.family("dev.lane_provenance")
        assert family.owner == "E3"
        assert catalog.boundary("E3").complete is False
        assert catalog.boundary("DevelopmentInfrastructure") is None
        assert all(boundary.owner != "DevelopmentInfrastructure" for boundary in catalog.owner_boundaries)
        assert b"DevelopmentInfrastructure" not in serialize(catalog)

    def test_all_required_members_point_to_existing_evidence(self, catalog):
        for family_id in S1_FAMILY_IDS:
            family = catalog.family(family_id)
            for member in family.members:
                if not member.required:
                    continue
                assert member.provider == "pytest"
                assert member.id.startswith("pytest:")
                selector = member.id.removeprefix("pytest:")
                evidence_path = selector.split("::", 1)[0]
                assert (reference().root / evidence_path).is_file(), (family.id, member.id)

    def test_s1_boundary_is_complete_and_names_every_s1_owned_family(self, catalog):
        """Complete since BL-147 AP-2 -- earned by `TestS1CompletenessPartition`."""
        boundary = catalog.boundary("S1")
        assert boundary.blocking_family_ids == owner_family_ids(catalog, "S1")
        assert_boundary_shape(catalog, "S1")
        assert boundary.complete is True
        assert not {
            family_id for family_id in S1_FAMILY_IDS
            if catalog.family(family_id).owner == "M2"
        }.intersection(boundary.blocking_family_ids)
        assert any(
            catalog.family(family_id).edge_quality is EdgeQuality.INCOMPLETE
            for family_id in boundary.blocking_family_ids
        )


class TestS1Planning:
    def test_exact_lane_provenance_trigger_remains_bounded_t1(self, catalog):
        path='Gepetto/E3/devtools/provenance.py'
        plan=plan_development(changeset(catalog,entry(path)),catalog,product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert 'dev.lane_provenance' not in plan.family_ids
        # The legacy path now lies under the complete E3.DevTools owner: swept, not GLOBAL.
        assert 'e3_devtools.residual_tests' in plan.family_ids
        assert not any(b.provider=='full_pytest' for b in plan.batches)

    def test_unknown_devtools_surface_fails_closed_to_global_t2(self, catalog):
        path = "Gepetto/Epoptis/new_quality_helper.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert tuple((reason.code, reason.affected_surface) for reason in plan.reasons) == (
            (ReasonCode.INCOMPLETE_EDGE, path),
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(catalog, plan)

    def test_bounded_s1_change_selects_only_complete_family(self, catalog):
        plan = plan_development(changeset(
            catalog, entry("Gepetto/EC/file_service/path_resolver.py")
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"s1.workspace_path_containment"}, "Gepetto/EC/file_service/path_resolver.py",
        )

    def test_two_bounded_s1_families_form_exact_union(self, catalog):
        # The second surface was `adapters/http_common.py` until BL-138 R8 gave
        # `cross.adapter_parity` a trigger on the HTTP adapter modules, which
        # correctly broadens them to GLOBAL. What this case proves is the union,
        # not the HTTP family, so it now pairs containment with pending-write
        # integrity -- two Families that are still bounded.
        plan = plan_development(changeset(
            catalog,
            entry("Gepetto/EC/file_service/path_resolver.py"),
            entry("Gepetto/EC/file_service/write_executor.py"),
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"s1.pending_write_integrity", "s1.workspace_path_containment"},
            "Gepetto/EC/file_service/path_resolver.py", "Gepetto/EC/file_service/write_executor.py",
        )

    def test_incomplete_s1_relation_is_owner_contained(self, catalog):
        """Was GLOBAL over every Family until BL-147 AP-2 made the boundary
        complete; an INCOMPLETE S1 edge with an `OWNER:S1` fallback now plans
        S1 owner containment -- blocking plus peer Families, pytest only."""
        path = "Gepetto/EC/file_service/file_ops.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        boundary = catalog.boundary("S1")
        assert plan.requested_gate is GateLevel.T2
        assert plan.family_ids == planned_with_additions(
            catalog, owner_sweep_family_ids(catalog, "S1"), path,
        )
        assert tuple((reason.code, reason.affected_surface) for reason in plan.reasons) == (
            (ReasonCode.INCOMPLETE_EDGE, path),
        )
        assert {batch.provider for batch in plan.batches} <= BOUNDED_PROVIDERS

    def test_owner_containment_requires_complete_s1_boundary(self, catalog):
        """The red half, kept: the same catalog with `complete=False` falls back
        to GLOBAL, so the containment above is bought by the flag alone."""
        path = "Gepetto/EC/file_service/known_owner_neighbor.py"
        contained = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        boundary = catalog.boundary("S1")
        assert contained.family_ids == planned_with_additions(
            catalog, owner_sweep_family_ids(catalog, "S1"), path,
        )
        assert {batch.provider for batch in contained.batches} <= BOUNDED_PROVIDERS
        incomplete_catalog = fixture_catalog(
            1,
            catalog.families,
            catalog.provider_contexts,
            tuple(
                replace(item, complete=False) if item.owner == "S1" else item
                for item in catalog.owner_boundaries
            ),
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        incomplete = plan_development(
            changeset(incomplete_catalog, entry(path)), incomplete_catalog,
            product_root=reference().root,
        )
        assert set(incomplete.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert_global_substitution_shape(incomplete_catalog, incomplete)

    def test_delete_and_rename_of_mapped_surfaces_remain_covered(self, catalog):
        deleted = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/EC/file_service/path_resolver.py",
                kind=ChangeKind.DELETED,
            ),
        ), catalog, product_root=reference().root)
        # Rename target moved off `adapters/http_common.py` for the same reason
        # as the union case above: BL-138 R8 broadens the HTTP adapter modules.
        renamed = plan_development(changeset(
            catalog,
            entry(
                "Gepetto/EC/file_service/write_executor.py",
                kind=ChangeKind.RENAMED,
                old_path="Gepetto/EC/file_service/path_resolver.py",
            ),
        ), catalog, product_root=reference().root)
        # BL-147 AP-4 WO-4-C: deleting or renaming away a module breaks its
        # importers, so the consumer closure applies to the old path too.
        assert deleted.requested_gate is GateLevel.T1
        assert deleted.family_ids == planned_with_additions(
            catalog, {"s1.workspace_path_containment"}, "Gepetto/EC/file_service/path_resolver.py",
        )
        assert renamed.requested_gate is GateLevel.T1
        assert renamed.family_ids == planned_with_additions(
            catalog, {"s1.pending_write_integrity", "s1.workspace_path_containment"},
            "Gepetto/EC/file_service/path_resolver.py", "Gepetto/EC/file_service/write_executor.py",
        )


@lru_cache(maxsize=1)
@cache
def _s1_collected() -> frozenset[str]:
    """Every node id pytest collects under the prefix, measured not parsed."""
    completed = subprocess.run(
        [str(reference().python), "-m", "pytest", "--collect-only", "-q",
         "-p", "no:cacheprovider", S1_ROOT],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT)},
    )
    nodes = frozenset(
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines()
        if "::" in line and not line.startswith(" ")
    )
    assert nodes, "collected no nodes under " + S1_ROOT + "\nstdout:\n" + completed.stdout[-2000:]
    return nodes


def _s1_tracked() -> tuple[str, ...]:
    completed = subprocess.run(
        ["git", "ls-files", "--", S1_PREFIX],
        cwd=str(REPO_ROOT), capture_output=True, text=True, check=True,
    )
    return tuple(
        line.strip().replace("\\", "/")
        for line in completed.stdout.splitlines() if line.strip()
    )


class TestS1CompletenessPartition:
    """Why the S1 boundary may carry `complete=True` (BL-147 AP-2, census 6.3).

    The same two-directional partition `test_m2_catalog.py::TestM2Completeness
    Partition` proves for M2, measured rather than declared:

      * nothing owned is unmapped -- every git-tracked path under the prefix
        matches a trigger of a Family the boundary blocks on or names as a peer;
      * nothing collected is unowned -- every pytest node under the prefix is
        picked up by a required member of one of those Families.

    The difference from M2 is the peers. S1 hosts the transport for M2's
    governance enforcement, and the evidence of that enforcement -- 102 nodes in
    five files -- is M2's by property (P5), so the partition holds only over
    blocking AND peer Families. The peer set is proved minimal below: each peer is
    load-bearing, so the boundary cannot quietly accumulate borrowed coverage.
    """

    @staticmethod
    def _families(catalog):
        boundary = catalog.boundary("S1")
        return tuple(
            catalog.family(fid)
            for fid in boundary.blocking_family_ids + boundary.peer_family_ids
        )

    @staticmethod
    def _unmapped(catalog, families) -> list[str]:
        triggers = [t for f in families for t in f.triggers]
        return [
            path for path in _s1_tracked()
            if not documentation_only(catalog, path)
            and not any(trigger_matches(trigger, path) for trigger in triggers)
            # The planner handles conftest by name (GLOBAL_TEST_INFRA_CHANGE),
            # exactly as the M2 proof excludes it.
            and not path.endswith("/conftest.py")
        ]

    @staticmethod
    def _unowned(families) -> list[str]:
        selectors = [
            member_selector(member.id)
            for family in families
            for member in family.members
            if member.required and member.provider == "pytest"
        ]
        return sorted(
            node for node in _s1_collected()
            if not any(selector_matches_nodeid(s, node) for s in selectors)
        )

    def test_the_boundary_claims_completeness(self, catalog):
        assert catalog.boundary("S1").complete is True

    def test_nothing_owned_is_unmapped(self, catalog):
        assert _s1_tracked(), "no tracked files under the prefix; the proof would be vacuous"
        unmapped = self._unmapped(catalog, self._families(catalog))
        assert unmapped == [], (
            f"{len(unmapped)} path(s) S1 owns match no Family trigger. Map each one "
            "in the Family whose property it belongs to, or in `s1.package_surface` "
            "if it is a package surface:\n" + "\n".join("  " + p for p in unmapped)
        )

    def test_nothing_collected_is_unowned(self, catalog):
        unowned = self._unowned(self._families(catalog))
        assert unowned == [], (
            f"{len(unowned)} collected node(s) under S1 are owned by no required "
            f"member: {unowned[:10]}"
        )

    @pytest.mark.parametrize("peer", sorted(
        representative_catalog(context()).boundary("S1").peer_family_ids
    ))
    def test_every_peer_is_m2_evidence_located_in_s1(self, catalog, peer):
        """A peer is M2-owned evidence that LIVES under the S1 prefix, never
        coverage borrowed from elsewhere."""
        family = catalog.family(peer)
        assert family.owner == "M2", peer
        assert all(
            member_selector(member.id).startswith(S1_PREFIX)
            for member in family.members if member.required
        ), peer
        assert any(trigger.startswith(S1_PREFIX) for trigger in family.triggers), peer

    def test_the_peers_are_load_bearing_together(self, catalog):
        """Without the peers the partition breaks in both halves. (Individually
        `m2.displaced_s1_evidence` is redundant with the other three -- WO-2-B
        measured it -- and stays a peer by the PL ruling: it is the Family whose
        property states that S1-located evidence protects M2 enforcement.)"""
        blocking = tuple(
            catalog.family(fid) for fid in catalog.boundary("S1").blocking_family_ids
        )
        assert self._unmapped(catalog, blocking)
        assert self._unowned(blocking)

    def test_the_peers_are_the_census_set_and_the_m2_only_nodes_stay_m2(self, catalog):
        boundary = catalog.boundary("S1")
        assert boundary.peer_family_ids == (
            "governance.ops_authorization",
            "governance.session_approval_poll",
            "m2.displaced_s1_evidence",
            "m2.identity_binding",
        )
        s1_only = self._unowned(tuple(catalog.family(f) for f in boundary.blocking_family_ids))
        # Census 6.2: exactly these five files, owned by M2 alone. 102 nodes;
        # 109 since BL-165 AP-3 WO-3-E1 (test_ops_authz 29 -> 36: the grant
        # set/revoke endpoint cases replace the two-flag PUT cases).
        assert {node.split("::", 1)[0] for node in s1_only} == {
            S1_PREFIX + "tests/test_client_settings.py",
            S1_PREFIX + "tests/test_denied_failure_class.py",
            S1_PREFIX + "tests/test_identity_resolver.py",
            S1_PREFIX + "tests/test_ops_authz.py",
            S1_PREFIX + "tests/test_ops_sessions_wire.py",
        }
        assert len(s1_only) == 109


class TestCatalogValidation:
    def test_reordered_catalog_has_identical_bytes_digest_and_plan(self, catalog):
        reordered = fixture_catalog(
            1,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert serialize(reordered) == serialize(catalog)
        assert reordered.digest == catalog.digest
        path = "Gepetto/EC/file_service/path_resolver.py"
        assert serialize(plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)) == serialize(
            plan_development(changeset(reordered, entry(path)), reordered, product_root=reference().root)
        )

    def test_family_metadata_mutation_changes_catalog_digest(self, catalog):
        original = catalog.family("s1.http_projection")
        mutated = EvidenceFamily.from_dict(
            original.to_dict() | {"property": original.property + " changed"}
        )
        changed = fixture_catalog(
            1,
            tuple(mutated if family.id == original.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        assert changed.digest != catalog.digest

    def test_duplicate_and_unknown_family_references_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family IDs"):
            fixture_catalog(
                1,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )
        boundary = catalog.boundary("S1")
        unknown = replace(
            boundary,
            blocking_family_ids=boundary.blocking_family_ids + ("s1.unknown",),
        )
        with pytest.raises(ContractError, match="unknown Families"):
            fixture_catalog(
                1,
                catalog.families,
                catalog.provider_contexts,
                tuple(unknown if item.owner == "S1" else item for item in catalog.owner_boundaries),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )


def engine_contracts_path():
    from gepetto_devinfra.quality import contracts
    return Path(contracts.__file__)
