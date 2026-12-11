"""Verified Git exports, immutable run bindings and explicit PL administration."""
from __future__ import annotations

import argparse
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import uuid

EXPORT_MARKER = ".gepetto-export.json"
BINARY_MARKER = ".gepetto-binary.json"
ROOT_KEY = "gepetto.devinfraRoot"
REVISION_KEY = "gepetto.devinfraRevision"
#: D-16 (BL-205): a DevInfra revision carries exactly one package layout -- the
#: current `os_devinfra` or the pre-M2 `gepetto_devinfra` (old tags stay
#: activatable). Both or neither refuses; nothing is ever guessed.
PACKAGE_LAYOUTS = ("os_devinfra", "gepetto_devinfra")


class RevisionError(RuntimeError):
    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(f"{code}: {detail}")


def _fail(code, detail):
    raise RevisionError(code, str(detail))


def _json(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _git_environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG_")}
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_CONFIG",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
                "GIT_SHALLOW_FILE", "GIT_REPLACE_REF_BASE"):
        env.pop(key, None)
    return env


def _git(root, *args):
    env = _git_environment()
    result = subprocess.run(
        ["git", "--no-replace-objects", "-c", "core.attributesFile=", "-C", str(root), *args],
        env=env, capture_output=True, check=False,
    )
    if result.returncode:
        _fail("GIT_REFUSED", result.stderr.decode(errors="replace").strip()[-2000:])
    return result.stdout


def common_directory(product_root):
    root = Path(product_root).resolve()
    if not root.is_dir():
        _fail("PRODUCT_ROOT_MISSING", root)
    actual = Path(_git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if actual != root:
        _fail("PRODUCT_ROOT_INVALID", "explicit repository/worktree root required")
    common = Path(_git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip())
    return common.resolve()


def _regular(path):
    path = Path(path)
    try:
        return stat.S_ISREG(path.lstat().st_mode)
    except FileNotFoundError:
        return False


def _directory(path):
    return not path.is_symlink() and not path.is_junction() and path.is_dir()


def _contained(path, base):
    if not path.resolve().is_relative_to(base.resolve()):
        _fail("PATH_ESCAPE", path)
    current = path
    while current != base:
        if current.is_symlink() or current.is_junction():
            _fail("PATH_ESCAPE", current)
        current = current.parent


def _directory_under(path, base):
    _contained(path, base)
    path.mkdir(parents=True, exist_ok=True)
    if not _directory(path):
        _fail("PATH_ESCAPE", path)


def _relative(value):
    if not isinstance(value, str) or not value or any(c in value for c in '\\:*?<>|"\0'):
        _fail("UNSAFE_PATH", repr(value))
    path = PurePosixPath(value)
    if path.is_absolute() or path.as_posix() != value or any(part in (".", "..", ".git") for part in path.parts):
        _fail("UNSAFE_PATH", value)
    for part in path.parts:
        stem = part.split(".", 1)[0].upper()
        if part.endswith((" ", ".")) or stem in {"CON", "PRN", "AUX", "NUL"} or re.fullmatch(r"(?:COM|LPT)[1-9]", stem):
            _fail("UNSAFE_PATH", value)
    return value


def _hash(value, size=64):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{" + str(size) + "}", value):
        _fail("INVALID_DIGEST", repr(value))
    return value


def _source_revision(source_root, revision):
    source = Path(source_root).resolve()
    _hash(revision, 40)
    actual = Path(_git(source, "rev-parse", "--show-toplevel").decode().strip()).resolve()
    if actual != source:
        _fail("SOURCE_ROOT_INVALID", source)
    if _git(source, "cat-file", "-t", revision).strip() != b"commit":
        _fail("REVISION_NOT_COMMIT", revision)
    tree = _git(source, "rev-parse", revision + "^{tree}").decode().strip()
    entries = []
    seen = set()
    for row in _git(source, "ls-tree", "-r", "-z", "--full-tree", revision).split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        mode, kind, blob = metadata.decode().split()
        name = _relative(name.decode("utf-8"))
        if mode not in ("100644", "100755") or kind != "blob":
            _fail("UNSUPPORTED_TREE_ENTRY", name)
        if name.casefold() in seen or name == EXPORT_MARKER:
            _fail("TREE_PATH_COLLISION", name)
        seen.add(name.casefold())
        entries.append((name, mode, _hash(blob, 40)))
    names = {name for name, _, _ in entries}
    package_layout(names)
    if "tools/bin/manifest.toml" not in names:
        _fail("EXPORT_LAYOUT_INVALID", ["tools/bin/manifest.toml"])
    return source, tree, tuple(sorted(entries))


def package_layout(names):
    """The one DevInfra package a revision's file set carries (D-16), else refuse."""
    found = [layout for layout in PACKAGE_LAYOUTS if layout + "/__init__.py" in names]
    if len(found) != 1:
        _fail("EXPORT_LAYOUT_INVALID", "exactly one of " + " and ".join(
            layout + "/__init__.py" for layout in PACKAGE_LAYOUTS) + " required, found "
            + (" and ".join(found) or "neither"))
    return found[0]


def _inventory(root, marker):
    if not _directory(root):
        _fail("CONTENT_ROOT_INVALID", root)
    found = set()
    directories = set()
    for folder, dirs, files in os.walk(root, followlinks=False):
        parent = Path(folder)
        for name in dirs:
            path = parent / name
            if not _directory(path):
                _fail("CONTENT_LINK_REFUSED", path)
            directories.add(path.relative_to(root).as_posix())
        for name in files:
            path = parent / name
            if not _regular(path):
                _fail("CONTENT_LINK_REFUSED", path)
            relative = path.relative_to(root).as_posix()
            if relative != marker:
                found.add(relative)
    return found, directories


def _parents(names):
    return {str(parent) for name in names for parent in PurePosixPath(name).parents if str(parent) != "."}


@dataclass(frozen=True)
class Export:
    path: Path
    revision: str
    tree: str
    identity: str
    files: tuple[tuple[str, str, str, str], ...]


def _measure_export(path, revision, tree, entries):
    found, directories = _inventory(path, EXPORT_MARKER)
    names = {name for name, _, _ in entries}
    if found != names or directories != _parents(names):
        _fail("EXPORT_CONTENT_MISMATCH", "file/directory inventory differs from Git tree")
    records = []
    for name, mode, blob in entries:
        raw = (path / name).read_bytes()
        git_blob = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        if git_blob != blob:
            _fail("EXPORT_CONTENT_MISMATCH", name)
        if os.name != "nt" and bool((path / name).stat().st_mode & 0o111) != (mode == "100755"):
            _fail("EXPORT_MODE_MISMATCH", name)
        records.append((name, mode, blob, _digest(raw)))
    descriptor = {"schema_version": 1, "revision": revision, "tree": tree, "files": records}
    identity = "sha256:" + _digest(_json(descriptor))
    return Export(path, revision, tree, identity, tuple(records)), {**descriptor, "identity": identity}


def verify_export(source_root, revision, path):
    source, tree, entries = _source_revision(source_root, revision)
    path = Path(path)
    if not path.exists():
        _fail("EXPORT_MISSING", path)
    export, descriptor = _measure_export(path, revision, tree, entries)
    marker = path / EXPORT_MARKER
    if not _regular(marker) or marker.read_bytes() != _json(descriptor):
        _fail("EXPORT_IDENTITY_MISMATCH", marker)
    return export


@contextmanager
def _publication_lock(root, key, timeout=60):
    lock = root / (key + ".lock")
    deadline = time.monotonic() + timeout
    while True:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                _fail("PUBLICATION_BUSY", lock)
            time.sleep(0.05)
    try:
        os.write(descriptor, str(os.getpid()).encode())
        os.fsync(descriptor)
        yield
    finally:
        os.close(descriptor)
        lock.unlink()


def _write(path, raw, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    path.chmod(mode)


def _canonical_archive(source, revision, stage):
    """Archive committed blob bytes, independent of checkout EOL policy."""
    objects = _git(source, "rev-parse", "--path-format=absolute", "--git-path", "objects").decode().strip()
    # Git archive applies checkout text conversion. A private highest-priority
    # -text attribute disables that transport conversion; the exact blob and
    # export identity checks below remain binding, including on re-verification.
    # Git rejects an explicit Git directory longer than PATH_MAX - 40 even
    # when its files fit Windows paths. Keep this untrusted archive adapter
    # independent of the nested export stage; publication still uses the stage.
    with tempfile.TemporaryDirectory(prefix=".archive-git-") as temporary:
        git_dir = Path(temporary)
        for directory in ("objects", "refs", "info"):
            (git_dir / directory).mkdir()
        (git_dir / "HEAD").write_text("ref: refs/heads/archive\n", encoding="utf-8")
        (git_dir / "config").write_text("[core]\nrepositoryformatversion = 0\nbare = true\n", encoding="utf-8")
        (git_dir / "info/attributes").write_text("* -text\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_OBJECT_DIRECTORY=objects, GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1", GIT_OPTIONAL_LOCKS="0")
        result = subprocess.run([
            "git", "--no-replace-objects", "--git-dir=" + str(git_dir),
            "-c", "core.attributesFile=", "archive", "--format=tar", revision,
        ], env=env, capture_output=True, check=False)
        if result.returncode:
            _fail("GIT_REFUSED", result.stderr.decode(errors="replace").strip()[-2000:])
        return result.stdout


def _materialize(source, revision, stage, entries):
    expected = {name: (mode, blob) for name, mode, blob in entries}
    emitted = set()
    archive_bytes = _canonical_archive(source, revision, stage)
    with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:") as archive:
        for member in archive:
            name = _relative(member.name.rstrip("/"))
            if member.isdir():
                if name not in _parents(expected):
                    _fail("ARCHIVE_ENTRY_REFUSED", name)
                continue
            if not member.isfile() or name not in expected or name in emitted:
                _fail("ARCHIVE_ENTRY_REFUSED", name)
            stream = archive.extractfile(member)
            raw = stream.read()
            mode, blob = expected[name]
            if hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest() != blob:
                _fail("EXPORT_CONTENT_MISMATCH", name)
            _write(stage / name, raw, 0o755 if mode == "100755" else 0o644)
            emitted.add(name)
    if emitted != expected.keys():
        _fail("EXPORT_CONTENT_MISMATCH", "archive omitted Git tree entries")


def build_export(source_root, revision, product_common):
    source, tree, entries = _source_revision(source_root, revision)
    common = Path(product_common).resolve()
    root = common / "gepetto-devinfra"
    _directory_under(root, common)
    destination = root / revision
    with _publication_lock(root, revision):
        if destination.exists() or destination.is_symlink():
            return verify_export(source, revision, destination)
        stage = Path(tempfile.mkdtemp(prefix=f".export-{os.getpid()}-", dir=root))
        try:
            _materialize(source, revision, stage, entries)
            export, descriptor = _measure_export(stage, revision, tree, entries)
            _write(stage / EXPORT_MARKER, _json(descriptor))
            verify_export(source, revision, stage)
            os.rename(stage, destination)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return verify_export(source, revision, destination)


def _manifest(export):
    path = export.path / "tools/bin/manifest.toml"
    expected = next(record[3] for record in export.files if record[0] == "tools/bin/manifest.toml")
    if not _regular(path) or _digest(path.read_bytes()) != expected:
        _fail("EXPORT_CONTENT_MISMATCH", path)
    try:
        entries = tomllib.loads(path.read_text(encoding="utf-8"))["binary"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("nonempty binary list required")
        names = set()
        result = []
        for entry in entries:
            name = entry["name"]
            if not isinstance(name, str) or not name or name in names:
                raise ValueError("binary names must be unique")
            names.add(name)
            asset = _hash(entry["sha256"])
            exe = _relative(entry["exe"])
            if entry.get("archive_members"):
                bundle = _relative(entry["bundle_dir"])
                members = [(_relative(bundle + "/" + _relative(item["path"])), _hash(item["sha256"])) for item in entry["archive_members"]]
            else:
                members = [(exe, _hash(entry["exe_sha256"]))]
            if len({path.casefold() for path, _ in members}) != len(members) or exe not in {path for path, _ in members}:
                raise ValueError("entry point must be a unique verified member")
            result.append((name, asset, exe, tuple(sorted(members))))
        return tuple(result)
    except (KeyError, TypeError, ValueError, tomllib.TOMLDecodeError) as error:
        _fail("BINARY_MANIFEST_INVALID", error)


def _binary_descriptor(asset, exe, members):
    return {"schema_version": 1, "asset_sha256": asset, "exe": exe, "members": members}


def _verify_binary(slot, asset, exe, members):
    if not slot.exists():
        _fail("BINARY_MISSING", asset)
    found, directories = _inventory(slot, BINARY_MARKER)
    names = {name for name, _ in members}
    if found != names or directories != _parents(names):
        _fail("BINARY_CONTENT_MISMATCH", slot)
    for name, digest in members:
        if _digest((slot / name).read_bytes()) != digest:
            _fail("BINARY_HASH_MISMATCH", name)
    marker = slot / BINARY_MARKER
    if not _regular(marker) or marker.read_bytes() != _json(_binary_descriptor(asset, exe, members)):
        _fail("BINARY_IDENTITY_MISMATCH", slot)
    return slot / exe


def resolve_binaries(export, product_common, *, names=None):
    store = Path(product_common).resolve() / "gepetto-devinfra/bin-store"
    _contained(store, Path(product_common).resolve())
    manifest = _manifest(export)
    if names is not None and set(names) - {row[0] for row in manifest}:
        _fail('BINARY_UNKNOWN', str(names))
    return {name: _verify_binary(store / asset, asset, exe, members)
            for name, asset, exe, members in manifest if names is None or name in names}


def populate_binaries(export, product_common, binary_source=None):
    common = Path(product_common).resolve()
    store = common / "gepetto-devinfra/bin-store"
    entries = _manifest(export)
    if binary_source is None:
        return resolve_binaries(export, common)
    source = Path(binary_source).resolve()
    _directory_under(store, common)
    for name, asset, exe, members in entries:
        slot = store / asset
        with _publication_lock(store, asset):
            if slot.exists() or slot.is_symlink():
                _verify_binary(slot, asset, exe, members)
                continue
            payloads = []
            for relative, expected in members:
                path = source / relative
                _contained(path, source)
                if not _regular(path):
                    _fail("BINARY_SOURCE_MISSING", relative)
                raw = path.read_bytes()
                if _digest(raw) != expected:
                    _fail("BINARY_SOURCE_HASH_MISMATCH", relative)
                payloads.append((relative, raw))
            stage = Path(tempfile.mkdtemp(prefix=f".binary-{os.getpid()}-", dir=store))
            try:
                for relative, raw in payloads:
                    _write(stage / relative, raw, 0o755 if relative.endswith(".exe") else 0o644)
                _write(stage / BINARY_MARKER, _json(_binary_descriptor(asset, exe, members)))
                _verify_binary(stage, asset, exe, members)
                os.rename(stage, slot)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
    return resolve_binaries(export, common)


def _config_value(root, config, key):
    # --file and --no-includes exclude every ambient/global/worktree override.
    env = _git_environment()
    result = subprocess.run(["git", "-C", str(root), "config", "--no-includes", "--file", str(config), "-z", "--get-all", key], capture_output=True, env=env)
    if result.returncode == 1:
        return None
    if result.returncode:
        _fail("CONFIG_INVALID", result.stderr.decode(errors="replace"))
    values = result.stdout.rstrip(b"\0").split(b"\0")
    if len(values) != 1 or not values[0]:
        _fail("CONFIG_AMBIGUOUS", key)
    return values[0].decode("utf-8")


def _config_snapshot(common):
    config = common / "config"
    if not _regular(config):
        _fail("CONFIG_INVALID", config)
    return config, config.read_bytes()


def _activate_config(product_root, common, before, source, revision):
    config = common / "config"
    lock = common / "config.lock"
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        _fail("CONFIG_LOCKED", lock)
    stage = common / (".gepetto-config-" + uuid.uuid4().hex)
    lock_identity = os.fstat(descriptor).st_ino
    committed = False
    try:
        if config.read_bytes() != before:
            _fail("CONFIG_CHANGED", "retry activation against current local config")
        _write(stage, before)
        for key, value in ((ROOT_KEY, str(source)), (REVISION_KEY, revision)):
            _git(product_root, "config", "--no-includes", "--file", str(stage), "--replace-all", key, value)
        updated = stage.read_bytes()
        # All fallible staging cleanup precedes the config commit point.
        stage.unlink()
        with os.fdopen(descriptor, "wb") as stream:
            descriptor = None
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(lock, config)
        committed = True
    finally:
        if descriptor is not None:
            os.close(descriptor)
        if not committed:
            stage.unlink(missing_ok=True)
            if lock.exists() and lock.stat().st_ino == lock_identity:
                lock.unlink()


def activate(product_root, revision, *, source_root=None, binary_source=None, pl=False):
    return _activate(product_root, revision, source_root=source_root,
                     binary_source=binary_source, pl=pl)


def update(product_root, revision, *, source_root=None, binary_source=None, pl=False):
    """PL-only exact-revision activation followed by verified selected status."""
    return _activate(product_root, revision, source_root=source_root,
                     binary_source=binary_source, pl=pl, updating=True)


def _require_update_idle(product_root, common, *, control_held=False):
    names = ('gepetto-run-state.json', 'gepetto-integration.lock', 'config.lock')
    if not control_held:
        names += ('gepetto-devinfra/control.lock',)
    for name in names:
        path = common / name
        if path.exists() or path.is_symlink():
            _fail('UPDATE_CONFLICT', str(path))
    git_dir = Path(_git(product_root, 'rev-parse', '--absolute-git-dir').decode().strip())
    for directory in {common, git_dir}:
        for name in ('index.lock', 'HEAD.lock', 'packed-refs.lock', 'shallow.lock'):
            path = directory / name
            if path.exists() or path.is_symlink():
                _fail('UPDATE_WRITER_CONFLICT', str(path))
    archive = common / 'gepetto-run-archive'
    if archive.exists() or archive.is_symlink():
        if not _directory(archive):
            _fail('UPDATE_CONFLICT', str(archive))
        for entry in archive.iterdir():
            if not _regular(entry) or entry.suffix != '.json':
                _fail('UPDATE_CONFLICT', str(entry))
            if _read_state(entry)['phase'] not in _TERMINAL_PHASES:
                _fail('UPDATE_RECOVERABLE_RUN', str(entry))


def _activate(product_root, revision, *, source_root=None, binary_source=None, pl=False, updating=False):
    if not pl:
        _fail("PL_AUTHORIZATION_REQUIRED", "activation requires explicit PL authorization")
    product_root = Path(product_root).resolve()
    common = common_directory(product_root)
    if updating:
        actual = Path(_git(product_root, 'rev-parse', '--show-toplevel').decode().strip()).resolve()
        if actual != product_root:
            _fail('PRODUCT_ROOT_INVALID', 'expected exact repository root')
        _require_update_idle(product_root, common)
    config, before = _config_snapshot(common)
    source_value = source_root if source_root is not None else _config_value(product_root, config, ROOT_KEY)
    if not source_value or not Path(source_value).is_absolute():
        _fail("SOURCE_ROOT_REQUIRED", "common local discovery key or explicit absolute source root required")
    source = Path(source_value).resolve()
    export = build_export(source, revision, common)
    populate_binaries(export, common, binary_source)
    # Recheck before the single commit point; a failure never updates either key.
    verify_export(source, revision, export.path)
    resolve_binaries(export, common)
    with _publication_lock(common / "gepetto-devinfra", "control"):
        verify_export(source, revision, export.path)
        resolve_binaries(export, common)
        if updating:
            _require_update_idle(product_root, common, control_held=True)
        _activate_config(product_root, common, before, source, revision)
        if updating:
            verified = status(product_root)
            if (verified.get('activated_revision') != revision
                    or verified.get('source_root') != str(source)
                    or verified.get('export_identity') != export.identity
                    or verified.get('export_state') != 'VERIFIED'
                    or verified.get('binary_store_state') != 'VERIFIED'):
                _fail('UPDATE_FINAL_VERIFICATION_FAILED', json.dumps(verified, sort_keys=True))
            return verified | {'operation': 'update', 'export': str(export.path),
                               'binary_store': str(common / 'gepetto-devinfra/bin-store')}
    return {"source_root": str(source), "activated_revision": revision, "export_identity": export.identity, "export": str(export.path), "binary_store": str(common / "gepetto-devinfra/bin-store")}


def status(product_root):
    product_root = Path(product_root).resolve()
    result = {"source_root": None, "activated_revision": None, "export_identity": None, "export_state": "UNCONFIGURED", "binary_store_state": "UNCONFIGURED"}
    try:
        common = common_directory(product_root)
        config, _ = _config_snapshot(common)
        source = _config_value(product_root, config, ROOT_KEY)
        revision = _config_value(product_root, config, REVISION_KEY)
        result.update(source_root=source, activated_revision=revision)
        if not source or not revision:
            _fail("ACTIVATION_UNCONFIGURED", "common local discovery and activated revision required")
        if not Path(source).is_absolute():
            _fail("SOURCE_ROOT_REQUIRED", source)
        export = verify_export(source, revision, common / "gepetto-devinfra" / _hash(revision, 40))
        result.update(export_identity=export.identity, export_state="VERIFIED")
        resolve_binaries(export, common)
        result["binary_store_state"] = "VERIFIED"
    except (RevisionError, OSError, ValueError) as error:
        result["reason"] = str(error)
        if result["export_state"] == "UNCONFIGURED" and result["activated_revision"]:
            result["export_state"] = "REFUSED"
        elif result["export_state"] == "VERIFIED":
            result["binary_store_state"] = "REFUSED"
    return result



_TERMINAL_PHASES = frozenset(('RELEASED', 'ABORTED', 'ASSIGNED', 'SYNCED', 'RETIRED', 'PARKED'))
_RECOVERABLE_PHASES = frozenset(('INTEGRATING', 'VERIFIED', 'ASSIGNING',
    'ASSIGN_LOCAL_CREATED_PENDING_PUSH', 'SYNC_PREPARING', 'SYNC_PREPARED',
    'SYNC_CONFLICT', 'SYNC_COMMITTED_PENDING_PUSH', 'RETIRING',
    'RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE', 'PARKING', 'PARK_DETACHED_PENDING_CLOSE'))


def _read_state(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                _fail('RUN_STATE_AMBIGUOUS', 'duplicate JSON key: ' + key)
            result[key] = value
        return result
    try:
        if not _regular(path):
            _fail('RUN_STATE_AMBIGUOUS', path)
        value = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)
    except (OSError, ValueError) as error:
        _fail('RUN_STATE_AMBIGUOUS', 'control state is unreadable/corrupt: ' + str(error))
    if not isinstance(value, dict):
        _fail('RUN_STATE_AMBIGUOUS', 'control state is unreadable/corrupt')
    for field in ('schema_version', 'run_id', 'operation_kind', 'phase', 'owner', 'state_hashes', 'timestamps'):
        if field not in value:
            _fail('RUN_STATE_AMBIGUOUS', f"control state is missing the required field '{field}'")
    if type(value['schema_version']) is not int or value['schema_version'] != 1:
        _fail('RUN_STATE_AMBIGUOUS', f"control state schema_version {value['schema_version']} is not understood by this build (expects 1)")
    for field in ('operation_kind', 'phase'):
        if not isinstance(value[field], str) or not value[field]:
            _fail('RUN_STATE_AMBIGUOUS', 'invalid control state ' + field)
    if not isinstance(value['run_id'], str) or not value['run_id']:
        _fail('RUN_STATE_AMBIGUOUS', "control state is missing the required field 'run_id'")
    for field in ('owner', 'state_hashes', 'timestamps'):
        if not isinstance(value[field], dict):
            _fail('RUN_STATE_AMBIGUOUS', 'invalid control state ' + field)
    for field in ('pid', 'host', 'process_start_time'):
        if field not in value['owner']:
            _fail('RUN_STATE_AMBIGUOUS', f"control state owner is missing '{field}'")
    for field in ('head', 'target_tip', 'return_tip', 'origin_master', 'index_state'):
        if field not in value['state_hashes']:
            _fail('RUN_STATE_AMBIGUOUS', f"control state state_hashes is missing '{field}'")
    return value


def verify_binding(product_root, binding):
    if not isinstance(binding, dict) or set(binding) != {'source_root', 'revision', 'export_identity'}:
        _fail('RUN_BINDING_MISSING', 'source_root, revision and export_identity required')
    source, sha, identity = (binding[k] for k in ('source_root', 'revision', 'export_identity'))
    if not isinstance(source, str) or not Path(source).is_absolute():
        _fail('RUN_BINDING_INVALID', 'absolute bound source repository required')
    if not isinstance(identity, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', identity):
        _fail('RUN_BINDING_INVALID', 'invalid bound export identity')
    common = common_directory(product_root)
    _contained(common / 'gepetto-devinfra' / _hash(sha, 40), common)
    export = verify_export(source, sha, common / 'gepetto-devinfra' / sha)
    if export.identity != identity:
        _fail('RUN_BINDING_MISMATCH', 'export identity differs from run binding')
    return export


def selected_binding(product_root, *, require_run=False, binary_names=()):
    common = common_directory(product_root)
    state_path = common / 'gepetto-run-state.json'
    if state_path.exists() or state_path.is_symlink():
        state = _read_state(state_path)
        binding = state.get('devinfra')
        export = verify_binding(product_root, binding)
    else:
        if require_run:
            _fail('RUN_BINDING_MISSING', 'no common-dir run state')
        config, _ = _config_snapshot(common)
        source = _config_value(product_root, config, ROOT_KEY)
        sha = _config_value(product_root, config, REVISION_KEY)
        if not source or not sha:
            _fail('ACTIVATION_UNCONFIGURED', 'common-local activated revision required')
        if not Path(source).is_absolute():
            _fail('SOURCE_ROOT_REQUIRED', source)
        _contained(common / 'gepetto-devinfra' / sha, common)
        export = verify_export(source, _hash(sha, 40), common / 'gepetto-devinfra' / sha)
        binding = {'source_root': str(Path(source).resolve()), 'revision': sha, 'export_identity': export.identity}
    binaries = resolve_binaries(export, common, names=binary_names)
    return {'binding': binding, 'export': str(export.path), 'binaries': {k: str(v) for k, v in binaries.items()}}


def executing_identity(product_root=None):
    root = product_root or os.environ.get('OS_DEVINFRA_PRODUCT_ROOT')
    if not root:
        _fail('PRODUCT_ROOT_REQUIRED', 'executed identity requires explicit product root')
    selected = selected_binding(root)
    export = Path(selected['export']).resolve()
    # Checked against the executing package -- the directory this file runs from --
    # rather than re-deriving the export's layout: the export is verified to carry
    # exactly one layout, so a layout package with its own `__init__.py` there is it.
    # An export of another layout (a pre-rename `gepetto_devinfra` revision) answers
    # through its own engine, never this one.
    executing = Path(__file__).resolve()
    package = executing.parent.name
    if (package not in PACKAGE_LAYOUTS or not (export / package / '__init__.py').is_file()
            or executing != export / package / 'revisions.py'):
        _fail('EXECUTED_EXPORT_MISMATCH', 'engine must execute from the verified selected export')
    for name, module in tuple(sys.modules.items()):
        if name == package or name.startswith(package + '.'):
            origin = getattr(module, '__file__', None)
            if origin is not None and not Path(origin).resolve().is_relative_to(export):
                _fail('EXECUTED_MODULE_ORIGIN_MISMATCH', name)
    binding = selected['binding']
    return binding['revision'], binding['export_identity']


def acquire_run(product_root, state, executing_root):
    common = common_directory(product_root)
    root = common / 'gepetto-devinfra'
    _directory_under(root, common)
    # Activation, cleanup and acquisition share a short control transaction.
    with _publication_lock(root, 'control'):
        target = common / 'gepetto-run-state.json'
        if target.exists() or target.is_symlink():
            _fail('RUN_ALREADY_ACQUIRED', target)
        selected = selected_binding(product_root, binary_names=None)
        if Path(executing_root).resolve() != Path(selected['export']).resolve():
            _fail('EXECUTED_EXPORT_MISMATCH', 'activation changed before acquisition; retry')
        if not isinstance(state, dict) or type(state.get('schema_version')) is not int or state['schema_version'] != 1 or 'devinfra' in state:
            _fail('RUN_STATE_INVALID', 'new unbound schema-v1 state required')
        required = {'run_id', 'operation_kind', 'phase', 'owner', 'state_hashes', 'timestamps'}
        initial = {'integrate': 'INTEGRATING', 'assign': 'ASSIGNING', 'sync': 'SYNC_PREPARING', 'retire': 'RETIRING', 'park': 'PARKING'}
        kind = state.get('operation_kind')
        if not required <= state.keys() or not isinstance(kind, str) or kind not in initial or state.get('phase') != initial[kind] or not isinstance(state.get(kind), dict):
            _fail('RUN_STATE_INVALID', 'complete initial operation state required')
        if not isinstance(state['run_id'], str) or not state['run_id']:
            _fail('RUN_STATE_INVALID', 'run identity required')
        for field, keys in (('owner', {'pid', 'host', 'process_start_time'}), ('state_hashes', {'head', 'target_tip', 'return_tip', 'origin_master', 'index_state'}), ('timestamps', {'created', 'updated'})):
            if not isinstance(state[field], dict) or not keys <= state[field].keys():
                _fail('RUN_STATE_INVALID', 'incomplete initial ' + field)
        state = state | {'devinfra': selected['binding']}
        _write(target, _json(state))
        return state



@contextmanager
def _cleanup_guard(root):
    guard = root / '.cleanup.guard'
    _contained(guard, root)
    if guard.exists() and not _regular(guard):
        _fail('CLEANUP_AMBIGUOUS', guard)
    with guard.open('a+b') as stream:
        if stream.tell() == 0:
            stream.write(b'\0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            _fail('CLEANUP_BUSY', 'another PL cleanup holds the advisory guard')
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

def cleanup(product_root, revision=None, *, artifact=None, pl=False):
    if not pl:
        _fail('PL_AUTHORIZATION_REQUIRED', 'cleanup requires explicit PL authorization')
    if revision is not None and artifact is not None:
        _fail('CLEANUP_TARGET_AMBIGUOUS', 'choose one revision or one stale artifact')
    common = common_directory(product_root)
    root = common / 'gepetto-devinfra'
    if not _directory(root):
        _fail('EXPORT_MISSING', root)
    with _cleanup_guard(root), (nullcontext() if artifact == 'control.lock' else _publication_lock(root, 'control')):
        config, _ = _config_snapshot(common)
        activated = _config_value(product_root, config, REVISION_KEY)
        if not activated:
            _fail('CLEANUP_AMBIGUOUS', 'activated revision is not configured')
        _hash(activated, 40)
        activation = status(product_root)
        if activation.get('export_state') != 'VERIFIED' or activation.get('binary_store_state') != 'VERIFIED':
            _fail('CLEANUP_AMBIGUOUS', 'activation cannot be verified')
        legacy = common / 'gepetto-integration.lock'
        if legacy.exists() or legacy.is_symlink():
            _fail('CLEANUP_AMBIGUOUS', 'legacy unbound run requires manual PL resolution')
        active = common / 'gepetto-run-state.json'
        if active.exists() or active.is_symlink():
            _fail('CLEANUP_REFERENCED', 'active control slot exists')
        archive = common / 'gepetto-run-archive'
        if archive.exists() or archive.is_symlink():
            if not _directory(archive):
                _fail('CLEANUP_AMBIGUOUS', archive)
            for entry in archive.iterdir():
                if not _regular(entry) or entry.suffix != '.json':
                    _fail('CLEANUP_AMBIGUOUS', entry)
                state = _read_state(entry)
                if state['phase'] not in _TERMINAL_PHASES:
                    _fail('CLEANUP_AMBIGUOUS', 'non-terminal or unknown archive phase in ' + str(entry))
                # Terminal records retain evidence, not executable run authority.
                # Their historical bindings are neither required nor reconstructed.
        if artifact is not None:
            relative = _relative(artifact)
            target = root / relative
            _contained(target, root)
            name = target.name
            if target.parent not in (root, root / 'bin-store'):
                _fail('STALE_ARTIFACT_REFUSED', relative)
            if name.endswith('.lock') and _regular(target):
                pattern = r'[0-9a-f]{64}\.lock' if target.parent == root / 'bin-store' else r'(?:control|[0-9a-f]{40})\.lock'
                if not re.fullmatch(pattern, name):
                    _fail('STALE_ARTIFACT_AMBIGUOUS', relative)
                try:
                    pid = int(target.read_text(encoding='ascii'))
                except (ValueError, OSError):
                    _fail('STALE_ARTIFACT_AMBIGUOUS', relative)
            else:
                match = re.fullmatch(r'\.(?:export|binary)-(\d+)-[a-zA-Z0-9_]+', name)
                if not match or not _directory(target):
                    _fail('STALE_ARTIFACT_AMBIGUOUS', relative)
                pid = int(match[1])
            if pid <= 0 or time.time() - target.stat().st_mtime < 60:
                _fail('STALE_ARTIFACT_AMBIGUOUS', relative)
            if os.name == 'nt':
                import ctypes
                kernel = ctypes.WinDLL('kernel32', use_last_error=True)
                kernel.OpenProcess.restype = ctypes.c_void_p
                kernel.CloseHandle.argtypes = [ctypes.c_void_p]
                handle = kernel.OpenProcess(0x1000, False, pid)
                if handle:
                    kernel.CloseHandle(handle)
                    _fail('STALE_OWNER_ALIVE', str(pid))
                if ctypes.get_last_error() != 87:
                    _fail('STALE_ARTIFACT_AMBIGUOUS', 'cannot prove owner dead')
            else:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    pass
                except OSError:
                    _fail('STALE_ARTIFACT_AMBIGUOUS', 'cannot prove owner dead')
                else:
                    _fail('STALE_OWNER_ALIVE', str(pid))
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
            return {'removed_artifact': relative}
        sha = _hash(revision, 40)
        if sha == activated:
            _fail('CLEANUP_ACTIVATED', sha)
        if (root / (sha + '.lock')).exists():
            _fail('CLEANUP_PUBLICATION_BUSY', sha)
        target = root / sha
        _contained(target, root)
        if not _directory(target):
            _fail('EXPORT_MISSING', sha)
        shutil.rmtree(target)
        return {'removed_export': sha}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("activate", "update", "status", "resolve", "acquire", "cleanup"))
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--revision")
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--binary-source", type=Path)
    parser.add_argument("--pl", action="store_true")
    parser.add_argument("--require-run", action="store_true")
    parser.add_argument("--executing-root", type=Path)
    parser.add_argument("--artifact")
    parser.add_argument("--state-json")
    args = parser.parse_args(argv)
    try:
        if args.action == "update":
            installation = Path(__file__).resolve().parents[1]
            result = update(args.repo_root, args.revision,
                            source_root=args.source_root if args.source_root is not None else installation,
                            binary_source=args.binary_source if args.binary_source is not None else installation / 'tools/bin',
                            pl=args.pl)
            print(json.dumps(result, sort_keys=True))
            print(f"[PASS] DevInfra Update — {args.revision} — Export VERIFIED — Binaries VERIFIED", file=sys.stderr)
            return 0
        if args.action == "resolve":
            print(json.dumps(selected_binding(args.repo_root, require_run=args.require_run)))
            return 0
        if args.action == "acquire":
            print(json.dumps(acquire_run(args.repo_root, json.loads(args.state_json) if args.state_json is not None else json.load(sys.stdin), args.executing_root)))
            return 0
        if args.action == "cleanup":
            print(json.dumps(cleanup(args.repo_root, args.revision, artifact=args.artifact, pl=args.pl)))
            return 0
        if args.action == "status":
            result = status(args.repo_root)
            print(json.dumps(result, sort_keys=True))
            return 2 if "reason" in result else 0
        result = activate(args.repo_root, args.revision, source_root=args.source_root, binary_source=args.binary_source, pl=args.pl)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (RevisionError, OSError, ValueError) as error:
        print(f"[BLOCK] DevInfra Update — {error}" if args.action == 'update' else f"BLOCK: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
