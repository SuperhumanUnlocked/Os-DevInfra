"""BL-182 AP-2: export-owned proof-slot policy and the slot resolver.

A Product test declares only that it belongs to a slot: the pytest mark
`gepetto_proof("<slot>")` or the Node header `// @gepetto-proof <slot>`. Everything
else -- the slot's Families, its role, provider, world, the roots it may be
tagged in and the gates that require it -- is policy owned by this export, so a
candidate can move a tagged test but never re-decide what the test proves.

`resolve_cohorts(inventory, dynamic)` turns one `consumer_nodes.CandidateInventory`
into per-Family resolved members for every cohort in `dynamic`: the slot members,
the owner residual (every untagged pytest node and untagged `*.test.js` under the
owner root), the triggers, and an explicit list of slots that bind at T3 only.
It reads nothing but its arguments.

Each cohort has one export-owned mode (`COHORT_MODES`, BL-182 R1): DYNAMIC builds
the cohort from the candidate's inventory through this resolver. Every production
entry point builds through `catalog.candidate_catalog(context, product_root,
canonical_python)`, which collects the inventory once and passes it as
`candidate_cohorts(inventory)`. LEGACY (catalog pins) is retired for C1 (BL-182
AP-3); no cohort is LEGACY today. A candidate cannot change a mode: the mapping is
read-only export source, and the only candidate input, the inventory, carries
tags, never a mode.

Output is sorted at every level, so the same inventory always yields the same
resolution, and therefore the same digest once a factory projects it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import NamedTuple

from .catalog_bootstrap import CADDYFILE
from .consumer_nodes import (
    NODE_TEST_ROOTS,
    NODE_TEST_SUFFIX,
    SLOT_ID,
    SLOT_ID_MAX,
    CandidateInventory,
    InventoryNode,
    NodeTestFile,
)
from .contracts import GateLevel, MemberDerivation, MemberRole
from .identity import ContractError
from .node_test import NODE_TEST_PROVIDER
from .repository_policy import PRODUCT, RepositorySelector
from .worlds import ROOT_WORLD, WORLD_MEMBER_PREFIXES, WORLD_PROVIDERS

PYTEST_PROVIDER = "pytest"
#: The world name a Node slot declares; Node test files are not a pytest world.
NODE_WORLD = "node"
ALL_GATES: tuple[GateLevel, ...] = (GateLevel.T1, GateLevel.T2, GateLevel.T3)
T3_ONLY: tuple[GateLevel, ...] = (GateLevel.T3,)

#: Why a slot is not required at T1/T2. There is no policy-level gate (WO-2-C R3):
#: a slot is required at every gate where it has runnable nodes, so the one reason
#: is ALL_TIER_B -- every node the candidate tagged is tier_b (Product autonomy),
#: and the Family then has no T1/T2 evidence for that slot.
DEFER_ALL_TIER_B = "ALL_TIER_B"


class CohortMode(str, Enum):
    LEGACY = "LEGACY"
    DYNAMIC = "DYNAMIC"


#: R1: one export-owned mode per cohort. Read-only; a candidate never reaches it.
def _modes() -> Mapping[str, CohortMode]:
    from .catalog_slots import COHORT_WAVES, DYNAMIC_WAVES
    # C1 is DYNAMIC; an AP-4 cohort is DYNAMIC once its wave is in DYNAMIC_WAVES (data only).
    return MappingProxyType({"C1": CohortMode.DYNAMIC, **{
        cohort: CohortMode.DYNAMIC if wave in DYNAMIC_WAVES else CohortMode.LEGACY
        for cohort, (_tranche, wave) in COHORT_WAVES.items()}})


COHORT_MODES: Mapping[str, CohortMode] = _modes()


@dataclass(frozen=True)
class DynamicCohorts:
    """Trusted export input: resolve `cohorts` DYNAMIC from `inventory`.

    Only DevInfra code constructs it: production through `candidate_cohorts` (every
    export-DYNAMIC cohort), tests with test-owned inventories. It can make a cohort
    DYNAMIC, never LEGACY, and names nothing outside `COHORT_MODES`.
    """
    cohorts: frozenset[str]
    inventory: CandidateInventory

    def __post_init__(self) -> None:
        if (not isinstance(self.cohorts, frozenset) or not self.cohorts
                or not all(isinstance(c, str) for c in self.cohorts)):
            raise ContractError("COHORT_MODE_INVALID: cohorts must be a non-empty frozenset")
        unknown = sorted(self.cohorts - set(COHORT_MODES))
        if unknown:
            raise ContractError("COHORT_MODE_INVALID: unknown cohorts " + ", ".join(unknown))
        if not isinstance(self.inventory, CandidateInventory):
            raise ContractError("COHORT_MODE_INVALID: inventory must be a CandidateInventory")


def effective_modes(dynamic: DynamicCohorts | None) -> dict[str, CohortMode]:
    """The export modes, with the trusted DYNAMIC override applied."""
    if dynamic is not None and not isinstance(dynamic, DynamicCohorts):
        raise ContractError("COHORT_MODE_UNTRUSTED: " + type(dynamic).__name__)
    modes = dict(COHORT_MODES)
    for cohort in (dynamic.cohorts if dynamic else ()):
        modes[cohort] = CohortMode.DYNAMIC
    if dynamic is None and any(m is CohortMode.DYNAMIC for m in modes.values()):
        raise ContractError(
            "COHORT_INVENTORY_REQUIRED: cohorts " + ", ".join(sorted(c for c, m in modes.items() if m is CohortMode.DYNAMIC))
            + " are DYNAMIC; build the catalog from the candidate (catalog.candidate_catalog)")
    return modes


def policy_carriers() -> tuple[tuple[str, str, InventoryNode | NodeTestFile], ...]:
    """One canonical carrier per DYNAMIC-cohort slot, from the policy alone.

    `(relative path, file text, inventory entry)`: a Node slot's carrier is
    `<allowed root>/fixture-<slot>.test.js` with its header tag, a pytest slot's
    `<allowed root>/test_fixture_<slot>.py` with a module `gepetto_proof` mark.
    It depends on no candidate, so what is built from it -- the policy catalog of
    committed artifacts (`catalog.policy_catalog`) and the carriers planted in
    disposable repositories (`member_coverage.plant_cohort_carriers`) -- moves
    only when the export's policy moves.
    """
    out = []
    for slot in SLOTS:
        if COHORT_MODES.get(slot.cohort) is not CohortMode.DYNAMIC:
            continue
        name = slot.id.replace(".", "_")
        if slot.kind == ROOT_SLOT:
            # A root slot reads every test under its root, untagged (R3).
            relative = f"{slot.allowed_roots[0]}/test_fixture_{name}.py"
            body = ("# Disposable-repo root-slot carrier. Not product evidence.\n\n\n"
                    "def test_fixture_carrier() -> None:\n    assert True\n")
            out.append((relative, body, InventoryNode(slot.world, relative + "::test_fixture_carrier", (), False)))
        elif slot.provider == NODE_TEST_PROVIDER:
            relative = f"{slot.allowed_roots[0]}/fixture-{name}.test.js"
            body = (f"// @gepetto-proof {slot.id}\n// Disposable-repo cohort carrier. Not product evidence.\n"
                    "require('node:test').test('fixture carrier', () => {});\n")
            out.append((relative, body, NodeTestFile(relative, (slot.id,))))
        else:
            relative = f"{slot.allowed_roots[0]}/test_fixture_{name}.py"
            body = ("# Disposable-repo cohort carrier. Not product evidence.\nimport pytest\n\n"
                    f'pytestmark = pytest.mark.gepetto_proof("{slot.id}")\n\n\n'
                    "def test_fixture_carrier() -> None:\n    assert True\n")
            out.append((relative, body, InventoryNode(slot.world, relative + "::test_fixture_carrier", (slot.id,), False)))
    return tuple(out)


def policy_inventory() -> CandidateInventory:
    """The inventory of exactly `policy_carriers()`: what a collection of them reports."""
    carriers = [entry for _relative, _body, entry in policy_carriers()]
    return CandidateInventory("0" * 64, (), tuple(sorted(e for e in carriers if isinstance(e, InventoryNode))),
                              tuple(sorted(e for e in carriers if isinstance(e, NodeTestFile))))


def candidate_cohorts(inventory: CandidateInventory) -> DynamicCohorts:
    """The production input: every export-DYNAMIC cohort, resolved from `inventory`."""
    return DynamicCohorts(frozenset(c for c, m in COHORT_MODES.items() if m is CohortMode.DYNAMIC), inventory)


TAG_SLOT = "tag"
ROOT_SLOT = "root"


class ProofSlot(NamedTuple):
    id: str
    cohort: str
    families: tuple[str, ...]
    role: MemberRole
    provider: str
    world: str
    allowed_roots: tuple[str, ...]
    #: "tag": the candidate's tagged tests inside the allowed roots. "root": every
    #: collected node of the slot's world under its one root, without tags (R3).
    kind: str = TAG_SLOT
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT
    #: The LEGACY member ids this slot's members replace while its cohort is DYNAMIC.
    replaces: tuple[str, ...] = ()
    #: An open PL ruling: a cohort holding such a slot cannot be built DYNAMIC.
    ruling: bool = False


class CohortPolicy(NamedTuple):
    id: str
    owner: str
    owner_root: str
    residual_family: str
    #: Family id -> triggers the policy owns (C1 only; elsewhere the factories own
    #: every trigger, R1). The residual is one of them.
    triggers: tuple[tuple[str, tuple[str, ...]], ...]
    #: Families whose LEGACY members are all replaced (C1: they have no pins).
    whole_families: tuple[str, ...] = ()


# --- C1 (EC.UI), PL/PM rulings R1-R5 of WO-2-B --------------------------------

UI_ROOT = "Gepetto/EC/ui"
UI_TRIGGER = UI_ROOT + "/**"
UI_FAMILIES = ("ec_ui.behavior", "ec_ui.completion", "ec_ui.pending", "ec_ui.runtime")
UI_RESIDUAL = "ec_ui.residual_tests"
#: Today's carriers (`catalog.UI_PROOF`, `catalog.UI_CONSUMER`) live in these roots.
UI_LEDGER_ROOT = UI_ROOT + "/tests"
ROUTER_LAUNCH_ROOT = "Gepetto/EC/router/tests"

C1 = CohortPolicy(
    id="C1",
    owner="EC.UI",
    owner_root=UI_ROOT,
    residual_family=UI_RESIDUAL,
    # R4: any change under the UI prefix selects all four Families, the Caddyfile
    # stays the one extra trigger of `ec_ui.runtime`, no per-file source list.
    # R3: the residual trigger is the UI prefix, never a file pin.
    triggers=(
        ("ec_ui.behavior", (UI_TRIGGER,)),
        ("ec_ui.completion", (UI_TRIGGER,)),
        ("ec_ui.pending", (UI_TRIGGER,)),
        ("ec_ui.runtime", (CADDYFILE, UI_TRIGGER)),
        (UI_RESIDUAL, (UI_TRIGGER,)),
    ),
    whole_families=UI_FAMILIES,
)

C1_SLOTS: tuple[ProofSlot, ...] = (
    *(ProofSlot(f"ec_ui.{key}.oracle", "C1", (f"ec_ui.{key}",), MemberRole.ORACLE,
                NODE_TEST_PROVIDER, NODE_WORLD, (UI_ROOT,))
      for key in ("behavior", "completion", "pending", "runtime")),
    ProofSlot("ec_ui.ledger.wiring", "C1", UI_FAMILIES, MemberRole.WIRING,
              PYTEST_PROVIDER, ROOT_WORLD, (UI_LEDGER_ROOT,)),
    ProofSlot("ec_ui.router_launch.wiring", "C1", ("ec_ui.behavior", "ec_ui.runtime"),
              MemberRole.WIRING, PYTEST_PROVIDER, ROOT_WORLD, (ROUTER_LAUNCH_ROOT,)),
)

def _table_policy() -> tuple[tuple[CohortPolicy, ...], tuple[ProofSlot, ...]]:
    """The AP-4 cohorts and slots, from the maintained table (`catalog_slots`)."""
    from .catalog_slots import COHORT_WAVES, SLOT_ROWS
    cohorts = tuple(CohortPolicy(cohort, "", "", "", ()) for cohort in COHORT_WAVES)
    slots = tuple(
        ProofSlot(slot, cohort, (family,), MemberRole(role), provider, world, roots, kind,
                  MemberDerivation(derivation), members, ruling)
        for slot, cohort, family, role, derivation, provider, world, kind, roots, members, ruling in SLOT_ROWS)
    return cohorts, slots


#: Every cohort the export defines slots for. A cohort's slots are known whether
#: or not the cohort is DYNAMIC; a tag of a LEGACY cohort's slot is inert (R4).
COHORTS: tuple[CohortPolicy, ...] = (C1, *_table_policy()[0])
SLOTS: tuple[ProofSlot, ...] = (*C1_SLOTS, *_table_policy()[1])


def cohort_families(cohort_id: str) -> frozenset[str]:
    """Every Family a cohort's policy touches: its slots', whole and residual Families."""
    cohort = next((c for c in COHORTS if c.id == cohort_id), None)
    if cohort is None:
        raise ContractError("SLOT_COHORT_UNKNOWN: " + cohort_id)
    return frozenset({f for slot in SLOTS if slot.cohort == cohort_id for f in slot.families}
                     | set(cohort.whole_families) | ({cohort.residual_family} - {""}))


# --- resolved shape ------------------------------------------------------------

class ResolvedMember(NamedTuple):
    family_id: str
    #: The slot this member comes from; None for the owner residual.
    slot: str | None
    member_id: str
    provider: str
    role: MemberRole
    #: Product path every selector lies inside (RepositorySelector.physical).
    physical: str
    #: Node ids, or a whole file when every collected node of it is selected.
    product_selectors: tuple[str, ...]
    deselected_markers: tuple[str, ...]
    gates: tuple[GateLevel, ...]
    nodes: int
    tier_b_nodes: int
    derivation: MemberDerivation = MemberDerivation.INDEPENDENT

    def repository_selector(self) -> RepositorySelector:
        return RepositorySelector(self.family_id, "member", self.member_id, PRODUCT,
                                  self.physical, self.product_selectors)


class DeferredSlot(NamedTuple):
    slot: str
    families: tuple[str, ...]
    reason: str


class ResolvedFamily(NamedTuple):
    family_id: str
    triggers: tuple[str, ...]
    members: tuple[ResolvedMember, ...]

    def members_at(self, gate: GateLevel) -> tuple[ResolvedMember, ...]:
        return tuple(m for m in self.members if gate in m.gates)

    def trigger_selectors(self) -> tuple[RepositorySelector, ...]:
        return tuple(RepositorySelector(self.family_id, "trigger", t, PRODUCT, t) for t in self.triggers)


class CohortResolution(NamedTuple):
    cohort: str
    source: str
    families: tuple[ResolvedFamily, ...]
    residual_family: str
    #: Slots not required at T1/T2, with the reason; required at T3.
    not_required_t1_t2: tuple[DeferredSlot, ...]
    owner: str
    owner_root: str
    #: R5: the inventory shows every node under the owner root in a slot, so the
    #: residual has no member. The one case a member-less residual is allowed.
    residual_empty_proven: bool
    #: (Family, LEGACY member id) pairs the cohort's members replace.
    replaced: tuple[tuple[str, str], ...] = ()
    #: Families whose LEGACY members are all replaced.
    whole_families: tuple[str, ...] = ()
    #: The roots this cohort's root slots read (for its inventory digest).
    slot_roots: tuple[str, ...] = ()

    def family(self, family_id: str) -> ResolvedFamily:
        for family in self.families:
            if family.family_id == family_id:
                return family
        raise ContractError("SLOT_FAMILY_UNKNOWN: " + family_id)


# --- policy validation -----------------------------------------------------------

def _under(path: str, root: str) -> bool:
    return path == root or path.startswith(root.rstrip("/") + "/")


def validate_policy(cohorts: Iterable[CohortPolicy], slots: Iterable[ProofSlot]) -> None:
    """The policy itself is export source; a malformed entry refuses before use."""
    cohorts, slots = tuple(cohorts), tuple(slots)
    by_cohort = {c.id: c for c in cohorts}
    if len(by_cohort) != len(cohorts):
        raise ContractError("SLOT_POLICY_INVALID: duplicate cohort")
    ids = [s.id for s in slots]
    if len(set(ids)) != len(ids):
        raise ContractError("SLOT_POLICY_INVALID: duplicate slot")
    for cohort in cohorts:
        families = [f for f, _t in cohort.triggers]
        if len(set(families)) != len(families) or any(not triggers for _f, triggers in cohort.triggers):
            raise ContractError("SLOT_POLICY_INVALID: cohort triggers " + cohort.id)
        if bool(cohort.residual_family) != bool(cohort.owner_root) or (
                cohort.triggers and cohort.residual_family and cohort.residual_family not in families):
            raise ContractError("SLOT_POLICY_INVALID: cohort families " + cohort.id)
    for slot in slots:
        cohort = by_cohort.get(slot.cohort)
        valid = (
            len(slot.id) <= SLOT_ID_MAX and SLOT_ID.fullmatch(slot.id) is not None
            and cohort is not None and slot.families and len(set(slot.families)) == len(slot.families)
            and all((f in dict(cohort.triggers) or not cohort.triggers) and f != cohort.residual_family
                    for f in slot.families)
            and isinstance(slot.role, MemberRole) and isinstance(slot.derivation, MemberDerivation)
            and slot.allowed_roots and slot.kind in (TAG_SLOT, ROOT_SLOT)
            and isinstance(slot.replaces, tuple) and all(isinstance(m, str) and m for m in slot.replaces)
            and (slot.kind == TAG_SLOT or (len(slot.allowed_roots) == 1 and slot.provider != NODE_TEST_PROVIDER))
            and ((slot.provider == NODE_TEST_PROVIDER and slot.world == NODE_WORLD
                  and all((r.rstrip("/") + "/").startswith(NODE_TEST_ROOTS) for r in slot.allowed_roots))
                 or (slot.world in {ROOT_WORLD, *WORLD_PROVIDERS.values()}
                     and slot.provider == _world_provider(slot.world)))
        )
        if not valid:
            raise ContractError("SLOT_POLICY_INVALID: " + slot.id)


def _world_provider(world: str) -> str:
    """The pytest provider of a Python world; the root world uses plain `pytest`."""
    return next((p for p, w in WORLD_PROVIDERS.items() if w == world), PYTEST_PROVIDER)


def _member_prefix(provider: str) -> str:
    return WORLD_MEMBER_PREFIXES.get(provider, provider)


def _common_parent(paths: Iterable[str]) -> str:
    split = [p.split("/") for p in paths]
    common = []
    for parts in zip(*split, strict=False):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    return "/".join(common)


def _physical(selectors: Iterable[str]) -> str:
    """The one path, file or node prefix every selector lies inside."""
    selectors = sorted(set(selectors))
    files = sorted({s.partition("::")[0] for s in selectors})
    if len(files) > 1:
        return _common_parent(files)
    if len(selectors) == 1:
        return selectors[0]
    parts = [s.split("::") for s in selectors]
    common = []
    for segment in zip(*parts, strict=False):
        if len(set(segment)) != 1:
            break
        common.append(segment[0])
    return "::".join(common)


def _compact(selected: Iterable[str], collected_by_file: Mapping[str, frozenset[str]]) -> tuple[str, ...]:
    """Node ids -> selectors: a whole file, or a whole class, when every collected
    node of it is selected; otherwise the node ids."""
    by_file: dict[str, set[str]] = {}
    for nodeid in selected:
        by_file.setdefault(nodeid.partition("::")[0], set()).add(nodeid)
    out = []
    for file, nodeids in sorted(by_file.items()):
        collected = collected_by_file[file]
        if nodeids == collected:
            out.append(file)
            continue
        remaining = set(nodeids)
        # A whole class, then a whole parametrized function, is its own selector.
        for key in (lambda n: "::".join(n.split("::")[:2]) if n.count("::") > 1 else None,
                    lambda n: n.split("[", 1)[0] if "[" in n else None):
            groups: dict[str, set[str]] = {}
            for nodeid in remaining:
                prefix = key(nodeid)
                if prefix:
                    groups.setdefault(prefix, set()).add(nodeid)
            for prefix, ids in groups.items():
                whole = {n for n in collected if n.startswith(prefix + "::") or n.split("[", 1)[0] == prefix}
                if prefix not in collected and ids == whole:
                    out.append(prefix)
                    remaining -= ids
        out.extend(remaining)
    return tuple(sorted(out))


# --- resolver -------------------------------------------------------------------------

def resolve_cohorts(
    inventory: CandidateInventory,
    dynamic: Iterable[str],
    *,
    cohorts: Iterable[CohortPolicy] = COHORTS,
    slots: Iterable[ProofSlot] = SLOTS,
) -> tuple[CohortResolution, ...]:
    """Inventory + policy -> one resolution per DYNAMIC cohort, fail-closed.

    Refusals (all `ContractError`, checked before anything is resolved):
    SLOT_UNKNOWN (a tag the policy does not define), SLOT_COHORT_NOT_DYNAMIC (a tag
    of a known cohort outside `dynamic`), SLOT_PROVIDER_MISMATCH (a pytest tag on a
    Node slot or a Node header on a pytest slot), SLOT_OUTSIDE_WORLD (a pytest tag
    collected in another Python world than the slot's), SLOT_OUTSIDE_ROOT (a tag
    outside every allowed root of the slot), SLOT_EMPTY (a slot of a DYNAMIC cohort
    with no collected node at all). Tier never refuses (R2).
    """
    cohorts, slots = tuple(cohorts), tuple(slots)
    validate_policy(cohorts, slots)
    dynamic = frozenset(dynamic)
    by_cohort = {c.id: c for c in cohorts}
    unknown_cohorts = sorted(dynamic - set(by_cohort))
    if unknown_cohorts:
        raise ContractError("SLOT_COHORT_UNKNOWN: " + ", ".join(unknown_cohorts))
    by_slot = {s.id: s for s in slots}
    ruled = sorted(s.id for s in slots if s.cohort in dynamic and s.ruling)
    if ruled:
        raise ContractError("SLOT_RULING_OPEN: " + ", ".join(ruled) + " -- a PL ruling is open for these slots; "
                            "their cohort cannot be built DYNAMIC before it is made")

    # Every tag, Python and Node, as (slot, kind, world, file, nodeid, tier_b).
    tags = [(slot, PYTEST_PROVIDER, n.world, n.nodeid.partition("::")[0], n.nodeid, n.tier_b)
            for n in inventory.python for slot in n.slots]
    tags += [(slot, NODE_TEST_PROVIDER, NODE_WORLD, f.path, f.path, False)
             for f in inventory.node for slot in f.slots]
    active = []
    for tag in sorted(tags):
        slot_id, kind, world, file, where, _tier = tag
        slot = by_slot.get(slot_id)
        if slot is None:
            raise ContractError(f"SLOT_UNKNOWN: {where} {slot_id!r}")
        if slot.cohort not in dynamic:
            continue  # R4: a policy-defined slot of a LEGACY cohort is inert.
        if slot.kind == ROOT_SLOT:
            raise ContractError(f"SLOT_NOT_TAGGABLE: {where} {slot_id!r} is a root slot; it reads its root untagged")
        if (kind == NODE_TEST_PROVIDER) != (slot.provider == NODE_TEST_PROVIDER):
            raise ContractError(f"SLOT_PROVIDER_MISMATCH: {where} {slot_id!r} is a {slot.provider} slot")
        if world != slot.world:
            raise ContractError(f"SLOT_OUTSIDE_WORLD: {where} {slot_id!r} is collected in {world}, slot world {slot.world}")
        if not any(_under(file, root) for root in slot.allowed_roots):
            raise ContractError(f"SLOT_OUTSIDE_ROOT: {where} {slot_id!r} allowed {list(slot.allowed_roots)}")
        active.append(tag)
    tags = active

    collected_by_file: dict[str, set[str]] = {}
    for node in inventory.python:
        collected_by_file.setdefault(node.nodeid.partition("::")[0], set()).add(node.nodeid)
    frozen = {file: frozenset(ids) for file, ids in collected_by_file.items()}

    def root_hits(slot):
        return sorted((n.nodeid, n.tier_b) for n in inventory.python
                      if n.world == slot.world and _under(n.nodeid.partition("::")[0], slot.allowed_roots[0]))

    result = []
    for cohort_id in sorted(dynamic):
        cohort = by_cohort[cohort_id]
        cohort_slots = sorted((s for s in slots if s.cohort == cohort_id), key=lambda s: s.id)
        hits_of = {s.id: (root_hits(s) if s.kind == ROOT_SLOT else sorted({(t[4], t[5]) for t in tags if t[0] == s.id}))
                   for s in cohort_slots}
        empty = sorted(s.id for s in cohort_slots if not hits_of[s.id])
        if empty:
            # R4: a candidate without the tags cannot plan under this export.
            raise ContractError(
                "SLOT_EMPTY: " + ", ".join(empty) + f" -- no test in this candidate is tagged for {cohort_id}'s "
                "required slots. The candidate must contain the Product commit that tags them "
                "(pytest `gepetto_proof(\"<slot>\")`, Node `// @gepetto-proof <slot>`); a Product ref "
                "without those tags cannot plan under this export.")
        family_ids = sorted({f for f, _t in cohort.triggers} | {f for s in cohort_slots for f in s.families}
                            | set(cohort.whole_families))
        members: dict[str, list[ResolvedMember]] = {f: [] for f in family_ids}
        deferred = []
        for slot in cohort_slots:
            parts = [hits_of[slot.id]]
            if slot.kind == TAG_SLOT and slot.provider != NODE_TEST_PROVIDER and len({b for _n, b in parts[0]}) == 2:
                # R5 per carrier: the slot's wholly tier_b carriers (file, class or
                # function) are a T3-only member beside the member of the rest.
                tier_of = dict(parts[0])
                t3 = set()
                for selector in _compact(tier_of, frozen):
                    covered = [n for n in tier_of if n == selector or n.startswith(selector + "::")
                               or n.split("[", 1)[0] == selector]
                    if all(tier_of[n] for n in covered):
                        t3.update(covered)
                if t3:
                    parts = [[h for h in parts[0] if h[0] not in t3], [h for h in parts[0] if h[0] in t3]]
            for hits in parts:
                tier_b = sum(1 for _n, b in hits if b)
                all_tier_b = slot.provider != NODE_TEST_PROVIDER and tier_b == len(hits)
                # R5: required wherever it has runnable nodes; wholly tier_b -> T3 only.
                gates = T3_ONLY if all_tier_b else ALL_GATES
                if all_tier_b and len(parts) == 1:
                    deferred.append(DeferredSlot(slot.id, slot.families, DEFER_ALL_TIER_B))
                ids = [n for n, _b in hits]
                if slot.kind == ROOT_SLOT:
                    selectors = (slot.allowed_roots[0],)
                elif slot.provider == NODE_TEST_PROVIDER:
                    selectors = tuple(ids)
                else:
                    selectors = _compact(ids, frozen)
                physical = slot.allowed_roots[0] if slot.kind == ROOT_SLOT else _physical(selectors)
                for family in slot.families:
                    members[family].append(ResolvedMember(
                        family, slot.id, f"{_member_prefix(slot.provider)}:{physical}", slot.provider,
                        slot.role, physical, selectors, ("tier_b",) if all_tier_b else (),
                        gates, len(hits), tier_b, slot.derivation))
        root = cohort.owner_root
        untagged_py, untagged_js = [], []
        if cohort.residual_family:
            # Every node under the owner root without a slot of this cohort is residual.
            own = {s.id for s in cohort_slots}
            untagged_py = [n for n in inventory.python
                           if not set(n.slots) & own and _under(n.nodeid.partition("::")[0], root)]
            untagged_js = [f.path for f in inventory.node
                           if not set(f.slots) & own and _under(f.path, root) and f.path.endswith(NODE_TEST_SUFFIX)]
            by_world: dict[str, list] = {}
            for node in untagged_py:
                by_world.setdefault(node.world, []).append(node)
            members.setdefault(cohort.residual_family, [])
            for world, nodes in sorted(by_world.items()):
                provider = _world_provider(world)
                selectors = _compact((n.nodeid for n in nodes), frozen)
                members[cohort.residual_family].append(ResolvedMember(
                    cohort.residual_family, None, f"{_member_prefix(provider)}:{root}", provider,
                    MemberRole.ORACLE, root, selectors, (), ALL_GATES, len(nodes),
                    sum(1 for n in nodes if n.tier_b)))
            if untagged_js:
                members[cohort.residual_family].append(ResolvedMember(
                    cohort.residual_family, None, f"{NODE_TEST_PROVIDER}:{root}", NODE_TEST_PROVIDER,
                    MemberRole.ORACLE, root, tuple(sorted(untagged_js)), (), ALL_GATES, len(untagged_js), 0))
        triggers = dict(cohort.triggers)
        families = []
        for family_id in sorted(members):
            # Members of one Family that select different nodes under one shared
            # prefix: the slot id (and `tier_b` for a slot's T3-only part) after
            # `#` keeps each member id unique. Equal selectors stay a collision.
            shared: dict[str, list[ResolvedMember]] = {}
            for m in members[family_id]:
                shared.setdefault(m.member_id, []).append(m)
            members[family_id] = [
                m._replace(member_id="#".join((m.member_id, m.slot, *m.deselected_markers)))
                if m.slot and len(group := shared[m.member_id]) > 1
                and len({g.product_selectors for g in group}) == len(group) else m
                for m in members[family_id]]
            ordered = tuple(sorted(members[family_id], key=lambda m: (m.member_id, m.slot or "")))
            ids = [m.member_id for m in ordered]
            if len(set(ids)) != len(ids):
                raise ContractError("SLOT_MEMBER_COLLISION: " + family_id + " " + str(sorted(ids)))
            families.append(ResolvedFamily(family_id, tuple(sorted(triggers.get(family_id, ()))), ordered))
        result.append(CohortResolution(
            cohort_id, inventory.source, tuple(families), cohort.residual_family, tuple(sorted(deferred)),
            cohort.owner, root, bool(cohort.residual_family) and not untagged_py and not untagged_js,
            tuple(sorted({(f, m) for s in cohort_slots for f in s.families for m in s.replaces})),
            tuple(sorted(cohort.whole_families)),
            tuple(sorted({s.allowed_roots[0] for s in cohort_slots if s.kind == ROOT_SLOT}))))
    return tuple(result)


def resolution_rows(resolution: CohortResolution) -> tuple[tuple[str, ...], ...]:
    """Flat, sorted table: family, slot, member, role, gates, deselected, selectors."""
    return tuple(
        (m.family_id, m.slot or "(residual)", m.member_id, m.role.value,
         "+".join(g.value for g in m.gates), ",".join(m.deselected_markers) or "-",
         f"{m.nodes}/{m.tier_b_nodes}b", " ".join(m.product_selectors))
        for f in resolution.families for m in f.members)
