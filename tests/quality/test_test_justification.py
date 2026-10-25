"""Fixed diagnostic observations, independent counters and real collection boundaries."""
import ast
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from gepetto_devinfra.test_justification import lines, observe, report, suspicion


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
    ('gepetto_devinfra/quality/planner.py', 'ENGINE'), ('tools/dev-lanes.ps1', 'ENGINE'),
    ('gepetto_devinfra/quality/node_test.py', 'ENGINE'),
    ('tests/quality/test_node_test.py', 'SELF_TEST'),
    ('gepetto_devinfra/quality/test_policy.py', 'ENGINE'),
    ('tools/test_policy.ps1', 'ENGINE'),
    ('gepetto_devinfra/test_justification/node_test.py', 'OTHER_CODE'),
    ('.githooks/pre-commit', 'ENGINE'),
    ('gepetto_devinfra/test_justification/report.py', 'OTHER_CODE'),
    ('README.md', 'DOCUMENTATION'), ('pyproject.toml', 'CONFIGURATION'),
    ('docs/quality/CATALOG_MAP.md', 'EXCLUDED'),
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
    implementation = {'gepetto_devinfra/core.py'}
    first = b'''from gepetto_devinfra.core import calc
def test_one(): assert calc(1) == 2
def test_two(): assert calc(2) == 3
def test_three(): assert calc(3) == 4
def test_constant(): assert True
def test_unchecked(): calc(8)
def local_helper(): assert calc(4) == 5
def test_through_helper(): local_helper()
'''
    other = b'from gepetto_devinfra.core import calc\ndef test_copy(): assert calc(1) == 2\n'
    alias = b'from gepetto_devinfra.core import calc as other\ndef test_alias(): assert other(1) == 2\n'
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
        'gepetto_devinfra/core.py': 'def calc(x): return x+1\n',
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


def test_collection_timeout_terminates_actual_descendant(tmp_path):
    import psutil
    pidfile = tmp_path/'child.pid'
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
    run = subprocess.run([sys.executable, '-B', '-m', 'gepetto_devinfra.test_justification.report',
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
                assert node.module.split('.')[0] in sys.stdlib_module_names
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 1 and node.module is None
                assert all(n.name in {'lines','observe','suspicion'} for n in node.names)
