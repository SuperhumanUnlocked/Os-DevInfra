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
    ObservationScope,
)

PYTEST_PROVIDER = "pytest"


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



def _m2_family(
    family_id: str,
    property: str,
    triggers: tuple[str, ...],
    edge_quality: EdgeQuality,
) -> EvidenceFamily:
    """`evidence` is the Family's own oracles; `wiring` its consumers.

    BL-138 AP-3b wave 2. `m2.displaced_s1_evidence` already binds evidence that
    lives outside `os_organism/M2/`, so the precedent is old; what is new is naming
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
        fallback="OWNER:M2",
    )


def m2_families() -> tuple[EvidenceFamily, ...]:
    return (
        _m2_family(
            "m2.action_vocabulary",
            "M2 maintains one closed action vocabulary and classification for routable file operations.",
            (
                "os_organism/M2/flow/action_registry.py",
            ),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.routing",
            "M2 routes reads, writes, polls, and unsupported operations to the correct fail-closed outcome.",
            (
                "os_organism/M2/flow/operation_router.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.batch_preflight",
            "M2 validates every batch item before dispatch and preserves whole-read batch constraints.",
            (
                "os_organism/M2/flow/operation_params.py",
                "os_organism/M2/flow/operation_router.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.poll_projection",
            "M2 poll routing and surface projection preserve ownership, continuation, and terminal outcomes.",
            (
                "os_organism/M2/flow/operation_router.py",
                "os_organism/M2/flow/surface_projection.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.confirmation_lifecycle",
            "M2 confirmation requests transition deterministically through pending, execution, rejection, and expiry.",
            (
                "os_organism/M2/flow/confirmation_hub.py",
            ),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.result_wire_contracts",
            "M2 result models and wire renderers preserve outcomes, issues, signals, diagnostics, and metadata.",
            (
                "os_organism/M2/flow/operation_result.py",
                "os_organism/M2/flow/routed_results.py",
                "os_organism/M2/flow/wire_result.py",
                "os_organism/M2/flow/wire_renderers.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.sessions",
            "M2 session and request stores preserve creation, approval, denial, expiry, refresh, and revocation semantics.",
            (
                "os_organism/M2/identity/session_manager.py",
                "os_organism/M2/identity/stores/session_request_store.py",
                "os_organism/M2/identity/stores/session_store.py",
                "os_organism/M2/identity/stores/sqlite_session_request_store.py",
                "os_organism/M2/identity/stores/sqlite_session_store.py",
                # WO-9: the two store modules the four above are built on. They
                # matched no trigger, so editing the sqlite connection helper or
                # the in-memory store re-ran nothing that checks session
                # semantics.
                "os_organism/M2/identity/stores/_sqlite_conn.py",
                "os_organism/M2/identity/stores/in_memory_store.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.displaced_s1_evidence",
            "S1-located identity, authorization, and approval evidence continues to protect M2 enforcement semantics.",
            (
                "os_organism/EC/file_service/identity_resolver.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.governance_bundle",
            "M2 assembles the governed worker profile, permissions, limits, and loop policy without bootstrap leakage.",
            (
                "os_organism/M2/policy/governance_bundle.py",
            ),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.s2_forwarding",
            "M2 forwards chat requests and message history to S2 with bounded transport-failure projection.",
            (
                "os_organism/M2/flow/execution_router.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.s5_forwarding",
            "M2 forwards worker execution to S5 with governance, endpoint, bootstrap, and transport semantics intact.",
            (
                "os_organism/M2/flow/execution_router.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.component_journey",
            "The M2 execute component journey preserves routing, governance, response, and unavailable-state behavior.",
            (
                "os_organism/M2/service.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.caller_gate",
            "M2 UI execution and result endpoints fail closed unless effective origin and governed caller binding agree.",
            (
                "os_organism/M2/caller_gate.py",
            ),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.correlation",
            "M2 requires canonical correlation identity and preserves it across execute and result boundaries.",
            (
                "os_organism/M2/correlation_contract.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.result_capture",
            "M2 capture hooks persist exactly one terminal result for the governed correlation and caller slot.",
            (
                "os_organism/M2/service.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.execute_dto",
            "M2 execute DTOs expose a discriminated, fail-closed UI response and error contract.",
            (
                "os_organism/M2/dtos/ui/execute.py",
            ),
            EdgeQuality.EXPLICIT,
        ),
        _m2_family(
            "m2.profile_dto",
            "M2 profile DTOs preserve unified runtime and governed worker profile shapes.",
            (
                "os_organism/M2/dtos/ui/profiles.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.config_dynamic_endpoint",
            "M2 configuration and dynamic endpoint resolution obey precedence, normalization, and deterministic selection.",
            # BL-138 AP-X-3-FIX (F138-10) drops the bootstrap claim AP-3b WO-9
            # added here -- `os_organism/EC/bootstrap/tests/test_ports.py`, as both
            # a trigger and a WIRING member.
            #
            # It was not a consumer. Measured: that module imports nothing from
            # `os_organism.M2`; M2 appears in it only as the literal
            # `-m os_organism.M2.service` and a port constant, both owned by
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
            # lines below and covers `OS_ORGANISM_M2_PORT` precedence directly.
            (
                "os_organism/M2/service.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.discovery",
            "M2 worker discovery filters runtime capability and carries governed worker metadata without legacy sources.",
            (
                "os_organism/M2/service.py",
            ),
            EdgeQuality.INCOMPLETE,
        ),
        _m2_family(
            "m2.thin_boundary_sentinel",
            "M2 boundaries remain thin and do not import worker execution internals across the orchestration seam.",
            (
                "os_organism/M2/flow/execution_router.py",
                "os_organism/M2/policy/governance_bundle.py",
                "os_organism/M2/service.py",
            ),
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
                "os_organism/M2/flow/stores/**",
                "os_organism/M2/service.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.validation_outcome",
            "A rejected or repaired execution request yields one declared validation outcome, never a silent pass-through.",
            (
                "os_organism/M2/flow/validation_outcome.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.worker_policy_actions",
            "Worker policy resolves a granular action to one authorization outcome that the access service and the governance bundle agree on.",
            (
                "os_organism/EC/file_service/access_service.py",
                "os_organism/M2/policy/worker_policy.py",
            ),
            EdgeQuality.DERIVABLE_COMPLETE,
        ),
        _m2_family(
            "m2.instance_selection",
            "Instance selection is deterministic over observed registry state, and the token ceiling it derives is capped from a real ceiling or omitted, never fabricated.",
            (
                "os_organism/M2/service.py",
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
                # trigger, and this one owed none. The capability
                # boundaries map their own FACT_SHEET.md through `<root>/**`
                # without noticing -- M2 enumerates, so it has to be named.
                "os_organism/M2/FACT_SHEET.md",
                "os_organism/M2/__init__.py",
                "os_organism/M2/boundary/__init__.py",
                "os_organism/M2/dtos/__init__.py",
                "os_organism/M2/dtos/ui/__init__.py",
                "os_organism/M2/flow/__init__.py",
                "os_organism/M2/flow/tests/__init__.py",
                "os_organism/M2/identity/__init__.py",
                "os_organism/M2/identity/stores/__init__.py",
                "os_organism/M2/identity/tests/__init__.py",
                "os_organism/M2/policy/__init__.py",
                "os_organism/M2/policy/tests/__init__.py",
                "os_organism/M2/tests/__init__.py",
            ),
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
                "os_organism/M2/policy/capability_gate.py",
            ),
            EdgeQuality.EXPLICIT,
        ),
    )

