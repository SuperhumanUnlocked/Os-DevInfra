"""BL-182 AP-2 WO-2-C: the catalog's cohort record and the DYNAMIC build checks.

`catalog.representative_catalog` builds a cohort DYNAMIC only through
`resolve_dynamic`, which resolves the inventory (`proof_slots.resolve_cohorts`)
and proves, independently of the resolver, that every node under the owner root
is owned once (`require_cohort_census`) and that every member binds exactly at
its resolved gates (`require_gate_binding`). `CohortRecord` binds the result into
the catalog digest; `require_cohort_records` re-checks it on every build and load.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Self

from .catalog_owners import RESIDUAL_ROOTS
from .consumer_nodes import CandidateInventory
from .contracts import (
    EvidenceFamily,
    EvidenceMember,
    GateLevel,
    member_is_bound,
)
from .identity import (
    ContractError,
    digest_payload,
    require_text,
    strict_object,
    validate_digest,
)
from .node_test import NODE_TEST_PROVIDER
from .proof_slots import (
    CohortMode,
    CohortResolution,
    DynamicCohorts,
    ResolvedMember,
    effective_modes,
    resolve_cohorts,
)
from .repository_policy import RESIDUAL_FAMILY_SUFFIX


@dataclass(frozen=True, slots=True)
class CohortRecord:
    """A cohort this catalog built DYNAMIC, bound into the catalog digest.

    `inventory` is the digest of the cohort's own inventory projection
    (`cohort_inventory_digest`): every tagged node and every test under the owner
    root, with its slots and tier. The catalog therefore moves when the cohort's
    tests move, not on every unrelated Product byte.

    R3 facts a plan bound to this catalog states truthfully:
    * `tier_b_only_slots`: slots whose every tagged node is tier_b; they are not
      required at T1/T2 and the Families they feed have no T1/T2 evidence for them.
    * `residual_empty_proven`: the inventory placed every node under the owner
      root in a slot, so the owner's residual has no member -- and the catalog then
      omits that Family: the planner refuses a triggered Family with no executable
      member (`planner._select_architecture`, "selects zero executable members").
    """
    cohort: str
    mode: str
    owner: str
    residual_family: str
    inventory: str
    residual_empty_proven: bool
    slots: tuple[str, ...]
    tier_b_only_slots: tuple[str, ...]

    def __post_init__(self) -> None:
        require_text(self.cohort, field="cohort.cohort")
        # A cohort without an owner root has neither owner nor residual (both "").
        if not all(isinstance(getattr(self, f), str) for f in ("owner", "residual_family")) or (
                bool(self.owner) != bool(self.residual_family)):
            raise ContractError("COHORT_RECORD_INVALID: owner and residual_family come together")
        validate_digest(self.inventory, field="cohort.inventory")
        if self.mode != "DYNAMIC":
            raise ContractError(f"COHORT_RECORD_INVALID: {self.cohort} mode {self.mode!r}; only DYNAMIC is recorded")
        if type(self.residual_empty_proven) is not bool:
            raise ContractError("COHORT_RECORD_INVALID: residual_empty_proven must be a boolean")
        for field, allow_empty in (("slots", False), ("tier_b_only_slots", True)):
            values = getattr(self, field)
            if (not isinstance(values, tuple) or (not values and not allow_empty)
                    or list(values) != sorted(set(values))
                    or not all(isinstance(slot, str) and slot for slot in values)):
                raise ContractError(f"COHORT_RECORD_INVALID: {field} must be sorted and unique")
        if not set(self.tier_b_only_slots) <= set(self.slots):
            raise ContractError("COHORT_RECORD_INVALID: tier_b_only_slots outside slots")

    def to_dict(self) -> dict[str, Any]:
        return {"cohort": self.cohort, "inventory": self.inventory, "mode": self.mode, "owner": self.owner,
                "residual_empty_proven": self.residual_empty_proven,
                "residual_family": self.residual_family, "slots": list(self.slots),
                "tier_b_only_slots": list(self.tier_b_only_slots)}

    @classmethod
    def from_dict(cls, value: Any) -> Self:
        item = strict_object(value, required=("cohort", "inventory", "mode", "owner", "residual_empty_proven",
                                              "residual_family", "slots", "tier_b_only_slots"),
                             contract="CohortRecord")
        for field in ("slots", "tier_b_only_slots"):
            if not isinstance(item[field], list):
                raise ContractError(f"cohort.{field} must be an array")
        return cls(item["cohort"], item["mode"], item["owner"], item["residual_family"], item["inventory"],
                   item["residual_empty_proven"], tuple(item["slots"]), tuple(item["tier_b_only_slots"]))

    def notices(self) -> tuple[str, ...]:
        """R3, in words: what a T1/T2 plan over this catalog does not claim, and why."""
        out = [f"cohort {self.cohort}: slot {slot} is not required at T1/T2 -- every node tagged for it is "
               f"tier_b, so it binds at T3 only and its Families have no T1/T2 evidence for it"
               for slot in self.tier_b_only_slots]
        if self.residual_empty_proven:
            out.append(f"cohort {self.cohort}: residual {self.residual_family} is proven empty -- every test "
                       f"under the {self.owner} root carries a slot -- and is omitted from the catalog")
        return tuple(out)


def cohort_inventory_digest(resolution: CohortResolution, inventory: CandidateInventory, slots: Iterable[str]) -> str:
    """Digest of what the cohort read: tagged nodes of its slots and every test under its root."""
    slots = frozenset(slots)
    roots = tuple(r for r in (resolution.owner_root, *resolution.slot_roots) if r)

    def under(path: str) -> bool:
        return any(path == root or path.startswith(root + "/") for root in roots)

    python = sorted([n.world, n.nodeid, list(n.slots), n.tier_b] for n in inventory.python
                    if set(n.slots) & slots or under(n.nodeid.partition("::")[0]))
    node = sorted([f.path, list(f.slots)] for f in inventory.node if set(f.slots) & slots or under(f.path))
    return digest_payload("cohort-inventory-v1", {"cohort": resolution.cohort, "python": python, "node": node})


def catalog_notices(catalog: Any) -> tuple[str, ...]:
    """Every R3 statement of a catalog's DYNAMIC cohorts, in cohort order."""
    return tuple(line for record in getattr(catalog, "cohorts", ()) for line in record.notices())


def require_cohort_records(catalog: Any) -> None:
    """R5 at the catalog: a residual may be empty only where a record proves it.

    Each DYNAMIC record names its owner's residual Family. Proven empty means the
    catalog omits that Family; not proven means it is present and keeps the
    independent-oracle rule every Family has. A residual present despite a proof,
    a recorded residual missing without one, or any residual Family without
    members -- a non-empty residual treated as empty -- refuses.
    """
    if not isinstance(catalog.cohorts, tuple) or not all(isinstance(r, CohortRecord) for r in catalog.cohorts):
        raise ContractError("catalog.cohorts must be a tuple of CohortRecord")
    names = [r.cohort for r in catalog.cohorts]
    if len(names) != len(set(names)) or names != sorted(names):
        raise ContractError("COHORT_RECORD_INVALID: cohorts must be unique and sorted")
    families = {family.id: family for family in catalog.families}
    for record in catalog.cohorts:
        if not record.residual_family:
            continue
        if RESIDUAL_ROOTS.get(record.owner, (None,))[0] != record.residual_family:
            raise ContractError(f"COHORT_RECORD_INVALID: {record.cohort} residual {record.residual_family!r}")
        residual = families.get(record.residual_family)
        if record.residual_empty_proven:
            if residual is not None:
                raise ContractError(f"COHORT_RESIDUAL_CLAIM_FALSE: {record.residual_family} is present but recorded empty")
        elif residual is None or residual.owner != record.owner or not residual.semantic_proof_required or not residual.members:
            raise ContractError(f"COHORT_RESIDUAL_CLAIM_FALSE: {record.residual_family} is empty or missing without proof")
    # A catalog may hold any subset of Families (fixtures, projections), so an
    # absent residual is not itself a claim; a present one is never member-less.
    # Dropping a record changes the digest, which every plan is bound to.
    empty = sorted(f.id for f in catalog.families if not f.members and f.id.endswith(RESIDUAL_FAMILY_SUFFIX))
    if empty:
        raise ContractError(f"COHORT_RESIDUAL_CLAIM_FALSE: residual Families without members {empty}")


def dynamic_member(member: ResolvedMember) -> EvidenceMember:
    return EvidenceMember(member.member_id, member.provider, member.role,
                          member.derivation, deselected_markers=member.deselected_markers)


def require_gate_binding(resolution: CohortResolution) -> None:
    """R3: a member is bound at exactly the gates it has runnable nodes for."""
    for family in resolution.families:
        for member in family.members:
            bound = tuple(gate for gate in GateLevel
                          if member_is_bound(dynamic_member(member), family_triggered=True, gate=gate))
            if bound != member.gates:
                raise ContractError(
                    f"COHORT_GATE_BINDING_MISMATCH: {family.family_id} {member.member_id} binds "
                    f"{[g.value for g in bound]}, resolved {[g.value for g in member.gates]}")


def require_cohort_census(resolution: CohortResolution, inventory: CandidateInventory) -> None:
    """Independent of the resolver: every node under the owner root is owned once.

    Tagged nodes are owned by slot members, untagged ones by the residual -- and
    the residual holds exactly the untagged ones, so `residual_empty_proven` is
    true iff nothing under the root is untagged (R5).
    """
    if resolution.source != inventory.source:
        raise ContractError("COHORT_CENSUS_INCOMPLETE: resolution and inventory name different sources")
    root = resolution.owner_root
    if not root:
        return  # no owner root: root slots read whole directories, nothing is residual

    def under(path: str) -> bool:
        return path == root or path.startswith(root + "/")

    by_file: dict[str, set[str]] = {}
    for node in inventory.python:
        by_file.setdefault(node.nodeid.partition("::")[0], set()).add(node.nodeid)

    def expand(member: ResolvedMember) -> set[str]:
        if member.provider == NODE_TEST_PROVIDER:
            return set(member.product_selectors)
        return {n for selector in member.product_selectors
                for n in (by_file.get(selector, set()) if "::" not in selector else {selector})}

    tagged: set[str] = set()
    residual: set[str] = set()
    for family in resolution.families:
        for member in family.members:
            (residual if member.slot is None else tagged).update(expand(member))
    tests = [f for f in inventory.node if under(f.path) and f.path.endswith(".test.js")]
    own = {m.slot for family in resolution.families for m in family.members if m.slot}
    untagged = ({n.nodeid for n in inventory.python if not set(n.slots) & own and under(n.nodeid.partition("::")[0])}
                | {f.path for f in tests if not set(f.slots) & own})
    universe = ({n.nodeid for n in inventory.python if under(n.nodeid.partition("::")[0])}
                | {f.path for f in tests})
    unowned = sorted(universe - tagged - residual)
    if unowned or residual != untagged:
        raise ContractError(
            f"COHORT_CENSUS_INCOMPLETE: {resolution.cohort} unowned {unowned[:5]} "
            f"residual-not-untagged {sorted(residual ^ untagged)[:5]}")
    if resolution.residual_empty_proven != (not untagged):
        raise ContractError(
            f"COHORT_RESIDUAL_CLAIM_FALSE: {resolution.cohort} claims empty="
            f"{resolution.residual_empty_proven}, inventory has {len(untagged)} untagged")


def resolve_dynamic(dynamic: DynamicCohorts | None) -> dict[str, CohortResolution]:
    """Resolutions of every DYNAMIC cohort, each census- and gate-checked; {} if none."""
    modes = effective_modes(dynamic)
    names = sorted(c for c, mode in modes.items() if mode is CohortMode.DYNAMIC)
    if not names:
        return {}
    if dynamic is None:  # effective_modes already refuses this; kept for the type checker
        raise ContractError("COHORT_INVENTORY_REQUIRED")
    resolutions = {r.cohort: r for r in resolve_cohorts(dynamic.inventory, names)}
    for resolution in resolutions.values():
        require_cohort_census(resolution, dynamic.inventory)
        require_gate_binding(resolution)
    return resolutions


def cohort_record(resolution: CohortResolution, inventory: CandidateInventory) -> CohortRecord:
    """The digest-bound record of one DYNAMIC cohort resolution."""
    slots = tuple(sorted({m.slot for f in resolution.families for m in f.members if m.slot}))
    return CohortRecord(resolution.cohort, CohortMode.DYNAMIC.value, resolution.owner, resolution.residual_family,
                        cohort_inventory_digest(resolution, inventory, slots), resolution.residual_empty_proven,
                        slots, tuple(sorted({d.slot for d in resolution.not_required_t1_t2})))


def apply_cohorts(families: tuple[EvidenceFamily, ...], resolutions: dict[str, CohortResolution]):
    """BL-182 R1: build every DYNAMIC cohort from policy data alone.

    Each Family keeps its factory metadata (property, owner, evidence category,
    edge, fallback, disposition) and its factory triggers unless the cohort's
    policy owns them (C1). A DYNAMIC cohort removes the LEGACY members its slots
    name (`ProofSlot.replaces`) -- all of them for a whole Family -- and adds the
    resolved ones; members of LEGACY cohorts stay, so one Family can hold DYNAMIC
    and LEGACY members at once. A cohort's residual is rebuilt from its resolution,
    or omitted when proven empty. A Family no factory declares refuses.
    """
    from dataclasses import replace
    by_id = {f.id: f for f in families}
    touched: dict[str, EvidenceFamily] = {}
    omitted = set()
    for name, resolution in sorted(resolutions.items()):
        for resolved in resolution.families:
            current = touched.get(resolved.family_id, by_id.get(resolved.family_id))
            if current is None:
                raise ContractError(f"COHORT_FAMILY_UNDECLARED: {name} {resolved.family_id}")
            if resolved.family_id == resolution.residual_family and resolution.residual_empty_proven:
                omitted.add(resolved.family_id)
                continue
            whole = resolved.family_id in resolution.whole_families or resolved.family_id == resolution.residual_family
            kept = () if whole else tuple(m for m in current.members
                                          if (resolved.family_id, m.id) not in resolution.replaced)
            touched[resolved.family_id] = replace(
                current, members=(*kept, *(dynamic_member(m) for m in resolved.members)),
                triggers=resolved.triggers or current.triggers)
    return tuple(touched.get(f.id, f) for f in families if f.id not in omitted)
