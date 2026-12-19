"""World environment admission: a batch runs only on worlds the candidate's Verify accepts.

Every batch that runs a Product interpreter (`PYTEST_FAMILY_PROVIDERS`) asks the
candidate's own `tools/Invoke-EnvironmentProvision.ps1 -Action Verify` about the
Root world, plus the dependency world of a world batch (`WORLD_PROVIDERS`): once
before its provider starts and once after the provider exits. There is no second
comparison here; the verdict is Verify's.

The checked environment is the one the batch executes. Verify is given
`-RepoRoot <the interpreter's own root>` (`environment_root`): the directory
holding the `.venv` of the canonical interpreter. That is the root the provider
binding derives every executed interpreter from (`worlds.resolve_product_world`:
`anchor = canonical.parents[2]`, world interpreter `anchor/<world root>/.venv`),
and Verify's own layout (`Get-WorldLayout`) derives the same paths from it.

Refusals, both fail-closed:

- `WORLD_ENV_UNSYNCED`: Verify ran and reported a selected world BLOCKED.
- `WORLD_ENV_CHECK_UNAVAILABLE`: no verdict could be read -- the script or
  PowerShell is missing, the call could not start or timed out, or its output is
  incomplete, inconsistent or not in the guaranteed form.

The parser reads only the lines Verify guarantees (its FACT_SHEET, "Output and
exit codes"): `WORLD=<world> RESULT=<PASS|BLOCKED> ROOT=<root> PYTHON=<python>
PIN=<pin> LOCK=sha256:<hex> INSTALLED=<verdict> REASON=<text>`, then
`RESULT=<PASS|BLOCKED>` and `EXIT_CODE=<n>` as the last two of them, or
`REFUSED: <reason>`. Every other line is ignored, and `REASON` text is only
quoted, never interpreted.

A world is admitted only on complete positive evidence (`judge_world_line`):
the line is complete, names the root Verify was asked about and the interpreter
the batch executes in that world, and, for PASS, carries the pin it checked, the
lock digest and `INSTALLED=conforms`. A line that lacks any of this is
`WORLD_ENV_CHECK_UNAVAILABLE`; only a complete line on which Verify itself says
BLOCKED is `WORLD_ENV_UNSYNCED`.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .identity import ContractError
from .member_coverage import PYTEST_FAMILY_PROVIDERS
from .worlds import (
    _VENV_INTERPRETERS,
    ROOT_WORLD,
    WORLD_PROVIDERS,
    WORLD_ROOTS,
    world_interpreter,
)

WORLD_ENV_UNSYNCED = "WORLD_ENV_UNSYNCED"
WORLD_ENV_CHECK_UNAVAILABLE = "WORLD_ENV_CHECK_UNAVAILABLE"
#: The candidate's Verify entry point, relative to the candidate root.
VERIFY_SCRIPT = "tools/Invoke-EnvironmentProvision.ps1"
#: DevInfra world -> Verify's `-Worlds` name. Every world a batch can run in.
VERIFY_WORLD_NAMES: dict[str, str] = {ROOT_WORLD: "Root", "assessment": "Assessment"}
#: Verify prints its world lines in this order whatever `-Worlds` order is given.
VERIFY_WORLD_ORDER: tuple[str, ...] = ("Root", "Device", "Assessment")
#: The bound of one Verify call. Measured at 1.2-1.4 s per world on a lane.
VERIFY_TIMEOUT_SECONDS = 120.0

_WORLD_HEAD = re.compile(r"WORLD=(?P<world>\S+) RESULT=(?P<result>\S+) ROOT=(?P<rest>.*)\Z")
#: What follows `PYTHON=<python> ` on a complete world line. ROOT and PYTHON may
#: hold spaces, so they are compared as the expected paths, never split on.
_WORLD_TAIL = re.compile(
    r"PIN=(?P<pin>\S+) LOCK=(?P<lock>sha256:[0-9a-f]{64}|-) INSTALLED=(?P<installed>\S+) REASON=(?P<reason>.+)\Z"
)
#: The observer's verdict for an installed set that matches its lock.
CONFORMS = "conforms"
_GUARANTEED = ("WORLD=", "RESULT=", "EXIT_CODE=", "REFUSED:")


def checked_worlds(provider: str) -> tuple[str, ...]:
    """The DevInfra worlds Verify must accept for a batch of `provider`; () when none."""
    if provider not in PYTEST_FAMILY_PROVIDERS:
        return ()
    world = WORLD_PROVIDERS.get(provider)
    return (ROOT_WORLD,) if world is None else (ROOT_WORLD, world)


def environment_root(canonical_python: Path) -> Path:
    """The root whose `.venv` the canonical interpreter is: what Verify checks."""
    python = Path(canonical_python)
    tail = tuple(part.lower() for part in python.parts[-3:])
    if tail not in {tuple(part.lower() for part in shape) for shape in _VENV_INTERPRETERS}:
        raise ContractError(
            f"{WORLD_ENV_CHECK_UNAVAILABLE}: the canonical interpreter {python} is not a "
            "root .venv interpreter, so no world environment can be named for Verify"
        )
    return python.parents[2]


@dataclass(frozen=True, slots=True)
class WorldEnvironmentCheck:
    """One batch's Verify call, made twice: `check("before")` and `check("after")`."""

    candidate_root: Path
    environment_root: Path
    worlds: tuple[str, ...]
    powershell: Path
    timeout_seconds: float = VERIFY_TIMEOUT_SECONDS
    #: The root interpreter the batch executes; None derives the root `.venv`'s.
    root_interpreter: Path | None = None

    def __call__(self, moment: str) -> float:
        """Run Verify; return its wall seconds, or raise the refusal."""
        return verify_world_environment(self, moment)


def world_environment_check(
    provider: str, candidate_root: Path, canonical_python: Path, powershell: Path,
) -> WorldEnvironmentCheck | None:
    """The check a batch of `provider` needs, or None for a batch that runs no Python."""
    worlds = checked_worlds(provider)
    if not worlds:
        return None
    unnamed = sorted(set(worlds) - set(VERIFY_WORLD_NAMES))
    if unnamed or set(WORLD_ROOTS) - set(VERIFY_WORLD_NAMES):
        raise ContractError(f"{WORLD_ENV_CHECK_UNAVAILABLE}: no Verify world name for {unnamed}")
    return WorldEnvironmentCheck(
        candidate_root=Path(candidate_root),
        environment_root=environment_root(canonical_python),
        worlds=worlds,
        powershell=Path(powershell),
        timeout_seconds=VERIFY_TIMEOUT_SECONDS,
        root_interpreter=Path(canonical_python),
    )


def executed_interpreter(check: WorldEnvironmentCheck, world: str) -> Path:
    """The interpreter a batch executes in `world`: the root one, or the world's
    `.venv` beside it (`worlds.world_interpreter`, as `measure_world_identity`)."""
    root = check.root_interpreter or Path(check.environment_root, *_VENV_INTERPRETERS[0])
    return root if world == ROOT_WORLD else world_interpreter(root, world)


def _same_path(text: str, path: Path) -> bool:
    return os.path.normcase(os.path.normpath(text)) == os.path.normcase(os.path.normpath(str(path)))


def _unavailable(moment: str, detail: str) -> ContractError:
    return ContractError(f"{WORLD_ENV_CHECK_UNAVAILABLE}: {moment} the batch: {detail}")


def verify_argv(check: WorldEnvironmentCheck) -> tuple[str, ...]:
    names = [VERIFY_WORLD_NAMES[world] for world in check.worlds]
    return (
        str(check.powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
        "-File", str(Path(check.candidate_root) / VERIFY_SCRIPT),
        "-RepoRoot", str(check.environment_root), "-Action", "Verify", "-Worlds", ",".join(names),
    )


def _end_tree(process: subprocess.Popen[bytes], tree) -> str:
    """End the Verify child and everything it started.

    `taskkill /T` first, while the child is still alive: it walks the parent
    chain, which also reaches what a packaged (WindowsApps) pwsh starts outside
    every job of its starter. The child's job object then takes anything left in
    it, including a process whose parent already exited.
    """
    ended = []
    if os.name == "nt":
        try:
            subprocess.run(("taskkill", "/T", "/F", "/PID", str(process.pid)),
                           capture_output=True, timeout=60, check=False)
            ended.append("taskkill /T /F")
        except (OSError, subprocess.TimeoutExpired):
            pass
    ended.append(tree.kill())
    try:
        process.wait(timeout=60)
    except subprocess.TimeoutExpired:
        ended.append("child still running")
    return ", ".join(ended)


def verify_world_environment(check: WorldEnvironmentCheck, moment: str) -> float:
    script = Path(check.candidate_root) / VERIFY_SCRIPT
    if not script.is_file():
        raise _unavailable(moment, f"the candidate has no Verify script: {script}")
    if not Path(check.powershell).is_file():
        raise _unavailable(moment, f"PowerShell is missing: {check.powershell}")
    started = time.monotonic()
    try:
        work = Path(tempfile.mkdtemp(prefix="os-devinfra-world-env-"))
    except OSError as error:
        raise _unavailable(moment, f"no private temporary directory for Verify: {error}") from error
    try:
        # Verify's own temporary directory (`[IO.Path]::GetTempPath()`) lands in
        # this private one: outside the lane and outside the batch state bracket.
        temp = work / "temp"
        try:
            temp.mkdir()
        except OSError as error:
            raise _unavailable(moment, f"no private temporary directory for Verify: {error}") from error
        environment = dict(os.environ, TEMP=str(temp), TMP=str(temp))
        out_path, err_path = work / "stdout", work / "stderr"
        try:
            with open(out_path, "wb") as out, open(err_path, "wb") as err:
                process = subprocess.Popen(
                    verify_argv(check), cwd=work, env=environment,
                    stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                )
        except OSError as error:
            raise _unavailable(moment, f"Verify could not start: {error}") from error
        from .execution import _ProcessTree

        tree = _ProcessTree(process)
        try:
            returncode = process.wait(timeout=check.timeout_seconds)
        except subprocess.TimeoutExpired:
            ended = _end_tree(process, tree)
            raise _unavailable(
                moment, f"Verify did not answer within {check.timeout_seconds:.0f} s; "
                f"its process tree was ended ({ended})",
            ) from None
        finally:
            tree.close()
        try:
            text = out_path.read_bytes().decode("utf-8", errors="replace")
        except OSError as error:
            raise _unavailable(moment, f"Verify's output could not be read: {error}") from error
    finally:
        shutil.rmtree(work, ignore_errors=True)
    judge_verify_output(text, returncode, check, moment)
    return time.monotonic() - started


def judge_verify_output(
    text: str, returncode: int, check: WorldEnvironmentCheck, moment: str,
) -> None:
    """Refuse unless Verify's guaranteed lines say every selected world passed."""
    where = f"Verify -RepoRoot {check.environment_root}"
    lines = [line.rstrip("\r") for line in text.split("\n")]
    contract = [line for line in lines if line.startswith(_GUARANTEED)]
    summaries = [line for line in contract if line.startswith("RESULT=")]
    codes = [line for line in contract if line.startswith("EXIT_CODE=")]
    if len(summaries) != 1 or len(codes) != 1 or contract[-2:] != [summaries[0], codes[0]]:
        raise _unavailable(moment, f"{where} gave incomplete output (exit {returncode}): "
                                   "no closing RESULT= and EXIT_CODE= lines")
    summary, code = summaries[0][len("RESULT="):], codes[0][len("EXIT_CODE="):]
    if summary not in ("PASS", "BLOCKED") or not code.isdigit():
        raise _unavailable(moment, f"{where} gave an unknown result: RESULT={summary} EXIT_CODE={code}")
    if int(code) != returncode:
        raise _unavailable(moment, f"{where} printed EXIT_CODE={code} but exited {returncode}")
    refused = [line for line in contract if line.startswith("REFUSED:")]
    if refused:
        raise _unavailable(moment, f"{where} refused the invocation: {refused[0][len('REFUSED:'):].strip()}")
    rows = []
    for line in contract:
        if not line.startswith("WORLD="):
            continue
        match = _WORLD_HEAD.match(line)
        if match is None or match["result"] not in ("PASS", "BLOCKED"):
            raise _unavailable(moment, f"{where} gave a world line that is not in the guaranteed form")
        rows.append((match["world"], match["result"], match["rest"]))
    wanted = {VERIFY_WORLD_NAMES[world]: world for world in check.worlds}
    expected = [name for name in VERIFY_WORLD_ORDER if name in wanted]
    if [world for world, _result, _rest in rows] != expected:
        raise _unavailable(moment, f"{where} reported worlds "
                                   f"{[world for world, _result, _rest in rows]}, not {expected}")
    rows = [(world, result, judge_world_line(world, result, rest, wanted[world], check, moment))
            for world, result, rest in rows]
    blocked = [(world, reason) for world, result, reason in rows if result == "BLOCKED"]
    if (summary == "PASS") != (not blocked) or (code == "0") != (not blocked):
        raise _unavailable(moment, f"{where} is inconsistent: RESULT={summary} EXIT_CODE={code} "
                                   f"with {len(blocked)} blocked world(s)")
    if blocked:
        raise ContractError(f"{WORLD_ENV_UNSYNCED}: {moment} the batch: {where}: " + "; ".join(
            f"{world} BLOCKED: {reason}" for world, reason in blocked))


def judge_world_line(
    name: str, result: str, rest: str, world: str, check: WorldEnvironmentCheck, moment: str,
) -> str:
    """One world line's evidence after `ROOT=`; returns its REASON.

    Per field: ROOT must be the root Verify was asked about and PYTHON the
    interpreter the batch executes in that world (compared as paths, case-
    insensitively); PIN, LOCK, INSTALLED and REASON must all be present. A PASS
    must also carry a real pin and lock digest (`-` is Verify's "not read") and
    `INSTALLED=conforms`. Any shortfall is UNAVAILABLE: the line does not prove
    the world. A complete BLOCKED line is Verify's own verdict and is returned
    for the UNSYNCED refusal.
    """
    where = f"Verify -RepoRoot {check.environment_root}: {name}"
    python = executed_interpreter(check, world)
    root_text, separator, after_root = rest.partition(" PYTHON=")
    if not separator:
        raise _unavailable(moment, f"{where} gave a truncated world line (nothing after ROOT=)")
    if not _same_path(root_text, check.environment_root):
        raise _unavailable(moment, f"{where} reported ROOT={root_text}, not the root asked about")
    python_text, separator, tail = after_root.partition(" PIN=")
    if not separator:
        raise _unavailable(moment, f"{where} gave a truncated world line (nothing after PYTHON=)")
    if not _same_path(python_text, python):
        raise _unavailable(moment, f"{where} reported PYTHON={python_text}, not the executed {python}")
    fields = _WORLD_TAIL.match("PIN=" + tail)
    if fields is None:
        raise _unavailable(moment, f"{where} gave a world line without complete PIN, LOCK, INSTALLED "
                                   "and REASON fields")
    if result == "PASS":
        missing = [f"{key.upper()}={fields[key]}" for key, bad in (
            ("pin", fields["pin"] == "-"), ("lock", fields["lock"] == "-"),
            ("installed", fields["installed"] != CONFORMS), ("reason", fields["reason"] == "-"),
        ) if bad]
        if missing:
            raise _unavailable(moment, f"{where} is inconsistent: RESULT=PASS without positive evidence ("
                               + ", ".join(missing) + ")")
    return fields["reason"]
