"""Test-owned catalog construction for self-tests that do not exercise a candidate.

Since BL-182 AP-3 the UI cohort (C1) is DYNAMIC: a production catalog is built
from the candidate's inventory (`catalog.candidate_catalog`). Self-tests about
everything else need a catalog without collecting a Product, so they build it
from `FIXTURE_INVENTORY`: the six C1 carriers at their Product paths, tagged as
Product tags them, and nothing under the UI root untagged -- the shape of Product
`c4849bb6` (BL-182 WO-2-C live inventory) -- plus, since BL-182 WO-4-C flipped
waves W1-W4, the AP-4 carriers in the shape of the tagged Product `fd06900b`
(`ap4_fixture_nodes`): one node per carrier of every DYNAMIC AP-4 slot, at the
selector of each LEGACY member the slot replaces (export policy
`catalog_slots.SLOT_ROWS`), tier_b exactly where that pin deselected it, and one
untagged node under each root slot's root. Self-tests therefore assert slots,
Families and roles (`slot_member_ids`), never a Product test path or a member id.
`ap4_carriers` (the export's synthetic policy carriers) are real files for
disposable repositories. Tests that prove the candidate path itself collect a
real or disposable product instead.
"""

from __future__ import annotations

from functools import cache
from types import MappingProxyType
from unittest import mock

from gepetto_devinfra.quality import proof_slots
from gepetto_devinfra.quality.catalog import representative_catalog
from gepetto_devinfra.quality.consumer_nodes import (
    CandidateInventory,
    InventoryNode,
    NodeTestFile,
    collect_inventory,
)
from gepetto_devinfra.quality.proof_slots import (
    COHORT_MODES,
    ROOT_SLOT,
    SLOTS,
    CohortMode,
    DynamicCohorts,
    candidate_cohorts,
    policy_carriers,
    resolve_cohorts,
)

LEDGER = "Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py"
ROUTER = "Gepetto/EC/router/tests/test_runtime_launch_contract.py"
PANELS = "Gepetto/EC/ui/js/panels/"
SUITES = {
    "completion": PANELS + "completion-contract-view.test.js",
    "pending": PANELS + "reconcile-pending.test.js",
    "runtime": PANELS + "runtime-launch-contract.test.js",
    "behavior": PANELS + "ui-behavior.test.js",
}

def ap4_carriers():
    """`(relative path, file text, inventory entry)` of every DYNAMIC slot outside C1."""
    dynamic = [slot for slot in SLOTS if COHORT_MODES.get(slot.cohort) is CohortMode.DYNAMIC]
    carriers = policy_carriers()
    assert len(dynamic) == len(carriers)
    return tuple(carrier for slot, carrier in zip(dynamic, carriers) if slot.cohort != "C1")


def _ap4_slots():
    return tuple(s for s in SLOTS if s.cohort != "C1" and COHORT_MODES.get(s.cohort) is CohortMode.DYNAMIC)


def _carrier_nodeid(selector):
    """A collected node at `selector`: the function itself, or one test in the file, class or folder."""
    file, _, tail = selector.partition("::")
    if not file.endswith(".py"):
        return f"{selector.rstrip('/')}/test_fixture_carrier.py::test_fixture_carrier"
    return selector if tail and tail.rsplit("::", 1)[-1][:1].islower() else f"{selector}::test_fixture_carrier"


@cache
def ap4_fixture_nodes():
    """The DYNAMIC AP-4 carriers in the tagged Product's shape (see the module docstring)."""
    legacy = MappingProxyType({"C1": CohortMode.DYNAMIC, **{s.cohort: CohortMode.LEGACY for s in SLOTS if s.cohort != "C1"}})
    with mock.patch.object(proof_slots, "COHORT_MODES", legacy):
        pinned = representative_catalog(_FIXTURE_CONTEXT, dynamic=DynamicCohorts(frozenset({"C1"}), _C1_INVENTORY))
    # Every pin of a tag slot: (world, selector, slot, tier_b as the pin deselected it).
    pins = []
    nodes = set()
    for slot in _ap4_slots():
        if slot.kind == ROOT_SLOT:
            nodes.add((slot.world, _carrier_nodeid(slot.allowed_roots[0])))  # read untagged
            continue
        (family_id,) = slot.families
        for member_id in slot.replaces:
            member = next(m for m in pinned.family(family_id).members if m.id == member_id)
            for selector in pinned.declaration(family_id, "member", member_id).product_selectors:
                pins.append((slot.world, selector, slot.id, "tier_b" in member.deselected_markers))
                nodes.add((slot.world, _carrier_nodeid(selector)))
                if "::" in selector:
                    # A class or function carrier shares its file with other tests, as in the
                    # Product, so the resolver does not compact it to the whole file.
                    nodes.add((slot.world, selector.partition("::")[0] + "::test_fixture_sibling"))

    def covers(selector, nodeid):
        if not selector.partition("::")[0].endswith(".py"):
            return nodeid.startswith(selector.rstrip("/") + "/")
        return nodeid == selector or nodeid.startswith(selector + "::")

    # As a Product mark does: a file or class tag (and its tier_b) reaches every test inside it.
    out = []
    for world, nodeid in sorted(nodes):
        hits = [(slot, tier) for w, selector, slot, tier in pins if w == world and covers(selector, nodeid)]
        out.append(InventoryNode(world, nodeid, tuple(sorted({s for s, _t in hits})), any(t for _s, t in hits)))
    return tuple(out)


def with_ap4(inventory):
    """`inventory` plus the AP-4 carriers: a C1 test universe the flipped export can build."""
    return inventory._replace(python=tuple(sorted({*inventory.python, *ap4_fixture_nodes()})))


def _members_of(inventory):
    """(Family, member id) -> slot, as the export resolves `inventory`."""
    dynamic = frozenset(c for c, m in COHORT_MODES.items() if m is CohortMode.DYNAMIC)
    return MappingProxyType({(m.family_id, m.member_id): m.slot
                             for r in resolve_cohorts(inventory, dynamic) for f in r.families for m in f.members})


@cache
def _fixture_members():
    """(Family, member id) -> slot, as the export resolves `FIXTURE_INVENTORY`."""
    return _members_of(FIXTURE_INVENTORY)


#: catalog digest -> the (Family, member id) -> slot map of the inventory it was built
#: from. A DYNAMIC member id does not always name its slot (`#<slot>` only on a
#: collision), so a catalog's slots are read from its own resolution (F182-05).
_SLOT_MAPS: dict = {}


def _registered(catalog, members):
    _SLOT_MAPS.setdefault(catalog.digest, members)
    return catalog


def slot_member_ids(family_id, slot_id):
    """The member ids the fixture candidate resolves for `slot_id` in `family_id`; never empty."""
    ids = frozenset(m for (f, m), s in _fixture_members().items() if (f, s) == (family_id, slot_id))
    assert ids, (family_id, slot_id)
    return ids


def slot_runs(catalog, plan, family_id, slot_id):
    """Whether `plan` binds every runnable (non-tier_b) member of `slot_id` in `family_id`."""
    ids = slot_member_ids(family_id, slot_id)
    runnable = {m.id for m in catalog.family(family_id).members if m.id in ids and "tier_b" not in m.deselected_markers}
    bound = {r.member_id for b in plan.batches for r in b.members if r.family_id == family_id}
    return bool(runnable) and runnable <= bound


def slot_member_ids_in(catalog, family_id, slot_id):
    """The member ids `catalog` itself holds for `slot_id` in `family_id`; never empty.

    The slots come from the resolution of the inventory `catalog` was built from
    (`offline_catalog`, `reference_catalog`), so this reads the
    fixture's catalog and a real candidate's alike (F182-05).
    """
    members = _SLOT_MAPS[catalog.digest]
    ids = frozenset(m.id for m in catalog.family(family_id).members if members.get((family_id, m.id)) == slot_id)
    assert ids, (family_id, slot_id)
    return ids


def member_selectors(catalog, family_id, member):
    """A member's declared product selectors (LEGACY or DYNAMIC; never derived from its id)."""
    return catalog.declaration(family_id, "member", member.id).product_selectors


@cache
def fixture_projections():
    """(Family, member id) -> the resolved `RepositorySelector` of each DYNAMIC member of the fixture."""
    catalog = offline_catalog(_FIXTURE_CONTEXT)
    members = set(_fixture_members())
    return {(s.family_id, s.logical): s for s in catalog.repository_selectors
            if s.kind == "member" and (s.family_id, s.logical) in members}


def slot_of(family_id, member_id):
    """The slot of a resolved member of the fixture candidate (None for a residual or LEGACY member)."""
    return _fixture_members().get((family_id, member_id))


from gepetto_devinfra.quality.contracts import ExecutionContext, PrivilegeLevel  # noqa: E402

_FIXTURE_CONTEXT = ExecutionContext("1", "wt", PrivilegeLevel.STANDARD, "py", "EX1", False)
_C1_INVENTORY = CandidateInventory(
    "c" * 64,
    (("assessment", "fixture"), ("root", "fixture")),
    (
        InventoryNode("root", ROUTER + "::test_ui_bytes_are_served", ("ec_ui.router_launch.wiring",), True),
        InventoryNode("root", LEDGER + "::test_external_consumer_ledger_is_terminal", ("ec_ui.ledger.wiring",), False),
    ),
    tuple(NodeTestFile(path, (f"ec_ui.{key}.oracle",)) for key, path in sorted(SUITES.items(), key=lambda kv: kv[1])),
)
FIXTURE_INVENTORY = with_ap4(_C1_INVENTORY)


def offline_catalog(required_context):
    """`representative_catalog` over the test-owned C1 inventory."""
    return _registered(representative_catalog(required_context, dynamic=candidate_cohorts(FIXTURE_INVENTORY)),
                       _fixture_members())


@cache
def reference_inventory():
    """The configured reference Product's inventory, collected once per worker."""
    from tests.product_reference import reference
    product = reference()
    return collect_inventory(product.root, product.python, frozenset(slot.id for slot in SLOTS))


@cache
def reference_catalog(required_context):
    """The candidate catalog of the configured reference Product (`--product-root`).

    What `catalog_map` renders and what a production entry point builds: the
    reference candidate's real inventory, collected once per worker and context.
    The reference must carry the C1 tags, or this refuses (R4). Built exactly as
    `catalog.candidate_catalog` builds it, from the shared `reference_inventory()`.
    """
    inventory = reference_inventory()
    return _registered(representative_catalog(required_context, dynamic=candidate_cohorts(inventory)),
                       _members_of(inventory))
