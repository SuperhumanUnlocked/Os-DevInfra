"""Drills for the park lifecycle command."""

from __future__ import annotations

from tests.process_support import fixture_binding

import json
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    CONTROL_STATE_ARCHIVE_DIRNAME,
    DEFAULT_BRANCH,
    DrillRepo,
    build_drill_repo,
    current_owner,
    requires_git,
    requires_powershell,
)
from tests.drills.drill_harness import (
    controller_executable_lines as _executable_lines,
)
from tests.drills.drill_harness import (
    dead_pid as _dead_pid,
)
from tests.drills.drill_harness import (
    output as _output,
)
from tests.drills.drill_harness import (
    result_block as _result_block,
)

pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
EXIT_BLOCKED = 2
EXIT_ILLEGAL = 2
EXIT_ERROR = 3

LANE = "Lane1_Feature_BL999_Drill_Lane"
OTHER_LANE = "Lane2_Feature_BL998_Drill_Other"
RETURN_BRANCH = "Lane1_Feature_BL997_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"
PARK_RECORD = "gepetto-park-record.json"
PHASE_PARKING = "PARKING"
PHASE_PARK_PENDING = "PARK_DETACHED_PENDING_CLOSE"


def _park(repo: DrillRepo, *extra: str, repo_root: Path | None = None):
    return repo.run_dev_lanes("park", *extra, repo_root=repo_root)


def _retire(repo: DrillRepo, branch: str = LANE, *extra: str):
    return repo.run_dev_lanes("retire", "-Branch", branch, *extra)


def _freeze(repo: DrillRepo, *, repo_root: Path | None = None) -> dict[str, str]:
    """HEAD/refs/porcelain/in-progress plus FETCH_HEAD -- the pre-fetch oracle."""
    snap = repo.snapshot_refs(repo=repo_root)
    snap["@fetch"] = repo.fetch_record()
    return snap


def _assert_frozen(repo: DrillRepo, before: dict[str, str], *, repo_root: Path | None = None) -> None:
    after = _freeze(repo, repo_root=repo_root)
    assert after == before, {
        key: (before.get(key), after.get(key))
        for key in set(before) | set(after)
        if before.get(key) != after.get(key)
    }


def _write_park_state(
    repo: DrillRepo,
    *,
    phase: str,
    parked_sha: str = "",
    return_branch: str = LANE,
    owner=None,
) -> dict:
    mine = current_owner() if owner is None else owner
    head = repo.sha("HEAD")
    hashes = {
        "head": head,
        "target_tip": repo.maybe_sha(f"refs/heads/{return_branch}") or "",
        "return_tip": repo.maybe_sha(f"refs/heads/{return_branch}") or "",
        "origin_master": repo.tracking_tip(DEFAULT_BRANCH) or "",
        "index_state": "CLEAN",
    }
    state = {
        "schema_version": 1,
        "devinfra": fixture_binding(repo.root),
        "run_id": "run:" + "p" * 32,
        "operation_kind": "park",
        "phase": phase,
        "owner": mine.to_dict(),
        "state_hashes": hashes,
        "timestamps": {"created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z"},
        "park": {
            "lane": str(repo.root),
            "branch": return_branch,
            "return_branch": return_branch,
            "parked_sha": parked_sha,
            "worktree": str(repo.root),
        },
    }
    repo.control_state_path().write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return state


@pytest.fixture
def occupied(tmp_path: Path) -> DrillRepo:
    """Primary worktree checked out on a pushed lane branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    return repo


@pytest.fixture
def retirable_occupied(tmp_path: Path) -> DrillRepo:
    """Lane landed on origin/master but still occupying the primary worktree."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.merge_into_origin_master(LANE)
    return repo


# --- policy BLOCKED, zero mutation -----------------------------------------

def test_preview_of_a_dirty_worktree_is_blocked_without_fetch(occupied: DrillRepo) -> None:
    occupied.write("scratch.txt", "uncommitted\n")
    before = _freeze(occupied)

    result = _park(occupied)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "PREVIEW BLOCKED" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


def test_preview_mutates_nothing(occupied: DrillRepo) -> None:
    before = _freeze(occupied)
    result = _park(occupied)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "PREVIEW OK" in text
    assert "PREVIEW ONLY - nothing was mutated." in text
    assert "fetch --prune origin" in text
    assert "switch --detach" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


def test_dirty_worktree_is_refused_before_fetch(occupied: DrillRepo) -> None:
    occupied.write("scratch.txt", "uncommitted\n")
    before = _freeze(occupied)

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] WORKTREE - has uncommitted changes" in text
    assert "Nothing was fetched or checked out." in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


def test_merge_in_progress_is_refused_before_fetch(occupied: DrillRepo) -> None:
    occupied.git(occupied.root, "switch", "-c", OTHER_LANE, "--no-track",
                 f"refs/remotes/{ORIGIN_MASTER}")
    occupied.write("conflict.txt", "other side\n")
    occupied.commit("other side")
    occupied.git(occupied.root, "switch", LANE)
    occupied.write("conflict.txt", "lane side\n")
    occupied.commit("lane side")
    occupied.git(occupied.root, "merge", "--no-commit", OTHER_LANE, check=False)
    before = _freeze(occupied)
    assert before["@MERGE_HEAD"], "fixture must leave MERGE_HEAD"

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] GIT_IN_PROGRESS - MERGE" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


def test_rebase_in_progress_is_refused_before_fetch(occupied: DrillRepo) -> None:
    occupied.git(occupied.root, "switch", "-c", OTHER_LANE, "--no-track",
                 f"refs/remotes/{ORIGIN_MASTER}")
    occupied.write("conflict.txt", "other side\n")
    occupied.commit("other side")
    occupied.git(occupied.root, "switch", LANE)
    occupied.write("conflict.txt", "lane side\n")
    occupied.commit("lane side")
    occupied.git(occupied.root, "rebase", OTHER_LANE, check=False)
    before = _freeze(occupied)
    assert before["@rebase-merge"] or before["@rebase-apply"], "fixture must leave a rebase"

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] GIT_IN_PROGRESS - REBASE" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


def test_an_active_run_blocks_park_before_fetch(occupied: DrillRepo) -> None:
    occupied.write_integrate_state(branch=LANE, return_branch=LANE)
    before = _freeze(occupied)
    state_before = occupied.read_control_state()

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "illegal phase" in text
    assert occupied.read_control_state() == state_before
    _assert_frozen(occupied, before)


def test_an_unregistered_subdirectory_is_refused_before_fetch(occupied: DrillRepo) -> None:
    nested = occupied.root / "Gepetto"
    assert nested.is_dir()
    before = _freeze(occupied)

    result = _park(occupied, "-Apply", repo_root=nested)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] REGISTERED - not in git worktree list:" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


def test_a_bare_repo_is_refused_before_fetch(occupied: DrillRepo) -> None:
    before = _freeze(occupied)

    result = _park(occupied, "-Apply", repo_root=occupied.origin)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] REGISTERED" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)


# --- happy path, idempotent re-park, occupancy -----------------------------

def test_park_detaches_at_origin_master(occupied: DrillRepo) -> None:
    origin_sha = occupied.tracking_tip(DEFAULT_BRANCH)
    assert origin_sha
    lane_tip = occupied.sha(f"refs/heads/{LANE}")

    result = _park(occupied, "-Apply")
    text = _output(result)
    block = _result_block(result)

    assert result.returncode == EXIT_OK, text
    assert block["RESULT"] == "PASS"
    assert occupied.is_detached()
    assert occupied.sha("HEAD") == origin_sha
    assert occupied.sha(f"refs/heads/{LANE}") == lane_tip
    assert occupied.checked_out == "HEAD"
    archived = list((occupied.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).glob("*.json"))
    assert archived
    closed = json.loads(archived[0].read_text(encoding="utf-8"))
    assert closed["phase"] == "PARKED"
    assert closed["operation_kind"] == "park"
    assert occupied.read_control_state() is None


def test_reparking_an_already_detached_worktree_is_idempotent(occupied: DrillRepo) -> None:
    assert _park(occupied, "-Apply").returncode == EXIT_OK
    origin_sha = occupied.sha("HEAD")
    before_head = origin_sha

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "already detached" in text or "idempotent" in text
    assert occupied.is_detached()
    assert occupied.sha("HEAD") == before_head
    assert occupied.read_control_state() is None


def test_park_then_retire_releases_occupancy(retirable_occupied: DrillRepo) -> None:
    blocked = _retire(retirable_occupied, LANE, "-Apply")
    assert blocked.returncode == EXIT_BLOCKED, _output(blocked)
    assert "WORKTREE_OCCUPANCY" in _output(blocked)

    parked = _park(retirable_occupied, "-Apply")
    assert parked.returncode == EXIT_OK, _output(parked)
    assert retirable_occupied.is_detached()

    retired = _retire(retirable_occupied, LANE, "-Apply")
    text = _output(retired)
    assert retired.returncode == EXIT_OK, text
    assert "[OK] WORKTREE_OCCUPANCY - checked out in no worktree" in text
    assert retirable_occupied.maybe_sha(f"refs/heads/{LANE}") is None


# --- BL-147 AP-5d: the park record and the compositions it closes ----------

def _park_record(repo: DrillRepo, *, worktree: Path | None = None) -> dict | None:
    root = repo.root if worktree is None else worktree
    git_dir = Path(repo.out(root, "rev-parse", "--absolute-git-dir"))
    path = git_dir / PARK_RECORD
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def test_park_records_where_the_worktree_returns(occupied: DrillRepo) -> None:
    """R3: the vacated branch is recorded where the worktree can read it back."""
    lane_tip = occupied.sha(f"refs/heads/{LANE}")
    assert _park(occupied, "-Apply").returncode == EXIT_OK

    record = _park_record(occupied)
    assert record is not None
    assert record["parked_sha"] == occupied.sha("HEAD")
    assert record["return_branch"] == LANE
    assert record["return_tip"] == lane_tip
    assert record["return_upstream_tip"] == occupied.tracking_tip(LANE)
    # Outside the worktree: nothing a fingerprint or porcelain could ever see.
    assert occupied.out(occupied.root, "status", "--porcelain") == ""


def test_reparking_keeps_the_return_branch_of_the_first_park(occupied: DrillRepo) -> None:
    assert _park(occupied, "-Apply").returncode == EXIT_OK
    occupied.advance_origin(DEFAULT_BRANCH)

    result = _park(occupied, "-Apply")
    assert result.returncode == EXIT_OK, _output(result)
    record = _park_record(occupied)
    assert record["parked_sha"] == occupied.tracking_tip(DEFAULT_BRANCH)
    assert record["return_branch"] == LANE, "a detached HEAD must not erase where it returns"


def test_a_parked_primary_is_integration_eligible(occupied: DrillRepo) -> None:
    """Composition A, the preflight half: the parked position IS a return
    position. The full ladder from a parked primary is drilled in
    test_t3_orchestration_drills; this pins the gate that used to refuse it."""
    assert _park(occupied, "-Apply").returncode == EXIT_OK
    result = occupied.run_dev_lanes("preflight")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "PREFLIGHT OK" in text
    assert f"preflight ({LANE})" in text, "-Branch defaults to where the park returns"
    assert "return position: parked at" in text
    assert "no return branch" not in text


def test_an_unrecorded_detached_primary_names_the_tool_command_that_fixes_it(
    occupied: DrillRepo,
) -> None:
    """A detached HEAD the tool did not park has no return position. The answer
    is a tool command, never a git one, and -Branch is never the literal HEAD."""
    occupied.git(occupied.root, "switch", "--detach", occupied.tracking_tip(DEFAULT_BRANCH) or "")
    result = occupied.run_dev_lanes("preflight")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "integration worktree is detached with no valid park record" in text
    assert f"park -RepoRoot '{occupied.root}' -Apply" in text
    assert "no target branch: HEAD is detached and no -Branch was given" in text
    assert "preflight (HEAD)" not in text

    assert _park(occupied, "-Apply").returncode == EXIT_OK
    again = occupied.run_dev_lanes("preflight", "-Branch", LANE)
    assert "return position: parked at" in _output(again)


def test_a_moved_parked_head_is_never_adopted(occupied: DrillRepo) -> None:
    assert _park(occupied, "-Apply").returncode == EXIT_OK
    parked = occupied.sha("HEAD")
    occupied.git(occupied.root, "switch", "--detach", f"{parked}~1")

    result = occupied.run_dev_lanes("preflight", "-Branch", LANE)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"not at {parked} where the park left it" in text


def test_park_then_master_advances_then_retire_needs_no_hand_run_git(
    retirable_occupied: DrillRepo,
) -> None:
    """Composition D. The parked HEAD is a stale origin/master once master moves
    on; retire proves containment against the fresh origin/master and, since
    PL R2, `-d` measures the same basis - so the stale HEAD decides nothing."""
    assert _park(retirable_occupied, "-Apply").returncode == EXIT_OK
    parked = retirable_occupied.sha("HEAD")
    advance = retirable_occupied.advance_origin(DEFAULT_BRANCH, commits=2)
    assert not retirable_occupied.is_ancestor(advance.new_tip, "HEAD")

    result = _retire(retirable_occupied, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "phase: RETIRED" in text
    assert retirable_occupied.maybe_sha(f"refs/heads/{LANE}") is None
    assert retirable_occupied.sha("HEAD") == parked, "retire never moves HEAD"
    assert retirable_occupied.read_control_state() is None


def test_park_from_detached_then_abort_closes_where_it_stood(occupied: DrillRepo) -> None:
    """Composition G: a PARKING run opened on an already detached HEAD aborts
    without switching anywhere - no branch is reoccupied, the SHA is kept."""
    detached = occupied.tracking_tip(DEFAULT_BRANCH) or ""
    occupied.git(occupied.root, "switch", "--detach", f"{detached}~1")
    held = occupied.sha("HEAD")
    _write_park_state(occupied, phase=PHASE_PARKING, return_branch="")

    result = occupied.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "park aborted before detach" in text
    assert occupied.read_control_state() is None
    assert occupied.is_detached()
    assert occupied.sha("HEAD") == held
    assert _park_record(occupied) is None, "an aborted park records nothing"


# --- recovery / pending close ----------------------------------------------

def test_abort_from_parking_closes_without_moving_head(occupied: DrillRepo) -> None:
    before = _freeze(occupied)
    _write_park_state(occupied, phase=PHASE_PARKING)

    result = occupied.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "park aborted before detach" in text
    assert occupied.read_control_state() is None
    _assert_frozen(occupied, before)
    assert not occupied.is_detached()
    assert occupied.checked_out == LANE


def test_abort_is_refused_from_park_pending_close(occupied: DrillRepo) -> None:
    origin_sha = occupied.tracking_tip(DEFAULT_BRANCH) or ""
    occupied.git(occupied.root, "switch", "--detach", origin_sha)
    _write_park_state(
        occupied, phase=PHASE_PARK_PENDING, parked_sha=origin_sha, return_branch=LANE
    )
    before = occupied.read_control_state()

    result = occupied.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "abort is not valid from" in text
    assert occupied.read_control_state() == before
    assert occupied.is_detached()
    assert occupied.sha("HEAD") == origin_sha
    assert occupied.maybe_sha(f"refs/heads/{LANE}")


def test_pending_close_continuation_closes_without_reoccupying(occupied: DrillRepo) -> None:
    origin_sha = occupied.tracking_tip(DEFAULT_BRANCH) or ""
    occupied.git(occupied.root, "switch", "--detach", origin_sha)
    _write_park_state(
        occupied, phase=PHASE_PARK_PENDING, parked_sha=origin_sha, return_branch=LANE
    )

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert occupied.is_detached()
    assert occupied.sha("HEAD") == origin_sha
    assert occupied.checked_out == "HEAD"
    assert occupied.maybe_sha(f"refs/heads/{LANE}")
    assert occupied.read_control_state() is None
    archived = list((occupied.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME).glob("*.json"))
    assert any(
        json.loads(path.read_text(encoding="utf-8"))["phase"] == "PARKED"
        for path in archived
    )


def test_resume_routes_pending_park_to_the_same_reporoot(occupied: DrillRepo) -> None:
    origin_sha = occupied.tracking_tip(DEFAULT_BRANCH) or ""
    occupied.git(occupied.root, "switch", "--detach", origin_sha)
    mine = current_owner()
    _write_park_state(
        occupied,
        phase=PHASE_PARK_PENDING,
        parked_sha=origin_sha,
        owner=type(mine)(_dead_pid(), mine.host, mine.process_start_time),
    )

    result = occupied.run_dev_lanes("recover", "resume", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"resume authorized for park at phase {PHASE_PARK_PENDING}" in text
    assert "RESUME_ROUTE:" in text
    assert "park -RepoRoot" in text
    assert "-Apply" in text


def test_parking_continuation_detaches_without_reoccupying(occupied: DrillRepo) -> None:
    origin_sha = occupied.tracking_tip(DEFAULT_BRANCH) or ""
    _write_park_state(occupied, phase=PHASE_PARKING)

    result = _park(occupied, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert occupied.is_detached()
    assert occupied.sha("HEAD") == origin_sha
    assert occupied.checked_out == "HEAD"
    assert occupied.maybe_sha(f"refs/heads/{LANE}")
    assert occupied.read_control_state() is None


# --- linked worktree + static contract -------------------------------------

def test_parking_a_linked_worktree_leaves_the_primary_on_its_branch(
    occupied: DrillRepo,
) -> None:
    occupied.git(occupied.root, "switch", "-c", RETURN_BRANCH, "--no-track",
                 f"refs/remotes/{ORIGIN_MASTER}")
    occupied.git(occupied.root, "push", "-u", "origin", RETURN_BRANCH)
    linked = occupied.add_worktree("linked-lane", LANE)
    origin_sha = occupied.tracking_tip(DEFAULT_BRANCH)

    result = _park(occupied, "-Apply", repo_root=linked)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert occupied.is_detached(repo=linked)
    assert occupied.sha("HEAD", repo=linked) == origin_sha
    assert occupied.out(occupied.root, "rev-parse", "--abbrev-ref", "HEAD") == RETURN_BRANCH
    assert not occupied.is_detached()


def test_fetch_failure_is_error_and_does_not_move_head(occupied: DrillRepo) -> None:
    occupied.git(occupied.root, "remote", "set-url", "origin", "file:///no-such-remote.git")
    before_head = occupied.sha("HEAD")
    before_branch = occupied.checked_out

    result = _park(occupied, "-Apply")
    text = _output(result)
    block = _result_block(result)

    assert result.returncode == EXIT_ERROR, text
    assert block["RESULT"] == "ERROR"
    assert occupied.sha("HEAD") == before_head
    assert occupied.checked_out == before_branch
    state = occupied.read_control_state()
    assert state is not None
    assert state["phase"] == PHASE_PARKING


def test_park_never_checks_out_a_named_branch() -> None:
    """Detach is the only checkout park may issue."""
    for name, line in _executable_lines():
        if name not in {
            "Get-ParkPlan", "Invoke-ParkDetach", "Invoke-ParkInterrupted",
            "Invoke-ParkContinuation", "Invoke-ParkClose", "Invoke-ParkAbort",
            "Cmd-Park",
        }:
            continue
        if "Invoke-Git @(" not in line:
            continue
        if "'switch'" in line or '"switch"' in line:
            assert "'--detach'" in line or '"--detach"' in line, (name, line)
        assert "'checkout'" not in line, (name, line)


def test_park_result_contract_on_blocked_and_pass(occupied: DrillRepo) -> None:
    occupied.write("scratch.txt", "uncommitted\n")
    blocked = _result_block(_park(occupied, "-Apply"))
    assert blocked["RESULT"] == "BLOCKED"
    assert blocked["EXIT_CODE"] == "2"
    assert blocked["RUN_ID"].startswith("run:")

    scratch = occupied.root / "scratch.txt"
    if scratch.is_file():
        scratch.unlink()
    passed = _result_block(_park(occupied, "-Apply"))
    assert passed["RESULT"] == "PASS"
    assert passed["EXIT_CODE"] == "0"
