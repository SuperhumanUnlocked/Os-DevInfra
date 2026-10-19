"""FACT_SHEET bounded-contract consistency against the live controller."""

from __future__ import annotations

import re
from pathlib import Path

from tests.devtools.dev_lanes_harness import controller_source
from gepetto_devinfra.quality.catalog_devinfra import (
    DEV_LANES_CONTROLLER,
    DEV_LANES_FACT_SHEET,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SHEET = _REPO_ROOT / DEV_LANES_FACT_SHEET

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
_ACTIONS = {
    "sync": ("prepare", "finalize"),
    "integrate": ("start", "continue", "elevated"),
    "recover": ("lock", "resume", "abort"),
}
_RESULT_COLOURS = {
    "PASS": "Green",
    "FAIL": "Red",
    "BLOCKED": "Red",
    "ERROR": "Yellow",
}
_EXIT_CODES = {"PASS": "0", "FAIL": "1", "BLOCKED": "2", "ERROR": "3"}


def _sheet() -> str:
    return _SHEET.read_text(encoding="utf-8")


def _controller() -> str:
    return controller_source()


def _listed_commands(sheet: str) -> set[str]:
    commands = set()
    in_table = False
    for line in sheet.splitlines():
        if line.startswith("| Command |"):
            in_table = True
            continue
        if in_table and line.startswith("|"):
            cell = line.split("|")[1].strip()
            if not cell or cell.startswith("-"):
                continue
            commands.add(cell.split()[0].strip("`"))
            continue
        if in_table:
            break
    return commands


def _phase_constants(controller: str) -> set[str]:
    return set(re.findall(r"^\$PHASE_[A-Z0-9_]+ = '([A-Z_]+)'", controller, re.M))


def _sheet_phases(sheet: str) -> set[str]:
    return set(re.findall(r"\b([A-Z][A-Z0-9_]{2,})\b", sheet))


class TestFactSheetBoundedContract:
    def test_sheet_and_controller_surfaces_exist(self):
        assert _SHEET.is_file()
        for rel in DEV_LANES_CONTROLLER:
            assert (_REPO_ROOT / rel).is_file(), rel

    def test_command_surface_matches_facade_validateset(self):
        controller = _controller()
        match = re.search(
            r"\[ValidateSet\(([^)]+)\)\]\s*\r?\n\s*\[string\]\$Command",
            controller,
        )
        assert match, "facade Command ValidateSet not found"
        named = tuple(
            item.strip().strip("'\"")
            for item in match.group(1).replace("\n", " ").split(",")
            if item.strip()
        )
        assert named == _COMMANDS
        sheet_commands = _listed_commands(_sheet())
        assert sheet_commands == set(_COMMANDS)
        for command, actions in _ACTIONS.items():
            for action in actions:
                assert f"{command} {action}" in _sheet(), (command, action)

    def test_result_contract_and_exit_codes(self):
        sheet = _sheet()
        controller = _controller()
        assert "RESULT=PASS|FAIL|BLOCKED|ERROR" in sheet
        assert re.search(r"^\$EXIT_OK = 0\b", controller, re.M)
        assert re.search(r"^\$EXIT_BLOCKED = 2\b", controller, re.M)
        assert re.search(r"^\$EXIT_ERROR = 3\b", controller, re.M)
        for result, code in _EXIT_CODES.items():
            assert re.search(
                rf"\|\s*`?{result}`?\s*\|\s*\*\*{code}\*\*",
                sheet,
            ), (result, code)
        assert "[ValidateSet('PASS', 'FAIL', 'BLOCKED', 'ERROR')]" in controller

    def test_phase_model_names_the_live_constants(self):
        live = _phase_constants(_controller())
        assert live, "controller phase constants missing"
        named = _sheet_phases(_sheet())
        missing = sorted(live - named)
        assert missing == [], missing

    def test_recovery_entry_points_are_named(self):
        sheet = _sheet()
        for action in _ACTIONS["recover"]:
            assert f"recover {action}" in sheet
        assert "Elapsed time is **never** evidence." in sheet

    def test_reference_colour_is_console_state_never_result_bytes(self):
        sheet = _sheet()
        controller = _controller()
        for result, colour in _RESULT_COLOURS.items():
            assert re.search(
                rf"\|\s*`?{result}`?\s*\|\s*{colour}\s*\|",
                sheet,
            ), (result, colour)
            assert f"[ConsoleColor]::{colour}" in controller, (result, colour)
        assert "Colour is console state, never result bytes" in sheet
        assert "[Console]::ForegroundColor" in controller
        assert 'Write-Host "RESULT=$Result"' in controller
        assert 'Write-Host "RESULT=$Result" -ForegroundColor' not in controller
        assert "BL-135" not in sheet

    def test_selfcheck_is_read_only_cross_check_not_authority(self):
        sheet = _sheet()
        controller = _controller()
        assert "There is no `selfcheck` command." not in sheet
        assert "independent plain-Git" in sheet
        assert "does not infer or assert PM assignment" in sheet
        assert "Cmd-Selfcheck" in controller
        forbidden = (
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
        )
        sibling = (_REPO_ROOT / "tools" / "dev-lanes.selfcheck.ps1").read_text(
            encoding="utf-8"
        )
        code = "\n".join(
            line for line in sibling.splitlines()
            if not line.lstrip().startswith("#")
        )
        for name in forbidden:
            assert name not in code, name
        assert "Get-ProductionStatusModel" in code
        assert "Invoke-Git" in code
        assert "GEPETTO_DEV_LANES_SELFCHECK_INJECT" in code
