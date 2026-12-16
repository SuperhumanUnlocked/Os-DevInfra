from tests.process_support import install_fixture_interpreters, install_tool_export, TOOL_ROOT, seed_product
"""Shell-resolution and execution-context guards for the lane executor wrapper."""

import contextlib
import ctypes
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import tempfile
from pathlib import Path

import pytest

from os_devinfra.quality import (
    ExecutionContext,
    PrivilegeLevel,
    collect_development_changeset,
    plan_development,
)
from os_devinfra.quality.planner import ConsumerMap

#: A Family every `.py` change selects (see `make_plan`): the ENV-registration
#: scan (BL-168 F168-21).
DIRECT_ENV_REGISTRATION = "config.direct_env_registration"

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TOOL = _REPO_ROOT / "tools" / "lane-exec.ps1"

# PowerShell 7 is the only supported interpreter; _PWSH is both the wrapper
# launcher and the asserted child.


def _which(name):
    """The resolved absolute path for a command, or None."""
    found = shutil.which(name)
    return str(Path(found).resolve()) if found else None


_PWSH = _which("pwsh")

# A MEASUREMENT INSTRUMENT, not a platform. PL ruling of record (BL-133 AP-4.7
# WO-2): retiring Windows PowerShell 5.1 covered the platform promise -- the test
# matrix, the `powershell-5-1` manifest row, governed observation -- and not the
# tools in the test kit. Two cases need a runnable non-7 PowerShell, which is the
# only thing this name is ever used for: the floor guard must be seen refusing
# one, and the shell-discovery branch is unmeasurable from pwsh by design (see
# TestNoFallback). Nothing else is proven under it, and both cases skip when it
# is absent.
_WINDOWS_POWERSHELL = _which("powershell")


# The gate cases run at WHATEVER privilege the suite was launched with, and
# assert the basetemp that privilege is entitled to. That is the point of the
# separation: nothing has to be skipped, so the canonical elevated T3 exercises
# these paths exactly as the standard executor run does.
def _elevated():
    """True when this process runs elevated, False when that cannot be decided."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:      # pragma: no cover - non-Windows or no shell32
        return False


_ELEVATED = _elevated()

# The basetemp map is machine-global policy (master.md section 3), restated here
# rather than imported from the wrapper - a test that read the map out of the
# tool would agree with it by construction.
_BASETEMP_ROOT = Path(tempfile.gettempdir()) / "wrapper-basetemps"
_BASETEMP_ROOT.mkdir(parents=True, exist_ok=True)


def expected_basetemp(gate, lane_no, elevated=None):
    """The directory policy entitles this gate, lane and privilege level to.

    T1 and T2 have separate leaves (BL-138). They shared one until this AP, and
    the wrapper deletes the leaf it is given, so a T1 child spawned from a suite
    running under T2 of the same lane targeted the live session's own basetemp.
    """
    if elevated is None:
        elevated = _ELEVATED
    if gate == "T0":
        name = "pytest-scoped-lane-" + str(lane_no)
    else:
        name = "pytest-exec-" + gate.lower() + "-lane-" + str(lane_no)
    if elevated:
        name += "-elevated"
    return _BASETEMP_ROOT / name


pytestmark = [
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/lane-exec.ps1 missing"),
]

# PYTHONPATH is the lane root. Provenance and T1 provider execution both import
# os_organism from here, so the disposable tree must carry the production modules
# those paths load, including execution's member-coverage import closure.
# External tool import-closure manifest; no entry is copied into a product candidate.

EXIT_OK, EXIT_PROVENANCE, EXIT_FATAL = 0, 1, 2


def _canonical_python(lane):
    return Path(lane).parent / 'primary/.venv/Scripts/python.exe'


def as_linked_worktree(lane):
    """Give the disposable lane the linked-worktree shape provenance admits.

    ``.git`` is a file, and a lane-owned ``.venv`` is present. ``-NonPrimary``
    states that kind.
    """
    git = Path(lane) / ".git"
    if git.is_dir():
        shutil.rmtree(git)
    elif git.exists():
        git.unlink()
    git.write_text("gitdir: /unused\n", encoding="utf-8")
    (Path(lane) / ".venv").mkdir(exist_ok=True)


@pytest.fixture
def lane(tmp_path):
    """A disposable primary checkout that passes provenance.

    ``.git`` is a directory, which is what a stated primary lane must have.
    """
    root = tmp_path / "lane"
    seed_product(root)
    (root / ".git").mkdir()
    primary = tmp_path / 'primary'
    seed_product(primary)
    install_fixture_interpreters(primary)
    for world_root in (root, primary):
        (world_root / "uv.lock").write_text(f'[[package]]\nname="pytest"\nversion="{pytest.__version__}"\n', encoding="utf-8")
        (world_root / "pyproject.toml").write_text("[project]\nname='disposable'\n", encoding="utf-8")
    return root


def _git(root, *args):
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True, text=True, check=True,
    )


def make_plan(lane, tmp_path, *, serialized=False, bootstrap_only=False, export_patches=None,
              oracle_body='    assert True\n'):
    """Create a real bounded T1 plan for a disposable dirty repository.

    ``export_patches`` maps a path under the disposable dispatch export to text
    appended to it before the export is installed: the accelerated-timeout cases
    shrink the export's own table there, never the code under test. Text lands
    before a module's `if __name__ == "__main__":` guard, so it also applies when
    the module itself is the `-m` entry point.
    """
    # BL-147 AP-4 WO-4-C (PL R3). Every `.py` change also selects the
    # consumer-map parity Family, and since BL-168 F168-21 the ENV-registration
    # scan; the mirror carries neither's oracles. A passing stub stands at each
    # of their selectors, as `drill_harness` plants one for Full pytest -- named
    # after the node a node selector names, so the selector still collects. The
    # mirror carries no consumer map either, so the plan is made the way the
    # mirrored planner itself would make it: with the map unavailable.
    from tests.catalog_fixture import wrapper_dispatch_catalog
    if not bootstrap_only:
        oracle=lane/'os_organism/tests/test_wrapper_dispatch.py'
        oracle.parent.mkdir(parents=True,exist_ok=True)
        oracle.write_text('def test_dispatch():\n' + oracle_body,encoding='utf-8')
    (lane / ".gitignore").write_text(
        "__pycache__/\n*.pyc\n.pytest_cache/\n.venv/\n", encoding="utf-8"
    )
    _git(lane, "init", "-b", "master")
    _git(lane, "config", "user.email", "test@example.invalid")
    _git(lane, "config", "user.name", "Disposable Test")
    _git(lane, "add", "-A")
    _git(lane, "commit", "-m", "baseline")
    install_tool_export(lane)
    from tests.process_support import TOOL_ROOT, install_dispatch_export
    import shutil
    source=_TOOL.resolve().parents[1]
    if not bootstrap_only:
        source=tmp_path/'dispatch-source'
        shutil.copytree(TOOL_ROOT/'os_devinfra',source/'os_devinfra',ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(TOOL_ROOT/'tools',source/'tools',ignore=shutil.ignore_patterns('bin'))
        (source/'tools/bin').mkdir()
        shutil.copy2(TOOL_ROOT/'tools/bin/manifest.toml',source/'tools/bin/manifest.toml')
        model=wrapper_dispatch_catalog(ExecutionContext('1','wt',PrivilegeLevel.STANDARD,'py','EX2/Codex',False))
        family=model.families[0]
        with (source/'os_devinfra/quality/catalog.py').open('a',encoding='utf-8') as stream:
            stream.write('\nfrom .repository_policy import RepositorySelector\n')
            stream.write(f'_dispatch_family = {family.to_dict()!r}\n_dispatch_rows = {[r.to_dict() for r in model.repository_selectors]!r}\n')
            stream.write("def representative_catalog(required_context):\n    return EvidenceCatalog(2,(EvidenceFamily.from_dict(_dispatch_family),),(ProviderContext('pytest',required_context),),(),repository_selectors=tuple(RepositorySelector.from_dict(r) for r in _dispatch_rows))\n")
            # BL-182: the execution CLI builds through `candidate_catalog`; replace that entry too.
            stream.write("def candidate_catalog(required_context, *_candidate):\n    return representative_catalog(required_context)\n")
        for relative, text in (export_patches or {}).items():
            # Before a module's `-m` entry guard, which never returns.
            patched=source/relative
            body=patched.read_text(encoding='utf-8')
            guard='\nif __name__ == "__main__":'
            at=body.rfind(guard)
            body=body+'\n'+text if at<0 else body[:at]+'\n'+text+body[at:]
            patched.write_text(body,encoding='utf-8',newline='\n')
    install_dispatch_export(lane,source)
    provenance = lane / "os_organism/E3/devtools/provenance.py"
    provenance.write_text(
        provenance.read_text(encoding="utf-8") + "\n# planned test mutation\n",
        encoding="utf-8",
    )
    context = ExecutionContext(
        lane_id="1",
        worktree_identity=str(lane.resolve()),
        privilege=(
            PrivilegeLevel.ELEVATED if _ELEVATED else PrivilegeLevel.STANDARD
        ),
        interpreter_identity=(
            f"{_canonical_python(lane).resolve()}|"
            f"{sys.version_info.major}.{sys.version_info.minor}"
        ),
        execution_owner="EX2/Codex",
        serialized=serialized,
        target_identity=None,
    )
    catalog_context = ExecutionContext(
        lane_id=context.lane_id,
        worktree_identity=context.worktree_identity,
        privilege=PrivilegeLevel.STANDARD,
        interpreter_identity=context.interpreter_identity,
        execution_owner=context.execution_owner,
        serialized=context.serialized,
        target_identity=None,
    )
    if bootstrap_only:return None
    catalog = wrapper_dispatch_catalog(catalog_context)
    change_set = collect_development_changeset(lane, catalog.digest)
    plan = plan_development(change_set, catalog, consumers=ConsumerMap.unavailable())
    assert plan.requested_gate.value == "T1"
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(
        json.dumps(plan.to_dict(), sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return plan, plan_path


def _tool_invocation(launcher, lane, command, *extra, gate="NoTest", lane_no=None,
                     env=None, addopts=None):
    """The exact argv and environment one wrapper case runs with.

    Split out so the text reader and the bytes reader below drive provably the
    same invocation: a byte-identity case that assembled its own command line
    would be comparing two different runs and calling the difference a defect.
    """
    # A product-shaped interpreter facade keeps the real provider ownership guard intact.
    args = [launcher, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_TOOL),
            "-LaneRoot", str(lane), "-CanonicalPython", str(_canonical_python(lane)), "-BasetempRoot", str(_BASETEMP_ROOT),
            "-Command", command]
    if gate is not None:
        args += ["-Gate", gate]
    if lane_no is not None:
        args += ["-Lane", str(lane_no)]
    args += list(extra)

    child_env = dict(os.environ if env is None else env)
    child_env.pop("PYTEST_ADDOPTS", None)
    if addopts is not None:
        child_env["PYTEST_ADDOPTS"] = addopts

    return args, child_env


def run_tool(launcher, lane, command, *extra, gate="NoTest", lane_no=None,
             env=None, addopts=None):
    """Invoke the wrapper.

    -Gate defaults to NoTest because every case that predates the execution
    context is a plain command run, not a test run. PYTEST_ADDOPTS is stripped
    from the child environment unless a case sets it on purpose: this suite is
    itself run through the wrapper, so the ambient value belongs to the OUTER
    run and inheriting it would make every inner case look like a bypass.
    """
    args, child_env = _tool_invocation(
        launcher, lane, command, *extra,
        gate=gate, lane_no=lane_no, env=env, addopts=addopts,
    )
    return subprocess.run(args, capture_output=True, text=True, env=child_env)


def run_tool_bytes(launcher, lane, command, *extra, gate="NoTest", lane_no=None,
                   env=None, addopts=None):
    """The same invocation as :func:`run_tool`, captured as raw bytes.

    Text mode is the wrong instrument for a byte question: it decodes, and it
    collapses CRLF to LF, so a decoration smuggled into the result block could
    survive the assertion that says there is none.
    """
    args, child_env = _tool_invocation(
        launcher, lane, command, *extra,
        gate=gate, lane_no=lane_no, env=env, addopts=addopts,
    )
    return subprocess.run(args, capture_output=True, env=child_env)


def run_plan_tool(launcher, lane, plan_path, batch_id, output, *extra, gate="T1"):
    args = [
        launcher, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_TOOL),
        "-LaneRoot", str(lane), "-CanonicalPython", str(_canonical_python(lane)), "-BasetempRoot", str(_BASETEMP_ROOT),
        "-Gate", gate, "-Lane", "1",
        "-EvidencePlanPath", str(plan_path),
        "-BatchId", batch_id,
        "-AttestationOutput", str(output),
        "-ExecutionOwner", "EX2/Codex",
        *extra,
    ]
    env = dict(os.environ)
    env.pop("PYTEST_ADDOPTS", None)
    return subprocess.run(args, capture_output=True, text=True, env=env)


def _reported(result, prefix):
    for line in result.stdout.splitlines():
        if line.startswith(prefix):
            return line[len(prefix):].strip()
    return None


def shell_line(result):
    """The wrapper's reported shell line, or None if it never got that far."""
    for line in result.stdout.splitlines():
        if line.startswith("[*] Shell:"):
            return line
    return None


def basetemp_reported(result):
    """The basetemp the wrapper claimed to own, or None if it claimed none."""
    return _reported(result, "[*] Basetemp:")


def addopts_reported(result):
    return _reported(result, "[*] PYTEST_ADDOPTS:")


def provenance_ran(result):
    return _reported(result, "[*] Provenance:") is not None


def sentinel_command(path):
    """A -Command that leaves proof on disk that the child really ran."""
    return "Set-Content -LiteralPath '%s' -Value ran" % path


# === owning machine-global paths ===

_LOCK = _BASETEMP_ROOT / "lane-exec-tests.lock"
_LOCK_TIMEOUT = 180.0


@contextlib.contextmanager
def _exclusive_basetemps():
    """Serialise the cases that operate on the real, machine-global basetemps.

    The map is fixed by policy, so two xdist workers running two of these cases
    would remove the same directory underneath each other. The lock makes them
    take turns; a lock left behind by a killed worker goes stale and is cleared.
    """
    if not _BASETEMP_ROOT.is_dir():
        pytest.skip("basetemp root %s does not exist" % _BASETEMP_ROOT)
    deadline = time.monotonic() + _LOCK_TIMEOUT
    handle = None
    while handle is None:
        try:
            handle = os.open(str(_LOCK), os.O_CREAT | os.O_EXCL | os.O_RDWR)
        except (FileExistsError, PermissionError):
            # PermissionError, not FileExistsError, is what Windows reports for
            # a lock file another worker has just unlinked: the name survives in
            # a delete-pending state until its last handle closes. Both mean the
            # same thing here - not ours yet, try again.
            try:
                stale = (time.time() - _LOCK.stat().st_mtime) > _LOCK_TIMEOUT
            except OSError:
                stale = False
            if stale:
                with contextlib.suppress(OSError):
                    _LOCK.unlink()
                continue
            if time.monotonic() > deadline:
                pytest.fail("basetemp lock held for %.0fs" % _LOCK_TIMEOUT)
            time.sleep(0.05)
    try:
        yield
    finally:
        os.close(handle)
        with contextlib.suppress(OSError):
            _LOCK.unlink()


def _basetemp_guard(tmp_path_factory):
    """A case whose mapped basetemp is the live session's own must not run.

    It would delete the directory the running suite keeps its tmp_paths in, so it
    skips instead. Which cases skip therefore depends on the gate and lane the
    suite itself was launched under - that is expected, not a defect.
    """
    live = Path(tmp_path_factory.getbasetemp()).resolve()

    def guard(mapped):
        mapped = Path(mapped).resolve()
        if mapped == live or mapped in live.parents:
            pytest.skip("mapped basetemp %s is this session's own basetemp" % mapped)
        return mapped

    return guard


@pytest.fixture
def owned_basetemps(tmp_path_factory):
    """Exclusive use of the real basetemps, for one case."""
    with _exclusive_basetemps():
        yield _basetemp_guard(tmp_path_factory)


@pytest.fixture(scope="class")
def owned_basetemps_class(tmp_path_factory):
    """The same exclusivity, taken once for a whole class.

    BL-138 AP-3c WO-5. The lock is machine-global and every case under it spawns
    `pwsh`, so it is the suite's only strictly serial resource: measured from the
    gate timing store, `test_lane_exec.py` is 25.6% of the full run's node time
    on 1.3% of its nodes, and the lock-guarded subset alone is a ~42s floor that
    twelve workers cannot compress. A function-scoped acquisition pays an
    acquire/spin/release round-trip per case; class scope pays one per class per
    worker and holds it across the cases that need it back to back.

    Correctness is unchanged and, if anything, stricter: the guard is still
    evaluated per case, and no other worker can interleave a basetemp-owning
    case inside the hold. Deliberately NOT session-scoped: every worker would
    then want the lock for its whole session and they would deadlock on each
    other.
    """
    with _exclusive_basetemps():
        yield _basetemp_guard(tmp_path_factory)


# === the child is always PowerShell 7 ===

class TestChildEdition:
    def test_child_reports_psedition_core(self, lane):
        r = run_tool(_PWSH, lane, "$PSVersionTable.PSEdition")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "Core" in r.stdout

    def test_child_major_version_is_seven_or_higher(self, lane):
        r = run_tool(_PWSH, lane, "$PSVersionTable.PSVersion.Major")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        reported = [ln.strip() for ln in r.stdout.splitlines() if ln.strip().isdigit()]
        assert reported, r.stdout
        assert int(reported[-1]) >= 7

    def test_resolved_shell_path_and_version_are_reported(self, lane):
        r = run_tool(_PWSH, lane, "$PSVersionTable.PSEdition")
        line = shell_line(r)
        assert line is not None, r.stdout + r.stderr
        assert "pwsh" in line.lower()
        assert "(PowerShell 7" in line
        # An absolute path, not a bare command name resolved at spawn time.
        quoted = line[len("[*] Shell:"):].split("(PowerShell")[0].strip()
        assert Path(quoted).is_absolute()
        assert Path(quoted).is_file()


# === fail-closed: no silent downgrade to Windows PowerShell ===

class TestNoFallback:
    @pytest.mark.skipif(
        _WINDOWS_POWERSHELL is None,
        reason="needs a PowerShell that does not put its own $PSHOME on the child PATH",
    )
    def test_missing_pwsh_blocks_before_the_command(self, lane, tmp_path):
        """The DISCOVERY branch: no pwsh reachable at all, so `Get-Command pwsh`
        finds nothing and the run must block before the command.

        Launched from Windows PowerShell rather than from pwsh, and that is a
        measurement rather than a preference: pwsh prepends its own `$PSHOME` to
        the environment of every child it starts, so a child launched from pwsh
        resolves pwsh however thoroughly the parent strips PATH. This branch is
        therefore UNMEASURABLE FROM PWSH BY DESIGN, and Windows PowerShell is
        simply the shell a Windows host is guaranteed to have that does not do
        it.

        This is not a survival of the retired dual-edition matrix (BL-133 AP-4.7
        WO-2). PL ruling of record: that retirement covered the PLATFORM PROMISE
        -- the test matrix, the `powershell-5-1` manifest row, and governed
        observation -- and not the tools in the test kit. Windows PowerShell
        appears here as a MEASUREMENT INSTRUMENT, never as a supported platform
        and never as a launcher anything else is proven under; the case skips
        where the instrument is absent. The `-PowerShellPath` branch needs no
        such instrument and is proven separately by the two cases below.
        """
        sentinel = tmp_path / "ran.txt"
        stripped = os.pathsep.join(
            p for p in os.environ.get("PATH", "").split(os.pathsep)
            if p and not (Path(p) / "pwsh.exe").exists()
        )
        env = dict(os.environ)
        env["PATH"] = stripped
        # Launch with an absolute path so removing pwsh from PATH cannot also
        # remove the launcher itself.
        r = run_tool(_WINDOWS_POWERSHELL, lane, sentinel_command(sentinel), env=env)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists(), "the command ran despite no PowerShell 7"
        assert "(pwsh) not found" in r.stdout
        assert "fallback to Windows PowerShell" in r.stdout
        assert shell_line(r) is None

    @pytest.mark.skipif(_WINDOWS_POWERSHELL is None, reason="Windows PowerShell not installed")
    def test_override_pointing_at_windows_powershell_is_refused(self, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel),
                     "-PowerShellPath", _WINDOWS_POWERSHELL)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists(), "a non-7 override ran the command"
        assert "Not a usable PowerShell 7" in r.stdout

    def test_override_with_a_missing_file_blocks(self, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel),
                     "-PowerShellPath", str(tmp_path / "nowhere" / "pwsh.exe"))
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-PowerShellPath not found" in r.stdout


# === the wrapper's existing contract is untouched ===

# BL-147 AP-X X-1. The grandchild records its OWN pid: under a venv,
# sys.executable is a launcher, and the interpreter it starts is the process
# AP-5d saw survive Kill($true). Recording the launcher's pid instead lets
# Kill($true) pass the drill below.
_HUNG_CHILD = """
import subprocess, sys, time
subprocess.Popen([sys.executable, "-c",
                  "import os, pathlib, sys, time; "
                  "pathlib.Path(sys.argv[1]).write_text(str(os.getpid())); time.sleep(120)",
                  sys.argv[1]])
time.sleep(120)
"""


def _gone(pid, seconds=10.0):
    """Whether ``pid`` stops running within ``seconds``, asked of Windows."""
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = ctypes.c_void_p
    still_active = 259
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return True
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)) and code.value != still_active:
                return True
        finally:
            kernel32.CloseHandle(ctypes.c_void_p(handle))
        time.sleep(0.2)
    return False


class TestWrapperContract:
    def test_canonical_python_still_precedes_path_for_the_child(self, lane):
        r = run_tool(_PWSH, lane, "(Get-Command python).Source")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert os.path.normcase(str(_canonical_python(lane))) in os.path.normcase(r.stdout)

    def test_lane_binding_reaches_the_child(self, lane):
        r = run_tool(_PWSH, lane, "$env:PYTHONPATH")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert os.path.normcase(str(lane.resolve())) in os.path.normcase(r.stdout)

    @pytest.mark.parametrize("code", [0, 1, 3, 7])
    def test_child_exit_code_propagates_unchanged(self, lane, code):
        r = run_tool(_PWSH, lane, "exit %d" % code)
        assert r.returncode == code, r.stdout + r.stderr

    def test_provenance_failure_blocks_before_shell_resolution(self, lane, tmp_path):
        """Ordering is the contract: provenance gate, PATH binding, shell, child.
        A non-primary statement on a primary checkout fails provenance and never
        reaches shell resolution."""
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), "-NonPrimary")
        assert r.returncode == EXIT_PROVENANCE, r.stdout + r.stderr
        assert not sentinel.exists()
        assert shell_line(r) is None, "shell was resolved despite a provenance FAIL"
        assert "BLOCKED" in r.stdout
        assert ".git" in r.stdout

    def test_unlabeled_run_without_git_passes_preflight(self, lane, tmp_path):
        """No -Lane and no -NonPrimary states no lane kind. A root without
        .git still passes provenance, and the child runs."""
        shutil.rmtree(Path(lane) / ".git")
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel))
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert sentinel.is_file()
        assert "[*] Provenance: OK" in r.stdout

    def test_lane_one_rejects_a_git_entry_that_is_not_a_directory(self, lane, tmp_path):
        """-Lane 1 states a primary checkout. A .git that is not a directory
        fails provenance before the child runs."""
        as_linked_worktree(lane)
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), lane_no=1)
        assert r.returncode == EXIT_PROVENANCE, r.stdout + r.stderr
        assert not sentinel.exists()
        assert shell_line(r) is None
        assert "primary lane .git is not a directory" in r.stdout


# === the gate is declared, never defaulted ===

    def test_a_timed_out_child_is_killed_with_its_whole_tree(self, tmp_path):
        """BL-147 AP-X X-1. AP-5d F1 measured Process.Kill($true) leaving a venv
        launcher's interpreter alive. The wrapper's REAL bounded runner - its
        definitions lifted out of lane-exec.ps1 by the PowerShell parser - runs
        a venv-launched child that starts a venv-launched grandchild and hangs;
        the bound fires after two seconds and the grandchild interpreter is dead."""
        script = tmp_path / "hung.py"
        script.write_text(_HUNG_CHILD, encoding="utf-8")
        marker = tmp_path / "grandchild.pid"
        command = "; ".join([
            "$ErrorActionPreference = 'Stop'",
            f"$ast = [System.Management.Automation.Language.Parser]::ParseFile('{_TOOL.as_posix()}', [ref]$null, [ref]$null)",
            "$defs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] "
            "-and $n.Name -in @('Stop-ChildTree', 'Invoke-BoundedChild') }, $true)",
            "if (@($defs).Count -ne 2) { throw 'lane-exec.ps1 lost its bounded runner' }",
            "foreach ($d in $defs) { . ([scriptblock]::Create($d.Extent.Text)) }",
            (f"$run = Invoke-BoundedChild -FilePath '{Path(sys.executable).as_posix()}' "
             f"-Arguments @('{script.as_posix()}', '{marker.as_posix()}') -TimeoutSeconds 2 -Capture"),
            "Write-Output \"TIMEDOUT=$($run.TimedOut) CODE=$($run.ExitCode)\"",
        ])
        result = subprocess.run(
            [_PWSH, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command],
            capture_output=True, text=True, timeout=120,
        )
        text = result.stdout + result.stderr
        assert "TIMEDOUT=True CODE=-1" in text, text
        deadline = time.monotonic() + 10
        while not marker.is_file() and time.monotonic() < deadline:
            time.sleep(0.2)
        pid = int(marker.read_text(encoding="utf-8"))
        assert _gone(pid), f"grandchild {pid} survived the tree kill"


class TestGateDeclaration:
    def test_missing_gate_blocks(self, lane, tmp_path):
        """An omitted mandatory parameter must refuse rather than prompt: a
        wrapper that stopped for input would hang a gate instead of failing it."""
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), gate=None)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-Gate is mandatory" in r.stdout
        assert basetemp_reported(r) is None
        assert not provenance_ran(r)

    # A gate is matched case-insensitively and trimmed, so "notest " IS NoTest.
    # "T3" is the gate that exists in master.md but not here; "" is the empty
    # string a caller can pass, which is not the same as omitting the parameter.
    @pytest.mark.parametrize("gate", ["T3", ""])
    def test_unknown_gate_blocks(self, lane, gate, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), gate=gate)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-Gate" in r.stdout
        assert basetemp_reported(r) is None

    def test_lane_is_mandatory_for_a_test_gate(self, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), gate="T1")
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-Lane is mandatory" in r.stdout
        assert basetemp_reported(r) is None, "a basetemp was owned without a lane"

    # 3 is the deferred lane the rule is actually about; "one" proves a
    # non-numeric value is refused rather than crashing the parameter binding.
    @pytest.mark.parametrize("lane_no", [3, "one"])
    def test_lane_beyond_two_is_rejected(self, lane, lane_no, tmp_path):
        """Lane 3+ is deferred: it owns no basetemp, so it cannot be run."""
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel),
                     gate="T1", lane_no=lane_no)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "Allowed: 1 | 2" in r.stdout
        assert basetemp_reported(r) is None


class TestEvidencePlanCutover:
    @pytest.mark.parametrize("gate", ["T1", "T2"])
    def test_t1_t2_without_plan_fail_closed(self, lane, gate):
        args = [
            _PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(_TOOL), "-LaneRoot", str(lane),
            "-CanonicalPython", sys.executable, "-Gate", gate, "-Lane", "1",
        ]
        env = dict(os.environ)
        env.pop("PYTEST_ADDOPTS", None)
        # Make a premature close observable, rather than relying on an import error.
        env["PYTHONPATH"] = str(_TOOL.parent.parent)
        imported = subprocess.run(
            [sys.executable, "-B", "-c", "import os_devinfra.quality.gate_timing"],
            capture_output=True, text=True, env=env, check=True,
        )
        assert not imported.stderr, imported.stderr
        r = subprocess.run(args, capture_output=True, text=True, env=env)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "-EvidencePlanPath is mandatory" in r.stdout
        assert not provenance_ran(r)
        block = result_block(r)
        assert block["RUN_ID"].startswith("run:")
        assert block == {
            "RESULT": "BLOCKED", "EXIT_CODE": "2",
            "RUN_ID": block["RUN_ID"], "RECEIPT_PATH": "",
        }
        assert r.stdout.count("[*] Gate total:") == 1, r.stdout
        assert "ModuleNotFoundError" not in r.stdout + r.stderr
        assert "ImportError" not in r.stdout + r.stderr
        assert not (Path(tempfile.gettempdir()) / "gepetto-gate-timing").exists()

    @pytest.mark.parametrize("gate", ["T1", "T2"])
    def test_free_form_command_is_forbidden_for_t1_t2(self, lane, tmp_path, gate):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(
            _PWSH,
            lane,
            sentinel_command(sentinel),
            "-EvidencePlanPath", str(tmp_path / "plan.json"),
            "-BatchId", "batch:test",
            "-AttestationOutput", str(tmp_path / "receipt.json"),
            "-ExecutionOwner", "EX2/Codex",
            gate=gate,
            lane_no=1,
        )
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert f"-Command is forbidden for plan-bound {gate}" in r.stdout
        assert not provenance_ran(r)

    def test_t0_and_notest_cannot_claim_plan_bound_evidence(self, lane, tmp_path):
        for gate, lane_no in (("T0", 1), ("NoTest", None)):
            r = run_tool(
                _PWSH,
                lane,
                "exit 0",
                "-EvidencePlanPath", str(tmp_path / "plan.json"),
                gate=gate,
                lane_no=lane_no,
            )
            assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
            assert "Evidence parameters are forbidden" in r.stdout
            assert not provenance_ran(r)


# === D8: the run always states its own result ===

def result_block(result):
    """The D8 block as a dict, or None if the run never emitted one.

    Whitespace is normalized per line before matching: a console that hard-wraps
    a child's output at its width splits a marker across two lines, and that has
    cost half a day before now. Each D8 line is short enough to survive on its
    own, and this reader does not assume it.
    """
    fields = {}
    for raw in result.stdout.splitlines():
        line = " ".join(raw.split())
        for key in ("RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"):
            if line.startswith(key + "="):
                fields[key] = line[len(key) + 1:]
    return fields or None


# The block is machine-parsed - by the orchestrator and by `result_block` above -
# so the AP-11.5 colour on the RESULT line is only allowed to exist as console
# state. These are the bytes those readers already depend on, recorded against
# the uncoloured emitter and asserted unchanged.
_RECORDED_RESULT_LINE = {
    "PASS": b"RESULT=PASS",
    "FAIL": b"RESULT=FAIL",
    "BLOCKED": b"RESULT=BLOCKED",
    "ERROR": b"RESULT=ERROR",
}
# PowerShell 7 terminates a redirected host line with CRLF. Recorded rather than
# assumed: what this guards is that the block ends on a real newline, which an
# escape sequence appended to the line would not be.
_RECORDED_TERMINATORS = (b"\r\n",)
_ESCAPE = b"\x1b"


def recorded_block(verdict, exit_code, run_id, receipt=b""):
    """The four block lines, byte for byte, as they were before the colour."""
    return [
        _RECORDED_RESULT_LINE[verdict],
        b"EXIT_CODE=" + str(exit_code).encode("ascii"),
        b"RUN_ID=" + run_id,
        b"RECEIPT_PATH=" + receipt,
    ]


def assert_block_bytes(captured, verdict, exit_code, receipt=b""):
    """The captured run ends in exactly the recorded block and nothing else.

    RUN_ID is the one field read back out of the run -- it is a fresh guid per
    invocation and cannot be recorded -- and it is re-asserted in place, which
    still fails if the line is duplicated, reordered or decorated.
    """
    assert captured.returncode == exit_code, captured.stdout + captured.stderr
    assert _ESCAPE not in captured.stdout, ("ANSI in a parsed block", captured.stdout)
    assert captured.stdout.count(b"RESULT=") == 1, captured.stdout
    lines = captured.stdout.splitlines()
    run_id = next(
        line[len(b"RUN_ID="):] for line in lines if line.startswith(b"RUN_ID=")
    )
    assert lines[-4:] == recorded_block(verdict, exit_code, run_id, receipt), lines[-6:]
    assert captured.stdout.endswith(_RECORDED_TERMINATORS), captured.stdout[-16:]


class TestResultContract:
    """D8. Before this, the wrapper's last line was a *progress* line and the
    execution module printed nothing at all on PASS or FAIL - a silent exit 1
    was indistinguishable from a silent exit 0 unless you read $LASTEXITCODE."""

    def test_a_successful_run_ends_in_pass_with_a_run_id(self, lane):
        r = run_tool(_PWSH, lane, "python -V")
        block = result_block(r)
        assert block is not None, r.stdout + r.stderr
        assert block["RESULT"] == "PASS"
        assert block["EXIT_CODE"] == "0"
        assert block["RUN_ID"].startswith("run:")
        assert len(block["RUN_ID"]) > len("run:")
        assert r.returncode == EXIT_OK

    def test_a_failing_command_is_reported_as_fail_not_silence(self, lane):
        r = run_tool(_PWSH, lane, "exit 1")
        block = result_block(r)
        assert block is not None, r.stdout + r.stderr
        assert block["RESULT"] == "FAIL"
        assert block["EXIT_CODE"] == "1"
        assert r.returncode == 1

    def test_a_refusal_is_blocked_and_names_no_receipt(self, lane):
        # An argument refusal happens long before any provider could run, so a
        # receipt path here would point at a file that was never written.
        r = run_tool(_PWSH, lane, "python -V", gate="T0")
        block = result_block(r)
        assert block is not None, r.stdout + r.stderr
        assert block["RESULT"] == "BLOCKED"
        assert block["EXIT_CODE"] == "2"
        assert block["RECEIPT_PATH"] == ""
        assert r.returncode == EXIT_FATAL

    def test_the_block_is_the_last_thing_the_wrapper_says(self, lane):
        r = run_tool(_PWSH, lane, "python -V")
        lines = [ln for ln in (raw.strip() for raw in r.stdout.splitlines()) if ln]
        assert [ln.split("=")[0] for ln in lines[-4:]] == [
            "RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"
        ], r.stdout

    def test_the_captured_block_is_byte_identical(self, lane):
        """AP-11.5: the RESULT line renders coloured, and captures uncoloured.

        Colour is console state here, never bytes -- a `-ForegroundColor`
        rendering or a second `Write-Host` line would land in exactly this
        capture and break every reader of the block. Measured on the PASS, FAIL
        and BLOCKED paths, because each renders its own colour.
        """
        assert_block_bytes(run_tool_bytes(_PWSH, lane, "python -V"), "PASS", 0)
        assert_block_bytes(run_tool_bytes(_PWSH, lane, "exit 1"), "FAIL", 1)
        # An argument refusal: BLOCKED long before a child could run.
        assert_block_bytes(
            run_tool_bytes(_PWSH, lane, "python -V", gate="T0"),
            "BLOCKED", EXIT_FATAL,
        )

    def test_no_non_terminal_line_can_be_read_as_the_verdict(self, lane):
        """The live confusion this fixes: the provenance child printed a bare
        'PASS' immediately before a failing run ended, and it was read as the
        result twice."""
        r = run_tool(_PWSH, lane, "exit 1")
        lines = [" ".join(raw.split()) for raw in r.stdout.splitlines()]
        assert "[*] Provenance: OK" in lines, r.stdout
        verdict_words = {"PASS", "FAIL", "BLOCKED", "ERROR"}
        for line in lines[:-4]:
            assert line not in verdict_words, (line, r.stdout)


# === -Lane and -NonPrimary must name the same kind ===

    # BL-138 AP-6 WO-4. L4, the gate total, lives HERE rather than in a class
    # of its own: `dev.run_result_contract` is the Family that owns this class,
    # and its property already ends '...and no earlier line can be read as that
    # verdict'. A line printed immediately above the block is exactly that
    # property, so this is where it has to be proved.
    def test_the_gate_total_is_reported_above_the_block(self, lane):
        r = run_tool(_PWSH, lane, "python -V")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        lines = [ln for ln in (raw.strip() for raw in r.stdout.splitlines()) if ln]
        total = [ln for ln in lines if ln.startswith("[*] Gate total:")]
        assert len(total) == 1, r.stdout
        assert re.fullmatch(r"\[\*\] Gate total: \d+(?:\.\d+)? s", total[0]), total[0]
        # Above the block, never in it.
        assert lines.index(total[0]) < len(lines) - 4, r.stdout
        assert [ln.split("=")[0] for ln in lines[-4:]] == [
            "RESULT", "EXIT_CODE", "RUN_ID", "RECEIPT_PATH"
        ], r.stdout

    def test_a_blocked_run_still_exits_through_the_pinned_block(self, lane):
        """MUST 1. `Complete-Run` is reachable from the very first argument
        refusal, before the interpreter has been validated. The L4 emission is
        wrapped precisely so a refusal cannot die inside its own exit path --
        and this asserts the block is still byte-for-byte what it was.
        """
        captured = run_tool_bytes(_PWSH, lane, "python -V", gate="T0")
        assert_block_bytes(captured, "BLOCKED", EXIT_FATAL)
        assert b"[*] Gate total:" in captured.stdout

    def test_a_run_refused_before_the_lane_root_exists_still_blocks_cleanly(self):
        """The earliest refusal there is: the lane root itself is missing, so
        nothing downstream -- interpreter, shell, basetemp -- was ever resolved.
        """
        args = [
            _PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_TOOL),
            "-LaneRoot", str(_BASETEMP_ROOT / "lane-exec-no-such-root"),
            "-Gate", "T0", "-Lane", "1", "-Command", "python -V",
        ]
        env = dict(os.environ)
        env.pop("PYTEST_ADDOPTS", None)
        r = subprocess.run(args, capture_output=True, env=env)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert b"Lane root not found" in r.stdout
        assert_block_bytes(r, "BLOCKED", EXIT_FATAL)
        assert b"[*] Gate total:" in r.stdout



class TestLaneConsistency:
    """Both directions, because the rule is fail-closed both ways: a mislabelled
    run writes into the wrong lane's basetemp, which is the defect itself."""

    def test_lane_one_with_nonprimary_blocks(self, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel),
                     "-NonPrimary", gate="T1", lane_no=1)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-Lane 1 with -NonPrimary" in r.stdout
        assert basetemp_reported(r) is None, "lane 1's basetemp was touched"

    def test_lane_two_without_nonprimary_blocks(self, lane, tmp_path):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel),
                     gate="T1", lane_no=2)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert not sentinel.exists()
        assert "-Lane 2 without -NonPrimary" in r.stdout
        assert basetemp_reported(r) is None, "lane 2's basetemp was touched"


# === the wrapper owns the basetemp, separated per lane and privilege level ===

class TestBasetempOwnership:
    def test_map_is_applied_and_reaches_the_child(self, lane, owned_basetemps_class):
        """The real child receives the lane/privilege-owned, correctly quoted path."""
        expected = owned_basetemps_class(expected_basetemp("T0", 1))
        observation = lane / "child-basetemp.txt"
        command = f"[IO.File]::WriteAllText('{observation}', $env:PYTEST_ADDOPTS)"
        result = run_tool(_PWSH, lane, command, gate="T0", lane_no=1, addopts="   ")
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert basetemp_reported(result) == str(expected)
        assert shlex.split(observation.read_text()) == ["--basetemp=" + str(expected)]

    def test_the_owned_addopts_does_not_outlive_the_run(self, lane, owned_basetemps_class):
        """A second invocation in the same shell must not inherit the first's options."""
        owned_basetemps_class(expected_basetemp("T0", 1))
        script = (
            "& '{tool}' -LaneRoot '{lane}' -CanonicalPython '{py}' -BasetempRoot '{basetemp}' "
            "-Gate T0 -Lane 1 -Command 'exit 0'; "
            "Write-Host ('LEFTOVER=[' + $env:PYTEST_ADDOPTS + ']'); "
            "& '{tool}' -LaneRoot '{lane}' -CanonicalPython '{py}' -BasetempRoot '{basetemp}' "
            "-Gate T0 -Lane 1 -Command 'exit 0'; "
            "Write-Host ('SECOND=' + $LASTEXITCODE)"
        ).format(tool=_TOOL, lane=lane, py=sys.executable, basetemp=_BASETEMP_ROOT)
        env = dict(os.environ)
        env.pop("PYTEST_ADDOPTS", None)
        result = subprocess.run([_PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass",
                                 "-Command", script], capture_output=True, text=True, env=env)
        assert "LEFTOVER=[]" in result.stdout, result.stdout + result.stderr
        assert "SECOND=0" in result.stdout, result.stdout + result.stderr
        assert "Inherited PYTEST_ADDOPTS" not in result.stdout

    def test_a_passing_run_removes_its_leaf_and_a_failing_run_keeps_it(self, lane, owned_basetemps_class):
        """Observe lane 2's child options and the actual failure/success leaf effects."""
        as_linked_worktree(lane)
        target = owned_basetemps_class(expected_basetemp("T0", 2))
        observation = target / "child-options.txt"
        probe = "New-Item -ItemType Directory -Force -Path '%s' | Out-Null; [IO.File]::WriteAllText('%s', $env:PYTEST_ADDOPTS); exit %d"
        failed = run_tool(_PWSH, lane, probe % (target / "kept", observation, 1),
                          "-NonPrimary", gate="T0", lane_no=2)
        assert failed.returncode == 1, failed.stdout + failed.stderr
        assert (target / "kept").is_dir()
        assert shlex.split(observation.read_text()) == ["--basetemp=" + str(target)]
        passed = run_tool(_PWSH, lane, probe % (target / "gone", observation, 0),
                          "-NonPrimary", gate="T0", lane_no=2)
        assert passed.returncode == EXIT_OK, passed.stdout + passed.stderr
        assert not target.exists()

    def test_a_basetemp_that_cannot_be_removed_stops_the_run(self, lane, tmp_path, owned_basetemps_class):
        """An actual held file must block before provenance or any child mutation."""
        target = owned_basetemps_class(expected_basetemp("T0", 2))
        target.mkdir(parents=True, exist_ok=True)
        sentinel = tmp_path / "ran.txt"
        held = open(target / "held.txt", "w", encoding="utf-8")
        try:
            held.write("in use")
            held.flush()
            result = run_tool(_PWSH, lane, sentinel_command(sentinel),
                              "-NonPrimary", gate="T0", lane_no=2)
            assert result.returncode == EXIT_FATAL, result.stdout + result.stderr
            assert not sentinel.exists()
            assert "Basetemp removal failed" in result.stdout
            assert not provenance_ran(result)
            assert shell_line(result) is None
        finally:
            held.close()
            shutil.rmtree(target, ignore_errors=True)


# === no route lets the caller choose the basetemp ===

class TestBasetempCollisions:
    @pytest.mark.parametrize("override", ["command", "inherited"])
    def test_pytest_option_overrides_refuse_before_mutation(self, lane, tmp_path, owned_basetemps_class, override):
        """Caller and inherited overrides cannot touch the leaf or execute the child."""
        target = owned_basetemps_class(expected_basetemp("T0", 1))
        created = not target.exists()
        target.mkdir(parents=True, exist_ok=True)
        marker = target / "override-refusal-sentinel.txt"
        marker.write_text("untouched", encoding="utf-8")
        child = tmp_path / "ran.txt"
        command = (f'python -m pytest os_organism/M2 -q --basetemp="{tmp_path / "foreign"}"'
                   if override == "command" else sentinel_command(child))
        try:
            result = run_tool(_PWSH, lane, command, gate="T0", lane_no=1,
                              addopts="-q" if override == "inherited" else None)
            assert result.returncode == EXIT_FATAL, result.stdout + result.stderr
            assert marker.read_text(encoding="utf-8") == "untouched"
            assert not child.exists()
            assert basetemp_reported(result) is None
            assert not provenance_ran(result)
        finally:
            marker.unlink(missing_ok=True)
            if created:
                with contextlib.suppress(OSError):
                    target.rmdir()

    @pytest.mark.parametrize(
        "case", ["relative", "missing", "checkout", "junction", "tool_root", "bad_variable_beside_parameter"]
    )
    def test_an_unsafe_temp_root_refuses_before_any_write(self, lane, tmp_path, case):
        """BL-203: the wrapper's restatement of the one temp-root rule.

        The rule lives twice -- `temp_root.resolve_temp_root` and the wrapper's
        `Resolve-DevInfraTempRoot` -- so the wrapper half is driven for real: an
        explicit `-BasetempRoot` and, without it, `OS_DEVINFRA_TEMP_ROOT`
        are both honoured, a junction into a Git checkout is followed, and a bad
        variable refuses even beside a valid parameter (the children resolve
        from it). An unsafe value stops the run with one line before
        provenance, before the basetemp is named or removed, before the
        command. Values come from tmp_path only; no real root is touched.
        """
        import _winapi

        child = tmp_path / "ran.txt"
        args, env = _tool_invocation(_PWSH, lane, sentinel_command(child), gate="T0", lane_no=1)
        at = args.index("-BasetempRoot")
        checkout = tmp_path / "checkout"
        (checkout / ".git").mkdir(parents=True)
        (checkout / "tmp").mkdir()
        # The default self-test basetemp lies inside this checkout; there the
        # tool-root check speaks first, wherever the fake checkout is.
        in_checkout = "lies inside the " + (
            "DevInfra tool root" if TOOL_ROOT in tmp_path.resolve().parents
            else f"Git checkout '{checkout}'"
        )
        missing = tmp_path / "missing"
        variable = "OS_DEVINFRA_TEMP_ROOT"
        if case == "relative":
            args[at + 1] = "relative-temp-root"
            reason = "-BasetempRoot 'relative-temp-root' is not an absolute path"
        elif case == "missing":
            del args[at:at + 2]
            env[variable] = str(missing)
            reason = f"{variable} '{missing}' is not an existing directory"
        elif case == "checkout":
            args[at + 1] = str(checkout / "tmp")
            reason = f"-BasetempRoot '{checkout / 'tmp'}' {in_checkout}"
        elif case == "junction":
            link = tmp_path / "link"
            _winapi.CreateJunction(str(checkout / "tmp"), str(link))
            del args[at:at + 2]
            env[variable] = str(link)
            reason = f"{variable} '{link}' {in_checkout}"
        elif case == "tool_root":
            args[at + 1] = str(TOOL_ROOT / "docs")
            reason = f"-BasetempRoot '{TOOL_ROOT / 'docs'}' lies inside the DevInfra tool root"
        else:
            env[variable] = "relative-variable"
            reason = f"{variable} 'relative-variable' is not an absolute path"
        result = subprocess.run(args, capture_output=True, text=True, env=env)
        assert result.returncode == EXIT_FATAL, result.stdout + result.stderr
        assert f"[BLOCKED] TEMP_ROOT_REFUSED: {reason}" in result.stdout, result.stdout
        assert basetemp_reported(result) is None
        assert not provenance_ran(result)
        assert not child.exists()
        assert not missing.exists()
        assert sorted(entry.name for entry in (checkout / "tmp").iterdir()) == []


# === the T0 parallel policy: the wrapper owns PYTEST_ADDOPTS ===

class TestT0ParallelPolicy:
    """Protect raw command integrity and the distinct plan-bound execution route."""

    def test_the_caller_command_is_never_rewritten(self, lane, owned_basetemps_class):
        expected = owned_basetemps_class(expected_basetemp("T0", 1))
        observation = lane / "caller-command.txt"
        text = "python -m pytest os_organism/M2 -q"
        command = f"[IO.File]::WriteAllText('{observation}', '{text}')"
        result = run_tool(_PWSH, lane, command, gate="T0", lane_no=1)
        assert result.returncode == EXIT_OK, result.stdout + result.stderr
        assert observation.read_text() == text
        assert shlex.split(addopts_reported(result))[0] == "--basetemp=" + str(expected)

    def test_t1_and_t2_are_untouched_by_the_policy(self, lane, tmp_path, owned_basetemps_class):
        """A real planned T1 receipt must not be replaced by the raw T0 route."""
        from os_devinfra.quality import ExecutionReceipt, validate_plan_satisfaction
        from tests.catalog_fixture import wrapper_dispatch_catalog
        expected = owned_basetemps_class(expected_basetemp("T1", 1))
        plan, plan_path = make_plan(lane, tmp_path)
        output = tmp_path / "receipt.json"
        result = run_plan_tool(_PWSH, lane, plan_path, plan.batches[0].id, output)
        assert not [line for line in result.stdout.splitlines() if line.startswith("[*] T0 ")]
        assert shlex.split(addopts_reported(result)) == ["--basetemp=" + str(expected), "-n", "auto"], result.stdout
        if _ELEVATED:
            assert result.returncode == EXIT_FATAL, result.stdout + result.stderr
            assert not output.exists()
        else:
            assert result.returncode == EXIT_OK, result.stdout + result.stderr
            # E1: no history -> the floor decision, one bound on each side.
            assert ("(provider bound 3600 s, floor 3600 s (no comparable history); "
                    "child bound 4500 s)") in result.stdout, result.stdout
            receipt = ExecutionReceipt.from_dict(json.loads(output.read_text(encoding="utf-8")))
            assert receipt.provider_result.passed
            # The real dispatch must still close its own run and receipt sidecars.
            import sqlite3
            from os_devinfra.quality.gate_timing import store_path

            block = result_block(result)
            assert block["RESULT"] == "PASS"
            assert Path(block["RECEIPT_PATH"]) == output.resolve()
            total = re.findall(r"^\[\*\] Gate total: (\d+(?:\.\d+)?) s$", result.stdout, re.MULTILINE)
            assert len(total) == 1, result.stdout
            seconds = float(total[0])
            # BL-206 AP-A3: the decision, the batch row and the close all used the
            # one store resolved from the lane (its Git common dir), not the temp root.
            assert "(no comparable history)" in result.stdout
            assert not (Path(tempfile.gettempdir()) / "gepetto-gate-timing").exists()
            with contextlib.closing(sqlite3.connect(store_path(lane).as_uri() + "?mode=ro", uri=True)) as connection:
                row = connection.execute(
                    "SELECT r.gate_seconds, b.receipt_digest FROM run r JOIN batch_run b"
                    " ON b.run_id=r.run_id WHERE r.run_id=? AND b.batch_id=?",
                    (block["RUN_ID"], receipt.batch_id),
                ).fetchone()
            assert row == (seconds, receipt.receipt_digest)
            sidecar = json.loads(output.with_suffix(".timing.json").read_text(encoding="utf-8"))
            assert sidecar["run_id"] == block["RUN_ID"]
            assert sidecar["receipt_digest"] == receipt.receipt_digest
            assert sidecar["gate_us"] == round(seconds * 1_000_000)
            closure = json.loads(output.with_suffix(".closure.json").read_text(encoding="utf-8"))
            assert closure["totals"]["gate_us"] == sidecar["gate_us"]
            assert [batch["batch_id"] for batch in closure["batches"]] == [receipt.batch_id]
            validate_plan_satisfaction(plan=plan, catalog=wrapper_dispatch_catalog(plan.batches[0].required_context),
                                      receipts=(receipt,), fresh_source_identity=collect_development_changeset(lane, plan.catalog_digest).development_identity)


_ACCELERATED_TIMEOUTS = (
    '_TIMEOUTS["provider:pytest-family"] = TimeoutRule("provider:pytest-family", 1.0, 3.0, "accelerated")\n'
    '_TIMEOUTS["batch:child_overhead"] = TimeoutRule("batch:child_overhead", 3.0, 0.0, "accelerated")\n'
)
_REFUSING_CATALOG = (
    "def candidate_catalog(required_context, *_candidate):\n"
    "    import sys\n"
    "    from .identity import ContractError\n"
    "    if '--timeout-decision' in sys.argv:\n"
    "        raise ContractError('drill refusal before receipt publication')\n"
    "    return representative_catalog(required_context)\n"
)
_SLOW_PROVIDER_TIMEOUTS = (
    '_TIMEOUTS["provider:pytest-family"] = TimeoutRule("provider:pytest-family", 2.0, 3.0, "accelerated")\n'
    '_TIMEOUTS["batch:child_overhead"] = TimeoutRule("batch:child_overhead", 90.0, 0.0, "accelerated")\n'
)
_HANGING_CATALOG = (
    "def candidate_catalog(required_context, *_candidate):\n"
    "    import time\n"
    "    time.sleep(120)\n"
    "    return representative_catalog(required_context)\n"
)


@pytest.mark.skipif(_ELEVATED, reason="the plan-bound T1 route refuses an elevated runner")
class TestBatchTimeoutDecision:
    """E1 at the wrapper boundary: one decision bounds both sides, a failed
    decision runs nothing, and a killed executor is never credited a receipt."""

    def test_a_batch_without_a_decision_runs_nothing_and_claims_no_receipt(self, lane, tmp_path):
        plan, plan_path = make_plan(lane, tmp_path)
        output = tmp_path / "receipt.json"
        output.write_text("stale receipt of an earlier run\n", encoding="utf-8")
        result = run_plan_tool(_PWSH, lane, plan_path, "batch:" + "0" * 20, output)
        assert "TIMEOUT_DECISION_REFUSED" in result.stdout, result.stdout + result.stderr
        assert "nothing was executed" in result.stdout
        assert "Running authorized ProviderBatch" not in result.stdout
        block = result_block(result)
        assert block["RESULT"] == "BLOCKED" and block["RECEIPT_PATH"] == ""
        assert output.read_text(encoding="utf-8") == "stale receipt of an earlier run\n"

    def test_a_refusal_before_publication_does_not_claim_the_file_already_there(self, lane, tmp_path):
        """X-7f F1: the executor returns normally but refuses before publishing; a
        file left at the output path by an earlier run is not this run's receipt."""
        plan, plan_path = make_plan(lane, tmp_path, export_patches={
            "os_devinfra/quality/catalog.py": _REFUSING_CATALOG,
        })
        output = tmp_path / "receipt.json"
        output.write_text("stale receipt of an earlier run\n", encoding="utf-8")
        result = run_plan_tool(_PWSH, lane, plan_path, plan.batches[0].id, output)
        text = result.stdout + result.stderr
        assert "drill refusal before receipt publication" in text, text
        assert "was not published by this invocation" in text, text
        block = result_block(result)
        assert block["RESULT"] == "BLOCKED" and block["RECEIPT_PATH"] == ""
        assert output.read_text(encoding="utf-8") == "stale receipt of an earlier run\n"

    def test_a_provider_timeout_receipt_replacing_an_old_file_is_claimed(self, lane, tmp_path):
        """X-7f F1, the legitimate case: the provider hits its decided bound, the
        executor publishes a BLOCKED receipt over an older file and returns. That
        receipt is this run's and is named; closure still runs."""
        plan, plan_path = make_plan(lane, tmp_path, oracle_body="    import time\n    time.sleep(60)\n",
                                    export_patches={"os_devinfra/quality/execution.py": _SLOW_PROVIDER_TIMEOUTS})
        output = tmp_path / "receipt.json"
        output.write_text("stale receipt of an earlier run\n", encoding="utf-8")
        result = run_plan_tool(_PWSH, lane, plan_path, plan.batches[0].id, output)
        text = result.stdout + result.stderr
        assert "(provider bound 2 s, floor 2 s (no comparable history); child bound 92 s)" in text, text
        block = result_block(result)
        assert block["RESULT"] == "BLOCKED", text
        assert Path(block["RECEIPT_PATH"]) == output.resolve(), text
        from os_devinfra.quality import ExecutionReceipt

        receipt = ExecutionReceipt.from_dict(json.loads(output.read_text(encoding="utf-8")))
        assert receipt.batch_id == plan.batches[0].id
        assert "provider timeout after 2 s" in receipt.provider_result.detail
        sidecar = json.loads(output.with_suffix(".timing.json").read_text(encoding="utf-8"))
        assert sidecar["run_id"] == block["RUN_ID"], "a returned child keeps its timing closure"

    def test_the_child_bound_kills_a_hung_executor_and_names_no_receipt(self, lane, tmp_path):
        plan, plan_path = make_plan(lane, tmp_path, export_patches={
            "os_devinfra/quality/execution.py": _ACCELERATED_TIMEOUTS,
            "os_devinfra/quality/catalog.py": _HANGING_CATALOG,
        })
        output = tmp_path / "receipt.json"
        output.write_text("stale receipt of an earlier run\n", encoding="utf-8")
        started = time.monotonic()
        result = run_plan_tool(_PWSH, lane, plan_path, plan.batches[0].id, output)
        elapsed = time.monotonic() - started
        text = result.stdout + result.stderr
        assert "(provider bound 1 s, floor 1 s (no comparable history); child bound 4 s)" in text, text
        assert "exceeded its child bound 4 s; process tree killed, no receipt" in text, text
        block = result_block(result)
        assert block["RESULT"] == "BLOCKED" and block["RECEIPT_PATH"] == ""
        assert output.read_text(encoding="utf-8") == "stale receipt of an earlier run\n"
        assert elapsed < 100, "the hung executor outlived its child bound"


# === NoTest is a declaration, and it is guarded only against obvious misuse ===

class TestNoTestDeclaration:
    # Three distinct shapes the detection has to recognise: the token mid-string,
    # a path-qualified executable at the start, and the token at end-of-string.
    @pytest.mark.parametrize("command", [
        "python -m pytest os_organism\\M2 -q",
        ".venv\\Scripts\\pytest.exe os_organism\\EC",
        "python -m pytest",
    ])
    def test_obvious_pytest_invocations_are_refused(self, lane, command):
        r = run_tool(_PWSH, lane, command, gate="NoTest")
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "looks like a pytest invocation" in r.stdout
        assert not provenance_ran(r)

    def test_a_path_that_merely_contains_pytest_is_not_an_invocation(self, lane,
                                                                     tmp_path):
        """The misuse check must not fire on basetemp-shaped paths - every run
        of this suite writes to one."""
        sentinel = tmp_path / "pytest-exec-lane-9" / "ran.txt"
        sentinel.parent.mkdir(parents=True, exist_ok=True)
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), gate="NoTest")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert sentinel.exists()

    def test_notest_owns_no_basetemp(self, lane):
        r = run_tool(_PWSH, lane, "$env:PYTEST_ADDOPTS", gate="NoTest")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert basetemp_reported(r) is None
        assert addopts_reported(r) is None



# === BL-206 AP-A1: the gate environment, restated for T0 ===

_GATE_INSTANCE_VARIABLES = (
    "OS_ORGANISM_INSTANCE_DIR", "OS_ORGANISM_ROOT", "GEPETTO_INSTANCE_DIR", "GEPETTO_ROOT",
)
#: Set as a value in every case; no wrapper line may repeat it.
_GATE_VALUE = "gate-environment-value-never-printed"
_GATE_OBSERVED = ("GEPETTO_ROOT", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0",
                  "GIT_CONFIG_KEY_1", "GIT_CONFIG_VALUE_1")


def _gate_environment(**extra):
    """The suite's environment with the case's variables, and only those."""
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in _GATE_INSTANCE_VARIABLES and not key.upper().startswith("GIT_CONFIG_")}
    env.update(extra)
    return env


def _observe_environment(path):
    """A -Command recording what the child really received, null for absent."""
    names = ", ".join(f"'{name}'" for name in _GATE_OBSERVED)
    return ("$seen = [ordered]@{}; "
            f"foreach ($name in @({names})) {{ $seen[$name] = [Environment]::GetEnvironmentVariable($name) }}; "
            f"[IO.File]::WriteAllText('{path}', ($seen | ConvertTo-Json -Compress))")


class TestGateEnvironment:
    """T0 runs a caller command, so no admitting interpreter stands between the
    caller's environment and Product code: the wrapper's restatement of
    `gate_environment` is the only fence. Python's own entry points and the full
    validation table are proven in tests/quality/test_gate_environment.py."""

    @pytest.mark.parametrize("extra, named", [
        ({"GEPETTO_ROOT": _GATE_VALUE}, "GEPETTO_ROOT: instance/root variable is set"),
        ({"GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.autocrlf",
          "GIT_CONFIG_VALUE_0": _GATE_VALUE}, "GIT_CONFIG_KEY_1: missing (index 1 of 2)"),
    ], ids=["instance_variable", "malformed_git_config"])
    def test_t0_refuses_before_anything_runs_and_names_no_value(self, lane, tmp_path, extra, named):
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), gate="T0", lane_no=1,
                     env=_gate_environment(**extra))
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "GATE_ENVIRONMENT_REFUSED (T0)" in r.stdout and named in r.stdout
        from os_devinfra.quality.gate_environment import REFUSAL_REMEDY

        # The same claim as every Python entry point, split over the Block lines.
        assert all(sentence in r.stdout for sentence in REFUSAL_REMEDY.replace(" Clear", "\nClear").splitlines())
        assert _GATE_VALUE not in r.stdout + r.stderr
        assert not sentinel.exists()
        assert basetemp_reported(r) is None and not provenance_ran(r)
        assert result_block(r)["RECEIPT_PATH"] == ""

    @pytest.mark.parametrize("gate, extra", [
        # Git accepts all of it: a signed, space-led count, an empty VALUE and a
        # subsection holding characters no section or name may.
        ("T0", {"GIT_CONFIG_COUNT": " +2", "GIT_CONFIG_KEY_0": "Gate-Env.Sub Section_1.name-2",
                "GIT_CONFIG_VALUE_0": "", "GIT_CONFIG_KEY_1": "core.autocrlf",
                "GIT_CONFIG_VALUE_1": _GATE_VALUE}),
        # NoTest is not a gate run: neither class refuses it.
        ("NoTest", {"GEPETTO_ROOT": _GATE_VALUE, "GIT_CONFIG_COUNT": "x"}),
    ], ids=["t0_valid_git_config", "notest_unaffected"])
    def test_an_admitted_environment_reaches_the_command_unchanged(self, lane, tmp_path, owned_basetemps,
                                                                   gate, extra):
        if gate == "T0":
            owned_basetemps(expected_basetemp("T0", 1))
        observed = tmp_path / "observed.json"
        r = run_tool(_PWSH, lane, _observe_environment(observed), gate=gate,
                     lane_no=1 if gate == "T0" else None, env=_gate_environment(**extra))
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "GATE_ENVIRONMENT_REFUSED" not in r.stdout
        seen = json.loads(observed.read_text(encoding="utf-8-sig"))
        assert seen == {name: extra.get(name) for name in _GATE_OBSERVED}



class TestBoundedTestOutput:
    def test_success_output_is_private_and_command_still_runs(self, lane, owned_basetemps):
        as_linked_worktree(lane)
        owned_basetemps(expected_basetemp("T0", 2))
        marker = lane / "executed.txt"
        r = run_tool(_PWSH, lane,
                     f"[IO.File]::WriteAllText('{marker}', 'done'); Write-Output ('RAW_' * 10000)",
                     *("-NonPrimary",), gate="T0", lane_no=2)
        assert r.returncode == 0 and marker.read_text() == "done"
        assert "RAW_RAW_" not in r.stdout
        assert len(r.stdout) < 4096
        assert r.stdout.count("RESULT=PASS") == 1

    def test_failure_excerpt_cannot_forge_terminal_result(self, lane, owned_basetemps):
        as_linked_worktree(lane)
        owned_basetemps(expected_basetemp("T0", 2))
        r = run_tool(_PWSH, lane, "Write-Output ('RESULT' + '=PASS'); 1..80 | % { 'x' * 500 }; exit 1",
                     *("-NonPrimary",), gate="T0", lane_no=2)
        assert r.returncode == 1
        assert [line for line in r.stdout.splitlines() if line.startswith("RESULT=")] == ["RESULT=FAIL"]
        excerpt = [line for line in r.stdout.splitlines() if line.startswith('| ')]
        assert len(excerpt) <= 20 and len('\n'.join(excerpt).encode()) <= 4096

    def test_failure_excerpt_is_the_tail_and_the_full_output_is_kept(self, lane, owned_basetemps):
        """BL-147 AP-5 (PL R4): pytest prints its verdict LAST, so the excerpt is
        the tail -- never the header -- and the whole output stays on disk in the
        leaf, which a failing run retains."""
        as_linked_worktree(lane)
        target = owned_basetemps(expected_basetemp("T0", 2))
        r = run_tool(_PWSH, lane,
                     "Write-Output 'HEADER-LINE'; 1..60 | % { \"line $_\" }; "
                     "Write-Output 'LAST-LINE'; exit 1",
                     *("-NonPrimary",), gate="T0", lane_no=2)
        assert r.returncode == 1, r.stdout + r.stderr
        excerpt = [line for line in r.stdout.splitlines() if line.startswith('| ')]
        assert any("LAST-LINE" in line for line in excerpt), r.stdout
        assert not any("HEADER-LINE" in line for line in excerpt), r.stdout
        log = target / "t0-output.log"
        assert log.is_file(), r.stdout
        text = log.read_text(encoding="utf-8")
        assert "HEADER-LINE" in text and "LAST-LINE" in text
