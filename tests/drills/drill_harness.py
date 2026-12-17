"""Disposable git universes for lane-lifecycle drills.

Containment is structural, not policed: every path this module *writes* is derived
from the ``tmp_path`` handed to :class:`DrillRepo`, no builder changes the process
cwd or environment, and every git call runs with ``-C`` plus a sanitized env whose
global/system config is redirected into that same ``tmp_path``. The live lane root
is therefore unwritable from here by construction, which is what satisfies the
``_external_output`` semantics the T3 path enforces elsewhere.

:meth:`DrillRepo.mirror_lane_root` is the one builder that *reads* the live lane
root -- it has to, because a drill that drives ``dev-lanes.ps1`` needs a repo that
is a genuine lane root. It copies out only; nothing is ever written back.
"""

from __future__ import annotations

from tests.process_support import TOOL_ROOT, product_pythonpath, seed_product, hook_source, copy_product_hook, install_fixture_interpreters
from tests.process_support import install_tool_export, fixture_binding, catalog_for_fixture, copy_fixture_universe, fixture_git_env

import json
import os
import re
import shutil
import socket
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import pytest

try:
    import psutil
except ImportError:  # harness stays importable if the project ever drops its psutil dependency
    psutil = None

DEFAULT_BRANCH = "master"
CONTROL_STATE_FILENAME = "gepetto-run-state.json"
CONTROL_STATE_ARCHIVE_DIRNAME = "gepetto-run-archive"
LEGACY_LOCK_FILENAME = "gepetto-integration.lock"
CONTROL_STATE_SCHEMA_VERSION = 1

# Every operation carries the same authority block; kind-specific data stays separate.
CONTROL_STATE_COMMON_KEYS = (
    "schema_version", "run_id", "operation_kind", "phase", "owner",
    "state_hashes", "timestamps", "devinfra",
)

# Fixed clock so a rebuilt fixture yields the same SHAs: a drill that pins a SHA
# must not go red because it ran a second later. 2026-01-01T00:00:00Z, +60s/commit.
_BASE_EPOCH = 1767225600
_CLOCK_STEP = 60

_AUTHOR_NAME = "Gepetto Drill"
_AUTHOR_EMAIL = "drill@example.invalid"

LANE_ROOT = Path(__file__).resolve().parents[2]

# The controller under drill. Named once so every drill module shares the path.
CONTROLLER = LANE_ROOT / "tools" / "dev-lanes.ps1"

# What dev-lanes.ps1 actually reaches for inside the repo it is pointed at: the
# devtools it shells out to, and the quality package those import transitively.
# External tool import-closure manifest; no entry is copied into a product candidate.
# The T3 payload convention dev-lanes.ps1 derives receipt and bundle paths from
# (D3). Named here because a drill has to find the same files the controller
# writes without being told where they are -- which is the property under test.
RECEIPT_NAME_PREFIX = "receipt-"
BUNDLE_NAME = "evidence-bundle.json"

# A collectible, always-passing test planted inside the mirror so the Full-pytest
# provider has something to execute. The mirror carries the modules dev-lanes
# shells out to, not the suite that tests them, so without this the provider runs
# `pytest os_organism` over a tree with no tests and exits 5 -- a FAIL about the
# fixture, not about the orchestration the drill is measuring.
PROVIDER_STUB_PATH = "os_organism/M2/tests/test_provider_stub.py"
PROVIDER_STUB_SOURCE = (
    "# Fixture-controlled provider evidence for the temp-repo T3 drills.\n"
    "\n"
    "\n"
    "def test_provider_stub_executes() -> None:\n"
    "    assert True\n"
)

HOOK_NAMES: tuple[str, ...] = ("prepare-commit-msg", "pre-push")
HOOKS_PATH = ".githooks"
MASTER_GUARD_AUDIT_LOG = "gepetto-master-guard.audit.log"

# A lane root is expected to contain these; pytest selectors resolve against them.
_SCOPE_PLACEHOLDERS: tuple[str, ...] = (
    "os_organism/config/tests",
    "os_organism/EC",
    "os_organism/M2",
    "os_organism/persistence/tests",
    "os_organism/MK",
    "os_organism/tests",
    "os_organism/Epoptis/dependency_reporting/tests",
)


git_path = shutil.which("git")
requires_git = pytest.mark.skipif(git_path is None, reason="git not available")


class DrillError(RuntimeError):
    """A fixture could not construct the state it promised."""


class Upstream(StrEnum):
    """Which remote-tracking ref a lane branch is wired to."""

    OWN = "own"          # origin/<branch> -- the correct wiring
    MASTER = "master"    # origin/master   -- the sec.2.2 misconfiguration
    NONE = "none"        # no upstream at all


@dataclass(frozen=True, slots=True)
class OwnerIdentity:
    """Control-state owner triple (concept sec.3): PID + host + process start."""

    pid: int
    host: str
    process_start_time: str

    def to_dict(self) -> dict[str, object]:
        return {
            "pid": self.pid,
            "host": self.host,
            "process_start_time": self.process_start_time,
        }


@dataclass(frozen=True, slots=True)
class RepoFacts:
    """Everything a caller needs about a built temp repo -- never re-derived by convention."""

    root: Path
    origin: Path
    common_dir: Path
    default_branch: str
    master_tip: str
    origin_master_tip: str
    seed_commits: tuple[str, ...]
    checked_out: str


@dataclass(frozen=True, slots=True)
class BranchFacts:
    """A lane branch and its exact relationship to the refs the guards read."""

    name: str
    tip: str
    base: str
    upstream: str | None
    upstream_tip: str | None
    origin_tip: str | None
    ahead: int
    behind: int
    origin_master_tip: str
    contains_origin_master: bool


@dataclass(frozen=True, slots=True)
class RemoteAdvance:
    """A remote ref moved out of band -- the race constructor's receipt."""

    ref: str
    previous_tip: str
    new_tip: str
    added: tuple[str, ...]
    fetched: bool
    local_tracking_tip: str | None


@dataclass(frozen=True, slots=True)
class DrillState:
    """A named scenario: the repo, the branch under test, and the mutation that made it."""

    repo: RepoFacts
    branch: BranchFacts
    advance: RemoteAdvance | None = None


@dataclass(frozen=True, slots=True)
class ControlStateFacts:
    """The control-state JSON as written, plus where it landed."""

    path: Path
    run_id: str
    operation_kind: str
    phase: str
    owner: OwnerIdentity
    payload: dict[str, object] = field(compare=False)


@dataclass(frozen=True, slots=True)
class LaneRootFacts:
    """What a mirrored temp repo now is: a real lane root dev-lanes.ps1 can drive."""

    root: Path
    hooks_path: Path
    canonical_python: Path
    audit_log: Path
    tip: str


def resolve_pwsh() -> Path | None:
    """The one supported interpreter, or None when it is not installed.

    PowerShell 7 is the only shell the drills run under (PL SYSTEM DECISION
    2026-08-24, BL-133 AP-4.7); Windows PowerShell 5.1 was a second tested
    platform until then. Resolved by name and never scanned, so a future preview
    install cannot quietly become a mandatory drill platform.
    """
    resolved = shutil.which("pwsh")
    return Path(resolved).resolve() if resolved else None


PWSH = resolve_pwsh()
requires_powershell = pytest.mark.skipif(
    PWSH is None, reason="PowerShell 7 (pwsh) not available"
)


def _pwsh() -> Path:
    if PWSH is None:
        raise DrillError("PowerShell 7 (pwsh) not available")
    return PWSH


def _process_start_time(pid: int) -> str:
    """The stamp format the controller itself writes (ISO-8601 UTC, ms).

    Both sides of the D6 owner check have to be comparable, and the controller is
    the one that has to write it from .NET -- so the harness follows its format
    rather than psutil's epoch float, which the controller could only read as
    "unparseable" and therefore as "cannot prove".
    """
    if psutil is None:
        return "unavailable"
    try:
        started = datetime.fromtimestamp(psutil.Process(pid).create_time(), UTC)
    except (psutil.Error, OSError):
        return "unavailable"
    return started.strftime("%Y-%m-%dT%H:%M:%S.") + f"{started.microsecond // 1000:03d}Z"


def current_owner() -> OwnerIdentity:
    """The owner triple this process would write into a control state."""
    return OwnerIdentity(os.getpid(), socket.gethostname(), _process_start_time(os.getpid()))


def foreign_owner(
    *,
    pid: int | None = None,
    host: str | None = None,
    process_start_time: str | None = None,
) -> OwnerIdentity:
    """An owner triple differing from this process in all three fields.

    Whether the PID is *live* is a separate axis (the lock false-positive drill);
    pass ``pid`` explicitly when that distinction is what a drill tests.
    """
    mine = current_owner()
    return OwnerIdentity(
        mine.pid + 1 if pid is None else pid,
        f"not-{mine.host}" if host is None else host,
        "2020-01-01T00:00:00.000Z" if process_start_time is None else process_start_time,
    )


def _iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat().replace("+00:00", "Z")


class DrillRepo:
    """One disposable git universe: a bare ``origin``, a working clone, and the
    scenario constructors the lifecycle drills need.

    The instance is the live handle -- tips are properties read from git, never a
    stale copy -- while :meth:`facts` and every builder return frozen snapshots.
    """

    def __init__(self, tmp_path: Path, *, name: str = "work") -> None:
        self.base = Path(tmp_path).resolve()
        self.name = name
        self.root = self.base / name
        self.origin = self.base / f"{name}-origin.git"
        self._side = self.base / f"{name}-side"
        self._config_home = self.base / f"{name}-gitconfig"
        self._clock = 0
        self._env = self._build_env()
        self._env["PYTHONPATH"] = product_pythonpath(self.root)

    # --- environment -----------------------------------------------------

    def _build_env(self) -> dict[str, str]:
        """A git environment that cannot reach the operator's config or a caller's
        ambient GIT_* state -- both are real Windows non-determinism sources (a
        global ``core.autocrlf`` or ``core.hooksPath`` would otherwise leak in).
        """
        env = fixture_git_env(self._config_home, environ={
            key: value for key, value in os.environ.items()
            if not key.upper().startswith(("GEPETTO_", "OS_DEVINFRA_", "OS_ORGANISM_"))
        })
        env.update({
            "GIT_AUTHOR_NAME": _AUTHOR_NAME,
            "GIT_AUTHOR_EMAIL": _AUTHOR_EMAIL,
            "GIT_COMMITTER_NAME": _AUTHOR_NAME,
            "GIT_COMMITTER_EMAIL": _AUTHOR_EMAIL,
        })
        return env

    @property
    def env(self) -> dict[str, str]:
        """Copy of the sanitized git environment, for drills that shell out themselves."""
        return dict(self._env)

    def _next_stamp(self) -> str:
        stamp = f"{_BASE_EPOCH + self._clock} +0000"
        self._clock += _CLOCK_STEP
        return stamp

    # --- git primitives --------------------------------------------------

    def git(
        self,
        cwd: Path,
        *args: str,
        check: bool = True,
        env_extra: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run git with ``-C``; never chdir, never inherit ambient GIT_* state."""
        if git_path is None:
            raise DrillError("git is not available")
        env = self._env if env_extra is None else {**self._env, **env_extra}
        completed = subprocess.run(
            [git_path, "-C", str(cwd), *args],
            capture_output=True, text=True, env=env, check=False,
        )
        if check and completed.returncode != 0:
            raise DrillError(
                f"git {' '.join(args)} failed in {cwd} ({completed.returncode}): "
                f"{completed.stdout}{completed.stderr}".strip()
            )
        return completed

    def out(self, cwd: Path, *args: str) -> str:
        return self.git(cwd, *args).stdout.strip()

    def _configure(self, repo: Path) -> None:
        """Per-repo only -- a drill must never mutate the operator's global config."""
        for key, value in (
            ("user.name", _AUTHOR_NAME),
            ("user.email", _AUTHOR_EMAIL),
            ("init.defaultBranch", DEFAULT_BRANCH),
            ("commit.gpgsign", "false"),
            ("core.autocrlf", "false"),
            ("gepetto.devinfraRoot", str(TOOL_ROOT)),
        ):
            self.git(repo, "config", "--local", key, value)

    # --- live accessors --------------------------------------------------

    def sha(self, rev: str, *, repo: Path | None = None) -> str:
        return self.out(self.root if repo is None else repo, "rev-parse", "--verify", rev)

    def maybe_sha(self, rev: str, *, repo: Path | None = None) -> str | None:
        result = self.git(
            self.root if repo is None else repo,
            "rev-parse", "--verify", "--quiet", rev, check=False,
        )
        return result.stdout.strip() or None

    @property
    def common_dir(self) -> Path:
        raw = Path(self.out(self.root, "rev-parse", "--git-common-dir"))
        return raw if raw.is_absolute() else (self.root / raw).resolve()

    @property
    def checked_out(self) -> str:
        return self.out(self.root, "rev-parse", "--abbrev-ref", "HEAD")

    def origin_tip(self, ref: str = DEFAULT_BRANCH) -> str | None:
        """Truth from the bare repo -- independent of whether the clone has fetched."""
        return self.maybe_sha(f"refs/heads/{ref}", repo=self.origin)

    def tracking_tip(self, ref: str = DEFAULT_BRANCH) -> str | None:
        """What the clone currently believes about ``origin/<ref>``."""
        return self.maybe_sha(f"refs/remotes/origin/{ref}")

    def upstream_of(self, branch: str) -> str | None:
        result = self.git(
            self.root,
            "rev-parse", "--abbrev-ref", "--symbolic-full-name", f"{branch}@{{upstream}}",
            check=False,
        )
        return result.stdout.strip() or None

    def ahead_behind(self, branch: str, other: str) -> tuple[int, int]:
        raw = self.out(self.root, "rev-list", "--left-right", "--count", f"{branch}...{other}")
        left, _, right = raw.partition("\t")
        return int(left), int(right)

    def is_ancestor(self, ancestor: str, descendant: str) -> bool:
        result = self.git(
            self.root, "merge-base", "--is-ancestor", ancestor, descendant, check=False
        )
        return result.returncode == 0

    def exists_local(self, branch: str) -> bool:
        return self.maybe_sha(f"refs/heads/{branch}") is not None

    def exists_origin(self, branch: str) -> bool:
        return self.origin_tip(branch) is not None

    def fetch(self) -> None:
        self.git(self.root, "fetch", "origin", "--prune")

    def switch(self, ref: str) -> None:
        self.git(self.root, "switch", ref)

    # --- builders --------------------------------------------------------

    def build(self, *, commits: int = 3) -> RepoFacts:
        """(a) Fresh repo with a bare ``origin`` and a seeded, pushed ``master``."""
        if commits < 1:
            raise DrillError("a seeded master needs at least one commit")
        self.base.mkdir(parents=True, exist_ok=True)
        self.git(self.base, "init", "--bare", "-b", DEFAULT_BRANCH, str(self.origin))
        self._configure(self.origin)
        self.git(self.base, "clone", str(self.origin), str(self.root))
        self._configure(self.root)
        # A clone of an empty repo takes its branch name from config, not from the
        # remote; pin it so no local default can rename master out from under a drill.
        self.git(self.root, "symbolic-ref", "HEAD", f"refs/heads/{DEFAULT_BRANCH}")
        # Later APs run python inside these repos; without this the bytecode cache
        # shows up as an uncommitted change and every cleanliness guard trips.
        self.write(".gitignore", "__pycache__/\n*.pyc\n.venv/\n")
        seeded: list[str] = []
        for index in range(commits):
            self.write(f"seed-{index}.txt", f"seed {index}\n")
            seeded.append(self.commit(f"seed {index}"))
        self.git(self.root, "push", "-u", "origin", DEFAULT_BRANCH)
        return self.facts(seed_commits=tuple(seeded))

    def facts(self, *, seed_commits: tuple[str, ...] = ()) -> RepoFacts:
        return RepoFacts(
            root=self.root,
            origin=self.origin,
            common_dir=self.common_dir,
            default_branch=DEFAULT_BRANCH,
            master_tip=self.sha(DEFAULT_BRANCH),
            origin_master_tip=self.origin_tip(DEFAULT_BRANCH) or "",
            seed_commits=seed_commits,
            checked_out=self.checked_out,
        )

    def lane_branch(
        self,
        name: str,
        *,
        upstream: Upstream = Upstream.OWN,
        commits: int = 1,
        push: bool = True,
    ) -> BranchFacts:
        """(b)/(c) A lane branch cut from ``origin/master`` with the chosen upstream.

        ``Upstream.MASTER`` reproduces the sec.2.2 misconfiguration the way it happens
        by hand -- ``switch -c <name> origin/master`` auto-tracks its start point --
        but sets it explicitly, so no local ``branch.autoSetupMerge`` can change what
        the fixture means.
        """
        base = self.sha(f"refs/remotes/origin/{DEFAULT_BRANCH}")
        self.git(self.root, "switch", "-c", name, "--no-track", base)
        for index in range(commits):
            self.write(f"{name.replace('/', '-')}-{index}.txt", f"lane work {index}\n")
            self.commit(f"lane commit {index} on {name}")
        if push:
            self.git(self.root, "push", "origin", name)
        if upstream is Upstream.OWN:
            if not push:
                raise DrillError("Upstream.OWN requires the branch to be pushed")
            self.git(self.root, "branch", f"--set-upstream-to=origin/{name}", name)
        elif upstream is Upstream.MASTER:
            self.git(self.root, "branch", f"--set-upstream-to=origin/{DEFAULT_BRANCH}", name)
        else:
            self.git(self.root, "branch", "--unset-upstream", name, check=False)
        return self.branch_facts(name, base=base)

    def branch_facts(self, name: str, *, base: str | None = None) -> BranchFacts:
        upstream = self.upstream_of(name)
        ahead, behind = self.ahead_behind(name, upstream) if upstream else (0, 0)
        return BranchFacts(
            name=name,
            tip=self.sha(name),
            base=base if base is not None else self.out(
                self.root, "merge-base", name, f"refs/remotes/origin/{DEFAULT_BRANCH}"
            ),
            upstream=upstream,
            upstream_tip=self.maybe_sha(upstream) if upstream else None,
            origin_tip=self.origin_tip(name),
            ahead=ahead,
            behind=behind,
            origin_master_tip=self.origin_tip(DEFAULT_BRANCH) or "",
            contains_origin_master=self.is_ancestor(
                f"refs/remotes/origin/{DEFAULT_BRANCH}", name
            ),
        )

    def advance_origin(self, ref: str, *, commits: int = 1, fetch: bool = True) -> RemoteAdvance:
        """(f) Move a remote ref out of band, after the clone already exists.

        With ``fetch=False`` the clone's remote-tracking ref deliberately stays
        behind: that gap between two fixture-controlled points is the remote-tip race.
        """
        if commits < 1:
            raise DrillError("advancing a remote ref needs at least one commit")
        previous = self.origin_tip(ref)
        if previous is None:
            raise DrillError(f"origin has no branch {ref!r} to advance")
        side = self._ensure_side()
        self.git(side, "switch", "-C", ref, "--no-track", f"refs/remotes/origin/{ref}")
        added: list[str] = []
        for index in range(commits):
            target = side / f"out-of-band-{ref.replace('/', '-')}-{previous[:7]}-{index}.txt"
            target.write_text(f"out of band {index}\n", encoding="utf-8")
            self.git(side, "add", "-A")
            stamp = self._next_stamp()
            self.git(
                side, "commit", "-m", f"out-of-band {index} on {ref}",
                env_extra={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
            )
            added.append(self.out(side, "rev-parse", "HEAD"))
        self.git(side, "push", "origin", ref)
        if fetch:
            self.fetch()
        return RemoteAdvance(
            ref=ref,
            previous_tip=previous,
            new_tip=self.origin_tip(ref) or "",
            added=tuple(added),
            fetched=fetch,
            local_tracking_tip=self.tracking_tip(ref),
        )

    def merge_into_origin_master(self, branch: str, *, fetch: bool = True) -> str:
        """Land ``branch``'s work on ``origin/master``, the way integration does.

        Done through the side clone, for two reasons: the merge must be out of
        band (the drill repo's HEAD and index stay untouched), and the drill
        repo's own ``pre-push`` hook refuses a master push without an integration
        lock -- correctly, since that is the guard under test elsewhere.

        Produces the retirement-pending shape of master.md 2.10.5: a lane branch
        whose commits are all contained in ``origin/master``.
        """
        side = self._ensure_side()
        self.git(side, "switch", "-C", DEFAULT_BRANCH, "--no-track",
                 f"refs/remotes/origin/{DEFAULT_BRANCH}")
        stamp = self._next_stamp()
        self.git(
            side, "merge", "--no-ff", "-m", f"integrate {branch}",
            f"refs/remotes/origin/{branch}",
            env_extra={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
        )
        self.git(side, "push", "origin", DEFAULT_BRANCH)
        if fetch:
            self.fetch()
        return self.out(side, "rev-parse", "HEAD")

    def scenario_behind_own_upstream(
        self, name: str = "lane/behind", *, commits: int = 2
    ) -> DrillState:
        """(d) Target behind its own upstream: 0 ahead / N behind ``origin/<name>``."""
        self.lane_branch(name)
        advance = self.advance_origin(name, commits=commits)
        return DrillState(self.facts(), self.branch_facts(name), advance)

    def scenario_stale_target(self, name: str = "lane/stale", *, commits: int = 2) -> DrillState:
        """(e) Target missing the latest ``origin/master`` -- the sec.2.1 ancestry gap."""
        self.lane_branch(name)
        advance = self.advance_origin(DEFAULT_BRANCH, commits=commits)
        return DrillState(self.facts(), self.branch_facts(name), advance)

    # --- lane root -------------------------------------------------------

    def mirror_lane_root(
        self,
        *,
        source: Path = LANE_ROOT,
        hooks: bool = True,
        canonical_python: bool = True,
        provider_stub: bool = False,
        orchestration_catalog: bool = False,
        message: str = "mirror lane root",
    ) -> LaneRootFacts:
        """Turn the temp repo into a lane root ``dev-lanes.ps1`` can be pointed at.

        Reads the live lane root and writes only into ``tmp_path``. The mirror is
        deliberately partial -- just the modules the tool shells out to plus the
        hooks -- so a drill stays fast and a drift in some unrelated package cannot
        change a drill verdict.
        """
        source = Path(source).resolve()
        seed_product(self.root)
        # The mirrored tree is not an installable project; dev-lanes only needs a
        # file here so the repo looks like a lane root rather than a bare package.
        self.write("pyproject.toml", '[project]\nname = "drill-lane-root"\nversion = "0"\n')
        for relative in _SCOPE_PLACEHOLDERS:
            (self.root / relative).mkdir(parents=True, exist_ok=True)
            (self.root / relative / ".gitkeep").write_text("", encoding="utf-8")
        # Opt-in, and planted before the mirror commit rather than after: the
        # master guard refuses a direct commit on master, and a drill that worked
        # around its own repository's guards would be drilling nothing.
        # BL-182: every catalog is built from the candidate's inventory, which
        # collects each world and needs the C1 carriers, so every drill repo
        # declares its worlds; a repo without the full stub set still carries the
        # six tagged carriers and one Assessment-world test.
        from os_devinfra.quality.worlds import WORLD_ROOTS
        for world in (self.root, *(self.root / rel for rel in WORLD_ROOTS.values())):
            world.mkdir(parents=True, exist_ok=True)
            if world != self.root:
                (world / 'pyproject.toml').write_text('[project]\nname="drill-world"\n', encoding='utf-8')
            (world / 'uv.lock').write_text(f'[[package]]\nname="pytest"\nversion="{pytest.__version__}"\n', encoding='utf-8')
        if not provider_stub:
            from os_devinfra.quality.member_coverage import plant_cohort_carriers
            plant_cohort_carriers(self.root)
            self.write(next(iter(WORLD_ROOTS.values())) + "/tests/test_drill_world.py",
                       "# Disposable drill world node. Not product evidence.\ndef test_drill_world() -> None:\n    assert True\n")
        if provider_stub:
            self.write(PROVIDER_STUB_PATH, PROVIDER_STUB_SOURCE)
            from os_devinfra.quality.member_coverage import plant_member_stubs
            if orchestration_catalog:
                from tests.orchestration_catalog import plant_oracles
                plant_oracles(self.root)
                # The fixture catalog owns no node of the stub; the T3 ownership
                # census accepts it only as declared inventory debt, as the
                # product declares its own unowned nodes.
                from os_devinfra.quality.catalog_devinfra import OWNERSHIP_INVENTORY
                self.write(OWNERSHIP_INVENTORY, json.dumps({
                    "schema": "gepetto-ownership-inventory-v1",
                    "counts": {"exempt": 0, "unregistered": 1, "total": 1},
                    "exempt": {},
                    "unregistered": {"os_organism/M2/": [PROVIDER_STUB_PATH + "::test_provider_stub_executes"]},
                }) + "\n")
            else:
                plant_member_stubs(self.root)

        hooks_dir = self.root / HOOKS_PATH
        if hooks:
            hooks_dir.mkdir(parents=True, exist_ok=True)
            attributes = hook_source(".gitattributes")
            if attributes.is_file():
                shutil.copy2(attributes, hooks_dir / ".gitattributes")
            for name in HOOK_NAMES:
                origin = hook_source(name)
                if not origin.is_file():
                    raise DrillError(f"lane root {source} has no {HOOKS_PATH}/{name}")
                target = hooks_dir / name
                copy_product_hook(name, target)
                target.chmod(0o755)

        python_path = self.root / ".venv" / "Scripts" / "python.exe"
        if canonical_python:
            install_fixture_interpreters(self.root)
            install_tool_export(self.root)
            if orchestration_catalog:
                from tests.process_support import install_orchestration_export
                install_orchestration_export(self.root)

        self.git(self.root, "add", "-A")
        if hooks:
            for name in HOOK_NAMES:
                # The activation check reads the *staged* mode, not the filesystem
                # bit, and Windows checkouts do not carry one.
                self.git(self.root, "update-index", "--chmod=+x", f"{HOOKS_PATH}/{name}")
        tip = self.commit(message)
        self.git(self.root, "push", "origin", self.checked_out)
        if hooks:
            self.git(self.root, "config", "--local", "core.hooksPath", HOOKS_PATH)
        return LaneRootFacts(
            root=self.root,
            hooks_path=hooks_dir,
            canonical_python=python_path,
            audit_log=self.common_dir / MASTER_GUARD_AUDIT_LOG,
            tip=tip,
        )

    def add_worktree(self, name: str, branch: str) -> Path:
        """Link a second worktree on ``branch``. ``branch`` must not already be
        checked out in this repo -- git refuses a double occupancy."""
        path = self.base / name
        self.git(self.root, "worktree", "add", str(path), branch)
        return path

    def is_detached(self, *, repo: Path | None = None) -> bool:
        cwd = self.root if repo is None else repo
        result = self.git(cwd, "symbolic-ref", "-q", "HEAD", check=False)
        return result.returncode != 0

    def _dev_lanes_invocation(
        self,
        command: str,
        *extra: str,
        env_extra: dict[str, str] | None = None,
        tool: Path = CONTROLLER,
        repo_root: Path | None = None,
    ) -> tuple[list[str], dict[str, str]]:
        """The exact argv and environment a controller drill runs with.

        Split out so the text and the bytes reader below are provably the same
        run: a byte-identity drill that built its own command line would be
        comparing two different invocations and calling the difference a defect.
        """
        chosen = _pwsh()
        env = {**self._env, "PYTHONPATH": product_pythonpath(self.root)}
        env.pop("OS_DEVINFRA_HOOK_SELFTEST", None)
        if env_extra:
            env.update(env_extra)
        root = self.root if repo_root is None else repo_root
        argv = [
            str(chosen), "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-File", str(tool),
            command, "-RepoRoot", str(root), *([] if "-CanonicalPython" in extra else ["-CanonicalPython", str(self.root / ".venv/Scripts/python.exe")]), *extra,
        ]
        return argv, env

    def run_dev_lanes(
        self,
        command: str,
        *extra: str,
        env_extra: dict[str, str] | None = None,
        tool: Path = CONTROLLER,
        repo_root: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Drive the live ``dev-lanes.ps1`` against this temp repo.

        The tool is read from the lane root but every path it is given points into
        ``tmp_path``, and ``PYTHONPATH`` is pinned to the temp repo so the mirrored
        modules -- not the lane root's -- are the ones under test.
        """
        argv, env = self._dev_lanes_invocation(
            command, *extra, env_extra=env_extra, tool=tool, repo_root=repo_root,
        )
        return subprocess.run(
            argv, capture_output=True, text=True, cwd=str(self.root), env=env,
            check=False,
        )

    def run_dev_lanes_bytes(
        self,
        command: str,
        *extra: str,
        env_extra: dict[str, str] | None = None,
        tool: Path = CONTROLLER,
        repo_root: Path | None = None,
    ) -> subprocess.CompletedProcess[bytes]:
        """The same run as :meth:`run_dev_lanes`, captured as raw bytes.

        Text mode is the wrong instrument for a byte question: it decodes, and it
        collapses CRLF to LF, so an escape sequence smuggled into the result block
        could survive the assertion that says there is none.
        """
        argv, env = self._dev_lanes_invocation(
            command, *extra, env_extra=env_extra, tool=tool, repo_root=repo_root,
        )
        return subprocess.run(
            argv, capture_output=True, cwd=str(self.root), env=env, check=False,
        )

    def snapshot_refs(self, *, repo: Path | None = None) -> dict[str, str]:
        """Every ref plus HEAD, porcelain and in-progress Git -- the mutation-freeness oracle."""
        cwd = self.root if repo is None else repo
        listed = self.out(cwd, "for-each-ref", "--format=%(refname) %(objectname)")
        snapshot = {
            line.split(" ", 1)[0]: line.split(" ", 1)[1]
            for line in listed.splitlines() if " " in line
        }
        snapshot["HEAD"] = self.sha("HEAD", repo=cwd)
        abbrev = self.git(cwd, "rev-parse", "--abbrev-ref", "HEAD", check=False)
        snapshot["@checked-out"] = abbrev.stdout.strip() if abbrev.returncode == 0 else ""
        snapshot["@status"] = self.out(cwd, "status", "--porcelain")
        git_dir = Path(self.out(cwd, "rev-parse", "--absolute-git-dir"))
        for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG"):
            path = git_dir / name
            snapshot[f"@{name}"] = (
                path.read_text(encoding="utf-8") if path.is_file() else ""
            )
        for name in ("rebase-merge", "rebase-apply"):
            snapshot[f"@{name}"] = "yes" if (git_dir / name).is_dir() else ""
        return snapshot

    def fetch_record(self) -> str:
        """FETCH_HEAD's content and mtime -- proof of whether a fetch ran.

        Deliberately NOT part of ``snapshot_refs``: a fetch is a *permitted*
        mutation for the commands that declare it (``prepare`` fetches before it
        does anything else), so folding this into the general oracle would make
        those drills fail for doing exactly what they are allowed to do. A
        command that claims to be read-only is held to this one separately.
        """
        fetch_head = self.common_dir / "FETCH_HEAD"
        if not fetch_head.is_file():
            return "(absent)"
        stat = fetch_head.stat()
        return f"{stat.st_mtime_ns}:{fetch_head.read_text(encoding='utf-8')}"

    # --- worktree helpers ------------------------------------------------

    def write(self, relative: str, text: str) -> Path:
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return target

    def commit(self, message: str) -> str:
        self.git(self.root, "add", "-A")
        stamp = self._next_stamp()
        self.git(
            self.root, "commit", "-m", message,
            env_extra={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
        )
        return self.out(self.root, "rev-parse", "HEAD")

    def _ensure_side(self) -> Path:
        """A second clone is what makes a mutation *out of band*: the drill repo's
        index, HEAD and reflog stay untouched by it.
        """
        if not self._side.exists():
            self.git(self.base, "clone", str(self.origin), str(self._side))
            self._configure(self._side)
        else:
            self.git(self._side, "fetch", "origin", "--prune")
        return self._side

    # --- control state ---------------------------------------------------

    def control_state_path(self, *, filename: str = CONTROL_STATE_FILENAME) -> Path:
        return self.common_dir / filename

    def state_hashes(self, *, target: str | None = None) -> dict[str, str | None]:
        """The SHAs a run binds to (concept sec.3 state-hash binding)."""
        hashes: dict[str, str | None] = {
            "head": self.sha("HEAD"),
            "origin_master": self.tracking_tip(DEFAULT_BRANCH),
        }
        if target is not None:
            hashes["target_tip"] = self.maybe_sha(target)
        return hashes

    def write_control_state(
        self,
        *,
        run_id: str = "drill-run-0001",
        operation_kind: str = "drill",
        phase: str = "IDLE",
        owner: OwnerIdentity | None = None,
        state_hashes: dict[str, str | None] | None = None,
        timestamps: dict[str, str] | None = None,
        filename: str = CONTROL_STATE_FILENAME,
    ) -> ControlStateFacts:
        """(g) Write the common-block control state into the git common dir.

        ``operation_kind`` is free-form here -- the discriminated integrate state
        has its own builder below -- and the timestamps default to the fixed drill
        clock so a written state is byte-reproducible.
        """
        effective_owner = current_owner() if owner is None else owner
        payload: dict[str, object] = {
            "schema_version": CONTROL_STATE_SCHEMA_VERSION,
            "devinfra": fixture_binding(self.root),
            "run_id": run_id,
            "operation_kind": operation_kind,
            "phase": phase,
            "owner": effective_owner.to_dict(),
            "state_hashes": self.state_hashes() if state_hashes is None else dict(state_hashes),
            "timestamps": (
                {"created": _iso(_BASE_EPOCH)} if timestamps is None else dict(timestamps)
            ),
        }
        path = self.control_state_path(filename=filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return ControlStateFacts(
            path=path,
            run_id=run_id,
            operation_kind=operation_kind,
            phase=phase,
            owner=effective_owner,
            payload=payload,
        )

    def read_control_state(
        self, *, filename: str = CONTROL_STATE_FILENAME
    ) -> dict[str, object] | None:
        path = self.control_state_path(filename=filename)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def clear_control_state(self, *, filename: str = CONTROL_STATE_FILENAME) -> bool:
        path = self.control_state_path(filename=filename)
        if not path.is_file():
            return False
        path.unlink()
        return True

    # --- integrate-kind control state ------------------------------------

    def write_integrate_state(
        self,
        *,
        branch: str,
        return_branch: str,
        phase: str = "INTEGRATING",
        run_id: str = "run:" + "0" * 32,
        owner: OwnerIdentity | None = None,
        candidate: str | None = "0" * 64,
        plan: dict[str, object] | None = None,
        policy: str | None = "require_full_pytest",
        batches: tuple[dict[str, object], ...] = (),
        entry: str | None = "prepare",
        execution_owner: str | None = None,
        payload_root: str | None = None,
        bundle: str | None = None,
        hash_overrides: dict[str, object] | None = None,
        common_overrides: dict[str, object] | None = None,
    ) -> ControlStateFacts:
        """A complete, schema-valid ``integrate`` control state.

        The controller validates the whole common block before it will act, so a
        drill that hand-wrote a partial state would be exercising the validator
        instead of the case it means to build. Overrides exist to break exactly
        one field at a time on purpose.
        """
        effective_owner = current_owner() if owner is None else owner
        hashes: dict[str, object] = {
            "head": self.sha("HEAD"),
            "target_tip": self.maybe_sha(f"refs/heads/{branch}"),
            "return_tip": self.maybe_sha(f"refs/heads/{return_branch}"),
            "origin_master": self.tracking_tip(DEFAULT_BRANCH),
            "index_state": "CLEAN",
        }
        hashes.update(hash_overrides or {})
        payload: dict[str, object] = {
            "schema_version": CONTROL_STATE_SCHEMA_VERSION,
            "devinfra": fixture_binding(self.root),
            "run_id": run_id,
            "operation_kind": "integrate",
            "phase": phase,
            "owner": effective_owner.to_dict(),
            "state_hashes": hashes,
            "timestamps": {"created": _iso(_BASE_EPOCH), "updated": _iso(_BASE_EPOCH)},
            "integrate": {
                "lane": str(self.root),
                "branch": branch,
                "return_branch": return_branch,
                "candidate": candidate,
                "plan": plan,
                "policy": policy,
                "batches": list(batches),
                "entry": entry,
                "execution_owner": execution_owner,
                "payload_root": payload_root,
                "bundle": bundle,
            },
        }
        payload.update(common_overrides or {})
        path = self.control_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        return ControlStateFacts(
            path=path,
            run_id=run_id,
            operation_kind="integrate",
            phase=phase,
            owner=effective_owner,
            payload=payload,
        )

    # --- T3 payload convention -------------------------------------------

    def payload_root(self) -> Path:
        """The directory the run's plan, receipts and bundle share (D3)."""
        state = self.read_control_state()
        if state is None:
            raise DrillError("no active run to read a payload root from")
        payload = state["integrate"]
        recorded = payload.get("payload_root")
        if recorded:
            return Path(str(recorded))
        return Path(str(payload["plan"]["path"])).parent

    def receipt_path(self, batch_id: str) -> Path:
        """Where the controller puts -- and looks for -- one batch's receipt.

        Derived the way ``dev-lanes.ps1`` derives it, and deliberately NOT read back
        out of the control state: the property under test is that the two sides
        agree by convention, so a drill that asked the run where it had put the file
        would only be proving the run consistent with itself.
        """
        safe = "".join(
            character if character.isalnum() or character in "._-" else "-"
            for character in batch_id
        )
        return self.payload_root() / f"{RECEIPT_NAME_PREFIX}{safe}.json"

    def bundle_path(self) -> Path:
        return self.payload_root() / BUNDLE_NAME

    def plan_batches(self) -> tuple[dict[str, object], ...]:
        """The batch records the run locked, in plan order."""
        state = self.read_control_state()
        if state is None:
            raise DrillError("no active run to read batches from")
        return tuple(state["integrate"]["batches"])

    def elevated_receipt(
        self,
        *,
        batch_id: str,
        execution_owner: str,
        canonical_python: Path,
        returncode: int = 0,
    ) -> Path:
        """Stand in for the elevated shell in a process of its own that ends,
        as the real elevated `execute` is (BL-206 AP-A3, WO-206-A3b4): its
        claims name that process, and a claim whose producer still exists --
        this drill process -- refuses retry and cleanup."""
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        import tests.process_support as support

        # What this pytest process set up for the fixture, handed over: the
        # Product the in-process identity reads and whether the candidate's
        # catalog is the orchestration drill catalog.
        fixture = (support._FIXTURE_CURRENT_PRODUCT,
                   self.root.resolve() in support._ORCHESTRATION_PRODUCTS)
        with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
            return pool.submit(
                _elevated_receipt_in_child, self, fixture, batch_id=batch_id,
                execution_owner=execution_owner, canonical_python=Path(canonical_python),
                returncode=returncode,
            ).result(timeout=600)

    def _elevated_receipt_here(
        self,
        *,
        batch_id: str,
        execution_owner: str,
        canonical_python: Path,
        returncode: int = 0,
    ) -> Path:
        """Stand in for the elevated shell a drill process cannot open.

        A drill runs at standard privilege by construction -- the GLOBAL gate that
        executes it is itself a STANDARD batch -- and ``integration.py`` MEASURES
        the privilege of the process it is in rather than accepting a claim, which
        is precisely the guard that must never grow a test seam. So what is
        simulated here is the elevated *shell*, not the check: the production
        ``execute_integration_batch`` is called with an ELEVATED execution context
        and a fixture-controlled provider result, and the receipt it returns is a
        real one -- same contract, same digests, same attestations, and the same
        refusal from ``assemble`` if any of it is foreign to the plan.

        What it does not prove is that a genuinely elevated process produces it;
        that is proven by the AP's own gate, where the operator runs the printed
        handoff for real. The receipt is written at the run's conventional path and
        nothing else is touched -- the control state is deliberately left alone, so
        ``integrate continue`` has to find the file through the payload convention
        rather than through a status somebody set.
        """
        # Reaching into the CLI's own catalog/context builders on purpose: a
        # re-implementation here would drift, and the receipt has to bind to the
        # exact ExecutionContext the plan's batch requires or it is not evidence.
        from dataclasses import replace as _replace

        from os_devinfra.quality.contracts import EvidencePlan, PrivilegeLevel
        from os_devinfra.quality.identity import canonical_json
        from os_devinfra.quality.integration import (
            IntegrationPolicy,
            _actual_context,
            _json_object,
            candidate_fingerprint,
            execute_integration_batch,
        )

        state = self.read_control_state()
        if state is None:
            raise DrillError("no active run to receipt an elevated batch for")
        payload = state["integrate"]
        plan = EvidencePlan.from_dict(_json_object(Path(str(payload["plan"]["path"]))))
        root = self.root.resolve()
        fingerprint = str(payload["candidate"])
        live = candidate_fingerprint(root)
        if live != fingerprint:
            raise DrillError(
                f"the candidate moved before the elevated stand-in ran: {live} != {fingerprint}"
            )
        context = _replace(
            _actual_context(root, execution_owner),
            privilege=PrivilegeLevel.ELEVATED,
            interpreter_identity=(
                f"{Path(canonical_python).resolve()}|"
                f"{sys.version_info.major}.{sys.version_info.minor}"
            ),
        )
        batch = next((item for item in plan.batches if item.id == batch_id), None)
        if batch is None:
            raise DrillError(f"plan has no batch {batch_id}")
        from os_devinfra.quality.member_coverage import write_covering_trace_from_argv

        def runner(argv, cwd):
            if returncode == 0:
                write_covering_trace_from_argv(argv, batch)
            return subprocess.CompletedProcess(
                list(argv), returncode, "provider stand-in", ""
            )

        receipt = execute_integration_batch(
            plan=plan,
            catalog=catalog_for_fixture(root, _replace(context, privilege=PrivilegeLevel.STANDARD)),
            candidate_fingerprint=fingerprint,
            policy=IntegrationPolicy.parse(str(payload["policy"])),
            batch_id=batch_id,
            actual_context=context,
            lane_root=root,
            canonical_python=Path(canonical_python).resolve(),
            powershell_path=_pwsh(),
            runner=runner,
            run_id=str(state["run_id"]),  # BL-206 AP-A3: the run's own T3 paths
        )
        target = self.receipt_path(batch_id)
        # BL-206 AP-A3 (WO-206-A3b4): written under the receipt's claim and
        # registered to the run, as the real elevated `execute` does -- assemble
        # reads no other receipt.
        from os_devinfra.quality.t3_cleanup import KIND_RECEIPT, produce

        with produce(root, KIND_RECEIPT, target, lambda: str(state["run_id"]), batch_id=batch_id,
                     common=self.common_dir):
            target.write_bytes(canonical_json(receipt.to_dict()) + b"\n")
        return target

    def archived_states(self) -> dict[str, dict[str, object]]:
        """Every closed run, keyed by archive file name."""
        directory = self.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME
        if not directory.is_dir():
            return {}
        found: dict[str, dict[str, object]] = {}
        for entry in sorted(directory.iterdir()):
            if not entry.is_file():
                continue
            try:
                found[entry.name] = json.loads(entry.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
        return found

    def write_legacy_lock(self, **fields: object) -> Path:
        """The legacy flat lock, for the migration/refusal drills."""
        data: dict[str, object] = {
            "schema_version": 1,
            "lane": str(self.root),
            "branch": DEFAULT_BRANCH,
            "return_branch": DEFAULT_BRANCH,
            "tested_master_sha": self.sha("HEAD"),
            "phase": "INTEGRATING",
            "timestamp_utc": _iso(_BASE_EPOCH),
            "candidate": "0" * 64,
            "t3_plan_digest": None,
            "t3_catalog_digest": None,
            "t3_policy": "require_full_pytest",
        }
        data.update(fields)
        path = self.common_dir / LEGACY_LOCK_FILENAME
        path.write_text(json.dumps(data), encoding="ascii")
        return path


def build_drill_repo(tmp_path: Path, *, name: str = "work", commits: int = 3) -> DrillRepo:
    """Build (a) and hand back the live handle; ``repo.facts()`` is the frozen snapshot."""
    repo = DrillRepo(tmp_path, name=name)
    repo.build(commits=commits)
    return repo


def mirrored_lane(tmp_path: Path, lane: str, *, return_branch: str | None = None) -> DrillRepo:
    """The drill ``lane`` shape: a mirrored lane root on a pushed lane branch, and
    then on a return branch cut from origin/master when one is named."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(lane)
    if return_branch is not None:
        repo.git(repo.root, "switch", "-c", return_branch, "--no-track",
                 f"refs/remotes/origin/{DEFAULT_BRANCH}")
        repo.git(repo.root, "push", "-u", "origin", return_branch)
    return repo


def copy_drill_repo(template: DrillRepo, tmp_path: Path) -> DrillRepo:
    copy_fixture_universe(template.base, tmp_path, (template.name,))
    repo = DrillRepo(tmp_path, name=template.name)
    # The template's clock, so the copy's next commit gets the SHA a fresh build's would.
    repo._clock = template._clock
    return repo


# ============================================================================
# shared drill helpers
# ============================================================================
# Shared by every drill module in this package. They live here because this is
# the module all of them already import, and because a contract parser that
# exists in each caller is several places for the D8 block to drift apart.


def output(result) -> str:
    """stdout and stderr of a controller run, as one text."""
    return result.stdout + result.stderr


def result_block(result) -> dict[str, str]:
    """The D8 block, parsed the way an orchestrator is supposed to parse it.

    Exactly one block per run is part of the contract -- a command that composes
    several children could easily leak theirs -- so two is a finding rather than
    something to tolerate.
    """
    block: dict[str, str] = {}
    seen = 0
    for line in output(result).splitlines():
        key, separator, value = line.partition("=")
        if not separator or key not in ("RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"):
            continue
        if key == "RESULT":
            seen += 1
        block[key] = value.strip()
    assert seen == 1, f"expected exactly one RESULT line, saw {seen}"
    return block


def read_state(repo: DrillRepo) -> dict[str, object] | None:
    """The active control state, or None when the lane holds no run."""
    return repo.read_control_state()


def snapshot_after_fetch(repo: DrillRepo) -> dict[str, str]:
    """Baseline taken past the fetch the command under test performs itself.

    That fetch is a declared mutation and precedes the gate; taking the baseline
    after it is what makes the comparison a statement about the gate.
    """
    repo.fetch()
    return repo.snapshot_refs()


def assert_no_mutation(repo: DrillRepo, before: dict[str, str]) -> None:
    """A blocked guard run must leave every ref, HEAD and the worktree untouched."""
    after = repo.snapshot_refs()
    assert after == before, {
        key: (before.get(key), after.get(key))
        for key in set(before) | set(after)
        if before.get(key) != after.get(key)
    }


def out_of_band_commit(repo: DrillRepo, ref: str) -> str:
    """A real commit written straight onto a ref, with no worktree involved.

    That is precisely what "out of band" means here: something moved a ref the
    run had already bound to, and the run did not do it.
    """
    tree = repo.out(repo.root, "rev-parse", f"{ref}^{{tree}}")
    parent = repo.sha(ref)
    created = repo.out(
        repo.root, "commit-tree", tree, "-p", parent, "-m", "out-of-band move",
    ).strip()
    repo.git(repo.root, "update-ref", ref, created)
    return created


def dead_pid() -> int:
    """A pid on this host that is provably not running any more."""
    finished = subprocess.Popen(
        [sys.executable, "-c", "pass"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    finished.wait(timeout=60)
    if psutil is None:  # pragma: no cover - psutil is a harness dependency
        return finished.pid
    assert not psutil.pid_exists(finished.pid), "pid was recycled immediately"
    return finished.pid


def process_gone(pid: int, *, seconds: float = 10.0) -> bool:
    """Whether ``pid`` stops running within ``seconds`` (a zombie counts as gone).

    Used by the driver-timeout drill (BL-147 AP-5d) to prove a killed tree left
    no grandchild behind. psutil is a harness dependency; without it the drill
    has no way to ask, so the answer is False rather than a guess.
    """
    import time

    if psutil is None:  # pragma: no cover - psutil is a harness dependency
        return False
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.1)
    return False


def break_push(repo: DrillRepo) -> None:
    """Make push fail while fetch keeps working.

    `pushurl` is the only knob that separates the two directions, which is what
    this needs: a D18 pending state is reached by a push that fails *after* a
    successful fetch and a successful local mutation, and a broken fetch would
    stop the run one step earlier -- in a completely different code path.
    """
    repo.git(repo.root, "config", "--local", "remote.origin.pushurl",
             str(repo.base / "no-such-remote.git"))


def restore_push(repo: DrillRepo) -> None:
    """Undo :func:`break_push`, for the drills that continue past the failure."""
    repo.git(repo.root, "config", "--local", "--unset", "remote.origin.pushurl")


def controller_paths() -> tuple[Path, ...]:
    """Facade plus every dotted sibling. Static greps must cover this set."""
    tools = LANE_ROOT / "tools"
    facade = tools / "dev-lanes.ps1"
    siblings = tuple(sorted(tools.glob("dev-lanes.*.ps1")))
    return (facade, *siblings)


def controller_source() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in controller_paths())


_MESSAGE_LINE = re.compile(
    r"Write-(Host|Ok|Bad|Warn|Step|Field|Verdict|GitDetail|PlannedCommands)\b"
)


def controller_executable_lines() -> list[tuple[str, str]]:
    """(function name, line) for every line that is neither comment nor message.

    Comment bodies legitimately *name* the forbidden verbs -- the header matrix
    lists them, and several comments explain why a rollback is not attempted --
    so a grep over the raw file would fail on the tool's own documentation. So do
    the operator commands the tool PRINTS: a refusal that names `git clean` as
    the thing it will not do must not read as the tool doing it.
    """
    lines: list[tuple[str, str]] = []
    current = "<top level>"
    in_block_comment = False
    for raw in controller_source().splitlines():
        stripped = raw.strip()
        if in_block_comment:
            if "#>" in stripped:
                in_block_comment = False
            continue
        if stripped.startswith("<#"):
            if "#>" not in stripped:
                in_block_comment = True
            continue
        if stripped.startswith("#"):
            continue
        match = re.match(r"function\s+([A-Za-z][\w-]*)", stripped)
        if match:
            current = match.group(1)
        if _MESSAGE_LINE.search(raw):
            continue
        lines.append((current, raw))
    return lines


def _elevated_receipt_in_child(repo: DrillRepo, fixture: tuple[Path | None, bool],
                               **arguments: object) -> Path:
    """`DrillRepo.elevated_receipt`'s body, in the spawned stand-in process,
    with the fixture state the drill's pytest process set up."""
    import tests.process_support as support
    from os_devinfra import revisions

    support._FIXTURE_CURRENT_PRODUCT, orchestration = fixture
    if orchestration:
        support._ORCHESTRATION_PRODUCTS.add(repo.root.resolve())
    revisions.executing_identity = support.inprocess_fixture_identity  # as tests/drills/conftest.py
    return repo._elevated_receipt_here(**arguments)  # type: ignore[arg-type]
