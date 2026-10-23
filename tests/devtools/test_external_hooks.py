"""Real product hooks against isolated regular and linked repositories."""
import subprocess
from pathlib import Path

import pytest

from tests.process_support import TOOL_ROOT, install_fixture_interpreters, product_pythonpath
from tests.devtools.dev_lanes_harness import _git, _posix_sh, _posix_sh_env

pytestmark = pytest.mark.process


@pytest.mark.parametrize('linked', [False, True])
@pytest.mark.parametrize('merge_location', ['worktree', 'absent', 'common-only'])
def test_merge_guard_uses_worktree_merge_head_and_common_state_without_key(lanes, tmp_path, linked, merge_location):
    _git(lanes.repo, 'config', '--local', '--unset', 'gepetto.devinfraRoot')
    if linked:
        root = tmp_path / 'linked'
        _git(lanes.repo, 'worktree', 'add', '--detach', str(root), 'master')
        _git(root, 'symbolic-ref', 'HEAD', 'refs/heads/master')
        install_fixture_interpreters(root)
    else:
        _git(lanes.repo, 'switch', 'master')
        root = lanes.repo
    git_dir = Path(_git(root, 'rev-parse', '--absolute-git-dir').stdout.strip())
    lanes.write_state(hash_overrides={'head': _git(root, 'rev-parse', 'HEAD').stdout.strip()})
    if merge_location == 'worktree':
        (git_dir / 'MERGE_HEAD').write_text(lanes.sha(lanes.branch) + '\n', encoding='ascii')
    elif merge_location == 'common-only' and linked:
        (lanes.common_dir / 'MERGE_HEAD').write_text(lanes.sha(lanes.branch) + '\n', encoding='ascii')
    env = _posix_sh_env(root)
    env['PYTHONPATH'] = product_pythonpath(root)
    result = subprocess.run([_posix_sh(root), str(root / '.githooks/prepare-commit-msg'), 'message', 'merge'], cwd=root, env=env, capture_output=True, text=True)
    assert (result.returncode == 0) == (merge_location == 'worktree'), result.stdout + result.stderr
    if merge_location != 'worktree':
        assert 'MERGE_HEAD required' in result.stderr
    assert lanes.state_path.is_file()
    assert not (git_dir / 'gepetto-run-state.json').exists() or git_dir == lanes.common_dir


@pytest.mark.parametrize('source', ['local', 'missing', 'global-only', 'system-only', 'worktree-only', 'worktree-override', 'command-override', 'include-only', 'missing-root', 'relative-root', 'foreign-origin'])
def test_bound_push_ignores_discovery_and_all_config_overrides(lanes, tmp_path, source):
    assert lanes.run('prepare').returncode == 0
    assert lanes.run('verify').returncode == 0
    assert lanes.run_git('commit', '--no-edit').returncode == 0
    env = {}
    if source != 'local':
        _git(lanes.repo, 'config', '--local', '--unset', 'gepetto.devinfraRoot')
    config = tmp_path / 'foreign.config'
    config.write_text('[gepetto]\n devinfraRoot = "' + TOOL_ROOT.as_posix() + '"\n', encoding='utf-8')
    if source == 'global-only':
        env['GIT_CONFIG_GLOBAL'] = str(config)
    elif source == 'system-only':
        env['GIT_CONFIG_SYSTEM'] = str(config)
        env['GIT_CONFIG_NOSYSTEM'] = '0'
    elif source in ('worktree-only', 'worktree-override'):
        _git(lanes.repo, 'config', '--local', 'extensions.worktreeConfig', 'true')
        _git(lanes.repo, 'config', '--worktree', 'gepetto.devinfraRoot', str(tmp_path / 'foreign'))
        if source == 'worktree-override':
            _git(lanes.repo, 'config', '--local', 'gepetto.devinfraRoot', str(TOOL_ROOT))
    elif source == 'command-override':
        _git(lanes.repo, 'config', '--local', 'gepetto.devinfraRoot', str(TOOL_ROOT))
        env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='gepetto.devinfraRoot', GIT_CONFIG_VALUE_0=str(tmp_path / 'foreign'))
    elif source == 'include-only':
        _git(lanes.repo, 'config', '--local', 'include.path', str(config))
    elif source == 'missing-root':
        _git(lanes.repo, 'config', '--local', 'gepetto.devinfraRoot', str(tmp_path / 'absent'))
    elif source == 'relative-root':
        _git(lanes.repo, 'config', '--local', 'gepetto.devinfraRoot', '.')
    elif source == 'foreign-origin':
        _git(lanes.repo, 'config', '--local', 'gepetto.devinfraRoot', str(TOOL_ROOT))
        package = lanes.repo / 'gepetto_devinfra'
        package.mkdir()
        (package / '__init__.py').write_text("raise RuntimeError('foreign initializer executed')\n", encoding='utf-8')
    result = lanes.run_git('push', 'origin', 'master', env=env)
    allowed = source != 'foreign-origin'
    assert (result.returncode == 0) == allowed, result.stdout + result.stderr
    if not allowed:
        reason = 'DEVINFRA_ORIGIN_MISMATCH'
        assert reason in result.stderr, result.stdout + result.stderr
        assert 'foreign initializer executed' not in result.stderr


def test_lane_push_needs_no_discovery(lanes):
    _git(lanes.repo, 'config', '--local', '--unset', 'gepetto.devinfraRoot')
    lanes.disable_canonical_python('missing')
    result = lanes.run_git('push', 'origin', lanes.branch)
    assert result.returncode == 0, result.stdout + result.stderr

def test_external_controller_and_hooks_share_linked_state_and_archive(lanes, tmp_path):
    primary = lanes.repo
    root = tmp_path / 'linked-integration'
    _git(primary, 'worktree', 'add', '-b', 'integration/linked-return', str(root), 'master')
    _git(root, 'push', '-u', 'origin', 'integration/linked-return')
    install_fixture_interpreters(root)
    lanes.repo = root
    _git(root, 'config', '--local', 'extensions.worktreeConfig', 'true')
    _git(root, 'config', '--worktree', 'gepetto.devinfraRoot', str(tmp_path / 'ignored-override'))
    assert lanes.run('prepare').returncode == 0
    assert lanes.run('verify').returncode == 0
    assert lanes.state_path == primary / '.git/gepetto-run-state.json'
    run_id = lanes.state()['run_id']
    assert lanes.run_git('commit', '--no-edit').returncode == 0
    pushed = lanes.run_git('push', 'origin', 'master')
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    refused = lanes.run('abort')
    assert refused.returncode == 2
    assert lanes.state()['run_id'] == run_id
    released = lanes.run('release')
    assert released.returncode == 0, released.stdout + released.stderr
    assert not lanes.state_path.exists()
    archives = lanes.archived_states()
    assert any(state['run_id'] == run_id and state['phase'] == 'RELEASED' for state in archives.values())
    assert lanes.archive_dir == primary / '.git/gepetto-run-archive'
    assert not lanes.staging_litter()



def test_activation_b_cannot_redirect_a_recovery_verify_or_push(lanes, tmp_path):
    import json
    from gepetto_devinfra import revisions
    assert lanes.run('prepare').returncode == 0
    a = lanes.state()['devinfra']
    b_source = tmp_path / 'tested-b'
    _git(tmp_path, 'clone', a['source_root'], str(b_source))
    _git(b_source, 'config', 'user.name', 'Synthetic PL')
    _git(b_source, 'config', 'user.email', 'pl@example.invalid')
    (b_source / 'revision-b.txt').write_text('tested B\n', encoding='utf-8')
    _git(b_source, 'add', '.')
    _git(b_source, '-c', 'core.hooksPath=NUL', 'commit', '-m', 'tested B')
    sha = _git(b_source, 'rev-parse', 'HEAD').stdout.strip()
    revisions.activate(lanes.repo, sha, source_root=b_source, pl=True)
    resumed = lanes.raw_run('recover', 'resume', '-Apply')
    assert resumed.returncode == 0, resumed.stdout + resumed.stderr
    assert lanes.state()['devinfra'] == a
    assert a['revision'] in resumed.stdout
    assert lanes.run('verify').returncode == 0
    assert lanes.state()['devinfra'] == a
    assert lanes.run_git('commit', '--no-edit').returncode == 0
    pushed = lanes.run_git('push', 'origin', 'master')
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
    assert lanes.state()['devinfra'] == a


@pytest.mark.parametrize('fault', ['missing-binding', 'wrong-identity', 'tampered-export'])
def test_bound_push_refuses_missing_or_tampered_binding(lanes, fault):
    import json
    assert lanes.run('prepare').returncode == 0
    assert lanes.run('verify').returncode == 0
    assert lanes.run_git('commit', '--no-edit').returncode == 0
    state = lanes.state()
    if fault == 'missing-binding':
        del state['devinfra']
    elif fault == 'wrong-identity':
        state['devinfra']['export_identity'] = 'sha256:' + '0' * 64
    else:
        path = lanes.common_dir / 'gepetto-devinfra' / state['devinfra']['revision'] / 'gepetto_devinfra/quality/integration.py'
        path.write_text(path.read_text(encoding='utf-8') + '\n# tamper\n', encoding='utf-8')
    lanes.state_path.write_text(json.dumps(state), encoding='ascii')
    result = lanes.run_git('push', 'origin', 'master')
    assert result.returncode != 0
    assert 'RUN_BOUND_EXPORT_REFUSED' in result.stderr



def test_export_execution_does_not_require_inherited_bytecode_suppression(lanes, monkeypatch):
    from gepetto_devinfra import revisions
    monkeypatch.delenv('PYTHONDONTWRITEBYTECODE', raising=False)
    prepared = lanes.run('prepare')
    assert prepared.returncode == 0, prepared.stdout + prepared.stderr
    verified = lanes.run('verify')
    assert verified.returncode == 0, verified.stdout + verified.stderr
    binding = lanes.state()['devinfra']
    export = lanes.common_dir / 'gepetto-devinfra' / binding['revision']
    child = lanes.drive_controller("$r = Invoke-CanonicalPython @('-c', 'import os; assert os.environ.get(\"PYTHONDONTWRITEBYTECODE\") == \"1\"') -Quiet; if ($r.Code -ne 0) { throw 'bytecode flag not inherited' }")
    assert child.returncode == 0, child.stdout + child.stderr
    assert not list(export.rglob('__pycache__'))
    verified_after = revisions.verify_export(binding['source_root'], binding['revision'], export)
    assert verified_after.identity == binding['export_identity']



def test_bound_recovery_never_loads_a_mutable_checkout_verifier(lanes, tmp_path):
    import shutil
    assert lanes.run('prepare').returncode == 0
    binding = lanes.state()['devinfra']
    entry = tmp_path / 'mutable-checkout/tools/dev-lanes.ps1'
    entry.parent.mkdir(parents=True)
    shutil.copyfile(TOOL_ROOT / 'tools/dev-lanes.ps1', entry)
    poison = entry.parent.parent / 'gepetto_devinfra/revisions.py'
    poison.parent.mkdir()
    poison.write_text("raise RuntimeError('mutable checkout verifier executed')\n", encoding='utf-8')
    result = subprocess.run([shutil.which('pwsh'), '-NoProfile', '-File', str(entry),
        'recover', 'resume', '-Apply', '-RepoRoot', str(lanes.repo),
        '-CanonicalPython', str(lanes.canonical_python)], cwd=lanes.repo, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert binding['revision'] in result.stdout
    assert lanes.state()['devinfra'] == binding
    assert 'mutable checkout verifier executed' not in result.stdout + result.stderr


def test_unicode_source_binding_stays_ascii_readable_by_the_unchanged_merge_hook(lanes, tmp_path):
    from gepetto_devinfra import revisions
    from tests.process_support import fixture_binding
    a = fixture_binding(lanes.repo)
    source = tmp_path / 'tested-\u03a9'
    _git(tmp_path, 'clone', a['source_root'], str(source))
    revisions.activate(lanes.repo, a['revision'], source_root=source, pl=True)
    prepared = lanes.run('prepare')
    assert prepared.returncode == 0, prepared.stdout + prepared.stderr
    assert lanes.state()['devinfra']['source_root'] == str(source.resolve())
    lanes.state_path.read_bytes().decode('ascii')
    verified = lanes.run('verify')
    assert verified.returncode == 0, verified.stdout + verified.stderr
    committed = lanes.run_git('commit', '--no-edit')
    assert committed.returncode == 0, committed.stdout + committed.stderr
    pushed = lanes.run_git('push', 'origin', 'master')
    assert pushed.returncode == 0, pushed.stdout + pushed.stderr
