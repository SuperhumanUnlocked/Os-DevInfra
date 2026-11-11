"""BL-147 AP-4 R2: reason precedence is a declared table, applied in the planner.

Two things are proved separately, as ruled. `TestEffectiveOrderIsTheTable`: on a
surface several reasons match, the primary is the table's highest and the rest
are secondaries -- over every pair of codes, over the real contested surfaces
of the live catalog, and with the table reversed, so the data and not the order
of the planner's `if`s is what decides. `TestEveryCodeKeepsItsShape`: each code,
as the primary reason, still produces the plan shape it always did.
"""

from __future__ import annotations
from gepetto_devinfra.quality.repository_policy import product_catalog
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import hashlib
import itertools

import pytest

from gepetto_devinfra.quality import (
    ChangeKind,
    ContractError,
    EvidenceCatalog,
    EvidenceFamily,
    EvidencePlan,
    GateLevel,
    PlanReason,
    ReasonCode,
    plan_development,
)
from gepetto_devinfra.quality import planner
from gepetto_devinfra.quality.integration import IntegrationPolicy, plan_integration
from gepetto_devinfra.quality.planner import (
    REASON_PRECEDENCE,
    SHAPE_CONTAINMENT_OR_GLOBAL,
    SHAPE_GLOBAL,
    SHAPE_OMISSION,
    _rank_table,
    resolve_primary,
)
from tests.quality.test_quality_planner import (
    changeset,
    execution_context,
    snapshot_entry,
)
from tests.catalog_support import offline_catalog

#: The table as delivered, pinned independently -- deriving the expectation
#: from `REASON_PRECEDENCE` itself could not notice it being reordered.
DELIVERED = (
    (ReasonCode.CATALOG_CHANGE, SHAPE_GLOBAL),
    (ReasonCode.SHARED_GLOBAL_SURFACE, SHAPE_GLOBAL),
    (ReasonCode.GLOBAL_TEST_INFRA_CHANGE, SHAPE_GLOBAL),
    (ReasonCode.STRUCTURAL_EXPANSION, SHAPE_GLOBAL),
    (ReasonCode.UNKNOWN_SEMANTIC_OWNER, SHAPE_GLOBAL),
    (ReasonCode.UNMAPPED_CHANGED_PATH, SHAPE_GLOBAL),
    (ReasonCode.INCOMPLETE_EDGE, SHAPE_CONTAINMENT_OR_GLOBAL),
    (ReasonCode.DEVINFRA_ONLY_OMITTED, SHAPE_OMISSION),
)
RANK = {code: rank for rank, (code, _) in enumerate(DELIVERED)}


@pytest.fixture(scope="module")
def catalog() -> EvidenceCatalog:
    return offline_catalog(execution_context())


def plan_of(catalog, path, kind=ChangeKind.MODIFIED):
    return plan_development(changeset(catalog, snapshot_entry(path, kind=kind)), catalog, product_root=reference().root)


def codes_on(plan, path):
    primary = [r.code for r in plan.reasons if r.affected_surface == path]
    secondary = [r.code for r in plan.secondary_reasons if r.affected_surface == path]
    return primary, secondary


def mystery_catalog(catalog, trigger):
    """A Family whose owner has no boundary: the only UNKNOWN_SEMANTIC_OWNER source."""
    raw = catalog.families[0].to_dict() | {
        "id": "mystery.family", "owner": "Mystery", "triggers": [trigger],
        "edge_quality": "INCOMPLETE", "fallback": "OWNER:Mystery",
    }
    return fixture_catalog(
        1, catalog.families + (EvidenceFamily.from_dict(raw),),
        catalog.provider_contexts, catalog.owner_boundaries,
        catalog.irrelevant_surfaces, catalog.machine_consumed_documents,
    )


class TestTheTable:
    def test_the_table_is_the_delivered_one(self):
        assert REASON_PRECEDENCE == DELIVERED

    def test_it_ranks_every_code_exactly_once(self):
        assert sorted(code.value for code, _ in REASON_PRECEDENCE) == sorted(
            code.value for code in ReasonCode
        )

    def test_a_table_missing_a_code_is_refused(self):
        with pytest.raises(ContractError, match="every ReasonCode exactly once"):
            _rank_table(DELIVERED[:-1])

    def test_a_table_naming_a_code_twice_is_refused(self):
        with pytest.raises(ContractError, match="every ReasonCode exactly once"):
            _rank_table(DELIVERED + (DELIVERED[0],))

    def test_a_non_global_code_may_never_outrank_a_global_one(self):
        """The property that makes secondaries shape-free: were INCOMPLETE_EDGE
        able to win over a GLOBAL code, applying only the primary would turn a
        GLOBAL plan into a containment one."""
        swapped = (DELIVERED[6], *DELIVERED[:6], DELIVERED[7])
        with pytest.raises(ContractError, match="non-GLOBAL code above a GLOBAL one"):
            _rank_table(swapped)


class TestEffectiveOrderIsTheTable:
    @pytest.mark.parametrize(("one", "other"), list(itertools.combinations(DELIVERED, 2)))
    def test_every_pair_resolves_to_the_higher_code(self, one, other):
        high, low = one[0], other[0]
        assert resolve_primary((low, high)) == (high, (low,))
        assert resolve_primary((high, low, high)) == (high, (low,))

    def test_all_codes_at_once_resolve_in_table_order(self):
        codes = [code for code, _ in DELIVERED]
        assert resolve_primary(reversed(codes)) == (codes[0], tuple(codes[1:]))

    @pytest.mark.parametrize(("path", "kind", "primary", "secondary"), (
        ("Gepetto/E3/quality/catalog.py", ChangeKind.MODIFIED,
         ReasonCode.CATALOG_CHANGE, [ReasonCode.UNMAPPED_CHANGED_PATH]),
        ("Gepetto/E3/quality/tests/conftest.py", ChangeKind.MODIFIED,
         ReasonCode.SHARED_GLOBAL_SURFACE, [ReasonCode.GLOBAL_TEST_INFRA_CHANGE, ReasonCode.UNMAPPED_CHANGED_PATH]),
        # BL-147 AP-4 WO-4-C: the cross fallback resolves by consumer closure
        # (INCOMPLETE_EDGE), so SHARED_GLOBAL_SURFACE no longer contests these;
        # the structural prefix `EC/contracts/` still sweeps an added file.
        ("Gepetto/EC/contracts/capability_manifest.py", ChangeKind.ADDED,
         ReasonCode.STRUCTURAL_EXPANSION, [ReasonCode.INCOMPLETE_EDGE]),
        (".gitignore", ChangeKind.MODIFIED,
         ReasonCode.GLOBAL_TEST_INFRA_CHANGE, [ReasonCode.UNMAPPED_CHANGED_PATH]),
    ))
    def test_contested_surfaces_of_the_live_catalog(self, catalog, path, kind, primary, secondary):
        """Measured, not constructed: every combination the live catalog produces
        on one surface (AP-4 survey over every tracked path, modified and added)."""
        plan = plan_of(catalog, path, kind)
        assert codes_on(plan, path) == ([primary], secondary)
        assert all(RANK[primary] < RANK[code] for code in secondary)

    def test_unknown_owner_outranks_unmapped_and_loses_to_structural(self, catalog):
        supplemental = mystery_catalog(catalog, "**/mystery_*.py")
        path = "nowhere/mystery_probe.py"
        assert codes_on(plan_of(supplemental, path), path) == (
            [ReasonCode.UNKNOWN_SEMANTIC_OWNER], [ReasonCode.UNMAPPED_CHANGED_PATH],
        )
        bounding = mystery_catalog(catalog, "Gepetto/mystery/**")
        path = "Gepetto/mystery/adapters/probe.py"
        assert codes_on(plan_of(bounding, path, ChangeKind.ADDED), path) == (
            [ReasonCode.STRUCTURAL_EXPANSION], [ReasonCode.UNKNOWN_SEMANTIC_OWNER],
        )

    def test_the_table_decides_not_the_order_of_the_rules(self, catalog, monkeypatch):
        """Reverse the table and the same surface reports the other primary."""
        path = "Gepetto/E3/quality/catalog.py"
        assert codes_on(plan_of(catalog, path), path)[0] == [ReasonCode.CATALOG_CHANGE]
        reversed_rank = {code: -rank for code, rank in RANK.items()}
        monkeypatch.setattr(planner, "_REASON_RANK", reversed_rank)
        assert codes_on(plan_of(catalog, path), path) == (
            [ReasonCode.UNMAPPED_CHANGED_PATH], [ReasonCode.CATALOG_CHANGE],
        )

    def test_one_primary_per_surface_across_the_whole_catalog(self, catalog):
        """AC5 over a changeset touching a surface of every contested kind."""
        paths = (
            "Gepetto/E3/quality/catalog.py", "Gepetto/E3/quality/tests/conftest.py",
            "Gepetto/EC/file_service/identity_resolver.py", ".gitignore",
            "Gepetto/M2/tests/conftest.py", "Gepetto/E3/__init__.py",
        )
        plan = plan_development(
            changeset(catalog, *(snapshot_entry(path) for path in paths)), catalog,
            product_root=reference().root,
        )
        surfaces = [reason.affected_surface for reason in plan.reasons]
        assert sorted(surfaces) == sorted(paths)


def assert_global(catalog, plan):
    assert plan.requested_gate is GateLevel.T2
    assert set(plan.family_ids) == {family.id for family in product_catalog(catalog).families}
    assert sum(batch.provider == "full_pytest" for batch in plan.batches) == 1


def assert_contained(catalog, plan, owner):
    assert plan.requested_gate is GateLevel.T2
    boundary = catalog.boundary(owner)
    assert set(boundary.blocking_family_ids) <= set(plan.family_ids)
    assert set(plan.family_ids) < {family.id for family in product_catalog(catalog).families}
    assert not any(batch.provider == "full_pytest" for batch in plan.batches)


class TestEveryCodeKeepsItsShape:
    """R2's second proof: the table moves which code is REPORTED, never what a
    code DOES. Every code, as the primary, against the shape it always had."""

    def test_no_reason_is_bounded_t1(self, catalog):
        plan = plan_of(catalog, "Gepetto/EC/bootstrap/lock.py")
        assert plan.requested_gate is GateLevel.T1 and plan.reasons == ()
        assert set(plan.family_ids) < {family.id for family in product_catalog(catalog).families}

    @pytest.mark.parametrize(("path", "kind", "code"), (
        ("Gepetto/E3/quality/catalog.py", ChangeKind.MODIFIED, ReasonCode.CATALOG_CHANGE),
        ("Gepetto/E3/quality/planner.py", ChangeKind.MODIFIED, ReasonCode.SHARED_GLOBAL_SURFACE),
        ("pytest.ini", ChangeKind.MODIFIED, ReasonCode.GLOBAL_TEST_INFRA_CHANGE),
        ("Gepetto/new_area/adapters/test_new.py", ChangeKind.ADDED, ReasonCode.STRUCTURAL_EXPANSION),
        # BL-147 AP-4 WO-4-C: the two package markers that stood here are
        # closure-bounded now (every consumer is run); a path nothing owns and
        # nothing consumes keeps each code's GLOBAL.
        ("Gepetto/nowhere/unmapped_probe.txt", ChangeKind.MODIFIED,
         ReasonCode.UNMAPPED_CHANGED_PATH),
        ("tools/scc_production.ignore", ChangeKind.MODIFIED, ReasonCode.INCOMPLETE_EDGE),
    ))
    def test_global_codes_sweep(self, catalog, path, kind, code):
        plan = plan_of(catalog, path, kind)
        assert codes_on(plan, path)[0] == [code]
        assert_global(catalog, plan)

    def test_unknown_semantic_owner_sweeps(self, catalog):
        custom = mystery_catalog(catalog, "Gepetto/mystery.py")
        plan = plan_of(custom, "Gepetto/mystery.py")
        assert codes_on(plan, "Gepetto/mystery.py")[0] == [ReasonCode.UNKNOWN_SEMANTIC_OWNER]
        assert_global(custom, plan)

    def test_incomplete_edge_under_a_complete_owner_contains(self, catalog):
        path = "Gepetto/M2/tests/conftest.py"
        plan = plan_of(catalog, path)
        assert codes_on(plan, path) == ([ReasonCode.INCOMPLETE_EDGE], [])
        assert_contained(catalog, plan, catalog.owner_for_path(path))

    def test_devinfra_only_omitted_narrows_the_policy_batch(self, catalog):
        # The live product view carries no omissible Family since BL-163 AP-4.
        from tests.catalog_fixture import with_projected_hook_drills
        catalog = with_projected_hook_drills(catalog)
        paths = ("Gepetto/EC/bootstrap/lock.py", "Gepetto/EC/bootstrap/tests/test_lock.py")
        plan = plan_integration(
            changeset(catalog, *(snapshot_entry(path) for path in paths)), catalog,
            hashlib.sha256(b"bl147-ap4").hexdigest(),
            policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
        )
        omitted = [r for r in plan.reasons if r.code is ReasonCode.DEVINFRA_ONLY_OMITTED]
        assert omitted
        full = next(batch for batch in plan.batches if batch.provider == "full_pytest")
        from gepetto_devinfra.quality.repository_policy import PRODUCT
        expected={selector for reason in omitted for member in catalog.family(reason.affected_surface).members
                  if catalog.declaration(reason.affected_surface,'member',member.id).world==PRODUCT
                  for selector in catalog.declaration(reason.affected_surface,'member',member.id).product_selectors}
        assert set(full.deselected_selectors)==expected
        assert not {r.affected_surface for r in omitted}&{ref.family_id for batch in plan.batches for ref in batch.members}
        # One primary per omission: its surface is the Family id, named once.
        assert len({r.affected_surface for r in omitted}) == len(omitted)


class TestSecondaryReasonsContract:
    @staticmethod
    def _plan(catalog, **overrides):
        base = plan_of(catalog, "Gepetto/E3/quality/catalog.py")
        fields = dict(
            requested_gate=base.requested_gate, lifecycle=base.lifecycle,
            source_identity=base.source_identity, catalog_digest=base.catalog_digest,
            family_ids=base.family_ids, triggered_family_ids=base.triggered_family_ids,
            reasons=base.reasons, batches=base.batches,
            secondary_reasons=base.secondary_reasons,
        )
        return EvidencePlan.create(**(fields | overrides))

    def test_it_round_trips_and_is_digest_bearing(self, catalog):
        plan = self._plan(catalog)
        assert plan.secondary_reasons
        assert EvidencePlan.from_dict(plan.to_dict()) == plan
        stripped = self._plan(catalog, secondary_reasons=())
        assert stripped.plan_digest != plan.plan_digest

    def test_absent_when_empty_so_uncontested_plans_keep_their_identity(self, catalog):
        plan = self._plan(catalog, secondary_reasons=())
        assert "secondary_reasons" not in plan.to_dict()
        forged = plan.to_dict() | {"secondary_reasons": []}
        with pytest.raises(ContractError, match="present only when non-empty"):
            EvidencePlan.from_dict(forged)

    def test_a_forged_secondary_breaks_the_digest(self, catalog):
        value = self._plan(catalog).to_dict()
        value["secondary_reasons"] = [
            {"affected_surface": "Gepetto/E3/quality/catalog.py", "code": "UNKNOWN_SEMANTIC_OWNER"}
        ]
        with pytest.raises(ContractError, match="plan_digest"):
            EvidencePlan.from_dict(value)

    @pytest.mark.parametrize("secondary", (
        PlanReason(ReasonCode.INCOMPLETE_EDGE, "elsewhere.py"),
        PlanReason(ReasonCode.CATALOG_CHANGE, "Gepetto/E3/quality/catalog.py"),
    ))
    def test_a_secondary_needs_a_distinct_primary_on_its_surface(self, catalog, secondary):
        with pytest.raises(ContractError, match="no distinct primary"):
            self._plan(catalog, secondary_reasons=(secondary,))

    def test_two_primaries_on_one_surface_are_refused(self, catalog):
        path = "Gepetto/E3/quality/catalog.py"
        with pytest.raises(ContractError, match="each affected surface once"):
            self._plan(catalog, secondary_reasons=(), reasons=(
                PlanReason(ReasonCode.CATALOG_CHANGE, path),
                PlanReason(ReasonCode.SHARED_GLOBAL_SURFACE, path),
            ))

    def test_integration_carries_the_architectures_secondaries(self, catalog):
        path = "Gepetto/E3/quality/catalog.py"
        architecture = plan_of(catalog, path)
        t3 = plan_integration(
            changeset(catalog, snapshot_entry(path)), catalog,
            hashlib.sha256(b"bl147-ap4").hexdigest(),
        )
        assert t3.secondary_reasons == architecture.secondary_reasons != ()


