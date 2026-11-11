"""Adversarial proofs for the frozen Stage-2 cross-domain catalog."""

from __future__ import annotations
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference
from gepetto_devinfra.quality import catalog as catalog_module

from tests.catalog_fixture import replace
from pathlib import Path

import pytest

from gepetto_devinfra.quality import (
    CROSS_DOMAIN_FAMILY_IDS,
    ChangeKind,
    ChangeSet,
    ContractError,
    EdgeQuality,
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
    serialize,
)
from tests.quality import (
    planned_with_additions,
    assert_boundary_shape,
    assert_catalog_owners,
    assert_global_substitution_shape,
)
from tests.catalog_support import offline_catalog

EXPECTED_IDS = (
    "cross.tool_catalog",
    # BL-147 AP-2: `cross.capability_manifest` merged into
    # `shared.tool_catalog_contract` (`catalog_s1.py`).
    "cross.action_parameter_parity",
    "cross.adapter_parity",
    "cross.failure_vocabulary",
    "cross.governance_diagnostics",
    "cross.ui_dto_discipline",
    "cross.ui_endpoint_dto_discipline",
    "cross.worker_tool_surface",
    "cross.governance_library_surface",
    "cross.contract_declaration_surface",
    "cross.tool_failure_surface",
    "cross.runtime_config_surface",
    "cross.persistence_library_surface",
    # BL-147 AP-3 RETIRE: `cross.target_smoke` (never batched in 163 runs).
)

EXPECTED_OWNERS = {
    "cross.tool_catalog": "S1",
    "cross.action_parameter_parity": "M2",
    "cross.adapter_parity": "S1",
    "cross.failure_vocabulary": "M2",
    "cross.governance_diagnostics": "M2",
    "cross.ui_dto_discipline": "M2",
    "cross.ui_endpoint_dto_discipline": "M2",
    "cross.worker_tool_surface": "S1",
    "cross.governance_library_surface": "M2",
    "cross.contract_declaration_surface": "S1",
    "cross.tool_failure_surface": "S1",
    "cross.runtime_config_surface": "S1",
    "cross.persistence_library_surface": "S1",
}

EXPECTED_PROPERTIES = {
    "cross.tool_catalog": "S1 tool names and channel membership agree across canonical declarations and worker/MCP consumers.",
    "cross.action_parameter_parity": "M2 action vocabulary and parameter contracts agree with canonical declarations and runtime request seams.",
    "cross.adapter_parity": "S1 MCP, HTTP, and worker adapter inventories preserve declared exposure and route topology.",
    "cross.failure_vocabulary": "M2 failure classes, issue codes, remediation, and projection policy remain total and fail closed across S1 and worker seams.",
    "cross.governance_diagnostics": "M2 governance diagnostics are retained for audit/debug seams and excluded from default model-facing payloads.",
    "cross.ui_dto_discipline": "M2 orchestration-facing UI DTOs preserve required fields, types, examples, and domain separation across producer peers.",
    "cross.ui_endpoint_dto_discipline": "Every UI-stable endpoint across S1, the Router and M2 declares a response_model resolving to an allowed dtos.ui DTO.",
    "cross.worker_tool_surface": "The WorkerBee modules consumed outside its boundary keep the tool-catalogue and result-projection contract their consumers read.",
    "cross.governance_library_surface": "The MK governance modules consumed across S1, M2, the Router, persistence and E3 keep the identity, binding and reconstruction contract those consumers read.",
    "cross.contract_declaration_surface": "The declaration modules consumed outside the contracts package keep the vocabulary, domain and package surface their S1, M2, WorkerBee and comms-harness consumers import.",
    "cross.tool_failure_surface": "The failure-contract module consumed outside the contracts package keeps the issue code, failure class, remediation and projection vocabulary its WorkerBee, M2 and S1 consumers read.",
    "cross.runtime_config_surface": "The runtime-configuration modules consumed outside Gepetto/config keep the precedence, schema and environment-key resolution their bootstrap, Router, WorkerBee, M2 and S1 consumers depend on.",
    "cross.persistence_library_surface": "The persistence modules consumed outside Gepetto/persistence keep the database registry, identity, classification, seed and baseline contracts their S1, Registry, M2 and MK consumers depend on.",
}

EXPECTED_INDEPENDENT_ORACLES = {
    "cross.tool_catalog": {
        "pytest:Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
    },
    "cross.action_parameter_parity": {
        "pytest:Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
    },
    "cross.adapter_parity": {
        "pytest:Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_reads.py::TestMCPReads",
        "pytest:Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
    },
    "cross.failure_vocabulary": {
        "pytest:Gepetto/EC/contracts/tests/test_tool_failure_contract.py::test_issue_code_and_class_pins_rulings",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_denied_body_carries_class_code_and_remediation",
    },
    "cross.governance_diagnostics": {
        "pytest:Gepetto/EC/contracts/tests/test_governance_diagnostics.py::TestFieldSetMembership",
        "pytest:Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPResponseDiagnostics",
    },
    "cross.ui_dto_discipline": {
        "pytest:Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_construction_with_all_fields_succeeds",
        "pytest:Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_optional_fields_accept_none",
        "pytest:Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_model_dump_contains_all_keys",
        "pytest:Gepetto/M2/tests/test_dtos_ui_profiles.py::TestWorkerModelDTOConstruction",
    },
    "cross.ui_endpoint_dto_discipline": {
        "pytest:Gepetto/tests/test_dto_discipline.py::test_dto_discipline",
    },
    "cross.worker_tool_surface": {
        "pytest:Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
    },
    "cross.governance_library_surface": {
        "pytest:Gepetto/EC/file_service/tests/test_identity_resolver.py::TestLifecycleAndIdentity",
    },
    "cross.contract_declaration_surface": {
        "pytest:Gepetto/EC/file_service/tests/test_bounds.py::TestBoundsParity",
    },
    "cross.tool_failure_surface": {
        "pytest:Gepetto/EC/workerbee/tests/test_tool_decode.py::test_decoded_from_class_parity_with_wire",
    },
    "cross.runtime_config_surface": {
        "pytest:Gepetto/config/tests/test_loader.py::TestLoadConfig",
        "pytest:Gepetto/config/tests/test_loader.py::TestServiceEnvOverrides",
    },
    "cross.persistence_library_surface": {
        "pytest:Gepetto/MK/governance/tests/test_persistence_integration.py::TestGovernanceMigration",
    },
}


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
        base_identity="base:cross-domain",
        head_identity="head:cross-domain",
        entries=tuple(entries),
        catalog_digest=catalog.digest,
    )


class TestCrossDomainFamilies:
    def test_exact_frozen_family_set_and_architectural_owners(self, catalog):
        assert CROSS_DOMAIN_FAMILY_IDS == EXPECTED_IDS
        # 14 -> 13 at BL-147 AP-3: `cross.target_smoke` retired.
        assert len(CROSS_DOMAIN_FAMILY_IDS) == len(set(CROSS_DOMAIN_FAMILY_IDS)) == 13
        assert {
            family_id: catalog.family(family_id).owner
            for family_id in CROSS_DOMAIN_FAMILY_IDS
        } == EXPECTED_OWNERS
        # E3 left the set with `cross.target_smoke` (BL-147 AP-3 RETIRE).
        assert set(EXPECTED_OWNERS.values()) == {"S1", "M2"}
        assert {
            family_id: catalog.family(family_id).property
            for family_id in CROSS_DOMAIN_FAMILY_IDS
        } == EXPECTED_PROPERTIES

    def test_no_cross_domain_pseudo_owner_is_introduced(self, catalog):
        forbidden = {"Shared", "CrossDomain", "Cross-Domain", "DevelopmentInfrastructure"}
        assert not forbidden.intersection(family.owner for family in catalog.families)
        assert_catalog_owners(catalog)

    def test_producer_peer_consumer_roles_remain_distinct(self, catalog):
        for family_id in CROSS_DOMAIN_FAMILY_IDS[:-1]:
            roles = {member.role for member in catalog.family(family_id).members}
            assert MemberRole.ORACLE in roles
            assert MemberRole.WIRING in roles
            assert MemberRole.NON_VACUITY in roles

    def test_self_derived_evidence_is_wiring_never_oracle(self, catalog):
        self_derived = [
            member
            for family_id in CROSS_DOMAIN_FAMILY_IDS
            for member in catalog.family(family_id).members
            if member.derivation is MemberDerivation.SELF_DERIVED
        ]
        assert self_derived
        assert all(member.role is MemberRole.WIRING for member in self_derived)
        assert not any(member.role is MemberRole.ORACLE for member in self_derived)

    @staticmethod
    def _assert_independent_oracles(catalog):
        # Every one of them since the diagnostic-only `cross.target_smoke` retired.
        assert set(EXPECTED_INDEPENDENT_ORACLES) == set(CROSS_DOMAIN_FAMILY_IDS)
        for family_id, expected_ids in EXPECTED_INDEPENDENT_ORACLES.items():
            oracles = {
                member.id: member
                for member in catalog.family(family_id).members
                if member.role is MemberRole.ORACLE
            }
            assert set(oracles) == expected_ids, family_id
            assert all(
                member.derivation is MemberDerivation.INDEPENDENT
                for member in oracles.values()
            )

    def test_each_semantic_family_has_a_genuinely_independent_oracle(self, catalog):
        self._assert_independent_oracles(catalog)

    def test_missing_independent_ui_oracle_is_detected(self, catalog, record_property):
        self._assert_independent_oracles(catalog)
        family = catalog.family("cross.ui_dto_discipline")
        for missing in sorted(EXPECTED_INDEPENDENT_ORACLES[family.id]):
            changed = replace(family, members=tuple(m for m in family.members if m.id != missing))
            damaged = replace(catalog, families=tuple(
                changed if f.id == family.id else f for f in catalog.families))
            # Other ORACLE legs keep construction valid: the exact independent oracle must refuse.
            with pytest.raises(AssertionError, match="cross.ui_dto_discipline") as refused:
                self._assert_independent_oracles(damaged)
            record_property("missing_oracle_refused", missing + ": " + str(refused.value))

    def test_adapter_parity_declaration_comparison_is_self_derived_wiring(self, catalog):
        member = next(
            member for member in catalog.family("cross.adapter_parity").members
            if member.id == "pytest:Gepetto/EC/contracts/tests/test_adapter_parity.py"
        )
        assert member.role is MemberRole.WIRING
        assert member.derivation is MemberDerivation.SELF_DERIVED

    def test_target_smoke_is_retired(self, catalog):
        """BL-147 AP-3 RETIRE. Its one optional diagnostic member never reached a
        batch in 163 recorded runs; `Gepetto/smoke_test.ps1` is unmapped now and
        an edit to it plans GLOBAL, which is the fail-closed answer for it."""
        ids = {family.id for family in catalog.families}
        assert "cross.target_smoke" not in ids
        assert not any(
            member.provider == "powershell_smoke"
            for family in catalog.families for member in family.members
        )


class TestCrossDomainPlanning:
    def test_incomplete_relation_is_bounded_by_its_consumers(self, catalog):
        # BL-147 AP-4 WO-4-C (design §3, PL R1): the INCOMPLETE/GLOBAL fallback
        # stood in for the consumers; the consumer map names them. T2, never
        # substituted, and the relation's own Family plus the closure.
        path = "Gepetto/EC/contracts/tool_catalog.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (ReasonCode.INCOMPLETE_EDGE,)
        assert "full_pytest" not in {batch.provider for batch in plan.batches}
        assert set(plan.family_ids) == set(planned_with_additions(
            catalog,
            {f.id for f in catalog.families if any(t == path for t in f.triggers)},
            path,
        ))

    def test_bounded_complete_relation_selects_exact_evidence(self, catalog):
        # BL-138 AP-3b wave 2: the path is also inside the `EC.Contracts`
        # capability prefix, so two DERIVABLE_COMPLETE Families match it and both
        # are selected. Still T1 and still exact — the cross-domain oracle is
        # joined by the declaring package's own suite, not replaced by GLOBAL.
        #
        # BL-138 AP-3c WO-2: the subject moved from `tool_failure_contract.py` to
        # `facet_model.py`, because the audit measured nine production modules
        # outside the package importing the former and `cross.tool_failure_surface`
        # now puts it back on the full run (see the test below). `facet_model.py`
        # is the module of the package nothing outside it imports, so it is what
        # a bounded-complete cross-domain relation still looks like.
        path = "Gepetto/EC/contracts/facet_model.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T1
        assert plan.family_ids == planned_with_additions(
            catalog, {"cross.action_parameter_parity", "ec_contracts.declaration_authority"}, path,
        )
        assert {reference.member_id for batch in plan.batches for reference in batch.members} == {
            member.id
            for family_id in plan.family_ids
            for member in product_catalog(catalog).family(family_id).members
            if member.required and "tier_b" not in member.deselected_markers and (
                not set(member.deselected_markers) & {"live", "process"}
                or family_id in plan.triggered_family_ids
            )
        }

    def test_a_consumed_declaration_module_is_no_longer_bounded_by_its_own_family(self, catalog):
        """The other half of the move above, asserted rather than implied.

        Until AP-3c an edit to `tool_failure_contract.py` planned T1 over the 566
        nodes `cross.failure_vocabulary` and `ec_contracts.declaration_authority`
        name, while 21 of its 24 test consumers — the whole WorkerBee suite among
        them — went unexercised. `cross.tool_failure_surface` is INCOMPLETE with
        a GLOBAL fallback, so the module is back on the full run.
        """
        path = "Gepetto/EC/contracts/tool_failure_contract.py"
        plan = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert "cross.tool_failure_surface" in plan.triggered_family_ids
        # BL-147 AP-4 WO-4-C: back from the full run to its consumers -- the
        # WorkerBee suite among them -- through the consumer map.
        assert tuple(reason.code for reason in plan.reasons) == (ReasonCode.INCOMPLETE_EDGE,)
        assert "ec_workerbee.tool_execution_contract" in plan.family_ids
        assert "full_pytest" not in {batch.provider for batch in plan.batches}

    def test_delete_and_rename_of_complete_relation_remain_covered(self, catalog):
        production = "Gepetto/EC/contracts/facet_model.py"
        evidence = "Gepetto/EC/contracts/tests/test_conformance_matrix.py"
        covered = ("cross.action_parameter_parity", "ec_contracts.declaration_authority")
        deleted = plan_development(changeset(
            catalog, entry(production, kind=ChangeKind.DELETED)
        ), catalog, product_root=reference().root)
        assert deleted.requested_gate is GateLevel.T1
        assert deleted.family_ids == planned_with_additions(catalog, covered, production)

        renamed = plan_development(changeset(
            catalog,
            entry(evidence, kind=ChangeKind.RENAMED, old_path=production),
        ), catalog, product_root=reference().root)
        assert renamed.requested_gate is GateLevel.T1
        # BL-138 AP-10 WO-B: only the RENAME names a `test_*.py`, so only it
        # picks up the ownership ratchet. The delete above is unchanged, which
        # is the sharpest available statement that the trigger is a basename
        # rule and not a broadening one.
        assert renamed.family_ids == planned_with_additions(
            catalog, set(covered), production, evidence,
        )

    def test_structural_cross_domain_addition_fails_closed(self, catalog):
        path = "Gepetto/EC/contracts/provider/new_contract.py"
        plan = plan_development(changeset(
            catalog, entry(path, kind=ChangeKind.ADDED)
        ), catalog, product_root=reference().root)
        assert plan.requested_gate is GateLevel.T2
        assert tuple(reason.code for reason in plan.reasons) == (
            ReasonCode.STRUCTURAL_EXPANSION,
        )
        assert {batch.provider for batch in plan.batches} == {
            "full_pytest", "node_test", "pytest_assessment"
        }
        assert_global_substitution_shape(catalog, plan)


class TestCrossDomainCatalogInvariants:
    def test_owner_boundaries_grow_without_completeness_regression(self, catalog):
        """Growth is expected; a quiet completeness claim is not.

        The three pins live in `tests/__init__.OWNER_BOUNDARY_SHAPE` since
        BL-138 AP-X-4 -- they were the same numbers written out here, in
        `test_s1_catalog`, `test_m2_catalog` and `test_devinfra_catalog`, each
        with its own copy of the reasoning. The invariant, and the M2 promotion
        that proves it earns its keep, are recorded there once.
        """
        for owner in ("S1", "M2", "E3"):
            assert_boundary_shape(catalog, owner)
        s1 = catalog.boundary("S1")
        m2 = catalog.boundary("M2")
        e3 = catalog.boundary("E3")
        assert {
            family_id for family_id, owner in EXPECTED_OWNERS.items() if owner == "S1"
        }.issubset(s1.blocking_family_ids)
        assert {
            family_id for family_id, owner in EXPECTED_OWNERS.items() if owner == "M2"
        }.issubset(m2.blocking_family_ids)
        assert all(
            catalog.family(family_id).evidence_category is not None
            for family_id in e3.blocking_family_ids
        )

    def test_owner_boundary_rejects_optional_diagnostic_family_as_blocker(self, catalog):
        # A synthetic optional diagnostic since `cross.target_smoke`, the last
        # live one, was retired in BL-147 AP-3.
        from gepetto_devinfra.quality import (
            EvidenceCategory,
            EvidenceFamily,
            EvidenceMember,
            ObservationScope,
        )

        diagnostic = EvidenceFamily(
            schema_version=1,
            id="test.optional_diagnostic",
            property="An optional diagnostic that decides nothing.",
            owner="E3",
            evidence_category=EvidenceCategory.PRODUCT,
            observation_scope=ObservationScope.NOT_ASSESSED,
            triggers=("Gepetto/smoke_test.ps1",),
            edge_quality=EdgeQuality.INCOMPLETE,
            fallback="GLOBAL",
            semantic_proof_required=False,
            non_vacuity_required=False,
            members=(EvidenceMember(
                "powershell:Gepetto/smoke_test.ps1", "powershell_smoke",
                MemberRole.DIAGNOSTIC, MemberDerivation.INDEPENDENT, required=False,
            ),),
        )
        e3 = catalog.boundary("E3")
        invalid = replace(
            e3,
            blocking_family_ids=e3.blocking_family_ids + ("test.optional_diagnostic",),
        )
        with pytest.raises(ContractError, match="without required evidence"):
            fixture_catalog(
                catalog.schema_version,
                catalog.families + (diagnostic,),
                catalog.provider_contexts,
                tuple(invalid if item.owner == "E3" else item for item in catalog.owner_boundaries),
                catalog.irrelevant_surfaces,
                catalog.machine_consumed_documents,
            )

    def test_catalog_ordering_digest_and_plan_identity_are_deterministic(self, catalog):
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
        path = "Gepetto/EC/contracts/tool_failure_contract.py"
        forward = plan_development(changeset(catalog, entry(path)), catalog, product_root=reference().root)
        reverse = plan_development(changeset(reordered, entry(path)), reordered, product_root=reference().root)
        assert serialize(forward) == serialize(reverse)
        assert forward.plan_digest == reverse.plan_digest

    def test_invalid_and_duplicate_references_fail_closed(self, catalog):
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
                blocking_family_ids=boundary.blocking_family_ids + ("cross.unknown",),
            ) if boundary.owner == "S1" else boundary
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

    def test_module_split_preserves_public_api_and_serialized_round_trip(self, catalog):
        assert tuple(catalog.family(family_id).id for family_id in CROSS_DOMAIN_FAMILY_IDS) == (
            CROSS_DOMAIN_FAMILY_IDS
        )
        assert serialize(EvidenceCatalog.from_dict(catalog.to_dict())) == serialize(catalog)
        assert len(Path(catalog_module.__file__).read_text(encoding="utf-8").splitlines()) < 1000
