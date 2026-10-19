"""Self-tests for the temp-repo drill harness."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    CONTROL_STATE_COMMON_KEYS,
    CONTROL_STATE_SCHEMA_VERSION,
    DEFAULT_BRANCH,
    PWSH,
    DrillError,
    DrillRepo,
    Upstream,
    build_drill_repo,
    current_owner,
    foreign_owner,
    requires_git,
    resolve_pwsh,
)

# D26/E2. The drill tree measures 409.7 s standalone: every case here builds a
# throwaway repository and drives tools/dev-lanes.ps1 through a real PowerShell
# child, exactly as the dev-lanes matrix does. Same production cost, same marker.
# Module-level, because dev.lifecycle_drill_surface binds this module as one
# member -- a module where only some cases carried the marker would be a member
# the substituting run executes in part and attests in whole. (BL-138 AP-10 WO-C
# replaced that Family's directory member with a per-module enumeration; the
# marker reasoning is unchanged, the unit it applies to is now the file.)
pytestmark = [pytest.mark.process, requires_git]


@pytest.fixture
def repo(tmp_path: Path) -> DrillRepo:
    return build_drill_repo(tmp_path)


# --- (a) fresh repo with bare origin + seeded master ----------------------

def test_build_creates_a_bare_origin_with_a_pushed_master(repo: DrillRepo) -> None:
    facts = repo.facts()
    assert repo.out(repo.origin, "rev-parse", "--is-bare-repository") == "true"
    assert facts.master_tip == facts.origin_master_tip
    assert facts.checked_out == DEFAULT_BRANCH
    assert repo.upstream_of(DEFAULT_BRANCH) == f"origin/{DEFAULT_BRANCH}"


def test_seed_commit_count_is_configurable(tmp_path: Path) -> None:
    repo = DrillRepo(tmp_path, name="five")
    built = repo.build(commits=5)
    assert len(built.seed_commits) == 5
    assert built.master_tip == built.seed_commits[-1]
    assert int(repo.out(repo.root, "rev-list", "--count", DEFAULT_BRANCH)) == 5


def test_build_refuses_an_unseeded_master(tmp_path: Path) -> None:
    with pytest.raises(DrillError):
        DrillRepo(tmp_path, name="empty").build(commits=0)


def test_common_dir_resolves_inside_the_temp_repo(repo: DrillRepo, tmp_path: Path) -> None:
    common = repo.common_dir
    assert common == (repo.root / ".git").resolve()
    assert common.is_relative_to(tmp_path.resolve())


# --- (b) lane branch with the correct upstream ----------------------------

def test_lane_branch_tracks_its_own_remote(repo: DrillRepo) -> None:
    branch = repo.lane_branch("lane/ok")
    assert branch.upstream == "origin/lane/ok"
    assert repo.out(repo.root, "rev-parse", "--abbrev-ref", "lane/ok@{u}") == "origin/lane/ok"
    assert (branch.ahead, branch.behind) == (0, 0)
    assert branch.origin_tip == branch.tip
    assert branch.base == repo.facts().origin_master_tip
    assert branch.contains_origin_master


# --- (c) lane branch with the wrong upstream ------------------------------

def test_wrong_upstream_branch_tracks_origin_master(repo: DrillRepo) -> None:
    branch = repo.lane_branch("lane/wrong", upstream=Upstream.MASTER)
    assert repo.out(
        repo.root, "rev-parse", "--abbrev-ref", "lane/wrong@{u}"
    ) == f"origin/{DEFAULT_BRANCH}"
    assert branch.upstream == f"origin/{DEFAULT_BRANCH}"
    # The branch still exists remotely -- only the tracking wiring is wrong, which is
    # exactly why nothing downstream notices it.
    assert repo.exists_origin("lane/wrong")
    assert branch.ahead == 1 and branch.behind == 0


def test_upstreamless_branch_has_no_tracking_ref(repo: DrillRepo) -> None:
    branch = repo.lane_branch("lane/none", upstream=Upstream.NONE, push=False)
    assert branch.upstream is None
    assert branch.origin_tip is None
    assert repo.git(
        repo.root, "rev-parse", "--abbrev-ref", "lane/none@{u}", check=False
    ).returncode != 0


def test_unpushed_own_upstream_is_refused(repo: DrillRepo) -> None:
    with pytest.raises(DrillError):
        repo.lane_branch("lane/unpushed", upstream=Upstream.OWN, push=False)


# --- (d) target behind its own upstream -----------------------------------

def test_behind_own_upstream_is_zero_ahead_n_behind(repo: DrillRepo) -> None:
    state = repo.scenario_behind_own_upstream("lane/behind", commits=2)
    counts = repo.out(
        repo.root, "rev-list", "--left-right", "--count", "lane/behind...lane/behind@{u}"
    )
    assert counts.split() == ["0", "2"]
    assert (state.branch.ahead, state.branch.behind) == (0, 2)
    assert state.advance is not None
    assert state.advance.ref == "lane/behind"
    assert state.advance.new_tip == state.branch.upstream_tip
    assert state.advance.previous_tip == state.branch.tip


# --- (e) target missing the latest origin/master --------------------------

def test_stale_target_no_longer_contains_origin_master(repo: DrillRepo) -> None:
    state = repo.scenario_stale_target("lane/stale", commits=2)
    ancestry = repo.git(
        repo.root, "merge-base", "--is-ancestor",
        f"refs/remotes/origin/{DEFAULT_BRANCH}", "lane/stale", check=False,
    )
    assert ancestry.returncode != 0
    assert state.branch.contains_origin_master is False
    # The target is stale against master while being perfectly in sync with its own
    # upstream -- the sec.2.1 gap is invisible to every ahead/behind check.
    assert (state.branch.ahead, state.branch.behind) == (0, 0)
    assert state.advance is not None and state.advance.ref == DEFAULT_BRANCH


# --- (f) out-of-band remote advance (race constructor) --------------------

def test_advance_without_fetch_leaves_the_tracking_ref_behind(repo: DrillRepo) -> None:
    repo.lane_branch("lane/race")
    before = repo.tracking_tip("lane/race")
    advance = repo.advance_origin("lane/race", commits=1, fetch=False)
    assert advance.fetched is False
    assert advance.previous_tip == before
    assert advance.new_tip != before
    # The remote moved; the clone has not yet been told. Two fixture-controlled points.
    assert repo.tracking_tip("lane/race") == before
    assert repo.origin_tip("lane/race") == advance.new_tip
    repo.fetch()
    assert repo.tracking_tip("lane/race") == advance.new_tip


def test_advance_does_not_move_the_drill_repo_head(repo: DrillRepo) -> None:
    repo.lane_branch("lane/quiet")
    head = repo.sha("HEAD")
    repo.advance_origin(DEFAULT_BRANCH, commits=1)
    assert repo.sha("HEAD") == head
    assert repo.checked_out == "lane/quiet"
    assert repo.git(repo.root, "status", "--porcelain").stdout == ""


def test_advance_refuses_an_absent_remote_branch(repo: DrillRepo) -> None:
    with pytest.raises(DrillError):
        repo.advance_origin("lane/never-pushed")


# --- (g) control state in the git common dir ------------------------------

def test_control_state_roundtrips_with_the_common_block(repo: DrillRepo) -> None:
    written = repo.write_control_state(
        run_id="drill-run-0007", operation_kind="integrate", phase="PREPARED"
    )
    assert written.path == repo.common_dir / "gepetto-run-state.json"
    assert repo.read_control_state() == written.payload
    assert tuple(sorted(written.payload)) == tuple(sorted(CONTROL_STATE_COMMON_KEYS))
    assert written.payload["schema_version"] == CONTROL_STATE_SCHEMA_VERSION
    assert written.payload["operation_kind"] == "integrate"
    assert written.payload["owner"] == current_owner().to_dict()
    assert written.payload["state_hashes"]["head"] == repo.sha("HEAD")


def test_control_state_owner_fields_are_configurable(repo: DrillRepo) -> None:
    mine = current_owner()
    theirs = foreign_owner()
    repo.write_control_state(owner=theirs)
    stored = repo.read_control_state()["owner"]
    assert stored == theirs.to_dict()
    assert stored["pid"] != mine.pid
    assert stored["host"] != mine.host
    assert stored["process_start_time"] != mine.process_start_time


def test_control_state_absence_and_removal_are_observable(repo: DrillRepo) -> None:
    assert repo.read_control_state() is None
    assert repo.clear_control_state() is False
    repo.write_control_state()
    assert repo.clear_control_state() is True
    assert repo.read_control_state() is None


# --- Windows-robust per-repo git configuration ----------------------------

@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("user.name", "Gepetto Drill"),
        ("user.email", "drill@example.invalid"),
        ("init.defaultBranch", DEFAULT_BRANCH),
        ("commit.gpgsign", "false"),
        ("core.autocrlf", "false"),
    ],
)
def test_repo_config_is_declared_locally(repo: DrillRepo, key: str, value: str) -> None:
    assert repo.out(repo.root, "config", "--local", "--get", key) == value


def test_no_global_config_is_reachable_from_a_drill(repo: DrillRepo, tmp_path: Path) -> None:
    # Both halves matter: the four keys above are set --local (never --global), and
    # the env redirects any global/system config into tmp_path, so even a stray
    # --global write could not escape the fixture.
    env = repo.env
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert Path(env["GIT_CONFIG_GLOBAL"]).is_relative_to(tmp_path.resolve())
    # Ambient GIT_* is stripped, so a caller's exported GIT_DIR cannot redirect a drill.
    assert {key for key in env if key.startswith("GIT_")} == {
        "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT",
        "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    }


# --- containment guard (MUST 3) -------------------------------------------

def test_builders_leave_cwd_and_environment_unchanged(tmp_path: Path) -> None:
    """Every builder, back to back, under one before/after snapshot."""
    cwd_before = Path.cwd()
    env_before = dict(os.environ)

    built = build_drill_repo(tmp_path, name="guard", commits=2)
    correct = built.lane_branch("lane/a")
    wrong = built.lane_branch("lane/b", upstream=Upstream.MASTER)
    behind = built.scenario_behind_own_upstream("lane/c")
    stale = built.scenario_stale_target("lane/d")
    race = built.advance_origin(DEFAULT_BRANCH, commits=1, fetch=False)
    state = built.write_control_state(owner=foreign_owner())

    assert Path.cwd() == cwd_before
    assert dict(os.environ) == env_before

    root = tmp_path.resolve()
    produced = [
        built.base, built.root, built.origin, built.common_dir, state.path,
        behind.repo.root, behind.repo.origin, stale.repo.common_dir,
        Path(built.env["GIT_CONFIG_GLOBAL"]),
    ]
    for path in produced:
        assert path.is_relative_to(root), path
    # Nothing landed beside the fixture root either.
    assert sorted(item.name for item in root.iterdir()) == sorted(
        {"guard", "guard-origin.git", "guard-side", "guard-gitconfig"}
    )
    assert correct.upstream == "origin/lane/a"
    assert wrong.upstream == f"origin/{DEFAULT_BRANCH}"
    assert race.fetched is False


# --- PowerShell probe -----------------------------------------------------

def test_powershell_probe_resolves_the_one_supported_interpreter() -> None:
    resolved = resolve_pwsh()
    assert resolved == PWSH
    if resolved is None:
        pytest.skip("pwsh not installed; the drills that need it skip")
    assert resolved.is_file()
    assert resolved.is_absolute()
