"""Drills for the `.githooks` master guard.

BL-138 AP-10 WO-E split these four cases out of `test_lifecycle_drills.py`. They
were always `dev.master_guard_hooks` evidence and never lane-lifecycle evidence;
sharing a file with the drill surface is what made them unseparable at execution
time. `--deselect` matches by node-id prefix, so a Family binding that file whole
could not be omitted from a T3 without deleting these nodes too -- claimed and
not executed, which 6.7 forbids. One file per protected property is what makes
the two independently deselectable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    DEFAULT_BRANCH,
    HOOKS_PATH,
    DrillRepo,
    build_drill_repo,
    requires_git,
    requires_powershell,
)
from tests.drills.drill_harness import (
    output as _output,
)

# D26/E2, unchanged by the split: every case here builds a throwaway repository
# and drives a real git/PowerShell child, so the whole module carries `process`
# and `dev.master_guard_hooks` declares the marker on the member that names it.
pytestmark = [pytest.mark.process, requires_git, requires_powershell]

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


# --- hook self-test writes nothing ----------------------------------------

def test_hook_self_test_writes_no_audit_log_on_master_with_break_glass(lane: DrillRepo) -> None:
    audit = lane.common_dir / "gepetto-master-guard.audit.log"
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    assert not audit.exists()

    result = lane.run_dev_lanes(
        "preflight", "-Branch", TARGET,
        env_extra={
            "GEPETTO_MASTER_GUARD": "break-glass",
            "GEPETTO_MASTER_GUARD_REASON": "drill",
        },
    )
    text = _output(result)

    assert "[OK] master guards active (.githooks, self-test mode)" in text
    assert not audit.exists(), audit.read_text(encoding="utf-8", errors="replace")


def test_the_same_conditions_do_write_when_the_hook_runs_for_real(lane: DrillRepo) -> None:
    """Non-vacuity: without the self-test marker the audit path is genuinely live."""
    audit = lane.common_dir / "gepetto-master-guard.audit.log"
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    lane.write("audited.txt", "audited\n")
    lane.git(lane.root, "add", "-A")

    committed = lane.git(
        lane.root, "commit", "-m", "break-glass commit on master", check=False,
        env_extra={
            "GEPETTO_MASTER_GUARD": "break-glass",
            "GEPETTO_MASTER_GUARD_REASON": "drill non-vacuity",
            "GIT_AUTHOR_DATE": "1767400000 +0000",
            "GIT_COMMITTER_DATE": "1767400000 +0000",
        },
    )
    assert committed.returncode == 0, committed.stdout + committed.stderr
    assert audit.is_file()
    assert "hook=prepare-commit-msg" in audit.read_text(encoding="utf-8")


# --- real enforcement still fires -----------------------------------------

def test_direct_master_commit_is_still_blocked_by_the_real_hook(lane: DrillRepo) -> None:
    lane.git(lane.root, "switch", DEFAULT_BRANCH)
    tip = lane.sha(DEFAULT_BRANCH)
    lane.write("forbidden.txt", "direct commit\n")
    lane.git(lane.root, "add", "-A")

    blocked = lane.git(lane.root, "commit", "-m", "direct master commit", check=False)
    text = blocked.stdout + blocked.stderr

    assert blocked.returncode != 0, text
    assert "BLOCK: direct master commit; only the prepared merge source is allowed" in text
    assert lane.sha(DEFAULT_BRANCH) == tip


def test_hook_self_test_mode_is_wired_into_both_hooks(lane: DrillRepo) -> None:
    for name in ("prepare-commit-msg", "pre-push"):
        source = (lane.root / HOOKS_PATH / name).read_text(encoding="utf-8")
        assert 'if [ "${GEPETTO_HOOK_SELFTEST:-}" = 1 ]; then' in source
        # The marker must be reported before any policy branch or audit write.
        marker = source.index("GEPETTO_HOOK_SELFTEST ok")
        assert marker < source.index("audit_break_glass()")
