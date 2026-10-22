from tests.catalog_fixture import fixture_catalog
"""Real Node provider proofs and adversarial evidence controls."""

import io
import json
import shutil
import sys
from tests.catalog_fixture import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from gepetto_devinfra.quality import (
    EvidenceCatalog,
    ExecutionReceipt,
    IntegrationBundle,
    IntegrationPolicy,
    ProviderContext,
    ProviderOutcome,
    build_provider_invocation,
    execute_integration_batch,
    execute_plan_batch,
    execution,
    plan_integration,
    validate_integration_bundle,
    validate_plan_satisfaction,
)
from gepetto_devinfra.quality.identity import ContractError
from gepetto_devinfra.quality.node_test import (
    NODE_TEST_PROVIDER,
    node_selectors,
    parse_node_results,
    resolve_node_runtime,
)

from .test_quality_execution import changeset, context, family, plan_for

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = 'tests/quality/fixtures/node_minimal.test.cjs'


def node_catalog(root=ROOT, selectors=(FIXTURE,)):
    ctx = replace(context(), worktree_identity=str(root.resolve()))
    families = tuple(family(
        f'test.node{i}', 'bounded.py', f'node_test:{selector}', NODE_TEST_PROVIDER,
    ) for i, selector in enumerate(selectors))
    return fixture_catalog(1, families, (ProviderContext(NODE_TEST_PROVIDER, ctx),), ())


def execute_node(catalog, root=ROOT, runner=None, **kwargs):
    plan = plan_for(catalog)
    batch = plan.batches[0]
    arguments = dict(
        plan=plan, catalog=catalog, invocation_gate=plan.requested_gate,
        batch_id=batch.id, actual_context=batch.required_context,
        lane_root=root, canonical_python=Path(sys.executable), powershell_path=Path('pwsh'),
        source_probe=lambda: plan.source_identity, timing=False,
    )
    if runner is not None:
        arguments['runner'] = runner
    arguments.update(kwargs)
    return plan, execute_plan_batch(**arguments)


def xml(root, name='test', status='', file=FIXTURE):
    from xml.sax.saxutils import escape
    path = escape(str(root / file), {'"': '&quot;'})
    failure = ' failure="failed"' if '<failure' in status else ''
    return f'<testsuites><testcase name="{name}" time="0.1" classname="test" file="{path}"{failure}>{status}</testcase></testsuites>'


def test_real_node_fixture_and_receipt():
    path, version = resolve_node_runtime()
    assert Path(path).is_absolute()
    catalog = node_catalog()
    plan, receipt = execute_node(catalog)
    assert receipt.provider_result.outcome is ProviderOutcome.PASS
    assert path.replace('\\', '\\\\') in receipt.provider_result.detail
    assert version in receipt.provider_result.detail
    assert 'PASS=1 FAIL=0 SKIP=1' in receipt.provider_result.detail
    assert ExecutionReceipt.from_dict(receipt.to_dict()) == receipt
    validate_plan_satisfaction(plan=plan, catalog=catalog, receipts=(receipt,), fresh_source_identity=plan.source_identity)


@pytest.mark.parametrize('runtime', [('C:/node-a.exe', 'v24.19.0'), ('C:/node-b.exe', 'v24.19.0'), ('C:/node-a.exe', 'v24.20.0')])
def test_runtime_identity_changes_invocation(monkeypatch, runtime):
    catalog = node_catalog()
    plan = plan_for(catalog)
    args = dict(plan=plan, batch=plan.batches[0], actual_context=plan.batches[0].required_context,
                lane_root=ROOT, canonical_python=Path(sys.executable), powershell_path=Path('pwsh'))
    monkeypatch.setattr(execution, 'resolve_node_runtime', lambda: ('C:/node-a.exe', 'v24.19.0'))
    baseline = build_provider_invocation(catalog=catalog, **args)
    monkeypatch.setattr(execution, 'resolve_node_runtime', lambda: runtime)
    other = build_provider_invocation(catalog=catalog, **args)
    assert (baseline.identity == other.identity) == (runtime == baseline.runtime_identity)
    assert other.argv[0] == runtime[0]
    assert other.argv[1:4] == ('--test', '--test-reporter=junit', '--')


@pytest.mark.parametrize('output', ['', 'ok', '<testsuites/>', '<unknown/>', '<testsuites><unknown/></testsuites>',
    '<testsuites><testcase/></testsuites>', '<testsuites>', '<!DOCTYPE a><testsuites/>'])
def test_malformed_unknown_empty_forced_red(output):
    catalog = node_catalog()
    _, receipt = execute_node(catalog, runner=lambda *_: SimpleNamespace(returncode=0, stdout=output))
    assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
    assert all(a.outcome is ProviderOutcome.EXECUTION_ERROR for a in receipt.attestations)


@pytest.mark.parametrize('status', ['<unknown/>', '<skipped type="unknown" message="x"/>',
    '<failure type="unknown" message="x"/>', '<skipped type="skipped" message="x"/><skipped type="skipped" message="x"/>'])
def test_unknown_status_forced_red(status):
    with pytest.raises(ContractError):
        parse_node_results(xml(ROOT, status=status), ROOT)


@pytest.mark.parametrize('code,status,expected', [
    (0, '', ProviderOutcome.PASS),
    (1, '', ProviderOutcome.EXECUTION_ERROR),
    (0, '<failure type="testCodeFailure" message="failed">assertion</failure>', ProviderOutcome.FAIL),
    (1, '<failure type="testCodeFailure" message="failed">assertion</failure>', ProviderOutcome.FAIL),
    (0, '<skipped type="skipped" message="x"/>', ProviderOutcome.EXECUTION_ERROR),
    (0, '<skipped type="todo" message="x"/>', ProviderOutcome.EXECUTION_ERROR),
    (None, '', ProviderOutcome.EXECUTION_ERROR),
])
def test_exit_code_never_substitutes_for_structured_evidence(code, status, expected):
    catalog = node_catalog()
    _, receipt = execute_node(catalog, runner=lambda *_: SimpleNamespace(returncode=code, stdout=xml(ROOT, status=status)))
    assert receipt.provider_result.outcome is expected


def test_missing_member_forced_red(tmp_path):
    for name in ('first.test.js', 'second.test.js'):
        (tmp_path/name).write_text('// fixture')
    catalog = node_catalog(tmp_path, ('first.test.js', 'second.test.js'))
    _, receipt = execute_node(catalog, tmp_path, runner=lambda *_: SimpleNamespace(
        returncode=0, stdout=xml(tmp_path, file='first.test.js')))
    assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
    assert 'second.test.js' in receipt.provider_result.detail


@pytest.mark.parametrize('source,expected,detail', [
    ("const {test}=require('node:test'); test('assertion',()=>require('node:assert/strict').equal(1,2));", ProviderOutcome.FAIL, 'structured test failure'),
    ("require('nonexistent-bl144-package');", ProviderOutcome.EXECUTION_ERROR, 'environment/file'),
    ('// empty file', ProviderOutcome.EXECUTION_ERROR, 'no reported tests'),
    ("const {test}=require('node:test'); test('skipped',{skip:true},()=>{});", ProviderOutcome.EXECUTION_ERROR, 'only SKIP'),
    ("const {test}=require('node:test'); test('todo',{todo:true},()=>{});", ProviderOutcome.EXECUTION_ERROR, 'only SKIP'),
    ("const {describe,it}=require('node:test'); describe('suite',()=>{it('nested',()=>{});});", ProviderOutcome.PASS, 'PASS=1'),
])
def test_real_node_negative_and_nested_controls(tmp_path, source, expected, detail):
    (tmp_path/'control.test.cjs').write_text(source, encoding='utf-8')
    _, receipt = execute_node(node_catalog(tmp_path, ('control.test.cjs',)), tmp_path)
    assert receipt.provider_result.outcome is expected, receipt.provider_result.detail
    assert detail in receipt.provider_result.detail


@pytest.mark.parametrize('selector', ['../escape.js', '/absolute.js', 'C:/absolute.js', '--test.js', '*.js', 'folder', 'a.py', './test.js', 'a/../test.js', 'a\\test.js'])
def test_node_members_are_existing_repo_relative_js_files(tmp_path, selector):
    with pytest.raises(ContractError):
        catalog = node_catalog(tmp_path, (selector,))
        node_selectors(plan_for(catalog).batches[0], tmp_path)


def test_node_environment_failure(monkeypatch):
    monkeypatch.setattr(shutil, 'which', lambda *_: None)
    with pytest.raises(ContractError, match='environment error'):
        resolve_node_runtime()


def test_no_pytest_progress_for_node():
    output = io.StringIO()
    _, receipt = execute_node(node_catalog(), timing=True, timing_stream=output)
    assert receipt.provider_result.passed
    assert 'collected' not in output.getvalue()
    assert 'pytest nodes' not in output.getvalue()


@pytest.mark.parametrize('failed', [False, True])
def test_simulated_integration_dispatch_real_node(tmp_path, failed):
    source = "const {test}=require('node:test'); test('test',()=>require('node:assert/strict').equal(1,%s));" % (2 if failed else 1)
    (tmp_path/'integration.test.cjs').write_text(source, encoding='utf-8')
    catalog = node_catalog(tmp_path, ('integration.test.cjs',))
    candidate = 'a' * 64  # synthetic candidate; no controller or live T3 operation
    policy = IntegrationPolicy.OFF
    plan = plan_integration(changeset(catalog, 'bounded.py'), catalog, candidate, policy=policy)
    batch = plan.batches[0]
    receipt = execute_integration_batch(
        plan=plan, catalog=catalog, candidate_fingerprint=candidate, policy=policy,
        batch_id=batch.id, actual_context=batch.required_context, lane_root=tmp_path,
        canonical_python=Path(sys.executable), powershell_path=Path('pwsh'),
        candidate_probe=lambda: candidate, timing=False,
    )
    assert receipt.provider_result.outcome is (ProviderOutcome.FAIL if failed else ProviderOutcome.PASS)
    if not failed:
        bundle = IntegrationBundle.create(plan=plan, policy=policy, receipts=(receipt,))
        validate_integration_bundle(plan=plan, catalog=catalog, candidate_fingerprint=candidate, policy=policy, bundle=bundle)




@pytest.mark.parametrize('version,code', [('v18.15.0', 0), ('v24.11.0', 0), ('unknown', 0), ('v24.19.0', 1)])
def test_runtime_probe_rejects_unsupported_or_failed_measurement(monkeypatch, version, code):
    from gepetto_devinfra.quality import node_test
    monkeypatch.setattr(node_test.shutil, 'which', lambda _: str(Path(sys.executable)))
    monkeypatch.setattr(node_test.subprocess, 'run', lambda *a, **k: SimpleNamespace(stdout=version, returncode=code))
    with pytest.raises(ContractError, match='environment error'):
        resolve_node_runtime()


@pytest.mark.parametrize('mutation', [
    lambda text: text.replace('time="0.1"', 'time="nan"'),
    lambda text: text.replace('classname="test"', 'classname="unknown"'),
    lambda text: text.replace('</testcase>', '<error/></testcase>'),
    lambda text: text.replace('<testcase', '<testcase status="unknown"'),
    lambda text: text.replace('<testsuites>', '<testsuites>garbage'),
])
def test_malformed_attributes_and_statuses_forced_red(mutation):
    with pytest.raises(ContractError):
        parse_node_results(mutation(xml(ROOT)), ROOT)


def nested_xml(root, classname='suite', suites=('suite',), **kwargs):
    testcase = xml(root, **kwargs).removeprefix('<testsuites>').removesuffix('</testsuites>')
    output = testcase.replace('classname="test"', f'classname="{classname}"')
    for name in reversed(suites):
        output = (f'<testsuite name="{name}" time="0.1" disabled="0" errors="0" '
                  f'tests="1" failures="0" skipped="0">{output}</testsuite>')
    return f'<testsuites>{output}</testsuites>'


@pytest.mark.parametrize('suites,classname,accepted', [
    (('suite',), 'suite', True),
    (('suite',), 'test', True),
    (('suite',), 'unknown', False),
    (('outer', 'inner'), 'inner', True),
    (('outer', 'inner'), 'outer', False),
])
def test_nested_class_matches_immediate_suite(suites, classname, accepted):
    output = nested_xml(ROOT, classname, suites)
    if accepted:
        assert parse_node_results(output, ROOT) == {FIXTURE: ['PASS']}
    else:
        with pytest.raises(ContractError, match='unknown Node testcase kind'):
            parse_node_results(output, ROOT)


@pytest.mark.parametrize('damage,reason', [
    ('synthetic', 'no reported tests'),
    ('foreign', 'time/file'),
    ('missing-file', 'missing file attribution'),
    ('unknown-status', 'unknown Node testcase status'),
])
def test_nested_class_does_not_bypass_evidence_refusals(damage, reason):
    import xml.etree.ElementTree as ET
    root = ET.fromstring(nested_xml(ROOT))
    testcase = root.find('./testsuite/testcase')
    if damage == 'synthetic':
        testcase.set('name', FIXTURE)
    elif damage == 'foreign':
        testcase.set('file', str(ROOT.parent / 'foreign.test.cjs'))
    elif damage == 'missing-file':
        del testcase.attrib['file']
    else:
        ET.SubElement(testcase, 'skipped', type='unknown', message='control')
    with pytest.raises(ContractError, match=reason):
        parse_node_results(ET.tostring(root, encoding='unicode'), ROOT)


def test_node_ignores_inherited_preload_flags(monkeypatch):
    monkeypatch.setenv('NODE_OPTIONS', '--require=missing-bl144-preload')
    _, receipt = execute_node(node_catalog())
    assert receipt.provider_result.passed


def test_two_real_members_must_each_run(tmp_path):
    (tmp_path/'first.test.cjs').write_text("require('node:test').test('runs',()=>{});", encoding='utf-8')
    (tmp_path/'second.test.cjs').write_text("require('node:test').test('skips',{skip:true},()=>{});", encoding='utf-8')
    _, receipt = execute_node(node_catalog(tmp_path, ('first.test.cjs', 'second.test.cjs')), tmp_path)
    assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
    assert 'second.test.cjs' in receipt.provider_result.detail


def test_development_wrapper_dispatch_real_node(tmp_path, tmp_path_factory, monkeypatch):
    from tests.devtools import test_lane_exec as shell
    from gepetto_devinfra.quality import collect_development_changeset, plan_development
    root = shell.lane.__wrapped__(tmp_path)
    fixture = root / FIXTURE
    fixture.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / FIXTURE, fixture)
    node_family = replace(node_catalog().families[0], triggers=('Gepetto/E3/devtools/provenance.py',))
    # A disposable catalog isolates provider dispatch from product mapping.
    from tests.process_support import TOOL_ROOT
    tool = tmp_path / 'tool'
    shutil.copytree(TOOL_ROOT / 'gepetto_devinfra', tool / 'gepetto_devinfra')
    shutil.copytree(TOOL_ROOT / 'tools', tool / 'tools')
    monkeypatch.setattr(shell, '_TOOL', tool / 'tools/lane-exec.ps1')
    catalog_file = tool / 'gepetto_devinfra/quality/catalog.py' 
    with catalog_file.open('a', encoding='utf-8') as stream:
        stream.write('\nfrom gepetto_devinfra.quality.repository_policy import RepositorySelector\n')
        stream.write(f'_fixture_declarations = {[d.to_dict() for d in __import__("tests.catalog_fixture",fromlist=["declarations"]).declarations((node_family,))]!r}\n')
        stream.write('def representative_catalog(required_context):\n')
        stream.write(f'    family = EvidenceFamily.from_dict({node_family.to_dict()!r})\n')
        stream.write("    return EvidenceCatalog(2, (family,), (ProviderContext('node_test', required_context),), (), repository_selectors=tuple(RepositorySelector.from_dict(d) for d in _fixture_declarations))\n")
    with shell._exclusive_basetemps():
        # BL-147 AP-X: like every basetemp-owning case in test_lane_exec, never
        # when T1 lane 1 is the live session's own basetemp - the wrapper would
        # have to remove the directory this suite is running in.
        shell._basetemp_guard(tmp_path_factory)(shell.expected_basetemp('T1', 1))
        shell.make_plan(root, tmp_path, bootstrap_only=True)
        from gepetto_devinfra.quality import contracts
        from gepetto_devinfra import revisions
        binding=revisions.selected_binding(root)["binding"]
        monkeypatch.setattr(contracts,"executed_tool_identity",lambda product_root=None:(binding["revision"],binding["export_identity"]))
        ctx = replace(context(), lane_id='1', worktree_identity=str(root.resolve()),
                      interpreter_identity=f'{shell._canonical_python(root).resolve()}|{sys.version_info.major}.{sys.version_info.minor}',
                      privilege=shell.PrivilegeLevel.STANDARD)
        catalog = fixture_catalog(1, (node_family,), (ProviderContext(NODE_TEST_PROVIDER, ctx),), ())
        change = collect_development_changeset(root, catalog.digest)
        plan = plan_development(change, catalog)
        assert plan.requested_gate.value == 'T1'
        plan_file = tmp_path / 'node-plan.json'
        plan_file.write_text(json.dumps(plan.to_dict()), encoding='utf-8')
        output = tmp_path / 'node-receipt.json'
        result = shell.run_plan_tool(shell._PWSH, root, plan_file, plan.batches[0].id, output)
    if shell._ELEVATED:
        assert result.returncode == 2
        assert not output.exists()
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'Node dispatch:' in result.stdout
    receipt = ExecutionReceipt.from_dict(json.loads(output.read_text(encoding='utf-8')))
    assert receipt.provider_result.passed
    assert 'reporter=junit' in receipt.provider_result.detail
    validate_plan_satisfaction(plan=plan, catalog=catalog, receipts=(receipt,),
                              fresh_source_identity=collect_development_changeset(root, catalog.digest).development_identity)
