"""Validated product, development-infrastructure, and cross-domain evidence catalog."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Self

from .catalog_bootstrap import (
    BOOTSTRAP_OWNER,
    BOOTSTRAP_PREFIX,
    CADDYFILE,
    bootstrap_families,
)
from .catalog_capabilities import (
    CAPABILITY_PREFIXES,
    capability_families,
)
from .catalog_devinfra import (
    DOCUMENTATION_CONSUMERS,
    ELEVATED_PYTEST_PROVIDER,
    devinfra_families,
)
from .catalog_m2 import m2_families as _m2_families
from .catalog_owners import (
    COMMS_HARNESS_OWNER,
    COMMS_HARNESS_PREFIX,
    DEVTOOLS_OWNER,
    DEVTOOLS_PREFIX,
    owner_families,
    residual_family,
)
from .catalog_s1 import s1_families as _s1_families
from .catalog_scoped import scoped_families
from .catalog_shared import (
    POWERSHELL_SMOKE_PROVIDER,
    cross_domain_families,
)
from .contracts import (
    SCHEMA_VERSION,
    Disposition,
    EdgeQuality,
    EvidenceCategory,
    EvidenceFamily,
    EvidenceMember,
    ExecutionContext,
    MemberDerivation,
    MemberRole,
    ObservationScope,
    PrivilegeLevel,
    catalog_digest,
    require_reachable_marker_exempt_evidence,
)
from .identity import ContractError, require_schema, require_text, strict_object
from .catalog_cohorts import CohortRecord, dynamic_member, require_cohort_records, resolve_dynamic
from .proof_slots import CohortMode, CohortResolution, DynamicCohorts
from .repository_policy import (
    PRODUCT,
    RESIDUAL_FAMILY_SUFFIX,
    RepositorySelector,
    maintained_declarations,
    require_catalog_schema,
    validate_declarations,
)
from .node_test import NODE_TEST_PROVIDER
from .worlds import (
    ASSESSMENT_PYTEST_PROVIDER,
    WORLD_MEMBER_PREFIXES,
    WORLD_PROVIDERS,
    world_interpreter_identity,
    world_of_selector,
)

PYTEST_PROVIDER = "pytest"
FULL_PYTEST_PROVIDER = "full_pytest"


@dataclass(frozen=True, slots=True)
class ProviderContext:
    provider: str
    required_context: ExecutionContext

    def __post_init__(self) -> None:
        require_text(self.provider, field="provider_context.provider")
        if not isinstance(self.required_context, ExecutionContext):
            raise ContractError("provider_context.required_context must be ExecutionContext")

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "required_context": self.required_context.to_dict(),
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=("provider", "required_context"),
            contract="ProviderContext",
        )
        return cls(
            require_text(item["provider"], field="provider_context.provider"),
            ExecutionContext.from_dict(item["required_context"]),
        )


@dataclass(frozen=True, slots=True)
class OwnerBoundary:
    owner: str
    path_prefixes: tuple[str, ...]
    blocking_family_ids: tuple[str, ...]
    peer_family_ids: tuple[str, ...]
    complete: bool

    def __post_init__(self) -> None:
        require_text(self.owner, field="owner_boundary.owner")
        if type(self.complete) is not bool:
            raise ContractError("owner_boundary.complete must be a boolean")
        for field in ("path_prefixes", "blocking_family_ids"):
            values = getattr(self, field)
            if not values or not isinstance(values, tuple) or not all(
                isinstance(value, str) and value for value in values
            ):
                raise ContractError(f"owner_boundary.{field} must be a non-empty tuple")
            if len(values) != len(set(values)):
                raise ContractError(f"owner_boundary.{field} contains duplicates")
            object.__setattr__(self, field, tuple(sorted(values)))
        if not isinstance(self.peer_family_ids, tuple) or not all(
            isinstance(value, str) and value for value in self.peer_family_ids
        ):
            raise ContractError("owner_boundary.peer_family_ids must be a tuple of strings")
        if len(self.peer_family_ids) != len(set(self.peer_family_ids)):
            raise ContractError("owner_boundary.peer_family_ids contains duplicates")
        object.__setattr__(self, "peer_family_ids", tuple(sorted(self.peer_family_ids)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "blocking_family_ids": list(self.blocking_family_ids),
            "complete": self.complete,
            "owner": self.owner,
            "path_prefixes": list(self.path_prefixes),
            "peer_family_ids": list(self.peer_family_ids),
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "owner", "path_prefixes", "blocking_family_ids", "peer_family_ids", "complete",
            ),
            contract="OwnerBoundary",
        )
        for field in ("path_prefixes", "blocking_family_ids", "peer_family_ids"):
            if not isinstance(item[field], list):
                raise ContractError(f"owner_boundary.{field} must be an array")
        return cls(
            require_text(item["owner"], field="owner_boundary.owner"),
            tuple(item["path_prefixes"]),
            tuple(item["blocking_family_ids"]),
            tuple(item["peer_family_ids"]),
            item["complete"],
        )


@dataclass(frozen=True, slots=True)
class EvidenceCatalog:
    schema_version: int
    families: tuple[EvidenceFamily, ...]
    provider_contexts: tuple[ProviderContext, ...]
    owner_boundaries: tuple[OwnerBoundary, ...]
    irrelevant_surfaces: tuple[str, ...] = ()
    # BL-138 AP-10 WO-D. Documents a machine reads, so 6.1's documentation-only
    # exemption may not reach them. Catalog data rather than a planner constant:
    # what counts as machine-consumed decides whether a change is gated at all,
    # so it belongs in the digest a plan is bound to.
    machine_consumed_documents: tuple[str, ...] = ()

    repository_selectors: tuple[RepositorySelector, ...] = ()
    # BL-182 WO-2-C (R6: an extension of v2). Empty for an all-LEGACY catalog.
    cohorts: tuple[CohortRecord, ...] = ()

    def __post_init__(self) -> None:
        require_catalog_schema(self.schema_version)
        if not self.families or not isinstance(self.families, tuple) or not all(
            isinstance(family, EvidenceFamily) for family in self.families
        ):
            raise ContractError("catalog.families must be a non-empty tuple of EvidenceFamily")
        family_ids = tuple(family.id for family in self.families)
        if len(family_ids) != len(set(family_ids)):
            raise ContractError("catalog contains duplicate Family IDs")
        object.__setattr__(self, "families", tuple(sorted(self.families, key=lambda item: item.id)))

        if not self.provider_contexts or not isinstance(self.provider_contexts, tuple) or not all(
            isinstance(item, ProviderContext) for item in self.provider_contexts
        ):
            raise ContractError("catalog.provider_contexts must be a non-empty tuple")
        providers = tuple(item.provider for item in self.provider_contexts)
        if len(providers) != len(set(providers)):
            raise ContractError("catalog contains duplicate provider contexts")
        object.__setattr__(
            self, "provider_contexts", tuple(sorted(self.provider_contexts, key=lambda item: item.provider))
        )
        missing_providers = sorted({
            member.provider for family in self.families for member in family.members
        } - set(providers))
        if missing_providers:
            raise ContractError(f"catalog has no context for providers {missing_providers}")

        require_reachable_marker_exempt_evidence(self.families)
        _require_world_placement(self.families)

        if not isinstance(self.owner_boundaries, tuple) or not all(
            isinstance(item, OwnerBoundary) for item in self.owner_boundaries
        ):
            raise ContractError("catalog.owner_boundaries must be a tuple of OwnerBoundary")
        owners = tuple(item.owner for item in self.owner_boundaries)
        if len(owners) != len(set(owners)):
            raise ContractError("catalog contains duplicate owner boundaries")
        object.__setattr__(
            self, "owner_boundaries", tuple(sorted(self.owner_boundaries, key=lambda item: item.owner))
        )
        prefix_authority: dict[str, str] = {}
        for boundary in self.owner_boundaries:
            for prefix in boundary.path_prefixes:
                prior = prefix_authority.setdefault(prefix, boundary.owner)
                if prior != boundary.owner:
                    raise ContractError(
                        f"owner path prefix {prefix!r} has duplicate authority: {prior!r}, {boundary.owner!r}"
                    )
        known_ids = set(family_ids)
        for boundary in self.owner_boundaries:
            referenced = set(boundary.blocking_family_ids) | set(boundary.peer_family_ids)
            unknown = sorted(referenced - known_ids)
            if unknown:
                raise ContractError(
                    f"owner boundary {boundary.owner!r} references unknown Families {unknown}"
                )
            wrong_owner = sorted(
                family_id for family_id in boundary.blocking_family_ids
                if self.family(family_id).owner != boundary.owner
            )
            if wrong_owner:
                raise ContractError(
                    f"owner boundary {boundary.owner!r} blocks foreign Families {wrong_owner}"
                )
            nonblocking = sorted(
                family_id for family_id in boundary.blocking_family_ids
                if not any(member.required for member in self.family(family_id).members)
            )
            if nonblocking:
                raise ContractError(
                    f"owner boundary {boundary.owner!r} blocks Families without "
                    f"required evidence {nonblocking}"
                )

        if not isinstance(self.irrelevant_surfaces, tuple) or not all(
            isinstance(path, str) and path for path in self.irrelevant_surfaces
        ):
            raise ContractError("catalog.irrelevant_surfaces must be a tuple of strings")
        if len(self.irrelevant_surfaces) != len(set(self.irrelevant_surfaces)):
            raise ContractError("catalog.irrelevant_surfaces contains duplicates")
        object.__setattr__(self, "irrelevant_surfaces", tuple(sorted(self.irrelevant_surfaces)))

        if not isinstance(self.machine_consumed_documents, tuple) or not all(
            isinstance(path, str) and path for path in self.machine_consumed_documents
        ):
            raise ContractError(
                "catalog.machine_consumed_documents must be a tuple of strings"
            )
        if len(self.machine_consumed_documents) != len(set(self.machine_consumed_documents)):
            raise ContractError("catalog.machine_consumed_documents contains duplicates")
        object.__setattr__(
            self, "machine_consumed_documents", tuple(sorted(self.machine_consumed_documents))
        )

        validate_declarations(self.families,self.repository_selectors)
        require_cohort_records(self)

    def declaration(self,family_id,kind,logical):
        for item in self.repository_selectors:
            if item.key==(family_id,kind,logical): return item
        raise ContractError('REPOSITORY_DECLARATION_MISSING: '+str((family_id,kind,logical)))

    def family(self, family_id: str) -> EvidenceFamily:
        for family in self.families:
            if family.id == family_id:
                return family
        raise ContractError(f"unknown Family ID {family_id!r}")

    def provider_context(self, provider: str) -> ExecutionContext:
        for item in self.provider_contexts:
            if item.provider == provider:
                return item.required_context
        raise ContractError(f"unknown provider {provider!r}")

    def boundary(self, owner: str) -> OwnerBoundary | None:
        return next((item for item in self.owner_boundaries if item.owner == owner), None)

    def owner_for_path(self, path: str) -> str | None:
        matches = [
            (len(prefix), boundary.owner)
            for boundary in self.owner_boundaries
            for prefix in boundary.path_prefixes
            if path.startswith(prefix)
        ]
        return max(matches)[1] if matches else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "repository_selectors": [item.to_dict() for item in sorted(self.repository_selectors,key=lambda d:d.key)],
            "families": [family.to_dict() for family in self.families],
            "irrelevant_surfaces": list(self.irrelevant_surfaces),
            "machine_consumed_documents": list(self.machine_consumed_documents),
            "owner_boundaries": [item.to_dict() for item in self.owner_boundaries],
            "provider_contexts": [item.to_dict() for item in self.provider_contexts],
            "schema_version": self.schema_version,
            **({"cohorts": [item.to_dict() for item in self.cohorts]} if self.cohorts else {}),
        }

    @property
    def digest(self) -> str:
        return catalog_digest(self.to_dict())

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "repository_selectors", "schema_version", "families", "provider_contexts",
                "owner_boundaries", "irrelevant_surfaces",
                "machine_consumed_documents",
                # Present only when a cohort was built DYNAMIC; never empty then.
                *(("cohorts",) if isinstance(value, dict) and "cohorts" in value else ()),
            ),
            contract="EvidenceCatalog",
        )
        if "cohorts" in item and (not isinstance(item["cohorts"], list) or not item["cohorts"]):
            raise ContractError("catalog.cohorts must be a non-empty array when present")
        for field in (
            "repository_selectors", "families", "provider_contexts", "owner_boundaries", "irrelevant_surfaces",
            "machine_consumed_documents",
        ):
            if not isinstance(item[field], list):
                raise ContractError(f"catalog.{field} must be an array")
        return cls(
            require_catalog_schema(item["schema_version"]),
            tuple(EvidenceFamily.from_dict(value) for value in item["families"]),
            tuple(ProviderContext.from_dict(value) for value in item["provider_contexts"]),
            tuple(OwnerBoundary.from_dict(value) for value in item["owner_boundaries"]),
            tuple(item["irrelevant_surfaces"]),
            tuple(item["machine_consumed_documents"]),
            tuple(RepositorySelector.from_dict(value) for value in item["repository_selectors"]),
            tuple(CohortRecord.from_dict(value) for value in item.get("cohorts", ())),
        )



def residual_family_ids(catalog: Any, owner: str) -> tuple[str, ...]:
    """The residual Families an owner sweep of `owner` runs besides its boundary."""
    return tuple(
        family.id for family in catalog.families
        if family.owner == owner and family.id.endswith(RESIDUAL_FAMILY_SUFFIX)
    )


def require_structural_ownership(catalog: Any) -> None:
    """A complete owner must own its whole folder by construction.

    `complete=True` promises that nothing under the prefix is unowned; a proof that
    enumerates today's tree cannot hold that promise for a test added tomorrow. So
    each prefix of a complete boundary must be selected whole by a required product
    pytest member of a Family the owner sweep runs -- a blocking or peer Family, or
    the owner's residual Family -- and a new test file is owned the moment it exists.

    One shape is exempt: a folder no pytest member of any Family reaches at all
    (EC.UI, whose evidence is Node suites). A Python test placed there is owned by
    nothing, and the T3 ownership census refuses it.
    """
    pytest_family = frozenset({PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, *WORLD_PROVIDERS})
    declarations = {item.key: item for item in catalog.repository_selectors}
    product_rows = [
        (family, member, selector)
        for family in catalog.families
        for member in family.members
        if member.provider in pytest_family
        for declaration in (declarations[(family.id, "member", member.id)],)
        if declaration.world == PRODUCT
        for selector in declaration.product_selectors
    ]
    # BL-182 WO-2-C. A DYNAMIC owner is owned whole by its candidate's inventory:
    # the factory's census (`_require_cohort_census`) places every node under the
    # root in a slot member or the residual before the catalog exists, and a new
    # test is a new candidate, hence a new inventory.
    dynamic_owners = {record.owner for record in getattr(catalog, "cohorts", ())}
    for boundary in catalog.owner_boundaries:
        if not boundary.complete or boundary.owner in dynamic_owners:
            continue
        sweep = {
            *boundary.blocking_family_ids, *boundary.peer_family_ids,
            *residual_family_ids(catalog, boundary.owner),
        }
        for prefix in boundary.path_prefixes:
            root = prefix.rstrip("/")
            if any(
                family.id in sweep and member.required and selector == root
                for family, member, selector in product_rows
            ):
                continue
            if not any(
                selector == root or selector.startswith(root + "/")
                for _family, _member, selector in product_rows
            ):
                continue
            raise ContractError(
                f"STRUCTURALLY_INCOMPLETE_OWNER: complete boundary {boundary.owner!r} "
                f"does not own {prefix!r} whole; declare a residual Family "
                f"(catalog_owners.RESIDUAL_ROOTS) or a blocking whole-folder member"
            )


def _require_world_placement(families: tuple[EvidenceFamily, ...]) -> None:
    """BL-147 AP-1b, PL R2. A world root is run by its world's provider and nothing else.

    Two halves, both needed. A root-world pytest selector under a world root would
    be collected by the root interpreter, which lacks that world's packages -- and
    Full pytest `--ignore`s the root, so it would also silently stop running. A
    world selector outside its root would run foreign tests in the wrong venv.
    """
    root_world = (PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER)
    for family in families:
        for member in family.members:
            if member.provider not in root_world and member.provider not in WORLD_PROVIDERS:
                continue
            prefix = WORLD_MEMBER_PREFIXES.get(member.provider)
            if prefix is not None and not member.id.startswith(prefix + ":"):
                raise ContractError(
                    f"member {member.id!r} of {family.id!r} does not carry the "
                    f"{prefix!r} prefix its provider requires"
                )
            world = world_of_selector(member.id.partition(":")[2])
            if WORLD_PROVIDERS.get(member.provider) != world:
                raise ContractError(
                    f"member {member.id!r} of {family.id!r}: provider "
                    f"{member.provider!r} may not select a path in world {world or 'root'!r}"
                )


def _assessment_member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    """A member run by the Assessment world's interpreter (BL-147 AP-1b)."""
    return EvidenceMember(
        f"{WORLD_MEMBER_PREFIXES[ASSESSMENT_PYTEST_PROVIDER]}:{selector}",
        ASSESSMENT_PYTEST_PROVIDER, role, derivation,
    )


def _pytest_member(
    selector: str,
    role: MemberRole = MemberRole.ORACLE,
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT,
) -> EvidenceMember:
    return EvidenceMember(f"pytest:{selector}", PYTEST_PROVIDER, role, derivation,
        deselected_markers=("tier_b",) if selector in TIER_B_UI_SELECTORS else ())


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
    evidence_category: EvidenceCategory,
    observation_scope: ObservationScope = ObservationScope.NOT_ASSESSED,
) -> EvidenceFamily:
    return EvidenceFamily(
        schema_version=SCHEMA_VERSION,
        id=family_id,
        property=property,
        owner=owner,
        evidence_category=evidence_category,
        observation_scope=observation_scope,
        triggers=triggers,
        edge_quality=edge_quality,
        fallback=fallback,
        semantic_proof_required=True,
        non_vacuity_required=non_vacuity_required,
        members=members,
    )



def _assessment_families() -> tuple[EvidenceFamily, ...]:
    """Map the closed V1 Assessment contract surface to its local oracle."""
    contract_tests = "Gepetto/E3/assessment/tests/test_contracts.py"
    return (
        _family(
            "assessment.contracts",
            "Assessment V1 subjects, tasks, and results remain closed, deterministic, and exactly identity-bound.",
            "E3",
            (
                "Gepetto/E3/assessment/__init__.py",
                "Gepetto/E3/assessment/contracts.py",
                contract_tests,
            ),
            EdgeQuality.EXPLICIT,
            # BL-147 AP-1b: runs in the Assessment dependency world.
            (_assessment_member(contract_tests),),
            fallback="OWNER:E3",
            # BL-147 AP-2 (R-A). Was `CROSS` by the two-region fail-closed default
            # (BL-138 AP-10 WO-A): the tree resolved to neither region. Its
            # oracle runs in the Assessment world and protects Assessment
            # contracts only, so the domain is ASSESSMENT (P5/P6). BOUNDED: the
            # refutation detector finds no repository read in its evidence.
            evidence_category=EvidenceCategory.ASSESSMENT,
            observation_scope=ObservationScope.BOUNDED,
        ),
    )


# EC.UI is an evidence boundary, not a claim of browser/pixel coverage.
# Exact path partition: adding a product file requires a reviewed disposition.
# The independent proof is a required member, including in owner fallback: the
# product's own external-consumer ledger (BL-163 AP-5 WO-5-B, F163-11), which
# names every product file that reads UI bytes without importing them.
UI_OWNER = "EC.UI"
UI_PREFIX = "Gepetto/EC/ui/"
UI_PROOF = "Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py"
UI_CONSUMER = "Gepetto/EC/router/tests/test_runtime_launch_contract.py"
# Product-source-verified B-only selectors (BL-178 WO-1a-A, product 9b104dab):
# the consumer suite is wholly tier_b, so untagged it emptied every T1/T2 batch
# of `ec_ui.runtime`/`ec_ui.behavior`. `_pytest_member` above reads it at call time.
TIER_B_UI_SELECTORS = frozenset({UI_CONSUMER})
UI_SUITES = {
    "completion": "js/panels/completion-contract-view.test.js",
    "pending": "js/panels/reconcile-pending.test.js",
    "runtime": "js/panels/runtime-launch-contract.test.js",
    "behavior": "js/panels/ui-behavior.test.js",
}
# relative path -> (classification, affected properties, source-backed reason).
# Composition/transport triggers rerun downstream contracts conservatively;
# they do not assert that the suites perform HTTP or browser integration.
UI_PATHS = {
    "FACT_SHEET.md": ("documentation", (), "Declared prose in catalog_devinfra; not runtime input."),
    "assets/os-symbol@1x.png": ("product source", ("behavior",), "Served Os symbol PNG for the chat avatar srcset; ui-behavior reads its pixel size."),
    "assets/os-symbol@2x.png": ("product source", ("behavior",), "Served Os symbol PNG for the chat avatar srcset; ui-behavior reads its pixel size."),
    "assets/os-symbol@3x.png": ("product source", ("behavior",), "Served Os symbol PNG for the chat avatar srcset; ui-behavior reads its pixel size."),
    "assets/os-wordmark@1x.png": ("product source", ("behavior",), "Served Os wordmark PNG for the header srcset; ui-behavior reads its pixel height."),
    "assets/os-wordmark@2x.png": ("product source", ("behavior",), "Served Os wordmark PNG for the header srcset; ui-behavior reads its pixel height."),
    "assets/os-wordmark@3x.png": ("product source", ("behavior",), "Served Os wordmark PNG for the header srcset; ui-behavior reads its pixel height."),
    "assets/os.ico": ("static asset", (), "index.html favicon; decorative bytes, no behavioral contract."),
    "config.js": ("product source", ("completion", "pending", "runtime", "behavior"), "Shared client endpoint configuration."),
    "config/runtime_specs.v0.json": ("product source", ("runtime", "behavior"), "Runtime panel labels/layout and KV selector metadata; no launch defaults."),
    "css/base.css": ("product source", ("behavior",), "Shared status classes and control presentation."),
    "css/chat.css": ("product source", ("completion", "behavior"), "Chat output, pending spinner and status presentation."),
    "css/components.css": ("product source", ("behavior",), "Shared Os card, button, badge, and popover rules built only from the design tokens."),
    "css/governance.css": ("product source", ("pending", "behavior"), "Governance pending-list presentation."),
    "css/home.css": ("product source", ("behavior",), "Home wordmark, wave, status line, and tile layout built only from the design tokens."),
    "css/runtime-launch.css": ("product source", ("runtime", "behavior"), "Runtime status and operator-control presentation."),
    "css/shell.css": ("product source", ("behavior",), "Header, rail, workspace, and System/Actions popover layout from the design tokens."),
    "css/tokens.css": ("product source", ("behavior",), "Os colour, type, spacing, radii, and motion tokens."),
    "index.html": ("product source", ("completion", "pending", "runtime", "behavior"), "Loads all four behavior surfaces and their ordered dependencies."),
    "js/app/approval-card.js": ("product source", ("pending", "behavior"), "Non-modal approval card; a request leaves only when a complete re-read no longer lists it."),
    "js/app/bootstrap.js": ("product source", ("behavior",), "Pure composition root; one service set and one RuntimeStatusStore, each factory called once."),
    "js/app/entry.js": ("product source", ("behavior",), "Served module entry; the only host read, owning the shell and the build-marker check."),
    "js/app/factories.js": ("product source", ("behavior",), "Pure composition factories; one client set and one RuntimeStatusStore over the same config."),
    "js/app/navigation.js": ("product source", ("behavior",), "Pure view lifecycle; a switch neither cancels nor replays in-flight work."),
    "js/app/shell.js": ("product source", ("behavior",), "Rail toggle and System/Actions popovers rendered from the status-summary snapshot."),
    "js/app/status-summary.js": ("product source", ("pending", "behavior"), "Header status summary; the pending badge is a count, N+, or ?, never a fabricated 0."),
    "js/panels/completion-contract-view.js": ("product source", ("completion",), "Pure completion result model and escaped output."),
    "js/panels/reconcile-pending.js": ("product source", ("pending", "behavior"), "Pure pending reconciliation consumed by governance refresh."),
    "js/panels/runtime-control-gating.js": ("product source", ("behavior",), "Backend can_* flags and control-state availability."),
    "js/services/access-client.js": ("product source", ("pending", "runtime", "behavior"), "Governance requests, client settings and store inputs."),
    "js/services/api-client.js": ("product source", ("completion", "pending", "runtime", "behavior"), "Shared fetch transport for every service client."),
    "js/services/heavy-client.js": ("product source", ("runtime", "behavior"), "Heavy load/status/stop transport feeds store and panels."),
    "js/services/m2-client.js": ("product source", ("completion", "behavior"), "Chat execution and result/pending transport."),
    "js/services/router-client.js": ("product source", ("runtime", "behavior"), "Router health/runtime information transport."),
    "js/services/runtime-client.js": ("product source", ("runtime", "behavior"), "Profiles, slot and runtime launch transport."),
    "js/services/runtime-status-store.js": ("product source", ("runtime", "behavior"), "Backend-fed slot/runtime snapshot and preference state."),
    "js/services/service-registry.js": ("product source", ("pending", "runtime", "behavior"), "Service URL and health facade used by composed UI."),
    "js/shared/markdown.js": ("product source", ("completion", "behavior"), "Safe Markdown subset for assistant replies; every character is a text node, and fences keep whitespace."),
    "js/shared/outcome-wording.js": ("product source", ("pending", "behavior"), "The one wording table for typed approve/reject outcomes; HTTP success is never success by itself."),
    "js/shared/pending-contract.js": ("product source", ("pending", "behavior"), "Pure pending-write list completeness and authoritative-source rules."),
    "js/views/chat/chat-result.js": ("product source", ("completion", "behavior"), "Pure result-to-message rule for chat, worker and error; budget notice stays CompletionContractView."),
    "js/views/chat/chat-session.js": ("product source", ("completion", "behavior"), "Pure Chat command owner; a correlation id executes at most once and is never cancelled."),
    "js/views/chat/chat-view.js": ("product source", ("completion", "behavior"), "Chat view projection of session arrivals, including the worker budget notice and partial output."),
    "js/views/governance/action-outcomes.js": ("product source", ("pending", "behavior"), "Pure governance action outcomes; HTTP success is not action success."),
    "js/views/governance/governance-view.js": ("product source", ("pending", "behavior"), "Governance pending completeness and typed outcomes; a card leaves only on authoritative absence."),
    "js/views/home/home-view.js": ("product source", ("behavior",), "Home view: native wordmark, CSS waves, one StatusSummary line, and three tiles that only navigate."),
    "js/views/runtime/runtime-view.js": ("product source", ("runtime", "behavior"), "Runtime store projection and typed command outcomes; a stale preview answer is dropped."),
    **{path: ("test", (key,), "Maintained executable Node property oracle.") for key, path in UI_SUITES.items()},
    "tests/test_ui_external_consumer_ledger.py": (
        "test", ("completion", "pending", "runtime", "behavior"),
        "External-consumer ledger, a member of every UI Family; editing it re-runs them.",
    ),
}
# BL-160 AP-3 (F160-02). Product paths outside `UI_PREFIX` a UI oracle reads:
# the runtime Node suite asserts the Caddyfile's UI handler revalidates
# (`Cache-Control "no-cache"` before `file_server`). Exact triggers only; the
# boundary stays the prefix. The bootstrap Family maps the same file for its
# ENV placeholders.
UI_EXTERNAL_TRIGGERS = {"runtime": (CADDYFILE,)}
UI_DISPOSITIONS = {
    UI_PREFIX + path: reason for path, (_kind, properties, reason) in UI_PATHS.items()
    if not properties
}


UI_PROPERTIES = {
    "completion": "Completion outcomes preserve partial output, budget-cut meaning and escaped presentation.",
    "pending": "Pending reconciliation respects authoritative absence, terminal state and failed-source retention.",
    "runtime": "Runtime preferences and status preserve canonical overrides, profiles and recovery identity.",
    "behavior": "Pending chat/runtime work remains visible; health progress, Stop permission and governance/control-state projection remain truthful.",
}


def _ui_families() -> tuple[EvidenceFamily, ...]:
    """C1 LEGACY: the pinned UI Families (`UI_PATHS`, `UI_SUITES`, `UI_PROOF`, `UI_CONSUMER`)."""
    properties = UI_PROPERTIES
    return tuple(
        _family(
            "ec_ui." + key, prop, UI_OWNER,
            tuple(UI_PREFIX + path for path, (_kind, affected, _reason) in UI_PATHS.items() if key in affected)
            + UI_EXTERNAL_TRIGGERS.get(key, ()),
            EdgeQuality.EXPLICIT,
            (
                EvidenceMember("node_test:" + UI_PREFIX + UI_SUITES[key], NODE_TEST_PROVIDER,
                               MemberRole.ORACLE, MemberDerivation.INDEPENDENT),
                _pytest_member(UI_PROOF, role=MemberRole.WIRING),
                *((_pytest_member(UI_CONSUMER, role=MemberRole.WIRING),)
                  if key in ("runtime", "behavior") else ()),
            ),
            fallback="OWNER:" + UI_OWNER,
            # BL-147 AP-2 (R-A). The ORACLE is the node_test suite -- product
            # behaviour. The ledger member is WIRING (a UI path change re-proves
            # that every outside reader of UI bytes is declared); two oracles
            # bundled were never one oracle spanning two domains, so the domain
            # is PRODUCT (P5/P6).
            evidence_category=EvidenceCategory.PRODUCT,
        )
        for key, prop in properties.items()
    )


# BL-182 WO-2-C. C1 DYNAMIC: the same four Families and the owner residual,
# built from a candidate inventory through `proof_slots.resolve_cohorts` instead
# of the pins above (R2: no fallback to them). Triggers are the policy's (R4);
# members carry their resolved gates, and `_require_gate_binding` proves the
# catalog binds each exactly there (R3).
def _dynamic_ui_families(resolution: CohortResolution) -> tuple[EvidenceFamily, ...]:
    """C1 DYNAMIC: the four UI Families and `ec_ui.residual_tests`, from one resolution."""
    families = tuple(
        _family(
            "ec_ui." + key, prop, UI_OWNER, resolution.family("ec_ui." + key).triggers,
            EdgeQuality.EXPLICIT,
            tuple(dynamic_member(m) for m in resolution.family("ec_ui." + key).members),
            fallback="OWNER:" + UI_OWNER, evidence_category=EvidenceCategory.PRODUCT,
        )
        for key, prop in UI_PROPERTIES.items()
    )
    if resolution.residual_empty_proven:
        # R5: proven empty -> omitted (see CohortRecord); the record keeps the fact.
        return families
    residual = resolution.family(resolution.residual_family)
    return (*families, replace(
        residual_family(UI_OWNER), triggers=residual.triggers,
        members=tuple(dynamic_member(m) for m in residual.members),
    ))


#: Cohort -> DYNAMIC builder. A DYNAMIC cohort without one refuses.
_DYNAMIC_BUILDERS = {"C1": _dynamic_ui_families}


# BL-147 AP-2 (WO-2-A census, PL rulings 2026-09-23). The one declaration of every
# Family's architecture disposition that is not KEEP. A record, not planner input:
# RECLASSIFY is already applied to `evidence_category`; SPLIT and NARROW are the
# reshaping AP-3 owes. An id here that names no live Family refuses the catalog.
FAMILY_DISPOSITIONS: dict[str, Disposition] = {
    **dict.fromkeys(
        (
            "assessment.contracts",
            "assessment.evaluation_pipeline",
            "cross.ui_endpoint_dto_discipline",
            "dev.master_guard_hooks",
            "e3.comms_harness_capture",
            "ec_ui.behavior",
            "ec_ui.completion",
            "ec_ui.pending",
            "ec_ui.runtime",
            "epoptis.dependency_reporting",
            "epoptis.real_observation_contract",
        ),
        Disposition.RECLASSIFY,
    ),
    # Applied in BL-147 AP-3. A SPLIT whose parent survives keeps the record
    # (`cross.world_lock_parity` left this one); a parent that was dissolved --
    # `dev.lifecycle_drill_surface` into the eight `dev.drill_*` Families,
    # `dev.quality_engine_surface` into the five `dev.quality_*` ones -- leaves
    # the catalog with its record, and its successors are KEEP. RETIRE likewise:
    # `cross.target_smoke` is gone.
    "dev.dependency_surface_preflight": Disposition.SPLIT,
    "dev.integration_candidate_state_machine": Disposition.NARROW,
    "dev.session_write_boundary": Disposition.NARROW,
}

# BL-147 AP-2 S1 partition (census 6.2). The S1-located evidence of M2 governance
# enforcement stays M2-owned (P5: the oracle protects M2 policy that S1 only
# hosts); these four M2 Families are the minimal set claiming its seven paths and
# all 102 of its nodes, so the S1 boundary names them as peers.
S1_BOUNDARY_PEERS: tuple[str, ...] = (
    "governance.ops_authorization",
    "governance.session_approval_poll",
    "m2.displaced_s1_evidence",
    "m2.identity_binding",
)


def _with_dispositions(families: tuple[EvidenceFamily, ...]) -> tuple[EvidenceFamily, ...]:
    unknown = sorted(set(FAMILY_DISPOSITIONS) - {family.id for family in families})
    if unknown:
        raise ContractError(f"FAMILY_DISPOSITIONS names no live Family: {unknown}")
    return tuple(
        replace(family, disposition=FAMILY_DISPOSITIONS[family.id])
        if family.id in FAMILY_DISPOSITIONS else family
        for family in families
    )


def representative_catalog(
    required_context: ExecutionContext, *, dynamic: DynamicCohorts | None = None,
) -> EvidenceCatalog:
    """Bind the maintained evidence catalog to the required execution context.

    Each cohort is built in its export-owned mode (`proof_slots.COHORT_MODES`).
    `dynamic` is the trusted test/proof override that builds the named cohorts
    DYNAMIC from its inventory; production entry points never pass it, and with
    every cohort LEGACY the catalog is the pinned one, byte for byte.
    """
    resolutions = resolve_dynamic(dynamic, _DYNAMIC_BUILDERS)
    ui_families = _DYNAMIC_BUILDERS["C1"](resolutions["C1"]) if "C1" in resolutions else _ui_families()
    families = _s1_families()
    m2_families = _m2_families()
    dev_families = devinfra_families()
    assessment_families = _assessment_families()
    directory_scoped = scoped_families()
    shared_families = cross_domain_families()
    ec_bootstrap_families = bootstrap_families()
    ec_capability_families = capability_families()
    all_families = _with_dispositions(
        families + m2_families + dev_families + assessment_families
        + directory_scoped + shared_families + ec_bootstrap_families
        + ec_capability_families
        + tuple(f for f in ui_families if not f.id.endswith(RESIDUAL_FAMILY_SUFFIX))
    )
    # A DYNAMIC cohort owns its residual: rebuilt from the resolution, or omitted
    # when proven empty. Every other residual stays the pinned one.
    dynamic_owned = {f.id: f for f in ui_families if f.id.endswith(RESIDUAL_FAMILY_SUFFIX)}
    dynamic_residuals = {r.residual_family for r in resolutions.values()}
    all_families=(*all_families,*(dynamic_owned.get(f.id, f) for f in owner_families()
                                  if f.id not in dynamic_residuals or f.id in dynamic_owned))
    # Residual Families are swept by owner, never blocked on (catalog_owners).
    blocking_families = tuple(
        family for family in all_families
        if any(member.required for member in family.members)
        and not family.id.endswith(RESIDUAL_FAMILY_SUFFIX)
    )
    s1_blocking = tuple(family.id for family in blocking_families if family.owner == "S1")
    m2_blocking = tuple(family.id for family in blocking_families if family.owner == "M2")
    e3_blocking = tuple(family.id for family in blocking_families if family.owner == "E3")
    bootstrap_blocking = tuple(
        family.id for family in blocking_families if family.owner == BOOTSTRAP_OWNER
    )
    capability_boundaries = tuple(
        OwnerBoundary(
            owner,
            (CAPABILITY_PREFIXES[owner],),
            tuple(f.id for f in blocking_families if f.owner == owner),
            (),
            True,
        )
        for owner in sorted(CAPABILITY_PREFIXES)
    )
    catalog = EvidenceCatalog(
        schema_version=2,
        repository_selectors=maintained_declarations(all_families, {
            (m.family_id, m.member_id): m.repository_selector()
            for r in resolutions.values() for f in r.families for m in f.members}),
        families=all_families,
        provider_contexts=(
            ProviderContext(PYTEST_PROVIDER, required_context),
            ProviderContext(FULL_PYTEST_PROVIDER, required_context),
            ProviderContext(
                ELEVATED_PYTEST_PROVIDER,
                replace(required_context, privilege=PrivilegeLevel.ELEVATED),
            ),
            ProviderContext(POWERSHELL_SMOKE_PROVIDER, required_context),
            ProviderContext(NODE_TEST_PROVIDER, required_context),
            # BL-147 AP-1b. The same context with the world's interpreter, derived
            # from the root one, so the digest stays a function of one context.
            ProviderContext(
                ASSESSMENT_PYTEST_PROVIDER,
                replace(
                    required_context,
                    interpreter_identity=world_interpreter_identity(
                        required_context.interpreter_identity,
                        WORLD_PROVIDERS[ASSESSMENT_PYTEST_PROVIDER],
                    ),
                ),
            ),
        ),
        owner_boundaries=(
            # BL-147 AP-2 (census 6.3). Complete on the same footing as M2: a
            # two-directional partition, measured, over blocking AND peer
            # Families -- tests/test_s1_catalog.py::TestS1CompletenessPartition.
            OwnerBoundary(
                "S1", ("Gepetto/EC/file_service/",),
                s1_blocking, S1_BOUNDARY_PEERS, True,
            ),
            # BL-138 AP-3d, PL ruling E4: the first non-bootstrap, non-capability
            # boundary to earn `complete=True`. It is earned on the same footing
            # as EC.Bootstrap and the seven capabilities -- a two-directional
            # partition, measured rather than declared -- and the proof lives in
            # tests/test_m2_catalog.py::TestM2CompletenessPartition, which fails
            # the moment either half stops holding.
            #
            # The difference from those boundaries is that M2 does not get there
            # with one prefix trigger and one module-root member: it is
            # thirty-three Families over a tree that S1, the WorkerBee suite and
            # the comms harness all consume. AP-3b WO-9 closed the ownership gap
            # (119 of 634 collected nodes claimed by nothing), AP-3c closed the
            # consumer losses the audit found, and five further WIRING members --
            # on m2.routing, m2.poll_projection and m2.sessions -- close the last
            # transitive ones. Measured across all 251 tracked production
            # modules: `complete=True` with those five costs ZERO consumers,
            # direct or transitive. Without them it costs six.
            #
            # What it buys: an edit to `Gepetto/M2/service.py` was a GLOBAL sweep
            # of 6440 nodes and is now an owner-contained T2 of 1594, with the
            # same 20 of 20 consumer suites executed.
            OwnerBoundary(
                "M2", ("Gepetto/M2/",),
                m2_blocking, (), True,
            ),
            # BL-138 AP-X-3-FIX (F138-08) adds four prefixes. E3 owns
            # `persistence.managed_database_lifecycle` and
            # `epoptis.dependency_reporting`, and both declare `fallback=OWNER:E3`
            # -- but `owner_for_path` returned None for the trees they trigger on,
            # so the fallback named an owner the boundary did not reach. Latent
            # only because both Families bound their prefixes completely: the day
            # one stopped, an edit there would have fallen to
            # UNMAPPED_CHANGED_PATH and a GLOBAL sweep attributed to nobody,
            # rather than to the owner that had declared itself.
            #
            # `Gepetto/E3/tests/` and `Gepetto/E3/comms_harness/` were the same
            # defect, found by writing the invariant down: five more E3 Families
            # declared `OWNER:E3` over subtrees this boundary did not reach.
            # `Gepetto/E3/quality/` is deliberately NOT here -- its Family
            # declares `fallback=GLOBAL`, which is the honest form for a surface
            # the planner broadens by rule, and the invariant asks nothing of it.
            #
            # The gate does not move: this boundary is `complete=False`, so an
            # owned path still broadens to GLOBAL, and every path added here is
            # bound by a Family trigger, which `owner_for_path` is never reached
            # for. What changes is that the reason code and the owner become
            # true. `test_devinfra_catalog.py::TestFallbackOwnersAreReachable`
            # holds the rule with no exemption list.
            OwnerBoundary(
                "E3",
                (
                    "Gepetto/E3/assessment/",
                    "Gepetto/E3/tests/",
                    "Gepetto/Epoptis/",
                    "Gepetto/persistence/",
                    "tools/",
                ),
                e3_blocking, (), False,
            ),
            # Complete owners carved out of the incomplete `E3` boundary: a product
            # test added under either is owned and swept by the owner's residual
            # Family. The peers are E3-owned evidence living in the devtools folder.
            OwnerBoundary(
                DEVTOOLS_OWNER, (DEVTOOLS_PREFIX,),
                tuple(f.id for f in blocking_families if f.owner == DEVTOOLS_OWNER),
                ("cross.world_lock_parity", "dev.release_tooling"), True,
            ),
            # The harness has no product Family of its own (its capture property
            # is the self-test `e3.comms_harness_capture`), so its residual is the
            # one Family the boundary can block on.
            OwnerBoundary(
                COMMS_HARNESS_OWNER, (COMMS_HARNESS_PREFIX,),
                tuple(f.id for f in all_families if f.owner == COMMS_HARNESS_OWNER),
                (), True,
            ),
            # complete=True, and unlike its three neighbours that claim is
            # provable: the Family's trigger is the whole prefix and its member
            # selects the whole module, so every path this boundary owns is
            # both mapped and executed by construction. The partition proof
            # lives in tests/test_bootstrap_catalog.py and fails if that ever
            # stops being true.
            OwnerBoundary(
                BOOTSTRAP_OWNER, (BOOTSTRAP_PREFIX,),
                bootstrap_blocking, (), True,
            ),
            # UI completeness is proved by the exact path/member partition.
            OwnerBoundary(UI_OWNER, (UI_PREFIX,),
                          tuple(f.id for f in blocking_families if f.owner == UI_OWNER),
                          (), True),
            *capability_boundaries,
        ),
        # The favicon is decorative; prose exemptions use documentation_only.
        # BL-147 AP-4 WO-4-C (design §1 #8): the package-root icon is the same
        # bytes' kind -- a shortcut icon no code reads -- on the UI precedent.
        # BL-185 X-3c moved the UI favicon to assets/os.ico. Gepetto/Gepetto.ico
        # is still tracked and stays irrelevant.
        irrelevant_surfaces=(UI_PREFIX + "assets/os.ico", "Gepetto/Gepetto.ico"),
        machine_consumed_documents=tuple(
            document for document, _consumer in DOCUMENTATION_CONSUMERS
        ),
        cohorts=tuple(
            CohortRecord(r.cohort, CohortMode.DYNAMIC.value, r.owner, r.residual_family, r.source,
                         r.residual_empty_proven,
                         tuple(sorted({m.slot for f in r.families for m in f.members if m.slot})))
            for _name, r in sorted(resolutions.items())
        ),
    )
    require_structural_ownership(catalog)
    return catalog
