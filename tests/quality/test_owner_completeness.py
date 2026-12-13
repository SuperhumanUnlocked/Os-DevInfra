"""Ownership as an engine property: structural completeness, residual ownership, honest exclusions, T3 census."""

from __future__ import annotations

from dataclasses import replace as dataclass_replace

import pytest

from os_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    ExecutionContext,
    PrivilegeLevel,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
)
from os_devinfra.quality.catalog import require_structural_ownership
from os_devinfra.quality.catalog_devinfra import OWNERSHIP_EXEMPT_REASONS
from os_devinfra.quality.catalog_owners import RESIDUAL_ROOTS
from os_devinfra.quality.member_coverage import (
    ownership_census,
    validate_ownership_inventory,
    selector_matches_nodeid,
)
from os_devinfra.quality.repository_policy import (
    DEVINFRA,
    PRODUCT,
    RepositorySelector,
    maintained_location,
)
from tests.catalog_fixture import replace
from tests.product_reference import reference
from tests.catalog_support import offline_catalog


def inventory(*, unregistered=None, exempt=None, counts=None):
    """A well-formed ownership inventory over the given groups."""
    unregistered, exempt = unregistered or {}, exempt or {}
    sizes = {"exempt": sum(map(len, exempt.values())), "unregistered": sum(map(len, unregistered.values()))}
    return {
        "schema": "gepetto-ownership-inventory-v1",
        "counts": counts or {**sizes, "total": sizes["exempt"] + sizes["unregistered"]},
        "exempt": exempt, "unregistered": unregistered,
    }

M2_RESIDUAL = RESIDUAL_ROOTS["M2"][0]
DEVTOOLS_RESIDUAL = RESIDUAL_ROOTS["E3.DevTools"][0]
COMMS_RESIDUAL = RESIDUAL_ROOTS["E3.CommsHarness"][0]
UI_RESIDUAL = RESIDUAL_ROOTS["EC.UI"][0]
REFUSAL_TESTS = "os_organism/E3/comms_harness/tests/test_run_battery.py::TestProductiveRefusal"


@pytest.fixture(scope="module")
def catalog():
    return offline_catalog(ExecutionContext("1", "wt", PrivilegeLevel.STANDARD, "py", "EX1", False))


def _without(catalog, family_id):
    return replace(catalog, families=tuple(f for f in catalog.families if f.id != family_id))


def _plan(catalog, path, kind=ChangeKind.MODIFIED):
    entry = SnapshotEntry(
        path=path, area=SnapshotArea.WORKTREE, kind=kind,
        content_digest=digest_content(path.encode()), file_mode="100644", old_path=None,
    )
    changeset = ChangeSet.create(
        base_identity="base:owners", head_identity="head:owners",
        entries=(entry,), catalog_digest=catalog.digest,
    )
    return plan_development(changeset, catalog, product_root=reference().root)


def _runs(plan, catalog, nodeid):
    """Whether a batch of `plan` binds a member whose product selector selects `nodeid`."""
    return any(
        selector_matches_nodeid(selector, nodeid)
        for batch in plan.batches for ref in batch.members
        if ref.member_id.startswith("pytest:")
        for selector in catalog.declaration(ref.family_id, "member", ref.member_id).product_selectors
    )


class TestStructuralCompleteness:

    @pytest.mark.parametrize("family_id", [M2_RESIDUAL, DEVTOOLS_RESIDUAL])
    def test_a_complete_owner_without_its_residual_is_refused(self, catalog, family_id):
        with pytest.raises(ContractError, match="STRUCTURALLY_INCOMPLETE_OWNER"):
            require_structural_ownership(_without(catalog, family_id))

    def test_a_folder_no_pytest_member_reaches_needs_no_residual(self, catalog):
        """EC.UI was this shape until its ledger became a product test (BL-163 AP-5
        WO-5-B); the exemption is proven on that earlier shape."""
        node_only = _without(catalog, UI_RESIDUAL)
        node_only = dataclass_replace(node_only, repository_selectors=tuple(
            dataclass_replace(d, product_selectors=()) if d.kind == "member"
            and d.physical.startswith("os_organism/EC/ui/") and d.logical.startswith("pytest:") else d
            for d in node_only.repository_selectors
        ))
        assert node_only.boundary("EC.UI").complete
        require_structural_ownership(node_only)


class TestResidualOwnership:
    # Synthetic: no repository holds these modules; each is a test file a
    # candidate could add after the catalog was built.
    @pytest.mark.parametrize("path", [
        "os_organism/M2/tests/test_added_after_the_catalog.py",
        "os_organism/E3/devtools/tests/test_added_after_the_catalog.py",
        "os_organism/E3/comms_harness/tests/test_added_after_the_catalog.py",
    ])
    def test_a_new_test_module_is_owned_and_selected_with_no_catalog_edit(self, catalog, path):
        plan = _plan(catalog, path, ChangeKind.ADDED)
        assert _runs(plan, catalog, path + "::test_x")
        ownership_census(catalog, [path + "::test_x"], inventory())

    def test_without_the_residual_the_same_module_is_unowned(self, catalog):
        path = "os_organism/M2/tests/test_added_after_the_catalog.py::test_x"
        with pytest.raises(ContractError, match="UNOWNED_PRODUCT_TESTS"):
            ownership_census(_without(catalog, M2_RESIDUAL), [path], inventory())

    def test_a_new_devtools_test_is_product_evidence_not_relocated(self):
        assert maintained_location("os_organism/E3/devtools/tests/test_new.py") == (
            PRODUCT, "os_organism/E3/devtools/tests/test_new.py",
        )
        assert maintained_location("os_organism/E3/devtools/tests/test_lane_exec.py::TestX") == (
            DEVINFRA, "tests/devtools/test_lane_exec.py::TestX",
        )

    @pytest.mark.parametrize("path", [
        "os_organism/E3/comms_harness/run_battery.py",
        "os_organism/E3/comms_harness/capture.py",
    ])
    def test_the_productive_refusal_tests_run_on_a_harness_change(self, catalog, path):
        plan = _plan(catalog, path)
        assert COMMS_RESIDUAL in plan.family_ids
        assert _runs(plan, catalog, REFUSAL_TESTS + "::test_the_capture_cli_prints_one_typed_line")

    def test_an_unrelated_change_does_not_run_them(self, catalog):
        plan = _plan(catalog, "os_organism/EC/file_service/path_resolver.py")
        assert COMMS_RESIDUAL not in plan.family_ids
        assert not _runs(plan, catalog, REFUSAL_TESTS + "::test_the_capture_cli_prints_one_typed_line")


class TestHonestExclusions:
    def _with_exclusion(self, catalog, selector):
        extra = RepositorySelector("e3.comms_harness_capture", "full_pytest_exclusion", selector, PRODUCT, selector)
        return dataclass_replace(catalog, repository_selectors=catalog.repository_selectors + (extra,))

    def test_an_exclusion_hiding_a_product_member_is_refused(self, catalog):
        claimed = next(
            s for d in catalog.repository_selectors if d.kind == "member" and d.world == PRODUCT
            and d.family_id == "m2.worker_policy_actions" for s in d.product_selectors
            if s.startswith("os_organism/E3/comms_harness/")
        )
        with pytest.raises(ContractError, match="EXCLUSION_HIDES_PRODUCT_EVIDENCE"):
            self._with_exclusion(catalog, claimed)

    def test_an_exclusion_outside_every_complete_owner_is_refused(self, catalog):
        with pytest.raises(ContractError, match="EXCLUSION_OUTSIDE_COMPLETE_OWNER"):
            self._with_exclusion(catalog, "os_organism/Epoptis/dependency_reporting/live_tests/test_live_smoke.py")


class TestOwnershipCensus:
    OWNED = "os_organism/M2/tests/test_service.py::test_x"
    LOOSE = "os_organism/Epoptis/dependency_reporting/live_tests/test_future.py::test_x"

    def test_owned_and_inventoried_nodes_pass(self, catalog):
        ownership_census(catalog, [self.OWNED, self.LOOSE, "devinfra/tests/x.py::t"],
                         inventory(unregistered={"os_organism/Epoptis/": [self.LOOSE]}))

    def test_an_uninventoried_unowned_node_is_refused(self, catalog):
        with pytest.raises(ContractError, match="UNOWNED_PRODUCT_TESTS"):
            ownership_census(catalog, [self.OWNED, self.LOOSE], inventory())

    def test_an_inventoried_node_that_is_owned_is_stale(self, catalog):
        with pytest.raises(ContractError, match="STALE_OWNERSHIP_INVENTORY"):
            ownership_census(catalog, [self.OWNED], inventory(unregistered={"os_organism/M2/": [self.OWNED]}))

    def test_a_malformed_inventory_is_refused(self, catalog):
        with pytest.raises(ContractError, match="OWNERSHIP_INVENTORY_INVALID"):
            ownership_census(catalog, [], {**inventory(), "unregistered": ["not", "grouped"]})


class TestOwnershipInventoryRules:
    """The inventory's own discipline, enforced by the census before it counts anything."""

    LOOSE = TestOwnershipCensus.LOOSE

    def test_an_exempt_reason_outside_the_fixed_set_is_refused(self):
        bad = inventory(exempt={"os_organism/Epoptis/": [self.LOOSE]})
        with pytest.raises(ContractError, match="OWNERSHIP_EXEMPT_REASON_UNKNOWN"):
            validate_ownership_inventory(bad)

    def test_an_admissible_exempt_reason_is_accepted(self):
        prefix = next(iter(OWNERSHIP_EXEMPT_REASONS))
        validate_ownership_inventory(inventory(exempt={prefix: [prefix + "tests/test_x.py::t"]}))

    def test_recorded_counts_that_disagree_with_the_entries_are_refused(self):
        bad = inventory(unregistered={"os_organism/Epoptis/": [self.LOOSE]},
                        counts={"exempt": 0, "unregistered": 2, "total": 2})
        with pytest.raises(ContractError, match="OWNERSHIP_INVENTORY_COUNTS_MISMATCH"):
            validate_ownership_inventory(bad)

    @pytest.mark.parametrize("groups", [
        {"os_organism/M2/": ["os_organism/Epoptis/dependency_reporting/live_tests/x.py::t"]},
        {"os_organism/Epoptis/": []},
        # Synthetic node id: no repository holds `quality/tests/test_x.py`.
        {"os_organism/E3/quality/": ["os_organism/E3/quality/tests/test_x.py::t"]},
    ], ids=["outside-its-group", "empty-group", "exemptible-filed-as-debt"])
    def test_a_misfiled_unregistered_group_is_refused(self, groups):
        with pytest.raises(ContractError, match="OWNERSHIP_INVENTORY_INVALID"):
            validate_ownership_inventory(inventory(unregistered=groups))
