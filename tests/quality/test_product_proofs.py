"""Committed B-2 data, actual collection, and independent admission policy."""
from dataclasses import replace
import ast
import json
import time

import pytest

from gepetto_devinfra.quality import ContractError, ExecutionContext, GateLevel, MemberRole, PrivilegeLevel, representative_catalog
from gepetto_devinfra.quality import consumer_nodes
from gepetto_devinfra.quality.product_proofs import (
    SOURCES, decode_product_sources, load_product_proofs, resolve_product_proofs,
    _validate_node_file,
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
    assert len(records) == 144 and len({r.proof_id for r in records}) == 144
    assert loaded.counts() == {'active': 129, 'disputed': 3, 'owner_open': 1, 'policy': 11}
    assert sum(r.status == 'active' for r in records) == 130
    assert sum(r.status != 'policy' for r in records) == 133
    assert sum(r.world == 'assessment' for r in records) == 9
    assert sum(len(r.evidence_associations[0].selectors) for r in records) == 226
    expected = {
        SOURCES[1]+'::TRANSPORT_DIFFERENCES+REGISTER_COMPLETENESS': 35,
        SOURCES[1]+'::AGREEMENTS': 18, SOURCES[2]+'::ROOT_PROOFS': 60,
        SOURCES[3]+'::ASSESSMENT_PROOFS': 9, SOURCES[4]+'::LIVE_PROPERTIES': 11,
        SOURCES[4]+'::PROOFS': 7, SOURCES[5]+'::PROOFS': 3, SOURCES[6]+'::PROOFS': 1,
    }
    assert loaded.carrier_counts() == expected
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
    assert all(p.nodes or p.node_files for p in loaded.physical)
    suites = [f for p in loaded.physical for f in p.node_files]
    assert len(suites) == 4 and all(f.testcase_collection is None for f in suites)


@pytest.mark.parametrize('policy', [ROOT, ASSESSMENT], ids=['root', 'assessment'])
def test_real_unambiguous_property_resolves_under_explicit_dev_infra_policy(loaded, catalog, policy):
    result = resolve_product_proofs(loaded, (policy,), catalog=catalog, gate=GateLevel.T1,
                                   triggered_proofs=frozenset({policy.proof_id}))
    nodes = result.proofs[0].legs[0].nodes
    # Non-vacuity for the all() below, deliberately not a count: a pinned real-product
    # node count only tracks product test edits (8327e3b1 moved 55 -> 54); resolver
    # node loss is pinned on controlled fixtures in test_semantic_resolver.py.
    assert nodes
    assert all(n.world == policy.world and n.member.role is MemberRole.WIRING for n in nodes)
    assert result.to_dict()['execution_authority'] == 'none'


@pytest.mark.parametrize('state', ['policy', 'disputed', 'owner_open'])
def test_retained_nonactive_records_cannot_be_admitted_even_via_core(loaded, catalog, state):
    records = [r for r in loaded.declarations.records if ('owner_open' if r.owner is None else r.status) == state]
    for record in records:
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


NEW_CARRIERS = [(SOURCES[1], 'AGREEMENTS', 'S1.adapters.channel_behaviour'),
                (SOURCES[5], 'PROOFS', 'config.env.direct_reads_registered'),
                (SOURCES[4], 'PROOFS', 'Epoptis.real_observation.cache_is_real'),
                (SOURCES[6], 'PROOFS', 'EC.ui.external_consumers')]


@pytest.mark.parametrize('path,name,first_id', NEW_CARRIERS)
@pytest.mark.parametrize('fault', ['empty', 'duplicate'])
def test_new_carriers_refuse_empty_or_duplicate_data(sources, path, name, first_id, fault):
    if fault == 'duplicate':
        changed = alter(sources, path, first_id, 'EC.contracts.R1')
    else:
        source = next(s for s in sources if s.path == path)
        text = source.content.decode('utf-8-sig')
        node = next(n for n in ast.parse(text).body if isinstance(n, (ast.Assign, ast.AnnAssign))
                    and (n.target.id if isinstance(n, ast.AnnAssign) else n.targets[0].id) == name)
        value = ast.get_source_segment(text, node.value)
        changed = alter(sources, path, value, '()')
    with pytest.raises(ContractError, match='CARRIER_EMPTY|DUPLICATE_ID'):
        decode_product_sources(changed)


def test_starred_tuple_bindings_refuse_incompatible_arity(sources):
    changed = alter(sources, SOURCES[2], 'for key, prop, sels in (', 'for key, prop in (')
    with pytest.raises(ContractError, match='UNSUPPORTED_TARGET'):
        decode_product_sources(changed)


def test_unrelated_ui_executable_assignment_is_never_run(sources, tmp_path):
    sentinel = tmp_path/'not-imported'
    changed = alter(sources, SOURCES[6], 'ROOT = Path(__file__).resolve().parents[4]',
        f"ROOT = __import__('pathlib').Path({str(sentinel)!r}).write_text('executed')")
    assert len(decode_product_sources(changed)) == 144
    assert not sentinel.exists()


@pytest.mark.parametrize('fault', ['missing', 'no_case_token', 'case_selector', 'escape'])
def test_node_physical_boundary_refuses_invalid_files(tmp_path, fault):
    path = tmp_path/'test.js';path.write_text("test('real', () => {});\n")
    selector = 'test.js'
    if fault == 'missing':path.unlink()
    elif fault == 'no_case_token':path.write_text('module.exports = {};\n')
    elif fault == 'case_selector':selector += '::imaginary'
    else:selector = '../outside.js'
    with pytest.raises(ContractError, match='NODE_FILE_INVALID|NODE_SOURCE_HAS_NO_CASE_TOKEN'):
        _validate_node_file(tmp_path, selector)


def test_node_source_validation_cannot_manufacture_pytest_or_testcase_evidence(loaded, catalog):
    record = next(r for r in loaded.declarations.records if any(s.endswith('.js')
                  for s in r.evidence_associations[0].selectors))
    physical = next(p for p in loaded.physical if p.proof_id == record.proof_id)
    assert not physical.nodes and physical.node_files
    required = ProofObligation(record.proof_id, record.property, record.owner, record.world,
                              (RequiredLeg('evidence', MemberRole.ORACLE),))
    with pytest.raises(ContractError, match='PROVIDER_RESOLUTION_UNMEASURED'):
        resolve_product_proofs(loaded, (required,), catalog=catalog, gate=GateLevel.T3)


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


@pytest.mark.parametrize('required', ['none', 'register', 'evidence'])
def test_real_product_identity_equals_the_original_walk(binding, loaded, required):
    from tests.quality.test_semantic_resolver import original_source_identity
    files = {'none': (), 'register': SOURCES, 'evidence': tuple(sorted(
        {s.partition('::')[0] for r in loaded.declarations.records
         for s in r.evidence_associations[0].selectors if s.partition('::')[0].endswith('.py')}))}[required]
    assert (consumer_nodes.source_identity(binding.root, files)
            == original_source_identity(binding.root, files) == binding.source_identity)
