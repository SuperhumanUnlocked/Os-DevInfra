"""World environment admission (BL-206 AP-B6, F206-15): no batch passes on a world Verify refuses.

The gates call the candidate's `tools/Invoke-EnvironmentProvision.ps1 -Action
Verify` through the PowerShell they were given, before a Python batch's provider
starts and again after it exits. These cases run a real PowerShell against a
stand-in script whose answer each case writes, through both CLIs (T1/T2
`execution._cli`, T3 `integration._cli execute`) and the T1/T2 executor; the
output contract itself is pinned against the bound Product's real script.
"""
from __future__ import annotations

import ctypes
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_devinfra.quality import ContractError, execution as execution_module
from os_devinfra.quality import integration as integration_module
from os_devinfra.quality import world_environment
from os_devinfra.quality.contracts import ProviderOutcome
from os_devinfra.quality.execution import (
    STATE_TEMP_ROOTS,
    ExecutionReceipt,
    validate_plan_satisfaction,
)
from os_devinfra.quality.member_coverage import write_covering_trace_from_argv
from os_devinfra.quality.world_environment import (
    WORLD_ENV_CHECK_UNAVAILABLE,
    WORLD_ENV_UNSYNCED,
    WorldEnvironmentCheck,
    environment_root,
    judge_verify_output,
    world_environment_check,
)
from os_devinfra.quality.worlds import WORLD_ROOTS, world_interpreter
from tests.catalog_support import offline_catalog
from tests.quality.test_quality_execution import execute, plan_for
from tests.quality.test_quality_execution import catalog  # noqa: F401 - the fixture
from tests.quality.test_quality_integration import T3_RUN_ARGS, cli_base
from tests.quality.test_quality_integration import (
    TestProductionBundleCLI as _ProductionBundleCLI,
)

REAL_VERIFY = world_environment.verify_world_environment
POWERSHELL = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="no PowerShell 7 on PATH")

#: Verify's complete world lines, as the real script prints them (`<ROOT>` is the
#: `-RepoRoot` asked about; the stand-in fills it in, `at()` does for the parser).
LOCK = "sha256:" + "fe" * 32
ROOT_PYTHON = "PYTHON=<ROOT>\\.venv\\Scripts\\python.exe"
ASSESSMENT_PYTHON = "PYTHON=<ROOT>\\os_organism\\E3\\assessment\\.venv\\Scripts\\python.exe"
ROOT_PASS = f"WORLD=Root RESULT=PASS ROOT=<ROOT> {ROOT_PYTHON} PIN=3.14.10 LOCK={LOCK} INSTALLED=conforms REASON=Verify passed"
ROOT_DRIFT = (f"WORLD=Root RESULT=BLOCKED ROOT=<ROOT> {ROOT_PYTHON} PIN=3.14.10 LOCK={LOCK} INSTALLED=violates "
              "REASON=observer: environment violates: 1 mismatched: cloudpickle expected 3.1.3, installed 3.1.2")
ASSESSMENT_PASS = ROOT_PASS.replace("WORLD=Root", "WORLD=Assessment").replace(ROOT_PYTHON, ASSESSMENT_PYTHON)
ASSESSMENT_DRIFT = ROOT_DRIFT.replace("WORLD=Root", "WORLD=Assessment").replace(ROOT_PYTHON, ASSESSMENT_PYTHON)
PASSED = (0, ROOT_PASS, "RESULT=PASS", "EXIT_CODE=0")
DRIFTED = (2, ROOT_DRIFT, "RESULT=BLOCKED", "EXIT_CODE=2")

#: The stand-in Verify: records each call (`-RepoRoot`, `-Action`, `-Worlds`,
#: TEMP, PID), then answers `answer-<n>.txt` (else `answer.txt`): first line the
#: exit code, or `hang` to start a child that never ends and wait for it.
#: `<ROOT>` in an answer line becomes the `-RepoRoot` it was given.
STAND_IN = r"""param([string]$RepoRoot, [string]$Action, [string]$Worlds)
$dir = '{dir}'
$n = @(Get-ChildItem -LiteralPath $dir -Filter 'call-*.txt').Count + 1
[IO.File]::WriteAllText((Join-Path $dir "call-$n.txt"), "$RepoRoot`n$Action`n$Worlds`n$env:TEMP`n$PID")
$answer = Join-Path $dir "answer-$n.txt"
if (-not (Test-Path -LiteralPath $answer)) {{ $answer = Join-Path $dir 'answer.txt' }}
$lines = @([IO.File]::ReadAllLines($answer))
if ($lines[0] -eq 'hang') {{
    $child = Start-Process -FilePath '{python}' -ArgumentList (Join-Path $dir 'sleep.py') -PassThru -NoNewWindow
    [IO.File]::WriteAllText((Join-Path $dir 'child.pid'), "$($child.Id)")
    $child.WaitForExit()
}}
foreach ($line in $lines | Select-Object -Skip 1) {{ [Console]::Out.WriteLine($line.Replace('<ROOT>', $RepoRoot)) }}
exit [int]$lines[0]
"""


class StandIn:
    """A candidate root carrying the stand-in Verify, and the answers it gives."""

    def __init__(self, candidate: Path, answers: Path):
        self.candidate, self.answers = candidate, answers
        answers.mkdir(parents=True, exist_ok=True)
        (answers / "sleep.py").write_text("import time\ntime.sleep(600)\n", encoding="utf-8")
        script = candidate / world_environment.VERIFY_SCRIPT
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(STAND_IN.format(dir=answers, python=sys.executable), encoding="utf-8")

    def answer(self, *answer, call=None):
        name = "answer.txt" if call is None else f"answer-{call}.txt"
        (self.answers / name).write_text("\n".join(str(item) for item in answer) + "\n", encoding="utf-8")

    def calls(self):
        return [self.answers.joinpath(f"call-{n}.txt").read_text(encoding="utf-8").split("\n")
                for n in range(1, len(list(self.answers.glob("call-*.txt"))) + 1)]


def _alive(pid: int) -> bool:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x00100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED
    if not handle:
        return False
    try:
        return kernel32.WaitForSingleObject(ctypes.c_void_p(handle), 0) != 0  # WAIT_OBJECT_0
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


# --- the guaranteed output, judged ------------------------------------------

BOTH = WorldEnvironmentCheck(Path(r"D:\lane"), Path(r"D:\lane"), ("root", "assessment"), Path("pwsh.exe"))
NOISE = "WARNING: free text a profile or module might print; RESULT is not at the line start"


def at(root, *lines):
    return tuple(line.replace("<ROOT>", str(root)) for line in lines)


@pytest.mark.parametrize(("lines", "returncode", "code", "text"), [
    pytest.param((NOISE, ROOT_PASS, NOISE, ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0"), 0, None, "",
                 id="conforming, other lines ignored"),
    pytest.param((ROOT_PASS, ASSESSMENT_DRIFT, "RESULT=BLOCKED", "EXIT_CODE=2"), 2, WORLD_ENV_UNSYNCED,
                 "Assessment BLOCKED: observer: environment violates", id="a blocked world"),
    pytest.param(("REFUSED: -RepoRoot is not a lane root", "RESULT=BLOCKED", "EXIT_CODE=2"), 2,
                 WORLD_ENV_CHECK_UNAVAILABLE, "refused the invocation", id="refused invocation"),
    pytest.param((ROOT_PASS, ASSESSMENT_PASS, "RESULT=PASS"), 0, WORLD_ENV_CHECK_UNAVAILABLE,
                 "incomplete output", id="no EXIT_CODE"),
    pytest.param((ROOT_PASS, ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0", ROOT_PASS), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "incomplete output", id="summary not last"),
    pytest.param((ROOT_PASS, ASSESSMENT_PASS, "RESULT=MAYBE", "EXIT_CODE=0"), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "unknown result", id="unknown summary"),
    pytest.param((ROOT_PASS, ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0"), 1,
                 WORLD_ENV_CHECK_UNAVAILABLE, "but exited 1", id="exit differs from EXIT_CODE"),
    pytest.param((ROOT_PASS, "RESULT=PASS", "EXIT_CODE=0"), 0, WORLD_ENV_CHECK_UNAVAILABLE,
                 "not ['Root', 'Assessment']", id="a world missing"),
    pytest.param(("WORLD=Root RESULT=PASS", ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0"), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "not in the guaranteed form", id="malformed world line"),
    pytest.param((ROOT_PASS, ASSESSMENT_DRIFT, "RESULT=PASS", "EXIT_CODE=0"), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "inconsistent", id="PASS beside a blocked world"),
    pytest.param((ROOT_PASS.replace("PIN=3.14.10", "PIN=-"), ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0"), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "without positive evidence (PIN=-)", id="PASS without a pin"),
    pytest.param((ROOT_PASS.replace(LOCK, "-"), ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0"), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "without positive evidence (LOCK=-)", id="PASS without a lock"),
    pytest.param((ROOT_PASS, ASSESSMENT_PASS.replace(LOCK, "sha256:00"), "RESULT=PASS", "EXIT_CODE=0"), 0,
                 WORLD_ENV_CHECK_UNAVAILABLE, "without complete PIN, LOCK", id="a lock digest cut short"),
    pytest.param((ROOT_DRIFT.replace("ROOT=<ROOT>", "ROOT=D:\\other"), ASSESSMENT_PASS, "RESULT=BLOCKED",
                  "EXIT_CODE=2"), 2, WORLD_ENV_CHECK_UNAVAILABLE, "not the root asked about",
                 id="BLOCKED for another root is no verdict"),
])
def test_only_the_guaranteed_lines_decide_and_every_unreadable_answer_is_unavailable(
        lines, returncode, code, text):
    output = "\r\n".join(at(BOTH.environment_root, *lines)) + "\r\n"
    if code is None:
        judge_verify_output(output, returncode, BOTH, "before")
        return
    with pytest.raises(ContractError) as refused:
        judge_verify_output(output, returncode, BOTH, "before")
    assert str(refused.value).startswith(f"{code}: before the batch: ") and text in str(refused.value)


def test_verify_checks_the_root_every_executed_interpreter_is_derived_from(tmp_path):
    """MUST 2: Verify's `-RepoRoot` is the canonical interpreter's own root, and each
    world interpreter a batch runs is that root's world `.venv`, as Verify lays it out."""
    canonical = tmp_path / "anchor" / ".venv" / "Scripts" / "python.exe"
    root = environment_root(canonical)
    assert root == tmp_path / "anchor"
    for world, relative in WORLD_ROOTS.items():
        assert world_interpreter(canonical, world) == root.joinpath(*relative.split("/"), ".venv", "Scripts",
                                                                    "python.exe")
    with pytest.raises(ContractError, match=WORLD_ENV_CHECK_UNAVAILABLE):
        environment_root(tmp_path / "python.exe")


# --- a real PowerShell call ---------------------------------------------------

#: The defects of a PASS line PM2 named (B6b-01): each proves no world.
INCOMPLETE_PASS = [
    pytest.param("WORLD=Root RESULT=PASS ROOT=<ROOT>", "truncated world line", id="truncated after ROOT="),
    pytest.param(ROOT_PASS.replace("ROOT=<ROOT> ", "ROOT=<ROOT>-other "), "not the root asked about",
                 id="another root"),
    pytest.param(ROOT_PASS.replace(ROOT_PYTHON, "PYTHON=C:\\Python314\\python.exe"), "not the executed",
                 id="another Python"),
    pytest.param(ROOT_PASS.replace("INSTALLED=conforms", "INSTALLED=violates"), "(INSTALLED=violates)",
                 id="INSTALLED=violates"),
    pytest.param(ROOT_PASS.replace("INSTALLED=conforms", "INSTALLED=-"), "(INSTALLED=-)", id="INSTALLED=-"),
]


@pytest.mark.parametrize("moment", ["before", "after"])
@pytest.mark.parametrize(("line", "text"), INCOMPLETE_PASS)
def test_a_pass_line_without_complete_matching_evidence_is_unavailable(tmp_path, moment, line, text):
    stand_in = StandIn(tmp_path / "candidate", tmp_path / "answers")
    stand_in.answer(0, line, "RESULT=PASS", "EXIT_CODE=0")
    check = world_environment_check("pytest", stand_in.candidate,
                                    tmp_path / "anchor" / ".venv" / "Scripts" / "python.exe", Path(POWERSHELL))
    with pytest.raises(ContractError) as refused:
        check(moment)
    assert str(refused.value).startswith(f"{WORLD_ENV_CHECK_UNAVAILABLE}: {moment} the batch: ")
    assert text in str(refused.value)


@pytest.mark.parametrize("moment", ["before", "after"])
def test_a_complete_matching_pass_line_admits_the_world(tmp_path, moment):
    stand_in = StandIn(tmp_path / "candidate", tmp_path / "answers")
    stand_in.answer(0, ROOT_PASS, "RESULT=PASS", "EXIT_CODE=0")
    world_environment_check("pytest", stand_in.candidate,
                            tmp_path / "anchor" / ".venv" / "Scripts" / "python.exe", Path(POWERSHELL))(moment)


def _fail_mkdtemp(*_args, **_kwargs):
    raise PermissionError(13, "Access is denied")


def _fail_stdout_read(original):
    def read_bytes(self):
        if self.name == "stdout":
            raise PermissionError(13, "Access is denied", str(self))
        return original(self)
    return read_bytes


@pytest.mark.parametrize(("patch", "text"), [
    pytest.param(lambda mp: mp.setattr(world_environment.tempfile, "mkdtemp", _fail_mkdtemp),
                 "no private temporary directory for Verify", id="temp creation"),
    pytest.param(lambda mp: mp.setattr(Path, "read_bytes", _fail_stdout_read(Path.read_bytes)),
                 "Verify's output could not be read", id="reading the output"),
])
def test_an_os_error_around_the_call_is_unavailable(tmp_path, monkeypatch, patch, text):
    stand_in = StandIn(tmp_path / "candidate", tmp_path / "answers")
    stand_in.answer(0, ROOT_PASS, "RESULT=PASS", "EXIT_CODE=0")
    check = world_environment_check("pytest", stand_in.candidate,
                                    tmp_path / "anchor" / ".venv" / "Scripts" / "python.exe", Path(POWERSHELL))
    patch(monkeypatch)
    with pytest.raises(ContractError, match=f"^{WORLD_ENV_CHECK_UNAVAILABLE}: before the batch: {text}"):
        check("before")

def test_the_call_names_the_worlds_and_keeps_verifys_temp_outside_lane_and_bracket(tmp_path):
    stand_in = StandIn(tmp_path / "candidate", tmp_path / "answers")
    stand_in.answer(0, ROOT_PASS, ASSESSMENT_PASS, "RESULT=PASS", "EXIT_CODE=0")
    check = world_environment_check("pytest_assessment", stand_in.candidate,
                                    tmp_path / "anchor" / ".venv" / "Scripts" / "python.exe", Path(POWERSHELL))
    check("before")
    ((repo_root, action, worlds, temp, _pid),) = stand_in.calls()
    assert (repo_root, action, worlds) == (str(tmp_path / "anchor"), "Verify", "Root,Assessment")
    temp = Path(temp)
    assert not temp.exists(), "Verify's private temp is removed after the call"
    assert not temp.is_relative_to(stand_in.candidate) and not temp.is_relative_to(tmp_path / "anchor")
    assert not any(part in STATE_TEMP_ROOTS for part in temp.parts)


def test_a_call_past_its_limit_ends_the_whole_tree_and_is_unavailable(tmp_path):
    stand_in = StandIn(tmp_path / "candidate", tmp_path / "answers")
    stand_in.answer("hang")
    check = WorldEnvironmentCheck(stand_in.candidate, tmp_path / "anchor", ("root",), Path(POWERSHELL),
                                  timeout_seconds=8.0)
    with pytest.raises(ContractError, match=f"^{WORLD_ENV_CHECK_UNAVAILABLE}: after the batch: .*within 8 s"):
        check("after")
    child = int((stand_in.answers / "child.pid").read_text(encoding="utf-8"))
    ((*_args, pwsh),) = stand_in.calls()
    assert not _alive(child) and not _alive(int(pwsh))


# --- T1/T2: the execution CLI and executor -------------------------------------

#: (answer the stand-in gives, or the cause made by the case; code; text)
REFUSALS = [
    pytest.param(DRIFTED, WORLD_ENV_UNSYNCED, "Root BLOCKED: observer", id="version drift"),
    pytest.param("no script", WORLD_ENV_CHECK_UNAVAILABLE, "has no Verify script", id="script missing"),
    pytest.param("no powershell", WORLD_ENV_CHECK_UNAVAILABLE, "PowerShell is missing", id="PowerShell missing"),
    pytest.param("hang", WORLD_ENV_CHECK_UNAVAILABLE, "did not answer within 8 s", id="timeout"),
    pytest.param((0, ROOT_PASS), WORLD_ENV_CHECK_UNAVAILABLE, "incomplete output", id="incomplete output"),
    pytest.param((0, ROOT_PASS, "RESULT=MAYBE", "EXIT_CODE=0"), WORLD_ENV_CHECK_UNAVAILABLE,
                 "unknown result", id="unknown result"),
    pytest.param((0, "\x00\xff unreadable"), WORLD_ENV_CHECK_UNAVAILABLE, "incomplete output",
                 id="unreadable output"),
]


def _arrange(stand_in, cause, monkeypatch):
    """The stand-in's answer, or the missing piece, for one REFUSALS cause; the PowerShell."""
    powershell = Path(POWERSHELL)
    if cause == "no script":
        (stand_in.candidate / world_environment.VERIFY_SCRIPT).unlink()
    elif cause == "no powershell":
        powershell = stand_in.candidate / "no-pwsh.exe"
    elif cause == "hang":
        stand_in.answer("hang")
        monkeypatch.setattr(world_environment, "VERIFY_TIMEOUT_SECONDS", 8.0)
    else:
        stand_in.answer(*cause)
    return powershell


def _t1_cli(tmp_path, catalog, monkeypatch, powershell):
    from tests.quality.test_quality_execution import TestResultBlock

    plan = plan_for(catalog)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan.to_dict()), encoding="utf-8")
    monkeypatch.setattr(execution_module, "candidate_catalog", lambda context, *_rest: offline_catalog(context))
    started = []

    def execute_batch(**kwargs):
        started.append(kwargs)
        return SimpleNamespace(provider_result=SimpleNamespace(passed=True, detail="PASS"), state_drift=(),
                               to_dict=lambda: {"stub": "receipt"})
    monkeypatch.setattr(execution_module, "execute_plan_batch", execute_batch)
    arguments = TestResultBlock().cli_arguments(tmp_path, plan_path, tmp_path / "receipt.json")
    arguments[arguments.index("--batch") + 1] = plan.batches[0].id
    arguments[arguments.index("--powershell") + 1] = str(powershell)
    return arguments, started


class TestTheDevelopmentGate:
    @pytest.mark.parametrize(("cause", "code", "text"), REFUSALS)
    def test_a_refusal_before_the_batch_starts_nothing_and_names_its_code(
            self, catalog, tmp_path, monkeypatch, capsys, cause, code, text):
        stand_in = StandIn(tmp_path / "lane", tmp_path / "answers")
        arguments, started = _t1_cli(tmp_path, catalog, monkeypatch, _arrange(stand_in, cause, monkeypatch))
        assert execution_module._cli(arguments) == 2
        captured = capsys.readouterr()
        assert started == [], "the batch, its provider and its receipt never started"
        assert "RESULT=BLOCKED" in captured.out
        assert f"{code}: before the batch: " in captured.err and text in captured.err

    def test_a_conforming_environment_runs_the_batch_with_the_same_check_for_after(
            self, catalog, tmp_path, monkeypatch, capsys):
        stand_in = StandIn(tmp_path / "lane", tmp_path / "answers")
        stand_in.answer(*PASSED)
        arguments, started = _t1_cli(tmp_path, catalog, monkeypatch, Path(POWERSHELL))
        assert execution_module._cli(arguments) == 0
        (kwargs,) = started
        check = kwargs["world_environment"]
        assert (check.candidate_root, check.worlds) == ((tmp_path / "lane").resolve(), ("root",))
        assert check.environment_root == Path(sys.executable).resolve().parents[2]
        assert len(stand_in.calls()) == 1

    def test_drift_arising_during_the_batch_leaves_no_pass(self, catalog, tmp_path):
        stand_in = StandIn(tmp_path / "lane", tmp_path / "answers")
        stand_in.answer(*PASSED, call=1)
        stand_in.answer(*DRIFTED, call=2)
        check = WorldEnvironmentCheck(stand_in.candidate, tmp_path / "anchor", ("root",), Path(POWERSHELL))
        check("before")
        plan = plan_for(catalog)
        started = []

        def provider(argv, cwd):
            started.append(argv)
            write_covering_trace_from_argv(argv, plan.batches[0])
            return SimpleNamespace(returncode=0, stdout="ok", stderr="")
        receipt = execute(plan, catalog, runner=provider, timing=False, world_environment=check)
        assert len(started) == 1 and len(stand_in.calls()) == 2
        assert receipt.provider_result.outcome is ProviderOutcome.EXECUTION_ERROR
        assert f"{WORLD_ENV_UNSYNCED}: after the batch: " in receipt.provider_result.detail
        assert all(item.outcome is not ProviderOutcome.PASS for item in receipt.attestations)
        with pytest.raises(ContractError, match="did not PASS"):
            validate_plan_satisfaction(plan=plan, catalog=catalog, receipts=(receipt,),
                                       fresh_source_identity=plan.source_identity)


# --- T3: the integration CLI -------------------------------------------------------

def _t3_cli(tmp_path, monkeypatch):
    root, _catalog, plan, plan_path = _ProductionBundleCLI.prepare(tmp_path, monkeypatch)
    monkeypatch.setattr(world_environment, "verify_world_environment", REAL_VERIFY)
    stand_in = StandIn(root, tmp_path / "answers")
    batch = next(item for item in plan.batches if item.provider == "pytest")
    started = []

    def provider(argv, cwd):
        started.append(argv)
        write_covering_trace_from_argv(argv, batch)
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")
    monkeypatch.setattr(integration_module, "_default_runner", provider)
    output = tmp_path / "receipt.json"

    def run(powershell):
        return integration_module._cli([
            *T3_RUN_ARGS, "execute", *cli_base(root), "--plan", str(plan_path), "--batch", batch.id,
            "--powershell", str(powershell), "--output", str(output),
        ])
    return stand_in, run, started, output


class TestTheIntegrationGate:
    @pytest.mark.parametrize(("cause", "code", "text"), REFUSALS)
    def test_a_refusal_before_the_batch_starts_nothing_and_names_its_code(
            self, tmp_path, monkeypatch, capsys, cause, code, text):
        stand_in, run, started, output = _t3_cli(tmp_path, monkeypatch)
        assert run(_arrange(stand_in, cause, monkeypatch)) == 2
        err = capsys.readouterr().err
        assert started == [] and not output.exists(), "no provider started and no receipt exists"
        assert f"{code}: before the batch: " in err and text in err

    @pytest.mark.parametrize(("after", "exit_code", "outcome"), [
        pytest.param(PASSED, 0, ProviderOutcome.PASS, id="conforming"),
        pytest.param(DRIFTED, 2, ProviderOutcome.EXECUTION_ERROR, id="drift during the batch"),
    ])
    def test_the_check_after_the_batch_decides_whether_it_can_pass(
            self, tmp_path, monkeypatch, after, exit_code, outcome):
        stand_in, run, started, output = _t3_cli(tmp_path, monkeypatch)
        stand_in.answer(*PASSED, call=1)
        stand_in.answer(*after, call=2)
        assert run(Path(POWERSHELL)) == exit_code
        receipt = ExecutionReceipt.from_dict(json.loads(output.read_text(encoding="utf-8")))
        assert len(started) == 1 and [call[1:3] for call in stand_in.calls()] == [["Verify", "Root"]] * 2
        assert receipt.provider_result.outcome is outcome
        assert (f"{WORLD_ENV_UNSYNCED}: after the batch: " in receipt.provider_result.detail) is (
            outcome is ProviderOutcome.EXECUTION_ERROR)


# --- the Product's real Verify: the output contract this parser relies on ------------

@pytest.mark.parametrize(("layout", "code", "text"), [
    pytest.param({"pyproject.toml": "[project]\nname='x'\n"}, WORLD_ENV_UNSYNCED,
                 "Root BLOCKED: world contract file missing", id="a world line: BLOCKED"),
    pytest.param({}, WORLD_ENV_CHECK_UNAVAILABLE, "refused the invocation: -RepoRoot is not a lane root",
                 id="the REFUSED line"),
])
def test_the_products_verify_still_speaks_the_contract_the_parser_reads(tmp_path, layout, code, text):
    """MUST 5: run on a root without worlds, the bound Product's own script reaches the
    world line and the REFUSED line; a format edit there turns this red."""
    from tests.product_reference import reference

    root = tmp_path / "unprovisioned"
    root.mkdir()
    for name, body in layout.items():
        (root / name).write_text(body, encoding="utf-8")
    check = WorldEnvironmentCheck(reference().root, root, ("root",), Path(POWERSHELL))
    with pytest.raises(ContractError) as refused:
        check("before")
    assert str(refused.value).startswith(f"{code}: before the batch: ") and text in str(refused.value)
    assert sorted(p.name for p in root.iterdir()) == sorted(layout), "Verify wrote nothing into -RepoRoot"
