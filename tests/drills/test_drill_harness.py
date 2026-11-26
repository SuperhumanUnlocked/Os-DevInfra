"""Self-tests for the temp-repo drill harness."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from gepetto_devinfra import revisions
from tests.devtools.dev_lanes_harness import Lanes
from tests.drills.drill_harness import (
    DrillRepo,
    build_drill_repo,
    requires_git,
)
from tests.process_support import (
    copy_fixture_universe,
    fixture_binding,
    fixture_git_env,
)

# Fixture isolation uses real Git children; keep the module process-bound.
pytestmark = [pytest.mark.process, requires_git]


@pytest.fixture
def repo(tmp_path: Path) -> DrillRepo:
    return build_drill_repo(tmp_path)


def test_no_global_config_is_reachable_from_a_drill(repo: DrillRepo, tmp_path: Path) -> None:
    # This checks DrillRepo's environment, not every fixture's Git subprocess.
    env = repo.env
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert Path(env["GIT_CONFIG_GLOBAL"]).is_relative_to(tmp_path.resolve())
    for path in (repo.base, repo.root, repo.origin, repo.common_dir,
                 Path(env["GIT_CONFIG_GLOBAL"])):
        assert path.resolve().is_relative_to(tmp_path.resolve()), path
    # Ambient GIT_* is stripped, so a caller's exported GIT_DIR cannot redirect a drill.
    assert {key for key in env if key.startswith("GIT_")} == {
        "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL", "GIT_TERMINAL_PROMPT",
        "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    }


# Copies must rebind mutable state without modifying their template or sibling.


_COPY_LANE = "Lane1_Feature_BL999_Drill_Lane"
_COPY_RETURN = "Lane1_Feature_BL997_Drill_Return"


def _git_out(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args],
                          capture_output=True, text=True, check=True,
                          env=fixture_git_env(root.parent / "git-config")).stdout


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
    copy, sibling = tmp_path / "copy", tmp_path / "sibling"
    for target in (copy, sibling):
        copy_fixture_universe(lanes_template, target, ("work",))
    work = copy / "work"
    assert fixture_binding(work) == fixture_binding(lanes_template / "work")
    _assert_names_only_itself(copy, lanes_template, work)
    _tamper_and_prove_others_untouched(work, Lanes(copy, None).branch, [
        (lanes_template / "work", lanes_template / "origin.git"),
        (sibling / "work", sibling / "origin.git"),
    ])
    assert fixture_binding(sibling / "work") == fixture_binding(lanes_template / "work")


def test_a_drill_lane_copy_is_a_fresh_build_and_only_itself(tmp_path: Path, lane_shape) -> None:
    copy = lane_shape(tmp_path / "copy", _COPY_LANE, _COPY_RETURN)
    sibling = lane_shape(tmp_path / "sibling", _COPY_LANE, _COPY_RETURN)
    template = lane_shape.templates[(_COPY_LANE, _COPY_RETURN)]
    assert fixture_binding(copy.root) == fixture_binding(template.root)
    _assert_names_only_itself(copy.base, template.base, copy.root)
    _tamper_and_prove_others_untouched(copy.root, _COPY_RETURN, [
        (template.root, template.origin), (sibling.root, sibling.origin),
    ])
    assert fixture_binding(sibling.root) == fixture_binding(template.root)
