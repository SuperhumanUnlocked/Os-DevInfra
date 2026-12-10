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


def _family(
    family_id: str,
    property: str,
    owner: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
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
        # import closure of the launchers in `os_organism/bin/` and the service table
        # in `EC/bootstrap/facts.py`. Constant rather than a parameter because a
        # per-call value here would be one copy of one fact per Family -- and it is not
        # trusted: `tests/test_evidence_category.py` re-derives the category of
        # every Family structurally and fails on any difference.
        observation_scope=ObservationScope.NOT_ASSESSED,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=(),
    )



def s1_families() -> tuple[EvidenceFamily, ...]:
    """The S1-owned and S1-triggered Family set."""
    return (
        _family(
            "s1.workspace_path_containment",
            "S1 path resolution keeps requested resources inside the bound workspace root.",
            "S1",
            (
                "os_organism/EC/file_service/path_resolver.py",
            ),
            EdgeQuality.EXPLICIT,
            fallback="OWNER:S1",
        ),
        _family(
            "s1.file_io_search_resource_bounds",
            "S1 file operations and search enforce content, result, path, and resource bounds.",
            "S1",
            (
                "os_organism/EC/file_service/bounds.py",
                "os_organism/EC/file_service/file_ops.py",
            ),
            EdgeQuality.INCOMPLETE,
            fallback="OWNER:S1",
        ),
        _family(
            "shared.input_bound_parity",
            "Canonical file-operation input bounds agree across declarations and runtime seams.",
            "S1",
            (
                "os_organism/EC/contracts/domains/fileops.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            fallback="GLOBAL",
        ),
        _family(
            "s1.http_projection",
            "S1 HTTP routes preserve file-operation request, response, and failure semantics.",
            "S1",
            (
                "os_organism/EC/file_service/adapters/http_adapter.py",
                "os_organism/EC/file_service/adapters/http_common.py",
                "os_organism/EC/file_service/adapters/http_endpoints_fileops.py",
            ),
            EdgeQuality.EXPLICIT,
            fallback="OWNER:S1",
        ),
        _family(
            "s1.mcp_projection",
            "S1 MCP tools preserve file-operation inputs, outputs, errors, and write dispatch.",
            "S1",
            (
                "os_organism/EC/file_service/adapters/mcp_adapter.py",
                # HTTP transport of the same MCP tools: auth, config, entry and
                # the candidate provisioner. Their suites are planned by the
                # Families that execute them (BL-182 WO-8-B, PL R1).
                "os_organism/EC/file_service/adapters/mcp_http_auth.py",
                "os_organism/EC/file_service/adapters/mcp_http_config.py",
                "os_organism/EC/file_service/adapters/mcp_http_entry.py",
                "tools/provision_mcp_http_candidate.py",
                # Kept (PL R2): another test imports it, so it keeps its trigger.
                "os_organism/EC/file_service/tests/test_mcp_http_entry.py",
            ),
            EdgeQuality.INCOMPLETE,
            fallback="OWNER:S1",
        ),
        _family(
            "m2.identity_binding",
            "Process-anchor and IP bindings resolve an S1 request to the governed M2 client identity.",
            "M2",
            (
                "os_organism/EC/file_service/access_service.py",
                "os_organism/EC/file_service/identity_resolver.py",
            ),
            EdgeQuality.INCOMPLETE,
            fallback="GLOBAL",
        ),
        _family(
            "governance.ops_authorization",
            "Governance settings and operations authorize S1 actions and preserve denial semantics.",
            "M2",
            (
                "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
                # A declared extra (BL-182 WO-8-B, PL R4): no member of this Family
                # executes the suite, so the trigger is the only link to it.
                "os_organism/EC/file_service/tests/test_client_settings.py",
            ),
            EdgeQuality.INCOMPLETE,
            fallback="GLOBAL",
        ),
        _family(
            "governance.session_approval_poll",
            "Session requests, approvals, denials, revocation, and poll outcomes form one governed lifecycle.",
            "M2",
            (
                "os_organism/EC/file_service/access_service.py",
                "os_organism/EC/file_service/adapters/http_endpoints_ops_sessions.py",
            ),
            EdgeQuality.INCOMPLETE,
            fallback="GLOBAL",
        ),
        _family(
            "s1.workspace_root_isolation",
            "Concurrent clients retain isolated workspace roots across S1 request handling.",
            "S1",
            (
                "os_organism/EC/file_service/adapters/http_endpoints_ops_clients.py",
                "os_organism/EC/file_service/access_service.py",
                "os_organism/EC/file_service/adapters/http_deps.py",
            ),
            EdgeQuality.EXPLICIT,
            fallback="OWNER:S1",
        ),
        _family(
            "s1.pending_write_integrity",
            "Pending and automatic writes preserve pre-hash, staged content, and final-file integrity.",
            "S1",
            (
                "os_organism/EC/file_service/access_service.py",
                "os_organism/EC/file_service/adapters/http_endpoints_ops_pending.py",
                "os_organism/EC/file_service/pending_maintenance.py",
                "os_organism/EC/file_service/write_executor.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:S1",
        ),
        _family(
            "s1.persistence_bootstrap",
            "S1 persistence bootstrap and startup maintenance produce a usable current schema.",
            "S1",
            (
                "os_organism/EC/file_service/migrations/001_initial_schema.sql",
                "os_organism/EC/file_service/migrations/002_pending_writes.sql",
                # BL-147 AP-2 S1 partition (census 6.1): the later migrations are
                # the same schema chain the bootstrap applies, and
                # `test_support.py` prepares a DB through the same
                # `MigrationRunner`.
                "os_organism/EC/file_service/migrations/003_pending_client_root.sql",
                "os_organism/EC/file_service/migrations/004_drop_sessions_status.sql",
                "os_organism/EC/file_service/migrations/005_execution_results.sql",
                "os_organism/EC/file_service/migrations/006_pending_move.sql",
                # A helper the tests import, not a test module (PL R2).
                "os_organism/EC/file_service/test_support.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:S1",
        ),
        _family(
            "s1.ui_dto_response_shape",
            "S1 UI-facing governance and session DTOs reject drift and preserve response shapes.",
            "S1",
            (
                "os_organism/EC/file_service/dtos/ui/governance.py",
                "os_organism/EC/file_service/dtos/ui/sessions.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
            fallback="OWNER:S1",
        ),
        _family(
            "shared.tool_catalog_contract",
            "Capability manifest, MCP schema, and dispatch surfaces agree with canonical tool declarations, "
            "and S1 capability declarations retain tool, action, parameter, facet, and dispatch meaning "
            "across projections.",
            "S1",
            (
                "os_organism/EC/contracts/capability_manifest.py",
                "os_organism/EC/contracts/tool_catalog.py",
            ),
            EdgeQuality.INCOMPLETE,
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
                "os_organism/EC/file_service/__init__.py",
                "os_organism/EC/file_service/access-service-factsheet.md",
                "os_organism/EC/file_service/adapters/__init__.py",
                "os_organism/EC/file_service/config/claude_desktop_mcp.json.template",
                "os_organism/EC/file_service/contracts/__init__.py",
                "os_organism/EC/file_service/dtos/__init__.py",
                "os_organism/EC/file_service/dtos/ui/__init__.py",
                "os_organism/EC/file_service/tests/__init__.py",
            ),
            EdgeQuality.INCOMPLETE,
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
                "os_organism/EC/file_service/file_action_executor.py",
            ),
            EdgeQuality.INCOMPLETE,
            fallback="OWNER:S1",
        ),
    )
