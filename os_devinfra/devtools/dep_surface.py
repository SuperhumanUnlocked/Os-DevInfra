"""Dependency-contract surface scan for the PARALLEL-mode guard preflight.

A NORMAL BL may not modify a dependency contract of a world that requires
``Maintenance``; doing so silently is what this detects. Touching ``uv.lock`` is
NOT the criterion — a ``pyproject.toml`` or ``.python-version`` change
regenerates the lock indirectly, so each tracked file of such a world is a
verdict on its own.

Whether a Python world requires ``Maintenance`` is a declared attribute of the
world (`DEPENDENCY_WORLDS`). The Assessment world
declares it false: its contract files stay TRACKED (they remain catalog triggers
and the report still lists them), but touching them is not a verdict. What keeps
a shared-package move MX is the lock-parity tripwire
(Product ``os_organism/E3/devtools/tests/test_dep_surface.py::TestWorldLockParity``),
not this scan.

Rust provisioning is guarded separately from Python worlds: every
``rust-toolchain.toml``, the entire seed tree, tool pins and the provisioner
require Maintenance. Observer Cargo manifests, locks and sources do not.
"""
from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

CLEAN = "CLEAN"
UNDECLARED = "UNDECLARED_DEPENDENCY_MAINTENANCE"

# Repo-relative, forward-slash (git's own output form). One triple per
# dependency world; all three are tracked, and which of them require Maintenance
# is declared once, in `DEPENDENCY_WORLDS`.
ROOT_WORLD: tuple[str, ...] = (
    "pyproject.toml",
    "uv.lock",
    ".python-version",
)
DEVICE_AGENT_WORLD: tuple[str, ...] = (
    "os_organism/EC/device_agents/pyproject.toml",
    "os_organism/EC/device_agents/uv.lock",
    "os_organism/EC/device_agents/.python-version",
)
# BL-147 AP-1b. The Assessment Center's own world. Under the `Maintenance` guard
# from AP-1b until AP-X, when it declared `maintenance_required=False` (below).
ASSESSMENT_WORLD: tuple[str, ...] = (
    "os_organism/E3/assessment/pyproject.toml",
    "os_organism/E3/assessment/uv.lock",
    "os_organism/E3/assessment/.python-version",
)
DEPENDENCY_CONTRACT_FILES: frozenset[str] = frozenset(
    ROOT_WORLD + DEVICE_AGENT_WORLD + ASSESSMENT_WORLD
)


@dataclass(frozen=True)
class DependencyWorld:
    """One uv world's contract files and whether editing them needs Maintenance."""

    name: str
    files: tuple[str, ...]
    maintenance_required: bool


# BL-147 AP-X WO-X-B (PL R1/R2). A world added later declares its own
# `maintenance_required` here, the same way the Assessment world does.
DEPENDENCY_WORLDS: tuple[DependencyWorld, ...] = (
    DependencyWorld("root", ROOT_WORLD, maintenance_required=True),
    DependencyWorld("device_agents", DEVICE_AGENT_WORLD, maintenance_required=True),
    DependencyWorld("assessment", ASSESSMENT_WORLD, maintenance_required=False),
)
#: The files whose change is a verdict. `DEPENDENCY_CONTRACT_FILES` stays the
#: complete tracked set: the catalog reads it as triggers (R3, unchanged).
MAINTENANCE_CONTRACT_FILES: frozenset[str] = frozenset(
    path for world in DEPENDENCY_WORLDS if world.maintenance_required for path in world.files
)

# Keep Python world membership unchanged. These rules describe provisioning,
# not a Cargo execution world or consumer-impact boundary.
RUST_MAINTENANCE_FILES: tuple[str, ...] = (
    "tools/rust/tool-pins.toml", "tools/Invoke-RustProvision.ps1",
)
RUST_MAINTENANCE_PREFIXES: tuple[str, ...] = ("tools/rust/seed/",)
RUST_MAINTENANCE_FILENAMES: tuple[str, ...] = ("rust-toolchain.toml",)
RUST_MAINTENANCE_TRIGGERS: tuple[str, ...] = (
    *RUST_MAINTENANCE_FILES,
    *(prefix + "**" for prefix in RUST_MAINTENANCE_PREFIXES),
    *("**/" + name for name in RUST_MAINTENANCE_FILENAMES),
)

DEFAULT_BASE_REF = "master"

# A runner takes git arguments (without the leading "git") and returns stdout.
GitRunner = Callable[[Sequence[str]], str]


class GitError(RuntimeError):
    """A git invocation failed; the caller decides whether that is fatal."""


@dataclass(frozen=True)
class DepSurfaceResult:
    verdict: str
    files: tuple[str, ...] = field(default=())
    ref_range: str = ""
    #: Tracked contract files of worlds that do not require Maintenance.
    exempt: tuple[str, ...] = field(default=())

    @property
    def is_clean(self) -> bool:
        return self.verdict == CLEAN

    def render(self) -> str:
        head = f"{self.verdict} ({self.ref_range})" if self.ref_range else self.verdict
        if self.files:
            lines = [head, *(f"  - {f}" for f in self.files)]
        elif self.exempt:
            lines = [head, "  no Maintenance-requiring dependency-contract file touched"]
        else:
            lines = [head, "  no dependency-contract file touched"]
        if self.exempt:
            lines.append("  touched, world does not require Maintenance:")
            lines.extend(f"  ~ {f}" for f in self.exempt)
        return "\n".join(lines)


def make_git_runner(repo_root: Path) -> GitRunner:
    """Read-only git runner rooted at ``repo_root``.

    ``-C`` rather than cwd juggling, and no command here writes: the caller
    cannot accidentally mutate a repository through this seam.
    """
    root = str(Path(repo_root).resolve())

    def _run(args: Sequence[str]) -> str:
        proc = subprocess.run(
            ["git", "-C", root, *args],
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            raise GitError(
                f"git {' '.join(args)} failed (exit {proc.returncode}): "
                f"{proc.stderr.strip()}"
            )
        return proc.stdout

    return _run


def merge_base(runner: GitRunner, base_ref: str = DEFAULT_BASE_REF, head: str = "HEAD") -> str:
    """Merge base of ``base_ref`` and ``head`` — the branch's true fork point."""
    return runner(["merge-base", base_ref, head]).strip()


def default_ref_range(runner: GitRunner, base_ref: str = DEFAULT_BASE_REF) -> str:
    """``<merge-base>..HEAD`` — everything this branch added, nothing master did."""
    return f"{merge_base(runner, base_ref)}..HEAD"


def changed_files(runner: GitRunner, ref_range: str) -> tuple[str, ...]:
    """Repo-relative paths changed in ``ref_range`` (rename-aware via --name-only)."""
    out = runner(["diff", "--name-only", ref_range])
    return tuple(line.strip() for line in out.splitlines() if line.strip())


def classify(paths: Sequence[str]) -> tuple[str, tuple[str, ...]]:
    """Verdict + the Maintenance-requiring contract subset of ``paths`` (input order kept)."""
    hits = tuple(
        p for p in paths
        if p in MAINTENANCE_CONTRACT_FILES
        or p in RUST_MAINTENANCE_FILES
        or p.startswith(RUST_MAINTENANCE_PREFIXES)
        or p.rsplit("/", 1)[-1] in RUST_MAINTENANCE_FILENAMES
    )
    return (UNDECLARED if hits else CLEAN), hits


def exempt_contract_files(paths: Sequence[str]) -> tuple[str, ...]:
    """Tracked contract files in ``paths`` whose world does not require Maintenance."""
    return tuple(
        p for p in paths if p in DEPENDENCY_CONTRACT_FILES and p not in MAINTENANCE_CONTRACT_FILES
    )


def scan(
    runner: GitRunner,
    ref_range: str | None = None,
    base_ref: str = DEFAULT_BASE_REF,
) -> DepSurfaceResult:
    """Scan ``ref_range`` (default: merge-base with ``base_ref`` → HEAD)."""
    resolved = ref_range or default_ref_range(runner, base_ref)
    paths = changed_files(runner, resolved)
    verdict, hits = classify(paths)
    return DepSurfaceResult(
        verdict=verdict, files=hits, ref_range=resolved, exempt=exempt_contract_files(paths)
    )


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m os_devinfra.devtools.dep_surface",
        description="Report whether a ref range touches a tracked dependency contract.",
    )
    parser.add_argument("--repo-root", default=".", help="Repository to inspect (default: cwd).")
    parser.add_argument("--base-ref", default=DEFAULT_BASE_REF, help="Fork-point ref.")
    parser.add_argument("--ref-range", default=None, help="Explicit range; overrides --base-ref.")
    args = parser.parse_args(argv)

    try:
        result = scan(make_git_runner(Path(args.repo_root)), args.ref_range, args.base_ref)
    except GitError as e:
        print(f"GIT_ERROR: {e}")
        return 2
    print(result.render())
    return 0 if result.is_clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
