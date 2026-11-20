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

    @pytest.mark.parametrize("contract", [
        "uv.lock",
        "future/rust-toolchain.toml",
        "tools/rust/seed/future/file.rs",
        "tools/rust/tool-pins.toml",
        "tools/Invoke-RustProvision.ps1",
    ])
    def test_declared_dependency_maintenance_is_allowed(self, lanes, contract):
        lanes.rename_branch("Lane1_Maintenance_BL120_Dependency_Refresh")
        lanes.write(contract, "# maintenance provisioning edit\n")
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
