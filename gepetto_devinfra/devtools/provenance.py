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
    is_primary: bool = True,
    cwd: str | os.PathLike[str] | None = None,
    pythonpath: str | None = None,
    sys_path: Sequence[str] | None = None,
    importer: Callable[[], ModuleType] | None = None,
    tool_root: str | os.PathLike[str] | None = None,
    tool_importer: Callable[[], ModuleType] | None = None,
) -> ProvenanceResult:
    """Prove the current (or supplied) interpreter state belongs to ``lane_root``.

    Every parameter defaults to live process state; tests pass synthetic values.
    All five checks always run so a failure report is complete rather than
    first-failure-only.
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

    # 4 — no lane-local .venv for a non-primary lane (D23: lane 2 uses the central env)
    lane_venv = root / ".venv"
    if not is_primary and lane_venv.exists():
        reasons.append(f"non-primary lane owns a local .venv (forbidden by D23): {lane_venv}")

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


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m gepetto_devinfra.devtools.provenance",
        description="Fail-closed proof that this process runs in its assigned lane.",
    )
    parser.add_argument("--lane-root", required=True, help="Assigned lane root.")
    parser.add_argument(
        "--non-primary",
        action="store_true",
        help="Lane 2+: additionally assert no lane-local .venv exists (D23).",
    )
    parser.add_argument("--tool-root", required=True, help="Explicit DevInfra checkout root.")
    args = parser.parse_args(argv)

    result = check(args.lane_root, is_primary=not args.non_primary, tool_root=args.tool_root)
    print(result.render())
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
