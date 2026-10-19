"""Dependency-surface matrix against disposable git repositories."""

import shutil

import pytest

from tests.devtools.dev_lanes_harness import (
    _PWSH,
    _TOOL,
    EXIT_BLOCKED,
    EXIT_OK,
    _git,
)

pytestmark = [
    pytest.mark.process,
    pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available"),
    pytest.mark.skipif(shutil.which("git") is None, reason="git not available"),
    pytest.mark.skipif(not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"),
]


class TestReturnBranchFreshness:
    def test_undeclared_dependency_change_is_blocked(self, lanes):
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" in r.stdout

    def test_declared_dependency_maintenance_is_allowed(self, lanes):
        lanes.rename_branch("Lane1_Maintenance_BL120_Dependency_Refresh")
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_OK, r.stdout + r.stderr
        assert "branch is a Maintenance lane" in r.stdout

    def test_maintenance_word_in_bl_name_does_not_authorize(self, lanes):
        lanes.rename_branch("Lane1_Feature_BL121_Maintenance_Window_UI")
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")
        r = lanes.run("preflight")
        assert r.returncode == EXIT_BLOCKED
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" in r.stdout

    def test_verdict_follows_the_named_branch_not_the_worktree(self, lanes):
        # The dependency change lives on the branch under integration, while the
        # worktree holds a clean branch - the normal case when the primary
        # worktree integrates a foreign lane. Diffing the worktree HEAD would
        # report CLEAN and let the change through.
        target = "Lane1_Feature_BL122_Dep_Target"
        lanes.rename_branch(target)
        lanes.write("uv.lock", "version = 1\n")
        lanes.commit("touch the dependency contract")
        _git(lanes.repo, "push")

        _git(lanes.repo, "switch", "-c", "Lane1_Feature_BL123_Clean", "--no-track", "master")
        _git(lanes.repo, "push", "-u", "origin", "Lane1_Feature_BL123_Clean")

        r = lanes.run("preflight", "-Branch", target)
        assert r.returncode == EXIT_BLOCKED, r.stdout + r.stderr
        assert "UNDECLARED_DEPENDENCY_MAINTENANCE" in r.stdout
