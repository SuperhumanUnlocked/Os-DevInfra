"""Adversarial tests for the evidence contracts and identity primitives."""

from __future__ import annotations

import json

import pytest

from gepetto_devinfra.quality import (
    PLAN_SCHEMA_VERSION,
    SCHEMA_VERSION,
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
    GateLevel,
    MemberDerivation,
    MemberRef,
    MemberRole,
    ObservationScope,
    PlanLifecycle,
    PlanReason,
    PrivilegeLevel,
    ProviderBatch,
    ProviderOutcome,
    ProviderResult,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    catalog_digest,
    digest_content,
    serialize,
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
        triggers=("Gepetto/EC/file_service/**", "Gepetto/EC/contracts/**"),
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


def changeset(
    entries: tuple[SnapshotEntry, ...],
    *,
    catalog: str | None = None,
) -> ChangeSet:
    return ChangeSet.create(
        base_identity="base:abc",
        head_identity="head:def",
        entries=entries,
        catalog_digest=catalog or catalog_digest({"schema_version": 1, "families": []}),
    )


class TestFamilyValidity:
    def test_semantic_family_requires_oracle(self):
        with pytest.raises(ContractError, match="required independent oracle"):
            family((member("wire", MemberRole.WIRING),))

    def test_required_non_vacuity_cannot_be_omitted(self):
        with pytest.raises(ContractError, match="non-vacuity evidence is missing"):
            family((member("oracle", MemberRole.ORACLE),), non_vacuity_required=True)

    def test_wiring_and_diagnostic_only_cannot_satisfy_semantic_proof(self):
        with pytest.raises(ContractError, match="required independent oracle"):
            family((
                member("wire", MemberRole.WIRING),
                member("info", MemberRole.DIAGNOSTIC, required=False),
            ))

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

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("id", "other-family"),
            ("property", "other protected property"),
            ("owner", "M2"),
            # BL-147 AP-2. The ruled disposition is catalog identity too: a
            # Family re-dispositioned is a different catalog.
            ("disposition", "SPLIT"),
            # BL-138 AP-10 WO-A. Both new fields are catalog identity: a
            # re-categorisation or a re-declared observation scope changes what
            # a plan may omit, so it must invalidate a plan built before it.
            ("evidence_category", "cross"),
            ("evidence_category", "assessment"),
            ("observation_scope", "repo_wide"),
            ("triggers", ["Gepetto/M2/**"]),
            ("edge_quality", "DERIVABLE_COMPLETE"),
            ("fallback", "GLOBAL"),
            ("members", [
                member("oracle", MemberRole.ORACLE).to_dict(),
                member("diagnostic", MemberRole.DIAGNOSTIC, required=False).to_dict(),
            ]),
        ],
    )
    def test_all_family_metadata_round_trips_and_affects_catalog_identity(self, field, value):
        original = family((member("oracle", MemberRole.ORACLE),))
        restored = EvidenceFamily.from_dict(json.loads(serialize(original)))
        assert restored == original
        changed = original.to_dict() | {field: value}
        assert catalog_digest({"schema_version": 1, "families": [original.to_dict()]}) != catalog_digest(
            {"schema_version": 1, "families": [changed]}
        )

    def test_unknown_edge_quality_is_rejected(self):
        raw = family((member("oracle", MemberRole.ORACLE),)).to_dict()
        raw["edge_quality"] = "HEURISTIC"
        with pytest.raises(ContractError, match="unknown edge quality"):
            EvidenceFamily.from_dict(raw)

    def test_incomplete_edge_carries_safe_fallback(self):
        incomplete = family(
            (member("oracle", MemberRole.ORACLE),),
            edge_quality=EdgeQuality.INCOMPLETE,
            fallback="OWNER:S1",
        )
        assert EvidenceFamily.from_dict(incomplete.to_dict()) == incomplete
        with pytest.raises(ContractError, match="requires a safe fallback"):
            family(
                (member("oracle", MemberRole.ORACLE),),
                edge_quality=EdgeQuality.INCOMPLETE,
            )

    @pytest.mark.parametrize("version", [0, 2, "1", None])
    def test_unsupported_family_schema_is_rejected(self, version):
        raw = {
            "schema_version": version,
            "id": "family",
            "property": "protected property",
            "owner": "S1",
            "evidence_category": "devinfra",
            "observation_scope": "bounded",
            "triggers": ["Gepetto/EC/file_service/**"],
            "edge_quality": "EXPLICIT",
            "fallback": None,
            "semantic_proof_required": True,
            "non_vacuity_required": False,
            "members": [member("oracle", MemberRole.ORACLE).to_dict()],
            "disposition": "KEEP",
        }
        with pytest.raises(ContractError, match="unsupported EvidenceFamily schema_version"):
            EvidenceFamily.from_dict(raw)


class TestSnapshotIdentity:
    def test_identical_state_is_order_independent(self):
        first = entry("z.py", content=b"z")
        second = entry("a.py", content=b"a")
        forward = changeset((first, second))
        reverse = changeset((second, first))
        assert forward.snapshot_digest == reverse.snapshot_digest
        assert forward.development_identity == reverse.development_identity
        assert serialize(forward) == serialize(reverse)

    def test_exact_content_mutation_changes_identity(self):
        before = changeset((entry("a.py", content=b"one"),))
        after = changeset((entry("a.py", content=b"two"),))
        assert before.snapshot_digest != after.snapshot_digest
        assert before.development_identity != after.development_identity

    def test_line_endings_are_byte_exact_and_not_normalized(self):
        lf = changeset((entry("a.py", content=b"one\ntwo\n"),))
        crlf = changeset((entry("a.py", content=b"one\r\ntwo\r\n"),))
        assert lf.snapshot_digest != crlf.snapshot_digest

    def test_add_delete_rename_and_untracked_are_represented(self):
        states = {
            "add": entry("new.py", ChangeKind.ADDED, area=SnapshotArea.INDEX),
            "delete": entry("gone.py", ChangeKind.DELETED, area=SnapshotArea.WORKTREE),
            "rename": entry(
                "new-name.py", ChangeKind.RENAMED, area=SnapshotArea.INDEX,
                old_path="old-name.py",
            ),
            "untracked": entry(
                "scratch.py", ChangeKind.UNTRACKED, area=SnapshotArea.UNTRACKED,
            ),
        }
        empty = changeset(())
        identities = {changeset((value,)).snapshot_digest for value in states.values()}
        assert len(identities) == len(states)
        assert empty.snapshot_digest not in identities
        wire = changeset(tuple(reversed(tuple(states.values())))).to_dict()["entries"]
        assert {item["kind"] for item in wire} == {
            "added", "deleted", "renamed", "untracked"
        }
        assert next(item for item in wire if item["kind"] == "renamed")["old_path"] == "old-name.py"

    def test_index_and_worktree_layers_are_both_material(self):
        staged = changeset((entry("a.py", area=SnapshotArea.INDEX, content=b"staged"),))
        unstaged = changeset((entry("a.py", area=SnapshotArea.WORKTREE, content=b"staged"),))
        assert staged.snapshot_digest != unstaged.snapshot_digest
        combined = changeset((
            entry("a.py", area=SnapshotArea.INDEX, content=b"staged"),
            entry("a.py", area=SnapshotArea.WORKTREE, content=b"working"),
        ))
        assert len(combined.entries) == 2

    def test_same_area_and_current_path_is_ambiguous_even_when_state_differs(self):
        with pytest.raises(ContractError, match="ambiguous same-area/path"):
            changeset((
                entry("a.py", ChangeKind.MODIFIED, content=b"working"),
                entry("a.py", ChangeKind.RENAMED, content=b"renamed", old_path="old.py"),
            ))

    def test_file_mode_is_material_but_windows_acl_is_outside_contract(self):
        regular = entry("tool.py")
        executable = SnapshotEntry(
            regular.path, regular.area, regular.kind, regular.content_digest, "100755"
        )
        assert changeset((regular,)).snapshot_digest != changeset((executable,)).snapshot_digest

    def test_noncanonical_paths_are_rejected_not_normalized(self):
        with pytest.raises(ContractError, match="canonical repository-relative"):
            entry(r"folder\file.py")

    def test_claimed_snapshot_digest_is_verified_on_round_trip(self):
        raw = changeset((entry("a.py"),)).to_dict()
        raw["snapshot_digest"] = digest_content(b"forged")
        with pytest.raises(ContractError, match="does not match its complete manifest"):
            ChangeSet.from_dict(raw)


class TestExecutionContextApplicability:
    @pytest.mark.parametrize(
        ("lane_id", "worktree_identity"),
        [("2", None), (None, r"D:\lane")],
    )
    def test_lane_and_worktree_must_be_present_as_a_pair(self, lane_id, worktree_identity):
        with pytest.raises(ContractError, match="both present or both absent"):
            ExecutionContext(
                lane_id=lane_id,
                worktree_identity=worktree_identity,
                privilege=PrivilegeLevel.STANDARD,
                interpreter_identity="python:3.14",
                execution_owner="EX2",
                serialized=False,
            )

    def test_non_lane_privileged_target_context_attestation_round_trip(self):
        non_lane = ExecutionContext(
            lane_id=None,
            worktree_identity=None,
            privilege=PrivilegeLevel.ELEVATED,
            interpreter_identity="pwsh:7.6.4",
            execution_owner="target-operator",
            serialized=True,
            target_identity="spark-509a",
        )
        source = changeset((entry("a.py"),))
        attestation = Attestation.create(
            plan_digest=digest_content(b"plan"),
            catalog_digest=source.catalog_digest,
            source_identity=source.development_identity,
            family_id="target-smoke",
            member_id="diagnostic",
            batch_id="target-batch",
            provider="powershell",
            invocation_identity="argv+target:1",
            execution_context=non_lane,
            outcome=ProviderOutcome.PASS,
        )
        restored = Attestation.from_dict(json.loads(serialize(attestation)))
        assert restored == attestation
        assert restored.execution_context.lane_id is None
        assert restored.execution_context.worktree_identity is None
        assert serialize(restored) == serialize(attestation)


class TestCatalogPlanAndAttestationIdentity:
    def test_catalog_object_key_order_is_deterministic(self):
        assert catalog_digest({"b": 2, "a": 1}) == catalog_digest({"a": 1, "b": 2})

    def test_catalog_change_changes_development_and_plan_identity(self):
        old_catalog = catalog_digest({"schema_version": 1, "families": ["a"]})
        new_catalog = catalog_digest({"schema_version": 1, "families": ["a", "b"]})
        old_change = changeset((entry("a.py"),), catalog=old_catalog)
        new_change = changeset((entry("a.py"),), catalog=new_catalog)
        batch = ProviderBatch(
            1, "batch", "pytest", (MemberRef("family", "oracle"),), context()
        )
        old_plan = EvidencePlan.create(
            requested_gate="T1", lifecycle="development",
            source_identity=old_change.development_identity,
            catalog_digest=old_catalog, family_ids=("family",),
            triggered_family_ids=("family",), reasons=(), batches=(batch,),
        )
        new_plan = EvidencePlan.create(
            requested_gate="T1", lifecycle="development",
            source_identity=new_change.development_identity,
            catalog_digest=new_catalog, family_ids=("family",),
            triggered_family_ids=("family",), reasons=(), batches=(batch,),
        )
        assert old_change.development_identity != new_change.development_identity
        assert old_plan.plan_digest != new_plan.plan_digest

    def test_plan_identity_is_order_independent(self):
        source = changeset((entry("a.py"),))
        first = ProviderBatch(
            1, "b", "pytest", (MemberRef("f2", "m2"),), context()
        )
        second = ProviderBatch(
            1, "a", "python", (MemberRef("f1", "m1"),), context()
        )
        reason_a = PlanReason(ReasonCode.CATALOG_CHANGE, "Gepetto/E3/quality/catalog")
        reason_b = PlanReason(ReasonCode.INCOMPLETE_EDGE, "Gepetto/EC/file_service")
        forward = EvidencePlan.create(
            requested_gate="T2", lifecycle="development",
            source_identity=source.development_identity,
            catalog_digest=source.catalog_digest,
            family_ids=("f2", "f1"), triggered_family_ids=("f2", "f1"),
            reasons=(reason_b, reason_a), batches=(first, second),
        )
        reverse = EvidencePlan.create(
            requested_gate="T2", lifecycle="development",
            source_identity=source.development_identity,
            catalog_digest=source.catalog_digest,
            family_ids=("f1", "f2"), triggered_family_ids=("f1", "f2"),
            reasons=(reason_a, reason_b), batches=(second, first),
        )
        assert forward.plan_digest == reverse.plan_digest
        assert serialize(forward) == serialize(reverse)
        assert forward.triggered_family_ids == ("f1", "f2")

    @pytest.mark.parametrize(
        ("field", "value", "message"),
        [
            ("requested_gate", "T0", "unknown gate level"),
            ("lifecycle", "release", "unknown plan lifecycle"),
        ],
    )
    def test_unknown_gate_and_lifecycle_fail_closed(self, field, value, message):
        source = changeset((entry("a.py"),))
        plan = EvidencePlan.create(
            requested_gate=GateLevel.T1,
            lifecycle=PlanLifecycle.DEVELOPMENT,
            source_identity=source.development_identity,
            catalog_digest=source.catalog_digest,
            family_ids=(), triggered_family_ids=(), reasons=(), batches=(),
        )
        raw = plan.to_dict() | {field: value}
        with pytest.raises(ContractError, match=message):
            EvidencePlan.from_dict(raw)

    def test_unknown_reason_code_fails_closed(self):
        raw = {
            "code": "IMPROVISED_REASON",
            "affected_surface": "Gepetto/EC/new.py",
        }
        with pytest.raises(ContractError, match="unknown reason code"):
            PlanReason.from_dict(raw)

    @pytest.mark.parametrize("surface", ["", None])
    def test_reason_affected_surface_is_mandatory(self, surface):
        raw = {"code": "UNMAPPED_CHANGED_PATH", "affected_surface": surface}
        with pytest.raises(ContractError, match="affected_surface"):
            PlanReason.from_dict(raw)

    def test_all_initial_reason_codes_are_closed(self):
        assert {code.value for code in ReasonCode} == {
            "UNMAPPED_CHANGED_PATH", "INCOMPLETE_EDGE", "UNKNOWN_SEMANTIC_OWNER",
            "SHARED_GLOBAL_SURFACE", "STRUCTURAL_EXPANSION", "CATALOG_CHANGE",
            "GLOBAL_TEST_INFRA_CHANGE",
            # BL-138 AP-10 WO-B. The first code that records a NARROWING rather
            # than a broadening: 6.7 proportionality dropping devinfra-only
            # evidence from a T3 whose candidate reaches product only.
            "DEVINFRA_ONLY_OMITTED",
        }

    def test_execution_context_survives_serialization_round_trip(self):
        source = changeset((entry("a.py"),))
        values = {
            "plan_digest": digest_content(b"plan"),
            "catalog_digest": source.catalog_digest,
            "source_identity": source.development_identity,
            "family_id": "family",
            "member_id": "oracle",
            "batch_id": "batch",
            "provider": "pytest",
            "invocation_identity": "argv+env:123",
            "execution_context": context(),
            "outcome": ProviderOutcome.PASS,
        }
        attestation = Attestation.create(**values)
        restored = Attestation.from_dict(json.loads(serialize(attestation)))
        assert restored == attestation
        assert restored.execution_context == context()
        assert restored.attestation_digest == attestation.attestation_digest

    @pytest.mark.parametrize("contract_name", ["ProviderBatch", "ProviderResult", "EvidencePlan", "Attestation"])
    def test_all_top_level_contracts_reject_unsupported_schema(self, contract_name):
        source = changeset((entry("a.py"),))
        batch = ProviderBatch(
            1, "batch", "pytest", (MemberRef("family", "oracle"),), context()
        )
        plan = EvidencePlan.create(
            requested_gate="T1", lifecycle="development",
            source_identity=source.development_identity, catalog_digest=source.catalog_digest,
            family_ids=("family",), triggered_family_ids=("family",),
            reasons=(), batches=(batch,),
        )
        values = {
            "ProviderBatch": batch.to_dict(),
            "ProviderResult": ProviderResult(
                1, "batch", "pytest", "argv:1", ProviderOutcome.PASS, ""
            ).to_dict(),
            "EvidencePlan": plan.to_dict(),
            "Attestation": Attestation.create(
                plan_digest=plan.plan_digest, catalog_digest=source.catalog_digest,
                source_identity=source.development_identity, family_id="family",
                member_id="oracle", batch_id="batch", provider="pytest",
                invocation_identity="argv:1", execution_context=context(),
                outcome=ProviderOutcome.PASS,
            ).to_dict(),
        }
        # 3, not 2: 2 is the live EvidencePlan schema since D26, so probing with
        # it would test acceptance rather than refusal for that contract.
        raw = values[contract_name] | {"schema_version": 3}
        contract = {
            "ProviderBatch": ProviderBatch,
            "ProviderResult": ProviderResult,
            "EvidencePlan": EvidencePlan,
            "Attestation": Attestation,
        }[contract_name]
        with pytest.raises(ContractError, match="unsupported"):
            contract.from_dict(raw)


class TestProviderOutcome:
    def test_closed_outcomes_have_exact_required_values(self):
        assert {outcome.value for outcome in ProviderOutcome} == {
            "PASS", "FAIL", "EXECUTION_ERROR"
        }

    @pytest.mark.parametrize(
        "mutation",
        [
            {"outcome": "pass"},
            {"outcome": True},
            {"invocation_identity": ""},
            {"provider": ""},
        ],
    )
    def test_malformed_provider_result_cannot_become_pass(self, mutation):
        raw = ProviderResult(
            1, "batch", "pytest", "argv:1", ProviderOutcome.PASS, ""
        ).to_dict() | mutation
        with pytest.raises(ContractError):
            ProviderResult.from_dict(raw)

    def test_missing_provider_result_field_fails_closed(self):
        raw = ProviderResult(
            1, "batch", "pytest", "argv:1", ProviderOutcome.PASS, ""
        ).to_dict()
        raw.pop("invocation_identity")
        with pytest.raises(ContractError, match="missing"):
            ProviderResult.from_dict(raw)

    def test_only_exact_pass_reports_passed(self):
        assert ProviderResult(
            1, "b", "pytest", "i", ProviderOutcome.PASS, ""
        ).passed
        assert not ProviderResult(
            1, "b", "pytest", "i", ProviderOutcome.FAIL, "assertion"
        ).passed
        assert not ProviderResult(
            1, "b", "pytest", "i", ProviderOutcome.EXECUTION_ERROR, "crash"
        ).passed


class TestPlanSelectionProvenance:
    """D26. The plan carries, per selected Family, whether a changed path pointed
    at it. It is recorded rather than recomputed because no validator ever sees
    the ChangeSet the planner read -- which is also why the schema had to move:
    a plan without the field is not a plan with an empty field."""

    def build(self, **overrides):
        source = changeset((entry("a.py"),))
        batch = ProviderBatch(
            1, "batch", "pytest", (MemberRef("family", "oracle"),), context()
        )
        arguments = {
            "requested_gate": "T2",
            "lifecycle": "development",
            "source_identity": source.development_identity,
            "catalog_digest": source.catalog_digest,
            "family_ids": ("family", "swept"),
            "triggered_family_ids": ("family",),
            "reasons": (),
            "batches": (batch,),
        }
        return EvidencePlan.create(**(arguments | overrides))

    def test_the_plan_schema_moved_and_only_the_plan_schema_moved(self):
        assert PLAN_SCHEMA_VERSION == 2
        assert SCHEMA_VERSION == 1
        plan = self.build()
        assert plan.schema_version == PLAN_SCHEMA_VERSION
        assert plan.batches[0].schema_version == SCHEMA_VERSION

    def test_provenance_survives_the_round_trip_and_answers_per_family(self):
        plan = self.build()
        restored = EvidencePlan.from_dict(json.loads(serialize(plan)))
        assert restored == plan
        assert restored.triggered_family_ids == ("family",)
        assert restored.triggered("family") is True
        assert restored.triggered("swept") is False

    def test_provenance_is_part_of_plan_identity(self):
        """Two plans that select the same Families but claim different evidence
        are different plans; a digest that ignored provenance would let one be
        substituted for the other."""
        assert self.build().plan_digest != self.build(
            triggered_family_ids=("family", "swept")
        ).plan_digest

    def test_provenance_may_not_name_an_unselected_family(self):
        with pytest.raises(ContractError, match="unselected Families"):
            self.build(triggered_family_ids=("family", "stranger"))

    @pytest.mark.parametrize("value", [("family", "family"), ("",), "family"])
    def test_malformed_provenance_fails_closed(self, value):
        with pytest.raises(ContractError, match="triggered_family_ids"):
            self.build(triggered_family_ids=value)

    def test_a_pre_provenance_plan_is_refused_and_told_how_to_migrate(self):
        """The refusal a stale plan on disk must produce. A v1 plan records no
        provenance, so which `process` evidence it binds cannot be recovered from
        it -- reinterpreting it as v2 would silently pick one answer."""
        raw = self.build().to_dict()
        del raw["triggered_family_ids"]
        raw["schema_version"] = 1
        with pytest.raises(ContractError) as failure:
            EvidencePlan.from_dict(raw)
        message = str(failure.value)
        assert "schema_version 1 predates selection provenance" in message
        assert "plan_development" in message
        assert "never reinterpreted" in message

    def test_a_v1_plan_that_kept_the_field_is_still_refused_by_version(self):
        """Shape is not version. A file claiming v1 is refused on the version
        alone, before anything in it is read as provenance."""
        raw = self.build().to_dict() | {"schema_version": 1}
        with pytest.raises(ContractError, match="predates selection provenance"):
            EvidencePlan.from_dict(raw)
