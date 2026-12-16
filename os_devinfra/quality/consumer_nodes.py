"""Bounded, source/world-bound consumer collection for gate-aware E2 checks.

Diagnostic only: no EvidencePlan, receipt, activation or persistent cache.
`collect_inventory` is the full-world candidate-node inventory on the same
subprocess boundary and identity checks (BL-182 AP-1); nothing consumes it yet.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple


class ConsumerNode(NamedTuple):
    nodeid: str
    markers: frozenset[str]


_CACHE: dict[tuple, tuple[ConsumerNode, ...]] = {}
COLLECTION_TIMEOUT = 30
#: Whole-inventory budget in seconds, shared by every world collection; the PL
#: ceiling for discovery is 120 s per plan, so the identity checks keep headroom.
INVENTORY_TIMEOUT = 110
#: A proof slot id: dotted lowercase segments, e.g. `ec_ui.behavior.oracle`.
SLOT_ID = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+")
SLOT_ID_MAX = 96
PROOF_MARKER = "os_organism_proof"
#: Every spelling the reader accepts. The pre-M2 `gepetto_proof` /
#: `@gepetto-proof` read is gone (BL-205 WO-X-7b): no Product ref this revision
#: can plan (an `os_organism/__init__.py` root, `worlds.resolve_product_world`)
#: carries it.
PROOF_MARKERS = (PROOF_MARKER,)
#: Node test files: `*.test.js` under these trusted roots, tagged only by a
#: leading comment header of at most NODE_HEADER_LINES lines; never evaluated.
NODE_TEST_ROOTS = ("os_organism/EC/ui/",)
NODE_TEST_SUFFIX = ".test.js"
NODE_HEADER_LINES = 16
_NODE_TAGS = ("@os-organism-proof",)
_NODE_HEADER = re.compile(r"// @os-organism-proof (\S+)")


class InventoryNode(NamedTuple):
    world: str
    nodeid: str
    slots: tuple[str, ...]
    tier_b: bool


class NodeTestFile(NamedTuple):
    path: str
    slots: tuple[str, ...]


class CandidateInventory(NamedTuple):
    source: str
    worlds: tuple[tuple[str, str], ...]
    python: tuple[InventoryNode, ...]
    node: tuple[NodeTestFile, ...]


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
            if parent == root:
                break
            parent = parent.parent
    if not inputs <= names:
        raise ContractError('CONSUMER_COLLECTION_UNBOUND_SOURCE: ' + ', '.join(sorted(inputs - names)))


def _environment(root):
    env = {k: v for k, v in os.environ.items()
           if k not in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'PYTEST_CURRENT_TEST')
           and not k.startswith(('PYTEST_XDIST_', 'OS_DEVINFRA_PROVIDER_'))}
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


def _run(argv, root, env, timeout=None):
    """Kill the whole owned collection process tree on timeout."""
    from .identity import ContractError
    options = {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}
    child = subprocess.Popen(argv, cwd=root, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, **options)
    try:
        stdout, stderr = child.communicate(timeout=COLLECTION_TIMEOUT if timeout is None else timeout)
    except subprocess.TimeoutExpired:
        try:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'],
                               capture_output=True, timeout=5)
            else:
                os.killpg(child.pid, signal.SIGKILL)
        finally:
            if child.poll() is None:
                child.kill()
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
    from .gate_environment import admit_gate_environment
    from .identity import ContractError
    from .worlds import ROOT_WORLD, resolve_product_world, world_of_selector
    # BL-206: before Git or any collection child sees the caller's environment.
    admit_gate_environment("consumer collection")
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
                            if k in obj:
                                raise ContractError('CONSUMER_COLLECTION_DUPLICATE')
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


def _slot_ids(slots):
    from .identity import ContractError
    slots = frozenset(slots)
    bad = sorted(repr(s) for s in slots
                 if not isinstance(s, str) or len(s) > SLOT_ID_MAX or not SLOT_ID.fullmatch(s))
    if bad:
        raise ContractError('CONSUMER_INVENTORY_POLICY_INVALID: ' + ', '.join(bad))
    return slots


def _world_scope(world):
    from .worlds import ROOT_WORLD, WORLD_ROOTS
    if world == ROOT_WORLD:
        # Exactly Full pytest's root-world scope: every world root is ignored there.
        return ('os_organism', *(f'--ignore={path}' for _world, path in sorted(WORLD_ROOTS.items())))
    return (WORLD_ROOTS[world],)


def _inside_world(world, file):
    from .worlds import ROOT_WORLD, WORLD_ROOTS
    if world == ROOT_WORLD:
        return file.startswith('os_organism/') and not any(
            file.startswith(path + '/') for path in WORLD_ROOTS.values())
    return file.startswith(WORLD_ROOTS[world] + '/')


def _validate_inventory(payload, *, root, python, world, source, nonce, scope, slots):
    """One world's collector payload -> InventoryNodes; any doubt refuses."""
    from .identity import ContractError
    expected = {'root': str(root), 'python': str(python.resolve()), 'world': world,
                'source': source, 'nonce': nonce, 'requested': list(scope), 'mode': 'inventory'}
    if not isinstance(payload, dict) or any(payload.get(k) != v for k, v in expected.items()):
        raise ContractError('CONSUMER_INVENTORY_BINDING_MISMATCH')
    if (set(payload) != set(expected) | {'nodes', 'initial', 'errors', 'deselected'}
            or not isinstance(payload['nodes'], dict)):
        raise ContractError('CONSUMER_INVENTORY_INVALID')
    nodes = payload['nodes']
    if (not isinstance(payload['errors'], list) or not isinstance(payload['deselected'], list)
            or payload['errors'] or payload['deselected'] or payload.get('initial') != sorted(nodes)):
        raise ContractError('CONSUMER_INVENTORY_PARTIAL')
    if not nodes:
        raise ContractError('CONSUMER_INVENTORY_EMPTY: ' + world)
    result = []
    for nodeid, entry in sorted(nodes.items()):
        if (not isinstance(entry, dict) or set(entry) != {'markers', 'proofs', 'tier_b'}
                or not isinstance(entry['markers'], list)
                or not all(isinstance(m, str) and m for m in entry['markers'])
                or type(entry['tier_b']) is not bool or entry['tier_b'] != ('tier_b' in entry['markers'])
                or not isinstance(entry['proofs'], list)
                or bool(entry['proofs']) != any(m in entry['markers'] for m in PROOF_MARKERS)):
            raise ContractError('CONSUMER_INVENTORY_INVALID: ' + nodeid)
        if not _inside_world(world, nodeid.partition('::')[0]):
            raise ContractError(f'CONSUMER_INVENTORY_OUTSIDE_ROOT: {world} {nodeid}')
        found = set()
        for proof in entry['proofs']:
            if not isinstance(proof, dict) or set(proof) != {'args', 'kwargs'}:
                raise ContractError('CONSUMER_INVENTORY_INVALID: ' + nodeid)
            args = proof['args']
            if (proof['kwargs'] or not isinstance(args, list) or len(args) != 1
                    or not isinstance(args[0], dict) or args[0].get('type') != 'str'
                    or not isinstance(args[0].get('value'), str)):
                raise ContractError(f'CONSUMER_INVENTORY_SLOT_MALFORMED: {nodeid} {proof!r}')
            slot = args[0]['value']
            if len(slot) > SLOT_ID_MAX or not SLOT_ID.fullmatch(slot):
                raise ContractError(f'CONSUMER_INVENTORY_SLOT_MALFORMED: {nodeid} {slot!r}')
            if slot not in slots:
                raise ContractError(f'CONSUMER_INVENTORY_SLOT_UNKNOWN: {nodeid} {slot!r}')
            found.add(slot)
        result.append(InventoryNode(world, nodeid, tuple(sorted(found)), entry['tier_b']))
    return result


def _require_literal_slots(root, nodes):
    """Each slot must be written literally in the node's own module.

    Collection reports the evaluated mark, so a variable, expression, imported
    base-class mark or hook-added mark yielding a valid id looks the same there.
    The textual witness `os_organism_proof("<slot>")` in the node's module file is
    the bounded literal check: a byte search, not AST inference of membership.
    """
    from .identity import ContractError
    texts = {}
    for node in nodes:
        if not node.slots:
            continue
        file = node.nodeid.partition('::')[0]
        if file not in texts:
            try:
                texts[file] = (root / file).read_text(encoding='utf-8')
            except (OSError, UnicodeDecodeError) as error:
                raise ContractError(f'CONSUMER_INVENTORY_SLOT_NOT_LITERAL: unreadable {file}') from error
        for slot in node.slots:
            witness = "(?:" + "|".join(PROOF_MARKERS) + r")\(\s*(['\"])" + re.escape(slot) + r"\1\s*\)"
            if not re.search(witness, texts[file]):
                raise ContractError(f'CONSUMER_INVENTORY_SLOT_NOT_LITERAL: {node.nodeid} {slot!r}')


def _node_inventory(root, names, slots):
    """Node test files under the trusted roots and their header slots, from bytes."""
    from .identity import ContractError
    result = []
    for name in sorted(names):
        if not name.endswith('.js'):
            continue
        trusted = name.startswith(NODE_TEST_ROOTS) and name.endswith(NODE_TEST_SUFFIX)
        try:
            text = (root / name).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as error:
            if not trusted:
                continue
            raise ContractError('CONSUMER_INVENTORY_NODE_UNREADABLE: ' + name) from error
        if not any(tag in text for tag in _NODE_TAGS):
            if trusted:
                result.append(NodeTestFile(name, ()))
            continue
        if not trusted:
            raise ContractError('CONSUMER_INVENTORY_OUTSIDE_ROOT: node ' + name)
        lines = text.splitlines()
        header = 0
        while (header < min(len(lines), NODE_HEADER_LINES)
               and (not lines[header].strip() or lines[header].startswith('//'))):
            header += 1
        found = []
        for number, line in enumerate(lines):
            if not any(tag in line for tag in _NODE_TAGS):
                continue
            match = _NODE_HEADER.fullmatch(line)
            if (number >= header or match is None or len(match.group(1)) > SLOT_ID_MAX
                    or not SLOT_ID.fullmatch(match.group(1))):
                raise ContractError(f'CONSUMER_INVENTORY_NODE_HEADER_MALFORMED: {name}:{number + 1}')
            slot = match.group(1)
            if slot in found:
                raise ContractError(f'CONSUMER_INVENTORY_NODE_HEADER_DUPLICATE: {name} {slot!r}')
            if slot not in slots:
                raise ContractError(f'CONSUMER_INVENTORY_SLOT_UNKNOWN: {name} {slot!r}')
            found.append(slot)
        result.append(NodeTestFile(name, tuple(sorted(found))))
    return tuple(result)


class _EverySlot:
    """A policy every well-formed slot id is in (`admit_undefined`)."""

    def __contains__(self, slot):
        return True


def collect_inventory(product_root, canonical_python, slots, *, admit_undefined=False):
    """Every collected node of every Python world, plus the Node test files.

    Each world is collected whole (the root world with Full pytest's scope) in
    its own interpreter through the `collect_consumers` subprocess boundary,
    under one INVENTORY_TIMEOUT budget. Literal `os_organism_proof` slots (module,
    class, function, inherited) and effective `tier_b` come from the real
    collection; `slots` is the supplied policy, and an unknown slot refuses.
    `admit_undefined=True` (the slot delta diagnostic only) keeps a well-formed
    id outside `slots` on its node instead; malformed ids still refuse.
    Source and world identity are rechecked after each world and at the end.
    Untagged nodes are inventoried too. Uncached: every call collects.
    """
    from .gate_environment import admit_gate_environment
    from .identity import ContractError
    from .worlds import ROOT_WORLD, WORLD_ROOTS, resolve_product_world
    # BL-206: every catalog build and plan starts here, so this is plan time.
    admit_gate_environment("candidate inventory")
    root = Path(product_root).resolve()
    slots = _slot_ids(slots)
    if admit_undefined:
        slots = _EverySlot()
    deadline = time.monotonic() + INVENTORY_TIMEOUT
    clock = _PhaseClock(deadline)
    try:
        with clock.phase('source hash'):
            before, names = _source_state(root)
        with clock.phase('child environment'):
            env = _environment(root)
        python_nodes, worlds = [], []
        for world in (ROOT_WORLD, *sorted(WORLD_ROOTS)):
            with clock.phase(f'{world} world identity'):
                binding = resolve_product_world(root, Path(canonical_python), world)
                world_key = _world_identity(binding)
            scope = _world_scope(world)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ContractError(clock.timeout(f'before the {world} world collection started'))
            nonce = uuid.uuid4().hex
            with tempfile.TemporaryDirectory(prefix='e2-inventory-') as temporary:
                output = Path(temporary) / 'inventory.json'
                argv = [str(binding.interpreter), '-B', str(Path(__file__).resolve()), '--inventory',
                        str(output), str(root), world, before, nonce, *scope]
                with clock.phase(f'{world} world collection'):
                    try:
                        _run(argv, root, env, timeout=remaining)
                    except ContractError as error:
                        if str(error) != 'CONSUMER_COLLECTION_TIMEOUT':
                            raise
                        clock.stop()
                        raise ContractError(clock.timeout(f'when the {world} world collection was killed')) from error
                def unique(pairs):
                    obj = {}
                    for k, v in pairs:
                        if k in obj:
                            raise ContractError('CONSUMER_INVENTORY_DUPLICATE')
                        obj[k] = v
                    return obj
                with clock.phase(f'{world} world inventory read'):
                    payload = json.loads(output.read_text(encoding='utf-8'), object_pairs_hook=unique)
            with clock.phase(f'{world} world validation'):
                python_nodes += _validate_inventory(
                    payload, root=root, python=binding.interpreter, world=world,
                    source=before, nonce=nonce, scope=scope, slots=slots)
            with clock.phase(f'source re-hash after {world} world'):
                if _source_state(root)[0] != before:
                    raise ContractError('CONSUMER_COLLECTION_SOURCE_CHANGED')
            with clock.phase(f'{world} world identity re-hash'):
                if _world_identity(binding) != world_key:
                    raise ContractError('CONSUMER_COLLECTION_WORLD_CHANGED')
            worlds.append((world, world_key))
        _require_literal_slots(root, python_nodes)
        node_files = _node_inventory(root, names, slots)
        if _source_state(root)[0] != before:
            raise ContractError('CONSUMER_COLLECTION_SOURCE_CHANGED')
        return CandidateInventory(before, tuple(worlds), tuple(python_nodes), node_files)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ContractError('CONSUMER_COLLECTION_UNAVAILABLE: ' + str(error)) from error


class _PhaseClock:
    """BL-206 AP-A2: where an inventory budget went, for its timeout message.

    Measures only; the deadline and the two places that refuse on it are
    `collect_inventory`'s own and unchanged.
    """

    def __init__(self, deadline):
        self.deadline = deadline
        self.started = time.monotonic()
        self.phases = []  # (name, start, end)
        self._open = None

    @contextmanager
    def phase(self, name):
        self._open = (name, time.monotonic())
        try:
            yield
        finally:
            self.stop()

    def stop(self):
        if self._open is not None:
            name, start = self._open
            self.phases.append((name, start, time.monotonic()))
            self._open = None

    def timeout(self, stopped):
        """`CONSUMER_COLLECTION_TIMEOUT: ...` for a budget that ran out.

        Names the measured phase running when the deadline passed. When none
        was (the deadline fell between phases), says so instead of naming the
        step that found no budget left; `stopped` only says where the run
        stopped. Time outside every phase is stated as unattributed.
        """
        total = time.monotonic() - self.started
        measured = sum(end - start for _name, start, end in self.phases)
        exhausted = next((name for name, start, end in self.phases
                          if start < self.deadline <= end), None)
        where = f'in {exhausted}' if exhausted else 'outside the measured phases'
        spent = ', '.join(f'{name} {end - start:.1f} s' for name, start, end in self.phases)
        return (f'CONSUMER_COLLECTION_TIMEOUT: the {INVENTORY_TIMEOUT} s inventory budget ran out '
                f'{where}; stopped {stopped}; {total:.1f} s in all, '
                f'{max(0.0, total - measured):.1f} s unattributed. '
                f'Phases: {spent or "none completed"}')


def _proof_args(mark):
    """JSON-safe, type-exact image of one os_organism_proof mark for the parent's checks."""
    return {'args': [{'type': type(arg).__name__, 'value': arg if type(arg) is str else repr(arg)}
                     for arg in mark.args],
            'kwargs': sorted(mark.kwargs)}


def _main():
    # Absolute entry script, loaded in the declared product interpreter world.
    # This collector never executes a test body or writes into the product tree.
    import pytest
    inventory = sys.argv[1] == '--inventory'
    output, root, world, source, nonce, *files = sys.argv[2:] if inventory else sys.argv[1:]
    initial, deselected, errors = [], [], []
    class Collection:
        def pytest_itemcollected(self, item):
            initial.append(item.nodeid)
        def pytest_deselected(self, items):
            deselected.extend(item.nodeid for item in items)
        def pytest_collectreport(self, report):
            if report.failed:
                errors.append(report.nodeid)
        def pytest_sessionfinish(self, session, exitstatus):
            if inventory:
                nodes = {item.nodeid: {
                    'markers': sorted({mark.name for mark in item.iter_markers()}),
                    'proofs': [_proof_args(mark) for name in PROOF_MARKERS
                               for mark in item.iter_markers(name=name)],
                    'tier_b': any(True for _mark in item.iter_markers(name='tier_b')),
                } for item in session.items}
            else:
                nodes = {item.nodeid: sorted({mark.name for mark in item.iter_markers()}) for item in session.items}
            if len(initial) != len(set(initial)) or len(nodes) != len(session.items):
                errors.append('duplicate node identity')
            payload = {'root': str(Path.cwd().resolve()),
                'python': str(Path(sys.executable).resolve()), 'world': world, 'source': source,
                'nonce': nonce, 'requested': files, 'initial': sorted(initial), 'nodes': nodes,
                'deselected': deselected, 'errors': errors}
            if inventory:
                payload['mode'] = 'inventory'
            Path(output).write_text(json.dumps(payload), encoding='utf-8')
    return pytest.main(['--collect-only', '-q', '-n', '0', '-o', 'addopts=',
                        '-p', 'no:cacheprovider', '--rootdir', root, '--confcutdir', root,
                        *files], plugins=[Collection()])


if __name__ == '__main__':
    raise SystemExit(_main())
