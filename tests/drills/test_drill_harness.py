"""Self-tests for the temp-repo drill harness."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.drills.drill_harness import (
    DEFAULT_BRANCH,
    PWSH,
    DrillError,
    DrillRepo,
    Upstream,
    build_drill_repo,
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


def test_build_refuses_an_unseeded_master(tmp_path: Path) -> None:
    with pytest.raises(DrillError):
        DrillRepo(tmp_path, name="empty").build(commits=0)


# --- (b) lane branch with the correct upstream ----------------------------


# --- (c) lane branch with the wrong upstream ------------------------------


# --- (d) target behind its own upstream -----------------------------------


# --- (e) target missing the latest origin/master --------------------------


# --- (f) out-of-band remote advance (race constructor) --------------------


# --- (g) control state in the git common dir ------------------------------


# --- Windows-robust per-repo git configuration ----------------------------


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
