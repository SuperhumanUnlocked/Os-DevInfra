"""Frozen Stage-2 cross-domain evidence Families."""

from __future__ import annotations

from .contracts import (
    SCHEMA_VERSION,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    MemberDerivation,
    MemberRole,
    ObservationScope,
)

PYTEST_PROVIDER = "pytest"
POWERSHELL_SMOKE_PROVIDER = "powershell_smoke"

CROSS_DOMAIN_FAMILY_IDS: tuple[str, ...] = (
    "cross.tool_catalog",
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
)


# Product-source-verified B-only selectors; mixed suites remain unmarked.
TIER_B_SHARED_SELECTORS = frozenset({
    'Gepetto/EC/file_service/tests/test_dtos_ui.py',
    'Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_denied_body_carries_class_code_and_remediation',
    'Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_mcp_emits_remediation_for_every_class',
    'Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_success_body_is_untouched',
    'Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPGovernanceInit',
    'Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPResponseDiagnostics',
    'Gepetto/EC/router/tests/test_dto_factory.py::TestFullMapping',
    'Gepetto/EC/router/tests/test_dtos_ui.py',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_construction_with_all_fields_succeeds',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_missing_required_field_raises',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_model_dump_contains_all_keys',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_optional_fields_accept_none',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py::TestWorkerModelDTOConstruction',
})


def _member(
    selector: str,
    role: MemberRole,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(
        f"pytest:{selector}", PYTEST_PROVIDER, role, derivation,
        deselected_markers=("tier_b",) if selector in TIER_B_SHARED_SELECTORS else (),
    )


def _family(
    family_id: str,
    property: str,
    owner: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
    members: tuple[EvidenceMember, ...],
    *,
    semantic_proof_required: bool = True,
    non_vacuity_required: bool = False,
    # BL-138 AP-10 WO-A. Thirteen of the fifteen Families here are shipped-runtime
    # evidence despite the `cross.` id prefix -- that prefix means "spans two
    # owners", which is a different axis from 6.7's evidence category. The two
    # that are not override it. Re-derived and checked for all 88 Families by
    # `tests/test_evidence_category.py`; the default is a convenience, never the
    # authority.
    evidence_category: EvidenceCategory = EvidenceCategory.PRODUCT,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner=owner,
        evidence_category=evidence_category,
        observation_scope=ObservationScope.NOT_ASSESSED,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback=("GLOBAL" if edge_quality is EdgeQuality.INCOMPLETE else f"OWNER:{owner}"),
        semantic_proof_required=semantic_proof_required,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )


def cross_domain_families() -> tuple[EvidenceFamily, ...]:
    """Build the frozen AP-2e Families deterministically."""
    return (
        _family(
            "cross.tool_catalog",
            "S1 tool names and channel membership agree across canonical declarations and worker/MCP consumers.",
            "S1",
            (
                "Gepetto/EC/contracts/tool_catalog.py",
                "Gepetto/EC/contracts/tests/test_tool_catalog.py",
                "Gepetto/EC/workerbee/tests/test_tool_schema.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_catalog.py::TestWorkerProjection",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestAllToolNames",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.action_parameter_parity",
            "M2 action vocabulary and parameter contracts agree with canonical declarations and runtime request seams.",
            "M2",
            (
                "Gepetto/EC/contracts/facet_model.py",
                "Gepetto/EC/contracts/tests/test_conformance_matrix.py",
                "Gepetto/EC/contracts/tests/test_runtime_alignment.py",
                "Gepetto/EC/workerbee/tests/test_tool_schema.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_conformance_matrix.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_runtime_alignment.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_conformance_matrix.py::test_matrix_is_non_trivial",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.adapter_parity",
            "S1 MCP, HTTP, and worker adapter inventories preserve declared exposure and route topology.",
            "S1",
            (
                "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                "Gepetto/EC/file_service/adapters/mcp_adapter.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_fileops.py",
                # BL-138 R8. The HTTP half of the adapter inventory was reachable
                # only through its endpoint module: `http_adapter.py` and the
                # `http_common.py` both adapters share were named by
                # `s1.http_projection` alone, which is EXPLICIT and therefore
                # selected before any parity check. An edit to either planned
                # T1 1/59 and ran `test_http_adapter.py` and nothing else, so
                # the parity oracle never saw it. Naming them here costs the
                # bounded plan (measured T1 1/59 -> T2 59/59) and buys the one
                # thing the bounded plan was missing: proof that the two
                # adapters still expose the same inventory.
                "Gepetto/EC/file_service/adapters/http_adapter.py",
                "Gepetto/EC/file_service/adapters/http_common.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                "Gepetto/EC/file_service/tests/test_http_adapter.py",
                "Gepetto/EC/file_service/tests/test_mcp_reads.py",
                "Gepetto/EC/workerbee/tests/test_tool_schema.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_reads.py::TestMCPReads",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestToolSchemaEndpointContract",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.failure_vocabulary",
            "M2 failure classes, issue codes, remediation, and projection policy remain total and fail closed across S1 and worker seams.",
            "M2",
            (
                "Gepetto/EC/contracts/tool_failure_contract.py",
                "Gepetto/EC/contracts/tests/test_tool_failure_contract.py",
                "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py",
                "Gepetto/EC/workerbee/tests/test_tool_result_projection.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_failure_contract.py::test_issue_code_and_class_pins_rulings",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_denied_body_carries_class_code_and_remediation",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_failure_contract.py::test_issue_code_and_class_total_over_enum",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_result_projection.py::TestLeanErrorMessageAndRetryable",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_success_body_is_untouched",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.governance_diagnostics",
            "M2 governance diagnostics are retained for audit/debug seams and excluded from default model-facing payloads.",
            "M2",
            (
                "Gepetto/EC/contracts/governance_diagnostics.py",
                "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
                "Gepetto/EC/file_service/tests/test_mcp_governance.py",
                "Gepetto/EC/workerbee/tests/test_tool_result_projection.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_governance_diagnostics.py::TestFieldSetMembership",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPResponseDiagnostics",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/contracts/tests/test_governance_diagnostics.py::TestSSoTConsumersUseTheDto",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_governance.py::TestMCPGovernanceInit",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.ui_dto_discipline",
            "M2 orchestration-facing UI DTOs preserve required fields, types, examples, and domain separation across producer peers.",
            "M2",
            (
                "Gepetto/M2/dtos/ui/profiles.py",
                "Gepetto/M2/tests/test_dtos_ui_profiles.py",
                # BL-138. The Router half was reachable only through its TEST
                # file, so an edit to the DTO SOURCE fired nothing. Harmless
                # while `Gepetto/EC/router/**` was unmapped and every Router
                # change went GLOBAL anyway; not harmless now that `EC.Router`
                # is a bounded capability, because the bounded plan would not
                # have run this Family at all.
                "Gepetto/EC/router/dtos/ui/factory.py",
                "Gepetto/EC/router/dtos/ui/runtime.py",
                "Gepetto/EC/router/tests/test_dtos_ui.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_construction_with_all_fields_succeeds",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_optional_fields_accept_none",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_model_dump_contains_all_keys",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestWorkerModelDTOConstruction",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/router/tests/test_dtos_ui.py",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_dtos_ui.py",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_missing_required_field_raises",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.ui_endpoint_dto_discipline",
            "Every UI-stable endpoint across S1, the Router and M2 declares a response_model resolving to an allowed dtos.ui DTO.",
            "M2",
            # BL-138. The oracle is one AST hook that reads NINE producer
            # modules across three domains and was, until this AP, a member of
            # nothing and a trigger of nothing: a GLOBAL run executed it and no
            # plan ever claimed it. Registering the EC.Router boundary without
            # this Family would have turned "executed but unattested" into
            # "neither executed nor attested" for every Router API change --
            # measured, `EC/router/api/heavy.py` went from 6102 executed nodes
            # to 195. The trigger list IS the module list the hook parses, so
            # editing any producer fires the Family that proves it.
            (
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py",
                "Gepetto/EC/router/api/clients.py",
                "Gepetto/EC/router/api/heavy.py",
                "Gepetto/EC/router/api/ollama.py",
                "Gepetto/EC/router/api/profiles.py",
                "Gepetto/EC/router/api/routes.py",
                "Gepetto/M2/service.py",
                "Gepetto/tests/test_dto_discipline.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _member(
                    "Gepetto/tests/test_dto_discipline.py::test_dto_discipline",
                    MemberRole.ORACLE,
                ),
                # The wiring half. The oracle proves each endpoint NAMES a DTO
                # in an allowed `dtos.ui` module; these prove those modules
                # actually construct the DTOs they are named for. Both are
                # already peers of `cross.ui_dto_discipline` -- shared members
                # are how this catalog expresses one piece of evidence serving
                # two properties.
                _member(
                    "Gepetto/EC/router/tests/test_dtos_ui.py",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_dtos_ui.py",
                    MemberRole.WIRING,
                ),
                # AP-3c WO-3. The adapter inventory suite is the one consumer
                # that imports the ops endpoint modules directly, and it was the
                # only direct consumer this Family dropped: measured on
                # `fd1739a0`, `http_endpoints_ops_clients.py` planned T1 over 78
                # nodes and ran 0 of its 1 direct consumer.
                _member(
                    "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                    MemberRole.WIRING,
                ),
                # `UI_STABLE_ENDPOINTS` is opt-in: the oracle above proves only
                # what the table lists, so it passes vacuously for an endpoint
                # nobody added. This member is the guard on the table itself.
                _member(
                    "Gepetto/tests/test_dto_discipline.py::test_allowlist_count_matches_expected",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
            # BL-147 AP-2 (R-A). Was fail-closed CROSS only because the oracle
            # file sits directly under the mixed `Gepetto/` (BL-138 AP-10 WO-A).
            # Every endpoint it guards is product (S1, Router, M2), so the
            # oracle's domain -- read from the modules it references -- is
            # PRODUCT, the module default.
        ),
        _family(
            "cross.worker_tool_surface",
            "The WorkerBee modules consumed outside its boundary keep the tool-catalogue and result-projection contract their consumers read.",
            "S1",
            # BL-138 AP-3b. `EC.WorkerBee` became a bounded capability in WO-2,
            # and these four modules are the part of it the rest of the system
            # imports: `tool_schema` by two production modules and four suites
            # outside the boundary, the other three by S1 and contracts suites.
            # Bounded, an edit to them ran 733 WorkerBee nodes and none of the
            # consumers -- measured 0/4 for `tool_schema.py`. INCOMPLETE with a
            # GLOBAL fallback puts exactly those paths back on the full run and
            # leaves WorkerBee's internals bounded, which is the whole trade.
            (
                "Gepetto/EC/workerbee/approval_polling.py",
                "Gepetto/EC/workerbee/preflight.py",
                "Gepetto/EC/workerbee/tool_result_projection.py",
                "Gepetto/EC/workerbee/tool_schema.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/contracts/tests/test_tool_catalog.py::TestChannelMembership",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_schema.py::TestWorkerProjectionByteIdentical",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.governance_library_surface",
            "The MK governance modules consumed across S1, M2, the Router, persistence and E3 keep the identity, binding and reconstruction contract those consumers read.",
            "M2",
            # BL-138 AP-3b, and the reason MK could not simply be registered as a
            # leaf: seven of its modules are imported from outside its root, five
            # of them by PRODUCTION code -- `governance/store.py` alone by seven
            # modules across S1, M2, Router and E3. Bounded, an edit to
            # `store.py` ran 428 MK nodes while every one of those consumers went
            # unexercised. `governance/testing.py` is here for the same reason in
            # the other direction: thirteen suites build their fixtures from it,
            # so an API change there would land green and break them later.
            #
            # Owner is M2, NOT MK, and that is load-bearing: a family owned by MK
            # would join the MK boundary's blocking set and break
            # `test_every_owned_selector_lies_inside_the_boundary`, because its
            # evidence deliberately lives outside the prefix. Same shape as
            # `cross.failure_vocabulary`, which is M2-owned and binds S1 and
            # WorkerBee evidence.
            (
                "Gepetto/MK/governance/consistency_checks.py",
                "Gepetto/MK/governance/identity.py",
                "Gepetto/MK/governance/models.py",
                "Gepetto/MK/governance/reconstruction_oracle.py",
                "Gepetto/MK/governance/store.py",
                "Gepetto/MK/governance/testing.py",
                "Gepetto/MK/governance/tooling.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/file_service/tests/test_identity_resolver.py::TestLifecycleAndIdentity",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/router/tests/test_dto_factory.py::TestFullMapping",
                    MemberRole.WIRING,
                ),
                _member(
                    "Gepetto/persistence/tests/test_semantic_export_gate.py::TestBindingCompleteness",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.contract_declaration_surface",
            "The declaration modules consumed outside the contracts package keep the vocabulary, domain and package surface their S1, M2, WorkerBee and comms-harness consumers import.",
            "S1",
            # BL-138 AP-3b wave 2, and the third instance of the same lesson.
            # `EC.Contracts` became a bounded capability in WO-6, and eight of
            # its nine source modules are imported from outside the root -- by
            # far the most consumed capability in the system. Five of the eight
            # are already triggers of Families above (`cross.tool_catalog`,
            # `shared.tool_catalog_contract` (which absorbed
            # `cross.capability_manifest` in BL-147 AP-2), `cross.governance_diagnostics`,
            # `cross.failure_vocabulary`, and `domains/fileops.py` on
            # `shared.input_bound_parity`), so the boundary never cut those off.
            # These three carry no Family of their own. Measured with WO-6 alone
            # in the tree: `__init__.py` ran 0 of its 6 outside test consumers,
            # `domains/__init__.py` 0 of 14, `governance_vocab.py` 0 of 12 --
            # every one of them, because a bounded plan runs the 552 contracts
            # nodes and nothing else. INCOMPLETE with a GLOBAL fallback puts
            # exactly these three paths back on the full run and leaves the
            # other 17 files of the package bounded, which is the whole trade.
            #
            # Owner is S1, NOT EC.Contracts, for the reason spelled out on
            # `cross.governance_library_surface`: a Family owned by the
            # capability joins its boundary's blocking set, and this evidence
            # deliberately lives outside the prefix.
            (
                "Gepetto/EC/contracts/__init__.py",
                "Gepetto/EC/contracts/domains/__init__.py",
                "Gepetto/EC/contracts/governance_vocab.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _member(
                    "Gepetto/EC/file_service/tests/test_bounds.py::TestBoundsParity",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py::TestAccessDecisionDiagnostics",
                    MemberRole.WIRING,
                ),
                # `domains/__init__.py` re-exports the domain vocabulary and
                # `__init__.py` the package surface, so both pass vacuously for
                # a tool nobody wired. This member walks the manifest and is the
                # guard on the declaration actually reaching a dispatch entry.
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::test_dispatch_map_covers_every_manifest_tool",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.tool_failure_surface",
            "The failure-contract module consumed outside the contracts package keeps the issue code, failure class, remediation and projection vocabulary its WorkerBee, M2 and S1 consumers read.",
            "S1",
            # BL-138 AP-3c, and the fourth instance of the lesson
            # `cross.contract_declaration_surface` above spells out. WO-6 left
            # `tool_failure_contract.py` as the one consumed declaration module
            # of the package with no library-surface Family: it is bounded by
            # `ec_contracts.declaration_authority` and by `cross.failure_vocabulary`,
            # both of them EDGE-COMPLETE, so an edit to it planned T1 and ran the
            # 566 nodes those two Families name.
            #
            # Measured on `fd1739a0`: NINE production modules outside the package
            # import it -- `E3/comms_harness/capture.py`, six WorkerBee modules
            # (`approval_polling`, `loop_control`, `result_envelope`, `tool_decode`,
            # `tool_executor`, `worker_loop`) and two M2 flow modules
            # (`operation_router`, `wire_renderers`) -- and of its 24 test
            # consumers the bounded plan ran 3. Twenty-one went unexercised,
            # including the whole WorkerBee suite. Member addition was measured as
            # the alternative (T1 770n, 8/8 direct) and rejected: it closes the
            # direct proof only, and the consumers here span three foreign
            # boundaries, which is the condition this shape exists for.
            #
            # Owner is S1, NOT EC.Contracts, for the reason on
            # `cross.governance_library_surface`: a Family owned by the capability
            # joins its boundary's blocking set, and this evidence deliberately
            # lives outside the prefix.
            ("Gepetto/EC/contracts/tool_failure_contract.py",),
            EdgeQuality.INCOMPLETE,
            (
                # The SSOT parity assertion: the body-less code path and the wire
                # path must type the same class identically. It is the consumer
                # reading the declaration, not the declaration reading itself.
                _member(
                    "Gepetto/EC/workerbee/tests/test_tool_decode.py::test_decoded_from_class_parity_with_wire",
                    MemberRole.ORACLE,
                ),
                # The second projection of the same vocabulary, one boundary over.
                _member(
                    "Gepetto/M2/flow/tests/test_wire_renderers.py::test_read_issue_mapping_is_lossless",
                    MemberRole.WIRING,
                ),
                # A class that stopped reaching the wire, or a vocabulary that
                # shrank, would leave the two above passing over less. This walks
                # the whole `FailureClass` enum and pins the emitted count.
                _member(
                    "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py::test_mcp_emits_remediation_for_every_class",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.runtime_config_surface",
            "The runtime-configuration modules consumed outside Gepetto/config keep the precedence, schema and environment-key resolution their bootstrap, Router, WorkerBee, M2 and S1 consumers depend on.",
            "S1",
            # BL-138 AP-3c. `Gepetto.Config` was registered as a bounded
            # capability with one Family over `Gepetto/config/**` and one member,
            # `pytest:Gepetto/config` -- the wave-1 leaf shape. It is not a leaf.
            # Measured on `fd1739a0`: `models.py` is imported by eight production
            # modules and `loader.py` by seven, across EC.Bootstrap, EC.Router,
            # EC.WorkerBee, M2 and S1 -- FIVE foreign boundaries, more than any
            # other library surface in this file. A bounded plan ran the 80
            # `Gepetto/config` nodes and nothing else: `loader.py` executed 3 of
            # its 34 test consumers, `models.py` 1 of 29.
            #
            # The triggers enumerate the four consumed modules and deliberately
            # do NOT name `Gepetto/config/**`. `config/__init__.py` has no
            # importer outside the package and stays bounded T1 -- that trade is
            # the whole point, and `test_an_internal_config_module_stays_bounded`
            # is its pin.
            (
                "Gepetto/config/env_registry.py",
                "Gepetto/config/errors.py",
                "Gepetto/config/loader.py",
                "Gepetto/config/models.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                # Canonical loader proves env > local > base, including service
                # key mapping; consumers below independently read that result.
                _member(
                    "Gepetto/config/tests/test_loader.py::TestLoadConfig",
                    MemberRole.ORACLE,
                ),
                _member(
                    "Gepetto/config/tests/test_loader.py::TestServiceEnvOverrides",
                    MemberRole.ORACLE,
                ),
                # The same precedence chain read by a second service.
                _member(
                    "Gepetto/M2/tests/test_service_config.py::TestEnvOverride",
                    MemberRole.WIRING,
                ),
                # And the Router, whose own YAML layer sits above it: the bind
                # host must still come from the Gepetto bundle.
                _member(
                    "Gepetto/EC/router/tests/test_config_loader.py::test_router_bind_host_comes_from_gepetto_config",
                    MemberRole.WIRING,
                ),
                # A resolution that silently fell back to defaults would leave
                # every member above green. This is the guard that an unreachable
                # config layer is a named failure and not an omission.
                _member(
                    "Gepetto/EC/router/tests/test_config_loader.py::test_unreachable_config_layer_is_a_named_failure",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        _family(
            "cross.persistence_library_surface",
            "The persistence modules consumed outside Gepetto/persistence keep the database registry, identity, classification, seed and baseline contracts their S1, Registry, M2 and MK consumers depend on.",
            "S1",
            # BL-138 AP-3c, the same shape as `cross.governance_library_surface`
            # and for the same reason, one package over.
            # `persistence.managed_database_lifecycle` triggers on
            # `Gepetto/persistence/**` with one member, `pytest:Gepetto/persistence/tests`.
            # Measured on `fd1739a0`: eight of its modules are imported from
            # outside the root, across S1, EC.Registry, M2 and MK -- FOUR foreign
            # boundaries. `__init__.py` alone is imported by six production
            # modules (`EC/registry/cli.py`, both M2 sqlite stores, and MK's
            # `store.py`, `testing.py`, `tooling.py`); a bounded plan ran the 382
            # persistence nodes and 5 of its 36 consumers. `db_registry.py`
            # measured 7 of 12 direct, `seed.py` 1 of 4.
            #
            # `__init__.py` is in the trigger list although it has NO direct test
            # importer: its consumers are all one production hop away, which is
            # exactly the reach a bounded plan cannot see and the reason this
            # Family exists rather than a member list.
            #
            # Seven modules are deliberately absent and stay bounded T1: `adopt`,
            # `bootstrap`, `recovery`, `snapshot`, `snapshot_producer`,
            # `startup_integrity`, `__main__`. Five of them have no importer
            # outside the package. `bootstrap` and `snapshot` have exactly one
            # since BL-157 AP-1, the Assessment store `E3/assessment/assessment_db.py`.
            # Consumer closure adds its directory-owned assessment Family, so
            # neither needs this library surface.
            (
                "Gepetto/persistence/__init__.py",
                "Gepetto/persistence/baseline.py",
                "Gepetto/persistence/classification.py",
                "Gepetto/persistence/db_registry.py",
                "Gepetto/persistence/identity.py",
                "Gepetto/persistence/runner.py",
                "Gepetto/persistence/seed.py",
                "Gepetto/persistence/seed_validation.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                # The managed-database lifecycle as its largest consumer reads
                # it: migrations apply linearly and produce the declared schema.
                _member(
                    "Gepetto/MK/governance/tests/test_persistence_integration.py::TestGovernanceMigration",
                    MemberRole.ORACLE,
                ),
                # The same lifecycle driven by S1, which bootstraps its own
                # access database through it.
                _member(
                    "Gepetto/EC/file_service/tests/test_persistence_bootstrap.py",
                    MemberRole.WIRING,
                ),
                # And the Registry, which reads the baseline, classification and
                # identity contracts rather than the migration one.
                _member(
                    "Gepetto/EC/registry/tests/test_import_baseline.py::TestGuards",
                    MemberRole.WIRING,
                ),
                # Every member above resolves its database through the registry.
                # A registry that lost the entry would make them fixtures over
                # nothing; this is the guard that the declaration is really there.
                _member(
                    "Gepetto/MK/governance/tests/test_persistence_integration.py::TestGovernanceDbSpec::test_governance_is_in_default_registry",
                    MemberRole.NON_VACUITY,
                ),
            ),
            non_vacuity_required=True,
        ),
        # BL-147 AP-3 RETIRE: `cross.target_smoke` (the optional diagnostic
        # `powershell:Gepetto/smoke_test.ps1`) was never batched in 163 recorded
        # runs -- an optional diagnostic is not an evidence-bearing mapping, so no
        # plan ever executed it. Removed with its one member; the provider
        # context stays, since the executor still understands the provider.
    )
