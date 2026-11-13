"""Test-owned catalog construction for self-tests that do not exercise a candidate.

Every cohort is resolved from a candidate's inventory (`catalog.candidate_catalog`).
Self-tests about everything else build their catalog from `fixture_inventory()`:
the six C1 carriers at their Product paths, tagged as Product tags them, with
nothing under the UI root untagged, plus every other node of the configured
reference Product's own inventory (`reference_inventory`, collected once per
worker). The AP-4 cohorts therefore resolve to the reference candidate's real
shape -- its tags, its tier_b marks, its files -- and DevInfra names no Product
test for them. Self-tests assert slots, Families and roles (`slot_member_ids`),
never a Product test path or a member id. The export's policy carriers
(`ap4_carriers`, `with_ap4`) are the AP-4 universe of disposable repositories and
pure resolver cases. Tests that prove the candidate path itself collect a real or
disposable product instead.
"""

from __future__ import annotations

from functools import cache
from types import MappingProxyType

from gepetto_devinfra.quality.catalog import representative_catalog
from gepetto_devinfra.quality.consumer_nodes import (
    CandidateInventory,
    InventoryNode,
    NodeTestFile,
    collect_inventory,
)
from gepetto_devinfra.quality.proof_slots import (
    SLOTS,
    UI_ROOT,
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
    """`(relative path, file text, inventory entry)` of every slot outside C1."""
    carriers = policy_carriers()
    assert len(SLOTS) == len(carriers)
    return tuple(carrier for slot, carrier in zip(SLOTS, carriers) if slot.cohort != "C1")


def with_ap4(inventory):
    """`inventory` plus the AP-4 policy carriers: a C1 test universe the export can build."""
    entries = [entry for _relative, _body, entry in ap4_carriers()]
    return inventory._replace(
        python=tuple(sorted({*inventory.python, *(e for e in entries if isinstance(e, InventoryNode))})),
        node=tuple(sorted({*inventory.node, *(e for e in entries if isinstance(e, NodeTestFile))})))


def _members_of(inventory):
    """(Family, member id) -> slot, as the export resolves `inventory`."""
    return MappingProxyType({(m.family_id, m.member_id): m.slot
                             for r in resolve_cohorts(inventory) for f in r.families for m in f.members})


@cache
def _fixture_members():
    """(Family, member id) -> slot, as the export resolves `fixture_inventory()`."""
    return _members_of(fixture_inventory())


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
    """A member's declared product selectors (never derived from its id)."""
    return catalog.declaration(family_id, "member", member.id).product_selectors


@cache
def fixture_projections():
    """(Family, member id) -> the resolved `RepositorySelector` of each resolved member of the fixture."""
    catalog = offline_catalog(_FIXTURE_CONTEXT)
    members = set(_fixture_members())
    return {(s.family_id, s.logical): s for s in catalog.repository_selectors
            if s.kind == "member" and (s.family_id, s.logical) in members}


def slot_of(family_id, member_id):
    """The slot of a resolved member of the fixture candidate (None for a residual or factory member)."""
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
C1_SLOT_IDS = frozenset(slot.id for slot in SLOTS if slot.cohort == "C1")


@cache
def fixture_inventory():
    """`_C1_INVENTORY` plus the reference Product's nodes outside C1's carriers.

    A file holding a C1-tagged node, and everything under the UI root, is C1's:
    only the test-owned C1 carriers stand there, so C1 stays the known fixture.
    """
    reference = reference_inventory()
    c1_files = {n.nodeid.partition("::")[0] for n in reference.python if set(n.slots) & C1_SLOT_IDS}
    others = tuple(n for n in reference.python
                   if n.nodeid.partition("::")[0] not in c1_files
                   and not n.nodeid.startswith(UI_ROOT + "/"))
    return _C1_INVENTORY._replace(python=tuple(sorted({*_C1_INVENTORY.python, *others})))


def offline_catalog(required_context):
    """`representative_catalog` over `fixture_inventory()`."""
    return _registered(representative_catalog(required_context, inventory=fixture_inventory()),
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
    return _registered(representative_catalog(required_context, inventory=inventory),
                       _members_of(inventory))
