"""Tracked bytes and optional pytest collection; no gate or product imports."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid


class ObservationError(RuntimeError):
    pass


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def git(root: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_OPTIONAL_LOCKS='0', GIT_NO_REPLACE_OBJECTS='1')
    try:
        result = subprocess.run(('git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
            '-C', str(root), *args), capture_output=True, timeout=30, env=env)
    except (OSError, subprocess.SubprocessError) as error:
        raise ObservationError(str(error)) from error
    if result.returncode:
        raise ObservationError('git read failed: ' + result.stderr.decode('utf-8', 'replace').strip())
    return result.stdout


@dataclass(frozen=True)
class Snapshot:
    root: Path
    tracked: tuple[str, ...]
    content: dict[str, bytes | None]
    unavailable: dict[str, str]
    state: dict


def snapshot(root: Path) -> Snapshot:
    root = root.resolve()
    if Path(git(root, 'rev-parse', '--show-toplevel').decode().strip()).resolve() != root:
        raise ObservationError('repo-root must be the exact worktree root')
    def names(*args):
        return tuple(sorted(set(filter(None, git(root, *args).decode('utf-8').split('\0')))))
    tracked = names('ls-files', '-z')
    all_names = names('ls-files', '--cached', '--others', '--exclude-standard', '-z')
    hashes, content, unavailable = {}, {}, {}
    try:
        for name in all_names:
            path = root / name
            if path.is_symlink():
                hashes[name] = {'symlink': os.readlink(path)}
                unavailable[name] = 'symbolic link not followed'
                content[name] = None
            elif not path.resolve().is_relative_to(root):
                hashes[name] = {'outside_root': True}
                unavailable[name] = 'path escapes worktree; not followed'
                content[name] = None
            elif not path.is_file():
                hashes[name] = {'missing': True}
                unavailable[name] = 'tracked file missing or not a regular file'
                content[name] = None
            else:
                raw = path.read_bytes()
                hashes[name] = digest(raw)
                content[name] = raw
    except OSError as error:
        raise ObservationError('cannot bind observed bytes: ' + str(error)) from error
    state = dict(head=git(root, 'rev-parse', 'HEAD').decode().strip(),
        branch=git(root, 'branch', '--show-current').decode().strip() or None,
        porcelain=git(root, 'status', '--porcelain', '--untracked-files=all').decode('utf-8'),
        index_sha256=digest(git(root, 'ls-files', '--stage', '-z')),
        files=hashes, untracked=sorted(set(all_names)-set(tracked)))
    state['fingerprint'] = digest(json.dumps(state, sort_keys=True).encode())
    return Snapshot(root, tracked, content, unavailable, state)


EXCLUDED_PARTS = frozenset({'.venv', 'venv', 'node_modules', 'vendor', 'vendored',
                           'generated', '__pycache__', 'build', 'dist'})
EXCLUDED_FILES = frozenset({'docs/quality/CATALOG_MAP.md'})
SOURCE_SUFFIXES = frozenset({'.py', '.ps1', '.psm1', '.sh', '.js', '.mjs', '.cjs', '.bat', '.cmd'})


def category(path: str) -> str:
    parts = Path(path).parts
    if path in EXCLUDED_FILES or any(p.lower() in EXCLUDED_PARTS for p in parts):
        return 'EXCLUDED'
    name = parts[-1]
    if path.startswith('tests/') and 'fixtures' in parts:
        return 'HARNESS'
    if path.startswith('gepetto_devinfra/test_justification/'):
        return 'OTHER_CODE'
    if path.startswith('.githooks/') or (path.startswith(('gepetto_devinfra/', 'tools/'))
                                       and Path(path).suffix in SOURCE_SUFFIXES):
        return 'ENGINE'
    if Path(path).suffix in SOURCE_SUFFIXES and (name.startswith('test_')
            or Path(name).stem.endswith('_test') or '.test.' in name):
        return 'SELF_TEST'
    if path.startswith('tests/') or name == 'conftest.py':
        return 'HARNESS'
    if Path(path).suffix in SOURCE_SUFFIXES:
        return 'OTHER_CODE'
    if Path(path).suffix.lower() in {'.md', '.rst', '.txt'}:
        return 'DOCUMENTATION'
    if Path(path).suffix.lower() in {'.json', '.toml', '.ini', '.cfg', '.yaml', '.yml', '.lock'}:
        return 'CONFIGURATION'
    return 'OTHER_ASSET'


COLLECT_PLUGIN = '''import json, os, sys
from pathlib import Path
initial=[]; errors=[]; deselected=[]
def pytest_itemcollected(item): initial.append(item.nodeid)
def pytest_collectreport(report):
 if report.failed: errors.append(str(report.longrepr))
def pytest_deselected(items): deselected.extend(i.nodeid for i in items)
def pytest_sessionfinish(session,exitstatus):
 Path(os.environ['DIAGNOSTIC_COLLECTION_OUTPUT']).write_text(json.dumps(dict(
  nonce=os.environ['DIAGNOSTIC_COLLECTION_NONCE'], python=sys.executable, python_version=sys.version,
  exit=exitstatus, initial=initial,
  errors=errors, deselected=deselected, nodes=[i.nodeid for i in session.items])))
'''


def collect(source: Snapshot, python: Path, timeout: float) -> dict:
    """An UNKNOWN result never exposes a partial node count as complete evidence."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ObservationError('collection timeout must be finite and positive')
    result = dict(nodes=None, argv=None, exit_code=None, seconds=None, interpreter_version=None,
                  interpreter=str(python.resolve()), unknown=None,
                  source_head=source.state['head'], source_fingerprint=source.state['fingerprint'], complete=False,
                  interpreter_sha256=None)
    def unknown(reason):
        result['unknown'] = reason
        return result
    targets = [p for p in source.tracked if category(p) == 'SELF_TEST' and p.endswith('.py')]
    if any(source.content.get(p) is None for p in targets):
        return unknown('a tracked test module is unavailable')
    if not python.is_file():
        return unknown('collection interpreter missing')
    result['interpreter_sha256'] = digest(python.read_bytes())
    if not targets:
        result['nodes'] = []
        result['complete'] = True
        return result
    base = Path(tempfile.gettempdir()).resolve()
    if base.is_relative_to(source.root):
        return unknown('collection TEMP lies inside observed repository')
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='gdi-observe-', dir=base) as directory:
        scratch = Path(directory)
        (scratch/'diagnostic_collection.py').write_text(COLLECT_PLUGIN)
        output = scratch/'nodes.json'
        config = next((source.root/p for p in ('pytest.ini', 'pyproject.toml', 'tox.ini', 'setup.cfg')
                       if (source.root/p).is_file()), None)
        if config is None:
            config = scratch/'pytest.ini'
            config.write_text('[pytest]\n')
        argv = [str(python.resolve()), '-B', '-m', 'pytest', '--collect-only', '-q', '-n', '0',
            '-p', 'no:cacheprovider', '-p', 'diagnostic_collection', '-c', str(config),
            '-o', 'addopts=', '--basetemp='+str(scratch/'base'),
            '--rootdir='+str(source.root), '--confcutdir='+str(source.root), *targets]
        result['argv'] = argv
        nonce = uuid.uuid4().hex
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
            PYTHONPATH=os.pathsep.join((str(scratch), str(source.root))),
            TEMP=str(scratch), TMP=str(scratch), DIAGNOSTIC_COLLECTION_OUTPUT=str(output),
            DIAGNOSTIC_COLLECTION_NONCE=nonce)
        for key in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS'):
            env.pop(key, None)
        try:
            process = subprocess.Popen(argv, cwd=source.root, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                start_new_session=os.name != 'nt')
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                if os.name == 'nt':
                    subprocess.run(('taskkill', '/PID', str(process.pid), '/T', '/F'),
                                   capture_output=True, timeout=15, check=True)
                else:
                    import signal
                    os.killpg(process.pid, signal.SIGKILL)
                process.communicate(timeout=15)
                return unknown('collection process tree exceeded timeout')
            result['exit_code'] = process.returncode
            if process.returncode not in (0, 5):
                return unknown('collection failed: ' + (stdout+'\n'+stderr)[-1600:])
            payload = json.loads(output.read_text())
            nodes = payload['nodes']
            if (payload['nonce'] != nonce or payload['exit'] != process.returncode
                    or Path(payload['python']).resolve() != python.resolve()
                    or payload['errors'] or payload['deselected']
                    or not isinstance(nodes, list) or not all(isinstance(n, str) for n in nodes)
                    or len(nodes) != len(set(nodes)) or sorted(payload['initial']) != sorted(nodes)):
                return unknown('collection incomplete, deselected or inconsistent')
            for node in nodes:
                file = node.partition('::')[0]
                if '::' not in node or file not in targets:
                    return unknown('collection returned foreign node identity')
            if digest(python.read_bytes()) != result['interpreter_sha256']:
                return unknown('collection interpreter bytes changed')
            result['nodes'] = sorted(nodes)
            result['interpreter_version'] = payload['python_version']
            result['complete'] = True
            return result
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as error:
            return unknown('collection unavailable: ' + str(error))
        finally:
            result['seconds'] = round(time.perf_counter()-start, 6)
