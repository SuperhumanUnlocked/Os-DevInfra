"""Drills for the mutation-free guard additions."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.drills.drill_harness import (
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
    output as _output,
)
from tests.drills.drill_harness import (
    snapshot_after_fetch as _snapshot,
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
EXIT_BLOCKED = 2

TARGET = "Lane1_Feature_BL999_Drill_Target"
RETURN_BRANCH = "Lane1_Feature_BL998_Drill_Return"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    """A mirrored lane root with a clean, correctly wired target and return branch."""
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(TARGET)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    return repo


def _prepare(repo: DrillRepo, *, branch: str = TARGET):
    return repo.run_dev_lanes(
        "prepare", "-Branch", branch,
        "-EvidencePlanPath", str(repo.base / "drill-plan.json"),
        "-ExecutionOwner", "EX1",
    )


# --- (a) stale target -----------------------------------------------------

def test_stale_target_blocks_naming_the_target_and_the_sync_command(lane: DrillRepo) -> None:
    lane.advance_origin(DEFAULT_BRANCH, commits=2)
    # The return branch must stay fresh, or return-branch freshness -- which runs
    # after the gate -- would be the thing under test instead.
    lane.git(lane.root, "merge", "--ff-only", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "origin", RETURN_BRANCH)
    before = _snapshot(lane)

    result = _prepare(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] target '{TARGET}' does not contain {ORIGIN_MASTER} "
        f"(2 commit(s) missing) - SYNC REQUIRED"
    ) in text
    assert f"Operator command (master.md 2.10.6, in the worktree holding '{TARGET}'):" in text
    assert (
        f"git fetch origin ; git merge --no-ff --no-commit {ORIGIN_MASTER} ; "
        "git commit --no-edit ; git push"
    ) in text
    _assert_no_mutation(lane, before)


# --- (b) behind own upstream ----------------------------------------------

def test_target_behind_its_own_upstream_blocks(lane: DrillRepo) -> None:
    lane.advance_origin(TARGET, commits=2)
    before = _snapshot(lane)

    result = _prepare(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] target '{TARGET}' is not level with 'origin/{TARGET}' (ahead 0, behind 2)"
    ) in text
    assert f"Operator command: git -C {lane.root} fetch origin {TARGET}:{TARGET}" in text
    _assert_no_mutation(lane, before)


# --- (c) wrong upstream ---------------------------------------------------

def test_target_tracking_origin_master_blocks(tmp_path: Path) -> None:
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    # No own commit: the pre-existing preflight check counts commits ahead of the
    # upstream, so a lane that is also ahead would block before the gate is reached.
    repo.lane_branch(TARGET, upstream=Upstream.MASTER, commits=0)
    repo.git(repo.root, "switch", "-c", RETURN_BRANCH, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    repo.git(repo.root, "push", "-u", "origin", RETURN_BRANCH)
    before = _snapshot(repo)

    result = _prepare(repo)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] target '{TARGET}' tracks '{ORIGIN_MASTER}'; expected 'origin/{TARGET}'"
    ) in text
    assert (
        f"Operator command: git -C {repo.root} branch "
        f"--set-upstream-to=origin/{TARGET} {TARGET}"
    ) in text
    _assert_no_mutation(repo, before)


# --- (d) unresolvable target ----------------------------------------------

def test_unresolvable_target_blocks_with_its_own_cause(lane: DrillRepo) -> None:
    before = _snapshot(lane)

    result = _prepare(lane, branch="Lane1_Feature_BL000_Absent")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        "[BLOCK] target branch 'Lane1_Feature_BL000_Absent' does not resolve to a local branch"
    ) in text
    # The old text sent the operator at the upstream instead of the missing branch.
    assert "has no upstream" not in text
    _assert_no_mutation(lane, before)


# --- (e) clean target passes ----------------------------------------------

def test_clean_target_passes_the_gate_and_control_moves_on(lane: DrillRepo) -> None:
    result = _prepare(lane)
    text = _output(result)

    assert f"[*] target integrity ({TARGET})" in text
    assert f"[OK] target upstream: origin/{TARGET}" in text
    assert f"[OK] target level with origin/{TARGET} (ahead 0, behind 0)" in text
    assert f"[OK] target contains {ORIGIN_MASTER}" in text
    assert "[BLOCK] target" not in text
    # Proof that control left the gate: the next step is return-branch freshness.
    assert f"[*] classify return branch against {ORIGIN_MASTER}" in text


# --- (i) status: the lane-state projection --------------------------------
#
# Every verdict below is asserted twice: once as `status` reports it, and once
# from plain git run independently in the drill. `status` is a PROJECTION of
# master.md 2.10.5, not a second opinion, and a projection that disagrees with
# its source is worse than no projection at all.


def _fields(result) -> dict[str, str]:
    """The KEY: value lines of a status run, whitespace-normalised.

    Windows PowerShell 5.1 hard-wraps child output mid-phrase, so every line is
    collapsed before it is matched -- a marker that arrives split in two has
    cost half a day before now.
    """
    fields: dict[str, str] = {}
    for raw in _output(result).splitlines():
        line = " ".join(raw.split())
        if ": " in line and not line.startswith("=="):
            key, _, value = line.partition(": ")
            fields.setdefault(key.strip(), value.strip())
    return fields


def _blocks(result) -> dict[str, dict[str, str]]:
    """Status split per worktree block, keyed by the worktree path."""
    blocks: dict[str, dict[str, str]] = {}
    current: dict[str, str] | None = None
    for raw in _output(result).splitlines():
        line = " ".join(raw.split())
        if line.startswith("=== worktree "):
            current = {}
            blocks[line[len("=== worktree "):-len(" ===")].strip()] = current
        elif line.startswith("=== "):
            current = None
        elif current is not None and ": " in line:
            key, _, value = line.partition(": ")
            current.setdefault(key.strip(), value.strip())
    return blocks


def _verdict(fields: dict[str, str], key: str) -> str:
    """A derived value with the freshness qualifier stripped.

    A drill repo has usually never fetched, so every remote-relative verdict is
    correctly marked UNVERIFIED_FRESHNESS. That marking is proved on its own in
    ``test_freshness_is_stamped_and_never_implied``; the matrix drills are about
    the verdict underneath it.
    """
    return fields[key].replace(" (UNVERIFIED_FRESHNESS)", "")


def _lane_block(result, branch: str) -> dict[str, str]:
    for fields in _blocks(result).values():
        if fields.get("BRANCH") == branch:
            return fields
    raise AssertionError(f"no status block for {branch}: {_output(result)}")


def _status(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes("status", *extra)


def _read_only_baseline(repo: DrillRepo) -> tuple[dict[str, str], str]:
    """Refs/HEAD/worktree plus the fetch record, taken WITHOUT fetching first.

    ``_snapshot`` deliberately fetches, because it baselines the gate inside
    ``prepare`` past that command's own declared fetch. ``status`` declares no
    fetch at all, so its baseline may not perform one either.
    """
    return repo.snapshot_refs(), repo.fetch_record()


def _assert_read_only(repo: DrillRepo, baseline: tuple[dict[str, str], str]) -> None:
    refs, fetched = baseline
    _assert_no_mutation(repo, refs)
    assert repo.fetch_record() == fetched, "a read-only run touched FETCH_HEAD"


# --- (i.a) the default run is read-only -----------------------------------

def test_status_mutates_nothing_at_all(lane: DrillRepo) -> None:
    _prepare(lane)
    baseline = _read_only_baseline(lane)

    result = _status(lane)

    assert result.returncode == EXIT_OK, _output(result)
    _assert_read_only(lane, baseline)
    assert _fields(result)["FETCH_THIS_RUN"] == "no (read-only)"


def test_status_reports_every_worktree_git_lists(lane: DrillRepo) -> None:
    result = _status(lane)

    listed = [
        line[len("worktree "):].strip()
        for line in lane.out(lane.root, "worktree", "list", "--porcelain").splitlines()
        if line.startswith("worktree ")
    ]
    reported = _blocks(result)
    assert len(reported) == len(listed), (listed, sorted(reported))
    normalised = {str(Path(path).resolve()).lower() for path in listed}
    assert {str(Path(path).resolve()).lower() for path in reported} == normalised


# --- (i.b) the verdict matrix, each cross-checked against plain git --------

def test_merged_branch_is_retirement_eligible(lane: DrillRepo) -> None:
    """A branch whose work is already in origin/master, local tip and remote tip
    alike: master.md 2.10.6's double containment proof."""
    merged = "Lane9_Feature_BL900_Merged"
    lane.lane_branch(merged)
    lane.merge_into_origin_master(merged)

    fields = _lane_block(_status(lane), merged)

    # Independent derivation, master.md 2.10.5: zero commits outside
    # origin/master on BOTH tips is what retirement is allowed to rely on.
    local_exclusive = lane.out(
        lane.root, "rev-list", "--count", f"{ORIGIN_MASTER}..refs/heads/{merged}"
    ).strip()
    remote_exclusive = lane.out(
        lane.root, "rev-list", "--count", f"{ORIGIN_MASTER}..refs/remotes/origin/{merged}"
    ).strip()
    assert (local_exclusive, remote_exclusive) == ("0", "0")
    assert _verdict(fields, "EXCLUSIVE_COMMITS") == local_exclusive
    assert _verdict(fields, "RETIREMENT_ELIGIBLE") == "yes"
    # The retirement-pending exemption: no unmerged work means no sync.
    assert _verdict(fields, "SYNC_REQUIRED") == "no"


def test_unpushed_merged_branch_is_not_retirement_eligible(lane: DrillRepo) -> None:
    """Half a containment proof is not a containment proof."""
    local_only = "Lane9_Feature_BL901_LocalOnly"
    lane.git(lane.root, "switch", "-c", local_only, "--no-track", ORIGIN_MASTER)

    fields = _lane_block(_status(lane), local_only)

    assert lane.maybe_sha(f"refs/remotes/origin/{local_only}") is None
    assert _verdict(fields, "EXCLUSIVE_COMMITS") == "0"
    assert _verdict(fields, "RETIREMENT_ELIGIBLE").startswith("no (no origin/")


def test_branch_missing_latest_origin_master_is_sync_required(lane: DrillRepo) -> None:
    state = lane.scenario_stale_target("Lane9_Feature_BL902_Stale")
    branch = state.branch.name

    fields = _lane_block(_status(lane), branch)

    # Independent derivation of both halves of the SYNC_REQUIRED rule.
    contains = lane.git(
        lane.root, "merge-base", "--is-ancestor", ORIGIN_MASTER, f"refs/heads/{branch}",
        check=False,
    ).returncode == 0
    exclusive = lane.out(
        lane.root, "rev-list", "--count", f"{ORIGIN_MASTER}..refs/heads/{branch}"
    ).strip()
    assert contains is False and int(exclusive) > 0
    assert _verdict(fields, "CONTAINS_ORIGIN_MASTER") == "no"
    assert _verdict(fields, "EXCLUSIVE_COMMITS") == exclusive
    assert _verdict(fields, "SYNC_REQUIRED") == "yes"
    assert _verdict(fields, "RETIREMENT_ELIGIBLE").startswith("no (local carries")


def test_wrong_upstream_is_named_against_the_expected_one(lane: DrillRepo) -> None:
    branch = "Lane9_Feature_BL903_WrongUpstream"
    lane.lane_branch(branch, upstream=Upstream.MASTER)

    fields = _lane_block(_status(lane), branch)

    actual = lane.out(
        lane.root, "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}"
    ).strip()
    assert actual == ORIGIN_MASTER
    assert fields["UPSTREAM"] == ORIGIN_MASTER
    assert fields["UPSTREAM_EXPECTED"] == f"origin/{branch} (MISMATCH)"


def test_branch_without_an_upstream_says_so(lane: DrillRepo) -> None:
    branch = "Lane9_Feature_BL904_NoUpstream"
    lane.lane_branch(branch, upstream=Upstream.NONE, push=False)

    fields = _lane_block(_status(lane), branch)

    assert fields["UPSTREAM"] == "NONE"
    assert "UPSTREAM_STATE" not in fields


@pytest.mark.parametrize(
    ("branch", "expected"),
    [
        ("Lane9_Maintenance_BL905_Deps", "Maintenance"),
        ("Lane9_Feature_BL906_Thing", "Feature"),
    ],
)
def test_branch_type_comes_from_the_name_token(
    lane: DrillRepo, branch: str, expected: str
) -> None:
    lane.lane_branch(branch)

    fields = _lane_block(_status(lane), branch)

    # The token, not an authorization: master.md 2.10.5 reads the <Type> segment.
    assert branch.split("_")[1] == expected
    assert fields["BRANCH_TYPE"] == expected


# --- (i.e) a stale local master falsifies nothing --------------------------

def test_stale_local_master_changes_no_verdict(lane: DrillRepo) -> None:
    """Local master is never a base. The same branch is measured twice -- once
    with local master level, once with it left far behind -- and every derived
    field has to be identical."""
    branch = "Lane9_Feature_BL910_StaleMaster"
    lane.lane_branch(branch)
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    lane.git(lane.root, "merge", "--ff-only", ORIGIN_MASTER, check=False)
    lane.git(lane.root, "switch", branch)
    before = _lane_block(_status(lane), branch)

    lane.advance_origin(DEFAULT_BRANCH, commits=2)
    local_master = lane.sha(f"refs/heads/{DEFAULT_BRANCH}")
    assert local_master != lane.sha(ORIGIN_MASTER), "local master must be stale"
    after = _lane_block(_status(lane), branch)

    # origin/master moved, so the branch genuinely fell behind; that change is
    # real. What must NOT happen is the stale LOCAL master driving the verdict.
    assert _verdict(after, "SYNC_REQUIRED") == "yes"
    assert _verdict(before, "SYNC_REQUIRED") == "no"
    assert _verdict(after, "ORIGIN_MASTER_SHA") == lane.sha(ORIGIN_MASTER)
    assert _verdict(after, "ORIGIN_MASTER_SHA") != local_master
    # Measured against the stale local master the branch would look level.
    assert lane.git(
        lane.root, "merge-base", "--is-ancestor", DEFAULT_BRANCH, f"refs/heads/{branch}",
        check=False,
    ).returncode == 0
    assert _verdict(after, "CONTAINS_ORIGIN_MASTER") == "no"


# --- (i.c/d) -Fetch: one named mutation, refused mid-run -------------------

def test_fetch_is_refused_while_an_integration_run_holds_the_lane(
    lane: DrillRepo,
) -> None:
    # The run `prepare` acquired IS the state under test; hand-writing one here
    # would prove the fixture rather than the controller.
    _prepare(lane)
    baseline = _read_only_baseline(lane)

    result = _status(lane, "-Fetch")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "[BLOCK] -Fetch refused: active run phase is INTEGRATING" in text
    # D10: the refusal is not a silence -- the run-bound state is still shown.
    fields = _fields(result)
    assert fields["FETCH_THIS_RUN"] == "no (read-only)"
    assert fields["PHASE_SOURCE"] == "control state"
    assert fields["OPERATION"] == "integrate"
    assert fields["RUN_PHASE"] == "INTEGRATING"
    assert fields["RUN_BRANCH"] == TARGET
    assert fields["RUN_RETURN_BRANCH"] == RETURN_BRANCH
    assert fields["RUN_ID"] == lane.read_control_state()["run_id"]
    # `prepare` leaves the integration worktree on master, so the lock's holder
    # is named from there rather than claimed by whatever is checked out.
    assert _lane_block(result, DEFAULT_BRANCH)["PHASE"] == f"INTEGRATING (holder: {TARGET})"
    # A refused fetch is a fetch that did not happen, FETCH_HEAD included.
    _assert_read_only(lane, baseline)


def test_fetch_without_a_lock_moves_only_remote_tracking_refs(
    lane: DrillRepo,
) -> None:
    # Deliberately no `prepare`: that would leave an INTEGRATING lock and this
    # drill is the IDLE half of D10.
    advance = lane.advance_origin(DEFAULT_BRANCH, commits=1, fetch=False)
    before = lane.snapshot_refs()
    assert before[f"refs/remotes/origin/{DEFAULT_BRANCH}"] == advance.previous_tip

    result = _status(lane, "-Fetch")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert _fields(result)["FETCH_THIS_RUN"] == "yes (fetch --prune origin)"
    after = lane.snapshot_refs()
    moved = {key for key in set(before) | set(after) if before.get(key) != after.get(key)}
    # Exactly the remote-tracking ref that really moved -- no local branch, no
    # HEAD, no working tree. That is the whole of the permitted mutation (D10).
    # origin/HEAD is a remote-tracking ref too, and a prune may legitimately
    # retarget it. The contract is the namespace, not one exact ref name.
    assert moved, "the fetch was supposed to bring the advance in"
    assert all(key.startswith("refs/remotes/") for key in moved), moved
    assert f"refs/remotes/origin/{DEFAULT_BRANCH}" in moved
    assert after[f"refs/remotes/origin/{DEFAULT_BRANCH}"] == advance.new_tip
    assert after["HEAD"] == before["HEAD"]
    assert after["@checked-out"] == before["@checked-out"]


def test_freshness_is_stamped_and_never_implied(lane: DrillRepo) -> None:
    """If freshness cannot be proven the output says so, and every remote-relative
    verdict carries the doubt with it (concept 2.10, IST honesty)."""
    branch = "Lane9_Feature_BL911_Fresh"
    lane.lane_branch(branch)
    fetch_head = lane.common_dir / "FETCH_HEAD"
    if fetch_head.exists():
        fetch_head.unlink()

    unproven = _status(lane)
    fields = _fields(unproven)
    assert fields["FETCH_EVIDENCE"] == "none (no FETCH_HEAD in the common dir)"
    assert fields["REMOTE_BASIS"].startswith("UNPROVEN")
    lane_fields = _lane_block(unproven, branch)
    for key in ("EXCLUSIVE_COMMITS", "CONTAINS_ORIGIN_MASTER", "SYNC_REQUIRED",
                "RETIREMENT_ELIGIBLE", "DEP_SURFACE"):
        assert lane_fields[key].endswith("(UNVERIFIED_FRESHNESS)"), (key, lane_fields[key])

    proven = _status(lane, "-Fetch")
    proven_fields = _fields(proven)
    assert proven_fields["FETCH_EVIDENCE"].startswith("FETCH_HEAD ")
    assert proven_fields["REMOTE_BASIS"].startswith("PROVEN")
    assert "UNVERIFIED_FRESHNESS" not in _output(proven)


def test_status_never_asserts_declared_authority(lane: DrillRepo) -> None:
    """D7. The tool reports what git proves and points at the PM documents for
    everything that is organizational authority rather than a technical fact."""
    result = _status(lane)

    declared = _fields(result)["DECLARED"]
    assert declared.startswith("not asserted by this tool")
    assert "Gepetto_PM" in declared
    text = _output(result).lower()
    for forbidden in ("assigned to", "approved", "authorized for", "active lane"):
        assert forbidden not in text, forbidden
