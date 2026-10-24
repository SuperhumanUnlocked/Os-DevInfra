"""The M2 Family set.

Moved here by BL-138 AP-3.2 WO-2 with no semantic change; see catalog_s1.py
for why, and test_m2_catalog.py::TestModuleSplit for the proof.
"""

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


M2_FAMILY_IDS: tuple[str, ...] = (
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
    # BL-138 AP-3b WO-9. The gap closure: 119 of M2's 634 collected nodes were
    # claimed by no required member, so every edit to the store, validation,
    # policy and selection surfaces planned GLOBAL. Gap closure only -- the M2
    # boundary stays `complete=False` (PL ruling 2026-09-02).
    "m2.result_store_durability",
    "m2.validation_outcome",
    "m2.worker_policy_actions",
    "m2.instance_selection",
    # BL-138 AP-3d. The mapping half of the boundary promotion: twelve package
    # surfaces the enumerated triggers above never named.
    "m2.package_surface",
    # BL-165 AP-3 WO-3-D1: the capability gate (membership only, WO-3-C R3
    # precedent).
    "m2.capability_gate",
)



# Product-source-verified B-only selectors; no whole-Family exemption.
TIER_B_M2_SELECTORS = frozenset({
    'Gepetto/EC/workerbee/tests/integration/test_e2e.py',
    'Gepetto/M2/tests/test_bl064_execute_contract.py',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py',
    'Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_construction_with_all_fields_succeeds',
    'Gepetto/M2/tests/test_execution_router.py::TestThinRouterBoundary',
    'Gepetto/M2/tests/test_messages_passthrough.py',
    'Gepetto/M2/tests/test_profiles_api.py',
    'Gepetto/M2/tests/test_worker_discovery.py',
})


def _pytest_member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(f"pytest:{selector}", PYTEST_PROVIDER, role, derivation,
        deselected_markers=("tier_b",) if selector in TIER_B_M2_SELECTORS else ())



def _family(
    family_id: str,
    property: str,
    owner: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
    members: tuple[EvidenceMember, ...],
    *,
    fallback: str,
    non_vacuity_required: bool = False,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner=owner,
        evidence_category=EvidenceCategory.PRODUCT,
        # BL-138 AP-10 WO-A. Every Family this module builds is shipped-runtime
        # evidence: each one's triggers and member evidence lie wholly inside the
        # import closure of the launchers in `Gepetto/bin/` and the service table
        # in `EC/bootstrap/facts.py`. Constant rather than a parameter because a
        # per-call value here would be 25 copies of one fact -- and it is not
        # trusted: `tests/test_evidence_category.py` re-derives the category of
        # all 88 Families structurally and fails on any difference.
        observation_scope=ObservationScope.NOT_ASSESSED,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )



def _m2_family(
    family_id: str,
    property: str,
    triggers: tuple[str, ...],
    evidence: tuple[str, ...],
    edge_quality: EdgeQuality,
    *,
    wiring: tuple[str, ...] = (),
) -> EvidenceFamily:
    """`evidence` is the Family's own oracles; `wiring` its consumers.

    BL-138 AP-3b wave 2. `m2.displaced_s1_evidence` already binds evidence that
    lives outside `Gepetto/M2/`, so the precedent is old; what is new is naming
    the two kinds apart. A suite that consumes an M2 module proves the module
    still serves its caller -- WIRING -- and calling it an ORACLE of the M2
    property would overstate what it checks. Kept as members rather than pushed
    onto a library-surface Family in `catalog_shared.py`: the M2 boundary is not
    promoted, so a bounded plan is what these consumers need to survive, and one
    member is both cheaper and stricter than a GLOBAL fallback.
    """
    return _family(
        family_id,
        property,
        "M2",
        triggers,
        edge_quality,
        tuple(_pytest_member(selector) for selector in evidence)
        + tuple(
            _pytest_member(selector, MemberRole.WIRING) for selector in wiring
        ),
        fallback="OWNER:M2",
    )



def m2_families() -> tuple[EvidenceFamily, ...]:
    return (
        _m2_family(
            "m2.action_vocabulary",
            "M2 maintains one closed action vocabulary and classification for routable file operations.",
            (
                "Gepetto/M2/flow/action_registry.py",
                "Gepetto/M2/flow/tests/test_action_registry.py",
            ),
            ("Gepetto/M2/flow/tests/test_action_registry.py",),
            EdgeQuality.EXPLICIT,
            # AP-3c WO-3. The capability manifest reads the action registry to
            # build its action list, so a vocabulary change lands there first.
            # Measured on `fd1739a0`: `action_registry.py` planned T1 over 7
            # nodes and ran 1 of its 2 direct consumers.
            wiring=(
                "Gepetto/M2/flow/tests/test_operation_router_read.py",
                "Gepetto/EC/contracts/tests/test_capability_manifest.py",
                "Gepetto/M2/policy/tests/test_granular_actions.py",
            ),
        ),
        _m2_family(
            "m2.routing",
            "M2 routes reads, writes, polls, and unsupported operations to the correct fail-closed outcome.",
            (
                "Gepetto/M2/flow/operation_router.py",
                "Gepetto/M2/flow/tests/test_operation_router_read.py",
                "Gepetto/M2/flow/tests/test_operation_router_write.py",
                "Gepetto/M2/flow/tests/test_operation_router_skeleton.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_operation_router_read.py",
                "Gepetto/M2/flow/tests/test_operation_router_write.py",
                "Gepetto/M2/flow/tests/test_operation_router_skeleton.py",
                # BL-084 AP-3. An ORACLE of this Family's property, not a
                # consumer of it: route_write's fail-closed dispatch is what
                # the suite asserts, for the one params shape that carries no
                # `path` -- and it pins the intercept AT the seam, by making
                # the _HasPath cast itself fail if a Move ever reaches it.
                "Gepetto/M2/flow/tests/test_bl084_ap3_move_flow.py",
            ),
            EdgeQuality.INCOMPLETE,
            # BL-138 AP-3d. Two of the five members the M2 boundary promotion
            # rests on. `operation_router.py` reaches S1 through
            # `access_service.py`, so these two suites exercise the router
            # without naming it: measured, `M2.complete=True` without them took
            # `operation_router.py` from 11 of 11 transitive consumers to 9, and
            # `operation_params.py` from 10 to 9. They are WIRING -- they prove
            # the router still serves its caller, not that its routing property
            # holds.
            wiring=(
                "Gepetto/EC/file_service/tests/test_health_workspace_root.py",
                "Gepetto/EC/file_service/tests/test_mcp_writes.py",
            ),
        ),
        _m2_family(
            "m2.batch_preflight",
            "M2 validates every batch item before dispatch and preserves whole-read batch constraints.",
            (
                "Gepetto/M2/flow/operation_params.py",
                "Gepetto/M2/flow/operation_router.py",
                "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
            ),
            ("Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.poll_projection",
            "M2 poll routing and surface projection preserve ownership, continuation, and terminal outcomes.",
            (
                "Gepetto/M2/flow/operation_router.py",
                "Gepetto/M2/flow/surface_projection.py",
                "Gepetto/M2/flow/tests/test_operation_router_poll.py",
                "Gepetto/M2/flow/tests/test_surface_projection.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_operation_router_poll.py",
                "Gepetto/M2/flow/tests/test_surface_projection.py",
            ),
            EdgeQuality.INCOMPLETE,
            # BL-138 AP-3d, the third. Same seam, the projection half: without
            # it the flip took `surface_projection.py` from 10 of 10 transitive
            # consumers to 9.
            wiring=("Gepetto/EC/file_service/tests/test_mcp_writes.py",),
        ),
        _m2_family(
            "m2.confirmation_lifecycle",
            "M2 confirmation requests transition deterministically through pending, execution, rejection, and expiry.",
            (
                "Gepetto/M2/flow/confirmation_hub.py",
                "Gepetto/M2/flow/tests/test_confirmation_hub.py",
                # BL-084 AP-X-4 WO-X4b (PL ruling). AP-3 declared this suite a
                # MEMBER here but no Family's TRIGGER, so a change to it
                # selected no evidence. It went unseen because the batch that
                # asserts the partition ran before the commit that tracked the
                # file: `git ls-files` did not list it yet, and the assertion
                # passed over a path that did not exist to it.
                "Gepetto/M2/flow/tests/test_bl084_ap3_move_flow.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_confirmation_hub.py",
                # BL-084 AP-3. The same lifecycle for a request that has TWO
                # endpoints: pending holds both, approval executes against
                # re-established state, and rejection and expiry leave both
                # endpoints untouched.
                "Gepetto/M2/flow/tests/test_bl084_ap3_move_flow.py",
            ),
            EdgeQuality.EXPLICIT,
            wiring=(
                "Gepetto/M2/flow/tests/test_operation_router_write.py",
                "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py::TestApplyWorkspaceRootChangeIdempotent",
            ),
        ),
        _m2_family(
            "m2.result_wire_contracts",
            "M2 result models and wire renderers preserve outcomes, issues, signals, diagnostics, and metadata.",
            (
                "Gepetto/M2/flow/operation_result.py",
                "Gepetto/M2/flow/routed_results.py",
                "Gepetto/M2/flow/wire_result.py",
                "Gepetto/M2/flow/wire_renderers.py",
                "Gepetto/M2/flow/tests/test_operation_result.py",
                "Gepetto/M2/flow/tests/test_wire_result.py",
                "Gepetto/M2/flow/tests/test_wire_renderers.py",
            ),
            (
                "Gepetto/M2/flow/tests/test_operation_result.py",
                "Gepetto/M2/flow/tests/test_wire_result.py",
                "Gepetto/M2/flow/tests/test_wire_renderers.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            # Explicit M2 and S1 consumer suites preserve result-wire coverage
            # without widening the family to a global library surface.
            wiring=(
                "Gepetto/M2/flow/tests/test_confirmation_hub.py",
                "Gepetto/M2/flow/tests/test_validation_outcome.py",
                "Gepetto/M2/flow/tests/test_operation_router_poll.py",
                "Gepetto/M2/flow/tests/test_operation_router_read.py",
                "Gepetto/M2/flow/tests/test_surface_projection.py",
                "Gepetto/M2/flow/tests/test_whole_read_multi_batch.py",
                "Gepetto/EC/contracts/tests/test_governance_diagnostics.py",
                "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py",
                "Gepetto/EC/file_service/tests/test_mcp_delete.py",
                "Gepetto/EC/file_service/tests/test_mcp_governance.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
            ),
        ),
        _m2_family(
            "m2.sessions",
            "M2 session and request stores preserve creation, approval, denial, expiry, refresh, and revocation semantics.",
            (
                "Gepetto/M2/identity/session_manager.py",
                "Gepetto/M2/identity/stores/session_request_store.py",
                "Gepetto/M2/identity/stores/session_store.py",
                "Gepetto/M2/identity/stores/sqlite_session_request_store.py",
                "Gepetto/M2/identity/stores/sqlite_session_store.py",
                "Gepetto/M2/identity/tests/test_session_manager.py",
                "Gepetto/M2/identity/tests/test_session_request_store.py",
                # WO-9: the two store modules the four above are built on. They
                # matched no trigger, so editing the sqlite connection helper or
                # the in-memory store re-ran nothing that checks session
                # semantics.
                "Gepetto/M2/identity/stores/_sqlite_conn.py",
                "Gepetto/M2/identity/stores/in_memory_store.py",
            ),
            (
                "Gepetto/M2/identity/tests/test_session_manager.py",
                "Gepetto/M2/identity/tests/test_session_request_store.py",
            ),
            EdgeQuality.INCOMPLETE,
            # AP-3c WO-3. The one S1 suite that imports the session stores
            # directly. It cost nothing then -- those modules were GLOBAL under
            # the incomplete M2 boundary, so the consumer already ran -- and it
            # is what AP-3b-2 3.2 measured as the single member standing between
            # `M2.complete=True` and a clean DIRECT proof: without it the flip
            # dropped this file for `session_store.py` and
            # `session_request_store.py` alike.
            #
            # BL-138 AP-3d adds the other two, which close the TRANSITIVE half.
            # Both reach the session stores through S1's `access_service.py`, so
            # they exercise session semantics without naming a session module:
            # measured, `M2.complete=True` without them took
            # `session_manager.py` from 10 of 10 transitive consumers to 8 and
            # both sqlite session stores from 9 to 7.
            wiring=(
                "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
                "Gepetto/EC/file_service/tests/test_persistence_bootstrap.py",
                "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
            ),
        ),
        _m2_family(
            "m2.displaced_s1_evidence",
            "S1-located identity, authorization, and approval evidence continues to protect M2 enforcement semantics.",
            (
                "Gepetto/EC/file_service/identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_ops_authz.py",
                "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py",
            ),
            (
                "Gepetto/EC/file_service/tests/test_identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_ops_authz.py",
                "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.governance_bundle",
            "M2 assembles the governed worker profile, permissions, limits, and loop policy without bootstrap leakage.",
            (
                "Gepetto/M2/policy/governance_bundle.py",
                "Gepetto/M2/tests/test_governance_bundle.py",
                # WO-9: the bundle contract suite proves the same property from
                # the other side and owned 21 of the 119 unowned nodes.
                "Gepetto/M2/tests/test_bl077_ap3_bundle_contract.py",
            ),
            (
                "Gepetto/M2/tests/test_governance_bundle.py",
                "Gepetto/M2/tests/test_bl077_ap3_bundle_contract.py",
            ),
            EdgeQuality.EXPLICIT,
            # AP-3c WO-3. `policy/governance_bundle.py` is imported by no
            # production module outside M2, but three suites read the bundle it
            # assembles: the WorkerBee end-to-end journey, the profile contract,
            # and M2's own profiles API. Measured on `fd1739a0`: T1 over 42
            # nodes running 2 of 5 direct consumers. `m2.thin_boundary_sentinel`
            # triggers on the same module and needs no members of its own -- the
            # plan for that path selects both Families, so these three cover it.
            wiring=(
                "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
                "Gepetto/EC/workerbee/tests/test_bl077_ap3_profile_contract.py",
                "Gepetto/M2/tests/test_profiles_api.py",
            ),
        ),
        _m2_family(
            "m2.s2_forwarding",
            "M2 forwards chat requests and message history to S2 with bounded transport-failure projection.",
            (
                "Gepetto/M2/flow/execution_router.py",
                "Gepetto/M2/tests/test_ap10_m2_routing.py",
                "Gepetto/M2/tests/test_messages_passthrough.py",
            ),
            (
                "Gepetto/M2/tests/test_ap10_m2_routing.py",
                "Gepetto/M2/tests/test_messages_passthrough.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.s5_forwarding",
            "M2 forwards worker execution to S5 with governance, endpoint, bootstrap, and transport semantics intact.",
            (
                "Gepetto/M2/flow/execution_router.py",
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_execution_router.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
            ),
            (
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_execution_router.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.component_journey",
            "The M2 execute component journey preserves routing, governance, response, and unavailable-state behavior.",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_m2_execution_integration.py",
                # WO-9: two of the three `service.py` consumer suites that live
                # outside `Gepetto/M2/`. They drive the same execute journey end
                # to end, so an edit to `service.py` has to trigger them.
                "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
                "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
            ),
            ("Gepetto/M2/tests/test_m2_execution_integration.py",),
            EdgeQuality.INCOMPLETE,
            wiring=(
                "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
                "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
            ),
        ),
        _m2_family(
            "m2.caller_gate",
            "M2 UI execution and result endpoints fail closed unless effective origin and governed caller binding agree.",
            (
                "Gepetto/M2/caller_gate.py",
                "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
            ),
            ("Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.correlation",
            "M2 requires canonical correlation identity and preserves it across execute and result boundaries.",
            (
                "Gepetto/M2/correlation_contract.py",
                "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
            ),
            (
                "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            # AP-3c WO-3. The downstream contract suite reads the same
            # correlation identity on the result side. Measured on `fd1739a0`:
            # `correlation_contract.py` planned T1 over 17 nodes and ran 1 of
            # its 2 direct consumers.
            wiring=("Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",),
        ),
        _m2_family(
            "m2.result_capture",
            "M2 capture hooks persist exactly one terminal result for the governed correlation and caller slot.",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
            ),
            ("Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.execute_dto",
            "M2 execute DTOs expose a discriminated, fail-closed UI response and error contract.",
            (
                "Gepetto/M2/dtos/ui/execute.py",
                "Gepetto/M2/tests/test_bl064_execute_contract.py",
            ),
            ("Gepetto/M2/tests/test_bl064_execute_contract.py",),
            EdgeQuality.EXPLICIT,
            # AP-3c WO-3. Three suites build or assert the execute DTO from the
            # request side. Measured on `fd1739a0`: `dtos/ui/execute.py` planned
            # T1 over 15 nodes -- the smallest bounded plan in M2 -- and ran 1
            # of its 4 direct consumers.
            wiring=(
                "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
                "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
                "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
            ),
        ),
        _m2_family(
            "m2.profile_dto",
            "M2 profile DTOs preserve unified runtime and governed worker profile shapes.",
            (
                "Gepetto/M2/dtos/ui/profiles.py",
                "Gepetto/M2/tests/test_dtos_ui_profiles.py",
                "Gepetto/M2/tests/test_profiles_api.py",
            ),
            (
                "Gepetto/M2/tests/test_dtos_ui_profiles.py",
                "Gepetto/M2/tests/test_profiles_api.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.config_dynamic_endpoint",
            "M2 configuration and dynamic endpoint resolution obey precedence, normalization, and deterministic selection.",
            # BL-138 AP-X-3-FIX (F138-10) drops the bootstrap claim AP-3b WO-9
            # added here -- `Gepetto/EC/bootstrap/tests/test_ports.py`, as both
            # a trigger and a WIRING member.
            #
            # It was not a consumer. Measured: that module imports nothing from
            # `Gepetto.M2`; M2 appears in it only as the literal
            # `-m Gepetto.M2.service` and a port constant, both owned by
            # `EC/bootstrap/facts.py` and already proven by the EC.Bootstrap
            # Family that selects that module root. As WIRING evidence it could
            # not fail for an M2 reason, so nothing this Family asserts was
            # resting on it.
            #
            # The trigger was the expensive half. `m2.config_dynamic_endpoint`
            # is INCOMPLETE, so naming a path here pulls it into M2's
            # containment: editing `test_ports.py` planned T2 over 36 Families
            # and 2107 nodes, while every one of its siblings in the same
            # directory planned T1 over 2. A bootstrap test paid an M2 gate for
            # a claim M2 did not need.
            #
            # The property itself keeps both of its halves: the bootstrap side
            # in `test_ports.py` under its own owner, and the M2 side in
            # `test_service_config.py`, which is an ORACLE of this Family two
            # lines below and covers `GEPETTO_M2_PORT` precedence directly.
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_service_config.py",
            ),
            (
                "Gepetto/M2/tests/test_dynamic_endpoint.py",
                "Gepetto/M2/tests/test_service_config.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.discovery",
            "M2 worker discovery filters runtime capability and carries governed worker metadata without legacy sources.",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_worker_discovery.py",
            ),
            ("Gepetto/M2/tests/test_worker_discovery.py",),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.thin_boundary_sentinel",
            "M2 boundaries remain thin and do not import worker execution internals across the orchestration seam.",
            (
                "Gepetto/M2/flow/execution_router.py",
                "Gepetto/M2/policy/governance_bundle.py",
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_execution_router.py",
            ),
            ("Gepetto/M2/tests/test_execution_router.py::TestThinRouterBoundary",),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        # --- BL-138 AP-3b WO-9: the gap closure ---------------------------------
        _m2_family(
            "m2.result_store_durability",
            "The pending and result stores keep a submitted execution recoverable: retention, lock contracts and the downstream status a caller reads survive a process restart.",
            (
                # A glob, so a store added later is triggered without a catalog
                # edit. `service.py` is here because it is what constructs and
                # reads these stores, and the retention and lock behaviour a
                # caller sees is decided there.
                "Gepetto/M2/flow/stores/**",
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
                "Gepetto/M2/tests/test_bl063_lock_contracts.py",
                "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
            ),
            (
                # The directory, matching the glob trigger: 57 of the 119 unowned
                # nodes were in this tree, and enumerating them would have decayed
                # on the next store test.
                "Gepetto/M2/flow/stores/tests",
                "Gepetto/M2/tests/test_bl063_ap4_downstream_contract.py",
                "Gepetto/M2/tests/test_bl063_lock_contracts.py",
                "Gepetto/M2/tests/test_bl104_nonblocking_s5.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            # The one suite outside M2 that reads the sqlite stores. Measured:
            # without it, `sqlite_result_store.py` went from running 1 of 1
            # outside consumer to 0 of 1 the moment this Family bounded it.
            #
            # AP-3c WO-3 adds the four M2 suites that read the stores through
            # `service.py` rather than directly: the correlation contract and
            # the caller gate both assert what a caller reads back after a
            # restart, the capture hooks write the terminal result, and the
            # confirmation hub holds the pending row. Measured on `fd1739a0`:
            # `sqlite_result_store.py` planned T1 over 72 nodes and ran 4 of its
            # 7 direct consumers, `pending_store.py` 2 of 3.
            wiring=(
                "Gepetto/persistence/tests/test_sqlite_floor_and_wal.py",
                "Gepetto/M2/flow/tests/test_confirmation_hub.py",
                "Gepetto/M2/tests/test_bl063_ap3_correlation_contract.py",
                "Gepetto/M2/tests/test_bl063_ap5_caller_gate.py",
                "Gepetto/M2/tests/test_bl103_ap3_capture_hooks.py",
            ),
        ),
        _m2_family(
            "m2.validation_outcome",
            "A rejected or repaired execution request yields one declared validation outcome, never a silent pass-through.",
            (
                "Gepetto/M2/flow/validation_outcome.py",
                "Gepetto/M2/flow/tests/test_validation_outcome.py",
            ),
            ("Gepetto/M2/flow/tests/test_validation_outcome.py",),
            EdgeQuality.DERIVABLE_COMPLETE,
            wiring=(
                "Gepetto/M2/flow/tests/test_confirmation_hub.py",
            ),
        ),
        _m2_family(
            "m2.worker_policy_actions",
            "Worker policy resolves a granular action to one authorization outcome that the access service and the governance bundle agree on.",
            (
                "Gepetto/EC/file_service/access_service.py",
                "Gepetto/M2/policy/worker_policy.py",
                "Gepetto/M2/policy/tests/test_granular_actions.py",
            ),
            ("Gepetto/M2/policy/tests/test_granular_actions.py",),
            EdgeQuality.DERIVABLE_COMPLETE,
            # The two consumers of `worker_policy` outside M2. Measured: bounding
            # the module without them took it from 2 of 2 outside consumers
            # executed to 0 of 2 -- the wave-1 failure mode, caught before the
            # fact this time.
            # AP-3c WO-3 adds the third: the governance bundle suite is where
            # the two sides of this property -- access service and bundle -- are
            # asserted to agree. Measured on `fd1739a0`: T1 over 92 nodes,
            # 2 of 3 direct consumers.
            wiring=(
                "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
                "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
                "Gepetto/M2/tests/test_governance_bundle.py",
            ),
        ),
        _m2_family(
            "m2.instance_selection",
            "Instance selection is deterministic over observed registry state, and the token ceiling it derives is capped from a real ceiling or omitted, never fabricated.",
            (
                "Gepetto/M2/service.py",
                "Gepetto/M2/tests/test_bl077_ap2_instance_selection.py",
                "Gepetto/M2/tests/test_bl077_ap4a_max_tokens_cap.py",
            ),
            (
                "Gepetto/M2/tests/test_bl077_ap2_instance_selection.py",
                "Gepetto/M2/tests/test_bl077_ap4a_max_tokens_cap.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        # --- BL-138 AP-3d: the mapping half of `complete=True` ------------------
        _m2_family(
            "m2.package_surface",
            "The M2 surfaces that carry no behaviour of their own - the package re-exports its callers import, and the fact sheet that documents them - stay claimed by M2 evidence instead of falling through the boundary unnamed.",
            (
                # Not a package surface, and mapped here for the same reason they
                # are: under a complete boundary every tracked path owes a
                # trigger, and this one owed none. The seven capability
                # boundaries map their own FACT_SHEET.md through `<root>/**`
                # without noticing -- M2 enumerates, so it has to be named.
                "Gepetto/M2/FACT_SHEET.md",
                "Gepetto/M2/__init__.py",
                "Gepetto/M2/boundary/__init__.py",
                "Gepetto/M2/dtos/__init__.py",
                "Gepetto/M2/dtos/ui/__init__.py",
                "Gepetto/M2/flow/__init__.py",
                "Gepetto/M2/flow/tests/__init__.py",
                "Gepetto/M2/identity/__init__.py",
                "Gepetto/M2/identity/stores/__init__.py",
                "Gepetto/M2/identity/tests/__init__.py",
                "Gepetto/M2/policy/__init__.py",
                "Gepetto/M2/policy/tests/__init__.py",
                "Gepetto/M2/tests/__init__.py",
            ),
            # INCOMPLETE, and that is the whole design. `complete=True` promises
            # a two-directional partition: nothing the boundary owns is unmapped,
            # and nothing it collects is unowned. AP-3b WO-9 closed the collected
            # half (119 of 634 nodes). The mapped half was never measured for M2
            # and was open by twelve: these package surfaces matched no trigger,
            # so under the promotion they would have been contained by an owner
            # lookup rather than claimed by a property. This Family claims them.
            #
            # Measured alternatives, both rejected before this one was written:
            # a `Gepetto/M2/**` trigger closes the gap and takes FIFTEEN modules
            # from bounded T1 to owner-contained T2 -- `action_registry.py`,
            # `routed_results.py`, both stores, `worker_policy.py` and the rest --
            # because a Family matching every M2 path forces the containment
            # branch on every M2 path. DERIVABLE_COMPLETE over these twelve closes
            # it and bounds them to a three-node plan, dropping their consumers:
            # `M2/__init__.py` went from 8 of 8 direct consumers to 0. INCOMPLETE
            # with the M2 owner fallback costs neither: measured across all 251
            # tracked production modules, zero regressions against the catalog
            # with the promotion and zero against the catalog without it. These
            # twelve plan exactly the contained T2 they would have planned anyway
            # -- the difference is that a Family now names them.
            #
            # **M2's mapping half is an enumeration, not a prefix.** The seven
            # capability boundaries each carry one `<root>/**` trigger, so nothing
            # under them can ever be unmapped and
            # `test_the_trigger_is_a_prefix_not_an_enumeration` pins that as the
            # reason their `complete=True` survives the next file added. M2 is
            # thirty-four Families over enumerated triggers and cannot have that
            # property: **every new file under `Gepetto/M2/` reopens the partition
            # proof.** A red `TestM2CompletenessPartition` after adding an M2 file
            # means *map it* -- name it in the Family whose property it belongs
            # to, or here if it is a package surface. That is the design working,
            # not a defect in it.
            # Existing functional consumers construct both DTOs via public
            # package exports. The retired __all__ metadata pin is not restored.
            ("Gepetto/M2/tests/test_dtos_ui_profiles.py::TestUnifiedProfileDTOConstruction::test_construction_with_all_fields_succeeds",),
            EdgeQuality.INCOMPLETE,
        ),
        # BL-165 AP-3 WO-3-D1. The one M2 decision site for capability calls:
        # identity + grant precheck, final authorization with revalidation,
        # approval/poll re-entry, and the AC7 grant-declaration check.
        _m2_family(
            "m2.capability_gate",
            "M2 decides every capability call once: identity and grant precheck, a final "
            "authorization that revalidates MK state, and approval/poll re-entry by requester.",
            (
                "Gepetto/M2/policy/capability_gate.py",
                "Gepetto/M2/policy/tests/test_capability_gate.py",
            ),
            ("Gepetto/M2/policy/tests/test_capability_gate.py",),
            EdgeQuality.EXPLICIT,
        ),
    )

