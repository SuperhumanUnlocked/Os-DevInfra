"""Tier-B gate policy: actual filtering, binding, and independent E4 refusals."""

import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from tests.catalog_fixture import replace as replace_catalog
from tests.quality.test_quality_integration import (
    CANDIDATE, changeset, family, synthetic_catalog,
)
from os_devinfra.quality import (
    ContractError, EdgeQuality, EvidencePlan, GateLevel, IntegrationPolicy, PlanLifecycle,
    ProviderOutcome, execute_integration_batch, execute_plan_batch,
    plan_development, plan_integration, validate_development_plan,
    validate_integration_plan, validate_plan_satisfaction,
)
from os_devinfra.quality.catalog import PYTEST_PROVIDER, FULL_PYTEST_PROVIDER
from os_devinfra.quality.contracts import MemberRef, member_is_bound
from os_devinfra.quality.execution import _batch_identity, build_provider_invocation
from os_devinfra.quality.member_coverage import (
    NodeRecord, NodeTrace, TraceSession, load_node_trace, member_coverage_refusals, node_trace_path,
)

MIXED = "os_organism/tests/test_mixed.py"
B_ONLY = "os_organism/tests/test_b.py::test_b"


def tier_catalog():
    catalog = synthetic_catalog()
    a = replace(catalog.family("bounded.pytest"), members=(
        replace(catalog.family("bounded.pytest").members[0], id="pytest:" + MIXED),
    ))
    b = family("bounded.b", "bounded.py", "pytest:" + B_ONLY, deselected_markers=("tier_b",))
    b = replace(b, edge_quality=EdgeQuality.EXPLICIT)
    return replace_catalog(catalog, families=tuple(
        a if item.id == a.id else item for item in catalog.families
    ) + (b,))


def refs(plan):
    return {(r.family_id, r.member_id) for batch in plan.batches for r in batch.members}


def with_batches(plan, batches, **changes):
    fields = ("requested_gate", "lifecycle", "source_identity", "catalog_digest", "family_ids",
              "triggered_family_ids", "reasons", "secondary_reasons", "lock_deltas",
              "tool_revision", "export_content_identity")
    values = {field: getattr(plan, field) for field in fields}
    values.update(changes)
    return EvidencePlan.create(**values, batches=batches)


def invocation(plan, catalog, batch, root):
    return build_provider_invocation(
        plan=plan, catalog=catalog, batch=batch, actual_context=batch.required_context,
        lane_root=root, canonical_python=Path(sys.executable), powershell_path=Path("pwsh.exe"),
    )


@pytest.mark.parametrize("gate,triggered,markers,expected", [
    (GateLevel.T1, True, ("tier_b",), False),
    (GateLevel.T2, True, ("tier_b", "process"), False),
    (GateLevel.T3, False, ("tier_b",), True),
    (GateLevel.T3, False, ("tier_b", "process"), False),
    (GateLevel.T3, True, ("tier_b", "process"), True),
    (GateLevel.T1, True, ("process",), True),
    (GateLevel.T1, False, ("process",), False),
])
def test_binding_distinguishes_gate_exclusivity_from_process(gate, triggered, markers, expected):
    member = replace(tier_catalog().family("bounded.b").members[0], deselected_markers=markers)
    assert member_is_bound(member, family_triggered=triggered, gate=gate) is expected


def test_b_only_selection_refuses_vacuous_a_pass():
    catalog = tier_catalog()
    b = replace(catalog.family("bounded.b"), triggers=("b_only.py",))
    catalog = replace_catalog(catalog, families=tuple(
        b if f.id == b.id else f for f in catalog.families
    ))
    with pytest.raises(ContractError, match="zero executable"):
        plan_development(changeset(catalog, "b_only.py"), catalog)
    plan = plan_integration(changeset(catalog, "b_only.py"), catalog, CANDIDATE)
    assert (b.id, b.members[0].id) in refs(plan)
    forged = with_batches(plan, (), requested_gate=GateLevel.T1, lifecycle=PlanLifecycle.DEVELOPMENT,
                          source_identity=changeset(catalog, "b_only.py").development_identity)
    with pytest.raises(ContractError, match="zero gate-admitted"):
        validate_development_plan(forged, catalog)


def test_t3_global_off_uses_existing_full_batch_for_b():
    catalog = tier_catalog()
    plan = plan_integration(changeset(catalog, "unmapped.py"), catalog, CANDIDATE)
    validate_integration_plan(plan, catalog, CANDIDATE, policy=IntegrationPolicy.OFF)
    full = next(batch for batch in plan.batches if batch.provider == FULL_PYTEST_PROVIDER)
    assert ("bounded.b", "pytest:" + B_ONLY) in {
        (reference.family_id, reference.member_id) for reference in full.members
    }
    assert not any(batch.provider == PYTEST_PROVIDER for batch in plan.batches)


def test_optional_diagnostic_only_integration_behavior_is_preserved():
    catalog = tier_catalog()
    plan = plan_integration(changeset(catalog, "diagnostic.py"), catalog, CANDIDATE)
    assert plan.family_ids == ("optional.diagnostic",)
    assert plan.batches == ()
    validate_integration_plan(plan, catalog, CANDIDATE, policy=IntegrationPolicy.OFF)


def test_triggered_process_retains_d24_d26_and_mixed_markers_do_not_bypass_them():
    catalog = tier_catalog()
    b = catalog.family("bounded.b")
    with pytest.raises(ContractError, match="DERIVABLE_COMPLETE"):
        replace(b, members=(replace(b.members[0], deselected_markers=("process", "tier_b")),))


def test_forged_development_b_binding_is_refused():
    catalog = tier_catalog()
    plan = plan_development(changeset(catalog), catalog)
    batch = plan.batches[0]
    forged = replace(batch, members=batch.members + (MemberRef("bounded.b", "pytest:" + B_ONLY),))
    forged = replace(forged, id=_batch_identity(forged))
    with pytest.raises(ContractError, match="marker-exempt|cover required"):
        validate_development_plan(with_batches(plan, (forged,)), catalog)


@pytest.mark.parametrize("kind", ["T1", "T2", "T3-OFF", "T3-FULL"])
def test_real_pytest_filters_and_attests_by_gate(tmp_path, kind, record_property):
    root = tmp_path / "candidate"
    (root / MIXED).parent.mkdir(parents=True)
    (root / MIXED).write_text(
        "import pytest\ndef test_a(): assert 1 + 1 == 2\n"
        "@pytest.mark.tier_b\ndef test_mixed_b(): assert 2 + 2 == 4\n"
        + ("@pytest.mark.process\ndef test_process(): assert 4 + 4 == 8\n" if kind == "T1" else ""),
        encoding="utf-8",
    )
    (root / B_ONLY.partition("::")[0]).write_text(
        "import pytest\n@pytest.mark.tier_b\ndef test_b(): assert 3 + 3 == 6\n", encoding="utf-8",
    )
    (root / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n tier_b: T3-only evidence\n live: host contact\n process: process evidence\n",
        encoding="utf-8",
    )
    catalog = tier_catalog()
    policy = IntegrationPolicy.REQUIRE_FULL_PYTEST if kind == "T3-FULL" else IntegrationPolicy.OFF
    integration = kind.startswith("T3")
    change = changeset(catalog, "unmapped.py" if kind == "T2" else "bounded.py")
    plan = (plan_integration(change, catalog, CANDIDATE, policy=policy) if integration
            else plan_development(change, catalog))
    if integration:
        validate_integration_plan(plan, catalog, CANDIDATE, policy=policy)
    else:
        validate_development_plan(plan, catalog)
    batch = next(b for b in plan.batches if b.provider == (
        FULL_PYTEST_PROVIDER if kind in ("T2", "T3-FULL") else PYTEST_PROVIDER
    ))
    b_key = ("bounded.b", "pytest:" + B_ONLY)
    assert (b_key in refs(plan)) is integration
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).parents[2]),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", PYTEST_PLUGINS="xdist.plugin",
               PYTEST_XDIST_AUTO_NUM_WORKERS="2", PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTEST_ADDOPTS", None)
    # The nested controller must establish its own worker identities.
    for key in ("PYTEST_XDIST_WORKER", "PYTEST_XDIST_WORKER_COUNT", "PYTEST_XDIST_TESTRUNUID"):
        env.pop(key, None)

    def runner(argv, cwd):
        return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=30)

    kwargs = dict(plan=plan, catalog=catalog, batch_id=batch.id, actual_context=batch.required_context,
                  lane_root=root, canonical_python=Path(sys.executable), powershell_path=Path("pwsh.exe"),
                  runner=runner, timing=False)
    if integration:
        result = execute_integration_batch(**kwargs, candidate_fingerprint=CANDIDATE, policy=policy,
                                          candidate_probe=lambda: CANDIDATE, run_id=_T3_RUN)
    else:
        result = execute_plan_batch(**kwargs, invocation_gate=plan.requested_gate,
                                   source_probe=lambda: plan.source_identity,
                                   pytest_basetemp=tmp_path / "pytest-child")
    assert result.provider_result.outcome is ProviderOutcome.PASS, result.provider_result.detail
    trace = load_node_trace(node_trace_path(plan, batch))
    a_node, mixed_b = MIXED + "::test_a", MIXED + "::test_mixed_b"
    assert a_node in trace.nodes
    if kind == "T1":
        assert MIXED + "::test_process" in trace.nodes
    assert (mixed_b in trace.nodes) is integration
    assert (B_ONLY in trace.nodes) is integration
    if not integration:
        assert trace.deselected[mixed_b] == ("tier_b",)
        assert all("tier_b" in markers for markers in trace.deselected.values())
    assert (b_key in {(a.family_id, a.member_id) for a in result.attestations}) is integration
    if kind == "T1":
        assert len(validate_plan_satisfaction(plan=plan, catalog=catalog, receipts=(result,),
                                            fresh_source_identity=plan.source_identity)) == 1
    record_property("gate_policy", kind)
    record_property("reported_nodes", sorted(trace.nodes))
    record_property("deselected_nodes", dict(trace.deselected))


def test_e4_preserves_a_refusals_and_only_admits_actual_b_filtering():
    catalog = tier_catalog()
    plan = plan_development(changeset(catalog), catalog)
    batch = plan.batches[0]
    a, b = MIXED + "::test_a", MIXED + "::test_mixed_b"
    trace = NodeTrace(TraceSession(0, 1), {a: NodeRecord("passed", 1)}, (), {b: ("tier_b",)})
    assert member_coverage_refusals(trace, batch, catalog=catalog, plan=plan) == []
    for mutant, error in (
        (trace._replace(nodes={}), "no pytest node"),
        (trace._replace(unrun=(a,)), "PARTIALLY_RUN"),
        (trace._replace(nodes={a: NodeRecord("skipped", 1)}), "only SKIPPED"),
        (trace._replace(deselected={a: ("other",), b: ("tier_b",)}), "SILENTLY_DESELECTED"),
    ):
        assert any(error in refusal for refusal in member_coverage_refusals(
            mutant, batch, catalog=catalog, plan=plan,
        ))
    t3 = plan_integration(changeset(catalog), catalog, CANDIDATE)
    assert any("SILENTLY_DESELECTED" in refusal for refusal in member_coverage_refusals(
        trace, t3.batches[0], catalog=catalog, plan=t3,
    ))
    b_family = catalog.family("bounded.b")
    misleading = replace(b_family, members=(replace(b_family.members[0], id="pytest:" + MIXED),))
    bad_catalog = replace_catalog(catalog, families=tuple(
        misleading if f.id == b_family.id else f for f in catalog.families
    ))
    bad_plan = plan_development(changeset(bad_catalog), bad_catalog)
    assert any("TIER_B_DECLARATION_INCONSISTENT" in refusal for refusal in member_coverage_refusals(
        trace, bad_plan.batches[0], catalog=bad_catalog, plan=bad_plan,
    ))


def test_ordinary_elevated_and_world_policy_uses_gate_not_full_substitution(tmp_path):
    from os_devinfra.quality.catalog import ProviderContext
    from os_devinfra.quality.catalog_devinfra import ELEVATED_PYTEST_PROVIDER
    from os_devinfra.quality.contracts import PrivilegeLevel
    from os_devinfra.quality.member_coverage import PYTEST_FAMILY_PROVIDERS
    catalog = tier_catalog()
    elevated = family("elevated", "bounded.py", "pytest-elevated:" + MIXED,
                      provider=ELEVATED_PYTEST_PROVIDER)
    catalog = replace_catalog(catalog, families=catalog.families + (elevated,),
        provider_contexts=catalog.provider_contexts + (ProviderContext(ELEVATED_PYTEST_PROVIDER,
            replace(catalog.provider_context(PYTEST_PROVIDER), privilege=PrivilegeLevel.ELEVATED)),))
    plan = plan_development(changeset(catalog, "unmapped.py"), catalog)
    assert {b.provider for b in plan.batches if b.provider in PYTEST_FAMILY_PROVIDERS} >= {
        FULL_PYTEST_PROVIDER, ELEVATED_PYTEST_PROVIDER, "pytest_assessment",
    }
    for batch in plan.batches:
        if batch.provider in PYTEST_FAMILY_PROVIDERS:
            assert "not tier_b" in " ".join(invocation(plan, catalog, batch, tmp_path).argv)
    t3 = plan_integration(changeset(catalog), catalog, CANDIDATE,
                          policy=IntegrationPolicy.REQUIRE_FULL_PYTEST)
    for batch in t3.batches:
        if batch.provider in PYTEST_FAMILY_PROVIDERS:
            assert "not tier_b" not in " ".join(invocation(t3, catalog, batch, tmp_path).argv)


def test_e2_still_refuses_missing_consumers():
    from os_devinfra.quality.planner import ConsumerMap, require_plan_completeness
    catalog = tier_catalog()
    plan = plan_development(changeset(catalog), catalog)
    consumers = ConsumerMap(modules={"bounded.py": {
        "production": (), "providers": (), "tests": (MIXED,),
    }})
    require_plan_completeness(plan, catalog, consumers, ("bounded.py",))
    with pytest.raises(ContractError, match="CONSUMER_NOT_RUN"):
        require_plan_completeness(with_batches(plan, ()), catalog, consumers, ("bounded.py",))


# BL-206 AP-A3: a T3 path is derived only under a bound run; these cases bind
# the one the integration tests use, as the integration CLI binds the
# invocation's own run.
from tests.quality.test_quality_integration import T3_RUN as _T3_RUN  # noqa: E402


@pytest.fixture(autouse=True)
def _bound_t3_run():
    from os_devinfra.quality.temp_root import pinned_t3_run

    with pinned_t3_run(_T3_RUN):
        yield _T3_RUN
