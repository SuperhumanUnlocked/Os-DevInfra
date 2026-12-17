"""Fixed diagnostic observations, independent counters and real collection boundaries."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from os_devinfra.test_justification import baseline, eligibility, history, lines, observe, report, suspicion


def repository(tmp_path, files):
    root = tmp_path/'repo'
    root.mkdir()
    for name, text in files.items():
        path = root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    def git(*args):
        subprocess.run(['git', '-C', str(root), '-c', 'core.hooksPath=NUL',
            '-c', 'commit.gpgSign=false', '-c', 'gc.auto=0',
            '-c', 'user.name=Diagnostic fixture', '-c', 'user.email=fixture@example.invalid',
            *args], check=True, capture_output=True, timeout=30)
    git('init', '-q')
    git('add', '.')
    git('commit', '-qm', 'fixed observations')
    return root


@pytest.mark.parametrize('path,expected', [
    ('tests/quality/test_rules.py', 'SELF_TEST'), ('tests/test_script.ps1', 'SELF_TEST'),
    ('tests/process_support.py', 'HARNESS'), ('tests/conftest.py', 'HARNESS'),
    ('tests/quality/fixtures/node_minimal.test.cjs', 'HARNESS'),
    ('os_devinfra/quality/planner.py', 'ENGINE'), ('tools/dev-lanes.ps1', 'ENGINE'),
    ('os_devinfra/quality/node_test.py', 'ENGINE'),
    ('tests/quality/test_node_test.py', 'SELF_TEST'),
    ('os_devinfra/quality/test_policy.py', 'ENGINE'),
    ('tools/test_policy.ps1', 'ENGINE'),
    ('os_devinfra/test_justification/node_test.py', 'OTHER_CODE'),
    ('.githooks/pre-commit', 'ENGINE'),
    ('os_devinfra/test_justification/report.py', 'OTHER_CODE'),
    ('README.md', 'DOCUMENTATION'), ('pyproject.toml', 'CONFIGURATION'),
    ('vendor/tests/test_vendor.py', 'EXCLUDED'), ('.venv/test_env.py', 'EXCLUDED'),
])
def test_path_taxonomy_is_not_catalog_or_product_audience(path, expected):
    assert observe.category(path) == expected


def test_line_partition_docstrings_inline_comments_and_compatibility():
    raw = b'# heading\n"""module\ndoc"""\nx = 1 # inline\n\ndef test_ok():\n    """function docs"""\n    assert x == 1\n'
    metrics, problem = lines.metrics(raw, 'test_sample.py')
    assert problem is None
    assert {k: metrics[k] for k in report.LINE_KEYS} == dict(total=8, code=3,
        comment_only=1, docstring_only=3, blank=1, inline_comment=1, ast_docstring_lines=3)
    assert metrics['epoptis_compatibility'] == dict(code=3, comment=4, blank=1)


def test_assigned_and_non_doc_strings_remain_code_and_unicode_spans_are_exact():
    assigned, _ = lines.metrics(b'VALUE = """data\nand more"""\n', 'data.py')
    assert (assigned['code'], assigned['docstring_only']) == (2, 0)
    standalone, _ = lines.metrics(b'X=1\n"""not a docstring"""\n', 'data.py')
    assert standalone['code'] == 2 and standalone['epoptis_compatibility']['code'] == 1
    inline, _ = lines.metrics('def café(): """doc"""; return 1 # note\n'.encode(), 'data.py')
    assert (inline['code'], inline['docstring_only'], inline['inline_comment'], inline['ast_docstring_lines']) == (1, 0, 1, 1)


@pytest.mark.parametrize('raw,name', [(b'\x00binary','asset.bin'), (b'\xff','bad.py'), (b'def (','bad.py'), (b'# note\nrun\n','tool.ps1')])
def test_unavailable_semantics_are_unknown_not_zero(raw, name):
    metrics, reason = lines.metrics(raw, name)
    assert reason
    assert metrics is None or metrics['code'] is None


def test_proven_suspicions_detect_real_shapes_but_do_not_issue_verdicts():
    implementation = {'os_devinfra/core.py'}
    first = b'''from os_devinfra.core import calc
def test_one(): assert calc(1) == 2
def test_two(): assert calc(2) == 3
def test_three(): assert calc(3) == 4
def test_constant(): assert True
def test_unchecked(): calc(8)
def local_helper(): assert calc(4) == 5
def test_through_helper(): local_helper()
'''
    other = b'from os_devinfra.core import calc\ndef test_copy(): assert calc(1) == 2\n'
    alias = b'from os_devinfra.core import calc as other\ndef test_alias(): assert other(1) == 2\n'
    scans = {p: suspicion.scan(p, raw, implementation) for p,raw in
             [('tests/test_a.py', first), ('tests/test_b.py', other), ('tests/test_c.py', alias)]}
    functions = {f.name:f for f in scans['tests/test_a.py'].functions}
    assert functions['test_constant'].never_fail == ['TAUTOLOGY']
    assert functions['test_unchecked'].never_fail == ['NO_ASSERTION']
    assert functions['test_through_helper'].never_fail == []
    found = suspicion.cross_module(scans)
    assert found.series['tests/test_a.py'][0]['names'] == ['test_one','test_two','test_three']
    assert found.duplicates['tests/test_b.py'][0]['kind'] == 'IDENTICAL_BODY'
    assert found.duplicates['tests/test_c.py'][0]['kind'] == 'SAME_TARGET_SAME_CHECK'


def test_tracked_totals_nested_functions_unknown_and_no_source_execution(tmp_path):
    root = repository(tmp_path, {
        'tests/test_a.py': 'raise RuntimeError("never import for static observation")\ndef test_a():\n def test_nested(): pass\n',
        'tests/conftest.py': '# harness\nVALUE=1\n',
        'os_devinfra/core.py': 'def calc(x): return x+1\n',
        'tests/test_b.py': 'def (', 'vendor/test_excluded.py': 'def test_vendor(): pass\n',
    })
    (root/'tests/test_untracked.py').write_text('def test_untracked(): pass\n')
    result = report.generate(root)
    rows = {r['path']:r for r in result['rows']}
    assert len(rows) == 5 and 'tests/test_untracked.py' not in rows
    assert rows['tests/test_a.py']['physical_test_functions']['value'] == 2
    assert rows['tests/test_a.py']['analyzed_test_functions']['value'] == 1
    assert result['categories']['SELF_TEST']['lines']['code']['value'] is None
    assert result['categories']['SELF_TEST']['lines']['code']['known_subtotal'] == 3
    assert result['categories']['HARNESS']['lines']['code']['value'] == 1
    assert result['python']['collected_cases']['value'] is None
    assert result['system']['timing_seconds']['value'] is None
    assert result['baseline']['frozen']['value'] == dict(eligible_self_test_loc=20165,nodes=2282)
    assert result['baseline']['comparable']['value'] is None
    assert all(r['disposition']['value'] is None for r in rows.values())
    assert result['source']['worktree_unchanged'] is True
    assert 'UNKNOWN' in report.render_markdown(result)


def test_missing_tracked_module_is_not_counted_as_zero(tmp_path):
    root = repository(tmp_path, {'tests/test_missing.py':'def test_a(): pass\n'})
    (root/'tests/test_missing.py').unlink()
    result = report.generate(root)
    assert result['categories']['SELF_TEST']['physical_test_functions']['value'] is None
    assert result['rows'][0]['sha256']['unknown']


def test_dirty_bytes_changed_without_a_status_change_are_refused(tmp_path, monkeypatch):
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): pass\n'})
    path = root/'tests/test_a.py'
    path.write_text('def test_a(): assert True\n')  # Already M before observation.
    build = report.build
    def mutate(source, collection):
        result = build(source, collection)
        path.write_text('def test_a(): assert False\n')  # Still M, different bytes.
        return result
    monkeypatch.setattr(report, 'build', mutate)
    with pytest.raises(observe.ObservationError, match='identity changed'):
        report.generate(root)


@pytest.mark.parametrize('fault', ['import_error', 'partial'])
def test_failed_or_partial_collection_remains_unknown(tmp_path, fault):
    files = {'pytest.ini':'[pytest]\n', 'tests/test_a.py':'def test_a(): raise RuntimeError("body must never execute")\n'}
    if fault == 'import_error':
        files['tests/test_a.py'] = 'raise RuntimeError("collection failure")\n'
    else:
        files['tests/conftest.py'] = 'def pytest_collection_modifyitems(items):\n items.clear()\n'
    root = repository(tmp_path, files)
    result = report.generate(root, collect=True, python=Path(sys.executable), collect_timeout=30)
    assert result['inputs']['collection']['nodes'] is None
    assert result['inputs']['collection']['unknown']
    assert result['categories']['SELF_TEST']['collected_cases']['value'] is None


def test_missing_interpreter_and_nonpython_cases_cannot_become_zero(tmp_path):
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): pass\n',
                                'tests/test_script.ps1':'throw "fixture"\n'})
    result = report.generate(root, collect=True, python=tmp_path/'absent.exe')
    assert result['system']['collected_cases']['value'] is None
    assert 'missing' in result['inputs']['collection']['unknown']
    with pytest.raises(observe.ObservationError, match='finite and positive'):
        observe.collect(observe.snapshot(root), Path(sys.executable), float('nan'))


def test_collection_timeout_terminates_actual_descendant(tmp_path, monkeypatch):
    import psutil
    pidfile = tmp_path/'child.pid'

    class DescendantFirst(subprocess.Popen):
        """The collector's 2 s budget starts once the descendant exists: under
        parallel load, interpreter and pytest start-up alone take 3-8 s, and the
        behaviour asserted is the tree kill at timeout, not start-up speed."""
        def communicate(self, input=None, timeout=None):
            if timeout is not None and '--collect-only' in self.args:
                deadline = time.monotonic() + 120
                while not pidfile.exists() and self.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.01)
            return super().communicate(input, timeout)

    monkeypatch.setattr(observe.subprocess, 'Popen', DescendantFirst)
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): pass\n',
        'tests/conftest.py': 'import subprocess,sys,time\nfrom pathlib import Path\n'
        'def pytest_sessionstart(session):\n'
        ' child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)","reporter-timeout-child"],creationflags=0x08000000 if sys.platform=="win32" else 0)\n'
        f' Path({str(pidfile)!r}).write_text(str(child.pid))\n'
        ' time.sleep(60)\n'})
    try:
        result = report.generate(root, collect=True, python=Path(sys.executable), collect_timeout=2)
        assert result['inputs']['collection']['nodes'] is None
        assert 'timeout' in result['inputs']['collection']['unknown']
        assert pidfile.exists(), 'negative must reach actual descendant creation'
        child = int(pidfile.read_text())
        if psutil.pid_exists(child):
            _, alive = psutil.wait_procs([psutil.Process(child)], timeout=3)
            assert not alive or all(p.status() == psutil.STATUS_ZOMBIE for p in alive)
    finally:
        if pidfile.exists() and psutil.pid_exists(int(pidfile.read_text())):
            process = psutil.Process(int(pidfile.read_text()))
            if process.status() != psutil.STATUS_ZOMBIE and 'reporter-timeout-child' in process.cmdline():
                process.kill()


def test_real_cli_collection_counts_cases_not_functions_and_writes_external_outputs(tmp_path):
    root = repository(tmp_path, {'pytest.ini':'[pytest]\n',
        'tests/test_sample.py':'import pytest\n@pytest.mark.parametrize("v",[1,2])\ndef test_a(v): raise RuntimeError("body must never execute")\n'})
    output = tmp_path/'reports'
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
               PYTHONPATH=str(Path(report.__file__).resolve().parents[2]))
    run = subprocess.run([sys.executable, '-B', '-m', 'os_devinfra.test_justification.report',
        '--repo-root',str(root),'--reports-dir',str(output),'--collect','--python',sys.executable,
        '--collect-timeout','30'], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=45)
    assert run.returncode == 0, run.stdout+run.stderr
    data = json.loads((output/'latest.json').read_text())
    assert data['categories']['SELF_TEST']['physical_test_functions']['value'] == 1
    assert data['categories']['SELF_TEST']['collected_cases']['value'] == 2
    assert data['source']['worktree_unchanged'] is True
    assert data['execution_authority'] == 'none'
    assert data['inputs']['collection']['exit_code'] == 0
    assert not (root/'.pytest_cache').exists() and not (root/'.pytest-tmp').exists()
    assert not list(root.rglob('__pycache__'))
    assert 'observations' in (output/'latest.md').read_text()


def test_refused_output_runs_no_observation(tmp_path, monkeypatch):
    root = repository(tmp_path, {'README.md':'fixture\n'})
    def forbidden(*args, **kwargs):
        raise AssertionError('observation must not run')
    monkeypatch.setattr(report, 'generate', forbidden)
    assert report.main(['--repo-root',str(root),'--reports-dir',str(root/'reports')]) == 2
    assert not (root/'reports').exists()


def test_reporter_imports_only_stdlib_and_its_own_package():
    for path in Path(report.__file__).parent.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Import):
                assert all(a.name.split('.')[0] in sys.stdlib_module_names for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                if path.name == 'eligibility.py' and node.module in {
                    'os_devinfra.quality.catalog', 'os_devinfra.quality.contracts',
                    'os_devinfra.quality.repository_policy', 'os_devinfra.quality.member_coverage'}:
                    continue
                assert node.module.split('.')[0] in sys.stdlib_module_names
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 1 and node.module is None
                assert all(n.name in {'baseline','eligibility','history','lines','observe','suspicion'} for n in node.names)


def owned_fixture(tmp_path, *, protected=True, imported=False):
    from types import SimpleNamespace
    from os_devinfra.quality.repository_policy import maintained_declarations
    path = 'tests/test_mixed.py'
    root = repository(tmp_path, {path:'SHARED=1\ndef test_a():\n assert SHARED == 1\ndef test_b():\n assert SHARED == 1\n',
                                'catalog_fixture.py':'# fixture declaration source\n'})
    source = observe.snapshot(root)
    families = [SimpleNamespace(id='dev.quality_catalog', triggers=('tests',),
        members=(SimpleNamespace(id='pytest:'+path),))]
    if protected:
        families.append(SimpleNamespace(id='dev.release_tooling', triggers=('tools',),
            members=(SimpleNamespace(id='pytest:'+path+'::test_b'),)))
    declarations = maintained_declarations(families)
    catalog = SimpleNamespace(families=tuple(families), repository_selectors=declarations, digest='fixture')
    binding = eligibility.Binding(catalog, source.state['head'], source.state['fingerprint'],
        str(Path(sys.executable).resolve()), sys.version,
        observe.digest(Path(sys.executable).read_bytes()),
        {'catalog_fixture.py':observe.digest(source.content['catalog_fixture.py'])})
    names = [path+'::test_a[one]',path+'::test_a[two]',path+'::test_b']
    if imported:
        names.append(path+'::TestImported::test_elsewhere')
    collection = dict(nodes=names, complete=True, interpreter=binding.interpreter, interpreter_sha256=binding.interpreter_sha256,
        interpreter_version=sys.version, source_head=binding.head, source_fingerprint=binding.fingerprint)
    return source, collection, binding


def test_current_eligibility_mixed_parametrized_and_independent_owners(tmp_path):
    source, collection, binding = owned_fixture(tmp_path)
    result = eligibility.resolve(source, collection, binding)
    assert result['totals'] == dict(test_code=5, eligible_code=2, protected_function_code=2,
        reserved_shared_code=1, functions=2, nodes=3, eligible_nodes=2, protected_nodes=1)
    protected = next(n for n in result['nodes'] if n['node'].endswith('test_b'))
    assert protected['self_owners']==['dev.quality_catalog']
    assert protected['product_owners']==['dev.release_tooling'] and not protected['eligible']


def test_current_unprotected_imported_cases_add_nodes_not_source_functions(tmp_path):
    source, collection, binding = owned_fixture(tmp_path, protected=False, imported=True)
    result = eligibility.resolve(source, collection, binding)
    assert (result['totals']['eligible_code'], result['totals']['functions'], result['totals']['eligible_nodes']) == (5,2,4)
    assert result['totals']['reserved_shared_code'] == 0


def test_protected_parameter_reserves_function_but_not_unprotected_cases(tmp_path):
    from types import SimpleNamespace
    from os_devinfra.quality.repository_policy import maintained_declarations
    source, collection, binding = owned_fixture(tmp_path, protected=False)
    binding.catalog.families += (SimpleNamespace(id='dev.release_tooling', triggers=('tools',),
        members=(SimpleNamespace(id='pytest:tests/test_mixed.py::test_a[two]'),)),)
    binding.catalog.repository_selectors = maintained_declarations(binding.catalog.families)
    result = eligibility.resolve(source, collection, binding)
    assert result['totals']['protected_nodes'] == 1
    assert result['totals']['eligible_nodes'] == 2
    assert result['totals']['protected_function_code'] == 2
    assert result['totals']['eligible_code'] == 2


def test_explicit_multiple_self_owners_never_double_count(tmp_path):
    from types import SimpleNamespace
    from os_devinfra.quality.repository_policy import maintained_declarations
    source, collection, binding = owned_fixture(tmp_path, protected=False)
    binding.catalog.families += (SimpleNamespace(id='dev.quality_engine_core', triggers=('tests',),
        members=(SimpleNamespace(id='pytest:tests/test_mixed.py'),)),)
    binding.catalog.repository_selectors = maintained_declarations(binding.catalog.families)
    result = eligibility.resolve(source, collection, binding)
    assert result['totals']['eligible_nodes'] == 3 and result['totals']['eligible_code'] == 5
    assert result['nodes'][0]['self_owners'] == ['dev.quality_catalog','dev.quality_engine_core']


# One case per refusal in eligibility.resolve; the pinned text keeps a case from passing
# on an earlier check.
OWNERSHIP_REFUSALS = {
    'missing': 'REPOSITORY_DECLARATIONS_INCOMPLETE',
    'projection': 'contradictory maintained ownership declaration',
    'binding': 'stale or foreign ownership/collection source',
    'interpreter': 'ownership and collection interpreter worlds differ',
    'partial': 'unresolved current catalog member',
    'duplicate': 'duplicate collected node',
    'incomplete': 'missing complete collection/catalog source evidence',
    'source_bytes': 'catalog source binding changed',
}


@pytest.mark.parametrize('fault', OWNERSHIP_REFUSALS)
def test_current_missing_stale_and_contradictory_ownership_refuses(tmp_path, fault):
    from dataclasses import replace
    source, collection, binding = owned_fixture(tmp_path)
    if fault == 'missing': binding.catalog.repository_selectors = ()
    elif fault == 'projection':
        declaration = next(d for d in binding.catalog.repository_selectors if d.product_selectors)
        mutant = replace(declaration, product_selectors=())
        binding.catalog.repository_selectors = tuple(mutant if d==declaration else d for d in binding.catalog.repository_selectors)
    elif fault == 'binding': binding = replace(binding, fingerprint='stale')
    elif fault == 'interpreter': collection['interpreter'] = str(tmp_path/'foreign.exe')
    elif fault == 'partial': collection['nodes'].pop()
    elif fault == 'duplicate': collection['nodes'].append(collection['nodes'][0])
    elif fault == 'incomplete': collection['complete'] = False
    elif fault == 'source_bytes': (source.root/'catalog_fixture.py').write_text('# changed\n')
    with pytest.raises(observe.ObservationError, match=OWNERSHIP_REFUSALS[fault]):
        eligibility.resolve(source, collection, binding)


def test_current_protected_imported_leg_refuses_guessed_physical_loc(tmp_path):
    from types import SimpleNamespace
    from os_devinfra.quality.repository_policy import maintained_declarations
    source, collection, binding = owned_fixture(tmp_path, protected=False, imported=True)
    family = SimpleNamespace(id='dev.release_tooling', triggers=('tools',),
        members=(SimpleNamespace(id='pytest:tests/test_mixed.py::TestImported'),))
    binding.catalog.families += (family,)
    binding.catalog.repository_selectors = maintained_declarations(binding.catalog.families)
    with pytest.raises(observe.ObservationError, match='physical provenance'):
        eligibility.resolve(source, collection, binding)


def test_unowned_is_reported_not_fabricated_or_silently_excluded(tmp_path):
    from types import SimpleNamespace
    from os_devinfra.quality.repository_policy import maintained_declarations
    source, collection, binding = owned_fixture(tmp_path, protected=False)
    binding.catalog.families = (SimpleNamespace(id='dev.quality_catalog', triggers=('tests',),
        members=(SimpleNamespace(id='pytest:tests/test_mixed.py::test_a'),)),)
    binding.catalog.repository_selectors = maintained_declarations(binding.catalog.families)
    result = eligibility.resolve(source, collection, binding)
    assert result['unowned_unprotected_nodes'] == ['tests/test_mixed.py::test_b']
    assert result['totals']['eligible_nodes'] == 3


def test_older_history_snapshot_without_optional_eligibility_is_still_readable(tmp_path):
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): pass\n'})
    value = report.generate(root)
    legacy = history.observation(value)
    del legacy['definitions']['eligibility_binding']
    legacy['metrics'] = {k:v for k,v in legacy['metrics'].items() if not k.startswith('eligibility.')}
    assert history.consistent(legacy)


def test_history_is_create_only_reuses_identity_and_compares_previous_distinct(tmp_path):
    import copy
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): assert True\n'})
    first = report.generate(root)
    one = history.record(tmp_path/'history', first)
    saved = Path(one['snapshot']).read_bytes()
    repeat = copy.deepcopy(first)
    repeat['generated_at'] = 'later'
    two = history.record(tmp_path/'history', repeat)
    assert two['repeated_identity'] and Path(two['snapshot']).read_bytes() == saved
    assert 'unknown' in two['previous_distinct']
    (root/'tests/test_a.py').write_text('def test_a():\n assert True\n assert 1 == 1\n')
    second = report.generate(root)
    three = history.record(tmp_path/'history', second)
    delta = three['previous_distinct']['metrics']['SELF_TEST.code']
    assert delta == dict(before=1, after=3, absolute=2, percent=200.0)
    assert not three['previous_distinct']['identical_source']
    four = history.record(tmp_path/'history', second)
    assert four['previous_distinct'] == three['previous_distinct']
    assert len(list((tmp_path/'history/snapshots').glob('*.json'))) == 2
    forged = copy.deepcopy(second)
    forged['categories']['SELF_TEST']['files']['value'] = 99
    with pytest.raises(observe.ObservationError, match='contradictory'):
        history.record(tmp_path/'history', forged)


def test_history_content_tamper_is_refused(tmp_path):
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): pass\n'})
    result = history.record(tmp_path/'history', report.generate(root))
    path = Path(result['snapshot'])
    data = json.loads(path.read_text())
    data['observation']['metrics']['SELF_TEST.code'] = 999
    path.write_text(json.dumps(data))
    with pytest.raises(observe.ObservationError, match='invalid immutable snapshot'):
        history.record(tmp_path/'history', report.generate(root))


def test_history_does_not_compare_foreign_repositories_or_missing_collection(tmp_path):
    (tmp_path/'one').mkdir(); (tmp_path/'two').mkdir()
    one = repository(tmp_path/'one', {'tests/test_a.py':'def test_a(): pass\n'})
    two = repository(tmp_path/'two', {'tests/test_a.py':'def test_a(): pass\n'})
    first = report.generate(one)
    history.record(tmp_path/'history', first)
    second = report.generate(two)
    stored = history.record(tmp_path/'history', second)
    assert 'unknown' in stored['previous_distinct']
    assert history.observation(first)['metrics']['SELF_TEST.cases'] is None


def test_history_rejects_non_diagnostic_or_unstable_source(tmp_path):
    root = repository(tmp_path, {'tests/test_a.py':'def test_a(): pass\n'})
    value = report.generate(root)
    value['source']['worktree_unchanged'] = False
    with pytest.raises(observe.ObservationError, match='source-identified'):
        history.record(tmp_path/'history', value)


def test_unknown_incompatible_and_zero_denominators_never_fabricate_percent():
    assert history.change(None, 3)['absolute'] is None
    assert history.change(3, 0) == dict(before=3, after=0, absolute=-3, percent=-100.0)
    assert history.change(0, 2)['percent'] is None
    assert history.change(3, 2, False)['absolute'] is None
    first = dict(source={'head':'a'}, definitions={'rule':1}, metrics={'code':5,'cases':None})
    second = dict(source={'head':'b'}, definitions={'rule':2}, metrics={'code':1,'cases':0})
    result = history.compare(first, second)
    assert not result['compatible_methodology']
    assert result['metrics']['code']['absolute'] is None
    assert result['metrics']['cases']['absolute'] is None


def mini_census():
    """Hand-counted mixed module: two functions and one shared assignment."""
    import hashlib
    raw = b'SHARED = 1\ndef test_a():\n assert SHARED == 1\ndef test_b():\n assert SHARED == 1\n'
    path = 'tests/test_mixed.py'
    node = path+'::test_b'
    return dict(files=[dict(path=path,sha256=observe.digest(raw),
        blob=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest(),
        kind='test-module', code_lines=5, eligible_code_lines=2, nodes=2, eligible_nodes=1)],
        nodes=[dict(node=path+'::test_a', product_owners=[], eligible=True),
               dict(node=node, product_owners=['guard'], eligible=False)],
        declarations=[dict(world='devinfra', family_id='guard', product_selectors=[node])],
        collection=dict(returncode=0)), {path:raw}


def test_declared_baseline_replays_protected_and_shared_code_without_weakening_boundary():
    census, content = mini_census()
    values, _ = baseline.replay(census, content)
    assert values['test_code'] == 5 and values['eligible_code'] == 2
    assert values['protected_function_code'] == 2 and values['reserved_shared_code'] == 1
    assert (values['eligible_nodes'], values['protected_nodes'], values['functions']) == (1,1,2)


@pytest.mark.parametrize('fault', ['bytes','inventory','duplicate','protected','eligible','count','kind'])
def test_baseline_bad_source_or_eligibility_is_refused(fault):
    census, content = mini_census()
    if fault == 'bytes': content['tests/test_mixed.py'] += b'# altered\n'
    elif fault == 'inventory': content['tests/other.py'] = b''
    elif fault == 'duplicate': census['nodes'].append(census['nodes'][0])
    elif fault == 'protected': census['declarations'][0]['product_selectors'] = []
    elif fault == 'eligible': census['nodes'][1]['eligible'] = True
    elif fault == 'count': census['files'][0]['eligible_code_lines'] = 4
    elif fault == 'kind': census['files'][0]['kind'] = 'harness'
    with pytest.raises(observe.ObservationError):
        baseline.replay(census, content)


def test_baseline_rule_does_not_silently_become_the_reporter_rule():
    raw = b'def test_a(): """doc"""; assert True\n'
    assert baseline.measure(raw, 'tests/test_a.py')['code'] == 0
    assert lines.metrics(raw, 'tests/test_a.py')[0]['code'] == 1
    assert baseline.matches('tests/test_a.py::test_a', 'tests/test_a.py::test_a[p]')
    assert not baseline.matches('tests/test_a.py', 'tests/test_ab.py::test_a')


@pytest.mark.parametrize('proven', [True, False], ids=['tree_gone', 'tree_not_proven_gone'])
def test_a_nonzero_taskkill_is_a_completed_kill_only_when_the_tree_is_proven_gone(
        tmp_path, monkeypatch, proven):
    """BL-206 AP-A3 (WO-206-A3b4 MUST 9): taskkill reports non-zero (as it does
    when part of a tree ended on its own). The timeout counts as a completed
    kill only when every process of the tree is proven gone; otherwise the
    result is UNKNOWN as before, and nothing claims the tree was ended."""
    import functools
    root = repository(tmp_path, {'tests/test_a.py': 'def test_a(): pass\n',
        'tests/conftest.py': 'import time\ndef pytest_sessionstart(session):\n time.sleep(60)\n'})
    real_run = observe.subprocess.run
    killed = []

    def taskkill_reporting_failure(argv, *args, **kwargs):
        if argv and argv[0] == 'taskkill':
            killed.append(argv)
            if proven:
                real_run(argv, *args, **kwargs)
            return subprocess.CompletedProcess(argv, 128, b'', b'')
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(observe.subprocess, 'run', taskkill_reporting_failure)
    monkeypatch.setattr(observe, '_tree_gone', functools.partial(observe._tree_gone, wait=3.0))
    try:
        result = observe.collect(observe.snapshot(root), Path(sys.executable), 2)
    finally:
        for argv in killed:  # the fixture's own collector tree, whatever the verdict
            real_run(argv, capture_output=True, timeout=30, check=False)
    assert killed and result['nodes'] is None and result['complete'] is False
    if proven:
        assert result['unknown'] == 'collection process tree exceeded timeout'
    else:
        assert result['unknown'].startswith('collection unavailable: ')
        assert 'non-zero exit status 128' in result['unknown']


@pytest.mark.skipif(os.name != 'nt', reason='Windows process tree helpers')
def test_an_unknown_process_state_never_proves_a_collection_tree_gone(monkeypatch):
    """BL-206 AP-A3 (WO-206-A3b5 MUST 5). A live child whose creation time
    cannot be read keeps the tree not proven gone, and a process is judged by
    the handle already open on it -- a second lookup that fails is never taken
    for "ended"."""
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    try:
        real = observe._windows_created
        monkeypatch.setattr(observe, '_windows_created',
                            lambda pid: None if pid == child.pid else real(pid))
        tree = observe._windows_tree(os.getpid())
        assert (child.pid, None) in tree
        assert observe._tree_gone([item for item in tree if item[0] == child.pid], wait=0.5) is False
        created = real(child.pid)
        assert observe._windows_alive(child.pid, created) is True
    finally:
        child.kill()
        child.wait(timeout=30)
    assert observe._windows_alive(child.pid, created) is False
