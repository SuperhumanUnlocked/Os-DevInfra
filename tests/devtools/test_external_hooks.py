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
    env = _posix_sh_env()
    env['PYTHONPATH'] = product_pythonpath(root)
    result = subprocess.run([_posix_sh(), str(root / '.githooks/prepare-commit-msg'), 'message', 'merge'], cwd=root, env=env, capture_output=True, text=True)
    assert (result.returncode == 0) == (merge_location == 'worktree'), result.stdout + result.stderr
    if merge_location != 'worktree':
        assert 'MERGE_HEAD required' in result.stderr
    assert lanes.state_path.is_file()
    assert not (git_dir / 'gepetto-run-state.json').exists() or git_dir == lanes.common_dir


@pytest.mark.parametrize('source', ['local', 'missing', 'global-only', 'system-only', 'worktree-only', 'worktree-override', 'command-override', 'include-only', 'missing-root', 'relative-root', 'foreign-origin'])
def test_push_discovery_is_only_common_local_config(lanes, tmp_path, source):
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
    allowed = source in ('local', 'worktree-override', 'command-override')
    assert (result.returncode == 0) == allowed, result.stdout + result.stderr
    if not allowed:
        reason = {'missing-root': 'DEVINFRA_ROOT_MISSING', 'relative-root': 'DEVINFRA_ROOT_INVALID', 'foreign-origin': 'DEVINFRA_ORIGIN_MISMATCH'}.get(source, 'DEVINFRA_DISCOVERY_MISSING')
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
