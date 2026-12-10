"""Revision publication and PL activation against disposable Git repositories."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from os_devinfra import revisions as rev


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def git(root, *args):
    result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def init(root):
    root.mkdir()
    git(root, 'init', '-b', 'master')
    git(root, 'config', '--local', 'user.name', 'Synthetic PL')
    git(root, 'config', '--local', 'user.email', 'pl@example.invalid')
    git(root, 'config', '--local', 'core.autocrlf', 'false')


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    global_config = tmp_path / 'global.config'
    global_config.write_text('', encoding='utf-8')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(global_config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    for key in list(os.environ):
        if key.startswith('GIT_') and key not in ('GIT_CONFIG_GLOBAL', 'GIT_CONFIG_NOSYSTEM'):
            monkeypatch.delenv(key)
    source = tmp_path / 'source'
    product = tmp_path / 'product'
    init(source)
    init(product)
    package = source / 'os_devinfra'
    package.mkdir()
    (package / '__init__.py').write_text('"""Synthetic tool revision."""\n', encoding='utf-8')
    (source / 'engine.txt').write_text('committed engine bytes\n', encoding='utf-8')
    manifest = source / 'tools/bin/manifest.toml'
    manifest.parent.mkdir(parents=True)
    solo = b'fixture single executable v1\n'
    shell = b'audited bundle executable'
    runtime = b'audited adjacent runtime'
    manifest.write_text(f'''[[binary]]
name = "solo"
version = "1"
exe = "solo.exe"
sha256 = "{digest(b'single asset')}"
exe_sha256 = "{digest(solo)}"
[[binary]]
name = "shell"
version = "1"
exe = "shell/usr/bin/sh.exe"
bundle_dir = "shell"
sha256 = "{digest(b'bundle asset')}"
archive_members = [
 {{path="usr/bin/sh.exe", sha256="{digest(shell)}"}},
 {{path="usr/bin/runtime.dll", sha256="{digest(runtime)}"}},
]
''', encoding='utf-8')
    payload = tmp_path / 'payloads'
    (payload / 'shell/usr/bin').mkdir(parents=True)
    (payload / 'solo.exe').write_bytes(solo)
    (payload / 'shell/usr/bin/sh.exe').write_bytes(shell)
    (payload / 'shell/usr/bin/runtime.dll').write_bytes(runtime)
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'synthetic tested tool')
    (product / 'product.txt').write_text('product\n', encoding='utf-8')
    git(product, 'add', '.')
    git(product, 'commit', '-m', 'synthetic product')
    return source, git(source, 'rev-parse', 'HEAD'), product, product / '.git', payload


def publish(candidate):
    source, sha, product, common, payload = candidate
    export = rev.build_export(source, sha, common)
    return export


def test_publish_verify_and_deterministic_identity(candidate, tmp_path):
    source, sha, product, common, payload = candidate
    first = publish(candidate)
    assert first.path == common / 'gepetto-devinfra' / sha
    assert first == rev.verify_export(source, sha, first.path)
    assert first == publish(candidate)
    other = tmp_path / 'other-common'
    other.mkdir()
    second = rev.build_export(source, sha, other)
    assert second.identity == first.identity
    assert (second.path / rev.EXPORT_MARKER).read_bytes() == (first.path / rev.EXPORT_MARKER).read_bytes()


@pytest.mark.parametrize('layout', ['legacy', 'both', 'none'])
def test_export_carries_exactly_one_package_layout(candidate, layout):
    """D-16: an old `gepetto_devinfra` revision stays exportable; both or none refuse."""
    source, _, _, common, _ = candidate
    current, legacy = source / 'os_devinfra', source / 'gepetto_devinfra'
    if layout != 'both':
        git(source, 'mv', current.name, legacy.name)
    if layout == 'both':
        legacy.mkdir()
        (legacy / '__init__.py').write_text('"""Second layout."""\n', encoding='utf-8')
    if layout == 'none':
        git(source, 'mv', legacy.name, 'other_package')
    git(source, 'add', '.')
    git(source, 'commit', '-m', layout)
    sha = git(source, 'rev-parse', 'HEAD')
    if layout == 'legacy':
        assert rev.package_layout({name for name, *_ in rev.build_export(source, sha, common).files}) == legacy.name
        return
    with pytest.raises(rev.RevisionError, match='EXPORT_LAYOUT_INVALID'):
        rev.build_export(source, sha, common)
    assert not (common / 'gepetto-devinfra' / sha).exists()


def test_uncommitted_source_is_never_exported(candidate):
    source, sha, product, common, payload = candidate
    (source / 'engine.txt').write_text('UNCOMMITTED', encoding='utf-8')
    export = publish(candidate)
    assert (export.path / 'engine.txt').read_text() == 'committed engine bytes\n'


@pytest.mark.parametrize('damage', ['changed', 'extra', 'marker', 'extra-directory'])
def test_existing_tampered_export_refuses_without_repair(candidate, damage):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    target = export.path / 'engine.txt'
    if damage == 'changed':
        target.write_text('tampered', encoding='utf-8')
    elif damage == 'extra':
        (export.path / 'unexpected.py').write_text('foreign', encoding='utf-8')
    elif damage == 'extra-directory':
        (export.path / 'unexpected').mkdir()
    else:
        (export.path / rev.EXPORT_MARKER).write_text('{}', encoding='utf-8')
    with pytest.raises(rev.RevisionError, match='EXPORT_'):
        publish(candidate)
    if damage == 'changed':
        assert target.read_text() == 'tampered'


@pytest.mark.parametrize('revision', ['master', '0' * 40])
def test_only_existing_full_commit_sha_is_accepted(candidate, revision):
    source, sha, product, common, payload = candidate
    with pytest.raises(rev.RevisionError):
        rev.build_export(source, revision, common)
    assert not (common / 'gepetto-devinfra').exists()


def test_blob_revision_is_refused(candidate):
    source, sha, product, common, payload = candidate
    blob = git(source, 'rev-parse', 'HEAD:engine.txt')
    with pytest.raises(rev.RevisionError, match='REVISION_NOT_COMMIT'):
        rev.build_export(source, blob, common)


def test_archive_attribute_cannot_hide_committed_code(candidate):
    source, sha, product, common, payload = candidate
    (source / '.gitattributes').write_text('engine.txt export-ignore\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'unexportable tree')
    sha = git(source, 'rev-parse', 'HEAD')
    with pytest.raises(rev.RevisionError, match='EXPORT_CONTENT_MISMATCH'):
        rev.build_export(source, sha, common)
    assert not (common / 'gepetto-devinfra' / sha).exists()


def test_same_sha_concurrent_builds_publish_one_complete_export(candidate):
    source, sha, product, common, payload = candidate
    code = "from pathlib import Path; import sys; from os_devinfra.revisions import build_export; print(build_export(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3])).identity)"
    children = [subprocess.Popen([sys.executable, '-B', '-c', code, str(source), sha, str(common)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(2)]
    results = [child.communicate(timeout=60) for child in children]
    assert all(child.returncode == 0 for child in children), results
    assert results[0][0] == results[1][0]
    verified = rev.verify_export(source, sha, common / 'gepetto-devinfra' / sha)
    assert results[0][0].strip() == verified.identity
    assert sorted(p.name for p in (common / 'gepetto-devinfra').iterdir()) == [sha]


def test_interrupted_process_never_publishes_a_trusted_export(candidate):
    source, sha, product, common, payload = candidate
    code = '''import os,sys
from pathlib import Path
from os_devinfra import revisions as r
def interrupted(source, revision, stage, entries):
 (stage / "partial.py").write_text("partial")
 os._exit(73)
r._materialize=interrupted
r.build_export(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]))
'''
    child = subprocess.run([sys.executable, '-B', '-c', code, str(source), sha, str(common)], capture_output=True)
    assert child.returncode == 73
    root = common / 'gepetto-devinfra'
    assert list(root.glob('.export-*'))
    assert not (root / sha).exists()
    with pytest.raises(rev.RevisionError, match='EXPORT_MISSING'):
        rev.verify_export(source, sha, root / sha)
    with pytest.raises(rev.RevisionError, match='PUBLICATION_BUSY'):
        with rev._publication_lock(root, sha, timeout=0):
            pytest.fail('interrupted lock must not be stolen')


def test_binary_store_uses_export_manifest_and_preserves_bundle_layout(candidate):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    paths = rev.populate_binaries(export, common, payload)
    assert paths['solo'].parent.name == digest(b'single asset')
    assert paths['shell'].relative_to(common / 'gepetto-devinfra/bin-store').as_posix() == digest(b'bundle asset') + '/shell/usr/bin/sh.exe'
    assert (paths['shell'].parent / 'runtime.dll').read_bytes() == b'audited adjacent runtime'
    shutil.rmtree(payload)
    assert rev.resolve_binaries(export, common) == paths


def test_synthetic_solo_payload_read_failure_publishes_no_slot(candidate, monkeypatch):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    executable = payload / 'solo.exe'
    slot = common / 'gepetto-devinfra/bin-store' / digest(b'single asset')
    read_bytes = Path.read_bytes
    error = OSError(22, 'injected source read failure')

    def fail_source_read(path):
        if path == executable:
            raise error
        return read_bytes(path)

    monkeypatch.setattr(Path, 'read_bytes', fail_source_read)
    with pytest.raises(OSError) as caught:
        rev.populate_binaries(export, common, payload)
    assert caught.value is error
    assert not slot.exists()


def test_missing_binary_never_falls_back_to_source_or_path(candidate, monkeypatch):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    monkeypatch.setenv('PATH', str(payload))
    with pytest.raises(rev.RevisionError, match='BINARY_MISSING'):
        rev.resolve_binaries(export, common)


@pytest.mark.parametrize('damage', ['mismatch', 'extra', 'marker'])
def test_store_tamper_refuses_even_with_valid_source(candidate, damage):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    paths = rev.populate_binaries(export, common, payload)
    target = paths['solo']
    if damage == 'mismatch':
        target.write_bytes(b'wrong')
    elif damage == 'extra':
        (target.parent / 'foreign.exe').write_bytes(b'foreign')
    else:
        (target.parent / rev.BINARY_MARKER).write_bytes(b'{}')
    with pytest.raises(rev.RevisionError, match='BINARY_'):
        rev.populate_binaries(export, common, payload)


def test_bundle_all_sources_verified_before_slot_publication(candidate):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    (payload / 'shell/usr/bin/runtime.dll').write_bytes(b'tampered')
    with pytest.raises(rev.RevisionError, match='BINARY_SOURCE_HASH_MISMATCH'):
        rev.populate_binaries(export, common, payload)
    assert not (common / 'gepetto-devinfra/bin-store' / digest(b'bundle asset')).exists()


def test_manifest_tamper_cannot_redirect_resolution(candidate):
    source, sha, product, common, payload = candidate
    export = publish(candidate)
    (export.path / 'tools/bin/manifest.toml').write_text('', encoding='utf-8')
    with pytest.raises(rev.RevisionError, match='EXPORT_CONTENT_MISMATCH'):
        rev.resolve_binaries(export, common)


@pytest.mark.parametrize('failure', ['no-pl', 'revision', 'binary', 'config-lock'])
def test_activation_refusals_leave_config_byte_identical(candidate, failure):
    source, sha, product, common, payload = candidate
    before = (common / 'config').read_bytes()
    if failure == 'config-lock':
        (common / 'config.lock').write_bytes(b'other writer')
    with pytest.raises(rev.RevisionError):
        rev.activate(product, '0' * 40 if failure == 'revision' else sha,
                     source_root=source, binary_source=None if failure == 'binary' else payload,
                     pl=failure != 'no-pl')
    assert (common / 'config').read_bytes() == before
    if failure == 'config-lock':
        assert (common / 'config.lock').read_bytes() == b'other writer'


def test_activation_and_status_with_common_local_discovery(candidate):
    source, sha, product, common, payload = candidate
    git(product, 'config', '--local', rev.ROOT_KEY, str(source))
    before = (common / 'config').read_bytes()
    result = rev.activate(product, sha, binary_source=payload, pl=True)
    assert result['activated_revision'] == sha
    assert git(product, 'config', '--file', str(common / 'config'), rev.ROOT_KEY) == str(source)
    assert git(product, 'config', '--file', str(common / 'config'), rev.REVISION_KEY) == sha
    assert (common / 'config').read_bytes() != before
    state = rev.status(product)
    assert state['export_state'] == state['binary_store_state'] == 'VERIFIED'
    assert state['export_identity'] == result['export_identity']


def test_status_is_read_only_and_ignores_global_config(candidate, tmp_path):
    source, sha, product, common, payload = candidate
    global_config = Path(os.environ['GIT_CONFIG_GLOBAL'])
    global_config.write_text(f'[gepetto]\n devinfraRoot = "{source.as_posix()}"\n devinfraRevision = {sha}\n', encoding='utf-8')
    before = (common / 'config').read_bytes()
    state = rev.status(product)
    assert state['source_root'] is None and state['activated_revision'] is None
    assert 'ACTIVATION_UNCONFIGURED' in state['reason']
    assert (common / 'config').read_bytes() == before
    assert not (common / 'gepetto-devinfra').exists()


def test_linked_worktree_override_and_includes_are_ignored(candidate, tmp_path):
    source, sha, product, common, payload = candidate
    rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    linked = tmp_path / 'linked'
    git(product, 'worktree', 'add', '-b', 'lane', str(linked))
    git(product, 'config', '--local', 'extensions.worktreeConfig', 'true')
    git(linked, 'config', '--worktree', rev.ROOT_KEY, str(tmp_path / 'foreign'))
    git(linked, 'config', '--worktree', rev.REVISION_KEY, '0' * 40)
    includes = tmp_path / 'included.config'
    includes.write_text('[gepetto]\n devinfraRoot = /foreign\n devinfraRevision = ' + '0' * 40 + '\n', encoding='utf-8')
    git(product, 'config', '--local', 'include.path', str(includes))
    state = rev.status(linked)
    assert state['source_root'] == str(source) and state['activated_revision'] == sha
    assert state['export_state'] == 'VERIFIED'
    assert rev.common_directory(linked) == common
    assert rev.activate(linked, sha, pl=True)['source_root'] == str(source)


def test_config_compare_and_swap_preserves_concurrent_edit(candidate, monkeypatch):
    source, sha, product, common, payload = candidate
    original = rev._activate_config
    def changed(root, common, before, source, revision):
        git(root, 'config', '--local', 'synthetic.concurrent', 'retained')
        return original(root, common, before, source, revision)
    monkeypatch.setattr(rev, '_activate_config', changed)
    with pytest.raises(rev.RevisionError, match='CONFIG_CHANGED'):
        rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    assert git(product, 'config', '--local', 'synthetic.concurrent') == 'retained'
    assert rev.status(product)['activated_revision'] is None
    assert not (common / 'config.lock').exists()


def test_status_reports_export_and_binary_tamper(candidate):
    source, sha, product, common, payload = candidate
    result = rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    export = rev.verify_export(source, sha, Path(result['export']))
    paths = rev.resolve_binaries(export, common)
    paths['solo'].write_bytes(b'wrong')
    state = rev.status(product)
    assert state['export_state'] == 'VERIFIED' and state['binary_store_state'] == 'REFUSED'
    (export.path / 'engine.txt').write_bytes(b'wrong')
    assert rev.status(product)['export_state'] == 'REFUSED'


def test_ps_command_requires_pl_and_uses_explicit_roots(candidate):
    source, sha, product, common, payload = candidate
    wrapper = Path(__file__).resolve().parents[1] / 'tools/devinfra-revision.ps1'
    args = [shutil.which('pwsh'), '-NoProfile', '-File', str(wrapper), '-Action', 'Activate', '-RepoRoot', str(product), '-CanonicalPython', sys.executable, '-SourceRoot', str(source), '-Revision', sha, '-BinarySource', str(payload)]
    before = (common / 'config').read_bytes()
    refused = subprocess.run(args, capture_output=True, text=True)
    assert refused.returncode == 2 and 'PL_AUTHORIZATION_REQUIRED' in refused.stderr
    assert (common / 'config').read_bytes() == before
    allowed = subprocess.run([*args, '-PL'], capture_output=True, text=True)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    assert json.loads(allowed.stdout)['activated_revision'] == sha

def test_activation_commits_config_only_by_replacing_its_lock(candidate, tmp_path, monkeypatch):
    # A concurrent-reader race cannot prove atomicity deterministically and loses
    # os.replace to its own reader under load (BL-178 WO-1f-D). What makes a reader
    # unable to see a mixed pair is that the new bytes reach `config` only through
    # one OS rename of the fully written lock file, so that is what is pinned.
    source, sha, product, common, payload = candidate
    rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    config, lock = common / 'config', common / 'config.lock'
    before = config.read_bytes()
    second = tmp_path / 'second-source'
    shutil.copytree(source, second)
    (second / 'engine.txt').write_text('next tested revision', encoding='utf-8')
    git(second, 'add', '.')
    git(second, 'commit', '-m', 'second tested tool')
    next_sha = git(second, 'rev-parse', 'HEAD')
    commits = []
    real_replace = os.replace
    def replace(src, dst, *args, **kwargs):
        if Path(dst) == config:
            commits.append((Path(src), config.read_bytes(), Path(src).read_bytes(), os.stat(src).st_ino))
        return real_replace(src, dst, *args, **kwargs)
    monkeypatch.setattr(rev.os, 'replace', replace)
    rev.activate(product, next_sha, source_root=second, pl=True)
    after = config.read_bytes()
    # Untouched until the commit point, then exactly the lock file renamed in place.
    assert [(src, seen) for src, seen, _, _ in commits] == [(lock, before)]
    assert commits[0][2] == after != before
    assert os.stat(config).st_ino == commits[0][3]
    assert not lock.exists() and not list(common.glob('.gepetto-config-*'))
    assert rev.status(product)['activated_revision'] == next_sha


def test_git_symlink_entry_is_refused_without_materialization(candidate):
    source, sha, product, common, payload = candidate
    blob = git(source, 'rev-parse', 'HEAD:engine.txt')
    git(source, 'update-index', '--add', '--cacheinfo', '120000,' + blob + ',link')
    git(source, 'commit', '-m', 'unsupported symlink entry')
    revision = git(source, 'rev-parse', 'HEAD')
    with pytest.raises(rev.RevisionError, match='UNSUPPORTED_TREE_ENTRY'):
        rev.build_export(source, revision, common)
    assert not (common / 'gepetto-devinfra').exists()


def test_git_replace_refs_cannot_redirect_a_pinned_commit(candidate):
    source, sha, product, common, payload = candidate
    (source / 'engine.txt').write_text('replacement code', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'replacement revision')
    replacement = git(source, 'rev-parse', 'HEAD')
    git(source, 'replace', sha, replacement)
    export = rev.build_export(source, sha, common)
    assert export.revision == sha
    assert (export.path / 'engine.txt').read_text() == 'committed engine bytes\n'

def test_ambient_git_routing_cannot_redirect_activation(candidate, tmp_path, monkeypatch):
    source, sha, product, common, payload = candidate
    foreign = tmp_path / 'foreign-product'
    init(foreign)
    before = (foreign / '.git/config').read_bytes()
    monkeypatch.setenv('GIT_DIR', str(foreign / '.git'))
    monkeypatch.setenv('GIT_WORK_TREE', str(foreign))
    monkeypatch.setenv('GIT_OBJECT_DIRECTORY', str(foreign / '.git/objects'))
    monkeypatch.setenv('GIT_CONFIG_COUNT', '1')
    monkeypatch.setenv('GIT_CONFIG_KEY_0', rev.ROOT_KEY)
    monkeypatch.setenv('GIT_CONFIG_VALUE_0', str(foreign))
    result = rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    assert result['export'].startswith(str(common))
    assert rev.status(product)['source_root'] == str(source)
    assert (foreign / '.git/config').read_bytes() == before


def test_staging_cleanup_failure_precedes_config_commit(candidate, monkeypatch):
    source, sha, product, common, payload = candidate
    before = (common / 'config').read_bytes()
    unlink = Path.unlink
    refused = []
    def fail_once(path, *args, **kwargs):
        if path.name.startswith('.gepetto-config-') and not refused:
            refused.append(path)
            raise OSError('synthetic staging lock')
        return unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'unlink', fail_once)
    with pytest.raises(OSError, match='synthetic staging lock'):
        rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    assert refused and (common / 'config').read_bytes() == before
    assert not (common / 'config.lock').exists()
    assert not list(common.glob('.gepetto-config-*'))


@pytest.fixture
def cleanup_candidate(candidate):
    source, sha, product, common, payload = candidate
    rev.activate(product, sha, source_root=source, binary_source=payload, pl=True)
    (source / 'engine.txt').write_text('next tested revision', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'next tested revision')
    activated = git(source, 'rev-parse', 'HEAD')
    rev.activate(product, activated, source_root=source, binary_source=payload, pl=True)
    return product, common, sha, activated


def test_cleanup_ignores_unbound_terminal_archive(cleanup_candidate):
    from tests.test_run_bindings import state
    product, common, sha, activated = cleanup_candidate
    record = state()
    record['phase'] = 'RELEASED'
    archive = common / 'gepetto-run-archive'
    archive.mkdir()
    path = archive / 'historical.json'
    raw = json.dumps(record).encode()
    path.write_bytes(raw)
    assert rev.cleanup(product, sha, pl=True) == {'removed_export': sha}
    assert path.read_bytes() == raw
    assert (common / 'gepetto-devinfra' / activated).is_dir()


@pytest.mark.parametrize('case', ['active_nonterminal', 'unknown', 'corrupt'])
def test_cleanup_refuses_control_uncertainty(cleanup_candidate, case):
    from tests.test_run_bindings import state
    product, common, sha, activated = cleanup_candidate
    record = state()
    record['phase'] = 'ALIEN' if case == 'unknown' else 'INTEGRATING'
    if case.startswith('active_'):
        path = common / 'gepetto-run-state.json'
    else:
        archive = common / 'gepetto-run-archive'
        archive.mkdir()
        path = archive / 'historical.json'
    raw = b'{' if case == 'corrupt' else json.dumps(record).encode()
    path.write_bytes(raw)
    with pytest.raises(rev.RevisionError, match='CLEANUP_REFERENCED|CLEANUP_AMBIGUOUS|RUN_STATE_AMBIGUOUS'):
        rev.cleanup(product, sha, pl=True)
    assert path.read_bytes() == raw
    assert (common / 'gepetto-devinfra' / sha).is_dir()
    assert (common / 'gepetto-devinfra' / activated).is_dir()



def test_deep_export_keeps_private_archive_git_directory_short(candidate, tmp_path, monkeypatch):
    source, sha, product, common, payload = candidate
    common = tmp_path / ('c' * max(1, 163 - len(str(tmp_path))))
    common.mkdir()
    assert len(str(common)) >= 164
    assert len(str(common / 'gepetto-devinfra/.export-12345-abcdefgh/.archive-git-abcdefgh')) > 220
    commands = []
    run = subprocess.run
    def observed_run(argv, *args, **kwargs):
        if 'archive' in argv and '--format=tar' in argv:
            git_dir = Path(next(value.split('=', 1)[1] for value in argv if value.startswith('--git-dir=')))
            assert not git_dir.is_relative_to(common)
            assert len(str(git_dir)) <= 220
            commands.append(str(git_dir))
        return run(argv, *args, **kwargs)
    monkeypatch.setattr(subprocess, 'run', observed_run)
    export = rev.build_export(source, sha, common)
    assert commands and all(not Path(path).exists() for path in commands)
    assert export.path == common / 'gepetto-devinfra' / sha
    committed = subprocess.run(['git', '-C', str(source), 'show', sha + ':engine.txt'], capture_output=True, check=True).stdout
    assert (export.path / 'engine.txt').read_bytes() == committed
    assert rev.verify_export(source, sha, export.path) == export


def update_candidate(candidate):
    source, old, product, common, payload = candidate
    rev.activate(product, old, source_root=source, binary_source=payload, pl=True)
    (source / 'engine.txt').write_text('next explicitly approved revision\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'next qualified synthetic revision')
    return source, old, git(source, 'rev-parse', 'HEAD'), product, common, payload


def test_update_exact_revision_and_default_wrapper_context(candidate, tmp_path):
    source, old, product, common, payload = candidate
    rev.activate(product, old, source_root=source, binary_source=payload, pl=True)
    tool = Path(__file__).resolve().parents[1]
    shutil.copy2(tool / 'tools/devinfra-revision.ps1', source / 'tools/devinfra-revision.ps1')
    shutil.copy2(tool / 'os_devinfra/revisions.py', source / 'os_devinfra/revisions.py')
    shutil.copytree(payload, source / 'tools/bin', dirs_exist_ok=True)
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'qualified synthetic update tool')
    new = git(source, 'rev-parse', 'HEAD')
    (source / 'engine.txt').write_text('later unapproved HEAD\n', encoding='utf-8')
    git(source, 'add', '.')
    git(source, 'commit', '-m', 'not the approved update target')
    assert git(source, 'rev-parse', 'HEAD') != new
    (product / 'os_organism').mkdir()
    (product / 'os_organism/__init__.py').write_text('')
    (product / 'pyproject.toml').write_text('[project]\nname="disposable-product"\nversion="1"\n')
    (product / 'uv.lock').write_text('version = 1\n')
    venv = product / '.venv'
    (venv / 'Scripts').mkdir(parents=True)
    shutil.copy2(sys.executable, venv / 'Scripts/python.exe')
    shutil.copy2(Path(sys.prefix) / 'pyvenv.cfg', venv / 'pyvenv.cfg')
    nested = product / 'os_organism'
    args = [shutil.which('pwsh'), '-NoProfile', '-File', str(source / 'tools/devinfra-revision.ps1'),
            '-Action', 'Update', '-Revision', new, '-PL']
    # The verdict carries em dashes. Pin both ends of the byte stream so the
    # assertion does not depend on the host shell: a PowerShell host exports
    # PYTHONIOENCODING=utf-8 while the locale codec here is cp1252 (BL-182 R5).
    environment = {**os.environ, 'PYTHONIOENCODING': 'utf-8'}
    completed = subprocess.run(args, cwd=nested, capture_output=True, encoding='utf-8', timeout=45, env=environment)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result['operation'] == 'update' and result['activated_revision'] == new
    assert result['export_state'] == result['binary_store_state'] == 'VERIFIED'
    assert completed.stderr.strip() == f'[PASS] DevInfra Update — {new} — Export VERIFIED — Binaries VERIFIED'
    assert rev.status(product)['activated_revision'] == new
    committed = subprocess.run(['git', '-C', str(source), 'show', new + ':engine.txt'],
                               capture_output=True, check=True, timeout=10).stdout
    assert (Path(result['export']) / 'engine.txt').read_bytes() == committed
    (tmp_path / 'update-transition.json').write_text(json.dumps({
        'old_revision': old, 'approved_revision': new,
        'unapproved_head': git(source, 'rev-parse', 'HEAD'),
        'argv': args, 'stdout': completed.stdout, 'stderr': completed.stderr,
        'verified_status': rev.status(product),
    }, indent=2))
    assert rev.verify_export(source, old, common / 'gepetto-devinfra' / old)
    assert rev.cleanup(product, old, pl=True) == {'removed_export': old}
    assert rev.status(product)['activated_revision'] == new


@pytest.mark.parametrize('failure', ['no-pl', 'active', 'recoverable', 'writer'])
def test_update_refusals_preserve_previous_activation(candidate, failure, capsys):
    from tests.test_run_bindings import state
    source, old, new, product, common, payload = update_candidate(candidate)
    before = (common / 'config').read_bytes()
    args = ['update', '--repo-root', str(product), '--source-root', str(source),
            '--binary-source', str(payload), '--revision', new]
    if failure != 'no-pl':
        args += ['--pl']
    if failure in ('active', 'recoverable'):
        record = state()
        record['phase'] = 'INTEGRATING'
        path = common / 'gepetto-run-state.json'
        if failure != 'active':
            (common / 'gepetto-run-archive').mkdir()
            path = common / 'gepetto-run-archive/recovery.json'
        record['devinfra'] = rev.selected_binding(product)['binding']
        path.write_text(json.dumps(record))
        control_before = path.read_bytes()
    elif failure == 'writer':
        path = common / 'index.lock'
        path.write_text('another owner')
    assert rev.main(args) == 2
    output = capsys.readouterr()
    assert '[BLOCK] DevInfra Update' in output.err and '[PASS]' not in output.err
    assert (common / 'config').read_bytes() == before
    assert rev.status(product)['activated_revision'] == old
    if failure in ('active', 'recoverable'):
        assert path.read_bytes() == control_before
    if failure == 'active':
        assert rev.selected_binding(product, require_run=True)['binding']['revision'] == old


def test_update_integrity_failure_has_no_success_verdict(candidate, capsys):
    source, old, new, product, common, payload = update_candidate(candidate)
    before = (common / 'config').read_bytes()
    export = rev.build_export(source, new, common)
    (export.path / 'engine.txt').write_bytes(b'tampered')
    assert rev.main(['update', '--repo-root', str(product), '--revision', new,
                     '--source-root', str(source), '--binary-source', str(payload), '--pl']) == 2
    output = capsys.readouterr()
    assert '[BLOCK] DevInfra Update' in output.err and '[PASS]' not in output.err
    assert 'EXPORT_CONTENT_MISMATCH' in output.err
    assert (common / 'config').read_bytes() == before
    assert rev.status(product)['export_state'] == rev.status(product)['binary_store_state'] == 'VERIFIED'
    assert rev.status(product)['activated_revision'] == old


def test_update_rechecks_run_conflict_at_commit(candidate, monkeypatch):
    source, old, new, product, common, payload = update_candidate(candidate)
    before = (common / 'config').read_bytes()
    original = rev.populate_binaries
    def run_started(*args, **kwargs):
        result = original(*args, **kwargs)
        (common / 'gepetto-run-state.json').write_text('new run acquired')
        return result
    monkeypatch.setattr(rev, 'populate_binaries', run_started)
    with pytest.raises(rev.RevisionError, match='UPDATE_CONFLICT'):
        rev.update(product, new, source_root=source, binary_source=payload, pl=True)
    assert (common / 'config').read_bytes() == before


def test_update_final_status_failure_never_prints_pass(candidate, monkeypatch, capsys):
    source, old, new, product, common, payload = update_candidate(candidate)
    original = rev.status
    monkeypatch.setattr(rev, 'status', lambda root: original(root) | {'binary_store_state': 'REFUSED'})
    assert rev.main(['update', '--repo-root', str(product), '--revision', new,
                     '--source-root', str(source), '--binary-source', str(payload), '--pl']) == 2
    output = capsys.readouterr()
    assert 'UPDATE_FINAL_VERIFICATION_FAILED' in output.err and '[PASS]' not in output.err
