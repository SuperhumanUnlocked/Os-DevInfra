"""Drills for the dependency-surface control.

BL-138 AP-10 WO-E split these five cases out of `test_lifecycle_drills.py`. They
were always `dev.dependency_surface_preflight` evidence -- a `cross` Family, and
therefore one 6.7 never omits -- while the file around them belonged to the
lane-lifecycle drill surface. `--deselect` matches by node-id prefix, so a Family
binding that file whole could not be omitted from a T3 without deleting these
nodes too: claimed and not executed, which 6.7 forbids. One file per protected
property is what makes the two independently deselectable.

The status-projection helpers below are restated rather than imported, which is
this tree's existing idiom: `test_selfcheck_drills.py` carries the same three,
and every drill module defines its own `lane` fixture. Sharing them would couple
modules that are deliberately separable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    DEFAULT_BRANCH,
    DrillRepo,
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

# D26/E2, unchanged by the split: every case here builds a throwaway repository
# and drives tools/dev-lanes.ps1 through a real PowerShell child, so the whole
# module carries `process` and the Family that binds it declares the marker.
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
    ``test_lifecycle_drills.py::test_freshness_is_stamped_and_never_implied``;
    the matrix drills are about the verdict underneath it.
    """
    return fields[key].replace(" (UNVERIFIED_FRESHNESS)", "")


def _lane_block(result, branch: str) -> dict[str, str]:
    for fields in _blocks(result).values():
        if fields.get("BRANCH") == branch:
            return fields
    raise AssertionError(f"no status block for {branch}: {_output(result)}")


def _status(repo: DrillRepo, *extra: str):
    return repo.run_dev_lanes("status", *extra)


# --- the dependency surface is not decided on a stale local master ---------

def _stale_local_master_with_dependency_move(repo: DrillRepo) -> None:
    """origin/master gains a dependency-contract commit; local master stays behind."""
    side = repo._ensure_side()
    repo.git(side, "switch", "-C", DEFAULT_BRANCH, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    (side / "pyproject.toml").write_text(
        '[project]\nname = "drill-lane-root"\nversion = "0"\ndependencies = ["packaging"]\n',
        encoding="utf-8",
    )
    repo.git(side, "add", "-A")
    repo.git(side, "commit", "-m", "master moves a dependency contract",
             env_extra={"GIT_AUTHOR_DATE": "1767300000 +0000",
                        "GIT_COMMITTER_DATE": "1767300000 +0000"})
    repo.git(side, "push", "origin", DEFAULT_BRANCH)
    repo.fetch()


def test_dependency_moved_by_master_is_not_charged_to_the_target(lane: DrillRepo) -> None:
    _stale_local_master_with_dependency_move(lane)
    # The lane syncs, so it carries master's dependency commit but authored none.
    lane.git(lane.root, "switch", TARGET)
    lane.git(lane.root, "merge", "--no-ff", "--no-edit", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "origin", TARGET)
    lane.git(lane.root, "switch", RETURN_BRANCH)
    lane.git(lane.root, "merge", "--ff-only", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "origin", RETURN_BRANCH)

    # The discriminator: the retired base still attributes the file to the lane.
    stale = lane.out(lane.root, "diff", "--name-only", f"{DEFAULT_BRANCH}..{TARGET}")
    assert "pyproject.toml" in stale.splitlines()

    result = lane.run_dev_lanes("preflight", "-Branch", TARGET)
    text = _output(result)

    assert f"[OK] dependency surface CLEAN ({ORIGIN_MASTER}..{TARGET})" in text
    assert "UNDECLARED_DEPENDENCY_MAINTENANCE" not in text
    assert result.returncode == EXIT_OK, text


def test_target_authored_dependency_change_is_still_detected(lane: DrillRepo) -> None:
    _stale_local_master_with_dependency_move(lane)
    lane.git(lane.root, "switch", TARGET)
    lane.write("pyproject.toml", '[project]\nname = "drill-lane-root"\nversion = "0.0.1"\n')
    lane.commit("target edits its own dependency contract")
    lane.git(lane.root, "push", "origin", TARGET)
    lane.git(lane.root, "switch", RETURN_BRANCH)
    before = _snapshot(lane)

    result = _prepare(lane)
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert (
        f"[BLOCK] UNDECLARED_DEPENDENCY_MAINTENANCE on {ORIGIN_MASTER}..{TARGET} "
        "(use a Lane<n>_Maintenance_... branch)"
    ) in text
    _assert_no_mutation(lane, before)


# --- the same surface, read through `status` -------------------------------

def test_lane_authored_dependency_change_is_undeclared(lane: DrillRepo) -> None:
    branch = "Lane9_Feature_BL907_Deps"
    lane.lane_branch(branch)
    lane.write(
        "pyproject.toml",
        '[project]\nname = "drill-lane-root"\nversion = "1"\n',
    )
    lane.git(lane.root, "add", "-A")
    lane.commit("lane-authored dependency change")

    fields = _lane_block(_status(lane), branch)

    changed = lane.out(
        lane.root, "diff", "--name-only", f"{ORIGIN_MASTER}..refs/heads/{branch}"
    ).splitlines()
    assert "pyproject.toml" in changed
    assert _verdict(fields, "DEP_SURFACE") == "UNDECLARED"


def test_a_maintenance_lane_declares_the_same_change(lane: DrillRepo) -> None:
    """Same diff, different branch type -- the token is the whole difference."""
    branch = "Lane9_Maintenance_BL908_Deps"
    lane.lane_branch(branch)
    lane.write(
        "pyproject.toml",
        '[project]\nname = "drill-lane-root"\nversion = "2"\n',
    )
    lane.git(lane.root, "add", "-A")
    lane.commit("maintenance dependency change")

    fields = _lane_block(_status(lane), branch)

    assert _verdict(fields, "DEP_SURFACE") == "DECLARED_MAINTENANCE"


def test_master_authored_dependency_change_is_not_charged_to_the_lane(
    lane: DrillRepo,
) -> None:
    """The same fixture, read through status: a dependency commit that came
    from master must not appear on the lane's surface (concept 2.3)."""
    branch = "Lane9_Feature_BL909_Clean"
    lane.lane_branch(branch)
    _stale_local_master_with_dependency_move(lane)
    # The lane syncs, so it now CARRIES master's dependency commit while having
    # authored none -- the exact shape that made the stale base misfire.
    lane.git(lane.root, "switch", branch)
    lane.git(lane.root, "merge", "--no-ff", "--no-edit", f"refs/remotes/{ORIGIN_MASTER}")

    fields = _lane_block(_status(lane), branch)

    # The discriminator: measured against the stale local master the file is the
    # lane's; measured against origin/master it is master's, which it is.
    assert "pyproject.toml" in lane.out(
        lane.root, "diff", "--name-only", f"{DEFAULT_BRANCH}..refs/heads/{branch}"
    ).splitlines()
    assert "pyproject.toml" not in lane.out(
        lane.root, "diff", "--name-only", f"{ORIGIN_MASTER}..refs/heads/{branch}"
    ).splitlines()
    assert _verdict(fields, "DEP_SURFACE") == "CLEAN"


# --- BL-147 AP-X WO-X-B: the Assessment world does not require Maintenance ---
#
# One lane-authored contract edit per world, on a NON-Maintenance branch, read by
# every consumer of the verdict: `preflight` (the binding guard and its exact
# refusal), `status` (the projection) and `selfcheck` (production vs the
# independent plain-Git oracle - AGREE proves both guards carry the exemption).

_WORLD_EDITS = [
    # (a) the Assessment world declares maintenance_required=False
    pytest.param("Gepetto/E3/assessment/uv.lock", "CLEAN", id="a-assessment-lock-passes"),
    # (b) the root world is unchanged
    pytest.param("uv.lock", "UNDECLARED", id="b-root-lock-refused"),
    # (c) the device world is unchanged
    pytest.param("Gepetto/EC/device_agents/uv.lock", "UNDECLARED", id="c-device-lock-refused"),
]


@pytest.mark.parametrize(("contract", "expected"), _WORLD_EDITS)
def test_world_contract_edit_on_a_feature_lane(
    lane: DrillRepo, contract: str, expected: str
) -> None:
    branch = "Lane9_Feature_BL910_World_Edit"
    lane.lane_branch(branch)
    lane.write(contract, "# drill: lane-authored lock edit\nversion = 1\n")
    lane.commit(f"lane edits {contract}")
    lane.git(lane.root, "push", "origin", branch)
    lane.git(lane.root, "switch", RETURN_BRANCH)
    before = _snapshot(lane)

    preflight = lane.run_dev_lanes("preflight", "-Branch", branch)
    text = _output(preflight)
    if expected == "CLEAN":
        assert preflight.returncode == EXIT_OK, text
        assert f"[OK] dependency surface CLEAN ({ORIGIN_MASTER}..{branch})" in text
        assert f"~ {contract}" in text, "the exempt file is still reported as touched"
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" not in text
    else:
        assert preflight.returncode == EXIT_BLOCKED, text
        # The refusal reason, verbatim as before this WO.
        assert (
            f"[BLOCK] UNDECLARED_DEPENDENCY_MAINTENANCE on {ORIGIN_MASTER}..{branch} "
            "(use a Lane<n>_Maintenance_... branch)"
        ) in text
        assert f"- {contract}" in text
    _assert_no_mutation(lane, before)

    # `status` and `selfcheck` project checked-out worktrees only.
    lane.git(lane.root, "switch", branch)
    assert _verdict(_lane_block(_status(lane), branch), "DEP_SURFACE") == expected

    selfcheck = lane.run_dev_lanes("selfcheck")
    fields = _fields(selfcheck)
    assert fields.get("VERDICT") == "AGREE", _output(selfcheck)
    assert selfcheck.returncode == EXIT_OK, _output(selfcheck)
