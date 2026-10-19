"""Drills for the discriminated run control state."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    CONTROL_STATE_ARCHIVE_DIRNAME,
    DEFAULT_BRANCH,
    DrillRepo,
    OwnerIdentity,
    build_drill_repo,
    current_owner,
    foreign_owner,
    requires_git,
    requires_powershell,
)
from tests.drills.drill_harness import (
    dead_pid as _dead_pid,
)
from tests.drills.drill_harness import (
    out_of_band_commit as _out_of_band_commit,
)
from tests.drills.drill_harness import (
    output as _output,
)
from tests.drills.drill_harness import (
    read_state as _state,
)
from tests.drills.drill_harness import (
    result_block as _result_block,
)

# D26/E2. The drill tree measures 409.7 s standalone: every case here builds a
# throwaway repository and drives tools/dev-lanes.ps1 through a real PowerShell
# child, exactly as the dev-lanes matrix does. Same production cost, same marker.
# Module-level, because dev.lifecycle_drill_surface binds this module as one
# member -- a module where only some cases carried the marker would be a member
# the substituting run executes in part and attests in whole. (BL-138 AP-10 WO-C
# replaced that Family's directory member with a per-module enumeration; the
# marker reasoning is unchanged, the unit it applies to is now the file.)
pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
# One code per D8 verdict; the refusal names are call-site intent.
EXIT_BLOCKED = 2
EXIT_ILLEGAL = 2
EXIT_ERROR = 3

TARGET = "Lane1_Feature_BL999_Drill_Target"
RETURN_BRANCH = "Lane1_Feature_BL998_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"


# --- shared plumbing -------------------------------------------------------

@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root with a clean, correctly wired target and return branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(TARGET)
    repo.git(
        repo.root, "switch", "-c", RETURN_BRANCH, "--no-track",
        f"refs/remotes/{ORIGIN_MASTER}",
    )
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


def _prepare(repo: DrillRepo, *, branch: str = TARGET, plan: str = "drill-plan.json"):
    return repo.run_dev_lanes(
        "prepare", "-Branch", branch,
        "-EvidencePlanPath", str(repo.base / plan),
        "-ExecutionOwner", "EX1",
    )


def _verify(repo: DrillRepo, *, bundle: str = "drill-bundle.json"):
    return repo.run_dev_lanes(
        "verify",
        "-EvidenceBundlePath", str(repo.base / bundle),
        "-ExecutionOwner", "EX1",
    )


# --- (a) acquisition ------------------------------------------------------

def test_concurrent_acquirers_produce_exactly_one_run(lane: DrillRepo) -> None:
    """D3 atomic create-new: three racing `prepare` runs, one lane.

    This is the property a rewrite cannot have. Whichever of the three wins, the
    other two must find the slot taken -- by the exclusive create itself or by
    the phase gate a moment later, both of which are refusals -- and the file
    that exists at the end must belong to the one process that reported PASS.
    """
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(
            lambda index: _prepare(lane, plan=f"drill-plan-{index}.json"), range(3),
        ))

    blocks = [_result_block(result) for result in results]
    winners = [
        block for block, result in zip(blocks, results, strict=True)
        if result.returncode == EXIT_OK
    ]
    assert len(winners) == 1, [
        (block["RESULT"], block["EXIT_CODE"]) for block in blocks
    ]
    assert all(block["RESULT"] != "ERROR" for block in blocks), blocks

    state = _state(lane)
    assert state is not None
    assert state["run_id"] == winners[0]["RUN_ID"]
    assert state["operation_kind"] == "integrate"
    assert state["phase"] == "INTEGRATING"


def test_a_second_run_cannot_start_while_one_is_active(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)

    again = _prepare(lane, plan="drill-plan-2.json")

    assert again.returncode == EXIT_ILLEGAL, _output(again)
    assert "illegal phase" in _output(again)
    assert _state(lane) == before


def test_the_common_block_is_exactly_the_declared_shape(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    state = _state(lane)
    assert state is not None

    assert set(state) == {
        "schema_version", "run_id", "operation_kind", "phase", "owner",
        "state_hashes", "timestamps", "integrate",
    }
    assert set(state["owner"]) == {"pid", "host", "process_start_time"}
    assert set(state["state_hashes"]) == {
        "head", "target_tip", "return_tip", "origin_master", "index_state",
    }
    # The discriminated half hangs off the kind's own key, so a later kind adds
    # a sibling instead of reshaping anything above it. The four orchestration
    # fields are written by `prepare` too (as null/'prepare'), so the shape does
    # not depend on which entry point opened the run.
    # BL-147 AP-5d: `return_position` / `return_sha` say where abort and release
    # put the worktree back - its branch, or the SHA a park left it at.
    assert set(state["integrate"]) == {
        "lane", "branch", "return_branch", "candidate", "plan", "policy", "batches",
        "entry", "execution_owner", "payload_root", "bundle",
        "return_position", "return_sha",
    }
    assert state["integrate"]["return_position"] == "branch"
    assert state["integrate"]["entry"] == "prepare"
    assert state["integrate"]["bundle"] is None
    assert state["owner"]["host"] == current_owner().host
    assert state["state_hashes"]["index_state"] == "MERGING"


def test_the_run_state_lives_in_the_git_common_dir_and_the_payload_does_not(
    lane: DrillRepo,
) -> None:
    """Only control data goes into the git dir; the payload goes to -OutputRoot."""
    root = lane.base / "payload-root"
    result = lane.run_dev_lanes(
        "prepare", "-Branch", TARGET, "-OutputRoot", str(root), "-ExecutionOwner", "EX1",
    )
    assert result.returncode == EXIT_OK, _output(result)

    state = _state(lane)
    assert state is not None
    plan_path = Path(state["integrate"]["plan"]["path"])
    assert plan_path.is_file()
    assert root in plan_path.parents
    assert lane.root not in plan_path.parents
    assert [entry.name for entry in lane.common_dir.glob("gepetto-*")] == [
        "gepetto-run-state.json"
    ]


def test_a_plan_inside_the_worktree_is_refused(lane: DrillRepo) -> None:
    """_external_output: evidence never lands inside the tree it attests to."""
    result = lane.run_dev_lanes(
        "prepare", "-Branch", TARGET,
        "-EvidencePlanPath", str(lane.root / "inside-plan.json"),
        "-ExecutionOwner", "EX1",
    )

    assert result.returncode == EXIT_ILLEGAL, _output(result)
    assert "must be outside the source worktree" in _output(result)
    assert _state(lane) is None


def test_a_terminal_run_is_archived_out_of_the_active_slot(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    run_id = _state(lane)["run_id"]

    aborted = lane.run_dev_lanes("abort")

    assert aborted.returncode == EXIT_OK, _output(aborted)
    assert _state(lane) is None
    archive = lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME
    closed = [json.loads(path.read_text(encoding="utf-8")) for path in archive.iterdir()]
    assert [(entry["run_id"], entry["phase"]) for entry in closed] == [(run_id, "ABORTED")]


# --- (b) the legacy lock --------------------------------------------------

@pytest.mark.parametrize("command", ["prepare", "abort", "verify"])
def test_a_legacy_lock_is_never_silently_ignored(lane: DrillRepo, command: str) -> None:
    legacy = lane.write_legacy_lock(branch=TARGET, return_branch=RETURN_BRANCH)
    before = lane.snapshot_refs()

    if command == "prepare":
        result = _prepare(lane)
    elif command == "verify":
        result = _verify(lane)
    else:
        result = lane.run_dev_lanes(command)
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "legacy integration lock present" in text
    assert "recover lock" in text
    assert legacy.is_file(), "a refusal must not consume the lock it refused over"
    assert _state(lane) is None
    assert lane.snapshot_refs() == before


def test_recover_lock_migrates_a_legacy_lock_and_names_what_it_re_derived(
    lane: DrillRepo,
) -> None:
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    legacy = lane.write_legacy_lock(
        branch=TARGET, return_branch=RETURN_BRANCH, phase="INTEGRATING",
    )

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert not legacy.exists()
    assert (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).is_dir()
    # D5: what the legacy file never recorded is re-derived, and SAID, not adopted.
    assert "RE-DERIVED from live Git" in text
    for field in ("HEAD", "TARGET_TIP", "RETURN_TIP", "ORIGIN_MASTER", "INDEX_STATE"):
        assert f"MIGRATED_{field}:" in text

    state = _state(lane)
    assert state is not None
    assert state["operation_kind"] == "integrate"
    assert state["phase"] == "INTEGRATING"
    assert state["integrate"]["branch"] == TARGET
    assert state["integrate"]["return_branch"] == RETURN_BRANCH
    assert state["state_hashes"]["return_tip"] == lane.sha(f"refs/heads/{RETURN_BRANCH}")


def test_a_legacy_lock_beside_an_active_run_is_refused_not_merged(
    lane: DrillRepo,
) -> None:
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)
    lane.write_legacy_lock(branch=TARGET, return_branch=RETURN_BRANCH)

    result = lane.run_dev_lanes("recover", "lock", "-Apply")

    assert result.returncode == EXIT_BLOCKED, _output(result)
    assert "Two runs cannot be active" in _output(result)
    assert _state(lane) == before


# --- (c) D5 state-hash binding --------------------------------------------

@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("target", f"refs/heads/{TARGET} moved since the run recorded it"),
        ("head", "HEAD moved since the run recorded it"),
    ],
)
def test_out_of_band_movement_blocks_the_continuing_step(
    lane: DrillRepo, ref: str, expected: str
) -> None:
    """The exit from a diverged state is `abort` or `recover`, never adoption."""
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)

    if ref == "target":
        _out_of_band_commit(lane, f"refs/heads/{TARGET}")
    else:
        # The master guard legitimately refuses this commit; disabling hooks for
        # this one call is what makes it OUT of band rather than part of the run.
        lane.git(
            lane.root, "-c", "core.hooksPath=no-such-hooks", "commit", "--no-edit",
        )

    result = _verify(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "state-hash binding broken" in text
    assert expected in text
    assert "never adopted" in text
    # The run is untouched apart from the timestamp-free comparison it just did.
    assert _state(lane) == before


def test_a_binding_that_holds_lets_the_step_continue(lane: DrillRepo) -> None:
    assert _prepare(lane).returncode == EXIT_OK

    result = _verify(lane)
    text = _output(result)

    assert "state-hash binding holds" in text
    # The bundle is deliberately absent: this drill is about the binding, and the
    # run must reach evidence validation to prove the binding did not stop it.
    assert "T3 evidence bundle not found" in text
    assert result.returncode == EXIT_BLOCKED
    assert _state(lane)["phase"] == "INTEGRATING"


# --- (d) D16 abort --------------------------------------------------------

def test_abort_mid_merge_leaves_a_proven_clean_worktree_at_the_pre_run_sha(
    lane: DrillRepo,
) -> None:
    pre_run = lane.sha(f"refs/heads/{RETURN_BRANCH}")
    assert _prepare(lane).returncode == EXIT_OK
    assert _state(lane)["state_hashes"]["return_tip"] == pre_run
    assert (lane.common_dir / "MERGE_HEAD").is_file(), "the drill needs a real open merge"

    result = lane.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "merge aborted" in text
    assert f"return branch verified at pre-run SHA {pre_run}" in text
    assert not (lane.common_dir / "MERGE_HEAD").exists()
    assert lane.checked_out == RETURN_BRANCH
    assert lane.sha(f"refs/heads/{RETURN_BRANCH}") == pre_run
    assert lane.out(lane.root, "status", "--porcelain") == ""
    assert _state(lane) is None


def test_abort_that_cannot_prove_the_restore_blocks_and_keeps_the_run(
    lane: DrillRepo,
) -> None:
    """Abort is not journal deletion. Without the proof it is only a claim, and a
    claim must not be allowed to close the run that would let anyone check it."""
    assert _prepare(lane).returncode == EXIT_OK
    before = _state(lane)
    moved = _out_of_band_commit(lane, f"refs/heads/{RETURN_BRANCH}")

    result = lane.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "abort could not PROVE the pre-run state was restored" in text
    assert moved in text
    assert before["state_hashes"]["return_tip"] in text
    assert "Control state retained for recovery" in text
    assert _state(lane) == before
    assert not (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).exists()


# --- (e) D8 result contract ------------------------------------------------

def test_every_terminal_path_of_prepare_and_abort_emits_the_block(
    lane: DrillRepo,
) -> None:
    """PASS, BLOCKED and ERROR, on the two commands the WO names.

    The ERROR case is what the block exists for: before D8 an unexpected
    exception and a refusal were both exit 1, and the last thing on screen was a
    stack trace nobody could parse. The exit code is deliberately unchanged --
    RESULT is the field that separates them.
    """
    idle = lane.run_dev_lanes("abort")
    assert _result_block(idle) == {
        "RESULT": "BLOCKED", "EXIT_CODE": str(EXIT_ILLEGAL),
        "RUN_ID": _result_block(idle)["RUN_ID"], "RECEIPT_PATH": "",
    }
    assert _result_block(idle)["RUN_ID"].startswith("run:")

    prepared = _prepare(lane)
    passing = _result_block(prepared)
    assert prepared.returncode == EXIT_OK, _output(prepared)
    assert passing["RESULT"] == "PASS"
    assert passing["EXIT_CODE"] == str(EXIT_OK)
    assert passing["RECEIPT_PATH"] == ""
    # Once a run exists the block names the RUN, not the invocation: correlating
    # the operator's several commands into one run is the whole point.
    assert passing["RUN_ID"] == _state(lane)["run_id"]

    blocked = _prepare(lane, plan="drill-plan-2.json")
    assert _result_block(blocked)["RESULT"] == "BLOCKED"
    assert _result_block(blocked)["EXIT_CODE"] == str(EXIT_ILLEGAL)

    # An unexpected filesystem condition on the archive path: nothing the tool
    # tests for, which is exactly why it must still be reported as a result.
    (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).write_text("not a dir", encoding="utf-8")
    crashed = lane.run_dev_lanes("abort")
    block = _result_block(crashed)
    assert block["RESULT"] == "ERROR", _output(crashed)
    # ERROR no longer shares a code with anything: 3 is its own, and 1 would
    # have read as the FAIL verdict this tool never renders.
    assert block["EXIT_CODE"] == str(EXIT_ERROR)
    assert block["RUN_ID"] == _state(lane)["run_id"]
    assert "unexpected controller failure" in _output(crashed)


# The block is machine-parsed - by the orchestrator, and by every drill in this
# tree through `result_block` - so the AP-11.5 colour on the RESULT line is only
# allowed to exist as console state. These are the bytes the readers already
# depend on, recorded against the uncoloured emitter and asserted unchanged.
_RECORDED_RESULT_LINE: dict[str, bytes] = {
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


def _recorded_block(
    verdict: str, exit_code: int, run_id: bytes, receipt: bytes = b"",
) -> list[bytes]:
    """The four block lines, byte for byte, as they were before the colour."""
    return [
        _RECORDED_RESULT_LINE[verdict],
        b"EXIT_CODE=" + str(exit_code).encode("ascii"),
        b"RUN_ID=" + run_id,
        b"RECEIPT_PATH=" + receipt,
    ]


def _assert_block_bytes(
    captured, verdict: str, exit_code: int, receipt: bytes = b"",
) -> None:
    """The captured run ends in exactly the recorded block and nothing else.

    RUN_ID is the one field taken from the run itself -- it is a fresh guid per
    invocation and cannot be recorded -- so it is read back and re-asserted in
    place, which still fails if the line is duplicated, reordered or decorated.
    """
    stream = captured.stdout + captured.stderr
    assert captured.returncode == exit_code, stream
    assert _ESCAPE not in stream, ("ANSI escape in a machine-parsed block", stream)
    assert stream.count(b"RESULT=") == 1, stream
    lines = captured.stdout.splitlines()
    run_id = next(
        line[len(b"RUN_ID="):] for line in lines if line.startswith(b"RUN_ID=")
    )
    assert lines[-4:] == _recorded_block(verdict, exit_code, run_id, receipt), lines[-6:]
    assert captured.stdout.endswith(_RECORDED_TERMINATORS), captured.stdout[-16:]


def test_the_captured_block_is_byte_identical(lane: DrillRepo) -> None:
    """AP-11.5: the RESULT line renders coloured, and captures uncoloured.

    Colour is console state here, never bytes -- a `-ForegroundColor` rendering
    or a second `Write-Host` line would be visible in exactly this capture, and
    would break both the orchestrator and every reader in this tree. Text mode
    would not see it: it decodes, and it collapses CRLF, so the comparison is
    made on the raw bytes of a PASS, a BLOCKED and an ERROR path.
    """
    _assert_block_bytes(
        lane.run_dev_lanes_bytes("status"), "PASS", EXIT_OK,
    )
    _assert_block_bytes(
        lane.run_dev_lanes_bytes("abort"), "BLOCKED", EXIT_ILLEGAL,
    )

    assert _prepare(lane).returncode == EXIT_OK
    # The same unexpected filesystem condition the D8 case above uses: an ERROR
    # the tool never tests for is exactly the path that must still be readable.
    (lane.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).write_text(
        "not a dir", encoding="utf-8",
    )
    _assert_block_bytes(
        lane.run_dev_lanes_bytes("abort"), "ERROR", EXIT_ERROR,
    )


def test_a_stateless_command_still_carries_a_correlatable_run_id(
    lane: DrillRepo,
) -> None:
    first = _result_block(lane.run_dev_lanes("status"))
    second = _result_block(lane.run_dev_lanes("status"))

    assert first["RESULT"] == "PASS"
    assert first["RUN_ID"].startswith("run:")
    assert first["RUN_ID"] != second["RUN_ID"], "a minted id identifies the invocation"


# --- (f) D6 recover lock ---------------------------------------------------

def _idle_state(repo: DrillRepo, owner: OwnerIdentity, **kwargs):
    return repo.write_integrate_state(
        branch=TARGET, return_branch=RETURN_BRANCH, owner=owner, **kwargs
    )


def test_recover_refuses_while_the_recorded_owner_is_running(lane: DrillRepo) -> None:
    _idle_state(lane, current_owner())

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "the recorded owner is still running" in text
    assert "as recorded" in text


def test_a_recycled_pid_is_not_the_owner(lane: DrillRepo) -> None:
    """The false positive D6 exists to refuse.

    The recorded pid IS running -- it is this very process -- so a check that
    stopped at the pid would report the owner alive and refuse recovery forever.
    The start time is what proves the recorded process is gone.
    """
    mine = current_owner()
    recycled = OwnerIdentity(mine.pid, mine.host, "2020-01-01T00:00:00.000Z")
    _idle_state(lane, recycled)

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "its pid was reused" in text
    assert "owner proven gone" in text
    assert _state(lane)["owner"]["pid"] != mine.pid


def test_a_dead_owner_hands_the_lock_over(lane: DrillRepo) -> None:
    mine = current_owner()
    _idle_state(lane, OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time))

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "owner proven gone" in text
    # Windows may hand the pid to another process between the fixture proving it
    # dead and the controller looking: under a parallel gate this tree spawns
    # hundreds of short-lived processes. When that happens D6 proves the same
    # thing through the start time instead, which is the branch the recycled-pid
    # case above pins deliberately. Either proof satisfies this drill's claim --
    # the recorded owner is gone -- and neither of them is elapsed time.
    assert ("is not running" in text) or ("its pid was reused" in text), text


@pytest.mark.parametrize(
    ("owner_factory", "expected"),
    [
        (lambda: foreign_owner(), "liveness is not inspectable from"),
        (
            lambda: OwnerIdentity(current_owner().pid, current_owner().host, "whenever"),
            "is unreadable, so pid",
        ),
    ],
    ids=["foreign-host", "unreadable-start-time"],
)
def test_an_unprovable_owner_is_a_refusal_not_a_default(
    lane: DrillRepo, owner_factory, expected: str
) -> None:
    _idle_state(lane, owner_factory())

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "cannot be PROVEN gone" in text
    assert expected in text
    assert "Elapsed time is never evidence here" in text


def test_a_dead_owner_with_unexpected_git_residue_is_still_refused(
    lane: DrillRepo,
) -> None:
    """The owner check is half the proof; the repository is the other half."""
    mine = current_owner()
    _idle_state(
        lane,
        OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time),
        hash_overrides={"index_state": "MERGING"},
    )

    result = lane.run_dev_lanes("recover", "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "live merge/index state 'CLEAN' is not the 'MERGING'" in text
    assert "never adopted" in text


# --- BL-147 AP-5d (PL R6): every driver call has a floor ---------------------

_HUNG_CHILD = """
import pathlib, subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
pathlib.Path(sys.argv[1]).write_text(str(grandchild.pid))
print("partial-line", flush=True)
time.sleep(120)
"""


def _driver_timeouts() -> dict[str, int]:
    """The declared table, read off the source the controller dot-sources."""
    import re

    from tests.drills.drill_harness import LANE_ROOT

    text = (LANE_ROOT / "tools" / "dev-lanes.core.ps1").read_text(encoding="utf-8")
    block = re.search(r"\$DRIVER_TIMEOUTS = \[ordered\]@\{(.*?)\n\}", text, re.S)
    assert block, "dev-lanes.core.ps1 declares no driver timeout table"
    return {key: int(value) for key, value in re.findall(r"'([a-z0-9-]+)'\s*=\s*(\d+)", block.group(1))}


def test_the_driver_timeout_table_declares_a_floor_for_every_site() -> None:
    table = _driver_timeouts()
    assert set(table) == {"git", "git-network", "python", "python-t3-batch"}
    assert all(value > 0 for value in table.values())
    # One T3 batch runs its own provider bound (3600 s floor) inside the child;
    # the driver's bound sits above it, so the inner one always fires first.
    assert table["python-t3-batch"] > 3600
    assert table["git-network"] >= table["git"]


def test_a_hung_child_is_killed_with_its_tree_and_the_run_keeps_its_phase(
    lane: DrillRepo,
) -> None:
    """The bounded runner the controller starts every process through, driven
    with ONE floor shrunk to two seconds - by the drill, in its own PowerShell
    child, after dot-sourcing the real core. The child spawns a grandchild and
    hangs: both die, the output that was written is kept, the recovery command
    names the phase the run was left in, and the control state is untouched."""
    import subprocess
    import sys

    from tests.drills.drill_harness import LANE_ROOT, PWSH, process_gone

    lane.write_integrate_state(branch=TARGET, return_branch=RETURN_BRANCH, phase="VERIFIED")
    state_before = lane.control_state_path().read_bytes()
    script = lane.base / "hung.py"
    script.write_text(_HUNG_CHILD, encoding="utf-8")
    marker = lane.base / "grandchild.pid"
    tools = (LANE_ROOT / "tools").as_posix()
    command = "; ".join([
        "Set-StrictMode -Version 2.0",
        "$ErrorActionPreference = 'Stop'",
        "$Remote = 'origin'; $MasterRef = 'master'",
        f"$CanonicalPython = '{(lane.root / '.venv/Scripts/python.exe').as_posix()}'",
        f". '{tools}/dev-lanes.core.ps1'",
        f". '{tools}/dev-lanes.status.ps1'",
        f"$script:Root = '{lane.root.as_posix()}'",
        f"$script:StatePath = '{lane.control_state_path().as_posix()}'",
        "$DRIVER_TIMEOUTS['python'] = 2",
        (f"$run = Invoke-BoundedProcess -FilePath '{Path(sys.executable).as_posix()}' "
         f"-Arguments @('{script.as_posix()}', '{marker.as_posix()}') -Site 'python' -Label 'drill child'"),
        "Write-Host \"CODE=$($run.Code) TIMEDOUT=$($run.TimedOut)\"",
        "Write-Host (\"LINES=\" + ($run.Lines -join '|'))",
    ])
    result = subprocess.run(
        [str(PWSH), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-Command", command],
        capture_output=True, text=True, cwd=str(lane.root), env=lane.env, timeout=120,
    )
    text = result.stdout + result.stderr

    assert "CODE=124 TIMEDOUT=True" in text, text
    assert "partial-line" in text, "what the child wrote before the kill is kept"
    assert "TIMEOUT: drill child exceeded 2 s (declared floor 'python')" in text
    assert "it is still at phase 'VERIFIED'" in text
    assert f"recover resume -RepoRoot '{lane.root.as_posix()}'" in text.replace("\\", "/")
    assert lane.control_state_path().read_bytes() == state_before, "the timeout path never writes the run"

    pid = int(marker.read_text(encoding="utf-8"))
    assert process_gone(pid), f"grandchild {pid} survived the tree kill"


def test_a_fast_child_is_unaffected_by_the_bound(lane: DrillRepo) -> None:
    """The ordinary case the bound must not change: output and exit code, both
    streams, in arrival order."""
    result = lane.run_dev_lanes("status")
    assert result.returncode == EXIT_OK, _output(result)
    assert "TIMEOUT:" not in _output(result)
