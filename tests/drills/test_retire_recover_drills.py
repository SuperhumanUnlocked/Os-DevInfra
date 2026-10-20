"""Drills for the retire and recover lifecycle commands."""

from __future__ import annotations

from tests.process_support import fixture_binding

from tests.process_support import bound_controller

import json
import re
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    DEFAULT_BRANCH,
    DrillRepo,
    OwnerIdentity,
    build_drill_repo,
    current_owner,
    requires_git,
    requires_powershell,
)
from tests.drills.drill_harness import (
    break_push as _break_push,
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
    read_state as _state,
)
from tests.drills.drill_harness import (
    result_block as _result_block,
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

LANE = "Lane1_Feature_BL999_Drill_Lane"
OTHER_LANE = "Lane2_Feature_BL998_Drill_Other"
RETURN_BRANCH = "Lane1_Feature_BL997_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"

PHASE_RETIRING = "RETIRING"
PHASE_RETIRE_PENDING = "RETIRE_REMOTE_DELETED_PENDING_LOCAL_DELETE"
PHASE_ASSIGN_PENDING = "ASSIGN_LOCAL_CREATED_PENDING_PUSH"


# --- shared plumbing -------------------------------------------------------

def _snapshot(repo: DrillRepo) -> dict[str, str]:
    """Baseline taken past the fetch these commands perform themselves.

    A fetch is a declared mutation of `retire` (D17) and precedes every proof it
    runs, so a baseline taken before it would make each comparison a statement
    about the fetch instead of about the gate.
    """
    repo.fetch()
    return repo.snapshot_refs()


def _assert_no_mutation(repo: DrillRepo, before: dict[str, str]) -> None:
    """Every ref, HEAD and the worktree exactly as they were."""
    after = repo.snapshot_refs()
    assert after == before, {
        key: (before.get(key), after.get(key))
        for key in set(before) | set(after)
        if before.get(key) != after.get(key)
    }


def _retire(repo: DrillRepo, branch: str = LANE, *extra: str):
    return repo.run_dev_lanes("retire", "-Branch", branch, *extra)


def _recover(repo: DrillRepo, action: str, *extra: str):
    return repo.run_dev_lanes("recover", action, *extra)


def _remote_has(repo: DrillRepo, branch: str) -> bool:
    """Read the bare origin itself, not a remote-tracking ref this repo fetched.

    Whether the delete reached the remote is the claim under test in most of this
    module, and a tracking ref is this clone's memory of the remote, not the
    remote.
    """
    listed = repo.out(repo.origin, "for-each-ref", "--format=%(refname)", "refs/heads")
    return f"refs/heads/{branch}" in listed.splitlines()


def _orphan(repo: DrillRepo, *, owner: OwnerIdentity | None = None) -> dict:
    """Rewrite the ACTIVE run's owner triple, leaving everything else untouched.

    The run itself is real -- it was produced by driving the tool -- so the drill
    changes exactly the one thing it means to test: who is recorded as owning it.
    """
    state = repo.read_control_state()
    assert state is not None, "no active run to orphan"
    mine = current_owner()
    effective = owner if owner is not None else OwnerIdentity(
        _dead_pid(), mine.host, mine.process_start_time
    )
    state["owner"] = effective.to_dict()
    repo.control_state_path().write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return state


def _reject_push(repo: DrillRepo) -> None:
    """Refuse the push locally while the remote stays perfectly readable.

    `pushurl` breaks the transport and the re-read with it; a `pre-push` hook
    that exits non-zero separates the two, which is what tells the "lease held,
    push failed" case apart from the "cannot tell" one.
    """
    hooks = repo.base / "reject-hooks"
    hooks.mkdir(exist_ok=True)
    hook = hooks / "pre-push"
    _write_hook(hook, [
        "cat >/dev/null",
        "echo 'drill: push refused by hook' >&2",
        "exit 1",
    ])
    repo.git(repo.root, "config", "--local", "core.hooksPath", hooks.as_posix())


def _write_hook(path: Path, body: list[str]) -> None:
    """A POSIX-sh hook with LF endings, whatever the checkout does to text."""
    text = '\n'.join(["#!/bin/sh", *body, ""])
    path.write_text(text, encoding="utf-8", newline='\n')
    path.chmod(0o755)


def _arm_lease_race(repo: DrillRepo, branch: str) -> tuple[str, str]:
    """Move ``origin/<branch>`` inside the window the lease exists to close.

    A `pre-push` hook is the only seam that lands strictly between the proof and
    the ref update: git runs it after the command has fetched, measured both
    containments and built its lease, and before the receiving side compares that
    lease against what the ref actually holds. The hook therefore reproduces the
    real race -- a colleague pushing in the seconds the retirement takes -- rather
    than a stale view of the remote arranged in advance.

    The commit is created up front and the origin ref is put BACK, so the hook
    only has to move a ref: no clone, no network and no timing inside the window.
    The drill's own hooks path replaces the mirrored master guard for the duration,
    which changes nothing under test -- that guard polices refs/heads/master only.

    Returns (proved tip, raced tip).
    """
    advance = repo.advance_origin(branch, commits=1, fetch=False)
    repo.git(repo.origin, "update-ref", f"refs/heads/{branch}", advance.previous_tip)
    hooks = repo.base / "race-hooks"
    hooks.mkdir(exist_ok=True)
    marker = (repo.base / "race-fired").as_posix()
    hook = hooks / "pre-push"
    hook.write_text(
        "#!/bin/sh\n"
        f'if [ -f "{marker}" ]; then cat >/dev/null; exit 0; fi\n'
        f'touch "{marker}"\n'
        f'git --git-dir="{repo.origin.as_posix()}" update-ref '
        f"refs/heads/{branch} {advance.new_tip}\n"
        "cat >/dev/null\n"
        "exit 0\n",
        encoding="utf-8", newline="\n",
    )
    hook.chmod(0o755)
    repo.git(repo.root, "config", "--local", "core.hooksPath", hooks.as_posix())
    return advance.previous_tip, advance.new_tip


# --- fixtures --------------------------------------------------------------

@pytest.fixture
def retirable(tmp_path: Path) -> DrillRepo:
    """The retirement-pending shape of master.md 2.10.5, standing on master.

    The lane's work is landed on ``origin/master`` out of band (that is what
    integration does), the worktree is moved off the lane branch -- a branch
    checked out anywhere is not retirable -- and local master is fast-forwarded so
    git's own `-d` check agrees with the containment proof. The drill that wants
    them to DISAGREE is the one that skips that last step.
    """
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.merge_into_origin_master(LANE)
    repo.git(repo.root, "switch", DEFAULT_BRANCH)
    repo.git(repo.root, "merge", "--ff-only", f"refs/remotes/{ORIGIN_MASTER}")
    return repo


@pytest.fixture
def unmergeable(tmp_path: Path) -> DrillRepo:
    """The same retirement, with local master left behind origin/master.

    Both containment proofs hold -- they are measured against ``origin/master``,
    which does contain the lane -- while this worktree's HEAD does not. Until
    BL-147 AP-5d git's `-d` fell back to that HEAD once the remote ref was gone
    and refused a proven-merged branch (F084); `retire` now points git's own
    check at the proof basis (PL R2), so this shape retires cleanly.
    """
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.merge_into_origin_master(LANE)
    repo.git(repo.root, "switch", DEFAULT_BRANCH)
    return repo


def _hold_local_delete(repo: DrillRepo, branch: str = LANE) -> Path:
    """Make git ITSELF refuse the local delete of ``branch``, while a marker exists.

    A `reference-transaction` hook aborts any transaction that deletes
    ``refs/heads/<branch>`` (new value all zeros) in the `prepared` state, so
    `branch -d` fails the way a real refusal does -- after the remote half is
    published -- and nothing else is touched: ordinary ref updates, the fetch
    and the remote delete all pass. Removing the marker is the repair.
    """
    hooks = repo.base / "hold-hooks"
    hooks.mkdir(exist_ok=True)
    marker = repo.base / "hold-local-delete"
    marker.write_text("held\n", encoding="utf-8")
    _write_hook(hooks / "reference-transaction", [
        'if [ "$1" != prepared ]; then cat >/dev/null; exit 0; fi',
        f'if [ -f "{marker.as_posix()}" ] && grep -q " 0\\{{40\\}} refs/heads/{branch}$"; then',
        "    echo 'drill: local delete held' >&2",
        "    exit 1",
        "fi",
        "cat >/dev/null",
        "exit 0",
    ])
    repo.git(repo.root, "config", "--local", "core.hooksPath", hooks.as_posix())
    return marker


@pytest.fixture
def held(tmp_path: Path) -> DrillRepo:
    """A proven retirement whose local `-d` git refuses: the D18 pending path.

    The shape is `unmergeable` -- stale HEAD, so the drill also proves the stale
    HEAD is no longer what decides -- plus the hold above.
    """
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.merge_into_origin_master(LANE)
    repo.git(repo.root, "switch", DEFAULT_BRANCH)
    _hold_local_delete(repo)
    return repo


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root on a return branch, with a separate target branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track",
             f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


@pytest.fixture
def fresh(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root sitting on master, with no lane branch yet."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    return repo


# --- (a) retire: the proofs, before anything is deleted --------------------

def test_retire_never_defaults_to_the_checked_out_branch(retirable: DrillRepo) -> None:
    """Every other command acts on the lane it stands in; this one deletes."""
    before = _snapshot(retirable)

    result = retirable.run_dev_lanes("retire", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "retire requires -Branch" in text
    assert "never defaults to the checked-out branch" in text
    assert _state(retirable) is None
    _assert_no_mutation(retirable, before)


def test_the_preview_names_every_proof_and_mutates_nothing(retirable: DrillRepo) -> None:
    """D4/D13: the preview is the command list plus a verdict per precondition."""
    before = _snapshot(retirable)
    lane_tip = retirable.sha(f"refs/heads/{LANE}")

    result = _retire(retirable)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"[OK] BRANCH_LOCAL - refs/heads/{LANE} at {lane_tip}" in text
    assert f"[OK] BRANCH_REMOTE - origin/{LANE} at {lane_tip}" in text
    assert "[OK] WORKTREE_OCCUPANCY - checked out in no worktree" in text
    assert f"[OK] CONTAINMENT_LOCAL - 0 commits in {ORIGIN_MASTER}..refs/heads/{LANE}" in text
    assert (
        f"[OK] CONTAINMENT_REMOTE - 0 commits in "
        f"{ORIGIN_MASTER}..refs/remotes/origin/{LANE}"
    ) in text
    assert f"push --force-with-lease=refs/heads/{LANE}:{lane_tip} origin --delete {LANE}" in text
    assert f"branch -d {LANE}" in text
    assert "-Apply is the operator confirming intent" in text
    assert "PREVIEW ONLY - nothing was mutated." in text

    assert _state(retirable) is None
    assert _remote_has(retirable, LANE)
    _assert_no_mutation(retirable, before)


def test_a_branch_checked_out_in_a_worktree_is_refused(tmp_path: Path) -> None:
    """`git worktree list` is the enumeration source: the occupant is NAMED.

    Refusing here rather than at `branch -d` is the whole point -- git's own
    refusal would arrive after the remote branch had already been deleted.
    """
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.merge_into_origin_master(LANE)
    before = _snapshot(repo)

    result = _retire(repo, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"[BLOCK] WORKTREE_OCCUPANCY - checked out in {repo.root}" in text
    assert f"'{LANE}' is checked out in {repo.root}" in text
    assert "Nothing was deleted, locally or remotely." in text
    assert _state(repo) is None
    assert _remote_has(repo, LANE)
    _assert_no_mutation(repo, before)


def test_a_local_tip_outside_origin_master_is_named_as_the_local_one(
    tmp_path: Path,
) -> None:
    """Local and remote containment fail differently and get different lines."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    repo.merge_into_origin_master(LANE)
    repo.write("unpushed.txt", "local work nobody has seen\n")
    repo.commit("a commit that never left this clone")
    repo.git(repo.root, "switch", DEFAULT_BRANCH)
    repo.git(repo.root, "merge", "--ff-only", f"refs/remotes/{ORIGIN_MASTER}")
    before = _snapshot(repo)

    result = _retire(repo, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"[BLOCK] CONTAINMENT_LOCAL - 1 commit(s) in {ORIGIN_MASTER}..refs/heads/{LANE}" in text
    assert f"[OK] CONTAINMENT_REMOTE - 0 commits in {ORIGIN_MASTER}..refs/remotes/origin/{LANE}" in text
    assert f"local '{LANE}' carries 1 commit(s) outside {ORIGIN_MASTER}" in text
    assert _state(repo) is None
    assert _remote_has(repo, LANE)
    _assert_no_mutation(repo, before)


def test_a_remote_tip_outside_origin_master_is_named_as_the_remote_one(
    retirable: DrillRepo,
) -> None:
    retirable.advance_origin(LANE, commits=1)
    before = _snapshot(retirable)

    result = _retire(retirable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"[OK] CONTAINMENT_LOCAL - 0 commits in {ORIGIN_MASTER}..refs/heads/{LANE}" in text
    assert (
        f"[BLOCK] CONTAINMENT_REMOTE - 1 commit(s) in "
        f"{ORIGIN_MASTER}..refs/remotes/origin/{LANE}"
    ) in text
    assert f"origin/{LANE} carries 1 commit(s) outside {ORIGIN_MASTER}" in text
    assert _state(retirable) is None
    assert _remote_has(retirable, LANE)
    _assert_no_mutation(retirable, before)


@pytest.mark.parametrize(
    ("branch", "expected"),
    [
        (DEFAULT_BRANCH, "is the integration target, not a lane branch"),
        ("some-old-branch", "outside [A-Za-z0-9_]"),
        ("Lane1_Bugfix_BL1_Name", "branch type token 'Bugfix' is not one of"),
    ],
    ids=["master", "ungrammatical", "unknown-type"],
)
def test_a_target_this_tool_could_not_have_created_is_not_deleted(
    retirable: DrillRepo, branch: str, expected: str
) -> None:
    """Deletion is the one mutation with no undo, so the name is held to the
    grammar `assign` creates by (master.md 2.10.1)."""
    before = _snapshot(retirable)

    result = _retire(retirable, branch, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert expected in text
    assert _state(retirable) is None
    _assert_no_mutation(retirable, before)


# --- (b) retire: the happy path -------------------------------------------

def test_the_happy_path_deletes_the_remote_under_lease_then_the_local_ref(
    retirable: DrillRepo,
) -> None:
    lane_tip = retirable.sha(f"refs/heads/{LANE}")

    result = _retire(retirable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"RETIRE_LEASE: refs/heads/{LANE}:{lane_tip}" in text
    assert f"origin/{LANE} deleted under the lease on {lane_tip}" in text
    assert f"phase: {PHASE_RETIRE_PENDING}" in text
    assert f"[OK] LOCAL_DELETED - refs/heads/{LANE} is gone" in text
    assert f"[OK] REMOTE_DELETED - origin has no refs/heads/{LANE}" in text

    assert not retirable.exists_local(LANE)
    assert not _remote_has(retirable, LANE)
    assert retirable.maybe_sha(f"refs/remotes/origin/{LANE}") is None

    assert _state(retirable) is None
    closed = list(retirable.archived_states().values())
    assert [(entry["operation_kind"], entry["phase"]) for entry in closed] == [
        ("retire", "RETIRED")
    ]
    payload = closed[0]["retire"]
    assert payload["branch"] == LANE
    assert payload["local_tip"] == lane_tip
    assert payload["remote_tip"] == lane_tip
    assert payload["lease"] == f"refs/heads/{LANE}:{lane_tip}"


def test_status_renders_the_retire_run_the_control_state_holds(
    held: DrillRepo,
) -> None:
    """`status` is a projection of the run, never a second source of it.

    The retirement verdict itself belongs to `status` and is derived per worktree;
    what `retire` adds is the retire-kind payload, and a phase the projection
    could not render
    would be a phase the operator can only read as raw JSON.
    """
    lane_tip = held.sha(f"refs/heads/{LANE}")
    assert _retire(held, LANE, "-Apply").returncode == EXIT_BLOCKED

    result = held.run_dev_lanes("status")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "OPERATION: retire" in text
    assert f"RUN_PHASE: {PHASE_RETIRE_PENDING}" in text
    assert f"RUN_BRANCH: {LANE}" in text
    assert f"RUN_LOCAL_TIP: {lane_tip}" in text
    assert f"RUN_REMOTE_TIP: {lane_tip}" in text
    assert f"RUN_LEASE: refs/heads/{LANE}:{lane_tip}" in text


# --- (c) retire: the lease race -------------------------------------------

def test_a_remote_tip_that_moves_inside_the_window_refuses_the_delete(
    retirable: DrillRepo,
) -> None:
    """D13's reason for a lease rather than a check.

    The proof and the delete are two separate operations, so between them the ref
    can move; the lease is what makes the delete happen ONLY on the tip that was
    proven, and it is enforced where the ref lives rather than by this process.
    """
    proved, raced = _arm_lease_race(retirable, LANE)
    assert proved != raced

    result = _retire(retirable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"lease refused: origin/{LANE} moved after this run proved it" in text
    assert f"LEASE_EXPECTED: {proved}" in text
    assert f"LEASE_ACTUAL: {raced}" in text
    assert f"proved:  {proved}" in text
    assert f"remote:  {raced}" in text
    assert "Nothing was deleted, locally or remotely." in text

    assert retirable.exists_local(LANE), "a refused lease must delete nothing"
    assert _remote_has(retirable, LANE)
    assert retirable.out(retirable.origin, "rev-parse", f"refs/heads/{LANE}") == raced

    assert _state(retirable) is None
    closed = list(retirable.archived_states().values())
    assert [(entry["operation_kind"], entry["phase"]) for entry in closed] == [
        ("retire", "ABORTED")
    ]


def test_a_rejected_push_that_deleted_nothing_closes_the_run_without_mutation(
    retirable: DrillRepo,
) -> None:
    """The lease held; the push itself did not.

    The remote is reachable, so the run can PROVE the ref is still there and say
    so - a refusal that named a race here would be inventing one.
    """
    _reject_push(retirable)
    lane_tip = retirable.sha(f"refs/heads/{LANE}")

    result = _retire(retirable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "the leased remote delete failed while" in text
    assert "The lease held; the push itself did not. Nothing was deleted." in text
    assert f"LEASE_ACTUAL: {lane_tip}" in text
    assert retirable.exists_local(LANE)
    assert _remote_has(retirable, LANE)
    assert _state(retirable) is None
    closed = list(retirable.archived_states().values())
    assert [entry["phase"] for entry in closed] == ["ABORTED"]


def test_an_unreachable_remote_leaves_the_outcome_unproven_and_the_run_open(
    retirable: DrillRepo,
) -> None:
    """The one case where "was it deleted?" has no answer, and is not guessed.

    A push that failed with no way to re-read the remote is exactly as consistent
    with a delete that landed as with one that never arrived, so nothing local is
    touched and the run is held rather than closed as if nothing had happened.
    """
    _break_push(retirable)

    result = _retire(retirable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "could not be re-read" in text
    assert "LEASE_ACTUAL: UNKNOWN" in text
    assert "Whether the delete landed is therefore UNPROVEN" in text
    assert retirable.exists_local(LANE)
    assert _remote_has(retirable, LANE)

    state = _state(retirable)
    assert state is not None, "an unproven outcome is not closed away"
    assert state["phase"] == PHASE_RETIRING


# --- (d) retire: preview and -Apply share no verdict (D4/D13) -------------

def test_apply_re_proves_after_the_preview_and_blocks_on_what_moved(
    retirable: DrillRepo,
) -> None:
    """The preview is a statement about a moment that has passed.

    Its verdict is never handed to `-Apply`: the second run fetches again and
    measures both containments again, so a remote that moved in between is caught
    by the apply rather than inherited from the preview that could not see it.
    """
    preview = _retire(retirable, LANE)
    assert preview.returncode == EXIT_OK, _output(preview)
    assert "PREVIEW OK" in _output(preview)

    retirable.advance_origin(LANE, commits=1, fetch=False)

    applied = _retire(retirable, LANE, "-Apply")
    text = _output(applied)

    assert applied.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] CONTAINMENT_REMOTE" in text
    assert "Nothing was deleted, locally or remotely." in text
    assert _remote_has(retirable, LANE)
    assert retirable.exists_local(LANE)
    assert _state(retirable) is None


# --- (e) retire: the D18 pending state and its continuation ---------------

def test_a_stale_head_no_longer_refuses_a_proven_retirement(
    unmergeable: DrillRepo,
) -> None:
    """F084 closed (PL R2): one basis for the proof and for `-d`.

    HEAD is a stale local master that does not contain the lane; both containment
    proofs hold against origin/master. `-d` now measures origin/master too, so the
    retirement completes -- no hand-run git, no HEAD repair, and still no -D.
    """
    stale_head = unmergeable.sha("HEAD")
    assert not unmergeable.is_ancestor(f"refs/heads/{LANE}", "HEAD")

    result = _retire(unmergeable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"branch --set-upstream-to={ORIGIN_MASTER} {LANE}" in text
    assert not unmergeable.exists_local(LANE)
    assert not _remote_has(unmergeable, LANE)
    assert unmergeable.sha("HEAD") == stale_head, "HEAD is never what retire moves"
    assert _state(unmergeable) is None


def test_a_refused_local_delete_holds_the_run_pending_and_never_forces(
    held: DrillRepo,
) -> None:
    """D13's `-d` refusal path, now reached only by a genuine refusal.

    Both containments were proven 0/0 against the one basis and git still refuses
    the delete. Two safety checks disagreeing is exactly the case `-D` would
    settle by deleting, so the run stops and says so instead.
    """
    lane_tip = held.sha(f"refs/heads/{LANE}")

    result = _retire(held, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert f"branch -d {LANE} refused - run stays at {PHASE_RETIRE_PENDING}" in text
    assert "drill: local delete held" in text
    assert "-D is forbidden for every command (D17); it was" in text
    assert "NOT attempted here and no fallback exists." in text
    assert "Verified continuation" in text

    assert held.exists_local(LANE), "the local ref survives a refused -d"
    assert held.sha(f"refs/heads/{LANE}") == lane_tip
    assert not _remote_has(held, LANE), "the remote half IS published"

    state = _state(held)
    assert state is not None
    assert state["operation_kind"] == "retire"
    assert state["phase"] == PHASE_RETIRE_PENDING
    assert state["retire"]["local_tip"] == lane_tip
    assert state["state_hashes"]["target_tip"] == lane_tip


def test_abort_is_refused_from_the_retire_pending_state(held: DrillRepo) -> None:
    assert _retire(held, LANE, "-Apply").returncode == EXIT_BLOCKED
    before = _state(held)

    result = held.run_dev_lanes("abort")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert f"abort is not valid from '{PHASE_RETIRE_PENDING}' (D18)" in text
    assert _state(held) == before


def test_the_pending_run_completes_once_the_refusal_is_lifted(
    held: DrillRepo,
) -> None:
    """D18's forward exit, without moving HEAD.

    The continuation binds only the tip it deletes; HEAD stays the stale master it
    was, because since PL R2 HEAD is not what `-d` measures. Lifting the refusal
    is the whole repair.
    """
    assert _retire(held, LANE, "-Apply").returncode == EXIT_BLOCKED
    run_id = _state(held)["run_id"]
    stale_head = held.sha("HEAD")
    (held.base / "hold-local-delete").unlink()

    result = _retire(held, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"continue {run_id} from {PHASE_RETIRE_PENDING}" in text
    assert "state-hash binding holds (target_tip)" in text
    assert f"[OK] CONTAINMENT_LOCAL - 0 commits in {ORIGIN_MASTER}..refs/heads/{LANE}" in text
    assert f"[OK] REMOTE_DELETED - origin has no refs/heads/{LANE}" in text

    assert not held.exists_local(LANE)
    assert held.sha("HEAD") == stale_head
    assert _state(held) is None
    closed = list(held.archived_states().values())
    assert [(entry["run_id"], entry["phase"]) for entry in closed] == [(run_id, "RETIRED")]


def test_the_pending_continuation_refuses_a_moved_tip(held: DrillRepo) -> None:
    """The one SHA the continuation does bind: the tip it is about to delete."""
    assert _retire(held, LANE, "-Apply").returncode == EXIT_BLOCKED
    held.git(held.root, "branch", "-f", LANE,
                    f"refs/remotes/{ORIGIN_MASTER}")
    before = _state(held)

    result = _retire(held, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "state-hash binding broken" in text
    assert "never adopted" in text
    assert held.exists_local(LANE)
    assert _state(held) == before


def test_a_continuation_never_adopts_another_branch_name(
    held: DrillRepo,
) -> None:
    assert _retire(held, LANE, "-Apply").returncode == EXIT_BLOCKED
    before = _state(held)

    result = _retire(held, OTHER_LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert f"the pending run is retiring '{LANE}'" in text
    assert _state(held) == before


def test_an_interrupted_run_asks_the_remote_instead_of_guessing(
    retirable: DrillRepo,
) -> None:
    """RETIRING is the one phase where the tool does not know what its push did.

    A process that died mid-push leaves it, and the answer is read from the remote
    rather than inferred from the phase -- otherwise the phase would be a dead end
    with neither continuation nor abort, which is what D18 forbids.
    """
    lane_tip = retirable.sha(f"refs/heads/{LANE}")
    mine = current_owner()
    state = {
        "schema_version": 1,
        "devinfra": fixture_binding(retirable.root),
        "run_id": "run:" + "b" * 32,
        "operation_kind": "retire",
        "phase": PHASE_RETIRING,
        "owner": mine.to_dict(),
        "state_hashes": {
            "head": retirable.sha("HEAD"),
            "target_tip": lane_tip,
            "return_tip": retirable.sha(f"refs/heads/{DEFAULT_BRANCH}"),
            "origin_master": retirable.tracking_tip(DEFAULT_BRANCH),
            "index_state": "CLEAN",
        },
        "timestamps": {"created": "2026-01-01T00:00:00Z", "updated": "2026-01-01T00:00:00Z"},
        "retire": {
            "lane": str(retirable.root),
            "branch": LANE,
            "return_branch": DEFAULT_BRANCH,
            "local_tip": lane_tip,
            "remote_tip": lane_tip,
            "lease": f"refs/heads/{LANE}:{lane_tip}",
        },
    }
    retirable.control_state_path().write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    result = _retire(retirable, LANE, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"origin/{LANE} still holds {lane_tip} - nothing was deleted" in text
    assert "The interrupted run published nothing." in text
    assert retirable.exists_local(LANE)
    assert _remote_has(retirable, LANE)
    assert _state(retirable) is None
    closed = list(retirable.archived_states().values())
    assert [(entry["run_id"], entry["phase"]) for entry in closed] == [
        ("run:" + "b" * 32, "ABORTED")
    ]


# --- (f) recover: the D6 proof, shared by all three recoveries -------------

@pytest.mark.parametrize("action", ["lock", "resume", "abort"])
def test_a_live_owner_refuses_every_recovery(lane: DrillRepo, action: str) -> None:
    """The live-PID case. Recovery is not a way to take a lock from a working run."""
    facts = lane.write_integrate_state(
        branch=LANE, return_branch=RETURN_BRANCH, owner=current_owner()
    )

    result = _recover(lane, action, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "the recorded owner is still running" in text
    assert "as recorded" in text
    assert "Let that run finish, or stop it, before recovering." in text
    assert _state(lane)["owner"] == facts.owner.to_dict(), "ownership must not move"


def test_a_recovery_preview_proves_everything_and_re_owns_nothing(
    lane: DrillRepo,
) -> None:
    """D4 reaches the recovery commands too: without -Apply, nothing changes hands."""
    mine = current_owner()
    facts = lane.write_integrate_state(
        branch=LANE, return_branch=RETURN_BRANCH,
        owner=OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time),
    )

    result = _recover(lane, "lock")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    # Windows may hand the pid to another process between the fixture proving it
    # dead and the controller looking: under a parallel gate this tree spawns
    # hundreds of short-lived processes. D6 then proves the same thing through
    # the start time instead (`test_control_state_drills.py`, the same widening).
    # Either proof satisfies this drill's claim -- the recorded owner is gone.
    assert ("is not running" in text) or ("its pid was reused" in text), text
    assert "PREVIEW ONLY - nothing was mutated." in text
    assert "re-own the control state as pid" in text
    assert _state(lane)["owner"] == facts.owner.to_dict()


# --- (g) recover resume: the route, and the binding that gates it ----------

@pytest.mark.parametrize(
    ("phase", "expected"),
    [("INTEGRATING", "verify"), ("VERIFIED", "release")],
)
def test_resume_routes_an_integrate_run_to_its_own_next_command(
    lane: DrillRepo, phase: str, expected: str
) -> None:
    """`recover` re-owns and routes; the routed command proves everything itself.

    That split is the D17 matrix: recovery may touch the control state and restore
    a worktree, nothing else -- so a resume that ran the continuation would be
    `recover` publishing under another command's name, and the full guard pass D6
    demands after every recovery would be the one it had just skipped.
    """
    mine = current_owner()
    facts = lane.write_integrate_state(
        branch=LANE, return_branch=RETURN_BRANCH, phase=phase,
        owner=OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time),
    )

    result = _recover(lane, "resume", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "state-hash binding holds" in text
    assert "owner proven gone" in text
    assert f"resume authorized for integrate at phase {phase}" in text
    assert f"RESUME_ROUTE: & '{bound_controller(lane.root)}' {expected}" in text
    # The whole triple, not the pid: D6 identifies an owner by pid + host + start
    # time precisely because a pid is reusable, and under a parallel gate Windows
    # really does hand the dead pid to the very shell that performs the recovery.
    # Comparing the number alone reports that as "the lock did not change hands".
    handed_to = _state(lane)["owner"]
    assert (
        handed_to["pid"], handed_to["host"], handed_to["process_start_time"]
    ) != (
        facts.owner.pid, facts.owner.host, facts.owner.process_start_time
    ), "the lock changed hands"
    assert _state(lane)["phase"] == phase, "resume re-owns; it does not advance the run"


def test_resume_routes_a_published_assign_run_to_its_own_re_push(
    fresh: DrillRepo,
) -> None:
    """A lifecycle kind, reached by driving the tool into the D18 pending state."""
    _break_push(fresh)
    assert fresh.run_dev_lanes(
        "assign", "-NewBranch", OTHER_LANE, "-Apply"
    ).returncode == EXIT_BLOCKED
    _orphan(fresh)

    result = _recover(fresh, "resume", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"resume authorized for assign at phase {PHASE_ASSIGN_PENDING}" in text
    assert f"RESUME_ROUTE: & '{bound_controller(fresh.root)}' assign -NewBranch {OTHER_LANE}" in text
    assert "-Apply" in text
    assert _state(fresh)["phase"] == PHASE_ASSIGN_PENDING


def test_resume_routes_a_pending_retirement_to_its_own_local_delete(
    held: DrillRepo,
) -> None:
    assert _retire(held, LANE, "-Apply").returncode == EXIT_BLOCKED
    _orphan(held)

    result = _recover(held, "resume", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert f"resume authorized for retire at phase {PHASE_RETIRE_PENDING}" in text
    assert f"RESUME_ROUTE: & '{bound_controller(held.root)}' retire -Branch {LANE}" in text


def test_a_broken_binding_refuses_resume_and_leaves_abort_available(
    lane: DrillRepo,
) -> None:
    """D5 governs recovery too: a diverged run is exited, never resumed."""
    mine = current_owner()
    dead = OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time)
    facts = lane.write_integrate_state(
        branch=LANE, return_branch=RETURN_BRANCH, owner=dead,
        hash_overrides={"target_tip": "0" * 40},
    )

    refused = _recover(lane, "resume", "-Apply")
    text = _output(refused)

    assert refused.returncode == EXIT_BLOCKED, text
    assert "state-hash binding broken - 'recover resume' refuses to continue" in text
    assert f"refs/heads/{LANE} moved since the run recorded it" in text
    assert _state(lane)["owner"] == facts.owner.to_dict(), "a refusal re-owns nothing"

    aborted = _recover(lane, "abort", "-Apply")
    text = _output(aborted)

    assert aborted.returncode == EXIT_OK, text
    assert "owner proven gone" in text
    assert f"back on {RETURN_BRANCH}" in text
    assert "return branch verified at pre-run SHA" in text
    assert _state(lane) is None
    closed = list(lane.archived_states().values())
    assert [entry["phase"] for entry in closed] == ["ABORTED"]


def _orphaned_verified_run(lane: DrillRepo, merged: str | None) -> None:
    """A VERIFIED integrate run of LANE whose owner is gone.

    ``merged`` puts the merge commit of LANE onto ``local`` master or onto the
    ``remote`` master (fetched); ``None`` leaves master as the run tested it.
    """
    base = lane.sha(f"refs/heads/{DEFAULT_BRANCH}")
    if merged is not None:
        merge = lane.out(
            lane.root, "commit-tree", f"{LANE}^{{tree}}",
            "-p", base, "-p", LANE, "-m", "the operator's merge commit",
        )
        if merged == "local":
            lane.git(lane.root, "update-ref", f"refs/heads/{DEFAULT_BRANCH}", merge, base)
        else:
            lane.git(lane.root, "push", "--no-verify", "origin",
                     f"{merge}:refs/heads/{DEFAULT_BRANCH}")
            lane.fetch()
    mine = current_owner()
    lane.write_integrate_state(
        branch=LANE, return_branch=RETURN_BRANCH, phase="VERIFIED",
        owner=OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time),
        hash_overrides={"head": base},
    )


@pytest.mark.parametrize("merged", ["local", "remote"])
def test_recover_abort_is_refused_once_the_target_contains_the_candidate(
    lane: DrillRepo, merged: str
) -> None:
    """F168-19: the same refusal as `abort`, before the re-own touches anything."""
    _orphaned_verified_run(lane, merged)
    before = lane.snapshot_refs()
    state_bytes = lane.control_state_path().read_bytes()

    result = _recover(lane, "abort", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert _result_block(result)["RESULT"] == "BLOCKED"
    assert "abort is not valid once the integration target contains the verified candidate" in text
    assert "(F168-19)" not in text
    ref = f"refs/heads/{DEFAULT_BRANCH}" if merged == "local" else f"refs/remotes/{ORIGIN_MASTER}"
    assert f"{ref} at " in text
    assert f"release -Branch {LANE}" in text
    assert "owner proven gone" not in text
    assert lane.control_state_path().read_bytes() == state_bytes
    _assert_no_mutation(lane, before)
    assert not lane.archived_states()


def test_recover_abort_of_a_verified_run_without_the_merge_still_restores(
    lane: DrillRepo,
) -> None:
    _orphaned_verified_run(lane, None)

    result = _recover(lane, "abort", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "owner proven gone" in text
    assert f"back on {RETURN_BRANCH}" in text
    assert _state(lane) is None
    closed = list(lane.archived_states().values())
    assert [entry["phase"] for entry in closed] == ["ABORTED"]


def test_abort_is_not_offered_from_a_published_phase(fresh: DrillRepo) -> None:
    """D18 decides which recoveries a phase has, and the block says which."""
    _break_push(fresh)
    assert fresh.run_dev_lanes(
        "assign", "-NewBranch", OTHER_LANE, "-Apply"
    ).returncode == EXIT_BLOCKED
    before = _orphan(fresh)

    result = _recover(fresh, "abort", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "abort:  NOT AVAILABLE" in text
    assert f"'{PHASE_ASSIGN_PENDING}' published a mutation" in text
    assert "D18 allows continuation or escalation only" in text
    assert _state(fresh) == before


def test_the_options_block_names_exactly_the_recoveries_the_phase_has(
    lane: DrillRepo,
) -> None:
    mine = current_owner()
    lane.write_integrate_state(
        branch=LANE, return_branch=RETURN_BRANCH,
        owner=OwnerIdentity(_dead_pid(), mine.host, mine.process_start_time),
    )

    result = _recover(lane, "lock", "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert "-- recoveries available from this phase --" in text
    assert f"resume: & '{bound_controller(lane.root)}' verify" in text
    assert "(requires state-hash match on: head, target_tip, return_tip, origin_master, index_state)" in text
    assert f"abort:  & '{bound_controller(lane.root)}' recover abort" in text


def test_retire_takes_no_second_action_token(lane: DrillRepo) -> None:
    """The token set is validated against the command, not just against itself.

    The `recover` half of that rule is drilled beside `sync` in the assign/sync
    module; this is `retire`'s own case.
    """
    result = lane.run_dev_lanes("retire", "lock")
    text = _output(result)

    assert result.returncode == EXIT_ILLEGAL, text
    assert "'retire' takes no second action token" in text


# --- (h) the D8 result block on every new terminal path -------------------

@pytest.mark.parametrize(
    ("scenario", "result_value", "exit_code"),
    [
        ("retire-preview", "PASS", EXIT_OK),
        ("retire-blocked", "BLOCKED", EXIT_BLOCKED),
        ("retire-illegal", "BLOCKED", EXIT_ILLEGAL),
        ("recover-illegal", "BLOCKED", EXIT_ILLEGAL),
    ],
)
def test_every_new_terminal_path_emits_the_result_block(
    retirable: DrillRepo, scenario: str, result_value: str, exit_code: int
) -> None:
    if scenario == "retire-preview":
        result = _retire(retirable, LANE)
    elif scenario == "retire-blocked":
        result = _retire(retirable, "Lane1_Bugfix_BL1_Name", "-Apply")
    elif scenario == "retire-illegal":
        result = retirable.run_dev_lanes("retire", "-Apply")
    else:
        result = _recover(retirable, "lock", "-Apply")

    block = _result_block(result)
    assert block["RESULT"] == result_value, _output(result)
    assert block["EXIT_CODE"] == str(exit_code)
    assert block["RUN_ID"].startswith("run:")
    assert block["RECEIPT_PATH"] == ""


def test_every_refusal_exits_two_whatever_guard_produced_it(
    retirable: DrillRepo, tmp_path: Path
) -> None:
    """The unified exit contract: RESULT=BLOCKED pairs with EXIT_CODE=2, always.

    Four different guards refuse below -- a completed preview carrying a blocking
    verdict, a live worktree occupancy, an invocation that never made sense, and a
    phase gate with no run to act on -- and the operator gets one code for all
    four. A blocking preview used to exit 1 and a malformed invocation 2, so the
    same answer read as two different things depending on which guard caught it
    first, and an orchestrator branching on the code branched on the guard.

    Asserted as the literal 2, not as EXIT_BLOCKED: a contract a test can restate
    by editing its own constant is not pinned to anything.
    """
    occupied = build_drill_repo(tmp_path, name="occupied", commits=2)
    occupied.mirror_lane_root()
    occupied.lane_branch(LANE)
    occupied.merge_into_origin_master(LANE)

    shapes = {
        "blocking preview": _retire(retirable, "Lane1_Bugfix_BL1_Name"),
        "worktree occupancy": _retire(occupied, LANE, "-Apply"),
        "malformed invocation": retirable.run_dev_lanes("retire", "-Apply"),
        "no run to recover": _recover(retirable, "resume", "-Apply"),
    }

    for name, result in shapes.items():
        block = _result_block(result)
        assert block["RESULT"] == "BLOCKED", (name, _output(result))
        assert block["EXIT_CODE"] == "2", (name, _output(result))
        assert result.returncode == 2, (name, _output(result))


# --- (i) D17 as a static property of the implementation -------------------

_MESSAGE_LINE = re.compile(
    r"Write-(Host|Ok|Bad|Warn|Step|Field|Verdict|GitDetail|PlannedCommands)\b"
)


@pytest.mark.parametrize(
    "verb",
    ["'reset'", "'--hard'", "'clean'", "'stash'", "'--force'", "'-D'",
     "'cherry-pick'", "'rebase'", "'--force-with-lease'"],
)
def test_no_command_can_reach_a_forbidden_mutation(verb: str) -> None:
    """D17's absolute row, with the two force-push forms kept apart.

    Bare `--force-with-lease` is on this list and the `=<ref>:<sha>` form is not,
    because they are different guarantees: the bare form leases against the
    remote-tracking ref that `retire`'s own fetch has just rewritten, while the
    explicit form leases against the SHA the run PROVED. A retirement that used
    the bare one would be leasing against its own memory.
    """
    offenders = [line for _, line in _executable_lines() if verb in line]
    assert offenders == [], f"dev-lanes.ps1 must never issue git {verb}: {offenders}"


def test_the_lease_and_delete_forms_appear_only_in_retires_own_push() -> None:
    """Containment, not absence: the delete exists, in exactly one function.

    `Get-RetirePlan` names the lease too and is listed on purpose - it composes
    the preview's command list, which is text the operator reads, and a check that
    demanded the string appear nowhere else would be satisfied by a preview that
    lied about what -Apply runs.
    """
    issuers = {
        name for name, line in _executable_lines() if "Invoke-Git @('push'" in line
    }
    assert issuers == {"Invoke-AssignPush", "Invoke-SyncPush", "Invoke-RetireRemoteDelete"}

    lease = {name for name, line in _executable_lines() if "--force-with-lease=" in line}
    assert lease == {"Get-RetirePlan", "Invoke-RetireRemoteDelete"}, lease

    delete = {name for name, line in _executable_lines() if "'--delete'" in line}
    assert delete == {"Invoke-RetireRemoteDelete"}, delete


def test_branch_deletion_appears_only_in_retires_own_local_delete() -> None:
    found = {
        name for name, line in _executable_lines()
        if "Invoke-Git @('branch', '-d'" in line
    }
    assert found == {"Invoke-RetireLocalDelete"}, found


def test_the_lease_is_built_from_the_proved_sha_and_nothing_else() -> None:
    """The property the whole race drill rests on, read off the source.

    The lease string is assembled in one named function from the remote tip the
    containment proof measured; nothing else in the tool composes one, so there is
    no second path that could lease against a live ref.
    """
    builders = {
        name for name, line in _executable_lines()
        if "refs/heads/' + $branch + ':'" in line
    }
    assert builders == {"New-RetireLease"}, builders
    users = {
        name for name, line in _executable_lines() if "New-RetireLease" in line
    }
    assert users == {"New-RetireLease", "Get-RetirePlan", "Cmd-Retire"}, users
