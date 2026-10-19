"""Adversarial tests for the deterministic development Evidence Planner."""

from __future__ import annotations

from tests.product_reference import reference

from dataclasses import replace

import pytest

from gepetto_devinfra.quality import (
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
    representative_catalog,
    serialize,
)
from gepetto_devinfra.quality.catalog_devinfra import DECLARED_DOCUMENTATION
from gepetto_devinfra.quality.planner import ConsumerMap
from tests.quality import (
    assert_global_substitution_shape,
    marker_exempt_members,
    planned_with_additions,
)


def execution_context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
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
    return representative_catalog(execution_context())


def reason_pairs(plan):
    return tuple((reason.code, reason.affected_surface) for reason in plan.reasons)


def batches_for(plan, provider: str):
    return tuple(batch for batch in plan.batches if batch.provider == provider)


def with_complete_boundary(catalog: EvidenceCatalog, owner: str) -> EvidenceCatalog:
    return EvidenceCatalog(
        1,
        catalog.families,
        catalog.provider_contexts,
        tuple(
            replace(boundary, complete=True) if boundary.owner == owner else boundary
            for boundary in catalog.owner_boundaries
        ),
        catalog.irrelevant_surfaces,
        catalog.machine_consumed_documents,
    )


class TestBoundedSelection:
    def test_bounded_mapped_change_is_t1(self, catalog):
        change = changeset(catalog, snapshot_entry("Gepetto/EC/file_service/path_resolver.py"))
        plan = plan_development(change, catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.lifecycle is PlanLifecycle.DEVELOPMENT
        # BL-147 AP-4 WO-4-C (PL R1, F-C): plus the Families running the module's
        # other direct test consumers -- nine, of which the Family ran one.
        assert plan.family_ids == planned_with_additions(
            catalog, {"s1.workspace_path_containment"}, "Gepetto/EC/file_service/path_resolver.py",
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
        # 5 -> 6 at BL-084 AP-3: the governed-Move suite joined as an ORACLE,
        # `path_resolver.py` having gained the link-leaf rule it asserts. The
        # count is a consequence of the membership assertion above, kept
        # explicit so a member arriving or leaving has to be noticed here.
        assert sum(
            ref.family_id == "s1.workspace_path_containment"
            for batch in plan.batches for ref in batch.members
        ) == 6

    def test_multiple_bounded_families_form_complete_union_without_duplicates(self, catalog):
        change = changeset(
            catalog,
            snapshot_entry("Gepetto/EC/file_service/path_resolver.py"),
            snapshot_entry("Gepetto/E3/devtools/provenance.py"),
            snapshot_entry("Gepetto/EC/file_service/tests/test_path_resolver.py"),
        )
        plan = plan_development(change, catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: the third path is a `test_*.py`, so the ownership
        # ratchet joins the union. Still bounded, still no duplicates, which is
        # what this test is for.
        declared = ("dev.lane_provenance", "dev.ownership_ratchet", "s1.workspace_path_containment")
        assert plan.family_ids == planned_with_additions(
            catalog, declared,
            "Gepetto/EC/file_service/path_resolver.py", "Gepetto/E3/devtools/provenance.py",
            "Gepetto/EC/file_service/tests/test_path_resolver.py",
        )
        references = [
            (ref.family_id, ref.member_id) for batch in plan.batches for ref in batch.members
            if ref.family_id in declared
        ]
        assert references == [
            ("dev.lane_provenance",
             "pytest:Gepetto/E3/devtools/tests/test_provenance.py"),
            # BL-138 AP-10 WO-B. One member, and it is the ratchet's own oracle:
            # the Family it belongs to proves ownership of collected nodes, so a
            # changeset naming a `test_*.py` binds it too.
            # BL-147 AP-3 (F-3): the import-boundary checker is the ratchet's
            # second member, so a test-module edit runs it too.
            ("dev.ownership_ratchet",
             "pytest:Gepetto/E3/devtools/tests/test_import_boundaries.py"),
            ("dev.ownership_ratchet",
             "pytest:Gepetto/E3/devtools/tests/test_ownership_ratchet.py"),
        ] + [
            ("s1.workspace_path_containment", member.id)
            for member in sorted(
                catalog.family("s1.workspace_path_containment").members,
                key=lambda item: item.id,
            )
        ]
        everything = [(r.family_id, r.member_id) for batch in plan.batches for r in batch.members]
        assert len(everything) == len(set(everything))
        assert len(batches_for(plan, "pytest")) == 1

    def test_known_irrelevant_neighbor_selects_no_extra_family(self, catalog):
        plan = plan_development(changeset(
            catalog,
            snapshot_entry("Gepetto/EC/file_service/path_resolver.py"),
            snapshot_entry("Gepetto/EC/file_service/access-service-factsheet.md"),
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        # The prose neighbour adds nothing; the resolver adds its consumers.
        assert plan.family_ids == planned_with_additions(
            catalog, {"s1.workspace_path_containment"}, "Gepetto/EC/file_service/path_resolver.py",
        )


class TestContainment:
    def test_representative_incomplete_owner_boundary_uses_global_full_pytest(self, catalog):
        # E3, not S1: S1 earned `complete=True` in BL-147 AP-2, so E3 is the
        # representative incomplete owner now.
        path = "Gepetto/E3/devtools/legacy_internal.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert catalog.boundary("E3").complete is False
        full = batches_for(plan, "full_pytest")
        assert len(full) == 1
        assert_global_substitution_shape(catalog, plan)

    def test_custom_complete_owner_boundary_uses_owner_containment_without_full_pytest(
        self, catalog
    ):
        complete = with_complete_boundary(catalog, "S1")
        path = "Gepetto/EC/file_service/legacy_internal.py"
        plan = plan_development(changeset(complete, snapshot_entry(path)), complete, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        boundary = complete.boundary("S1")
        assert plan.family_ids == planned_with_additions(
            complete, boundary.blocking_family_ids + boundary.peer_family_ids, path,
        )
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert not batches_for(plan, "full_pytest")
        ordinary = batches_for(plan, "pytest")
        assert len(ordinary) == 1
        references = {
            (ref.family_id, ref.member_id) for batch in ordinary for ref in batch.members
        }
        expected = {
            (family_id, member.id)
            for family_id in plan.family_ids
            for member in complete.family(family_id).members
            if member.required and member.provider == "pytest"
        }
        assert references == expected

    def test_unmapped_path_uses_global_fallback(self, catalog):
        path = "Gepetto/new_unknown.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert set(plan.family_ids) == {family.id for family in catalog.families}
        assert reason_pairs(plan) == ((ReasonCode.UNMAPPED_CHANGED_PATH, path),)
        assert len(batches_for(plan, "full_pytest")) == 1
        full_references = {
            (ref.family_id, ref.member_id)
            for ref in batches_for(plan, "full_pytest")[0].members
        }
        # D24. Every required pytest member the full run really executes, and
        # only those: a member declaring a marker the run deselects is not a
        # member the run can stand in for, so it is subtracted here and proven
        # present on its own batch instead.
        expected_references = {
            (family.id, member.id)
            for family in catalog.families
            for member in family.members
            if member.required and member.provider == "pytest"
        } - marker_exempt_members(catalog)
        assert full_references == expected_references
        assert_global_substitution_shape(catalog, plan)

    def test_incomplete_shared_surface_is_bounded_by_its_consumers(self, catalog):
        """BL-147 AP-4 WO-4-C (design §3): the fallback's GLOBAL stood in for the
        consumers; the consumer map names them."""
        path = "Gepetto/EC/contracts/tool_catalog.py"
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert not batches_for(plan, "full_pytest")

    def test_incomplete_shared_surface_without_a_map_uses_global_fallback(self, catalog):
        path = "Gepetto/EC/contracts/tool_catalog.py"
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
            "triggers": ["Gepetto/mystery.py"],
            "edge_quality": "INCOMPLETE",
            "fallback": "OWNER:Mystery",
        }
        mystery = EvidenceFamily.from_dict(raw)
        custom = EvidenceCatalog(
            1,
            catalog.families + (mystery,),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        path = "Gepetto/mystery.py"
        plan = plan_development(changeset(custom, snapshot_entry(path)), custom, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.UNKNOWN_SEMANTIC_OWNER, path),)
        assert len(batches_for(plan, "full_pytest")) == 1

    @pytest.mark.parametrize(
        ("path", "code"),
        [
            ("pytest.ini", ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
            ("Gepetto/E3/quality/planner.py", ReasonCode.SHARED_GLOBAL_SURFACE),
            ("Gepetto/E3/quality/catalog.py", ReasonCode.CATALOG_CHANGE),
            ("Gepetto/E3/quality/catalog/new.py", ReasonCode.CATALOG_CHANGE),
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
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.ADDED,
                    area=SnapshotArea.INDEX,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.DELETED,
                    area=SnapshotArea.INDEX,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.UNTRACKED,
                    area=SnapshotArea.UNTRACKED,
                ),
                GateLevel.T1,
                None,
            ),
            (
                snapshot_entry(
                    "Gepetto/EC/file_service/path_resolver.py",
                    kind=ChangeKind.RENAMED,
                    area=SnapshotArea.INDEX,
                    old_path="Gepetto/EC/file_service/old_resolver.py",
                ),
                GateLevel.T2,
                "Gepetto/EC/file_service/old_resolver.py",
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
        path = "Gepetto/EC/file_service/adapters/new_adapter.py"
        plan = plan_development(changeset(catalog, snapshot_entry(
            path, kind=ChangeKind.ADDED, area=SnapshotArea.INDEX,
        )), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.INCOMPLETE_EDGE, path),)
        assert set(catalog.boundary("S1").blocking_family_ids) <= set(plan.family_ids)
        assert not batches_for(plan, "full_pytest")

    def test_structural_expansion_cannot_inherit_parent_completeness(self, catalog):
        """The fail-closed edge: under the incomplete E3 owner it still sweeps."""
        path = "Gepetto/E3/devtools/adapters/new_adapter.py"
        plan = plan_development(changeset(catalog, snapshot_entry(
            path, kind=ChangeKind.ADDED, area=SnapshotArea.INDEX,
        )), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert reason_pairs(plan) == ((ReasonCode.STRUCTURAL_EXPANSION, path),)
        assert set(plan.family_ids) == {family.id for family in catalog.families}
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
        first = snapshot_entry("Gepetto/z_unknown.py")
        second = snapshot_entry("pytest.ini")
        forward = plan_development(changeset(catalog, first, second), catalog, product_root=reference().root)
        reverse = plan_development(changeset(catalog, second, first), catalog, product_root=reference().root)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest
        assert reason_pairs(forward) == (
            (ReasonCode.GLOBAL_TEST_INFRA_CHANGE, "pytest.ini"),
            (ReasonCode.UNMAPPED_CHANGED_PATH, "Gepetto/z_unknown.py"),
        )

    def test_reordered_catalog_is_identical(self, catalog):
        reordered = EvidenceCatalog(
            1,
            tuple(reversed(catalog.families)),
            tuple(reversed(catalog.provider_contexts)),
            tuple(reversed(catalog.owner_boundaries)),
            tuple(reversed(catalog.irrelevant_surfaces)),
            tuple(reversed(catalog.machine_consumed_documents)),
        )
        assert reordered.digest == catalog.digest
        path = "Gepetto/EC/file_service/path_resolver.py"
        left = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        right = plan_development(changeset(reordered, snapshot_entry(path)), reordered, product_root=reference().root)
        assert serialize(left) == serialize(right)

    def test_catalog_mutation_changes_plan_identity(self, catalog):
        original = catalog.families[0]
        mutated_family = EvidenceFamily.from_dict(
            original.to_dict() | {"property": original.property + " Mutated."}
        )
        mutated = EvidenceCatalog(
            1,
            tuple(mutated_family if family.id == original.id else family for family in catalog.families),
            catalog.provider_contexts,
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        path = original.triggers[0]
        old_plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        new_plan = plan_development(changeset(mutated, snapshot_entry(path)), mutated, product_root=reference().root)
        assert catalog.digest != mutated.digest
        assert old_plan.plan_digest != new_plan.plan_digest

    def test_catalog_digest_mismatch_fails_closed(self, catalog):
        foreign = representative_catalog(replace(execution_context(), execution_owner="other"))
        change = changeset(catalog, snapshot_entry("Gepetto/E3/devtools/provenance.py"))
        with pytest.raises(ContractError, match="does not match"):
            plan_development(change, foreign, product_root=reference().root)

    def test_global_fallback_without_full_pytest_provider_fails_closed(self, catalog):
        without_full = EvidenceCatalog(
            1,
            catalog.families,
            tuple(
                context for context in catalog.provider_contexts
                if context.provider != "full_pytest"
            ),
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        with pytest.raises(ContractError, match="full_pytest"):
            plan_development(
                changeset(without_full, snapshot_entry("Gepetto/unmapped.py")),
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
        custom = EvidenceCatalog(
            1,
            tuple(changed_s1 if family.id == s1.id else family for family in catalog.families),
            catalog.provider_contexts + (
                ProviderContext("python_validator", execution_context()),
            ),
            catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        plan = plan_development(
            changeset(custom, snapshot_entry("Gepetto/unmapped.py")), custom,
            product_root=reference().root,
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "pytest_elevated", "python_validator", "node_test",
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
            EvidenceCatalog(
                1,
                catalog.families + (catalog.families[0],),
                catalog.provider_contexts,
                catalog.owner_boundaries,
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_duplicate_owner_path_prefix_authority_fails_closed(self, catalog):
        duplicate = OwnerBoundary(
            "OtherOwner",
            ("Gepetto/EC/file_service/",),
            ("shared.tool_catalog_contract",),
            (),
            True,
        )
        with pytest.raises(ContractError, match="duplicate authority"):
            EvidenceCatalog(
                1,
                catalog.families,
                catalog.provider_contexts,
                catalog.owner_boundaries + (duplicate,),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_unknown_family_metadata_fails_closed(self, catalog):
        raw = catalog.to_dict()
        raw["families"][0]["unexpected"] = True
        with pytest.raises(ContractError, match="unknown"):
            EvidenceCatalog.from_dict(raw)

    def test_development_planner_never_returns_t3(self, catalog):
        paths = (
            "Gepetto/EC/file_service/path_resolver.py",
            "Gepetto/EC/file_service/unknown.py",
            "Gepetto/unmapped.py",
        )
        plans = [
            plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
            for path in paths
        ]
        assert {plan.requested_gate for plan in plans} <= {GateLevel.T1, GateLevel.T2}
        assert all(plan.lifecycle is PlanLifecycle.DEVELOPMENT for plan in plans)


class TestPositiveDocumentation:
    @pytest.mark.parametrize("path", sorted(DECLARED_DOCUMENTATION))
    def test_declared_prose_has_no_product_evidence(self, catalog, path):
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.family_ids == plan.batches == plan.triggered_family_ids == ()

    @pytest.mark.parametrize("path", (
        "unknown.md", "docs/new.md", "tests/fixtures/input.md", "data/input.md",
        "assets/prompt.md", "Gepetto/EC/ui/assets/help.md",
        "Gepetto/EC/file_service/README.md",
    ))
    def test_unknown_and_runtime_markdown_fails_closed(self, catalog, path):
        from gepetto_devinfra.quality.planner import documentation_only
        assert not documentation_only(catalog, path)
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert plan.batches

    def test_markdown_under_the_quality_tests_is_gated_by_the_quality_suite(self, catalog):
        """Still not prose, still gated -- but since BL-147 AP-4 R3 bounded to
        the quality Families that name it rather than GLOBAL
        (`test_quality_refinement.py`)."""
        from gepetto_devinfra.quality.planner import documentation_only
        path = "Gepetto/E3/quality/tests/fixtures/input.md"
        assert not documentation_only(catalog, path)
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert "dev.quality_engine_tests" in plan.family_ids
        assert plan.batches

    @pytest.mark.parametrize("path", (".gitignore", ".gitattributes"))
    def test_git_controls_remain_global(self, catalog, path):
        plan = plan_development(changeset(catalog, snapshot_entry(path)), catalog, product_root=reference().root)
        assert set(plan.family_ids) == {f.id for f in catalog.families}
        assert plan.requested_gate is GateLevel.T2

    def test_rename_from_unknown_to_document_does_not_hide_old_surface(self, catalog):
        plan = plan_development(changeset(catalog, snapshot_entry(
            "CLAUDE.md", kind=ChangeKind.RENAMED, old_path="data/runtime.md",
        )), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert plan.batches


def scoped_catalog(catalog):
    from gepetto_devinfra.quality.contracts import EdgeQuality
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
        from gepetto_devinfra.quality.execution import validate_development_plan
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
        assert set(plan.family_ids) == {f.id for f in catalog.families}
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
        assert set(plan.family_ids) == {f.id for f in catalog.families}

    def test_marker_and_elevated_members_remain_bound(self, catalog):
        from gepetto_devinfra.quality.contracts import EdgeQuality
        from gepetto_devinfra.quality.execution import validate_development_plan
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
        assert set(plan.family_ids) == {f.id for f in catalog.families}
        assert {b.provider for b in plan.batches} == {"pytest"}

    def test_path_rename_preserves_both_affected_sets(self, catalog):
        catalog = scoped_catalog(catalog)
        plan = plan_development(changeset(catalog, snapshot_entry(
            "fixture/b/conftest.py", kind=ChangeKind.RENAMED, old_path="fixture/a/conftest.py",
        )), catalog, product_root=reference().root)
        assert plan.family_ids == plan.triggered_family_ids == ("fixture.a", "fixture.b")

    def test_declared_product_markdown_mapping_keeps_executable_evidence(self, catalog):
        catalog = scoped_catalog(catalog)
        plan = plan_development(changeset(catalog, snapshot_entry("fixture/a/input.md")), catalog, product_root=reference().root)
        assert plan.family_ids == ("fixture.a",)
        assert len(plan.batches[0].members) == 1


class TestEmptyEvidenceRefusal:
    @pytest.mark.parametrize("path", ("fixture/a/diagnostic.py", "fixture/a/diagnostic.md", "fixture/a/diagnostic.json"))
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
        from gepetto_devinfra.quality import validate_plan_satisfaction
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

    @pytest.mark.parametrize("path", ("fixture/a/product.py", "fixture/a/data.md", "fixture/a/config.json"))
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
        from gepetto_devinfra.quality.contracts import EdgeQuality
        catalog = scoped_catalog(catalog)
        family = replace(catalog.families[0], edge_quality=EdgeQuality.DERIVABLE_COMPLETE,
            members=(replace(catalog.families[0].members[0], deselected_markers=("process",)),))
        document_family = representative_catalog(execution_context()).family("dev.catalog_map_consistency")
        catalog = replace(catalog, families=(family, document_family), owner_boundaries=(replace(
            catalog.owner_boundaries[0], blocking_family_ids=(family.id,)),))
        entries = [snapshot_entry("fixture/unmapped.json")]
        if with_document:
            entries.append(snapshot_entry("docs/quality/CATALOG_MAP.md"))
        with pytest.raises(ContractError, match="zero executable members"):
            plan_development(changeset(catalog, *entries), catalog, product_root=reference().root)


class TestSharedDocumentationCompleteness:
    @pytest.mark.parametrize("boundary", ("bootstrap", "capability", "m2"))
    @pytest.mark.parametrize("path,exempt", (
        ("CLAUDE.md", True), ("tests/fixtures/input.md", False),
        ("docs/quality/CATALOG_MAP.md", False),
    ))
    def test_actual_completeness_checks_share_planner_predicate(self, catalog, monkeypatch, boundary, path, exempt):
        from gepetto_devinfra.quality import planner
        from tests.quality import (
            test_bootstrap_catalog as bootstrap, test_capability_catalog as capability,
            test_m2_catalog as m2,
        )
        assert planner.documentation_only(catalog, path) is exempt
        if boundary == "bootstrap":
            monkeypatch.setattr(bootstrap, "tracked_paths", lambda: (path,))
            check = lambda: bootstrap.TestCompletenessPartition().test_nothing_owned_is_unmapped(catalog)
        elif boundary == "capability":
            monkeypatch.setattr(capability, "tracked", lambda prefix: (path,))
            check = lambda: capability.TestCompletenessPartition().test_nothing_owned_is_unmapped(catalog, capability.OWNERS[0])
        else:
            monkeypatch.setattr(m2.TestM2CompletenessPartition, "_tracked", staticmethod(lambda: (path,)))
            check = lambda: m2.TestM2CompletenessPartition().test_nothing_owned_is_unmapped(catalog)
        if exempt:
            check()
        else:
            with pytest.raises(AssertionError, match="match no Family trigger"):
                check()
