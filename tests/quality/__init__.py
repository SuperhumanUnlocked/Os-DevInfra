"""Tests for E³ development quality contracts and planning."""

from __future__ import annotations

from tests.product_reference import reference

from typing import Any

#: Every semantic owner the catalog declares. Pinned here and asserted from four
#: modules (`test_s1_catalog`, `test_m2_catalog`, `test_cross_domain_catalog`,
#: `test_devinfra_catalog`), because a new owner is a change every one of them
#: has an interest in and none of them owns. It was the same eleven-name set
#: literal copied into all four until BL-138 AP-X-4: four edits for one fact, and
#: four chances for three of them to agree while the fourth quietly did not.
CATALOG_OWNERS: frozenset[str] = frozenset({
    "S1", "M2", "E3", "EC.Bootstrap", "EC.Registry", "EC.Router",
    "Gepetto.Config", "EC.WorkerBee", "EC.DeviceAgents", "MK", "EC.Contracts",
    "EC.MainHostLifecycle",
    # BL-050 AP-3 WO-3-B2. `EC.Profiles` registers on the same footing as the
    # other capabilities -- prefix trigger, module-root ORACLE, two-directional
    # partition measured in `test_capability_catalog.py` -- and earns
    # `complete=True` with it. Before this the package was unmapped, so every
    # WO that touched it planned T2 GLOBAL on UNMAPPED_CHANGED_PATH alone.
    "EC.Profiles", "EC.UI",
    # Complete owners whose folder is owned whole by a residual Family.
    "E3.DevTools", "E3.CommsHarness",
})

#: `owner -> (blocking Family count, complete)` for the three architectural
#: boundaries every catalog suite cross-checks.
#:
#: THE INVARIANT IS THE SECOND HALF. A boundary may grow -- it does, constantly,
#: and a test that forbade growth would be edited into meaninglessness. What it
#: may not do is quietly start claiming a completeness it has not earned, because
#: `complete=True` is a promise the planner acts on: it turns a GLOBAL fallback
#: into owner containment. So the pair is asserted together, and the count is
#: here only to make the pair specific.
#:
#: M2 is the case that proves the guard was worth writing. It stood at
#: `(33, False)` and the promotion to `(34, True)` was taken openly at BL-138
#: AP-3d (PL ruling E4) with a measured two-directional partition --
#: `test_m2_catalog.py::TestM2CompletenessPartition` -- and `m2.package_surface`
#: closing its mapped half. This pin is what would have caught it being taken
#: any other way.
OWNER_BOUNDARY_SHAPE: dict[str, tuple[int, bool]] = {
    # BL-147 AP-2: `(18, False)` -> `(18, True)`, taken the same open way M2's
    # was -- PL ruling 2026-09-23 on a measured two-directional partition over
    # blocking AND peer Families (`test_s1_catalog.py::TestS1Completeness
    # Partition`). The count stays 18: `cross.capability_manifest` merged into
    # `shared.tool_catalog_contract`, `s1.package_surface` joined.
    # 18 -> 19 at BL-165 AP-3 WO-3-C: `s1.file_action_executor` joined (PL
    # ruling, membership only); `complete` untouched.
    "S1": (19, True),
    # 34 -> 35 at BL-165 AP-3 WO-3-D1: `m2.capability_gate`; `complete`
    # untouched.
    "M2": (35, True),
    # 27 -> 28 at BL-161 AP-1b for `dev.dev_binary_channel`. Growth of the
    # blocking set is the expected direction; `complete` is the half that may
    # not move, and it has not. 28 -> 27 at BL-147 AP-2: `dev.child_sequencing`
    # merged into `dev.shell_python_identity`. 27 -> 39 at BL-147 AP-3: the drill
    # surface split into eight Families and the engine surface into five
    # (+11), `cross.world_lock_parity` joined (+1); `complete` untouched.
    # 40 -> 41 at BL-162 AP-3: `dev.release_tooling` (tools/release/**) joined
    # the blocking set; `complete` untouched. 41 -> 42 at BL-168 F168-21:
    # `config.direct_env_registration` (the ENV scan on every `.py`) joined;
    # `complete` untouched.
    # 58 -> 47: the eleven complete-owner guard Families retired (bootstrap,
    # nine capabilities, hooks); their ownership is the engine's now. 47 -> 46:
    # `dev.ownership_ratchet` retired into the T3 inventory rules. 46 -> 43 at
    # BL-163 AP-4: the `s1`, `reporting` and `persistence` guards retired into
    # the E4 receipt rule (declaration honesty); `complete` untouched.
    "E3": (43, False),
}


def assert_catalog_owners(catalog: Any) -> None:
    """The catalog declares exactly the owners `CATALOG_OWNERS` names."""
    assert {family.owner for family in catalog.families} == set(CATALOG_OWNERS)


def assert_boundary_shape(catalog: Any, owner: str) -> None:
    """One owner boundary's `(blocking count, complete)` against the pin."""
    boundary = catalog.boundary(owner)
    assert boundary is not None, owner
    assert (len(boundary.blocking_family_ids), boundary.complete) == (
        OWNER_BOUNDARY_SHAPE[owner]
    ), owner


def owner_family_ids(catalog: Any, owner: str) -> tuple[str, ...]:
    """Every Family this owner blocks on, in the order a boundary stores them.

    A residual Family is owned but never blocked on: the planner sweeps it by
    owner (`catalog.residual_family_ids`).
    """
    from gepetto_devinfra.quality.repository_policy import RESIDUAL_FAMILY_SUFFIX
    return tuple(sorted(
        family.id for family in catalog.families
        if family.owner == owner and not family.id.endswith(RESIDUAL_FAMILY_SUFFIX)
    ))


def owner_sweep_family_ids(catalog: Any, owner: str) -> tuple[str, ...]:
    """What an owner sweep selects: blocking, peer and residual Families."""
    from gepetto_devinfra.quality.catalog import residual_family_ids
    boundary = catalog.boundary(owner)
    return tuple(sorted({
        *boundary.blocking_family_ids, *boundary.peer_family_ids,
        *residual_family_ids(catalog, owner),
    }))


def marker_exempt_members(catalog: Any) -> set[tuple[str, str]]:
    """Required members no substituting development Full-pytest run may absorb.

    D24. These are the members that declare a marker such a run deselects. They
    are the exact set the planner must keep out of substitution, so every proof
    about a GLOBAL plan's shape can be stated against the catalog rather than
    against a hardcoded list that would rot the moment a marker moves.
    """
    return {
        (family.id, member.id)
        for family in catalog.families
        for member in family.members
        if member.required and member.deselected_markers
    }


def bound_marker_exempt_members(catalog: Any, plan: Any) -> set[tuple[str, str]]:
    """The marker-exempt members this plan actually claims.

    D26. Provenance narrows the D24 set to the Families a changed path pointed at
    (or that the conservative sweep forced). Everything else is unclaimed: not
    executed, not attested, and absent from the plan entirely.
    """
    return {
        (family_id, member.id)
        for family_id in plan.family_ids
        if plan.triggered(family_id)
        for member in catalog.family(family_id).members
        if member.required and member.deselected_markers
    }


def assert_global_substitution_shape(catalog: Any, plan: Any) -> None:
    """A GLOBAL plan substitutes everything it may, executes what it may not, and
    claims nothing it does neither.

    One Full-pytest batch stands in for every absorbable pytest member; the
    elevated provider keeps its own context; and the ordinary pytest batch, if
    there is one, carries precisely the marker-exempt members of TRIGGERED
    Families -- no more (nothing escaped substitution that should have been
    absorbed) and no fewer (nothing claimed was folded into a run that would have
    dropped it). When nothing was triggered there is no such batch at all.
    """
    from gepetto_devinfra.quality.repository_policy import product_catalog, PRODUCT
    from gepetto_devinfra.quality.contracts import member_is_bound
    view=product_catalog(catalog)
    expected={(f.id,m.id): ('full_pytest' if m.provider=='pytest' and not m.deselected_markers and catalog.declaration(f.id,'member',m.id).world==PRODUCT else m.provider)
              for f in view.families for m in f.members if member_is_bound(m,family_triggered=plan.triggered(f.id))}
    observed={}
    groups=set()
    for batch in plan.batches:
        worlds={catalog.declaration(ref.family_id,'member',ref.member_id).world for ref in batch.members}
        assert len(worlds)==1
        key=batch.provider,next(iter(worlds))
        assert key not in groups
        groups.add(key)
        for ref in batch.members:
            assert (ref.family_id,ref.member_id) not in observed
            observed[ref.family_id,ref.member_id]=batch.provider
    assert observed==expected



#: BL-147 AP-4 WO-4-C (PL R3). Selected, supplementally, by every `.py` change.
CONSUMER_MAP_PARITY = "dev.consumer_map_parity"
#: BL-168 F168-21. The ENV-registration scan, selected the same way.
DIRECT_ENV_REGISTRATION = "config.direct_env_registration"
#: Every Family a `**/*.py` trigger adds to a plan for any Python path.
#: The product hygiene oracles: the import-boundary baseline on every `.py`.
REPOSITORY_HYGIENE = "e3_devtools.repository_hygiene"
PYTHON_CHANGE_FAMILIES = frozenset({CONSUMER_MAP_PARITY, DIRECT_ENV_REGISTRATION, "dev.quality_catalog", REPOSITORY_HYGIENE})


def consumer_additions(catalog: Any, *paths: str) -> set[str]:
    """What PL R1/R3 add to a plan on top of the Families a surface declares.

    The consumer closure of each path (its world reach alone when the closure
    has a hole) and, for any Python path, the `**/*.py` Families (consumer-map
    parity and the ENV-registration scan). Pins
    that were exact before WO-4-C stay exact by naming this set, rather than
    loosening to a subset.
    """
    from gepetto_devinfra.quality.planner import committed_consumer_map, consumer_closure

    from gepetto_devinfra.quality.repository_policy import product_catalog
    catalog=product_catalog(catalog)
    consumers = committed_consumer_map(reference().root)
    added: set[str] = set()
    for path in paths:
        closure = consumer_closure(catalog, consumers, path)
        added |= closure.families if closure.hole is None else closure.reach
        if path.endswith(".py"):
            added |= PYTHON_CHANGE_FAMILIES
        added |= {family.id for family in catalog.families if getattr(family,"supplemental_guard",False) and any(__import__("gepetto_devinfra.quality.contracts",fromlist=["trigger_matches"]).trigger_matches(trigger,path) for trigger in family.triggers)}
    return added


def planned_with_additions(catalog: Any, expected: Any, *paths: str) -> tuple[str, ...]:
    """`expected` Families plus `consumer_additions`, in plan order."""
    from gepetto_devinfra.quality.repository_policy import product_catalog
    eligible={f.id for f in product_catalog(catalog).families}
    return tuple(sorted((set(expected)&eligible) | consumer_additions(catalog, *paths)))


def guard_additions(catalog,path):
    from gepetto_devinfra.quality.repository_policy import product_catalog
    from gepetto_devinfra.quality.contracts import trigger_matches
    return {f.id for f in product_catalog(catalog).families if getattr(f,'supplemental_guard',False) and any(trigger_matches(t,path) for t in f.triggers)}
