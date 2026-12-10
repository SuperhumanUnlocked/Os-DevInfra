"""Collect the exact source identity to which development evidence binds."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

from .contracts import (
    ChangeKind,
    ChangeSet,
    CommittedChangeSet,
    RangeEntry,
    SnapshotArea,
    SnapshotEntry,
    committed_range_identity,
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


# --- BL-182 OD5: committed work, planned straight from git -----------------

#: The full object id git prints; an abbreviated or symbolic tip would let the
#: HEAD check below compare a name with itself.
_OBJECT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _git_status(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    try:
        return subprocess.run(("git", "-C", str(root), *args), capture_output=True, check=False)
    except OSError as error:
        raise ContractError(f"git is unavailable: {error}") from error


def _head(root: Path) -> str:
    return _git(root, "rev-parse", "--verify", "HEAD").decode("ascii").strip()


def _unclean_state(root: Path) -> list[str]:
    """Staged, unstaged and non-ignored untracked paths; empty on a clean tree."""
    raw = _git(root, "--no-optional-locks", "status", "--porcelain=v1", "-z",
               "--untracked-files=all", "--ignore-submodules=none")
    tokens = [token for token in raw.split(b"\0")]
    found: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if len(token) < 4:
            continue
        code, path = token[:2].decode("ascii", errors="replace"), token[3:].decode("utf-8", errors="replace")
        if code == "??":
            found.append(f"untracked {path}")
            continue
        if code[0] in "RC":
            index += 1
        if code[0] != " ":
            found.append(f"staged {path}")
        if code[1] != " ":
            found.append(f"unstaged {path}")
    return found


def _committed_range(root: Path, base: str, tip: str) -> str:
    """Every R5 precondition but emptiness; returns the resolved base commit."""
    if not isinstance(tip, str) or not _OBJECT_ID.fullmatch(tip):
        raise ContractError(
            f"COMMITTED_RANGE_TIP_INVALID: the tip must be a full commit id, got {tip!r}"
        )
    head = _head(root)
    if head != tip:
        raise ContractError(f"COMMITTED_RANGE_HEAD_NOT_TIP: HEAD is {head}, the range tip is {tip}")
    if not isinstance(base, str) or not base:
        raise ContractError("COMMITTED_RANGE_BASE_UNRESOLVED: no base was given")
    resolved = _git_status(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{base}^{{commit}}")
    base_commit = resolved.stdout.decode("ascii", errors="replace").strip()
    if resolved.returncode != 0 or not _OBJECT_ID.fullmatch(base_commit):
        raise ContractError(f"COMMITTED_RANGE_BASE_UNRESOLVED: {base!r} names no commit")
    ancestor = _git_status(root, "merge-base", "--is-ancestor", base_commit, tip)
    if ancestor.returncode == 1:
        raise ContractError(
            f"COMMITTED_RANGE_BASE_NOT_ANCESTOR: {base_commit} is not an ancestor of {tip}"
        )
    if ancestor.returncode != 0:
        detail = ancestor.stderr.decode("utf-8", errors="replace").strip()
        raise ContractError(f"git merge-base --is-ancestor failed: {detail}")
    unclean = _unclean_state(root)
    if unclean:
        shown = "; ".join(unclean[:10]) + (f"; +{len(unclean) - 10} more" if len(unclean) > 10 else "")
        raise ContractError(f"COMMITTED_RANGE_NOT_CLEAN: {shown}")
    return base_commit


def committed_source_identity(root: Path, catalog_digest: str, *, base: str, tip: str) -> str:
    """The identity planning, every execution probe and acceptance bind to (R4).

    Refuses (R5) a tip that is not a full commit id, HEAD other than the tip, an
    unresolvable base, a base that is not an ancestor of the tip, staged,
    unstaged or non-ignored untracked state, and an empty range.
    """
    root = Path(root).resolve()
    validate_digest(catalog_digest, field="live catalog digest")
    base_commit = _committed_range(root, base, tip)
    differs = _git_status(root, "diff", "--quiet", "--no-ext-diff", base_commit, tip)
    if differs.returncode == 0:
        raise ContractError(f"COMMITTED_RANGE_EMPTY: {base_commit}..{tip} changes no path")
    if differs.returncode != 1:
        detail = differs.stderr.decode("utf-8", errors="replace").strip()
        raise ContractError(f"git diff --quiet failed: {detail}")
    if _head(root) != tip:
        raise ContractError(f"COMMITTED_RANGE_HEAD_NOT_TIP: HEAD moved away from {tip}")
    return committed_range_identity(base_commit, tip, catalog_digest)


def collect_committed_changeset(
    root: Path, catalog_digest: str, *, base: str, tip: str,
) -> CommittedChangeSet:
    """Git's own tree diff base -> tip of a clean tree whose HEAD is the tip (R1).

    Content and modes are read from the tip commit, never from the worktree; a
    symlink is its git blob (mode 120000), as in the dirty collector.
    """
    root = Path(root).resolve()
    validate_digest(catalog_digest, field="live catalog digest")
    base_commit = _committed_range(root, base, tip)
    data = _git(root, "diff", "--raw", "-z", "--no-abbrev", "--find-renames", "--no-ext-diff",
                base_commit, tip)
    entries: list[RangeEntry] = []
    for status_code, mode, path, old_path in parse_raw_diff(data):
        kind = _kind(status_code)
        content = None if kind is ChangeKind.DELETED else _git(root, "show", f"{tip}:{path}")
        entries.append(RangeEntry(
            path=path,
            kind=kind,
            content_digest=None if content is None else digest_content(content),
            file_mode=None if content is None else mode,
            old_path=old_path if kind is ChangeKind.RENAMED else None,
        ))
    if not entries:
        raise ContractError(f"COMMITTED_RANGE_EMPTY: {base_commit}..{tip} changes no path")
    if _head(root) != tip:
        raise ContractError(f"COMMITTED_RANGE_HEAD_NOT_TIP: HEAD moved away from {tip}")
    return CommittedChangeSet(
        base_commit=base_commit,
        tip_commit=tip,
        entries=tuple(sorted(entries, key=lambda entry: (entry.path, entry.old_path or ""))),
        catalog_digest=catalog_digest,
        development_identity=committed_range_identity(base_commit, tip, catalog_digest),
        repository=root,
    )
