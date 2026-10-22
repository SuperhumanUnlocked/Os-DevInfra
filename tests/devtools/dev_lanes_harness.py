"""Shared Shell/Lanes mechanics for the split dev-lanes matrix."""

from __future__ import annotations

from tests.process_support import TOOL_ROOT, product_pythonpath, verified_product_pythonpath, seed_product, hook_source, copy_product_hook, install_fixture_interpreters
from tests.product_reference import reference
from tests.process_support import install_tool_export, fixture_binding, fixture_binary

import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

from gepetto_devinfra.quality import (
    EvidencePlan,
    IntegrationBundle,
    IntegrationPolicy,
    PrivilegeLevel,
    execute_integration_batch,
    representative_catalog,
)
from gepetto_devinfra.quality.node_test import run_node
from gepetto_devinfra.quality.worlds import WORLD_PROVIDERS
from gepetto_devinfra.quality.member_coverage import (
    plant_member_stubs,
    trace_path_from_argv,
    write_node_trace,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TOOL = _REPO_ROOT / "tools" / "dev-lanes.ps1"
_HOOKS = ("prepare-commit-msg", "pre-push")

# Lines that PRODUCE OPERATOR TEXT rather than run git. The tool legitimately
# writes 'clean' as a worktree verdict and prints `commit`/`push` command lines
# for the operator, so a grep for forbidden verbs that did not separate code from
# prose would fail on the tool's own messages and prove nothing about its
# behaviour.
_MESSAGE_LINE = re.compile(
    r"Write-(Host|Ok|Bad|Warn|Step|Field|Verdict|GitDetail|PlannedCommands)\b"
)

# PowerShell 7 is the canonical automation shell and the only supported one
# (PL SYSTEM DECISION 2026-08-24, BL-133 AP-4.7). Windows PowerShell 5.1 was a
# tested compatibility platform under the 2026-08-06 operator ruling; that ruling
# is superseded and the dual-edition matrix it required is retired. Resolved by
# name and never scanned, so a future preview install cannot quietly become a
# mandatory platform.


class Shell(NamedTuple):
    path: str      # resolved absolute path, what subprocess actually runs
    version: str   # $PSVersionTable.PSVersion, so a failure names the interpreter


def _shell_version(path: str) -> str:
    try:
        proc = subprocess.run(
            [path, "-NoProfile", "-NonInteractive", "-Command",
             "$PSVersionTable.PSVersion.ToString()"],
            capture_output=True, text=True, timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if proc.returncode != 0:
        return "unknown"
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    return lines[-1] if lines else "unknown"


def _resolve_pwsh() -> Shell | None:
    """The one supported interpreter, or None when it is not installed.

    None rather than a raise: collection must stay well-formed on a host without
    pwsh, and the module-level skipif beside each matrix file is what turns that
    into a skip.
    """
    found = shutil.which("pwsh")
    if found is None:
        return None
    path = str(Path(found).resolve())
    return Shell(path, _shell_version(path))


_PWSH = _resolve_pwsh()

def controller_paths() -> tuple[Path, ...]:
    """Facade plus every dotted sibling. Static greps must cover this set."""
    tools = _REPO_ROOT / "tools"
    facade = tools / "dev-lanes.ps1"
    siblings = tuple(sorted(tools.glob("dev-lanes.*.ps1")))
    return (facade, *siblings)


def controller_source() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in controller_paths())


# The guard shells out to `python -m gepetto_devinfra.devtools.*`; a disposable repo
# therefore needs a real (tiny) copy of that package to be a genuine lane root.
# External tool import-closure manifest; no entry is copied into a product candidate.
_MIRRORED = (
    'gepetto_devinfra/__init__.py',
    'gepetto_devinfra/revisions.py',
    'gepetto_devinfra/devtools/__init__.py',
    'gepetto_devinfra/devtools/dep_surface.py',
    'gepetto_devinfra/devtools/env_guard.py',
    'gepetto_devinfra/devtools/provenance.py',
    'gepetto_devinfra/quality/__init__.py',
    'gepetto_devinfra/quality/catalog.py',
    'gepetto_devinfra/quality/catalog_bootstrap.py',
    'gepetto_devinfra/quality/catalog_capabilities.py',
    'gepetto_devinfra/quality/catalog_devinfra.py',
    'gepetto_devinfra/quality/catalog_m2.py',
    'gepetto_devinfra/quality/catalog_map.py',
    'gepetto_devinfra/quality/catalog_owners.py',
    'gepetto_devinfra/quality/catalog_s1.py',
    'gepetto_devinfra/quality/catalog_scoped.py',
    'gepetto_devinfra/quality/catalog_shared.py',
    'gepetto_devinfra/quality/consumer_map.py',
    'gepetto_devinfra/quality/contracts.py',
    'gepetto_devinfra/quality/execution.py',
    'gepetto_devinfra/quality/gate_timing.py',
    'gepetto_devinfra/quality/gepetto_node_trace.py',
    'gepetto_devinfra/quality/identity.py',
    'gepetto_devinfra/quality/repository_policy.py',
    'gepetto_devinfra/quality/integration.py',
    'gepetto_devinfra/quality/member_coverage.py',
    'gepetto_devinfra/quality/node_test.py',
    'gepetto_devinfra/quality/planner.py',
    'gepetto_devinfra/quality/source.py',
    'gepetto_devinfra/quality/worlds.py',
)

# One code per D8 verdict: 0 PASS / 2 BLOCKED / 3 ERROR, 1 FAIL reserved.
# The three refusal names are call-site intent; the controller has one code.
EXIT_OK, EXIT_BLOCKED, EXIT_ILLEGAL, EXIT_CONFLICT = 0, 2, 2, 2


def _elevated():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


_ELEVATED = _elevated()


def _git(cwd, *args, check=True):
    return subprocess.run(
        ["git", "-C", str(cwd), *args],
        capture_output=True, text=True, check=check,
    )


def _pinned_sh_bin(product_root=None):
    return fixture_binary("posix_sh", product_root).parent


def _posix_sh(product_root=None):
    """Require the complete verified tool-owned shell bundle; never use PATH."""
    return str(_pinned_sh_bin(product_root) / "sh.exe")


def _posix_sh_env(product_root=None):
    """MinGit needs its verified utilities on PATH; it has no launcher to add them."""
    env = dict(os.environ)
    env["PATH"] = str(_pinned_sh_bin(product_root)) + os.pathsep + env.get("PATH", "")
    return env


class Lanes:
    """A disposable origin + clone, plus a driver for the guard."""

    def __init__(self, tmp_path, shell):
        self.origin = tmp_path / "origin.git"
        self.repo = tmp_path / "work"
        self.branch = "feature/lane-a"
        self.shell = shell

    def build(self, *, bounded_candidate=False, orchestration=False):
        _git(".", "init", "--bare", "-b", "master", str(self.origin))
        _git(".", "clone", str(self.origin), str(self.repo))
        _git(self.repo, "config", "user.email", "test@example.invalid")
        _git(self.repo, "config", "user.name", "Disposable Test")
        _git(self.repo, "config", "--local", "gepetto.devinfraRoot", str(TOOL_ROOT))

        seed_product(self.repo)
        (self.repo / "pyproject.toml").write_text("[project]\nname='disposable'\n", encoding="utf-8")
        if bounded_candidate:
            # Real-provider candidates declare matching root and Assessment worlds.
            from gepetto_devinfra.quality.worlds import WORLD_ROOTS
            for world in (self.repo, *(self.repo / rel for rel in WORLD_ROOTS.values())):
                world.mkdir(parents=True, exist_ok=True)
                (world / 'pyproject.toml').write_text("[project]\nname='disposable'\n", encoding='utf-8')
                (world / 'uv.lock').write_text(f'[[package]]\nname="pytest"\nversion="{pytest.__version__}"\n', encoding='utf-8')
        # The guard runs python inside this repo; without this the bytecode cache
        # would show up as an uncommitted change (as it correctly did once).
        (self.repo / ".gitignore").write_text(
            "__pycache__/\n*.pyc\n.venv/\n", encoding="utf-8"
        )
        hooks = self.repo / ".githooks"
        hooks.mkdir()
        shutil.copy2(
            hook_source(".gitattributes"),
            hooks / ".gitattributes",
        )
        for name in _HOOKS:
            target = hooks / name
            copy_product_hook(name, target)
            target.chmod(0o755)
        for rel in (
            "Gepetto/config/tests", "Gepetto/EC", "Gepetto/M2",
            "Gepetto/persistence/tests", "Gepetto/MK", "Gepetto/tests",
            "Gepetto/Epoptis/dependency_reporting/tests",
        ):
            (self.repo / rel).mkdir(parents=True, exist_ok=True)
        (self.repo / "seed.txt").write_text("seed\n", encoding="utf-8")
        if orchestration:
            from tests.orchestration_catalog import plant_oracles
            plant_oracles(self.repo)
        else:
            plant_member_stubs(self.repo)
        _git(self.repo, "add", "-A")
        for name in _HOOKS:
            _git(self.repo, "update-index", "--chmod=+x", f".githooks/{name}")
        self.commit("seed")
        _git(self.repo, "push", "-u", "origin", "master")

        _git(self.repo, "switch", "-c", self.branch)
        if bounded_candidate:
            provenance = self.repo / "Gepetto/E3/devtools/provenance.py"
            provenance.write_text(
                provenance.read_text(encoding="utf-8") + "\n# bounded candidate\n",
                encoding="utf-8",
            )
        else:
            self.write("feature.txt", "lane work\n")
        self.commit("lane commit")
        _git(self.repo, "push", "-u", "origin", self.branch)
        _git(self.repo, "config", "core.hooksPath", ".githooks")
        self.install_canonical_python()
        install_tool_export(self.repo)
        if orchestration:
            from tests.process_support import install_orchestration_export
            install_orchestration_export(self.repo)
        return self

    def fresh_autocrlf_checkout(self):
        checkout = self.repo.parent / "fresh-checkout"
        cloned = _git(
            ".", "-c", "core.autocrlf=true", "clone",
            str(self.origin), str(checkout), check=False,
        )
        assert cloned.returncode == EXIT_OK, cloned.stdout + cloned.stderr
        return checkout, cloned

    # --- repo helpers ---
    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, message):
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-m", message)

    def commit_on_master(self, rel, text, message, push=True):
        """Add a commit directly on origin's master (simulates another lane)."""
        side = self.repo.parent / "side"
        if not side.exists():
            _git(".", "clone", str(self.origin), str(side))
            _git(side, "config", "user.email", "side@example.invalid")
            _git(side, "config", "user.name", "Side Lane")
        (side / rel).write_text(text, encoding="utf-8")
        _git(side, "add", "-A")
        _git(side, "commit", "-m", message)
        if push:
            _git(side, "push", "origin", "master")

    def sha(self, ref):
        return _git(self.repo, "rev-parse", ref).stdout.strip()

    def current_branch(self):
        return _git(self.repo, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def activate_failing_tool(self, command, body):
        """Inject only the intended failure into a committed disposable tool revision."""
        from gepetto_devinfra import revisions
        selected = revisions.selected_binding(self.repo)
        source = self.repo.parent / (command + '-tool-source')
        _git(self.repo.parent, 'clone', selected['binding']['source_root'], str(source))
        _git(source, 'config', 'user.name', 'Synthetic tested fault')
        _git(source, 'config', 'user.email', 'fault@example.invalid')
        path = source / 'gepetto_devinfra/quality/integration.py'
        text = path.read_text(encoding='utf-8')
        needle = f'        if arguments.command == "{command}":\n'
        assert text.count(needle) == 1
        path.write_text(text.replace(needle, needle + body), encoding='utf-8', newline='\n')
        _git(source, 'add', '.')
        _git(source, '-c', 'core.hooksPath=NUL', 'commit', '-m', command + ' failure fixture')
        sha = _git(source, 'rev-parse', 'HEAD').stdout.strip()
        revisions.activate(self.repo, sha, source_root=source, pl=True)
        return self.canonical_python

    def canonical_candidate_fingerprint(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = verified_product_pythonpath(self.repo)
        result = subprocess.run(
            [
                sys.executable, "-m", "gepetto_devinfra.quality.integration",
                "fingerprint", "--repo-root", str(self.repo),
            ],
            capture_output=True, text=True, cwd=self.repo, env=env,
        )
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert result.stderr == ""
        return result.stdout.strip()

    def rename_branch(self, new_name):
        """Maintenance authorization lives in the branch name, so tests that
        exercise it have to move the lane onto a differently-named branch."""
        _git(self.repo, "branch", "-m", new_name)
        _git(self.repo, "push", "-u", "origin", new_name)
        self.branch = new_name

    # --- control-state helpers ---
    @property
    def common_dir(self):
        common = _git(self.repo, "rev-parse", "--git-common-dir").stdout.strip()
        p = Path(common)
        if not p.is_absolute():
            p = self.repo / p
        return p

    @property
    def state_path(self):
        return self.common_dir / "gepetto-run-state.json"

    @property
    def archive_dir(self):
        return self.common_dir / "gepetto-run-archive"

    def state(self):
        if not self.state_path.is_file():
            return None
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def payload(self):
        """The `integrate` half of the discriminated state; None when idle."""
        state = self.state()
        return None if state is None else state["integrate"]

    def phase(self):
        state = self.state()
        return "IDLE" if state is None else state["phase"]

    def drive_controller(self, body, *, siblings=("dev-lanes.core.ps1",)):
        """Run `body` with the controller's own sources dot-sourced.

        The named siblings are THE shipped files -- the same ones
        tools/dev-lanes.ps1 loads, not a copy -- with $script:StatePath and
        $script:Root already pointing at this lane, so a case about the
        control-state primitives can drive them directly instead of standing up
        the whole git ladder of a run just to reach one rewrite. Everything the
        facade would have assigned but a bare dot-source does not is set here,
        because Set-StrictMode 2.0 makes an unassigned read a crash, not a blank.
        """
        selected = install_tool_export(self.repo)
        export_root = Path(selected["export"])
        preamble = [
            "Set-StrictMode -Version 2.0",
            "$ErrorActionPreference = 'Stop'",
        ]
        preamble += [
            ". '%s'" % (export_root / "tools" / name).as_posix()
            for name in siblings
        ]
        preamble += [
            # Native separators, not as_posix(): the facade assigns these from
            # Resolve-Path, and a helper that handed the controller a shape it
            # never sees in production would let a message assertion pass here
            # and fail there.
            "$script:Root = '%s'" % self.repo,
            "$script:ToolRoot = '%s'" % export_root,
            "$script:ToolPath = '%s'" % (export_root / "tools/dev-lanes.ps1"),
            "$CanonicalPython = '%s'" % self.canonical_python,
            "$script:StatePath = '%s'" % self.state_path,
            "$script:PlanPath = ''",
            "$MasterRef = 'master'",
            "$Remote = 'origin'",
            "$ExecutionOwner = 'PL/Operator'",
        ]
        script = self.repo.parent / "drive-controller.ps1"
        script.write_text("\n".join(preamble) + "\n" + body, encoding="utf-8")
        env = dict(os.environ)
        env["PYTHONPATH"] = product_pythonpath(self.repo)
        return subprocess.run(
            [self.shell.path, "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(script)],
            capture_output=True, text=True, cwd=str(self.repo), env=env,
        )

    def staging_litter(self):
        """Half-written control states left lying beside the real one. Expected
        empty always: a rewrite that fails takes its own staging file with it."""
        return sorted(
            entry.name for entry in self.common_dir.glob("gepetto-run-state.json.*")
        )

    def archived_states(self):
        """Every closed run, keyed by archive file name."""
        if not self.archive_dir.is_dir():
            return {}
        return {
            entry.name: json.loads(entry.read_text(encoding="utf-8"))
            for entry in sorted(self.archive_dir.iterdir())
            if entry.is_file()
        }

    # --- driver ---
    def raw_run(self, command, *extra):
        env = dict(os.environ)
        env["PYTHONPATH"] = product_pythonpath(self.repo)
        return subprocess.run(
            [self.shell.path, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_TOOL),
             command, "-RepoRoot", str(self.repo), *([] if "-CanonicalPython" in extra else ["-CanonicalPython", str(self.canonical_python)]), *extra],
            capture_output=True, text=True, cwd=str(self.repo), env=env,
        )

    def run_git(self, *args, env=None, check=False):
        effective = dict(os.environ)
        effective.pop("GEPETTO_MASTER_GUARD", None)
        effective.pop("GEPETTO_MASTER_GUARD_REASON", None)
        effective["PYTHONPATH"] = product_pythonpath(self.repo)
        if env:
            effective.update(env)
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], capture_output=True,
            text=True, check=check, env=effective,
        )

    @property
    def canonical_python(self):
        return self.repo / ".venv" / "Scripts" / "python.exe"

    def install_canonical_python(self):
        install_fixture_interpreters(self.repo)

    def poisoned_ambient_python(self):
        poison = self.repo.parent / "poison-python"
        poison.mkdir(exist_ok=True)
        marker = poison / "ambient-python-used.txt"
        command = poison / "python"
        command.write_text(
            "#!/bin/sh\n"
            f"printf poison > '{marker.as_posix()}'\n"
            "exit 91\n",
            encoding="utf-8",
        )
        command.chmod(0o755)
        return {
            "PATH": str(poison) + os.pathsep + os.environ.get("PATH", ""),
        }, marker

    def disable_canonical_python(self, state):
        self.canonical_python.unlink()
        if state == "unusable":
            self.canonical_python.write_text("not a Windows executable\n", encoding="utf-8")
            self.canonical_python.chmod(0o755)

    def write_state(self, *, payload_overrides=None, hash_overrides=None, **overrides):
        """A complete, schema-valid control state -- the controller refuses an
        incomplete one, so a fixture that hand-writes a partial state would be
        testing the validator instead of the case it means to build."""
        data = {
            "schema_version": 1,
            "devinfra": fixture_binding(self.repo),
            "run_id": "run:" + "0" * 32,
            "operation_kind": "integrate",
            "phase": "VERIFIED",
            "owner": {
                "pid": os.getpid(),
                "host": socket.gethostname(),
                "process_start_time": "2026-08-09T00:00:00.000Z",
            },
            "state_hashes": {
                "head": self.sha("HEAD"),
                "target_tip": self.sha("HEAD"),
                "return_tip": self.sha("HEAD"),
                "origin_master": self.sha("HEAD"),
                "index_state": "CLEAN",
            },
            "timestamps": {
                "created": "2026-08-09T00:00:00Z",
                "updated": "2026-08-09T00:00:00Z",
            },
            "integrate": {
                "lane": str(self.repo),
                "branch": self.branch,
                "return_branch": self.branch,
                "candidate": "0" * 64,
                "plan": None,
                "policy": "require_full_pytest",
                "batches": [],
            },
        }
        data["state_hashes"].update(hash_overrides or {})
        data["integrate"].update(payload_overrides or {})
        data.update(overrides)
        self.state_path.write_text(json.dumps(data), encoding="ascii")
        return data

    @property
    def audit_path(self):
        return self.common_dir / "gepetto-master-guard.audit.log"

    def evidence_paths(self):
        return self.repo.parent / "t3-plan.json", self.repo.parent / "t3-bundle.json"

    def prepare_evidence(self):
        plan_path, _ = self.evidence_paths()
        result = self.raw_run(
            "prepare",
            "-Branch", self.branch,
            "-CanonicalPython", str(self.canonical_python),
            "-EvidencePlanPath", str(plan_path),
            "-ExecutionOwner", "PL/Operator",
        )
        return result, plan_path

    def run(self, command, *extra):
        if command == "prepare" and "-EvidencePlanPath" not in extra:
            return self.prepare_evidence()[0]
        if command == "verify" and "-EvidencePlanPath" not in extra:
            plan_path, _ = self.evidence_paths()
            bundle_path = self.write_passing_bundle(plan_path)
            extra = (
                "-CanonicalPython", str(self.canonical_python),
                "-EvidencePlanPath", str(plan_path),
                "-EvidenceBundlePath", str(bundle_path),
                "-ExecutionOwner", "PL/Operator",
            ) + extra
        return self.raw_run(command, *extra)

    def write_passing_bundle(self, plan_path, *, omit_provider=None):
        plan = EvidencePlan.from_dict(json.loads(plan_path.read_text(encoding="utf-8")))
        # The catalog is a function of the ROOT context. A dependency-world batch
        # carries the derived world interpreter instead (BL-147 AP-1b), so it must
        # never be the one the catalog is rebuilt from.
        standard = next(
            batch.required_context for batch in plan.batches
            if batch.required_context.privilege is PrivilegeLevel.STANDARD
            and batch.provider not in WORLD_PROVIDERS
        )
        from tests.process_support import catalog_for_fixture
        catalog = catalog_for_fixture(self.repo, standard)
        policy = IntegrationPolicy(self.payload()["policy"])

        def mocked_provider(argv, cwd, *, batch):
            if batch.provider == "node_test":
                return run_node(argv, cwd)
            path = trace_path_from_argv(argv)
            if path is not None:
                # A synthetic PASS must name the same projected world/node IDs
                # the real coverage verifier requires, not legacy member IDs.
                selectors = set()
                for ref in batch.members:
                    declaration = catalog.declaration(ref.family_id, "member", ref.member_id)
                    prefix = "devinfra/" if declaration.world == "devinfra" else ""
                    selectors.update(prefix + item for item in declaration.product_selectors)
                write_node_trace(path, sorted(selectors))
            return type("Result", (), {"returncode": 0, "stdout": "ok", "stderr": ""})()

        receipts = tuple(
            execute_integration_batch(
                plan=plan,
                catalog=catalog,
                candidate_fingerprint=self.payload()["candidate"],
                policy=policy,
                batch_id=batch.id,
                actual_context=batch.required_context,
                lane_root=self.repo,
                canonical_python=self.canonical_python,
                powershell_path=Path(self.shell.path),
                candidate_probe=lambda: self.payload()["candidate"],
                runner=lambda argv, cwd, _batch=batch: mocked_provider(argv, cwd, batch=_batch),
            )
            for batch in plan.batches
            if batch.provider != omit_provider
        )
        bundle = IntegrationBundle.create(
            plan=plan, policy=policy, receipts=receipts
        )
        _, bundle_path = self.evidence_paths()
        bundle_path.write_text(
            json.dumps(bundle.to_dict(), sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        return bundle_path


@pytest.fixture
def shell():
    return _PWSH


@pytest.fixture
def lanes(tmp_path, shell):
    return Lanes(tmp_path, shell).build()


@pytest.fixture
def production_lanes(tmp_path):
    return Lanes(tmp_path, _PWSH).build(bounded_candidate=True)


class LinkedLanes(Lanes):
    """Integration worktree A plus target branch B checked out elsewhere."""

    def build(self):
        super().build()
        self.return_branch = "integration/return-a"
        self.target_worktree = self.repo.parent / "target-worktree"
        _git(self.repo, "switch", "-c", self.return_branch, "master")
        _git(self.repo, "push", "-u", "origin", self.return_branch)
        _git(
            self.repo, "worktree", "add", str(self.target_worktree), self.branch
        )
        return self

    def add_return_branch_blocker(self, name):
        blocker = self.repo.parent / name
        _git(self.repo, "worktree", "add", str(blocker), self.return_branch)
        return blocker

    def sync_target_to_origin_master(self):
        """Bring the TARGET up to origin/master in its own worktree.

        The D14 target-integrity gate runs before return-branch freshness, so a
        test that advances master and still wants to reach the return-branch logic
        has to sync the target first -- otherwise the gate legitimately blocks and
        the behaviour under test is never reached.
        """
        _git(self.target_worktree, "fetch", "origin")
        _git(self.target_worktree, "merge", "--no-ff", "--no-edit", "origin/master")
        _git(self.target_worktree, "push", "origin", self.branch)

    def install_merge_blocker_hook(self, *, also_block_return=False):
        """Make `prepare`'s merge fail for a reason that is NOT a content conflict.

        D14 makes a content conflict structurally unreachable -- once origin/master
        is contained in the target and master is fast-forwarded, the merge base IS
        master and the master side of the merge is empty. The restore machinery
        therefore has to be reached the way it will really be reached: a merge git
        refuses. An untracked file on the master side that the merge would have to
        overwrite does exactly that, and git aborts before recording MERGE_HEAD --
        which is also why the D16 contract has to tolerate "no merge to abort".

        The file is planted by a post-checkout hook rather than up front, because
        preflight legitimately blocks on an untracked file: it appears only once
        the tool is already on master, and the same hook removes it on the way
        back out so the restore can still be PROVEN clean.
        """
        blocker = self.repo.parent / "merge-return-blocker"
        repo = self.repo.as_posix()
        hook = self.repo / ".githooks" / "post-checkout"
        exclude = self.repo / ".git" / "info" / "exclude"
        with exclude.open("a", encoding="utf-8") as stream:
            stream.write("\n.githooks/post-checkout\n")
        also = ""
        if also_block_return:
            also = "\n".join((
                '  if [ ! -d "%s" ]; then' % blocker.as_posix(),
                '    git -C "%s" worktree add "%s" "%s" >/dev/null 2>&1 || exit 1'
                % (repo, blocker.as_posix(), self.return_branch),
                "  fi",
                "",
            ))
        hook.write_text("\n".join((
            "#!/bin/sh",
            'branch=$(git -C "%s" symbolic-ref --short HEAD 2>/dev/null)' % repo,
            'if [ "$branch" = "master" ]; then',
            '  echo master-side-untracked-blocker > "%s/feature.txt"' % repo,
            also + "else",
            '  rm -f "%s/feature.txt"' % repo,
            "fi",
            "exit 0",
            "",
        )), encoding="utf-8")
        hook.chmod(0o755)
        return blocker

    def failing_plan_python(self):
        blocker = self.repo.parent / 'plan-return-blocker'
        return self.activate_failing_tool('plan',
            '            import subprocess\n'
            f'            injected = subprocess.run(["git", "-C", str(root), "worktree", "add", {str(blocker)!r}, {self.return_branch!r}], capture_output=True, text=True)\n'
            '            if injected.returncode: raise ContractError(injected.stderr)\n'
            '            raise ContractError("synthetic plan failure")\n')


class AdversarialFingerprintLanes(Lanes):
    def build(self):
        super().build()
        self.write("Zebra/order.txt", "upper\n")
        self.write("alpha/order.txt", "lower\n")
        self.write("Beta.txt", "mixed\n")
        self.commit("mixed-case candidate paths")
        _git(self.repo, "push")
        return self

    def failing_fingerprint_python(self):
        return self.activate_failing_tool('fingerprint',
            '            raise ContractError("synthetic fingerprint failure")\n')


@pytest.fixture
def linked_lanes(tmp_path, shell):
    return LinkedLanes(tmp_path, shell).build()


@pytest.fixture
def fingerprint_lanes(tmp_path, shell):
    return AdversarialFingerprintLanes(tmp_path, shell).build()


def _result_block(result):
    """The D8 block as an orchestrator reads it.

    Only unindented lines count: a wrapped child's output is indented for the
    operator, and the contract is that the controller speaks exactly once.
    """
    block = {}
    seen = 0
    for line in (result.stdout + result.stderr).splitlines():
        key, separator, value = line.partition("=")
        if not separator or key not in ("RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"):
            continue
        seen += key == "RESULT"
        block[key] = value.strip()
    assert seen == 1, "expected exactly one RESULT line, saw %d" % seen
    return block
