from tests.process_support import install_fixture_interpreters, install_tool_export, TOOL_ROOT, product_pythonpath, seed_product, hook_source
from tests.product_reference import reference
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

from gepetto_devinfra.quality import (
    ExecutionContext,
    PrivilegeLevel,
    collect_development_changeset,
    plan_development,
    representative_catalog,
)
from gepetto_devinfra.quality.planner import ConsumerMap

#: The Families every `.py` change selects (see `make_plan`): the consumer-map
#: parity (BL-147 AP-4 WO-4-C) and the ENV-registration scan (BL-168 F168-21).
CONSUMER_MAP_PARITY = "dev.consumer_map_parity"
DIRECT_ENV_REGISTRATION = "config.direct_env_registration"

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TOOL = _REPO_ROOT / "tools" / "lane-exec.ps1"

# PowerShell 7 is the only supported interpreter, for the wrapper and for the
# child alike (PL SYSTEM DECISION 2026-08-24, BL-133 AP-4.7). The wrapper used to
# be proven runnable from Windows PowerShell 5.1 as well; that dual-launcher axis
# is retired, and `_PWSH` is now both the launcher and the asserted child.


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
# Gepetto from here, so the disposable tree must carry the production modules
# those paths load, including execution's member-coverage import closure.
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

EXIT_OK, EXIT_PROVENANCE, EXIT_FATAL = 0, 1, 2


def _canonical_python(lane):
    return Path(lane).parent / 'primary/.venv/Scripts/python.exe'


@pytest.fixture
def lane(tmp_path):
    """A disposable lane root that passes provenance."""
    root = tmp_path / "lane"
    seed_product(root)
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


def make_plan(lane, tmp_path, *, serialized=False, bootstrap_only=False):
    """Create a real bounded T1 plan for a disposable dirty repository."""
    # BL-147 AP-4 WO-4-C (PL R3). Every `.py` change also selects the
    # consumer-map parity Family, and since BL-168 F168-21 the ENV-registration
    # scan; the mirror carries neither's oracles. A passing stub stands at each
    # of their selectors, as `drill_harness` plants one for Full pytest -- named
    # after the node a node selector names, so the selector still collects. The
    # mirror carries no consumer map either, so the plan is made the way the
    # mirrored planner itself would make it: with the map unavailable.
    from tests.catalog_fixture import wrapper_dispatch_catalog
    if not bootstrap_only:
        oracle=lane/'Gepetto/tests/test_wrapper_dispatch.py'
        oracle.parent.mkdir(parents=True,exist_ok=True)
        oracle.write_text('def test_dispatch():\n    assert True\n',encoding='utf-8')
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
        shutil.copytree(TOOL_ROOT/'gepetto_devinfra',source/'gepetto_devinfra',ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(TOOL_ROOT/'tools',source/'tools',ignore=shutil.ignore_patterns('bin'))
        (source/'tools/bin').mkdir()
        shutil.copy2(TOOL_ROOT/'tools/bin/manifest.toml',source/'tools/bin/manifest.toml')
        model=wrapper_dispatch_catalog(ExecutionContext('1','wt',PrivilegeLevel.STANDARD,'py','EX2/Codex',False))
        family=model.families[0]
        with (source/'gepetto_devinfra/quality/catalog.py').open('a',encoding='utf-8') as stream:
            stream.write('\nfrom .repository_policy import RepositorySelector\n')
            stream.write(f'_dispatch_family = {family.to_dict()!r}\n_dispatch_rows = {[r.to_dict() for r in model.repository_selectors]!r}\n')
            stream.write("def representative_catalog(required_context):\n    return EvidenceCatalog(2,(EvidenceFamily.from_dict(_dispatch_family),),(ProviderContext('pytest',required_context),),(),repository_selectors=tuple(RepositorySelector.from_dict(r) for r in _dispatch_rows))\n")
    install_dispatch_export(lane,source)
    provenance = lane / "Gepetto/E3/devtools/provenance.py"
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


def test_override_selects_the_given_executable(lane):
    r = run_tool(_PWSH, lane, "$PSVersionTable.PSEdition",
                 "-PowerShellPath", _PWSH)
    assert r.returncode == EXIT_OK, r.stdout + r.stderr
    line = shell_line(r)
    assert line is not None and _PWSH in line, line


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
        A lane that fails provenance must never reach the shell resolution."""
        (lane / ".venv").mkdir()          # forbidden for a non-primary lane (D23)
        sentinel = tmp_path / "ran.txt"
        r = run_tool(_PWSH, lane, sentinel_command(sentinel), "-NonPrimary")
        assert r.returncode == EXIT_PROVENANCE, r.stdout + r.stderr
        assert not sentinel.exists()
        assert shell_line(r) is None, "shell was resolved despite a provenance FAIL"
        assert "BLOCKED" in r.stdout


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
        r = subprocess.run(args, capture_output=True, text=True, env=env)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "-EvidencePlanPath is mandatory" in r.stdout
        assert not provenance_ran(r)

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

    @pytest.mark.parametrize("serialized", [False, True])
    def test_standard_t1_executes_and_elevated_t1_refuses_standard_batch(
        self, lane, tmp_path, owned_basetemps, serialized
    ):
        expected = owned_basetemps(expected_basetemp("T1", 1))
        plan, plan_path = make_plan(lane, tmp_path, serialized=serialized)
        output = tmp_path / "receipt.json"
        extra = ("-Serialized",) if serialized else ()
        r = run_plan_tool(
            _PWSH, lane, plan_path, plan.batches[0].id, output, *extra
        )
        assert "found in sys.modules" not in r.stderr
        assert basetemp_reported(r) == str(expected)
        expected_addopts = ["--basetemp=" + str(expected)]
        if not serialized:
            expected_addopts += ["-n", "auto"]
        assert shlex.split(addopts_reported(r)) == expected_addopts
        if _ELEVATED:
            assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
            assert "actual execution context does not match required batch context" in r.stderr
            assert not output.exists()
        else:
            assert r.returncode == EXIT_OK, r.stdout + r.stderr
            assert output.is_file()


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


# === -Lane labels, -NonPrimary is the checked property, and they must agree ===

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
    # Raw caller-selected execution belongs only to T0. Plan-bound tests above
    # prove the T1/T2 execution basetemp and xdist/serial policy.
    @pytest.mark.parametrize("gate,lane_no", [
        ("T0", 1), ("T0", 2),
    ])
    def test_map_is_applied_and_reaches_the_child(self, lane, gate, lane_no,
                                                  owned_basetemps_class):
        """Gate, lane and privilege level decide the basetemp, and the child is
        TOLD which one.

        The child's PYTEST_ADDOPTS is read back through shlex the way pytest
        itself reads it: pytest splits that variable in POSIX mode, where an
        unquoted D:\\Temp\\... would lose its separators entirely.
        """
        expected = owned_basetemps_class(expected_basetemp(gate, lane_no))
        other_privilege = expected_basetemp(gate, lane_no, elevated=not _ELEVATED)
        extra = ("-NonPrimary",) if lane_no == 2 else ()
        observation = lane / "child-basetemp.txt"
        command = f"[IO.File]::WriteAllText('{observation}', $env:PYTEST_ADDOPTS)"
        r = run_tool(_PWSH, lane, command, *extra,
                     gate=gate, lane_no=lane_no)
        assert r.returncode == EXIT_OK, r.stdout + r.stderr

        assert basetemp_reported(r) == str(expected), r.stdout
        # The separation itself: the other privilege level's run of this very
        # case cannot land in the directory this one just claimed.
        assert str(other_privilege) != str(expected)
        assert basetemp_reported(r) != str(other_privilege)

        assert observation.is_file(), "the child never recorded PYTEST_ADDOPTS"
        expected_addopts = ["--basetemp=" + str(expected)]
        assert shlex.split(observation.read_text()) == expected_addopts

    def test_the_owned_addopts_does_not_outlive_the_run(
        self, lane, owned_basetemps_class
    ):
        """Invoked in-process the wrapper writes into the CALLER's environment,
        so a value left behind would make the caller's next run look like a
        bypass and be refused. Two runs from one shell have to work."""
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
        r = subprocess.run(
            [_PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-Command", script],
            capture_output=True, text=True, env=env,
        )
        assert "LEFTOVER=[]" in r.stdout, r.stdout + r.stderr
        assert "SECOND=0" in r.stdout, r.stdout + r.stderr
        assert "Inherited PYTEST_ADDOPTS" not in r.stdout

    def test_a_passing_run_removes_its_leaf_and_a_failing_run_keeps_it(
        self, lane, owned_basetemps_class
    ):
        """BL-147 AP-4 WO-4-D (PL R3). The leaf is TRANSIENT on PASS -- removed
        at gate close by its producer -- and RETAINED_ON_FAIL with N=1: the
        failing run's own leaf stays for diagnosis until the next same-leaf run
        removes it before starting."""
        target = owned_basetemps_class(expected_basetemp("T0", 2))
        probe = "New-Item -ItemType Directory -Force -Path '%s' | Out-Null; exit %d"
        failed = run_tool(_PWSH, lane, probe % (target / "kept", 1),
                          "-NonPrimary", gate="T0", lane_no=2)
        assert failed.returncode != EXIT_OK, failed.stdout + failed.stderr
        assert (target / "kept").is_dir(), "a failing run's leaf is retained"
        passed = run_tool(_PWSH, lane, probe % (target / "gone", 0),
                          "-NonPrimary", gate="T0", lane_no=2)
        assert passed.returncode == EXIT_OK, passed.stdout + passed.stderr
        assert not target.exists(), "a passing run's leaf is removed at gate close"

    def test_a_basetemp_that_cannot_be_removed_stops_the_run(self, lane, tmp_path,
                                                             owned_basetemps_class):
        """Removal is a precondition, not a courtesy: if the directory survives,
        the run stops before provenance rather than inheriting somebody's state.
        An open handle is the reproducible stand-in for a directory this caller
        cannot delete."""
        target = owned_basetemps_class(expected_basetemp("T0", 2))
        target.mkdir(parents=True, exist_ok=True)
        sentinel = tmp_path / "ran.txt"
        held = open(target / "held.txt", "w", encoding="utf-8")
        try:
            held.write("in use")
            held.flush()
            r = run_tool(_PWSH, lane, sentinel_command(sentinel),
                         "-NonPrimary", gate="T0", lane_no=2)
            assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
            assert not sentinel.exists()
            assert "Basetemp removal failed" in r.stdout
            assert not provenance_ran(r), "removal must be settled before provenance"
            assert shell_line(r) is None
        finally:
            held.close()
            shutil.rmtree(target, ignore_errors=True)


# === no route lets the caller choose the basetemp ===

class TestBasetempCollisions:
    def test_every_execution_context_owns_a_distinct_basetemp(self):
        """BL-138. No two (gate, lane, privilege) triples may share a leaf.

        Section 5 of the wrapper DELETES the leaf it is given, so two contexts
        that share one are two runs that delete each other's tmp tree. T1 and T2
        shared `pytest-exec-lane-<Lane>` until this AP, which is why the
        plan-bound T1 case had to skip rather than run whenever the suite itself
        was executing under T1 or T2 of lane 1.
        """
        triples = [
            (gate, lane_no, elevated)
            for gate in ("T0", "T1", "T2")
            for lane_no in (1, 2)
            for elevated in (False, True)
        ]
        leaves = {
            triple: expected_basetemp(triple[0], triple[1], elevated=triple[2])
            for triple in triples
        }
        assert len(set(leaves.values())) == len(triples), leaves

    @pytest.mark.parametrize("lane_no", [1, 2])
    def test_t1_and_t2_of_one_lane_are_separate_leaves(self, lane_no):
        """The specific collision this AP removed, named rather than implied."""
        t1 = expected_basetemp("T1", lane_no)
        t2 = expected_basetemp("T2", lane_no)
        assert t1 != t2
        assert t1.name == "pytest-exec-t1-lane-%d%s" % (
            lane_no, "-elevated" if _ELEVATED else "",
        )
        assert t2.name == "pytest-exec-t2-lane-%d%s" % (
            lane_no, "-elevated" if _ELEVATED else "",
        )

    @pytest.mark.parametrize("lane_no", [1, 2])
    def test_t0_keeps_its_own_unchanged_leaf(self, lane_no):
        """T0 is scoped, not plan-bound, and this AP does not move it."""
        scoped = expected_basetemp("T0", lane_no)
        assert scoped.name == "pytest-scoped-lane-%d%s" % (
            lane_no, "-elevated" if _ELEVATED else "",
        )
        assert scoped != expected_basetemp("T1", lane_no)
        assert scoped != expected_basetemp("T2", lane_no)

    def test_basetemp_in_command_is_rejected(self, lane):
        """A CLI --basetemp beats PYTEST_ADDOPTS, so it is refused, not merged."""
        r = run_tool(_PWSH, lane,
                     "python -m pytest Gepetto\\M2 -q --basetemp=D:\\Temp\\elsewhere",
                     gate="T0", lane_no=1)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "--basetemp in -Command" in r.stdout
        assert basetemp_reported(r) is None, "rejected too late - the basetemp was touched"
        assert not provenance_ran(r)

    @pytest.mark.parametrize("option", ["-n auto", "--numprocesses=2"])
    def test_t1_rejects_commands_even_when_they_name_xdist(self, lane, option):
        r = run_tool(
            _PWSH,
            lane,
            f"python -m pytest Gepetto\\M2 -q {option}",
            gate="T1",
            lane_no=1,
        )
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "-Command is forbidden for plan-bound T1" in r.stdout
        assert basetemp_reported(r) is None
        assert not provenance_ran(r)

    # One value that names a basetemp and one that does not: the rule is that
    # ANY inherited value is refused, and only the second param can prove it.
    @pytest.mark.parametrize("inherited", ['--basetemp="D:\\Temp\\elsewhere"', "-q"])
    def test_inherited_pytest_addopts_is_rejected(self, lane, inherited):
        r = run_tool(_PWSH, lane, "$env:PYTEST_ADDOPTS",
                     gate="T0", lane_no=1, addopts=inherited)
        assert r.returncode == EXIT_FATAL, r.stdout + r.stderr
        assert "Inherited PYTEST_ADDOPTS" in r.stdout
        assert basetemp_reported(r) is None
        assert not provenance_ran(r)

    def test_whitespace_inherited_pytest_addopts_is_not_a_collision(self, lane,
                                                                    owned_basetemps):
        """The mirror image of the rule above: over-blocking here would refuse
        runs that carry nothing at all."""
        expected = owned_basetemps(expected_basetemp("T0", 1))
        r = run_tool(_PWSH, lane, "$env:PYTEST_ADDOPTS",
                     gate="T0", lane_no=1, addopts="   ")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert basetemp_reported(r) == str(expected)




# === the T0 parallel policy: the wrapper owns PYTEST_ADDOPTS ===

class TestT0ParallelPolicy:
    """BL-138 AP-3c WO-5, undoing the AP-6 WO-4 workaround.

    These twelve cases were written as their own class and then moved INTO
    `TestBasetempCollisions` for one reason: registering a Family meant a
    `catalog_*.py` edit, and that edit costs a full CATALOG_CHANGE sweep the
    WO could not afford. The cost was that
    `dev.basetemp_privilege_isolation` -- whose property is *gate basetemps
    are isolated by lane and privilege and cannot be caller-selected or
    reused dirty* -- also attested whether the wrapper appends `-n auto`,
    which that sentence does not name. That is finding F138-07.

    AP-3c pays for one catalog acceptance anyway, so the workaround is
    undone: the cases are back in their own class, owned by
    `dev.t0_parallel_policy`, and each Family attests only what its property
    says. The subject is unchanged -- the wrapper OWNS `PYTEST_ADDOPTS` for
    T0, decides parallel or serial from the command it is given, states the
    reason, and never rewrites the caller's string.

    The basetemp refusals stay in `TestBasetempCollisions`: a `--basetemp` in
    `-Command`, an inherited `PYTEST_ADDOPTS`, and the T1 xdist refusal are
    collision rules, not policy ones.
    """

    # `#` makes the rest of the command a PowerShell comment, so the child
    # prints the owned PYTEST_ADDOPTS and never actually spawns pytest -- the
    # decision reads the string either way, and the suite stays fast.
    @staticmethod
    def _command(pytest_text):
        return "$env:PYTEST_ADDOPTS # " + pytest_text

    @pytest.mark.parametrize("pytest_text,parallel,reason", [
        # Whole trees: worth twelve workers.
        ("python -m pytest Gepetto/M2 -q", True, "a directory"),
        ("python -m pytest a.py b.py", True, "2 paths"),
        ("python -m pytest -q", True, "whole rootdir"),
        ("python -m pytest -q -k 'not slow'", True, "whole rootdir"),
        # One thing: xdist's worker startup costs more than it saves.
        ("python -m pytest Gepetto/M2/tests/test_profiles.py -q", False, "a single file"),
        ("python -m pytest Gepetto/M2/tests/x.py::TestX::test_y", False, "a single node id"),
        # The caller has already spoken. An explicit policy is a decision, not
        # an omission, and is never second-guessed.
        ("python -m pytest Gepetto/M2 -q -n 2", False, "already states its own xdist policy"),
        ("python -m pytest Gepetto/M2 --numprocesses=4", False, "already states its own xdist policy"),
        ("python -m pytest Gepetto/M2 -p no:xdist", False, "already states its own xdist policy"),
        # Not pytest at all: the variable is irrelevant, and claiming otherwise
        # would be a misleading line.
        ("python -V", False, "not a pytest command"),
    ])
    def test_the_decision_and_the_exact_addopts_token_list(
        self, lane, owned_basetemps_class, pytest_text, parallel, reason,
    ):
        expected = owned_basetemps_class(expected_basetemp("T0", 1))
        observation = lane / "child-addopts.txt"
        command = f"[IO.File]::WriteAllText('{observation}', $env:PYTEST_ADDOPTS) # " + pytest_text
        r = run_tool(
            _PWSH, lane, command, gate="T0", lane_no=1,
        )
        assert r.returncode == EXIT_OK, r.stdout + r.stderr

        announced = [
            ln.strip() for ln in r.stdout.splitlines()
            if ln.strip().startswith("[*] T0 ")
        ]
        assert len(announced) == 1, r.stdout
        assert ("parallel" if parallel else "serial") in announced[0], announced[0]
        assert reason in announced[0], announced[0]

        # The pin, extended: the exact tokens, as pytest itself would split them.
        tokens = ["--basetemp=" + str(expected)]
        if parallel:
            tokens += ["-n", "auto"]
        assert shlex.split(addopts_reported(r)) == tokens, r.stdout

        # And the child really received them -- the wrapper's own line is a
        # claim, the child's echo is the fact.
        assert observation.is_file(), "the child never recorded PYTEST_ADDOPTS"
        assert shlex.split(observation.read_text()) == tokens
        assert not any(ln.strip().startswith("--basetemp=") for ln in r.stdout.splitlines())

    def test_the_caller_command_is_never_rewritten(self, lane, owned_basetemps_class):
        """The rule that predates D12 and survives it: the wrapper adds to the
        variable it owns and never to the caller's string."""
        owned_basetemps_class(expected_basetemp("T0", 1))
        text = "python -m pytest Gepetto/M2 -q"
        r = run_tool(_PWSH, lane, "Write-Host 'CMD=' # " + text, gate="T0", lane_no=1)
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        running = [ln for ln in r.stdout.splitlines() if ln.startswith("[*] Running:")]
        assert running and running[0].endswith("Write-Host 'CMD=' # " + text), running
        assert "-n auto" not in running[0]

    def test_t1_and_t2_are_untouched_by_the_policy(self, lane, tmp_path,
                                                   owned_basetemps_class):
        """T1/T2 forbid -Command outright, so their xdist policy still has
        exactly one authority and the T0 decision can never reach them."""
        expected = owned_basetemps_class(expected_basetemp("T1", 1))
        plan, plan_path = make_plan(lane, tmp_path)
        r = run_plan_tool(
            _PWSH, lane, plan_path, plan.batches[0].id, tmp_path / "receipt.json",
        )
        assert not [ln for ln in r.stdout.splitlines() if ln.startswith("[*] T0 ")]
        assert shlex.split(addopts_reported(r)) == [
            "--basetemp=" + str(expected), "-n", "auto",
        ], r.stdout


# === NoTest is a declaration, and it is guarded only against obvious misuse ===

class TestNoTestDeclaration:
    # Three distinct shapes the detection has to recognise: the token mid-string,
    # a path-qualified executable at the start, and the token at end-of-string.
    @pytest.mark.parametrize("command", [
        "python -m pytest Gepetto\\M2 -q",
        ".venv\\Scripts\\pytest.exe Gepetto\\EC",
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



class TestBoundedTestOutput:
    def test_success_output_is_private_and_command_still_runs(self, lane, owned_basetemps):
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

    def test_semantic_status_colors(self):
        for name in ("lane-exec.ps1", "dev-lanes.core.ps1", "dev-lanes.integrate.ps1"):
            for line in (_REPO_ROOT / "tools" / name).read_text(encoding="utf-8").splitlines():
                if "Write-Host" not in line or "-ForegroundColor" not in line:
                    continue
                if any(label in line for label in ("[BLOCK]", "[BLOCKED]", "[FATAL]", "VERIFY FAILED")):
                    assert "-ForegroundColor Red" in line, line
                elif "[OK]" in line or "Provenance: OK" in line:
                    assert "-ForegroundColor Green" in line, line
                elif "[WARN]" in line:
                    assert "-ForegroundColor Yellow" in line, line

