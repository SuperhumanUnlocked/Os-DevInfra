"""Bounded, source/world-bound consumer collection for gate-aware E2 checks.

Diagnostic only: no EvidencePlan, receipt, activation or persistent cache.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
from typing import NamedTuple
import uuid


class ConsumerNode(NamedTuple):
    nodeid: str
    markers: frozenset[str]


_CACHE: dict[tuple, tuple[ConsumerNode, ...]] = {}
COLLECTION_TIMEOUT = 30


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def source_identity(root, required=()):
    """Current HEAD, index and exact tracked/untracked nonignored file bytes."""
    return _source_state(root, required)[0]


def _source_state(root, required=()):
    from ..revisions import _git_environment
    from .identity import ContractError
    root = Path(root).resolve()
    env = _git_environment()
    def git(args):
        result = subprocess.run(['git', '--no-replace-objects', '-C', str(root), *args],
                                env=env, capture_output=True, timeout=10)
        if result.returncode:
            raise ContractError('CONSUMER_COLLECTION_SOURCE: Git identity unavailable')
        return result.stdout
    inside = {}
    def file_digest(name):
        path = root / name
        try:
            info = os.lstat(path)
        except OSError:
            info = None
        # Per-file resolve() dominated the walk. A plain non-reparse file resolves to
        # its resolved directory plus its name, so each directory is resolved once;
        # links, reparse points, missing or unstatable entries keep the exact checks.
        if (info is not None and stat.S_ISREG(info.st_mode)
                and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            if path.parent not in inside:
                inside[path.parent] = path.parent.resolve().is_relative_to(root)
            if inside[path.parent]:
                return name.encode() + b'\0' + hashlib.sha256(path.read_bytes()).digest()
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            raise ContractError('CONSUMER_COLLECTION_SOURCE: unsafe source path ' + name)
        return name.encode() + b'\0' + (hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b'<missing>')
    # Concurrent only for cost: outputs are consumed in the sequential order, so the
    # first refusal raised is that of the one-by-one calls.
    with ThreadPoolExecutor(max_workers=4) as pool:
        outputs = pool.map(git, (
            ('rev-parse', '--show-toplevel'), ('rev-parse', 'HEAD'), ('ls-files', '--stage', '-z'),
            ('ls-files', '-z', '--cached', '--others', '--exclude-standard')))
        if Path(next(outputs).decode().strip()).resolve() != root:
            raise ContractError('CONSUMER_COLLECTION_SOURCE: exact product root required')
        digest = hashlib.sha256(next(outputs) + next(outputs))
        names = sorted(set(next(outputs).decode().split('\0')) - {''})
    _require_bound(root, set(names), required)
    for name in names:
        digest.update(file_digest(name))
    return digest.hexdigest(), frozenset(names)


def _require_bound(root, names, required):
    from .identity import ContractError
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
    if not inputs <= names:
        raise ContractError('CONSUMER_COLLECTION_UNBOUND_SOURCE: ' + ', '.join(sorted(inputs - names)))


def _environment(root):
    env = {k: v for k, v in os.environ.items()
           if k not in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'PYTEST_CURRENT_TEST')
           and not k.startswith(('PYTEST_XDIST_', 'GEPETTO_PROVIDER_'))}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env['PYTHONPATH'] = os.pathsep.join((str(root), str(Path(__file__).resolve().parents[2])))
    return env


def _world_identity(binding):
    from .consumer_map import _venv_fingerprint
    python = binding.interpreter
    cfg = python.parents[1] / 'pyvenv.cfg'
    digest = hashlib.sha256()
    for path in (python, cfg, binding.project, binding.lock, Path(__file__)):
        digest.update(str(path.resolve()).encode() + b'\0' + path.read_bytes())
    for path in sorted((python.parents[1] / 'Lib/site-packages').glob('*.pth')):
        digest.update(str(path).encode() + b'\0' + path.read_bytes())
    digest.update(_venv_fingerprint(python).encode())
    return digest.hexdigest()


def _run(argv, root, env):
    """Kill the whole owned collection process tree on timeout."""
    from .identity import ContractError
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
    child = subprocess.Popen(argv, cwd=root, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, **options)
    try:
        stdout, stderr = child.communicate(timeout=COLLECTION_TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'],
                               capture_output=True, timeout=5)
            else:
                os.killpg(child.pid, signal.SIGKILL)
        finally:
            if child.poll() is None: child.kill()
            child.communicate(timeout=5)
        raise ContractError('CONSUMER_COLLECTION_TIMEOUT')
    if child.returncode:
        raise ContractError('CONSUMER_COLLECTION_FAILED: ' + (stderr or stdout)[-1500:])


def _validate(payload, *, root, python, world, source, nonce, files):
    from .identity import ContractError
    expected = {'root': str(root), 'python': str(python.resolve()), 'world': world,
                'source': source, 'nonce': nonce, 'requested': list(files)}
    if not isinstance(payload, dict) or any(payload.get(k) != v for k, v in expected.items()):
        raise ContractError('CONSUMER_COLLECTION_BINDING_MISMATCH')
    if set(payload) != set(expected) | {'nodes', 'initial', 'errors', 'deselected'}:
        raise ContractError('CONSUMER_COLLECTION_INVALID')
    nodes = payload.get('nodes')
    if not isinstance(nodes, dict):
        raise ContractError('CONSUMER_COLLECTION_INVALID')
    if (not isinstance(payload['errors'], list) or not isinstance(payload['deselected'], list)
            or payload['errors'] or payload['deselected'] or payload.get('initial') != sorted(nodes)):
        raise ContractError('CONSUMER_COLLECTION_PARTIAL')
    result = {file: [] for file in files}
    for nodeid, markers in nodes.items():
        if not isinstance(nodeid, str) or nodeid.partition('::')[0] not in result or not isinstance(markers, list) or not all(isinstance(m, str) and m for m in markers):
            raise ContractError('CONSUMER_COLLECTION_INVALID')
        result[nodeid.partition('::')[0]].append(ConsumerNode(nodeid, frozenset(markers)))
    if any(not items for items in result.values()):
        raise ContractError('CONSUMER_COLLECTION_EMPTY')
    return {file: tuple(sorted(items)) for file, items in result.items()}


def collect_consumers(product_root, canonical_python, files, *, verified_source=None):
    """Collect only requested modules, batched per real interpreter world.

    Cache hits require the same current source/index/HEAD, interpreter/lock/
    environment and collector bytes. Candidate changes cannot reuse old rows.
    `verified_source` is a `_source_state` the caller computed at this same
    checkpoint; the after-world and end checks are always recomputed.
    """
    from .identity import ContractError
    from .worlds import ROOT_WORLD, resolve_product_world, world_of_selector
    root = Path(product_root).resolve()
    files = tuple(sorted(set(files)))
    try:
        if verified_source is None:
            before = source_identity(root, files)
        else:
            # The caller's state predates these files: their coverage is still checked.
            before, names = verified_source
            _require_bound(root, names, files)
        env = _environment(root)
        env_key = _digest(json.dumps(env, sort_keys=True).encode())
        grouped = {}
        for file in sorted(set(files)):
            path = (root / file).resolve()
            if not path.is_relative_to(root) or not path.is_file() or '::' in file:
                raise ContractError('CONSUMER_COLLECTION_INVALID_PATH: ' + file)
            grouped.setdefault(world_of_selector(file) or ROOT_WORLD, []).append(file)
        result = {}
        for world, requested in sorted(grouped.items()):
            binding = resolve_product_world(root, Path(canonical_python), world)
            world_key = _world_identity(binding)
            prefix = (str(root), before, world, str(binding.interpreter.resolve()), world_key, env_key)
            missing = tuple(file for file in requested if (*prefix, file) not in _CACHE)
            if missing:
                nonce = uuid.uuid4().hex
                with tempfile.TemporaryDirectory(prefix='e2-collect-') as temporary:
                    output = Path(temporary) / 'collection.json'
                    argv = [str(binding.interpreter), '-B', str(Path(__file__).resolve()),
                            str(output), str(root), world, before, nonce, *missing]
                    _run(argv, root, env)
                    def unique(pairs):
                        obj = {}
                        for k,v in pairs:
                            if k in obj: raise ContractError('CONSUMER_COLLECTION_DUPLICATE')
                            obj[k] = v
                        return obj
                    parsed = _validate(json.loads(output.read_text(encoding='utf-8'), object_pairs_hook=unique),
                                       root=root, python=binding.interpreter, world=world,
                                       source=before, nonce=nonce, files=missing)
                if source_identity(root, files) != before or _world_identity(binding) != world_key:
                    raise ContractError('CONSUMER_COLLECTION_SOURCE_CHANGED')
                if len(_CACHE) + len(parsed) > 512:
                    _CACHE.clear()
                for file, nodes in parsed.items():
                    _CACHE[(*prefix, file)] = nodes
            result.update({file: _CACHE[(*prefix, file)] for file in requested})
            if _world_identity(binding) != world_key:
                raise ContractError('CONSUMER_COLLECTION_WORLD_CHANGED')
        if source_identity(root, files) != before:
            raise ContractError('CONSUMER_COLLECTION_SOURCE_CHANGED')
        return result
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ContractError('CONSUMER_COLLECTION_UNAVAILABLE: ' + str(error)) from error


def _main():
    # Absolute entry script, loaded in the declared product interpreter world.
    # This collector never executes a test body or writes into the product tree.
    import pytest
    output, root, world, source, nonce, *files = sys.argv[1:]
    initial, deselected, errors = [], [], []
    class Collection:
        def pytest_itemcollected(self, item):
            initial.append(item.nodeid)
        def pytest_deselected(self, items):
            deselected.extend(item.nodeid for item in items)
        def pytest_collectreport(self, report):
            if report.failed: errors.append(report.nodeid)
        def pytest_sessionfinish(self, session, exitstatus):
            nodes = {item.nodeid: sorted({mark.name for mark in item.iter_markers()}) for item in session.items}
            if len(initial) != len(set(initial)) or len(nodes) != len(session.items):
                errors.append('duplicate node identity')
            Path(output).write_text(json.dumps({'root': str(Path.cwd().resolve()),
                'python': str(Path(sys.executable).resolve()), 'world': world, 'source': source,
                'nonce': nonce, 'requested': files, 'initial': sorted(initial), 'nodes': nodes,
                'deselected': deselected, 'errors': errors}), encoding='utf-8')
    return pytest.main(['--collect-only', '-q', '-n', '0', '-o', 'addopts=',
                        '-p', 'no:cacheprovider', '--rootdir', root, '--confcutdir', root,
                        *files], plugins=[Collection()])


if __name__ == '__main__':
    raise SystemExit(_main())
