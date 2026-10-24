"""Committed B-1 data, actual collection, and independent admission policy."""
from dataclasses import replace
import ast
import json
from pathlib import Path
import time

import pytest

from gepetto_devinfra.quality import ContractError, ExecutionContext, GateLevel, MemberRole, PrivilegeLevel, representative_catalog
from gepetto_devinfra.quality import consumer_nodes
from gepetto_devinfra.quality.product_proofs import (
    SOURCES, decode_product_sources, load_product_proofs, resolve_product_proofs,
)
from gepetto_devinfra.quality.semantic_resolver import (
    DeclarationSource, ProofObligation, RequiredLeg, capture_candidate, resolve_semantic_evidence,
)
from tests.product_reference import reference


# Reviewed TEST obligations; not a catalog registration or product-role copy.
ROOT = ProofObligation('EC.router.agent_observation_contract',
    "The Router's agent client passes observations through and maps every client failure to INDETERMINATE, never to absence.",
    'EC.Router', 'root', (RequiredLeg('evidence', MemberRole.WIRING),))
ASSESSMENT = ProofObligation('E3.assessment.harness_equals_worker',
    "The request the Assessment harness sends is the WorkerBee loop's own: the same messages, the same projected tool names and the same tools payload on the wire.",
    'E3', 'assessment', (RequiredLeg('evidence', MemberRole.WIRING),))


@pytest.fixture(autouse=True)
def fixed_bound_executor_environment(real_temp_root):
    """Keep the runner's private TEMP for this shared source-bound cohort.

    The binding intentionally includes the executor environment. The existing
    real_temp_root opt-out prevents the quality harness from replacing TEMP
    after the module binding is captured. No production/cache check is patched.
    The bounded runner supplies a fresh disposable process-local TEMP itself.
    """
    return real_temp_root


@pytest.fixture(scope='module')
def catalog():
    ref = reference()
    return representative_catalog(ExecutionContext(lane_id='9', worktree_identity=str(ref.root),
        privilege=PrivilegeLevel.STANDARD, interpreter_identity=str(ref.python)+'|3.14',
        execution_owner='EX2', serialized=False))


@pytest.fixture(scope='module')
def binding():
    ref = reference()
    return capture_candidate(ref.root, ref.python, worlds=('root', 'assessment'))


@pytest.fixture(scope='module')
def sources(binding):
    return tuple(DeclarationSource(path, (binding.root/path).read_bytes()) for path in SOURCES)


@pytest.fixture(scope='module')
def loaded(binding, catalog):
    return load_product_proofs(binding, catalog=catalog)


def alter(sources, path, old, new):
    return tuple(replace(s, content=s.content.replace(old.encode(), new.encode())) if s.path == path else s for s in sources)


def test_actual_cohort_preserves_semantic_policy_status_and_provenance(loaded, sources):
    records = loaded.declarations.records
    assert len(records) == 67 and len({r.proof_id for r in records}) == 67
    assert loaded.counts() == {'active': 54, 'disputed': 1, 'owner_open': 1, 'policy': 11}
    assert sum(r.status != 'policy' for r in records) == 56
    assert sum(r.world == 'assessment' for r in records) == 2
    assert all(r.provenance and dict(r.provenance)['source'] in SOURCES for r in records)
    assert all(a.proposed_role is None for r in records for a in r.evidence_associations)
    debt = next(r for r in records if r.proof_id == 'EC.contracts.R6')
    original = json.loads(dict(debt.provenance)['carrier_record'])
    assert debt.status == 'active' and debt.owner == 'EC.Contracts'
    assert original['status'] == 'DEBT' and original['owner'] == 'BL-106'
    notes = [json.loads(value) for r in records for key, value in r.provenance if key == 'disputed_bindings']
    source = next(s for s in sources if s.path == SOURCES[2])
    table = next(n.value for n in ast.parse(source.content).body if isinstance(n, ast.Assign)
                 and isinstance(n.targets[0], ast.Name) and n.targets[0].id == 'DISPUTED')
    assert len(notes) == 1 and len(notes[0]) == len(table.elts)
    assert all(p.nodes for p in loaded.physical)


@pytest.mark.parametrize('policy', [ROOT, ASSESSMENT], ids=['root', 'assessment'])
def test_real_unambiguous_property_resolves_under_explicit_dev_infra_policy(loaded, catalog, policy):
    result = resolve_product_proofs(loaded, (policy,), catalog=catalog, gate=GateLevel.T1,
                                   triggered_proofs=frozenset({policy.proof_id}))
    nodes = result.proofs[0].legs[0].nodes
    assert len(nodes) == (55 if policy is ROOT else 2)
    assert all(n.world == policy.world and n.member.role is MemberRole.WIRING for n in nodes)
    assert result.to_dict()['execution_authority'] == 'none'


@pytest.mark.parametrize('state', ['policy', 'disputed', 'owner_open'])
def test_retained_nonactive_records_cannot_be_admitted_even_via_core(loaded, catalog, state):
    record = next(r for r in loaded.declarations.records if
                  ('owner_open' if r.owner is None else r.status) == state)
    attempt = ProofObligation(record.proof_id, record.property, record.owner or 'M2', record.world,
                              (RequiredLeg('evidence', MemberRole.ORACLE),))
    for call in [lambda: resolve_product_proofs(loaded, (attempt,), catalog=catalog, gate=GateLevel.T3),
                 lambda: resolve_semantic_evidence(loaded.declarations, (attempt,), catalog=catalog, gate=GateLevel.T3)]:
        with pytest.raises(ContractError, match='NOT_ACTIVE|OWNER_OPEN'):
            call()


def test_active_property_does_not_hide_its_disputed_evidence_binding(loaded, catalog):
    record = next(r for r in loaded.declarations.records if r.status == 'active' and r.admission_blockers)
    assert record.proof_id == 'EC.mainhost.shares_bootstrap_decision_core'
    required = ProofObligation(record.proof_id, record.property, record.owner, record.world,
                              (RequiredLeg('evidence', MemberRole.WIRING),))
    for call in [lambda: resolve_product_proofs(loaded, (required,), catalog=catalog, gate=GateLevel.T1),
                 lambda: resolve_semantic_evidence(loaded.declarations, (required,), catalog=catalog, gate=GateLevel.T1)]:
        with pytest.raises(ContractError, match='DECLARATION_REVIEW_REQUIRED'):
            call()


def test_adapter_loading_rejects_a_foreign_catalog_world(binding, catalog, tmp_path):
    contexts = tuple(replace(pc, required_context=replace(pc.required_context,
                     worktree_identity=str(tmp_path/'foreign'))) for pc in catalog.provider_contexts)
    with pytest.raises(ContractError, match='CATALOG_WORLD_MISMATCH'):
        load_product_proofs(binding, catalog=replace(catalog, provider_contexts=contexts))


def test_product_role_proposals_cannot_assign_mandatory_roles(loaded, catalog):
    records = tuple(replace(r, proposed_roles=(MemberRole.NON_VACUITY,)) if r.proof_id == ROOT.proof_id else r
                    for r in loaded.declarations.records)
    changed = replace(loaded, declarations=replace(loaded.declarations, records=records))
    result = resolve_product_proofs(changed, (ROOT,), catalog=catalog, gate=GateLevel.T3)
    assert all(n.member.role is MemberRole.WIRING for n in result.proofs[0].legs[0].nodes)


def test_unlabelled_positive_counterexample_cannot_fabricate_independent_roles(loaded, catalog):
    required = replace(ASSESSMENT, legs=(RequiredLeg('positive', MemberRole.ORACLE),
                                       RequiredLeg('negative', MemberRole.NON_VACUITY)))
    with pytest.raises(ContractError, match=r'INDEPENDENT_LEGS_UNRESOLVED: E3.assessment.harness_equals_worker'):
        resolve_product_proofs(loaded, (required,), catalog=catalog, gate=GateLevel.T3)


@pytest.mark.parametrize('fault', ['missing', 'altered_property', 'wrong_owner', 'stale_source', 'wrong_world_binding'])
def test_missing_altered_foreign_and_stale_admission_refuses(loaded, catalog, fault):
    bundle = loaded.declarations
    if fault == 'missing':
        bundle = replace(bundle, records=tuple(r for r in bundle.records if r.proof_id != ROOT.proof_id))
    elif fault in ('altered_property', 'wrong_owner'):
        change = {'property': 'A weaker property'} if fault == 'altered_property' else {'owner': 'M2'}
        bundle = replace(bundle, records=tuple(replace(r, **change) if r.proof_id == ROOT.proof_id else r for r in bundle.records))
    elif fault == 'stale_source':
        bundle = replace(bundle, binding=replace(bundle.binding, source_identity='0'*64))
    else:
        worlds = tuple(replace(w, fingerprint='0'*64) if w.world == 'root' else w for w in bundle.binding.worlds)
        bundle = replace(bundle, binding=replace(bundle.binding, worlds=worlds))
    with pytest.raises(ContractError, match='PROPERTY_MISSING|MISMATCH|SOURCE_CHANGED|WORLD_CHANGED'):
        resolve_product_proofs(replace(loaded, declarations=bundle), (ROOT,), catalog=catalog, gate=GateLevel.T1)


@pytest.mark.parametrize('fault', ['duplicate_id', 'owner', 'world', 'role', 'missing_carrier'])
def test_static_invalid_product_records_refuse(sources, fault):
    if fault == 'missing_carrier':
        changed = sources[:-1]
    else:
        substitutions = {
            'duplicate_id': ('EC.mainhost.shares_bootstrap_decision_core', 'EC.contracts.R1'),
            'owner': ('"owner": "EC.MainHostLifecycle"', '"owner": "UNKNOWN"'),
            'world': ('"world": "root"', '"world": "unknown"'),
            'role': ('"WIRING"', '"EXECUTE"'),
        }
        changed = alter(sources, SOURCES[2], *substitutions[fault])
    with pytest.raises(ContractError):
        decode_product_sources(changed)


@pytest.mark.parametrize('expression', ["eval('()')", "__import__('os').getcwd()", '(lambda: ())()',
                                       'tuple(x for x in range(1000000))'])
def test_unsupported_expression_is_not_evaluated(sources, expression):
    changed = alter(sources, SOURCES[2], 'ROOT_PROOFS = (', 'ROOT_PROOFS = '+expression+'\nUNUSED = (')
    with pytest.raises(ContractError, match='UNSUPPORTED|DATA_LIMIT'):
        decode_product_sources(changed)


def test_top_level_code_is_refused_without_execution(sources, tmp_path):
    sentinel = tmp_path/'not-executed'
    injection = f"\n__import__('pathlib').Path({str(sentinel)!r}).write_text('executed')\n"
    changed = tuple(replace(s, content=s.content+injection.encode()) if s.path == SOURCES[2] else s for s in sources)
    with pytest.raises(ContractError, match='UNSUPPORTED_STATEMENT'):
        decode_product_sources(changed)
    assert not sentinel.exists()


@pytest.mark.parametrize('shadow', ['tuple = 0\n', 'def ROOT_PROOFS(): pass\n'])
def test_data_symbols_cannot_be_shadowed_by_other_python_constructs(sources, shadow):
    changed = tuple(replace(s, content=s.content+b'\n'+shadow.encode()) if s.path == SOURCES[2] else s for s in sources)
    with pytest.raises(ContractError, match='SHADOWED_CONSTRUCT|REASSIGNED_DATA'):
        decode_product_sources(changed)


def test_adapter_and_real_two_world_resolution_cold_warm(catalog, monkeypatch, record_property):
    ref = reference()
    binding = capture_candidate(ref.root, ref.python, worlds=('root', 'assessment'))
    monkeypatch.setattr(consumer_nodes, '_CACHE', {})
    calls = []
    original = consumer_nodes._run
    def counted(*args):
        calls.append(args[0])
        return original(*args)
    monkeypatch.setattr(consumer_nodes, '_run', counted)
    output = []
    for label in ('cold', 'warm'):
        before, start = len(calls), time.perf_counter()
        loaded = load_product_proofs(binding, catalog=catalog)
        result = resolve_product_proofs(loaded, (ROOT, ASSESSMENT), catalog=catalog, gate=GateLevel.T1,
            triggered_proofs=frozenset({ROOT.proof_id, ASSESSMENT.proof_id}))
        output.append(result.to_dict())
        record_property(label+'_seconds', time.perf_counter()-start)
        record_property(label+'_collection_children', len(calls)-before)
    assert output[0] == output[1] and len(calls) == 2
