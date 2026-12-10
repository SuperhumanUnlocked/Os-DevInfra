"""Provenance verdicts against synthetic lane roots."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from os_devinfra.devtools import provenance as provenance_module
from os_devinfra.devtools.provenance import (
    FAIL,
    PASS,
    check,
    check_provider,
    is_repo_root,
)


def make_lane(tmp_path, name, *, with_venv=False, as_repo=True):
    """Synthetic lane root — a directory tree, never a git worktree (D27)."""
    root = tmp_path / name
    (root / "os_organism").mkdir(parents=True)
    if as_repo:
        (root / "pyproject.toml").write_text("[project]\nname='fake'\n", encoding="utf-8")
    (root / "os_organism" / "__init__.py").write_text("", encoding="utf-8")
    if with_venv:
        (root / ".venv" / "Scripts").mkdir(parents=True)
    return root


def place_git(root, kind):
    """``dir`` is a primary checkout; ``file`` is a linked worktree."""
    git = root / ".git"
    if kind == "dir":
        git.mkdir()
    else:
        git.write_text("gitdir: /unused\n", encoding="utf-8")


def good_state(root, module_file=None):
    """Keyword args describing a fully compliant interpreter state."""
    return {
        "cwd": str(root),
        "pythonpath": str(root),
        "sys_path": [str(root), str(root / "os_organism")],
        "importer": lambda: SimpleNamespace(
            __file__=str(module_file or (root / "os_organism" / "__init__.py"))
        ),
    }


@pytest.fixture
def lane(tmp_path):
    return make_lane(tmp_path, "lane-1")


class TestPass:
    def test_fully_compliant_state_passes(self, lane):
        result = check(lane, **good_state(lane))
        assert result.verdict == PASS
        assert result.ok
        assert result.reasons == ()
        assert result.render() == PASS

    def test_subdirectory_cwd_is_inside_the_lane(self, lane):
        state = good_state(lane) | {"cwd": str(lane / "os_organism")}
        assert check(lane, **state).ok

    def test_extra_pythonpath_entries_after_lane_root_are_fine(self, lane):
        state = good_state(lane) | {"pythonpath": os.pathsep.join([str(lane), r"C:\other"])}
        assert check(lane, **state).ok

    def test_non_repo_entries_before_lane_root_are_fine(self, tmp_path, lane):
        plain = tmp_path / "plain"
        plain.mkdir()
        state = good_state(lane) | {"sys_path": [str(plain), str(lane)]}
        assert check(lane, **state).ok


class TestFail:
    def test_missing_lane_root_fails_immediately(self, tmp_path):
        result = check(tmp_path / "nope")
        assert result.verdict == FAIL
        assert "lane root does not exist" in result.reasons[0]

    def test_cwd_outside_lane(self, tmp_path, lane):
        other = make_lane(tmp_path, "elsewhere")
        result = check(lane, **(good_state(lane) | {"cwd": str(other)}))
        assert not result.ok
        assert any("cwd is outside the lane root" in r for r in result.reasons)

    def test_pythonpath_unset(self, lane):
        result = check(lane, **(good_state(lane) | {"pythonpath": ""}))
        assert any("PYTHONPATH is unset" in r for r in result.reasons)

    def test_pythonpath_does_not_begin_with_lane_root(self, tmp_path, lane):
        other = make_lane(tmp_path, "lane-2")
        state = good_state(lane) | {"pythonpath": os.pathsep.join([str(other), str(lane)])}
        result = check(lane, **state)
        assert any("does not begin with the lane root" in r for r in result.reasons)

    def test_foreign_repo_root_precedes_lane_on_sys_path(self, tmp_path, lane):
        foreign = make_lane(tmp_path, "foreign-repo")
        state = good_state(lane) | {"sys_path": [str(foreign), str(lane)]}
        result = check(lane, **state)
        assert any("foreign repository root precedes" in r for r in result.reasons)

    def test_lane_root_absent_from_sys_path(self, lane):
        result = check(lane, **(good_state(lane) | {"sys_path": [r"C:\somewhere"]}))
        assert any("lane root is not on sys.path" in r for r in result.reasons)

    def test_product_resolves_outside_lane(self, tmp_path, lane):
        other = make_lane(tmp_path, "lane-2")
        state = good_state(lane) | {
            "importer": lambda: SimpleNamespace(__file__=str(other / "os_organism" / "__init__.py"))
        }
        result = check(lane, **state)
        assert any("resolves outside the lane root" in r for r in result.reasons)

    def test_import_failure_is_reported_not_raised(self, lane):
        def boom():
            raise ImportError("no os_organism here")

        result = check(lane, **(good_state(lane) | {"importer": boom}))
        assert any("import os_organism failed" in r for r in result.reasons)

    def test_module_without_file_cannot_prove_origin(self, lane):
        state = good_state(lane) | {"importer": lambda: SimpleNamespace()}
        result = check(lane, **state)
        assert any("has no __file__" in r for r in result.reasons)

    def test_all_reasons_are_collected_not_just_the_first(self, tmp_path, lane):
        other = make_lane(tmp_path, "elsewhere")
        state = {
            "cwd": str(other),
            "pythonpath": "",
            "sys_path": [str(other), str(lane)],
            "importer": lambda: SimpleNamespace(__file__=str(other / "os_organism" / "__init__.py")),
        }
        result = check(lane, **state)
        assert len(result.reasons) >= 4
        assert FAIL in result.render()


class TestIsRepoRoot:
    def test_requires_both_markers(self, tmp_path, lane):
        assert is_repo_root(lane)
        assert not is_repo_root(make_lane(tmp_path, "no-pyproject", as_repo=False))
        assert not is_repo_root(tmp_path / "missing")


class TestTopology:
    @pytest.mark.parametrize(
        ("stated", "git_kind", "venv", "ok"),
        [
            (True, "dir", False, True),
            (False, "file", True, True),
            (True, "file", True, False),
            (False, "dir", False, False),
            (None, "file", True, True),
        ],
        ids=["primary-dir", "worktree-file-venv", "primary-on-file", "worktree-on-dir", "unstated"],
    )
    def test_stated_lane_kind_selects_git_topology(self, tmp_path, stated, git_kind, venv, ok):
        lane = make_lane(tmp_path, "lane", with_venv=venv)
        place_git(lane, git_kind)
        result = check(lane, is_primary=stated, **good_state(lane))
        assert result.ok is ok
        if not ok:
            needle = "not a directory" if stated is True else "not a file"
            assert any(needle in reason for reason in result.reasons)

    def test_check_provider_accepts_a_linked_worktree(self, tmp_path, monkeypatch):
        """Provider proof states no lane kind, so a linked worktree with a lane .venv passes."""
        lane = make_lane(tmp_path, "lane-2", with_venv=True)
        place_git(lane, "file")
        refused = check(lane, is_primary=True, **good_state(lane))
        assert not refused.ok and any("not a directory" in reason for reason in refused.reasons)
        tool = Path(provenance_module.__file__).resolve().parents[2]
        lock = lane / "uv.lock"
        lock.write_text("version = 1\n", encoding="utf-8")
        digest = hashlib.sha256(lock.read_bytes()).hexdigest()
        canonical = lane / ".venv" / "Scripts" / "python.exe"
        stated = {}

        def spy(lane_root, **kwargs):
            stated["is_primary"] = kwargs.get("is_primary", None)
            state = good_state(lane)
            state["pythonpath"] = os.pathsep.join([str(lane), str(tool)])
            state["sys_path"] = [str(lane), str(tool)]
            state.update(kwargs)
            state["is_primary"] = stated["is_primary"]
            return check(lane_root, **state)

        monkeypatch.setattr(provenance_module, "check", spy)
        result = check_provider(
            lane,
            tool,
            expected_python=canonical,
            actual_python=canonical,
            actual_prefix=canonical.parent.parent,
            lock_path=lock,
            lock_sha256=digest,
            modules={"os_organism.item": SimpleNamespace(__file__=str(lane / "os_organism" / "__init__.py"))},
        )
        assert stated["is_primary"] is None
        assert result.ok, result.reasons


class TestCli:
    def test_cli_lane_kind_has_three_states(self, monkeypatch):
        seen = []

        def fake_check(*args, **kwargs):
            seen.append(kwargs.get("is_primary", "missing"))
            return provenance_module.ProvenanceResult(PASS)

        monkeypatch.setattr(provenance_module, "check", fake_check)
        base = ["--lane-root", "L", "--tool-root", "T"]
        assert provenance_module.main([*base, "--primary"]) == 0
        assert provenance_module.main([*base, "--non-primary"]) == 0
        assert provenance_module.main(base) == 0
        assert seen == [True, False, None]

    def test_provider_cli_does_not_state_a_lane_kind(self, monkeypatch):
        seen = {}

        def fake_provider(*args, **kwargs):
            seen["provider"] = kwargs
            return provenance_module.ProvenanceResult(PASS)

        def fake_check(*args, **kwargs):
            seen["check"] = kwargs
            return provenance_module.ProvenanceResult(FAIL, ("check ran",))

        monkeypatch.setattr(provenance_module, "check_provider", fake_provider)
        monkeypatch.setattr(provenance_module, "check", fake_check)
        code = provenance_module.main([
            "--lane-root", "L", "--tool-root", "T", "--non-primary",
            "--expected-python", "py", "--lock-path", "lock", "--lock-sha256", "abc",
        ])
        assert code == 0
        assert "is_primary" not in seen["provider"]
        assert "check" not in seen


class TestNoSideEffects:
    def test_check_mutates_no_process_state(self, lane):
        import sys

        cwd_before, path_before = os.getcwd(), list(sys.path)
        env_before = dict(os.environ)
        check(lane, **good_state(lane))
        assert os.getcwd() == cwd_before
        assert sys.path == path_before
        assert dict(os.environ) == env_before
