"""Drills for the T3 orchestration.

What is real here and what is simulated, stated once so no case has to imply it:
the controller, the T3 CLI, git, PowerShell and the provider runs are real, and
every path lives under ``tmp_path``. The one thing a drill cannot produce is a
process holding an administrator token -- the gate that executes these drills is
itself a STANDARD batch, and ``integration.py`` measures privilege rather than
accepting a claim, which is exactly the check that must never have a seam. So the
elevated *shell* is stood in for by :meth:`DrillRepo.elevated_receipt`, while the
handoff command itself is executed out of band for real and observed failing
closed on the privilege it does not have. The genuinely elevated execution is
proven by this AP's own gate, not here.
"""

from __future__ import annotations

from tests.process_support import bound_controller

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    BUNDLE_NAME,
    CONTROL_STATE_FILENAME,
    DEFAULT_BRANCH,
    PWSH,
    DrillRepo,
    build_drill_repo,
    current_owner,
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

# D26/E2, as for the rest of this tree: every case builds a throwaway repository,
# drives a real PowerShell child and executes a real provider run.
pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
# One code per D8 verdict; the refusal names are call-site intent.
EXIT_BLOCKED = 2
EXIT_ILLEGAL = 2

TARGET = "Lane1_Feature_BL999_Drill_Target"
RETURN_BRANCH = "Lane1_Feature_BL998_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"
OWNER = "EX1"

# A path whose Family has complete triggers and no elevated member, so the plan
# it derives carries exactly one STANDARD batch: the case where the whole ladder
# runs in one invocation because there is nothing to hand off.
MAPPED_SURFACE = "Gepetto/E3/devtools/provenance.py"
# Anything the catalog does not map broadens to the GLOBAL fallback, which does
# pull in the one elevated member -- the case the handoff exists for.
UNMAPPED_SURFACE = "unmapped-lane-change.txt"


# --- shared plumbing -------------------------------------------------------

def _lane(tmp_path: Path, surface: str, *, name: str = "work") -> DrillRepo:
    repo = build_drill_repo(tmp_path, name=name, commits=2)
    repo.mirror_lane_root(provider_stub=True, orchestration_catalog=True)
    base = repo.sha(f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "switch", "-c", TARGET, "--no-track", base)
    _touch(repo, surface)
    repo.commit("lane work")
    repo.git(repo.root, "push", "-u", "origin", TARGET)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track", base)
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


def _touch(repo: DrillRepo, surface: str) -> None:
    """Append to a mirrored file, or create one, so the changed path is `surface`."""
    target = repo.root / surface
    if target.is_file():
        target.write_text(
            target.read_text(encoding="utf-8") + "\n# drill touch\n", encoding="utf-8"
        )
    else:
        repo.write(surface, "lane work\n")


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A lane whose plan carries a STANDARD and an ELEVATED batch."""
    return _lane(tmp_path, UNMAPPED_SURFACE)


@pytest.fixture
def standard_lane(tmp_path: Path) -> DrillRepo:
    """A lane whose plan carries nothing this shell may not run."""
    return _lane(tmp_path, MAPPED_SURFACE)


def _start(repo: DrillRepo, *, branch: str = TARGET, output_root: str = "payload"):
    """`integrate start`, given only what a first invocation cannot already know."""
    return repo.run_dev_lanes(
        "integrate", "start", "-Branch", branch,
        "-OutputRoot", str(repo.base / output_root),
        "-ExecutionOwner", OWNER,
        "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"),
    )


def _continue(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes(
        "integrate", "continue", "-CanonicalPython", str(repo.root / ".venv/Scripts/python.exe"), *extra
    )


def _batches(repo: DrillRepo, privilege: str) -> tuple[dict, ...]:
    return tuple(
        batch for batch in repo.plan_batches() if batch["privilege"] == privilege
    )


def _handoff_command(result) -> str:
    lines = [
        line for line in result.stdout.splitlines()
        if line.startswith("ELEVATED_COMMAND=")
    ]
    assert len(lines) == 1, f"expected exactly one handoff line, saw {lines}"
    return lines[0].partition("=")[2].strip()


def _run_out_of_band(repo: DrillRepo, command: str):
    """Run a printed command line in a fresh shell, verbatim.

    Out of band in the sense that matters: a different process, started outside
    the run, given nothing but the line the run printed -- no PYTHONPATH, no
    working directory inside the lane, no arguments this side composed.
    """
    environment = repo.env
    environment.pop("PYTHONPATH", None)
    return subprocess.run(
        [str(PWSH), "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-Command", command],
        capture_output=True, text=True, cwd=str(repo.base), env=environment, check=False,
    )


def _plant_elevated_receipt(repo: DrillRepo) -> Path:
    elevated = _batches(repo, "elevated")
    assert len(elevated) == 1, elevated
    return repo.elevated_receipt(
        batch_id=str(elevated[0]["id"]),
        execution_owner=OWNER,
        canonical_python=repo.root / ".venv/Scripts/python.exe",
    )


def _orphan_the_run(repo: DrillRepo) -> None:
    """Leave the run exactly as a killed `integrate start` would: state on disk,
    owner gone. Only the owner triple is rewritten; every recorded proof stays."""
    path = repo.control_state_path()
    state = json.loads(path.read_text(encoding="utf-8"))
    mine = current_owner()
    state["owner"] = {
        "pid": _dead_pid(),
        "host": mine.host,
        "process_start_time": mine.process_start_time,
    }
    path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


# --- (a) a plan this shell can finish alone -------------------------------

def test_a_standard_only_plan_runs_start_to_verified_in_one_invocation(
    standard_lane: DrillRepo,
) -> None:
    """The mission, in its simplest shape: one command, no transported value.

    Nothing about the batch, the receipt, the bundle or the owner is named on the
    command line after `start`, because there is no second command to name them
    on -- the run prepares, executes, assembles and verifies itself.
    """
    result = _start(standard_lane)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert _batches(standard_lane, "elevated") == ()
    assert "ELEVATED_COMMAND=" not in text
    assert "phase: VERIFIED" in text
    assert _state(standard_lane)["phase"] == "VERIFIED"

    block = _result_block(result)
    assert block["RESULT"] == "PASS"
    assert block["EXIT_CODE"] == str(EXIT_OK)
    assert block["RUN_ID"] == _state(standard_lane)["run_id"]
    assert block["RECEIPT_PATH"] == str(standard_lane.bundle_path())
    # The unchanged operator tail: the merge commit, the push and `release` stay
    # human. That boundary is the accountability point and orchestration does not
    # move it.
    assert "Operator commands (this tool never runs them):" in text
    assert f"git -C {standard_lane.root} commit --no-edit" in text
    operator = next(line for line in text.splitlines() if f"release -Branch {TARGET}" in line)
    assert str(bound_controller(standard_lane.root)) in operator
    assert f"-RepoRoot '{standard_lane.root}'" in operator
    assert f"-CanonicalPython '{standard_lane.root / '.venv/Scripts/python.exe'}'" in operator


def test_the_payload_lands_under_the_output_root_and_the_git_dir_stays_control_only(
    standard_lane: DrillRepo,
) -> None:
    """D3: receipts and bundle follow the plan's own convention, not an argument."""
    assert _start(standard_lane).returncode == EXIT_OK

    root = standard_lane.base / "payload"
    plan = Path(_state(standard_lane)["integrate"]["plan"]["path"])
    receipts = [
        standard_lane.receipt_path(str(batch["id"]))
        for batch in standard_lane.plan_batches()
    ]
    bundle = standard_lane.bundle_path()

    for produced in [plan, bundle, *receipts]:
        assert produced.is_file(), produced
        assert root in produced.parents
        assert standard_lane.root not in produced.parents
    assert bundle.name == BUNDLE_NAME
    assert {entry.name for entry in standard_lane.common_dir.glob("gepetto-*")} == {
        CONTROL_STATE_FILENAME, "gepetto-devinfra"
    }


def test_status_reports_the_operation_the_phase_and_every_batch_state(
    lane: DrillRepo,
) -> None:
    """MUST-4. During the pause the run is INTEGRATING like any other, so the only
    thing that says "waiting for a different shell" is the per-batch line."""
    assert _start(lane).returncode == EXIT_OK

    status = lane.run_dev_lanes("status")
    text = _output(status)

    assert status.returncode == EXIT_OK, text
    assert "OPERATION" in text and "integrate" in text
    assert "RUN_PHASE" in text and "INTEGRATING" in text
    assert "RUN_ENTRY" in text
    assert "RUN_EXECUTION_OWNER" in text and OWNER in text
    lines = [line for line in text.splitlines() if "RUN_BATCH" in line]
    assert len(lines) == len(lane.plan_batches())
    assert any("full_pytest standard PASS" in line for line in lines)
    assert any("pytest_elevated elevated AWAITING_ELEVATED" in line for line in lines)


# --- (b) the D9 handoff ---------------------------------------------------

def test_the_printed_handoff_carries_the_run_id_and_nothing_else(
    lane: DrillRepo,
) -> None:
    """D9's whole claim, asserted structurally rather than by eye.

    The line is tokenized and the token list is stated in full: the controller
    that printed it, the worktree it acts on, and the run id. No fingerprint, no
    digest, no plan path, no receipt path, no batch id, no owner -- nothing the
    operator would have to carry from one command's output into the next.
    """
    result = _start(lane)
    assert result.returncode == EXIT_OK, _output(result)
    command = _handoff_command(result)
    state = _state(lane)

    tokens = [token.strip("'") for token in command.split(" ") if token]
    assert tokens == [
        "&",
        str(bound_controller(lane.root)),
        "integrate", "elevated",
        "-RepoRoot", str(lane.root),
        "-RunId", state["run_id"],
        "-CanonicalPython", str(lane.root / ".venv/Scripts/python.exe"),
    ], command
    # The two properties the WO names, stated against the line itself so a future
    # argument cannot be added back without this failing.
    assert re.search(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", command) is None, command
    assert str(lane.payload_root()) not in command
    assert state["integrate"]["candidate"] not in command
    assert state["integrate"]["plan"]["path"] not in command


def test_the_display_echo_carries_the_resolved_arguments(lane: DrillRepo) -> None:
    """The other half of D9: irreducible, so made auditable.

    Everything the run resolved is on screen -- it is just marked as something to
    read, not to retype. `--powershell` is the one argument that is absent by
    construction: only the elevated process can name its own executable.
    """
    result = _start(lane)
    assert result.returncode == EXIT_OK, _output(result)
    text = result.stdout
    state = _state(lane)
    elevated = _batches(lane, "elevated")[0]

    echo = text.partition("-- display only")[2]
    assert echo, text
    assert state["integrate"]["candidate"] in echo
    assert state["integrate"]["plan"]["path"] in echo
    assert str(elevated["id"]) in echo
    assert str(lane.receipt_path(str(elevated["id"]))) in echo
    assert OWNER in echo
    assert "require_full_pytest" in echo
    assert "--powershell" in echo
    assert "(resolved by the elevated shell itself)" in echo
    assert (
        f"ELEVATED_BATCH={elevated['id']} PROVIDER=pytest_elevated PRIVILEGE=elevated "
        f"STATUS=AWAITING_ELEVATED"
    ) in text


def test_the_printed_command_run_out_of_band_reaches_the_run_and_fails_closed(
    lane: DrillRepo,
) -> None:
    """The handoff line, executed verbatim by a process that was told nothing else.

    It finds the repository, reads the run, matches the id -- and then refuses,
    because this shell holds STANDARD privilege and the batch requires ELEVATED.
    That refusal is the drill: a drill process cannot hold an administrator token,
    so what is proven here is that the printed line is a real, self-sufficient
    invocation and that the wrong context is caught before any provider runs.
    """
    result = _start(lane)
    assert result.returncode == EXIT_OK, _output(result)
    command = _handoff_command(result)
    before = lane.snapshot_refs()

    out_of_band = _run_out_of_band(lane, command)
    text = out_of_band.stdout + out_of_band.stderr

    assert out_of_band.returncode != EXIT_OK, text
    assert "must run at ELEVATED privilege; this shell holds STANDARD" in text
    assert "does not count as evidence" in text
    # The verdict is read from the block, not from the process. `pwsh -Command`
    # collapses any non-zero script exit to 1, which is precisely why D8 puts
    # EXIT_CODE in the output instead of leaving it to the shell.
    block = _result_block(out_of_band)
    assert block["RESULT"] == "BLOCKED"
    assert block["EXIT_CODE"] == str(EXIT_ILLEGAL)
    assert block["RUN_ID"] == _state(lane)["run_id"]
    assert not lane.receipt_path(str(_batches(lane, "elevated")[0]["id"])).exists()
    assert lane.snapshot_refs() == before


def test_continue_picks_up_the_elevated_receipt_and_completes_to_verified(
    lane: DrillRepo,
) -> None:
    """MUST-2's end state. `continue` is given no path and no digest: it derives
    the receipt location from the run and hands the files to the unchanged CLI."""
    assert _start(lane).returncode == EXIT_OK
    planted = _plant_elevated_receipt(lane)
    assert planted.is_file()

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "state-hash binding holds" in text
    assert "candidate-bound T3 evidence bundle PASS" in text
    assert "phase: VERIFIED" in text
    assert _state(lane)["phase"] == "VERIFIED"
    assert _result_block(result)["RECEIPT_PATH"] == str(lane.bundle_path())
    # Both batches are in the bundle, and the elevated one carries the privilege
    # its batch required -- an attestation is only worth its execution context.
    bundle = json.loads(lane.bundle_path().read_text(encoding="utf-8"))
    privileges = {
        receipt["execution_context"]["privilege"] for receipt in bundle["receipts"]
    }
    assert privileges == {"standard", "elevated"}


def test_continue_re_runs_a_standard_batch_whose_receipt_is_gone(
    lane: DrillRepo,
) -> None:
    """Partial completion and resume: re-entry is the same code as first entry,
    so a run interrupted between two batches continues instead of restarting."""
    assert _start(lane).returncode == EXIT_OK
    standard = _batches(lane, "standard")[0]
    lane.receipt_path(str(standard["id"])).unlink()
    _plant_elevated_receipt(lane)

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"execute {standard['id']}" in text
    assert lane.receipt_path(str(standard["id"])).is_file()
    assert _state(lane)["phase"] == "VERIFIED"


# --- (c) fail-closed ------------------------------------------------------

def test_a_wrong_run_id_is_refused_and_executes_nothing(lane: DrillRepo) -> None:
    """The one value the handoff transports is also the one it checks."""
    assert _start(lane).returncode == EXIT_OK
    active = _state(lane)["run_id"]
    wrong = "run:" + "0" * 32

    result = lane.run_dev_lanes(
        "integrate", "elevated", "-RunId", wrong, "-CanonicalPython", str(lane.root / ".venv/Scripts/python.exe")
    )
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "-RunId does not name the run this repository is holding" in text
    assert wrong in text and active in text
    assert "Nothing was executed" in text
    assert _result_block(result)["RESULT"] == "BLOCKED"
    assert not lane.receipt_path(str(_batches(lane, "elevated")[0]["id"])).exists()


def test_a_receipt_from_another_candidate_is_refused_by_the_unchanged_cli(
    lane: DrillRepo,
) -> None:
    """A well-formed receipt, at the right path, for the wrong candidate.

    Built the only way one can exist: an earlier run of this same lane, aborted,
    whose batch identity is unchanged (it is derived from provider, members and
    context, none of which moved) but whose plan and candidate are not. Nothing
    in the controller inspects it -- `assemble` does, and refuses on the binding.
    """
    assert _start(lane).returncode == EXIT_OK
    standard = _batches(lane, "standard")[0]
    stale = lane.base / "receipt-from-the-first-run.json"
    shutil.copy2(lane.receipt_path(str(standard["id"])), stale)
    first_plan = _state(lane)["integrate"]["plan"]["plan_digest"]
    assert lane.run_dev_lanes("abort").returncode == EXIT_OK

    lane.git(lane.root, "switch", TARGET)
    _touch(lane, UNMAPPED_SURFACE)
    lane.commit("more lane work")
    lane.git(lane.root, "push", "origin", TARGET)
    lane.git(lane.root, "switch", RETURN_BRANCH)
    assert _start(lane, output_root="payload-2").returncode == EXIT_OK
    assert _state(lane)["integrate"]["plan"]["plan_digest"] != first_plan
    second = _batches(lane, "standard")[0]
    assert second["id"] == standard["id"], "the drill needs the same batch identity"
    shutil.copy2(stale, lane.receipt_path(str(second["id"])))
    _plant_elevated_receipt(lane)

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCKED]" in text
    assert f"receipt for batch '{second['id']}' has a foreign binding" in text
    assert "candidate-bound T3 bundle assembly failed" in text
    assert _state(lane)["phase"] == "INTEGRATING"
    assert not lane.bundle_path().exists()


def test_a_tampered_receipt_is_refused_before_it_can_be_assembled(
    lane: DrillRepo,
) -> None:
    """The receipt is located, never trusted: its own digest is what admits it."""
    assert _start(lane).returncode == EXIT_OK
    _plant_elevated_receipt(lane)
    standard = lane.receipt_path(str(_batches(lane, "standard")[0]["id"]))
    tampered = json.loads(standard.read_text(encoding="utf-8"))
    tampered["provider_result"]["detail"] = "edited by hand"
    standard.write_text(json.dumps(tampered), encoding="utf-8")

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "receipt_digest" in text
    assert "candidate-bound T3 bundle assembly failed" in text
    assert _state(lane)["phase"] == "INTEGRATING"


def test_an_out_of_band_commit_during_the_pause_blocks_continue_naming_the_ref(
    lane: DrillRepo,
) -> None:
    """D5. The wait is a pause point, and a pause is exactly when someone else
    moves a ref. It surfaces named; it is never absorbed."""
    assert _start(lane).returncode == EXIT_OK
    _plant_elevated_receipt(lane)
    moved = _out_of_band_commit(lane, f"refs/heads/{TARGET}")

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "state-hash binding broken - 'integrate continue' refuses to continue" in text
    assert f"refs/heads/{TARGET} moved since the run recorded it" in text
    assert moved in text
    assert "Out-of-band Git is never adopted" in text
    assert _state(lane)["phase"] == "INTEGRATING"
    assert not lane.bundle_path().exists()


def test_abort_mid_orchestration_restores_the_pre_run_state(lane: DrillRepo) -> None:
    """D16 is unchanged by orchestration, because the pause is not a new phase:
    `integrate` publishes nothing, so abort's domain still runs to `release`."""
    pre_run = lane.sha(f"refs/heads/{RETURN_BRANCH}")
    assert _start(lane).returncode == EXIT_OK
    run_id = _state(lane)["run_id"]
    assert (lane.common_dir / "MERGE_HEAD").is_file()

    result = lane.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"return branch verified at pre-run SHA {pre_run}" in text
    assert not (lane.common_dir / "MERGE_HEAD").exists()
    assert lane.checked_out == RETURN_BRANCH
    assert lane.out(lane.root, "status", "--porcelain") == ""
    assert _state(lane) is None
    archived = lane.archived_states()
    assert [
        (entry["run_id"], entry["phase"]) for entry in archived.values()
    ] == [(run_id, "ABORTED")]


def test_recover_after_a_killed_start_routes_to_the_orchestrated_continuation(
    lane: DrillRepo,
) -> None:
    """Recovery routing, on an orchestrated run. The route is the command the run's
    OWN entry point defines -- `verify` would ask for a bundle nothing assembled."""
    assert _start(lane).returncode == EXIT_OK
    _orphan_the_run(lane)

    result = lane.run_dev_lanes("recover", "resume", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "owner proven gone" in text
    assert "state-hash binding holds" in text
    assert "integrate continue" in text
    assert "-EvidenceBundlePath" not in text
    assert _state(lane)["phase"] == "INTEGRATING"

    _plant_elevated_receipt(lane)
    resumed = _continue(lane)
    assert resumed.returncode == EXIT_OK, _output(resumed)
    assert _state(lane)["phase"] == "VERIFIED"


def test_a_hand_driven_prepare_run_is_never_offered_the_orchestrated_continuation(
    lane: DrillRepo,
) -> None:
    """`prepare` records no payload convention, so there are no receipts to find.
    Offering `integrate continue` there would promise files nobody wrote."""
    prepared = lane.run_dev_lanes(
        "prepare", "-Branch", TARGET,
        "-EvidencePlanPath", str(lane.base / "hand-driven-plan.json"),
        "-ExecutionOwner", OWNER,
        "-CanonicalPython", str(lane.root / ".venv/Scripts/python.exe"),
    )
    assert prepared.returncode == EXIT_OK, _output(prepared)

    result = _continue(lane)
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "continues a run opened by 'integrate start'" in text
    assert "was opened by 'prepare'" in text
    assert _result_block(result)["RESULT"] == "BLOCKED"

    recovered = lane.run_dev_lanes("recover", "lock")
    assert "-EvidenceBundlePath <the exact T3 bundle>" in _output(recovered)


def test_a_continuation_refuses_the_evidence_parameters_the_run_already_holds(
    lane: DrillRepo,
) -> None:
    """The transcription vector, closed at the parameter surface: a continuation
    that accepted a plan path or an owner again would let a wrong one in."""
    assert _start(lane).returncode == EXIT_OK

    result = lane.run_dev_lanes(
        "integrate", "continue", "-ExecutionOwner", "someone-else"
    )
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "T3 evidence parameters are not valid for 'integrate continue'" in text
    assert "already records its plan, its payload root and its owner" in text
    assert _state(lane)["phase"] == "INTEGRATING"


def test_every_orchestration_path_emits_exactly_one_result_block(
    standard_lane: DrillRepo,
) -> None:
    """D8 on the terminal paths this AP adds. One block, whatever the outcome --
    and the orchestration spawns four T3 children, every one of which owns a
    block of its own unless the controller claims it."""
    passing = _start(standard_lane)
    block = _result_block(passing)
    assert block["RESULT"] == "PASS", _output(passing)
    assert block["EXIT_CODE"] == str(EXIT_OK)

    # A continuation of a run that has already reached VERIFIED: legal command,
    # illegal phase.
    late = _continue(standard_lane)
    assert _result_block(late) == {
        "RESULT": "BLOCKED", "EXIT_CODE": str(EXIT_ILLEGAL),
        "RUN_ID": _state(standard_lane)["run_id"], "RECEIPT_PATH": "",
    }
    assert "illegal phase" in _output(late)

    missing = standard_lane.run_dev_lanes("integrate", "elevated")
    assert _result_block(missing)["RESULT"] == "BLOCKED"
    assert "requires -RunId" in _output(missing)

    second = _start(standard_lane, output_root="payload-2")
    assert _result_block(second)["RESULT"] == "BLOCKED", _output(second)
    # Named as the operator typed it: there is no bare `integrate` to refuse.
    assert "illegal phase: 'integrate start' requires IDLE" in _output(second)


# --- BL-147 AP-5d: release ends off master; a parked primary integrates -----
#
# Compositions A (park -> integrate), E (release -> integrate/retire) and F
# (release -> a return branch behind the new master), driven end to end through
# the real ladder: `integrate start` reaches VERIFIED, the operator's own commit
# and push follow, and `release` is the tool's. No step after `start` is git the
# drill runs on the tool's behalf.

PARK_RECORD = "gepetto-park-record.json"


def _operator_tail(repo: DrillRepo) -> str:
    """The human step between VERIFIED and release: the merge commit and the
    master push. The mirrored master guards are active and allow exactly this."""
    repo.git(repo.root, "commit", "--no-edit")
    repo.git(repo.root, "push", "origin", DEFAULT_BRANCH)
    return repo.sha("HEAD")


def _park_record(repo: DrillRepo) -> dict | None:
    path = Path(repo.out(repo.root, "rev-parse", "--absolute-git-dir")) / PARK_RECORD
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _master_occupant(repo: DrillRepo) -> str | None:
    current = None
    for line in repo.out(repo.root, "worktree", "list", "--porcelain").splitlines():
        if line.startswith("worktree "):
            current = line[len("worktree "):]
        if line.strip() == f"branch refs/heads/{DEFAULT_BRANCH}":
            return current
    return None


def test_a_parked_primary_integrates_releases_and_retires_without_hand_run_git(
    standard_lane: DrillRepo,
) -> None:
    """Compositions A and E. The primary is parked from the lane it will
    integrate; the run records the parked position, release puts the worktree
    back there - detached at the new master - and the integrated lane retires
    from it. master is never left checked out, so the next preflight is free."""
    repo = standard_lane
    repo.switch(TARGET)
    parked = repo.run_dev_lanes("park", "-Apply")
    assert parked.returncode == EXIT_OK, _output(parked)
    assert _park_record(repo)["return_branch"] == TARGET

    started = _start(repo)
    assert started.returncode == EXIT_OK, _output(started)
    state = _state(repo)
    assert state["phase"] == "VERIFIED"
    assert state["integrate"]["return_position"] == "parked"
    assert state["integrate"]["return_sha"] == repo.sha(f"refs/remotes/{ORIGIN_MASTER}")

    merge = _operator_tail(repo)
    released = repo.run_dev_lanes("release")
    text = _output(released)

    assert released.returncode == EXIT_OK, text
    assert repo.is_detached() and repo.sha("HEAD") == merge
    assert _master_occupant(repo) is None, "release never leaves master checked out"
    record = _park_record(repo)
    assert record["parked_sha"] == merge
    assert record["return_branch"] == "", "the integrated lane is not a place to return to"
    assert f"retire -Branch {TARGET} -RepoRoot '{repo.root}' -Apply" in text

    retired = repo.run_dev_lanes("retire", "-Branch", TARGET, "-Apply")
    assert retired.returncode == EXIT_OK, _output(retired)
    assert not repo.exists_local(TARGET) and not repo.exists_origin(TARGET)

    preflight = repo.run_dev_lanes("preflight", "-Branch", RETURN_BRANCH)
    assert f"[OK] {DEFAULT_BRANCH} unoccupied" in _output(preflight)
    assert "return position: parked at" in _output(preflight)


def test_abort_from_a_parked_run_returns_to_the_parked_position(
    standard_lane: DrillRepo,
) -> None:
    """Composition A's other exit: abort puts a parked worktree back where the
    park left it - detached at the parked SHA - never onto a branch."""
    repo = standard_lane
    repo.switch(TARGET)
    assert repo.run_dev_lanes("park", "-Apply").returncode == EXIT_OK
    parked_at = repo.sha("HEAD")
    assert _start(repo).returncode == EXIT_OK
    assert repo.checked_out == DEFAULT_BRANCH

    aborted = repo.run_dev_lanes("abort")
    text = _output(aborted)

    assert aborted.returncode == EXIT_OK, text
    assert f"back at the parked position {parked_at}" in text
    assert repo.is_detached() and repo.sha("HEAD") == parked_at
    assert _master_occupant(repo) is None
    assert _state(repo) is None


def test_release_returns_to_a_foreign_return_branch_and_reports_it_stale(
    standard_lane: DrillRepo,
) -> None:
    """Composition F. Integrating TARGET from a worktree on another branch: the
    worktree goes back to that branch, which does not contain the new master -
    reported with the sync command, never repaired."""
    repo = standard_lane
    return_tip = repo.sha(f"refs/heads/{RETURN_BRANCH}")
    assert repo.checked_out == RETURN_BRANCH
    assert _start(repo).returncode == EXIT_OK
    merge = _operator_tail(repo)

    released = repo.run_dev_lanes("release")
    text = _output(released)

    assert released.returncode == EXIT_OK, text
    assert repo.checked_out == RETURN_BRANCH
    assert _master_occupant(repo) is None
    assert "RETURN_SYNC: REQUIRED" in text
    assert f"'{RETURN_BRANCH}' does not contain the new {DEFAULT_BRANCH} {merge}" in text
    assert f"sync prepare -Branch {RETURN_BRANCH} -RepoRoot '{repo.root}' -Apply" in text
    assert repo.sha(f"refs/heads/{RETURN_BRANCH}") == return_tip, "reported, never repaired"
