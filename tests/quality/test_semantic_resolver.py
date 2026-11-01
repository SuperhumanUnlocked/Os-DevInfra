"""Synthetic adapters and real collection; no product register format or gate."""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
from types import SimpleNamespace

import pytest

from gepetto_devinfra.quality import (
    ContractError, EvidencePlan, ExecutionContext, GateLevel, MemberRole,
    PrivilegeLevel, representative_catalog,
)
from gepetto_devinfra.quality import consumer_nodes
from gepetto_devinfra.quality.execution import ExecutionReceipt
from gepetto_devinfra.quality.semantic_resolver import (
    EvidenceAssociation, ProofDeclaration, ProofObligation, RequiredLeg,
    capture_candidate, read_declarations, resolve_semantic_evidence,
)
from tests.process_support import install_fixture_interpreters
from tests.test_revisions import git, init


ROOT_TEST = 'Gepetto/M2/tests/test_shadow.py'
ASSESSMENT_TEST = 'Gepetto/E3/assessment/tests/test_shadow.py'
SOURCE = 'fixture-declarations.json'  # Self-test wire only; not a maintained register.


@pytest.fixture
def product(tmp_path, monkeypatch):
    config = tmp_path / 'empty.gitconfig'
    config.write_text('')
    for key in list(os.environ):
        if key.startswith('GIT_'):
            monkeypatch.delenv(key)
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    root = tmp_path / 'product'
    init(root)
    git(root, 'config', 'core.hooksPath', str(tmp_path / 'no-hooks'))
    source = {
        'Gepetto/__init__.py': '',
        ROOT_TEST: '''import pytest
def test_a(): assert True
def test_counterexample(): assert True
class TestInherited:
 pytestmark = pytest.mark.tier_b
 @pytest.mark.parametrize('value', [1, 2])
 def test_b(self, value): assert value
@pytest.mark.process
def test_process(): assert True
@pytest.mark.live
def test_live(): assert True
@pytest.mark.tier_b
@pytest.mark.process
def test_b_process(): assert True
''',
        ASSESSMENT_TEST: '''import pytest
@pytest.mark.parametrize('value', [1, 2])
def test_assessment(value): assert value
''',
        'Gepetto/EC/file_service/tests/test_shadow_consumer.py': 'def test_consumes(): assert True\n',
        'pytest.ini': '[pytest]\nmarkers =\n tier_b: T3 only\n process: triggered process\n live: triggered live\n',
        '.gitignore': '.venv/\n**/.venv/\n__pycache__/\n*.pyc\n',
        SOURCE: '[]',
    }
    for world in ['', 'Gepetto/E3/assessment/']:
        source[world+'pyproject.toml'] = '[project]\nname="shadow-fixture"\nversion="0"\n'
        source[world+'uv.lock'] = '[[package]]\nname="pytest"\nversion="'+pytest.__version__+'"\n'
    for name, content in source.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    install_fixture_interpreters(root)
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'synthetic source for shadow resolution')
    return root


def catalog(root):
    return representative_catalog(ExecutionContext(
        lane_id='9', worktree_identity=str(root), privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=str(root/'.venv/Scripts/python.exe')+'|3.14',
        execution_owner='EX2', serialized=False))


def association(key='positive', selector=ROOT_TEST+'::test_a', **hints):
    return EvidenceAssociation(key, (selector,), **hints)


def declaration(*associations, proof_id='fixture.identity', property='Fixture identity is preserved',
                owner='M2', world='root'):
    return ProofDeclaration(proof_id, property, owner, world, associations or (association(),))


def obligation(record, *legs, **policy):
    return ProofObligation(record.proof_id, record.property, record.owner, record.world,
                           legs or (RequiredLeg('positive', MemberRole.ORACLE),), **policy)


def load(root, *records):
    rows = [dict(proof_id=r.proof_id, property=r.property, owner=r.owner, world=r.world,
                 evidence_associations=[dict(key=a.key, selectors=a.selectors,
                     proposed_role=a.proposed_role.value if a.proposed_role else None,
                     proposed_tier_b=a.proposed_tier_b) for a in r.evidence_associations]) for r in records]
    (root/SOURCE).write_text(json.dumps(rows))
    binding = capture_candidate(root, root/'.venv/Scripts/python.exe', worlds=('root', 'assessment'))
    def decode(sources):
        assert len(sources) == 1 and sources[0].path == SOURCE
        return [ProofDeclaration(r['proof_id'], r['property'], r['owner'], r['world'], tuple(
            EvidenceAssociation(a['key'], tuple(a['selectors']),
                MemberRole(a['proposed_role']) if a['proposed_role'] else None,
                a['proposed_tier_b']) for a in r['evidence_associations']))
            for r in json.loads(sources[0].content)]
    return read_declarations(binding, (SOURCE,), decode)


def resolve(root, bundle, *requirements, gate=GateLevel.T1, triggered=frozenset()):
    return resolve_semantic_evidence(bundle, requirements, catalog=catalog(root), gate=gate,
                                     triggered_proofs=triggered)


def test_root_multiple_nodes_and_inherited_b_markers_use_actual_collection(product):
    record = declaration(association(selector=ROOT_TEST+'::test_a'),
                         association('shape', ROOT_TEST+'::TestInherited'))
    required = obligation(record, RequiredLeg('positive', MemberRole.ORACLE),
                           RequiredLeg('shape', MemberRole.WIRING))
    bundle = load(product, record)
    t1 = resolve(product, bundle, required)
    a, b = t1.proofs[0].legs
    assert len(a.nodes) == 1 and a.nodes[0].eligible
    assert len(b.nodes) == 2
    assert all(n.markers >= {'tier_b'} and not n.eligible and n.deferred_by == ('tier_b',) for n in b.nodes)
    assert all(n.member.deselected_markers == ('tier_b',) for n in b.nodes)
    t3 = resolve(product, bundle, required, gate=GateLevel.T3)
    assert all(n.eligible for leg in t3.proofs[0].legs for n in leg.nodes)


def test_assessment_resolution_uses_its_real_interpreter_world(product):
    record = declaration(association(selector=ASSESSMENT_TEST), owner='E3', world='assessment')
    result = resolve(product, load(product, record), obligation(record))
    nodes = result.proofs[0].legs[0].nodes
    assert len(nodes) == 2
    assert all(n.world == 'assessment' and n.member.provider == 'pytest_assessment'
               and n.member.id.startswith('pytest-assessment:') and n.eligible for n in nodes)


def test_two_worlds_resolve_together_without_collapsing_identity(product):
    root = declaration()
    assessment = declaration(association(selector=ASSESSMENT_TEST),
        proof_id='fixture.assessment', property='Assessment projection is preserved',
        owner='E3', world='assessment')
    result = resolve(product, load(product, root, assessment), obligation(root), obligation(assessment))
    assert {(n.world, n.member.provider) for p in result.proofs for leg in p.legs for n in leg.nodes} == {
        ('root', 'pytest'), ('assessment', 'pytest_assessment')}


def test_compatible_obligations_can_share_a_node_without_duplicating_its_identity(product):
    first = declaration()
    second = declaration(proof_id='fixture.consumer', property='Fixture consumer preserves identity')
    result = resolve(product, load(product, first, second), obligation(first), obligation(second))
    assert len(result.proofs) == 2
    assert {n.nodeid for p in result.proofs for l in p.legs for n in l.nodes} == {ROOT_TEST+'::test_a'}


def test_required_positive_and_negative_legs_are_distinct(product):
    record = declaration(association(), association('negative', ROOT_TEST+'::test_counterexample'))
    required = obligation(record, RequiredLeg('positive', MemberRole.ORACLE),
                          RequiredLeg('negative', MemberRole.NON_VACUITY))
    result = resolve(product, load(product, record), required)
    assert {leg.role for leg in result.proofs[0].legs} == {MemberRole.ORACLE, MemberRole.NON_VACUITY}
    # Product cannot use the same positive node as its independent counterexample.
    false = replace(record, evidence_associations=(association(), association('negative')))
    with pytest.raises(ContractError, match='INDEPENDENCE_VIOLATION'):
        resolve(product, load(product, false), required)


def test_foreign_owner_wiring_requires_its_explicit_independent_leg(product):
    record = declaration(association(), association('consumer',
        'Gepetto/EC/file_service/tests/test_shadow_consumer.py'))
    required = obligation(record, RequiredLeg('positive', MemberRole.ORACLE),
        RequiredLeg('consumer', MemberRole.WIRING, evidence_owner='S1', independent_of=('positive',)))
    result = resolve(product, load(product, record), required)
    assert result.proofs[0].legs[1].nodes[0].member.role is MemberRole.WIRING
    false = replace(record, evidence_associations=(association(), association('consumer')))
    # A same-owner wiring leg is allowed only when policy explicitly says so;
    # it still cannot substitute the oracle's identical node for independence.
    same_owner = replace(required, legs=(required.legs[0], replace(required.legs[1], evidence_owner='M2')))
    with pytest.raises(ContractError, match='INDEPENDENCE_VIOLATION'):
        resolve(product, load(product, false), same_owner)


@pytest.mark.parametrize('selector', ['../test_x.py', '/test_x.py', 'Gepetto/M2/tests',
                                     'Gepetto/M2/tests/*.py', ROOT_TEST+'::'])
def test_association_cannot_escape_or_replace_a_proof_by_a_folder(selector):
    with pytest.raises(ContractError, match='SELECTOR_INVALID'):
        association(selector=selector)


@pytest.mark.parametrize('missing', ['property', 'oracle', 'wiring', 'non_vacuity'])
def test_missing_mandatory_property_or_last_role_refuses(product, missing):
    record = declaration(association(), association('consumer', ROOT_TEST+'::TestInherited'),
                         association('negative', ROOT_TEST+'::test_counterexample'))
    required = obligation(record, RequiredLeg('positive', MemberRole.ORACLE),
                          RequiredLeg('consumer', MemberRole.WIRING),
                          RequiredLeg('negative', MemberRole.NON_VACUITY))
    if missing == 'property':
        provided = replace(record, proof_id='fixture.other', property='Another property')
    else:
        key = {'oracle': 'positive', 'wiring': 'consumer', 'non_vacuity': 'negative'}[missing]
        provided = replace(record, evidence_associations=tuple(a for a in record.evidence_associations if a.key != key))
    with pytest.raises(ContractError, match='PROPERTY_MISSING|REQUIRED_LEGS_MISMATCH'):
        resolve(product, load(product, provided), required)


@pytest.mark.parametrize('fault', ['property', 'owner', 'world', 'unknown_owner', 'unknown_world', 'physical_owner', 'physical_world', 'role'])
def test_product_metadata_cannot_weaken_authority(product, fault):
    record = declaration()
    required = obligation(record)
    replacements = dict(property=dict(property='A weaker property'), owner=dict(owner='S1'),
                        world=dict(world='assessment'), unknown_owner=dict(owner='unknown'),
                        unknown_world=dict(world='unknown'))
    if fault in replacements:
        record = replace(record, **replacements[fault])
    elif fault == 'physical_owner':
        required = replace(required, legs=(RequiredLeg('positive', MemberRole.ORACLE, evidence_owner='S1'),))
    elif fault == 'physical_world':
        record = replace(record, evidence_associations=(association(selector=ASSESSMENT_TEST),))
    else:
        record = replace(record, evidence_associations=(association(proposed_role=MemberRole.DIAGNOSTIC),))
    with pytest.raises(ContractError, match='SEMANTIC_'):
        resolve(product, load(product, record), required)


@pytest.mark.parametrize('kind', ['duplicate_id', 'duplicate_property', 'empty', 'empty_associations'])
def test_declaration_identity_and_nonempty_rules(product, kind):
    record = declaration()
    with pytest.raises(ContractError):
        if kind == 'duplicate_id':load(product, record, record)
        elif kind == 'duplicate_property':load(product, record, replace(record, proof_id='fixture.alias'))
        elif kind == 'empty':load(product)
        else:replace(record, evidence_associations=())


@pytest.mark.parametrize('hint', [True, False])
def test_false_tier_hint_cannot_reclassify_mixed_collection(product, hint):
    record = declaration(association(selector=ROOT_TEST, proposed_tier_b=hint))
    with pytest.raises(ContractError, match='TIER_CONTRADICTS_COLLECTION'):
        resolve(product, load(product, record), obligation(record))


def test_mixed_association_is_split_into_actual_per_node_a_b_members(product):
    record = declaration(association(selector=ROOT_TEST))
    bundle = load(product, record)
    for gate in (GateLevel.T1, GateLevel.T2):
        result = resolve(product, bundle, obligation(record), gate=gate, triggered=frozenset({record.proof_id}))
        nodes = result.proofs[0].legs[0].nodes
        assert {n.nodeid for n in nodes if n.eligible} == {
            ROOT_TEST+'::test_a', ROOT_TEST+'::test_counterexample', ROOT_TEST+'::test_process', ROOT_TEST+'::test_live'}
        assert all(bool(n.member.deselected_markers and 'tier_b' in n.member.deselected_markers)
                   == ('tier_b' in n.markers) for n in nodes)
    t3 = resolve(product, bundle, obligation(record), gate=GateLevel.T3, triggered=frozenset({record.proof_id}))
    assert all(n.eligible for n in t3.proofs[0].legs[0].nodes)


@pytest.mark.parametrize('gate', tuple(GateLevel))
def test_live_process_and_b_mixed_markers_retain_d24_d26(product, gate):
    record = declaration(association(selector=ROOT_TEST+'::test_b_process'))
    bundle = load(product, record)
    required = obligation(record)
    untriggered = resolve(product, bundle, required, gate=gate).proofs[0].legs[0].nodes[0]
    assert not untriggered.eligible and 'process' in untriggered.deferred_by
    triggered = resolve(product, bundle, required, gate=gate, triggered=frozenset({record.proof_id})).proofs[0].legs[0].nodes[0]
    assert triggered.eligible == (gate is GateLevel.T3)
    assert triggered.deferred_by == (() if gate is GateLevel.T3 else ('tier_b',))


def test_dev_infra_gate_policy_cannot_be_overridden_by_product_a_hint(product):
    record = declaration(association(proposed_tier_b=False))
    required = obligation(record, gates=(GateLevel.T3,))
    result = resolve(product, load(product, record), required)
    node = result.proofs[0].legs[0].nodes[0]
    assert not node.eligible and node.deferred_by == ('obligation_gate',)


def test_b_only_proof_is_deferred_not_a_fabricated_a_pass(product):
    record = declaration(association(selector=ROOT_TEST+'::TestInherited', proposed_tier_b=True))
    bundle = load(product, record)
    for gate in GateLevel:
        result = resolve(product, bundle, obligation(record), gate=gate)
        nodes = result.proofs[0].legs[0].nodes
        assert len(nodes) == 2 and all(n.eligible == (gate is GateLevel.T3) for n in nodes)
        assert result.to_dict()['execution_authority'] == 'none'


@pytest.mark.parametrize('fault', ['empty_selector', 'empty_module', 'partial_collection'])
def test_actual_empty_and_partial_collection_refuse(product, fault):
    record = declaration()
    if fault == 'empty_selector':
        record = declaration(association(selector=ROOT_TEST+'::MissingTest'))
    elif fault == 'empty_module':
        (product/ROOT_TEST).write_text('VALUE = 1\n')
    else:
        (product/'conftest.py').write_text('def pytest_collection_modifyitems(items):\n items.pop()\n')
        git(product, 'add', 'conftest.py')
    with pytest.raises(ContractError, match='EVIDENCE_EMPTY|CONSUMER_COLLECTION_'):
        resolve(product, load(product, record), obligation(record))


@pytest.mark.parametrize('fault', ['source', 'revision', 'interpreter', 'world_lock', 'foreign_catalog'])
def test_stale_source_and_wrong_environment_refuse(product, fault, tmp_path):
    record = declaration()
    bundle = load(product, record)
    if fault == 'source':(product/ROOT_TEST).write_text('def test_replacement(): pass\n')
    elif fault == 'revision':git(product, 'commit', '--allow-empty', '-m', 'new source identity')
    elif fault == 'interpreter':
        cfg = product/'.venv/pyvenv.cfg';cfg.write_text(cfg.read_text()+'\nchanged = true\n')
    elif fault == 'world_lock':
        lock = product/'Gepetto/E3/assessment/uv.lock';lock.write_text(lock.read_text()+'\n# drift\n')
    else:
        foreign = catalog(product)
        contexts = tuple(replace(pc, required_context=replace(pc.required_context, worktree_identity=str(tmp_path/'foreign')))
                         for pc in foreign.provider_contexts)
        foreign = replace(foreign, provider_contexts=contexts)
        with pytest.raises(ContractError, match='CATALOG_WORLD_MISMATCH'):
            resolve_semantic_evidence(bundle, (obligation(record),), catalog=foreign, gate=GateLevel.T1)
        return
    with pytest.raises(ContractError, match='SOURCE_CHANGED|WORLD_CHANGED'):
        resolve(product, bundle, obligation(record))


def test_resolver_result_is_not_a_gate_plan_or_accepted_receipt(product):
    record = declaration()
    result = resolve(product, load(product, record), obligation(record))
    diagnostic = result.to_dict()
    assert diagnostic['diagnostic_only'] and diagnostic['execution_authority'] == 'none'
    for contract in (EvidencePlan, ExecutionReceipt):
        with pytest.raises(ContractError):
            contract.from_dict(diagnostic)


def test_test_rename_uses_new_product_association_and_unchanged_obligation(product):
    record = declaration()
    required = obligation(record)
    old = load(product, record)
    assert resolve(product, old, required).proofs[0].legs[0].nodes[0].nodeid.endswith('::test_a')
    source = product/ROOT_TEST
    source.write_text(source.read_text().replace('def test_a():', 'def test_renamed():'))
    changed = replace(record, evidence_associations=(association(selector=ROOT_TEST+'::test_renamed'),))
    with pytest.raises(ContractError, match='SOURCE_CHANGED'):
        resolve(product, old, required)
    result = resolve(product, load(product, changed), required)
    assert result.proofs[0].proof_id == required.proof_id
    assert result.proofs[0].legs[0].nodes[0].nodeid == ROOT_TEST+'::test_renamed'


def test_adapter_cannot_publish_a_result_from_a_source_changed_during_read(product):
    record = declaration()
    bundle = load(product, record)
    def changed_source(sources):
        (product/SOURCE).write_bytes(sources[0].content+b'\n')
        return [record]
    with pytest.raises(ContractError, match='SOURCE_CHANGED'):
        read_declarations(bundle.binding, (SOURCE,), changed_source)


def test_cold_and_warm_resolution_use_the_same_actual_nodes(product, monkeypatch, record_property):
    import time
    record = declaration()
    bundle = load(product, record)
    calls = []
    original = consumer_nodes._run
    def counted(*args):
        calls.append(args[0])
        return original(*args)
    monkeypatch.setattr(consumer_nodes, '_run', counted)
    results = []
    for label in ('cold', 'warm'):
        before = len(calls)
        start = time.perf_counter()
        result = resolve(product, bundle, obligation(record))
        results.append(result.to_dict())
        record_property(label+'_seconds', time.perf_counter()-start)
        record_property(label+'_collection_children', len(calls)-before)
    assert results[0] == results[1] and len(calls) == 1


def original_source_identity(root, required=()):
    """The walk before BL-178 WO-1f-A, verbatim: value oracle for the faster one."""
    from gepetto_devinfra.revisions import _git_environment
    root = Path(root).resolve()
    def git(*args):
        result = subprocess.run(['git', '--no-replace-objects', '-C', str(root), *args],
                                env=_git_environment(), capture_output=True, timeout=10)
        if result.returncode:
            raise ContractError('CONSUMER_COLLECTION_SOURCE: Git identity unavailable')
        return result.stdout
    if Path(git('rev-parse', '--show-toplevel').decode().strip()).resolve() != root:
        raise ContractError('CONSUMER_COLLECTION_SOURCE: exact product root required')
    digest = hashlib.sha256(git('rev-parse', 'HEAD') + git('ls-files', '--stage', '-z'))
    names = sorted(set(git('ls-files', '-z', '--cached', '--others', '--exclude-standard').decode().split('\0')) - {''})
    inputs = set(required)
    inputs.update(name for name in ('pytest.ini', 'pyproject.toml', 'setup.cfg', 'tox.ini')
                  if (root / name).exists())
    for name in required:
        parent = (root / name).parent
        while parent.is_relative_to(root):
            if (parent / 'conftest.py').exists():
                inputs.add((parent / 'conftest.py').relative_to(root).as_posix())
            if parent == root: break
            parent = parent.parent
    if not inputs <= set(names):
        raise ContractError('CONSUMER_COLLECTION_UNBOUND_SOURCE: ' + ', '.join(sorted(inputs - set(names))))
    for name in names:
        path = root / name
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ContractError('CONSUMER_COLLECTION_SOURCE: unsafe source path ' + name)
        digest.update(name.encode() + b'\0')
        digest.update(hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b'<missing>')
    return digest.hexdigest()


def outcome(call):
    try:
        return ('value', call())
    except (ContractError, OSError) as error:
        return (type(error).__name__, str(error))


# Expected kind per case keeps the equality non-vacuous: refusals stay refusals.
WALK_CASES = {'plain': 'value', 'untracked': 'value', 'symlink': 'ContractError',
              'reparse_leaf': 'value', 'junction_inside': 'value', 'junction_escape': 'ContractError',
              'missing': 'value', 'unreadable': 'PermissionError'}


@pytest.mark.parametrize('case', WALK_CASES)
def test_faster_walk_keeps_the_original_value_or_refusal(product, case, tmp_path, monkeypatch):
    target, cleanup = product/ROOT_TEST, []
    if case == 'untracked':
        (product/'Gepetto/notes.txt').write_text('untracked\n')
    elif case == 'symlink':
        (tmp_path/'outside.py').write_text('')
        try:
            os.symlink(tmp_path/'outside.py', product/'Gepetto/linked.py')
        except OSError:
            # Hosts without symlink privilege: both walks see an emulated link entry.
            lstat, is_symlink = os.lstat, Path.is_symlink
            monkeypatch.setattr(os, 'lstat', lambda path, *a, **k: SimpleNamespace(
                st_mode=stat.S_IFLNK | 0o777, st_file_attributes=0) if Path(path) == target else lstat(path, *a, **k))
            monkeypatch.setattr(Path, 'is_symlink', lambda self: self == target or is_symlink(self))
    elif case == 'reparse_leaf':
        # A file reparse point needs the same privilege; it must fall back, not refuse.
        lstat = os.lstat
        def reparse(path, *a, **k):
            info = lstat(path, *a, **k)
            if Path(path) != target:
                return info
            return SimpleNamespace(st_mode=info.st_mode,
                                   st_file_attributes=info.st_file_attributes | stat.FILE_ATTRIBUTE_REPARSE_POINT)
        monkeypatch.setattr(os, 'lstat', reparse)
    elif case.startswith('junction'):
        import _winapi
        destination = product/'Gepetto/M2' if case == 'junction_inside' else tmp_path/'outside'
        (destination/'tests').mkdir(parents=True, exist_ok=True)
        (destination/'tests/escaped.py').write_text('')
        _winapi.CreateJunction(str(destination), str(product/'Gepetto/linked'))
        cleanup.append(lambda: os.rmdir(product/'Gepetto/linked'))
    elif case == 'missing':
        target.unlink()
    elif case == 'unreadable':
        # Read-data only: under an OWNER RIGHTS ACE a full (R) deny also takes READ_CONTROL,
        # and the ACE could then no longer be removed.
        subprocess.run(['icacls', str(target), '/deny', '*S-1-1-0:(RD)'], check=True, capture_output=True)
        cleanup.append(lambda: subprocess.run(['icacls', str(target), '/remove:d', '*S-1-1-0'],
                                              check=True, capture_output=True))
    try:
        expected = outcome(lambda: original_source_identity(product, (ROOT_TEST,)))
        actual = outcome(lambda: consumer_nodes.source_identity(product, (ROOT_TEST,)))
    finally:
        for undo in cleanup:
            undo()
    assert actual == expected and expected[0] == WALK_CASES[case]


SOURCE_DRIFT = {
    'modified': lambda root: (root/ROOT_TEST).write_text('def test_a(): assert True\n'),
    'untracked_added': lambda root: (root/'Gepetto/added_note.txt').write_text('new\n'),
    'deleted': lambda root: (root/'Gepetto/EC/file_service/tests/test_shadow_consumer.py').unlink(),
}


@pytest.mark.parametrize('verified', [False, True], ids=['own_before', 'caller_before'])
@pytest.mark.parametrize('drift', SOURCE_DRIFT)
def test_source_change_during_world_collection_still_refuses(product, monkeypatch, drift, verified):
    monkeypatch.setattr(consumer_nodes, '_CACHE', {})
    run = consumer_nodes._run
    def drifting(*args):
        run(*args)
        SOURCE_DRIFT[drift](product)
    monkeypatch.setattr(consumer_nodes, '_run', drifting)
    state = consumer_nodes._source_state(product, (ROOT_TEST,)) if verified else None
    with pytest.raises(ContractError, match='CONSUMER_COLLECTION_SOURCE_CHANGED'):
        consumer_nodes.collect_consumers(product, product/'.venv/Scripts/python.exe', (ROOT_TEST,),
                                         verified_source=state)


@pytest.mark.parametrize('drift', SOURCE_DRIFT)
def test_source_change_after_the_last_world_check_refuses_at_the_end(product, monkeypatch, drift):
    monkeypatch.setattr(consumer_nodes, '_CACHE', {})
    python = product/'.venv/Scripts/python.exe'
    consumer_nodes.collect_consumers(product, python, (ROOT_TEST,))
    calls, world_identity = [], consumer_nodes._world_identity
    def drifting(binding):
        calls.append(binding)
        if len(calls) == 2:
            SOURCE_DRIFT[drift](product)
        return world_identity(binding)
    monkeypatch.setattr(consumer_nodes, '_world_identity', drifting)
    with pytest.raises(ContractError, match='CONSUMER_COLLECTION_SOURCE_CHANGED'):
        consumer_nodes.collect_consumers(product, python, (ROOT_TEST,))
    # Cache hit: key + world check only, so no checkpoint but the end one saw the change.
    assert len(calls) == 2


@pytest.mark.parametrize('moment', ['before_resolve', 'during_collection', 'unbound_selector'])
def test_resolver_source_refusals_are_unchanged(product, monkeypatch, moment):
    monkeypatch.setattr(consumer_nodes, '_CACHE', {})
    record, expected = declaration(), {'before_resolve': 'SEMANTIC_SOURCE_CHANGED',
                                       'during_collection': 'CONSUMER_COLLECTION_SOURCE_CHANGED'}.get(moment)
    if moment == 'unbound_selector':
        ignored = 'Gepetto/M2/tests/test_ignored.py'
        (product/'.gitignore').write_text((product/'.gitignore').read_text() + ignored + '\n')
        (product/ignored).write_text('def test_a(): assert True\n')
        record = declaration(association(selector=ignored+'::test_a'))
        expected = 'CONSUMER_COLLECTION_UNBOUND_SOURCE: ' + ignored
    bundle = load(product, record)
    if moment == 'before_resolve':
        SOURCE_DRIFT['modified'](product)
    elif moment == 'during_collection':
        run = consumer_nodes._run
        def drifting(*args):
            run(*args)
            SOURCE_DRIFT['untracked_added'](product)
        monkeypatch.setattr(consumer_nodes, '_run', drifting)
    with pytest.raises(ContractError, match=expected):
        resolve(product, bundle, obligation(record))
