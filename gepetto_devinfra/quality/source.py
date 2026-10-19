"""Collect the exact source identity to which development evidence binds."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from .contracts import (
    ChangeKind,
    ChangeSet,
    SnapshotArea,
    SnapshotEntry,
)
from .identity import ContractError, digest_content, validate_digest


def _git(root: Path, *args: str) -> bytes:
    try:
        completed = subprocess.run(
            ("git", "-C", str(root), *args),
            capture_output=True,
            check=False,
        )
    except OSError as error:
        raise ContractError(f"git is unavailable: {error}") from error
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise ContractError(f"git {' '.join(args)} failed: {detail}")
    return completed.stdout


def _decode_path(value: bytes) -> str:
    path = value.decode("utf-8", errors="strict").replace("\\", "/")
    if not path or path.startswith("/") or "//" in path:
        raise ContractError(f"git returned a non-canonical repository path {path!r}")
    return path


def parse_raw_diff(data: bytes) -> tuple[tuple[str, str, str, str | None], ...]:
    """Parse `git diff --raw -z` into (status, mode, path, old_path)."""
    tokens = data.split(b"\0")
    if tokens and tokens[-1] == b"":
        tokens.pop()
    result: list[tuple[str, str, str, str | None]] = []
    index = 0
    while index < len(tokens):
        header = tokens[index].decode("ascii", errors="strict")
        index += 1
        fields = header.split()
        if len(fields) != 5 or not fields[0].startswith(":"):
            raise ContractError(f"malformed git raw-diff header {header!r}")
        new_mode = fields[1]
        status_code = fields[4]
        if index >= len(tokens):
            raise ContractError("git raw-diff entry is missing its path")
        first_path = _decode_path(tokens[index])
        index += 1
        if status_code.startswith(("R", "C")):
            if index >= len(tokens):
                raise ContractError("git rename/copy entry is missing its current path")
            current_path = _decode_path(tokens[index])
            index += 1
            result.append((status_code, new_mode, current_path, first_path))
        else:
            result.append((status_code, new_mode, first_path, None))
    return tuple(result)


def _kind(status_code: str) -> ChangeKind:
    mapping = {
        "M": ChangeKind.MODIFIED,
        "T": ChangeKind.MODIFIED,
        "A": ChangeKind.ADDED,
        "D": ChangeKind.DELETED,
        "R": ChangeKind.RENAMED,
        "C": ChangeKind.ADDED,
    }
    try:
        return mapping[status_code[:1]]
    except KeyError as error:
        raise ContractError(f"unsupported git change status {status_code!r}") from error


def _working_content(root: Path, path: str, mode: str) -> bytes:
    target = root / Path(path)
    if mode == "120000":
        return os.readlink(target).encode("utf-8")
    return target.read_bytes()


def collect_development_changeset(
    root: Path,
    catalog_digest: str,
    *,
    base_ref: str = "master",
) -> ChangeSet:
    """Capture complete non-ignored index/worktree/untracked state.

    Exact bytes are hashed without line-ending normalization. Tracked file modes
    come from Git raw-diff metadata. Untracked executable bits come from the live
    filesystem, while symlinks use Git mode 120000.
    """
    root = root.resolve()
    validate_digest(catalog_digest, field="live catalog digest")
    head = _git(root, "rev-parse", "HEAD").decode("ascii").strip()
    if not isinstance(base_ref, str) or not base_ref:
        raise ContractError("snapshot base_ref must be a non-empty string")
    base = _git(root, "merge-base", "HEAD", base_ref).decode("ascii").strip()
    if not head or not base:
        raise ContractError("git did not return base and HEAD identities")
    entries: list[SnapshotEntry] = []
    raw_args = ("--raw", "-z", "--no-abbrev", "--find-renames")
    for area, data in (
        (SnapshotArea.INDEX, _git(root, "diff", "--cached", *raw_args)),
        (SnapshotArea.WORKTREE, _git(root, "diff", *raw_args)),
    ):
        for status_code, mode, path, old_path in parse_raw_diff(data):
            kind = _kind(status_code)
            if kind is ChangeKind.DELETED:
                content = None
                current_mode = None
            elif area is SnapshotArea.INDEX:
                content = _git(root, "show", f":{path}")
                current_mode = mode
            else:
                content = _working_content(root, path, mode)
                current_mode = mode
            entries.append(SnapshotEntry(
                path=path,
                area=area,
                kind=kind,
                content_digest=None if content is None else digest_content(content),
                file_mode=current_mode,
                old_path=old_path if kind is ChangeKind.RENAMED else None,
            ))
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    for raw_path in sorted(item for item in untracked.split(b"\0") if item):
        path = _decode_path(raw_path)
        target = root / Path(path)
        metadata = target.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            mode = "120000"
        elif metadata.st_mode & stat.S_IXUSR:
            mode = "100755"
        else:
            mode = "100644"
        entries.append(SnapshotEntry(
            path=path,
            area=SnapshotArea.UNTRACKED,
            kind=ChangeKind.UNTRACKED,
            content_digest=digest_content(_working_content(root, path, mode)),
            file_mode=mode,
        ))
    return ChangeSet.create(
        base_identity=base,
        head_identity=head,
        entries=tuple(entries),
        catalog_digest=catalog_digest,
    )
