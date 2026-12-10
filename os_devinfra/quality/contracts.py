"""Versioned, fail-closed contracts for development quality evidence."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from fnmatch import fnmatch
from typing import Any, ClassVar, Self

from .identity import (
    ContractError,
    canonical_json,
    digest_payload,
    require_schema,
    require_text,
    strict_object,
    validate_digest,
)

SCHEMA_VERSION = 1

# Markers a substituting Full-pytest run may drop. A member carrying one is real
# evidence -- it simply cannot be attested by a run that deselects it, so it
# declares the marker here and planning keeps it out of that substitution. The
# tuple is the single source of the deselection vocabulary: execution derives the
# provider's own `-m` expression from it, so the two cannot drift apart.
DESELECTABLE_MARKERS: tuple[str, ...] = ("live", "process", "tier_b")
TRIGGER_DEPENDENT_MARKERS: tuple[str, ...] = ("live", "process")

# Plan and receipt versions are independent of catalog and attestation schemas.
PLAN_SCHEMA_VERSION = 3


def require_plan_schema(value: Any) -> int:
    if type(value) is not int or value != PLAN_SCHEMA_VERSION:
        raise ContractError(f"unsupported EvidencePlan schema_version {value}; supported=[3]; verified tool binding required")
    return value


def validate_tool_identity(revision: str, identity: str) -> None:
    import re
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ContractError("tool_revision must be a full lowercase commit SHA")
    validate_digest(identity, field="export_content_identity")


def executed_tool_identity(product_root=None) -> tuple[str, str]:
    from os_devinfra import revisions
    try:
        return revisions.executing_identity(product_root)
    except (revisions.RevisionError, OSError, ValueError) as error:
        raise ContractError(str(error)) from error


def trigger_matches(trigger: str, path: str) -> bool:
    """Whether a changed repository path activates a Family trigger.

    The one definition, shared by planning and by the catalog's own guards, so a
    Family cannot be selected under one reading of its triggers and audited under
    another.

    Three shapes, and deliberately only three:

    * ``<prefix>/**`` -- any path under a directory.
    * ``**/<glob>``   -- any path whose FILE NAME matches the glob, wherever it
      lives (BL-138 AP-10 WO-B). It exists for the ownership invariant: a node
      can appear anywhere a ``test_*.py`` can be written, so the Family that
      proves every collected node is owned has to be reachable from a change to
      any of them. A directory prefix cannot say that -- the test trees are
      scattered across every package -- and enumerating them would be the
      hand-maintained list this BL watched drift three times.
    * anything else   -- exact equality.
    """
    if trigger.startswith("**/"):
        return fnmatch(path.rsplit("/", 1)[-1], trigger[3:])
    if trigger.endswith("/**"):
        return path.startswith(trigger[:-2])
    return path == trigger


def trigger_covers_member(trigger: str, selector_path: str) -> bool:
    """Whether a trigger covers the file or directory a member selects.

    Distinct from `trigger_matches` because a member may select the directory a
    glob trigger names (`os_organism/E3/tests` under `os_organism/E3/tests/**`), which is
    not a *changed path* the trigger would ever see and so has no business
    widening the planner's matcher.
    """
    if trigger.startswith("**/"):
        return fnmatch(selector_path.rsplit("/", 1)[-1], trigger[3:])
    if trigger.endswith("/**"):
        prefix = trigger[:-2]
        return selector_path == prefix.rstrip("/") or selector_path.startswith(prefix)
    return selector_path == trigger


def selector_path(member_id: str) -> str:
    """The repository file or directory a member selects, without its node id."""
    return member_id.partition(":")[2].partition("::")[0].replace("\\", "/")


def require_family_evidence(family: "EvidenceFamily") -> None:
    """A catalog Family carries the evidence its declaration demands.

    Checked by `EvidenceCatalog` for every Family it holds, built or loaded. A
    factory defines a Family before the proof slots resolve its members
    (`catalog_cohorts.apply_cohorts`), so the check belongs to the catalog, not
    to the Family's construction.
    """
    required = tuple(member for member in family.members if member.required)
    if family.semantic_proof_required and not any(
        member.role is MemberRole.ORACLE and member.derivation is MemberDerivation.INDEPENDENT
        for member in required
    ):
        raise ContractError(f"{family.id}: semantic proof requires a required independent oracle")
    if family.non_vacuity_required and not any(member.role is MemberRole.NON_VACUITY for member in required):
        raise ContractError(f"{family.id}: required non-vacuity evidence is missing")


def require_reachable_marker_exempt_evidence(families: "Sequence[EvidenceFamily]") -> None:
    """D26 honesty condition, catalog half: no marker-exempt evidence may be
    unreachable from every trigger that could bind it.

    Provenance gates such evidence on Family triggers, so a path hosting it must
    be named by the triggers of at least one Family that binds it. Then editing
    that path always triggers a Family which really executes it -- the evidence
    may be attributed to a different Family than the one whose member you were
    reading, but it never silently fails to run.

    Stated over the catalog rather than over one Family because that is where it
    is true: `dev.integration_candidate_state_machine` names drill nodes whose
    directory it deliberately does not trigger on (a drill edit must not cost the
    dev-lanes matrix), and `dev.lifecycle_drill_surface` is what makes those nodes
    reachable.
    """
    binders = [
        (family, selector_path(member.id))
        for family in families
        for member in family.members
        if member.required and set(member.deselected_markers) & set(TRIGGER_DEPENDENT_MARKERS)
    ]
    unreachable = sorted({
        f"{family.id}:{path}"
        for family, path in binders
        if not any(
            (other == path or path.startswith(other + "/"))
            and any(trigger_covers_member(trigger, path) for trigger in binder.triggers)
            for binder, other in binders
        )
    })
    if unreachable:
        raise ContractError(
            "catalog has marker-exempt evidence no Family trigger can reach "
            f"{unreachable}; a change to that path would skip it under every plan"
        )


def member_is_bound(
    member: "EvidenceMember", *, family_triggered: bool, gate: "GateLevel | None" = None,
) -> bool:
    """Whether a plan over this Family claims this member as required evidence.

    Tier-B is exclusive to T3, independent of triggers. D26 remains the
    trigger rule for live/process, including members also marked tier_b.
    A member carrying a trigger-dependent marker a
    substituting run deselects is claimed only when something in the changeset
    actually pointed at its Family: TRIGGERED means executed and attested,
    untriggered means neither. Members without such a marker are unaffected --
    provenance narrows nothing that a full run really executes.
    """
    if not member.required:
        return False
    if "tier_b" in member.deselected_markers and gate is not GateLevel.T3:
        return False
    return family_triggered or not (
        set(member.deselected_markers) & set(TRIGGER_DEPENDENT_MARKERS)
    )


class _ClosedEnum(str, Enum):
    @classmethod
    def parse(cls, value: Any, *, field: str) -> Self:
        try:
            return cls(value)
        except (TypeError, ValueError) as error:
            raise ContractError(
                f"unknown {field} {value!r}; expected one of {[item.value for item in cls]}"
            ) from error


class MemberRole(_ClosedEnum):
    ORACLE = "oracle"
    WIRING = "wiring"
    NON_VACUITY = "non_vacuity"
    DIAGNOSTIC = "diagnostic"


class MemberDerivation(_ClosedEnum):
    INDEPENDENT = "independent"
    SELF_DERIVED = "self_derived"


class EdgeQuality(_ClosedEnum):
    EXPLICIT = "EXPLICIT"
    DERIVABLE_COMPLETE = "DERIVABLE_COMPLETE"
    INCOMPLETE = "INCOMPLETE"


class EvidenceCategory(_ClosedEnum):
    """The evidence domain of a Family. Structurally derived, never a label.

    BL-147 AP-2 (PL ruling 2026-09-23): three domains -- `product` (os_organism
    runtime), `devinfra` (Test Center, lane tooling, dev tooling) and
    `assessment` (the Assessment Center and its dependency world) -- plus
    `cross`, the exception bridge for one oracle that necessarily protects more
    than one domain (P6). The domain follows the Family's ORACLE (P5); a path of
    another domain that must re-run the Family is a trigger, not a domain.
    `tests/test_evidence_category.py` re-derives every declaration.

    The legacy free-form `EvidenceFamily.category` slug that shared this name was
    retired by the same AP (ruling R-E).

    `mixed` and `unknown` are deliberately absent: 6.7 says they behave as
    `CROSS`, so the catalog offers no way to spell them and a Family that cannot
    be classified is declared `CROSS` outright.
    """

    PRODUCT = "product"
    DEVINFRA = "devinfra"
    ASSESSMENT = "assessment"
    CROSS = "cross"


class Disposition(_ClosedEnum):
    """BL-147 AP-2's architecture disposition of a Family (census vocabulary).

    A ruled record of what AP-2 decided for the Family -- `KEEP` when its
    property, oracle, domain and ownership are internally consistent. It is not
    read by the planner. `RECLASSIFY` records a domain change already applied;
    `SPLIT` and `NARROW` name reshaping that AP-3 still owes. `MERGE` and
    `RETIRE` are spelled for completeness: a merged or retired Family leaves the
    catalog, so no live Family carries either.
    """

    KEEP = "KEEP"
    RECLASSIFY = "RECLASSIFY"
    SPLIT = "SPLIT"
    NARROW = "NARROW"
    MERGE = "MERGE"
    RETIRE = "RETIRE"


#: The domains whose observation scope is assessed (BL-147 AP-2, D-3).
SCOPED_CATEGORIES = frozenset({EvidenceCategory.DEVINFRA, EvidenceCategory.ASSESSMENT})


class ObservationScope(_ClosedEnum):
    """What a Family's oracle observes -- not what its code imports.

    BL-138 AP-10 WO-1 measured why this cannot be the import graph: all four
    Families whose oracles read the whole repository are `DEVINFRA` by import
    reach and only refutable by observation. `dev.quality_engine_surface` runs
    `git ls-files -- os_organism/M2/` and collects `os_organism` at the live repo root,
    so a product-only change moves what it observes.

    `BOUNDED` means the oracle observes only surfaces of its own category --
    for a `DEVINFRA` Family that is what 6.7 calls `devinfra-only`, and it is
    the only combination an omission may ever rest on. `REPO_WIDE` means it
    collects, walks or enumerates the repository.

    `NOT_ASSESSED` is the honest answer for every Family 6.7 includes
    fail-closed anyway. A `PRODUCT` or `CROSS` Family is never omitted whatever
    it observes, so assessing its scope would decide nothing -- and unchecked
    declarations nobody maintains are worse than one that says so. It is not a
    default: `__post_init__` refuses `NOT_ASSESSED` on a `DEVINFRA` or
    `ASSESSMENT` Family (BL-147 AP-2, D-3) and refuses anything else on the
    others, so a Family whose category later joins either domain cannot keep an
    unassessed scope.

    Declared, not inferred. Detection may **refute** a `BOUNDED` declaration and
    may never grant one: over-declaring `REPO_WIDE` costs an omission and is
    harmless, under-declaring is caught by the detector in
    `tests/test_evidence_category.py`.
    """

    BOUNDED = "bounded"
    REPO_WIDE = "repo_wide"
    NOT_ASSESSED = "not_assessed"


class GateLevel(_ClosedEnum):
    T1 = "T1"
    T2 = "T2"
    T3 = "T3"


class PlanLifecycle(_ClosedEnum):
    DEVELOPMENT = "development"
    INTEGRATION = "integration"


class ReasonCode(_ClosedEnum):
    # BL-138 AP-10 WO-B. Not a broadening reason like the others: this one is
    # recorded when 6.7's proportionality rule NARROWS a T3 plan, so the plan
    # says why evidence is missing rather than leaving it to be inferred from a
    # shorter member list.
    DEVINFRA_ONLY_OMITTED = "DEVINFRA_ONLY_OMITTED"
    UNMAPPED_CHANGED_PATH = "UNMAPPED_CHANGED_PATH"
    INCOMPLETE_EDGE = "INCOMPLETE_EDGE"
    UNKNOWN_SEMANTIC_OWNER = "UNKNOWN_SEMANTIC_OWNER"
    SHARED_GLOBAL_SURFACE = "SHARED_GLOBAL_SURFACE"
    STRUCTURAL_EXPANSION = "STRUCTURAL_EXPANSION"
    CATALOG_CHANGE = "CATALOG_CHANGE"
    GLOBAL_TEST_INFRA_CHANGE = "GLOBAL_TEST_INFRA_CHANGE"


class ProviderOutcome(_ClosedEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    EXECUTION_ERROR = "EXECUTION_ERROR"


class PrivilegeLevel(_ClosedEnum):
    STANDARD = "standard"
    ELEVATED = "elevated"


class SnapshotArea(_ClosedEnum):
    INDEX = "index"
    WORKTREE = "worktree"
    UNTRACKED = "untracked"


class ChangeKind(_ClosedEnum):
    MODIFIED = "modified"
    ADDED = "added"
    DELETED = "deleted"
    RENAMED = "renamed"
    UNTRACKED = "untracked"


def _bool(value: Any, *, field: str) -> bool:
    if type(value) is not bool:
        raise ContractError(f"{field} must be a boolean")
    return value


def _sequence(value: Any, *, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise ContractError(f"{field} must be an array")
    return value


def _path(value: Any, *, field: str) -> str:
    path = require_text(value, field=field)
    if "\\" in path or path.startswith("/") or path.endswith("/"):
        raise ContractError(f"{field} must be a canonical repository-relative '/' path")
    components = path.split("/")
    if any(component in ("", ".", "..") for component in components):
        raise ContractError(f"{field} must not contain empty, '.' or '..' components")
    return path


def _unique(values: tuple[str, ...], *, field: str) -> None:
    if len(values) != len(set(values)):
        raise ContractError(f"{field} must not contain duplicates")


@dataclass(frozen=True, slots=True)
class EvidenceMember:
    id: str
    provider: str
    role: MemberRole
    derivation: MemberDerivation
    required: bool = True
    deselected_markers: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_text(self.id, field="member.id")
        require_text(self.provider, field="member.provider")
        if not isinstance(self.role, MemberRole):
            raise ContractError("member.role must be a MemberRole")
        if not isinstance(self.derivation, MemberDerivation):
            raise ContractError("member.derivation must be a MemberDerivation")
        _bool(self.required, field="member.required")
        if self.role is MemberRole.DIAGNOSTIC and self.required:
            raise ContractError("a diagnostic member cannot be required evidence")
        if self.role is MemberRole.ORACLE and self.derivation is MemberDerivation.SELF_DERIVED:
            raise ContractError("a self-derived member cannot be declared as an oracle")
        if not isinstance(self.deselected_markers, tuple) or not all(
            isinstance(marker, str) and marker for marker in self.deselected_markers
        ):
            raise ContractError("member.deselected_markers must be a tuple of non-empty strings")
        _unique(self.deselected_markers, field="member.deselected_markers")
        undeclarable = sorted(set(self.deselected_markers) - set(DESELECTABLE_MARKERS))
        if undeclarable:
            raise ContractError(
                f"member.deselected_markers {undeclarable} name no marker any provider "
                f"deselects; declarable markers are {list(DESELECTABLE_MARKERS)}"
            )
        object.__setattr__(self, "deselected_markers", tuple(sorted(self.deselected_markers)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "derivation": self.derivation.value,
            "deselected_markers": list(self.deselected_markers),
            "id": self.id,
            "provider": self.provider,
            "required": self.required,
            "role": self.role.value,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "id", "provider", "role", "derivation", "required", "deselected_markers",
            ),
            contract="EvidenceMember",
        )
        return cls(
            id=require_text(item["id"], field="member.id"),
            provider=require_text(item["provider"], field="member.provider"),
            role=MemberRole.parse(item["role"], field="member role"),
            derivation=MemberDerivation.parse(item["derivation"], field="member derivation"),
            required=_bool(item["required"], field="member.required"),
            deselected_markers=tuple(
                _sequence(item["deselected_markers"], field="member.deselected_markers")
            ),
        )


@dataclass(frozen=True, slots=True)
class EvidenceFamily:
    schema_version: int
    id: str
    property: str
    owner: str
    evidence_category: EvidenceCategory
    observation_scope: ObservationScope
    triggers: tuple[str, ...]
    edge_quality: EdgeQuality
    fallback: str | None
    semantic_proof_required: bool
    non_vacuity_required: bool
    members: tuple[EvidenceMember, ...]
    # BL-147 AP-2. The ruled architecture disposition of this Family; KEEP unless
    # `catalog.FAMILY_DISPOSITIONS` names it. Record, not planner input.
    disposition: Disposition = Disposition.KEEP

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="EvidenceFamily")
        require_text(self.id, field="family.id")
        require_text(self.property, field="family.property")
        require_text(self.owner, field="family.owner")
        if not isinstance(self.evidence_category, EvidenceCategory):
            raise ContractError("family.evidence_category must be an EvidenceCategory")
        if not isinstance(self.observation_scope, ObservationScope):
            raise ContractError("family.observation_scope must be an ObservationScope")
        if not isinstance(self.disposition, Disposition):
            raise ContractError("family.disposition must be a Disposition")
        # 6.7 lets an omission rest only on a Family whose oracle stays inside its
        # own domain. PRODUCT and CROSS are fail-closed included whatever they
        # observe, so assessing their scope decides nothing -- and a declaration
        # that decides nothing is one nobody maintains. The scope is therefore
        # assessed exactly where it can be load-bearing -- DEVINFRA and, since
        # BL-147 AP-2 (D-3), ASSESSMENT -- and the pairing is enforced both ways
        # so that a Family which later joins either domain cannot carry an
        # unassessed scope into an omission.
        assessed = self.observation_scope is not ObservationScope.NOT_ASSESSED
        scoped = self.evidence_category in SCOPED_CATEGORIES
        if scoped and not assessed:
            raise ContractError(
                f"family {self.id!r} is {self.evidence_category.value} and must "
                f"declare an observation scope of {ObservationScope.BOUNDED.value!r} "
                f"or {ObservationScope.REPO_WIDE.value!r}; its scope is what an "
                f"omission would rest on"
            )
        if assessed and not scoped:
            raise ContractError(
                f"family {self.id!r} is {self.evidence_category.value} and must "
                f"declare {ObservationScope.NOT_ASSESSED.value!r}; only a devinfra "
                f"or assessment Family's observation scope can carry an omission"
            )
        if not self.triggers or not isinstance(self.triggers, tuple) or not all(
            isinstance(trigger, str) and trigger for trigger in self.triggers
        ):
            raise ContractError("family.triggers must be a non-empty tuple of strings")
        _unique(self.triggers, field="family.triggers")
        object.__setattr__(self, "triggers", tuple(sorted(self.triggers)))
        if not isinstance(self.edge_quality, EdgeQuality):
            raise ContractError("family.edge_quality must be an EdgeQuality")
        if self.fallback is not None:
            require_text(self.fallback, field="family.fallback")
        if self.edge_quality is EdgeQuality.INCOMPLETE and self.fallback is None:
            raise ContractError("INCOMPLETE edge quality requires a safe fallback")
        _bool(self.semantic_proof_required, field="family.semantic_proof_required")
        _bool(self.non_vacuity_required, field="family.non_vacuity_required")
        if not isinstance(self.members, tuple) or not all(
            isinstance(member, EvidenceMember) for member in self.members
        ):
            raise ContractError("family.members must be a tuple of EvidenceMember")
        ids = tuple(member.id for member in self.members)
        _unique(ids, field="family member ids")
        required = tuple(member for member in self.members if member.required)
        # D26 honesty condition, enforced rather than assumed. Marker-exempt
        # evidence is gated on Family triggers, so it may only sit on a Family
        # whose edge is provably complete: gating an INCOMPLETE edge on its own
        # triggers would let a change it admits it cannot map skip the evidence
        # that change most needs.
        marked = sorted(
            member.id for member in required
            if set(member.deselected_markers) & set(TRIGGER_DEPENDENT_MARKERS)
        )
        if marked and self.edge_quality is not EdgeQuality.DERIVABLE_COMPLETE:
            raise ContractError(
                f"family {self.id!r} is {self.edge_quality.value} and may not carry "
                f"marker-exempt evidence {marked}; only DERIVABLE_COMPLETE Families may"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "disposition": self.disposition.value,
            "edge_quality": self.edge_quality.value,
            "evidence_category": self.evidence_category.value,
            "fallback": self.fallback,
            "id": self.id,
            "members": [member.to_dict() for member in sorted(self.members, key=lambda item: item.id)],
            "non_vacuity_required": self.non_vacuity_required,
            "observation_scope": self.observation_scope.value,
            "owner": self.owner,
            "property": self.property,
            "schema_version": self.schema_version,
            "semantic_proof_required": self.semantic_proof_required,
            "triggers": sorted(self.triggers),
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "id", "property", "owner",
                "evidence_category", "observation_scope", "triggers",
                "edge_quality", "fallback", "semantic_proof_required",
                "non_vacuity_required", "members", "disposition",
            ),
            contract="EvidenceFamily",
        )
        return cls(
            schema_version=require_schema(item["schema_version"], contract="EvidenceFamily"),
            id=require_text(item["id"], field="family.id"),
            property=require_text(item["property"], field="family.property"),
            owner=require_text(item["owner"], field="family.owner"),
            evidence_category=EvidenceCategory.parse(
                item["evidence_category"], field="evidence category"
            ),
            observation_scope=ObservationScope.parse(
                item["observation_scope"], field="observation scope"
            ),
            triggers=tuple(_sequence(item["triggers"], field="family.triggers")),
            edge_quality=EdgeQuality.parse(item["edge_quality"], field="edge quality"),
            fallback=(
                None if item["fallback"] is None
                else require_text(item["fallback"], field="family.fallback")
            ),
            semantic_proof_required=_bool(
                item["semantic_proof_required"], field="family.semantic_proof_required"
            ),
            non_vacuity_required=_bool(
                item["non_vacuity_required"], field="family.non_vacuity_required"
            ),
            members=tuple(
                EvidenceMember.from_dict(member)
                for member in _sequence(item["members"], field="family.members")
            ),
            disposition=Disposition.parse(item["disposition"], field="disposition"),
        )


@dataclass(frozen=True, slots=True)
class SnapshotEntry:
    path: str
    area: SnapshotArea
    kind: ChangeKind
    content_digest: str | None
    file_mode: str | None
    old_path: str | None = None

    def __post_init__(self) -> None:
        _path(self.path, field="snapshot entry path")
        if not isinstance(self.area, SnapshotArea) or not isinstance(self.kind, ChangeKind):
            raise ContractError("snapshot entry area/kind must use closed enums")
        if self.area is SnapshotArea.UNTRACKED and self.kind is not ChangeKind.UNTRACKED:
            raise ContractError("untracked area requires untracked change kind")
        if self.kind is ChangeKind.UNTRACKED and self.area is not SnapshotArea.UNTRACKED:
            raise ContractError("untracked change kind requires untracked area")
        if self.kind is ChangeKind.RENAMED:
            _path(self.old_path, field="snapshot entry old_path")
            if self.old_path == self.path:
                raise ContractError("rename old_path and path must differ")
        elif self.old_path is not None:
            raise ContractError("old_path is valid only for renamed entries")
        if self.kind is ChangeKind.DELETED:
            if self.content_digest is not None or self.file_mode is not None:
                raise ContractError("deleted entries have no current content_digest or file_mode")
        else:
            validate_digest(self.content_digest, field="snapshot entry content_digest")
            if self.file_mode not in ("100644", "100755", "120000"):
                raise ContractError("snapshot entry file_mode must be 100644, 100755, or 120000")

    def sort_key(self) -> tuple[str, ...]:
        return (self.area.value, self.path, self.kind.value, self.old_path or "")

    def to_dict(self) -> dict[str, Any]:
        return {
            "area": self.area.value,
            "content_digest": self.content_digest,
            "file_mode": self.file_mode,
            "kind": self.kind.value,
            "old_path": self.old_path,
            "path": self.path,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=("path", "area", "kind", "content_digest", "file_mode", "old_path"),
            contract="SnapshotEntry",
        )
        return cls(
            path=_path(item["path"], field="snapshot entry path"),
            area=SnapshotArea.parse(item["area"], field="snapshot area"),
            kind=ChangeKind.parse(item["kind"], field="change kind"),
            content_digest=item["content_digest"],
            file_mode=item["file_mode"],
            old_path=item["old_path"],
        )


@dataclass(frozen=True, slots=True)
class ChangeSet:
    schema_version: int
    base_identity: str
    head_identity: str
    entries: tuple[SnapshotEntry, ...]
    catalog_digest: str
    snapshot_digest: str
    development_identity: str

    _DIGEST_FIELDS: ClassVar[tuple[str, ...]] = (
        "schema_version", "base_identity", "head_identity", "entries"
    )

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="ChangeSet")
        require_text(self.base_identity, field="changeset.base_identity")
        require_text(self.head_identity, field="changeset.head_identity")
        if not isinstance(self.entries, tuple) or not all(
            isinstance(entry, SnapshotEntry) for entry in self.entries
        ):
            raise ContractError("changeset.entries must be a tuple of SnapshotEntry")
        keys = tuple((entry.area.value, entry.path) for entry in self.entries)
        if len(keys) != len(set(keys)):
            raise ContractError("changeset contains ambiguous same-area/path snapshot entries")
        validate_digest(self.catalog_digest, field="changeset.catalog_digest")
        validate_digest(self.snapshot_digest, field="changeset.snapshot_digest")
        validate_digest(self.development_identity, field="changeset.development_identity")
        expected_snapshot = digest_payload("dirty-snapshot-v1", self._snapshot_payload())
        if self.snapshot_digest != expected_snapshot:
            raise ContractError("changeset snapshot_digest does not match its complete manifest")
        expected_identity = digest_payload("development-identity-v1", self._identity_payload())
        if self.development_identity != expected_identity:
            raise ContractError("changeset development_identity does not match its inputs")

    def _snapshot_payload(self) -> dict[str, Any]:
        return {
            "base_identity": self.base_identity,
            "entries": [entry.to_dict() for entry in sorted(self.entries, key=lambda item: item.sort_key())],
            "head_identity": self.head_identity,
            "schema_version": self.schema_version,
        }

    def _identity_payload(self) -> dict[str, Any]:
        return {
            "base_identity": self.base_identity,
            "catalog_digest": self.catalog_digest,
            "head_identity": self.head_identity,
            "schema_version": self.schema_version,
            "snapshot_digest": self.snapshot_digest,
        }

    @classmethod
    def create(
        cls,
        *,
        base_identity: str,
        head_identity: str,
        entries: tuple[SnapshotEntry, ...],
        catalog_digest: str,
    ) -> Self:
        require_text(base_identity, field="changeset.base_identity")
        require_text(head_identity, field="changeset.head_identity")
        validate_digest(catalog_digest, field="changeset.catalog_digest")
        ordered = tuple(sorted(entries, key=lambda item: item.sort_key()))
        snapshot_payload = {
            "base_identity": base_identity,
            "entries": [entry.to_dict() for entry in ordered],
            "head_identity": head_identity,
            "schema_version": SCHEMA_VERSION,
        }
        snapshot_digest = digest_payload("dirty-snapshot-v1", snapshot_payload)
        development_identity = digest_payload(
            "development-identity-v1",
            {
                "base_identity": base_identity,
                "catalog_digest": catalog_digest,
                "head_identity": head_identity,
                "schema_version": SCHEMA_VERSION,
                "snapshot_digest": snapshot_digest,
            },
        )
        return cls(
            SCHEMA_VERSION, base_identity, head_identity, ordered, catalog_digest,
            snapshot_digest, development_identity,
        )

    def to_dict(self) -> dict[str, Any]:
        return self._snapshot_payload() | {
            "catalog_digest": self.catalog_digest,
            "snapshot_digest": self.snapshot_digest,
            "development_identity": self.development_identity,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "base_identity", "head_identity", "entries",
                "catalog_digest", "snapshot_digest", "development_identity",
            ),
            contract="ChangeSet",
        )
        return cls(
            schema_version=require_schema(item["schema_version"], contract="ChangeSet"),
            base_identity=require_text(item["base_identity"], field="changeset.base_identity"),
            head_identity=require_text(item["head_identity"], field="changeset.head_identity"),
            entries=tuple(
                SnapshotEntry.from_dict(entry)
                for entry in _sequence(item["entries"], field="changeset.entries")
            ),
            catalog_digest=validate_digest(item["catalog_digest"], field="changeset.catalog_digest"),
            snapshot_digest=validate_digest(item["snapshot_digest"], field="changeset.snapshot_digest"),
            development_identity=validate_digest(
                item["development_identity"], field="changeset.development_identity"
            ),
        )


def committed_range_identity(base_commit: str, tip_commit: str, catalog_digest: str) -> str:
    """BL-182 OD5 R1: the source identity of committed work is the commit range.

    Derived from the resolved base commit, the tip commit and the catalog digest
    only: the tip commit already names every byte of the tree. Its own digest
    domain, so it can never equal a `development-identity-v1` of a dirty tree.
    """
    require_text(base_commit, field="committed range base_commit")
    require_text(tip_commit, field="committed range tip_commit")
    validate_digest(catalog_digest, field="committed range catalog_digest")
    return digest_payload("committed-range-identity-v1", {
        "base_commit": base_commit,
        "catalog_digest": catalog_digest,
        "schema_version": SCHEMA_VERSION,
        "tip_commit": tip_commit,
    })


@dataclass(frozen=True, slots=True)
class RangeEntry:
    """One path of git's tree diff base -> tip (BL-182 OD5). No snapshot area."""

    path: str
    kind: ChangeKind
    content_digest: str | None
    file_mode: str | None
    old_path: str | None = None

    def __post_init__(self) -> None:
        _path(self.path, field="range entry path")
        if not isinstance(self.kind, ChangeKind) or self.kind is ChangeKind.UNTRACKED:
            raise ContractError("range entry kind must be modified, added, deleted or renamed")
        if self.kind is ChangeKind.RENAMED:
            _path(self.old_path, field="range entry old_path")
            if self.old_path == self.path:
                raise ContractError("rename old_path and path must differ")
        elif self.old_path is not None:
            raise ContractError("old_path is valid only for renamed entries")
        if self.kind is ChangeKind.DELETED:
            if self.content_digest is not None or self.file_mode is not None:
                raise ContractError("deleted entries have no current content_digest or file_mode")
        else:
            validate_digest(self.content_digest, field="range entry content_digest")
            if self.file_mode not in ("100644", "100755", "120000"):
                raise ContractError("range entry file_mode must be 100644, 100755, or 120000")


@dataclass(frozen=True, slots=True)
class CommittedChangeSet:
    """BL-182 OD5: committed work, planned straight from git.

    In memory only -- it has no serialized form. What leaves it is
    `development_identity`, into the opaque `source_identity` fields of plan,
    receipt and attestation (R2). `repository` is where the commits are read;
    it is not identity.
    """

    base_commit: str
    tip_commit: str
    entries: tuple[RangeEntry, ...]
    catalog_digest: str
    development_identity: str
    repository: Any

    def __post_init__(self) -> None:
        if not isinstance(self.entries, tuple) or not all(
            isinstance(entry, RangeEntry) for entry in self.entries
        ):
            raise ContractError("committed changeset entries must be a tuple of RangeEntry")
        if not self.entries:
            raise ContractError("COMMITTED_RANGE_EMPTY: the range changes no path")
        paths = [entry.path for entry in self.entries]
        if len(paths) != len(set(paths)):
            raise ContractError("committed changeset contains ambiguous same-path entries")
        if self.development_identity != committed_range_identity(
            self.base_commit, self.tip_commit, self.catalog_digest
        ):
            raise ContractError("committed changeset identity does not match its range")


@dataclass(frozen=True, slots=True)
class ExecutionContext:
    lane_id: str | None
    worktree_identity: str | None
    privilege: PrivilegeLevel
    interpreter_identity: str
    execution_owner: str
    serialized: bool
    target_identity: str | None = None

    def __post_init__(self) -> None:
        if (self.lane_id is None) != (self.worktree_identity is None):
            raise ContractError("lane_id and worktree_identity must be both present or both absent")
        if self.lane_id is not None:
            require_text(self.lane_id, field="execution_context.lane_id")
            require_text(self.worktree_identity, field="execution_context.worktree_identity")
        if not isinstance(self.privilege, PrivilegeLevel):
            raise ContractError("execution_context.privilege must be a PrivilegeLevel")
        require_text(self.interpreter_identity, field="execution_context.interpreter_identity")
        require_text(self.execution_owner, field="execution_context.execution_owner")
        _bool(self.serialized, field="execution_context.serialized")
        if self.target_identity is not None:
            require_text(self.target_identity, field="execution_context.target_identity")

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_owner": self.execution_owner,
            "interpreter_identity": self.interpreter_identity,
            "lane_id": self.lane_id,
            "privilege": self.privilege.value,
            "serialized": self.serialized,
            "target_identity": self.target_identity,
            "worktree_identity": self.worktree_identity,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "lane_id", "worktree_identity", "privilege", "interpreter_identity",
                "execution_owner", "serialized", "target_identity",
            ),
            contract="ExecutionContext",
        )
        return cls(
            lane_id=(
                None if item["lane_id"] is None else require_text(
                    item["lane_id"], field="execution_context.lane_id"
                )
            ),
            worktree_identity=(
                None if item["worktree_identity"] is None else require_text(
                    item["worktree_identity"], field="execution_context.worktree_identity"
                )
            ),
            privilege=PrivilegeLevel.parse(item["privilege"], field="privilege level"),
            interpreter_identity=require_text(
                item["interpreter_identity"], field="execution_context.interpreter_identity"
            ),
            execution_owner=require_text(
                item["execution_owner"], field="execution_context.execution_owner"
            ),
            serialized=_bool(item["serialized"], field="execution_context.serialized"),
            target_identity=(
                None if item["target_identity"] is None else require_text(
                    item["target_identity"], field="execution_context.target_identity"
                )
            ),
        )


@dataclass(frozen=True, slots=True)
class MemberRef:
    family_id: str
    member_id: str

    def __post_init__(self) -> None:
        require_text(self.family_id, field="member_ref.family_id")
        require_text(self.member_id, field="member_ref.member_id")

    def to_dict(self) -> dict[str, str]:
        return {"family_id": self.family_id, "member_id": self.member_id}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value, required=("family_id", "member_id"), contract="MemberRef"
        )
        return cls(
            require_text(item["family_id"], field="member_ref.family_id"),
            require_text(item["member_id"], field="member_ref.member_id"),
        )


@dataclass(frozen=True, slots=True)
class ProviderBatch:
    schema_version: int
    id: str
    provider: str
    members: tuple[MemberRef, ...]
    required_context: ExecutionContext
    # BL-138 AP-10 WO-B. Selectors this batch's provider must NOT execute.
    #
    # 6.7 requires an omission to reduce execution, not only the claim. Binding
    # fewer members while running the same command saves nothing and weakens the
    # attestation, so an omission is expressed here -- on the batch, which is the
    # execution authority (6.2) -- and the invocation is built from it. A batch
    # is then self-describing in both directions: what it claims, and what it
    # deliberately does not run.
    #
    # Deselection, never path surgery. `_FULL_PYTEST_SCOPE` stays `("os_organism",)`
    # and keeps D21's polarity: the scope names what enters and this names what
    # leaves, so a tree added later is executed the day it lands rather than
    # silently dropped by an enumeration nobody updated.
    deselected_selectors: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="ProviderBatch")
        require_text(self.id, field="provider_batch.id")
        require_text(self.provider, field="provider_batch.provider")
        if not isinstance(self.deselected_selectors, tuple) or not all(
            isinstance(item, str) and item for item in self.deselected_selectors
        ):
            raise ContractError(
                "provider_batch.deselected_selectors must be a tuple of non-empty strings"
            )
        _unique(self.deselected_selectors, field="provider_batch.deselected_selectors")
        object.__setattr__(
            self, "deselected_selectors", tuple(sorted(self.deselected_selectors))
        )
        if not self.members or not isinstance(self.members, tuple) or not all(
            isinstance(member, MemberRef) for member in self.members
        ):
            raise ContractError("provider_batch.members must be a non-empty tuple of MemberRef")
        keys = tuple((member.family_id, member.member_id) for member in self.members)
        if len(keys) != len(set(keys)):
            raise ContractError("provider_batch.members must not contain duplicates")
        if not isinstance(self.required_context, ExecutionContext):
            raise ContractError("provider_batch.required_context must be ExecutionContext")

    def to_dict(self) -> dict[str, Any]:
        return {
            "deselected_selectors": list(self.deselected_selectors),
            "id": self.id,
            "members": [member.to_dict() for member in sorted(
                self.members, key=lambda item: (item.family_id, item.member_id)
            )],
            "provider": self.provider,
            "required_context": self.required_context.to_dict(),
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "id", "provider", "members", "required_context",
                "deselected_selectors",
            ),
            contract="ProviderBatch",
        )
        return cls(
            require_schema(item["schema_version"], contract="ProviderBatch"),
            require_text(item["id"], field="provider_batch.id"),
            require_text(item["provider"], field="provider_batch.provider"),
            tuple(MemberRef.from_dict(member) for member in _sequence(
                item["members"], field="provider_batch.members"
            )),
            ExecutionContext.from_dict(item["required_context"]),
            tuple(_sequence(
                item["deselected_selectors"], field="provider_batch.deselected_selectors"
            )),
        )


@dataclass(frozen=True, slots=True)
class ProviderResult:
    schema_version: int
    batch_id: str
    provider: str
    invocation_identity: str
    outcome: ProviderOutcome
    detail: str

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="ProviderResult")
        require_text(self.batch_id, field="provider_result.batch_id")
        require_text(self.provider, field="provider_result.provider")
        require_text(self.invocation_identity, field="provider_result.invocation_identity")
        if not isinstance(self.outcome, ProviderOutcome):
            raise ContractError("provider_result.outcome must be a ProviderOutcome")
        require_text(self.detail, field="provider_result.detail", allow_empty=True)

    @property
    def passed(self) -> bool:
        return self.outcome is ProviderOutcome.PASS

    def to_dict(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "detail": self.detail,
            "invocation_identity": self.invocation_identity,
            "outcome": self.outcome.value,
            "provider": self.provider,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "batch_id", "provider", "invocation_identity",
                "outcome", "detail",
            ),
            contract="ProviderResult",
        )
        return cls(
            require_schema(item["schema_version"], contract="ProviderResult"),
            require_text(item["batch_id"], field="provider_result.batch_id"),
            require_text(item["provider"], field="provider_result.provider"),
            require_text(
                item["invocation_identity"], field="provider_result.invocation_identity"
            ),
            ProviderOutcome.parse(item["outcome"], field="provider outcome"),
            require_text(item["detail"], field="provider_result.detail", allow_empty=True),
        )


@dataclass(frozen=True, slots=True)
class PlanReason:
    code: ReasonCode
    affected_surface: str

    def __post_init__(self) -> None:
        if not isinstance(self.code, ReasonCode):
            raise ContractError("plan reason code must be a ReasonCode")
        require_text(self.affected_surface, field="plan_reason.affected_surface")

    def sort_key(self) -> tuple[str, str]:
        return (self.code.value, self.affected_surface)

    def to_dict(self) -> dict[str, str]:
        return {"affected_surface": self.affected_surface, "code": self.code.value}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value, required=("code", "affected_surface"), contract="PlanReason"
        )
        return cls(
            ReasonCode.parse(item["code"], field="reason code"),
            require_text(item["affected_surface"], field="plan_reason.affected_surface"),
        )


@dataclass(frozen=True, slots=True)
class EvidencePlan:
    schema_version: int
    requested_gate: GateLevel
    lifecycle: PlanLifecycle
    source_identity: str
    catalog_digest: str
    family_ids: tuple[str, ...]
    triggered_family_ids: tuple[str, ...]
    reasons: tuple[PlanReason, ...]
    batches: tuple[ProviderBatch, ...]
    plan_digest: str
    tool_revision: str
    export_content_identity: str
    # BL-147 AP-4 R2. The reasons that ALSO matched a surface but lost to its
    # primary under the planner's declared precedence (`planner.
    # REASON_PRECEDENCE`). Diagnostic only: no plan-shape effect, never read by
    # a validator or executor. Digest-bearing when present -- a plan's reasons are
    # part of what it claims -- and absent from the payload when empty, so a plan
    # with no contested surface keeps the identity it had before the field.
    secondary_reasons: tuple[PlanReason, ...] = ()
    # BL-147 AP-4 WO-4-C (PL R6: the one diagnostic field). The dependency deltas
    # the planner consumed for the world dependency files in the change set, in
    # `worlds.DependencyDeltas.describe` spelling. Same contract as
    # `secondary_reasons`: diagnostic, never read by a validator or executor,
    # digest-bearing when present and absent from the payload when empty.
    lock_deltas: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        require_plan_schema(self.schema_version)
        validate_tool_identity(self.tool_revision, self.export_content_identity)
        if not isinstance(self.requested_gate, GateLevel):
            raise ContractError("plan.requested_gate must be a GateLevel")
        if not isinstance(self.lifecycle, PlanLifecycle):
            raise ContractError("plan.lifecycle must be a PlanLifecycle")
        validate_digest(self.source_identity, field="plan.source_identity")
        validate_digest(self.catalog_digest, field="plan.catalog_digest")
        if not isinstance(self.family_ids, tuple) or not all(
            isinstance(value, str) and value for value in self.family_ids
        ):
            raise ContractError("plan.family_ids must be a tuple of non-empty strings")
        _unique(self.family_ids, field="plan.family_ids")
        # D26. Provenance: the selected Families a changed path actually pointed
        # at, as opposed to those the GLOBAL fallback swept in. It decides one
        # thing only -- whether this plan claims the Family's marker-exempt
        # evidence -- and it is recorded rather than recomputed because the
        # validators never see the ChangeSet the planner read.
        if not isinstance(self.triggered_family_ids, tuple) or not all(
            isinstance(value, str) and value for value in self.triggered_family_ids
        ):
            raise ContractError("plan.triggered_family_ids must be a tuple of non-empty strings")
        _unique(self.triggered_family_ids, field="plan.triggered_family_ids")
        foreign = sorted(set(self.triggered_family_ids) - set(self.family_ids))
        if foreign:
            raise ContractError(
                f"plan.triggered_family_ids names unselected Families {foreign}"
            )
        if not isinstance(self.reasons, tuple) or not all(
            isinstance(reason, PlanReason) for reason in self.reasons
        ):
            raise ContractError("plan.reasons must be a tuple of PlanReason")
        reason_keys = tuple(reason.sort_key() for reason in self.reasons)
        if len(reason_keys) != len(set(reason_keys)):
            raise ContractError("plan.reasons must not contain duplicates")
        # AC5: exactly one primary reason per surface (per omitted Family, for
        # DEVINFRA_ONLY_OMITTED, whose surface is the Family id).
        primary = {reason.affected_surface: reason.code for reason in self.reasons}
        if len(primary) != len(self.reasons):
            raise ContractError("plan.reasons must name each affected surface once")
        if not isinstance(self.secondary_reasons, tuple) or not all(
            isinstance(reason, PlanReason) for reason in self.secondary_reasons
        ):
            raise ContractError("plan.secondary_reasons must be a tuple of PlanReason")
        secondary_keys = tuple(reason.sort_key() for reason in self.secondary_reasons)
        if len(secondary_keys) != len(set(secondary_keys)):
            raise ContractError("plan.secondary_reasons must not contain duplicates")
        for reason in self.secondary_reasons:
            if primary.get(reason.affected_surface) in (None, reason.code):
                raise ContractError(
                    f"plan.secondary_reasons entry {reason.to_dict()} has no distinct "
                    "primary reason on its surface"
                )
        if not isinstance(self.batches, tuple) or not all(
            isinstance(batch, ProviderBatch) for batch in self.batches
        ):
            raise ContractError("plan.batches must be a tuple of ProviderBatch")
        _unique(tuple(batch.id for batch in self.batches), field="plan batch ids")
        if not isinstance(self.lock_deltas, tuple) or not all(
            isinstance(item, str) and item for item in self.lock_deltas
        ):
            raise ContractError("plan.lock_deltas must be a tuple of non-empty strings")
        _unique(self.lock_deltas, field="plan.lock_deltas")
        if list(self.lock_deltas) != sorted(self.lock_deltas):
            raise ContractError("plan.lock_deltas must be sorted")
        validate_digest(self.plan_digest, field="plan.plan_digest")
        if self.plan_digest != digest_payload("evidence-plan-v3", self._payload()):
            raise ContractError("plan_digest does not match plan content")

    def _payload(self) -> dict[str, Any]:
        return {
            "batches": [batch.to_dict() for batch in sorted(self.batches, key=lambda item: item.id)],
            "catalog_digest": self.catalog_digest,
            "family_ids": sorted(self.family_ids),
            "lifecycle": self.lifecycle.value,
            "reasons": [reason.to_dict() for reason in sorted(
                self.reasons, key=lambda item: item.sort_key()
            )],
            "requested_gate": self.requested_gate.value,
            "schema_version": self.schema_version,
            "tool_revision": self.tool_revision,
            "export_content_identity": self.export_content_identity,
            "source_identity": self.source_identity,
            "triggered_family_ids": sorted(self.triggered_family_ids),
        } | _secondary_payload(self.secondary_reasons) | _lock_delta_payload(self.lock_deltas)

    def triggered(self, family_id: str) -> bool:
        """Whether a changed path pointed at this Family, or the sweep forced it."""
        return family_id in self.triggered_family_ids

    @classmethod
    def create(
        cls,
        *,
        requested_gate: GateLevel | str,
        lifecycle: PlanLifecycle | str,
        source_identity: str,
        catalog_digest: str,
        family_ids: tuple[str, ...],
        triggered_family_ids: tuple[str, ...],
        reasons: tuple[PlanReason, ...],
        batches: tuple[ProviderBatch, ...],
        secondary_reasons: tuple[PlanReason, ...] = (),
        lock_deltas: tuple[str, ...] = (),
        tool_revision: str | None = None,
        export_content_identity: str | None = None,
    ) -> Self:
        if tool_revision is None and export_content_identity is None:
            tool_revision, export_content_identity = executed_tool_identity()
        validate_tool_identity(tool_revision, export_content_identity)
        gate = requested_gate if isinstance(requested_gate, GateLevel) else GateLevel.parse(
            requested_gate, field="gate level"
        )
        plan_lifecycle = lifecycle if isinstance(lifecycle, PlanLifecycle) else PlanLifecycle.parse(
            lifecycle, field="plan lifecycle"
        )
        if not all(isinstance(reason, PlanReason) for reason in reasons):
            raise ContractError("plan.reasons must be a tuple of PlanReason")
        if not all(isinstance(reason, PlanReason) for reason in secondary_reasons):
            raise ContractError("plan.secondary_reasons must be a tuple of PlanReason")
        secondary = tuple(sorted(secondary_reasons, key=lambda item: item.sort_key()))
        if not isinstance(lock_deltas, tuple):
            raise ContractError("plan.lock_deltas must be a tuple of non-empty strings")
        deltas = tuple(sorted(lock_deltas))
        fields = (
            PLAN_SCHEMA_VERSION, gate, plan_lifecycle, source_identity, catalog_digest,
            tuple(sorted(family_ids)),
            tuple(sorted(triggered_family_ids)),
            tuple(sorted(reasons, key=lambda item: item.sort_key())),
            tuple(sorted(batches, key=lambda item: item.id)),
        )
        payload = {
            "batches": [batch.to_dict() for batch in fields[8]],
            "catalog_digest": catalog_digest,
            "family_ids": list(fields[5]),
            "lifecycle": plan_lifecycle.value,
            "reasons": [reason.to_dict() for reason in fields[7]],
            "requested_gate": gate.value,
            "schema_version": PLAN_SCHEMA_VERSION,
            "tool_revision": tool_revision,
            "export_content_identity": export_content_identity,
            "source_identity": source_identity,
            "triggered_family_ids": list(fields[6]),
        } | _secondary_payload(secondary) | _lock_delta_payload(deltas)
        return cls(*fields, digest_payload("evidence-plan-v3", payload), tool_revision, export_content_identity, secondary, deltas)

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"plan_digest": self.plan_digest}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        # Adding fields cannot upgrade an older contract; version precedes shape.
        if isinstance(value, Mapping) and "schema_version" in value:
            require_plan_schema(value["schema_version"])
        # `secondary_reasons` is present exactly when non-empty (`_payload`);
        # an explicit empty list is a second spelling of absence and refused.
        optional = tuple(
            name for name in ("secondary_reasons", "lock_deltas")
            if isinstance(value, Mapping) and name in value
        )
        item = strict_object(
            value,
            required=(
                "schema_version", "requested_gate", "lifecycle", "source_identity",
                "catalog_digest", "family_ids", "triggered_family_ids", "reasons",
                "batches", "plan_digest", "tool_revision", "export_content_identity", *optional,
            ),
            contract="EvidencePlan",
        )
        secondary = tuple(PlanReason.from_dict(reason) for reason in _sequence(
            item.get("secondary_reasons", []), field="plan.secondary_reasons"
        ))
        if "secondary_reasons" in optional and not secondary:
            raise ContractError("plan.secondary_reasons is present only when non-empty")
        deltas = tuple(_sequence(item.get("lock_deltas", []), field="plan.lock_deltas"))
        if "lock_deltas" in optional and not deltas:
            raise ContractError("plan.lock_deltas is present only when non-empty")
        return cls(
            require_plan_schema(item["schema_version"]),
            GateLevel.parse(item["requested_gate"], field="gate level"),
            PlanLifecycle.parse(item["lifecycle"], field="plan lifecycle"),
            validate_digest(item["source_identity"], field="plan.source_identity"),
            validate_digest(item["catalog_digest"], field="plan.catalog_digest"),
            tuple(_sequence(item["family_ids"], field="plan.family_ids")),
            tuple(_sequence(item["triggered_family_ids"], field="plan.triggered_family_ids")),
            tuple(PlanReason.from_dict(reason) for reason in _sequence(
                item["reasons"], field="plan.reasons"
            )),
            tuple(ProviderBatch.from_dict(batch) for batch in _sequence(
                item["batches"], field="plan.batches"
            )),
            validate_digest(item["plan_digest"], field="plan.plan_digest"),
            item["tool_revision"],
            item["export_content_identity"],
            secondary,
            deltas,
        )


def _lock_delta_payload(deltas: tuple[str, ...]) -> dict[str, Any]:
    return {"lock_deltas": sorted(deltas)} if deltas else {}


def _secondary_payload(secondary: tuple[PlanReason, ...]) -> dict[str, Any]:
    return {"secondary_reasons": [reason.to_dict() for reason in sorted(
        secondary, key=lambda item: item.sort_key()
    )]} if secondary else {}


@dataclass(frozen=True, slots=True)
class Attestation:
    schema_version: int
    plan_digest: str
    catalog_digest: str
    source_identity: str
    family_id: str
    member_id: str
    batch_id: str
    provider: str
    invocation_identity: str
    execution_context: ExecutionContext
    outcome: ProviderOutcome
    attestation_digest: str

    def __post_init__(self) -> None:
        require_schema(self.schema_version, contract="Attestation")
        for field in ("plan_digest", "catalog_digest", "source_identity"):
            validate_digest(getattr(self, field), field=f"attestation.{field}")
        for field in ("family_id", "member_id", "batch_id", "provider", "invocation_identity"):
            require_text(getattr(self, field), field=f"attestation.{field}")
        if not isinstance(self.execution_context, ExecutionContext):
            raise ContractError("attestation.execution_context must be ExecutionContext")
        if not isinstance(self.outcome, ProviderOutcome):
            raise ContractError("attestation.outcome must be ProviderOutcome")
        validate_digest(self.attestation_digest, field="attestation.attestation_digest")
        if self.attestation_digest != digest_payload("attestation-v1", self._payload()):
            raise ContractError("attestation_digest does not match attestation content")

    def _payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "catalog_digest": self.catalog_digest,
            "execution_context": self.execution_context.to_dict(),
            "family_id": self.family_id,
            "invocation_identity": self.invocation_identity,
            "member_id": self.member_id,
            "outcome": self.outcome.value,
            "plan_digest": self.plan_digest,
            "provider": self.provider,
            "schema_version": self.schema_version,
            "source_identity": self.source_identity,
        }

    @classmethod
    def create(cls, **values: Any) -> Self:
        payload = {"schema_version": SCHEMA_VERSION} | {
            key: (value.to_dict() if isinstance(value, ExecutionContext) else value.value if isinstance(value, Enum) else value)
            for key, value in values.items()
        }
        digest = digest_payload("attestation-v1", payload)
        return cls(schema_version=SCHEMA_VERSION, attestation_digest=digest, **values)

    def to_dict(self) -> dict[str, Any]:
        return self._payload() | {"attestation_digest": self.attestation_digest}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(
            value,
            required=(
                "schema_version", "plan_digest", "catalog_digest", "source_identity",
                "family_id", "member_id", "batch_id", "provider", "invocation_identity",
                "execution_context", "outcome", "attestation_digest",
            ),
            contract="Attestation",
        )
        return cls(
            schema_version=require_schema(item["schema_version"], contract="Attestation"),
            plan_digest=validate_digest(item["plan_digest"], field="attestation.plan_digest"),
            catalog_digest=validate_digest(item["catalog_digest"], field="attestation.catalog_digest"),
            source_identity=validate_digest(item["source_identity"], field="attestation.source_identity"),
            family_id=require_text(item["family_id"], field="attestation.family_id"),
            member_id=require_text(item["member_id"], field="attestation.member_id"),
            batch_id=require_text(item["batch_id"], field="attestation.batch_id"),
            provider=require_text(item["provider"], field="attestation.provider"),
            invocation_identity=require_text(
                item["invocation_identity"], field="attestation.invocation_identity"
            ),
            execution_context=ExecutionContext.from_dict(item["execution_context"]),
            outcome=ProviderOutcome.parse(item["outcome"], field="provider outcome"),
            attestation_digest=validate_digest(
                item["attestation_digest"], field="attestation.attestation_digest"
            ),
        )


def catalog_digest(catalog: Any) -> str:
    """Return the v1 catalog identity; ordering in objects is insignificant."""
    return digest_payload("evidence-catalog-v1", catalog)


def serialize(contract: Any) -> bytes:
    """Serialize a supported contract deterministically."""
    to_dict = getattr(contract, "to_dict", None)
    if not callable(to_dict):
        raise ContractError(f"unsupported contract type {type(contract).__name__}")
    return canonical_json(to_dict())
