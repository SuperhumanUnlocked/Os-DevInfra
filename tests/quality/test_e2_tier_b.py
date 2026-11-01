"""Actual collection, independent of catalog labels, controls E2 gate eligibility."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

from tests.catalog_fixture import replace as replace_catalog
from tests.test_revisions import init, git
from tests.process_support import install_fixture_interpreters
from tests.quality.test_tier_b import tier_catalog, MIXED, B_ONLY
from gepetto_devinfra.quality import ContractError, GateLevel, PlanLifecycle
from gepetto_devinfra.quality.catalog import PYTEST_PROVIDER
from gepetto_devinfra.quality.contracts import MemberRef, ProviderBatch
from gepetto_devinfra.quality.planner import ConsumerMap, plan_completeness_refusals
from gepetto_devinfra.quality import consumer_nodes


@pytest.fixture
def product(tmp_path):
    root = tmp_path / 'candidate'
    init(root)
    for name, text in {
        'Gepetto/__init__.py': '', 'Gepetto/tests/__init__.py': '',
        MIXED: 'import pytest\nclass TestA:\n def test_a(self): assert True\n def test_other_a(self): assert True\n@pytest.mark.tier_b\ndef test_mixed_b(): assert True\n',
        B_ONLY.partition('::')[0]: 'import pytest\n@pytest.mark.tier_b\ndef test_b(): assert True\n',
        'pytest.ini': '[pytest]\nmarkers =\n tier_b: T3 only\n',
        'pyproject.toml': '[project]\nname="e2-disposable"\nversion="0"\n',
        'uv.lock': '[[package]]\nname="pytest"\nversion="'+pytest.__version__+'"\n',
        '.gitignore': '.venv/\n__pycache__/\n*.pyc\n',
    }.items():
        path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(text)
    install_fixture_interpreters(root)
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'bound consumer collection')
    return root


def fixture_catalog(root, *, mixed=False, false_b=False):
    c = tier_catalog()
    families = []
    for family in c.families:
        if family.id == 'bounded.pytest' and mixed:
            family = replace(family, members=(replace(family.members[0], id='pytest:'+MIXED+'::TestA'),))
        if family.id == 'bounded.b' and (mixed or false_b):
            family = replace(family, members=(replace(family.members[0], id='pytest:'+MIXED+('' if false_b else '::test_mixed_b')),))
        families.append(family)
    contexts = tuple(replace(pc, required_context=replace(pc.required_context, worktree_identity=str(root),
                            interpreter_identity=str(root/'.venv/Scripts/python.exe')+'|3.14')) for pc in c.provider_contexts)
    return replace_catalog(c, families=tuple(families), provider_contexts=contexts)


def selection(c, gate, *, a=True, b=False):
    refs = tuple(MemberRef(fid, c.family(fid).members[0].id) for fid, include in
                 [('bounded.pytest', a), ('bounded.b', b)] if include)
    batches = (ProviderBatch(1, 'batch:diagnostic', PYTEST_PROVIDER, refs,
                             c.provider_context(PYTEST_PROVIDER)),) if refs else ()
    return SimpleNamespace(requested_gate=gate,
        lifecycle=PlanLifecycle.INTEGRATION if gate is GateLevel.T3 else PlanLifecycle.DEVELOPMENT,
        family_ids=('bounded.pytest','bounded.b'), triggered_family_ids=('bounded.pytest','bounded.b'), batches=batches)


def check(c, plan, file, root):
    cm = ConsumerMap(modules={'producer.py': {'production': (), 'providers': (), 'tests': (file,)}})
    return plan_completeness_refusals(plan, c, cm, iter(['producer.py']), product_root=root)


@pytest.mark.parametrize('gate', [GateLevel.T1, GateLevel.T3])
def test_real_b_only_consumer_is_deferred_only_before_t3(product, gate):
    c=fixture_catalog(product)
    assert check(c,selection(c,gate,b=gate is GateLevel.T3),B_ONLY.partition('::')[0],product)==[]
    if gate is GateLevel.T3:
        assert any('CONSUMER_NOT_RUN' in r for r in check(c,selection(c,gate,b=False),B_ONLY.partition('::')[0],product))


@pytest.mark.parametrize('gate', [GateLevel.T1, GateLevel.T3])
def test_mixed_file_requires_every_a_and_t3_b(product, gate):
    c=fixture_catalog(product,mixed=True)
    assert check(c,selection(c,gate,b=gate is GateLevel.T3),MIXED,product)==[]
    assert any('CONSUMER_NOT_RUN' in r for r in check(c,selection(c,gate,a=False,b=True),MIXED,product))
    if gate is GateLevel.T3:
        assert any('CONSUMER_NOT_RUN' in r for r in check(c,selection(c,gate,b=False),MIXED,product))


def test_partial_a_selector_cannot_stand_for_other_a_nodes(product):
    c=fixture_catalog(product,mixed=True)
    f=c.family('bounded.pytest')
    c=replace_catalog(c,families=tuple(replace(f,members=(replace(f.members[0],id='pytest:'+MIXED+'::TestA::test_a'),)) if x.id==f.id else x for x in c.families))
    assert any('test_other_a' in r for r in check(c,selection(c,GateLevel.T1),MIXED,product))


def test_false_b_label_cannot_hide_a_even_if_other_members_run(product):
    c=fixture_catalog(product,false_b=True)
    assert any('CLASSIFICATION_CONTRADICTORY' in r for r in check(c,selection(c,GateLevel.T1),MIXED,product))


def test_missing_root_is_unknown_not_b_deferral(product):
    c=fixture_catalog(product)
    assert any('CLASSIFICATION_REFUSED' in r for r in check(c,selection(c,GateLevel.T1),B_ONLY.partition('::')[0],None))


def test_real_collection_cache_is_source_and_revision_bound(product, monkeypatch):
    python=product/'.venv/Scripts/python.exe';file=B_ONLY.partition('::')[0]
    calls=[];run=consumer_nodes._run
    def counted(*args): calls.append(args[0]);return run(*args)
    monkeypatch.setattr(consumer_nodes,'_run',counted)
    first=consumer_nodes.collect_consumers(product,python,[file]);assert len(calls)==1
    assert consumer_nodes.collect_consumers(product,python,[file])==first and len(calls)==1
    with (product/file).open('a') as stream:stream.write('\ndef test_new_a(): assert True\n')
    changed=consumer_nodes.collect_consumers(product,python,[file]);assert len(calls)==2
    assert any(not n.markers for n in changed[file])
    git(product,'add','.');git(product,'commit','-m','new immutable source')
    consumer_nodes.collect_consumers(product,python,[file]);assert len(calls)==3


@pytest.mark.parametrize('fault', ['empty','partial','stale'])
def test_real_empty_partial_or_changing_collection_refuses(product, fault):
    file=B_ONLY.partition('::')[0]
    if fault=='empty': (product/file).write_text('VALUE=1\n')
    elif fault=='partial':
        (product/'conftest.py').write_text('def pytest_collection_modifyitems(items):\n items.clear()\n')
    else:
        (product/'conftest.py').write_text('from pathlib import Path\ndef pytest_collection_finish(session):\n (Path(__file__).parent/"source-drift.txt").write_text("changed")\n')
    with pytest.raises(ContractError,match='CONSUMER_COLLECTION_'):
        consumer_nodes.collect_consumers(product,product/'.venv/Scripts/python.exe',[file])


@pytest.mark.parametrize('fault', ['world','source','python','nonce','partial','empty'])
def test_collection_payload_binding_is_fail_closed(fault,tmp_path):
    file='Gepetto/tests/test_b.py';node=file+'::test_b'
    payload={'root':str(tmp_path),'python':str(Path(sys.executable).resolve()),'world':'root','source':'source',
             'nonce':'nonce','requested':[file],'errors':[],'deselected':[],'initial':[node],'nodes':{node:['tier_b']}}
    if fault in ('world','source','python','nonce'):payload[fault]='foreign'
    if fault=='partial':payload['initial'].append(file+'::missing')
    if fault=='empty':payload['initial']=[];payload['nodes']={}
    with pytest.raises(ContractError,match='CONSUMER_COLLECTION_'):
        consumer_nodes._validate(payload,root=tmp_path,python=Path(sys.executable),world='root',source='source',nonce='nonce',files=(file,))


def test_foreign_interpreter_world_refuses(product):
    # Pinned: without the world guard, collection under the foreign interpreter still
    # fails later for an unrelated reason, so a bare ContractError proved nothing.
    with pytest.raises(ContractError, match='canonical interpreter is not product-owned'):
        consumer_nodes.collect_consumers(product,Path(sys.executable),[B_ONLY.partition('::')[0]])


def test_undeclared_class_deselection_cannot_hide_a(product):
    c=fixture_catalog(product)
    plan=selection(c,GateLevel.T1)
    plan.batches=(replace(plan.batches[0],deselected_selectors=(MIXED+'::TestA::test_other_a',)),)
    assert any('test_other_a' in r for r in check(c,plan,MIXED,product))


def test_wrong_provider_world_cannot_cover_root_consumer(product):
    c=fixture_catalog(product);plan=selection(c,GateLevel.T3,b=True)
    plan.batches=(replace(plan.batches[0],provider='pytest_assessment'),)
    assert any('CONSUMER_NOT_RUN' in r for r in check(c,plan,B_ONLY.partition('::')[0],product))


def test_ignored_consumer_source_is_not_cacheable(product):
    file=B_ONLY.partition('::')[0]
    git(product,'rm','--cached',file)
    with (product/'.gitignore').open('a') as stream:stream.write(file+'\n')
    with pytest.raises(ContractError,match='UNBOUND_SOURCE'):
        consumer_nodes.collect_consumers(product,product/'.venv/Scripts/python.exe',[file])


def test_collection_timeout_kills_its_spawned_child_tree(product,tmp_path,monkeypatch):
    import os,time,psutil
    pidfile=tmp_path/'collector-child.pid'
    (product/'conftest.py').write_text(
        'import subprocess,sys,time,os\nfrom pathlib import Path\n'
        'def pytest_sessionstart(session):\n'
        ' child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)","e2-timeout-child"],creationflags=0x08000000 if os.name=="nt" else 0)\n'
        f' Path({str(pidfile)!r}).write_text(str(child.pid))\n'
        ' time.sleep(60)\n')
    monkeypatch.setattr(consumer_nodes,'COLLECTION_TIMEOUT',2)
    start=time.monotonic()
    with pytest.raises(ContractError,match='CONSUMER_COLLECTION_TIMEOUT'):
        consumer_nodes.collect_consumers(product,product/'.venv/Scripts/python.exe',[B_ONLY.partition('::')[0]])
    assert time.monotonic()-start<15
    assert pidfile.is_file(), 'negative probe must actually spawn the descendant'
    assert not psutil.pid_exists(int(pidfile.read_text()))
