"""Verified Git revision exports and explicit PL activation; no run binding."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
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
    required = {"gepetto_devinfra/__init__.py", "tools/bin/manifest.toml"}
    if not required <= names:
        _fail("EXPORT_LAYOUT_INVALID", sorted(required - names))
    return source, tree, tuple(sorted(entries))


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


def _materialize(source, revision, stage, entries):
    expected = {name: (mode, blob) for name, mode, blob in entries}
    emitted = set()
    archive_bytes = _git(source, "archive", "--format=tar", revision)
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
        stage = Path(tempfile.mkdtemp(prefix=".export-", dir=root))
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


def resolve_binaries(export, product_common):
    store = Path(product_common).resolve() / "gepetto-devinfra/bin-store"
    _contained(store, Path(product_common).resolve())
    return {name: _verify_binary(store / asset, asset, exe, members) for name, asset, exe, members in _manifest(export)}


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
            stage = Path(tempfile.mkdtemp(prefix=".binary-", dir=store))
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
    if not pl:
        _fail("PL_AUTHORIZATION_REQUIRED", "activation requires explicit PL authorization")
    product_root = Path(product_root).resolve()
    common = common_directory(product_root)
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
    _activate_config(product_root, common, before, source, revision)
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("activate", "status"))
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--revision")
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--binary-source", type=Path)
    parser.add_argument("--pl", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "status":
            result = status(args.repo_root)
            print(json.dumps(result, sort_keys=True))
            return 2 if "reason" in result else 0
        result = activate(args.repo_root, args.revision, source_root=args.source_root, binary_source=args.binary_source, pl=args.pl)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (RevisionError, OSError, ValueError) as error:
        print(f"BLOCK: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
