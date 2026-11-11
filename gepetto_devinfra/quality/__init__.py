"""Development and integration evidence contracts, planning, and validation."""

from importlib import import_module

from .catalog import (
    EvidenceCatalog,
    OwnerBoundary,
    ProviderContext,
    candidate_catalog,
    representative_catalog,
)
from .catalog_bootstrap import BOOTSTRAP_FAMILY_IDS
from .catalog_devinfra import DEV_INFRA_FAMILY_IDS
from .catalog_m2 import M2_FAMILY_IDS
from .catalog_s1 import S1_FAMILY_IDS
from .catalog_scoped import SCOPED_FAMILY_IDS
from .catalog_shared import CROSS_DOMAIN_FAMILY_IDS
from .contracts import (
    DESELECTABLE_MARKERS,
    PLAN_SCHEMA_VERSION,
    SCHEMA_VERSION,
    Attestation,
    ChangeKind,
    ChangeSet,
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
    member_is_bound,
    selector_path,
    serialize,
    trigger_covers_member,
    trigger_matches,
)
from .identity import ContractError, digest_content
from .planner import plan_development
from .source import collect_development_changeset, parse_raw_diff

_LAZY_EXPORTS = {
    "ExecutionReceipt": (".execution", "ExecutionReceipt"),
    "ProviderInvocation": (".execution", "ProviderInvocation"),
    "build_provider_invocation": (".execution", "build_provider_invocation"),
    "execute_plan_batch": (".execution", "execute_plan_batch"),
    "validate_development_plan": (".execution", "validate_development_plan"),
    "validate_plan_satisfaction": (".execution", "validate_plan_satisfaction"),
    "IntegrationBundle": (".integration", "IntegrationBundle"),
    "IntegrationPolicy": (".integration", "IntegrationPolicy"),
    "candidate_fingerprint": (".integration", "candidate_fingerprint"),
    "execute_integration_batch": (".integration", "execute_integration_batch"),
    "integration_identity": (".integration", "integration_identity"),
    "plan_integration": (".integration", "plan_integration"),
    "validate_integration_bundle": (".integration", "validate_integration_bundle"),
    "validate_integration_plan": (".integration", "validate_integration_plan"),
}


def __getattr__(name):
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(target[0], __name__), target[1])
    globals()[name] = value
    return value

__all__ = [
    "DESELECTABLE_MARKERS", "PLAN_SCHEMA_VERSION", "member_is_bound",
    "selector_path", "trigger_covers_member", "trigger_matches",
    "SCHEMA_VERSION", "Attestation", "ChangeKind", "ChangeSet", "ContractError",
    "BOOTSTRAP_FAMILY_IDS", "CROSS_DOMAIN_FAMILY_IDS", "DEV_INFRA_FAMILY_IDS", "EdgeQuality", "EvidenceCatalog", "EvidenceFamily", "EvidenceMember", "EvidencePlan",
    "ExecutionContext", "ExecutionReceipt", "IntegrationBundle", "IntegrationPolicy",
    "GateLevel", "MemberDerivation", "MemberRef", "MemberRole", "PlanLifecycle",
    "PlanReason", "PrivilegeLevel", "ProviderBatch", "ProviderInvocation", "ProviderOutcome", "ProviderResult",
    "M2_FAMILY_IDS", "OwnerBoundary", "ProviderContext", "ReasonCode", "S1_FAMILY_IDS",
    "EvidenceCategory", "ObservationScope",
    "SCOPED_FAMILY_IDS", "SnapshotArea",
    "SnapshotEntry",
    "build_provider_invocation", "candidate_catalog", "candidate_fingerprint", "catalog_digest",
    "collect_development_changeset", "digest_content", "execute_integration_batch",
    "execute_plan_batch", "integration_identity", "parse_raw_diff", "plan_development",
    "plan_integration",
    "representative_catalog", "serialize", "validate_development_plan",
    "validate_integration_bundle", "validate_integration_plan",
    "validate_plan_satisfaction",
]
