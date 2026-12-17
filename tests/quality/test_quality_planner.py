"""Adversarial tests for the deterministic development Evidence Planner."""

from __future__ import annotations
from os_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import interpreter_identity, reference

from tests.catalog_fixture import replace

import pytest

from os_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCatalog,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    GateLevel,
    MemberDerivation,
    MemberRole,
    OwnerBoundary,
    PlanLifecycle,
    PrivilegeLevel,
    ProviderContext,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
    plan_development,
    serialize,
)
from os_devinfra.quality import planner as planner_module
from os_devinfra.quality.planner import ConsumerMap
from tests.quality import (
    owner_sweep_family_ids,
    assert_global_substitution_shape,
    planned_with_additions,
)
from tests.catalog_support import offline_catalog, reference_catalog


def execution_context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=interpreter_identity(r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14"),
        execution_owner="EX2/Codex",
        serialized=False,
        target_identity=None,
    )


def snapshot_entry(
    path: str,
    *,
    kind: ChangeKind = ChangeKind.MODIFIED,
    area: SnapshotArea = SnapshotArea.WORKTREE,
    old_path: str | None = None,
) -> SnapshotEntry:
    deleted = kind is ChangeKind.DELETED
    return SnapshotEntry(
        path=path,
        area=area,
        kind=kind,
        content_digest=None if deleted else digest_content(f"content:{path}".encode()),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def changeset(catalog: EvidenceCatalog, *entries: SnapshotEntry) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:planner",
        head_identity="head:planner",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


@pytest.fixture
def catalog() -> EvidenceCatalog:
    return offline_catalog(execution_context())


def reason_pairs(plan):
    return tuple((reason.code, reason.affected_surface) for reason in plan.reasons)


def batches_for(plan, provider: str):
    return tuple(batch for batch in plan.batches if batch.provider == provider)


def actual_tier_b_nodes(catalog, members):
    """Validate declarations against candidate/world-bound inherited pytest markers."""
    from os_devinfra.quality.consumer_nodes import collect_consumers
    from os_devinfra.quality.member_coverage import selector_matches_nodeid

    declarations = {(fid, member.id): catalog.declaration(fid, "member", member.id)
                    for fid, member in members if "tier_b" in member.deselected_markers}
    if not declarations:
        return {}
    files = {selector.partition("::")[0] for declaration in declarations.values()
             for selector in declaration.product_selectors}
    collected = collect_consumers(reference().root, reference().python, files)
    result = {}
    for key, declaration in declarations.items():
        selected = {node.nodeid: node for selector in declaration.product_selectors
                    for node in collected[selector.partition("::")[0]]
                    if selector_matches_nodeid(selector, node.nodeid)}
        assert selected, (key, "empty B association")
        assert all("tier_b" in node.markers for node in selected.values()), (key, "mixed/false B declaration")
        result[key] = tuple(selected.values())
    return result


def expected_gate_providers(catalog, plan, *, substitute=False):
    """Independent test oracle: declared mandatory evidence, gate, D24/D26 and world.

    Does not call member_is_bound or derive expected members from planner batches.
    """
    selected = [product_catalog(catalog).family(fid) for fid in plan.family_ids]
    actual_tier_b_nodes(catalog, [(f.id, m) for f in selected for m in f.members if m.required])
    omitted = {"live"} if plan.requested_gate is GateLevel.T3 else {"live", "process", "tier_b"}
    expected = {}
    for family in selected:
        for member in family.members:
            markers = set(member.deselected_markers)
            if not member.required or ("tier_b" in markers and plan.requested_gate is not GateLevel.T3):
                continue
            if markers & {"live", "process"} and family.id not in plan.triggered_family_ids:
                continue
            provider = member.provider
            world = catalog.declaration(family.id, "member", member.id).world
            if substitute and provider == "pytest" and world == "product-candidate" and not markers & omitted:
                provider = "full_pytest"
            expected[family.id, member.id] = provider
    return expected


def assert_gate_bindings(catalog, plan, *, substitute=False):
    expected = expected_gate_providers(catalog, plan, substitute=substitute)
    observed = {}
    for batch in plan.batches:
        for ref in batch.members:
            key = ref.family_id, ref.member_id
            assert key not in observed, (key, "duplicate attestation binding")
            observed[key] = batch.provider
    assert observed == expected, "gate-bound member/provider mismatch"


def integration_selection(change, catalog, *, full=False):
    from os_devinfra.quality import digest_content
    from os_devinfra.quality.integration import IntegrationPolicy
    from os_devinfra.quality.qualification import qualify_integration

    # Diagnostic unit-test input, never an accepted candidate/run binding or receipt.
    return qualify_integration(change, catalog, digest_content(b"gate-oracle-diagnostic").removeprefix("sha256:"),
        policy=IntegrationPolicy.REQUIRE_FULL_PYTEST if full else IntegrationPolicy.OFF,
        product_root=reference().root).selection


def with_complete_boundary(catalog: EvidenceCatalog, owner: str) -> EvidenceCatalog:
    return fixture_catalog(
        1,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=True) if boundary.owner == owner else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
    )


class TestBoundedSelection:
    def test_bounded_mapped_change_is_t1(self, catalog):
        change = changeset(catalog, snapshot_entry("os_organism/EC/file_service/path_resolver.py"))
        plan = plan_development(change, catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.lifecycle is PlanLifecycle.DEVELOPMENT
        # BL-147 AP-4 WO-4-C (PL R1, F-C): plus the Families running the module's
        # other direct test consumers -- nine, of which the Family ran one.
        assert plan.family_ids == planned_with_additions(
            catalog, {"s1.workspace_path_containment"}, "os_organism/EC/file_service/path_resolver.py",
        )
        assert plan.reasons == ()
        # BL-138 AP-3c WO-4: the Family gained three WIRING consumers, because a
        # bounded plan over 19 nodes ran 1 of `path_resolver.py`'s 4 direct
        # consumers. The property here is that a bounded plan binds exactly the
        # Family's own members -- no more, and now no fewer.
        assert tuple(
            (ref.family_id, ref.member_id) for batch in plan.batches for ref in batch.members
            if ref.family_id == "s1.workspace_path_containment"
        ) == tuple(
            ("s1.workspace_path_containment", member.id)
            for member in sorted(
                catalog.family("s1.workspace_path_containment").members,
                key=lambda item: item.id,
            )
        )
        # Slot membership is candidate-owned; no fixed catalog-size assertion belongs here.

    def test_multiple_bounded_families_form_complete_union_without_duplicates(self, catalog):
        paths=('os_organism/EC/file_service/path_resolver.py','os_organism/EC/bootstrap/plan.py','os_organism/EC/file_service/tests/test_path_resolver.py')
        plan=plan_development(changeset(catalog,*(snapshot_entry(path) for path in paths)),catalog,product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        expected={'s1.workspace_path_containment','ec_bootstrap.start_decision_core'}
        assert plan.family_ids==planned_with_additions(catalog,expected,*paths)
        pairs=[(r.family_id,r.member_id) for b in plan.batches for r in b.members]
        assert len(pairs)==len(set(pairs))
        for fid in expected:
            assert {member for family,member in pairs if family==fid}=={m.id for m in product_catalog(catalog).family(fid).members if m.required}
        worlds=[(b.provider,catalog.declaration(b.members[0].family_id,'member',b.members[0].member_id).world) for b in plan.batches]
        assert len(worlds)==len(set(worlds))
        assert ('pytest','product-candidate') in worlds

    def test_known_irrelevant_neighbor_selects_no_extra_family(self, catalog):
        plan = plan_development(changeset(
            catalog,
            snapshot_entry("os_organism/EC/file_service/path_resolver.py"),
            snapshot_entry("os_organism/EC/file_service/FACT_SHEET.md"),
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        # The prose neighbour adds nothing; the resolver adds its consumers.
        assert plan.family_ids == planned_with_additions(
            catalog, {"s1.workspace_path_containment"}, "os_organism/EC/file_service/path_resolver.py",
        )


class TestContainment:
    def test_representative_incomplete_owner_boundary_uses_global_full_pytest(self, catalog):
        # E3, not S1: S1 earned `complete=True` in BL-147 AP-2, so E3 is the
        # representative incomplete owner now.
        path = "os_organism/Epoptis/legacy_internal.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert catalog.boundary("E3").complete is False
        full = batches_for(plan, "full_pytest")
        assert len(full) == 1
        assert_global_substitution_shape(catalog, plan)

    def test_custom_complete_owner_boundary_uses_owner_containment_without_full_pytest(
        self, catalog
    ):
        complete = with_complete_boundary(catalog, "S1")
        path = "os_organism/EC/file_service/legacy_internal.py"
        plan = plan_development(changeset(complete, snapshot_entry(path)), complete, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        boundary = complete.boundary("S1")
        assert plan.family_ids == planned_with_additions(
            complete, owner_sweep_family_ids(complete, "S1"), path,
        )
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert not batches_for(plan, "full_pytest")
        ordinary = batches_for(plan, "pytest")
        assert len(ordinary) == 1
        references = {
            (ref.family_id, ref.member_id) for batch in ordinary for ref in batch.members
        }
        expected = {key for key, provider in expected_gate_providers(complete, plan).items()
                    if provider == "pytest"}
        assert references == expected
        assert_gate_bindings(complete, plan)
        t3 = integration_selection(changeset(complete, snapshot_entry(path)), complete)
        assert_gate_bindings(complete, t3)

    def test_unmapped_path_uses_global_fallback(self, catalog):
        path = "os_organism/new_unknown.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert reason_pairs(plan) == ((ReasonCode.UNMAPPED_CHANGED_PATH, path),)
        assert len(batches_for(plan, "full_pytest")) == 1
        full_references = {
            (ref.family_id, ref.member_id)
            for ref in batches_for(plan, "full_pytest")[0].members
        }
        # D24. Every required pytest member the full run really executes, and
        # only those: a member declaring a marker the run deselects is not a
        # member the run can stand in for. live/process may need an ordinary
        # triggered batch; tier_b is omitted entirely until T3.
        expected_references = {key for key, provider in expected_gate_providers(
            catalog, plan, substitute=True).items() if provider == "full_pytest"}
        assert full_references == expected_references
        assert_gate_bindings(catalog, plan, substitute=True)
        t3 = integration_selection(changeset(catalog, snapshot_entry(path)), catalog, full=True)
        assert_gate_bindings(catalog, t3, substitute=True)
        assert_global_substitution_shape(catalog, plan)

    def test_incomplete_shared_surface_is_bounded_by_its_consumers(self, catalog):
        """BL-147 AP-4 WO-4-C (design §3): the fallback's GLOBAL stood in for the
        consumers; the consumer map names them."""
        path = "os_organism/EC/contracts/tool_catalog.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert not batches_for(plan, "full_pytest")

    def test_incomplete_shared_surface_without_a_map_uses_global_fallback(self, catalog):
        path = "os_organism/EC/contracts/tool_catalog.py"
        plan = plan_development(
            changeset(catalog, snapshot_entry(path)), catalog, consumers=ConsumerMap.unavailable(),
             product_root=reference().root,
         )
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.SHARED_GLOBAL_SURFACE, path),)
        assert len(batches_for(plan, "full_pytest")) == 1

    def test_unknown_semantic_owner_uses_global_fallback(self, catalog):
        raw = catalog.families[0].to_dict() | {
            "id": "mystery.family",
            "owner": "Mystery",
            "triggers": ["os_organism/mystery.py"],
            "edge_quality": "INCOMPLETE",
            "fallback": "OWNER:Mystery",
        }
        mystery = EvidenceFamily.from_dict(raw)
        custom = fixture_catalog(
            1,
            catalog.families + (mystery,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
        )
        path = "os_organism/mystery.py"
        plan = plan_development(changeset(custom, snapshot_entry(path)), custom, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.UNKNOWN_SEMANTIC_OWNER, path),)
        assert len(batches_for(plan, "full_pytest")) == 1

    @pytest.mark.parametrize(
        ("path", "code"),
        [
            ("pytest.ini", ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
            # Synthetic quality-root paths (BL-205 WO-X-7d): no repository holds them.
            ("os_organism/E3/quality/new_module.py", ReasonCode.SHARED_GLOBAL_SURFACE),
            ("os_organism/E3/quality/catalog/new.py", ReasonCode.CATALOG_CHANGE),
        ],
    )
    def test_specific_global_surfaces_explain_fallback(self, catalog, path, code):
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((code, path),)
        assert len(batches_for(plan, "full_pytest")) == 1


class TestChangeKindsAndExpansion:
    @pytest.mark.parametrize(
        ("entry", "expected_gate", "expected_reason_surface"),
        [
            (
                snapshot_entry(
                    "os_organism/EC/file_service/path_resolver.py",
                    kind=ChangeKind.ADDED,
                    area=SnapshotArea.INDEX,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "os_organism/EC/file_service/path_resolver.py",
                    kind=ChangeKind.DELETED,
                    area=SnapshotArea.INDEX,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "os_organism/EC/file_service/path_resolver.py",
                    kind=ChangeKind.UNTRACKED,
                    area=SnapshotArea.UNTRACKED,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "os_organism/EC/file_service/path_resolver.py",
                    kind=ChangeKind.RENAMED,
                    area=SnapshotArea.INDEX,
                    old_path="os_organism/EC/file_service/old_resolver.py",
                ),
                GateLevel.T2,
                "os_organism/EC/file_service/old_resolver.py",
            ),
        ],
    )
    def test_add_delete_rename_and_untracked_are_classified(
        self, catalog, entry, expected_gate, expected_reason_surface
    ):
        plan = plan_development(changeset(catalog, entry), catalog, product_root=reference().root)
        assert plan.requested_gate is expected_gate
        if expected_reason_surface is None:
            assert plan.reasons == ()
        else:
            assert expected_reason_surface in {
                reason.affected_surface for reason in plan.reasons
            }

    def test_structural_expansion_under_a_complete_owner_is_contained(self, catalog):
        """BL-147 AP-4 WO-4-C (design §1 #9): S1 is complete, so a new structural
        file under it is contained by S1 rather than swept."""
        path = "os_organism/EC/file_service/adapters/new_adapter.py"
        plan = plan_development(changeset(catalog, snapshot_entry(
            path, kind=ChangeKind.ADDED, area=SnapshotArea.INDEX,
        )), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert set(catalog.boundary("S1").blocking_family_ids) <= set(plan.family_ids)
        assert not batches_for(plan, "full_pytest")

    def test_structural_expansion_cannot_inherit_parent_completeness(self, catalog):
        """The fail-closed edge: under the incomplete E3 owner it still sweeps."""
        path = "os_organism/Epoptis/adapters/new_adapter.py"
        plan = plan_development(changeset(catalog, snapshot_entry(
            path, kind=ChangeKind.ADDED, area=SnapshotArea.INDEX,
        )), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.STRUCTURAL_EXPANSION, path),)
        assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
        assert len(batches_for(plan, "full_pytest")) == 1
        assert_global_substitution_shape(catalog, plan)


class TestDeterminismAndValidation:
    def test_boundary_completeness_round_trips_and_changes_catalog_digest(self, catalog):
        # E3 since BL-147 AP-2 made S1 complete; any still-incomplete owner shows it.
        complete = with_complete_boundary(catalog, "E3")
        restored = EvidenceCatalog.from_dict(complete.to_dict())
        assert catalog.boundary("E3").complete is False
        assert restored.boundary("E3").complete is True
        assert catalog.digest != complete.digest
        assert serialize(restored) == serialize(complete)

    def test_reason_order_and_changed_entry_order_are_deterministic(self, catalog):
        first = snapshot_entry("os_organism/z_unknown.py")
        second = snapshot_entry("pytest.ini")
        forward = plan_development(changeset(catalog, first, second), catalog, product_root=reference().root)
        reverse = plan_development(changeset(catalog, second, first), catalog, product_root=reference().root)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest
        assert reason_pairs(forward) == (
            (ReasonCode.GLOBAL_TEST_INFRA_CHANGE, "pytest.ini"),
            (ReasonCode.UNMAPPED_CHANGED_PATH, "os_organism/z_unknown.py"),
        )

    def test_reordered_catalog_is_identical(self, catalog):
        reordered = fixture_catalog(
            1,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            # BL-182: C1's projection and record come from the candidate's inventory,
            # not from the Families, so the reordered copy carries them (reversed).
            repository_selectors=tuple(reversed(catalog.repository_selectors)),
            cohorts=catalog.cohorts,
        )
        assert reordered.digest == catalog.digest
        path = "os_organism/EC/file_service/path_resolver.py"
        left = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        right = plan_development(changeset(reordered, snapshot_entry(path)), reordered, product_root=reference().root)
        assert serialize(left) == serialize(right)

    def test_catalog_mutation_changes_plan_identity(self, catalog):
        original = catalog.families[0]
        mutated_family = EvidenceFamily.from_dict(
            original.to_dict() | {"property": original.property + " Mutated."}
        )
        mutated = fixture_catalog(
            1,
            tuple(mutated_family if family.id == original.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
        )
        path = original.triggers[0]
        old_plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        new_plan = plan_development(changeset(mutated, snapshot_entry(path)), mutated, product_root=reference().root)
        assert catalog.digest != mutated.digest
        assert old_plan.plan_digest != new_plan.plan_digest

    def test_catalog_digest_mismatch_fails_closed(self, catalog):
        foreign = offline_catalog(replace(execution_context(), execution_owner="other"))
        change = changeset(catalog, snapshot_entry("os_organism/E3/devtools/provenance.py"))
        with pytest.raises(ContractError, match="does not match"):
            plan_development(change, foreign, product_root=reference().root)

    def test_global_fallback_without_full_pytest_provider_fails_closed(self, catalog):
        without_full = fixture_catalog(
            1,
            catalog.families,
            tuple(
                context for context in catalog.provider_contexts
                if context.provider != "full_pytest"
            ),
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
        )
        with pytest.raises(ContractError, match="full_pytest"):
            plan_development(
                changeset(without_full, snapshot_entry("os_organism/unmapped.py")),
                without_full,
                 product_root=reference().root,
             )

    def test_non_pytest_members_remain_separate_during_full_substitution(self, catalog):
        s1 = catalog.family("s1.workspace_path_containment")
        validator = EvidenceMember(
            "python:workspace_validator",
            "python_validator",
            MemberRole.ORACLE,
            MemberDerivation.INDEPENDENT,
        )
        changed_s1 = replace(s1, members=s1.members + (validator,))
        custom = fixture_catalog(
            1,
            tuple(changed_s1 if family.id == s1.id else family for family in catalog.families),
            catalog.provider_contexts + (
                ProviderContext("python_validator", execution_context()),
            ),
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
        )
        plan = plan_development(
            changeset(custom, snapshot_entry("os_organism/unmapped.py")), custom,
            product_root=reference().root,
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "python_validator", "node_test",
            "pytest_assessment",
        }
        assert_global_substitution_shape(custom, plan)
        validator_batch = batches_for(plan, "python_validator")[0]
        assert tuple(
            (reference.family_id, reference.member_id)
            for reference in validator_batch.members
        ) == (("s1.workspace_path_containment", "python:workspace_validator"),)

    def test_duplicate_family_ids_fail_closed(self, catalog):
        with pytest.raises(ContractError, match="duplicate Family IDs"):
            fixture_catalog(
                1,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
            )

    def test_duplicate_owner_path_prefix_authority_fails_closed(self, catalog):
        duplicate = OwnerBoundary(
            "OtherOwner",
            ("os_organism/EC/file_service/",),
            ("shared.tool_catalog_contract",),
            (),
            True,
        )
        with pytest.raises(ContractError, match="duplicate authority"):
            fixture_catalog(
                1,
                catalog.families,
                catalog.provider_contexts,
                catalog.owner_boundaries + (duplicate,),
                catalog.irrelevant_surfaces,
            )

    def test_unknown_family_metadata_fails_closed(self, catalog):
        raw = catalog.to_dict()
        raw["families"][0]["unexpected"] = True
        with pytest.raises(ContractError, match="unknown"):
            EvidenceCatalog.from_dict(raw)

    def test_development_planner_never_returns_t3(self, catalog):
        paths = (
            "os_organism/EC/file_service/path_resolver.py",
            "os_organism/EC/file_service/unknown.py",
            "os_organism/unmapped.py",
        )
        plans = [
            plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
            for path in paths
        ]
        assert {plan.requested_gate for plan in plans} <= {GateLevel.T1, GateLevel.T2}
        assert all(plan.lifecycle is PlanLifecycle.DEVELOPMENT for plan in plans)


#: BL-205 WO-X-7a. The Assessment instrument documents PL ruling 10 left unlisted,
#: and the code paths the rule must not hide.
_RUBRIC = "os_organism/E3/assessment/instruments/judge/rubrics/sanity/v1.md"
_CASE_README = "os_organism/E3/assessment/instruments/repository/cases/repository-priority-order/repository/README.md"
#: WO-X-7a-R. The list is empty by PL ruling 10, so the mechanism is proven on a
#: synthetic entry: a path no repository holds, under a folder code evidence covers.
_LISTED = "os_organism/E3/assessment/instruments/judge/rubrics/synthetic/v1.md"
_CODE = ("os_organism/EC/router/service.py", "os_organism/M2/policy/capability_gate.py")


def _selection(catalog, *entries, integration=False):
    """Families and members of one plan; T3 through the real candidate rewrite."""
    if integration:
        from os_devinfra.quality.integration import (
            IntegrationPolicy,
            _select_integration,
        )
        selection = _select_integration(changeset(catalog, *entries), catalog, "0" * 64,
                                        policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
                                        product_root=reference().root)
    else:
        selection = plan_development(changeset(catalog, *entries), catalog, product_root=reference().root)
    members = {(r.family_id, r.member_id) for batch in selection.batches for r in batch.members}
    return selection.requested_gate, set(selection.family_ids), members


@pytest.fixture
def listed(monkeypatch):
    """`_LISTED` injected as the one system-critical document for one test."""
    monkeypatch.setattr(planner_module, "SYSTEM_CRITICAL_DOCUMENTS", (_LISTED,))
    return _LISTED


class TestDocumentationRule:
    """BL-205 PL ruling 2: a documentation change selects no test.

    Failure mechanisms: a document edit planning tests (every prose fix paying a
    GLOBAL sweep, which is how documents came to be declared one by one); a listed
    system-critical document, or a functional file, leaving qualification by an
    edit, rename, move or deletion that the rule reads as prose.
    """

    @pytest.mark.parametrize("entries", (
        (snapshot_entry("os_organism/EC/router/FACT_SHEET.md"),),
        (snapshot_entry("NEW_NOTES.md", kind=ChangeKind.ADDED),),
        (snapshot_entry("os_organism/EC/router/FACT_SHEET.md", kind=ChangeKind.DELETED),),
        (snapshot_entry("os_organism/EC/router/docs/FACT_SHEET.md", kind=ChangeKind.RENAMED,
                        old_path="os_organism/EC/router/FACT_SHEET.md"),),
        (snapshot_entry("tools/dev-lanes.FACT_SHEET.md"),),
        (snapshot_entry("os_organism/EC/ui/assets/help.md"),),
        (snapshot_entry("LICENSE"), snapshot_entry("NOTICE")),
        (snapshot_entry(_RUBRIC),),
        (snapshot_entry(_CASE_README),),
    ), ids=("modified", "added", "deleted", "renamed", "forwarder", "ui-prefix", "license-notice",
            "judge-rubric", "case-readme"))
    def test_documentation_selects_no_test(self, catalog, entries):
        plan = plan_development(changeset(catalog, *entries), catalog, product_root=reference().root)
        assert plan.family_ids == plan.batches == plan.triggered_family_ids == plan.reasons == ()

    @pytest.mark.parametrize("integration", (False, True), ids=("development", "T3"))
    def test_documents_beside_code_select_what_the_code_selects(self, catalog, integration):
        documents = (snapshot_entry("os_organism/M2/FACT_SHEET.md"), snapshot_entry("README.md"),
                     snapshot_entry("os_organism/EC/router/NOTES.md", kind=ChangeKind.ADDED),
                     snapshot_entry("NOTICE"))
        code = tuple(snapshot_entry(path) for path in _CODE)
        assert _selection(catalog, *code, *documents, integration=integration) == _selection(
            catalog, *code, integration=integration)

    def test_a_listed_document_is_planned_like_code(self, catalog, monkeypatch):
        unlisted = _selection(catalog, snapshot_entry(_LISTED))
        assert not unlisted[1] and not unlisted[2]
        monkeypatch.setattr(planner_module, "SYSTEM_CRITICAL_DOCUMENTS", (_LISTED,))
        _gate, families, members = _selection(catalog, snapshot_entry(_LISTED))
        assert families and members

    @pytest.mark.parametrize("entries", (
        (snapshot_entry(_LISTED, kind=ChangeKind.DELETED),),
        (snapshot_entry("docs/rubrics/synthetic.md", kind=ChangeKind.RENAMED, old_path=_LISTED),),
        (snapshot_entry(_LISTED, kind=ChangeKind.RENAMED,
                        old_path="os_organism/E3/assessment/instruments/judge/rubrics/synthetic/draft.md"),),
    ), ids=("deleted", "moved-out", "renamed-onto"))
    def test_a_listed_document_cannot_leave_qualification(self, catalog, listed, entries):
        _gate, edited, _members = _selection(catalog, snapshot_entry(listed))
        assert edited
        _gate, families, members = _selection(catalog, *entries)
        assert edited <= families and members

    def test_a_functional_file_renamed_to_markdown_keeps_its_old_rules(self, catalog):
        source = _CODE[0]
        renamed = _selection(catalog, snapshot_entry(
            source.removesuffix(".py") + ".md", kind=ChangeKind.RENAMED, old_path=source))
        assert renamed == _selection(catalog, snapshot_entry(source, kind=ChangeKind.DELETED))
        assert renamed[1]

    @pytest.mark.parametrize("path", (".gitignore", ".gitattributes"))
    def test_git_controls_remain_global(self, catalog, path):
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert set(plan.family_ids) == {f.id for f in product_catalog(catalog).families}
        assert plan.requested_gate is GateLevel.T2

    def test_only_a_python_edit_with_the_base_syntax_tree_is_documentation(self, tmp_path):
        """F178-03: comments and layout are documentation; a docstring, a statement, an
        encoding or line-ending switch, a new file and a staged code edit are not."""
        import subprocess

        from os_devinfra.quality.planner import comment_only_paths
        from os_devinfra.quality.source import collect_development_changeset

        def git(*args):
            subprocess.run(["git", "-C", str(tmp_path), "-c", "core.autocrlf=false", *args],
                           check=True, capture_output=True)

        base = b'"""Module docstring."""\nVALUE = 1\n'
        git("init", "-b", "master")
        git("config", "user.email", "fixture@example.invalid")
        git("config", "user.name", "Fixture")
        git("config", "core.autocrlf", "false")
        (tmp_path / "a.py").write_bytes(base)
        git("add", "-A")
        git("commit", "-m", "base")

        def documentation(worktree, *, staged=None, extra=None):
            if staged is not None:
                (tmp_path / "a.py").write_bytes(staged)
                git("add", "a.py")
            (tmp_path / "a.py").write_bytes(worktree)
            if extra is not None:
                (tmp_path / "b.py").write_bytes(extra)
            try:
                found = comment_only_paths(collect_development_changeset(tmp_path, "sha256:" + "0" * 64), tmp_path)
            finally:
                git("reset", "--hard", "-q")
                (tmp_path / "b.py").unlink(missing_ok=True)
            return found

        assert documentation(base + b"# a comment\n\n") == {"a.py"}
        assert documentation(base + b"OTHER = 2\n") == frozenset()
        assert documentation(base.replace(b"Module", b"The module")) == frozenset()
        assert documentation(base.replace(b"\n", b"\r\n")) == frozenset()
        assert documentation(b"# -*- coding: latin-1 -*-\n" + base) == frozenset()
        assert documentation(base, extra=b"# only a comment\n") == frozenset()
        assert documentation(base + b"# comment\n", staged=base + b"OTHER = 2\n") == frozenset()


def scoped_catalog(catalog):
    from os_devinfra.quality.contracts import EdgeQuality
    template = catalog.family("s1.workspace_path_containment")
    families = tuple(replace(
        template, id=f"fixture.{name}", owner="Fixture", fallback="OWNER:Fixture",
        triggers=(f"fixture/{name}/**",), edge_quality=EdgeQuality.EXPLICIT,
        members=(EvidenceMember(f"pytest:fixture/{name}/test_case.py", "pytest",
            MemberRole.ORACLE, MemberDerivation.INDEPENDENT),),
    ) for name in ("a", "b"))
    return replace(catalog, families=families, owner_boundaries=(OwnerBoundary(
        "Fixture", ("fixture/",), tuple(f.id for f in families), (), True,
    ),))


class TestScopedConftest:
    @pytest.mark.parametrize("path,expected", (
        ("fixture/a/conftest.py", ("fixture.a",)),
        ("fixture/conftest.py", ("fixture.a", "fixture.b")),
    ))
    def test_complete_member_set_and_ownership_narrows(self, catalog, path, expected):
        catalog = scoped_catalog(catalog)
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        from os_devinfra.quality.execution import validate_development_plan
        validate_development_plan(plan, catalog)
        assert plan.family_ids == plan.triggered_family_ids == expected
        assert {r.member_id for b in plan.batches for r in b.members} == {
            m.id for f in catalog.families if f.id in expected for m in f.members
        }

    @staticmethod
    def _ambiguous(catalog, ambiguity):
        catalog = scoped_catalog(catalog)
        path = "fixture/a/conftest.py"
        if ambiguity == "incomplete":
            catalog = replace(catalog, owner_boundaries=(replace(catalog.owner_boundaries[0], complete=False),))
        elif ambiguity == "unknown-owner":
            path = "unknown/conftest.py"
        elif ambiguity == "empty":
            path = "fixture/empty/conftest.py"
        else:
            family = catalog.families[0]
            member = family.members[0]
            selector = {"ancestor": "pytest:fixture", "opaque": "pytest:-k case",
                        "foreign": "pytest:fixture/a/test_case.py"}[ambiguity]
            family = replace(family, members=(replace(member, id=selector),))
            if ambiguity == "foreign":
                catalog = replace(catalog, owner_boundaries=(replace(
                    catalog.owner_boundaries[0], blocking_family_ids=("fixture.b",)),))
            catalog = replace(catalog, families=(family, catalog.families[1]))
        return catalog, path

    @pytest.mark.parametrize("ambiguity", ("incomplete", "unknown-owner", "foreign"))
    def test_ambiguity_without_complete_ownership_remains_global(self, catalog, ambiguity):
        """No complete owner holds the directory, or a Family outside the owner's
        blocking set names the file: nothing can contain it, so it sweeps."""
        catalog, path = self._ambiguous(catalog, ambiguity)
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {f.id for f in product_catalog(catalog).families}
        assert "full_pytest" in {b.provider for b in plan.batches}
        assert {r.code for r in plan.reasons} == {ReasonCode.GLOBAL_TEST_INFRA_CHANGE}

    @pytest.mark.parametrize("ambiguity", ("ancestor", "opaque", "empty"))
    def test_underivable_set_under_a_complete_owner_is_owner_contained(self, catalog, ambiguity):
        """BL-147 AP-1. The scoped set cannot be derived, but the owner's
        complete boundary holds the directory, so the owner contains it -- the
        whole blocking set, never a narrowed one and never GLOBAL."""
        catalog, path = self._ambiguous(catalog, ambiguity)
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert plan.family_ids == catalog.boundary("Fixture").blocking_family_ids
        assert {b.provider for b in plan.batches} == {"pytest"}
        assert tuple((r.code, r.affected_surface) for r in plan.reasons) == (
            (ReasonCode.INCOMPLETE_EDGE, path),
        )

    def test_root_conftest_remains_global(self, catalog):
        plan = plan_development(changeset(catalog, snapshot_entry("conftest.py")), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {f.id for f in product_catalog(catalog).families}

    def test_marker_and_elevated_members_remain_bound(self, catalog):
        from os_devinfra.quality.contracts import EdgeQuality
        from os_devinfra.quality.execution import validate_development_plan
        catalog = scoped_catalog(catalog)
        family = catalog.families[0]
        ordinary = replace(family.members[0], deselected_markers=("process",))
        elevated = replace(family.members[0],
            id="pytest-elevated:fixture/a/test_admin.py::test_property", provider="pytest_elevated")
        family = replace(family, edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            members=(ordinary, elevated))
        catalog = replace(catalog, families=(family, catalog.families[1]))
        plan = plan_development(changeset(catalog, snapshot_entry("fixture/a/conftest.py")), catalog, product_root=reference().root)
        validate_development_plan(plan, catalog)
        assert plan.family_ids == plan.triggered_family_ids == (family.id,)
        assert {r.member_id for b in plan.batches for r in b.members} == {ordinary.id, elevated.id}
        assert {b.provider for b in plan.batches} == {"pytest", "pytest_elevated"}

    def test_exact_consumer_outside_subtree_prevents_narrowing(self, catalog):
        # The consumer is one of the owner's own blocking Families, so the
        # narrowing is refused and the owner's containment -- which includes the
        # consumer -- takes over. A consumer outside the blocking set is the
        # `foreign` case above, and that one still sweeps.
        catalog = scoped_catalog(catalog)
        sibling = replace(catalog.families[1], triggers=("fixture/a/conftest.py",))
        catalog = replace(catalog, families=(catalog.families[0], sibling))
        plan = plan_development(changeset(catalog, snapshot_entry("fixture/a/conftest.py")), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {f.id for f in product_catalog(catalog).families}
        assert {b.provider for b in plan.batches} == {"pytest"}

    def test_path_rename_preserves_both_affected_sets(self, catalog):
        catalog = scoped_catalog(catalog)
        plan = plan_development(changeset(catalog, snapshot_entry(
            "fixture/b/conftest.py", kind=ChangeKind.RENAMED, old_path="fixture/a/conftest.py",
        )), catalog, product_root=reference().root)
        assert plan.family_ids == plan.triggered_family_ids == ("fixture.a", "fixture.b")


class TestEmptyEvidenceRefusal:
    @pytest.mark.parametrize("path", ("fixture/a/diagnostic.py", "fixture/a/diagnostic.json"))
    def test_explicit_optional_diagnostics_select_without_claiming_evidence(self, catalog, path):
        catalog = scoped_catalog(catalog)
        family = replace(catalog.families[0], semantic_proof_required=False, non_vacuity_required=False,
            members=tuple(replace(m, required=False, role=MemberRole.DIAGNOSTIC)
                for m in catalog.families[0].members))
        catalog = replace(catalog, families=(family, catalog.families[1]),
            owner_boundaries=(replace(catalog.owner_boundaries[0], blocking_family_ids=("fixture.b",)),))
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == plan.triggered_family_ids == (family.id,)
        assert plan.batches == ()
        # An unrelated unknown cannot borrow the diagnostic's zero-batch exception.
        mixed = plan_development(changeset(catalog, snapshot_entry(path), snapshot_entry("unknown.json")), catalog, product_root=reference().root)
        assert mixed.requested_gate is GateLevel.T2 and mixed.batches
        product = plan_development(changeset(catalog, snapshot_entry(path),
            snapshot_entry("fixture/b/product.py")), catalog, product_root=reference().root)
        assert product.family_ids == ("fixture.a", "fixture.b")
        assert {m.family_id for batch in product.batches for m in batch.members} == {"fixture.b"}
        from os_devinfra.quality import validate_plan_satisfaction
        with pytest.raises(ContractError, match="missing provider batch receipts"):
            validate_plan_satisfaction(plan=product, catalog=catalog, receipts=(),
                fresh_source_identity=product.source_identity)

    @pytest.mark.parametrize("members", ("empty", "mixed-optional"))
    def test_diagnostic_exception_requires_a_nonempty_all_diagnostic_set(self, catalog, members):
        catalog = scoped_catalog(catalog)
        original = catalog.families[0]
        optional = replace(original.members[0], required=False)
        diagnostic = replace(optional, id="pytest:fixture/a/test_diagnostic.py", role=MemberRole.DIAGNOSTIC)
        family = replace(original, semantic_proof_required=False, non_vacuity_required=False,
            members=() if members == "empty" else (optional, diagnostic))
        catalog = replace(catalog, families=(family, catalog.families[1]),
            owner_boundaries=(replace(catalog.owner_boundaries[0], blocking_family_ids=("fixture.b",)),))
        with pytest.raises(ContractError, match="zero executable members"):
            plan_development(changeset(catalog, snapshot_entry("fixture/a/product.py")), catalog, product_root=reference().root)

    @pytest.mark.parametrize("path", ("fixture/a/product.py", "fixture/a/config.json"))
    @pytest.mark.parametrize("role", (MemberRole.ORACLE, MemberRole.WIRING, MemberRole.NON_VACUITY))
    def test_optional_only_mapping_cannot_green(self, catalog, path, role):
        catalog = scoped_catalog(catalog)
        family = catalog.families[0]
        family = replace(family, semantic_proof_required=False, non_vacuity_required=False,
            members=tuple(replace(m, required=False, role=role) for m in family.members))
        catalog = replace(catalog, families=(family, catalog.families[1]),
            owner_boundaries=(replace(catalog.owner_boundaries[0], blocking_family_ids=("fixture.b",)),))
        with pytest.raises(ContractError, match="zero executable members"):
            plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)

    @pytest.mark.parametrize("with_document", (False, True))
    def test_no_bound_members_cannot_green(self, catalog, with_document):
        # A legal required marker member can be unbound on an unrelated fallback.
        from os_devinfra.quality.contracts import EdgeQuality
        catalog = scoped_catalog(catalog)
        family = replace(catalog.families[0], edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            members=(replace(catalog.families[0].members[0], deselected_markers=("process",)),))
        catalog = replace(catalog, families=(family, catalog.families[1]), owner_boundaries=(replace(
            catalog.owner_boundaries[0], blocking_family_ids=(family.id,)),))
        entries = [snapshot_entry("fixture/unmapped.json")]
        if with_document:
            # Documentation beside the change does not unlock the empty-plan allowance.
            entries.append(snapshot_entry("fixture/a/README.md"))
        with pytest.raises(ContractError, match="zero executable members"):
            plan_development(changeset(catalog, *entries), catalog, product_root=reference().root)


def test_gate_omissions_and_false_full_substitution_are_refused(catalog, tmp_path):
    """Independent fault inputs, never executable evidence or accepted receipts."""
    from os_devinfra.quality.contracts import MemberRef
    from os_devinfra.quality.consumer_nodes import collect_consumers
    from os_devinfra.quality.execution import _batch_identity, validate_development_plan
    from os_devinfra.quality.member_coverage import (
        NodeRecord, NodeTrace, TraceSession, member_coverage_refusals,
    )
    from os_devinfra.quality.planner import committed_consumer_map, require_plan_completeness
    from tests.quality.test_tier_b import with_batches

    path = "os_organism/M2/flow/action_registry.py"
    change = changeset(catalog, snapshot_entry(path))
    ordinary = plan_development(change, catalog, product_root=reference().root)
    assert_gate_bindings(catalog, ordinary)
    validate_development_plan(ordinary, catalog)
    # BL-182 WO-4-C: A is the action-vocabulary ORACLE slot's runnable member, B the
    # execute-DTO ORACLE slot's tier_b member -- slots, never a Product path.
    from tests.catalog_support import slot_member_ids

    def slot_member(family_id, slot_id, tier_b):
        ids = slot_member_ids(family_id, slot_id)
        (member,) = [m.id for m in catalog.family(family_id).members
                     if m.id in ids and ("tier_b" in m.deselected_markers) is tier_b]
        return family_id, member

    a_key = slot_member("m2.action_vocabulary", "m2.action_vocabulary.oracle", False)
    b_key = slot_member("m2.execute_dto", "m2.execute_dto.oracle", True)

    def remove_refs(plan, keys):
        batches = []
        for batch in plan.batches:
            members = tuple(r for r in batch.members if (r.family_id, r.member_id) not in keys)
            if members:
                changed = replace(batch, members=members)
                batches.append(replace(changed, id=_batch_identity(changed)))
        return with_batches(plan, tuple(batches))

    assert a_key in expected_gate_providers(catalog, ordinary)
    missing_a = remove_refs(ordinary, {a_key})
    with pytest.raises(ContractError, match="do not exactly cover required evidence"):
        validate_development_plan(missing_a, catalog)

    # Losing the downstream Family must still expose its actual A consumer to E2. The
    # consumer is one the committed map names for `path` and the action-vocabulary
    # Family runs, chosen from the map, not pinned.
    consumers = committed_consumer_map(reference().root)
    require_plan_completeness(ordinary, catalog, consumers, (path,), product_root=reference().root)

    def runners(test):
        return {r.family_id for batch in ordinary.batches for r in batch.members
                if any(test == s.partition("::")[0] or test.startswith(s.partition("::")[0].rstrip("/") + "/")
                       for s in catalog.declaration(r.family_id, "member", r.member_id).product_selectors)}
    consumer = next(test for test in sorted(consumers.modules[path]["tests"])
                    if "m2.action_vocabulary" in runners(test) and not test.startswith("os_organism/M2/flow/"))
    lost = runners(consumer)
    assert lost and "m2.action_vocabulary" in lost
    missing_downstream = remove_refs(ordinary, {(r.family_id, r.member_id)
        for batch in ordinary.batches for r in batch.members if r.family_id in lost})
    missing_downstream = with_batches(missing_downstream, missing_downstream.batches,
        family_ids=tuple(fid for fid in ordinary.family_ids if fid not in lost),
        triggered_family_ids=tuple(fid for fid in ordinary.triggered_family_ids if fid not in lost))
    with pytest.raises(ContractError, match="CONSUMER_NOT_RUN: " + consumer):
        require_plan_completeness(missing_downstream, catalog, consumers, (path,), product_root=reference().root)

    global_plan = plan_development(changeset(catalog, snapshot_entry("os_organism/new_unknown.py")),
                                   catalog, product_root=reference().root)
    assert_gate_bindings(catalog, global_plan, substitute=True)
    full = next(batch for batch in global_plan.batches if batch.provider == "full_pytest")
    changed = replace(full, members=full.members + (MemberRef(*b_key),))
    changed = replace(changed, id=_batch_identity(changed))
    false_full = with_batches(global_plan, tuple(changed if b.id == full.id else b for b in global_plan.batches))
    with pytest.raises(ContractError, match="binds marker-exempt member"):
        validate_development_plan(false_full, catalog)

    t3 = integration_selection(changeset(catalog, snapshot_entry("os_organism/M2/dtos/ui/execute.py")), catalog)
    assert_gate_bindings(catalog, t3)
    assert b_key in expected_gate_providers(catalog, t3)
    results = []
    for label, plan, key in (("ordinary A", ordinary, a_key), ("mandatory T3 B", t3, b_key)):
        batch = next(b for b in plan.batches if any((r.family_id, r.member_id) == key for r in b.members))
        selected_ref = next(r for r in batch.members if (r.family_id, r.member_id) == key)
        scoped = replace(batch, members=(selected_ref,))
        scoped = replace(scoped, id=_batch_identity(scoped))
        selector = key[1].partition(":")[2]
        nodes = collect_consumers(reference().root, reference().python, (selector,))[selector]
        assert nodes
        trace = NodeTrace(TraceSession(0, 1), {n.nodeid: NodeRecord("passed", 1) for n in nodes}, (), {})
        assert member_coverage_refusals(trace, scoped, catalog=catalog, plan=plan) == []
        mutants = [(trace._replace(nodes={}), "no pytest node"),
                   (trace._replace(nodes={n.nodeid: NodeRecord("skipped", 1) for n in nodes}), "only SKIPPED")]
        if label == "mandatory T3 B":
            mutants.append((trace._replace(nodes={}, deselected={n.nodeid: ("tier_b",) for n in nodes}), "SILENTLY_DESELECTED"))
        for mutant, error in mutants:
            refusals = member_coverage_refusals(mutant, scoped, catalog=catalog, plan=plan)
            assert any(error in refusal for refusal in refusals), (label, error, refusals)
            results.append((label, error, refusals))
    (tmp_path / "gate-refusals.txt").write_text(repr(results), encoding="utf-8")


# BL-178 WO-1a-A. Every required member measured wholly tier_b on the product
# candidate (0 nodes under -m "not tier_b"), with a production producer that
# triggers its Family. Literal, so a catalog edit cannot move both sides.
#: Family -> (producer, the slots holding its wholly-tier_b evidence). BL-182 WO-4-C:
#: slots, not files; the members are what the fixture candidate resolves for them.
WHOLLY_B_SLOTS = {
    "s1.http_projection": ("os_organism/EC/file_service/adapters/http_endpoints_fileops.py", (
        "s1.http_projection.oracle",)),
    "s1.mcp_projection": ("os_organism/EC/file_service/adapters/mcp_adapter.py", (
        "s1.mcp_projection.oracle", "s1.mcp_projection.oracle.refusal")),
    "s1.ui_dto_response_shape": ("os_organism/EC/file_service/dtos/ui/governance.py", (
        "s1.ui_dto_response_shape.oracle",)),
    "shared.tool_catalog_contract": ("os_organism/EC/contracts/capability_manifest.py", (
        "shared.tool_catalog_contract.wiring",)),
}


def development_coverage_refusals(catalog, plan, family_id):
    """E4 over the Family's bound members, fed a trace built from real collection:
    a tier_b node is what -m "not tier_b" deselects, every other node passes."""
    from os_devinfra.quality.consumer_nodes import collect_consumers
    from os_devinfra.quality.member_coverage import (
        PYTEST_FAMILY_PROVIDERS,
        NodeRecord,
        NodeTrace,
        TraceSession,
        member_coverage_refusals,
        selector_matches_nodeid,
    )
    refusals = []
    for batch in plan.batches:
        refs = tuple(r for r in batch.members if r.family_id == family_id)
        if batch.provider not in PYTEST_FAMILY_PROVIDERS or not refs:
            continue
        selectors = [s for r in refs for s in catalog.declaration(family_id, "member", r.member_id).product_selectors]
        collected = collect_consumers(reference().root, reference().python,
                                      {s.partition("::")[0] for s in selectors})
        nodes, deselected = {}, {}
        for node in (n for rows in collected.values() for n in rows):
            if any(selector_matches_nodeid(s, node.nodeid) for s in selectors):
                if "tier_b" in node.markers:
                    deselected[node.nodeid] = ("tier_b",)
                else:
                    nodes[node.nodeid] = NodeRecord("passed", 0.0)
        trace = NodeTrace(TraceSession(0, 1), nodes, (), deselected)
        refusals += member_coverage_refusals(trace, replace(batch, members=refs), catalog=catalog, plan=plan)
    return refusals


def test_a_tier_b_only_slot_of_the_reference_candidate_is_bound_at_t3_only():
    # BL-182 A1: C1's wholly-tier_b members are the reference candidate's tagged
    # tests, so no path is pinned: every member of a slot its cohort record names
    # tier_b-only binds at T3 alone and is absent from a T1 plan of a UI change.
    from os_devinfra.quality.contracts import member_is_bound
    candidate = reference_catalog(execution_context())
    record = next(r for r in candidate.cohorts if r.cohort == "C1")
    assert record.tier_b_only_slots, "the reference candidate tags a wholly-tier_b slot"
    from os_devinfra.quality.proof_slots import SLOTS
    families = {f for slot in SLOTS if slot.id in record.tier_b_only_slots for f in slot.families}
    plan = plan_development(changeset(candidate, snapshot_entry("os_organism/EC/ui/index.html")), candidate,
                            product_root=reference().root)
    planned = {(r.family_id, r.member_id) for b in plan.batches for r in b.members}
    for family_id in sorted(families):
        tier_b = [m for m in candidate.family(family_id).members if "tier_b" in m.deselected_markers]
        assert tier_b, family_id
        for member in tier_b:
            assert [g for g in GateLevel if member_is_bound(member, family_triggered=True, gate=g)] == [GateLevel.T3]
            assert (family_id, member.id) not in planned


@pytest.mark.parametrize("family_id", sorted(WHOLLY_B_SLOTS))
def test_wholly_b_member_leaves_development_batches_and_stays_at_t3(catalog, family_id):
    from tests.catalog_support import slot_member_ids
    producer, slots = WHOLLY_B_SLOTS[family_id]
    family = catalog.family(family_id)
    in_slots = set().union(*(slot_member_ids(family_id, slot) for slot in slots))
    expected = {m.id for m in family.members if m.id in in_slots and m.required and "tier_b" in m.deselected_markers}
    assert expected, (family_id, slots)
    actual_tier_b_nodes(catalog, [(family_id, m) for m in family.members if m.id in expected])
    change = changeset(catalog, snapshot_entry(producer))
    plan = plan_development(change, catalog, product_root=reference().root)
    bound = {r.member_id for b in plan.batches for r in b.members if r.family_id == family_id}
    assert bound and bound.isdisjoint(expected), bound
    assert development_coverage_refusals(catalog, plan, family_id) == []
    t3 = integration_selection(change, catalog)
    assert expected <= {r.member_id for b in t3.batches for r in b.members if r.family_id == family_id}

    # The check stays alive: the same member untagged is bound and refused again.
    untagged = replace(family, members=tuple(
        replace(m, deselected_markers=()) if m.id in expected else m for m in family.members))
    stale = replace(catalog, families=tuple(untagged if f.id == family_id else f for f in catalog.families))
    refused = development_coverage_refusals(
        stale, plan_development(changeset(stale, snapshot_entry(producer)), stale,
                                product_root=reference().root), family_id)
    assert len(refused) == 1 and "reported no pytest node" in refused[0]
    assert all(member_id in refused[0] for member_id in expected), refused


# --- BL-182 WO-8-B (PL R1-R3, R7): a changed executable test module ------------
#
# On the reference candidate's own catalog and map (F182-05). The modules are
# picked by what the catalog says about them, never by a pinned Product path.

def _r1_inputs():
    from os_devinfra.quality.planner import committed_consumer_map
    catalog = reference_catalog(execution_context())
    return catalog, product_catalog(catalog), committed_consumer_map(reference().root)


def _r1_modules():
    """(path -> (executing Families, nodes)) of every module R1 plans, from the candidate's inventory."""
    from os_devinfra.quality.planner import executable_test_families
    from tests.catalog_support import reference_inventory
    _catalog, view, consumers = _r1_inputs()
    nodes: dict = {}
    for node in reference_inventory().python:
        nodes.setdefault(node.nodeid.partition("::")[0], []).append(node)
    out = {}
    for path, rows in sorted(nodes.items()):
        families = executable_test_families(view, consumers, path)
        if families is not None:
            out[path] = (families, rows)
    return out


def _pick(predicate):
    _catalog, view, _consumers = _r1_inputs()
    found = next((path for path, (families, rows) in _r1_modules().items() if predicate(view, path, families, rows)), None)
    assert found, "the reference candidate has no module of this kind"
    return found


def _incomplete_only(view, path, families, rows):
    # Executed only by INCOMPLETE Families of a complete owner: a hand trigger swept the owner.
    from os_devinfra.quality import EdgeQuality
    return (all(view.family(f).edge_quality is EdgeQuality.INCOMPLETE for f in families)
            and not any(r.tier_b for r in rows) and view.owner_for_path(path) in ("S1", "M2"))


def _foreign(view, path, families, rows):
    return not any(r.tier_b for r in rows) and any(view.family(f).owner != view.owner_for_path(path) for f in families)


def _wholly_tier_b(view, path, families, rows):
    return all(r.tier_b for r in rows)


def _r1_plan(*entries):
    catalog, _view, _consumers = _r1_inputs()
    return plan_development(changeset(catalog, *entries), catalog, product_root=reference().root)


@pytest.mark.parametrize("kind", ["incomplete-only", "foreign-owner"])
def test_a_changed_test_module_plans_t1_with_the_families_that_execute_it(kind):
    path = _pick(_incomplete_only if kind == "incomplete-only" else _foreign)
    families, _rows = _r1_modules()[path]
    plan = _r1_plan(snapshot_entry(path))
    assert (plan.requested_gate, plan.reasons) == (GateLevel.T1, ()), path
    assert families <= set(plan.family_ids) and families <= set(plan.triggered_family_ids), path
    assert families <= {r.family_id for b in plan.batches for r in b.members}, path


def test_a_module_another_test_imports_keeps_todays_rules():
    # R2: the same module, once anything uses it, is no longer planned by its
    # executing Families.
    from os_devinfra.quality.planner import executable_test_families
    path = _pick(_incomplete_only)
    catalog, view, consumers = _r1_inputs()

    def with_row(module, row):
        rows = dict(consumers.modules)
        rows[module] = row
        return ConsumerMap(rows, consumers.executed, consumers.distributions, consumers.plugins, consumers.unowned)
    importer = path.rsplit("/", 1)[0] + "/test_wo8b_importer.py"
    imported = with_row(path, {"production": (), "providers": (), "tests": (importer,)})
    assert executable_test_families(view, imported, path) is None
    providing = with_row("os_organism/wo8b_any.py", {"production": (), "providers": (path,), "tests": ()})
    assert executable_test_families(view, providing, path) is None
    assert executable_test_families(view, ConsumerMap.unavailable(), path) is None
    assert executable_test_families(view, consumers, path.rsplit("/", 1)[0] + "/conftest.py") is None
    plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, consumers=imported,
                            product_root=reference().root)
    assert plan.requested_gate is GateLevel.T2 and ReasonCode.INCOMPLETE_EDGE in {r.code for r in plan.reasons}


def test_a_test_edit_never_lowers_the_gate_a_production_path_demands():
    # R2: per path. With a test edit beside it, a production statement keeps its
    # gate, its reasons and its Families.
    path = _pick(_incomplete_only)
    _catalog, view, consumers = _r1_inputs()
    owner = view.owner_for_path(path)
    production = next(p for p in sorted(consumers.modules)
                      if not p.rsplit("/", 1)[-1].startswith("test_") and view.owner_for_path(p) == owner
                      and _r1_plan(snapshot_entry(p)).requested_gate is GateLevel.T2)
    alone = _r1_plan(snapshot_entry(production))
    both = _r1_plan(snapshot_entry(production), snapshot_entry(path))
    assert both.requested_gate is alone.requested_gate is GateLevel.T2
    assert set(alone.reasons) <= set(both.reasons) and set(alone.family_ids) <= set(both.family_ids)


def test_a_rename_plans_like_its_new_path_and_an_unpaired_delete_sweeps():
    path = _pick(_incomplete_only)
    gone = path.rsplit("/", 1)[0] + "/test_wo8b_old_name.py"
    renamed = _r1_plan(snapshot_entry(path, kind=ChangeKind.RENAMED, area=SnapshotArea.INDEX, old_path=gone))
    assert (renamed.requested_gate, renamed.reasons) == (GateLevel.T1, ()), path
    # The same old path deleted on its own is the owner sweep it was.
    deleted = _r1_plan(snapshot_entry(gone, kind=ChangeKind.DELETED))
    assert deleted.requested_gate is GateLevel.T2
    assert [(r.code, r.affected_surface) for r in deleted.reasons] == [(ReasonCode.INCOMPLETE_EDGE, gone)]


def test_a_new_untagged_test_module_runs_through_its_owner_residual_at_t1():
    path = _pick(_incomplete_only).rsplit("/", 1)[0] + "/test_wo8b_brand_new.py"
    _catalog, view, _consumers = _r1_inputs()
    residual = next(f.id for f in view.families if f.id.endswith(".residual_tests") and f.owner == view.owner_for_path(path))
    plan = _r1_plan(snapshot_entry(path, kind=ChangeKind.UNTRACKED, area=SnapshotArea.UNTRACKED))
    assert (plan.requested_gate, plan.reasons) == (GateLevel.T1, ()), path
    assert residual in plan.family_ids and residual in {r.family_id for b in plan.batches for r in b.members}
    # Where no Family runs the folder, R1 has nothing to plan it by.
    from os_devinfra.quality.planner import executable_test_families
    assert executable_test_families(view, _consumers, path) == {residual}
    assert executable_test_families(view, _consumers, "os_organism/wo8b_nowhere/test_wo8b_brand_new.py") is None


def test_a_changed_test_module_whose_nodes_do_not_run_is_refused():
    # R3. The plan R1 builds runs every gate-runnable node of the module; the same
    # plan without the executing Families' members is CHANGED_TEST_NOT_RUN.
    from dataclasses import replace as dataclass_replace
    from types import SimpleNamespace

    from os_devinfra.quality.planner import plan_completeness_refusals
    path = _pick(_incomplete_only)
    catalog, _view, consumers = _r1_inputs()
    families, _rows = _r1_modules()[path]
    plan = _r1_plan(snapshot_entry(path))
    assert plan_completeness_refusals(plan, catalog, consumers, [path], product_root=reference().root,
                                      changed_tests=[path]) == []
    # What E2 reads of a plan, with the executing Families' members taken out.
    damaged = SimpleNamespace(
        requested_gate=plan.requested_gate, lifecycle=plan.lifecycle, family_ids=plan.family_ids,
        triggered_family_ids=plan.triggered_family_ids, batches=tuple(
            dataclass_replace(b, members=tuple(r for r in b.members if r.family_id not in families))
            for b in plan.batches if any(r.family_id not in families for r in b.members)))
    refusals = plan_completeness_refusals(damaged, catalog, consumers, [path], product_root=reference().root,
                                          changed_tests=[path])
    assert any(r.startswith(f"CHANGED_TEST_NOT_RUN: {path}") for r in refusals), refusals


def test_a_wholly_tier_b_module_is_stated_not_refused():
    # R3, tier rules untouched: at T1 none of its nodes is runnable, so none is missing.
    from os_devinfra.quality.planner import plan_completeness_refusals
    path = _pick(_wholly_tier_b)
    catalog, _view, consumers = _r1_inputs()
    plan = _r1_plan(snapshot_entry(path))
    assert plan.requested_gate is GateLevel.T1, path
    assert plan_completeness_refusals(plan, catalog, consumers, [path], product_root=reference().root,
                                      changed_tests=[path]) == []


def _covers(selector, path):
    return selector == path or path.startswith(selector.rstrip("/") + "/")


def _narrowed(catalog, path, families, first):
    """`catalog` with each executing Family's selector covering `path` (its file or its
    root) cut to node `first` -- in memory only, the rest of the root goes with it."""
    from dataclasses import replace as dataclass_replace
    cut = {d.key for d in catalog.repository_selectors
           if d.kind == "member" and d.family_id in families and any(_covers(s, path) for s in d.product_selectors)}
    assert cut, path
    return dataclass_replace(catalog, repository_selectors=tuple(
        dataclass_replace(d, product_selectors=tuple(first if _covers(s, path) else s for s in d.product_selectors))
        if d.key in cut else d for d in catalog.repository_selectors))


@pytest.mark.parametrize("has_residual", [True, False])
def test_unrun_nodes_of_a_changed_module_expand_to_the_residual_or_refuse(has_residual):
    # R7: uncertainty expands coverage. Executing Families that run only part of the
    # module pull in its owner's residual once; an owner without one refuses.
    catalog, _view, _consumers = _r1_inputs()

    def eligible(view, path, families, rows):
        owner = view.owner_for_path(path)
        residual = any(f.id.endswith(".residual_tests") and f.owner == owner for f in view.families)
        return (residual is has_residual and not any(r.tier_b for r in rows) and len(rows) > 2
                and all(view.family(f).owner == owner and not f.endswith(".residual_tests") for f in families)
                and any(d.kind == "member" and d.family_id in families
                        and any(_covers(s, path) for s in d.product_selectors) for d in catalog.repository_selectors))
    path = _pick(eligible)
    families, rows = _r1_modules()[path]
    narrowed = _narrowed(catalog, path, families, sorted(r.nodeid for r in rows)[0])
    change = changeset(narrowed, snapshot_entry(path))
    if has_residual:
        plan = plan_development(change, narrowed, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1, path
        assert {f for f in plan.family_ids if f.endswith(".residual_tests")}, path
    else:
        with pytest.raises(ContractError, match="CHANGED_TEST_NOT_RUN"):
            plan_development(change, narrowed, product_root=reference().root)


# --- BL-182 WO-8-B (PL R5, R3): stated, not selected ----------------------------

def _entries(*pairs):
    return tuple(snapshot_entry(path, kind=kind, area=SnapshotArea.UNTRACKED if kind is ChangeKind.UNTRACKED
                                else SnapshotArea.WORKTREE) for path, kind in pairs)


def test_a_new_production_module_no_family_binds_is_reported_and_changes_nothing():
    from os_devinfra.quality.planner import (
        _bounds_surface,
        unbound_new_production_files,
    )
    catalog, view, _consumers = _r1_inputs()
    owner_dir = _pick(_incomplete_only).rsplit("/tests/", 1)[0]
    new = owner_dir + "/wo8b_new_module.py"
    assert not any(_bounds_surface(f, new) for f in view.families)
    bound = next(t for f in view.families for t in f.triggers
                 if t.endswith(".py") and not t.startswith("**/") and not t.rsplit("/", 1)[-1].startswith("test_"))
    change = changeset(catalog, *_entries((new, ChangeKind.UNTRACKED), (bound, ChangeKind.ADDED),
                                          (owner_dir + "/tests/test_wo8b_new.py", ChangeKind.UNTRACKED),
                                          (owner_dir + "/tests/conftest.py", ChangeKind.ADDED),
                                          (owner_dir + "/wo8b_modified_only.py", ChangeKind.MODIFIED)))
    # In the same change, a path a Family binds, tests and modifications are not reported.
    assert unbound_new_production_files(catalog, change) == (new,)


_MARKER_PACKAGE = "os_organism/Epoptis/wo3g_package"


@pytest.mark.parametrize(("name", "source", "reported"), [
    # BL-205 WO-3-G (PL E-13): a pure package marker declares nothing to prove.
    ("__init__.py", "", False),
    ("__init__.py", '"""A package."""\n', False),
    ("__init__.py", '"""A package."""\n\n__version__ = "0.1.0"\n', False),
    # Anything else stays reported, and so does source that does not parse.
    ("__init__.py", "import os\n", True),
    ("__init__.py", "print()\n", True),
    ("__init__.py", "__path__ = []\n", True),
    ("__init__.py", "os.x = 1\n", True),
    ("__init__.py", "x[0] = 1\n", True),
    ("__init__.py", "__all__ = []\n", True),
    ("__init__.py", "X = 1\n", True),
    ("__init__.py", '__version__: str = "0.1.0"\n', True),
    ("__init__.py", "def (:\n", True),
    ("marker.py", '"""A package."""\n\n__version__ = "0.1.0"\n', True),
], ids=["empty", "docstring", "docstring-version", "import", "call", "path", "attribute-target",
        "subscript-target", "all", "other-name", "annotated", "syntax-error", "not-init"])
def test_r5_exempts_only_pure_package_markers(catalog, tmp_path, name, source, reported):
    from os_devinfra.quality.planner import (
        _bounds_surface,
        unbound_new_production_files,
    )
    path = f"{_MARKER_PACKAGE}/{name}"
    view = product_catalog(catalog)
    assert not any(_bounds_surface(f, path) for f in view.families)
    content = source.encode()
    (tmp_path / _MARKER_PACKAGE).mkdir(parents=True)
    (tmp_path / path).write_bytes(content)
    entry = SnapshotEntry(path=path, area=SnapshotArea.UNTRACKED, kind=ChangeKind.UNTRACKED,
                          content_digest=digest_content(content), file_mode="100644")
    found = unbound_new_production_files(catalog, changeset(catalog, entry), tmp_path)
    assert found == ((path,) if reported else ())


@pytest.mark.parametrize(("staged", "worktree", "reported"), [
    ('"""A package."""\n', "import os\n", False),
    ('"""A package."""\n', None, False),
    ("import os\n", '"""A package."""\n', True),
], ids=["marker-staged-worktree-edited", "marker-staged-worktree-deleted", "import-staged-worktree-marker"])
def test_r5_judges_a_staged_init_by_its_index_blob(catalog, tmp_path, staged, worktree, reported):
    # The planned version of a staged entry is the index blob, as `comment_only_paths` reads it.
    import subprocess
    from os_devinfra.quality.planner import unbound_new_production_files

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "core.autocrlf=false", *args], check=True,
                       capture_output=True)
    path = f"{_MARKER_PACKAGE}/__init__.py"
    git("init", "-q")
    (tmp_path / _MARKER_PACKAGE).mkdir(parents=True)
    (tmp_path / path).write_bytes(staged.encode())
    git("add", "--", path)
    if worktree is None:
        (tmp_path / path).unlink()
    else:
        (tmp_path / path).write_bytes(worktree.encode())
    entry = SnapshotEntry(path=path, area=SnapshotArea.INDEX, kind=ChangeKind.ADDED,
                          content_digest=digest_content(staged.encode()), file_mode="100644")
    found = unbound_new_production_files(catalog, changeset(catalog, entry), tmp_path)
    assert found == ((path,) if reported else ())


def test_the_report_reaches_the_qualification_result_and_leaves_the_selection():
    from os_devinfra.quality.qualification import qualify_development
    catalog, _view, consumers = _r1_inputs()
    new = _pick(_incomplete_only).rsplit("/tests/", 1)[0] + "/wo8b_new_module.py"
    reported = qualify_development(changeset(catalog, *_entries((new, ChangeKind.UNTRACKED))), catalog,
                                   product_root=reference().root, consumers=consumers)
    assert [n for n in reported.notes if new in n and "PL R5" in n], reported.notes
    assert reported.to_dict()["notes"] == list(reported.notes)


def test_a_wholly_tier_b_changed_module_is_stated():
    from os_devinfra.quality.planner import plan_notes
    catalog, _view, consumers = _r1_inputs()
    path = _pick(_wholly_tier_b)
    runnable = _pick(_incomplete_only)
    notes = plan_notes(catalog, consumers, changeset(catalog, snapshot_entry(path), snapshot_entry(runnable)),
                       reference().root)
    assert [n for n in notes if path in n and "tier_b" in n], notes
    assert not [n for n in notes if runnable in n], notes


def _t3_note_fields(note):
    """`T3-only <kind> family=.. provider=.. world=.. nodes=.. | <tail>` -> (kind, fields, tail)."""
    head, _bar, tail = note.partition(" | ")
    kind, *pairs = head.removeprefix("T3-only ").split(" ")
    return kind, dict(pair.split("=", 1) for pair in pairs), tail.split(" ")


def _tier_b_by_selectors(world, selectors):
    """Brute force: (all, tier_b) inventory node ids of `world` the selectors pick."""
    from os_devinfra.quality.member_coverage import selector_matches_nodeid
    from tests.catalog_support import fixture_inventory
    picked = [n for n in fixture_inventory().python if n.world == world
              and any(selector_matches_nodeid(s, n.nodeid) for s in selectors)]
    return {n.nodeid for n in picked}, {n.nodeid for n in picked if n.tier_b}


def test_a_t1_plan_names_its_t3_only_members_and_tier_b_nodes(catalog):
    """BL-206 AP-B2 (AC12): what T1 defers to T3 is printed, ready for a T0 run.

    Failure mechanism: T1/T2 run `-m "not tier_b"` and skip wholly tier_b
    members, so without these lines the first run of that evidence is the
    terminal T3. Oracle: the declarations and the inventory, not member_is_bound.
    """
    from os_devinfra.quality.planner import t3_evidence_notes
    from tests.catalog_support import fixture_inventory
    plan = plan_development(changeset(catalog, snapshot_entry("os_organism/EC/file_service/path_resolver.py")),
                            catalog, product_root=reference().root)
    assert plan.requested_gate is GateLevel.T1
    notes = t3_evidence_notes(catalog, plan, fixture_inventory())
    assert notes == t3_evidence_notes(catalog, plan, fixture_inventory())
    parsed = [_t3_note_fields(note) for note in notes]
    world_of = {"pytest_assessment": "assessment"}
    expected = sorted(
        (family_id, member.provider, world_of.get(member.provider, "root"),
         tuple(sorted(catalog.declaration(family_id, "member", member.id).product_selectors)))
        for family_id in plan.family_ids for member in catalog.family(family_id).members
        if member.required and member.deselected_markers == ("tier_b",))
    assert expected, "the reference candidate selects no wholly tier_b member here"
    members = [(f["family"], f["provider"], f["world"], tuple(tail)) for kind, f, tail in parsed if kind == "member"]
    assert sorted(members) == expected
    for kind, fields, tail in parsed:
        if kind == "member":
            assert int(fields["nodes"]) == len(_tier_b_by_selectors(fields["world"], tail)[0])
    inside = [(f, tail) for kind, f, tail in parsed if kind == "tier_b"]
    assert inside and [kind for kind, _f, _t in parsed] == ["member"] * len(members) + ["tier_b"] * len(inside)
    for fields, tail in inside:
        assert tail[-2:] == ["-m", "tier_b"]
        _all, tier_b = _tier_b_by_selectors(fields["world"], tail[:-2])
        assert int(fields["nodes"]) == len(tier_b) > 0
        family = catalog.family(fields["family"])
        run = {s for m in family.members if m.required and "tier_b" not in m.deselected_markers
               and m.provider == fields["provider"]
               for s in catalog.declaration(family.id, "member", m.id).product_selectors}
        assert set(tail[:-2]) <= run


def test_a_global_plan_states_t3_only_counts_and_lists_nothing(catalog):
    from os_devinfra.quality.planner import t3_evidence_notes
    from tests.catalog_support import fixture_inventory
    plan = plan_development(changeset(catalog, snapshot_entry("pytest.ini")), catalog, product_root=reference().root)
    assert plan.requested_gate is GateLevel.T2 and batches_for(plan, "full_pytest")
    notes = t3_evidence_notes(catalog, plan, fixture_inventory())
    assert notes and all(n.startswith("T3-only evidence (GLOBAL plan, counts only) provider=")
                         and n.endswith("the terminal T3 runs all of it") and " | " not in n for n in notes), notes
    keys = [n.split(" provider=", 1)[1].split(" deferred_members=", 1)[0] for n in notes]
    assert keys == sorted(set(keys))
    assert "pytest world=root" in keys
    # PM2 B2a-01: the counts themselves, against a brute-force read of the
    # declarations, the member markers and the inventory. A node that deferred
    # members of several Families select is one node (tests/catalog_support.py
    # ec_ui.router_launch.wiring is selected for ec_ui.behavior and ec_ui.runtime).
    from os_devinfra.quality.member_coverage import selector_matches_nodeid
    nodes = fixture_inventory().python

    def picked(world, selectors):
        return {n.nodeid: n.tier_b for n in nodes if n.world == world
                and any(n.nodeid.startswith(s) and selector_matches_nodeid(s, n.nodeid) for s in selectors)}

    triggered = set(plan.triggered_family_ids)
    expected: dict = {}
    for family_id in plan.family_ids:
        for member in catalog.family(family_id).members:
            markers = set(member.deselected_markers)
            claimed = member.required and (family_id in triggered or not markers & {"live", "process"})
            declaration = catalog.declaration(family_id, "member", member.id)
            product = declaration.world == "product-candidate"
            world = ("node" if member.provider == "node_test" else
                     "assessment" if member.provider == "pytest_assessment" else "root") if product else declaration.world
            row = expected.setdefault((member.provider, world), [0, set(), set()])
            if claimed and "tier_b" in markers:
                row[0] += 1
                if world in ("root", "assessment"):
                    row[1].update(picked(world, declaration.product_selectors))
            elif claimed and product and member.provider in ("pytest", "pytest_elevated", "pytest_assessment"):
                row[2].update(n for n, is_b in picked(world, declaration.product_selectors).items() if is_b)
    expected = {f"{provider} world={world}": (members, len(member_nodes), len(b_nodes))
                for (provider, world), (members, member_nodes, b_nodes) in expected.items()
                if members or b_nodes}
    observed = {}
    for key, note in zip(keys, notes):
        fields = dict(pair.split("=", 1) for pair in note.split(";")[0].split(" ") if "=" in pair)
        observed[key] = (int(fields["deferred_members"]), int(fields["member_nodes"]),
                         int(fields["tier_b_nodes_in_run_members"]))
    assert observed == expected
