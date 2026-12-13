"""Static checks of the split dev-lanes controller source."""

import re
import shutil

import pytest

from tests.devtools.dev_lanes_harness import (
    _MESSAGE_LINE,
    _PWSH,
    _REPO_ROOT,
    _TOOL,
    controller_paths,
    controller_source,
)

_HAS_CONTROLLER = pytest.mark.skipif(
    not _TOOL.is_file(), reason="tools/dev-lanes.ps1 missing"
)


@pytest.mark.process
@pytest.mark.skipif(_PWSH is None, reason="PowerShell 7 (pwsh) not available")
@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
@_HAS_CONTROLLER
class TestForbiddenVerbs:
    """D17 replaced the blanket invariant with a per-command mutation matrix.

    `assign` pushes and `sync finalize` commits and pushes, both by design, so
    "the operator commits and pushes; the tool only prints those lines" is no
    longer true and is not asserted here. What survives unchanged is the matrix's
    absolute row: the verbs forbidden for every command, without exception.
    Containment of the publication verbs to the functions the matrix names is
    drilled beside the lifecycle commands, in
    os_organism/E3/tests/test_assign_sync_drills.py.
    """

    def test_tool_never_issues_a_forbidden_mutation(self):
        assert controller_paths(), "controller surfaces must exist"
        text = controller_source()
        code = "\n".join(
            line for line in text.split("\n")
            if not line.strip().startswith("#") and not _MESSAGE_LINE.search(line)
        )
        for verb in ("'reset'", "'--hard'", "'clean'", "'stash'", "'--force'",
                     "'--force-with-lease'", "'-D'", "'cherry-pick'", "'rebase'"):
            assert verb not in code, (
                f"dev-lanes controller must never issue git {verb}"
            )


_COMMANDS = (
    "status",
    "selfcheck",
    "preflight",
    "assign",
    "sync",
    "integrate",
    "prepare",
    "verify",
    "abort",
    "release",
    "retire",
    "park",
    "recover",
)


@_HAS_CONTROLLER
class TestControllerContract:
    """The operator contract as the controller source states it: command surface,
    result verdicts and exit codes, and a selfcheck that stays an independent
    read-only oracle. The facts come from the code alone, never from a document."""

    def test_command_surface_is_the_facade_validateset(self):
        match = re.search(
            r"\[ValidateSet\(([^)]+)\)\]\s*\r?\n\s*\[string\]\$Command",
            controller_source(),
        )
        assert match, "facade Command ValidateSet not found"
        named = tuple(
            item.strip().strip("'\"")
            for item in match.group(1).replace("\n", " ").split(",")
            if item.strip()
        )
        assert named == _COMMANDS

    def test_result_verdicts_exit_codes_and_plain_result_line(self):
        controller = controller_source()
        assert re.search(r"^\$EXIT_OK = 0\b", controller, re.M)
        assert re.search(r"^\$EXIT_BLOCKED = 2\b", controller, re.M)
        assert re.search(r"^\$EXIT_ERROR = 3\b", controller, re.M)
        assert "[ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]" in controller
        assert 'Write-Host "RESULT=$Result"' in controller
        assert 'Write-Host "RESULT=$Result" -ForegroundColor' not in controller

    def test_selfcheck_is_an_independent_read_only_oracle(self):
        assert "Cmd-Selfcheck" in controller_source()
        sibling = (_REPO_ROOT / "tools" / "dev-lanes.selfcheck.ps1").read_text(
            encoding="utf-8"
        )
        code = "\n".join(
            line for line in sibling.splitlines()
            if not line.lstrip().startswith("#")
        )
        # Production helpers the oracle must not reuse: a shared helper would
        # make production and oracle agree by construction.
        for name in (
            "Get-AheadBehind",
            "Get-ExclusiveCount",
            "Get-BranchType",
            "Test-Ancestor",
            "Get-DepSurfaceVerdict",
            "Invoke-DepSurface",
            "Test-MaintenanceBranch",
            "Get-Worktrees",
            "Get-FetchEvidence",
            "Write-LaneBlock",
            "Get-StatePayload",
            "Read-ControlState",
            "Get-RefSha",
            "Get-PayloadField",
            "Get-BatchField",
            "Get-CommonDir",
        ):
            assert name not in code, name
        assert "Get-ProductionStatusModel" in code
        assert "Invoke-Git" in code
        assert "OS_DEVINFRA_DEV_LANES_SELFCHECK_INJECT" in code
