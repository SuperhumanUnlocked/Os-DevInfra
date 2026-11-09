"""The S1 Family set.

Moved here by BL-138 AP-3.2 WO-2 with no semantic change: these Families were
declared inline inside `representative_catalog()`, which was the one domain
without a module of its own and the reason `catalog.py` reached its size
guard. The proof that the move changed nothing is a catalog fingerprint
recorded before and after (test_s1_catalog.py::TestModuleSplit).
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


S1_FAMILY_IDS: tuple[str, ...] = (
    "s1.workspace_path_containment",
    "s1.file_io_search_resource_bounds",
    "shared.input_bound_parity",
    "s1.http_projection",
    "s1.mcp_projection",
    "m2.identity_binding",
    "governance.ops_authorization",
    "governance.session_approval_poll",
    "s1.workspace_root_isolation",
    "s1.pending_write_integrity",
    "s1.persistence_bootstrap",
    "s1.ui_dto_response_shape",
    "shared.tool_catalog_contract",
    "s1.package_surface",
    "s1.file_action_executor",
)


# Product-source-verified B-only selectors (BL-178 WO-1a-A, product 9b104dab:
# 0 nodes under -m "not tier_b"); mixed suites remain unmarked. Untagged, each
# collected nothing at T1/T2 and refused the batch after its tests had passed.
TIER_B_S1_SELECTORS = frozenset({
    'Gepetto/EC/file_service/tests/test_bl084_ap2_edit_result_shape.py',
    'Gepetto/EC/file_service/tests/test_dtos_ui.py',
    'Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py',
    'Gepetto/EC/file_service/tests/test_mcp_failure_emission.py',
    'Gepetto/EC/file_service/tests/test_schema_fingerprint.py',
})


def _pytest_member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(f"pytest:{selector}", PYTEST_PROVIDER, role, derivation,
        deselected_markers=("tier_b",) if selector in TIER_B_S1_SELECTORS else ())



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
        # per-call value here would be 13 copies of one fact -- and it is not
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



def s1_families() -> tuple[EvidenceFamily, ...]:
    """The S1-owned and S1-triggered Family set."""
    return (
        _family(
            "s1.workspace_path_containment",
            "S1 path resolution keeps requested resources inside the bound workspace root.",
            "S1",
            (
                "Gepetto/EC/file_service/path_resolver.py",
                "Gepetto/EC/file_service/tests/test_path_resolver.py",
                # BL-147 AP-2 S1 partition (census 6.1): a member that is not a
                # trigger is evidence that never fires on an edit to itself.
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move.py",
            ),
            EdgeQuality.EXPLICIT,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_write_executor.py::test_path_resolution_failure_domain_error", MemberRole.WIRING),
                _pytest_member("Gepetto/EC/file_service/tests/test_path_resolver.py"),
                # BL-138 AP-3c WO-4. `path_resolver.py` is imported by S1's own
                # `file_ops.py` and `write_executor.py` and by M2's
                # `flow/operation_router.py`, which resolves every routed path
                # through it. Measured on `fd1739a0`: T1 over 19 nodes -- the
                # smallest bounded plan in S1 -- running 1 of its 4 direct
                # consumers, so a containment change landed green while the
                # three suites that exercise it never ran. WIRING, not ORACLE:
                # they prove the resolver still serves its callers, not that
                # containment holds.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py",
                    MemberRole.WIRING,
                ),
                _pytest_member(
                    "Gepetto/M2/flow/tests/test_operation_router_read.py",
                    MemberRole.WIRING,
                ),
                _pytest_member(
                    "Gepetto/M2/flow/tests/test_operation_router_write.py",
                    MemberRole.WIRING,
                ),
                # BL-084 AP-3. ORACLE: containment for a TWO-endpoint operation
                # is this Family's property applied to a case it had no evidence
                # for -- both Move endpoints jailed in ONE workspace, and the
                # link-leaf rule that has to run BEFORE resolution because
                # following the leaf is what erases the distinction the rule
                # exists to draw.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move.py"
                ),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.file_io_search_resource_bounds",
            "S1 file operations and search enforce content, result, path, and resource bounds.",
            "S1",
            (
                "Gepetto/EC/file_service/bounds.py",
                "Gepetto/EC/file_service/file_ops.py",
                "Gepetto/EC/file_service/tests/test_bounds.py",
                "Gepetto/EC/file_service/tests/test_file_ops.py",
                "Gepetto/EC/file_service/tests/test_mcp_search_content.py",
                # BL-138 AP-3b WO-9/10 gap closure: the list-cap suite proves the
                # result bound this Family claims and owned 11 of the 68 nodes
                # under `Gepetto/EC/file_service/` that no required member
                # claimed.
                "Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_file_ops.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_bounds.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_search_content.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_bl077_ap6_list_cap.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "shared.input_bound_parity",
            "Canonical file-operation input bounds agree across declarations and runtime seams.",
            "S1",
            (
                "Gepetto/EC/contracts/domains/fileops.py",
                "Gepetto/EC/contracts/tests/test_domain_fileops.py",
                "Gepetto/EC/contracts/tests/test_runtime_alignment.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/contracts/tests/test_domain_fileops.py"),
                _pytest_member("Gepetto/EC/contracts/tests/test_runtime_alignment.py"),
                # BL-138 AP-3b WO-10, closing discovery R3. The property is
                # *parity* between the canonical declaration and the runtime
                # seam, and both members above stand on the declaration side:
                # measured, an edit to `contracts/domains/fileops.py` planned T1
                # over 87 nodes and ran neither `bounds.py` nor anything that
                # reads it, so a bound could move in the declaration and the S1
                # consumer would never be asked whether it still agreed. This is
                # the runtime half of the same parity, and it is an ORACLE
                # because it decides the property rather than wiring it.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bounds.py::TestBoundsParity"
                ),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "s1.http_projection",
            "S1 HTTP routes preserve file-operation request, response, and failure semantics.",
            "S1",
            (
                "Gepetto/EC/file_service/adapters/http_adapter.py",
                "Gepetto/EC/file_service/adapters/http_common.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_fileops.py",
                "Gepetto/EC/file_service/tests/test_http_adapter.py",
                # BL-147 AP-2 S1 partition (census 6.1): the two BL-084 members
                # below, now also triggers.
                "Gepetto/EC/file_service/tests/test_bl084_ap2_edit_result_shape.py",
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py",
            ),
            EdgeQuality.EXPLICIT,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_http_adapter.py"),
                # BL-084 AP-2. The canonical edit-result shape is a RESPONSE
                # semantic, which is this Family's property: it asserts what an
                # HTTP edit body carries (diff, diff_truncated, diff_bytes) and
                # what it must not (content_after). A trigger too since BL-147
                # AP-2 (S1 partition).
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap2_edit_result_shape.py"
                ),
                # BL-084 AP-3 WO-3-C. The new /access_move route, asserted as
                # this Family's property reads: the request model, the response
                # body, and the failure semantics -- the last of which is
                # checked AGAINST the MCP body, so "preserve" means the same
                # thing on both transports rather than each one separately.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py"
                ),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.mcp_projection",
            "S1 MCP tools preserve file-operation inputs, outputs, errors, and write dispatch.",
            "S1",
            (
                "Gepetto/EC/file_service/adapters/mcp_adapter.py",
                "Gepetto/EC/file_service/tests/test_mcp_reads.py",
                "Gepetto/EC/file_service/tests/test_mcp_writes.py",
                # WO-10. These three were already MEMBERS and not triggers,
                # which is evidence that never fires on an edit to itself: the
                # delete, multi-read and tree suites ran only when someone
                # touched the adapter or the two suites above. Each was
                # unmapped and therefore already GLOBAL, so mapping them here
                # costs nothing and is what a future completeness proof needs.
                "Gepetto/EC/file_service/tests/test_mcp_delete.py",
                "Gepetto/EC/file_service/tests/test_mcp_read_multi.py",
                "Gepetto/EC/file_service/tests/test_mcp_tree.py",
                # BL-147 AP-2 S1 partition (census 6.1). WO-10 kept
                # `test_mcp_failure_emission.py` a member only: as a trigger of
                # this INCOMPLETE Family against an INCOMPLETE S1 boundary it
                # dragged an edit to it from T1 (16 nodes, via the complete
                # `cross.failure_vocabulary`) to GLOBAL. The S1 partition now
                # needs it mapped, and with the boundary complete the same edit
                # is S1 owner containment rather than GLOBAL. It is deliberately
                # NOT added to `cross.tool_failure_surface`, whose GLOBAL fallback
                # would restore exactly the GLOBAL WO-10 measured.
                "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py",
                "Gepetto/EC/file_service/tests/test_bl084_ap2_edit_result_shape.py",
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py",
                # HTTP transport of the same MCP tools: auth, config, entry,
                # the candidate provisioner, and the suites that prove them.
                "Gepetto/EC/file_service/adapters/mcp_http_auth.py",
                "Gepetto/EC/file_service/adapters/mcp_http_config.py",
                "Gepetto/EC/file_service/adapters/mcp_http_entry.py",
                "tools/provision_mcp_http_candidate.py",
                "Gepetto/EC/file_service/tests/test_mcp_http_auth.py",
                "Gepetto/EC/file_service/tests/test_mcp_http_config.py",
                "Gepetto/EC/file_service/tests/test_mcp_http_entry.py",
                "Gepetto/EC/file_service/tests/test_mcp_http_isolation.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_reads.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_writes.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_delete.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_read_multi.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_tree.py"),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_mcp_failure_emission.py"
                ),
                # BL-084 AP-2. "outputs" and "errors" in this Family's property
                # are exactly what the suite pins: the shaped edit body on the
                # MCP wire (including the dry run, which used to carry the whole
                # post-edit file) and the remediation the three stale-safe edit
                # tokens now project. A trigger too since BL-147 AP-2.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap2_edit_result_shape.py"
                ),
                # BL-084 AP-3 WO-3-C. "inputs, outputs, errors, and write
                # dispatch" in this Family's property, for the tool the BL
                # adds: the handler and its dispatch row, the success body,
                # and two typed refusals with the remediation each projects.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py"
                ),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_http_auth.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_http_config.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_http_entry.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_http_isolation.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "m2.identity_binding",
            "Process-anchor and IP bindings resolve an S1 request to the governed M2 client identity.",
            "M2",
            (
                "Gepetto/EC/file_service/access_service.py",
                "Gepetto/EC/file_service/identity_resolver.py",
                "Gepetto/EC/file_service/tests/test_client_settings.py",
                "Gepetto/EC/file_service/tests/test_identity_resolver.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_identity_resolver.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_client_settings.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "governance.ops_authorization",
            "Governance settings and operations authorize S1 actions and preserve denial semantics.",
            "M2",
            (
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py",
                "Gepetto/EC/file_service/tests/test_client_settings.py",
                "Gepetto/EC/file_service/tests/test_denied_failure_class.py",
                "Gepetto/EC/file_service/tests/test_ops_authz.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_ops_authz.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_denied_failure_class.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "governance.session_approval_poll",
            "Session requests, approvals, denials, revocation, and poll outcomes form one governed lifecycle.",
            "M2",
            (
                "Gepetto/EC/file_service/access_service.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py",
                "Gepetto/EC/file_service/tests/test_mcp_governance.py",
                "Gepetto/EC/file_service/tests/test_ops_sessions_wire.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_ops_sessions_wire.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_governance.py"),
            ),
            fallback="GLOBAL",
        ),
        _family(
            "s1.workspace_root_isolation",
            "Concurrent clients retain isolated workspace roots across S1 request handling.",
            "S1",
            (
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py",
                "Gepetto/EC/file_service/access_service.py",
                "Gepetto/EC/file_service/adapters/http_deps.py",
                "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py",
                # WO-10: the health endpoint reports the resolved root per
                # client, so its suite proves the same isolation from the other
                # side. 10 unclaimed nodes.
                "Gepetto/EC/file_service/tests/test_health_workspace_root.py",
            ),
            EdgeQuality.EXPLICIT,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter", MemberRole.WIRING),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_workspace_root_per_client.py"
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_health_workspace_root.py"
                ),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.pending_write_integrity",
            "Pending and automatic writes preserve pre-hash, staged content, and final-file integrity.",
            "S1",
            (
                "Gepetto/EC/file_service/access_service.py",
                "Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py",
                "Gepetto/EC/file_service/pending_maintenance.py",
                "Gepetto/EC/file_service/tests/test_mcp_edit.py",
                "Gepetto/EC/file_service/tests/test_write_executor.py",
                "Gepetto/EC/file_service/write_executor.py",
                # BL-147 AP-2 S1 partition (census 6.1, PL ruling 2026-09-23).
                # The BL-084 suites and the governance suite were members but not
                # triggers; the pin in test_consumer_containment.TRIGGER_PINS
                # moved with this ruling -- it was the containment decision the
                # pin reserved for its owner.
                "Gepetto/EC/file_service/tests/test_bl084_ap1_dispatch_and_wire.py",
                "Gepetto/EC/file_service/tests/test_bl084_ap1_stale_safe_edit.py",
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move.py",
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move_surface.py",
                "Gepetto/EC/file_service/tests/test_mcp_governance.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_http_adapter.py::TestOpsReadEndpoints", MemberRole.WIRING),
                _pytest_member("Gepetto/EC/file_service/tests/test_write_executor.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_mcp_edit.py"),
                # BL-084 AP-1. ORACLE, not WIRING: these two do not merely
                # exercise the pending/write surfaces, they assert this
                # Family's property directly -- that a write is applied only to
                # the bytes it was computed from (pre-hash), that what the
                # operator approved is what reaches disk (staged content), and
                # that the file's own line endings survive the round trip
                # (final-file integrity). The first covers the file_ops half,
                # the second the router/Hub/adapter half.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap1_stale_safe_edit.py"
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap1_dispatch_and_wire.py"
                ),
                # BL-138 AP-3c WO-4. The three suites that read the pending and
                # write surfaces without naming either oracle above. Measured on
                # `fd1739a0`: `write_executor.py` planned T1 over 35 nodes and
                # ran 1 of its 3 direct consumers, `pending_maintenance.py` 0 of
                # 1 -- the startup path that reconciles stale pending rows had
                # no evidence bound to it at all.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
                    MemberRole.WIRING,
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_mcp_governance.py",
                    MemberRole.WIRING,
                ),
                _pytest_member(
                    "Gepetto/M2/flow/tests/test_confirmation_hub.py",
                    MemberRole.WIRING,
                ),
                # BL-084 AP-3. ORACLE: this Family's property in Move's terms --
                # a move is carried out only on the objects it was authorized
                # for. The guard is a pair of endpoint fingerprints rather than
                # a content pre-hash, and the suite asserts that every way
                # either endpoint can drift is refused BEFORE the primitive
                # runs, with nothing overwritten.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move.py"
                ),
                # BL-084 AP-3 WO-3-B. The same property one layer out: an
                # approval arriving through the Ops surface applies the move
                # only to the endpoints it was approved for, and a drifted one
                # is refused with nothing moved.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move_surface.py"
                ),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.persistence_bootstrap",
            "S1 persistence bootstrap and startup maintenance produce a usable current schema.",
            "S1",
            (
                "Gepetto/EC/file_service/migrations/001_initial_schema.sql",
                "Gepetto/EC/file_service/migrations/002_pending_writes.sql",
                # BL-147 AP-2 S1 partition (census 6.1): the later migrations are
                # the same schema chain the bootstrap applies, and
                # `test_support.py` prepares a DB through the same
                # `MigrationRunner`.
                "Gepetto/EC/file_service/migrations/003_pending_client_root.sql",
                "Gepetto/EC/file_service/migrations/004_drop_sessions_status.sql",
                "Gepetto/EC/file_service/migrations/005_execution_results.sql",
                "Gepetto/EC/file_service/migrations/006_pending_move.sql",
                "Gepetto/EC/file_service/test_support.py",
                "Gepetto/EC/file_service/tests/test_persistence_bootstrap.py",
                "Gepetto/EC/file_service/tests/test_startup_maintenance.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_persistence_bootstrap.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_startup_maintenance.py"),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "s1.ui_dto_response_shape",
            "S1 UI-facing governance and session DTOs reject drift and preserve response shapes.",
            "S1",
            (
                "Gepetto/EC/file_service/dtos/ui/governance.py",
                "Gepetto/EC/file_service/dtos/ui/sessions.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py",
                "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py",
                # WO-10: the pending-response half of the same session DTO
                # contract, and the single largest unclaimed suite under S1 at
                # 34 nodes.
                "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py",
                # BL-147 AP-2 S1 partition (census 6.1).
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move_surface.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            (
                _pytest_member("Gepetto/EC/file_service/tests/test_dtos_ui.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py"),
                _pytest_member("Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py"),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py"
                ),
                # BL-084 AP-3. ORACLE: the DTO change this AP makes is only
                # worth anything if the shape survives to the body an operator
                # screen reads, and this suite asserts it there -- through the
                # real app, on a Move row and a write row side by side.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move_surface.py"
                ),
            ),
            fallback="OWNER:S1",
        ),
        _family(
            "shared.tool_catalog_contract",
            "Capability manifest, MCP schema, and dispatch surfaces agree with canonical tool declarations, "
            "and S1 capability declarations retain tool, action, parameter, facet, and dispatch meaning "
            "across projections.",
            "S1",
            (
                "Gepetto/EC/contracts/capability_manifest.py",
                "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                "Gepetto/EC/contracts/tests/test_capability_manifest.py",
                "Gepetto/EC/contracts/tool_catalog.py",
                "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
                # BL-147 AP-2 S1 partition (census 6.1).
                "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py",
            ),
            EdgeQuality.INCOMPLETE,
            (
                _pytest_member("Gepetto/EC/contracts/tests/test_capability_manifest.py"),
                _pytest_member(
                    "Gepetto/EC/contracts/tests/test_adapter_parity.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_schema_fingerprint.py",
                    MemberRole.WIRING,
                    MemberDerivation.SELF_DERIVED,
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py",
                    MemberRole.NON_VACUITY,
                ),
                # BL-147 AP-2 MERGE of `cross.capability_manifest` (same owner,
                # edge and fallback; its four triggers are a subset of the six
                # above). Its two behavioural ORACLE nodes are carried over by
                # name: the whole-file member above is NON_VACUITY, so without
                # them the merge would demote them from oracle to guard.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py"
                    "::test_access_read_behavioral_parity_success_and_error"
                ),
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_mcp_manifest_pilot.py::TestWriteApproveThroughSeam"
                ),
                # BL-084 AP-3 WO-3-C. "dispatch surfaces agree with canonical
                # tool declarations" is precisely the defect this suite closes:
                # registration walked the whole manifest, so `channels` was a
                # declaration nothing enforced. The suite asserts the seam
                # honours it, in both directions.
                _pytest_member(
                    "Gepetto/EC/file_service/tests/test_bl084_ap3_move_channels.py"
                ),
            ),
            fallback="GLOBAL",
            non_vacuity_required=True,
        ),
        # BL-147 AP-2 S1 partition (census 6.1), `m2.package_surface` the
        # precedent. These paths carry no behaviour of their own, and so no other
        # Family claimed them -- which is exactly what kept the S1 partition
        # proof from holding. INCOMPLETE like its M2 twin: a re-export module
        # changes what callers anywhere import, so the mapping cannot be stated
        # complete; with the S1 boundary complete that is owner containment.
        _family(
            "s1.package_surface",
            "The S1 surfaces that carry no behaviour of their own - the package markers and UI DTO "
            "re-exports its callers import, the access-service fact sheet and the MCP client config "
            "template - stay claimed by S1 evidence instead of falling through the boundary unnamed.",
            "S1",
            (
                "Gepetto/EC/file_service/__init__.py",
                "Gepetto/EC/file_service/access-service-factsheet.md",
                "Gepetto/EC/file_service/adapters/__init__.py",
                "Gepetto/EC/file_service/config/claude_desktop_mcp.json.template",
                "Gepetto/EC/file_service/contracts/__init__.py",
                "Gepetto/EC/file_service/dtos/__init__.py",
                "Gepetto/EC/file_service/dtos/ui/__init__.py",
                "Gepetto/EC/file_service/tests/__init__.py",
                "Gepetto/EC/file_service/tests/test_package_surface.py",
            ),
            EdgeQuality.INCOMPLETE,
            (_pytest_member("Gepetto/EC/file_service/tests/test_package_surface.py"),),
            fallback="OWNER:S1",
        ),
        # BL-165 AP-3 WO-3-C: the EC execution seam for the file_access cluster.
        # prepare reproduces the access gate's containment facts and tokens;
        # execute runs every action through FileOperations / WriteExecutor.
        # Membership only (PL ruling WO-3-C); the planner rules are untouched.
        _family(
            "s1.file_action_executor",
            "The file_access executor prepares containment facts with the access gate's tokens "
            "and order, and executes every served action through FileOperations / WriteExecutor.",
            "S1",
            (
                "Gepetto/EC/file_service/file_action_executor.py",
                "Gepetto/EC/file_service/tests/test_file_action_executor.py",
            ),
            EdgeQuality.INCOMPLETE,
            (_pytest_member("Gepetto/EC/file_service/tests/test_file_action_executor.py"),),
            fallback="OWNER:S1",
        ),
    )
