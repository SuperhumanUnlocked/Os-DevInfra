"""Provenance verdicts against synthetic lane roots."""

import os
from types import SimpleNamespace

import pytest

from gepetto_devinfra.devtools.provenance import FAIL, PASS, check, is_repo_root


def make_lane(tmp_path, name, *, with_venv=False, as_repo=True):
    """Synthetic lane root — a directory tree, never a git worktree (D27)."""
    root = tmp_path / name
    (root / "Gepetto").mkdir(parents=True)
    if as_repo:
        (root / "pyproject.toml").write_text("[project]\nname='fake'\n", encoding="utf-8")
    (root / "Gepetto" / "__init__.py").write_text("", encoding="utf-8")
    if with_venv:
        (root / ".venv" / "Scripts").mkdir(parents=True)
    return root


def good_state(root, module_file=None):
    """Keyword args describing a fully compliant interpreter state."""
    return {
        "cwd": str(root),
        "pythonpath": str(root),
        "sys_path": [str(root), str(root / "Gepetto")],
        "importer": lambda: SimpleNamespace(
            __file__=str(module_file or (root / "Gepetto" / "__init__.py"))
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
        state = good_state(lane) | {"cwd": str(lane / "Gepetto")}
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

    def test_gepetto_resolves_outside_lane(self, tmp_path, lane):
        other = make_lane(tmp_path, "lane-2")
        state = good_state(lane) | {
            "importer": lambda: SimpleNamespace(__file__=str(other / "Gepetto" / "__init__.py"))
        }
        result = check(lane, **state)
        assert any("resolves outside the lane root" in r for r in result.reasons)

    def test_import_failure_is_reported_not_raised(self, lane):
        def boom():
            raise ImportError("no Gepetto here")

        result = check(lane, **(good_state(lane) | {"importer": boom}))
        assert any("import Gepetto failed" in r for r in result.reasons)

    def test_module_without_file_cannot_prove_origin(self, lane):
        state = good_state(lane) | {"importer": lambda: SimpleNamespace()}
        result = check(lane, **state)
        assert any("has no __file__" in r for r in result.reasons)

    def test_non_primary_lane_with_local_venv_is_forbidden(self, tmp_path):
        lane2 = make_lane(tmp_path, "lane-2", with_venv=True)
        result = check(lane2, is_primary=False, **good_state(lane2))
        assert any("forbidden by D23" in r for r in result.reasons)

    def test_primary_lane_may_own_a_venv(self, tmp_path):
        lane1 = make_lane(tmp_path, "lane-1", with_venv=True)
        assert check(lane1, is_primary=True, **good_state(lane1)).ok

    def test_all_reasons_are_collected_not_just_the_first(self, tmp_path, lane):
        other = make_lane(tmp_path, "elsewhere")
        state = {
            "cwd": str(other),
            "pythonpath": "",
            "sys_path": [str(other), str(lane)],
            "importer": lambda: SimpleNamespace(__file__=str(other / "Gepetto" / "__init__.py")),
        }
        result = check(lane, **state)
        assert len(result.reasons) >= 4
        assert FAIL in result.render()


class TestIsRepoRoot:
    def test_requires_both_markers(self, tmp_path, lane):
        assert is_repo_root(lane)
        assert not is_repo_root(make_lane(tmp_path, "no-pyproject", as_repo=False))
        assert not is_repo_root(tmp_path / "missing")


class TestNoSideEffects:
    def test_check_mutates_no_process_state(self, lane):
        import sys

        cwd_before, path_before = os.getcwd(), list(sys.path)
        env_before = dict(os.environ)
        check(lane, **good_state(lane))
        assert os.getcwd() == cwd_before
        assert sys.path == path_before
        assert dict(os.environ) == env_before
