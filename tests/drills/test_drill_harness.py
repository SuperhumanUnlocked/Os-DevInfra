"""Self-tests for the temp-repo drill harness."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from gepetto_devinfra import revisions
from tests.devtools.dev_lanes_harness import Lanes
from tests.drills.drill_harness import (
    DEFAULT_BRANCH,
    PWSH,
    DrillError,
    DrillRepo,
    Upstream,
    build_drill_repo,
    foreign_owner,
    mirrored_lane,
    requires_git,
    resolve_pwsh,
)
from tests.process_support import (
    copy_fixture_universe,
    fixture_binding,
    verified_product_pythonpath,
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


# --- per-worker fixture templates (BL-178 WO-1f-D) ------------------------
# `lanes` and the drill `lane` are built once per xdist worker and handed out as
# copies; these cases are the proof that a copy is a fresh build and nothing more.
# They name what they check instead of walking a tree: a walk in this Family's
# oracle reads as a repository-wide observation (test_evidence_category).


_COPY_LANE = "Lane1_Feature_BL999_Drill_Lane"
_COPY_RETURN = "Lane1_Feature_BL997_Drill_Return"


def _git_out(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True, check=True).stdout


def _candidate(root: Path) -> str:
    env = dict(os.environ, PYTHONPATH=verified_product_pythonpath(root))
    result = subprocess.run(
        [sys.executable, "-m", "gepetto_devinfra.quality.integration",
         "fingerprint", "--repo-root", str(root)],
        capture_output=True, text=True, cwd=root, env=env, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout.strip()


def _assert_names_only_itself(copy: Path, template: Path, work: Path) -> None:
    forms = {form.lower().encode() for form in
             (str(template), template.as_posix(), str(template).replace("\\", "\\\\"))}
    config = (work / ".git" / "config").read_bytes().lower()
    assert not any(form in config for form in forms)
    remotes = _git_out(work, "config", "--get-regexp", r"^remote\..*url$").splitlines()
    linked = [line.split(" ", 1)[1] for line in _git_out(work, "worktree", "list", "--porcelain").splitlines()
              if line.startswith("worktree ")]
    # Every manifest binary resolves, from the copy's own store.
    binaries = list(revisions.selected_binding(work, binary_names=None)["binaries"].values())
    targets = [line.split(" ", 1)[1] for line in remotes] + linked + binaries
    assert remotes and linked and binaries
    for target in targets:
        assert Path(target).resolve().is_relative_to(copy.resolve()), target


def _observed(work: Path, origin: Path) -> tuple[object, ...]:
    # What each mutation below would reach in a universe that shared it.
    return (
        _git_out(work, "for-each-ref"), _git_out(origin, "for-each-ref"),
        (work / ".githooks" / "pre-push").read_bytes(),
        revisions.selected_binding(work)["binding"],
    )


def _tamper_and_prove_others_untouched(work: Path, branch: str, others: list[tuple[Path, Path]]) -> None:
    before = [_observed(*pair) for pair in others]
    (work / "copy-only.txt").write_text("copy-only\n", encoding="utf-8")
    _git_out(work, "add", "-A")
    _git_out(work, "-c", "core.hooksPath=NUL", "commit", "-m", "copy-only")
    _git_out(work, "-c", "core.hooksPath=NUL", "push", "origin", branch)
    hook = work / ".githooks" / "pre-push"
    hook.write_bytes(hook.read_bytes() + b"\n# copy-only\n")
    export = Path(revisions.selected_binding(work)["export"])
    marker = export / "gepetto_devinfra" / "__init__.py"
    marker.write_bytes(marker.read_bytes() + b"\n# copy-only\n")
    with pytest.raises(revisions.RevisionError, match="EXPORT_CONTENT_MISMATCH"):
        revisions.selected_binding(work)
    # selected_binding re-verifies each export against its Git tree, so an
    # unchanged binding is also an unchanged export.
    assert [_observed(*pair) for pair in others] == before


def test_a_lanes_copy_is_a_fresh_build_and_only_itself(tmp_path: Path, lanes_template: Path) -> None:
    fresh = Lanes(tmp_path / "fresh", None).build()
    copy, sibling = tmp_path / "copy", tmp_path / "sibling"
    for target in (copy, sibling):
        copy_fixture_universe(lanes_template, target, ("work",))
    work = copy / "work"
    # A side worktree only so the link check below has a link to check.
    _git_out(work, "worktree", "add", str(copy / "linked"), "master")

    assert _candidate(work) == _candidate(fresh.repo)
    assert fixture_binding(work) == fixture_binding(fresh.repo)
    _assert_names_only_itself(copy, lanes_template, work)
    _tamper_and_prove_others_untouched(work, fresh.branch, [
        (lanes_template / "work", lanes_template / "origin.git"),
        (sibling / "work", sibling / "origin.git"),
    ])
    assert fixture_binding(sibling / "work") == fixture_binding(fresh.repo)


def test_a_drill_lane_copy_is_a_fresh_build_and_only_itself(tmp_path: Path, lane_shape) -> None:
    fresh = mirrored_lane(tmp_path / "fresh", _COPY_LANE, return_branch=_COPY_RETURN)
    copy = lane_shape(tmp_path / "copy", _COPY_LANE, _COPY_RETURN)
    sibling = lane_shape(tmp_path / "sibling", _COPY_LANE, _COPY_RETURN)
    template = lane_shape.templates[(_COPY_LANE, _COPY_RETURN)]
    copy.add_worktree("linked", _COPY_LANE)

    # Same commit clock: every ref, and the next commit, get the fresh build's SHA.
    assert copy.snapshot_refs() == fresh.snapshot_refs()
    for repo in (fresh, copy):
        repo.write("next.txt", "next\n")
    assert copy.commit("next") == fresh.commit("next")
    assert _candidate(copy.root) == _candidate(fresh.root)
    assert fixture_binding(copy.root) == fixture_binding(fresh.root)
    _assert_names_only_itself(copy.base, template.base, copy.root)
    _tamper_and_prove_others_untouched(copy.root, _COPY_RETURN, [
        (template.root, template.origin), (sibling.root, sibling.origin),
    ])
    assert fixture_binding(sibling.root) == fixture_binding(fresh.root)
