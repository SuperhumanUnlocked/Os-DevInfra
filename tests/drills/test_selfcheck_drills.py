"""Drills for the read-only lane selfcheck command."""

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
    result_block as _result_block,
)

pytestmark = [pytest.mark.process, requires_git, requires_powershell]

EXIT_OK = 0
EXIT_BLOCKED = 2

LANE = "Lane1_Feature_BL999_Drill_Lane"
OTHER = "Lane2_Feature_BL998_Drill_Other"
MAINT = "Lane1_Maintenance_BL996_Drill_Maint"
ORIGIN_MASTER = f"origin/{DEFAULT_BRANCH}"
INJECT_ENV = "GEPETTO_DEV_LANES_SELFCHECK_INJECT"


def _selfcheck(repo: DrillRepo, *extra: str, env_extra: dict[str, str] | None = None):
    return repo.run_dev_lanes("selfcheck", *extra, env_extra=env_extra)


def _read_only_baseline(repo: DrillRepo) -> tuple[dict[str, str], str]:
    return repo.snapshot_refs(), repo.fetch_record()


def _assert_read_only(repo: DrillRepo, baseline: tuple[dict[str, str], str]) -> None:
    refs, fetched = baseline
    _assert_no_mutation(repo, refs)
    assert repo.fetch_record() == fetched, "a read-only run touched FETCH_HEAD"


def _fields(result) -> dict[str, str]:
    fields: dict[str, str] = {}
    for raw in _output(result).splitlines():
        line = " ".join(raw.split())
        if ": " in line and not line.startswith("=="):
            key, _, value = line.partition(": ")
            fields.setdefault(key.strip(), value.strip())
    return fields


@pytest.fixture
def lane(tmp_path: Path) -> DrillRepo:
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(LANE)
    return repo


def test_matching_production_and_oracle_is_pass(lane: DrillRepo) -> None:
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)
    text = _output(result)
    block = _result_block(result)
    fields = _fields(result)

    assert result.returncode == EXIT_OK, text
    assert block["RESULT"] == "PASS"
    assert block["EXIT_CODE"] == "0"
    assert block["RUN_ID"].startswith("run:")
    assert block["RECEIPT_PATH"] == ""
    assert fields["VERDICT"] == "AGREE"
    assert fields["DISAGREED"] == "0"
    assert fields["FETCH"] == "no (read-only)"
    _assert_read_only(lane, baseline)


def test_injected_single_fact_disagreement_is_blocked(lane: DrillRepo) -> None:
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane, env_extra={INJECT_ENV: "WORKTREE_STATE"})
    text = _output(result)
    block = _result_block(result)
    fields = _fields(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert block["RESULT"] == "BLOCKED"
    assert block["EXIT_CODE"] == "2"
    assert fields["VERDICT"] == "DISAGREEMENT"
    assert fields["FACT"].endswith(":WORKTREE_STATE")
    assert fields["PRODUCTION"] == "INJECTED_DISAGREEMENT"
    assert fields["ORACLE"] == "CLEAN"
    assert "RESULT=FAIL" not in text
    _assert_read_only(lane, baseline)


def test_detached_worktree_agrees(lane: DrillRepo) -> None:
    lane.git(lane.root, "switch", "--detach", "HEAD")
    assert lane.is_detached()
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)
    fields = _fields(result)

    assert result.returncode == EXIT_OK, _output(result)
    assert _result_block(result)["RESULT"] == "PASS"
    assert fields["VERDICT"] == "AGREE"
    _assert_read_only(lane, baseline)


def test_linked_detached_worktree_agrees(lane: DrillRepo) -> None:
    lane.git(lane.root, "switch", "-c", OTHER, "--no-track", f"refs/remotes/{ORIGIN_MASTER}")
    lane.git(lane.root, "push", "-u", "origin", OTHER)
    lane.git(lane.root, "switch", LANE)
    linked = lane.add_worktree("linked", OTHER)
    lane.git(linked, "switch", "--detach", "HEAD")
    assert lane.is_detached(repo=linked)
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert _result_block(result)["RESULT"] == "PASS"
    assert _fields(result)["WORKTREES"] == "2"
    _assert_read_only(lane, baseline)


def test_ahead_behind_and_diverged_agree(lane: DrillRepo) -> None:
    lane.advance_origin(LANE, commits=1, fetch=True)
    lane.write("local-only.txt", "diverged local\n")
    lane.git(lane.root, "add", "-A")
    lane.commit("local exclusive on occupied lane")
    counts = lane.out(
        lane.root, "rev-list", "--left-right", "--count", f"origin/{LANE}...{LANE}"
    ).split()
    assert len(counts) >= 2
    assert int(counts[0]) > 0 and int(counts[1]) > 0
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)

    assert result.returncode == EXIT_OK, _output(result)
    assert _result_block(result)["RESULT"] == "PASS"
    _assert_read_only(lane, baseline)


def test_dirty_worktree_agrees(lane: DrillRepo) -> None:
    lane.write("scratch.txt", "uncommitted\n")
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)

    assert result.returncode == EXIT_OK, _output(result)
    assert _result_block(result)["RESULT"] == "PASS"
    _assert_read_only(lane, baseline)


def test_undeclared_dependency_surface_agrees(lane: DrillRepo) -> None:
    lane.write(
        "pyproject.toml",
        '[project]\nname = "drill-lane-root"\nversion = "1"\n',
    )
    lane.git(lane.root, "add", "-A")
    lane.commit("lane-authored dependency change")
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)

    assert result.returncode == EXIT_OK, _output(result)
    assert _result_block(result)["RESULT"] == "PASS"
    _assert_read_only(lane, baseline)


def test_declared_maintenance_dependency_surface_agrees(tmp_path: Path) -> None:
    repo = build_drill_repo(tmp_path, commits=2)
    repo.mirror_lane_root()
    repo.lane_branch(MAINT)
    repo.write(
        "pyproject.toml",
        '[project]\nname = "drill-lane-root"\nversion = "2"\n',
    )
    repo.git(repo.root, "add", "-A")
    repo.commit("maintenance dependency change")
    baseline = _read_only_baseline(repo)

    result = _selfcheck(repo)

    assert result.returncode == EXIT_OK, _output(result)
    assert _result_block(result)["RESULT"] == "PASS"
    _assert_read_only(repo, baseline)


def test_active_run_phase_projection_agrees(lane: DrillRepo) -> None:
    lane.write_integrate_state(branch=LANE, return_branch=LANE, phase="INTEGRATING")
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane)
    block = _result_block(result)

    assert result.returncode == EXIT_OK, _output(result)
    assert block["RESULT"] == "PASS"
    assert block["RUN_ID"] == "run:" + "0" * 32
    _assert_read_only(lane, baseline)


def test_fetch_switch_does_not_mutate(lane: DrillRepo) -> None:
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane, "-Fetch")
    text = _output(result)

    assert result.returncode == EXIT_OK, text
    assert _fields(result)["FETCH"] == "no (read-only)"
    _assert_read_only(lane, baseline)


def test_apply_is_refused(lane: DrillRepo) -> None:
    baseline = _read_only_baseline(lane)

    result = _selfcheck(lane, "-Apply")
    text = _output(result)

    assert result.returncode == EXIT_BLOCKED, text
    assert "-Apply is valid only for: assign, sync, retire, park, recover" in text
    _assert_read_only(lane, baseline)


def test_selfcheck_never_asserts_declared_authority(lane: DrillRepo) -> None:
    result = _selfcheck(lane)
    text = _output(result).lower()

    assert result.returncode == EXIT_OK, _output(result)
    for forbidden in ("assigned to", "approved", "authorized for", "active lane"):
        assert forbidden not in text, forbidden
