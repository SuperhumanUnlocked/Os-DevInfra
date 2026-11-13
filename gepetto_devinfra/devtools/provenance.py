"""Execution-provenance preflight (concept D26).

Runs BEFORE any lane command. The check order is the contract: path
assertions are evaluated against the *supplied* interpreter state and the
``Gepetto`` import is attempted LAST, so a wrong-lane import can never be the
thing that establishes the answer. Nothing here mutates cwd, os.environ, or
sys.path.
"""
from __future__ import annotations

import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

PASS = "PASS"
FAIL = "FAIL"

# A directory is a repository root if it carries both markers.
_REPO_MARKERS = ("pyproject.toml", "Gepetto")


@dataclass(frozen=True)
class ProvenanceResult:
    verdict: str
    reasons: tuple[str, ...] = field(default=())

    @property
    def ok(self) -> bool:
        return self.verdict == PASS

    def render(self) -> str:
        if self.ok:
            return PASS
        listed = "\n".join(f"  - {r}" for r in self.reasons)
        return f"{FAIL}\n{listed}"


def _resolve(p: str | os.PathLike[str]) -> Path:
    return Path(p).expanduser().resolve()


def _is_within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def is_repo_root(path: Path) -> bool:
    """True if ``path`` looks like a Gepetto repository root."""
    return all((path / marker).exists() for marker in _REPO_MARKERS)


def _pythonpath_entries(pythonpath: str | None) -> list[str]:
    if not pythonpath:
        return []
    return [e for e in pythonpath.split(os.pathsep) if e.strip()]


def _import_gepetto() -> ModuleType:
    from importlib import import_module

    return import_module("Gepetto")  # deliberately last: prove the explicit product origin


def check(
    lane_root: str | os.PathLike[str],
    *,
    is_primary: bool | None = None,
    cwd: str | os.PathLike[str] | None = None,
    pythonpath: str | None = None,
    sys_path: Sequence[str] | None = None,
    importer: Callable[[], ModuleType] | None = None,
    tool_root: str | os.PathLike[str] | None = None,
    tool_importer: Callable[[], ModuleType] | None = None,
) -> ProvenanceResult:
    """Prove the current (or supplied) interpreter state belongs to ``lane_root``.

    Every parameter defaults to live process state; tests pass synthetic values.
    ``is_primary`` defaults to ``None`` (lane kind not stated). Checks 1–3 and 5
    always run. Check 4 runs only when the kind is stated: ``True`` requires
    ``<root>/.git`` to be a directory, ``False`` requires it to be a file.
    Stated checks are collected together, not first-failure-only.
    """
    root = _resolve(lane_root)
    reasons: list[str] = []

    if not root.is_dir():
        return ProvenanceResult(FAIL, (f"lane root does not exist: {root}",))

    # 1 — working directory
    actual_cwd = _resolve(cwd if cwd is not None else Path.cwd())
    if not _is_within(actual_cwd, root):
        reasons.append(f"cwd is outside the lane root: {actual_cwd} not under {root}")

    # 2 — PYTHONPATH begins with the lane root
    raw_pp = os.environ.get("PYTHONPATH") if pythonpath is None else pythonpath
    pp_entries = _pythonpath_entries(raw_pp)
    if not pp_entries:
        reasons.append("PYTHONPATH is unset or empty; expected it to begin with the lane root")
    elif _resolve(pp_entries[0]) != root:
        reasons.append(
            f"PYTHONPATH does not begin with the lane root: first entry "
            f"{_resolve(pp_entries[0])} != {root}"
        )

    # 3 — no foreign repository root earlier in sys.path
    entries = list(sys.path if sys_path is None else sys_path)
    resolved = [(_resolve(e) if e else actual_cwd) for e in entries]
    try:
        lane_index = resolved.index(root)
    except ValueError:
        lane_index = len(resolved)
        reasons.append(f"lane root is not on sys.path: {root}")
    # De-duplicated: one repo root commonly appears twice (cwd entry + PYTHONPATH
    # entry) and repeating it adds noise, not information.
    seen_foreign: set[Path] = set()
    for entry in resolved[:lane_index]:
        if entry != root and entry not in seen_foreign and is_repo_root(entry):
            seen_foreign.add(entry)
            reasons.append(f"foreign repository root precedes the lane root on sys.path: {entry}")

    # 4 — worktree topology, only when the caller states the lane kind.
    # Primary: <root>/.git is a directory. Linked worktree: it is a file.
    git_entry = root / ".git"
    if is_primary is True and not git_entry.is_dir():
        reasons.append(f"primary lane .git is not a directory: {git_entry}")
    elif is_primary is False and not git_entry.is_file():
        reasons.append(f"non-primary lane .git is not a file: {git_entry}")

    # 5 — the resolved Gepetto package, attempted last
    try:
        module = (importer or _import_gepetto)()
    except Exception as e:
        reasons.append(f"import Gepetto failed: {e!r}")
    else:
        module_file = getattr(module, "__file__", None)
        if not module_file:
            reasons.append("imported Gepetto has no __file__; cannot prove its origin")
        elif not _is_within(_resolve(module_file), root):
            reasons.append(
                f"import Gepetto resolves outside the lane root: {_resolve(module_file)}"
            )

    # BL-171 AP-2c PL/PM adapter: product-first remains mandatory above.
    if tool_root is not None:
        tool = _resolve(tool_root)
        if len(pp_entries) < 2 or _resolve(pp_entries[1]) != tool:
            reasons.append(f"DevInfra root must follow the product root on PYTHONPATH: {tool}")
        try:
            from importlib import import_module
            module = (tool_importer or (lambda: import_module("gepetto_devinfra")))()
            origin = getattr(module, "__file__", None)
            if not origin or not _is_within(_resolve(origin), tool):
                reasons.append(f"gepetto_devinfra resolves outside the DevInfra root: {origin}")
        except Exception as error:
            reasons.append(f"import gepetto_devinfra failed: {error!r}")

    return ProvenanceResult(FAIL, tuple(reasons)) if reasons else ProvenanceResult(PASS)


def check_provider(product_root, tool_root, *, expected_python, lock_path, lock_sha256,
                   actual_python=None, actual_prefix=None, modules=None) -> ProvenanceResult:
    """Prove both namespaces, selected interpreter and unchanged world lock in the child."""
    import hashlib
    product, tool = _resolve(product_root), _resolve(tool_root)
    def tool_spec():
        from importlib.util import find_spec
        spec = find_spec("gepetto_devinfra")
        module = ModuleType("gepetto_devinfra")
        module.__file__ = None if spec is None else spec.origin
        return module
    result = check(product, tool_root=tool, tool_importer=tool_spec)
    reasons = list(result.reasons)
    origin = getattr(tool_spec(), "__file__", None)
    if not origin or _resolve(origin) != tool / "gepetto_devinfra/__init__.py":
        reasons.append(f"gepetto_devinfra resolves outside the declared tool package: {origin}")
    actual = _resolve(actual_python if actual_python is not None else sys.executable)
    expected = _resolve(expected_python)
    prefix = _resolve(actual_prefix if actual_prefix is not None else sys.prefix)
    if prefix != expected.parent.parent:
        reasons.append(f"provider world prefix mismatch: {prefix} != {expected.parent.parent}")
    if sys.version_info[:2] != (3, 14):
        reasons.append(f"provider Python world version mismatch: {sys.version_info[:2]} != (3, 14)")
    if actual != expected:
        reasons.append(f"provider interpreter mismatch: {actual} != {expected}")
    lock = _resolve(lock_path)
    if not _is_within(lock, product):
        reasons.append(f"provider lock outside product root: {lock}")
    else:
        try:
            got = hashlib.sha256(lock.read_bytes()).hexdigest()
            if got != lock_sha256:
                reasons.append(f"provider world lock changed: {lock}")
        except OSError as error:
            reasons.append(f"provider world lock unreadable: {lock}: {error}")
    for name, module in list((sys.modules if modules is None else modules).items()):
        owner = product / "Gepetto" if name == "Gepetto" or name.startswith("Gepetto.") else (
            tool / "gepetto_devinfra" if name == "gepetto_devinfra" or name.startswith("gepetto_devinfra.") else None
        )
        if owner is None:
            continue
        origin = getattr(module, "__file__", None)
        if name in ("Gepetto", "gepetto_devinfra") and (
                not origin or _resolve(origin) != owner / "__init__.py"):
            reasons.append(f"provider top-level package origin mismatch: {name}: {origin}")
        namespace = list(getattr(module, "__path__", ())) if not origin else []
        origins = [origin] if origin else namespace
        if not origins or any(not _is_within(_resolve(path), owner) for path in origins):
            reasons.append(f"provider module origin mismatch: {name}: {origins} not under {owner}")
    return ProvenanceResult(FAIL, tuple(reasons)) if reasons else ProvenanceResult(PASS)


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m gepetto_devinfra.devtools.provenance",
        description=(
            "Fail-closed proof that this process runs in its assigned lane. "
            "Worktree topology is checked only when --primary or --non-primary is stated."
        ),
    )
    parser.add_argument("--lane-root", required=True, help="Assigned lane root.")
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument(
        "--primary",
        action="store_true",
        help="State a primary checkout: <lane-root>/.git must be a directory.",
    )
    kind.add_argument(
        "--non-primary",
        action="store_true",
        help="State a linked worktree: <lane-root>/.git must be a file.",
    )
    parser.add_argument("--tool-root", required=True, help="Explicit DevInfra checkout root.")
    parser.add_argument("--expected-python")
    parser.add_argument("--lock-path")
    parser.add_argument("--lock-sha256")
    args = parser.parse_args(argv)

    provider_args = (args.expected_python, args.lock_path, args.lock_sha256)
    if any(provider_args) and not all(provider_args):
        parser.error("provider provenance requires expected-python, lock-path and lock-sha256")
    if args.primary:
        stated = True
    elif args.non_primary:
        stated = False
    else:
        stated = None
    # Provider proof states no lane kind: --primary and --non-primary do not apply.
    result = (check_provider(args.lane_root, args.tool_root,
        expected_python=args.expected_python, lock_path=args.lock_path,
        lock_sha256=args.lock_sha256) if all(provider_args) else
        check(args.lane_root, is_primary=stated, tool_root=args.tool_root))
    print(result.render())
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
