"""Drills for the assign and sync lifecycle commands."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    CONTROL_STATE_ARCHIVE_DIRNAME,
    DEFAULT_BRANCH,
    DrillRepo,
    Upstream,
    build_drill_repo,
    requires_git,
    requires_powershell,
)
from tests.drills.drill_harness import (
    assert_no_mutation as _assert_no_mutation,
)
from tests.drills.drill_harness import (
    break_push as _break_push,
)
from tests.drills.drill_harness import (
    controller_executable_lines as _executable_lines,
)
from tests.drills.drill_harness import (
    controller_source as _tool_source,
)
from tests.drills.drill_harness import (
    output as _output,
)
from tests.drills.drill_harness import (
    restore_push as _restore_push,
)
from tests.drills.drill_harness import (
    result_block as _result_block,
)
from tests.drills.drill_harness import (
    snapshot_after_fetch as _snapshot,
)

# D26/E2. Same reasoning as the sibling drill modules: every case here builds a
# throwaway repository and drives tools/dev-lanes.ps1 through a real PowerShell
# child, and `dev.lifecycle_drill_surface` binds this module as one member --
# a module where only some cases carried the marker would be a member the
# substituting run executes in part and attests in whole. (BL-138 AP-10 WO-C
# replaced that Family's directory member with a per-module enumeration; the
# marker reasoning is unchanged, the unit it applies to is now the file.)
pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
# One code per D8 verdict; the refusal names are call-site intent.
EXIT_BLOCKED = 2
EXIT_ILLEGAL = 2
EXIT_CONFLICT = 2

LANE = "Lane1_Feature_BL999_Drill_Lane"
NEW_LANE = "Lane2_Feature_BL998_Drill_Successor"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"

PHASE_ASSIGN_PENDING = "ASSIGN_LOCAL_CREATED_PENDING_PUSH"
PHASE_SYNC_PENDING = "SYNC_COMMITTED_PENDING_PUSH"

# The one file every conflict drill fights over. It is a seed file, so both sides
# genuinely edit the same lines rather than merely touching the same path.
CONTESTED = "seed-0.txt"


# --- shared plumbing -------------------------------------------------------

def _assign(repo: DrillRepo, name: str = NEW_LANE, *extra: str):
    return repo.run_dev_lanes("assign", "-NewBranch", name, *extra)


def _sync_prepare(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes("sync", "prepare", *extra)


def _sync_finalize(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes("sync", "finalize", *extra)


def _conflicting_master_commit(repo: DrillRepo, text: str) -> str:
    """A commit on origin/master editing the file the lane also edits.

    Made through a private clone so it is genuinely out of band: the drill repo's
    HEAD, index and hooks are untouched by it, and the clone carries no
    core.hooksPath, so the master guard does not refuse a push it is not there to
    police.
    """
    side = repo.base / "conflict-side"
    if not side.exists():
        repo.git(repo.base, "clone", str(repo.origin), str(side))
        repo.git(side, "config", "--local", "user.name", "Gepetto Drill")
        repo.git(side, "config", "--local", "user.email", "drill@example.invalid")
        repo.git(side, "config", "--local", "commit.gpgsign", "false")
    else:
        repo.git(side, "fetch", "origin", "--prune")
    repo.git(side, "switch", "-C", DEFAULT_BRANCH, "--no-track",
             f"refs/remotes/origin/{DEFAULT_BRANCH}")
    (side / CONTESTED).write_text(text, encoding="utf-8")
    repo.git(side, "add", "-A")
    repo.git(side, "commit", "-m", f"master edits {CONTESTED}")
    repo.git(side, "push", "origin", DEFAULT_BRANCH)
    repo.fetch()
    return repo.out(side, "rev-parse", "HEAD")


@pytest.fixture
def fresh(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root sitting on master, with no lane branch yet."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    return repo


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root checked out on a correctly wired, pushed lane branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    return repo


@pytest.fixture
def behind(lane: DrillRepo) -> DrillRepo:
    """The same lane, with origin/master moved ahead of it: SYNC_REQUIRED."""
    lane.advance_origin(DEFAULT_BRANCH, commits=1)
    return lane


@pytest.fixture
def conflicted(lane: DrillRepo) -> DrillRepo:
    """A lane and an origin/master that edited the same file differently."""
    lane.write(CONTESTED, "lane version\n")
    lane.commit("lane edits the contested file")
    lane.git(lane.root, "push", "origin", LANE)
    _conflicting_master_commit(lane, "master version\n")
    return lane


# --- (a) assign: grammar and preconditions --------------------------------

@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Lane1-Feature-BL1-Name", "outside [A-Za-z0-9_]"),
        ("Feature_BL1_Name", "does not match Lane<n>_<Type>_BL<number>_<BL_name>"),
        ("Lane1_Feature_Name", "does not match Lane<n>_<Type>_BL<number>_<BL_name>"),
        ("lane1_Feature_BL1_Name", "does not match Lane<n>_<Type>_BL<number>_<BL_name>"),
        ("Lane1_Bugfix_BL1_Name", "branch type token 'Bugfix' is not one of: Feature, Maintenance"),
        ("Lane1_maintenance_BL1_Name", "branch type token 'maintenance' is not one of"),
    ],
    ids=["dashes", "no-lane", "no-bl", "lowercase-lane", "unknown-type", "wrong-case-type"],
)
def test_a_name_outside_the_branch_grammar_is_refused(
    fresh: DrillRepo, name: str, expected: str
) -> None:
    """master.md 2.10.1 is a guard, not a convention.

    The type token is the case that matters most: `Lane1_Bugfix_BL1_Name` parses
    perfectly and would simply never be Maintenance, so the dependency-authority
    check would refuse it months later with a message about dependencies.
    """
    before = _snapshot(fresh)

    result = _assign(fresh, name, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert expected in text
    assert fresh.read_control_state() is None
    _assert_no_mutation(fresh, before)


def test_a_dirty_worktree_refuses_the_assignment(fresh: DrillRepo) -> None:
    fresh.write("scratch.txt", "uncommitted\n")
    before = _snapshot(fresh)

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] WORKTREE - has uncommitted changes" in text
    assert fresh.read_control_state() is None
    _assert_no_mutation(fresh, before)


def test_an_existing_local_branch_is_named_as_a_local_one(fresh: DrillRepo) -> None:
    """Local and remote collisions are different repairs and get different lines."""
    fresh.git(fresh.root, "branch", NEW_LANE, f"refs/remotes/{ORIGIN_MASTER}")
    before = _snapshot(fresh)

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"[BLOCK] BRANCH_LOCAL - refs/heads/{NEW_LANE} already exists at" in text
    assert f"[OK] BRANCH_REMOTE - origin/{NEW_LANE} absent" in text
    assert fresh.read_control_state() is None
    _assert_no_mutation(fresh, before)


def test_an_existing_remote_branch_is_named_as_a_remote_one(fresh: DrillRepo) -> None:
    fresh.lane_branch(NEW_LANE, upstream=Upstream.NONE)
    fresh.git(fresh.root, "switch", DEFAULT_BRANCH)
    fresh.git(fresh.root, "branch", "-D", NEW_LANE)
    fresh.fetch()
    before = _snapshot(fresh)

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"[OK] BRANCH_LOCAL - refs/heads/{NEW_LANE} absent" in text
    assert f"[BLOCK] BRANCH_REMOTE - origin/{NEW_LANE} already exists at" in text
    assert fresh.read_control_state() is None
    _assert_no_mutation(fresh, before)


# --- (b) assign: the happy path and its echoed upstream --------------------

def test_assign_cuts_from_origin_master_and_echoes_the_upstream(fresh: DrillRepo) -> None:
    """The postcondition master.md 2.10.6 asked the operator to eyeball by hand.

    `--no-track` exists because `switch -c <name> origin/master` auto-tracks its
    start point; the failure it prevents is invisible until a push goes to the
    wrong ref, so the upstream is proven and printed rather than assumed.
    """
    base = fresh.tracking_tip(DEFAULT_BRANCH)

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"ASSIGNED_UPSTREAM: origin/{NEW_LANE}" in text
    assert f"[OK] UPSTREAM - origin/{NEW_LANE}" in text
    assert f"[OK] TIP - {base} == {ORIGIN_MASTER} at cut time" in text
    assert fresh.checked_out == NEW_LANE
    assert fresh.upstream_of(NEW_LANE) == f"origin/{NEW_LANE}"
    assert fresh.sha(NEW_LANE) == base
    assert fresh.origin_tip(NEW_LANE) == base
    assert fresh.out(fresh.root, "status", "--porcelain") == ""

    assert fresh.read_control_state() is None
    closed = list(fresh.archived_states().values())
    assert [(entry["operation_kind"], entry["phase"]) for entry in closed] == [
        ("assign", "ASSIGNED")
    ]
    assert closed[0]["assign"]["new_branch"] == NEW_LANE
    assert closed[0]["assign"]["upstream"] == f"origin/{NEW_LANE}"
    assert closed[0]["assign"]["base"] == base


# --- (c) assign: the D18 pending state -------------------------------------

def test_a_failed_push_holds_the_run_pending_and_keeps_the_local_branch(
    fresh: DrillRepo,
) -> None:
    """D18. A push that failed after the remote accepted the ref looks exactly
    like one that never arrived, so nothing is deleted on that evidence."""
    _break_push(fresh)

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"run stays at {PHASE_ASSIGN_PENDING}" in text
    assert "The local branch is kept" in text
    assert "Verified continuation" in text

    assert fresh.exists_local(NEW_LANE), "a pending push must never delete its branch"
    assert not fresh.exists_origin(NEW_LANE)
    state = fresh.read_control_state()
    assert state is not None
    assert state["operation_kind"] == "assign"
    assert state["phase"] == PHASE_ASSIGN_PENDING
    assert state["assign"]["new_branch"] == NEW_LANE
    assert state["state_hashes"]["target_tip"] == fresh.sha(NEW_LANE)


def test_abort_is_refused_from_the_assign_pending_state(fresh: DrillRepo) -> None:
    _break_push(fresh)
    assert _assign(fresh, NEW_LANE, "-Apply").returncode == EXIT_BLOCKED
    before = fresh.read_control_state()

    result = fresh.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert f"abort is not valid from '{PHASE_ASSIGN_PENDING}' (D18)" in text
    assert "verified continuation" in text
    assert fresh.read_control_state() == before


def test_the_pending_run_continues_once_the_remote_is_reachable(fresh: DrillRepo) -> None:
    _break_push(fresh)
    assert _assign(fresh, NEW_LANE, "-Apply").returncode == EXIT_BLOCKED
    run_id = fresh.read_control_state()["run_id"]
    _restore_push(fresh)

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"continue {run_id} from {PHASE_ASSIGN_PENDING}" in text
    assert "state-hash binding holds" in text
    assert fresh.origin_tip(NEW_LANE) == fresh.sha(NEW_LANE)
    assert fresh.read_control_state() is None
    closed = list(fresh.archived_states().values())
    assert [(entry["run_id"], entry["phase"]) for entry in closed] == [(run_id, "ASSIGNED")]


def test_a_pending_run_refuses_to_continue_after_out_of_band_movement(
    fresh: DrillRepo,
) -> None:
    """D5 governs the continuation too: it re-proves, it does not retry blindly."""
    _break_push(fresh)
    assert _assign(fresh, NEW_LANE, "-Apply").returncode == EXIT_BLOCKED
    _restore_push(fresh)
    fresh.write("late.txt", "moved after the run recorded its tip\n")
    fresh.commit("out-of-band commit on the new branch")
    before = fresh.read_control_state()

    result = _assign(fresh, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "state-hash binding broken" in text
    assert "never adopted" in text
    assert not fresh.exists_origin(NEW_LANE)
    assert fresh.read_control_state() == before


def test_a_continuation_never_adopts_another_branch_name(fresh: DrillRepo) -> None:
    _break_push(fresh)
    assert _assign(fresh, NEW_LANE, "-Apply").returncode == EXIT_BLOCKED
    before = fresh.read_control_state()

    result = _assign(fresh, "Lane3_Feature_BL997_Something_Else", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert f"the pending run created '{NEW_LANE}'" in text
    assert fresh.read_control_state() == before


# --- (d) sync prepare: classification --------------------------------------

def test_a_behind_branch_stages_a_clean_merge_and_records_its_digest(
    behind: DrillRepo,
) -> None:
    pre_run = behind.sha(f"refs/heads/{LANE}")
    master = behind.tracking_tip(DEFAULT_BRANCH)

    result = _sync_prepare(behind, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "SYNC_CLASSIFICATION: SYNC_REQUIRED" in text
    assert (behind.common_dir / "MERGE_HEAD").is_file(), "the merge must stay open"
    assert behind.sha(f"refs/heads/{LANE}") == pre_run, "prepare commits nothing"

    state = behind.read_control_state()
    assert state is not None
    assert state["operation_kind"] == "sync"
    assert state["phase"] == "SYNC_PREPARED"
    assert state["state_hashes"]["index_state"] == "MERGING"
    assert state["state_hashes"]["return_tip"] == pre_run
    assert state["sync"]["base"] == master
    assert state["sync"]["index"]["merge_head"] == master
    assert state["sync"]["index"]["unstaged"] == []
    assert state["sync"]["index"]["untracked"] == []
    # D7: the tool records what a verification is owed against, never that one
    # happened.
    assert state["sync"]["evidence"]["verification"].startswith("DECLARED")


def test_the_recorded_digest_is_a_git_fact_not_a_shell_artifact(
    behind: DrillRepo,
) -> None:
    """The digest has to mean the same thing to every process that reads it.

    Computed here by git itself, with no PowerShell in the path at all: if the
    recorded value depended on the shell that produced it, a prepare under one
    edition could never be finalized under another.
    """
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    recorded = behind.read_control_state()["sync"]["index"]["tree"]

    assert recorded == behind.out(behind.root, "write-tree")
    assert re.fullmatch(r"[0-9a-f]{40}", recorded), recorded


def test_an_already_contained_branch_is_a_named_no_op(lane: DrillRepo) -> None:
    """Not a refusal and not a merge: there is nothing to stage and no run."""
    before = _snapshot(lane)

    result = _sync_prepare(lane, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "SYNC_CLASSIFICATION: SYNC_NOT_REQUIRED" in text
    assert f"already contains {ORIGIN_MASTER}; no run was started" in text
    assert lane.read_control_state() is None
    assert not (lane.common_dir / "MERGE_HEAD").exists()
    _assert_no_mutation(lane, before)


@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("no-upstream", "SYNC_ANOMALY_NO_UPSTREAM"),
        ("master-upstream", "SYNC_ANOMALY_FOREIGN_UPSTREAM"),
        ("unpushed", "SYNC_ANOMALY_UNPUSHED"),
        ("behind-upstream", "SYNC_ANOMALY_BEHIND_UPSTREAM"),
        ("diverged", "SYNC_ANOMALY_DIVERGED_FROM_UPSTREAM"),
    ],
)
def test_an_upstream_anomaly_blocks_by_name_without_merging(
    tmp_path: Path, scenario: str, expected: str
) -> None:
    """The two D14 conditions sync reuses verbatim.

    They are fatal rather than cosmetic because finalize pushes to the upstream:
    a lane branch tracking origin/master would push a lane merge onto master, and
    one that is not level with its own upstream stages the merge on a base the
    remote does not have.
    """
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    if scenario == "no-upstream":
        repo.lane_branch(LANE, upstream=Upstream.NONE)
    elif scenario == "master-upstream":
        repo.lane_branch(LANE, upstream=Upstream.MASTER)
    else:
        repo.lane_branch(LANE)
    repo.advance_origin(DEFAULT_BRANCH, commits=1)
    if scenario in ("unpushed", "diverged"):
        repo.write("unpushed.txt", "local only\n")
        repo.commit("unpushed lane work")
    if scenario in ("behind-upstream", "diverged"):
        repo.advance_origin(LANE, commits=1)
    before = _snapshot(repo)

    result = _sync_prepare(repo, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert expected in text
    assert repo.read_control_state() is None
    assert not (repo.common_dir / "MERGE_HEAD").exists()
    _assert_no_mutation(repo, before)


def test_a_branch_that_is_not_checked_out_is_refused(behind: DrillRepo) -> None:
    """The merge lands in this worktree, so it lands on the branch that is in it."""
    behind.git(behind.root, "switch", DEFAULT_BRANCH)
    before = _snapshot(behind)

    result = _sync_prepare(behind, "-Branch", LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"'{LANE}' is not the branch checked out in" in text
    assert behind.read_control_state() is None
    _assert_no_mutation(behind, before)


# --- (e) sync prepare: the conflict decision point -------------------------

def test_a_conflict_holds_the_run_and_leaves_the_merge_for_a_human(
    conflicted: DrillRepo,
) -> None:
    """Reachable by design.

    D14 made conflicts structurally impossible in `prepare` -- once origin/master
    is contained in the target and master is fast-forwarded, the merge base is
    master itself -- and D20 recorded that they belong to lane sync instead. This
    is that state: the tool stops, keeps MERGING, and decides nothing.
    """
    pre_run = conflicted.sha(f"refs/heads/{LANE}")
    master = conflicted.tracking_tip(DEFAULT_BRANCH)

    result = _sync_prepare(conflicted, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_CONFLICT, text
    assert _result_block(result)["RESULT"] == "BLOCKED"
    assert "merge conflict - run held at SYNC_CONFLICT" in text
    assert "resolving it is a human decision" in text
    assert f"RUN_PRE_SYNC_TIP: {pre_run}" in text

    assert (conflicted.common_dir / "MERGE_HEAD").is_file(), "MERGING must be preserved"
    assert conflicted.out(
        conflicted.root, "diff", "--name-only", "--diff-filter=U"
    ) == CONTESTED
    # Nothing beyond the merge attempt: no commit, no moved ref.
    assert conflicted.sha(f"refs/heads/{LANE}") == pre_run
    assert conflicted.origin_tip(LANE) == pre_run

    state = conflicted.read_control_state()
    assert state is not None
    assert state["phase"] == "SYNC_CONFLICT"
    assert state["state_hashes"]["index_state"] == "MERGING_CONFLICTED"
    assert state["state_hashes"]["return_tip"] == pre_run
    assert state["state_hashes"]["origin_master"] == master
    assert state["sync"]["index"] is None, "nothing is bound while the index is conflicted"


def test_abort_from_a_conflict_restores_the_pre_run_state(
    conflicted: DrillRepo,
) -> None:
    """The D16 contract, reused unchanged: for a sync the recorded return branch
    IS the lane branch, so the same code proves the same three things."""
    pre_run = conflicted.sha(f"refs/heads/{LANE}")
    assert _sync_prepare(conflicted, "-Apply").returncode == EXIT_CONFLICT

    result = conflicted.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "merge aborted" in text
    assert f"return branch verified at pre-run SHA {pre_run}" in text
    assert not (conflicted.common_dir / "MERGE_HEAD").exists()
    assert conflicted.checked_out == LANE
    assert conflicted.sha(f"refs/heads/{LANE}") == pre_run
    assert conflicted.out(conflicted.root, "status", "--porcelain") == ""
    assert conflicted.read_control_state() is None
    closed = list(conflicted.archived_states().values())
    assert [(entry["operation_kind"], entry["phase"]) for entry in closed] == [
        ("sync", "ABORTED")
    ]


def test_a_staged_resolution_is_picked_up_and_bound(conflicted: DrillRepo) -> None:
    """The human decision returns to the tool as a verified continuation.

    Without this the phase would be a dead end with only `abort` out of it, and
    the controller would stop one step short of the thing it exists for.
    """
    assert _sync_prepare(conflicted, "-Apply").returncode == EXIT_CONFLICT
    run_id = conflicted.read_control_state()["run_id"]
    conflicted.write(CONTESTED, "resolved by a person\n")
    conflicted.git(conflicted.root, "add", CONTESTED)

    result = _sync_prepare(conflicted, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "conflict resolved and staged" in text
    assert "state-hash binding holds" in text
    state = conflicted.read_control_state()
    assert state["run_id"] == run_id, "the resolution belongs to the run that stopped"
    assert state["phase"] == "SYNC_PREPARED"
    assert state["sync"]["index"]["tree"] == conflicted.out(conflicted.root, "write-tree")


def test_an_unstaged_resolution_is_refused(conflicted: DrillRepo) -> None:
    assert _sync_prepare(conflicted, "-Apply").returncode == EXIT_CONFLICT
    conflicted.write(CONTESTED, "edited but never staged\n")
    before = conflicted.read_control_state()

    result = _sync_prepare(conflicted, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "merge/index state is 'MERGING_CONFLICTED'; the resolution is not staged" in text
    assert conflicted.read_control_state() == before


# --- (f) sync finalize -----------------------------------------------------

def test_finalize_commits_the_bound_tree_and_publishes_it(behind: DrillRepo) -> None:
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    state = behind.read_control_state()
    bound = state["sync"]["index"]["tree"]
    base = state["sync"]["base"]

    result = _sync_finalize(behind, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"commit carries the bound tree {bound}" in text
    head = behind.sha(f"refs/heads/{LANE}")
    assert behind.out(behind.root, "rev-parse", "HEAD^{tree}") == bound
    assert behind.origin_tip(LANE) == head
    assert behind.is_ancestor(base, LANE), "the branch must contain what it merged"
    assert not (behind.common_dir / "MERGE_HEAD").exists()
    assert behind.out(behind.root, "status", "--porcelain") == ""
    assert behind.read_control_state() is None
    closed = list(behind.archived_states().values())
    assert [(entry["operation_kind"], entry["phase"]) for entry in closed] == [
        ("sync", "SYNCED")
    ]


def test_an_unrelated_staged_file_refuses_the_finalize(behind: DrillRepo) -> None:
    """"Only the bound sync" is not a promise, it is a digest comparison.

    The finalize commit is built from the index, so anything else staged into it
    changes the tree the run bound to -- and that is the whole check.
    """
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    bound = behind.read_control_state()["sync"]["index"]["tree"]
    behind.write("unrelated.txt", "not part of the verified sync\n")
    behind.git(behind.root, "add", "unrelated.txt")
    head_before = behind.sha(f"refs/heads/{LANE}")

    result = _sync_finalize(behind, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"RECORDED_TREE: {bound}" in text
    assert f"LIVE_TREE: {behind.out(behind.root, 'write-tree')}" in text
    assert f"is not the bound {bound}" in text
    assert behind.sha(f"refs/heads/{LANE}") == head_before, "nothing was committed"
    assert behind.read_control_state()["phase"] == "SYNC_PREPARED"


def test_an_out_of_band_edit_after_prepare_blocks_naming_the_digest(
    behind: DrillRepo,
) -> None:
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    bound = behind.read_control_state()["sync"]["index"]["tree"]
    behind.write(CONTESTED, "edited after the verification\n")
    head_before = behind.sha(f"refs/heads/{LANE}")

    result = _sync_finalize(behind, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"RECORDED_TREE: {bound}" in text
    assert "LIVE_TREE:" in text
    assert f"[BLOCK] UNSTAGED - '{CONTESTED}'" in text
    assert behind.sha(f"refs/heads/{LANE}") == head_before
    assert behind.read_control_state()["phase"] == "SYNC_PREPARED"


def test_a_failed_push_holds_the_commit_and_continues_when_the_remote_returns(
    behind: DrillRepo,
) -> None:
    """D18's second partial state: committed, publication unproven."""
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    run_id = behind.read_control_state()["run_id"]
    _break_push(behind)

    blocked = _sync_finalize(behind, "-Apply")
    text = _output(blocked)

    assert blocked.returncode == EXIT_BLOCKED, text
    assert f"run stays at {PHASE_SYNC_PENDING}" in text
    assert "The commit is kept" in text
    committed = behind.sha(f"refs/heads/{LANE}")
    state = behind.read_control_state()
    assert state["phase"] == PHASE_SYNC_PENDING
    assert state["sync"]["commit"] == committed
    assert behind.origin_tip(LANE) != committed

    refused = behind.run_dev_lanes("abort")
    assert refused.returncode == EXIT_ILLEGAL, _output(refused)
    assert f"abort is not valid from '{PHASE_SYNC_PENDING}' (D18)" in _output(refused)

    _restore_push(behind)
    result = _sync_finalize(behind, "-Apply")
    assert result.returncode == EXIT_OK, _output(result)
    assert f"continue {run_id} from {PHASE_SYNC_PENDING}" in _output(result)
    assert behind.origin_tip(LANE) == committed
    assert behind.read_control_state() is None


def test_finalize_without_a_prepared_sync_is_an_illegal_phase(lane: DrillRepo) -> None:
    result = _sync_finalize(lane, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "illegal phase" in text
    assert lane.read_control_state() is None


# --- (g) D4: preview and apply share no verdict ---------------------------

def test_an_assign_preview_mutates_nothing_and_apply_re_proves_it_itself(
    fresh: DrillRepo,
) -> None:
    """The property the split exists for.

    The preview passes, the world changes, and -Apply refuses -- because it
    re-derives every precondition rather than trusting the verdict a previous
    invocation printed.
    """
    before = _snapshot(fresh)
    preview = _assign(fresh, NEW_LANE)
    text = _output(preview)

    assert preview.returncode == EXIT_OK, text
    assert "PREVIEW OK" in text
    assert "PREVIEW ONLY - nothing was mutated." in text
    assert f"switch -c {NEW_LANE} --no-track {ORIGIN_MASTER}" in text
    assert f"push -u origin {NEW_LANE}" in text
    _assert_no_mutation(fresh, before)
    assert fresh.read_control_state() is None

    fresh.git(fresh.root, "branch", NEW_LANE, f"refs/remotes/{ORIGIN_MASTER}")

    applied = _assign(fresh, NEW_LANE, "-Apply")
    assert applied.returncode == EXIT_BLOCKED, _output(applied)
    assert f"[BLOCK] BRANCH_LOCAL - refs/heads/{NEW_LANE} already exists" in _output(applied)


def test_a_sync_preview_mutates_nothing_and_apply_re_proves_it_itself(
    behind: DrillRepo,
) -> None:
    before = _snapshot(behind)
    fetch_before = behind.fetch_record()

    preview = _sync_prepare(behind)
    text = _output(preview)

    assert preview.returncode == EXIT_OK, text
    assert "PREVIEW OK" in text
    assert f"merge --no-ff --no-commit {ORIGIN_MASTER}" in text
    assert behind.read_control_state() is None
    assert not (behind.common_dir / "MERGE_HEAD").exists()
    _assert_no_mutation(behind, before)
    assert behind.fetch_record() == fetch_before, "a preview does not even fetch"

    behind.write("scratch.txt", "the world moved between the two commands\n")

    applied = _sync_prepare(behind, "-Apply")
    assert applied.returncode == EXIT_BLOCKED, _output(applied)
    assert "[BLOCK] WORKTREE - has uncommitted changes" in _output(applied)
    assert behind.read_control_state() is None


def test_a_finalize_preview_mutates_nothing_and_apply_re_proves_it_itself(
    behind: DrillRepo,
) -> None:
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    before = _snapshot(behind)
    state_before = behind.read_control_state()

    preview = _sync_finalize(behind)
    text = _output(preview)

    assert preview.returncode == EXIT_OK, text
    assert "PREVIEW OK" in text
    assert "commit --no-edit" in text
    assert f"push origin {LANE}" in text
    _assert_no_mutation(behind, before)
    assert behind.read_control_state() == state_before

    behind.write("unrelated.txt", "staged between preview and apply\n")
    behind.git(behind.root, "add", "unrelated.txt")

    applied = _sync_finalize(behind, "-Apply")
    assert applied.returncode == EXIT_BLOCKED, _output(applied)
    assert "the index moved after prepare" in _output(applied)


def test_apply_is_refused_on_the_integration_commands(lane: DrillRepo) -> None:
    """D4 scopes the split: the integration commands keep the phase model, because
    a merge preview is the merge."""
    result = lane.run_dev_lanes("prepare", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "-Apply is valid only for: assign, sync, retire, park, recover" in text


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (("sync",), "sync requires an action: prepare | finalize"),
        (("sync", "lock"), "sync requires an action: prepare | finalize"),
        (("recover", "prepare"), "recover requires an action: lock | resume | abort"),
        (("status", "prepare"), "'status' takes no second action token"),
    ],
    ids=["sync-none", "sync-lock", "recover-prepare", "status-prepare"],
)
def test_the_second_token_is_validated_against_the_command(
    lane: DrillRepo, argv: tuple[str, ...], expected: str
) -> None:
    result = lane.run_dev_lanes(*argv)
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert expected in text


def test_new_branch_is_rejected_outside_assign(lane: DrillRepo) -> None:
    result = lane.run_dev_lanes("status", "-NewBranch", NEW_LANE)
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "-NewBranch is valid only for 'assign'" in text


# --- (h) status and the D8 block over the new surface ---------------------

def test_status_renders_the_new_kinds_and_phases(behind: DrillRepo) -> None:
    assert _sync_prepare(behind, "-Apply").returncode == EXIT_OK
    state = behind.read_control_state()

    result = behind.run_dev_lanes("status")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "OPERATION: sync" in text
    assert "RUN_PHASE: SYNC_PREPARED" in text
    assert f"RUN_SYNC_TREE: {state['sync']['index']['tree']}" in text
    assert f"RUN_SYNC_MERGE_HEAD: {state['sync']['base']}" in text
    assert "RUN_SYNC_VERIFICATION: DECLARED" in text
    assert "PHASE: SYNC_PREPARED (this branch)" in text


def test_status_renders_an_assign_run(fresh: DrillRepo) -> None:
    _break_push(fresh)
    assert _assign(fresh, NEW_LANE, "-Apply").returncode == EXIT_BLOCKED

    result = fresh.run_dev_lanes("status")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "OPERATION: assign" in text
    assert f"RUN_PHASE: {PHASE_ASSIGN_PENDING}" in text
    assert f"RUN_NEW_BRANCH: {NEW_LANE}" in text
    assert f"RUN_UPSTREAM: origin/{NEW_LANE}" in text


@pytest.mark.parametrize(
    ("scenario", "result_value", "exit_code"),
    [
        ("assign-preview", "PASS", EXIT_OK),
        ("assign-blocked", "BLOCKED", EXIT_BLOCKED),
        ("sync-conflict", "BLOCKED", EXIT_CONFLICT),
        ("sync-illegal", "BLOCKED", EXIT_ILLEGAL),
    ],
)
def test_every_new_terminal_path_emits_the_result_block(
    conflicted: DrillRepo, scenario: str, result_value: str, exit_code: int
) -> None:
    if scenario == "assign-preview":
        result = _assign(conflicted, NEW_LANE)
    elif scenario == "assign-blocked":
        result = _assign(conflicted, "not_a_lane_branch", "-Apply")
    elif scenario == "sync-conflict":
        result = _sync_prepare(conflicted, "-Apply")
    else:
        result = _sync_finalize(conflicted, "-Apply")

    block = _result_block(result)
    assert block["RESULT"] == result_value, _output(result)
    assert block["EXIT_CODE"] == str(exit_code)
    assert block["RUN_ID"].startswith("run:")
    assert block["RECEIPT_PATH"] == ""


# --- (i) D17 as a static property of the implementation -------------------

def test_git_is_only_reachable_through_the_single_wrapper() -> None:
    """What makes the grep below exhaustive rather than a sample.

    Every git call in this tool goes through Invoke-Git, so a static check over
    its call sites covers the whole mutation surface. If a second call path ever
    appeared, the forbidden-verb drill would still pass while being blind to it.

    BL-147 AP-5d (PL R6): Invoke-Git starts git through the bounded runner, so
    the executable is resolved in exactly one place and read in exactly one, and
    nothing calls git with the unbounded `&` operator any more.
    """
    assert not [line for _, line in _executable_lines() if re.search(r"&\s*git\b", line)]
    readers = {
        name for name, line in _executable_lines() if "Get-GitExecutable" in line
    }
    assert readers == {"Get-GitExecutable", "Invoke-Git"}, readers


def test_every_external_call_runs_under_a_declared_floor() -> None:
    """PL R6: git, the canonical python and dep_surface - the three ways this
    controller starts a process - all go through Invoke-BoundedProcess, and no
    function starts a native command with the call operator."""
    starters = {
        name for name, line in _executable_lines()
        if "Invoke-BoundedProcess" in line and not line.lstrip().startswith("function")
    }
    assert starters == {"Invoke-Git", "Invoke-CanonicalPython"}, starters
    assert any(name == "Invoke-DepSurface" and "Invoke-CanonicalPython" in line
               for name, line in _executable_lines())
    native = [
        (name, line) for name, line in _executable_lines()
        if re.search(r"&\s*\$(py|python|Pwsh|exe)\b", line)
    ]
    assert native == [], native


@pytest.mark.parametrize(
    "verb",
    ["'reset'", "'--hard'", "'clean'", "'stash'", "'--force'", "'-D'",
     "'cherry-pick'", "'rebase'", "'--force-with-lease'"],
)
def test_no_command_can_reach_a_forbidden_mutation(verb: str) -> None:
    """D17's absolute row: forbidden for every command, without exception."""
    offenders = [line for _, line in _executable_lines() if verb in line]
    assert offenders == [], f"dev-lanes.ps1 must never issue git {verb}: {offenders}"


def test_the_publication_verbs_appear_only_where_the_matrix_allows_them() -> None:
    """The blanket "never commits or pushes" invariant is gone (D17), so the
    static check becomes a containment check instead of an absence one: commit and
    push exist, and only in the functions the matrix names."""
    allowed = {
        "'commit'": {"Cmd-SyncFinalize"},
        "'push'": {"Invoke-AssignPush", "Invoke-SyncPush", "Invoke-RetireRemoteDelete"},
    }
    for verb, functions in allowed.items():
        found = {
            name for name, line in _executable_lines()
            if f"Invoke-Git @({verb}" in line
        }
        assert found == functions, f"git {verb} is issued from {found}, not {functions}"


def test_the_header_states_the_d17_mutation_matrix() -> None:
    header = _tool_source().split("#>", 1)[0]
    assert "MUTATION MATRIX (D17)" in header
    for command in ("status", "selfcheck", "preflight", "assign", "sync prepare",
                    "sync finalize", "prepare", "verify", "abort", "release",
                    "retire", "park", "recover lock", "recover resume", "recover abort"):
        assert re.search(rf"^\s+{re.escape(command)}\s{{2,}}", header, re.MULTILINE), command
    assert "FORBIDDEN FOR EVERY COMMAND, without exception:" in header
    assert "reset --hard | clean | stash | unleased force-push | branch -D" in header
    # The superseded blanket invariant may still be QUOTED - the header explains
    # what replaced it and why - but never restated as something still true.
    flat = " ".join(header.split())
    assert "no longer holds and is replaced by per-command precision" in flat
    old_claim = "never commits, pushes, resets, cleans, stashes, forces, or resolves conflicts"
    assert flat.count(old_claim) == 1
    assert f'"{old_claim}" no longer holds' in flat


def test_the_control_state_archive_holds_one_entry_per_terminal_run(
    fresh: DrillRepo,
) -> None:
    """Two lifecycle runs in one lane, each archived out of the active slot."""
    assert _assign(fresh, NEW_LANE, "-Apply").returncode == EXIT_OK
    fresh.advance_origin(DEFAULT_BRANCH, commits=1)
    assert _sync_prepare(fresh, "-Apply").returncode == EXIT_OK
    assert _sync_finalize(fresh, "-Apply").returncode == EXIT_OK

    archive = fresh.common_dir / CONTROL_STATE_ARCHIVE_DIRNAME
    closed = list(fresh.archived_states().values())
    assert archive.is_dir()
    assert sorted((entry["operation_kind"], entry["phase"]) for entry in closed) == [
        ("assign", "ASSIGNED"), ("sync", "SYNCED"),
    ]
    assert fresh.read_control_state() is None


# --- BL-147 AP-5d: parked worktrees, and why a sync refuses (R3, R5) -------

PARK_RECORD = "gepetto-park-record.json"


def _park(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes("park", *extra)


def _park_record(repo: DrillRepo) -> dict | None:
    path = Path(repo.out(repo.root, "rev-parse", "--absolute-git-dir")) / PARK_RECORD
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def test_assign_from_a_parked_worktree_consumes_the_park_record(lane: DrillRepo) -> None:
    """Composition B. Assign cuts a fresh branch whatever the worktree was parked
    from; the park is reported, recorded as the run's return branch, and the
    record is gone once the worktree is on its new branch."""
    assert _park(lane, "-Apply").returncode == EXIT_OK
    assert _park_record(lane)["return_branch"] == LANE

    result = _assign(lane, NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "RETURN_POSITION: parked at" in text
    assert lane.checked_out == NEW_LANE
    assert lane.upstream_of(NEW_LANE) == f"origin/{NEW_LANE}"
    assert _park_record(lane) is None
    closed = [entry for entry in lane.archived_states().values()
              if entry["operation_kind"] == "assign"]
    assert [entry["assign"]["return_branch"] for entry in closed] == [LANE]


def test_a_parked_worktree_is_restored_and_synced_without_hand_run_git(
    behind: DrillRepo,
) -> None:
    """Composition C, the recorded case. `sync prepare` on a parked worktree
    syncs the branch its park returns to: the switch back is the tool's own
    restore, the merge follows, and finalize publishes it."""
    assert _park(behind, "-Apply").returncode == EXIT_OK
    assert behind.is_detached()

    preview = _sync_prepare(behind)
    assert preview.returncode == EXIT_OK, _output(preview)
    assert f"switch {LANE}   (restore the parked worktree)" in _output(preview)
    assert behind.is_detached(), "a preview restores nothing"

    result = _sync_prepare(behind, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"restored to '{LANE}'" in text
    assert "phase: SYNC_PREPARED" in text
    assert behind.checked_out == LANE
    assert _park_record(behind) is None

    finalized = _sync_finalize(behind, "-Apply")
    assert finalized.returncode == EXIT_OK, _output(finalized)
    assert behind.is_ancestor(f"refs/remotes/{ORIGIN_MASTER}", LANE)


@pytest.mark.parametrize(
    ("scenario", "reason"),
    [
        ("detached", "DETACHED"),
        ("dirty", "DIRTY"),
        ("behind-upstream", "BEHIND_UPSTREAM"),
        ("not-checked-out", "NOT_CHECKED_OUT"),
    ],
)
def test_a_refused_sync_names_one_distinct_reason(
    tmp_path: Path, scenario: str, reason: str,
) -> None:
    """R5: a detached worktree, a dirty one and a branch behind its own upstream
    are three different refusals, each with its own reason code - not one
    "not the branch checked out (that is '')"."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.advance_origin(DEFAULT_BRANCH, commits=1)
    if scenario == "detached":
        repo.git(repo.root, "switch", "--detach", f"refs/remotes/{ORIGIN_MASTER}")
    elif scenario == "dirty":
        repo.write("scratch.txt", "uncommitted\n")
    elif scenario == "behind-upstream":
        repo.advance_origin(LANE, commits=1)
    else:
        repo.git(repo.root, "switch", DEFAULT_BRANCH)

    result = _sync_prepare(repo, "-Branch", LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"SYNC_REASON: {reason}" in text
    assert repo.read_control_state() is None
    assert not (repo.common_dir / "MERGE_HEAD").exists()
    if scenario == "detached":
        assert "that is '')" not in text
        assert "with no valid park record - assign a lane branch here" in text


def test_a_parked_worktree_does_not_sync_a_branch_it_was_not_parked_from(
    behind: DrillRepo,
) -> None:
    assert _park(behind, "-Apply").returncode == EXIT_OK
    head = behind.sha("HEAD")

    result = _sync_prepare(behind, "-Branch", NEW_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "SYNC_REASON: DETACHED" in text
    assert f"parked from '{LANE}' - sync -Branch {LANE} restores it" in text
    assert behind.is_detached() and behind.sha("HEAD") == head


def test_a_return_branch_that_moved_on_the_remote_is_reported_not_repaired(
    behind: DrillRepo,
) -> None:
    """R3 staleness: the remote moved the branch the park returns to. The sync
    names it, prints the recovery command, and restores nothing."""
    assert _park(behind, "-Apply").returncode == EXIT_OK
    local_tip = behind.sha(f"refs/heads/{LANE}")
    behind.advance_origin(LANE, commits=1)
    head = behind.sha("HEAD")

    result = _sync_prepare(behind, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "SYNC_REASON: RETURN_STALE" in text
    assert f"origin/{LANE} moved since the park" in text
    assert f"fetch origin {LANE}:{LANE}" in text
    assert behind.is_detached() and behind.sha("HEAD") == head
    assert behind.sha(f"refs/heads/{LANE}") == local_tip, "never silently repaired"
    assert _park_record(behind) is not None
    assert behind.read_control_state() is None
