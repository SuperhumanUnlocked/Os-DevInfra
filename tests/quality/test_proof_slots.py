"""BL-182 AP-2 WO-2-B: C1 slot policy and the slot resolver.

The universes here are test-owned `CandidateInventory` values: the resolver's
input contract, whose collection `test_candidate_inventory.py` proves. MIRROR
carries the six C1 carriers as Product tags them, plus nodes outside the owner
root and another world that the resolver must leave alone.
"""

from __future__ import annotations

import re

import pytest

from gepetto_devinfra.quality import ContractError, consumer_nodes, proof_slots
from gepetto_devinfra.quality.catalog_bootstrap import CADDYFILE
from gepetto_devinfra.quality.catalog_owners import RESIDUAL_ROOTS, UI_OWNER, UI_ROOT
from gepetto_devinfra.quality.consumer_nodes import (
    CandidateInventory,
    InventoryNode,
    NodeTestFile,
)
from gepetto_devinfra.quality.contracts import (
    GateLevel,
    MemberDerivation,
    MemberRole,
    trigger_matches,
)
from gepetto_devinfra.quality.proof_slots import (
    C1,
    DEFER_ALL_TIER_B,
    CohortPolicy,
    DeferredSlot,
    ProofSlot,
    resolution_rows,
    resolve_cohorts,
)
from gepetto_devinfra.quality.repository_policy import PRODUCT_FAMILY_IDS

LEDGER = "Gepetto/EC/ui/tests/test_ui_external_consumer_ledger.py"
ROUTER = "Gepetto/EC/router/tests/test_runtime_launch_contract.py"
PANELS = "Gepetto/EC/ui/js/panels/"
SUITES = {
    "completion": PANELS + "completion-contract-view.test.js",
    "pending": PANELS + "reconcile-pending.test.js",
    "runtime": PANELS + "runtime-launch-contract.test.js",
    "behavior": PANELS + "ui-behavior.test.js",
}
OUTSIDE = "Gepetto/M2/tests/test_routing.py::test_route"
ASSESSMENT = "Gepetto/E3/assessment/tests/test_pipeline.py::test_run"
LEDGER_SLOT, ROUTER_SLOT = "ec_ui.ledger.wiring", "ec_ui.router_launch.wiring"
S0 = "ec_ui.behavior.oracle"


def py(nodeid, *slots, tier_b=False, world="root"):
    return InventoryNode(world, nodeid, tuple(sorted(slots)), tier_b)


def mirror(*, python=(), node=(), drop=()):
    """The six carriers as Product tags them; `drop` removes carrier ids, then `python`/`node` add."""
    nodes = [
        py(LEDGER + "::test_every_reader_is_declared", LEDGER_SLOT),
        py(LEDGER + "::test_ledger_names_existing_files", LEDGER_SLOT),
        py(ROUTER + "::TestLaunch::test_ui_bytes_served", ROUTER_SLOT, tier_b=True),
        py(ROUTER + "::TestLaunch::test_cache_revalidates", ROUTER_SLOT, tier_b=True),
        py(OUTSIDE),
        py(ASSESSMENT, world="assessment"),
    ]
    files = [NodeTestFile(path, (f"ec_ui.{key}.oracle",)) for key, path in SUITES.items()]
    nodes = [n for n in nodes if n.nodeid not in drop] + list(python)
    files = [f for f in files if f.path not in drop] + list(node)
    return CandidateInventory("f" * 64, (("root", "r"), ("assessment", "a")),
                              tuple(sorted(nodes)), tuple(sorted(files)))


def resolve(inventory, **kwargs):
    (resolution,) = resolve_cohorts(inventory, kwargs.pop("dynamic", ("C1",)), **kwargs)
    return resolution


def slots_of(resolution, family_id):
    return {m.slot for m in resolution.family(family_id).members}


#: The resolved C1 table for MIRROR (family, slot, member, role, gates,
#: deselected, nodes/tier_b, selectors) -- the shape the report states.
MIRROR_TABLE = (
    ("ec_ui.behavior", "ec_ui.behavior.oracle", "node_test:" + SUITES["behavior"], "oracle", "T1+T2+T3", "-", "1/0b", SUITES["behavior"]),
    ("ec_ui.behavior", ROUTER_SLOT, "pytest:" + ROUTER, "wiring", "T3", "tier_b", "2/2b", ROUTER),
    ("ec_ui.behavior", LEDGER_SLOT, "pytest:" + LEDGER, "wiring", "T1+T2+T3", "-", "2/0b", LEDGER),
    ("ec_ui.completion", "ec_ui.completion.oracle", "node_test:" + SUITES["completion"], "oracle", "T1+T2+T3", "-", "1/0b", SUITES["completion"]),
    ("ec_ui.completion", LEDGER_SLOT, "pytest:" + LEDGER, "wiring", "T1+T2+T3", "-", "2/0b", LEDGER),
    ("ec_ui.pending", "ec_ui.pending.oracle", "node_test:" + SUITES["pending"], "oracle", "T1+T2+T3", "-", "1/0b", SUITES["pending"]),
    ("ec_ui.pending", LEDGER_SLOT, "pytest:" + LEDGER, "wiring", "T1+T2+T3", "-", "2/0b", LEDGER),
    ("ec_ui.runtime", "ec_ui.runtime.oracle", "node_test:" + SUITES["runtime"], "oracle", "T1+T2+T3", "-", "1/0b", SUITES["runtime"]),
    ("ec_ui.runtime", ROUTER_SLOT, "pytest:" + ROUTER, "wiring", "T3", "tier_b", "2/2b", ROUTER),
    ("ec_ui.runtime", LEDGER_SLOT, "pytest:" + LEDGER, "wiring", "T1+T2+T3", "-", "2/0b", LEDGER),
)


class TestPolicy:
    def test_c1_policy_is_the_ruled_slot_set(self):
        # WO-2-C R3: no slot carries a gate; gates follow the tagged nodes' tier.
        assert proof_slots.ProofSlot._fields == ("id", "cohort", "families", "role", "provider", "world",
                                                 "allowed_roots", "kind", "derivation", "replaces", "ruling")
        assert all((s.kind, s.derivation, s.replaces, s.ruling) == ("tag", MemberDerivation.INDEPENDENT, (), False)
                   for s in proof_slots.C1_SLOTS)
        table = {s.id: s[2:7] for s in proof_slots.C1_SLOTS}
        assert table == {
            **{f"ec_ui.{k}.oracle": ((f"ec_ui.{k}",), MemberRole.ORACLE, "node_test", "node", (UI_ROOT,))
               for k in ("behavior", "completion", "pending", "runtime")},
            LEDGER_SLOT: (("ec_ui.behavior", "ec_ui.completion", "ec_ui.pending", "ec_ui.runtime"),
                          MemberRole.WIRING, "pytest", "root", ("Gepetto/EC/ui/tests",)),
            ROUTER_SLOT: (("ec_ui.behavior", "ec_ui.runtime"), MemberRole.WIRING, "pytest", "root",
                          ("Gepetto/EC/router/tests",)),
        }

    def test_modes_are_export_owned_and_c1_is_dynamic(self):
        # BL-182 AP-4: every table cohort exists; its wave decides its mode (WO-8-B: all five DYNAMIC).
        from gepetto_devinfra.quality.catalog_slots import COHORT_WAVES, DYNAMIC_WAVES
        assert DYNAMIC_WAVES == ("W1", "W2", "W3", "W4", "W5")
        assert dict(proof_slots.COHORT_MODES) == {"C1": proof_slots.CohortMode.DYNAMIC, **{
            c: proof_slots.CohortMode.DYNAMIC if wave in DYNAMIC_WAVES else proof_slots.CohortMode.LEGACY
            for c, (_ap, wave) in COHORT_WAVES.items()}}
        with pytest.raises(TypeError):
            proof_slots.COHORT_MODES["C1"] = proof_slots.CohortMode.LEGACY  # type: ignore[index]

    def test_policy_names_live_families_and_the_owner_residual(self):
        assert (C1.owner, C1.owner_root, C1.residual_family) == (UI_OWNER, UI_ROOT, RESIDUAL_ROOTS[UI_OWNER][0])
        assert {f for f, _t in C1.triggers} <= set(PRODUCT_FAMILY_IDS)
        assert consumer_nodes._slot_ids(s.id for s in proof_slots.SLOTS) == {s.id for s in proof_slots.SLOTS}
        # Node slots may only be tagged where the inventory reads Node headers.
        assert all(r + "/" in consumer_nodes.NODE_TEST_ROOTS for s in proof_slots.SLOTS
                   if s.provider == "node_test" for r in s.allowed_roots)

    def test_triggers_are_the_prefix_plus_caddyfile_never_a_file_pin(self):
        triggers = dict(C1.triggers)
        assert triggers == {**{f: ("Gepetto/EC/ui/**",) for f in ("ec_ui.behavior", "ec_ui.completion", "ec_ui.pending", "ec_ui.residual_tests")},
                            "ec_ui.runtime": (CADDYFILE, "Gepetto/EC/ui/**")}
        for path in ("Gepetto/EC/ui/css/new.css", "Gepetto/EC/ui/js/new/thing.js", "Gepetto/EC/ui/tests/test_new.py"):
            assert {f for f, ts in triggers.items() if any(trigger_matches(t, path) for t in ts)} == set(triggers)
        assert {f for f, ts in triggers.items() if any(trigger_matches(t, CADDYFILE) for t in ts)} == {"ec_ui.runtime"}

    @pytest.mark.parametrize(("change", "detail"), (
        (lambda s: [*s, s[0]], "duplicate slot"),
        (lambda s: [s[0]._replace(world="root"), *s[1:]], S0),
        (lambda s: [s[0]._replace(provider="pytest"), *s[1:]], S0),
        (lambda s: [s[0]._replace(allowed_roots=("Gepetto/EC/router",)), *s[1:]], S0),
        (lambda s: [s[0]._replace(families=("ec_ui.residual_tests",)), *s[1:]], S0),
        (lambda s: [s[0]._replace(families=("m2.routing",)), *s[1:]], S0),
        (lambda s: [s[0]._replace(cohort="C9"), *s[1:]], S0),
        (lambda s: [s[0]._replace(id="Bad Slot"), *s[1:]], "Bad Slot"),
    ), ids=("duplicate", "node-slot-root-world", "node-slot-pytest", "node-slot-outside-node-roots",
            "slot-on-residual", "family-outside-cohort", "unknown-cohort", "malformed-id"))
    def test_a_malformed_policy_refuses_before_use(self, change, detail):
        with pytest.raises(ContractError, match="SLOT_POLICY_INVALID: " + detail):
            resolve(mirror(), slots=change(list(proof_slots.SLOTS)))


class TestResolution:
    def test_mirror_resolves_to_the_c1_table(self):
        resolution = resolve(mirror())
        assert resolution_rows(resolution) == MIRROR_TABLE
        assert resolution.not_required_t1_t2 == (DeferredSlot(ROUTER_SLOT, ("ec_ui.behavior", "ec_ui.runtime"), DEFER_ALL_TIER_B),)
        assert resolution.family("ec_ui.residual_tests").members == ()
        assert resolution.residual_empty_proven and (resolution.owner, resolution.owner_root) == (UI_OWNER, UI_ROOT)
        assert resolution.source == "f" * 64

    def test_every_member_and_trigger_projects_to_a_repository_selector(self):
        resolution = resolve(mirror(python=[py("Gepetto/EC/ui/tests/test_extra.py::test_x")],
                                    node=[NodeTestFile(PANELS + "new.test.js", ())]))
        for family in resolution.families:
            for member in family.members:
                selector = member.repository_selector()
                assert (selector.family_id, selector.kind, selector.world) == (family.family_id, "member", "product-candidate")
                assert selector.product_selectors == member.product_selectors
            assert [t.logical for t in family.trigger_selectors()] == list(family.triggers)

    def test_gate_views_keep_t3_only_slots_out_of_t1_and_t2(self):
        runtime = resolve(mirror()).family("ec_ui.runtime")
        assert {m.slot for m in runtime.members_at(GateLevel.T1)} == {"ec_ui.runtime.oracle", LEDGER_SLOT}
        assert {m.slot for m in runtime.members_at(GateLevel.T2)} == {"ec_ui.runtime.oracle", LEDGER_SLOT}
        assert {m.slot for m in runtime.members_at(GateLevel.T3)} == {"ec_ui.runtime.oracle", LEDGER_SLOT, ROUTER_SLOT}

    def test_output_is_independent_of_inventory_order(self):
        forward = mirror(python=[py("Gepetto/EC/ui/tests/test_b.py::test_b"), py("Gepetto/EC/ui/tests/test_a.py::test_a")])
        backward = forward._replace(python=forward.python[::-1], node=forward.node[::-1])
        assert resolve(forward) == resolve(backward)

    def test_untagged_nodes_outside_the_owner_root_are_left_alone(self):
        selected = {s for f in resolve(mirror()).families for m in f.members for s in m.product_selectors}
        assert not any(s.startswith(("Gepetto/M2/", "Gepetto/E3/assessment/")) for s in selected)


MOVED_LEDGER = "Gepetto/EC/ui/tests/consumers/test_reader_ledger.py"
MOVED_SUITE = "Gepetto/EC/ui/js/views/ui-behavior.test.js"


class TestTheCandidateDecides:
    def test_moving_a_tagged_test_keeps_its_slot(self):
        inventory = mirror(python=[py(MOVED_LEDGER + "::test_every_reader_is_declared", LEDGER_SLOT)],
                           node=[NodeTestFile(MOVED_SUITE, ("ec_ui.behavior.oracle",))],
                           drop={LEDGER + "::test_every_reader_is_declared", LEDGER + "::test_ledger_names_existing_files",
                                 SUITES["behavior"]})
        resolution = resolve(inventory)
        for family in ("ec_ui.behavior", "ec_ui.completion", "ec_ui.pending", "ec_ui.runtime"):
            ledger = next(m for m in resolution.family(family).members if m.slot == LEDGER_SLOT)
            assert (ledger.physical, ledger.product_selectors) == (MOVED_LEDGER, (MOVED_LEDGER,))
        assert slots_of(resolution, "ec_ui.behavior") == slots_of(resolve(mirror()), "ec_ui.behavior")
        oracle = next(m for m in resolution.family("ec_ui.behavior").members if m.slot == "ec_ui.behavior.oracle")
        assert oracle.product_selectors == (MOVED_SUITE,)

    def test_new_untagged_pytest_and_node_tests_land_in_the_residual(self):
        new_py, new_js = "Gepetto/EC/ui/tests/test_new_contract.py", PANELS + "new-panel.test.js"
        resolution = resolve(mirror(python=[py(new_py + "::test_a"), py(new_py + "::test_b", tier_b=True)],
                                    node=[NodeTestFile(new_js, ())]))
        residual = {m.provider: m for m in resolution.family("ec_ui.residual_tests").members}
        assert set(residual) == {"pytest", "node_test"}
        assert (residual["pytest"].member_id, residual["pytest"].product_selectors, residual["pytest"].tier_b_nodes) == (
            "pytest:" + UI_ROOT, (new_py,), 1)
        assert (residual["node_test"].member_id, residual["node_test"].product_selectors) == ("node_test:" + UI_ROOT, (new_js,))
        assert all(m.role is MemberRole.ORACLE and m.slot is None for m in residual.values())
        # Nothing new joins a slot member: the tag is the only way in.
        assert tuple(r for r in resolution_rows(resolution) if r[0] != "ec_ui.residual_tests") == MIRROR_TABLE

    def test_a_partly_tagged_file_selects_node_ids_and_leaves_the_rest_residual(self):
        untagged = LEDGER + "::test_ledger_names_existing_files"
        resolution = resolve(mirror(python=[py(untagged)], drop={untagged}))
        ledger = next(m for m in resolution.family("ec_ui.pending").members if m.slot == LEDGER_SLOT)
        assert ledger.product_selectors == (LEDGER + "::test_every_reader_is_declared",)
        (residual,) = resolution.family("ec_ui.residual_tests").members
        assert residual.product_selectors == (untagged,)

    def test_a_wholly_tier_b_slot_is_t3_only_and_reported_not_refused(self):
        ids = (LEDGER + "::test_every_reader_is_declared", LEDGER + "::test_ledger_names_existing_files")
        resolution = resolve(mirror(python=[py(i, LEDGER_SLOT, tier_b=True) for i in ids], drop=set(ids)))
        assert DeferredSlot(LEDGER_SLOT, proof_slots.UI_FAMILIES, DEFER_ALL_TIER_B) in resolution.not_required_t1_t2
        for family in proof_slots.UI_FAMILIES:
            ledger = next(m for m in resolution.family(family).members if m.slot == LEDGER_SLOT)
            assert (ledger.gates, ledger.deselected_markers, ledger.tier_b_nodes) == ((GateLevel.T3,), ("tier_b",), 2)
            assert LEDGER_SLOT not in {m.slot for m in resolution.family(family).members_at(GateLevel.T1)}

    def test_a_mixed_tier_slot_is_required_at_every_gate(self):
        tier_b = LEDGER + "::test_ledger_names_existing_files"
        resolution = resolve(mirror(python=[py(tier_b, LEDGER_SLOT, tier_b=True)], drop={tier_b}))
        ledger = next(m for m in resolution.family("ec_ui.completion").members if m.slot == LEDGER_SLOT)
        assert (ledger.gates, ledger.deselected_markers, ledger.nodes, ledger.tier_b_nodes) == (
            (GateLevel.T1, GateLevel.T2, GateLevel.T3), (), 2, 1)
        assert LEDGER_SLOT not in {d.slot for d in resolution.not_required_t1_t2}

    def test_the_router_slot_gains_t1_t2_once_it_has_a_runnable_node(self):
        # R3: no policy gate. One non-tier_b router node makes it required everywhere.
        tier_a = ROUTER + "::TestLaunch::test_ui_bytes_served"
        resolution = resolve(mirror(python=[py(tier_a, ROUTER_SLOT)], drop={tier_a}))
        router = next(m for m in resolution.family("ec_ui.runtime").members if m.slot == ROUTER_SLOT)
        assert (router.gates, router.deselected_markers, router.tier_b_nodes) == (
            (GateLevel.T1, GateLevel.T2, GateLevel.T3), (), 1)
        assert resolution.not_required_t1_t2 == ()

    def test_any_untagged_node_under_the_root_withdraws_the_empty_proof(self):
        assert resolve(mirror()).residual_empty_proven
        assert not resolve(mirror(python=[py("Gepetto/EC/ui/tests/test_x.py::test_x")])).residual_empty_proven
        assert not resolve(mirror(node=[NodeTestFile(PANELS + "x.test.js", ())])).residual_empty_proven
        # Outside the owner root an untagged node proves nothing either way.
        assert resolve(mirror(python=[py("Gepetto/EC/router/tests/test_x.py::test_x")])).residual_empty_proven


TWIN = ProofSlot("ec_ui.ledger_twin.wiring", "C1", ("ec_ui.pending",), MemberRole.WIRING, "pytest", "root",
                 ("Gepetto/EC/ui/tests",))
FIRST = LEDGER + "::test_every_reader_is_declared"
LEDGER_BOTH = (FIRST, LEDGER + "::test_ledger_names_existing_files")


#: (id, inventory, resolve kwargs, refusal). One failure mechanism per row.
REFUSALS = (
    ("unknown-slot", mirror(python=[py("Gepetto/EC/ui/tests/test_x.py::test_x", "ec_ui.unknown.oracle")]), {},
     "SLOT_UNKNOWN: Gepetto/EC/ui/tests/test_x.py::test_x 'ec_ui.unknown.oracle'"),
    ("unknown-node-slot", mirror(node=[NodeTestFile(PANELS + "x.test.js", ("ec_ui.unknown.oracle",))]), {},
     "SLOT_UNKNOWN: " + PANELS + "x.test.js"),
    ("dynamic-cohort-unknown", mirror(), {"dynamic": ("C1", "C9")}, "SLOT_COHORT_UNKNOWN: C9"),
    ("pytest-tag-on-node-slot", mirror(python=[py("Gepetto/EC/ui/tests/test_x.py::test_x", "ec_ui.behavior.oracle")]), {},
     "SLOT_PROVIDER_MISMATCH: .*'ec_ui.behavior.oracle' is a node_test slot"),
    ("node-header-on-pytest-slot", mirror(node=[NodeTestFile(PANELS + "x.test.js", (LEDGER_SLOT,))]), {},
     "SLOT_PROVIDER_MISMATCH: .*'ec_ui.ledger.wiring' is a pytest slot"),
    ("pytest-tag-in-other-world", mirror(python=[py("Gepetto/E3/assessment/tests/test_y.py::test_y", LEDGER_SLOT, world="assessment")]), {},
     "SLOT_OUTSIDE_WORLD: .* collected in assessment, slot world root"),
    ("pytest-tag-outside-roots", mirror(python=[py("Gepetto/EC/ui/js/test_x.py::test_x", LEDGER_SLOT)]), {},
     "SLOT_OUTSIDE_ROOT: Gepetto/EC/ui/js/test_x.py::test_x 'ec_ui.ledger.wiring'"),
    ("router-tag-inside-ui", mirror(python=[py(LEDGER + "::test_router", ROUTER_SLOT)]), {},
     "SLOT_OUTSIDE_ROOT: .*::test_router 'ec_ui.router_launch.wiring'"),
    ("node-tag-outside-roots", mirror(node=[NodeTestFile("Gepetto/EC/other/x.test.js", ("ec_ui.pending.oracle",))]), {},
     "SLOT_OUTSIDE_ROOT: Gepetto/EC/other/x.test.js"),
    ("slot-without-node", mirror(drop={ROUTER + "::TestLaunch::test_ui_bytes_served", ROUTER + "::TestLaunch::test_cache_revalidates"}),
     {}, "SLOT_EMPTY: ec_ui.router_launch.wiring -- .*must contain the Product commit that tags them"),
    ("node-slot-without-file", mirror(drop={SUITES["pending"]}), {}, "SLOT_EMPTY: ec_ui.pending.oracle -- "),
    ("two-slots-one-member", mirror(python=[py(i, LEDGER_SLOT, TWIN.id) for i in LEDGER_BOTH], drop=set(LEDGER_BOTH)),
     {"slots": (*proof_slots.SLOTS, TWIN)}, "SLOT_MEMBER_COLLISION: ec_ui.pending"),
)


@pytest.mark.parametrize(("inventory", "kwargs", "refusal"), [r[1:] for r in REFUSALS], ids=[r[0] for r in REFUSALS])
def test_refusals_are_named_and_fail_closed(inventory, kwargs, refusal):
    kwargs = dict(kwargs)
    with pytest.raises(ContractError, match=refusal):
        resolve_cohorts(inventory, kwargs.pop("dynamic", ("C1",)), **kwargs)


def test_the_tag_check_runs_before_any_resolution():
    # An unknown tag refuses even where an empty slot would also refuse.
    inventory = mirror(python=[py("Gepetto/EC/ui/tests/test_x.py::test_x", "ec_ui.unknown.oracle")], drop={SUITES["pending"]})
    with pytest.raises(ContractError, match="SLOT_UNKNOWN"):
        resolve(inventory)


# --- BL-182 AP-4: the generic mechanism ------------------------------------------

def test_a_tag_of_a_legacy_cohorts_slot_is_inert():
    # R4: legal while its cohort is LEGACY, and no effect; the resolution is unchanged.
    legacy_slot = next(s for s in proof_slots.SLOTS if s.cohort != "C1" and s.kind == "tag")
    tagged = mirror(python=[py("Gepetto/EC/file_service/tests/test_x.py::test_x", legacy_slot.id)])
    assert resolve(tagged)._replace(source="") == resolve(mirror())._replace(source="")
    with pytest.raises(ContractError, match="SLOT_UNKNOWN"):
        resolve(mirror(python=[py("Gepetto/EC/file_service/tests/test_x.py::test_x", "s1.nowhere.oracle")]))


GENERIC = CohortPolicy("G1", "", "", "", ())
TAGGED = ProofSlot("g.family.oracle", "G1", ("g.family",), MemberRole.ORACLE, "pytest", "root", ("Gepetto/G",),
                   replaces=("pytest:Gepetto/G/tests/test_old.py",))
ROOTED = ProofSlot("g.family.wiring", "G1", ("g.family",), MemberRole.WIRING, "pytest", "root", ("Gepetto/G/tests",),
                   kind="root", replaces=("pytest:Gepetto/G/tests",))
G_NODES = [py("Gepetto/G/tests/test_a.py::test_a", TAGGED.id), py("Gepetto/G/tests/test_a.py::test_b"),
           py("Gepetto/G/tests/test_c.py::TestC::test_c", tier_b=True)]


def resolve_generic(inventory, **kwargs):
    kwargs.setdefault("cohorts", (*proof_slots.COHORTS, GENERIC))
    kwargs.setdefault("slots", (*proof_slots.SLOTS, TAGGED, ROOTED))
    return {r.cohort: r for r in resolve_cohorts(inventory, ("C1", "G1"), **kwargs)}["G1"]


def test_a_generic_cohort_resolves_tag_and_root_slots_from_policy_alone():
    resolution = resolve_generic(mirror(python=G_NODES))
    (family,) = resolution.families
    members = {m.slot: (m.member_id, m.product_selectors, m.gates) for m in family.members}
    assert members[TAGGED.id] == ("pytest:Gepetto/G/tests/test_a.py::test_a", ("Gepetto/G/tests/test_a.py::test_a",),
                                  (GateLevel.T1, GateLevel.T2, GateLevel.T3))
    # A root slot reads every node under its root, untagged, as one directory selector.
    assert members[ROOTED.id] == ("pytest:Gepetto/G/tests", ("Gepetto/G/tests",), (GateLevel.T1, GateLevel.T2, GateLevel.T3))
    assert resolution.replaced == (("g.family", "pytest:Gepetto/G/tests"), ("g.family", "pytest:Gepetto/G/tests/test_old.py"))
    assert (resolution.owner_root, resolution.residual_family, resolution.residual_empty_proven) == ("", "", False)
    assert resolution.slot_roots == ("Gepetto/G/tests",)


def test_one_slot_over_several_carriers_keeps_each_carriers_gate():
    # A slot is one obligation; a wholly tier_b carrier of it stays T3-only
    # beside its runnable carriers, and members under one prefix stay apart.
    second = ProofSlot("g.family.non_vacuity", "G1", ("g.family",), MemberRole.NON_VACUITY, "pytest", "root",
                       ("Gepetto/G",), replaces=("pytest:Gepetto/G/tests/test_e.py",))
    nodes = [py("Gepetto/G/tests/test_a.py::test_a", TAGGED.id), py("Gepetto/G/tests/test_b.py::test_b", TAGGED.id),
             py("Gepetto/G/tests/test_c.py::TestC::test_c", TAGGED.id, tier_b=True),
             py("Gepetto/G/tests/test_d.py::test_d", second.id), py("Gepetto/G/tests/test_e.py::test_e", second.id)]
    (family,) = resolve_generic(mirror(python=nodes), slots=(*proof_slots.SLOTS, TAGGED, second)).families
    members = {m.member_id: (m.slot, m.product_selectors, m.gates, m.deselected_markers) for m in family.members}
    assert members == {
        "pytest:Gepetto/G/tests#g.family.oracle": (TAGGED.id, ("Gepetto/G/tests/test_a.py", "Gepetto/G/tests/test_b.py"),
                                                   (GateLevel.T1, GateLevel.T2, GateLevel.T3), ()),
        "pytest:Gepetto/G/tests/test_c.py": (TAGGED.id, ("Gepetto/G/tests/test_c.py",), (GateLevel.T3,), ("tier_b",)),
        "pytest:Gepetto/G/tests#g.family.non_vacuity": (
            second.id, ("Gepetto/G/tests/test_d.py", "Gepetto/G/tests/test_e.py"), (GateLevel.T1, GateLevel.T2, GateLevel.T3), ())}


@pytest.mark.parametrize(("inventory", "kwargs", "refusal"), (
    (mirror(python=[*G_NODES, py("Gepetto/G/tests/test_d.py::test_d", ROOTED.id)]), {}, "SLOT_NOT_TAGGABLE: .*'g.family.wiring'"),
    (mirror(python=G_NODES), {"slots": (*proof_slots.SLOTS, TAGGED._replace(ruling=True), ROOTED)}, "SLOT_RULING_OPEN: g.family.oracle"),
    (mirror(python=[n for n in G_NODES if not n.nodeid.startswith("Gepetto/G/")]), {}, "SLOT_EMPTY: g.family.oracle, g.family.wiring"),
), ids=("root-slot-tagged", "ruling-open", "slot-and-root-empty"))
def test_generic_refusals(inventory, kwargs, refusal):
    with pytest.raises(ContractError, match=refusal):
        resolve_generic(inventory, **kwargs)


def test_compaction_names_whole_classes_and_parametrized_functions():
    collected = {"f.py": frozenset({"f.py::TestA::test_x", "f.py::TestA::test_y", "f.py::test_p[1]", "f.py::test_p[2]",
                                    "f.py::test_q"})}
    assert proof_slots._compact(["f.py::TestA::test_x", "f.py::TestA::test_y"], collected) == ("f.py::TestA",)
    assert proof_slots._compact(["f.py::test_p[1]", "f.py::test_p[2]"], collected) == ("f.py::test_p",)
    assert proof_slots._compact(["f.py::test_p[1]"], collected) == ("f.py::test_p[1]",)
    assert proof_slots._physical(("f.py::test_p",)) == "f.py::test_p"
    assert proof_slots._physical(("f.py::TestA::test_x", "f.py::TestA::test_y")) == "f.py::TestA"


def test_the_ap4_slot_table_replaces_every_pinned_product_member_once(monkeypatch):
    """Policy-only (R7): the table against the pinned LEGACY catalog, no candidate.

    The pins are what the factories build for a LEGACY cohort, so the table is held
    against the export with every AP-4 cohort LEGACY (C1 DYNAMIC), whatever the
    current modes (BL-182: every cohort DYNAMIC since WO-8-B).
    """
    from types import MappingProxyType

    from gepetto_devinfra.quality.catalog_slots import COHORT_WAVES, SLOT_ROWS
    from tests.catalog_support import offline_catalog
    from tests.quality.test_quality_planner import execution_context
    monkeypatch.setattr(proof_slots, "COHORT_MODES", MappingProxyType(
        {"C1": proof_slots.CohortMode.DYNAMIC, **{c: proof_slots.CohortMode.LEGACY for c in COHORT_WAVES}}))
    catalog = offline_catalog(execution_context())
    assert [r.cohort for r in catalog.cohorts] == ["C1"]
    assert len(COHORT_WAVES) == 18 and len(SLOT_ROWS) == len({row[0] for row in SLOT_ROWS})
    assert sorted(ap for ap, _wave in COHORT_WAVES.values()) == [f"4.{n:02d}" for n in range(1, 19)]
    table = [s for s in proof_slots.SLOTS if s.cohort != "C1"]
    replaced = [(s.families[0], m) for s in table for m in s.replaces]
    assert len(replaced) == len(set(replaced))
    # A sub-slot for another owner or world is named after that owner's root or world.
    owner_names = {p.rstrip("/").rsplit("/", 1)[-1].lower() for b in catalog.owner_boundaries
                   for p in b.path_prefixes} | {"assessment"}
    for slot in table:
        (family_id,) = slot.families
        # Granularity: one obligation per Family and role, optionally named;
        # the name is never a file, class or function, never a digest.
        head, _, name = slot.id.removeprefix(f"{family_id}.{slot.role.value}").partition(".")
        assert head == "" and re.fullmatch(r"([a-z][a-z0-9_]*)?", name), slot.id
        assert not name.startswith("test") and not re.search(r"_[0-9a-f]{6}$", name), slot.id
        assert slot.cohort in COHORT_WAVES and slot.replaces
        for member_id in slot.replaces:
            member = next(m for m in catalog.family(family_id).members if m.id == member_id)
            assert (member.role, member.derivation, member.provider) == (slot.role, slot.derivation, slot.provider)
            selectors = catalog.declaration(family_id, "member", member_id).product_selectors
            assert all(any(s == r or s.startswith(r + "/") for r in slot.allowed_roots) for s in selectors)
            for selector in selectors:
                file, _, node = selector.partition("::")
                stem = file.rsplit("/", 1)[-1].removesuffix(".py")
                carriers = {stem, stem.removeprefix("test_"), *(
                    re.sub(r"(?<!^)(?=[A-Z])", "_", part).lower().removeprefix("test_") for part in node.split("::") if part)}
                assert name in owner_names or name not in carriers, slot.id
        if slot.kind == "root":
            (member_id,) = slot.replaces
            assert catalog.declaration(family_id, "member", member_id).product_selectors == slot.allowed_roots
    c1 = {f for s in proof_slots.C1_SLOTS for f in s.families} | {proof_slots.UI_RESIDUAL}
    pinned = {(f.id, m.id) for f in catalog.families if f.id not in c1 for m in f.members
              if catalog.declaration(f.id, "member", m.id).world == "product-candidate"
              and catalog.declaration(f.id, "member", m.id).product_selectors}
    assert set(replaced) == pinned
    # PL R6 (WO-8-B): the two comms-harness slots were ruled "tag"; no ruling is open.
    assert not [s.id for s in table if s.ruling]
