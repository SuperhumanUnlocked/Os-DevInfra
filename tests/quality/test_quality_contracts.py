"""Adversarial tests for the evidence contracts and identity primitives."""

from __future__ import annotations

from dataclasses import replace

import pytest

from os_devinfra.quality import (
    Attestation,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    EvidencePlan,
    ExecutionContext,
    MemberDerivation,
    MemberRef,
    MemberRole,
    ObservationScope,
    PlanReason,
    PrivilegeLevel,
    ProviderBatch,
    ProviderOutcome,
    ProviderResult,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
)


def member(
    id: str,
    role: MemberRole,
    *,
    required: bool = True,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(id, "pytest", role, derivation, required)


def family(
    members: tuple[EvidenceMember, ...],
    *,
    edge_quality: EdgeQuality = EdgeQuality.EXPLICIT,
    fallback: str | None = None,
    non_vacuity_required: bool = False,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=1,
        id="family",
        property="protected property",
        owner="S1",
        evidence_category=EvidenceCategory.DEVINFRA,
        observation_scope=ObservationScope.BOUNDED,
        triggers=("os_organism/EC/file_service/**", "os_organism/EC/contracts/**"),
        edge_quality=edge_quality,
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )


def entry(
    path: str,
    kind: ChangeKind = ChangeKind.MODIFIED,
    *,
    area: SnapshotArea = SnapshotArea.WORKTREE,
    content: bytes = b"content",
    old_path: str | None = None,
) -> SnapshotEntry:
    deleted = kind is ChangeKind.DELETED
    return SnapshotEntry(
        path=path,
        area=area,
        kind=kind,
        content_digest=None if deleted else digest_content(content),
        file_mode=None if deleted else "100644",
        old_path=old_path,
    )


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="2",
        worktree_identity=r"D:\Gepetto_Os_Worktrees\lane-2",
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=r"D:\Gepetto_Os\.venv\Scripts\python.exe|3.14",
        execution_owner="EX2/Codex",
        serialized=True,
        target_identity="windows-dev-host",
    )


def changeset(entries: tuple[SnapshotEntry, ...]) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:abc", head_identity="head:def", entries=entries,
        catalog_digest=digest_content(b"catalog"),
    )


def make_plan(**overrides):
    source = changeset((entry("a.py"),))
    batch = ProviderBatch(1, "batch", "pytest", (MemberRef("family", "oracle"),), context())
    arguments = dict(
        requested_gate="T2", lifecycle="development",
        source_identity=source.development_identity, catalog_digest=source.catalog_digest,
        family_ids=("family", "swept"), triggered_family_ids=("family",),
        reasons=(), batches=(batch,),
    )
    return EvidencePlan.create(**(arguments | overrides))


class TestFamilyValidity:
    @pytest.mark.parametrize(("members", "non_vacuity_required", "refusal"), (
        ((member("oracle", MemberRole.ORACLE),), True, "required non-vacuity evidence is missing"),
        ((member("wire", MemberRole.WIRING), member("info", MemberRole.DIAGNOSTIC, required=False)), False,
         "semantic proof requires a required independent oracle"),
    ), ids=("non-vacuity-omitted", "no-independent-oracle"))
    def test_a_catalog_refuses_a_family_without_its_declared_evidence(self, members, non_vacuity_required, refusal):
        # Factories declare Families before the proof slots resolve their members,
        # so the catalog holding a Family is where its evidence is demanded.
        from dataclasses import replace

        from tests.catalog_support import offline_catalog
        from tests.quality.test_quality_planner import execution_context
        catalog = offline_catalog(execution_context())
        target = catalog.family("s1.file_action_executor")
        deficient = replace(target, members=members, non_vacuity_required=non_vacuity_required)
        with pytest.raises(ContractError, match=f"s1.file_action_executor: {refusal}"):
            replace(catalog, families=tuple(deficient if f.id == target.id else f for f in catalog.families))

    def test_required_diagnostic_member_is_rejected(self):
        with pytest.raises(ContractError, match="diagnostic member cannot be required"):
            member("diagnostic", MemberRole.DIAGNOSTIC)

    def test_self_derived_member_cannot_be_oracle(self):
        with pytest.raises(ContractError, match="self-derived"):
            member(
                "circular", MemberRole.ORACLE,
                derivation=MemberDerivation.SELF_DERIVED,
            )

    def test_unknown_role_is_rejected(self):
        raw = member("oracle", MemberRole.ORACLE).to_dict() | {"role": "assertion"}
        with pytest.raises(ContractError, match="unknown member role"):
            EvidenceMember.from_dict(raw)


    def test_unknown_edge_quality_is_rejected(self):
        raw = family((member("oracle", MemberRole.ORACLE),)).to_dict()
        raw["edge_quality"] = "HEURISTIC"
        with pytest.raises(ContractError, match="unknown edge quality"):
            EvidenceFamily.from_dict(raw)

    def test_incomplete_edge_carries_safe_fallback(self):
        oracle = member("oracle", MemberRole.ORACLE)
        family((oracle,), edge_quality=EdgeQuality.INCOMPLETE, fallback="OWNER:S1")
        with pytest.raises(ContractError, match="requires a safe fallback"):
            family((oracle,), edge_quality=EdgeQuality.INCOMPLETE)


class TestSnapshotIdentity:
    def test_identical_state_is_order_independent(self):
        first, second = entry("z.py"), entry("a.py")
        combined = changeset((first, second))
        assert combined == changeset((second, first))
        assert combined.snapshot_digest != changeset((first,)).snapshot_digest

    def test_manifest_mutations_change_snapshot_and_source_identity(self):
        original = entry("a.py", content=b"one\ntwo\n")
        before = changeset((original,))
        for changed in (
            entry("a.py", content=b"changed"),
            entry("a.py", content=b"one\r\ntwo\r\n"),
            replace(original, path="b.py"),
            replace(original, area=SnapshotArea.INDEX),
            replace(original, file_mode="100755"),
            replace(original, kind=ChangeKind.ADDED),
        ):
            after = changeset((changed,))
            assert before.snapshot_digest != after.snapshot_digest
            assert before.development_identity != after.development_identity
        renamed = entry("b.py", ChangeKind.RENAMED, old_path="a.py")
        assert changeset((renamed,)).snapshot_digest != changeset((
            replace(renamed, old_path="c.py"),
        )).snapshot_digest


    def test_same_area_and_current_path_is_ambiguous_even_when_state_differs(self):
        assert len(changeset((entry("a.py"), entry("a.py", area=SnapshotArea.INDEX))).entries) == 2
        with pytest.raises(ContractError, match="ambiguous same-area/path"):
            changeset((
                entry("a.py", ChangeKind.MODIFIED, content=b"working"),
                entry("a.py", ChangeKind.RENAMED, content=b"renamed", old_path="old.py"),
            ))


    def test_noncanonical_paths_are_rejected_not_normalized(self):
        with pytest.raises(ContractError, match="canonical repository-relative"):
            entry(r"folder\file.py")

    def test_claimed_snapshot_and_source_bindings_are_verified(self):
        raw = changeset((entry("a.py"),)).to_dict()
        for field in ("snapshot_digest", "development_identity", "catalog_digest"):
            with pytest.raises(ContractError, match="does not match"):
                ChangeSet.from_dict(raw | {field: digest_content(b"forged")})


class TestExecutionContextApplicability:
    def test_lane_and_worktree_must_be_present_as_a_pair(self):
        raw = context().to_dict()
        for field in ("lane_id", "worktree_identity"):
            with pytest.raises(ContractError, match="both present or both absent"):
                ExecutionContext.from_dict(raw | {field: None})


class TestCatalogPlanAndAttestationIdentity:
    def test_unknown_gate_and_lifecycle_fail_closed(self):
        raw = make_plan().to_dict()
        for field, value in (("requested_gate", "T0"), ("lifecycle", "release")):
            with pytest.raises(ContractError, match="unknown"):
                EvidencePlan.from_dict(raw | {field: value})

    def test_unknown_reason_code_fails_closed(self):
        raw = {
            "code": "IMPROVISED_REASON",
            "affected_surface": "os_organism/EC/new.py",
        }
        with pytest.raises(ContractError, match="unknown reason code"):
            PlanReason.from_dict(raw)

    @pytest.mark.parametrize("surface", ["", None])
    def test_reason_affected_surface_is_mandatory(self, surface):
        raw = {"code": "UNMAPPED_CHANGED_PATH", "affected_surface": surface}
        with pytest.raises(ContractError, match="affected_surface"):
            PlanReason.from_dict(raw)


    def test_contract_loaders_reject_bad_versions_and_tampered_attestation(self):
        plan = make_plan()
        attestation = Attestation.create(
            plan_digest=plan.plan_digest, catalog_digest=plan.catalog_digest,
            source_identity=plan.source_identity, family_id="family", member_id="oracle",
            batch_id="batch", provider="pytest", invocation_identity="argv:1",
            execution_context=context(), outcome=ProviderOutcome.PASS,
        )
        values = (
            family((member("oracle", MemberRole.ORACLE),)), plan.batches[0],
            ProviderResult(1, "batch", "pytest", "argv:1", ProviderOutcome.PASS, ""),
            plan, attestation,
        )
        for value in values:
            versions = (4, True) if isinstance(value, EvidenceFamily) else (
                (4, 1) if isinstance(value, EvidencePlan) else (4,)
            )
            for version in versions:
                with pytest.raises(ContractError, match="unsupported"):
                    type(value).from_dict(value.to_dict() | {"schema_version": version})
        with pytest.raises(ContractError, match="attestation_digest"):
            Attestation.from_dict(attestation.to_dict() | {
                "source_identity": digest_content(b"foreign"),
            })


class TestProviderOutcome:
    def test_provider_result_refuses_malformed_binding_and_false_pass(self):
        passed = ProviderResult(1, "b", "pytest", "i", ProviderOutcome.PASS, "")
        passed = ProviderResult.from_dict(passed.to_dict())
        assert passed.passed
        for outcome in (ProviderOutcome.FAIL, ProviderOutcome.EXECUTION_ERROR):
            assert not ProviderResult(1, "b", "pytest", "i", outcome, "failure").passed
        raw = passed.to_dict()
        for mutation in (
            {"outcome": "pass"}, {"outcome": True}, {"invocation_identity": ""}, {"provider": ""},
        ):
            with pytest.raises(ContractError):
                ProviderResult.from_dict(raw | mutation)
        del raw["invocation_identity"]
        with pytest.raises(ContractError, match="missing"):
            ProviderResult.from_dict(raw)


class TestPlanSelectionProvenance:
    """D26. The plan carries, per selected Family, whether a changed path pointed
    at it. It is recorded rather than recomputed because no validator ever sees
    the ChangeSet the planner read -- which is also why the schema had to move:
    a plan without the field is not a plan with an empty field."""


    def test_provenance_distinguishes_triggered_and_swept_families(self):
        restored = EvidencePlan.from_dict(make_plan().to_dict())
        assert restored.triggered("family") is True
        assert restored.triggered("swept") is False

    def test_tampered_plan_bindings_are_refused(self):
        raw = make_plan().to_dict()
        for field, value in (
            ("triggered_family_ids", ["family", "swept"]),
            ("source_identity", digest_content(b"foreign source")),
            ("catalog_digest", digest_content(b"foreign catalog")),
        ):
            with pytest.raises(ContractError, match="plan_digest"):
                EvidencePlan.from_dict(raw | {field: value})

    def test_provenance_may_not_name_an_unselected_family(self):
        with pytest.raises(ContractError, match="unselected Families"):
            make_plan(triggered_family_ids=("family", "stranger"))

    @pytest.mark.parametrize("value", [("family", "family"), ("",), "family"])
    def test_malformed_provenance_fails_closed(self, value):
        with pytest.raises(ContractError, match="triggered_family_ids"):
            make_plan(triggered_family_ids=value)

    def test_missing_provenance_cannot_be_inferred(self):
        raw = make_plan().to_dict()
        del raw["triggered_family_ids"]
        with pytest.raises(ContractError, match="missing"):
            EvidencePlan.from_dict(raw)
