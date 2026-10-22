"""Real disposable Git/controller/provider orchestration drills.

The elevated receipt is synthetic. The printed handoff runs in a real STANDARD
shell and must refuse ELEVATED execution; no elevated-token proof is claimed.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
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

# Real controller/Git boundaries; the elevated receipt remains a stand-in.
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


def _publication_refs(repo: DrillRepo) -> tuple[str, str]:
    """Observe actual branch/tag publication, excluding fetch/control bookkeeping."""
    return tuple(repo.out(path, "for-each-ref", "--format=%(refname) %(objectname)",
                          "refs/heads", "refs/tags")
                 for path in (repo.root, repo.origin))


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

def test_a_standard_only_plan_runs_start_to_verified_in_one_invocation(standard_lane: DrillRepo) -> None:
    """Real standard execution, evidence isolation, refusal and operator publication."""
    repo = standard_lane
    refs = _publication_refs(repo)
    return_tip = repo.sha(f"refs/heads/{RETURN_BRANCH}")
    result = _start(repo)
    assert result.returncode == EXIT_OK, _output(result)
    state = _state(repo)
    assert state["phase"] == "VERIFIED"
    assert not _batches(repo, "elevated") and "ELEVATED_COMMAND=" not in result.stdout
    assert _result_block(result) == {
        "RESULT": "PASS", "EXIT_CODE": str(EXIT_OK), "RUN_ID": state["run_id"],
        "RECEIPT_PATH": str(repo.bundle_path()),
    }
    produced = [Path(state["integrate"]["plan"]["path"]), repo.bundle_path(),
                *(repo.receipt_path(str(b["id"])) for b in repo.plan_batches())]
    for path in produced:
        assert path.is_file() and (repo.base / "payload") in path.parents
        assert repo.root not in path.parents
    assert _publication_refs(repo) == refs
    late = _continue(repo)
    assert _result_block(late)["RESULT"] == "BLOCKED" and "illegal phase" in _output(late)
    missing = repo.run_dev_lanes("integrate", "elevated")
    assert _result_block(missing)["RESULT"] == "BLOCKED" and "requires -RunId" in _output(missing)
    second = _start(repo, output_root="payload-2")
    assert _result_block(second)["RESULT"] == "BLOCKED"
    assert "requires IDLE" in _output(second)
    assert _state(repo) == state
    merge = _operator_tail(repo)
    released = repo.run_dev_lanes("release")
    assert released.returncode == EXIT_OK, _output(released)
    assert repo.checked_out == RETURN_BRANCH and _master_occupant(repo) is None
    assert _state(repo) is None
    assert "RETURN_SYNC: REQUIRED" in _output(released)
    assert repo.sha(f"refs/heads/{RETURN_BRANCH}") == return_tip
    assert repo.sha(DEFAULT_BRANCH) == merge


# --- (b) the D9 handoff ---------------------------------------------------


def test_the_printed_command_run_out_of_band_reaches_the_run_and_fails_closed(lane: DrillRepo) -> None:
    """A live handoff rejects wrong run/arguments/privilege without mutation."""
    started = _start(lane)
    assert started.returncode == EXIT_OK, _output(started)
    before, refs = _state(lane), lane.snapshot_refs()
    status = lane.run_dev_lanes("status")
    assert status.returncode == EXIT_OK and "INTEGRATING" in status.stdout
    assert "full_pytest standard PASS" in status.stdout
    assert "pytest_elevated elevated AWAITING_ELEVATED" in status.stdout
    wrong = lane.run_dev_lanes("integrate", "elevated", "-RunId", "run:" + "0" * 32,
                              "-CanonicalPython", str(lane.root / ".venv/Scripts/python.exe"))
    assert wrong.returncode == EXIT_BLOCKED and "-RunId does not name the run" in _output(wrong)
    assert _result_block(wrong)["RESULT"] == "BLOCKED"
    override = lane.run_dev_lanes("integrate", "continue", "-ExecutionOwner", "someone-else")
    assert override.returncode == EXIT_ILLEGAL
    assert "T3 evidence parameters are not valid" in _output(override)
    result = _run_out_of_band(lane, _handoff_command(started))
    text = _output(result)
    assert result.returncode != EXIT_OK, text
    assert "must run at ELEVATED privilege; this shell holds STANDARD" in text
    assert "does not count as evidence" in text
    block = _result_block(result)
    assert block["RESULT"] == "BLOCKED" and block["EXIT_CODE"] == str(EXIT_ILLEGAL)
    assert block["RUN_ID"] == before["run_id"]
    assert not lane.receipt_path(str(_batches(lane, "elevated")[0]["id"])).exists()
    assert _state(lane) == before and lane.snapshot_refs() == refs
    assert not lane.bundle_path().exists()


def test_continue_re_runs_a_standard_batch_whose_receipt_is_gone(lane: DrillRepo) -> None:
    """Dead-owner recovery and real standard re-execution finish a paused run."""
    assert _start(lane).returncode == EXIT_OK
    refs = _publication_refs(lane)
    _orphan_the_run(lane)
    recovered = lane.run_dev_lanes("recover", "resume", "-Apply")
    assert recovered.returncode == EXIT_OK, _output(recovered)
    assert "owner proven gone" in recovered.stdout and "integrate continue" in recovered.stdout
    assert "-EvidenceBundlePath" not in recovered.stdout
    assert _state(lane)["phase"] == "INTEGRATING"
    standard = _batches(lane, "standard")[0]
    lane.receipt_path(str(standard["id"])).unlink()
    _plant_elevated_receipt(lane)
    result = _continue(lane)
    assert result.returncode == EXIT_OK, _output(result)
    assert f"execute {standard['id']}" in result.stdout
    assert lane.receipt_path(str(standard["id"])).is_file()
    assert _state(lane)["phase"] == "VERIFIED"
    assert _result_block(result)["RECEIPT_PATH"] == str(lane.bundle_path())
    bundle = json.loads(lane.bundle_path().read_text(encoding="utf-8"))
    assert {r["execution_context"]["privilege"] for r in bundle["receipts"]} == {"standard", "elevated"}
    assert _publication_refs(lane) == refs


# --- (c) fail-closed ------------------------------------------------------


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
    pre_run = lane.sha(f"refs/heads/{RETURN_BRANCH}")
    assert _start(lane).returncode == EXIT_OK
    run_id = _state(lane)["run_id"]
    refs = _publication_refs(lane)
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

    assert not lane.bundle_path().exists()
    assert _publication_refs(lane) == refs
    aborted = lane.run_dev_lanes("abort")
    assert aborted.returncode == EXIT_OK, _output(aborted)
    assert lane.checked_out == RETURN_BRANCH and lane.sha("HEAD") == pre_run
    assert not (lane.common_dir / "MERGE_HEAD").exists()
    assert lane.out(lane.root, "status", "--porcelain") == ""
    assert _state(lane) is None
    assert [(s["run_id"], s["phase"]) for s in lane.archived_states().values()] == [(run_id, "ABORTED")]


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


# Parked abort and operator publication share one disposable setup.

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

    parked_at = state["integrate"]["return_sha"]
    aborted = repo.run_dev_lanes("abort")
    assert aborted.returncode == EXIT_OK, _output(aborted)
    assert repo.is_detached() and repo.sha("HEAD") == parked_at
    assert _master_occupant(repo) is None and _state(repo) is None
    assert _start(repo, output_root="payload-after-abort").returncode == EXIT_OK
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
