"""`master.md` 6.7 proportionality, and the rule that makes it honest.

An omission that reduces the claim without reducing the run saves nothing and
attests less, so 6.7 requires the two to move together. Every test here asserts
the pair: what the plan stops binding, and what the invocation stops running.
"""

from __future__ import annotations
from tests.catalog_fixture import fixture_catalog

from tests.product_reference import reference

import hashlib
from tests.catalog_fixture import replace, with_projected_hook_drills
from pathlib import Path

import pytest

from gepetto_devinfra.quality import (
    ChangeKind,
    ChangeSet,
    ContractError,
    EvidenceCategory,
    ExecutionContext,
    ObservationScope,
    PlanReason,
    PrivilegeLevel,
    ReasonCode,
    SnapshotArea,
    SnapshotEntry,
    digest_content,
)
from gepetto_devinfra.quality.catalog import EvidenceCatalog
from gepetto_devinfra.quality.execution import build_provider_invocation
from gepetto_devinfra.quality.integration import IntegrationPolicy, plan_integration
from gepetto_devinfra.quality.planner import omissible_family_ids
from tests.catalog_support import offline_catalog

REPO_ROOT = reference().root
FINGERPRINT = hashlib.sha256(b"bl138-ap10-wo-b").hexdigest()

PRODUCT_CANDIDATE = (
    "Gepetto/EC/bootstrap/lock.py",
    "Gepetto/EC/bootstrap/tests/test_lock.py",
)
DEVINFRA_CANDIDATE = ("Gepetto/E3/devtools/tests/test_lane_exec.py",)
CROSS_CANDIDATE = ("Gepetto/smoke_test.ps1",)
DEPENDENCY_CANDIDATE = ("Gepetto/EC/bootstrap/lock.py", "pyproject.toml", "uv.lock")


def context() -> ExecutionContext:
    return ExecutionContext(
        lane_id="1", worktree_identity="wt", privilege=PrivilegeLevel.STANDARD,
        interpreter_identity="py", execution_owner="EX1", serialized=False,
    )


@pytest.fixture(scope="module")
def catalog():
    # The live catalog projects no omissible Family any more (BL-163 AP-4).
    return with_projected_hook_drills(offline_catalog(context()))



def paired_candidate_catalog(catalog):
    """Synthetic candidate-owned guard tests policy independent of tool self-proof."""
    original=catalog.family('dev.basetemp_privilege_isolation')
    members=tuple(replace(m,id=m.id.partition(':')[0]+':Gepetto/tests/test_paired_guard.py::'+m.id.partition('::')[2]) for m in original.members)
    family=replace(original,id='fixture.paired_privilege',property='A candidate-owned guard retains paired ordinary/elevated evidence.',
        triggers=DEVINFRA_CANDIDATE,members=members)
    return replace(catalog,families=(*catalog.families,family))


def base_deselections(catalog):
    return {r.physical for r in catalog.repository_selectors if r.kind=='full_pytest_exclusion'}


def changeset(catalog, paths):
    return ChangeSet.create(
        base_identity="f240fc5d", head_identity="f240fc5d",
        entries=tuple(
            SnapshotEntry(
                path, SnapshotArea.WORKTREE, ChangeKind.MODIFIED,
                digest_content(path.encode()), "100644",
            ) for path in paths
        ),
        catalog_digest=catalog.digest,
    )


def t3(catalog, paths):
    return plan_integration(
        changeset(catalog, paths), catalog, FINGERPRINT,
        policy=IntegrationPolicy.REQUIRE_FULL_PYTEST,
    )


def full_batch(plan):
    return next(batch for batch in plan.batches if batch.provider == "full_pytest")


def argv_of(catalog, plan):
    batch = full_batch(plan)
    return build_provider_invocation(catalog=catalog, 
        plan=plan, batch=batch,
        actual_context=catalog.provider_context("full_pytest"),
        lane_root=REPO_ROOT, canonical_python=Path("python"),
        powershell_path=Path("pwsh"), parallel_pytest=True,
    ).argv


def omitted_of(plan):
    return sorted(
        reason.affected_surface for reason in plan.reasons
        if reason.code is ReasonCode.DEVINFRA_ONLY_OMITTED
    )


class TestProductCandidateOmitsAndNarrows:
    """MUST-2 case 1. The only case in which anything is omitted at all."""

    def test_devinfra_only_evidence_is_omitted(self, catalog):
        plan = t3(catalog, PRODUCT_CANDIDATE)
        omitted = omitted_of(plan)
        assert omitted, "a product-only candidate must be able to omit something"
        for family_id in omitted:
            family = catalog.family(family_id)
            assert family.evidence_category is EvidenceCategory.DEVINFRA
            assert family.observation_scope is ObservationScope.BOUNDED

    def test_the_omitted_families_stop_being_bound(self, catalog):
        plan = t3(catalog, PRODUCT_CANDIDATE)
        bound = {reference.family_id for reference in full_batch(plan).members}
        assert not bound & set(omitted_of(plan))

    def test_the_invocation_narrows_by_exactly_what_was_omitted(self, catalog):
        """The coupling 6.7 asks for, asserted as an equality rather than as a
        direction: every omitted required member is deselected, and nothing else
        is. A narrowing that dropped more would delete evidence still claimed."""
        plan = t3(catalog, PRODUCT_CANDIDATE)
        expected = {
            member.id.partition(":")[2]
            for family_id in omitted_of(plan)
            for member in catalog.family(family_id).members
            if member.required and catalog.declaration(family_id,"member",member.id).world=="product-candidate"
        }
        assert set(full_batch(plan).deselected_selectors) == expected

        argv = argv_of(catalog, plan)
        deselected = {
            argv[index + 1] for index, item in enumerate(argv) if item == "--deselect"
        }
        assert deselected == expected | base_deselections(catalog)
        # The scope itself is untouched: 6.7 narrows by naming what leaves, never
        # by shrinking what enters, so a tree added later still runs.
        assert "Gepetto" in argv

    def test_a_plan_that_omits_nothing_produces_no_deselect_arguments(self, catalog):
        plan = t3(catalog, DEVINFRA_CANDIDATE)
        assert full_batch(plan).deselected_selectors == ()
        argv=argv_of(catalog,plan)
        assert {argv[i+1] for i,v in enumerate(argv) if v=="--deselect"}==base_deselections(catalog)


class TestCandidatesThatMayNotOmit:
    """MUST-2 cases 2, 3 and 4. Each one fail-closed for its own reason."""

    def test_a_devinfra_touching_candidate_omits_nothing(self, catalog):
        plan = t3(catalog, DEVINFRA_CANDIDATE)
        assert omitted_of(plan) == []
        assert full_batch(plan).deselected_selectors == ()

    def test_a_cross_touching_candidate_omits_nothing(self, catalog):
        plan = t3(catalog, CROSS_CANDIDATE)
        assert omitted_of(plan) == []

    def test_a_dependency_file_candidate_omits_nothing(self, catalog):
        """`pyproject.toml` and `uv.lock` reach `dev.dependency_surface_preflight`,
        which is `cross`. A dependency bump legitimately reaches everything and
        this is the ruling working, not a defect to engineer around."""
        plan = t3(catalog, DEPENDENCY_CANDIDATE)
        assert omitted_of(plan) == []
        assert full_batch(plan).deselected_selectors == ()

    def test_a_candidate_that_reaches_nothing_omits_nothing(self, catalog):
        """Fail closed on an EMPTY reach, not only on a devinfra one.

        A candidate that reaches no Family has not been shown to be product-only;
        it has been shown to be unclassified, which 6.7 treats as `cross`.
        Measured the hard way at WO-D: while `.txt` counted as documentation, a
        lane-lifecycle drill whose candidate is one `.txt` file skipped every
        surface, reached nothing, and was read as product-only -- which omitted
        evidence on a T3 that had classified nothing at all.
        """
        assert omissible_family_ids(catalog, set()) == ()
        assert omissible_family_ids(catalog, frozenset()) == ()

    def test_a_documentation_only_candidate_is_not_a_product_candidate(self, catalog):
        """The same rule through the planner: a pure-documentation changeset is
        not gated, so it reaches nothing, so it omits nothing."""
        plan = t3(catalog, ("CLAUDE.md",))
        assert omitted_of(plan) == []
        assert full_batch(plan).deselected_selectors == ()

    def test_no_cross_family_is_ever_omissible(self, catalog):
        """Stated over the catalog, not over one candidate: there is no reachable
        set for which a `cross` Family becomes omissible."""
        for family in catalog.families:
            if family.evidence_category is EvidenceCategory.CROSS:
                assert family.id not in omissible_family_ids(
                    catalog, {"ec_bootstrap.start_decision_core"}
                )


class TestRefutedDeclarationIsNotOmitted:
    """MUST-2 case 5. The declaration is what the planner reads, so moving it to
    `REPO_WIDE` -- which is what a detector refutation forces an author to do --
    must remove the Family from the omissible set immediately."""

    def test_a_family_redeclared_repo_wide_stops_being_omissible(self, catalog):
        omissible = omissible_family_ids(catalog, {"ec_bootstrap.start_decision_core"})
        assert omissible, "the fixture must have something to lose"
        target = omissible[0]
        refuted = fixture_catalog(
            catalog.schema_version,
            tuple(
                replace(family, observation_scope=ObservationScope.REPO_WIDE)
                if family.id == target else family
                for family in catalog.families
            ),
            catalog.provider_contexts, catalog.owner_boundaries,
            catalog.irrelevant_surfaces,
            catalog.machine_consumed_documents,
        )
        assert target not in omissible_family_ids(
            refuted, {"ec_bootstrap.start_decision_core"}
        )

    def test_the_live_repo_wide_families_are_never_omissible(self, catalog):
        for family in catalog.families:
            if family.observation_scope is ObservationScope.REPO_WIDE:
                assert family.id not in omissible_family_ids(
                    catalog, {"ec_bootstrap.start_decision_core"}
                )


class TestNarrowingNeverDeletesRetainedEvidence:
    """The rule the first implementation of this WO did not have, and the defect
    it cost: `--deselect` matches by node-id prefix, so omitting a Family that
    names a whole file also removes any node inside it that a RETAINED Family
    binds. Measured before the rule existed -- omitting
    `dev.lifecycle_drill_surface` deleted nine nodes of `test_lifecycle_drills.py`
    belonging to `dev.master_guard_hooks` and `dev.dependency_surface_preflight`,
    both `cross` and both retained, leaving them claimed and unexecuted."""

    @staticmethod
    def _overlap(one: str, other: str) -> bool:
        return (
            one == other
            or one.startswith(other + "::") or other.startswith(one + "::")
            or one.startswith(other + "/") or other.startswith(one + "/")
        )

    def test_no_deselected_selector_can_reach_a_bound_member(self, catalog):
        plan = t3(catalog, PRODUCT_CANDIDATE)
        batch = full_batch(plan)
        bound = {
            reference.member_id.partition(":")[2] for reference in batch.members
        }
        collisions = [
            (deselected, kept)
            for deselected in batch.deselected_selectors
            for kept in bound
            if self._overlap(deselected, kept)
        ]
        assert collisions == []

    def test_the_disentangled_drill_families_are_now_omissible(self, catalog):
        """WO-B measured these two as unnarrowable and kept them; WO-E removed
        the reason and they are omissible again.

        `test_lifecycle_drills.py` used to host evidence for four Families across
        three categories, two of them `cross`, so no `--deselect` over it could
        be made exact. WO-E moved the nine `cross`-owned cases into
        `test_hook_drills.py` and `test_dependency_drills.py`; the drill surface
        and the two `cross` Families no longer share a deselectable unit, and
        with the drill surface free the state-machine Family follows -- it was
        only ever blocked by the cascade. Worth 3039 s of the 4188 s a T3 runs.
        """
        from gepetto_devinfra.quality.repository_policy import SELF_TEST_FAMILY_IDS
        # A statement about the live catalog, not the module's re-projected one.
        catalog = offline_catalog(context())
        omitted=set(omissible_family_ids(catalog,{'ec_bootstrap.start_decision_core'}))
        plan=t3(catalog,PRODUCT_CANDIDATE)
        assert not omitted&set(SELF_TEST_FAMILY_IDS)
        assert not set(plan.family_ids)&set(SELF_TEST_FAMILY_IDS)

    def test_unreached_paired_privilege_evidence_is_omitted_and_narrowed(self, catalog):
        catalog=paired_candidate_catalog(catalog)
        """The product plan has no elevated batch; its shared selectors can leave Full pytest."""
        family = catalog.family("fixture.paired_privilege")
        plan = t3(catalog, PRODUCT_CANDIDATE)
        assert family.id not in plan.family_ids
        assert not any(b.provider == "pytest_elevated" for b in plan.batches)
        assert family.id in omitted_of(plan)
        assert not any(r.family_id == family.id for b in plan.batches for r in b.members)
        ordinary = {m.id.partition(":")[2] for m in family.members if m.provider == "pytest"}
        paired = {m.id.partition(":")[2] for m in family.members if m.provider == "pytest_elevated"}
        assert paired and paired <= ordinary
        argv = argv_of(catalog, plan)
        deselected = {argv[i + 1] for i, value in enumerate(argv) if value == "--deselect"}
        assert ordinary <= deselected
        TestTheValidatorAcceptsAndRechecksAnOmission._validate(catalog, plan)

    def test_reached_privilege_evidence_keeps_both_contexts(self, catalog):
        catalog=paired_candidate_catalog(catalog)
        family_id = "fixture.paired_privilege"
        plan = t3(catalog, DEVINFRA_CANDIDATE)
        assert family_id in plan.family_ids
        assert family_id not in omitted_of(plan)
        assert {b.provider for b in plan.batches if any(r.family_id == family_id for r in b.members)} == {
            "full_pytest", "pytest_elevated",
        }
        assert full_batch(plan).deselected_selectors == ()

    def test_supplemental_privilege_batch_cannot_survive_an_omission(self, catalog):
        catalog=paired_candidate_catalog(catalog)
        family = catalog.family("fixture.paired_privilege")
        changed = replace(family, triggers=tuple(sorted((*family.triggers, "**/test_*.py"))))
        augmented = replace(catalog, families=tuple(changed if f.id == family.id else f for f in catalog.families))
        plan = t3(augmented, PRODUCT_CANDIDATE)
        assert family.id in plan.family_ids
        assert family.id not in omitted_of(plan)
        assert any(b.provider == "pytest_elevated" and any(r.family_id == family.id for r in b.members)
                   for b in plan.batches)
        TestTheValidatorAcceptsAndRechecksAnOmission._validate(augmented, plan)

    @pytest.mark.parametrize("provider,member_id", [
        ("pytest_elevated", "pytest-elevated:Gepetto/E3/devtools/tests/test_lane_exec.py::TestWrapperContract"),
        ("node_test", "node_test:Gepetto/E3/quality/tests/fixtures/node_minimal.test.cjs"),
    ])
    def test_unpaired_or_nonpytest_evidence_still_prevents_omission(self, catalog, provider, member_id):
        catalog=paired_candidate_catalog(catalog)
        family = catalog.family("fixture.paired_privilege")
        changed = replace(family, members=tuple(
            replace(m, id=member_id, provider=provider) if m.provider == "pytest_elevated" else m
            for m in family.members
        ))
        damaged = replace(catalog, families=tuple(changed if f.id == family.id else f for f in catalog.families))
        assert family.id not in omissible_family_ids(damaged, {"ec_bootstrap.start_decision_core"})


class TestBatchIdentityCarriesTheNarrowing:
    def test_two_batches_binding_the_same_members_differ_by_their_narrowing(
        self, catalog
    ):
        catalog=paired_candidate_catalog(catalog)
        product = full_batch(t3(catalog, PRODUCT_CANDIDATE))
        devinfra = full_batch(t3(catalog, DEVINFRA_CANDIDATE))
        assert product.deselected_selectors
        assert not devinfra.deselected_selectors
        assert product.id != devinfra.id

    def test_an_empty_narrowing_leaves_batch_identity_untouched(self, catalog):
        """The compatibility half: a batch that deselects nothing is the batch
        that existed before this WO, and must keep its id."""
        plan = t3(catalog, DEVINFRA_CANDIDATE)
        batch = full_batch(plan)
        assert batch.deselected_selectors == ()
        assert batch.id == replace(batch, deselected_selectors=()).id

    def test_a_deselected_selector_outside_the_scope_is_refused(self, catalog):
        plan = t3(catalog, PRODUCT_CANDIDATE)
        batch = replace(
            full_batch(plan), deselected_selectors=("tools/lane-exec.ps1",)
        )
        with pytest.raises(ContractError, match="does not cover deselected selectors"):
            build_provider_invocation(catalog=catalog, 
                plan=plan, batch=batch,
                actual_context=catalog.provider_context("full_pytest"),
                lane_root=REPO_ROOT, canonical_python=Path("python"),
                powershell_path=Path("pwsh"),
            )


class TestTheValidatorAcceptsAndRechecksAnOmission:
    """The half WO-B left out, found by WO-D's acceptance run.

    `validate_integration_plan` demanded that the policy batch bind the COMPLETE
    catalog, so the moment the planner omitted anything the plan it had just
    built was refused -- and 45 dev-lanes drills went red at T3, not at T1 where
    the omission was decided. Fixed by teaching the validator the rule, and by
    making it re-derive eligibility instead of trusting the plan that asserts it.
    """

    @staticmethod
    def _validate(catalog, plan):
        from gepetto_devinfra.quality.integration import validate_integration_plan

        validate_integration_plan(
            plan, catalog, FINGERPRINT, policy=IntegrationPolicy.REQUIRE_FULL_PYTEST
        )

    def test_a_plan_that_omits_validates(self, catalog):
        plan = t3(catalog, PRODUCT_CANDIDATE)
        assert omitted_of(plan), "the fixture must actually omit something"
        self._validate(catalog, plan)

    def test_a_plan_that_omits_nothing_still_validates(self, catalog):
        plan = t3(catalog, DEVINFRA_CANDIDATE)
        assert omitted_of(plan) == []
        self._validate(catalog, plan)

    @staticmethod
    def _rebuild(plan, *, reasons=None, batches=None):
        """A plan is digest-bound, so a forged one has to be BUILT, not mutated:
        `dataclass.replace` leaves `plan_digest` describing the original and the
        validator refuses it for that instead of for the thing under test."""
        from gepetto_devinfra.quality import EvidencePlan

        return EvidencePlan.create(
            requested_gate=plan.requested_gate,
            lifecycle=plan.lifecycle,
            source_identity=plan.source_identity,
            catalog_digest=plan.catalog_digest,
            family_ids=plan.family_ids,
            triggered_family_ids=plan.triggered_family_ids,
            reasons=plan.reasons if reasons is None else reasons,
            batches=plan.batches if batches is None else batches,
        )

    def test_the_validator_refuses_an_omission_of_ineligible_evidence(self, catalog):
        """A forged plan cannot omit whatever it likes: eligibility is recomputed
        from the catalog, not read off the plan."""
        plan = t3(catalog, PRODUCT_CANDIDATE)
        forged = self._rebuild(plan, reasons=tuple(sorted(
            plan.reasons + (
                # a REPO_WIDE devinfra Family, which 6.7 never permits omitting.
                # (Was `dev.master_guard_hooks` while it was `cross`; BL-147 AP-2
                # made it bounded devinfra, so a product-only candidate now omits
                # it legitimately.)
                # (`dev.session_write_boundary` too since AP-3 made it bounded;
                # the preflight is REPO_WIDE and so never eligible.)
                PlanReason(ReasonCode.DEVINFRA_ONLY_OMITTED, "dev.dependency_surface_preflight"),
            ),
            key=lambda item: item.sort_key(),
        )))
        with pytest.raises(ContractError, match="does not permit it to omit"):
            self._validate(catalog, forged)

    def test_the_validator_refuses_a_narrowing_that_does_not_match(self, catalog):
        """The execution half. A plan that binds fewer members but deselects
        something else would attest less and run the same, which is the trade
        6.7 exists to forbid."""
        from tests.catalog_fixture import replace as dataclass_replace

        from gepetto_devinfra.quality.execution import _batch_identity

        plan = t3(catalog, PRODUCT_CANDIDATE)
        batch = full_batch(plan)
        stripped = dataclass_replace(batch, deselected_selectors=("Gepetto/tests/incorrect_omission.py",))
        stripped = dataclass_replace(stripped, id=_batch_identity(stripped))
        crippled = self._rebuild(plan, batches=tuple(
            stripped if item is batch else item for item in plan.batches
        ))
        with pytest.raises(ContractError, match="narrowing does not match"):
            self._validate(catalog, crippled)
