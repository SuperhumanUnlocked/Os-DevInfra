"""Candidate oracle guards select verified activation or an existing run binding."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from gepetto_devinfra import revisions
from tests import process_support
from tests.test_revisions import candidate, git
from tests.test_run_bindings import state


def _catalog(context):
    from gepetto_devinfra.quality.catalog import EvidenceCatalog, ProviderContext
    from gepetto_devinfra.quality.contracts import (
        EvidenceFamily, EvidenceMember, EvidenceCategory, ObservationScope,
        EdgeQuality, MemberRole, MemberDerivation,
    )
    from gepetto_devinfra.quality.repository_policy import RepositorySelector, PRODUCT, DEVINFRA
    selector = 'tests/test_candidate_oracle.py'
    member = EvidenceMember('pytest:' + selector, 'pytest', MemberRole.ORACLE,
                            MemberDerivation.INDEPENDENT, True)
    family = EvidenceFamily(1, 'fixture.candidate_oracle',
        'The oracle reads the explicit candidate through the verified export guard.',
        'fixture', EvidenceCategory.PRODUCT, ObservationScope.NOT_ASSESSED,
        ('oracle-input.txt',), EdgeQuality.DERIVABLE_COMPLETE, None, True, False, (member,))
    rows = (RepositorySelector(family.id, 'trigger', 'oracle-input.txt', PRODUCT, 'oracle-input.txt'),
            RepositorySelector(family.id, 'member', member.id, DEVINFRA, selector, (selector,)))
    return EvidenceCatalog(2, (family,), (ProviderContext('pytest', context),), (),
                           repository_selectors=rows)


@pytest.fixture
def oracle_case(candidate):
    source, _, product, common, payload = candidate
    # Copy only into the disposable Git source; the real export builder and guards run unchanged.
    for name in ('gepetto_devinfra', 'tests', 'docs'):
        shutil.copytree(process_support._FIXTURE_SOURCE / name, source / name, dirs_exist_ok=True)
    for path in (process_support._FIXTURE_SOURCE / 'tools').iterdir():
        if path.is_file():
            shutil.copyfile(path, source / 'tools' / path.name)
    (source / '.gitattributes').write_text('* text=auto eol=lf\n', encoding='utf-8')
    (source / 'tests/test_candidate_oracle.py').write_text(
        "from pathlib import Path\n"
        "from tests.product_reference import reference\n"
        "from tests import process_support\n"
        "from gepetto_devinfra import revisions\n"
        "def test_real_guard_and_candidate():\n"
        "    product=reference()\n"
        "    assert (product.root/'oracle-input.txt').read_text()=='changed candidate'\n"
        "    assert process_support._FIXTURE_SOURCE.is_dir()\n"
        "    selected=revisions.selected_binding(product.root)\n"
        "    assert Path(__file__).resolve().is_relative_to(Path(selected['export']))\n",
        encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'disposable candidate oracle guard')
    sha = git(source, 'rev-parse', 'HEAD')
    process_support.seed_product(product)
    python = process_support.install_fixture_interpreters(product)
    (product / '.gitignore').write_text('.venv/\n__pycache__/\n*.pyc\n', encoding='utf-8')
    (product / 'pyproject.toml').write_text("[project]\nname='disposable'\n", encoding='utf-8')
    (product / 'uv.lock').write_text(f'[[package]]\nname="pytest"\nversion="{pytest.__version__}"\n', encoding='utf-8')
    (product / 'oracle-input.txt').write_text('original candidate', encoding='utf-8')
    git(product, 'add', '.')
    git(product, 'commit', '-m', 'disposable product oracle input')
    (product / 'oracle-input.txt').write_text('changed candidate', encoding='utf-8')
    revisions.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    selected = revisions.selected_binding(product)
    return source, product, common, python, selected


def _child(case, export, code, *args):
    source, product, common, python, selected = case
    env = dict(os.environ, PYTHONPATH=str(product) + os.pathsep + str(export),
               PYTHONDONTWRITEBYTECODE='1', GEPETTO_PRODUCT_ROOT=str(product))
    env.pop('PYTEST_ADDOPTS', None)
    return subprocess.run([str(python), '-B', '-c', code, *map(str, args)],
                          cwd=product, env=env, capture_output=True, text=True, timeout=180)


_PLAN_AND_EXECUTE = r"""
import json,sys,shutil
from pathlib import Path
from tests.test_oracle_binding import _catalog
from gepetto_devinfra.quality.contracts import ExecutionContext,PrivilegeLevel,EvidencePlan
from gepetto_devinfra.quality.planner import plan_worktree
from gepetto_devinfra.quality.source import collect_development_changeset
from gepetto_devinfra.quality.execution import execute_plan_batch,validate_plan_satisfaction
root=Path.cwd(); output=Path(sys.argv[1]); mode=sys.argv[2]
context=ExecutionContext('1',str(root),PrivilegeLevel.STANDARD,str(Path(sys.executable).resolve())+'|3.14','synthetic EX',True)
catalog=_catalog(context)
if mode=='execute':
    plan=EvidencePlan.from_dict(json.loads((output/'plan.json').read_text()))
else:
    plan=plan_worktree(root,catalog)
    assert plan.requested_gate.value=='T1'
    (output/'plan.json').write_text(json.dumps(plan.to_dict()))
if mode!='plan':
    receipt=execute_plan_batch(plan=plan,catalog=catalog,invocation_gate='T1',batch_id=plan.batches[0].id,
        actual_context=context,lane_root=root,canonical_python=Path(sys.executable),
        powershell_path=Path(shutil.which('pwsh')),
        source_probe=lambda:collect_development_changeset(root,catalog.digest).development_identity,
        pytest_basetemp=output/'provider-temp',timing=False,receipt_output=output/'receipt.json')
    (output/'receipt.json').write_text(json.dumps(receipt.to_dict()))
    assert receipt.provider_result.passed,receipt.provider_result.detail
    assert not receipt.state_drift
    assert len(receipt.attestations)==1
    validate_plan_satisfaction(plan=plan,catalog=catalog,receipts=(receipt,),
        fresh_source_identity=collect_development_changeset(root,catalog.digest).development_identity)
    print('REAL_T1_GUARD_PASS')
"""


def _guard(case, export, output):
    _, product, _, python, _ = case
    code = "import pytest,sys; raise SystemExit(pytest.main(sys.argv[1:]))"
    return _child(case, export, code,
        '-q', '-p', 'no:cacheprovider', '--basetemp', output,
        '--rootdir', product, '--confcutdir', Path(export)/'tests',
        '--gepetto-product-oracle', '--product-root', product, '--product-python', python,
        Path(export)/'tests/test_candidate_oracle.py')


def _activate_b(case):
    source, product, common, python, selected = case
    (source/'engine.txt').write_text('different tested revision B', encoding='utf-8')
    git(source,'add','.')
    git(source,'commit','-m','disposable tested revision B')
    return revisions.activate(product,git(source,'rev-parse','HEAD'),source_root=source,pl=True)


def test_real_t1_provider_passes_guard_without_controller_state(oracle_case,tmp_path):
    _,product,common,python,selected=oracle_case
    result=_child(oracle_case,selected['export'],_PLAN_AND_EXECUTE,tmp_path,'both')
    assert result.returncode==0,result.stdout+result.stderr
    assert 'REAL_T1_GUARD_PASS' in result.stdout
    receipt=json.loads((tmp_path/'receipt.json').read_text())
    assert receipt['schema_version']==2
    assert receipt['tool_revision']==selected['binding']['revision']
    assert receipt['export_content_identity']==selected['binding']['export_identity']
    assert receipt['execution_context']['interpreter_identity']==str(python.resolve())+'|3.14'
    assert not (common/'gepetto-run-state.json').exists()


def test_guard_preserves_run_a_after_activation_b(oracle_case,tmp_path):
    _,product,common,_,a=oracle_case
    bound=revisions.acquire_run(product,state(),a['export'])
    b=_activate_b(oracle_case)
    assert a['binding']['revision']!=b['activated_revision']
    before=(common/'gepetto-run-state.json').read_bytes()
    result=_guard(oracle_case,a['export'],tmp_path/'guard-temp')
    assert result.returncode==0,result.stdout+result.stderr
    assert '1 passed' in result.stdout
    assert (common/'gepetto-run-state.json').read_bytes()==before
    assert revisions.selected_binding(product)['binding']==bound['devinfra']


@pytest.mark.parametrize('damage',['tampered','missing'])
def test_no_run_guard_refuses_unverified_export(oracle_case,tmp_path,damage):
    _,_,common,_,selected=oracle_case
    target=Path(selected['export'])/'engine.txt'
    if damage=='missing': target.unlink()
    else: target.write_text('unverified bytes',encoding='utf-8')
    result=_guard(oracle_case,selected['export'],tmp_path/'guard-temp')
    assert result.returncode!=0
    assert 'EXPORT_CONTENT_MISMATCH' in result.stdout+result.stderr
    assert not (common/'gepetto-run-state.json').exists()


def test_plan_a_refused_when_executed_under_activated_b(oracle_case,tmp_path):
    _,_,common,_,a=oracle_case
    planned=_child(oracle_case,a['export'],_PLAN_AND_EXECUTE,tmp_path,'plan')
    assert planned.returncode==0,planned.stdout+planned.stderr
    b=_activate_b(oracle_case)
    result=_child(oracle_case,b['export'],_PLAN_AND_EXECUTE,tmp_path,'execute')
    assert result.returncode!=0
    assert 'EXECUTED_EXPORT_MISMATCH: execution is not bound to this plan' in result.stdout+result.stderr
    assert not (tmp_path/'receipt.json').exists()
    assert not (tmp_path/'provider-temp').exists()
    assert not (common/'gepetto-run-state.json').exists()


@pytest.mark.parametrize('node,outcome,reason',[
    ('devinfra/tests/test_candidate_oracle.py::test_real_guard_and_candidate','passed',None),
    ('tests/test_candidate_oracle.py::test_real_guard_and_candidate','passed','reported no pytest node'),
    ('devinfra/tests/test_candidate_oracle.py::test_real_guard_and_candidate','skipped','only SKIPPED'),
    (None,None,'reported no pytest node'),
])
def test_catalog_coverage_requires_the_declared_world_and_live_node(tmp_path,monkeypatch,node,outcome,reason):
    from types import SimpleNamespace
    from gepetto_devinfra.quality import member_coverage as coverage
    from gepetto_devinfra.quality.contracts import ExecutionContext,PrivilegeLevel,MemberRef,ProviderOutcome,ContractError
    context=ExecutionContext(None,None,PrivilegeLevel.STANDARD,str(sys.executable)+'|3.14','unit EX',True)
    catalog=_catalog(context)
    family=catalog.families[0]
    batch=SimpleNamespace(provider='pytest',members=(MemberRef(family.id,family.members[0].id),),deselected_selectors=())
    trace=tmp_path/'trace.json'
    nodes={} if node is None else {node:dict(outcome=outcome,seconds=0.1)}
    trace.write_text(json.dumps(dict(schema=coverage.TRACE_SCHEMA,nodes=nodes,session=dict(wall=0.2,workers=0),unrun=[],deselected={})))
    monkeypatch.setattr(coverage,'node_trace_path',lambda plan,batch:trace)
    if reason is None:
        coverage.enforce_bound_member_coverage(None,batch,ProviderOutcome.PASS,catalog=catalog)
    else:
        with pytest.raises(ContractError,match=reason):
            coverage.enforce_bound_member_coverage(None,batch,ProviderOutcome.PASS,catalog=catalog)
